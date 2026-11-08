"""The progress tracker of the run: counters, quota display and thread safety.

The tracker is what the tqdm progress bar shows. Two things matter about it
and both are easy to break:

1. the counters are written by three slots at once, so they must not be
   lost — an update under a lock is the only correct way;
2. the quota part of the status line must show the slots left TODAY, not
   the slots of this run. The two differ as soon as a previous run of the
   same day already submitted something.

The status line is a pure function of the counters, so it is asserted
exactly rather than by eyeballing the output.
"""
from Functions.display.display import ProgressTracker
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher
from Functions.submit.quota import SubmitQuota

import threading

import pytest

from conftest import read_rows


def test_progress_tracker_starts_at_zero():
    """A fresh tracker shows nothing done yet."""
    tracker = ProgressTracker()

    assert tracker.simulated_count == 0
    assert tracker.submitted_count == 0
    assert tracker.get_status() == "Simulated: 0 | Submitted: 0"


def test_progress_tracker_counts_simulated_and_submitted():
    """Every update is counted, and the two counters are independent."""
    tracker = ProgressTracker()

    tracker.update_simulated(3)
    tracker.update_submitted(1)

    assert tracker.simulated_count == 3
    assert tracker.submitted_count == 1
    assert tracker.get_status() == "Simulated: 3 | Submitted: 1"


def test_progress_tracker_update_accepts_step():
    """`update_x(n)` adds n, not 1 — a batch of alphas arrives at once."""
    tracker = ProgressTracker()

    tracker.update_simulated(10)
    tracker.update_submitted(4)

    assert tracker.simulated_count == 10
    assert tracker.submitted_count == 4


def test_progress_tracker_is_thread_safe():
    """Three slots updating at once must not lose a single count.

    Without the lock this test fails intermittently: the read-modify-write
    of a counter is not atomic, so two slots can overwrite each other.
    """
    tracker = ProgressTracker()
    per_thread = 200
    threads_count = 3

    def worker():
        for _ in range(per_thread):
            tracker.update_simulated()
            tracker.update_submitted()

    threads = [threading.Thread(target=worker) for _ in range(threads_count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert tracker.simulated_count == per_thread * threads_count
    assert tracker.submitted_count == per_thread * threads_count


def test_progress_tracker_status_includes_quota_when_quota_is_set(tmp_path):
    """With a quota attached the status line names the daily limit."""
    quota = SubmitQuota(path=tmp_path / "submit_quota.log", daily=4)
    tracker = ProgressTracker(quota=quota)

    tracker.update_simulated(2)
    tracker.update_submitted(1)

    status = tracker.get_status()
    assert "Simulated: 2" in status
    assert "Submitted: 1" in status
    # Nothing is written to the quota log yet, so the daily budget is
    # untouched: the tracker counts its own submissions separately.
    assert "Quota: 0/4" in status
    assert "còn 4" in status


def test_progress_tracker_quota_remaining_counts_earlier_runs(tmp_path):
    """The slots left are the slots left TODAY, not the slots of this run.

    A run that already submitted twice (written by an earlier run of the
    same day) leaves two slots, and the tracker must show that — not four.
    """
    quota = SubmitQuota(path=tmp_path / "submit_quota.log", daily=4)
    # Two successful submissions of an earlier run, same day.
    for _ in range(2):
        assert quota.reserve()
        quota.commit()

    tracker = ProgressTracker(quota=quota)
    tracker.update_submitted(1)

    status = tracker.get_status()
    assert "Quota: 2/4" in status
    assert "còn 2" in status


def test_progress_tracker_quota_exhausted_shows_zero_remaining(tmp_path):
    """When the four slots are used up the line says so."""
    quota = SubmitQuota(path=tmp_path / "submit_quota.log", daily=4)
    for _ in range(4):
        assert quota.reserve()
        quota.commit()

    tracker = ProgressTracker(quota=quota)
    tracker.update_submitted(4)

    status = tracker.get_status()
    assert "Quota: 4/4" in status
    assert "còn 0" in status


def test_progress_tracker_hook_into_dispatcher_counts_submissions(
    mock_brain, results_dir, tmp_path
):
    """The dispatcher feeds the tracker: one submitted alpha, one counter.

    This is the wiring the tqdm bar depends on — the tracker's submitted
    counter has to follow the actual submissions, otherwise the bar shows a
    quota that does not match `submit_quota.log`.
    """
    login = type("L", (), {"base_url": mock_brain.base_url,
                            "get_session": lambda self: None})()
    import requests
    guard = SessionGuard(login, requests.Session())
    tracker = ProgressTracker()
    dispatcher = SubmitDispatcher(guard, slots=1, progress_tracker=tracker)

    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8}

    from conftest import run_dispatcher
    run_dispatcher(dispatcher, items=1)

    assert tracker.submitted_count == 1
    # The dispatcher counts a simulation once the platform ACCEPTS the POST:
    # an expression that was generated but throttled (429) or refused was
    # never simulated, so it must not move the counter. The generation
    # counter lives in main(), which counts the expressions it drew.
    assert tracker.simulated_count == 1
    rows = read_rows(results_dir / "success_submit.csv")
    assert len(rows) == 1


def test_progress_tracker_survives_missing_quota_log(tmp_path):
    """A quota whose log does not exist yet reads as zero used."""
    quota = SubmitQuota(path=tmp_path / "does_not_exist.log", daily=4)
    tracker = ProgressTracker(quota=quota)

    status = tracker.get_status()
    assert "Quota: 0/4" in status
    assert "còn 4" in status
