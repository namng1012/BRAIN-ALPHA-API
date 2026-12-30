"""The run of the pipeline, started from the server and waited for.

The run is a child process, not a call of `main()`: the pipeline owns
threads of its own (the notify feature), and a run that shares the
process of the server would leave them behind when the server is
restarted. `start_new_session=True` detaches the child from the terminal
of the server, so it survives a restart of the server.

One run at a time: a second trigger while a run is going is refused. The
rule is kept twice — in memory (fast) and in the lock file (survives a
restart of the server).
"""

import json
import os
import shutil
import signal
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from typing import Protocol

from Functions import constants as const
from Functions.notify.login_budget import LoginCounter
from Functions.notify.mail_thread import MAIL_THREAD_ENV, read_mail_thread
from Functions.trigger.knobs import RUN_OVERRIDES_ENV

# The "verify" asks of the run that is going, counted here because the server
# is the side that reads the mails: one run is one mail thread, and it gets at
# most const.MAX_VERIFY_ASKS of them. The file survives a restart of the
# server, and a new run starts with no file, so the cap is per thread.
VERIFY_COUNT_FILE = const.STATE_DIR / "verify_asks.json"

# The thread of the conversation travels to the run in the ENVIRONMENT.
#
# It used to travel through a file in the state folder. A file is a weak
# hand-over here: the run is a child process started by the server, and
# anything that touches that folder in between (a run started over HTTP
# forgets the thread of the last one, a test that moves the state folder,
# a `git clean`) takes the thread away, and the mails of the run land in
# the mailbox as loose mails — exactly the spam the operator does not
# want. The environment is a copy that belongs to the run alone.
#
# The name of the variable is defined once, in `Functions.notify.state`:
# the server writes it and the run reads it, and two copies of the name
# could drift apart.

# The lock file of the run. It is the durable form of the single-flight
# rule: the memory of the server dies with it, the file does not.
#
# The path is resolved when the trigger is built, not at import: the state
# folder can be moved (`BRAIN_STATE_DIR`), and a path frozen at import
# would keep the lock in the folder of the project even after the folder
# was moved — and a test that moves the state folder would write into the
# real one.
def default_lock_path():
    return const.STATE_DIR / "run.lock"


# The `uv` that starts the run.
#
# The name `uv` alone is not enough: the server runs under systemd, whose
# PATH is the system's (`/usr/local/sbin:/usr/local/bin:...`) and does NOT
# contain `~/.local/bin`, where uv is installed. A run started by a mail
# therefore died at the spawn with `No such file or directory: 'uv'` — the
# mail was consumed, the run never started, and nothing said so.
#
# The path is resolved ONCE, when this module is imported: the server is
# already running under the same PATH it will give to its children, so a
# lookup at import time sees the same environment the spawn will.
def _find_uv():
    """The absolute path of `uv`, or the bare name when it cannot be found."""
    found = shutil.which("uv")
    if found:
        return found
    # The usual install location of uv, used when the PATH does not carry
    # it (systemd). It is checked as a file, not as a command: a bare
    # `uv` in the PATH would have been found by `which` above.
    for candidate in (Path.home() / ".local/bin/uv",
                      Path.home() / ".cargo/bin/uv"):
        if candidate.is_file():
            return str(candidate)
    return "uv"


UV_EXECUTABLE = _find_uv()


class ProcessLike(Protocol):
    """The slice of `subprocess.Popen` the trigger actually uses.

    The tests hand over a fake child process; naming the slice here keeps
    the attribute typed for the checkers without buying the whole Popen
    surface into the contract.
    """

    pid: int
    returncode: int | None

    def poll(self) -> int | None: ...

    def wait(self, timeout: float | None = None) -> int | None: ...

# How many lines of the log of the run are returned by `/health`.
LOG_TAIL_LINES = 20


