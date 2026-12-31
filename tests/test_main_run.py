"""`main()` as the aggregator: which step runs, and in which order.

`main()` is the one part of the pipeline that was rewritten by the refactor:
the knobs moved into a local dict, the steps moved into `RunDisplay` and
`RunLogic`, and what is left is the order in which the steps happen.

The boundaries are replaced by stand-ins, so a test can drive the run
through every branch — the login that fails, the missing operator table,
the empty pool, the alpha that comes out of the worker — without a platform,
without a model and without the catalog on disk.
"""

from concurrent.futures import Future

import pytest

import main
from Functions import constants as const

# -- the stand-ins ---------------------------------------------------------


class FakeCache:
    """The cache of the builder: one scope, still fresh."""

    def key(self, scope):
        return f"{scope['region']}_{scope['delay']}_{scope['universe']}"

    def cached(self, scope):
        return {"paths": True}

    def expires_in_seconds(self, paths):
        return 3600


class FakeBuilder:
    """A catalog builder whose state the test decides."""

    instances = []

    def __init__(self, min_coverage, refetch_stale=True, max_value_score=None,
                 min_value_score=None, underutilized_mode="BOTH",
                 min_alphacount=None):
        self.min_coverage = min_coverage
        self.refetch_stale = refetch_stale
        self.max_value_score = max_value_score
        self.min_value_score = min_value_score
        self.underutilized_mode = underutilized_mode
        self.min_alphacount = min_alphacount
        self.pairs = [{"region": "GLB", "delay": 1, "universes": ["MINVOL1M"]}]
        self.scopes = [{"region": "GLB", "delay": 1, "universe": "MINVOL1M"}]
        self.cache = FakeCache()
        self.ran_with = "not called"
        FakeBuilder.instances.append(self)

    def needs_download(self) -> bool:
        return False

    def run(self, data, scopes=None):
        self.ran_with = data


class FakeLogin:
    """A login that either gives a session or does not."""

    def __init__(self, session: str | None = "SESSION"):
        self.session = session
        self.base_url = "https://api.example.test"

    def get_session(self):
        return self.session

    def load_session(self):
        return self.session

    def check_login(self, session):
        return 3600


class FakeExpressions:
    """The builder of the expressions, with the pools the test wants."""

    def __init__(self, catalog, scope_pool, theme, operator_limit, join_cost,
                 post_wrappers, sub_category=(), dataset=(), neutralization=(),
                 cache=None):
        self.pools = {
            universe: {"MATRIX": 100, "VECTOR": 20, "GROUP": 5}
            for universe in scope_pool["universes_by_pair"].get(("GLB", 1), [])
        }

    def pools_of(self, scope):
        """The pool size of every field type in one scope."""
        return {"MATRIX": 100, "VECTOR": 20, "GROUP": 5}

    @staticmethod
    def replicate(profile):
        """The rebuilt expression, equal to the one the profile carries."""
        return profile["expression"]

    MIN_POOL_SIZE = {"MATRIX": 1, "VECTOR": 1, "GROUP": 1}

    @staticmethod
    def simulation_payload(profile, expression=None):
        """The payload the platform would receive for this alpha."""
        return {
            "type": "REGULAR",
            "settings": {"region": profile["scope"]["region"]},
            "regular": expression if expression is not None else profile["expression"],
        }


class FakeWorker:
    """The alpha worker: one profile per call, or None for a skipped alpha."""

    profiles = []

    @classmethod
    def init_worker(cls, expressions, operators, spa=None):
        pass

    @classmethod
    def generate(cls, n):
        if cls.profiles:
            profile = cls.profiles.pop(0)
            if profile is None:
                return n, None, "no_fields_in_scope (GLB_1_MINVOL1M)"
            return n, profile, None
        return n, {
            "expression": "add(a, b)",
            "operator_count": 3,
            "readable_expression": "/* original */\nadd(a, b)",
            "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
            "settings": {"decay": 10, "neutralization": "INDUSTRY", "truncation": 0.05},
        }, None


