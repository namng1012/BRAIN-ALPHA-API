import asyncio
import csv
import io
import os
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

import aiosmtplib
from pydantic import BaseModel
from tqdm import tqdm

from Functions import constants as const
from Functions.generation.alpha_worker import AlphaWorker
from Functions.catalog.data import BrainData, CatalogBuilder
from Functions.display.display import ProgressTracker, display_lines
from Functions.generation.expression_builder import ExpressionBuilder
from Functions.auth.login import BrainLogin
from Functions.catalog.operator_table import OperatorTable
from Functions.utils.random import IntegerSampler
from Functions.submit.result_store import ResultStore
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher


# ---------------------------------------------------------------------------
# Display: everything that writes to the terminal.
# ---------------------------------------------------------------------------

class RunDisplay:
    """Everything the run writes to the terminal.

    One class for the whole output of a run: the mode banner, the session
    countdown, the operator table, the cache expiry, the pool, the per-alpha
    lines and the final summary. Every method only prints — the values they
    print are computed by the logic functions and handed over, so the
    wording can be asserted without running a generation.
    """

    @staticmethod
    def mode(login_allow):
        print(f"LOGIN_ALLOW = {login_allow}")
        if login_allow:
            print("Online mode: LOGIN_ALLOW=True → submit pipeline enabled")
        else:
            print("Offline mode: LOGIN_ALLOW=False → only generate expressions")

    @staticmethod
    def session_countdown(expiry):
        print(
            f"Session valid for {expiry}s "
            f"({expiry / 60:.1f} min); "
            f"re-login at {const.RELOGIN_THRESHOLD_SECONDS}s remaining."
        )

    @staticmethod
    def operators_loaded(operators):
        print(f"Loaded {len(operators)} operators from {const.OPERATORS_CSV_PATH}")

    @staticmethod
    def operators_written(operators):
        print(f"Wrote {len(operators)} operators to {const.OPERATORS_CSV_PATH}")

    @staticmethod
    def operators_unavailable():
        print(
            f"Error: no operator table at {const.OPERATORS_CSV_PATH} and LOGIN_ALLOW "
            "is False, so it cannot be fetched."
        )

    @staticmethod
    def cache_incomplete():
        print("LOGIN_ALLOW is False and the cache is incomplete; nothing fetched.")

    @staticmethod
    def cache_expiry(soonest, scope_count):
        left, key = soonest
        state = "expired" if left <= 0 else "expires in"
        print(
            f"Cache ({scope_count} scopes, {const.CATALOG_MAX_AGE_SECONDS / 86400:.0f}d max age): "
            f"{key} {state} {abs(left):.0f}s ({abs(left) / 86400:.2f} d)"
        )

    @staticmethod
    def pool(scope_key, pools, theme):
        print(f"\nPool in {scope_key} (theme={theme}): {pools}")

    @staticmethod
    def empty_pool(empty):
        print(
            f"Empty pool: {empty} — these types cannot be drawn "
            f"(min {ExpressionBuilder.MIN_POOL_SIZE})."
        )

    @staticmethod
    def no_session():
        print("No session — simulation cannot be submitted.")

    @staticmethod
    def skipped_alpha(pbar, done, n):
        pbar.update(1)
        pbar.write(f"[{done}] N={n}  skipped: no field available in this scope.")

    @staticmethod
    def generated_alpha(pbar, done, n, profile, expression, identical, progress, online):
        pbar.update(1)
        pbar.set_description(f"Generating [{progress.get_status()}]")
        for line in display_lines(
            done, n, profile, expression, identical, online
        ):
            pbar.write(line)

    @staticmethod
    def session_lost():
        print(
            "Session lost during the run. The run has stopped: a re-login "
            "requires browser verification (persona), and it was already "
            "attempted once."
        )

    @staticmethod
    def run_summary(dispatcher, guard, offsets=None):
        """Print what the run did: the verdicts, the quota, the session.

        The reader of a long run needs the numbers of the run in one place:
        how many alphas took which branch, how much quota was spent, whether
        the session had to be replaced, and how often the platform throttled
        the client. Every one of these is read back from the files the run
        wrote, so the summary cannot disagree with the result.

        `offsets` is how many bytes each file held before the run wrote to
        it. The five files are appended, not truncated, so a file holds the
        alphas of every run ever made; the rows of THIS run are the bytes
        the run appended, and the summary counts those.
        """
        counts = Counter()
        sharpes = []
        alpha_ids = []
        for name in ("success_submit.csv", "submitable.csv",
                     "passcheck_unsubmitable.csv", "potential_submit.csv",
                     "failed_submit.csv"):
            path = const.RESULTS_DIR / name
            if not path.exists():
                continue
            offset = 0 if offsets is None else offsets.get(name, 0)
            with path.open("rb") as f:
                if offset:
                    # The offset points at the first record the run appended,
                    # so the header of the file is read on its own: it names
                    # the columns of the rows that follow it.
                    header = f.readline().decode("utf-8")
                    f.seek(offset)
                    text = f.read().decode("utf-8")
                    fieldnames = next(csv.reader(io.StringIO(header, newline="")), None)
                else:
                    text = f.read().decode("utf-8")
                    fieldnames = None
            if not text.strip():
                continue
            for row in csv.DictReader(io.StringIO(text, newline=""),
                                      fieldnames=fieldnames):
                # A row whose outcome is not one the run can write is a row
                # that was cut in half by a run that was killed while it was
                # writing: only the first letters of the outcome survived.
                # It is skipped, not fatal: the summary of a run that took
                # hours must not be lost because of one torn line at the end
                # of a file.
                outcome = row.get("outcome")
                if outcome not in const.OUTCOME_CSV_PATH:
                    continue
                counts[outcome] += 1
                if row.get("alpha_id"):
                    alpha_ids.append(row["alpha_id"])
                try:
                    sharpes.append(float(row["sharpe"]))
                except (TypeError, ValueError):
                    pass

        print("\n=== run summary ===")
        print(f"  alphas processed : {sum(counts.values())}")
        for outcome, count in counts.most_common():
            print(f"    {outcome:26s} {count:4d}")
        if sharpes:
            above = sum(1 for s in sharpes if s > const.SUBMIT_SHARPE_THRESHOLD)
            below = sum(1 for s in sharpes if s < const.REVERSE_SHARPE_THRESHOLD)
            print(f"  sharpe > {const.SUBMIT_SHARPE_THRESHOLD} (submit-eligible) : {above}")
            print(f"  sharpe < {const.REVERSE_SHARPE_THRESHOLD} (wrong sign)      : {below}")
        print(f"  quota used today : {dispatcher.quota.used()}/{dispatcher.quota.daily}")
        print(f"  quota remaining  : {dispatcher.quota.remaining()}")
        print(f"  session re-logins: {guard.refresh_count} "
              f"(401 seen: {guard.count_401}, after a refresh: {guard.count_401_after_refresh})")
        print(f"  persona failed   : {getattr(guard, 'persona_failed', False)}")
        print(f"  simulations 429  : {dispatcher.api.sim_429_count} "
              f"(waited {dispatcher.api.sim_429_wait_total}s)")
        print(f"  duplicate alphas : {len(alpha_ids) - len(set(alpha_ids))}")
        print(f"  trace file       : {const.SUBMIT_TRACE_LOG_PATH}")


# ---------------------------------------------------------------------------
# Logic: everything that computes, fetches, draws or dispatches.
# ---------------------------------------------------------------------------

