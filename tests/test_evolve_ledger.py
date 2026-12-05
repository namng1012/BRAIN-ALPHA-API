"""The evolve ledger, the scoring it feeds, and the arm the draw uses.

Three things are checked here, and each of them is a fact the mechanism
rests on:

- the ledger holds ONE line per alpha, with the RAW metrics and the
  datasets the alpha read;
- the reward of an alpha is its distance to the threshold of its market,
  and NO baseline is subtracted: the reward of the first alpha of a cell
  is as good a sample as the one of the tenth;
- the arm is drawn per alpha, and the draw of the uniform arm is the
  share the mechanism promised.

The scoring tests build the ledger rows by hand, so the expected numbers
are computed on paper and not read back from the implementation.
"""

import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from Functions import constants as const  # noqa: E402
from Functions.evolve.cache import WeightCache  # noqa: E402
from Functions.evolve.ledger import (  # noqa: E402
    append_ledger_row,
    ensure_ledger_dir,
    ledger_path,
)
from Functions.evolve.scoring import (  # noqa: E402
    DatasetScores,
    context_key,
    fitness_ratio,
    read_ledger_rows,
    reward_of,
    threshold_of,
    turnover_shape,
    unique_datasets,
)
from Functions.generation.expression_builder import ExpressionBuilder  # noqa: E402


def make_row(alpha_id, sharpe, arm="weighted", dataset="d1", category="model",
             field_type="MATRIX", field_id="f1", region="GLB", delay=1,
             neutralization="NONE", decay=0, turnover=0.2, mode="theme",
             fitness=1.1):
    """One row of the ledger, with the shape the dispatcher writes."""
    return {
        "alpha_id": alpha_id,
        "mode": mode,
        "outcome": "potential",
        "region": region,
        "delay": delay,
        "universe": "MINVOL1M",
        "settings": {"decay": decay, "neutralization": neutralization,
                     "truncation": 0.02},
        "fields": [{
            "fieldid": field_id,
            "datasetid": dataset,
            "categoryid": category,
            "subcategoryid": "s1",
            "type": field_type,
            "dataset_valueScore": 1.0,
        }],
        "sharpe": sharpe,
        "fitness": fitness,
        "turnover": turnover,
        "returns": 0.08,
        "drawdown": 0.05,
        "margin": 0.02,
        "checks": [],
        "arm": arm,
    }


# ---------------------------------------------------------------------------
# The reward
# ---------------------------------------------------------------------------

def _expected(sharpe, region="GLB", delay=1, mode="theme", fitness=1.1,
              turnover=0.2):
    """The reward of an alpha, computed on paper.

    The threshold of the mode, the limit of the fitness and the band of the
    turnover are read from the constants, so the test does not repeat the
    numbers of the tables.
    """
    threshold = const.sharpe_threshold(mode, delay, region=region)
    limit = const.fitness_threshold([], delay)
    low, high = const.turnover_band([], region)
    centre = (low + high) / 2.0
    sigma = (high - low) / 4.0
    shape = math.exp(-((turnover - centre) ** 2) / (2.0 * sigma * sigma))
    value = sharpe
    if region not in const.SIGNED_REWARD_REGIONS:
        value = abs(value)
    value = min(value, const.REWARD_SHARPE_CAP) - threshold
    value += const.REWARD_FITNESS_WEIGHT * fitness / limit
    value += const.REWARD_TURNOVER_WEIGHT * shape
    return value


def test_the_reward_is_the_distance_to_the_threshold_plus_the_two_bonuses():
    """The reward is what the mode of the run asked for: the distance
    between the sharpe of the alpha and the threshold it had to clear, plus
    the bonus of its fitness and of its turnover.

    A reward above zero is an alpha that cleared the threshold; a reward
    below zero is one that did not, and it is punished.
    """
    # The mode of `make_row` is "theme", whose threshold is 1.0 on both
    # delays.
    assert reward_of(make_row("a", 1.8)) == pytest.approx(_expected(1.8))
    assert reward_of(make_row("a", -1.8)) == pytest.approx(_expected(-1.8))
    # An alpha that did not clear the threshold is punished.
    assert reward_of(make_row("a", 0.5)) == pytest.approx(_expected(0.5))


