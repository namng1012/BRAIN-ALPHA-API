"""The anti-hang mechanism of the submit pipeline.

The platform can park a simulation at `progress: 0.1` and never move it
(measured on the real platform, 2026-11-17: two simulations sat there for
three hours). Such a simulation holds the slot that is polling it for ever,
so the run loses a slot — and, without a bound, never finishes.

These tests pin the three layers of the defence:

1. the poll of ONE simulation has a budget (`SUBMIT_POLL_BUDGET_SECONDS`):
   the slot is given back when the budget is spent;
2. the simulation is CANCELLED on the platform when the budget runs out —
   a simulation left in the platform's queue occupies one of its
   concurrency slots (the limit is 7) and makes every new simulation of
   the run pay for it with a 429;
3. the alpha is written down as a SYSTEM error (`submit_error`), not as a
   broken alpha: the expression is not what is wrong.

And the layer that sits BELOW them: the drain of the run has a timeout
(`SUBMIT_DRAIN_TIMEOUT_SECONDS`) that is SHORTER than the poll budget, so
the budget of the poll never runs out in the very scenario it was written
for. The run that gives up cancels the simulations that are still on the
platform itself.
"""

import threading
import time

import requests

from Functions import constants as const
from Functions.auth.session_guard import SessionGuard
from Functions.submit.brain_api import BrainAPI
from conftest import FakeLogin, read_rows, run_dispatcher


def _dispatcher(mock_brain, results_dir, slots=1):
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    from Functions.submit.dispatcher import SubmitDispatcher
    from Functions.submit.quota import SubmitQuota
    from Functions.submit.result_store import ResultStore
    return SubmitDispatcher(
        guard,
        slots=slots,
        store=ResultStore(results_dir, results_dir / "alphas", const.OUTCOME_CSV_PATH),
        quota=SubmitQuota(path=results_dir / "submit_quota.log"),
        trace_path=results_dir / "submit_trace.log",
        submit_log_path=results_dir / "submitted_alphas.jsonl",
    )


def test_poll_gives_up_when_the_budget_is_spent(mock_brain):
    """A simulation that never finishes must not hold the slot for ever.

    The platform answers HTTP 200 with {"progress": 0.1} and a Retry-After
    for ever. The poll has a budget for the WHOLE loop, so it gives up on
    its own instead of waiting for a verdict that never comes.
    """
    mock_brain.plan = {"simulate": "stuck", "stuck_retry_after": 0.01}
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    api = BrainAPI(guard)

    # A real simulation of the mock: the platform has to know the id, or
    # it answers 404 and the poll would be waiting for something else.
    posted = api.post_simulation({"type": "REGULAR", "settings": {},
                                  "regular": {"code": "add(a, b)"}})
    progress_url = posted.headers["Location"]

    result = api.poll_simulation(
        progress_url,
        timeout=const.SUBMIT_POLL_TIMEOUT_SECONDS,
        budget=0.05,
    )

    assert result["alpha_id"] is None
    assert result["error"] == "poll budget exceeded"
    assert not result["running"]


def test_a_stuck_simulation_is_cancelled_and_the_slot_is_taken_back(
    mock_brain, results_dir, monkeypatch
):
    """The slot comes back, the simulation is cancelled, the alpha is a system error.

    This is the scenario of the real run of 2026-11-17: the platform parked
    two simulations at 10 % and the run lost two of its three slots.
    """
    # The budget is a second here, so the test does not wait 90 minutes.
    monkeypatch.setattr(const, "SUBMIT_POLL_BUDGET_SECONDS", 1)
    mock_brain.plan = {"simulate": "stuck", "stuck_retry_after": 0.2}
    dispatcher = _dispatcher(mock_brain, results_dir)

    run_dispatcher(dispatcher, items=1, timeout=30)

    rows = read_rows(results_dir / "submitable.csv")
    assert len(rows) == 1
    row = rows[0]
    # A system error, not a verdict on the alpha: the expression is not
    # what is wrong, the platform is.
    assert row["outcome"] == "submit_error"
    assert "budget" in row["reason"].lower()
    # The simulation was cancelled on the platform, so it does not keep
    # one of the platform's concurrency slots for the rest of the day.
    assert mock_brain.count("DELETE", "/simulations/") == 1
    # And it really is gone: a GET of it answers 404.
    sim_path = mock_brain.paths("DELETE")[0]
    r = requests.get(f"{mock_brain.base_url}{sim_path}", timeout=5)
    assert r.status_code == 404


