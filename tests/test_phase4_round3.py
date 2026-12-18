"""Phase 4 Round 3: mandatory common-subexpression elimination in the readable form.

The defect this file pins: a short expression that computes the same subtree twice
was emitted with the computation written twice, because the alias selection
stopped at a length threshold before it ever looked for repetition. The fix is
mandatory deduplication in `deterministic_choices`, with every occurrence of a
chosen signature replaced in `compile_aliases`.

The last section is the negative control: the audit used by the benchmark must
report a deliberately duplicated inline computation as duplication, so a zero is
evidence and not an empty counter.
"""

import pytest

from Functions.generation.llm import readable
from Functions.generation.llm.builder import ReadableAlphaBuilder

OPERATORS = [
    {"name": "add", "expression": "add(x, y)", "description": "Adds its inputs."},
    {"name": "multiply", "expression": "multiply(x, y)", "description": "Multiplies its inputs."},
    {"name": "ts_rank", "expression": "ts_rank(x, d, constant = 0)",
     "description": "Ranks the input over a time window."},
    {"name": "ts_mean", "expression": "ts_mean(x, d)",
     "description": "The mean of the input over a time window."},
    {"name": "ts_corr", "expression": "ts_corr(x, y, d)",
     "description": "The correlation of two inputs over a window."},
    {"name": "ts_delta", "expression": "ts_delta(x, d)",
     "description": "The change of the input over a time window."},
]

PROFILE = {
    "data": {"fields": [
        {"fieldid": "close", "field_description": "The closing price of the instrument."},
        {"fieldid": "open", "field_description": "The opening price of the instrument."},
        {"fieldid": "volume", "field_description": "Shares traded during the period."},
    ]},
    "levels": {},
}


# The operator names of the catalog, as the production path passes them.
KNOWN = {row["name"] for row in OPERATORS} | {
    "add", "divide", "multiply", "ts_rank", "ts_mean", "ts_corr", "ts_delta",
}


def _production_choices(expression):
    root = readable.FastExprParser(expression).parse()
    candidates = readable.candidate_nodes(root, expression)
    forbidden = {
        readable.operator_name(n) for n in readable.walk(root) if n.kind == "call"
    } | {row["name"] for row in OPERATORS}
    choices = readable.deterministic_choices(
        root, candidates, expression, ReadableAlphaBuilder.MAX_ALIASES,
        extra_forbidden=forbidden, known_operators=KNOWN,
    )
    return root, choices


def _rewrite(expression):
    root, choices = _production_choices(expression)
    assignments, alpha = readable.compile_aliases(expression, root, choices)
    readable.verify_expansion(root, assignments, alpha)
    return assignments, alpha


def _eligible_duplicates(assignments, alpha):
    """Repeated eligible computations in the emitted text, references excluded.

    Counts, over each assignment body and the final expression, the eligible
    subtrees whose signature appears more than once in the text as it is
    written. A name used twice is an atom, not a subtree, so a repeated
    reference is not counted; a computation written twice is.
    """
    texts = [a.expression for a in assignments] + [alpha]
    counts = {}
    for text in texts:
        root = readable.FastExprParser(text).parse()
        for n in readable.walk(root):
            if n.kind in ("call", "binary", "ternary") and readable.node_size(n) >= 3:
                signature = readable.node_signature(n)
                counts[signature] = counts.get(signature, 0) + 1
    return sum(count - 1 for count in counts.values() if count > 1)


# ---------------------------------------------------------------------------
# 1. The mandatory output of the directive
# ---------------------------------------------------------------------------

def test_a_short_repeated_expression_is_deduplicated_below_the_length_threshold():
    expression = ("add(ts_rank(divide(close, open), 20), "
                  "ts_rank(divide(close, open), 20))")
    assert len(expression) < 110 and readable.max_call_depth(
        readable.FastExprParser(expression).parse()) <= 3
    assignments, alpha = _rewrite(expression)
    names = [a.name for a in assignments]
    assert len(names) == len(set(names))
    assert alpha == f"add({names[0]}, {names[0]})"
    assert "ts_rank(divide(close, open), 20)" not in alpha
    assert _eligible_duplicates(assignments, alpha) == 0


