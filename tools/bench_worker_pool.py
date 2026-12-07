"""The throughput of the real worker pool, before and after the change.

This runs the shipped `AlphaWorker` — the real builder, the real model, the
real process pool — and reports the alphas per second.

    uv run python tools/bench_worker_pool.py
"""

import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

import Functions.generation.expression_builder as eb
from Functions.catalog.data import CatalogBuilder
from Functions.generation.alpha_worker import AlphaWorker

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


def init():
    builder = CatalogBuilder(min_coverage=0.0, refetch_stale=False)
    expressions = eb.ExpressionBuilder(builder, POOL, [], 14, 2, 1)
    AlphaWorker.init_worker(expressions, OPERATORS)


def work(_):
    n, profile, skip = AlphaWorker.generate(3)
    return 1 if profile is not None else 0


def main():
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    t0 = time.perf_counter()
    with ProcessPoolExecutor(workers, initializer=init) as pool:
        built = sum(pool.map(work, range(count)))
    wall = time.perf_counter() - t0
    print(f"workers {workers} | {built} alphas in {wall:.1f}s | "
          f"{built / wall:.2f} alpha/s | {wall / max(built, 1) * 1000:.0f} ms/alpha")


if __name__ == "__main__":
    main()
