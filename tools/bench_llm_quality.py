"""The quality side of the model choice: the texts themselves, side by side.

Throughput alone does not decide it. This prints what each configuration
actually produces for the same expressions — the three description parts and
the readable comment — so the shorter text can be read, not guessed at, and
the aliases the model supplied can be counted.

    uv run python tools/bench_llm_quality.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
from langchain_ollama import ChatOllama

import Functions.generation.expression_builder as eb
from Functions.catalog.data import CatalogBuilder
from Functions.generation.llm import description as desc
from Functions.generation.llm.builder import ReadableAlphaBuilder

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

CONFIGS = [
    ("shipped  desc=lfm3        read=qwen3.5", "lfm3:latest", None, "qwen3.5:0.8b", None),
    ("one      desc=qwen3.5     read=qwen3.5", "qwen3.5:0.8b", None, "qwen3.5:0.8b", None),
    ("one      desc=qwen3:0.6b  read=qwen3:0.6b", "qwen3:0.6b", None, "qwen3:0.6b", None),
    ("one      desc=qwen3:0.6b  read=qwen3:0.6b cap450",
     "qwen3:0.6b", 450, "qwen3:0.6b", 450),
]


def llm(model, cap):
    kwargs = {"model": model, "base_url": "http://localhost:11434",
              "temperature": 0.3, "reasoning": False}
    if cap:
        kwargs["num_predict"] = cap
    return ChatOllama(**kwargs)


def main():
    builder = CatalogBuilder(min_coverage=0.0, refetch_stale=False)
    b = eb.ExpressionBuilder(builder, POOL, [], 14, 2, 1)
    profiles = []
    while len(profiles) < 6:
        field_types, field_ids, scope, rows = b.draw_fields(3)
        if not field_ids:
            continue
        profiles.append(b.build(field_ids, field_types, field_meta=rows, scope=scope))

    for label, desc_model, desc_cap, read_model, read_cap in CONFIGS:
        dl = llm(desc_model, desc_cap)
        rl = llm(read_model, read_cap)
        print("=" * 78)
        print(label)
        print("=" * 78)
        det_desc = det_read = None
        for index, profile in enumerate(profiles[:3]):
            expression = profile["expression"]
            text = desc.explain(dl, expression, profile, OPERATORS)
            readable = ReadableAlphaBuilder.explain(rl, expression, profile, OPERATORS)
            if det_desc is None:
                det_desc = desc.explain(None, expression, profile, OPERATORS)
                det_read = ReadableAlphaBuilder.explain(None, expression, profile, OPERATORS)
            parts = desc.parse(text)
            print(f"\n--- sample {index} | {expression[:90]}")
            print(f"    desc fallback: {text == det_desc} | readable fallback: {readable == det_read}")
            print(f"    part lengths : "
                  + " ".join(f"{label_name.split()[0][:5]}={len(parts[label_name])}"
                             for label_name in desc.const.LABELS))
            print(f"    IDEA         : {parts[desc.const.IDEA][:400]}")
            print(f"    DATA         : {parts[desc.const.DATA][:300]}")
            print(f"    OPERATORS    : {parts[desc.const.OPERATORS][:300]}")
            comment = readable.split("*/")[0]
            print(f"    readable len : {len(readable)} (comment {len(comment)})")
            print(f"    comment      : {comment[:700]}")
        print()


if __name__ == "__main__":
    main()
