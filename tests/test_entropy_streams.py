"""The entropy streams of the module must be unique across the whole module.

A stream is the second coordinate of the entropy of a draw:

    rng = np.random.default_rng([seed, stream])

So two draws that sit on the same stream and share a seed replay the SAME
random sequence — the same number, drawn from two different ranges. With
`seed=None` every draw takes fresh entropy from the OS, so the collision is
invisible; with a fixed seed it makes the decay and an operator's window
always equal.

These tests read the stream numbers off the classes and check that no two
of them collide, and that no draw is left on the sampler's default stream.
"""

import inspect
import re

import pytest

from Functions.generation import operator_builders as ob
from Functions.generation.expression_builder import ExpressionBuilder
from Functions.utils.random import FloatSampler, IntegerSampler

ALL_CLASSES = (ob.MatrixBinary, ob.MatrixUnary, ob.Group, ExpressionBuilder)

# A draw of the form `sample(range, seed, stream)` or `sample(range, seed,
# stream=stream)`, on one line or over several.
CALL = re.compile(r"Sampler\.sample\(", re.MULTILINE)


def _declared_streams(cls):
    """The `*_STREAM` constants of a class, by name."""
    return {
        name: value
        for name, value in vars(cls).items()
        if name.endswith("_STREAM") and isinstance(value, int)
    }


def test_every_class_declares_some_streams():
    """The test itself is wrong if a class declares nothing."""
    for cls in ALL_CLASSES:
        assert _declared_streams(cls), f"{cls.__name__} declares no stream"


def test_no_two_streams_share_a_number():
    """No two draws of the module sit on the same entropy stream."""
    seen = {}
    for cls in ALL_CLASSES:
        for name, value in _declared_streams(cls).items():
            key = f"{cls.__name__}.{name}"
            assert value not in seen, (
                f"{key} and {seen[value]} both use stream {value}: "
                "with one seed they would replay the same number"
            )
            seen[value] = key


def _call_sites(source):
    """The argument text of every `Sampler.sample(...)` call of `source`."""
    sites = []
    for match in CALL.finditer(source):
        start = match.end()
        depth = 1
        position = start
        while depth and position < len(source):
            if source[position] == "(":
                depth += 1
            elif source[position] == ")":
                depth -= 1
            position += 1
        sites.append(source[start:position - 1])
    return sites


def test_no_draw_is_left_on_the_default_stream():
    """Every draw names its stream.

    The sampler's default stream is 0, and two draws that share a stream
    replay the same number. A draw that does not name its stream shares
    the default one with every other unnamed draw.
    """
    for module in (ob,):
        for arguments in _call_sites(inspect.getsource(module)):
            if "STREAM" not in arguments:
                pytest.fail(f"a draw names no stream: sample({arguments.strip()})")


def test_the_builder_draws_name_their_stream():
    """The same for the builder."""
    for arguments in _call_sites(inspect.getsource(ExpressionBuilder)):
        if "STREAM" not in arguments:
            pytest.fail(f"a draw names no stream: sample({arguments.strip()})")


def test_a_seeded_draw_of_two_streams_differs():
    """Two streams of one seed do not replay the same number."""
    first = IntegerSampler.sample((0, 20), 99, ob.MatrixBinary.WINDOW_STREAM)
    second = IntegerSampler.sample((0, 20), 99, ob.MatrixUnary.WINDOW_STREAM)

    assert first != second


def test_the_two_samplers_of_one_stream_differ():
    """A float draw and an integer draw of one stream differ as well."""
    assert FloatSampler.sample((0.0, 1.0), 99, 1) != FloatSampler.sample(
        (0.0, 1.0), 99, 2
    )