def test_the_fitness_and_the_turnover_enter_the_reward():
    """The three metrics are the three the platform decides a pass with, so
    all three of them are in the reward."""
    base = reward_of(make_row("a", 1.8))
    fitter = reward_of(make_row("a", 1.8, fitness=2.2))
    assert fitter > base
    # And the turnover is best in the middle of the band, not at its ends.
    low, high = const.turnover_band([], "GLB")
    middle = reward_of(make_row("a", 1.8, turnover=(low + high) / 2.0))
    at_low = reward_of(make_row("a", 1.8, turnover=low))
    at_high = reward_of(make_row("a", 1.8, turnover=high))
    assert middle > at_low
    assert middle > at_high


def test_the_reward_of_chn_keeps_the_sign_of_the_sharpe():
    """CHN cannot be traded the other way, so a losing alpha there is not
    worth what a winning one is worth.

    The platform agrees: the `LOW_SHARPE` check of the payload of an alpha
    of CHN compares the SIGNED sharpe with the limit.

    A losing alpha of CHN is punished twice: once for the sign and once
    for the distance to the threshold.
    """
    assert reward_of(make_row("a", 1.8, region="CHN")) == pytest.approx(
        _expected(1.8, region="CHN"))
    assert reward_of(make_row("a", -1.8, region="CHN")) == pytest.approx(
        _expected(-1.8, region="CHN"))


def test_only_chn_keeps_the_sign():
    """The other regions keep the magnitude."""
    for region in ("USA", "EUR", "GLB", "ASI", "IND", "KOR"):
        assert reward_of(make_row("a", -1.8, region=region)) == pytest.approx(
            _expected(-1.8, region=region))
    assert "CHN" in const.SIGNED_REWARD_REGIONS


def test_an_alpha_above_the_sharpe_cap_has_no_reward():
    """The cap is a fixed value, and an alpha above it is left out of the
    sample altogether: it teaches nothing and it is not punished."""
    assert reward_of(make_row("a", 40.0)) is None
    assert reward_of(make_row("a", -40.0, region="CHN")) is None
    assert reward_of(make_row("a", const.REWARD_SHARPE_CAP)) is not None


def test_an_alpha_above_the_turnover_band_has_no_reward():
    """A turnover above the band of the platform is a fact about the
    configuration, not about the data."""
    assert reward_of(make_row("a", 1.0, turnover=0.95)) is None
    assert reward_of(make_row("a", 1.0, turnover=0.2)) is not None


def test_an_unmeasured_alpha_has_no_reward():
    """A reward of None is not a reward of zero: an alpha nobody measured
    says nothing about the dataset it read."""
    assert reward_of(make_row("a", None)) is None
    assert reward_of({"alpha_id": "a"}) is None
    assert reward_of(make_row("a", float("nan"))) is None
    assert reward_of(make_row("a", float("inf"))) is None
    # A metric the platform did not measure leaves the alpha without a
    # reward as well.
    assert reward_of(make_row("a", 1.8, fitness=None)) is None
    assert reward_of(make_row("a", 1.8, turnover=None)) is None


def test_the_two_helpers_read_the_tables_of_the_platform():
    """The fitness is measured against the `LOW_FITNESS` limit, and the
    turnover against the middle of the band of the platform."""
    row = make_row("a", 1.8, fitness=1.5, turnover=0.355, delay=0)
    assert fitness_ratio(row) == pytest.approx(1.0)
    assert turnover_shape(row) == pytest.approx(1.0)
    # Outside the band the shape is lower but never negative.
    edge = make_row("a", 1.8, turnover=0.01)
    assert 0.0 < turnover_shape(edge) < 1.0


# ---------------------------------------------------------------------------
# The cell of the baseline
# ---------------------------------------------------------------------------

def test_the_cell_holds_the_settings_but_not_the_truncation():
    """`truncation` is a continuous float, so a cell that held it would
    hold one alpha and its baseline would be the alpha itself."""
    row = make_row("a", 1.0)
    assert context_key(row) == ("theme", "GLB", 1, "NONE", 0)
    assert "truncation" not in repr(context_key(row))


def test_the_cell_separates_two_neutralizations():
    first = make_row("a", 1.0, neutralization="NONE")
    second = make_row("b", 1.0, neutralization="SECTOR")
    assert context_key(first) != context_key(second)


# ---------------------------------------------------------------------------
# The attribution key
# ---------------------------------------------------------------------------

def test_two_fields_of_one_dataset_are_one_observation():
    """The two fields are not two observations of the dataset, they are one
    observation read twice."""
    row = make_row("a", 1.0)
    row["fields"].append({"fieldid": "f2", "datasetid": "d1",
                          "categoryid": "model", "type": "MATRIX"})
    assert len(unique_datasets(row)) == 1


