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
from Functions.notify.state import LoginCounter, RunState


class FlakyLogin:
    """A login whose first renewal is never confirmed, and whose second one is."""

    def __init__(self):
        self.base_url = "https://api.example.test"
        self.session = "SESSION"
        self.renewals = 0
        self.expiry = 500

    def check_login(self, session):
        return self.expiry

    def force_login(self, fatal=True):
        self.renewals += 1
        if self.renewals == 1:
            return None  # the operator missed the link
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
    watchdog = main.SessionWatchdog(login, run_state=state, interval=0.05, cooldown=0)

    # The first renewal: the operator does not click the link in time.
    watchdog._tick()

    assert login.renewals == 1
    assert watchdog.failures == 1
    # THE FIX: the run is not stopped, and the watchdog is not disabled.
    assert state.halted is False, "a missed click must not stop the run"
    assert state.reason is None
    assert watchdog._disabled is False, "the watchdog must keep trying"

    # The second renewal, one cooldown later: the operator clicks the link.
    watchdog._tick()

    assert login.renewals == 2
    assert watchdog.renewals == 1
    assert watchdog.failures == 0
    # The submit slots get the new session.
    assert guard.session == "NEW-SESSION"
    assert state.halted is False


def test_the_watchdog_keeps_asking_for_the_rest_of_the_run():
    """Many missed clicks in a row still do not stop the run."""
    class AlwaysFails(FlakyLogin):
        def force_login(self, fatal=True):
            self.renewals += 1
            return None

    login = AlwaysFails()
    state = RunState()
    watchdog = main.SessionWatchdog(login, run_state=state, interval=0.05, cooldown=0)

    for _ in range(20):
        watchdog._tick()

    assert login.renewals == 20
    assert watchdog.failures == 20
    assert state.halted is False, "the run must go on with the session it has"
    assert watchdog._disabled is False


def test_the_cooldown_is_measured_from_the_end_of_the_persona_wait():
    """The cooldown starts when the wait for the persona ended.

    The renewal blocks for up to PERSONA_TIMEOUT_SECONDS while it waits for
    the operator. A cooldown measured from the START of the attempt would
    be shorter than the cooldown says: the wait would eat into it, and the
    next link would arrive earlier than the operator expects.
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
    watchdog = main.SessionWatchdog(login, interval=0.05, cooldown=1.0)

    watchdog._tick()
    assert login.renewals == 1

    # 1.25s after the attempt STARTED, 0.75s after it ended: the cooldown of
    # 1s has not passed yet when it is counted from the end of the wait.
    time.sleep(0.75)
    watchdog._tick()
    assert login.renewals == 1, "the cooldown must count from the end of the wait"

    # 1.65s after the attempt started, 1.15s after it ended: now it has.
    time.sleep(0.4)
    watchdog._tick()
    assert login.renewals == 2


def test_the_watchdog_wakes_up_early_enough_for_several_attempts():
    """The watchdog renews an hour before the token dies, not 16 minutes.

    With a 16-minute margin there is room for exactly ONE attempt. A run of
    several hours needs several: each one is a fresh persona link, and the
    operator may miss one.
    """
    from Functions import constants as const

    assert const.WATCHDOG_RENEW_THRESHOLD_SECONDS == 3600

    class Expiring(FlakyLogin):
        def __init__(self, expiry):
            super().__init__()
            self.expiry = expiry

    # 30 minutes left: under the watchdog's threshold, over the token margin.
    login = Expiring(1800)
    watchdog = main.SessionWatchdog(login, interval=0.05, cooldown=0)
    watchdog._tick()

    assert login.renewals == 1

    # 90 minutes left: the watchdog leaves it alone.
    login2 = Expiring(5400)
    watchdog2 = main.SessionWatchdog(login2, interval=0.05, cooldown=0)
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
