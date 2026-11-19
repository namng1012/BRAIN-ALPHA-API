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


class MeasurementError(Exception):
    """The platform did not deliver the measurement of an alpha.

    The alpha exists (it has an id, the simulation finished), but the GET
    of its metrics did not come back as the alpha JSON: the request was
    throttled, the server answered an error, or the body was not JSON at
    all.

    It is a SYSTEM error of the platform, not a verdict on the alpha — the
    alpha may be perfectly good, the client just never read it. The
    dispatcher catches it and writes the alpha down with its id and without
    numbers, so that the reader knows the alpha is there and unmeasured.
    """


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

    def cancel_simulation(self, progress_url):
        """Cancel a simulation the platform is not going to finish.

        Endpoint: DELETE /simulations/{id}. The platform answers 200 on
        success and the simulation is gone: a GET of the same url answers
        404 afterwards (measured on the platform, 2026-11-17, on the two
        simulations that were parked at `progress: 0.1`).

        Why cancel and not just walk away: a simulation that the platform
        keeps in its queue occupies one of its concurrency slots (the limit
        is 7, measured) until it finishes or is evicted. Walking away from
        a stuck simulation therefore does not only lose that one alpha — it
        also makes every NEW simulation of the run pay for it with a 429
        CONCURRENT_SIMULATION_LIMIT_EXCEEDED.

        The return value is the HTTP status: 200 = cancelled, 404 = it was
        already gone (nothing to cancel), anything else = the platform did
        not cancel it. The caller writes the status down either way: a
        cancellation that failed is a fact the reader needs.
        """
        r = self.guard.request("DELETE", progress_url)
        self._trace(f"       [CANCEL] {simulation_id(progress_url)} -> HTTP "
                    f"{r.status_code}")
        return r.status_code

    def poll_simulation(self, progress_url, once=False, timeout=None,
                        budget=None):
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

        `budget` is how long the WHOLE loop may last. The platform can park a
        simulation at `progress: 0.1` for ever (measured 2026-11-17), and
        such a simulation holds the slot that is polling it for ever: the
        loop has no end, so the slot has no end. The budget is the end of
        the loop — when it is spent the poll gives up and says so, so the
        caller can cancel the simulation and take the slot back.

        The budget is checked AFTER a poll that says "still running", not
        before the request: a simulation that is already done must be read
        out even when its budget is spent. Otherwise a simulation that
        finished just after its deadline would be thrown away with its
        alpha still on the platform.
        """
        deadline = None
        if budget is not None:
            deadline = time.monotonic() + budget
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
                if r.status_code == 404:
                    # The simulation is GONE: the platform deleted it (a
                    # cancelled simulation answers 404 on every later poll —
                    # measured on the platform, 2026-11-17). Polling it
                    # again would spin until the budget is spent, on a
                    # simulation that will never answer. The slot is given
                    # back at once.
                    return {"alpha_id": None, "error": "simulation gone (HTTP 404)",
                            "running": False}
                if once:
                    return {"alpha_id": None, "error": f"HTTP {r.status_code}",
                            "running": False}
                time.sleep(const.SUBMIT_RETRY_WAIT_SECONDS)
                continue
            retry_after = retry_after_seconds(r.headers)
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
            if deadline is not None and time.monotonic() > deadline:
                # The platform has had the whole budget and the simulation is
                # still not done. The poll gives up: it is not going to
                # answer, and a slot that waits for it is a slot that is
                # lost for the rest of the run.
                return {"alpha_id": None, "error": "poll budget exceeded",
                        "running": False}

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
        # the same way). Wait and ask again.
        #
        # The status code decides what to do, and it is checked BEFORE the
        # body: a throttled answer (429) and a server error (5xx) carry a
        # body of their own, and a body that is not the alpha JSON makes
        # r.json() raise "Expecting value: line 1 column 1 (char 0)" — the
        # alpha would then be written down as a broken measurement when the
        # platform had simply refused to answer. Both are system errors of
        # THIS attempt, so they are waited out and asked again.
        for attempt in range(const.SUBMIT_RETRY_ATTEMPTS + 1):
            r = self.guard.request("GET", "/alphas/" + alpha_id)
            if r.status_code // 100 == 2:
                if r.headers.get("Retry-After"):
                    # The alpha is still being written. The wait is capped
                    # for the same reason as the one below: a Retry-After
                    # of 3191 seconds would hold the slot for 53 minutes.
                    wait = min(retry_after_seconds(r.headers,
                                                   const.SUBMIT_FETCH_MAX_WAIT_SECONDS),
                               const.SUBMIT_FETCH_MAX_WAIT_SECONDS)
                    time.sleep(wait)
                    continue
                if not r.text.strip():
                    # HTTP 200 with an empty body: the alpha is still being
                    # written. The platform asks to be asked again.
                    time.sleep(const.SUBMIT_RETRY_WAIT_SECONDS)
                    continue
                break
            # Not a 2xx: the platform refused. 429 carries a Retry-After
            # (how long the rate limit lasts), the other errors do not.
            # The wait is capped: the platform has answered 429 with a
            # Retry-After of 3191 seconds (53 minutes), and a slot that
            # slept that long would block the whole run on one request.
            wait = retry_after_seconds(r.headers,
                                       const.SUBMIT_RETRY_WAIT_SECONDS)
            wait = min(wait, const.SUBMIT_FETCH_MAX_WAIT_SECONDS)
            self._trace(f"       [FETCH] {alpha_id} -> HTTP {r.status_code} "
                        f"(attempt {attempt + 1}/{const.SUBMIT_RETRY_ATTEMPTS + 1}) "
                        f"— waiting {wait}s")
            time.sleep(wait)
        else:
            # The last attempt still failed: the body is not the alpha.
            # r.json() would raise on it, and the exception would travel to
            # the dispatcher as a broken measurement. The status is raised
            # instead, so the caller can tell what the platform said.
            raise MeasurementError(
                f"GET /alphas/{alpha_id} answered HTTP {r.status_code} after "
                f"{const.SUBMIT_RETRY_ATTEMPTS + 1} attempts: "
                f"{r.text[:200]}")
        try:
            result = r.json()
        except ValueError as exc:
            raise MeasurementError(
                f"GET /alphas/{alpha_id} answered a body that is not JSON: {exc}") from exc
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

        The status is traced: a refused PATCH (400, 429) leaves the alpha on
        the platform without a description while the run carries on as if it
        had one. That has to be visible, not silent.
        """
        r = self.guard.request(
            "PATCH", "/alphas/" + alpha_id,
            json={"regular": {"description": description}},
        )
        self._trace(f"       [PATCH] {alpha_id} -> HTTP {r.status_code}")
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
                self._trace(f"       [CHECK] {alpha_id} -> HTTP {r.status_code} "
                            f"— endpoint unreachable, alpha not judged")
                return {"checks": [], "failed": [], "submittable": None}
            if r.text.strip():
                break
            # The body is empty: the platform asks to be asked again.
            wait = retry_after_seconds(r.headers,
                                       const.SUBMIT_CHECK_RETRY_WAIT_SECONDS)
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

    def verify_submitted(self, alpha_id):
        """Check the platform's OWN metadata that the alpha is really submitted.

        Endpoint: GET /alphas/{alpha_id}. Returns:
          {"verified": bool, "status": str|None, "stage": str|None,
           "date_submitted": str|None}

        Why this is a separate call: the HTTP answer of the submit endpoint
        is NOT the verdict. `POST /alphas/{id}/submit` answers 201, 202, 303
        and even 503 when the submission is only QUEUED, and the long poll
        `GET /alphas/{id}/submit` answers 200 as soon as the platform takes
        the request — none of that says the alpha is on the platform. The
        alpha's own record does: an alpha that was really submitted reads
        `status == "ACTIVE"`, `dateSubmitted` set and `stage == "OS"` (the
        three fields the community reports of 2026-08-30 name).

        `stage` moves from "IS" to "OS" because an alpha that is not
        submitted has only its in-sample side; the out-of-sample side exists
        once it is submitted.

        A body that cannot be read is NOT a verification: `verified` is then
        False, and the caller keeps the alpha for another day rather than
        writing down a success nobody checked.
        """
        r = self.guard.request("GET", "/alphas/" + alpha_id)
        if r.status_code // 100 != 2 or not r.text.strip():
            self._trace(f"       [VERIFY] {alpha_id} -> HTTP {r.status_code} "
                        f"— alpha chưa xác minh được")
            return {"verified": False, "status": None, "stage": None,
                    "date_submitted": None}
        try:
            body = r.json()
        except ValueError:
            return {"verified": False, "status": None, "stage": None,
                    "date_submitted": None}
        status = body.get("status")
        stage = body.get("stage")
        date_submitted = body.get("dateSubmitted")
        verified = (status == "ACTIVE"
                    and date_submitted is not None
                    and stage == "OS")
        self._trace(f"       [VERIFY] {alpha_id} -> status={status} "
                    f"stage={stage} dateSubmitted={'yes' if date_submitted else 'no'}"
                    f"{' — ACTIVE/OS' if verified else ''}")
        return {"verified": verified, "status": status, "stage": stage,
                "date_submitted": date_submitted}

    def submit_alpha(self, alpha_id, timeout=None):
        """Submit an alpha to the platform and wait for the verdict.

        Endpoint: POST /alphas/{alpha_id}/submit (no body), then poll GET on the
        same URL following the Retry-After header.

        403 means the platform refused: the body carries `is.checks` with the
        reason. 201/202/503/303 mean it has been accepted and is being
        processed: keep polling. 200 means success.

        The POST does NOT follow redirects. `requests` follows them by
        default, and that breaks the submit in two ways: it turns the POST
        into a GET (so the second request is not a submit at all), and the
        `Location` of a 303 has been observed with a scheme and a port that
        do not belong to the API (`http://` on port 443) — a redirect to
        another host also takes the session cookie with it. Measured on a
        local server that answers 303: with the default the client made a
        second GET on the redirect target and never saw the 303 at all, so
        the branch that handles it was dead code. The redirect is therefore
        NOT followed: the 303 is read as what it is — "the submission is in
        flight" — and the verdict comes from polling the SAME url.

        Returns {"ok": bool, "error": str|None, "failed": [names of failed checks]}.
        The list `failed` comes from the 403 body, to know WHY the alpha was
        refused — the reason can be temporary (no quota left), so it must not be
        treated as "the alpha is broken".

        `timeout` is how long the whole verdict may take. The poll loop is
        bounded by it: the platform answers 503 while the submission is being
        processed, and a platform that keeps answering 503 must not hold a
        submit slot for ever — a slot that never returns blocks the queue and
        the run. It is a budget for the whole loop, not for one request.
        """
        deadline = time.monotonic() + (timeout if timeout is not None
                                       else const.SUBMIT_VERDICT_TIMEOUT_SECONDS)
        url = "/alphas/" + alpha_id + "/submit"
        r = self.guard.request("POST", url, allow_redirects=False)
        if r.status_code == 403:
            return {"ok": False, "error": "rejected",
                    "failed": failed_checks(r), "body": r.text,
                    "permission_denied": is_permission_denied(r)}
        if r.status_code == 429:
            return {"ok": False, "error": "throttled",
                    "failed": [], "body": r.text,
                    "permission_denied": False}
        if r.status_code not in (200, 201, 202, 303, 503):
            return {"ok": False, "error": f"HTTP {r.status_code}",
                    "failed": [], "body": r.text,
                    "permission_denied": False}

        while True:
            if time.monotonic() > deadline:
                # The platform never gave a verdict. The alpha may well have
                # been submitted — the quota is NOT consumed here, because
                # that is decided by the caller on a confirmed success.
                return {"ok": False, "error": "submit verdict timeout",
                        "failed": [], "body": "", "permission_denied": False}
            p = self.guard.request("GET", url)
            if p.status_code == 200:
                body = p.json() if p.text.strip() else {}
                # An empty body with 200 is still a success: the platform took
                # the alpha and gives no detail.
                return {"ok": True, "error": None, "failed": [], "body": body,
                        "permission_denied": False}
            if p.status_code == 403:
                return {"ok": False, "error": "rejected",
                        "failed": failed_checks(p), "body": p.text,
                        "permission_denied": is_permission_denied(p)}
            if p.status_code == 429:
                return {"ok": False, "error": "throttled",
                        "failed": [], "body": p.text,
                        "permission_denied": False}
            retry_after = retry_after_seconds(p.headers)
            if retry_after == 0 and p.status_code // 100 == 2:
                # A 2xx that is NOT 200 is not a verdict: 202 means "accepted,
                # still processing". The absence of a Retry-After does not
                # make it terminal either — the platform simply did not say
                # how long to wait. The alpha's OWN record decides when the
                # submission is done, so the poll keeps asking.
                time.sleep(const.SUBMIT_CHECK_RETRY_WAIT_SECONDS)
                continue
            # The wait never crosses the deadline: the platform's own
            # Retry-After can be far longer than the budget (3191 seconds
            # was measured on the measurement endpoint), and a sleep that
            # outlasts the deadline means the timeout is only noticed after
            # it — the slot is held long past the limit it was given.
            remaining = deadline - time.monotonic()
            wait = min(max(retry_after, 1.0), max(remaining, 1.0))
            time.sleep(wait)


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


