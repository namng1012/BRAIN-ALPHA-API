"""The calls to the platform: simulate, poll, measure.

One class holds every HTTP call of the simulation pipeline. The reason it is
a class and not a bag of functions: every call needs the same three things —
the session guard (so a 401 re-logs in once), the trace file (so the run
leaves a readable log) and the counters of the platform's throttling (a
property of the whole run, not of one slot).

There is NO submit call here and NO /check call: the project simulates and
measures; the operator submits the candidates by hand on the web.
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
    """Every call the simulation pipeline makes to the platform.

    `guard` is the SessionGuard: every request goes through it, so a session
    that dies during the run is re-logged in exactly once and the request is
    tried again.

    `trace` is called with one line of text to append it to the trace file.
    """

    def __init__(self, guard, trace=None):
        self.guard = guard
        self._trace = trace or (lambda text: None)
        # How many times the platform throttled a simulation POST with 429.
        # The counter lives here because the concurrency limit of the
        # platform is a property of the whole run, not of one slot.
        #
        # There is no "waited" counter any more: the refusal is given back
        # to the caller at once, so the POST itself does not wait. The run
        # waits for room by NOT posting — the ceiling it learned keeps it
        # under the limit of the platform.
        self.sim_429_count = 0
        self._lock = threading.Lock()

    # -- 1. Simulation -------------------------------------------------------

    def post_simulation(self, payload) -> requests.Response:
        """POST one payload to /simulations, retrying on HTTP errors.

        The retry follows the reference (ace_lib.simulation_progress): an HTTP
        error waits SUBMIT_RETRY_WAIT_SECONDS and is tried again, at most
        SUBMIT_RETRY_ATTEMPTS times.
        A logical error of the platform (status ERROR) is not handled here —
        it shows up during polling.

        A 4xx that is not 429 is PERMANENT: the platform is refusing this
        payload, and the same payload will be refused again (measured on the
        platform, 2026-11-28: HTTP 400 "Neutralization CROWDING is not
        available for instrument type EQUITY, region AMR"). Retrying it
        waits SUBMIT_RETRY_WAIT_SECONDS twice for an answer that cannot
        change, so the run loses a minute on an alpha that is already dead.
        A 5xx is the opposite: the platform is unwell, not the payload, so
        it is still retried.

        429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED is NOT retried here: it is
        the platform's concurrency limit (measured at 8 simultaneous
        simulations, 2026-11-26), and the answer to it is to stop POSTing
        until the platform has room again — not to POST again into a
        platform that just said it is full. The refusal is given back to the
        caller, which lowers the ceiling of the run and puts the payload
        back on the queue.

        The refusal used to be retried here, twice, 60 s apart. That was
        wrong twice over: the ceiling of the run was only lowered after the
        last of the three attempts — two minutes later, when the simulations
        that had been holding the platform had often finished, so the
        number the ceiling was learned from was no longer the number the
        platform was holding. The ceiling walked down one step per refusal
        (measured 2026-12-06: 8 → 7 → 6 → 5 → 4 → 3 for a platform that
        held 3). And the retry cost the run two minutes of waiting per
        refused alpha, on top of the requeue.

        The 429s are counted: the platform's concurrency limit is a number the
        stress test has to be able to report (how many times the client was
        throttled), and the counter is the only place that knows it — the
        response does not say how many refusals came before it.
        """
        r: requests.Response
        for attempt in range(const.SUBMIT_RETRY_ATTEMPTS + 1):
            r = self.guard.request("POST", "/simulations", json=payload)
            if r.status_code // 100 == 2:
                return r
            if r.status_code == 401:
                return r  # the guard already re-logged in or marked itself dead
            if r.status_code == 429 and "CONCURRENT_SIMULATION_LIMIT_EXCEEDED" in r.text:
                with self._lock:
                    self.sim_429_count += 1
                    count = self.sim_429_count
                self._trace(f"       [429] simulation throttled "
                            f"(CONCURRENT_SIMULATION_LIMIT_EXCEEDED) — refusal #{count}")
                # The refusal goes back to the caller at once: the caller is
                # the one that knows how many simulations the platform is
                # holding, and that is the number the ceiling has to be
                # learned from. Waiting here would make the caller learn it
                # from a number that has moved on.
                return r
            if 400 <= r.status_code < 500:
                # Permanent: the platform refuses this payload. A second
                # attempt would be the same refusal, so the answer is given
                # back as it is.
                return r
            if attempt < const.SUBMIT_RETRY_ATTEMPTS:
                time.sleep(const.SUBMIT_RETRY_WAIT_SECONDS)
            else:
                return r
        raise AssertionError("unreachable: the retry loop always runs at least once")

    def post_multi_simulation(self, payloads) -> requests.Response:
        """POST a LIST of payloads to /simulations as ONE multi-simulation.

        The platform takes a JSON array of 2..10 simulation objects and runs
        them as one batch (the reference: ace_lib.simulate_alpha_list). A
        body of ONE element is refused with HTTP 400, so a batch carries at
        least `MULTI_SIM_MIN_BATCH` alphas.

        The LOCKED settings of a batch are the caller's business: every
        payload of the list must carry the SAME region and delay (see
        `Functions/constants.py::MULTI_SIMULATION_MODES`).

        The error semantics are EXACTLY the ones of `post_simulation`, and
        that is the point: a batch is refused the same way a single
        simulation is refused, so the dispatcher learns the ceiling of the
        platform from the same wave machinery.

        - A 429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED is NOT retried here:
          the refusal goes back to the caller at once, and the caller lowers
          the ceiling of the run and puts the WHOLE batch back on the queue.
        - A 4xx that is not 429 is permanent: the same list is refused
          again, so retrying it only waits for an answer that cannot change.
        - A 5xx is the platform being unwell, so it is retried.

        Returns the response of the platform. The caller reads the Location
        header: it is the progress url of the PARENT simulation.
        """
        r: requests.Response
        for attempt in range(const.SUBMIT_RETRY_ATTEMPTS + 1):
            r = self.guard.request("POST", "/simulations", json=payloads)
            if r.status_code // 100 == 2:
                return r
            if r.status_code == 401:
                return r  # the guard already re-logged in or marked itself dead
            if r.status_code == 429 and "CONCURRENT_SIMULATION_LIMIT_EXCEEDED" in r.text:
                with self._lock:
                    self.sim_429_count += 1
                    count = self.sim_429_count
                self._trace(f"       [429] multi-simulation throttled "
                            f"(CONCURRENT_SIMULATION_LIMIT_EXCEEDED) — refusal #{count}")
                return r
            if 400 <= r.status_code < 500:
                return r
            if attempt < const.SUBMIT_RETRY_ATTEMPTS:
                time.sleep(const.SUBMIT_RETRY_WAIT_SECONDS)
            else:
                return r
        raise AssertionError("unreachable: the retry loop always runs at least once")

    def poll_multi_simulation(self, progress_url, once=False, timeout=None,
                              budget=None):
        """Poll the PARENT simulation of a multi-simulation until it is done.

        The parent is the simulation of the BATCH: its progress url is the
        absolute URL of the Location header of the POST. The parent does
        NOT carry an alpha of its own — it carries the LIST of its children,
        the simulation ids of the alphas of the batch. Those children are
        polled one by one afterwards (`fetch_child_alpha`).

        The state machine is the one of `poll_simulation`: Retry-After above
        0 means the batch is still running, 0 means it is done. The result
        says:

        - `children`: the list of the simulation ids of the batch (empty when
          the parent reported an error and no child was ever started);
        - `running`: the batch is still running on the platform;
        - `alive`: the batch still holds a slot of the platform — the
          caller has to cancel it before it takes new work, or every new
          batch of the run pays for it with a 429;
        - `error`: why the batch has no children.

        A batch whose parent failed may still have children: the platform
        cancels the other children of the batch when one of them dies
        (measured behaviour of the platform — a child that fails takes the
        whole batch with it). The children are still polled, so the alphas
        that DID survive are not lost.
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
                return {"children": [], "alpha_id": None, "error": "timeout",
                        "running": False, "alive": True}
            if r.status_code == 401:
                if not self.guard.refresh(observed):
                    return {"children": [], "alpha_id": None,
                            "error": "session lost while polling",
                            "running": False, "alive": True}
                continue
            if r.status_code // 100 != 2:
                if r.status_code == 503 and not r.headers.get("Retry-After"):
                    return {"children": [], "alpha_id": None, "error": "timeout",
                            "running": False, "alive": True}
                if r.status_code == 404:
                    return {"children": [], "alpha_id": None,
                            "error": "simulation gone (HTTP 404)",
                            "running": False, "alive": False}
                if once:
                    return {"children": [], "alpha_id": None,
                            "error": f"HTTP {r.status_code}",
                            "running": False, "alive": True}
                # The platform is unwell. The wait has to fit inside what is
                # left of the budget, and the budget has to be checked: a
                # parent that answers 5xx for ever must not hold the slot
                # for ever.
                wait = const.SUBMIT_RETRY_WAIT_SECONDS
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return {"children": [], "alpha_id": None,
                                "error": "poll budget exceeded",
                                "running": False, "alive": True}
                    wait = min(wait, remaining)
                time.sleep(wait)
                continue
            retry_after = retry_after_seconds(r.headers)
            if retry_after == 0:
                if not r.text.strip():
                    return {"children": [], "alpha_id": None, "error": "empty poll body",
                            "running": False, "alive": True}
                body = r.json()
                children = body.get("children") or []
                self._trace(f"       [POLL] multi done status={body.get('status')} "
                            f"children={len(children)} "
                            f"sim={simulation_id(progress_url)}")
                if body.get("status") == "ERROR" and not children:
                    return {"children": [], "alpha_id": None, "error": body,
                            "running": False, "alive": False}
                if not children:
                    return {"children": [], "alpha_id": None,
                            "error": "multi-simulation produced no child",
                            "running": False, "alive": False}
                return {"children": list(children), "alpha_id": None,
                        "status": body.get("status"), "running": False, "alive": False}
            if once:
                return {"children": [], "alpha_id": None, "running": True,
                        "retry_after": retry_after, "alive": True}
            wait = retry_after
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return {"children": [], "alpha_id": None, "error": "poll budget exceeded",
                            "running": False, "alive": True}
                wait = min(wait, remaining)
            time.sleep(wait)
            if deadline is not None and time.monotonic() > deadline:
                return {"children": [], "alpha_id": None, "error": "poll budget exceeded",
                        "running": False, "alive": True}

    def fetch_child_alpha(self, child_id):
        """Take the alpha id of ONE child of a multi-simulation.

        Endpoint: GET /simulations/{child_id}. The answer carries the alpha
        the child produced, or none.

        A child that produced no alpha is NOT a lost alpha: the platform
        cancels the other children of the batch when one of them dies, so a
        child can be CANCELLED because of a sibling. The caller writes the
        row of that child — the row says what happened to it — and the
        children that DID produce an alpha are still measured.

        Returns {"alpha_id": ..., "status": ..., "error": ...}. `alpha_id` is
        None when the child produced no alpha.
        """
        r = self.guard.request("GET", "/simulations/" + child_id)
        if r.status_code == 404:
            return {"alpha_id": None, "status": "GONE",
                    "error": "child simulation gone (HTTP 404)"}
        if r.status_code // 100 != 2:
            return {"alpha_id": None, "status": None,
                    "error": f"HTTP {r.status_code}"}
        body = r.json()
        status = body.get("status")
        alpha_id = body.get("alpha")
        if not alpha_id:
            return {"alpha_id": None, "status": status,
                    "error": f"child simulation produced no alpha (status={status})"}
        return {"alpha_id": alpha_id, "status": status, "error": None}

    def cancel_simulation(self, progress_url):
        """Cancel a simulation the platform is not going to finish.

        Endpoint: DELETE /simulations/{id}. The platform answers 200 on
        success and the simulation is gone: a GET of the same url answers
        404 afterwards (measured on the platform, 2026-11-17, on the two
        simulations that were parked at `progress: 0.1`).

        Why cancel and not just walk away: a simulation that the platform
        keeps in its queue occupies one of its concurrency slots (the limit
        is 8, measured 2026-11-26) until it finishes or is evicted. Walking away from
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

        The result says whether the simulation is STILL ALIVE on the platform
        (`alive`), because that decides what the caller has to do with it: a
        simulation that is still alive holds one of the platform's
        concurrency slots, so the caller must cancel it before it takes a
        new payload — otherwise the platform's slot count grows past its
        limit and every new simulation is refused with a 429. A simulation
        that is over (it produced an alpha, it failed, or the platform
        deleted it) holds no slot any more.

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
                # The simulation keeps running on the platform — it is still
                # ALIVE, so it still holds a slot of the platform.
                return {"alpha_id": None, "error": "timeout", "running": False,
                        "alive": True}
            if r.status_code == 401:
                # The session died. Re-login once, then poll OUR OWN url again.
                # `observed` is the count before the request: it tells the guard
                # whether another slot already replaced the session in the
                # meantime, in which case no new login is needed.
                if not self.guard.refresh(observed):
                    return {"alpha_id": None, "error": "session lost while polling",
                            "running": False, "alive": True}
                continue
            if r.status_code // 100 != 2:
                # 503 without a Retry-After means the platform gave up on the
                # request (the simulation is still running on its side). It is
                # a system error of THIS attempt, not of the alpha: the
                # simulation keeps running, so the alpha is not lost — but the
                # poll has to give up rather than spin.
                if r.status_code == 503 and not r.headers.get("Retry-After"):
                    return {"alpha_id": None, "error": "timeout", "running": False,
                            "alive": True}
                if r.status_code == 404:
                    # The simulation is GONE: the platform deleted it (a
                    # cancelled simulation answers 404 on every later poll —
                    # measured on the platform, 2026-11-17). Polling it
                    # again would spin until the budget is spent, on a
                    # simulation that will never answer. The slot is given
                    # back at once.
                    return {"alpha_id": None, "error": "simulation gone (HTTP 404)",
                            "running": False, "alive": False}
                if once:
                    return {"alpha_id": None, "error": f"HTTP {r.status_code}",
                            "running": False, "alive": True}
                # The platform is unwell: the wait has to fit inside what is
                # left of the budget, and the budget has to be checked — a
                # simulation that answers 5xx for ever must not hold the slot
                # for ever.
                wait = const.SUBMIT_RETRY_WAIT_SECONDS
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return {"alpha_id": None, "error": "poll budget exceeded",
                                "running": False, "alive": True}
                    wait = min(wait, remaining)
                time.sleep(wait)
                continue
            retry_after = retry_after_seconds(r.headers)
            if retry_after == 0:
                if not r.text.strip():
                    # The platform answered 200 with an empty body: the poll
                    # has no verdict to give. It is a system error of this
                    # attempt, not a verdict on the alpha — and it must not
                    # raise, or the slot thread dies with it. The simulation
                    # is still alive on the platform: it holds a slot.
                    return {"alpha_id": None, "error": "empty poll body",
                            "running": False, "alive": True}
                body = r.json()
                # The simulation is over: the platform says what it produced.
                # The line is the measurement of how long the whole cycle took
                # — POST, queue, backtest — which is the number a reader needs
                # to judge the throughput of a run.
                self._trace(f"       [POLL] done status={body.get('status')} "
                            f"alpha={body.get('alpha')} "
                            f"sim={simulation_id(progress_url)}")
                if body.get("status") == "ERROR":
                    return {"alpha_id": None, "error": body, "running": False,
                            "alive": False}
                alpha_id = body.get("alpha")
                if not alpha_id:
                    # The simulation finished without producing an alpha
                    # (alpha == 0). There is nothing to recover — it failed, and
                    # it is not simulated again.
                    return {"alpha_id": None, "error": "simulation produced no alpha",
                            "running": False, "alive": False}
                return {"alpha_id": alpha_id, "status": body.get("status"),
                        "running": False, "alive": False}
            if once:
                # Retry-After above 0: still running. No `alpha` in the body yet.
                return {"alpha_id": None, "running": True, "retry_after": retry_after,
                        "alive": True}
            # The wait is CAPPED by what is left of the budget. A Retry-After
            # of 53 minutes (the platform answered 429 with "Retry-After:
            # 3191" — measured 2026-11-13) would sleep the slot past its own
            # deadline: the budget is checked AFTER the wait, so the sleep has
            # to fit inside it or the poll overruns the budget it was given.
            wait = retry_after
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return {"alpha_id": None, "error": "poll budget exceeded",
                            "running": False, "alive": True}
                wait = min(wait, remaining)
            time.sleep(wait)
            if deadline is not None and time.monotonic() > deadline:
                # The platform has had the whole budget and the simulation is
                # still not done. The poll gives up: it is not going to
                # answer, and a slot that waits for it is a slot that is
                # lost for the rest of the run. The simulation is still alive
                # on the platform — it holds a slot until it is cancelled.
                return {"alpha_id": None, "error": "poll budget exceeded",
                        "running": False, "alive": True}

    # -- 2. Measurement ------------------------------------------------------

    def fetch_alpha(self, alpha_id):
        """Take the full measurement of an alpha.

        The `is` block holds the in-sample metrics: sharpe, fitness, turnover,
        returns, drawdown, margin, pnl, bookSize, longCount, shortCount,
        and `startDate`. `train` and `test` are the two halves of it, read
        here for their fitness only (`fitness_train`, `fitness_test`). The
        sub-blocks `investabilityConstrained` and `riskNeutralized` are the
        same metrics under other constraints — not used here, but kept in
        the per-alpha JSON.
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
        #
        # The status of the LAST answer is kept, because the loop can end
        # without a verdict for two different reasons — the platform
        # refused, or the platform answered 200 while the alpha was still
        # being written — and the message has to tell them apart.
        last_status = None
        last_body = ""
        for attempt in range(const.SUBMIT_RETRY_ATTEMPTS + 1):
            r = self.guard.request("GET", "/alphas/" + alpha_id)
            last_status = r.status_code
            last_body = r.text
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
            if last_status is not None and last_status // 100 == 2:
                # The platform did NOT refuse: it answered 200 and the alpha
                # was still being written. Saying "answered HTTP 200 after
                # N attempts" would report a success as a refusal.
                raise MeasurementError(
                    f"GET /alphas/{alpha_id} answered HTTP {last_status} but the body "
                    f"was not ready after {const.SUBMIT_RETRY_ATTEMPTS + 1} attempts — "
                    f"the alpha is still being written on the platform.")
            raise MeasurementError(
                f"GET /alphas/{alpha_id} answered HTTP {last_status} after "
                f"{const.SUBMIT_RETRY_ATTEMPTS + 1} attempts: "
                f"{last_body[:200]}")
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
            # `train` and `test` are the two halves of `is` (their pnl adds
            # up to it): `train` is what the alpha was built on and `test`
            # is the last year (`testPeriod`). Their fitness is what the
            # stability gate of the dispatcher asks for. Read defensively:
            # a payload without them gives None, which the gate treats as
            # not passing.
            "fitness_train": (result.get("train") or {}).get("fitness"),
            "fitness_test": (result.get("test") or {}).get("fitness"),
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


def is_concurrent_limit(response):
    """Is this the refusal of the platform's concurrency limit?

    The platform answers HTTP 429 with the body
    `{"detail": "CONCURRENT_SIMULATION_LIMIT_EXCEEDED"}` when it is already
    holding as many simulations as it can (measured on the platform,
    2026-11-17 and 2026-11-26). It is not an error of the payload: the
    same payload is accepted once the platform has room again.
    """
    return (response.status_code == 429
            and "CONCURRENT_SIMULATION_LIMIT_EXCEEDED" in response.text)


def is_broken_metrics(sharpe, turnover):
    """Check if metrics are broken: NaN sharpe or missing turnover.

    These are system errors (measurement incomplete), not verdicts on the alpha.
    """
    return (sharpe is not None and not math.isfinite(sharpe)) or turnover is None
