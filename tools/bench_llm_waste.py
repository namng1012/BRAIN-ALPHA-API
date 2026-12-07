"""Does the description model actually contribute, or is its answer discarded?

The HTTP probe showed `lfm3` spending 3 659 generated tokens on a thinking
trace and returning an EMPTY content. If the project discards that answer and
falls back to the deterministic text, then the whole call is wasted time.

    uv run python tools/bench_llm_waste.py
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

import Functions.generation.expression_builder as eb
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
])


def main():
    from langchain_ollama import ChatOllama

    builder = CatalogBuilder(min_coverage=0.0, refetch_stale=False)
    b = eb.ExpressionBuilder(builder, POOL, [], 14, 2, 1)
    field_types, field_ids, scope, rows = b.draw_fields(3)
    profile = b.build(field_ids, field_types, field_meta=rows, scope=scope)
    expression = profile["expression"]

    llm = ChatOllama(model="qwen3.5:0.8b", base_url="http://localhost:11434",
                     temperature=0.3, reasoning=False)
    dllm = ChatOllama(model="lfm3:latest", base_url="http://localhost:11434",
                      temperature=0.3, reasoning=False)

    print(f"expression: {expression}\n")

    # --- the description call, as the project makes it -----------------------
    t0 = time.perf_counter()
    raw = dllm.invoke([
        ("system", __import__("Functions.constants", fromlist=["x"]).DESCRIPTION_PROMPT),
        ("human", "Return the three labelled lines. Input:\n"
         + __import__("json").dumps(desc.build_payload(expression, profile, OPERATORS),
                                    default=str, separators=(",", ":"))),
    ]).content
    dt = time.perf_counter() - t0
    print(f"description call: {dt * 1000:.0f} ms")
    print(f"raw content: {len(raw or '')} chars -> {repr(raw)[:200]}\n")

    parts = desc.parse(raw)
    for label, body in parts.items():
        print(f"  parsed {label!r}: {len(body)} chars")
    filled = any(parts[label] for label in parts)
    print(f"\n  => the model contributed: {filled}")

    # --- what the project ends up with --------------------------------------
    final = desc.explain(dllm, expression, profile, OPERATORS)
    print(f"\nfinal description:\n{final}\n")
    print(f"  model text present in the final text: "
          f"{any(desc.parse(raw)[l] and desc.parse(raw)[l] in final for l in desc.parse(raw))}")

    # --- the readable call ---------------------------------------------------
    t0 = time.perf_counter()
    readable_out = ReadableAlphaBuilder.explain(llm, expression, profile, OPERATORS)
    dt = time.perf_counter() - t0
    print(f"\nreadable call: {dt * 1000:.0f} ms")
    print(readable_out[:600])


if __name__ == "__main__":
    main()
