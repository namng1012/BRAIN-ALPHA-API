"""The reward the ledger holds, and the distribution it teaches the draw.

The ledger holds raw metrics. This module turns them into what the draw
asks for: how far past the line of its market an alpha went, and how sure
the mechanism is about that.

The order of the steps is the point, and it is not negotiable.

1. **The reward** of one alpha is its distance to the threshold `r` that
   its mode, delay and region ask for (`const.sharpe_threshold`), PLUS
   the bonus of its fitness and of its turnover:
       region thuong    reward = (min(|sharpe|, CAP) - r)
                                   + REWARD_FITNESS_WEIGHT * fitness/L_F
                                   + REWARD_TURNOVER_WEIGHT * g(TO)
       CHN              reward = (min( sharpe, CAP) - r)
                                   + ... the same two bonus terms ...
                                   - the two book penalties
   The magnitude of the sharpe is used in the regions that can be traded
   both ways, and the sign is kept in the regions of
   `const.SIGNED_REWARD_REGIONS` (CHN), where a wrong-signed alpha cannot
   be negated and traded the other way. A reward above zero is an alpha
   that cleared the threshold, a reward below zero is one that did not.
   The three metrics are the three the platform itself decides a pass
   with. The cut is at a FIXED value (`const.REWARD_SHARPE_CAP`) and not
   at a z-score of the sample, so the reward of an alpha does not change
   when the run gets more alphas — see `reward_of`.
2. **The threshold `r`** of an alpha is the limit its mode, delay and
   region ask for (`const.sharpe_threshold`). It is stored with the alpha
   so that every row says on its own which scale its reward lives on —
   see `threshold_of`.
3. **The reward of an alpha** IS that distance plus those two bonuses: it
   is written to the cache as it is, with no baseline subtracted. A
   baseline would need more than one sample of a cell, so the first alpha
   of a cell would teach nothing; the raw reward needs no baseline and
   says on its own how far the alpha went past the line the mode drew.
   An alpha whose sharpe, fitness or turnover the platform could not
   measure, or whose sharpe is above the cap or whose turnover is above
   the band of the platform, has NO reward: it teaches nothing, and it is
   not punished either.

The rewards of one dataset are measured against the SAME threshold, because
they come from the same region, the same delay and the same mode. Two
regions have two thresholds, so the reward of a dataset of CHN and the reward
of a dataset of USA are NOT on the same scale — and that is deliberate: the
question the reward answers is "how far past the line of ITS market did this
dataset go", not "which market is easier".

The cache of the draw is what holds these rewards: it keeps the two moments
of the rewards of every level (see `Functions/evolve/weight_cache.py`), and the
draw reads the probability of a candidate out of them.

Only the parent process reads the ledger, and only it hands the result to
the workers.
"""

import json
import math
from pathlib import Path
from typing import Any

from Functions import constants as const

# The reward of an alpha that could not be measured. It is not a reward of
# zero: an alpha that was not measured says nothing about the dataset it
# read.
NO_REWARD: float | None = None


def threshold_of(row: dict[str, Any]) -> float:
    """The threshold `r` an alpha was measured against.

    It is the `LOW_SHARPE` limit of the mode, the delay and the region of
    the alpha. It is stored with the reward so that every row says on its
    own which scale it lives on.
    """
    return const.sharpe_threshold(
        row.get("mode"), row.get("delay"), region=row.get("region"))


def read_ledger_rows(paths=None, prefix=None):
    """Read every row of the ledgers of the given months, oldest first.

    `paths` is a list of files; None means every ledger file of the folder
    of the ledger with the given `prefix` (default `EVOLVE_LEDGER_PREFIX`),
    oldest first. A row that cannot be parsed is skipped: a ledger that was
    cut in half by a killed run still holds every line that was written
    completely, and those are the lines that count.
    """
    if paths is None:
        name = const.EVOLVE_LEDGER_PREFIX if prefix is None else prefix
        paths = sorted(const.EVOLVE_DIR.glob(f"{name}_*.jsonl"))
    rows = []
    for path in paths:
        path = Path(path)
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


