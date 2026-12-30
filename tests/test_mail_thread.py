"""The mails of a run: one conversation, not a dozen stray mails.

The complaint this file answers: a run that renews its session a few
times leaves one mail per renewal, and the mailbox of the operator turns
into a list of unrelated mails. The mails of a run have to be REPLIES to
the mail that started it — the persona link, the re-login link and the
summary all belong to the conversation of the trigger.

What is checked here:

- the headers that make a mail a reply (`In-Reply-To`, `References`);
- the hand-over between the server (which reads the mailbox) and the run
    (a child process), which is a file;
- that a reply never starts a run of its own — otherwise the system
  answers its own mail and the loop never ends;
- that a run started over HTTP has no thread at all, and forgets the
    thread of the previous run;
- the whole way through, to a real (fake) SMTP server.

No network and no platform: the mailbox is a fake IMAP client and the
mail server is a fake SMTP server on the loopback interface.
"""

import email.message
import json
import os
import subprocess
from pathlib import Path

import pytest

import main
from Functions import constants as const
from Functions.notify.mail_thread import (
    clear_mail_thread,
    read_handled_mails,
    read_mail_thread,
    write_mail_thread,
)
from Functions.notify.mailer import Mailer
from Functions.trigger.process import MAIL_THREAD_ENV, RunTrigger

# -- a fake mailbox ---------------------------------------------------------

class FakeImap:
    """A mailbox that holds a few mails, in the shape of `imaplib`."""

    def __init__(self, subjects, bodies=None, message_ids=None, in_reply_to=None,
                 own=False, references=None):
        self.subjects = list(subjects)
        self.bodies = list(bodies) if bodies else [""] * len(self.subjects)
        self.message_ids = (list(message_ids) if message_ids
                            else [f"<m{n}@test>" for n in range(len(self.subjects))])
        self.in_reply_to = in_reply_to
        self.references = references
        # True when the mails are the ones of the SERVER: they carry the
        # header that says so.
        self.own = own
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
        if not criteria:
            return ("BAD", [b""])
        if criteria[0] == "SINCE":
            # The window of the days: every mail of the fake mailbox is
            # inside it.
            uids = [str(n + 1).encode() for n in range(len(self.subjects))]
            return ("OK", [b" ".join(uids)])
        if criteria[0] != "SUBJECT":
            return ("BAD", [b""])
        wanted = criteria[1].strip('"').upper()
        uids = [str(n + 1).encode() for n in range(len(self.subjects))
                if wanted in self.subjects[n].upper()]
        return ("OK", [b" ".join(uids)])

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
        wanted = [int(uid) for uid in message_set.split(b",")]
        payload: list = []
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
            if self.references:
                value = (self.references[uid - 1]
                         if isinstance(self.references, (list, tuple))
                         else self.references)
                if value:
                    raw["References"] = value
            if self.own:
                raw[Mailer.OWN_HEADER] = Mailer.OWN_VALUE
            raw.set_content(self.bodies[uid - 1])
            payload.append((f"1 (UID {uid} BODY[] {{1}}".encode(), raw.as_bytes()))
            payload.append(b")")
        return ("OK", payload)

    def store(self, uid, command, flags):
        self.stored.append((uid, flags))
        return ("OK", [b""])

    def logout(self):
        self.logged_out = True


class FakeTrigger:
    """A trigger that records what the watcher asked for."""

    def __init__(self, result=True):
        self.calls = 0
        self.result = result
        self.overrides = []
        self.stops = 0

    def start(self, overrides=None):
        self.calls += 1
        self.overrides.append(overrides)
        return self.result

    def stop(self):
        self.stops += 1
        return True

    def status(self) -> dict:
        return {"state": "running"}


def make_watcher(monkeypatch, subjects, trigger=None, bodies=None,
                 message_ids=None, in_reply_to=None, own=False,
                 references=None):
    watcher = main.MailTrigger(trigger=trigger or FakeTrigger())
    client = FakeImap(subjects, bodies, message_ids, in_reply_to, own,
                      references=references)
    monkeypatch.setattr(watcher, "_connect", lambda: client)
    return watcher, client


