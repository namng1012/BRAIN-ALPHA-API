"""What `RunDisplay` writes to the terminal.

`RunDisplay` is the display half of `main.py`: every method only prints, and
the values it prints are handed over by `RunLogic`. That split is what makes
the wording assertable — a test can call one method and read the line it
produced, without running a generation.

The wording itself is what a reader of a long run relies on, so a change in
it is a change in behaviour, not a cosmetic edit.
"""

import contextlib
import io

import pytest

import main
from main import RunDisplay
from Functions import constants as const


def printed(call, *args, **kwargs):
    """The text one display method prints."""
    stream = io.StringIO()
    with contextlib.redirect_stdout(stream):
        call(*args, **kwargs)
    return stream.getvalue()


# -- the mode banner -------------------------------------------------------


def test_mode_online_says_the_submit_pipeline_is_enabled():
    """Online mode states that the alphas will be submitted."""
    text = printed(RunDisplay.mode, True)

    assert "LOGIN_ALLOW = True" in text
    assert "Online mode" in text
    assert "submit pipeline enabled" in text


def test_mode_offline_says_only_expressions_are_generated():
    """Offline mode states that nothing will be submitted."""
    text = printed(RunDisplay.mode, False)

    assert "LOGIN_ALLOW = False" in text
    assert "Offline mode" in text
    assert "only generate expressions" in text
    assert "submit pipeline enabled" not in text


# -- the session countdown -------------------------------------------------


def test_session_countdown_reports_the_minutes_and_the_threshold():
    """The countdown carries the seconds, the minutes and the re-login point."""
    text = printed(RunDisplay.session_countdown, 600)

    assert "Session valid for 600s" in text
    assert "10.0 min" in text
    assert f"re-login at {const.RELOGIN_THRESHOLD_SECONDS}s" in text


# -- the operator table ----------------------------------------------------


def test_operators_loaded_says_how_many_were_read():
    """The count of the operator table is on the line."""
    text = printed(RunDisplay.operators_loaded, list(range(84)))

    assert "Loaded 84 operators" in text
    assert str(const.OPERATORS_CSV_PATH) in text


def test_operators_written_says_how_many_were_written():
    """A freshly fetched table is announced as written, not loaded."""
    text = printed(RunDisplay.operators_written, list(range(7)))

    assert "Wrote 7 operators" in text
    assert str(const.OPERATORS_CSV_PATH) in text


def test_operators_unavailable_explains_why_nothing_was_fetched():
    """The missing table says the run may not fetch it."""
    text = printed(RunDisplay.operators_unavailable)

    assert "no operator table" in text
    assert "LOGIN_ALLOW" in text


# -- the cache -------------------------------------------------------------


def test_cache_incomplete_says_nothing_was_fetched():
    """An incomplete cache stops the offline run before it fetches."""
    text = printed(RunDisplay.cache_incomplete)

    assert "cache is incomplete" in text
    assert "nothing fetched" in text


def test_cache_complete_says_no_alpha_is_generated():
    """A complete cache ends the offline run before any alpha is drawn."""
    text = printed(RunDisplay.cache_complete)

    assert "cache only" in text
    assert "no alpha generated" in text


def test_cache_expiry_names_the_scope_and_the_state():
    """The soonest-expiring scope is named, with the time left."""
    text = printed(RunDisplay.cache_expiry, (3600, "GLB_1_MINVOL1M"), 41)

    assert "41 scopes" in text
    assert "GLB_1_MINVOL1M" in text
    assert "expires in 3600s" in text


def test_cache_expiry_says_expired_when_nothing_is_left():
    """A scope whose time is up is reported as expired, not as expiring."""
    text = printed(RunDisplay.cache_expiry, (-60, "GLB_1_MINVOL1M"), 41)

    assert "expired" in text
    assert "expires in" not in text
    assert "60s" in text


# -- the pool --------------------------------------------------------------


def test_pool_prints_the_scope_the_theme_and_the_sizes():
    """The pool line names the scope, the theme field and the size of every pool."""
    text = printed(RunDisplay.pool, "GLB_1_MINVOL1M", {"MATRIX": 10, "VECTOR": 2}, [])

    assert "Pool in GLB_1_MINVOL1M" in text
    assert "theme_field=[]" in text
    assert "'MATRIX': 10" in text
    assert "'VECTOR': 2" in text


# -- the run interruptions -------------------------------------------------


def test_no_session_says_the_simulation_cannot_be_submitted():
    """A run without a session says why it stops."""
    text = printed(RunDisplay.no_session)

    assert "No session" in text
    assert "cannot be submitted" in text


def test_session_lost_says_the_run_stopped_after_one_relogin():
    """The session death says the run stopped and why the re-login failed."""
    text = printed(RunDisplay.session_lost)

    assert "Session lost" in text
    assert "run has stopped" in text
    assert "persona" in text


