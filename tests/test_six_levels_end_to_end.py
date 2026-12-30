"""The six levels and the one knob, from the mail to the drawn alpha.

The six levels are the narrowing knobs of a run:

    scope    (3): REGION, DELAY, UNIVERSE   — which market
    catalog  (3): THEME_FIELD, SUB_CATEGORY, DATASET — which fields
    setting  (1): NEUTRALIZATION            — how the alpha is measured

and they all mean the same thing: an EMPTY knob does not narrow, a
NON-EMPTY knob FORCES the run to what it names.

This file walks ONE configuration through the whole path — the body of a
mail, the parser, the pool of scopes, the draw of the fields, the
settings of the alpha — and checks that every level arrives where it
decides. A knob that is parsed but does not reach the draw is a knob the
operator thinks he set and the run ignored.

Offline: the catalog is the cache of the machine, no login is spent, no
simulation slot is used.
"""

import pytest

from Functions.catalog.data import CatalogBuilder
from Functions.generation.expression_builder import ExpressionBuilder
from Functions.trigger.knobs import TriggerKnobs
from main import RunLogic

# One configuration that names all six levels and the setting at once.
# `model109` lives in the USA delay-1 scopes (measured on the cache), and
# it belongs to the subcategory `model-valuation-models` — the three
# catalog levels nest, so the subcategory and the dataset have to agree.
FULL_CONFIG = (
    "REGION=USA\n"
    "DELAY=1\n"
    "UNIVERSE=TOP3000\n"
    "THEME_FIELD=model\n"
    "SUB_CATEGORY=model-valuation-models\n"
    "DATASET=model109\n"
    "NEUTRALIZATION=MARKET\n"
)


@pytest.fixture(scope="module")
def builder():
    return CatalogBuilder(min_coverage=0.0)


def _pool(builder, knobs):
    """The pool of scopes the knobs of a mail build."""
    return RunLogic.scope_pool(
        builder,
        knobs.get("REGION") or [],
        knobs.get("DELAY") or [],
        knobs.get("UNIVERSE") or [],
    )


def _expr(builder, pool, knobs):
    """The builder the run builds, with the three catalog levels and the knob."""
    return ExpressionBuilder(
        builder, pool, knobs.get("THEME_FIELD") or [], 14, 2, 1,
        sub_category=knobs.get("SUB_CATEGORY") or [],
        dataset=knobs.get("DATASET") or [],
        neutralization=knobs.get("NEUTRALIZATION") or [],
    )


# -- the mail is parsed into the six levels and the knob --------------------

def test_the_mail_names_all_six_levels_and_the_knob():
    knobs, error = TriggerKnobs.parse(FULL_CONFIG)

    assert error is None
    assert knobs == {
        "REGION": ["USA"],
        "DELAY": [1],
        "UNIVERSE": ["TOP3000"],
        "THEME_FIELD": ["model"],
        "SUB_CATEGORY": ["model-valuation-models"],
        "DATASET": ["model109"],
        "NEUTRALIZATION": ["MARKET"],
    }


def test_the_six_levels_together_leave_a_scope(builder):
    """The scope levels are checked TOGETHER, not one by one.

    A scope is the triple (region, delay, universe), so three knobs that
    each name something legal can still leave no scope at all.
    """
    knobs, error = TriggerKnobs.parse(FULL_CONFIG)

    assert error is None
    assert TriggerKnobs.validate_scope_pool(knobs) is None
    pool = _pool(builder, knobs)
    assert pool["regions"] == ["USA"]
    assert pool["universes_by_pair"][("USA", 1)] == ["TOP3000"]


# -- the scope levels reach the draw ----------------------------------------

def test_the_scope_levels_reach_the_scope_of_every_alpha(builder):
    knobs, _ = TriggerKnobs.parse(FULL_CONFIG)
    expr = _expr(builder, _pool(builder, knobs), knobs)

    scopes = [expr._draw_scope() for _ in range(200)]

    assert {s["region"] for s in scopes} == {"USA"}
    assert {s["delay"] for s in scopes} == {1}
    assert {s["universe"] for s in scopes} == {"TOP3000"}


# -- the catalog levels reach the fields ------------------------------------

def test_the_catalog_levels_reach_the_fields_that_are_drawn(builder):
    """Every drawn field is inside the three levels the mail named.

    The three levels nest, so naming the deepest one is enough — but the
    run must actually draw from that intersection, not merely accept the
    config.
    """
    knobs, _ = TriggerKnobs.parse(FULL_CONFIG)
    expr = _expr(builder, _pool(builder, knobs), knobs)

    drawn = 0
    for _ in range(40):
        types, ids, scope, rows = expr.draw_fields(2)
        if len(rows) == 0:
            continue
        drawn += len(rows)
        assert set(rows["categoryid"]) == {"model"}
        assert set(rows["subcategoryid"]) == {"model-valuation-models"}
        assert set(rows["datasetid"]) == {"model109"}

    assert drawn > 0, "the six levels left nothing to draw"


