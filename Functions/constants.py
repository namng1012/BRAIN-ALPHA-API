"""Every constant of the project, in one place.

The constants here are read as `const.NAME` at call time (never
`from ... import NAME`), so a test can patch one value on this module and
every user sees it.

What is NOT here:

- The knobs of one run — the coverage threshold, the operator limit, the
  number of alphas. Those live in `main.py`, above `main()`: they are the
  choice of one run, not a property of the project.
- The class-level constants. They are the parameters of one operator
  family (the entropy streams of a sampler, the ranges of a window) and
  are read as `Class.NAME` from the code that owns them.

The paths are derived from the location of this file, so they point at the
repository root no matter where the package is imported from.
"""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

# The repository root. Every path below is relative to it.
REPO_ROOT = Path(__file__).resolve().parents[1]

# The timezone every timestamp of the project is written in: UTC+7 (ICT).
# The platform answers with its own timestamps (US/Eastern), so the two are
# not comparable by eye; the files of the project are written in the time
# zone of the person who reads them.
TZ = timezone(timedelta(hours=7))

# ---------------------------------------------------------------------------
# Platform
# ---------------------------------------------------------------------------

# The BRAIN platform. The environment variable points the whole project at
# another host (a mock server in the tests).
BRAIN_API_URL = os.environ.get("BRAIN_API_URL", "https://api.worldquantbrain.com")

# The BRAIN catalog and simulation endpoints are scoped by
# (instrumentType, region, delay, universe), but `OPTIONS /simulations` publishes
# exactly one instrumentType ("EQUITY"), so it is a platform constant rather
# than a free parameter of the experiment.
INSTRUMENT_TYPE = "EQUITY"

# ---------------------------------------------------------------------------
# Filesystem
# ---------------------------------------------------------------------------

# The local catalog cache: one snapshot per (scope, field type).
CACHE_DIR = REPO_ROOT / "cache"

# The operator table, next to the scope snapshots in the cache folder.
OPERATORS_CSV_PATH = CACHE_DIR / "operators.csv"

# Every valid scope tuple, as enumerated in config/scopes.yaml. The list is a
# snapshot of OPTIONS /simulations, so a scope the platform has since dropped
# would fail the catalog request instead of being silently skipped.
SCOPES_PATH = REPO_ROOT / "config" / "scopes.yaml"

# The taxonomy of the catalog: the categories, the subcategories and the
# datasets, as enumerated in config/taxonomy.yaml. A trigger may name a
# value of any of the three levels, and a name that is not in this file is
# refused at the door rather than hours later inside the platform.
TAXONOMY_PATH = REPO_ROOT / "config" / "taxonomy.yaml"

# The runtime state of the login: the session cache and the persona link.
#
# BRAIN_STATE_DIR moves it somewhere else. A run that is tested offline
# needs its own folder: the login log of the day is shared by every run
# of the machine, so a test that used the folder of the project would
# spend the budget of the day of the operator — and the run would stop
# with "login_cap" before it produced a single alpha.
STATE_DIR = Path(os.environ.get("BRAIN_STATE_DIR", REPO_ROOT / ".brain"))

# Where the measurement of every alpha is stored. `results/` is gitignored.
#
# BRAIN_RESULTS_DIR moves the whole output tree somewhere else. It exists
# because `results/` is gitignored: a `git clean -fdx` in another session
# of the same workspace deletes it, and with it the measurement of a run
# that took hours to produce. The stress test points it outside the repo
# for exactly that reason.
#
# The tree is split by day: every run writes into `results/<YYYY-MM-DD>/`,
# so the files of one day are read together and the alphas of yesterday
# are not mistaken for the alphas of today. The day is the UTC+7 day
# (the timezone every timestamp of the project is written in), taken at
# the moment the module is imported — i.e. when the run starts.
RESULTS_ROOT = Path(os.environ.get("BRAIN_RESULTS_DIR", REPO_ROOT / "results"))


# ---------------------------------------------------------------------------
# The evolve ledger
# ---------------------------------------------------------------------------
#
# The ledger is the record every alpha leaves behind: one JSON line per
# alpha, with the fields it read and the measurement the platform gave it.
# The mechanism reads the ledger to learn which datasets are worth drawing,
# so it is the only place the run's own experience is kept.
#
# It lives in its own folder at the root of the repository, and that folder
# is gitignored: the ledger is the product of a run, not source code, and it
# is written every day.
#
# BRAIN_EVOLVE_DIR moves the whole tree somewhere else (a backup disk, a
# folder outside the repository). The default is inside the repository, so a
# project that was moved to another machine starts with an empty ledger
# instead of failing: the folder is created on the first write.
EVOLVE_DIR = Path(os.environ.get("BRAIN_EVOLVE_DIR", REPO_ROOT / "Evolve"))

# The SPA store: every measured alpha that clears the SPA bar (below) is
# copied into `SPAlphas/`, one table per (region, delay, universe), whatever
# the mode verdict was. A table is three aligned files — `sharpe.dat` and
# `fitness.dat` (float64, memory-mapped) and `expression.txt` (one raw
# expression per line) — row i of each file is the same alpha.
#
# BRAIN_SPA_DIR moves the store somewhere else. The folder is created on
# first use, so a fresh clone on another machine starts with it in place.
SPA_DIR = Path(os.environ.get("BRAIN_SPA_DIR", REPO_ROOT / "SPAlphas"))

# Each table also carries `count.txt`: real count; this minimum; reached (see SpaStore).
SPA_COUNT_MIN = 5

# The fewest rows a table must hold for `spa-regular` to blend from it. A blend
# needs a PAIR, so this floor is a pair count in disguise: 9 rows give 36 pairs,
# and the number of distinct blends a run can build from 36 pairs is already far
# above the number of alphas it asks for. Below it, a run would spend its slots
# re-measuring near-copies of a handful of signals.
SPA_MIN_LEGS = 9

# The fewest long positions and the fewest short positions an alpha must hold on
# each side. An alpha whose book is one-sided — or too thin — is not a candidate
# of any mode, and is not stored as a SPA leg either: a blend of two thin books
# is a thin book.
#
# The two counts are read from `is.longCount`/`is.shortCount` of the platform
# payload. A count the platform did not give is an absence of information, so it
# fails the floor rather than passing it — the same convention a `None` sharpe
# follows (`clears_threshold`).
COUNT_FLOOR = 250

# The band of `long_count / short_count` an alpha must sit in to be STORED as a
# SPA leg, and only there: the balance of the book says something about a blend
# fetching two legs of one table, and nothing about a candidate of another mode.
# `short_count` of 0 fails by construction — the ratio is undefined, and no
# table of a bilateral market may store a book with one side empty.
SPA_BALANCE_BAND = (0.8, 1.2)

# The mode that builds SECONDARY alphas by blending what the store already
# holds. It reads no field catalog and knows no theme. Its alphas are NOT stored
# back: a blend of blends would let the store feed itself, and the alpha of the
# next run would be a blend of a blend of a blend.
SPA_MODE = "spa-regular"

# The SPA bar: sharpe above the strong threshold alone, or above the
# with-fitness threshold together with fitness above the fitness minimum.
# The bar differs by delay (see `spa_qualifies`): the constants below are
# the delay-1 bar; the delay-0 bar is `SPA_*_DELAY0`.
#
# The comparison is on the MAGNITUDE everywhere but the regions of
# SIGNED_REWARD_REGIONS (CHN), where it is on the SIGNED value with its own
# higher bar — the same convention `clears_threshold` follows, because a
# wrong-signed alpha of CHN cannot be negated and traded the other way.
SPA_SHARPE_STRONG = 1.3
SPA_SHARPE_WITH_FITNESS = 1.0
SPA_FITNESS_MIN = 1.0
SPA_SHARPE_STRONG_BY_REGION = {"CHN": 1.9}
SPA_SHARPE_WITH_FITNESS_BY_REGION = {"CHN": 1.6}
SPA_FITNESS_MIN_BY_REGION = {"CHN": 1.0}

SPA_SHARPE_STRONG_DELAY0 = 1.7
SPA_SHARPE_WITH_FITNESS_DELAY0 = 1.3
SPA_FITNESS_MIN_DELAY0 = 1.3
SPA_SHARPE_STRONG_DELAY0_BY_REGION = {"CHN": 2.5}
SPA_SHARPE_WITH_FITNESS_DELAY0_BY_REGION = {"CHN": 2.2}
SPA_FITNESS_MIN_DELAY0_BY_REGION = {"CHN": 1.5}


