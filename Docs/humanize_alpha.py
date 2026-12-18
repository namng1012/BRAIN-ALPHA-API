"""Prototype: an LLM-written research note for one alpha, from its materials.

Standalone and outside the production path. It does not parse-rewrite, alias,
deduplicate or verify anything: the readable-alpha pipeline is untouched. It
reads the profile the `ExpressionBuilder` already produces, extracts the
material the catalog holds, and asks the model to write five prose fields
directly from that material.

Phase 1 runs no inference by default: without `--infer` the script prints the
exact payload the model would receive. With `--infer` it makes one structured
request with the existing local model.

Usage:
    uv run ./Docs/humanize_alpha.py --expression "group_rank(ts_zscore(subtract(close, vwap), 60), subindustry)"
    uv run ./Docs/humanize_alpha.py --expression "..." --infer
"""

import argparse
import json
import re
import sys

# Run as `uv run ./Docs/humanize_alpha.py`, this file's folder is sys.path[0],
# not the repository root, so `Functions` would not be importable; the folder
# itself is added so the sibling `Docs/print.py` is importable too.
_DOCS = __import__("pathlib").Path(__file__).resolve().parent
sys.path.insert(0, str(_DOCS.parent))
sys.path.insert(0, str(_DOCS))

# `Docs/print.py` already builds a profile from an expression and the cached
# catalog; it is a sibling script, so it is imported rather than copied.
from print import profile_of  # noqa: E402
from pydantic import BaseModel, ConfigDict, Field  # noqa: E402

from Functions import constants as const  # noqa: E402
from Functions.catalog.operator_table import OperatorTable  # noqa: E402
from Functions.catalog.snapshot_cache import CatalogCache  # noqa: E402
from Functions.generation.llm import description, readable  # noqa: E402
from Functions.generation.llm.deadline import Deadline  # noqa: E402
from Functions.generation.llm.models import REQUEST_TIMEOUT_SECONDS, TEMPERATURE, local_llm  # noqa: E402

# The same part limits the production text uses, plus the comment's own.
LIMITS = {
    "hypothesis": 400,
    "implementation": 700,
    "idea": const.PART_LIMIT,
    "data_rationale": const.PART_LIMIT,
    "operator_rationale": const.PART_LIMIT,
}

# One answer of five prose fields is longer than the plan's small JSON, but
# it is still a fraction of the model default (512).
NUM_PREDICT = 900

class Humanization(BaseModel):
    """The five prose fields the model writes from the materials."""

    model_config = ConfigDict(extra="forbid")

    hypothesis: str = Field(description="1-2 sentences naming a possible economic mechanism.")
    implementation: str = Field(description="What the expression computes, from the outermost call inwards.")
    idea: str = Field(description="The research idea behind the signal, as a hypothesis.")
    data_rationale: str = Field(description="Why these fields, in economic terms.")
    operator_rationale: str = Field(description="What the operators do to the signal, and where.")


# ---------------------------------------------------------------------------
# Material extraction
# ---------------------------------------------------------------------------

def _field_material(profile):
    """Every field the expression reads, once, with the catalog context it has.

    The profile already carries the ten `DRAW_COLUMNS` (see
    `Functions/catalog/data.py:45`). A field read twice by the expression is
    one entry here: the material describes the quantity, not the occurrence.
    """
    fields = {}
    for record in profile.get("data", {}).get("fields", []):
        fieldid = str(record.get("fieldid", ""))
        if not fieldid or fieldid in fields:
            continue
        fields[fieldid] = {
            "fieldid": fieldid,
            "type": str(record.get("type", "") or ""),
            "description": str(record.get("field_description", "") or ""),
            "dataset": str(record.get("datasetname", "") or ""),
            "datasetid": str(record.get("datasetid", "") or ""),
            "category": str(record.get("categoryname", "") or ""),
            "categoryid": str(record.get("categoryid", "") or ""),
            "subcategory": str(record.get("subcategoryname", "") or ""),
            "subcategoryid": str(record.get("subcategoryid", "") or ""),
            "value_score": record.get("dataset_valueScore"),
        }
    return list(fields.values())