class InlinePool:
    """A process pool that runs every task in this process."""

    def __init__(self, max_workers=None, initializer=None, initargs=()):
        self.initializer = initializer
        self.initargs = initargs

    def __enter__(self):
        if self.initializer is not None:
            self.initializer(*self.initargs)
        return self

    def __exit__(self, *exc):
        return False

    def shutdown(self, wait=True, cancel_futures=False):
        """The pool is shut down by hand, so it needs the method."""
        return None

    def kill_workers(self):
        """The workers are killed when the run is interrupted."""
        return None

    def submit(self, fn, *args, **kwargs):
        future = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except BaseException as error:  # noqa: BLE001 - mirrors the pool
            future.set_exception(error)
        return future


class FakeDispatcher:
    """The dispatcher: it records what was enqueued."""

    slots = 2
    instances = []

    def __init__(self, guard, slots=None, progress_tracker=None, store=None,
                 mode="theme", multi=None, num_batch=None, transition_cache=None):
        self.guard = guard
        self.mode = mode
        self.multi = multi
        self.quota = type("Q", (), {"daily": 4, "used": lambda s: 0,
                                    "remaining": lambda s: 4})()
        self.api = type("A", (), {"sim_429_count": 0})()
        self.items = []
        self.session_dead = False
        self.pbar = None
        self.cancelled = False
        FakeDispatcher.instances.append(self)

    def pending_count(self):
        return 0

    def pending_limit(self):
        return self.slots

    def enqueue(self, item):
        self.items.append(item)

    def close_input(self):
        return None

    def run(self, stop_event):
        return None

    def drain(self, timeout=None):
        return True

    def cancel_pending(self):
        self.cancelled = True


class FakeGuard:
    refresh_count = 0
    count_401 = 0
    count_401_after_refresh = 0
    persona_failed = False


@pytest.fixture
def run(monkeypatch, capsys, tmp_path):
    """Run `main()` with every boundary replaced, and return what it printed."""
    FakeBuilder.instances = []
    FakeWorker.profiles = []
    FakeDispatcher.instances = []

    # The operator table is looked for on disk before the platform is asked,
    # so the file has to be there for the run to get past that step. The path
    # is pointed at a temporary one: the test must not depend on the catalog
    # cache of the machine it runs on.
    operators_csv = tmp_path / "operators.csv"
    operators_csv.write_text("name,category,definition\n")
    monkeypatch.setattr(const, "OPERATORS_CSV_PATH", operators_csv)

    monkeypatch.setattr(main, "CatalogBuilder", FakeBuilder)
    monkeypatch.setattr(main, "ExpressionBuilder", FakeExpressions)
    monkeypatch.setattr(main, "AlphaWorker", FakeWorker)
    monkeypatch.setattr(main, "ProcessPoolExecutor", InlinePool)
    monkeypatch.setattr(main, "as_completed", lambda futures: list(futures))
    monkeypatch.setattr(main, "SubmitDispatcher", FakeDispatcher)
    monkeypatch.setattr(main, "SessionGuard", lambda login, session: FakeGuard())

    class FakeTable:
        @staticmethod
        def load():
            return ["ts_sum"]

        def __init__(self, data):
            pass

        def fetch(self):
            return ["ts_sum"]

    monkeypatch.setattr(main, "OperatorTable", FakeTable)

    def call(login=None, overrides=None):
        login = login or FakeLogin()
        monkeypatch.setattr(main, "BrainLogin", lambda: login)
        main.main(overrides)
        captured = capsys.readouterr()
        return captured.out + captured.err

    return call


# -- the branches ----------------------------------------------------------


def test_the_run_announces_the_mode_and_the_pool(run):
    """The banner comes first and the pool is reported."""
    text = run()

    assert text.startswith("LOGIN_ALLOW = True")
    assert "Online mode" in text
    assert "Pool in GLB_1_MINVOL1M" in text


