"""The run: the display half, the logic half, and the entry point.

Everything else lives in `Functions/`:

- `Functions.notify` — the notify feature of a run: the persona mail, the
  session watchdog, the budget of the logins, the summary of the run;
- `Functions.trigger` — what asks for a run: the mailbox that carries the
  order, the child process that runs it, the server that waits, the unit
  of systemd and the knobs a trigger may set;
- `Functions.pipeline` — the order of the steps of a run;
- `Functions.catalog`, `Functions.generation`, `Functions.auth`,
  `Functions.submit`, `Functions.display` — the catalog, the expression
  builder, the session, the simulation pipeline and the terminal output
  the run uses.

`main` is their API: the names of those packages are imported here, and
the tests reach them through it. The aliases at the bottom of this file
are the SAME objects as the ones in `Functions/` — not copies — so a test
that replaces one of them here replaces it everywhere it is used.
"""

import csv
import io
import random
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
from Functions.display import ProgressBar, display_lines
from Functions.generation.expression_builder import ExpressionBuilder
from Functions.generation.llm.stats import LlmStats
from Functions.auth.login import BrainLogin
from Functions.catalog.operator_table import OperatorTable
from Functions.submit.result_store import ResultStore
from Functions.submit.dispatcher import SubmitDispatcher
from Functions.submit.spa_store import SpaStore, spa_pool, spa_pool_error
from Functions.auth.session_guard import SessionGuard

# The notify feature lives in its own package. The names are imported here
# because they are the API of `main`: the tests reach them through it.
from Functions.notify.bundle import build_notify as _build_notify
from Functions.notify.login_budget import (
    BudgetedSessionGuard,
    LoginCounter,
    LoginTracker,
)
from Functions.notify.mail_thread import clear_mail_thread, read_mail_thread
from Functions.notify.mailer import Mailer
from Functions.notify.run_state import RunState
from Functions.notify.session_report import SessionReport
from Functions.notify.summary import RunSummary
from Functions.notify.watchers import PersonaWatcher, SessionWatchdog

