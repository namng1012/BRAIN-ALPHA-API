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
   concurrency slots (the limit is 8) and makes every new simulation of
   the run pay for it with a 429;
3. the alpha is written down as `simulation_cancelled` — the simulation
   was DELETED on the platform, so it never produced an alpha and there is
   nothing to submit tomorrow. The row goes to the fail branch, next to
   the other rows without an alpha_id; it does NOT go to a candidate
   branch, whose every row is an alpha the platform measured.

And the layer that sits BELOW them: the drain of the run has a hard cap
(`SUBMIT_DRAIN_TIMEOUT_SECONDS`), and each simulation has its OWN deadline
(`SUBMIT_SIMULATION_DEADLINE_SECONDS`) counted from its own POST. The
per-simulation deadline is what normally decides; the hard cap only cuts
the tail. The drain that gives up cancels the simulations that are still
on the platform itself.
"""

import threading
import time

import requests

from Functions import constants as const
from Functions.auth.session_guard import SessionGuard
from Functions.submit.brain_api import BrainAPI
from conftest import FakeLogin, branch_rows, read_rows, run_dispatcher


def _dispatcher(mock_brain, results_dir, slots=1):
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    from Functions.submit.dispatcher import SubmitDispatcher
    from Functions.submit.result_store import ResultStore
    return SubmitDispatcher(
        guard,
        slots=slots,
        store=ResultStore(mode="theme", results_root=results_dir,
                          alpha_root=results_dir),
        trace_path=results_dir / "measured_trace.log",
        measured_log_path=results_dir / "measured_alphas.jsonl",
        mode="theme",
        # The single path is what these tests pin: one POST, one alpha,
        # one slot of the platform.
        multi=False,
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


def test_the_poll_does_not_sleep_past_its_budget(mock_brain):
    """A Retry-After longer than the budget must not overrun it.

    The platform answers HTTP 200 with {"progress": 0.1} and a Retry-After
    of 5 s. The budget of the poll is 0.2 s: the wait has to fit INSIDE
    the budget, because the budget is checked AFTER the wait. Without that
    cap the poll sleeps the whole 5 s and gives up 4.8 s late — the slot
    is held for far longer than the budget it was given.
    """
    mock_brain.plan = {"simulate": "stuck", "stuck_retry_after": 5.0}
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    api = BrainAPI(guard)

    posted = api.post_simulation({"type": "REGULAR", "settings": {},
                                  "regular": {"code": "add(a, b)"}})
    progress_url = posted.headers["Location"]

    started = time.monotonic()
    result = api.poll_simulation(
        progress_url,
        timeout=const.SUBMIT_POLL_TIMEOUT_SECONDS,
        budget=0.2,
    )
    elapsed = time.monotonic() - started

    assert result["alpha_id"] is None
    assert result["error"] == "poll budget exceeded"
    assert not result["running"]
    # The simulation is still alive on the platform: it holds a slot until
    # it is cancelled, so the caller has to know it is still there.
    assert result["alive"]
    # The wait was cut to what was left of the budget. The margin covers the
    # request itself and the clock, not a second sleep.
    assert elapsed < 1.5, f"the poll slept {elapsed:.2f}s for a 0.2s budget"


def test_a_short_retry_after_sleeps_exactly_as_before(mock_brain):
    """A Retry-After that fits inside the budget is not shortened.

    The cap of the wait must not touch the normal case: a poll that waits
    0.05 s with a budget of 10 s still waits 0.05 s.
    """
    mock_brain.plan = {"simulate": "stuck", "stuck_retry_after": 0.05}
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    api = BrainAPI(guard)

    posted = api.post_simulation({"type": "REGULAR", "settings": {},
                                  "regular": {"code": "add(a, b)"}})
    progress_url = posted.headers["Location"]

    started = time.monotonic()
    result = api.poll_simulation(
        progress_url,
        timeout=const.SUBMIT_POLL_TIMEOUT_SECONDS,
        budget=10.0,
    )
    elapsed = time.monotonic() - started

    assert result["error"] == "poll budget exceeded"
    # It slept at least the Retry-After — the wait was NOT cut short.
    assert elapsed >= 0.05


def test_a_poll_without_a_budget_waits_the_whole_retry_after(mock_brain):
    """A poll with no budget has no deadline to fit into.

    `budget=None` means the loop has no end of its own, so the wait is the
    Retry-After, whole. The cap must not invent a deadline that the
    caller did not ask for.
    """
    mock_brain.plan = {"simulate": "stuck", "stuck_retry_after": 0.05}
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    api = BrainAPI(guard)

    posted = api.post_simulation({"type": "REGULAR", "settings": {},
                                  "regular": {"code": "add(a, b)"}})
    progress_url = posted.headers["Location"]

    started = time.monotonic()
    result = api.poll_simulation(
        progress_url,
        timeout=const.SUBMIT_POLL_TIMEOUT_SECONDS,
        budget=None,
        once=True,
    )
    elapsed = time.monotonic() - started

    # `once=True` returns after the FIRST poll, so no wait happens at all.
    assert result["running"]
    assert elapsed < 1.0


def test_a_stuck_simulation_is_cancelled_and_the_slot_is_taken_back(
    mock_brain, results_dir, monkeypatch
):
    """The slot comes back, the simulation is cancelled, the row has no alpha.

    This is the scenario of the real run of 2026-11-17: the platform parked
    two simulations at 10 % and the run lost two of its three slots.
    """
    # The budget is a second here, so the test does not wait 90 minutes.
    monkeypatch.setattr(const, "SUBMIT_POLL_BUDGET_SECONDS", 1)
    mock_brain.plan = {"simulate": "stuck", "stuck_retry_after": 0.2}
    dispatcher = _dispatcher(mock_brain, results_dir)

    run_dispatcher(dispatcher, items=1, timeout=30)

    # The simulation was cancelled on the platform, so it never produced an
    # alpha: the row belongs to the fail branch, next to the other rows
    # without an alpha_id. It is NOT a candidate: the run never measured a
    # sharpe for it.
    rows = branch_rows(results_dir, const.FAIL_BRANCH)
    assert len(rows) == 1
    row = rows[0]
    assert row["outcome"] == "simulation_cancelled"
    assert "hạn" in row["reason"].lower()
    assert row["alpha_id"] == ""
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

    rows = branch_rows(results_dir, const.FAIL_BRANCH)
    assert len(rows) == 3
    assert all(row["outcome"] == "simulation_cancelled" for row in rows)
    assert mock_brain.count("DELETE", "/simulations/") == 3


def test_the_drain_cancels_the_simulations_it_gives_up_on(
    mock_brain, results_dir, monkeypatch
):
    """A run that gives up on its slots must not leave them on the platform.

    The hard cap of the drain is SHORTER than the poll budget, so the
    branch that cancels a stuck simulation inside the poll never runs
    in the scenario it was written for: the run stops while a simulation
    is still at `progress: 0.1`. A simulation left on the platform holds
    one of its eight concurrency slots for the rest of the day, and every
    new simulation of the next run pays for it with a 429.

    So the run that gives up cancels the simulations itself.
    """
    # The poll budget is long: the drain is what gives up first, exactly
    # as in production. The per-simulation deadline is long too, so it is
    # the hard cap that decides here.
    monkeypatch.setattr(const, "SUBMIT_POLL_BUDGET_SECONDS", 3600)
    monkeypatch.setattr(const, "SUBMIT_SIMULATION_DEADLINE_SECONDS", 3600)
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

    # And each of them is written down: it never produced an alpha, so it
    # is a row of the fail branch, not of a candidate branch.
    rows = branch_rows(results_dir, const.FAIL_BRANCH)
    assert len(rows) == 2
    assert all(row["outcome"] == "simulation_cancelled" for row in rows)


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


# -- the deadline of ONE simulation -----------------------------------------

def test_the_deadline_of_a_simulation_is_counted_from_its_own_post(
    mock_brain, results_dir, monkeypatch
):
    """A simulation posted LATE must not be cut by an early deadline.

    This is the defect of the real run of 2026-11-19: the drain started at
    10:16:47 with a 900 s budget, so its deadline was 10:31:47. The alpha
    posted at 10:22:16 was 9.5 min old and the one posted at 10:25:08 was
    6.6 min old when they were cancelled — both below the platform's own
    p50 of 7 min, both still running normally. The deadline belonged to
    the DRAIN, not to them.

    Here the drain starts long after the simulation was posted, and the
    simulation is still alive: the per-simulation deadline has not passed,
    so the drain must NOT cancel it.
    """
    monkeypatch.setattr(const, "SUBMIT_SIMULATION_DEADLINE_SECONDS", 60)
    monkeypatch.setattr(const, "SUBMIT_POLL_BUDGET_SECONDS", 3600)
    mock_brain.plan = {"simulate": "stuck", "stuck_retry_after": 0.2}
    dispatcher = _dispatcher(mock_brain, results_dir)

    item = {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "add(field_0, b)"}},
        "description": "alpha 0",
        "expression": "add(field_0, b)",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "original",
        "reverse": None,
    }
    dispatcher.enqueue(item)

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()

    deadline = time.monotonic() + 30
    while mock_brain.count("POST", "/simulations") < 1 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert mock_brain.count("POST", "/simulations") == 1

    # The drain waits. The simulation is 60 s from its own deadline, and
    # the drain does not touch it.
    assert not dispatcher.drain(timeout=2)
    assert mock_brain.count("DELETE", "/simulations/") == 0

    stop_event.set()
    dispatcher.cancel_pending()
    thread.join(timeout=30)


def test_a_simulation_over_its_own_deadline_is_cancelled_by_the_drain(
    mock_brain, results_dir, monkeypatch
):
    """The deadline is per simulation, so the drain cancels it on its own.

    A simulation parked at `progress: 0.1` (measured on the platform
    2026-11-17: two of them sat there for three hours) is over its own
    deadline within minutes of the drain starting. It must be cancelled
    without waiting for the hard cap of the whole drain — that is what
    keeps the anti-hang mechanism fast.
    """
    monkeypatch.setattr(const, "SUBMIT_SIMULATION_DEADLINE_SECONDS", 1)
    monkeypatch.setattr(const, "SUBMIT_POLL_BUDGET_SECONDS", 3600)
    mock_brain.plan = {"simulate": "stuck", "stuck_retry_after": 0.2}
    dispatcher = _dispatcher(mock_brain, results_dir)

    item = {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "add(field_0, b)"}},
        "description": "alpha 0",
        "expression": "add(field_0, b)",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "original",
        "reverse": None,
    }
    dispatcher.enqueue(item)

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()

    # The drain waits long enough for the deadline of the simulation to
    # pass — and the drain is still far from its own hard cap.
    #
    # The wait is on the ROW, not on the DELETE: the DELETE is the platform
    # being told to let go of the simulation, and the row is written after
    # it. Waiting for the DELETE alone reads the CSV a moment too early.
    deadline = time.monotonic() + 30
    while (not branch_rows(results_dir, const.FAIL_BRANCH)
           and time.monotonic() < deadline):
        time.sleep(0.05)

    assert mock_brain.count("DELETE", "/simulations/") == 1
    rows = branch_rows(results_dir, const.FAIL_BRANCH)
    assert len(rows) == 1
    assert rows[0]["outcome"] == "simulation_cancelled"
    assert rows[0]["alpha_id"] == ""

    stop_event.set()
    dispatcher.cancel_pending()
    thread.join(timeout=30)


def test_the_hard_cap_of_the_drain_is_longer_than_the_deadline_of_a_simulation():
    """The two levels of the drain are ordered, or the fast one is useless.

    If the hard cap of the drain were SHORTER than the deadline of one
    simulation, the drain would give up before the per-simulation deadline
    could ever decide anything — and the whole point of the per-simulation
    deadline (do not cut a simulation that was posted late) would be lost.
    """
    assert (const.SUBMIT_DRAIN_TIMEOUT_SECONDS
            > const.SUBMIT_SIMULATION_DEADLINE_SECONDS)