def _metric(row: dict[str, Any], name: str) -> float | None:
    """The value of a metric of a row, or None when it is not a number.

    A bool is not a number here: `isinstance(True, int)` is True, and a
    boolean in a metric column is a broken record, not a measurement.
    """
    value = row.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if not math.isfinite(value):
        return None
    return value


def fitness_ratio(row: dict[str, Any]) -> float | None:
    """The fitness of an alpha against the limit the platform applies.

    It is `fitness / L_F`, where `L_F` is the `LOW_FITNESS` limit of the
    payload of the alpha (`const.fitness_threshold`): 1.5 on delay 0 and
    1.0 on delay 1.

    None when the fitness was not measured, or when the limit itself is
    zero or not a number — the ratio would then be undefined, and an
    undefined ratio is not a reward of zero.
    """
    fitness = _metric(row, "fitness")
    if fitness is None:
        return None
    limit = const.fitness_threshold(row.get("checks"), row.get("delay"))
    if isinstance(limit, bool) or not isinstance(limit, (int, float)):
        return None
    limit = float(limit)
    if limit <= 0.0:
        return None
    return fitness / limit


def turnover_shape(row: dict[str, Any]) -> float | None:
    """How well the turnover of an alpha sits in the middle of the band.

    The platform accepts a turnover between `LOW_TURNOVER` and
    `HIGH_TURNOVER`; the best turnover is neither the smallest nor the
    largest one of that band, but the one in the middle of it. The term
    is a Gaussian peak centred on that middle:

        TO*   = (TO_min + TO_max) / 2
        sigma = (TO_max - TO_min) / 4
        g(TO) = exp(-(TO - TO*)^2 / (2 * sigma^2))

    so `g(TO*) = 1` and `g` falls to `exp(-2) ~ 0.135` at both ends of
    the band. It is never negative, so a turnover outside the middle
    lowers the reward but never punishes the alpha.

    None when the turnover was not measured, or when the band itself is
    degenerate (its two ends are equal, or not numbers).
    """
    turnover = _metric(row, "turnover")
    if turnover is None:
        return None
    low, high = const.turnover_band(row.get("checks"), row.get("region"))
    if isinstance(low, bool) or isinstance(high, bool):
        return None
    if not isinstance(low, (int, float)) or not isinstance(high, (int, float)):
        return None
    low = float(low)
    high = float(high)
    if not math.isfinite(low) or not math.isfinite(high):
        return None
    if high <= low:
        return None
    centre = (low + high) / 2.0
    sigma = (high - low) / 4.0
    return math.exp(-((turnover - centre) ** 2) / (2.0 * sigma * sigma))


def _count(row: dict[str, Any], name: str) -> float | None:
    """A side of the book of a row, or None when it is UNKNOWN.

    UNKNOWN is an absence of information, not a zero: a missing count, a
    boolean, a NaN or an infinity, and a negative count (no book has a
    negative side) all say the platform did not measure this side.
    """
    value = _metric(row, name)
    if value is None or value < 0:
        return None
    return value


def book_quality(row: dict[str, Any]) -> tuple[float | None, float | None]:
    """The two qualities of the book of an alpha, `(Q_count, Q_balance)`.

    Each is in [0, 1] and each is None when the counts it needs are UNKNOWN
    — a book nobody counted is not punished, so the caller drops that term.

        Q_count   = min(1, min(L, S) / COUNT_FLOOR)
        Q_balance = exp(-d),
                    d = max(0, |ln(L / S)| - ln(high))

    Q_count is LINEAR on the count and Q_balance is EXPONENTIAL on the log
    ratio, because a count is an additive quantity and a ratio is a
    multiplicative one: 2:1 and 1:2 are the same imbalance, and only the
    log ratio says so. The band is used symmetrically around 1, so the two
    sides of the book are interchangeable.

    An empty side is the worst book there is: `L = 0` or `S = 0` (and
    `L = S = 0`) gives 0 for both qualities.
    """
    long_count = _count(row, "long_count")
    short_count = _count(row, "short_count")
    if long_count is None or short_count is None:
        return None, None
    floor = float(const.COUNT_FLOOR)
    q_count = min(1.0, min(long_count, short_count) / floor)
    if long_count == 0.0 or short_count == 0.0:
        return q_count, 0.0
    _, high = const.SPA_BALANCE_BAND
    distance = abs(math.log(long_count / short_count)) - math.log(float(high))
    return q_count, math.exp(-max(0.0, distance))