def test_no_child_is_named_when_the_parent_name_already_removes_the_duplication():
    expression = ("add(ts_rank(divide(close, open), 20), "
                  "ts_rank(divide(close, open), 20))")
    assignments, _ = _rewrite(expression)
    # The parent `ts_rank(...)` covers every occurrence of `divide(close, open)`,
    # so one assignment is the whole correction; the child adds nothing.
    assert len(assignments) == 1
    assert assignments[0].expression == "ts_rank(divide(close, open), 20)"


# ---------------------------------------------------------------------------
# 2. Nested and cross-body repetition
# ---------------------------------------------------------------------------

def test_nested_repeated_subtrees_are_each_named_and_verified():
    expression = ("add(ts_rank(ts_mean(divide(close, open), 5), 20), "
                  "multiply(ts_rank(ts_mean(divide(close, open), 5), 20), "
                  "ts_mean(divide(close, open), 5)))")
    assignments, alpha = _rewrite(expression)
    names = [a.name for a in assignments]
    assert len(names) == len(set(names))
    assert _eligible_duplicates(assignments, alpha) == 0


def test_a_subtree_shared_between_an_assignment_body_and_the_final_expression():
    expression = ("add(ts_rank(divide(close, volume), 20), "
                  "multiply(ts_mean(close, 10), ts_corr(close, volume, 60)), "
                  "ts_rank(divide(close, volume), 250))")
    assignments, alpha = _rewrite(expression)
    assert _eligible_duplicates(assignments, alpha) == 0
    bodies = " ".join(a.expression for a in assignments)
    assert bodies.count("divide(close, volume)") == 1


def test_a_repeated_parent_and_child_are_not_both_named():
    expression = ("add(ts_rank(ts_mean(close, 5), 20), "
                  "ts_rank(ts_mean(close, 5), 20))")
    assignments, alpha = _rewrite(expression)
    assert len(assignments) == 1
    assert _eligible_duplicates(assignments, alpha) == 0


# ---------------------------------------------------------------------------
# 3. Distinct computations stay distinct
# ---------------------------------------------------------------------------

def test_different_temporal_windows_are_not_merged():
    expression = "add(ts_mean(close, 22), ts_mean(close, 66))"
    assignments, alpha = _rewrite(expression)
    assert assignments == []
    assert alpha == expression


def test_reversed_operands_of_an_asymmetric_call_are_not_merged():
    expression = "add(ts_corr(close, volume, 10), ts_corr(volume, close, 10))"
    root = readable.FastExprParser(expression).parse()
    named = [
        readable.AliasChoice(node_id=n.node_id, name=f"correlation_component_{i}")
        for i, n in enumerate(n for n in readable.walk(root)
                              if readable.operator_name(n) == "ts_corr")
    ]
    assignments, alpha = readable.compile_aliases(expression, root, named)
    readable.verify_expansion(root, assignments, alpha)
    assert len(assignments) == 2
    assert {a.expression for a in assignments} == {
        "ts_corr(close, volume, 10)", "ts_corr(volume, close, 10)",
    }


# ---------------------------------------------------------------------------
# 4. Limits, collisions, unused and chained names
# ---------------------------------------------------------------------------

def test_deduplication_is_mandatory_even_with_a_zero_optional_limit():
    # The deduplication is mandatory even when the optional limit is zero.
    expression = ("add(ts_rank(divide(close, open), 20), "
                  "ts_rank(divide(close, open), 20))")
    root = readable.FastExprParser(expression).parse()
    candidates = readable.candidate_nodes(root, expression)
    choices = readable.deterministic_choices(
        root, candidates, expression, max_aliases=0, known_operators=KNOWN
    )
    assert [c.node_id for c in choices] == [
        n.node_id for n in readable.mandatory_dedup_nodes(root, KNOWN)
    ]


def test_identifiers_of_the_expression_are_never_shadowed():
    expression = ("add(ts_rank(divide(close, open), 20), "
                  "ts_rank(divide(close, open), 20))")
    root, choices = _production_choices(expression)
    taken = readable.original_identifiers(expression)
    assert not ({c.name for c in choices} & taken)