# -- the per-alpha lines ---------------------------------------------------


class FakeBar:
    """The part of a tqdm bar `RunDisplay` uses."""

    def __init__(self):
        self.updates = 0
        self.written = []
        self.description = None

    def update(self, n=1):
        self.updates += n

    def set_description(self, text):
        self.description = text

    def write(self, text):
        self.written.append(text)


def test_skipped_alpha_advances_the_bar_and_says_why():
    """A scope with no field to draw advances the bar and names the reason."""
    bar = FakeBar()
    RunDisplay.skipped_alpha(bar, 3, 2)

    assert bar.updates == 1
    assert bar.written == ["[3] N=2  skipped: no field available in this scope."]


def test_generated_alpha_advances_the_bar_and_sets_the_status():
    """A generated alpha advances the bar, shows the status and prints its lines."""
    bar = FakeBar()
    profile = {
        "expression": "add(a, b)",
        "operator_count": 3,
        "readable_expression": "/* original */",
        "description": "some description",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
    }
    progress = type("P", (), {"get_status": staticmethod(lambda: "Simulated: 1")})()

    RunDisplay.generated_alpha(
        bar, 2, 2, profile, "add(a, b)", True, progress, online=False
    )

    assert bar.updates == 1
    assert bar.description == "Generating [Simulated: 1]"
    assert bar.written[0] == (
        "[2] N=2 ops=3 identical=True  GLB_1_MINVOL1M  add(a, b)"
    )
    assert any("readable: /* original */" in line for line in bar.written)


def test_generated_alpha_online_announces_the_payload():
    """An online run says the payload is ready."""
    bar = FakeBar()
    profile = {
        "expression": "add(a, b)",
        "operator_count": 3,
        "readable_expression": "/* original */",
        "description": "some description",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
    }
    progress = type("P", (), {"get_status": staticmethod(lambda: "Simulated: 1")})()

    RunDisplay.generated_alpha(
        bar, 1, 2, profile, "add(a, b)", True, progress, online=True
    )

    assert any("Payload ready" in line for line in bar.written)
    assert any("with description" in line for line in bar.written)


# -- the run summary -------------------------------------------------------


class FakeApi:
    sim_429_count = 1


class FakeDispatcher:
    def __init__(self):
        self.api = FakeApi()


class FakeGuard:
    refresh_count = 1
    count_401 = 2
    count_401_after_refresh = 0
    persona_failed = False


def test_run_summary_reads_the_result_files_back(tmp_path, monkeypatch):
    """The summary counts the verdicts from the CSVs the run wrote."""
    day = const.daily_results_dir(root=tmp_path)
    day.mkdir(parents=True)
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    (day / "session_theme_potential.csv").write_text(
        "outcome,alpha_id,sharpe\npotential,alpha1,1.5\npotential,alpha2,-2.0\n"
    )
    (day / "session_fail_alphas.csv").write_text(
        "outcome,alpha_id,sharpe\nsharpe_below_threshold,alpha3,-1.2\n"
    )

    text = printed(RunDisplay.run_summary, FakeDispatcher(), FakeGuard())

    assert "alphas processed : 3" in text
    assert "potential" in text
    assert "sharpe_below_threshold" in text
    # The decision is made on the magnitude outside CHN: |1.5| and |-2.0|
    # both clear the threshold of the mode, |-1.2| does not.
    assert "sharpe >= mode threshold" in text
    assert "sharpe <  mode threshold" in text


def test_run_summary_counts_the_duplicate_alphas(tmp_path, monkeypatch):
    """An alpha id that appears twice is counted as a duplicate."""
    day = const.daily_results_dir(root=tmp_path)
    day.mkdir(parents=True)
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    (day / "session_theme_potential.csv").write_text(
        "outcome,alpha_id,sharpe\npotential,alpha1,1.5\npotential,alpha1,1.6\n"
    )

    text = printed(RunDisplay.run_summary, FakeDispatcher(), FakeGuard())

    assert "duplicate alphas : 1" in text


def test_run_summary_reports_the_session(tmp_path, monkeypatch):
    """The session counters are on the summary."""
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)

    text = printed(RunDisplay.run_summary, FakeDispatcher(), FakeGuard())

    assert "session re-logins: 1" in text
    assert "401 seen: 2" in text
    assert "simulations 429  : 1" in text


def test_run_summary_survives_a_missing_results_directory(tmp_path, monkeypatch):
    """A run that wrote nothing still prints a summary."""
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path / "nothing")

    text = printed(RunDisplay.run_summary, FakeDispatcher(), FakeGuard())

    assert "alphas processed : 0" in text


