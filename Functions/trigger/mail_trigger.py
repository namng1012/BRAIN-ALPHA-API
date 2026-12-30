"""The mail that starts a run, and the one that stops it.

The mail comes IN to the mailbox (IMAP, port 993, outbound): the machine
is behind CGNAT and no NAT can stop a connection that goes out. That is
why the trigger by mail does not need the server to be exposed to the
internet at all.

The mailbox is the one of `SMTP_USER` — the account the notification
mails are sent FROM. The trigger mail is a mail TO that account, sent
from another address, so a reply loop cannot happen.
"""

import email
import os
import re
import threading
from datetime import datetime, timedelta
from typing import Protocol

from Functions import constants as const
from Functions.notify import progress_report
from Functions.notify.mail_thread import _strip_label as _strip_run_label
from Functions.notify.mail_thread import (
    clear_mail_thread,
    close_thread,
    closed_thread_of,
    mark_closed_notified,
    mark_mail_handled,
    read_handled_mails,
    read_mail_thread,
    restore_mail_thread,
    run_label,
    run_label_of,
    thread_chain_matches,
    thread_of,
    unmark_mail_handled,
    write_mail_thread,
)
from Functions.notify.mailer import Mailer
from Functions.trigger.knobs import TriggerKnobs, carries_knob

# The subject that starts a run. It is exact on purpose: a mail that
# merely mentions the word would start a run by accident.
TRIGGER_SUBJECT = "BRAIN RUN"

# The subject that stops the run that is going. It is exact for the same
# reason as the one above: a mail that merely mentions the word must not
# stop a run by accident.
TRIGGER_STOP_SUBJECT = "BRAIN STOP"

# The ways the operator asks for the run to stop. The subject of a STOP
# is exact (`BRAIN STOP`), but the operator also stops a run by writing
# into the thread of the run, and there the wording is free: measured on
# the mailbox (2026-11-16) the operator wrote "Stop the run" into the
# thread, and the run went on for hours because only the exact phrase
# was recognised.
#
# The list is a CLOSED set of phrases, compared as whole lines: a line
# that merely mentions the stop while asking something else is not a
# stop. The phrases are written the way the operator writes them, in
# English and in Vietnamese.
STOP_PHRASES = (
    "BRAIN STOP",
    "STOP",
    "STOP THE RUN",
    "STOP RUN",
    "DỪNG RUN",
    "DỪNG",
)

# The ways the operator asks for the potential alphas SO FAR, in the
# thread of a run that is still going: he replies "report" and the
# server mails back the session_*_potential* CSVs of this run, so he
# can check and submit those alphas on BRAIN by hand while the run
# simulates the rest. Whole line, like the STOP and the STATUS asks:
# the word inside a sentence asks for nothing.
REPORT_PHRASES = (
    "REPORT",
)

# The way the operator asks for a session renewal RIGHT NOW, in the thread
# of a run that is still going: the renewal is otherwise started by the
# clock (the two moments of `SessionWatchdog`), and this is the ask for an
# operator who cannot wait for the next moment. Whole line, like the STOP,
# the STATUS and the REPORT asks.
VERIFY_PHRASES = (
    "VERIFY",
    "XÁC MINH",
    "XAC MINH",
)

# The subjects the mailbox is searched for. A STOP written into the
# thread of the run is titled "Re: BRAIN RUN" and is therefore found by
# the search of "BRAIN RUN" (IMAP matches the subject as a CONTAINS). A
# STOP written as a mail of its own has to be searched for by its own
# subject, or it would never be seen.
#
# The bare word "STOP" is NOT searched for: the mailbox holds dozens of
# mails whose subject merely mentions it (broker notifications, news
# letters), and they would crowd the window of the scan.
#
# The subjects are ASCII on purpose. Gmail's IMAP refuses a non-ASCII
# search key with "BAD [Could not parse command]" (measured on the
# mailbox of the operator, 2026-12-07), so "DỪNG" can never be a
# search key: the Vietnamese stop is found by reading the header of the
# candidates, not by searching for it (see `_find_action_mail`).
STOP_SEARCH_SUBJECTS = (
    TRIGGER_SUBJECT,
    TRIGGER_STOP_SUBJECT,
    "STOP THE RUN",
    "STOP RUN",
)

# How long the watcher waits between two polls of the mailbox. The run
# takes hours, so a minute of delay costs nothing.
MAIL_POLL_SECONDS = 60

# How long the watcher waits after a failed poll. The usual failure is the
# network not being up yet when the server starts at boot, so the retry is
# short: the mail is read as soon as the network is back.
MAIL_RETRY_SECONDS = 10

# How long one IMAP operation may take, in seconds. The socket of the
# mailbox is opened WITH this timeout, so a server that stops answering
# raises a socket error instead of blocking the watcher for ever.
#
# Without it the watcher died silently: the live process was stuck in
# `SSLSocket.recv` inside the FETCH of 60 mails (1.8 MB of bodies,
# measured 2026-12-07), with the counter of the received bytes frozen
# for 2.4 hours. The daemon was alive and the mailbox was unread, so a
# trigger the operator sent was never seen.
IMAP_TIMEOUT_SECONDS = 30