def dataset_material(snapshot, datasetids):
    """The dataset descriptions of `datasetids`, when the archive stores them.

    `dataset_description` is fetched from `/datasets` but is not in
    `DRAW_COLUMNS`, so it never enters the production profile. It is read here
    from the snapshot columns themselves: a scope archive that does not store
    it yields nothing, and the draw, the sampling and the profile contract are
    unchanged either way.
    """
    if snapshot is None or "dataset_description" not in snapshot.columns:
        return []
    ids = snapshot.column("datasetid")
    names = snapshot.column("datasetname")
    descriptions = snapshot.column("dataset_description")
    wanted = {str(datasetid) for datasetid in datasetids if datasetid}
    found = {}
    for position, datasetid in enumerate(ids):
        datasetid = str(datasetid)
        description = str(descriptions[position] or "")
        if datasetid in wanted and datasetid not in found and description:
            found[datasetid] = {
                "datasetid": datasetid,
                "datasetname": str(names[position]),
                "description": description,
            }
    return list(found.values())


def materials(profile, operators, expression=None, snapshot=None):
    """Everything the catalog and the AST say about one alpha, without repeats.

    Field records come from the profile; operator DOCUMENTATION from the
    operator table, one record per distinct operator, because a definition
    repeated per call is noise. What is not deduplicated is the computation:
    `calls` lists every occurrence of the operator, in the order the AST reads
    them, with its operands, its parameters and the role each parameter has.
    Two `ts_zscore` calls with different windows are two entries of `calls` and
    one entry of `operators`.

    Scope, group and the original expression are included, and dataset
    descriptions only when a snapshot that stores them is given.
    """
    expression = expression or profile.get("expression", "")
    root = readable.FastExprParser(expression).parse()
    # The shared fact representation: the same one the production readable form
    # builds, so the material is what the pipeline already says about the alpha.
    facts = readable.semantic_facts(root, expression, profile, operators)

    levels = {}
    for level, names in profile.get("levels", {}).items():
        for name in names or {}:
            levels.setdefault(str(name), level)

    signatures = readable.signature_parameters(operators)
    definitions = {
        str(row.get("name", "")): str(row.get("description", "") or "")
        for row in readable.operator_rows(operators)
    }
    # One record per occurrence, from the steps the AST already produced: the
    # operands are the ones written in the expression, and the parameters keep
    # the role the operator signature gives them.
    occurrences = {}
    for step in facts["steps"]:
        occurrences.setdefault(step["operator"], []).append({
            "operands": [
                operand.get("name") or operand.get("text") or operand.get("operator", "")
                for operand in step["operands"]
            ],
            "parameters": step["parameters"],
            "parameters_classified": step["parameters_classified"],
            "windows": step["windows"],
        })
    operator_records = [
        {
            "name": record["operator"],
            "level": levels.get(record["operator"], ""),
            "calls": record["calls"],
            "signature": f"{record['operator']}({', '.join(signatures.get(record['operator'], []))})",
            "description": definitions.get(record["operator"], ""),
            "computations": occurrences.get(record["operator"], []),
        }
        for record in facts["operators"]
    ]

    group = profile.get("data", {}).get("group")
    fields = _field_material(profile)
    return {
        "scope": dict(profile.get("scope", {})),
        "expression": expression,
        "fields": fields,
        "group": None if not group else {
            "fieldid": str(group.get("fieldid", "")),
            "type": str(group.get("type", "") or ""),
            "description": str(group.get("field_description", "") or ""),
        },
        "operators": operator_records,
        "datasets": dataset_material(snapshot, [f["datasetid"] for f in fields]),
    }