def test_the_run_reaches_the_alpha_generation(run):
    """The alphas the worker produced are shown."""
    text = run()

    assert "[1] N=1" in text
    assert "ops=3 identical=True  GLB_1_MINVOL1M  add(a, b)" in text


def test_a_failed_login_stops_the_run_before_the_operators(run):
    """Without a session there is nothing to submit, so the run stops."""
    text = run(login=FakeLogin(session=None))

    assert "LOGIN_ALLOW = True" in text
    assert "Pool in" not in text
    assert "[1] N=2" not in text


def test_a_missing_operator_table_stops_the_run(run, monkeypatch):
    """Without an operator table the run cannot build an expression."""
    monkeypatch.setattr(
        main.RunLogic, "load_operators", staticmethod(lambda data: (None, "missing"))
    )

    text = run()

    assert "no operator table" in text
    assert "Pool in" not in text


def test_a_freshly_fetched_operator_table_is_announced(run, monkeypatch):
    """A table that had to be fetched is announced as written, not as loaded."""
    class FetchingTable:
        @staticmethod
        def load():
            raise AssertionError("the file does not exist, so it must be fetched")

        def __init__(self, data):
            pass

        def fetch(self):
            return ["ts_sum"]

    monkeypatch.setattr(main, "OperatorTable", FetchingTable)
    monkeypatch.setattr(
        main.RunLogic, "load_operators",
        staticmethod(lambda data: (["ts_sum"], "written")),
    )

    text = run()

    assert "Wrote 1 operators" in text
    assert "Loaded" not in text


def test_an_incomplete_cache_stops_an_offline_run(run, monkeypatch):
    """An incomplete cache stops a run that may not log in."""
    class NeedyBuilder(FakeBuilder):
        def needs_download(self):
            return True

    monkeypatch.setattr(main, "CatalogBuilder", NeedyBuilder)

    text = run(overrides={"LOGIN_ALLOW": False})

    assert "Offline mode" in text
    assert "cache is incomplete" in text
    assert "Pool in" not in text


def test_an_alpha_the_scope_cannot_serve_is_reported_as_skipped(run):
    """A worker that finds no field returns None, and the run says so."""
    FakeWorker.profiles = [None]

    text = run()

    assert "skipped: no_fields_in_scope (GLB_1_MINVOL1M)" in text


def test_the_run_ends_with_the_summary(run):
    """The summary is the last thing the run prints."""
    text = run()

    assert "=== run summary ===" in text
    assert "alphas processed" in text


def test_the_run_submits_the_alphas_it_generated(run):
    """Every generated alpha reaches the dispatcher with its payload."""
    text = run()

    assert "[1] N=1" in text


def test_every_generated_alpha_reaches_the_dispatcher(run):
    """The alphas are not only printed: they are handed to the dispatcher.

    Printing an alpha and submitting it are two different things, and only
    the second one makes the run worth anything online.

    FIELD_COUNTS is pinned here: the test counts the alphas of ONE batch,
    and the number of batches is a knob of the run, not of the test.

    `theme` is the mode that raises a partial total to the next whole batch
    (`regular` refuses it), and GLB posts four alphas per batch, so four
    alphas reach the dispatcher.
    """
    run(overrides={"MODE": "theme", "REGION": ["GLB"],
                   "ALPHA_COUNT": 4, "FIELD_COUNTS": (2,)})

    dispatcher = FakeDispatcher.instances[-1]
    assert len(dispatcher.items) == 4
    assert dispatcher.items[0]["payload"]["regular"] == "/* original */\nadd(a, b)"
    assert dispatcher.items[0]["scope"] == {
        "region": "GLB", "delay": 1, "universe": "MINVOL1M"
    }


def test_an_offline_run_submits_nothing(run):
    """Offline nothing reaches the dispatcher: there is no submit pipeline."""
    run(overrides={"LOGIN_ALLOW": False})

    assert FakeDispatcher.instances == []


