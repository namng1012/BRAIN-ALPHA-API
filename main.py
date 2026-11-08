import csv
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed

from tqdm import tqdm

from Functions.submit import config as cfg
from Functions.generation.alpha_worker import AlphaWorker
from Functions.catalog.cache import CATALOG_MAX_AGE_SECONDS
from Functions.catalog.data import BrainData, CatalogBuilder
from Functions.display.display import ProgressTracker, display_lines
from Functions.generation.expression_builder import ExpressionBuilder
from Functions.auth.login import RELOGIN_THRESHOLD_SECONDS, BrainLogin
from Functions.catalog.operator_table import OPERATORS_CSV_PATH, OperatorTable
from Functions.utils.random import IntegerSampler
from Functions.submit.result_store import ResultStore
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher


# ---------------------------------------------------------------------------
# The knobs of one run. Every value here changes what the run produces, so
# they sit together above `main()` instead of inside it.
# ---------------------------------------------------------------------------

# Keep only fields that are populated enough to backtest on: the field's own
# coverage (fraction of the universe the field is defined for) and its
# dateCoverage (fraction of the history the field spans) must both clear the
# threshold. dateCoverage is missing on ~4 % of records, and those rows
# fail the comparison.
MIN_COVERAGE = 0.8

# Draws only pick fields whose dataset_valueScore is strictly below this.
# Applied when drawing, not when fetching, so the cache on disk is unchanged.
# None disables the cut.
MAX_VALUE_SCORE = 4

# Draws only pick fields whose dataset_valueScore is at least this. The
# mirror of MAX_VALUE_SCORE: it drops the cheapest datasets and keeps the
# ones the platform rates highest. A missing score is NaN and fails the
# comparison, so those rows are dropped too. None disables the cut.
MIN_VALUE_SCORE = 1

# Operator calls allowed in one FASTEXPR. Counted on the rendered text:
# nested calls count, and an operator that repeats its argument multiplies
# the cost of everything below it (sqrt^3(f) = 5 + 4*25 = 105).
OPERATOR_LIMIT = 14

# Operators one join costs when it joins two bare fields with a
# scale-sensitive binary operator: 1 binary + 2 rank() (see
# ExpressionBuilder.SCALE_SENSITIVE). Measured, not tuned: lowering it makes
# `build` underestimate the cost and overshoot OPERATOR_LIMIT.
JOIN_COST = 2

# The number of wrappers applied on top of the joined tree, drawn from
# 0..POST_WRAPPERS. A wrapper here transforms the combined signal, which
# is a position no leaf-level wrapper can reach.
POST_WRAPPERS = 1

# categoryid values the field draws are restricted to (see
# Docs/categoryid.md). Empty keeps the draw uniform over the whole catalog.
THEME = []

# Region codes the scope is drawn from (see config/scopes.yaml). Empty draws
# the region uniformly over every region. Delay and universe are not
# filtered: the delay is drawn among the region's (region, delay) pairs and
# the universe among that pair's universes.
REGION = ['GLB']

# Master switch for reaching the platform. True may log in and refetch; False
# keeps the run entirely on disk, reusing snapshots even after they age out.
LOGIN_ALLOW = True

# n leaves need n-1 joins, which eats the operator budget: at n=60 only
# 5 operators remain and the expression degenerates into a bare `add` chain.
FIELD_COUNTS = (2,)

# Alphas generated per entry of FIELD_COUNTS.
# 30 for the phase-C stress test: verify reactive refill + logic stable.
ALPHA_COUNT = 30

# Worker processes. Measured on 1000 alphas (n=2, limit=14, 20 CPUs):
# sequential 22 alpha/s, 4 processes 89, 8 processes 145, 16 processes 181;
# threads were slower than one.
WORKERS = 16


