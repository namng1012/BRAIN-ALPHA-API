"""A fake BRAIN platform for the offline smoke tests.

The real platform cannot be reached while the account is rate-limited, but
the submit pipeline has ten decision branches, and each of them is a
scientific decision on its own: which file the alpha lands in, which
`outcome` it gets, whether it consumes quota. An error there is a
classification error, and a classification error corrupts the report
instead of breaking the run.

So this module serves the protocol of BRAIN over HTTP, on localhost:

    POST   /simulations          -> 201 + Location header
    GET    /simulations/{id}     -> 200 + Retry-After + {"status", "alpha"}
    GET    /alphas/{id}          -> 200, the full alpha JSON
    PATCH  /alphas/{id}          -> 200, echoes the description
    GET    /alphas/{id}/check    -> 200, {"is": {"checks": [...]}}
    POST   /alphas/{id}/submit   -> 200 / 201 / 303 / 403 / 429 / 503
    GET    /alphas/{id}/submit   -> the long poll, then the verdict

The behaviour is configured with a `plan` dict, not with code, so a
scenario is one dict literal:

    plan = {
        "simulate": "ok",        # ok | http_500 | no_alpha
                               # | session_401_once | session_401_always
        "check": "pass",         # pass | fail_correlation | fail_ladder
        "submit": "ok",          # ok | quota_403 | policy_403
                               # | permission_403 | throttled_429 | async_201
                               # | redirect_303 | queued_503 | http_500
                               # | never_verdict | no_verification
        "sharpe": 1.8,           # the sharpe the alpha reports
        "retry_after": 0,        # the Retry-After of the simulation poll
    }

A scenario that mixes several outcomes in ONE run cannot be expressed with
the single global modes above, so the plan also accepts:

    "by_index": {3: {"submit": "quota_403"}, ...}
        Per-alpha overrides. The index is the number inside the expression
        of the payload ("add(field_3, b)") — the server reads it when the
        simulation is posted, so the index of an alpha does not depend on
        the order the slots happen to take the queue.
    "by_alpha": {"alpha0007": {...}}
        The same, keyed by the alpha id.
    "all_check_fail": True
        GET /alphas/{id}/check always answers FAIL.
    "all_403_policy": True
        POST /alphas/{id}/submit always answers 403. The names of the FAIL
        checks come from "policy_checks" (a list).
    "session_401_at_poll": 2        (an index, an alpha id, or a list)
        The simulation poll of that alpha answers 401 — ONCE, so the client
        can recover with a re-login and poll again.
    "persona_fail": True
        POST /login answers "Persona verification failed": the re-login of
        a dead session cannot produce a new one.
    "poll_timeout": {2: 0.5}
        The poll timeout of that alpha, in seconds. When the simulation is
        slower than the timeout the server logs a "Timeout" event and
        answers 503 without a Retry-After header.
    "metrics_error": {0: "NaN", 1: "null"}
        A broken metric of that alpha: "NaN" makes its sharpe a NaN,
        "null" makes its turnover None.
    "check": "empty_body"    GET /alphas/{id}/check answers with an EMPTY
        body and a Retry-After before it answers with the real body
        (measured on the real platform). "no_checks" answers with a body
        that carries no check at all.
    "fetch": "rate_limited_429" | "http_500" | "empty_body"
        The measurement of the alpha is refused by the platform: the GET
        of /alphas/{id} is throttled, answers an error, or answers 200
        with an empty body. The client has to wait it out, and an alpha
        that stays unreadable is written down as `measurement_error`.
    "empty_check_calls": 1
        How many empty bodies the check endpoint gives before the real one.
    "check_pending": ["PROD_CORRELATION"]
        The checks the platform has not computed yet: they come out
        PENDING.

Every request is recorded, so a test can assert on it ("PATCH description
was called exactly once", "no alpha was submitted twice").
"""

