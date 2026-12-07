"""The state a run can be halted in, and the budget of the logins of the day."""

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from Functions import constants as const

# How many handled mails are remembered. A trigger older than this was
# acted on long ago; the list only needs to survive a restart of the
# server.
HANDLED_MAILS_LIMIT = 200

# The environment variable the server hands the thread of the conversation
# to the run in.
#
# It is defined HERE, once: the server writes it (`Functions.trigger
# .process`) and the run reads it (`Functions.notify.bundle`), and two
# copies of the same name could drift apart — the server would hand the
# thread over under one name and the run would look for another.
MAIL_THREAD_ENV = "BRAIN_MAIL_THREAD"


class RunState:
    """Why the run stopped, and the flag every thread of the run watches.

    Four things can end a run before it has its alphas: the daily login
    budget is spent ("login_cap"), the persona could not be verified
    ("persona_timeout"), the mail server is down ("smtp_down") and the
    session died and could not be renewed ("session_dead"). The first
    reason wins: it is the one that explains the rest.
    """

    def __init__(self):
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._reason = None
        # True when the run was stopped WITHOUT killing the simulation
        # pipeline: the simulations that are already on the platform are
        # waited for, only the generation stops.
        self._graceful = False
        # The three things a halt has to reach. They exist only once the
        # run has built them, so they are attached later.
        self.guard = None
        self.dispatcher = None
        self.stop_event = None
        # Why the alphas were skipped, and how many of them each reason
        # skipped. A skipped alpha is not an error, but a run that skipped
        # EVERY alpha has to say why in its summary mail — a summary that
        # says "Alphas của run: 0" and nothing else is the silence this
        # count exists to break.
        self._skips = {}

    def note_skip(self, reason):
        """Count one skipped alpha, under the reason it was skipped."""
        with self._lock:
            self._skips[reason] = self._skips.get(reason, 0) + 1

    @property
    def skips(self):
        """The skipped alphas, by reason."""
        with self._lock:
            return dict(self._skips)

    @property
    def skipped_count(self):
        """How many alphas were skipped, for any reason."""
        with self._lock:
            return sum(self._skips.values())

    def attach(self, guard=None, dispatcher=None, stop_event=None):
        """Give the state the parts of the run it has to be able to stop."""
        with self._lock:
            if guard is not None:
                self.guard = guard
            if dispatcher is not None:
                self.dispatcher = dispatcher
            if stop_event is not None:
                self.stop_event = stop_event
            graceful = self._graceful
        if dispatcher is not None and graceful:
            # The run was stopped before the dispatcher existed: the stop
            # has to reach it now, or it would keep posting new alphas.
            dispatcher.begin_drain()

    def halt(self, reason):
        """Stop the run and remember why.

        The guard is marked dead, the dispatcher is told the session is
        gone and the stop event is set: the simulation slots are waiting on
        that event, so without it they would wait for the full drain
        timeout.
        """
        with self._lock:
            if self._reason is None:
                self._reason = reason
            self._event.set()
            guard = self.guard
            dispatcher = self.dispatcher
            stop_event = self.stop_event
        if guard is not None:
            guard.dead = True
        if dispatcher is not None:
            dispatcher.session_dead = True
        if stop_event is not None:
            stop_event.set()

    def stop_gracefully(self, reason):
        """Stop the generation, but let the posted simulations finish.

        The hard halt (`halt`) kills the simulation pipeline: the guard is
        marked dead and the dispatcher is told the session is gone. That
        is right when the session itself is dead — nothing can be polled
        any more — and wrong for a stop that is not about the session:
        the simulations that are already on the platform keep running
        there, and their results are the ones the operator asked for.

        So this stop only closes the door of the generation: the
        dispatcher stops taking new payloads and keeps the ones it is
        working on, and the run ends when they are done.
        """
        with self._lock:
            if self._reason is None:
                self._reason = reason
            self._event.set()
            dispatcher = self.dispatcher
            self._graceful = True
        if dispatcher is not None:
            dispatcher.begin_drain()

    @property
    def halted(self):
        return self._event.is_set()

    @property
    def reason(self):
        with self._lock:
            return self._reason


