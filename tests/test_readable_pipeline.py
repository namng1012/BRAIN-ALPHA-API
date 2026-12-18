"""Regression tests for the readable-alpha pipeline: parse, name, verify, fall back.

The readable form is a rewrite of an executable FASTEXPR, so the only thing
that makes it safe is the verifier: the expanded alpha must have the original
AST. These tests pin the parser's grammar, the verifier's rejections, the
deterministic selection, and the fallback path that keeps an alpha when a
rewrite cannot be verified.

The model is never called: either it is None, or it is a stand-in that fails,
or it is a real ChatOllama pointed at a socket that accepts and never answers.
"""

import socket
import threading
import time

import httpx
import pytest
from langchain_ollama import ChatOllama
from pydantic import BaseModel

from Functions.generation.llm import readable
from Functions.generation.llm.builder import ReadableAlphaBuilder
from Functions.generation.llm.models import MODEL, local_llm

COMPLEX = (
    "add(ts_rank(divide(close, open), 20), "
    "multiply(group_zscore(ts_mean(volume, 10), sector), ts_corr(returns, vwap, 60)))"
)

PROFILE = {
    "data": {
        "fields": [
            {"fieldid": "close", "field_description": "The closing price of the instrument."},
            {"fieldid": "open", "field_description": "The opening price of the instrument."},
            {"fieldid": "volume", "field_description": "Shares traded during the period."},
            {"fieldid": "sector", "field_description": "The sector the instrument belongs to."},
            {"fieldid": "returns", "field_description": "The period return of the instrument."},
            {"fieldid": "vwap", "field_description": "The volume weighted average price."},
        ]
    }
}

OPERATORS = [
    {"name": "rank", "description": "Ranks the input across the cross section."},
    {"name": "ts_rank", "description": "Ranks the input over a time window."},
    {"name": "ts_mean", "description": "The mean of the input over a time window."},
    {"name": "group_zscore", "description": "The z-score of the input within a group."},
    {"name": "ts_corr", "description": "The correlation of two inputs over a window."},
]


KNOWN = {o["name"] for o in OPERATORS} | {
    "add", "divide", "multiply", "ts_rank", "ts_mean", "ts_corr", "group_zscore",
}


def node_with_id(root, node_id):
    return next(n for n in readable.walk(root) if n.node_id == node_id)


# ---------------------------------------------------------------------------
# The parser
# ---------------------------------------------------------------------------

def test_parser_reads_nested_calls_kwargs_and_grouping():
    root = readable.FastExprParser("rank(ts_mean(close, d=5)) + (open * 2)").parse()
    kinds = [n.kind for n in readable.walk(root)]
    assert kinds.count("call") == 2
    assert kinds.count("binary") == 2
    assert kinds.count("group") == 1
    assert kinds.count("kwarg") == 1


def test_parser_reads_unary_ternary_attr_and_index():
    root = readable.FastExprParser("-close ? a.b[0] : !open").parse()
    kinds = {n.kind for n in readable.walk(root)}
    assert {"ternary", "attr", "index", "unary"} <= kinds


def test_parser_reads_variadic_and_scientific_numbers():
    root = readable.FastExprParser("max(a, b, c, 1.5e-3)").parse()
    call = root
    assert call.kind == "call"
    assert len(call.children) == 5


def test_parser_rejects_trailing_comma():
    with pytest.raises(readable.ParseError):
        readable.FastExprParser("rank(close,)").parse()


def test_parser_rejects_unknown_syntax():
    with pytest.raises(readable.ParseError):
        readable.FastExprParser("rank(close); rank(open)").parse()
    with pytest.raises(readable.ParseError):
        readable.FastExprParser("").parse()


# ---------------------------------------------------------------------------
# The verifier
# ---------------------------------------------------------------------------

def _compiled(expression, choices=None):
    root = readable.FastExprParser(expression).parse()
    if choices is None:
        candidates = readable.candidate_nodes(root, expression)
        choices = readable.deterministic_choices(
            root, candidates, expression, known_operators=KNOWN
        )
    return root, readable.compile_aliases(expression, root, choices)