def test_no_assignment_is_unused_and_no_assignment_is_a_chain():
    for expression in (
        "add(ts_rank(divide(close, open), 20), ts_rank(divide(close, open), 20))",
        "add(ts_rank(ts_mean(divide(close, open), 5), 20), "
        "multiply(ts_rank(ts_mean(divide(close, open), 5), 20), "
        "ts_mean(divide(close, open), 5)))",
    ):
        assignments, alpha = _rewrite(expression)  # verify_expansion rejects both cases
        names = {a.name for a in assignments}
        assert all(a.expression.strip() not in names for a in assignments)
        assert alpha


# ---------------------------------------------------------------------------
# 5. Model and no-model paths, fallback, one request
# ---------------------------------------------------------------------------

class _Scripted:
    """The per-expression schema of `_planner`, answered by a fixed script."""

    response_metadata = {"done": True, "done_reason": "stop"}
    requests = 0

    def __init__(self, answer):
        self.answer = answer

    def model_copy(self, update):
        return self

    def bind(self, **kwargs):
        return self

    def with_structured_output(self, schema, include_raw=False):
        self.schema = schema
        return self

    def invoke(self, messages):
        type(self).requests += 1
        from pydantic import BaseModel

        class _Raw(BaseModel):
            content: str
            response_metadata: dict = {"done": True, "done_reason": "stop"}

        return {"parsed": self.schema.model_validate(self.answer),
                "raw": _Raw(content=__import__("json").dumps(self.answer))}


@pytest.mark.parametrize("model", [None, _Scripted({"aliases": []})])
def test_deterministic_and_model_paths_share_the_deduplication(model):
    expression = ("add(ts_rank(divide(close, open), 20), "
                  "ts_rank(divide(close, open), 20))")
    _Scripted.requests = 0
    facts = {}
    text = ReadableAlphaBuilder.explain(
        model, expression, PROFILE,
        OPERATORS + [{"name": "divide", "expression": "divide(x, y)",
                      "description": "Divides its inputs."}],
        facts=facts,
    )
    assignments = [readable.Assignment(**a) for a in facts["selections"]["aliases"]]
    _, final = _split(text, len(assignments))
    root = readable.FastExprParser(expression).parse()
    readable.verify_expansion(root, assignments, final)
    assert _eligible_duplicates(assignments, final) == 0
    assert _Scripted.requests <= 1


def _split(text, assignment_count):
    """The assignment lines and the final expression of a formatted output."""
    lines = text.split("*/", 1)[1].strip().splitlines()
    ends = [i for i, line in enumerate(lines) if line.rstrip().endswith(";")]
    cut = ends[assignment_count - 1] if assignment_count else -1
    return lines[:cut + 1], "\n".join(lines[cut + 1:]).strip()


def test_an_unparseable_expression_is_rejected_not_rewritten():
    expression = "add(ts_rank(divide(close, open), 20"  # unbalanced
    with pytest.raises(readable.ParseError):
        ReadableAlphaBuilder.explain(None, expression, PROFILE, OPERATORS)


# ---------------------------------------------------------------------------
# 6. Negative control: the audit must detect deliberate duplication
# ---------------------------------------------------------------------------

def test_the_audit_detects_a_deliberately_duplicated_inline_computation():
    duplicated = ("add(ts_rank(divide(close, open), 20), "
                  "ts_rank(divide(close, open), 20))")
    assert _eligible_duplicates([], duplicated) > 0


def test_the_audit_does_not_count_a_repeated_reference_as_duplication():
    referenced = "add(historical_rank_1, historical_rank_1)"
    assert _eligible_duplicates(
        [readable.Assignment(name="historical_rank_1",
                             expression="ts_rank(divide(close, open), 20)")],
        referenced,
    ) == 0


def test_a_stochastic_operator_is_never_shared():
    catalog = KNOWN | {"random_uniform"}
    deterministic = readable.FastExprParser("add(ts_mean(close, 5), ts_mean(close, 5))").parse()
    stochastic = readable.FastExprParser(
        "add(random_uniform(close), random_uniform(close))"
    ).parse()
    assert readable.mandatory_dedup_nodes(deterministic, catalog)
    assert not readable.mandatory_dedup_nodes(stochastic, catalog)


# ---------------------------------------------------------------------------
# 7. Final review: the alias budget and operator-sharing safety
# ---------------------------------------------------------------------------

