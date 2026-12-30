"""FASTEXPR readability machinery: parse, choose nodes, name, verify.

The approach is the one of Docs/LLM_example/readable_alpha_agent_v2.py, kept here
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

from . import lexer

_NUMBER_RE = re.compile(r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_SLOT_RE = re.compile(r"[A-Za-z_]\w*")
_SIG_RE = re.compile(r"\s*[A-Za-z_]\w*\s*\((.*)\)")
_SAFE_CUT_RE = re.compile(r"(?:[;.]|\))(?=\s|$)")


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


def tokenize(source: str) -> list[Token]:
    """Split `source` into lexemes, each keeping its exact original spelling.

    Whitespace is dropped, every other token keeps its span. A character that
    belongs to no token class raises ParseError rather than being skipped.
    """
    result: list[Token] = []
    append = result.append
    token = Token
    for m in lexer.TOKEN_RE.finditer(source):
        typ = m.lastgroup or "BAD"
        if typ == "WS":
            continue
        value = m.group()
        if typ == "BAD":
            raise ParseError(f"Unsupported character {value!r} at offset {m.start()}")
        append(token(typ, value, m.start(), m.end()))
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
        idx = self.i + n
        tokens = self.tokens
        return tokens[idx] if idx < len(tokens) else tokens[-1]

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
        if t.text in lexer.PREFIX_OPS and t.typ != "STRING":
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
            bp = lexer.INFIX_BP.get(t.text)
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
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.children))


def postorder(root: Node):
    """Every node, children before their parent.

    This is the order an assignment file needs: a name may only use names
    that were defined above it.
    """
    order = []
    stack = [root]
    while stack:
        node = stack.pop()
        order.append(node)
        stack.extend(node.children)
    yield from reversed(order)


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


# An operator whose value is not a pure function of its inputs must never be
# shared: two identical calls could return different values, and replacing the
# second by a name would freeze the first. The catalog (`cache/operators.csv`)
# lists no such operator today, and it carries no purity column, so the policy
# is an ALLOW-LIST: an operator is shared only when it is in the catalog and
# outside these families. A name the catalog does not list (an invented or a
# future operator) is not shared, because its semantics are unknown.
UNSHAREABLE_OPERATORS = ("random", "sample", "shuffle", "noise", "jitter", "stoch")

_KEY_OPS = {
    "ts_regression", "ts_covariance", "ts_corr", "signed_power", "if_else",
    "multiply", "subtract", "add", "max", "min", "group_rank",
    "group_zscore", "vector_neut", "kth_element", "normalize",
    "ts_av_diff", "vec_range", "vec_avg", "vec_sum", "vec_count",
    "ts_arg_min", "ts_arg_max", "ts_rank", "ts_mean", "ts_product",
}

_OP_STEM = {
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


def shareable(node: Node, known_operators: set[str] | None = None) -> bool:
    """True when `node` is a non-trivial, pure subexpression that may be named.

    Structural equality (the same AST signature, literal tokens included) is
    necessary but not sufficient for runtime sharing. Within one expression a
    shared subtree is evaluated on the same fields, the same grouping context
    and the same literal parameters, since the signature carries all three,
    so there is no evaluation-context difference to miss; what AST equality
    cannot establish is that the operator is a pure function of its operands.

    `known_operators` is the set of operator names the catalog lists. An
    operator outside it is treated as unshareable: its semantics are unknown,
    and unknown semantics do not default to safe sharing. When the set is
    None nothing is shared at all, which is the conservative reading of "no
    authoritative metadata".

    The purity check descends the whole subtree, not just its top: sharing
    `rank(random_uniform(close))` would share the unshareable call inside it.
    The root is excluded: naming the whole expression says nothing.
    """
    if node.kind not in ("call", "binary", "ternary") or node_size(node) < 3:
        return False
    for n in walk(node):
        if n.kind != "call":
            continue
        name = operator_name(n).lower()
        if any(marker in name for marker in UNSHAREABLE_OPERATORS):
            return False
        if known_operators is None or name not in known_operators:
            return False
    return True


def _subtree_maps(root: Node, known_operators: set[str] | None = None):
    """Per-subtree size, structural signature and shareable flag, one pass.

    One postorder pass replaces the per-node `node_size` recursion, the
    per-node subtree walk in `shareable`, and the recursive `node_signature`
    rebuilds, which together made every caller quadratic in the tree size.
    The values are exactly what those functions compute: the signature is
    `(kind, label, child signatures)` with no alias expansion, and the flag
    is `shareable(node, known_operators)` -- purity propagates from the
    children because `shareable` already descends the whole subtree.
    """
    info: dict[int, tuple[int, tuple, bool]] = {}
    for n in postorder(root):
        size = 1
        sig_parts = []
        pure = True
        for c in n.children:
            child_size, child_sig, child_pure = info[id(c)]
            size += child_size
            sig_parts.append(child_sig)
            pure = pure and child_pure
        if n.kind == "call" and pure:
            callee = n.children[0] if n.children else None
            name = (callee.label if callee is not None and callee.kind == "atom"
                    else n.kind).lower()
            pure = (not any(marker in name for marker in UNSHAREABLE_OPERATORS)
                    and known_operators is not None and name in known_operators)
        elif n.kind == "call":
            pure = False
        info[id(n)] = (size, (n.kind, n.label, tuple(sig_parts)), pure)
    sizes = {key: value[0] for key, value in info.items()}
    signatures = {key: value[1] for key, value in info.items()}
    kind_by_id = {id(n): n.kind for n in walk(root)}
    flags = {
        key: (pure and info[key][0] >= 3 and kind_by_id[key] in ("call", "binary", "ternary"))
        for key, (_, _, pure) in info.items()
    }
    return sizes, signatures, flags


def _subtree_sizes(root: Node) -> dict[int, int]:
    """Subtree node counts for every node, one postorder pass (sizes only)."""
    sizes: dict[int, int] = {}
    for n in postorder(root):
        sizes[id(n)] = 1 + sum(sizes[id(c)] for c in n.children)
    return sizes


def _repeated_signatures(root: Node, signatures: dict[int, tuple],
                         flags: dict[int, bool]) -> dict[tuple, list[Node]]:
    """`repeated_signatures` from precomputed maps: postorder, first wins."""
    occurrences: dict[tuple, list[Node]] = {}
    for n in postorder(root):
        if n is root or not flags[id(n)]:
            continue
        occurrences.setdefault(signatures[id(n)], []).append(n)
    return {sig: nodes for sig, nodes in occurrences.items() if len(nodes) > 1}


def repeated_signatures(root: Node, known_operators: set[str] | None = None) -> dict[tuple, list[Node]]:
    """Every shareable subtree computed more than once, by signature, in postorder.

    The first node of each list is the earliest occurrence in postorder, so it
    is the one an assignment can be defined from: everything it depends on is
    already defined above it.
    """
    _, signatures, flags = _subtree_maps(root, known_operators)
    return _repeated_signatures(root, signatures, flags)


def mandatory_dedup_nodes(root: Node, known_operators: set[str] | None = None) -> list[Node]:
    """One node per repeated signature, largest subtree first, children pruned.

    Deduplication is mandatory, so these are chosen whatever the length and
    depth thresholds say. Largest first means a parent is considered before
    the children it contains. Every occurrence of a chosen signature is then
    replaced by the name, so all of its descendants are covered by that one
    name: a child whose every occurrence lies inside an occurrence of an
    already chosen parent is skipped, since naming it would add a line
    without removing a second computation.
    """
    sizes, signatures, flags = _subtree_maps(root, known_operators)
    repeats = _repeated_signatures(root, signatures, flags)
    return _mandatory_dedup_nodes(repeats, sizes)


def _mandatory_dedup_nodes(repeats: dict[tuple, list[Node]],
                           sizes: dict[int, int]) -> list[Node]:
    """The largest-first, children-pruned selection over precomputed repeats."""
    chosen: list[Node] = []
    covered: set[str] = set()
    for _, nodes in sorted(repeats.items(), key=lambda item: -sizes[id(item[1][0])]):
        if all(n.node_id in covered for n in nodes):
            continue
        chosen.append(nodes[0])
        for n in nodes:
            covered |= {inner.node_id for inner in walk(n)}
    return chosen


# ---------------------------------------------------------------------------
# Node candidates and the deterministic selection of the nodes to name
# ---------------------------------------------------------------------------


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
    sizes = _subtree_sizes(root)
    candidates: list[dict] = []
    for n in walk(root):
        if n is root or n.kind not in ("call", "binary", "ternary"):
            continue
        size = sizes[id(n)]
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
    depths: dict[int, int] = {}
    for n in postorder(node):
        depths[id(n)] = (1 if n.kind == "call" else 0) + max(
            (depths[id(c)] for c in n.children), default=0
        )
    return depths[id(node)]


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
                          extra_forbidden: set[str] | None = None,
                          known_operators: set[str] | None = None) -> list[AliasChoice]:
    """Always select helpful calls in a complex expression, even with no LLM.

    Two selections, in this order:

    1. **Mandatory deduplication.** A shareable subtree computed more than once
       is named, whatever the expression's length or depth: its repeated
       occurrence is replaced by the name, so the computation is written once
       (`mandatory_dedup_nodes`). This has priority over the optional
       selection below, and over the length threshold of
       `desired_alias_count`, which would otherwise name nothing in a short
       but repetitive expression.
    2. **Optional readability names.** For a long or deeply nested expression,
       further calls are named by the score below, up to the count
       `desired_alias_count` asks for.

    `max_aliases` bounds the optional selection. When the mandatory names
    alone exceed it, they are all kept (deduplication is the requirement and
    the cap is a readability preference), and the caller reports the excess.

    `known_operators` is the set of operator names the catalog lists, and it
    decides what may be shared at all (`shareable`): both selections apply the
    same policy, so an unknown or non-deterministic operator is never named,
    directly or through an enclosing subtree.

    The selection is intentionally structural. It is not a search for better
    alpha performance, and it never changes operators or parameter values.
    A call scores on three things: whether it is one of the operators that
    carry the signal, how much text it covers, and how deep it sits. A rank
    of a plain field scores negative, because naming it says nothing.
    """
    all_nodes = {n.node_id: n for n in walk(root)}
    sizes, signatures, flags = _subtree_maps(root, known_operators)
    mandatory = _mandatory_dedup_nodes(
        _repeated_signatures(root, signatures, flags), sizes
    )
    mandatory_ids = [n.node_id for n in mandatory]
    eligible = [c for c in candidates if c["kind"] == "call"]
    desired = desired_alias_count(
        source, root, len(eligible), max(0, max_aliases - len(mandatory_ids))
    )

    def score(c: dict) -> tuple:
        n = all_nodes[c["node_id"]]
        size = len(source[n.start:n.end])
        op = c["operator"]
        special = 25 if op in _KEY_OPS else 0
        if op == "rank":
            # A rank of another call is occasionally useful, a rank of a field is not.
            special = 8 if any(ch.kind == "call" for ch in n.children[1:]) else -20
        if op in ("vec_min", "vec_max", "reverse", "sign"):
            special += 8
        # Prefer non-trivial input transformations and balanced extraction points.
        return (special + min(35, size // 7) + min(12, n.depth * 2),
                min(size, 500), -n.start)

    sorted_c = sorted(eligible, key=score, reverse=True)
    chosen_ids: list[str] = list(mandatory_ids)
    # A subtree that is structurally identical to one already chosen is the
    # same computation: it reuses that name instead of getting a second one.
    chosen_signatures = {
        signatures[id(all_nodes[node_id])] for node_id in mandatory_ids
    }
    for c in sorted_c:
        if len(chosen_ids) >= len(mandatory_ids) + desired:
            break
        node = all_nodes[c["node_id"]]
        if not flags[id(node)]:
            # A name on a subtree that may not be shared would suggest a reuse
            # the operator semantics do not allow.
            continue
        signature = signatures[id(node)]
        if signature in chosen_signatures:
            continue
        chosen_signatures.add(signature)
        chosen_ids.append(c["node_id"])
    # The chosen ids are turned back into nodes and emitted in postorder, so
    # an assignment never refers to a name that is defined below it.

    chosen_set = set(chosen_ids)
    nodes_in_order = [n for n in postorder(root) if n.node_id in chosen_set]
    reserved = original_identifiers(source) | lexer.RESERVED | (extra_forbidden or set())
    names: list[AliasChoice] = []
    used: dict[str, int] = {}
    for n in nodes_in_order:
        op = operator_name(n)
        base = _OP_STEM.get(op, "intermediate_component")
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
    occupied = original_identifiers(source) | lexer.RESERVED | set(all_operator_names)
    output: list[AliasChoice] = []
    notes: list[str] = []
    for chosen in required:
        proposal = by_id.get(chosen.node_id, chosen.name)
        if not lexer.ALIAS_RE.fullmatch(proposal) or proposal in occupied:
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
    for child in node.children:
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

    Structurally identical subtrees share ONE name: the first occurrence in
    postorder defines it, and EVERY later occurrence is replaced by that name
    instead of repeating the same computation. The replacement is by
    signature, not by node id: a choice names one occurrence, and all
    occurrences of the same signature are substituted in the assignment
    bodies and in the final alpha alike. Two different expressions are never
    merged, even when a reader could argue they are equivalent: the key is
    the exact AST signature, literal tokens included, so `ts_mean(x, 22)` and
    `ts_mean(x, 66)` stay two names. An assignment whose body is only another
    name (an alias chain) is dropped and remapped, so no line stands for
    nothing.
    """
    _, signatures, _ = _subtree_maps(root)
    by_node_id = {n.node_id: n for n in walk(root)}
    named_signatures = {
        signatures[id(by_node_id[choice.node_id])]: choice.name
        for choice in choices
        if choice.node_id in by_node_id
    }
    selected = {
        n.node_id: named_signatures[signatures[id(n)]]
        for n in walk(root)
        if signatures[id(n)] in named_signatures
    }
    by_signature: dict[tuple, str] = {}
    out = []
    for n in postorder(root):
        if n.node_id not in selected:
            continue
        signature = signatures[id(n)]
        if signature in by_signature:
            selected[n.node_id] = by_signature[signature]
            continue
        body = render_node(source, n, selected, replace_self=False)
        chain = _alias_chain(body, {a.name for a in out})
        if chain is not None:
            selected[n.node_id] = chain
            continue
        by_signature[signature] = selected[n.node_id]
        out.append(Assignment(name=selected[n.node_id], expression=body))
    final_alpha = render_node(source, root, selected, replace_self=False)
    return out, final_alpha