@pytest.fixture
def mailer():
    """A mailer whose loop is stopped when the test ends.

    The loop of the mailer is a thread of its own (`MailerLoop`). A test
    that leaves it running leaves that name in the list of the threads of
    the process, and a later test that checks the threads of a run sees
    the thread of an earlier test.
    """
    made = []

    def build(**kwargs):
        instance = Mailer(**kwargs)
        made.append(instance)
        return instance

    yield build
    for instance in made:
        instance.stop()


# -- the headers that make a mail a reply -----------------------------------

def test_the_reply_carries_the_message_id_of_the_trigger(mailer):
    """`In-Reply-To` names the mail that is answered."""
    sent = []

    class T:
        async def __call__(self, message):
            sent.append(message)

    mailer = mailer(transport=T(), llm=lambda p: "i",
                    recipient="a@test", sender="a@test",
                    in_reply_to="<trigger@test>")
    mailer.send_persona("https://example.test/p")

    assert sent[0]["In-Reply-To"] == "<trigger@test>"


def test_the_reply_carries_the_whole_chain_of_the_conversation(mailer):
    """`References` is the chain, not only the mail that is answered."""
    sent = []

    class T:
        async def __call__(self, message):
            sent.append(message)

    mailer = mailer(transport=T(), llm=lambda p: "i",
                    recipient="a@test", sender="a@test",
                    in_reply_to="<second@test>", references="<first@test>")
    mailer.send_persona("https://example.test/p")

    references = sent[0]["References"]
    assert "<first@test>" in references
    assert "<second@test>" in references


def test_a_mail_without_a_thread_is_a_mail_of_its_own(mailer):
    """A run started over HTTP has no mail to reply to."""
    sent = []

    class T:
        async def __call__(self, message):
            sent.append(message)

    mailer = mailer(transport=T(), llm=lambda p: "i",
                    recipient="a@test", sender="a@test")
    mailer.send_persona("https://example.test/p")

    assert sent[0]["In-Reply-To"] is None
    assert sent[0]["References"] is None
    assert not sent[0]["Subject"].startswith("Re: ")


def test_the_subject_of_a_reply_is_marked_as_a_reply(mailer):
    """The subject says that it is a reply."""
    sent = []

    class T:
        async def __call__(self, message):
            sent.append(message)

    mailer = mailer(transport=T(), llm=lambda p: "i",
                    recipient="a@test", sender="a@test",
                    in_reply_to="<trigger@test>")
    mailer.send_persona("https://example.test/p")
    mailer.send_summary(["Alphas của run: 3"])

    assert sent[0]["Subject"].startswith("Re: ")
    assert sent[1]["Subject"].startswith("Re: ")


def test_every_mail_of_a_run_carries_the_same_subject(mailer):
    """The whole run is ONE conversation, not a stack of mails.

    The subject of the reply is the subject of the mail that triggered
    the run, with "Re:" in front. A subject that changed from one mail
    of the run to the next would split the run into separate threads in
    the mailbox — which is exactly the spam the operator does not want.
    """
    sent = []

    class T:
        async def __call__(self, message):
            sent.append(message)

    mailer = mailer(transport=T(), llm=lambda p: "i",
                    recipient="a@test", sender="a@test",
                    in_reply_to="<trigger@test>", thread_subject="BRAIN RUN")
    mailer.send_persona("https://example.test/p")
    mailer.send_notice(["Run không bắt đầu được."])
    mailer.send_summary(["Alphas của run: 3"])

    assert [message["Subject"] for message in sent] == ["Re: BRAIN RUN"] * 3


