"""The mail of the run: the persona link and the summary."""

import asyncio
import os
import threading
from email.message import EmailMessage

import aiosmtplib
from pydantic import BaseModel

from Functions import constants as const


class _MailDraft(BaseModel):
    """The two parts of the mail the model is allowed to write."""

    subject: str
    intro: str


class Mailer:
    """Sends the persona link and the summary of the run by mail.

    The model writes the subject and the opening paragraph; the link, the
    counters and the file names come from the fixed template, so a model
    that invents something cannot put a wrong link in the mail. What the
    model writes is checked before it is used (fail-closed): a subject
    that is too long or that carries a link, or an intro that carries a
    code fence, is thrown away and the template is used instead.

    The mail is sent from a thread of its own, with an event loop of its
    own: the SMTP conversation is asynchronous, and a run that spends
    hours in one thread must not have its event loop blocked by a mail.
    """

    SUBJECT_MAX = 120
    INTRO_MAX = 1500
    LLM_TIMEOUT = 10.0
    SEND_TIMEOUT = 60.0

    SUBJECT_TEMPLATE = "[BRAIN] Cần xác minh persona để session còn sống"
    INTRO_TEMPLATE = (
        "Session BRAIN của run này sắp hết hạn. Mở link bên dưới trong "
        "trình duyệt và xác minh persona; run sẽ tiếp tục ngay sau đó."
    )
    SUMMARY_SUBJECT = "[BRAIN] Tổng kết run"

    BODY_TEMPLATE = (
        "{intro}\n"
        "\n"
        "Link xác minh persona (mở trong trình duyệt):\n"
        "{link}\n"
        "\n"
        "---\n"
        "Session còn: {expiry}s\n"
        "Login đã dùng hôm nay: {logins_used}/{login_limit}\n"
        "Link chỉ dùng được trong: {link_ttl}s\n"
    )

    PROMPT = (
        "Bạn viết subject và đoạn mở đầu của một email báo cho người vận "
        "hành của một chương trình nghiên cứu định lượng rằng nền tảng "
        "BRAIN đang chờ một xác nhận trình duyệt (xác minh persona).\n"
        "Trả lời bằng tiếng Việt, văn xuôi, không markdown.\n"
        "subject: một dòng, tối đa {subject_max} ký tự, không chứa đường dẫn.\n"
        "intro: tối đa {intro_max} ký tự, hai hoặc ba câu, nói rằng chương "
        "trình đang chờ xác nhận và sẽ tiếp tục ngay khi có. Không tự bịa "
        "số liệu, tên file hay đường dẫn — những thứ đó do chương trình "
        "tự thêm vào.\n"
    )

    def __init__(self, transport=None, llm=None, recipient=None, sender=None):
        # `transport` is the seam the tests use: an awaitable that takes the
        # message. `llm` is the seam of the prose: a callable that takes the
        # prompt and returns (subject, intro).
        self.transport = transport
        self.llm = llm
        self.recipient = recipient
        self.sender = sender
        self._model = None
        self._loop = None
        self._thread = None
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
        """Ask the local model for a subject and an intro (structured output)."""
        if self._model is None:
            from langchain_ollama import ChatOllama
            self._model = ChatOllama(model="lfm3:latest").with_structured_output(_MailDraft)
        draft = self._model.invoke(prompt)
        return draft.subject, draft.intro

    def _draft(self, prompt):
        """The (subject, intro) of the mail: the model's, or the template's."""
        if self.llm is None:
            writer = self._model_draft
        else:
            writer = self.llm
        try:
            subject, intro = writer(prompt)
        except Exception:
            # The model is not there, or it answered something that is not a
            # draft. The mail still goes out — with the template.
            return self.SUBJECT_TEMPLATE, self.INTRO_TEMPLATE
        subject = (subject or "").strip()
        intro = (intro or "").strip()
        if not self._valid(subject, intro):
            return self.SUBJECT_TEMPLATE, self.INTRO_TEMPLATE
        return subject, intro

    def _valid(self, subject, intro):
        """Is the draft of the model usable? Fail-closed: no, unless sure."""
        if not subject or not intro:
            return False
        if len(subject) > self.SUBJECT_MAX or "http" in subject.lower():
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
            return self.SUBJECT_TEMPLATE, self.INTRO_TEMPLATE

    # -- the mails -------------------------------------------------------------

    def send_persona(self, link, stats=None):
        """Mail the persona link. True when the server took the mail."""
        stats = stats or {}
        subject, intro = self._run(self._draft_async(self.PROMPT.format(
            subject_max=self.SUBJECT_MAX, intro_max=self.INTRO_MAX,
        )))
        body = self.BODY_TEMPLATE.format(
            intro=intro,
            link=link,
            expiry=stats.get("expiry", 0),
            logins_used=stats.get("logins_used", 0),
            login_limit=stats.get("login_limit", 0),
            link_ttl=const.PERSONA_TIMEOUT_SECONDS,
        )
        return self._send(subject, body)

    def send_summary(self, lines, attachments=None):
        """Mail the summary of the run. It carries no persona link.

        `attachments` is a list of (filename, text) pairs: the CSVs of the
        run. A single pair is accepted too, so a caller that has one file
        does not have to wrap it in a list.
        """
        body = "\n".join(lines)
        if attachments is None:
            attachments = []
        elif isinstance(attachments, tuple):
            attachments = [attachments]
        return self._send(self.SUMMARY_SUBJECT, body, attachments=attachments)

    def _send(self, subject, body, attachments=None):
        """Hand one message to the mail server. It never raises."""
        message = EmailMessage()
        message["From"] = self.sender or "brain-alpha-api@localhost"
        message["To"] = self.recipient or ""
        message["Subject"] = subject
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
        """Run a coroutine on the loop of the mailer and wait for its result."""
        self.start()
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(
            timeout=self.SEND_TIMEOUT
        )