import json
import re
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class MockBrain:
    """The fake platform: a plan, a request log and the alphas it invented."""

    def __init__(self, plan=None):
        self.plan = dict(plan or {})
        self.requests = []
        self.events = []         # what the platform "experienced" (Timeout, ...)
        self._lock = threading.Lock()
        self._counter = 0
        self._simulations = {}   # simulation id -> alpha id
        self._sim_order = []     # the simulation ids, in the order they were posted
        self._sim_index = {}     # simulation id -> its position in _sim_order
        self._sim_posted_at = {} # simulation id -> when it was posted (monotonic)
        self._sim_done_at = {}   # simulation id -> when it finished (monotonic)
        self._alphas = {}        # alpha id -> the alpha JSON
        self._alpha_index = {}   # alpha id -> the number inside its expression
        self._alpha_error = {}   # alpha id -> the broken metric ("NaN" / "null")
        self._submit_polls = {}  # alpha id -> how many times it was polled
        self._poll_401_done = set()  # the simulations that already answered 401
        self._empty_check_calls = {}  # alpha id -> how many empty check bodies it got
        self._fetch_refusals = {}  # alpha id -> how many times the measurement was refused
        self._server = None
        self._thread = None

    # -- lifecycle ----------------------------------------------------------

    def start(self):
        handler = _make_handler(self)
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)

    @property
    def base_url(self):
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    # -- the record of what happened ---------------------------------------

    def record(self, method, path, body=None):
        with self._lock:
            self.requests.append({"method": method, "path": path, "body": body})

    def count(self, method, path_prefix):
        """How many requests of this method hit a path starting with the prefix."""
        with self._lock:
            return sum(
                1 for r in self.requests
                if r["method"] == method and r["path"].startswith(path_prefix)
            )

    def paths(self, method):
        with self._lock:
            return [r["path"] for r in self.requests if r["method"] == method]

    def log_event(self, event, **fields):
        """Record something the platform "experienced" (a Timeout, a persona)."""
        with self._lock:
            self.events.append({"event": event, **fields})

    def events_of(self, event):
        with self._lock:
            return [e for e in self.events if e["event"] == event]

    def _mark_submitted(self, alpha_id):
        """Turn the alpha's own record into a submitted one.

        The three fields a submitted alpha reads: `status == "ACTIVE"`,
        `dateSubmitted` set and `stage == "OS"`. The client verifies them
        with its own GET /alphas/{id} before it calls a submission a
        success, so the mock has to produce them — otherwise every alpha of
        every test would come out as "accepted but not verified".
        """
        with self._lock:
            alpha = self._alphas.get(alpha_id)
            if alpha is None:
                return
            alpha["status"] = "ACTIVE"
            alpha["stage"] = "OS"
            alpha["dateSubmitted"] = _now()

    # -- the scenario -------------------------------------------------------

    def next_id(self, prefix):
        with self._lock:
            self._counter += 1
            return f"{prefix}{self._counter:04d}"

    @staticmethod
    def _index_of_code(code):
        """The number inside an expression, e.g. "add(field_3, b)" -> 3.

        The index identifies an alpha independently of the order the slots
        take the queue, so a scenario can say "alpha 3 is a policy 403" and
        mean the same alpha whatever the interleaving is.
        """
        match = re.search(r"(\d+)", code or "")
        return int(match.group(1)) if match else None

    def _plan_for(self, alpha_id, index=None, kind=None):
        """The plan of ONE alpha: the global mode, then the per-alpha overrides.

        The overrides are looked up by index and by alpha id, in the order
        "by_index", "by_alpha". `kind` narrows the lookup to one aspect
        ("submit", "check", ...) when the caller only cares about that one.
        """
        plan = {}
        by_index = self.plan.get("by_index") or {}
        by_alpha = self.plan.get("by_alpha") or {}
        overrides = {}
        if index is not None:
            overrides.update(by_index.get(index) or {})
            overrides.update(by_index.get(str(index)) or {})
        if alpha_id is not None:
            overrides.update(by_alpha.get(alpha_id) or {})
        for key, value in overrides.items():
            if kind is None or key == kind:
                plan[key] = value
        return plan

    def _index_of(self, alpha_id):
        """The number inside the expression of this alpha."""
        with self._lock:
            return self._alpha_index.get(alpha_id)

    def _should_401_at_poll(self, alpha_id):
        """Should this alpha's poll answer 401?

        `plan["session_401_at_poll"]` names the alphas whose poll dies:
        an index, an alpha id, or a list of either. It fires ONCE per
        alpha — the client re-logs in and polls the same url again, and the
        second poll has to succeed.
        """
        target = self.plan.get("session_401_at_poll")
        if target is None:
            return False
        targets = target if isinstance(target, (list, tuple, set)) else [target]
        index = self._index_of(alpha_id)
        with self._lock:
            if alpha_id in self._poll_401_done:
                return False
        for item in targets:
            if item == alpha_id:
                return True
            if index is not None and str(item) == str(index):
                return True
        return False

    def _mark_401_done(self, alpha_id):
        with self._lock:
            self._poll_401_done.add(alpha_id)

    def _poll_timeout_for(self, alpha_id):
        """The poll timeout of this alpha, in seconds, or None.

        `plan["poll_timeout"]` maps an alpha index or an alpha id to the
        number of seconds the client waits for the poll.
        """
        timeouts = self.plan.get("poll_timeout") or {}
        index = self._index_of(alpha_id)
        for key in (alpha_id, index, str(index)):
            if key is not None and key in timeouts:
                return float(timeouts[key])
        return None

    def _metric_mode(self, alpha_id, index=None):
        """The broken metric of this alpha: "NaN", "null" or None."""
        errors = self.plan.get("metrics_error") or {}
        with self._lock:
            mode = self._alpha_error.get(alpha_id)
        if mode:
            return mode
        if index is not None:
            return errors.get(index) or errors.get(str(index))
        return None

    @staticmethod
    def _code_of(payload):
        """The FASTEXPR of a simulation payload.

        The platform takes `regular` as the expression ITSELF (a string) —
        see ace_lib.generate_alpha_dict and the payload the production code
        builds. The mock used to read `payload["regular"]["code"]`, which
        breaks on the real shape.
        """
        regular = (payload or {}).get("regular")
        if isinstance(regular, str):
            return regular
        if isinstance(regular, dict):
            return regular.get("code") or ""
        return ""

    def new_alpha(self, payload=None):
        alpha_id = self.next_id("alpha")
        code = self._code_of(payload)
        index = self._index_of_code(code)
        sharpe = self._sharpe_for(payload, index)
        metric_mode = self._metric_mode(alpha_id, index)
        with self._lock:
            self._alpha_index[alpha_id] = index
            if metric_mode:
                self._alpha_error[alpha_id] = metric_mode
        turnover = 0.21
        if metric_mode == "null":
            # The turnover is missing: the platform answered, but the field
            # is None. The client has to notice it cannot compute with it.
            turnover = None
        if metric_mode == "NaN":
            # The sharpe is a NaN: every comparison with it is False, so the
            # client cannot tell "too low" from "not a number".
            sharpe = float("nan")
        self._alphas[alpha_id] = {
            "id": alpha_id,
            "dateCreated": _now(),
            "status": "UNSUBMITTED",
            "is": {
                "pnl": 1234.5,
                "bookSize": 10000000.0,
                "longCount": 120,
                "shortCount": 130,
                "turnover": turnover,
                "returns": 0.08,
                "drawdown": 0.05,
                "margin": 0.02,
                "sharpe": sharpe,
                "fitness": 1.1,
                "startDate": "2020-01-01",
                "checks": [{"name": "LOW_SHARPE", "result": "PASS", "value": sharpe, "limit": 1.25}],
            },
            "regular": {"description": ""},
        }
        return alpha_id

    def _sharpe_for(self, payload, index=None):
        """The sharpe of the alpha that comes out of this payload.

        A `reverse(...)` payload negates the same signal, so its sharpe is
        the opposite sign of the original one. Without that, a reverse alpha
        would come out with the same wrong sign and the queue would keep
        producing reverses forever.

        `plan["sharpe_by_index"]` overrides the sharpe of one alpha: the
        index is the number inside the expression. It is how a scenario
        gives one alpha a different sharpe from the others.
        """
        sharpe = self.plan.get("sharpe", 1.8)
        by_index = self.plan.get("sharpe_by_index") or {}
        if index is not None:
            for key in (index, str(index)):
                if key in by_index:
                    sharpe = by_index[key]
                    break
        code = self._code_of(payload)
        if "reverse" in code:
            return -sharpe
        return sharpe

    def _delay_for(self, sim_id):
        """How long this simulation takes to finish.

        `plan["response_delay"]` maps a simulation id, an alpha id or the
        index of the simulation (as a string) to a delay in seconds. The
        simulation only reports its alpha once that delay has passed, so the
        three slots come back at different times — the way the real platform
        queues them.

        `plan["alpha_delay"]` maps the number inside the expression of an
        alpha to its delay. It comes FIRST because it names the alpha
        itself, while the index of `response_delay` is the ORDER OF THE
        POST — which depends on how the slots interleave, so a scenario
        that says "alpha 2 is slow" has to use `alpha_delay`.
        """
        delays = self.plan.get("response_delay") or {}
        alpha_delays = self.plan.get("alpha_delay") or {}
        with self._lock:
            index = self._sim_index.get(sim_id)
            alpha_id = self._simulations.get(sim_id)
        alpha_index = self._index_of(alpha_id) if alpha_id else None
        if alpha_index is not None:
            for key in (alpha_index, str(alpha_index)):
                if key in alpha_delays:
                    return float(alpha_delays[key])
        keys = [sim_id, alpha_id]
        if index is not None:
            keys.append(str(index))
        for key in keys:
            if key is not None and key in delays:
                return float(delays[key])
        return float(self.plan.get("default_delay", 0))

    def _post_simulation_index(self, sim_id):
        """Remember the position of this simulation in the posting order."""
        with self._lock:
            self._sim_order.append(sim_id)
            self._sim_index[sim_id] = len(self._sim_order) - 1


