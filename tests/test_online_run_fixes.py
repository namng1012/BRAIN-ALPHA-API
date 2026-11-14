"""The failure modes the online run of 2026-11-09 exposed.

Every test here reproduces one thing the real platform did and the mock
now reproduces too. They are the tests that were missing: the whole suite
passed while an alpha with a sharpe of +1.70 was written down with empty
numbers, because nothing ever asked the check endpoint for a body that was
not there yet.

    30|
The four fixes under test:
1. `GET /alphas/{id}/check` answers with an EMPTY body and a Retry-After
   while the checks are still computed. The client has to wait and ask
   again (the reference does the same, ace_lib.get_check_submission).
2. A check body with NO checks in it means "the platform did not judge
   this alpha", not "the alpha passed".
3. A failure AFTER the measurement keeps the measurement: the row carries
   the sharpe that was really measured.
4. A 403 on a check that was PENDING when we asked is the ALPHA's fault,
   not a policy drift.
"""

import csv

import pytest

from conftest import all_rows, read_rows, run_dispatcher
from Functions import constants as const
from Functions.submit.brain_api import simulation_id
from Functions.submit.result_store import ResultStore


# -- 1. The check endpoint answers with an empty body ------------------------


def test_empty_check_body_is_asked_again(mock_brain, dispatcher, results_dir):
    """An empty check body is waited out, not treated as a failure.

    Measured on the real platform: right after the alpha is created,
    GET /alphas/{id}/check answers HTTP 200 with an EMPTY body and
    "Retry-After: 1". The real body comes a few seconds later. A client
    that reads the body right away gets nothing and cannot judge the
    alpha.
    """
    mock_brain.plan = {"simulate": "ok", "check": "empty_body", "submit": "ok",
                        "sharpe": 1.8, "empty_check_calls": 2}

    run_dispatcher(dispatcher, items=1)

    # The alpha was judged and submitted: the empty body did not stop it.
    rows = read_rows(results_dir / "success_submit.csv")
    assert len(rows) == 1
    assert rows[0]["outcome"] == "submitted"
    assert rows[0]["sharpe"] == "1.8"
    # The endpoint was asked more than once: the client waited it out.
    assert mock_brain.count("GET", "/alphas/") >= 2
    assert len(mock_brain.events_of("EmptyCheckBody")) == 2


def test_check_body_that_never_arrives_is_a_system_error(mock_brain, dispatcher,
                                                          results_dir):
    """A body that never comes is a system error, not a failed check.

    The alpha was NOT judged: nobody knows whether it is good. Putting it
    in potential_submit.csv ("the alpha itself is wrong") would send the
    reader after an expression that is perfectly fine.
    """
    mock_brain.plan = {"simulate": "ok", "check": "empty_body", "submit": "ok",
                        "sharpe": 1.8, "empty_check_calls": 999}

    run_dispatcher(dispatcher, items=1)

    rows = read_rows(results_dir / "submitable.csv")
    assert len(rows) == 1
    assert rows[0]["outcome"] == "submit_error"
    # The check was never reached, so the platform was never asked to submit.
    assert mock_brain.count("POST", "/alphas/") == 0


# -- 2. A body without checks is not a pass ---------------------------------


