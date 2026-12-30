"""A run without the notify feature must still stop on SIGTERM, and fast.

The notify feature is what the server's runs use, and there the stop
handler had a run state to set. A plain `main.py` run has no notify
bundle, and there the SIGTERM used to be answered with a wait: the
exception unwound the run in the middle of the process pool, and the
pool's exit waited for every task still running — ninety expressions,
each one building a FASTEXPR and asking the model twice.

So the case covered here is the plain one: `BRAIN_NOTIFY` is off, the
run is stopped with a real SIGTERM, and it has to end on its own within
the timeout. The platform and the mail server are fakes on the loopback
interface, so nothing is spent.
"""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from mock_brain import MockBrain

REPO_ROOT = Path(__file__).resolve().parent.parent

# How long the run may take to end after the SIGTERM. The bug made it wait
# for the whole pool, which is minutes; the fix ends it in seconds.
STOP_TIMEOUT_SECONDS = 45


@pytest.fixture
def fake_platform():
    """A fake BRAIN platform on the loopback interface."""
    mock = MockBrain()
    mock.start()
    try:
        yield mock
    finally:
        mock.stop()


def _child_env(platform, results_dir):
    """The environment of a run WITHOUT the notify feature."""
    env = dict(os.environ)
    env["BRAIN_API_URL"] = platform.base_url
    env["BRAIN_RESULTS_DIR"] = str(results_dir)
    env["BRAIN_STATE_DIR"] = str(results_dir / ".brain")
    # The ledger of the evolve mechanism is research data of the machine, so
    # a run started by a test must not write into the real one. The child
    # process does not inherit the fixtures of the test (it is a new
    # process, not a thread), so the folder has to be named in its
    # environment.
    env["BRAIN_EVOLVE_DIR"] = str(results_dir / "Evolve")
    # The notify feature is off: this is the plain `main.py` run, the one
    # that had no run state for the stop handler to set.
    env["BRAIN_NOTIFY"] = "0"
    env["BRAIN_CREDENTIALS"] = '["operator@example.test","unused"]'
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["BRAIN_NO_LLM"] = "1"
    return env


def test_a_run_without_the_notify_feature_stops_on_sigterm(fake_platform, tmp_path):
    """The plain run answers the SIGTERM by ending, not by waiting.

    Before the fix the run stayed alive for minutes: the process pool's
    exit waited for the ninety alphas it had been told to stop building.
    """
    results = tmp_path / "results"
    results.mkdir()
    fake_platform.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                           "sharpe": 1.8}

    process = subprocess.Popen(
        [sys.executable, "main.py"],
        cwd=REPO_ROOT,
        env=_child_env(fake_platform, results),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        # Wait until the run is alive and busy before stopping it: under
        # full-suite load a cold start can take longer than a fixed sleep.
        deadline = time.monotonic() + 60
        while process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.2)
        assert process.poll() is None, "the run ended before it was stopped"

        pgid = os.getpgid(process.pid)
        os.killpg(pgid, signal.SIGTERM)

        try:
            output = process.communicate(timeout=STOP_TIMEOUT_SECONDS)[0]
        except subprocess.TimeoutExpired:
            process.kill()
            output = process.communicate()[0]
            pytest.fail(
                f"the run did not stop within {STOP_TIMEOUT_SECONDS}s "
                f"after SIGTERM:\n{output.decode(errors='replace')}"
            )
    finally:
        if process.poll() is None:
            process.kill()

    text = output.decode(errors="replace")

    # The run ended on its own: the exit code is the one of the handler.
    assert process.returncode in (143, -15), (
        f"the run did not end the way the handler ends it: "
        f"returncode={process.returncode}\n{text}"
    )