def test_the_run_keeps_going_after_a_stuck_simulation(mock_brain, results_dir, monkeypatch):
    """One stuck simulation must not take the whole run down with it.

    The slot is given back after the budget, so the next alpha of the run
    is simulated normally.
    """
    monkeypatch.setattr(const, "SUBMIT_POLL_BUDGET_SECONDS", 1)
    mock_brain.plan = {"simulate": "stuck", "stuck_retry_after": 0.2}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=2)

    items = []
    for i in range(3):
        item = {
            "payload": {"type": "REGULAR", "settings": {},
                        "regular": {"code": f"add(field_{i}, b)"}},
            "description": f"alpha {i}",
            "expression": f"add(field_{i}, b)",
            "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
            "source": "original",
            "reverse": None,
        }
        items.append(item)
        dispatcher.enqueue(item)

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    # The dispatcher stops on its own: the three stuck simulations each
    # cost one budget, and the budget is one second here.
    assert dispatcher.drain(timeout=60)
    stop_event.set()
    thread.join(timeout=30)

    rows = read_rows(results_dir / "submitable.csv")
    assert len(rows) == 3
    assert all(row["outcome"] == "submit_error" for row in rows)
    assert mock_brain.count("DELETE", "/simulations/") == 3


def test_the_drain_cancels_the_simulations_it_gives_up_on(
    mock_brain, results_dir, monkeypatch
):
    """A run that gives up on its slots must not leave them on the platform.

    The drain timeout (900 s) is SHORTER than the poll budget (5400 s), so
    the branch that cancels a stuck simulation inside the poll never runs
    in the scenario it was written for: the run stops while a simulation
    is still at `progress: 0.1`. A simulation left on the platform holds
    one of its seven concurrency slots for the rest of the day, and every
    new simulation of the next run pays for it with a 429.

    So the run that gives up cancels the simulations itself.
    """
    # The poll budget is long: the drain is what gives up first, exactly
    # as in production (900 s against 5400 s).
    monkeypatch.setattr(const, "SUBMIT_POLL_BUDGET_SECONDS", 3600)
    monkeypatch.setattr(const, "SUBMIT_DRAIN_TIMEOUT_SECONDS", 1)
    mock_brain.plan = {"simulate": "stuck", "stuck_retry_after": 0.2}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=2)

    items = []
    for i in range(2):
        item = {
            "payload": {"type": "REGULAR", "settings": {},
                        "regular": {"code": f"add(field_{i}, b)"}},
            "description": f"alpha {i}",
            "expression": f"add(field_{i}, b)",
            "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
            "source": "original",
            "reverse": None,
        }
        items.append(item)
        dispatcher.enqueue(item)

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()

    # Both simulations are posted and stuck before the drain is tried:
    # a payload that was never posted has no simulation on the platform.
    deadline = time.monotonic() + 30
    while mock_brain.count("POST", "/simulations") < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert mock_brain.count("POST", "/simulations") == 2

    # The drain gives up: the slots are stuck on a simulation that the
    # platform never finishes.
    assert not dispatcher.drain(timeout=1)
    stop_event.set()
    dispatcher.cancel_pending()
    thread.join(timeout=30)

    # Both simulations are cancelled on the platform: they do not keep a
    # concurrency slot of the platform for the rest of the day.
    assert mock_brain.count("DELETE", "/simulations/") == 2
    for path in mock_brain.paths("DELETE"):
        r = requests.get(f"{mock_brain.base_url}{path}", timeout=5)
        assert r.status_code == 404

    # And each of them is written down: a SYSTEM error, not a verdict on
    # the alpha.
    rows = read_rows(results_dir / "submitable.csv")
    assert len(rows) == 2
    assert all(row["outcome"] == "submit_error" for row in rows)


def test_a_simulation_cancelled_on_the_platform_ends_its_poll(
    mock_brain, results_dir, monkeypatch
):
    """A cancelled simulation answers 404: the poll has to give the slot back.

    Without this, the poll of a cancelled simulation would keep asking
    for it until the whole budget is spent — the slot would stay busy for
    a simulation that will never answer again.
    """
    monkeypatch.setattr(const, "SUBMIT_POLL_BUDGET_SECONDS", 30)
    mock_brain.plan = {"simulate": "stuck", "stuck_retry_after": 0.2}
    dispatcher = _dispatcher(mock_brain, results_dir)
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    api = BrainAPI(guard)

    posted = api.post_simulation({"type": "REGULAR", "settings": {},
                                  "regular": {"code": "add(a, b)"}})
    progress_url = posted.headers["Location"]
    api.cancel_simulation(progress_url)

    result = api.poll_simulation(progress_url, budget=30)

    assert result["alpha_id"] is None
    assert result["error"] == "simulation gone (HTTP 404)"
    assert not result["running"]
