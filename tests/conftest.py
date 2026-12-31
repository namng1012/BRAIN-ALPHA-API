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

from mock_brain import MockBrain  # noqa: E402

from Functions import constants as const  # noqa: E402
from Functions.auth.session_guard import SessionGuard  # noqa: E402
from Functions.submit.dispatcher import SubmitDispatcher  # noqa: E402
from Functions.submit.result_store import ResultStore  # noqa: E402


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


class FakeBuilder:
    """A stand-in for `CatalogBuilder` that hands back one fixed scope.

    The catalog is not what these tests are about: they are about the
    steps that follow it. The scope is the same GLB_1_MINVOL1M in every
    copy, so a test that cares about the scope reads it from here.
    """

    def __init__(self, *args, **kwargs):
        self.pairs = [{"region": "GLB", "delay": 1, "universes": ["MINVOL1M"]}]
        self.scopes = [{"region": "GLB", "delay": 1, "universe": "MINVOL1M"}]
        self.cache = type("C", (), {
            "key": lambda self, scope: "GLB_1_MINVOL1M",
            "cached": lambda self, scope: {"paths": True},
            "expires_in_seconds": lambda self, paths: 3600,
        })()

    def needs_download(self):
        return False

    def run(self, data, scopes=None):
        pass


class FakeExpressions:
    """A stand-in for `ExpressionBuilder` with a pool of a fixed size."""

    MIN_POOL_SIZE = {"MATRIX": 1}

    def __init__(self, *args, **kwargs):
        pass

    def pools_of(self, scope):
        return {"MATRIX": 100, "VECTOR": 20, "GROUP": 5}

    @staticmethod
    def replicate(profile):
        return profile["expression"]

    @staticmethod
    def simulation_payload(profile, expression=None):
        return {"type": "REGULAR", "regular": expression}


class FakeWorker:
    """A stand-in for `AlphaWorker` that hands back one fixed profile."""

    @classmethod
    def init_worker(cls, expressions, operators, spa=None):
        pass

    @classmethod
    def generate(cls, n):
        return n, {
            "expression": "add(a, b)",
            "operator_count": 3,
            "readable_expression": "add(a, b)",
            "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
            "settings": {},
        }, None


@pytest.fixture
def mock_brain():
    """A running fake platform. The test updates `mock_brain.plan`."""
    mock = MockBrain()
    mock.start()
    try:
        yield mock
    finally:
        mock.stop()


@pytest.fixture(autouse=True)
def isolated_results(tmp_path, monkeypatch):
    """Point every result path of the project at a temporary tree.

    The run writes its CSVs into the results tree of the project, and
    `clear_session_files` TRUNCATES the session file of the branch of the
    run when the run starts. A test that calls `main()` therefore erased
    the session file of the real run of the day (measured on 2026-11-24:
    the session file of a 20-alpha online run was emptied by the test
    suite two minutes after the run had finished).

    The patch is autouse: every test has to be isolated from the results
    of the machine it runs on, whether it knows it needs the tree or not.
    """
    root = tmp_path / "results"
    day = const.daily_results_dir(root=root)
    monkeypatch.setattr(const, "RESULTS_ROOT", root)
    monkeypatch.setattr(const, "RESULTS_DIR", day)
    monkeypatch.setattr(const, "ALPHA_DIR", const.alpha_dir(root=root))
    monkeypatch.setattr(const, "MEASURED_LOG_PATH", day / "measured_alphas.jsonl")
    monkeypatch.setattr(const, "MEASURED_TRACE_LOG_PATH", day / "measured_trace.log")
    monkeypatch.setattr(const, "SPA_DIR", tmp_path / "SPAlphas")
    return root


@pytest.fixture
def results_dir(tmp_path, monkeypatch):
    """Point every result path of the submit pipeline at a temporary directory."""
    root = tmp_path / "results"
    day = const.daily_results_dir(root=root)
    monkeypatch.setattr(const, "RESULTS_ROOT", root)
    monkeypatch.setattr(const, "RESULTS_DIR", day)
    monkeypatch.setattr(const, "ALPHA_DIR", const.alpha_dir(root=root))
    monkeypatch.setattr(const, "MEASURED_LOG_PATH", day / "measured_alphas.jsonl")
    monkeypatch.setattr(const, "MEASURED_TRACE_LOG_PATH", day / "measured_trace.log")
    monkeypatch.setattr(const, "SPA_DIR", tmp_path / "SPAlphas")
    # The retry waits are 30 s and 60 s in production; a test must not
    # spend a minute waiting for a 500.
    monkeypatch.setattr(const, "SUBMIT_RETRY_WAIT_SECONDS", 0)
    # The cap of the measurement wait: 60 s in production, and the platform
    # answers a Retry-After of 3191 s. A test that hits that path must not
    # sleep for a minute either.
    monkeypatch.setattr(const, "SUBMIT_FETCH_MAX_WAIT_SECONDS", 0)
    return root


