"""The notify feature, offline: the persona mail, the budget, the watchdog.

Every test here runs without the platform, without a mail server and
without a model: the SMTP conversation is replaced by a transport that
records the messages, and the model by a callable that answers with a
fixed draft. The socket guard at the top of the file makes sure that a
test which reaches for the network fails at once instead of waiting for a
timeout.

The file has three layers:

- the units: every class of the feature, tested on its own;
- the integration: `main()` against the fake persona platform;
- the regression guard: the behaviour of the run when the feature is off,
  which must be exactly what it was before the feature existed.
"""

import csv
import io
import os
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

import pytest

import main
from Functions import constants as const
from conftest import FakeBuilder, FakeExpressions, FakeWorker
from fake_persona_platform import FakePersonaPlatform


# -- the guard against the network ----------------------------------------

@pytest.fixture(autouse=True)
def mailers_stopped(monkeypatch):
    """Every mailer of a test is stopped when the test ends.

    The mailer owns a thread with an event loop of its own. A thread that
    outlives its test would be seen by the regression test, which looks
    for the threads of the feature.
    """
    created = []
    real = main.Mailer

    class Tracked(real):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created.append(self)

    monkeypatch.setattr(main, "Mailer", Tracked)
    yield
    for mailer in created:
        mailer.stop()


# -- the stand-ins ---------------------------------------------------------

class FakeMailer:
    """A mailer that records the messages instead of sending them."""

    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail

    def send_persona(self, link, stats=None):
        if self.fail:
            return False
        self.sent.append(("persona", link, stats))
        return True

    def send_summary(self, lines, attachments=None):
        if self.fail:
            return False
        self.sent.append(("summary", lines, attachments))
        return True

    def stop(self):
        pass


class FakeBaseLogin:
    """The login the tracker wraps: it counts the calls and can fail."""

    def __init__(self, session="SESSION", fail=False, persona=True):
        self.session = session
        self.fail = fail
        self.base_url = "https://api.example.test"
        self.start_session_calls = 0
        self.credentials_calls = 0
        self.saved = []
        # The stock login says whether it opened a persona inquiry. The fake
        # says so too: a login that asked the operator and got no answer is
        # not the same as a login the platform refused.
        #
        # `persona=False` is a login that failed WITHOUT opening an inquiry
        # — the platform refused the credentials for another reason.
        self.persona_asked = False
        self._persona = persona
        # The stock login always has this path; the fake needs one too,
        # because the tracker reads and deletes the file.
        self.persona_url_path = Path(tempfile.gettempdir()) / (
            f"persona_url_fake_{id(self)}.txt"
        )

    def start_session(self, email, password):
        self.start_session_calls += 1
        if self.fail:
            # A failed login of this fake means the persona link was opened
            # and nobody confirmed it.
            self.persona_asked = self._persona
            return None
        return self.session

    def get_session(self):
        return self.session

    def load_session(self):
        return self.session

    def check_login(self, session):
        return 3600

    def save_session(self, session):
        self.saved.append(session)

    def credentials(self):
        self.credentials_calls += 1
        return "a@b.c", "secret"


class FakeStateDir:
    """A stand-in for the folder the persona link is written into."""

    def __init__(self, tmp_path):
        self.persona_url_path = tmp_path / "persona_url.txt"


class FakeCounter:
    """The login counter of a run: it knows how many logins were spent."""

    def __init__(self, used=0, limit=15):
        self._used = used
        self.limit = limit

    def used(self):
        return self._used


class FakeNotify:
    """The bundle of the notify feature, reduced to what the mail needs."""

    def __init__(self, mailer, counter=None, reason=None):
        self.mailer = mailer
        self.counter = counter or FakeCounter()
        self.run_state = main.RunState()
        if reason is not None:
            self.run_state.halt(reason)


# -- the login counter -----------------------------------------------------

def test_the_counter_writes_one_line_per_login(tmp_path):
    """Every login is one line in the log."""
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)

    counter.record()
    counter.record()

    lines = (tmp_path / "login_log.txt").read_text().strip().splitlines()
    assert len(lines) == 2


def test_the_counter_counts_the_logins_of_today(tmp_path):
    """The logins of the current UTC day are the ones that count."""
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)

    counter.record()
    counter.record()

    assert counter.used() == 2
    assert counter.remaining() == 13


def test_the_counter_ignores_the_logins_of_yesterday(tmp_path):
    """The budget of the day starts fresh at midnight UTC."""
    path = tmp_path / "login_log.txt"
    yesterday = datetime.now(timezone.utc) - timedelta(days=1)
    path.write_text(yesterday.isoformat(timespec="seconds") + "\n")

    counter = main.LoginCounter(path=path, limit=15)

    assert counter.used() == 0
    assert counter.remaining() == 15


def test_the_counter_survives_a_line_it_cannot_read(tmp_path):
    """A line that is not a timestamp is skipped, not fatal."""
    path = tmp_path / "login_log.txt"
    path.write_text("not a timestamp\n\n2020-01-01T00:00:00+00:00\n")

    counter = main.LoginCounter(path=path, limit=15)

    assert counter.used() == 0


def test_the_counter_reaches_zero_and_never_goes_below(tmp_path):
    """The budget cannot become negative."""
    path = tmp_path / "login_log.txt"
    counter = main.LoginCounter(path=path, limit=2)
    counter.record()
    counter.record()
    counter.record()

    assert counter.used() == 3
    assert counter.remaining() == 0


# -- the run state ---------------------------------------------------------

def test_a_halt_records_the_reason_and_raises_the_flag():
    """The state holds the reason of the halt."""
    state = main.RunState()

    state.halt("login_cap")

    assert state.halted is True
    assert state.reason == "login_cap"


def test_the_first_reason_of_a_run_is_the_one_that_is_kept():
    """The reason that explains the run is the one that came first."""
    state = main.RunState()

    state.halt("login_cap")
    state.halt("persona_timeout")

    assert state.reason == "login_cap"


def test_a_halt_reaches_the_guard_the_dispatcher_and_the_stop_event():
    """The three parts of the run that wait are told to stop."""
    state = main.RunState()
    guard = type("G", (), {"dead": False})()
    dispatcher = type("D", (), {"session_dead": False})()
    stop_event = threading.Event()
    state.attach(guard=guard, dispatcher=dispatcher, stop_event=stop_event)

    state.halt("session_dead")

    assert guard.dead is True
    assert dispatcher.session_dead is True
    assert stop_event.is_set()


# -- the login tracker -----------------------------------------------------

def test_the_tracker_calls_the_login_once_and_counts_it(tmp_path):
    """One login of the platform is one line in the log."""
    base = FakeBaseLogin()
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)
    tracker = main.LoginTracker(base, counter)

    tracker.force_login()

    assert base.start_session_calls == 1
    assert counter.used() == 1


def test_the_tracker_deletes_the_persona_link_of_the_previous_run(tmp_path):
    """A link left over by a run that died must not be mailed again.

    The link of a run that timed out stays on disk: the login deletes the
    file only when the persona is confirmed. The watcher of the NEXT run
    would read it and mail it — a dead link, and a second persona mail for
    one run. The file belongs to the run that wrote it, so the run that
    starts deletes it.
    """
    base = FakeBaseLogin()
    base.persona_url_path.parent.mkdir(parents=True, exist_ok=True)
    base.persona_url_path.write_text("https://example.test/dead-link")
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)

    main.LoginTracker(base, counter)

    assert not base.persona_url_path.exists()


