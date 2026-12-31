"""Tests of the operator-chain transition cache and its mode guards."""

import numpy as np
import pytest

from Functions import constants as const
from Functions.evolve.operator_transition import (
    MIN_ORDER_SAMPLES,
    OperatorTransitionCache,
    encode_state,
)
from Functions.generation.expression_builder import ExpressionBuilder

RNG = np.random.default_rng(0)
START = encode_state(ExpressionBuilder.START_STATE)
A = encode_state(("VEC_REDUCE", "REDUCE", None))
B = encode_state(("LEAF_WRAP", "SMOOTH", 1))
C = encode_state(("JOIN", "ARITH", None))
D = encode_state(("LEAF_WRAP", "RANK_MAP", 2))


def _row(arm="uniform", mode="regular", reward=None, chain=None,
         region="USA", delay=1, **extra):
    row = {
        "arm": arm, "mode": mode, "region": region, "delay": delay,
        "sharpe": 1.5, "fitness": 1.0, "turnover": 0.5,
        "long_count": 20, "short_count": 20,
        "fitness_train": 1.0, "fitness_test": 1.0,
    }
    if reward is not None:
        row["reward"] = reward
    if chain is not None:
        row["operator_chain"] = chain
    row.update(extra)
    return row


def test_observe_chain_one_vote_per_cell_and_incremental_moments(tmp_path):
    cache = OperatorTransitionCache(tmp_path / "operator_transitions.csv")
    # The same triple appears twice in one alpha -> one vote.
    cache.observe_chain([START, A, B, B, C], reward=2.0, r=1.0,
                        region="USA", delay=1)
    key = ("USA", "1", START, A, B)
    assert cache.stats(("USA", "1", START, A, B)) == (1, 2.0, 4.0, 1.0)
    assert ("USA", "1", A, B, B) in cache.rows
    assert ("USA", "1", B, B, C) in cache.rows

    # A second alpha on the same triple updates the moments incrementally.
    cache.observe(("USA", "1", START, A, B), 4.0, 1.0)
    n, mean, mean2, r = cache.stats(key)
    assert (n, mean, mean2, r) == (2, 3.0, 10.0, 1.0)
    assert cache.posterior(key) == (3.0, 1.0)


def test_write_and_load_roundtrip(tmp_path):
    path = tmp_path / "operator_transitions.csv"
    cache = OperatorTransitionCache(path)
    cache.observe_chain([START, A, B, C], reward=1.25, r=1.0,
                        region="USA", delay=1)
    assert cache.write() == path
    loaded = OperatorTransitionCache(path).load()
    assert loaded.rows == cache.rows
    assert loaded.size() == 2


def test_missing_file_is_neutral_prior(tmp_path):
    cache = OperatorTransitionCache(tmp_path / "missing.csv").load()
    assert cache.size() == 0
    assert cache.pick(("USA", "1", START, A), [B, D], RNG) in (B, D)