def _alias_chain(body: str, defined: set[str]) -> str | None:
    """The name `body` merely stands for, or None when it computes something."""
    text = body.strip()
    while text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    return text if text in defined else None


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


def repeated_computations(assignments: list[Assignment], alpha: str,
                          known_operators: set[str] | None = None) -> int:
    """Eligible computations written more than once in the emitted text.

    Counts, over each assignment body and the final expression as written,
    the shareable subtrees whose signature appears more than once. A name
    used twice is an atom, not a subtree, so a repeated reference is not
    counted. After expansion the repetitions come back by design; this is
    the check of the text actually emitted, and the non-duplication
    invariant is that it is zero.
    """
    counts: dict[tuple, int] = {}
    for text in [a.expression for a in assignments] + [alpha]:
        root = FastExprParser(text).parse()
        _, signatures, flags = _subtree_maps(root, known_operators)
        for n in walk(root):
            if flags[id(n)]:
                signature = signatures[id(n)]
                counts[signature] = counts.get(signature, 0) + 1
    return sum(count - 1 for count in counts.values() if count > 1)


def pretty_expression(source: str, line_width: int = 86, indent_step: int = 4) -> str:
    """Render a parsed expression with indentation, preserving EVERY non-WS token.

    A call is written on one line when it fits the width, and split one
    argument per line when it does not. The result is checked before it is
    returned: the non-whitespace tokens must be identical to the original's,
    and the AST must be unchanged. Only the layout may differ.
    """
    parser = FastExprParser(source)
    root = parser.parse()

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
            has_nested = any(
                c.kind == "call" for a in args for c in walk(a)
            )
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
    original_tokens = [(x.typ, x.text) for x in parser.tokens if x.typ != "EOF"]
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
    used_set = set(used)
    descriptions = []
    for row in operator_rows(operators):
        if str(row.get("name", "")) in used_set:
            descriptions.append({
                "name": str(row["name"]),
                "description": first_sentence(str(row.get("description", "")), 200),
            })
    profile_records = profile_fields(profile)
    fields = []
    for f in profile_records:
        fields.append({
            "fieldid": f.get("fieldid", ""),
            "type": f.get("type", ""),
            "dataset": f.get("datasetname", ""),
            "description": first_sentence(f.get("field_description", "")),
        })
    group = profile_group(profile)
    meta = field_meta if field_meta is not None else {
        f.get("fieldid", ""): f for f in profile_records
    }
    # The candidate nodes are listed as plain text. The model reads this as a
    # description of the expression; the same list as a JSON array makes it
    # answer with a description of the JSON instead. Two candidates are
    # skipped: one whose text is already listed (a rank of a rank, the same
    # sub-call twice), and one whose arguments are a subtree of another
    # candidate's (the parent already shows them indented). The model learns
    # nothing from the repeat and pays for it in tokens; a skipped node keeps
    # its deterministic name.
    entries = []
    all_nodes = {n.node_id: n for n in walk(root)}
    for candidate in candidates:
        node = all_nodes[candidate["node_id"]]
        arguments = (
            describe_arguments(node, source, meta, group) if node.kind == "call" else ""
        )
        entries.append((candidate["node_id"], candidate["operator"], arguments))
    # An entry is skipped when its argument text appears inside another
    # candidate's (a different node id): the same text twice, or a strict
    # substring of a longer text. That depends only on the argument texts,
    # so resolve it over the distinct texts instead of rescanning per entry.
    counts_by_text: dict[str, int] = {}
    for _, _, arguments in entries:
        if arguments:
            counts_by_text[arguments] = counts_by_text.get(arguments, 0) + 1
    texts = set(counts_by_text)
    redundant = {
        text for text in texts
        if counts_by_text[text] > 1
        or any(other != text and text in other for other in texts)
    }
    kept = []
    seen = set()
    for node_id, operator, arguments in entries:
        if arguments and arguments in redundant:
            continue
        block = f"{node_id}: {operator}" + (f"\n{arguments}" if arguments else "")
        if block in seen:
            continue
        seen.add(block)
        kept.append(block)
    node_lines = kept
    payload = {
        "original_expression": source,
        "fields": fields,
        "known_operator_definitions": descriptions,
        "operators_without_provided_definitions": sorted(
            set(used) - {x["name"] for x in descriptions}
        ),
        "candidate_AST_nodes": "\n".join(node_lines),
    }
    if group:
        payload["group_field"] = group
    if isinstance(profile, dict) and "tree" in profile:
        # The external build tree is useful context, NOT the parsing authority.
        payload["builder_tree_optional"] = json.dumps(
            profile["tree"], ensure_ascii=False, default=str
        )[:7000]
    return payload


