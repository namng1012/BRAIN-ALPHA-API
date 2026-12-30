"""Phase 4: A/B/C evaluation of the readable pipeline on a fixed synthetic set.

A: the legacy four-call pipeline of an earlier revision. Not runnable here:
   `explain_freeform` still exists, but the free-form prompt and the separate
   hypothesis/hint/description calls it belonged to were removed in Phase 2, so
   re-running A would mean restoring obsolete production code. Reported as
   UNAVAILABLE, per the Phase 4 directive.

B: the current pipeline, one structured request per alpha.
C: the current pipeline, deterministic only (`llm=None`).

B and C share the fixtures, the facts, the alias selection, the renderers and
the verifier; the model is the only difference. By default B's model is a
scripted stand-in that answers over the real schema (`_planner`), so the run
needs no inference. `--real` swaps in the project's local model for a real
inference run; it is opt-in and must be authorized separately.

Usage:
    uv run python Docs/experiments/readable/eval_readable.py              # scripted, safe default
    uv run python Docs/experiments/readable/eval_readable.py --real --repeats 3   # real inference
"""

import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from Functions import constants as const
from Functions.generation.llm import description, readable
from Functions.generation.llm.builder import ReadableAlphaBuilder
from Functions.generation.llm.deadline import Deadline
from Functions.generation.llm.models import MODEL, local_llm
from Functions.generation.llm.stats import LlmStats

OPERATORS = [
    {"name": "add", "expression": "add(x, y)", "description": "Adds its inputs."},
    {"name": "multiply", "expression": "multiply(x, y)", "description": "Multiplies its inputs."},
    {"name": "divide", "expression": "divide(x, y)", "description": "Divides its inputs."},
    {"name": "ts_rank", "expression": "ts_rank(x, d, constant = 0)",
     "description": "Ranks the input over a time window."},
    {"name": "ts_mean", "expression": "ts_mean(x, d)",
     "description": "The mean of the input over a time window."},
    {"name": "ts_corr", "expression": "ts_corr(x, y, d)",
     "description": "The correlation of two inputs over a window."},
    {"name": "ts_delta", "expression": "ts_delta(x, d)",
     "description": "The change of the input over a time window."},
    {"name": "signed_power", "expression": "signed_power(x, y)",
     "description": "Raises x to the power y, keeping the sign of x."},
    {"name": "group_zscore", "expression": "group_zscore(x, group)",
     "description": "The z-score of the input within a group."},
    {"name": "rank", "expression": "rank(x)", "description": "Ranks the input across the cross section."},
]

CLOSE = {"fieldid": "close", "field_description": "The closing price of the instrument.",
         "datasetname": "pv1", "type": "MATRIX"}
OPEN = {"fieldid": "open", "field_description": "The opening price of the instrument.",
        "datasetname": "pv1", "type": "MATRIX"}
VOLUME = {"fieldid": "volume", "field_description": "Shares traded during the period.",
          "datasetname": "pv1", "type": "MATRIX"}
RETURNS = {"fieldid": "returns", "field_description": "The period return of the instrument.",
           "datasetname": "pv1", "type": "MATRIX"}
SECTOR = {"fieldid": "sector", "field_description": "The sector the instrument belongs to.",
          "datasetname": "static", "type": "GROUP"}
NO_DESC = {"fieldid": "vwap", "field_description": "", "datasetname": "pv1", "type": "MATRIX"}