def test_bad_rows_in_file_are_ignored(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text(
        "region,delay,prev_state,state,next_state,n,mean_reward,mean_reward2,updated_at,r\n"
        "USA,1,a,b,c,not-a-number,0,0,,0\n"
        "USA,1,a,b,c,2,1.0,2.0,,1.0\n",
        encoding="utf-8",
    )
    cache = OperatorTransitionCache(path).load()
    assert cache.size() == 1
    assert cache.stats(("USA", "1", "a", "b", "c"))[0] == 2


def test_adaptive_order2_order1_uniform(tmp_path):
    cache = OperatorTransitionCache(tmp_path / "t.csv")
    context = ("USA", "1", START, A)
    candidates = [B, D]

    # Fewer than MIN_ORDER_SAMPLES on both candidates -> uniform fallback.
    for _ in range(MIN_ORDER_SAMPLES - 1):
        cache.observe(("USA", "1", START, A, B), 5.0)
        cache.observe(("USA", "1", START, A, D), 0.0)
    assert cache.size() == 2
    assert cache.pick(context, candidates, RNG) in candidates

    # Order 1 strong for B, order 2 strong for D: order 2 wins.
    for prev in ("X", "Y"):
        cache.observe(("USA", "1", prev, A, B), 100.0)
    for _ in range(MIN_ORDER_SAMPLES):
        cache.observe(("USA", "1", START, A, D), 100.0)
    assert cache.pick(context, candidates, RNG) == D

    # Order 2 absent, order 1 present -> order 1 wins.
    cache2 = OperatorTransitionCache(tmp_path / "t2.csv")
    for prev in ("X", "Y", "Z"):
        cache2.observe(("USA", "1", prev, A, B), 100.0)
    assert cache2.pick(context, candidates, RNG) == B


def test_probabilities_have_draw_floor(tmp_path):
    from Functions.evolve.weight_cache import DRAW_FLOOR

    cache = OperatorTransitionCache(tmp_path / "t.csv")
    cache.observe(("USA", "1", START, A, B), 1.0)
    cache.observe(("USA", "1", START, A, D), 1.0)
    probs = cache.probabilities(("USA", "1", START, A), [B, D], RNG)
    assert all(p >= DRAW_FLOOR / 2 for p in probs.values())
    assert sum(probs.values()) == pytest.approx(1.0)


def test_rebuild_from_ledger_gate(tmp_path):
    cache = OperatorTransitionCache(tmp_path / "t.csv")
    rows = [
        _row(chain=[START, A, B, C]),
        _row(chain=[START, A, B, C], arm="weighted"),
        _row(chain=[START, A, B, C], mode="theme"),
        _row(chain=None),
        _row(chain=[START, A, B, C], sharpe=None),  # NO_REWARD
    ]
    cache.rebuild_from_ledger(rows)
    assert cache.size() == 2
    assert cache.stats(("USA", "1", START, A, B))[0] == 1
    assert not (tmp_path / "t.csv").exists()


def test_builder_states_and_chain_extraction(tmp_path):
    builder = ExpressionBuilder.__new__(ExpressionBuilder)
    assert builder._state_of({"category": "VECTOR", "name": "vec_avg"},
                             "VEC_REDUCE") == ("VEC_REDUCE", "REDUCE", None)
    assert builder._state_of({"category": "MATRIX_UNARY", "name": "ts_mean",
                              "config": {"d": 10}}, "LEAF_WRAP") == (
                                  "LEAF_WRAP", "SMOOTH", 1)
    assert builder._state_of({"category": "MATRIX_BINARY", "name": "ts_corr"},
                             "JOIN") == ("JOIN", "TIME_SERIES", None)
    assert builder._state_of({"category": "GROUP", "name": "group_rank"},
                             "LEAF_WRAP") == ("LEAF_WRAP", "RANK", None)
    assert builder._state_of({"category": "VARIADIC", "name": "max"},
                             "JOIN") == ("JOIN", "EXTREME", None)

    tree = {
        "level": "post", "operators": [
            {"category": "MATRIX_UNARY", "name": "ts_mean", "config": {"d": 10}},
        ], "field": {}, "children": [
            {"level": "join", "operators": [
                {"category": "MATRIX_BINARY", "name": "add"}], "field": {},
             "children": [
                 {"level": "leaf", "operators": [
                     {"category": "VECTOR", "name": "vec_avg"}],
                  "field": {"fieldid": "f1", "type": "VECTOR"}, "children": []},
                 {"level": "leaf", "operators": [],
                  "field": {"fieldid": "rank(x)", "type": "EXPR"}, "children": []},
             ]},
        ],
    }
    chain = builder._chain_of_tree(tree)
    assert chain == [
        encode_state(("POST_WRAP", "SMOOTH", 1)),
        encode_state(("POST_WRAP", "ARITH", None)),
        encode_state(("POST_WRAP", "REDUCE", None)),
    ]


def _dispatcher(mode, cache):
    from Functions.submit.dispatcher import SubmitDispatcher

    return SubmitDispatcher(type("G", (), {"dead": False})(), slots=1,
                            mode=mode, multi=False,
                            transition_cache=cache)


def test_dispatcher_teaches_only_regular_uniform_measured(tmp_path):
    cache = OperatorTransitionCache(tmp_path / "t.csv")
    dispatcher = _dispatcher("regular", cache)
    chain = [START, A, B, C]
    dispatcher._update_transition_cache(_row(chain=chain))
    dispatcher._update_transition_cache(_row(chain=chain, arm="weighted"))
    dispatcher._update_transition_cache(_row(chain=chain, sharpe=None))
    assert cache.size() == 2
    dispatcher._flush_cache()
    assert (tmp_path / "t.csv").exists()


def test_dispatcher_never_writes_in_exploit_or_spa_modes(tmp_path):
    for mode in ("theme", "theme-regular", "spa-regular"):
        path = tmp_path / f"{mode}.csv"
        cache = OperatorTransitionCache(path)
        dispatcher = _dispatcher(mode, cache)
        dispatcher._update_transition_cache(_row(chain=[START, A, B, C]))
        dispatcher._flush_cache()
        assert cache.size() == 0, mode
        assert not path.exists(), mode


def test_recipes_disabled_in_regular_and_enabled_in_theme(monkeypatch):
    import Functions.generation.expression_builder as eb_mod

    recorded = []

    def fake_pick(builder, pool, fields, **kwargs):
        recorded.append(builder.mode)
        return None

    monkeypatch.setattr(eb_mod.recipes_builders, "pick", fake_pick)
    monkeypatch.setattr(eb_mod.IntegerSampler, "sample",
                        lambda bounds, scope, stream, **kw: 1
                        if stream == eb_mod.ExpressionBuilder.RECIPE_BRANCH_COIN_STREAM
                        else 0)
    builder = ExpressionBuilder.__new__(ExpressionBuilder)
    builder.mode = "regular"
    builder.group_id = None
    builder.operator_limit = 20
    builder.operator_limit = 20
    assert builder._leaf("f1", "MATRIX", 2, 5, ["ts_mean"], []) is not None
    assert recorded == []  # coin drawn, recipe branch skipped
    recorded.clear()
    builder.mode = "theme"
    assert builder._leaf("f1", "MATRIX", 2, 5, ["ts_mean"], []) is not None
    assert recorded == ["theme"]


def test_cold_start_exploit_mode_never_creates_file(tmp_path, monkeypatch):
    from Functions import pipeline

    monkeypatch.setattr(const, "OPERATOR_TRANSITION_CACHE_PATH",
                        tmp_path / "operator_transitions.csv")
    monkeypatch.setattr(pipeline, "read_ledger_rows", lambda prefix=None: [
        _row(chain=[START, A, B, C]),
    ] if prefix == const.OPERATORS_LEDGER_PREFIX else [])
    for mode in ("theme", "theme-regular"):
        cache = pipeline.OperatorTransitionCache()
        if cache.path.exists():
            cache.path.unlink()
        if cache.path.exists():
            cache.load()
        else:
            cache.rebuild_from_ledger(
                pipeline.read_ledger_rows(prefix=const.OPERATORS_LEDGER_PREFIX))
            if mode not in const.EXPLOIT_MODES:
                cache.write()
        assert cache.size() > 0
        assert not cache.path.exists()


def test_operators_ledger_cold_start_is_created_with_os_path_exists(
        tmp_path, monkeypatch):
    """A run on a fresh folder creates the monthly operators ledger at once."""
    from Functions.evolve.ledger import (
        append_operators_ledger_row,
        ensure_operators_ledger,
        operators_ledger_path,
    )

    monkeypatch.setattr(const, "EVOLVE_DIR", tmp_path / "Evolve")
    path = operators_ledger_path()
    assert not path.exists()

    created = ensure_operators_ledger()
    assert created == path
    assert path.exists()
    assert path.read_text(encoding="utf-8") == ""

    append_operators_ledger_row(_row(chain=[START, A, B, C]))
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1
    assert ensure_operators_ledger() == path
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1


def test_dispatcher_writes_chain_to_operators_ledger_only(tmp_path, monkeypatch):
    """Field ledger keeps its old shape; operator_chain lives in its own ledger."""
    from Functions.evolve.ledger import append_operators_ledger_row
    from Functions.evolve.scoring import read_ledger_rows

    monkeypatch.setattr(const, "EVOLVE_DIR", tmp_path / "Evolve")
    cache = OperatorTransitionCache(tmp_path / "operator_transitions.csv")
    dispatcher = _dispatcher("regular", cache)
    chain = [START, A, B, C]
    dispatcher._update_transition_cache(_row(chain=chain))
    append_operators_ledger_row(_row(chain=chain))

    field_rows = read_ledger_rows()
    operator_rows = read_ledger_rows(prefix=const.OPERATORS_LEDGER_PREFIX)
    assert field_rows == []
    assert len(operator_rows) == 1
    assert operator_rows[0]["operator_chain"] == chain

    rebuilt = OperatorTransitionCache().rebuild_from_ledger()
    assert rebuilt.size() == 2
    assert rebuilt.stats(("USA", "1", START, A, B))[0] == 1
