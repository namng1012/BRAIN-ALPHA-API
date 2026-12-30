"""Phase 3 Round 2: shared selection, parameter roles, and readable deduplication.

Three contracts are pinned here:

- the hypothesis selected once is what BOTH renderers show, and the neutral
  candidate is always eligible;
- a numeric parameter is a temporal window only when the operator signature
  puts it in a `d` slot, and its role is explicitly unknown otherwise;
- a repeated computation is named once, a different parameter is a different
  computation, and the expanded alpha still has the original AST.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from langchain_ollama import ChatOllama

from Functions import constants as const
from Functions.generation.llm import description, readable
from Functions.generation.llm.builder import ReadableAlphaBuilder
from Functions.generation.llm.models import MODEL

OPERATORS = [
    {"name": "ts_mean", "expression": "ts_mean(x, d)",
     "description": "The mean of the input over a time window."},
    {"name": "ts_corr", "expression": "ts_corr(x, y, d)",
     "description": "The correlation of two inputs over a window."},
    {"name": "signed_power", "expression": "signed_power(x, y)",
     "description": "Raises x to the power y, keeping the sign of x."},
    {"name": "ts_rank", "expression": "ts_rank(x, d, constant = 0)",
     "description": "Ranks the input over a time window."},
    {"name": "add", "expression": "add(x, y)", "description": "Adds its inputs."},
]

PROFILE = {
    "data": {"fields": [
        {"fieldid": "close", "field_description": "The closing price of the instrument."},
        {"fieldid": "volume", "field_description": "Shares traded during the period."},
    ]},
    "levels": {},
}


# ---------------------------------------------------------------------------
# 1. Shared hypothesis consumption
# ---------------------------------------------------------------------------

def _facts(expression):
    root = readable.FastExprParser(expression).parse()
    return readable.semantic_facts(root, expression, PROFILE, OPERATORS)


@pytest.mark.parametrize("chosen", ["f0_unknown", "f0_repricing", "f1_co-movement"])
def test_the_same_selected_hypothesis_reaches_both_renderers(chosen):
    shared = _facts("add(ts_mean(close, 20), ts_mean(volume, 5))")
    candidates = readable.hypothesis_candidates(PROFILE, facts=shared)
    text = next(c["text"] for c in candidates if c["id"] == chosen)
    shared["selections"] = {"hypothesis_id": chosen, "hypothesis": text}

    # The comment: the HYPOTHESIS line is the selection itself, rendered.
    comment = readable.format_output(readable.ReadableAlpha(
        hypothesis=text, implementation=readable.render_facts(shared),
        hint="", assignments=[], alpha="rank(close)",
    ))
    three_lines = description.describe(PROFILE, OPERATORS, shared)
    idea = three_lines.splitlines()[0]

    first = readable.first_sentence(text).rstrip(". ")
    flat_comment = " ".join(comment.split())
    assert first in flat_comment
    if chosen == "f0_unknown":
        # Neither renderer claims a mechanism the selection did not make.
        assert "Hypothesis, not established" not in idea
        assert "No mechanism is named" in idea
        assert "could be capturing" not in comment
    else:
        assert first in idea
    assert "drawn at random" in idea
    assert len(three_lines.splitlines()) == len(const.LABELS)


def test_the_description_keeps_the_three_line_contract_without_a_selection():
    text = description.describe(PROFILE, OPERATORS, _facts("ts_mean(close, 20)"))
    assert [line.split(":")[0] for line in text.splitlines()] == list(const.LABELS)
    assert "drawn at random" in text


def test_the_neutral_candidate_is_offered_even_when_metadata_exists():
    candidates = readable.hypothesis_candidates(PROFILE, facts=_facts("ts_mean(close, 20)"))
    assert candidates[0]["id"] == "f0_unknown"
    assert any(c["id"].endswith("_repricing") for c in candidates)


def test_a_non_empty_description_is_not_evidence_for_a_mechanism():
    # A described field still gets no default economic story: the neutral
    # candidate is first, and every field candidate carries the caveat.
    candidates = readable.hypothesis_candidates(PROFILE, facts=_facts("ts_mean(close, 20)"))
    assert candidates[0]["id"] == "f0_unknown"
    for candidate in candidates[1:]:
        assert "guess" in candidate["text"]
        assert "drawn at random" in candidate["text"]


# ---------------------------------------------------------------------------
# 2. Temporal versus non-temporal numeric parameters
# ---------------------------------------------------------------------------

def _step(expression, operator):
    shared = _facts(expression)
    return next(s for s in shared["steps"] if s["operator"] == operator)


def test_a_d_slot_is_a_temporal_window():
    step = _step("ts_mean(close, 22)", "ts_mean")
    assert step["windows"] == ["22"]
    # The field operand is kept too, and it has no parameter role.
    assert step["parameters_classified"][-1] == {"text": "22", "role": "window"}


def test_a_non_temporal_numeric_parameter_is_not_a_window():
    # signed_power(x, y): the second argument is an exponent, not a window.
    step = _step("signed_power(close, 2)", "signed_power")
    assert step["windows"] == []
    assert step["parameters_classified"][-1] == {"text": "2", "role": "unknown"}


def test_an_operator_absent_from_the_table_has_an_unknown_role():
    root = readable.FastExprParser("my_custom_op(close, 30)").parse()
    shared = readable.semantic_facts(root, "my_custom_op(close, 30)", PROFILE, OPERATORS)
    assert shared["steps"][0]["windows"] == []
    assert shared["steps"][0]["parameters_classified"][-1]["role"] == "unknown"


def test_a_keyword_window_is_classified_by_its_name():
    step = _step("ts_mean(close, d=22)", "ts_mean")
    assert step["windows"] == ["d=22"]
    assert step["parameters_classified"][-1] == {"text": "d=22", "role": "window"}


def test_different_windows_are_different_computations():
    shared = _facts("add(ts_mean(close, 22), ts_mean(close, 66))")
    windows = [s["windows"] for s in shared["steps"] if s["operator"] == "ts_mean"]
    assert windows == [["22"], ["66"]]


# ---------------------------------------------------------------------------
# 3. Structural and semantic deduplication of the readable form
# ---------------------------------------------------------------------------

def _name_all(expression):
    root = readable.FastExprParser(expression).parse()
    choices = [
        readable.AliasChoice(node_id=n.node_id, name=f"part_{i}")
        for i, n in enumerate(n for n in readable.walk(root) if n.kind == "call" and n is not root)
    ]
    return root, choices


def test_identical_subtrees_share_one_name():
    root, choices = _name_all("add(ts_rank(close, 20), ts_rank(close, 20))")
    assignments, alpha = readable.compile_aliases("add(ts_rank(close, 20), ts_rank(close, 20))",
                                                  root, choices)
    assert len(assignments) == 1
    assert alpha == f"add({assignments[0].name}, {assignments[0].name})"
    readable.verify_expansion(root, assignments, alpha)


def test_nested_repeated_subtrees_share_each_name():
    expression = "add(ts_rank(ts_mean(close, 5), 20), ts_rank(ts_mean(close, 5), 20))"
    root, choices = _name_all(expression)
    assignments, alpha = readable.compile_aliases(expression, root, choices)
    names = [a.name for a in assignments]
    assert len(names) == len(set(names)) == 2
    readable.verify_expansion(root, assignments, alpha)


def test_the_same_operator_with_different_parameters_is_not_merged():
    expression = "add(ts_mean(close, 22), ts_mean(close, 66))"
    root, choices = _name_all(expression)
    assignments, alpha = readable.compile_aliases(expression, root, choices)
    assert [a.expression for a in assignments] == ["ts_mean(close, 22)", "ts_mean(close, 66)"]
    readable.verify_expansion(root, assignments, alpha)


def test_reversed_operands_in_an_asymmetric_call_are_not_merged():
    expression = "add(ts_corr(close, volume, 10), ts_corr(volume, close, 10))"
    root, choices = _name_all(expression)
    assignments, alpha = readable.compile_aliases(expression, root, choices)
    assert len(assignments) == 2
    readable.verify_expansion(root, assignments, alpha)


def test_an_alias_chain_is_collapsed():
    # A body that stands for nothing but a name defined below it is a chain,
    # and the helper collapses it. It is a guard: the verifier would also
    # reject the chain as an unused intermediate name.
    assert readable._alias_chain("moving_average_1", {"moving_average_1"}) == "moving_average_1"
    assert readable._alias_chain("(moving_average_1)", {"moving_average_1"}) == "moving_average_1"
    assert readable._alias_chain("ts_rank(moving_average_1, 20)", {"moving_average_1"}) is None
    assert readable._alias_chain("not_defined_yet", {"moving_average_1"}) is None


def test_a_field_is_described_once_in_the_comment():
    expression = "add(close, ts_mean(close, 5))"
    shared = _facts(expression)
    comment = readable.render_facts(shared)
    assert comment.count("The closing price of the instrument") == 1


def test_a_repeated_operator_sentence_is_not_repeated():
    expression = "add(ts_mean(close, 5), ts_mean(volume, 5))"
    shared = _facts(expression)
    comment = readable.render_facts(shared)
    assert comment.count("ts_mean with 5 takes") == 1
    # The two calls differ in their operand, so both facts are kept.
    assert "close, 5, then volume, 5" in comment


def test_the_deterministic_selection_names_each_distinct_subtree_once():
    expression = ("add(ts_rank(divide(close, volume), 20), "
                  "ts_rank(divide(close, volume), 20))")
    root = readable.FastExprParser(expression).parse()
    candidates = readable.candidate_nodes(root, expression)
    choices = readable.deterministic_choices(root, candidates, expression)
    signatures = [readable.node_signature(n) for n in readable.walk(root)
                  if n.node_id in {c.node_id for c in choices}]
    assert len(signatures) == len(set(signatures))


# ---------------------------------------------------------------------------
# 4. One request, invalid selection, original-expression fallback
# ---------------------------------------------------------------------------

class _Handler(BaseHTTPRequestHandler):
    requests = []
    answer = {}

    def log_message(self, format, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
        type(self).requests.append(body)
        payload = json.dumps({
            "message": {"role": "assistant", "content": json.dumps(type(self).answer)},
            "done": True, "done_reason": "stop",
        }) + "\n"
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        self.wfile.write(payload.encode())


@pytest.fixture
def server():
    _Handler.requests = []
    _Handler.answer = {}
    httpd = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


COMPLEX = (
    "add(ts_rank(divide(close, volume), 20), "
    "multiply(ts_mean(close, 10), ts_corr(close, volume, 60)), "
    "ts_rank(divide(close, volume), 250))"
)


def _llm(httpd):
    return ChatOllama(model=MODEL, base_url=f"http://127.0.0.1:{httpd.server_port}")


def test_an_invalid_selection_gets_the_neutral_hypothesis_and_one_request(server):
    _Handler.answer = {"aliases": [], "hypothesis_id": "f0_repricing", "hint_id": 0}
    facts = {}
    text = ReadableAlphaBuilder.explain(
        _llm(server), COMPLEX, PROFILE, OPERATORS, facts=facts,
    )
    assert len(_Handler.requests) == 1
    assert facts["selections"]["hypothesis_id"] == "f0_repricing"
    assert "HYPOTHESIS [tentative]: Starting from close:" in " ".join(text.split())


def test_the_original_expression_is_kept_when_no_plan_verifies():
    expression = "rank(close)"
    root = readable.FastExprParser(expression).parse()
    bad = [readable.AliasChoice(node_id=root.node_id, name="close")]
    assignments, alpha = ReadableAlphaBuilder._verified_rewrite(
        expression, root, bad, bad, []
    )
    assert (assignments, alpha) == ([], expression)