def main():
    # Field descriptions contain non-cp1252 characters (e.g. U+2011), so any
    # printout of the catalog would abort on the default Windows console
    # encoding.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    # The submit pipeline runs exactly when the platform is reachable.
    effective_submit_allow = LOGIN_ALLOW
    print(f"LOGIN_ALLOW = {LOGIN_ALLOW}")
    if effective_submit_allow:
        print("Online mode: LOGIN_ALLOW=True → submit pipeline enabled")
    else:
        print("Offline mode: LOGIN_ALLOW=False → only generate expressions")

    # -- 1. The catalog of data fields --------------------------------------
    # The builder knows which fields exist in which scope and which of them
    # are worth drawing. Fetching is its job; this run only asks it to.
    builder = CatalogBuilder(
        MIN_COVERAGE, refetch_stale=LOGIN_ALLOW, max_value_score=MAX_VALUE_SCORE,
        min_value_score=MIN_VALUE_SCORE,
    )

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
    data = None
    if LOGIN_ALLOW:
        s = login.get_session()
        if s is None:
            return
        data = BrainData(s, login.base_url)
    else:
        # Reporting the countdown costs no login: check_login only reads the
        # cached session, so it tells the user how much run time the current
        # token still guarantees without spending any of the 25-logins/day
        # budget.
        s = login.load_session()
        if s is not None:
            expiry = login.check_login(s)
            print(
                f"Session valid for {expiry}s "
                f"({expiry / 60:.1f} min); "
                f"re-login at {RELOGIN_THRESHOLD_SECONDS}s remaining."
            )

    # -- 3. The operator table ----------------------------------------------
    # /operators is not scope-scoped and its table changes far more slowly
    # than the field catalog, so it is cached as a single CSV: the file on
    # disk is the answer, and the platform is only asked when the file is
    # absent.
    #
    # Three cases, in this order:
    #   - the CSV exists: load it, no request, no login spent;
    #   - no CSV but a session is open: fetch it and cache it;
    #   - no CSV and no session: neither load nor fetch is possible.
    if OPERATORS_CSV_PATH.exists():
        operators = OperatorTable.load()
        print(f"Loaded {len(operators)} operators from {OPERATORS_CSV_PATH}")
    elif data is not None:
        operators = OperatorTable(data).fetch()
        print(f"Wrote {len(operators)} operators to {OPERATORS_CSV_PATH}")
    else:
        print(
            f"Error: no operator table at {OPERATORS_CSV_PATH} and LOGIN_ALLOW "
            "is False, so it cannot be fetched."
        )
        return

    # -- 4. The field catalog on disk ----------------------------------------
    # run() fetches whatever it considers a miss, and with LOGIN_ALLOW off the
    # only misses left are absent scopes. Completing that fetch would need a
    # session this branch deliberately never opened.
    if not LOGIN_ALLOW and builder.needs_download():
        print("LOGIN_ALLOW is False and the cache is incomplete; nothing fetched.")
        return

    builder.run(data)

    # Which cache expires first decides whether the next run needs a login, so
    # the countdown is reported for the soonest-to-expire scope rather than
    # all 41 — the run itself prints the one it actually samples.
    soonest = None
    for scope in builder.scopes:
        paths = builder.cache.cached(scope)
        if paths is None:
            continue
        left = builder.cache.expires_in_seconds(paths)
        if soonest is None or left < soonest[0]:
            soonest = (left, builder.cache.key(scope))
    if soonest is not None:
        left, key = soonest
        state = "expired" if left <= 0 else "expires in"
        print(
            f"Cache ({len(builder.scopes)} scopes, {CATALOG_MAX_AGE_SECONDS / 86400:.0f}d max age): "
            f"{key} {state} {abs(left):.0f}s ({abs(left) / 86400:.2f} d)"
        )

    # -- 5. The scope this run draws from ------------------------------------
    # Expression builder examples: two real MATRIX field ids from one cached
    # scope, run through every builder so the printed FASTEXPR is exactly what
    # the platform would receive. The snapshot id is printed because
    # frame_id + scope is what pins the two field ids to one catalog snapshot.
    #
    # The draw follows the shape of config/scopes.yaml: region, then the
    # (region, delay) pair, then a universe of that pair. Each step is uniform
    # over its own level, so a region with many scopes (USA 12, EUR 10) is not
    # favoured over one with a single scope.
    regions = REGION or sorted({p["region"] for p in builder.pairs})
    region = regions[IntegerSampler.sample((0, len(regions) - 1))]
    in_region = [p for p in builder.pairs if p["region"] == region]
    pair = in_region[IntegerSampler.sample((0, len(in_region) - 1))]
    universes = pair["universes"]
    scope = {
        "region": pair["region"],
        "delay": pair["delay"],
        "universe": universes[IntegerSampler.sample((0, len(universes) - 1))],
    }

    # -- 6. The builder -------------------------------------------------------
    expressions = ExpressionBuilder(
        builder, scope, THEME, OPERATOR_LIMIT, JOIN_COST, POST_WRAPPERS
    )
    print(f"\nPool in {builder.cache.key(scope)} (theme={THEME}): {expressions.pools}")
    if expressions.empty:
        print(
            f"Empty pool: {expressions.empty} — these types cannot be drawn "
            f"(min {ExpressionBuilder.MIN_POOL_SIZE})."
        )

    # -- 7. The submit pipeline -----------------------------------------------
    # Three slots run in parallel, sharing ONE session through the
    # SessionGuard. A BRAIN session lives about four hours, enough for the
    # whole run; if it dies halfway the guard re-logins EXACTLY ONCE (persona
    # included), and if the persona cannot be verified the whole run stops —
    # no spam (25 logins per day).
    #
    # Without a valid session nothing can be submitted: running with
    # LOGIN_ALLOW=False is the offline mode, it only reads the cache on disk.
    dispatcher = None
    stop_event = threading.Event()
    dispatcher_thread = None
    progress = ProgressTracker()
    if effective_submit_allow:
        if s is None:
            print("No session — simulation cannot be submitted.")
            return
        guard = SessionGuard(login, s)
        dispatcher = SubmitDispatcher(
            guard,
            slots=cfg.SUBMIT_SLOTS,
            progress_tracker=progress,
            store=ResultStore(),
        )
        progress.quota = dispatcher.quota
        dispatcher_thread = threading.Thread(
            target=dispatcher.run, args=(stop_event,), daemon=True
        )
        dispatcher_thread.start()

    # -- 8. The alphas --------------------------------------------------------
    # Each alpha is printed the moment its worker finishes it (first done,
    # first out), not in submission order and not after the whole batch.
    total_futures = len(FIELD_COUNTS) * ALPHA_COUNT
    with ProcessPoolExecutor(
        WORKERS, initializer=AlphaWorker.init_worker, initargs=(expressions, operators)
    ) as pool:
        futures = [
            pool.submit(AlphaWorker.generate, n)
            for n in FIELD_COUNTS for _ in range(ALPHA_COUNT)
        ]
        with tqdm(total=total_futures, desc="Generating", unit="alpha") as pbar:
            # The dispatcher writes its own lines through this bar, so the
            # reverse that leaves the priority queue does not tear it.
            if dispatcher is not None:
                dispatcher.pbar = pbar
            for done, future in enumerate(as_completed(futures), start=1):
                n, profile = future.result()
                # KHOAN update progress.update_simulated() ở đây — chỉ count khi POST thành công
                # (moved to the dispatcher slot, right after HTTP 2xx)
                if profile is None:
                    pbar.update(1)
                    pbar.write(f"[{done}] N={n}  skipped: no field available in this scope.")
                    continue
                expression = profile["expression"]
                identical = ExpressionBuilder.replicate(profile) == expression
                pbar.update(1)
                pbar.set_description(f"Generating [{progress.get_status()}]")
                for line in display_lines(
                    done, n, profile, expression, identical, effective_submit_allow
                ):
                    pbar.write(line)

                # The payload the platform would receive for this alpha: the
                # expression under "regular", and the settings it is measured with.
                # The readable form is what goes on the platform: it holds the same
                # expression with named sub-calls and a comment, and its expansion
                # is verified to have the original AST. Without it the raw
                # expression is submitted.
                readable = profile.get("readable_expression")
                payload = ExpressionBuilder.simulation_payload(
                    profile, readable if readable else expression,
                )

                # The same expression under `reverse`, the platform's negation: the
                # candidate to submit when the alpha's sign comes out wrong. It has
                # its own payload and its own description, because it is a
                # different alpha.
                reversed_readable = profile.get("reverse_readable_expression")
                reversed_payload = None
                if effective_submit_allow and reversed_readable:
                    reversed_payload = ExpressionBuilder.simulation_payload(
                        profile, reversed_readable,
                    )

                # The payload goes onto the queue of the dispatcher. The reverse
                # is attached right away: the dispatcher only uses it when the
                # original shows a sharpe below the threshold.
                #
                # Reactive refill: maintain at most SUBMIT_SLOTS payloads pending.
                # Wait if the queue is already full, until a slot finishes and
                # takes the next job.
                if dispatcher is not None:
                    while dispatcher.pending_count() >= dispatcher.slots:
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
                            "expression": reversed_readable or expression,
                            "scope": profile["scope"],
                            "source": "reverse",
                        } if reversed_readable else None,
                    })

    # -- 9. The end of the submit pipeline ------------------------------------
    if dispatcher is not None:
        # Wait until the queues are empty and every slot is done.
        dispatcher.drain(timeout=3600)
        stop_event.set()
        dispatcher_thread.join()

        # The session died during the run: the guard has tried one re-login.
        # If that did not work either (the token was revoked, or the persona
        # could not be verified within PERSONA_TIMEOUT_SECONDS), the run
        # stops here.
        if dispatcher.session_dead:
            print(
                "Session lost during the run. The run has stopped: a re-login "
                "requires browser verification (persona), and it was already "
                "attempted once."
            )

        _print_run_summary(dispatcher, guard)


