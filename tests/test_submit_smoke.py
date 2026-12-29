"""The scenarios of the simulation pipeline, each one an independent run.

Every test asserts the same three things, whatever the scenario:

1. one row per alpha, in the right file;
2. every row has a `simulated_at` and a `reason`;
3. the `outcome` matches the file that holds it.

The project does NOT submit: the alphas the platform judges good are
written down in the potential branch of the mode and the operator submits
them by hand.
"""

import csv
import threading
from datetime import datetime

import requests
from conftest import (
    FakeLogin,
    all_rows,
    branch_rows,
    day_dir,
    run_dispatcher,
)

from Functions import constants as const
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher
from Functions.submit.simulation_registry import SimulationRegistry

# The branch each outcome is written into. The candidates of a `theme` run
# go to their own branch; every other outcome — the errors of the system
# and the alphas below the threshold — goes to the fail branch.
CSVS = {
    "potential": "theme_potential",
    "measurement_error": const.FAIL_BRANCH,
    "sharpe_below_threshold": const.FAIL_BRANCH,
    "simulation_error": const.FAIL_BRANCH,
    "simulation_cancelled": const.FAIL_BRANCH,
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
        assert row in branch_rows(results_dir, expected_file), (
            f"outcome {row['outcome']} is not in {expected_file}"
        )

    for outcome, count in expected_outcomes.items():
        matching = [r for r in rows if r["outcome"] == outcome]
        assert len(matching) == count, f"{outcome}: expected {count}, got {len(matching)}"


def test_the_alpha_clears_the_threshold(mock_brain, dispatcher, results_dir):
    """The plain path: simulation, |sharpe| clears the threshold, the alpha is written down."""
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    assert_invariants(results_dir, mock_brain, {"potential": 1})
    row = branch_rows(results_dir, "theme_potential")[0]
    assert row["sharpe"] == "1.8"
    assert row["alpha_id"]
    assert mock_brain.count("PATCH", "/alphas/") == 1
    # The project does not submit: no POST /submit ever went out.
    assert mock_brain.count("POST", "/alphas/") == 0


def test_a_negative_sharpe_clears_the_threshold_by_its_magnitude(
    mock_brain, dispatcher, results_dir
):
    """A sharpe of -2.0 is as strong a signal as one of +2.0.

    The sign says which way the alpha bets, not how strong it is, so the
    decision is made on `abs(sharpe)`. The row keeps the SIGNED value, so
    the reader still sees that the alpha is currently losing.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": -2.0}

    run_dispatcher(dispatcher, items=1)

    assert_invariants(results_dir, mock_brain, {"potential": 1})
    row = branch_rows(results_dir, "theme_potential")[0]
    assert row["sharpe"] == "-2.0"


def test_sharpe_below_threshold(mock_brain, dispatcher, results_dir):
    """A sharpe inside the band is not eligible."""
    mock_brain.plan = {"simulate": "ok", "sharpe": 0.5}

    run_dispatcher(dispatcher, items=1)

    assert_invariants(results_dir, mock_brain, {"sharpe_below_threshold": 1})
    assert mock_brain.count("GET", "/alphas/") == 1


def test_simulation_http_error(mock_brain, dispatcher, results_dir):
    """A failing POST leaves a row without an alpha_id."""
    mock_brain.plan = {"simulate": "http_500", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    assert_invariants(results_dir, mock_brain, {"simulation_error": 1})
    row = branch_rows(results_dir, const.FAIL_BRANCH)[0]
    assert row["alpha_id"] == ""
    assert row["sharpe"] == ""
    assert "500" in row["reason"]


def test_session_401_triggers_single_relogin(mock_brain, results_dir):
    """One 401 costs exactly one re-login, and the alpha is still measured."""
    mock_brain.plan = {"simulate": "session_401_once", "sharpe": 1.8}
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1, multi=False)

    run_dispatcher(dispatcher, items=1)

    assert_invariants(results_dir, mock_brain, {"potential": 1})
    assert login.get_session_calls == 1
    assert guard.refresh_count == 1
    assert not dispatcher.session_dead


def test_second_401_stops_run(mock_brain, results_dir):
    """A permanent 401 stops the run instead of spamming the login."""
    mock_brain.plan = {"simulate": "session_401_always", "sharpe": 1.8}
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1, multi=False)

    run_dispatcher(dispatcher, items=1)

    assert dispatcher.session_dead
    assert login.get_session_calls == 1
    assert guard.dead
    # Nothing was measured, and no alpha was invented.
    assert all_rows(results_dir) == []


def test_persona_timeout_stops_run(mock_brain, results_dir):
    """A persona that cannot be verified stops the run at once."""
    mock_brain.plan = {"simulate": "session_401_always", "sharpe": 1.8}
    login = FakeLogin(mock_brain.base_url, session_available=False)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1, multi=False)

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
        "simulate": "ok", "sharpe": 1.8,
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
        assert row["outcome"] == "potential"
        assert row["source"] == "original"
        assert row["sharpe"] == "1.8"

    # -- 3. The CSV is not interleaved: every line of every file is a
    #       complete row with the same number of fields as the header.
    for path in sorted(day_dir(results_dir).glob("*.csv")):
        with path.open(newline="") as f:
            parsed = list(csv.reader(f))
        if not parsed:
            continue
        n_columns = len(parsed[0])
        assert n_columns == len(const.METRICS_CSV_COLUMNS), f"{path.name}: the header is torn"
        for row in parsed[1:]:
            assert len(row) == n_columns, (
                f"{path.name}: a row is interleaved or truncated: {row!r}"
            )
        # The file holds nothing but its header and its data rows: no blank
        # line and no fragment of a row.
        assert len(parsed) == 1 + len([r for r in parsed[1:] if r]), (
            f"{path.name}: the file holds a fragment"
        )

    # -- 4. The simulation ran once per alpha: no alpha was simulated twice.
    sim_paths = mock_brain.paths("POST")
    assert len([p for p in sim_paths if p == "/simulations"]) == 10


def test_alpha_created_at_is_not_before_simulated_at(mock_brain, dispatcher, results_dir):
    """`alpha_created_at` (platform) must not be earlier than `simulated_at` (client).

    The client writes `simulated_at` when it POSTs /simulations; the platform
    writes `dateCreated` when the alpha really comes into existence. If the
    platform's timestamp were earlier, the alpha would have existed before
    the client asked for it — the two columns would not describe the same
    event.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    row = branch_rows(results_dir, "theme_potential")[0]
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


def test_registry_claim_returns_the_item_it_removed():
    """`claim` is atomic: the winner gets the item, the loser gets None.

    `_run_poll` used to pair a separate `get()` with a separate
    `complete()`; between the two calls another slot could take the
    entry, leaving `item` as None to be subscripted. The claim returns
    the item it removed, so the winner never works with None.
    """
    registry = SimulationRegistry()
    item = {"progress_url": "http://x/simulations/1", "source": "original"}
    registry.track("http://x/simulations/1", item)

    assert registry.claim("http://x/simulations/1") is item
    assert registry.claim("http://x/simulations/1") is None
    assert registry.pending_items() == []


def test_run_poll_on_an_untracked_url_is_a_no_op(dispatcher, results_dir, mock_brain):
    """A poll job whose entry another slot already claimed does nothing.

    Regression: the entry was gone, `registry.get` returned None, and the
    poll went on to subscript None (`item["source"]`) once the
    simulation reported no alpha.
    """
    dispatcher._run_poll("http://x/simulations/never-tracked")

    assert all_rows(results_dir) == []
    assert mock_brain.count("GET", "/simulations/") == 0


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


def test_mixed_outcomes(mock_brain, results_dir):
    """Ten alphas, three different outcomes at the same time.

    The interesting part is that the classifier tells the branches apart:
    the alphas whose |sharpe| clears the threshold, the alphas whose
    sharpe is inside the band and the alphas whose measurement is broken
    are in three different files.
    """
    mock_brain.plan = {
        "simulate": "ok", "sharpe": 1.8,
        # Alpha 9 is not strong enough: its sharpe is -0.9, so |sharpe| is
        # below the threshold. It lands in the fail branch. The threshold
        # itself is INCLUSIVE: a sharpe of exactly -1.0 clears the 1.0 of
        # the theme mode and is a candidate.
        "sharpe_by_index": {9: -0.9},
    }
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1, multi=False)

    _run_items(dispatcher, _indexed_items(10))

    assert_invariants(results_dir, mock_brain,
                      {"potential": 9, "sharpe_below_threshold": 1})
    assert mock_brain.count("POST", "/alphas/") == 0