def stability_quality(row: dict[str, Any]) -> float | None:
    """The quality of the two halves of the simulation, in [0, 1].

    Both halves have to hold, so it is `min(Q_train, Q_test)`, each Q a ramp
    from `FITNESS_TRAIN_TEST_FLOOR` (0) to the `LOW_FITNESS` limit of the
    payload (1), clamped to [0, 1]:

        Q_h = clamp((v_h - F0) / (L_F - F0), 0, 1)

    where `v_h` is `|fitness_h|` outside `SIGNED_REWARD_REGIONS` and the
    SIGNED `fitness_h` inside it (CHN), the same convention as
    `clears_threshold`. The MIN and not the mean: the weaker half is the
    constraint, and a mean would let a strong half pay for a failing one.

    A half that was not measured is 0: an unmeasured half is not a passing
    one, which is what the dispatcher gate and `spa_qualifies` say too. A
    limit that is not a positive number makes the ramp undefined, and the
    term is then None (not punished), as in `fitness_ratio`.
    """
    limit = const.fitness_threshold(row.get("checks"), row.get("delay"))
    if isinstance(limit, bool) or not isinstance(limit, (int, float)):
        return None
    limit = float(limit)
    floor = float(const.FITNESS_TRAIN_TEST_FLOOR)
    if not math.isfinite(limit) or limit <= floor:
        return None
    signed = row.get("region") in const.SIGNED_REWARD_REGIONS
    qualities = []
    for part in ("train", "test"):
        value = _metric(row, f"fitness_{part}")
        if value is None:
            qualities.append(0.0)
            continue
        if not signed:
            value = abs(value)
        qualities.append(min(1.0, max(0.0, (value - floor) / (limit - floor))))
    return min(qualities)


