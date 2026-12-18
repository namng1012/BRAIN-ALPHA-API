"""Print the readable form and the three-line description of one FASTEXPR.

A thin diagnostic over the production pipeline: the same
`ExpressionBuilder._explain` the worker calls, on an expression given on the
command line instead of one drawn from the catalog. Nothing is simulated and
nothing is submitted.

Usage:
    uv run ./Docs/print.py "add(ts_rank(divide(close, open), 20), ts_rank(divide(close, open), 20))"
    uv run ./Docs/print.py --scope ASI --delay 1 --universe MINVOL1M "<expression>"
    uv run ./Docs/print.py --no-llm "<expression>"

The profile is assembled from the expression text: its fields are looked up in
the cached catalog snapshot of the scope (MATRIX and VECTOR), its operators are
grouped by level from the parse, and the simulation settings are fixed
defaults, since no alpha was drawn here and there is nothing to draw from.
"""

import argparse
import sys

# Run as `uv run ./Docs/print.py`, this file's folder is sys.path[0], not the
# repository root, so the `Functions` package would not be importable.
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))

import numpy as np

from Functions.catalog.data import DRAW_COLUMNS
from Functions.catalog.operator_table import OperatorTable
from Functions.catalog.snapshot_cache import CatalogCache
from Functions.generation.expression_builder import ExpressionBuilder
from Functions.generation.llm import readable
from Functions.generation.llm.models import local_llm


def fields_of(expression, scope):
    """The catalog metadata of every MATRIX and VECTOR field the expression reads."""
    names = list(readable.original_identifiers(expression))
    cache = CatalogCache()
    fields = []
    for field_type in ("MATRIX", "VECTOR"):
        snapshot = cache.open(scope, field_type)
        positions = np.flatnonzero(np.isin(snapshot.column("fieldid"), names))
        if positions.size:
            fields.extend(snapshot.take(positions, columns=DRAW_COLUMNS).to_dict("records"))
    return fields


def levels_of(expression):
    """The operators of the expression, grouped by level from the parse.

    `{level: {name: [call, ...]}}`, the shape `operator_facts` reads. The
    outermost call JOINS, everything below it is a `leaf`; a configuration is
    not recovered from the text, so every call carries an empty one.
    """
    root = readable.FastExprParser(expression).parse()
    levels = {"leaf": {}, "join": {}}
    if root.kind == "call":
        levels["join"].setdefault(readable.operator_name(root), []).append({"config": {}})
    for node in readable.walk(root):
        if node.kind != "call" or node is root:
            continue
        levels["leaf"].setdefault(readable.operator_name(node), []).append({"config": {}})
    return levels


def profile_of(expression, scope):
    """The profile `_explain` reads, minus the tree that a drawn alpha would have."""
    return {
        "expression": expression,
        "operator_count": ExpressionBuilder.operator_count(expression),
        "operator_count_effective": ExpressionBuilder.effective_operator_count(expression),
        "unique_data_fields": len({f["fieldid"] for f in fields_of(expression, scope)}),
        "scope": dict(scope),
        "settings": {"decay": 4, "neutralization": "INDUSTRY", "truncation": 0.08},
        "arm": "diagnostic",
        "data": {"fields": fields_of(expression, scope), "group": None},
        "levels": levels_of(expression),
    }


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("expression", help="the FASTEXPR to print")
    parser.add_argument("--scope", default="ASI", help="region of the field snapshot")
    parser.add_argument("--delay", type=int, default=1)
    parser.add_argument("--universe", default="MINVOL1M")
    parser.add_argument("--no-llm", action="store_true",
                        help="deterministic only: no model call")
    args = parser.parse_args(argv)

    expression = args.expression.strip()
    scope = {"region": args.scope, "delay": args.delay, "universe": args.universe}
    profile = profile_of(expression, scope)
    llm = None if args.no_llm else local_llm()

    readable_text, description_text = ExpressionBuilder._explain(
        llm, llm, expression, profile, OperatorTable.load()
    )

    print(f"scope      : {scope}")
    print(f"fields     : {[f['fieldid'] for f in profile['data']['fields']]}")
    print(f"ops        : {profile['operator_count']} "
          f"(effective {profile['operator_count_effective']})")
    print(f"expression : {expression}")
    print()
    print(readable_text)
    print()
    print(description_text)


if __name__ == "__main__":
    main(sys.argv[1:])
