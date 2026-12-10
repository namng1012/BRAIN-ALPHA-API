"""The seven knobs of a run: the scope three, the catalog three, and the setting.

Every knob means the same thing, and this file is what holds them to it:

    an EMPTY knob does not narrow (it is "everything")
    a NON-EMPTY knob FORCES the run to what it names

The tests below check that contract on the real catalog cache of the
machine, because the failure that matters is not "the function returns the
wrong value" but "the run quietly drew from something the operator
excluded".
"""

import numpy as np
import pytest
from collections import Counter

from Functions.catalog.data import CatalogBuilder
from Functions.generation.expression_builder import ExpressionBuilder
from main import RunLogic


# -- the fixtures ----------------------------------------------------------

@pytest.fixture(scope="module")
def builder():
    """The catalog builder over the cache of the machine."""
    return CatalogBuilder(min_coverage=0.0)


@pytest.fixture(scope="module")
def scopes(builder):
    """The scopes the cache holds."""
    return builder.scopes


def _pool(builder, regions=None, delays=None, universes=None):
    """The scope pool of the builder, narrowed by the three scope knobs."""
    return RunLogic.scope_pool(builder, regions or [], delays or [], universes or [])


# -- level 1: REGION -------------------------------------------------------

def test_an_empty_region_keeps_every_region(builder):
    """An empty REGION is "every region", not "no region"."""
    pool = _pool(builder)

    assert pool["regions"] == sorted({p["region"] for p in builder.pairs})
    assert pool["pruned_regions"] == []


def test_a_named_region_keeps_that_region_only(builder):
    pool = _pool(builder, regions=["USA"])

    assert pool["regions"] == ["USA"]
    assert set(pool["pairs_by_region"]) == {"USA"}


def test_several_regions_keep_all_of_them(builder):
    pool = _pool(builder, regions=["USA", "GLB"])

    assert pool["regions"] == ["USA", "GLB"]


# -- level 2: DELAY --------------------------------------------------------

def test_an_empty_delay_keeps_every_delay(builder):
    """An empty DELAY is "every delay"."""
    pool = _pool(builder)

    delays = {pair["delay"] for pairs in pool["pairs_by_region"].values()
              for pair in pairs}
    assert delays == {0, 1}


def test_a_named_delay_keeps_that_delay_only(builder):
    pool = _pool(builder, delays=[1])

    delays = {pair["delay"] for pairs in pool["pairs_by_region"].values()
              for pair in pairs}
    assert delays == {1}


def test_a_delay_a_region_does_not_support_prunes_that_region(builder):
    """ASI is a D1-only region: asking for D0 leaves it with no scope.

    The region is PRUNED and reported, not dropped in silence: the operator
    asked for it, and the reason it is not there is in the knobs.
    """
    pool = _pool(builder, regions=["USA", "ASI"], delays=[0])

    assert pool["regions"] == ["USA"]
    assert pool["pruned_regions"] == ["ASI"]


# -- level 3: UNIVERSE -----------------------------------------------------

def test_a_named_universe_keeps_that_universe_only(builder):
    pool = _pool(builder, universes=["MINVOL1M"])

    names = {name for names in pool["universes_by_pair"].values()
             for name in names}
    assert names == {"MINVOL1M"}


def test_a_universe_of_another_region_prunes_the_region(builder):
    """TOP3000 is a universe of USA and GLB, so ASI loses every scope."""
    pool = _pool(builder, regions=["USA", "ASI"], universes=["TOP3000"])

    assert pool["regions"] == ["USA"]
    assert pool["pruned_regions"] == ["ASI"]


def test_a_universe_name_is_not_globally_unique(builder):
    """TOP3000 is a universe of two regions: the scope is the full triple."""
    pool = _pool(builder, universes=["TOP3000"])

    regions = {region for region, _ in pool["universes_by_pair"]}
    assert regions == {"USA", "GLB"}


