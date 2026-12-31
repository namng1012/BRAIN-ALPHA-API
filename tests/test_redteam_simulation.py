"""The red-team simulation: mail trigger, 100 fake alphas, cache and recipes.

The whole run is offline against `MockBrain` and lives in temporary folders:
no alpha, ledger, cache or mail state of the real machine is touched. The
alphas created on the fake platform are deleted at the end of the test.

The run has three stages over the same derived caches:

1. `regular` (uniform + exploration arms) teaches `weights.csv` and
   `operator_transitions.csv` from the `operators_ledger`, with recipes off;
2. `theme-regular` exploits both caches and builds recipes, without writing
   either cache;
3. `spa-regular` starts with `operator_transitions.csv` removed and must
   neither load nor recreate it.

Only `ExpressionBuilder` and `SubmitDispatcher` are the production code under
test; the catalog, display, mail and builder of the run are stand-ins.
"""

import sys
import threading
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from conftest import FakeLogin  # noqa: E402
from mock_brain import MockBrain  # noqa: E402
from test_mail_trigger import FakeImap  # noqa: E402
from test_run_lifecycle_mail import FakeMailer, FakeTracker, make_notify  # noqa: E402

import main  # noqa: E402
from Functions import constants as const  # noqa: E402
from Functions.auth.session_guard import SessionGuard  # noqa: E402
from Functions.evolve.operator_transition import (  # noqa: E402
    OperatorTransitionCache,
    encode_state,
)
from Functions.evolve.scoring import read_ledger_rows  # noqa: E402
from Functions.evolve.weight_cache import WeightCache  # noqa: E402
from Functions.generation import recipes_builders  # noqa: E402
from Functions.generation.expression_builder import ExpressionBuilder  # noqa: E402
from Functions.submit.dispatcher import SubmitDispatcher  # noqa: E402
from Functions.submit.result_store import ResultStore  # noqa: E402
from Functions.trigger.knobs import apply_mode  # noqa: E402

SCOPE = {"region": "GLB", "delay": 1, "universe": "MINVOL1M"}
SCOPE_POOL = {
    "regions": ["GLB"],
    "pairs_by_region": {"GLB": [{"region": "GLB", "delay": 1,
                                 "universes": ["MINVOL1M"]}]},
    "universes_by_pair": {("GLB", 1): ["MINVOL1M"]},
    "pruned_regions": [],
}


def _fields_frame():
    return pd.DataFrame([
        {"fieldid": f"f{i}", "type": "MATRIX", "field_description": f"f{i}",
         "categoryid": "model", "categoryname": "model",
         "subcategoryid": "s1", "subcategoryname": "s1",
         "datasetid": f"d{i % 5}", "datasetname": f"d{i % 5}",
         "dataset_valueScore": 1.0}
        for i in range(40)
    ])


class FakeCatalog:
    max_value_score = 4

    def __init__(self):
        self.cache = SimpleNamespace(
            key=lambda scope: "GLB_1_MINVOL1M",
            open=lambda *a: SimpleNamespace(close=lambda: None),
        )

    def categories_of(self, scope, field_type, sub_category=(), dataset=()):
        return {"model": 40}

    def subcategories_of(self, scope, field_type, category, sub_category=(),
                         dataset=(), exclude=()):
        return {"s1": 40}

    def datasets_of(self, scope, field_type, category, sub_category=(),
                    dataset=(), exclude=()):
        return {"d0": 8, "d1": 8, "d2": 8, "d3": 8, "d4": 8}

    def sample_field_ids(self, region, delay, universe, data_type, n, **kwargs):
        if data_type == "GROUP":
            return pd.DataFrame()
        return _fields_frame().sample(n=min(n, 40), replace=False)

    def drawable_positions(self, cache, *args, **kwargs):
        return pd.DataFrame({"i": range(40)})