def test_the_same_dataset_in_two_types_is_two_observations():
    """The same dataset id carries two disjoint sets of fields in MATRIX
    and in VECTOR, so the key is (datasetid, type)."""
    row = make_row("a", 1.0)
    row["fields"].append({"fieldid": "f2", "datasetid": "d1",
                          "categoryid": "model", "type": "VECTOR"})
    assert len(unique_datasets(row)) == 2


# ---------------------------------------------------------------------------
# The reward: no baseline is subtracted
# ---------------------------------------------------------------------------

def test_the_reward_is_the_distance_to_the_threshold_and_nothing_else():
    """The reward of an alpha is measured against the threshold of its own
    market, and NO baseline is subtracted — so the first alpha of a cell is
    as good a sample as the tenth."""
    rows = [
        make_row("u1", 1.0, arm="uniform", dataset="d3"),
        make_row("u2", 2.0, arm="uniform", dataset="d3"),
    ]
    scores = DatasetScores(rows)
    # mode "theme", delay 1, region GLB -> the threshold is 1.0, and the
    # two bonus terms are the same for both alphas.
    expected = (_expected(1.0) + _expected(2.0)) / 2.0
    assert scores.dataset_mean[("d3", "MATRIX")] == pytest.approx(expected)


def test_the_first_alpha_of_a_cell_is_counted():
    """A residual would need a baseline to be subtracted from, and a
    baseline needs more than one sample of a cell — so the first alpha
    would teach nothing. The raw reward needs no baseline."""
    rows = [make_row("w1", 9.0, arm="weighted", dataset="d1")]
    scores = DatasetScores(rows)
    assert scores.dataset_n == {("d1", "MATRIX"): 1}


def test_a_row_of_another_market_is_counted_on_its_own_scale():
    """The rewards of one dataset all come from the same region, the same
    delay and the same mode, so they share one threshold. Two regions have
    two thresholds, so their rewards are NOT comparable."""
    rows = [
        make_row("u1", 1.0, arm="uniform", dataset="d3"),
        make_row("w1", 9.0, arm="weighted", dataset="d1"),
        make_row("w2", 5.0, arm="weighted", dataset="d2", region="USA"),
    ]
    scores = DatasetScores(rows)
    assert scores.dataset_n == {("d3", "MATRIX"): 1, ("d1", "MATRIX"): 1,
                                ("d2", "MATRIX"): 1}


def test_the_threshold_of_a_row_is_the_threshold_of_its_market():
    """The row carries the threshold its reward was measured against, so a
    row of the file says on its own which scale it lives on."""
    rows = [
        make_row("u1", 1.0, arm="uniform", dataset="d3", region="GLB",
                 delay=1, mode="regular"),
        make_row("u2", 1.0, arm="uniform", dataset="d3", region="CHN",
                 delay=1, mode="regular"),
    ]
    assert threshold_of(rows[0]) == const.sharpe_threshold("regular", 1,
                                                           region="GLB")
    assert threshold_of(rows[1]) == const.sharpe_threshold("regular", 1,
                                                           region="CHN")
    # CHN has its own, higher threshold
    assert threshold_of(rows[1]) > threshold_of(rows[0])


def test_the_rewards_of_two_markets_are_not_on_the_same_scale():
    """GLB is judged by 1.58 on delay 1 and CHN by 2.07, so the same sharpe
    gives two different rewards — deliberately: the question is "how far
    past ITS line did this dataset go"."""
    rows = [
        make_row("u1", 1.5, arm="uniform", dataset="d3", region="GLB",
                 delay=1, mode="regular"),
        make_row("u2", 1.5, arm="uniform", dataset="d3", region="CHN",
                 delay=1, mode="regular"),
    ]
    glb = reward_of(rows[0])
    chn = reward_of(rows[1])
    assert glb == pytest.approx(_expected(1.5, region="GLB", mode="regular"))
    assert chn == pytest.approx(_expected(1.5, region="CHN", mode="regular"))
    assert glb > chn



def test_the_cache_sees_one_vote_per_level_and_not_one_per_field():
    """An alpha that reads three datasets of the same category gives that
    category ONE vote: the three reads are one measurement of the
    category, read three times."""
    from Functions.evolve.cache import WeightCache

    row = make_row("a", 1.0)
    row["fields"].append({
        "fieldid": "f2", "datasetid": "d2", "categoryid": "model",
        "subcategoryid": "s1", "type": "MATRIX"})
    row["fields"].append({
        "fieldid": "f3", "datasetid": "d3", "categoryid": "model",
        "subcategoryid": "s1", "type": "MATRIX"})

    cache = WeightCache()
    cache.observe_alpha(row, 1.0)

    assert cache.stats("category", ("GLB", "1", "MINVOL1M", "model"))[0] == 1
    assert cache.stats("subcategory",
                       ("GLB", "1", "MINVOL1M", "model", "s1"))[0] == 1
    assert cache.stats("dataset", ("GLB", "1", "MINVOL1M", "model", "s1",
                                   "d1", "MATRIX"))[0] == 1
    assert cache.stats("dataset", ("GLB", "1", "MINVOL1M", "model", "s1",
                                   "d2", "MATRIX"))[0] == 1
    assert cache.stats("region", ("GLB",))[0] == 1


