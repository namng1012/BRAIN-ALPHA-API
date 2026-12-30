"""The knobs a trigger mail sets: which ones, and which values are legal.

The knobs are the values of `config` in `main()` that a mail may change:
the region, the theme field, the mode of the run, the number of leaves and
the number of alphas. They travel from the mail to the run through the
environment of the run, as JSON, so a tuple keeps its shape.
"""

import json
import os
import subprocess

import pytest

import main
from Functions.trigger import knobs as knobs_module
from Functions.trigger.knobs import RUN_OVERRIDES_ENV
from Functions.trigger.process import RunTrigger

# -- the knobs of a mail body ------------------------------------------------


def test_an_empty_body_sets_nothing():
    knobs, error = main.parse_mail_knobs("")

    assert knobs == {}
    assert error is None


def test_the_region_of_the_mail():
    knobs, error = main.parse_mail_knobs("REGION=USA,EUR")

    assert error is None
    assert knobs is not None
    assert knobs["REGION"] == ["USA", "EUR"]


def test_the_theme_field_of_the_mail():
    knobs, error = main.parse_mail_knobs("THEME_FIELD=model,news")

    assert error is None
    assert knobs is not None
    assert knobs["THEME_FIELD"] == ["model", "news"]


def test_the_old_name_of_the_theme_field_still_sets_the_knob():
    """A mail written before the rename must not be ignored in silence."""
    knobs, error = main.parse_mail_knobs("THEME=model,news")

    assert error is None
    assert knobs is not None
    assert knobs["THEME_FIELD"] == ["model", "news"]
    assert "THEME" not in knobs


def test_the_old_name_of_the_theme_field_is_still_validated():
    """The alias does not open a hole: a bad value is still refused."""
    knobs, error = main.parse_mail_knobs("THEME=unicorns")

    assert knobs is None
    assert error is not None
    assert "theme field unknown" in error


def test_the_old_name_of_the_theme_field_is_not_a_knob_of_its_own():
    """`THEME` is a spelling of `THEME_FIELD`, not a second knob."""
    assert "THEME" not in knobs_module.MAIL_KNOBS
    assert knobs_module.KNOB_ALIASES["THEME"] == "THEME_FIELD"


def test_the_mode_of_the_mail():
    knobs, error = main.parse_mail_knobs("MODE=regular")

    assert error is None
    assert knobs is not None
    assert knobs["MODE"] == "regular"


def test_the_mode_of_the_mail_is_read_case_insensitively():
    knobs, error = main.parse_mail_knobs("MODE=REGULAR")

    assert error is None
    assert knobs is not None
    assert knobs["MODE"] == "regular"


def test_an_unknown_mode_is_refused():
    knobs, error = main.parse_mail_knobs("MODE=whatever")

    assert knobs is None
    assert error is not None
    assert "MODE unknown" in error


def test_the_mode_of_the_mail_travels_to_the_run(monkeypatch):
    monkeypatch.setenv(RUN_OVERRIDES_ENV, json.dumps({"MODE": "regular"}))

    overrides = main.run_overrides_from_env()

    assert overrides["MODE"] == "regular"


def test_the_old_name_of_the_theme_field_works_in_the_environment_too(monkeypatch):
    """The order may reach the run by mail or by the environment."""
    monkeypatch.setenv(RUN_OVERRIDES_ENV, json.dumps({"THEME": ["model"]}))

    overrides = main.run_overrides_from_env()

    assert overrides == {"THEME_FIELD": ["model"]}


# -- the old name of the mode ------------------------------------------------

def test_the_old_name_of_the_mode_still_sets_the_knob():
    """`THEME_MODE` is the name the mode had before the rename.

    A mail written before the rename must not be ignored in silence: the
    mode decides the threshold the alphas are judged by, so a lost mode
    is a run scored with the wrong threshold.
    """
    knobs, error = main.parse_mail_knobs("THEME_MODE=theme-regular")

    assert error is None
    assert knobs is not None
    assert knobs["MODE"] == "theme-regular"
    assert "THEME_MODE" not in knobs


def test_the_old_name_of_the_mode_is_still_validated():
    """The alias does not open a hole: a bad value is still refused."""
    knobs, error = main.parse_mail_knobs("THEME_MODE=unicorns")

    assert knobs is None
    assert error is not None
    assert "MODE unknown" in error