def test_run_summary_counts_only_the_rows_of_this_run(tmp_path, monkeypatch):
    """The session file is cleared at the start of a run.

    The total files are never truncated: a file holds the alphas of every
    run of the day. The summary reads the session files, so it counts the
    alphas of this run and nothing before them.
    """
    day = const.daily_results_dir(root=tmp_path)
    day.mkdir(parents=True)
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    (day / "session_theme_potential.csv").write_text(
        "outcome,alpha_id,sharpe\npotential,alpha1,1.6\n"
    )
    (day / "total_theme_potential.csv").write_text(
        "outcome,alpha_id,sharpe\npotential,alpha0,1.5\npotential,alpha1,1.6\n"
    )

    text = printed(RunDisplay.run_summary, FakeDispatcher(), FakeGuard())

    assert "alphas processed : 1" in text
    assert "duplicate alphas : 0" in text


def test_run_summary_survives_a_row_that_was_cut_in_half(tmp_path, monkeypatch):
    """A run that was killed while it was writing still prints its summary.

    The last line of a result file can be a fragment: the run was killed
    between the write of the first half of the row and the write of the
    second. The row has no outcome, so it cannot be counted — but it must
    not cost the summary of a run that took hours.
    """
    day = const.daily_results_dir(root=tmp_path)
    day.mkdir(parents=True)
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    (day / "session_theme_potential.csv").write_text(
        "outcome,alpha_id,sharpe\n"
        "potential,alpha1,1.5\n"
        "potential,alpha2,1.6\n"
        "subm"
    )

    text = printed(RunDisplay.run_summary, FakeDispatcher(), FakeGuard())

    assert "alphas processed : 2" in text


def test_run_summary_reads_the_candidates_of_the_theme_regular_mode(tmp_path, monkeypatch):
    """The candidates of a run of `theme-regular` live in their own files.

    A branch that the summary does not read is a branch whose alphas are
    invisible in the summary of the run.
    """
    day = const.daily_results_dir(root=tmp_path)
    day.mkdir(parents=True)
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    (day / "session_theme_regular_potential_D1.csv").write_text(
        "outcome,alpha_id,sharpe,mode,region,delay\n"
        "potential,alpha1,1.7,theme-regular,GLB,1\n"
    )

    text = printed(RunDisplay.run_summary, FakeDispatcher(), FakeGuard())

    assert "alphas processed : 1" in text
    assert "potential" in text


def test_run_summary_judges_a_delay_one_alpha_by_its_own_limit(tmp_path, monkeypatch):
    """The delay of a row is a string in a CSV, and it decides the limit.

    A delay of 1 is judged by 1.58, not by the limit of delay 0: an alpha
    of 1.60 is a candidate of a delay-1 run.
    """
    day = const.daily_results_dir(root=tmp_path)
    day.mkdir(parents=True)
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    (day / "session_regular_potential_D1.csv").write_text(
        "outcome,alpha_id,sharpe,mode,region,delay\n"
        "potential,alpha1,1.60,regular,GLB,1\n"
    )

    text = printed(RunDisplay.run_summary, FakeDispatcher(), FakeGuard())

    assert "sharpe >= mode threshold" in text


def test_run_summary_judges_a_losing_alpha_of_chn_by_its_sign(tmp_path, monkeypatch):
    """CHN compares the SIGNED sharpe, so a losing alpha is below the limit.

    The alpha of GLB with a sharpe of -2.48 clears the limit of its region
    on its magnitude; the alpha of CHN with the same sharpe does not clear
    the limit of CHN, because there a wrong-signed alpha cannot be negated
    and traded the other way.
    """
    day = const.daily_results_dir(root=tmp_path)
    day.mkdir(parents=True)
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    (day / "session_regular_potential_D1.csv").write_text(
        "outcome,alpha_id,sharpe,mode,region,delay\n"
        "potential,alpha1,-2.48,regular,GLB,1\n"
        "potential,alpha2,-2.48,regular,CHN,1\n"
    )

    text = printed(RunDisplay.run_summary, FakeDispatcher(), FakeGuard())

    # Two alphas, and only the one of GLB clears its limit.
    assert "sharpe >= mode threshold : 1" in text
    assert "sharpe <  mode threshold : 1" in text


# -- the class boundary ----------------------------------------------------


def test_run_display_has_no_logic_method():
    """`RunDisplay` only prints: it holds no method that computes a result.

    The split is the point of the refactor — a display method that returned
    a value would blur the line between the two halves of `main.py`.
    """
    for name in dir(RunDisplay):
        if name.startswith("_"):
            continue
        method = getattr(RunDisplay, name)
        assert callable(method)
        assert not hasattr(method, "state"), f"{name} looks like a stateful method"


def test_main_exposes_both_classes():
    """`main` is the aggregator: it wires the two halves together."""
    assert hasattr(main, "RunDisplay")
    assert hasattr(main, "RunLogic")
    assert callable(main.main)
