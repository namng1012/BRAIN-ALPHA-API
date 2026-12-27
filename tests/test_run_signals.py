"""The run as a child process: SIGTERM, the CSVs and the mail that goes out.

Everything here happens for real: the run is a child process of the test,
it is stopped with a real SIGTERM to its process group, the CSVs are
written to a real folder and the summary mail goes to a real (fake) SMTP
server on the loopback interface.

The platform is the only thing that is fake: `MockBrain` answers the
protocol of BRAIN on the loopback interface. Nothing is spent — no login
of the day, no simulation slot — so the test can be run as often as one
wishes.

The two things this file proves:

1. A run that is stopped with SIGTERM still writes its CSVs and still
   mails them. Before the stop handler, the default action of SIGTERM
   killed the process at once: no `finally`, no CSV, no mail.
2. The signal arrives TWICE — once from the `killpg` of the server and
   once from `uv`, which forwards it to the python it spawned. The second
   one must not interrupt the unwinding, or the mail is lost.
"""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from mock_brain import MockBrain
from fake_smtp_server import FakeSmtpServer

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def fake_platform():
    """A fake BRAIN platform on the loopback interface."""
    mock = MockBrain()
    mock.start()
    try:
        yield mock
    finally:
        mock.stop()


@pytest.fixture
def smtp():
    """A fake SMTP server on the loopback interface."""
    server = FakeSmtpServer()
    server.start()
    try:
        yield server
    finally:
        server.stop()


def _child_env(platform, smtp, results_dir):
    """The environment of the run: the fakes, and no real mail server."""
    env = dict(os.environ)
    env["BRAIN_API_URL"] = platform.base_url
    env["BRAIN_RESULTS_DIR"] = str(results_dir)
    # The state of the login has its own folder: the log of the logins of
    # the day is shared by every run of the machine, and a test that used
    # the folder of the project would spend the budget of the operator.
    env["BRAIN_STATE_DIR"] = str(results_dir / ".brain")
    # The ledger of the evolve mechanism is research data of the machine, so
    # a run started by a test must not write into the real one. The child
    # process does not inherit the fixtures of the test (it is a new
    # process, not a thread), so the folder has to be named in its
    # environment.
    env["BRAIN_EVOLVE_DIR"] = str(results_dir / "Evolve")
    env["BRAIN_NOTIFY"] = "1"
    env["SMTP_HOST"] = "127.0.0.1"
    env["SMTP_PORT"] = str(smtp.port)
    env["SMTP_USER"] = "operator@example.test"
    env["SMTP_PASSWORD"] = "unused"
    env["NOTIFY_EMAIL"] = "operator@example.test"
    # The certificate of the fake server is self-signed, so the client has
    # to be told to trust it. `SSL_CERT_FILE` is what `ssl` reads.
    env["SSL_CERT_FILE"] = str(Path(__file__).resolve().parent / "fixtures"
                               / "fake_smtp_cert.pem")
    # The `.env` of the machine must not leak into the run: the
    # credentials of the real platform would be used against the fake one.
    env["BRAIN_CREDENTIALS"] = '["operator@example.test","unused"]'
    env["PYTHONPATH"] = str(REPO_ROOT)
    # The model of the mail is not there: the mail falls back to its
    # template, which is what the test asserts on.
    env["BRAIN_NO_LLM"] = "1"
    return env


def test_a_run_that_is_stopped_with_sigterm_still_mails_its_csvs(
    fake_platform, smtp, tmp_path
):
    """The whole scenario: run → SIGTERM → CSVs → summary mail.

    The run is a real child process, stopped with a real SIGTERM to its
    process group — the exact signal the server sends on `POST /stop`
    and on a `BRAIN STOP` mail.
    """
    results = tmp_path / "results"
    results.mkdir()
    fake_platform.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                           "sharpe": 1.8}

    process = subprocess.Popen(
        [sys.executable, "main.py"],
        cwd=REPO_ROOT,
        env=_child_env(fake_platform, smtp, results),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        # The run has to be alive and busy before it is stopped, or the
        # test would prove nothing about a run that was interrupted.
        time.sleep(12)

        pgid = os.getpgid(process.pid)
        os.killpg(pgid, signal.SIGTERM)

        # The run has to end on its own: the SIGTERM is caught, not obeyed.
        try:
            output = process.communicate(timeout=90)[0]
        except subprocess.TimeoutExpired:
            process.kill()
            output = process.communicate()[0]
            pytest.fail(f"the run did not stop after SIGTERM:\n{output.decode()}")

    finally:
        if process.poll() is None:
            process.kill()

    text = output.decode(errors="replace")

    # The summary mail went out, with the CSVs of the run attached.
    assert smtp.wait_for(1, timeout=30), f"no summary mail:\n{text}"
    assert "[BRAIN] Run summary" in smtp.subjects()

    # The run stopped because it was told to, not because it crashed.
    assert "Stop reason: stopped" in "\n".join(smtp.bodies()), text

    # The CSVs of the run are on disk.
    # The folder of the day is the one named like a date: the state folder
    # of the run (`.brain`) and the ledger (`Evolve`) sit in the same tree,
    # and a glob of `*/` would pick them up in filesystem order.
    day_dirs = [path for path in results.glob("*/")
                if path.is_dir() and len(path.name) == 10 and path.name[4] == "-"]
    assert day_dirs, f"no folder of the day in {results}:\n{text}"
    day = day_dirs[0]
    produced = list(day.glob("*.csv"))
    assert produced, f"no CSV of the run:\n{text}"

    # The session file of the run is the one the mail carries. The mode is
    # the default of `main()` (regular): one branch per delay.
    session_csv = day / "session_regular_potential_D0.csv"
    assert session_csv.exists(), f"no session CSV:\n{text}"


def test_a_run_that_is_stopped_twice_still_mails_its_csvs(
    fake_platform, smtp, tmp_path
):
    """The signal arrives twice: `killpg` and then `uv`.

    The second one must not interrupt the unwinding — that is the moment
    the summary mail is written.
    """
    results = tmp_path / "results"
    results.mkdir()
    fake_platform.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                           "sharpe": 1.8}

    process = subprocess.Popen(
        [sys.executable, "main.py"],
        cwd=REPO_ROOT,
        env=_child_env(fake_platform, smtp, results),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        time.sleep(12)
        pgid = os.getpgid(process.pid)
        os.killpg(pgid, signal.SIGTERM)
        # The second signal, a moment later: `uv` forwards the first one
        # to the python it spawned, and the group gets it twice.
        time.sleep(0.3)
        try:
            os.killpg(pgid, signal.SIGTERM)
        except ProcessLookupError:
            pass

        try:
            output = process.communicate(timeout=90)[0]
        except subprocess.TimeoutExpired:
            process.kill()
            output = process.communicate()[0]
            pytest.fail(f"the run did not stop after SIGTERM:\n{output.decode()}")
    finally:
        if process.poll() is None:
            process.kill()

    text = output.decode(errors="replace")

    assert smtp.wait_for(1, timeout=30), f"no summary mail:\n{text}"
    assert "Stop reason: stopped" in "\n".join(smtp.bodies()), text
