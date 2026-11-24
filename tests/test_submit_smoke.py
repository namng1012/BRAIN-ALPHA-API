"""The scenarios of the simulation pipeline, each one an independent run.

Every test asserts the same three things, whatever the scenario:

1. one row per alpha, in the right file;
2. every row has a `simulated_at` and a `reason`;
3. the `outcome` matches the file that holds it.

The project does NOT submit: the alphas the platform judges good are
written down in success_submit.csv and the operator submits them by hand.
"""

import csv
import threading
from datetime import datetime

import requests

from Functions.auth.session_guard import SessionGuard
from Functions.submit.simulation_registry import SimulationRegistry
from Functions.submit.dispatcher import SubmitDispatcher
from Functions import constants as const

from conftest import (
    FakeLogin,
    all_rows,
    read_rows,
    run_dispatcher,
)

CSVS = {
    "passed_check": "success_submit.csv",
    "measurement_error": "submitable.csv",
    "check_error": "submitable.csv",
    "check_failed": "potential_submit.csv",
    "sharpe_below_threshold": "failed_submit.csv",
    "sharpe_negative": "failed_submit.csv",
    "simulation_error": "failed_submit.csv",
    "simulation_cancelled": "failed_submit.csv",
}


def assert_invariants(results_dir, mock, expected_outcomes):
    """The three assertions that every scenario has to satisfy."""
    rows = all_rows(results_dir)
    assert len(rows) == sum(expected_outcomes.values())

    for row in rows:
        assert row["simulated_at"], "every row has to carry the simulate time"
        assert row["reason"], "every row has to say what happened to it"
        assert row["outcome"] in CSVS
        # The file that holds the row is the one the outcome maps to.
        expected_file = CSVS[row["outcome"]]
        assert row in read_rows(results_dir / expected_file), (
            f"outcome {row['outcome']} is not in {expected_file}"
        )

    for outcome, count in expected_outcomes.items():
        matching = [r for r in rows if r["outcome"] == outcome]
        assert len(matching) == count, f"{outcome}: expected {count}, got {len(matching)}"


def test_the_alpha_passes_every_check(mock_brain, dispatcher, results_dir):
    """The plain path: simulation, check passes, the alpha is written down."""
    mock_brain.plan = {"simulate": "ok", "check": "pass", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    assert_invariants(results_dir, mock_brain, {"passed_check": 1})
    row = read_rows(results_dir / "success_submit.csv")[0]
    assert row["submittable"] == "True"
    assert row["sharpe"] == "1.8"
    assert row["alpha_id"]
    assert mock_brain.count("PATCH", "/alphas/") == 1
    # The project does not submit: no POST /submit ever went out.
    assert mock_brain.count("POST", "/alphas/") == 0


def test_check_failed(mock_brain, dispatcher, results_dir):
    """A failing check means the alpha itself is wrong."""
    mock_brain.plan = {"simulate": "ok", "check": "fail_correlation", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    assert_invariants(results_dir, mock_brain, {"check_failed": 1})
    row = read_rows(results_dir / "potential_submit.csv")[0]
    assert row["submittable"] == "False"
    assert "SELF_CORRELATION" in row["failed_checks"]
    # The description is attached to the alphas that are KEPT for another
    # try. A check FAIL means the alpha is wrong and has to be rebuilt, so
    # no description is patched onto it.
    assert mock_brain.count("PATCH", "/alphas/") == 0


def test_sharpe_negative(mock_brain, dispatcher, results_dir):
    """A sharpe below -1.25 is the wrong sign: the reverse is queued."""
    mock_brain.plan = {"simulate": "ok", "check": "pass", "sharpe": -2.0}

    reverse = {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "reverse(add(a, b))"}},
        "description": "reverse description",
        "expression": "reverse(add(a, b))",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "reverse",
    }
    run_dispatcher(dispatcher, items=1, reverse=reverse)

    # The original is written down as wrong-signed, and its reverse (the
    # same signal negated, so the sharpe flips sign) comes out with a
    # positive sharpe and passes the checks.
    assert_invariants(results_dir, mock_brain,
                      {"sharpe_negative": 1, "passed_check": 1})
    reverse_row = read_rows(results_dir / "success_submit.csv")[0]
    assert reverse_row["source"] == "reverse"
    assert float(reverse_row["sharpe"]) > 0