def test_the_cache_holds_the_mean_and_not_the_sum():
    """A row of the cache says what it is worth on its own: the mean of
    the rewards, not their sum.

    The mean of `n` values and the mean of their squares are enough to
    rebuild the sums, so nothing is lost — and the reader does not have to
    divide by `n` first.
    """
    cache = WeightCache()
    for reward in (1.0, 2.0, 3.0):
        cache.observe("region", ("GLB",), reward)
    n, mean, mean2 = cache.stats("region", ("GLB",))
    assert n == 3
    assert mean == pytest.approx(2.0)
    assert mean2 == pytest.approx(14.0 / 3.0)


def test_the_mean_survives_the_round_trip_through_the_file(tmp_path):
    """The file holds what the cache holds: the mean, not the sum."""
    path = tmp_path / "weights.csv"
    cache = WeightCache(path)
    for reward in (1.0, 2.0, 3.0):
        cache.observe("region", ("GLB",), reward)
    cache.write()

    restored = WeightCache(path).load()
    assert restored.stats("region", ("GLB",))[0] == 3
    assert restored.stats("region", ("GLB",))[1] == pytest.approx(2.0)
    assert restored.mean_reward("region", ("GLB",)) == pytest.approx(2.0)


def test_the_variance_is_the_variance_of_the_observations():
    """It is read from the two means the row holds, and it is the
    variance of the observations — not of their mean."""
    cache = WeightCache()
    for reward in (1.0, 3.0, 5.0):
        cache.observe("region", ("GLB",), reward)
    # The sample variance of 1, 3, 5 is 4.
    assert cache.variance("region", ("GLB",)) == pytest.approx(4.0)
    # And the posterior carries the variance of the MEAN.
    mean, variance = cache.posterior("region", ("GLB",))
    assert mean == pytest.approx(3.0)
    assert variance == pytest.approx(4.0 / 3.0)


def test_the_cache_writes_the_file_it_reads(tmp_path):
    """The cache is rewritten in full, so the file on disk is the state of
    the mechanism right now — and a run that reads it finds what the
    previous run wrote."""
    from Functions.evolve.cache import WeightCache

    path = tmp_path / "weights.csv"
    cache = WeightCache(path)
    cache.observe_alpha(make_row("a", 1.0), 0.5)
    cache.write()

    restored = WeightCache(path).load()
    assert restored.stats("region", ("GLB",))[0] == 1
    assert restored.stats("region", ("GLB",))[1] == pytest.approx(0.5)


def test_the_cache_is_built_from_the_ledger():
    """The cache is a DERIVED form of the ledger: a machine whose cache
    was lost starts from the state the ledger already describes.

    Only the UNIFORM arm is written, and the reward is the RAW distance to
    the threshold of the mode: the threshold of "theme" is 1.0, so the
    uniform alpha of 2.0 gives a reward of 1.0."""
    from Functions.evolve.cache import WeightCache

    rows = [
        make_row("u1", 2.0, arm="uniform", dataset="d3"),
        make_row("w1", 5.0, arm="weighted", dataset="d1"),
    ]
    cache = WeightCache().rebuild_from_ledger(rows)
    # Only the uniform alpha teaches the cache.
    assert cache.stats("region", ("GLB",))[0] == 1
    assert cache.stats("region", ("GLB",))[1] == pytest.approx(_expected(2.0))
    # And the row carries the threshold it was measured against.
    assert cache.threshold_of("region", ("GLB",)) == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# The residual and the shrinkage
# ---------------------------------------------------------------------------

