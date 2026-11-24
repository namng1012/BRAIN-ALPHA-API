"""Fixtures for the offline smoke test of the simulation pipeline.

Every test gets its own mock server and its own temporary results
directory. The isolation is not cosmetic: the flags of the pipeline are
cumulative over a whole run, so a scenario that ran before would change
the result of the next one.

`results/` on disk holds the real smoke-test data of the earlier sessions,
so the tests must never write into it.
"""

import csv
import socket
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from Functions import constants as const  # noqa: E402
from Functions.display.display import ProgressTracker, display_lines, display_reverse_line  # noqa: E402
from Functions.submit.result_store import ResultStore  # noqa: E402
from Functions.auth.session_guard import SessionGuard  # noqa: E402
from Functions.submit.simulation_registry import SimulationRegistry  # noqa: E402
from Functions.submit.dispatcher import SubmitDispatcher  # noqa: E402
from Functions.testing.mock_brain import MockBrain  # noqa: E402


class FakeLogin:
    """A stand-in for BrainLogin that never touches the platform.

    `get_session` counts its calls so a test can assert that the run spent
    exactly one re-login. `session_available = False` reproduces the
    persona timeout: the login returns None, which is what
    `BrainLogin.get_session` does when the persona could not be verified.
    """

    def __init__(self, base_url, session_available=True):
        self.base_url = base_url
        self.session_available = session_available
        self.get_session_calls = 0

    def get_session(self):
        self.get_session_calls += 1
        if not self.session_available:
            return None
        return requests.Session()


@pytest.fixture
def mock_brain():
    """A running fake platform. The test updates `mock_brain.plan`."""
    mock = MockBrain()
    mock.start()
    try:
        yield mock
    finally:
        mock.stop()


@pytest.fixture
def results_dir(tmp_path, monkeypatch):
    """Point every result path of the submit pipeline at a temporary directory."""
    root = tmp_path / "results"
    monkeypatch.setattr(const, "RESULTS_DIR", root)
    monkeypatch.setattr(const, "ALPHA_DIR", root / "alphas")
    monkeypatch.setattr(const, "MEASURED_LOG_PATH", root / "measured_alphas.jsonl")
    monkeypatch.setattr(const, "MEASURED_TRACE_LOG_PATH", root / "measured_trace.log")
    monkeypatch.setattr(const, "OUTCOME_CSV_PATH", {
        "passed_check": root / "success_submit.csv",
        "check_failed": root / "potential_submit.csv",
        "sharpe_below_threshold": root / "failed_submit.csv",
        "sharpe_negative": root / "failed_submit.csv",
        "simulation_error": root / "failed_submit.csv",
        "simulation_cancelled": root / "failed_submit.csv",
        "measurement_error": root / "submitable.csv",
        "check_error": root / "submitable.csv",
    })
    # The retry waits are 30 s and 60 s in production; a test must not
    # spend a minute waiting for a 500.
    monkeypatch.setattr(const, "SUBMIT_RETRY_WAIT_SECONDS", 0)
    monkeypatch.setattr(const, "SUBMIT_429_WAIT_SECONDS", 0)
    return root


@pytest.fixture
def dispatcher(mock_brain, results_dir):
    """A dispatcher wired to the mock platform."""
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    return SubmitDispatcher(
        guard,
        slots=3,
        store=ResultStore(results_dir, results_dir / "alphas", const.OUTCOME_CSV_PATH),
        trace_path=results_dir / "measured_trace.log",
        measured_log_path=results_dir / "measured_alphas.jsonl",
    )


def run_dispatcher(dispatcher, items=1, timeout=60, reverse=None):
    """Enqueue `items` payloads, run the dispatcher and wait for the end.

    `reverse` is the payload attached to every item as its reverse
    candidate; the dispatcher only uses it when the original comes out
    with a sharpe below the threshold.

    Returns the list of the enqueued items.
    """
    import threading
    import time

    enqueued = []
    for _ in range(items):
        item = {
            "payload": {"type": "REGULAR", "settings": {}, "regular": {"code": "add(a, b)"}},
            "description": "test description",
            "expression": "add(a, b)",
            "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
            "source": "original",
            "reverse": reverse,
        }
        enqueued.append(item)
        dispatcher.enqueue(item)

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    dispatcher.drain(timeout=timeout)
    stop_event.set()
    thread.join(timeout=timeout)
    return enqueued


def read_rows(path):
    """The rows of a result CSV, empty when the file does not exist."""
    path = Path(path)
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def all_rows(results_dir):
    """Every row of the five result CSVs."""
    rows = []
    for name in ("success_submit.csv", "submitable.csv",
                 "passcheck_unsubmitable.csv", "potential_submit.csv",
                 "failed_submit.csv"):
        rows.extend(read_rows(results_dir / name))
    return rows


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail at once when a test tries to reach the network.

    The loopback interface is allowed — the fake platform and the fake
    SMTP server listen there — and everything else is refused.

    It is autouse in `conftest.py`, not in one test file: a test that
    reaches the mail server for real sends a mail into the mailbox of
    the operator. That is not a nuisance — it is a mail of the operator
    that says something about a run that never happened (measured on the
    mailbox, 2026-11-16: nine answer mails with `In-Reply-To: <m0@test>`
    arrived from the test suite).
    """
    real_connect = socket.socket.connect

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if str(host) in ("127.0.0.1", "::1", "localhost"):
            return real_connect(self, address)
        raise AssertionError(f"the test must not reach the network: {address}")

    monkeypatch.setattr(socket.socket, "connect", guarded)


@pytest.fixture(autouse=True)
def state_dir(tmp_path, monkeypatch):
    """Point the state folder of the notify feature at a temporary one.

    The state folder of the project holds the login log of the day, the
    session cache, the thread of the conversation and the list of the
    mails that were handled. A test that wrote into it would spend the
    login budget of the operator and would make the watcher skip the
    mails another test handled.

    It is autouse: every test has to be isolated from the state of the
    machine it runs on, whether it knows it needs the folder or not.
    """
    folder = tmp_path / ".brain"
    monkeypatch.setattr(const, "STATE_DIR", folder)
    return folder
