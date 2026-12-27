"""The trigger by mail: the run that a mail starts.

The mailbox is never touched here: a fake IMAP client answers, so the
test says nothing about the network and nothing about the account of
the machine.

What is checked:

- which subject starts a run, and which does not;
- that a trigger mail starts the run and is remembered by its
  `Message-ID`, so the same mail does not start it twice;
- that a mailbox that cannot be read does not stop the watcher.
"""

import email.message

import pytest

import main
from Functions.notify.mail_thread import read_handled_mails
from Functions.trigger import mail_trigger
from Functions.trigger.mail_trigger import MAIL_SCAN_LIMIT

# -- a fake mailbox ----------------------------------------------------------


class FakeImap:
    """The answer of a mailbox that holds a few mails.

    The shape of the fetch answer is the one of `imaplib`: for each mail
    a pair and then a closing parenthesis.
    """

    def __init__(self, subjects, bodies=None):
        self.subjects = list(subjects)
        self.bodies = list(bodies) if bodies else [""] * len(self.subjects)
        self.stored = []
        self.logged_out = False
        # The uids of the mails the mailbox has already marked as read.
        # The watcher must not care: Gmail marks the copy of a mail the
        # operator sends to himself as read the moment it arrives.
        self.seen = set()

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
        payload = []
        for uid in wanted:
            raw = email.message.EmailMessage()
            raw["Subject"] = self.subjects[uid - 1]
            raw["Message-ID"] = f"<m{uid}@test>"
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
    def __init__(self, result=True, spawn_error=None):
        self.calls = 0
        self.result = result
        self.overrides = []
        self.stops = 0
        # The error the spawn raises, when the run cannot be started.
        self.spawn_error = spawn_error

    def start(self, overrides=None):
        self.calls += 1
        self.overrides.append(overrides)
        if self.spawn_error is not None:
            raise self.spawn_error
        return self.result

    def stop(self):
        self.stops += 1
        return True

    def status(self):
        return {"state": "running", "started_at": "2026-11-16T07:17:37+07:00"}