def payload(material):
    """The input of the request: the materials, the required fields, the limits."""
    return {
        "materials": material,
        "required_fields": list(Humanization.model_fields),
        "character_limits": LIMITS,
    }


# ---------------------------------------------------------------------------
# The request
# ---------------------------------------------------------------------------

PROMPT = """You are a financial research writer. You write the note that accompanies a
quantitative alpha: what it computes, the economic idea it might capture, and why its
data and its operators belong in it.

Input: JSON with `materials` (the expression, its scope, the fields it reads with their
catalog context, the group field, the operators with their level, calls, signature and
platform description, each operator's `computations` — every occurrence with its
operands, its parameters and the window each parameter fills — and the dataset context
when available), `required_fields` and `character_limits`.

Write all five fields, each within its limit:
- hypothesis: 1 or 2 sentences naming a possible economic mechanism, in your own words.
- implementation: what the expression computes, from the outermost call inwards, in 3 to 6 sentences.
- idea: the research idea behind the signal, framed as a hypothesis.
- data_rationale: why these fields belong together, in economic terms.
- operator_rationale: what each operator does to the signal and where it sits.

Rules:
- Write prose, not metadata: name the quantity a field stands for instead of pasting the
  vendor sentence, and never dump operator documentation.
- Do not open with a generic sentence ("This alpha combines ..."), do not list field ids
  mechanically, and do not repeat a disclaimer in every field.
- Speculation is allowed and expected, but mark it as speculation. Never claim a measured
  backtest result, a sharpe, a return or a finding.
- If the material does not establish something, say so briefly rather than inventing it.
  Use only the fields and operators that appear in the materials.
- Do not write FASTEXPR, assignments or code. Never modify the expression.
"""


def humanize(llm, material, deadline=None):
    """One structured request, then the presentation checks.

    The schema is the five fields of `Humanization`; the task copy carries the
    temperature and the output budget instead of the shared instance, so the
    global model configuration is not touched. `timeout` must be set on the
    client the copy shares (`local_llm(timeout=REQUEST_TIMEOUT_SECONDS)`): the
    copy keeps the same HTTP client, and `Deadline` is a cooperative budget,
    not a wall-clock bound on one request.

    An empty, truncated or interrupted answer raises: `Deadline.ask` accepts a
    structured answer only after the whole response text was re-validated
    (`_complete_structured`), so a prefix of the JSON is never used as the note.
    """
    task = llm.model_copy(update={
        "temperature": TEMPERATURE,
        "num_predict": NUM_PREDICT,
    }).with_structured_output(Humanization, include_raw=True)
    answer = (deadline or Deadline()).ask(task, [
        ("system", PROMPT),
        ("human", "Return the JSON object. Input:\n"
            + json.dumps(payload(material), default=str, separators=(",", ":"))),
    ])
    note = answer["parsed"]
    issues = problems(note) + unsafe(note)
    if issues:
        raise ValueError("; ".join(issues))
    return note


# ---------------------------------------------------------------------------
# Presentation checks (lightweight, no semantic verification)
# ---------------------------------------------------------------------------

# Sentence fragments of the instructions. An answer that contains one has
# echoed the prompt instead of writing the note.
ECHO_MARKERS = (
    "you are a financial research writer",
    "write all five fields",
    "do not write fastexpr",
    "character_limits",
    "required_fields",
)


def problems(note):
    """What is wrong with the presentation of `note`: empty, long, echoed, code.

    Not a check of the economics: a speculative sentence cannot be verified
    and is not meant to be. These are the failures a reader sees at once.
    """
    issues = []
    for name, limit in LIMITS.items():
        text = (getattr(note, name, "") or "").strip()
        if not text:
            issues.append(f"{name}: empty")
            continue
        if len(text) > limit:
            issues.append(f"{name}: {len(text)} characters, over {limit}")
        lowered = text.lower()
        for marker in ECHO_MARKERS:
            if marker in lowered:
                issues.append(f"{name}: echoes the prompt ({marker!r})")
        if re.search(r"\b[a-z_]\w*\s*=\s*[a-z_]\w*\(", text) or text.rstrip().endswith(";"):
            issues.append(f"{name}: looks like FASTEXPR, not prose")
    return issues


