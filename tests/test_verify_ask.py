"""The "verify" ask on the run side: the signal reaches the watchdog.

The operator replies "verify" in the thread of the run; the server sends
SIGUSR1 to the main process of the run; the handler raises a flag in the
run state; the next tick of the watchdog renews whatever the schedule
says.

Nothing here touches the network.
"""

import os
import signal

import main
from Functions.notify.run_state import RunState
from Functions.notify.watchers import SessionWatchdog


class CountingLogin:
    def __init__(self):
        self.session = "SESSION"
        self.renewals = 0

    def check_login(self, session):
        return 14400

    def force_login(self, fatal=True):
        self.renewals += 1
        return "NEW-SESSION"


class _Notify:
    """The two things `StopHandler` reads of the notify bundle."""

    def __init__(self, watchdog, run_state):
        self.watchdog = watchdog
        self.run_state = run_state


def test_a_verify_wakes_the_watchdog_outside_the_schedule():
    """The token has hours left, so no moment is due: only the ask renews."""
    login = CountingLogin()
    state = RunState()
    watchdog = SessionWatchdog(login, run_state=state, interval=0.05)

    watchdog._tick()
    assert login.renewals == 0, "nothing is due with hours left"

    state.ask_verify()
    watchdog._tick()

    assert login.renewals == 1


def test_a_verify_is_spent_once():
    login = CountingLogin()
    state = RunState()
    watchdog = SessionWatchdog(login, run_state=state, interval=0.05)

    state.ask_verify()
    watchdog._tick()
    watchdog._tick()

    assert login.renewals == 1


def test_the_signal_of_the_server_reaches_the_watchdog():
    login = CountingLogin()
    state = RunState()
    watchdog = SessionWatchdog(login, run_state=state, interval=0.05)
    handler = main.StopHandler(_Notify(watchdog, state))
    handler.install()
    try:
        os.kill(os.getpid(), signal.SIGUSR1)
    finally:
        signal.signal(signal.SIGUSR1, signal.SIG_DFL)

    watchdog._tick()

    assert login.renewals == 1