# The fitness floor of the `train` and `test` halves of the measurement.
#
# `is` is the whole backtest, and `train`/`test` are its two halves (the pnl of
# the two adds up to the pnl of `is`): `train` is what the alpha was built on,
# `test` is the last year (`testPeriod`). A candidate whose `is` fitness is
# good but whose halves disagree is an alpha that worked in one part of the
# history only, so both halves have to clear this floor.
#
# The comparison is on `abs(fitness)` in the regions that can be traded both
# ways, and on the SIGNED fitness in `SIGNED_REWARD_REGIONS` (CHN) where a
# losing alpha cannot be negated and traded the other way. A fitness the
# platform did not give fails: an unmeasured half is not a passing one.
FITNESS_TRAIN_TEST_FLOOR = 0.5


def book_counts_pass(long_count, short_count):
    """Whether both sides of the book hold at least `COUNT_FLOOR` positions.

    A count that is not a finite number fails: an alpha the platform did not
    count on both sides is an alpha whose book shape is unknown, and an unknown
    shape is not a passing one.
    """
    import math

    for count in (long_count, short_count):
        if count is None or not isinstance(count, (int, float)):
            return False
        if not math.isfinite(count) or count < COUNT_FLOOR:
            return False
    return True


def book_is_balanced(long_count, short_count):
    """Whether `long_count / short_count` sits inside `SPA_BALANCE_BAND`.

    `short_count` of 0 fails: the ratio is undefined, and no table of a
    bilateral market may store a book with one side empty.
    """
    if not short_count or not long_count:
        return False
    low, high = SPA_BALANCE_BAND
    return low <= long_count / short_count <= high


def spa_qualifies(sharpe, fitness, region=None, delay=None,
                  long_count=None, short_count=None,
                  fitness_train=None, fitness_test=None):
    """Whether a measured alpha belongs in the SPA store.

    `delay` selects the bar: 0 uses the `SPA_*_DELAY0` thresholds, anything
    else (including None and 1) uses the delay-1 ones. `region` selects the
    bar and the sign convention: CHN is judged on its SIGNED sharpe and
    fitness with its own thresholds (`SPA_*_BY_REGION`,
    `SPA_FITNESS_MIN_BY_REGION`); every other region (or no region) on the
    magnitude with the default ones.

    Both numbers must be finite; a missing or NaN fitness only disqualifies
    the second route, never the first.

    The book shape is asked BEFORE the sharpe bar and is not part of it: both
    sides must hold `COUNT_FLOOR` positions (`book_counts_pass`) and the ratio
    of the two must sit inside `SPA_BALANCE_BAND` (`book_is_balanced`). A leg
    whose counts were never read fails, because a missing count is not a
    passing count.

    The stability of the two halves is asked the same way, before the bar:
    `fitness_train` and `fitness_test` must both clear
    `FITNESS_TRAIN_TEST_FLOOR` by `clears_threshold(..., strict=True)` — the
    magnitude outside `SIGNED_REWARD_REGIONS`, the signed value inside. A
    missing half fails.
    """
    import math

    if not book_counts_pass(long_count, short_count):
        return False
    if not book_is_balanced(long_count, short_count):
        return False
    for half in (fitness_train, fitness_test):
        if not clears_threshold(half, FITNESS_TRAIN_TEST_FLOOR, region, strict=True):
            return False
    if sharpe is None or not math.isfinite(sharpe):
        return False
    signed = region in SIGNED_REWARD_REGIONS
    value = sharpe if signed else abs(sharpe)
    # Normalise the two selector keys before any table lookup: a missing
    # region/delay selects the default bar, it is never passed to a typed
    # dict as None (the checkers reject `dict[str, ...].get(None)`).
    region = region if isinstance(region, str) else ""
    is_delay0 = False
    if delay is not None and str(delay).strip() != "":
        try:
            is_delay0 = int(delay) == 0
        except (TypeError, ValueError):
            is_delay0 = False
    if is_delay0:
        strong = SPA_SHARPE_STRONG_DELAY0_BY_REGION.get(region, SPA_SHARPE_STRONG_DELAY0)
        with_fitness = SPA_SHARPE_WITH_FITNESS_DELAY0_BY_REGION.get(
            region, SPA_SHARPE_WITH_FITNESS_DELAY0
        )
        fitness_min = SPA_FITNESS_MIN_DELAY0_BY_REGION.get(region, SPA_FITNESS_MIN_DELAY0)
    else:
        strong = SPA_SHARPE_STRONG_BY_REGION.get(region, SPA_SHARPE_STRONG)
        with_fitness = SPA_SHARPE_WITH_FITNESS_BY_REGION.get(region, SPA_SHARPE_WITH_FITNESS)
        fitness_min = SPA_FITNESS_MIN_BY_REGION.get(region, SPA_FITNESS_MIN)
    if value > strong:
        return True
    if fitness is None or not math.isfinite(fitness):
        return False
    fitness_value = fitness if signed else abs(fitness)
    return value > with_fitness and fitness_value > fitness_min

# The prefix of the ledger files. The month is appended to it, so a run that
# crosses midnight does not write into yesterday's file.
EVOLVE_LEDGER_PREFIX = "field_ledger"
OPERATORS_LEDGER_PREFIX = "operators_ledger"

# The cache the draw reads: six levels of probabilities, one row each. It is
# the DERIVED form of the ledger — small, flat, and rewritten after every
# alpha — so the draw never has to read the ledger itself.
#
# It is NOT gitignored, unlike the ledger next to it: the ledger is the
# record of every alpha and grows for ever, while the cache is a snapshot of
# the current state of the mechanism. It belongs in the repository so the
# progress of the mechanism is reviewable.
#
# BRAIN_WEIGHTS_PATH moves it somewhere else, for a machine that keeps its
# runtime state outside the repository.
WEIGHTS_CACHE_PATH = Path(
    os.environ.get("BRAIN_WEIGHTS_PATH",
                   Path(os.environ.get("BRAIN_EVOLVE_DIR", REPO_ROOT / "Evolve"))
                   / "weights.csv")
)

# The transition cache of the operator chain: second-order Markov moments
# learned from the uniform alphas of `regular`, read by `theme` and
# `theme-regular`. `BRAIN_TRANSITIONS_PATH` moves it with the other runtime
# state of Evolve.
OPERATOR_TRANSITION_CACHE_PATH = Path(
    os.environ.get("BRAIN_TRANSITIONS_PATH",
                   Path(os.environ.get("BRAIN_EVOLVE_DIR", REPO_ROOT / "Evolve"))
                   / "operator_transitions.csv")
)

# The share of alphas whose fields are drawn WITHOUT the weights the ledger
# taught the mechanism. `regular` always uses 1.0, `theme` always uses 0.0,
# and `theme-regular` uses this project share.
UNIFORM_ARM_PROBABILITY = 1.0

# The modes that only READ the weights table and never write it: a run of
# them does not teach the table from its own alphas.
EXPLOIT_MODES = ("theme", "theme-regular")


def uniform_arm_probability(mode=None):
    """The share of the uniform arm of a run of this mode.

    The modes of `EXPLOIT_MODES` (`theme`, `theme-regular`) exploit the
    weights: every alpha is drawn with the table. `regular` collects
    uniform samples. Any other mode follows the project share.
    """
    if mode in EXPLOIT_MODES:
        return 0.0
    if mode == "regular":
        return 1.0
    return UNIFORM_ARM_PROBABILITY


# |sharpe| above this value has NO reward at all: the alpha is left out of
# the sample, so it teaches nothing and it is not punished. The limit is a
# FIXED threshold and not a z-score, so it does not depend on the sample it
# is computed on.
#
# The cap is applied BEFORE the distance to the threshold of the mode is
# taken: the reward of an alpha is `min(|sharpe|, CAP) - r` (or
# `min(sharpe, CAP) - r` in CHN), plus the bonus of its fitness and of its
# turnover.
#
# The cap and the exclusion rule carry the same number, because they are
# the same rule: an alpha above the cap is cut out of the sample, and
# `min(...)` is what the reward would have been inside the sample.
REWARD_SHARPE_CAP = 10.0

# The weight of the FITNESS in the reward, relative to the weight of the
# distance to the threshold of the mode (which is 1.0).
#
# The fitness enters the reward as `fitness / L_F`, where `L_F` is the
# `LOW_FITNESS` limit of the platform (1.5 on delay 0, 1.0 on delay 1). It
# is NOT capped at 1: an alpha with a high turnover has a high fitness, and
# the platform counts that as a strong alpha. The ratio can therefore pass
# 1, and it is the turnover term below that pulls the opposite way.
REWARD_FITNESS_WEIGHT = 1.2

# The weight of the TURNOVER in the reward.
#
# The turnover enters the reward through a Gaussian peak at the middle of
# the turnover band of the platform: the best turnover is neither the
# smallest nor the largest one, but the one in the middle of the band the
# platform accepts. The shape of the term is `g(TO)` in
# `Functions/evolve/scoring.py`.
REWARD_TURNOVER_WEIGHT = 1.5