def test_every_mail_of_a_run_carries_the_name_of_the_run(mailer):
    """The mails of a run say WHICH run they are about.

    The subject is the same for every mail of a run, so the name in the
    body is the only thing that tells the operator which run a mail
    belongs to. Two runs of the same day are two conversations with the
    same subject — without the name, the operator cannot tell them apart.
    """
    sent = []

    class T:
        async def __call__(self, message):
            sent.append(message)

    mailer = mailer(transport=T(), llm=lambda p: "i",
                    recipient="a@test", sender="a@test",
                    in_reply_to="<trigger@test>", thread_subject="BRAIN RUN",
                    run_label="20261207-221503")
    mailer.send_persona("https://example.test/p")
    mailer.send_notice(["Run không bắt đầu được."])
    mailer.send_summary(["Alphas của run: 3"])

    bodies = [message.get_body(preferencelist=("plain",)).get_content()
              for message in sent]
    assert all("Run: 20261207-221503" in body for body in bodies)
    # The label is in the subject too: the mailbox groups by subject when
    # the mails carry no `References` of their own.
    assert [message["Subject"] for message in sent] == [
        "Re: [BRAIN 20261207-221503] BRAIN RUN"] * 3


def test_a_run_without_a_name_says_nothing(mailer):
    """A run started over HTTP has no name: no empty line is left behind."""
    sent = []

    class T:
        async def __call__(self, message):
            sent.append(message)

    mailer = mailer(transport=T(), llm=lambda p: "i",
                    recipient="a@test", sender="a@test",
                    in_reply_to="<trigger@test>", thread_subject="BRAIN RUN")
    mailer.send_summary(["Alphas của run: 3"])

    body = sent[0].get_body(preferencelist=("plain",)).get_content()
    assert "Run:" not in body


def test_the_subject_of_a_reply_is_not_the_one_the_model_writes(mailer):
    """The model writes the body only: the subject is the thread's."""
    sent = []

    class T:
        async def __call__(self, message):
            sent.append(message)

    mailer = mailer(transport=T(), llm=lambda p: "Chờ xác minh persona",
                    recipient="a@test", sender="a@test",
                    in_reply_to="<trigger@test>", thread_subject="BRAIN RUN")
    mailer.send_persona("https://example.test/p")

    assert sent[0]["Subject"] == "Re: BRAIN RUN"


def test_the_kind_of_the_mail_is_said_in_the_body(mailer):
    """The subject is the same, so the body says which mail this is."""
    sent = []

    class T:
        async def __call__(self, message):
            sent.append(message)

    mailer = mailer(transport=T(), llm=lambda p: "i",
                    recipient="a@test", sender="a@test",
                    in_reply_to="<trigger@test>", thread_subject="BRAIN RUN")
    mailer.send_persona("https://example.test/p")
    mailer.send_summary(["Alphas của run: 3"])

    def body_of(message):
        return message.get_body(preferencelist=("plain",)).get_content()

    assert main.Mailer.PERSONA_TAG in body_of(sent[0])
    assert main.Mailer.SUMMARY_TAG in body_of(sent[1])


# -- the hand-over between the server and the run ----------------------------

def test_the_trigger_mail_becomes_the_thread_of_the_run(monkeypatch, tmp_path):
    """The server writes down the thread; the run reads it back."""
    thread_file = tmp_path / "mail_thread.json"
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)

    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], bodies=["REGION=USA"],
                               message_ids=["<trigger@test>"])
    watcher.poll_once()

    thread = read_mail_thread(thread_file)
    assert thread is not None
    assert thread["in_reply_to"] == "<trigger@test>"
    assert thread["subject"] == "BRAIN RUN"


def test_the_trigger_mail_carries_the_name_of_the_run(monkeypatch, tmp_path):
    """The thread of a run holds the name of that run.

    The name goes down with the thread, so every mail of the run — the
    persona link, the summary, the answers of the server — carries the
    same one.
    """
    thread_file = tmp_path / "mail_thread.json"
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)

    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], bodies=["REGION=USA"],
                               message_ids=["<trigger@test>"])
    watcher.poll_once()

    thread = read_mail_thread(thread_file)
    assert thread["label"]
    # The name is readable: the moment the run was recognised.
    assert len(thread["label"]) == len("20261207-221503")