class LoginCounter:
    """How many logins of the day are left.

    The platform allows 25 logins a day and 5 per minute, and it counts
    the day in UTC ("try again tomorrow (UTC timezone)"), so the counter
    counts the UTC day too. Every real POST /authentication is one login,
    which is what the run spends when it renews a session.

    The log is a file, not a number in memory: the budget belongs to the
    day, not to the run, and two runs of the same day share it.
    """

    def __init__(self, path=None, limit=15):
        self.path = Path(path) if path is not None else const.STATE_DIR / "login_log.txt"
        self.limit = limit
        self._lock = threading.Lock()

    def record(self):
        """Count one login of today."""
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(const.TZ).isoformat(timespec="seconds")
            with self.path.open("a", encoding="utf-8") as f:
                f.write(f"{stamp}\n")

    def used(self):
        """How many logins of the current UTC day were spent."""
        today = datetime.now(timezone.utc).date()
        if not self.path.exists():
            return 0
        count = 0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                stamp = datetime.fromisoformat(line)
            except ValueError:
                # A line the counter cannot read is a line it cannot count;
                # it is skipped rather than allowed to break the count.
                continue
            if stamp.astimezone(timezone.utc).date() == today:
                count += 1
        return count

    def remaining(self):
        """How many logins of the day are still available."""
        return max(0, self.limit - self.used())


# The thread of the conversation, written down when a mail starts a run.
#
# The mails of a run are REPLIES to the mail that triggered it: the persona
# link, the re-login link and the summary of the run all belong to the
# conversation of the trigger. Without the reply headers every one of them
# is a mail of its own, and a run that renews its session ten times leaves
# ten stray mails in the mailbox of the operator.
#
# The file is the hand-over between two processes: the server reads the
# mail and writes the thread here, the run (a child process) reads it back
# when it builds its mailer.
#
# The path is resolved when the function is called, not at import: the
# state folder can be moved (`BRAIN_STATE_DIR`), and a path frozen at
# import would keep writing into the folder of the project even after the
# folder was moved.
def _thread_path(path=None):
    return Path(path) if path is not None else const.STATE_DIR / "mail_thread.json"


def thread_of(message):
    """The thread of the conversation of a mail, as a dict.

    Only the headers that make a reply a reply are kept: the `Message-ID`
    it answers, the chain of `References` it already carries, and its
    subject.

    Returns None when the mail carries no `Message-ID` — a mail without
    one cannot be answered as a reply, so the mails of that run are sent
    as new mails.
    """
    message_id = message.get("Message-ID")
    if not message_id:
        return None
    references = message.get("References") or ""
    return {
        "in_reply_to": unfolded(message_id),
        "references": unfolded(references),
        "subject": unfolded(message.get("Subject") or ""),
    }


def run_label(started_at=None):
    """The name of a run, as the operator reads it.

    The operator sends one mail and one run comes out of it; the mails of
    that run all go out into the same conversation, so the operator has
    no way to tell which run a mail belongs to. The label is the moment
    the run was recognised — `20261207-221503` — written down with the
    thread so every mail of the run carries the same one.

    It is a NAME, not an identity: what identifies a run for the machine
    is the `Message-ID` of the mail that started it. The label only says
    which run a mail is about, in a form the operator can read.
    """
    moment = started_at or datetime.now(const.TZ)
    return moment.strftime("%Y%m%d-%H%M%S")


def unfolded(value):
    """A header value on one line.

    A long header is folded by the sending server: it arrives as several
    lines separated by a newline. Python's parser keeps that newline in
    the value, and a header value that carries one is refused by
    `EmailMessage` ("Header values may not contain linefeed or carriage
    return characters") — so the reply of the server would die with that
    error (measured on the mailbox, 2026-11-17).

    Folding is whitespace: the lines are joined with a single space, and
    the value is stripped of the whitespace around it.
    """
    return " ".join(value.split())


