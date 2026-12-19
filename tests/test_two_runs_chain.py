"""Hai lần chạy liên tiếp, có dừng ở giữa: server có còn sống?

Câu hỏi của operator:

    "gửi 1 email BRAIN RUN, verify persona, cho chạy 5 phút rồi stop
     the run. 10 phút sau lại gửi 1 BRAIN RUN nữa. Vậy server có chạy
     không?"

Chuỗi đó gồm bốn mốc, và mỗi mốc có một cách hỏng riêng:

1. `BRAIN RUN` lần 1 → run bắt đầu.
2. Verify persona → run đi tiếp (không chết vì thiếu xác minh).
3. "Stop the run" → run dừng graceful, gửi tổng kết + CSV.
4. `BRAIN RUN` lần 2, 10 phút sau → run thứ hai phải bắt đầu được.

Điểm mấu chốt của (4) là **lock file**: sau khi run thứ nhất bị dừng, cái
lock còn lại phải được nhả ra, nếu không thì run thứ hai bị từ chối với
lý do "một run đang chạy" — trong khi không có run nào còn chạy.

Offline: mailbox giả, trigger giả, không có platform, không có mail.
"""

import json
import time

import pytest

import main
from Functions import constants as const
from Functions.notify.mail_thread import read_handled_mails, read_mail_thread
from Functions.trigger.process import RunTrigger

# -- the stand-ins ---------------------------------------------------------

class FakeImap:
    """A mailbox that holds a few mails, in the shape of `imaplib`."""

    def __init__(self, subjects, bodies=None, message_ids=None, in_reply_to=None):
        self.subjects = list(subjects)
        self.bodies = list(bodies) if bodies else [""] * len(self.subjects)
        self.message_ids = (list(message_ids) if message_ids
                            else [f"<m{n}@test>" for n in range(len(self.subjects))])
        self.in_reply_to = in_reply_to
        self.stored = []
        self.logged_out = False

    def search(self, charset, *criteria):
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
            raw = _mail(self.subjects[uid - 1], self.bodies[uid - 1],
                        self.message_ids[uid - 1],
                        self.in_reply_to[uid - 1] if self.in_reply_to else None)
            payload.append((f"1 (UID {uid} BODY[] {{1}}".encode(), raw))
            payload.append(b")")
        return ("OK", payload)

    def store(self, uid, command, flags):
        self.stored.append((uid, flags))
        return ("OK", [b""])

    def logout(self):
        self.logged_out = True


def _mail(subject, body, message_id, in_reply_to=None):
    """A raw mail, in the bytes `imaplib` would hand over."""
    import email.message

    raw = email.message.EmailMessage()
    raw["Subject"] = subject
    raw["Message-ID"] = message_id
    if in_reply_to:
        raw["In-Reply-To"] = in_reply_to
    raw.set_content(body)
    return raw.as_bytes()


class FakeTrigger:
    """A trigger whose run can be started, stopped and ended.

    `running` is the truth the trigger keeps: the run is going until
    `finish()` says it ended. `start()` refuses while a run is going —
    exactly the single-flight rule of `RunTrigger`.
    """

    def __init__(self):
        self.running = False
        self.started = []
        self.stops = 0
        self._started_at = None

    def start(self, overrides=None):
        if self.running:
            return False
        self.running = True
        self.started.append(overrides)
        self._started_at = "2026-11-17T08:00:00+07:00"
        return True

    def stop(self):
        self.stops += 1
        # The signal does not end the run at once: the run unwinds, waits
        # for the simulations that are already on the platform, and only
        # then ends.
        return True

    def finish(self):
        """The run ended."""
        self.running = False

    def status(self):
        return {"state": "running" if self.running else "finished",
                "started_at": self._started_at}