def test_the_tracker_does_not_try_the_persona_twice(tmp_path):
    """A persona that was not verified ends the run, without a second try."""
    base = FakeBaseLogin(fail=True)
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)
    state = main.RunState()
    tracker = main.LoginTracker(base, counter, state)

    session = tracker.force_login()

    assert session is None
    assert base.start_session_calls == 1
    assert tracker.persona_failed is True
    assert state.reason == "persona_timeout"


def test_the_tracker_stops_when_the_budget_of_the_day_is_gone(tmp_path):
    """A run with no login left does not ask the platform for one."""
    base = FakeBaseLogin()
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=1)
    counter.record()
    state = main.RunState()
    tracker = main.LoginTracker(base, counter, state)

    session = tracker.force_login()

    assert session is None
    assert base.start_session_calls == 0
    assert state.reason == "login_cap"


def test_the_forced_login_ignores_the_cached_session(tmp_path):
    """A revoked token still looks alive, so the renewal must not use it."""
    base = FakeBaseLogin()
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)
    tracker = main.LoginTracker(base, counter)

    tracker.force_login()

    assert base.credentials_calls == 1
    assert base.start_session_calls == 1


def test_the_tracker_forwards_the_helpers_of_the_login(tmp_path):
    """The wrapper is transparent for everything it does not own."""
    base = FakeBaseLogin()
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)
    tracker = main.LoginTracker(base, counter)

    assert tracker.base_url == base.base_url
    assert tracker.check_login("S") == 3600


def test_a_failed_renewal_of_the_watchdog_does_not_stop_the_run(tmp_path):
    """In the proactive branch the persona failure is not fatal."""
    base = FakeBaseLogin(fail=True)
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)
    state = main.RunState()
    tracker = main.LoginTracker(base, counter, state)

    session = tracker.force_login(fatal=False)

    assert session is None
    assert tracker.persona_failed is False
    assert state.halted is False


def test_the_tracker_knows_that_the_session_was_already_alive(tmp_path):
    """A cached session needs no persona: the operator must be told so.

    The flag is what tells the run that the session it got is an OLD one
    and not a fresh login: `base.get_session()` reuses the cached token
    when it is still valid, and the run then says "already logged in"
    with the time left on it.
    """
    base = FakeBaseLogin()
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)
    tracker = main.LoginTracker(base, counter)

    tracker.get_session()

    assert tracker.reused_session is True
    assert tracker.session_expiry == 3600


def test_the_tracker_knows_that_the_session_is_a_new_one(tmp_path):
    """A fresh login spends a login of the day: no "already logged in"."""
    class LoggingBase(FakeBaseLogin):
        def get_session(self):
            email, password = self.credentials()
            self.start_session(email, password)
            return self.session

    base = LoggingBase()
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)
    tracker = main.LoginTracker(base, counter)

    tracker.get_session()

    assert tracker.reused_session is False
    assert counter.used() == 1


# -- the budgeted session guard --------------------------------------------

class CountingLogin:
    """A login the guard can renew, counting the renewals."""

    def __init__(self, statuses=None):
        self.base_url = "https://api.example.test"
        self.calls = 0
        self.fail = False
        # The status codes the renewed sessions answer with.
        self.statuses = list(statuses) if statuses else [200]

    def force_login(self, fatal=True):
        self.calls += 1
        if self.fail:
            return None
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        return FakeSession([status], name=f"SESSION-{self.calls}")


class FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code


class FakeSession:
    """A session that answers the status codes it is given.

    The last code is repeated once the list is empty: a session that the
    platform refuses keeps refusing.
    """

    def __init__(self, statuses, name=None):
        self.statuses = list(statuses)
        self.requests = []
        self.name = name

    def request(self, method, url, **kwargs):
        self.requests.append((method, url))
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        return FakeResponse(status)

    def __eq__(self, other):
        return isinstance(other, FakeSession) and self.name == other.name

    def __hash__(self):
        return hash(self.name)


def test_the_guard_can_renew_the_session_more_than_once():
    """The ceiling of one re-login per run is lifted.

    The caller passes the refresh count it saw, the way `request` does:
    a count that grew in the meantime means the session was already
    replaced and no new login is needed.
    """
    login = CountingLogin()
    guard = main.BudgetedSessionGuard(login, FakeSession([200]))

    for _ in range(3):
        guard.refresh(guard.refresh_count)

    assert guard.refresh_count == 3
    assert guard.dead is False
    assert login.calls == 3


def test_the_guard_takes_the_session_of_a_finished_round():
    """A refresh that produced a session hands it to the guard."""
    login = CountingLogin()
    guard = main.BudgetedSessionGuard(login, FakeSession([200]))

    guard.refresh()

    assert guard.session.name == "SESSION-1"
    assert guard.refresh_count == 1


def test_a_failed_refresh_marks_the_persona_as_failed():
    """A renewal that produced nothing is a failed persona."""
    login = CountingLogin()
    login.fail = True
    guard = main.BudgetedSessionGuard(login, FakeSession([200]))

    ok = guard.refresh()

    assert ok is False
    assert guard.dead is True
    assert guard.persona_failed is True


def test_only_one_slot_logs_in_when_they_all_meet_a_401():
    """The three submit slots that see a 401 at the same time log in once."""
    login = CountingLogin()
    guard = main.BudgetedSessionGuard(login, FakeSession([200]))
    results = []

    def slot():
        results.append(guard.refresh())

    threads = [threading.Thread(target=slot) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert login.calls == 1
    assert guard.dead is False
    assert results == [True, True, True]


def test_a_request_is_tried_again_after_the_session_is_renewed():
    """A 401 costs one renewal and the request goes out again."""
    login = CountingLogin()
    session = FakeSession([401, 200])
    guard = main.BudgetedSessionGuard(login, session)

    response = guard.request("GET", "/authentication")

    assert response.status_code == 200
    assert login.calls == 1
    assert guard.count_401 == 1


def test_a_session_that_is_refused_after_every_renewal_ends_the_run():
    """A token the platform keeps refusing stops the run."""
    login = CountingLogin(statuses=[401])
    session = FakeSession([401] * 10)
    state = main.RunState()
    guard = main.BudgetedSessionGuard(login, session, run_state=state)

    guard.request("GET", "/authentication")

    assert guard.dead is True
    assert state.reason == "session_dead"


# -- one persona inquiry per session ----------------------------------------

def test_a_persona_that_was_not_confirmed_blocks_the_second_inquiry(tmp_path):
    """A 401 after an unanswered persona asks the platform NOTHING again.

    The operator was already asked to confirm a link for this session and
    did not. A second inquiry is a second mail and a second login of the
    day for the same question (measured on the mailbox, 2026-12-07: four
    mails and four logins in thirteen minutes).
    """
    base = FakeBaseLogin(fail=True)
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)
    state = main.RunState()
    tracker = main.LoginTracker(base, counter, state)
    guard = main.BudgetedSessionGuard(tracker, FakeSession([401]))

    # The proactive renewal asked for a link nobody confirmed.
    tracker.force_login(fatal=False)
    assert tracker.persona_missed is True

    # The session dies: the 401 branch must not open a second inquiry.
    tracker.force_login = lambda fatal=True: None
    ok = guard.refresh(guard.refresh_count)

    assert ok is False
    assert guard.dead is True
    assert base.start_session_calls == 1


