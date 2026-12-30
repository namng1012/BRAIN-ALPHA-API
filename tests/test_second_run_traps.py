"""Ba cạm bẫy của chuỗi "run → stop → run lại".

Chuỗi của operator:

    "gửi 1 email BRAIN RUN, verify persona, cho chạy 5 phút rồi stop
     the run. 10 phút sau lại gửi 1 BRAIN RUN nữa."

Server **có** sống suốt chuỗi đó — nó là một tiến trình riêng, run là
tiến trình con. Nhưng ba điều có thể làm run thứ hai **không** bắt đầu,
và cả ba đều im lặng:

1. Run thứ hai gửi **trong thread cũ** (mail client giữ luồng) ⇒ subject
   thành "Re: BRAIN RUN" ⇒ không phải trigger, và bị bỏ qua.
2. Run thứ hai đến khi run thứ nhất **còn unwind** ⇒ bị từ chối với lý do
   "một run đang chạy".
3. Lock file còn lại ⇒ run thứ hai bị từ chối dù không có run nào.

Offline: mailbox giả, trigger giả.
"""

import main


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
        import email.message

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
    def __init__(self):
        self.running = False
        self.started = []
        self.stops = 0

    def start(self, overrides=None):
        if self.running:
            return False
        self.running = True
        self.started.append(overrides)
        return True

    def stop(self):
        self.stops += 1
        return True

    def finish(self):
        self.running = False

    def status(self):
        return {"state": "running" if self.running else "finished",
                "started_at": "2026-11-17T08:00:00+07:00"}


class FakeAnswerMailer:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.answers = []

    def send_answer(self, lines):
        self.answers.append(list(lines))
        return True

    def stop(self):
        pass


def make_watcher(monkeypatch, trigger):
    watcher = main.MailTrigger(trigger=trigger,
                               mailer_factory=lambda **kw: FakeAnswerMailer())
    return watcher


def put_mailbox(monkeypatch, watcher, subjects, bodies=None, message_ids=None,
                in_reply_to=None):
    client = FakeImap(subjects, bodies, message_ids, in_reply_to)
    monkeypatch.setattr(watcher, "_connect", lambda: client)
    return client


# -- cạm bẫy 1: mail gửi trong thread cũ ---------------------------------

def test_a_run_mail_sent_inside_the_old_thread_starts_the_run(monkeypatch,
                                                              tmp_path):
    """Mail client giữ luồng: subject thành "Re: BRAIN RUN" ⇒ vẫn chạy.

    Cạm bẫy lớn nhất của chuỗi "10 phút sau lại gửi 1 BRAIN RUN nữa"
    là mail client giữ luồng: operator bấm Reply trong luồng cũ, mail
    mang `In-Reply-To` và subject thành "Re: BRAIN RUN".

    Trước 2026-11-27 mail đó bị bỏ qua vì mọi reply đều bị coi là mail
    của hệ thống. Hệ quả đo được trên mailbox thật: operator sửa một
    giá trị sai rồi reply lại trong luồng ⇒ không có run, không có câu
    trả lời, im lặng.

    Nay một reply **mang knob** là một trigger. Reply không mang knob
    (operator bấm Reply rồi không gõ gì) vẫn bị bỏ qua — xem test kế.
    """
    trigger = FakeTrigger()
    watcher = make_watcher(monkeypatch, trigger)

    put_mailbox(monkeypatch, watcher, ["Re: BRAIN RUN"], ["ALPHA_COUNT=45"],
                message_ids=["<run2@test>"], in_reply_to=["<run1@test>"])

    assert watcher.poll_once() is True
    assert trigger.started == [{"ALPHA_COUNT": 45}]


def test_a_reply_inside_the_old_thread_without_knobs_starts_nothing(monkeypatch,
                                                                    tmp_path):
    """Reply rỗng là mail của hệ thống, không phải lệnh của operator.

    Các mail của một run (persona link, tổng kết) nằm trong cùng hộp
    thư và cũng là reply. Chúng đã được loại trừ bằng header
    `X-Brain-Trigger`, nhưng một reply **không có header đó** và không
    mang knob thì không phải lệnh — nó không được chạy.
    """
    trigger = FakeTrigger()
    watcher = make_watcher(monkeypatch, trigger)

    put_mailbox(monkeypatch, watcher, ["Re: BRAIN RUN"], [""],
                message_ids=["<run2@test>"], in_reply_to=["<run1@test>"])

    assert watcher.poll_once() is False
    assert trigger.started == []


