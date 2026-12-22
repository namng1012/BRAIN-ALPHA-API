"""Một run, một thread mail: không có cuộc hội thoại thứ hai.

Yêu cầu của operator: mỗi run chỉ được có MỘT thread mail. Nếu đang
trigger hoặc đang run mà có mail khác xen vào, hệ thống phải trả lời
từ chối NGAY trong thread của mail xen vào đó, rồi tiếp tục với thread
của run — thread cũ không bị đụng tới.

Các tình huống ở đây:
    10|
- mail xen vào giữa run (không thuộc thread của run) bị từ chối, run
    đi tiếp, thread của run không đổi;
- mail của chính thread của run (Re: ...) vẫn được nghe: lệnh dừng và
    câu hỏi trạng thái đi trong thread đó;
- thread của run bị xóa khi run xong, để run sau có thread riêng.

Không mạng: hộp thư là IMAP giả.
"""

import email.message

import pytest

import main
from Functions import constants as const
from Functions.notify.mail_thread import (
    clear_mail_thread,
    read_handled_mails,
    read_mail_thread,
    write_mail_thread,
)
from test_mail_thread import FakeImap, FakeTrigger


class RunningTrigger(FakeTrigger):
    """A trigger that says a run is going."""

    def __init__(self, result=True, running=True):
        super().__init__(result=result)
        self.running = running

    def status(self):
        return {
            "state": "running" if self.running else "finished",
            "pid": 4242,
            "started_at": "2026-12-07T20:00:00+07:00",
            "finished_at": None,
            "log_path": None,
        }


class RecordingMailer:
    """A mailer that keeps the answers instead of sending them."""

    def __init__(self, sent, **kwargs):
        self.sent = sent
        self.kwargs = kwargs

    def send_answer(self, lines):
        self.sent.append((self.kwargs, list(lines)))
        return True

    def stop(self):
        pass


def make_watcher(monkeypatch, subjects, trigger=None, bodies=None, message_ids=None,
                 in_reply_to=None, sent=None):
    trigger = trigger or RunningTrigger()
    watcher = main.MailTrigger(trigger=trigger)
    client = FakeImap(subjects, bodies, message_ids, in_reply_to)
    monkeypatch.setattr(watcher, "_connect", lambda: client)
    watcher.mailer_factory = lambda **kwargs: RecordingMailer(
        sent if sent is not None else [], **kwargs)
    return watcher, client


@pytest.fixture
def sent():
    """The answers of the server, caught where they are written."""
    return []


@pytest.fixture
def state_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    return tmp_path


def write_run_thread(message_id="<trigger@test>"):
    """The thread of a run that is going."""
    raw = email.message.EmailMessage()
    raw["Subject"] = "BRAIN RUN"
    raw["Message-ID"] = message_id
    write_mail_thread(raw)


# -- mail lạ xen vào giữa run -----------------------------------------------

def test_a_foreign_mail_during_a_run_is_refused(monkeypatch, state_dir, sent):
    """A mail of another conversation is refused at once.

    The operator wrote a second mail while the run was going. It is not a
    part of the conversation of the run, so it cannot be a command of that
    run — but it is not silence either: the answer goes back in ITS thread.
    """
    write_run_thread()
    trigger = RunningTrigger()
    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], trigger=trigger,
                              bodies=["ALPHA_COUNT=5"],
                              message_ids=["<other@test>"], sent=sent)

    assert watcher.poll_once() is False
    assert trigger.calls == 0
    assert len(sent) == 1
    # The refusal goes back in the thread of the mail that asked.
    assert sent[0][0]["in_reply_to"] == "<other@test>"


def test_a_foreign_mail_does_not_touch_the_thread_of_the_run(monkeypatch, state_dir, sent):
    """The conversation of the run is not disturbed by the refusal.

    The mails of the run — the persona link, the summary — answer the
    trigger of the run. A refusal that moved the thread would send them
    into the conversation of the mail that was refused.
    """
    write_run_thread("<trigger@test>")
    trigger = RunningTrigger()
    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], trigger=trigger,
                              bodies=["ALPHA_COUNT=5"],
                              message_ids=["<other@test>"], sent=sent)

    watcher.poll_once()

    assert read_mail_thread()["in_reply_to"] == "<trigger@test>"


def test_a_foreign_stop_during_a_run_does_not_stop_the_run(monkeypatch, state_dir, sent):
    """A stop of another conversation does not stop the run.

    The stop of the operator is written into the thread of the run. A stop
    that arrives in a conversation of its own is a mail that the watcher
    refuses — a run that stops because of it is not the run the operator is
    watching.
    """
    write_run_thread()
    trigger = RunningTrigger()
    watcher, _ = make_watcher(monkeypatch, ["BRAIN STOP"], trigger=trigger,
                              bodies=["BRAIN STOP"],
                              message_ids=["<other@test>"], sent=sent)

    assert watcher.poll_once() is False
    assert trigger.stops == 0
    assert len(sent) == 1


