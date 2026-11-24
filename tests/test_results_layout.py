"""The results tree: one folder per day.

A run writes into `results/<YYYY-MM-DD>/`, so the files of one day are read
together and the alphas of yesterday are never mistaken for the alphas of
today. The day is the UTC+7 day — the timezone every timestamp of the
project is written in.

One file stays out of the daily folder: `submit_quota.log`. The quota
window is 24 h anchored at 15:00 UTC+7, so it crosses midnight; a file per
day would let a run before 15:00 and a run after 15:00 both count a full
quota of 4, i.e. 8 submissions a day against a platform limit of 4.
"""

from datetime import datetime, timezone

from Functions import constants as const


def test_the_folder_of_a_day_is_named_after_the_day():
    stamp = datetime(2026, 11, 15, 12, 0, tzinfo=const.TZ)

    assert const.daily_results_dir(stamp).name == "2026-11-15"


def test_the_day_is_the_utc_plus_seven_day():
    """A run that starts at 23:50 UTC+7 belongs to that day, not to the UTC one.

    2026-11-15T23:50+07:00 is 2026-11-15T16:50Z — the same calendar day in
    UTC too. But 2026-11-16T01:00+07:00 is 2026-11-15T18:00Z, so a folder
    named after the UTC day would put the alphas of a run into the folder of
    yesterday.
    """
    late = datetime(2026, 11, 16, 1, 0, tzinfo=const.TZ)

    assert const.daily_results_dir(late).name == "2026-11-16"


def test_a_moment_of_another_zone_is_put_into_its_utc_plus_seven_day():
    """The day is decided in UTC+7, whatever the zone of the moment."""
    utc_moment = datetime(2026, 11, 15, 18, 0, tzinfo=timezone.utc)

    assert const.daily_results_dir(utc_moment).name == "2026-11-16"


def test_the_folder_of_the_day_is_inside_the_root_of_the_tree():
    stamp = datetime(2026, 11, 15, 12, 0, tzinfo=const.TZ)

    assert const.daily_results_dir(stamp).parent == const.RESULTS_ROOT


def test_everything_lives_in_the_folder_of_the_day():
    """The result CSVs, the alphas, the trace and the log are of one day."""
    day = const.RESULTS_DIR.name

    assert day == const.daily_results_dir().name
    for path in (const.MEASURED_TRACE_LOG_PATH,
                 const.MEASURED_LOG_PATH, const.ALPHA_DIR):
        assert path.parent == const.RESULTS_DIR, path


def test_every_branch_has_a_session_file_and_a_total_file():
    """The two files of a branch sit next to each other in the day."""
    day = const.RESULTS_DIR

    for branch in ("theme_potential", "regular_potential_D0",
                   "regular_potential_D1", const.FAIL_BRANCH):
        session, total = const.result_csv_paths(branch)
        assert session == day / f"session_{branch}.csv"
        assert total == day / f"total_{branch}.csv"
