"""Throughput of the expression builder across worker counts.

    uv run python tools/bench_pool.py 120
"""

import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import Functions.generation.expression_builder as eb
from Functions.catalog.data import CatalogBuilder

SCOPE = {"region": "GLB", "delay": 1, "universe": "TOP3000"}
POOL = {
    "regions": ["GLB"],
    "pairs_by_region": {"GLB": [{"region": "GLB", "delay": 1}]},
    "universes": ["TOP3000"],
    "universes_by_pair": {("GLB", 1): ["TOP3000"]},
}

_STATE = {}


def init():
    builder = CatalogBuilder(min_coverage=0.0, refetch_stale=False)
    _STATE["b"] = eb.ExpressionBuilder(builder, POOL, [], 14, 2, 1)


def gen(n):
    b = _STATE["b"]
    field_types, field_ids, scope, rows = b.draw_fields(n)
    if not field_ids:
        return None
    return b.build(field_ids, field_types, field_meta=rows, scope=scope)["expression"]


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 120
    for workers in (1, 2, 4, 8, 14, 20):
        t0 = time.perf_counter()
        with ProcessPoolExecutor(workers, initializer=init) as ex:
            list(ex.map(gen, [3] * n))
        dt = time.perf_counter() - t0
        print(f"workers={workers:2d}: wall {dt:6.2f}s -> {n / dt:6.2f} alpha/s "
              f"({dt / n * 1000:6.1f} ms/alpha)")


if __name__ == "__main__":
    main()