def first_sentence(text: str, limit: int = 160) -> str:
    """The first sentence of `text`, at most `limit` characters, never cut mid-word.

    A catalog description is often several sentences long, and only the first
    one says what the field measures. The rest pads the comment without adding
    a fact, so it is dropped here rather than by a character cut later. A
    description with no sentence mark inside the limit keeps its last whole
    clause, ending in a period, instead of a dangling "...".
    """
    text = " ".join((text or "").split())
    if not text:
        return ""
    cut = len(text)
    for mark in (". ", "? ", "! "):
        found = text.find(mark)
        if 0 <= found < cut:
            cut = found + 1
    text = text[:cut].strip()
    if len(text) <= limit:
        return text
    window = text[:limit]
    space = window.rfind(" ")
    kept = (window[:space] if space > 0 else window).rstrip(",;: ")
    return kept + "." if not kept.endswith((".", "?", "!")) else kept


def safe_trim(text: str, limit: int) -> str:
    """`text` cut to at most `limit` characters, at a boundary a reader can follow.

    The cut lands after the last clause end (`;`, `.`, or a closing `)`) that
    sits before the limit and leaves the text balanced: as many `(` as `)`,
    an even number of quotes. A half word, a half sentence or an open
    parenthesis is never emitted, because that is what makes a comment look
    broken to whoever reads the submission.

    When no such boundary exists the text is returned whole. Overshooting a
    soft limit is better than shipping a fragment: the limit exists to keep
    the comment short, not to guarantee a length.
    """
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    window = text[:limit]
    cuts = sorted(
        {match.end() for match in _SAFE_CUT_RE.finditer(window)},
        reverse=True,
    )
    for cut in cuts:
        head = text[:cut].rstrip()
        if head.count("(") == head.count(")") and head.count('"') % 2 == 0:
            return head
    return text