def test_a_foreign_mail_is_refused_only_once(monkeypatch, state_dir, sent):
    """The refusal is not repeated at every poll.

    The watcher polls every minute. A refusal that is sent again and again
    would fill the mailbox of the operator with the same answer.
    """
    write_run_thread()
    trigger = RunningTrigger()
    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], trigger=trigger,
                              bodies=["ALPHA_COUNT=5"],
                              message_ids=["<other@test>"], sent=sent)

    watcher.poll_once()
    watcher.poll_once()

    assert len(sent) == 1
    assert read_handled_mails() == ["<other@test>"]


# -- mail của thread của run: vẫn được nghe --------------------------------

def test_a_stop_in_the_thread_of_the_run_stops_it(monkeypatch, state_dir, sent):
    """The stop of the operator is written into the thread of the run."""
    write_run_thread()
    trigger = RunningTrigger()
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                              bodies=["BRAIN STOP"],
                              message_ids=["<reply@test>"],
                              in_reply_to="<trigger@test>", sent=sent)

    assert watcher.poll_once() is True
    assert trigger.stops == 1


def test_a_question_in_the_thread_of_the_run_is_answered(monkeypatch, state_dir,
                                                         sent):
    """The question of the operator is asked in the thread of the run."""
    write_run_thread()
    trigger = RunningTrigger()
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                              bodies=["REPORT"],
                              message_ids=["<reply@test>"],
                              in_reply_to="<trigger@test>", sent=sent)

    watcher.poll_once()

    assert len(sent) == 1
    assert sent[0][0]["in_reply_to"] == "<reply@test>"


def test_a_reply_of_the_run_never_starts_a_second_run(monkeypatch, state_dir,
                                                      sent):
    """A reply of the conversation is heard, but it starts nothing.

    The mails of a run are replies too. A reply of the thread of the run
    that carries the knobs of a run is the corrected config of the
    operator — but a run is already going, so it starts nothing.
    """
    write_run_thread()
    trigger = RunningTrigger(result=False)
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                              bodies=["ALPHA_COUNT=5"],
                              message_ids=["<reply@test>"],
                              in_reply_to="<trigger@test>", sent=sent)

    watcher.poll_once()

    assert trigger.calls == 1
    # The thread of the run that is going is untouched by the refusal.
    assert read_mail_thread()["in_reply_to"] == "<trigger@test>"
    assert "starts no new run" in sent[0][1][0]


# -- thread của run xong: run sau có thread riêng ----------------------------

def test_the_thread_is_forgotten_when_the_run_is_over(state_dir, sent):
    """The conversation of a run that is over does not carry over.

    The next run starts its own conversation: the mails of the run land in
    the thread of the run that triggered it, not in the thread of the run
    before it.
    """
    from Functions.notify.summary import RunSummary

    write_run_thread()

    class Notify:
        class run_state:
            skips = {}
            reason = None

        class counter:
            @staticmethod
            def used():
                return 1

            @staticmethod
            def limit():
                return 15

        class mailer:
            @staticmethod
            def send_summary(lines, attachments=None):
                return True

    class Guard:
        refresh_count = 0
        count_401 = 0
        persona_failed = False

    RunSummary(Notify(), None, Guard(), "2026-12-07T20:00:00+07:00").mail()

    assert read_mail_thread() == {}


def test_a_failed_summary_is_retried_in_the_same_thread(state_dir, capsys,
                                                        monkeypatch):
    """A transient SMTP failure must not lose the summary or split the thread."""
    from Functions.notify import summary as summary_module
    from Functions.notify.summary import RunSummary

    monkeypatch.setattr(summary_module, "SUMMARY_RETRY_PAUSE_SECONDS", 0)
    write_run_thread()

    class Notify:
        class run_state:
            skips = {}
            reason = None

        class counter:
            @staticmethod
            def used():
                return 1

            limit = 15

        class mailer:
            calls = 0

            @classmethod
            def send_summary(cls, lines, attachments=None):
                cls.calls += 1
                return cls.calls >= 3

    class Guard:
        refresh_count = 0
        count_401 = 0
        persona_failed = False

    RunSummary(Notify(), None, Guard(), "2026-12-07T20:00:00+07:00").mail()

    assert Notify.mailer.calls == 3
    assert read_mail_thread() == {}
    assert "attempt 1/3" in capsys.readouterr().out


