"""The mail of the run: the persona link and the summary."""

import asyncio
import os
import threading
import uuid
from datetime import datetime
from email.message import EmailMessage
from email.utils import format_datetime
from typing import Any, Literal

import aiosmtplib
from pydantic import create_model

from Functions import constants as const
from Functions.generation.llm.models import cpu_fallback_llm, is_gpu_failure, local_llm


def _literal_of(values: tuple[Any, ...]) -> Any:
    """Literal[...] over the ids of this one request, built at runtime."""
    lit: Any = Literal
    return lit[values]

# The paragraphs the model may pick for the opening of the persona mail. Each
# one is complete and true on its own: it says that BRAIN waits for the
# confirmation in the browser and that the run goes on after it. The link, the
# counters and the numbers are never in here — the body template adds them.
PARAGRAPHS = (
    "BRAIN is waiting for you to confirm your persona in the browser. "
    "Open the link below and finish the check; the run carries on as soon as "
    "it goes through.",
    "The persona of this run still has to be verified. Follow the link below, "
    "confirm it in your browser, and the run will pick up where it left off.",
    "Your run is paused until the persona is verified. Open the link below to "
    "complete the check, and the program will resume on its own once it is done.",
    "Persona verification is still pending. Use the link below to confirm it in "
    "your browser; the run continues automatically after that.",
)
CHOICES = {str(index): paragraph for index, paragraph in enumerate(PARAGRAPHS)}

# The prompt of the selection. Short, and it says what NOT to do: the model is
# small, and the instruction to write prose was the tail it used to copy.
SYSTEM = (
    "You choose one paragraph of an email. Answer with the id of one choice, "
    "nothing else. Never repeat these instructions."
)
HUMAN = (
    "The email tells the operator that BRAIN waits for a persona confirmation "
    "in the browser, and that the run goes on after it. Pick the clearest "
    "paragraph:\n"
    + "\n".join(f"{choice}: {text}" for choice, text in CHOICES.items())
)


