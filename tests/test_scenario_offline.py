"""The operational scenario, offline: mail trigger → mine → STOP → CSVs.

The whole scenario of the operator runs here without the platform, without
a mail server and without a browser:

- a `BRAIN RUN` mail with the knobs of the run starts a run;
- the run mines alphas against a FAKE platform, so no login of the day is
  spent and no simulation slot of the platform is burned;
- a `BRAIN STOP` mail stops the run that is going;
- the run that was stopped still mails the CSVs it produced.

The fake platform is `MockBrain` (Functions/testing/mock_brain.py): it
answers the protocol of BRAIN over HTTP on the loopback interface, so the
client code is the real one — the same `BrainLogin`, the same
`SessionGuard`, the same `SubmitDispatcher`. Only the other side of the
socket is fake.
"""

import email.message
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import main
from Functions.notify import state as notify_state
from Functions import constants as const
from Functions.notify.state import read_handled_mails
from Functions.testing.mock_brain import MockBrain


# -- the stand-ins ---------------------------------------------------------

class FakeImap:
    """A mailbox that holds a few mails, in the shape of `imaplib`."""

    def __init__(self, subjects, bodies=None, message_ids=None, in_reply_to=None):
        self.subjects = list(subjects)
        self.bodies = list(bodies) if bodies else [""] * len(self.subjects)
        # The `Message-ID` of each mail. A mail without one cannot be
        # answered as a reply, so the default gives every mail one.
        self.message_ids = (list(message_ids) if message_ids
                            else [f"<m{n}@test>" for n in range(len(self.subjects))])
        # The `In-Reply-To` of each mail: a list, or None for all of them.
        self.in_reply_to = in_reply_to
        self.stored = []
        self.logged_out = False

    def search(self, charset, *criteria):
        """The mails whose subject matches, the way IMAP answers it.

        The watcher asks by SUBJECT: the "\\Seen" flag cannot say that a
        mail was already handled, because Gmail marks the copy of a mail
        the operator sends to himself as read the moment it arrives.

        IMAP matches the subject as a CONTAINS, so "Re: BRAIN RUN" is
        found by the search of "BRAIN RUN".
        """
        if not criteria or criteria[0] != "SUBJECT":
            return ("BAD", [b""])
        wanted = criteria[1].strip('"').upper()
        uids = [str(n + 1).encode() for n in range(len(self.subjects))
                if wanted in self.subjects[n].upper()]
        return ("OK", [b" ".join(uids)])

    def fetch(self, message_set, parts):
        wanted = [int(uid) for uid in message_set.split(b",")]
        payload = []
        for uid in wanted:
            raw = email.message.EmailMessage()
            raw["Subject"] = self.subjects[uid - 1]
            raw["Message-ID"] = self.message_ids[uid - 1]
            if self.in_reply_to:
                value = (self.in_reply_to[uid - 1]
                         if isinstance(self.in_reply_to, (list, tuple))
                         else self.in_reply_to)
                if value:
                    raw["In-Reply-To"] = value
            raw.set_content(self.bodies[uid - 1])
            payload.append((b"1 (BODY[] {1}", raw.as_bytes()))
            payload.append(b")")
        return ("OK", payload)

    def store(self, uid, command, flags):
        self.stored.append((uid, flags))
        return ("OK", [b""])

    def logout(self):
        self.logged_out = True


class FakeTrigger:
    """A trigger that records what the watcher asked for."""

    def __init__(self):
        self.started = []
        self.stopped = 0

    def start(self, overrides=None):
        self.started.append(overrides)
        return True

    def stop(self):
        self.stopped += 1
        return True


# -- the subject of the STOP mail -----------------------------------------

@pytest.mark.parametrize("subject", [
    "BRAIN STOP",
    "brain stop",
    "  BRAIN STOP  ",
    "Brain Stop",
    "Re: BRAIN STOP",
    "RE: brain stop",
    "Fwd: BRAIN STOP",
    "STOP",
    "STOP THE RUN",
    "Stop the run",
    "DỪNG",
])
def test_the_subject_that_stops_a_run(subject):
    assert main.mail_stop_matches(subject) is True


@pytest.mark.parametrize("subject", [
    "Hello",
    "BRAIN STOPPING",
    "Re: BRAIN STOP NOW",
    "BRAIN RUN",
    "",
    None,
])
def test_a_subject_that_does_not_stop_a_run(subject):
    assert main.mail_stop_matches(subject) is False