# The weights of the two BOOK penalties of the reward.
#
# An alpha can clear the threshold with a book that is too thin on one side
# or lopsided between the two. The penalty is SUBTRACTED from the reward,
# never multiplied into it: multiplying a negative reward by a quality below
# one would move it towards zero, that is, it would reward a bad alpha.
#
#   reward -= W_COUNT * (1 - Q_count) + W_BALANCE * (1 - Q_balance)
#
# Q_count is `min(1, min(long, short) / COUNT_FLOOR)` and Q_balance is
# `exp(-d)` with `d` the distance of `ln(long / short)` to `SPA_BALANCE_BAND`
# (see `Functions/evolve/scoring.py`). Both are in [0, 1] and both are
# UNKNOWN when the counts are: a book nobody counted is not punished.
#
# The count is the heavier of the two: a thin book is a book that cannot be
# traded as drawn, while a lopsided one is still a book.
REWARD_COUNT_WEIGHT = 0.5
REWARD_BALANCE_WEIGHT = 0.25

# The weight of the TRAIN/TEST STABILITY penalty of the reward.
#
# An alpha is simulated on the whole history and on its two halves, `train`
# and `test`. A strong sharpe on the whole sample can hide an alpha that only
# worked on one half, and `test` is the half nearest to today. The penalty is
# the same shape as the two book ones:
#
#   reward -= W_STABILITY * (1 - Q_stability)
#              Q_stability = min(Q_train, Q_test)
#
# with each Q a ramp from `FITNESS_TRAIN_TEST_FLOOR` (0) to the `LOW_FITNESS`
# limit of the payload (1), clamped to [0, 1]. The MIN and not the mean: the
# weaker half is the real constraint, and a mean would let a strong half pay
# for a failing one. The magnitude is used outside `SIGNED_REWARD_REGIONS` and
# the signed value inside, exactly as `clears_threshold` and the sharpe do.
#
# A half the platform did not measure is Q = 0: an unmeasured half is not a
# passing one, which is what the dispatcher gate and `spa_qualifies` already
# say. The weight matches the count penalty: an unstable leg is as
# untradeable as a book too thin on one side.
REWARD_STABILITY_WEIGHT = 0.5

# The regions whose reward KEEPS THE SIGN of the sharpe.
#
# The reward of an alpha is `(min(|sharpe|, CAP) - r)` plus the two bonus
# terms everywhere else, because in a market that can be traded both ways a
# wrong-signed alpha is worth as much as a right-signed one: the same
# signal, negated, is the same signal. `r` is the threshold of the mode of
# the run (`sharpe_threshold`).
#
# CHN (the A-share market) is the exception. Short selling there is
# restricted and asymmetric (T+1 settlement, price limits, borrowing costs),
# so a signal that is wrong-signed there cannot simply be negated and traded
# the other way — the reverse of a losing alpha stays losing. The platform
# itself says so: `LOW_SHARPE` in the payload of an alpha of CHN compares
# the SIGNED sharpe with the limit, and an alpha with a negative sharpe is
# a FAIL there. There the reward is `min(sharpe, CAP) - r`: a losing alpha
# of CHN is punished twice, once for the sign and once for the distance.
#
# `abs(sharpe)` in CHN therefore hands a large POSITIVE reward to alphas
# that lose money, and the mean reward of the cell — the mean over the
# uniform arm — is built out of the same wrong-signed alphas, so the credit
# never cancels out. Measured on the ledger of 2026-12-02 (169 alphas,
# 16 of them of CHN): with `|sharpe|`, the CHN region held the HIGHEST
# draw probability (0.110 against 0.076 for USA) although 14 of its 16
# alphas lost money; with the signed sharpe it holds the LOWEST (0.071).
#
# Only CHN is listed. The other regions keep the magnitude, so the change
# does not touch the numbers the mechanism reported before.
SIGNED_REWARD_REGIONS = ("CHN",)


def clears_threshold(value, threshold, region, strict=False):
    """Whether a measured number clears the limit of the region.

    In the regions of `SIGNED_REWARD_REGIONS` the comparison is on the
    SIGNED value: an alpha of CHN that loses money does not clear the
    limit of the platform, because there a wrong-signed alpha cannot be
    negated and traded the other way.

    In every other region the comparison is on the MAGNITUDE: a sharpe of
    -2.5 is as strong a signal as a sharpe of +2.5 in a market that can be
    traded both ways, so both clear the limit.

    `value` of None clears nothing: a number the platform did not measure
    is an absence of information, not a pass.

    `strict` asks for a value that has to be GREATER than the limit. The
    two callers do not agree on the boundary: the sharpe clears the limit
    when it reaches it, the fitness when it passes it.
    """
    if value is None:
        return False
    if region in SIGNED_REWARD_REGIONS:
        return value > threshold if strict else value >= threshold
    return abs(value) > threshold if strict else abs(value) >= threshold


def daily_results_dir(now=None, root=None):
    """The folder of the day `now` belongs to, inside the results tree.

    `now` is a datetime; None means the moment of the call. The day is
    the UTC+7 day, so a run that starts at 23:50 and ends at 00:10 writes
    the rows that come after midnight into the folder of the next day.

    `root` is the tree the folder belongs to; None means RESULTS_ROOT.
    """
    stamp = now if now is not None else datetime.now(TZ)
    base = RESULTS_ROOT if root is None else Path(root)
    return base / stamp.astimezone(TZ).strftime("%Y-%m-%d")


def day_dirs_from(start=None):
    """The folders of the days from `start` up to today, oldest first.

    `start` is a datetime (the moment the run started); None means today
    only. The folders are the ones that may hold rows of the run: the run
    writes into the folder of the day it is in, so a run that crosses
    midnight has its last rows in the folder of the next day.
    """
    if not RESULTS_ROOT.exists():
        return []
    days = sorted(path for path in RESULTS_ROOT.iterdir() if path.is_dir())
    if start is None:
        return days
    first = daily_results_dir(start).name
    return [path for path in days if path.name >= first]


RESULTS_DIR = daily_results_dir()


def alpha_dir(now=None, root=None):
    """The folder of the per-alpha JSON snapshots, for the day `now`."""
    return daily_results_dir(now, root=root) / "alphas"


ALPHA_DIR = alpha_dir()

# ---------------------------------------------------------------------------
# The branches of the result files
# ---------------------------------------------------------------------------
#
# A branch is where a row of a result CSV goes. There are eight:
#
#   theme_potential              — the candidates of a `theme` run
#   regular_potential_D0         — the candidates of a `regular` run on delay 0
#   regular_potential_D1         — the candidates of a `regular` run on delay 1
#   theme_regular_potential_D0   — the candidates of a `theme-regular` run on delay 0
#   theme_regular_potential_D1   — the candidates of a `theme-regular` run on delay 1
#   spa_regular_potential_D0     — the candidates of a `spa-regular` run on delay 0
#   spa_regular_potential_D1     — the candidates of a `spa-regular` run on delay 1
#   fail_alphas                  — every alpha that did not make it: an error of
#                                  the system, and an alpha whose |sharpe| stays
#                                  below the threshold of the mode
#
# Every branch has TWO files in the folder of the day:
#
#   session_<branch>.csv  — the rows of the run that is going on. It is
#                           cleared when the run starts, so it always holds
#                           the alphas of the current run only.
#   total_<branch>.csv    — the rows of every run of the day. It is only
#                           appended to, so it holds the day.
#
# The two are written at the same moment, by the same row: a row of the
# session file is a row of the total file.
#
# The list of the eight is `all_branches()` below: it is the one place that
# knows them, so a branch that is written but never read cannot slip in.

# The branch of the alphas that did not make it.
FAIL_BRANCH = "fail_alphas"

# The threshold of |sharpe| an alpha has to clear, per mode and per delay.
#
#   theme   — 1.0, the threshold of a theme power pool: an alpha above it
#             is worth a look. It is the same for every delay. This mode
#             is a THRESHOLD POOL, not a submission pool: it does not
#             have to follow the platform.
#   regular — the `LOW_SHARPE` limit of the platform, per delay: 2.69 on
#             delay 0 and 1.58 on delay 1. An alpha the platform itself
#             would refuse is not a candidate.
#   theme-regular — the same limits as `regular`, but the run still FOLLOWS
#             `REGION` and `THEME_FIELD` (see `knobs.MODE_THEME_REGULAR`).
#   spa-regular — the same limits as `regular`, and the same scope knobs, but
#             the alphas are BLENDS of the alphas the store already holds.
#             The blend costs two operators, so the operator budget of the
#             mode is never the constraint.
#
# The two numbers are not invented: they are read out of the `limit` field
# of the platform's own `is.checks[]` payload, on every alpha of the
# archive. `LOW_SHARPE`, `LOW_2Y_SHARPE` and `IS_LADDER_SHARPE` carry the
# SAME limit for a given (region, delay) — three independent checks with
# one constant, so it is a rule of the platform, not a sample artifact.
#
#   delay 0 — 2.69   delay 1 — 1.58
#
# `LOW_FITNESS` follows the delay alone (1.5 on delay 0, 1.0 on delay 1)
# and is the same in every region, CHN included.
#
# The comparison is on `abs(sharpe)` in the regions that can be traded both
# ways: the sign of the sharpe says which way the alpha bets, not how
# strong it is. The sign is kept in the CSV. CHN compares the SIGNED
# sharpe — see `SIGNED_REWARD_REGIONS` and `clears_threshold`.
MODE_SHARPE_THRESHOLDS = {
    "theme": {0: 1.2, 1: 1.2},
    "regular": {0: 2.69, 1: 1.58},
    "theme-regular": {0: 2.69, 1: 1.58},
    SPA_MODE: {0: 2.69, 1: 1.58},
}

