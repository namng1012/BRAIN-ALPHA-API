"""The contract of the two samplers of `Functions/utils/random.py`.

The contract has two halves that are easy to mix up:

- "uniform" is flat over the VALUES of the range.
- "balanced" is flat over the BUCKETS of the range, and the buckets are
  uneven in width — they are the quintiles of a 252-trading-day year, so
  they cover 2.0 / 6.7 / 17.5 / 23.8 / 50.0 % of the range.

A balanced draw therefore over-weights the low end of the range. That is
the intended behaviour, and these tests pin it down: the buckets carry
equal mass, and the low end of a range carries more mass than its width
would give it.
"""

import numpy as np
import pytest

from Functions.utils.random import FloatSampler, IntegerSampler


def test_buckets_cover_the_range_without_gaps():
    """The buckets tile the range: they start at the low end and end at the high."""
    buckets = IntegerSampler.buckets(1, 252)

    assert buckets[0][0] == 1
    assert buckets[-1][1] == 252
    for left, right in zip(buckets, buckets[1:], strict=False):
        assert right[0] == left[1] + 1


def test_integer_buckets_are_the_quintiles_of_a_trading_year():
    """The cuts are the quintiles of a 252-day year, whatever the range size."""
    assert IntegerSampler.buckets(1, 252) == [(1, 5), (6, 22), (23, 66), (67, 126), (127, 252)]
    # A smaller range keeps the same proportions.
    small = IntegerSampler.buckets(1, 100)
    assert small[0] == (1, 2) and small[-1][1] == 100


def test_float_buckets_tile_the_range():
    """The float buckets tile the range the same way the integer ones do."""
    buckets = FloatSampler.buckets(0.01, 0.04)

    assert buckets[0][0] == pytest.approx(0.01)
    assert buckets[-1][1] == pytest.approx(0.04)
    for left, right in zip(buckets, buckets[1:], strict=False):
        assert right[0] == pytest.approx(left[1])


def test_balanced_gives_every_bucket_the_same_mass():
    """The balance is over the buckets: each carries a fifth of the draws."""
    draws = np.array([
        IntegerSampler.sample((1, 252), None, 1, distribution="balanced")
        for _ in range(20000)
    ])
    buckets = IntegerSampler.buckets(1, 252)

    for low, high in buckets:
        share = np.mean((draws >= low) & (draws <= high))
        assert share == pytest.approx(0.2, abs=0.02)


def test_balanced_over_weights_the_low_end_of_the_range():
    """The buckets are uneven, so a balanced draw leans towards the low end.

    This is the difference between "balanced" and "uniform", and it is the
    reason a call site has to choose deliberately: over a 252-day window,
    the balanced draw puts 20 % of its mass in the first five days where
    the uniform draw puts 2 %.
    """
    draws = np.array([
        IntegerSampler.sample((1, 252), None, 1, distribution="balanced")
        for _ in range(20000)
    ])

    assert np.mean(draws <= 5) == pytest.approx(0.2, abs=0.02)


def test_uniform_is_flat_over_the_values():
    """The uniform draw gives every value of the range the same probability."""
    draws = np.array([
        IntegerSampler.sample((1, 252), None, 1, distribution="uniform")
        for _ in range(20000)
    ])

    assert np.mean(draws <= 5) == pytest.approx(5 / 252, abs=0.01)


def test_float_balanced_leans_low_on_a_narrow_band():
    """A narrow band collapses towards its low end under a balanced draw."""
    draws = np.array([
        FloatSampler.sample((0.01, 0.02), None, 3, distribution="balanced")
        for _ in range(20000)
    ])

    # The first bucket of the band covers 2 % of its width but carries 20 %
    # of the draws.
    assert np.mean(draws <= 0.0102) == pytest.approx(0.2, abs=0.03)


def test_float_uniform_is_flat_over_a_narrow_band():
    """The uniform draw of the same band does not lean."""
    draws = np.array([
        FloatSampler.sample((0.01, 0.02), None, 3, distribution="uniform")
        for _ in range(20000)
    ])

    assert np.mean(draws <= 0.0102) == pytest.approx(0.02, abs=0.01)


def test_the_same_seed_and_stream_replay_the_same_value():
    """The replay guarantee: a seed and a stream fix the draw."""
    assert IntegerSampler.sample((1, 252), 4242, 7) == IntegerSampler.sample((1, 252), 4242, 7)
    assert FloatSampler.sample((0.01, 0.04), 4242, 7) == FloatSampler.sample((0.01, 0.04), 4242, 7)


def test_two_streams_of_one_seed_are_independent():
    """Two streams of one seed do not draw the same value."""
    draws = {IntegerSampler.sample((1, 252), 4242, stream) for stream in range(2, 20)}

    assert len(draws) > 1


def test_a_fresh_draw_without_a_seed_is_not_anchored():
    """`seed=None` gives every call its own entropy.

    A collision is possible (50 draws over 1000 values), so the test asks
    for a spread rather than for uniqueness.
    """
    draws = [IntegerSampler.sample((0, 999), None, 1) for _ in range(50)]

    assert len(set(draws)) > 40


# -- the range of a float draw is INCLUSIVE ------------------------------------

def test_a_rounded_float_stays_inside_its_range():
    """The rounding cannot push the value out of the range.

    The draw is rounded AFTER it is made, and the rounding is a step of
    its own: a range whose bounds carry more decimals than the rounding
    keeps (1.65625 → 1.6562) would otherwise return a value BELOW the
    lower bound of an inclusive range.
    """
    for value_range in [(1.65625, 1.65625), (0.00005, 0.00015),
                        (2.00005, 2.00015), (0.123456, 0.123457)]:
        low, high = value_range
        for seed in range(20):
            for distribution in ("uniform", "balanced"):
                value = FloatSampler.sample(value_range, seed, 3,
                                            distribution=distribution)
                assert low <= value <= high, (
                    f"{value} is outside {value_range} "
                    f"({distribution}, seed {seed})")


def test_the_float_draws_do_not_change():
    """The values of the real ranges are the SAME as before the clamp.

    Every range the pipeline uses is aligned on two decimals, so the
    rounding never pushed a value out of it — and the clamp must not
    change a single one of them.
    """
    ranges = [(0.01, 0.02), (1.0, 2.0), (0.0, 1.0), (0.0, 0.7),
              (0.3, 1.0), (0.0, 0.1), (0.0, 0.8), (0.2, 1.0), (0.02, 0.15)]
    for value_range in ranges:
        for seed in (4242, 7, 999, 123456):
            for stream in range(6):
                for distribution in ("uniform", "balanced"):
                    assert FloatSampler.sample(
                        value_range, seed, stream,
                        distribution=distribution) == _expected(
                            value_range, seed, stream, distribution)


def _expected(value_range, seed, stream, distribution):
    """What the sampler returned before the clamp was added.

    The draw is the same, and the rounding is the same — the clamp only
    bites when the rounding leaves the range, which never happens for
    these ranges.
    """
    min_value, max_value = value_range
    rng = np.random.default_rng([seed, stream])
    if distribution == "uniform":
        value = float(rng.uniform(min_value, max_value))
    else:
        buckets = FloatSampler.buckets(min_value, max_value)
        bucket = buckets[int(rng.integers(0, len(buckets)))]
        value = float(rng.uniform(bucket[0], bucket[1]))
    return round(value, FloatSampler.DECIMALS)