@pytest.mark.parametrize("body", [
    "BRAIN STOP",
    "  BRAIN STOP  ",
    "Stop now\nBRAIN STOP\nthanks",
    # Measured on the mailbox (2026-11-16): the operator wrote
    # "Stop the run" into the thread of the run, and the run went on for
    # hours because only the exact phrase was recognised.
    "Stop the run",
    "Stop the run.",
    "STOP",
    "DỪNG",
])
def test_a_body_that_stops_a_run(body):
    assert main.mail_body_stop_matches(body) is True


@pytest.mark.parametrize("body", [
    "Please stop the run",
    "I would like to BRAIN STOP it",
    "",
    None,
])
def test_a_body_that_does_not_stop_a_run(body):
    assert main.mail_body_stop_matches(body) is False


def test_the_stop_subject_is_not_the_run_subject():
    """The two subjects are different: a STOP never starts a run."""
    assert main.TRIGGER_STOP_SUBJECT != main.TRIGGER_SUBJECT


# -- the watcher: RUN starts, STOP stops ----------------------------------

def test_a_run_mail_starts_the_run_with_its_knobs(monkeypatch):
    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    client = FakeImap(["BRAIN RUN"], ["REGION=USA\nALPHA_COUNT=20"])
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    assert watcher.poll_once() is True
    assert trigger.started == [{"REGION": ["USA"], "ALPHA_COUNT": 20}]


def test_a_stop_mail_stops_the_run_that_is_going(monkeypatch):
    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    client = FakeImap(["BRAIN STOP"])
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    assert watcher.poll_once() is True
    assert trigger.stopped == 1
    assert trigger.started == []


def test_the_stop_mail_is_remembered(monkeypatch):
    """One mail, one action: the STOP is not seen again."""
    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    client = FakeImap(["BRAIN STOP"])
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    watcher.poll_once()

    assert read_handled_mails() == ["<m0@test>"]


def test_the_newest_mail_wins_between_a_run_and_a_stop(monkeypatch):
    """A STOP sent after a RUN is the last word of the operator."""
    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    client = FakeImap(["BRAIN RUN", "BRAIN STOP"])
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    assert watcher.poll_once() is True
    assert trigger.stopped == 1
    assert trigger.started == []


def test_a_stop_mail_with_a_bad_knob_still_stops(monkeypatch):
    """The knobs of a STOP mail are ignored: the STOP is not a run."""
    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    client = FakeImap(["BRAIN STOP"], ["ALPHA_COUNT=9999"])
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    assert watcher.poll_once() is True
    assert trigger.stopped == 1


# -- the SIGTERM handler ---------------------------------------------------

class FakeNotify:
    """The notify bundle of a run, with the run state that is halted."""

    def __init__(self):
        self.run_state = main.RunState()

    def stop(self):
        pass


def test_sigterm_halts_the_run_and_ends_the_process():
    """SIGTERM stops the run instead of killing it at once.

    The default action of SIGTERM kills the process without running the
    `finally` of `main()`, so the summary mail with the CSVs would never
    go out. The handler halts the run and unwinds the main thread.
    """
    notify = FakeNotify()
    main._install_stop_handler(notify)
    try:
        with pytest.raises(SystemExit):
            os.kill(os.getpid(), signal.SIGTERM)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)

    assert notify.run_state.halted is True
    assert notify.run_state.reason == "stopped"


def test_the_second_sigterm_does_not_interrupt_the_unwinding():
    """The signal arrives twice: `killpg` and then `uv`.

    The second one must not raise: the process is in the middle of
    writing the summary mail, and an exception there would lose it.
    """
    notify = FakeNotify()
    main._install_stop_handler(notify)
    try:
        with pytest.raises(SystemExit):
            os.kill(os.getpid(), signal.SIGTERM)
        # The second signal: the handler must come back without raising.
        os.kill(os.getpid(), signal.SIGTERM)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)

    assert notify.run_state.halted is True


def test_sigterm_without_the_notify_feature_ends_the_process():
    """Without the feature there is no run state: the process ends."""
    main._install_stop_handler(None)
    try:
        with pytest.raises(SystemExit):
            os.kill(os.getpid(), signal.SIGTERM)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)


# -- the recipient of the mails -------------------------------------------

