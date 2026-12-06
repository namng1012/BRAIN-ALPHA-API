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

from Functions.notify import status_report
from Functions.notify.mailer import Mailer
from Functions.notify.state import (
    mark_mail_handled,
    read_handled_mails,
    read_mail_thread,
    restore_mail_thread,
    thread_of,
    unmark_mail_handled,
    write_mail_thread,
)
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

# The ways the operator asks how the simulation is going. Like the STOP,
# the ask travels in the BODY of a reply: the subject of a reply is the
# subject of the mail it answers, so the operator writes "simulation
# process" into the thread of the run.
#
# The list is a CLOSED set of phrases, compared as whole lines, and it is
# checked only when the body carries no STOP: a mail that says "stop the
# run" is a stop, never a question about the progress.
STATUS_PHRASES = (
    "SIMULATION PROCESS",
    "SIMULATION PROGRESS",
    "STATUS OF THE RUN",
    "RUN STATUS",
    "TRẠNG THÁI SIMULATE",
    "TRẠNG THÁI RUN",
    "TIẾN TRÌNH SIMULATE",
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
STOP_SEARCH_SUBJECTS = (
    TRIGGER_SUBJECT,
    TRIGGER_STOP_SUBJECT,
    "STOP THE RUN",
    "STOP RUN",
)

# How long the watcher waits between two polls of the mailbox. The run
# takes hours, so a minute of delay costs nothing.
MAIL_POLL_SECONDS = 60

# How many of the newest candidate mails are read at each poll. The
# candidates are the mails whose subject is an action subject, and there
# are few of them; the window is a guard against a mailbox that holds a
# very long history of them.
#
# The window has to hold the replies of the operator as well: a STOP
# written into the thread of the run is titled "Re: BRAIN RUN", and it is
# found by scanning the mails of the window.
MAIL_SCAN_LIMIT = 60

# The UID of a mail in the answer of the server ("1 (UID 12345 BODY[] {50").
# The pattern is compiled once: every mail of every poll goes through it.
_UID_IN_HEAD = re.compile(r"\bUID\s+(\d+)")


class MailTrigger:
    """The run that a mail starts.

    The watcher of the mailbox: it polls the inbox, decides what each
    mail asks for, and hands the order to the trigger that starts the
    run. The phrases it recognises are the class' own: they are the
    vocabulary of the operator, and they belong to the thing that reads
    his mail.
    """

    def __init__(self, trigger=None, mailbox="INBOX", poll_seconds=MAIL_POLL_SECONDS,
                 mailer_factory=None):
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
    def subject_starts_run(subject):
        """Is this the subject that starts a run?

        The comparison is case-insensitive and ignores the spaces around the
        subject, because the mail client of the phone adds them.
        """
        if not subject:
            return False
        return subject.strip().upper() == TRIGGER_SUBJECT

    @staticmethod
    def subject_stops_run(subject):
        """Is this the subject that stops the run that is going?

        The subject has to name the stop, but it is not limited to the one
        exact wording: the operator writes `BRAIN STOP`, `STOP`, `STOP THE
        RUN` and `STOP RUN`, and all of them mean the same thing. What is
        NOT a stop is a subject that merely mentions the stop while asking
        something else ("Re: BRAIN STOP NOW").

        The `Re:` / `Fwd:` prefix is accepted and stripped: the STOP is often
        written as a reply, and a reply the client titles "Re: BRAIN STOP"
        has to stop the run just the same.
        """
        if not subject:
            return False
        normalized = subject.strip().strip(".!?,;:")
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
    def body_asks_status(body):
        """Does the body of the mail ask for the state of the simulation?

        The wording is the operator's own: the ask travels in the thread of
        the run, and the subject of a reply is the subject of the mail it
        answers, so there is no subject to match. A line that is one of the
        `STATUS_PHRASES` is the ask, once the punctuation around it is
        taken away.
        """
        if not body:
            return False
        for line in body.splitlines():
            if line.strip().strip(".!?,;:").upper() in STATUS_PHRASES:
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
        import imaplib

        creds = self._credentials()
        client = imaplib.IMAP4_SSL(creds["host"], 993)
        client.login(creds["user"], creds["password"])
        client.select(self.mailbox)
        return client

    def _answer(self, message, lines):
        """Answer the operator in the thread of the mail that asked.

        The operator asked by mail, so the answer goes back by mail. It
        is a REPLY of the mail it answers: the conversation stays one
        conversation, and the operator finds the answer where he wrote
        the question.

        The mailer is built for this one mail, because the thread of the
        answer is the thread of that mail. It is stopped right after the
        answer: a server that watches the mailbox for hours has no
        reason to keep an event loop of its own between two answers.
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
        mailer = factory(
            recipient=os.environ.get("NOTIFY_EMAIL") or sender,
            sender=sender,
            in_reply_to=thread["in_reply_to"],
            references=thread["references"],
            thread_subject=thread["subject"],
        )
        try:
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

    def _find_action_mail(self, client):
        r"""The newest mail that asks for something, or None.

        The mails are looked at by subject, and the ones that were
        already acted on are skipped by their `Message-ID`: the `\Seen`
        flag cannot say that (see `_candidate_uids`).

        Only the newest `MAIL_SCAN_LIMIT` candidate mails are read, and
        they are read in ONE fetch. The mailbox of this account holds tens
        of thousands of mails; fetching the subject of each of them one
        by one costs minutes — longer than the whole poll interval.

        The whole mail is fetched, not only its subject: the body holds
        the knobs of the run.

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
        if not uids:
            return None
        wanted = uids[-MAIL_SCAN_LIMIT:]
        # The fetch asks for UIDs, because that is what the search
        # answered in (see `_candidate_uids`). A fetch by sequence would
        # ask for DIFFERENT mails: the sequence of a mail and its uid are
        # two numbering systems, and they drift apart as the mailbox
        # grows (measured: the last mail of the INBOX had the sequence
        # 23262 and the uid 45769).
        status, payload = client.uid("FETCH", b",".join(wanted),
                                     "(UID BODY.PEEK[])")
        if status != "OK":
            return None
        fetched = self._messages_from_payload(payload)
        pairs = self._pair_uids(wanted, fetched)
        # The mails that were already acted on are skipped. The `\Seen`
        # flag cannot say that (see `_candidate_uids`), so the watcher
        # keeps its own list of the Message-IDs it has handled.
        handled = set(read_handled_mails())
        # The newest mail is examined first.
        for uid, message in reversed(pairs):
            subject = message.get("Subject")
            # A mail that was already handled is skipped before anything
            # else: it must not start a run again, and it must not stop
            # the run that is going.
            if message.get("Message-ID") in handled:
                continue
            # A mail of OURS is skipped too. The answer of the server
            # sits in the thread of the trigger, and its body carries
            # words like "dừng" — read as a command, the server would
            # stop the run it has just started.
            if message.get(Mailer.OWN_HEADER) == Mailer.OWN_VALUE:
                continue
            # A STOP is checked FIRST and is allowed to be a reply: the user
            # answers the thread of the run with "BRAIN STOP", and that mail
            # carries an In-Reply-To header. Skipping replies first would
            # hide the stop and the run would go on for hours.
            if self.subject_stops_run(subject):
                return uid, message, "stop", self._superseded(
                    pairs, uid)
            # A STOP is also allowed to travel in the body of a reply: the
            # subject of a reply is the subject of the mail it answers, so
            # a user who writes "BRAIN STOP" into the thread of the run
            # sends a mail titled "Re: BRAIN RUN". A mail that is a reply
            # is therefore looked at once more for a stop in its body.
            if message.get("In-Reply-To") and self.body_stops_run(
                    self._body_of(message)):
                return uid, message, "stop", self._superseded(
                    pairs, uid)
            # A question about the progress travels in the body of a reply
            # too, for the same reason the stop does. It is answered and
            # nothing else: a question does not replace the mails that are
            # older than it, so the superseded list is empty — a "BRAIN RUN"
            # that is waiting must still start.
            if message.get("In-Reply-To") and self.body_asks_status(
                    self._body_of(message)):
                return uid, message, "status", []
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
                        pairs, uid)
                continue
            if self.subject_starts_run(subject):
                return uid, message, "run", self._superseded(
                    pairs, uid)
        return None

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
                        "Đã nhận lệnh dừng. Run đang dừng dần: "
                        "các simulation đang chạy được chờ xong rồi gửi tổng kết.",
                    ])
                else:
                    self._answer(message, [
                        "Không có run nào đang chạy, nên không có gì để dừng.",
                    ])
                return stopped
            if action == "status":
                # The question is answered with the state of the run at
                # this moment. The answer is a reply in the thread of the
                # question, so the operator reads it where he asked.
                status = getattr(self.trigger, "status", lambda: {})()
                self._answer(message, status_report.status_lines(
                    status, status.get("log_path")))
                return False
            knobs, error = TriggerKnobs.parse(self._body_of(message))
            if error is not None:
                # A mail with a bad knob starts no run. The operator is
                # told WHY in the thread of his own mail: a trigger that
                # dies in silence is a trigger the operator waits for
                # hours (measured on the mailbox, 2026-11-16).
                print(f"[mail] trigger refused: {error}")
                self._answer(message, [
                    f"Không chạy được: {error}.",
                    "Sửa lại giá trị rồi gửi BRAIN RUN lần nữa.",
                ])
                return False
            # The thread of the conversation is written down before the
            # run starts: the mails of the run (the persona link, the
            # summary) are REPLIES to this mail, so the whole conversation
            # stays in one thread of the mailbox instead of scattering
            # over a dozen stray mails.
            previous = read_mail_thread()
            write_mail_thread(message)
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
                    f"Không khởi động được run: {error}.",
                    "Lệnh của bạn chưa bị bỏ qua — thử lại sau vài phút, "
                    "hoặc kiểm tra server (systemctl --user status brain-trigger).",
                ])
                return False
            if not started:
                # A run was already going, so this mail starts nothing. The
                # thread of the conversation must go back to the one of the
                # run that is going: the mails of that run — and the STOP
                # that answers them — belong to ITS thread, not to this.
                restore_mail_thread(previous)
                status = getattr(self.trigger, "status", lambda: {})()
                self._answer(message, [
                    "Một run đang chạy, nên lệnh này không tạo run mới.",
                    f"Run bắt đầu lúc {status.get('started_at') or 'không rõ'}.",
                ])
            elif superseded:
                # An older action mail of the same window was replaced by
                # this one: the operator wrote twice, and the second mail is
                # the last word. The older mail is marked handled and will
                # never start a run — so it is REPORTED, or the operator
                # waits for a run that is never going to start.
                self._answer(message, [
                    f"Đã ghi đè {len(superseded)} lệnh trước đó trong hộp thư "
                    f"(mail mới là lệnh cuối của bạn).",
                    "Lệnh cũ không chạy — nếu bạn muốn nó chạy, hãy gửi lại.",
                ])
            return started
        finally:
            client.logout()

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
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception as error:
                # A mailbox that cannot be read is not a reason to stop
                # watching: the network comes back. The error is written
                # down all the same — a watcher that fails in silence is
                # a watcher the operator cannot tell from a working one.
                print(f"[mail] poll failed: {error}")
            self._stop.wait(self.poll_seconds)

    def stop(self):
        self._stop.set()


def _strip_reply_prefix(subject):
    """Remove one leading `Re:` / `Fwd:` / `Fw:` prefix."""
    lowered = subject.lower()
    for prefix in ("re:", "fwd:", "fw:"):
        if lowered.startswith(prefix):
            return subject[len(prefix):].strip()
    return subject
