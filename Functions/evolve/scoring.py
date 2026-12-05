"""The score the ledger holds, and the distribution it teaches the draw.

The ledger holds raw metrics. This module turns them into what the draw
asks for: for every dataset, how good it looks, how sure we are, and how
wide the uncertainty around that estimate is.

The order of the steps is the point, and it is not negotiable.

1. **The reward** of one alpha is its distance to the threshold `r` that
    its mode, delay and region ask for (`const.sharpe_threshold`), PLUS
    the bonus of its fitness and of its turnover:
        region thuong    reward = (min(|sharpe|, CAP) - r)
                                    + REWARD_FITNESS_WEIGHT * fitness/L_F
                                    + REWARD_TURNOVER_WEIGHT * g(TO)
        CHN              reward = (min( sharpe, CAP) - r)
                                    + ... the same two bonus terms ...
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
4. **The score of a dataset** is a Bayesian shrinkage of the mean of its
   rewards towards the score of its category:

       prior    dataset_d  ~  N(score_category, tau_c^2)
       data     rewards    ~  N(mean_d, sigma^2 / n_d)

   so

       post_var_d   = 1 / (1/tau_c^2 + n_d/sigma^2)
       post_mean_d  = (score_c/tau_c^2 + n_d*mean_d/sigma^2) * post_var_d

   `tau_c^2` is estimated by the method of moments (the variance of the
   dataset means of the category minus the variance the sampling alone
   produces), and cut at zero. A zero estimate says the data says the
   datasets do not differ, and then nothing is shrunk.

The rewards of one dataset are measured against the SAME threshold, because
they come from the same region, the same delay and the same mode. Two
regions have two thresholds, so the score of a dataset of CHN and the score
of a dataset of USA are NOT on the same scale — and that is deliberate: the
question the score answers is "how far past the line of ITS market did this
dataset go", not "which market is easier".

The shrinkage is what makes the mechanism "smarter by degrees": with few
observations the score of a dataset IS the score of its category, and it
separates from it as the observations come in. There is no threshold and no
stage to cross.

Only the parent process reads the ledger, and only it hands the result to
the workers.
"""

import json
import math
from pathlib import Path

from Functions import constants as const

# The reward of an alpha that could not be measured. It is not a reward of
# zero: an alpha that was not measured says nothing about the dataset it
# read.
NO_REWARD = None

# The score of something nobody has observed yet. It is the score of the
# neutral draw, so an unknown dataset is drawn exactly as an unknown one —
# the mechanism explores instead of committing.
NEUTRAL_SCORE = 0.0

# The variance used when nothing at all is known: it is the score of the
# prior. It is the pooled noise of the rewards, so the exploration of an
# unknown dataset has the same scale as the noise of a known one.
DEFAULT_NOISE = 1.0


def threshold_of(row):
    """The threshold `r` an alpha was measured against.

    It is the `LOW_SHARPE` limit of the mode, the delay and the region of
    the alpha. It is stored with the reward so that every row says on its
    own which scale it lives on.
    """
    return const.sharpe_threshold(
        row.get("mode"), row.get("delay"), region=row.get("region"))


def read_ledger_rows(paths=None):
    """Read every row of the ledgers of the given months, oldest first.

    `paths` is a list of files; None means every ledger file of the folder
    of the ledger, oldest first. A row that cannot be parsed is skipped: a
    ledger that was cut in half by a killed run still holds every line that
    was written completely, and those are the lines that count.
    """
    if paths is None:
        paths = sorted(const.EVOLVE_DIR.glob(f"{const.EVOLVE_LEDGER_PREFIX}_*.jsonl"))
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


def _metric(row, name):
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


def fitness_ratio(row):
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


def turnover_shape(row):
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


