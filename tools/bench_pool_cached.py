"""Worker scaling with the catalog archive kept open per worker (prototype).

The prototype is the one the audit measured: the `ScopeCache` of a scope is
opened ONCE per worker and kept, so the archive's columns are decoded once
instead of once per draw.

    uv run python tools/bench_pool_cached.py 150
"""

import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import Functions.generation.expression_builder as eb
from Functions.catalog.cache import CatalogCache, ScopeCache
from Functions.catalog.data import CatalogBuilder

POOL = {
    "regions": ["GLB"],
    "pairs_by_region": {"GLB": [{"region": "GLB", "delay": 1}]},
    "universes": ["MINVOL1M"],
    "universes_by_pair": {("GLB", 1): ["MINVOL1M"]},
}

_S = {}


def init():
    caches = {}
    real_open = CatalogCache.open

    def cached_open(self, scope, field_type):
        key = (scope["region"], scope["delay"], scope["universe"], field_type)
        cache = caches.get(key)
        if cache is None:
            cache = real_open(self, scope, field_type)
            caches[key] = cache
        return cache

    CatalogCache.open = cached_open
    ScopeCache.close = lambda self: None
    builder = CatalogBuilder(min_coverage=0.0, refetch_stale=False)
    _S["b"] = eb.ExpressionBuilder(builder, POOL, [], 14, 2, 1)


def gen(n):
    b = _S["b"]
    field_types, field_ids, scope, rows = b.draw_fields(n)
    if not field_ids:
        return None
    return b.build(field_ids, field_types, field_meta=rows, scope=scope)["expression"]


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 150
    for workers in (1, 2, 4, 8, 14, 20):
        t0 = time.perf_counter()
        ex = ProcessPoolExecutor(workers, initializer=init)
        try:
            list(ex.map(gen, [3] * n))
        finally:
            ex.shutdown(wait=True)
        dt = time.perf_counter() - t0
        print(f"workers={workers:2d}: {n / dt:6.2f} alpha/s ({dt / n * 1000:6.1f} ms/alpha)",
              flush=True)


if __name__ == "__main__":
    main()
