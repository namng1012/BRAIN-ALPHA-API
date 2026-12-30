"""A fake BRAIN platform that plays the persona flow, offline.

The real platform answers `POST /authentication` with 401 and the header
`WWW-Authenticate: persona` when it wants a biometric confirmation, and it
answers the inquiry with 201 once the browser has confirmed. The run waits
for that 201, up to PERSONA_TIMEOUT_SECONDS.

This server reproduces exactly that exchange, on 127.0.0.1, so the notify
feature can be exercised end to end without touching the network:

- `POST /authentication` — 401 + `WWW-Authenticate: persona` + a `Location`
  that is unique for every attempt (the real platform gives a new inquiry
  every time, and the run dedupes the links it has already sent).
- `POST /persona/inquiry/<id>` — 201 when the test has approved the
  confirmation, 401 while it has not.
- `GET /authentication` — the time left on the token, which is what the
  watchdog reads (read-only: it costs no login).

The approval is an event the test sets, so the "human clicking the link"
happens at a moment the test chooses — after the watcher has had the time
to notice the link file.
"""

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


class FakePersonaPlatform:
    """The fake platform: a server on 127.0.0.1 and the switches of the test."""

    def __init__(self, expiry=3600, require_persona=True, inquiry_timeout=2.0):
        self.expiry = expiry
        # When False, POST /authentication answers 200 straight away: a login
        # without a persona, for the tests that do not care about one.
        self.require_persona = require_persona
        # How long the inquiry waits for the approval before answering 401.
        self.inquiry_timeout = inquiry_timeout
        # The test sets it to play the part of the person clicking the link.
        self.approve = threading.Event()
        # The counters the tests read.
        self.auth_calls = 0
        self.inquiry_calls = 0
        self.get_auth_calls = 0
        # The tokens the platform considers alive.
        self.valid_tokens = set()
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    # -- the lifecycle ---------------------------------------------------------

    def start(self):
        """Start the server on a free port of the loopback interface."""
        platform = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):
                # The test output stays readable.
                pass

            def _cookie_token(self):
                raw = self.headers.get("Cookie") or ""
                for part in raw.split(";"):
                    name, _, value = part.strip().partition("=")
                    if name == "t":
                        return value
                return None

            def _reply(self, status, body=None, headers=None):
                payload = b"" if body is None else json.dumps(body).encode("utf-8")
                self.send_response(status)
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                if payload:
                    self.wfile.write(payload)

            def do_POST(self):
                path = urlparse(self.path).path
                if path == "/authentication":
                    platform._on_authentication(self)
                elif path.startswith("/persona/inquiry"):
                    platform._on_inquiry(self)
                else:
                    self._reply(404, {"error": "not found"})

            def do_GET(self):
                path = urlparse(self.path).path
                if path == "/authentication":
                    platform._on_check(self)
                else:
                    self._reply(404, {"error": "not found"})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever, daemon=True, name="FakePersonaPlatform"
        )
        self._thread.start()
        return self

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    @property
    def base_url(self):
        assert self._server is not None
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    # -- the endpoints ---------------------------------------------------------

    def _on_authentication(self, handler):
        with self._lock:
            self.auth_calls += 1
        token = handler._cookie_token()
        if token is not None and token in self.valid_tokens:
            handler._reply(200, {"token": {"expiry": self.expiry}})
            return
        if not self.require_persona:
            new_token = self._new_token()
            handler._reply(200, {"token": {"expiry": self.expiry}},
                           {"Set-Cookie": f"t={new_token}; Path=/"})
            return
        # The persona is wanted: the client is sent to a fresh inquiry.
        inquiry = f"/persona/inquiry/{uuid.uuid4().hex}"
        handler._reply(
            401, {"error": "persona required"},
            {"WWW-Authenticate": "persona", "Location": inquiry},
        )

    def _on_inquiry(self, handler):
        with self._lock:
            self.inquiry_calls += 1
        if not self.approve.wait(timeout=self.inquiry_timeout):
            handler._reply(401, {"error": "not verified yet"})
            return
        new_token = self._new_token()
        handler._reply(201, {"status": "verified"},
                       {"Set-Cookie": f"t={new_token}; Path=/"})

    def _on_check(self, handler):
        with self._lock:
            self.get_auth_calls += 1
        token = handler._cookie_token()
        if token is not None and token in self.valid_tokens:
            handler._reply(200, {"token": {"expiry": self.expiry}})
            return
        handler._reply(401, {"error": "not logged in"})

    def _new_token(self):
        token = uuid.uuid4().hex
        with self._lock:
            self.valid_tokens.add(token)
        return token

    # -- the switches of the test ----------------------------------------------

    def invalidate(self):
        """Kill the session: every token stops being accepted."""
        with self._lock:
            self.valid_tokens.clear()