def retry_after_seconds(headers, default=0.0):
    """The number of seconds the `Retry-After` header asks the client to wait.

    The header is a number of seconds as a STRING, and the string may be a
    float ("5.0", "0.5") — the platform sends it that way (measured on the
    simulation poll). It may also be an HTTP-date, which RFC 9110 allows
    and which is NOT a number: `float()` on it raises ValueError, and a
    slot that dies on a header it did not expect is a slot that is lost for
    the rest of the run.

    So the header is parsed as a float and, when that fails, the fallback
    (`default`) is used. The fallback is a real interval, never zero: zero
    means "do not wait", and a client that reads an unreadable header as
    "do not wait" turns a slow platform into a hot loop.
    """
    raw = headers.get("Retry-After")
    if raw is None:
        return default
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        return default


def is_permission_denied(response):
    """Is this 403 the platform saying "this account may not do this"?

    Django REST Framework answers a 403 without the permission with a
    `detail` of `permission_denied` — that is NOT the platform refusing the
    alpha, and NOT a policy that changed. It is the endpoint refusing the
    account (observed 2026-06 by the SDK whose notes this follows).

    The distinction matters because of what the run writes down. A 403 that
    names no failed check reads as "the platform changed the rules" — and an
    alpha that is perfectly good gets filed as policy drift, which is the
    one pile nobody has to look at. A permission error is neither: the
    alpha is unknown, so it has to go back into the pile of alphas that are
    still waiting.
    """
    try:
        body = response.json()
    except ValueError:
        return False
    if not isinstance(body, dict):
        return False
    detail = body.get("detail")
    return detail == "permission_denied"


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