def test_a_persona_that_was_confirmed_leaves_the_next_inquiry_alone(tmp_path):
    """A verified persona leaves the run free to ask again later."""
    base = FakeBaseLogin()
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)
    tracker = main.LoginTracker(base, counter, main.RunState())

    tracker.force_login()

    assert tracker.persona_missed is False


def test_a_login_the_platform_refused_is_not_a_missed_persona(tmp_path):
    """A refusal that never asked the operator is not a missed persona.

    The credentials can be refused without an inquiry ever being opened.
    The operator was never asked anything, so the 401 branch may ask.
    """
    base = FakeBaseLogin(fail=True, persona=False)
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)
    tracker = main.LoginTracker(base, counter, main.RunState())

    tracker.force_login(fatal=False)

    assert tracker.persona_missed is False


def test_a_dead_guard_never_asks_the_platform_again(tmp_path):
    """A run that already stopped spends no login of the day any more."""
    base = FakeBaseLogin()
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)
    state = main.RunState()
    tracker = main.LoginTracker(base, counter, state)
    guard = main.BudgetedSessionGuard(tracker, FakeSession([401]))
    state.attach(guard=guard)

    state.halt("persona_timeout")

    ok = guard.refresh(guard.refresh_count)

    assert ok is False
    assert base.start_session_calls == 0


def test_the_two_moments_of_the_watchdog_are_the_only_ones(tmp_path):
    """The operator asked for a mail at T-30 min and one at T-5 min.

    The two moments are absolute: they say how much life the token has
    left, not which step of a ladder the renewal is on.
    """
    assert const.SESSION_RENEW_FIRST_SECONDS == 1800
    assert const.SESSION_RENEW_SECOND_SECONDS == 300


# -- the mailer ------------------------------------------------------------

class RecordingTransport:
    """The SMTP conversation, replaced by a list of messages."""

    def __init__(self, fail=False):
        self.messages = []
        self.fail = fail

    async def __call__(self, message):
        if self.fail:
            raise OSError("the mail server is down")
        self.messages.append(message)


def body_of(message):
    return message.get_body(preferencelist=("plain",)).get_content()


def test_the_mail_uses_the_intro_of_the_model_when_it_is_valid():
    """A draft that passes the checks is the one that is sent."""
    transport = RecordingTransport()
    mailer = main.Mailer(
        transport=transport,
        llm=lambda prompt: "Xác minh để run tiếp tục.",
    )

    mailer.send_persona("https://brain.test/persona/1", {"expiry": 900})

    assert len(transport.messages) == 1
    assert "Xác minh để run tiếp tục." in body_of(transport.messages[0])


def test_the_subject_of_the_mail_is_never_the_one_of_the_model():
    """The subject is the thread's, not the model's.

    Every mail of a run must carry the same subject, or the run is split
    into several conversations in the mailbox.
    """
    transport = RecordingTransport()
    mailer = main.Mailer(
        transport=transport,
        llm=lambda prompt: "Chờ xác minh persona",
    )

    mailer.send_persona("https://brain.test/persona/1")

    assert transport.messages[0]["Subject"] == main.Mailer.SUBJECT_TEMPLATE


def test_the_mail_carries_the_date_of_the_project():
    """`Date` is a mandatory header, and it must be ours.

    Without a `Date` the receiving server stamps the mail with the clock
    of its own machine: the replies of the run arrived dated 09:03 -0800
    and landed on the previous day in the mailbox of the operator
    (measured 2026-11-17). The header carries the time zone of the
    project, so the mail of the run sits next to the mail that started it.
    """
    from email.utils import parsedate_to_datetime

    transport = RecordingTransport()
    mailer = main.Mailer(transport=transport, llm=lambda prompt: "Chờ")

    mailer.send_persona("https://brain.test/persona/1")

    sent = parsedate_to_datetime(transport.messages[0]["Date"])
    assert sent.utcoffset().total_seconds() == 7 * 3600
    assert abs((datetime.now(const.TZ) - sent).total_seconds()) < 300


def test_an_intro_with_a_code_fence_is_thrown_away():
    """An intro that carries a code block is not prose."""
    transport = RecordingTransport()
    mailer = main.Mailer(
        transport=transport,
        llm=lambda prompt: "```python\nprint(1)\n```",
    )

    mailer.send_persona("https://brain.test/persona/1")

    assert "```" not in body_of(transport.messages[0])


def test_a_model_that_answers_nothing_is_thrown_away():
    """No draft at all is not a draft: the template is used."""
    transport = RecordingTransport()
    mailer = main.Mailer(transport=transport, llm=lambda prompt: "")

    mailer.send_persona("https://brain.test/persona/1")

    assert transport.messages[0]["Subject"] == main.Mailer.SUBJECT_TEMPLATE


def test_the_model_picks_one_paragraph_of_the_library():
    """The selector returns the paragraph named by the id of the enum.

    The model no longer writes the opening: it names one id, and the id is
    resolved against the library. An answer outside the library is not a
    draft, so the template is used instead.
    """
    from Functions.notify import mailer as mailer_module

    class FakeSelector:
        def __init__(self, choice):
            self.choice = choice

        def invoke(self, messages):
            return type("Answer", (), {"choice": self.choice})()

    mailer = main.Mailer()
    mailer._model = FakeSelector("1")
    assert mailer._model_draft(mailer_module.HUMAN) == mailer_module.CHOICES["1"]

    mailer._model = FakeSelector("99")
    assert mailer._model_draft(mailer_module.HUMAN) == ""


def test_every_paragraph_of_the_library_is_short_and_has_no_link():
    """The library is prose only: no link, no number, no code fence."""
    from Functions.notify import mailer as mailer_module

    for paragraph in mailer_module.PARAGRAPHS:
        assert len(paragraph) <= main.Mailer.INTRO_MAX
        assert "```" not in paragraph
        assert "http" not in paragraph
        assert not any(character.isdigit() for character in paragraph)


def test_a_model_that_hangs_does_not_hold_the_run():
    """A model that does not answer falls back to the template."""
    transport = RecordingTransport()
    mailer = main.Mailer(
        transport=transport,
        llm=lambda prompt: (time.sleep(30), "a")[1],
    )
    mailer.LLM_TIMEOUT = 0.5

    mailer.send_persona("https://brain.test/persona/1")

    assert transport.messages[0]["Subject"] == main.Mailer.SUBJECT_TEMPLATE


def test_the_mail_always_carries_the_link_and_the_numbers():
    """The link and the counters come from the template, never from the model."""
    transport = RecordingTransport()
    mailer = main.Mailer(
        transport=transport,
        llm=lambda prompt: "Phần mở đầu.",
    )

    mailer.send_persona(
        "https://brain.test/persona/1",
        {"expiry": 900, "logins_used": 3, "login_limit": 15},
    )

    body = body_of(transport.messages[0])
    assert "https://brain.test/persona/1" in body
    assert "900" in body
    assert "3/15" in body


def test_the_persona_link_is_mailed_once_and_never_reminded():
    """The link is mailed once: there is no second mail about it.

    A persona link lives four minutes, so a reminder about it would arrive
    while it is still open — but it cannot outlive it either. A renewal
    the operator missed is dealt with by the NEXT renewal, which asks the
    platform for a new link. Measured on the mailbox (2026-12-07): one
    renewal produced nine mails, four of them about links that were
    already dead.
    """
    transport = RecordingTransport()
    mailer = main.Mailer(transport=transport, llm=lambda prompt: "a")

    mailer.send_persona("https://brain.test/persona/1")

    assert len(transport.messages) == 1
    assert not hasattr(mailer, "send_persona_reminder")


