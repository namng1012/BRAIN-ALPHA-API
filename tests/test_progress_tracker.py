"""The progress tracker of the run: counters and thread safety.

The tracker is what the tqdm progress bar shows. Two things matter about it
and both are easy to break:

1. the counter is written by three slots at once, so it must not be
   lost — an update under a lock is the only correct way;
2. the status line is a pure function of the counter, so it is asserted
   exactly rather than by eyeballing the output.
"""
import threading

from Functions.display.display import ProgressTracker
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher

import pytest

from conftest import read_rows, run_dispatcher


def test_progress_tracker_starts_at_zero():
    """A fresh tracker shows nothing done yet."""
    tracker = ProgressTracker()

    assert tracker.simulated_count == 0
    assert tracker.get_status() == "Simulated: 0"


def test_progress_tracker_counts_simulated():
    """Every update is counted."""
    tracker = ProgressTracker()

    tracker.update_simulated(3)

    assert tracker.simulated_count == 3
    assert tracker.get_status() == "Simulated: 3"


def test_progress_tracker_update_accepts_step():
    """`update_x(n)` adds n, not 1 — a batch of alphas arrives at once."""
    tracker = ProgressTracker()

    tracker.update_simulated(10)

    assert tracker.simulated_count == 10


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

    threads = [threading.Thread(target=worker) for _ in range(threads_count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert tracker.simulated_count == per_thread * threads_count


def test_progress_tracker_hook_into_dispatcher_counts_simulations(
    mock_brain, results_dir
):
    """The dispatcher feeds the tracker: one simulated alpha, one counter.

    This is the wiring the tqdm bar depends on — the counter has to follow
    the actual simulations, otherwise the bar shows a number that does not
    match the result CSVs.
    """
    import requests
    login = type("L", (), {"base_url": mock_brain.base_url,
                            "get_session": lambda self: None})()
    guard = SessionGuard(login, requests.Session())
    tracker = ProgressTracker()
    dispatcher = SubmitDispatcher(guard, slots=1, progress_tracker=tracker)

    mock_brain.plan = {"simulate": "ok", "check": "pass", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    # The dispatcher counts a simulation once the platform ACCEPTS the POST:
    # an expression that was generated but throttled (429) or refused was
    # never simulated, so it must not move the counter. The generation
    # counter lives in main(), which counts the expressions it drew.
    assert tracker.simulated_count == 1
    rows = read_rows(results_dir / "success_submit.csv")
    assert len(rows) == 1
