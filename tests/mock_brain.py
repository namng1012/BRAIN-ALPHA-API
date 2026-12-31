"""A fake BRAIN platform for the offline smoke tests.

The real platform cannot be reached while the account is rate-limited, but
the simulation pipeline has decision branches, and each of them is a
scientific decision on its own: which file the alpha lands in, which
`outcome` it gets. An error there is a
classification error, and a classification error corrupts the report
instead of breaking the run.

So this module serves the protocol of BRAIN over HTTP, on localhost:

    OPTIONS /simulations        -> 200, the scopes the fake platform accepts
    POST   /simulations          -> 201 + Location header
    GET    /simulations/{id}     -> 200 + Retry-After + {"status", "alpha"}
    GET    /alphas/{id}          -> 200, the full alpha JSON
    PATCH  /alphas/{id}          -> 200, echoes the description
    DELETE /simulations/{id}     -> 200, cancels the simulation
    DELETE /alphas/{id}          -> 200, deletes the alpha

    There is NO /submit endpoint: the project does not submit.
    There is NO /check endpoint: the client no longer asks the platform
    whether an alpha passes its checks.

The behaviour is configured with a `plan` dict, not with code, so a
scenario is one dict literal:

    plan = {
        "simulate": "ok",        # ok | http_500 | http_400 | no_alpha
                               # | http_429_concurrent | no_location
                               # | session_401_once | session_401_always
        "sharpe": 1.8,           # the sharpe the alpha reports
        "retry_after": 0,        # the Retry-After of the simulation poll
    }

A scenario that mixes several outcomes in ONE run cannot be expressed with
the single global modes above, so the plan also accepts:

    "by_index": {3: {"sharpe": -2.0}, ...}
        Per-alpha overrides. The index is the number inside the expression
        of the payload ("add(field_3, b)") — the server reads it when the
        simulation is posted, so the index of an alpha does not depend on
        the order the slots happen to take the queue.
    "by_alpha": {"alpha0007": {...}}
        The same, keyed by the alpha id.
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
    "fetch": "rate_limited_429" | "http_500" | "empty_body"
        The measurement of the alpha is refused by the platform: the GET
        of /alphas/{id} is throttled, answers an error, or answers 200
        with an empty body. The client has to wait it out, and an alpha
        that stays unreadable is written down as `measurement_error`.

The multi-simulation path has its own scenarios, because a batch fails
as a unit and its failures are not the ones of a single simulation:

    "multi_parent": "http_500" | "http_429_concurrent" | "empty_body" |
                    "no_children" | "error_status" | "session_401_once"
        What the PARENT of a multi-simulation answers when it is polled.
        "session_401_once" answers 401 the first time the parent is
        polled, so the client re-logs in and polls the same url again.
    "multi_child_error": 2 | "alpha0003" | [0, 2]
        The children of the batch that fail: an index into the list, an
        alpha id, or a list of either.
    "multi_child_gone": 1
        The child at this position answers HTTP 404 when it is fetched.
    "multi_stuck": True
        The parent stays parked at `progress: 0.1` and never produces
        children — the batch has to be given up on by the deadline.

Every request is recorded, so a test can assert on it ("PATCH description
was called exactly once", "no alpha was simulated twice").
"""

import json
import re
import threading
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import yaml

from Functions import constants as const

# The index inside an expression, e.g. "add(field_3, b)" -> 3. The pattern is
# compiled once: the mock answers every request of a test, and the pattern
# does not change.
_INDEX_IN_CODE = re.compile(r"(\d+)")


def _now():
    return datetime.now(UTC).isoformat(timespec="seconds")