# The trigger lives in its own package: what asks for a run, the child
# process that runs it, the server that waits, and the knobs a trigger
# may set.
from Functions.pipeline import RunPipeline, StopHandler
from Functions.trigger.knobs import (
    NARROWING_KNOBS as _NARROWING_KNOBS,
    RUN_OVERRIDES_ENV,
    TriggerKnobs,
    apply_mode as _apply_mode,
    effective_regions,
)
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
mail_body_report_matches = MailTrigger.body_asks_report
mail_body_verify_matches = MailTrigger.body_asks_verify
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
    def run_mode(mode, knobs):
        """The mode of the run, and the knobs it decided.

        Every narrowing knob is printed, not only the two the run used to
        have: a knob that is not echoed is a knob whose loss nobody can see.
        The simulation mode is printed too, because it decides how every
        alpha reaches the platform.
        """
        sim_mode = knobs.get("SIM_MODE", const.SIM_MODE_DEFAULT)
        if mode == "regular":
            print(f"Run mode: regular → every region, every category "
                  f"(sim: {sim_mode})")
            return
        parts = ", ".join(f"{name}={knobs[name]}" for name in RunLogic.NARROWING_KNOBS)
        print(f"Run mode: {mode} → {parts} (sim: {sim_mode})")

    @staticmethod
    def aligned_total(alignment):
        """The total of the run, when it was raised to a whole number of batches.

        The modes that post in batches have a total that does not fill
        whole batches raised to the next one that does (`regular` is
        refused instead). The operator asked for a number, and the run
        uses another one: the difference is printed, so it is never a
        silent change.
        """
        if not alignment:
            return
        print(f"Total alpha: {alignment['requested_total']} → "
              f"{alignment['aligned_total']} "
              f"(divisible by {alignment['batch_divisor']} — alphas per batch)")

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
        # The counts are the counts the DRAW sees: the theme, the
        # subcategory, the dataset and the value-score cut are all applied
        # to them. So the line says which filters narrowed the pool — the
        # number alone does not say what it is a number OF.
        print(f"\nPool in {scope_key} (theme_field={theme_field}): {pools}")

    @staticmethod
    def spa_scope(scope, rows, universes=()):
        """The (region, delay) a `spa-regular` run is pinned to, and its tables.

        Printed once, before the generation: the pair is drawn out of the
        store, so the operator has to see which market the run was pinned to
        and which universes its alphas will draw from — the pool line below
        shows the catalog, which this mode never reads.
        """
        drawn = ", ".join(universes) if universes else scope["universe"]
        print(f"\nSPA scope: {scope['region']}_{scope['delay']} "
              f"({rows} measured alphas) — UNIVERSE drawn per alpha from: {drawn}")

    @staticmethod
    def no_session():
        print("No session — simulation cannot be submitted.")

    @staticmethod
    def pruned_regions(regions, delay_codes, universe_names):
        """The regions the scope knobs left no scope for.

        A region whose every (region, delay) pair is narrowed away is not
        drawn from. It is reported, not dropped in silence: the operator
        asked for it, and the reason it is not there is in the knobs.
        """
        print(
            f"Pruned regions (no scope left): {regions} "
            f"— DELAY={delay_codes}, UNIVERSE={universe_names}"
        )

    @staticmethod
    def skipped_alpha(pbar, done, n, reason=None):
        pbar.update(1)
        pbar.write(f"[{done}] N={n}  skipped: {reason or 'no field available in this scope'}.")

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
            "requires browser verification (persona), and it did not succeed."
        )

    @staticmethod
    def llm_stats(line):
        """The LLM counters of the run, as one line at the end of the generation.

        One line per run, not one per alpha: the counters answer "did the model
        contribute anything, and how did it fail", and ninety lines would bury
        that answer. The per-run aggregate is all that is kept.
        """
        print(f"[llm] {line}")

    @staticmethod
    def run_summary(dispatcher, guard, session_start=None, mode="theme"):
        """Print what the run did: the verdicts, the session.

        The reader of a long run needs the numbers of the run in one place:
        how many alphas took which branch, whether the session had to be
        replaced, and how often the platform throttled the client. Every one
        of these is read back from the files the run wrote, so the summary
        cannot disagree with the result.

        The rows are read from the `session_` files of the days the run
        touched: those files are cleared when the run starts, so they hold
        the alphas of this run and of nothing else. A run that crosses
        midnight has its first rows in the folder of the day it started on
        and its last rows in the folder of the next one.
        """
        counts = Counter()
        sharpes = []
        alpha_ids = []
        start = (datetime.fromisoformat(session_start)
                 if session_start else None)
        for day in const.day_dirs_from(start):
            for branch in const.all_branches():
                path = day / f"session_{branch}.csv"
                if not path.exists():
                    continue
                with path.open("rb") as f:
                    text = f.read().decode("utf-8")
                if not text.strip():
                    continue
                for row in csv.DictReader(io.StringIO(text, newline="")):
                    # A row whose outcome is not one the run can write is a
                    # row that was cut in half by a run that was killed while
                    # it was writing: only the first letters of the outcome
                    # survived. It is skipped, not fatal: the summary of a
                    # run that took hours must not be lost because of one torn
                    # line at the end of a file.
                    outcome = row.get("outcome")
                    if outcome not in const.OUTCOMES:
                        continue
                    # A row of an EARLIER run. The session files are cleared
                    # for the mode of the run, but a run of another mode
                    # leaves its rows behind, and the summary would count
                    # them as alphas of this one. The moment of the POST
                    # (`simulated_at`) is the moment the run can be judged by.
                    stamp = row.get("simulated_at")
                    if start is not None and stamp:
                        try:
                            if datetime.fromisoformat(stamp) < start:
                                continue
                        except (TypeError, ValueError):
                            pass
                    counts[outcome] += 1
                    if row.get("alpha_id"):
                        alpha_ids.append(row["alpha_id"])
                    try:
                        sharpes.append((float(row["sharpe"]),
                                        const.sharpe_threshold(
                                            row.get("mode") or mode,
                                            row.get("delay"),
                                            region=row.get("region")),
                                        row.get("region")))
                    except (TypeError, ValueError):
                        pass

        print("\n=== run summary ===")
        print(f"  alphas processed : {sum(counts.values())}")
        for outcome, count in counts.most_common():
            print(f"    {outcome:26s} {count:4d}")
        if sharpes:
            # The line counts the alphas whose sharpe clears the threshold
            # of their mode — NOT the candidates. The two are different
            # numbers since 2026-11-28: the modes that follow the platform
            # (`regular`, `theme-regular`, `spa-regular`) also ask for the
            # fitness and the turnover, so an alpha whose sharpe clears the
            # threshold can still be written into the fail branch. The count
            # of the candidates is the count of the outcome `potential`
            # above, and the label of these two lines does not name it.
            #
            # The comparison is the one of the region: CHN compares the
            # SIGNED sharpe, every other region compares its magnitude (see
            # `const.clears_threshold`). The label says so, because the
            # count of CHN is not a count of magnitudes.
            above = sum(1 for s, t, reg in sharpes
                        if const.clears_threshold(s, t, reg))
            below = len(sharpes) - above
            print(f"  sharpe >= mode threshold : {above}")
            print(f"  sharpe <  mode threshold : {below}")
        print(f"  session re-logins: {guard.refresh_count} "
              f"(401 seen: {guard.count_401}, after a refresh: {guard.count_401_after_refresh})")
        print(f"  persona failed   : {getattr(guard, 'persona_failed', False)}")
        print(f"  simulations 429  : {dispatcher.api.sim_429_count}")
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

    # The knobs that narrow what the run draws. They live in
    # `Functions.trigger.knobs`, because the watcher of the mailbox needs
    # them too: it has to apply the mode before it checks the scope of a
    # mail, or it would refuse a mail that the run would have accepted.
    NARROWING_KNOBS = _NARROWING_KNOBS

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
        """The narrowing knobs, as the mode of the run decides them.

        The body lives in `Functions.trigger.knobs`, because the watcher
        of the mailbox applies the mode too — before it checks the scope
        of a mail. Two copies of this decision would let the watcher
        refuse a mail that the run accepts, or the other way round.
        """
        return _apply_mode(config)

    @staticmethod
    def scope_pool(builder, region_codes, delay_codes=(), universe_names=()):
        """The pool of scopes this run draws its alphas from.

        The pool is the shape of config/scopes.yaml: the regions the run may
        draw, the (region, delay) pairs of each of them, and the universes of
        each pair. Every alpha of the run draws its own scope out of it (see
        `ExpressionBuilder._draw_scope`), so the pool is what bounds the run,
        not a scope that the whole run would share.

        The three scope knobs narrow the pool, and they narrow it together:
        a scope (region, delay, universe) stays in the pool when its region
        is among `REGION`, its delay among `DELAY` and its universe among
        `UNIVERSE`. An empty knob does not narrow: an empty `REGION` means
        every region the catalog holds, an empty `DELAY` every delay, an
        empty `UNIVERSE` every universe.

        A region whose scopes are all narrowed away is PRUNED — it is left
        out of the pool and reported (`pruned_regions`), because a region
        that cannot be drawn from is a fact the operator has to see. A pool
        left with no scope at all is a configuration error and raises: the
        run would produce no alpha, and the reason is in the configuration,
        not in the platform.
        """
        regions = region_codes or sorted({p["region"] for p in builder.pairs})
        delays = set(delay_codes) if delay_codes else None
        universes = set(universe_names) if universe_names else None
        pairs_by_region = {}
        universes_by_pair = {}
        pruned_regions = []
        for region in regions:
            pairs = []
            for pair in builder.pairs:
                if pair["region"] != region:
                    continue
                if delays is not None and pair["delay"] not in delays:
                    continue
                names = [name for name in pair["universes"]
                         if universes is None or name in universes]
                if not names:
                    continue
                pairs.append(pair)
                universes_by_pair[(region, pair["delay"])] = list(names)
            if not pairs:
                pruned_regions.append(region)
                continue
            pairs_by_region[region] = pairs
        if not pairs_by_region:
            # The wording is the one of `TriggerKnobs.scope_pool_error`,
            # so the operator reads the same sentence whether the watcher
            # of the mailbox caught the empty pool or the run did. The
            # pairs are the ones of THIS builder, so the scopes the
            # message lists are the scopes the run would have drawn from.
            raise ValueError(
                TriggerKnobs.scope_pool_error(
                    region_codes or (), delay_codes or (), universe_names or (),
                    builder.pairs,
                )
            )
        return {
            "regions": [region for region in regions if region in pairs_by_region],
            "pairs_by_region": pairs_by_region,
            "universes_by_pair": universes_by_pair,
            "pruned_regions": pruned_regions,
        }

    @staticmethod
    def start_dispatcher(guard, progress, mode="theme", sim_mode=None):
        """Start the simulation pipeline in its own thread.

        The slots run in parallel, sharing ONE session through the
        SessionGuard. A BRAIN session lives about four hours, enough for the
        whole run; if it dies halfway the guard re-logs in EXACTLY ONCE (persona
        included), and if the persona cannot be verified the whole run stops —
        no spam (25 logins per day).

        Without a valid session nothing can be simulated: running with
        LOGIN_ALLOW=False is the offline mode, it only reads the cache on disk.
        """
        dispatcher = SubmitDispatcher(
            guard,
            progress_tracker=progress,
            store=ResultStore(mode=mode),
            mode=mode,
            multi=sim_mode,
        )
        stop_event = threading.Event()
        dispatcher_thread = threading.Thread(
            target=dispatcher.run, args=(stop_event,), daemon=True
        )
        dispatcher_thread.start()
        return dispatcher, dispatcher_thread, stop_event

    @staticmethod
    def spa_scope(region_codes, delay_codes, universe_names):
        """The one scope a `spa-regular` run blends from, and its rows.

        The run is pinned to ONE (region, delay) for its whole length. It has
        to be: the platform locks those two settings of a batch, so a run that
        drew them per alpha would split its batches.

        The UNIVERSE is NOT pinned: it is not locked by the platform, it
        travels in the payload of each alpha, and each table is a table of its
        own. So the run draws the universe per alpha out of the tables that
        share the drawn (region, delay), and only the FIRST scope's rows are
        read here, for the display line. A universe knob that names one
        universe leaves one table, and then every alpha reads it.

        The pool is the store's, not the platform's: only a table that holds
        `SPA_MIN_LEGS` measured alphas can offer a pair. The (region, delay)
        is drawn uniformly over the pairs that have at least one such table.
        No scope at all raises with the message of `spa_store.spa_pool_error`,
        which lists why each scope the knobs kept was refused.

        An empty `REGION` means `DEFAULT_REGION` here, exactly as the watcher
        of the mailbox read it before accepting the mail: the two ends have to
        resolve the knobs to the same scope, or a mail is accepted and the run
        refuses it.
        """
        region_codes = effective_regions(region_codes or ())
        pool = spa_pool(region_codes, delay_codes or (), universe_names or ())
        if not pool["scopes"]:
            raise ValueError(
                spa_pool_error(region_codes, delay_codes or (), universe_names or ())
            )
        pairs = sorted({(region, delay) for region, delay, _, _ in pool["scopes"]})
        region, delay = random.choice(pairs)
        universes = sorted(
            universe for r, d, universe, _ in pool["scopes"]
            if (r, d) == (region, delay)
        )
        scope = {"region": region, "delay": delay, "universe": universes[0]}
        store = SpaStore()
        rows = store.read(scope)
        store.close()
        return scope, rows, universes

    @staticmethod
    def build_payloads(profile, expression, online):
        """Build the simulation payload of one alpha.

        The payload the platform would receive for this alpha is the expression
        under "regular", and the settings it is measured with. The readable form
        is what goes on the platform: it holds the same expression with named
        sub-calls and a comment, and its expansion is verified to have the
        original AST. Without it the raw expression is submitted.
        """
        readable = profile.get("readable_expression")
        payload = ExpressionBuilder.simulation_payload(
            profile, readable if readable else expression,
        )
        return payload

    @staticmethod
    def enqueue_alpha(dispatcher, profile, expression, payload, run_state=None):
        """Put one alpha on the dispatcher's queue, waiting for a free slot.

        Reactive refill: maintain at most SUBMIT_SLOTS payloads pending.
        Wait if the queue is already full, until a slot finishes and takes the
        next job.

        The wait has an exit: when the session dies the slots stop taking jobs,
        so a queue that stays full would wait for ever. The run_state and the
        dispatcher are asked before every round of the wait.
        """
        while dispatcher.pending_count() >= dispatcher.pending_limit():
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
            # The two operator counts travel with the alpha: the row of the
            # CSV has to say how many operators the alpha spends, and the
            # row is written by the slot, far from the builder.
            "operator_count": profile.get("operator_count"),
            "operator_count_effective": profile.get("operator_count_effective"),
            "unique_data_fields": profile.get("unique_data_fields"),
            # The metadata of the fields the alpha reads, the settings it
            # is measured with, and the arm it belongs to. The dispatcher
            # writes them into the evolve ledger, and the ledger is the only
            # thing that carries what an alpha taught back to the next
            # draw — so they have to travel with the alpha.
            "data_fields": profile.get("data", {}).get("fields", []),
            "settings": profile.get("settings", {}),
            "arm": profile.get("arm"),
            # The recipe of a blend: the template, the weight, the two rows of
            # the table and their sharpe. The row is written by the slot, far
            # from the builder, so this travels with the alpha. None — and then
            # four empty columns — for every alpha of every other mode.
            "sources": profile.get("sources"),
        })

    @staticmethod
    def generate_alphas(expressions, operators, dispatcher, progress, online,
                        field_counts, alpha_count, workers, run_state=None, spa=None):
        """Generate the alphas in the process pool and hand them to the dispatcher.

        Each alpha is printed the moment its worker finishes it (first done,
        first out), not in submission order and not after the whole batch.

        The run_state is asked before every new task: a run that was told to
        stop (the login budget is gone, the persona failed) does not keep
        submitting work to a platform it can no longer reach.

        `spa` is `(scope, rows, universes, neutralization)` for a run of
        `spa-regular` and None otherwise. It is handed to every worker: the
        (region, delay) is pinned, and the universe of each alpha is drawn in
        the worker out of `universes`, reading that table's rows there.

        The pool is shut down by hand rather than by the `with` block alone.
        The `with` block waits for every task, and the tasks that have not
        started yet are started anyway on the way out — so a run that was
        stopped would go on to build the ninety alphas it was told to stop
        building. `cancel_futures=True` drops them: only the ones already
        running in a worker are waited for, and those are the ones that are
        already paid for.
        """
        total_futures = len(field_counts) * alpha_count
        llm_stats = LlmStats()
        with ProcessPoolExecutor(
            workers, initializer=AlphaWorker.init_worker,
            initargs=(expressions, operators, spa),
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
                    # The dispatcher writes its own lines through this bar, so a
                    # line from a slot thread does not tear it.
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
                            n, profile, skip_reason = future.result()
                        except BrokenProcessPool:
                            # A worker died. The usual reason is the one the
                            # server itself caused: the run was stopped with
                            # SIGTERM to the whole process group, so the workers
                            # of the pool died with it. The run stops here; the
                            # summary of the run is still written.
                            if run_state is None or not run_state.halted:
                                raise
                            break
                        # Do not update progress.update_simulated() here — count only after a successful POST
                        # (moved to the dispatcher slot, right after HTTP 2xx)
                        if profile is None:
                            RunDisplay.skipped_alpha(pbar, done, n, skip_reason)
                            if run_state is not None:
                                run_state.note_skip(skip_reason or "unknown")
                            continue
                        # The counters of the LLM calls of this alpha, added to
                        # the totals of the run: one bounded summary at the end,
                        # not a line per alpha.
                        llm_stats.merge(profile.pop("llm_stats", None))
                        expression = profile["expression"]
                        # A blend has no `tree` to replay, so the "identical"
                        # check has nothing to compare with. It is not a doubt
                        # about the alpha: the blend was rendered from the
                        # template, and there is no second rendering of it.
                        identical = (
                            ExpressionBuilder.replicate(profile) == expression
                            if "tree" in profile else True
                        )
                        RunDisplay.generated_alpha(
                            pbar, done, n, profile, expression, identical, progress, online
                        )

                        payload = RunLogic.build_payloads(profile, expression, online)

                        if dispatcher is not None:
                            RunLogic.enqueue_alpha(
                                dispatcher, profile, expression, payload,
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
                RunDisplay.llm_stats(llm_stats.summary())

    @staticmethod
    def close_dispatcher_input(dispatcher):
        """Tell the dispatcher that no more alphas will come.

        The dispatcher of the mode `theme` buffers its alphas per
        (region, delay) pair, so a buffer that is not full has to be
        SEALED before the run ends — otherwise the alphas that wait in it
        would never be simulated.
        """
        if dispatcher is not None:
            dispatcher.close_input()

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
        keeps one of its eight concurrency slots for the rest of the day.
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
        # Draws only pick fields whose dataset_valueScore is at most this.
        # Applied when drawing, not when fetching, so the cache on disk is
        # unchanged. None disables the cut.
        "MAX_VALUE_SCORE": 6,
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
        "POST_WRAPPERS": 2,
        # categoryid values the field draws are restricted to (see
        # Docs/platform/categoryid.md). Empty lets every leaf draw its own category
        # out of the archive of its scope.
        "THEME_FIELD": [],
        # subcategoryid values the field draws are restricted to. Empty means
        # every subcategory. A subcategory belongs to exactly one category
        # (the id is prefixed with it), so naming one narrows the category
        # too.
        "SUB_CATEGORY": [],
        # datasetid values the field draws are restricted to. Empty means
        # every dataset. A dataset belongs to exactly one subcategory, so
        # naming one narrows the subcategory and the category too.
        "DATASET": [],
        # Neutralization modes the alpha is measured with (see
        # ExpressionBuilder.NEUTRALIZATIONS). Empty keeps the random draw:
        # fresh weights per call from NEUTRALIZATION_WEIGHT_RANGE. A non-empty list
        # FORCES the neutralization to one of the modes it names, and the
        # decay and the truncation follow the family of that mode.
        "NEUTRALIZATION": [],
        # Region codes the scope is drawn from (see config/scopes.yaml). Empty
        # draws the region uniformly over every region.
        "REGION": ['GLB'],
        # Delays the scope is drawn from. Empty draws the delay among the
        # (region, delay) pairs of the region drawn before it.
        "DELAY": [],
        # Universe names the scope is drawn from. Empty draws the universe
        # among the universes of the (region, delay) pair drawn before it.
        # A universe name is not globally unique (TOP3000 is a universe of
        # both USA and GLB), so the scope is always the full triple.
        "UNIVERSE": [],
        # The mode of the run: `theme` follows the two knobs above, `regular`
        # takes everything and empties them, `theme-regular` follows the two
        # knobs like `theme` but scores like `regular`. The mode is the
        # decision about the run, so it outranks the knobs it covers:
        # `REGION=USA` together with `MODE=regular` is a run over every
        # region.
        "MODE": "theme",
        # How the simulations are posted: `multi` (the default) sends them in
        # batches, `single` sends one simulation per alpha. It is independent
        # of MODE, and the webmail can set it with a `SIM_MODE=` line.
        "SIM_MODE": const.SIM_MODE_DEFAULT,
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
        "WORKERS": 4,
        # -- the knobs of the notify feature ------------------------------------
        # The platform allows 25 logins a day and 5 per minute, and it counts
        # the day in UTC. The run spends at most 15 of them: a session that
        # dies three times in a row must still leave the budget of the day
        # alone.
        "LOGIN_DAILY_LIMIT": 15,
        # How many times a persona may be asked for before the run gives up.
        # One: a second attempt would only spend another login of the day.
        "MAX_PERSONA_ATTEMPTS": 1,
        # How often the renewal looks at the time left on the token.
        # The read is a GET /authentication — read-only, it costs no login —
        # but the renewal has to reach its second moment while the token
        # still has more than SESSION_RENEW_SECOND_SECONDS left, or that
        # moment is missed and the mail about it comes after the token died.
        "SESSION_RENEW_POLL_SECONDS": const.SESSION_RENEW_POLL_SECONDS,
        # How often the persona link file is read.
        "PERSONA_POLL_INTERVAL": 2,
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
    RunDisplay.run_mode(config["MODE"], config)
    RunDisplay.aligned_total(config.get("ALPHA_TOTAL_ALIGNED"))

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