def unsafe(note):
    """What could escape the comment boundary or smuggle executable text.

    Presentation only, and exactly three things are refused:
    - a comment terminator (`*/`), which would end the block early and turn the
      rest of the prose into expression text;
    - a comment opener (`/*`), which would nest a block the platform may not
      read back;
    - a code fence, or a line that parses as FASTEXPR on its own, which is
      executable text inside a comment that is meant to be prose.

    A single `()` pair with an operator name is prose a researcher writes
    ("rank of the spread"); only a line that the project's own parser accepts
    as a complete expression is refused. The policy is explicit rather than
    clever: anything else is left to the reader.
    """
    issues = []
    labels = ("HYPOTHESIS", "IMPLEMENTATION", "HINT TO TEST") + const.LABELS
    for name in LIMITS:
        text = (getattr(note, name, "") or "")
        for marker, reason in (("*/", "comment terminator"), ("/*", "comment opener"), ("```", "code fence")):
            if marker in text:
                issues.append(f"{name}: contains a {reason} ({marker!r})")
        for line in text.splitlines():
            stripped = line.strip()
            if any(stripped.upper().startswith(label.upper() + ":") for label in labels):
                issues.append(f"{name}: contains a section label ({stripped[:40]!r})")
                continue
            candidate = stripped.rstrip(";")
            if not candidate or "(" not in candidate:
                continue
            try:
                readable.FastExprParser(candidate).parse()
            except readable.ParseError:
                continue
            issues.append(f"{name}: line parses as FASTEXPR ({candidate[:40]!r})")
    return issues


def comment(note, expression):
    """The note as the C-style comment, serialized by the production writer.

    The expression travels in the block unchanged and unaliased: this layer
    never rewrites it, so there is no assignment to verify.
    """
    alpha = readable.ReadableAlpha(
        hypothesis=note.hypothesis,
        implementation=note.implementation,
        hint="",
        assignments=[],
        alpha=expression,
    )
    return readable.format_output(alpha)


def description_text(note):
    """The three-line description of the note, in the platform's template."""
    return description.render({
        const.IDEA: note.idea,
        const.DATA: note.data_rationale,
        const.OPERATORS: note.operator_rationale,
    })


# ---------------------------------------------------------------------------

def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("expression", help="the FASTEXPR to write a note for")
    parser.add_argument("--scope", default="ASI")
    parser.add_argument("--delay", type=int, default=1)
    parser.add_argument("--universe", default="MINVOL1M")
    parser.add_argument("--no-dataset-description", action="store_true")
    parser.add_argument("--infer", action="store_true",
                        help="make the one structured request (Phase 2); "
                             "without it the payload is printed")
    args = parser.parse_args(argv)

    scope = {"region": args.scope, "delay": args.delay, "universe": args.universe}
    profile = profile_of(args.expression, scope)
    operators = OperatorTable.load()
    snapshot = (
        None if args.no_dataset_description
        else CatalogCache().open(scope, "MATRIX")
    )
    material = materials(profile, operators, args.expression, snapshot=snapshot)
    text = json.dumps(payload(material), indent=2, default=str)

    if not args.infer:
        print(text)
        print(f"\nmaterials: {len(text)} characters, roughly {len(text) // 4} tokens")
        return

    note = humanize(
        local_llm(timeout=REQUEST_TIMEOUT_SECONDS), material,
        Deadline(const.LLM_ALPHA_DEADLINE_SECONDS),
    )
    print(comment(note, args.expression))
    print()
    print(description_text(note))


if __name__ == "__main__":
    main(sys.argv[1:])
