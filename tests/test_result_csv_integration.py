"""The result CSV of a real dispatcher run: one record per line.

The unit tests of the store check the format in isolation. This one checks
it where the format is actually produced: a dispatcher run against the mock
platform, with the readable form of an alpha as the expression — the text
that carries newlines and that used to spread a record over 25 lines.
"""

import csv

import requests

from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher
from Functions.submit.result_store import ResultStore

from conftest import FakeLogin, day_dir, read_rows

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
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.8}
    login = FakeLogin(mock_brain.base_url)
    dispatcher = SubmitDispatcher(
        SessionGuard(login, requests.Session()),
        slots=1,
        store=ResultStore(mode="theme", results_root=results_dir,
                          alpha_root=results_dir),
        trace_path=results_dir / "measured_trace.log",
        measured_log_path=results_dir / "measured_alphas.jsonl",
        mode="theme",
        # The single path is what this test pins: one POST, one alpha.
        multi=False,
    )

    _run(dispatcher, results_dir, {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "add(a, b)"}},
        "description": "d",
        "expression": READABLE,
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "original",
    })

    path = day_dir(results_dir) / "session_theme_potential.csv"
    lines = path.read_text().splitlines()
    assert len(lines) == 2, f"the record spread over {len(lines)} lines"
    row = read_rows(path)[0]
    assert "\n" not in row["expression"]
    assert "sum_component_1" in row["expression"]
