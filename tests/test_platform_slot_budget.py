"""The budget of the concurrency slots of the platform, and the 429 it causes.

The platform holds a slot of its own for every simulation that is running
on its side — the limit was measured at 8 (2026-11-26). A simulation that
the client abandons keeps that slot for the rest of the day, and every new
simulation is then refused with a 429
`CONCURRENT_SIMULATION_LIMIT_EXCEEDED`.

These tests pin the three defences of the run against that:

1. THE COUNT: the run counts the slots of the platform it holds, and it
   never POSTs while its count is at `SUBMIT_SLOTS`. The count is the
   number of simulations it posted that have not finished, plus the POSTs
   that are in flight.
2. THE DELETION: a simulation that the run gives up on is DELETED on the
   platform (`DELETE /simulations/{id}`), so it stops holding a slot.
3. THE RE-QUEUE: a payload the platform refused with a 429 is not a broken
   alpha — it goes back to the queue and is simulated when the platform has
   room again.
"""

import threading

import requests

from Functions import constants as const
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher

from conftest import FakeLogin, all_rows, branch_rows


def _dispatcher(mock_brain, results_dir, slots=3):
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    return SubmitDispatcher(
        guard,
        slots=slots,
        trace_path=results_dir / "measured_trace.log",
        measured_log_path=results_dir / "measured_alphas.jsonl",
        mode="theme",
        # The single path is what these tests pin: one POST, one alpha,
        # one slot of the platform.
        multi=False,
    )


def _item(index):
    return {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": f"add(field_{index}, b)"}},
        "description": f"alpha {index}",
        "expression": f"add(field_{index}, b)",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "original",
    }


# -- 1. The count of the slots ---------------------------------------------

def test_the_run_never_posts_while_its_count_is_at_the_limit(mock_brain,
                                                            results_dir):
    """The run waits for a free slot instead of asking the platform for one.

    Three slots, four payloads: the fourth must not be posted while three
    simulations are running on the platform. The run waits for one of them
    to be over.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "response_delay": {"0": 0.6, "1": 0.6, "2": 0.6}}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=3)

    for i in range(4):
        dispatcher.enqueue(_item(i))

    # While the three simulations are running, the run holds three slots of
    # the platform — so it does not POST a fourth one.
    posted_while_full = []
    original_post = dispatcher.api.post_simulation

    def watched_post(payload):
        posted_while_full.append(dispatcher.holds_count())
        return original_post(payload)

    dispatcher.api.post_simulation = watched_post

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    assert dispatcher.drain(timeout=60)
    stop_event.set()
    thread.join(timeout=60)

    # Every POST happened while the run held no more slots of the platform
    # than the limit: the POST in flight counts as one of them.
    assert posted_while_full, "nothing was posted"
    assert max(posted_while_full) <= dispatcher.slots, (
        f"a POST went out while the run held {max(posted_while_full)} slots "
        f"of the platform (the limit is {dispatcher.slots})"
    )
    # All four alphas are accounted for.
    assert len(all_rows(results_dir)) == 4


def test_the_count_of_the_slots_is_zero_at_the_end(mock_brain, results_dir):
    """Every slot of the platform comes back when the run is over.

    A run that ends while holding a slot of the platform is a run that
    makes the next one pay for it with a 429.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=3)

    for i in range(5):
        dispatcher.enqueue(_item(i))

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    assert dispatcher.drain(timeout=60)
    stop_event.set()
    thread.join(timeout=60)

    assert dispatcher.holds_count() == 0


# -- 2. The deletion of the simulations that are given up -------------------

def test_a_simulation_that_times_out_is_deleted(mock_brain, results_dir):
    """A simulation left running on the platform holds one of its slots.

    The run deletes it, so the slot comes back at once — the next run of the
    day is not refused with a 429 because of it.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "poll_timeout": {0: 0.5},
                       "alpha_delay": {0: 10.0}}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=2)

    original = const.SUBMIT_POLL_TIMEOUT_SECONDS
    const.SUBMIT_POLL_TIMEOUT_SECONDS = 0.5
    try:
        dispatcher.enqueue(_item(0))
        stop_event = threading.Event()
        thread = threading.Thread(target=dispatcher.run, args=(stop_event,),
                                  daemon=True)
        thread.start()
        assert dispatcher.drain(timeout=30)
        stop_event.set()
        thread.join(timeout=30)
    finally:
        const.SUBMIT_POLL_TIMEOUT_SECONDS = original

    # The simulation was DELETED on the platform.
    assert mock_brain.count("DELETE", "/simulations/") == 1
    # And the row says so: it never produced an alpha.
    rows = branch_rows(results_dir, const.FAIL_BRANCH)
    assert len(rows) == 1
    assert rows[0]["outcome"] == "simulation_cancelled"
    assert rows[0]["alpha_id"] == ""
    # The slot of the platform came back.
    assert dispatcher.holds_count() == 0


# -- 3. The re-queue of a throttled payload --------------------------------

def test_a_throttled_payload_goes_back_to_the_queue(mock_brain, results_dir):
    """A 429 is not a broken alpha: the payload is simulated later.

    The platform refused the simulation because it was full, not because
    the payload was bad. The alpha goes back to the END of the queue and
    is simulated when the platform has room again — so it is never lost
    after the first refusal.
    """
    mock_brain.plan = {"simulate": "http_429_concurrent"}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=3)

    item = _item(0)
    dispatcher.enqueue(item)
    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    dispatcher.drain(timeout=60)
    stop_event.set()
    thread.join(timeout=60)

    # The platform was asked again: the first refusal did not drop the
    # alpha. The payload was put back `SUBMIT_THROTTLE_MAX_REQUEUE` times
    # and refused once more after that, so it was given up.
    # (The number of POSTs is larger than that: `post_simulation` retries a
    # 429 inside itself before it gives the refusal back.)
    assert mock_brain.count("POST", "/simulations") > 1
    assert item["throttle_count"] == const.SUBMIT_THROTTLE_MAX_REQUEUE + 1
    # Nothing was written on the first refusal: the alpha was not thrown
    # away.
    rows = all_rows(results_dir)
    assert len(rows) == 1
    assert rows[0]["outcome"] == "simulation_error"
    assert "429" in rows[0]["reason"]


def test_a_payload_is_given_up_after_too_many_refusals(mock_brain, results_dir):
    """A platform that stays full for ever does not keep the run waiting.

    After `SUBMIT_THROTTLE_MAX_REQUEUE` refusals the payload is given up
    and its row is written, so the run can end.
    """
    mock_brain.plan = {"simulate": "http_429_concurrent"}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=3)

    dispatcher.enqueue(_item(0))
    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    dispatcher.drain(timeout=60)
    stop_event.set()
    thread.join(timeout=60)

    rows = all_rows(results_dir)
    assert len(rows) == 1
    assert rows[0]["outcome"] == "simulation_error"
    assert "429" in rows[0]["reason"]
    # Nothing is left in the queue: the run can end.
    assert dispatcher.pending_count() == 0
    # The slot of the platform came back: the refusal started nothing.
    assert dispatcher.holds_count() == 0