def test_check_body_without_checks_is_not_a_pass(mock_brain, dispatcher, results_dir):
    """A body with no checks in it means "not judged", not "passed".

    Reading "no check failed" out of an empty check list would submit an
    alpha nobody ever looked at.
    """
    mock_brain.plan = {"simulate": "ok", "check": "no_checks", "submit": "ok",
                        "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    rows = read_rows(results_dir / "submitable.csv")
    assert len(rows) == 1
    assert rows[0]["outcome"] == "submit_error"
    assert mock_brain.count("POST", "/alphas/") == 0


# -- 3. The measurement survives a later failure ----------------------------


def test_the_measurement_survives_a_failure_after_it(mock_brain, dispatcher,
                                                      results_dir, monkeypatch):
    """An alpha that was measured and then failed keeps its numbers.

    The online run of 2026-11-09 measured an alpha with a sharpe of +1.70
    and then lost it: the check endpoint raised, and the row was written
    with EMPTY numbers. The report then said the alpha had no sharpe at
    all, when in fact it was the best alpha of the whole run.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8}

    def explode(*args, **kwargs):
        raise RuntimeError("the check endpoint exploded")

    monkeypatch.setattr(dispatcher.api, "check_submission", explode)

    run_dispatcher(dispatcher, items=1)

    rows = all_rows(results_dir)
    assert len(rows) == 1
    row = rows[0]
    # The alpha was measured before the failure, so the row carries the
    # measurement: an empty sharpe would read as "the platform never
    # measured this alpha", which is a different thing.
    assert row["outcome"] == "submit_error"
    assert row["sharpe"] == "1.8"
    assert row["turnover"] == "0.21"
    assert row["alpha_id"]
    # And it is a SYSTEM error, not a verdict on the alpha.
    assert mock_brain.count("POST", "/alphas/") == 0


def test_a_failure_before_the_measurement_leaves_the_numbers_empty(mock_brain,
                                                                   dispatcher,
                                                                   results_dir,
                                                                   monkeypatch):
    """An alpha that was never measured has no numbers, and says so."""
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8}

    def explode(*args, **kwargs):
        raise RuntimeError("the alpha endpoint exploded")

    monkeypatch.setattr(dispatcher.api, "fetch_alpha", explode)

    run_dispatcher(dispatcher, items=1)

    rows = all_rows(results_dir)
    assert len(rows) == 1
    assert rows[0]["sharpe"] == ""
    assert rows[0]["turnover"] == ""


# -- 4. A PENDING check that turns into a FAIL ------------------------------


def test_a_pending_check_that_turns_into_a_fail_is_the_alphas_fault(mock_brain,
                                                                   dispatcher,
                                                                   results_dir):
    """A 403 on a check that was PENDING is not a policy drift.

    The platform computes some checks asynchronously. While they are
    PENDING the alpha is not ready; by the time of the submit they have
    come out as FAIL. Calling that a policy drift would hide a bad alpha
    in the one pile nobody has to look at.
    """
    mock_brain.plan = {
        "simulate": "ok", "check": "pass", "submit": "policy_403",
        "sharpe": 1.8,
        # The check endpoint says PROD_CORRELATION is still running.
        "check_pending": ["PROD_CORRELATION"],
        # And by the time of the submit it has come out as FAIL.
        "policy_checks": ["PROD_CORRELATION"],
    }

    run_dispatcher(dispatcher, items=1)

    rows = read_rows(results_dir / "potential_submit.csv")
    assert len(rows) == 1
    assert rows[0]["outcome"] == "check_failed"
    assert "PROD_CORRELATION" in rows[0]["failed_checks"]
    # It is NOT in the policy-drift file.
    assert read_rows(results_dir / "passcheck_unsubmitable.csv") == []


def test_a_policy_drift_is_still_a_policy_drift(mock_brain, dispatcher, results_dir):
    """A check that was PASS and turned into a FAIL is still a policy drift.

    The opposite case: nothing was PENDING, so the platform really did
    change its mind between the check and the submit.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "policy_403",
                        "sharpe": 1.8}

    run_dispatcher(dispatcher, items=1)

    rows = read_rows(results_dir / "passcheck_unsubmitable.csv")
    assert len(rows) == 1
    assert rows[0]["outcome"] == "policy_drift"


# -- 5. The trace can be read -----------------------------------------------


