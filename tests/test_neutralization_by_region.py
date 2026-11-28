"""The neutralization a draw picks is one the platform accepts in the region.

Measured on the real platform (2026-11-28, live): AMR offers seven
neutralizations and refuses the other five of the project before the
simulation is created —

    HTTP 400 "Neutralization CROWDING is not available for instrument
    type EQUITY, region AMR and universe TOP600."

The five modes left out of AMR carry 14 of the 38 units of the measured
weights, so 36.8 % of the draws of an AMR alpha used to be refused by
the platform.
"""

from Functions.generation.expression_builder import ExpressionBuilder


def test_the_draw_of_amr_never_picks_a_mode_the_platform_refuses():
    """AMR accepts seven modes; the draw may only pick the six of them
    the project uses (COUNTRY is legal in AMR but is not drawn).

    Measured on the real platform (2026-11-28): every mode outside that
    list is refused before the simulation is created, with HTTP 400
    "Neutralization CROWDING is not available for instrument type EQUITY,
    region AMR and universe TOP600."
    """
    allowed = ExpressionBuilder.NEUTRALIZATIONS_BY_REGION["AMR"]

    assert set(allowed) == {"NONE", "MARKET", "SECTOR", "INDUSTRY",
                             "SUBINDUSTRY", "STATISTICAL"}
    assert set(allowed) <= set(ExpressionBuilder.NEUTRALIZATIONS)


def test_the_other_regions_keep_the_whole_list():
    """A region the table does not name accepts all eleven modes."""
    regions = ("USA", "GLB", "EUR", "ASI", "CHN", "DEU", "GBR", "HKG",
               "IND", "KOR")

    for region in regions:
        assert region not in ExpressionBuilder.NEUTRALIZATIONS_BY_REGION
        assert len(ExpressionBuilder.NEUTRALIZATIONS) == 11