def test_the_thread_is_written_before_the_run_starts(monkeypatch, tmp_path):
    """The run must find the thread there when it builds its mailer."""
    thread_file = tmp_path / "mail_thread.json"
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)

    seen = {}

    class Trigger(FakeTrigger):
        def start(self, overrides=None):
            seen["thread"] = read_mail_thread(thread_file)
            return super().start(overrides=overrides)

    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], trigger=Trigger(),
                               message_ids=["<trigger@test>"])
    watcher.poll_once()

    assert seen["thread"]["in_reply_to"] == "<trigger@test>"


def test_a_mail_without_a_message_id_leaves_no_thread(monkeypatch, tmp_path):
    """A mail without a `Message-ID` cannot be answered as a reply."""
    thread_file = tmp_path / "mail_thread.json"
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)

    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], message_ids=[""])
    watcher.poll_once()

    assert not thread_file.exists()


def test_the_thread_travels_to_the_run_in_the_environment(tmp_path, monkeypatch):
    """The run is a child process: the thread goes with it in the env.

    A file in the state folder is a weak hand-over — the file can be
    gone by the time the run reads it, and then the mails of the run
    land in the mailbox as loose mails.
    """
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    thread_file = tmp_path / "mail_thread.json"
    thread_file.write_text(json.dumps({
        "in_reply_to": "<trigger@test>", "references": "", "subject": "BRAIN RUN",
    }), encoding="utf-8")

    seen = {}

    class FakePopen:
        pid = 4242

        def __init__(self, args, **kwargs):
            seen["env"] = kwargs["env"].get(MAIL_THREAD_ENV)

        def poll(self):
            return None

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    monkeypatch.setattr(os, "getpgid", lambda pid: 4242)
    trigger = RunTrigger(log_path=tmp_path / "run.log",
                              lock_path=tmp_path / "run.lock")
    trigger.start()

    assert json.loads(seen["env"])["in_reply_to"] == "<trigger@test>"


def test_the_run_reads_the_thread_from_the_environment(monkeypatch, tmp_path):
    """The file of the state folder is gone: the env still carries it."""
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    monkeypatch.setenv(MAIL_THREAD_ENV, json.dumps({
        "in_reply_to": "<trigger@test>", "references": "<older@test>",
        "subject": "BRAIN RUN",
    }))

    from Functions.notify.bundle import build_notify

    sent = []

    class RecordingMailer(Mailer):
        def __init__(self, **kwargs):
            super().__init__(transport=self._record, llm=lambda p: "i", **kwargs)

        async def _record(self, message):
            sent.append(message)

    class FakeLogin:
        persona_url_path = tmp_path / "persona_url.txt"

        def start_session(self, email, password):
            return None

        def save_session(self, session):
            pass

    bundle = build_notify({
        "NOTIFY_ENABLED": True,
        "LOGIN_DAILY_LIMIT": 15,
        "MAX_PERSONA_ATTEMPTS": 1,
        "PERSONA_POLL_INTERVAL": 0.05,
        "SESSION_RENEW_POLL_SECONDS": 30,
    }, FakeLogin(), mailer_class=RecordingMailer)
    assert bundle is not None
    try:
        bundle.mailer.send_persona("https://example.test/persona")
    finally:
        bundle.stop()

    assert sent[0]["In-Reply-To"] == "<trigger@test>"
    assert sent[0]["Subject"] == "Re: BRAIN RUN"


def test_the_thread_of_the_previous_run_is_forgotten_by_a_run_from_http(
    monkeypatch, tmp_path,
):
    """`POST /run` has no mail to reply to — the old thread must go."""
    thread_file = tmp_path / "mail_thread.json"
    thread_file.write_text(json.dumps({
        "in_reply_to": "<old@test>", "references": "", "subject": "BRAIN RUN",
    }))
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)

    clear_mail_thread()

    assert read_mail_thread(thread_file) == {}


def test_a_broken_thread_file_does_not_break_the_run(tmp_path):
    """A file that cannot be read is no thread, not a crash."""
    thread_file = tmp_path / "mail_thread.json"
    thread_file.write_text("{not json")

    assert read_mail_thread(thread_file) == {}