# How many of the newest candidate mails are READ at each poll.
#
# The candidates are the mails whose subject is an action subject. The
# window has to hold the replies of the operator as well: a STOP written
# into the thread of the run is titled "Re: BRAIN RUN", and it is found
# by scanning the mails of the window.
#
# The window is applied AFTER the mails of the server are taken out (see
# `_find_action_mail`), because the mails of the server are the ones that
# fill it: 385 of the 554 candidates of the mailbox of the operator were
# the summary of a run with its CSV attached, up to 783 KB each.
MAIL_SCAN_LIMIT = 60

# How many candidate mails are read IN ONE fetch of the headers.
#
# The header of a mail is small (about 200 bytes), so reading the header
# of every candidate costs a fraction of a second (554 candidates,
# 179 KB, 0.9 s — measured 2026-12-07) while reading the BODY of the
# same window cost 1.8 MB and blocked the watcher for hours. The bodies
# are fetched afterwards, and only for the handful of mails that really
# ask for something.
MAIL_HEADER_LIMIT = 600

# How many days back the mailbox is read for the subjects the SEARCH
# cannot reach (see `_recent_uids`). Three days held 160 mails on the
# mailbox of the operator, and their headers cost 34 KB and 0.63 s
# (measured 2026-12-07).
MAIL_RECENT_DAYS = 3

# The UID of a mail in the answer of the server ("1 (UID 12345 BODY[] {50").
# The pattern is compiled once: every mail of every poll goes through it.
_UID_IN_HEAD = re.compile(r"\bUID\s+(\d+)")


class RunTriggerProtocol(Protocol):
    """What `MailTrigger` needs from the run trigger it commands."""

    def start(self, overrides=None) -> bool: ...

    def stop(self) -> bool: ...


