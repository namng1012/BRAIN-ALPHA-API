r"""The thread of the conversation of a run, the mails already acted on, and
the threads that are closed.

The mails of a run are REPLIES to the mail that triggered it: the persona
link, the re-login link and the summary of the run all belong to the
conversation of the trigger. Without the reply headers every one of them
is a mail of its own, and a run that renews its session ten times leaves
ten stray mails in the mailbox of the operator.

The thread file is the hand-over between two processes: the server reads
the mail and writes the thread, the run (a child process) reads it back
when it builds its mailer.

The handled-mails list is the second half: the `Message-ID` of every mail
the watcher has already acted on. The flag `\Seen` CANNOT be that mark —
Gmail marks the copy of a mail the operator sends to himself as READ at the
moment it arrives, so a watcher that searches `UNSEEN` never sees a trigger
the operator wrote in his own webmail. Measured on the mailbox
(2026-11-16): a `BRAIN RUN` sent from the webmail arrived with `\Seen`
already set, and the watcher ignored it. So the watcher asks for the mails
BY SUBJECT and keeps its own list of the ones it has already acted on. The
key is the `Message-ID`: it is unique per mail and it does not change when
the mail is read.

The list is a file, not a number in memory: the server is restarted
often (a new terminal, an autostart), and a list that lives in RAM would
make every trigger a first trigger again after a restart.

The closed-threads list is the third part: the root of every thread whose
run is over. A thread ends with the summary of its run, but a run that was
killed ends without one and its thread file is gone all the same — a reply
in that old thread would then be read as a fresh mail. The list keeps the
thread closed in the eyes of the watcher, and remembers whether the
operator was already told so.
"""

import json
import re
from datetime import datetime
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
    subject. A `[BRAIN <label>]` tag in the subject is stripped: the label
    identifies the run of the mail that started the thread, not every
    answer that quotes its subject.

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
        "subject": _strip_label(unfolded(message.get("Subject") or "")),
    }


def thread_chain_matches(message, thread):
    """Does the reply chain of `message` stay inside `thread`?

    A mail belongs to the thread of a run when its `In-Reply-To` or any
    id of its `References` is the root of the thread or one of the ids
    the server has already sent in it. That holds for a reply to the
    config mail AND for a reply to a mail of the run (the operator's
    "stop the run" replies to a server answer, not to the config).
    """
    root = (thread.get("in_reply_to") or "").strip()
    if not root:
        return False
    ids = {root}
    ids.update(part for part in (thread.get("references") or "").split() if part)
    ids.update(part for part in (thread.get("chain") or "").split() if part)
    in_reply_to = unfolded(message.get("In-Reply-To") or "")
    references = (message.get("References") or "").split()
    return in_reply_to in ids or any(part in ids for part in references)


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


# The label the server puts into the subject of a run's mails.
_LABEL_RE = re.compile(r"\[BRAIN\s+\d{8}-\d{6}\]", re.IGNORECASE)


def _strip_label(subject):
    """Remove a `[BRAIN <label>]` tag from a subject."""
    return " ".join(_LABEL_RE.sub("", subject).split())


def run_label_of(body):
    """The `Run: <label>` line of a mail of the server, or None."""
    match = re.search(r"^Run:\s*(\d{8}-\d{6})\s*$", body or "", re.MULTILINE)
    return match.group(1) if match else None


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
    thread["chain"] = ""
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


def append_thread_chain(message_id, path=None):
    """Record a `Message-ID` sent by the run in the thread file.

    The chain is handed to the run through `BRAIN_MAIL_THREAD` so the
    mailer can append each id as it sends, keeping the conversation
    recognisable when the operator replies to any mail of the run.
    """
    if not message_id:
        return
    target = _thread_path(path)
    thread = read_mail_thread(target)
    if not thread:
        return
    ids = thread.get("chain", "").split()
    if message_id not in ids:
        ids.append(message_id)
        thread["chain"] = " ".join(ids)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(thread, ensure_ascii=False), encoding="utf-8")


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


# ---------------------------------------------------------------------------
# The threads that are closed.
# ---------------------------------------------------------------------------
#
# A thread is closed when its run is over: the summary was sent, or the run
# ended without one (it was killed, the machine went down). The thread file
# itself is gone by then, so a reply of the operator in that old thread would
# be read as a fresh mail and could start a run nobody asked for.
#
# The closed list is the durable mark of it: one entry per thread root, with
# the moment it was closed and whether the operator was already told. The
# first reply of a closed thread is answered ("the run is over, send the
# config in a new mail"); the replies after it are silence.
CLOSED_THREADS_LIMIT = 200


def _closed_path(path=None):
    return Path(path) if path is not None else const.STATE_DIR / "mail_closed.json"


def read_closed_threads(path=None):
    """The closed threads: a list of `{root, closed_at, notified}`."""
    target = _closed_path(path)
    if not target.exists():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def closed_thread_of(message, path=None):
    """The entry of the closed thread this mail answers, or None.

    A mail answers a closed thread when its chain touches the `chain` of
    server Message-IDs recorded with the entry, or its `root` when the
    entry is one of the older records that only kept the root.
    """
    in_reply_to = unfolded(message.get("In-Reply-To") or "")
    references = (message.get("References") or "").split()
    chain = {in_reply_to} | set(references)
    chain.discard("")
    if not chain:
        return None
    for entry in read_closed_threads(path):
        entry_chain = set((entry.get("chain") or "").split())
        entry_chain.discard("")
        if entry.get("root"):
            entry_chain.add(entry["root"])
        if entry_chain & chain:
            return entry
    return None


def close_thread(root, chain=(), path=None):
    """Remember that the thread of this root is over.

    `chain` holds the Message-IDs of the server mails sent in the thread,
    so a reply to any one of them is still recognised after the thread
    file is gone (the operator's "stop the run" replies to a server
    answer, not to the config mail).
    """
    if not root:
        return []
    chain = chain or ()
    target = _closed_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    closed = read_closed_threads(target)
    if not any(entry.get("root") == root for entry in closed):
        closed.append({
            "root": root,
            "chain": " ".join(part for part in chain if part),
            "closed_at": datetime.now(const.TZ).isoformat(timespec="seconds"),
            "notified": False,
        })
        closed = closed[-CLOSED_THREADS_LIMIT:]
        target.write_text(json.dumps(closed, ensure_ascii=False), encoding="utf-8")
    return closed


def mark_closed_notified(root, path=None):
    """Remember that the operator was told this thread is over."""
    target = _closed_path(path)
    closed = read_closed_threads(target)
    changed = False
    for entry in closed:
        if entry.get("root") == root and not entry.get("notified"):
            entry["notified"] = True
            changed = True
    if changed:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(closed, ensure_ascii=False), encoding="utf-8")
    return closed