def test_sharpe_below_threshold(mock_brain, dispatcher, results_dir):
    """A sharpe inside the band is not eligible."""
    mock_brain.plan = {"simulate": "ok", "check": "pass", "sharpe": 0.5}

    run_dispatcher(dispatcher, items=1)

    assert_invariants(results_dir, mock_brain, {"sharpe_below_threshold": 1})
    row = read_rows(results_dir / "failed_submit.csv")[0]
    # The check endpoint is never asked: the alpha is already out.
    assert mock_brain.count("GET", "/alphas/") == 1


def test_simulation_http_error(mock_brain, dispatcher, results_dir):
    """A failing POST leaves a row without an alpha_id."""
    mock_brain.plan = {"simulate": "http_500", "check": "pass", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    assert_invariants(results_dir, mock_brain, {"simulation_error": 1})
    row = read_rows(results_dir / "failed_submit.csv")[0]
    assert row["alpha_id"] == ""
    assert row["sharpe"] == ""
    assert "500" in row["reason"]


def test_session_401_triggers_single_relogin(mock_brain, results_dir):
    """One 401 costs exactly one re-login, and the alpha is still measured."""
    mock_brain.plan = {"simulate": "session_401_once", "check": "pass", "sharpe": 1.8}
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1)

    run_dispatcher(dispatcher, items=1)

    assert_invariants(results_dir, mock_brain, {"passed_check": 1})
    assert login.get_session_calls == 1
    assert guard.refresh_count == 1
    assert not dispatcher.session_dead


def test_second_401_stops_run(mock_brain, results_dir):
    """A permanent 401 stops the run instead of spamming the login."""
    mock_brain.plan = {"simulate": "session_401_always", "check": "pass", "sharpe": 1.8}
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1)

    run_dispatcher(dispatcher, items=1)

    assert dispatcher.session_dead
    assert login.get_session_calls == 1
    assert guard.dead
    # Nothing was measured, and no alpha was invented.
    assert all_rows(results_dir) == []


def test_persona_timeout_stops_run(mock_brain, results_dir):
    """A persona that cannot be verified stops the run at once."""
    mock_brain.plan = {"simulate": "session_401_always", "check": "pass", "sharpe": 1.8}
    login = FakeLogin(mock_brain.base_url, session_available=False)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1)

    run_dispatcher(dispatcher, items=1)

    assert dispatcher.session_dead
    assert guard.dead
    assert guard.relogin_used
    assert login.get_session_calls == 1
    assert all_rows(results_dir) == []


