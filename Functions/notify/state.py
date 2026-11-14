"""The state a run can be halted in, and the budget of the logins of the day."""

import threading
from datetime import datetime, timezone
from pathlib import Path

from Functions import constants as const


class RunState:
    """Why the run stopped, and the flag every thread of the run watches.

    Four things can end a run before it has its alphas: the daily login
    budget is spent ("login_cap"), the persona could not be verified
    ("persona_timeout"), the mail server is down ("smtp_down") and the
    session died and could not be renewed ("session_dead"). The first
    reason wins: it is the one that explains the rest.
    """

    def __init__(self):
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._reason = None
        # The three things a halt has to reach. They exist only once the
        # run has built them, so they are attached later.
        self.guard = None
        self.dispatcher = None
        self.stop_event = None

    def attach(self, guard=None, dispatcher=None, stop_event=None):
        """Give the state the parts of the run it has to be able to stop."""
        with self._lock:
            if guard is not None:
                self.guard = guard
            if dispatcher is not None:
                self.dispatcher = dispatcher
            if stop_event is not None:
                self.stop_event = stop_event

    def halt(self, reason):
        """Stop the run and remember why.

        The guard is marked dead, the dispatcher is told the session is
        gone and the stop event is set: the submit slots are waiting on
        that event, so without it they would wait for the full drain
        timeout.
        """
        with self._lock:
            if self._reason is None:
                self._reason = reason
            self._event.set()
            guard = self.guard
            dispatcher = self.dispatcher
            stop_event = self.stop_event
        if guard is not None:
            guard.dead = True
        if dispatcher is not None:
            dispatcher.session_dead = True
        if stop_event is not None:
            stop_event.set()

    @property
    def halted(self):
        return self._event.is_set()

    @property
    def reason(self):
        with self._lock:
            return self._reason


class LoginCounter:
    """How many logins of the day are left.

    The platform allows 25 logins a day and 5 per minute, and it counts
    the day in UTC ("try again tomorrow (UTC timezone)"), so the counter
    counts the UTC day too. Every real POST /authentication is one login,
    which is what the run spends when it renews a session.

    The log is a file, not a number in memory: the budget belongs to the
    day, not to the run, and two runs of the same day share it.
    """

    def __init__(self, path=None, limit=15):
        self.path = Path(path) if path is not None else const.STATE_DIR / "login_log.txt"
        self.limit = limit
        self._lock = threading.Lock()

    def record(self):
        """Count one login of today."""
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(const.TZ).isoformat(timespec="seconds")
            with self.path.open("a", encoding="utf-8") as f:
                f.write(f"{stamp}\n")

    def used(self):
        """How many logins of the current UTC day were spent."""
        today = datetime.now(timezone.utc).date()
        if not self.path.exists():
            return 0
        count = 0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                stamp = datetime.fromisoformat(line)
            except ValueError:
                # A line the counter cannot read is a line it cannot count;
                # it is skipped rather than allowed to break the count.
                continue
            if stamp.astimezone(timezone.utc).date() == today:
                count += 1
        return count

    def remaining(self):
        """How many logins of the day are still available."""
        return max(0, self.limit - self.used())
