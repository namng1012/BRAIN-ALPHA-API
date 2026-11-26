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

    The link is also REMINDED about, twice, while it is still alive: the
    same link is mailed again with the time that is left on it. A reminder
    costs no login — the inquiry is the one the platform already made and
    the login thread is still polling it — so it is the cheapest way to
    turn a missed click into a click.

    A reminder is only sent while the inquiry is STILL waiting for a
    click. The moment the browser confirms the persona, the link has
    done its work and there is nothing left to miss: the reminder would
    be a mail about a link the operator has already used, and a run that
    renews its session ten times would leave the mailbox full of them.
    The login is the only one that polls the inquiry, so it is the one
    that says whether the link is still waiting.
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
        # The reminders that were already sent for each link.
        self._reminded = {}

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
            elif url and url in self._sent:
                self._remind(url)
            self._stop.wait(self.interval)

    def _remind(self, url):
        """Mail the link again, with the time that is left on it.

        The reminders go out at the moments of PERSONA_REMIND_SECONDS,
        counted from the moment the link was first seen. Only a reminder
        that is due and not sent yet is sent, so a link is reminded at
        most once per moment.

        A reminder exists to turn a MISSED click into a click. Once the
        operator has confirmed the persona, there is no click left to
        miss: the link has done its work and the inquiry is over. The
        login knows that — it is the one that polls the inquiry — so the
        watcher asks it before it sends anything.
        """
        if self.tracker is not None and not self.tracker.awaits_confirmation(url):
            # The persona is already confirmed (or the inquiry is over):
            # nothing is waiting for a click any more.
            return
        seen = self._seen_at.get(url)
        if seen is None:
            return
        age = time.monotonic() - seen
        sent = self._reminded.setdefault(url, set())
        for moment in const.PERSONA_REMIND_SECONDS:
            if moment in sent or age < moment:
                continue
            remaining = int(const.PERSONA_TIMEOUT_SECONDS - age)
            if remaining <= 0:
                # The link is dead: a reminder would send the operator to a
                # page that refuses him.
                return
            if self.mailer.send_persona_reminder(url, remaining, self.stats()):
                sent.add(moment)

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
    """Renews the session before it dies, on a ladder of two persona links.

    The token lives four hours; a run can be longer. The stock guard only
    reacts to a 401, that is to say to a session that is already dead.
    The watchdog reads the time left on the token (a read-only
    GET /authentication, which costs no login) and renews the session
    while there is still time, so the run is never interrupted between two
    requests by a session that quietly expired.

    The renewal is a LADDER, not a threshold. The window it covers is
    SESSION_RENEW_WINDOW_SECONDS — twice the life of a persona link — and
    it is walked in two steps: the first link covers the first half of the
    window, the second one the second half. The two halves MEET: the
    operator always holds a link that can still be opened, from the moment
    the ladder starts until the token dies. A threshold cannot do that: it
    would have to be re-derived every time a link dies, and each
    derivation is a chance to create a link after the token is already
    dead.

    A renewal that fails does NOT stop the run: the old session is kept,
    the failure is counted, and the ladder moves on to the next link. The
    watchdog is NEVER disabled by a failure. The session of the run is
    still alive after a failed renewal, so stopping the run over a persona
    click that did not arrive in time would throw away hours of
    simulation for nothing.

    The renewal asks the platform for a FRESH persona link every time.
    The link of the previous step died with it — the platform keeps a
    link alive for PERSONA_TIMEOUT_SECONDS — so asking again is the only
    way to get a link the operator can still open, and it is what turns
    a missed click into a second chance instead of the end of the run.
    """

    def __init__(self, login, run_state=None, interval=None, window=None):
        super().__init__(daemon=True, name="SessionWatchdog")
        self.login = login
        self.run_state = run_state
        # The interval and the window are read at call time, not frozen in
        # the signature: a default argument is evaluated ONCE, when the
        # module is imported, so a constant that is changed afterwards
        # would not be seen.
        self.interval = (interval if interval is not None
                         else const.SESSION_RENEW_POLL_SECONDS)
        self.window = (window if window is not None
                       else const.SESSION_RENEW_WINDOW_SECONDS)
        self.renewals = 0
        self.failures = 0
        self._disabled = False
        # Which link of the ladder is alive: 0 = none yet, 1 = the first
        # one, 2 = the second one. The window is spent at 2.
        self._step = 0
        # When the link of the current step was created.
        self._step_started = None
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
        """One look at the session: walk the ladder one step, if it is time."""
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
        if expiry <= 0:
            # The token is already dead. That is the branch of the 401, not
            # this one: a link created now would die after the token.
            return
        if expiry >= self.window:
            # A token with plenty of life left: the ladder does not start.
            return
        now = time.monotonic()
        if self._step >= 2:
            # The window is spent: both links are used and both are dead.
            # The token is left to die, and the guard takes it from there.
            return
        if self._step_started is not None:
            # One link covers half the window: the second link is created
            # when the first one is about to die, so the two MEET and the
            # operator is never left without a link that can be opened.
            if now - self._step_started < const.PERSONA_TIMEOUT_SECONDS:
                return
        # `fatal=False`: a persona that was not verified in this branch does
        # not stop the run by itself — the session of the run is still
        # alive, so a failed renewal is not the end of the run.
        #
        # The renewal asks the platform for a FRESH persona link: the link of
        # the previous step died with it (the platform keeps a link alive
        # for PERSONA_TIMEOUT_SECONDS), so asking again is the only way to
        # get a link the operator can still open. It costs one login of the
        # day, and the daily budget is what bounds the run in the end.
        #
        # It blocks for up to PERSONA_TIMEOUT_SECONDS, waiting for the
        # operator to confirm the persona. That wait is in THIS thread, and
        # it is on purpose: the thread is the watchdog's own, it is a daemon
        # thread of the run.
        #
        # The clock of the ladder starts BEFORE the call: the platform
        # creates the inquiry at the beginning of it, and the link dies
        # PERSONA_TIMEOUT_SECONDS after THAT — not after the wait ended.
        started = time.monotonic()
        new_session = self.login.force_login(fatal=False)
        self._step += 1
        self._step_started = started
        if new_session is None:
            # The persona was not verified in time. The run goes on with the
            # session it has, and the ladder moves on to the next link.
            self.failures += 1
            return
        self.failures = 0
        self.renewals += 1
        # The session was renewed: the new token has its whole life ahead
        # of it, so the ladder starts over when the new token enters the
        # window. Counting this link against the new token would create the
        # next one far too early.
        self._step = 0
        self._step_started = None
        guard = getattr(self.run_state, "guard", None) if self.run_state else None
        if guard is not None and hasattr(guard, "adopt_session"):
            guard.adopt_session(new_session)

    def stop(self):
        self._stop.set()
