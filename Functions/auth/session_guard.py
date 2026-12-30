"""One BRAIN session for the whole run, re-logged in exactly once."""

import threading

import requests

from Functions import constants as const


class SessionGuard:
    """One BRAIN session, re-logged in exactly once when it dies.

    A BRAIN session lives about four hours, so a long run can meet a dead
    session halfway. The rule is: re-login once (persona included), and if
    the persona cannot be verified, stop the whole program — the platform
    only allows 25 logins per day, so spamming is not an option.

    - `relogin_used` makes sure there is at most one re-login per run. The
      second 401 stops the run instead of logging in again.
    - The lock makes sure that when all three slots meet a 401 at the same
      moment, only one of them logs in; the other two wait.
    - `dead` tells the other slots to stop.

    `just_refreshed` separates two things `relogin_used` merges together: a
    refresh that succeeded (so a following 401 means the token was revoked,
    which cannot be recovered) and a refresh that failed.
    """

    def __init__(self, login, session):
        self.login = login
        self.session = session
        self.relogin_used = False
        self.refresh_count = 0        # successful re-logins
        self.just_refreshed = False   # session was just replaced
        self.dead = False
        # The persona could not be verified: the re-login produced no
        # session. The run has to stop — the platform allows 25 logins a
        # day, so there is no second try.
        self.persona_failed = False
        # The 401s seen so far, and the ones that survived a refresh. The
        # stress test watches them: a 401 that ends the run is the one
        # number the reader has to see, because it means the token was
        # revoked and the run had to stop.
        self.count_401 = 0
        self.count_401_after_refresh = 0
        # Called with one line of text when a re-login happens, so the
        # dispatcher can write it into the trace. None means nobody listens.
        self.refresh_listener = None
        # An Event instead of a Condition: it avoids the deadlock of a
        # missed notify (see `refresh`).
        self._refresh_done = threading.Event()
        # A reentrant lock: `_fail_refresh` sets the flags of the guard
        # while the lock is already held by the refresh that failed.
        self._lock = threading.RLock()

    def refresh(self, observed_count=0):
        """Re-login once after a 401. Returns True when there IS a new session.

        `login.get_session()` is used, not `start_session()`: get_session()
        respects RELOGIN_THRESHOLD_SECONDS, so while the token is still alive
        it only returns the cache — no login is spent.

        The three slots can meet a 401 at the same time. Only the first one
        logs in; the other two find `relogin_used = True` and must WAIT for
        the new session instead of concluding the run is dead — that is why
        they wait on `_refresh_done`.

        An Event is used rather than a Condition: `Condition.notify_all()`
        called before the second slot gets to `wait()` would leave that slot
        waiting forever. The Event keeps its "set" state, so there is no
        window where the notification is missed.

        `observed_count` is the value of `refresh_count` BEFORE the request
        that answered 401. It is what decides whether a new session appeared
        in the meantime: `refresh_count > observed_count` means "yes, the
        session was replaced after the request was sent".

        It cannot be read inside this function: a slot that reaches the 401
        AFTER another slot already finished the refresh would read the new
        count, conclude that nothing changed, and stop the run even though
        the session is alive again. That is why the caller passes the count
        it observed before sending the request.

        The comparison is on `refresh_count` and not on a boolean: with a
        boolean, the slot that meets the second 401 (after another slot
        already refreshed successfully) would see `refreshed == True`, return
        True and retry with the DEAD session — 401 again, forever.
        `refresh_count` counts successful refreshes, so only an increase means
        there really is a new session.

        `login.get_session()` runs OUTSIDE the lock because it can block up
        to PERSONA_TIMEOUT_SECONDS (240 s) waiting for the persona. Holding
        the lock that long would block the other two slots as well.
        """
        with self._lock:
            already_refreshing = self.relogin_used
            if not already_refreshing:
                self.relogin_used = True

        if already_refreshing:
            # Another slot is waiting for the persona. Wait for it and use
            # the new session.
            self._refresh_done.wait()
            if self.refresh_count > observed_count:
                return True
            # No new session appeared after the request that answered 401:
            # the token was revoked. The run cannot continue, and the flag
            # has to be set here — the caller of `refresh` may be the poller,
            # which does not look at the status code.
            self.dead = True
            return False

        new_session = None
        try:
            new_session = self.login.get_session()
        finally:
            # The event is always set, even when the login raised, so the two
            # other slots do not wait forever.
            with self._lock:
                if new_session is None:
                    # The persona could not be verified within
                    # PERSONA_TIMEOUT_SECONDS.
                    self.dead = True
                    self.persona_failed = True
                else:
                    self.session = new_session
                    self.refresh_count += 1
                    # Signal to the dispatcher: the session was just replaced.
                    self.just_refreshed = True
            self._refresh_done.set()
            self._notify_refresh(new_session is not None)
        return not self.dead

    def _notify_refresh(self, ok):
        """Tell the dispatcher that a re-login happened, and how it ended.

        The dispatcher is the only place that can write the event into the
        trace, and the re-login is the one event of the run that a reader
        has to see: it is the moment the session was replaced, or the moment
        the persona could not be verified and the run has to stop.
        """
        listener = getattr(self, "refresh_listener", None)
        if listener is None:
            return
        if ok:
            listener(f"       [401] session expired — re-login succeeded "
                     f"(refresh #{self.refresh_count}), persona verified")
        else:
            listener("       [401] session expired — re-login FAILED: persona "
                     "could not be verified, run stops")

    def request(self, method, path, **kwargs) -> requests.Response:
        """Call the API, re-logging in once on a 401.

        `path` is relative to the base URL, or an absolute URL — the progress
        URL of a simulation is absolute and does not depend on the session.

        Returns the response. When the re-login failed (persona not
        verified) `self.dead` is set and the 401 response is returned — the
        caller checks `guard.dead` to stop.

        Every request carries a timeout: without one a socket the platform
        never closes holds the slot for ever, and the run never finishes.
        The timeout is the socket-level bound of ONE request — the loops
        around it (the poll of a simulation, the measurement of an alpha)
        have their own, larger budgets.
        """
        url = path if path.startswith("http") else self.login.base_url + path
        kwargs.setdefault("timeout", const.SESSION_REQUEST_TIMEOUT_SECONDS)
        # The session and the count are taken together, under the lock: a
        # refresh that happens between the two reads would leave the count
        # describing a session that is not the one the request goes out with.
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
        if response.status_code == 401:
            # The second 401: the refresh did not help, so the token was
            # revoked. Nothing recovers from that inside this run — the run
            # stops instead of logging in again.
            with self._lock:
                self.count_401_after_refresh += 1
            self.dead = True
        return response