def test_a_pool_left_with_no_scope_is_an_error(builder):
    """No scope at all is a configuration error, not an empty run."""
    with pytest.raises(ValueError):
        _pool(builder, regions=["ASI"], delays=[0])


# -- levels 4 to 6: the catalog --------------------------------------------

def _positions(builder, scope, field_type, **filters):
    cache = builder.cache.open(scope, field_type)
    try:
        return builder.drawable_positions(cache, **filters)
    finally:
        cache.close()


def test_an_empty_catalog_filter_keeps_every_row(builder, scopes):
    """The three catalog knobs empty together keep every field."""
    scope = scopes[0]
    for field_type in ("MATRIX", "VECTOR", "GROUP"):
        cache = builder.cache.open(scope, field_type)
        try:
            assert _positions(builder, scope, field_type).size == cache.n_rows
        finally:
            cache.close()


def test_a_named_theme_field_keeps_that_category_only(builder, scopes):
    for scope in scopes:
        cache = builder.cache.open(scope, "MATRIX")
        try:
            positions = _positions(builder, scope, "MATRIX",
                                   theme_field=["model"])
            categories = set(cache.column("categoryid")[positions].tolist())
        finally:
            cache.close()
        assert categories <= {"model"}


def test_a_named_sub_category_keeps_that_subcategory_only(builder, scopes):
    for scope in scopes:
        cache = builder.cache.open(scope, "MATRIX")
        try:
            positions = _positions(builder, scope, "MATRIX",
                                   sub_category=["model-mlai-models"])
            subs = set(cache.column("subcategoryid")[positions].tolist())
        finally:
            cache.close()
        assert subs <= {"model-mlai-models"}


def test_a_named_dataset_keeps_that_dataset_only(builder, scopes):
    for scope in scopes:
        cache = builder.cache.open(scope, "MATRIX")
        try:
            positions = _positions(builder, scope, "MATRIX",
                                   dataset=["model109"])
            datasets = set(cache.column("datasetid")[positions].tolist())
        finally:
            cache.close()
        assert datasets <= {"model109"}


def test_the_three_catalog_filters_compose(builder, scopes):
    """Naming all three levels keeps the rows of that one intersection."""
    scope = scopes[0]
    cache = builder.cache.open(scope, "MATRIX")
    try:
        positions = _positions(builder, scope, "MATRIX",
                               theme_field=["model"],
                               sub_category=["model-mlai-models"],
                               dataset=["model109"])
        categories = set(cache.column("categoryid")[positions].tolist())
        subs = set(cache.column("subcategoryid")[positions].tolist())
        datasets = set(cache.column("datasetid")[positions].tolist())
    finally:
        cache.close()
    assert categories <= {"model"}
    assert subs <= {"model-mlai-models"}
    assert datasets <= {"model109"}


# -- the setting knob: NEUTRALIZATION ---------------------------------------

def _neutralization_builder(catalog, pool, neutralization):
    return ExpressionBuilder(
        catalog, pool, [], 14, 2, 1,
        neutralization=neutralization,
    )


def test_an_empty_neutralization_keeps_the_measured_draw(builder):
    """An empty NEUTRALIZATION draws with fresh per-call random weights."""
    pool = _pool(builder)
    b = _neutralization_builder(builder, pool, [])

    counts = Counter(b._draw_neutralization() for _ in range(5000))

    assert set(counts) == set(ExpressionBuilder.NEUTRALIZATIONS)
    # Weights are redrawn every call from the same range for every mode, so
    # over many calls no mode keeps a fixed advantage: the draw is uniform
    # in expectation.
    for name in ExpressionBuilder.NEUTRALIZATIONS:
        assert abs(counts[name] / 5000 - 1 / len(ExpressionBuilder.NEUTRALIZATIONS)) < 0.03