def test_the_old_name_of_the_mode_is_not_a_knob_of_its_own():
    """`THEME_MODE` is a spelling of `MODE`, not a second knob."""
    assert "THEME_MODE" not in knobs_module.MAIL_KNOBS
    assert knobs_module.KNOB_ALIASES["THEME_MODE"] == "MODE"


def test_the_old_name_of_the_mode_works_in_the_environment_too(monkeypatch):
    """The order may reach the run by mail or by the environment."""
    monkeypatch.setenv(RUN_OVERRIDES_ENV, json.dumps({"THEME_MODE": "theme-regular"}))

    overrides = main.run_overrides_from_env()

    assert overrides == {"MODE": "theme-regular"}


def test_the_field_counts_of_the_mail_stay_a_tuple():
    """`FIELD_COUNTS=(2,3)` must not become the string "2,3"."""
    knobs, error = main.parse_mail_knobs("FIELD_COUNTS=2,3")

    assert error is None
    assert knobs is not None
    assert knobs["FIELD_COUNTS"] == (2, 3)


def test_the_alpha_count_of_the_mail():
    knobs, error = main.parse_mail_knobs("ALPHA_COUNT=10")

    assert error is None
    assert knobs is not None
    assert knobs["ALPHA_COUNT"] == 10


def test_the_workers_of_the_mail():
    knobs, error = main.parse_mail_knobs("WORKERS=8")

    assert error is None
    assert knobs is not None
    assert knobs["WORKERS"] == 8


def test_a_mail_may_set_several_knobs():
    body = "REGION=USA\nALPHA_COUNT=20\nFIELD_COUNTS=2\n"

    knobs, error = main.parse_mail_knobs(body)

    assert error is None
    assert knobs is not None
    assert knobs == {"REGION": ["USA"], "ALPHA_COUNT": 20, "FIELD_COUNTS": (2,)}


def test_a_line_that_is_not_a_knob_is_ignored():
    """The mail may carry a salutation."""
    body = "Hi,\nplease run this.\nREGION=USA\nthanks\n"

    knobs, error = main.parse_mail_knobs(body)

    assert error is None
    assert knobs is not None
    assert knobs == {"REGION": ["USA"]}


def test_a_knob_that_is_not_on_the_list_is_refused():
    """A name that is not a knob is a mistake to report, not to swallow.

    A knob that is ignored is a knob the run does with its DEFAULT: the
    operator asked for one thing and the run did another, in silence.
    """
    knobs, error = main.parse_mail_knobs("LOGIN_ALLOW=False")

    assert knobs is None
    assert error is not None
    assert "knob unknown" in error
    assert "LOGIN_ALLOW" in error


def test_a_line_of_prose_that_carries_an_equal_sign_is_ignored():
    """A mail may greet, and may sign itself: prose is not a knob."""
    body = "Hi,\nplease run this, thanks=alot\nREGION=USA\n"

    knobs, error = main.parse_mail_knobs(body)

    assert error is None
    assert knobs is not None
    assert knobs == {"REGION": ["USA"]}


def test_the_spaces_around_a_knob_are_ignored():
    knobs, error = main.parse_mail_knobs("  REGION  =  USA  ")

    assert error is None
    assert knobs is not None
    assert knobs["REGION"] == ["USA"]


# -- the values that are refused ----------------------------------------------


def test_an_unknown_region_is_refused():
    knobs, error = main.parse_mail_knobs("REGION=XXX")

    assert knobs is None
    assert error is not None
    assert "region unknown" in error


def test_an_unknown_theme_field_is_refused():
    knobs, error = main.parse_mail_knobs("THEME_FIELD=unicorns")

    assert knobs is None
    assert error is not None
    assert "theme field unknown" in error


def test_a_region_that_is_not_a_number_is_refused():
    knobs, error = main.parse_mail_knobs("ALPHA_COUNT=lots")

    assert knobs is None
    assert error is not None
    assert "not a number" in error


def test_an_alpha_count_beyond_the_quota_is_refused():
    """Each alpha costs one simulation slot of the platform."""
    knobs, error = main.parse_mail_knobs("ALPHA_COUNT=5001")

    assert knobs is None
    assert error is not None
    assert "between 1 and" in error