def _print_run_summary(dispatcher, guard):
    """Print what the run did: the verdicts, the quota, the session.

    The reader of a long run needs the numbers of the run in one place:
    how many alphas took which branch, how much quota was spent, whether
    the session had to be replaced, and how often the platform throttled
    the client. Every one of these is read back from the files the run
    wrote, so the summary cannot disagree with the result.
    """
    counts = Counter()
    sharpes = []
    alpha_ids = []
    for name in ("success_submit.csv", "submitable.csv",
                 "passcheck_unsubmitable.csv", "potential_submit.csv",
                 "failed_submit.csv"):
        path = cfg.RESULTS_DIR / name
        if not path.exists():
            continue
        with path.open(newline="") as f:
            for row in csv.DictReader(f):
                counts[row["outcome"]] += 1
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
        above = sum(1 for s in sharpes if s > cfg.SUBMIT_SHARPE_THRESHOLD)
        below = sum(1 for s in sharpes if s < cfg.REVERSE_SHARPE_THRESHOLD)
        print(f"  sharpe > {cfg.SUBMIT_SHARPE_THRESHOLD} (submit-eligible) : {above}")
        print(f"  sharpe < {cfg.REVERSE_SHARPE_THRESHOLD} (wrong sign)      : {below}")
    print(f"  quota used today : {dispatcher.quota.used()}/{dispatcher.quota.daily}")
    print(f"  quota remaining  : {dispatcher.quota.remaining()}")
    print(f"  session re-logins: {guard.refresh_count} "
          f"(401 seen: {guard.count_401}, after a refresh: {guard.count_401_after_refresh})")
    print(f"  persona failed   : {getattr(guard, 'persona_failed', False)}")
    print(f"  simulations 429  : {dispatcher.api.sim_429_count} "
          f"(waited {dispatcher.api.sim_429_wait_total}s)")
    print(f"  duplicate alphas : {len(alpha_ids) - len(set(alpha_ids))}")
    print(f"  trace file       : {cfg.SUBMIT_TRACE_LOG_PATH}")


if __name__ == "__main__":
    main()