class RunLogic:
    """Everything the run computes, fetches, draws or dispatches.

    The counterpart of `RunDisplay`: none of these methods prints anything,
    they hand their results to the caller (or to `RunDisplay`). Each one
    has a single responsibility, so the steps of a run can be read one by
    one and reused outside `main()`.
    """

    @staticmethod
    def open_session(login):
        """Log in and return (session, data). The session is None if the login failed."""
        session = login.get_session()
        if session is None:
            return None, None
        return session, BrainData(session, login.base_url)

    @staticmethod
    def cached_session_expiry(login):
        """Read the cached session and return (session, seconds left on the token).

        Reporting the countdown costs no login: check_login only reads the
        cached session, so it tells the user how much run time the current
        token still guarantees without spending any of the 25-logins/day
        budget.
        """
        session = login.load_session()
        if session is None:
            return None, None
        return session, login.check_login(session)

    @staticmethod
    def load_operators(data):
        """Return (operators, source) with source in {"loaded", "written", "missing"}.

        /operators is not scope-scoped and its table changes far more slowly
        than the field catalog, so it is cached as a single CSV: the file on
        disk is the answer, and the platform is only asked when the file is
        absent.

        Three cases, in this order:
          - the CSV exists: load it, no request, no login spent;
          - no CSV but a session is open: fetch it and cache it;
          - no CSV and no session: neither load nor fetch is possible.
        """
        if const.OPERATORS_CSV_PATH.exists():
            return OperatorTable.load(), "loaded"
        if data is not None:
            return OperatorTable(data).fetch(), "written"
        return None, "missing"

    @staticmethod
    def soonest_cache_expiry(builder):
        """Return (seconds left, cache key) of the cache that expires first.

        Which cache expires first decides whether the next run needs a login, so
        the countdown is reported for the soonest-to-expire scope rather than
        all 41 — the run itself prints the one it actually samples.
        """
        soonest = None
        for scope in builder.scopes:
            paths = builder.cache.cached(scope)
            if paths is None:
                continue
            left = builder.cache.expires_in_seconds(paths)
            if soonest is None or left < soonest[0]:
                soonest = (left, builder.cache.key(scope))
        return soonest

    @staticmethod
    def draw_scope(builder, region_codes):
        """Draw the scope this run works on: region → (region, delay) → universe.

        The draw follows the shape of config/scopes.yaml: region, then the
        (region, delay) pair, then a universe of that pair. Each step is uniform
        over its own level, so a region with many scopes (USA 12, EUR 10) is not
        favoured over one with a single scope.
        """
        regions = region_codes or sorted({p["region"] for p in builder.pairs})
        region = regions[IntegerSampler.sample((0, len(regions) - 1))]
        in_region = [p for p in builder.pairs if p["region"] == region]
        pair = in_region[IntegerSampler.sample((0, len(in_region) - 1))]
        universes = pair["universes"]
        return {
            "region": pair["region"],
            "delay": pair["delay"],
            "universe": universes[IntegerSampler.sample((0, len(universes) - 1))],
        }

    @staticmethod
    def start_dispatcher(guard, progress):
        """Start the submit pipeline in its own thread.

        Three slots run in parallel, sharing ONE session through the
        SessionGuard. A BRAIN session lives about four hours, enough for the
        whole run; if it dies halfway the guard re-logins EXACTLY ONCE (persona
        included), and if the persona cannot be verified the whole run stops —
        no spam (25 logins per day).

        Without a valid session nothing can be submitted: running with
        LOGIN_ALLOW=False is the offline mode, it only reads the cache on disk.
        """
        dispatcher = SubmitDispatcher(
            guard,
            slots=const.SUBMIT_SLOTS,
            progress_tracker=progress,
            store=ResultStore(),
        )
        progress.quota = dispatcher.quota
        stop_event = threading.Event()
        dispatcher_thread = threading.Thread(
            target=dispatcher.run, args=(stop_event,), daemon=True
        )
        dispatcher_thread.start()
        return dispatcher, dispatcher_thread, stop_event

    @staticmethod
    def result_offsets():
        """How many bytes each result CSV holds before this run writes to it.

        The five files are appended, not truncated: a file holds the alphas
        of every run ever made. The rows of THIS run are exactly the bytes
        the run appends, so the offset is what separates the two.
        """
        offsets = {}
        for name in ("success_submit.csv", "submitable.csv",
                     "passcheck_unsubmitable.csv", "potential_submit.csv",
                     "failed_submit.csv"):
            path = const.RESULTS_DIR / name
            offsets[name] = path.stat().st_size if path.exists() else 0
        return offsets

    @staticmethod
    def build_payloads(profile, expression, online):
        """Build the simulation payloads of one alpha: the original and the reverse.

        The payload the platform would receive for this alpha is the expression
        under "regular", and the settings it is measured with. The readable form
        is what goes on the platform: it holds the same expression with named
        sub-calls and a comment, and its expansion is verified to have the
        original AST. Without it the raw expression is submitted.

        The same expression under `reverse`, the platform's negation, is the
        candidate to submit when the alpha's sign comes out wrong. It has its
        own payload and its own description, because it is a different alpha.
        """
        readable = profile.get("readable_expression")
        payload = ExpressionBuilder.simulation_payload(
            profile, readable if readable else expression,
        )

        reversed_readable = profile.get("reverse_readable_expression")
        reversed_payload = None
        if online and reversed_readable:
            reversed_payload = ExpressionBuilder.simulation_payload(
                profile, reversed_readable,
            )
        return payload, reversed_payload, reversed_readable

    @staticmethod
    def enqueue_alpha(dispatcher, profile, expression, payload, reversed_payload, reversed_readable, run_state=None):
        """Put one alpha on the dispatcher's queue, waiting for a free slot.

        The reverse is attached right away: the dispatcher only uses it when the
        original shows a sharpe below the threshold.

        Reactive refill: maintain at most SUBMIT_SLOTS payloads pending.
        Wait if the queue is already full, until a slot finishes and takes the
        next job.

        The wait has an exit: when the session dies the slots stop taking jobs,
        so a queue that stays full would wait for ever. The run_state and the
        dispatcher are asked before every round of the wait.
        """
        while dispatcher.pending_count() >= dispatcher.slots:
            if (run_state is not None and run_state.halted
                    or getattr(dispatcher, "session_dead", False)):
                return
            time.sleep(0.05)
        dispatcher.enqueue({
            "payload": payload,
            "description": profile.get("description", ""),
            "expression": expression,
            "scope": profile["scope"],
            "source": "original",
            "reverse": {
                "payload": reversed_payload,
                "description": profile.get("reverse_description", ""),
                # The FASTEXPR of the negated alpha: `reverse(<expression>)`,
                # the same call the description payload makes. It is one line
                # and it is what the result CSV records. The readable form
                # travels under "readable" — it is a presentation of the same
                # alpha, and it is what the display shows.
                "expression": f"reverse({expression})",
                "readable": reversed_readable,
                "scope": profile["scope"],
                "source": "reverse",
            } if reversed_readable else None,
        })

    @staticmethod
    def generate_alphas(expressions, operators, dispatcher, progress, online,
                        field_counts, alpha_count, workers, run_state=None):
        """Generate the alphas in the process pool and hand them to the dispatcher.

        Each alpha is printed the moment its worker finishes it (first done,
        first out), not in submission order and not after the whole batch.

        The run_state is asked before every new task: a run that was told to
        stop (the login budget is gone, the persona failed) does not keep
        submitting work to a platform it can no longer reach.
        """
        total_futures = len(field_counts) * alpha_count
        with ProcessPoolExecutor(
            workers, initializer=AlphaWorker.init_worker, initargs=(expressions, operators)
        ) as pool:
            futures = [
                pool.submit(AlphaWorker.generate, n)
                for n in field_counts for _ in range(alpha_count)
            ]
            with tqdm(total=total_futures, desc="Generating", unit="alpha") as pbar:
                # The dispatcher writes its own lines through this bar, so the
                # reverse that leaves the priority queue does not tear it.
                if dispatcher is not None:
                    dispatcher.pbar = pbar
                for done, future in enumerate(as_completed(futures), start=1):
                    if run_state is not None and run_state.halted:
                        break
                    n, profile = future.result()
                    # KHOAN update progress.update_simulated() ở đây — chỉ count khi POST thành công
                    # (moved to the dispatcher slot, right after HTTP 2xx)
                    if profile is None:
                        RunDisplay.skipped_alpha(pbar, done, n)
                        continue
                    expression = profile["expression"]
                    identical = ExpressionBuilder.replicate(profile) == expression
                    RunDisplay.generated_alpha(
                        pbar, done, n, profile, expression, identical, progress, online
                    )

                    payload, reversed_payload, reversed_readable = RunLogic.build_payloads(
                        profile, expression, online
                    )

                    if dispatcher is not None:
                        RunLogic.enqueue_alpha(
                            dispatcher, profile, expression, payload,
                            reversed_payload, reversed_readable,
                            run_state=run_state,
                        )

    @staticmethod
    def drain_dispatcher(dispatcher, dispatcher_thread, stop_event):
        """Wait until the queues are empty and every slot is done."""
        dispatcher.drain(timeout=3600)
        stop_event.set()
        dispatcher_thread.join()


