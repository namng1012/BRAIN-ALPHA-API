"""Phase 1 operator diversity: subfamily labels, signature anti-repeat, shared horizon."""

from Functions.generation.expression_builder import ExpressionBuilder
from Functions.generation.operator_builders import MatrixBinary, MatrixUnary

EXPECTED_SUBFAMILIES = {
    "SHAPE": ("abs", "log", "sqrt", "sign", "reverse", "inverse"),
    "RANK_MAP": (
        "rank", "zscore", "scale", "normalize", "quantile", "ts_quantile",
        "ts_scale", "kth_element",
    ),
    "CLIP": ("tail", "winsorize", "pasteurize", "hump"),
    "CHANGE": (
        "last_diff_value", "ts_delta", "ts_returns", "ts_av_diff", "ts_max_diff",
    ),
    "TIMING": ("ts_arg_max", "ts_arg_min"),
    "SMOOTH": ("ts_mean", "ts_sum", "ts_decay_linear", "ts_backfill", "ts_product"),
    "POSITION": ("ts_rank", "ts_delay", "ts_count_nans", "days_from_last_change"),
    "MEANREV": ("ts_ir", "ts_zscore"),
    "DISPERSION": ("ts_kurtosis", "ts_std_dev"),
    "TURNOVER": ("ts_target_tvr_decay", "ts_target_tvr_hump"),
}

SUBFAMILY_PARENT = {
    "SHAPE": "CROSS_SECTIONAL",
    "RANK_MAP": "CROSS_SECTIONAL",
    "CLIP": "CROSS_SECTIONAL",
    "CHANGE": "MOMENTUM",
    "TIMING": "MOMENTUM",
    "SMOOTH": "LEVEL_SMOOTH",
    "POSITION": "LEVEL_SMOOTH",
    "MEANREV": "MEAN_REVERSION",
    "DISPERSION": "VOLATILITY",
    "TURNOVER": "VOLATILITY",
}


def _builder():
    return ExpressionBuilder(None, {}, (), 64, 2, 0)


# -- 1.1 Subfamily labels ---------------------------------------------------


def test_subfamily_table_is_the_frozen_one():
    assert ExpressionBuilder.UNARY_SUBFAMILIES == EXPECTED_SUBFAMILIES


def test_every_family_operator_except_trade_when_has_its_one_subfamily():
    seen = {}
    for subfamily, operators in ExpressionBuilder.UNARY_SUBFAMILIES.items():
        for name in operators:
            assert name not in seen
            seen[name] = subfamily
            assert name in ExpressionBuilder.UNARY_FAMILIES[SUBFAMILY_PARENT[subfamily]]
    for operators in ExpressionBuilder.UNARY_FAMILIES.values():
        for name in operators:
            if name == "trade_when":
                assert name not in seen
            else:
                assert ExpressionBuilder.UNARY_SUBFAMILY_OF[name] == seen[name]


# -- 1.2 Signature and anti-repeat ------------------------------------------


def test_signature_uses_subfamily_and_the_horizon_bucket():
    _, profile = MatrixUnary.get("ts_mean", "x", d=10)
    signature = ExpressionBuilder._signature_of(profile)
    assert signature is not None
    subfamily, bucket = signature
    assert subfamily == "SMOOTH"
    assert bucket == next(
        i
        for i, (lo, hi) in enumerate(ExpressionBuilder.HORIZON_BUCKETS)
        if lo <= 10 <= hi
    )


def test_signature_reads_the_lookback_key_of_ts_backfill():
    _, profile = MatrixUnary.get("ts_backfill", "x", d=10)
    assert profile["config"]["lookback"] == 10
    signature = ExpressionBuilder._signature_of(profile)
    assert signature is not None
    subfamily, bucket = signature
    assert subfamily == "SMOOTH"
    assert bucket == next(
        i
        for i, (lo, hi) in enumerate(ExpressionBuilder.HORIZON_BUCKETS)
        if lo <= 10 <= hi
    )