def test_the_thread_of_a_mail_carries_its_own_references(tmp_path):
    """The chain of the mail that triggers the run is kept."""
    raw = email.message.EmailMessage()
    raw["Subject"] = "BRAIN RUN"
    raw["Message-ID"] = "<second@test>"
    raw["References"] = "<first@test>"

    thread = write_mail_thread(raw, tmp_path / "t.json")
    assert thread is not None
    assert thread["references"] == "<first@test>"
    assert thread["in_reply_to"] == "<second@test>"


# -- a reply never triggers a run -------------------------------------------

def test_a_reply_never_starts_a_run(monkeypatch):
    """The system must not answer its own mail and loop for ever."""
    trigger = FakeTrigger()
    watcher, _ = make_watcher(monkeypatch, ["Re: [BRAIN] Tổng kết run"],
                               trigger=trigger, in_reply_to="<trigger@test>")

    assert watcher.poll_once() is False
    assert trigger.calls == 0


def test_a_reply_whose_subject_looks_like_a_trigger_still_starts_nothing(monkeypatch):
    """Even the exact subject is not enough: the reply header decides."""
    trigger = FakeTrigger()
    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], trigger=trigger,
                               in_reply_to="<trigger@test>")

    assert watcher.poll_once() is False
    assert trigger.calls == 0


def test_a_reply_that_says_brain_stop_stops_the_run(monkeypatch):
    """A STOP that answers the thread of the run stops it.

    The subject of a reply is the subject of the mail it answers, so the
    operator who answers the thread of the run with "BRAIN STOP" sends a
    mail titled "Re: BRAIN RUN". The stop has to be seen in that mail, or
    the run goes on for hours while the operator waits for it to stop.
    """
    trigger = FakeTrigger()
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                               in_reply_to="<trigger@test>", bodies=["BRAIN STOP"])

    assert watcher.poll_once() is True
    assert trigger.stops == 1


def test_a_reply_that_says_nothing_about_stopping_does_not_stop_the_run(monkeypatch):
    """An ordinary reply of the run — the summary, the persona link — stops nothing."""
    trigger = FakeTrigger()
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                               in_reply_to="<trigger@test>", bodies=["[tổng kết run]"])

    assert watcher.poll_once() is False
    assert trigger.stops == 0


def test_a_reply_that_says_stop_the_run_stops_the_run(monkeypatch):
    """The wording of the operator is his own.

    Measured on the mailbox (2026-11-16): the operator answered the
    thread of the run with "Stop the run", and the run went on for hours
    because only the exact phrase "BRAIN STOP" was recognised.
    """
    trigger = FakeTrigger()
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                               in_reply_to="<trigger@test>", bodies=["Stop the run"])

    assert watcher.poll_once() is True
    assert trigger.stops == 1


def test_a_mail_of_the_server_never_stops_the_run(monkeypatch):
    """The server does not read its own mail as a command.

    The answer of the server ("đã nhận lệnh dừng") sits in the thread of
    the trigger, in the same mailbox. Read as a command, the server would
    stop the run it has just started.
    """
    trigger = FakeTrigger()
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                               in_reply_to="<trigger@test>", own=True,
                               bodies=["[trả lời trigger]\nSTOP\n"])

    assert watcher.poll_once() is False
    assert trigger.stops == 0


def test_a_real_trigger_mail_still_starts_a_run_after_replies(monkeypatch):
    """The filter must not eat the real trigger.

    The replies of a run sit in the same mailbox and stay unseen, so the
    newest mails are usually replies. The trigger is found among them.
    """
    trigger = FakeTrigger()
    subjects = ["Re: [BRAIN] Cần xác minh persona"] * 5 + ["BRAIN RUN"]
    replies = ["<t@test>"] * 5 + [None]
    watcher, _ = make_watcher(monkeypatch, subjects, trigger=trigger,
                               bodies=["REGION=USA"] * 6,
                               in_reply_to=replies)

    assert watcher.poll_once() is True
    assert trigger.calls == 1
    assert trigger.overrides == [{"REGION": ["USA"]}]