# ---------------------------------------------------------------------------
# Notify: the persona mail, the session watchdog and the login budget.
# ---------------------------------------------------------------------------

class RunState:
    """Why the run stopped, and the flag every thread of the run watches.

    Four things can end a run before it has its alphas: the daily login
    budget is spent ("login_cap"), the persona could not be verified
    ("persona_timeout"), the mail server is down ("smtp_down") and the
    session died and could not be renewed ("session_dead"). The first
    reason wins: it is the one that explains the rest.
    """

    def __init__(self):
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._reason = None
        # The three things a halt has to reach. They exist only once the
        # run has built them, so they are attached later.
        self.guard = None
        self.dispatcher = None
        self.stop_event = None

    def attach(self, guard=None, dispatcher=None, stop_event=None):
        """Give the state the parts of the run it has to be able to stop."""
        with self._lock:
            if guard is not None:
                self.guard = guard
            if dispatcher is not None:
                self.dispatcher = dispatcher
            if stop_event is not None:
                self.stop_event = stop_event

    def halt(self, reason):
        """Stop the run and remember why.

        The guard is marked dead, the dispatcher is told the session is
        gone and the stop event is set: the submit slots are waiting on
        that event, so without it they would wait for the full drain
        timeout.
        """
        with self._lock:
            if self._reason is None:
                self._reason = reason
            self._event.set()
            guard = self.guard
            dispatcher = self.dispatcher
            stop_event = self.stop_event
        if guard is not None:
            guard.dead = True
        if dispatcher is not None:
            dispatcher.session_dead = True
        if stop_event is not None:
            stop_event.set()

    @property
    def halted(self):
        return self._event.is_set()

    @property
    def reason(self):
        with self._lock:
            return self._reason


class LoginCounter:
    """How many logins of the day are left.

    The platform allows 25 logins a day and 5 per minute, and it counts
    the day in UTC ("try again tomorrow (UTC timezone)"), so the counter
    counts the UTC day too. Every real POST /authentication is one login,
    which is what the run spends when it renews a session.

    The log is a file, not a number in memory: the budget belongs to the
    day, not to the run, and two runs of the same day share it.
    """

    def __init__(self, path=None, limit=15):
        self.path = Path(path) if path is not None else const.STATE_DIR / "login_log.txt"
        self.limit = limit
        self._lock = threading.Lock()

    def record(self):
        """Count one login of today."""
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(const.TZ).isoformat(timespec="seconds")
            with self.path.open("a", encoding="utf-8") as f:
                f.write(f"{stamp}\n")

    def used(self):
        """How many logins of the current UTC day were spent."""
        today = datetime.now(timezone.utc).date()
        if not self.path.exists():
            return 0
        count = 0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                stamp = datetime.fromisoformat(line)
            except ValueError:
                # A line the counter cannot read is a line it cannot count;
                # it is skipped rather than allowed to break the count.
                continue
            if stamp.astimezone(timezone.utc).date() == today:
                count += 1
        return count

    def remaining(self):
        """How many logins of the day are still available."""
        return max(0, self.limit - self.used())


class LoginTracker:
    """The login of the run, with the budget and the persona timeout enforced.

    It WRAPS a BrainLogin instead of extending it, and that is not a
    style choice. `main.BrainLogin` is the seam the tests replace: a
    subclass freezes the class it was defined with, so the stand-in the
    test installs would be ignored and the run would talk to the real
    platform. Composition keeps the seam: the wrapper is built around
    whatever `main.BrainLogin()` returned.

    The wrapper owns the two things the stock login does not have: the
    count of the logins spent today, and the reaction to a persona that
    was not verified in time.
    """

    def __init__(self, base, counter, run_state=None, max_persona_attempts=1):
        self.base = base
        self.counter = counter
        self.run_state = run_state
        self.max_persona_attempts = max_persona_attempts
        self.persona_failed = False
        self.session = None
        # The last persona link the platform asked for. The login deletes
        # the file once the persona is verified, so the link is kept here:
        # a watcher that reads the file alone would miss a link that was
        # confirmed faster than its poll.
        self.persona_url = ""
        self._base_start_session = base.start_session
        # The override sits on the INSTANCE, so `base.get_session()` — which
        # calls `self.start_session(...)` — goes through the counter.
        base.start_session = self._tracked_start_session

    def __getattr__(self, name):
        # Only reached for what the wrapper does not define itself. The
        # session helpers of the stock login are forwarded as they are.
        # `start_session` is NOT forwarded: it is the wrapper's own hook,
        # and forwarding it would let a caller bypass the counter.
        if name.startswith("__") or name == "start_session":
            raise AttributeError(name)
        base = self.__dict__.get("base")
        if base is None:
            raise AttributeError(name)
        return getattr(base, name)

    def _halt(self, reason):
        if self.run_state is not None:
            self.run_state.halt(reason)

    def _remember_persona_url(self):
        """Keep the persona link the platform just wrote to the file.

        The file is deleted by the login once the persona is verified, so a
        watcher that only reads the file can miss the link when the
        confirmation is faster than its poll.
        """
        try:
            url = self.base.persona_url_path.read_text(encoding="utf-8").strip()
        except OSError:
            return
        if url:
            self.persona_url = url

    def _tracked_start_session(self, email, password, fatal=True):
        """The one place a real POST /authentication is allowed to happen.

        The budget is checked first: a run that has no login left stops
        instead of asking the platform for a 26th one of the day. The
        counter is written before the call, because the call is the login
        whether it succeeds or not.

        `fatal` says what a persona that was not verified means. In the 401
        branch of the run it means the run cannot go on: there is no second
        try, because the platform allows 25 logins a day. In the proactive
        renewal it does not: the session of the run is still alive, the
        renewal is tried again after the cooldown.
        """
        for _ in range(self.max_persona_attempts):
            if self.counter.remaining() <= 0:
                self._halt("login_cap")
                return None
            self.counter.record()
            session = self._base_start_session(email, password)
            # The login writes the persona link into the file and waits for
            # the confirmation. The link is read after the call, because
            # that is when the file holds it.
            self._remember_persona_url()
            if session is not None:
                self.session = session
                return session
        # The persona was not verified in time. There is no second try:
        # the platform allows 25 logins a day and a wrong link would only
        # waste another one.
        if fatal:
            self.persona_failed = True
            self._halt("persona_timeout")
        return None

    def get_session(self):
        """The session of the run: the cached one when it is alive, else a new login."""
        session = self.base.get_session()
        self.session = session
        return session

    def force_login(self, fatal=True):
        """A new session, ignoring the cached one.

        A revoked token still looks alive to the clock, so get_session()
        would hand back the very session that just answered 401 and the
        run would 401 again. A forced login always asks the platform for a
        new token, and writes it to the cache so the next run can use it.
        """
        email, password = self.base.credentials()
        session = self._tracked_start_session(email, password, fatal=fatal)
        if session is None:
            return None
        self.base.save_session(session)
        self.base.persona_url_path.unlink(missing_ok=True)
        return session