def test_a_field_count_beyond_the_platform_limit_is_refused():
    """The platform counts at most 64 operators, so a field count is bounded."""
    knobs, error = main.parse_mail_knobs("FIELD_COUNTS=65")

    assert knobs is None
    assert error is not None
    assert "between 1 and" in error


def test_an_empty_field_count_is_accepted_only_for_spa_regular(tmp_path, monkeypatch):
    """`spa-regular` ignores FIELD_COUNTS, so an empty line is left out.

    Storing `()` would override the default and leave the run with zero
    tasks (`total_futures = len(field_counts) * alpha_count`), so the line
    is dropped instead. Every other mode still refuses it.
    """
    from Functions import constants as const
    from Functions.submit.spa_store import SpaStore

    store = SpaStore(root=tmp_path / "SPAlphas")
    for index in range(const.SPA_MIN_LEGS):
        store.append({"region": "GLB", "delay": 1, "universe": "TOP3000"},
                     1.9, 1.2, f"rank(close) + {index}",
                     long_count=260, short_count=270,
                     fitness_train=1.0, fitness_test=1.0)
    store.close()
    monkeypatch.setattr(const, "SPA_DIR", tmp_path / "SPAlphas")

    knobs, error = main.parse_mail_knobs("MODE=spa-regular\nREGION=GLB\nUNIVERSE=TOP3000\nFIELD_COUNTS=")

    assert error is None
    assert knobs is not None
    assert "FIELD_COUNTS" not in knobs

    knobs, error = main.parse_mail_knobs("MODE=theme\nFIELD_COUNTS=")

    assert knobs is None
    assert error == "FIELD_COUNTS is empty"


def test_the_field_count_of_theme_is_capped_at_three():
    """The Power Pool allows 3 leaves, in any line order of the mail."""
    knobs, error = main.parse_mail_knobs("FIELD_COUNTS=4\nMODE=theme")

    assert knobs is None
    assert error is not None
    assert "MODE=theme" in error

    knobs, error = main.parse_mail_knobs("MODE=theme\nFIELD_COUNTS=4")

    assert knobs is None
    assert error is not None
    assert "MODE=theme" in error


def test_the_field_count_of_regular_is_capped_at_two():
    """The route Regular allows 2 leaves."""
    knobs, error = main.parse_mail_knobs("MODE=regular\nFIELD_COUNTS=3")

    assert knobs is None
    assert error is not None
    assert "MODE=regular" in error


def test_theme_regular_has_no_project_cap_on_the_field_count():
    """`theme-regular` is bounded by the platform, not by a mode table."""
    knobs, error = main.parse_mail_knobs("MODE=theme-regular\nFIELD_COUNTS=3")

    assert error is None
    assert knobs is not None
    assert knobs["FIELD_COUNTS"] == (3,)


def test_theme_regular_needs_at_least_three_fields():
    """The mode that spends the budget asks for three leaves or more."""
    knobs, error = main.parse_mail_knobs("MODE=theme-regular\nFIELD_COUNTS=2")

    assert knobs is None
    assert error is not None
    assert "at least 3" in error

    knobs, error = main.parse_mail_knobs("FIELD_COUNTS=2,3\nMODE=theme-regular")

    assert knobs is None
    assert error is not None
    assert "at least 3" in error

    knobs, error = main.parse_mail_knobs("MODE=theme-regular\nFIELD_COUNTS=3,4")

    assert error is None
    assert knobs is not None
    assert knobs["FIELD_COUNTS"] == (3, 4)


def test_an_empty_region_means_every_region():
    """An empty value is not a missing value: it narrows nothing down."""
    knobs, error = main.parse_mail_knobs("REGION=")

    assert error is None
    assert knobs is not None
    assert knobs["REGION"] == []


def test_an_empty_theme_field_means_every_category():
    knobs, error = main.parse_mail_knobs("THEME_FIELD=")

    assert error is None
    assert knobs is not None
    assert knobs["THEME_FIELD"] == []


# -- the five knobs the taxonomy added --------------------------------------

def test_the_delay_of_the_mail():
    knobs, error = main.parse_mail_knobs("DELAY=0,1")

    assert error is None
    assert knobs is not None
    assert knobs["DELAY"] == [0, 1]


def test_an_empty_delay_means_every_delay():
    knobs, error = main.parse_mail_knobs("DELAY=")

    assert error is None
    assert knobs is not None
    assert knobs["DELAY"] == []