def factual_implementation(root: Node, source: str, profile: dict | None) -> str:
    """Deterministic explanation; the model cannot hallucinate field meanings.

    The text is built from the AST and the catalog metadata alone: what fields
    the alpha reads, what each one measures, and which transformations sit
    between them and the final call. Every sentence is complete and says only
    what the metadata supports, so it can be wrong by being incomplete, never
    by inventing a mechanism.

    It is written as prose rather than as a list of operator names: a bare
    chain like "rank, ts_rank(199), ts_corr(75)" tells a reader nothing about
    the signal and reads as a machine trace.
    """
    calls = [n for n in postorder(root) if n.kind == "call"]
    used_names = original_identifiers(source)
    profile_records = profile_fields(profile)
    field_names = {f.get("fieldid", "") for f in profile_records} & used_names
    fields = [
        f for f in profile_records
        if f.get("fieldid") in field_names and f.get("field_description")
    ]
    sentences = [
        f"The signal is a {operator_name(root)} call that combines "
        f"{len(field_names)} data field{'s' if len(field_names) != 1 else ''} "
        f"through {len(calls)} operator call{'s' if len(calls) != 1 else ''}."
    ]
    for f in fields:
        sentence = first_sentence(f["field_description"]).rstrip(". ")
        sentences.append(f"{f['fieldid']} measures {sentence}.")
    transformed = []
    for n in calls:
        if n is root:
            continue
        parameters = [
            source[a.start:a.end]
            for a in n.children[1:]
            if a.kind == "kwarg" or (
                a.kind == "atom"
                and a.label not in used_names
                and (_NUMBER_RE.fullmatch(a.label)
                     or a.label in {"true", "false"})
            )
        ]
        step = operator_name(n)
        if parameters:
            step += f" with {' '.join(parameters)}"
        transformed.append(step)
    if transformed:
        sentences.append(
            "Before that final call, the expression applies "
            + ", then ".join(transformed) + "."
        )
    if not fields:
        sentences.append(
            "The catalog gives no economic meaning for the fields it reads, "
            "so what they measure is not established."
        )
    return " ".join(sentences)