def test_variable_response_times(mock_brain, dispatcher, results_dir):
    """10 alpha, response times khác nhau, 3 slot chạy song song.

    The mock holds every simulation back for a different time (0.1 s .. 2.0 s),
    so the three slots come back at different moments and the ordering of the
    results is not the ordering of the queue. That is what the assertions
    below are about: nothing is lost, nothing is written twice.
    """
    delays = [0.1, 0.5, 1.0, 1.5, 2.0] * 2
    mock_brain.plan = {
        "simulate": "ok", "check": "pass", "sharpe": 1.8,
        # The key is the index of the simulation, in the order it was posted.
        "response_delay": {str(i): d for i, d in enumerate(delays)},
    }

    # Each payload is distinguishable, so a row can be traced back to the
    # alpha that produced it.
    items = []
    for i in range(10):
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
    assert dispatcher.drain(timeout=60), "the dispatcher did not finish in 60 s"
    stop_event.set()
    thread.join(timeout=60)

    # -- 1. Every alpha is accounted for, exactly once.
    rows = all_rows(results_dir)
    assert len(rows) == 10, f"expected 10 rows, got {len(rows)}"
    expressions = [r["expression"] for r in rows]
    assert len(set(expressions)) == 10, "an alpha was written twice"
    assert set(expressions) == {f"add(field_{i}, b)" for i in range(10)}

    # -- 2. Every row is complete and consistent.
    for row in rows:
        assert row["simulated_at"], "every row has to carry the simulate time"
        assert row["reason"], "every row has to say what happened to it"
        assert row["alpha_id"], "every row has to carry its alpha id"
        assert row["outcome"] == "passed_check"
        assert row["source"] == "original"
        assert row["sharpe"] == "1.8"
        assert row["submittable"] == "True"

    # -- 3. The CSV is not interleaved: every line of every file is a
    #       complete row with the same number of fields as the header.
    for name in ("success_submit.csv", "submitable.csv",
                 "passcheck_unsubmitable.csv", "potential_submit.csv",
                 "failed_submit.csv"):
        path = results_dir / name
        if not path.exists():
            continue
        with path.open(newline="") as f:
            parsed = list(csv.reader(f))
        n_columns = len(parsed[0])
        assert n_columns == len(const.METRICS_CSV_COLUMNS), f"{name}: the header is torn"
        for row in parsed[1:]:
            assert len(row) == n_columns, (
                f"{name}: a row is interleaved or truncated: {row!r}"
            )
        # The file holds nothing but its header and its data rows: no blank
        # line and no fragment of a row.
        assert len(parsed) == 1 + len([r for r in parsed[1:] if r]), (
            f"{name}: the file holds a fragment"
        )

    # -- 4. The simulation ran once per alpha: no alpha was simulated twice.
    sim_paths = mock_brain.paths("POST")
    assert len([p for p in sim_paths if p == "/simulations"]) == 10