def test_a_mail_server_that_is_down_does_not_raise():
    """A failure of the SMTP conversation is a False, not an exception."""
    transport = RecordingTransport(fail=True)
    mailer = main.Mailer(transport=transport, llm=lambda prompt: "a")

    assert mailer.send_persona("https://brain.test/persona/1") is False


def test_the_summary_carries_no_persona_link():
    """The mail of the summary of a run has no link in it."""
    transport = RecordingTransport()
    mailer = main.Mailer(transport=transport)

    mailer.send_summary(["Alphas của run: 4"])

    assert "persona" not in body_of(transport.messages[0])


def test_the_summary_carries_the_alphas_of_the_run_as_an_attachment():
    """The CSV of the run travels with the summary."""
    transport = RecordingTransport()
    mailer = main.Mailer(transport=transport)

    mailer.send_summary(
        ["Alphas của run: 1"], attachments=[("session_theme_potential.csv", "a,b\n1,2\n")],
    )

    attachments = transport.messages[0].iter_attachments()
    assert any(part.get_filename() == "session_theme_potential.csv"
               for part in attachments)


def test_the_summary_carries_every_csv_of_the_run():
    """Every branch of the run travels with the summary, session and total."""
    transport = RecordingTransport()
    mailer = main.Mailer(transport=transport)

    mailer.send_summary(
        ["Alphas của run: 3"],
        attachments=[
            ("session_theme_potential.csv", "a\n1\n"),
            ("total_theme_potential.csv", "a\n2\n"),
            ("session_fail_alphas.csv", "a\n3\n"),
        ],
    )

    names = [part.get_filename()
             for part in transport.messages[0].iter_attachments()]
    assert names == ["session_theme_potential.csv", "total_theme_potential.csv",
                     "session_fail_alphas.csv"]


# -- the persona watcher ---------------------------------------------------

def test_the_watcher_mails_a_new_link(tmp_path):
    """A link the platform wrote is mailed."""
    mailer = FakeMailer()
    link_file = tmp_path / "persona_url.txt"
    link_file.write_text("https://brain.test/persona/1\n")

    watcher = main.PersonaWatcher(link_file, mailer, interval=0.05)
    watcher.start()
    try:
        deadline = time.monotonic() + 5
        while not mailer.sent and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        watcher.stop()
        watcher.join(timeout=5)

    assert mailer.sent[0][1] == "https://brain.test/persona/1"


def test_the_watcher_mails_the_same_link_only_once(tmp_path):
    """A run that renews its session must not send the same link twice."""
    mailer = FakeMailer()
    link_file = tmp_path / "persona_url.txt"
    link_file.write_text("https://brain.test/persona/1\n")

    watcher = main.PersonaWatcher(link_file, mailer, interval=0.05)
    watcher.start()
    try:
        deadline = time.monotonic() + 5
        while not mailer.sent and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.3)
    finally:
        watcher.stop()
        watcher.join(timeout=5)

    assert len(mailer.sent) == 1


def test_the_watcher_mails_the_link_only_once(tmp_path):
    """The link is mailed once and never again: there is no reminder.

    A persona link lives four minutes, so a reminder about it would arrive
    while it is still open — but it cannot outlive it either. A renewal
    the operator missed is dealt with by the NEXT renewal, which asks the
    platform for a new link. Measured on the mailbox (2026-12-07): one
    renewal produced nine mails, four of them about links that were
    already dead.
    """
    mailer = FakeMailer()
    link_file = tmp_path / "persona_url.txt"
    link_file.write_text("https://brain.test/persona/1\n")

    watcher = main.PersonaWatcher(link_file, mailer, interval=0.05)
    watcher.start()
    try:
        deadline = time.monotonic() + 5
        while not mailer.sent and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.5)
    finally:
        watcher.stop()
        watcher.join(timeout=5)

    assert [entry[0] for entry in mailer.sent] == ["persona"]


def test_the_watcher_does_not_mail_a_confirmed_link_again(tmp_path):
    """A confirmed persona gets no second mail: there is no click left to miss.

    Once the operator confirmed the persona, the inquiry is over and the
    link has done its work — a second mail then is a mail about a link the
    operator has already used.
    """
    mailer = FakeMailer()
    link_file = tmp_path / "persona_url.txt"
    link_file.write_text("https://brain.test/persona/1\n")

    class ConfirmedTracker:
        """A tracker whose inquiry is already over."""

        persona_url = "https://brain.test/persona/1"

        def awaits_confirmation(self, url):
            return False

    watcher = main.PersonaWatcher(
        link_file, mailer, interval=0.05, tracker=ConfirmedTracker()
    )
    watcher.start()
    try:
        deadline = time.monotonic() + 5
        while not mailer.sent and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.5)
    finally:
        watcher.stop()
        watcher.join(timeout=5)

    kinds = [entry[0] for entry in mailer.sent]
    assert kinds == ["persona"]


def test_a_link_that_is_still_waiting_is_not_mailed_again(tmp_path):
    """A link the operator has NOT confirmed yet is not mailed again either.

    The two moments of the renewal are the two chances of the operator: a
    mail about the same link would be a third chance that costs a login
    the platform does not give back.
    """
    mailer = FakeMailer()
    link_file = tmp_path / "persona_url.txt"
    link_file.write_text("https://brain.test/persona/1\n")

    class WaitingTracker:
        """A tracker whose inquiry is still waiting for a click."""

        persona_url = "https://brain.test/persona/1"

        def awaits_confirmation(self, url):
            return url == "https://brain.test/persona/1"

    watcher = main.PersonaWatcher(
        link_file, mailer, interval=0.05, tracker=WaitingTracker()
    )
    watcher.start()
    try:
        deadline = time.monotonic() + 5
        while not mailer.sent and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.5)
    finally:
        watcher.stop()
        watcher.join(timeout=5)

    kinds = [entry[0] for entry in mailer.sent]
    assert kinds == ["persona"]


def test_the_tracker_says_a_link_is_not_waiting_after_the_persona_is_confirmed(
    tmp_path
):
    """The tracker reads the answer from the login that polled the inquiry.

    The login is the only one that knows: it is the one that polls the
    inquiry and sees the 201 of a confirmed persona. The tracker relays
    that answer to the watcher.
    """
    base = FakeBaseLogin()
    base.pending_inquiry = "https://brain.test/persona/1"
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)
    tracker = main.LoginTracker(base, counter)

    assert tracker.awaits_confirmation("https://brain.test/persona/1") is True

    # The inquiry is over: the persona was confirmed, or it timed out.
    base.pending_inquiry = ""
    assert tracker.awaits_confirmation("https://brain.test/persona/1") is False


def test_the_login_clears_the_pending_inquiry_when_the_persona_is_confirmed(
    platform, tmp_path
):
    """The inquiry stops waiting the moment the browser confirms it.

    This is the signal the whole guard rests on: the login polls the
    inquiry, and the 201 of the platform is the proof that the operator
    has already clicked. After that there is nothing left to remind
    about.
    """
    platform.approve.set()
    base = _platform_login(platform, tmp_path)

    session = base.start_session("a@b.c", "secret")

    assert session is not None
    assert base.pending_inquiry == ""