def _make_handler(mock):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            """Silence the default stderr logging of the http server."""

        # -- helpers ------------------------------------------------------

        def _send(self, status, body=None, headers=None):
            payload = b"" if body is None else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            for key, value in (headers or {}).items():
                self.send_header(key, str(value))
            self.end_headers()
            if payload:
                self.wfile.write(payload)

        def _read_body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return None
            return json.loads(self.rfile.read(length))

        # -- verbs --------------------------------------------------------

        def do_POST(self):
            path = urlparse(self.path).path
            body = self._read_body()
            mock.record("POST", path, body)

            if path == "/simulations":
                self._post_simulation(body)
            elif path in ("/login", "/authentication"):
                self._post_login()
            elif path.startswith("/alphas/") and path.endswith("/submit"):
                self._post_submit(path.split("/")[2])
            else:
                self._send(404, {"detail": "not found"})

        def do_GET(self):
            path = urlparse(self.path).path
            mock.record("GET", path)
            parts = [p for p in path.split("/") if p]

            if len(parts) == 2 and parts[0] == "simulations":
                self._get_simulation(parts[1])
            elif len(parts) == 2 and parts[0] == "alphas":
                self._get_alpha(parts[1])
            elif len(parts) == 3 and parts[0] == "alphas" and parts[2] == "check":
                self._get_check(parts[1])
            elif len(parts) == 3 and parts[0] == "alphas" and parts[2] == "submit":
                self._get_submit(parts[1])
            else:
                self._send(404, {"detail": "not found"})

        def do_DELETE(self):
            path = urlparse(self.path).path
            mock.record("DELETE", path)
            parts = [p for p in path.split("/") if p]
            if len(parts) == 2 and parts[0] == "simulations":
                self._delete_simulation(parts[1])
            else:
                self._send(404, {"detail": "not found"})

        def do_PATCH(self):
            path = urlparse(self.path).path
            body = self._read_body()
            mock.record("PATCH", path, body)
            parts = [p for p in path.split("/") if p]
            if len(parts) == 2 and parts[0] == "alphas":
                alpha = mock._alphas.get(parts[1])
                if alpha is None:
                    self._send(404, {"detail": "not found"})
                    return
                description = (body or {}).get("regular", {}).get("description")
                alpha["regular"]["description"] = description
                self._send(200, {"regular": {"description": description}})
            else:
                self._send(404, {"detail": "not found"})

        # -- endpoints ----------------------------------------------------

        def _post_login(self):
            """The re-login of a dead session.

            `plan["persona_fail"] = True` makes the persona verification
            fail: the platform keeps asking for the biometric confirmation
            and the client never gets a new session. That is the case where
            the whole run has to stop — the platform allows 25 logins a day,
            so the client may not try again.
            """
            if mock.plan.get("persona_fail"):
                mock.log_event("Persona verification failed")
                self._send(401, {"detail": "Persona verification failed"})
                return
            mock.log_event("Login", ok=True)
            self._send(200, {"token": {"expiry": 9999999999}})

        def _post_simulation(self, payload=None):
            mode = mock.plan.get("simulate", "ok")
            if mode == "http_500":
                self._send(500, {"detail": "internal error"})
                return
            if mode == "session_401_always":
                self._send(401, {"detail": "session expired"})
                return
            if mode == "session_401_once":
                if mock.count("POST", "/simulations") == 1:
                    self._send(401, {"detail": "session expired"})
                    return
            alpha_id = mock.new_alpha(payload)
            sim_id = mock.next_id("sim")
            mock._simulations[sim_id] = alpha_id
            mock._sim_posted_at[sim_id] = time.monotonic()
            mock._post_simulation_index(sim_id)
            self._send(201, {"progress": "simulation started"},
                       headers={"Location": f"{mock.base_url}/simulations/{sim_id}"})

        def _get_simulation(self, sim_id):
            mode = mock.plan.get("simulate", "ok")
            retry_after = mock.plan.get("retry_after", 0)
            if mode == "no_alpha":
                self._send(200, {"status": "COMPLETE"}, headers={"Retry-After": retry_after})
                return
            if mode == "stuck":
                # The simulation the platform parks at 10 % and never moves
                # (measured on the real platform 2026-11-17: the answer is
                # HTTP 200 with {"progress": 0.1} and a Retry-After, for as
                # long as the client keeps asking). The alpha it will
                # produce is never produced — the client has to give the
                # slot back on its own.
                with mock._lock:
                    alive = sim_id in mock._simulations
                if not alive:
                    self._send(404, {"detail": "not found"})
                    return
                self._send(200, {"progress": 0.1},
                           headers={"Retry-After": mock.plan.get("stuck_retry_after", 1)})
                return
            alpha_id = mock._simulations.get(sim_id)
            if alpha_id is None:
                self._send(404, {"detail": "not found"})
                return

            # -- the session dies exactly here, once. The client has to
            # re-login and poll the SAME url again: the simulation is
            # already running on the server, posting it again would create
            # a second alpha.
            if mock._should_401_at_poll(alpha_id):
                mock._mark_401_done(alpha_id)
                self._send(401, {"detail": "session expired"})
                return

            # -- the poll timeout of this alpha. When the simulation is
            # slower than the timeout, the server gives up on the request:
            # it answers 503 with no Retry-After, so the client cannot
            # retry on a schedule and has to decide for itself.
            timeout = mock._poll_timeout_for(alpha_id)
            if timeout is not None:
                delay = mock._delay_for(sim_id)
                if delay > timeout:
                    mock.log_event("Timeout", alpha_id=alpha_id, sim_id=sim_id,
                                   delay=delay, timeout=timeout)
                    self._send(503, {"detail": "simulation timeout"})
                    return

            # The simulation takes `delay` seconds to finish: the response is
            # held back until then, so the three slots come back at
            # different times. The delay is measured from the POST, so
            # polling the same simulation again does not add it up.
            delay = mock._delay_for(sim_id)
            posted_at = mock._sim_posted_at.get(sim_id)
            if delay > 0 and posted_at is not None:
                remaining = delay - (time.monotonic() - posted_at)
                if remaining > 0:
                    time.sleep(remaining)
            with mock._lock:
                mock._sim_done_at.setdefault(sim_id, time.monotonic())
            self._send(200, {"status": "COMPLETE", "alpha": alpha_id},
                       headers={"Retry-After": retry_after})

        def _delete_simulation(self, sim_id):
            """Cancel a simulation.

            The real platform answers 200 and the simulation is gone: a GET
            of the same url answers 404 afterwards. The mock does the same,
            so a test can assert both that the cancellation was asked for
            and that the simulation is really off the platform.
            """
            with mock._lock:
                existed = sim_id in mock._simulations
                mock._simulations.pop(sim_id, None)
                mock._sim_posted_at.pop(sim_id, None)
            if not existed:
                self._send(404, {"detail": "not found"})
                return
            self._send(200, {"detail": "simulation cancelled"})

        def _get_alpha(self, alpha_id):
            alpha = mock._alphas.get(alpha_id)
            if alpha is None:
                self._send(404, {"detail": "not found"})
                return
            # The measurement of an alpha can be refused by the platform:
            # the endpoint is throttled (429), it answers an error (5xx),
            # or it answers 200 with an empty body while the alpha is still
            # being written. These are the failures the client has to wait
            # out instead of reading as "the alpha has no metrics".
            mode = mock.plan.get("fetch", "ok")
            mode = mock._plan_for(alpha_id, mock._index_of(alpha_id),
                                  kind="fetch").get("fetch", mode)
            # How many times the measurement of this alpha is refused before
            # it is answered. The default is 1: the platform refuses once and
            # then answers, which is what the real one does (a rate limit
            # that lasts a few seconds). "always" refuses every time.
            refusals = mock.plan.get("fetch_refusals", 1)
            if refusals == "always":
                refuse = True
            else:
                with mock._lock:
                    seen = mock._fetch_refusals.get(alpha_id, 0)
                    mock._fetch_refusals[alpha_id] = seen + 1
                refuse = seen < refusals
            if mode == "rate_limited_429" and refuse:
                mock.log_event("RateLimited", alpha_id=alpha_id)
                self._send(429, {"message": "API rate limit exceeded"},
                           headers={"Retry-After": 1})
                return
            if mode == "http_500" and refuse:
                mock.log_event("FetchError", alpha_id=alpha_id)
                self._send(500, {"detail": "internal error"})
                return
            if mode == "empty_body" and refuse:
                mock.log_event("EmptyFetchBody", alpha_id=alpha_id)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", "0")
                self.send_header("Retry-After", "1")
                self.end_headers()
                return
            self._send(200, alpha)

        def _get_check(self, alpha_id):
            index = mock._index_of(alpha_id)
            mode = mock.plan.get("check", "pass")
            mode = mock._plan_for(alpha_id, index, kind="check").get("check", mode)
            if mode == "http_500":
                # The check endpoint is unreachable: a system error, not a
                # verdict on the alpha.
                self._send(500, {"detail": "internal error"})
                return
            if mode == "empty_body":
                # The platform answers with an EMPTY body and a Retry-After
                # while the checks are still being computed (measured on the
                # real platform: HTTP 200, body empty, "Retry-After: 1").
                # The client has to wait and ask again.
                #
                # `plan["empty_check_calls"]` is how many times the empty
                # body is given before the real one; the default is 1, so
                # the scenario "the platform needs a second look" is the
                # one that is exercised by default.
                empty_calls = mock.plan.get("empty_check_calls", 1)
                with mock._lock:
                    seen = mock._empty_check_calls.get(alpha_id, 0)
                    mock._empty_check_calls[alpha_id] = seen + 1
                if seen < empty_calls:
                    mock.log_event("EmptyCheckBody", alpha_id=alpha_id)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", "0")
                    self.send_header("Retry-After", "1")
                    self.end_headers()
                    return
            if mode == "no_checks":
                # The body comes, but it carries no check at all: the
                # platform did not judge this alpha. Unknown, not a pass.
                self._send(200, {"is": {}})
                return
            if mock.plan.get("all_check_fail"):
                # Every alpha fails the check: the expression itself is
                # wrong, so nothing can be submitted.
                checks = [
                    {"name": "LOW_SHARPE", "result": "PASS", "value": 1.8, "limit": 1.25},
                    {"name": "SELF_CORRELATION", "result": "FAIL", "value": 0.9, "limit": 0.7},
                    {"name": "IS_LADDER_SHARPE", "result": "FAIL", "value": 1.0, "limit": 1.25},
                ]
            elif mode == "fail_correlation":
                checks = [
                    {"name": "LOW_SHARPE", "result": "PASS", "value": 1.8, "limit": 1.25},
                    {"name": "SELF_CORRELATION", "result": "FAIL", "value": 0.9, "limit": 0.7},
                ]
            elif mode == "fail_ladder":
                checks = [
                    {"name": "IS_LADDER_SHARPE", "result": "FAIL", "value": 1.0, "limit": 1.25},
                ]
            else:
                checks = [
                    {"name": "LOW_SHARPE", "result": "PASS", "value": 1.8, "limit": 1.25},
                    {"name": "SELF_CORRELATION", "result": "PASS", "value": 0.3, "limit": 0.7},
                ]
            # `plan["check_pending"]` names the checks the platform has not
            # computed yet: they come out PENDING. Measured on the real
            # platform, PROD_CORRELATION and SELF_CORRELATION stay PENDING
            # for a while after the alpha is created.
            for name in mock.plan.get("check_pending") or []:
                checks = checks + [{"name": name, "result": "PENDING",
                                    "value": None, "limit": 0.7}]
            self._send(200, {"is": {"checks": checks}})

        def _post_submit(self, alpha_id):
            index = mock._index_of(alpha_id)
            mode = mock.plan.get("submit", "ok")
            mode = mock._plan_for(alpha_id, index, kind="submit").get("submit", mode)
            if mode == "quota_403":
                self._send(403, {"is": {"checks": [
                    {"name": "REGULAR_SUBMISSION", "result": "FAIL", "value": 4, "limit": 4},
                ]}})
                return
            if mode == "policy_403" or mock.plan.get("all_403_policy"):
                # The policy drift: the alpha passed the check but the
                # platform refuses it with a check that is not about quota.
                names = mock.plan.get("policy_checks") or ["SELF_CORRELATION"]
                self._send(403, {"is": {"checks": [
                    {"name": name, "result": "FAIL", "value": 0.95, "limit": 0.7}
                    for name in names
                ]}})
                return
            if mode == "permission_403":
                # The endpoint refuses the ACCOUNT, not the alpha: Django
                # REST Framework answers 403 with `detail:
                # permission_denied` and NO check names.
                self._send(403, {"detail": "permission_denied"})
                return
            if mode == "throttled_429":
                self._send(429, {"detail": "THROTTLED"})
                return
            if mode == "http_500":
                self._send(500, {"detail": "internal error"})
                return
            if mode == "async_201":
                self._send(201, {"status": "queued"})
                return
            if mode == "redirect_303":
                # The Location of a 303 has been observed with a scheme and
                # a port that do not belong to the API (`http://` on port
                # 443). The client must NOT follow it: a redirect to
                # another host takes the session cookie with it.
                self._send(303, {"status": "processing"},
                           headers={"Location": "http://127.0.0.1:443/alphas/"
                                                    + alpha_id + "/submit"})
                return
            if mode == "queued_503":
                self._send(503, {"status": "queued"})
                return
            if mode == "never_verdict":
                # The platform accepts the submission and never gives a
                # verdict: the poll answers 503 for ever.
                self._send(503, {"status": "queued"})
                return
            if mode == "no_verification":
                # The platform accepts the submission and the poll answers
                # 200, but the alpha's OWN record never changes: it stays
                # UNSUBMITTED / IS. The HTTP answer was not the verdict.
                self._send(200, {"status": "submitted"})
                return
            self._send(200, {"status": "submitted"})
            mock._mark_submitted(alpha_id)

        def _get_submit(self, alpha_id):
            index = mock._index_of(alpha_id)
            mode = mock.plan.get("submit", "ok")
            mode = mock._plan_for(alpha_id, index, kind="submit").get("submit", mode)
            if mode in ("async_201", "redirect_303", "queued_503"):
                polls = mock._submit_polls.get(alpha_id, 0)
                mock._submit_polls[alpha_id] = polls + 1
                if polls < 1:
                    self._send(202, {"status": "processing"},
                               headers={"Retry-After": mock.plan.get("submit_retry_after", 1)})
                    return
            if mode == "never_verdict":
                # The platform accepts the submission and never gives a
                # verdict: the poll answers 503 for ever. The client has to
                # give up on its own, or the submit slot is held for ever.
                polls = mock._submit_polls.get(alpha_id, 0)
                mock._submit_polls[alpha_id] = polls + 1
                self._send(503, {"status": "queued"},
                           headers={"Retry-After": mock.plan.get("submit_retry_after", 1)})
                return
            if mode == "no_verification":
                # The poll says "submitted" but the alpha's own record
                # never changes — the client must not take the poll for a
                # proof.
                self._send(200, {"status": "submitted"})
                return
            self._send(200, {"status": "submitted"})
            mock._mark_submitted(alpha_id)

    return Handler