def test_check_endpoint_unreachable_is_a_system_error(mock_brain, dispatcher, results_dir):
    """A check endpoint that cannot be reached is NOT a failed check.

    The alpha is not wrong — nobody could ask the platform about it. The
    row belongs to submitable.csv (a system error), not to
    potential_submit.csv ("the alpha itself is wrong"), or the report would
    tell the reader to fix an expression that is perfectly fine.
    """
    mock_brain.plan = {"simulate": "ok", "check": "http_500", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    assert_invariants(results_dir, mock_brain, {"check_error": 1})
    row = read_rows(results_dir / "submitable.csv")[0]
    assert row["submittable"] == ""      # the check was never reached
    assert mock_brain.count("POST", "/alphas/") == 0


def test_alpha_created_at_is_not_before_simulated_at(mock_brain, dispatcher, results_dir):
    """`alpha_created_at` (platform) must not be earlier than `simulated_at` (client).

    The client writes `simulated_at` when it POSTs /simulations; the platform
    writes `dateCreated` when the alpha really comes into existence. If the
    platform's timestamp were earlier, the alpha would have existed before
    the client asked for it — the two columns would not describe the same
    event.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    row = read_rows(results_dir / "success_submit.csv")[0]
    simulated_at = datetime.fromisoformat(row["simulated_at"])
    created_at = datetime.fromisoformat(row["alpha_created_at"])
    assert created_at >= simulated_at, (
        f"alpha_created_at ({row['alpha_created_at']}) is before "
        f"simulated_at ({row['simulated_at']})"
    )


def test_registry_claim_gives_the_alpha_to_one_slot_only():
    """The registry is a claim: two slots cannot both take the same alpha.

    The recovery sweep and the slot that owns the simulation can see the
    same finished simulation at the same moment. Without the claim, the
    alpha would be measured and checked twice, and the report would hold
    two rows for one alpha.
    """
    registry = SimulationRegistry()
    item = {"progress_url": "http://x/simulations/1"}
    registry.track("http://x/simulations/1", item)

    # The first one to complete owns it.
    assert registry.complete("http://x/simulations/1") is True
    # The second one finds nothing left to take.
    assert registry.complete("http://x/simulations/1") is False
    assert registry.pending_items() == []


def test_refresh_does_not_stop_the_run_when_the_session_was_already_replaced():
    """A 401 that arrives AFTER a refresh must not kill the run.

    The race: slot A refreshes the session, slot B's request — sent with
    the OLD session — comes back 401 afterwards. B must conclude "the
    session was replaced, use the new one", not "the token was revoked,
    stop the run".

    B is the second slot: it finds `relogin_used = True` and waits for the
    refresh that is already done.
    """
    login = FakeLogin("http://example.invalid")
    guard = SessionGuard(login, requests.Session())

    # Another slot refreshed the session in the meantime.
    guard.relogin_used = True
    guard._refresh_done.set()
    with guard._lock:
        guard.session = requests.Session()
        guard.refresh_count = 1

    # B observed the count BEFORE its request: the old session, count 0.
    assert guard.refresh(observed_count=0) is True
    assert not guard.dead


def test_refresh_stops_the_run_when_the_token_was_revoked():
    """The opposite case: no refresh happened, so the 401 is fatal."""
    login = FakeLogin("http://example.invalid")
    guard = SessionGuard(login, requests.Session())

    # The refresh was already used by another slot, and it did not produce
    # a new session.
    guard.relogin_used = True
    guard._refresh_done.set()

    assert guard.refresh(observed_count=0) is False
    assert guard.dead


# ---------------------------------------------------------------------------
# The stress tests: negative scenarios.
#
# The scenarios above test the branches in isolation — one alpha, one
# outcome. The scenarios below test the branches under load: ten alphas at
# once, mixed outcomes, a session that dies in the middle of the run, a
# platform that stops answering. The failure mode they hunt is not a crash
# but a MISCLASSIFICATION: an alpha in the wrong file, a run that stops
# when it should not (or the other way round).
#
# Every one of them leans on the same invariants of `assert_invariants`:
# one row per alpha, the outcome matches the file.
# ---------------------------------------------------------------------------


def _indexed_items(count):
    """`count` items whose expression carries its own index.

    The index is what the mock uses to tell the alphas apart, so a
    scenario can say "alpha 3 is wrong-signed" and mean the same alpha
    whatever the order the three slots happen to take the queue in.
    """
    items = []
    for i in range(count):
        items.append({
            "payload": {"type": "REGULAR", "settings": {},
                        "regular": {"code": f"add(field_{i}, b)"}},
            "description": f"alpha {i}",
            "expression": f"add(field_{i}, b)",
            "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
            "source": "original",
            "reverse": None,
        })
    return items


def _run_items(dispatcher, items, timeout=60):
    """Enqueue the given items, run the dispatcher and wait for the end."""
    for item in items:
        dispatcher.enqueue(item)

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    drained = dispatcher.drain(timeout=timeout)
    stop_event.set()
    thread.join(timeout=timeout)
    return drained


def test_all_check_fail(mock_brain, dispatcher, results_dir):
    """Every alpha fails GET /check: nothing is good, everything is written down.

    When the check endpoint says FAIL for every alpha, the run must produce
    ten rows in potential_submit.csv ("the alpha itself is wrong") — a
    check FAIL must never be read as a system error.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "sharpe": 1.8,
                        "all_check_fail": True}

    _run_items(dispatcher, _indexed_items(10))

    assert_invariants(results_dir, mock_brain, {"check_failed": 10})
    rows = read_rows(results_dir / "potential_submit.csv")
    assert len(rows) == 10
    assert all(r["submittable"] == "False" for r in rows)


def test_mixed_outcomes(mock_brain, results_dir):
    """Ten alphas, three different outcomes at the same time.

    The interesting part is that the classifier tells the branches apart:
    the alphas whose check passes, the alphas whose check fails and the
    alpha that is not good enough are in three different files.
    """
    mock_brain.plan = {
        "simulate": "ok", "check": "pass", "sharpe": 1.8,
        "by_index": {
            3: {"check": "fail_correlation"},
            4: {"check": "fail_correlation"},
            5: {"check": "fail_correlation"},
        },
        # The tenth alpha is not good enough: its sharpe is -1.0, which is
        # ABOVE the reverse threshold of -1.25, so it is not wrong-signed
        # (a reverse would not help) — it is just not eligible. It lands
        # in failed_submit.csv.
        "sharpe_by_index": {9: -1.0},
    }
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1)

    _run_items(dispatcher, _indexed_items(10))

    assert_invariants(results_dir, mock_brain,
                      {"passed_check": 6, "check_failed": 3,
                       "sharpe_below_threshold": 1})
    assert mock_brain.count("POST", "/alphas/") == 0


