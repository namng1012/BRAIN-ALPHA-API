"""A fake SMTP server that records the messages it receives.

The mailer of the run speaks SMTP with TLS on port 465 (implicit) or
STARTTLS on port 587. A test does not want a certificate authority, so
the server speaks plain SMTP on a port of its own and offers STARTTLS
with a self-signed certificate — the client is told to trust it with
`SSL_CERT_FILE`.

The conversation is recorded as well as the messages: when a test fails
because the mail did not arrive, the conversation says where the
conversation went wrong.

It is deliberately small: what the tests need is the content of the
mails, not a full SMTP implementation.
"""

import email
import email.header
import email.message
import socket
import ssl
import threading
import time
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CERT_PATH = FIXTURES / "fake_smtp_cert.pem"
KEY_PATH = FIXTURES / "fake_smtp_key.pem"


class FakeSmtpServer:
    """An SMTP server on the loopback interface that records the mails."""

    def __init__(self):
        self.messages = []
        self.conversation = []
        self._lock = threading.Lock()
        self._server: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._has_cert = CERT_PATH.exists() and KEY_PATH.exists()

    def start(self):
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(5)
        self._thread = threading.Thread(target=self._serve, daemon=True,
                                        name="FakeSmtpServer")
        self._thread.start()
        return self

    def stop(self):
        if self._server is not None:
            self._server.close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    @property
    def port(self):
        assert self._server is not None
        return self._server.getsockname()[1]

    def _serve(self):
        assert self._server is not None
        while True:
            try:
                connection, _ = self._server.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(connection,),
                             daemon=True).start()

    def _log(self, line):
        with self._lock:
            self.conversation.append(line)

    def _handle(self, connection):
        try:
            connection.settimeout(30)
            buffer = b""
            self._reply(connection, "220 fake.smtp ESMTP")
            in_data = False
            data_lines = []
            while True:
                raw = connection.recv(4096)
                if not raw:
                    return
                buffer += raw
                while b"\r\n" in buffer:
                    line_bytes, buffer = buffer.split(b"\r\n", 1)
                    line = line_bytes.decode("utf-8", errors="replace")
                    self._log("C: " + line)
                    if in_data:
                        if line == ".":
                            in_data = False
                            with self._lock:
                                self.messages.append("\n".join(data_lines))
                            data_lines = []
                            self._reply(connection, "250 OK")
                        else:
                            # A dot at the start of a line is doubled by
                            # the client: it has to be un-doubled.
                            data_lines.append(line[1:] if line.startswith("..")
                                              else line)
                        continue
                    upper = line.strip().upper()
                    if upper.startswith(("EHLO", "HELO")):
                        self._reply(connection, "250-fake.smtp")
                        if self._has_cert:
                            self._reply(connection, "250-STARTTLS")
                        self._reply(connection, "250-AUTH PLAIN")
                        self._reply(connection, "250 SIZE 10000000")
                    elif upper == "STARTTLS":
                        self._reply(connection, "220 Ready to start TLS")
                        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                        context.load_cert_chain(CERT_PATH, KEY_PATH)
                        connection = context.wrap_socket(connection, server_side=True)
                        buffer = b""
                    elif upper.startswith("AUTH"):
                        self._reply(connection, "235 Authentication successful")
                    elif upper.startswith(("MAIL FROM", "RCPT TO")):
                        self._reply(connection, "250 OK")
                    elif upper.startswith("DATA"):
                        in_data = True
                        self._reply(connection,
                                    "354 End data with <CR><LF>.<CR><LF>")
                    elif upper.startswith("QUIT"):
                        self._reply(connection, "221 Bye")
                        return
                    elif upper.startswith(("RSET", "NOOP")):
                        self._reply(connection, "250 OK")
                    else:
                        self._reply(connection, "250 OK")
        except OSError as error:
            self._log("X: " + repr(error))
            return
        finally:
            try:
                connection.close()
            except OSError:
                pass

    @staticmethod
    def _reply(connection, text):
        connection.sendall((text + "\r\n").encode("utf-8"))

    def wait_for(self, count, timeout=30):
        """Wait until `count` messages have arrived. True when they did."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if len(self.messages) >= count:
                    return True
            time.sleep(0.05)
        with self._lock:
            return len(self.messages) >= count

    def subjects(self):
        """The subject of every message that arrived, decoded.

        The subject of a mail with a non-ASCII text is encoded (RFC 2047),
        so the raw header is unreadable — it is decoded here.
        """
        found = []
        for message in self.messages:
            for line in message.split("\n"):
                if line.lower().startswith("subject:"):
                    raw = line.split(":", 1)[1].strip()
                    parts = email.header.decode_header(raw)
                    found.append("".join(
                        part.decode(charset or "utf-8", errors="replace")
                        if isinstance(part, bytes) else part
                        for part, charset in parts
                    ))
                    break
        return found

    def parsed(self):
        """Every message that arrived, as an `email.message.Message`."""
        return [email.message_from_string(message) for message in self.messages]

    def bodies(self):
        """The text part of every message that arrived, decoded.

        A message with an attachment is multipart: the text is the first
        part, and the attachment is not a text.
        """
        found = []
        for message in self.parsed():
            raw_payload = message.get_payload(decode=True)
            payload: bytes | None = raw_payload if isinstance(raw_payload, bytes) else None
            if payload is None:
                parts = message.get_payload()
                if isinstance(parts, list) and parts:
                    first = parts[0]
                    if isinstance(first, email.message.Message):
                        first_payload = first.get_payload(decode=True)
                        if isinstance(first_payload, bytes):
                            payload = first_payload
            if payload is None:
                found.append("")
                continue
            found.append(payload.decode(
                message.get_content_charset() or "utf-8", errors="replace"))
        return found

    def attachments(self):
        """The file names of the attachments of every message that arrived."""
        found = []
        for message in self.parsed():
            names = [part.get_filename() for part in message.walk()
                     if part.get_filename()]
            found.append(names)
        return found
