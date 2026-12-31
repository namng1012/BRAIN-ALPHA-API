"""The alpha expression builder: draw fields, build a FASTEXPR, describe it.

The class owns everything about how one expression is put together: which
operators it may use, how they are layered, and how the result is described
in the profile that comes with it. It knows nothing about how the platform
measures an alpha — that is `ExpressionBuilder.simulation_payload`, which
builds the payload from the profile and the expression.

The expression is built in layers. A VECTOR field is reduced to a matrix by
one `vec_*` operator; each leaf then gets 0..max_wrappers unary or group
wrappers; the leaves are shuffled and joined, by a binary operator or by one
variadic call over three or more operands, until a single expression is left.
On top of the joined tree, 0..post_wrappers more wrappers are applied.

A leaf may read a field another leaf reads too. The two are then given
transforms of different families — one asks the field for its momentum, the
other for its level — and are joined by a contrast operator, so the
expression says something about the field instead of saying it twice.

Every draw takes fresh OS entropy, so two runs of the same call give two
different expressions. What is reproducible is the profile: it holds the
expression and the tree it was built from, and `ExpressionBuilder.replicate`
rebuilds the expression from that profile without drawing anything again.
"""

import os
import re
from collections import Counter
from typing import TypeVar

import numpy as np
import pandas as pd

from Functions import constants as const
from Functions.evolve.operator_transition import encode_state
from Functions.generation import recipes_builders
from Functions.generation.llm.builder import ReadableAlphaBuilder
from Functions.generation.llm.deadline import Deadline
from Functions.generation.llm.description import describe as describe_description
from Functions.generation.operator_builders import Group, MatrixBinary, MatrixUnary, Variadic, Vector
from Functions.utils.random import FloatSampler, IntegerSampler, ShuffledCycle

_CycleItem = TypeVar("_CycleItem")