class BudgetedSessionGuard(SessionGuard):
    """The session guard of a run that may re-login more than once.

    The stock guard allows exactly one re-login per run: `relogin_used` is
    set on the first 401 and never cleared, so the second 401 stops the
    run. A run that has to survive several renewals needs that ceiling
    lifted — the daily login budget takes its place.

    The race handling of the stock guard is kept: the three submit slots
    can meet a 401 at the same moment and only one of them may log in.
    What changes is that the "a refresh is running" state is reset after
    every round, so the next 401 can start a new one. The reset is done
    with a generation counter, because an Event alone cannot say WHICH
    refresh a waiter is waiting for.
    """

    # How often a waiter wakes up to check whether the refresh it is
    # waiting for is over. The Condition wakes it first; the timeout is the
    # safety net for the window where the notification is missed.
    WAIT_POLL_SECONDS = 0.2

    # How many times ONE request may re-login before it is given up. Each
    # round costs one login of the day, and the daily budget is what bounds
    # the run in the end.
    MAX_REFRESH_PER_REQUEST = 3

    def __init__(self, login, session, counter=None, run_state=None):
        super().__init__(login, session)
        self.counter = counter
        self.run_state = run_state
        self._refresh_gen = 0
        # The condition the waiters of a refresh use. It shares the lock of
        # the guard, so the state of the refresh is read and written under
        # the same lock.
        self._refresh_cond = threading.Condition(self._lock)

    def refresh(self, observed_count=0):
        """Re-login after a 401, as often as the budget allows.

        `observed_count` is the refresh count before the request that
        answered 401, exactly as in the stock guard: a count that grew
        since then means the session was already replaced, and the new
        one is used instead of logging in again. A caller that wants a
        new session passes the count it saw, so that the comparison
        below is against the count of the round it is waiting for.
        """
        with self._lock:
            if self.refresh_count > observed_count:
                # The session was replaced after the request went out.
                return True
            already_refreshing = self.relogin_used
            generation = self._refresh_gen
            if not already_refreshing:
                self.relogin_used = True

        if already_refreshing:
            # Another slot is waiting for the persona. Wait for that round
            # to end and take the session it produced.
            with self._refresh_cond:
                while self._refresh_gen <= generation:
                    self._refresh_cond.wait(timeout=self.WAIT_POLL_SECONDS)
                if self.refresh_count > observed_count:
                    return True
            # No new session appeared after the request that answered 401:
            # the persona could not be verified.
            self.dead = True
            self.persona_failed = True
            return False

        new_session = None
        try:
            new_session = self.login.force_login()
        finally:
            with self._lock:
                if new_session is None:
                    self.dead = True
                    self.persona_failed = True
                else:
                    self.session = new_session
                    self.refresh_count += 1
                    self.just_refreshed = True
                # The ceiling is lifted: the next 401 may start a new
                # round, bounded by the budget of the day.
                self.relogin_used = False
                self._refresh_gen += 1
                self._refresh_cond.notify_all()
                # The signal of the stock guard is one-shot, so it is
                # cleared here: the round it belonged to is over.
                self._refresh_done.clear()
            self._notify_refresh(new_session is not None)
        return not self.dead

    def request(self, method, path, **kwargs):
        """Call the API, re-logging in on a 401 — as often as it takes.

        The stock guard re-logs in once and gives up when the request
        after the re-login is refused as well: that is the revoked token,
        which nothing recovers from. A session that is renewed can be
        refused again — the platform kills sessions — so the request is
        tried again after every round, up to MAX_REFRESH_PER_REQUEST
        rounds, and the daily budget is what stops the run in the end.
        """
        url = path if path.startswith("http") else self.login.base_url + path
        for _ in range(self.MAX_REFRESH_PER_REQUEST):
            with self._lock:
                observed = self.refresh_count
                session = self.session
            response = session.request(method, url, **kwargs)
            if response.status_code != 401:
                return response
            with self._lock:
                self.count_401 += 1
            if not self.refresh(observed):
                return response
            with self._lock:
                session = self.session
            response = session.request(method, url, **kwargs)
            if response.status_code != 401:
                return response
            with self._lock:
                self.count_401_after_refresh += 1
        # The session is refused after every round: the run cannot go on.
        self.dead = True
        if self.run_state is not None:
            self.run_state.halt("session_dead")
        return response

    def adopt_session(self, session):
        """Take over a session the watchdog obtained on its own.

        The watchdog renews the session before it dies, without a 401
        telling it to. The submit slots are using the guard's session, so
        it has to be the new one.
        """
        with self._lock:
            self.session = session
            self.refresh_count += 1
            self.just_refreshed = True


class _MailDraft(BaseModel):
    """The two parts of the mail the model is allowed to write."""

    subject: str
    intro: str


