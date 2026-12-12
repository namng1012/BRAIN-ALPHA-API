"""The sharpe threshold of a mode, and the mode `theme-regular`.

Three things are protected here.

The first is the number itself. The threshold of the modes that follow the
platform is the `LOW_SHARPE` limit of the platform, read out of the
`limit` field of its own `is.checks[]` payload: 2.69 on delay 0 and 1.58
on delay 1, and 3.49 / 2.07 in CHN, the emerging market whose limit is
higher. A number that drifts away from the platform's silently turns the
candidate list into a list of alphas the platform would refuse.

The second is the region. The limit is a property of the (region, delay)
pair, so a run over CHN has to be judged by CHN's limit and a run over
DEU by DEU's.

The third is `theme-regular`: the mode that FOLLOWS `REGION` and
`THEME_FIELD` like `theme`, and scores like `regular`.
"""

import pytest

from Functions import constants as const
from Functions.trigger.knobs import (
    MODE_REGULAR,
    MODE_SPA_REGULAR,
    MODE_THEME,
    MODE_THEME_REGULAR,
    MODES,
    TriggerKnobs,
    canonical_mode,
)


# -- the numbers -----------------------------------------------------------


def test_the_platform_modes_use_the_platform_limit():
    """The limits of the platform: 2.69 on delay 0, 1.58 on delay 1."""
    assert const.sharpe_threshold("regular", 0) == 2.69
    assert const.sharpe_threshold("regular", 1) == 1.58
    assert const.sharpe_threshold("theme-regular", 0) == 2.69
    assert const.sharpe_threshold("theme-regular", 1) == 1.58


def test_the_theme_mode_keeps_its_own_threshold():
    """`theme` is a pool, not a submission list: its threshold is 1.0."""
    assert const.sharpe_threshold("theme", 0) == 1.0
    assert const.sharpe_threshold("theme", 1) == 1.0


def test_a_region_that_is_not_chn_keeps_the_standard_limit():
    """Only CHN is tightened. The other regions share one limit."""
    for region in ("AMR", "DEU", "GBR", "USA", "GLB", "KOR"):
        assert const.sharpe_threshold("regular", 0, region=region) == 2.69
        assert const.sharpe_threshold("regular", 1, region=region) == 1.58


def test_chn_has_a_higher_limit_on_both_delays():
    """CHN is the emerging market of the platform: its limit is higher."""
    assert const.sharpe_threshold("regular", 0, region="CHN") == 3.49
    assert const.sharpe_threshold("regular", 1, region="CHN") == 2.07


def test_the_chn_limit_applies_to_the_theme_regular_mode_too():
    """The mode that follows the knobs still scores by the platform."""
    assert const.sharpe_threshold("theme-regular", 0, region="CHN") == 3.49
    assert const.sharpe_threshold("theme-regular", 1, region="CHN") == 2.07


def test_the_theme_mode_ignores_the_region():
    """`theme` is a threshold pool: no region tightens it."""
    assert const.sharpe_threshold("theme", 0, region="CHN") == 1.0
    assert const.sharpe_threshold("theme", 1, region="CHN") == 1.0


# -- the delay -------------------------------------------------------------


def test_a_delay_that_arrives_as_a_string_is_the_same_delay():
    """A CSV row holds its delay as a string.

    The keys of the table are ints, so a string key would fall through to
    the limit of delay 0 and every delay-1 alpha would be judged by the
    delay-0 limit.
    """
    assert const.sharpe_threshold("regular", "1") == 1.58
    assert const.sharpe_threshold("regular", "0") == 2.69
    assert const.sharpe_threshold("regular", "1", region="CHN") == 2.07


def test_a_delay_the_table_does_not_hold_falls_back_to_the_smallest():
    """A delay outside the table is judged by the limit of delay 0."""
    assert const.sharpe_threshold("regular", 7) == const.sharpe_threshold("regular", 0)


# -- the branch ------------------------------------------------------------


def test_the_theme_regular_mode_has_a_branch_of_its_own():
    """Its candidates go to their own files, apart from the other modes."""
    assert const.potential_branch("theme-regular", 0) == "theme_regular_potential_D0"
    assert const.potential_branch("theme-regular", 1) == "theme_regular_potential_D1"