def _operand_fact(node: Node, source: str, meta: dict[str, dict]) -> dict:
    """One argument of a call, reduced to what it is."""
    if node.kind == "atom" and node.label in meta:
        return {"kind": "field", "name": node.label}
    if node.kind == "atom" and node.label[:1].isdigit():
        return {"kind": "number", "text": node.label}
    if node.kind == "kwarg":
        return {"kind": "parameter", "text": source[node.start:node.end]}
    if node.kind == "call":
        return {"kind": "call", "operator": operator_name(node)}
    return {"kind": "expr", "text": source[node.start:node.end][:40]}


def ast_facts(root: Node, source: str, profile: dict | None,
              operators: Any = None) -> dict:
    """The facts of one expression, read from the AST and the catalog.

    The structure is exactly what the AST says: the root operator, every field
    the expression reads (with its catalog description), and every call in
    preorder with its parameters and its operands in the order they are
    written. Nothing here is inferred from the template that built the
    expression: the parse is the authority.
    """
    meta = {f.get("fieldid", ""): f for f in profile_fields(profile)}
    definitions = {
        str(row.get("name", "")): str(row.get("description", "") or "")
        for row in operator_rows(operators)
    }
    fields = []
    seen = set()
    steps = []
    for node in walk(root):
        if node.kind == "atom" and node.label in meta and node.label not in seen:
            seen.add(node.label)
            fields.append({
                "fieldid": node.label,
                "description": first_sentence(
                    str(meta[node.label].get("field_description", "") or "")
                ),
            })
        if node.kind != "call":
            continue
        parameters = [
            source[arg.start:arg.end]
            for arg in node.children[1:]
            if arg.kind == "kwarg" or (
                arg.kind == "atom"
                and arg.label[:1].isdigit()
                and arg.label not in meta
            )
        ]
        op = operator_name(node)
        steps.append({
            "operator": op,
            "definition": first_sentence(definitions.get(op, "")),
            "parameters": parameters,
            "operands": [_operand_fact(arg, source, meta) for arg in node.children[1:]],
        })
    return {"root": operator_name(root), "fields": fields, "steps": steps}