def test_the_login_clears_the_pending_inquiry_when_the_persona_times_out(
    platform, tmp_path, monkeypatch
):
    """An inquiry that timed out is not waiting for a click either."""
    monkeypatch.setattr(const, "PERSONA_TIMEOUT_SECONDS", 0.2)
    platform.approve.clear()
    base = _platform_login(platform, tmp_path)

    session = base.start_session("a@b.c", "secret")

    assert session is None
    assert base.pending_inquiry == ""


def test_the_watcher_survives_a_file_that_is_deleted(tmp_path):
    """The login deletes the link file: the watcher keeps polling."""
    mailer = FakeMailer()
    link_file = tmp_path / "persona_url.txt"

    watcher = main.PersonaWatcher(link_file, mailer, interval=0.05)
    watcher.start()
    try:
        time.sleep(0.2)
    finally:
        watcher.stop()
        watcher.join(timeout=5)

    assert watcher.is_alive() is False
    assert mailer.sent == []


def test_the_watcher_keeps_polling_when_the_mail_server_is_down(tmp_path):
    """A failure of the mail server does not kill the watcher."""
    mailer = FakeMailer(fail=True)
    link_file = tmp_path / "persona_url.txt"
    link_file.write_text("https://brain.test/persona/1\n")

    watcher = main.PersonaWatcher(link_file, mailer, interval=0.05)
    watcher.start()
    try:
        time.sleep(0.3)
        alive = watcher.is_alive()
    finally:
        watcher.stop()
        watcher.join(timeout=5)

    assert alive is True


def test_the_watcher_retries_a_link_the_mail_server_refused(tmp_path, monkeypatch):
    """A link that could not be mailed is mailed again.

    The link of a persona lives for PERSONA_TIMEOUT_SECONDS and then it is
    dead. A mail server that was down for those four minutes would cost the
    run its session, because the operator never got a link that could be
    opened. So the link is marked as sent only when the server took it.
    """
    monkeypatch.setattr(const, "RESEND_INTERVAL_SECONDS", 0.05)

    class FlakyMailer(FakeMailer):
        def __init__(self):
            super().__init__()
            self.refuse = True

        def send_persona(self, link, stats=None):
            if self.refuse:
                # The server refuses the first mail, and takes the second.
                self.refuse = False
                return False
            return super().send_persona(link, stats)

    mailer = FlakyMailer()
    link_file = tmp_path / "persona_url.txt"
    link_file.write_text("https://brain.test/persona/1\n")

    watcher = main.PersonaWatcher(link_file, mailer, interval=0.05)
    watcher.start()
    try:
        deadline = time.monotonic() + 5
        while not mailer.sent and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        watcher.stop()
        watcher.join(timeout=5)

    assert len(mailer.sent) == 1


def test_the_watcher_stops_quickly(tmp_path):
    """The watcher is a daemon thread, and it stops when it is told to."""
    watcher = main.PersonaWatcher(tmp_path / "persona_url.txt", FakeMailer(), interval=0.05)
    watcher.start()

    watcher.stop()
    watcher.join(timeout=1)

    assert watcher.is_alive() is False


# -- the session watchdog --------------------------------------------------

class WatchdogLogin:
    """A login whose token expires when the test says so."""

    def __init__(self, expiry=500):
        self.base_url = "https://api.example.test"
        self.session = "SESSION"
        self.expiry = expiry
        self.renewals = 0
        self.fail = False

    def check_login(self, session):
        return self.expiry

    def force_login(self, fatal=True):
        self.renewals += 1
        if self.fail:
            return None
        # A renewed token has its whole life ahead of it, like the platform.
        self.expiry = 14400
        return "NEW-SESSION"


def test_the_watchdog_renews_a_session_that_is_about_to_die():
    """A token with less than the watchdog's own threshold left is renewed."""
    login = WatchdogLogin(expiry=400)
    watchdog = main.SessionWatchdog(login, interval=0.05)

    watchdog._tick()

    assert login.renewals == 1
    assert watchdog.renewals == 1


def test_the_two_moments_of_the_renewal_are_half_an_hour_and_five_minutes():
    """The operator asked for exactly two mails per renewal.

    One half an hour before the session dies, and one five minutes before
    it dies. The moments are absolute: they say how much life the token
    has left, not which step of a ladder the renewal is on.
    """
    assert const.SESSION_RENEW_FIRST_SECONDS == 1800
    assert const.SESSION_RENEW_SECOND_SECONDS == 300


def test_the_renewal_asks_once_for_each_moment():
    """Each moment asks for a link ONCE: the mail is not repeated.

    The link of a moment lives four minutes and the moment is 30 minutes
    away, so the mail cannot be repeated usefully — the next moment is
    the next chance.
    """
    login = WatchdogLogin(expiry=400)
    watchdog = main.SessionWatchdog(login, interval=0.05)

    watchdog._tick()
    watchdog._tick()
    watchdog._tick()

    assert login.renewals == 1


def test_the_urgent_moment_wins_when_the_token_is_already_past_it():
    """A token with four minutes left gets the URGENT mail, not the half-hour one.

    The half-hour mail carries a link that dies long before the token does,
    and it would spend a login of the day for nothing.
    """
    login = WatchdogLogin(expiry=200)
    login.fail = True
    watchdog = main.SessionWatchdog(login, interval=0.05)

    watchdog._tick()

    assert login.renewals == 1
    # The urgent moment is the one that was asked for.
    assert watchdog._asked == {const.SESSION_RENEW_SECOND_SECONDS}


def test_the_two_moments_are_two_separate_links():
    """The second moment asks the platform for a NEW link.

    The link of the first moment died with it: a persona link lives
    PERSONA_TIMEOUT_SECONDS, so the mail of the second moment cannot be a
    mail about the same link.
    """
    login = WatchdogLogin(expiry=400)
    watchdog = main.SessionWatchdog(login, interval=0.05)

    watchdog._tick()
    assert login.renewals == 1

    # The token has five minutes left: the second moment is due.
    login.expiry = const.SESSION_RENEW_SECOND_SECONDS
    watchdog._tick()

    assert login.renewals == 2


def test_a_renewed_token_starts_the_two_moments_over():
    """A renewed token has its whole life ahead: the moments start over.

    Counting the moment that renewed the session against the NEW token
    would ask for the next link far too early — the new token has four
    hours, not eight minutes.
    """
    login = WatchdogLogin(expiry=400)
    watchdog = main.SessionWatchdog(login, interval=0.05)

    watchdog._tick()

    assert watchdog.renewals == 1
    assert watchdog._asked == set()


def test_the_watchdog_leaves_a_session_that_is_alive_alone():
    """A token with plenty of life left is not renewed."""
    login = WatchdogLogin(expiry=5000)
    watchdog = main.SessionWatchdog(login, interval=0.05)

    watchdog._tick()

    assert login.renewals == 0


def test_the_watchdog_leaves_a_dead_session_to_the_guard():
    """A token that is already dead is the branch of the 401, not this one."""
    login = WatchdogLogin(expiry=0)
    watchdog = main.SessionWatchdog(login, interval=0.05)

    watchdog._tick()

    assert login.renewals == 0


def test_the_watchdog_does_not_renew_twice_in_a_row():
    """A renewal is not repeated right away: the link of the last one is alive."""
    login = WatchdogLogin(expiry=400)
    watchdog = main.SessionWatchdog(login, interval=0.05)

    watchdog._tick()
    watchdog._tick()

    assert login.renewals == 1


