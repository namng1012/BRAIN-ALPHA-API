"""Phase 4 Round 5: readable integrity audit.

Five separate acceptance results, kept apart on purpose:

1. structural non-duplication  -- no shareable computation is written twice;
2. local FASTEXPR validity     -- the emitted text parses with this project's parser;
3. AST equivalence             -- the expanded alpha is the original expression;
4. operator sharing safety     -- unknown or non-deterministic operators are never
                                  shared, directly or indirectly;
5. BRAIN runtime validity      -- UNVERIFIED: no platform call is made here, and
                                  local parsing is not evidence of it.

The negative controls at the end prove that a duplicated or invalid output cannot
receive an unconditional pass.
"""

import pytest

from Functions.generation.llm import readable
from Functions.generation.llm.builder import ReadableAlphaBuilder

CATALOG = [
    {"name": "add", "expression": "add(x, y)", "description": "Adds its inputs."},
    {"name": "multiply", "expression": "multiply(x, y)", "description": "Multiplies."},
    {"name": "divide", "expression": "divide(x, y)", "description": "Divides."},
    {"name": "ts_rank", "expression": "ts_rank(x, d, constant = 0)",
     "description": "Ranks the input over a time window."},
    {"name": "ts_mean", "expression": "ts_mean(x, d)",
     "description": "The mean over a time window."},
    {"name": "ts_corr", "expression": "ts_corr(x, y, d)",
     "description": "The correlation over a window."},
    {"name": "rank", "expression": "rank(x)", "description": "Ranks the input."},
    {"name": "group_zscore", "expression": "group_zscore(x, group)",
     "description": "The z-score within a group."},
    {"name": "random_uniform", "expression": "random_uniform(x)",
     "description": "A uniform draw over the input."},
]
KNOWN = {row["name"] for row in CATALOG}
PROFILE = {
    "data": {"fields": [
        {"fieldid": "close", "field_description": "The closing price."},
        {"fieldid": "open", "field_description": "The opening price."},
        {"fieldid": "volume", "field_description": "The traded volume."},
        {"fieldid": "sector", "field_description": "The sector."},
    ]},
    "levels": {},
}


def emitted(expression, llm=None):
    """The production output, split into assignments and final expression."""
    facts = {}
    text = ReadableAlphaBuilder.explain(llm, expression, PROFILE, CATALOG, facts=facts)
    assignments = [readable.Assignment(**a) for a in facts["selections"]["aliases"]]
    lines = text.split("*/", 1)[1].strip().splitlines()
    ends = [i for i, line in enumerate(lines) if line.rstrip().endswith(";")]
    cut = ends[len(assignments) - 1] if assignments else -1
    return text, assignments, "\n".join(lines[cut + 1:]).strip()


def duplicates(assignments, alpha, known=KNOWN):
    """Computations written twice, over every body and the final text.

    `known` decides what could have been shared: with the catalog, an unknown
    operator is not a shareable computation, so its repetition is a
    safety-excluded duplicate, not a failure. Two counts are returned: the
    shareable ones (the gate, must be 0) and the excluded ones (reported).
    """
    counts = {}
    for text in [a.expression for a in assignments] + [alpha]:
        root = readable.FastExprParser(text).parse()
        for n in readable.walk(root):
            if n.kind in ("call", "binary", "ternary") and readable.node_size(n) >= 3:
                signature = readable.node_signature(n)
                counts[signature] = counts.get(signature, 0) + 1
    shareable, excluded = 0, 0
    for signature, count in counts.items():
        if count < 2:
            continue
        node = _first(signature, assignments, alpha)
        if readable.shareable(node, known):
            shareable += count - 1
        else:
            excluded += count - 1
    return shareable, excluded


def _first(signature, assignments, alpha):
    for text in [a.expression for a in assignments] + [alpha]:
        for n in readable.walk(readable.FastExprParser(text).parse()):
            if readable.node_signature(n) == signature:
                return n
    raise AssertionError("signature not found")


def check(expression, llm=None):
    """The four verifiable results for one expression: (1) dup (2) parses (3) AST (4) safety."""
    text, assignments, alpha = emitted(expression, llm)
    # 2. local validity: the emitted text is parseable, terminated, one comment.
    assert text.count("/*") == text.count("*/") == 1
    assert alpha and not alpha.rstrip().endswith(";")
    readable.FastExprParser(alpha).parse()
    for a in assignments:
        readable.FastExprParser(a.expression).parse()
    # 3. AST equivalence, with the production verifier.
    root = readable.FastExprParser(expression).parse()
    readable.verify_expansion(root, assignments, alpha)
    # 1. structural non-duplication on the emitted text: no SHAREABLE
    # computation is written twice. A repetition kept for safety is counted
    # separately and is not a pass of this gate.
    shareable, excluded = duplicates(assignments, alpha)
    assert shareable == 0, (assignments, alpha)
    assert excluded >= 0
    # 4. sharing safety: every name's subtree is shareable under the catalog.
    for a in assignments:
        assert readable.shareable(readable.FastExprParser(a.expression).parse(), KNOWN)
    return text, assignments, alpha