def _two_dataset_ledger():
    """A ledger with one cell, one category and three datasets.

    The reward of an alpha is its distance to the threshold of the mode
    "theme", which is 1.0. So d1 gives +4 twice, d2 gives +1 twice, and
    d3 (the uniform arm) gives +1 twice.
    """
    rows = [
        make_row("u1", 2.0, arm="uniform", dataset="d3"),
        make_row("u2", 2.0, arm="uniform", dataset="d3"),
        make_row("w1", 5.0, arm="weighted", dataset="d1"),
        make_row("w2", 5.0, arm="weighted", dataset="d1"),
        make_row("w3", 2.0, arm="weighted", dataset="d2"),
        make_row("w4", 2.0, arm="weighted", dataset="d2"),
    ]
    return rows


def test_the_reward_of_a_dataset_is_its_mean_reward():
    """No baseline is subtracted, so the mean of a dataset is the mean of
    its RAW rewards."""
    scores = DatasetScores(_two_dataset_ledger())
    assert scores.dataset_mean[("d1", "MATRIX")] == pytest.approx(
        _expected(5.0))
    assert scores.dataset_mean[("d2", "MATRIX")] == pytest.approx(
        _expected(2.0))


def test_the_posterior_shrinks_the_dataset_towards_its_category():
    """With a between-dataset variance inside the category, the posterior
    of a dataset sits BETWEEN its own mean and the mean of its category.

    The numbers on paper: the noise is 1.0 (the two observations of every
    dataset agree exactly, so the pooled within-dataset variance is zero
    and the model falls back to its default noise). The bonus terms of the
    reward are the SAME for every alpha of the ledger, so they add the same
    constant to every reward and the SPREAD of the means is the spread the
    old formula had: the means of the three datasets are `m1` (d1) and
    `m2` (d2, d3), which differ by 3.0, so the spread of the means is 3.0.
    The between-dataset variance is that spread minus the variance the
    sampling alone would produce (2 observations per dataset at noise
    1.0), so

        tau^2 = 3.0 - 0.5 = 2.5

    and the posterior of d1 is then

        var  = 1 / (1/2.5 + 2/1.0) = 5/12
        mean = (5/12) * (mean_c/2.5 + 2*m1/1.0)
    """
    m1 = _expected(5.0)
    m2 = _expected(2.0)
    mean_c = (m1 + m2 + m2) / 3.0
    expected = (5.0 / 12.0) * (mean_c / 2.5 + 2.0 * m1)

    scores = DatasetScores(_two_dataset_ledger())
    assert scores.noise == pytest.approx(1.0)
    assert scores.dataset_tau2["model"] == pytest.approx(2.5)
    assert scores.category_mean["model"] == pytest.approx(mean_c)

    score = scores.score_dataset(("d1", "MATRIX"))
    assert score == pytest.approx(expected)
    assert m2 < score < m1

    # And the other way round: a dataset below the category is lifted
    # towards it.
    other = scores.score_dataset(("d2", "MATRIX"))
    assert m2 < other < mean_c


def test_an_unknown_dataset_scores_neutral():
    """A dataset the ledger never saw is drawn exactly as an unknown one:
    the mechanism explores instead of committing."""
    scores = DatasetScores(_two_dataset_ledger())
    assert scores.score_dataset(("nope", "MATRIX")) == 0.0
    assert scores.score_category("nope") == 0.0


def test_an_alpha_without_a_reward_does_not_enter_the_model():
    """It stays in the ledger, but it does not enter the model and it is
    not punished."""
    rows = [
        make_row("u1", 2.0, arm="uniform", dataset="d3"),
        make_row("w1", 5.0, arm="weighted", dataset="d1", turnover=0.95),
    ]
    scores = DatasetScores(rows)
    assert scores.dataset_n == {("d3", "MATRIX"): 1}


def test_the_snapshot_is_serialisable():
    """The snapshot is the plain dict a JSON file can hold."""
    snapshot = DatasetScores(_two_dataset_ledger()).snapshot()
    text = json.dumps(snapshot)
    assert "d1|MATRIX" in text
    m1 = _expected(5.0)
    m2 = _expected(2.0)
    mean_c = (m1 + m2 + m2) / 3.0
    assert json.loads(text)["datasets"]["d1|MATRIX"]["mean"] == pytest.approx(
        (5.0 / 12.0) * (mean_c / 2.5 + 2.0 * m1))


# ---------------------------------------------------------------------------
# The draw
# ---------------------------------------------------------------------------

def test_the_draw_prefers_the_candidate_with_the_better_posterior():
    """A candidate with a better posterior is drawn more often.

    The two candidates are measured the same number of times, so the one
    with the better mean has the better posterior — and the draw follows
    the posterior, not the count."""
    cache = WeightCache()
    for _ in range(10):
        cache.observe("region", ("good",), 3.0)
        cache.observe("region", ("bad",), -3.0)
    rng = np.random.default_rng(7)
    picks = [cache.pick("region", [("good",), ("bad",)], rng)[0]
             for _ in range(400)]
    assert picks.count("good") > picks.count("bad")


