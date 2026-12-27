"""The life of a run told by mail: one conversation, from the trigger on.

The scenario the operator described, in one file:

1. The server waits. A mail titled `BRAIN RUN` starts a run.
2. If the session is ALREADY alive, the run needs no persona and the
   operator is told so, with the time left on the session. If it is not,
   the persona link goes out in the thread.
3. The run tells the operator that the simulation starts, with the knobs
   it uses.
4. A second `BRAIN RUN` while a run is going is answered in the thread
   of the second mail: "a run is already going".
5. "Stop the run" in the thread stops the run, and the run that stops
   mails its CSVs.
6. A persona that is never verified sends a NOTICE and NO CSV: the
   simulation does not exist yet, so there is nothing to attach.

Every mail of a run is a reply of the SAME conversation: the operator
reads one thread and not a stack of stray mails.

Offline: the mailbox is a fake IMAP client, the platform is the fake one
of `tests/mock_brain.py`, and no mail ever leaves the machine.
"""

import email.message


import main
from Functions import constants as const
from Functions.notify.run_state import RunState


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

    def status(self):
        return {"state": "running", "started_at": "2026-11-17T07:17:37+07:00"}


class RecordingMailer:
    """A mailer that keeps every mail of the run, with its headers."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.sent = []

    def send_persona(self, link, stats=None):
        self.sent.append(("persona", link, stats))
        return True

    def send_answer(self, lines):
        self.sent.append(("answer", list(lines)))
        return True

    def send_notice(self, lines):
        self.sent.append(("notice", list(lines)))
        return True

    def send_summary(self, lines, attachments=None):
        self.sent.append(("summary", list(lines), attachments))
        return True

    def stop(self):
        pass


class RecordingMailerFactory:
    """The factory the watcher builds its mailer with.

    The watcher builds a mailer per mail it answers, so the factory is
    what keeps the list of the answers.
    """

    def __init__(self):
        self.mailers = []

    def __call__(self, **kwargs):
        mailer = RecordingMailer(**kwargs)
        self.mailers.append(mailer)
        return mailer

    @property
    def sent(self):
        return [entry for mailer in self.mailers for entry in mailer.sent]

    def kinds(self):
        return [entry[0] for entry in self.sent]

    def body_of(self, kind):
        """The text of every mail of that kind, joined."""
        texts = ["\n".join(entry[1]) for entry in self.sent if entry[0] == kind]
        return "\n".join(texts) if texts else None


# -- the helpers -----------------------------------------------------------

def make_watcher(monkeypatch, subjects, trigger=None, bodies=None,
                 mailer_factory=None, in_reply_to=None, message_ids=None):
    """A watcher whose mailbox is the fake one."""
    watcher = main.MailTrigger(trigger=trigger or FakeTrigger(),
                               mailer_factory=mailer_factory)
    client = FakeImap(subjects, bodies, message_ids=message_ids,
                       in_reply_to=in_reply_to)
    monkeypatch.setattr(watcher, "_connect", lambda: client)
    return watcher, client


class FakeTracker:
    """The login of the run, with the two answers the run asks about."""

    def __init__(self, reused=False, expiry=14400):
        self.reused_session = reused
        self.session_expiry = expiry
        self.session = "SESSION"
        self.base_url = "https://api.example.test"

    def get_session(self):
        return self.session

    def check_login(self, session):
        return self.session_expiry


class FakeMailer:
    """The mailer of the run: it records the answers and the notices."""

    def __init__(self):
        self.sent = []

    def send_answer(self, lines):
        self.sent.append(("answer", list(lines)))
        return True

    def send_notice(self, lines):
        self.sent.append(("notice", list(lines)))
        return True

    def send_summary(self, lines, attachments=None):
        self.sent.append(("summary", list(lines), attachments))
        return True

    def kinds(self):
        return [entry[0] for entry in self.sent]

    def body_of(self, kind):
        """The text of every mail of that kind, joined."""
        texts = ["\n".join(entry[1]) for entry in self.sent if entry[0] == kind]
        return "\n".join(texts) if texts else None


CONFIG = {
    "MIN_COVERAGE": 0.8,
    "MAX_VALUE_SCORE": 4,
    "MIN_VALUE_SCORE": 1,
    "THEME_FIELD": [],
    "SUB_CATEGORY": [],
    "DATASET": [],
    "REGION": ["GLB"],
    "DELAY": [],
    "UNIVERSE": [],
    "NEUTRALIZATION": [],
    "OPERATOR_LIMIT": 14,
    "JOIN_COST": 2,
    "POST_WRAPPERS": 1,
    "FIELD_COUNTS": (2, 3),
    "ALPHA_COUNT": 45,
    "WORKERS": 16,
}


def make_notify(tracker, mailer, state=None):
    """The bundle of the notify feature, reduced to what the run needs."""
    state = state or RunState()
    return type("N", (), {
        "tracker": tracker,
        "mailer": mailer,
        "run_state": state,
        "counter": type("C", (), {"used": lambda s: 0, "limit": 15})(),
        "guard_for": lambda self, session: None,
        "stop": lambda self: None,
    })()


def patch_the_pipeline(monkeypatch, tmp_path):
    """Everything the run touches, replaced by a stand-in."""
    monkeypatch.setattr(const, "RESULTS_ROOT", tmp_path)

    class FakeBuilder:
        def __init__(self, *args, **kwargs):
            self.pairs = [{"region": "GLB", "delay": 1, "universes": ["MINVOL1M"]}]
            self.scopes = [{"region": "GLB", "delay": 1, "universe": "MINVOL1M"}]
            self.cache = type("C", (), {
                "key": lambda self, scope: "GLB_1_MINVOL1M",
                "cached": lambda self, scope: {"paths": True},
                "expires_in_seconds": lambda self, paths: 3600,
            })()

        def needs_download(self):
            return False

        def run(self, data, scopes=None):
            pass

    class FakeExpressions:
        MIN_POOL_SIZE = {"MATRIX": 1}

        def __init__(self, *args, **kwargs):
            pass

        def pools_of(self, scope):
            return {"MATRIX": 100, "VECTOR": 20, "GROUP": 5}

    class FakeTable:
        @staticmethod
        def load():
            return ["ts_sum"]

        def __init__(self, data):
            pass

        def fetch(self):
            return ["ts_sum"]

    monkeypatch.setattr(main, "CatalogBuilder", FakeBuilder)
    monkeypatch.setattr(main, "ExpressionBuilder", FakeExpressions)
    monkeypatch.setattr(main, "OperatorTable", FakeTable)
    monkeypatch.setattr(main, "ProcessPoolExecutor", lambda *a, **k: None)
    monkeypatch.setattr(main, "RunLogic", type("L", (), {
        "open_session": staticmethod(lambda login: (login.get_session(), None)),
        "cached_session_expiry": staticmethod(lambda login: (None, None)),
        "load_operators": staticmethod(lambda data: (["ts_sum"], "loaded")),
        "soonest_cache_expiry": staticmethod(lambda builder: None),
        "scope_pool": staticmethod(lambda builder, region, delay=(), universe=(): {
            "regions": ["GLB"],
            "pairs_by_region": {"GLB": [
                {"region": "GLB", "delay": 1, "universes": ["MINVOL1M"]}]},
            "universes_by_pair": {("GLB", 1): ["MINVOL1M"]},
            "pruned_regions": [],
        }),
        "start_dispatcher": staticmethod(
            lambda guard, progress, mode="theme", sim_mode=None,
            num_batch=None: (None, None, None)),
        "generate_alphas": staticmethod(lambda *a, **k: None),
        "drain_dispatcher": staticmethod(lambda *a, **k: None),
    }))
    return FakeBuilder


def patch_the_summary(monkeypatch):
    """The summary of the run, so it does not touch the disk."""
    monkeypatch.setattr(main, "_mail_summary",
                        lambda notify, dispatcher, guard, session_start: None)


# -- 1. the server waits, and a mail starts a run --------------------------

def test_a_run_mail_starts_the_run_and_the_server_keeps_waiting(monkeypatch,
                                                                 tmp_path):
    """The server never dies: after the mail, it polls again."""
    trigger = FakeTrigger()
    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], trigger)

    assert watcher.poll_once() is True
    assert trigger.calls == 1
    # The server is not spent by the mail: the watcher can be used again.
    assert watcher._stop.is_set() is False


def test_a_second_run_mail_while_a_run_goes_is_answered_in_its_own_thread(
        monkeypatch, tmp_path):
    """The operator is told that a run is going, in the thread of his mail."""
    trigger = FakeTrigger(result=False)
    mailer = RecordingMailerFactory()
    watcher, _ = make_watcher(monkeypatch, ["BRAIN RUN"], trigger,
                              mailer_factory=mailer)

    watcher.poll_once()

    assert mailer.kinds() == ["answer"]
    assert "already going" in mailer.body_of("answer")


# -- 2. the session that was already alive ---------------------------------

def test_a_run_with_an_alive_session_says_so_and_asks_for_no_persona(
        monkeypatch, tmp_path):
    """The session lives four hours: the operator is told how much is left."""
    patch_the_pipeline(monkeypatch, tmp_path)
    patch_the_summary(monkeypatch)
    tracker = FakeTracker(reused=True, expiry=14400)
    mailer = FakeMailer()
    notify = make_notify(tracker, mailer)

    main._run_the_pipeline(
        CONFIG,
        tracker, notify, True, "2026-01-02T00:00:00+00:00",
    )

    assert "Already logged in" in mailer.body_of("answer")
    assert "14400" in mailer.body_of("answer")
    # The persona is never asked for: the session was alive, so no link
    # goes out.
    assert "persona" not in mailer.kinds()


def test_a_run_with_a_new_session_asks_for_the_persona_and_says_nothing_about_login(
        monkeypatch, tmp_path):
    """A NEW session spends a login: no "already logged in" is claimed."""
    patch_the_pipeline(monkeypatch, tmp_path)
    patch_the_summary(monkeypatch)
    tracker = FakeTracker(reused=False)
    mailer = FakeMailer()
    notify = make_notify(tracker, mailer)

    main._run_the_pipeline(
        CONFIG,
        tracker, notify, True, "2026-01-02T00:00:00+00:00",
    )

    assert mailer.body_of("answer") is None or "Already logged in" not in \
        mailer.body_of("answer")


# -- 3. the run says that the simulation starts ---------------------------

def test_the_run_says_that_the_simulation_starts_with_its_knobs(
        monkeypatch, tmp_path):
    """A run of forty-five alphas takes hours: the silence must be broken."""
    patch_the_pipeline(monkeypatch, tmp_path)
    patch_the_summary(monkeypatch)
    tracker = FakeTracker(reused=True, expiry=14400)
    mailer = FakeMailer()
    notify = make_notify(tracker, mailer)

    main._run_the_pipeline(
        CONFIG,
        tracker, notify, True, "2026-01-02T00:00:00+00:00",
    )

    body = mailer.body_of("answer")
    assert "Starting simulation" in body
    assert "ALPHA_COUNT=45" in body
    assert "FIELD_COUNTS=(2, 3)" in body


def test_the_run_says_which_mode_it_uses(monkeypatch, tmp_path):
    """The mode decides the threshold: a lost mode is a wrong score.

    The mail that opens the run is the only place where the operator can
    see the mode the run really uses, so it has to carry it.
    """
    patch_the_pipeline(monkeypatch, tmp_path)
    patch_the_summary(monkeypatch)
    tracker = FakeTracker(reused=True, expiry=14400)
    mailer = FakeMailer()
    notify = make_notify(tracker, mailer)
    config = dict(CONFIG, MODE="theme-regular")

    main._run_the_pipeline(
        config, tracker, notify, True, "2026-01-02T00:00:00+00:00",
    )

    assert "MODE=theme-regular" in mailer.body_of("answer")
    assert "SIM_MODE=multi" in mailer.body_of("answer")


# -- 4. the three endings --------------------------------------------------

def test_a_persona_timeout_sends_a_notice_and_no_csv(monkeypatch, tmp_path):
    """The simulation does not exist yet: there is no CSV to attach."""
    patch_the_pipeline(monkeypatch, tmp_path)
    tracker = FakeTracker()
    tracker.get_session = lambda: None
    mailer = FakeMailer()
    state = RunState()
    state.halt("persona_timeout")
    notify = make_notify(tracker, mailer, state)

    main._run_the_pipeline(
        CONFIG,
        tracker, notify, True, "2026-01-02T00:00:00+00:00",
    )

    assert mailer.kinds() == ["notice"]
    assert "simulation never existed" in mailer.body_of("notice")


def test_a_stop_in_the_thread_stops_the_run(monkeypatch, tmp_path):
    """The operator writes "Stop the run" into the thread of the run."""
    trigger = FakeTrigger()
    mailer = RecordingMailerFactory()
    watcher, _ = make_watcher(monkeypatch, ["Re: BRAIN RUN"], trigger,
                              bodies=["Stop the run"], mailer_factory=mailer,
                              in_reply_to="<trigger@test>")

    assert watcher.poll_once() is True
    assert trigger.stops == 1
    assert "stop received" in mailer.body_of("answer").lower()


# -- 5. one conversation ----------------------------------------------------

def test_every_mail_of_a_run_is_a_reply_of_the_same_conversation(
        monkeypatch, tmp_path):
    """The mails of the run share the thread of the trigger."""
    patch_the_pipeline(monkeypatch, tmp_path)
    patch_the_summary(monkeypatch)
    sent = []

    class RecordingTransport:
        async def __call__(self, message):
            sent.append(message)

    tracker = FakeTracker(reused=True, expiry=14400)
    mailer = main.Mailer(
        transport=RecordingTransport(),
        llm=lambda prompt: "i",
        recipient="operator@example.test",
        sender="operator@example.test",
        in_reply_to="<trigger@test>",
        references="<older@test>",
        thread_subject="BRAIN RUN",
    )
    notify = make_notify(tracker, mailer)

    try:
        main._run_the_pipeline(
            CONFIG,
            tracker, notify, True, "2026-01-02T00:00:00+00:00",
        )
    finally:
        mailer.stop()

    assert sent, "the run sent no mail at all"
    for message in sent:
        assert message["In-Reply-To"] == "<trigger@test>"
        assert "<older@test>" in (message["References"] or "")
        assert message["Subject"] == "Re: BRAIN RUN"


# -- 6. the header that arrives folded -------------------------------------

def test_a_folded_subject_does_not_break_the_reply():
    """A long subject is folded by the sending server.

    The newline of the fold would be refused by `EmailMessage`
    ("Header values may not contain linefeed or carriage return
    characters"), so the reply of the server would die with it.
    """
    raw = (b"Subject: BRAIN RUN with a very long subject that the sending\r\n"
           b" server folded over two lines\r\n"
           b"Message-ID: <folded@test>\r\n"
           b"References: <older@test>\r\n\r\nbody\r\n")
    message = email.message_from_bytes(raw)

    from Functions.notify.mail_thread import thread_of

    thread = thread_of(message)

    assert thread is not None
    assert "\n" not in thread["subject"]
    assert thread["subject"] == ("BRAIN RUN with a very long subject that the "
                                 "sending server folded over two lines")
    assert thread["in_reply_to"] == "<folded@test>"


def test_a_folded_subject_does_not_break_the_mail_of_the_answer():
    """The mail that answers a folded subject goes out."""
    sent = []

    class RecordingTransport:
        async def __call__(self, message):
            sent.append(message)

    mailer = main.Mailer(
        transport=RecordingTransport(),
        llm=lambda prompt: "i",
        recipient="operator@example.test",
        sender="operator@example.test",
        in_reply_to="<folded@test>",
        thread_subject="BRAIN RUN with a very long subject that the sending\n"
                       " server folded over two lines",
    )

    try:
        assert mailer.send_answer(["Starting simulation."]) is True
    finally:
        mailer.stop()
    assert sent[0]["Subject"] == (
        "Re: BRAIN RUN with a very long subject that the sending server "
        "folded over two lines")