class ExpressionBuilder:
    OPERATOR_CALL = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\s*\(")
    # The platform counts an infix arithmetic or comparison operator as one
    # operator, next to the function calls. Measured on the 493 archived
    # alphas: platform operatorCount == calls + infix for 493 of 493, residual
    # zero. So this is the platform's rule, read off the server's own answer.
    OPERATOR_INFIX = re.compile(r"[<>!=]=|[<>]|!=|\+|\*|/")
    # A keyword argument (`lookback=180`) and an assignment of the readable
    # form (`value_1 = rank(x)`) are not operators.
    OPERATOR_ASSIGNMENT = re.compile(r"\b[a-zA-Z_][a-zA-Z0-9_]*\s*=")
    # A string literal (the bucket range) is not code.
    OPERATOR_STRING = re.compile(r"'[^']*'|\"[^\"]*\"")
    # The comment of the readable form is not code either.
    OPERATOR_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)

    # The operators the Power Pool rule does NOT count: every USE of one of
    # them is free, however many times the expression uses it.
    #
    # `ts_backfill` and `group_backfill` are the two of them (BRAIN
    # Consultant, "Power Pool Alpha", section 3.1: "Repeated operators still count
    # each time; ts_backfill and group_backfill do not count").
    #
    # They are NOT banned: the rule only says they are free, so they stay in
    # the pools. This constant is not the same thing as `REPEATING`, which
    # means "renders its argument several times" (a cost multiplier).
    BACKFILL_OPERATORS = ("ts_backfill", "group_backfill")
    OPERATOR_BACKFILL = re.compile(r"\b(?:ts_backfill|group_backfill)\s*\(")

    # The unary transforms, grouped by the question they ask of the field.
    # The family decides what a leaf says about its field, so two leaves that
    # read the same field have to come from different families to say two
    # different things instead of the same thing twice.
    UNARY_FAMILIES = {
        "CROSS_SECTIONAL": (
            "abs", "hump", "inverse", "kth_element", "log", "normalize",
            "pasteurize", "quantile", "rank", "reverse", "scale", "sign",
            "sqrt", "tail", "trade_when", "ts_quantile", "ts_scale",
            "winsorize", "zscore",
        ),
        "MOMENTUM": (
            "last_diff_value", "ts_arg_max", "ts_arg_min", "ts_av_diff",
            "ts_delta", "ts_max_diff", "ts_returns",
        ),
        "MEAN_REVERSION": ("ts_ir", "ts_zscore"),
        "LEVEL_SMOOTH": (
            "days_from_last_change", "ts_backfill", "ts_count_nans",
            "ts_decay_linear", "ts_delay", "ts_mean", "ts_product", "ts_rank",
            "ts_sum",
        ),
        "VOLATILITY": (
            "ts_kurtosis", "ts_std_dev", "ts_target_tvr_decay",
            "ts_target_tvr_hump",
        ),
    }

    # The family of every unary transform, so a draw can ask for a family.
    UNARY_FAMILY_OF = {
        operator: family
        for family, operators in UNARY_FAMILIES.items()
        for operator in operators
    }

    # Finer labels inside each family: the question a transform asks, cut
    # finer than the family. CROSS_SECTIONAL in particular held shape
    # changes (abs, log), rank maps (rank, zscore) and clips (tail,
    # winsorize) under one name, so half the wrappers asked the same kind
    # of question. `trade_when` carries no subfamily: it is a trading rule
    # over two windows, not a transform of one reading.
    UNARY_SUBFAMILIES = {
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

    # The subfamily of every unary transform that carries one.
    UNARY_SUBFAMILY_OF = {
        operator: subfamily
        for subfamily, operators in UNARY_SUBFAMILIES.items()
        for operator in operators
    }

    # The five horizon buckets of the balanced window draw, over
    # MatrixUnary.WINDOW_DAYS. A signature names one of them (or None when
    # the operator takes no window), so two wrappers of one leaf that share
    # subfamily and bucket ask the same question over the same horizon.
    HORIZON_BUCKETS = tuple(IntegerSampler.buckets(*MatrixUnary.WINDOW_DAYS))
    HORIZON_DAYS = MatrixUnary.WINDOW_DAYS

    # The chance that one leaf of an expression reads the field of another
    # leaf. The two are then given transform families that ask different
    # questions of it, so the expression contrasts the field with itself
    # instead of saying the same thing twice.
    FIELD_REUSE_PROBABILITY = 0.3

    # One pool per bucket of ../../Docs/platform/catalog/all-operators.md §3 that has a builder.
    # `power` is left out: a negative base with a fractional exponent fails at
    # simulation time and costs a slot. `divide` is in: its builder renders
    # divide(x, y + x + 0.0001).
    BINARY_POOL = [
        "add", "divide", "if_else", "multiply", "signed_power", "subtract",
        "ts_corr", "ts_covariance", "ts_regression", "vector_neut",
    ]
    UNARY_POOL = [
        "abs", "days_from_last_change", "hump", "inverse", "kth_element",
        "last_diff_value", "log", "normalize", "pasteurize", "quantile", "rank",
        "reverse", "scale", "sign", "sqrt", "tail", "trade_when", "ts_arg_max",
        "ts_arg_min", "ts_av_diff", "ts_backfill", "ts_count_nans",
        "ts_decay_linear", "ts_delay", "ts_delta", "ts_ir", "ts_kurtosis",
        "ts_max_diff", "ts_mean", "ts_product", "ts_quantile", "ts_rank",
        "ts_returns", "ts_scale", "ts_std_dev", "ts_sum", "ts_target_tvr_decay",
        "ts_target_tvr_hump", "ts_zscore", "winsorize", "zscore",
    ]
    VECTOR_POOL = [
        "vec_avg", "vec_count", "vec_max", "vec_min", "vec_range", "vec_stddev",
        "vec_sum",
    ]
    GROUP_POOL = [
        "group_backfill", "group_count", "group_mean", "group_neutralize",
        "group_rank", "group_scale", "group_std_dev", "group_sum", "group_zscore",
    ]

    # The VARIADIC operators take any number of operands in one call, so one
    # `max(a, b, c)` replaces a chain of two binary joins. The platform asks
    # for at least two inputs. `add` and `multiply` also accept two or more
    # inputs (their descriptions in cache/operators.csv say so). `subtract` and
    # `divide` are not VARIADIC: they stay binary joins.
    VARIADIC_POOL = ["add", "max", "min", "multiply"]

    # The largest operand count one VARIADIC call is given. The platform leaves
    # the count open-ended, so the cap is a budget choice, not a platform limit.
    VARIADIC_MAX_OPERANDS = 3

    # The chance a join round uses a VARIADIC call instead of a binary one,
    # when at least three nodes are waiting to be joined.
    VARIADIC_PROBABILITY = 0.3

    # Swapping the operands changes the value, so a join may swap them.
    NON_COMMUTATIVE = {
        "divide", "if_else", "signed_power", "subtract", "ts_corr", "ts_covariance",
        "ts_regression", "vector_neut",
    }

    # The binary operators that say one thing against another, rather than
    # adding up. Two leaves that read the SAME field are joined by one of
    # these where the bag still holds one: `subtract` reads the pair as a
    # spread, `divide` as a ratio — the two things two transforms of one
    # field can say about it.
    CONTRAST_JOIN_POOL = ("subtract", "divide")

    # How often a join of two nodes that read the same field uses one of the
    # contrast operators instead of the operator the bag hands out.
    CONTRAST_JOIN_PROBABILITY = 0.7

    # Joins whose result depends on the operands' magnitudes: a field of scale
    # 1e9 swamps one of scale 1e-2. Each operand is mapped to [0, 1] by a
    # cross-sectional rank() first, which costs 2 extra operators per join.
    # ts_corr is scale-free and if_else already rank-wraps its operands.
    # max and min compare magnitudes too, so they rank-wrap each operand the
    # same way a scale-sensitive binary join does.
    SCALE_SENSITIVE = {"add", "subtract", "multiply", "signed_power", "max", "min"}

    # Semantic families of the binary, group and variadic operators, finer
    # than the platform's category. The names follow the question the call
    # asks, and complete `UNARY_SUBFAMILIES` for the transition state.
    BINARY_SUBFAMILIES = {
        "ARITH": ("add", "multiply", "signed_power"),
        "CONTRAST": ("subtract", "divide", "if_else"),
        "TIME_SERIES": ("ts_corr", "ts_covariance"),
        "REGRESSION": ("ts_regression",),
        "NEUTRALIZE": ("vector_neut",),
    }
    GROUP_SUBFAMILIES = {
        "NEUTRALIZE": ("group_neutralize",),
        "AGGREGATE": ("group_mean", "group_sum", "group_std_dev", "group_count"),
        "RANK": ("group_rank",),
        "SCALE": ("group_scale", "group_zscore"),
        "BACKFILL": ("group_backfill",),
    }
    VARIADIC_SUBFAMILIES = {
        "ARITH": ("add", "multiply"),
        "EXTREME": ("max", "min"),
    }
    VECTOR_SUBFAMILY = "REDUCE"

    _BINARY_SUBFAMILY_OF = {
        name: family for family, names in BINARY_SUBFAMILIES.items() for name in names
    }
    _GROUP_SUBFAMILY_OF = {
        name: family for family, names in GROUP_SUBFAMILIES.items() for name in names
    }
    _VARIADIC_SUBFAMILY_OF = {
        name: family for family, names in VARIADIC_SUBFAMILIES.items() for name in names
    }

    # The virtual state that begins an operator chain: the first two real
    # states are still a second-order transition from it.
    START_STATE = ("START", "START", "")

    # The BRAIN platform rejects any FASTEXPR with more operators than this, so
    # no `operator_limit` may exceed it. It is a platform fact, not a tunable.
    PLATFORM_OPERATOR_LIMIT = 64

    # Operators that render their argument more than once (measured on the
    # rendered text): sqrt 4x, trade_when 3x, divide, if_else and most group_* 2x.
    REPEATING = {
        "sqrt", "trade_when", "divide", "if_else",
        "group_backfill", "group_count", "group_neutralize", "group_scale",
        "group_std_dev", "group_sum", "group_zscore",
    }

    # A pool below its minimum counts as empty: USA_delay1_SP500 has a single
    # GROUP field, so group_* is switched off there instead of reusing one id.
    MIN_POOL_SIZE = {"MATRIX": 1, "VECTOR": 3, "GROUP": 3}

    # The simulation settings that the platform measures the alpha with, and
    # that therefore change what a reported sharpe or fitness means.
    #
    # They are drawn per expression, so two alphas of the same batch are not
    # measured on the same footing unless their settings happen to match.
    # The values live in the profile for that reason: an alpha's statistics
    # are only meaningful next to the settings that produced them.
    DECAY_RANGE = (0, 14)
    TRUNCATION_RANGE = (0.01, 0.04)

    # The three families the neutralizations fall into, by how much exposure
    # each one removes. The family decides the decay and the truncation the
    # alpha is measured with, because the three settings are one decision and
    # not three: the neutralization says how much of the signal survives, the
    # decay says how fast the surviving signal may change, and the truncation
    # says how far one stock may carry the book.
    #
    #   NONE  removes nothing.
    #   MOD   removes the market, sector, industry or sub-industry exposure.
    #   AGGR  removes the structure the platform estimates statistically.
    NEUTRALIZATION_FAMILY = {
        "NONE": "NONE",
        "MARKET": "MOD",
        "SECTOR": "MOD",
        "INDUSTRY": "MOD",
        "SUBINDUSTRY": "MOD",
        "STATISTICAL": "AGGR",
        "REVERSION_AND_MOMENTUM": "AGGR",
        "CROWDING": "AGGR",
        "FAST": "AGGR",
        "SLOW": "AGGR",
        "SLOW_AND_FAST": "AGGR",
    }

    # The decay each family is measured with.
    #
    # The measurement is on the gate score `gs2 = min(|sharpe| / 1.58,
    # |fitness|)`, which reaches 1 exactly when the alpha passes both
    # submission gates (`LOW_SHARPE` at 1.58 and `LOW_FITNESS` at 1.0). It
    # agrees with the platform's own check results for 751 of 751 alphas of
    # the archive, so it is the joint gate and not a proxy for it.
    #
    # Every cut below was pre-registered and then measured on the held-out
    # half of 60 random splits of the 777 alphas of the archive, so no number
    # here is a cut fitted to the same set it is reported on.
    #
    #   MOD   decay >= 11 against decay < 11:  gs2 +0.0283, positive in 93 %
    #       of the splits. Inside truncation <= 0.02 the same cut gives
    #       +0.0895, positive in 100 % of the splits. The band (11, 20) is
    #       chosen over (13, 20), which gives +0.0453.
    #   NONE  decay >= 11 against decay < 11:  gs2 +0.0191, positive in 68 %
    #       of the splits — a trend, not a proof. The family is left alone.
    #   AGGR  decay <= 8 against decay > 8:  gs2 -0.0238, positive in 5 % of
    #       the splits. The short decay raises |sharpe| (+0.0385 on
    #       P(|sharpe| >= 1.58), permutation p = 0.0027) but lowers the
    #       returns that fitness needs, and the joint gate is the product of
    #       the two. The family is left alone for the same reason.
    #
    # So only the MOD family gets a conditional range; the other two keep
    # the range the whole archive was drawn with.
    DECAY_BY_FAMILY = {
        "NONE": DECAY_RANGE,
        "MOD": (11, 20),
        "AGGR": DECAY_RANGE,
    }

    # The truncation each family is measured with. The cap is the
    # diversification knob: it is what the platform's `CONCENTRATED_WEIGHT`
    # check reads.
    #
    # Measured on the held-out halves with the same protocol:
    #
    #   MOD   truncation <= 0.02 against the rest of the family:  gs2
    #       +0.0356, positive in 98 % of the splits; inside decay >= 11 the
    #       cut gives +0.0793, positive in 100 % of the splits. The band
    #       (0.01, 0.02) is where the archive's best alpha to the joint gate
    #       sits (`e7ag7Pmg`, INDUSTRY, decay 19, truncation 0.0109).
    #   NONE  truncation <= 0.02:  gs2 +0.0050, positive in 57 % of the
    #       splits — nothing. The family keeps the archive's range.
    #   AGGR  truncation <= 0.03:  gs2 +0.0214, positive in 97 % of the
    #       splits, but inside the family's own best decay band the effect
    #       disappears (+0.0101, 72 %). The family keeps the archive's range.
    TRUNCATION_BY_FAMILY = {
        "NONE": TRUNCATION_RANGE,
        "MOD": (0.01, 0.02),
        "AGGR": TRUNCATION_RANGE,
    }

    # The neutralizations every region of the project accepts. The platform
    # publishes a longer list for ASI, EUR and GLB, which add COUNTRY, but
    # the common eleven are the ones a draw may pick, so one alpha's
    # neutralization is comparable with another's in any region.
    NEUTRALIZATIONS = (
        "NONE",
        "MARKET",
        "SECTOR",
        "INDUSTRY",
        "SUBINDUSTRY",
        "STATISTICAL",
        "REVERSION_AND_MOMENTUM",
        "CROWDING",
        "FAST",
        "SLOW",
        "SLOW_AND_FAST",
    )

    # The regions whose platform schema does NOT accept the whole list above.
    #
    # Measured on OPTIONS /simulations (2026-11-28, live): AMR offers only
    # seven neutralizations — NONE, MARKET, SECTOR, INDUSTRY, SUBINDUSTRY,
    # STATISTICAL and COUNTRY — and rejects REVERSION_AND_MOMENTUM, CROWDING,
    # FAST, SLOW and SLOW_AND_FAST. A simulation that names one of those in
    # AMR is refused BEFORE it is created:
    #   HTTP 400 "Neutralization CROWDING is not available for instrument
    #   type EQUITY, region AMR and universe TOP600."
    # Every other region of the project (USA, GLB, EUR, ASI, CHN, DEU, GBR,
    # HKG, IND, KOR) accepts all eleven; ASI, EUR and GLB accept COUNTRY on
    # top of them, which this project does not draw.
    #
    # The modes left out of AMR carry 14 of the 38 units of the measured
    # weights, so 36.8 % of the draws of an AMR alpha used to be refused.
    #
    # The table below holds the modes a draw may pick in that region. A
    # region the table does not name accepts the whole list above.
    NEUTRALIZATIONS_BY_REGION = {
        "AMR": ("NONE", "MARKET", "SECTOR", "INDUSTRY", "SUBINDUSTRY",
                "STATISTICAL"),
    }

    # How often each neutralization is drawn, relative to the others.
    # There is no fixed table: at each call every allowed mode gets a fresh
    # weight drawn uniformly from this range (see `_neutralization_weights`),
    # so the emphasis of one draw is not frozen for the whole run. The range
    # is narrow and centred on 1.0, so in any one call the modes differ only
    # slightly — the largest weight is at most 1.1/0.9 of the smallest — while
    # still never giving an allowed mode zero chance.
    NEUTRALIZATION_WEIGHT_RANGE = (0.9, 1.1)

    # The entropy streams of the three draws. They are separate from the
    # operator streams (generation/operator_builders.py) and from each other, so a
    # change in one draw does not shift the value another one produces.
    #
    # The numbers start above the ones the operator builders use (MatrixBinary
    # 1..9, MatrixUnary 10..35, Group 40..57). A stream is only the second
    # coordinate of the entropy, so two draws that share a stream share their
    # whole random sequence: with one seed, the decay and an operator's window
    # would then be the same number every time, drawn from two different
    # ranges.
    DECAY_STREAM = 60
    NEUTRALIZATION_STREAM = 61
    TRUNCATION_STREAM = 62

    # The streams of the two draws the join stage makes: the coin that decides
    # between a VARIADIC call and a binary join, and the size of the VARIADIC
    # call. They share the default stream 0 of the sampler otherwise, and a
    # draw that shares a stream replays the same number.
    VARIADIC_COIN_STREAM = 63
    VARIADIC_COUNT_STREAM = 64

    # The streams of the draws the builder makes outside the three settings
    # draws. Without them they all sit on the default stream 0 of the sampler,
    # and two draws on one stream replay the same number.
    PICK_STREAM = 65
    FIELD_TYPE_STREAM = 66
    FIELD_REUSE_COIN_STREAM = 67
    FIELD_REUSE_INDEX_STREAM = 68
    FIELD_REUSE_SOURCE_STREAM = 69
    GROUP_COIN_STREAM = 70
    POST_WRAPPER_COUNT_STREAM = 71
    WRAPPER_COUNT_STREAM = 72
    SWAP_STREAM = 73
    NON_COMMUTATIVE_COIN_STREAM = 74
    CONTRAST_COIN_STREAM = 75
    CONTRAST_PICK_STREAM = 76
    BAG_PICK_STREAM = 77

    # The stream of the draw that picks the universe of ONE alpha out of the
    # universes legal for the (region, delay) pair the alpha drew. The scope
    # of an alpha is drawn per alpha, so this draw happens once per alpha.
    UNIVERSE_STREAM = 83

    # The streams of the per-alpha scope draw. The scope of an alpha is drawn
    # in three steps — region, delay, universe — and each step sits on its own
    # stream, so two steps that shared one would replay the same number and
    # the region and the delay would then be tied together.
    REGION_STREAM = 84
    DELAY_STREAM = 85

    # The stream of the coin that decides the order of the two draws of ONE
    # leaf: whether the field type is drawn before the theme field or after
    # it. The two orders give different mixes of field types, so the coin
    # keeps both of them in the run.
    LEAF_ORDER_COIN_STREAM = 86

    # The stream of the draw that picks the theme field (the `categoryid`) of
    # one leaf, out of the categories the scope's archive holds.
    THEME_FIELD_STREAM = 87

    # The stream of the coin that decides whether one alpha belongs to the
    # uniform arm. The uniform arm is the share of the alphas whose fields
    # are drawn with NO weights: it is the only unbiased sample of the
    # average of a context cell, and it is the only sample the cache of
    # the draw learns from (see `Functions/evolve/scoring.py`).
    ARM_STREAM = 88

    # The stream of the draw that picks the dataset of one leaf, out of the
    # datasets the scope holds.
    DATASET_STREAM = 89

    # The stream of the draw that picks the subcategory of one leaf, out of
    # the subcategories of its category.
    SUBCATEGORY_STREAM = 90

    # The stream of the per-call neutralization weights: every call of
    # `_draw_neutralization` draws a fresh weight for every allowed mode
    # from this stream, so no mode keeps a fixed advantage across calls.
    NEUTRALIZATION_WEIGHT_STREAM = 91

    # The stream of the shared horizon drawn once per leaf / post node: every
    # windowed wrapper of one node runs over the same `d`, so the wrappers of
    # a leaf ask their questions over one horizon instead of five.
    HORIZON_STREAM = 92

    # Recipe branch coins: 50/50 between a named recipe and the primitive
    # random draw, at the leaf (unary/group) and at the binary join. The
    # recipe indices then come from their own stream so the coin stays a coin.
    RECIPE_COIN_STREAM = 93
    RECIPE_PICK_STREAM = 94
    RECIPE_BRANCH_COIN_STREAM = 95
    RECIPE_BINARY_COIN_STREAM = 96

    # The share of a `regular` run drawn by the exploration arm (see
    # `draw_arm`): the flat cycle over the draw's levels, so a run covers
    # every dataset of a scope before it repeats one. The rest of the run is
    # the uniform arm, which is the only arm the cache learns from.
    EXPLORATION_SHARE = 0.2

    # Max trade caps the size of a single trade. It is not one value for the
    # project: it follows the region. China is a market where a single trade
    # can be large enough to move the position, so the cap stays off there; in
    # Asia the cap is on.
    #
    # The platform accepts both values in every region, so this is a rule of
    # the project rather than a constraint of the platform.
    MAX_TRADE_BY_REGION = {
        "ASI": "ON",
        "CHN": "OFF",
    }

    # The value used in a region the table above does not name.
    MAX_TRADE_DEFAULT = "OFF"

    def __init__(self, catalog, scope_pool, theme_field, operator_limit, join_cost,
                 post_wrappers, sub_category=(), dataset=(), neutralization=(),
                 cache=None, transition_cache=None):
        if operator_limit > self.PLATFORM_OPERATOR_LIMIT:
            raise ValueError(
                f"OPERATOR_LIMIT = {operator_limit} is over the platform limit "
                f"of {self.PLATFORM_OPERATOR_LIMIT} operators per expression."
            )
        self.catalog = catalog
        # The pool of scopes this builder draws from. Every alpha of the run
        # draws its own scope out of it (see `_draw_scope`), so one builder
        # serves alphas of several regions, delays and universes.
        #
        # The pool is the shape of `config/scopes.yaml`: a region, the
        # (region, delay) pairs it supports, and the universes of each pair.
        self.scope_pool = scope_pool
        # The categories the draws are restricted to. Empty means the category
        # is drawn from the archive of the scope, per leaf (see
        # `_draw_theme_field`).
        self.theme_field = list(theme_field) if theme_field else []
        # The subcategories and the datasets the draws are restricted to.
        # Empty means every subcategory / every dataset.
        self.sub_category = list(sub_category) if sub_category else []
        self.dataset = list(dataset) if dataset else []
        # The neutralizations the alpha is measured with. Empty means the
        # measured draw (see `_draw_neutralization`); a non-empty list forces
        # the neutralization to one of the modes it names.
        self.neutralization = list(neutralization) if neutralization else []
        self.operator_limit = operator_limit
        self.join_cost = join_cost
        self.post_wrappers = post_wrappers
        # The cache of the draw: six levels of probabilities, one row each.
        # It is None when there is no cache yet, and then every draw is
        # uniform — the mechanism starts from the neutral draw and
        # separates from it as the cache fills.
        self.cache = cache
        # The transition cache of the operator chain. Built once in the parent
        # and handed to the workers like `cache`, so the workers only read it.
        self.transition_cache = transition_cache
        self._chain_context = [encode_state(self.START_STATE), encode_state(self.START_STATE)]
        # The mode of the run. It decides the share of the uniform arm (see
        # `draw_arm`): the modes that exploit the weights draw everything
        # with them, and the modes that collect keep the share of the
        # constant.
        #
        # None means the run names no mode — the builder is then not told
        # what the run is, and the share is the constant alone.
        self.mode: str | None = None
        # The scope of the alpha being built, set by `draw_fields` so the
        # transition cache can read the (region, delay) cell of the draw.
        self.scope_context: dict | None = None
        # The arm of the alpha being built. It is drawn ONCE per alpha, so
        # an alpha is either entirely weighted or entirely uniform: an
        # alpha that mixed the two would describe neither.
        self.arm = "weighted"
        # The flat cycles of the exploration arm, one per level of the draw
        # (region, delay, universe, category, subcategory, dataset). They are
        # kept for the life of the builder, so the cycle spans the alphas of
        # one worker and not a single alpha.
        self.cycles = {}
        # The GROUP field is drawn per expression (see `build`), not once for
        # the builder: one builder serves every alpha of a worker, so a field
        # drawn here would be shared by all of them. The two attributes hold
        # the field of the expression being built.
        self.group_frame = None
        self.group_id: str | None = None
        # The (subfamily, horizon-bucket) signatures one expression already
        # carries, so a later wrapper does not ask the same question over
        # the same horizon again while a fresh one is in the pool. Reset at
        # the top of `build`; a rejected attempt restores its snapshot.
        self._used_signatures: set[tuple[str, int | None]] = set()

        # Operator pools per level, richest first. `build` falls to the next
        # level when no expression of the current one fits the operator limit.
        # Each level is (binary, unary, group, variadic); a level with no
        # variadic pool joins with binary operators only.
        calm = tuple(
            [name for name in pool if name not in self.REPEATING]
            for pool in (self.BINARY_POOL, self.UNARY_POOL, self.GROUP_POOL)
        )
        self.levels = (
            (self.BINARY_POOL, self.UNARY_POOL, self.GROUP_POOL, self.VARIADIC_POOL),
            (self.BINARY_POOL, self.UNARY_POOL, self.GROUP_POOL, []),
            calm + ([],),
            (["add"], self.UNARY_POOL, self.GROUP_POOL, []),
            (["add"], [], [], []),
        )

    @classmethod
    def _code_text(cls, expression):
        """The text of `expression` with everything that is not code removed.

        The comment, the string literals and the keyword arguments are not
        code, so they are not counted. The order matters: a backfill inside
        the comment of the readable form must not be counted, so the comment
        goes first.
        """
        text = cls.OPERATOR_COMMENT.sub(" ", expression)
        text = cls.OPERATOR_STRING.sub("''", text)
        text = cls.OPERATOR_ASSIGNMENT.sub("", text)
        return text

    @classmethod
    def _operator_counts(cls, expression):
        """Both operator counts of one expression, from one code text.

        The platform count and the effective (project) count differ only by
        the free backfill calls, and both are read on the same code text, so
        computing them together halves the regex passes of `_profile` without
        changing either number.
        """
        text = cls._code_text(expression)
        platform = len(cls.OPERATOR_CALL.findall(text)) + len(cls.OPERATOR_INFIX.findall(text))
        return platform, platform - len(cls.OPERATOR_BACKFILL.findall(text))

    @classmethod
    def operator_count(cls, expression):
        """The number of operators the platform counts in `expression`.

        The platform counts a function call and an infix arithmetic or
        comparison operator alike. Measured on the 493 archived alphas: the
        platform's own `operatorCount` equals this count for 493 of 493 of
        them, with a residual of zero.

        The comment, the string literals and the keyword arguments are not
        code and are not counted.

        This is the number the PLATFORM charges. The number the PROJECT
        charges — the one that exempts the backfill operators — is
        `effective_operator_count`.
        """
        return cls._operator_counts(expression)[0]

    @classmethod
    def effective_operator_count(cls, expression):
        """The number of operators the PROJECT charges in `expression`.

        The rule of the Power Pool Alpha (BRAIN Consultant, "Power Pool
        Alpha", section 3.1): every use of `ts_backfill` or `group_backfill` is
        free. The count is therefore the platform's count MINUS the number
        of backfill calls in the rendered text.

        It is counted on the TEXT and not on the tree: the tree holds one
        node per operator call, but a rendering operator (`group_sum`, ...)
        repeats its argument, so the text carries more backfill calls than
        the tree has nodes. The CSV carries the text, so the number has to be
        derivable from the text alone.

        The rule holds for EVERY mode: the exemption is a rule of the
        project, not a mode. What differs per mode is the BUDGET the number
        is compared against.
        """
        return cls._operator_counts(expression)[1]

    @staticmethod
    def _pick(pool):
        return pool[IntegerSampler.sample((0, len(pool) - 1), None, ExpressionBuilder.PICK_STREAM)]

    def _pick_with_chain(self, pool, key_fn):
        """Pick one name of `pool`, using the learned chain when it has data."""
        chosen = self._chain_pick(pool, key_fn)
        if chosen is not None:
            return chosen
        return self._pick(pool)

    def _sample(self, field_type, count, scope, theme_field=(), exclude=frozenset(),
                dataset=None):
        """Draw `count` fields of one type from one scope's archive.

        `dataset` narrows the draw to one dataset of the scope; None keeps
        every dataset the configuration allows.
        """
        narrowed = self.dataset if dataset is None else [dataset]
        return self.catalog.sample_field_ids(
            scope["region"], scope["delay"], scope["universe"],
            field_type, count, theme_field=theme_field,
            sub_category=self.sub_category, dataset=narrowed,
            exclude=exclude,
        )

    def _draw_scope(self):
        """Draw the scope this alpha is built for: region, delay, universe.

        The scope is drawn PER ALPHA, not once per run: a run that draws one
        scope for all of its alphas spends the whole run in one market, and
        its archive says nothing about the others.

        The three steps follow the shape of `config/scopes.yaml`: region,
        then the (region, delay) pair, then the universe of the pair. Each
        step is uniform over its own level, so a region with many pairs
        (USA 2, EUR 2) is not favoured over one with a single pair.

        The universe of a region is the same at every delay it supports
        (verified for all 11 regions), so a universe drawn out of the pair is
        legal for the delay that was drawn.

        When the run has a cache, the three steps are drawn out of it: the
        cache holds the probability of every region, of every (region, delay)
        and of every (region, delay, universe). A level the operator FIXED
        has one candidate and is not drawn at all — there is nothing to
        choose, and nothing to learn.
        """
        regions = self.scope_pool["regions"]
        cycled = self._cycle("region", regions)
        if cycled is not None:
            region = cycled
        elif self.cache is None or self.arm != "weighted":
            region = regions[IntegerSampler.sample(
                (0, len(regions) - 1), None,
                ExpressionBuilder.REGION_STREAM,
            )]
        else:
            rng = np.random.default_rng([
                int.from_bytes(os.urandom(8), "big"),
                ExpressionBuilder.REGION_STREAM,
            ])
            region = self.cache.pick(
                "region", [(str(name),) for name in regions], rng)[0]
        pairs = self.scope_pool["pairs_by_region"][region]
        cycled = self._cycle("delay", pairs)
        if cycled is not None:
            pair = cycled
        elif self.cache is None or self.arm != "weighted":
            pair = pairs[IntegerSampler.sample(
                (0, len(pairs) - 1), None, ExpressionBuilder.DELAY_STREAM
            )]
        else:
            rng = np.random.default_rng([
                int.from_bytes(os.urandom(8), "big"),
                ExpressionBuilder.DELAY_STREAM,
            ])
            picked = self.cache.pick(
                "delay",
                [(str(region), str(pair["delay"])) for pair in pairs],
                rng,
            )
            pair = next(p for p in pairs if str(p["delay"]) == picked[1])
        universes = self.scope_pool["universes_by_pair"][(region, pair["delay"])]
        cycled = self._cycle("universe", universes)
        if cycled is not None:
            universe = cycled
        elif self.cache is None or self.arm != "weighted":
            universe = universes[IntegerSampler.sample(
            (0, len(universes) - 1), None, ExpressionBuilder.UNIVERSE_STREAM
        )]
        else:
            rng = np.random.default_rng([
                int.from_bytes(os.urandom(8), "big"),
                ExpressionBuilder.UNIVERSE_STREAM,
            ])
            picked = self.cache.pick(
                "universe",
                [(str(region), str(pair["delay"]), str(name))
                 for name in universes],
                rng,
            )
            universe = next(
                name for name in universes if str(name) == picked[2]
            )
        return {"region": region, "delay": pair["delay"], "universe": universe}

    def _categories_of(self, scope, field_type):
        """The categories the scope's archive holds for one field type.

        The count is taken under the subcategory and dataset filters, so a
        category that the configured dataset does not belong to does not
        count as held: the draw may only pick fields the filters allow.
        """
        return self.catalog.categories_of(
            scope, field_type, self.sub_category, self.dataset,
        )

    def _scope_categories(self, scope):
        """The categories the scope holds, over both field types.

        The theme field of a leaf is drawn from this list: it is the set of
        categories the market has, whatever the type of the leaf is. A
        category that only one of the two types holds is still in it — the
        leaf picks the type it can read.
        """
        categories = {}
        for field_type in ("MATRIX", "VECTOR"):
            categories.update(self._categories_of(scope, field_type))
        return categories

    def _pool_size(self, scope, field_type):
        """The number of fields of one type a draw may pick in one scope."""
        cache = self.catalog.cache.open(scope, field_type)
        size = self.catalog.drawable_positions(
            cache, (), self.sub_category, self.dataset,
        ).size
        cache.close()
        return size

    def pools_of(self, scope):
        """The pool size of every field type in one scope.

        The pool is what a scope can serve: the number of fields a draw may
        pick, per field type. It is read from the archives of the scope, so
        it says what that market holds and not what the region holds on
        average.

        The count is the count the DRAW sees: it is read under the
        subcategory, dataset and value-score filters (`_pool_size`), not the
        raw size of the archive. The raw size would say "MATRIX=24334" for
        a scope where the draw may only pick 459 fields — a number the
        operator cannot use to tell whether the scope has enough to serve.
        """
        pools = {}
        for field_type in ("MATRIX", "VECTOR", "GROUP"):
            pools[field_type] = self._pool_size(scope, field_type)
        return pools

    def _draw_theme_field(self, scope, categories):
        """Draw the theme field (the `categoryid`) of one leaf.

        The configured `THEME_FIELD` narrows the list before the draw (see
        `_narrowed`). A configured category that the scope does not hold at
        all is an error the operator has to see: the configuration names a
        theme the market does not have, and silently drawing another one
        would hide it (see `_check_theme_field`).

        When the run has a cache, the category is not drawn uniformly: the
        cache holds the probability of every category of every scope, and
        the name is drawn out of it. A category the cache has never seen is
        still reachable, because the floor of the draw gives it a share.
        """
        names = sorted(categories)
        if not names:
            return None
        cycled = self._cycle("category", names)
        if cycled is not None:
            return cycled
        if self.cache is None or self.arm != "weighted":
            return names[IntegerSampler.sample(
                (0, len(names) - 1), None, ExpressionBuilder.THEME_FIELD_STREAM
            )]
        rng = np.random.default_rng([
            int.from_bytes(os.urandom(8), "big"),
            ExpressionBuilder.THEME_FIELD_STREAM,
        ])
        path = (str(scope["region"]), str(scope["delay"]), str(scope["universe"]))
        keys = [path + (str(name),) for name in names]
        picked = self.cache.pick("category", keys, rng)
        return next(name for name in names if str(name) == picked[len(path)])

    def _draw_subcategory(self, scope, field_type, category, excluded=()):
        """Draw the subcategory of one leaf, out of the subcategories of its category.

        The subcategory is the level between the category and the dataset.
        Without it the draw would skip a level of the hierarchy that the
        catalog really has: 965 subcategories sit under 444 categories, and
        a category whose subcategories differ in quality would be drawn as
        if they were one thing.

        It is drawn the way the category is drawn: by the cache of the draw
        when there is one, and uniformly when there is not.
        """
        subcategories = self.catalog.subcategories_of(
            scope, field_type, category, self.sub_category, self.dataset,
            exclude=excluded,
        )
        names = sorted(subcategories)
        if not names:
            return None
        cycled = self._cycle("subcategory", names)
        if cycled is not None:
            return cycled
        if self.cache is None or self.arm != "weighted":
            return names[IntegerSampler.sample(
                (0, len(names) - 1), None, ExpressionBuilder.SUBCATEGORY_STREAM
            )]
        rng = np.random.default_rng([
            int.from_bytes(os.urandom(8), "big"),
            ExpressionBuilder.SUBCATEGORY_STREAM,
        ])
        path = (str(scope["region"]), str(scope["delay"]),
                str(scope["universe"]), str(category))
        keys = [path + (str(name),) for name in names]
        picked = self.cache.pick("subcategory", keys, rng)
        return next(name for name in names if str(name) == picked[len(path)])

    def _draw_dataset(self, scope, field_type, category, subcategory, excluded=()):
        """Draw the dataset of one leaf, out of the datasets of its subcategory.

        The tiers of the draw are category -> subcategory -> dataset -> field,
        and the field is drawn uniformly inside the dataset. That is the change
        of behaviour the mechanism asks for: drawing the field uniformly
        over the whole category would draw the big datasets far more often
        than the small ones (measured: the `model` category holds 40% of
        the fields of a scope).

        The dataset is drawn the way the category is drawn: by the
        posterior of the ledger when there is one, and uniformly when there
        is not. The attribution key is (datasetid, type), because the same
        dataset id carries two disjoint sets of fields in MATRIX and in
        VECTOR.

        `excluded` holds the field ids the leaves before this one took. A
        dataset whose every field is excluded is not a candidate any more:
        it has nothing left to offer. Without this, an expression of two
        leaves could come out with ONE field (measured: USA delay 0
        TOPSP500, the `other351` dataset holds a single field).
        """
        datasets = self.catalog.datasets_of(
            scope, field_type, category, self.sub_category, self.dataset,
            exclude=excluded,
        )
        names = sorted(datasets)
        if not names:
            return None
        cycled = self._cycle("dataset", names)
        if cycled is not None:
            return cycled
        if self.cache is None or self.arm != "weighted":
            return names[IntegerSampler.sample(
                (0, len(names) - 1), None, ExpressionBuilder.DATASET_STREAM
            )]
        rng = np.random.default_rng([
            int.from_bytes(os.urandom(8), "big"),
            ExpressionBuilder.DATASET_STREAM,
        ])
        path = (str(scope["region"]), str(scope["delay"]),
                str(scope["universe"]), str(category), str(subcategory))
        keys = [path + (str(name), str(field_type)) for name in names]
        picked = self.cache.pick("dataset", keys, rng)
        return next(name for name in names if str(name) == picked[len(path)])

    def _check_theme_field(self, scope):
        """The configured catalog filters the scope does not hold at all.

        The theme field of a leaf is drawn out of the categories the scope
        holds, so a configured theme that the scope does not hold would
        leave the leaf with nothing to read. The operator has to see it:
        the configuration names a theme the market does not have.

        The same holds for the two deeper levels: a subcategory or a dataset
        the scope does not hold leaves the leaf with nothing to read. The
        check is per SCOPE and not per run, because a scope that does not
        hold the filter is a fact about that market: the run draws its scope
        per alpha, so the scope that fails is the one the alpha would have
        been built for.

        The three levels nest, so the check reports the deepest level that
        is missing — a subcategory that names a dataset the scope does not
        hold is reported as the dataset, because that is the level the
        operator named that the market does not have.

        A level that the scope DOES hold can still leave nothing to draw,
        because the value-score cut removes its rows. That is a different
        fact from a missing level, and it is reported as one: the operator
        would otherwise read "this market has no such theme" and go looking
        for the wrong thing.
        """
        if not (self.theme_field or self.sub_category or self.dataset):
            return
        # The levels are checked from the deepest to the shallowest, so the
        # level the operator named last — the one that actually emptied the
        # pool — is the one reported.
        for level, names in (("DATASET", self.dataset),
                             ("SUB_CATEGORY", self.sub_category)):
            absent = [name for name in names
                      if not self._holds(scope, level, name)]
            if absent:
                raise ValueError(
                    f"{level}={absent} has no drawable field in "
                    f"{self.catalog.cache.key(scope)} — "
                    + self._why_not_drawable(scope, level, absent)
                )
        held = self._scope_categories(scope)
        missing = [name for name in self.theme_field if name not in held]
        if missing:
            raise ValueError(
                f"THEME_FIELD={missing} has no field in "
                f"{self.catalog.cache.key(scope)} — the configured theme is "
                f"not in this scope."
            )

    def _why_not_drawable(self, scope, level, names):
        """Why the scope holds the level but the draw has nothing of it.

        Three reasons are possible, and they are told apart by reading the
        archive with each filter relaxed in turn:

        - The scope does not hold the level at all: the operator named a
          theme / subcategory / dataset this market does not have.
        - The scope holds it, but it is not under the OTHER level the
          operator named: a dataset that belongs to another subcategory is
          empty once the subcategory filter is applied.
        - The scope holds it under every level, but every row of it is cut
          by the value-score filter: the level is there, and the cut on
          `dataset_valueScore` is what empties it.

        The reason is reported with the number that caused it, because the
        operator cannot see the score from the knobs he sent.
        """
        cut = self.catalog.max_value_score
        sub_category = self.sub_category
        dataset = self.dataset
        if level == "DATASET":
            dataset = []
        elif level == "SUB_CATEGORY":
            sub_category = []
        for field_type in ("MATRIX", "VECTOR", "GROUP"):
            cache = self.catalog.cache.open(scope, field_type)
            try:
                # Step 1 — is the level in this scope at all? No other level
                # and no score cut is applied, so a level that exists here
                # is found even when the config puts it in an empty
                # intersection.
                all_rows = self.catalog.drawable_positions(
                    cache, (), (), (), ignore_value_score=True,
                )
                if all_rows.size == 0:
                    continue
                column = cache.column("subcategoryid" if level == "SUB_CATEGORY"
                                      else "datasetid")
                held = np.isin(column[all_rows], names)
                if not held.any():
                    continue
                # Step 2 — is it under the OTHER level of the config? The
                # catalog levels nest, so a dataset of another subcategory
                # gives an empty intersection while both values are legal.
                other_rows = self.catalog.drawable_positions(
                    cache, (), sub_category, dataset,
                    ignore_value_score=True,
                )
                if other_rows.size == 0 or not np.isin(column[other_rows], names).any():
                    return self._why_empty_intersection(scope, level, names, cache)
                # Step 3 — the intersection holds it; the score says why
                # the draw sees nothing: every one of those rows is above
                # the cut.
                scores = cache.column("dataset_valueScore")[other_rows]
                worst = float(np.nanmax(scores[np.isin(column[other_rows], names)]))
                if cut is not None and worst > cut:
                    return (
                        f"the scope holds it, but its dataset_valueScore "
                        f"({worst:g}) is above MAX_VALUE_SCORE ({cut:g})."
                    )
                return "the configured level is not in this scope."
            finally:
                cache.close()
        return "the configured level is not in this scope."

    def _why_empty_intersection(self, scope, level, names, cache):
        """The level is held, but not under the OTHER level of the config.

        The three catalog levels nest: a dataset lives under exactly one
        subcategory, and a subcategory under exactly one category. So a
        config that names a dataset of one subcategory and a subcategory of
        another names an EMPTY intersection — and the operator sees two
        values that are each legal and a pool that is empty.
        """
        if level == "DATASET" and self.sub_category:
            other = cache.column("subcategoryid")
            owners = sorted({str(v) for v in other[np.isin(cache.column("datasetid"), names)]})
            if owners:
                return (
                    f"the scope holds it, but under "
                    f"{'/'.join(owners)} — not under "
                    f"{'/'.join(self.sub_category)}."
                )
        if level == "SUB_CATEGORY" and self.dataset:
            other = cache.column("datasetid")
            owners = sorted({str(v) for v in other[np.isin(cache.column("subcategoryid"), names)]})
            if owners:
                return (
                    f"the scope holds it, but its datasets are "
                    f"{'/'.join(owners)} — not {('/'.join(self.dataset))}."
                )
        return "the configured level is not under the other levels of the config."

    def _holds(self, scope, level, name):
        """Whether the scope holds at least one field of that catalog level.

        `level` is "SUB_CATEGORY" or "DATASET": the column of the archive
        that holds the value. The check is over the rows the draw may pick,
        so the value scores cut rows out of the answer too.

        The level that is being checked is checked on its OWN: the other
        levels are not part of the filter. A check for "does the scope hold
        this dataset" that filtered on the subcategory would answer "no"
        whenever the dataset belongs to another subcategory — and that is
        exactly the case the operator has to be told about, not one that
        makes the check pass.
        """
        for field_type in ("MATRIX", "VECTOR", "GROUP"):
            cache = self.catalog.cache.open(scope, field_type)
            try:
                positions = self.catalog.drawable_positions(
                    cache, (), (), (),
                )
                if positions.size == 0:
                    continue
                column = cache.column("subcategoryid" if level == "SUB_CATEGORY"
                                      else "datasetid")
                if np.isin(column[positions], name).any():
                    return True
            finally:
                cache.close()
        return False

    def _draw_leaf(self, scope, excluded):
        """Draw the field of one leaf: its type, its category and its id.

        The two draws — the field type and the theme field — happen in one of
        two orders, and a coin decides which one comes first. The two orders
        give different mixes of field types, so the coin keeps both of them
        in the run: a category drawn first can only be read by a type that
        has fields in it, which biases the draw towards the type that covers
        more categories.

        The field id is drawn from the category, and the ids the other leaves
        already took are excluded, so the leaves of one expression read
        different fields.
        """
        types = ("MATRIX", "VECTOR")
        type_first = IntegerSampler.sample(
            (0, 99), None, ExpressionBuilder.LEAF_ORDER_COIN_STREAM
        ) > 70
        # A type whose pool is below its floor counts as empty: a scope with
        # a single VECTOR field is not read for its VECTOR leaves.
        usable = sorted(
            field_type
            for field_type in types
            if self._pool_size(scope, field_type) >= self.MIN_POOL_SIZE[field_type]
        )
        if not usable:
            return None, None, None

        if type_first:
            field_type = usable[IntegerSampler.sample(
                (0, len(usable) - 1), None, ExpressionBuilder.FIELD_TYPE_STREAM
            )]
            categories = self._narrowed(self._categories_of(scope, field_type))
            if not categories:
                # This scope has no field of this type in the configured
                # theme: read the other one.
                other = [t for t in usable if t != field_type]
                if not other:
                    return None, None, None
                field_type = other[0]
                categories = self._narrowed(self._categories_of(scope, field_type))
                if not categories:
                    return None, None, None
            category = self._draw_theme_field(scope, categories)
        else:
            category = self._draw_theme_field(
                scope, self._narrowed(self._scope_categories(scope))
            )
            readable = [
                field_type
                for field_type in usable
                if category in self._categories_of(scope, field_type)
            ]
            if not readable:
                return None, None, None
            field_type = readable[IntegerSampler.sample(
                (0, len(readable) - 1), None, ExpressionBuilder.FIELD_TYPE_STREAM
            )]

        # The tiers of the draw: category, then subcategory inside it, then
        # dataset inside the subcategory, then the field inside the dataset.
        # The field is drawn uniformly INSIDE the dataset, which is the
        # change of behaviour the mechanism asks for — drawing it uniformly
        # over the whole category would draw the big datasets far more often
        # than the small ones (measured: the `model` category holds 40% of the
        # fields of a scope).
        subcategory = self._draw_subcategory(scope, field_type, category, excluded)
        if subcategory is None:
            return None, None, None
        dataset = self._draw_dataset(scope, field_type, category, subcategory,
                                     excluded)
        if dataset is None:
            return None, None, None
        frame = self._sample(field_type, 1, scope, [category], excluded,
                             dataset=dataset)
        if frame.empty:
            return None, None, None
        return field_type, category, frame.iloc[0]

    def _narrowed(self, categories):
        """The categories of a scope that the configured theme allows."""
        if not self.theme_field:
            return categories
        return {name: count for name, count in categories.items()
                if name in self.theme_field}
    def _draw_group(self, scope, field_meta):
        """Draw the GROUP field the group operators of the expression group by.

        A GROUP field is not an alpha input: it says what the stocks are
        grouped into (a sector, an industry, a market). It comes from the
        theme field of the expression, so the grouping says something about
        the fields the alpha reads.

        A scope that holds no GROUP field of that theme gets none: the
        expression then simply has no group operator, which the builder's
        levels already allow (a level with no group pool joins with binary
        operators only). The same goes for a GROUP pool below its minimum:
        a scope with a single GROUP field is not read for its group
        operators instead of reusing one id.

        The dataset and subcategory filters apply to the GROUP field as
        well: a GROUP field is a field of the catalog, so a dataset the
        operator excluded is excluded here too. Only eight datasets carry
        GROUP fields, so a dataset filter that names another one turns the
        group operators off — that is the honest outcome, not a leak.
        """
        if scope is None:
            return None
        categories = self._categories_of(scope, "GROUP")
        if not categories:
            return None
        themes = []
        if field_meta is not None and len(field_meta) > 0:
            themes = [str(value) for value in field_meta["categoryid"].tolist()]
        if themes:
            narrowed = {name: count for name, count in categories.items()
                        if name in themes}
            if not narrowed:
                return None
            categories = narrowed
        names = sorted(
            name for name, count in categories.items()
            if count >= self.MIN_POOL_SIZE["GROUP"]
        )
        if not names:
            return None
        category = names[IntegerSampler.sample(
            (0, len(names) - 1), None, ExpressionBuilder.THEME_FIELD_STREAM
        )]
        frame = self._sample("GROUP", 1, scope, [category])
        return None if frame.empty else frame

    def skip_reason(self, scope):
        """Why this scope could not serve a field, in one line.

        A scope that serves no field is skipped, not an error — but a run
        that skipped EVERY alpha must be able to say why, and the two
        reasons are different facts:

        - `pool_below_min_size`: the scope holds fields of a usable type,
          but fewer than the floor of that type (`MIN_POOL_SIZE`). The
          configuration is too narrow for this market — the scope would
          need a wider dataset, or a dataset this scope actually holds.
        - `no_fields_in_scope`: the scope holds no field at all of a
          usable type, or none in the configured theme.

        The counts are the counts the DRAW sees: they are read under the
        subcategory and dataset filters (`_pool_size`), not the raw size
        of the archive. The reason has to name the pool that was actually
        too small — the raw size of the archive would say "MATRIX=175"
        for a scope where the draw sees no MATRIX field at all.

        The counts are read from the archives of the scope, so the reason
        is about THIS scope and not about the region on average.
        """
        pools = {}
        for field_type in ("MATRIX", "VECTOR", "GROUP"):
            pools[field_type] = self._pool_size(scope, field_type)
        usable = [name for name in ("MATRIX", "VECTOR")
                  if pools[name] >= self.MIN_POOL_SIZE[name]]
        key = (f"{scope['region']}_{scope['delay']}_{scope['universe']}: "
               + ", ".join(f"{name}={pools[name]}"
                           for name in ("MATRIX", "VECTOR", "GROUP")))
        if usable:
            return f"pool_below_min_size ({key}; min {self.MIN_POOL_SIZE})"
        return f"no_fields_in_scope ({key})"

    def draw_arm(self):
        """Draw the arm of the next alpha: weighted, uniform or exploration.

        The arm is drawn ONCE per alpha, before any leaf is drawn, so an
        alpha is either entirely weighted or entirely uniform: an alpha that
        mixed the two would describe neither, and the flag in the ledger
        would say nothing.

        The uniform arm is the share of the alphas whose fields are drawn
        with no weights at all. It is the only unbiased sample of the
        average of a context cell, and it is the only sample the cache of
        the draw learns from — so the share is a fixed number and not
        something the mechanism can talk itself out of.

        The exploration arm is a `regular`-only share of `EXPLORATION_SHARE`:
        the same unweighted draw, but each level of it is taken from a flat
        cycle (see `ShuffledCycle`) instead of a fresh uniform draw, so a
        scope's datasets are all covered before one repeats. It does not
        teach the cache, for the same reason the uniform arm is the only
        teacher: the cycle is a choice of the mechanism, not a sample.

        The share depends on the MODE of the run: a mode that exploits the
        weights (`const.EXPLOIT_MODES`) has a share of zero, so every alpha
        of the run is drawn with the cache. `regular` splits its share
        between the uniform arm and the exploration arm; any other mode
        keeps `const.UNIFORM_ARM_PROBABILITY`.
        """
        coin = IntegerSampler.sample(
            (0, 99), None, ExpressionBuilder.ARM_STREAM
        )
        if self.mode == "regular":
            exploration = int(ExpressionBuilder.EXPLORATION_SHARE * 100)
            uniform = int(const.uniform_arm_probability(self.mode) * 100)
            if coin < exploration:
                self.arm = "exploration"
            else:
                self.arm = "uniform" if coin < uniform else "weighted"
            return self.arm
        threshold = int(const.uniform_arm_probability(self.mode) * 100)
        self.arm = "uniform" if coin < threshold else "weighted"
        return self.arm

    def _cycle(self, level: str, items: list[_CycleItem]) -> _CycleItem | None:
        """The next item of the flat cycle of `level`, over `items`.

        None outside the exploration arm: every other arm keeps its own draw
        (uniform or weighted), so the cycle never advances and no existing
        draw changes.
        """
        if self.arm != "exploration":
            return None
        cycle = self.cycles.setdefault(level, ShuffledCycle())
        return cycle.next(items)

    def draw_fields(self, n):
        """Draw the fields of one alpha, their types, and the scope they belong to.

        Each leaf draws its own field: its type, its theme field (the
        `categoryid`) and its field id, out of the scope the alpha is built
        for. The scope itself — region, delay, universe — is drawn per alpha
        too, so a run covers many markets instead of one.

        The leaves of one expression read different fields: a field id that
        one leaf took is excluded from the draws of the leaves after it. A
        repeat of one field inside an expression is not drawn here: it
        depends on the operator budget of the tree, so it is decided while
        the tree is built (see `_leaves`).

        Returns the list of drawn field types, the drawn field ids, the drawn
        scope, and the drawn rows as a frame carrying every column the
        archive holds, in draw order.
        """
        scope = self._draw_scope()
        self.scope_context = scope
        self._check_theme_field(scope)
        field_types, field_ids, rows = [], [], []
        excluded = set()
        for _ in range(n):
            field_type, category, row = self._draw_leaf(scope, excluded)
            if row is None:
                continue
            field_types.append(field_type)
            field_ids.append(row["fieldid"])
            rows.append(row)
            excluded.add(row["fieldid"])

        drawn = pd.DataFrame(rows)
        return field_types, field_ids, scope, drawn

    def _draw_decay(self, family):
        """Draw the decay the platform smooths the positions with.

        Decay 0 keeps every position as the alpha asks for it; a larger value
        carries yesterday's position forward, which lowers turnover and costs
        some of the signal's freshness.

        The range depends on the family the neutralization puts the alpha in
        (see `DECAY_BY_FAMILY`), because the neutralization and the decay are
        one decision: the neutralization says how much of the signal survives,
        and the decay says how fast the surviving signal may change. The MOD
        family is measured with a decay of 11 to 20, which raises its gate
        score by +0.0283 on the held-out halves of the archive (positive in
        93 % of 60 splits); the other two families keep the range the whole
        archive was drawn with.
        """
        return IntegerSampler.sample(
            self.DECAY_BY_FAMILY[family], None, self.DECAY_STREAM,
            distribution="uniform",
        )

    def _draw_neutralization(self, scope=None):
        """Draw the exposure the platform neutralizes.

        Neutralization removes a common factor from the positions: MARKET
        removes the market beta, INDUSTRY and SUBINDUSTRY remove the exposure
        to peers, and the statistical modes remove structure the platform
        estimates. Which one is right depends on the alpha, so the draw picks
        among them. There is no fixed weight table: every call draws a fresh
        weight for every allowed mode from `NEUTRALIZATION_WEIGHT_RANGE`
        (see `_neutralization_weights`), so the emphasis changes per call
        instead of favouring the same modes for the whole run. Over many
        calls every mode has the same expected weight, because the weights
        themselves are drawn from the same range; within one call the draw
        is weighted by that call's weights.

        The draw is narrowed by the REGION of the scope: the platform does
        not offer the same modes everywhere, and a mode it does not offer
        is refused before the simulation is created (HTTP 400, measured
        2026-11-28). AMR accepts six of the eleven modes of the project
        (see `NEUTRALIZATIONS_BY_REGION`); every other region accepts all
        of them. Only the allowed modes receive weights in that call.

        A configured `NEUTRALIZATION` FORCES the mode: the draw then picks
        among the modes it names, UNIFORMLY — the per-call weights are
        weights of the moment, and an archive drawn with them is not the
        experiment the operator asked for when they named two modes to
        compare. A mode the region does not accept is dropped, and a knob
        that names ONLY such modes is a configuration error: the platform
        would refuse every alpha of the run.
        Forcing the neutralization also FORCES the family, so the
        decay and the truncation follow it (see `DECAY_BY_FAMILY` and
        `TRUNCATION_BY_FAMILY`): the three settings are one decision.
        """
        region_value = (scope or {}).get("region")
        region = region_value if isinstance(region_value, str) else ""
        allowed = self.NEUTRALIZATIONS_BY_REGION.get(region, self.NEUTRALIZATIONS)
        if self.neutralization:
            modes = [name for name in self.neutralization if name in allowed]
            if not modes:
                raise ValueError(
                    f"NEUTRALIZATION={list(self.neutralization)} names no mode "
                    f"the platform accepts in region {region}: it accepts "
                    f"{list(allowed)}."
                )
            return modes[
            IntegerSampler.sample(
                    (0, len(modes) - 1), None,
                self.NEUTRALIZATION_STREAM, distribution="uniform",
            )
            ]
        weights = self._neutralization_weights(allowed)
        ticket = FloatSampler.sample(
            (0.0, sum(weights)), None,
            self.NEUTRALIZATION_STREAM, distribution="uniform",
        )
        for name, weight in zip(allowed, weights, strict=True):
            if ticket < weight:
                return name
            ticket -= weight
        return allowed[-1]

    def _neutralization_weights(self, allowed):
        """Fresh random weights for one neutralization draw, one per mode.

        Drawn anew on every call from `NEUTRALIZATION_WEIGHT_RANGE`, so a
        mode's advantage lasts exactly one draw. The range is narrow
        (0.9..1.1), so the weights in one call differ only slightly and no
        allowed mode is ever excluded by its weight.
        """
        low, high = self.NEUTRALIZATION_WEIGHT_RANGE
        return [
            FloatSampler.sample(
                (low, high), None,
                self.NEUTRALIZATION_WEIGHT_STREAM, distribution="uniform",
            )
            for _ in allowed
        ]

    def _draw_truncation(self, family):
        """Draw the cap on the weight of a single stock.

        Truncation is the diversification knob: 0.01 keeps every stock under
        one percent of the book, 0.03 allows a bit more. The draw is balanced,
        so every BUCKET of the range carries the same probability. The buckets
        are uneven in width — they cover 2.0 / 6.7 / 17.5 / 23.8 / 50.0 % of
        the range — so a balanced draw leans towards the low end of the band.
        That lean is what the archive rewards: a truncation of 0.01 to 0.011
        inside the MOD family carries a gate score of 0.125 against 0.071 for
        the rest of the family (permutation p = 0.015), with a higher |sharpe|
        (0.514 against 0.333) and a higher fitness (0.278 against 0.147). The
        two costs of that band are real and are paid for: inside MOD the
        turnover rises (0.205 against 0.172) and the concentration failures
        rise with it (35.3 % against 21.7 %). Across the whole archive the
        turnover instead falls (0.166 against 0.191), so the effect is a
        property of the family and not of the band alone.

        The range depends on the family (see `TRUNCATION_BY_FAMILY`). The MOD
        family is measured with a truncation of 0.01 to 0.02, which raises its
        gate score by +0.0356 on the held-out halves of the archive (positive
        in 98 % of 60 splits) and by +0.0793 inside its own decay band; the
        other two families keep the range the whole archive was drawn with.
        """
        return FloatSampler.sample(
            self.TRUNCATION_BY_FAMILY[family], None, self.TRUNCATION_STREAM,
            distribution="balanced",
        )

    def build(self, field_ids, field_types, max_wrappers=2, field_meta=None,
              llm=None, description_llm=None, operators=None, scope=None,
              stats=None, deadline_seconds=None):
        """Build one FASTEXPR from `field_ids` that fits `operator_limit`.

        Layers: a VECTOR field is reduced by one vec_* operator; each leaf gets
        0..max_wrappers MATRIX_UNARY/GROUP wrappers; the leaves are then
        shuffled and joined — by a MATRIX_BINARY operator, or by one VARIADIC
        call over three or more operands — until one expression is left. N=1 is
        the leaf stage alone. Every draw takes fresh OS entropy.

        On top of the joined tree, 0..post_wrappers more wrappers are applied.
        Those transform the combined signal, which the leaf stage cannot
        reach: it only ever wraps a single field.

        The expression is rebuilt with a halving per-leaf wrapper allowance, then
        with poorer pools (see `levels`), until its rendered operator count fits.
        Every field in `field_ids` is used: when `operator_limit` is below the
        floor of the poorest level, `build` raises instead of dropping fields.

        Returns the profile of the built expression. The profile describes the
        whole expression: the data fields it reads, the operators at each
        level, the counts that follow from them, and the rendered expression
        itself under "expression" — so the profile alone is enough to submit
        the alpha, and `replicate` rebuilds the expression from it.
        `field_meta` is the metadata frame of
        the drawn fields (see `draw_fields`); when it is None the profile lists
        the field ids without their metadata. When `llm` and `operators` are
        given, the readable form of the expression is attached to the profile
        under "readable_expression", and the three-line description the
        platform asks for under "description". The two are computed one after
        the other, by the same model (see `_explain`).
        `description_llm` defaults to `llm`.
        `stats` is the worker's `LlmStats` (see `_explain`), and
        `deadline_seconds` overrides the per-alpha LLM budget
        (`const.LLM_ALPHA_DEADLINE_SECONDS`); both are None in a run without a
        model.

        The profile also carries the simulation settings the alpha is measured
        with — decay, neutralization and truncation — because they change what
        a reported sharpe means. They are drawn here, per expression, and the
        caller submits the alpha with the values that the profile records.

        `scope` is the scope the alpha is built for: the market the fields
        were drawn from and the market the alpha is measured on. It is the
        scope `draw_fields` drew for this alpha, and the profile records it
        under "scope".
        """
        if len(field_ids) == 0:
            raise ValueError(
                "build needs at least one field id: the scope has no MATRIX "
                "and no VECTOR field above the pool minimum."
            )
        n = len(field_ids)
        # The GROUP field is drawn here, once per expression, so two alphas of
        # the same batch do not group by the same field: one builder serves
        # every alpha of a worker, so a field drawn once per builder would be
        # shared by all of them. The row is kept whole: its metadata belongs
        # in the profile.
        #
        # The GROUP field comes from the theme field of the expression: a
        # group operator groups by a field of the same theme the alpha reads,
        # so the group says something about the fields it groups.
        self.group_frame = self._draw_group(scope, field_meta)
        self.group_id: str | None = (
            None if self.group_frame is None or self.group_frame.empty
            else str(self.group_frame["fieldid"].iloc[0])
        )
        # The poorest level joins with plain `add` of two rank()s (join_cost
        # each, n-1 joins) and wraps nothing, so each VECTOR leaf adds exactly
        # one vec_*. The floor assumes every leaf is VECTOR (n vec_*), so it
        # depends on n alone: the VECTOR share of a draw is random, and a floor
        # that counts it would raise on some draws and not on others at one limit.
        floor = self.join_cost * (n - 1) + n
        if floor > self.PLATFORM_OPERATOR_LIMIT:
            max_fields = (self.PLATFORM_OPERATOR_LIMIT + self.join_cost) // (self.join_cost + 1)
            raise ValueError(
                f"{n} fields need up to {floor} operators, over the platform "
                f"limit of {self.PLATFORM_OPERATOR_LIMIT}: draw at most "
                f"{max_fields} fields."
            )
        if floor > self.operator_limit:
            raise ValueError(
                f"{n} fields need up to {floor} operators, over "
                f"OPERATOR_LIMIT = {self.operator_limit}: raise "
                f"OPERATOR_LIMIT to {floor} or more (at most "
                f"{self.PLATFORM_OPERATOR_LIMIT}), or draw fewer fields."
            )

        self._used_signatures = set()
        self._chain_context = [encode_state(self.START_STATE), encode_state(self.START_STATE)]
        for pools in self.levels:
            allowance = max(1, (self.operator_limit - self.join_cost * (n - 1)) // n)
            while True:
                snapshot = set(self._used_signatures)
                chain_snapshot = list(self._chain_context)
                tree = self._tree(field_ids, field_types, max_wrappers, allowance, pools)
                if self.effective_operator_count(tree["expression"]) <= self.operator_limit:
                    # The post-join wrappers transform the combined signal, a
                    # position the leaf stage cannot reach. They are charged
                    # against whatever the tree left over, so they never push
                    # the expression past the limit.
                    expression, post = self._post_wrap(tree, pools[1], pools[2])
                    neutralization = self._draw_neutralization(scope)
                    family = self.NEUTRALIZATION_FAMILY[neutralization]
                    settings = {
                        "decay": self._draw_decay(family),
                        "neutralization": neutralization,
                        "truncation": self._draw_truncation(family),
                    }
                    platform_count, effective_count = self._operator_counts(expression)
                    profile = self._profile(
                        expression, post, field_meta, settings, scope,
                        platform_count=platform_count, effective_count=effective_count,
                    )
                    # `_profile` takes the pre-wrap tree for level accounting;
                    # `replicate` must rebuild the final expression, so the
                    # post-wrap tree is the one stored under "tree".
                    profile["tree"] = self._tree_profile(post)
                    profile["group_id"] = self.group_id
                    profile["operator_chain"] = self._chain_of_tree(post)
                    if llm is not None and operators is not None:
                        # The worker keeps only an alpha inside the mode's
                        # operator band (see `AlphaWorker.generate`); an
                        # expression outside it is redrawn, so it must not
                        # pay for a model request whose text is thrown away.
                        # For `theme-regular` the band floor is 9; every other
                        # mode has no floor. The ceiling is already enforced
                        # above (`effective <= operator_limit` after post
                        # wrappers), so only the floor can still reject.
                        floor = 9 if self.mode == "theme-regular" else 0
                        if floor < effective_count:
                            readable_text, description_text = self._explain(
                                llm, description_llm, expression, profile, operators,
                                stats=stats, deadline_seconds=deadline_seconds,
                            )
                            profile["readable_expression"] = readable_text
                            profile["description"] = description_text
                    return profile
                self._used_signatures = snapshot
                self._chain_context = chain_snapshot
                if allowance == 1:
                    break
                allowance //= 2

        raise ValueError(
            f"No level fits {n} fields in OPERATOR_LIMIT = {self.operator_limit}: "
            f"join_cost = {self.join_cost} is below the real cost of a join."
        )

    @staticmethod
    def _explain(llm, description_llm, expression, profile, operators,
                 stats=None, deadline_seconds=None):
        """The readable form of the expression, then its description.

        ONE request at most, made by the readable form: it asks for the alias
        names, the hypothesis id and the hint id together. The description is
        rendered from the catalog facts (`description.describe`), with no
        request of its own.

        `description_llm` is kept in the signature because the workers and the
        benchmark scripts build the two artifacts through this one call, but it
        is not used any more: the description no longer asks a model.

        The request runs under ONE deadline (`deadline_seconds`, default
        `const.LLM_ALPHA_DEADLINE_SECONDS`), which starts here. When it is
        spent, the deterministic text is used. `stats` counts what the call did
        (see `stats.LlmStats`); it travels with the profile to the parent
        process.
        """
        del description_llm
        deadline = Deadline(deadline_seconds)
        # One fact representation per alpha: the readable form builds it and
        # the description reads it, so the comment and the three lines cannot
        # disagree about which fields or operators the expression has.
        facts: dict = {}
        readable_text = ReadableAlphaBuilder.explain(
            llm, expression, profile, operators, deadline=deadline, stats=stats,
            facts=facts,
        )
        description_text = describe_description(profile, operators, facts)
        return readable_text, description_text

    def _profile(self, expression, tree, field_meta, settings, scope=None,
                 platform_count=None, effective_count=None):
        """Assemble the profile of one built expression.

        The profile has six parts:

        - `scope`: the (region, delay, universe) the expression was built for.
          It is the scope the fields were drawn from, so the profile says
          where its data comes from, not only what the data is.
        - `settings`: the simulation settings the alpha is measured with —
          decay, neutralization and truncation. They are not part of the
          expression, but they change what its statistics mean, so they
          belong next to it.
        - `data`: the fields the expression reads, each with its full metadata
          from the catalog. A MATRIX or VECTOR field is a leaf of the
          expression; the GROUP field is the one every group operator groups by.
        - `levels`: the operators of each stage of the tree — the leaf stage,
          the join stage and the stage on top of the joined tree. Each level
          maps an operator name to the profiles of the calls that used it.
        - `counts`: what follows from the two parts above.
        - `tree`: the expression as a tree of those operators, which is what
          `replicate` rebuilds the expression from. `levels` only groups the
          operators by name, so it cannot say which operator wraps which.

        The tree is walked rather than the rendered text parsed, so the profile
        holds exactly the operators that were built, with the configuration
        each call was drawn with.
        """
        operators_by_level = {"leaf": {}, "join": {}, "post": {}}
        fields = []
        self._walk(tree, operators_by_level, fields)

        return {
            "expression": expression,
            # The number the PLATFORM charges (its own `operatorCount`), and
            # the number the PROJECT charges (the backfill operators are
            # free). Both are kept: the first is what the platform says, the
            # second is what the budget of the mode is compared against.
            "operator_count": platform_count if platform_count is not None else self.operator_count(expression),
            "operator_count_effective": effective_count if effective_count is not None else self.effective_operator_count(expression),
            # The number of unique data fields the Power Pool rule counts.
            "unique_data_fields": self._unique_data_fields(fields),
            "scope": {
                "region": (scope or {}).get("region"),
                "delay": (scope or {}).get("delay"),
                "universe": (scope or {}).get("universe"),
            },
            "settings": settings,
            "arm": self.arm,
            "data": {
                "fields": self._field_metadata(fields, field_meta),
                "group": self._group_metadata(),
            },
            "levels": operators_by_level,
            "counts": self._counts(operators_by_level, fields),
            "tree": self._tree_profile(tree),
            "operator_chain": self._chain_of_tree(tree),
        }

    @staticmethod
    def replicate(profile):
        """Rebuild the expression `profile` describes, drawing nothing.

        Every operator call is rebuilt from the configuration recorded in
        `profile["tree"]` (see `_profile`), over the operands the tree gives it,
        so the result is the original expression character for character. The
        profile may come straight from `build` or from a JSON round-trip of it.
        """
        group = profile["data"]["group"]
        group_id = None if group is None else group["fieldid"]
        return ExpressionBuilder._replay(profile["tree"], group_id or profile.get("group_id"))

    @staticmethod
    def simulation_payload(profile, expression=None):
        """Build the payload one alpha simulation is submitted with.

        The expression defaults to the one the profile carries, and the
        settings are the ones drawn for that expression, so the payload
        always describes the alpha it is built from. Passing `expression`
        replaces only the expression, which is how the readable form and the
        negated form are submitted without drawing new settings: both are the
        same alpha, measured the same way, with a different expression.

        Every value here is a legal one in the live schema (OPTIONS
        /simulations), which is the platform's own statement of what it
        accepts: a setting that stops being legal shows up as a rejected
        simulation rather than as a silent change of meaning.

        The settings the schema leaves optional are not sent. `maxPosition`
        and `lookback` are accepted but never needed by a REGULAR alpha, and
        `componentActivation` is rejected outright: the platform answers
        "Component activation mode IS is not allowed for simulation type
        REGULAR."
        """
        scope = profile["scope"]
        settings = profile["settings"]
        return {
            "type": "REGULAR",
            "settings": {
                "instrumentType": "EQUITY",
                "region": scope["region"],
                "universe": scope["universe"],
                "delay": scope["delay"],
                "decay": settings["decay"],
                "neutralization": settings["neutralization"],
                "truncation": settings["truncation"],
                "pasteurization": "ON",
                "testPeriod": "P1Y",
                "unitHandling": "VERIFY",
                "nanHandling": "ON",
                "maxTrade": ExpressionBuilder.MAX_TRADE_BY_REGION.get(
                    scope["region"], ExpressionBuilder.MAX_TRADE_DEFAULT
                ),
                "language": "FASTEXPR",
                "visualization": False,
                "simulationMode": "FULL",
            },
            "regular": expression if expression is not None else profile["expression"],
        }

    @staticmethod
    def _replay(node, group_id):
        if node["level"] == "rank":
            return f"rank({ExpressionBuilder._replay(node['children'][0], group_id)})"
        operands = [ExpressionBuilder._replay(child, group_id) for child in node["children"]]
        field = node.get("field")
        if node["level"] == "leaf":
            expression = field["fieldid"] if field is not None else operands[0]
            for operator in node["operators"]:
                expression = ExpressionBuilder._apply(operator, [expression], group_id)
            return expression
        if not node["operators"]:
            return operands[0] if len(operands) == 1 else ""
        expression = operands[0]
        for index, operator in enumerate(node["operators"]):
            args = operands if index == 0 and len(operands) > 1 else [expression]
            expression = ExpressionBuilder._apply(operator, args, group_id)
        return expression

    @staticmethod
    def _apply(operator, operands, group_id):
        category = operator["category"]
        if category == "MATRIX_BINARY":
            expression, _ = MatrixBinary.replicate(operator, *operands)
        elif category == "VARIADIC":
            expression, _ = Variadic.replicate(operator, operands)
        elif category == "VECTOR":
            expression, _ = Vector.replicate(operator, *operands)
        elif category == "MATRIX_UNARY":
            expression, _ = MatrixUnary.replicate(operator, *operands)
        else:
            expression, _ = Group.replicate(operator, operands[0], group_id)
        return expression

    def _tree_profile(self, node):
        """The node and everything under it, keeping only what `replicate` reads."""
        out = {
            "level": node["level"],
            "operators": [dict(operator) for operator in node["operators"]],
            "children": [self._tree_profile(child) for child in node["children"]],
        }
        if node.get("field") is not None:
            out["field"] = dict(node["field"])
        return out

    def _walk(self, node, operators_by_level, fields):
        """Collect the operators and the fields of one subtree into the profile.

        An operator's own implicit calls — the `densify` and `bucket` the
        platform's definition of a group operator brings along — are recorded
        at the level of the operator that carries them, so a level's operators
        sum to what that level actually put into the expression.
        """
        for operator in node["operators"]:
            calls = operators_by_level[node["level"]].setdefault(operator["name"], [])
            calls.append(dict(operator))
            for implicit in operator.get("implicit", []):
                implicit_calls = operators_by_level[node["level"]].setdefault(
                    implicit["name"], []
                )
                implicit_calls.append(dict(implicit))
        if (node.get("field") is not None
                and node["field"].get("type") in ("MATRIX", "VECTOR")):
            fields.append(dict(node["field"]))
        for child in node["children"]:
            self._walk(child, operators_by_level, fields)

    def _counts(self, operators_by_level, fields):
        """Summarize the profile: operators per level and per category."""
        per_level = {
            level: sum(len(calls) for calls in calls_by_name.values())
            for level, calls_by_name in operators_by_level.items()
        }
        per_category = Counter()
        for calls_by_name in operators_by_level.values():
            for calls in calls_by_name.values():
                for call in calls:
                    per_category[call["category"]] += 1
        return {
            "operators_per_level": per_level,
            "operators_per_category": dict(per_category),
            "n_data_fields": len(fields),
            "n_distinct_operators": sum(
                len(calls_by_name) for calls_by_name in operators_by_level.values()
            ),
        }

    def _unique_data_fields(self, fields):
        """The number of unique data fields the Power Pool rule counts.

        A field that is read twice counts once ("A repeated field counts only once"
        — BRAIN Consultant, "Power Pool Alpha", section 3.1).

        The GROUPING fields are not counted at all: they say what the stocks
        are grouped into, they are not an input of the alpha ("Grouping
        fields excluded from the field count"). The builtin grouping fields
        are the ones of `const.PP_GROUPING_FIELDS`.

        The GROUP field of the expression — the one the group operators group
        by — is a GROUPING field, so it is not counted either, whether it is
        a builtin or a CUSTOM one. It is not an input of the alpha: it says
        how the stocks are grouped, not what the alpha measures.

        What counts is therefore the unique MATRIX and VECTOR fields the
        expression reads, and the only way to be over the limit of 3 is to
        read more than 3 of them.

        The count is a property of the EXPRESSION, so it is computed for
        every mode. Only the mode `theme` has a shape rule that reads it
        (see `SubmitDispatcher._pp_shape_violation`); the two modes of the
        route Regular ignore it.
        """
        return len({str(field["fieldid"]) for field in fields
                    if field.get("type") in ("MATRIX", "VECTOR")})

    def _group_metadata(self):
        """The catalog metadata of the GROUP field, or None when there is none."""
        if self.group_frame is None or len(self.group_frame) == 0:
            return None
        return self.group_frame.iloc[0].to_dict()

    def _field_metadata(self, fields, frame):
        """Attach the catalog metadata to each drawn field.

        `fields` are the leaves of the expression, each a field id and its
        type. `frame` is the catalog metadata of the drawn fields; a field
        missing from it keeps only its id and type.
        """
        lookup = {}
        if frame is not None and len(frame) > 0:
            lookup = {
                row["fieldid"]: row.to_dict()
                for _, row in frame.iterrows()
            }
        out = []
        for field in fields:
            metadata = lookup.get(field.get("fieldid"), {})
            out.append({**metadata, "type": field["type"], "fieldid": field["fieldid"]})
        return out

    def _tree(self, field_ids, field_types, max_wrappers, allowance, pools):
        binary_pool, unary_pool, group_pool, variadic_pool = pools
        nodes = self._leaves(
            field_ids, field_types, max_wrappers, allowance, unary_pool,
            group_pool,
        )
        while len(nodes) > 1:
            nodes = self._join_round(nodes, binary_pool, variadic_pool)
        return nodes[0]

    def _leaves(self, field_ids, field_types, max_wrappers, allowance,
                unary_pool, group_pool):
        """Build the leaves of the tree, and let one of them repeat a field.

        A leaf may read a field another leaf reads too. The two are then given
        transform families that ask different questions of that field — its
        momentum against its level — so the expression contrasts the field
        with itself instead of saying the same thing twice.

        The repeat is decided here rather than in `draw_fields` because it
        depends on the operator budget: a repeated leaf only survives if it
        can carry a transform of its own. A leaf that repeats a field and
        renders exactly like the leaf it repeats would collapse the
        expression to a constant, and that is checked here, not hoped for.
        """
        repeat = self._repeat_plan(field_ids, unary_pool)
        leaves = []
        for index, (field_id, field_type) in enumerate(zip(field_ids, field_types, strict=True)):
            source = repeat.get(index)
            if source is None:
                leaves.append(self._leaf(
                    field_id, field_type, max_wrappers, allowance, unary_pool,
                    group_pool, None,
                ))
                continue
            original = leaves[source]
            leaf = self._contrasting_leaf(
                original, max_wrappers, allowance, unary_pool, group_pool,
            )
            if leaf is None:
                # No transform made this leaf differ from the one it repeats,
                # so it reads a field of its own.
                leaf = self._leaf(
                    field_id, field_type, max_wrappers, allowance, unary_pool,
                    group_pool, None,
                )
            leaves.append(leaf)
        return leaves

    def _repeat_plan(self, field_ids, unary_pool):
        """Which leaf repeats the field of another leaf, and which one.

        At most one leaf repeats, and it repeats a leaf before it, so a field
        is read at most twice and the leaf it copies always exists already.
        """
        if len(field_ids) < 2:
            return {}
        if not self._families_in(unary_pool):
            # This level keeps no transform at all, so no leaf can carry one.
            return {}
        if IntegerSampler.sample(
            (0, 99), None, ExpressionBuilder.FIELD_REUSE_COIN_STREAM
        ) >= self.FIELD_REUSE_PROBABILITY * 100:
            return {}
        index = IntegerSampler.sample(
            (1, len(field_ids) - 1), None, ExpressionBuilder.FIELD_REUSE_INDEX_STREAM
        )
        source = IntegerSampler.sample(
            (0, index - 1), None, ExpressionBuilder.FIELD_REUSE_SOURCE_STREAM
        )
        return {index: source}

    def _families_in(self, unary_pool):
        """The transform families this level's pool can realize."""
        return [
            name for name in self.UNARY_FAMILIES
            if self._family_pool(unary_pool, name)
        ]

    def _contrasting_leaf(self, original, max_wrappers, allowance, unary_pool,
                          group_pool):
        """A leaf that reads the same field as `original`, but asks it
        another question.

        The families are disjoint sets of operators, so a different family
        means a different transform of the same field. The family of the
        original's own transform is left out, so the two leaves really do ask
        two different questions. Two conditions have to hold: the leaf must
        carry a transform of the family, and its rendered text must differ
        from the original's. A leaf that renders the same text is no leaf at
        all, and the expression it belongs to would be constant.
        """
        if original.get("field") is None:
            return None
        taken = {
            self.UNARY_FAMILY_OF.get(operator["name"])
            for operator in original["operators"]
        }
        for family in self._families_in(unary_pool):
            if family in taken:
                continue
            leaf = self._leaf(
                original["field"]["fieldid"], original["field"]["type"],
                max_wrappers, allowance, unary_pool, group_pool, family,
            )
            if leaf["expression"] == original["expression"]:
                continue
            if not self._carries_family(leaf, family, unary_pool):
                continue
            return leaf
        return None

    @staticmethod
    def _carries_family(leaf, family, unary_pool):
        """Whether the leaf carries a transform of the given family."""
        names = {
            name for name in unary_pool
            if ExpressionBuilder.UNARY_FAMILY_OF.get(name) == family
        }
        return any(
            operator["category"] == "MATRIX_UNARY" and operator["name"] in names
            for operator in leaf["operators"]
        )

    def _family_pool(self, unary_pool, family):
        """The unary operators of one family, in the order the pool gives them.

        The list can be empty: a level that keeps only the calm operators may
        hold none of the family, and then the caller falls back to the whole
        pool.
        """
        if family is None:
            return unary_pool
        return [name for name in unary_pool if self.UNARY_FAMILY_OF.get(name) == family]

    @classmethod
    def _state_of(cls, operator, role: str | None = None) -> tuple[str, str, int | None]:
        """The `(role, semantics, horizon_bucket)` of one operator call."""
        category = str(operator["category"])
        name = str(operator["name"])
        if role is None:
            role = {
                "VECTOR": "VEC_REDUCE",
                "MATRIX_UNARY": "LEAF_WRAP",
                "GROUP": "LEAF_WRAP",
                "MATRIX_BINARY": "JOIN",
                "VARIADIC": "JOIN",
            }.get(category, category)
        if category == "MATRIX_UNARY":
            semantics = cls.UNARY_SUBFAMILY_OF.get(name, name)
        elif category == "MATRIX_BINARY":
            semantics = cls._BINARY_SUBFAMILY_OF.get(name, name)
        elif category == "GROUP":
            semantics = cls._GROUP_SUBFAMILY_OF.get(name, name)
        elif category == "VARIADIC":
            semantics = cls._VARIADIC_SUBFAMILY_OF.get(name, name)
        else:
            semantics = cls.VECTOR_SUBFAMILY if category == "VECTOR" else name
        bucket = None
        for key in ("d", "window", "lookback"):
            value = operator.get("config", {}).get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                bucket = next(
                    (i for i, (lo, hi) in enumerate(cls.HORIZON_BUCKETS)
                     if lo <= value <= hi),
                    None,
                )
                break
        return (role, semantics, bucket)

    @classmethod
    def _chain_of_tree(cls, node, role=None) -> list[str]:
        """The post-order operator states of one tree, as encoded strings.

        `rank()` scaffolding (`_rank_wrap`) and the `implicit` calls a group
        operator brings along are not generator choices, so they are left out.
        """
        if role is None:
            role = {
                "post": "POST_WRAP",
                "leaf": "LEAF_WRAP",
                "join": "JOIN",
            }[node["level"]]
        field = node.get("field") or {}
        scaffolding = (
            field.get("type") == "EXPR"
            and str(field.get("fieldid", "")).startswith("rank(")
        )
        chain = []
        for operator in node["operators"]:
            if not scaffolding:
                chain.append(encode_state(cls._state_of(operator, role)))
        for child in node["children"]:
            chain.extend(cls._chain_of_tree(child, role))
        return chain

    def _chain_pick(self, candidates, key_fn):
        """Pick one candidate by the learned transition, or None to draw as before.

        Only `theme` and `theme-regular` read the cache, only when it holds
        observations. `spa-regular` and `regular` never reach it.
        """
        if (self.mode not in const.EXPLOIT_MODES
                or self.transition_cache is None
                or self.transition_cache.size() == 0
                or not candidates):
            return None
        rng = np.random.default_rng()
        encoded = [encode_state(key_fn(candidate)) for candidate in candidates]
        context = (
            (self.scope_context or {}).get("region"),
            (self.scope_context or {}).get("delay"),
            self._chain_context[-2],
            self._chain_context[-1],
        )
        chosen = self.transition_cache.pick(context, encoded, rng)
        return next((c for c, e in zip(candidates, encoded, strict=True)
                     if e == chosen), None)

    def _note_chain(self, state):
        """Advance the two-state context once an operator is accepted."""
        self._chain_context = [self._chain_context[-1], encode_state(state)]

    @staticmethod
    def _signature_of(profile) -> tuple[str, int | None] | None:
        """The (subfamily, horizon-bucket) a unary call asks its question with.

        `trade_when` has no subfamily, so its name stands in. The bucket is
        read from the first window key the config carries (`d`, then
        `window`, then `lookback` — `ts_backfill` records its window as
        `lookback`); a call with no window key signs with bucket None.
        Non-unary profiles have no signature.
        """
        if profile.get("category") != "MATRIX_UNARY":
            return None
        name: str = profile["name"]
        subfamily = ExpressionBuilder.UNARY_SUBFAMILY_OF.get(name, name)
        bucket = None
        config = profile["config"]
        for key in ("d", "window", "lookback"):
            value = config.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                bucket = next(
                    (i for i, (lo, hi) in enumerate(ExpressionBuilder.HORIZON_BUCKETS)
                     if lo <= value <= hi),
                    None,
                )
                break
        return (subfamily, bucket)

    def _record_signature(self, operator):
        signature = self._signature_of(operator)
        if signature is not None:
            self._used_signatures.add(signature)

    @staticmethod
    def _horizon_bucket(d) -> int | None:
        if not isinstance(d, int) or isinstance(d, bool):
            return None
        return next(
            (i for i, (lo, hi) in enumerate(ExpressionBuilder.HORIZON_BUCKETS)
             if lo <= d <= hi),
            None,
        )

    def _fresh_unary(self, pool, expression, d=None, pick=None):
        """One unary call from `pool` whose signature this expression has not used.

        Names are tried without repetition in `_pick` order; the first call
        whose signature is fresh wins. If every name in the pool repeats a
        used signature, the first call built is the fallback, so a pool
        narrower than the invariant still builds. `pick` overrides the name
        draw without changing the anti-repeat invariant.
        """
        choose = pick or self._pick
        remaining = list(pool)
        first = None
        while remaining:
            name = choose(remaining)
            remaining.remove(name)
            wrapped, operator = MatrixUnary.get(name, expression, d=d)
            if first is None:
                first = (wrapped, operator)
            signature = self._signature_of(operator)
            if signature is None or signature not in self._used_signatures:
                return wrapped, operator
        assert first is not None
        return first

    def _family_wrap(self, expression, unary_pool, budget, family, d=None):
        """Wrap `expression` in one unary transform of one family.

        The family is the point: the transform asks the field one particular
        question (its momentum, its level, its volatility), so two leaves that
        read one field ask it two different ones.

        Returns (wrapped, operator), or None when the family has no transform
        in the pool or the wrapper would push the operator count past the
        budget.
        """
        pool = self._family_pool(unary_pool, family)
        if not pool:
            return None
        wrapped, operator = self._fresh_unary(
            pool, expression, d=d,
            pick=lambda candidates: self._pick_with_chain(
                candidates,
                lambda n: (
                    "LEAF_WRAP",
                    self.UNARY_SUBFAMILY_OF.get(n, n),
                    self._horizon_bucket(d),
                ),
            ),
        )
        if self.effective_operator_count(wrapped) > budget:
            return None
        self._record_signature(operator)
        self._note_chain(self._state_of(operator, "LEAF_WRAP"))
        return wrapped, operator

    def _wrap(self, expression, unary_pool, group_pool, budget, family=None, d=None):
        """Wrap `expression` in one GROUP or MATRIX_UNARY operator.

        Returns (wrapped, operator), or None when no pool is left to draw from
        or the wrapper would push the operator count past `budget`: a repeating
        wrapper renders its argument several times, so it can overshoot.

        `family` restricts the unary transform to one family of questions, so
        a leaf that shares its field with another leaf asks a different
        question of it. `d` is the shared horizon of the node being wrapped;
        the GROUP branch does not take it.
        """
        group = (
            self.group_id is not None
            and group_pool
            and IntegerSampler.sample((0, 1), None, ExpressionBuilder.GROUP_COIN_STREAM) == 0
        )
        if self.mode in const.EXPLOIT_MODES and self.transition_cache and self.transition_cache.size():
            # In the exploit modes the chain decides GROUP vs MATRIX_UNARY at
            # the same coin: both branches share one two-candidate decision.
            options = []
            if group:
                options.append(("GROUP", "LEAF_WRAP", "GROUP"))
            if unary_pool:
                options.append(("UNARY", "LEAF_WRAP", "UNARY"))
            chosen = self._chain_pick(
                [option[0] for option in options],
                lambda option: (option[1], option[2], None),
            )
            if chosen is not None:
                group = chosen == "GROUP"
        if group:
            assert self.group_id is not None
            name = self._pick_with_chain(
                group_pool,
                lambda n: ("LEAF_WRAP", self._GROUP_SUBFAMILY_OF.get(n, n), None),
            )
            wrapped, operator = Group.get(name, expression, self.group_id)
        elif unary_pool:
            pool = self._family_pool(unary_pool, family) or unary_pool
            wrapped, operator = self._fresh_unary(
                pool, expression, d=d,
                pick=lambda candidates: self._pick_with_chain(
                    candidates,
                    lambda n: (
                        "LEAF_WRAP",
                        self.UNARY_SUBFAMILY_OF.get(n, n),
                        self._horizon_bucket(d),
                    ),
                ),
            )
        else:
            return None
        if self.effective_operator_count(wrapped) > budget:
            return None
        if operator["category"] == "MATRIX_UNARY":
            self._record_signature(operator)
        self._note_chain(self._state_of(operator, "LEAF_WRAP"))
        return wrapped, operator

    def _post_wrap(self, node, unary_pool, group_pool):
        """Apply 0..post_wrappers wrappers on top of the joined tree.

        A wrapper here transforms the combined signal. The leaf stage cannot
        produce that position: it only ever wraps a single field, so the
        combined value of two or more fields never reaches a transform.
        """
        expression = node["expression"]
        operators = []
        horizon = IntegerSampler.sample(
            self.HORIZON_DAYS, None, ExpressionBuilder.HORIZON_STREAM,
            distribution="balanced",
        )
        for _ in range(IntegerSampler.sample(
            (0, self.post_wrappers), None, ExpressionBuilder.POST_WRAPPER_COUNT_STREAM
        )):
            wrapped = self._wrap(
                expression, unary_pool, group_pool, self.operator_limit, d=horizon
            )
            if wrapped is None:
                break
            expression, operator = wrapped
            operators.append(operator)
            self._note_chain(self._state_of(operator, "POST_WRAP"))
        return expression, {
            "expression": expression,
            "level": "post",
            "fields": set(node["fields"]),
            "operators": operators,
            "children": [node],
        }

    def _leaf(self, field_id, field_type, max_wrappers, allowance, unary_pool,
              group_pool, family=None):
        if family is None and field_type == "MATRIX":
            coin = IntegerSampler.sample((0, 1), None, ExpressionBuilder.RECIPE_BRANCH_COIN_STREAM)
            if coin == 1 and self.mode != "regular":
                pool = recipes_builders.GroupRecipe.ALL if (
                    self.group_id is not None and group_pool
                ) else recipes_builders.UnaryRecipe.ALL
                node = recipes_builders.pick(
                    self, pool, [field_id], budget=self.operator_limit,
                    group_id=self.group_id,
                )
                if node is not None:
                    return node
        leaf = field_id
        operators = []
        if field_type == "VECTOR":
            leaf, operator = Vector.get(self._pick(self.VECTOR_POOL), field_id)
            operators.append(operator)
            self._note_chain(self._state_of(operator, "VEC_REDUCE"))

        wrappers = IntegerSampler.sample(
            (0, max_wrappers), None, ExpressionBuilder.WRAPPER_COUNT_STREAM
        )
        if family is not None:
            # A leaf that shares its field with another leaf must carry a
            # transform of its own: two bare readings of one field are the
            # same value twice, and the join of them says nothing.
            wrappers = max(wrappers, 1)
        # One horizon for the whole wrapper chain of this leaf: the wrappers
        # ask their questions over the same lookback instead of five drawn
        # independently. VECTOR leaves are exempt: their chain starts from a
        # vec_* reduction, and the horizon still applies to its wrappers.
        horizon = IntegerSampler.sample(
            self.HORIZON_DAYS, None, ExpressionBuilder.HORIZON_STREAM,
            distribution="balanced",
        )
        for index in range(wrappers):
            if index == 0 and family is not None:
                wrapped = self._family_wrap(leaf, unary_pool, allowance, family, d=horizon)
            else:
                wrapped = self._wrap(leaf, unary_pool, group_pool, allowance, family, d=horizon)
            if wrapped is None:
                break
            leaf, operator = wrapped
            operators.append(operator)
            self._note_chain(self._state_of(
                operator, "LEAF_WRAP" if index == 0 and family is not None
                else None))
        return {
            "expression": leaf,
            "level": "leaf",
            "field": {"fieldid": field_id, "type": field_type},
            "fields": {field_id},
            "operators": operators,
            "children": [],
        }

    def _join_round(self, nodes, binary_pool, variadic_pool):
        # Fisher-Yates, so each round pairs the nodes in a different order.
        order = list(range(len(nodes)))
        for position in range(len(order) - 1, 0, -1):
            swap = IntegerSampler.sample((0, position), None, ExpressionBuilder.SWAP_STREAM)
            order[position], order[swap] = order[swap], order[position]
        nodes = [nodes[i] for i in order]

        # Draw without replacement within this round; the bag is refilled when
        # it runs dry and starts full again at the next round.
        bag = []
        joined = []
        index = 0
        while index < len(nodes):
            remaining = len(nodes) - index
            # A VARIADIC call pays one operator for the call itself, so it only
            # beats a chain of binary joins from three operands on.
            if (
                variadic_pool
                and remaining >= 3
                and IntegerSampler.sample(
                    (0, 99), None, self.VARIADIC_COIN_STREAM
                ) < self.VARIADIC_PROBABILITY * 100
            ):
                count = IntegerSampler.sample(
                    (3, min(self.VARIADIC_MAX_OPERANDS, remaining)),
                    None, self.VARIADIC_COUNT_STREAM,
                )
                operands = nodes[index:index + count]
                joined.append(self._variadic_join(
                    self._pick_with_chain(
                        variadic_pool,
                        lambda n: ("JOIN", self._VARIADIC_SUBFAMILY_OF.get(n, n), None),
                    ), operands))
                self._note_chain(self._state_of(
                    (joined[-1]["operators"] or [{}])[0], "JOIN"))
                index += count
                continue
            if remaining < 2:
                joined.append(nodes[index])
                index += 1
                continue
            left, right = nodes[index], nodes[index + 1]
            coin = IntegerSampler.sample((0, 1), None, ExpressionBuilder.RECIPE_BINARY_COIN_STREAM)
            if coin == 1 and self.mode != "regular":
                node = recipes_builders.pick(
                    self, recipes_builders.BinaryRecipe.ALL,
                    [
                        (left["expression"], left["fields"]),
                        (right["expression"], right["fields"]),
                    ],
                    budget=self.operator_limit,
                    group_id=self.group_id,
                )
                if node is not None:
                    joined.append(node)
                    index += 2
                    continue
            if not bag:
                bag = list(binary_pool)
            name = self._join_name(bag, left, right)
            if name in self.NON_COMMUTATIVE and IntegerSampler.sample(
                (0, 1), None, ExpressionBuilder.NON_COMMUTATIVE_COIN_STREAM
            ) == 0:
                left, right = right, left
            operators = []
            if name in self.SCALE_SENSITIVE:
                # The scale fix is a plain `rank(x)` with no argument, so it
                # carries no configuration of its own.
                left, right = self._rank_wrap(left), self._rank_wrap(right)
            expression, operator = MatrixBinary.get(name, left["expression"], right["expression"])
            operators.append(operator)
            self._note_chain(self._state_of(operator, "JOIN"))
            joined.append({
                "expression": expression,
                "level": "join",
                "fields": left["fields"] | right["fields"],
                "operators": operators,
                "children": [left, right],
            })
            index += 2
        return joined

    def _join_name(self, bag, left, right):
        """The binary operator that joins two nodes.

        Two nodes that read the same field are joined by a contrast operator
        (`subtract`, `divide`) most of the time: two transforms of one field
        say something about that field when they are set against each other,
        and something thin when they are added up. The bag is drawn without
        replacement, so a contrast operator that is still in it is used once
        and then goes back into circulation with the next round.

        In the exploit modes the learned chain picks from the whole bag when
        it has data, leaving the contrast branch untouched.
        """
        contrast = [
            name for name in bag if name in self.CONTRAST_JOIN_POOL
        ]
        if contrast and (left["fields"] & right["fields"]):
            if IntegerSampler.sample(
                (0, 99), None, ExpressionBuilder.CONTRAST_COIN_STREAM
            ) < self.CONTRAST_JOIN_PROBABILITY * 100:
                return bag.pop(bag.index(contrast[
                    IntegerSampler.sample(
                        (0, len(contrast) - 1), None, ExpressionBuilder.CONTRAST_PICK_STREAM
                    )
                ]))
        return bag.pop(bag.index(self._pick_with_chain(
            bag,
            lambda n: ("JOIN", self._BINARY_SUBFAMILY_OF.get(n, n), None),
        )))

    @staticmethod
    def _rank_wrap(node):
        """Wrap one subtree in the plain `rank(x)` the scale fix needs.

        The wrapper carries no operator profile: it is scaffolding the generator
        inserts to keep operands on one scale, present in every scale-sensitive
        join. The expression is stored as an EXPR leaf so `replicate` replays
        it verbatim rather than treating it as a `rank` call with a rate.
        """
        return {
            "expression": f"rank({node['expression']})",
            "level": "leaf",
            "field": {"fieldid": f"rank({node['expression']})", "type": "EXPR"},
            "fields": set(node["fields"]),
            "operators": [],
            "children": [],
        }

    def _variadic_join(self, name, operands):
        """Join `operands` with one VARIADIC call.

        Each operand is rank-wrapped first, as a scale-sensitive binary join
        does: max and min compare magnitudes, so a field of scale 1e9 would
        otherwise decide the result on its own.

        The wrap is per operand, not one rank over the whole call. The two are
        not interchangeable: rank is a cross-sectional transform, so it mixes
        stocks, and rank(max(a, b)) ranks the maximum value across the
        cross-section while max(rank(a), rank(b)) takes the larger of two
        already-ranked values. They order the cross-section differently.
        """
        operators = []
        if name in self.SCALE_SENSITIVE:
            operands = [self._rank_wrap(operand) for operand in operands]
        expression, operator = Variadic.get(name, [o["expression"] for o in operands])
        operators.append(operator)
        fields = set()
        for operand in operands:
            fields |= operand["fields"]
        return {
            "expression": expression,
            "level": "join",
            "fields": fields,
            "operators": operators,
            "children": operands,
        }