def test_neutralization_weights_are_redrawn_each_call(builder):
    """Each call gets fresh weights; no table is frozen across calls."""
    pool = _pool(builder)
    b = _neutralization_builder(builder, pool, [])
    allowed = ExpressionBuilder.NEUTRALIZATIONS

    draws = [b._neutralization_weights(allowed) for _ in range(20)]

    low, high = ExpressionBuilder.NEUTRALIZATION_WEIGHT_RANGE
    assert all(len(w) == len(allowed) for w in draws)
    assert all(low <= weight <= high for w in draws for weight in w)
    assert len({tuple(w) for w in draws}) > 1


def test_a_named_neutralization_forces_one_of_the_named_modes(builder):
    """A non-empty NEUTRALIZATION forces the mode, uniformly over the list."""
    pool = _pool(builder)
    b = _neutralization_builder(builder, pool, ["MARKET", "INDUSTRY"])

    counts = Counter(b._draw_neutralization() for _ in range(5000))

    assert set(counts) == {"MARKET", "INDUSTRY"}
    assert 0.45 < counts["MARKET"] / 5000 < 0.55
    assert 0.45 < counts["INDUSTRY"] / 5000 < 0.55


def test_the_draw_of_a_region_picks_only_the_modes_it_accepts(builder):
    """The scope narrows the draw: AMR takes six modes, not eleven.

    The platform refuses the modes AMR does not offer, before the
    simulation is created (measured on the real platform, 2026-11-28:
    HTTP 400 "Neutralization CROWDING is not available for instrument
    type EQUITY, region AMR and universe TOP600.").
    """
    pool = _pool(builder)
    b = _neutralization_builder(builder, pool, [])

    amr = {b._draw_neutralization({"region": "AMR"}) for _ in range(2000)}

    assert amr <= set(ExpressionBuilder.NEUTRALIZATIONS_BY_REGION["AMR"])
    assert amr == set(ExpressionBuilder.NEUTRALIZATIONS_BY_REGION["AMR"])


def test_a_knob_that_names_only_refused_modes_is_refused(builder):
    """A knob the region cannot serve is a configuration error.

    Every alpha of the run would be refused by the platform, so the run
    says so instead of wasting a session on it.
    """
    pool = _pool(builder)
    b = _neutralization_builder(builder, pool, ["CROWDING", "FAST"])

    with pytest.raises(ValueError, match="region AMR"):
        b._draw_neutralization({"region": "AMR"})


def test_a_named_neutralization_never_draws_another_mode(builder):
    pool = _pool(builder)
    b = _neutralization_builder(builder, pool, ["SLOW"])

    assert {b._draw_neutralization() for _ in range(200)} == {"SLOW"}


# -- the mode --------------------------------------------------------------

def test_the_regular_mode_empties_every_narrowing_knob():
    """MODE=regular takes everything, so every knob says "everything"."""
    config = {
        "MODE": "regular",
        "REGION": ["USA"], "DELAY": [0], "UNIVERSE": ["TOP3000"],
        "THEME_FIELD": ["model"], "SUB_CATEGORY": ["model-mlai-models"],
        "DATASET": ["model109"], "NEUTRALIZATION": ["MARKET"],
    }
    RunLogic.apply_mode(config)

    for knob in RunLogic.NARROWING_KNOBS:
        assert config[knob] == []


def test_the_theme_mode_keeps_every_narrowing_knob():
    for mode in ("theme", "theme-regular"):
        config = {
            "MODE": mode,
            "REGION": ["USA"], "DELAY": [0], "UNIVERSE": ["TOP3000"],
            "THEME_FIELD": ["model"], "SUB_CATEGORY": ["model-mlai-models"],
            "DATASET": ["model109"], "NEUTRALIZATION": ["MARKET"],
        }
        RunLogic.apply_mode(config)

        assert config["REGION"] == ["USA"]
        assert config["DELAY"] == [0]
        assert config["UNIVERSE"] == ["TOP3000"]
        assert config["THEME_FIELD"] == ["model"]
        assert config["SUB_CATEGORY"] == ["model-mlai-models"]
        assert config["DATASET"] == ["model109"]
        assert config["NEUTRALIZATION"] == ["MARKET"]
