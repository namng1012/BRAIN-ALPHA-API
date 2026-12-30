"""A/B/C benchmark of the readable-alpha comment, on the same expressions.

A: the old free-form path (`explain_freeform`, the model writes the prose).
B: AST facts rendered in Python, no model call.
C: the shipped `explain`, AST rendering plus one constrained selection call.

Measures validity, grounding (a fact of the AST appears in the prose), latency,
tokens and alphas per second. Usage: uv run ./Docs/experiments/readable/bench_readable.py [T1_A ...]
"""
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from Functions.catalog.operator_table import OperatorTable
from Functions.generation.llm import readable
from Functions.generation.llm.builder import ReadableAlphaBuilder
from Functions.generation.llm.models import local_llm
from Functions.generation.secondary import SecondaryExpressionBuilder
from Functions.submit.spa_store import SpaStore

SCOPE = {"region": "ASI", "delay": 1, "universe": "MINVOL1M"}
DEFAULT = ["T1_A", "T2_C", "T4_C", "T7_E", "T9_E", "T12_J"]


def comment_of(text):
    """The comment block of a formatted readable alpha, as one string."""
    if "*/" in text:
        return text.split("/*", 1)[1].split("*/", 1)[0]
    return text


def grounded(comment, facts):
    """True when every field of the AST is named in the comment."""
    return bool(facts["fields"]) and all(
        re.search(rf"(?<![A-Za-z0-9_]){re.escape(f['fieldid'])}(?![A-Za-z0-9_])", comment)
        for f in facts["fields"]
    )


def measure(expression, profile, operators, llm, path):
    root = readable.FastExprParser(expression).parse()
    facts = readable.ast_facts(root, expression, profile, operators)
    start = time.perf_counter()
    if path == "A":
        h, i = ReadableAlphaBuilder.explain_freeform(llm, expression, profile, operators)
        comment = h + " " + i
    elif path == "B":
        comment = readable.render_facts(facts)
    else:
        comment = comment_of(ReadableAlphaBuilder.explain(llm, expression, profile, operators))
    took = time.perf_counter() - start
    h_part = ""
    for line in comment.splitlines():
        if "HYPOTHESIS" in line:
            h_part = line
    return {
        "seconds": took,
        "chars": len(comment),
        "grounded": grounded(comment, facts),
        "hypothesis_grounded": bool(h_part) and any(f["fieldid"] in h_part for f in facts["fields"]),
    }


def main(args):
    names = args or DEFAULT
    operators = OperatorTable.load()
    store = SpaStore()
    rows = store.read(SCOPE)
    store.close()
    builder = SecondaryExpressionBuilder(SCOPE, operators, None, rows=rows)
    llm = local_llm()
    print(f"scope {SCOPE}  model {llm.model}  templates {len(names)}")
    print(f"{'template':<8} {'path':<5} {'sec':>6} {'chars':>6} {'grounded':>9} {'H grounded':>11}")
    for path in ("A", "B", "C"):
        total = 0.0
        hits = 0
        h_hits = 0
        for name in names:
            profile = builder.build(rows, template=name)
            r = measure(profile["expression"], profile, operators, llm, path)
            total += r["seconds"]
            hits += r["grounded"]
            h_hits += r["hypothesis_grounded"]
            print(f"{name:<8} {path:<5} {r['seconds']:6.2f} {r['chars']:6d} "
                  f"{str(r['grounded']):>9} {str(r['hypothesis_grounded']):>11}")
        n = len(names)
        print(f"{'TOTAL':<8} {path:<5} {total/n:6.2f} {'':>6} {hits}/{n:<7} {h_hits}/{n}   "
              f"{n/total:.2f} alphas/s")


if __name__ == "__main__":
    main(sys.argv[1:])