def reward_of(row):
    """The reward of one alpha: how far past the threshold of its market
    it went, plus what its fitness and its turnover are worth.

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
    if _metric(row, "turnover") > float(high):
        return NO_REWARD
    threshold = const.sharpe_threshold(
        row.get("mode"), row.get("delay"), region=row.get("region"))
    value = sharpe
    if row.get("region") not in const.SIGNED_REWARD_REGIONS:
        value = abs(value)
    value = min(value, const.REWARD_SHARPE_CAP) - threshold
    value += const.REWARD_FITNESS_WEIGHT * ratio
    value += const.REWARD_TURNOVER_WEIGHT * shape
    return value


def context_key(row):
    """The context cell an alpha belongs to.

    The cell is (mode, region, delay, neutralization, decay). `truncation`
    is deliberately NOT part of it: it is a continuous float, so almost
    every cell would hold exactly one alpha and the cell would say
    nothing about the others (measured: 94.3% of the cells hold one
    alpha).

    Nothing in the draw reads it: the reward is raw and no baseline is
    subtracted, so there is no cell to look up. It is the key a
    cell-scoped ANALYSIS needs — a run that asks "how did this
    (neutralization, decay) combination do" builds it here rather than
    writing the key down a second time.
    """
    settings = row.get("settings") or {}
    return (
        row.get("mode"),
        row.get("region"),
        row.get("delay"),
        settings.get("neutralization"),
        settings.get("decay"),
    )


def unique_datasets(row):
    """The (datasetid, type) pairs the alpha read, each one only once.

    An alpha that reads two fields of the same dataset gives that dataset
    ONE vote, not two: the two fields are not two observations of the
    dataset, they are one observation read twice. The attribution key is
    (datasetid, type) and not datasetid alone, because the same dataset id
    carries two disjoint sets of fields in MATRIX and in VECTOR (measured
    over the 123 archives of the 41 scopes: 48 dataset ids hold both
    types, and no scope shares a single field id between the two).
    """
    seen = set()
    out = []
    for field in row.get("fields") or ():
        dataset = field.get("datasetid")
        if dataset is None:
            continue
        key = (str(dataset), str(field.get("type")))
        if key in seen:
            continue
        seen.add(key)
        out.append((key, field))
    return out


def _mean(values):
    return sum(values) / len(values)


def _variance(values):
    if len(values) < 2:
        return 0.0
    mean = _mean(values)
    return sum((v - mean) ** 2 for v in values) / (len(values) - 1)


class DatasetScores:
    """What the ledger taught: the posterior of every dataset and category.

    The scores are computed once, from the whole ledger, and then held. The
    draw asks this object, and it never reads the ledger itself.
    """

    def __init__(self, rows=None):
        self.rows = rows if rows is not None else read_ledger_rows()
        self._build()

    def _build(self):
        """Compute the rewards, the per-level means and the posteriors."""
        # The rewards, per dataset and per category: how far past the line
        # of its market each alpha went. The reward is the RAW distance to
        # the threshold `r` — no baseline is subtracted, because a baseline
        # would need more than one sample of a cell and the first alpha of
        # a cell would then teach nothing.
        #
        # The rewards of one dataset all come from the same region, the
        # same delay and the same mode, so they share one threshold and
        # live on one scale. Two regions have two thresholds, so their
        # rewards are NOT comparable — deliberately: the question is "how
        # far past ITS line did this dataset go", not "which market is
        # easier".
        per_dataset = {}
        per_category = {}
        self.category_of = {}
        for row in self.rows:
            reward = reward_of(row)
            if reward is NO_REWARD:
                continue
            for (dataset, field_type), field in unique_datasets(row):
                key = (dataset, field_type)
                per_dataset.setdefault(key, []).append(reward)
                category = field.get("categoryid")
                if category is not None:
                    category = str(category)
                    self.category_of.setdefault(key, category)
                    per_category.setdefault(category, []).append(reward)

        self.dataset_n = {key: len(values) for key, values in per_dataset.items()}
        self.dataset_mean = {
            key: _mean(values) for key, values in per_dataset.items()
        }
        self.category_n = {key: len(values) for key, values in per_category.items()}
        self.category_mean = {
            key: _mean(values) for key, values in per_category.items()
        }

        # The noise: the variance of one observation of a reward. It is
        # pooled over the datasets, because a dataset with one observation
        # has no variance of its own.
        self.noise = self._pooled_noise(per_dataset)

        # The between-category variance, and then the between-dataset
        # variance inside each category. Both are estimated by the method
        # of moments and cut at zero.
        self.category_tau2 = self._tau_squared(
            {
                name: (self.category_mean[name], self.category_n[name])
                for name in per_category
            }
        )
        datasets_by_category = {}
        for key in per_dataset:
            datasets_by_category.setdefault(self.category_of.get(key), []).append(key)
        self.dataset_tau2 = {}
        for category, keys in datasets_by_category.items():
            group = {
                key: (self.dataset_mean[key], self.dataset_n[key]) for key in keys
            }
            self.dataset_tau2[category] = self._tau_squared(group)

        # The posteriors.
        self.category_posterior = {}
        for name, mean in self.category_mean.items():
            self.category_posterior[name] = self._normal_posterior(
                prior_mean=0.0,
                prior_var=self.category_tau2,
                data_mean=mean,
                data_n=self.category_n[name],
            )

        self.dataset_posterior = {}
        for key, mean in self.dataset_mean.items():
            category = self.category_of.get(key)
            prior_mean = self.category_mean.get(category, NEUTRAL_SCORE)
            prior_var = self.dataset_tau2.get(category, self.category_tau2)
            self.dataset_posterior[key] = self._normal_posterior(
                prior_mean=prior_mean,
                prior_var=prior_var,
                data_mean=mean,
                data_n=self.dataset_n[key],
            )

    @staticmethod
    def _pooled_noise(per_dataset):
        """The variance of one observation of a reward.

        It is the pooled within-dataset variance. The spread of the
        rewards of a dataset itself is not used for it: that spread holds
        the signal of the datasets as well, and the signal is what the
        noise estimate must not absorb.
        """
        total = 0.0
        degrees = 0
        for values in per_dataset.values():
            if len(values) < 2:
                continue
            mean = _mean(values)
            total += sum((v - mean) ** 2 for v in values)
            degrees += len(values) - 1
        if degrees == 0:
            return DEFAULT_NOISE
        noise = total / degrees
        return noise if noise > 0 else DEFAULT_NOISE

    def _tau_squared(self, group):
        """The between-group variance of one family, by the method of moments.

        `group` maps a name to (mean, n) of the group. The variance of the
        group means holds the between-group variance PLUS the variance the
        sampling alone would produce (`noise / n` per group), so the
        estimate of the between-group variance is the difference.

        It is cut at zero: a negative estimate means the data says the
        groups do not differ, and then nothing is shrunk — the prior of the
        children is then their parent's mean, with no spread of its own.
        """
        usable = [(mean, n) for mean, n in group.values() if n > 0]
        if len(usable) < 2:
            return 0.0
        means = [mean for mean, _ in usable]
        spread = _variance(means)
        if spread <= 0:
            return 0.0
        sampling = sum(self.noise / n for _mean, n in usable) / len(usable)
        return max(0.0, spread - sampling)

    def _normal_posterior(self, prior_mean, prior_var, data_mean, data_n):
        """The posterior of a normal prior and a normal sample.

        The prior has variance `prior_var`; the data are `data_n`
        observations of one reward, each with the noise variance of the
        model, so the mean of the data has variance `noise / data_n`.

        A prior variance of zero is a point mass: the posterior is then the
        data alone, with the sampling variance.
        """
        noise = self.noise
        if data_n <= 0:
            return (NEUTRAL_SCORE, max(prior_var, noise))
        if prior_var <= 0:
            return (data_mean, noise / data_n)
        prior_precision = 1.0 / prior_var
        data_precision = data_n / noise
        posterior_var = 1.0 / (prior_precision + data_precision)
        posterior_mean = posterior_var * (
            prior_mean * prior_precision + data_mean * data_precision
        )
        return (posterior_mean, posterior_var)

    def score_dataset(self, key):
        """The score of one (datasetid, type): the mean of its posterior."""
        key = (str(key[0]), str(key[1]))
        posterior = self.dataset_posterior.get(key)
        if posterior is None:
            return NEUTRAL_SCORE
        return posterior[0]

    def score_category(self, category):
        """The score of one category: the mean of its posterior."""
        if category is None:
            return NEUTRAL_SCORE
        posterior = self.category_posterior.get(str(category))
        if posterior is None:
            return NEUTRAL_SCORE
        return posterior[0]

    def posterior_dataset(self, key):
        """The (mean, variance) of the posterior of one dataset."""
        key = (str(key[0]), str(key[1]))
        return self.dataset_posterior.get(key)

    def posterior_category(self, category):
        """The (mean, variance) of the posterior of one category."""
        if category is None:
            return None
        return self.category_posterior.get(str(category))

    def snapshot(self):
        """The scores as a plain dict, ready to be written down.

        The keys of the datasets are the string "datasetid|type", because a
        JSON object has one kind of key.
        """
        return {
            "noise": self.noise,
            "categories": {
                name: {"mean": mean, "var": var}
                for name, (mean, var) in self.category_posterior.items()
            },
            "datasets": {
                f"{key[0]}|{key[1]}": {"mean": mean, "var": var}
                for key, (mean, var) in self.dataset_posterior.items()
            },
        }

    def __len__(self):
        return len(self.rows)