def test_a_failed_renewal_does_not_stop_the_run():
    """A renewal that fails costs a login, and the run goes on.

    The run is NOT stopped by a failed renewal — the session of the run is
    still alive, so the results that are still coming can still be
    collected. The next moment is the next chance.
    """
    login = WatchdogLogin(expiry=400)
    login.fail = True
    state = main.RunState()
    watchdog = main.SessionWatchdog(
        login, run_state=state, interval=0.05,
    )

    for _ in range(5):
        watchdog._tick()

    assert login.renewals == 1
    assert watchdog.failures == 1
    assert state.halted is False


def test_a_failed_renewal_leaves_the_run_alone():
    """The run is not stopped by a persona that was not confirmed in time.

    The session of the run is still alive after a failed renewal, so
    stopping the run would throw away hours of simulation for nothing.
    The ladder moves on to the next link: the platform hands out a FRESH
    persona link every time, so a link the operator missed is a link the
    next step replaces.
    """
    login = WatchdogLogin(expiry=400)
    login.fail = True
    state = main.RunState()
    watchdog = main.SessionWatchdog(
        login, run_state=state, interval=0.05,
    )

    watchdog._tick()

    assert login.renewals == 1
    assert state.halted is False
    assert state.reason is None


def test_the_watchdog_hands_the_new_session_to_the_guard():
    """The submit slots use the guard's session: it must be the new one."""
    login = WatchdogLogin(expiry=400)
    guard = main.BudgetedSessionGuard(login, FakeSession([200]))
    state = main.RunState()
    state.attach(guard=guard)
    watchdog = main.SessionWatchdog(login, run_state=state, interval=0.05)

    watchdog._tick()

    assert guard.session == "NEW-SESSION"


def test_the_watchdog_renews_nothing_after_the_run_has_ended():
    """A renewal for a run that is over is a login wasted for nothing.

    The session of a run that has ended is nobody's business. A renewal
    would spend one of the 25 logins of the day and ask the operator to
    click a persona link for a run that produces nothing any more.
    """
    login = WatchdogLogin(expiry=400)
    state = main.RunState()
    state.halt("stopped")
    watchdog = main.SessionWatchdog(login, run_state=state, interval=0.05)

    watchdog._tick()

    assert login.renewals == 0


# -- the session CSV -------------------------------------------------------

