"""The STOP mail stops the run: the whole way through, for real.

The trigger by mail is the way the operator stops a run when he is away
from the machine. The path is long — the mailbox, the watcher, the
signal to the process group, the SIGTERM handler of the run, the CSVs,
the summary mail — and every link of it can break without anything
looking wrong.

This file proves the link that no other file covers: the STOP mail
travels from the mailbox to the end of the run.

Everything is real except the platform and the mail server, which are
fakes on the loopback interface. The mailbox is a fake IMAP client (the
real one is slow and holds tens of thousands of mails), the run is a
real child process stopped with a real SIGTERM to its group.

| What | How |
|---|---|
| The mailbox | a fake IMAP client that holds the STOP mail |
| The run | a real child process (`main.py`) against the fake platform |
| The stop | `RunTrigger.stop()` — the same call the server makes |
| The CSVs | real files in a temporary folder |
| The summary mail | a real mail to the fake SMTP server |
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fake_smtp_server import FakeSmtpServer
from mock_brain import MockBrain

import main
from Functions import constants as const
from Functions.trigger.process import RunTrigger

REPO_ROOT = Path(__file__).resolve().parent.parent


class FakeImap:
    """A mailbox that holds one STOP mail."""

    def __init__(self, subject, body=""):
        self.subject = subject
        self.body = body
        self.stored = []
        self.logged_out = False

    def search(self, charset, *criteria):
        """The mails whose subject matches, the way IMAP answers it.

        The watcher asks by SUBJECT: the "\\Seen" flag cannot say that a
        mail was already handled, because Gmail marks the copy of a mail
        the operator sends to himself as read the moment it arrives.
        """
        if not criteria:
            return ("BAD", [b""])
        if criteria[0] == "SINCE":
            return ("OK", [b"1"])
        if criteria[0] != "SUBJECT":
            return ("BAD", [b""])
        wanted = criteria[1].strip('"').upper()
        if self.subject.strip().upper() != wanted:
            return ("OK", [b""])
        return ("OK", [b"1"])

    def uid(self, command, *args):
        """`imaplib.IMAP4.uid`: lệnh theo UID, không theo sequence number.

        Watcher hỏi SEARCH và FETCH bằng UID, vì đó là hệ số đánh số
        mà FETCH trả về trong header của mail.
        """
        if command.upper() == "SEARCH":
            return self.search(*args)
        if command.upper() == "FETCH":
            return self.fetch(*args)
        return ("BAD", [b""])

    def fetch(self, message_set, parts):
        import email.message

        raw = email.message.EmailMessage()
        raw["Subject"] = self.subject
        raw["Message-ID"] = "<stop@test>"
        raw.set_content(self.body)
        return ("OK", [(b"1 (UID 1 BODY[] {1}", raw.as_bytes()), b")"])

    def store(self, uid, command, flags):
        self.stored.append((uid, flags))
        return ("OK", [b""])

    def logout(self):
        self.logged_out = True


@pytest.fixture
def fake_platform():
    mock = MockBrain()
    mock.start()
    try:
        yield mock
    finally:
        mock.stop()


@pytest.fixture
def smtp():
    server = FakeSmtpServer()
    server.start()
    try:
        yield server
    finally:
        server.stop()


def _child_env(platform, smtp, results_dir):
    env = dict(os.environ)
    env["BRAIN_API_URL"] = platform.base_url
    env["BRAIN_RESULTS_DIR"] = str(results_dir)
    env["BRAIN_STATE_DIR"] = str(results_dir / ".brain")
    # The ledger of the evolve mechanism is research data of the machine, so
    # a run started by a test must not write into the real one. The child
    # process does not inherit the fixtures of the test (it is a new
    # process, not a thread), so the folder has to be named in its
    # environment.
    env["BRAIN_EVOLVE_DIR"] = str(results_dir / "Evolve")
    env["BRAIN_NOTIFY"] = "1"
    env["SMTP_HOST"] = "127.0.0.1"
    env["SMTP_PORT"] = str(smtp.port)
    env["SMTP_USER"] = "operator@example.test"
    env["SMTP_PASSWORD"] = "unused"
    env["NOTIFY_EMAIL"] = "operator@example.test"
    env["SSL_CERT_FILE"] = str(Path(__file__).resolve().parent / "fixtures"
                               / "fake_smtp_cert.pem")
    env["BRAIN_CREDENTIALS"] = '["operator@example.test","unused"]'
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["BRAIN_NO_LLM"] = "1"
    return env


def test_a_stop_mail_ends_the_run_and_the_run_still_mails_its_csvs(
    fake_platform, smtp, tmp_path, monkeypatch
):
    """The STOP mail stops the run, and the run ends the way it should.

    The run is a real child process, in its own session, so the stop
    signal of the server reaches it exactly the way it reaches a run of
    the operator.
    """
    # The watcher answers the STOP mail from THIS process, through Mailer.
    # Both modules call `load_dotenv()` at call time; left alone, the
    # machine's .env replaces the fake loopback SMTP with the real one,
    # the network guard refuses it, and poll_once() returns False.
    monkeypatch.setattr("dotenv.load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SMTP_PORT", str(smtp.port))
    monkeypatch.setenv("SMTP_USER", "operator@example.test")
    monkeypatch.setenv("SMTP_PASSWORD", "unused")
    monkeypatch.setenv("NOTIFY_EMAIL", "operator@example.test")

    results = tmp_path / "results"
    results.mkdir()
    fake_platform.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                           "sharpe": 1.8}

    process = subprocess.Popen(
        [sys.executable, "main.py"],
        cwd=REPO_ROOT,
        env=_child_env(fake_platform, smtp, results),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        # Wait until the run is alive and busy before it is stopped: under
        # full-suite load a cold start can take longer than a fixed sleep.
        deadline = time.monotonic() + 60
        while process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.2)
        assert process.poll() is None, (
            "the run ended before it was stopped:\n"
            + process.communicate()[0].decode(errors="replace")
        )

        # The trigger of the server: the same object the watcher of the
        # mailbox uses.
        trigger = RunTrigger(
            log_path=results / "run.log",
            lock_path=results / ".brain" / "run.lock",
        )
        trigger._process = process
        trigger._pgid = os.getpgid(process.pid)

        watcher = main.MailTrigger(trigger=trigger)
        monkeypatch.setattr(watcher, "_connect", lambda: FakeImap("BRAIN STOP"))

        assert watcher.poll_once() is True

        try:
            output = process.communicate(timeout=90)[0]
        except subprocess.TimeoutExpired:
            process.kill()
            output = process.communicate()[0]
            pytest.fail(f"the run did not stop after the STOP mail:\n"
                        f"{output.decode(errors='replace')}")
    finally:
        if process.poll() is None:
            process.kill()

    text = output.decode(errors="replace")
    assert "[notify] mail not sent" not in text, text

    # The run ended because it was told to, not because it crashed: the
    # reason of the stop is in the summary mail.
    assert smtp.wait_for(1, timeout=30), f"no summary mail:\n{text}"
    assert "[BRAIN] Run summary" in smtp.subjects()
    assert "Stop reason: stopped" in "\n".join(smtp.bodies()), text

    # The CSVs of the run are on disk.
    # The folder of the day is the one named like a date: the state folder
    # of the run (`.brain`) and the ledger (`Evolve`) sit in the same tree,
    # and a glob of `*/` would pick them up in filesystem order.
    day_dirs = [path for path in results.glob("*/")
                if path.is_dir() and len(path.name) == 10 and path.name[4] == "-"]
    assert day_dirs, f"no folder of the day in {results}:\n{text}"
    assert list(day_dirs[0].glob("*.csv")), f"no CSV of the run:\n{text}"


def test_the_stop_mail_is_the_last_word_of_the_operator(monkeypatch):
    """A STOP after a RUN stops; a RUN after a STOP starts.

    The operator may send the two mails close to each other. The newest
    one is the last word — otherwise a RUN that lands after a STOP would
    start a run the operator believes he has ended.
    """
    from tests.test_scenario_offline import FakeImap as ScenarioImap

    class FakeTrigger:
        def __init__(self):
            self.started = []
            self.stopped = 0

        def start(self, overrides=None):
            self.started.append(overrides)
            return True

        def stop(self):
            self.stopped += 1
            return True

    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    client = ScenarioImap(["BRAIN STOP", "BRAIN RUN"],
                          ["REGION=USA\nALPHA_COUNT=20", "REGION=USA\nALPHA_COUNT=20"])
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    assert watcher.poll_once() is True
    assert trigger.stopped == 0
    assert trigger.started == [{"REGION": ["USA"], "ALPHA_COUNT": 20}]


def test_a_stop_mail_does_not_leave_the_thread_of_the_run_behind(monkeypatch, tmp_path):
    """The STOP mail is not the mail of a run: it changes no thread.

    The thread is the conversation of the run. A STOP ends a run, it does
    not start one, so it must not overwrite the thread of the run that is
    going — the mails of that run are still replies to the mail that
    started it.
    """
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    thread_file = tmp_path / "mail_thread.json"
    thread_file.write_text('{"in_reply_to": "<run@test>", "references": "",'
                           ' "subject": "BRAIN RUN"}')

    class FakeTrigger:
        def __init__(self):
            self.stopped = 0

        def start(self, overrides=None):
            return True

        def stop(self):
            self.stopped += 1
            return True

    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    client = FakeImap("BRAIN STOP")
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    assert watcher.poll_once() is True
    assert trigger.stopped == 1
    assert json_read(thread_file)["in_reply_to"] == "<run@test>"


def json_read(path):
    import json

    return json.loads(path.read_text(encoding="utf-8"))