def test_verifier_accepts_the_deterministic_plan():
    root, (assignments, alpha) = _compiled(COMPLEX)
    assert assignments
    readable.verify_expansion(root, assignments, alpha)


def test_verifier_rejects_a_self_reference():
    root = readable.FastExprParser("rank(close)").parse()
    call = root
    assignments = [readable.Assignment(name="close", expression="rank(close)")]
    alpha = "close"
    with pytest.raises(ValueError, match="Self-reference"):
        readable.verify_expansion(root, assignments, alpha)


def test_verifier_rejects_a_forward_reference():
    root = readable.FastExprParser("add(rank(close), rank(open))").parse()
    assignments = [
        readable.Assignment(name="first", expression="rank(second)"),
        readable.Assignment(name="second", expression="rank(open)"),
    ]
    with pytest.raises(ValueError, match="Forward alias"):
        readable.verify_expansion(root, assignments, "add(first, second)")


def test_verifier_rejects_an_unused_assignment():
    root = readable.FastExprParser("rank(close)").parse()
    assignments = [readable.Assignment(name="unused", expression="rank(open)")]
    with pytest.raises(ValueError, match="Unused"):
        readable.verify_expansion(root, assignments, "rank(close)")


def test_verifier_rejects_a_changed_operator():
    root = readable.FastExprParser("rank(close)").parse()
    assignments = [readable.Assignment(name="named", expression="ts_rank(close, 5)")]
    with pytest.raises(ValueError, match="not identical"):
        readable.verify_expansion(root, assignments, "named")


def test_verifier_rejects_a_changed_parameter():
    root = readable.FastExprParser("rank(close)").parse()
    assignments = [readable.Assignment(name="named", expression="rank(open)")]
    with pytest.raises(ValueError, match="not identical"):
        readable.verify_expansion(root, assignments, "named")


# ---------------------------------------------------------------------------
# The deterministic selection
# ---------------------------------------------------------------------------

def test_deterministic_choices_names_nothing_for_a_short_expression():
    expression = "rank(close)"
    root = readable.FastExprParser(expression).parse()
    candidates = readable.candidate_nodes(root, expression)
    assert readable.deterministic_choices(root, candidates, expression) == []


def test_deterministic_choices_is_unique_and_never_shadows_an_identifier():
    root = readable.FastExprParser(COMPLEX).parse()
    candidates = readable.candidate_nodes(root, COMPLEX)
    choices = readable.deterministic_choices(root, candidates, COMPLEX, known_operators=KNOWN)
    names = [c.name for c in choices]
    assert len(names) == len(set(names))
    identifiers = readable.original_identifiers(COMPLEX)
    assert not set(names) & identifiers
    ids = [c.node_id for c in choices]
    assert len(ids) == len(set(ids))


def test_deterministic_choices_are_emitted_in_postorder():
    root = readable.FastExprParser(COMPLEX).parse()
    candidates = readable.candidate_nodes(root, COMPLEX)
    choices = readable.deterministic_choices(root, candidates, COMPLEX, known_operators=KNOWN)
    order = [n.node_id for n in readable.postorder(root) if n.node_id in {c.node_id for c in choices}]
    assert order == [c.node_id for c in choices]


def test_merge_model_names_keeps_python_nodes_and_rejects_a_collision():
    root = readable.FastExprParser(COMPLEX).parse()
    candidates = readable.candidate_nodes(root, COMPLEX)
    required = readable.deterministic_choices(root, candidates, COMPLEX, known_operators=KNOWN)
    first = required[0]
    proposal = [readable.AliasChoice(node_id=first.node_id, name="close")]
    merged, notes = readable.merge_model_names(required, proposal, COMPLEX, set())
    assert [m.node_id for m in merged] == [r.node_id for r in required]
    assert merged[0].name == first.name
    assert notes


# ---------------------------------------------------------------------------
# The fallback
# ---------------------------------------------------------------------------