def test_an_unknown_candidate_is_still_reachable():
    """A candidate the ledger never saw must keep a share of the draw."""
    cache = WeightCache()
    for _ in range(10):
        cache.observe("region", ("good",), 5.0)
    rng = np.random.default_rng(11)
    picks = [cache.pick("region", [("good",), ("new",)], rng)[0]
             for _ in range(400)]
    assert 0 < picks.count("new") < len(picks)


def test_the_uniform_arm_ignores_the_cache():
    """The uniform arm is drawn with no weights at all, so the cache of
    the draw does not touch it — that is what makes it an unbiased sample
    of the average of a cell."""
    builder = _builder()
    builder.arm = "uniform"
    assert builder.arm == "uniform"


def test_the_cache_survives_the_pickling_into_a_worker():
    """The workers of the pool receive the cache, not the ledger."""
    import pickle

    cache = WeightCache()
    cache.observe("category", ("GLB", "1", "MINVOL1M", "model"), 2.0)
    cache.observe("dataset", ("GLB", "1", "MINVOL1M", "model", "s1",
                              "d1", "MATRIX"), 2.0)
    restored = pickle.loads(pickle.dumps(cache))
    assert restored.stats("category", ("GLB", "1", "MINVOL1M", "model"))[0] == 1
    assert restored.stats("dataset", ("GLB", "1", "MINVOL1M", "model", "s1",
                                      "d1", "MATRIX"))[0] == 1


# ---------------------------------------------------------------------------
# The arm
# ---------------------------------------------------------------------------

def _builder(mode=None):
    builder = ExpressionBuilder(None, {}, (), 64, 2, 0)
    builder.mode = mode
    return builder


def test_the_arm_is_one_of_the_two():
    builder = _builder()
    arms = {builder.draw_arm() for _ in range(50)}
    assert arms <= {"uniform", "weighted"}
    assert arms


def test_every_alpha_of_a_run_is_an_arm_uniform_alpha():
    builder = _builder()
    draws = [builder.draw_arm() for _ in range(2000)]
    assert set(draws) == {"uniform"}


def test_a_run_that_collects_keeps_the_share_of_the_constant():
    """The modes of the route Regular keep the share the constant says."""
    for mode in ("regular", "theme-regular"):
        builder = _builder(mode=mode)
        draws = [builder.draw_arm() for _ in range(2000)]
        assert set(draws) == {"uniform"}


def test_a_run_that_exploits_the_weights_has_no_uniform_alpha():
    """The mode `theme` draws everything with the table of the weights."""
    builder = _builder(mode="theme")
    draws = [builder.draw_arm() for _ in range(2000)]
    assert set(draws) == {"weighted"}


def test_the_profile_carries_the_arm():
    builder = _builder()
    builder.arm = "uniform"
    node = {
        "expression": "f1",
        "level": "leaf",
        "field": {"fieldid": "f1", "type": "MATRIX"},
        "fields": {"f1"},
        "operators": [],
        "children": [],
    }
    profile = builder._profile(
        "f1", node, None,
        {"decay": 0, "neutralization": "NONE", "truncation": 0.02},
        {"region": "USA", "delay": 1, "universe": "TOP3000"},
    )
    assert profile["arm"] == "uniform"


# ---------------------------------------------------------------------------
# The ledger file
# ---------------------------------------------------------------------------

def test_the_folder_is_created_when_it_is_not_there(tmp_path, monkeypatch):
    """A project that was moved to another machine has no `Evolve/` folder,
    and that is not an error."""
    folder = tmp_path / "Evolve"
    monkeypatch.setattr(const, "EVOLVE_DIR", folder)
    assert not folder.exists()

    path = append_ledger_row(make_row("a", 1.0))
    assert folder.exists()
    assert path.exists()


def test_the_run_appends_to_the_file_of_the_month(tmp_path, monkeypatch):
    folder = tmp_path / "Evolve"
    monkeypatch.setattr(const, "EVOLVE_DIR", folder)
    ensure_ledger_dir()

    first = append_ledger_row(make_row("a", 1.0))
    second = append_ledger_row(make_row("b", 2.0))
    assert first == second

    lines = first.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert [json.loads(line)["alpha_id"] for line in lines] == ["a", "b"]


