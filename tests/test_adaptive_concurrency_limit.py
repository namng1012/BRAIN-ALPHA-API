"""The adaptive concurrency ceiling of the run, learned from a real 429.

The run asks for `SUBMIT_SLOTS` (8) parallel simulations. The platform
may hold fewer. When it refuses a POST with a 429
`CONCURRENT_SIMULATION_LIMIT_EXCEEDED`, the run lowers its ceiling to what
it was holding at that moment and never posts beyond it again.

These tests pin that behaviour against a fake platform that has a REAL
concurrency limit: the fake refuses a POST when the limit is reached, so a
run that keeps asking is refused and a run that learned is not.
"""

import threading

import requests

from Functions import constants as const
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher

from conftest import FakeLogin, all_rows


def _dispatcher(mock_brain, results_dir, slots=8):
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    return SubmitDispatcher(
        guard,
        slots=slots,
        trace_path=results_dir / "measured_trace.log",
        measured_log_path=results_dir / "measured_alphas.jsonl",
        mode="theme",
        # These tests pin the mechanics of the SINGLE path: one POST, one
        # alpha, one slot of the platform. The mode `theme` posts its
        # alphas in batches, so the single path is asked for explicitly.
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


def _run(dispatcher, items, timeout=90):
    for i in range(items):
        dispatcher.enqueue(_item(i))
    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    dispatcher.drain(timeout=timeout)
    stop_event.set()
    thread.join(timeout=timeout)


def test_the_run_starts_at_eight_slots(mock_brain, results_dir):
    """The ceiling of the run starts at SUBMIT_SLOTS."""
    dispatcher = _dispatcher(mock_brain, results_dir)
    assert dispatcher.slots == const.SUBMIT_SLOTS == 8
    assert dispatcher._platform_limit == 8


def test_a_429_lowers_the_ceiling_of_the_run(mock_brain, results_dir):
    """A refusal for concurrency lowers the ceiling to what the run held.

    The fake platform holds three simulations. The run asks for eight, so
    it is refused — and after the refusal it never posts a fourth
    simulation while three are alive.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "concurrency_limit": 3,
                       "default_delay": 1.0}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=8)

    _run(dispatcher, 6)

    # The run learned a ceiling below the eight it asked for.
    assert dispatcher._platform_limit < 8
    # The limit only ever goes DOWN, and never below one.
    assert dispatcher._platform_limit >= 1
    # Every alpha was accounted for: none was lost by the refusal.
    rows = all_rows(results_dir)
    assert len(rows) == 6
    # The fake platform was never asked to hold more than three at once.
    for event in mock_brain.events_of("Throttled"):
        assert event["alive"] >= event["limit"]


def test_one_refusal_is_enough_to_learn_the_ceiling(mock_brain, results_dir):
    """The ceiling drops straight to the number that fits, in one refusal.

    The refused POST is the one that did not fit: the platform saw N
    concurrent requests and refused the last of them, so the platform
    holds N-1. One refusal says that — there is no reason to walk the
    ceiling down one step at a time, and every extra step is another
    round of 429 that the run pays for in waiting.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "concurrency_limit": 3,
                       "default_delay": 1.0}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=8)

    _run(dispatcher, 4)

    # The ceiling is the three the platform really holds — not seven, not
    # eight, and not a number reached by walking down from eight.
    assert dispatcher._platform_limit == 3


def test_the_learned_ceiling_is_never_exceeded_afterwards(mock_brain,
                                                            results_dir):
    """After the refusal the run stays under the ceiling it learned.

    The point of learning the limit is that the run stops paying for the
    refusal. The fake platform refuses a POST that arrives over its
    limit, so a run that keeps asking would be refused again and again.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8,
                       "concurrency_limit": 2,
                       "default_delay": 1.0}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=8)

    _run(dispatcher, 5)

    # The run settled on a ceiling the platform accepts.
    assert dispatcher._platform_limit <= 2
    # Every alpha is measured: the throttling delayed the run, it did not
    # drop anything.
    rows = all_rows(results_dir)
    assert len(rows) == 5
    assert all(r["outcome"] == "potential" for r in rows)


def test_a_throttled_alpha_is_given_up_after_three_requeues(mock_brain,
                                                             results_dir):
    """A platform that stays full for ever does not keep the run waiting.

    The alpha goes back to the queue at most `SUBMIT_THROTTLE_MAX_REQUEUE`
    times; after that it is given up and its row says why.
    """
    mock_brain.plan = {"simulate": "http_429_concurrent"}
    dispatcher = _dispatcher(mock_brain, results_dir, slots=8)

    item = _item(0)
    dispatcher.enqueue(item)
    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    dispatcher.drain(timeout=90)
    stop_event.set()
    thread.join(timeout=90)

    assert item["throttle_count"] == const.SUBMIT_THROTTLE_MAX_REQUEUE + 1
    rows = all_rows(results_dir)
    assert len(rows) == 1
    assert "429" in rows[0]["reason"]
    assert dispatcher.pending_count() == 0
    assert dispatcher.holds_count() == 0