def test_a_plan_that_fails_verification_falls_back_to_the_deterministic_one():
    root = readable.FastExprParser(COMPLEX).parse()
    candidates = readable.candidate_nodes(root, COMPLEX)
    required = readable.deterministic_choices(root, candidates, COMPLEX, known_operators=KNOWN)
    # The first selected node is named `close`, an identifier of the
    # expression: the plan no longer expands to the original AST.
    bad = [readable.AliasChoice(node_id=required[0].node_id, name="close")]
    notes = []
    assignments, alpha = ReadableAlphaBuilder._verified_rewrite(
        COMPLEX, root, required, bad, notes
    )
    expected_assignments, expected_alpha = readable.compile_aliases(COMPLEX, root, required)
    assert alpha == expected_alpha
    assert [a.name for a in assignments] == [a.name for a in expected_assignments]
    readable.verify_expansion(root, assignments, alpha)
    assert any("rejected" in note for note in notes)
    assert any("Fell back" in note for note in notes)


def test_when_no_plan_verifies_the_expression_is_kept_unchanged():
    expression = "rank(close)"
    root = readable.FastExprParser(expression).parse()
    bad = [readable.AliasChoice(node_id=root.node_id, name="close")]
    notes = []
    assignments, alpha = ReadableAlphaBuilder._verified_rewrite(
        expression, root, bad, bad, notes
    )
    assert assignments == []
    assert alpha == expression
    assert any("unaliased" in note for note in notes)


class _FailingLlm:
    """A stand-in whose every request fails, as an unreachable server would."""

    def bind(self, **kwargs):
        return self

    def with_structured_output(self, schema):
        return self

    def invoke(self, messages):
        raise ConnectionError("ollama is not reachable")


def test_explain_survives_an_unavailable_model():
    text = ReadableAlphaBuilder.explain(_FailingLlm(), COMPLEX, PROFILE, OPERATORS)
    assert "IMPLEMENTATION:" in text
    assert "HYPOTHESIS [tentative]:" in text
    assert "= " in text  # the deterministic assignments are still there


def test_explain_without_a_model_is_deterministic():
    text = ReadableAlphaBuilder.explain(None, COMPLEX, PROFILE, OPERATORS)
    assert "IMPLEMENTATION:" in text


def test_explain_keeps_the_expression_when_the_parser_rejects_it():
    with pytest.raises(readable.ParseError):
        ReadableAlphaBuilder.explain(None, "rank(close,)", PROFILE, OPERATORS)


# ---------------------------------------------------------------------------
# The timeout, through the real httpx stack
# ---------------------------------------------------------------------------

@pytest.fixture
def silent_server():
    """A TCP server on loopback that accepts a connection and never answers."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen()
    port = server.getsockname()[1]
    stop = threading.Event()
    held = []

    def serve():
        server.settimeout(0.1)
        while not stop.is_set():
            try:
                conn, _ = server.accept()
            except (TimeoutError, OSError):
                continue
            held.append(conn)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        stop.set()
        thread.join(timeout=2)
        for conn in held:
            conn.close()
        server.close()


def test_the_client_timeout_is_set_on_the_httpx_client():
    llm = local_llm(timeout=7)
    assert llm._client._client.timeout.read == 7
    assert local_llm()._client._client.timeout == httpx.Timeout(None)


def test_the_model_tag_has_no_trailing_whitespace():
    assert MODEL == MODEL.strip()


def test_a_silent_server_raises_a_timeout(silent_server):
    llm = ChatOllama(model=MODEL, base_url=silent_server, client_kwargs={"timeout": 0.2})
    started = time.monotonic()
    with pytest.raises(httpx.TimeoutException):
        llm.invoke("hello")
    assert time.monotonic() - started < 10


def test_explain_returns_the_deterministic_text_after_a_timeout(silent_server):
    llm = ChatOllama(model=MODEL, base_url=silent_server, client_kwargs={"timeout": 0.2})
    text = ReadableAlphaBuilder.explain(llm, COMPLEX, PROFILE, OPERATORS)
    assert "IMPLEMENTATION:" in text
    assert "= " in text


def test_description_returns_the_deterministic_text_after_a_timeout(silent_server):
    from Functions.generation.llm import description

    llm = ChatOllama(model=MODEL, base_url=silent_server, client_kwargs={"timeout": 0.2})
    profile = dict(PROFILE, levels={})
    text = description.explain(llm, COMPLEX, profile, OPERATORS)
    assert "Idea:" in text
    assert "Rationale for data used:" in text
    assert "Rationale for operators used:" in text
