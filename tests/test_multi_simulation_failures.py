"""The failures of the multi-simulation path while the run is stopping.

A run of the mode `theme` posts its alphas in BATCHES. A batch is one slot
of the platform, however many alphas it carries, and a batch fails AS A
UNIT: the platform refuses the whole list, the parent dies, or the run is
stopped while the batch is in the air. These tests pin what happens to the
alphas of a batch in each of those cases — every alpha has to end up with
exactly one row, and a batch that is left on the platform has to be
cancelled, so it does not hold one of the slots of the platform for the
rest of the day.
"""

import threading
import time

import pytest
import requests
from conftest import FakeLogin, all_rows, branch_rows

from Functions import constants as const
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher
from Functions.submit.result_store import ResultStore


@pytest.fixture(autouse=True)
def short_poll_budget(monkeypatch):
    """Shorten the budgets so a test does not wait for the production ones.

    The budget of the poll is 5400 s in production and the deadline of a
    simulation is 2700 s: a test that waits for either of them would hang
    for an hour. The waits themselves are shortened too — the platform
    that answers 5xx has to be asked again, and hammering it without a
    wait would flood the fake.
    """
    monkeypatch.setattr(const, "SUBMIT_POLL_BUDGET_SECONDS", 2)
    monkeypatch.setattr(const, "SUBMIT_RETRY_WAIT_SECONDS", 0.2)


def _dispatcher(mock_brain, results_dir, mode="theme", slots=3, login=None):
    login = login or FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(
        guard,
        slots=slots,
        store=ResultStore(mode=mode, results_root=results_dir,
                          alpha_root=results_dir),
        trace_path=results_dir / "measured_trace.log",
        measured_log_path=results_dir / "measured_alphas.jsonl",
        mode=mode,
    )
    return dispatcher, guard, login


def _item(index, region="USA", delay=1, universe="TOP3000"):
    return {
        "payload": {"type": "REGULAR",
                    "settings": {"region": region, "delay": delay,
                                 "universe": universe},
                    "regular": {"code": f"add(field_{index}, b)"}},
        "description": f"alpha {index}",
        "expression": f"add(field_{index}, b)",
        "scope": {"region": region, "delay": delay, "universe": universe},
        "source": "original",
    }


def _run(dispatcher, items, timeout=60):
    for item in items:
        dispatcher.enqueue(item)
    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    dispatcher.close_input()
    drained = dispatcher.drain(timeout=timeout)
    stop_event.set()
    thread.join(timeout=timeout)
    return drained


# -- 1. The parent that dies -------------------------------------------------

def test_a_parent_that_answers_500_gives_up_on_the_batch(mock_brain, results_dir):
    """The platform is unwell: the batch is given up on, not polled for ever.

    The budget of the poll is what ends this — without it the slot that
    polls the parent would wait for ever on a platform that answers 5xx
    for ever, and the run would never end.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "multi_parent": "http_500"}
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(4)], timeout=30)

    rows = all_rows(results_dir)
    assert len(rows) == 4, "every alpha of the batch gets a row"
    assert all(r["outcome"] == "simulation_cancelled" for r in rows)
    # The batch was cancelled on the platform: it must not hold a slot.
    assert mock_brain.count("DELETE", "/simulations") >= 1


def test_a_parent_that_answers_500_is_polled_again_before_it_is_given_up(
        mock_brain, results_dir):
    """A 5xx is not a verdict: the parent is polled again.

    The platform may answer 5xx once and then answer normally, and the
    alphas of the batch are not lost because of one bad answer.
    """
    calls = {"n": 0}

    class _Plan(dict):
        def get(self, key, default=None):
            if key == "multi_parent":
                calls["n"] += 1
                return "http_500" if calls["n"] == 1 else "ok"
            return dict.get(self, key, default)

    mock_brain.plan = _Plan({"simulate": "ok", "sharpe": 1.8})
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(4)], timeout=30)

    rows = all_rows(results_dir)
    assert len(rows) == 4
    assert all(r["outcome"] == "potential" for r in rows)
    assert calls["n"] >= 2, "the parent was not polled again"


def test_a_parent_that_never_finishes_is_cancelled_by_the_deadline(
        mock_brain, results_dir, monkeypatch):
    """A parent parked at `progress: 0.1` is given up on.

    The deadline of the simulation is counted from its own POST, so the
    batch is cancelled and every alpha of it gets its row.
    """
    monkeypatch.setattr(const, "SUBMIT_SIMULATION_DEADLINE_SECONDS", 1)
    monkeypatch.setattr(const, "SUBMIT_POLL_BUDGET_SECONDS", 1)
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "multi_parent": "multi_stuck",
                       "stuck_retry_after": 1}
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(4)], timeout=30)

    rows = all_rows(results_dir)
    assert len(rows) == 4
    assert all(r["outcome"] == "simulation_cancelled" for r in rows)
    assert mock_brain.count("DELETE", "/simulations") >= 1


# -- 2. The parent that answers nothing usable ------------------------------

def test_a_parent_with_an_empty_body_gives_up_on_the_batch(mock_brain, results_dir):
    """An empty body is a system error of the attempt, not a verdict."""
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "multi_parent": "empty_body"}
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(4)], timeout=30)

    rows = all_rows(results_dir)
    assert len(rows) == 4
    assert all(r["outcome"] in ("simulation_error", "simulation_cancelled")
               for r in rows)


def test_a_parent_that_produces_no_child_gives_up_on_the_batch(mock_brain,
                                                               results_dir):
    """The platform accepted the list and started no child of it.

    The alphas of the batch never existed on the platform, so they all get
    their row and none of them is posted again.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "multi_parent": "no_children"}
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(4)], timeout=30)

    rows = all_rows(results_dir)
    assert len(rows) == 4
    assert all(r["outcome"] == "simulation_error" for r in rows)
    assert all(r["alpha_id"] == "" for r in rows)
    # The batch was posted exactly once: a batch that produced no child is
    # not posted again.
    lists = [r["body"] for r in mock_brain.requests
             if r["method"] == "POST" and r["path"] == "/simulations"]
    assert len(lists) == 1


