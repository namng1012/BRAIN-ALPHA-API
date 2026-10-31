"""FASTEXPR readability machinery: parse, choose nodes, name, verify.

The approach is the one of LLM_example/readable_alpha_agent_v2.py, kept here
because it is production code rather than an example script. The rules it
follows:

- The model never writes or edits executable FASTEXPR. Python parses the
  expression into an AST, chooses which subexpressions get a name, and the
  model may only propose a different name for a node Python already selected.
- Equivalence is checked on the AST, not on lexemes, and the check fails
  closed: an unparsable expression raises rather than being repaired.
- The description of what the expression computes is built from the AST and
  the catalog metadata, so it cannot hallucinate what a vendor field means.

The output is pretty-printed with indentation. Pretty-printing preserves every
non-whitespace token and the AST, so it changes how the alpha reads, not what
it computes.
"""

from __future__ import annotations

import json
import re
import textwrap
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ParseError(ValueError):
    """The expression is not a subset of the syntax this parser accepts.

    Raised instead of repairing the input: a rewritten alpha that is not the
    original expression must never reach the platform.
    """


class AliasChoice(BaseModel):
    """One named node: the id of a subexpression and the name it gets."""

    model_config = ConfigDict(extra="forbid")
    node_id: str
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")


class Assignment(BaseModel):
    """One line of the readable alpha: a name and the text it stands for."""

    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    expression: str


class ReadableAlpha(BaseModel):
    """The readable alpha: the comment, the named subexpressions, the alpha.

    `verified` says the expanded alpha has the same AST as the original.
    `readability_verified` says the rewrite actually made the expression
    shallower or easier to read, which is a separate claim from equivalence.
    `original_depth` and `refactored_depth` are the nesting depths of the
    calls, before and after the rewrite.
    """

    hypothesis: str
    implementation: str
    hint: str
    assignments: list[Assignment]
    alpha: str
    hypothesis_status: str = "tentative"
    verified: bool = False
    readability_verified: bool = False
    original_depth: int = 0
    refactored_depth: int = 0
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Lexer: original text spans and exact quoted strings and numbers
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Token:
    """One lexeme, with the span of source text it came from.

    The spans are what let the renderer rebuild an expression from the
    original bytes instead of from a re-printed approximation of it.
    """

    typ: str
    text: str
    start: int
    end: int


TOKEN_RE = re.compile(
    r'''(?P<WS>\s+)
       |(?P<STRING>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
       |(?P<NUMBER>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)
       |(?P<IDENT>[A-Za-z_][A-Za-z_0-9]*)
       |(?P<OP>\*\*|<=|>=|==|!=|&&|\|\||[()+\-*/%<>=!~?:,.\[\]])
       |(?P<BAD>.)''',
    re.VERBOSE | re.DOTALL,
)


def tokenize(source: str) -> list[Token]:
    """Split `source` into lexemes, each keeping its exact original spelling.

    Whitespace is dropped, every other token keeps its span. A character that
    belongs to no token class raises ParseError rather than being skipped.
    """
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
    """One node of the parsed expression.

    `kind` is the syntactic role: atom, call, kwarg, group, unary, binary,
    ternary, attr or index. `label` holds the operator name or the literal
    text. `start` and `end` are the span in the source. `node_id` is the
    stable handle the model names a node by, and `depth` is its distance from
    the root.
    """

    kind: str
    start: int
    end: int
    label: str = ""
    children: list[Node] = field(default_factory=list)
    node_id: str = ""
    depth: int = 0


