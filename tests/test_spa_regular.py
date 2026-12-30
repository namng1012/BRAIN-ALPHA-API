"""The mode `spa-regular`: blends of the alphas the SPA store already holds.

Four decisions are protected here, and each of them is a way the mode can turn
into something it is not.

The first is ISOLATION. A run of this mode must not write its alphas back into
`SPAlphas/` (a blend of blends would let the store feed itself) and must not
write the evolve ledger (its alphas were not drawn from fields, so they teach
the cache of the draw nothing about a dataset).

The second is the FLOOR. A table below `SPA_MIN_LEGS` measured alphas offers
too few distinct blends for the slots the run would spend on them, so the scope
is refused before a simulation is posted — with a message that says which of
the three reasons it was.

The third is the PIN. The scope is chosen once per run, not per alpha: the
platform locks the (region, delay) of a batch, and the row index of a table is
the handle a blend is replayed from.

The fourth is the SHAPE. A blend has no `tree`, so `replicate` cannot rebuild
it, and the deterministic description reads `levels` — which a blend therefore
has to carry, built from the parse of its own text.
"""

import pytest

from Functions import constants as const
from Functions.generation.secondary import SecondaryExpressionBuilder
from Functions.submit.result_store import ResultStore
from Functions.submit.spa_store import SpaStore, spa_pool, spa_pool_error
from Functions.trigger.knobs import MODE_SPA_REGULAR, apply_mode, canonical_mode

SCOPE = {"region": "ASI", "delay": 1, "universe": "MINVOL1M"}

PAIRS = [
    {"region": "ASI", "delay": 1, "universes": ["MINVOL1M", "TOP500"]},
    {"region": "USA", "delay": 1, "universes": ["TOP500"]},
]


def _fill(root, name, count, sharpe=1.9):
    """Write `count` distinct alphas into one table of a store."""
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    region, delay, universe = name.split("_")
    store = SpaStore(root=root)
    for index in range(count):
        store.append(
            {"region": region, "delay": int(delay), "universe": universe},
            sharpe, 1.2, f"rank(close) + {index}",
            long_count=260, short_count=270,
            fitness_train=1.0, fitness_test=1.0,
        )
    store.close()


# -- the mode is a mode ----------------------------------------------------


def test_the_mode_is_a_mode_of_a_run():
    assert MODE_SPA_REGULAR == "spa-regular"
    assert canonical_mode("spa_regular") == MODE_SPA_REGULAR


def test_the_mode_scores_by_the_platform_limit():
    assert const.MODE_SHARPE_THRESHOLDS["spa-regular"] == {0: 2.69, 1: 1.58}
    assert const.sharpe_threshold("spa-regular", 1) == 1.58
    assert const.sharpe_threshold("spa-regular", 0, region="CHN") == 3.49


def test_the_mode_has_its_own_branches():
    assert const.potential_branch("spa-regular", 0) == "spa_regular_potential_D0"
    assert const.potential_branch("spa-regular", 1) == "spa_regular_potential_D1"
    assert "spa_regular_potential_D1" in const.all_branches()


def test_the_mode_posts_in_batches():
    assert "spa-regular" in const.MULTI_SIMULATION_MODES


# -- the knobs -------------------------------------------------------------


def test_the_mode_keeps_the_scope_knobs_and_empties_the_field_knobs():
    """A blend reads no field, so the three field knobs have nothing to narrow.

    The scope knobs stay: the store is read per scope, and the operator names
    the market the run blends in.
    """
    config = apply_mode({
        "MODE": "spa-regular",
        "REGION": ["ASI"], "DELAY": [1], "UNIVERSE": ["MINVOL1M"],
        "THEME_FIELD": ["pv"], "SUB_CATEGORY": ["pv1"], "DATASET": ["pv1"],
        "FIELD_COUNTS": (2, 3), "ALPHA_COUNT": 40,
    })
    assert config["REGION"] == ["ASI"]
    assert config["DELAY"] == [1]
    assert config["UNIVERSE"] == ["MINVOL1M"]
    assert config["THEME_FIELD"] == []
    assert config["SUB_CATEGORY"] == []
    assert config["DATASET"] == []
    assert config["FIELD_COUNTS"] == (1,)


def test_the_mode_neutralization_is_left_alone():
    """`NEUTRALIZATION` is a setting of the measurement, not a filter of a draw."""
    config = apply_mode({"MODE": "spa-regular", "NEUTRALIZATION": ["MARKET"]})
    assert config["NEUTRALIZATION"] == ["MARKET"]