class Mailer:
    """Sends the persona link and the summary of the run by mail.

    The model writes the subject and the opening paragraph; the link, the
    counters and the file names come from the fixed template, so a model
    that invents something cannot put a wrong link in the mail. What the
    model writes is checked before it is used (fail-closed): a subject
    that is too long or that carries a link, or an intro that carries a
    code fence, is thrown away and the template is used instead.

    The mail is sent from a thread of its own, with an event loop of its
    own: the SMTP conversation is asynchronous, and a run that spends
    hours in one thread must not have its event loop blocked by a mail.
    """

    SUBJECT_MAX = 120
    INTRO_MAX = 1500
    LLM_TIMEOUT = 10.0
    SEND_TIMEOUT = 60.0

    SUBJECT_TEMPLATE = "[BRAIN] Cần xác minh persona để session còn sống"
    INTRO_TEMPLATE = (
        "Session BRAIN của run này sắp hết hạn. Mở link bên dưới trong "
        "trình duyệt và xác minh persona; run sẽ tiếp tục ngay sau đó."
    )
    SUMMARY_SUBJECT = "[BRAIN] Tổng kết run"

    BODY_TEMPLATE = (
        "{intro}\n"
        "\n"
        "Link xác minh persona (mở trong trình duyệt):\n"
        "{link}\n"
        "\n"
        "---\n"
        "Session còn: {expiry}s\n"
        "Login đã dùng hôm nay: {logins_used}/{login_limit}\n"
        "Link chỉ dùng được trong: {link_ttl}s\n"
    )

    PROMPT = (
        "Bạn viết subject và đoạn mở đầu của một email báo cho người vận "
        "hành của một chương trình nghiên cứu định lượng rằng nền tảng "
        "BRAIN đang chờ một xác nhận trình duyệt (xác minh persona).\n"
        "Trả lời bằng tiếng Việt, văn xuôi, không markdown.\n"
        "subject: một dòng, tối đa {subject_max} ký tự, không chứa đường dẫn.\n"
        "intro: tối đa {intro_max} ký tự, hai hoặc ba câu, nói rằng chương "
        "trình đang chờ xác nhận và sẽ tiếp tục ngay khi có. Không tự bịa "
        "số liệu, tên file hay đường dẫn — những thứ đó do chương trình "
        "tự thêm vào.\n"
    )

    def __init__(self, transport=None, llm=None, recipient=None, sender=None):
        # `transport` is the seam the tests use: an awaitable that takes the
        # message. `llm` is the seam of the prose: a callable that takes the
        # prompt and returns (subject, intro).
        self.transport = transport
        self.llm = llm
        self.recipient = recipient
        self.sender = sender
        self._model = None
        self._loop = None
        self._thread = None
        # The lock that keeps two senders from starting two event loops.
        self._start_lock = threading.Lock()

    # -- the loop of the mailer ------------------------------------------------

    def start(self):
        """Start the thread that owns the event loop of the mailer.

        The lock matters: several senders may call this at the same
        moment, and a loop created twice would leave a thread behind that
        nobody stops.
        """
        with self._start_lock:
            if self._loop is not None:
                return
            ready = threading.Event()
            holder = {}

            def serve():
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                holder["loop"] = loop
                ready.set()
                loop.run_forever()
                loop.close()

            thread = threading.Thread(target=serve, daemon=True, name="MailerLoop")
            thread.start()
            ready.wait(timeout=5)
            self._thread = thread
            self._loop = holder["loop"]

    def stop(self):
        """Stop the loop of the mailer and join its thread."""
        with self._start_lock:
            loop, thread = self._loop, self._thread
            self._loop = None
            self._thread = None
        if loop is None:
            return
        loop.call_soon_threadsafe(loop.stop)
        if thread is not None:
            thread.join(timeout=5)

    # -- the prose -------------------------------------------------------------

    def _model_draft(self, prompt):
        """Ask the local model for a subject and an intro (structured output)."""
        if self._model is None:
            from langchain_ollama import ChatOllama
            self._model = ChatOllama(model="lfm3:latest").with_structured_output(_MailDraft)
        draft = self._model.invoke(prompt)
        return draft.subject, draft.intro

    def _draft(self, prompt):
        """The (subject, intro) of the mail: the model's, or the template's."""
        if self.llm is None:
            writer = self._model_draft
        else:
            writer = self.llm
        try:
            subject, intro = writer(prompt)
        except Exception:
            # The model is not there, or it answered something that is not a
            # draft. The mail still goes out — with the template.
            return self.SUBJECT_TEMPLATE, self.INTRO_TEMPLATE
        subject = (subject or "").strip()
        intro = (intro or "").strip()
        if not self._valid(subject, intro):
            return self.SUBJECT_TEMPLATE, self.INTRO_TEMPLATE
        return subject, intro

    def _valid(self, subject, intro):
        """Is the draft of the model usable? Fail-closed: no, unless sure."""
        if not subject or not intro:
            return False
        if len(subject) > self.SUBJECT_MAX or "http" in subject.lower():
            return False
        if len(intro) > self.INTRO_MAX or "```" in intro:
            return False
        return True

    async def _draft_async(self, prompt):
        # The model is called in a thread of its own, and it is a daemon
        # thread: a model that hangs must not keep the process alive at
        # exit. The timeout falls back to the template and the thread is
        # left to finish on its own.
        loop = asyncio.get_running_loop()
        future = loop.create_future()

        def run():
            try:
                result = self._draft(prompt)
            except Exception:
                result = (self.SUBJECT_TEMPLATE, self.INTRO_TEMPLATE)
            if not future.done():
                loop.call_soon_threadsafe(future.set_result, result)

        threading.Thread(target=run, daemon=True, name="MailerLLM").start()
        try:
            return await asyncio.wait_for(future, timeout=self.LLM_TIMEOUT)
        except Exception:
            return self.SUBJECT_TEMPLATE, self.INTRO_TEMPLATE

    # -- the mails -------------------------------------------------------------

    def send_persona(self, link, stats=None):
        """Mail the persona link. True when the server took the mail."""
        stats = stats or {}
        subject, intro = self._run(self._draft_async(self.PROMPT.format(
            subject_max=self.SUBJECT_MAX, intro_max=self.INTRO_MAX,
        )))
        body = self.BODY_TEMPLATE.format(
            intro=intro,
            link=link,
            expiry=stats.get("expiry", 0),
            logins_used=stats.get("logins_used", 0),
            login_limit=stats.get("login_limit", 0),
            link_ttl=const.PERSONA_TIMEOUT_SECONDS,
        )
        return self._send(subject, body)

    def send_summary(self, lines, attachments=None):
        """Mail the summary of the run. It carries no persona link.

        `attachments` is a list of (filename, text) pairs: the CSVs of the
        run. A single pair is accepted too, so a caller that has one file
        does not have to wrap it in a list.
        """
        body = "\n".join(lines)
        if attachments is None:
            attachments = []
        elif isinstance(attachments, tuple):
            attachments = [attachments]
        return self._send(self.SUMMARY_SUBJECT, body, attachments=attachments)

    def _send(self, subject, body, attachments=None):
        """Hand one message to the mail server. It never raises."""
        message = EmailMessage()
        message["From"] = self.sender or "brain-alpha-api@localhost"
        message["To"] = self.recipient or ""
        message["Subject"] = subject
        message.set_content(body)
        for filename, text in (attachments or []):
            message.add_attachment(
                text.encode("utf-8"), maintype="text", subtype="csv", filename=filename
            )
        try:
            self._run(self._deliver(message))
        except Exception as error:
            # The mail server is down or the message was refused: the run
            # goes on without the mail, but the failure is not silent.
            print(f"[notify] mail not sent: {error}")
            return False
        return True

    async def _deliver(self, message):
        if self.transport is not None:
            await self.transport(message)
            return
        from dotenv import load_dotenv
        load_dotenv()
        port = int(os.environ["SMTP_PORT"])
        # Port 465 is implicit TLS (SSL from the first byte); 587 is STARTTLS.
        use_tls = port == 465
        start_tls = None if use_tls else True
        await aiosmtplib.send(
            message,
            hostname=os.environ["SMTP_HOST"],
            port=port,
            use_tls=use_tls,
            start_tls=start_tls,
            username=os.environ["SMTP_USER"],
            password=os.environ["SMTP_PASSWORD"],
            timeout=30,
        )

    def _run(self, coro):
        """Run a coroutine on the loop of the mailer and wait for its result."""
        self.start()
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(
            timeout=self.SEND_TIMEOUT
        )


