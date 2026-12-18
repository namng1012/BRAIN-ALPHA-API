"""The trigger server: state, token, lock file, systemd unit.

Four things are protected here, one per step of the plan in
`../Docs/system/notify.md` §7.4:

- the state of the run is the truth, not a guess (`poll()` returns None
  while the process lives and the exit code when it is gone);
- a run that is going cannot be started twice, even when the server was
  restarted in the middle of it (the lock file names the process group);
- a server without a token refuses every trigger, and the token is
  compared in constant time;
- the unit file is built from the paths of the machine it runs on.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

import main
from Functions import constants as const
from Functions.trigger import process


# -- the state of the run ----------------------------------------------------


class FakeProcess:
    """A child process whose exit code the test decides."""

    def __init__(self, pid=4242, returncode=None):
        self.pid = pid
        self.returncode = returncode

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode


def test_a_server_that_never_ran_is_idle(tmp_path):
    trigger = main.RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")

    status = trigger.status()

    assert status["state"] == "idle"
    assert status["pid"] is None
    assert status["exit_code"] is None


def test_a_run_that_is_going_is_running(tmp_path, monkeypatch):
    trigger = main.RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")
    trigger._process = FakeProcess(returncode=None)

    status = trigger.status()

    assert status["state"] == "running"
    assert status["pid"] == 4242


def test_a_run_that_ended_is_finished_and_carries_its_exit_code(tmp_path):
    trigger = main.RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")
    trigger._process = FakeProcess(returncode=0)
    trigger._started_at = "2026-11-15T10:00:00+07:00"

    status = trigger.status()

    assert status["state"] == "finished"
    assert status["exit_code"] == 0


def test_a_run_that_ended_with_an_error_keeps_its_exit_code(tmp_path):
    trigger = main.RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")
    trigger._process = FakeProcess(returncode=2)
    trigger._started_at = "2026-11-15T10:00:00+07:00"

    status = trigger.status()

    assert status["state"] == "finished"
    assert status["exit_code"] == 2


def test_an_exit_code_of_zero_is_not_read_as_a_run_that_is_still_going(tmp_path):
    """`poll()` returns the exit code when the run is over.

    A zero exit code is falsy, so a truthiness check would say the run is
    still going — and forever, because the exit code never changes.
    """
    trigger = main.RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")
    trigger._process = FakeProcess(returncode=0)
    trigger._started_at = "2026-11-15T10:00:00+07:00"

    assert trigger.running is False
    assert trigger.status()["state"] == "finished"


def test_the_log_of_the_run_is_tailed(tmp_path):
    log = tmp_path / "run.log"
    log.write_text("\n".join(f"line {n}" for n in range(50)), encoding="utf-8")
    trigger = main.RunTrigger(log_path=log, lock_path=tmp_path / "run.lock")

    tail = trigger.status()["tail"]

    assert len(tail) == main.LOG_TAIL_LINES
    assert tail[-1] == "line 49"


# -- the lock file -----------------------------------------------------------


def test_a_run_that_is_going_blocks_a_second_one(tmp_path):
    trigger = main.RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")
    trigger._process = FakeProcess(returncode=None)

    assert trigger.start() is False


def test_the_lock_file_names_the_group_of_the_run(tmp_path, monkeypatch):
    """`uv run` spawns the real python as a child of the `uv` process.

    The lock has to name the GROUP: the group holds both, so a server
    that was restarted can tell that the pipeline is still working by
    asking the kernel about the group.
    """
    trigger = main.RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")
    captured = {}

    class FakePopen:
        pid = 4242

        def __init__(self, *args, **kwargs):
            captured["pgid"] = 4242

        def poll(self):
            return None

    monkeypatch.setattr(main.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(main.os, "getpgid", lambda pid: 4242)

    trigger.start()

    lock = json.loads((tmp_path / "run.lock").read_text())
    assert lock["pgid"] == 4242
    assert lock["started_at"] is not None
    assert lock["log_path"] == str(tmp_path / "run.log")
    assert captured["pgid"] == 4242


def test_a_run_left_by_a_restarted_server_blocks_a_new_one(tmp_path, monkeypatch):
    """The server was restarted while a run was going.

    The child was detached, so it is still working: the server does not
    know it (the memory is gone) but the lock file does.
    """
    lock = tmp_path / "run.lock"
    lock.write_text(json.dumps({"pgid": 31337, "started_at": "2026-11-15T10:00:00+07:00",
                                 "log_path": str(tmp_path / "run.log")}), encoding="utf-8")
    trigger = main.RunTrigger(log_path=tmp_path / "run.log", lock_path=lock)
    monkeypatch.setattr(trigger, "_group_alive", lambda pgid: True)

    assert trigger.start() is False


def test_a_lock_file_of_a_dead_run_does_not_block_a_new_one(tmp_path, monkeypatch):
    """A lock left behind by a run that died is not a lock."""
    lock = tmp_path / "run.lock"
    lock.write_text(json.dumps({"pgid": 31337, "started_at": None,
                                 "log_path": None}), encoding="utf-8")
    trigger = main.RunTrigger(log_path=tmp_path / "run.log", lock_path=lock)
    monkeypatch.setattr(trigger, "_group_alive", lambda pgid: False)

    started = []

    class FakePopen:
        pid = 4242

        def __init__(self, *args, **kwargs):
            started.append(True)

        def poll(self):
            return None

    monkeypatch.setattr(main.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(main.os, "getpgid", lambda pid: 4242)

    assert trigger.start() is True


def test_the_run_is_started_with_the_absolute_path_of_uv(tmp_path, monkeypatch):
    """The server runs under systemd, whose PATH has no ~/.local/bin.

    A run spawned by the bare name `uv` died with "No such file or
    directory: 'uv'" — the mail was consumed, no run started, and
    nothing said so (measured 2026-12-04).
    """
    trigger = main.RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")
    captured = {}

    class FakePopen:
        pid = 4242

        def __init__(self, args, **kwargs):
            captured["args"] = args

        def poll(self):
            return None

    monkeypatch.setattr(main.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(main.os, "getpgid", lambda pid: 4242)

    trigger.start()

    assert captured["args"][0] == process.UV_EXECUTABLE
    assert Path(captured["args"][0]).is_absolute()


def test_a_run_that_cannot_be_spawned_raises(tmp_path, monkeypatch):
    """The spawn is the one step that can fail for a reason of its own.

    The error is raised to the caller, which tells the operator by mail:
    a trigger that fails silently is a trigger the operator waits for
    hours.
    """
    trigger = main.RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")

    def failing_popen(*args, **kwargs):
        raise OSError("No such file or directory: 'uv'")

    monkeypatch.setattr(main.subprocess, "Popen", failing_popen)

    with pytest.raises(OSError):
        trigger.start()

    # The reason is in the log of the run — the only place the operator
    # can look.
    assert "could not start" in (tmp_path / "run.log").read_text()


def test_a_lock_file_that_cannot_be_read_is_treated_as_absent(tmp_path):
    lock = tmp_path / "run.lock"
    lock.write_text("not a json\n", encoding="utf-8")
    trigger = main.RunTrigger(log_path=tmp_path / "run.log", lock_path=lock)

    assert trigger._read_lock() is None


def test_a_lock_file_without_a_group_is_treated_as_absent(tmp_path):
    lock = tmp_path / "run.lock"
    lock.write_text(json.dumps({"started_at": None}), encoding="utf-8")
    trigger = main.RunTrigger(log_path=tmp_path / "run.log", lock_path=lock)

    assert trigger._read_lock() is None


def test_a_server_that_was_restarted_tells_the_story_of_the_run_it_inherited(
        tmp_path, monkeypatch):
    """The lock file holds when the run began and where its log is."""
    lock = tmp_path / "run.lock"
    log = tmp_path / "run.log"
    log.write_text("the run is working", encoding="utf-8")
    lock.write_text(json.dumps({"pgid": 31337, "started_at": "2026-11-15T10:00:00+07:00",
                                 "log_path": str(log)}), encoding="utf-8")
    trigger = main.RunTrigger(log_path=tmp_path / "other.log", lock_path=lock)
    monkeypatch.setattr(trigger, "_group_alive", lambda pgid: True)

    status = trigger.status()

    assert status["state"] == "running"
    assert status["started_at"] == "2026-11-15T10:00:00+07:00"
    assert status["log_path"] == str(log)
    assert status["tail"] == ["the run is working"]


def test_stopping_a_run_signals_the_group(tmp_path, monkeypatch):
    """The signal goes to the group, not to the `uv` process.

    `uv run` spawns the real python as a child; killing only the `uv`
    would leave the pipeline running with nobody waiting for it.
    """
    trigger = main.RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")
    trigger._process = FakeProcess(returncode=None)
    signalled = []
    monkeypatch.setattr(main.os, "getpgid", lambda pid: 4242)
    monkeypatch.setattr(main.os, "killpg", lambda pgid, sig: signalled.append((pgid, sig)))

    assert trigger.stop() is True
    assert (4242, 15) in signalled


def test_stopping_a_run_never_sends_a_sigkill(tmp_path, monkeypatch):
    """A SIGKILL would throw away the CSVs of the run.

    The run catches SIGTERM, stops generating, waits for the simulations
    that are already on the platform and then mails the summary. A kill
    ten seconds later would land in the middle of that drain — exactly
    what the operator asked for when he stopped the run.
    """
    trigger = main.RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")
    trigger._process = FakeProcess(returncode=None)
    signalled = []
    monkeypatch.setattr(main.os, "getpgid", lambda pid: 4242)
    monkeypatch.setattr(main.os, "killpg", lambda pgid, sig: signalled.append((pgid, sig)))

    trigger.stop()

    assert all(sig == 15 for _, sig in signalled)


def test_the_lock_of_a_run_that_is_unwinding_is_kept(tmp_path, monkeypatch):
    """A run that is unwinding is still a run.

    The lock is removed only when the group is gone. A lock removed
    while the run waits for its simulations would let a second run
    start next to the first one.
    """
    lock = tmp_path / "run.lock"
    lock.write_text(json.dumps({"pgid": 4242, "started_at": None,
                                 "log_path": None}), encoding="utf-8")
    trigger = main.RunTrigger(log_path=tmp_path / "run.log", lock_path=lock)
    trigger._process = FakeProcess(returncode=None)
    trigger._pgid = 4242
    monkeypatch.setattr(trigger, "_group_alive", lambda pgid: True)

    trigger._clear_lock()

    assert lock.exists()


def test_the_lock_file_is_free_again_when_the_run_ends(tmp_path, monkeypatch):
    """One mail, one run — and one run, one lock."""
    lock = tmp_path / "run.lock"
    lock.write_text(json.dumps({"pgid": 4242, "started_at": None,
                                 "log_path": None}), encoding="utf-8")
    trigger = main.RunTrigger(log_path=tmp_path / "run.log", lock_path=lock)
    trigger._process = FakeProcess(returncode=0)
    trigger._started_at = "2026-11-15T10:00:00+07:00"
    trigger._pgid = 4242
    monkeypatch.setattr(trigger, "_group_alive", lambda pgid: False)

    trigger.status()

    assert not lock.exists()


def test_the_lock_of_a_run_that_is_still_going_is_kept(tmp_path, monkeypatch):
    """The lock of a run that works belongs to that run."""
    lock = tmp_path / "run.lock"
    lock.write_text(json.dumps({"pgid": 4242, "started_at": None,
                                 "log_path": None}), encoding="utf-8")
    trigger = main.RunTrigger(log_path=tmp_path / "run.log", lock_path=lock)
    trigger._process = FakeProcess(returncode=0)
    trigger._started_at = "2026-11-15T10:00:00+07:00"
    trigger._pgid = 4242
    monkeypatch.setattr(trigger, "_group_alive", lambda pgid: True)

    trigger.status()

    assert lock.exists()


# -- the token ---------------------------------------------------------------


def test_a_server_without_a_token_refuses_every_trigger(monkeypatch):
    monkeypatch.delenv(main.TRIGGER_TOKEN_ENV, raising=False)

    assert main._authorised("Bearer anything") is False
    assert main._authorised(None) is False


def test_the_right_token_is_accepted(monkeypatch):
    monkeypatch.setenv(main.TRIGGER_TOKEN_ENV, "s3cret")

    assert main._authorised("Bearer s3cret") is True
    assert main._authorised("s3cret") is True


def test_the_wrong_token_is_refused(monkeypatch):
    monkeypatch.setenv(main.TRIGGER_TOKEN_ENV, "s3cret")

    assert main._authorised("Bearer wrong") is False
    assert main._authorised("") is False


def test_the_token_is_compared_in_constant_time(monkeypatch):
    """A byte-by-byte comparison leaks the token to whoever times the requests."""
    import inspect

    source = inspect.getsource(main._authorised)

    assert "compare_digest" in source


# -- the systemd unit --------------------------------------------------------


def test_the_unit_runs_the_server_of_this_repo(tmp_path):
    text = main.systemd_unit_text(repo_root=tmp_path, token="tok",
                                  uv_path="/usr/bin/uv")

    assert f"WorkingDirectory={tmp_path}" in text
    assert "ExecStart=/usr/bin/uv run main.py --serve" in text
    assert "Environment=BRAIN_TRIGGER_TOKEN=tok" in text


def test_the_unit_survives_a_reboot(tmp_path):
    text = main.systemd_unit_text(repo_root=tmp_path)

    # on-failure, not always: a stop or a clean exit is the operator's, and
    # restarting it would fight the stop. The restart is bounded by the
    # start limit, so a unit that cannot bind its port stops instead of
    # looping 3491 times (2026-12-17).
    assert "Restart=on-failure" in text
    assert "RestartSec=10" in text
    assert "StartLimitIntervalSec=300" in text
    assert "StartLimitBurst=5" in text
    assert "WantedBy=default.target" in text


def test_the_unit_lets_the_run_write_only_where_it_writes(tmp_path):
    """`ProtectSystem=strict` makes the whole disk read-only.

    The two folders the run writes to — the results tree and the state of
    the login — are the only writable ones. Without them the run would
    crash on its first CSV.
    """
    text = main.systemd_unit_text(repo_root=tmp_path)

    assert "ProtectSystem=strict" in text
    assert f"ReadWritePaths={const.RESULTS_ROOT} {const.STATE_DIR}" in text


def test_the_unit_is_written_to_the_user_unit_directory(tmp_path):
    path = main.install_service(unit_dir=tmp_path, token="tok")

    assert path == tmp_path / "brain-trigger.service"
    assert "BRAIN_TRIGGER_TOKEN=tok" in path.read_text()


# -- the routes --------------------------------------------------------------


def test_health_answers_without_a_token(tmp_path, monkeypatch):
    """The health check is open: it says nothing about the platform."""
    from fastapi.testclient import TestClient

    monkeypatch.setenv(main.TRIGGER_TOKEN_ENV, "s3cret")
    trigger = main.RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")

    client = TestClient(main._build_trigger_app(trigger))
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["state"] == "idle"


def test_run_without_a_token_is_refused(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv(main.TRIGGER_TOKEN_ENV, "s3cret")
    trigger = main.RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")

    client = TestClient(main._build_trigger_app(trigger))
    response = client.post("/run")

    assert response.status_code == 401


def test_run_with_the_right_token_is_accepted(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv(main.TRIGGER_TOKEN_ENV, "s3cret")
    trigger = main.RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")

    class FakeProcess:
        pid = 1234

        def poll(self):
            return None

    monkeypatch.setattr(main.subprocess, "Popen",
                        lambda *a, **k: FakeProcess())
    monkeypatch.setattr(main.os, "getpgid", lambda pid: 1234)

    client = TestClient(main._build_trigger_app(trigger))
    response = client.post("/run", headers={"Authorization": "Bearer s3cret"})

    assert response.status_code == 200
    assert response.json()["started"] is True
    assert response.json()["state"] == "running"