def test_an_unknown_delay_is_refused():
    knobs, error = main.parse_mail_knobs("DELAY=2")

    assert knobs is None
    assert error is not None
    assert "delay unknown" in error


def test_a_delay_that_is_not_a_number_is_refused():
    knobs, error = main.parse_mail_knobs("DELAY=fast")

    assert knobs is None
    assert error is not None
    assert "not a list of numbers" in error


def test_the_universe_of_the_mail():
    knobs, error = main.parse_mail_knobs("UNIVERSE=TOP3000,MINVOL1M")

    assert error is None
    assert knobs is not None
    assert knobs["UNIVERSE"] == ["TOP3000", "MINVOL1M"]


def test_an_unknown_universe_is_refused():
    knobs, error = main.parse_mail_knobs("UNIVERSE=TOPXYZ")

    assert knobs is None
    assert error is not None
    assert "universe unknown" in error


def test_the_sub_category_of_the_mail():
    knobs, error = main.parse_mail_knobs("SUB_CATEGORY=model-mlai-models")

    assert error is None
    assert knobs is not None
    assert knobs["SUB_CATEGORY"] == ["model-mlai-models"]


def test_an_unknown_sub_category_is_refused():
    knobs, error = main.parse_mail_knobs("SUB_CATEGORY=model-nothing")

    assert knobs is None
    assert error is not None
    assert "sub category unknown" in error


def test_the_dataset_of_the_mail():
    knobs, error = main.parse_mail_knobs("DATASET=model109")

    assert error is None
    assert knobs is not None
    assert knobs["DATASET"] == ["model109"]


def test_an_unknown_dataset_is_refused():
    knobs, error = main.parse_mail_knobs("DATASET=model-nothing")

    assert knobs is None
    assert error is not None
    assert "dataset unknown" in error


def test_the_neutralization_of_the_mail():
    knobs, error = main.parse_mail_knobs("NEUTRALIZATION=MARKET,INDUSTRY")

    assert error is None
    assert knobs is not None
    assert knobs["NEUTRALIZATION"] == ["MARKET", "INDUSTRY"]


def test_an_unknown_neutralization_is_refused():
    """COUNTRY exists on the platform for three regions, but the draw does
    not use it: a neutralization of one alpha has to be comparable with
    the neutralization of another."""
    knobs, error = main.parse_mail_knobs("NEUTRALIZATION=COUNTRY")

    assert knobs is None
    assert error is not None
    assert "neutralization unknown" in error


def test_an_empty_neutralization_means_every_mode():
    knobs, error = main.parse_mail_knobs("NEUTRALIZATION=")

    assert error is None
    assert knobs is not None
    assert knobs["NEUTRALIZATION"] == []


def test_all_seven_knobs_travel_together():
    body = (
        "REGION=USA\nDELAY=1\nUNIVERSE=TOP3000\nTHEME_FIELD=model\n"
        "SUB_CATEGORY=model-mlai-models\nDATASET=model109\n"
        "NEUTRALIZATION=MARKET\n"
    )
    knobs, error = main.parse_mail_knobs(body)

    assert error is None
    assert knobs is not None
    assert knobs == {
        "REGION": ["USA"],
        "DELAY": [1],
        "UNIVERSE": ["TOP3000"],
        "THEME_FIELD": ["model"],
        "SUB_CATEGORY": ["model-mlai-models"],
        "DATASET": ["model109"],
        "NEUTRALIZATION": ["MARKET"],
    }


def test_an_empty_region_is_kept_next_to_the_other_knobs():
    """The empty value does not swallow the lines that follow it."""
    body = "REGION=\nTHEME_FIELD=\nFIELD_COUNTS=2,3\nALPHA_COUNT=20\nWORKERS=8"

    knobs, error = main.parse_mail_knobs(body)

    assert error is None
    assert knobs is not None
    assert knobs == {
        "REGION": [],
        "THEME_FIELD": [],
        "FIELD_COUNTS": (2, 3),
        "ALPHA_COUNT": 20,
        "WORKERS": 8,
    }


def test_an_empty_number_is_still_refused():
    """A number has no "every value" to mean: it must be a number."""
    knobs, error = main.parse_mail_knobs("ALPHA_COUNT=")

    assert knobs is None
    assert error is not None


# -- the trip to the run -----------------------------------------------------