@pytest.fixture
def dispatcher(mock_brain, results_dir):
    """A dispatcher wired to the mock platform."""
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    return SubmitDispatcher(
        guard,
        slots=3,
        store=ResultStore(mode="theme", results_root=results_dir,
                          alpha_root=results_dir),
        trace_path=results_dir / "measured_trace.log",
        measured_log_path=results_dir / "measured_alphas.jsonl",
        mode="theme",
        # The single path is what these tests pin: one POST, one alpha,
        # one slot of the platform.
        multi=False,
    )


def run_dispatcher(dispatcher, items=1, timeout=60, expression="add(a, b)"):
    """Enqueue `items` payloads, run the dispatcher and wait for the end.

    `expression` is the FASTEXPR of the payloads. The number inside it is
    how a scenario addresses ONE alpha of the batch (`plan["metrics_error"]
    = {3: ...}` means the alpha whose expression carries a 3), so a test
    that needs to break one alpha names it here.

    Returns the list of the enqueued items.
    """
    import threading

    enqueued = []
    for _ in range(items):
        item = {
            "payload": {"type": "REGULAR", "settings": {}, "regular": {"code": expression}},
            "description": "test description",
            "expression": expression,
            "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
            "source": "original",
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


def day_dir(results_dir):
    """The folder of the day inside a temporary results tree."""
    return const.daily_results_dir(root=results_dir)


def branch_rows(results_dir, branch):
    """The rows of the session file of a branch."""
    return read_rows(day_dir(results_dir) / f"session_{branch}.csv")


def total_rows(results_dir, branch):
    """The rows of the total file of a branch."""
    return read_rows(day_dir(results_dir) / f"total_{branch}.csv")


def all_rows(results_dir):
    """Every row of the session files of a day.

    Only the `session_` files are read: a row is in both the session file
    and the total file, so reading both would count every alpha twice.
    """
    rows = []
    for path in sorted(Path(results_dir).rglob("session_*.csv")):
        rows.extend(read_rows(path))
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


@pytest.fixture(autouse=True, scope="session")
def isolated_evolve(tmp_path_factory):
    """Point the evolve ledger at a temporary tree for the WHOLE session.

    The dispatcher writes one line per measured alpha into the ledger, so
    every test that runs the dispatcher would otherwise append to the real
    ledger of the machine it runs on. The ledger is research data: it must
    not be polluted by a test suite.

    The scope is SESSION, not function, and that is not a style choice. A
    function-scoped `monkeypatch` is undone the moment the test ends, while
    the thread of a dispatcher can still be alive and write AFTER that
    moment — and then it writes to the real path, because the real path is
    what the constant holds again. A session-scoped fixture keeps the
    temporary path in place for every thread of every test, so a late write
    still lands in the temporary tree.

    The session-scoped `tmp_path_factory` gives one directory per session,
    which is what makes that possible: a function-scoped `tmp_path` is
    deleted when its test ends.
    """
    folder = tmp_path_factory.mktemp("evolve") / "Evolve"
    original = const.EVOLVE_DIR
    const.EVOLVE_DIR = folder
    # The cache of the draw lives in the same tree, and it is a constant
    # read at import time, so it has to be pointed at the temporary one as
    # well — otherwise a test would rewrite the cache of the machine.
    original_cache = const.WEIGHTS_CACHE_PATH
    const.WEIGHTS_CACHE_PATH = folder / "weights.csv"
    original_transitions = const.OPERATOR_TRANSITION_CACHE_PATH
    const.OPERATOR_TRANSITION_CACHE_PATH = folder / "operator_transitions.csv"
    yield folder
    const.EVOLVE_DIR = original
    const.WEIGHTS_CACHE_PATH = original_cache
    const.OPERATOR_TRANSITION_CACHE_PATH = original_transitions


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
