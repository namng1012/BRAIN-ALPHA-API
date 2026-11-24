"""The run: the display half, the logic half, and the entry point.

Everything else lives in `Functions/`:

- `Functions.notify` — the notify feature of a run: the persona mail, the
  session watchdog, the budget of the logins, the summary of the run;
- `Functions.trigger` — what asks for a run: the mailbox that carries the
  order, the child process that runs it, the server that waits, the unit
  of systemd and the knobs a trigger may set;
- `Functions.pipeline` — the order of the steps of a run.

`main` is their API: the names of those packages are imported here, and
the tests reach them through it. The aliases at the bottom of this file
are the SAME objects as the ones in `Functions/` — not copies — so a test
that replaces one of them here replaces it everywhere it is used.
"""

import csv
import io
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from datetime import datetime

# `os` and `subprocess` are not used by the run itself: they are the seam
# the tests patch to observe the child process the trigger starts
# (`Functions.trigger.process` uses them). They are imported here so the
# tests can reach them through `main.os` / `main.subprocess`.
import os
import subprocess

from Functions import constants as const
from Functions.generation.alpha_worker import AlphaWorker
from Functions.catalog.data import BrainData, CatalogBuilder
from Functions.display.display import ProgressBar, display_lines
from Functions.generation.expression_builder import ExpressionBuilder
from Functions.auth.login import BrainLogin
from Functions.catalog.operator_table import OperatorTable
from Functions.utils.random import IntegerSampler
from Functions.submit.result_store import ResultStore
from Functions.submit.dispatcher import SubmitDispatcher
from Functions.auth.session_guard import SessionGuard

# The notify feature lives in its own package. The names are imported here
# because they are the API of `main`: the tests reach them through it.
from Functions.notify.bundle import build_notify as _build_notify
from Functions.notify.login import BudgetedSessionGuard, LoginTracker
from Functions.notify.mailer import Mailer
from Functions.notify.session_report import SessionReport
from Functions.notify.state import (
    LoginCounter,
    RunState,
    clear_mail_thread,
    read_mail_thread,
)
from Functions.notify.summary import RunSummary
from Functions.notify.watchers import PersonaWatcher, SessionWatchdog

# The trigger lives in its own package: what asks for a run, the child
# process that runs it, the server that waits, and the knobs a trigger
# may set.
from Functions.pipeline.pipeline import RunPipeline, StopHandler
from Functions.trigger.knobs import RUN_OVERRIDES_ENV, TriggerKnobs
from Functions.trigger.mail_trigger import (
    MAIL_SCAN_LIMIT,
    TRIGGER_STOP_SUBJECT,
    TRIGGER_SUBJECT,
    MailTrigger,
)
from Functions.trigger.process import LOG_TAIL_LINES, MAIL_THREAD_ENV, RunTrigger
from Functions.trigger.server import TRIGGER_TOKEN_ENV, TriggerServer
from Functions.trigger.service import SystemdService

# ---------------------------------------------------------------------------
# The API of `main`: the names the tests reach it through.
#
# They are ALIASES of the names in `Functions/` — the same objects, not
# copies — so a test that replaces one of them here replaces it in the
# package too. The functions that were moved keep their old names as
# thin wrappers, because the seam of a test is the name it patches.
# ---------------------------------------------------------------------------

parse_mail_knobs = TriggerKnobs.parse
run_overrides_from_env = TriggerKnobs.from_env

mail_trigger_matches = MailTrigger.subject_starts_run
mail_stop_matches = MailTrigger.subject_stops_run
mail_body_stop_matches = MailTrigger.body_stops_run
mail_body_status_matches = MailTrigger.body_asks_status
imap_host = MailTrigger.imap_host

_authorised = TriggerServer.authorised
systemd_unit_text = SystemdService.unit_text
install_service = SystemdService.install


def _build_trigger_app(trigger=None):
    """The app of the server: three routes and one run at a time."""
    return TriggerServer(trigger).build_app()


def build_notify(config, login):
    """Assemble the notify feature, or None when it is switched off.

    The mailer of the run is the `Mailer` of this module, read at call
    time: replacing it here replaces it in the feature too.
    """
    return _build_notify(config, login, mailer_class=Mailer)


