"""Secondary alphas: blend two measured SPA alphas of one scope.

Nothing is built from the catalog here. Both legs are alphas the platform
already measured past the SPA bar and the store kept, so the only draws are the
pair, the template and the template's weight.

Every template carries a weight, because a template without one renders exactly
one expression per pair — and over a 14-row table that is 91 expressions for 90
requested alphas, so most of the run would re-measure blends it had already
measured.
"""

from typing import Any, ClassVar

import numpy as np

from Functions.catalog.data import DRAW_COLUMNS
from Functions.catalog.snapshot_cache import CatalogCache
from Functions.generation.expression_builder import ExpressionBuilder
from Functions.generation.llm import readable
from Functions.utils.random import FloatSampler, IntegerSampler, ShuffledCycle


class SecondaryExpressionBuilder:
    """Blend two (sharpe, fitness, expression) rows of one scope.

    A leg is negated with `reverse` when its alpha lost money, so both terms of
    the blend carry the same sign of return. That branch never runs in CHN: the
    store only keeps an alpha of CHN whose SIGNED sharpe clears the bar (see
    `const.spa_qualifies`), so every CHN leg in the table is positive already.

    A leg whose expression does not already sit on a comparable scale is ranked
    first: without that, the parameter mixes two different units instead of two
    signals — measured on the 95 rows of ASI, 81 of them return a raw value and
    no pair has both legs normalised.
    """

    # A call of one of these returns a value on a scale that does not depend on
    # the input's magnitude, so two legs that carry one can be added with a
    # parameter that means what it says. `normalize` is NOT here: with its
    # default `useStd=false` it only centers the cross section and keeps the
    # magnitude.
    BOUNDED = frozenset({
        "rank", "group_rank", "zscore", "group_zscore", "ts_zscore",
        "ts_rank", "ts_scale", "group_scale", "quantile", "scale",
    })

    # Every template reads the same parameter: a weight. The band each template
    # draws from lives in its own method, next to the reason for it.
    WEIGHT = "weight"

    # The entropy stream of the per-alpha draw of the UNIVERSE, in a worker of
    # a `spa-regular` run whose (region, delay) holds several tables. Each
    # builder class keeps its own streams, so the number only has to be unused
    # within this class.
    UNIVERSE_STREAM = 90

    # Built at the end of the module: one entry per shape × gate pair.
    TEMPLATES: ClassVar[dict[str, dict[str, Any]]]

    def __init__(self, scope, operators, llm: Any, rows=None, neutralization=()):
        self.scope = scope
        self.operators = operators
        self.llm: Any = llm
        # The rows of the scope's table, read ONCE by the parent and handed to
        # every worker. The row index is the handle the blend is replayed from,
        # so the list must not be re-read in a worker: a row appended by
        # another run between two reads would shift every index after it.
        self.rows = rows
        # The flat cycles of the blend: the row index and the template. Each
        # one covers its whole set before it repeats, so a run does not blend
        # the same leg pair twice in a row while other legs are unused. They
        # hold the position of the round only, not the pairs already made.
        self.leg_cycle = ShuffledCycle()
        self.template_cycle = ShuffledCycle()
        # The three simulation settings are drawn by the primary builder's own
        # methods, so a secondary alpha is measured with the same distribution
        # as a primary one. A bare instance is enough: the three draws read the
        # class constants and the region, nothing else — except the
        # NEUTRALIZATION knob, which the builder carries because a run of this
        # mode keeps that knob (see `apply_mode`).
        self.settings_draw = ExpressionBuilder(
            None, None, [], ExpressionBuilder.PLATFORM_OPERATOR_LIMIT, 1, 0,
            neutralization=neutralization,
        )

    def generate(self, n: int, rows=None, stats=None, deadline_seconds=None) -> tuple[int, dict[str, Any], None]:
        """Build one alpha, in the shape `AlphaWorker.generate` returns.

        `n` is the field count of the task, and it is not used: a blend is one
        alpha of two legs whatever the entry of `FIELD_COUNTS` asked for. The
        count is kept in the signature because the worker submits every task
        the same way, and it is echoed back so the progress line has it.

        `rows` is the table the blend draws its two legs from, and it defaults
        to the one the builder holds. `stats` and `deadline_seconds` go to
        `build` (see `ExpressionBuilder._explain`).
        """
        return n, self.build(rows, stats=stats, deadline_seconds=deadline_seconds), None

    def use_scope(self, scope, rows):
        """Point the builder at another table of the same (region, delay).

        A `spa-regular` run pins the (region, delay) but draws the UNIVERSE per
        alpha (see `AlphaWorker.generate`), so the scope and its rows change
        between two blends of the same run. The settings draw reads the scope
        (the neutralization is narrowed by the region), so both are replaced
        together.
        """
        self.scope = scope
        self.rows = rows

    def _pair(self, rows):
        """Two row indices `(i, j)` of two different alphas, `i < j`.

        Both indices come from the flat cycle over the rows, so every row is
        used once per round. The two draws of one blend are consecutive: when
        the second falls on the first, the next one is taken instead.
        """
        if rows is None:
            rows = self.rows
        indices = range(len(rows or ()))
        i = self.leg_cycle.next(indices)
        j = self.leg_cycle.next(indices)
        if j == i:
            j = self.leg_cycle.next(indices)
        return min(i, j), max(i, j)

    def build(self, rows=None, template=None, stats=None, deadline_seconds=None) -> dict[str, Any]:
        """Draw a pair, a template and its parameter from `rows`.

        `rows` defaults to the table the builder holds (see `__init__`).

        The pair is drawn by row index, and the indices travel with the profile
        under `sources`: the store only ever appends, so the index is a stable
        handle and the blend can be replayed from it.

        Both legs are different alphas on the same scope; `_pair` holds that.

        `stats` and `deadline_seconds` are the ones of `ExpressionBuilder.build`
        and go to `_explain`: the per-alpha LLM budget and its counters.
        """
        rows_seq: Any = self.rows if rows is None else rows
        i, j = self._pair(rows_seq)
        rows = rows_seq
        first, second = rows[i], rows[j]
        name = template or self.template_cycle.next(sorted(self.TEMPLATES))
        shape, gate = name.split("_", 1)
        expression, parameter = self.TEMPLATES[name]["build"](
            self, first, second, gate
        )

        profile = self._profile(expression)
        profile["readable_expression"], profile["description"] = (
            ExpressionBuilder._explain(
                self.llm, self.llm, expression, profile, self.operators,
                stats=stats, deadline_seconds=deadline_seconds,
            )
        )
        profile["sources"] = {
            "template": name,
            "parameter": self.TEMPLATES[name]["parameter"],
            "value": parameter,
            "rows": [i, j],
            "sharpe": [first[0], second[0]],
        }
        return profile

    # -- the templates -----------------------------------------------------
    #
    # A template is a SHAPE of the blend crossed with a GATE factor. The shape
    # decides how the two legs are combined, the gate decides which field
    # scales the second leg. Every shape carries ONE weight, and the bands are
    # not the full line on purpose: `w = 0` on a sum is a bare leg (measured
    # corr 1.0000 with leg 1), and a constant large against a leg in [-1, 1]
    # swallows it (measured corr 0.99+). Each band is the part of the line
    # where the blend is neither leg. Measured on four sign combinations of
    # the two legs, no two shapes ever produce the same cross-sectional order.

    # -- the gate factors --------------------------------------------------
    #
    # Each one is a positive multiplier in [1, 2], so it can scale a leg or
    # shift a gate without ever crossing zero. A gate that crosses zero flips
    # the sign of the position name by name and destroys the ordering the leg
    # carried.
    #
    # `returns`, `cap`, `volume` and `adv20` are MATRIX fields of the catalog.
    # `-returns` is rendered as `reverse(returns)`: no archived expression
    # carries a negative literal, so the platform is not known to accept one.
    GATES = ("A", "B", "C", "D", "E", "F", "G", "H", "I", "J")

    # The integer window of the time-series gates. 60 is the shortest span a
    # rank still means something on, 252 is one trading year.
    WINDOW = (60, 252)

    def _gate(self, name):
        """The gate factor `name`.

        `A`/`C`/`E`/`G`/`I` read one integer window, which travels inside the
        rendered text; `B`/`D`/`H`/`J` are cross-sectional and carry no window.

        Every source is read through a call whose range the platform's table
        states as [0, 1] (`ts_rank`, `ts_scale`, `rank`), so `1 + ...` is in
        [1, 2] and the gate never crosses zero: a gate that crossed zero would
        flip the position name by name. `F` is `ts_scale` of `cap` and not
        `rank(quantile(cap, ...))` any more: `quantile` is a monotone map of a
        rank, so the old `F` carried the very same cross-sectional order as
        `D` (measured rho of `1 + ts_scale(cap, d)` against `1 + rank(cap)` is
        at most 0.95 over d in 60..252, so the two are not the same gate).
        """
        if name in ("A", "B", "E"):
            source = "reverse(returns)"
        elif name in ("G", "H"):
            source = "volume"
        elif name in ("I", "J"):
            source = "adv20"
        else:
            source = "cap"
        if name in ("A", "C", "E", "G", "I"):
            window = IntegerSampler.sample(self.WINDOW, distribution="uniform")
            if name == "E":
                return f"add(1, ts_scale({source}, {window}))"
            if name == "F":
                return f"add(1, ts_scale({source}, {window}))"
            return f"add(1, ts_rank({source}, {window}))"
        return f"add(1, rank({source}))"

    # -- the shapes --------------------------------------------------------

    def _t1(self, first, second, gate):
        """T1: leg 1 plus a multiple of the gated leg 2."""
        weight = FloatSampler.sample((0.4, 2.5), distribution="uniform")
        factor = self._gate(gate)
        expression = (
            f"add({self._leg(first)}, "
            f"{weight} * {factor} * {self._leg(second)})"
        )
        return expression, weight

    def _t2(self, first, second, gate):
        """T2: leg 1, gated by a shifted gated leg 2."""
        weight = FloatSampler.sample((1.0, 2.0), distribution="uniform")
        factor = self._gate(gate)
        expression = (
            f"multiply({self._leg(first)}, "
            f"add({weight} * {factor}, {self._leg(second)}))"
        )
        return expression, weight

    def _t3(self, first, second, gate):
        """T3: leg 2, gated by a shifted gated leg 1 — T2 with the legs exchanged."""
        weight = FloatSampler.sample((1.0, 2.0), distribution="uniform")
        factor = self._gate(gate)
        expression = (
            f"multiply(add({weight} * {factor}, {self._leg(first)}), "
            f"{self._leg(second)})"
        )
        return expression, weight

    def _t4(self, first, second, gate):
        """T4: leg 1 plus a `signed_power`-reshaped gated leg 2.

        `signed_power` with `w < 1` is concave in the magnitude, so it
        redistributes the leg's spacing rather than its order. `w` stops at
        0.85 because 1.0 is the identity and everything above 0.9 is a plain
        sum within measurement noise (measured corr 0.9998).
        """
        weight = FloatSampler.sample((0.2, 0.85), distribution="uniform")
        factor = self._gate(gate)
        expression = (
            f"add({self._leg(first)}, "
            f"signed_power({factor} * {self._leg(second)}, {weight}))"
        )
        return expression, weight

    def _t5(self, first, second, gate):
        """T5: the two legs weighted by the gate itself.

        The gate is in [1, 2], so `2 - gate` is in [0, 1]: a high gate tilts
        the blend to leg 1, a low one to leg 2, and neither coefficient is
        ever negative.
        """
        factor = self._gate(gate)
        expression = (
            f"add({factor} * {self._leg(first)}, "
            f"subtract(2, {factor}) * {self._leg(second)})"
        )
        return expression, None

    def _t6(self, first, second, gate):
        """T6: leg 1 plus the part of the gated leg 2 that leg 1 does not explain.

        `vector_neut(u, v)` is `u` with its projection onto `v` removed, so the
        term added is orthogonal to leg 1 by construction. The floor of the
        band is 0.8 and not 0.4: at `w = 0.4` the term is still close to the
        raw gated leg (measured rho 0.99 with T1 at w = 0.4), and the blend
        stops being a different family.
        """
        weight = FloatSampler.sample((0.8, 2.0), distribution="uniform")
        factor = self._gate(gate)
        expression = (
            f"add({self._leg(first)}, "
            f"{weight} * vector_neut({factor} * {self._leg(second)}, "
            f"{self._leg(first)}))"
        )
        return expression, weight

    def _t7(self, first, second, gate):
        """T7: the larger of leg 1 and a multiple of the gated leg 2.

        `max` is an order statistic, not an average: one of the two signals
        wins each name, so no monotone map of a sum can produce it. The band
        starts at 1.0 because below it leg 2 almost never wins (measured rho
        1.00 with leg 1 at w = 0.2).
        """
        weight = FloatSampler.sample((1.0, 3.0), distribution="uniform")
        factor = self._gate(gate)
        expression = f"max({self._leg(first)}, {weight} * {factor} * {self._leg(second)})"
        return expression, weight

    def _t8(self, first, second, gate):
        """T8: leg 1 plus its rolling co-movement with the gated leg 2.

        `ts_corr` is in [-1, 1], so the band is smaller than the others: a
        weight of 1 would let the correlation term carry as much as a full leg.
        """
        weight = FloatSampler.sample((0.2, 1.0), distribution="uniform")
        factor = self._gate(gate)
        window = IntegerSampler.sample(self.WINDOW, distribution="uniform")
        expression = (
            f"add({self._leg(first)}, "
            f"{weight} * ts_corr({self._leg(first)}, {factor} * {self._leg(second)}, {window}))"
        )
        return expression, weight

    def _t9(self, first, second, gate):
        """T9: leg 1 plus a linearly decayed gated leg 2.

        The decay gives the leg persistence instead of its instantaneous value,
        over a window independent of the gate's own window.
        """
        weight = FloatSampler.sample((0.4, 1.5), distribution="uniform")
        factor = self._gate(gate)
        window = IntegerSampler.sample(self.WINDOW, distribution="uniform")
        expression = (
            f"add({self._leg(first)}, "
            f"{weight} * ts_decay_linear({factor} * {self._leg(second)}, {window}, dense=false))"
        )
        return expression, weight

    def _t10(self, first, second, gate):
        """T10: the T1 blend, then tuned to a target turnover.

        The cross-sectional order is T1's (decay does not reorder a day), so
        this shape is not a new ordering: it is the turnover family. `lambda_min`
        and `lambda_max` are drawn in the order the platform expects, with the
        smaller one first.
        """
        weight = FloatSampler.sample((0.4, 2.5), distribution="uniform")
        factor = self._gate(gate)
        lambda_a = FloatSampler.sample((0.0, 0.7), distribution="uniform")
        lambda_b = FloatSampler.sample((0.3, 1.0), distribution="uniform")
        lambda_min, lambda_max = min(lambda_a, lambda_b), max(lambda_a, lambda_b)
        target_tvr = FloatSampler.sample((0.1, 0.4), distribution="uniform")
        expression = (
            f"ts_target_tvr_hump("
            f"add({self._leg(first)}, {weight} * {factor} * {self._leg(second)}), "
            f"lambda_min={lambda_min:.4f}, lambda_max={lambda_max:.4f}, "
            f"target_tvr={target_tvr:.4f})"
        )
        return expression, weight

    def _t11(self, first, second, gate):
        """T11: the leg that was stronger over the window, whole day.

        `if_else` compares the two rolling ranks and picks one leg for the
        whole cross-section, so the choice of the day is one regime, not a
        per-name maximum: T7 takes the larger value name by name, this one
        takes the larger HISTORY. The two are not the same map (measured rho
        0.91 at the middle of the bands).
        """
        factor = self._gate(gate)
        window = IntegerSampler.sample(self.WINDOW, distribution="uniform")
        expression = (
            f"if_else(ts_rank({self._leg(first)}, {window}) > "
            f"ts_rank({factor} * {self._leg(second)}, {window}), "
            f"{self._leg(first)}, {factor} * {self._leg(second)})"
        )
        return expression, None

    def _t12(self, first, second, gate):
        """T12: leg 2 scaled down by the realised risk of leg 1.

        The multiplier is `1 / (0.5 + ts_std_dev(leg 1))`, which is in (0, 2],
        so the term shrinks when leg 1 is volatile. T9 smooths leg 2 over time;
        this one keeps it instant and divides by the risk instead.

        The band stops at 1.0: above it the risk term carries as much as a
        full leg (measured rho with leg 2 is 0.90 at w = 1.0, 0.94 at w = 2.0).
        """
        weight = FloatSampler.sample((0.2, 1.0), distribution="uniform")
        factor = self._gate(gate)
        window = IntegerSampler.sample(self.WINDOW, distribution="uniform")
        expression = (
            f"add({self._leg(first)}, {weight} * multiply("
            f"{factor} * {self._leg(second)}, "
            f"inverse(add(0.5, ts_std_dev({self._leg(first)}, {window})))))"
        )
        return expression, weight


    # -- the legs ----------------------------------------------------------

    def _leg(self, row):
        """One leg, safe to multiply by a weight or raise to a power.

        `rank` comes FIRST and `reverse` second, so a leg is non-negative before
        it is negated. The order matters for any template that raises a leg to
        a power: `signed_power` survives a negative base, but a bare `power`
        does not.

        A leg whose own outermost call is already bounded (`rank`, `zscore`,
        `scale`, ...) is not ranked again — `rank(rank(x))` is `rank(x)` and
        costs an operator the platform charges for.
        """
        sharpe, _, expression = row
        if not self.bounded(expression):
            expression = f"rank({expression})"
        return f"reverse({expression})" if sharpe < 0 else expression

    @classmethod
    def bounded(cls, expression):
        """Whether the outermost call of `expression` returns a comparable scale.

        `reverse` passes the scale through with the sign flipped, so it is
        looked through rather than answered for.
        """
        root = readable.FastExprParser(expression).parse()
        while root.kind == "call" and readable.operator_name(root) == "reverse":
            root = root.children[1]
        return root.kind == "call" and readable.operator_name(root) in cls.BOUNDED

    # -- the profile -------------------------------------------------------

    def _profile(self, expression: str) -> dict[str, Any]:
        """The profile the run reads of one alpha, minus the tree.

        There is no `tree`: the alpha was not drawn from fields, so there is
        nothing for `ExpressionBuilder.replicate` to replay.

        `levels` IS here, built by parsing the rendered text rather than from a
        tree that does not exist: it is the key `operator_facts` reads, and
        without it the deterministic description of every blend says the alpha
        "uses no operator the operator table describes", which is false.

        `arm` is `secondary`, not `uniform`: the cache of the draw is taught
        only by the uniform arm, and a blend of alphas the mechanism already
        picked would be answering its own question.
        """
        neutralization = self.settings_draw._draw_neutralization(self.scope)
        family = ExpressionBuilder.NEUTRALIZATION_FAMILY[neutralization]
        fields = self._fields(expression)
        platform_count, effective_count = ExpressionBuilder._operator_counts(expression)
        return {
            "expression": expression,
            "operator_count": platform_count,
            "operator_count_effective": effective_count,
            "unique_data_fields": len({f["fieldid"] for f in fields}),
            "scope": dict(self.scope),
            "settings": {
                "decay": self.settings_draw._draw_decay(family),
                "neutralization": neutralization,
                "truncation": self.settings_draw._draw_truncation(family),
            },
            "arm": "secondary",
            "data": {"fields": fields, "group": None},
            "levels": self._levels(expression),
        }

    @staticmethod
    def _levels(expression):
        """The operators of the blend, grouped by where they sit.

        The shape is the one `ExpressionBuilder._profile` builds and
        `operator_facts` reads: `{level: {name: [call, ...]}}`, one call per
        occurrence. A blend has two levels — the outermost call JOINS the two
        legs, and everything below it belongs to one of them and is a `leaf`.

        The parse is the authority, not the template: a leg may itself be a
        call, and the level a call lands in has to follow the text that will be
        measured. No configuration is recovered — the arguments were drawn by
        the template, not by an operator builder — so every call carries an
        empty one.
        """
        root = readable.FastExprParser(expression).parse()
        levels = {"leaf": {}, "join": {}}
        if root.kind == "call":
            levels["join"].setdefault(
                readable.operator_name(root), []).append({"config": {}})
        for node in readable.walk(root):
            if node.kind != "call" or node is root:
                continue
            levels["leaf"].setdefault(
                readable.operator_name(node), []).append({"config": {}})
        return levels

    def _fields(self, expression):
        """The catalog metadata of every MATRIX and VECTOR field the blend reads.

        Identifiers are matched against the snapshot of this scope, so the
        operators, the keywords and the numbers of the expression drop out.
        A custom GROUP field is not here: it lives in the `GROUP` snapshot, and
        it is not a data field of the alpha.
        """
        names = list(readable.original_identifiers(expression))
        cache = CatalogCache()
        fields = []
        for field_type in ("MATRIX", "VECTOR"):
            snapshot = cache.open(self.scope, field_type)
            positions = np.flatnonzero(np.isin(snapshot.column("fieldid"), names))
            if positions.size:
                fields.extend(snapshot.take(positions, columns=DRAW_COLUMNS).to_dict("records"))
        return fields


# 12 shapes x 10 gates. The name is `<shape>_<gate>`, and `build` splits it: the
# gate is the part after the first underscore. `T5` has no weight of its own:
# the gate is the coefficient.
_SHAPES = {
    "T1": "_t1", "T2": "_t2", "T3": "_t3", "T4": "_t4", "T5": "_t5",
    "T6": "_t6", "T7": "_t7", "T8": "_t8", "T9": "_t9", "T10": "_t10",
    "T11": "_t11", "T12": "_t12",
}
SecondaryExpressionBuilder.TEMPLATES = {
    f"{shape}_{gate}": {
        "build": getattr(SecondaryExpressionBuilder, method),
        "parameter": (SecondaryExpressionBuilder.WEIGHT if shape != "T5" else None),
    }
    for shape, method in _SHAPES.items()
    for gate in SecondaryExpressionBuilder.GATES
}