class PersonaWatcher(threading.Thread):
    """Mails the persona link as soon as the platform writes it.

    The link is written to `.brain/persona_url.txt` by the login, which
    then waits up to PERSONA_TIMEOUT_SECONDS for the browser to confirm
    it. A run that is detached from any terminal (nohup, systemd, cron)
    would leave nobody to click it, so the link is mailed instead.

    A link is only ever mailed once: the file is rewritten on every login,
    and a run that renews its session ten times must not send the same
    link ten times.
    """

    def __init__(self, path, mailer, interval=2.0, stats=None, tracker=None):
        super().__init__(daemon=True, name="PersonaWatcher")
        self.path = Path(path)
        self.mailer = mailer
        self.interval = interval
        self.stats = stats or (lambda: {})
        # The tracker keeps the last link it saw. The login deletes the file
        # once the persona is verified, so the file alone is not enough: a
        # confirmation faster than the poll would leave no link to mail.
        self.tracker = tracker
        self._sent = set()
        self._stop = threading.Event()

    def run(self):
        while not self._stop.is_set():
            url = self._read()
            if url and url not in self._sent:
                self._sent.add(url)
                self.mailer.send_persona(url, self.stats())
            self._stop.wait(self.interval)

    def _read(self):
        """The link of the persona, or an empty string when there is none."""
        try:
            url = self.path.read_text(encoding="utf-8").strip()
        except OSError:
            # The login writes the file and deletes it again: a moment
            # without it is normal, not an error.
            url = ""
        if not url and self.tracker is not None:
            url = self.tracker.persona_url
        return url

    def stop(self):
        self._stop.set()


class SessionWatchdog(threading.Thread):
    """Renews the session before it dies.

    The token lives four hours; a run can be longer. The stock guard only
    reacts to a 401, that is to say to a session that is already dead.
    The watchdog reads the time left on the token (a read-only
    GET /authentication, which costs no login) and renews the session
    while there is still time, so the run is never interrupted between two
    requests by a session that quietly expired.

    A renewal that fails does NOT stop the run: the old session is kept,
    the failure is counted, and the next attempt waits for the cooldown.
    After PROACTIVE_MAX_FAILURES renewals in a row the watchdog stops
    renewing — the run goes on with the session it has.
    """

    def __init__(self, login, run_state=None, interval=120,
                 threshold=const.RELOGIN_THRESHOLD_SECONDS, cooldown=1800,
                 max_failures=3):
        super().__init__(daemon=True, name="SessionWatchdog")
        self.login = login
        self.run_state = run_state
        self.interval = interval
        self.threshold = threshold
        self.cooldown = cooldown
        self.max_failures = max_failures
        self.renewals = 0
        self.failures = 0
        self._disabled = False
        self._last_attempt = None
        self._stop = threading.Event()

    def run(self):
        while not self._stop.is_set():
            self._stop.wait(self.interval)
            if self._stop.is_set():
                break
            if self._disabled:
                continue
            self._tick()

    def _tick(self):
        """One look at the session: renew it if it is about to die."""
        if self._disabled:
            return
        session = getattr(self.login, "session", None)
        if session is None:
            return
        expiry = self.login.check_login(session)
        if expiry <= 0 or expiry >= self.threshold:
            # No token, or a token with plenty of life left.
            return
        now = time.monotonic()
        if self._last_attempt is not None and now - self._last_attempt < self.cooldown:
            return
        self._last_attempt = now
        # `fatal=False`: a persona that was not verified in this branch does
        # not stop the run — the session of the run is still alive. The
        # renewal is tried again after the cooldown.
        new_session = self.login.force_login(fatal=False)
        if new_session is None:
            # The persona was not verified: keep the session we have and try
            # again after the cooldown.
            self.failures += 1
            if self.failures >= self.max_failures:
                self._disabled = True
            return
        self.failures = 0
        self.renewals += 1
        guard = getattr(self.run_state, "guard", None) if self.run_state else None
        if guard is not None and hasattr(guard, "adopt_session"):
            guard.adopt_session(new_session)

    def stop(self):
        self._stop.set()


class NotifyBundle:
    """Everything the notify feature adds to a run."""

    def __init__(self, run_state, tracker, counter, mailer, watcher, watchdog):
        self.run_state = run_state
        self.tracker = tracker
        self.counter = counter
        self.mailer = mailer
        self.watcher = watcher
        self.watchdog = watchdog

    def guard_for(self, session):
        """The guard of the run.

        `BudgetedSessionGuard` is read from the module globals at call
        time, so a test can replace it.
        """
        return BudgetedSessionGuard(
            self.tracker, session, counter=self.counter, run_state=self.run_state
        )

    def stop(self):
        """Stop the threads of the feature. Safe to call twice."""
        self.watcher.stop()
        self.watchdog.stop()
        self.watcher.join(timeout=5)
        self.watchdog.join(timeout=5)
        self.mailer.stop()


def build_notify(config, login):
    """Assemble the notify feature, or None when it is switched off.

    The switch is the environment variable BRAIN_NOTIFY=1, read from
    os.environ and NOT from .env: the .env of a machine must not be able
    to turn the feature on, because a test that calls main() would then
    send real mails. `config["NOTIFY_ENABLED"]` overrides the environment
    when it is True or False.

    When the feature is off nothing is built: no thread, no file, no
    connection to the mail server. The run behaves exactly as it did
    before the feature existed.
    """
    enabled = config.get("NOTIFY_ENABLED")
    if enabled is None:
        enabled = os.environ.get("BRAIN_NOTIFY") == "1"
    if not enabled:
        return None

    run_state = RunState()
    counter = LoginCounter(limit=config["LOGIN_DAILY_LIMIT"])
    tracker = LoginTracker(
        login, counter, run_state,
        max_persona_attempts=config["MAX_PERSONA_ATTEMPTS"],
    )

    from dotenv import load_dotenv
    load_dotenv()
    mailer = Mailer(
        recipient=os.environ.get("NOTIFY_EMAIL"),
        sender=os.environ.get("SMTP_USER"),
    )
    mailer.start()

    def stats():
        """What the mail says about the run: the numbers, never the model's."""
        session = tracker.session
        expiry = tracker.check_login(session) if session is not None else 0
        return {
            "expiry": expiry,
            "logins_used": counter.used(),
            "login_limit": counter.limit,
        }

    watcher = PersonaWatcher(
        tracker.persona_url_path, mailer,
        interval=config["PERSONA_POLL_INTERVAL"], stats=stats, tracker=tracker,
    )
    watchdog = SessionWatchdog(
        tracker, run_state=run_state,
        interval=config["WATCHDOG_INTERVAL"],
        cooldown=config["PROACTIVE_REFRESH_COOLDOWN"],
        max_failures=config["PROACTIVE_MAX_FAILURES"],
    )
    watcher.start()
    watchdog.start()
    return NotifyBundle(run_state, tracker, counter, mailer, watcher, watchdog)


