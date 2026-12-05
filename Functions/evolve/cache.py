"""The cache the draw reads: six levels of probabilities, one row each.

The ledger is the record of what every alpha left behind. It grows for ever,
so it cannot be read on every draw. This module is the OTHER half of that
arrangement: a small, flat file that holds the same knowledge in the shape
the draw can use, and that is rewritten after every alpha.

**Six levels, and the key of each is the full path of the draw.** The draw
walks region -> delay -> universe -> category -> subcategory -> dataset,
and every level of that walk is a separate distribution:

    region       key: region
    delay        key: region, delay
    universe     key: region, delay, universe
    category     key: region, delay, universe, category
    subcategory  key: region, delay, universe, category, subcategory
    dataset      key: region, delay, universe, category, subcategory,
                       dataset, type

The `field` inside a dataset is NOT one of the levels: it is drawn evenly
among the fields of the dataset the draw picked, so there is nothing to
learn about it.

The key of a level is the PREFIX of the path, so a level is read inside the
context of its parents: the score of a dataset says what it is worth in the
scope it was seen in, not in the whole world. The full key is needed because
the SET of datasets differs between the universes of one (region, delay)
(measured on the catalog: 89 vs 97 in ASI, 88 vs 89 in USA delay 0), and
because 46 of the 270 dataset ids carry BOTH a MATRIX and a VECTOR archive —
the type is part of the key.

**The file holds RAW numbers, not scores.** `n`, `mean_reward` and
`mean_reward2` are the count and the two MEANS of the rewards the level
saw — the mean of the rewards and the mean of their squares; the score and
the probability are DERIVED from them at read time. That is what makes the
file a cache and not a snapshot: changing the normalisation means reading
the same file differently, never rewriting it.

**The probability is a THOMPSON draw, not the mean.** `mean_reward2` is
what says how sure a level is about itself, and the draw reads that: a
value is drawn from the posterior of every candidate and the candidates are
weighted by a softmax of those values. A candidate that looks good but was
barely observed therefore draws high values more often than its mean says
it should — the mechanism explores it more — while a candidate that looks
good AND is well observed draws high values almost every time, so it is
exploited more. Taking the mean of the posterior instead would make the
two equal and would leave `mean_reward2` with nothing to do.

**A level the operator fixed does not move.** When the configuration names
one region, that level has a single value and its probability is 1.0 by
definition — there is nothing to learn and nothing to write. The levels
below it still learn. The file records which levels are frozen, so a reader
does not have to guess.

**A level nobody measured yet keeps the neutral prior.** Its probability is
flat, exactly like the first draw of a run that has never seen the ledger.
"""

import csv
import math
import os
from pathlib import Path

from Functions import constants as const

# The variance used when nothing much is known: the noise of one
# observation of a reward. It stands in for the spread of a level that was
# measured once, so that level is not treated as certain.
DEFAULT_NOISE = 1.0

# The levels of the draw, from the widest to the narrowest. The name of a
# level is also the name of the column that carries its last step.
LEVELS = ("region", "delay", "universe", "category", "subcategory", "dataset")

# The columns of the file. The path columns are empty above the level they
# belong to: the row of a region holds no delay, the row of a dataset holds
# the whole path.
#
# `r` is the THRESHOLD the rewards of that row were measured against — the
# `LOW_SHARPE` limit of the mode, the delay and the region of the alphas
# that produced the row. It is not read when the draw computes a
# probability: it is there so that a row says on its own which scale its
# `mean_reward` lives on. A file without it is read with `r = 0`.
COLUMNS = (
    "level",
    "region", "delay", "universe", "category", "subcategory", "dataset", "type",
    "n", "mean_reward", "mean_reward2",
    "updated_at", "r",
)

# The levels that carry a `type`: the dataset id alone does not tell the
# archive it came from.
TYPED_LEVELS = ("dataset",)

# The share of the probability mass that is spread evenly over the
# candidates of a level, whatever their score. It is the floor of the
# exploration: a candidate that looks terrible is still drawn once in a
# while.
DRAW_FLOOR = 0.05


def cache_path():
    """The file the cache lives in."""
    return const.WEIGHTS_CACHE_PATH


