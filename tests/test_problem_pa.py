"""Problem P.A: the run that dies in silence, at its three levels.

The three levels are the three ways a configuration the platform cannot
serve reaches the operator as nothing at all:

    P.A.a  the scope pool is empty (REGION=ASI with DELAY=0). The run
           raises before the first mail, so the operator waits for a
           summary that never comes. It is refused AT THE MAIL, before
           a login is spent.

    P.A.b  the scope that was drawn does not hold the theme the operator
           named. The builder raises inside a worker, and the run dies
           without a word. It is reported: a notice in the thread of the
           trigger, and the summary of the alphas built so far.

    P.A.c  the scope holds fields, but fewer than the floor of the type.
           The alpha is skipped — not an error — but a run that skipped
           every one of them has to say why in its summary mail.
"""

from datetime import UTC

import pytest

import main
from Functions.notify.run_state import RunState
from Functions.notify.summary import RunSummary
from Functions.trigger.knobs import TriggerKnobs


def _a_start():
    """A moment the run could have started at, for the summary to read."""
    from datetime import datetime

    return datetime.now(UTC).isoformat(timespec="seconds")


class _FakeBuilder:
    """A catalog builder that holds nothing and needs no download."""

    class cache:
        @staticmethod
        def key(scope):
            return f"{scope['region']}_{scope['delay']}_{scope['universe']}"

    def __init__(self, *args, **kwargs):
        self.pairs = []
        self.scopes = []

    def needs_download(self):
        return False

    def run(self, data, scopes=None):
        return None


def _a_config():
    """The knobs the pipeline reads before it builds the scope pool."""
    return {
        "MIN_COVERAGE": 0.0,
        "MAX_VALUE_SCORE": None,
        "MIN_VALUE_SCORE": None,
        "REGION": [],
        "DELAY": [],
        "UNIVERSE": [],
        "MODE": "theme",
        "THEME_FIELD": [],
        "OPERATOR_LIMIT": 14,
        "JOIN_COST": 2,
        "POST_WRAPPERS": 1,
        "SUB_CATEGORY": [],
        "DATASET": [],
        "NEUTRALIZATION": [],
        "FIELD_COUNTS": (2,),
        "ALPHA_COUNT": 1,
        "WORKERS": 1,
    }


class _FakeExpressions:
    """The expression builder of the run: it holds the pools of a scope."""

    def __init__(self, *args, **kwargs):
        pass

    def pools_of(self, scope):
        return {"MATRIX": 100, "VECTOR": 20, "GROUP": 5}


# -- P.A.a: the pool that is empty -------------------------------------------

def test_a_scope_pool_that_is_empty_is_refused_at_the_mail():
    """ASI has no delay 0, so the three knobs leave no scope at all."""
    knobs, error = main.parse_mail_knobs("REGION=ASI\nDELAY=0")

    assert knobs is None
    assert error is not None
    assert "No scope left" in error


def test_the_refusal_names_the_region_that_was_lost():
    """The operator has to see WHICH region the knobs left nothing of."""
    _, error = main.parse_mail_knobs("REGION=ASI\nDELAY=0")

    assert error is not None
    assert "ASI" in error


def test_the_refusal_shows_the_scopes_the_region_does_have():
    """The operator needs to see what to write instead of guessing."""
    _, error = main.parse_mail_knobs("REGION=ASI\nDELAY=0")

    assert error is not None
    assert "ASI_1_TOP500" in error


def test_a_pool_that_is_not_empty_is_accepted():
    knobs, error = main.parse_mail_knobs("REGION=USA\nDELAY=1")

    assert error is None
    assert knobs is not None
    assert knobs["REGION"] == ["USA"]


def test_the_knobs_alone_are_not_the_check():
    """Three legal knobs can still leave no scope: the check is joint."""
    knobs, error = main.parse_mail_knobs("REGION=ASI")

    assert error is None

    _, error = main.parse_mail_knobs("REGION=ASI\nDELAY=0")

    assert error is not None


