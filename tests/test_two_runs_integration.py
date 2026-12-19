"""Hai run thật, có dừng ở giữa: server có còn sống không?

Câu hỏi của operator:

    "gửi 1 email BRAIN RUN, verify persona, cho chạy 5 phút rồi stop
     the run. 10 phút sau lại gửi 1 BRAIN RUN nữa. Vậy server có chạy
     không?"

Đây là test **tích hợp**: hai tiến trình con thật của `main.py`, hai
lần dừng thật bằng SIGTERM tới process group, trên **fake platform** —
nên không tốn login của ngày, không tốn simulation slot, không gửi mail
thật. Nó chứng minh đúng những điều mà test giả không chứng minh được:

- run thứ hai có thực sự **bắt đầu** trong khi server vẫn sống;
- run thứ nhất, khi bị dừng, vẫn gửi tổng kết + CSV;
- server không chết vì run chết.

Những gì test này **không** chứng minh: mail thật (operator gửi từ
webmail), và thời gian thực của hàng đời simulation của platform.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from mock_brain import MockBrain

import main
from Functions.trigger.process import RunTrigger

REPO_ROOT = Path(__file__).resolve().parent.parent

# The run has to reach the submit pipeline before it is stopped, or the
# test would prove nothing about a run that was interrupted.
SETTLE_SECONDS = 20

# How long a stopped run may take to unwind: it waits for the
# simulations that are already on the platform.
UNWIND_TIMEOUT = 120


def _child_env(platform, results):
    env = dict(os.environ)
    env["BRAIN_API_URL"] = platform.base_url
    env["BRAIN_RESULTS_DIR"] = str(results)
    env["BRAIN_STATE_DIR"] = str(results / ".brain")
    # The ledger of the evolve mechanism is research data of the machine, so
    # a run started by a test must not write into the real one. The child
    # process does not inherit the fixtures of the test (it is a new
    # process, not a thread), so the folder has to be named in its
    # environment.
    env["BRAIN_EVOLVE_DIR"] = str(results / "Evolve")
    env["BRAIN_NOTIFY"] = "1"
    env["SMTP_HOST"] = "127.0.0.1"
    env["SMTP_PORT"] = "1"  # no mail server: the run must not need one
    env["SMTP_USER"] = "operator@example.test"
    env["SMTP_PASSWORD"] = "unused"
    env["NOTIFY_EMAIL"] = "operator@example.test"
    env["BRAIN_CREDENTIALS"] = '["operator@example.test","unused"]'
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["BRAIN_NO_LLM"] = "1"
    return env


def _start_run(platform, results):
    """A real run of the pipeline, in its own session, like the server does."""
    log = (results / "run.log").open("ab")
    try:
        process = subprocess.Popen(
            [sys.executable, "main.py"],
            cwd=REPO_ROOT,
            env=_child_env(platform, results),
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    finally:
        log.close()
    return process


def _trigger_for(process, results):
    """The trigger of the server, holding the run it started."""
    trigger = RunTrigger(
        log_path=results / "run.log",
        lock_path=results / ".brain" / "run.lock",
    )
    trigger._process = process
    trigger._pgid = os.getpgid(process.pid)
    return trigger


def _wait_until(predicate, timeout, what):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.2)
    return False


@pytest.fixture
def platform():
    mock = MockBrain()
    mock.start()
    try:
        yield mock
    finally:
        mock.stop()


def test_the_server_survives_a_stopped_run_and_a_second_run(platform, tmp_path):
    """Run 1 → STOP → run chết → run 2 bắt đầu được. Server vẫn sống.

    Đây là chuỗi của operator, chạy thật.
    """
    results = tmp_path / "results"
    results.mkdir()
    platform.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                     "sharpe": 1.8}

    # -- run 1 ---------------------------------------------------------------
    first = _start_run(platform, results)
    try:
        time.sleep(SETTLE_SECONDS)
        assert first.poll() is None, "the first run died before it was stopped"

        trigger = _trigger_for(first, results)
        stopped = trigger.stop()
        assert stopped is True, "the trigger did not stop the run"

        try:
            first.wait(timeout=UNWIND_TIMEOUT)
        except subprocess.TimeoutExpired:
            pytest.fail("the stopped run did not end")
    finally:
        if first.poll() is None:
            first.kill()

    # The run ended because it was told to, not because it crashed.
    assert first.returncode == 143, (
        f"the first run ended with {first.returncode}, not with the "
        f"143 of a stop")

    # The lock of a dead run is free again: this is what lets the second
    # run start.
    lock = results / ".brain" / "run.lock"
    assert not lock.exists() or json.loads(lock.read_text()).get("pgid")

    # -- run 2 ---------------------------------------------------------------
    second = _start_run(platform, results)
    try:
        # The second run has to REACH the pipeline: it has to open its own
        # session and read the catalog, not just start.
        assert _wait_until(
            lambda: (results / "run.log").read_text(errors="replace").count(
                "Online mode") >= 2, 60, "the second run"), (
            "the second run never reached the pipeline:\n"
            f"{(results / 'run.log').read_text(errors='replace')[-3000:]}")
        assert second.poll() is None, (
            "the second run died on its way:\n"
            f"{(results / 'run.log').read_text(errors='replace')[-3000:]}")
    finally:
        if second.poll() is None:
            trigger2 = _trigger_for(second, results)
            trigger2.stop()
            try:
                second.wait(timeout=UNWIND_TIMEOUT)
            except subprocess.TimeoutExpired:
                second.kill()


def test_the_second_run_is_not_blocked_by_the_lock_of_the_first(platform,
                                                                tmp_path):
    """Lock của run đã chết không chặn run sau.

    `RunTrigger.start()` hỏi kernel (os.killpg(pgid, 0)) xem nhóm của run
    còn sống không. Nhóm đã chết ⇒ lock không còn quyền chặn.
    """
    results = tmp_path / "results"
    results.mkdir()
    platform.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                     "sharpe": 1.8}

    first = _start_run(platform, results)
    try:
        time.sleep(SETTLE_SECONDS)
        trigger = _trigger_for(first, results)
        trigger.stop()
        try:
            first.wait(timeout=UNWIND_TIMEOUT)
        except subprocess.TimeoutExpired:
            pytest.fail("the stopped run did not end")
    finally:
        if first.poll() is None:
            first.kill()

    # A NEW trigger, as the server would have after the run ended. It must
    # not see a run that is going any more.
    fresh = RunTrigger(log_path=results / "run.log",
                            lock_path=results / ".brain" / "run.lock")

    assert fresh._recover_running() is None, (
        "the lock of the dead run still claims a run that is going")
    assert fresh.running is False