def test_the_trace_names_the_simulation_of_every_line(results_dir, dispatcher,
                                                       mock_brain):
    """Every POST and every POLL carries the id of its simulation.

    Three slots write to the trace at the same time and the platform
    answers them in whatever order it finishes them, so without the id the
    POST of one alpha and the POLL of another cannot be told apart.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8}

    run_dispatcher(dispatcher, items=3)

    lines = (results_dir / "submit_trace.log").read_text().splitlines()
    posts = [line for line in lines if "[POST]" in line]
    polls = [line for line in lines if "[POLL] done" in line]
    assert len(posts) == 3
    assert len(polls) == 3
    for line in posts + polls:
        assert "sim=" in line
    # The id of a POST and the id of its POLL are the same one: the trace
    # can be followed from one to the other.
    post_ids = {line.split("sim=")[1] for line in posts}
    poll_ids = {line.split("sim=")[1] for line in polls}
    assert post_ids == poll_ids
    assert len(post_ids) == 3


def test_every_trace_line_carries_a_timestamp(results_dir, dispatcher, mock_brain):
    """Every line of the trace says when it was written.

    The order of the lines is the order the platform answered, not the
    order of the alphas. The timestamp is what makes the trace readable.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8}

    run_dispatcher(dispatcher, items=2)

    lines = (results_dir / "submit_trace.log").read_text().splitlines()
    assert lines
    for line in lines:
        stamp = line.split(" ")[0]
        # An ISO timestamp in UTC+7, second precision.
        assert "T" in stamp, line
        assert stamp.endswith("+07:00"), line


# -- 6. The measurement of an alpha can be refused ---------------------------


def test_a_throttled_measurement_is_waited_out(mock_brain, dispatcher, results_dir):
    """A 429 on GET /alphas/{id} is waited out, not read as "no metrics".

    Measured on the real platform (2026-11-12): the GET of the alpha was
    answered with HTTP 429 and an empty body, and the client turned that
    into "Expecting value: line 1 column 1 (char 0)" — an alpha that was
    born and measured fine was written down as unmeasured.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8, "fetch": "rate_limited_429"}

    run_dispatcher(dispatcher, items=1)

    # The alpha was read after the wait: the throttle did not lose it.
    rows = read_rows(results_dir / "success_submit.csv")
    assert len(rows) == 1
    assert rows[0]["sharpe"] == "1.8"


def test_an_empty_measurement_body_is_waited_out(mock_brain, dispatcher, results_dir):
    """HTTP 200 with an empty body is waited out, like the check endpoint.

    The platform writes the alpha a moment after the simulation ends, so
    the GET can answer 200 with nothing in it.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8, "fetch": "empty_body"}

    run_dispatcher(dispatcher, items=1)

    rows = read_rows(results_dir / "success_submit.csv")
    assert len(rows) == 1
    assert rows[0]["sharpe"] == "1.8"


def test_an_unreadable_measurement_is_not_a_submit_error(mock_brain, dispatcher,
                                                         results_dir):
    """An alpha that could not be MEASURED is not a submit error.

    The submit error says "the alpha passed the check and the platform
    refused to take it". An alpha whose metrics never came back never
    reached the check at all — it has to be measured and judged again, so
    it needs its own outcome.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8, "fetch": "http_500",
                        "fetch_refusals": "always"}

    run_dispatcher(dispatcher, items=1)

    rows = read_rows(results_dir / "submitable.csv")
    assert len(rows) == 1
    assert rows[0]["outcome"] == "measurement_error"
    # The alpha exists: it has an id, it just has no numbers yet.
    assert rows[0]["alpha_id"]
    assert rows[0]["sharpe"] == ""
    # The check was never reached, so the platform was never asked to submit.
    assert mock_brain.count("POST", "/alphas/") == 0


def test_the_trace_says_which_status_the_measurement_gave(mock_brain, dispatcher,
                                                            results_dir):
    """The status code of a refused measurement is in the trace.

    Without it, the trace says only "Expecting value: line 1 column 1
    (char 0)" and the reader cannot tell a throttle from a broken platform.
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": 1.8, "fetch": "http_500",
                        "fetch_refusals": "always"}

    run_dispatcher(dispatcher, items=1)

    lines = (results_dir / "submit_trace.log").read_text().splitlines()
    fetches = [line for line in lines if "[FETCH]" in line]
    assert fetches
    assert any("HTTP 500" in line for line in fetches)


def test_simulation_id_is_the_last_segment_of_the_progress_url():
    """The simulation id is the last segment of the progress url."""
    assert simulation_id("https://api.worldquantbrain.com/simulations/abc123") == "abc123"
    assert simulation_id("https://api.worldquantbrain.com/simulations/abc123/") == "abc123"
    assert simulation_id("") == "-"
    assert simulation_id(None) == "-"