class RunTrigger:
    """The run of the pipeline, started from the server and waited for."""

    def __init__(self, log_path=None, lock_path=None):
        self.log_path = Path(log_path) if log_path is not None else None
        self.lock_path = (Path(lock_path) if lock_path is not None
                          else default_lock_path())
        self._lock = threading.Lock()
        self._process: ProcessLike | None = None
        # When the run started, and how it ended. They are what tells a
        # run that is over from a run that never began.
        self._started_at = None
        self._finished_at = None
        self._exit_code = None
        # The group of the run this server started, when it started one.
        self._pgid = None

    @property
    def running(self):
        """True while the run of the pipeline is going."""
        with self._lock:
            return self._process is not None and self._process.poll() is None

    def _log_path(self):
        """Where the log of the current run goes.

        The folder of the day the run happens on, not the folder of the day
        the server was started on: the server can stay alive across
        midnight.
        """
        if self.log_path is not None:
            return self.log_path
        return const.daily_results_dir() / "triggered_run.log"

    def _read_lock(self):
        """The lock of the run: the group, when it began, and its log.

        The file names the PROCESS GROUP of the run, not the pid of the
        `uv` process alone: `uv run` spawns the real python as a child,
        so killing or checking only the `uv` pid would miss a run whose
        python is still working. The group is what both share.

        The file is JSON, so a server that was restarted can tell the
        whole story of the run it inherited, not only that something is
        running.
        """
        if not self.lock_path.exists():
            return None
        try:
            data = json.loads(self.lock_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # A lock file that cannot be read is a lock file that cannot
            # be trusted: it is treated as absent.
            return None
        try:
            return {
                "pgid": int(data["pgid"]),
                "started_at": data.get("started_at"),
                "log_path": data.get("log_path"),
            }
        except (KeyError, TypeError, ValueError):
            return None

    def _write_lock(self, pgid, started_at, log_path):
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_path.write_text(json.dumps({
            "pgid": pgid,
            "started_at": started_at,
            "log_path": str(log_path),
        }), encoding="utf-8")

    def _clear_lock(self):
        """Remove the lock file, but only when it is ours and its run is dead.

        A lock of a run that is still going is not ours to remove: another
        server may be using it. A lock of a run that is gone is free.

        "Still going" is asked of the KERNEL, not of the memory of this
        server: a run that is unwinding after a stop is alive for a while
        (it waits for the simulations that are on the platform), and a
        lock removed during that time would let a second run start next
        to the first one.
        """
        with self._lock:
            pgid = self._pgid
        lock = self._read_lock()
        if lock is None:
            return
        if pgid is not None and lock["pgid"] != pgid:
            return
        if self._group_alive(lock["pgid"]):
            return
        try:
            self.lock_path.unlink()
        except OSError:
            pass

    def _group_alive(self, pgid):
        """Is there a live process in the group `pgid`?

        `os.killpg(pgid, 0)` asks the kernel without sending a signal: it
        raises ProcessLookupError when the group is empty and PermissionError
        when the group exists but belongs to another user. The second one
        still means "there is something running".
        """
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False
        return True

    def _recover_running(self):
        """The run that is going and that this server did not start.

        The server was restarted while a run was going: the child lives
        on (it was detached), but this process does not know it. The lock
        file names the group of that run, and the group is checked against
        the kernel.
        """
        lock = self._read_lock()
        if lock is None:
            return None
        if not self._group_alive(lock["pgid"]):
            return None
        return lock

    def start(self, overrides=None):
        """Start the run. False when a run is already going.

        `overrides` are the knobs the trigger set. They travel to the run
        in the environment, as JSON: the run reads them once, at its
        start, and they keep the shape they were written with.

        A run that cannot be SPAWNED raises: the spawn is the one step
        that can fail for a reason that is not "a run is already going"
        (the binary is missing, the PATH is wrong, the disk is full). It
        is raised instead of returned, because the caller has to tell the
        operator about it — a trigger that fails silently is a trigger
        the operator waits for hours.
        """
        with self._lock:
            if self._process is not None and self._process.poll() is None:
                return False
            if self._recover_running():
                return False
            log_path = self._log_path()
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log = log_path.open("ab")
            # BRAIN_NOTIFY=1: the run mails the persona link, so it goes on
            # without a terminal attached.
            env = dict(os.environ, BRAIN_NOTIFY="1")
            if overrides:
                env[RUN_OVERRIDES_ENV] = json.dumps(overrides)
            # The thread of the conversation goes with the run, so every mail
            # of the run is a reply of the same conversation. The file in
            # the state folder is the fallback for a run that was started
            # some other way.
            thread = read_mail_thread()
            if thread:
                env[MAIL_THREAD_ENV] = json.dumps(thread, ensure_ascii=False)
            try:
                self._process = subprocess.Popen(
                    [UV_EXECUTABLE, "run", "main.py"],
                    cwd=const.REPO_ROOT, env=env,
                    stdout=log, stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            except OSError as error:
                # The run could not be started at all: the binary is
                # missing, the PATH is wrong, the disk is full. The
                # message goes into the log of the run — it is the only
                # place the operator can look — and the error is raised
                # to the caller, which tells the operator by mail.
                log.write(f"\n[run] could not start: {error}\n".encode())
                log.flush()
                raise
            # The group of the child is the group of the run: `uv run`
            # spawns the real python inside it, so the whole run is one
            # group and one lock.
            self._pgid = os.getpgid(self._process.pid)
            self._started_at = datetime.now(const.TZ).isoformat(timespec="seconds")
            self._write_lock(self._pgid, self._started_at, log_path)
            # A new run is a new mail thread: the "verify" cap starts over.
            VERIFY_COUNT_FILE.unlink(missing_ok=True)
            self._finished_at = None
            self._exit_code = None
            return True

    def status(self):
        """What the server knows about the run: the truth, not a guess.

        The three states are `idle` (no run yet), `running` (a run is
        going) and `finished` (a run was here and ended). The exit code
        says whether it ended well.

        `poll()` returns None while the process lives and the exit code
        when it is gone, so it is compared against None and never used as
        a truth value: an exit code of 0 is falsy.
        """
        with self._lock:
            process = self._process
            started_at = self._started_at
            finished_at = self._finished_at
            exit_code = self._exit_code
            running = process is not None and process.poll() is None
            pid = process.pid if process is not None else None
            if process is not None and not running and exit_code is None:
                # The run ended: `poll()` has already reaped it.
                exit_code = process.returncode
                finished_at = datetime.now(const.TZ).isoformat(timespec="seconds")
                self._exit_code = exit_code
                self._finished_at = finished_at
        if not running:
            # A run this server did not start may still be going: the
            # server was restarted while it was working.
            recovered = self._recover_running()
            if recovered is not None:
                return {
                    "state": "running",
                    "pid": None,
                    "started_at": recovered["started_at"],
                    "finished_at": None,
                    "exit_code": None,
                    "log_path": recovered["log_path"],
                    "tail": self._tail(recovered["log_path"]),
                }
            # The run of this server is over and no other run took the
            # lock: the lock file is free again.
            self._clear_lock()
        state = "running" if running else (
            "finished" if started_at is not None else "idle")
        return {
            "state": state,
            "pid": pid,
            "started_at": started_at,
            "finished_at": finished_at,
            "exit_code": exit_code,
            "log_path": str(self._log_path()),
            "tail": self._tail(),
        }

    def _tail(self, log_path=None):
        """The last lines of the log of the run."""
        path = Path(log_path) if log_path is not None else self._log_path()
        if not path.exists():
            return []
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        return lines[-LOG_TAIL_LINES:]

    def stop(self):
        """Stop the run that is going, if there is one.

        The signal goes to the GROUP, not to the `uv` process: `uv run`
        spawns the real python as a child, and killing only the `uv` would
        leave the pipeline running.

        The signal is SIGTERM and nothing else. The run catches it, stops
        generating expressions, waits for the simulations that are already
        on the platform and then mails the summary with the CSVs. A
        SIGKILL would throw that away — the run would die with the CSVs
        of the run still unwritten, which is exactly what the operator
        asked for when he stopped it.
        """
        with self._lock:
            process = self._process
        pgid = None
        if process is not None and process.poll() is None:
            pgid = os.getpgid(process.pid)
        else:
            # A run this server did not start: the lock file names its
            # group.
            recovered = self._recover_running()
            if recovered is None:
                return False
            pgid = recovered["pgid"]
        try:
            os.killpg(pgid, 15)
        except (ProcessLookupError, PermissionError, OSError):
            return False
        # The lock stays while the group lives: the run is unwinding, and
        # a run that starts now would run next to it.
        return True

    def verify(self):
        """Ask the run that is going for a session renewal now.

        The signal is SIGUSR1 and it goes to the process of the run that
        installed the handler (the main process), NOT to the group: the
        worker processes have the default action of SIGUSR1, which is to
        die, and a group signal would kill them in the middle of a
        simulation.

        The budget of the day is checked first: the renewal spends one
        login, and a run that has none left would only open an inquiry the
        platform refuses. The check reads the log the run writes, so it is
        the last count the server can see, not a live one.

        The asks are capped per run (one run is one mail thread): at most
        `const.MAX_VERIFY_ASKS` of them, counted in `VERIFY_COUNT_FILE`.
        The file is reset when a run starts, so the cap belongs to the
        thread and not to the server.

        False when no run is going, when the day has no login left, or
        when this thread already spent its asks.
        """
        if LoginCounter().remaining() <= 0:
            return False
        asks = self._read_verify_asks()
        if asks >= const.MAX_VERIFY_ASKS:
            return False
        with self._lock:
            process = self._process
        pgid = None
        if process is not None and process.poll() is None:
            pgid = os.getpgid(process.pid)
        else:
            recovered = self._recover_running()
            if recovered is None:
                return False
            pgid = recovered["pgid"]
        try:
            # The leader of the group is the process the server spawned
            # (`uv`), and the python of the run is its child. The handler
            # is in the main process, so the signal goes to the leader
            # only: sending it to the group would reach the workers too.
            os.kill(process.pid if process is not None else pgid, signal.SIGUSR1)
        except (ProcessLookupError, PermissionError, OSError):
            return False
        self._write_verify_asks(asks + 1)
        return True

    def _read_verify_asks(self):
        """How many "verify" mails this run already spent."""
        try:
            return int(json.loads(VERIFY_COUNT_FILE.read_text())["asks"])
        except (OSError, ValueError, KeyError, TypeError):
            return 0

    def _write_verify_asks(self, asks):
        """Remember the asks of this run. A new run removes the file."""
        try:
            VERIFY_COUNT_FILE.parent.mkdir(parents=True, exist_ok=True)
            VERIFY_COUNT_FILE.write_text(json.dumps({"asks": asks}))
        except OSError:
            # The count is a guard, not a result: a run that cannot write it
            # keeps going, and the worst case is one ask more than the cap.
            pass
