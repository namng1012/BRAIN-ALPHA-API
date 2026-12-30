"""The "report" ask in the thread of the run: potential alphas so far.

The operator replies "report" in the thread of a run that is still
going and the server mails back the session_*_potential* CSVs of THIS
run, so he can check and submit those alphas on BRAIN by hand while
the run simulates the rest.

Nothing here touches the network or a real run: the mailbox is fake
and the session files are written by hand.
"""

import csv
import io

import pytest

import main
from Functions import constants as const
from Functions.notify import progress_report
from Functions.notify.session_report import SessionReport

COLUMNS = const.METRICS_CSV_COLUMNS


def row(alpha_id, stamp, sharpe="2.000"):
    values = {name: "" for name in COLUMNS}
    values.update(alpha_id=alpha_id, simulated_at=stamp, sharpe=sharpe)
    return values


def write_session(day_dir, name, rows, trailing_newline=True):
    day_dir.mkdir(parents=True, exist_ok=True)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for values in rows:
        writer.writerow(values)
    text = buffer.getvalue()
    if not trailing_newline:
        text = text.rstrip("\r\n")
    (day_dir / name).write_text(text, encoding="utf-8")


# -- the phrase -------------------------------------------------------------


@pytest.mark.parametrize("body", [
    "report",
    "Report",
    "REPORT",
    "  report  ",
    "report.",
    "report\nplease",
])
def test_a_body_that_asks_for_a_report(body):
    assert main.mail_body_report_matches(body) is True


@pytest.mark.parametrize("body", [
    "please send a report",
    "reports",
    "simulation process",
    "",
    None,
])
def test_a_body_that_does_not_ask_for_a_report(body):
    assert main.mail_body_report_matches(body) is False


# -- the snapshot -----------------------------------------------------------


def test_only_this_runs_potential_rows_are_attached(tmp_path, monkeypatch):
    """The snapshot of a report: potential only, this run only, fail excluded."""
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    day = tmp_path / "2026-12-10"
    write_session(day, "session_regular_potential_D0.csv", [
        row("old1", "2026-12-10T08:00:00+07:00"),      # before this run
        row("new1", "2026-12-10T10:00:00+07:00"),      # this run
    ])
    write_session(day, "session_regular_potential_D1.csv", [
        row("new2", "2026-12-10T11:00:00+07:00"),
    ])
    write_session(day, "session_fail_alphas.csv", [
        row("bad1", "2026-12-10T11:00:00+07:00"),
    ])
    write_session(day, "total_regular_potential_D0.csv", [
        row("old1", "2026-12-10T08:00:00+07:00"),
        row("new1", "2026-12-10T10:00:00+07:00"),
    ])

    files, counts = SessionReport("2026-12-10T09:00:00+07:00").potential_attachments()

    assert counts == {
        "session_regular_potential_D0.csv": 1,
        "session_regular_potential_D1.csv": 1,
    }
    joined = "".join(files.values())
    assert "new1" in joined and "new2" in joined
    assert "old1" not in joined and "bad1" not in joined


def test_a_row_being_written_right_now_is_dropped_whole(tmp_path, monkeypatch):
    """A snapshot read while the run appends: the half-written last row goes."""
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    day = tmp_path / "2026-12-10"
    write_session(day, "session_theme_potential.csv", [
        row("ok1", "2026-12-10T10:00:00+07:00"),
        row("half", "2026-12-10T10:05:00+07:00"),
    ], trailing_newline=False)

    files, counts = SessionReport("2026-12-10T09:00:00+07:00").potential_attachments()

    assert counts == {"session_theme_potential.csv": 1}
    assert "ok1" in files["session_theme_potential.csv"]
    assert "half" not in files["session_theme_potential.csv"]


def test_no_potential_yet_attaches_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    day = tmp_path / "2026-12-10"
    write_session(day, "session_regular_potential_D0.csv", [])

    files, counts = SessionReport("2026-12-10T09:00:00+07:00").potential_attachments()

    assert files == {} and counts == {}


def test_the_lines_name_the_snapshot_and_the_counts(tmp_path, monkeypatch):
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    day = tmp_path / "2026-12-10"
    write_session(day, "session_regular_potential_D1.csv", [
        row("new1", "2026-12-10T10:00:00+07:00"),
    ])

    lines, attachments = progress_report.potential_report_lines({
        "state": "running",
        "started_at": "2026-12-10T09:00:00+07:00",
        "log_path": None,
    })

    joined = "\n".join(lines)
    assert "Potential alphas so far: 1" in joined
    assert "session_regular_potential_D1.csv: 1" in joined
    assert "Run is going" in joined
    assert [name for name, _ in attachments] == ["session_regular_potential_D1.csv"]


