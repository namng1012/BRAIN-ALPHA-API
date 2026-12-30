"""The FASTEXPR operator builders: one call rendered, with its arguments drawn.

Every class here renders one platform operator into a FASTEXPR call and the
profile that describes it. The operators themselves are listed in the catalog
(`catalog/operator_table.py`); this module is the other half — the part that
turns a name and two field ids into text the platform accepts.
"""

import os
from collections.abc import Callable, Iterable
from typing import Literal, TypedDict

from Functions import constants as const
from Functions.utils.random import FloatSampler, IntegerSampler

# One value a builder draws for a non-field argument: a window or lag is an
# int, a threshold a float, a flag an int 0/1 or the "True"/"False" string the
# expression carries, a formatted std a two-decimal string, and `bucket_range`
# the three floats (min, max, step) it was drawn from, as a list.
ConfigValue = int | bool | float | str | list[float]


class ImplicitProfile(TypedDict):
    """One operator call a built call brings along on its own."""

    category: str
    name: str
    config: dict[str, ConfigValue]


class OperatorProfile(TypedDict):
    """One built operator call: what it is and how it is configured.

    `category` is the bucket the operator belongs to, `name` the operator's own
    name, and `config` the arguments that are not matrix fields with the values
    the platform receives (the window `d`, the `lag`, the `rettype`). Arguments
    fixed by the operator itself are not listed: they do not change with the seed,
    so they are not needed to replay the call.

    `implicit` lists the operator calls this one brings along on its own — the
    `densify`, `bucket` and `ts_rank` that the platform's own definition of a
    group operator contains. They are part of the rendered expression but the
    caller did not choose them, so they carry no configuration.
    """

    category: str
    name: str
    config: dict[str, ConfigValue]
    implicit: list[ImplicitProfile]


def implicit_profile(names: Iterable[str]) -> list[ImplicitProfile]:
    """Profile entries for the operator calls a platform operator brings along."""
    return [
        {"category": const.IMPLICIT_CATEGORY[name], "name": name, "config": {}}
        for name in names
    ]


