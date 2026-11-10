"""The calls to the platform: simulate, poll, measure, check, submit.

One class holds every HTTP call of the submit pipeline. The reason it is a
class and not a bag of functions: every call needs the same three things —
the session guard (so a 401 re-logs in once), the trace file (so the run
leaves a readable log) and the counters of the platform's throttling (a
property of the whole run, not of one slot).
"""

import math
import threading
import time

import requests

from Functions import constants as const


class BrainAPI:
    """Every call the submit pipeline makes to the platform.

    `guard` is the SessionGuard: every request goes through it, so a session
    that dies during the run is re-logged in exactly once and the request is
    tried again.

    `trace` is called with one line of text to append it to the trace file.
    """

    def __init__(self, guard, trace=None):
        self.guard = guard
        self._trace = trace or (lambda text: None)
        # How many times the platform throttled a simulation POST with 429,
        # and how many seconds the client spent waiting for it. The counters
        # live here because the concurrency limit of the platform is a
        # property of the whole run, not of one slot.
        self.sim_429_count = 0
        self.sim_429_wait_total = 0
        self._lock = threading.Lock()

    # -- 1. Simulation -------------------------------------------------------

    def post_simulation(self, payload):
        """POST one payload to /simulations, retrying on HTTP errors.

        The retry follows the reference (ace_lib.simulation_progress): an HTTP
        error waits SUBMIT_RETRY_WAIT_SECONDS and is tried again, at most
        SUBMIT_RETRY_ATTEMPTS times. A logical error of the platform (status
        ERROR) is not handled here — it shows up during polling.

        429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED is handled apart: it is the
        platform's concurrency limit (measured at 7 simultaneous simulations),
        not an error of the payload, so it has to be waited out and retried.

        The 429s are counted: the platform's concurrency limit is a number the
        stress test has to be able to report (how many times the client was
        throttled, and how long it waited), and the counter is the only place
        that knows it — the response of the last attempt does not say how many
        retries came before it.
        """
        for attempt in range(const.SUBMIT_RETRY_ATTEMPTS + 1):
            r = self.guard.request("POST", "/simulations", json=payload)
            if r.status_code // 100 == 2:
                return r
            if r.status_code == 401:
                return r  # the guard already re-logged in or marked itself dead
            if r.status_code == 429 and "CONCURRENT_SIMULATION_LIMIT_EXCEEDED" in r.text:
                with self._lock:
                    self.sim_429_count += 1
                    self.sim_429_wait_total += const.SUBMIT_429_WAIT_SECONDS
                    count = self.sim_429_count
                self._trace(f"       [429] simulation throttled "
                            f"(CONCURRENT_SIMULATION_LIMIT_EXCEEDED) — retry #{count}, "
                            f"waiting {const.SUBMIT_429_WAIT_SECONDS}s")
                time.sleep(const.SUBMIT_429_WAIT_SECONDS)
                continue
            if attempt < const.SUBMIT_RETRY_ATTEMPTS:
                time.sleep(const.SUBMIT_RETRY_WAIT_SECONDS)
        return r

    def poll_simulation(self, progress_url, once=False, timeout=None):
        """Poll a simulation until it is done, following the Retry-After header.

        The progress URL is the absolute URL the platform returned in the
        Location header of POST /simulations. It does not depend on the
        session, so after a re-login the very same URL is polled again — that
        is how the alpha_id of an interrupted simulation is recovered. It is
        never posted again: that would create an extra alpha.

        Retry-After is the number of seconds still to wait: above 0 the
        simulation is still running, 0 means it is done (or failed). The
        platform computes it from the depth of its queue, so the client does
        not have to guess an interval.

        `once=True` polls exactly once and returns the current state — used by
        the recovery step after a re-login, so it does not block a slot.

        `timeout` is how long ONE request may take. A request that does not
        answer within it is given up on: a platform that holds the connection
        open forever must not block a slot forever. It is NOT a budget for the
        whole loop — a simulation that takes minutes to run is polled again and
        again, and each poll gets its own timeout.
        """
        while True:
            with self.guard._lock:
                observed = self.guard.refresh_count
                session = self.guard.session
            try:
                r = session.get(progress_url, timeout=timeout)
            except requests.exceptions.Timeout:
                # The socket itself timed out: the server is not answering.
                return {"alpha_id": None, "error": "timeout", "running": False}
            if r.status_code == 401:
                # The session died. Re-login once, then poll OUR OWN url again.
                # `observed` is the count before the request: it tells the guard
                # whether another slot already replaced the session in the
                # meantime, in which case no new login is needed.
                if not self.guard.refresh(observed):
                    return {"alpha_id": None, "error": "session lost while polling",
                            "running": False}
                continue
            if r.status_code // 100 != 2:
                # 503 without a Retry-After means the platform gave up on the
                # request (the simulation is still running on its side). It is
                # a system error of THIS attempt, not of the alpha: the
                # simulation keeps running, so the alpha is not lost — but the
                # poll has to give up rather than spin.
                if r.status_code == 503 and not r.headers.get("Retry-After"):
                    return {"alpha_id": None, "error": "timeout", "running": False}
                if once:
                    return {"alpha_id": None, "error": f"HTTP {r.status_code}",
                            "running": False}
                time.sleep(const.SUBMIT_RETRY_WAIT_SECONDS)
                continue
            retry_after = float(r.headers.get("Retry-After", 0))
            if retry_after == 0:
                if not r.text.strip():
                    # The platform answered 200 with an empty body: the poll
                    # has no verdict to give. It is a system error of this
                    # attempt, not a verdict on the alpha — and it must not
                    # raise, or the slot thread dies with it.
                    return {"alpha_id": None, "error": "empty poll body",
                            "running": False}
                body = r.json()
                # The simulation is over: the platform says what it produced.
                # The line is the measurement of how long the whole cycle took
                # — POST, queue, backtest — which is the number a reader needs
                # to judge the throughput of a run.
                self._trace(f"       [POLL] done status={body.get('status')} "
                            f"alpha={body.get('alpha')} "
                            f"sim={simulation_id(progress_url)}")
                if body.get("status") == "ERROR":
                    return {"alpha_id": None, "error": body, "running": False}
                alpha_id = body.get("alpha")
                if not alpha_id:
                    # The simulation finished without producing an alpha
                    # (alpha == 0). There is nothing to recover — it failed, and
                    # it is not simulated again.
                    return {"alpha_id": None, "error": "simulation produced no alpha",
                            "running": False}
                return {"alpha_id": alpha_id, "status": body.get("status"),
                        "running": False}
            if once:
                # Retry-After above 0: still running. No `alpha` in the body yet.
                return {"alpha_id": None, "running": True, "retry_after": retry_after}
            time.sleep(retry_after)

    # -- 2. Measurement ------------------------------------------------------

    def fetch_alpha(self, alpha_id):
        """Take the full measurement of an alpha.

        The `is` block holds the in-sample metrics: sharpe, fitness, turnover,
        returns, drawdown, margin, pnl, bookSize, longCount, shortCount,
        startDate, and `checks` is the result of each test. The sub-blocks
        `investabilityConstrained` and `riskNeutralized` are the same metrics
        under other constraints — not used here, but kept in the per-alpha JSON.
        """
        # Right after a simulation completes the platform may answer this GET
        # with a Retry-After header or an empty body while the alpha is still
        # being written (ace_lib.get_simulation_result_json waits on Retry-After
        # the same way). Wait and ask again; if the body is still empty after the
        # last attempt, r.json() raises and the caller records the failure.
        for _ in range(const.SUBMIT_RETRY_ATTEMPTS):
            r = self.guard.request("GET", "/alphas/" + alpha_id)
            if r.headers.get("Retry-After"):
                time.sleep(float(r.headers["Retry-After"]))
            elif not r.text.strip():
                time.sleep(const.SUBMIT_RETRY_WAIT_SECONDS)
            else:
                break
        else:
            r = self.guard.request("GET", "/alphas/" + alpha_id)
        result = r.json()
        is_stats = result.get("is", {})
        return {
            "alpha_id": alpha_id,
            "sharpe": is_stats.get("sharpe"),
            "fitness": is_stats.get("fitness"),
            "turnover": is_stats.get("turnover"),
            "returns": is_stats.get("returns"),
            "drawdown": is_stats.get("drawdown"),
            "margin": is_stats.get("margin"),
            "pnl": is_stats.get("pnl"),
            "book_size": is_stats.get("bookSize"),
            "long_count": is_stats.get("longCount"),
            "short_count": is_stats.get("shortCount"),
            "start_date": is_stats.get("startDate"),
            "checks": is_stats.get("checks", []),
            "raw": result,
        }

    def patch_description(self, alpha_id, description):
        """Attach the description to the alpha.

        The shape of the API is `{"regular": {"description": ...}}` — the key
        `regular_desc` is rejected by the platform (400, "Unexpected property").
        """
        r = self.guard.request(
            "PATCH", "/alphas/" + alpha_id,
            json={"regular": {"description": description}},
        )
        return r.status_code

    def check_submission(self, alpha_id):
        """Ask the platform whether this alpha can be submitted.

        Endpoint: GET /alphas/{alpha_id}/check. Returns:
          {"checks": [...], "failed": [...], "submittable": bool}

        The rule of the platform: an alpha CANNOT be submitted if any of its
        test results is marked as "FAIL" (how_to_use.py), and `result` is one of
        `PASS`, `FAIL`, `PENDING`, `WARNING`.

        This endpoint is not the same as `is.checks` (from GET /alphas/{id}):
        `is.checks` are the in-sample tests, while `/check` is the readiness to
        be submitted — it includes the correlation with production, which needs
        an extra request.

        The endpoint answers with an EMPTY body while the checks are still
        being computed (measured on the platform: HTTP 200, body empty,
        "Retry-After: 1" right after the alpha is created; the full body
        comes a few seconds later). The reference waits on the Retry-After
        header for exactly this reason (ace_lib.get_check_submission), so the
        client does the same: it waits and asks again until the body is
        there. A body that never arrives is a SYSTEM error — the alpha was
        not judged, which is not the same as a failed check.

        A body WITHOUT checks is also a system error, not a pass: the
        reference reads the same shape (`result.json().get("is", 0) == 0`
        means "cannot check", and it returns an empty frame). Reading "no
        check failed" out of an empty check list would submit an alpha
        nobody ever looked at.
        """
        r = self.guard.request("GET", "/alphas/" + alpha_id + "/check")
        for attempt in range(const.SUBMIT_CHECK_RETRY_ATTEMPTS):
            if r.status_code // 100 != 2:
                return {"checks": [], "failed": [], "submittable": None}
            if r.text.strip():
                break
            # The body is empty: the platform asks to be asked again.
            wait = r.headers.get("Retry-After")
            wait = float(wait) if wait else const.SUBMIT_CHECK_RETRY_WAIT_SECONDS
            self._trace(f"       [CHECK] empty body for {alpha_id} "
                        f"(attempt {attempt + 1}/{const.SUBMIT_CHECK_RETRY_ATTEMPTS}) "
                        f"— waiting {wait}s")
            time.sleep(wait)
            r = self.guard.request("GET", "/alphas/" + alpha_id + "/check")
        else:
            # The platform never produced a body: the alpha was NOT judged.
            # That is a system error, not a failed check.
            self._trace(f"       [CHECK] no body for {alpha_id} after "
                        f"{const.SUBMIT_CHECK_RETRY_ATTEMPTS} attempts")
            return {"checks": [], "failed": [], "submittable": None}
        body = r.json()
        checks = body.get("is", {}).get("checks", [])
        if not checks:
            # The body came, but it carries no check: the platform did not
            # judge this alpha. Unknown, not a pass.
            self._trace(f"       [CHECK] no checks in the body for {alpha_id}")
            return {"checks": [], "failed": [], "submittable": None}
        failed = [c.get("name") for c in checks if c.get("result") == "FAIL"]
        return {"checks": checks, "failed": failed, "submittable": not failed}

    # -- 3. Submission -------------------------------------------------------

    def submit_alpha(self, alpha_id):
        """Submit an alpha to the platform and wait for the verdict.

        Endpoint: POST /alphas/{alpha_id}/submit (no body), then poll GET on the
        same URL following the Retry-After header.

        403 means the platform refused: the body carries `is.checks` with the
        reason. 201/202/503/303 mean it has been accepted and is being
        processed: keep polling. 200 means success.

        Returns {"ok": bool, "error": str|None, "failed": [names of failed checks]}.
        The list `failed` comes from the 403 body, to know WHY the alpha was
        refused — the reason can be temporary (no quota left), so it must not be
        treated as "the alpha is broken".
        """
        url = "/alphas/" + alpha_id + "/submit"
        r = self.guard.request("POST", url)
        if r.status_code == 403:
            return {"ok": False, "error": "rejected",
                    "failed": failed_checks(r), "body": r.text}
        if r.status_code == 429:
            return {"ok": False, "error": "throttled",
                    "failed": [], "body": r.text}
        if r.status_code not in (200, 201, 202, 303, 503):
            return {"ok": False, "error": f"HTTP {r.status_code}",
                    "failed": [], "body": r.text}

        while True:
            p = self.guard.request("GET", url)
            if p.status_code == 200:
                body = p.json() if p.text.strip() else {}
                # An empty body with 200 is still a success: the platform took
                # the alpha and gives no detail.
                return {"ok": True, "error": None, "failed": [], "body": body}
            if p.status_code == 403:
                return {"ok": False, "error": "rejected",
                        "failed": failed_checks(p), "body": p.text}
            if p.status_code == 429:
                return {"ok": False, "error": "throttled",
                        "failed": [], "body": p.text}
            retry_after = float(p.headers.get("Retry-After", 0))
            if retry_after == 0 and p.status_code // 100 == 2:
                # 2xx without a clear verdict: treat it as accepted.
                return {"ok": True, "error": None, "failed": [],
                        "body": p.json() if p.text.strip() else {}}
            time.sleep(max(retry_after, 1.0))


