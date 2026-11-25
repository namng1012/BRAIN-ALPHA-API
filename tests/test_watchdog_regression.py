"""Reproduce the 2026-11-18 failure: one missed persona click must not kill the run.

The run of 2026-11-18 lasted 3h55m and died. The persona mail HAD been sent
(14:59:05, in the right thread). What killed the run was the watchdog giving
up after the FIRST missed click (11:14), setting `_disabled = True` and
halting the run with `persona_timeout`.

This test drives the watchdog the way the run drove it: a first renewal the
operator never confirms, then a second one that IS confirmed. The run must
survive the first, and the second must hand the new session to the guard.
"""
import threading
import time

import main
from Functions import constants as const
from Functions.notify.state import LoginCounter, RunState


class FlakyLogin:
    """A login whose first renewal is never confirmed, and whose second one is."""

    def __init__(self):
        self.base_url = "https://api.example.test"
        self.session = "SESSION"
        self.renewals = 0
        self.expiry = 400

    def check_login(self, session):
        return self.expiry

    def force_login(self, fatal=True):
        self.renewals += 1
        if self.renewals == 1:
            return None  # the operator missed the link
        # A renewed token has its whole life ahead of it, like the platform.
        self.expiry = 14400
        return "NEW-SESSION"


class FakeSession:
    def request(self, method, url, **kwargs):
        class R:
            status_code = 200
        return R()


def test_a_missed_persona_click_does_not_kill_the_run():
    """The run survives the first missed click and gets the second session."""
    login = FlakyLogin()
    state = RunState()
    guard = main.BudgetedSessionGuard(login, FakeSession())
    state.attach(guard=guard)
    watchdog = main.SessionWatchdog(login, run_state=state, interval=0.05)

    # The first renewal: the operator does not click the link in time.
    watchdog._tick()

    assert login.renewals == 1
    assert watchdog.failures == 1
    # THE FIX: the run is not stopped, and the watchdog is not disabled.
    assert state.halted is False, "a missed click must not stop the run"
    assert state.reason is None
    assert watchdog._disabled is False, "the watchdog must keep trying"

    # The second link of the ladder, one link-life later: the operator
    # clicks it this time.
    watchdog._step_started = time.monotonic() - const.PERSONA_TIMEOUT_SECONDS
    watchdog._tick()

    assert login.renewals == 2
    assert watchdog.renewals == 1
    assert watchdog.failures == 0
    # The submit slots get the new session.
    assert guard.session == "NEW-SESSION"
    assert state.halted is False


def test_the_run_goes_on_when_every_click_is_missed():
    """Many missed clicks in a row still do not stop the run."""
    class AlwaysFails(FlakyLogin):
        def force_login(self, fatal=True):
            self.renewals += 1
            return None

    login = AlwaysFails()
    state = RunState()
    watchdog = main.SessionWatchdog(login, run_state=state, interval=0.05)

    for _ in range(20):
        watchdog._tick()
        watchdog._step_started = time.monotonic() - const.PERSONA_TIMEOUT_SECONDS

    # The ladder has two links and no more: a third one would be created
    # after the token is dead.
    assert login.renewals == 2
    assert watchdog.failures == 2
    assert state.halted is False, "the run must go on with the session it has"
    assert watchdog._disabled is False


def test_the_clock_of_the_ladder_starts_when_the_link_is_created():
    """The second link is created when the FIRST one dies.

    The link of the platform is created at the BEGINNING of the renewal,
    and it dies PERSONA_TIMEOUT_SECONDS after THAT — not after the wait for
    the confirmation ended. A clock that started at the end of the wait
    would open the second link too late, and the operator would be left
    without a link for a while.
    """
    class SlowLogin(FlakyLogin):
        def __init__(self, wait):
            super().__init__()
            self.wait = wait

        def force_login(self, fatal=True):
            self.renewals += 1
            time.sleep(self.wait)
            return None

    login = SlowLogin(wait=0.5)
    watchdog = main.SessionWatchdog(login, interval=0.05)

    watchdog._tick()
    assert login.renewals == 1

    # The wait for the persona took 0.5s. The link of the platform was
    # created BEFORE it, so the ladder has already counted 0.5s of the
    # life of the link — the second link comes earlier than the end of
    # the wait plus a full link-life.
    elapsed = time.monotonic() - watchdog._step_started
    assert elapsed < const.PERSONA_TIMEOUT_SECONDS
    assert elapsed >= login.wait


def test_the_window_of_the_renewal_is_two_persona_links():
    """The renewal window is exactly two links, so the halves of it MEET.

    The first link covers the first half of the window and the second one
    the second half. The operator always holds a link that can still be
    opened, from the moment the window opens until the token dies.
    """
    from Functions import constants as const

    assert const.SESSION_RENEW_WINDOW_SECONDS == 2 * const.PERSONA_TIMEOUT_SECONDS
    assert const.SESSION_RENEW_WINDOW_SECONDS == 480


def test_the_ladder_leaves_a_token_with_plenty_of_life_alone():
    """A token outside the window is not renewed."""
    from Functions import constants as const

    class Expiring(FlakyLogin):
        def __init__(self, expiry):
            super().__init__()
            self.expiry = expiry

    # 30 minutes left: outside the window of the renewal.
    login = Expiring(1800)
    watchdog = main.SessionWatchdog(login, interval=0.05)
    watchdog._tick()

    assert login.renewals == 0

    # 90 minutes left: the ladder leaves it alone too.
    login2 = Expiring(5400)
    watchdog2 = main.SessionWatchdog(login2, interval=0.05)
    watchdog2._tick()

    assert login2.renewals == 0


def test_a_persona_link_that_is_refused_by_the_mail_server_is_tried_again(tmp_path, monkeypatch):
    """A mail server that was down must not cost the run its session."""
    from Functions import constants as const

    monkeypatch.setattr(const, "RESEND_INTERVAL_SECONDS", 0.05)

    class FlakyMailer:
        def __init__(self):
            self.sent = []
            self.refuse = True

        def send_persona(self, link, stats=None):
            if self.refuse:
                self.refuse = False
                return False
            self.sent.append(link)
            return True

    mailer = FlakyMailer()
    link_file = tmp_path / "persona_url.txt"
    link_file.write_text("https://brain.test/persona/1\n")

    watcher = main.PersonaWatcher(link_file, mailer, interval=0.05)
    watcher.start()
    try:
        deadline = time.monotonic() + 5
        while not mailer.sent and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        watcher.stop()
        watcher.join(timeout=5)

    assert mailer.sent == ["https://brain.test/persona/1"]