def test_a_universe_that_the_region_does_not_have_is_refused():
    """The universe narrows the pool too, not only the region and delay."""
    _, error = main.parse_mail_knobs("REGION=ASI\nUNIVERSE=TOP3000")

    assert error is not None
    assert "No scope left" in error


def test_the_regular_mode_empties_the_scope_knobs_before_the_check():
    """`MODE=regular` takes every region, so it is NOT refused.

    The mode is applied before the scope is checked: a mail that names a
    region together with `MODE=regular` asks for a run over every region,
    and the region it names is not what the run draws from.
    """
    knobs, error = main.parse_mail_knobs("MODE=regular\nREGION=ASI\nDELAY=0")

    assert error is None
    assert knobs is not None
    assert knobs["REGION"] == ["ASI"]


def test_the_check_of_the_scope_uses_the_mode_of_the_run():
    """The effective knobs are the ones the run will really use."""
    knobs = {"MODE": "regular", "REGION": ["ASI"], "DELAY": [0]}

    assert TriggerKnobs.validate_scope_pool(knobs) is None


def test_the_scope_pool_of_the_run_and_the_one_of_the_mail_agree():
    """The pool the watcher builds is the pool the run builds.

    They are read from the same snapshot of the scopes, so a mail that
    passes the check cannot fail in the run for the same reason.
    """
    pool, pruned = TriggerKnobs.scope_pool(["USA"], [1], ["TOP3000"])

    assert pool == ["USA_1_TOP3000"]
    assert pruned == []


def test_a_region_the_knobs_prune_is_reported():
    """A region whose scopes are all narrowed away is not dropped in silence.

    The pool is not empty (USA has a delay 0), so the mail is accepted —
    but ASI cannot be drawn from, and the run has to say so.
    """
    pool, pruned = TriggerKnobs.scope_pool(["ASI", "USA"], [0])

    assert "USA_0_TOP3000" in pool
    assert pruned == ["ASI"]


# -- P.A.b: the configuration the builder refuses ----------------------------

def test_a_scope_that_does_not_hold_the_theme_raises_in_the_builder():
    """The builder refuses a theme the scope does not have."""
    from Functions.generation.expression_builder import ExpressionBuilder

    class FakeCatalog:
        class cache:
            @staticmethod
            def key(scope):
                return f"{scope['region']}_{scope['delay']}_{scope['universe']}"

        @staticmethod
        def categories_of(scope, field_type, sub_category, dataset):
            return {}

    builder = ExpressionBuilder(FakeCatalog(), {"regions": [], "pairs_by_region": {},
                                                 "universes_by_pair": {}},
                                 ["model"], 14, 2, 1)

    with pytest.raises(ValueError, match="model"):
        builder._check_theme_field({"region": "USA", "delay": 1, "universe": "TOP3000"})


class _FakeNotify:
    """The notify bundle of a run, with the parts the pipeline touches."""

    class _RunState:
        reason = None
        skips = {}

        def attach(self, **kwargs):
            return None

    class _Counter:
        def used(self):
            return 1

        limit = 15

    def __init__(self, events=None):
        self.run_state = self._RunState()
        self.counter = self._Counter()
        self.events = events if events is not None else []
        self.tracker = object()
        self.mailer = self._Mailer(self.events)

    def guard_for(self, session):
        return object()

    class _Mailer:
        def __init__(self, events):
            self.events = events

        def send_notice(self, lines):
            self.events.append(("notice", list(lines)))

        def send_answer(self, lines):
            self.events.append(("answer", list(lines)))

        def send_summary(self, lines, attachments=None):
            self.events.append(("summary", list(lines)))