def failed_checks(response):
    """The names of the FAIL checks in the body of a 403 response.

    The 403 body has the shape {"is": {"checks": [...]}}, the same shape as
    the body of `GET /alphas/{id}/check`. Each check has a `name` and a
    `result`.
    """
    try:
        checks = response.json().get("is", {}).get("checks", [])
    except ValueError:
        return []
    return [c.get("name") for c in checks if c.get("result") == "FAIL"]


def simulation_id(progress_url):
    """The id of a simulation, taken from its progress url.

    The progress url of a simulation is
    `https://api.worldquantbrain.com/simulations/<id>`, so the id is its
    last path segment. The id is what ties a POST to its poll: the POST
    does not know the alpha yet and the poll does not know the payload, so
    without the simulation id the two lines of one alpha cannot be matched
    in the trace.
    """
    if not progress_url:
        return "-"
    return progress_url.rstrip("/").rsplit("/", 1)[-1]


def is_quota_rejection(failed):
    """Is this 403 a missing quota (system error) or a policy change?

    Only `REGULAR_SUBMISSION` means the quota is gone. Every other check in
    a 403 body is a policy the platform has changed since we checked — the
    alpha is good but no longer fits the current policy.

    A check that fits neither group counts as a policy change too, because the
    default "system error" would make us spend tomorrow's quota on
    alphas that cannot be submitted. This function protects the alphas.
    """
    return const.SUBMIT_QUOTA_CHECK_NAME in failed


def is_broken_metrics(sharpe, turnover):
    """Check if metrics are broken: NaN sharpe or missing turnover.

    These are system errors (measurement incomplete), not verdicts on the alpha.
    """
    return (sharpe is not None and not math.isfinite(sharpe)) or turnover is None