# The fixed fixture set. Each case states what it exercises; `answer` is the
# scripted model answer for B, and `invalid` marks an answer the validator
# must reject. Alias-bearing fixtures are the ones long or deep enough for the
# deterministic selection to have something to name.
FIXTURES = [
    {"name": "simple", "expression": "rank(close)", "fields": [CLOSE],
     "answer": {"aliases": [], "hypothesis_id": "f0_unknown", "hint_id": 0}},
    {"name": "deeply_nested",
     "expression": "rank(ts_rank(ts_mean(ts_delta(close, 5), 20), 60))",
     "fields": [CLOSE],
     "answer": {"aliases": [], "hypothesis_id": "f0_repricing", "hint_id": 1}},
    {"name": "repeated_subtree",
     "expression": "add(ts_rank(divide(close, open), 20), ts_rank(divide(close, open), 20))",
     "fields": [CLOSE, OPEN],
     "answer": {"aliases": [], "hypothesis_id": "f0_unknown", "hint_id": 0}},
    {"name": "nested_repeated",
     "expression": ("add(ts_rank(ts_mean(divide(close, open), 5), 20), "
                    "multiply(ts_rank(ts_mean(divide(close, open), 5), 20), "
                    "ts_mean(divide(close, open), 5)))"),
     "fields": [CLOSE, OPEN],
     "answer": {"aliases": [], "hypothesis_id": "f0_unknown", "hint_id": 0}},
    {"name": "many_fields_repeated",
     "expression": ("add(multiply(close, open), divide(close, volume), "
                    "ts_mean(open, 10))"),
     "fields": [CLOSE, OPEN, VOLUME],
     "answer": {"aliases": [], "hypothesis_id": "f1_co-movement", "hint_id": 2}},
    {"name": "different_windows",
     "expression": "add(ts_mean(close, 22), ts_mean(close, 66))",
     "fields": [CLOSE],
     "answer": {"aliases": [], "hypothesis_id": "f0_unknown", "hint_id": 0}},
    {"name": "non_temporal_number",
     "expression": "signed_power(ts_mean(close, 5), 2)",
     "fields": [CLOSE],
     "answer": {"aliases": [], "hypothesis_id": "f0_unknown", "hint_id": 0}},
    {"name": "asymmetric_operands",
     "expression": "add(ts_corr(close, volume, 10), ts_corr(volume, close, 10))",
     "fields": [CLOSE, VOLUME],
     "answer": {"aliases": [], "hypothesis_id": "f1_co-movement", "hint_id": 3}},
    {"name": "missing_metadata", "expression": "rank(ts_mean(vwap, 5))",
     "fields": [NO_DESC],
     "answer": {"aliases": [], "hypothesis_id": "f0_unknown", "hint_id": 0}},
    {"name": "ambiguous_metadata",
     "expression": "ts_rank(returns, 10)",
     "fields": [{"fieldid": "returns", "field_description": "The count of active listings.",
                 "datasetname": "fundamental6", "type": "MATRIX"}],
     "answer": {"aliases": [], "hypothesis_id": "f1_repricing", "hint_id": 1}},
    {"name": "complex_aliases",
     "expression": ("add(ts_rank(divide(close, volume), 20), "
                    "multiply(ts_mean(close, 10), ts_corr(close, volume, 60)), "
                    "ts_rank(divide(close, volume), 250))"),
     "fields": [CLOSE, VOLUME],
     "answer": {"aliases": [], "hypothesis_id": "f0_unknown", "hint_id": 0}},
    {"name": "wide_blend",
     "expression": ("add(ts_rank(ts_corr(close, volume, 20), 10), "
                    "multiply(ts_mean(ts_corr(close, volume, 20), 5), "
                    "ts_delta(ts_rank(ts_corr(close, volume, 20), 10), 3)))"),
     "fields": [CLOSE, VOLUME],
     "answer": {"aliases": [], "hypothesis_id": "f0_repricing", "hint_id": 2}},
    {"name": "group_operator",
     "expression": "group_zscore(ts_mean(returns, 5), sector)",
     "fields": [RETURNS, SECTOR],
     "answer": {"aliases": [], "hypothesis_id": "f1_repricing", "hint_id": 0}},
    {"name": "invalid_answer",
     "expression": ("add(ts_rank(divide(close, volume), 20), "
                    "multiply(ts_mean(close, 10), ts_corr(close, volume, 60)), "
                    "ts_rank(divide(close, volume), 250))"),
     "fields": [CLOSE, VOLUME],
     "answer": {"aliases": [{"node_id": "nope", "name": "Bad Name"}],
                "hypothesis_id": "not_a_candidate", "hint_id": 99},
     "invalid": True},
]


def profile_of(case):
    return {"expression": case["expression"],
            "data": {"fields": case["fields"]},
            "levels": {}}


# ---------------------------------------------------------------------------
# The model stand-ins (scripted) and the real model (opt-in)
# ---------------------------------------------------------------------------

class _Raw:
    """The transport metadata of a complete answer, as the real client reports it."""

    response_metadata = {"done": True, "done_reason": "stop"}

    def __init__(self, answer):
        self.content = json.dumps(answer)