# The regions whose `LOW_SHARPE` limit is higher than the standard one.
#
# CHN is the emerging market of the platform and its limit is higher on
# BOTH delays: 3.49 on delay 0 (vs 2.69) and 2.07 on delay 1 (vs 1.58).
# The ratio is the same on both delays (1.69 and 1.69), which is what a
# per-region rule looks like.
#
# It is the REGION that is tightened, not the classification: an alpha of
# CHN that the platform does NOT tag `Single Data Set Alpha` still gets
# 2.07, and alphas of DEU/USA/KOR that DO get tagged keep 2.69/1.58.
#
# Measured on 4 alpha of CHN (universe TOP2000U): 1 on delay 0, 3 on
# delay 1. The limit is a constant of the platform, so the small sample
# sizes the rule, not the number.
MODE_SHARPE_THRESHOLDS_BY_REGION = {
    "CHN": {0: 3.49, 1: 2.07},
}

# The modes whose threshold follows the platform. A mode that is not in
# this set uses `MODE_SHARPE_THRESHOLDS` alone.
PLATFORM_THRESHOLD_MODES = ("regular", "theme-regular", SPA_MODE)

# The fallback limits of the fitness and turnover gates, used when the
# payload of the alpha carries no check to read them from.
#
# `LOW_FITNESS.limit` follows the delay alone: 1.5 on delay 0, 1.0 on delay
# 1, in every region. `LOW_TURNOVER.limit` is 0.01 everywhere, and
# `HIGH_TURNOVER.limit` is 0.7 everywhere but IND, whose cap is 0.4.
#
# These are the values the platform sends in its own payload (measured on
# every alpha of the archive); they are only a fallback for an alpha whose
# payload carries no check at all, and for the IND cap that the payload of
# another region does not carry.
FITNESS_LIMITS_BY_DELAY = {0: 1.5, 1: 1.0}
LOW_TURNOVER_LIMIT = 0.01
HIGH_TURNOVER_LIMIT = 0.7
# The region whose turnover cap of the platform is lower than the standard
# one (BRAIN Consultant, section 5.1: "IND — Turnover cap 40%").
HIGH_TURNOVER_LIMIT_BY_REGION = {"IND": 0.4}

# The operator budget of each mode, counted with the rule of the project
# (the backfill operators are free — see
# `ExpressionBuilder.effective_operator_count`).
#
# `theme` is the mode of the Power Pool Alpha, and the Power Pool counts
# at most 8 operators (BRAIN Consultant, "Power Pool Alpha", section 3.1:
# "Total operator uses counted <= 8"). The two other modes
# follow the route Regular, which has no operator limit of its own, so they
# keep the budget the project has always used.
#
# The budget is a property of the MODE, not of the platform: the platform
# allows 64 operators per expression (see
# `ExpressionBuilder.PLATFORM_OPERATOR_LIMIT`), and the mode is what
# decides how many of them the project is willing to spend.
OPERATOR_LIMIT_BY_MODE = {
    "theme": 8,
}

# The number of unique data fields a Power Pool Alpha may read.
#
# What counts is the unique MATRIX and VECTOR fields the expression reads.
# The GROUPING fields do not count (BRAIN Consultant, "Power Pool Alpha",
# section 3.1: "Grouping fields excluded from the field count") — they say what
# the stocks are grouped into, they are not an input of the alpha. The GROUP
# field of an expression is such a grouping field, whether it is a builtin
# one or a custom one, so it never counts.
#
# A builtin grouping field only exists in the catalog with the type `GROUP`,
# so it is never one of the leaves of an expression (the leaves are MATRIX
# and VECTOR). `PP_GROUPING_FIELDS` names them for the reader of the rule.
PP_GROUPING_FIELDS = (
    "country", "industry", "subindustry", "currency", "market", "sector", "exchange",
)

# The number of unique data fields a Power Pool Alpha may read.
PP_MAX_DATA_FIELDS = 3

# The checks of the platform that the project does NOT gate on, but writes
# down on the row of a candidate.
#
# They are in the payload of the alpha already (`is.checks[]`), so reading
# them costs no request. They are the checks of the route Regular that the
# project cannot decide by itself — the platform's verdict on the weight
# test, the sub-universe test and the IS ladder — and the operator reads
# them on the web when it tunes the alpha by hand. Writing them on the row
# of the candidate means the reader of the CSV sees them without opening
# the alpha on the platform.
#
# `IS_LADDER_SHARPE` and `LOW_2Y_SHARPE` are two names of the same check:
# the payload carries one of them depending on the region and the delay
# (measured: 382 alphas carry `IS_LADDER_SHARPE`, 322 carry `LOW_2Y_SHARPE`,
# and no alpha carries both).
FREE_CHECKS = (
    "CONCENTRATED_WEIGHT",
    "LOW_SUB_UNIVERSE_SHARPE",
    "IS_LADDER_SHARPE",
    "LOW_2Y_SHARPE",
)


def sharpe_threshold(mode, delay, region=None):
    """The |sharpe| an alpha has to reach to be a candidate of this mode.

    An alpha is a candidate when it clears the threshold — on its SIGNED
    value in the regions of `SIGNED_REWARD_REGIONS` (CHN), on its magnitude
    in every other region. See `clears_threshold`.

    `delay` may be an int or the string a CSV row holds; it is normalised
    to an int, because the keys of the table are ints and a string key
    would silently fall back to the limit of delay 0.

    `region` is only read for the modes of `PLATFORM_THRESHOLD_MODES`, and
    only for the regions of `MODE_SHARPE_THRESHOLDS_BY_REGION`. A mode
    that is not one of them ignores it.

    A delay the table does not hold — or a row that carries none — is
    judged by the limit of delay 0, the strictest one.
    """
    by_delay = MODE_SHARPE_THRESHOLDS.get(mode, MODE_SHARPE_THRESHOLDS["theme"])
    delay = int(delay) if delay is not None and str(delay).strip() != "" else None
    if mode in PLATFORM_THRESHOLD_MODES and region in MODE_SHARPE_THRESHOLDS_BY_REGION:
        override = MODE_SHARPE_THRESHOLDS_BY_REGION[region]
        if delay in override:
            return override[delay]
    if delay in by_delay:
        return by_delay[delay]
    return by_delay[min(by_delay)]


def check_limit(checks, name):
    """The `limit` of a check of the platform, or None when it has none.

    `checks` is the `is.checks[]` list of the payload of an alpha. The
    `limit` is the threshold the platform itself applies to that check for
    this alpha — it depends on the region and the delay, so it is read from
    the payload rather than from a table of the project.

    A check the payload does not carry, or one whose `limit` is null, has
    no limit: the caller decides what to do about that.
    """
    for check in checks or ():
        if check.get("name") != name:
            continue
        limit = check.get("limit")
        return limit if isinstance(limit, (int, float)) else None
    return None


def fitness_threshold(checks, delay):
    """The |fitness| an alpha has to clear to be a candidate.

    The limit is the one of the platform's `LOW_FITNESS` check, read from
    the payload: 1.5 on delay 0 and 1.0 on delay 1, the same in every
    region. The table of the project is only a fallback for a payload that
    carries no check at all.
    """
    limit = check_limit(checks, "LOW_FITNESS")
    if limit is not None:
        return limit
    if delay is None or str(delay).strip() == "":
        return FITNESS_LIMITS_BY_DELAY[0]
    return FITNESS_LIMITS_BY_DELAY.get(int(delay), FITNESS_LIMITS_BY_DELAY[0])


def turnover_band(checks, region):
    """The (low, high) band of turnover an alpha has to sit in.

    The low bound is the platform's `LOW_TURNOVER` limit (0.01) and the
    high one its `HIGH_TURNOVER` limit (0.7, but 0.4 in IND). Both are
    read from the payload of the alpha, because the cap of IND is not the
    standard one and the project runs IND like any other region.
    """
    low = check_limit(checks, "LOW_TURNOVER")
    if low is None:
        low = LOW_TURNOVER_LIMIT
    high = check_limit(checks, "HIGH_TURNOVER")
    if high is None:
        high = HIGH_TURNOVER_LIMIT_BY_REGION.get(region, HIGH_TURNOVER_LIMIT)
    return low, high


