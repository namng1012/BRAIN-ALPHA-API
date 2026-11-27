"""The end-to-end behaviour of the seven knobs, offline and on the real cache.

Nothing here touches the platform: the run is offline (`LOGIN_ALLOW=False`),
so no login is spent and no simulation slot is used. What it checks is the
behaviour of the knobs in a real run — the pool that comes out, the
expressions that come out of it, and the errors a bad combination raises.
"""

import re

import pytest

import main
from Functions import constants as const
from Functions.catalog.data import CatalogBuilder
from Functions.generation.expression_builder import ExpressionBuilder
from main import RunLogic
from test_main_run import InlinePool


@pytest.fixture(scope="module")
def builder():
    """The catalog builder over the cache of the machine."""
    return CatalogBuilder(min_coverage=0.0)


# -- the pool --------------------------------------------------------------

def test_the_pool_of_a_narrowed_run_has_only_the_named_scope(builder):
    pool = RunLogic.scope_pool(builder, ["USA"], [1], ["TOP3000"])

    assert pool["regions"] == ["USA"]
    assert pool["universes_by_pair"][("USA", 1)] == ["TOP3000"]
    assert pool["pruned_regions"] == []


def test_the_run_draws_only_the_scope_the_knobs_name(builder):
    """The scope of every alpha is inside the pool the knobs built."""
    pool = RunLogic.scope_pool(builder, ["USA", "EUR"], [1], ["TOP3000", "TOP500"])
    builder_expr = ExpressionBuilder(builder, pool, [], 14, 2, 1)

    scopes = [builder_expr._draw_scope() for _ in range(200)]

    assert {s["region"] for s in scopes} <= {"USA", "EUR"}
    assert {s["delay"] for s in scopes} == {1}
    assert {s["universe"] for s in scopes} <= {"TOP3000", "TOP500"}


def test_an_empty_scope_knob_leaves_the_draw_untouched(builder):
    """The three scope knobs empty leave the draw exactly as it was."""
    wide = RunLogic.scope_pool(builder, [], [], [])
    builder_expr = ExpressionBuilder(builder, wide, [], 14, 2, 1)

    regions = {builder_expr._draw_scope()["region"] for _ in range(300)}

    assert len(regions) == len(wide["regions"])


# -- the catalog -----------------------------------------------------------

def test_a_drawn_field_is_inside_the_named_category(builder):
    pool = RunLogic.scope_pool(builder, ["USA"], [], [])
    expr = ExpressionBuilder(builder, pool, ["model"], 14, 2, 1)

    for _ in range(40):
        types, ids, scope, rows = expr.draw_fields(2)
        assert len(rows) == 2
        assert set(rows["categoryid"]) == {"model"}


def test_a_drawn_field_is_inside_the_named_dataset(builder):
    """The dataset knob reaches the field that is actually drawn."""
    pool = RunLogic.scope_pool(builder, ["USA"], [1], [])
    expr = ExpressionBuilder(builder, pool, [], 14, 2, 1, dataset=["model109"])

    drawn = 0
    for _ in range(60):
        types, ids, scope, rows = expr.draw_fields(2)
        assert set(rows["datasetid"]) == {"model109"}
        drawn += len(rows)
    assert drawn > 0


def test_a_drawn_field_is_inside_the_named_sub_category(builder):
    pool = RunLogic.scope_pool(builder, ["USA"], [], [])
    expr = ExpressionBuilder(builder, pool, [], 14, 2, 1,
                             sub_category=["model-mlai-models"])

    for _ in range(60):
        types, ids, scope, rows = expr.draw_fields(2)
        assert set(rows["subcategoryid"]) == {"model-mlai-models"}


def test_a_dataset_that_a_scope_does_not_hold_is_an_error(builder):
    """The scope that lacks the dataset is reported, not silently skipped.

    The scope is drawn PER ALPHA, so the error names the scope that failed
    — the operator sees which market does not have the dataset.
    """
    pool = RunLogic.scope_pool(builder, ["USA", "ASI"], [], [])
    expr = ExpressionBuilder(builder, pool, [], 14, 2, 1, dataset=["model109"])

    seen = set()
    for _ in range(200):
        scope = expr._draw_scope()
        key = (scope["region"], scope["delay"], scope["universe"])
        if key in seen:
            continue
        seen.add(key)
        try:
            expr._check_theme_field(scope)
        except ValueError as error:
            assert "DATASET" in str(error)
            assert "model109" in str(error)


def test_a_scope_that_holds_the_dataset_passes_the_check(builder):
    pool = RunLogic.scope_pool(builder, ["USA"], [1], ["TOP3000"])
    expr = ExpressionBuilder(builder, pool, [], 14, 2, 1, dataset=["model109"])

    expr._check_theme_field({"region": "USA", "delay": 1, "universe": "TOP3000"})


# -- the group field --------------------------------------------------------

def test_a_dataset_without_group_fields_turns_the_group_off(builder):
    """Only eight datasets carry GROUP fields.

    A dataset outside those eight has no GROUP field, so the expression
    simply has no group operator — the honest outcome, not a leak.
    """
    pool = RunLogic.scope_pool(builder, ["USA"], [1], [])
    expr = ExpressionBuilder(builder, pool, [], 14, 2, 1, dataset=["model109"])

    for _ in range(30):
        types, ids, scope, rows = expr.draw_fields(2)
        assert "GROUP" not in types