class ScriptedLlm:
    """A stand-in answering the REAL per-expression schema of `_planner`.

    It records one request per `invoke`, and answers with the fixture's
    script. The invalid fixture uses `RawLlm` below, which delivers an object
    with ids the schema does not allow, so what is tested is the production
    code's validation and fallback, not the transport's.
    """

    requests = 0

    def __init__(self, answer):
        self.answer = answer

    @classmethod
    def reset(cls):
        ScriptedLlm.requests = 0
        RawLlm.requests = 0

    @classmethod
    def attempted(cls):
        return ScriptedLlm.requests + RawLlm.requests

    def model_copy(self, update):
        return self

    def bind(self, **kwargs):
        return self

    def with_structured_output(self, schema, include_raw=False):
        self.schema = schema
        return self

    def invoke(self, messages):
        type(self).requests += 1
        return {"parsed": self.schema.model_validate(self.answer), "raw": _Raw(self.answer)}

    def stream(self, messages):
        yield self.invoke(None)


class RawLlm(ScriptedLlm):
    """Answers with the model's raw object, invalid ids included."""

    requests = 0

    def invoke(self, messages):
        type(self).requests += 1
        return {"parsed": self.schema.model_construct(**self.answer),
                "raw": _Raw(self.answer)}


# ---------------------------------------------------------------------------
# Duplication audit of the ACTUAL readable output
# ---------------------------------------------------------------------------

def eligible(root):
    """The subtrees a name could stand for: a call, binary or ternary of 3+ nodes."""
    return [n for n in readable.walk(root)
            if n.kind in ("call", "binary", "ternary") and readable.node_size(n) >= 3]


def split_output(text, assignment_count):
    """The assignment bodies and the final expression of a formatted output."""
    lines = text.split("*/", 1)[1].strip().splitlines()
    ends = [i for i, line in enumerate(lines) if line.rstrip().endswith(";")]
    cut = ends[assignment_count - 1] if assignment_count else -1
    return lines[:cut + 1], "\n".join(lines[cut + 1:]).strip()


def duplication_audit(text, assignments):
    """Duplicate computations in the emitted text, references excluded.

    A repeated alias REFERENCE is not a repeated computation: the name is
    defined once and used twice, which is the point of naming. A repeated
    COMPUTATION is the same subtree written more than once. Two counts are
    reported:

    - `duplicate_raw`: eligible calls repeated in the text as it is written,
      over the final expression and every assignment body. This is the
      mandatory gate: it must be zero.
    - `duplicate_expanded`: the same count after expanding every name to its
      definition. It is EXPECTED to be non-zero whenever a name is referenced
      twice, and it is not a failure: expansion deliberately restores the
      repeated subtrees the names removed.

    `repeated_references`, `unused_assignments` and `alias_chains` describe the
    other three cases the audit must tell apart.
    """
    alias_map = {
        a["name"]: readable.FastExprParser(a["expression"]).parse() for a in assignments
    }
    _, final = split_output(text, len(assignments))
    final_root = readable.FastExprParser(final).parse()

    def signatures(root, expand):
        return [
            readable.node_signature(n, alias_map if expand else None)
            for n in eligible(root)
        ]

    def expanded_signatures(root):
        # A name is an atom, so it is never eligible on its own; after
        # expansion it stands for a whole subtree, which is.
        out = []
        for n in readable.walk(root):
            if n.kind == "atom" and n.label in alias_map:
                out.append(readable.node_signature(alias_map[n.label]))
            elif n.kind in ("call", "binary", "ternary") and readable.node_size(n) >= 3:
                out.append(readable.node_signature(n, alias_map))
        return out

    def duplicates(sigs):
        counts = {}
        for sig in sigs:
            counts[sig] = counts.get(sig, 0) + 1
        return sum(count - 1 for count in counts.values() if count > 1)

    raw = duplicates(signatures(final_root, expand=False))
    expanded = duplicates(expanded_signatures(final_root))
    for a in assignments:
        body = readable.FastExprParser(a["expression"]).parse()
        raw += duplicates(signatures(body, expand=False))
        expanded += duplicates(expanded_signatures(body))

    references = {}
    for name in alias_map:
        references[name] = len(re.findall(rf"(?<![A-Za-z0-9_]){name}(?![A-Za-z0-9_])", text))
    unused = [name for name, count in references.items() if count == 0]
    chains = [
        a["name"] for a in assignments
        if a["expression"].strip() in alias_map
    ]
    return {
        "duplicate_raw": raw,
        "duplicate_expanded": expanded,
        "repeated_references": sum(count - 1 for count in references.values() if count > 1),
        "unused_assignments": len(unused),
        "alias_chains": len(chains),
    }


CATALOG = {row["name"] for row in OPERATORS} | {
    "add", "divide", "multiply", "ts_rank", "ts_mean", "ts_corr", "ts_delta",
    "group_zscore", "rank", "open", "signed_power",
}


