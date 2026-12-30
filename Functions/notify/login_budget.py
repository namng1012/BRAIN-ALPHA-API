"""The login of the run: the budget, the persona timeout, the session guard."""

import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from Functions import constants as const
from Functions.auth.session_guard import SessionGuard


class LoginTracker:
    """The login of the run, with the budget and the persona timeout enforced.

    It WRAPS a BrainLogin instead of extending it, and that is not a
    style choice. `main.BrainLogin` is the seam the tests replace: a
    subclass freezes the class it was defined with, so the stand-in the
    test installs would be ignored and the run would talk to the real
    platform. Composition keeps the seam: the wrapper is built around
    whatever `main.BrainLogin()` returned.

    The wrapper owns the two things the stock login does not have: the
    count of the logins spent today, and the reaction to a persona that
    was not verified in time.
    """

    def __init__(self, base, counter, run_state=None, max_persona_attempts=1):
        self.base = base
        self.counter = counter
        self.run_state = run_state
        self.max_persona_attempts = max_persona_attempts
        self.persona_failed = False
        # True when a persona link was asked for and the operator did NOT
        # confirm it in time. The operator has already been asked about
        # THIS session, so a 401 after that must NOT open a second
        # inquiry: the run stops with the session it has.
        #
        # Measured on the mailbox (2026-12-07): a session that died produced
        # four mails and four logins in thirteen minutes — the two proactive
        # moments, then two more from the 401 branch, because the guard
        # reset its "a refresh is running" flag and the next 401 opened a
        # fresh inquiry.
        self.persona_missed = False
        self.session = None
        # True when the session of the run was ALREADY alive and was
        # reused: the run needs no persona, and the operator is told how
        # much run time the session still guarantees.
        self.reused_session = False
        self.session_expiry = 0
        # True while a login of the platform is being spent. `get_session`
        # reads it to tell a NEW session from a REUSED one.
        self._login_spent = False
        # The persona link of the run BEFORE this one is still on disk when
        # that run ended without a verification: the login deletes the file
        # only when the persona is confirmed. The watcher would read that
        # dead link and mail it as if it were the link of this run — a
        # link that cannot be opened, and a login spent for nothing. The
        # file belongs to the run that wrote it, so it goes before the
        # watcher starts looking.
        self.base.persona_url_path.unlink(missing_ok=True)
        # The last persona link the platform asked for. The login deletes
        # the file once the persona is verified, so the link is kept here:
        # a watcher that reads the file alone would miss a link that was
        # confirmed faster than its poll.
        self.persona_url = ""
        # The lock that keeps ONE login at a time, and the condition the
        # callers of a login that is already running wait on.
        self._login_lock = threading.Lock()
        self._login_cond = threading.Condition(self._login_lock)
        self._login_in_flight = False
        # The session the login that is running right now produced. A
        # waiter takes it; a waiter whose login failed gets None.
        self._login_session = None
        self._base_start_session = base.start_session
        # The override sits on the INSTANCE, so `base.get_session()` — which
        # calls `self.start_session(...)` — goes through the counter.
        base.start_session = self._tracked_start_session

    def __getattr__(self, name):
        # Only reached for what the wrapper does not define itself. The
        # session helpers of the stock login are forwarded as they are.
        # `start_session` is NOT forwarded: it is the wrapper's own hook,
        # and forwarding it would let a caller bypass the counter.
        if name.startswith("__") or name == "start_session":
            raise AttributeError(name)
        base = self.__dict__.get("base")
        if base is None:
            raise AttributeError(name)
        return getattr(base, name)

    def _halt(self, reason):
        if self.run_state is not None:
            self.run_state.halt(reason)

    def _remember_persona_url(self):
        """Keep the persona link the platform just wrote to the file.

        The file is deleted by the login once the persona is verified, so a
        watcher that only reads the file can miss the link when the
        confirmation is faster than its poll.
        """
        try:
            url = self.base.persona_url_path.read_text(encoding="utf-8").strip()
        except OSError:
            return
        if url:
            self.persona_url = url

    def awaits_confirmation(self, url):
        """Is this persona link still waiting for the operator to click it?

        The answer comes from the login, not from the file: the login is
        the only one that polls the inquiry, so it is the only one that
        knows the link is still open for a click. The link is over when
        the browser confirmed it (the inquiry answers 201) and when the
        inquiry timed out — in both cases there is nothing left to click,
        and a reminder about it is a mail the operator does not need.

        A login that does not keep track of its inquiry cannot say: the
        answer is then "yes, it is waiting", because a mail the operator
        did not need is a smaller harm than a link he never got.
        """
        pending = getattr(self.base, "pending_inquiry", None)
        if pending is None:
            return True
        return pending == url

    def _tracked_start_session(self, email, password, fatal=True):
        """The one place a real POST /authentication is allowed to happen.

        The budget is checked first: a run that has no login left stops
        instead of asking the platform for a 26th one of the day. The
        counter is written before the call, because the call is the login
        whether it succeeds or not.

        `fatal` says what a persona that was not verified means. In the 401
        branch of the run it means the run cannot go on: there is no second
        try, because the platform allows 25 logins a day. In the proactive
        renewal it does not: the session of the run is still alive, the
        renewal is tried again after the cooldown.

        A persona that was asked for and NOT confirmed is remembered in
        `persona_missed`. The operator has already been asked about this
        session, so the 401 branch must not open a second inquiry for it
        (see `BudgetedSessionGuard.refresh`).

        Only ONE login runs at a time. The platform answers one inquiry at
        a time, and the watchdog of the session may ask for a renewal in
        the middle of the refresh of a 401 — two inquiries, two persona
        links, two logins of the day spent, and the operator asked to
        click one of them while the run was already dead. The lock makes
        the second caller WAIT for the first one, and it reuses the session
        the first one produced instead of asking the platform again.

        A waiter does NOT ask the platform a second time when the login it
        waited for failed: it takes the failure. A second inquiry is a
        second link, a second mail and a second login of the day, and the
        measured cost of that pattern was four logins in thirteen minutes
        (mailbox of 2026-12-07). The caller that wants another chance has
        its own moment to ask for one.
        """
        with self._login_lock:
            if self._login_in_flight:
                # A login is already running. Its session is the one of the
                # run: the caller waits for it and takes it.
                self._login_cond.wait(timeout=const.PERSONA_TIMEOUT_SECONDS
                                      + const.SESSION_CHECK_TIMEOUT_SECONDS)
                produced = self._login_session
                if produced is not None:
                    return produced
                # The login that was running failed. The caller does NOT
                # start one of its own: the failure is the answer, and the
                # next moment of the schedule is the next chance.
                return None
            self._login_in_flight = True
            self._login_session = None
        try:
            for _ in range(self.max_persona_attempts):
                if self.counter.remaining() <= 0:
                    self._halt("login_cap")
                    return None
                self.counter.record()
                self._login_spent = True
                session = self._base_start_session(email, password)
                # The login writes the persona link into the file and waits for
                # the confirmation. The link is read after the call, because
                # that is when the file holds it.
                self._remember_persona_url()
                if session is not None:
                    self.session = session
                    with self._login_lock:
                        self._login_session = session
                    # A login that worked CLEARS the persona failure: the
                    # flag said "the persona could not be verified", and the
                    # persona of THIS run was verified. Leaving the flag set
                    # made the run die with a message about a persona that
                    # had just succeeded (measured 2026-12-07: the run
                    # stopped at the line "re-login succeeded (refresh #1)"
                    # and then said the persona had failed).
                    self.persona_failed = False
                    self.persona_missed = False
                    return session
            # The persona was not verified in time. There is no second try:
            # the platform allows 25 logins a day and a wrong link would only
            # waste another one.
            #
            # The miss is remembered even when it is NOT fatal: the operator
            # was asked to confirm a link and did not, so a 401 later on
            # must not ask again (see `persona_missed`).
            #
            # Only a login that really opened an inquiry counts as a miss.
            # A login the platform refused for another reason (wrong
            # credentials, rate limit) never asked the operator anything.
            if getattr(self.base, "persona_asked", False):
                self.persona_missed = True
            if fatal:
                self.persona_failed = True
                self._halt("persona_timeout")
            return None
        finally:
            with self._login_lock:
                self._login_in_flight = False
                self._login_cond.notify_all()

    def get_session(self):
        """The session of the run: the cached one when it is alive, else a new login.

        The wrapper knows whether the session it got is an OLD one or a
        NEW one, and the run tells the operator: a session that was
        already alive needs no persona, and the operator is told how much
        run time it still guarantees.
        """
        self._login_spent = False
        session = self.base.get_session()
        self.session = session
        if session is not None and not self._login_spent:
            # No login was spent: `base.get_session()` handed back the
            # session that was already cached. The flag is the witness —
            # `start_session` (the only path that spends a login) goes
            # through `_tracked_start_session`, which raises the flag.
            self.reused_session = True
            self.session_expiry = self.base.check_login(session)
        return session

    def force_login(self, fatal=True):
        """A new session, ignoring the cached one.

        A revoked token still looks alive to the clock, so get_session()
        would hand back the very session that just answered 401 and the
        run would 401 again. A forced login always asks the platform for a
        new token, and writes it to the cache so the next run can use it.
        """
        email, password = self.base.credentials()
        session = self._tracked_start_session(email, password, fatal=fatal)
        if session is None:
            return None
        self.base.save_session(session)
        self.base.persona_url_path.unlink(missing_ok=True)
        return session