def test_the_mail_goes_to_the_mailbox_of_the_account(monkeypatch):
    """The persona link has to come back to the operator.

    `SMTP_USER` is the account the run sends FROM and the mailbox the
    watcher reads. Without `NOTIFY_EMAIL` the link goes there — not to a
    second inbox nobody opened.
    """
    import dotenv
    from Functions.notify.bundle import build_notify

    # The `.env` of the machine is not read: the test says what the
    # environment is, so the result does not depend on the machine.
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: False)
    monkeypatch.delenv("NOTIFY_EMAIL", raising=False)
    monkeypatch.setenv("SMTP_USER", "operator@example.test")
    monkeypatch.setenv("BRAIN_NOTIFY", "1")

    made = {}

    class RecordingMailer:
        def __init__(self, recipient=None, sender=None, **kwargs):
            made["recipient"] = recipient
            made["sender"] = sender

        def start(self):
            pass

        def stop(self):
            pass

    config = {
        "LOGIN_DAILY_LIMIT": 15,
        "MAX_PERSONA_ATTEMPTS": 1,
        "PERSONA_POLL_INTERVAL": 0.05,
        "WATCHDOG_INTERVAL": 3600,
        "PROACTIVE_REFRESH_COOLDOWN": 1800,
    }

    class FakeLogin:
        persona_url_path = Path("/tmp/nonexistent-persona-url.txt")

        def start_session(self, email, password):
            return None

        def save_session(self, session):
            pass

    bundle = build_notify(config, FakeLogin(), mailer_class=RecordingMailer)
    try:
        assert made["recipient"] == "operator@example.test"
        assert made["sender"] == "operator@example.test"
    finally:
        bundle.stop()


def test_an_explicit_notify_email_still_wins(monkeypatch):
    """`NOTIFY_EMAIL` is the override, when it is written down."""
    import dotenv
    from Functions.notify.bundle import build_notify

    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: False)
    monkeypatch.setenv("NOTIFY_EMAIL", "other@example.test")
    monkeypatch.setenv("SMTP_USER", "operator@example.test")
    monkeypatch.setenv("BRAIN_NOTIFY", "1")

    made = {}

    class RecordingMailer:
        def __init__(self, recipient=None, sender=None, **kwargs):
            made["recipient"] = recipient

        def start(self):
            pass

        def stop(self):
            pass

    config = {
        "LOGIN_DAILY_LIMIT": 15,
        "MAX_PERSONA_ATTEMPTS": 1,
        "PERSONA_POLL_INTERVAL": 0.05,
        "WATCHDOG_INTERVAL": 3600,
        "PROACTIVE_REFRESH_COOLDOWN": 1800,
    }

    class FakeLogin:
        persona_url_path = Path("/tmp/nonexistent-persona-url.txt")

        def start_session(self, email, password):
            return None

        def save_session(self, session):
            pass

    bundle = build_notify(config, FakeLogin(), mailer_class=RecordingMailer)
    try:
        assert made["recipient"] == "other@example.test"
    finally:
        bundle.stop()


# -- the whole scenario against the fake platform -------------------------

@pytest.fixture
def fake_platform():
    """A fake BRAIN platform on the loopback interface."""
    mock = MockBrain()
    mock.start()
    try:
        yield mock
    finally:
        mock.stop()