class Mailer:
    """Sends the persona link and the summary of the run by mail.

    The model writes the opening paragraph; the link, the counters and
    the file names come from the fixed template, so a model that invents
    something cannot put a wrong link in the mail. What the model writes
    is checked before it is used (fail-closed): an intro that carries a
    code fence is thrown away and the template is used instead.

    The SUBJECT is never the model's: every mail of a run carries the
    same subject — the subject of the mail that triggered the run, with
    a "Re:" in front — so the whole run is one conversation in the
    mailbox. A subject that changes from one mail to the next would
    split the run into a stack of unrelated mails, which is exactly the
    spam the operator does not want.

    The mail is sent from a thread of its own, with an event loop of its
    own: the SMTP conversation is asynchronous, and a run that spends
    hours in one thread must not have its event loop blocked by a mail.
    """

    INTRO_MAX = 1500
    LLM_TIMEOUT = 10.0
    SEND_TIMEOUT = 60.0
    # The mail asks for one id: a cold answer, a short budget. The model and
    # the factory stay the ones of the project.
    MAIL_TEMPERATURE = 0.2
    MAIL_NUM_PREDICT = 32

    SUBJECT_TEMPLATE = "[BRAIN] Persona verification needed to keep the session alive"
    INTRO_TEMPLATE = (
        "The BRAIN session of this run is about to expire. Open the link below "
        "in your browser and verify the persona; the run continues right after."
    )
    SUMMARY_SUBJECT = "[BRAIN] Run summary"
    NOTICE_SUBJECT = "[BRAIN] The run could not run"
    ANSWER_SUBJECT = "[BRAIN] Trigger reply"

    # The first line of the body of each mail of a run. The subject is
    # the same for all of them, so the body is what tells the operator
    # which mail he is reading.
    PERSONA_TAG = "persona verification"
    SUMMARY_TAG = "run summary"
    NOTICE_TAG = "the run could not run"
    ANSWER_TAG = "trigger reply"

    # The line that names the run. The subject is the same for every mail
    # of a run, so the name is what tells the operator which run a mail
    # belongs to — without it, two runs of the same day look alike in the
    # mailbox.
    RUN_LABEL_LINE = "Run: {label}\n"

    # The header that marks a mail as one of OURS. The watcher of the
    # mailbox skips the mails that carry it: a reply of the server is in
    # the same thread as the trigger, and the words of the operator in
    # the body of a reply of the server must never be read as a command.
    OWN_HEADER = "X-Brain-Trigger"
    OWN_VALUE = "server"

    BODY_TEMPLATE = (
        "[{tag}]\n"
        "{run_line}"
        "{intro}\n"
        "\n"
        "Persona verification link (open it in your browser):\n"
        "{link}\n"
        "\n"
        "---\n"
        "{expiry_line}"
        "Logins used today: {logins_used}/{login_limit}\n"
        "The link is only usable for: {link_ttl}s\n"
    )

    # The line about the life left on the session. It is left out when the
    # session does not exist yet: the first persona mail goes out while the
    # login is still waiting for the confirmation, so there is no session
    # to count down — a line that said "Session left: 0s" would tell the
    # operator the session was dead, when in fact it did not exist yet.
    EXPIRY_LINE = "Session left: {expiry}s\n"

    # The opening of the persona mail. The model is not asked for it on a
    # second occasion: there is no second occasion — the link is mailed
    # once, and the next renewal asks the platform for a new link.
    #
    # The model does not WRITE the opening any more, it PICKS one of the
    # paragraphs of `PARAGRAPHS`: a 230M model asked for prose copied the
    # instruction, or wrote half a sentence (measured 2026-12-18: 4 of 6
    # answers repeated the prompt). An id is one token, and every paragraph
    # it can name was written by hand.
    PROMPT = HUMAN

    def __init__(self, transport=None, llm=None, recipient=None, sender=None,
                 in_reply_to=None, references=None, thread_subject=None,
                 run_label=None, chain_callback=None):
        # `transport` is the seam the tests use: an awaitable that takes the
        # message. `llm` is the seam of the prose: a callable that takes the
        # prompt and returns (subject, intro).
        #
        # `in_reply_to` and `references` are the thread of the mail: the
        # mails of a run are REPLIES to the mail that triggered it, so the
        # whole conversation sits in one thread of the mailbox. Without
        # them every persona link and every summary is a mail of its own,
        # and a run that renews its session ten times leaves ten stray
        # mails behind.
        #
        # `thread_subject` is the subject of the mail that triggered the
        # run. Every reply of the run carries the SAME subject — the
        # subject of the trigger with a "Re:" in front — so the mailbox
        # shows one conversation and not a stack of unrelated mails. The
        # kind of the mail (the persona link, the summary) is said in the
        # body, not in the subject.
        #
        # `run_label` is the NAME of the run — the moment it was
        # recognised (`20261207-221503`). Every mail of the run carries it
        # in the body, so the operator can tell which run a mail is about
        # without reading the log.
        #
        # `chain_callback` receives the `Message-ID` of every mail sent, so
        # the run can record its own ids in the thread file. A reply to one
        # of those mails is then still recognised as part of the thread.
        self.transport = transport
        self.llm = llm
        self.recipient = recipient
        self.sender = sender
        self.in_reply_to = in_reply_to
        self.references = references
        self.thread_subject = thread_subject
        self.run_label = run_label
        self.chain_callback = chain_callback
        self._model = None
        self._model_base = None
        self._model_schema = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        # The lock that keeps two senders from starting two event loops.
        self._start_lock = threading.Lock()

    # -- the loop of the mailer ------------------------------------------------

    def start(self):
        """Start the thread that owns the event loop of the mailer.

        The lock matters: several senders may call this at the same
        moment, and a loop created twice would leave a thread behind that
        nobody stops.
        """
        with self._start_lock:
            if self._loop is not None:
                return
            ready = threading.Event()
            holder = {}

            def serve():
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                holder["loop"] = loop
                ready.set()
                loop.run_forever()
                loop.close()

            thread = threading.Thread(target=serve, daemon=True, name="MailerLoop")
            thread.start()
            ready.wait(timeout=5)
            self._thread = thread
            self._loop = holder["loop"]

    def stop(self):
        """Stop the loop of the mailer and join its thread."""
        with self._start_lock:
            loop, thread = self._loop, self._thread
            self._loop = None
            self._thread = None
        if loop is None:
            return
        loop.call_soon_threadsafe(loop.stop)
        if thread is not None:
            thread.join(timeout=5)

    # -- the prose -------------------------------------------------------------

    def _model_draft(self, prompt):
        """Ask the local model to pick the opening paragraph (structured output).

        The model only ever returns the id of one paragraph of `PARAGRAPHS`:
        a field of an enum cannot carry a link, a number or a sentence that
        was not written by hand. The id is resolved here, so the caller gets
        the same string it got from a draft before.
        """
        if self._model is None:
            ids = tuple(CHOICES)
            choice_type: Any = _literal_of(ids)
            fields: dict[str, Any] = {"choice": (choice_type, ...)}
            self._model_schema = create_model("IntroChoice", **fields)
            self._model_base = local_llm(temperature=self.MAIL_TEMPERATURE)
            self._model = (
                self._model_base
                .bind(num_predict=self.MAIL_NUM_PREDICT)
                .with_structured_output(self._model_schema)
            )
        try:
            answer = self._model.invoke([("system", SYSTEM), ("human", prompt)])
        except Exception as error:
            # A GPU failure retries once on the CPU and sticks: the bound
            # chain has no `num_gpu` of its own, so the retry is built from
            # the base client. Any other failure propagates to `_draft`,
            # which falls back to the template as before.
            fallback = cpu_fallback_llm(self._model_base) if is_gpu_failure(error) else None
            if fallback is None:
                raise
            self._model_base = fallback
            self._model = (
                fallback
                .bind(num_predict=self.MAIL_NUM_PREDICT)
                .with_structured_output(self._model_schema)
            )
            answer = self._model.invoke([("system", SYSTEM), ("human", prompt)])
        choice = str(getattr(answer, "choice", ""))
        return CHOICES.get(choice, "")

    def _draft(self, prompt):
        """The intro of the mail: the model's, or the template's."""
        if self.llm is None:
            writer = self._model_draft
        else:
            writer = self.llm
        try:
            intro = writer(prompt)
        except Exception as error:
            # The model is not there, or it answered something that is not a
            # draft. The mail still goes out — with the template. Only the kind
            # of the error is logged: a link or a credential never goes to a log.
            print(f"[notify] mail intro from the template: model failed ({type(error).__name__})")
            return self.INTRO_TEMPLATE
        intro = (intro or "").strip()
        if not self._valid(intro):
            print("[notify] mail intro from the template: the draft was not usable")
            return self.INTRO_TEMPLATE
        return intro

    def _valid(self, intro):
        """Is the draft of the model usable? Fail-closed: no, unless sure."""
        if not intro:
            return False
        if len(intro) > self.INTRO_MAX or "```" in intro:
            return False
        return True

    async def _draft_async(self, prompt):
        # The model is called in a thread of its own, and it is a daemon
        # thread: a model that hangs must not keep the process alive at
        # exit. The timeout falls back to the template and the thread is
        # left to finish on its own.
        loop = asyncio.get_running_loop()
        future = loop.create_future()

        def run():
            # `_draft` never raises: it falls back to the template itself.
            result = self._draft(prompt)
            if not future.done():
                loop.call_soon_threadsafe(future.set_result, result)

        threading.Thread(target=run, daemon=True, name="MailerLLM").start()
        try:
            return await asyncio.wait_for(future, timeout=self.LLM_TIMEOUT)
        except Exception:
            return self.INTRO_TEMPLATE

    # -- the mails -------------------------------------------------------------

    def _reply_subject(self, subject):
        """The subject of a reply: the subject of the trigger, with "Re:".

        Every mail of a run carries the SAME subject — the subject of the
        mail that triggered it, with a "Re:" in front. That is what makes
        the mailbox show ONE conversation: a run whose persona link, whose
        notice and whose summary had three different subjects would be
        three threads, and the operator would read them as three
        unrelated mails.

        The kind of the mail is said in the body, not in the subject: the
        subject is the identity of the conversation, and it must not
        change from one mail of the run to the next.

        The label of a run is part of the subject (`[BRAIN <label>]`):
        two runs of the same day would share one conversation without it.
        A `[BRAIN <label>]` already in the subject is dropped before the
        new one is added, so answers in an old thread never inherit the
        label of the run that is going.

        A run that was not started by a mail (POST /run) has no thread:
        its mails go out with their own subject, as before.
        """
        if not self.in_reply_to:
            return subject
        from Functions.notify.mail_thread import _strip_label

        # A subject that arrives folded (a long one is split over several
        # lines by the sending server) carries a newline, and a header
        # value with a newline in it is refused by `EmailMessage` — the
        # reply of the server would die instead of going out (measured on
        # the mailbox, 2026-11-17). Folding is whitespace, so the lines
        # are joined with a single space.
        base = _strip_label(" ".join((self.thread_subject or subject).split()))
        # The subject of a reply is the subject of the mail it answers,
        # with "Re:" in front. The subject of that mail may carry a
        # "Re:" of its own ("Re: BRAIN RUN" is the answer of the operator
        # to the trigger): the prefix is taken away, or the answer would
        # be titled "Re: Re: BRAIN RUN".
        while True:
            lowered = base.lower()
            for prefix in ("re:", "fwd:", "fw:"):
                if lowered.startswith(prefix):
                    base = base[len(prefix):].strip()
                    break
            else:
                # The label of the run goes into the subject: the mails of a
                # run have no `References` of their own (the config mail
                # starts a conversation), so Gmail falls back to the subject
                # to group them, and two runs of the same day with the same
                # "BRAIN RUN" would land in ONE conversation. The label is
                # the one thing that differs between two runs.
                named = f"[BRAIN {self.run_label}] {base}" if self.run_label else base
                return f"Re: {named}"

    def _run_line(self):
        """The line that names the run, or nothing.

        A run that was started over HTTP has no name: there is no mail to
        name it after. The line is left out then — a line with an empty
        name would only be noise.
        """
        if not self.run_label:
            return ""
        return self.RUN_LABEL_LINE.format(label=self.run_label)

    def send_persona(self, link, stats=None):
        """Mail the persona link. True when the server took the mail.

        The subject of the mail is NOT the one the model writes: the model
        writes the opening paragraph only. A subject that changes from one
        mail of the run to the next splits the conversation into pieces.
        """
        stats = stats or {}
        intro = self._run(self._draft_async(self.PROMPT))
        body = self.BODY_TEMPLATE.format(
            tag=self.PERSONA_TAG,
            run_line=self._run_line(),
            intro=intro,
            link=link,
            expiry_line=self._expiry_line(stats),
            logins_used=stats.get("logins_used", 0),
            login_limit=stats.get("login_limit", 0),
            link_ttl=const.PERSONA_TIMEOUT_SECONDS,
        )
        return self._send(self._reply_subject(self.SUBJECT_TEMPLATE), body)

    def _expiry_line(self, stats):
        """The line about the life left on the session, or nothing.

        The session of the run does not exist yet while the FIRST persona
        mail goes out: the login is still waiting for the confirmation of
        the persona. A line that said "Session left: 0s" would be read as
        "the session is dead", so the line is left out instead.

        `has_session` says whether there is a session to count down. A
        caller that does not say (an old caller, a test) is taken at its
        word: a countdown of zero means there is no session.
        """
        has_session = stats.get("has_session")
        if has_session is None:
            has_session = stats.get("expiry", 0) > 0
        if not has_session:
            return ""
        return self.EXPIRY_LINE.format(expiry=stats.get("expiry", 0))

    def send_summary(self, lines, attachments=None):
        """Mail the summary of the run. It carries no persona link.

        `attachments` is a list of (filename, text) pairs: the CSVs of the
        run. A single pair is accepted too, so a caller that has one file
        does not have to wrap it in a list.
        """
        body = self._body(self.SUMMARY_TAG, lines)
        if attachments is None:
            attachments = []
        elif isinstance(attachments, tuple):
            attachments = [attachments]
        return self._send(self._reply_subject(self.SUMMARY_SUBJECT), body,
                          attachments=attachments)

    def send_notice(self, lines):
        """Mail a notice about the run: it could not start, or it stopped.

        The notice carries no attachment: the run produced no alpha, so
        there is no CSV to send. It is a reply of the same conversation as
        the persona link and the summary, so the operator reads one thread
        and not three stray mails.
        """
        return self._send(self._reply_subject(self.NOTICE_SUBJECT),
                          self._body(self.NOTICE_TAG, lines))

    def send_answer(self, lines, attachments=None):
        """Mail the answer of the server to the mail that triggered it.

        The server answers in the thread of the trigger: a mail that
        could not start a run, a run that is already going, the order to
        stop. The operator asked a question by mail, so the answer goes
        back by mail — in the same conversation, or it is a mail he has
        to find among the others.

        `attachments` is a list of (filename, text) pairs (or one pair):
        the snapshot a "report" ask carries back.
        """
        if attachments is None:
            attachments = []
        elif isinstance(attachments, tuple):
            attachments = [attachments]
        return self._send(self._reply_subject(self.ANSWER_SUBJECT),
                          self._body(self.ANSWER_TAG, lines),
                          attachments=attachments)

    def _body(self, tag, lines):
        """The body of a mail of the run: the tag, the name of the run, the lines.

        The tag says which kind of mail this is and the name says which
        run it belongs to — the subject is the same for every mail of a
        run, so the body is the only place left to tell them apart.
        """
        parts = [f"[{tag}]"]
        label = self._run_line().rstrip("\n")
        if label:
            parts.append(label)
        return "\n".join([*parts, *lines])

    def _send(self, subject, body, attachments=None):
        """Hand one message to the mail server. It never raises."""
        message = EmailMessage()
        message["From"] = self.sender or "brain-alpha-api@localhost"
        message["To"] = self.recipient or ""
        message["Subject"] = subject
        # `Date` is a mandatory header of a mail that goes through SMTP
        # (RFC 5322 §3.6.1) and `EmailMessage` does not add one. Without
        # it the receiving server stamps the mail with the time of ITS
        # own clock, so a reply sent at 00:03 in Asia/Ho_Chi_Minh arrived
        # dated 09:03 -0800 and landed on the previous day in the
        # mailbox of the operator (measured 2026-11-17). The offset of the
        # header is the time zone of the project, so the mailbox sorts
        # the mail of the run next to the mail that triggered it.
        # Every mail of the run gets its own `Message-ID`. Without one the
        # operator's mail client cannot answer the persona link or the
        # summary as a real reply, and the watcher cannot recognise the
        # chain of that answer.
        message_id = f"<brain-{uuid.uuid4().hex}@brain-alpha>"
        message["Message-ID"] = message_id
        message["Date"] = format_datetime(datetime.now(const.TZ))
        # The mail is marked as ours: the watcher of the mailbox must
        # never read our own reply as a command of the operator.
        message[self.OWN_HEADER] = self.OWN_VALUE
        if self.in_reply_to:
            # The reply carries the thread: `In-Reply-To` names the mail it
            # answers, `References` the whole chain. A mail client groups
            # them into one conversation because of these two headers.
            # The root of the conversation is kept first in `References`, so
            # a reply to any mail of the run still carries it.
            message["In-Reply-To"] = self.in_reply_to
            message["References"] = (
                f"{self.references} {self.in_reply_to}" if self.references
                else self.in_reply_to
            )
        message.set_content(body)
        for filename, text in (attachments or []):
            message.add_attachment(
                text.encode("utf-8"), maintype="text", subtype="csv", filename=filename
            )
        try:
            self._run(self._deliver(message))
        except Exception as error:
            # The mail server is down or the message was refused: the run
            # goes on without the mail, but the failure is not silent.
            print(f"[notify] mail not sent: {error}")
            return False
        if self.chain_callback is not None:
            self.chain_callback(message_id)
        return True

    async def _deliver(self, message):
        if self.transport is not None:
            await self.transport(message)
            return
        from dotenv import load_dotenv
        load_dotenv()
        port = int(os.environ["SMTP_PORT"])
        # Port 465 is implicit TLS (SSL from the first byte); 587 is STARTTLS.
        use_tls = port == 465
        start_tls = None if use_tls else True
        await aiosmtplib.send(
            message,
            hostname=os.environ["SMTP_HOST"],
            port=port,
            use_tls=use_tls,
            start_tls=start_tls,
            username=os.environ["SMTP_USER"],
            password=os.environ["SMTP_PASSWORD"],
            timeout=30,
        )

    def _run(self, coro):
        """Run a coroutine on the loop of the mailer and wait for its result.

        When the wait is over the coroutine is CANCELLED: `result(timeout)`
        only stops waiting, it leaves the SMTP session running on the loop.
        A retry that starts while the old session still holds the
        connection would queue behind it and time out for the same reason.
        """
        self.start()
        assert self._loop is not None
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            return future.result(timeout=self.SEND_TIMEOUT)
        except TimeoutError:
            future.cancel()
            raise