def test_the_knobs_travel_to_the_run_as_json(monkeypatch):
    """The run reads them from its environment, once, at its start."""
    monkeypatch.setenv(RUN_OVERRIDES_ENV,
                       json.dumps({"REGION": ["USA"], "FIELD_COUNTS": (2, 3)}))

    overrides = main.run_overrides_from_env()

    assert overrides["REGION"] == ["USA"]
    assert overrides["FIELD_COUNTS"] == (2, 3)


def test_a_run_without_knobs_keeps_its_defaults(monkeypatch):
    monkeypatch.delenv(RUN_OVERRIDES_ENV, raising=False)

    assert main.run_overrides_from_env() == {}


def test_broken_json_keeps_the_defaults(monkeypatch):
    monkeypatch.setenv(RUN_OVERRIDES_ENV, "{not json")

    assert main.run_overrides_from_env() == {}


def test_a_knob_that_is_not_on_the_list_does_not_reach_the_run(monkeypatch):
    monkeypatch.setenv(RUN_OVERRIDES_ENV,
                       json.dumps({"REGION": ["USA"], "LOGIN_ALLOW": False}))

    overrides = main.run_overrides_from_env()

    assert overrides == {"REGION": ["USA"]}


def test_the_environment_of_the_run_carries_the_knobs(tmp_path, monkeypatch):
    """The child process is the one that has to carry them."""
    captured = {}

    class FakePopen:
        pid = 4242

        def __init__(self, command, **kwargs):
            captured["env"] = kwargs["env"]

        def poll(self):
            return None

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    monkeypatch.setattr(os, "getpgid", lambda pid: 4242)
    trigger = RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")

    trigger.start(overrides={"REGION": ["USA"], "ALPHA_COUNT": 10})

    assert json.loads(captured["env"][RUN_OVERRIDES_ENV]) == {
        "REGION": ["USA"], "ALPHA_COUNT": 10}


def test_a_run_without_knobs_carries_no_environment(tmp_path, monkeypatch):
    captured = {}

    class FakePopen:
        pid = 4242

        def __init__(self, command, **kwargs):
            captured["env"] = kwargs["env"]

        def poll(self):
            return None

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    monkeypatch.setattr(os, "getpgid", lambda pid: 4242)
    trigger = RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")

    trigger.start()

    assert RUN_OVERRIDES_ENV not in captured["env"]


# -- the knobs reach the run -------------------------------------------------


def test_the_mail_carries_its_knobs_to_the_run(monkeypatch):
    """The end of the road: the knobs of the mail are the knobs of the run."""

    from tests.test_mail_trigger import FakeTrigger, make_watcher

    trigger = FakeTrigger()
    watcher, client = make_watcher(
        monkeypatch, ["BRAIN RUN"], trigger,
        bodies=["REGION=USA\nALPHA_COUNT=10\n"])

    assert watcher.poll_once() is True
    assert trigger.overrides == [{"REGION": ["USA"], "ALPHA_COUNT": 10}]


def test_a_mail_with_a_bad_knob_starts_no_run(monkeypatch):
    from tests.test_mail_trigger import FakeTrigger, make_watcher

    trigger = FakeTrigger()
    watcher, client = make_watcher(
        monkeypatch, ["BRAIN RUN"], trigger, bodies=["REGION=XXX\n"])

    assert watcher.poll_once() is False
    assert trigger.calls == 0


def test_the_mail_can_switch_the_simulation_mode(monkeypatch):
    """`SIM_MODE` is a knob of the mail, and `multi` is the default."""
    from tests.test_mail_trigger import FakeTrigger, make_watcher

    trigger = FakeTrigger()
    watcher, client = make_watcher(
        monkeypatch, ["BRAIN RUN"], trigger,
        bodies=["SIM_MODE=single\n"])

    assert watcher.poll_once() is True
    assert trigger.overrides == [{"SIM_MODE": "single"}]


def test_a_mail_with_an_unknown_simulation_mode_starts_no_run(monkeypatch):
    from tests.test_mail_trigger import FakeTrigger, make_watcher

    trigger = FakeTrigger()
    watcher, client = make_watcher(
        monkeypatch, ["BRAIN RUN"], trigger, bodies=["SIM_MODE=triple\n"])

    assert watcher.poll_once() is False
    assert trigger.calls == 0


# -- NUM_BATCH and the one region of the single-region modes ----------------

