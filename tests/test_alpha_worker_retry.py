"""The worker redraws an alpha that cannot fit the operator limit of its mode.

A draw can overshoot the budget by chance: the join cost of a draw is random,
so one draw of the same field count may fit and the next may not. That is not a
fact about the configuration, so the alpha is redrawn instead of ending the
run. The retry is bounded: an impossible combination is skipped after
`AlphaWorker.MAX_OPERATOR_RETRIES` draws.
"""

import pytest

from Functions.generation.alpha_worker import AlphaWorker


class _Expressions:
    PLATFORM_OPERATOR_LIMIT = 64

    def __init__(self, profiles, operator_limit=8, skip_reason=None, mode=None):
        self._profiles = list(profiles)
        self.operator_limit = operator_limit
        self._skip_reason = skip_reason
        self.mode = mode
        self.draws = 0

    def draw_arm(self):
        return "uniform"

    def draw_fields(self, n):
        self.draws += 1
        if self._skip_reason is not None:
            return [], [], {}, None
        return ["MATRIX"], ["a"], {"region": "USA", "delay": 1, "universe": "TOP3000"}, None

    def skip_reason(self, scope):
        return self._skip_reason

    def build(self, *args, **kwargs):
        outcome = self._profiles.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture(autouse=True)
def _worker_state(monkeypatch):
    def set_state(expressions, llm=None):
        worker = AlphaWorker(expressions, operators=None)
        worker.llm = llm
        monkeypatch.setattr(AlphaWorker, "state", worker)

    return set_state


def _profile(effective):
    return {"expression": "add(a, b)", "operator_count": effective,
            "operator_count_effective": effective}


def test_an_over_limit_draw_is_redrawn(_worker_state):
    expressions = _Expressions([_profile(9), _profile(6)])
    _worker_state(expressions)

    n, profile, skip = AlphaWorker.generate(2)

    assert skip is None
    assert profile is not None
    assert profile["operator_count_effective"] == 6
    assert expressions.draws == 2


def test_a_builder_budget_error_is_redrawn(_worker_state):
    expressions = _Expressions([
        ValueError("2 fields need up to 20 operators, over OPERATOR_LIMIT = 8"),
        _profile(7),
    ])
    _worker_state(expressions)

    n, profile, skip = AlphaWorker.generate(2)

    assert skip is None
    assert profile is not None
    assert profile["operator_count_effective"] == 7
    assert expressions.draws == 2


def test_another_builder_error_propagates(_worker_state):
    expressions = _Expressions([ValueError("the scope holds no model field")])
    _worker_state(expressions)

    with pytest.raises(ValueError, match="holds no model field"):
        AlphaWorker.generate(2)


def test_the_retry_is_bounded(_worker_state):
    over = AlphaWorker.MAX_OPERATOR_RETRIES
    expressions = _Expressions([_profile(99) for _ in range(over)])
    _worker_state(expressions)

    n, profile, skip = AlphaWorker.generate(2)

    assert profile is None
    assert skip is not None
    assert "operator_limit_retry_exhausted" in skip
    assert expressions.draws == over


def test_a_scope_with_no_field_is_still_a_skip(_worker_state):
    expressions = _Expressions([], skip_reason="no_fields_in_scope (USA_1_TOP3000)")
    _worker_state(expressions)

    n, profile, skip = AlphaWorker.generate(2)

    assert profile is None
    assert skip is not None
    assert skip.startswith("no_fields_in_scope")
    assert expressions.draws == 1


def test_theme_regular_needs_more_than_eight_operators(_worker_state):
    """The band of `theme-regular` is 9 <= operators <= OPERATOR_LIMIT."""
    expressions = _Expressions(
        [_profile(8), _profile(14)], operator_limit=14, mode="theme-regular",
    )
    _worker_state(expressions)

    n, profile, skip = AlphaWorker.generate(3)

    assert skip is None
    assert profile is not None
    assert profile["operator_count_effective"] == 14
    assert expressions.draws == 2


def test_theme_regular_is_bounded_by_the_operator_limit(_worker_state):
    expressions = _Expressions(
        [_profile(15), _profile(12)], operator_limit=14, mode="theme-regular",
    )
    _worker_state(expressions)

    n, profile, skip = AlphaWorker.generate(3)

    assert skip is None
    assert profile is not None
    assert profile["operator_count_effective"] == 12


def test_theme_regular_exhausts_the_retry_when_it_never_fits(_worker_state):
    over = AlphaWorker.MAX_OPERATOR_RETRIES
    expressions = _Expressions(
        [_profile(8) for _ in range(over)], operator_limit=14,
        mode="theme-regular",
    )
    _worker_state(expressions)

    n, profile, skip = AlphaWorker.generate(3)

    assert profile is None
    assert skip is not None
    assert "operator_limit_retry_exhausted (9 < operators <= 14)" in skip
