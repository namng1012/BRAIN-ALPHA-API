"""The question about the progress of the run, asked in the thread of the mail.

The operator answers the thread of the run with "simulation process" and
the server answers in the same thread with the state of the simulation
at that moment: how many alphas were posted, how many came back, how
many are still on the platform.

Nothing here touches the network: the mailbox is a fake one and the
numbers are read from a trace file written by hand.
"""

import email.message
from pathlib import Path

import pytest

import main
from Functions.notify import progress_report


# -- the fake mailbox -------------------------------------------------------

class FakeImap:
    def __init__(self, subjects, bodies=None, in_reply_to=None):
        self.subjects = list(subjects)
        self.bodies = list(bodies) if bodies else [""] * len(self.subjects)
        self.in_reply_to = in_reply_to
        self.logged_out = False

    def search(self, charset, *criteria):
        if not criteria:
            return ("BAD", [b""])
        if criteria[0] == "SINCE":
            uids = [str(n + 1).encode() for n in range(len(self.subjects))]
            return ("OK", [b" ".join(uids)])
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

    def logout(self):
        self.logged_out = True


class FakeTrigger:
    def __init__(self, state="running"):
        self.started = []
        self.stopped = 0
        self._state = state

    def start(self, overrides=None):
        self.started.append(overrides)
        return True

    def stop(self):
        self.stopped += 1
        return True

    def status(self):
        return {
            "state": self._state,
            "started_at": "2026-11-17T09:00:00+07:00",
            "finished_at": None,
            "exit_code": None,
            "log_path": None,
        }


class FakeAnswerMailer:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.answers = []

    def send_answer(self, lines):
        self.answers.append(lines)
        return True

    def stop(self):
        pass


def make_watcher(monkeypatch, subjects, bodies=None, in_reply_to=None,
                 trigger=None):
    mailers = []

    def factory(**kwargs):
        mailer = FakeAnswerMailer(**kwargs)
        mailers.append(mailer)
        return mailer

    watcher = main.MailTrigger(trigger=trigger or FakeTrigger(),
                               mailer_factory=factory)
    client = FakeImap(subjects, bodies, in_reply_to)
    monkeypatch.setattr(watcher, "_connect", lambda: client)
    return watcher, client, mailers


# -- the phrase -------------------------------------------------------------

@pytest.mark.parametrize("body", [
    "simulation process",
    "  simulation process  ",
    "Simulation Process",
    "simulation process.",
    "simulation process\nplease",
    "SIMULATION PROCESS",
])
def test_a_body_that_asks_for_the_state(body):
    assert main.mail_body_status_matches(body) is True


@pytest.mark.parametrize("body", [
    "Please stop the run",
    "simulation",
    "",
    None,
])
def test_a_body_that_does_not_ask_for_the_state(body):
    assert main.mail_body_status_matches(body) is False


# -- the watcher ------------------------------------------------------------

def test_a_question_in_the_thread_is_answered(monkeypatch):
    watcher, client, mailers = make_watcher(
        monkeypatch, ["Re: BRAIN RUN"], ["simulation process"],
        in_reply_to="<run@test>")

    assert watcher.poll_once() is False
    assert len(mailers) == 1
    # The answer is a reply of the QUESTION, so the operator finds it in
    # the thread where he asked.
    assert mailers[0].kwargs["in_reply_to"] == "<m1@test>"
    assert mailers[0].answers


def test_a_question_starts_no_run(monkeypatch):
    trigger = FakeTrigger()
    watcher, client, mailers = make_watcher(
        monkeypatch, ["Re: BRAIN RUN"], ["simulation process"],
        in_reply_to="<run@test>", trigger=trigger)

    watcher.poll_once()

    assert trigger.started == []
    assert trigger.stopped == 0


def test_a_stop_still_wins_over_a_question(monkeypatch):
    """A mail that says "stop the run" is a stop, never a question."""
    trigger = FakeTrigger()
    watcher, client, mailers = make_watcher(
        monkeypatch, ["Re: BRAIN RUN"], ["simulation process\nStop the run"],
        in_reply_to="<run@test>", trigger=trigger)

    watcher.poll_once()

    assert trigger.stopped == 1