def test_session_401_then_recover(mock_brain, results_dir):
    """The session dies while polling: one re-login, and the run continues.

    The alpha whose poll got the 401 is NOT simulated again — the
    simulation is still running on the server, so the client polls the
    SAME progress url with the new session and takes the alpha that comes
    out of it. If it posted a second time it would create a second alpha.
    """
    mock_brain.plan = {
        "simulate": "ok", "check": "pass", "sharpe": 1.8,
        "session_401_at_poll": 2,
    }
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1)

    _run_items(dispatcher, _indexed_items(5))

    assert_invariants(results_dir, mock_brain, {"passed_check": 5})
    # Exactly one re-login was spent.
    assert login.get_session_calls == 1
    assert guard.refresh_count == 1
    assert not guard.dead
    assert not dispatcher.session_dead
    # The interrupted simulation was polled again, not posted again.
    assert mock_brain.count("POST", "/simulations") == 5


def test_session_401_then_dead(mock_brain, results_dir):
    """The session dies and the persona cannot be verified: the run stops.

    The platform allows 25 logins a day, so a persona that cannot be
    verified is NOT something to retry. The guard has used its one
    re-login, so the run stops. The alphas that were already measured
    keep their rows; the ones that were still queued are not processed —
    and, crucially, they are not written down as failures either, because
    nothing is known about them.
    """
    mock_brain.plan = {
        "simulate": "ok", "check": "pass", "sharpe": 1.8,
        "session_401_at_poll": 2,
        "persona_fail": True,
    }
    login = FakeLogin(mock_brain.base_url, session_available=False)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1)

    items = _indexed_items(5)
    for item in items:
        dispatcher.enqueue(item)

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    # The dispatcher stops on its own: the drain does not wait for a
    # timeout it can never satisfy.
    assert dispatcher.drain(timeout=30)
    stop_event.set()
    thread.join(timeout=30)

    assert dispatcher.session_dead
    assert guard.dead
    assert guard.persona_failed
    # One re-login was spent and it failed.
    assert login.get_session_calls == 1
    # The two alphas before the dead one were measured.
    assert_invariants(results_dir, mock_brain, {"passed_check": 2})
    # The three after it were never processed — no row.
    assert mock_brain.count("POST", "/alphas/") == 0
    # The log says WHY the run stopped: the persona is a human problem.
    log_text = (results_dir / "measured_alphas.jsonl").read_text()
    assert "Persona verification failed" in log_text


