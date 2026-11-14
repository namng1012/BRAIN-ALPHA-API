"""The two threads that watch the session of a run."""

import threading
import time
from pathlib import Path

from Functions import constants as const


class PersonaWatcher(threading.Thread):
    """Mails the persona link as soon as the platform writes it.

    The link is written to `.brain/persona_url.txt` by the login, which
    then waits up to PERSONA_TIMEOUT_SECONDS for the browser to confirm
    it. A run that is detached from any terminal (nohup, systemd, cron)
    would leave nobody to click it, so the link is mailed instead.

    A link is only ever mailed once: the file is rewritten on every login,
    and a run that renews its session ten times must not send the same
    link ten times.
    """

    def __init__(self, path, mailer, interval=2.0, stats=None, tracker=None):
        super().__init__(daemon=True, name="PersonaWatcher")
        self.path = Path(path)
        self.mailer = mailer
        self.interval = interval
        self.stats = stats or (lambda: {})
        # The tracker keeps the last link it saw. The login deletes the file
        # once the persona is verified, so the file alone is not enough: a
        # confirmation faster than the poll would leave no link to mail.
        self.tracker = tracker
        self._sent = set()
        self._stop = threading.Event()

    def run(self):
        while not self._stop.is_set():
            url = self._read()
            if url and url not in self._sent:
                self._sent.add(url)
                self.mailer.send_persona(url, self.stats())
            self._stop.wait(self.interval)

    def _read(self):
        """The link of the persona, or an empty string when there is none."""
        try:
            url = self.path.read_text(encoding="utf-8").strip()
        except OSError:
            # The login writes the file and deletes it again: a moment
            # without it is normal, not an error.
            url = ""
        if not url and self.tracker is not None:
            url = self.tracker.persona_url
        return url

    def stop(self):
        self._stop.set()


class SessionWatchdog(threading.Thread):
    """Renews the session before it dies.

    The token lives four hours; a run can be longer. The stock guard only
    reacts to a 401, that is to say to a session that is already dead.
    The watchdog reads the time left on the token (a read-only
    GET /authentication, which costs no login) and renews the session
    while there is still time, so the run is never interrupted between two
    requests by a session that quietly expired.

    A renewal that fails does NOT stop the run: the old session is kept,
    the failure is counted, and the next attempt waits for the cooldown.
    After PROACTIVE_MAX_FAILURES renewals in a row the watchdog stops
    renewing — the run goes on with the session it has.
    """

    def __init__(self, login, run_state=None, interval=120,
                 threshold=const.RELOGIN_THRESHOLD_SECONDS, cooldown=1800,
                 max_failures=3):
        super().__init__(daemon=True, name="SessionWatchdog")
        self.login = login
        self.run_state = run_state
        self.interval = interval
        self.threshold = threshold
        self.cooldown = cooldown
        self.max_failures = max_failures
        self.renewals = 0
        self.failures = 0
        self._disabled = False
        self._last_attempt = None
        self._stop = threading.Event()

    def run(self):
        while not self._stop.is_set():
            self._stop.wait(self.interval)
            if self._stop.is_set():
                break
            if self._disabled:
                continue
            self._tick()

    def _tick(self):
        """One look at the session: renew it if it is about to die."""
        if self._disabled:
            return
        session = getattr(self.login, "session", None)
        if session is None:
            return
        expiry = self.login.check_login(session)
        if expiry <= 0 or expiry >= self.threshold:
            # No token, or a token with plenty of life left.
            return
        now = time.monotonic()
        if self._last_attempt is not None and now - self._last_attempt < self.cooldown:
            return
        self._last_attempt = now
        # `fatal=False`: a persona that was not verified in this branch does
        # not stop the run — the session of the run is still alive. The
        # renewal is tried again after the cooldown.
        new_session = self.login.force_login(fatal=False)
        if new_session is None:
            # The persona was not verified: keep the session we have and try
            # again after the cooldown.
            self.failures += 1
            if self.failures >= self.max_failures:
                self._disabled = True
            return
        self.failures = 0
        self.renewals += 1
        guard = getattr(self.run_state, "guard", None) if self.run_state else None
        if guard is not None and hasattr(guard, "adopt_session"):
            guard.adopt_session(new_session)

    def stop(self):
        self._stop.set()