class MockBrain:
    """The fake platform: a plan, a request log and the alphas it invented."""

    def __init__(self, plan=None):
        self.plan = dict(plan or {})
        self.requests = []
        self.events = []         # what the platform "experienced" (Timeout, ...)
        # A RE-ENTRANT lock: the handler checks the concurrency limit and
        # creates the simulation under ONE acquisition of it. With a plain
        # lock the check and the creation would be two steps, and two
        # threads could both pass the check and both create a simulation —
        # so the fake platform would hold MORE simulations than its own
        # limit, and every measurement of the 429 behaviour would be wrong.
        self._lock = threading.RLock()
        self._counter = 0
        self._simulations = {}   # simulation id -> alpha id
        self._sim_order = []     # the simulation ids, in the order they were posted
        self._sim_index = {}     # simulation id -> its position in _sim_order
        self._sim_posted_at = {} # simulation id -> when it was posted (monotonic)
        self._sim_done_at = {}   # simulation id -> when it finished (monotonic)
        # The children of a multi-simulation: parent id -> the list of its
        # child ids, and child id -> the alpha it produced. A multi-batch
        # holds ONE slot of the platform — its children are run inside it,
        # one after the other — so only the parent is counted by
        # `alive_count`.
        self._sim_children = {}  # parent simulation id -> [child id, ...]
        self._child_alpha = {}   # child id -> alpha id (None when it failed)
        self._child_status = {}  # child id -> its status
        # The parents that already answered 401: the client re-logs in and
        # polls the same url again, so the second poll has to succeed.
        self._multi_401_done = set()
        self._alphas = {}        # alpha id -> the alpha JSON
        self._alpha_index = {}   # alpha id -> the number inside its expression
        self._alpha_error = {}   # alpha id -> the broken metric ("NaN" / "null")
        self._poll_401_done = set()  # the simulations that already answered 401
        self._fetch_refusals = {}  # alpha id -> how many times the measurement was refused
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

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
        assert self._server is not None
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

    def alive_count(self):
        """How many simulations the platform is still holding a slot for.

        A simulation holds its slot from the POST until it is polled to
        COMPLETE or is cancelled — that is what the real platform counts,
        and what makes a POST over the limit be refused.
        """
        with self._lock:
            return sum(1 for sim_id in self._simulations
                       if sim_id not in self._sim_done_at)

    def log_event(self, event, **fields):
        """Record something the platform "experienced" (a Timeout, a persona)."""
        with self._lock:
            self.events.append({"event": event, **fields})

    def events_of(self, event):
        with self._lock:
            return [e for e in self.events if e["event"] == event]

    def settings_payload(self):
        """The OPTIONS /simulations payload: the scopes the fake platform accepts.

        The tree is built from the project's own scope snapshot, so the fake
        platform and the project always agree on what a scope is. A run that
        refreshes its snapshot against this platform therefore finds nothing
        to change — which is what the fake is for: the refresh path, not the
        platform's opinion about the markets.

        The shape is the one `BrainData.settings()` reads: region is a flat
        list, delay and universe nest under the region.
        """
        pairs = yaml.safe_load(const.SCOPES_PATH.read_text(encoding="utf-8"))["scopes"]

        regions = sorted({p["region"] for p in pairs})
        delays, universes = {}, {}
        for pair in pairs:
            delays.setdefault(pair["region"], set()).add(pair["delay"])
            universes.setdefault(pair["region"], set()).update(pair["universes"])

        def choice(value):
            return {"value": value, "label": str(value)}

        return {
            "actions": {
                "POST": {
                    "settings": {
                        "children": {
                            "instrumentType": {
                                "choices": {"EQUITY": [choice("EQUITY")]}
                            },
                            "region": {
                                "choices": {
                                    "instrumentType": {
                                        "EQUITY": [choice(r) for r in regions]
                                    }
                                }
                            },
                            "delay": {
                                "choices": {
                                    "instrumentType": {
                                        "EQUITY": {
                                            "region": {
                                                r: [choice(d) for d in sorted(delays[r])]
                                                for r in regions
                                            }
                                        }
                                    }
                                }
                            },
                            "universe": {
                                "choices": {
                                    "instrumentType": {
                                        "EQUITY": {
                                            "region": {
                                                r: [choice(u) for u in sorted(universes[r])]
                                                for r in regions
                                            }
                                        }
                                    }
                                }
                            },
                        }
                    }
                }
            }
        }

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
        match = _INDEX_IN_CODE.search(code or "")
        return int(match.group(1)) if match else None

    @staticmethod
    def _multi_child_fails(target, position, payload):
        """Should this child of a multi-simulation fail?

        `plan["multi_child_error"]` names the children that die: an index
        into the list of the batch, an alpha id, or a list of either. An
        index is the position of the payload in the POSTed list.
        """
        if target is None:
            return False
        targets = target if isinstance(target, (list, tuple, set)) else [target]
        code = MockBrain._code_of(payload)
        index = MockBrain._index_of_code(code)
        for item in targets:
            if index is not None and str(item) == str(index):
                return True
            if position is not None and str(item) == str(position):
                return True
        return False

    def _plan_for(self, alpha_id, index=None, kind=None):
        """The plan of ONE alpha: the global mode, then the per-alpha overrides.

        The overrides are looked up by index and by alpha id, in the order
        "by_index", "by_alpha". `kind` narrows the lookup to one aspect
        ("check", ...) when the caller only cares about that one.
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
        fitness = 1.1
        if metric_mode == "null":
            # The turnover is missing: the platform answered, but the field
            # is None. The client has to notice it cannot compute with it.
            turnover = None
        if metric_mode == "NaN":
            # The sharpe is a NaN: every comparison with it is False, so the
            # client cannot tell "too low" from "not a number".
            sharpe = float("nan")
        if metric_mode == "fitness_null":
            # The platform created the alpha but could not measure it: the
            # fitness is None and `LOW_FITNESS` is ERROR. The client has to
            # tell this apart from an alpha that measured badly.
            fitness = None
            turnover = 0.0
        if metric_mode not in ("null", "NaN", "fitness_null"):
            fitness = self._metric_for("fitness", fitness, payload, index)
            turnover = self._metric_for("turnover", turnover, payload, index)
        long_count = self._metric_for("long_count", 260, payload, index)
        short_count = self._metric_for("short_count", 270, payload, index)
        self._alphas[alpha_id] = {
            "id": alpha_id,
            "dateCreated": _now(),
            "status": "UNSUBMITTED",
            "is": {
                "pnl": 1234.5,
                "bookSize": 10000000.0,
                "longCount": long_count,
                "shortCount": short_count,
                "turnover": turnover,
                "returns": 0.08,
                "drawdown": 0.05,
                "margin": 0.02,
                "sharpe": sharpe,
                "fitness": fitness,
                "startDate": "2020-01-01",
                "checks": self._checks_for(sharpe, fitness, turnover),
            },
            # The two halves of `is`, as the real payload carries them. Their
            # fitness is what the stability gate of the client reads; the
            # scenario can override each with `train_fitness` / `test_fitness`
            # (and the `_by_index` variants).
            "train": {
                "pnl": 600.0,
                "fitness": self._metric_for("train_fitness", fitness, payload, index),
                "sharpe": sharpe,
            },
            "test": {
                "pnl": 634.5,
                "fitness": self._metric_for("test_fitness", fitness, payload, index),
                "sharpe": sharpe,
            },
            "regular": {"description": ""},
        }
        return alpha_id

    def _checks_for(self, sharpe, fitness, turnover):
        """The checks of the platform, as the payload of a real alpha has them.

        The mock used to answer with a single `LOW_SHARPE` check, which was
        enough when the client only compared the sharpe. The client now
        reads the `limit` of `LOW_FITNESS` and of the two turnover checks
        out of the payload, so the fake platform has to carry them too — a
        fake that answers less than the real one would test a client that
        never meets the real one.
        """
        low_sharpe = 1.25
        low_fitness = 1.0
        if fitness is None:
            return [
                {"name": "LOW_SHARPE", "result": "FAIL", "value": sharpe,
                 "limit": low_sharpe},
                {"name": "LOW_FITNESS", "result": "ERROR", "value": None,
                 "limit": low_fitness},
                {"name": "LOW_TURNOVER", "result": "FAIL", "value": turnover,
                 "limit": const.LOW_TURNOVER_LIMIT},
                {"name": "HIGH_TURNOVER", "result": "PASS", "value": turnover,
                 "limit": const.HIGH_TURNOVER_LIMIT},
            ]
        return [
            {"name": "LOW_SHARPE", "result": "PASS", "value": sharpe,
             "limit": low_sharpe},
            {"name": "LOW_FITNESS", "result": "PASS", "value": fitness,
             "limit": low_fitness},
            {"name": "LOW_TURNOVER", "result": "PASS", "value": turnover,
             "limit": const.LOW_TURNOVER_LIMIT},
            {"name": "HIGH_TURNOVER", "result": "PASS", "value": turnover,
             "limit": const.HIGH_TURNOVER_LIMIT},
            {"name": "CONCENTRATED_WEIGHT", "result": "PASS", "value": 0.05,
             "limit": 0.1},
            {"name": "LOW_SUB_UNIVERSE_SHARPE", "result": "PASS", "value": sharpe,
             "limit": -1.7},
        ]

    def _sharpe_for(self, payload, index=None):
        """The sharpe of the alpha that comes out of this payload.

        `plan["sharpe_by_index"]` overrides the sharpe of one alpha: the
        index is the number inside the expression. It is how a scenario
        gives one alpha a different sharpe from the others.

        The sharpe is NOT flipped when the expression contains the operator
        `reverse`: the operator is drawn at random like any other, so an
        expression that happens to contain it is not a negated twin of
        another alpha, and flipping its sharpe would invent a number the
        scenario never asked for.
        """
        sharpe = self.plan.get("sharpe", 1.8)
        by_index = self.plan.get("sharpe_by_index") or {}
        if index is not None:
            for key in (index, str(index)):
                if key in by_index:
                    sharpe = by_index[key]
                    break
        return sharpe

    def _metric_for(self, name, default, payload=None, index=None):
        """The value of a metric of the alpha: the plan's, or the default.

        `plan["fitness"]`, `plan["turnover"]`, `plan["long_count"]`,
        `plan["short_count"]` and their `_by_index` variants let a scenario
        give one alpha a different value — the numbers the gate of the
        platform's route reads beside the sharpe, and the two sides of the
        book the count floor reads.
        """
        value = self.plan.get(name, default)
        by_index = self.plan.get(f"{name}_by_index") or {}
        if index is not None:
            for key in (index, str(index)):
                if key in by_index:
                    value = by_index[key]
                    break
        return value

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

        def log_message(self, format, *args):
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

        def do_OPTIONS(self):
            path = urlparse(self.path).path
            mock.record("OPTIONS", path)

            if path == "/simulations":
                self._send(200, mock.settings_payload())
            else:
                self._send(404, {"detail": "not found"})

        def do_POST(self):
            path = urlparse(self.path).path
            body = self._read_body()
            mock.record("POST", path, body)

            if path == "/simulations":
                self._post_simulation(body)
            elif path in ("/login", "/authentication"):
                self._post_login()
            else:
                self._send(404, {"detail": "not found"})

        def do_GET(self):
            path = urlparse(self.path).path
            mock.record("GET", path)
            parts = [p for p in path.split("/") if p]

            if len(parts) == 2 and parts[0] == "simulations":
                if parts[1] in mock._child_alpha:
                    self._get_child(parts[1])
                else:
                    self._get_simulation(parts[1])
            elif len(parts) == 2 and parts[0] == "alphas":
                self._get_alpha(parts[1])
            else:
                self._send(404, {"detail": "not found"})

        def do_DELETE(self):
            path = urlparse(self.path).path
            mock.record("DELETE", path)
            parts = [p for p in path.split("/") if p]
            if len(parts) == 2 and parts[0] == "simulations":
                self._delete_simulation(parts[1])
            elif len(parts) == 2 and parts[0] == "alphas":
                self._delete_alpha(parts[1])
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
            if isinstance(payload, list):
                self._post_multi_simulation(payload)
                return
            mode = mock.plan.get("simulate", "ok")
            if mode == "http_500":
                self._send(500, {"detail": "internal error"})
                return
            if mode == "no_location":
                # A 2xx WITHOUT the Location header: the platform accepted
                # the payload but did not say which simulation it started.
                # There is no url to poll and no id to cancel.
                mock.log_event("SimulationAcceptedWithoutLocation")
                self._send(201, {"progress": "simulation started"})
                return
            if mode == "http_400":
                # The platform refuses the payload. Measured on the real
                # platform (2026-11-28): HTTP 400 "Neutralization CROWDING
                # is not available for instrument type EQUITY, region AMR
                # and universe TOP600." The refusal is permanent — the same
                # payload is refused again.
                self._send(400, {"detail": "Neutralization CROWDING is not "
                                        "available for instrument type EQUITY, "
                                        "region AMR and universe TOP600."})
                return
            if mode == "http_429_concurrent":
                # The concurrency limit of the platform: no Retry-After, the
                # client has to wait it out on its own.
                self._send(429, {"detail": "CONCURRENT_SIMULATION_LIMIT_EXCEEDED"})
                return
            # The concurrency limit of the platform, as the real one has it:
            # a POST that arrives while the limit is reached is refused with
            # a 429, and the refusal says nothing about the payload. The
            # simulation that is running holds its slot until it is polled
            # to COMPLETE, so a limit of 3 means the fourth POST is refused
            # while the first three are still on their way.
            #
            # The check of the limit and the creation of the simulation are
            # ONE step, under ONE acquisition of the lock: two threads that
            # arrive together must not both pass the check, or the fake
            # platform would hold more simulations than its own limit, and
            # the 429 it produced would not be the 429 of the real one.
            limit = mock.plan.get("concurrency_limit")
            sim_id = ""
            with mock._lock:
                alive = mock.alive_count()
                if limit is not None and alive >= int(limit):
                    mock.log_event("Throttled", alive=alive, limit=int(limit))
                    throttled = True
                else:
                    throttled = False
                    alpha_id = mock.new_alpha(payload)
                    sim_id = mock.next_id("sim")
                    mock._simulations[sim_id] = alpha_id
                    mock._sim_posted_at[sim_id] = time.monotonic()
            if throttled:
                self._send(429, {"detail": "CONCURRENT_SIMULATION_LIMIT_EXCEEDED"})
                return
            if mode == "session_401_always":
                self._send(401, {"detail": "session expired"})
                return
            if mode == "session_401_once":
                if mock.count("POST", "/simulations") == 1:
                    self._send(401, {"detail": "session expired"})
                    return
            mock._post_simulation_index(sim_id)
            self._send(201, {"progress": "simulation started"},
                       headers={"Location": f"{mock.base_url}/simulations/{sim_id}"})

        def _post_multi_simulation(self, payloads):
            """POST a LIST of payloads: one parent, one child per payload.

            The platform LOCKS the region and the delay of a batch, so the
            fake refuses a list whose payloads do not share them — the same
            refusal the real one gives (HTTP 400).

            `plan["multi_child_error"]` names the children that fail: an
            index into the list, an alpha id, or a list of either. The
            platform CANCELS the other children of the batch when one of
            them dies, and the fake does the same.
            """
            mode = mock.plan.get("simulate", "ok")
            if mode == "http_500":
                self._send(500, {"detail": "internal error"})
                return
            if mode == "http_400":
                self._send(400, {"detail": "Neutralization CROWDING is not "
                                        "available for instrument type EQUITY, "
                                        "region AMR and universe TOP600."})
                return
            if mode == "http_429_concurrent":
                self._send(429, {"detail": "CONCURRENT_SIMULATION_LIMIT_EXCEEDED"})
                return
            if len(payloads) < 2:
                # The platform refuses a multi-simulation of one alpha.
                self._send(400, {"detail": "A multi-simulation needs at least 2 "
                                           "simulations."})
                return
            regions = {((p.get("settings") or {}).get("region")) for p in payloads}
            delays = {((p.get("settings") or {}).get("delay")) for p in payloads}
            if len(regions) > 1 or len(delays) > 1:
                # The batch LOCKS the region and the delay.
                self._send(400, {"detail": "Region and delay must be identical "
                                           "within a multi-simulation."})
                return
            limit = mock.plan.get("concurrency_limit")
            parent_id = ""
            with mock._lock:
                alive = mock.alive_count()
                if limit is not None and alive >= int(limit):
                    mock.log_event("Throttled", alive=alive, limit=int(limit))
                    throttled = True
                else:
                    throttled = False
                    parent_id = mock.next_id("sim")
                    children = []
                    failing = mock.plan.get("multi_child_error")
                    gone = mock.plan.get("multi_child_gone")
                    for position, child_payload in enumerate(payloads):
                        child_id = mock.next_id("child")
                        children.append(child_id)
                        if mock._multi_child_fails(failing, position, child_payload):
                            mock._child_alpha[child_id] = None
                            mock._child_status[child_id] = "ERROR"
                            continue
                        if mock._multi_child_fails(gone, position, child_payload):
                            # The child was deleted on the platform: the GET
                            # of it answers 404 and no alpha ever appears.
                            mock._child_status[child_id] = "GONE"
                            continue
                        alpha_id = mock.new_alpha(child_payload)
                        mock._child_alpha[child_id] = alpha_id
                        mock._child_status[child_id] = "COMPLETE"
                    # The platform cancels the OTHER children of the batch
                    # when one of them dies.
                    if any(mock._child_status[c] == "ERROR" for c in children):
                        for child_id in children:
                            if mock._child_status[child_id] != "ERROR":
                                mock._child_status[child_id] = "CANCELLED"
                    mock._sim_children[parent_id] = children
                    mock._simulations[parent_id] = None
                    mock._sim_posted_at[parent_id] = time.monotonic()
            if throttled:
                self._send(429, {"detail": "CONCURRENT_SIMULATION_LIMIT_EXCEEDED"})
                return
            mock._post_simulation_index(parent_id)
            self._send(201, {"progress": "simulation started"},
                       headers={"Location": f"{mock.base_url}/simulations/{parent_id}"})

        def _get_simulation(self, sim_id):
            children = mock._sim_children.get(sim_id)
            if children is not None:
                self._get_multi_simulation(sim_id, children)
                return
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

        def _get_multi_simulation(self, parent_id, children):
            """The parent of a multi-simulation: its body carries `children`.

            The parent holds ONE slot of the platform, so the batch is done
            when the parent is done — the children are run inside it.
            """
            mode = mock.plan.get("multi_parent", "ok")
            if mode == "http_500":
                # The platform is unwell: the parent answers 5xx and the
                # client has to wait it out.
                mock.log_event("ParentError", parent_id=parent_id, status=500)
                self._send(500, {"detail": "internal error"})
                return
            if mode == "http_429_concurrent":
                self._send(429, {"detail": "CONCURRENT_SIMULATION_LIMIT_EXCEEDED"})
                return
            if mode == "session_401_once":
                with mock._lock:
                    already = parent_id in mock._multi_401_done
                    if not already:
                        mock._multi_401_done.add(parent_id)
                if not already:
                    mock.log_event("SessionExpired", parent_id=parent_id)
                    self._send(401, {"detail": "session expired"})
                    return
            if mode == "multi_stuck":
                # The parent stays parked at `progress: 0.1` and never
                # produces children: the batch has to be given up on by the
                # deadline of the simulation.
                with mock._lock:
                    alive = parent_id in mock._simulations
                if not alive:
                    self._send(404, {"detail": "not found"})
                    return
                self._send(200, {"progress": 0.1},
                           headers={"Retry-After": mock.plan.get("stuck_retry_after", 1)})
                return
            retry_after = mock.plan.get("retry_after", 0)
            delay = mock._delay_for(parent_id)
            posted_at = mock._sim_posted_at.get(parent_id)
            if delay > 0 and posted_at is not None:
                remaining = delay - (time.monotonic() - posted_at)
                if remaining > 0:
                    time.sleep(remaining)
            with mock._lock:
                mock._sim_done_at.setdefault(parent_id, time.monotonic())
            if mode == "empty_body":
                self._send(200, None, headers={"Retry-After": retry_after})
                return
            if mode == "no_children":
                self._send(200, {"status": "COMPLETE", "children": []},
                           headers={"Retry-After": retry_after})
                return
            if mode == "error_status":
                self._send(200, {"status": "ERROR", "children": []},
                           headers={"Retry-After": retry_after})
                return
            self._send(200, {"status": "COMPLETE", "children": list(children)},
                       headers={"Retry-After": retry_after})

        def _get_child(self, child_id):
            """The child of a multi-simulation: the alpha it produced, or none."""
            with mock._lock:
                if child_id not in mock._child_alpha:
                    self._send(404, {"detail": "not found"})
                    return
                alpha_id = mock._child_alpha[child_id]
                status = mock._child_status.get(child_id, "COMPLETE")
            if not alpha_id:
                self._send(200, {"status": status, "alpha": 0},
                           headers={"Retry-After": 0})
                return
            self._send(200, {"status": status, "alpha": alpha_id},
                       headers={"Retry-After": 0})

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

        def _delete_alpha(self, alpha_id):
            """Delete one alpha.

            The mock holds no simulation of a deleted alpha: a GET of the alpha
            afterwards answers 404, and the cleanup of a simulation that
            already produced it no longer finds a live alpha to cancel.
            """
            with mock._lock:
                existed = alpha_id in mock._alphas
                mock._alphas.pop(alpha_id, None)
                mock._alpha_index.pop(alpha_id, None)
                mock._alpha_error.pop(alpha_id, None)
                mock._fetch_refusals.pop(alpha_id, None)
                for sim_id, produced in list(mock._simulations.items()):
                    if produced == alpha_id:
                        mock._simulations.pop(sim_id, None)
                        mock._sim_posted_at.pop(sim_id, None)
                        mock._sim_done_at.pop(sim_id, None)
            if not existed:
                self._send(404, {"detail": "not found"})
                return
            self._send(200, {"detail": "alpha deleted"})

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

    return Handler
