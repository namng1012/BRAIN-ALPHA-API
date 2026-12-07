"""Which request parameters keep the text equivalent, and how fast are they?

The gate is strict: the model's answer must fill every part, the fallback
deterministic text must NOT be used, and the result must still parse and
verify. A parameter that breaks any of those is rejected, however fast it is.

    uv run python tools/bench_llm_equiv.py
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
from Functions.generation.llm import readable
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


def make_llm(model, num_predict=None, num_ctx=None):
    kwargs = {"model": model, "base_url": "http://localhost:11434",
              "temperature": 0.3, "reasoning": False}
    if num_predict is not None:
        kwargs["num_predict"] = num_predict
    if num_ctx is not None:
        kwargs["num_ctx"] = num_ctx
    return ChatOllama(**kwargs)


def check_description(llm, expression, profile):
    """The strict gate for the description: every part from the model, no fallback."""
    payload = desc.build_payload(expression, profile, OPERATORS)
    raw = llm.invoke([
        ("system", const.DESCRIPTION_PROMPT),
        ("human", "Return the three labelled lines. Input:\n"
         + json.dumps(payload, default=str, separators=(",", ":"))),
    ]).content
    parts = desc.parse(raw)
    cleaned = {label: desc._clean(parts[label]) for label in const.LABELS}
    fallback = {
        const.IDEA: desc.deterministic_idea(profile),
        const.DATA: desc.deterministic_data(profile),
        const.OPERATORS: desc.deterministic_operators(profile, OPERATORS),
    }
    missing = [label for label in const.LABELS if not cleaned[label]]
    used_fallback = [label for label in const.LABELS
                     if cleaned[label] == fallback[label] and cleaned[label]]
    over = [label for label in const.LABELS if len(cleaned[label]) > const.PART_LIMIT]
    return {
        "ok": not missing and not used_fallback and not over,
        "missing": missing,
        "fallback": used_fallback,
        "over_limit": over,
        "lengths": {label: len(cleaned[label]) for label in const.LABELS},
    }


def check_readable(llm, expression, profile):
    """The strict gate for the readable form: it must verify, and keep its prose."""
    try:
        out = ReadableAlphaBuilder.explain(llm, expression, profile, OPERATORS)
    except Exception as error:
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}
    has_hypothesis = "HYPOTHESIS" in out
    has_implementation = "IMPLEMENTATION" in out
    return {"ok": has_hypothesis and has_implementation,
            "length": len(out),
            "has_hypothesis": has_hypothesis,
            "has_implementation": has_implementation}


def bench(model, num_predict, pairs, label):
    llm = make_llm(model, num_predict)
    t0 = time.perf_counter()
    desc_results = [check_description(llm, e, p) for e, p in pairs]
    desc_ms = (time.perf_counter() - t0) / len(pairs) * 1000
    t0 = time.perf_counter()
    read_results = [check_readable(llm, e, p) for e, p in pairs]
    read_ms = (time.perf_counter() - t0) / len(pairs) * 1000

    desc_bad = [r for r in desc_results if not r["ok"]]
    read_bad = [r for r in read_results if not r["ok"]]
    mean_len = sum(sum(r["lengths"].values()) for r in desc_results) / (
        len(desc_results) * len(const.LABELS))
    print(f"{label:44s} desc {desc_ms:7.0f} ms | read {read_ms:7.0f} ms "
          f"| total {desc_ms + read_ms:7.0f} ms | mean part {mean_len:5.0f} ch "
          f"| FAIL desc {len(desc_bad)}/{len(pairs)} read {len(read_bad)}/{len(pairs)}")
    if desc_bad:
        first = desc_bad[0]
        print(f"      desc problem: missing={first['missing']} "
              f"fallback={first['fallback']} over={first['over_limit']}")
    if read_bad:
        print(f"      read problem: {first.get('error', first)}")
    return desc_ms + read_ms, len(desc_bad) + len(read_bad)


def main():
    pairs = samples(5)
    print(f"{len(pairs)} sample expressions\n")
    print("=== baseline (as shipped: no num_predict) ===")
    bench("lfm3:latest", None, pairs, "description model lfm3:latest")
    bench("qwen3.5:0.8b", None, pairs, "readable model qwen3.5:0.8b")

    print("\n=== num_predict sweep ===")
    for model in ("lfm3:latest", "qwen3.5:0.8b"):
        for cap in (600, 400, 300, 250, 200):
            bench(model, cap, pairs, f"{model} num_predict={cap}")

    print("\n=== smaller model for the description ===")
    for model in ("qwen3:0.6b",):
        bench(model, None, pairs, f"description model {model}")
        for cap in (400, 300):
            bench(model, cap, pairs, f"{model} num_predict={cap}")


if __name__ == "__main__":
    main()
