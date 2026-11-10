"""The result CSV of a real dispatcher run: one record per line.

The unit tests of the store check the format in isolation. This one checks
it where the format is actually produced: a dispatcher run against the mock
platform, with the readable form of an alpha as the expression — the text
that carries newlines and that used to spread a record over 25 lines.
"""

import csv

import pytest
import requests

from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher
from Functions.submit.quota import SubmitQuota
from Functions.submit.result_store import ResultStore

from conftest import FakeLogin, read_rows

READABLE = (
    "/*\nHYPOTHESIS [tentative]: the signal captures a gap.\n"
    "IMPLEMENTATION: rank of two fields.\n*/\n"
    "vector_range_1 = vec_range(global_novelty_time_difference);\n"
    "sum_component_1 = add(rank(vector_range_1), rank(other_field), filter=true);"
)


def _run(dispatcher, results_dir, item):
    import threading

    dispatcher.enqueue(item)
    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    dispatcher.drain(timeout=60)
    stop_event.set()
    thread.join(timeout=60)


def test_a_record_with_the_readable_form_stays_on_one_line(
    mock_brain, results_dir
):
    """The readable form is what the platform receives; the row stays one line."""
    mock_brain.plan = {"simulate": "ok", "check": "fail_correlation",
                        "submit": "ok", "sharpe": 1.8}
    login = FakeLogin(mock_brain.base_url)
    dispatcher = SubmitDispatcher(
        SessionGuard(login, requests.Session()),
        slots=1,
        store=ResultStore(results_dir, results_dir / "alphas", {
            "check_failed": results_dir / "potential_submit.csv",
        }),
        quota=SubmitQuota(path=results_dir / "submit_quota.log"),
        trace_path=results_dir / "submit_trace.log",
        submit_log_path=results_dir / "submitted_alphas.jsonl",
    )

    _run(dispatcher, results_dir, {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "add(a, b)"}},
        "description": "d",
        "expression": READABLE,
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "original",
        "reverse": None,
    })

    path = results_dir / "potential_submit.csv"
    lines = path.read_text().splitlines()
    assert len(lines) == 2, f"the record spread over {len(lines)} lines"
    row = read_rows(path)[0]
    assert "\n" not in row["expression"]
    assert "sum_component_1" in row["expression"]


def test_the_reverse_row_carries_the_fastexpr_of_the_negated_alpha(
    mock_brain, results_dir
):
    """The reverse row holds `reverse(<expression>)`, one line.

    The reverse travels with two texts: the FASTEXPR of the negated alpha
    (what the row records) and the readable form (what the display shows).
    """
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": -2.0}
    login = FakeLogin(mock_brain.base_url)
    dispatcher = SubmitDispatcher(
        SessionGuard(login, requests.Session()),
        slots=1,
        store=ResultStore(results_dir, results_dir / "alphas", {
            "sharpe_negative": results_dir / "failed_submit.csv",
            "submitted": results_dir / "success_submit.csv",
        }),
        quota=SubmitQuota(path=results_dir / "submit_quota.log"),
        trace_path=results_dir / "submit_trace.log",
        submit_log_path=results_dir / "submitted_alphas.jsonl",
    )

    _run(dispatcher, results_dir, {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "add(a, b)"}},
        "description": "d",
        "expression": "add(a, b)",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "original",
        "reverse": {
            "payload": {"type": "REGULAR", "settings": {},
                        "regular": {"code": "reverse(add(a, b))"}},
            "description": "d",
            "expression": "reverse(add(a, b))",
            "readable": "/* reverse */\nreverse(add(a, b))",
            "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
            "source": "reverse",
        },
    })

    submitted = read_rows(results_dir / "success_submit.csv")
    assert len(submitted) == 1
    assert submitted[0]["expression"] == "reverse(add(a, b))"
    with (results_dir / "success_submit.csv").open(newline="") as f:
        assert len(list(csv.reader(f))) == 2