def semantic_facts(root: Node, source: str, profile: dict | None,
                   operators: Any = None) -> dict:
    """The one fact representation of one alpha, read once from AST and catalog.

    `ast_facts` is the structure: the root operator, every field the expression
    reads, and every call in preorder with its parameters and its operands in
    the order they are written. This extends it with what the two renderers
    need and what a reader must not have invented for them:

    - each field carries the catalog `dataset` and `type`, and `known`: whether
      the catalog actually describes it;
    - each step carries its `depth` in the AST, the build `level` it came from
      (when the profile records the stages), and `parameters_classified`: every
      written parameter with the role its operator signature gives it. `windows`
      keeps only the ones whose signature slot is a window (`d`, `days`,
      `lookback`); a role the signature does not establish is `unknown`, and
      the value is kept as written rather than given an invented meaning;
    - `operators` is the distinct operator list, with its definition, its
      level and how many times it is called;
    - `unknowns` lists what the metadata does not establish, one record per
      missing fact, so "no description" is a stated fact and not a silence.

    Nothing is inferred from the field name, and no economic meaning is added:
    a missing description stays missing.
    """
    facts = ast_facts(root, source, profile, operators)
    meta = {f.get("fieldid", ""): f for f in profile_fields(profile)}
    levels = {}
    if isinstance(profile, dict) and isinstance(profile.get("levels"), dict):
        for level, names in profile["levels"].items():
            for name in (names or {}):
                levels.setdefault(str(name), level)

    unknowns = []
    for entry in facts["fields"]:
        record = meta.get(entry["fieldid"], {})
        entry["dataset"] = str(record.get("datasetname", "") or "")
        entry["type"] = str(record.get("type", "") or "")
        entry["known"] = bool(entry["description"])
        if not entry["known"]:
            unknowns.append({
                "kind": "field", "name": entry["fieldid"],
                "reason": "the catalog gives no description, so what it measures is not established",
            })

    call_nodes = [n for n in walk(root) if n.kind == "call"]
    signatures = signature_parameters(operators)
    for step, node in zip(facts["steps"], call_nodes, strict=True):
        step["depth"] = node.depth
        step["level"] = levels.get(step["operator"], "")
        # Each parameter with the role its signature gives it. A numeric
        # argument is a window only when it fills a `d` slot; otherwise its
        # role is unknown and its value is kept as written.
        positional = 0
        step["parameters_classified"] = []
        for argument in node.children[1:]:
            text = source[argument.start:argument.end]
            if argument.kind == "kwarg":
                role = PARAMETER_ROLES.get(argument.label, UNKNOWN_ROLE)
            else:
                role = parameter_role(step["operator"], positional, signatures)
                positional += 1
            step["parameters_classified"].append({"text": text, "role": role})
        step["windows"] = [
            p["text"] for p in step["parameters_classified"] if p["role"] == "window"
        ]
        if not step["definition"]:
            unknowns.append({
                "kind": "operator", "name": step["operator"],
                "reason": "the operator table gives no description",
            })

    by_name = {}
    for step in facts["steps"]:
        record = by_name.setdefault(step["operator"], {
            "operator": step["operator"], "definition": step["definition"],
            "level": step["level"], "calls": 0,
        })
        record["calls"] += 1
    facts["operators"] = list(by_name.values())
    facts["unknowns"] = unknowns
    return facts


