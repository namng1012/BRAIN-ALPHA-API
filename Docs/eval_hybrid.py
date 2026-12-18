"""Phase 2 Round 2 (reopened): the 20/80 hybrid, three models on eight fixtures.

The architecture the operator revised: fixtures supply compact writing
material, the model writes the five prose fields. This harness runs the same
material, the same prompt and the same structured-output requirement through
the three candidate models, one request per fixture, no retries:

    LFM2.5-230M   hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M
    Gemma3-270M   gemma3:270m
    Qwen3-0.6B    qwen3:0.6b
    Qwen3.5-0.8B  qwen3.5:0.8b

LFM2.5-1.2B is excluded. A: the deterministic composer of `fixture_humanization`
is run on the same fixture for the baseline, no inference.

Usage:
    uv run ./Docs/eval_hybrid.py                 # A and all three models
    uv run ./Docs/eval_hybrid.py B             # one model by short name
    uv run ./Docs/eval_hybrid.py A             # deterministic only

Results: `Docs/research/results/humanization-phase2-r2-hybrid.json`.
"""

import json
import sys
import time

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))

import fixture_humanization as fh  # noqa: E402
import humanize_alpha as hz  # noqa: E402
from eval_humanization import FIXTURES, SCOPE, baseline, profile_for  # noqa: E402

from Functions import constants as const  # noqa: E402
from Functions.catalog.operator_table import OperatorTable  # noqa: E402
from Functions.catalog.snapshot_cache import CatalogCache  # noqa: E402
from Functions.generation.llm import readable  # noqa: E402
from Functions.generation.llm.deadline import Deadline  # noqa: E402
from Functions.generation.llm.models import BASE_URL, local_llm  # noqa: E402

OUTPUT = (__import__("pathlib").Path(__file__).resolve().parent
          / "research/results/humanization-phase2-r2-hybrid.json")

# The three models, exactly. Temperature and context are the shared defaults
# already in `models.py` (0.6, 8192); the output budget and thinking flag are
# the Round 2 settings.
MODELS = {
    "LFM": "hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M",
    "GEMMA": "gemma3:270m",
    "QWEN": "qwen3:0.6b",
    "QWEN35": "qwen3.5:0.8b",
}
NUM_PREDICT = 900

HYBRID_PROMPT = """You are a financial research writer. From the compact brief below, write
the note that accompanies one quantitative alpha: what it computes, the economic idea it
might capture, and why its data and its operators belong in it.

The brief is small on purpose. `fields` gives each field with its catalog meaning;
`computation` lists every operator call in the order the AST applies it, with its
operands, its parameters and the window each parameter fills; `compatible_hypotheses`
are economic readings Python already checked against the structure; `framing` records
what the data and the tree shape suggest.

Write all five fields:
- hypothesis: 1 or 2 sentences naming a possible economic mechanism, in your own words.
- implementation: what the expression computes, from the outermost call inwards.
- idea: the economic hypothesis, the expected signal direction, and the market
  mechanism it could exploit, framed as a hypothesis.
- data_rationale: what the selected data represents and why it matters here.
- operator_rationale: how the operators turn that data into the final signal.

The three description fields (idea, data_rationale, operator_rationale) must hold MORE
than 100 words together, 130 to 180 preferred, each with expression-specific content.

Rules:
- Use only the fields, operators, operands and windows in the brief. Never invent one.
- Keep temporal operators (along time, per instrument) apart from cross-sectional ones
  (across instruments at one date).
- Creative economic hypotheses are welcome; mark them as hypotheses. Never claim a
  measured return, a sharpe or a backtest finding.
- Write prose, not metadata: do not paste the brief, do not echo these instructions,
  do not dump operator documentation, do not repeat one disclaimer in every field.
- Do not write FASTEXPR, assignments or code."""


def model_llm(name):
    """The shared client, pointed at one candidate model.

    Only the model name changes: temperature, context and the client are the
    project's own. The model field is replaced on the instance, so neither
    `models.py` nor any global Ollama configuration is touched.
    """
    llm = local_llm()
    llm.model = MODELS[name]
    llm.num_predict = NUM_PREDICT
    if name.startswith("QWEN"):
        llm.reasoning = False  # thinking is a Qwen feature; others have none
    return llm


def hybrid(llm, brief, deadline=None, record=None):
    """One structured request for the five fields, then the presentation checks."""
    task = llm.with_structured_output(hz.Humanization, include_raw=True)
    answer = (deadline or Deadline()).ask(task, [
        ("system", HYBRID_PROMPT),
        ("human", "Write the note. Brief:\n"
            + json.dumps(brief, default=str, separators=(",", ":"))),
    ])
    raw = answer.get("raw")
    if record is not None:
        record.update({
            "raw": getattr(raw, "content", "") or "",
            "metadata": dict(getattr(raw, "response_metadata", None) or {}),
            "usage": dict(getattr(raw, "usage_metadata", None) or {}) or None,
        })
    note = answer.get("parsed")
    if note is None:
        raise ValueError("no structured answer")
    issues = hz.problems(note) + hz.unsafe(note)
    if issues:
        raise ValueError("; ".join(issues))
    return note