def test_a_parent_that_reports_an_error_gives_up_on_the_batch(mock_brain,
                                                               results_dir):
    """`status: ERROR` with no child: the batch is over, and it says so."""
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "multi_parent": "error_status"}
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(4)], timeout=30)

    rows = all_rows(results_dir)
    assert len(rows) == 4
    assert all(r["outcome"] == "simulation_error" for r in rows)


# -- 3. The child that is gone ----------------------------------------------

def test_a_child_that_is_gone_does_not_take_its_siblings_with_it(mock_brain,
                                                                 results_dir):
    """A child the platform deleted answers 404: it gets its own row.

    The siblings that produced an alpha are still measured — the platform
    cancels the children of a batch when one of them dies, but a child
    that was DELETED is a child that never existed, and the alphas around
    it are not affected.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "multi_child_gone": 1}
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(4)], timeout=30)

    rows = all_rows(results_dir)
    assert len(rows) == 4
    failures = [r for r in rows if r["outcome"] != "potential"]
    assert len(failures) == 1
    assert failures[0]["alpha_id"] == ""
    potential = branch_rows(results_dir, "theme_potential")
    assert len(potential) == 3


# -- 4. The session that dies -----------------------------------------------

def test_a_dead_session_cancels_the_batch_in_the_air(mock_brain, results_dir):
    """The session dies while the parent is polled: the batch is cancelled.

    Nobody will ever poll that batch again, and a batch left on the
    platform holds one of its slots for the rest of the day — every new
    batch of the next run would pay for it with a 429.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "multi_parent": "session_401_once"}
    login = FakeLogin(mock_brain.base_url, session_available=False)
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir, login=login)

    _run(dispatcher, [_item(i, region="USA") for i in range(4)], timeout=30)

    assert dispatcher.session_dead
    assert guard.dead
    assert guard.persona_failed
    # One re-login was spent, and it failed.
    assert login.get_session_calls == 1
    # The batch was cancelled on the platform.
    assert mock_brain.count("DELETE", "/simulations") >= 1


def test_a_session_that_dies_and_comes_back_keeps_the_batch(mock_brain,
                                                              results_dir):
    """A 401 that a re-login fixes does not lose the batch.

    The client polls the SAME url again — posting the list a second time
    would create a second set of alphas outside the batch.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "multi_parent": "session_401_once"}
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(4)], timeout=30)

    assert not dispatcher.session_dead
    assert login.get_session_calls == 1, "exactly one re-login was spent"
    rows = all_rows(results_dir)
    assert len(rows) == 4
    assert all(r["outcome"] == "potential" for r in rows)
    # The batch was posted exactly once.
    lists = [r["body"] for r in mock_brain.requests
             if r["method"] == "POST" and r["path"] == "/simulations"]
    assert len(lists) == 1


# -- 5. The stop of the run --------------------------------------------------

def test_the_stop_of_the_run_drops_the_batches_that_were_not_posted(
        mock_brain, results_dir):
    """A batch that was sealed but not posted is dropped, and it is not posted.

    The alphas of that batch never reached the platform, and a stopped run
    does not start a new simulation — the drop is the same one the single
    path does with the payloads it never posted.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir)

    items = [_item(i, region="USA") for i in range(10)]
    for item in items:
        dispatcher.enqueue(item)
    dispatcher.close_input()
    # The batch is sealed and waiting for a slot. The run is stopped.
    dispatcher.begin_drain()

    assert dispatcher.pending_count() == 0
    # Nothing was posted: a stopped run does not start a new simulation.
    assert mock_brain.count("POST", "/simulations") == 0


