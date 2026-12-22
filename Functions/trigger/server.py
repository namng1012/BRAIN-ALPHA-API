"""The server that waits until something asks for a run.

Three routes and one run at a time. The token that authorises a trigger
is read from the ENVIRONMENT, never from `.env`: a `.env` on the machine
must not be able to open the server to the internet, exactly like
`BRAIN_NOTIFY` is not read from `.env`.

When the token is not set the server refuses every trigger: a server that
is open to anybody spends a login of the day and 3 simulation slots of the
platform on every call.
"""

import os
import threading

from Functions.notify.mail_thread import clear_mail_thread
from Functions.trigger.process import RunTrigger

# The token that authorises a run. It is read from the ENVIRONMENT, never
# from `.env`: a `.env` on the machine must not be able to open the server
# to the internet, exactly like `BRAIN_NOTIFY` is not read from `.env`.
TRIGGER_TOKEN_ENV = "BRAIN_TRIGGER_TOKEN"

# The port the server listens on. The scripts that probe `/health`
# (`scripts/start_server.sh`, `scripts/lib/server_ready.sh`) read the same
# variable with the same default, so the server and the probe always agree.
SERVER_PORT_ENV = "BRAIN_SERVER_PORT"
DEFAULT_SERVER_PORT = "9000"


class TriggerServer:
    """The app of the server: three routes and one run at a time.

    `trigger` is the seam the tests use: the caller passes the object it
    wants, so replacing it in the caller is enough.
    """

    def __init__(self, trigger=None):
        self.trigger = trigger if trigger is not None else RunTrigger()

    @staticmethod
    def authorised(header_value):
        """Is the request allowed to start a run?

        The token is compared in constant time (`hmac.compare_digest`) so the
        answer does not depend on how many characters matched: a byte-by-byte
        comparison leaks the token to whoever times the requests.
        """
        import hmac

        expected = os.environ.get(TRIGGER_TOKEN_ENV)
        if not expected:
            # No token configured: the server is closed. A server that is open
            # to anybody spends the login budget of the platform on every call.
            return False
        if not header_value:
            return False
        presented = header_value.strip()
        if presented.lower().startswith("bearer "):
            presented = presented[7:]
        return hmac.compare_digest(presented, expected)

    def build_app(self):
        """The app of the server: three routes and one run at a time."""
        from fastapi import FastAPI, Header, HTTPException

        trigger = self.trigger
        app = FastAPI(title="BRAIN run trigger")

        @app.get("/health")
        async def health():
            status = trigger.status()
            return {"ok": True, "running": status["state"] == "running", **status}

        @app.post("/run")
        async def run(authorization: str = Header(default=None)):
            if not self.authorised(authorization):
                raise HTTPException(status_code=401, detail="bad or missing token")
            # A run started from HTTP has no mail to reply to: the thread of
            # the last conversation is forgotten, or the mails of this run
            # would land in the thread of the previous one.
            clear_mail_thread()
            started = trigger.start()
            status = trigger.status()
            return {"started": started, "running": status["state"] == "running",
                    "state": status["state"], "pid": status["pid"]}

        @app.post("/stop")
        async def stop(authorization: str = Header(default=None)):
            if not self.authorised(authorization):
                raise HTTPException(status_code=401, detail="bad or missing token")
            stopped = trigger.stop()
            return {"stopped": stopped, **trigger.status()}

        return app

    def serve(self, host="127.0.0.1", port=None, mail=False):
        """Run the server until it is stopped.

        The default host is the loopback: the server is local, and the
        trigger reaches it by mail. The port is `BRAIN_SERVER_PORT` when it
        is set, `DEFAULT_SERVER_PORT` (9000) otherwise: the scripts that
        probe `/health` read the same variable, so the two cannot disagree
        about where to look.
        """
        import uvicorn

        from Functions.trigger.mail_trigger import MailTrigger

        if port is None:
            port = int(os.environ.get(SERVER_PORT_ENV, DEFAULT_SERVER_PORT))

        if mail:
            # The watcher of the mailbox is a daemon thread: the server stops
            # when it stops, and the mailbox is watched as long as it lives.
            watcher = MailTrigger(trigger=self.trigger)
            thread = threading.Thread(target=watcher.run_forever, daemon=True)
            thread.start()
        uvicorn.run(self.build_app(), host=host, port=port)