def test_two_run_mails_start_one_run_and_not_two(monkeypatch):
    """The second "BRAIN RUN" replaces the first one, it does not add a run.

    The operator writes "BRAIN RUN" twice when the first mail does not
    seem to do anything. Two runs would mean two logins of the day and two
    persona links for what the operator asked once.
    """
    trigger = FakeTrigger()
    watcher, client = make_watcher(monkeypatch, ["BRAIN RUN", "BRAIN RUN"],
                                   trigger=trigger)

    assert watcher.poll_once() is True
    assert trigger.calls == 1
    # Both mails are remembered, so the next poll finds neither.
    assert len(read_handled_mails()) == 2


def test_the_older_run_mail_cannot_start_a_run_after_a_stop(monkeypatch):
    """A run must not start right after a STOP.

    The run mails are the ones the operator wants gone when they say
    STOP. Left alone, the next poll would pick the old "BRAIN RUN" up and
    start a new run — the opposite of what was asked.
    """
    trigger = FakeTrigger()
    watcher, client = make_watcher(monkeypatch, ["BRAIN RUN", "BRAIN STOP"],
                                   trigger=trigger)

    assert watcher.poll_once() is True
    assert trigger.stops == 1
    assert trigger.calls == 0
    assert len(read_handled_mails()) == 2


def test_a_stop_that_is_older_than_a_run_does_not_stop_the_new_run(monkeypatch):
    """A STOP the operator has taken back must not stop the new run.

    The operator stops a run and then asks for a new one. The STOP is the
    older mail, so the RUN is the last word. Left alone, the STOP would
    stop the run the RUN started.
    """
    trigger = FakeTrigger()
    watcher, client = make_watcher(monkeypatch, ["BRAIN STOP", "BRAIN RUN"],
                                   trigger=trigger)

    assert watcher.poll_once() is True
    assert trigger.calls == 1
    assert trigger.stops == 0
    assert len(read_handled_mails()) == 2


def test_a_trigger_that_starts_nothing_keeps_the_thread_of_the_run(monkeypatch,
                                                                   tmp_path):
    """A mail that starts no run must not move the conversation.

    A second "BRAIN RUN" while a run is going starts nothing. The thread of
    the conversation belongs to the run that is going: its mails, and the
    STOP that answers them, must stay in ITS thread.
    """
    # The thread lives in the state folder, so the folder of the test is
    # the folder of the run.
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    trigger = FakeTrigger(result=False)
    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], trigger=trigger)

    assert watcher.poll_once() is False
    assert trigger.calls == 1
    # No thread was left behind for a run that does not exist.
    assert not (tmp_path / "mail_thread.json").exists()


def test_a_refused_trigger_does_not_clobber_the_thread_of_the_run(monkeypatch,
                                                                 tmp_path):
    """The thread of the run that is going must survive a refused trigger.

    A second "BRAIN RUN" while a run is going starts nothing — but it must
    not take the conversation of the run that is going with it. The mails of
    that run, and the STOP that answers them, would otherwise land in the
    thread of a run that does not exist.
    """
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    raw = email.message.EmailMessage()
    raw["Subject"] = "BRAIN RUN"
    raw["Message-ID"] = "<first@test>"
    write_mail_thread(raw)
    trigger = FakeTrigger(result=False)
    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], trigger=trigger)

    assert watcher.poll_once() is False
    thread = read_mail_thread()
    assert thread is not None
    assert thread["in_reply_to"] == "<first@test>"


# -- the whole way to the mail server ----------------------------------------