def write_mail_thread(message, path=None, label=None):
    """Write down the thread of the mail that starts a run.

    `message` is the parsed mail. The dict that is written is the one
    `thread_of` builds.

    `label` is the name of the run — the moment the run was recognised
    (see `run_label`). It goes down with the thread so every mail of the
    run can carry it.

    Returns the dict that was written, or None when the mail carries no
    `Message-ID` — a mail without one cannot be answered as a reply, so
    the mails of that run are sent as new mails.
    """
    thread = thread_of(message)
    if thread is None:
        return None
    thread["label"] = label or run_label()
    target = _thread_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(thread, ensure_ascii=False), encoding="utf-8")
    return thread

def read_mail_thread(path=None):
    """The thread of the conversation, or an empty dict when there is none.

    A run that was started by `POST /run` instead of by a mail has no
    thread: its mails are sent as new mails, exactly as before.
    """
    target = _thread_path(path)
    if not target.exists():
        return {}
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def clear_mail_thread(path=None):
    """Forget the thread of the conversation.

    A run that is started by `POST /run` has no mail to reply to. The
    thread of the previous run has to go, or the mails of this run would
    land in the thread of the last one.
    """
    target = _thread_path(path)
    target.unlink(missing_ok=True)


def restore_mail_thread(thread, path=None):
    """Put back a thread that was replaced by mistake.

    A trigger mail that starts NO run — a run was already going — must not
    change the thread of the conversation: the run that is going, and the
    STOP that answers it, belong to the thread that was written down
    before.
    """
    target = _thread_path(path)
    if not thread:
        target.unlink(missing_ok=True)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(thread, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# The mails that were already acted on.
# ---------------------------------------------------------------------------
#
# The flag `\Seen` CANNOT be the "already handled" mark of the watcher.
# Gmail marks the copy of a mail the operator sends to himself as READ at
# the moment it arrives: the mail was "read" by the client that sent it.
# A watcher that searches `UNSEEN` therefore never sees a trigger the
# operator wrote in his own webmail — which is exactly how the operator
# writes it. Measured on the mailbox (2026-11-16): a `BRAIN RUN` sent
# from the webmail arrived with `\Seen` already set, and the watcher
# ignored it.
#
# So the watcher asks for the mails BY SUBJECT and keeps its own list of
# the ones it has already acted on. The key is the `Message-ID`: it is
# unique per mail and it does not change when the mail is read.
#
# The list is a file, not a number in memory: the server is restarted
# often (a new terminal, an autostart), and a list that lives in RAM
# would make every trigger a first trigger again after a restart.

def _handled_path(path=None):
    return Path(path) if path is not None else const.STATE_DIR / "mail_handled.json"


def read_handled_mails(path=None):
    """The `Message-ID` of the mails the watcher has already acted on."""
    target = _handled_path(path)
    if not target.exists():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return list(data) if isinstance(data, list) else []


def mark_mail_handled(message_id, path=None):
    """Remember that this mail was acted on.

    A mail without a `Message-ID` cannot be remembered: there is no key
    that identifies it. Such a mail is therefore not marked — it is acted
    on again at the next poll, which is the safe direction: a duplicate
    run is refused by the single-flight rule, while a lost trigger is
    never noticed.
    """
    if not message_id:
        return []
    target = _handled_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    handled = read_handled_mails(target)
    if message_id in handled:
        return handled
    handled.append(message_id)
    # The list only grows by one mail per poll, so it is trimmed to the
    # last few hundred: a trigger older than that was acted on long ago.
    handled = handled[-HANDLED_MAILS_LIMIT:]
    target.write_text(json.dumps(handled, ensure_ascii=False), encoding="utf-8")
    return handled


def unmark_mail_handled(message_id, path=None):
    """Forget that this mail was acted on.

    The watcher marks a mail BEFORE it acts on it, so that a mail is
    acted on once. When the action FAILS — the run could not be spawned —
    the mark has to be taken back: otherwise the trigger is consumed and
    never retried, and the operator waits for a run that was never
    started.
    """
    if not message_id:
        return []
    target = _handled_path(path)
    handled = read_handled_mails(target)
    if message_id not in handled:
        return handled
    handled = [m for m in handled if m != message_id]
    target.write_text(json.dumps(handled, ensure_ascii=False), encoding="utf-8")
    return handled