def test_a_question_does_not_cancel_a_waiting_run(monkeypatch):
    """The older mails of the window stay untouched by a question.

    A "BRAIN RUN" that is older than the question is still a run the
    operator asked for: the question only asks about the progress.
    """
    trigger = FakeTrigger()
    watcher, client, mailers = make_watcher(
        monkeypatch, ["BRAIN RUN", "Re: BRAIN RUN"],
        ["ALPHA_COUNT=10", "simulation process"],
        in_reply_to=[None, "<run@test>"], trigger=trigger)

    watcher.poll_once()

    assert trigger.started == []


# -- the numbers ------------------------------------------------------------

TRACE = """2026-11-17T09:06:50+07:00 [POST] original -> HTTP 201 location=yes sim=a1
2026-11-17T09:07:03+07:00 [POST] original -> HTTP 201 location=yes sim=a2
2026-11-17T09:08:00+07:00 [POST] original -> HTTP 429 location=no sim=-
2026-11-17T09:11:56+07:00 [POLL] done status=COMPLETE alpha=0mPzvaaK sim=a1
2026-11-17T09:11:57+07:00 -> 0mPzvaaK sharpe=-0.250 outcome=sharpe_below_threshold (original) -> fail_alphas
2026-11-17T09:20:00+07:00 [ERROR] - sharpe=None (original): boom
"""


def test_the_numbers_are_counted_from_the_trace(tmp_path):
    trace = tmp_path / "measured_trace.log"
    trace.write_text(TRACE, encoding="utf-8")

    metrics = progress_report.run_metrics(trace_path=trace)

    assert metrics["posted"] == 2
    assert metrics["posted_batches"] == 2
    assert metrics["finished"] == 1
    assert metrics["verdicts"]["sharpe_below_threshold"] == 1
    assert metrics["errors"] == 1


MULTI_TRACE = """2026-12-09T22:41:57+07:00 [POST] multi batch region=ASI delay=1 n=8 -> HTTP 201 location=yes sim=a1
2026-12-09T22:45:33+07:00 [POST] multi batch region=ASI delay=1 n=10 -> HTTP 201 location=yes sim=a2
2026-12-09T22:46:00+07:00 [POST] multi batch region=ASI delay=1 n=10 -> HTTP 429 location=no sim=-
2026-12-09T22:50:00+07:00 [POLL] multi done status=COMPLETE children=8 sim=a1
2026-12-09T22:55:00+07:00 [POLL] multi done status=COMPLETE children=9 sim=a2
2026-12-09T23:11:08+07:00 -> x1 sharpe=0.280 outcome=sharpe_below_threshold (original) -> fail_alphas
2026-12-09T23:11:09+07:00 -> x2 sharpe=1.900 outcome=potential (original) -> theme_potential
2026-12-09T23:12:00+07:00 [ERROR] - sharpe=None (original): Child simulation of the batch produced no alpha (status=FAIL): boom
2026-12-09T23:13:00+07:00 [ERROR] - sharpe=None (original): Child simulation of the batch produced no alpha (status=FAIL): boom
"""


def test_a_batch_counts_its_alphas_not_its_request(tmp_path):
    """One accepted batch of ten is TEN alphas, and a refused one is none."""
    trace = tmp_path / "measured_trace.log"
    trace.write_text(MULTI_TRACE, encoding="utf-8")

    metrics = progress_report.run_metrics(trace_path=trace)

    assert metrics["posted"] == 18       # 8 + 10, the 429 does not count
    assert metrics["posted_batches"] == 2
    assert metrics["finished"] == 17      # 8 + 9 children
    assert sum(metrics["verdicts"].values()) == 2
    assert metrics["errors"] == 2
    assert metrics["error_reasons"][
        "Child simulation of the batch produced no alpha"] == 2