def test_a_run_against_the_fake_platform_produces_alphas(
    fake_platform, tmp_path, monkeypatch
):
    """The pipeline, end to end, against a platform that is not BRAIN.

    The client code is the real one — the same login, the same guard, the
    same dispatcher — only the other side of the socket is fake. Nothing
    is spent: no login of the day, no simulation slot.
    """
    monkeypatch.setattr(const, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(const, "ALPHA_DIR", tmp_path / "alphas")
    monkeypatch.setattr(const, "SUBMIT_LOG_PATH", tmp_path / "submitted_alphas.jsonl")
    monkeypatch.setattr(const, "SUBMIT_QUOTA_LOG_PATH", tmp_path / "submit_quota.log")
    monkeypatch.setattr(const, "SUBMIT_TRACE_LOG_PATH", tmp_path / "submit_trace.log")
    monkeypatch.setattr(const, "SUBMIT_RETRY_WAIT_SECONDS", 0)
    monkeypatch.setattr(const, "SUBMIT_429_WAIT_SECONDS", 0)
    # The map of the outcomes is built when the module is imported, so it
    # has to be replaced as a whole — a `RESULTS_DIR` of the temporary
    # folder is not enough.
    monkeypatch.setattr(const, "OUTCOME_CSV_PATH", {
        "submitted": tmp_path / "success_submit.csv",
        "no_quota": tmp_path / "submitable.csv",
        "submit_throttled": tmp_path / "submitable.csv",
        "submit_error": tmp_path / "submitable.csv",
        "policy_drift": tmp_path / "passcheck_unsubmitable.csv",
        "check_failed": tmp_path / "potential_submit.csv",
        "sharpe_below_threshold": tmp_path / "failed_submit.csv",
        "sharpe_negative": tmp_path / "failed_submit.csv",
        "simulation_error": tmp_path / "failed_submit.csv",
        "simulation_cancelled": tmp_path / "failed_submit.csv",
        "submit_indeterminate": tmp_path / "submitable.csv",
        "measurement_error": tmp_path / "submitable.csv",
    })
    monkeypatch.setenv("BRAIN_API_URL", fake_platform.base_url)
    fake_platform.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                           "sharpe": 1.8}

    from Functions.auth.login import BrainLogin
    from Functions.auth.session_guard import SessionGuard
    from Functions.submit.dispatcher import SubmitDispatcher
    from Functions.submit.quota import SubmitQuota
    from Functions.submit.result_store import ResultStore
    import requests

    login = BrainLogin(base_url=fake_platform.base_url, state_dir=tmp_path / ".brain")
    session = login.get_session()
    assert session is not None

    guard = SessionGuard(login, session)
    dispatcher = SubmitDispatcher(
        guard,
        slots=2,
        store=ResultStore(tmp_path, tmp_path / "alphas", const.OUTCOME_CSV_PATH),
        quota=SubmitQuota(path=tmp_path / "submit_quota.log"),
        trace_path=tmp_path / "submit_trace.log",
        submit_log_path=tmp_path / "submitted_alphas.jsonl",
    )
    item = {
        "payload": {"type": "REGULAR", "settings": {}, "regular": {"code": "add(a, b)"}},
        "description": "offline scenario",
        "expression": "add(a, b)",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "original",
    }
    dispatcher.enqueue(item)

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    dispatcher.drain(timeout=30)
    stop_event.set()
    thread.join(timeout=10)

    rows = []
    with (tmp_path / "success_submit.csv").open(newline="") as f:
        import csv
        rows = list(csv.DictReader(f))

    assert len(rows) == 1
    assert rows[0]["sharpe"] == "1.8"
    # The platform was really called — the fake one, over HTTP.
    assert fake_platform.count("POST", "/simulations") == 1


# -- the mails of a run are replies to the mail that triggered it ---------

def test_the_run_mail_is_written_down_as_the_thread_of_the_run(monkeypatch, tmp_path):
    """The mail that starts the run decides where the answers go."""
    thread_file = tmp_path / "mail_thread.json"
    monkeypatch.setattr(notify_state.const, "STATE_DIR", tmp_path)

    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    client = FakeImap(["BRAIN RUN"], ["REGION=USA"], message_ids=["<trigger@test>"])
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    watcher.poll_once()

    thread = json.loads(thread_file.read_text())
    assert thread["in_reply_to"] == "<trigger@test>"
    assert thread["subject"] == "BRAIN RUN"


def test_a_mail_without_a_message_id_cannot_be_answered(monkeypatch, tmp_path):
    """A mail without a `Message-ID` is not a reply anybody can thread."""
    thread_file = tmp_path / "mail_thread.json"
    monkeypatch.setattr(notify_state.const, "STATE_DIR", tmp_path)

    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    client = FakeImap(["BRAIN RUN"], [""], message_ids=[""])
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    watcher.poll_once()

    assert not thread_file.exists()


def test_the_mails_of_the_run_reply_to_the_trigger_mail(monkeypatch, tmp_path):
    """The persona link and the summary land in the thread of the trigger.

    Without the reply headers every one of them is a mail of its own, and
    a run that renews its session ten times leaves ten stray mails behind.
    """
    thread_file = tmp_path / "mail_thread.json"
    monkeypatch.setattr(notify_state.const, "STATE_DIR", tmp_path)

    sent = []

    class RecordingTransport:
        async def __call__(self, message):
            sent.append(message)

    mailer = main.Mailer(
        transport=RecordingTransport(),
        llm=lambda prompt: "i",
        recipient="operator@example.test",
        sender="operator@example.test",
        in_reply_to="<trigger@test>",
        references="<older@test>",
        thread_subject="BRAIN RUN",
    )
    mailer.send_persona("https://example.test/persona")
    mailer.send_summary(["Alphas của run: 3"])

    assert len(sent) == 2
    for message in sent:
        assert message["In-Reply-To"] == "<trigger@test>"
        assert "<older@test>" in message["References"]
        assert message["Subject"] == "Re: BRAIN RUN"


