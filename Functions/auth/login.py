import json
import os
import time
from http.cookiejar import CookieJar
from pathlib import Path
from typing import cast
from urllib.parse import urljoin

import requests
from dotenv import load_dotenv

from Functions import constants as const


class BrainLogin:
    """Authentication against the WorldQuant BRAIN platform.

    The JWT is issued as the session cookie "t" on successful authentication.
    """

    def __init__(
        self,
        base_url: str = const.BRAIN_API_URL,
        state_dir: Path | None = None,
    ):
        self.base_url = base_url
        # Runtime state (session cache, persona URL) lives in one folder so
        # nothing is scattered across the project root.
        self.state_dir = state_dir or const.STATE_DIR
        self.session_cache_path = self.state_dir / "session.json"
        # The persona inquiry URL is written here as well as printed, so a run
        # that is detached from any terminal (nohup, systemd, cron) still
        # exposes the link.
        self.persona_url_path = self.state_dir / "persona_url.txt"
        # The inquiry that is waiting for a confirmation RIGHT NOW: the URL
        # while the browser has not confirmed it yet, and an empty string
        # once the inquiry is over (confirmed, timed out, or refused).
        #
        # It is the one thing about the inquiry that no file on disk can
        # say: the file is deleted on success, but the WATCHER needs to know
        # that the link is still waiting for a click, so that it stops
        # reminding about a link that was already confirmed.
        self.pending_inquiry = ""
        # True when THIS login asked the platform for a persona inquiry,
        # whatever became of it. `pending_inquiry` says the inquiry is
        # still open; this says an inquiry was opened at all — the only
        # thing that separates "the operator was asked and did not click"
        # from "the credentials were refused", because both leave no file
        # and no pending inquiry behind.
        self.persona_asked = False

    def credentials(self) -> tuple[str, str]:
        """Read [email, password] from the BRAIN_CREDENTIALS entry of .env."""
        load_dotenv()
        email, password = json.loads(os.environ["BRAIN_CREDENTIALS"])
        return email, password

    def check_login(self, s: requests.Session) -> int:
        """Return the seconds left on the session, or 0 when not logged in.

        Mirrors ace_lib.check_session_timeout: GET /authentication answers
        with {"token": {"expiry": ...}} for a live session and 204 with an
        empty body for a dead one. Measured on the platform (2026-11-13):
        the 204 is the answer of an expired token, not of a live one — so
        0 here means "the session is over", and the caller has to log in
        again. The expiry is read off the JWT the platform gave us, so it
        is the platform's own number and not a local estimate.

        The read has a TIMEOUT. It is a read-only call, and the renewal
        makes one every SESSION_RENEW_POLL_SECONDS to learn how much
        life the token has left: a platform that answers slowly would block
        the renewal thread for ever, and a renewal that is blocked renews
        nothing and mails nothing — the run would lose its session without
        a word.
        """
        try:
            expiry = s.get(self.base_url + "/authentication",
                           timeout=const.SESSION_CHECK_TIMEOUT_SECONDS
                           ).json()["token"]["expiry"]
        except Exception:
            return 0
        return int(expiry)

    def save_session(self, s: requests.Session) -> None:
        """Persist the session cookies so the next run can skip the login call."""
        self.state_dir.mkdir(exist_ok=True)
        self.session_cache_path.write_text(
            json.dumps(
                [
                    {"name": c.name, "value": c.value, "domain": c.domain, "path": c.path}
                    for c in cast(CookieJar, s.cookies)
                ]
            )
        )

    def load_session(self) -> requests.Session | None:
        """Rebuild a session from the cached cookies, or None if nothing is cached."""
        if not self.session_cache_path.exists():
            return None
        s = requests.Session()
        s.auth = self.credentials()
        for c in json.loads(self.session_cache_path.read_text()):
            s.cookies.set(c["name"], c["value"], domain=c["domain"], path=c["path"])
        return s

    def start_session(self, email: str, password: str) -> requests.Session | None:
        """Authenticate against /authentication, following the persona biometric flow."""
        s = requests.Session()
        s.auth = (email, password)
        # The flag says "an inquiry was opened for THIS attempt". It is
        # reset here, so it never speaks about an older attempt.
        self.persona_asked = False
        r = s.post(self.base_url + "/authentication",
                   timeout=const.SESSION_CHECK_TIMEOUT_SECONDS)

        if r.status_code == requests.status_codes.codes.unauthorized:
            if r.headers.get("WWW-Authenticate") == "persona":
                inquiry_url = urljoin(r.url, r.headers["Location"])
                self.state_dir.mkdir(exist_ok=True)
                # The inquiry is now waiting for a click. It stops waiting
                # when the poll below ends, whichever way it ends. It is
                # set BEFORE the file is written, so a watcher that sees
                # the file also sees that the link is waiting.
                self.pending_inquiry = inquiry_url
                self.persona_asked = True
                self.persona_url_path.write_text(inquiry_url + "\n")
                print(
                    "Complete biometrics authentication in the browser: \n"
                    + inquiry_url
                    + "\nWaiting for verification...\n"
                    f"(also saved to {self.persona_url_path})\n",
                    flush=True,
                )
                deadline = time.monotonic() + const.PERSONA_TIMEOUT_SECONDS
                while True:
                    # The poll is bounded by the time that is LEFT, not by a
                    # fixed timeout: a platform that stops answering must not
                    # hold this call past the deadline, or the loop below
                    # would never notice that the link is dead.
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    try:
                        verified = s.post(inquiry_url, timeout=remaining).status_code == 201
                    except requests.exceptions.RequestException:
                        # The platform did not answer. The persona is simply
                        # not confirmed YET: the link is still alive, and the
                        # deadline below is what ends the wait.
                        verified = False
                    if verified:
                        # The inquiry is over: the persona is confirmed, so
                        # nobody has to click the link any more.
                        self.pending_inquiry = ""
                        return s
                    time.sleep(const.PERSONA_POLL_INTERVAL_SECONDS)
                # The inquiry is over: it timed out, so nobody is going to
                # click this link.
                self.pending_inquiry = ""
                print(
                    "\nBiometrics authentication timed out after "
                    f"{const.PERSONA_TIMEOUT_SECONDS}s\n"
                )
                # The link is dead: the inquiry is over. The file is
                # deleted, or the next run's watcher reads it and mails
                # a link that cannot be opened — a link that would be
                # spent for nothing and would look like a second
                # persona request to the operator.
                self.persona_url_path.unlink(missing_ok=True)
                return None
            else:
                print("\nIncorrect email or password\n")
                self.persona_url_path.unlink(missing_ok=True)
                return None

        return s

    def get_session(self) -> requests.Session | None:
        """Return a live session, reusing the cached JWT whenever it is still valid.

        Only a missing, expired or nearly expired session triggers a fresh login
        against /authentication, which is what the platform rate-limits.
        """
        s = self.load_session()
        if s is not None:
            expiry = self.check_login(s)
            if expiry > const.RELOGIN_THRESHOLD_SECONDS:
                print(f"Reusing cached session, valid for {expiry}s")
                self.persona_url_path.unlink(missing_ok=True)
                return s

        email, password = self.credentials()
        s = self.start_session(email, password)
        if s is None:
            return None
        self.save_session(s)
        self.persona_url_path.unlink(missing_ok=True)
        return s