def test_num_batch_is_a_knob_of_the_mail():
    knobs, error = main.parse_mail_knobs("SIM_MODE=multi\nNUM_BATCH=3")

    assert error is None
    assert knobs is not None
    assert knobs["NUM_BATCH"] == 3


def test_a_num_batch_above_the_ceiling_is_kept_by_the_parser():
    """The parse stores what the mail said; `apply_mode` clamps it.

    The ceiling depends on the region, and the region is decided by the
    same config: clamping here would need a second copy of that decision.
    """
    knobs, error = main.parse_mail_knobs("REGION=GLB\nNUM_BATCH=12")

    assert error is None
    assert knobs is not None
    assert knobs["NUM_BATCH"] == 12


def test_num_batch_is_not_a_number_of_the_mail():
    knobs, error = main.parse_mail_knobs("NUM_BATCH=lots")

    assert knobs is None
    assert error is not None
    assert "not a number" in error


def test_the_single_region_modes_keep_the_first_region():
    from Functions.trigger.knobs import apply_mode

    for mode in ("theme", "theme-regular", "spa-regular"):
        config = apply_mode({"MODE": mode, "REGION": ["USA", "EUR"]})
        assert config["REGION"] == ["USA"], mode
        assert config["REGION_CUT"] == {"requested": ["USA", "EUR"],
                                       "used": ["USA"]}, mode


def test_one_region_is_kept_as_it_is():
    from Functions.trigger.knobs import apply_mode

    config = apply_mode({"MODE": "theme", "REGION": ["EUR"]})

    assert config["REGION"] == ["EUR"]
    assert "REGION_CUT" not in config


def test_regular_is_not_cut_to_one_region():
    from Functions.trigger.knobs import apply_mode

    config = apply_mode({"MODE": "regular", "REGION": ["USA", "EUR"]})

    assert config["REGION"] == []
    assert "REGION_CUT" not in config


# -- underutilized / alphaCount knobs --------------------------------------

def test_the_two_filter_knobs_are_parsed():
    knobs, error = main.parse_mail_knobs(
        "UNDERUTILIZED_MODE=ON\nMIN_ALPHACOUNT=500\n"
    )

    assert error is None
    assert knobs is not None
    assert knobs == {"UNDERUTILIZED_MODE": "ON", "MIN_ALPHACOUNT": 500}


@pytest.mark.parametrize("line,expected", [
    ("UNDERUTILIZED_MODE=", "BOTH"),
    ("UNDERUTILIZED_MODE=both", "BOTH"),
    ("UNDERUTILIZED_MODE=OFF", "OFF"),
])
def test_underutilized_mode_accepts_the_three_modes_and_empty(line, expected):
    knobs, error = main.parse_mail_knobs(line)

    assert error is None
    assert knobs is not None
    assert knobs == {"UNDERUTILIZED_MODE": expected}


def test_an_unknown_underutilized_mode_is_refused():
    knobs, error = main.parse_mail_knobs("UNDERUTILIZED_MODE=MAYBE")

    assert knobs is None
    assert error is not None
    assert "UNDERUTILIZED_MODE unknown" in error


def test_min_alphacount_empty_uses_the_default():
    knobs, error = main.parse_mail_knobs("MIN_ALPHACOUNT=")

    assert error is None
    assert knobs is not None
    assert knobs == {"MIN_ALPHACOUNT": 100}


def test_a_negative_min_alphacount_is_refused():
    knobs, error = main.parse_mail_knobs("MIN_ALPHACOUNT=-1")

    assert knobs is None
    assert error is not None
    assert "MIN_ALPHACOUNT" in error


def test_the_two_filter_knobs_travel_through_the_environment():
    from Functions.trigger.knobs import TriggerKnobs

    overrides = {"UNDERUTILIZED_MODE": "ON", "MIN_ALPHACOUNT": 200, "REGION": ["EUR"]}
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setenv("BRAIN_RUN_OVERRIDES", json.dumps(overrides))
    try:
        assert TriggerKnobs.from_env() == overrides
    finally:
        monkeypatch.undo()