class _FakeLogic:
    """The run logic, with the scope pool replaced by a refusal.

    The steps before the scope pool are real ones (they are cheap), so the
    test reaches the refusal the way the run does.
    """

    @staticmethod
    def open_session(login):
        return object(), None

    @staticmethod
    def cached_session_expiry(login):
        return None, None

    @staticmethod
    def load_operators(data):
        return ["ts_sum"], "loaded"

    @staticmethod
    def soonest_cache_expiry(builder):
        return None

    @staticmethod
    def scope_pool(builder, region, delay=(), universe=()) -> dict:
        raise ValueError("No scope left: REGION=['ASI']")

    @staticmethod
    def drain_dispatcher(dispatcher, thread, event):
        return None


class _FakeDisplay:
    """The display of the run: it says what happened, and nothing is read."""

    @staticmethod
    def operators_loaded(operators):
        return None

    @staticmethod
    def operators_written(operators):
        return None

    @staticmethod
    def operators_unavailable():
        return None

    @staticmethod
    def cache_incomplete():
        return None

    @staticmethod
    def cache_complete():
        return None

    @staticmethod
    def cache_expiry(soonest, count):
        return None

    @staticmethod
    def session_countdown(expiry):
        return None

    @staticmethod
    def no_session():
        return None

    @staticmethod
    def pool(scope_key, pools, theme_field):
        return None

    @staticmethod
    def pruned_regions(regions, delays, universes):
        return None


def test_the_run_reports_a_configuration_error_and_still_writes_the_summary():
    """The run stops on a `ValueError`, but it does not stop in silence.

    The operator gets a notice, and the summary of the alphas that were
    built before the error.
    """
    from Functions.pipeline import RunPipeline

    events = []

    class FakeLogic(_FakeLogic):
        @staticmethod
        def scope_pool(builder, region, delay=(), universe=()):
            raise ValueError("THEME_FIELD=['model'] has no field in USA_1_TOP3000")

        @staticmethod
        def drain_dispatcher(dispatcher, thread, event):
            events.append(("drained", None))

    pipeline = RunPipeline(logic=FakeLogic, display=_FakeDisplay,
                           summary=lambda *a: events.append(("summary_called", None)),
                           builder_class=_FakeBuilder)
    notify = _FakeNotify(events)

    with pytest.raises(ValueError):
        pipeline.run(_a_config(), None, notify, True, None)

    assert any(name == "notice" for name, _ in events)
    assert any(name == "summary_called" for name, _ in events)


def test_an_offline_run_stops_after_the_catalog():
    """LOGIN_ALLOW off: the run completes the cache and simulates nothing.

    There is no session offline, so there is no dispatcher to start and no
    alpha to generate: the scope pool (and everything after it) must not be
    reached, even when it would raise.
    """
    from Functions.pipeline import RunPipeline

    events = []

    class OfflineLogic(_FakeLogic):
        @staticmethod
        def scope_pool(builder, region, delay=(), universe=()):
            raise AssertionError("the scope pool is past the offline stop")

        @staticmethod
        def generate_alphas(*args, **kwargs):
            raise AssertionError("no alpha is generated offline")

    pipeline = RunPipeline(logic=OfflineLogic, display=_FakeDisplay,
                           summary=lambda *a: None, builder_class=_FakeBuilder)

    pipeline.run(_a_config(), None, None, False, None)

    assert events == []