def test_the_answer_counts_the_same_alphas_as_the_breakdown(tmp_path):
    """The "có kết quả" line and the breakdown come from the same count."""
    trace = tmp_path / "measured_trace.log"
    trace.write_text(MULTI_TRACE, encoding="utf-8")

    joined = "\n".join(progress_report.status_lines({
        "state": "running",
        "started_at": "2026-12-09T22:00:00+07:00",
        "log_path": None,
    }, trace_path=trace))

    assert "Alphas posted to the platform: 18 (2 batch)" in joined
    assert "Alphas answered: 2" in joined
    assert "Alphas still on the platform: 1" in joined
    assert "Results: sharpe_below_threshold 1, potential 1" in joined
    assert "  - Child simulation of the batch produced no alpha: 2" in joined


def test_the_lines_of_the_run_are_the_only_ones_counted(tmp_path):
    """The trace holds every run of the day: only the lines of THIS run count."""
    trace = tmp_path / "measured_trace.log"
    trace.write_text(
        "2026-11-17T08:00:00+07:00 [POST] original -> HTTP 201 location=yes sim=old\n"
        + TRACE,
        encoding="utf-8")

    metrics = progress_report.run_metrics(
        started_at="2026-11-17T09:00:00+07:00", trace_path=trace)

    assert metrics["posted"] == 2


def test_the_answer_says_how_far_the_simulation_got(tmp_path):
    trace = tmp_path / "measured_trace.log"
    trace.write_text(TRACE, encoding="utf-8")

    lines = progress_report.status_lines({
        "state": "running",
        "started_at": "2026-11-17T09:00:00+07:00",
        "log_path": None,
    }, trace_path=trace)

    joined = "\n".join(lines)
    assert "Run is going" in joined
    assert "Alphas posted to the platform: 2 (2 batch)" in joined
    assert "Alphas answered: 1" in joined
    assert "Alphas still on the platform: 1" in joined


def test_the_answer_of_an_idle_server_says_so():
    lines = progress_report.status_lines({"state": "idle"})

    assert "No run is going" in "\n".join(lines)


def test_the_generation_bar_is_read_from_the_log(tmp_path):
    """The bar of the log is written with a carriage return: ONE line holds
    every redraw, and the last redraw is the state of the bar."""
    log = tmp_path / "run.log"
    log.write_text(
        "LOGIN_ALLOW = True\n"
        "Generating:  10%|#         | 9/90 [00:32<48:54]\r"
        "Generating:  50%|#####     | 45/90 [01:20<01:20]\r",
        encoding="utf-8")

    assert progress_report.generation_progress(log) == (45, 90)


def test_only_the_last_run_of_the_log_is_read(tmp_path):
    """The log of the day holds every run: the bar of the last one is the
    state of the run that is going."""
    log = tmp_path / "run.log"
    log.write_text(
        "LOGIN_ALLOW = True\n"
        "Generating:  10%|#         | 9/90 [00:32<48:54]\r"
        "LOGIN_ALLOW = True\n"
        "Generating:  50%|#####     | 45/90 [01:20<01:20]\r",
        encoding="utf-8")

    assert progress_report.generation_progress(log) == (45, 90)


def test_the_progress_line_of_a_file_is_read_from_the_log(tmp_path):
    """A run whose output is a file writes the progress as plain lines.

    The bar of a terminal is drawn with a carriage return; a file holds
    one plain line per alpha instead, and the count is read back from
    those lines.
    """
    log = tmp_path / "run.log"
    log.write_text(
        "LOGIN_ALLOW = True\n"
        "Generating [Simulated: 9 | Submitted: 0]: 9/90\n"
        "[9] N=2 ops=3 identical=True  add(a, b)\n"
        "Generating [Simulated: 45 | Submitted: 0]: 45/90\n"
        "[45] N=2 ops=3 identical=True  add(a, b)\n",
        encoding="utf-8")

    assert progress_report.generation_progress(log) == (45, 90)