# Binding powers used solely for parsing and equivalence validation. An
# unrecognized syntax fails the parse rather than guessing its meaning.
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
    """Conservative Pratt parser for an expression (not a FASTEXPR interpreter).

    It parses the subset of FASTEXPR that a generated alpha can contain:
    function calls with positional and keyword arguments, numbers, strings,
    identifiers, parentheses, unary and binary operators, the ternary
    operator, attribute access and indexing. It does not know what any
    operator means; it only recovers the structure and the exact text.

    Every construct it does not recognize raises ParseError. Guessing would
    risk reading an expression as something other than what it says.
    """

    def __init__(self, source: str):
        self.source = source
        self.tokens = tokenize(source)
        self.i = 0

    def peek(self, n: int = 0) -> Token:
        """The token `n` positions ahead, without consuming it."""
        idx = min(self.i + n, len(self.tokens) - 1)
        return self.tokens[idx]

    def take(self, text: str | None = None) -> Token:
        """Consume the next token, optionally asserting its text."""
        t = self.peek()
        if text is not None and t.text != text:
            raise ParseError(f"Expected {text!r} at offset {t.start}, got {t.text!r}")
        if t.typ == "EOF":
            raise ParseError(f"Unexpected end of expression at offset {t.start}")
        self.i += 1
        return t

    def parse(self) -> Node:
        """The root node of the expression, with every node numbered."""
        if self.peek().typ == "EOF":
            raise ParseError("Empty expression")
        root = self.expr(0)
        if self.peek().typ != "EOF":
            t = self.peek()
            raise ParseError(f"Unexpected token {t.text!r} at offset {t.start}")
        number_nodes(root)
        return root

    def expr(self, min_bp: int) -> Node:
        """Parse one operand and then the operators that bind to it.

        `min_bp` is the lowest binding power this call may consume, which is
        what stops `a + b * c` from grouping as `(a + b) * c`.
        """
        t = self.take()
        if t.text in PREFIX_OPS and t.typ != "STRING":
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
    """Give every node an id and a depth, in pre-order from the root.

    The id is what the model refers to when it names a node, so it has to be
    stable for one expression and unique across it.
    """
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
    """Every node, root first."""
    yield root
    for child in root.children:
        yield from walk(child)


def postorder(root: Node):
    """Every node, children before their parent.

    This is the order an assignment file needs: a name may only use names
    that were defined above it.
    """
    for child in root.children:
        yield from postorder(child)
    yield root


def node_size(node: Node) -> int:
    """The number of nodes in the subtree, including the node itself."""
    return 1 + sum(node_size(child) for child in node.children)


def operator_name(node: Node) -> str:
    """The operator a node applies: a call's callee, or the operator itself."""
    if node.kind == "call":
        callee = node.children[0]
        if callee.kind == "atom":
            return callee.label
    return node.label if node.kind in ("binary", "unary") else node.kind


def node_signature(node: Node, aliases: dict[str, Node] | None = None,
                   active: frozenset[str] = frozenset()) -> tuple:
    """Structural equality including the exact lexical spelling of every leaf token."""
    if node.kind == "atom" and aliases and node.label in aliases:
        if node.label in active:
            raise ValueError(f"Recursive alias: {node.label}")
        return node_signature(aliases[node.label], aliases, active | {node.label})
    return (
        node.kind,
        node.label,
        tuple(node_signature(child, aliases, active) for child in node.children),
    )


# ---------------------------------------------------------------------------
# Node candidates and the deterministic selection of the nodes to name
# ---------------------------------------------------------------------------

RESERVED = {
    "true", "false", "nan", "null", "none", "and", "or", "not", "if", "else",
    "alpha", "inf", "infinity",
}
ALIAS_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def original_identifiers(source: str) -> set[str]:
    """Every identifier in the expression: field ids, operators and keywords."""
    return {t.text for t in tokenize(source) if t.typ == "IDENT"}


def candidate_nodes(root: Node, source: str, max_candidates: int = 60) -> list[dict]:
    """The subexpressions that could be given a name.

    A candidate must be a call, a binary operator or a ternary, and must span
    at least three nodes, so that naming it says something a reader did not
    already see. The root is excluded: naming the whole expression says
    nothing about it.
    """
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


def max_call_depth(node: Node) -> int:
    """Maximum nested call depth, regardless of the original formatting.

    This is the measure of how hard the expression is to read: the number of
    parentheses a reader has to hold in mind at once.
    """
    increment = 1 if node.kind == "call" else 0
    return increment + max((max_call_depth(c) for c in node.children), default=0)