def test_the_run_drains_the_dispatcher_before_it_reports():
    """The simulations on the platform hold its slots: they are collected
    first, so the NEXT run does not pay a 429 for them.

    This is the P.A.b path: the scope pool is fine, and the builder
    refuses a theme the drawn scope does not hold — while the alphas are
    being generated, which is after the dispatcher exists.
    """
    from Functions.pipeline import RunPipeline

    events = []

    class FakeDispatcher:
        pass

    class FakeLogic(_FakeLogic):
        @staticmethod
        def scope_pool(builder, region, delay=(), universe=()):
            return {
                "regions": ["USA"],
                "pairs_by_region": {"USA": [
                    {"region": "USA", "delay": 1, "universes": ["TOP3000"]}]},
                "universes_by_pair": {("USA", 1): ["TOP3000"]},
                "pruned_regions": [],
            }

        @staticmethod
        def drain_dispatcher(dispatcher, thread, event):
            events.append(("drained", None))

        @staticmethod
        def start_dispatcher(guard, progress, mode="theme", sim_mode=None,
                             num_batch=None, transition_cache=None):
            return FakeDispatcher(), None, None

        @staticmethod
        def generate_alphas(*args, **kwargs):
            raise ValueError("THEME_FIELD=['model'] has no field in USA_1_TOP3000")

    pipeline = RunPipeline(logic=FakeLogic, display=_FakeDisplay,
                           summary=lambda *a: None, builder_class=_FakeBuilder,
                           expression_class=_FakeExpressions)
    notify = _FakeNotify(events)

    with pytest.raises(ValueError):
        pipeline.run(_a_config(), None, notify, True, None)

    names = [name for name, _ in events]
    assert "drained" in names
    assert names.index("drained") < names.index("notice")


def test_the_run_sends_a_notice_when_the_configuration_is_refused():
    """The operator hears about it in the thread of the trigger."""
    from Functions.pipeline import RunPipeline

    events = []

    pipeline = RunPipeline(logic=_FakeLogic, display=_FakeDisplay,
                           summary=lambda *a: None, builder_class=_FakeBuilder)
    notify = _FakeNotify(events)

    with pytest.raises(ValueError):
        pipeline.run(_a_config(), None, notify, True, None)

    notices = [lines for name, lines in events if name == "notice"]
    assert notices
    assert "ASI" in " ".join(notices[0])


def test_the_run_reports_a_scope_the_spa_store_cannot_serve():
    """`spa-regular`: a scope with no eligible table is a configuration error.

    The scope is resolved before the catalog, and that resolution has to be
    inside the run's error boundary: a `ValueError` it raises is the same kind
    of refusal as an empty scope pool, so the operator gets the notice and the
    summary instead of a run that dies in silence.
    """
    from Functions.pipeline import RunPipeline

    events = []

    class FakeLogic(_FakeLogic):
        @staticmethod
        def spa_scope(region, delay=(), universe=()):
            raise ValueError("No scope left for MODE=spa-regular: REGION=['GLB']")

        @staticmethod
        def drain_dispatcher(dispatcher, thread, event):
            events.append(("drained", None))

    pipeline = RunPipeline(logic=FakeLogic, display=_FakeDisplay,
                           summary=lambda *a: events.append(("summary_called", None)),
                           builder_class=_FakeBuilder)
    notify = _FakeNotify(events)
    config = _a_config()
    config["MODE"] = "spa-regular"

    with pytest.raises(ValueError):
        pipeline.run(config, None, notify, False, None)

    notices = [lines for name, lines in events if name == "notice"]
    assert notices
    assert "spa-regular" in " ".join(notices[0] or [])
    assert ("summary_called", None) in events


# -- P.A.c: the alphas that are skipped --------------------------------------

def test_the_run_state_counts_the_skipped_alphas():
    """The count of the skipped alphas is kept, per reason."""
    state = RunState()

    state.note_skip("no_fields_in_scope (USA_1_TOP3000)")
    state.note_skip("no_fields_in_scope (USA_1_TOP3000)")
    state.note_skip("pool_below_min_size (EUR_1_TOP400)")

    assert state.skipped_count == 3
    assert state.skips["no_fields_in_scope (USA_1_TOP3000)"] == 2