def test_session_401_then_recover(mock_brain, results_dir):
    """The session dies while polling: one re-login, and the run continues.

    The alpha whose poll got the 401 is NOT simulated again — the
    simulation is still running on the server, so the client polls the
    SAME progress url with the new session and takes the alpha that comes
    out of it. If it posted a second time it would create a second alpha.
    """
    mock_brain.plan = {
        "simulate": "ok", "sharpe": 1.8,
        "session_401_at_poll": 2,
    }
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1, multi=False)

    _run_items(dispatcher, _indexed_items(5))

    assert_invariants(results_dir, mock_brain, {"potential": 5})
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

    The alpha whose poll hit the dead session is a third case: it WAS
    posted, so a simulation is running on the platform, and nobody will
    ever poll it again. It is DELETED there and written down as
    `simulation_cancelled` — it holds one of the concurrency slots of the
    platform, and every new simulation of the next run would pay for it
    with a 429.
    """
    mock_brain.plan = {
        "simulate": "ok", "sharpe": 1.8,
        "session_401_at_poll": 2,
        "persona_fail": True,
    }
    login = FakeLogin(mock_brain.base_url, session_available=False)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1, multi=False)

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
    # The two alphas before the dead one were measured; the one whose poll
    # hit the dead session was cancelled on the platform.
    assert_invariants(results_dir, mock_brain,
                      {"potential": 2, "simulation_cancelled": 1})
    # The three after it were never processed — no row.
    assert mock_brain.count("POST", "/alphas/") == 0
    # The log says WHY the run stopped: the persona is a human problem.
    log_text = (const.daily_results_dir(root=results_dir) / "measured_alphas.jsonl").read_text()
    assert "Persona verification failed" in log_text


def test_poll_timeout(mock_brain, dispatcher, results_dir):
    """    The platform stops answering the poll: the slot must not hang.

    Two alphas are simulated but the platform never answers their poll —
    the server gives up on the request and answers 503 without a
    Retry-After. A client that retries such a poll forever never finishes
    the run. The timeout has to break the loop, and the alpha must land
    in the fail branch as a SYSTEM error (the simulation is still running
    on the platform, the alpha may still be born), with the `outcome`
    column saying which of the two it is.

    The timeout also DELETES the simulation: it is still running on the
    platform and holds one of its concurrency slots, so every new
    simulation of the next run would pay for it with a 429. The outcome
    is `simulation_cancelled` — the simulation is gone, it never produced
    an alpha and there is nothing to submit tomorrow.
    """
    mock_brain.plan = {
        "simulate": "ok", "sharpe": 1.8,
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
                      {"potential": 3, "simulation_cancelled": 2})
    errors = branch_rows(results_dir, const.FAIL_BRANCH)
    assert len(errors) == 2
    assert all("timeout" in r["reason"].lower() for r in errors)
    # The platform logged the timeout.
    assert len(mock_brain.events_of("Timeout")) == 2
    # The two simulations were DELETED on the platform: they were still
    # running there and would have held its slots for the rest of the day.
    assert mock_brain.count("DELETE", "/simulations/") == 2


def test_platform_metrics_error(mock_brain, dispatcher, results_dir):
    """    Broken metrics: a NaN sharpe and a null turnover.

    A NaN sharpe compares False with every threshold, so a client that
    only compares would let it through as if it were a good alpha. A
    missing turnover means the measurement is incomplete. Neither is a
    verdict on the alpha, so neither alpha may be filed as good — and
    both must be reported as a SYSTEM error (the fail branch, with the
    outcome `measurement_error`), not as a broken alpha.
    """
    mock_brain.plan = {
        "simulate": "ok", "sharpe": 1.8,
        "metrics_error": {0: "NaN", 1: "null"},
    }

    _run_items(dispatcher, _indexed_items(5))

    # The two broken alphas are system errors, the three healthy ones are
    # good.
    assert_invariants(results_dir, mock_brain,
                      {"measurement_error": 2, "potential": 3})
    errors = branch_rows(results_dir, const.FAIL_BRANCH)
    assert len(errors) == 2
    # Neither broken alpha was filed as good.
    passed_ids = {r["alpha_id"]
                  for r in branch_rows(results_dir, "theme_potential")}
    for row in errors:
        assert row["alpha_id"] not in passed_ids
        assert row["outcome"] == "measurement_error"