class MatrixBinary:
    """The MATRIX_BINARY operators: two matrix fields in, one matrix out.

    Every operator in this bucket consumes exactly two matrix fields and
    returns a matrix, so one class holds all of them.

    The numeric arguments the platform takes alongside the two fields are
    drawn at random when the caller leaves them out, and each draw sits on
    its own entropy stream so adding an argument later never shifts the value
    an existing draw produces.
    """

    # The rolling window the time-series operators run over, in days. 252 is
    # the longest lookback a year of trading days covers. Minimum 3 (platform
    # constraint: lookback > 1, and at least 2 days for any meaningful analysis).
    WINDOW_DAYS=(3, 252)

    # The lag ts_regression shifts x by before the fit.
    LAG=(0, 5)

    # The ts_regression output types: 0 residual, 1 beta, 2 alpha, 3 predicted
    # value, 4 correlation, 5 R-squared, 6-9 t-statistics and standard errors.
    RETTYPE=(0, 9)

    # The entropy streams of the three drawn arguments. A stream is the second
    # coordinate of the entropy, so two draws that share one share their whole
    # random sequence: with one seed, the window and the lag would be the same
    # number every time, drawn from two different ranges. The numbers are
    # therefore unique across the whole module.
    WINDOW_STREAM=1
    RETTYPE_STREAM=2
    LAG_STREAM=3

    # The streams of the five arguments `if_else` draws.
    IF_ELSE_S1_STREAM=4
    IF_ELSE_S2_STREAM=5
    IF_ELSE_DX_STREAM=6
    IF_ELSE_DY_STREAM=7
    IF_ELSE_MODE_STREAM=8
    IF_ELSE_DZ_STREAM=9

    @staticmethod
    def get(
        name: str,
        x: str,
        y: str,
        *,
        distribution: Literal["uniform", "balanced"]="uniform",
        d: int | None=None,
        lag: int | None=None,
        rettype: int | None=None,
        seed: int | None=None,
    ) -> tuple[str, OperatorProfile]:
        """Build the named MATRIX_BINARY operator.

        `name` is the operator name as the platform spells it, `x` and `y` are
        two matrix field ids. The two fields reach the platform in the order
        they are given here: the platform's own parameter names differ between
        operators (ts_corr names them x, y while ts_covariance and
        ts_regression name them y, x), but every builder in this class already
        maps its arguments onto the platform's slots.

        The numeric arguments the platform takes alongside the two fields are
        drawn at random, so two calls with the same name differ in their
        window. Pass `d`/`lag`/`rettype`/`seed` to pin them instead;
        `None` keeps drawing them as before.

        `distribution` picks how the window is drawn: "uniform" gives every
        length the same probability, "balanced" gives each of the five horizon
        buckets the same probability instead. Operators that take no window
        ignore it.

        Returns a tuple of (expression, profile) where expression is the
        FASTEXPR string and profile contains category, name, and config.
        """
        builders: dict[str, Callable[..., tuple[str, OperatorProfile]]]={
            "add": MatrixBinary.add,
            "divide": MatrixBinary.divide,
            "if_else": MatrixBinary.if_else,
            "multiply": MatrixBinary.multiply,
            "power": MatrixBinary.power,
            "ratio": MatrixBinary.ratio,
            "signed_power": MatrixBinary.signed_power,
            "subtract": MatrixBinary.subtract,
            "ts_corr": MatrixBinary.ts_corr,
            "ts_covariance": MatrixBinary.ts_covariance,
            "ts_regression": MatrixBinary.ts_regression,
            "vector_neut": MatrixBinary.vector_neut,
        }
        builder=builders[name]
        if name in ("ts_corr", "ts_covariance"):
            return builder(x, y, d=d, seed=seed, distribution=distribution)
        if name == "ts_regression":
            return builder(x, y, d=d, lag=lag, rettype=rettype, seed=seed, distribution=distribution)
        if name=="if_else":
            return builder(x, y, distribution=distribution)
        return builder(x, y)

    @staticmethod
    def replicate(
        profile: OperatorProfile,
        x: str,
        y: str,
    ) -> tuple[str, OperatorProfile]:
        """Rebuild the call `profile` describes over the operands `x` and `y`.

        Every argument the original call drew sits in `profile["config"]`, so
        nothing is drawn again: the same profile and operands give the same
        expression.
        """
        return getattr(MatrixBinary, profile["name"])(x, y, **profile["config"])

    @staticmethod
    def _profile(
        name: str,
        config: dict[str, ConfigValue],
        expression: str,
        implicit: list[ImplicitProfile] | None = None,
    ) -> tuple[str, OperatorProfile]:
        """Assemble the expression and profile of one built operator call.

        `config` holds the arguments that are not matrix fields and that the
        draw produced — the window `d`, the `lag` and the `rettype`. The
        arguments fixed by the operator itself are not listed: they do not
        change with the seed, so they are not needed to replay the call.

        `implicit` lists the operator calls this one brings along on its own.

        Returns a tuple of (expression, profile).
        """
        profile: OperatorProfile={
            "category": "MATRIX_BINARY",
            "name": name,
            "config": config,
            "implicit": implicit or [],
        }
        return (expression, profile)

    @staticmethod
    def add(x: str, y: str) -> tuple[str, OperatorProfile]:
        """Build the `add` FASTEXPR over two matrix field ids.

        `filter=true` treats NaN as 0 before summing.
        """
        return MatrixBinary._profile(
            "add",
            {},
            f"add({x}, {y}, filter=true)",
        )

    @staticmethod
    def divide(x: str, y: str) -> tuple[str, OperatorProfile]:
        """Build the `divide` FASTEXPR over two matrix field ids.

        The platform's `divide` takes no `filter` argument, so NaN propagates and a
        zero denominator raises. The denominator is `y + x + 0.0001`, written infix
        so the rendered text has no extra call: the value is x / (x + y + 0.0001),
        the share of x in x + y, not x / y. `x` is rendered twice.
        """
        return MatrixBinary._profile(
            "divide",
            {},
            f"divide({x}, {y} + {x} + 0.0001)",
        )

    @staticmethod
    def ratio(x: str, y: str) -> tuple[str, OperatorProfile]:
        """Build true division `x / y` infix, over two matrix field ids.

        Unlike `divide`, which renders the share x / (x + y + 0.0001), this is
        x / y with the denominator stabilised by a fixed epsilon.
        """
        return MatrixBinary._profile(
            "ratio",
            {},
            f"{x} / ({y} + 0.0001)",
        )

    @staticmethod
    def multiply(x: str, y: str) -> tuple[str, OperatorProfile]:
        """Build the `multiply` FASTEXPR over two matrix field ids.

        `filter=true` treats NaN as 1 before multiplying.
        """
        return MatrixBinary._profile(
            "multiply",
            {},
            f"multiply({x}, {y}, filter=true)",
        )

    @staticmethod
    def power(x: str, y: str) -> tuple[str, OperatorProfile]:
        """Build the `power` FASTEXPR over two matrix field ids.

        The platform's `power` takes no `filter` argument.
        """
        return MatrixBinary._profile(
            "power",
            {},
            f"power({x}, {y})",
        )

    @staticmethod
    def signed_power(x: str, y: str) -> tuple[str, OperatorProfile]:
        """Build the `signed_power` FASTEXPR over two matrix field ids.

        The platform's `signed_power` takes no `filter` argument.
        """
        return MatrixBinary._profile(
            "signed_power",
            {},
            f"signed_power({x}, {y})",
        )

    @staticmethod
    def subtract(x: str, y: str) -> tuple[str, OperatorProfile]:
        """Build the `subtract` FASTEXPR over two matrix field ids.

        `filter=true` treats NaN as 0 before subtracting.
        """
        return MatrixBinary._profile(
            "subtract",
            {},
            f"subtract({x}, {y}, filter=true)",
        )

    @staticmethod
    def ts_corr(
        x: str,
        y: str,
        d: int | None=None,
        seed: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced",
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_corr` FASTEXPR: rolling Pearson correlation of x and y over d days.

        `d` is the window in days, an integer argument to the platform. `d=None`
        draws the window at random from (WINDOW_DAYS_MIN, WINDOW_DAYS_MAX).

        `distribution` picks how the window is drawn: "uniform" gives every
        length the same probability, "balanced" gives each of the five horizon
        buckets the same probability instead.

        The same `seed` yields the same window for every operator that shares it,
        so two operators are always compared over the same window.
        """
        if d is None:
            d=IntegerSampler.sample(
                MatrixBinary.WINDOW_DAYS, seed, MatrixBinary.WINDOW_STREAM, distribution=distribution
            )
        return MatrixBinary._profile(
            "ts_corr",
            {"d": d},
            f"ts_corr({x}, {y}, {d})",
        )

    @staticmethod
    def ts_covariance(
        y: str,
        x: str,
        d: int | None=None,
        seed: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced",
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_covariance` FASTEXPR: rolling covariance of y and x over d days.

        The platform's own signature puts `y` first, so the argument order is `y, x`
        — the reverse of `ts_corr`.

        `d` is the window in days, an integer argument to the platform. `d=None`
        draws the window at random from (WINDOW_DAYS_MIN, WINDOW_DAYS_MAX). The same
        `seed` yields the same window for every operator that shares it.

        `distribution` picks how the window is drawn: "uniform" gives every
        length the same probability, "balanced" gives each of the five horizon
        buckets the same probability instead.
        """
        if d is None:
            d=IntegerSampler.sample(
                MatrixBinary.WINDOW_DAYS, seed, MatrixBinary.WINDOW_STREAM, distribution=distribution
            )
        return MatrixBinary._profile(
            "ts_covariance",
            {"d": d},
            f"ts_covariance({y}, {x}, {d})",
        )

    @staticmethod
    def ts_regression(
        y: str,
        x: str,
        d: int | None=None,
        lag: int | None=None,
        rettype: int | None=None,
        seed: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced",
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_regression` FASTEXPR: rolling OLS of y on x over d days.

        `y` is the regressand and `x` the predictor. `lag` shifts x before the fit;
        `lag=None` draws it uniformly from 0-5, so a run exercises a different lag
        each time.

        `rettype` selects the output: 0 residual, 1 beta, 2 alpha, 3 predicted
        value, 4 correlation, 5 R-squared, 6-9 t-statistics and standard errors.
        `rettype=None` draws it uniformly from 0-9, so a run exercises a different
        regression output each time.

        `d` is the window in days, an integer argument to the platform. `d=None`
        draws the window at random from (WINDOW_DAYS_MIN, WINDOW_DAYS_MAX). The same
        `seed` yields the same window, lag and rettype for every operator that
        shares it.

        `distribution` picks how the window is drawn: "uniform" gives every
        length the same probability, "balanced" gives each of the five horizon
        buckets the same probability instead. It applies to the window only —
        the lag and the rettype are always drawn uniformly.
        """
        if seed is None:
            seed=int.from_bytes(os.urandom(8), "big")
        if d is None:
            d=IntegerSampler.sample(
                MatrixBinary.WINDOW_DAYS, seed, MatrixBinary.WINDOW_STREAM, distribution=distribution
            )
        if lag is None:
            lag=IntegerSampler.sample(MatrixBinary.LAG, seed, MatrixBinary.LAG_STREAM, distribution="uniform")
        if rettype is None:
            rettype=IntegerSampler.sample(MatrixBinary.RETTYPE, seed, MatrixBinary.RETTYPE_STREAM, distribution="uniform")
        return MatrixBinary._profile(
            "ts_regression",
            {"d": d, "lag": lag, "rettype": rettype},
            f"ts_regression({y}, {x}, {d}, lag={lag}, rettype={rettype})",
        )

    @staticmethod
    def vector_neut(x: str, y: str) -> tuple[str, OperatorProfile]:
        """Build the `vector_neut` FASTEXPR: the component of x orthogonal to y.

        Cross-sectional: it strips the linear projection of x onto y, leaving x* with
        x* . y=0. "Vector" is the alpha position vector, not a VECTOR-type field.
        """
        return MatrixBinary._profile(
            "vector_neut",
            {},
            f"vector_neut({x}, {y})",
        )

    @staticmethod
    def if_else(
        x: str,
        y: str,
        s1: float | None=None,
        s2: float | None=None,
        dx: int | None=None,
        dy: int | None=None,
        mode: int | None=None,
        dz: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `if_else` expression: conditional selection based on weighted comparison.

        Transforms x and y with ts_rank(*, dx) and ts_rank(*, dy) if not already starting
        with rank operators.
        Rank operators: ts_rank(, rank(, scale(, ts_scale(

        Args:
            x, y: operand expressions
            s1, s2: weighting coefficients. If None, samples from [1.0, 2.0] with given distribution.
            dx, dy: ts_rank windows wrapping x and y. If None, sampled independently from
                [60, 252] with given distribution; unused when the operand is already ranked.
            mode: 0 or 1. If None, drawn uniformly from {0, 1}.
            dz: ts_sum window in mode 1. If None, sampled from [10, 52] with given
                distribution; unused in mode 0.
            distribution: sampling strategy for s1, s2, dx, dy, dz when None.

        Condition: s1 * _x > s2 * _y
        mode 0: returns _x if condition is truthy, else _y.
        mode 1: returns ts_sum(1 if condition is truthy else 0, dz).
        """
        if s1 is None:
            s1=FloatSampler.sample((1.0, 2.0), None, MatrixBinary.IF_ELSE_S1_STREAM, distribution=distribution)
        if s2 is None:
            s2=FloatSampler.sample((1.0, 2.0), None, MatrixBinary.IF_ELSE_S2_STREAM, distribution=distribution)

        rank_ops=("ts_rank(", "rank(", "scale(", "ts_scale(")
        config: dict[str, ConfigValue]={"s1": s1, "s2": s2}
        implicit=[]
        if x.startswith(rank_ops):
            _x=x
        else:
            if dx is None:
                dx=IntegerSampler.sample((60, 252), None, MatrixBinary.IF_ELSE_DX_STREAM, distribution=distribution)
            _x=f"ts_rank({x}, {dx})"
            config["dx"]=dx
            implicit.append("ts_rank")
        if y.startswith(rank_ops):
            _y=y
        else:
            if dy is None:
                dy=IntegerSampler.sample((60, 252), None, MatrixBinary.IF_ELSE_DY_STREAM, distribution=distribution)
            _y=f"ts_rank({y}, {dy})"
            config["dy"]=dy
            implicit.append("ts_rank")

        if mode is None:
            mode=IntegerSampler.sample((0, 1), None, MatrixBinary.IF_ELSE_MODE_STREAM, distribution="uniform")
        config["mode"]=mode

        condition=f"{s1} * {_x} > {s2} * {_y}"
        if mode==0:
            expression=f"if_else({condition}, {_x}, {_y})"
        else:
            # A bare 0/1 indicator is a poor signal, so it is accumulated over dz days.
            if dz is None:
                dz=IntegerSampler.sample((10, 52), None, MatrixBinary.IF_ELSE_DZ_STREAM, distribution="uniform")
            config["dz"]=dz
            expression=f"ts_sum(if_else({condition}, 1, 0), {dz})"
            implicit.append("ts_sum")

        return MatrixBinary._profile(
            "if_else",
            config,
            expression,
            implicit_profile(implicit),
        )


class Variadic:
    """The VARIADIC operators: any number of matrix fields in, one matrix out.

    `max`, `min`, `add` and `multiply` live here. The platform's description of
    each says it takes two or more inputs. They are commutative, so the order
    the operands are given in does not change the result. The two-operand
    forms of `add` and `multiply` stay in `MatrixBinary`.
    """

    @staticmethod
    def get(
        name: str,
        operands: list[str],
    ) -> tuple[str, OperatorProfile]:
        """Build the named VARIADIC operator over a list of matrix expressions.

        `name` is the operator name as the platform spells it, `operands` are
        two or more matrix field ids or expressions.

        Returns a tuple of (expression, profile) where expression is the
        FASTEXPR string and profile contains category, name, and config.
        """
        builders={
            "add": Variadic.add_,
            "max": Variadic.max_,
            "min": Variadic.min_,
            "multiply": Variadic.multiply_,
        }
        if name not in builders:
            raise ValueError(f"Unknown VARIADIC operator: {name}")
        if len(operands) < 2:
            raise ValueError(
                f"{name} needs at least 2 operands, got {len(operands)}."
            )
        return builders[name](operands)

    @staticmethod
    def replicate(
        profile: OperatorProfile,
        operands: list[str],
    ) -> tuple[str, OperatorProfile]:
        """Rebuild the call `profile` describes over `operands`, in that order."""
        return Variadic.get(profile["name"], operands)

    @staticmethod
    def _profile(
        name: str,
        config: dict[str, ConfigValue],
        expression: str,
        implicit: list[ImplicitProfile] | None = None,
    ) -> tuple[str, OperatorProfile]:
        """Assemble the expression and profile of one built operator call.

        `config` holds the arguments that are not matrix fields and that the
        draw produced. For VARIADIC, config is always empty since no parameters
        are sampled.

        `implicit` lists the operator calls this one brings along on its own.

        Returns a tuple of (expression, profile).
        """
        profile: OperatorProfile={
            "category": "VARIADIC",
            "name": name,
            "config": config,
            "implicit": implicit or [],
        }
        return (expression, profile)

    @staticmethod
    def add_(operands: list[str]) -> tuple[str, OperatorProfile]:
        """Build the `add` FASTEXPR over two or more matrix fields.

        `filter=true` treats NaN as 0 before summing, as in `MatrixBinary.add`.
        """
        return Variadic._profile(
            "add", {}, f"add({', '.join(operands)}, filter=true)"
        )

    @staticmethod
    def multiply_(operands: list[str]) -> tuple[str, OperatorProfile]:
        """Build the `multiply` FASTEXPR over two or more matrix fields.

        `filter=true` treats NaN as 1 before multiplying, as in `MatrixBinary.multiply`.
        """
        return Variadic._profile(
            "multiply", {}, f"multiply({', '.join(operands)}, filter=true)"
        )

    @staticmethod
    def max_(operands: list[str]) -> tuple[str, OperatorProfile]:
        """Build the `max` FASTEXPR over two or more matrix fields."""
        return Variadic._profile(
            "max", {}, f"max({', '.join(operands)})"
        )

    @staticmethod
    def min_(operands: list[str]) -> tuple[str, OperatorProfile]:
        """Build the `min` FASTEXPR over two or more matrix fields."""
        return Variadic._profile(
            "min", {}, f"min({', '.join(operands)})"
        )


class MatrixUnary:
    """The MATRIX_UNARY operators: one matrix field in, one matrix out.

    Every operator in this bucket consumes exactly one matrix field and
    returns a matrix, so one class holds all of them.

    The numeric arguments the platform takes alongside the field are drawn
    at random when the caller leaves them out, and each draw sits on its
    own entropy stream so adding an argument later never shifts the value
    an existing draw produces.
    """

    # The rolling window the time-series operators run over, in days. 252 is the
    # longest lookback a year of trading days covers. Minimum 3 (platform constraint).
    WINDOW_DAYS=(3, 252)

    # The entropy streams the drawn arguments sit on. Each kind of argument gets
    # its own stream, so drawing one never shifts the value another produces.
    #
    # The numbers are unique across the whole module: a stream is the second
    # coordinate of the entropy, so two draws that share one share their whole
    # random sequence, and with one seed the two would be the same number every
    # time, drawn from two different ranges.
    WINDOW_STREAM=10
    KTH_ELEMENT_K_STREAM=11
    WINSORIZE_STD_STREAM=12
    DRIVER_STREAM=13
    DENSE_STREAM=14
    HUMP_STREAM=15
    NORMALIZE_USE_STD_STREAM=16
    NORMALIZE_LIMIT_STREAM=17
    QUANTILE_SIGMA_STREAM=18
    RANK_RATE_STREAM=19
    SCALE_BOOK_STREAM=20
    SCALE_LONG_STREAM=21
    SCALE_SHORT_STREAM=22
    TAIL_LOWER_STREAM=23
    TAIL_UPPER_STREAM=24
    TAIL_NEWVAL_STREAM=25
    TS_BACKFILL_K_STREAM=26
    TS_RETURNS_MODE_STREAM=27
    TS_TARGET_TVR_LAMBDA_MIN_STREAM=28
    TS_TARGET_TVR_LAMBDA_MAX_STREAM=29
    TS_TARGET_TVR_TARGET_STREAM=30
    WINSORIZE_WINDOW_STREAM=31

    # The streams of the four arguments `trade_when` draws.
    TRADE_WHEN_T1_STREAM=32
    TRADE_WHEN_T2_STREAM=33
    TRADE_WHEN_D1_STREAM=34
    TRADE_WHEN_D2_STREAM=35

    # The probability distributions `quantile` and `ts_quantile` map the ranks onto.
    DRIVERS=("gaussian", "cauchy", "uniform")

    # The ranks `kth_element` takes, and the values each rank makes it ignore.
    KTH_ELEMENT_KS=(1, 2)
    KTH_ELEMENT_IGNORE={1: "NaN", 2: "NaN 0"}

    # The book sizes `scale` targets, in platform units.
    SCALE_BOOK_SIZES=(1, 10)

    @staticmethod
    def get(
        name: str,
        x: str,
        *,
        distribution: Literal["uniform", "balanced"]="uniform",
        d: int | None=None,
    ) -> tuple[str, OperatorProfile]:
        """Build the named MATRIX_UNARY operator.

        `name` is the operator name as the platform spells it, `x` is one
        matrix field id.

        The numeric arguments the platform takes alongside the field are
        drawn at random, so two calls with the same name differ in their
        parameters.

        `distribution` picks how windowed parameters are drawn: "uniform"
        gives every length the same probability, "balanced" gives each of
        the five horizon buckets the same probability instead.

        `d`, when given, is the rolling window every windowed builder in
        this call runs over, instead of each drawing its own. Only builders
        with a `d` parameter take it; `winsorize` (`window`), `trade_when`
        (`d1`/`d2`) and the `ts_target_tvr_*` pair keep drawing their own.

        Returns a tuple of (expression, profile) where expression is the
        FASTEXPR string and profile contains category, name, and config.
        """
        builders: dict[str, Callable[..., tuple[str, OperatorProfile]]]={
            "abs": MatrixUnary.abs_,
            "days_from_last_change": MatrixUnary.days_from_last_change,
            "hump": MatrixUnary.hump,
            "inverse": MatrixUnary.inverse,
            "kth_element": MatrixUnary.kth_element,
            "last_diff_value": MatrixUnary.last_diff_value,
            "log": MatrixUnary.log,
            "normalize": MatrixUnary.normalize,
            "pasteurize": MatrixUnary.pasteurize,
            "quantile": MatrixUnary.quantile,
            "rank": MatrixUnary.rank,
            "reverse": MatrixUnary.reverse,
            "scale": MatrixUnary.scale,
            "sign": MatrixUnary.sign,
            "sqrt": MatrixUnary.sqrt,
            "tail": MatrixUnary.tail,
            "trade_when": MatrixUnary.trade_when,
            "ts_arg_max": MatrixUnary.ts_arg_max,
            "ts_arg_min": MatrixUnary.ts_arg_min,
            "ts_av_diff": MatrixUnary.ts_av_diff,
            "ts_backfill": MatrixUnary.ts_backfill,
            "ts_count_nans": MatrixUnary.ts_count_nans,
            "ts_decay_linear": MatrixUnary.ts_decay_linear,
            "ts_delay": MatrixUnary.ts_delay,
            "ts_delta": MatrixUnary.ts_delta,
            "ts_ir": MatrixUnary.ts_ir,
            "ts_kurtosis": MatrixUnary.ts_kurtosis,
            "ts_max_diff": MatrixUnary.ts_max_diff,
            "ts_mean": MatrixUnary.ts_mean,
            "ts_product": MatrixUnary.ts_product,
            "ts_quantile": MatrixUnary.ts_quantile,
            "ts_rank": MatrixUnary.ts_rank,
            "ts_returns": MatrixUnary.ts_returns,
            "ts_scale": MatrixUnary.ts_scale,
            "ts_std_dev": MatrixUnary.ts_std_dev,
            "ts_sum": MatrixUnary.ts_sum,
            "ts_target_tvr_decay": MatrixUnary.ts_target_tvr_decay,
            "ts_target_tvr_hump": MatrixUnary.ts_target_tvr_hump,
            "ts_zscore": MatrixUnary.ts_zscore,
            "winsorize": MatrixUnary.winsorize,
            "zscore": MatrixUnary.zscore,
        }
        builder=builders[name]
        # Operators that take a window parameter accept distribution; others ignore it.
        if name.startswith("ts_") or name in ("kth_element", "last_diff_value", "tail", "trade_when", "winsorize"):
            if d is not None and name not in ("trade_when", "ts_target_tvr_decay", "ts_target_tvr_hump", "winsorize"):
                return builder(x, d=d, distribution=distribution)
            return builder(x, distribution=distribution)
        return builder(x)

    # `config` records some arguments under the platform's own spelling, which
    # is not the builder's parameter name.
    CONFIG_PARAMETER={
        "useStd": "use_std",
        "lookback": "d",
        "scale": "book_size",
        "longscale": "long_scale",
        "shortscale": "short_scale",
    }

    @staticmethod
    def replicate(profile: OperatorProfile, x: str) -> tuple[str, OperatorProfile]:
        """Rebuild the call `profile` describes over `x`.

        Every argument the original call drew sits in `profile["config"]`, so
        nothing is drawn again: the same profile and operand give the same
        expression.
        """
        name=profile["name"]
        # `kth_element` records `ignore` next to `k`, but `ignore` is a function
        # of `k`: the builder derives it, so it is not a parameter.
        config={
            MatrixUnary.CONFIG_PARAMETER.get(key, key): value
            for key, value in profile["config"].items()
            if not (name=="kth_element" and key=="ignore")
        }
        builder=getattr(MatrixUnary, "abs_" if name=="abs" else name)
        return builder(x, **config)

    @staticmethod
    def _profile(
        name: str,
        config: dict[str, ConfigValue],
        expression: str,
        implicit: list[ImplicitProfile] | None = None,
    ) -> tuple[str, OperatorProfile]:
        """Assemble the expression and profile of one built operator call.

        `config` holds the arguments that are not matrix fields and that the
        draw produced — the window `d`, boolean flags, and numeric parameters.
        The arguments fixed by the operator itself are not listed: they do not
        change with the seed, so they are not needed to replay the call.

        `implicit` lists the operator calls this one brings along on its own.

        Returns a tuple of (expression, profile).
        """
        profile: OperatorProfile={
            "category": "MATRIX_UNARY",
            "name": name,
            "config": config,
            "implicit": implicit or [],
        }
        return (expression, profile)

    @staticmethod
    def abs_(x: str) -> tuple[str, OperatorProfile]:
        """Build the `abs` FASTEXPR over one matrix field id."""
        return MatrixUnary._profile("abs", {}, f"abs({x})")

    @staticmethod
    def days_from_last_change(x: str) -> tuple[str, OperatorProfile]:
        """Build the `days_from_last_change` FASTEXPR over one matrix field id."""
        return MatrixUnary._profile(
            "days_from_last_change", {}, f"days_from_last_change({x})"
        )

    @staticmethod
    def hump(
        x: str,
        hump: float | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `hump` FASTEXPR over one matrix field id."""
        if hump is None:
            hump=FloatSampler.sample((0.0, 1.0), None, stream=MatrixUnary.HUMP_STREAM, distribution=distribution)
        return MatrixUnary._profile(
            "hump", {"hump": hump}, f"hump({x}, hump={hump:.4f})"
        )

    @staticmethod
    def inverse(x: str) -> tuple[str, OperatorProfile]:
        """Build the `inverse` FASTEXPR over one matrix field id."""
        return MatrixUnary._profile("inverse", {}, f"inverse({x})")

    @staticmethod
    def kth_element(
        x: str,
        d: int | None=None,
        k: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `kth_element` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        if k is None:
            k=IntegerSampler.sample(
                MatrixUnary.KTH_ELEMENT_KS, None, MatrixUnary.KTH_ELEMENT_K_STREAM, distribution="uniform"
            )
        ignore=MatrixUnary.KTH_ELEMENT_IGNORE[k]
        return MatrixUnary._profile(
            "kth_element",
            {"d": d, "k": k, "ignore": ignore},
            f"kth_element({x}, {d}, k={k}, ignore='{ignore}')",
        )

    @staticmethod
    def last_diff_value(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `last_diff_value` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile(
            "last_diff_value", {"d": d}, f"last_diff_value({x}, {d})"
        )

    @staticmethod
    def log(x: str) -> tuple[str, OperatorProfile]:
        """Build the `log` FASTEXPR over one matrix field id."""
        return MatrixUnary._profile("log", {}, f"log({x})")

    @staticmethod
    def normalize(
        x: str,
        use_std: bool | None=None,
        limit: float | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `normalize` FASTEXPR over one matrix field id."""
        if use_std is None:
            use_std=bool(
                IntegerSampler.sample((0, 1), None, MatrixUnary.NORMALIZE_USE_STD_STREAM, distribution="uniform")
            )
        if limit is None:
            limit=FloatSampler.sample(seed=None, stream=MatrixUnary.NORMALIZE_LIMIT_STREAM, distribution=distribution)
        return MatrixUnary._profile(
            "normalize",
            {"useStd": use_std, "limit": limit},
            f"normalize({x}, useStd={'true' if use_std else 'false'}, limit={limit:.4f})",
        )

    @staticmethod
    def pasteurize(x: str) -> tuple[str, OperatorProfile]:
        """Build the `pasteurize` FASTEXPR over one matrix field id."""
        return MatrixUnary._profile("pasteurize", {}, f"pasteurize({x})")

    @staticmethod
    def quantile(
        x: str,
        driver: str | None=None,
        sigma: float | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `quantile` FASTEXPR over one matrix field id."""
        if driver is None:
            driver=MatrixUnary.DRIVERS[
                IntegerSampler.sample(
                    (0, len(MatrixUnary.DRIVERS) - 1), None, MatrixUnary.DRIVER_STREAM, distribution="uniform"
                )
            ]
        if sigma is None:
            sigma=FloatSampler.sample(seed=None, stream=MatrixUnary.QUANTILE_SIGMA_STREAM, distribution=distribution)
        return MatrixUnary._profile(
            "quantile",
            {"driver": driver, "sigma": sigma},
            f"quantile({x}, driver='{driver}', sigma={sigma:.4f})",
        )

    @staticmethod
    def rank(
        x: str,
        rate: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="uniform"
    ) -> tuple[str, OperatorProfile]:
        """Build the `rank` FASTEXPR over one matrix field id."""
        if rate is None:
            rate=IntegerSampler.sample((0, 2), None, MatrixUnary.RANK_RATE_STREAM, distribution=distribution)
        return MatrixUnary._profile("rank", {"rate": rate}, f"rank({x}, rate={rate})")

    @staticmethod
    def reverse(x: str) -> tuple[str, OperatorProfile]:
        """Build the `reverse` FASTEXPR over one matrix field id."""
        return MatrixUnary._profile("reverse", {}, f"reverse({x})")

    @staticmethod
    def scale(
        x: str,
        book_size: int | None=None,
        long_scale: int | None=None,
        short_scale: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="uniform"
    ) -> tuple[str, OperatorProfile]:
        """Build the `scale` FASTEXPR over one matrix field id."""
        if book_size is None:
            book_size=IntegerSampler.sample(
                MatrixUnary.SCALE_BOOK_SIZES, None, MatrixUnary.SCALE_BOOK_STREAM, distribution=distribution
            )
        if long_scale is None:
            long_scale=IntegerSampler.sample(
                MatrixUnary.SCALE_BOOK_SIZES, None, MatrixUnary.SCALE_LONG_STREAM, distribution=distribution
            )
        if short_scale is None:
            short_scale=IntegerSampler.sample(
                MatrixUnary.SCALE_BOOK_SIZES, None, MatrixUnary.SCALE_SHORT_STREAM, distribution=distribution
            )
        return MatrixUnary._profile(
            "scale",
            {"scale": book_size, "longscale": long_scale, "shortscale": short_scale},
            f"scale({x}, scale={book_size}, longscale={long_scale}, shortscale={short_scale})",
        )

    @staticmethod
    def sign(x: str) -> tuple[str, OperatorProfile]:
        """Build the `sign` FASTEXPR over one matrix field id."""
        return MatrixUnary._profile("sign", {}, f"sign({x})")

    @staticmethod
    def sqrt(x: str) -> tuple[str, OperatorProfile]:
        """Build the `sqrt` FASTEXPR over one matrix field id.

        The platform's `sqrt` is undefined on a negative input, so the builder
        returns the signed form: a positive input is square-rooted, and a
        negative one keeps its sign.
        """
        return MatrixUnary._profile(
            "sqrt",
            {},
            f"if_else({x} >= 0, sqrt({x}), sign({x})*sqrt(abs({x})))",
            implicit_profile(["if_else", "sign", "sqrt", "abs"]),
        )

    @staticmethod
    def tail(
        x: str,
        d: int | None=None,
        lower: float | None=None,
        upper: float | None=None,
        newval: float | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `tail` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        if lower is None:
            lower=FloatSampler.sample((0.0, 0.7), None, MatrixUnary.TAIL_LOWER_STREAM, distribution=distribution)
        if upper is None:
            upper=FloatSampler.sample((0.3, 1.0), None, MatrixUnary.TAIL_UPPER_STREAM, distribution=distribution)
        if newval is None:
            newval=FloatSampler.sample((0.0, 1.0), None, MatrixUnary.TAIL_NEWVAL_STREAM, distribution=distribution)
        lower, upper=min(lower, upper), max(lower, upper)
        return MatrixUnary._profile(
            "tail",
            {"d": d, "lower": lower, "upper": upper, "newval": newval},
            f"tail(ts_rank({x}, {d}), lower={lower:.4f}, upper={upper:.4f}, newval={newval:.4f})",
            implicit_profile(["ts_rank"]),
        )

    @staticmethod
    def trade_when(
        x: str,
        t1: float | None=None,
        t2: float | None=None,
        d1: int | None=None,
        d2: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced",
    ) -> tuple[str, OperatorProfile]:
        """Build the `trade_when` expression over one matrix field id.

        Trigger is `ts_rank(x, d1) > t1`, value is `x`, exit is `abs(ts_zscore(x, d2)) < t2`.
        Any of t1, t2, d1, d2 left as None is drawn with `distribution`: t1 and t2 from
        [0, 0.1], d1 and d2 independently from [60, 252].
        """
        if t1 is None:
            t1=FloatSampler.sample((0.0, 0.1), None, MatrixUnary.TRADE_WHEN_T1_STREAM, distribution=distribution)
        if t2 is None:
            t2=FloatSampler.sample((0.0, 0.1), None, MatrixUnary.TRADE_WHEN_T2_STREAM, distribution=distribution)
        if d1 is None:
            d1=IntegerSampler.sample((60, 252), None, MatrixUnary.TRADE_WHEN_D1_STREAM, distribution=distribution)
        if d2 is None:
            d2=IntegerSampler.sample((60, 252), None, MatrixUnary.TRADE_WHEN_D2_STREAM, distribution=distribution)
        return MatrixUnary._profile(
            "trade_when",
            {"t1": t1, "t2": t2, "d1": d1, "d2": d2},
            f"trade_when(ts_rank({x}, {d1}) > {t1}, {x}, abs(ts_zscore({x}, {d2})) < {t2})",
            implicit_profile(["ts_rank", "ts_zscore", "abs"]),
        )

    @staticmethod
    def ts_arg_max(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_arg_max` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_arg_max", {"d": d}, f"ts_arg_max({x}, {d})")

    @staticmethod
    def ts_arg_min(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_arg_min` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_arg_min", {"d": d}, f"ts_arg_min({x}, {d})")

    @staticmethod
    def ts_av_diff(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_av_diff` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_av_diff", {"d": d}, f"ts_av_diff({x}, {d})")

    @staticmethod
    def ts_backfill(
        x: str,
        d: int | None=None,
        k: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_backfill` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        if k is None:
            k=IntegerSampler.sample((1, 5), None, MatrixUnary.TS_BACKFILL_K_STREAM, distribution=distribution)
        return MatrixUnary._profile(
            "ts_backfill", {"lookback": d, "k": k}, f"ts_backfill({x}, lookback={d}, k={k})"
        )

    @staticmethod
    def ts_count_nans(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_count_nans` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile(
            "ts_count_nans", {"d": d}, f"ts_count_nans({x}, {d})"
        )

    @staticmethod
    def ts_decay_linear(
        x: str,
        d: int | None=None,
        dense: bool | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_decay_linear` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        if dense is None:
            dense=bool(IntegerSampler.sample((0, 1), None, MatrixUnary.DENSE_STREAM, distribution="uniform"))
        return MatrixUnary._profile(
            "ts_decay_linear",
            {"d": d, "dense": dense},
            f"ts_decay_linear({x}, {d}, dense={'true' if dense else 'false'})",
        )

    @staticmethod
    def ts_delay(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_delay` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_delay", {"d": d}, f"ts_delay({x}, {d})")

    @staticmethod
    def ts_delta(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_delta` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_delta", {"d": d}, f"ts_delta({x}, {d})")

    @staticmethod
    def ts_ir(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_ir` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_ir", {"d": d}, f"ts_ir({x}, {d})")

    @staticmethod
    def ts_kurtosis(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_kurtosis` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_kurtosis", {"d": d}, f"ts_kurtosis({x}, {d})")

    @staticmethod
    def ts_max_diff(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_max_diff` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_max_diff", {"d": d}, f"ts_max_diff({x}, {d})")

    @staticmethod
    def ts_mean(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_mean` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_mean", {"d": d}, f"ts_mean({x}, {d})")

    @staticmethod
    def ts_product(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_product` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_product", {"d": d}, f"ts_product({x}, {d})")

    @staticmethod
    def ts_quantile(
        x: str,
        d: int | None=None,
        driver: str | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_quantile` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        if driver is None:
            driver=MatrixUnary.DRIVERS[
                IntegerSampler.sample(
                    (0, len(MatrixUnary.DRIVERS) - 1), None, MatrixUnary.DRIVER_STREAM, distribution="uniform"
                )
            ]
        return MatrixUnary._profile(
            "ts_quantile",
            {"d": d, "driver": driver},
            f"ts_quantile({x}, {d}, driver='{driver}')",
        )

    @staticmethod
    def ts_rank(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_rank` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_rank", {"d": d}, f"ts_rank({x}, {d})")

    @staticmethod
    def ts_returns(
        x: str,
        d: int | None=None,
        mode: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_returns` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        if mode is None:
            mode=IntegerSampler.sample((1, 2), None, MatrixUnary.TS_RETURNS_MODE_STREAM, distribution="uniform")
        return MatrixUnary._profile(
            "ts_returns", {"d": d, "mode": mode}, f"ts_returns({x}, {d}, mode={mode})"
        )

    @staticmethod
    def ts_scale(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_scale` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_scale", {"d": d}, f"ts_scale({x}, {d})")

    @staticmethod
    def ts_std_dev(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_std_dev` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_std_dev", {"d": d}, f"ts_std_dev({x}, {d})")

    @staticmethod
    def ts_sum(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_sum` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_sum", {"d": d}, f"ts_sum({x}, {d})")

    @staticmethod
    def ts_target_tvr_decay(
        x: str,
        lambda_min: float | None=None,
        lambda_max: float | None=None,
        target_tvr: float | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_target_tvr_decay` FASTEXPR over one matrix field id."""
        if lambda_min is None:
            lambda_min=FloatSampler.sample(
                (0.0, 0.7), None, MatrixUnary.TS_TARGET_TVR_LAMBDA_MIN_STREAM, distribution=distribution
            )
        if lambda_max is None:
            lambda_max=FloatSampler.sample(
                (0.3, 1.0), None, MatrixUnary.TS_TARGET_TVR_LAMBDA_MAX_STREAM, distribution=distribution
            )
        if target_tvr is None:
            target_tvr=FloatSampler.sample(
                (0.1, 0.4), None, MatrixUnary.TS_TARGET_TVR_TARGET_STREAM, distribution=distribution
            )
        lambda_min, lambda_max=min(lambda_min, lambda_max), max(lambda_min, lambda_max)
        return MatrixUnary._profile(
            "ts_target_tvr_decay",
            {"lambda_min": lambda_min, "lambda_max": lambda_max, "target_tvr": target_tvr},
            f"ts_target_tvr_decay({x}, lambda_min={lambda_min:.4f}, lambda_max={lambda_max:.4f}, target_tvr={target_tvr:.4f})",
        )

    @staticmethod
    def ts_target_tvr_hump(
        x: str,
        lambda_min: float | None=None,
        lambda_max: float | None=None,
        target_tvr: float | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_target_tvr_hump` FASTEXPR over one matrix field id."""
        if lambda_min is None:
            lambda_min=FloatSampler.sample(
                (0.0, 0.7), None, MatrixUnary.TS_TARGET_TVR_LAMBDA_MIN_STREAM, distribution=distribution
            )
        if lambda_max is None:
            lambda_max=FloatSampler.sample(
                (0.3, 1.0), None, MatrixUnary.TS_TARGET_TVR_LAMBDA_MAX_STREAM, distribution=distribution
            )
        if target_tvr is None:
            target_tvr=FloatSampler.sample(
                (0.1, 0.6), None, MatrixUnary.TS_TARGET_TVR_TARGET_STREAM, distribution=distribution
            )
        lambda_min, lambda_max=min(lambda_min, lambda_max), max(lambda_min, lambda_max)
        return MatrixUnary._profile(
            "ts_target_tvr_hump",
            {"lambda_min": lambda_min, "lambda_max": lambda_max, "target_tvr": target_tvr},
            f"ts_target_tvr_hump({x}, lambda_min={lambda_min:.4f}, lambda_max={lambda_max:.4f}, target_tvr={target_tvr:.4f})",
        )

    @staticmethod
    def ts_zscore(
        x: str,
        d: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `ts_zscore` FASTEXPR over one matrix field id."""
        if d is None:
            d=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile("ts_zscore", {"d": d}, f"ts_zscore({x}, {d})")

    @staticmethod
    def winsorize(
        x: str,
        std: float | None=None,
        window: int | None=None,
        *,
        distribution: Literal["uniform", "balanced"]="balanced"
    ) -> tuple[str, OperatorProfile]:
        """Build the `winsorize` FASTEXPR over one matrix field id."""
        if std is None:
            std=FloatSampler.sample(
                (0.01, 0.2), None, MatrixUnary.WINSORIZE_STD_STREAM, distribution=distribution
            )
        if window is None:
            window=IntegerSampler.sample(
                MatrixUnary.WINDOW_DAYS,
                None,
                MatrixUnary.WINSORIZE_WINDOW_STREAM,
                distribution=distribution,
            )
        return MatrixUnary._profile(
            "winsorize",
            {"std": std, "window": window},
            f"winsorize(ts_rank({x},{window}), std={std:.4f})",
            implicit_profile(["ts_rank"]),
        )

    @staticmethod
    def zscore(x: str) -> tuple[str, OperatorProfile]:
        """Build the `zscore` FASTEXPR over one matrix field id."""
        return MatrixUnary._profile("zscore", {}, f"zscore({x})")


class Vector:
    """The VECTOR operators: one matrix field in, one scalar out.

    Every operator in this bucket consumes exactly one matrix field and
    returns a scalar by reducing cross-sectional. No sampled parameters.
    """

    @staticmethod
    def get(
        name: str,
        x: str,
    ) -> tuple[str, OperatorProfile]:
        """Build the named VECTOR operator.

        `name` is the operator name as the platform spells it, `x` is one
        matrix field id.

        Returns a tuple of (expression, profile) where expression is the
        FASTEXPR string and profile contains category, name, and config.
        """
        builders={
            "vec_avg": Vector.vec_avg,
            "vec_count": Vector.vec_count,
            "vec_max": Vector.vec_max,
            "vec_min": Vector.vec_min,
            "vec_range": Vector.vec_range,
            "vec_stddev": Vector.vec_stddev,
            "vec_sum": Vector.vec_sum,
        }
        if name not in builders:
            raise ValueError(f"Unknown VECTOR operator: {name}")
        return builders[name](x)

    @staticmethod
    def replicate(profile: OperatorProfile, x: str) -> tuple[str, OperatorProfile]:
        """Rebuild the call `profile` describes over `x`. VECTOR draws nothing."""
        return Vector.get(profile["name"], x)

    @staticmethod
    def _profile(
        name: str,
        config: dict[str, ConfigValue],
        expression: str,
        implicit: list[ImplicitProfile] | None = None,
    ) -> tuple[str, OperatorProfile]:
        """Assemble the expression and profile of one built operator call.

        `config` holds the arguments that are not matrix fields and that the
        draw produced. For VECTOR, config is always empty since no parameters
        are sampled.

        `implicit` lists the operator calls this one brings along on its own.

        Returns a tuple of (expression, profile).
        """
        profile: OperatorProfile={
            "category": "VECTOR",
            "name": name,
            "config": config,
            "implicit": implicit or [],
        }
        return (expression, profile)

    @staticmethod
    def vec_avg(x: str) -> tuple[str, OperatorProfile]:
        """Build the `vec_avg` FASTEXPR over one matrix field."""
        return Vector._profile("vec_avg", {}, f"vec_avg({x})")

    @staticmethod
    def vec_count(x: str) -> tuple[str, OperatorProfile]:
        """Build the `vec_count` FASTEXPR over one matrix field."""
        return Vector._profile("vec_count", {}, f"vec_count({x})")

    @staticmethod
    def vec_max(x: str) -> tuple[str, OperatorProfile]:
        """Build the `vec_max` FASTEXPR over one matrix field."""
        return Vector._profile("vec_max", {}, f"vec_max({x})")

    @staticmethod
    def vec_min(x: str) -> tuple[str, OperatorProfile]:
        """Build the `vec_min` FASTEXPR over one matrix field."""
        return Vector._profile("vec_min", {}, f"vec_min({x})")

    @staticmethod
    def vec_range(x: str) -> tuple[str, OperatorProfile]:
        """Build the `vec_range` FASTEXPR over one matrix field."""
        return Vector._profile("vec_range", {}, f"rank(vec_range({x}))")

    @staticmethod
    def vec_stddev(x: str) -> tuple[str, OperatorProfile]:
        """Build the `vec_stddev` FASTEXPR over one matrix field."""
        return Vector._profile("vec_stddev", {}, f"vec_stddev({x})")

    @staticmethod
    def vec_sum(x: str) -> tuple[str, OperatorProfile]:
        """Build the `vec_sum` FASTEXPR over one matrix field."""
        return Vector._profile("vec_sum", {}, f"vec_sum({x})")


class Group:
    """The GROUP operators: bucket and group aggregation operations.

    This class builds GROUP operators with randomized bucket parameters
    (min, max, step) and boolean flags (skipBoth, NaNGroup), each drawn on
    its own entropy stream for reproducibility.
    """

    # Entropy streams for bucket parameters and boolean flags.
    #
    # The numbers are unique across the whole module: a stream is the second
    # coordinate of the entropy, so two draws that share one share their whole
    # random sequence, and with one seed the two would be the same number every
    # time, drawn from two different ranges.
    BUCKET_MIN_STREAM = 40
    BUCKET_MAX_STREAM = 41
    BUCKET_STEP_STREAM = 42
    SKIP_BOTH_STREAM = 43
    NAN_GROUP_STREAM = 44

    # The stream of each operator's own `mode`, and of the arguments the
    # operators draw besides their mode.
    BACKFILL_D_STREAM = 45
    BACKFILL_STD_STREAM = 46
    BACKFILL_WINDOW_STREAM = 47
    BACKFILL_MODE_STREAM = 48
    COUNT_MODE_STREAM = 49
    MEAN_MODE_STREAM = 50
    MEAN_WEIGHT_MODE_STREAM = 51
    NEUTRALIZE_MODE_STREAM = 52
    RANK_MODE_STREAM = 53
    SCALE_MODE_STREAM = 54
    STD_DEV_MODE_STREAM = 55
    SUM_MODE_STREAM = 56
    ZSCORE_MODE_STREAM = 57

    # Range bounds for bucket parameters
    BUCKET_MIN_RANGE = (0.0, 0.8)
    BUCKET_MAX_RANGE = (0.2, 1.0)
    BUCKET_STEP_RANGE = (0.02, 0.15)

    @staticmethod
    def get(
        name: str,
        x: str,
        group: str,
        *,
        weight_mode: int | None = None,
        mode: int | None = None,
        d: int | None = None,
        std: float | None = None,
        window: int | None = None,
        bucket_range: tuple[float, float, float] | None = None,
        skip_both: int | None = None,
        nan_group: int | None = None,
        distribution: Literal["uniform", "balanced"] = "balanced",
    ) -> tuple[str, OperatorProfile]:
        """Build the named GROUP operator.

        `name` is the operator name, `x` is the field, `group` is the grouping
        field. For `group_mean`, `weight_mode` controls the weight expression.
        Numeric parameters are drawn at random when left out, each on its own
        entropy stream.

        Returns a tuple of (expression, profile).
        """
        builders: dict[str, Callable[..., tuple[str, OperatorProfile]]] = {
            "group_backfill": Group.group_backfill,
            "group_count": Group.group_count,
            "group_mean": Group.group_mean,
            "group_neutralize": Group.group_neutralize,
            "group_rank": Group.group_rank,
            "group_scale": Group.group_scale,
            "group_std_dev": Group.group_std_dev,
            "group_sum": Group.group_sum,
            "group_zscore": Group.group_zscore,
        }
        builder = builders[name]
        if name == "group_mean":
            return builder(
                x, group,
                mode=mode, weight_mode=weight_mode,
                bucket_range=bucket_range, skip_both=skip_both, nan_group=nan_group,
                distribution=distribution
            )
        else:
            return builder(
                x, group,
                mode=mode, d=d, std=std, window=window,
                bucket_range=bucket_range, skip_both=skip_both, nan_group=nan_group,
                distribution=distribution
            )

    @staticmethod
    def replicate(
        profile: OperatorProfile,
        x: str,
        group: str,
    ) -> tuple[str, OperatorProfile]:
        """Rebuild the call `profile` describes over `x`, grouped by `group`.

        Every argument the original call drew sits in `profile["config"]`, so
        nothing is drawn again. The flags are recorded as the strings the
        expression carries ("True"/"False") and the builder takes them as 0/1;
        `std` is recorded as the two-decimal string the expression carries.
        `bucket_range` is only recorded for modes 3-5, the modes that render it;
        the other modes never read it.
        """
        recorded = profile["config"]

        def _int(key: str) -> int | None:
            value = recorded.get(key)
            return value if isinstance(value, int) else None

        bucket = recorded.get("bucket_range")
        bucket_range = (bucket[0], bucket[1], bucket[2]) if isinstance(bucket, list) and len(bucket) == 3 else None
        std_recorded = recorded.get("std")
        std = float(std_recorded) if isinstance(std_recorded, int | float | str) else None
        return Group.get(
            profile["name"], x, group,
            weight_mode=_int("weight_mode"),
            mode=_int("mode"),
            d=_int("d"),
            std=std,
            window=_int("window"),
            bucket_range=bucket_range,
            skip_both=int(recorded.get("skip_both") == "True"),
            nan_group=int(recorded.get("nan_group") == "True"),
        )

    @staticmethod
    def _profile(
        name: str,
        config: dict[str, ConfigValue],
        expression: str,
        implicit: list[ImplicitProfile] | None = None,
    ) -> tuple[str, OperatorProfile]:
        """Assemble the expression and profile of one built operator call."""
        profile: OperatorProfile = {
            "category": "GROUP",
            "name": name,
            "config": config,
            "implicit": implicit or [],
        }
        return (expression, profile)

    @staticmethod
    def _sample_bucket_params(
        bucket_range: tuple[float, float, float] | None,
        distribution: Literal["uniform", "balanced"],
    ) -> tuple[float, float, float]:
        """Sample or unpack bucket range parameters.

        Returns (bucket_min, bucket_max, bucket_step) with min < max guaranteed.
        """
        if bucket_range is None:
            bucket_min = FloatSampler.sample(Group.BUCKET_MIN_RANGE, None, Group.BUCKET_MIN_STREAM, distribution=distribution)
            bucket_max = FloatSampler.sample(Group.BUCKET_MAX_RANGE, None, Group.BUCKET_MAX_STREAM, distribution=distribution)
            bucket_step = FloatSampler.sample(Group.BUCKET_STEP_RANGE, None, Group.BUCKET_STEP_STREAM, distribution=distribution)
            bucket_min, bucket_max = min(bucket_min, bucket_max), max(bucket_min, bucket_max)
        else:
            bucket_min, bucket_max, bucket_step = bucket_range
        return bucket_min, bucket_max, bucket_step

    @staticmethod
    def _sample_flags(
        skip_both: int | None,
        nan_group: int | None,
    ) -> tuple[str, str]:
        """Sample or unpack boolean flags and convert to string representation."""
        if skip_both is None:
            skip_both = IntegerSampler.sample((0, 1), None, Group.SKIP_BOTH_STREAM, distribution="uniform")
        if nan_group is None:
            nan_group = IntegerSampler.sample((0, 1), None, Group.NAN_GROUP_STREAM, distribution="uniform")

        skip_both_bool = "True" if skip_both == 1 else "False"
        nan_group_bool = "True" if nan_group == 1 else "False"
        return skip_both_bool, nan_group_bool

    @staticmethod
    def _implicit_by_mode(mode: int, weight_mode: int | None = None) -> list[str]:
        """The operator calls a group operator brings along, given its mode.

        Mode 1 groups by the field as it is. Mode 2 densifies it. Mode 3
        buckets the value into a quantile group. Mode 4 crosses that bucket
        with the platform's own group field, and mode 5 densifies the result.
        """
        if mode == 1:
            implicit = []
        elif mode == 2:
            implicit = ["densify"]
        elif mode == 3:
            implicit = ["densify", "bucket", "rank"]
        else:
            implicit = ["densify", "group_cartesian_product", "bucket", "rank"]
        # The weight of group_mean is one of five expressions, and the fifth is
        # a day counter rather than a field.
        if weight_mode == 5:
            implicit = implicit + ["ts_step"]
        return implicit

    @staticmethod
    def group_backfill(
        x: str,
        group: str,
        *,
        mode: int | None = None,
        d: int | None = None,
        std: float | None = None,
        window: int | None = None,
        bucket_range: tuple[float, float, float] | None = None,
        skip_both: int | None = None,
        nan_group: int | None = None,
        distribution: Literal["uniform", "balanced"] = "balanced",
    ) -> tuple[str, OperatorProfile]:
        """Build the `group_backfill` operator."""
        if d is None:
            d = IntegerSampler.sample((1, 252), None, Group.BACKFILL_D_STREAM, distribution=distribution)
        if std is None:
            std = FloatSampler.sample((0.01, 0.2), None, Group.BACKFILL_STD_STREAM, distribution=distribution)
        if window is None:
            window = IntegerSampler.sample((1, 252), None, Group.BACKFILL_WINDOW_STREAM, distribution=distribution)
        if mode is None:
            mode = IntegerSampler.sample((1, 4), None, Group.BACKFILL_MODE_STREAM, distribution="uniform")

        bucket_min, bucket_max, bucket_step = Group._sample_bucket_params(bucket_range, distribution)
        skip_both_bool, nan_group_bool = Group._sample_flags(skip_both, nan_group)

        _x = f"ts_rank({x}, {window})"

        config: dict[str, ConfigValue] = {"d": d, "std": f"{std:.2f}", "window": window, "mode": mode, "skip_both": skip_both_bool, "nan_group": nan_group_bool}
        if mode >= 3:
            config["bucket_range"] = [bucket_min, bucket_max, bucket_step]

        if mode == 2:
            expr = f"group_backfill({_x}, densify({group}), {d}, std = {std:.2f})"
        elif mode == 3:
            _group = f"bucket(rank({_x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool})"
            expr = f"group_backfill({_x}, densify({_group}), {d}, std = {std:.2f})"
        elif mode == 4:
            _group = f"group_cartesian_product(bucket(rank({_x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group})"
            expr = f"group_backfill({_x}, densify({_group}), {d}, std = {std:.2f})"
        elif mode == 5:
            _group = f"densify(group_cartesian_product(bucket(rank({_x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group}))"
            expr = f"group_backfill({_x}, {_group}, {d}, std = {std:.2f})"
        else:
            expr = f"group_backfill({_x}, {group}, {d}, std = {std:.2f})"

        return Group._profile(
            "group_backfill",
            config,
            expr,
            implicit_profile(["ts_rank"] + Group._implicit_by_mode(mode)),
        )

    @staticmethod
    def group_count(
        x: str,
        group: str,
        *,
        mode: int | None = None,
        bucket_range: tuple[float, float, float] | None = None,
        skip_both: int | None = None,
        nan_group: int | None = None,
        distribution: Literal["uniform", "balanced"] = "balanced",
        **kwargs,
    ) -> tuple[str, OperatorProfile]:
        """Build the `group_count` operator."""
        if mode is None:
            mode = IntegerSampler.sample((1, 4), None, Group.COUNT_MODE_STREAM, distribution="uniform")

        bucket_min, bucket_max, bucket_step = Group._sample_bucket_params(bucket_range, distribution)
        skip_both_bool, nan_group_bool = Group._sample_flags(skip_both, nan_group)

        config: dict[str, ConfigValue] = {"mode": mode, "skip_both": skip_both_bool, "nan_group": nan_group_bool}
        if mode >= 3:
            config["bucket_range"] = [bucket_min, bucket_max, bucket_step]

        if mode == 2:
            expr = f"group_count({x}, densify({group}))"
        elif mode == 3:
            _group = f"bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool})"
            expr = f"group_count({x}, densify({_group}))"
        elif mode == 4:
            _group = f"group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group})"
            expr = f"group_count({x}, densify({_group}))"
        elif mode == 5:
            _group = f"densify(group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group}))"
            expr = f"group_count({x}, {_group})"
        else:
            expr = f"group_count({x}, {group})"

        return Group._profile(
            "group_count",
            config,
            expr,
            implicit_profile(Group._implicit_by_mode(mode)),
        )

    @staticmethod
    def group_mean(
        x: str,
        group: str,
        *,
        mode: int | None = None,
        weight_mode: int | None = None,
        bucket_range: tuple[float, float, float] | None = None,
        skip_both: int | None = None,
        nan_group: int | None = None,
        distribution: Literal["uniform", "balanced"] = "balanced",
        **kwargs,
    ) -> tuple[str, OperatorProfile]:
        """Build the `group_mean` operator."""
        if mode is None:
            mode = IntegerSampler.sample((1, 4), None, Group.MEAN_MODE_STREAM, distribution="uniform")

        if weight_mode is None:
            weight_mode = IntegerSampler.sample((1, 5), None, Group.MEAN_WEIGHT_MODE_STREAM, distribution="uniform")

        weight_map = {
            1: "1",
            2: "cap",
            3: "volume",
            4: "volume/cap",
            5: "ts_step(1)",
        }
        weight = weight_map[weight_mode]

        bucket_min, bucket_max, bucket_step = Group._sample_bucket_params(bucket_range, distribution)
        skip_both_bool, nan_group_bool = Group._sample_flags(skip_both, nan_group)

        config: dict[str, ConfigValue] = {"mode": mode, "weight_mode": weight_mode, "skip_both": skip_both_bool, "nan_group": nan_group_bool}
        if mode >= 3:
            config["bucket_range"] = [bucket_min, bucket_max, bucket_step]
        if mode == 2:
            expr = f"group_mean({x}, {weight}, densify({group}))"
        elif mode == 3:
            _group = f"bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool})"
            expr = f"group_mean({x}, {weight}, densify({_group}))"
        elif mode == 4:
            _group = f"group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group})"
            expr = f"group_mean({x}, {weight}, densify({_group}))"
        elif mode == 5:
            _group = f"densify(group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group}))"
            expr = f"group_mean({x}, {weight}, {_group})"
        else:
            expr = f"group_mean({x}, {weight}, {group})"

        return Group._profile(
            "group_mean",
            config,
            expr,
            implicit_profile(Group._implicit_by_mode(mode, weight_mode)),
        )

    @staticmethod
    def group_neutralize(
        x: str,
        group: str,
        *,
        mode: int | None = None,
        bucket_range: tuple[float, float, float] | None = None,
        skip_both: int | None = None,
        nan_group: int | None = None,
        distribution: Literal["uniform", "balanced"] = "balanced",
        **kwargs,
    ) -> tuple[str, OperatorProfile]:
        """Build the `group_neutralize` operator."""
        if mode is None:
            mode = IntegerSampler.sample((1, 4), None, Group.NEUTRALIZE_MODE_STREAM, distribution="uniform")

        bucket_min, bucket_max, bucket_step = Group._sample_bucket_params(bucket_range, distribution)
        skip_both_bool, nan_group_bool = Group._sample_flags(skip_both, nan_group)

        config: dict[str, ConfigValue] = {"mode": mode, "skip_both": skip_both_bool, "nan_group": nan_group_bool}
        if mode >= 3:
            config["bucket_range"] = [bucket_min, bucket_max, bucket_step]
        if mode == 2:
            expr = f"group_neutralize({x}, densify({group}))"
        elif mode == 3:
            _group = f"bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool})"
            expr = f"group_neutralize({x}, densify({_group}))"
        elif mode == 4:
            _group = f"group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group})"
            expr = f"group_neutralize({x}, densify({_group}))"
        elif mode == 5:
            _group = f"densify(group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group}))"
            expr = f"group_neutralize({x}, {_group})"
        else:
            expr = f"group_neutralize({x}, {group})"

        return Group._profile(
            "group_neutralize",
            config,
            expr,
            implicit_profile(Group._implicit_by_mode(mode)),
        )

    @staticmethod
    def group_rank(
        x: str,
        group: str,
        *,
        mode: int | None = None,
        bucket_range: tuple[float, float, float] | None = None,
        skip_both: int | None = None,
        nan_group: int | None = None,
        distribution: Literal["uniform", "balanced"] = "balanced",
        **kwargs,
    ) -> tuple[str, OperatorProfile]:
        """Build the `group_rank` operator."""
        if mode is None:
            mode = IntegerSampler.sample((1, 4), None, Group.RANK_MODE_STREAM, distribution="uniform")

        bucket_min, bucket_max, bucket_step = Group._sample_bucket_params(bucket_range, distribution)
        skip_both_bool, nan_group_bool = Group._sample_flags(skip_both, nan_group)

        config: dict[str, ConfigValue] = {"mode": mode, "skip_both": skip_both_bool, "nan_group": nan_group_bool}
        if mode >= 3:
            config["bucket_range"] = [bucket_min, bucket_max, bucket_step]
        if mode == 2:
            expr = f"group_rank({x}, densify({group}))"
        elif mode == 3:
            _group = f"bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool})"
            expr = f"group_rank({x}, densify({_group}))"
        elif mode == 4:
            _group = f"group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group})"
            expr = f"group_rank({x}, densify({_group}))"
        elif mode == 5:
            _group = f"densify(group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group}))"
            expr = f"group_rank({x}, {_group})"
        else:
            expr = f"group_rank({x}, {group})"

        return Group._profile(
            "group_rank",
            config,
            expr,
            implicit_profile(Group._implicit_by_mode(mode)),
        )

    @staticmethod
    def group_scale(
        x: str,
        group: str,
        *,
        mode: int | None = None,
        bucket_range: tuple[float, float, float] | None = None,
        skip_both: int | None = None,
        nan_group: int | None = None,
        distribution: Literal["uniform", "balanced"] = "balanced",
        **kwargs,
    ) -> tuple[str, OperatorProfile]:
        """Build the `group_scale` operator."""
        if mode is None:
            mode = IntegerSampler.sample((1, 4), None, Group.SCALE_MODE_STREAM, distribution="uniform")

        bucket_min, bucket_max, bucket_step = Group._sample_bucket_params(bucket_range, distribution)
        skip_both_bool, nan_group_bool = Group._sample_flags(skip_both, nan_group)

        config: dict[str, ConfigValue] = {"mode": mode, "skip_both": skip_both_bool, "nan_group": nan_group_bool}
        if mode >= 3:
            config["bucket_range"] = [bucket_min, bucket_max, bucket_step]
        if mode == 2:
            expr = f"group_scale({x}, densify({group}))"
        elif mode == 3:
            _group = f"bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool})"
            expr = f"group_scale({x}, densify({_group}))"
        elif mode == 4:
            _group = f"group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group})"
            expr = f"group_scale({x}, densify({_group}))"
        elif mode == 5:
            _group = f"densify(group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group}))"
            expr = f"group_scale({x}, {_group})"
        else:
            expr = f"group_scale({x}, {group})"

        return Group._profile(
            "group_scale",
            config,
            expr,
            implicit_profile(Group._implicit_by_mode(mode)),
        )

    @staticmethod
    def group_std_dev(
        x: str,
        group: str,
        *,
        mode: int | None = None,
        bucket_range: tuple[float, float, float] | None = None,
        skip_both: int | None = None,
        nan_group: int | None = None,
        distribution: Literal["uniform", "balanced"] = "balanced",
        **kwargs,
    ) -> tuple[str, OperatorProfile]:
        """Build the `group_std_dev` operator."""
        if mode is None:
            mode = IntegerSampler.sample((1, 4), None, Group.STD_DEV_MODE_STREAM, distribution="uniform")

        bucket_min, bucket_max, bucket_step = Group._sample_bucket_params(bucket_range, distribution)
        skip_both_bool, nan_group_bool = Group._sample_flags(skip_both, nan_group)

        config: dict[str, ConfigValue] = {"mode": mode, "skip_both": skip_both_bool, "nan_group": nan_group_bool}
        if mode >= 3:
            config["bucket_range"] = [bucket_min, bucket_max, bucket_step]
        if mode == 2:
            expr = f"group_std_dev({x}, densify({group}))"
        elif mode == 3:
            _group = f"bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool})"
            expr = f"group_std_dev({x}, densify({_group}))"
        elif mode == 4:
            _group = f"group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group})"
            expr = f"group_std_dev({x}, densify({_group}))"
        elif mode == 5:
            _group = f"densify(group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group}))"
            expr = f"group_std_dev({x}, {_group})"
        else:
            expr = f"group_std_dev({x}, {group})"

        return Group._profile(
            "group_std_dev",
            config,
            expr,
            implicit_profile(Group._implicit_by_mode(mode)),
        )

    @staticmethod
    def group_sum(
        x: str,
        group: str,
        *,
        mode: int | None = None,
        bucket_range: tuple[float, float, float] | None = None,
        skip_both: int | None = None,
        nan_group: int | None = None,
        distribution: Literal["uniform", "balanced"] = "balanced",
        **kwargs,
    ) -> tuple[str, OperatorProfile]:
        """Build the `group_sum` operator."""
        if mode is None:
            mode = IntegerSampler.sample((1, 4), None, Group.SUM_MODE_STREAM, distribution="uniform")

        bucket_min, bucket_max, bucket_step = Group._sample_bucket_params(bucket_range, distribution)
        skip_both_bool, nan_group_bool = Group._sample_flags(skip_both, nan_group)

        config: dict[str, ConfigValue] = {"mode": mode, "skip_both": skip_both_bool, "nan_group": nan_group_bool}
        if mode >= 3:
            config["bucket_range"] = [bucket_min, bucket_max, bucket_step]
        if mode == 2:
            expr = f"group_sum({x}, densify({group}))"
        elif mode == 3:
            _group = f"bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool})"
            expr = f"group_sum({x}, densify({_group}))"
        elif mode == 4:
            _group = f"group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group})"
            expr = f"group_sum({x}, densify({_group}))"
        elif mode == 5:
            _group = f"densify(group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group}))"
            expr = f"group_sum({x}, {_group})"
        else:
            expr = f"group_sum({x}, {group})"

        return Group._profile(
            "group_sum",
            config,
            expr,
            implicit_profile(Group._implicit_by_mode(mode)),
        )

    @staticmethod
    def group_zscore(
        x: str,
        group: str,
        *,
        mode: int | None = None,
        bucket_range: tuple[float, float, float] | None = None,
        skip_both: int | None = None,
        nan_group: int | None = None,
        distribution: Literal["uniform", "balanced"] = "balanced",
        **kwargs,
    ) -> tuple[str, OperatorProfile]:
        """Build the `group_zscore` operator."""
        if mode is None:
            mode = IntegerSampler.sample((1, 4), None, Group.ZSCORE_MODE_STREAM, distribution="uniform")

        bucket_min, bucket_max, bucket_step = Group._sample_bucket_params(bucket_range, distribution)
        skip_both_bool, nan_group_bool = Group._sample_flags(skip_both, nan_group)

        config: dict[str, ConfigValue] = {"mode": mode, "skip_both": skip_both_bool, "nan_group": nan_group_bool}
        if mode >= 3:
            config["bucket_range"] = [bucket_min, bucket_max, bucket_step]
        if mode == 2:
            expr = f"group_zscore({x}, densify({group}))"
        elif mode == 3:
            _group = f"bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool})"
            expr = f"group_zscore({x}, densify({_group}))"
        elif mode == 4:
            _group = f"group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group})"
            expr = f"group_zscore({x}, densify({_group}))"
        elif mode == 5:
            _group = f"densify(group_cartesian_product(bucket(rank({x}), range='{bucket_min:.4f}, {bucket_max:.4f}, {bucket_step:.4f}', skipBoth={skip_both_bool}, NaNGroup={nan_group_bool}), {group}))"
            expr = f"group_zscore({x}, {_group})"
        else:
            expr = f"group_zscore({x}, {group})"

        return Group._profile(
            "group_zscore",
            config,
            expr,
            implicit_profile(Group._implicit_by_mode(mode)),
        )
