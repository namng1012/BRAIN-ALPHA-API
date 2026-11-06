import json
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed

from Functions.alpha_worker import AlphaWorker
from Functions.cache import CATALOG_MAX_AGE_SECONDS
from Functions.data import BrainData, CatalogBuilder
from Functions.expression_builder import ExpressionBuilder
from Functions.login import RELOGIN_THRESHOLD_SECONDS, BrainLogin
from Functions.operators import OPERATORS_CSV_PATH, OperatorTable
from Functions.random import IntegerSampler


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
ALPHA_COUNT = 1

# Worker processes. Measured on 1000 alphas (n=2, limit=14, 20 CPUs):
# sequential 22 alpha/s, 4 processes 89, 8 processes 145, 16 processes 181;
# threads were slower than one.
WORKERS = 16


def main():
    # Field descriptions contain non-cp1252 characters (e.g. U+2011), so any
    # printout of the catalog would abort on the default Windows console
    # encoding.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(f"LOGIN_ALLOW = {LOGIN_ALLOW}")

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

    # -- 7. The alphas --------------------------------------------------------
    # Each alpha is printed the moment its worker finishes it (first done,
    # first out), not in submission order and not after the whole batch.
    with ProcessPoolExecutor(
        WORKERS, initializer=AlphaWorker.init_worker, initargs=(expressions, operators)
    ) as pool:
        futures = [
            pool.submit(AlphaWorker.generate, n)
            for n in FIELD_COUNTS for _ in range(ALPHA_COUNT)
        ]
        for done, future in enumerate(as_completed(futures), start=1):
            n, profile = future.result()
            if profile is None:
                print(f"[{done}] N={n}  skipped: no field available in this scope.")
                continue
            expression = profile["expression"]
            identical = ExpressionBuilder.replicate(profile) == expression
            print(f"[{done}] N={n} ops={profile['operator_count']} identical={identical}  {expression}")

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
            print(json.dumps(payload, indent=2))

            # The readable version, printed under the original so both can be
            # compared.
            if readable:
                print(readable)

            # The description the platform asks for, a separate field of the
            # alpha.
            if "description" in profile:
                print(profile["description"])

            # The same expression under `reverse`, the platform's negation: the
            # candidate to submit when the alpha's sign comes out wrong. It has
            # its own payload and its own description, because it is a
            # different alpha.
            reversed_readable = profile.get("reverse_readable_expression")
            if reversed_readable:
                reversed_payload = ExpressionBuilder.simulation_payload(
                    profile, reversed_readable,
                )
                print(json.dumps(reversed_payload, indent=2))
                print(reversed_readable)
            if "reverse_description" in profile:
                print(profile["reverse_description"])


if __name__ == "__main__":
    main()