class BudgetedSessionGuard(SessionGuard):
    """The session guard of a run that may re-login more than once.

    The stock guard allows exactly one re-login per run: `relogin_used` is
    set on the first 401 and never cleared, so the second 401 stops the
    run. A run that has to survive several renewals needs that ceiling
    lifted — the daily login budget takes its place.

    The race handling of the stock guard is kept: the three simulation slots
    can meet a 401 at the same moment and only one of them may log in.
    What changes is that the "a refresh is running" state is reset after
    every round, so the next 401 can start a new one. The reset is done
    with a generation counter, because an Event alone cannot say WHICH
    refresh a waiter is waiting for.
    """

    # How often a waiter wakes up to check whether the refresh it is
    # waiting for is over. The Condition wakes it first; the timeout is the
    # safety net for the window where the notification is missed.
    WAIT_POLL_SECONDS = 0.2

    # How many times ONE request may re-login before it is given up. One:
    # a second round is a second inquiry of the platform, a second mail to
    # the operator and a second login of the day, and the platform allows
    # 25 logins a day. Measured on the mailbox (2026-12-07): the 401
    # branch of a run produced three mails and three logins in thirteen
    # minutes, because every round asked for a fresh persona link.
    MAX_REFRESH_PER_REQUEST = 1

    def __init__(self, login, session, run_state=None):
        super().__init__(login, session)
        self.run_state = run_state
        self._refresh_gen = 0
        # The condition the waiters of a refresh use. It shares the lock of
        # the guard, so the state of the refresh is read and written under
        # the same lock.
        self._refresh_cond = threading.Condition(self._lock)

    def _fail_refresh(self):
        """The refresh failed: the session is dead and the run has to stop.

        The run state is halted HERE, and not only in the guard: the guard
        is the one that knows, but the run state is what the generation
        and the dispatcher watch. Without it the run kept generating
        alphas with a dead session (measured 2026-12-07: the log showed
        the run stopping, then a dozen more "Persona verification failed"
        lines from the slots that were still working).
        """
        with self._lock:
            self.dead = True
            self.persona_failed = True
        if self.run_state is not None:
            self.run_state.halt("persona_timeout")

    def refresh(self, observed_count=0):
        """Re-login after a 401, as often as the budget allows.

        `observed_count` is the refresh count before the request that
        answered 401, exactly as in the stock guard: a count that grew
        since then means the session was already replaced, and the new
        one is used instead of logging in again. A caller that wants a
        new session passes the count it saw, so that the comparison
        below is against the count of the round it is waiting for.

        Two gates stand in front of the inquiry of the platform:

        - The guard is dead: the run was halted, or a refresh already
          failed. No new session is asked for, and no login of the day is
          spent for a run that produces nothing any more.
        - A persona was already asked for and NOT confirmed: the operator
          has already been asked about THIS session, so the 401 does not
          open a second inquiry. The run stops with the session it has
          (measured on the mailbox, 2026-12-07: four mails and four
          logins in thirteen minutes, because every 401 asked for a fresh
          link).
        """
        with self._lock:
            if self.dead:
                # The run is over. A new session would cost a login of the
                # day and a persona click for a run that produces nothing
                # any more.
                return False
            if self.refresh_count > observed_count:
                # The session was replaced after the request went out.
                return True
            if getattr(self.login, "persona_missed", False):
                # The operator was asked to confirm a persona for this
                # session and did not. No second inquiry: the run stops.
                self._fail_refresh()
                return False
            already_refreshing = self.relogin_used
            generation = self._refresh_gen
            if not already_refreshing:
                self.relogin_used = True

        if already_refreshing:
            # Another slot is waiting for the persona. Wait for that round
            # to end and take the session it produced.
            with self._refresh_cond:
                while self._refresh_gen <= generation:
                    self._refresh_cond.wait(timeout=self.WAIT_POLL_SECONDS)
                if self.refresh_count > observed_count:
                    return True
            # No new session appeared after the request that answered 401:
            # the persona could not be verified.
            self._fail_refresh()
            return False

        new_session = None
        try:
            # `fatal=False`: the guard decides what a failed persona means,
            # and it decides it below — the run is marked dead, but the
            # tracker must not halt the whole run state on its own, because
            # the tracker is shared with the watchdog of the session. The
            # watchdog's renewal uses the same call with `fatal=False`, and
            # the two must not fight over the same flag.
            new_session = self.login.force_login(fatal=False)
        finally:
            with self._lock:
                if new_session is None:
                    self._fail_refresh()
                else:
                    self.session = new_session
                    self.refresh_count += 1
                    self.just_refreshed = True
                    # A refresh that worked CLEARS the death. The run was
                    # marked dead by the failed attempt of a slot that ran
                    # at the same moment, and the session IS alive now — a
                    # run that stops with a fresh token in its hand throws
                    # away everything it has measured (measured 2026-12-07:
                    # the log said "re-login succeeded (refresh #1)" and the
                    # run stopped anyway).
                    self.dead = False
                    self.persona_failed = False
                # The ceiling is lifted: the next 401 may start a new
                # round, bounded by the budget of the day.
                self.relogin_used = False
                self._refresh_gen += 1
                self._refresh_cond.notify_all()
                # The signal of the stock guard is one-shot, so it is
                # cleared here: the round it belonged to is over.
                self._refresh_done.clear()
            self._notify_refresh(new_session is not None)
        return not self.dead

    def request(self, method, path, **kwargs):
        """Call the API, re-logging in once on a 401.

        The stock guard re-logs in once and gives up when the request
        after the re-login is refused as well: that is the revoked token,
        which nothing recovers from. A session that is renewed can be
        refused again — the platform kills sessions — so the request is
        tried again after the round, up to MAX_REFRESH_PER_REQUEST rounds.
        """
        url = path if path.startswith("http") else self.login.base_url + path
        response: Any = None
        for _ in range(self.MAX_REFRESH_PER_REQUEST):
            with self._lock:
                observed = self.refresh_count
                session = self.session
            response = session.request(method, url, **kwargs)
            if response.status_code != 401:
                return response
            with self._lock:
                self.count_401 += 1
            if not self.refresh(observed):
                return response
            with self._lock:
                session = self.session
            response = session.request(method, url, **kwargs)
            if response.status_code != 401:
                return response
            with self._lock:
                self.count_401_after_refresh += 1
        # The session is refused after every round: the run cannot go on.
        self.dead = True
        if self.run_state is not None:
            self.run_state.halt("session_dead")
        return response

    def adopt_session(self, session):
        """Take over a session the watchdog obtained on its own.

        The watchdog renews the session before it dies, without a 401
        telling it to. The simulation slots are using the guard's session,
        so it has to be the new one.
        """
        with self._lock:
            self.session = session
            self.refresh_count += 1
            self.just_refreshed = True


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
        today = datetime.now(UTC).date()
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
            if stamp.astimezone(UTC).date() == today:
                count += 1
        return count

    def remaining(self):
        """How many logins of the day are still available."""
        return max(0, self.limit - self.used())