def resident():
    """The models the server keeps loaded, from its own process list."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"{BASE_URL}/api/ps", timeout=3) as response:
            return [
                {"name": entry["name"], "size": entry["size"],
                 "size_vram": entry.get("size_vram"), "expires_at": entry.get("expires_at")}
                for entry in json.load(response).get("models", [])
            ]
    except Exception as error:  # the server may be down: that is a measurement, not a crash
        return [{"error": f"{type(error).__name__}: {error}"}]


def evict(name):
    """Release one model after its fixtures, so the next model loads alone."""
    import urllib.request
    body = json.dumps({"model": MODELS[name], "keep_alive": 0}).encode()
    request = urllib.request.Request(f"{BASE_URL}/api/generate", data=body,
                                     headers={"Content-Type": "application/json"})
    urllib.request.urlopen(request, timeout=30).read()
    for _ in range(60):
        if not any(entry.get("name") == MODELS[name] for entry in resident()):
            return True
        time.sleep(0.5)
    return False


def main(argv):
    wanted = {arg.upper() for arg in argv} or {"A", "LFM", "GEMMA", "QWEN", "QWEN35"}
    operators = OperatorTable.load()
    snapshot = CatalogCache().open(SCOPE, "MATRIX")
    results = []
    for index, (name, expression, purpose) in enumerate(FIXTURES, start=1):
        profile = profile_for(name, expression)
        material = hz.materials(profile, operators, expression, snapshot=snapshot)
        root = readable.FastExprParser(expression).parse()
        facts = readable.semantic_facts(root, expression, profile, operators)
        brief = fh.brief(material, facts)
        base_comment, base_description = baseline(expression, profile, operators)
        record = {"index": index, "name": name, "expression": expression, "purpose": purpose,
                  "brief": brief, "brief_characters": len(json.dumps(brief, default=str)),
                  "baseline_comment": base_comment, "baseline_description": base_description}
        if "A" in wanted:
            note, chosen = fh.compose(material, facts)
            record["A"] = {"comment": hz.comment(note, expression),
                           "description": hz.description_text(note),
                           "words": fh_words(note), "chosen": chosen}
        for short in ("LFM", "GEMMA", "QWEN", "QWEN35"):
            if short not in wanted:
                continue
            llm = model_llm(short)
            capture = {}
            started = time.monotonic()
            try:
                note = hybrid(llm, brief, Deadline(const.LLM_ALPHA_DEADLINE_SECONDS),
                              record=capture)
                entry = {"status": "ok", "comment": hz.comment(note, expression),
                         "description": hz.description_text(note),
                         "note": note.model_dump(), "words": fh_words(note),
                         "section_words": {field: len(getattr(note, field).split())
                                           for field in hz.DESCRIPTION_FIELDS}}
            except Exception as error:
                entry = {"status": "failed", "error": f"{type(error).__name__}: {error}"}
            entry["latency_seconds"] = round(time.monotonic() - started, 2)
            entry.update({key: capture.get(key) for key in ("raw", "metadata", "usage")})
            entry["resident_after"] = resident()
            record[short] = entry
        results.append(record)
        print(f"\n## Fixture {index}: {name}  `{expression}`")
        for short in ("A", "LFM", "GEMMA", "QWEN", "QWEN35"):
            if short not in record:
                continue
            entry = record[short]
            if short == "A":
                print(f"\nA. composer ({entry['words']} words, mechanism {entry['chosen']['mechanism']}):"
                      f"\n```text\n{entry['description']}\n```")
            elif entry["status"] == "ok":
                metadata = entry.get("metadata") or {}
                print(f"\n{short} ({entry['words']} words, {entry['latency_seconds']} s, "
                      f"{metadata.get('prompt_eval_count')} in / {metadata.get('eval_count')} out):"
                      f"\n```text\n{entry['description']}\n```")
            else:
                print(f"\n{short} FAILED ({entry['latency_seconds']} s): {entry['error']}")
        if any(short in record for short in ("LFM", "GEMMA", "QWEN", "QWEN35")):
            print(f"\nresident: {[entry.get('name') for entry in resident()]}")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(results, indent=2, ensure_ascii=False))
    print(f"\nwritten: {OUTPUT.relative_to(OUTPUT.parents[3])}")
    for short in ("LFM", "GEMMA", "QWEN", "QWEN35"):
        if short in wanted:
            evict(short)


def fh_words(note):
    """Words of the three description sections, labels excluded."""
    return sum(len(getattr(note, name).split()) for name in hz.DESCRIPTION_FIELDS)


if __name__ == "__main__":
    main(sys.argv[1:])