def _session_rows(session_start):
    """The rows of THIS session, in the order the alphas were simulated.

    The five outcome files hold every run ever made. The rows of THIS run
    are the ones stamped at or after the moment the run started, so the
    summary mail can carry the alphas of the run alone.

    The order is the order of the simulation: the rows are sorted by
    `simulated_at` — the moment we POSTed /simulations — and numbered
    from 1. `simulated_at` is compared as a datetime, not as a string:
    the rows of the earlier runs were written in UTC and the rows of the
    newer ones in UTC+7, and a string comparison of the two would order
    them by the offset instead of by the moment.

    Two alphas posted in the same second share their `simulated_at`; the
    platform's own `alpha_created_at` breaks that tie, and the alpha id
    breaks a tie that is left.
    """
    start = datetime.fromisoformat(session_start)
    rows = []
    for name in const.OUTCOME_CSV_NAMES:
        path = const.RESULTS_DIR / name
        if not path.exists():
            continue
        with path.open(newline="", encoding="utf-8") as source:
            for row in csv.DictReader(source):
                stamp = row.get("simulated_at")
                if not stamp:
                    continue
                if datetime.fromisoformat(stamp) < start:
                    continue
                rows.append((datetime.fromisoformat(stamp), row))
    rows.sort(key=lambda pair: (pair[0], _created_at_key(pair[1]),
                                 pair[1].get("alpha_id") or ""))
    return [dict(row, stt=index) for index, (_, row) in enumerate(rows, start=1)]


def _created_at_key(row):
    """The platform's creation time of an alpha, as a sort key.

    A row without one (an alpha that died before it got an id) sorts last.
    """
    stamp = row.get("alpha_created_at")
    if not stamp:
        return datetime.max.replace(tzinfo=const.TZ)
    return datetime.fromisoformat(stamp)


def _session_branch_csvs(rows):
    """The rows of THIS session, one CSV per outcome branch.

    The file of a branch is written to `results/session_<name>.csv` and
    travels with the mail under its own name (`success_submit.csv`), so
    the reader gets a file that means the same thing as the one on disk
    while holding only the alphas of this run.

    A branch the run never took has no file: the mail carries no empty
    attachment, so the reader sees only the branches that happened.
    """
    fieldnames = ["stt"] + const.METRICS_CSV_COLUMNS
    grouped = {}
    for row in rows:
        outcome = row.get("outcome")
        outcome_file = const.OUTCOME_CSV_PATH.get(outcome)
        if outcome_file is None:
            continue
        grouped.setdefault(outcome_file.name, []).append(row)
    files = {}
    for name in const.OUTCOME_CSV_NAMES:
        branch_rows = grouped.get(name)
        if not branch_rows:
            continue
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=fieldnames)
        writer.writeheader()
        for row in branch_rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})
        path = const.RESULTS_DIR / f"session_{name}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(buffer.getvalue(), encoding="utf-8")
        files[name] = buffer.getvalue()
    return files