def test_a_run_mail_sent_as_a_new_conversation_starts_a_run(monkeypatch,
                                                            tmp_path):
    """Mail MỚI (không `In-Reply-To`) với subject đúng ⇒ chạy."""
    trigger = FakeTrigger()
    watcher = make_watcher(monkeypatch, trigger)

    put_mailbox(monkeypatch, watcher, ["BRAIN RUN"], ["ALPHA_COUNT=45"],
                message_ids=["<run2@test>"])

    assert watcher.poll_once() is True
    assert trigger.started == [{"ALPHA_COUNT": 45}]


# -- cạm bẫy 2: run trước còn unwind --------------------------------------

def test_a_run_mail_that_arrives_while_the_run_unwinds_is_refused(monkeypatch,
                                                                  tmp_path):
    """STOP không giết run ngay: run chờ simulation đang chạy.

    Run thứ hai gửi quá sớm sẽ bị từ chối. Run thứ nhất mất tối đa
    `SUBMIT_POLL_TIMEOUT_SECONDS` (120 s) để trả kết quả simulation đang
    chạy, rồi mới chết — nên "10 phút sau" là đủ, nhưng "1 phút sau"
    thì không.
    """
    trigger = FakeTrigger()
    mailer = FakeAnswerMailer()
    watcher = main.MailTrigger(trigger=trigger,
                               mailer_factory=lambda **kw: mailer)

    put_mailbox(monkeypatch, watcher, ["BRAIN RUN"], [""],
                message_ids=["<run1@test>"])
    watcher.poll_once()

    put_mailbox(monkeypatch, watcher, ["Re: BRAIN RUN"], ["Stop the run"],
                message_ids=["<stop1@test>"], in_reply_to=["<run1@test>"])
    watcher.poll_once()
    # Run chưa chết: nó đang unwind.
    assert trigger.running is True

    put_mailbox(monkeypatch, watcher, ["BRAIN RUN"], [""],
                message_ids=["<run2@test>"])
    assert watcher.poll_once() is False
    assert len(trigger.started) == 1
    assert any("A run is going" in line for answer in mailer.answers for line in answer)

    # Run chết xong: lần poll sau thì run thứ hai chạy được.
    trigger.finish()
    put_mailbox(monkeypatch, watcher, ["BRAIN RUN"], [""],
                message_ids=["<run3@test>"])
    assert watcher.poll_once() is True
    assert len(trigger.started) == 2


# -- mail bị ghi đè: phải BÁO, không báo là im lặng -----------------------

def test_a_second_run_mail_replaces_the_first_and_says_so(monkeypatch,
                                                          tmp_path):
    """Hai mail BRAIN RUN liên tiếp: mail mới thay mail cũ, và phải báo.

    Mail mới là lệnh cuối của operator, nên mail cũ không chạy — đúng.
    Nhưng mail cũ bị đánh dấu "đã xử lý" mà không chạy, nên nếu im lặng
    thì operator chờ một run không bao giờ tới. Lời báo nằm trong thread
    của mail mới, cùng thread với các mail của run.
    """
    trigger = FakeTrigger()
    mailer = FakeAnswerMailer()
    watcher = main.MailTrigger(trigger=trigger,
                               mailer_factory=lambda **kw: mailer)

    put_mailbox(monkeypatch, watcher, ["BRAIN RUN", "BRAIN RUN"],
                ["ALPHA_COUNT=10", "ALPHA_COUNT=20"],
                message_ids=["<run1@test>", "<run2@test>"])

    assert watcher.poll_once() is True
    # Chỉ mail mới chạy: mail cũ bị ghi đè.
    assert trigger.started == [{"ALPHA_COUNT": 20}]
    assert any("Superseded" in line for answer in mailer.answers for line in answer)


def test_a_single_run_mail_says_nothing_about_overwriting(monkeypatch,
                                                           tmp_path):
    """Một mail BRAIN RUN đơn lẻ: không có gì bị ghi đè, không báo bừa."""
    trigger = FakeTrigger()
    mailer = FakeAnswerMailer()
    watcher = main.MailTrigger(trigger=trigger,
                               mailer_factory=lambda **kw: mailer)

    put_mailbox(monkeypatch, watcher, ["BRAIN RUN"], ["ALPHA_COUNT=10"],
                message_ids=["<run1@test>"])

    assert watcher.poll_once() is True
    assert not any("Superseded" in line for answer in mailer.answers for line in answer)