def check_result(checks, name):
    """The `result` of a check of the platform, or None when it has none.

    The result is one of `PASS`, `FAIL`, `WARNING`, `ERROR` and `PENDING`.
    It is what the platform itself concluded about the check, so it is the
    thing to compare the decision of the project against.
    """
    for check in checks or ():
        if check.get("name") == name:
            return check.get("result")
    return None


def free_check_results(checks):
    """The results of the checks the project does not gate on, as text.

    The result of a check of the platform is one of `PASS`, `FAIL`,
    `WARNING`, `ERROR` (the platform could not measure it) and `PENDING`
    (it needs another step). Only the checks the payload actually carries
    are named, so the reader sees what the platform measured and nothing
    else.
    """
    results = []
    for check in checks or ():
        name = check.get("name")
        if name not in FREE_CHECKS:
            continue
        result = check.get("result")
        if result is None:
            continue
        results.append(f"{name}={result}")
    return "; ".join(results)


# The modes whose candidates get a branch of their own, per delay. The other
# modes share `theme_potential`. A mode that draws a delay per alpha needs a
# branch per delay, or two alphas of one run with different delays would land
# in the same file under a name that says otherwise.
POTENTIAL_MODES = ("regular", "theme-regular", SPA_MODE)


def potential_branch(mode, delay):
    """The name of the branch that holds the candidates of a mode/delay pair."""
    if mode in POTENTIAL_MODES:
        return f"{mode.replace('-', '_')}_potential_D{delay}"
    return "theme_potential"


def all_branches():
    """Every branch a run can write, in the order the results are read.

    The one list of branches: the readers of the result files take it from
    here, so a branch that is written but not read cannot go unnoticed.
    """
    branches = [potential_branch("theme", 0)]
    for mode in POTENTIAL_MODES:
        branches += [potential_branch(mode, delay) for delay in (0, 1)]
    return branches + [FAIL_BRANCH]


def outcome_branch(mode, delay, outcome):
    """The branch a row of this outcome belongs to.

    Only `potential` has a branch of its own; every other outcome — the
    errors of the system and the alphas below the threshold — goes to the
    fail branch, where the `outcome` column tells the two apart.
    """
    if outcome == "potential":
        return potential_branch(mode, delay)
    return FAIL_BRANCH


def result_csv_paths(branch, now=None, root=None):
    """The (session, total) file of a branch, for the day `now` belongs to.

    The day is resolved at the moment of the call, not at the moment of
    the import: a run that crosses midnight writes the rows that come
    after midnight into the files of the next day.
    """
    day = daily_results_dir(now, root=root)
    return day / f"session_{branch}.csv", day / f"total_{branch}.csv"


def clear_session_files(mode, root=None):
    """Empty the session file of every branch of a run, at its start.

    The session file holds the alphas of the run that is going on, so it
    is cleared when the run starts: a file left over from the run of
    yesterday would be read as the alphas of this one.

    The delay of an alpha is drawn per alpha, so a run of a mode of
    `POTENTIAL_MODES` can hold alphas of BOTH delays: every branch of the
    mode is cleared, not the one of a delay that happened to be picked.

    The total file is NOT touched: it holds the day, and it is only ever
    appended to.
    """
    day = daily_results_dir(root=root)
    if mode in POTENTIAL_MODES:
        branches = [potential_branch(mode, delay) for delay in (0, 1)]
    else:
        branches = [potential_branch(mode, 0)]
    for branch in branches + [FAIL_BRANCH]:
        path = day / f"session_{branch}.csv"
        if path.exists():
            path.write_text("", encoding="utf-8")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")

# History of every alpha that reached a verdict (one JSON line each,
# appended). The file holds the alphas the platform MEASURED, not the alphas
# that were submitted: the project does not submit.
MEASURED_LOG_PATH = RESULTS_DIR / "measured_alphas.jsonl"

# The trace of every alpha that reached a verdict, in the reading order of
# the report: which alpha, how good it was, what was decided, where the
# decision was written down. It is a file and not a print because a run
# whose stdout is redirected to a file is block-buffered: the lines written
# through the progress bar sit in the buffer and are overwritten by the
# next bar redraw before they are flushed. The file is flushed on every
# line, so the trace survives the run.
MEASURED_TRACE_LOG_PATH = RESULTS_DIR / "measured_trace.log"

# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------

# Re-auth before the session dies rather than after, so a dead session is never
# observed mid-run. The pattern is the one in ace_lib.check_session_and_relogin,
# but the constant is lower than its 2000s: 500s (~8 min) is the margin a
# single run gets guaranteed before the token can expire, which trades a
# guaranteed 8-minute window for fewer logins against the 5-logins/minute and
# 25-logins/day limits.
#
# It is only read by get_session(), at the START of a run: it decides whether
# the cached token is reused (0 logins) or a fresh one is asked for. It does
# NOT bound the life of a running session — the two moments of the renewal
# (SESSION_RENEW_FIRST_SECONDS, SESSION_RENEW_SECOND_SECONDS) do that.
RELOGIN_THRESHOLD_SECONDS = 500

# How long a read-only call of the platform may take before it is given up
# on. `check_login` asks the platform how much life the token has left, and
# the renewal calls it every SESSION_RENEW_POLL_SECONDS to learn how much
# life the token has left: an answer that never comes would block the
# renewal thread for ever, and the run would lose its renewal without
# a word.
SESSION_CHECK_TIMEOUT_SECONDS = 30

# The socket-level bound of ONE HTTP call of the simulation pipeline. Without a
# timeout on the request itself, a socket the platform never closes holds a
# slot for ever: the loops around the request (the poll of a simulation, the
# measurement of an alpha) have their own, larger budgets, but a request that
# never returns never reaches them.
#
# 120 s is the same bound the simulation poll already uses for its request
# (`SUBMIT_POLL_TIMEOUT_SECONDS`): it is long enough for a slow answer and
# short enough that a stuck socket does not eat a slot of the run.
SESSION_REQUEST_TIMEOUT_SECONDS = 120

# Persona verification is completed in the browser; the script polls the
# inquiry endpoint instead of waiting for a keypress.
#
# The timeout is the lifetime of the link, not a patience budget. Measured on
# the platform (2026-11-11, browser): the Persona page answers "Session
# expired — request a new link" about four minutes after the inquiry was
# created, while the BRAIN API keeps answering POST /authentication/persona
# with 403 INQUIRY_INCOMPLETE — the dead link is indistinguishable from an
# unverified one from the API side. So the client cannot detect the death of
# the link; it can only stop before it happens. Waiting the old 600 s polled
# a dead link for six more minutes and then gave up without ever offering a
# fresh one, spending a login of the day for nothing.
#
# 240 s is the measured lifetime of the link. The poll stops at the deadline
# and reports a timeout, which is what the run's other components already
# know how to handle.
PERSONA_POLL_INTERVAL_SECONDS = 5
PERSONA_TIMEOUT_SECONDS = 240

# The wall-clock budget of the language model for ONE alpha: the readable
# form, its hypothesis and hint, and the description together. It is a
# deadline, not an inactivity timeout: the HTTP timeout of the client
# (120 s, `models.REQUEST_TIMEOUT_SECONDS`) is reset by every byte received,
# so a slow stream would never hit it. When the budget is spent, the
# remaining calls of that alpha are skipped and the deterministic text is
# used.
#
# 90 s is a bound on a hang, not a target. The model answers a call in about
# one second on this machine; four calls plus the queueing behind the other
# workers of the pool stay far below it. A run that legitimately reaches it
# is a run whose model is wedged, and the alpha is better off deterministic
# than waiting. `None` disables the deadline (the HTTP timeout still applies).
LLM_ALPHA_DEADLINE_SECONDS = 90

# The moments, counted back from the death of the token, at which a persona
# link is asked for and mailed.
#
# The operator asked for exactly two mails per renewal: one half an hour
# before the session dies, and one five minutes before it dies. The second
# mail is a NEW link, because the first one died with it — a persona link
# lives PERSONA_TIMEOUT_SECONDS (240 s) and the platform cannot tell a dead
# link from one that was not clicked (Docs/system/auth/Login.md §4.1), so a link
# mailed half an hour early cannot be held open until the second mail.
#
# Each of the two is asked for ONCE per token: a session that was renewed
# starts the two moments over.
SESSION_RENEW_FIRST_SECONDS = 1800
SESSION_RENEW_SECOND_SECONDS = 300