def _session_csv(session_start, out_path):
    """The rows of this session, in one CSV, numbered by simulation order."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["stt"] + const.METRICS_CSV_COLUMNS
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in _session_rows(session_start):
            writer.writerow({key: row.get(key, "") for key in fieldnames})
    return out_path


# ---------------------------------------------------------------------------
# The run: the aggregation of the pieces above.
# ---------------------------------------------------------------------------

def main(overrides=None):
    # The knobs of one run. Every value here changes what the run produces,
    # so they sit together in one dict at the top of the run.
    config = {
        # Keep only fields that are populated enough to backtest on: the
        # field's own coverage (fraction of the universe the field is
        # defined for) and its dateCoverage (fraction of the history the
        # field spans) must both clear the threshold. dateCoverage is missing
        # on ~4 % of records, and those rows fail the comparison.
        "MIN_COVERAGE": 0.8,
        # Draws only pick fields whose dataset_valueScore is strictly below
        # this. Applied when drawing, not when fetching, so the cache on disk
        # is unchanged. None disables the cut.
        "MAX_VALUE_SCORE": 4,
        # Draws only pick fields whose dataset_valueScore is at least this.
        # The mirror of MAX_VALUE_SCORE: it drops the cheapest datasets and
        # keeps the ones the platform rates highest. A missing score is NaN
        # and fails the comparison, so those rows are dropped too. None
        # disables the cut.
        "MIN_VALUE_SCORE": 1,
        # Operator calls allowed in one FASTEXPR. Counted on the rendered
        # text: nested calls count, and an operator that repeats its argument
        # multiplies the cost of everything below it (sqrt^3(f) = 5 + 4*25 = 105).
        "OPERATOR_LIMIT": 14,
        # Operators one join costs when it joins two bare fields with a
        # scale-sensitive binary operator: 1 binary + 2 rank() (see
        # ExpressionBuilder.SCALE_SENSITIVE). Measured, not tuned: lowering it
        # makes `build` underestimate the cost and overshoot OPERATOR_LIMIT.
        "JOIN_COST": 2,
        # The number of wrappers applied on top of the joined tree, drawn from
        # 0..POST_WRAPPERS. A wrapper here transforms the combined signal,
        # which is a position no leaf-level wrapper can reach.
        "POST_WRAPPERS": 1,
        # categoryid values the field draws are restricted to (see
        # Docs/categoryid.md). Empty keeps the draw uniform over the whole
        # catalog.
        "THEME": [],
        # Region codes the scope is drawn from (see config/scopes.yaml). Empty
        # draws the region uniformly over every region. Delay and universe are
        # not filtered: the delay is drawn among the region's (region, delay)
        # pairs and the universe among that pair's universes.
        "REGION": ['GLB'],
        # Master switch for reaching the platform. True may log in and
        # refetch; False keeps the run entirely on disk, reusing snapshots even
        # after they age out.
        "LOGIN_ALLOW": True,
        # n leaves need n-1 joins, which eats the operator budget: at n=60
        # only 5 operators remain and the expression degenerates into a bare
        # `add` chain.
        "FIELD_COUNTS": (2,3),
        # Alphas generated per entry of FIELD_COUNTS.
        # 60 for the re-test after the persona-TTL fix: two full batches of
        # 30, so a refill has to work.
        "ALPHA_COUNT": 45,
        # Worker processes. Measured on 1000 alphas (n=2, limit=14, 20 CPUs):
        # sequential 22 alpha/s, 4 processes 89, 8 processes 145, 16 processes
        # 181; threads were slower than one.
        "WORKERS": 16,
        # -- the knobs of the notify feature ------------------------------------
        # The platform allows 25 logins a day and 5 per minute, and it counts
        # the day in UTC. The run spends at most 15 of them: a session that
        # dies three times in a row must still leave the budget of the day
        # alone.
        "LOGIN_DAILY_LIMIT": 15,
        # How many times a persona may be asked for before the run gives up.
        # One: a second attempt would only spend another login of the day.
        "MAX_PERSONA_ATTEMPTS": 1,
        # How often the watchdog looks at the time left on the token.
        "WATCHDOG_INTERVAL": 120,
        # How often the persona link file is read.
        "PERSONA_POLL_INTERVAL": 2,
        # How long the watchdog waits before it tries to renew the session
        # again, after a renewal (successful or not).
        "PROACTIVE_REFRESH_COOLDOWN": 1800,
        # How many renewals in a row may fail before the watchdog stops
        # renewing. The run goes on with the session it has.
        "PROACTIVE_MAX_FAILURES": 3,
        # The switch of the notify feature. None means "ask the environment":
        # the feature is on when BRAIN_NOTIFY=1 is set in the environment of
        # the process. It is deliberately NOT read from .env — a .env on the
        # machine must not be able to turn the feature on, because a test
        # that calls main() would then send real mails.
        "NOTIFY_ENABLED": None,
    }
    # The overrides let a test drive a branch the default knobs never reach:
    # the offline branch, a smaller batch, another region. They are applied
    # after the defaults, so an override always wins.
    if overrides:
        config.update(overrides)

    # Field descriptions contain non-cp1252 characters (e.g. U+2011), so any
    # printout of the catalog would abort on the default Windows console
    # encoding.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    # The submit pipeline runs exactly when the platform is reachable.
    effective_submit_allow = config["LOGIN_ALLOW"]
    RunDisplay.mode(effective_submit_allow)

    # -- 2. A session for the platform --------------------------------------
    # One session serves every scope: logging in per scope would burn the
    # platform's login budget (5 per minute, 25 per day) for no reason.
    #
    # Two independent reasons to reach the platform, and they are kept apart:
    # the catalog may need refetching, and the token may be close to expiry.
    # The session is obtained whenever the platform is reachable, and
    # get_session() decides on its own whether the cached token still has
    # more than RELOGIN_THRESHOLD_SECONDS left — so a run that only reads
    # /operators still gets a guaranteed token window, and a run whose
    # catalog is still fresh still re-logs in before the token dies.
    login = BrainLogin()
    # The notify feature is built BEFORE the session is opened: the watcher
    # has to be watching the persona link file when the first login writes
    # it, or the very first link is never mailed.
    notify = build_notify(config, login) if effective_submit_allow else None
    session_start = datetime.now(const.TZ).isoformat(timespec="seconds")
    try:
        _run_the_pipeline(config, login, notify, effective_submit_allow,
                          session_start)
    finally:
        if notify is not None:
            notify.stop()


def _run_the_pipeline(config, login, notify, effective_submit_allow, session_start):
    """The steps of a run, from the catalog to the summary.

    It is a function of its own so that the threads of the notify feature
    can be stopped in one place: main() opens the try/finally around it.
    """
    # -- 1. The catalog of data fields --------------------------------------
    # The builder knows which fields exist in which scope and which of them
    # are worth drawing. Fetching is its job; this run only asks it to.
    builder = CatalogBuilder(
        config["MIN_COVERAGE"], refetch_stale=effective_submit_allow,
        max_value_score=config["MAX_VALUE_SCORE"],
        min_value_score=config["MIN_VALUE_SCORE"],
    )

    # The login the run uses: the plain one, or the one that counts the
    # logins of the day and watches the persona.
    login_for_run = notify.tracker if notify is not None else login
    data = None
    if effective_submit_allow:
        s, data = RunLogic.open_session(login_for_run)
        if s is None:
            return
    else:
        s, expiry = RunLogic.cached_session_expiry(login)
        if expiry is not None:
            RunDisplay.session_countdown(expiry)

    # -- 3. The operator table ----------------------------------------------
    operators, source = RunLogic.load_operators(data)
    if source == "loaded":
        RunDisplay.operators_loaded(operators)
    elif source == "written":
        RunDisplay.operators_written(operators)
    else:
        RunDisplay.operators_unavailable()
        return

    # -- 4. The field catalog on disk ----------------------------------------
    # run() fetches whatever it considers a miss, and with LOGIN_ALLOW off the
    # only misses left are absent scopes. Completing that fetch would need a
    # session this branch deliberately never opened.
    if not effective_submit_allow and builder.needs_download():
        RunDisplay.cache_incomplete()
        return

    builder.run(data)

    soonest = RunLogic.soonest_cache_expiry(builder)
    if soonest is not None:
        RunDisplay.cache_expiry(soonest, len(builder.scopes))

    # -- 5. The scope this run draws from ------------------------------------
    # Expression builder examples: two real MATRIX field ids from one cached
    # scope, run through every builder so the printed FASTEXPR is exactly what
    # the platform would receive. The snapshot id is printed because
    # frame_id + scope is what pins the two field ids to one catalog snapshot.
    scope = RunLogic.draw_scope(builder, config["REGION"])

    # -- 6. The builder -------------------------------------------------------
    expressions = ExpressionBuilder(
        builder, scope, config["THEME"], config["OPERATOR_LIMIT"],
        config["JOIN_COST"], config["POST_WRAPPERS"],
    )
    RunDisplay.pool(builder.cache.key(scope), expressions.pools, config["THEME"])
    if expressions.empty:
        RunDisplay.empty_pool(expressions.empty)

    # -- 7. The submit pipeline -----------------------------------------------
    progress = ProgressTracker()
    dispatcher = None
    dispatcher_thread = None
    stop_event = None
    guard = None
    result_offsets = RunLogic.result_offsets()
    if effective_submit_allow:
        if s is None:
            RunDisplay.no_session()
            return
        # Two branches, two different lookups. The stock guard is read from
        # the module globals at call time, so a test that replaces it still
        # replaces it. The guard of the notify feature is the budgeted one,
        # read from the module globals of its own name.
        if notify is not None:
            guard = notify.guard_for(s)
            notify.run_state.attach(
                guard=guard, dispatcher=None, stop_event=None,
            )
        else:
            guard = SessionGuard(login, s)
        dispatcher, dispatcher_thread, stop_event = RunLogic.start_dispatcher(guard, progress)
        if notify is not None:
            notify.run_state.attach(dispatcher=dispatcher, stop_event=stop_event)

    # -- 8. The alphas --------------------------------------------------------
    RunLogic.generate_alphas(
        expressions, operators, dispatcher, progress, effective_submit_allow,
        config["FIELD_COUNTS"], config["ALPHA_COUNT"], config["WORKERS"],
        run_state=notify.run_state if notify is not None else None,
    )

    # -- 9. The end of the submit pipeline ------------------------------------
    if dispatcher is not None:
        RunLogic.drain_dispatcher(dispatcher, dispatcher_thread, stop_event)

        # The session died during the run: the guard has tried one re-login.
        # If that did not work either (the token was revoked, or the persona
        # could not be verified within PERSONA_TIMEOUT_SECONDS), the run
        # stops here.
        if dispatcher.session_dead:
            RunDisplay.session_lost()

        RunDisplay.run_summary(dispatcher, guard, result_offsets)

    # -- 10. The summary of the run, by mail -----------------------------------
    if notify is not None:
        _mail_summary(notify, dispatcher, guard, session_start)


def _mail_summary(notify, dispatcher, guard, session_start):
    """Mail the summary of the run: the numbers and the alphas of this run.

    The mail carries no persona link: the link is only useful while the
    persona is waiting, and this mail is about a run that is over.

    The attachments are the CSVs of THIS run: the alphas of the run in one
    file, and one file per decision branch — the alphas that were
    submitted, the ones that were blocked by a system error, the ones
    whose check failed, the ones that were never eligible. A branch the
    run never took has no file to attach.
    """
    lines = []
    attachments = []
    alphas = 0
    rows = _session_rows(session_start)
    try:
        path = _session_csv(session_start, const.RESULTS_DIR / "session_alphas.csv")
        attachments.append(("session_alphas.csv", path.read_text(encoding="utf-8")))
        alphas = len(rows)
    except OSError as error:
        print(f"[notify] session CSV not written: {error}")
    for name, text in _session_branch_csvs(rows).items():
        attachments.append((name, text))
    lines.append(f"Alphas của run: {alphas}")
    lines.append(f"Session re-logins: {getattr(guard, 'refresh_count', 0)}")
    lines.append(f"401 gặp: {getattr(guard, 'count_401', 0)}")
    lines.append(f"Persona failed: {getattr(guard, 'persona_failed', False)}")
    lines.append(f"Login hôm nay: {notify.counter.used()}/{notify.counter.limit}")
    if notify.run_state.reason:
        lines.append(f"Lý do dừng: {notify.run_state.reason}")
    notify.mailer.send_summary(lines, attachments=attachments)


if __name__ == "__main__":
    main()
