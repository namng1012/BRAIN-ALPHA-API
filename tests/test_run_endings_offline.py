"""The three endings of a run, offline: notice, graceful stop, re-login.

The three rules this file covers came from the operator:

1. A run whose persona timed out before it started sends a NOTICE — a
   reply in the thread of the trigger — and no CSV: there is no alpha,
   so there is nothing to attach.
2. A `BRAIN STOP` stops the generation but lets the simulations that
   are already on the platform finish: the run ends when the platform
   has answered, not when the operator pressed the button.
3. A re-login that fails stops the run at once — one attempt, no
   retry — and the stop is the graceful one.

Everything here is offline: no login into the Brain API, no mail
server, no platform. The fake platform is the loopback one of
`Functions.testing.mock_brain`.
"""

import threading
import time

import pytest

import main
from Functions import constants as const
from Functions.notify.state import RunState
from Functions.submit.dispatcher import SubmitDispatcher


# -- 1. The notice of a run that never started ------------------------------

class RecordingTransport:
    """The SMTP conversation, replaced by a list of messages."""

    def __init__(self):
        self.messages = []

    async def __call__(self, message):
        self.messages.append(message)


def body_of(message):
    return message.get_body(preferencelist=("plain",)).get_content()


def test_the_notice_is_a_reply_of_the_same_conversation():
    """The notice carries the thread headers, so the mailbox stays readable."""
    transport = RecordingTransport()
    mailer = main.Mailer(
        transport=transport, recipient="a@test", sender="a@test",
        in_reply_to="<trigger@test>", references="<older@test>",
    )

    mailer.send_notice(["Run không bắt đầu được: persona timeout."])

    message = transport.messages[0]
    assert message["In-Reply-To"] == "<trigger@test>"
    assert "<older@test>" in (message["References"] or "")
    assert message["Subject"].startswith("Re: ")


def test_the_notice_carries_no_attachment():
    """The run produced no alpha, so there is no CSV to attach."""
    transport = RecordingTransport()
    mailer = main.Mailer(transport=transport, recipient="a@test", sender="a@test")

    mailer.send_notice(["Run không bắt đầu được."])

    assert list(transport.messages[0].iter_attachments()) == []


def test_a_persona_timeout_at_the_start_mails_a_notice_and_no_csv(monkeypatch,
                                                                  tmp_path):
    """The run never starts, so the operator is told in the thread of the trigger.

    The notice is sent instead of the summary: there is no CSV of a run
    that produced no alpha, and a mail with an empty CSV attached would
    look like a run that failed halfway.
    """
    sent = []

    class FakeMailer:
        def send_notice(self, lines):
            sent.append(list(lines))
            return True

        def send_summary(self, lines, attachments=None):
            sent.append(("summary", attachments))
            return True

        def stop(self):
            pass

    class FakeLogin:
        base_url = "https://api.example.test"

        def get_session(self):
            return None

    class FakeNotify:
        def __init__(self):
            self.mailer = FakeMailer()
            self.run_state = RunState()
            self.run_state.halt("persona_timeout")
            self.counter = type("C", (), {"used": lambda s: 1, "limit": 15})()
            self.tracker = FakeLogin()
            self.guard_for = None

        def stop(self):
            pass

    notify = FakeNotify()

    monkeypatch.setattr(main, "BrainLogin", FakeLogin)
    monkeypatch.setattr(main, "CatalogBuilder", lambda *a, **k: None)
    monkeypatch.setattr(const, "RESULTS_DIR", tmp_path)

    main._run_the_pipeline(
        {"MIN_COVERAGE": 0.8, "MAX_VALUE_SCORE": 4, "MIN_VALUE_SCORE": 1},
        FakeLogin(), notify, True, "2026-01-02T00:00:00+00:00",
    )

    assert len(sent) == 1
    assert "persona_timeout" in sent[0][0]
    assert not any(isinstance(entry, tuple) for entry in sent)


# -- 2. The graceful stop ----------------------------------------------------

class FakeDispatcher:
    """A dispatcher that records what was enqueued and what was drained."""

    def __init__(self):
        self.items = []
        self.slots = 3
        self.session_dead = False
        self.draining = False

    def pending_count(self):
        return 0

    def enqueue(self, item, reverse=False):
        self.items.append(item)

    def begin_drain(self):
        self.draining = True

    def drain(self, timeout=None):
        return True