def render_facts(facts: dict) -> str:
    """The facts as complete sentences, in the order the AST reads them.

    Every sentence is built from a fact: a field sentence quotes what the
    catalog says, a call sentence says what the operator does and what it
    takes. A missing description is said to be missing, never filled in with
    a guess. Each distinct sentence appears once: a field is described once
    however many calls read it, and calls of the same operator with the same
    parameters share one sentence that lists their distinct operands.
    """
    count = len(facts["fields"])
    groups = {}
    sentences = [
        f"The signal is a {facts['root']} call that combines {count} data "
        f"field{'s' if count != 1 else ''} through {len(facts['steps'])} operator "
        f"call{'s' if len(facts['steps']) != 1 else ''}."
    ]
    for entry in facts["fields"]:
        if entry["description"]:
            sentences.append(
                f"{entry['fieldid']} measures {entry['description'].rstrip('. ')}."
            )
        else:
            sentences.append(
                f"{entry['fieldid']} has no catalog description, so what it "
                f"measures is not established."
            )
    for step in facts["steps"]:
        operands = []
        for operand in step["operands"]:
            if operand["kind"] in ("field", "number", "parameter"):
                operands.append(operand.get("name") or operand["text"])
            elif operand["kind"] == "call":
                operands.append(f"{operand['operator']} result")
            else:
                operands.append(operand["text"])
        key = (step["operator"], tuple(step["parameters"]))
        group = groups.setdefault(key, {"operands": [], "definition": step["definition"]})
        if operands and operands not in group["operands"]:
            group["operands"].append(operands)
    for (operator, parameters), group in groups.items():
        takes = ", then ".join(", ".join(o) for o in group["operands"])
        with_parameters = f" with {', '.join(parameters)}" if parameters else ""
        what = group["definition"].rstrip(". ") or "an operator of the platform"
        sentences.append(f"{operator}{with_parameters} takes {takes}: {what}.")
    # The shape last, so a cut by the length limit drops it before a fact.
    return " ".join(_shape_sentences(facts) + sentences)


def _shape_sentences(facts: dict) -> list[str]:
    """One sentence on the structure: depth, call count, horizons.

    It is what the per-call sentences do not say: how deep the tree is and
    which time windows it uses. A window is named only when the operator
    signature establishes it (`step["windows"]`), so a bare number whose role
    is unknown is never called a horizon.
    """
    steps = facts.get("steps", [])
    if not steps:
        return []
    depth = max(step.get("depth", 0) for step in steps)
    sentence = (
        f"Structurally: {len(steps)} call{'s' if len(steps) != 1 else ''}, "
        f"{depth} level{'s' if depth != 1 else ''} deep"
    )
    span = _horizon_span(facts)
    if span:
        sentence += ", " + span[0].lower() + span[1:].rstrip(".")
    return [sentence + "."]

def _horizon_span(facts: dict) -> str:
    """The time horizons as one clause: how many windows, and the span.

    A window is counted only when the operator signature establishes it. The
    span is the shortest and the longest, because the order of the windows in
    the expression is not an order of importance.
    """
    values = []
    for step in facts.get("steps", []):
        for window in step.get("windows", []):
            if window.isdigit() and int(window) not in values:
                values.append(int(window))
    if not values:
        return ""
    ordered = sorted(values)
    span = (f"{ordered[0]} days" if len(ordered) == 1
            else f"{ordered[0]} to {ordered[-1]} days")
    return (f"Time horizons: {len(ordered)} window"
            f"{'s' if len(ordered) != 1 else ''}, {span}.")

# The shapes a hypothesis about one field can take. Each is a guess about what
# the signal would be trading if it really follows that field, so each names
# the catalog's own description instead of inventing a meaning for the id.
HYPOTHESIS_FORMS = (
    ("repricing", "The signal could be capturing the market repricing the quantity that {} "
                  "measures, slowly, because it follows a transformed rank of it instead "
                  "of the raw return."),
    ("co-movement", "The signal could be capturing how the quantity that {} measures "
                    "co-moves with the rest of the cross section, because it correlates "
                    "two transformed views of it over a window."),
    ("dispersion", "The signal could be capturing the dispersion of the quantity that {} "
                   "measures, because it scales or standardises it before combining, so "
                   "the level matters less than the distance from its own recent average."),
)

CAVEAT = ("The operators were drawn at random, so this is a guess about the "
          "mechanism and not a finding.")

# What a parameter can be, and only when the operator signature says so. The
# platform's own signature text is the authority (`ts_mean(x, d)`); a numeric
# argument is classified by the name it fills there, never by its position.
PARAMETER_ROLES = {
    "d": "window",
    "days": "window",
    "lookback": "window",
    "lag": "lag",
    "k": "count",
    "constant": "constant",
    "rettype": "selector",
}
UNKNOWN_ROLE = "unknown"