def test_a_summary_that_never_sends_keeps_the_thread(state_dir, capsys,
                                                     monkeypatch):
    """After every attempt fails, the thread stays for the next summary ask."""
    from Functions.notify import summary as summary_module
    from Functions.notify.summary import RunSummary

    monkeypatch.setattr(summary_module, "SUMMARY_RETRY_PAUSE_SECONDS", 0)
    write_run_thread()

    class Notify:
        class run_state:
            skips = {}
            reason = "persona_timeout"

        class counter:
            @staticmethod
            def used():
                return 1

            limit = 15

        class mailer:
            calls = 0

            @classmethod
            def send_summary(cls, lines, attachments=None):
                cls.calls += 1
                return False

    class Guard:
        refresh_count = 0
        count_401 = 0
        persona_failed = True

    RunSummary(Notify(), None, Guard(), "2026-12-07T20:00:00+07:00").mail()

    assert Notify.mailer.calls == 3
    assert read_mail_thread()["in_reply_to"] == "<trigger@test>"
    assert "attempt 3/3" in capsys.readouterr().out


def test_the_thread_of_a_run_that_ended_is_forgotten(monkeypatch, state_dir,
                                                     sent):
    """A run that ended without a summary leaves no conversation behind.

    The summary of a run clears the thread. A run that was killed — the
    machine went down, the unit was killed — never writes it, and the
    thread of that run would be the thread of the next one.
    """
    write_run_thread()
    trigger = RunningTrigger(running=False)
    watcher, _ = make_watcher(monkeypatch, ["BRAIN STOP"], trigger=trigger,
                              bodies=["BRAIN STOP"],
                              message_ids=["<next@test>"], sent=sent)

    watcher.poll_once()

    assert read_mail_thread() == {}


# -- thread đã đóng: trả lời đúng một lần rồi im lặng -----------------------

def test_a_reply_in_a_closed_thread_is_answered_once(monkeypatch, state_dir, sent):
    """A reply in a thread that is over is told once, then heard no more.

    The run of the thread ended and its thread file is gone. Without the
    closed mark the reply would be read as a fresh config and would start
    a run nobody asked for.
    """
    from Functions.notify.mail_thread import close_thread

    close_thread("<trigger@test>")
    trigger = RunningTrigger(running=False)
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                              bodies=["ALPHA_COUNT=5"],
                              message_ids=["<late1@test>"],
                              in_reply_to="<trigger@test>", sent=sent)

    assert watcher.poll_once() is False
    assert trigger.calls == 0
    assert len(sent) == 1
    assert "over" in sent[0][1][0]

    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger=trigger,
                              bodies=["ALPHA_COUNT=5"],
                              message_ids=["<late2@test>"],
                              in_reply_to="<trigger@test>", sent=sent)

    assert watcher.poll_once() is False
    assert trigger.calls == 0
    assert len(sent) == 1


def test_a_new_mail_still_starts_a_run_when_a_thread_is_closed(monkeypatch,
                                                               state_dir, sent):
    """The closed mark is about the old conversation, not the mailbox.

    A config sent as a mail of its own is the way the operator is told to
    start the next run, so it must start one.
    """
    from Functions.notify.mail_thread import close_thread

    close_thread("<trigger@test>")
    trigger = RunningTrigger(running=False)
    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], trigger=trigger,
                              bodies=["ALPHA_COUNT=5"],
                              message_ids=["<new@test>"], sent=sent)

    watcher.poll_once()

    assert trigger.calls == 1


def test_the_summary_closes_the_thread_of_the_run(state_dir, sent):
    """The thread of a run that sent its summary is closed, not just forgotten."""
    from Functions.notify.mail_thread import read_closed_threads
    from Functions.notify.summary import RunSummary

    write_run_thread("<trigger@test>")

    class Notify:
        class run_state:
            skips = {}
            reason = None

        class counter:
            @staticmethod
            def used():
                return 1

            limit = 15

        class mailer:
            @staticmethod
            def send_summary(lines, attachments=None):
                return True

    class Guard:
        refresh_count = 0
        count_401 = 0
        persona_failed = False

    RunSummary(Notify(), None, Guard(), "2026-12-07T20:00:00+07:00").mail()

    roots = [entry["root"] for entry in read_closed_threads()]
    assert roots == ["<trigger@test>"]


def test_a_run_without_a_thread_protects_nothing(monkeypatch, state_dir, sent):
    """A run started over HTTP has no conversation: no mail is refused.

    There is no thread to keep, so every mail is heard — and the rule of
    the single run refuses the second one.
    """
    clear_mail_thread()
    trigger = RunningTrigger(result=False)
    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], trigger=trigger,
                              bodies=["ALPHA_COUNT=5"],
                              message_ids=["<other@test>"], sent=sent)

    watcher.poll_once()

    assert len(sent) == 1
    # The answer is the refusal of the trigger: a run is already going.
    assert "starts no new run" in sent[0][1][0]