def reward_of(row: dict[str, Any]) -> float | None:
    """The reward of one alpha: how far past the threshold of its market
    it went, plus what its fitness and its turnover are worth, minus the
    three penalties of its book and of its stability.

    None when the alpha was not measured, or when any of the three metrics
    is not a finite number. A reward of None is not a reward of zero: an
    alpha that was not measured says nothing about the dataset it read.

    The reward is the DISTANCE between the sharpe of the alpha and the
    threshold `r` that its mode, delay and region ask for
    (`const.sharpe_threshold`), PLUS two bonus terms:

        region thuong    reward = (min(|sharpe|, CAP) - r)
                                    + REWARD_FITNESS_WEIGHT * fitness/L_F
                                    + REWARD_TURNOVER_WEIGHT * g(TO)
        CHN              reward = (min( sharpe, CAP) - r)
                                    + REWARD_FITNESS_WEIGHT * fitness/L_F
                                    + REWARD_TURNOVER_WEIGHT * g(TO)

    A reward above zero is an alpha that CLEARED the threshold; a reward
    below zero is one that did not, and it is punished. The distance
    matters and not only the side of the line: an alpha that cleared the
    threshold by a wide margin is worth more than one that barely cleared
    it, and that is what tells the draw which dataset is worth drawing.

    The magnitude is used everywhere but CHN, because in a market that can
    be traded both ways a wrong-signed alpha is worth as much as a
    right-signed one: the same signal, negated, is the same signal.

    CHN (the A-share market) is the exception. Short selling there is
    restricted and asymmetric (T+1 settlement, price limits, borrowing
    costs), so the reverse of a losing alpha stays losing. The platform
    agrees: the `LOW_SHARPE` check of the payload of an alpha of CHN
    compares the SIGNED sharpe with the limit, and an alpha with a
    negative sharpe is a FAIL there. There the reward keeps the sign of
    the sharpe, so a losing alpha of CHN gets a NEGATIVE reward twice
    over: once for the sign and once for the distance to the threshold.

    Why the threshold and not the raw sharpe: the reward has to say what
    the mode of the run asked for. An alpha of 1.8 is a good alpha of a
    mode that asks for 1.0 and a bad alpha of a mode that asks for 2.69,
    and the reward is what tells the two apart. The threshold `r` is the
    one of the platform (`LOW_SHARPE` of the payload), so the reward says
    the same thing the platform says about the alpha.

    The threshold is subtracted from the reward of EVERY alpha of a cell,
    so it cancels out of the MEAN of that cell: the mean still says how an
    alpha compares to the ones of its own cell. It does NOT cancel out
    between cells: CHN has its own threshold (3.49 on delay 0, 2.07 on
    delay 1) and the modes have theirs, so the cells of two regions are
    measured against two different lines.

    The three metrics are the three the platform itself decides a pass
    with, so the reward says the same thing the platform says. The
    fitness and the turnover terms are BONUSES: they raise the reward of
    an alpha that already cleared the threshold, and they never turn a
    failed alpha into a successful one on their own.

    The sharpe is cut at `const.REWARD_SHARPE_CAP` before it is used, at
    a FIXED value and not at a z-score of the sample, so the reward of an
    alpha does not change when the run gets more alphas. The reward
    itself is NOT cut: the distance to the threshold is what the cut was
    for, and the two bonus terms add on top of it.

    An alpha whose `|sharpe|` is ABOVE the cap has no reward at all: it
    is left out, so it teaches nothing. An alpha whose turnover is above
    the upper bound of the band of the platform is left out for the same
    reason — it is a fact about the configuration, not about the data.

    The two BOOK penalties are subtracted from the reward:

        reward -= REWARD_COUNT_WEIGHT   * (1 - Q_count)
                + REWARD_BALANCE_WEIGHT * (1 - Q_balance)

    They are subtracted and not multiplied, because multiplying a negative
    reward by a quality below one would pull it towards zero. A quality
    that is UNKNOWN (the counts were not measured) drops its term: a book
    nobody counted is not punished.

    The STABILITY penalty is subtracted the same way:

        reward -= REWARD_STABILITY_WEIGHT * (1 - Q_stability)

    with `Q_stability = min(Q_train, Q_test)` from `stability_quality`. A
    half the platform did not measure is Q = 0 and is punished to the
    maximum: an unmeasured half is not a passing one.
    """
    sharpe = _metric(row, "sharpe")
    if sharpe is None:
        return NO_REWARD
    if abs(sharpe) > const.REWARD_SHARPE_CAP:
        return NO_REWARD
    ratio = fitness_ratio(row)
    if ratio is None:
        return NO_REWARD
    shape = turnover_shape(row)
    if shape is None:
        return NO_REWARD
    _, high = const.turnover_band(row.get("checks"), row.get("region"))
    turnover = _metric(row, "turnover")
    if turnover is None:
        return NO_REWARD
    if turnover > float(high):
        return NO_REWARD
    threshold = const.sharpe_threshold(
        row.get("mode"), row.get("delay"), region=row.get("region"))
    value = sharpe
    if row.get("region") not in const.SIGNED_REWARD_REGIONS:
        value = abs(value)
    value = min(value, const.REWARD_SHARPE_CAP) - threshold
    value += const.REWARD_FITNESS_WEIGHT * ratio
    value += const.REWARD_TURNOVER_WEIGHT * shape
    q_count, q_balance = book_quality(row)
    if q_count is not None:
        value -= const.REWARD_COUNT_WEIGHT * (1.0 - q_count)
    if q_balance is not None:
        value -= const.REWARD_BALANCE_WEIGHT * (1.0 - q_balance)
    q_stability = stability_quality(row)
    if q_stability is not None:
        value -= const.REWARD_STABILITY_WEIGHT * (1.0 - q_stability)
    return value
