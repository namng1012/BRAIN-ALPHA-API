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

    A link that could NOT be mailed is tried again. The link of a persona
    lives for PERSONA_TIMEOUT_SECONDS and then it is dead: a mail server
    that was down for those four minutes would cost the run its session,
    because the operator never got a link that could be opened. So the
    link is marked as sent only when the server took it, and a link that
    was refused is tried again after RESEND_INTERVAL_SECONDS — long
    enough not to flood a server that is down, short enough to still be
    inside the life of the link.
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
        # The moment a refused link may be tried again. None means "not
        # waiting for anything".
        self._retry_at = None
        # The moment each link was first seen. A link that the platform has
        # expired cannot be opened any more, so mailing it wastes the
        # operator's time and hides the fact that a FRESH link is needed.
        self._seen_at = {}

    def run(self):
        while not self._stop.is_set():
            url = self._read()
            if url and url not in self._sent and self._may_send() and self._alive(url):
                if self.mailer.send_persona(url, self.stats()):
                    self._sent.add(url)
                    self._retry_at = None
                else:
                    # The server refused the mail. The link is not sent, and
                    # it is tried again after the pause.
                    self._retry_at = time.monotonic() + const.RESEND_INTERVAL_SECONDS
            self._stop.wait(self.interval)

    def _may_send(self):
        """Is the pause after a refused mail over?"""
        if self._retry_at is None:
            return True
        return time.monotonic() >= self._retry_at

    def _alive(self, url):
        """Is this link still one the operator can open?

        The platform keeps a persona link alive for PERSONA_TIMEOUT_SECONDS
        (measured 2026-11-11: the Persona page answers "Session expired"
        about four minutes after the inquiry was created). A link that is
        older than that is dead: mailing it would send the operator to a
        page that refuses him, and the run would wait for a confirmation
        that can never come.
        """
        now = time.monotonic()
        seen = self._seen_at.setdefault(url, now)
        return now - seen < const.PERSONA_TIMEOUT_SECONDS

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
    The watchdog is NEVER disabled by a failure — it goes back to sleep
    for the cooldown and tries again. The session of the run is still
    alive after a failed renewal, so stopping the run over a persona
    click that did not arrive in time would throw away hours of
    simulation for nothing.

    The renewal asks the platform for a FRESH persona link every time.
    The link of the previous attempt died with it — the platform keeps a
    link alive for PERSONA_TIMEOUT_SECONDS — so asking again is the only
    way to get a link the operator can still open, and it is what turns
    a missed click into a second chance instead of the end of the run.
    """

    def __init__(self, login, run_state=None, interval=120,
                 threshold=None, cooldown=1800):
        super().__init__(daemon=True, name="SessionWatchdog")
        self.login = login
        self.run_state = run_state
        self.interval = interval
        # The threshold is read at call time, not frozen in the signature:
        # a default argument is evaluated ONCE, when the module is imported,
        # so a constant that is changed afterwards would not be seen.
        self.threshold = (threshold if threshold is not None
                          else const.WATCHDOG_RENEW_THRESHOLD_SECONDS)
        self.cooldown = cooldown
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
        if self.run_state is not None and self.run_state.halted:
            # The run has already ended. A renewal now would spend a login of
            # the day and ask the operator for a persona click for a run that
            # produces nothing any more — the session of a run that is over
            # is nobody's business.
            self._disabled = True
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
        # `fatal=False`: a persona that was not verified in this branch does
        # not stop the run by itself — the session of the run is still
        # alive, so a failed renewal is not the end of the run.
        #
        # The renewal asks the platform for a FRESH persona link: the link of
        # the previous attempt died with it (the platform keeps a link alive
        # for PERSONA_TIMEOUT_SECONDS), so asking again is the only way to
        # get a link the operator can still open. It costs one login of the
        # day, and the daily budget is what bounds the run in the end.
        #
        # It blocks for up to PERSONA_TIMEOUT_SECONDS, waiting for the
        # operator to confirm the persona. That wait is in THIS thread, and
        # it is on purpose: the thread is the watchdog's own, it is a daemon
        # thread of the run, and the cooldown is measured from the moment
        # the wait ENDED — so the next attempt comes a full cooldown after
        # this one, not while it is still going.
        new_session = self.login.force_login(fatal=False)
        # The cooldown counts from the end of the wait above: the wait can
        # take PERSONA_TIMEOUT_SECONDS, and a cooldown measured from the
        # START of the attempt would be shorter than the cooldown says.
        self._last_attempt = time.monotonic()
        if new_session is None:
            # The persona was not verified in time. The run goes on with the
            # session it has, and the watchdog comes back after the cooldown
            # to ask for a new link.
            self.failures += 1
            return
        self.failures = 0
        self.renewals += 1
        guard = getattr(self.run_state, "guard", None) if self.run_state else None
        if guard is not None and hasattr(guard, "adopt_session"):
            guard.adopt_session(new_session)

    def stop(self):
        self._stop.set()
