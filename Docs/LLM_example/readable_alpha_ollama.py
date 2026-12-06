#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WorldQuant BRAIN FASTEXPR -> readable Fast Expression (one-file tool).

Goal:
    - Let a local Ollama model choose the *names* of intermediate AST nodes
      and write cautious documentation.
    - Never let the LLM generate or modify the executable expression itself.
    - Render aliases from exact source spans and verify the expanded AST.

Requirements:
    Python >= 3.10, pydantic >= 2.
    No LangChain required; Ollama uses the local HTTP API /api/chat.
    Optional: pass an existing LangChain ChatOllama instance to
              explain_expression(llm, expression, profile, operators).

Install:
    pip install 'pydantic>=2'
    ollama pull qwen2.5-coder:7b       # example; use a model installed locally

Examples:
    python readable_alpha_ollama.py --self-test
    python readable_alpha_ollama.py --expression 'group_zscore(ts_mean(x,22),sector)' --no-llm
    python readable_alpha_ollama.py --file input.txt --model qwen2.5-coder:7b --output alpha.txt
    python readable_alpha_ollama.py --file input.txt --profile profile.json \\
        --operators operators.csv --format json --output result.json

Input limitations (fail closed):
    This is a conservative Fast Expression *subset parser*, not an official
    complete WorldQuant grammar. It handles ordinary function calls, keyword
    arguments, numbers, strings, parentheses, unary/binary operators,
    logical operators, ternary ?:, attributes, and indexing.
    Unknown constructs raise ParseError; they are NOT auto-repaired.

What is verified:
    - The parsed expression can be recovered from the generated assignments.
    - Exact operator/identifier/number/string lexemes and AST order preserved.
    - No alias collides with an original identifier; no unused/forward aliases.
    This does NOT prove BRAIN accepts assignment/comment syntax or guarantees
    equal runtime results. Compare on the BRAIN platform with identical settings.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Model-facing schemas (LLM never writes executable FASTEXPR)
# ---------------------------------------------------------------------------

class AliasChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node_id: str
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")


class ReadablePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    implementation: str
    hypothesis: str | None = None
    hypothesis_status: Literal["not_established", "tentative", "supported"] = "not_established"
    hint: str | None = None
    aliases: list[AliasChoice] = Field(default_factory=list)