def test_the_summary_says_how_many_alphas_were_skipped():
    """A summary that says "0 alphas" and nothing else is the silence."""
    sent = []

    class FakeMailer:
        def send_summary(self, lines, attachments=None):
            sent.append(list(lines))

    class FakeRunState:
        reason = None
        skips = {"no_fields_in_scope (USA_1_TOP3000)": 45}
        skipped_count = 45

    class FakeNotify:
        run_state = FakeRunState()
        counter = type("C", (), {"used": lambda self: 1, "limit": 15})()

        def __init__(self):
            self.mailer = FakeMailer()

    class FakeGuard:
        refresh_count = 0
        count_401 = 0
        persona_failed = False

    RunSummary(FakeNotify(), None, FakeGuard(), _a_start()).mail()

    body = "\n".join(sent[0])
    assert "Alphas skipped: 45" in body
    assert "no_fields_in_scope (USA_1_TOP3000)" in body


def test_the_summary_says_nothing_about_skips_when_none_were_skipped():
    """A run that skipped nothing has no line about skipped alphas."""
    sent = []

    class FakeMailer:
        def send_summary(self, lines, attachments=None):
            sent.append(list(lines))

    class FakeRunState:
        reason = None
        skips = {}
        skipped_count = 0

    class FakeNotify:
        run_state = FakeRunState()
        counter = type("C", (), {"used": lambda self: 1, "limit": 15})()

        def __init__(self):
            self.mailer = FakeMailer()

    class FakeGuard:
        refresh_count = 0
        count_401 = 0
        persona_failed = False

    RunSummary(FakeNotify(), None, FakeGuard(), _a_start()).mail()

    assert "skip" not in "\n".join(sent[0]).lower()


def _a_builder_with_pools(sizes):
    """An expression builder whose scopes hold the given pool sizes.

    `sizes` maps a field type to the number of fields the draw sees in it.
    The size is looked up by the ARCHIVE the draw opened, so the fake
    cache has to remember which type it was opened for.
    """
    from Functions.generation.expression_builder import ExpressionBuilder

    class FakeCache:
        def __init__(self, field_type):
            self.field_type = field_type

        def close(self):
            pass

        @staticmethod
        def open(scope, field_type):
            return FakeCache(field_type)

    class FakeCatalog:
        cache = FakeCache

        def drawable_positions(self, cache, *args):
            import numpy as np

            return np.arange(sizes.get(cache.field_type, 0))

    return ExpressionBuilder(FakeCatalog(), {"regions": [], "pairs_by_region": {},
                                             "universes_by_pair": {}},
                             [], 14, 2, 1)


def test_the_worker_says_why_a_scope_could_not_serve_a_field():
    """The reason of a skip names the scope and the pools it holds."""
    builder = _a_builder_with_pools({"MATRIX": 2, "VECTOR": 2, "GROUP": 0})

    reason = builder.skip_reason({"region": "USA", "delay": 1, "universe": "TOP3000"})

    # MATRIX has 2 fields (above its floor of 1), VECTOR has 2 (below its
    # floor of 3): the scope CAN serve a field, so the reason is not
    # "no fields" but "the pool of the type that could not be served".
    assert reason.startswith("pool_below_min_size")
    assert "USA_1_TOP3000" in reason
    assert "MATRIX=2" in reason
    assert "VECTOR=2" in reason


def test_the_reason_of_a_skip_says_which_of_the_two_reasons_it_is():
    """The two reasons are different facts about the scope."""
    builder = _a_builder_with_pools({})

    reason = builder.skip_reason({"region": "USA", "delay": 1, "universe": "TOP3000"})

    assert reason.startswith("no_fields_in_scope")


def test_the_reason_of_a_skip_names_the_pool_the_draw_actually_sees():
    """The counts are the ones under the dataset filter, not the raw ones.

    The raw size of the archive would say "MATRIX=175" for a scope where
    the draw sees no MATRIX field at all — the reason has to name the
    pool that was actually too small.
    """
    builder = _a_builder_with_pools({"MATRIX": 0, "VECTOR": 1, "GROUP": 0})

    reason = builder.skip_reason({"region": "USA", "delay": 1, "universe": "TOP3000"})

    assert "MATRIX=0" in reason
    assert "VECTOR=1" in reason

