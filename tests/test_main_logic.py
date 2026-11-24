"""What `RunLogic` computes, fetches, draws and dispatches.

`RunLogic` is the logic half of `main.py`: none of its methods prints, they
hand their result to the caller (or to `RunDisplay`). Each method has one
responsibility, so the steps of a run can be read one by one and asserted
without running a whole generation.

These are the decisions that change what the run produces — which operators
are used, which scope is drawn, what is submitted — so they are asserted
directly rather than through their printed output.
"""

import threading
from collections import Counter

import pytest

from main import RunLogic
from Functions import constants as const
from Functions.generation.expression_builder import ExpressionBuilder


# -- the session -----------------------------------------------------------


class FakeLogin:
    """A login that answers without touching the platform."""

    def __init__(self, session="SESSION", expiry=3600, cached=True):
        self.session = session
        self.expiry = expiry
        self.cached = cached
        self.base_url = "https://api.example.test"

    def get_session(self):
        return self.session

    def load_session(self):
        return self.session if self.cached else None

    def check_login(self, session):
        return self.expiry


def test_open_session_returns_the_session_and_the_catalog():
    """A live login gives the run a session and the catalog that reads it."""
    session, data = RunLogic.open_session(FakeLogin())

    assert session == "SESSION"
    assert data is not None
    assert data.base_url == "https://api.example.test"


def test_open_session_returns_nothing_when_the_login_failed():
    """A failed login gives the run nothing, and the run stops there."""
    session, data = RunLogic.open_session(FakeLogin(session=None))

    assert session is None
    assert data is None


def test_cached_session_expiry_reads_the_token_without_logging_in():
    """The countdown reads the cached session and the time left on it."""
    session, expiry = RunLogic.cached_session_expiry(FakeLogin())

    assert session == "SESSION"
    assert expiry == 3600


def test_cached_session_expiry_returns_nothing_without_a_cached_session():
    """No cached session means no countdown and no session."""
    session, expiry = RunLogic.cached_session_expiry(FakeLogin(cached=False))

    assert session is None
    assert expiry is None


# -- the operator table ----------------------------------------------------


def test_load_operators_prefers_the_file_on_disk(monkeypatch, tmp_path):
    """The cached CSV is the answer; the platform is not asked."""
    csv_path = tmp_path / "operators.csv"
    csv_path.write_text("name,category,definition\n")
    monkeypatch.setattr(const, "OPERATORS_CSV_PATH", csv_path)

    class FakeTable:
        @staticmethod
        def load():
            return ["ts_sum"]

        def __init__(self, data):
            raise AssertionError("the platform must not be asked when the file exists")

    monkeypatch.setattr("main.OperatorTable", FakeTable)

    operators, source = RunLogic.load_operators(data=None)

    assert source == "loaded"
    assert operators == ["ts_sum"]


def test_load_operators_fetches_when_the_file_is_absent(monkeypatch, tmp_path):
    """Without a file on disk the table is fetched and cached."""
    csv_path = tmp_path / "operators.csv"
    monkeypatch.setattr(const, "OPERATORS_CSV_PATH", csv_path)

    class FakeTable:
        def __init__(self, data):
            self.data = data

        def fetch(self):
            csv_path.write_text("name,category,definition\nts_sum,MATRIX_UNARY,ts_sum(x, d)\n")
            return ["ts_sum"]

    monkeypatch.setattr("main.OperatorTable", FakeTable)

    operators, source = RunLogic.load_operators(data="SESSION")

    assert source == "written"
    assert operators == ["ts_sum"]


def test_load_operators_reports_missing_when_there_is_no_way_to_get_it(monkeypatch, tmp_path):
    """Without a file and without a session the table cannot be had."""
    monkeypatch.setattr(const, "OPERATORS_CSV_PATH", tmp_path / "operators.csv")

    operators, source = RunLogic.load_operators(data=None)

    assert operators is None
    assert source == "missing"


# -- the cache -------------------------------------------------------------


class FakeCache:
    def __init__(self, ages):
        self.ages = ages

    def cached(self, scope):
        key = self.key(scope)
        return self.ages.get(key)

    def expires_in_seconds(self, paths):
        return paths

    def key(self, scope):
        return f"{scope['region']}_{scope['delay']}_{scope['universe']}"


class FakeBuilder:
    def __init__(self, scopes, ages):
        self.scopes = scopes
        self.cache = FakeCache(ages)