def test_signature_falls_back_to_the_name_without_a_subfamily():
    _, profile = MatrixUnary.get("trade_when", "x")
    signature = ExpressionBuilder._signature_of(profile)
    assert signature is not None
    name, bucket = signature
    assert name == "trade_when"
    assert bucket is None


def test_signature_is_none_outside_matrix_unary():
    _, profile = MatrixBinary.get("add", "x", "y")
    assert ExpressionBuilder._signature_of(profile) is None


def test_a_used_signature_is_not_repeated_while_another_operator_is_fresh():
    builder = _builder()
    builder._used_signatures = {("SMOOTH", bucket) for bucket in range(5)}
    result = builder._wrap("x", ["ts_mean", "ts_rank"], [], 64)
    assert result is not None
    _, operator = result
    assert operator["name"] == "ts_rank"
    assert ExpressionBuilder._signature_of(operator) in builder._used_signatures


def test_the_used_signature_fallback_returns_the_only_operator_available():
    builder = _builder()
    builder._used_signatures = {("SMOOTH", bucket) for bucket in range(5)}
    result = builder._wrap("x", ["ts_mean"], [], 64)
    assert result is not None
    wrapped, operator = result
    assert operator["name"] == "ts_mean"
    assert wrapped.startswith("ts_mean(")


# -- 1.3 Shared horizon -------------------------------------------------------


def test_get_forwards_an_explicit_window_instead_of_drawing():
    expression, profile = MatrixUnary.get("ts_mean", "x", d=10)
    assert profile["config"]["d"] == 10
    assert expression == "ts_mean(x, 10)"


def test_every_windowed_wrapper_of_one_leaf_shares_one_horizon_bucket():
    builder = _builder()
    for _ in range(50):
        leaf = builder._leaf(
            "some_field", "MATRIX", 3, 64, ExpressionBuilder.UNARY_POOL, []
        )
        windowed = [op for op in leaf["operators"] if "d" in op["config"]]
        if len(windowed) < 2:
            continue
        buckets = set()
        for op in windowed:
            signature = ExpressionBuilder._signature_of(op)
            assert signature is not None
            buckets.add(signature[1])
        assert len(buckets) == 1
        return
    raise AssertionError("no leaf with two windowed wrappers in 50 draws")


# -- Phase 2 prerequisites: MatrixBinary.get forward + ratio ------------------


def test_binary_get_forwards_explicit_ts_corr_arguments():
    expression, profile = MatrixBinary.get("ts_corr", "x", "y", d=20, seed=7)
    assert profile["config"]["d"] == 20
    assert expression == "ts_corr(x, y, 20)"


def test_binary_get_forwards_explicit_ts_regression_arguments():
    expression, profile = MatrixBinary.get(
        "ts_regression", "x", "y", d=20, lag=0, rettype=1, seed=7
    )
    assert profile["config"] == {"d": 20, "lag": 0, "rettype": 1}
    assert expression == "ts_regression(x, y, 20, lag=0, rettype=1)"


def test_binary_get_without_arguments_still_draws_the_same_schema():
    for name in ("ts_corr", "ts_covariance", "ts_regression", "add", "divide", "ratio"):
        _, profile = MatrixBinary.get(name, "x", "y")
        assert profile["name"] == name
        assert profile["category"] == "MATRIX_BINARY"


def test_ratio_is_true_division_and_replays():
    expression, profile = MatrixBinary.get("ratio", "x", "y")
    assert expression == "x / (y + 0.0001)"
    replayed, replayed_profile = MatrixBinary.replicate(profile, "x", "y")
    assert replayed == expression
    assert replayed_profile == profile


def test_divide_semantics_are_unchanged():
    expression, profile = MatrixBinary.get("divide", "x", "y")
    assert expression == "divide(x, y + x + 0.0001)"
    replayed, _ = MatrixBinary.replicate(profile, "x", "y")
    assert replayed == expression