def test_the_regular_mode_keeps_its_branches():
    assert const.potential_branch("regular", 0) == "regular_potential_D0"
    assert const.potential_branch("regular", 1) == "regular_potential_D1"


def test_the_theme_mode_keeps_its_single_branch():
    assert const.potential_branch("theme", 0) == "theme_potential"
    assert const.potential_branch("theme", 1) == "theme_potential"


def test_the_clearing_of_a_run_empties_both_delays_of_the_theme_regular_mode(tmp_path):
    """The delay is drawn per alpha, so both branches are cleared."""
    const.clear_session_files("theme-regular", root=tmp_path)

    day = const.daily_results_dir(root=tmp_path)
    for branch in ("theme_regular_potential_D0", "theme_regular_potential_D1"):
        path = day / f"session_{branch}.csv"
        assert path.exists()
        assert path.read_text(encoding="utf-8") == ""


# -- the mode itself -------------------------------------------------------


def test_the_theme_regular_mode_is_a_mode_of_a_run():
    assert MODE_THEME_REGULAR == "theme-regular"
    assert MODE_THEME_REGULAR in MODES
    assert MODES == (MODE_THEME, MODE_REGULAR, MODE_THEME_REGULAR, MODE_SPA_REGULAR)


def test_the_underscore_spelling_is_the_same_mode():
    """`theme_regular` and `theme-regular` say the same thing."""
    assert canonical_mode("theme_regular") == MODE_THEME_REGULAR
    assert canonical_mode("theme-regular") == MODE_THEME_REGULAR
    assert canonical_mode("theme") == MODE_THEME
    assert canonical_mode("regular") == MODE_REGULAR


def test_a_mail_may_write_the_mode_with_an_underscore():
    knobs, error = TriggerKnobs.parse("MODE=theme_regular")

    assert error is None
    assert knobs["MODE"] == MODE_THEME_REGULAR


def test_a_mail_may_write_the_mode_with_a_hyphen():
    knobs, error = TriggerKnobs.parse("MODE=theme-regular")

    assert error is None
    assert knobs["MODE"] == MODE_THEME_REGULAR


def test_an_unknown_mode_is_still_refused():
    _, error = TriggerKnobs.parse("MODE=theme-weekly")

    assert error is not None


@pytest.mark.parametrize("spelling", ["theme-regular", "theme_regular"])
def test_the_mode_that_arrives_in_the_environment_is_resolved(monkeypatch, spelling):
    """The run reads the mode from the environment of the trigger."""
    monkeypatch.setenv("BRAIN_RUN_OVERRIDES", f'{{"MODE": "{spelling}"}}')

    overrides = TriggerKnobs.from_env()

    assert overrides["MODE"] == MODE_THEME_REGULAR


# -- the sign of the comparison --------------------------------------------


def test_a_losing_alpha_of_a_region_that_can_be_traded_both_ways_clears():
    """Outside CHN the comparison is on the MAGNITUDE of the number.

    A sharpe of -2.5 is as strong a signal as a sharpe of +2.5 in a market
    that can be traded both ways, so both clear the limit.
    """
    assert const.clears_threshold(-2.5, 1.58, "USA")
    assert const.clears_threshold(2.5, 1.58, "USA")


def test_a_losing_alpha_of_chn_does_not_clear():
    """In CHN the comparison is on the SIGNED number.

    Short selling there is restricted and asymmetric, so a wrong-signed
    alpha cannot be negated and traded the other way: it loses money and
    it is not a candidate.
    """
    assert not const.clears_threshold(-2.48, 2.07, "CHN")
    assert const.clears_threshold(2.48, 2.07, "CHN")


def test_the_number_that_reaches_the_limit_clears_the_sharpe_but_not_the_fitness():
    """The two callers do not agree on the boundary.

    The sharpe clears the limit when it reaches it; the fitness clears it
    when it passes it. The `strict` flag is what tells the two apart.
    """
    assert const.clears_threshold(1.58, 1.58, "USA")
    assert not const.clears_threshold(1.58, 1.58, "USA", strict=True)


def test_a_number_the_platform_did_not_measure_clears_nothing():
    """None is an absence of information, not a pass."""
    assert not const.clears_threshold(None, 1.58, "USA")
    assert not const.clears_threshold(None, 1.58, "CHN")