def _install_stop_handler(notify):
    """Make SIGTERM stop the run instead of killing it.

    The handler's run state is returned: it is the state the generation
    watches, so a run without the notify feature can cancel the alphas it
    has not started yet.
    """
    handler = StopHandler(notify)
    handler.install()
    return handler.run_state


def _run_the_pipeline(config, login, notify, effective_submit_allow, session_start,
                      run_state=None):
    """The steps of a run, from the catalog to the summary.

    The pipeline holds the order of the steps; this is the seam the
    tests patch, so the name stays here even though the body moved.
    """
    RunPipeline(
        logic=RunLogic,
        display=RunDisplay,
        builder_class=CatalogBuilder,
        expression_class=ExpressionBuilder,
        guard_class=SessionGuard,
        summary=_mail_summary,
        run_state=run_state,
    ).run(config, login, notify, effective_submit_allow, session_start)


def _mail_summary(notify, dispatcher, guard, session_start):
    """Mail the summary of the run: the numbers and the alphas of this run."""
    RunSummary(notify, dispatcher, guard, session_start).mail()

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
    def run_mode(mode, region, theme_field):
        """The mode of the run, and the two knobs it decided."""
        if mode == "regular":
            print("Run mode: regular → every region, every category")
        else:
            print(f"Run mode: theme → REGION={region}, THEME_FIELD={theme_field}")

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
    def pool(scope_key, pools, theme_field):
        print(f"\nPool in {scope_key} (theme_field={theme_field}): {pools}")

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
        # The status is set BEFORE the bar advances: the bar of a terminal
        # then shows the status and the count of the same alpha, and the
        # progress line of a log file holds both too.
        pbar.set_description(f"Generating [{progress.get_status()}]")
        pbar.update(1)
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
        """Print what the run did: the verdicts, the session.

        The reader of a long run needs the numbers of the run in one place:
        how many alphas took which branch, whether the session had to be
        replaced, and how often the platform throttled the client. Every one
        of these is read back from the files the run wrote, so the summary
        cannot disagree with the result.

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
        print(f"  session re-logins: {guard.refresh_count} "
              f"(401 seen: {guard.count_401}, after a refresh: {guard.count_401_after_refresh})")
        print(f"  persona failed   : {getattr(guard, 'persona_failed', False)}")
        print(f"  simulations 429  : {dispatcher.api.sim_429_count} "
              f"(waited {dispatcher.api.sim_429_wait_total}s)")
        print(f"  duplicate alphas : {len(alpha_ids) - len(set(alpha_ids))}")
        print(f"  trace file       : {const.MEASURED_TRACE_LOG_PATH}")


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

    # The entropy streams of the scope draw. A stream is the second coordinate
    # of the entropy, so two draws that shared one would replay the same
    # number; the two steps of the draw must not be tied together.
    SCOPE_REGION_STREAM = 80
    SCOPE_PAIR_STREAM = 81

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
    def apply_mode(config):
        """The two narrowing knobs, as the mode of the run decides them.

        `MODE=theme` leaves them as they are: the run follows `REGION` and
        `THEME_FIELD`, and an empty one narrows nothing. `MODE=regular` takes
        everything — every region, every category — so both knobs are
        emptied to say so.

        The mode is applied HERE, once, after every override has landed, so
        that every reader of `REGION` and `THEME_FIELD` downstream sees the
        same value. Deciding it in two places would let the scope be drawn
        from one set of regions and the fields from another.
        """
        if config.get("MODE") == "regular":
            config["REGION"] = []
            config["THEME_FIELD"] = []
        return config

    @staticmethod
    def draw_scope(builder, region_codes):
        """Draw the (region, delay) pair this run works on, and its universes.

        The draw follows the shape of config/scopes.yaml: region, then the
        (region, delay) pair. Each step is uniform over its own level, so a
        region with many pairs (USA 2, EUR 2) is not favoured over one with a
        single pair.

        The two steps sit on two entropy streams. A stream is the second
        coordinate of the entropy, so two draws that shared one would replay the
        same number — the region and the pair would then be tied together.

        The UNIVERSE is NOT drawn here: it is drawn per alpha, out of the
        universes of this pair (see `ExpressionBuilder._draw_universe`). A run
        that drew one universe for all of its alphas would spend the whole run
        on one book, and its archive would say nothing about the other
        universes of the region.
        """
        regions = region_codes or sorted({p["region"] for p in builder.pairs})
        region = regions[IntegerSampler.sample(
            (0, len(regions) - 1), None, RunLogic.SCOPE_REGION_STREAM
        )]
        in_region = [p for p in builder.pairs if p["region"] == region]
        pair = in_region[IntegerSampler.sample(
            (0, len(in_region) - 1), None, RunLogic.SCOPE_PAIR_STREAM
        )]
        return {
            "region": pair["region"],
            "delay": pair["delay"],
            "universes": list(pair["universes"]),
        }

    @staticmethod
    def start_dispatcher(guard, progress):
        """Start the submit pipeline in its own thread.

        Three slots run in parallel, sharing ONE session through the
        SessionGuard. A BRAIN session lives about four hours, enough for the
        whole run; if it dies halfway the guard re-logs in EXACTLY ONCE (persona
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

        The pool is shut down by hand rather than by the `with` block alone.
        The `with` block waits for every task, and the tasks that have not
        started yet are started anyway on the way out — so a run that was
        stopped would go on to build the ninety alphas it was told to stop
        building. `cancel_futures=True` drops them: only the ones already
        running in a worker are waited for, and those are the ones that are
        already paid for.
        """
        total_futures = len(field_counts) * alpha_count
        with ProcessPoolExecutor(
            workers, initializer=AlphaWorker.init_worker, initargs=(expressions, operators)
        ) as pool:
            try:
                # The run state is asked BEFORE the first task is submitted: a
                # run that was told to stop has nothing to submit, and the
                # check inside the loop below comes too late — by then the
                # workers have already picked up the tasks.
                if run_state is not None and run_state.halted:
                    return
                futures = [
                    pool.submit(AlphaWorker.generate, n)
                    for n in field_counts for _ in range(alpha_count)
                ]
                with ProgressBar(total_futures, desc="Generating", unit="alpha") as pbar:
                    # The dispatcher writes its own lines through this bar, so the
                    # reverse that leaves the priority queue does not tear it.
                    if dispatcher is not None:
                        dispatcher.pbar = pbar
                    for done, future in enumerate(as_completed(futures), start=1):
                        if run_state is not None and run_state.halted:
                            # The run was told to stop: the expressions that were
                            # not started are not started at all. The ones that
                            # are already running in a worker are left to finish
                            # — killing them would throw away an expression that
                            # is already paid for.
                            break
                        try:
                            n, profile = future.result()
                        except BrokenProcessPool:
                            # A worker died. The usual reason is the one the
                            # server itself caused: the run was stopped with
                            # SIGTERM to the whole process group, so the workers
                            # of the pool died with it. The run stops here; the
                            # summary of the run is still written.
                            if run_state is None or not run_state.halted:
                                raise
                            break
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
            finally:
                if sys.exc_info()[0] is not None:
                    # The run was interrupted — the SIGTERM handler raises
                    # SystemExit. The workers are killed instead of waited for:
                    # the expressions they were building were never posted, so
                    # nothing the operator asked for is lost by dropping them,
                    # and waiting for them would answer the stop with a wait of
                    # a minute instead of ending at once.
                    pool.kill_workers()
                pool.shutdown(wait=True, cancel_futures=True)
    @staticmethod
    def drain_dispatcher(dispatcher, dispatcher_thread, stop_event):
        """Wait until the queues are empty and every slot is done.

        The wait is BOUNDED, on two levels:

        - Each simulation has its OWN deadline
          (`SUBMIT_SIMULATION_DEADLINE_SECONDS`), counted from the moment
          it was POSTed. `dispatcher.drain()` enforces it while it waits: a
          simulation over its deadline is cancelled on the platform and
          written down, and the slot polling it is freed. A deadline shared
          by the whole drain would be a deadline RELATIVE to the drain, so a
          simulation posted late would be cut early — measured on the real
          run of 2026-11-19, where two healthy alphas of 9.5 and 6.6 min
          were cancelled by a 900 s budget that belonged to the drain and
          not to them.
        - The drain itself has a HARD cap (`SUBMIT_DRAIN_TIMEOUT_SECONDS`),
          which is the answer to "the operator asked to stop — how long may
          they wait?". It is larger than the per-simulation deadline, so the
          per-simulation deadline normally decides and this cap only cuts
          the tail.

        `join(timeout=...)` is what makes the hard cap real: a `join()`
        without a timeout waits for the slot for ever, even after `drain`
        gave up. The slots are daemon threads, so the ones that are still
        working die with the process — the run does not hang on them.

        When the drain gives up, the simulations that are still on the
        platform are CANCELLED: a simulation left in the platform's queue
        keeps one of its seven concurrency slots for the rest of the day.
        Every new simulation of the next run pays for it with a 429.
        Walking away is what the drain must not do.
        """
        deadline = time.monotonic() + const.SUBMIT_DRAIN_TIMEOUT_SECONDS
        finished = dispatcher.drain(timeout=max(0, deadline - time.monotonic()))
        stop_event.set()
        if not finished:
            dispatcher.cancel_pending()
        dispatcher_thread.join(timeout=max(0, deadline - time.monotonic()))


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
        # Operators allowed in one FASTEXPR. Counted on the rendered
        # text the way the platform counts it: a function call and an infix
        # arithmetic or comparison operator each count as one (measured on the
        # 493 archived alphas: the platform's operatorCount equals this count
        # for 493 of 493, residual zero). Nested calls count, and an operator
        # that repeats its argument multiplies the cost of everything below it
        # (sqrt^3(f) = 5 + 4*25 = 105).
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
        "THEME_FIELD": [],
        # Region codes the scope is drawn from (see config/scopes.yaml). Empty
        # draws the region uniformly over every region. Delay and universe are
        # not filtered: the delay is drawn among the region's (region, delay)
        # pairs, and the universe is drawn per alpha among that pair's
        # universes.
        "REGION": ['GLB'],
        # The mode of the run: `theme` follows the two knobs above, `regular`
        # takes everything and empties them. The mode is the decision about
        # the run, so it outranks the knobs it covers: `REGION=USA` together
        # with `MODE=regular` is a run over every region.
        "MODE": "theme",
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
        #
        # The cooldown is the pause between two persona links. The platform
        # keeps a link alive for PERSONA_TIMEOUT_SECONDS, so a link that was
        # not confirmed is dead long before the next attempt — which is the
        # point: the next attempt asks for a FRESH link, and the operator
        # gets a mail with a link that can actually be opened.
        "PROACTIVE_REFRESH_COOLDOWN": 1800,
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
    # The knobs the trigger of a remote run sets, in the environment of the
    # run. They arrive as JSON so a list and a tuple keep their shape:
    # `FIELD_COUNTS=(2,3)` must not become the string "2,3".
    config.update(TriggerKnobs.from_env())
    # The mode decides what the two narrowing knobs mean, so it is applied
    # after every override has landed: one place, one value, and every
    # reader downstream sees the same REGION and THEME_FIELD.
    RunLogic.apply_mode(config)

    # Field descriptions contain non-cp1252 characters (e.g. U+2011), so any
    # printout of the catalog would abort on the default Windows console
    # encoding.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    # The submit pipeline runs exactly when the platform is reachable.
    effective_submit_allow = config["LOGIN_ALLOW"]
    RunDisplay.mode(effective_submit_allow)
    RunDisplay.run_mode(config["MODE"], config["REGION"], config["THEME_FIELD"])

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
    # SIGTERM is caught, not obeyed. The default action of SIGTERM kills
    # the process at once, without running the `finally` below — so the
    # summary mail with the CSVs of the run would never go out. The server
    # stops a run with SIGTERM (see RunTrigger.stop), so this is the path
    # of a run that was asked to stop: it has to end cleanly and report.
    #
    # The state the handler carries is handed to the pipeline: it is what the
    # generation watches, so a stop cancels the alphas that have not started
    # yet instead of waiting for the process pool to finish them.
    run_state = _install_stop_handler(notify)
    try:
        _run_the_pipeline(config, login, notify, effective_submit_allow,
                          session_start, run_state=run_state)
    finally:
        if notify is not None:
            notify.stop()


if __name__ == "__main__":
    if "--serve" in sys.argv:
        TriggerServer().serve(mail="--mail" in sys.argv)
    elif "--install-service" in sys.argv:
        path = SystemdService.install(mail="--mail" in sys.argv)
        print(f"[service] unit written to {path}")
        print("[service] systemctl --user daemon-reload")
        print("[service] systemctl --user enable --now brain-trigger.service")
    else:
        main()