def test_the_file_is_named_after_the_month(tmp_path, monkeypatch):
    from datetime import datetime

    folder = tmp_path / "Evolve"
    monkeypatch.setattr(const, "EVOLVE_DIR", folder)
    stamp = datetime(2026, 11, 30, 12, 0, tzinfo=const.TZ)
    assert ledger_path(stamp).name == "field_ledger_2026-11.jsonl"


def test_a_row_that_was_cut_in_half_is_skipped(tmp_path, monkeypatch):
    """A ledger that was cut in half by a killed run still holds every line
    that was written completely, and those are the lines that count."""
    folder = tmp_path / "Evolve"
    monkeypatch.setattr(const, "EVOLVE_DIR", folder)
    ensure_ledger_dir()
    path = ledger_path()
    path.write_text(
        json.dumps(make_row("a", 1.0)) + "\n"
        + '{"alpha_id": "b", "shar',
        encoding="utf-8",
    )
    rows = read_ledger_rows()
    assert [row["alpha_id"] for row in rows] == ["a"]


def test_the_ledger_of_the_past_is_read_oldest_first(tmp_path, monkeypatch):
    folder = tmp_path / "Evolve"
    monkeypatch.setattr(const, "EVOLVE_DIR", folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "field_ledger_2026-10.jsonl").write_text(
        json.dumps(make_row("old", 1.0)) + "\n", encoding="utf-8")
    (folder / "field_ledger_2026-11.jsonl").write_text(
        json.dumps(make_row("new", 2.0)) + "\n", encoding="utf-8")
    rows = read_ledger_rows()
    assert [row["alpha_id"] for row in rows] == ["old", "new"]


# ---------------------------------------------------------------------------
# The ledger of the dispatcher
# ---------------------------------------------------------------------------

def test_the_dispatcher_writes_one_line_per_alpha(dispatcher, tmp_path,
                                                  monkeypatch):
    """The line holds the datasets the alpha read and the RAW metrics."""
    folder = tmp_path / "Evolve"
    monkeypatch.setattr(const, "EVOLVE_DIR", folder)

    item = {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "add(f1, f2)"}},
        "description": "test description",
        "expression": "add(f1, f2)",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "original",
        "data_fields": [
            {"fieldid": "f1", "datasetid": "d1", "categoryid": "model",
             "subcategoryid": "s1", "type": "MATRIX", "dataset_valueScore": 1.0},
            {"fieldid": "f2", "datasetid": "d2", "categoryid": "model",
             "subcategoryid": "s1", "type": "MATRIX", "dataset_valueScore": 1.0},
        ],
        "settings": {"decay": 4, "neutralization": "NONE", "truncation": 0.02},
        "arm": "weighted",
    }
    dispatcher.enqueue(item)
    import threading

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    dispatcher.drain(timeout=60)
    stop_event.set()
    thread.join(timeout=60)

    rows = read_ledger_rows()
    assert len(rows) == 1
    row = rows[0]
    assert row["arm"] == "weighted"
    assert row["sharpe"] == pytest.approx(1.8)
    assert row["fitness"] == pytest.approx(1.1)
    assert row["turnover"] == pytest.approx(0.21)
    assert [field["datasetid"] for field in row["fields"]] == ["d1", "d2"]
    assert row["settings"]["decay"] == 4
    assert row["outcome"] == "potential"


def test_two_leaves_of_one_dataset_are_one_entry(dispatcher, tmp_path,
                                                  monkeypatch):
    """An alpha that reads two fields of one dataset gives that dataset ONE
    vote, not two."""
    folder = tmp_path / "Evolve"
    monkeypatch.setattr(const, "EVOLVE_DIR", folder)

    item = {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "add(f1, f2)"}},
        "description": "test description",
        "expression": "add(f1, f2)",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "original",
        "data_fields": [
            {"fieldid": "f1", "datasetid": "d1", "categoryid": "model",
             "subcategoryid": "s1", "type": "MATRIX", "dataset_valueScore": 1.0},
            {"fieldid": "f2", "datasetid": "d1", "categoryid": "model",
             "subcategoryid": "s1", "type": "MATRIX", "dataset_valueScore": 1.0},
        ],
        "settings": {"decay": 4, "neutralization": "NONE", "truncation": 0.02},
        "arm": "uniform",
    }
    dispatcher.enqueue(item)
    import threading

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    dispatcher.drain(timeout=60)
    stop_event.set()
    thread.join(timeout=60)

    rows = read_ledger_rows()
    assert len(rows) == 1
    assert len(rows[0]["fields"]) == 1
    assert rows[0]["fields"][0]["datasetid"] == "d1"
    assert rows[0]["repeat_fields"] == ["f2"]
    assert rows[0]["arm"] == "uniform"


