"""Performance workload for the expression builder, on the REAL catalog cache.

Builds N real FASTEXPR expressions with the real `ExpressionBuilder` over the
archives that are already on disk in `cache/`. No network, no platform, no
login — the draw reads the same snapshots a real run reads.

    uv run python tools/perf_workload.py 200 build
    uv run python tools/perf_workload.py 200 build --scope GLB_1_TOP3000
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from Functions.catalog.data import CatalogBuilder
from Functions.generation.expression_builder import ExpressionBuilder


def make_builder(scopes, scope_key):
    region, delay, universe = scope_key.split("_")
    scope = {"region": region, "delay": int(delay), "universe": universe}
    pool = {
        "regions": [region],
        "pairs_by_region": {region: [{"region": region, "delay": int(delay)}]},
        "universes": [universe],
        "universes_by_pair": {(region, int(delay)): [universe]},
    }
    builder = CatalogBuilder(
        min_coverage=0.0,
        refetch_stale=False,
        max_value_score=None,
        min_value_score=None,
    )
    return ExpressionBuilder(builder, pool, [], 14, 2, 1), scope


def real_build_loop(n, builder, scope):
    """Build real expressions with the real builder over the real catalog."""
    built = 0
    for _ in range(n):
        try:
            types, ids, drawn_scope, rows = builder.draw_fields(3)
            if not ids:
                continue
            builder.build(ids, types, field_meta=rows, scope=drawn_scope)
            built += 1
        except ValueError:
            continue
    return built


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("n", type=int, nargs="?", default=200)
    parser.add_argument("mode", nargs="?", default="build")
    parser.add_argument("--scope", default="GLB_1_MINVOL1M")
    parser.add_argument("--nfields", type=int, default=3)
    args = parser.parse_args()

    builder, scope = make_builder(None, args.scope)
    t0 = time.perf_counter()
    built = real_build_loop(args.n, builder, scope)
    dt = time.perf_counter() - t0
    print(f"real build n={args.n} scope={args.scope} built={built} in {dt:.3f}s "
          f"({dt / max(built, 1) * 1000:.2f} ms/alpha)")


if __name__ == "__main__":
    main()