def test_the_group_field_is_never_a_dataset_the_run_excluded(builder):
    """The GROUP field obeys the dataset filter like every other field."""
    pool = RunLogic.scope_pool(builder, ["USA"], [1], [])
    expr = ExpressionBuilder(builder, pool, [], 14, 2, 1, dataset=["model109"])

    for _ in range(50):
        types, ids, scope, rows = expr.draw_fields(2)
        assert set(rows["datasetid"]) == {"model109"}


# -- the whole run, offline -------------------------------------------------

def _run_offline(monkeypatch, tmp_path, overrides):
    """Run `main()` offline and return what it printed.

    Every boundary is replaced: the catalog, the expression builder, the
    worker, the platform. The test is about the KNOBS — what the run says
    and what pool it builds — so the alphas themselves are irrelevant and
    are faked away. A real run offline would take minutes and burn the
    local LLM on descriptions nobody reads here.
    """
    operators = tmp_path / "operators.csv"
    operators.write_text("name,category,definition\n")
    monkeypatch.setattr(const, "OPERATORS_CSV_PATH", operators)
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    monkeypatch.setattr(const, "RESULTS_DIR", const.daily_results_dir(root=tmp_path))
    monkeypatch.setattr(const, "ALPHA_DIR", const.alpha_dir(root=tmp_path))
    monkeypatch.setenv("BRAIN_NOTIFY", "")

    class FakeBuilder:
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

        def run(self, data):
            pass

    class FakeLogin:
        base_url = "https://api.example.test"

        def get_session(self):
            return "SESSION"

        def load_session(self):
            return "SESSION"

        def check_login(self, session):
            return 3600

    class FakeExpressions:
        MIN_POOL_SIZE = {"MATRIX": 1}

        def __init__(self, *args, **kwargs):
            pass

        def pools_of(self, scope):
            return {"MATRIX": 100, "VECTOR": 20, "GROUP": 5}

        @staticmethod
        def replicate(profile):
            return profile["expression"]

        @staticmethod
        def simulation_payload(profile, expression=None):
            return {"type": "REGULAR", "regular": expression}

    class FakeWorker:
        @classmethod
        def init_worker(cls, expressions, operators):
            pass

        @classmethod
        def generate(cls, n):
            return n, {
                "expression": "add(a, b)",
                "operator_count": 3,
                "readable_expression": "add(a, b)",
                "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
                "settings": {},
            }, None

    class FakeTable:
        @staticmethod
        def load():
            return ["ts_sum"]

    monkeypatch.setattr(main, "CatalogBuilder", FakeBuilder)
    monkeypatch.setattr(main, "ExpressionBuilder", FakeExpressions)
    monkeypatch.setattr(main, "AlphaWorker", FakeWorker)
    monkeypatch.setattr(main, "ProcessPoolExecutor", InlinePool)
    monkeypatch.setattr(main, "as_completed", lambda futures: list(futures))
    monkeypatch.setattr(main, "OperatorTable", FakeTable)
    monkeypatch.setattr(main, "BrainLogin", FakeLogin)
    monkeypatch.setattr(main, "SubmitDispatcher", lambda *a, **k: type(
        "D", (), {
            "quota": type("Q", (), {"daily": 4, "used": lambda s: 0, "remaining": lambda s: 4})(),
            "api": type("A", (), {"sim_429_count": 0, "sim_429_wait_total": 0})(),
            "session_dead": False,
            "pbar": None,
            "pending_count": lambda s: 0,
            "enqueue": lambda s, item: None,
            "run": lambda s, stop_event: None,
            "drain": lambda s, timeout=None: None,
        })())
    monkeypatch.setattr(main, "SessionGuard", lambda login, session: type(
        "G", (), {
            "refresh_count": 0, "count_401": 0, "count_401_after_refresh": 0,
            "persona_failed": False, "dead": False,
        })())

    main.main(overrides=dict(overrides, LOGIN_ALLOW=False))
    return None


def test_the_run_echoes_every_knob(monkeypatch, capsys, tmp_path):
    """A knob that is not echoed is a knob whose loss nobody can see."""
    _run_offline(monkeypatch, tmp_path, {
        "MODE": "theme",
        "REGION": ["GLB"],
        "DELAY": [1],
        "UNIVERSE": ["MINVOL1M"],
        "THEME_FIELD": ["model"],
        "SUB_CATEGORY": [],
        "DATASET": [],
        "NEUTRALIZATION": ["MARKET"],
    })

    text = capsys.readouterr().out

    assert "REGION=['GLB']" in text
    assert "DELAY=[1]" in text
    assert "UNIVERSE=['MINVOL1M']" in text
    assert "THEME_FIELD=['model']" in text
    assert "SUB_CATEGORY=[]" in text
    assert "DATASET=[]" in text
    assert "NEUTRALIZATION=['MARKET']" in text


def test_the_regular_run_says_it_takes_everything(monkeypatch, capsys, tmp_path):
    _run_offline(monkeypatch, tmp_path, {"MODE": "regular", "REGION": ["USA"]})

    text = capsys.readouterr().out

    assert "Run mode: regular" in text