def test_a_run_started_without_a_mail_sends_its_mails_on_their_own(tmp_path):
    """A run started by `POST /run` has no thread: its mails stand alone."""
    thread_file = tmp_path / "mail_thread.json"
    thread_file.write_text(json.dumps({
        "in_reply_to": "<old@test>", "references": "", "subject": "BRAIN RUN",
    }))
    main.clear_mail_thread(thread_file)

    assert main.read_mail_thread(thread_file) == {}


def test_the_thread_of_the_previous_run_is_forgotten_by_a_run_from_http(monkeypatch, tmp_path):
    """`POST /run` has no mail to reply to — the old thread must go."""
    thread_file = tmp_path / "mail_thread.json"
    thread_file.write_text(json.dumps({
        "in_reply_to": "<old@test>", "references": "", "subject": "BRAIN RUN",
    }))
    monkeypatch.setattr(notify_state.const, "STATE_DIR", tmp_path)

    main.clear_mail_thread()

    assert main.read_mail_thread() == {}

def test_a_reply_in_the_conversation_never_starts_a_run(monkeypatch):
    """The mails of a run are replies to the trigger — they must not
    trigger a run of their own."""
    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    client = FakeImap(["Re: [BRAIN] Cần xác minh persona"], [""],
                      in_reply_to="<trigger@test>")
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    assert watcher.poll_once() is False
    assert trigger.started == []
    assert trigger.stopped == 0


def test_a_reply_is_skipped_even_when_its_subject_looks_like_a_trigger(monkeypatch):
    """Even a reply whose subject is exactly `BRAIN RUN` is not a trigger."""
    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    client = FakeImap(["BRAIN RUN"], [""], in_reply_to="<trigger@test>")
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    assert watcher.poll_once() is False
    assert trigger.started == []


def test_the_mail_that_reaches_the_server_is_a_reply_to_the_trigger(monkeypatch, tmp_path):
    """The whole way through: the headers arrive at the mail server.

    This is the property that keeps the mailbox readable — the persona
    link and the summary of the run belong to the conversation of the
    trigger, not to a dozen mails of their own.
    """
    from fake_smtp_server import FakeSmtpServer

    server = FakeSmtpServer()
    server.start()
    try:
        monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("SMTP_PORT", str(server.port))
        monkeypatch.setenv("SMTP_USER", "operator@example.test")
        monkeypatch.setenv("SMTP_PASSWORD", "unused")
        monkeypatch.setenv("NOTIFY_EMAIL", "operator@example.test")
        monkeypatch.setenv("SSL_CERT_FILE", str(
            Path(__file__).resolve().parent / "fixtures" / "fake_smtp_cert.pem"))
        monkeypatch.setenv("BRAIN_NOTIFY", "1")

        thread = {"in_reply_to": "<trigger@test>", "references": "<older@test>",
                  "subject": "BRAIN RUN"}
        thread_file = tmp_path / "mail_thread.json"
        thread_file.write_text(json.dumps(thread))
        monkeypatch.setattr(notify_state.const, "STATE_DIR", tmp_path)

        from Functions.notify.bundle import build_notify

        class FakeLogin:
            persona_url_path = tmp_path / "persona_url.txt"

            def start_session(self, email, password):
                return None

            def save_session(self, session):
                pass

        bundle = build_notify({
            "LOGIN_DAILY_LIMIT": 15,
            "MAX_PERSONA_ATTEMPTS": 1,
            "PERSONA_POLL_INTERVAL": 0.05,
            "WATCHDOG_INTERVAL": 3600,
            "PROACTIVE_REFRESH_COOLDOWN": 1800,
        }, FakeLogin())
        try:
            bundle.mailer.send_persona("https://example.test/persona")
            bundle.mailer.send_summary(["Alphas của run: 3"])
        finally:
            bundle.stop()

        assert server.wait_for(2, timeout=30), server.conversation
        for message in server.parsed():
            assert message["In-Reply-To"] == "<trigger@test>"
            assert "<older@test>" in (message["References"] or "")
            assert message["Subject"].startswith("Re: ")
    finally:
        server.stop()