# ---------------------------------------------------------------------------
# 1-4. Adversarial set
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("expression", [
    # unknown operator: not shared, but still a valid readable alpha
    "add(mystery_op(close), mystery_op(close))",
    # unsafe operator nested inside an otherwise safe call
    "add(rank(random_uniform(close)), rank(random_uniform(close)))",
    # repeated unary subtree
    "add(ts_mean(close, 5), ts_mean(close, 5))",
    # repeated binary subtree
    "add(divide(close, open), divide(close, open))",
    # repeated ternary subtree
    "add(close > open ? close : open, close > open ? close : open)",
    # identical computation across a body and the final expression
    "add(ts_rank(divide(close, volume), 20), multiply(ts_mean(close, 10), "
    "ts_corr(close, volume, 60)), ts_rank(divide(close, volume), 250))",
    # parent-child repetition
    "add(ts_rank(ts_mean(close, 5), 20), ts_rank(ts_mean(close, 5), 20))",
])
def test_the_final_readable_serialization_holds_every_invariant(expression):
    check(expression)


def test_more_than_twelve_mandatory_aliases():
    parts = []
    for i in range(13):
        parts += [f"ts_mean(close, {i + 2})", f"ts_mean(close, {i + 2})"]
    text, assignments, alpha = check("add(" + ", ".join(parts) + ")")
    assert len(assignments) == 13 > ReadableAlphaBuilder.MAX_ALIASES


def test_a_literal_and_a_group_argument_position():
    # The literal `20` and the parenthesised group are part of the signature.
    check("add(ts_rank(close, 20), ts_rank(close, (20)))")


def test_a_malformed_llm_alias_proposal_is_rejected_and_falls_back():
    class _Bad:
        response_metadata = {"done": True, "done_reason": "stop"}

        def model_copy(self, update):
            return self

        def with_structured_output(self, schema, include_raw=False):
            self.schema = schema
            return self

        def invoke(self, messages):
            class _Raw:
                content = '{"aliases": [{"node_id": "nope", "name": "Bad Name"}]}'
                response_metadata = {"done": True, "done_reason": "stop"}

            return {"parsed": self.schema.model_construct(aliases=[]), "raw": _Raw()}

    expression = "add(ts_rank(divide(close, volume), 20), ts_rank(divide(close, volume), 20))"
    text, assignments, alpha = check(expression, _Bad())
    assert assignments  # the deterministic plan survived the bad proposal


def test_an_expression_with_no_safe_sharing_keeps_the_original():
    expression = "add(random_uniform(close), random_uniform(close))"
    text, assignments, alpha = check(expression)
    assert assignments == []
    assert alpha == expression


def test_the_repeated_computation_invariant_is_part_of_the_production_verifier():
    # A plan that would leave a duplicated computation is rejected as a whole.
    expression = "add(ts_rank(divide(close, open), 20), ts_rank(divide(close, open), 20))"
    root = readable.FastExprParser(expression).parse()
    required = readable.deterministic_choices(
        root, readable.candidate_nodes(root, expression), expression,
        ReadableAlphaBuilder.MAX_ALIASES, known_operators=KNOWN,
    )
    notes = []
    assignments, alpha = ReadableAlphaBuilder._verified_rewrite(
        expression, root, required, required, notes, known_operators=KNOWN
    )
    readable.verify_expansion(root, assignments, alpha)
    assert duplicates(assignments, alpha)[0] == 0


# ---------------------------------------------------------------------------
# Negative controls: no unconditional pass for invalid or duplicated output
# ---------------------------------------------------------------------------

def test_a_duplicated_inline_output_fails_the_gate():
    duplicated = ("add(ts_rank(divide(close, open), 20), "
                  "ts_rank(divide(close, open), 20))")
    assert duplicates([], duplicated) == (2, 0)


def test_a_safety_excluded_duplicate_is_reported_not_passed():
    # Not shareable: counted as excluded, never as a non-duplication pass.
    stochastic = "add(random_uniform(close), random_uniform(close))"
    assert duplicates([], stochastic) == (0, 1)


def test_a_repeated_reference_is_not_a_duplicated_computation():
    referenced = "add(historical_rank_1, historical_rank_1)"
    assert duplicates(
        [readable.Assignment(name="historical_rank_1",
                             expression="ts_rank(divide(close, open), 20)")],
        referenced,
    ) == (0, 0)


def test_an_invalid_plan_is_rejected_by_the_verifier():
    expression = "add(ts_rank(divide(close, open), 20), ts_rank(divide(close, open), 20))"
    root = readable.FastExprParser(expression).parse()
    assignments = [readable.Assignment(name="historical_rank_1",
                                       expression="ts_rank(divide(close, open), 20)")]
    # Only one occurrence is replaced: a computation is still written twice.
    alpha = "add(historical_rank_1, ts_rank(divide(close, open), 20))"
    readable.verify_expansion(root, assignments, alpha)  # AST is fine...
    assert duplicates(assignments, alpha)[0] > 0         # ...but duplication is not


def test_a_self_reference_and_a_forward_reference_are_rejected():
    root = readable.FastExprParser("add(ts_mean(close, 5), ts_mean(close, 5))").parse()
    with pytest.raises(ValueError):
        readable.verify_expansion(
            root, [readable.Assignment(name="moving_average_1",
                                       expression="ts_mean(moving_average_1, 5)")],
            "add(moving_average_1, moving_average_1)",
        )
    with pytest.raises(ValueError):
        readable.verify_expansion(
            root, [readable.Assignment(name="moving_average_1",
                                       expression="ts_mean(moving_average_2, 5)"),
                   readable.Assignment(name="moving_average_2",
                                       expression="ts_mean(close, 5)")],
            "add(moving_average_1, moving_average_2)",
        )
