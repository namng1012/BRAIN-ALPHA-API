"""Pattern recipes: named FASTEXPR shapes built from the existing operator builders.

A recipe renders a node of the same shape `_leaf` and `_join_round` produce, so
`_walk`, `_tree_profile`, `_replay` and `ExpressionBuilder.replicate` need no
change. Three classes by matrix input count: `UnaryRecipe` (one matrix),
`BinaryRecipe` (two matrices) and `GroupRecipe` (one matrix plus a GROUP field).
VECTOR is absent: `vec_*` returns a scalar, so it must be reduced to a matrix
before any recipe applies.

Only builder calls are used.
"""

import re

from Functions.generation.operator_builders import Group, MatrixBinary, MatrixUnary, Variadic, Vector
from Functions.utils.random import IntegerSampler

D = (3, 252)
D_FAST = (3, 40)
D_LONG = (60, 252)
D_SLOW = (20, 120)
K = (1, 2)
STREAM = 97


def _horizon(stream_offset=0):
    return IntegerSampler.sample(D, None, STREAM + stream_offset, distribution="balanced")


def _pair_horizons(stream_offset=0):
    fast = IntegerSampler.sample(D_FAST, None, STREAM + stream_offset)
    long = IntegerSampler.sample((fast + 1, D_LONG[1]), None, STREAM + stream_offset + 1)
    return fast, long


def _leaf(field_id, field_type, vector_name="vec_avg"):
    if isinstance(field_id, tuple):
        # A binary recipe can take the full expression of an operand node
        # instead of a raw field id: `(expression, fields)`. The leaf renders
        # that expression verbatim on replay and carries the real field set.
        expression, fields = field_id
        return {
            "expression": expression,
            "level": "leaf",
            "field": {"fieldid": expression, "type": "EXPR"},
            "fields": set(fields),
            "operators": [],
            "children": [],
        }
    if field_type == "VECTOR":
        expression, operator = Vector.get(vector_name, field_id)
        return {
            "expression": expression,
            "level": "leaf",
            "field": {"fieldid": field_id, "type": field_type},
            "fields": {field_id},
            "operators": [operator],
            "children": [],
        }
    return {
        "expression": field_id,
        "level": "leaf",
        "field": {"fieldid": field_id, "type": field_type},
        "fields": {field_id},
        "operators": [],
        "children": [],
    }


def _rank(node, rate=None):
    """Wrap `node` in one `rank` call with an explicit rate."""
    expression, operator = MatrixUnary.rank(node["expression"], rate=rate)
    return _appended(node, expression, operator)


def _u(node, name, d=None, **kwargs):
    if d is not None and "d" not in kwargs:
        kwargs["d"] = d
    expression, operator = MatrixUnary.get(name, node["expression"], **kwargs)
    return _appended(node, expression, operator)


def _appended(node, expression, operator):
    """Append one unary/group call over `node` as a single-operator node.

    `_replay` applies a node's operators to its first child (or field), so each
    call in a chain becomes one wrapper node with that single operator. A node
    with two or more children is a join and must stay a `join`; a single-child
    wrapper becomes a `post` node so _replay replays its child before applying
    the operator.
    """
    if len(node["children"]) >= 2:
        return {
            "expression": expression,
            "level": "join",
            "fields": set(node["fields"]),
            "operators": [operator],
            "children": [node],
        }
    if node["operators"] or node["children"] or node["level"] in ("join", "post", "rank"):
        return {
            "expression": expression,
            "level": "post",
            "fields": set(node["fields"]),
            "operators": [operator],
            "children": [node],
        }
    return {
        "expression": expression,
        "level": "leaf",
        "field": node.get("field"),
        "fields": set(node["fields"]),
        "operators": [*node["operators"], operator],
        "children": [],
    }


def _g(builder, node, name, **kwargs):
    expression, operator = Group.get(name, node["expression"], builder.group_id, mode=1, **kwargs)
    return _appended(node, expression, operator)


def _rank_wrap(node):
    """A scale fix: `rank` with no rate argument, rendered back verbatim."""
    return {
        "expression": f"rank({node['expression']})",
        "level": "leaf",
        "field": {"fieldid": f"rank({node['expression']})", "type": "EXPR"},
        "fields": set(node["fields"]),
        "operators": [],
        "children": [],
    }


def _join_operands(builder, left, right, name, rank_wrap):
    if rank_wrap and name in builder.SCALE_SENSITIVE:
        left = _rank_wrap(left)
        right = _rank_wrap(right)
    return left, right


def _b(builder, left, right, name, *, d=None, rank_wrap=False, **kwargs):
    left, right = _join_operands(builder, left, right, name, rank_wrap)
    if name in ("ts_corr", "ts_covariance", "ts_regression"):
        kwargs.setdefault("d", d)
    expression, operator = MatrixBinary.get(name, left["expression"], right["expression"], **kwargs)
    return {
        "expression": expression,
        "level": "join",
        "fields": left["fields"] | right["fields"],
        "operators": [operator],
        "children": [left, right],
    }