# How often the renewal looks at the time left on the token. The read
# is a GET /authentication — read-only, it costs no login — but the
# renewal has to reach its second moment while the token still has more
# than SESSION_RENEW_SECOND_SECONDS left, or that moment is missed and
# the mail about it comes after the token died. 30 s keeps the error
# under a minute.
SESSION_RENEW_POLL_SECONDS = 30

# How long the watcher waits before it tries to mail a persona link again
# after the mail server refused it. It is well inside the life of the link
# (PERSONA_TIMEOUT_SECONDS): a link that could not be mailed has to be
# mailed while it can still be opened, or the run loses its session for a
# reason that has nothing to do with the platform.
RESEND_INTERVAL_SECONDS = 30

# How many "verify" mails one run may spend. One run is one mail thread, and
# each ask is a login of the day plus a persona inquiry; the third one is
# answered with a refusal in the thread instead of being spent. The renewals
# of the watchdog's own schedule are not counted here.
MAX_VERIFY_ASKS = 2

# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------

# Field types cached separately. MATRIX and VECTOR feed different expression
# semantics; GROUP is not an alpha input at all, so the three are never mixed.
FIELD_TYPES = ("MATRIX", "VECTOR", "GROUP")

# The BRAIN catalog is a moving target: fields are added, deprecated and have
# their coverage revised continuously. A cached snapshot is a fixed picture, so
# once it is older than this it is re-fetched rather than sampled. Same shape as
# RELOGIN_THRESHOLD_SECONDS — a deadline measured from when the resource was
# obtained, checked before it is used rather than after it turns out to be
# wrong. 15 days is the platform's catalog update cadence.
CATALOG_MAX_AGE_SECONDS = 15 * 24 * 3600

# How many catalog snapshots one process holds open at a time. A draw reads the
# same snapshot many times over, and every read of a whole column decodes it
# again — so the snapshot stays open and the decoded column is read once.
# The bound is a memory decision: the snapshot of a scope is 3.8 GB once every
# column is decoded, but only the four columns a draw needs are decoded, which
# is 165 MB for all 41 scopes. Measured on the real snapshots: 41 scopes x 3
# field types, the four draw columns, 165.2 MB per worker.
CATALOG_MAX_OPEN_ARCHIVES = 12

# How many catalog answers one process keeps. The three level lookups are asked
# once per leaf of every alpha, and each answer is a pass over the archive's
# id columns. The answers are small — a dict of names and counts — so a few
# hundred of them cost nothing next to the archives themselves.
CATALOG_MAX_KEPT_ANSWERS = 512

# The per-second rate limit is shared across the whole session, so a catalog GET
# can return an HTML error body instead of JSON. Retry a non-JSON body a few
# times before giving up.
GET_MAX_ATTEMPTS = 5
GET_RETRY_INTERVAL_SECONDS = 2

# ---------------------------------------------------------------------------
# Operator taxonomy
# ---------------------------------------------------------------------------

# The buckets, in the order a FASTEXPR walks through the data flow. The order
# is the order the rows appear in the CSV.
BUCKETS = (
    "MATRIX_BINARY",
    "MATRIX_UNARY",
    "MATRIX_GENERATED",
    "VARIADIC",
    "SELECT",
    "BOOLEAN",
    "VECTOR",
    "GROUP",
    "GROUPING",
)

# The data-field arguments of an operator call. The numeric and keyword
# arguments (d, k, lag, rettype, filter, std) are not matrix fields, so
# ts_corr(x, y, d) counts as two inputs and ts_mean(x, d) as one.
DATA_ARGS = {"x", "y", "z", "input", "input1", "input2", "input3"}

# The operator calls a platform operator brings along on its own. They are
# part of the rendered expression, but the caller never chose them and their
# parameters are fixed by the operator's own definition, so they carry no
# configuration. `bucket` is listed under the GROUPING bucket because that is
# where the platform puts it; the rest are MATRIX_UNARY transforms.
IMPLICIT_CATEGORY = {
    "densify": "GROUPING",
    "bucket": "GROUPING",
    "group_cartesian_product": "GROUPING",
    "ts_rank": "MATRIX_UNARY",
    "ts_sum": "MATRIX_UNARY",
    "ts_zscore": "MATRIX_UNARY",
    "abs": "MATRIX_UNARY",
    "rank": "MATRIX_UNARY",
    "sign": "MATRIX_UNARY",
    "sqrt": "MATRIX_UNARY",
    "if_else": "SELECT",
    "ts_step": "MATRIX_GENERATED",
}

# ---------------------------------------------------------------------------
# The description the platform asks for
# ---------------------------------------------------------------------------

# The three labels of the required template, in order. The model must answer
# with exactly these labels, and the answer is parsed by them.
IDEA = "Idea"
DATA = "Rationale for data used"
OPERATORS = "Rationale for operators used"

LABELS = (IDEA, DATA, OPERATORS)

# How long one part of the description may get. The platform form is small,
# and a long rationale crowds out the expression next to it.
PART_LIMIT = 400

# ---------------------------------------------------------------------------
# Simulation pipeline
# ---------------------------------------------------------------------------

# Number of simulations running in parallel. Each slot is its own single
# POST /simulations (not a multi-simulation) so one failing slot cannot
# spoil the whole batch. The platform's measured concurrency limit is 8
# (measured 2026-11-26, Docs/research/results/multi-simulation-measurements.md
# §3.1–3.2). The run holds a slot of the platform for every simulation it
# posted that has not finished, and it never posts while its own count is at
# `SUBMIT_SLOTS`.
#
# The limit is a CEILING, not a promise: a 429 of the platform lowers the
# ceiling of the run for good (see `SubmitDispatcher._learn_limit`), so a
# platform that turns out to hold fewer simulations is never pushed past
# what it accepted.
SUBMIT_SLOTS = 8

# The modes that post alphas as MULTI-SIMULATIONS: one POST /simulations with
# a LIST of payloads, which the platform runs as ONE batch.
#
# The platform LOCKS the settings of a batch: region, delay, language,
# instrument type and simulation type are the SAME for every alpha of it
# (Docs/platform/api/BRAIN_Multi_Simulation_Limits.md §4). Universe, neutralization, decay,
# truncation and the expression may differ from alpha to alpha.
#
# So the alphas of a run are buffered per (region, delay) pair, and only the
# alphas of ONE pair ever share a batch. A run over `REGION = USA, EUR` and
# two delays therefore makes FOUR batches at a time, never one mixed batch.
MULTI_SIMULATION_MODES = ("theme", "regular", "theme-regular", SPA_MODE)

# How a run posts its simulations, whatever its mode: `multi` (the default)
# posts them in batches, `single` posts one simulation per alpha. The operator
# picks it with the `SIM_MODE` knob (mail or environment); `single` is the
# escape hatch for a platform that refuses batches, not a per-mode decision.
SIM_MODES = ("single", "multi")
SIM_MODE_DEFAULT = "multi"

# The mode `regular` is configured on its own: four alphas per batch and four
# batches at a time, whatever the region. A batch is locked on its
# (region, delay) pair and a pair runs ONE batch, so the four batches are four
# DIFFERENT pairs.
REGULAR_BATCH_SIZE = 4
REGULAR_CONCURRENT_BATCHES = 4

# How many alphas one batch carries. 10 is the maximum of the platform.
MULTI_BATCH_SIZE_DEFAULT = 10

# GLB is the region the community implementations run in 4 x 4 (same doc §3):
# the batch stays smaller and fewer of them run at the same time.
MULTI_BATCH_SIZE_BY_REGION = {"GLB": 4}

# How many batches of ONE (region, delay) pair run at the same time.
MULTI_CONCURRENT_BATCHES_DEFAULT = 5
MULTI_CONCURRENT_BATCHES_BY_REGION = {"GLB": 4}

# In the multi path, how many batches the WHOLE run holds at the same time,
# by region group. `SUBMIT_SLOTS` above belongs only to the single path (one
# slot is one simulation); a multi batch is one POST carrying several
# alphas, so its ceiling is counted in batches, not simulations: at most 5
# batches of non-GLB regions and at most 4 batches of GLB together for
# `theme`/`theme-regular`, and `REGULAR_CONCURRENT_BATCHES` for `regular`.
# A 429 from the platform lowers the run's ceiling below these figures (see
# `SubmitDispatcher._learn_limit`).
MULTI_SUBMIT_BATCHES_DEFAULT = 5
MULTI_SUBMIT_BATCHES_BY_REGION = {"GLB": 4}

# The ceiling of the `NUM_BATCH` knob: how many batches of a region group
# may run at once, whatever the operator asks for. The knob is the
# operator's word on the concurrency; these numbers are the platform's
# limit, measured for the community setup (8 simulations at once, and GLB
# is run 4 x 4). A value above the ceiling is CLAMPED, never refused: a
# mail that asks for too many batches still starts its run.
NUM_BATCH_MAX_DEFAULT = 8
NUM_BATCH_MAX_BY_REGION = {"GLB": 4}