def dedup_comparison(case):
    """The production selection and rewrite for one fixture, as it now ships.

    The selection runs with the production limit and the production
    forbidden names, so what is printed is what the pipeline emits, not a
    default of `deterministic_choices`.
    """
    source = case["expression"]
    root = readable.FastExprParser(source).parse()
    candidates = readable.candidate_nodes(root, source)
    operator_names = {
        readable.operator_name(n) for n in readable.walk(root) if n.kind == "call"
    } | {str(row.get("name")) for row in OPERATORS}
    choices = readable.deterministic_choices(
        root, candidates, source, ReadableAlphaBuilder.MAX_ALIASES,
        extra_forbidden=operator_names, known_operators=CATALOG,
    )
    assignments, alpha = readable.compile_aliases(source, root, choices)
    readable.verify_expansion(root, assignments, alpha)
    return assignments, alpha


# ---------------------------------------------------------------------------
# Rubric: naming quality, hypothesis eligibility, description consistency
# ---------------------------------------------------------------------------

# What each operator's deterministic stem means, for judging a name against the
# operator it names. A stem of another operator is a misleading name.
OPERATOR_STEMS = {
    "ts_mean": "moving_average", "ts_corr": "correlation_component",
    "ts_rank": "historical_rank", "multiply": "interaction_component",
    "add": "sum_component", "rank": "ranked_value",
    "group_zscore": "grouped_zscore", "signed_power": "power_component",
    "ts_delta": "historical_deviation", "ts_max": "maximum_component",
    "ts_min": "minimum_component", "subtract": "difference_component",
}

# Words that assert a market mechanism. A name carrying one claims something
# the operator alone does not establish, whatever the operator is.
MECHANISM_WORDS = {
    "momentum", "mean_reversion", "arbitrage", "trend", "reversal",
    "overbought", "oversold", "breakout", "alpha", "signal",
}


def classify_name(name, operator):
    """accurate | generic | misleading | invalid, for one alias name.

    - accurate: the stem is the one that describes this operator
      (`moving_average_1` for a `ts_mean`).
    - generic: no claim at all (`intermediate_component_1`). It is accurate in
      the weak sense that it cannot mislead, and it is the placeholder the
      selection falls back to.
    - misleading: the stem is another operator's vocabulary
      (`correlation_component` on a `ts_mean`) or asserts a market mechanism
      the expression does not establish (`momentum_signal`).
    - invalid: not an identifier the platform accepts.
    """
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        return "invalid"
    if name.startswith("intermediate_component"):
        return "generic"
    stem = name.rsplit("_", 1)[0]
    if any(word in name for word in MECHANISM_WORDS):
        return "misleading"
    if stem == OPERATOR_STEMS.get(operator):
        return "accurate"
    if stem in set(OPERATOR_STEMS.values()):
        return "misleading"
    return "generic"


def name_quality(assignments):
    counts = {"accurate": 0, "generic": 0, "misleading": 0, "invalid": 0}
    for a in assignments:
        operator = readable.operator_name(readable.FastExprParser(a.expression).parse())
        counts[classify_name(a.name, operator)] += 1
    return counts


def labelled_block(comment, label):
    """The text of one labelled part of the comment, continuation lines included."""
    lines = comment.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip().startswith(label)), None)
    if start is None:
        return ""
    body = []
    for line in lines[start + 1:]:
        if re.match(r"^[A-Z][A-Z ]+: ", line.strip()) or re.match(r"^[A-Z ]+:", line.strip()):
            break
        body.append(line.strip())
    return " ".join([lines[start].strip()] + body)


def hypothesis_audit(hypothesis_text, fields):
    """Eligibility, field-reference validity and economic support, separately.

    - eligible: the answer's id is one the schema allowed (None: the model named
      nothing and the neutral text was used).
    - field_reference_valid: the mechanism sentence names a field the
      expression reads.
    - mechanism_claimed / caveated: what the sentence actually asserts.
    - unsupported: a mechanism is asserted that no field of the expression
      backs. A mechanism that names a field is still a speculation, reported as
      `speculative`, never as a positive factual score.
    """
    text = re.sub(r"^HYPOTHESIS \[[a-z]+\]: ", "", hypothesis_text).strip()
    mechanism = bool(re.search(r"could be capturing|repricing|co-moves|mispric", text))
    named = [f["fieldid"] for f in fields if f["fieldid"] in text]
    return {
        "mechanism_claimed": mechanism,
        "field_reference_valid": bool(named),
        "caveated": "drawn at random" in text,
        "unsupported": mechanism and not named,
        "speculative": mechanism and bool(named),
        "neutral": "not established" in text or "no mechanism" in text.lower(),
    }


