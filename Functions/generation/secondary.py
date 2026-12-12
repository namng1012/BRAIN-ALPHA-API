"""Secondary alphas: blend two measured SPA alphas of one scope.

Nothing is built from the catalog here. Both legs are alphas the platform
already measured past the SPA bar and the store kept, so the only draws are the
pair, the template and the template's weight.

Every template carries a weight, because a template without one renders exactly
one expression per pair — and over a 14-row table that is 91 expressions for 90
requested alphas, so most of the run would re-measure blends it had already
measured.
"""

import random

import numpy as np

from Functions.catalog.data import DRAW_COLUMNS
from Functions.catalog.snapshot_cache import CatalogCache
from Functions.generation.expression_builder import ExpressionBuilder
from Functions.generation.llm import readable
from Functions.utils.random import FloatSampler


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

    def __init__(self, scope, operators, llm, rows=None, neutralization=()):
        self.scope = scope
        self.operators = operators
        self.llm = llm
        # The rows of the scope's table, read ONCE by the parent and handed to
        # every worker. The row index is the handle the blend is replayed from,
        # so the list must not be re-read in a worker: a row appended by
        # another run between two reads would shift every index after it.
        self.rows = rows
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

    def generate(self, n, rows=None):
        """Build one alpha, in the shape `AlphaWorker.generate` returns.

        `n` is the field count of the task, and it is not used: a blend is one
        alpha of two legs whatever the entry of `FIELD_COUNTS` asked for. The
        count is kept in the signature because the worker submits every task
        the same way, and it is echoed back so the progress line has it.

        `rows` is the table the blend draws its two legs from, and it defaults
        to the one the builder holds.
        """
        return n, self.build(rows), None

    def _pair(self, rows):
        """Two row indices `(i, j)` of two different alphas, `i < j`.

        The store can hold the same expression twice only if two runs appended
        it, but a blend of one alpha with itself is not a blend: the draw is
        rejected and repeated.
        """
        while True:
            i, j = sorted(random.sample(range(len(rows)), 2))
            if rows[i][2] != rows[j][2]:
                return i, j

    def build(self, rows=None, template=None):
        """Draw a pair, a template and its parameter from `rows`.

        `rows` defaults to the table the builder holds (see `__init__`).

        The pair is drawn by row index, and the indices travel with the profile
        under `sources`: the store only ever appends, so the index is a stable
        handle and the blend can be replayed from it.

        Both legs are different alphas on the same scope; `_pair` holds that.
        """
        rows = self.rows if rows is None else rows
        i, j = self._pair(rows)
        first, second = rows[i], rows[j]
        name = template or random.choice(list(self.TEMPLATES))
        expression, parameter = self.TEMPLATES[name]["build"](self, first, second)

        profile = self._profile(expression)
        profile["readable_expression"], profile["description"] = (
            ExpressionBuilder._explain(
                self.llm, self.llm, expression, profile, self.operators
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
    # Every template carries ONE weight and costs TWO operators above the two
    # legs. The bands are not the full line on purpose: `w = 0` on a sum is a
    # bare leg (measured corr 1.0000 with leg 1), and a constant large against
    # a leg in [-1, 1] swallows it (measured corr 0.99+). Each band is the part
    # of the line where the blend is neither leg. Measured on four sign
    # combinations of the two legs, no two templates ever produce the same
    # cross-sectional order.

    def _mix(self, first, second):
        """A1: one leg plus, or minus, a multiple of the other.

        Two branches, one meaning: a positive weight sums the two signals, a
        negative one spreads them, which is what a long/short position wants.
        The negative branch is rendered as `subtract(L1, |w| * L2)` rather than
        `add(L1, -w * L2)`: no archived expression carries a negative literal
        (0 of 22479 measured), so the platform is not known to accept one.

        Both bands stay away from zero, where the blend is leg 1 with noise
        added on top, and stop at 2.5: past it the blend tracks leg 2
        (measured corr 0.96) and is no longer a blend of the two.
        """
        if random.random() < 0.5:
            weight = FloatSampler.sample((0.4, 2.5), distribution="uniform")
            expression = f"add({self._leg(first)}, {weight} * {self._leg(second)})"
        else:
            weight = FloatSampler.sample((-2.5, -0.4), distribution="uniform")
            expression = (
                f"subtract({self._leg(first)}, "
                f"{round(-weight, 4)} * {self._leg(second)})"
            )
        return expression, weight

    def _gate(self, first, second):
        """B1: leg 1, gated by a shifted leg 2.

        The gate is `w + leg2`, so the position is large where leg 2 is high
        and small where it is low. The shift keeps the gate away from zero —
        a gate that crosses zero flips the sign of the position name by name
        and destroys the ordering the leg carried.

        `w` never goes below 1 because a reversed leg is in [-1, 0]: with
        `w < 1` the gate `w + leg2` crosses zero, and a gate that crosses zero
        flips the sign of the position name by name and destroys the ordering
        the leg carried (measured: at `w = 0.5` the correlation of the blend
        with leg 1 falls from 0.885 to 0.0). The band stops at 2: past it the
        gate is nearly constant and the blend tracks leg 1 alone.
        """
        weight = FloatSampler.sample((1.0, 2.0), distribution="uniform")
        expression = (
            f"multiply({self._leg(first)}, "
            f"add({weight}, {self._leg(second)}))"
        )
        return expression, weight

    def _swap(self, first, second):
        """C1: leg 2, gated by a shifted leg 1 — B1 with the legs exchanged.

        Kept as its own template because the asymmetry is the point: B1 asks
        where leg 2 confirms leg 1, C1 asks where leg 1 confirms leg 2. The two
        never agree on a cross-sectional order (measured, four sign
        combinations), so neither is redundant.
        """
        weight = FloatSampler.sample((1.0, 2.0), distribution="uniform")
        expression = (
            f"multiply(add({weight}, {self._leg(first)}), "
            f"{self._leg(second)})"
        )
        return expression, weight

    def _inward_power(self, first, second):
        """D1: leg 1 plus a `signed_power`-reshaped leg 2.

        `signed_power` with `w < 1` is concave in the magnitude, so the leg's
        spacing is redistributed rather than its order: it stays monotone in
        the leg (a call of it is, for every `w > 0`), but the gaps between
        neighbouring names move — up where the leg sits below 1 in magnitude,
        down where it sits above. That changes the cross-sectional order of the
        SUM — unlike a power applied to an already ranked blend, which only
        rescales it and leaves the alpha identical.

        `w` stops at 0.85 because 1.0 is the identity, and everything above
        0.9 is a plain sum within measurement noise (measured corr 0.9998).
        """
        weight = FloatSampler.sample((0.2, 0.85), distribution="uniform")
        expression = (
            f"add({self._leg(first)}, "
            f"signed_power({self._leg(second)}, {weight}))"
        )
        return expression, weight

    def _outward_power(self, first, second):
        """E1: a compressed leg 1 plus leg 2 — D1 with the legs exchanged.

        Same compression, applied to the other leg. It is not D1 read
        backwards: leg 1 is reversed when its alpha lost money and leg 2 is
        not, so compressing one and compressing the other are different
        functions of the pair.
        """
        weight = FloatSampler.sample((0.2, 0.85), distribution="uniform")
        expression = (
            f"add(signed_power({self._leg(first)}, {weight}), "
            f"{self._leg(second)})"
        )
        return expression, weight

    TEMPLATES = {
        "A1_mix": {"build": _mix, "parameter": WEIGHT},
        "B1_gate": {"build": _gate, "parameter": WEIGHT},
        "C1_swap": {"build": _swap, "parameter": WEIGHT},
        "D1_inward_power": {"build": _inward_power, "parameter": WEIGHT},
        "E1_outward_power": {"build": _outward_power, "parameter": WEIGHT},
    }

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

    def _profile(self, expression):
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
        return {
            "expression": expression,
            "operator_count": ExpressionBuilder.operator_count(expression),
            "operator_count_effective": ExpressionBuilder.effective_operator_count(expression),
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
