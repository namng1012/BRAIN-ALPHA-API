"""Offline webmail scenarios for the operator-transition chain, one per mode."""

import pytest

import main
from Functions import constants as const
from Functions.evolve.operator_transition import OperatorTransitionCache, encode_state
from Functions.generation.expression_builder import ExpressionBuilder as Builder
from Functions.pipeline import RunPipeline
from Functions.submit.dispatcher import SubmitDispatcher
from tests.test_mail_trigger import FakeTrigger, make_watcher
from tests.test_run_lifecycle_mail import FakeMailer, FakeTracker, make_notify

START = encode_state(Builder.START_STATE)
A = encode_state(("VEC_REDUCE", "REDUCE", None))
B = encode_state(("LEAF_WRAP", "SMOOTH", 1))
C = encode_state(("JOIN", "ARITH", None))
CHAIN = [START, A, B, C]


class _Trigger(FakeTrigger):
    def __init__(self):
        super().__init__()
        self.answers = []

    def status(self):
        return {"state": "idle", "started_at": "2026-12-31T00:00:00+07:00"}


def _send_webmail(monkeypatch, body, tmp_path):
    """Send `BRAIN RUN` with `body` via the real `MailTrigger.poll_once`."""
    monkeypatch.setattr(const, "STATE_DIR", tmp_path / ".brain")
    trigger = _Trigger()
    mailer = type("M", (), {
        "send_answer": lambda self, lines: trigger.answers.append(lines),
        "stop": lambda self: None,
    })()
    watcher, _ = make_watcher(
        monkeypatch, ["BRAIN RUN"], trigger, bodies=[body],
        mailer_factory=lambda **kw: mailer,
    )
    started = watcher.poll_once()
    return trigger, started