# -- the watcher ------------------------------------------------------------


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
    def __init__(self, state="running", started_at: str | None = "2026-12-10T09:00:00+07:00"):
        self.started = []
        self.stopped = 0
        self._state = state
        self._started_at = started_at

    def start(self, overrides=None):
        self.started.append(overrides)
        return True

    def stop(self):
        self.stopped += 1
        return True

    def status(self):
        return {
            "state": self._state,
            "started_at": self._started_at,
            "finished_at": None,
            "exit_code": None,
            "log_path": None,
        }


class FakeAnswerMailer:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.answers = []

    def send_answer(self, lines, attachments=None):
        self.answers.append((lines, attachments))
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


def test_a_report_in_the_thread_attaches_the_potential(tmp_path, monkeypatch):
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    day = tmp_path / "2026-12-10"
    write_session(day, "session_regular_potential_D1.csv", [
        row("new1", "2026-12-10T10:00:00+07:00"),
    ])
    trigger = FakeTrigger()
    watcher, client, mailers = make_watcher(
        monkeypatch, ["Re: BRAIN RUN"], ["Report"],
        in_reply_to="<run@test>", trigger=trigger)

    assert watcher.poll_once() is False

    assert trigger.started == [] and trigger.stopped == 0
    assert len(mailers) == 1
    lines, attachments = mailers[0].answers[0]
    assert "Potential alphas so far: 1" in "\n".join(lines)
    assert [name for name, _ in attachments] == ["session_regular_potential_D1.csv"]


def test_a_report_with_no_run_says_so_and_attaches_nothing(monkeypatch):
    watcher, client, mailers = make_watcher(
        monkeypatch, ["Re: BRAIN RUN"], ["REPORT"],
        in_reply_to="<run@test>",
        trigger=FakeTrigger(state="idle", started_at=None))

    assert watcher.poll_once() is False

    lines, attachments = mailers[0].answers[0]
    assert lines == ["No run is going."]
    assert not attachments


def test_a_stop_still_wins_over_a_report(monkeypatch):
    trigger = FakeTrigger()
    watcher, client, mailers = make_watcher(
        monkeypatch, ["Re: BRAIN RUN"], ["report\nStop the run"],
        in_reply_to="<run@test>", trigger=trigger)

    watcher.poll_once()

    assert trigger.stopped == 1


# -- the verify ask ---------------------------------------------------------

@pytest.mark.parametrize("body", [
    "verify",
    "Verify",
    "VERIFY",
    "  verify  ",
    "verify.",
    "verify\nplease",
])
def test_a_body_that_asks_for_a_renewal(body):
    assert main.mail_body_verify_matches(body) is True


@pytest.mark.parametrize("body", [
    "please verify the session",
    "verified",
    "report",
    "",
    None,
])
def test_a_body_that_does_not_ask_for_a_renewal(body):
    assert main.mail_body_verify_matches(body) is False


class VerifyTrigger(FakeTrigger):
    def __init__(self, state="running", verify_answer=True):
        super().__init__(state=state)
        self.verified = 0
        self._verify_answer = verify_answer

    def verify(self):
        self.verified += 1
        return self._verify_answer


def test_a_verify_in_the_thread_asks_the_run_for_a_renewal(monkeypatch):
    trigger = VerifyTrigger()
    watcher, client, mailers = make_watcher(
        monkeypatch, ["Re: BRAIN RUN"], ["verify"],
        in_reply_to="<run@test>", trigger=trigger)

    assert watcher.poll_once() is False

    assert trigger.verified == 1
    assert trigger.started == [] and trigger.stopped == 0
    # The persona mail that follows carries the link: no second answer.
    assert len(mailers) == 0


def test_a_verify_with_no_run_says_so(monkeypatch):
    trigger = VerifyTrigger(state="idle")
    watcher, client, mailers = make_watcher(
        monkeypatch, ["Re: BRAIN RUN"], ["VERIFY"],
        in_reply_to="<run@test>", trigger=trigger)

    assert watcher.poll_once() is False

    assert trigger.verified == 0
    lines, _ = mailers[0].answers[0]
    assert lines == ["No run is going."]


def test_a_verify_the_run_cannot_take_says_so(monkeypatch):
    trigger = VerifyTrigger(verify_answer=False)
    watcher, client, mailers = make_watcher(
        monkeypatch, ["Re: BRAIN RUN"], ["verify"],
        in_reply_to="<run@test>", trigger=trigger)

    watcher.poll_once()

    lines, _ = mailers[0].answers[0]
    assert "Could not start a renewal" in "\n".join(lines)


def test_a_stop_still_wins_over_a_verify(monkeypatch):
    trigger = VerifyTrigger()
    watcher, client, mailers = make_watcher(
        monkeypatch, ["Re: BRAIN RUN"], ["verify\nStop the run"],
        in_reply_to="<run@test>", trigger=trigger)

    watcher.poll_once()

    assert trigger.stopped == 1
    assert trigger.verified == 0