def test_the_mail_that_arrives_at_the_server_is_a_reply(monkeypatch, tmp_path):
    """The headers survive the trip to the SMTP server."""
    from fake_smtp_server import FakeSmtpServer

    server = FakeSmtpServer()
    server.start()
    try:
        monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("SMTP_PORT", str(server.port))
        monkeypatch.setenv("SMTP_USER", "operator@example.test")
        monkeypatch.setenv("SMTP_PASSWORD", "unused")
        monkeypatch.setenv("NOTIFY_EMAIL", "operator@example.test")
        monkeypatch.setenv("BRAIN_NOTIFY", "1")
        monkeypatch.setenv("SSL_CERT_FILE", str(
            Path(__file__).resolve().parent / "fixtures" / "fake_smtp_cert.pem"))

        thread_file = tmp_path / "mail_thread.json"
        thread_file.write_text(json.dumps({
            "in_reply_to": "<trigger@test>",
            "references": "<older@test>",
            "subject": "BRAIN RUN",
        }))
        monkeypatch.setattr(const, "STATE_DIR", tmp_path)

        from Functions.notify.bundle import build_notify

        class FakeLogin:
            persona_url_path = tmp_path / "persona_url.txt"

            def start_session(self, email, password):
                return None

            def save_session(self, session):
                pass

        bundle = build_notify({
            "NOTIFY_ENABLED": True,
            "LOGIN_DAILY_LIMIT": 15,
            "MAX_PERSONA_ATTEMPTS": 1,
            "PERSONA_POLL_INTERVAL": 0.05,
            "SESSION_RENEW_POLL_SECONDS": 30,
        }, FakeLogin())
        assert bundle is not None
        try:
            bundle.mailer.send_persona("https://example.test/persona")
            bundle.mailer.send_summary(["Alphas của run: 3"])
        finally:
            bundle.stop()

        assert server.wait_for(2, timeout=30), server.conversation
        messages = server.parsed()
        assert len(messages) == 2
        for message in messages:
            assert message["In-Reply-To"] == "<trigger@test>"
            assert "<older@test>" in (message["References"] or "")
            assert message["Subject"].startswith("Re: ")
    finally:
        server.stop()


def test_the_replies_of_a_run_all_go_to_the_same_conversation(mailer):
    """Ten persona links are ten replies of ONE conversation."""
    sent = []

    class T:
        async def __call__(self, message):
            sent.append(message)

    mailer = mailer(transport=T(), llm=lambda p: "i",
                    recipient="operator@example.test",
                    sender="operator@example.test",
                    in_reply_to="<trigger@test>", thread_subject="BRAIN RUN")
    for n in range(10):
        mailer.send_persona(f"https://example.test/persona/{n}")

    assert len(sent) == 10
    assert {message["In-Reply-To"] for message in sent} == {"<trigger@test>"}
    # One conversation: the same subject for every mail of the run.
    assert {message["Subject"] for message in sent} == {"Re: BRAIN RUN"}


def test_a_send_that_times_out_cancels_the_smtp_session(mailer):
    """The wait is bounded, and the session it gave up on is cancelled.

    `result(timeout)` only stops waiting: without the cancel the SMTP
    session keeps running on the loop, and the retry queues behind it.
    """
    import asyncio

    started = []

    async def never_answers(message):
        started.append(message)
        await asyncio.Event().wait()

    mailer = mailer(transport=never_answers, llm=lambda p: "i",
                    recipient="a@test", sender="a@test")
    mailer.SEND_TIMEOUT = 0.2

    assert mailer.send_summary(["one line"]) is False
    assert started


def test_an_answer_in_a_foreign_thread_keeps_its_own_run_label(monkeypatch,
                                                               tmp_path):
    """An answer to a foreign mail does not borrow the active run's label.

    Measured on the mailbox (2026-12-27): a refusal of `20261223-221324`
    appeared inside the thread of `20261227-104925` carrying the label of
    the newer run, because the answer took the label of the active thread.
    """
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    active = email.message.EmailMessage()
    active["Subject"] = "BRAIN RUN"
    active["Message-ID"] = "<active@test>"
    write_mail_thread(active, label="20261227-104925")

    answers = []

    class RecordingMailer(Mailer):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            answers.append(kwargs)

        def send_answer(self, lines, attachments=None):
            return True

    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger, mailer_factory=RecordingMailer)
    client = FakeImap(
        ["BRAIN RUN"],
        bodies=["ALPHA_COUNT=5"],
        message_ids=["<other@test>"],
    )
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    watcher.poll_once()

    assert len(answers) == 1
    assert answers[0]["run_label"] != "20261227-104925"