def test_the_stop_of_the_run_keeps_the_batch_that_is_already_on_the_platform(
        mock_brain, results_dir):
    """A batch that is on the platform is polled to the end.

    The alphas of that batch are the ones the operator asked for: the
    simulation keeps running there, and its result is what is waited for.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "response_delay": {"0": 0.5}}
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir)

    items = [_item(i, region="USA") for i in range(4)]
    for item in items:
        dispatcher.enqueue(item)
    dispatcher.close_input()

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    # Wait until the batch is on the platform, then stop the run.
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if mock_brain.count("POST", "/simulations"):
            break
        time.sleep(0.02)
    dispatcher.begin_drain()

    drained = dispatcher.drain(timeout=30)
    stop_event.set()
    thread.join(timeout=30)

    assert drained
    rows = all_rows(results_dir)
    assert len(rows) == 4
    assert all(r["outcome"] == "potential" for r in rows)


def test_the_drain_ends_when_the_run_was_stopped_with_a_batch_waiting(
        mock_brain, results_dir):
    """The drain does not wait for a batch that will never be posted.

    A batch that sits on the ready list is never taken while the run is
    draining, so a drain that waits for it waits for ever — the run would
    hang for the whole drain timeout.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir)

    for item in [_item(i, region="USA") for i in range(10)]:
        dispatcher.enqueue(item)
    dispatcher.close_input()
    dispatcher.begin_drain()

    started = time.monotonic()
    drained = dispatcher.drain(timeout=30)
    elapsed = time.monotonic() - started

    assert drained, "the drain hung on a batch that was never posted"
    assert elapsed < 20, f"the drain took {elapsed:.1f}s"


def test_the_cancel_of_a_pending_batch_writes_a_row_for_every_alpha(
        mock_brain, results_dir):
    """When the drain gives up, the batches still on the platform are cancelled.

    A batch left in the queue of the platform keeps one of its slots for
    the rest of the day, and every new batch of the next run pays for it
    with a 429.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "multi_parent": "multi_stuck",
                       "stuck_retry_after": 1}
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir)

    items = [_item(i, region="USA") for i in range(4)]
    for item in items:
        dispatcher.enqueue(item)
    dispatcher.close_input()

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if mock_brain.count("POST", "/simulations"):
            break
        time.sleep(0.02)

    cancelled = dispatcher.cancel_pending()
    stop_event.set()
    thread.join(timeout=30)

    assert cancelled >= 1
    rows = all_rows(results_dir)
    assert len(rows) == 4
    assert all(r["outcome"] == "simulation_cancelled" for r in rows)
    assert mock_brain.count("DELETE", "/simulations") >= 1


# -- 6. The platform that refuses the whole list ----------------------------

def test_a_list_that_the_platform_refuses_gives_up_on_every_alpha(
        mock_brain, results_dir):
    """A 400 of the POST is permanent: every alpha of the batch gets its row."""
    mock_brain.plan = {"simulate": "http_400"}
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(4)], timeout=30)

    rows = all_rows(results_dir)
    assert len(rows) == 4
    assert all(r["outcome"] == "simulation_error" for r in rows)
    assert all("400" in r["reason"] for r in rows)
    # A 400 is permanent: the list is not posted again.
    lists = [r["body"] for r in mock_brain.requests
             if r["method"] == "POST" and r["path"] == "/simulations"]
    assert len(lists) == 1


def test_a_list_that_the_platform_refuses_with_500_is_retried(mock_brain,
                                                              results_dir):
    """A 5xx of the POST is the platform being unwell: the list is retried."""
    calls = {"n": 0}

    class _Plan(dict):
        def get(self, key, default=None):
            if key == "simulate":
                calls["n"] += 1
                return "http_500" if calls["n"] <= 2 else "ok"
            return dict.get(self, key, default)

    mock_brain.plan = _Plan({"simulate": "ok", "sharpe": 1.8})
    dispatcher, guard, login = _dispatcher(mock_brain, results_dir)

    _run(dispatcher, [_item(i, region="USA") for i in range(4)], timeout=30)

    rows = all_rows(results_dir)
    assert len(rows) == 4
    assert all(r["outcome"] == "potential" for r in rows)
    assert calls["n"] >= 3, "the list was not retried after the 500"