class MailTrigger:
    """The run that a mail starts.

    The watcher of the mailbox: it polls the inbox, decides what each
    mail asks for, and hands the order to the trigger that starts the
    run. The phrases it recognises are the class' own: they are the
    vocabulary of the operator, and they belong to the thing that reads
    his mail.
    """

    def __init__(self, trigger: RunTriggerProtocol, mailbox="INBOX",
                 poll_seconds: float = MAIL_POLL_SECONDS, mailer_factory=None):
        self.trigger = trigger
        self.mailbox = mailbox
        self.poll_seconds = poll_seconds
        # The seam the tests use to catch the answers of the server: the
        # caller passes the factory it wants, so replacing the mailer in
        # the caller is enough.
        self.mailer_factory = mailer_factory
        self._stop = threading.Event()

    # -- the vocabulary of the operator ----------------------------------------

    @staticmethod
    def decode_subject(subject):
        """The subject of a mail, as the operator wrote it.

        A subject that carries a non-ASCII character is sent ENCODED
        (RFC 2047): the operator's `DỪNG` travels as
        `=?utf-8?q?D=E1=BB=AANG?=`. Compared as it is, it matches nothing —
        the watcher never saw a Vietnamese stop (measured on the mailbox of
        the operator, 2026-12-07).

        The decoding is best-effort: a subject the parser cannot read is
        the raw string, so a broken header does not silence the watcher.
        """
        if not subject:
            return ""
        try:
            from email.header import decode_header, make_header

            return str(make_header(decode_header(subject)))
        except Exception:
            return subject

    @staticmethod
    def subject_starts_run(subject):
        """Is this the subject that starts a run?

        The comparison is case-insensitive and ignores the spaces around the
        subject, because the mail client of the phone adds them.
        """
        if not subject:
            return False
        subject = MailTrigger.decode_subject(subject)
        subject = _strip_run_label(subject)
        return subject.strip().upper() == TRIGGER_SUBJECT

    @staticmethod
    def subject_stops_run(subject):
        """Is this the subject that stops the run that is going?

        The subject has to name the stop, but it is not limited to the one
        exact wording: the operator writes `BRAIN STOP`, `STOP`, `STOP THE
        RUN`, `STOP RUN` and `DỪNG`, and all of them mean the same thing.
        What is NOT a stop is a subject that merely mentions the stop while
        asking something else ("Re: BRAIN STOP NOW").

        The `Re:` / `Fwd:` prefix is accepted and stripped: the STOP is often
        written as a reply, and a reply the client titles "Re: BRAIN STOP"
        has to stop the run just the same.

        The subject is decoded first: a Vietnamese stop travels encoded
        (see `decode_subject`), and compared as it is it is not a stop at
        all.
        """
        if not subject:
            return False
        normalized = MailTrigger.decode_subject(subject).strip().strip(".!?,;:")
        normalized = _strip_run_label(normalized).strip(".!?,;:")
        while True:
            stripped = _strip_reply_prefix(normalized)
            if stripped == normalized:
                break
            normalized = stripped
        return normalized.upper() in STOP_PHRASES

    @staticmethod
    def body_stops_run(body):
        """Does the body of the mail ask for the run to stop?

        The subject of a reply is the subject of the mail it answers, so a
        user who answers the thread of the run with "BRAIN STOP" writes a
        mail whose subject is "Re: BRAIN RUN" — the stop is in the body. The
        wording there is the operator's own: measured on the mailbox
        (2026-11-16) it was "Stop the run", which the exact comparison of
        `BRAIN STOP` did not recognise, and the run went on for hours.

        A line that is one of the `STOP_PHRASES` is a stop, once the
        punctuation around it is taken away: the operator writes "Stop the
        run." with a full stop, and the phrase is still the phrase. A line
        that merely mentions the stop while asking something else is not.
        """
        if not body:
            return False
        for line in body.splitlines():
            if line.strip().strip(".!?,;:").upper() in STOP_PHRASES:
                return True
        return False

    @staticmethod
    def body_asks_report(body):
        """Does the body of the mail ask for the potential alphas so far?

        Same whole-line rule as the stop and the status asks: a line
        that is exactly "report" (any case, punctuation around it
        stripped) asks; the word inside a sentence does not.
        """
        if not body:
            return False
        for line in body.splitlines():
            if line.strip().strip(".!?,;:").upper() in REPORT_PHRASES:
                return True
        return False

    @staticmethod
    def body_asks_verify(body):
        """Does the body of the mail ask for a renewal now?

        Same whole-line rule as the stop and the report asks: a line
        that is exactly "verify" (any case, punctuation around it
        stripped) asks; the word inside a sentence does not.
        """
        if not body:
            return False
        for line in body.splitlines():
            if line.strip().strip(".!?,;:").upper() in VERIFY_PHRASES:
                return True
        return False

    @staticmethod
    def imap_host():
        """The host of the mailbox that receives the trigger.

        The SMTP host and the IMAP host are two different services of the
        same provider: `smtp.gmail.com` is not `imap.gmail.com`. The IMAP
        host is derived from the SMTP one instead of being a new key of
        `.env`: the two belong together and only one of them is written
        down.
        """
        from dotenv import load_dotenv

        load_dotenv()
        smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
        if smtp_host.startswith("smtp."):
            return "imap." + smtp_host[len("smtp."):]
        return smtp_host

    # -- the mailbox -----------------------------------------------------------

    def _credentials(self):
        """The account of the mailbox: the one that sends the notifications."""
        from dotenv import load_dotenv

        load_dotenv()
        return {
            "host": self.imap_host(),
            "user": os.environ["SMTP_USER"],
            "password": os.environ["SMTP_PASSWORD"],
        }

    def _connect(self):
        """The connection to the mailbox.

        The socket is opened WITH a timeout. `imaplib.IMAP4_SSL` without
        one blocks for ever inside `SSLSocket.recv` when the server
        answers slowly, and the watcher of the mailbox died that way:
        the live process was stuck in the FETCH of the bodies of 60
        mails for 2.4 hours, with no exception and no answer to the
        operator (measured 2026-12-07).
        """
        import imaplib

        creds = self._credentials()
        client = imaplib.IMAP4_SSL(creds["host"], 993, timeout=IMAP_TIMEOUT_SECONDS)
        client.login(creds["user"], creds["password"])
        client.select(self.mailbox)
        return client

    def _answer(self, message, lines, attachments=None):
        """Answer the operator in the thread of the mail that asked.

        The operator asked by mail, so the answer goes back by mail. It
        is a REPLY of the mail it answers: the conversation stays one
        conversation, and the operator finds the answer where he wrote
        the question.

        The mailer is built for this one mail, because the thread of the
        answer is the thread of that mail. It is stopped right after the
        answer: a server that watches the mailbox for hours has no
        reason to keep an event loop of its own between two answers.

        The label of the run goes with the answer: the operator has to be
        able to see WHICH run the answer is about — the answer that
        refuses a mail says "a run is going", and without a name the
        operator cannot tell it from the run of an hour ago. It is taken
        from the `Run:` line of the mail when it carries one, and from
        the active thread whenever the mail answers that thread —
        including a reply to one of the server's own mails ("stop the
        run"), whose chain touches the root through `References`.
        """
        thread = thread_of(message)
        if thread is None:
            # A mail without a `Message-ID` cannot be answered as a reply.
            return False
        from dotenv import load_dotenv

        load_dotenv()
        sender = os.environ.get("SMTP_USER")
        factory = self.mailer_factory
        if factory is None:
            factory = Mailer
        active = read_mail_thread()
        label = run_label_of(self._body_of(message))
        references = thread["references"]
        if thread_chain_matches(message, active):
            label = label or active.get("label")
            root = active.get("in_reply_to")
            references = " ".join(part for part in (root, references) if part)
        mailer = factory(
            recipient=os.environ.get("NOTIFY_EMAIL") or sender,
            sender=sender,
            in_reply_to=thread["in_reply_to"],
            references=references,
            thread_subject=thread["subject"],
            run_label=label,
        )
        try:
            if attachments:
                return mailer.send_answer(lines, attachments=attachments)
            return mailer.send_answer(lines)
        finally:
            stop = getattr(mailer, "stop", None)
            if stop is not None:
                stop()

    @staticmethod
    def _messages_from_payload(payload):
        """The mails of a fetch answer, each with the uid it belongs to.

        The answer of `imaplib` holds, for each mail, a pair and then a
        closing parenthesis; only the pairs carry the mail. The first part
        of the pair is the raw response line of the server, and it carries
        the UID of the mail ("1 (UID 12345 BODY[] {50}") — which is the
        ONLY thing that says which mail is which.

        The pairs do NOT always come in the order of the uids that were
        asked for: a mail that is expunged between the SEARCH and the
        FETCH is simply not in the answer, and then every mail after it
        would be paired with the WRONG uid. So the uid of the mail is
        taken from the answer itself, and the position is only a fallback
        for a server that does not send the UID.

        The fallback is only trusted when the two lists have the SAME
        length: a position that has slipped is a wrong pairing, and a
        wrong pairing is a run started by the wrong mail.
        """
        fetched = []
        for part in payload:
            if not isinstance(part, tuple):
                continue
            head = part[0].decode("latin-1", errors="replace")
            match = _UID_IN_HEAD.search(head)
            # The uid of the SEARCH is BYTES, so the uid of the answer is
            # bytes too — the two are compared with each other.
            fetched.append((match.group(1).encode() if match else None,
                            email.message_from_bytes(part[1])))
        return fetched

    @staticmethod
    def _pair_uids(wanted, fetched):
        """The (uid, message) pairs of the window, in the order asked for.

        The uid of a mail comes from the answer of the server when it sent
        one — that pairing is exact. A server that does not send the UID
        leaves the position as the only clue, and the position is only
        trusted when the number of mails is the number of uids that were
        asked for: a mail that was expunged between the SEARCH and the
        FETCH shifts every mail after it, and a shifted pairing would
        start a run from the wrong mail.

        A mail whose uid cannot be established is DROPPED, never paired
        by guesswork: acting on the wrong mail is worse than not acting.
        """
        pairs = []
        positional = [f for f in fetched if f[0] is None]
        by_uid = {f[0]: f[1] for f in fetched if f[0] is not None}
        trust_position = len(positional) == len(wanted) and not by_uid
        for index, uid in enumerate(wanted):
            if uid in by_uid:
                pairs.append((uid, by_uid[uid]))
            elif trust_position:
                pairs.append((uid, positional[index][1]))
        return pairs

    def _candidate_uids(self, client):
        r"""The uids of the mails that could be an action, newest last.

        The mails are asked for BY SUBJECT, not by the `\Seen` flag. The
        flag cannot be the criterion: Gmail marks the copy of a mail the
        operator sends to himself as READ the moment it arrives — the
        mail was "read" by the client that sent it. A watcher that
        searched `UNSEEN` therefore never saw a `BRAIN RUN` written in
        the operator's own webmail, which is exactly how the operator
        writes it (measured on the mailbox, 2026-11-16).

        Two subjects are asked for, because both of them are action
        mails: `BRAIN RUN` starts a run, `BRAIN STOP` ends one. The
        reply of the operator (`Re: BRAIN RUN` with `BRAIN STOP` in the
        body) is not among them — it is found by searching the mails of
        the thread of the run.

        The other subjects of `STOP_SEARCH_SUBJECTS` are asked for too:
        a STOP the operator writes as a mail of its own ("Stop the run")
        has a subject of its own, and without the search for it the
        mailbox would never show it.

        The search asks for UIDs, not sequence numbers. The two are
        different numbering systems of the same mailbox: the SEARCH of
        `imaplib` returns the SEQUENCE of a mail (its position in the
        INBOX), while the answer of the FETCH carries the UID of the
        mail. The two agree only while the mailbox is young — measured
        on the mailbox of the operator (2026-12-02, 23 262 mails), the
        last mail of the INBOX had the sequence 23262 and the UID 45769.
        Pairing the two systems therefore matched NOTHING, every mail of
        the window was dropped as unpaired, and the watcher never acted
        on a mail again — a mailbox that grows silently kills the
        trigger. `uid("SEARCH", ...)` is the search that answers in
        UIDs, so it is the one that pairs with the FETCH.
        """
        uids = []
        for subject in STOP_SEARCH_SUBJECTS:
            status, data = client.uid("SEARCH", None, "SUBJECT", f'"{subject}"')
            if status != "OK":
                continue
            for uid in data[0].split():
                if uid not in uids:
                    uids.append(uid)
        # The sequence numbers are not comparable as strings ("9" > "10"),
        # so they are sorted as numbers.
        return sorted(uids, key=int)

    @staticmethod
    def _is_candidate_subject(subject):
        """Does this subject ask for something, or is it just a mail?

        The candidates of the window of the days are the mails whose
        subject is an action subject — and the ones that are REPLIES in the
        thread of a run, because a stop, a question and a corrected config
        all travel in the body of a reply.

        The subject is decoded first: the operator's `DỪNG` travels encoded
        (RFC 2047), and an encoded subject matches nothing.
        """
        decoded = MailTrigger.decode_subject(subject)
        if not decoded:
            return False
        if MailTrigger.subject_starts_run(decoded):
            return True
        if MailTrigger.subject_stops_run(decoded):
            return True
        # A reply of the thread of a run: the subject is the subject of
        # the mail it answers, so it is "Re: BRAIN RUN" — a subject the
        # SEARCH does find, and a subject the operator never writes alone.
        normalized = _strip_run_label(decoded.strip())
        while True:
            stripped = _strip_reply_prefix(normalized)
            if stripped == normalized:
                break
            normalized = stripped
        return normalized.strip().upper() in STOP_SEARCH_SUBJECTS

    def _recent_uids(self, client):
        r"""The uids of the mails of the last days, newest last.

        They are the candidates that the SEARCH cannot reach: Gmail's
        IMAP refuses a non-ASCII search key with "BAD [Could not parse
        command]" (measured 2026-12-07), so the Vietnamese stop of the
        operator — the subject `DỪNG` — is not a search key. It is also
        not indexed without its diacritics: a mail titled `DỪNG` does not
        answer `SUBJECT "DUNG"` either.

        So the window of the days is asked for INSTEAD, and the subject of
        every mail of it is read. The cost is small: the three last days
        held 160 mails, 34 KB of headers, 0.63 s (measured 2026-12-07).

        The window is a few days and not the whole history: a stop that
        is older than that is a stop nobody sent — the run it would stop
        is long over.
        """
        since = (datetime.now(const.TZ) - timedelta(days=MAIL_RECENT_DAYS)).strftime(
            "%d-%b-%Y")
        status, data = client.uid("SEARCH", None, "SINCE", since)
        if status != "OK" or not data or not data[0]:
            return []
        return sorted(data[0].split(), key=int)

    def _find_action_mail(self, client):
        r"""The newest mail that asks for something, or None.

        The mails are looked at in TWO steps, because the mailbox of the
        operator holds tens of thousands of mails and the bodies of the
        window are heavy (measured 2026-12-07: the 60 newest candidates
        held 1.8 MB, 47 of them were the summary of a run with its CSV
        attached, up to 783 KB each).

        The FIRST step reads the HEADERS of the candidates: the subject,
        the `Message-ID`, the `In-Reply-To` and the header that marks a
        mail as ours. The headers of every candidate cost a fraction of a
        second (554 candidates, 179 KB, 0.9 s — measured 2026-12-07),
        and they are enough to decide that a mail is NOT an action: the
        mails of the server and the mails that were already handled are
        taken out HERE, before the window is applied.

        That order is what keeps the window meaningful. The window is a
        limit of MAIL_SCAN_LIMIT mails of the OPERATOR; if the mails of
        the server were counted into it, the 47 of them that filled it
        would have pushed the operator's own mails out of it — and the
        trigger the operator sent at 18:22 would never have been seen.

        The SECOND step reads the BODY of the mails that survive: the
        body holds the knobs of the run, and the stop and the status of a
        reply travel in it. Only a handful of mails reach it, so the
        download is small.

        The newest mail that carries either subject wins: a STOP that
        was sent after a RUN is the last word of the operator.

        The result is a tuple of four: (uid, message, action, superseded).
        `superseded` holds the older action mails of the window. The
        operator writes "BRAIN RUN" twice when the first mail does not
        seem to do anything — the second one is the correction of the
        first, not a second run. They are handed back so the caller can
        mark them as read: left unseen, the next poll would act on them,
        and a run that starts right after a STOP is the worst case of it.
        """
        uids = self._candidate_uids(client)
        recent = self._recent_uids(client)
        # The candidates are the union of the two sets: the mails the
        # SEARCH found (the ASCII subjects) and the mails of the last days
        # (the subjects the SEARCH cannot reach, like `DỪNG`).
        wanted = sorted(set(uids) | set(recent), key=int)
        if not wanted:
            return None
        # -- step 1: the headers of the candidates ------------------------------
        wanted = wanted[-MAIL_HEADER_LIMIT:]
        status, payload = client.uid("FETCH", b",".join(wanted),
                                     "(UID BODY.PEEK[HEADER.FIELDS (SUBJECT "
                                     "MESSAGE-ID X-BRAIN-TRIGGER IN-REPLY-TO "
                                     "REFERENCES)])")
        if status != "OK":
            return None
        headers = self._pair_uids(wanted, self._messages_from_payload(payload))
        # The mails that were already acted on are skipped. The `\Seen`
        # flag cannot say that (see `_candidate_uids`), so the watcher
        # keeps its own list of the Message-IDs it has handled.
        handled = set(read_handled_mails())
        # The mails of the server are taken out too. The answer of the
        # server sits in the thread of the trigger, and its body carries
        # words like "dừng" — read as a command, the server would stop
        # the run it has just started.
        candidates = []
        for uid, message in headers:
            if message.get("Message-ID") in handled:
                continue
            if message.get(Mailer.OWN_HEADER) == Mailer.OWN_VALUE:
                continue
            # A mail of the window of the days that says nothing is not a
            # candidate: the window of the days holds every mail of the
            # operator, not only the ones that ask for something.
            if not self._is_candidate_subject(message.get("Subject")):
                continue
            candidates.append((uid, message))
        # The window of the scan is applied to what is LEFT: the mails of
        # the operator. The window is a guard against a mailbox that holds
        # a very long history of them.
        candidates = candidates[-MAIL_SCAN_LIMIT:]
        if not candidates:
            return None
        # -- step 2: the body of the mails that survived ------------------------
        bodies = self._bodies_of(client, [uid for uid, _ in candidates])
        # The newest mail is examined first.
        for uid, message in reversed(candidates):
            subject = message.get("Subject")
            # The body of the mail is the one of the full fetch; the header
            # alone does not hold the knobs of the run.
            message = bodies.get(uid, message)
            # A reply of a thread that is over is handed back as its own
            # action: the run of that conversation ended, so nothing said in
            # it is a command any more. It reaches `poll_once` so the
            # operator is told once, and then it is silence.
            if closed_thread_of(message) is not None:
                return uid, message, "closed", []
            # A STOP is checked FIRST and is allowed to be a reply: the user
            # answers the thread of the run with "BRAIN STOP", and that mail
            # carries an In-Reply-To header. Skipping replies first would
            # hide the stop and the run would go on for hours.
            if self.subject_stops_run(subject):
                return uid, message, "stop", self._superseded(
                    candidates, uid)
            # A STOP is also allowed to travel in the body of a reply: the
            # subject of a reply is the subject of the mail it answers, so
            # a user who writes "BRAIN STOP" into the thread of the run
            # sends a mail titled "Re: BRAIN RUN". A mail that is a reply
            # is therefore looked at once more for a stop in its body.
            if message.get("In-Reply-To") and self.body_stops_run(
                    self._body_of(message)):
                return uid, message, "stop", self._superseded(
                    candidates, uid)
            # A question about the progress travels in the body of a reply
            # too, for the same reason the stop does. It is answered and
            # nothing else: a question does not replace the mails that are
            # older than it, so the superseded list is empty — a "BRAIN RUN"
            # that is waiting must still start.
            # A "report" ask is answered the same non-destructive way:
            # potential alphas so far, read from the files, while the
            # run goes on. It is checked before the status ask because
            # it is the more specific one.
            if message.get("In-Reply-To") and self.body_asks_report(
                    self._body_of(message)):
                return uid, message, "report", []
            if message.get("In-Reply-To") and self.body_asks_verify(
                    self._body_of(message)):
                return uid, message, "verify", []
            # A reply inside a conversation is never a RUN trigger — UNLESS
            # it carries the knobs of a run. The server asked the operator
            # for a config that works, in the thread of his own trigger,
            # and his answer is a reply of that thread: the corrected
            # config comes back in the mail he answers. Measured on the
            # mailbox (2026-11-27): the operator replied in the thread of
            # the refusal with a legal config, and the reply was skipped
            # as a reply — no run, no answer, silence.
            #
            # The mails of a run are replies too, and they sit in the same
            # mailbox — but they are skipped EARLIER, by the header that
            # marks them as ours (`X-Brain-Trigger: server`). What is left
            # here is the operator's own mail.
            if message.get("In-Reply-To"):
                if carries_knob(self._body_of(message)):
                    return uid, message, "run", self._superseded(
                        candidates, uid)
                continue
            if self.subject_starts_run(subject):
                return uid, message, "run", self._superseded(
                    candidates, uid)
        return None

    def _bodies_of(self, client, uids):
        """The full mails of the uids given, keyed by uid.

        The bodies are fetched in ONE request, and only for the mails that
        survived the first step: the header of a mail is small, its body
        is not, and the bodies of the whole window are what filled the
        mailbox of the operator with 1.8 MB per poll (measured
        2026-12-07).

        A uid that the server does not answer is missing from the answer:
        the mail was expunged between the two fetches. The header of that
        mail is kept, so the caller can still read its subject.
        """
        if not uids:
            return {}
        status, payload = client.uid("FETCH", b",".join(uids), "(UID BODY.PEEK[])")
        if status != "OK":
            return {}
        fetched = self._messages_from_payload(payload)
        return {uid: message for uid, message in fetched if uid is not None}

    @staticmethod
    def _superseded(pairs, acted_uid):
        """The action mails of the window that the action made obsolete.

        They are the action mails that are OLDER than the one acted on. A
        mail that is NEWER would have been the one acted on instead — the
        newest mail is the last word of the operator.

        Both kinds of action mail are collected. A "BRAIN RUN" that is
        older than the mail acted on is a run that must not start later. A
        "BRAIN STOP" that is older than a "BRAIN RUN" is a stop that the
        operator has taken back by asking for a new run — left alone, it
        would stop the run that the newer mail started.
        """
        older = []
        handled = set(read_handled_mails())
        for uid, message in pairs:
            if uid == acted_uid:
                break
            subject = message.get("Subject")
            if message.get("In-Reply-To"):
                continue
            if message.get("Message-ID") in handled:
                continue
            if message.get(Mailer.OWN_HEADER) == Mailer.OWN_VALUE:
                continue
            if (MailTrigger.subject_starts_run(subject)
                    or MailTrigger.subject_stops_run(subject)):
                older.append((uid, message))
        return older

    def poll_once(self):
        r"""Look at the mailbox once. True when a run was started."""
        client = self._connect()
        try:
            found = self._find_action_mail(client)
            if found is None:
                return False
            uid, message, action, superseded = found
            # A run that is over leaves no conversation behind: the thread
            # of a run that ended is forgotten, so the next run starts its
            # own conversation and the mails of the next run do not land in
            # the thread of the run before it. A run that ended without
            # writing its summary (it was killed, the machine went down)
            # leaves the thread behind, and this is where it goes.
            #
            # The thread is CLOSED before it is forgotten: the file is the
            # only trace left of that conversation, and a reply in it would
            # otherwise be read as a fresh mail.
            status = getattr(self.trigger, "status", dict)()
            if status.get("state") == "finished":
                thread = read_mail_thread()
                if thread.get("in_reply_to"):
                    close_thread(thread["in_reply_to"], (thread.get("chain") or "").split())
                clear_mail_thread()
            answered = self._answer_closed_thread(message)
            if answered is not None:
                return answered
            # A run that is going owns the conversation: a mail that is
            # not part of its thread is refused, and the thread of the run
            # is left alone. The mails of the run — the persona link, the
            # summary — and the STOP that answers them belong to the
            # thread of the run, so a mail that opens a conversation of
            # its own would split the mailbox of the operator into two.
            #
            # The mail that is answered is the one of the thread of the
            # run: the operator's "STOP the run" is written into the
            # thread of the run, and it is the one mail that stops it. A
            # mail of its own is refused, whatever it says — a run that
            # stops because of a mail of another conversation is not the
            # run the operator is watching.
            refused = self._refuse_foreign_mail(message)
            if refused is not None:
                return refused
            # The mail is remembered by its Message-ID so the next poll
            # does not act on it again: one mail, one action. The `\Seen`
            # flag cannot say that — Gmail marks the copy of a mail the
            # operator sends to himself as read the moment it arrives.
            mark_mail_handled(message.get("Message-ID"))
            # The older action mails of the same window are remembered too:
            # they are the ones the newest one replaces. Left alone, the
            # next poll would act on them — a "BRAIN RUN" would start a
            # second run, and a run that starts right after a STOP is the
            # worst case of it.
            for _, old_message in superseded:
                mark_mail_handled(old_message.get("Message-ID"))
            if action == "stop":
                # The run that is going is stopped. The signal goes to the
                # group of the run, so the worker processes die with it
                # and the run unwinds the ordinary way — the CSVs of the
                # run are still written and mailed.
                stopped = self.trigger.stop()
                if stopped:
                    self._answer(message, [
                        "Stop received. The run is draining: the simulations "
                        "still running are waited for, then the summary is sent.",
                    ])
                else:
                    self._answer(message, [
                        "No run is going, so there is nothing to stop.",
                    ])
                return stopped
            if action == "report":
                # The potential alphas so far, while the run goes on.
                # Read-only: nothing in the run is touched. With no run
                # going there is no fresh snapshot to take, so only the
                # state line is answered.
                status = getattr(self.trigger, "status", dict)()
                if status.get("state") != "running":
                    self._answer(message, ["No run is going."])
                    return False
                lines, attachments = progress_report.potential_report_lines(
                    status, status.get("log_path"))
                self._answer(message, lines, attachments=attachments)
                return False
            if action == "verify":
                # A renewal now instead of at the next moment of the clock.
                # It spends one login of the day, so a run that has none
                # left is not asked at all.
                status = getattr(self.trigger, "status", dict)()
                if status.get("state") != "running":
                    self._answer(message, ["No run is going."])
                    return False
                verify = getattr(self.trigger, "verify", None)
                if verify is None or not verify():
                    self._answer(message, [
                        "Could not start a renewal: this run already used its "
                        f"{const.MAX_VERIFY_ASKS} verify asks, no login of the day is "
                        "left, or the run could not be signalled.",
                    ])
                    return False
                # No answer here: the persona mail that follows in this
                # thread already says the renewal started and carries the
                # link. A second mail would only repeat it.
                return False
            knobs, error = TriggerKnobs.parse(self._body_of(message))
            if error is not None:
                # A mail with a bad knob starts no run. The operator is
                # told WHY in the thread of his own mail: a trigger that
                # dies in silence is a trigger the operator waits for
                # hours (measured on the mailbox, 2026-11-16).
                print(f"[mail] trigger refused: {error}")
                self._answer(message, [
                    f"Cannot run: {error}.",
                    "Fix the value and send BRAIN RUN again.",
                ])
                return False
            # The thread of the conversation is written down before the
            # run starts: the mails of the run (the persona link, the
            # summary) are REPLIES to this mail, so the whole conversation
            # stays in one thread of the mailbox instead of scattering
            # over a dozen stray mails.
            previous = read_mail_thread()
            write_mail_thread(message, label=run_label())
            try:
                started = self.trigger.start(overrides=knobs)
            except OSError as error:
                # The run could not be SPAWNED. The mail is NOT marked as
                # handled: it is taken back, so the next poll tries again
                # and the trigger is not lost. The operator is told why,
                # in the thread of his own mail.
                unmark_mail_handled(message.get("Message-ID"))
                restore_mail_thread(previous)
                print(f"[mail] could not start the run: {error}")
                self._answer(message, [
                    f"Could not start the run: {error}.",
                    "Your command was not dropped — retry in a few minutes, "
                    "or check the server (systemctl --user status brain-trigger).",
                ])
                return False
            if not started:
                # A run was already going, so this mail starts nothing. The
                # thread of the conversation must go back to the one of the
                # run that is going: the mails of that run — and the STOP
                # that answers them — belong to ITS thread, not to this.
                restore_mail_thread(previous)
                status = getattr(self.trigger, "status", dict)()
                self._answer(message, [
                    "A run is already going, so this command starts no new run.",
                    f"The run started at {status.get('started_at') or 'unknown'}.",
                ])
            elif superseded:
                # An older action mail of the same window was replaced by
                # this one: the operator wrote twice, and the second mail is
                # the last word. The older mail is marked handled and will
                # never start a run — so it is REPORTED, or the operator
                # waits for a run that is never going to start.
                self._answer(message, [
                    f"Superseded {len(superseded)} earlier command(s) in the "
                    f"mailbox (the newest mail is your last word).",
                    "The older command does not run — send it again if you "
                    "want it to.",
                ])
            return started
        finally:
            client.logout()

    def _refuse_foreign_mail(self, message):
        """Refuse a mail that belongs to another conversation, or None.

        A run that is going owns the conversation: the mails it sends (the
        persona link, the summary) and the answers of the operator to
        those mails all belong to ITS thread. A mail that opens a
        conversation of its own while the run is going is refused, and the
        thread of the run is left exactly as it was.

        What decides that a mail is foreign is the chain of its headers:
        a mail that answers the thread of the run IS in that thread,
        whatever it says — the operator's "STOP the run" is written into
        the thread of the run. A mail whose chain does not touch the
        thread of the run is a new conversation, and it is refused.

        A run that has NO thread (a run started over HTTP) protects
        nothing: there is no conversation of it to keep, so every mail is
        heard and the single-flight rule of the trigger refuses the second
        run.

        The refusal is sent at once, in the thread of the mail that asked:
        the operator asked something, and silence is the worst answer.
        """
        status = getattr(self.trigger, "status", dict)()
        if status.get("state") != "running":
            return None
        thread = read_mail_thread()
        if not thread.get("in_reply_to"):
            # The run has no conversation of its own: nothing to protect.
            return None
        # The mail is in the thread of the run when its chain touches it.
        if thread_chain_matches(message, thread):
            return None
        # The mail is foreign. It is refused, and the thread of the run is
        # NOT touched: the conversation of the run goes on as it was.
        #
        # The mail is remembered as handled: a refusal that is repeated at
        # every poll would fill the mailbox of the operator with the same
        # answer, once a minute.
        mark_mail_handled(message.get("Message-ID"))
        self._answer(message, [
            "A run is going, and this mail is not part of its conversation.",
            "Your command is not executed now — send it again once the run is "
            "over, or reply inside the thread of the run so it is heard.",
        ])
        return False

    def _answer_closed_thread(self, message):
        """Answer a reply of a thread that is over, or None.

        A thread is over when its run ended: the summary went out, or the run
        was killed without one. The thread of that run is gone, so without
        this check a reply in it would be read as a fresh mail and could
        start a run.

        The operator is told ONCE, in the thread of his own reply: a config
        sent there would be read as a new run, so the answer says to send it
        in a new mail. Every reply after that one is silence.
        """
        entry = closed_thread_of(message)
        if entry is None:
            return None
        mark_mail_handled(message.get("Message-ID"))
        if entry.get("notified"):
            return False
        mark_closed_notified(entry["root"])
        self._answer(message, [
            "The run of this conversation is over.",
            "Send your config in a NEW mail (not a reply) to start the next run.",
        ])
        return False

    @staticmethod
    def _body_of(message):
        """The text of the body of a mail, whatever part it is in.

        `get_payload(decode=True)` works on every kind of message, so a
        mail the parser did not recognise as a multipart still gives its
        text. The charset of the part is used when it declares one.
        """
        if message.is_multipart():
            for part in message.walk():
                if part.get_content_maintype() == "text":
                    payload = part.get_payload(decode=True)
                    if payload is None:
                        continue
                    charset = part.get_content_charset() or "utf-8"
                    return payload.decode(charset, errors="replace")
            return ""
        payload = message.get_payload(decode=True)
        if payload is None:
            return str(message.get_payload())
        charset = message.get_content_charset() or "utf-8"
        return payload.decode(charset, errors="replace")

    def run_forever(self):
        """Watch the mailbox until the watcher is stopped."""
        # After a failure the next look comes soon: the usual failure is the
        # network not being up yet when the server starts at boot, and a
        # full poll interval would leave the operator's mail unseen for a
        # minute after the network is back.
        wait = self.poll_seconds
        while not self._stop.is_set():
            try:
                self.poll_once()
                wait = self.poll_seconds
            except Exception as error:
                # A mailbox that cannot be read is not a reason to stop
                # watching: the network comes back. The error is written
                # down all the same — a watcher that fails in silence is
                # a watcher the operator cannot tell from a working one.
                print(f"[mail] poll failed: {error}")
                wait = MAIL_RETRY_SECONDS
            self._stop.wait(wait)

    def stop(self):
        self._stop.set()


def _strip_reply_prefix(subject):
    """Remove one leading `Re:` / `Fwd:` / `Fw:` prefix."""
    lowered = subject.lower()
    for prefix in ("re:", "fwd:", "fw:"):
        if lowered.startswith(prefix):
            return subject[len(prefix):].strip()
    return subject