def test_all_reverse_sharpe(mock_brain, dispatcher, results_dir):
    """Every alpha is wrong-signed: the reverse queue fills up and is drained.

    A sharpe below -1.25 is the wrong sign, so the reverse of the signal
    is queued at the FRONT. With five wrong-signed alphas there are five
    reverses, and the reverse of a reverse is wrong-signed again — the
    queue must not grow without bound. The mock negates the sharpe of a
    reverse payload, so the reverse of a negative sharpe comes out
    positive and passes the checks.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "sharpe": -2.0}

    items = _indexed_items(5)
    for item in items:
        item["reverse"] = {
            "payload": {"type": "REGULAR", "settings": {},
                        "regular": {"code": f"reverse({item['expression']})"}},
            "description": f"reverse of {item['expression']}",
            "expression": f"reverse({item['expression']})",
            "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
            "source": "reverse",
        }

    _run_items(dispatcher, items)

    # Five originals (wrong-signed) + five reverses (positive, good).
    assert_invariants(results_dir, mock_brain,
                      {"sharpe_negative": 5, "passed_check": 5})
    failed = read_rows(results_dir / "failed_submit.csv")
    assert len(failed) == 5
    assert all(r["outcome"] == "sharpe_negative" for r in failed)
    assert all(r["source"] == "original" for r in failed)
    passed = read_rows(results_dir / "success_submit.csv")
    assert len(passed) == 5
    assert all(r["source"] == "reverse" for r in passed)
    # The reverse of a negative sharpe is positive: the sign really flips.
    assert all(float(r["sharpe"]) > 0 for r in passed)
    # Ten alphas in all: five originals and five reverses.
    assert mock_brain.count("POST", "/simulations") == 10


def test_reverse_alpha_priority_queue(mock_brain, results_dir):
    """The reverse of a wrong-signed alpha is dequeued BEFORE a normal alpha.

    The rule of the dispatcher is a priority rule: `queue_reverse` is served
    first, because the reverse of an alpha that came out with the wrong
    sign (sharpe < -1.25) is known to be worth something, while a fresh
    original alpha is a shot in the dark. The rule only matters when BOTH
    queues hold something at the same time, so the scenario has to put an
    item in each queue before anything is dequeued.

    The order of the scenario:
    1. alpha 1 comes out with sharpe -2.0 → wrong sign → its reverse is
       pushed onto queue_reverse (source="reverse");
    2. alpha 2 (a normal one) goes onto queue_normal;
    3. the dequeue must hand out the reverse first, then alpha 2.

    The two alphas are put back on their queues afterwards, so the run
    finishes the whole pipeline: the outcomes and the order of the
    simulations are checked on the real rows.
    """
    mock_brain.plan = {
        "simulate": "ok", "check": "pass",
        "sharpe": 1.8,
        # Alpha 1 (the number inside its expression) is the wrong-signed one.
        "sharpe_by_index": {1: -2.0},
    }
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    # One slot: the order of the queue has to be the order of the verdicts,
    # so nothing can interleave and blur what is being measured.
    dispatcher = SubmitDispatcher(guard, slots=1)

    scope = {"region": "GLB", "delay": 1, "universe": "MINVOL1M"}
    wrong_signed = {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "add(field_1, b)"}},
        "description": "alpha 1",
        "expression": "add(field_1, b)",
        "scope": scope,
        "source": "original",
        "reverse": {
            "payload": {"type": "REGULAR", "settings": {},
                        "regular": {"code": "reverse(add(field_1, b))"}},
            "description": "reverse of alpha 1",
            "expression": "reverse(add(field_1, b))",
            "scope": scope,
            "source": "reverse",
        },
    }
    normal = {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "add(field_2, b)"}},
        "description": "alpha 2",
        "expression": "add(field_2, b)",
        "scope": scope,
        "source": "original",
        "reverse": None,
    }

    # -- 1. The wrong-signed alpha: its reverse lands on the priority queue.
    dispatcher.enqueue(wrong_signed)
    kind, taken = dispatcher._take()
    assert kind == "payload" and taken is wrong_signed
    dispatcher._run_slot(taken)
    with dispatcher._lock:
        dispatcher._active -= 1

    assert len(dispatcher.queue_reverse) == 1, "the reverse was not queued"
    assert len(dispatcher.queue_normal) == 0
    reverse_item = dispatcher.queue_reverse[0]
    assert reverse_item["source"] == "reverse"
    assert reverse_item["expression"] == "reverse(add(field_1, b))"

    # -- 2. A normal alpha joins the normal queue while the reverse waits.
    dispatcher.enqueue(normal)
    assert len(dispatcher.queue_normal) == 1
    assert len(dispatcher.queue_reverse) == 1

    # -- 3. The dequeue serves the reverse FIRST, even though the normal
    #       alpha was queued before the reverse existed.
    kind, first = dispatcher._take()
    assert kind == "payload"
    assert first["source"] == "reverse", (
        f"the dequeue served {first['source']} first — the priority is broken"
    )
    with dispatcher._lock:
        dispatcher._active -= 1

    kind, second = dispatcher._take()
    assert kind == "payload"
    assert second["source"] == "original"
    assert second["expression"] == "add(field_2, b)"
    with dispatcher._lock:
        dispatcher._active -= 1

    # Put both back so the run finishes the pipeline on the very same
    # alphas that the priority check was made on.
    dispatcher.enqueue(first, reverse=True)
    dispatcher.enqueue(second)

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    assert dispatcher.drain(timeout=60), "the dispatcher did not finish in 60 s"
    stop_event.set()
    thread.join(timeout=60)

    # -- 4. The outcome of every alpha.
    assert_invariants(results_dir, mock_brain, {"sharpe_negative": 1, "passed_check": 2})
    failed = read_rows(results_dir / "failed_submit.csv")
    assert len(failed) == 1
    assert failed[0]["outcome"] == "sharpe_negative"
    assert failed[0]["source"] == "original"
    assert float(failed[0]["sharpe"]) < const.REVERSE_SHARPE_THRESHOLD

    # -- 5. The simulation order: the reverse was simulated BEFORE alpha 2.
    passed = read_rows(results_dir / "success_submit.csv")
    assert [r["source"] for r in passed] == ["reverse", "original"]
    assert [r["expression"] for r in passed] == [
        "reverse(add(field_1, b))", "add(field_2, b)",
    ]
    assert float(passed[0]["sharpe"]) > 0, "the sign of the reverse did not flip"

    # The same order, seen from the platform side: the simulations were
    # posted in the order the queue was served.
    sim_codes = [
        r["body"]["regular"]["code"]
        for r in mock_brain.requests
        if r["method"] == "POST" and r["path"] == "/simulations"
    ]
    assert sim_codes == [
        "add(field_1, b)",
        "reverse(add(field_1, b))",
        "add(field_2, b)",
    ], f"the reverse did not jump ahead of the normal alpha: {sim_codes}"


def test_poll_timeout(mock_brain, dispatcher, results_dir):
    """The platform stops answering the poll: the slot must not hang.

    Two alphas are simulated but the platform never answers their poll —
    the server gives up on the request and answers 503 without a
    Retry-After. A client that retries such a poll forever never finishes
    the run. The timeout has to break the loop, and the alpha must land
    in submitable.csv (a system error — the simulation is still running
    on the platform, the alpha may still be born), not in
    failed_submit.csv (a verdict on the alpha).
    """
    mock_brain.plan = {
        "simulate": "ok", "check": "pass", "sharpe": 1.8,
        # Alpha 2 and 3 take longer to simulate than the poll timeout.
        "alpha_delay": {2: 10.0, 3: 10.0},
        "poll_timeout": {2: 0.5, 3: 0.5},
    }
    # The poll gives up after half a second instead of two minutes.
    monkey_timeout = 0.5
    original = const.SUBMIT_POLL_TIMEOUT_SECONDS
    const.SUBMIT_POLL_TIMEOUT_SECONDS = monkey_timeout
    try:
        _run_items(dispatcher, _indexed_items(5), timeout=30)
    finally:
        const.SUBMIT_POLL_TIMEOUT_SECONDS = original

    assert_invariants(results_dir, mock_brain,
                      {"passed_check": 3, "measurement_error": 2})
    errors = read_rows(results_dir / "submitable.csv")
    assert len(errors) == 2
    assert all("timeout" in r["reason"].lower() for r in errors)
    # The platform logged the timeout.
    assert len(mock_brain.events_of("Timeout")) == 2


def test_platform_metrics_error(mock_brain, dispatcher, results_dir):
    """Broken metrics: a NaN sharpe and a null turnover.

    A NaN sharpe compares False with every threshold, so a client that
    only compares would let it through as if it were a good alpha. A
    missing turnover means the measurement is incomplete. Neither is a
    verdict on the alpha, so neither alpha may be filed as good — and
    both must be reported as a SYSTEM error (submitable.csv), not as a
    broken alpha.
    """
    mock_brain.plan = {
        "simulate": "ok", "check": "pass", "sharpe": 1.8,
        "metrics_error": {0: "NaN", 1: "null"},
    }

    _run_items(dispatcher, _indexed_items(5))

    # The two broken alphas are system errors, the three healthy ones are
    # good.
    assert_invariants(results_dir, mock_brain,
                      {"check_error": 2, "passed_check": 3})
    errors = read_rows(results_dir / "submitable.csv")
    assert len(errors) == 2
    # Neither broken alpha was filed as good.
    passed_ids = {r["alpha_id"] for r in read_rows(results_dir / "success_submit.csv")}
    for row in errors:
        assert row["alpha_id"] not in passed_ids
        assert row["outcome"] == "check_error"
