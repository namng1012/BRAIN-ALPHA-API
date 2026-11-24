"""The failure modes the online run of 2026-11-09 exposed.

Every test here reproduces one thing the real platform did and the mock
now reproduces too. They are the tests that were missing: the whole suite
passed while an alpha with a sharpe of +1.70 was written down with empty
numbers, because the row was written after a step that could fail.

The fixes under test:
1. A failure AFTER the measurement keeps the measurement: the row carries
   the sharpe that was really measured.
2. A measurement the platform refuses (429, 500, an empty body) is waited
   out, not read as "no metrics".
"""

import csv

import pytest

from conftest import all_rows, branch_rows, read_rows, run_dispatcher
from Functions import constants as const
from Functions.submit.brain_api import simulation_id
from Functions.submit.result_store import ResultStore


# -- 1. The measurement survives a later failure ----------------------------


def test_the_measurement_survives_a_failure_after_it(mock_brain, dispatcher,
                                                      results_dir, monkeypatch):
    """An alpha that was measured and then failed keeps its numbers.

    The online run of 2026-11-09 measured an alpha with a sharpe of +1.70
    and then lost it: a later step raised, and the row was written
    with EMPTY numbers. The report then said the alpha had no sharpe at
    all, when in fact it was the best alpha of the whole run.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    def explode(*args, **kwargs):
        raise RuntimeError("the alpha endpoint exploded")

    monkeypatch.setattr(dispatcher.api, "patch_description", explode)

    run_dispatcher(dispatcher, items=1)

    rows = all_rows(results_dir)
    assert len(rows) == 1
    row = rows[0]
    # The alpha was measured before the failure, so the row carries the
    # measurement: an empty sharpe would read as "the platform never
    # measured this alpha", which is a different thing.
    assert row["outcome"] == "measurement_error"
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
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    def explode(*args, **kwargs):
        raise RuntimeError("the alpha endpoint exploded")

    monkeypatch.setattr(dispatcher.api, "fetch_alpha", explode)

    run_dispatcher(dispatcher, items=1)

    rows = all_rows(results_dir)
    assert len(rows) == 1
    assert rows[0]["sharpe"] == ""
    assert rows[0]["turnover"] == ""


# -- 4. The trace can be read -----------------------------------------------


def test_the_trace_names_the_simulation_of_every_line(results_dir, dispatcher,
                                                       mock_brain):
    """Every POST and every POLL carries the id of its simulation.

    Three slots write to the trace at the same time and the platform
    answers them in whatever order it finishes them, so without the id the
    POST of one alpha and the POLL of another cannot be told apart.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=3)

    lines = (results_dir / "measured_trace.log").read_text().splitlines()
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
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}

    run_dispatcher(dispatcher, items=2)

    lines = (results_dir / "measured_trace.log").read_text().splitlines()
    assert lines
    for line in lines:
        stamp = line.split(" ")[0]
        # An ISO timestamp in UTC+7, second precision.
        assert "T" in stamp, line
        assert stamp.endswith("+07:00"), line


# -- 5. The measurement of an alpha can be refused ---------------------------


def test_a_throttled_measurement_is_waited_out(mock_brain, dispatcher, results_dir):
    """A 429 on GET /alphas/{id} is waited out, not read as "no metrics".

    Measured on the real platform (2026-11-12): the GET of the alpha was
    answered with HTTP 429 and an empty body, and the client turned that
    into "Expecting value: line 1 column 1 (char 0)" — an alpha that was
    born and measured fine was written down as unmeasured.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8, "fetch": "rate_limited_429"}

    run_dispatcher(dispatcher, items=1)

    # The alpha was read after the wait: the throttle did not lose it.
    rows = branch_rows(results_dir, "theme_potential")
    assert len(rows) == 1
    assert rows[0]["sharpe"] == "1.8"


def test_an_empty_measurement_body_is_waited_out(mock_brain, dispatcher, results_dir):
    """HTTP 200 with an empty body is waited out, like a throttle.

    The platform writes the alpha a moment after the simulation ends, so
    the GET can answer 200 with nothing in it.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8, "fetch": "empty_body"}

    run_dispatcher(dispatcher, items=1)

    rows = branch_rows(results_dir, "theme_potential")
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
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8, "fetch": "http_500",
                        "fetch_refusals": "always"}

    run_dispatcher(dispatcher, items=1)

    rows = branch_rows(results_dir, const.FAIL_BRANCH)
    assert len(rows) == 1
    assert rows[0]["outcome"] == "measurement_error"
    # The alpha exists: it has an id, it just has no numbers yet.
    assert rows[0]["alpha_id"]
    assert rows[0]["sharpe"] == ""
    # The alpha was never judged, so nothing was submitted.
    assert mock_brain.count("POST", "/alphas/") == 0


def test_the_trace_says_which_status_the_measurement_gave(mock_brain, dispatcher,
                                                            results_dir):
    """The status code of a refused measurement is in the trace.

    Without it, the trace says only "Expecting value: line 1 column 1
    (char 0)" and the reader cannot tell a throttle from a broken platform.
    """
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8, "fetch": "http_500",
                        "fetch_refusals": "always"}

    run_dispatcher(dispatcher, items=1)

    lines = (results_dir / "measured_trace.log").read_text().splitlines()
    fetches = [line for line in lines if "[FETCH]" in line]
    assert fetches
    assert any("HTTP 500" in line for line in fetches)


def test_simulation_id_is_the_last_segment_of_the_progress_url():
    """The simulation id is the last segment of the progress url."""
    assert simulation_id("https://api.worldquantbrain.com/simulations/abc123") == "abc123"
    assert simulation_id("https://api.worldquantbrain.com/simulations/abc123/") == "abc123"
    assert simulation_id("") == "-"
    assert simulation_id(None) == "-"