def num_batch_ceiling(region):
    """The most batches one region group may hold at once.

    `region` None means "the run may draw any region": the ceiling is the
    largest one, and the per-batch clamp of the dispatcher keeps GLB at
    its own ceiling.
    """
    if region is None:
        return NUM_BATCH_MAX_DEFAULT
    return NUM_BATCH_MAX_BY_REGION.get(region, NUM_BATCH_MAX_DEFAULT)

# The platform refuses a multi-simulation of ONE alpha (HTTP 400), so a
# batch carries at least two. A group that cannot fill a batch is posted as
# single simulations when the run flushes its buffers.
MULTI_SIM_MIN_BATCH = 2


def multi_batch_size(region, mode=None):
    """How many alphas one batch of this region carries.

    `regular` carries `REGULAR_BATCH_SIZE` whatever the region; the other
    modes carry 10, or 4 for GLB.
    """
    if mode == "regular":
        return REGULAR_BATCH_SIZE
    return MULTI_BATCH_SIZE_BY_REGION.get(region, MULTI_BATCH_SIZE_DEFAULT)


def multi_concurrent_batches(region, mode=None, num_batch=None):
    """How many batches of ONE (region, delay) pair run at the same time.

    `regular` runs ONE batch per pair: its four batches are four different
    pairs, and the total of them is capped at `REGULAR_CONCURRENT_BATCHES`.
    The other modes run 5 batches of a normal region and 4 of GLB, or the
    `NUM_BATCH` the operator asked for, never above the ceiling of the
    region group (`num_batch_ceiling`).
    """
    if mode == "regular":
        return 1
    if num_batch is not None:
        return min(int(num_batch), num_batch_ceiling(region))
    return MULTI_CONCURRENT_BATCHES_BY_REGION.get(
        region, MULTI_CONCURRENT_BATCHES_DEFAULT)


def multi_submit_batches(region, mode=None, num_batch=None):
    """How many batches ONE region group holds on the platform at once.

    The group is GLB alone against every other region: a run over GLB and
    USA may hold 4 GLB batches and 5 non-GLB batches at the same time.
    `regular` ignores the group and holds `REGULAR_CONCURRENT_BATCHES`
    batches in total. `NUM_BATCH` sets the figure of every non-`regular`
    mode, clamped to the ceiling of the region group.
    """
    if mode == "regular":
        return REGULAR_CONCURRENT_BATCHES
    if num_batch is not None:
        return min(int(num_batch), num_batch_ceiling(region))
    return MULTI_SUBMIT_BATCHES_BY_REGION.get(
        region, MULTI_SUBMIT_BATCHES_DEFAULT)


def multi_batch_divisor(regions=None, mode=None):
    """The number the total count of alphas has to be divisible by.

    A run that posts its alphas in batches ends with a partial batch unless
    the total count is divisible by the size of a batch. `regular` carries
    `REGULAR_BATCH_SIZE` in every region, so its divisor is that size. The
    other modes carry 10, or 4 for GLB: several regions mean several sizes,
    and the total has to be divisible by ALL of them, so the divisor is
    their least common multiple. An empty `regions` means every region of
    the platform.
    """
    import math

    if mode == "regular":
        sizes = {REGULAR_BATCH_SIZE}
    elif regions:
        sizes = {multi_batch_size(region) for region in regions}
    else:
        sizes = set(MULTI_BATCH_SIZE_BY_REGION.values()) | {MULTI_BATCH_SIZE_DEFAULT}
    divisor = 1
    for size in sizes:
        divisor = divisor * size // math.gcd(divisor, size)
    return divisor


