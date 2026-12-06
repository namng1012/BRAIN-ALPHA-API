"""The runtime bugs the online probes of 2026-11-28 found, held down by tests.

Every test here reproduces one thing the real platform did, and the mock
now reproduces too. They are the tests that were missing: the whole suite
passed while an alpha of AMR was refused by the platform before it was
created, and while the summary of a run counted the alphas of an earlier
run.

The fixes under test:
1. A 4xx that is not 429 is permanent: it is not retried.
2. A 429 is NOT retried inside the POST: the refusal goes back to the
   caller at once, so the ceiling of the run is learned from the occupancy
   of the platform at the moment it refused — and not two minutes later.
3. A poll of one simulation is bounded by a timeout.
4. The summary of a run counts the alphas of THAT run.
"""

import csv
import time
from datetime import datetime, timedelta

import pytest

from conftest import all_rows, branch_rows, run_dispatcher
from Functions import constants as const
from Functions.submit.brain_api import BrainAPI
from Functions.auth.session_guard import SessionGuard
from conftest import FakeLogin


# -- 1. A 4xx is permanent ---------------------------------------------------

def test_a_refused_payload_is_not_posted_again(mock_brain, dispatcher, results_dir):
    """A 400 is the platform refusing THIS payload. It is not a hiccup.

    Measured on the real platform (2026-11-28): HTTP 400 "Neutralization
    CROWDING is not available for instrument type EQUITY, region AMR and
    universe TOP600." The same payload is refused again, so the retry
    only waits 30 s twice for an answer that cannot change.
    """
    mock_brain.plan = {"simulate": "http_400"}

    run_dispatcher(dispatcher, items=1)

    assert mock_brain.count("POST", "/simulations") == 1
    rows = branch_rows(results_dir, const.FAIL_BRANCH)
    assert len(rows) == 1
    assert rows[0]["outcome"] == "simulation_error"
    assert "400" in rows[0]["reason"]


def test_a_server_error_is_still_retried(mock_brain, dispatcher, results_dir):
    """A 5xx is the platform being unwell, not the payload being wrong.

    The opposite of the 400 above: the same payload may well work on the
    second attempt, so the retry has to stay.
    """
    mock_brain.plan = {"simulate": "http_500"}

    run_dispatcher(dispatcher, items=1)

    # SUBMIT_RETRY_ATTEMPTS is 2, so three attempts in all.
    assert mock_brain.count("POST", "/simulations") == const.SUBMIT_RETRY_ATTEMPTS + 1


# -- 2. The 429 is not retried inside the POST -------------------------------

def test_a_refusal_is_given_back_at_once(mock_brain, monkeypatch):
    """A 429 is not retried inside the POST: it goes back to the caller.

    The refusal of the platform is the answer to the question "how many
    simulations is the platform holding" — but only at the moment it
    happened. The retry that used to sit here waited 60 s and POSTed again
    into a platform that had just said it was full, twice, before giving
    the refusal back. Two minutes later the simulations that had been
    holding the platform had often finished, so the occupancy the caller
    learned from was no longer the occupancy the platform had.

    That is what made the ceiling of the run walk down one step per
    refusal (measured 2026-12-06: 8 → 7 → 6 → 5 → 4 → 3 for a platform
    that held 3).

    So the refusal is given back at once: one POST, one refusal, and the
    caller lowers the ceiling while the number is still true.
    """
    slept = []
    monkeypatch.setattr("Functions.submit.brain_api.time.sleep", slept.append)
    mock_brain.plan = {"simulate": "http_429_concurrent"}

    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, __import__("requests").Session())
    api = BrainAPI(guard)

    response = api.post_simulation({"type": "REGULAR", "settings": {},
                                    "regular": {"code": "add(a, b)"}})

    assert response.status_code == 429
    # ONE POST: the platform was asked once and said no once.
    assert mock_brain.count("POST", "/simulations") == 1
    # No wait: the run has other work to do, and the refusal is not going
    # to change by waiting.
    assert slept == []
    assert api.sim_429_count == 1


# -- 3. A poll of one simulation is bounded ---------------------------------

def test_the_poll_of_a_finished_simulation_asks_once(mock_brain, dispatcher,
                                                      results_dir, monkeypatch):
    """The recovery poll is a SINGLE poll, and it has a timeout.

    Without the timeout the request waits on the socket for ever, and the
    slot of the run is stuck with it.
    """
    seen = []
    original = dispatcher.api.poll_simulation

    def spy(progress_url, **kwargs):
        seen.append(kwargs)
        return original(progress_url, **kwargs)

    monkeypatch.setattr(dispatcher.api, "poll_simulation", spy)
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    assert seen
    for kwargs in seen:
        assert kwargs.get("timeout") == const.SUBMIT_POLL_TIMEOUT_SECONDS


# -- 4. The summary counts the alphas of THIS run ----------------------------

def test_the_summary_skips_the_alphas_of_an_earlier_run(tmp_path, monkeypatch,
                                                          capsys):
    """A row of an EARLIER run is not an alpha of this one.

    The session files are cleared for the mode of the run, so a run of
    another mode leaves its rows behind. The summary counted them as
    alphas of this run (measured 2026-11-28: a run of the mode `regular`
    reported the candidates of a run of the mode `theme`).
    """
    from main import RunDisplay

    day = const.daily_results_dir(root=tmp_path)
    day.mkdir(parents=True)
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    (day / "session_theme_potential.csv").write_text(
        "outcome,alpha_id,sharpe,simulated_at\n"
        "potential,alpha_old,2.0,2026-01-01T00:00:00+07:00\n"
    )

    class FakeDispatcher:
        class api:
            sim_429_count = 0

    class FakeGuard:
        refresh_count = 0
        count_401 = 0
        count_401_after_refresh = 0
        persona_failed = False

    start = (datetime.now(const.TZ) - timedelta(hours=1)).isoformat(timespec="seconds")
    RunDisplay.run_summary(FakeDispatcher(), FakeGuard(), session_start=start)

    text = capsys.readouterr().out
    assert "alphas processed : 0" in text


def test_the_summary_counts_the_alphas_of_this_run(tmp_path, monkeypatch,
                                                    capsys):
    """A row of this run IS counted: the filter is on the moment of the
    POST, not on the file the row lives in."""
    from main import RunDisplay

    day = const.daily_results_dir(root=tmp_path)
    day.mkdir(parents=True)
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    stamp = datetime.now(const.TZ).isoformat(timespec="seconds")
    (day / "session_theme_potential.csv").write_text(
        f"outcome,alpha_id,sharpe,simulated_at\n"
        f"potential,alpha_new,2.0,{stamp}\n"
    )

    class FakeDispatcher:
        class api:
            sim_429_count = 0

    class FakeGuard:
        refresh_count = 0
        count_401 = 0
        count_401_after_refresh = 0
        persona_failed = False

    start = (datetime.now(const.TZ) - timedelta(hours=1)).isoformat(timespec="seconds")
    RunDisplay.run_summary(FakeDispatcher(), FakeGuard(), session_start=start)

    text = capsys.readouterr().out
    assert "alphas processed : 1" in text