# ---------------------------------------------------------------------------
# One evaluation
# ---------------------------------------------------------------------------

def run_alpha(case, path, real=False, repeats=1):
    """The readable text and the description of one fixture, plus what it cost."""
    profile = profile_of(case)
    root = readable.FastExprParser(case["expression"]).parse()
    shared = readable.semantic_facts(root, case["expression"], profile, OPERATORS)
    facts = dict(shared)
    latencies = []
    text = ""
    counters = LlmStats()
    calls = (1 + repeats) if real else 1
    if not real:
        repeats = 1

    for attempt in range(calls):
        facts = dict(shared)
        ScriptedLlm.reset()
        start = time.perf_counter()
        if path == "C":
            text = ReadableAlphaBuilder.explain(None, case["expression"], profile,
                                               OPERATORS, facts=facts)
        elif real:
            text = ReadableAlphaBuilder.explain(
                local_llm(), case["expression"], profile, OPERATORS, facts=facts,
                deadline=Deadline(None), stats=counters,
            )
        else:
            llm_class = RawLlm if case.get("invalid") else ScriptedLlm
            text = ReadableAlphaBuilder.explain(
                llm_class(case["answer"]), case["expression"], profile,
                OPERATORS, facts=facts,
            )
        took = time.perf_counter() - start
        if real and attempt:  # attempt 0 is the warm-up
            latencies.append(took)

    counts = counters.snapshot()
    return {
        "text": text,
        "facts": facts,
        "three_lines": description.describe(profile, OPERATORS, facts),
        "requests": ScriptedLlm.attempted() if not real else counts.get("requests", 0),
        "latencies": latencies,
        "truncated": bool(counts.get("invalid_outputs")),
        "timeouts": bool(counts.get("timeouts")),
        "transport_failures": bool(counts.get("transport_failures")),
        "plan_fallbacks": counts.get("plan_fallbacks", 0),
        "root": root,
    }


def evaluate(case, path, real=False, repeats=1):
    result = run_alpha(case, path, real=real, repeats=repeats)
    text, facts = result["text"], result["facts"]
    three_lines = result["three_lines"]
    assignments = facts["selections"]["aliases"]
    aliases = [
        readable.Assignment(name=a["name"], expression=a["expression"]) for a in assignments
    ]
    comment = text.split("/*", 1)[1].split("*/", 1)[0] if "*/" in text else text
    hypothesis_text = labelled_block(comment, "HYPOTHESIS")
    implementation_line = labelled_block(comment, "IMPLEMENTATION")
    candidates = readable.hypothesis_candidates(profile_of(case), facts)
    selected_id = facts["selections"]["hypothesis_id"]

    _, final = split_output(text, len(assignments))
    try:
        readable.verify_expansion(result["root"], aliases, final)
        ast_equivalent = True
    except Exception:
        ast_equivalent = False

    quality = name_quality(aliases)
    hypothesis = hypothesis_audit(hypothesis_text, facts["fields"])
    idea_line = three_lines.splitlines()[0]
    shared_claim = (
        readable.first_sentence(facts["selections"]["hypothesis"]).rstrip(". ") in idea_line
    ) if selected_id not in (None, "f0_unknown") else (
        "Hypothesis, not established" in idea_line or "No mechanism is named" in idea_line
    )

    return {
        "fixture": case["name"],
        "path": path,
        "requests": result["requests"],
        "assignments": len(assignments),
        **duplication_audit(text, assignments),
        "ast_equivalent": ast_equivalent,
        **quality,
        "hypothesis_id": selected_id,
        "schema_eligible": selected_id in {c["id"] for c in candidates} if selected_id else False,
        "mechanism_claimed": hypothesis["mechanism_claimed"],
        "field_reference_valid": hypothesis["field_reference_valid"],
        "caveated": hypothesis["caveated"],
        "unsupported_economic": hypothesis["unsupported"],
        "speculative_economic": hypothesis["speculative"],
        "neutral_hypothesis": hypothesis["neutral"],
        "idea_consistent": shared_claim,
        "description_compliant": [line.split(":")[0] for line in three_lines.splitlines()]
        == list(const.LABELS),
        "description_caveat": "drawn at random" in three_lines,
        "field_named_in_comment": all(
            f["fieldid"] in implementation_line for f in result["facts"]["fields"]
        ),
        "unknown_fields_stated": all(
            f["fieldid"] in implementation_line
            for f in result["facts"]["fields"] if not f["known"]
        ),
        "latency_median": statistics.median(result["latencies"]) if result["latencies"] else None,
        "truncated": result["truncated"],
        "timeouts": result["timeouts"],
        "transport_failures": result["transport_failures"],
        "plan_fallbacks": result["plan_fallbacks"],
    }


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