ALIAS_BUDGET_OPERATORS = OPERATORS + [
    {"name": "rank", "expression": "rank(x)", "description": "Ranks the input."},
    {"name": "random_uniform", "expression": "random_uniform(x)",
     "description": "A uniform draw over the input."},
]


def _thirteen_repeated():
    parts = []
    for i in range(13):
        parts += [f"ts_mean(close, {i + 2})", f"ts_mean(close, {i + 2})"]
    return "add(" + ", ".join(parts) + ")"


def test_mandatory_aliases_are_all_kept_past_the_readability_cap():
    expression = _thirteen_repeated()
    root = readable.FastExprParser(expression).parse()
    candidates = readable.candidate_nodes(root, expression)
    choices = readable.deterministic_choices(
        root, candidates, expression, ReadableAlphaBuilder.MAX_ALIASES,
        known_operators=KNOWN,
    )
    mandatory = readable.mandatory_dedup_nodes(root, KNOWN)
    assert len(mandatory) == 13 > ReadableAlphaBuilder.MAX_ALIASES
    assert {n.node_id for n in mandatory} <= {c.node_id for c in choices}
    assignments, alpha = readable.compile_aliases(expression, root, choices)
    readable.verify_expansion(root, assignments, alpha)
    assert _eligible_duplicates(assignments, alpha) == 0


def test_the_token_budget_covers_the_required_alias_count():
    expression = _thirteen_repeated()
    root = readable.FastExprParser(expression).parse()
    required = readable.deterministic_choices(
        root, readable.candidate_nodes(root, expression), expression,
        ReadableAlphaBuilder.MAX_ALIASES, known_operators=KNOWN,
    )
    assert ReadableAlphaBuilder.plan_num_predict(len(required)) > \
        ReadableAlphaBuilder.plan_num_predict(ReadableAlphaBuilder.MAX_ALIASES)


class _UnusableAnswer:
    """A model that answers a schema-invalid plan: the deterministic path must survive."""

    response_metadata = {"done": True, "done_reason": "stop"}

    def model_copy(self, update):
        return self

    def with_structured_output(self, schema, include_raw=False):
        self.schema = schema
        return self

    def invoke(self, messages):
        class _Raw:
            content = '{"aliases": [{"node_id": "nope", "name": "x"}]}'
            response_metadata = {"done": True, "done_reason": "stop"}

        return {"parsed": self.schema.model_construct(aliases=[]), "raw": _Raw()}


def test_the_deterministic_fallback_holds_all_mandatory_names():
    expression = _thirteen_repeated()
    facts = {}
    text = ReadableAlphaBuilder.explain(
        _UnusableAnswer(), expression, PROFILE, ALIAS_BUDGET_OPERATORS, facts=facts
    )
    assignments = [readable.Assignment(**a) for a in facts["selections"]["aliases"]]
    _, final = _split(text, len(assignments))
    readable.verify_expansion(readable.FastExprParser(expression).parse(), assignments, final)
    assert len(assignments) == 13
    assert _eligible_duplicates(assignments, final) == 0


@pytest.mark.parametrize("expression", [
    "add(rank(random_uniform(close)), rank(random_uniform(close)))",
    "add(ts_mean(random_uniform(close), 5), ts_mean(random_uniform(close), 5))",
])
def test_an_unshareable_operator_is_not_shared_indirectly(expression):
    root = readable.FastExprParser(expression).parse()
    catalog = KNOWN | {"rank", "random_uniform"}
    assert readable.mandatory_dedup_nodes(root, catalog) == []
    choices = readable.deterministic_choices(
        root, readable.candidate_nodes(root, expression), expression,
        ReadableAlphaBuilder.MAX_ALIASES, known_operators=catalog,
    )
    assert choices == []


def test_unknown_operator_semantics_are_treated_conservatively():
    root = readable.FastExprParser("add(mystery_op(close), mystery_op(close))").parse()
    # An operator the catalog does not list is not shared: AST equality is not
    # evidence of safe runtime sharing, and unknown semantics do not default
    # to safe.
    assert readable.mandatory_dedup_nodes(root, KNOWN) == []
    # Once it is listed in the catalog, the same expression is shared.
    assert readable.mandatory_dedup_nodes(root, KNOWN | {"mystery_op"})
    # Without a catalog at all, nothing is shared.
    assert readable.mandatory_dedup_nodes(root) == []