def test_the_user_config_is_refused_when_every_scope_is_emptied():
    """A mail whose selected scopes have no drawable field is refused in-thread.

    The guard reads the cached archives with the two filter knobs; a scope
    that survives keeps the mail valid, so only an all-empty pool refuses it.
    """
    body = (
        "MODE=theme-regular\nREGION=DEU\nDELAY=0\nUNIVERSE=TOP500\n"
        "UNDERUTILIZED_MODE=ON\n"
    )
    knobs, error = main.parse_mail_knobs(body)

    assert knobs is None
    assert error is not None
    assert "No scope left" in error
    assert "UNDERUTILIZED_MODE=ON" in error


def test_a_partially_empty_pool_is_still_accepted():
    body = (
        "MODE=regular\nREGION=DEU,USA\n"
        "UNDERUTILIZED_MODE=ON\n"
    )
    knobs, error = main.parse_mail_knobs(body)

    assert error is None
    assert knobs is not None
    assert knobs["UNDERUTILIZED_MODE"] == "ON"


def test_a_cold_cache_does_not_refuse_the_mail(monkeypatch, tmp_path):
    """No snapshot on disk means the drawable check belongs to the run, after login."""
    from Functions import constants as const

    monkeypatch.setattr(const, "CACHE_DIR", tmp_path / "missing-cache")

    knobs, error = main.parse_mail_knobs(
        "UNDERUTILIZED_MODE=ON\nREGION=DEU\nDELAY=0\nUNIVERSE=TOP500\n"
    )

    assert error is None
    assert knobs is not None
    assert knobs == {"UNDERUTILIZED_MODE": "ON", "REGION": ["DEU"],
                     "DELAY": [0], "UNIVERSE": ["TOP500"]}


def test_an_old_schema_snapshot_does_not_refuse_the_mail(monkeypatch, tmp_path):
    """A version-1 snapshot lacks `underutilized`; the run refetches it."""
    from Functions import constants as const
    from Functions.catalog.snapshot_cache import MANIFEST_NAME

    scope_dir = tmp_path / "DEU_0_TOP500"
    for field_type in ("MATRIX", "VECTOR", "GROUP"):
        folder = scope_dir / field_type.lower()
        folder.mkdir(parents=True)
        (folder / MANIFEST_NAME).write_text(
            json.dumps({"cache_version": 1, "generation": "g0001"}),
            encoding="utf-8",
        )
    monkeypatch.setattr(const, "CACHE_DIR", tmp_path)

    knobs, error = main.parse_mail_knobs(
        "UNDERUTILIZED_MODE=ON\nREGION=DEU\nDELAY=0\nUNIVERSE=TOP500\n"
    )

    assert error is None
    assert knobs is not None
    assert knobs["UNDERUTILIZED_MODE"] == "ON"


# -- coverage / score knobs ------------------------------------------------

@pytest.mark.parametrize("line,key,value", [
    ("MIN_COVERAGE=0.75", "MIN_COVERAGE", 0.75),
    ("MAX_VALUE_SCORE=5", "MAX_VALUE_SCORE", 5.0),
    ("MIN_VALUE_SCORE=2.5", "MIN_VALUE_SCORE", 2.5),
])
def test_coverage_and_score_knobs_are_parsed(line, key, value):
    knobs, error = main.parse_mail_knobs(line)

    assert error is None
    assert knobs is not None
    assert knobs == {key: value}


@pytest.mark.parametrize("line", [
    "MIN_COVERAGE=1.5",
    "MAX_VALUE_SCORE=-1",
    "MIN_VALUE_SCORE=abc",
])
def test_an_invalid_coverage_or_score_is_refused(line):
    knobs, error = main.parse_mail_knobs(line)

    assert knobs is None
    assert error is not None


def test_empty_coverage_and_score_lines_keep_the_defaults():
    knobs, error = main.parse_mail_knobs(
        "MIN_COVERAGE=\nMAX_VALUE_SCORE=\nMIN_VALUE_SCORE=\n"
    )

    assert error is None
    assert knobs is not None
    assert knobs == {}


def test_coverage_and_score_knobs_travel_through_the_environment():
    from Functions.trigger.knobs import TriggerKnobs

    overrides = {
        "MIN_COVERAGE": 0.75, "MAX_VALUE_SCORE": 5.0, "MIN_VALUE_SCORE": 2.0,
    }
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setenv("BRAIN_RUN_OVERRIDES", json.dumps(overrides))
    try:
        assert TriggerKnobs.from_env() == overrides
    finally:
        monkeypatch.undo()