def _v(builder, name, operands):
    if name in builder.SCALE_SENSITIVE:
        operands = [_rank_wrap(operand) for operand in operands]
    expression, operator = Variadic.get(name, [operand["expression"] for operand in operands])
    fields = set()
    for operand in operands:
        fields |= operand["fields"]
    return {
        "expression": expression,
        "level": "join",
        "fields": fields,
        "operators": [operator],
        "children": operands,
    }


def _const(value):
    """A numeric literal: `_replay` reads its expression from `field["fieldid"]`."""
    return {
        "expression": str(value),
        "level": "leaf",
        "field": {"fieldid": str(value), "type": "LITERAL"},
        "fields": set(),
        "operators": [],
        "children": [],
    }


def _if_else_0(left, right, dx, dy):
    """Conditional selection of `left` over `right` with pinned ts_rank windows."""
    expression, operator = MatrixBinary.if_else(
        left["expression"], right["expression"], s1=1, s2=1, dx=dx, dy=dy, mode=0
    )
    return {
        "expression": expression,
        "level": "join",
        "fields": left["fields"] | right["fields"],
        "operators": [operator],
        "children": [left, right],
    }


class Recipe:
    """Base for the recipe families; each family collects its own `ALL` tuple."""

    ALL: tuple = ()

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        cls.ALL = tuple(fn.__func__ for fn in vars(cls).values() if isinstance(fn, staticmethod))


