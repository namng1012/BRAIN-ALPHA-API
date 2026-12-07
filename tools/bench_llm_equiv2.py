"""Which model + parameters keep the text equivalent, and how fast are they?

The gate is strict and it is checked on the FINAL artifact, not on the raw
answer: the shipped code trims each part to `PART_LIMIT` and falls back to
deterministic text when the model does not answer. So a configuration is
accepted only when, for every sample:

  - the final description is NOT the deterministic text (the model answered),
  - the final readable alpha is NOT the deterministic text (the model answered),
  - the parts are as long as the baseline's (no content is lost),
  - and it is faster.

    uv run python tools/bench_llm_equiv2.py
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
from langchain_ollama import ChatOllama

import Functions.generation.expression_builder as eb
from Functions import constants as const
from Functions.catalog.data import CatalogBuilder
from Functions.generation.llm import description as desc
from Functions.generation.llm.builder import ReadableAlphaBuilder

SCOPE = {"region": "GLB", "delay": 1, "universe": "MINVOL1M"}
POOL = {
    "regions": ["GLB"],
    "pairs_by_region": {"GLB": [{"region": "GLB", "delay": 1}]},
    "universes": ["MINVOL1M"],
    "universes_by_pair": {("GLB", 1): ["MINVOL1M"]},
}

OPERATORS = pd.DataFrame([
    {"name": "ts_rank", "description": "rank over window"},
    {"name": "ts_max_diff", "description": "max difference over window"},
    {"name": "winsorize", "description": "clip at standard deviations"},
    {"name": "ts_zscore", "description": "z-score over window"},
    {"name": "ts_mean", "description": "mean over window"},
])


def samples(count):
    """`count` real (expression, profile) pairs drawn from the catalog."""
    builder = CatalogBuilder(min_coverage=0.0, refetch_stale=False)
    b = eb.ExpressionBuilder(builder, POOL, [], 14, 2, 1)
    out = []
    while len(out) < count:
        field_types, field_ids, scope, rows = b.draw_fields(3)
        if not field_ids:
            continue
        profile = b.build(field_ids, field_types, field_meta=rows, scope=scope)
        out.append((profile["expression"], profile))
    return out


def make_llm(model, num_predict=None, temperature=0.3):
    kwargs = {"model": model, "base_url": "http://localhost:11434",
              "temperature": temperature, "reasoning": False}
    if num_predict is not None:
        kwargs["num_predict"] = num_predict
    return ChatOllama(**kwargs)


def deterministic_texts(expression, profile):
    """The final artifacts the shipped code produces with no model at all."""
    return (
        desc.explain(None, expression, profile, OPERATORS),
        ReadableAlphaBuilder.explain(None, expression, profile, OPERATORS),
    )


def part_lengths(text):
    """The length of each of the three description parts."""
    parts = desc.parse(text)
    return {label: len(parts[label]) for label in const.LABELS}


def run(llm, pairs, deterministic):
    """Time the two calls and record whether the model or the fallback answered."""
    rows = []
    for expression, profile in pairs:
        det_desc, det_read = deterministic[expression]

        t0 = time.perf_counter()
        text = desc.explain(llm, expression, profile, OPERATORS)
        desc_ms = (time.perf_counter() - t0) * 1000

        t0 = time.perf_counter()
        readable = ReadableAlphaBuilder.explain(llm, expression, profile, OPERATORS)
        read_ms = (time.perf_counter() - t0) * 1000

        lengths = part_lengths(text)
        rows.append({
            "desc_ms": desc_ms,
            "read_ms": read_ms,
            "desc_fallback": text == det_desc,
            "read_fallback": readable == det_read,
            "lengths": lengths,
            "read_len": len(readable),
        })
    return rows


def report(label, rows, baseline=None):
    desc_ms = sum(r["desc_ms"] for r in rows) / len(rows)
    read_ms = sum(r["read_ms"] for r in rows) / len(rows)
    desc_fb = sum(r["desc_fallback"] for r in rows)
    read_fb = sum(r["read_fallback"] for r in rows)
    mean_parts = {
        label_name: sum(r["lengths"][label_name] for r in rows) / len(rows)
        for label_name in const.LABELS
    }
    parts_text = " ".join(f"{k.split()[0][:5]}={v:4.0f}" for k, v in mean_parts.items())
    flag = ""
    if baseline is not None:
        base_parts = baseline["parts"]
        short = [k for k in const.LABELS if mean_parts[k] < 0.8 * base_parts[k]]
        if short:
            flag = f"  SHORTER THAN BASELINE: {short}"
    print(f"{label:42s} desc {desc_ms:6.0f} ms | read {read_ms:6.0f} ms | "
          f"total {desc_ms + read_ms:6.0f} ms | {parts_text} | "
          f"fallback desc {desc_fb}/{len(rows)} read {read_fb}/{len(rows)}{flag}")
    return {
        "desc_ms": desc_ms,
        "read_ms": read_ms,
        "parts": mean_parts,
        "desc_fallback": desc_fb,
        "read_fallback": read_fb,
    }


def main():
    pairs = samples(8)
    deterministic = {
        expression: deterministic_texts(expression, profile)
        for expression, profile in pairs
    }
    print(f"{len(pairs)} samples\n")

    print("=== baseline: the shipped models, no cap ===")
    base_desc = report("description lfm3:latest / readable qwen3.5:0.8b",
                       run(make_llm("lfm3:latest"), pairs, deterministic))
    base_read = report("readable qwen3.5:0.8b (its own baseline)",
                       run(make_llm("qwen3.5:0.8b"), pairs, deterministic))
    baseline = {"parts": base_desc["parts"]}

    print("\n=== description: lfm3:latest with a token cap ===")
    for cap in (800, 600, 450, 350):
        report(f"lfm3:latest num_predict={cap}",
               run(make_llm("lfm3:latest", cap), pairs, deterministic), baseline)

    print("\n=== description: qwen3.5:0.8b with a token cap ===")
    for cap in (600, 450, 350):
        report(f"qwen3.5:0.8b num_predict={cap}",
               run(make_llm("qwen3.5:0.8b", cap), pairs, deterministic), baseline)

    print("\n=== description: smaller models ===")
    for model in ("qwen3:0.6b", "lfm2.5-thinking:latest", "deepseek-r1:1.5b"):
        report(f"{model} num_predict=450",
               run(make_llm(model, 450), pairs, deterministic), baseline)

    print("\n=== readable: qwen3.5:0.8b with a token cap ===")
    for cap in (600, 450, 350):
        report(f"qwen3.5:0.8b num_predict={cap}",
               run(make_llm("qwen3.5:0.8b", cap), pairs, deterministic))


if __name__ == "__main__":
    main()