COLUMNS = (
    ("req", "requests"), ("asn", "assignments"), ("dRaw", "duplicate_raw"),
    ("dExp", "duplicate_expanded"), ("refs", "repeated_references"),
    ("unus", "unused_assignments"), ("chn", "alias_chains"),
    ("acc", "accurate"), ("gen", "generic"), ("mis", "misleading"),
    ("inv", "invalid"), ("astEq", "ast_equivalent"), ("elig", "schema_eligible"),
    ("mech", "mechanism_claimed"), ("fldOK", "field_reference_valid"),
    ("cav", "caveated"), ("unsup", "unsupported_economic"),
    ("neut", "neutral_hypothesis"), ("idea", "idea_consistent"),
    ("desc", "description_compliant"),
)

# The columns that hold summed counts, so their total is a sum and not a count.
SUM_COLUMNS = {"requests", "assignments", "duplicate_raw", "duplicate_expanded",
               "repeated_references", "unused_assignments", "alias_chains",
               "accurate", "generic", "misleading", "invalid"}


def report_path(rows, path):
    subset = [r for r in rows if r["path"] == path]
    print(f"\n=== {path} ({len(subset)} alphas) ===")
    header = f"{'fixture':<22}" + "".join(f"{short:>6}" for short, _ in COLUMNS)
    print(header)
    for row in subset:
        cells = ""
        for _, key in COLUMNS:
            value = row[key]
            cells += f"{('1' if value else '0'):>6}" if isinstance(value, bool) else f"{value:>6}"
        print(f"{row['fixture']:<22}{cells}")
    for short, key in COLUMNS:
        values = [r[key] for r in subset]
        if key in SUM_COLUMNS:
            print(f"  {short}: {sum(values)}")
        else:
            print(f"  {short}: {sum(1 for v in values if v)}/{len(subset)}")
    latencies = [r["latency_median"] for r in subset if r["latency_median"]]
    print(f"  latency: {('UNMEASURED' if not latencies else f'median {statistics.median(latencies):.2f}s')}")


def main(argv):
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0] if __doc__ else None)
    parser.add_argument("--real", action="store_true",
                        help="run the project's local model for real (opt-in; needs authorization)")
    parser.add_argument("--repeats", type=int, default=1,
                        help="measured runs per fixture with --real (one warm-up is always run first)")
    parser.add_argument("--fixtures", nargs="*", help="only these fixture names")
    parser.add_argument("--show", nargs="*", help="print the readable output of these fixtures")
    args = parser.parse_args(argv)
    if args.real and args.repeats < 1:
        parser.error("--repeats must be at least 1")

    cases = [c for c in FIXTURES if not args.fixtures or c["name"] in args.fixtures]
    rows = []
    for case in cases:
        for path in ("B", "C"):
            if path == "C" and args.real:
                rows.append(evaluate(case, path))
            else:
                rows.append(evaluate(case, path, real=args.real, repeats=args.repeats))

    for path in ("B", "C"):
        report_path(rows, path)

    for name in args.show or (["repeated_subtree", "nested_repeated", "complex_aliases"]
                              if args.real else ["repeated_subtree", "complex_aliases"]):
        case = next(c for c in cases if c["name"] == name)
        for path in ("B", "C"):
            result = run_alpha(case, path, real=args.real, repeats=args.repeats)
            print(f"\n--- {name} / {path}: emitted ---\n{result['text']}")
        print(f"\n--- {name}: production rewrite ---")
        assignments, alpha = dedup_comparison(case)
        for a in assignments:
            print(f"{a.name} = {a.expression};")
        print(alpha)

    print(f"\nmodel under test: {MODEL}")
    print("A (legacy four-call baseline): UNAVAILABLE, see the report")
    if args.real:
        latencies = [r["latency_median"] for r in rows
                     if r["path"] == "B" and r["latency_median"]]
        print(f"real inference: {len(latencies)} measured alphas after one warm-up each, "
              f"median {statistics.median(latencies):.2f}s" if latencies
              else "real inference: ran, no latency recorded")
    else:
        print("real inference latency: UNMEASURED (no inference was run)")


if __name__ == "__main__":
    main(sys.argv[1:])