def align_alpha_total(total, regions=None, field_count=1, mode=None):
    """The next total that fills whole batches of every region of the run.

    `total` is the number of alphas the run asks for. A run that posts in
    batches leaves a partial batch at the end when the total does not fill
    whole batches.

    The number that fills whole batches is the next multiple of the batch
    divisor. It also has to be a multiple of `field_count`, because the
    total is `len(FIELD_COUNTS) * ALPHA_COUNT` — the count per entry of
    FIELD_COUNTS has to stay an integer.

    Returns (new_total, per_entry) where `per_entry` is the ALPHA_COUNT
    the run has to use.
    """
    import math

    divisor = multi_batch_divisor(regions, mode)
    field_count = max(1, int(field_count))
    step = divisor * field_count // math.gcd(divisor, field_count)
    new_total = -(-total // step) * step
    return new_total, new_total // field_count

# The threshold of |sharpe| an alpha has to clear is decided by the MODE of
# the run: see MODE_SHARPE_THRESHOLDS below.

# How many times an HTTP error of POST /simulations is retried (a platform
# status of ERROR is not retried: it surfaces during polling).
SUBMIT_RETRY_ATTEMPTS = 2
SUBMIT_RETRY_WAIT_SECONDS = 30

# The longest wait the client accepts from a Retry-After header of the
# measurement endpoint. Measured on the platform (2026-11-13): the GET of
# /alphas/{id} answered HTTP 429 with "Retry-After: 3191" — 53 minutes.
# A slot that slept that long would block the whole run, so the wait is
# capped: the client asks again sooner and the platform either answers or
# refuses again, and the refusal is written down as a system error.
SUBMIT_FETCH_MAX_WAIT_SECONDS = 60

# How long a single poll of a simulation may take before the request is
# given up on. The platform answers the poll with a Retry-After, but a
# simulation that is queued for a long time can hold the connection open
# past this. Without a timeout the slot stays blocked on a socket for as
# long as the server keeps it open, and the run never finishes.
SUBMIT_POLL_TIMEOUT_SECONDS: float = 120

# How long the WHOLE poll of one simulation may last, from the POST to the
# verdict. `SUBMIT_POLL_TIMEOUT_SECONDS` above bounds ONE request; this one
# bounds the loop the request lives in.
#
# Measured on three real runs (2026-11-15 .. 2026-11-17, 394 simulations
# that finished): p50 = 7 min, p90 = 16 min, p99 = 34 min, max = 67 min.
# 90 min is above the slowest simulation ever measured, with a margin of
# about a third — so the budget never truncates a simulation that the
# platform is actually working on.
#
# The budget exists because the platform can park a simulation at
# `progress: 0.1` for ever (measured 2026-11-17: two of them sat there for
# three hours and never moved). Such a simulation holds its slot for ever:
# the slot is inside the poll loop, the poll loop has no end, and the run
# has no way to finish. With a budget the slot is given back after 90 min
# and the simulation is cancelled on the platform, so the run keeps going.
SUBMIT_POLL_BUDGET_SECONDS = 5400

# How many times a payload that the platform refused with a 429 goes back on
# the queue before it is given up.
#
# A 429 is not an error of the alpha: the platform is full and refuses to
# start one more simulation. The alpha is fine, so it waits. But it cannot
# wait for ever — a platform that stays full would keep the run from ever
# finishing. The wait costs nothing but the time the payload spends in the
# queue: the refusal is given back to the dispatcher at once, and the run
# holds the ceiling it learned, so the payload is posted again as soon as
# the platform has room.
SUBMIT_THROTTLE_MAX_REQUEUE = 3

# How long the cache of the draw may wait before it is written to disk.
#
# The cache is rewritten IN FULL after every alpha: it is a snapshot of a
# known state, not a log, and the table is small (measured: 4 926 rows,
# 203 KB, 3.9 ms to write). With eight slots measuring alphas at the same
# time, that is eight full rewrites for one batch of measurements, and the
# write of one slot holds the others up.
#
# Ten seconds is far below the time a simulation takes (the platform's own
# p50 is 7 min), so the cache is written several times per simulation
# anyway — the debounce costs nothing in freshness. What it does cost: a
# run killed inside the window loses the alphas of that window, and the
# cache is rebuilt from the ledger when the file is missing.
SUBMIT_CACHE_WRITE_DEBOUNCE_SECONDS = 10

# How long the run waits for the simulation slots to finish before it gives up
# on them. The wait has to be bounded: a simulation that the platform keeps
# at `progress: 0.1` for ever holds its slot for ever, and the run would
# never write its CSVs and never mail its summary (measured on a real run,
# 2026-11-17: two simulations stuck at 10 % held the drain open for three
# hours after the operator had stopped the run).
#
# This is the HARD cap of the whole drain: no simulation may live longer
# than this inside the drain, whatever its own deadline says. It is the
# answer to "the operator asked to stop — how long may they wait?" and it
# is deliberately larger than `SUBMIT_SIMULATION_DEADLINE_SECONDS`, so the
# per-simulation deadline is what normally decides, and this cap only ever
# cuts the tail.
SUBMIT_DRAIN_TIMEOUT_SECONDS = 3600

# How long ONE simulation may live, counted from the moment it was POSTed
# (not from the moment the drain started).
#
# Why it has to be counted from the POST: a deadline shared by every
# simulation of the drain is a deadline RELATIVE to the drain, so a
# simulation posted late is cut early. Measured on the real run of
# 2026-11-19: the drain started at 10:16:47 with a 900 s budget, so its
# deadline was 10:31:47; the alpha posted at 10:22:16 (9.5 min old) and
# the one posted at 10:25:08 (6.6 min old) were both cancelled while
# they were still running normally — the platform's own p50 is 7 min and
# its p90 is 16 min. Two healthy alphas were killed by a clock that had
# nothing to do with them.
#
# 45 min is above the p99 of the measured runtimes (34 min, over 394
# finished simulations), so a simulation the platform is really working
# on is never truncated by it. The slowest simulation ever measured (67
# min) is above it, but that one is a single outlier — and the hard cap
# of the drain (60 min) is what bounds it. A simulation parked at
# `progress: 0.1` (2026-11-17: two of them sat there for three hours) is
# over this budget within minutes of the drain starting, and is cancelled
# at once — the anti-hang mechanism keeps its speed.
SUBMIT_SIMULATION_DEADLINE_SECONDS = 2700

# Header of the result CSVs. The column order is the reading order, so it is
# declared once here instead of being derived from a dict. Every file
# shares it, so they can be concatenated without fixing up columns.
#
# `simulated_at` = when we posted /simulations (we write it ourselves, so it
# survives a session death). `alpha_created_at` = the platform's dateCreated
# (the ground truth, a few minutes later). Side by side they can be checked
# against each other.
#
# `reason` = what happened to the alpha, in words a reader understands;
# `outcome` is the machine-readable code used to group rows.
#
# `mode` = the mode of the run the alpha belongs to. The threshold the
# alpha was judged by depends on it, so a reader of a file that holds
# several runs has to know which mode each row was measured under.
#
# `operator_count` = the number of operators the PLATFORM charges (its own
# `operatorCount`). `operator_count_effective` = the number the PROJECT
# charges, with the backfill operators (`ts_backfill`, `group_backfill`)
# exempted. Both are there because the reader has to check the Power Pool
# shape of a candidate, and the effective one is the number that decides it.
#
# The last four columns carry the RECIPE of a `spa-regular` alpha, which is
# the only mode whose expression is a blend of two alphas the store already
# measured: the template that blended them, the weight it drew, the rows of
# the table it read (`i;j`) and the sharpe of those two rows (`s1;s2`). The
# row index is the handle every reader of the table uses, and the table is
# append-only, so the recipe can be replayed from it. Every other mode leaves
# them empty.
#
# They are APPENDED, not inserted: a reader of an older file keys the columns
# by name (`csv.DictReader`), and a column inserted in the middle would shift
# every column after it.
METRICS_CSV_COLUMNS = [
    "simulated_at", "alpha_created_at", "alpha_id", "source",
    "mode", "region", "delay", "universe",
    "sharpe", "turnover", "fitness", "fitness_train", "fitness_test",
    "returns", "drawdown", "margin",
    "pnl", "book_size", "long_count", "short_count", "start_date",
    "operator_count", "operator_count_effective",
    "outcome", "reason", "expression",
    "template", "weight", "leg_rows", "leg_sharpe",
]

# The default human-readable reason of every outcome. The `reason` column of
# the CSV comes from here.
OUTCOME_REASON = {
    "potential": "Sharpe clears the mode threshold — the alpha has potential by Sharpe magnitude. The sign of Sharpe is kept as-is in the `sharpe` column. Outside CHN a losing alpha is still a candidate, but the reader must check the sign before using it. In CHN it is not: a losing alpha does not clear the threshold, so it is ruled out.",
    "sharpe_below_threshold": "|Sharpe| does not clear the mode threshold, so it is not eligible as a candidate.",
    "simulation_error": "Simulation failed at the POST /simulations step or the platform reported an error — no alpha_id was created, so there are no metrics.",
    "simulation_cancelled": "Simulation was cancelled on the platform (DELETE /simulations) before producing an alpha — no alpha_id, no metrics; tomorrow a different expression will be generated instead of retrying this alpha.",
    "measurement_error": "Alpha was created but its metrics could not be read (system error) — it needs to be measured again; no verdict on the alpha yet.",
    "fitness_unmeasured": "The platform created the alpha but could not measure fitness (`LOW_FITNESS` = ERROR, all metrics are 0) — no verdict on the alpha yet; the alpha is not ruled out.",
    "fitness_below_threshold": "Fitness does not clear the platform threshold (`LOW_FITNESS`), so it is not eligible as a candidate.",
    "turnover_out_of_band": "Turnover is outside the platform band (`LOW_TURNOVER` < turnover < `HIGH_TURNOVER`), so it is not eligible as a candidate.",
    "pp_shape_violation": "|Sharpe| clears the mode threshold but the expression shape does not meet the Power Pool requirements (effective operators over the mode budget, or more than 3 unique MATRIX/VECTOR data fields) — not a theme-mode candidate.",
    "count_below_floor": f"The alpha does not hold at least {COUNT_FLOOR} long positions AND {COUNT_FLOOR} short positions (`is.longCount`/`is.shortCount`), so its book is too thin on one side — not eligible as a candidate of any mode. A count the platform did not give fails too.",
    "balance_out_of_band": f"The alpha holds enough positions on both sides but its long/short ratio is outside [{SPA_BALANCE_BAND[0]}, {SPA_BALANCE_BAND[1]}] (`is.longCount`/`is.shortCount`) — the book is lopsided to one side, so it is not eligible as a candidate of any mode. A count the platform did not give fails too.",
    "fitness_train": f"The fitness of the TRAIN half of the backtest does not clear the stability floor of {FITNESS_TRAIN_TEST_FLOOR} (|fitness| outside CHN, signed fitness in CHN) — the alpha worked on part of the history only, so it is not eligible as a candidate. A fitness the platform did not give fails too.",
    "fitness_test": f"The fitness of the TEST half of the backtest (the last year) does not clear the stability floor of {FITNESS_TRAIN_TEST_FLOOR} (|fitness| outside CHN, signed fitness in CHN) — the alpha worked on part of the history only, so it is not eligible as a candidate. A fitness the platform did not give fails too.",
}

# The reason written when a measurement comes back without the alpha (or the
# metric) it was supposed to carry. Kept here so the wording of every row of
# the CSV lives next to the outcome it belongs to.
MEASUREMENT_ERROR_REASON = (
    "Alpha was created but its metrics could not be measured (system error): {error}"
)
BROKEN_METRICS_REASON = (
    "Platform metrics are broken (sharpe is not a finite number or turnover=null) "
    "— cannot yet conclude whether the alpha is valid. The alpha may still be fine; measure it again."
)
FITNESS_UNMEASURED_REASON = (
    "The platform could not measure the fitness of this alpha (`LOW_FITNESS` = ERROR) — "
    "no verdict on the alpha yet; the alpha is not ruled out."
)
NEGATIVE_FITNESS_HINT = (
    "Note: the platform `LOW_FITNESS` check FAILs (the platform compares signed fitness, "
    "the project compares |fitness|) — check it again on the web."
)
# The reasons of the alphas that were cancelled on the platform instead of
# being measured. `{status}` is the HTTP status of the DELETE, `{deadline}`
# the deadline in seconds, `{error}` what the platform said.
BATCH_EXPIRED_REASON = (
    "Batch expired by {expired_by} ({deadline}s since POST) — the platform did not "
    "complete it in time; the batch was cancelled (HTTP {status}). No alpha was "
    "created."
)
SIMULATION_EXPIRED_REASON = (
    "Simulation exceeded its own deadline ({deadline}s since POST) — it was "
    "cancelled on the platform (HTTP {status}). No alpha was created; tomorrow a "
    "different expression will be generated instead of retrying this alpha."
)
BATCH_DRAIN_CANCELLED_REASON = (
    "Batch exceeded its own deadline ({deadline}s since POST) — it was cancelled "
    "on the platform (HTTP {status}). No alpha was created; tomorrow different "
    "expressions will be generated instead of retrying these alphas."
)
SIMULATION_DRAIN_CANCELLED_REASON = (
    "The run ended before the simulation finished — the simulation was cancelled "
    "on the platform (HTTP {status}). No alpha was created; tomorrow a different "
    "expression will be generated instead of retrying this alpha."
)
BATCH_RUN_ENDED_REASON = (
    "The run ended before the batch finished — the batch was cancelled on the "
    "platform (HTTP {status}). No alpha was created; tomorrow different "
    "expressions will be generated instead of retrying these alphas."
)

# Every outcome the run can write. A row whose outcome is not one of these
# is a row that was cut in half by a run that was killed while it was
# writing, and it is skipped rather than counted.
OUTCOMES = tuple(OUTCOME_REASON)