def test_soonest_cache_expiry_returns_the_scope_that_expires_first():
    """The scope with the least time left is the one that decides the next login."""
    builder = FakeBuilder(
        [{"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
         {"region": "USA", "delay": 1, "universe": "TOP500"}],
        {"GLB_1_MINVOL1M": 5000, "USA_1_TOP500": 100},
    )

    soonest = RunLogic.soonest_cache_expiry(builder)

    assert soonest == (100, "USA_1_TOP500")


def test_soonest_cache_expiry_skips_a_scope_that_is_not_cached():
    """A scope that is absent from disk has no countdown to report."""
    builder = FakeBuilder(
        [{"region": "GLB", "delay": 1, "universe": "MINVOL1M"}],
        {},
    )

    assert RunLogic.soonest_cache_expiry(builder) is None


# -- the scope -------------------------------------------------------------


class FakeBuilderWithPairs:
    def __init__(self, pairs):
        self.pairs = pairs


def test_draw_scope_returns_a_pair_of_the_requested_region():
    """The drawn pair belongs to the region the run asked for."""
    builder = FakeBuilderWithPairs([
        {"region": "USA", "delay": 1, "universes": ["TOP500", "TOP1000"]},
        {"region": "GLB", "delay": 1, "universes": ["MINVOL1M"]},
    ])

    scope = RunLogic.draw_scope(builder, ["GLB"])

    assert scope == {"region": "GLB", "delay": 1, "universes": ["MINVOL1M"]}


def test_draw_scope_carries_the_universes_of_the_drawn_pair():
    """The pair comes with the universes the alpha draw picks from."""
    builder = FakeBuilderWithPairs([
        {"region": "USA", "delay": 1, "universes": ["TOP500", "TOP1000"]},
    ])

    scope = RunLogic.draw_scope(builder, ["USA"])

    assert scope["region"] == "USA"
    assert scope["universes"] == ["TOP500", "TOP1000"]


def test_draw_scope_falls_back_to_every_region_when_none_is_named():
    """An empty region list draws over the regions the cache holds."""
    builder = FakeBuilderWithPairs([
        {"region": "USA", "delay": 1, "universes": ["TOP500"]},
    ])

    scope = RunLogic.draw_scope(builder, [])

    assert scope["region"] == "USA"


# -- the universe draw -----------------------------------------------------

GLB_UNIVERSES = ["MINVOL10M", "MINVOL1M", "TOP3000", "TOPDIV3000"]


class FakeCatalog:
    """A catalog that serves every universe of the pair the same way."""

    class FakeCache:
        @staticmethod
        def key(scope):
            return f"{scope['region']}_{scope['delay']}_{scope['universe']}"

        @staticmethod
        def open(scope, field_type):
            return type("Snapshot", (), {"n_rows": 100, "close": lambda self: None})()

    def __init__(self):
        self.cache = self.FakeCache()

    def drawable_positions(self, snapshot, theme_field):
        import numpy as np

        return np.arange(100)

    def sample_field_ids(self, region, delay, universe, data_type, n, theme_field=()):
        import pandas as pd

        return pd.DataFrame({"fieldid": [f"{universe}_{data_type}_{i}" for i in range(n)]})


def _builder(universes=None):
    """An expression builder over the given universes of one GLB pair."""
    return ExpressionBuilder(
        FakeCatalog(),
        {"region": "GLB", "delay": 1, "universes": list(universes or GLB_UNIVERSES)},
        [], 14, 2, 1,
    )


def test_the_universe_draw_is_uniform_over_the_pair():
    """Every universe of the pair is drawn with the same probability.

    The universe is drawn per alpha, so a run that lands on GLB spends its
    alphas equally on the four universes of the pair — MINVOL10M, MINVOL1M,
    TOP3000 and TOPDIV3000 alike.
    """
    builder = _builder()

    counts = Counter(builder._draw_universe() for _ in range(20000))

    for universe in GLB_UNIVERSES:
        assert 0.20 < counts[universe] / 20000 < 0.30, (
            f"{universe} was drawn {counts[universe] / 20000:.1%} of the time, "
            f"the draw over the universes of a pair is uniform"
        )


def test_the_universe_draw_reaches_every_universe():
    """A universe is never excluded: the draw covers the whole pair."""
    builder = _builder()

    counts = Counter(builder._draw_universe() for _ in range(20000))

    for universe in GLB_UNIVERSES:
        assert counts[universe] > 0, f"{universe} was never drawn"


def test_every_alpha_of_a_run_gets_its_own_universe():
    """The universe is drawn per alpha, not once per run."""
    builder = _builder()

    counts = Counter(builder._draw_universe() for _ in range(200))

    assert len(counts) > 1, (
        "one universe for every alpha of the run is the behaviour this change "
        "removed"
    )


# -- the payloads ----------------------------------------------------------


def profile(**extra):
    """A profile as the alpha worker produces it."""
    base = {
        "expression": "add(a, b)",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "settings": {
            "decay": 10,
            "neutralization": "INDUSTRY",
            "truncation": 0.05,
        },
        "readable_expression": "/* original */\nadd(a, b)",
        "reverse_readable_expression": "/* reverse */\nreverse(add(a, b))",
        "description": "some description",
        "reverse_description": "some reverse description",
    }
    base.update(extra)
    return base


def test_build_payloads_uses_the_readable_form_when_there_is_one():
    """The readable form is what the platform receives."""
    payload, reversed_payload, reversed_readable = RunLogic.build_payloads(
        profile(), "add(a, b)", online=True
    )

    assert payload["type"] == "REGULAR"
    assert payload["regular"] == "/* original */\nadd(a, b)"
    assert payload["settings"]["region"] == "GLB"
    assert payload["settings"]["decay"] == 10


def test_build_payloads_falls_back_to_the_raw_expression():
    """Without a readable form the raw expression is submitted."""
    payload, _, _ = RunLogic.build_payloads(
        profile(readable_expression=None), "add(a, b)", online=True
    )

    assert payload["regular"] == "add(a, b)"


def test_build_payloads_builds_the_reverse_when_online():
    """Online the reverse gets its own payload: it is a different alpha."""
    payload, reversed_payload, reversed_readable = RunLogic.build_payloads(
        profile(), "add(a, b)", online=True
    )

    assert reversed_payload is not None
    assert reversed_payload["regular"] == "/* reverse */\nreverse(add(a, b))"
    assert reversed_readable == "/* reverse */\nreverse(add(a, b))"


def test_build_payloads_builds_no_reverse_when_offline():
    """Offline nothing is submitted, so the reverse payload is not built."""
    _, reversed_payload, _ = RunLogic.build_payloads(
        profile(), "add(a, b)", online=False
    )

    assert reversed_payload is None


def test_build_payloads_builds_no_reverse_without_a_readable_reverse():
    """A profile with no reverse has no reverse payload to build."""
    _, reversed_payload, reversed_readable = RunLogic.build_payloads(
        profile(reverse_readable_expression=None), "add(a, b)", online=True
    )

    assert reversed_payload is None
    assert reversed_readable is None


# -- the dispatcher's queue ------------------------------------------------


class FakeDispatcher:
    """A dispatcher that records what was enqueued."""

    slots = 2

    def __init__(self):
        self.items = []

    def pending_count(self):
        return 0

    def enqueue(self, item):
        self.items.append(item)


def test_enqueue_alpha_puts_the_payload_on_the_queue():
    """The alpha goes onto the queue with its description and its scope."""
    dispatcher = FakeDispatcher()
    payload = {"type": "REGULAR", "regular": "add(a, b)"}

    RunLogic.enqueue_alpha(
        dispatcher, profile(), "add(a, b)", payload, None, None
    )

    assert len(dispatcher.items) == 1
    item = dispatcher.items[0]
    assert item["payload"] == payload
    assert item["expression"] == "add(a, b)"
    assert item["description"] == "some description"
    assert item["scope"] == {"region": "GLB", "delay": 1, "universe": "MINVOL1M"}
    assert item["source"] == "original"


def test_enqueue_alpha_attaches_the_reverse_when_there_is_one():
    """The reverse is attached right away; the dispatcher uses it when needed."""
    dispatcher = FakeDispatcher()
    reversed_payload = {"type": "REGULAR", "regular": "reverse(add(a, b))"}

    RunLogic.enqueue_alpha(
        dispatcher, profile(), "add(a, b)", {"regular": "add(a, b)"},
        reversed_payload, "/* reverse */",
    )

    reverse = dispatcher.items[0]["reverse"]
    assert reverse is not None
    assert reverse["payload"] == reversed_payload
    # The FASTEXPR of the negated alpha is what the result CSV records: it
    # is one line, and it is the same call the description payload makes.
    assert reverse["expression"] == "reverse(add(a, b))"
    # The readable form travels beside it, for the display.
    assert reverse["readable"] == "/* reverse */"
    assert reverse["source"] == "reverse"


def test_enqueue_alpha_attaches_no_reverse_when_there_is_none():
    """An alpha without a reverse has no reverse on the queue."""
    dispatcher = FakeDispatcher()

    RunLogic.enqueue_alpha(
        dispatcher, profile(), "add(a, b)", {"regular": "add(a, b)"}, None, None
    )

    assert dispatcher.items[0]["reverse"] is None


# -- the dispatcher lifecycle ---------------------------------------------


def test_start_dispatcher_starts_the_thread():
    """The dispatcher runs in its own thread."""
    class FakeSubmitDispatcher:
        def __init__(self, guard, slots=None, progress_tracker=None, store=None):
            self.guard = guard
            self.ran = False

        def run(self, stop_event):
            self.ran = True

    import main as entry

    original = entry.SubmitDispatcher
    entry.SubmitDispatcher = FakeSubmitDispatcher
    try:
        progress = type("P", (), {"quota": None})()
        dispatcher, thread, stop_event = RunLogic.start_dispatcher("GUARD", progress)
    finally:
        entry.SubmitDispatcher = original

    assert isinstance(stop_event, threading.Event)
    assert isinstance(thread, threading.Thread)
    assert thread.daemon is True

    stop_event.set()
    thread.join(timeout=5)


def test_drain_dispatcher_waits_for_the_queue_and_stops_the_thread():
    """Draining empties the queue, sets the stop event and joins the thread."""
    calls = []

    class FakeDispatcher:
        def drain(self, timeout=None):
            calls.append(("drain", timeout))
            return True

        def cancel_pending(self):
            calls.append(("cancel_pending", None))

    stop_event = threading.Event()

    class FakeThread:
        def join(self, timeout=None):
            calls.append(("join", timeout))
            stop_event.set()

    RunLogic.drain_dispatcher(FakeDispatcher(), FakeThread(), stop_event)

    # The wait is bounded: a simulation that the platform never finishes
    # holds its slot for ever, and an unbounded join would keep the run
    # from writing its CSVs.
    assert calls[0][0] == "drain"
    assert 0 < calls[0][1] <= const.SUBMIT_DRAIN_TIMEOUT_SECONDS
    assert calls[1][0] == "join"
    assert 0 < calls[1][1] <= const.SUBMIT_DRAIN_TIMEOUT_SECONDS
    assert stop_event.is_set()
    # The drain finished: nothing was left behind on the platform, so
    # nothing had to be cancelled.
    assert ("cancel_pending", None) not in calls


def test_drain_dispatcher_gives_up_when_the_slots_do_not_finish():
    """A slot that never finishes must not keep the run alive for ever.

    The run has to end and write its summary even when the platform keeps
    a simulation at 10 % progress for ever (measured on a real run,
    2026-11-17). The wait is bounded, so the drain returns on its own.
    """
    calls = []

    class FakeDispatcher:
        def drain(self, timeout=None):
            # The wait is over: the slots are still stuck.
            return False

        def cancel_pending(self):
            calls.append("cancel_pending")

    class FakeThread:
        def join(self, timeout=None):
            # The thread is still alive: the slot is stuck.
            return False

    stop_event = threading.Event()

    RunLogic.drain_dispatcher(FakeDispatcher(), FakeThread(), stop_event)

    assert stop_event.is_set()
    # The drain gave up: the simulations that are still on the platform
    # are cancelled, or they keep one of its seven concurrency slots for
    # the rest of the day.
    assert calls == ["cancel_pending"]


# -- the class boundary ----------------------------------------------------


def test_run_logic_methods_return_values_instead_of_printing(capsys):
    """`RunLogic` never prints: the display half owns the terminal.

    A logic method that printed would make the two halves overlap, and the
    wording of a run could then no longer be asserted from one place.
    """
    assert RunLogic.cached_session_expiry(FakeLogin()) is not None
    assert capsys.readouterr().out == ""


# -- the mode of the run ----------------------------------------------------


def test_the_theme_mode_follows_the_two_knobs():
    """`theme` leaves the narrowing knobs as they are."""
    config = {"MODE": "theme", "REGION": ["USA"], "THEME_FIELD": ["model"]}

    RunLogic.apply_mode(config)

    assert config["REGION"] == ["USA"]
    assert config["THEME_FIELD"] == ["model"]


def test_the_theme_mode_leaves_an_empty_knob_empty():
    """An empty knob means "every", and the mode does not change that."""
    config = {"MODE": "theme", "REGION": [], "THEME_FIELD": []}

    RunLogic.apply_mode(config)

    assert config["REGION"] == []
    assert config["THEME_FIELD"] == []


def test_the_regular_mode_takes_every_region_and_every_category():
    """`regular` empties the two knobs, whatever they were."""
    config = {"MODE": "regular", "REGION": ["USA"], "THEME_FIELD": ["model"]}

    RunLogic.apply_mode(config)

    assert config["REGION"] == []
    assert config["THEME_FIELD"] == []


def test_the_mode_outranks_the_knobs_it_covers():
    """`REGION=USA` with `MODE=regular` is a run over every region."""
    config = {"MODE": "regular", "REGION": ["USA"], "THEME_FIELD": []}

    RunLogic.apply_mode(config)

    assert config["REGION"] == []
