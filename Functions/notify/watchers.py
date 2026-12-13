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

    The link is mailed ONCE and never reminded about. The link lives four
    minutes: a reminder about it would arrive while the link is still
    open, but the reminder cannot outlive the link either, so a renewal
    that the operator missed is dealt with by the NEXT renewal, not by a
    second mail about the same link. Measured on the mailbox
    (2026-12-07): one renewal produced nine mails — the link, two
    reminders of it, the link of the next step, two more reminders, and
    the two links of the 401 branch.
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
    """Renews the session before it dies, at two fixed moments.

    The token lives four hours; a run can be longer. The stock guard only
    reacts to a 401, that is to say to a session that is already dead.
    The watchdog reads the time left on the token (a read-only
    GET /authentication, which costs no login) and renews the session
    while there is still time, so the run is never interrupted between two
    requests by a session that quietly expired.

    The renewal happens at TWO moments, measured backwards from the death
    of the token: SESSION_RENEW_FIRST_SECONDS (half an hour) and
    SESSION_RENEW_SECOND_SECONDS (five minutes). Each moment asks the
    platform for a FRESH persona link and mails it, once per token.

    The two moments are ABSOLUTE, not steps of a ladder: the second one is
    "five minutes left", whatever the first one did. The urgent moment
    wins when the token has already passed it — a token with four minutes
    left must not be sent a half-hour mail, whose link would die long
    before the token does.

    The second link is a NEW link, not the first one again: a persona link
    lives PERSONA_TIMEOUT_SECONDS and the platform cannot tell a dead link
    from one that was not clicked (Docs/system/Login.md §4.1). The link of
    the first moment is therefore dead by the time the second moment
    arrives, and a mail about it would send the operator to a page that
    refuses him.

    A renewal that fails does NOT stop the run: the old session is kept,
    the failure is counted, and the watchdog waits for the next moment.
    The watchdog is NEVER disabled by a failure. The session of the run is
    still alive after a failed renewal, so stopping the run over a persona
    click that did not arrive in time would throw away hours of
    simulation for nothing.
    """

    def __init__(self, login, run_state=None, interval=None):
        super().__init__(daemon=True, name="SessionWatchdog")
        self.login = login
        self.run_state = run_state
        # The interval is read at call time, not frozen in the signature: a
        # default argument is evaluated ONCE, when the module is imported,
        # so a constant that is changed afterwards would not be seen.
        self.interval = (interval if interval is not None
                         else const.SESSION_RENEW_POLL_SECONDS)
        self.renewals = 0
        self.failures = 0
        self._disabled = False
        # The moments that already asked for a link, for the token of the
        # run. A token that was renewed starts them over.
        self._asked = set()
        # The token the moments belong to.
        self._token = None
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
        """One look at the session: renew it, if a moment is due."""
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
        if session is not self._token:
            # A new token: the two moments start over. The session of a
            # run that was renewed has its whole life ahead of it.
            self._token = session
            self._asked = set()
        expiry = self.login.check_login(session)
        if expiry <= 0:
            # The token is already dead. That is the branch of the 401, not
            # this one: a link created now would die after the token.
            return
        moment = self._due(expiry)
        if moment is None and not self._verify_asked():
            return
        if moment is not None:
            self._asked.add(moment)
        # `fatal=False`: a persona that was not verified in this branch does
        # not stop the run by itself — the session of the run is still
        # alive, so a failed renewal is not the end of the run.
        #
        # It blocks for up to PERSONA_TIMEOUT_SECONDS, waiting for the
        # operator to confirm the persona. That wait is in THIS thread, and
        # it is on purpose: the thread is the watchdog's own, it is a daemon
        # thread of the run.
        new_session = self.login.force_login(fatal=False)
        if new_session is None:
            # The persona was not verified in time. The run goes on with the
            # session it has, and the next moment is the next chance.
            self.failures += 1
            return
        self.failures = 0
        self.renewals += 1
        self._token = new_session
        self._asked = set()
        guard = getattr(self.run_state, "guard", None) if self.run_state else None
        if guard is not None and hasattr(guard, "adopt_session"):
            guard.adopt_session(new_session)

    def _verify_asked(self):
        """Did the operator ask, by mail, for a renewal now?

        The ask comes through `RunState`, which is the object the signal
        handler of the run writes to: the handler is installed in the main
        thread, the renewal happens here, and the state is what the two
        share. The ask is CONSUMED, so a second tick does not renew twice.
        """
        if self.run_state is None:
            return False
        take = getattr(self.run_state, "take_verify", None)
        return bool(take()) if take is not None else False

    def _due(self, expiry):
        """The moment that is due for the token, or None.

        The urgent moment wins: a token that has already passed the second
        moment must not be sent the half-hour one — that mail would carry
        a link that dies long before the token does, and it would spend a
        login of the day for nothing.
        """
        if expiry <= const.SESSION_RENEW_SECOND_SECONDS:
            if const.SESSION_RENEW_SECOND_SECONDS not in self._asked:
                return const.SESSION_RENEW_SECOND_SECONDS
            return None
        if (expiry <= const.SESSION_RENEW_FIRST_SECONDS
                and const.SESSION_RENEW_FIRST_SECONDS not in self._asked):
            return const.SESSION_RENEW_FIRST_SECONDS
        return None

    def stop(self):
        self._stop.set()