class _Display:
    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class _Logic:
    expressions: _Expressions | None = None
    dispatcher: SubmitDispatcher | None = None

    @staticmethod
    def soonest_cache_expiry(builder):
        return None

    @staticmethod
    def open_session(login):
        return ("SESSION", None)

    @staticmethod
    def cached_session_expiry(login):
        return (None, None)

    @staticmethod
    def load_operators(data):
        return (["ts_sum"], "loaded")

    @staticmethod
    def spa_scope(region, delay, universe):
        return ({"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
                [], ["MINVOL1M"])

    @staticmethod
    def scope_pool(builder, region, delay=(), universe=()):
        return {
            "regions": ["GLB"],
            "pairs_by_region": {"GLB": [
                {"region": "GLB", "delay": 1, "universes": ["MINVOL1M"]}]},
            "universes_by_pair": {("GLB", 1): ["MINVOL1M"]},
            "pruned_regions": [],
        }

    @classmethod
    def start_dispatcher(cls, guard, progress, mode="theme", sim_mode=None,
                         num_batch=None, transition_cache=None):
        cls.dispatcher = SubmitDispatcher(
            guard, slots=1, mode=mode, multi=False,
            transition_cache=transition_cache,
        )
        return cls.dispatcher, None, None

    @classmethod
    def generate_alphas(cls, expressions, operators, dispatcher, progress,
                        online, field_counts, alpha_count, workers,
                        run_state=None, spa=None):
        cls.expressions = expressions
        dispatcher._write_ledger({
            "arm": "uniform", "operator_chain": CHAIN,
            "data_fields": [], "settings": {},
            "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        }, {
            "sharpe": 1.5, "fitness": 1.0, "turnover": 0.5,
            "returns": 0.1, "drawdown": 0.05, "margin": 0.01,
            "long_count": 20, "short_count": 20,
            "fitness_train": 1.0, "fitness_test": 1.0,
        }, "success", "ALPHA_WEBMAIL_1")

    @staticmethod
    def close_dispatcher_input(dispatcher):
        pass

    @staticmethod
    def drain_dispatcher(dispatcher, thread, stop_event):
        dispatcher._flush_cache()


class _Builder:
    def __init__(self, *args, **kwargs):
        self.pairs = [{"region": "GLB", "delay": 1, "universes": ["MINVOL1M"]}]
        self.scopes = [{"region": "GLB", "delay": 1, "universe": "MINVOL1M"}]
        self.cache = type("C", (), {
            "key": lambda self, scope: "GLB_1_MINVOL1M",
            "cached": lambda self, scope: {"paths": True},
            "expires_in_seconds": lambda self, paths: 3600,
        })()

    def needs_download(self):
        return False

    def run(self, data, scopes=None):
        pass


class _Expressions:
    MIN_POOL_SIZE = {"MATRIX": 1}

    def __init__(self, *args, **kwargs):
        self.mode: str | None = None
        self.transition_cache: OperatorTransitionCache | None = None

    def pools_of(self, scope):
        return {"MATRIX": 100, "VECTOR": 20, "GROUP": 5}


def _config(knobs):
    config = {
        "MIN_COVERAGE": 0.8, "MAX_VALUE_SCORE": 4, "MIN_VALUE_SCORE": 1,
        "THEME_FIELD": [], "SUB_CATEGORY": [], "DATASET": [],
        "REGION": [], "DELAY": [], "UNIVERSE": [], "NEUTRALIZATION": [],
        "OPERATOR_LIMIT": 14, "JOIN_COST": 2, "POST_WRAPPERS": 1,
        "FIELD_COUNTS": (2, 3), "ALPHA_COUNT": 45, "WORKERS": 2,
        "MODE": "regular",
    }
    config.update(knobs)
    main.RunLogic.apply_mode(config)
    return config


def _run_webmail(monkeypatch, tmp_path, body):
    monkeypatch.setattr(const, "EVOLVE_DIR", tmp_path / "Evolve")
    monkeypatch.setattr(const, "OPERATOR_TRANSITION_CACHE_PATH",
                        tmp_path / "Evolve" / "operator_transitions.csv")
    monkeypatch.setattr(const, "STATE_DIR", tmp_path / ".brain")
    for name in ("mail_thread.json", "mail_handled.json", "mail_closed.json"):
        (tmp_path / ".brain" / name).unlink(missing_ok=True)
    monkeypatch.setattr(const, "SPA_DIR", tmp_path / "SPAlphas")
    (tmp_path / "SPAlphas" / "GLB_1_MINVOL1M").mkdir(parents=True, exist_ok=True)
    (tmp_path / "SPAlphas" / "GLB_1_MINVOL1M" / "count.txt").write_text(
        str(const.SPA_MIN_LEGS), encoding="utf-8")
    trigger, started = _send_webmail(monkeypatch, body, tmp_path)
    assert started is True
    config = _config(trigger.overrides[-1])
    notify = make_notify(FakeTracker(), FakeMailer())
    RunPipeline(
        logic=_Logic, display=_Display(), builder_class=_Builder,
        expression_class=_Expressions, guard_class=lambda *a: None,
        summary=lambda *a: None,
    ).run(config, FakeTracker(), notify, True, "2026-12-31T00:00:00+00:00")
    assert _Logic.expressions is not None
    assert _Logic.dispatcher is not None
    return config, _Logic.expressions, _Logic.dispatcher


@pytest.mark.parametrize("mode", ["regular", "theme", "theme-regular", "spa-regular"])
def test_webmail_mode_reaches_the_pipeline(monkeypatch, tmp_path, mode):
    config, _, _ = _run_webmail(monkeypatch, tmp_path, f"MODE={mode}\n")
    assert config["MODE"] == mode


def test_webmail_regular_cold_start_teaches_and_writes(monkeypatch, tmp_path):
    _, expressions, dispatcher = _run_webmail(monkeypatch, tmp_path, "MODE=regular\n")
    cache = expressions.transition_cache
    assert cache is not None
    assert cache is dispatcher.transition_cache
    assert cache.size() == 2
    assert cache.stats(("GLB", "1", START, A, B))[0] == 1
    assert const.OPERATOR_TRANSITION_CACHE_PATH.exists()


@pytest.mark.parametrize("mode", ["theme", "theme-regular"])
def test_webmail_exploit_cold_start_rebuilds_in_ram_without_file(
        monkeypatch, tmp_path, mode):
    from Functions.evolve.ledger import append_operators_ledger_row
    monkeypatch.setattr(const, "EVOLVE_DIR", tmp_path / "Evolve")
    append_operators_ledger_row({
        "arm": "uniform", "mode": "regular", "region": "GLB", "delay": 1,
        "operator_chain": CHAIN, "outcome": "success", "sharpe": 1.5,
        "fitness": 1.0, "turnover": 0.5, "long_count": 20, "short_count": 20,
        "fitness_train": 1.0, "fitness_test": 1.0,
    })
    _, expressions, _ = _run_webmail(monkeypatch, tmp_path, f"MODE={mode}\n")
    cache = expressions.transition_cache
    assert cache is not None
    assert cache.size() == 2
    assert not const.OPERATOR_TRANSITION_CACHE_PATH.exists()
    assert cache.stats(("GLB", "1", START, A, B))[0] == 1


@pytest.mark.parametrize("mode", ["theme", "theme-regular"])
def test_webmail_exploit_cold_start_without_ledger_does_nothing(
        monkeypatch, tmp_path, mode):
    _, expressions, _ = _run_webmail(monkeypatch, tmp_path, f"MODE={mode}\n")
    assert expressions.transition_cache is not None
    assert expressions.transition_cache.size() == 0
    assert not const.OPERATOR_TRANSITION_CACHE_PATH.exists()


def test_webmail_spa_regular_touches_nothing(monkeypatch, tmp_path):
    _, expressions, dispatcher = _run_webmail(monkeypatch, tmp_path,
                                              "MODE=spa-regular\n")
    assert expressions.transition_cache is None
    assert dispatcher.transition_cache is None
    assert not const.OPERATOR_TRANSITION_CACHE_PATH.exists()


def test_webmail_regular_then_theme_hands_over_the_file(monkeypatch, tmp_path):
    _, first_expr, _ = _run_webmail(monkeypatch, tmp_path, "MODE=regular\n")
    path = const.OPERATOR_TRANSITION_CACHE_PATH
    assert path.exists()
    assert first_expr.transition_cache is not None
    first_size = first_expr.transition_cache.size()
    before = path.read_text(encoding="utf-8")

    _, second_expr, _ = _run_webmail(monkeypatch, tmp_path, "MODE=theme\n")
    assert second_expr.transition_cache is not None
    assert second_expr.transition_cache.size() == first_size
    assert path.read_text(encoding="utf-8") == before


def test_webmail_invalid_mode_starts_no_run(monkeypatch, tmp_path):
    trigger, started = _send_webmail(monkeypatch, "MODE=unknown\n", tmp_path)
    assert started is False
    assert trigger.calls == 0
    assert any("Cannot run" in "\n".join(a) for a in trigger.answers)