class FakeAnswerMailer:
    """A mailer that records the answers of the server."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.answers = []

    def send_answer(self, lines):
        self.answers.append(list(lines))
        return True

    def stop(self):
        pass


# -- the chain -------------------------------------------------------------

def make_watcher(monkeypatch, trigger, mailer_factory=None):
    """A watcher whose mailbox is the fake one."""
    watcher = main.MailTrigger(trigger=trigger, mailer_factory=mailer_factory)
    return watcher


def put_mailbox(monkeypatch, watcher, subjects, bodies=None, message_ids=None,
                in_reply_to=None):
    """The mailbox the watcher will read at its next poll."""
    client = FakeImap(subjects, bodies, message_ids, in_reply_to)
    monkeypatch.setattr(watcher, "_connect", lambda: client)
    return client


def test_the_server_survives_a_run_that_is_stopped_and_a_second_run(
        monkeypatch, tmp_path):
    """Hai lần chạy liên tiếp, có dừng ở giữa: server vẫn chạy."""
    trigger = FakeTrigger()
    mailer = FakeAnswerMailer()
    watcher = make_watcher(monkeypatch, trigger, mailer_factory=lambda **kw: mailer)

    # -- 1. BRAIN RUN lần 1 --------------------------------------------------
    put_mailbox(monkeypatch, watcher, ["BRAIN RUN"], ["ALPHA_COUNT=45"],
                message_ids=["<run1@test>"])

    assert watcher.poll_once() is True
    assert trigger.started == [{"ALPHA_COUNT": 45}]
    assert trigger.running is True

    # -- 2. Verify persona: run đi tiếp -------------------------------------
    # Persona không phải một mail: nó là một link mà operator mở trong
    # trình duyệt. Server không cần biết, và run không chết.
    assert watcher.poll_once() is False
    assert trigger.running is True

    # -- 3. "Stop the run" trong thread --------------------------------------
    put_mailbox(monkeypatch, watcher, ["Re: BRAIN RUN"], ["Stop the run"],
                message_ids=["<stop1@test>"], in_reply_to=["<run1@test>"])

    assert watcher.poll_once() is True
    assert trigger.stops == 1

    # Run chưa chết ngay: nó đang unwind, chờ simulation đang chạy.
    assert trigger.running is True

    # -- 4. Run kết thúc ----------------------------------------------------
    trigger.finish()

    # -- 5. BRAIN RUN lần 2, 10 phút sau --------------------------------------
    put_mailbox(monkeypatch, watcher, ["BRAIN RUN"], ["ALPHA_COUNT=45"],
                message_ids=["<run2@test>"])

    assert watcher.poll_once() is True
    assert len(trigger.started) == 2
    assert trigger.running is True


def test_the_second_run_gets_its_own_thread(monkeypatch, tmp_path):
    """Mail của run thứ hai không nằm trong thread của run thứ nhất."""
    trigger = FakeTrigger()
    watcher = make_watcher(monkeypatch, trigger,
                           mailer_factory=lambda **kw: FakeAnswerMailer())

    put_mailbox(monkeypatch, watcher, ["BRAIN RUN"], [""],
                message_ids=["<run1@test>"])
    watcher.poll_once()
    first = read_mail_thread()
    assert first["in_reply_to"] == "<run1@test>"

    put_mailbox(monkeypatch, watcher, ["Re: BRAIN RUN"], ["Stop the run"],
                message_ids=["<stop1@test>"], in_reply_to=["<run1@test>"])
    watcher.poll_once()
    trigger.finish()

    put_mailbox(monkeypatch, watcher, ["BRAIN RUN"], [""],
                message_ids=["<run2@test>"])
    watcher.poll_once()
    second = read_mail_thread()

    assert second["in_reply_to"] == "<run2@test>"
    assert second["in_reply_to"] != first["in_reply_to"]


def test_a_run_that_was_stopped_does_not_block_the_next_one(monkeypatch,
                                                             tmp_path):
    """Lock file: sau khi run chết, lock phải được nhả ra.

    Đây là chỗ dễ vỡ nhất của chuỗi của operator: lock còn lại ⇒ run thứ
    hai bị từ chối với lý do sai ("đang có run") dù không có run nào.
    """
    lock = tmp_path / "run.lock"
    trigger = RunTrigger(log_path=tmp_path / "run.log", lock_path=lock)
    trigger._pgid = 4242
    trigger._write_lock(4242, "2026-11-17T08:00:00+07:00",
                        str(tmp_path / "run.log"))

    # Run đã chết: nhóm không còn sống.
    monkeypatch.setattr(trigger, "_group_alive", lambda pgid: False)

    status = trigger.status()

    assert status["state"] != "running"
    assert not lock.exists()


def test_the_watcher_is_alive_after_the_whole_chain(monkeypatch, tmp_path):
    """Vòng lặp vô tận: sau mọi mốc, watcher vẫn chờ mail kế tiếp."""
    trigger = FakeTrigger()
    watcher = make_watcher(monkeypatch, trigger,
                           mailer_factory=lambda **kw: FakeAnswerMailer())

    put_mailbox(monkeypatch, watcher, ["BRAIN RUN"], [""],
                message_ids=["<run1@test>"])
    watcher.poll_once()
    put_mailbox(monkeypatch, watcher, ["Re: BRAIN RUN"], ["Stop the run"],
                message_ids=["<stop1@test>"], in_reply_to=["<run1@test>"])
    watcher.poll_once()
    trigger.finish()
    put_mailbox(monkeypatch, watcher, ["BRAIN RUN"], [""],
                message_ids=["<run2@test>"])
    watcher.poll_once()

    # Watcher không tự dừng: `run_forever` sẽ poll lần nữa sau
    # MAIL_POLL_SECONDS.
    assert watcher._stop.is_set() is False


def test_every_mail_of_the_chain_is_remembered(monkeypatch, tmp_path):
    """Một mail, một hành động: poll sau không hành động lại.

    Nếu STOP không được nhớ, poll sau sẽ dừng run thứ hai (run mới nhất)
    thay vì run thứ nhất — và operator sẽ thấy run thứ hai chết ngay
    lúc nó vừa bắt đầu.
    """
    trigger = FakeTrigger()
    watcher = make_watcher(monkeypatch, trigger,
                           mailer_factory=lambda **kw: FakeAnswerMailer())

    put_mailbox(monkeypatch, watcher, ["BRAIN RUN"], [""],
                message_ids=["<run1@test>"])
    watcher.poll_once()

    put_mailbox(monkeypatch, watcher, ["Re: BRAIN RUN"], ["Stop the run"],
                message_ids=["<stop1@test>"], in_reply_to=["<run1@test>"])
    watcher.poll_once()

    handled = read_handled_mails()

    assert "<run1@test>" in handled
    assert "<stop1@test>" in handled


def test_a_second_run_mail_while_the_first_run_goes_is_refused(monkeypatch,
                                                               tmp_path):
    """Run thứ hai đến khi run thứ nhất còn chạy: bị từ chối, có trả lời.

    Đây là trường hợp lệ — nhưng lưu ý: sau khi operator bấm "Stop the
    run", run đầu **chưa** chết ngay (nó đang chờ simulation), nên một
    BRAIN RUN gửi quá sớm sẽ bị từ chối. Operator cần chờ vài phút sau
    khi stop để run thứ hai bắt đầu được.
    """
    trigger = FakeTrigger()
    mailer = FakeAnswerMailer()
    watcher = make_watcher(monkeypatch, trigger, mailer_factory=lambda **kw: mailer)

    put_mailbox(monkeypatch, watcher, ["BRAIN RUN"], [""],
                message_ids=["<run1@test>"])
    watcher.poll_once()

    put_mailbox(monkeypatch, watcher, ["BRAIN RUN"], [""],
                message_ids=["<run2@test>"])
    assert watcher.poll_once() is False
    assert len(trigger.started) == 1
    assert any("A run is going" in line for answer in mailer.answers for line in answer)