def test_the_scope_of_the_drawn_fields_is_the_scope_the_mail_named(builder):
    knobs, _ = TriggerKnobs.parse(FULL_CONFIG)
    expr = _expr(builder, _pool(builder, knobs), knobs)

    for _ in range(20):
        types, ids, scope, rows = expr.draw_fields(2)
        if len(rows) == 0:
            continue
        assert scope["region"] == "USA"
        assert scope["delay"] == 1
        assert scope["universe"] == "TOP3000"


# -- the setting knob reaches the settings of the alpha ---------------------

def test_the_setting_knob_reaches_the_settings_of_the_alpha(builder):
    """`NEUTRALIZATION=MARKET` ⇒ every alpha is measured with MARKET.

    The knob is a SETTING, not a filter: it does not narrow the pool, it
    decides how the alpha is measured. So it is checked on the settings
    of the built profile, not on the rows that were drawn.
    """
    knobs, _ = TriggerKnobs.parse(FULL_CONFIG)
    expr = _expr(builder, _pool(builder, knobs), knobs)

    profiles = []
    for _ in range(20):
        types, ids, scope, rows = expr.draw_fields(2)
        if len(rows) == 0:
            continue
        profiles.append(expr.build(ids, types, field_meta=rows, scope=scope))

    assert profiles
    for profile in profiles:
        assert profile["settings"]["neutralization"] == "MARKET"


def test_an_empty_setting_knob_keeps_the_measured_draw(builder):
    """An empty NEUTRALIZATION is "every mode", not "no mode".

    The knob is empty ⇒ the draw keeps the weights measured on the
    archive, so more than one mode appears.
    """
    knobs, _ = TriggerKnobs.parse("REGION=USA\nDELAY=1\n")
    assert knobs is not None
    knobs["NEUTRALIZATION"] = []
    expr = _expr(builder, _pool(builder, knobs), knobs)

    modes = {expr._draw_neutralization() for _ in range(400)}

    assert len(modes) > 1
    assert modes <= set(ExpressionBuilder.NEUTRALIZATIONS)


# -- one level empty leaves the others alone --------------------------------

def test_an_empty_level_does_not_narrow_the_level_below_it(builder):
    """Empty means "everything" — at every level, not only at the first.

    A mail that names a dataset but leaves the theme empty draws from
    every category the dataset lives in — not only from the category the
    dataset happens to belong to.
    """
    knobs, _ = TriggerKnobs.parse("REGION=USA\nDELAY=1\nDATASET=model109\n")
    expr = _expr(builder, _pool(builder, knobs), knobs)

    drawn = 0
    for _ in range(40):
        types, ids, scope, rows = expr.draw_fields(2)
        if len(rows) == 0:
            continue
        drawn += len(rows)
        assert set(rows["datasetid"]) == {"model109"}

    assert drawn > 0


def test_an_empty_level_reaches_every_level_of_the_scope(builder):
    """The three scope levels empty leave every scope of the catalog."""
    knobs, _ = TriggerKnobs.parse("")
    pool = _pool(builder, knobs)

    assert len(pool["regions"]) > 1
    assert pool["pruned_regions"] == []


# -- the pool the run reports is the pool the run draws from ----------------

def test_the_reported_pool_is_the_pool_the_draw_sees(builder):
    """Số pool trên log phải bằng số field draw thật được.

    `pools_of` đếm dưới mọi filter (theme, subcategory, dataset, value
    score), nên nó bằng số dòng mà `drawable_positions` trả về. Trước
    2026-11-27 nó đếm kích thước thô của archive: ở `USA_1_TOP500` với
    `model109` nó in "MATRIX: 24334" trong khi draw chỉ thấy 175 — một
    con số operator không dùng được để biết scope có đủ field hay không.
    """
    knobs, _ = TriggerKnobs.parse(FULL_CONFIG)
    expr = _expr(builder, _pool(builder, knobs), knobs)
    scope = {"region": "USA", "delay": 1, "universe": "TOP3000"}

    pools = expr.pools_of(scope)

    for field_type in ("MATRIX", "VECTOR", "GROUP"):
        cache = builder.cache.open(scope, field_type)
        try:
            drawable = builder.drawable_positions(
                cache, (), ["model-valuation-models"], ["model109"],
            ).size
        finally:
            cache.close()
        assert pools[field_type] == drawable

    assert pools["MATRIX"] > 0