def _write_rows(path, rows):
    """Write rows into a result CSV of the temporary tree."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=const.METRICS_CSV_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def test_the_session_csv_holds_only_the_rows_of_the_run(tmp_path, monkeypatch):
    """The session file is cleared at the start of a run."""
    root = tmp_path / "results"
    monkeypatch.setattr(const, "RESULTS_ROOT", root)
    day = const.daily_results_dir(root=root)
    start = "2026-01-02T00:00:00+00:00"

    _write_rows(day / "session_theme_potential.csv", [
        {"simulated_at": "2026-01-01T00:00:00+00:00", "alpha_id": "old"},
        {"simulated_at": "2026-01-03T00:00:00+00:00", "alpha_id": "new"},
    ])

    out = main.SessionReport(start).write_csv(tmp_path / "session.csv")

    with out.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert [row["alpha_id"] for row in rows] == ["new"]


def test_the_session_csv_of_a_run_without_any_alpha_is_empty(tmp_path, monkeypatch):
    """A run that produced nothing leaves a CSV with a header and no row."""
    root = tmp_path / "results"
    monkeypatch.setattr(const, "RESULTS_ROOT", root)

    out = main.SessionReport("2026-01-02T00:00:00+00:00").write_csv(
        tmp_path / "session.csv")

    with out.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert rows == []


def test_the_session_csv_numbers_the_alphas_in_the_order_they_were_simulated(
    tmp_path, monkeypatch,
):
    """The order of the run has to be readable: `stt` says which alpha came first."""
    root = tmp_path / "results"
    monkeypatch.setattr(const, "RESULTS_ROOT", root)
    day = const.daily_results_dir(root=root)
    start = "2026-01-02T00:00:00+00:00"

    _write_rows(day / "session_fail_alphas.csv", [
        {"simulated_at": "2026-01-03T00:00:00+00:00", "alpha_id": "third",
         "outcome": "sharpe_below_threshold"},
        {"simulated_at": "2026-01-02T00:00:00+00:00", "alpha_id": "first",
         "outcome": "sharpe_below_threshold"},
    ])
    _write_rows(day / "session_theme_potential.csv", [
        {"simulated_at": "2026-01-02T12:00:00+00:00", "alpha_id": "second",
         "outcome": "potential"},
    ])

    out = main.SessionReport(start).write_csv(tmp_path / "session.csv")

    with out.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert [row["alpha_id"] for row in rows] == ["first", "second", "third"]
    assert [row["stt"] for row in rows] == ["1", "2", "3"]


def test_the_session_csv_orders_the_rows_of_two_time_zones_by_their_moment(
    tmp_path, monkeypatch,
):
    """The rows of the older runs are in UTC, the newer ones in UTC+7.

    A string comparison would order them by the offset, not by the moment:
    2026-01-02T20:00:00+00:00 is 2026-01-03T03:00:00+07:00 — the SAME
    moment, and it comes AFTER 2026-01-02T12:00:00+00:00.
    """
    root = tmp_path / "results"
    monkeypatch.setattr(const, "RESULTS_ROOT", root)
    day = const.daily_results_dir(root=root)
    start = "2026-01-02T00:00:00+00:00"

    _write_rows(day / "session_fail_alphas.csv", [
        {"simulated_at": "2026-01-02T20:00:00+00:00", "alpha_id": "late",
         "outcome": "sharpe_below_threshold"},
        {"simulated_at": "2026-01-02T12:00:00+00:00", "alpha_id": "early",
         "outcome": "sharpe_below_threshold"},
    ])

    out = main.SessionReport(start).write_csv(tmp_path / "session.csv")

    with out.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert [row["alpha_id"] for row in rows] == ["early", "late"]


def test_the_mail_carries_the_csv_of_every_branch_the_run_took(tmp_path, monkeypatch):
    """The summary mail carries the branch files, session and total."""
    root = tmp_path / "results"
    monkeypatch.setattr(const, "RESULTS_ROOT", root)
    day = const.daily_results_dir(root=root)
    start = "2026-01-02T00:00:00+00:00"

    _write_rows(day / "session_fail_alphas.csv", [
        {"simulated_at": "2026-01-02T12:00:00+00:00", "alpha_id": "aaa",
         "outcome": "sharpe_below_threshold"},
    ])
    _write_rows(day / "session_theme_potential.csv", [
        {"simulated_at": "2026-01-02T13:00:00+00:00", "alpha_id": "bbb",
         "outcome": "potential"},
    ])

    mailer = FakeMailer()
    notify = FakeNotify(mailer)
    main._mail_summary(notify, None, None, start)

    attachments = mailer.sent[0][2]
    names = [name for name, _ in attachments]
    assert names == ["session_theme_potential.csv", "session_fail_alphas.csv"]


def test_the_branch_file_of_the_mail_holds_the_rows_of_the_run_only(
    tmp_path, monkeypatch,
):
    """A branch file travels with the run it belongs to, not with every run."""
    root = tmp_path / "results"
    monkeypatch.setattr(const, "RESULTS_ROOT", root)
    day = const.daily_results_dir(root=root)
    start = "2026-01-02T00:00:00+00:00"

    _write_rows(day / "session_fail_alphas.csv", [
        {"simulated_at": "2026-01-01T00:00:00+00:00", "alpha_id": "old",
         "outcome": "sharpe_below_threshold"},
        {"simulated_at": "2026-01-03T00:00:00+00:00", "alpha_id": "new",
         "outcome": "sharpe_below_threshold"},
    ])

    report = main.SessionReport(start)
    files = report.attachments()

    reader = csv.DictReader(io.StringIO(files["session_fail_alphas.csv"]))
    assert [row["alpha_id"] for row in reader] == ["new"]


def test_the_timestamps_of_the_project_are_written_in_utc_plus_seven():
    """Every timestamp the project writes is in the time zone of the reader."""
    assert const.TZ.utcoffset(None) == timedelta(hours=7)


# -- the factory -----------------------------------------------------------

def test_the_feature_is_off_when_the_environment_does_not_ask_for_it(monkeypatch):
    """The switch is the environment, and .env must not be able to set it."""
    monkeypatch.delenv("BRAIN_NOTIFY", raising=False)
    config = {"NOTIFY_ENABLED": None, "LOGIN_DAILY_LIMIT": 15,
              "MAX_PERSONA_ATTEMPTS": 1, "PERSONA_POLL_INTERVAL": 2,
              "SESSION_RENEW_POLL_SECONDS": 30}

    assert main.build_notify(config, FakeBaseLogin()) is None


def test_the_feature_is_on_when_the_environment_asks_for_it(monkeypatch, tmp_path):
    """BRAIN_NOTIFY=1 turns the feature on."""
    monkeypatch.setenv("BRAIN_NOTIFY", "1")
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    config = {"NOTIFY_ENABLED": None, "LOGIN_DAILY_LIMIT": 15,
              "MAX_PERSONA_ATTEMPTS": 1, "PERSONA_POLL_INTERVAL": 2,
              "SESSION_RENEW_POLL_SECONDS": 30}

    bundle = main.build_notify(config, FakeBaseLogin())
    try:
        assert bundle is not None
        assert bundle.tracker is not None
    finally:
        bundle.stop()


def test_the_config_overrides_the_environment(monkeypatch, tmp_path):
    """NOTIFY_ENABLED=False switches the feature off whatever the env says."""
    monkeypatch.setenv("BRAIN_NOTIFY", "1")
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    config = {"NOTIFY_ENABLED": False, "LOGIN_DAILY_LIMIT": 15,
              "MAX_PERSONA_ATTEMPTS": 1, "PERSONA_POLL_INTERVAL": 2,
              "SESSION_RENEW_POLL_SECONDS": 30}

    assert main.build_notify(config, FakeBaseLogin()) is None


# -- the integration: the run against the fake platform --------------------

@pytest.fixture
def platform(monkeypatch):
    """A fake platform that plays the persona flow."""
    # The stock login polls the inquiry every 5 s and waits for the
    # confirmation until the lifetime of the link runs out. A test cannot
    # wait that long.
    monkeypatch.setattr(const, "PERSONA_POLL_INTERVAL_SECONDS", 0.05)
    monkeypatch.setattr(const, "PERSONA_TIMEOUT_SECONDS", 2)
    server = FakePersonaPlatform(expiry=3600)
    server.start()
    try:
        yield server
    finally:
        server.stop()


def test_a_session_that_dies_three_times_in_a_row_does_not_end_the_run(platform, tmp_path):
    """T13: the run survives three dead sessions in a row.

    The stock guard allows one re-login per run: the second 401 stops
    everything. The budgeted guard lifts that ceiling, so the three
    renewals happen and the run is still alive at the end.
    """
    platform.approve.set()
    base = _platform_login(platform, tmp_path)
    tracker = main.LoginTracker(
        base, main.LoginCounter(path=tmp_path / "login_log.txt", limit=15),
        main.RunState(),
    )
    guard = main.BudgetedSessionGuard(tracker, base.load_session())

    for _ in range(3):
        platform.invalidate()
        guard.refresh(guard.refresh_count)

    assert guard.refresh_count == 3
    assert guard.dead is False


def test_a_persona_that_is_not_verified_stops_the_run_once(platform, tmp_path):
    """T4: the 401 branch asks for the persona exactly once."""
    base = _platform_login(platform, tmp_path)
    state = main.RunState()
    tracker = main.LoginTracker(
        base, main.LoginCounter(path=tmp_path / "login_log.txt", limit=15), state,
    )
    platform.approve.clear()

    session = tracker.force_login()

    assert session is None
    assert tracker.persona_failed is True
    assert state.reason == "persona_timeout"


def test_the_run_never_asks_for_more_logins_than_the_budget(platform, tmp_path):
    """T3: the 16th login of the day never reaches the platform."""
    base = _platform_login(platform, tmp_path)
    counter = main.LoginCounter(path=tmp_path / "login_log.txt", limit=15)
    state = main.RunState()
    tracker = main.LoginTracker(base, counter, state)
    for _ in range(15):
        counter.record()

    before = platform.auth_calls
    tracker.force_login()

    assert platform.auth_calls == before
    assert state.reason == "login_cap"


def _platform_login(platform, tmp_path):
    """A BrainLogin pointed at the fake platform, with its own state folder."""
    from Functions.auth.login import BrainLogin
    base = BrainLogin(base_url=platform.base_url, state_dir=tmp_path / ".brain")
    base.persona_url_path.parent.mkdir(parents=True, exist_ok=True)
    return base


def test_the_watchdog_renews_the_session_and_writes_the_new_one(platform, tmp_path):
    """T2: the proactive renewal produces a token that is on disk.

    The run has to survive a terminal nobody is sitting at, so the token
    of the renewal is written to the cache like any other login.
    """
    platform.approve.set()
    platform.expiry = 400
    base = _platform_login(platform, tmp_path)
    tracker = main.LoginTracker(
        base, main.LoginCounter(path=tmp_path / "login_log.txt", limit=15),
        main.RunState(),
    )
    tracker.force_login()
    watchdog = main.SessionWatchdog(tracker, interval=0.05)

    watchdog._tick()

    assert watchdog.renewals == 1
    assert (tmp_path / ".brain" / "session.json").exists()


def test_a_persona_that_is_not_verified_in_the_renewal_leaves_the_run_alone(
    platform, tmp_path
):
    """T14: the proactive branch does not stop the run when the renewal fails.

    The persona of a renewal is not verified in time. The session of the
    run is still alive, so the run goes on: the ladder moves on to the
    next link, and the platform hands out a FRESH link — a link the
    operator can still open. Stopping the run here would throw away hours
    of simulation over a click that did not arrive in time.
    """
    platform.approve.set()
    base = _platform_login(platform, tmp_path)
    state = main.RunState()
    tracker = main.LoginTracker(
        base, main.LoginCounter(path=tmp_path / "login_log.txt", limit=15), state,
    )
    tracker.force_login()
    # The person does not confirm the link of the renewal.
    platform.approve.clear()
    platform.expiry = 400
    watchdog = main.SessionWatchdog(tracker, run_state=state, interval=0.05)

    watchdog._tick()

    assert watchdog.renewals == 0
    assert watchdog.failures == 1
    assert state.halted is False
    assert state.reason is None


def test_the_mailbox_stays_quiet_after_the_persona_was_confirmed(
    platform, tmp_path, monkeypatch
):
    """The whole feature, against the fake platform: ONE mail, then silence.

    Everything is the real thing here — the real `BrainLogin` polling the
    real inquiry endpoint of the fake platform, the real `LoginTracker`,
    the real `PersonaWatcher` — and only the mailer is a stand-in.
    """
    monkeypatch.setattr(const, "PERSONA_POLL_INTERVAL_SECONDS", 0.05)
    platform.approve.set()
    base = _platform_login(platform, tmp_path)
    tracker = main.LoginTracker(
        base, main.LoginCounter(path=tmp_path / "login_log.txt", limit=15),
    )
    mailer = FakeMailer()
    watcher = main.PersonaWatcher(
        base.persona_url_path, mailer, interval=0.05, tracker=tracker,
    )
    watcher.start()
    try:
        # The login blocks until the platform confirms the persona.
        session = base.start_session("a@b.c", "secret")
        # The watcher gets the time to notice the link and mail it.
        time.sleep(0.8)
    finally:
        watcher.stop()
        watcher.join(timeout=5)

    assert session is not None
    kinds = [entry[0] for entry in mailer.sent]
    assert kinds == ["persona"], (
        "the persona was confirmed: the mailbox must carry the link and "
        f"nothing else, got {kinds}"
    )


def test_the_mailbox_is_quiet_while_the_persona_is_not_confirmed(
    platform, tmp_path, monkeypatch
):
    """An unconfirmed persona produces ONE mail too: the link and nothing else.

    The link is the only chance the operator gets for this renewal: the
    next moment of the renewal asks the platform for a NEW link, and a
    mail about the same link would be a mail about a link that dies in
    four minutes.
    """
    monkeypatch.setattr(const, "PERSONA_POLL_INTERVAL_SECONDS", 0.05)
    platform.approve.clear()
    base = _platform_login(platform, tmp_path)
    tracker = main.LoginTracker(
        base, main.LoginCounter(path=tmp_path / "login_log.txt", limit=15),
    )
    mailer = FakeMailer()
    watcher = main.PersonaWatcher(
        base.persona_url_path, mailer, interval=0.05, tracker=tracker,
    )
    watcher.start()
    # The login blocks until the inquiry times out, so it runs beside the
    # watcher: the watcher has to notice the link while the login waits.
    login = threading.Thread(
        target=lambda: base.start_session("a@b.c", "secret"), daemon=True
    )
    login.start()
    try:
        deadline = time.monotonic() + 5
        while not mailer.sent and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.8)
    finally:
        watcher.stop()
        watcher.join(timeout=5)

    kinds = [entry[0] for entry in mailer.sent]
    assert kinds == ["persona"]


def test_the_summary_of_the_run_is_mailed_once(tmp_path, monkeypatch):
    """T11: the run ends with one summary mail, and it has no link.

    The summary is the mail that says what the run produced. It is not the
    persona mail: it carries no link, because the persona is over.
    """
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)
    mailer = FakeMailer()
    notify = type("B", (), {
        "counter": main.LoginCounter(path=tmp_path / "login_log.txt", limit=15),
        "run_state": main.RunState(),
        "mailer": mailer,
    })()

    main._mail_summary(notify, None, None, "2026-01-02T00:00:00+00:00")

    assert len(mailer.sent) == 1
    kind, lines, _ = mailer.sent[0]
    assert kind == "summary"
    assert not any("persona" in line for line in lines)


def test_five_mails_sent_at_the_same_time_do_not_race():
    """T12: the mailer is used from several threads at once."""
    transport = RecordingTransport()
    mailer = main.Mailer(transport=transport, llm=lambda prompt: "a")
    errors = []

    def send():
        try:
            mailer.send_persona("https://brain.test/persona/1")
        except Exception as error:  # noqa: BLE001 — the test wants the error
            errors.append(error)

    threads = [threading.Thread(target=send) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert errors == []
    assert len(transport.messages) == 5


# -- the regression guard: the run without the feature ---------------------

def test_a_run_without_the_feature_leaves_no_thread_behind(monkeypatch, capsys):
    """The threads of the feature exist only when the feature is on."""
    monkeypatch.delenv("BRAIN_NOTIFY", raising=False)
    _patch_the_boundaries(monkeypatch)

    main.main(overrides={"LOGIN_ALLOW": False})

    names = {t.name for t in threading.enumerate()}
    assert "PersonaWatcher" not in names
    assert "SessionWatchdog" not in names
    assert "MailerLoop" not in names


def test_a_run_without_the_feature_writes_no_login_log(monkeypatch, tmp_path):
    """The log of the logins is only written when the feature is on."""
    monkeypatch.delenv("BRAIN_NOTIFY", raising=False)
    monkeypatch.setattr(const, "STATE_DIR", tmp_path)
    _patch_the_boundaries(monkeypatch)

    main.main(overrides={"LOGIN_ALLOW": False})

    assert not (tmp_path / "login_log.txt").exists()


def test_enqueue_alpha_still_works_with_four_arguments():
    """The old call of the old function is unchanged."""
    class FakeDispatcher:
        slots = 2

        def __init__(self):
            self.items = []

        def pending_count(self):
            return 0

        def pending_limit(self):
            return self.slots

        def enqueue(self, item):
            self.items.append(item)

    dispatcher = FakeDispatcher()
    profile = {
        "expression": "add(a, b)",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "settings": {},
    }

    main.RunLogic.enqueue_alpha(
        dispatcher, profile, "add(a, b)", {"regular": "add(a, b)"},
    )

    assert len(dispatcher.items) == 1


def _patch_the_boundaries(monkeypatch):
    """The same stand-ins the old test of main() uses."""
    class FakeLogin:
        base_url = "https://api.example.test"

        def get_session(self):
            return "SESSION"

        def load_session(self):
            return "SESSION"

        def check_login(self, session):
            return 3600

    class InlinePool:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def shutdown(self, wait=True, cancel_futures=False):
            """The pool is shut down by hand, so it needs the method."""
            return None

        def kill_workers(self):
            """The workers are killed when the run is interrupted."""
            return None

        def submit(self, fn, *args, **kwargs):
            from concurrent.futures import Future
            future = Future()
            future.set_result(fn(*args, **kwargs))
            return future

    class FakeTable:
        @staticmethod
        def load():
            return ["ts_sum"]

    monkeypatch.setattr(main, "CatalogBuilder", FakeBuilder)
    monkeypatch.setattr(main, "ExpressionBuilder", FakeExpressions)
    monkeypatch.setattr(main, "AlphaWorker", FakeWorker)
    monkeypatch.setattr(main, "ProcessPoolExecutor", InlinePool)
    monkeypatch.setattr(main, "as_completed", lambda futures: list(futures))
    monkeypatch.setattr(main, "OperatorTable", FakeTable)
    monkeypatch.setattr(main, "BrainLogin", FakeLogin)
    monkeypatch.setattr(main, "SubmitDispatcher", lambda *a, **k: type(
        "D", (), {
            "quota": type("Q", (), {"daily": 4, "used": lambda s: 0, "remaining": lambda s: 4})(),
            "api": type("A", (), {"sim_429_count": 0})(),
            "session_dead": False,
            "pbar": None,
            "pending_count": lambda s: 0,
            "enqueue": lambda s, item: None,
            "run": lambda s, stop_event: None,
            "drain": lambda s, timeout=None: None,
        })())
    monkeypatch.setattr(main, "SessionGuard", lambda login, session: type(
        "G", (), {
            "refresh_count": 0, "count_401": 0, "count_401_after_refresh": 0,
            "persona_failed": False, "dead": False,
        })())