def test_the_neutralization_knob_reaches_the_blend():
    """A forced neutralization is the one the blend is measured with."""
    builder = SecondaryExpressionBuilder(
        SCOPE, None, None, rows=ROWS, neutralization=["MARKET"],
    )
    profile = builder.build(ROWS)
    assert profile["settings"]["neutralization"] == "MARKET"


def test_a_second_entry_of_field_counts_is_refused():
    """One blend is one alpha, so a second entry would only multiply the total."""
    from Functions.trigger.knobs import TriggerKnobs

    _, error = TriggerKnobs.parse("MODE=spa-regular\nREGION=ASI\nFIELD_COUNTS=2")
    assert error is not None
    assert "FIELD_COUNTS" in error


# -- the pool --------------------------------------------------------------


def test_only_a_table_at_the_floor_is_eligible(tmp_path):
    _fill(tmp_path, "ASI_1_MINVOL1M", const.SPA_MIN_LEGS - 1)
    _fill(tmp_path, "ASI_1_TOP500", const.SPA_MIN_LEGS)
    pool = spa_pool(pairs=PAIRS, root=tmp_path)
    assert [scope[2] for scope in pool["scopes"]] == ["TOP500"]
    assert pool["below_floor"] == [("ASI_1_MINVOL1M", const.SPA_MIN_LEGS - 1)]


def test_a_scope_with_no_table_is_reported_apart(tmp_path):
    """Three reasons are told apart: no table, a thin table, no scope at all."""
    _fill(tmp_path, "ASI_1_TOP500", const.SPA_MIN_LEGS + 1)
    pool = spa_pool(pairs=PAIRS, root=tmp_path)
    assert "ASI_1_MINVOL1M" in pool["not_stored"]
    assert "USA_1_TOP500" in pool["not_stored"]


def test_the_knobs_narrow_the_pool(tmp_path):
    _fill(tmp_path, "ASI_1_MINVOL1M", const.SPA_MIN_LEGS)
    _fill(tmp_path, "ASI_1_TOP500", const.SPA_MIN_LEGS)
    pool = spa_pool(["ASI"], [1], ["TOP500"], pairs=PAIRS, root=tmp_path)
    assert pool["scopes"] == [("ASI", 1, "TOP500", const.SPA_MIN_LEGS)]


def test_an_empty_pool_says_why(tmp_path):
    error = spa_pool_error(["USA"], [1], [], pairs=PAIRS, root=tmp_path)
    assert error is not None
    assert "spa-regular" in error
    assert "Not stored yet" in error


def test_a_thin_table_is_told_apart_from_a_missing_one(tmp_path):
    _fill(tmp_path, "USA_1_TOP500", 2)
    error = spa_pool_error(["USA"], [1], [], pairs=PAIRS, root=tmp_path)
    assert error is not None
    assert "Below the floor" in error
    assert "USA_1_TOP500 (2)" in error
    assert "Not stored yet" not in error


# -- the isolation ---------------------------------------------------------


def test_the_store_does_not_grow_from_its_own_blends():
    """A run of this mode must not append to the store it read from."""
    import inspect

    from Functions.submit.dispatcher import SubmitDispatcher

    # The append stands in `_process_completed`, which is long; the guard is
    # the one line that keeps a blend out of the store.
    source = inspect.getsource(SubmitDispatcher._process_completed)
    guard = source.split("self.spa_store.append", 1)[0].rsplit("\n", 4)[-5:]
    assert any("const.SPA_MODE" in line for line in guard)


def test_the_ledger_guard_is_keyed_on_the_mode():
    """`_write_ledger` returns early for this mode and for no other."""
    import inspect

    from Functions.submit.dispatcher import SubmitDispatcher

    source = inspect.getsource(SubmitDispatcher._write_ledger)
    assert "const.SPA_MODE" in source


# -- the blend -------------------------------------------------------------


def _builder(rows):
    return SecondaryExpressionBuilder(SCOPE, None, None, rows=rows)


ROWS = [
    (1.9, 1.2, "rank(close)"),
    (1.7, 1.1, "group_rank(eps, sector)"),
    (-1.8, 1.3, "ts_zscore(returns, 20)"),
]


@pytest.mark.parametrize("template", sorted(SecondaryExpressionBuilder.TEMPLATES))
def test_a_blend_carries_the_recipe_of_its_two_legs(template):
    profile = _builder(ROWS).build(ROWS, template=template)
    sources = profile["sources"]
    assert sources["template"] == template
    assert len(sources["rows"]) == 2
    assert sources["rows"][0] < sources["rows"][1]
    assert len(sources["sharpe"]) == 2
    expected = (None if template.startswith("T5_")
                else SecondaryExpressionBuilder.WEIGHT)
    assert sources["parameter"] == expected