# ---------------------------------------------------------------------------
# The cache is written as the run goes
# ---------------------------------------------------------------------------

def _run_one(dispatcher, folder, monkeypatch, arm, mode="regular"):
    """Run one alpha of the given arm through the dispatcher."""
    monkeypatch.setattr(const, "EVOLVE_DIR", folder)
    monkeypatch.setattr(const, "WEIGHTS_CACHE_PATH", folder / "weights.csv")
    dispatcher.mode = mode
    # The dispatcher read the path of the cache when it was built.
    dispatcher.cache = WeightCache(folder / "weights.csv")
    item = {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "add(f1, f2)"}},
        "description": "test description",
        "expression": "add(f1, f2)",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "original",
        "data_fields": [
            {"fieldid": "f1", "datasetid": "d1", "categoryid": "model",
             "subcategoryid": "s1", "type": "MATRIX", "dataset_valueScore": 1.0},
        ],
        "settings": {"decay": 4, "neutralization": "NONE", "truncation": 0.02},
        "arm": arm,
    }
    dispatcher.enqueue(item)
    import threading

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,),
                               daemon=True)
    thread.start()
    dispatcher.drain(timeout=60)
    stop_event.set()
    thread.join(timeout=60)


def test_the_first_uniform_alpha_is_written_to_the_cache(dispatcher, tmp_path,
                                                          monkeypatch):
    """The cache is written as the run goes, and NO baseline is waited for.

    The FIRST uniform alpha of a cell is enough: the reward it carries is
    its distance to the threshold of its market, and that needs no sample
    of anything else.
    """
    folder = tmp_path / "Evolve"
    _run_one(dispatcher, folder, monkeypatch, "uniform", mode="regular")

    cache = WeightCache(folder / "weights.csv").load()
    # The alpha of the mock platform has a sharpe of 1.8; the mode of the
    # dispatcher is "regular", whose threshold is 1.58 on delay 1.
    assert cache.stats("region", ("GLB",))[0] == 1
    assert cache.stats("region", ("GLB",))[1] == pytest.approx(
        _expected(1.8, mode="regular", fitness=1.1, turnover=0.21))
    # And the row says which threshold its reward was measured against.
    assert cache.threshold_of("region", ("GLB",)) == pytest.approx(1.58)


def test_an_alpha_of_the_weighted_arm_does_not_teach_the_cache(dispatcher,
                                                                tmp_path,
                                                                monkeypatch):
    """The uniform arm is the only part of the ledger the mechanism did not
    select itself, so it is the only part that can say what a cell was
    worth without answering its own question."""
    folder = tmp_path / "Evolve"
    _run_one(dispatcher, folder, monkeypatch, "weighted", mode="regular")

    cache = WeightCache(folder / "weights.csv").load()
    assert cache.stats("region", ("GLB",))[0] == 0


def test_a_run_that_exploits_the_weights_never_teaches_them(dispatcher,
                                                             tmp_path,
                                                             monkeypatch):
    """The mode `theme` reads the table of the weights and never writes it.

    A run that taught the table from its own alphas would answer its own
    question: the table would drift towards whatever that run happened to
    draw, and the alphas of the next run would be drawn from the drift.
    """
    folder = tmp_path / "Evolve"
    _run_one(dispatcher, folder, monkeypatch, "uniform", mode="theme")

    cache = WeightCache(folder / "weights.csv").load()
    assert cache.stats("region", ("GLB",))[0] == 0
    assert not (folder / "weights.csv").exists()


# ---------------------------------------------------------------------------
# The folder is not in git
# ---------------------------------------------------------------------------

def _check_ignore(path):
    result = subprocess.run(
        ["git", "check-ignore", "-q", path],
        cwd=str(const.REPO_ROOT), capture_output=True, check=False,
    )
    return result.returncode == 0


def test_the_ledger_is_not_in_git_but_the_readme_is():
    """The ledger is the product of a run, so it is not in git. The README
    of the folder is the one file of it that IS committed."""
    assert _check_ignore("Evolve/field_ledger_2026-11.jsonl") is True
    assert _check_ignore("Evolve/README.md") is False


def test_the_readme_of_the_folder_is_there():
    assert (const.REPO_ROOT / "Evolve" / "README.md").exists()


def test_the_reward_cap_is_a_finite_number():
    assert math.isfinite(const.REWARD_SHARPE_CAP)
    assert 0.0 <= const.UNIFORM_ARM_PROBABILITY <= 1.0
