"""Three submit slots running in parallel; a new payload fills a free slot.

The dispatcher owns the three queues, the three slots and the decision
branches. The calls to the platform live in `BrainAPI`, the writing of the
results in `ResultStore`, the quota in `SubmitQuota`, and the session in
`SessionGuard` — this module is only about the order of things.
"""

import json
import threading
import time
from collections import deque
from datetime import datetime

from Functions import constants as const
from Functions.submit.brain_api import (
    BrainAPI,
    MeasurementError,
    is_broken_metrics,
    is_quota_rejection,
    simulation_id,
)
from Functions.display.display import display_reverse_line
from Functions.submit.result_store import ResultStore
from Functions.submit.simulation_registry import SimulationRegistry
from Functions.submit.quota import SubmitQuota


class SubmitDispatcher:
    """Three submit slots running in parallel; a new payload fills a free slot.

    Two payload queues and one poll queue:
    - `queue_reverse`: reverse payloads, highest priority — an original
      alpha that came out with the wrong sign (sharpe < -1.0) makes its
      reverse worth more than a fresh original alpha nobody knows anything
      about.
    - `queue_normal`: original payloads that have not been posted.
    - `poll_queue`: the progress_url of simulations that HAVE been posted —
      they only need polling again, not a new POST. This queue serves the
      recovery after a dead session: the simulation keeps running on the
      server, all that is left is to take its result.

    The dispatcher holds one `SessionGuard` — every request goes through it,
    so a session that dies during the run is re-logged in exactly once and
    the request is tried again.

    `registry` tracks the simulations that have been posted but are not
    finished, so they can be scanned again after a re-login.
    """

    def __init__(self, guard, slots=None, progress_tracker=None, api=None,
                 store=None, quota=None, trace_path=None, submit_log_path=None):
        self.guard = guard
        self.slots = const.SUBMIT_SLOTS if slots is None else slots
        self.queue_reverse = deque()   # priority
        self.queue_normal = deque()
        self.poll_queue = deque()      # already posted, only poll again
        self.registry = SimulationRegistry()
        self.progress_tracker = progress_tracker
        # The progress bar of the run, set by main() once it exists. The
        # dispatcher writes its lines THROUGH it: a plain print() from the
        # slot thread would tear the bar that main() is still drawing.
        self.pbar = None
        # The counter of the submission quota, 4 a day. One instance for the
        # whole run, shared by the three slots — with one counter per slot
        # the total would pass 4.
        self.quota = SubmitQuota() if quota is None else quota
        # Where the results are written, and the calls to the platform.
        self.store = ResultStore() if store is None else store
        self.api = BrainAPI(guard, trace=self._trace_line) if api is None else api
        self.trace_path = trace_path if trace_path is not None else const.SUBMIT_TRACE_LOG_PATH
        self.submit_log_path = (submit_log_path if submit_log_path is not None
                                else const.SUBMIT_LOG_PATH)
        # Set when the guard can no longer get a session: the re-login was
        # already used, or the persona could not be verified. The slots stop
        # and the run ends.
        self.session_dead = False
        # Set when the run was told to stop but the simulations that are
        # already on the platform may still be finished. The dispatcher
        # stops taking NEW payloads and keeps the ones it is working on.
        self._draining = False
        self._lock = threading.Lock()  # protects the file writes of the slots
        self._trace_lock = threading.Lock()  # protects the trace file only
        self._active = 0               # slots currently working on something
        self._recovered = False        # the in-flight recovery ran already
        # The guard tells the dispatcher when a re-login happened, so the
        # event lands in the trace next to the verdicts it affects.
        if hasattr(guard, "refresh_listener"):
            guard.refresh_listener = self._event

    # -- 1. The queues -------------------------------------------------------

    def pending_count(self):
        """Return the total number of payloads pending (not yet taken by a slot).

        Thread-safe: checks the volatile length without lock, since deque
        operations are atomic at the Python level. Used by main() to backpressure
        alpha generation when pending >= SUBMIT_SLOTS.
        """
        return len(self.queue_reverse) + len(self.queue_normal)

    def enqueue(self, item, reverse=False):
        """Put a payload on the queue.

        A payload that arrives after the run was told to stop is refused:
        the simulation it would start is a new simulation, and the
        operator asked for no more of them.
        """
        with self._lock:
            if self._draining:
                return
            (self.queue_reverse if reverse else self.queue_normal).append(item)

    def begin_drain(self):
        """Stop taking new payloads, keep the simulations that are running.

        The stop of a run is not a reason to throw away the alphas that
        are already on the platform: the simulation keeps running there
        and its result is what the operator asked for. So the payloads
        that were never posted are dropped — posting them now would be a
        new simulation the operator did not ask for — and the ones that
        are being polled are left to finish.
        """
        with self._lock:
            self._draining = True
            self.queue_reverse.clear()
            self.queue_normal.clear()

    def _enqueue_poll(self, progress_url):
        """Put a progress_url back on the poll queue, once.

        The same simulation can be put back twice: the recovery sweep and
        the slot that polls it both notice that it is still running. A
        second copy would make two slots poll the same simulation, and the
        registry claim would only let one of them process the alpha — the
        other would waste a slot. The queue is checked under the lock.
        """
        with self._lock:
            if progress_url not in self.poll_queue:
                self.poll_queue.append(progress_url)

    def _take(self):
        """Take the next job: reverse, then normal, then poll.

        The order mirrors how much is known about the value of each job:
        - reverse: it is known to have value (it negates an alpha that came
          out with the wrong sign)
        - normal: a new payload, nothing is known about it yet
        - poll: a simulation that has run, it will finish on its own — all
          that is left is to take its result

        Returns ("payload", item) for a payload, ("poll", progress_url) for a
        progress URL, or None when there is no work left or the session is
        dead.
        """
        if self.session_dead:
            return None
        with self._lock:
            if self._draining:
                # The run was told to stop: no new simulation is posted,
                # but the ones that are already on the platform are still
                # polled to the end.
                if not self.poll_queue:
                    return None
                job = ("poll", self.poll_queue.popleft())
                self._active += 1
                return job
            if self.queue_reverse:
                job_item = self.queue_reverse.popleft()
                # The reverse readable form is printed HERE, not when the
                # original was generated: the reverse is a different alpha,
                # and it only exists from the moment it leaves the priority
                # queue.
                line = display_reverse_line(job_item)
                if line:
                    self._write(line)
                job = ("payload", job_item)
            elif self.queue_normal:
                job = ("payload", self.queue_normal.popleft())
            elif self.poll_queue:
                job = ("poll", self.poll_queue.popleft())
            else:
                return None
            self._active += 1
            return job

    def _write(self, line):
        """Print one line of the dispatcher.

        Through the progress bar when there is one, so the bar that main()
        is drawing is not torn by a line from a slot thread. A plain print()
        would write over the bar and leave it half-drawn.
        """
        pbar = self.pbar
        if pbar is not None:
            pbar.write(line)
        else:
            print(line)

    # -- 2. One slot ---------------------------------------------------------

    def _run_slot(self, item):
        """Run one slot through: POST → poll → measure → PATCH → check → save.

        item = {"payload", "description", "expression", "scope", "source"}.
        Every error branch writes a record with alpha_id=None and carries on,
        the way the reference (ace_lib.simulate_alpha_list) does: one broken
        alpha must not spoil the whole batch.

        A dead session stops everything: the guard has already tried one
        re-login, and if that did not work `guard.dead` is set and the run
        ends.

        `item["progress_url"]` marks a payload the platform has taken. It
        separates the two cases of a dead session: dead before the POST, the
        payload can be simulated again; dead after the POST, the progress URL
        has to be polled again instead of posting a second time.
        """
        # The moment we POST /simulations — written down so the CSV has the
        # real simulate time, even when the alpha dies later while polling.
        simulated_at = self._now()
        alpha_id = None
        try:
            response = self.api.post_simulation(item["payload"])
            # What the platform answered to the POST. It is the one line
            # that tells a stalled run apart from a slow one: a 2xx with a
            # Location means the simulation is running on the server and
            # the client is waiting for it, anything else means the
            # simulation never started.
            # The simulation id is on the line because three slots write to
            # this file at the same time: without the id, the POST of one
            # alpha and the POLL of another cannot be told apart.
            location = response.headers.get("Location")
            self._trace_line(f"       [POST] {item['source']} -> HTTP "
                             f"{response.status_code} "
                             f"location={'yes' if location else 'no'} "
                             f"sim={simulation_id(location)}")
            if self.guard.dead:
                self.session_dead = True
                self._log({"alpha_id": None, "source": item["source"],
                           "error": self._session_dead_reason("session lost — run stopped")})
                return
            if response.status_code == 401:
                # The guard used its re-login and still got a 401: the token
                # was revoked, which cannot be recovered in this run. Stop.
                self.session_dead = True
                self._log({"alpha_id": None, "source": item["source"],
                           "error": self._session_dead_reason(
                               "session expired (401) — run stopped")})
                return
            if response.status_code // 100 != 2:
                reason = (f"POST /simulations thất bại với HTTP {response.status_code}: "
                          f"{response.text[:300]}")
                self._log({"alpha_id": None, "source": item["source"], "error": reason})
                with self._lock:
                    self.store.save_failure(item, simulated_at, reason)
                return
            progress_url = response.headers["Location"]
            # Written into the registry BEFORE the poll, so that a session
            # that dies during the poll still leaves this progress URL
            # behind for the recovery.
            item["progress_url"] = progress_url
            # The simulate time travels with the item: when the recovery
            # sweep takes the simulation over, the row it writes carries the
            # time of the POST, not the time of the recovery.
            item["simulated_at"] = simulated_at
            # The moment of the POST on the monotonic clock: the deadline of
            # THIS simulation is counted from here, not from the moment the
            # drain started. A deadline shared by the whole drain is a
            # deadline relative to the drain, so a simulation posted late is
            # cut early (measured 2026-11-19: two healthy alphas of 9.5 and
            # 6.6 min were cancelled by a 900 s budget that belonged to
            # nobody in particular).
            item["posted_at"] = time.monotonic()
            self.registry.track(progress_url, item)
            # Count the alpha as simulated ONLY after POST succeeds (HTTP 2xx),
            # not when generate produces the expression.
            if self.progress_tracker:
                self.progress_tracker.update_simulated(1)
            # Poll THIS progress URL again. If the session dies while
            # polling, the guard re-logins once and polls the same URL, so
            # the alpha_id of the interrupted simulation is still recovered
            # instead of simulating it again.
            #
            # The budget of the poll is the REST of the life of THIS
            # simulation, counted from its own POST — not a budget shared by
            # the whole run. A shared budget is a budget relative to whoever
            # started the poll, so a simulation posted late is cut early
            # (measured 2026-11-19: two healthy alphas of 9.5 and 6.6 min
            # were cancelled by a deadline that belonged to the drain and not
            # to them). `SUBMIT_POLL_BUDGET_SECONDS` stays as the absolute
            # backstop of the loop itself.
            remaining = (item["posted_at"]
                         + const.SUBMIT_SIMULATION_DEADLINE_SECONDS
                         - time.monotonic())
            # Which deadline ended the poll: the life of this simulation, or
            # the backstop of the loop. The reason has to say it, or the
            # reader cannot tell a simulation that ran out of time from one
            # that the platform stopped answering.
            expired_by = ("thời hạn của riêng nó"
                          if remaining < const.SUBMIT_POLL_BUDGET_SECONDS
                          else "ngân sách poll")
            result = self.api.poll_simulation(
                progress_url,
                timeout=const.SUBMIT_POLL_TIMEOUT_SECONDS,
                budget=min(const.SUBMIT_POLL_BUDGET_SECONDS, max(remaining, 0.01)))
            if self.guard.dead:
                self.session_dead = True
                self._log({"alpha_id": None, "source": item["source"],
                           "error": self._session_dead_reason(
                               "session lost during polling — run stopped")})
                return
            if result["alpha_id"] is None:
                # The simulation ran on the server and produced no alpha. It
                # is NOT simulated again: that would create an extra alpha
                # and waste quota.
                #
                # The claim: whoever takes the simulation out of the registry
                # owns it and writes its row. Without this check the row
                # would be written twice — by this slot and by the run that
                # cancelled the simulation when the drain gave up.
                if not self.registry.complete(progress_url):
                    return
                if result.get("error") == "poll budget exceeded":
                    # The platform had the whole budget and the simulation is
                    # still not done — it is one of the ones the platform
                    # parks at `progress: 0.1` (measured 2026-11-17). The
                    # slot is taken back, and the simulation is cancelled on
                    # the platform: a simulation left in the platform's queue
                    # occupies one of its concurrency slots (the limit is 7)
                    # and makes every new simulation of the run pay for it
                    # with a 429. This is a SYSTEM error, not a verdict on
                    # the alpha — the expression is not what is wrong. But the
                    # simulation is GONE: it was deleted, it never produced
                    # an alpha, and tomorrow the run draws a NEW expression
                    # instead of retrying this one. So the row goes to
                    # failed_submit.csv, not to submitable.csv.
                    status = self.api.cancel_simulation(progress_url)
                    reason = (f"Simulation {expired_by} đã hết hạn "
                              f"({const.SUBMIT_SIMULATION_DEADLINE_SECONDS}s kể từ lúc "
                              f"POST) — nền tảng không hoàn tất trong thời hạn, "
                              f"simulation đã bị huỷ (HTTP {status}). Không có alpha "
                              "nào được tạo ra, ngày mai sẽ sinh expression khác chứ "
                              "không thử lại alpha này.")
                    outcome = "simulation_cancelled"
                elif result.get("error") == "timeout":
                    # The platform stopped answering the poll. The
                    # simulation keeps running on its side, so the alpha
                    # may still be born — it is a SYSTEM error, not a
                    # verdict on the alpha. It goes to submitable.csv
                    # ("try again tomorrow"), not to failed_submit.csv
                    # ("the alpha is wrong").
                    reason = ("Poll simulation timeout — nền tảng không trả kết quả "
                              "trong thời hạn. Simulation vẫn chạy trên server, alpha "
                              "có thể vẫn được tạo; đây là lỗi hệ thống, không phải "
                              "lỗi của alpha. Thử lại ngày mai.")
                    outcome = "submit_error"
                elif result.get("error") == "simulation gone (HTTP 404)":
                    # The simulation is gone from the platform: it was
                    # deleted (by the run that cancelled it, or by the
                    # platform itself). It never produced an alpha, so
                    # there is nothing to submit tomorrow — the row goes to
                    # failed_submit.csv, like every other row without an
                    # alpha_id.
                    reason = ("Simulation không còn trên nền tảng (HTTP 404) — đã bị "
                              "huỷ hoặc bị nền tảng dọn. Không có alpha nào được tạo "
                              "ra, ngày mai sẽ sinh expression khác chứ không thử lại "
                              "alpha này.")
                    outcome = "simulation_cancelled"
                else:
                    reason = f"Simulation không sinh ra alpha: {result.get('error')}"
                    outcome = "simulation_error"
                self._log({"alpha_id": None, "source": item["source"], "error": reason})
                with self._lock:
                    self.store.save_failure(item, simulated_at, reason, outcome=outcome)
                return
            # The claim: this slot owns the alpha it polled itself. When the
            # session died and the recovery sweep took the simulation over,
            # the sweep already owns it — the slot must not process it a
            # second time.
            if not self.registry.complete(progress_url):
                return
            alpha_id = result["alpha_id"]
            self._process_completed(item, alpha_id, simulated_at)
            # If the session has just been refreshed successfully (guard.
            # refresh() returned True inside poll_simulation), this is the
            # moment to recover the running simulations.
            self._maybe_recover()
        except MeasurementError as exc:
            # The alpha exists but its measurement never came back: the
            # platform refused the GET or answered a body that is not the
            # alpha. It is a SYSTEM error, not a verdict on the alpha, and
            # it is NOT the same as a submit error — the check was never
            # asked. Its own outcome says so, so that the reader knows the
            # alpha still has to be measured (and checked) tomorrow.
            self._log({"alpha_id": alpha_id, "source": item["source"], "error": str(exc)})
            with self._lock:
                self.store.save_failure(
                    item, simulated_at,
                    f"Alpha đã được tạo nhưng chưa đo được metrics (lỗi hệ thống): {exc}",
                    outcome="measurement_error", alpha_id=alpha_id)
        except Exception as exc:
            # The alpha must not disappear: it gets a row of its own, with
            # the reason, so that "one row per alpha" holds even when the
            # platform or the network fails in an unexpected place.
            self._log({"alpha_id": alpha_id, "source": item["source"], "error": str(exc)})
            # The measurement, when there is one: the alpha was measured and
            # the failure came later (the check endpoint, the submit). The
            # numbers are real, so the row carries them.
            metrics = item.get("metrics")
            with self._lock:
                if alpha_id is None:
                    self.store.save_failure(item, simulated_at,
                                             f"Lỗi ngoại lệ khi xử lý alpha: {exc}")
                else:
                    # The alpha exists on the platform, so this is a system
                    # error, not a verdict on the alpha: keep its id and put
                    # it in submitable.csv (try again later).
                    self.store.save_failure(item, simulated_at,
                                             f"Alpha đã được tạo nhưng xử lý thất bại (lỗi hệ thống): {exc}",
                                             outcome="submit_error", alpha_id=alpha_id,
                                             metrics=metrics)

    def _run_poll(self, progress_url):
        """Poll a simulation that has been posted but is not finished.

        Used for the simulations that are still running on the server after
        a re-login, and for the ones a slot posted but could not finish
        polling.

        The poll uses `once=True` (a single poll) and not a poll until the
        end: a slot that waits until the simulation is done is occupied for
        the whole wait, while it could be doing something else. That
        simulation is polled again on the next round.
        """
        item = self.registry.get(progress_url)
        result = self.api.poll_simulation(progress_url, once=True)
        if self.guard.dead:
            self.session_dead = True
            return
        if result.get("running"):
            # Still running: back onto the poll queue, tried again later.
            # Wait exactly the Retry-After the platform gave so the poll is
            # not too dense.
            self._enqueue_poll(progress_url)
            time.sleep(result.get("retry_after", const.SUBMIT_RETRY_WAIT_SECONDS))
            return
        # The claim: whoever removes the entry from the registry owns the
        # alpha. The recovery sweep and this poll can see the same finished
        # simulation at the same time — without the claim, the alpha would
        # be measured, checked and submitted twice.
        if not self.registry.complete(progress_url):
            return
        if result["alpha_id"] is None:
            self._log({"alpha_id": None, "source": item["source"],
                       "error": f"simulation failed: {result.get('error')}"})
            return
        self._process_completed(item, result["alpha_id"], item.get("simulated_at"))
        self._maybe_recover()

    # -- 3. The recovery after a dead session --------------------------------

    def _maybe_recover(self):
        """If the session has just been refreshed successfully → recover in-flight.

        The flag `just_refreshed` is set by the guard. It has to be cleared
        after it is handled, so the recovery does not run twice. The
        clearing happens under the lock of the dispatcher: three slots can
        reach this point at the same moment after the re-login, and only one
        of them may start the sweep.
        """
        with self._lock:
            if not self.guard.just_refreshed:
                return
            self.guard.just_refreshed = False
            self._recovered = True
        self._recover_inflight()

    def _recover_inflight(self):
        """After a successful re-login: scan the running simulations again.

        Every simulation still in the registry is polled again with the new
        session:
        - Done (Retry-After == 0, an `alpha` is there) → take the alpha_id,
          the measurement, the submission check, store the result, and mark
          the reverse when the sharpe is below the threshold.
        - Still running (Retry-After above 0) → do NOT block: the
          progress_url goes onto the poll queue so any free slot can
          continue polling it.
        - Failed (status ERROR, alpha == 0) → write the error record, do
          not simulate it again.

        This function does not block the dispatching of new payloads: it
        returns right after the classification, and the "still running" part
        is pushed onto the poll queue.
        """
        for item in self.registry.pending_items():
            progress_url = item.get("progress_url")
            if progress_url is None:
                continue
            result = self.api.poll_simulation(progress_url, once=True)
            if result.get("running"):
                # Still running → onto the poll queue, it does not block the
                # other slots.
                self._enqueue_poll(progress_url)
                continue
            # The claim: the slot that owns the poll of this simulation
            # removes it from the registry, so the alpha is processed once.
            # A slot that is polling the same simulation at the same time
            # loses the claim and does nothing.
            if not self.registry.complete(progress_url):
                continue
            if result["alpha_id"] is None:
                self._log({"alpha_id": None, "source": item["source"],
                           "error": f"recovered simulation failed: {result.get('error')}"})
                continue
            # Done → take the result like any other alpha.
            self._process_completed(item, result["alpha_id"], item.get("simulated_at"))

    # -- 4. The decision on a finished alpha ---------------------------------

    def _attach_description(self, alpha_id, item):
        """Put the description of the alpha on the platform.

        The description is attached to every alpha that is KEPT — the ones
        that go to submitable.csv, passcheck_unsubmitable.csv or
        success_submit.csv — because those are read again on another day,
        and whoever opens the alpha has to see what it is about. An alpha
        that is written off (sharpe below the threshold, check FAIL) is
        never read again, so it is not touched.

        The measurement was taken BEFORE the PATCH, so the description is
        put back into it: the local snapshot in results/alphas/ has to
        show the same description as the platform, or the two contradict
        each other.
        """
        description = item.get("description")
        if not description:
            return
        status = self.api.patch_description(alpha_id, description)
        metrics = item.get("metrics")
        if metrics is not None:
            raw = metrics.get("raw")
            if isinstance(raw, dict):
                raw.setdefault("regular", {})["description"] = description

    def _process_completed(self, item, alpha_id, simulated_at=None):
        """Process an alpha that has an alpha_id: measure → decide → store.

        Used for the alpha that just simulated and for the alpha recovered
        after a re-login — the two only differ in where the alpha_id comes
        from, the rest is exactly the same.

        `simulated_at` is the moment we posted /simulations. For an alpha
        recovered after a dead session that moment lies in an earlier run, so
        it can be None — then `save_results` takes the current time, and the
        platform's `alpha_created_at` is the reference to compare it with.

        The decision branches:
          sharpe < -1.0               → failed, the reverse goes to the front
          -1.0 ≤ sharpe ≤ 1.0         → failed
          sharpe > 1.0, check fail    → potential (the alpha itself is wrong)
          sharpe > 1.0, no quota      → submitable (a system error)
          sharpe > 1.0, submit 200    → success
          sharpe > 1.0, submit 403 quota     → submitable (a system error)
          sharpe > 1.0, submit 403 policy    → passcheck_unsubmitable
          sharpe > 1.0, submit 429    → submitable (a system error)
        """
        try:
            metrics = self.api.fetch_alpha(alpha_id)
        except MeasurementError as exc:
            # The measurement never came back. The alpha exists but is
            # unmeasured, so there is nothing to decide about it — it goes
            # to submitable.csv with its own outcome, which says "not
            # measured yet" and not "measured and blocked".
            # It is KEPT, so it carries its description: it is read again
            # on another day, and whoever opens it has to see what it is.
            self._attach_description(alpha_id, item)
            self._log({"alpha_id": alpha_id, "source": item["source"],
                       "error": str(exc)})
            with self._lock:
                self.store.save_failure(
                    item, simulated_at,
                    f"Alpha đã được tạo nhưng chưa đo được metrics (lỗi hệ thống): {exc}",
                    outcome="measurement_error", alpha_id=alpha_id)
            return
        sharpe = metrics["sharpe"]
        turnover = metrics["turnover"]
        # The measurement is put on the item so that a failure AFTER this
        # point (the check endpoint, the submit) still writes the numbers it
        # obtained: an alpha written down with empty numbers reads as an
        # alpha the platform never measured, which is a different thing from
        # an alpha whose processing failed after it was measured.
        item["metrics"] = metrics

        # -- 0. A broken measurement. A NaN sharpe compares False with
        # every threshold, so it would slip through the sharpe tests and
        # reach the submit step as if it were a good alpha. A missing
        # turnover means the platform answered with an incomplete
        # measurement. Neither is a verdict on the alpha, so the alpha is
        # NOT submitted — but the platform's own check is still asked,
        # because the platform knows whether its own metric is broken.
        broken_metrics = is_broken_metrics(sharpe, turnover)

        # -- 1. Wrong sign: the reverse of this alpha is worth more than a
        # fresh original alpha nobody knows anything about, so it gets
        # priority on the queue. A NaN sharpe is not "wrong sign" — it is
        # unknown, and `NaN < -1.0` is False, so it never reaches here
        # by accident.
        if sharpe is not None and sharpe < const.REVERSE_SHARPE_THRESHOLD:
            with self._lock:
                row = self.store.save_results(metrics, item["source"], item["scope"],
                                              item["expression"], None, "sharpe_negative",
                                              simulated_at=simulated_at)
            self._log(row)
            reverse_item = item.get("reverse")
            if reverse_item:
                self.enqueue(reverse_item, reverse=True)
            return

        # -- 2. Below the sharpe threshold ⇒ it cannot be submitted.
        # A broken sharpe is NOT "below the threshold": it is unknown, so it
        # falls through to the check instead of being written off as a
        # bad alpha.
        if sharpe is not None and sharpe <= const.SUBMIT_SHARPE_THRESHOLD:
            with self._lock:
                row = self.store.save_results(metrics, item["source"], item["scope"],
                                              item["expression"], None, "sharpe_below_threshold",
                                              simulated_at=simulated_at)
            self._log(row)
            return
        if sharpe is None and not broken_metrics:
            with self._lock:
                row = self.store.save_results(metrics, item["source"], item["scope"],
                                              item["expression"], None, "sharpe_below_threshold",
                                              simulated_at=simulated_at)
            self._log(row)
            return

        # -- 3. Ask the platform whether it can be submitted.
        check = self.api.check_submission(alpha_id)
        if check["submittable"] is None:
            # The check endpoint could not be reached: a SYSTEM error, not a
            # verdict on the alpha. It goes to submitable.csv (a system
            # error), not to potential_submit.csv (the alpha is wrong) —
            # calling an unreachable endpoint a failed check would put a
            # perfectly good alpha into the "fix the expression" pile.
            # It is KEPT, so it carries its description.
            self._attach_description(alpha_id, item)
            reason = ("Không gọi được GET /alphas/<alpha_id>/check (lỗi hệ thống) — "
                      "chưa kết luận được alpha có submit được hay không. "
                      "Alpha vẫn tốt, thử lại ngày mai.")
            with self._lock:
                row = self.store.save_results(metrics, item["source"], item["scope"],
                                              item["expression"], check, "submit_error",
                                              simulated_at=simulated_at, reason=reason)
            self._log(row)
            return
        if not check["submittable"]:
            # Check FAIL ⇒ the alpha itself is wrong. This is the only group
            # that has to be looked at before submitting: the expression or
            # the data has to change.
            reason = ("Không pass GET /alphas/<alpha_id>/check. Check đã FAIL: "
                      + ("; ".join(check.get("failed", [])) or "không rõ")
                      + ". Bản chất alpha không đạt tiêu chí nền tảng của BRAIN.")
            with self._lock:
                row = self.store.save_results(metrics, item["source"], item["scope"],
                                              item["expression"], check, "check_failed",
                                              simulated_at=simulated_at, reason=reason)
            self._log(row)
            return

        # -- 3b. The platform says the alpha is fine, but the measurement
        # itself is broken (a NaN sharpe, a missing turnover). The alpha is
        # NOT submitted — a metric that cannot be computed with is not a
        # basis for spending a quota slot — and the row goes to
        # submitable.csv (a system error), because the alpha may be fine
        # and the platform may answer with a complete measurement next
        # time.
        if broken_metrics:
            # It is KEPT, so it carries its description.
            self._attach_description(alpha_id, item)
            reason = ("Metric của platform bị lỗi (sharpe không phải số hữu hạn "
                      "hoặc turnover=null) — chưa kết luận được alpha có hợp lệ hay "
                      "không, nên chưa submit. Alpha vẫn tốt, thử lại ngày mai.")
            with self._lock:
                row = self.store.save_results(metrics, item["source"], item["scope"],
                                              item["expression"], check, "submit_error",
                                              simulated_at=simulated_at, reason=reason)
            self._log(row)
            return

        # -- 4. It passed the check: is there submission quota left today?
        # Without quota the alpha is certainly submittable tomorrow, so it
        # goes into submitable.csv.
        if not self.quota.reserve():
            # It is KEPT, so it carries its description.
            self._attach_description(alpha_id, item)
            with self._lock:
                row = self.store.save_results(metrics, item["source"], item["scope"],
                                              item["expression"], check, "no_quota",
                                              simulated_at=simulated_at)
            self._log(row)
            return

        # -- 5. Attach the description and submit. The description has to
        # be there BEFORE the submit: it is a field of the alpha, and the
        # platform reads it when the alpha is submitted.
        try:
            self._attach_description(alpha_id, item)
            verdict = self.api.submit_alpha(alpha_id)
        except Exception:
            # The slot would leak its quota slot if the submit raised.
            self.quota.release()
            raise
        if verdict["ok"]:
            # The HTTP answer of the submit endpoint is NOT the verdict: the
            # platform answers 201/202/303/503 when the submission is only
            # QUEUED, and the long poll answers 200 as soon as it takes the
            # request. The alpha's OWN record is what says it is really on
            # the platform: status == ACTIVE, dateSubmitted set, stage == OS.
            #
            # The quota is committed only on that proof. An alpha the
            # platform has not confirmed does not consume a quota slot, and
            # it keeps its id, so it can be submitted again another day.
            verified = self.api.verify_submitted(alpha_id)
            if verified["verified"]:
                outcome = "submitted"
                reason = None
                self.quota.commit()
                if self.progress_tracker:
                    self.progress_tracker.update_submitted(1)
            else:
                outcome = "submit_indeterminate"
                reason = (f"BRAIN nhận lệnh submit nhưng alpha chưa được xác minh "
                          f"trên platform (status={verified['status']}, "
                          f"stage={verified['stage']}, "
                          f"dateSubmitted={'có' if verified['date_submitted'] else 'chưa'}). "
                          "Chưa rõ alpha đã lên platform hay chưa, nên KHÔNG tốn quota "
                          "và không ghi là đã submit. Alpha vẫn tốt, thử lại ngày mai.")
                self.quota.release()
                self._event(f"       [INDETERMINATE] {alpha_id} accepted but not "
                            f"verified — no quota consumed")
        elif verdict["error"] == "throttled":
            # 429: the submit system of BRAIN is congested. A system error,
            # not an error of the alpha — this alpha is still good and can
            # be submitted tomorrow.
            outcome = "submit_throttled"
            reason = ("Hệ thống submit của BRAIN đang nghẽn (HTTP 429 THROTTLED) — "
                      "lỗi hạ tầng, không phải lỗi của alpha. Lần này không tốn quota.")
            self.quota.release()
            self._event(f"       [429] submit throttled on {alpha_id} — "
                        f"no quota consumed")
        elif verdict["error"] == "rejected":
            # 403: the body has is.checks with the reason. Only
            # REGULAR_SUBMISSION (no quota) is a system error; any other
            # check means the platform has changed its policy since we
            # checked → policy drift, its own file.
            failed = verdict["failed"]
            # The failed checks of a 403 come from the BODY of the 403, not
            # from the earlier /check call: the 403 is the final verdict and
            # it is the only place that names the reason.
            check = dict(check, failed=failed)
            # The name of the check that refused the alpha is the fact the
            # reader needs: REGULAR_SUBMISSION is a missing quota, every
            # other name is a policy that changed since the check.
            self._event(f"       [403] {alpha_id} refused by check: "
                        + ("; ".join(failed) or "không rõ"))
            if verdict.get("permission_denied"):
                # `{"detail": "permission_denied"}`: the endpoint refused
                # the ACCOUNT, not the alpha. Django REST Framework uses
                # this body for "you may not do this here" — it is not a
                # policy that changed and it is not a verdict on the
                # alpha. Filing it as policy drift would blame the platform
                # for a rule change that did not happen, and would hide a
                # perfectly good alpha in the pile nobody has to look at.
                outcome = "submit_error"
                reason = ("BRAIN trả 403 permission_denied — endpoint không cho "
                          "tài khoản này submit, KHÔNG phải lỗi của alpha và không "
                          "phải chính sách đã đổi. Chưa có kết luận nào về alpha; "
                          "lần này không tốn quota.")
            elif is_quota_rejection(failed):
                outcome = "no_quota"
                # The platform says there is no quota left ⇒ the local
                # counter disagrees with the platform. Stop trying, do not
                # spam 403 until the end of the run.
                self.quota.mark_platform_exhausted()
                reason = ("BRAIN từ chối submit vì hết quota submit 4/ngày phía "
                          "platform (HTTP 403 REGULAR_SUBMISSION). Lần này không tốn "
                          "quota của ta; alpha vẫn tốt, submit lại ngày mai được.")
            elif self._pending_at_check_time(check) & set(failed):
                # The check that refused the alpha was still PENDING when we
                # asked. It did not change policy: the platform had simply
                # not finished computing it yet, and by the time of the
                # submit it had come out as FAIL. Calling that a policy
                # drift would blame the platform's own timing for a
                # verdict that says the ALPHA is wrong — and would hide a
                # bad alpha in the "the platform changed the rules" pile,
                # which is the one pile nobody has to look at.
                #
                # Measured on the platform: PROD_CORRELATION and
                # SELF_CORRELATION stay PENDING for a while after the
                # alpha is created (they need a backtest against the
                # production pool).
                outcome = "check_failed"
                reason = ("BRAIN từ chối submit (HTTP 403) vì check "
                          + ("; ".join(sorted(self._pending_at_check_time(check) & set(failed))))
                          + " chuyển từ PENDING sang FAIL — check này chưa tính xong "
                          "lúc ta hỏi, và khi tính xong thì alpha không đạt. "
                          "Đây là lỗi của alpha, không phải policy drift.")
            else:
                outcome = "policy_drift"
                reason = ("BRAIN từ chối submit (HTTP 403) dù đã pass check — chính "
                          "sách đã đổi giữa lúc check và lúc submit. Check bị FAIL: "
                          + ("; ".join(failed) or "không rõ")
                          + ". Payload không còn phù hợp tiêu chí hiện hành.")
            self.quota.release()
        else:
            outcome = "submit_error"
            reason = ("Lỗi khi gọi POST /alphas/<alpha_id>/submit: "
                      + (verdict.get("error") or "không rõ")
                      + ". Lỗi hệ thống, alpha vẫn tốt. Lần này không tốn quota.")
            self.quota.release()
        with self._lock:
            row = self.store.save_results(metrics, item["source"], item["scope"],
                                          item["expression"], check, outcome,
                                          simulated_at=simulated_at, reason=reason)
        self._log(row)

    # -- 5. The log of the run ------------------------------------------------

    @staticmethod
    def _pending_at_check_time(check):
        """The names of the checks that were still PENDING when we asked.

        The check endpoint reports the checks it has computed so far; the
        ones it has not computed yet are PENDING. The set is what tells a
        platform that was still working (the check came out FAIL later) from
        a platform that changed its rules (the check was PASS and became
        FAIL).
        """
        return {c.get("name") for c in (check or {}).get("checks", [])
                if c.get("result") == "PENDING"}

    def _log(self, record):
        """Write one JSON line into the history file.

        The file is appended, each line is an alpha that was processed (or
        a failure). That way a killed run still keeps the alphas that have
        an alpha_id.

        The trace line is also written to `submit_trace.log` and printed
        through the progress bar: the outcome of every alpha, with the file
        it landed in. Without it a long run is a black box — the reader
        only sees the final CSVs, and cannot tell which branch was taken
        while the run was happening.
        """
        with self._lock:
            self.submit_log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.submit_log_path.open("a") as f:
                f.write(json.dumps(record, default=str) + "\n")
            line = self._outcome_line(record)
            if line:
                self._trace_line(line)
        if line:
            self._write(line)

    def _outcome_line(self, record):
        """One line per alpha: its id, its sharpe, its outcome, its file.

        The order is the reading order of the report: which alpha, how good
        it was, what was decided about it, and where the decision was
        written down.
        """
        outcome = record.get("outcome")
        if outcome is None:
            # Not a verdict on an alpha: a failure of the run itself.
            error = record.get("error")
            if error:
                # The alpha is named when there is one: without it the
                # reader cannot tell WHICH alpha the failure was about.
                alpha_id = record.get("alpha_id") or "-"
                sharpe = record.get("sharpe")
                try:
                    sharpe_str = "None" if sharpe is None else f"{float(sharpe):.3f}"
                except (TypeError, ValueError):
                    sharpe_str = str(sharpe)
                source = record.get("source", "")
                source_str = f" ({source})" if source else ""
                return (f"       [ERROR] {alpha_id} sharpe={sharpe_str}"
                        f"{source_str}: {error}")
            return None
        alpha_id = record.get("alpha_id") or "-"
        sharpe = record.get("sharpe")
        try:
            sharpe_str = "None" if sharpe is None else f"{float(sharpe):.3f}"
        except (TypeError, ValueError):
            sharpe_str = str(sharpe)
        path = const.OUTCOME_CSV_PATH.get(outcome)
        destination = path.name if path is not None else "?"
        source = record.get("source", "")
        source_str = f" ({source})" if source else ""
        failed = record.get("failed_checks")
        failed_str = f" failed_checks={failed}" if failed else ""
        return (f"       -> {alpha_id} sharpe={sharpe_str} outcome={outcome}"
                f"{source_str} -> {destination}{failed_str}")

    def _event(self, text):
        """Write one line of the run's events into the trace file.

        The events are the things that are NOT a verdict on an alpha but a
        fact about the platform: a 401 and the re-login that answered it, a
        429 and the wait it cost, a 403 and the check that refused the
        alpha. They are written to the same file as the verdicts, in the
        order they happened, because the order is what makes the run
        readable: a 403 that comes after the quota ran out is a different
        event from a 403 that comes before it.
        """
        self._trace_line(text)
        self._write(text)

    def _trace_line(self, text):
        """Append one line to the trace file, flushed.

        The trace is the only output of a run that survives a redirected
        stdout: the lines written through the progress bar sit in the stdout
        buffer and are overwritten by the next bar redraw before they are
        flushed. This file is flushed on every line.

        The parent directory is created here: the trace is written BEFORE the
        result row (the row is what creates the directory), so without this
        the very first alpha of a run would raise instead of being recorded.

        Every line carries the UTC time it was written. Three slots write to
        this file at the same time and the platform answers them in whatever
        order it finishes them, so the order of the lines is NOT the order of
        the alphas — the timestamp is what makes the trace readable.
        """
        with self._trace_lock:
            self.trace_path.parent.mkdir(parents=True, exist_ok=True)
            with self.trace_path.open("a") as f:
                f.write(f"{self._now()} {text.strip()}\n")
                f.flush()

    def _session_dead_reason(self, fallback):
        """Why the session is dead, in one line.

        The two deaths are different and the reader has to know which one
        happened: a revoked token cannot be recovered at all, while a
        persona that could not be verified is a human problem — somebody
        has to confirm the biometric confirmation in the browser. The
        second one is what the platform's "Persona verification failed"
        answer means.
        """
        if getattr(self.guard, "persona_failed", False):
            return ("Persona verification failed — không xác minh được persona "
                    "nên không lấy được session mới. Run dừng: nền tảng chỉ cho "
                    "phép 25 lần đăng nhập/ngày, không thể thử lại. Cần xác nhận "
                    "persona trong trình duyệt rồi chạy lại.")
        return fallback

    @staticmethod
    def _now():
        """The timestamp of the moment, second precision, in UTC+7."""
        return datetime.now(const.TZ).isoformat(timespec="seconds")

    # -- 6. The slots ---------------------------------------------------------

    def run(self, stop_event):
        """Start the slots and wait for them to finish.

        Each slot is a thread that loops: take a job from the queue, POST,
        poll, process the result, take the next job. A slot that finds no
        work waits a moment and looks again, so a payload that arrives later
        is picked up without restarting anything.
        """
        threads = [
            threading.Thread(target=self._slot_loop, args=(stop_event,), daemon=True)
            for _ in range(self.slots)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    def _slot_loop(self, stop_event):
        """The loop of one slot: take a job, do it, take the next one."""
        while True:
            if self.session_dead:
                return
            job = self._take()
            if job is None:
                if stop_event.is_set():
                    return
                time.sleep(0.05)
                continue
            kind, value = job
            try:
                if kind == "payload":
                    self._run_slot(value)
                else:
                    self._run_poll(value)
            finally:
                with self._lock:
                    self._active -= 1

    def drain(self, timeout=600):
        """Wait until every queue is empty and no slot is working.

        Returns True when the work is done, False when the timeout hit.

        A dead session ends the run by itself: the payloads that are still
        in the queue will never be processed, so waiting for the queue to
        empty would only burn the whole timeout.

        While it waits, it also enforces the deadline of EACH simulation
        (`SUBMIT_SIMULATION_DEADLINE_SECONDS`, counted from its own POST):
        a simulation that is over its deadline is cancelled on the platform
        and written down, and the slot polling it is freed by the 404 that
        follows. Without that, the only deadline a simulation had was the
        deadline of the WHOLE drain — a deadline relative to the drain, so a
        simulation posted late was cut early (measured 2026-11-19: two
        healthy alphas of 9.5 and 6.6 min were cancelled by a 900 s budget
        that belonged to the drain, not to them).
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.session_dead:
                return True
            self._cancel_expired()
            with self._lock:
                idle = (
                    self._active == 0
                    and not self.queue_reverse
                    and not self.queue_normal
                    and not self.poll_queue
                )
            if idle:
                return True
            time.sleep(0.05)
        return False

    def _cancel_expired(self):
        """Cancel the simulations that are over their own deadline.

        The deadline of a simulation is counted from the moment it was
        POSTed, so it means the same thing for a simulation posted at the
        beginning of the run and for one posted at the end. A simulation
        parked at `progress: 0.1` (measured 2026-11-17: two of them sat
        there for three hours) is over its deadline within minutes of the
        drain starting and is cancelled at once, so the anti-hang mechanism
        keeps its speed.

        The claim of the registry is taken FIRST, so a slot that is polling
        the same simulation at this very moment loses the claim and does not
        write a second row for it.
        """
        now = time.monotonic()
        for item in self.registry.pending_items():
            posted_at = item.get("posted_at")
            if posted_at is None:
                continue
            if now - posted_at <= const.SUBMIT_SIMULATION_DEADLINE_SECONDS:
                continue
            progress_url = item.get("progress_url")
            if progress_url is None:
                continue
            if not self.registry.complete(progress_url):
                # A slot owns this simulation: it is polling it right now
                # and it will write the row itself.
                continue
            status = self.api.cancel_simulation(progress_url)
            reason = ("Simulation vượt quá thời hạn của riêng nó "
                      f"({const.SUBMIT_SIMULATION_DEADLINE_SECONDS}s kể từ lúc POST) "
                      f"— đã bị huỷ trên platform (HTTP {status}). Không có alpha "
                      "nào được tạo ra, ngày mai sẽ sinh expression khác chứ không "
                      "thử lại alpha này.")
            self._log({"alpha_id": None, "source": item.get("source"), "error": reason})
            with self._lock:
                self.store.save_failure(item, item.get("simulated_at"), reason,
                                        outcome="simulation_cancelled")

    def cancel_pending(self):
        """Cancel the simulations that are still on the platform.

        Called when the drain gave up: the hard cap of the drain
        (`SUBMIT_DRAIN_TIMEOUT_SECONDS`) is shorter than the poll budget
        (`SUBMIT_POLL_BUDGET_SECONDS`), so the poll never reaches the
        branch that cancels a stuck simulation on its own. Walking away
        from the simulations that are still running would leave them in
        the platform's queue, where each of them holds one of the seven
        concurrency slots for the rest of the day — and every new
        simulation of the next run pays for it with a 429.

        Every simulation that is cancelled here also gets its row: it never
        produced an alpha, so there is nothing to submit tomorrow — the row
        goes to failed_submit.csv (outcome `simulation_cancelled`), NOT to
        submitable.csv, whose every row is an alpha that exists on the
        platform. The claim of the registry is taken first, so a slot that is
        polling the same simulation at the same moment does not write a
        second row for it.

        Returns the number of simulations that were cancelled.
        """
        cancelled = 0
        for item in self.registry.pending_items():
            progress_url = item.get("progress_url")
            if progress_url is None:
                continue
            if not self.registry.complete(progress_url):
                # A slot owns this simulation: it is polling it right now
                # and it will write the row itself.
                continue
            status = self.api.cancel_simulation(progress_url)
            reason = ("Run kết thúc trước khi simulation xong — simulation đã bị "
                      f"huỷ trên platform (HTTP {status}). Không có alpha nào được "
                      "tạo ra, ngày mai sẽ sinh expression khác chứ không thử lại "
                      "alpha này.")
            self._log({"alpha_id": None, "source": item.get("source"), "error": reason})
            with self._lock:
                self.store.save_failure(item, item.get("simulated_at"), reason,
                                        outcome="simulation_cancelled")
            cancelled += 1
        return cancelled