def signature_parameters(operators: Any) -> dict[str, list[str]]:
    """The positional parameter names of each operator, from its signature.

    `cache/operators.csv` carries the platform's signature text in its
    `expression` column (`ts_mean(x, d)`). The names are read from there, with
    keyword parameters dropped: only a positional slot can be what a bare
    numeric argument fills. An operator with no readable signature is absent,
    and its parameters are then explicitly unknown.
    """
    table = {}
    for row in operator_rows(operators):
        name = str(row.get("name", ""))
        text = str(row.get("expression", "") or "")
        match = _SIG_RE.match(text)
        if not name or not match:
            continue
        slots, depth, current = [], 0, ""
        for char in match.group(1):
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            if char == "," and depth == 0:
                slots.append(current)
                current = ""
            else:
                current += char
        slots.append(current)
        table[name] = [
            stripped for stripped in (slot.strip() for slot in slots)
            if stripped and "=" not in stripped and _SLOT_RE.fullmatch(stripped)
        ]
    return table


def parameter_role(operator: str, index: int, signatures: dict[str, list[str]]) -> str:
    """The role of the `index`-th positional argument, or explicitly unknown.

    Only the signature establishes a role. A window is a `d` (or `days`,
    `lookback`) slot; a numeric argument in a slot the signature does not
    describe, or of an operator the table does not list, is `unknown` and is
    kept as a plain value.
    """
    slots = signatures.get(operator)
    if not slots or index >= len(slots):
        return UNKNOWN_ROLE
    return PARAMETER_ROLES.get(slots[index], UNKNOWN_ROLE)


def field_mechanism_candidates(profile: dict | None, facts: dict | None = None) -> list[dict]:
    """Hypothesis candidates built from what the catalog says a field measures.

    Every candidate is built from a catalog description the expression really
    reads, so none of them can name a quantity the data does not have. The ids
    are stable (`f0_repricing`, ...) and are what a constrained selector may
    answer with.

    `facts` is the shared representation (`semantic_facts`): when given, its
    `fields` are used instead of the profile's records, so a field the
    expression does not read, or one the catalog does not describe, yields no
    candidate. These are speculative mechanisms, not facts: a non-empty
    description says what the field is, not that the signal trades on it, so
    each candidate ends with the random-operator caveat and none is preferred
    by default.
    """
    if facts and "fields" in facts:
        records = facts["fields"]
    else:
        records = profile_fields(profile)
    fields = [f for f in records if f.get("description") or f.get("field_description")]
    candidates = []
    for index, entry in enumerate(fields):
        text = entry.get("description") or entry.get("field_description") or ""
        quantity = first_sentence(text if isinstance(text, str) else "").rstrip(". ")
        for form, text in HYPOTHESIS_FORMS:
            candidates.append({
                "id": f"f{index}_{form}",
                "text": f"Starting from {entry['fieldid']}: " + text.format(quantity) + " " + CAVEAT,
            })
    return candidates


def neutral_hypothesis(facts: dict | None = None) -> dict:
    """The candidate that claims no mechanism.

    It is always offered, first, so that a model (or a default) can select it
    even when the catalog describes the fields: a description is not evidence
    for an economic story.

    It is still a reading of the alpha: the structural facts the AST holds
    (call count, field count, horizons) are stated in one sentence, and only
    the economic quantity and the direction are left open. A neutral
    hypothesis that says nothing at all is indistinguishable between two very
    different alphas.
    """
    facts = facts or {}
    calls = len(facts.get("steps", []))
    fields = len(facts.get("fields", []))
    windows = sorted({int(w) for step in facts.get("steps", [])
                      for w in step.get("windows", []) if w.isdigit()})
    parts = []
    if calls:
        parts.append(f"{calls} operator call{'s' if calls != 1 else ''}")
    if fields:
        parts.append(f"over {fields} data field{'s' if fields != 1 else ''}")
    if windows:
        span = (f"{windows[0]} days" if len(windows) == 1
                else f"{windows[0]} to {windows[-1]} days")
        parts.append(f"with {span} of lookback")
    text = "The signal combines " + ", ".join(parts) if parts else "The signal"
    text += (", but which economic quantity it follows, and in which direction, "
             "is not established. ")
    return {"id": "f0_unknown", "text": text + CAVEAT}


def hypothesis_candidates(profile: dict | None, facts: dict | None = None) -> list[dict]:
    """Every hypothesis a selector may answer with, the neutral one first.

    The neutral candidate is always present (`neutral_hypothesis`); the field
    candidates follow (`field_mechanism_candidates`) and are only as many as
    the described fields the expression really reads. A model that names
    nothing, or an id that is not here, falls back to the neutral one.
    """
    return [neutral_hypothesis(facts)] + field_mechanism_candidates(profile, facts)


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