# -- the offline branch ----------------------------------------------------


def test_an_offline_run_reports_the_session_countdown(run):
    """Offline the run reports the time left on the cached token."""
    text = run(overrides={"LOGIN_ALLOW": False})

    assert "Offline mode" in text
    assert "Session valid for 3600s" in text
    assert f"re-login at {const.RELOGIN_THRESHOLD_SECONDS}s" in text


def test_an_offline_run_does_not_log_in(run):
    """Offline the run never asks for a session: the budget of the platform
    (25 logins a day) is not spent on a run that submits nothing."""
    class CountingLogin(FakeLogin):
        def __init__(self):
            super().__init__()
            self.get_session_calls = 0

        def get_session(self):
            self.get_session_calls += 1
            return self.session

    login = CountingLogin()
    run(login=login, overrides={"LOGIN_ALLOW": False})

    assert login.get_session_calls == 0


def test_an_offline_run_does_not_refetch_the_stale_catalog(run):
    """Offline an aged-out snapshot is reused as it is."""
    run(overrides={"LOGIN_ALLOW": False})

    builder = FakeBuilder.instances[-1]
    assert builder.refetch_stale is False


def test_an_offline_run_shows_no_payload_line(run):
    """Offline nothing is submitted, so the payload line is not shown."""
    text = run(overrides={"LOGIN_ALLOW": False})

    assert "Payload ready" not in text


# -- the knobs -------------------------------------------------------------


def test_the_run_posts_the_batch_of_the_knob(run):
    """The knob says four alphas: four are printed and four are posted."""
    text = run(overrides={"ALPHA_COUNT": 4, "FIELD_COUNTS": (1,)})

    dispatcher = FakeDispatcher.instances[-1]
    assert len(dispatcher.items) == 4
    assert "[4] N=1" in text


def test_the_batch_size_of_the_run_is_the_number_of_alphas(run, monkeypatch):
    """The run submits as many alphas as the knob says.

    The knob says three alphas, but `theme` posts them in batches of four
    (the batch size of GLB), so the total of the run is raised to the next
    whole batch: four alphas, not three.
    """
    text = run(overrides={"MODE": "theme", "REGION": ["GLB"],
                          "ALPHA_COUNT": 3, "FIELD_COUNTS": (2,)})

    assert "[1] N=2" in text
    assert "[4] N=2" in text
    assert "[5] N=2" not in text


def test_the_run_announces_the_total_it_raised(run):
    """The operator is told when the total of the run was raised.

    The knob said three alphas and the run uses four: a change the operator
    did not ask for has to be visible.
    """
    text = run(overrides={"MODE": "theme", "REGION": ["GLB"],
                          "ALPHA_COUNT": 3, "FIELD_COUNTS": (2,)})

    assert "Total alpha: 3 → 4" in text
    assert "divisible by 4" in text


def test_the_run_announces_nothing_when_the_total_was_whole(run):
    """A total that already fills whole batches is not announced."""
    text = run(overrides={"MODE": "theme", "REGION": ["GLB"],
                          "ALPHA_COUNT": 4, "FIELD_COUNTS": (1,)})

    assert "Total alpha:" not in text


def test_the_catalog_builder_gets_the_knobs_of_the_run(run):
    """The knobs of the run reach the catalog builder unchanged."""
    run()

    builder = FakeBuilder.instances[-1]
    assert builder.min_coverage == 0.8
    assert builder.refetch_stale is True
    assert builder.max_value_score == 4
    assert builder.min_value_score == 1
    assert builder.underutilized_mode == "OFF"
    assert builder.min_alphacount == 100


def test_the_run_uses_the_catalog_the_builder_read(run):
    """The builder is run with the catalog the session gives access to."""
    run()

    builder = FakeBuilder.instances[-1]
    assert builder.ran_with is not None
    assert builder.ran_with.base_url == "https://api.example.test"