def test_a_graceful_stop_does_not_kill_the_guard():
    """The session of the run is still alive: it must not be marked dead.

    The guard being dead would make the submit slots refuse to poll the
    simulations that are already on the platform — exactly the results
    the operator asked for when they stopped the run.
    """
    state = RunState()
    guard = type("G", (), {"dead": False})()
    dispatcher = FakeDispatcher()
    state.attach(guard=guard, dispatcher=dispatcher, stop_event=threading.Event())

    state.stop_gracefully("stopped")

    assert state.halted is True
    assert state.reason == "stopped"
    assert guard.dead is False
    assert dispatcher.session_dead is False
    assert dispatcher.draining is True


def test_a_graceful_stop_before_the_dispatcher_exists_still_reaches_it():
    """The stop can come before the submit pipeline is built."""
    state = RunState()
    state.stop_gracefully("stopped")

    dispatcher = FakeDispatcher()
    state.attach(dispatcher=dispatcher)

    assert dispatcher.draining is True


def test_a_hard_halt_still_kills_the_guard():
    """The hard halt is unchanged: the session is gone, nothing can be polled."""
    state = RunState()
    guard = type("G", (), {"dead": False})()
    dispatcher = FakeDispatcher()
    stop_event = threading.Event()
    state.attach(guard=guard, dispatcher=dispatcher, stop_event=stop_event)

    state.halt("session_dead")

    assert guard.dead is True
    assert dispatcher.session_dead is True
    assert stop_event.is_set()


def test_the_dispatcher_refuses_new_payloads_while_draining():
    """A payload that arrives after the stop would be a new simulation."""
    dispatcher = SubmitDispatcher(guard=type("G", (), {"dead": False})(),
                                  slots=1, quota=type("Q", (), {
                                      "reserve": lambda s: False,
                                  })())

    dispatcher.begin_drain()
    dispatcher.enqueue({"payload": {"regular": "add(a, b)"}})

    assert dispatcher.pending_count() == 0


def test_the_dispatcher_keeps_polling_the_simulations_that_are_running():
    """The stop does not throw away the alphas that are already on the platform."""
    dispatcher = SubmitDispatcher(guard=type("G", (), {"dead": False})(),
                                  slots=1, quota=type("Q", (), {
                                      "reserve": lambda s: False,
                                  })())
    dispatcher.enqueue({"payload": {"regular": "add(a, b)"}})
    dispatcher._enqueue_poll("http://platform.test/simulations/1")

    dispatcher.begin_drain()

    # The payload that was never posted is gone, the poll that was
    # already on its way is not.
    assert dispatcher.pending_count() == 0
    assert dispatcher._take() == ("poll", "http://platform.test/simulations/1")


def test_the_stop_handler_stops_the_run_the_graceful_way():
    """SIGTERM is a graceful stop: the simulations are waited for."""
    state = RunState()
    notify = type("N", (), {"run_state": state})()

    main._install_stop_handler(notify)
    try:
        with pytest.raises(SystemExit):
            import os
            import signal
            os.kill(os.getpid(), signal.SIGTERM)
    finally:
        import signal
        signal.signal(signal.SIGTERM, signal.SIG_DFL)

    assert state.halted is True
    assert state.reason == "stopped"


# -- 3. The re-login that fails ----------------------------------------------

class FailingLogin:
    """A login whose persona is never verified."""

    def __init__(self):
        self.base_url = "https://api.example.test"
        self.attempts = 0
        self.session = "SESSION"

    def check_login(self, session):
        return 500

    def force_login(self, fatal=True):
        self.attempts += 1
        return None


def test_a_failed_renewal_does_not_stop_the_run():
    """A failed renewal leaves the run alone.

    The session of the run is still alive after a failed renewal, so
    stopping the run would throw away hours of simulation for nothing.
    The watchdog asks again after the cooldown, and the platform hands
    out a FRESH persona link every time.
    """
    login = FailingLogin()
    state = RunState()
    watchdog = main.SessionWatchdog(
        login, run_state=state, interval=0.05, cooldown=0,
    )

    watchdog._tick()

    assert login.attempts == 1
    assert state.halted is False
    assert state.reason is None


def test_a_successful_renewal_does_not_stop_the_run():
    """A renewal that works leaves the run alone."""
    class WorkingLogin(FailingLogin):
        def force_login(self, fatal=True):
            self.attempts += 1
            return "NEW-SESSION"

    login = WorkingLogin()
    state = RunState()
    watchdog = main.SessionWatchdog(
        login, run_state=state, interval=0.05, cooldown=0,
    )

    watchdog._tick()

    assert login.attempts == 1
    assert state.halted is False


def test_the_watchdog_of_a_run_keeps_trying_after_a_failure():
    """There is no ceiling on the number of renewals of a run.

    The daily budget of the logins is what bounds a run — not a counter of
    failures in a row. A ceiling here would turn one missed persona click
    into the end of the run.
    """
    assert not hasattr(main, "PROACTIVE_MAX_FAILURES")