class FakeAnswerMailer:
    """A mailer that records the answers of the server."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.answers = []

    def send_answer(self, lines):
        self.answers.append(lines)
        return True

    def stop(self):
        pass


def make_watcher(monkeypatch, subjects, trigger=None, bodies=None,
                 mailer_factory=None):
    """A watcher whose mailbox is the fake one."""
    watcher = main.MailTrigger(trigger=trigger or FakeTrigger(),
                               mailer_factory=mailer_factory)
    client = FakeImap(subjects, bodies)
    monkeypatch.setattr(watcher, "_connect", lambda: client)
    return watcher, client


# -- the subject -------------------------------------------------------------


@pytest.mark.parametrize("subject", [
    "BRAIN RUN",
    "brain run",
    "  BRAIN RUN  ",
    "Brain Run",
])
def test_the_subject_that_starts_a_run(subject):
    assert main.mail_trigger_matches(subject) is True


@pytest.mark.parametrize("subject", [
    "Hello",
    "BRAIN RUNNING",
    "Re: BRAIN RUN",
    "Fwd: BRAIN RUN",
    "",
    None,
])
def test_a_subject_that_does_not_start_a_run(subject):
    assert main.mail_trigger_matches(subject) is False


@pytest.mark.parametrize("subject", [
    "Re: [BRAIN 20261223-221324] BRAIN STOP",
    "[BRAIN 20261223-221324] BRAIN STOP",
])
def test_the_label_of_the_run_does_not_hide_a_stop(subject):
    """The reply inherits the subject of the run, label included.

    A STOP written into the thread of a run is titled
    "Re: [BRAIN <label>] BRAIN RUN", and the label must not turn it into a
    mail the watcher does not recognise.
    """
    assert main.MailTrigger.subject_stops_run(subject) is True


def test_the_label_of_the_run_does_not_hide_a_run_subject():
    """A fresh `BRAIN RUN` that carries the label is still a run."""
    assert main.mail_trigger_matches(
        "[BRAIN 20261223-221324] BRAIN RUN") is True


def test_the_host_of_the_mailbox_is_the_imap_one(monkeypatch):
    """`smtp.gmail.com` is not `imap.gmail.com`.

    The IMAP host is derived from the SMTP one instead of being a new
    key of `.env`: the two belong to the same provider and only one of
    them is written down.
    """
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")

    assert main.imap_host() == "imap.gmail.com"


def test_the_host_of_the_mailbox_of_another_provider(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.mail.yahoo.com")

    assert main.imap_host() == "imap.mail.yahoo.com"


# -- the poll ----------------------------------------------------------------


def test_a_mail_that_asks_for_a_run_starts_it(monkeypatch):
    trigger = FakeTrigger()
    watcher, client = make_watcher(monkeypatch, ["Hello", "BRAIN RUN"], trigger)

    assert watcher.poll_once() is True
    assert trigger.calls == 1


def test_a_mail_that_arrives_already_read_still_starts_a_run(monkeypatch):
    """A trigger the operator sent himself is "read" the moment it arrives.

    Gmail marks the copy of a mail the operator sends to himself as read
    right away — the mail was "read" by the client that sent it. A
    watcher that searched `UNSEEN` therefore never saw the trigger the
    operator wrote in his own webmail, which is exactly how the operator
    writes it (measured on the mailbox, 2026-11-16).

    The watcher asks by subject and remembers the mails it handled, so
    the flag of the mailbox does not decide anything.
    """
    trigger = FakeTrigger()
    watcher, client = make_watcher(monkeypatch, ["BRAIN RUN"], trigger)
    client.seen = {1}

    assert watcher.poll_once() is True
    assert trigger.calls == 1


def test_the_trigger_mail_is_remembered(monkeypatch):
    """One mail, one action.

    The mail is remembered by its `Message-ID`, so the next poll does not
    find it again and does not start a second run. The "\\Seen" flag
    cannot say that: Gmail marks the copy of a mail the operator sends
    to himself as read the moment it arrives.
    """
    trigger = FakeTrigger()
    watcher, client = make_watcher(monkeypatch, ["BRAIN RUN"], trigger)

    watcher.poll_once()

    assert read_handled_mails() == ["<m1@test>"]


def test_a_mail_that_was_already_handled_starts_nothing(monkeypatch):
    """The second poll finds the same mail and does not act on it again."""
    trigger = FakeTrigger()
    watcher, client = make_watcher(monkeypatch, ["BRAIN RUN"], trigger)

    watcher.poll_once()
    watcher.poll_once()

    assert trigger.calls == 1


def test_a_mailbox_without_a_trigger_mail_starts_nothing(monkeypatch):
    trigger = FakeTrigger()
    watcher, client = make_watcher(monkeypatch, ["Hello", "Newsletter"], trigger)

    assert watcher.poll_once() is False
    assert trigger.calls == 0
    assert client.stored == []


def test_a_mail_that_asks_for_a_run_but_a_run_is_going_starts_nothing(monkeypatch):
    """The trigger is refused: one run at a time."""
    trigger = FakeTrigger(result=False)
    watcher, client = make_watcher(monkeypatch, ["BRAIN RUN"], trigger)

    assert watcher.poll_once() is False
    assert trigger.calls == 1


# -- the answers of the server -----------------------------------------------


def test_a_refused_trigger_is_answered_in_the_thread(monkeypatch):
    """A trigger that starts no run says WHY.

    Measured on the mailbox (2026-11-16): a `BRAIN RUN` with
    `ALPHA_COUNT=90` was refused because of the cap of the knob, and the
    operator heard nothing at all. The answer goes back into the thread
    of the mail that asked.
    """
    mailers = []

    def factory(**kwargs):
        mailer = FakeAnswerMailer(**kwargs)
        mailers.append(mailer)
        return mailer

    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], bodies=["ALPHA_COUNT=9999"],
                              mailer_factory=factory)

    assert watcher.poll_once() is False
    assert len(mailers) == 1
    assert "ALPHA_COUNT" in " ".join(mailers[0].answers[0])


def test_a_run_that_is_already_going_is_answered(monkeypatch):
    """The operator is told that a run is going, not left waiting."""
    mailers = []

    def factory(**kwargs):
        mailer = FakeAnswerMailer(**kwargs)
        mailers.append(mailer)
        return mailer

    trigger = FakeTrigger(result=False)
    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], trigger=trigger,
                              mailer_factory=factory)

    assert watcher.poll_once() is False
    assert len(mailers) == 1
    assert "already going" in " ".join(mailers[0].answers[0])


def test_a_stop_is_answered(monkeypatch):
    """The operator is told that his stop was heard."""
    mailers = []

    def factory(**kwargs):
        mailer = FakeAnswerMailer(**kwargs)
        mailers.append(mailer)
        return mailer

    trigger = FakeTrigger()
    watcher, _ = make_watcher(monkeypatch, ["BRAIN STOP"], trigger=trigger,
                              mailer_factory=factory)

    assert watcher.poll_once() is True
    assert trigger.stops == 1
    assert "Stop received" in " ".join(mailers[0].answers[0])


def test_the_answer_carries_the_thread_of_the_mail_it_answers(monkeypatch):
    """The answer is a REPLY: it belongs to the conversation of the trigger."""
    mailers = []

    def factory(**kwargs):
        mailer = FakeAnswerMailer(**kwargs)
        mailers.append(mailer)
        return mailer

    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], bodies=["ALPHA_COUNT=9999"],
                              mailer_factory=factory)

    watcher.poll_once()

    assert mailers[0].kwargs["in_reply_to"] == "<m1@test>"
    assert mailers[0].kwargs["thread_subject"] == "BRAIN RUN"


def test_a_run_that_cannot_be_started_is_answered_and_retried(monkeypatch):
    """A trigger that cannot start a run is NOT lost.

    The spawn can fail for a reason that is not "a run is going": the
    binary is missing, the PATH is wrong. Measured on 2026-12-04: the
    server ran under systemd, whose PATH has no ~/.local/bin, so
    `Popen(["uv", ...])` died with "No such file or directory: 'uv'" —
    the mail was consumed, no run started, and the operator was told
    nothing.

    So the mark of the mail is taken back (the next poll tries again),
    and the operator is told what happened.
    """
    mailers = []

    def factory(**kwargs):
        mailer = FakeAnswerMailer(**kwargs)
        mailers.append(mailer)
        return mailer

    trigger = FakeTrigger(spawn_error=OSError("No such file or directory: 'uv'"))
    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], trigger=trigger,
                              mailer_factory=factory)

    assert watcher.poll_once() is False
    # The mail is NOT remembered as handled: the next poll tries again.
    assert read_handled_mails() == []
    assert "Could not start the run" in " ".join(mailers[0].answers[0])


def test_a_run_that_cannot_be_started_is_retried_on_the_next_poll(monkeypatch):
    """The trigger is not lost: the second poll starts the run."""
    trigger = FakeTrigger(spawn_error=OSError("No such file or directory: 'uv'"))
    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], trigger=trigger)

    watcher.poll_once()
    trigger.spawn_error = None
    watcher.poll_once()

    assert trigger.calls == 2
    assert read_handled_mails() == ["<m1@test>"]


def test_the_newest_trigger_mail_wins(monkeypatch):
    trigger = FakeTrigger()
    watcher, client = make_watcher(monkeypatch, ["BRAIN RUN", "Hello"], trigger)

    assert watcher.poll_once() is True
    assert read_handled_mails() == ["<m1@test>"]


def test_only_the_newest_mails_are_read(monkeypatch):
    """The mailbox holds tens of thousands of mails.

    Reading the subject of each of them takes minutes — longer than the
    poll interval — so only the newest ones are read.

    The mailbox is read in TWO steps: the headers of the candidates
    first, then the bodies of the mails that are left. The bodies are
    the heavy part, so it is the bodies that the window limits.
    """
    watcher = main.MailTrigger(trigger=FakeTrigger())
    client = FakeImap(["Hello"] * 500 + ["BRAIN RUN"] * 500)
    monkeypatch.setattr(watcher, "_connect", lambda: client)
    fetched = []
    real_fetch = client.fetch

    def counting_fetch(message_set, parts):
        fetched.append(message_set)
        return real_fetch(message_set, parts)

    monkeypatch.setattr(client, "fetch", counting_fetch)

    watcher.poll_once()

    # The headers come first, and they are the cheap part: the window of
    # the days holds far more mails than the body fetch.
    assert len(fetched[0].split(b",")) == mail_trigger.MAIL_HEADER_LIMIT
    # The bodies are the ones the window of the scan limits.
    assert len(fetched[1].split(b",")) == MAIL_SCAN_LIMIT


def test_the_mailbox_is_left_in_a_clean_state(monkeypatch):
    watcher, client = make_watcher(monkeypatch, ["BRAIN RUN"])

    watcher.poll_once()

    assert client.logged_out is True


# -- the watcher -------------------------------------------------------------


def test_a_mailbox_that_cannot_be_read_does_not_stop_the_watcher(monkeypatch):
    """The network comes back: the watcher keeps watching."""
    watcher = main.MailTrigger(trigger=FakeTrigger(), poll_seconds=0.01)

    def broken_connect():
        raise OSError("no network")

    monkeypatch.setattr(watcher, "_connect", broken_connect)

    watcher.run_forever_in_background = None
    # The watcher is stopped by the event, not by the error.
    import threading

    thread = threading.Thread(target=watcher.run_forever, daemon=True)
    thread.start()
    watcher.stop()
    thread.join(timeout=2)

    assert not thread.is_alive()


def test_the_watcher_stops_when_it_is_told(monkeypatch):
    watcher = main.MailTrigger(trigger=FakeTrigger(), poll_seconds=0.01)
    watcher, client = make_watcher(monkeypatch, [])
    watcher.poll_seconds = 0.01

    import threading

    thread = threading.Thread(target=watcher.run_forever, daemon=True)
    thread.start()
    watcher.stop()
    thread.join(timeout=2)

    assert not thread.is_alive()


# -- the pairing of a mail with its uid ---------------------------------------


class DroppingImap(FakeImap):
    """A mailbox that loses a mail between the SEARCH and the FETCH.

    A mail that is expunged while the watcher is reading the mailbox is
    simply NOT in the answer of the FETCH — and every mail after it then
    sits one position ahead of the uid that was asked for.
    """

    def __init__(self, subjects, bodies=None, drop=()):
        super().__init__(subjects, bodies)
        # The uids that are missing from the answer.
        self.drop = set(drop)

    def fetch(self, message_set, parts):
        wanted = [int(uid) for uid in message_set.split(b",")]
        payload = []
        for uid in wanted:
            if uid in self.drop:
                continue
            raw = email.message.EmailMessage()
            raw["Subject"] = self.subjects[uid - 1]
            raw["Message-ID"] = f"<m{uid}@test>"
            raw.set_content(self.bodies[uid - 1])
            payload.append((f"1 (UID {uid} BODY[] {{1}}".encode(),
                            raw.as_bytes()))
            payload.append(b")")
        return ("OK", payload)


def test_a_mail_is_paired_with_its_own_uid(monkeypatch):
    """The uid of a mail comes from the answer of the server.

    A mail that is missing from the answer shifts every mail after it,
    so the position cannot say which mail is which. The UID that the
    server sends with the mail does.
    """
    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    # Three mails: uid 1 is a BRAIN RUN, uid 2 is dropped by the server,
    # uid 3 is a "Hello" that must not start anything.
    client = DroppingImap(["BRAIN RUN", "BRAIN RUN", "Hello"], drop=(2,))
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    watcher.poll_once()

    # The mail that started the run is the one of uid 1 — not the one of
    # uid 3 that the shifted position would have given.
    assert read_handled_mails() == ["<m1@test>"]


def test_a_mail_is_not_paired_by_position_when_the_answer_is_short(monkeypatch):
    """Without a UID in the answer, a shifted pairing is not trusted.

    A server that does not send the UID leaves the position as the only
    clue — and the position only says something when EVERY mail that was
    asked for is in the answer. When one is missing, the mails that are
    in the answer cannot be paired, so the watcher acts on none of them:
    acting on the wrong mail is worse than not acting.
    """
    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    # Three mails match the subject, so three uids are asked for; the
    # answer carries only two of them and no UID at all.
    client = DroppingImap(["BRAIN RUN", "BRAIN RUN", "BRAIN RUN"], drop=(2,))
    original_fetch = client.fetch

    def fetch_without_uid(message_set, parts):
        status, payload = original_fetch(message_set, parts)
        stripped = []
        for part in payload:
            if isinstance(part, tuple):
                stripped.append((b"1 (BODY[] {1}", part[1]))
            else:
                stripped.append(part)
        return status, stripped

    monkeypatch.setattr(client, "fetch", fetch_without_uid)
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    watcher.poll_once()

    assert read_handled_mails() == []


def test_a_full_answer_without_a_uid_still_pairs_by_position(monkeypatch):
    """A server that sends no UID still works, as long as nothing is missing.

    This is the case the fallback is for: the number of mails is the
    number of uids, so the position cannot have slipped.
    """
    trigger = FakeTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    client = FakeImap(["BRAIN RUN", "Hello"])
    original_fetch = client.fetch

    def fetch_without_uid(message_set, parts):
        status, payload = original_fetch(message_set, parts)
        stripped = []
        for part in payload:
            if isinstance(part, tuple):
                stripped.append((b"1 (BODY[] {1}", part[1]))
            else:
                stripped.append(part)
        return status, stripped

    monkeypatch.setattr(client, "fetch", fetch_without_uid)
    monkeypatch.setattr(watcher, "_connect", lambda: client)

    watcher.poll_once()

    assert read_handled_mails() == ["<m1@test>"]


def test_an_answer_of_an_old_thread_keeps_its_own_run_label(monkeypatch,
                                                            tmp_path):
    """A reply quoting an old run's subject is not stamped with the active run's label."""
    from Functions import constants as const
    from Functions.notify.mail_thread import write_mail_thread

    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    active = email.message.EmailMessage()
    active["Subject"] = "BRAIN RUN"
    active["Message-ID"] = "<active@test>"
    write_mail_thread(active, label="20261227-104925")

    mailers = []
    def factory(**kwargs):
        mailer = FakeAnswerMailer(**kwargs)
        mailers.append(mailer)
        return mailer

    watcher = main.MailTrigger(trigger=FakeTrigger(result=False),
                               mailer_factory=factory)
    message = email.message.EmailMessage()
    message["Subject"] = "Re: [BRAIN 20261223-221324] BRAIN RUN"
    message["Message-ID"] = "<old-refusal@test>"
    message["In-Reply-To"] = "<active@test>"
    message.set_content("[trigger reply]\r\nRun: 20261223-221324\r\n"
                        "Cannot run: knob unknown: MIN_COVERAGE.\r\n")

    watcher._answer(message, ["Cannot run: knob unknown: MIN_COVERAGE."])

    assert mailers[0].kwargs["run_label"] == "20261223-221324"
    assert mailers[0].kwargs["thread_subject"] == "Re: BRAIN RUN"