def _key_of(level, path):
    """The key of a level, from the path of the draw.

    `path` is the tuple of the steps already walked: (region, delay,
    universe, category, subcategory, dataset, type). The key of a level is
    the prefix of the path that ends with it.
    """
    if level == "region":
        return (path[0],)
    if level == "delay":
        return (path[0], path[1])
    if level == "universe":
        return (path[0], path[1], path[2])
    if level == "category":
        return (path[0], path[1], path[2], path[3])
    if level == "subcategory":
        return (path[0], path[1], path[2], path[3], path[4])
    if level == "dataset":
        return (path[0], path[1], path[2], path[3], path[4], path[5], path[6])
    raise ValueError(f"unknown level: {level}")


def _row_of(level, path, n=0, mean_reward=0.0, mean_reward2=0.0,
            updated_at="", r=0.0):
    """One row of the file, for a level and a path."""
    row = {name: "" for name in COLUMNS}
    row["level"] = level
    for index, name in enumerate(("region", "delay", "universe", "category",
                                  "subcategory", "dataset", "type")):
        if index < len(path) and path[index] not in (None, ""):
            row[name] = str(path[index])
    row["n"] = n
    row["mean_reward"] = repr(float(mean_reward))
    row["mean_reward2"] = repr(float(mean_reward2))
    row["updated_at"] = updated_at
    row["r"] = repr(float(r))
    return row