def test_a_leg_that_lost_money_is_negated():
    """Both terms of a blend have to carry the same sign of return."""
    leg = _builder(ROWS)._leg(ROWS[2])
    assert leg.startswith("reverse(")


def test_a_leg_that_won_money_is_not_negated():
    leg = _builder(ROWS)._leg(ROWS[0])
    assert not leg.startswith("reverse(")


def test_a_blend_has_no_tree_to_replay():
    """`replicate` cannot rebuild a blend, so `main` has to skip it."""
    profile = _builder(ROWS).build(ROWS)
    assert "tree" not in profile


def test_a_blend_carries_the_operators_of_its_text():
    """Without `levels` the deterministic description says "no operator"."""
    profile = _builder(ROWS).build(ROWS, template="T1_A")
    levels = profile["levels"]
    assert set(levels) == {"leaf", "join"}
    assert "add" in levels["join"] or "subtract" in levels["join"]
    assert levels["leaf"], "the legs put their own calls in the leaf level"


def test_a_blend_is_not_taught_to_the_cache():
    """The arm is `secondary`, and only a `uniform` alpha teaches the cache."""
    profile = _builder(ROWS).build(ROWS)
    assert profile["arm"] == "secondary"


# -- the CSV ---------------------------------------------------------------

def test_a_blend_writes_its_recipe_into_its_own_columns(tmp_path):
    store = ResultStore(mode="spa-regular", results_root=tmp_path, alpha_root=tmp_path)
    metrics = {"alpha_id": None, "sharpe": 1.8, "turnover": 0.3,
               "fitness": 1.1, "raw": {}}
    row = store.save_results(
        metrics, "original", SCOPE, "add(rank(a), 0.6 * rank(b))", "potential",
        sources={"template": "T1_A", "parameter": "weight", "value": 0.62,
                 "rows": [3, 9], "sharpe": [1.9, 1.7]},
    )
    assert row["template"] == "T1_A"
    assert row["weight"] == 0.62
    assert row["leg_rows"] == "3;9"
    assert row["leg_sharpe"] == "1.9000;1.7000"


def test_an_alpha_of_another_mode_leaves_the_recipe_empty(tmp_path):
    store = ResultStore(mode="theme", results_root=tmp_path, alpha_root=tmp_path)
    metrics = {"alpha_id": None, "sharpe": 1.8, "turnover": 0.3,
               "fitness": 1.1, "raw": {}}
    row = store.save_results(metrics, "original", SCOPE, "rank(close)", "potential")
    assert row["template"] == ""
    assert row["leg_rows"] == ""
    assert row["leg_sharpe"] == ""


# -- the watcher and the run validate the same scope -------------------------


def _scopes_file(tmp_path, pairs):
    import yaml

    path = tmp_path / "scopes.yaml"
    path.write_text(yaml.safe_dump({"scopes": pairs}), encoding="utf-8")
    return path


def test_the_watcher_validates_the_region_the_run_will_use(tmp_path, monkeypatch):
    """An empty `REGION` of a mail is the default region, not every region.

    The watcher used to check a mail against every region (an empty knob does
    not narrow), while the run pins to `DEFAULT_REGION` when the mail names
    none. A mail naming a universe that only exists elsewhere was therefore
    accepted, and the run refused it afterwards.
    """
    from Functions.trigger import knobs as knobs_module

    _fill(tmp_path / "SPAlphas", "ASI_1_TOP500", const.SPA_MIN_LEGS)
    monkeypatch.setattr(const, "SPA_DIR", tmp_path / "SPAlphas")
    monkeypatch.setattr(const, "SCOPES_PATH", _scopes_file(tmp_path, [
        {"region": "ASI", "delay": 1, "universes": ["TOP500"]},
        {"region": "GLB", "delay": 1, "universes": ["TOP3000"]},
    ]))
    knobs, error = knobs_module.TriggerKnobs.parse(
        "MODE=spa-regular\nUNIVERSE=TOP3000\nALPHA_COUNT=10\n"
    )
    # GLB has no table for TOP3000 here, so the mail is refused before a login
    # is spent. Validated against every region it would be accepted, and the
    # run would pin to GLB and refuse it afterwards.
    assert knobs is None
    assert error is not None
    assert "GLB" in error
    # The same mail naming the region that holds the table is accepted.
    knobs, error = knobs_module.TriggerKnobs.parse(
        "MODE=spa-regular\nREGION=ASI\nUNIVERSE=TOP500\nALPHA_COUNT=10\n"
    )
    assert error is None
    assert knobs_module.TriggerKnobs.validate_scope_pool(knobs) is None