class Assignment(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    expression: str


class ReadableAlpha(BaseModel):
    hypothesis: str
    implementation: str
    hint: str
    assignments: list[Assignment]
    alpha: str
    hypothesis_status: str = "not_established"
    verified: bool = False


# ---------------------------------------------------------------------------
# Lexer: preserve original text spans and exact quoted strings/numbers
# ---------------------------------------------------------------------------

class ParseError(ValueError):
    pass


@dataclass(frozen=True)
class Token:
    typ: str
    text: str
    start: int
    end: int


TOKEN_RE = re.compile(
    r'''(?P<WS>\s+)
       |(?P<STRING>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
       |(?P<NUMBER>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)
       |(?P<IDENT>[A-Za-z_][A-Za-z_0-9]*)
       |(?P<OP>\*\*|<=|>=|==|!=|&&|\|\||[()+\-*/%<>=!~?:,;.\[\]])
       |(?P<BAD>.)''',
    re.VERBOSE | re.DOTALL,
)


def tokenize(source: str) -> list[Token]:
    result: list[Token] = []
    for m in TOKEN_RE.finditer(source):
        typ = m.lastgroup or "BAD"
        value = m.group()
        if typ == "WS":
            continue
        if typ == "BAD":
            raise ParseError(f"Unsupported character {value!r} at offset {m.start()}")
        result.append(Token(typ, value, m.start(), m.end()))
    result.append(Token("EOF", "", len(source), len(source)))
    return result


@dataclass
class Node:
    kind: str
    start: int
    end: int
    label: str = ""
    children: list[Node] = field(default_factory=list)
    node_id: str = ""
    depth: int = 0


# Binding powers used solely for parsing and equivalence validation.
# For any unrecognized syntax, parsing fails rather than guessing behavior.
INFIX_BP: dict[str, tuple[int, int]] = {
    "||": (10, 11), "or": (10, 11),
    "&&": (20, 21), "and": (20, 21),
    "==": (30, 31), "!=": (30, 31),
    "<": (40, 41), "<=": (40, 41), ">": (40, 41), ">=": (40, 41),
    "+": (50, 51), "-": (50, 51),
    "*": (60, 61), "/": (60, 61), "%": (60, 61),
    "**": (80, 80),
}
PREFIX_OPS = {"+", "-", "!", "~", "not"}


class FastExprParser:
    """Conservative Pratt parser for an expression (not a FASTEXPR interpreter)."""

    def __init__(self, source: str):
        self.source = source
        self.tokens = tokenize(source)
        self.i = 0

    def peek(self, n: int = 0) -> Token:
        idx = min(self.i + n, len(self.tokens) - 1)
        return self.tokens[idx]

    def take(self, text: str | None = None) -> Token:
        t = self.peek()
        if text is not None and t.text != text:
            raise ParseError(f"Expected {text!r} at offset {t.start}, got {t.text!r}")
        if t.typ == "EOF":
            raise ParseError(f"Unexpected end of expression at offset {t.start}")
        self.i += 1
        return t

    def parse(self) -> Node:
        if self.peek().typ == "EOF":
            raise ParseError("Empty expression")
        root = self.expr(0)
        if self.peek().typ != "EOF":
            t = self.peek()
            raise ParseError(f"Unexpected token {t.text!r} at offset {t.start}")
        number_nodes(root)
        return root

    def expr(self, min_bp: int) -> Node:
        t = self.take()
        if t.text in PREFIX_OPS and (t.typ != "STRING"):
            rhs = self.expr(70)
            lhs = Node("unary", t.start, rhs.end, t.text, [rhs])
        elif t.text == "(":
            child = self.expr(0)
            close = self.take(")")
            lhs = Node("group", t.start, close.end, children=[child])
        elif t.typ in ("IDENT", "NUMBER", "STRING"):
            lhs = Node("atom", t.start, t.end, t.text)
        else:
            raise ParseError(f"Expected operand at offset {t.start}, got {t.text!r}")

        while True:
            t = self.peek()
            if t.text == "(":
                self.take("(")
                args: list[Node] = []
                if self.peek().text != ")":
                    while True:
                        if self.peek().typ == "IDENT" and self.peek(1).text == "=":
                            key = self.take()
                            self.take("=")
                            val = self.expr(0)
                            args.append(Node("kwarg", key.start, val.end, key.text, [val]))
                        else:
                            args.append(self.expr(0))
                        if self.peek().text != ",":
                            break
                        self.take(",")
                        if self.peek().text == ")":
                            raise ParseError("Trailing comma in function call not supported")
                close = self.take(")")
                lhs = Node("call", lhs.start, close.end, children=[lhs, *args])
                continue
            if t.text == "[":
                self.take("[")
                index = self.expr(0)
                close = self.take("]")
                lhs = Node("index", lhs.start, close.end, children=[lhs, index])
                continue
            if t.text == "." and self.peek(1).typ == "IDENT":
                self.take(".")
                attribute = self.take()
                lhs = Node("attr", lhs.start, attribute.end, attribute.text, [lhs])
                continue
            if t.text == "?" and min_bp <= 5:
                self.take("?")
                yes = self.expr(0)
                self.take(":")
                no = self.expr(5)
                lhs = Node("ternary", lhs.start, no.end, children=[lhs, yes, no])
                continue
            bp = INFIX_BP.get(t.text)
            if bp is None or bp[0] < min_bp:
                break
            op = self.take()
            rhs = self.expr(bp[1])
            lhs = Node("binary", lhs.start, rhs.end, op.text, [lhs, rhs])
        return lhs


def number_nodes(root: Node) -> None:
    counter = 0

    def rec(node: Node, depth: int) -> None:
        nonlocal counter
        counter += 1
        node.node_id = f"n{counter:03d}"
        node.depth = depth
        for child in node.children:
            rec(child, depth + 1)

    rec(root, 0)


def walk(root: Node):
    yield root
    for ch in root.children:
        yield from walk(ch)


def node_size(node: Node) -> int:
    return 1 + sum(node_size(child) for child in node.children)


def operator_name(node: Node) -> str:
    if node.kind == "call":
        callee = node.children[0]
        if callee.kind == "atom":
            return callee.label
    return node.label if node.kind in ("binary", "unary") else node.kind


def node_signature(node: Node, aliases: dict[str, Node] | None = None,
                   active: frozenset[str] = frozenset()) -> tuple:
    """Structural equality including exact lexical spelling of all leaf tokens."""
    if node.kind == "atom" and aliases and node.label in aliases:
        if node.label in active:
            raise ValueError(f"Recursive alias: {node.label}")
        return node_signature(aliases[node.label], aliases, active | {node.label})
    return (
        node.kind,
        node.label,
        tuple(node_signature(ch, aliases, active) for ch in node.children),
    )


# ---------------------------------------------------------------------------
# Model candidates and cautious prompt
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You document quantitative expressions for human readers.
The code has ALREADY been parsed by a deterministic parser.
You do NOT generate, edit, simplify, or reorder executable FASTEXPR.

Return JSON matching the supplied schema, nothing else.
Choose 3-8 helpful AST node IDs to name when available; fewer for short code.
Only select a node_id from the supplied candidate list. No duplicate node IDs.
Names: lowercase ASCII letters/digits/underscore, start with a letter.
Prefer meaningful computation names over vague 'alpha_1', but NEVER invent
specific vendor field meanings; rely only on supplied metadata.
Choose meaningful intermediate nodes even if they occur only once.
Avoid naming every rank() or each simple arithmetic operation.

Implementation: describe WHAT the expression actually computes, using the
provided operator descriptions. Retain relevant exact numeric parameters.
Do not infer undocumented behavior, units, or timing mechanics.
A rank inserted by the builder still computes a rank; mention provenance only
where metadata explicitly supports it.

Hypothesis: expressions may have been assembled randomly. Do NOT manufacture
an economic explanation. Use null and 'not_established' if a coherent economic
mechanism is unsupported. A tentative idea must explicitly say it is a guess.
Never mark 'supported' without actual provided independent supporting evidence.
Hint: at most one focused, testable next step, or null.
"""


def candidate_nodes(root: Node, source: str, max_candidates: int = 60) -> list[dict]:
    candidates: list[dict] = []
    for n in walk(root):
        if n is root or n.kind not in ("call", "binary", "ternary"):
            continue
        size = node_size(n)
        if size < 3:
            continue
        substring = source[n.start:n.end]
        candidates.append({
            "node_id": n.node_id,
            "kind": n.kind,
            "operator": operator_name(n),
            "depth": n.depth,
            "ast_size": size,
            "source": (substring if len(substring) <= 260 else substring[:257] + "..."),
        })
    if len(candidates) > max_candidates:
        # Show deeper and shallower candidates, rather than only the largest ones.
        candidates.sort(key=lambda c: (-min(c["ast_size"], 30), c["depth"], c["node_id"]))
        candidates = candidates[:max_candidates]
    return candidates


def _get_profile_fields(profile: Any) -> list[dict]:
    if not isinstance(profile, dict):
        return []
    data = profile.get("data", {})
    fields = data.get("fields", []) if isinstance(data, dict) else []
    return [r for r in fields if isinstance(r, dict)]


def _get_group(profile: Any) -> Any:
    if not isinstance(profile, dict):
        return None
    data = profile.get("data", {})
    return data.get("group") if isinstance(data, dict) else None


def _operator_rows(operators: Any) -> list[dict]:
    if operators is None:
        return []
    if hasattr(operators, "to_dict"):
        try:
            return operators.to_dict("records")  # pandas.DataFrame
        except (TypeError, ValueError):
            pass
    if isinstance(operators, list):
        return [x for x in operators if isinstance(x, dict)]
    if isinstance(operators, dict):
        return [dict(name=k, description=v) for k, v in operators.items()]
    return []


def model_payload(source: str, profile: dict | None, operators: Any,
                  root: Node, candidates: list[dict]) -> dict:
    used = sorted({operator_name(n) for n in walk(root) if n.kind == "call"})
    descriptions = []
    for row in _operator_rows(operators):
        if str(row.get("name", "")) in used:
            descriptions.append({
                "name": str(row["name"]),
                "description": str(row.get("description", ""))[:800],
            })
    fields = []
    for f in _get_profile_fields(profile):
        fields.append({
            "fieldid": f.get("fieldid", ""),
            "type": f.get("type", ""),
            "category": f.get("categoryname", ""),
            "dataset": f.get("datasetname", ""),
            "description": f.get("field_description", ""),
        })
    payload = {
        "original_expression": source,
        "fields": fields,
        "group_field": _get_group(profile),
        "known_operator_definitions": descriptions,
        "operators_without_provided_definitions": sorted(set(used) - {x["name"] for x in descriptions}),
        "candidate_AST_nodes": candidates,
    }
    if isinstance(profile, dict) and "tree" in profile:
        # The external build tree is useful context, NOT the parsing authority.
        provenance = json.dumps(profile["tree"], ensure_ascii=False, default=str)
        payload["builder_tree_optional"] = provenance[:7000]
    return payload


# ---------------------------------------------------------------------------
# Ollama structured output via standard-library HTTP
# ---------------------------------------------------------------------------

class OllamaHTTP:
    def __init__(self, model: str = "qwen2.5-coder:7b",
                 base_url: str = "http://127.0.0.1:11434", timeout: int = 180):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def get_plan(self, payload: dict) -> ReadablePlan:
        request_body = {
            "model": self.model,
            "stream": False,
            "format": ReadablePlan.model_json_schema(),
            "options": {"temperature": 0},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": "Return JSON. Input:\n" + json.dumps(
                    payload, ensure_ascii=False, separators=(",", ":")
                )},
            ],
        }
        req = urllib.request.Request(
            self.base_url + "/api/chat",
            data=json.dumps(request_body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as response:
            obj = json.loads(response.read().decode("utf-8"))
        content = obj.get("message", {}).get("content", "")
        return ReadablePlan.model_validate_json(content)


def get_plan_from_llm(llm: Any, payload: dict) -> ReadablePlan:
    if isinstance(llm, OllamaHTTP):
        return llm.get_plan(payload)
    if hasattr(llm, "with_structured_output"):
        # Works with LangChain chat-models when the optional packages exist.
        try:
            chain = llm.with_structured_output(ReadablePlan, method="json_schema")
        except TypeError:
            chain = llm.with_structured_output(ReadablePlan)
        result = chain.invoke([
            ("system", SYSTEM_PROMPT),
            ("human", "Return JSON. Input:\n" + json.dumps(payload, ensure_ascii=False)),
        ])
        if isinstance(result, ReadablePlan):
            return result
        return ReadablePlan.model_validate(result)
    if hasattr(llm, "get_plan"):
        result = llm.get_plan(payload)
        return result if isinstance(result, ReadablePlan) else ReadablePlan.model_validate(result)
    raise TypeError("llm must be OllamaHTTP, a LangChain chat model, or None")


# ---------------------------------------------------------------------------
# Safe alias selection, original-span renderer, and AST equivalence validator
# ---------------------------------------------------------------------------

RESERVED = {
    "true", "false", "nan", "null", "none", "and", "or", "not", "if", "else",
    "alpha", "inf", "infinity",
}
ALIAS_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def original_identifiers(source: str) -> set[str]:
    return {t.text for t in tokenize(source) if t.typ == "IDENT"}


def choices_are_valid(choices: list[AliasChoice], root: Node,
                      permitted: set[str], source: str, max_aliases: int) -> None:
    if len(choices) > max_aliases:
        raise ValueError(f"Too many aliases: {len(choices)} > {max_aliases}")
    all_nodes = {n.node_id: n for n in walk(root)}
    used_names = original_identifiers(source) | RESERVED
    ids: set[str] = set()
    for a in choices:
        if a.node_id in ids or a.node_id not in permitted or a.node_id not in all_nodes:
            raise ValueError(f"Unknown or repeated candidate node id: {a.node_id}")
        ids.add(a.node_id)
        if not ALIAS_RE.fullmatch(a.name) or a.name in used_names:
            raise ValueError(f"Invalid/colliding alias: {a.name!r}")
        used_names.add(a.name)


def render_node(source: str, node: Node, selected: dict[str, str],
                replace_self: bool = True) -> str:
    if replace_self and node.node_id in selected:
        return selected[node.node_id]
    cursor = node.start
    pieces = []
    for child in sorted(node.children, key=lambda n: n.start):
        if child.start < cursor or child.end > node.end:
            raise AssertionError("Parser generated inconsistent source spans")
        pieces.append(source[cursor:child.start])
        pieces.append(render_node(source, child, selected, True))
        cursor = child.end
    pieces.append(source[cursor:node.end])
    return "".join(pieces)


def postorder(root: Node):
    for child in root.children:
        yield from postorder(child)
    yield root


def compile_aliases(source: str, root: Node, choices: list[AliasChoice]) -> tuple[list[Assignment], str]:
    selected = {choice.node_id: choice.name for choice in choices}
    out = []
    for n in postorder(root):
        if n.node_id in selected:
            out.append(Assignment(
                name=selected[n.node_id],
                expression=render_node(source, n, selected, replace_self=False),
            ))
    final_alpha = render_node(source, root, selected, replace_self=False)
    return out, final_alpha


def referenced_alias_names(ast: Node, all_names: set[str]) -> set[str]:
    return {n.label for n in walk(ast) if n.kind == "atom" and n.label in all_names}


def verify_expansion(original: Node, assignments: list[Assignment], alpha: str) -> None:
    """Validate all assignment dependencies, usage, and lexeme-preserving AST."""
    alias_map: dict[str, Node] = {}
    all_names = {a.name for a in assignments}
    parsed_assignments: list[tuple[str, Node]] = []
    for a in assignments:
        rhs = FastExprParser(a.expression).parse()
        dependencies = referenced_alias_names(rhs, all_names)
        if a.name in dependencies:
            raise ValueError(f"Self-reference in alias {a.name}")
        forward = dependencies - set(alias_map)
        if forward:
            raise ValueError(f"Forward alias references in {a.name}: {sorted(forward)}")
        alias_map[a.name] = rhs
        parsed_assignments.append((a.name, rhs))

    alpha_ast = FastExprParser(alpha).parse()
    used = referenced_alias_names(alpha_ast, all_names)
    for _, rhs in parsed_assignments:
        used |= referenced_alias_names(rhs, all_names)
    unused = all_names - used
    if unused:
        raise ValueError(f"Unused assignments: {sorted(unused)}")

    orig_sig = node_signature(original)
    new_sig = node_signature(alpha_ast, alias_map)
    if orig_sig != new_sig:
        raise ValueError("Expanded AST is not identical to original AST")


def deterministic_choices(root: Node, candidates: list[dict], source: str,
                          max_aliases: int = 6) -> list[AliasChoice]:
    """Readable structural fallback. Assign names in topological/source order."""
    priorities = {
        "ts_regression": 0, "if_else": 0, "signed_power": 0,
        "ts_covariance": 0, "ts_corr": 0, "vector_neut": 0,
        "max": 0, "min": 0, "multiply": 0, "subtract": 0,
        "group_rank": 1, "ts_av_diff": 1, "normalize": 1,
        "ts_arg_min": 2, "ts_arg_max": 2, "vec_range": 2,
        "rank": 4,
    }
    eligible = [c for c in candidates if c["kind"] == "call" and c["ast_size"] >= 5]
    if not eligible:
        return []
    eligible.sort(key=lambda c: (
        priorities.get(c["operator"], 3), abs(c["depth"] - 3),
        -min(c["ast_size"], 40), c["node_id"]
    ))
    chosen_ids = {c["node_id"] for c in eligible[:max_aliases]}
    chosen = [n for n in postorder(root) if n.node_id in chosen_ids]
    occupied = original_identifiers(source) | RESERVED
    results: list[AliasChoice] = []
    prefix_counts: dict[str, int] = {}
    for n in chosen:
        op = operator_name(n)
        if op == "ts_regression":
            prefix = "regression_signal"
        elif op == "ts_covariance":
            prefix = "covariance_signal"
        elif op == "ts_corr":
            prefix = "correlation_signal"
        elif op in ("max", "min"):
            prefix = "reference_signal"
        elif op == "group_rank":
            prefix = "grouped_signal"
        elif op == "normalize":
            prefix = "normalized_signal"
        elif op == "ts_av_diff":
            prefix = "deviation_signal"
        elif op in ("signed_power", "multiply", "subtract", "add"):
            prefix = "combined_signal"
        elif op == "if_else":
            prefix = "conditional_signal"
        elif op == "vector_neut":
            prefix = "neutralized_signal"
        else:
            prefix = "signal_component"
        prefix_counts[prefix] = prefix_counts.get(prefix, 0) + 1
        name = f"{prefix}_{prefix_counts[prefix]}"
        while name in occupied:
            prefix_counts[prefix] += 1
            name = f"{prefix}_{prefix_counts[prefix]}"
        occupied.add(name)
        results.append(AliasChoice(node_id=n.node_id, name=name))
    return results


def sanitize_comment(text: str | None, default: str) -> str:
    raw = default if text is None else str(text).strip()
    # Block-comment terminators must never escape into executable FASTEXPR.
    raw = raw.replace("*/", "* /").replace("\x00", "")
    return raw if raw else default


def format_output(readable: ReadableAlpha) -> str:
    header = "\n".join([
        "/*",
        f"HYPOTHESIS [{readable.hypothesis_status}]: {sanitize_comment(readable.hypothesis, 'Not established')}",
        f"IMPLEMENTATION: {sanitize_comment(readable.implementation, 'See the expression below')}",
        f"HINT TO TEST: {sanitize_comment(readable.hint, 'No specific test established')}",
        "*/",
    ])
    statements = [f"{a.name} = {a.expression};" for a in readable.assignments]
    return "\n".join([header, *statements, readable.alpha])


def explain_result(
    llm: Any,
    expression: str,
    profile: dict | None = None,
    operators: Any = None,
    *,
    max_candidates: int = 60,
    max_aliases: int = 8,
    fallback_on_error: bool = True,
) -> ReadableAlpha:
    """Core safe rewrite. llm=None selects deterministic fallback aliases."""
    root = FastExprParser(expression).parse()
    candidates = candidate_nodes(root, expression, max_candidates)
    permitted = {r["node_id"] for r in candidates}
    plan: ReadablePlan | None = None

    if llm is not None:
        try:
            payload = model_payload(expression, profile, operators, root, candidates)
            plan = get_plan_from_llm(llm, payload)
            choices_are_valid(plan.aliases, root, permitted, expression, max_aliases)
        except Exception as exc:
            if not fallback_on_error:
                raise
            print(f"Warning: Ollama output rejected ({exc}); using deterministic aliases.", file=sys.stderr)
            plan = None

    if plan is None:
        choices = deterministic_choices(root, candidates, expression, min(max_aliases, 6))
        plan = ReadablePlan(
            aliases=choices,
            implementation=(
                "The original FASTEXPR is split into named intermediate computations. "
                "All computations and their numeric parameters remain unchanged."
            ),
            hypothesis=None,
            hypothesis_status="not_established",
            hint=None,
        )

    # A random/generated alpha must NOT become 'supported' because the LLM says so.
    if plan.hypothesis_status == "supported":
        plan.hypothesis_status = "tentative" if plan.hypothesis else "not_established"
    if plan.hypothesis_status == "not_established":
        plan.hypothesis = None

    assignments, alpha = compile_aliases(expression, root, plan.aliases)
    # No rewrite gets emitted unless expansion is structurally and lexically exact.
    verify_expansion(root, assignments, alpha)
    return ReadableAlpha(
        hypothesis=sanitize_comment(plan.hypothesis, "Not established; do not infer predictive power from code alone."),
        implementation=sanitize_comment(plan.implementation, "Describes original computation only."),
        hint=sanitize_comment(plan.hint, "Test base signal and component ablations under identical settings."),
        assignments=assignments,
        alpha=alpha,
        hypothesis_status=plan.hypothesis_status,
        verified=True,
    )


def explain_expression(llm: Any, expression: str, profile: dict | None = None,
                       operators: Any = None) -> str:
    """Drop-in replacement for the old explain_expression signature."""
    return format_output(explain_result(llm, expression, profile, operators))


# ---------------------------------------------------------------------------
# Self-tests: nested, repeated and non-repeated subexpressions; literals; refs
# ---------------------------------------------------------------------------

SECOND_USER_EXPRESSION = (
    "group_zscore(ts_regression(signed_power(rank(normalize(vec_range("
    "actual_cashflowfinancing_value_annual12), useStd=false, limit=0.5020)), "
    "rank(debt_to_equity_ratio_metric_3)), max(rank(volume_trend_money_flow_interaction_2), "
    "rank(log(ts_arg_min(mdl264_scstkc_class, 97))), "
    "rank(ts_av_diff(group_rank(iv_dividends_projection_fy6, "
    "densify(sectoral_pca_grouping_method1_10clusters)), 120)), "
    "rank(sign(reverse(vec_count(min_estimate_fxadj_net2))))), 145, lag=3, rettype=4), "
    "sectoral_pca_grouping_method1_10clusters)"
)


def self_test() -> None:
    samples = [
        "rank(x)",
        "group_zscore(ts_regression(signed_power(rank(vec_range(x)), rank(y)), "
        "max(rank(a), rank(b)), 145, lag=3, rettype=4), group)",
        "subtract(ts_mean(x,22), if_else(1.5 * ts_rank(y, 119) > "
        "1.1 * ts_rank(z, 220), ts_rank(y, 119), ts_rank(z, 220)), filter=true)",
        'bucket(rank(x), range="0, 1, 0.1")',
        "if_else(x != 0 ? 1 : 0, rank(y), -ts_delta(z,5))",
        "group_rank(ts_mean(x, 20), densify(g)) + rank(q)",
        "(x + y) * signed_power(rank(z), 0.5)",
        "ts_regression(x,y, 25,lag=0,rettype=2)",
        SECOND_USER_EXPRESSION,
    ]
    for expr in samples:
        rewritten = explain_result(None, expr, {}, [])
        assert rewritten.verified
        assert rewritten.alpha
        assert not rewritten.alpha.strip().endswith(";")
        verify_expansion(FastExprParser(expr).parse(), rewritten.assignments, rewritten.alpha)

    # Explicitly test nested aliases chosen by IDs, not just automatic fallback.
    sample = "ts_regression(signed_power(rank(vec_range(x)),rank(y)),max(rank(a),rank(b)),145,lag=3)"
    root = FastExprParser(sample).parse()
    candidates = candidate_nodes(root, sample)
    lookup = {c["operator"]: c["node_id"] for c in candidates}
    cs = [AliasChoice(node_id=lookup["signed_power"], name="base_signal"),
          AliasChoice(node_id=lookup["max"], name="reference_signal")]
    choices_are_valid(cs, root, {c["node_id"] for c in candidates}, sample, 8)
    assignments, final = compile_aliases(sample, root, cs)
    verify_expansion(root, assignments, final)
    assert "base_signal" in final and "reference_signal" in final

    # A quoted string containing spaces must preserve the exact original bytes.
    str_expr = 'bucket(rank(x), range="0, 1, 0.1")'
    bad_string = 'bucket(rank(x), range="0,1,0.1")'
    assert node_signature(FastExprParser(str_expr).parse()) != node_signature(
        FastExprParser(bad_string).parse()
    )

    # Deliberately reject unused assignments, forward references, and mutations.
    orig = FastExprParser("rank(x)").parse()
    for aa, aalpha in [
        ([Assignment(name="unused", expression="rank(x)")], "rank(x)"),
        ([Assignment(name="later", expression="rank(x)"),
          Assignment(name="early", expression="later")], "rank(x)"),
        ([], "rank(y)"),
    ]:
        try:
            verify_expansion(orig, aa, aalpha)
        except ValueError:
            pass
        else:
            raise AssertionError("Validator accepted invalid rewrite")
    for bad in ["rank(x); rank(y)", "rank(x) /* comment */", "rank(x", 'f(x,"unterminated)']:
        try:
            FastExprParser(bad).parse()
        except ParseError:
            pass
        else:
            raise AssertionError(f"Expected parse failure: {bad}")
    print(f"PASS: {len(samples)} expression cases + adversarial validation cases")


def read_operators(path: Path | None) -> list[dict]:
    if path is None:
        return []
    if path.suffix.lower() == ".json":
        obj = json.loads(path.read_text(encoding="utf-8"))
        return _operator_rows(obj)
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Safe FASTEXPR readability rewrite with local Ollama")
    origin = p.add_mutually_exclusive_group()
    origin.add_argument("--expression", type=str, help="Single FASTEXPR expression")
    origin.add_argument("--file", type=Path, help="UTF-8 file containing one expression")
    p.add_argument("--profile", type=Path, help="Optional profile.json with data.fields, data.group, tree")
    p.add_argument("--operators", type=Path, help="Optional operators.csv/json with name/description")
    p.add_argument("--model", default="qwen2.5-coder:7b", help="Name of installed Ollama model")
    p.add_argument("--ollama-url", default="http://127.0.0.1:11434", help="Ollama server URL")
    p.add_argument("--timeout", type=int, default=180)
    p.add_argument("--no-llm", action="store_true", help="Deterministic aliases; no Ollama needed")
    p.add_argument("--strict-ollama", action="store_true", help="Fail on invalid Ollama output")
    p.add_argument("--format", choices=("fastexpr", "json"), default="fastexpr")
    p.add_argument("--output", type=Path, help="Output filename; otherwise print to stdout")
    p.add_argument("--self-test", action="store_true", help="Run built-in regression tests")
    args = p.parse_args(argv)
    if args.self_test:
        self_test()
        return 0
    if args.expression is None and args.file is None:
        p.error("Provide --expression or --file, or use --self-test")
    source = args.expression if args.expression is not None else args.file.read_text(encoding="utf-8-sig").strip()
    profile = json.loads(args.profile.read_text(encoding="utf-8")) if args.profile else {}
    operators = read_operators(args.operators)
    llm = None if args.no_llm else OllamaHTTP(args.model, args.ollama_url, args.timeout)
    try:
        readable = explain_result(
            llm, source, profile, operators,
            fallback_on_error=not args.strict_ollama,
        )
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    output = (format_output(readable) if args.format == "fastexpr" else
              readable.model_dump_json(indent=2))
    if args.output:
        args.output.write_text(output + "\n", encoding="utf-8")
        print(f"Wrote {args.output} (AST verified={readable.verified})", file=sys.stderr)
    else:
        print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
