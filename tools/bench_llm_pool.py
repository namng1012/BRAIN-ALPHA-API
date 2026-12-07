"""How fast are the two calls per alpha, under the real worker pool?

The single-call latency hides the real cost: the Ollama server keeps every
model on one GPU and serializes the requests, so two DIFFERENT models in one
worker means one is unloaded and reloaded between the two calls. This measures
the throughput of the pool, which is what a run actually pays.

    uv run python tools/bench_llm_pool.py
"""

import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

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

_STATE = {}


def init(desc_model, desc_cap, read_model, read_cap, per_worker):
    from langchain_ollama import ChatOllama

    def llm(model, cap):
        kwargs = {"model": model, "base_url": "http://localhost:11434",
                  "temperature": 0.3, "reasoning": False}
        if cap:
            kwargs["num_predict"] = cap
        return ChatOllama(**kwargs)

    builder = CatalogBuilder(min_coverage=0.0, refetch_stale=False)
    b = eb.ExpressionBuilder(builder, POOL, [], 14, 2, 1)
    profiles = []
    while len(profiles) < per_worker:
        field_types, field_ids, scope, rows = b.draw_fields(3)
        if not field_ids:
            continue
        profiles.append(b.build(field_ids, field_types, field_meta=rows, scope=scope))

    _STATE["desc"] = llm(desc_model, desc_cap)
    _STATE["read"] = llm(read_model, read_cap)
    _STATE["profiles"] = profiles
    _STATE["det"] = [
        (desc.explain(None, p["expression"], p, OPERATORS),
         ReadableAlphaBuilder.explain(None, p["expression"], p, OPERATORS))
        for p in profiles
    ]


def work(index):
    profile = _STATE["profiles"][index % len(_STATE["profiles"])]
    det_desc, det_read = _STATE["det"][index % len(_STATE["profiles"])]
    t0 = time.perf_counter()
    text = desc.explain(_STATE["desc"], profile["expression"], profile, OPERATORS)
    t1 = time.perf_counter()
    readable = ReadableAlphaBuilder.explain(
        _STATE["read"], profile["expression"], profile, OPERATORS)
    t2 = time.perf_counter()
    parts = desc.parse(text)
    return {
        "desc_ms": (t1 - t0) * 1000,
        "read_ms": (t2 - t1) * 1000,
        "desc_fallback": text == det_desc,
        "read_fallback": readable == det_read,
        "idea": len(parts[desc.const.IDEA]),
        "data": len(parts[desc.const.DATA]),
        "ops": len(parts[desc.const.OPERATORS]),
        "read_len": len(readable),
    }


def measure(label, desc_model, desc_cap, read_model, read_cap, workers=4, per_worker=12):
    t0 = time.perf_counter()
    with ProcessPoolExecutor(
        workers, initializer=init,
        initargs=(desc_model, desc_cap, read_model, read_cap, per_worker),
    ) as pool:
        rows = list(pool.map(work, range(workers * per_worker)))
    wall = time.perf_counter() - t0
    n = len(rows)
    desc_fb = sum(r["desc_fallback"] for r in rows)
    read_fb = sum(r["read_fallback"] for r in rows)
    print(f"{label:46s} {n / wall:6.2f} alpha/s | wall {wall:6.1f}s | "
          f"desc {sum(r['desc_ms'] for r in rows) / n:6.0f} ms | "
          f"read {sum(r['read_ms'] for r in rows) / n:6.0f} ms | "
          f"parts {sum(r['idea'] for r in rows) / n:4.0f}/"
          f"{sum(r['data'] for r in rows) / n:4.0f}/"
          f"{sum(r['ops'] for r in rows) / n:4.0f} | "
          f"readable {sum(r['read_len'] for r in rows) / n:4.0f} | "
          f"fallback d{desc_fb} r{read_fb} / {n}", flush=True)


def main():
    print("4 workers, the real pool, the real models\n")
    print("=== the shipped configuration ===")
    measure("A shipped: lfm3 + qwen3.5", "lfm3:latest", None, "qwen3.5:0.8b", None)

    print("\n=== one model for both calls (no swap between models) ===")
    measure("B lfm3 for both", "lfm3:latest", None, "lfm3:latest", None)
    measure("C qwen3.5 for both", "qwen3.5:0.8b", None, "qwen3.5:0.8b", None)
    measure("D qwen3:0.6b for both", "qwen3:0.6b", None, "qwen3:0.6b", None)

    print("\n=== with a token cap ===")
    measure("E lfm3 desc cap 800", "lfm3:latest", 800, "qwen3.5:0.8b", 600)
    measure("F qwen3.5 desc cap 600", "qwen3.5:0.8b", 600, "qwen3.5:0.8b", 600)
    measure("G qwen3:0.6b desc cap 450", "qwen3:0.6b", 450, "qwen3.5:0.8b", 600)


if __name__ == "__main__":
    main()