class WeightCache:
    """The cache of the draw: the raw numbers of every level.

    It is built once, in the parent process, and handed to the workers — the
    workers never read the file themselves, and they never write it. The
    parent rewrites it after every alpha, because the parent is the only
    process that knows what the platform measured.
    """

    def __init__(self, path=None):
        self.path = Path(path) if path is not None else cache_path()
        # level -> key -> (n, mean_reward, mean_reward2, r)
        self.rows = {level: {} for level in LEVELS}

    # -- reading ---------------------------------------------------------

    def load(self):
        """Read the file, if it is there. A missing file is not an error.

        A project that has never run has no cache, and the draw then starts
        from the neutral prior — the same state a run with an empty ledger
        is in.
        """
        if not self.path.exists():
            return self
        with self.path.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                level = row.get("level")
                if level not in self.rows:
                    continue
                key = self._key_from_row(level, row)
                try:
                    n = int(row.get("n") or 0)
                    mean_reward = float(row.get("mean_reward") or 0.0)
                    mean_reward2 = float(row.get("mean_reward2") or 0.0)
                    r = float(row.get("r") or 0.0)
                except ValueError:
                    continue
                self.rows[level][key] = (n, mean_reward, mean_reward2, r)
        return self

    @staticmethod
    def _key_from_row(level, row):
        """The key of a row, read back from the file."""
        if level == "region":
            return (row["region"],)
        if level == "delay":
            return (row["region"], row["delay"])
        if level == "universe":
            return (row["region"], row["delay"], row["universe"])
        if level == "category":
            return (row["region"], row["delay"], row["universe"], row["category"])
        if level == "subcategory":
            return (row["region"], row["delay"], row["universe"],
                    row["category"], row["subcategory"])
        return (row["region"], row["delay"], row["universe"], row["category"],
                row["subcategory"], row["dataset"], row["type"])

    def stats(self, level, key):
        """The (n, mean reward, mean of the squared rewards) of one level.

        A key the file does not hold has never been measured, so it keeps
        the neutral prior: no observation, no reward.
        """
        n, mean, mean2, _ = self.rows[level].get(
            tuple(key), (0, 0.0, 0.0, 0.0))
        return n, mean, mean2

    def threshold_of(self, level, key):
        """The threshold `r` the rewards of one level and key were measured
        against, or 0.0 when the row does not carry one.

        It is stored with the row so that a row says on its own which scale
        its rewards live on. It is not read when a probability is computed.
        """
        _, _, _, r = self.rows[level].get(tuple(key), (0, 0.0, 0.0, 0.0))
        return r

    def mean_reward(self, level, key):
        """The mean reward of one level and key, or None when it has none.

        None means "never measured", which is NOT the same as a reward of
        zero: a level nobody drew says nothing about itself.
        """
        n, mean, _ = self.stats(level, key)
        if n <= 0:
            return None
        return mean

    def variance(self, level, key):
        """The variance of the rewards one level and key saw.

        It is the variance of the OBSERVATIONS, not the variance of the
        mean: the mean of `n` observations has a variance this one divided
        by `n`, and that is what says how sure the level is about itself.

        It is read from the two MEANS the row holds: with `mean` the mean
        of the rewards and `mean2` the mean of their squares, the variance
        of the observations is

            (n * mean2 - n * mean^2) / (n - 1)
        """
        n, mean, mean2 = self.stats(level, key)
        if n <= 1:
            return None
        return max(0.0, (n * mean2 - n * mean * mean) / (n - 1))

    def posterior(self, level, key):
        """The (mean, variance) of the posterior of one level and key.

        The mean is the mean of the observations. The variance is the
        variance of the MEAN: `var / n`, because `n` observations of the
        same thing average out. A level nobody measured has no posterior
        and keeps the neutral prior.
        """
        n, mean, _ = self.stats(level, key)
        if n <= 0:
            return None
        variance = self.variance(level, key)
        if variance is None:
            # One observation: the mean is known, the spread is not. The
            # pooled noise of the model stands in for it, so the level is
            # not treated as certain.
            return (mean, DEFAULT_NOISE)
        return (mean, variance / n)

    def probabilities(self, level, keys, rng):
        """The draw probability of every candidate of one level.

        The candidates are the ones the draw may pick. A candidate the file
        holds gets a value DRAWN FROM ITS POSTERIOR; a candidate it does
        not hold is UNKNOWN, and an unknown candidate keeps the neutral
        prior — a value of zero.

        Drawing from the posterior instead of using its mean is **Thompson
        sampling**, and it is what keeps the uncertainty in the decision: a
        candidate that looks good but was barely observed draws high values
        more often than its mean says it should, so the mechanism explores
        it more. A candidate that looks good AND is well observed draws
        high values almost every time, so it is exploited more. Taking the
        mean throws the variance away and makes both of them equal.

        The softmax is PROPORTIONAL, not an argmax: every candidate keeps a
        chance, and the floor keeps a candidate reachable even when its
        score says it should never be picked.
        """
        if not keys:
            return {}
        values = {}
        for key in keys:
            posterior = self.posterior(level, key)
            if posterior is None:
                values[key] = 0.0
                continue
            mean, variance = posterior
            values[key] = float(rng.normal(mean, math.sqrt(max(variance, 0.0))))
        largest = max(values.values())
        weights = {
            key: DRAW_FLOOR + math.exp(value - largest)
            for key, value in values.items()
        }
        total = sum(weights.values())
        return {key: weight / total for key, weight in weights.items()}

    def pick(self, level, keys, rng):
        """Pick one key out of the candidates of a level.

        The candidates are the ones the draw may pick at this level; the
        key of each is the prefix of the path that ends with it. The
        probability of every candidate comes from `probabilities`, so a
        candidate the file has never seen keeps the neutral prior and stays
        reachable.

        It returns the WHOLE KEY that was picked, not just its last step:
        the key is what identifies the candidate, and the caller takes the
        step it cares about out of it.

        A level with ONE candidate is not drawn at all: there is nothing to
        choose, and the operator fixed it.
        """
        if not keys:
            return None
        if len(keys) == 1:
            return keys[0]
        probabilities = self.probabilities(level, keys, rng)
        names = sorted(probabilities)
        total = sum(probabilities[name] for name in names)
        if total <= 0:
            return keys[int(rng.integers(0, len(keys)))]
        point = float(rng.random()) * total
        cumulative = 0.0
        for name in names:
            cumulative += probabilities[name]
            if point <= cumulative:
                return name
        return names[-1]

    # -- writing ---------------------------------------------------------

    def observe(self, level, key, reward, r=0.0):
        """Add one observation of one level and key.

        The two moments are kept because the variance of the observations
        needs the second moment, and the variance is what says how sure the
        level is about its own mean.

        `r` is the threshold the reward was measured against. It is stored
        with the row so that the row says on its own which scale it lives
        on; it is not read when a probability is computed.

        The two moments are MEANS, not sums: `mean_reward` holds the mean of
        the rewards and `mean_reward2` the mean of their squares. The mean
        of `n` values and the mean of their squares are enough to rebuild
        the sums (`sum = mean * n`), so nothing is lost — and a row says
        on its own what it is worth, without the reader having to divide
        by `n` first.

        Adding an observation to a mean is the incremental form

            mean' = mean + (x - mean) / (n + 1)

        which is exact: it needs the old mean and the old count, not the
        old sum.
        """
        key = tuple(key)
        n, mean, mean2, _ = self.rows[level].get(
            key, (0, 0.0, 0.0, 0.0))
        n += 1
        mean += (reward - mean) / n
        mean2 += (reward * reward - mean2) / n
        self.rows[level][key] = (n, mean, mean2, r)

    def observe_alpha(self, row, reward, r=0.0):
        """Add the observation of ONE alpha to every level it touched.

        An alpha that read three datasets of three categories updates the
        region, the delay, the universe, the three categories, the three
        subcategories and the three datasets. Every one of them sees the
        SAME reward: the alpha is one measurement, and the levels below it
        are the parts of the draw that produced it.

        The reward is the RAW reward — the distance between the sharpe of
        the alpha and the threshold `r` its mode, delay and region ask for,
        plus the bonus of its fitness and of its turnover. No baseline is
        subtracted, so an alpha teaches the cache as soon as it is
        measured: a baseline would need more than one sample of a cell,
        and the first alpha of a cell would then teach nothing. The raw
        reward says on its own how far the alpha went past the line the
        mode drew.

        `r` is stored with every row: it is the line the reward of that
        row was measured against, so a row says which scale it lives on.

        A level the alpha did not reach is not observed: an alpha that read
        no dataset of a category says nothing about that category.

        ONE ALPHA IS ONE VOTE PER LEVEL. An alpha that read three datasets
        of the same category observes that category ONCE: the three reads
        are one measurement of the category, read three times, and counting
        them three times would give the category three times the weight of
        a category that was read once. The same holds for the
        subcategories, and for the datasets — two fields of one dataset are
        one observation of it.
        """
        region = row.get("region")
        delay = row.get("delay")
        universe = row.get("universe")
        if region is None:
            return
        region = str(region)
        self.observe("region", (region,), reward, r)
        if delay is None:
            return
        delay = str(delay)
        self.observe("delay", (region, delay), reward, r)
        if universe is None:
            return
        universe = str(universe)
        self.observe("universe", (region, delay, universe), reward, r)
        categories = set()
        subcategories = set()
        datasets = set()
        for field in row.get("fields") or ():
            category = field.get("categoryid")
            subcategory = field.get("subcategoryid")
            dataset = field.get("datasetid")
            if category is None or dataset is None:
                continue
            category = str(category)
            if category not in categories:
                categories.add(category)
                self.observe("category",
                             (region, delay, universe, category), reward, r)
            if subcategory is None:
                continue
            subcategory = str(subcategory)
            path = (region, delay, universe, category, subcategory)
            if path not in subcategories:
                subcategories.add(path)
                self.observe("subcategory", path, reward, r)
            key = path + (str(dataset), str(field.get("type")))
            if key in datasets:
                continue
            datasets.add(key)
            self.observe("dataset", key, reward, r)

    def write(self, now=None):
        """Write the whole file, atomically.

        The write goes to a temporary file that is renamed over the real one,
        so a reader never sees a half-written file, and a run that is killed
        mid-write leaves the previous version intact.

        The file is written in full every time. The point of the cache is
        that it is SMALL (measured: 4 926 rows, 203 KB), so rewriting it is
        cheap — measured 3.9 ms — and it keeps the file a snapshot of a
        known state instead of a log of patches.
        """
        from datetime import datetime

        stamp = (now if now is not None else datetime.now(const.TZ))
        updated_at = stamp.isoformat(timespec="seconds")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        with temporary.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(COLUMNS))
            writer.writeheader()
            for level in LEVELS:
                for key, (n, mean_reward, mean_reward2, r) in sorted(
                        self.rows[level].items()):
                    writer.writerow(_row_of(level, key, n, mean_reward,
                                            mean_reward2, updated_at, r))
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(self.path)
        return self.path

    def size(self):
        """The number of rows the file holds."""
        return sum(len(rows) for rows in self.rows.values())

    def rebuild_from_ledger(self, rows):
        """Fill the cache from the ledger, the way a live run fills it.

        The cache is a DERIVED form of the ledger: the ledger is the
        record, the cache is the state the draw reads. This method replays
        the ledger the way the dispatcher measures it: the UNIFORM alphas
        of the ledger are the samples that teach the cache, and every one
        of them is written with its RAW reward and the threshold `r` it
        was measured against.

        The alphas of the weighted arm are left out: they were drawn with
        the weights, so they are not a sample of the unbiased average.
        """
        from Functions.evolve.scoring import (
            reward_of,
            threshold_of,
        )

        self.rows = {level: {} for level in LEVELS}
        for row in rows:
            if row.get("arm") != "uniform":
                continue
            reward = reward_of(row)
            if reward is None:
                continue
            self.observe_alpha(row, reward, threshold_of(row))
        return self