def desired_alias_count(source: str, root: Node, eligible_count: int, limit: int) -> int:
    """How many names a readable alpha of this size should carry.

    A readability requirement, not an alpha-optimization heuristic: a short
    expression needs no names, a long and deeply nested one needs several. The
    thresholds are tuned on the length of the rendered text and the depth of
    the calls.
    """
    if eligible_count <= 0 or limit <= 0:
        return 0
    depth = max_call_depth(root)
    if len(source) < 110 and depth <= 3:
        return 0
    if len(source) >= 190 or depth >= 5:
        desired = max(4, (len(source) + 39) // 48)
    elif len(source) >= 110 or depth >= 4:
        desired = 2
    else:
        desired = 0
    return min(limit, eligible_count, desired)


def deterministic_choices(root: Node, candidates: list[dict], source: str,
                          max_aliases: int = 10,
                          extra_forbidden: set[str] | None = None) -> list[AliasChoice]:
    """Always select helpful calls in a complex expression, even with no LLM.

    The selection is intentionally structural. It is not a search for better
    alpha performance, and it never changes operators or parameter values.

    A call scores on three things: whether it is one of the operators that
    carry the signal, how much text it covers, and how deep it sits. A rank
    of a plain field scores negative, because naming it says nothing.
    """
    all_nodes = {n.node_id: n for n in walk(root)}
    eligible = [c for c in candidates if c["kind"] == "call"]
    desired = desired_alias_count(source, root, len(eligible), max_aliases)
    if not desired:
        return []

    key_ops = {
        "ts_regression", "ts_covariance", "ts_corr", "signed_power", "if_else",
        "multiply", "subtract", "add", "max", "min", "group_rank",
        "group_zscore", "vector_neut", "kth_element", "normalize",
        "ts_av_diff", "vec_range", "vec_avg", "vec_sum", "vec_count",
        "ts_arg_min", "ts_arg_max", "ts_rank", "ts_mean", "ts_product",
    }

    def score(c: dict) -> tuple:
        n = all_nodes[c["node_id"]]
        size = len(source[n.start:n.end])
        op = c["operator"]
        special = 25 if op in key_ops else 0
        if op == "rank":
            # A rank of another call is occasionally useful, a rank of a field is not.
            special = 8 if any(ch.kind == "call" for ch in n.children[1:]) else -20
        if op in ("vec_min", "vec_max", "reverse", "sign"):
            special += 8
        # Prefer non-trivial input transformations and balanced extraction points.
        return (special + min(35, size // 7) + min(12, n.depth * 2),
                min(size, 500), -n.start)

    sorted_c = sorted(eligible, key=score, reverse=True)
    chosen_ids: list[str] = []
    for c in sorted_c:
        if len(chosen_ids) >= desired:
            break
        chosen_ids.append(c["node_id"])
    # The chosen ids are turned back into nodes and emitted in postorder, so
    # an assignment never refers to a name that is defined below it.

    nodes_in_order = [n for n in postorder(root) if n.node_id in set(chosen_ids)]
    reserved = original_identifiers(source) | RESERVED | (extra_forbidden or set())
    names: list[AliasChoice] = []
    used: dict[str, int] = {}
    op_stem = {
        "ts_regression": "regression_component", "ts_covariance": "covariance_component",
        "ts_corr": "correlation_component", "kth_element": "selected_history",
        "vec_min": "vector_minimum", "vec_max": "vector_maximum",
        "vec_avg": "vector_average", "vec_range": "vector_range",
        "vec_sum": "vector_sum", "vec_count": "vector_count",
        "group_rank": "grouped_rank", "group_zscore": "grouped_zscore",
        "normalize": "normalized_value", "rank": "ranked_value",
        "multiply": "interaction_component", "signed_power": "power_component",
        "max": "maximum_component", "min": "minimum_component",
        "ts_av_diff": "historical_deviation", "ts_rank": "historical_rank",
        "if_else": "conditional_component", "vector_neut": "neutralized_component",
        "ts_mean": "moving_average", "ts_product": "rolling_product",
        "subtract": "difference_component", "add": "sum_component",
    }
    for n in nodes_in_order:
        op = operator_name(n)
        base = op_stem.get(op, "intermediate_component")
        used[base] = used.get(base, 0) + 1
        name = f"{base}_{used[base]}"
        # The stem may already be taken by an identifier of the expression or
        # by an earlier name, so the counter moves on until the name is free.
        while name in reserved:
            used[base] += 1
            name = f"{base}_{used[base]}"
        reserved.add(name)
        names.append(AliasChoice(node_id=n.node_id, name=name))
    return names


def merge_model_names(required: list[AliasChoice], model_aliases: list[AliasChoice],
                      source: str, all_operator_names: set[str]) -> tuple[list[AliasChoice], list[str]]:
    """Python picks the nodes. The model can rename them, never remove them.

    A proposed name is dropped when it collides with an identifier of the
    expression or with an operator name, since a name that shadows one of
    them would read as if it were that operator. The deterministic name is
    kept in that case, and the substitution is reported in the notes.
    """
    by_id = {a.node_id: a.name for a in model_aliases}
    occupied = original_identifiers(source) | RESERVED | set(all_operator_names)
    output: list[AliasChoice] = []
    notes: list[str] = []
    for chosen in required:
        proposal = by_id.get(chosen.node_id, chosen.name)
        if not ALIAS_RE.fullmatch(proposal) or proposal in occupied:
            notes.append(f"Replaced unsafe LLM alias {proposal!r} at {chosen.node_id}")
            proposal = chosen.name
        if proposal in occupied:
            base, i = "intermediate_value", 1
            while f"{base}_{i}" in occupied:
                i += 1
            proposal = f"{base}_{i}"
        occupied.add(proposal)
        output.append(AliasChoice(node_id=chosen.node_id, name=proposal))
    return output, notes


# ---------------------------------------------------------------------------
# Rendering and verification
# ---------------------------------------------------------------------------

def render_node(source: str, node: Node, selected: dict[str, str],
                replace_self: bool = True) -> str:
    """The source text of `node`, with the selected nodes replaced by names.

    The text is copied from the original source between the node spans, so the
    result is the original expression byte for byte except where a name was
    substituted. `replace_self` is False when rendering the node that the name
    stands for, so the node keeps its own body.
    """
    if replace_self and node.node_id in selected:
        return selected[node.node_id]
    cursor = node.start
    pieces = []
    for child in sorted(node.children, key=lambda n: n.start):
        if child.start < cursor or child.end > node.end:
            raise AssertionError("Parser generated inconsistent source spans")
        # The text between two children is copied verbatim, so punctuation and
        # spacing survive exactly as they were written.
        pieces.append(source[cursor:child.start])
        pieces.append(render_node(source, child, selected, True))
        cursor = child.end
    pieces.append(source[cursor:node.end])
    return "".join(pieces)


def compile_aliases(source: str, root: Node, choices: list[AliasChoice]) -> tuple[list[Assignment], str]:
    """The assignment list and the final alpha for the chosen names.

    An assignment holds the text of the node it names, with the names of the
    nodes below it already substituted. The final alpha is the whole
    expression with every chosen node replaced by its name.
    """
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
    """The names from `all_names` that appear in `ast`."""
    return {n.label for n in walk(ast) if n.kind == "atom" and n.label in all_names}


def verify_expansion(original: Node, assignments: list[Assignment], alpha: str) -> None:
    """Validate all assignment dependencies, usage, and lexeme-preserving AST.

    Four things are checked, and each of them would break the alpha if it
    slipped through:

    - no assignment refers to itself;
    - no assignment refers to a name defined later, which the platform would
      read as an unknown field;
    - every name is used somewhere, since an unused assignment is dead code
      in the submission;
    - the alpha, with its assignments expanded, has the same AST as the
      original expression. This is the check that matters: it says the alpha
      computes the same thing.
    """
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


def pretty_expression(source: str, line_width: int = 86, indent_step: int = 4) -> str:
    """Render a parsed expression with indentation, preserving EVERY non-WS token.

    A call is written on one line when it fits the width, and split one
    argument per line when it does not. The result is checked before it is
    returned: the non-whitespace tokens must be identical to the original's,
    and the AST must be unchanged. Only the layout may differ.
    """
    root = FastExprParser(source).parse()

    def fmt(n: Node, indent: int) -> str:
        kind = n.kind
        if kind == "atom":
            return source[n.start:n.end]
        if kind == "kwarg":
            return f"{n.label}={fmt(n.children[0], indent)}"
        if kind == "group":
            return "(" + fmt(n.children[0], indent) + ")"
        if kind == "unary":
            glue = " " if n.label == "not" else ""
            return n.label + glue + fmt(n.children[0], indent)
        if kind == "binary":
            return f"{fmt(n.children[0], indent)} {n.label} {fmt(n.children[1], indent)}"
        if kind == "ternary":
            return (f"{fmt(n.children[0], indent)} ? {fmt(n.children[1], indent)} : "
                    f"{fmt(n.children[2], indent)}")
        if kind == "attr":
            return fmt(n.children[0], indent) + "." + n.label
        if kind == "index":
            return fmt(n.children[0], indent) + "[" + fmt(n.children[1], indent) + "]"
        if kind == "call":
            callee = fmt(n.children[0], indent)
            args = n.children[1:]
            compact_parts = [fmt(a, indent) for a in args]
            compact = f"{callee}({', '.join(compact_parts)})"
            has_nested = any(a.kind == "call" or any(c.kind == "call" for c in walk(a)) for a in args)
            # A nested call that is still long is split even when it fits, so
            # that one argument per line is what the reader sees.
            if ("\n" not in compact and indent + len(compact) <= line_width and
                    not (has_nested and len(compact) > 60)):
                return compact
            rendered = [fmt(a, indent + indent_step) for a in args]
            pad = " " * (indent + indent_step)
            block = ",\n".join(pad + text for text in rendered)
            return f"{callee}(\n{block}\n{' ' * indent})"
        raise ParseError(f"Cannot pretty-format unsupported node kind: {kind}")

    formatted = fmt(root, 0)
    original_tokens = [(x.typ, x.text) for x in tokenize(source) if x.typ != "EOF"]
    output_tokens = [(x.typ, x.text) for x in tokenize(formatted) if x.typ != "EOF"]
    if output_tokens != original_tokens:
        raise ValueError("Pretty-printer changed non-whitespace FASTEXPR tokens")
    if node_signature(FastExprParser(formatted).parse()) != node_signature(root):
        raise ValueError("Pretty-printer changed FASTEXPR AST")
    return formatted


# ---------------------------------------------------------------------------
# The payload the model reads, and the description built without the model
# ---------------------------------------------------------------------------

def operator_rows(operators: Any) -> list[dict]:
    """The operator table as a list of records, whatever shape it arrives in.

    The table is a pandas DataFrame in the project, but the function also
    accepts the plain list and dict forms so that the module can be used with
    a table read from somewhere else.
    """
    if operators is None:
        return []
    if hasattr(operators, "to_dict"):
        try:
            return operators.to_dict("records")
        except (TypeError, ValueError):
            pass
    if isinstance(operators, list):
        return [x for x in operators if isinstance(x, dict)]
    if isinstance(operators, dict):
        return [dict(name=k, description=v) for k, v in operators.items()]
    return []


def profile_fields(profile: Any) -> list[dict]:
    """The field records of a build profile, empty when there is no profile."""
    if not isinstance(profile, dict):
        return []
    data = profile.get("data", {})
    fields = data.get("fields", []) if isinstance(data, dict) else []
    return [r for r in fields if isinstance(r, dict)]


def profile_group(profile: Any) -> Any:
    """The GROUP field record of a build profile, None when there is none."""
    if not isinstance(profile, dict):
        return None
    data = profile.get("data", {})
    return data.get("group") if isinstance(data, dict) else None


def describe_arguments(node: Node, source: str, field_meta: dict[str, dict],
                      group_meta: Any) -> str:
    """One argument per line, as plain text.

    The model reads this as a description of the expression, not as a query.
    The same information as a JSON object makes the small model answer with a
    description of the JSON itself.
    """
    lines = []
    for argument in node.children[1:]:
        text = source[argument.start:argument.end]
        if argument.kind == "kwarg":
            # The keyword and its value are separated, so the value is printed
            # on its own without the "=" that the span carries.
            lines.append(f"{argument.label}={text.split('=', 1)[1]}")
            continue
        if argument.kind == "call" and argument.children[0].kind == "atom":
            name = operator_name(argument)
            lines.append(f"{name}(")
            lines.extend(
                "  " + line
                for line in describe_arguments(
                    argument, source, field_meta, group_meta
                ).splitlines()
            )
            lines.append(")")
            continue
        if argument.kind == "atom" and argument.label in field_meta:
            field = field_meta[argument.label]
            lines.append(
                f"{argument.label} — {field.get('field_description', '')} "
                f"[{field.get('datasetname', '')}]"
            )
            continue
        if (argument.kind == "atom" and group_meta is not None
                and argument.label == group_meta.get("fieldid")):
            lines.append(
                f"{argument.label} — {group_meta.get('field_description', '')} [group]"
            )
            continue
        lines.append(text)
    return "\n".join(lines)


def model_payload(source: str, profile: dict | None, operators: Any,
                  root: Node, candidates: list[dict],
                  field_meta: dict[str, dict] | None = None) -> dict:
    """Everything the model is shown about one expression.

    The payload carries the expression, the catalog metadata of the fields it
    reads, the description of the operators it uses, and the candidate nodes
    that may be named. `builder_tree_optional` is the tree the expression was
    built from: it explains why an operator appears where it does, but the
    parse is the authority on what the expression says.
    """
    used = sorted({operator_name(n) for n in walk(root) if n.kind == "call"})
    descriptions = []
    for row in operator_rows(operators):
        if str(row.get("name", "")) in used:
            descriptions.append({
                "name": str(row["name"]),
                "description": str(row.get("description", ""))[:800],
            })
    fields = []
    for f in profile_fields(profile):
        fields.append({
            "fieldid": f.get("fieldid", ""),
            "type": f.get("type", ""),
            "category": f.get("categoryname", ""),
            "subcategory": f.get("subcategoryname", ""),
            "dataset": f.get("datasetname", ""),
            "description": f.get("field_description", ""),
        })
    group = profile_group(profile)
    meta = field_meta if field_meta is not None else {
        f.get("fieldid", ""): f for f in profile_fields(profile)
    }
    # The candidate nodes are listed as plain text. The model reads this as a
    # description of the expression; the same list as a JSON array makes it
    # answer with a description of the JSON instead.
    node_lines = []
    all_nodes = {n.node_id: n for n in walk(root)}
    for candidate in candidates:
        node = all_nodes[candidate["node_id"]]
        node_lines.append(f"{candidate['node_id']}: {candidate['operator']}")
        if node.kind == "call":
            node_lines.append(describe_arguments(node, source, meta, group))
    payload = {
        "original_expression": source,
        "fields": fields,
        "group_field": group,
        "known_operator_definitions": descriptions,
        "operators_without_provided_definitions": sorted(
            set(used) - {x["name"] for x in descriptions}
        ),
        "candidate_AST_nodes": "\n".join(node_lines),
    }
    if isinstance(profile, dict) and "tree" in profile:
        # The external build tree is useful context, NOT the parsing authority.
        payload["builder_tree_optional"] = json.dumps(
            profile["tree"], ensure_ascii=False, default=str
        )[:7000]
    return payload


def factual_implementation(root: Node, source: str, profile: dict | None) -> str:
    """Deterministic explanation; the model cannot hallucinate field meanings.

    The text is built from the AST and the catalog metadata alone. It names
    each operator in the order the calls nest and quotes the field
    descriptions as the catalog supplied them, so it can only be wrong by
    being incomplete, never by inventing what a field measures.
    """
    uses = [n for n in postorder(root) if n.kind == "call"]
    operators = [operator_name(n) for n in uses]
    raw_fields = profile_fields(profile)
    used_names = original_identifiers(source)
    known = [(f.get("fieldid", ""), str(f.get("field_description", "")).strip())
             for f in raw_fields if f.get("fieldid") in used_names and f.get("field_description")]
    op_steps = []
    for n in uses:
        op = operator_name(n)
        # Only the literal parameters are quoted: a keyword argument, a
        # number, or a boolean. A field id is not a parameter, and printing it
        # here would repeat the metadata that follows.
        parameters = [
            source[a.start:a.end]
            for a in n.children[1:]
            if a.kind == "kwarg" or (
                a.kind == "atom"
                and not (a.label in used_names and a.label not in {"true", "false", "NaN"})
                and (re.fullmatch(r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", a.label)
                     or a.label in {"true", "false"})
            )
        ]
        op_steps.append(op + ("(" + ", ".join(parameters) + ")" if parameters else ""))
    if len(op_steps) > 16:
        mid = ", ".join(op_steps[:10]) + ", ... , " + ", ".join(op_steps[-5:])
    else:
        mid = ", ".join(op_steps)
    text = f"Computes {operator_name(root)}. Exact operation path (inner calls first): {mid}."
    if known:
        text += " Supplied field metadata: " + "; ".join(f"{i}: {d}" for i, d in known) + "."
    else:
        text += " Field economic meanings are not established without catalog metadata."
    return text


def format_output(readable: ReadableAlpha, *, include_comments: bool = True,
                  line_width: int = 86) -> str:
    """The final text: the comment, then the assignments, then the alpha.

    The comment is a C-style block, so the platform reads it as a comment.
    Each part is wrapped to the line width with a hanging indent, and the
    assignments are pretty-printed at a narrower width, because their own
    name eats into the space.
    """
    header = []
    if include_comments:
        sections = [
            f"HYPOTHESIS [{readable.hypothesis_status}]: {readable.hypothesis}",
            f"IMPLEMENTATION: {readable.implementation}",
        ]
        if readable.hint:
            sections.append(f"HINT TO TEST: {readable.hint}")
        header = ["/*"]
        for section in sections:
            header += textwrap.wrap(
                section, width=max(68, line_width),
                subsequent_indent="    ", break_long_words=False,
                break_on_hyphens=False,
            ) or [section]
        header.append("*/")
    statements = [
        # The assignment's own name takes up the left margin, so the
        # expression is wrapped at a narrower width.
        f"{a.name} = {pretty_expression(a.expression, line_width=max(40, line_width - len(a.name) - 3))};"
        for a in readable.assignments
    ]
    final = pretty_expression(readable.alpha, line_width=line_width)
    return "\n".join([*header, *statements, final])