class UnaryRecipe(Recipe):
    """One matrix input (`f`), one matrix output."""


    @staticmethod
    def signed_efficiency(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        delta = _u(a, "ts_delta", d=1)
        path = _u(_u(delta, "abs"), "ts_sum", d=d)
        return _b(b, delta, path, "ratio")


    @staticmethod
    def fast_slow_level(b, f, g, d=None, **kwargs):
        fast, long = _pair_horizons()
        return _b(b, _u(_leaf(f, "MATRIX"), "ts_mean", d=fast),
                  _u(_leaf(f, "MATRIX"), "ts_mean", d=long), "subtract")


    @staticmethod
    def decay_momentum(b, f, g, d=None, **kwargs):
        return _u(_u(_leaf(f, "MATRIX"), "ts_delta", d=1), "ts_decay_linear", d=d)


    @staticmethod
    def acceleration(b, f, g, d=None, **kwargs):
        fast, slow = _pair_horizons()
        return _u(_u(_leaf(f, "MATRIX"), "ts_delta", d=fast), "ts_delta", d=slow)


    @staticmethod
    def momentum_position(b, f, g, d=None, **kwargs):
        fast, slow = _pair_horizons()
        return _u(_u(_leaf(f, "MATRIX"), "ts_returns", d=fast), "ts_rank", d=slow)


    @staticmethod
    def deviation_from_decay_mean(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        return _b(b, a, _u(a, "ts_decay_linear", d=d), "subtract")


    @staticmethod
    def point_deviation(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        k = IntegerSampler.sample(K, None, STREAM + 2)
        k_node = {"expression": "", "level": "join", "fields": set(a["fields"]), "operators": [], "children": [a]}
        expr, op = MatrixUnary.kth_element(a["expression"], d=d, k=k)
        k_node["expression"] = expr
        k_node["operators"] = [op]
        return _b(b, a, k_node, "subtract")


    @staticmethod
    def sign_breadth(b, f, g, d=None, **kwargs):
        return _u(_u(_u(_leaf(f, "MATRIX"), "ts_delta", d=1), "sign"), "ts_sum", d=d)


    @staticmethod
    def horizon_spread(b, f, g, d=None, **kwargs):
        fast, slow = _pair_horizons()
        return _b(b, _u(_leaf(f, "MATRIX"), "ts_returns", d=fast),
                  _u(_leaf(f, "MATRIX"), "ts_returns", d=slow), "subtract")


    @staticmethod
    def realised_vol(b, f, g, d=None, **kwargs):
        return _u(_u(_leaf(f, "MATRIX"), "ts_returns", d=1), "ts_std_dev", d=d)


    @staticmethod
    def vol_expansion(b, f, g, d=None, **kwargs):
        fast, slow = _pair_horizons()
        return _b(b, _u(_leaf(f, "MATRIX"), "ts_std_dev", d=fast),
                  _u(_leaf(f, "MATRIX"), "ts_std_dev", d=slow), "ratio")


    @staticmethod
    def vol_of_vol(b, f, g, d=None, **kwargs):
        fast, slow = _pair_horizons()
        return _u(_u(_leaf(f, "MATRIX"), "ts_std_dev", d=fast), "ts_std_dev", d=slow)


    @staticmethod
    def total_path(b, f, g, d=None, **kwargs):
        return _u(_u(_u(_leaf(f, "MATRIX"), "ts_delta", d=1), "abs"), "ts_sum", d=d)


    @staticmethod
    def dispersion_ratio(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        return _b(b, _u(a, "ts_std_dev", d=d), _u(_u(a, "abs"), "ts_mean", d=d), "ratio")


    @staticmethod
    def abnormal_magnitude(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        return _b(b, _u(a, "abs"), _u(_u(a, "abs"), "ts_mean", d=d), "ratio")


    @staticmethod
    def timing_asymmetry(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        return _b(b, _u(a, "ts_arg_max", d=d), _u(a, "ts_arg_min", d=d), "subtract")


    @staticmethod
    def jump_since_last_change(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        return _b(b, a, _u(a, "last_diff_value", d=d), "subtract")


    @staticmethod
    def timing_gated_flip(b, f, g, d=None, **kwargs):
        a = _u(_leaf(f, "MATRIX"), "ts_returns", d=d)
        flipped = _u(a, "reverse")
        expression, operator = MatrixBinary.if_else(
            a["expression"], flipped["expression"], s1=1, s2=1, dx=d, dy=d, mode=0
        )
        return {
            "expression": expression,
            "level": "join",
            "fields": set(a["fields"]),
            "operators": [operator],
            "children": [a, flipped],
        }


    @staticmethod
    def vol_normalised_ma_spread(b, f, g, d=None, **kwargs):
        fast, long = _pair_horizons()
        a = _leaf(f, "MATRIX")
        spread = _b(b, _u(a, "ts_mean", d=fast), _u(a, "ts_mean", d=long), "subtract")
        return _b(b, spread, _u(a, "ts_std_dev", d=long), "ratio")


    @staticmethod
    def kurtosis_gated_momentum(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        return _b(b, _u(a, "ts_returns", d=d), _u(a, "ts_kurtosis", d=d),
                  "multiply", rank_wrap=True)


    @staticmethod
    def missingness_damped_momentum(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        ret = _u(a, "ts_returns", d=d)
        return _b(b, ret, _b(b, _u(a, "ts_count_nans", d=d), _u(ret, "abs"), "add"), "ratio")


    @staticmethod
    def breakout_staleness(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        return _b(b, _u(_u(a, "ts_delta", d=d), "sign"),
                  _u(a, "days_from_last_change"), "multiply", rank_wrap=True)


    @staticmethod
    def peak_age_momentum(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        return _b(b, _u(a, "ts_arg_max", d=d),
                  _u(_u(a, "ts_returns", d=d), "abs"), "multiply", rank_wrap=True)


    @staticmethod
    def threshold_gated_momentum(b, f, g, d=None, **kwargs):
        fast, slow = _pair_horizons()
        node = _u(_leaf(f, "MATRIX"), "ts_returns", d=fast)
        expression, operator = MatrixUnary.trade_when(
            node["expression"], t1=0.7, d1=fast, d2=slow
        )
        return _appended(node, expression, operator)


    # U — Kakushadze 101 / Finding Alphas (31)


    @staticmethod
    def k_4_ts_rank_of_rank(b, f, g, d=None, **kwargs):
        return _u(_u(_leaf(f, "MATRIX"), "rank"), "ts_rank", d=d)


    @staticmethod
    def k_38_rank_level_x_inverse(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        return _b(b, _u(a, "ts_rank", d=d), _u(_u(a, "reverse"), "rank"),
                  "multiply", rank_wrap=True)


    @staticmethod
    def k_17_rank_ts_rank_x_acceleration(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        accel = _u(_u(_u(a, "ts_delta", d=1), "ts_delta", d=1), "rank")
        return _b(b, _u(_u(a, "ts_rank", d=d), "rank"), accel, "multiply", rank_wrap=True)


    @staticmethod
    def k_34_rank_vol_ratio_minus_rank_delta(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        vol = _b(b, _u(a, "ts_std_dev", d=d), _u(a, "ts_std_dev", d=1), "ratio")
        return _b(b, _u(vol, "rank"), _u(_u(a, "ts_delta", d=1), "rank"), "subtract")


    @staticmethod
    def k_8_delta_of_sum_level_x_return(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        prod = _b(b, _u(a, "ts_sum", d=d),
                  _u(_u(a, "ts_returns", d=1), "ts_sum", d=d), "multiply", rank_wrap=True)
        return _u(prod, "ts_delta", d=d)


    @staticmethod
    def k_29_sum_product_reversed_rank(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        inner = _u(_u(_u(_u(a, "ts_delta", d=d), "reverse"), "rank"), "rank")
        return _u(_u(_u(_u(inner, "ts_rank", d=1), "ts_product", d=1), "ts_sum", d=d), "rank")


    @staticmethod
    def k_32_scaled_ma_gap_plus_autocorr(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        gap = _u(_b(b, _u(a, "ts_mean", d=d), a, "subtract"), "scale")
        corr = _u(_b(b, a, _u(a, "ts_delay", d=1), "ts_corr", d=d), "scale")
        return _b(b, gap, corr, "add", rank_wrap=True)


    @staticmethod
    def k_33_rank_reverse_one_minus(b, f, g, d=None, **kwargs):
        gap = _b(b, _const(1), _leaf(f, "MATRIX"), "subtract")
        return _u(_u(_u(gap, "reverse"), "rank"), "rank")


    @staticmethod
    def k_52_delayed_gap_x_rank_return(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        gap = _b(b, _u(a, "ts_delay", d=d), a, "subtract")
        ret = _u(_u(_u(a, "ts_returns", d=1), "ts_sum", d=d), "rank")
        return _b(b, gap, ret, "multiply", rank_wrap=True)


    @staticmethod
    def k_57_decay_gap_over_decay_argmax(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        num = _b(b, a, _u(a, "ts_decay_linear", d=1), "subtract")
        den = _u(_u(a, "ts_arg_max", d=d), "ts_decay_linear", d=1)
        return _b(b, num, den, "ratio")


    @staticmethod
    def k_60_scale_rank_delta_level_minus_peak(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        first = _u(_u(_b(b, _u(a, "ts_delta", d=1), a, "multiply"), "rank"), "scale")
        second = _u(_u(_u(a, "ts_arg_max", d=d), "rank"), "scale")
        return _b(b, first, second, "subtract")


    @staticmethod
    def k_46_ma_curve_trade_when(b, f, g, d=None, **kwargs):
        fast, slow = _pair_horizons()
        curve = _b(b, _u(_leaf(f, "MATRIX"), "ts_mean", d=fast),
                   _u(_leaf(f, "MATRIX"), "ts_mean", d=slow), "subtract")
        expression, operator = MatrixUnary.trade_when(curve["expression"], t1=0.1, d1=fast, d2=slow)
        return _appended(curve, expression, operator)


    @staticmethod
    def fa_5day_reversion(b, f, g, d=None, **kwargs):
        return _u(_u(_leaf(f, "MATRIX"), "ts_delta", d=d), "reverse")


    @staticmethod
    def fa_fisher_rank(b, f, g, d=None, **kwargs):
        rank = _u(_leaf(f, "MATRIX"), "rank")
        num = _b(b, _const(1), rank, "add")
        den = _b(b, _const(1), rank, "subtract")
        return _u(_u(_b(b, num, den, "ratio"), "log"), "rank")


    @staticmethod
    def fa_winsorized_zscore(b, f, g, d=None, **kwargs):
        return _u(_u(_leaf(f, "MATRIX"), "winsorize"), "ts_zscore", d=d)


    @staticmethod
    def fa_humped_delta_sum(b, f, g, d=None, **kwargs):
        return _u(_u(_u(_leaf(f, "MATRIX"), "ts_delta", d=1), "hump"), "ts_sum", d=d)


    @staticmethod
    def fa_humped_delta_decay(b, f, g, d=None, **kwargs):
        return _u(_u(_u(_leaf(f, "MATRIX"), "ts_delta", d=1), "hump"), "ts_decay_linear", d=d)


    @staticmethod
    def fa_rank_zscore(b, f, g, d=None, **kwargs):
        return _u(_u(_leaf(f, "MATRIX"), "zscore"), "rank")


    @staticmethod
    def fa_quantile_ts_rank(b, f, g, d=None, **kwargs):
        return _u(_u(_leaf(f, "MATRIX"), "ts_rank", d=d), "quantile")


    @staticmethod
    def fa_order_statistic_gap(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        hi = {"expression": "", "level": "join", "fields": set(a["fields"]), "operators": [], "children": [a]}
        lo = {"expression": "", "level": "join", "fields": set(a["fields"]), "operators": [], "children": [a]}
        hi["expression"], hi["operators"] = MatrixUnary.kth_element(a["expression"], d=d, k=2)[0], [MatrixUnary.kth_element(a["expression"], d=d, k=2)[1]]
        lo["expression"], lo["operators"] = MatrixUnary.kth_element(a["expression"], d=d, k=1)[0], [MatrixUnary.kth_element(a["expression"], d=d, k=1)[1]]
        return _b(b, hi, lo, "subtract")


    @staticmethod
    def fa_relative_value_rank(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        rel = _b(b, a, _u(a, "ts_mean", d=d), "ratio")
        return _u(_u(rel, "reverse"), "ts_rank", d=d)


    @staticmethod
    def k_35_triple_ts_rank(b, f, g, d=None, **kwargs):
        fast, slow = _pair_horizons()
        a = _leaf(f, "MATRIX")
        r1 = _u(a, "ts_rank", d=d)
        r2 = _u(_u(a, "ts_rank", d=fast), "reverse")
        r3 = _u(_u(_u(a, "ts_returns", d=1), "ts_rank", d=slow), "reverse")
        return _b(b, r1, _b(b, r2, r3, "multiply", rank_wrap=True), "multiply", rank_wrap=True)


    @staticmethod
    def k_19_sign_sum_x_return_rank(b, f, g, d=None, **kwargs):
        long = IntegerSampler.sample(D_LONG, None, STREAM + 3)
        a = _leaf(f, "MATRIX")
        s = _u(_b(b, _u(a, "ts_delta", d=d), _u(a, "ts_delta", d=1), "add"), "sign")
        ret = _u(_b(b, _const(1), _u(_u(_u(a, "ts_returns", d=1), "ts_sum", d=long), "rank"), "add"), "rank")
        return _b(b, s, ret, "multiply", rank_wrap=True)


    @staticmethod
    def k_39_change_x_decayed_rel_value(b, f, g, d=None, **kwargs):
        fast, long = _pair_horizons()
        a = _leaf(f, "MATRIX")
        rel = _b(b, a, _u(a, "ts_mean", d=d), "ratio")
        gate = _u(_u(_u(rel, "ts_decay_linear", d=fast), "reverse"), "rank")
        change = _b(b, _u(a, "ts_delta", d=d), gate, "multiply", rank_wrap=True)
        ret_rank = _u(_u(_u(a, "ts_returns", d=1), "ts_sum", d=long), "rank")
        return _b(b, _u(change, "reverse"), ret_rank, "multiply", rank_wrap=True)


    @staticmethod
    def k_84_signed_power_tsrank_by_slope(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        base = _u(_b(b, a, _u(a, "ts_mean", d=d), "subtract"), "ts_rank", d=d)
        return _b(b, base, _u(a, "ts_delta", d=d), "signed_power")


    @staticmethod
    def k_81_log_product_signed_autocorr(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        corr = _b(b, a, a, "ts_corr", d=d)
        sq = _b(b, _u(corr, "rank"), _const(2), "signed_power")
        prod = _u(_u(_u(sq, "rank"), "ts_product", d=d), "log")
        return _u(_u(prod, "rank"), "rank")


    @staticmethod
    def k_73_if_else_decay_delta_vs_norm_loss(b, f, g, d=None, **kwargs):
        fast, long = _pair_horizons()
        a = _leaf(f, "MATRIX")
        x = _u(_u(_u(a, "ts_delta", d=d), "ts_decay_linear", d=d), "rank")
        ratio = _b(b, _u(a, "ts_delta", d=fast), a, "ratio")
        y = _u(_u(_u(_u(ratio, "reverse"), "ts_decay_linear", d=d), "ts_rank", d=d), "ts_rank", d=long)
        return _if_else_0(x, y, 1, 1)


    @staticmethod
    def k_56_return_ratio_x_rank_level_sq(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        ret = _u(_u(a, "ts_returns", d=1), "ts_sum", d=d)
        num = _u(ret, "ts_sum", d=d)
        den = _u(_u(ret, "ts_sum", d=1), "ts_sum", d=d)
        lhs = _u(_b(b, num, den, "ratio"), "rank")
        rhs = _u(_b(b, a, a, "multiply"), "rank")
        return _b(b, lhs, rhs, "multiply", rank_wrap=True)


    @staticmethod
    def k_23_if_else_level_vs_mean(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        return _if_else_0(a, _u(a, "ts_mean", d=d), d, d)


    @staticmethod
    def fa_tail_decay(b, f, g, d=None, **kwargs):
        return _u(_u(_leaf(f, "MATRIX"), "tail"), "ts_decay_linear", d=d)


    @staticmethod
    def fa_fisher_ts_quantile(b, f, g, d=None, **kwargs):
        q = _u(_leaf(f, "MATRIX"), "ts_quantile", d=d)
        num = _b(b, _const(1), q, "add")
        den = _b(b, _const(1), q, "subtract")
        return _u(_b(b, num, den, "ratio"), "log")


class BinaryRecipe(Recipe):
    """Two matrix inputs (`f`, `g`), one matrix output."""


    @staticmethod
    def move_per_volume_coupling(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        ratio = _b(b, _u(_u(a, "ts_returns", d=1), "abs"), _u(c, "abs"), "ratio")
        return _u(ratio, "ts_mean", d=d)


    @staticmethod
    def coupling_change(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        fast, slow = _pair_horizons()
        ratio = _b(b, _u(_u(a, "ts_returns", d=1), "abs"), _u(c, "abs"), "ratio")
        return _u(_u(ratio, "ts_mean", d=fast), "ts_delta", d=slow)


    @staticmethod
    def weighted_momentum_coupling(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        num = _u(_b(b, c, _u(a, "ts_returns", d=1), "multiply", rank_wrap=True), "ts_sum", d=d)
        den = _u(_u(c, "abs"), "ts_sum", d=d)
        return _b(b, num, den, "ratio")


    @staticmethod
    def lagged_coupling(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _b(b, _u(a, "ts_delay", d=1), c, "ts_corr", d=d)


    @staticmethod
    def smoothed_coupling(b, f, g, d=None, **kwargs):
        fast, slow = _pair_horizons()
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _u(_b(b, a, c, "ts_corr", d=fast), "ts_mean", d=slow)


    @staticmethod
    def coupling_slope_change(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        beta = _b(b, a, c, "ts_regression", d=d, lag=0, rettype=1)
        return _u(beta, "ts_delta", d=d)


    @staticmethod
    def orthogonal_coupling(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _b(b, _u(a, "ts_returns", d=d), _u(c, "ts_returns", d=d), "vector_neut")


    @staticmethod
    def hedged_coupling(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        beta = _b(b, a, c, "ts_regression", d=d, lag=0, rettype=1)
        hedge = _b(b, beta, _u(c, "ts_returns", d=d), "multiply", rank_wrap=True)
        return _b(b, _u(a, "ts_returns", d=d), hedge, "subtract", rank_wrap=True)


    @staticmethod
    def spread_zscore(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _u(_b(b, a, c, "subtract", rank_wrap=True), "ts_zscore", d=d)


    @staticmethod
    def corr_gated_momentum(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _b(b, _u(a, "ts_returns", d=d), _b(b, a, c, "ts_corr", d=d),
                  "multiply", rank_wrap=True)


    @staticmethod
    def rank_divergence(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _b(b, _u(_u(a, "ts_delta", d=d), "rank"), _u(_u(c, "ts_delta", d=d), "rank"),
                  "subtract")


    @staticmethod
    def directional_pressure(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        sign = _u(_u(a, "ts_returns", d=1), "sign")
        mag = _b(b, _u(c, "abs"), _u(_u(c, "abs"), "ts_mean", d=d), "ratio")
        return _b(b, sign, mag, "multiply", rank_wrap=True)


    @staticmethod
    def momentum_x_coupling_rank(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        ratio = _b(b, _u(_u(a, "ts_returns", d=1), "abs"), _u(c, "abs"), "ratio")
        return _b(b, _u(a, "ts_returns", d=d), _u(_u(ratio, "ts_mean", d=d), "rank"),
                  "multiply", rank_wrap=True)


    @staticmethod
    def signed_coupling_vol(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        sign = _u(_b(b, a, c, "ts_covariance", d=d), "sign")
        vol = _u(_u(a, "ts_returns", d=1), "ts_std_dev", d=d)
        return _b(b, sign, vol, "multiply", rank_wrap=True)


    @staticmethod
    def coupling_delta_corr(b, f, g, d=None, **kwargs):
        fast, slow = _pair_horizons()
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _u(_u(_b(b, a, c, "ts_corr", d=fast), "ts_delta", d=slow), "reverse")


    # B — Kakushadze 101 / Finding Alphas (30)


    @staticmethod
    def k_2_log_delta_corr_intraday(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _b(b, _u(_u(c, "log"), "ts_delta", d=2),
                  _b(b, _b(b, a, c, "subtract"), c, "ratio"), "ts_corr", d=d)


    @staticmethod
    def k_3_negative_rank_corr(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _u(_b(b, _u(a, "rank"), _u(c, "rank"), "ts_corr", d=d), "reverse")


    @staticmethod
    def k_5_rank_gap_x_neg_abs_rank_spread(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        lhs = _u(_b(b, a, _u(c, "ts_mean", d=d), "subtract", rank_wrap=True), "rank")
        rhs = _u(_u(_u(_b(b, a, c, "subtract", rank_wrap=True), "rank"), "abs"), "reverse")
        return _b(b, lhs, rhs, "multiply", rank_wrap=True)


    @staticmethod
    def k_6_negative_corr(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _u(_b(b, a, c, "ts_corr", d=d), "reverse")


    @staticmethod
    def k_13_negative_rank_covariance(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        cov = _b(b, _u(a, "rank"), _u(c, "rank"), "ts_covariance", d=d)
        return _u(_u(cov, "rank"), "reverse")


    @staticmethod
    def k_14_neg_rank_delta_x_corr(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _b(b, _u(_u(a, "ts_delta", d=d), "rank"),
                  _b(b, _u(a, "ts_returns", d=1), c, "ts_corr", d=d),
                  "multiply", rank_wrap=True)


    @staticmethod
    def k_15_neg_sum_rank_corr(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        corr = _b(b, _u(a, "rank"), _u(c, "rank"), "ts_corr", d=d)
        return _u(_u(_u(corr, "rank"), "ts_sum", d=d), "reverse")


    @staticmethod
    def k_18_candle_vol_plus_spread_plus_corr(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        spread = _b(b, a, c, "subtract", rank_wrap=True)
        vol = _u(_u(spread, "abs"), "ts_std_dev", d=d)
        corr = _b(b, a, c, "ts_corr", d=d)
        return _u(_u(_b(b, _b(b, vol, spread, "add", rank_wrap=True), corr, "add", rank_wrap=True),
                     "rank"), "reverse")


    @staticmethod
    def k_22_corr_slope_x_rank_vol(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        slope = _u(_u(_b(b, a, c, "ts_corr", d=d), "ts_delta", d=d), "reverse")
        return _b(b, slope, _u(_u(a, "ts_std_dev", d=d), "rank"), "multiply", rank_wrap=True)


    @staticmethod
    def k_28_scale_corr_plus_mid_minus_a(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        mid = _b(b, _b(b, a, c, "add", rank_wrap=True), _const(2), "ratio")
        term = _b(b, _b(b, _b(b, c, a, "ts_corr", d=d), mid, "add", rank_wrap=True), a,
                  "subtract", rank_wrap=True)
        return _u(term, "scale")


    @staticmethod
    def k_37_rank_delta_corr_plus_rank_spread(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        corr = _b(b, _b(b, a, _u(a, "ts_delay", d=1), "subtract"), c, "ts_corr", d=d)
        return _b(b, _u(corr, "rank"),
                  _u(_b(b, a, c, "subtract", rank_wrap=True), "rank"), "add", rank_wrap=True)


    @staticmethod
    def k_40_neg_rank_vol_x_corr(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _b(b, _u(_u(_u(a, "ts_std_dev", d=d), "rank"), "reverse"),
                  _b(b, a, c, "ts_corr", d=d), "multiply", rank_wrap=True)


    @staticmethod
    def k_43_tsrank_ratio_x_tsrank_neg_delta(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _b(b, _u(_b(b, a, c, "ratio"), "ts_rank", d=d),
                  _u(_u(_u(a, "ts_delta", d=d), "reverse"), "ts_rank", d=d),
                  "multiply", rank_wrap=True)


    @staticmethod
    def k_44_neg_corr_raw_and_rank(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _u(_b(b, a, _u(c, "rank"), "ts_corr", d=d), "reverse")


    @staticmethod
    def k_55_rank_pos_in_b_mean_x_rank_b(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        num = _b(b, a, _u(c, "ts_mean", d=d), "subtract", rank_wrap=True)
        den = _b(b, _u(a, "ts_mean", d=d), _u(c, "ts_mean", d=d), "subtract", rank_wrap=True)
        rank = _u(_b(b, num, den, "ratio"), "rank")
        return _u(_b(b, rank, _u(c, "rank"), "ts_corr", d=d), "reverse")


    @staticmethod
    def k_58_neg_tsrank_decay_corr(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        node = _u(_u(_b(b, a, c, "ts_corr", d=d), "ts_decay_linear", d=d), "ts_rank", d=d)
        return _u(node, "reverse")


    @staticmethod
    def k_69_signed_power_delta_rank_by_corr(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        base = _u(_u(a, "ts_delta", d=d), "rank")
        exp = _u(_b(b, a, c, "ts_corr", d=d), "ts_rank", d=d)
        return _u(_b(b, base, exp, "signed_power"), "reverse")


    @staticmethod
    def k_74_if_else_raw_vs_rank_corr(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        x = _u(_b(b, a, _u(c, "ts_sum", d=d), "ts_corr", d=d), "rank")
        y = _u(_b(b, _u(a, "rank"), _u(c, "rank"), "ts_corr", d=d), "rank")
        return _if_else_0(x, y, 1, 1)


    @staticmethod
    def k_77_min_decay_ratio_and_corr(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        ratio = _b(b, _b(b, _b(b, a, c, "add", rank_wrap=True), a, "subtract"), c, "ratio")
        x = _u(_u(ratio, "ts_decay_linear", d=d), "rank")
        mid = _b(b, _b(b, a, c, "add", rank_wrap=True), _const(2), "ratio")
        y = _u(_u(_b(b, mid, c, "ts_corr", d=d), "ts_decay_linear", d=d), "rank")
        x, y = _join_operands(b, x, y, "min", False)
        return _v(b, "min", [x, y])


    @staticmethod
    def k_79_if_else_delta_vs_tsrank_corr(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        x = _u(_u(a, "ts_delta", d=d), "rank")
        corr = _b(b, _u(a, "ts_rank", d=d), _u(c, "ts_rank", d=d), "ts_corr", d=d)
        return _if_else_0(x, _u(corr, "rank"), 1, 1)


    @staticmethod
    def k_85_neg_signed_power_two_corrs(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        base = _u(_b(b, a, c, "ts_corr", d=d), "rank")
        mid = _b(b, _b(b, a, c, "add", rank_wrap=True), _const(2), "ratio")
        exp = _u(_b(b, _u(mid, "ts_rank", d=d), _u(c, "ts_rank", d=d), "ts_corr", d=d), "rank")
        return _u(_b(b, base, exp, "signed_power"), "reverse")


    @staticmethod
    def k_87_if_else_decay_delta_vs_decay_abs_corr(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        x = _u(_u(_u(a, "ts_delta", d=d), "ts_decay_linear", d=d), "rank")
        corr = _u(_b(b, c, a, "ts_corr", d=d), "abs")
        y = _u(_u(corr, "ts_decay_linear", d=d), "ts_rank", d=d)
        return _if_else_0(x, y, 1, 1)


    @staticmethod
    def k_89_tsrank_decay_corr_minus_rank_decay_delta(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        lhs = _u(_u(_b(b, a, c, "ts_corr", d=d), "ts_decay_linear", d=d), "ts_rank", d=d)
        rhs = _u(_u(_u(a, "ts_delta", d=d), "ts_decay_linear", d=d), "rank")
        return _b(b, lhs, rhs, "subtract", rank_wrap=True)


    @staticmethod
    def k_97_rank_decay_delta_minus_tsrank_chain(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        lhs = _u(_u(_u(a, "ts_delta", d=d), "ts_decay_linear", d=d), "rank")
        corr = _b(b, _u(a, "rank"), _u(c, "rank"), "ts_corr", d=d)
        rhs = _u(_u(_u(_u(corr, "ts_rank", d=d), "ts_decay_linear", d=d), "ts_rank", d=d), "ts_rank", d=d)
        return _b(b, lhs, rhs, "subtract", rank_wrap=True)


    @staticmethod
    def k_101_candle_body_over_range(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        spread = _b(b, a, c, "subtract", rank_wrap=True)
        return _b(b, spread, _b(b, spread, _const("0.001"), "add"), "ratio")


    @staticmethod
    def fa_return_ratio_x_rank_b(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _b(b, _b(b, a, _u(a, "ts_delay", d=3), "ratio"),
                  _u(c, "rank"), "multiply", rank_wrap=True)


    @staticmethod
    def fa_r_squared_regression(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _b(b, a, c, "ts_regression", d=d, lag=0, rettype=5)


    @staticmethod
    def fa_beta_on_peer_mean(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        return _b(b, a, _u(c, "ts_mean", d=d), "ts_regression", d=d, lag=0, rettype=1)


    @staticmethod
    def fa_relative_value_spread(b, f, g, d=None, **kwargs):
        a, c = _leaf(f, "MATRIX"), _leaf(g, "MATRIX")
        x = _b(b, a, _u(a, "ts_mean", d=d), "ratio")
        y = _b(b, c, _u(c, "ts_mean", d=d), "ratio")
        return _b(b, x, y, "subtract", rank_wrap=True)


    @staticmethod
    def fa_level_over_lag(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        return _b(b, a, _u(a, "ts_delay", d=d), "ratio")


class GroupRecipe(Recipe):
    """One matrix input (`f`) plus `group_id`, one matrix output."""


    @staticmethod
    def group_momentum_rank(b, f, g, d=None, **kwargs):
        return _g(b, _u(_leaf(f, "MATRIX"), "ts_returns", d=d), "group_rank")


    @staticmethod
    def peer_deviation(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        return _b(b, a, _g(b, a, "group_mean", weight_mode=1), "subtract")


    @staticmethod
    def peer_magnitude_ratio(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        return _b(b, _u(a, "abs"), _g(b, _u(a, "abs"), "group_backfill", window=d), "ratio")


    @staticmethod
    def fa_group_count(b, f, g, d=None, **kwargs):
        return _g(b, _leaf(f, "MATRIX"), "group_count")


    @staticmethod
    def fa_sector_relative_value(b, f, g, d=None, **kwargs):
        return _g(b, _u(_leaf(f, "MATRIX"), "rank"), "group_neutralize")


    @staticmethod
    def fa_peer_change_z(b, f, g, d=None, **kwargs):
        return _g(b, _u(_leaf(f, "MATRIX"), "ts_delta", d=d), "group_zscore")


    @staticmethod
    def fa_mean_vs_backfill(b, f, g, d=None, **kwargs):
        a = _leaf(f, "MATRIX")
        return _b(b, _g(b, a, "group_mean", weight_mode=1),
                  _g(b, a, "group_backfill", window=d), "subtract")


UNARY_RECIPES = UnaryRecipe.ALL
BINARY_RECIPES = BinaryRecipe.ALL
GROUP_RECIPES = GroupRecipe.ALL


def pick(builder, recipes, field_ids, d=None, budget=None, *, group_id=None):
    """Build one recipe node, or None when no recipe fits this expression.

    U/G read `field_ids[0]`, B also reads `field_ids[1]`. Candidates are tried
    in `_pick` order; one that repeats a unary `(subfamily, bucket)` signature
    or a recipe skeleton already used in this expression is skipped before its
    builder draws any entropy. Signatures and skeleton are committed only once
    a recipe passes both the platform and project operator budgets.
    """
    if not field_ids or not recipes:
        return None
    if group_id is not None:
        builder.group_id = group_id
    d = _horizon() if d is None else d
    budget = builder.operator_limit if budget is None else budget
    used = builder._used_signatures
    remaining = list(recipes)
    while remaining:
        recipe = builder._pick(remaining)
        remaining.remove(recipe)
        node = recipe(builder, field_ids[0], field_ids[1] if len(field_ids) > 1 else None, d)
        if (builder.operator_count(node["expression"]) > builder.PLATFORM_OPERATOR_LIMIT
                or builder.effective_operator_count(node["expression"]) > budget):
            continue
        signatures = [sig for op in _operators(node) if (sig := builder._signature_of(op)) is not None]
        if any(sig in used for sig in signatures):
            continue
        skeleton = ("RECIPE", _skeleton(node))
        if skeleton in used:
            continue
        used.add(skeleton)
        used.update(signatures)
        return node
    return None


def _operators(node):
    """Every operator profile in `node` and its children."""
    yield from node["operators"]
    for child in node["children"]:
        yield from _operators(child)


def _skeleton(node):
    """The shape of a recipe tree: levels, operator names, arity and EXPR calls.

    Two recipes with one skeleton ask the same structural question; only the
    inputs and window differ. EXPR leaves carry a rendered operand tree, so
    their operator calls are part of the shape too. Used to keep one such
    recipe per expression.
    """
    shape = []

    def walk(current):
        field = current.get("field")
        expr_ops = ()
        if field is not None and field.get("type") == "EXPR":
            expr_ops = tuple(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", field["fieldid"]))
        elif field is not None and "fieldid" in field:
            expr_ops = (field["fieldid"],)
        else:
            expr_ops = ()
        shape.append((
            current["level"],
            tuple(operator["name"] for operator in current["operators"]),
            len(current["children"]),
            expr_ops,
        ))
        for child in current["children"]:
            walk(child)

    walk(node)
    return tuple(shape)