class FakeDisplay:
    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class FakeBuilder:
    def __init__(self, *args, **kwargs):
        self.pairs = [{"region": "GLB", "delay": 1, "universes": ["MINVOL1M"]}]
        self.scopes = [SCOPE]
        self.cache = SimpleNamespace(
            key=lambda scope: "GLB_1_MINVOL1M",
            cached=lambda scope: {"paths": True},
            expires_in_seconds=lambda paths: 3600,
        )

    def needs_download(self):
        return False

    def run(self, data, scopes=None):
        pass


class MailTriggerStub:
    def __init__(self):
        self.overrides = []
        self.status_value = {"state": "idle", "started_at": None}

    def start(self, overrides=None):
        self.overrides.append(overrides or {})
        self.status_value = {"state": "running",
                             "started_at": "2026-12-31T00:00:00+07:00"}
        return True

    def stop(self):
        return False

    def status(self):
        return self.status_value


class RedTeamRun:
    def __init__(self, brain):
        self.brain = brain
        self.profiles = []
        self.chain_picks = []
        self.recipe_picks = []

    def _webmail(self, body, reset_mail_state, monkeypatch):
        if reset_mail_state:
            for name in ("mail_thread.json", "mail_handled.json", "mail_closed.json"):
                (const.STATE_DIR / name).unlink(missing_ok=True)
        trigger = MailTriggerStub()
        imap = FakeImap(["BRAIN RUN"], [body])
        watcher = main.MailTrigger(
            trigger=trigger,
            mailer_factory=lambda **kw: SimpleNamespace(
                send_answer=lambda lines: None, send=lambda *a, **kw: None))
        monkeypatch.setattr(watcher, "_connect", lambda: imap)
        assert watcher.poll_once(), f"webmail refused: {body}"
        return trigger.overrides[-1]

    def _start_dispatcher(self, guard, progress, mode="theme", sim_mode=None,
                          num_batch=None, transition_cache=None):
        dispatcher = SubmitDispatcher(
            SessionGuard(FakeLogin(self.brain.base_url), requests.Session()),
            slots=2, mode=mode, multi=True,
            store=ResultStore(mode=mode, results_root=const.RESULTS_DIR,
                              alpha_root=const.ALPHA_DIR),
            trace_path=const.MEASURED_TRACE_LOG_PATH,
            measured_log_path=const.MEASURED_LOG_PATH,
            transition_cache=transition_cache,
        )
        stop_event = threading.Event()
        thread = threading.Thread(target=dispatcher.run, args=(stop_event,),
                                  daemon=True)
        thread.start()
        return dispatcher, thread, stop_event

    def _generate_alphas(self, expressions, operators, dispatcher, progress,
                         online, field_counts, alpha_count, workers,
                         run_state=None, spa=None):
        original_chain_pick = expressions._chain_pick

        def counted_chain_pick(candidates, key_fn):
            chosen = original_chain_pick(candidates, key_fn)
            self.chain_picks.append((expressions.mode, chosen is not None))
            return chosen

        expressions._chain_pick = counted_chain_pick
        for i in range(alpha_count):
            arm = expressions.draw_arm()
            n_fields = min(field_counts[i % len(field_counts)],
                           expressions.operator_limit // 3) or 1
            field_types, field_ids, scope, field_meta = expressions.draw_fields(n_fields)
            profile = expressions.build(field_ids, field_types, max_wrappers=2,
                                        field_meta=field_meta, scope=scope)
            chain = profile["operator_chain"]
            if arm == "uniform":
                chain = [encode_state(expressions.START_STATE)] + list(chain)
            self.profiles.append((expressions.mode, chain, profile["expression"]))
            recipe = False
            if expressions.mode != "regular":
                recipe = recipes_builders.pick(
                    expressions, recipes_builders.UnaryRecipe.ALL,
                    [field_ids[0] if field_ids else "f0"],
                    budget=expressions.operator_limit, group_id=None,
                ) is not None
            self.recipe_picks.append((expressions.mode, recipe))
            dispatcher.enqueue({
                "payload": {"type": "REGULAR", "settings": profile["settings"],
                            "regular": profile["expression"]},
                "expression": profile["expression"],
                "description": f"redteam alpha {i + 1}",
                "scope": profile["scope"],
                "source": "original",
                "data_fields": profile["data"]["fields"],
                "settings": profile["settings"],
                "arm": arm,
                "operator_chain": chain,
                "operator_count": profile["operator_count"],
                "operator_count_effective": profile["operator_count_effective"],
            })

    @staticmethod
    def _close_dispatcher_input(dispatcher):
        if dispatcher is not None:
            dispatcher.close_input()

    @staticmethod
    def _drain_dispatcher(dispatcher, thread, stop_event):
        dispatcher.drain(timeout=180)
        stop_event.set()
        thread.join(timeout=20)
        dispatcher._flush_cache()

    @staticmethod
    def _scope_pool(builder, region_codes, delay_codes=(), universe_names=()):
        return SCOPE_POOL

    @staticmethod
    def _spa_scope(region_codes, delay_codes, universe_names):
        return (SCOPE, pd.DataFrame(), ["MINVOL1M"], ())

    @staticmethod
    def _open_session(login):
        return ("SESSION", None)

    @staticmethod
    def _no_expiry(*args, **kwargs):
        return None

    @staticmethod
    def _load_operators(data):
        return (["ts_mean", "rank", "add", "ts_delta"], "loaded")

    def stage(self, body, monkeypatch):
        knobs = self._webmail(body, reset_mail_state=True, monkeypatch=monkeypatch)
        cfg = {
            "MIN_COVERAGE": 0.8, "MAX_VALUE_SCORE": 4, "MIN_VALUE_SCORE": 1,
            "THEME_FIELD": [], "SUB_CATEGORY": [], "DATASET": [],
            "REGION": [], "DELAY": [], "UNIVERSE": [], "NEUTRALIZATION": [],
            "OPERATOR_LIMIT": 14, "JOIN_COST": 2, "POST_WRAPPERS": 1,
            "FIELD_COUNTS": (2, 3), "ALPHA_COUNT": 50, "WORKERS": 1,
            "MODE": "regular", "SIM_MODE": "multi", "NUM_BATCH": None,
        }
        cfg.update(knobs)
        cfg = apply_mode(cfg)
        from Functions.pipeline import RunPipeline
        logic = type("Logic", (), {
            "open_session": staticmethod(self._open_session),
            "soonest_cache_expiry": staticmethod(self._no_expiry),
            "cached_session_expiry": staticmethod(lambda login: (None, None)),
            "load_operators": staticmethod(self._load_operators),
            "scope_pool": staticmethod(self._scope_pool),
            "spa_scope": staticmethod(self._spa_scope),
            "start_dispatcher": self._start_dispatcher,
            "generate_alphas": self._generate_alphas,
            "close_dispatcher_input": staticmethod(self._close_dispatcher_input),
            "drain_dispatcher": staticmethod(self._drain_dispatcher),
        })

        def expression_factory(catalog, scope_pool, theme_field, operator_limit,
                               join_cost, post_wrappers, sub_category, dataset,
                               neutralization, cache=None, transition_cache=None):
            return ExpressionBuilder(
                FakeCatalog(), scope_pool, theme_field, operator_limit,
                join_cost, post_wrappers, sub_category, dataset, neutralization,
                cache=cache, transition_cache=transition_cache,
            )

        RunPipeline(
            logic=logic, display=FakeDisplay(), builder_class=FakeBuilder,
            expression_class=expression_factory, guard_class=lambda *a: None,
            summary=lambda *a: None,
        ).run(cfg, FakeLogin(self.brain.base_url),
              make_notify(FakeTracker(), FakeMailer()), True,
              "2026-12-31T00:00:00+00:00")
        return cfg


def test_mail_driven_simulation_teaches_caches_and_exploits_recipes(
        monkeypatch, tmp_path):
    root = tmp_path / "redteam"
    for folder in ("Evolve", "results", ".brain", "alphas", "SPAlphas"):
        (root / folder).mkdir(parents=True)
    monkeypatch.setattr(const, "EVOLVE_DIR", root / "Evolve")
    monkeypatch.setattr(const, "OPERATOR_TRANSITION_CACHE_PATH",
                        root / "Evolve" / "operator_transitions.csv")
    monkeypatch.setattr(const, "WEIGHTS_CACHE_PATH",
                        root / "Evolve" / "weights.csv")
    monkeypatch.setattr(const, "RESULTS_ROOT", root / "results")
    monkeypatch.setattr(const, "RESULTS_DIR", root / "results")
    monkeypatch.setattr(const, "ALPHA_DIR", root / "alphas")
    monkeypatch.setattr(const, "MEASURED_LOG_PATH",
                        root / "results" / "measured_alphas.jsonl")
    monkeypatch.setattr(const, "MEASURED_TRACE_LOG_PATH",
                        root / "results" / "measured_trace.log")
    monkeypatch.setattr(const, "STATE_DIR", root / ".brain")
    monkeypatch.setattr(const, "SPA_DIR", root / "SPAlphas")
    monkeypatch.setattr(const, "SUBMIT_RETRY_WAIT_SECONDS", 0)
    monkeypatch.setattr(const, "SUBMIT_FETCH_MAX_WAIT_SECONDS", 0)

    brain = MockBrain(plan={"sharpe": 2.4}).start()
    run = RedTeamRun(brain)
    created = []
    try:
        run.stage("MODE=regular\nALPHA_COUNT=50\nSIM_MODE=multi\n", monkeypatch)
        weights = WeightCache()
        weights.load()
        transitions = OperatorTransitionCache()
        transitions.load()
        assert len(read_ledger_rows()) == 50
        assert len(read_ledger_rows(prefix=const.OPERATORS_LEDGER_PREFIX)) == 50
        assert weights.size() > 0
        assert transitions.size() > 0
        assert not any(cooked for _, cooked in run.recipe_picks)
        assert not any(used for _, used in run.chain_picks)

        transitions_bytes = const.OPERATOR_TRANSITION_CACHE_PATH.read_bytes()
        weights_bytes = const.WEIGHTS_CACHE_PATH.read_bytes()
        run.stage("MODE=theme-regular\nALPHA_COUNT=50\nSIM_MODE=multi\n", monkeypatch)
        assert len(read_ledger_rows(prefix=const.OPERATORS_LEDGER_PREFIX)) == 100
        assert const.OPERATOR_TRANSITION_CACHE_PATH.read_bytes() == transitions_bytes
        assert const.WEIGHTS_CACHE_PATH.read_bytes() == weights_bytes
        assert Counter(run.recipe_picks)[("theme-regular", True)] == 50
        assert all(used for mode, used in run.chain_picks
                   if mode == "theme-regular")

        # spa-regular on a cold cache: no transition file is created or read.
        const.OPERATOR_TRANSITION_CACHE_PATH.unlink()
        run.stage("MODE=spa-regular\nALPHA_COUNT=10\nSIM_MODE=multi\n", monkeypatch)
        assert not const.OPERATOR_TRANSITION_CACHE_PATH.exists()
        assert not any(used for mode, used in run.chain_picks
                       if mode == "spa-regular")
    finally:
        created = list(brain._alphas)
        for alpha in created:
            response = requests.delete(f"{brain.base_url}/alphas/{alpha}")
            assert response.status_code == 200
            assert requests.get(f"{brain.base_url}/alphas/{alpha}").status_code == 404
        assert requests.delete(f"{brain.base_url}/alphas/{created[0]}").status_code == 404
        for sim_id in list(brain._simulations):
            response = requests.delete(f"{brain.base_url}/simulations/{sim_id}")
            assert response.status_code == 200
        assert brain._alphas == {}
        assert brain._simulations == {}
        assert brain.alive_count() == 0
        assert len(created) == 120
        assert brain.count("DELETE", "/alphas/") == len(created) + 1
        brain.stop()
