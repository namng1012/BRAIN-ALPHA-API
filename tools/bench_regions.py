"""Per-scope draw cost across every cached region.

The point is to check whether one region (GLB) stands in for the others: the
cached scope population spans 11 regions and 41 scopes, and the cost of a draw
depends on the archive size of the scope, not on the region it belongs to.

    uv run python tools/bench_regions.py 20
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml

import Functions.generation.expression_builder as eb
from Functions.catalog.cache import CatalogCache
from Functions.catalog.data import CatalogBuilder

SCOPES_PATH = Path(__file__).resolve().parent.parent / "config" / "scopes.yaml"


def scopes():
    data = yaml.safe_load(SCOPES_PATH.read_text())
    out = []
    for entry in data["scopes"]:
        region = entry["region"]
        delay = entry.get("delay", 1)
        for universe in entry.get("universes") or ():
            out.append((region, delay, universe))
    return out


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    cache = CatalogCache()
    all_scopes = scopes()
    rows = []
    for region, delay, universe in all_scopes:
        scope = {"region": region, "delay": delay, "universe": universe}
        try:
            probe = cache.open(scope, "MATRIX")
            n_rows = probe.n_rows
            probe.close()
        except Exception as exc:  # a scope whose archive is not on disk
            rows.append((region, delay, universe, -1, -1, 0.0, f"no archive: {exc}"))
            continue
        pool = {
            "regions": [region],
            "pairs_by_region": {region: [{"region": region, "delay": delay}]},
            "universes": [universe],
            "universes_by_pair": {(region, delay): [universe]},
        }
        builder = CatalogBuilder(min_coverage=0.0, refetch_stale=False)
        ebld = eb.ExpressionBuilder(builder, pool, [], 14, 2, 1)
        t0 = time.perf_counter()
        built = 0
        for _ in range(n):
            field_types, field_ids, drawn_scope, field_rows = ebld.draw_fields(3)
            if not field_ids:
                continue
            ebld.build(field_ids, field_types, field_meta=field_rows, scope=drawn_scope)
            built += 1
        ms = (time.perf_counter() - t0) / n * 1000
        rows.append((region, delay, universe, n_rows, built, ms, ""))
        print(f"{region:4s} d{delay} {universe:12s} rows={n_rows:6d} built={built:3d} "
              f"{ms:7.2f} ms/alpha", flush=True)

    ok = [r for r in rows if r[5] > 0]
    if ok:
        times = sorted(r[5] for r in ok)
        glb = [r[5] for r in ok if r[0] == "GLB"]
        print()
        print(f"scopes measured     : {len(ok)}")
        print(f"median / min / max   : {times[len(times) // 2]:.2f} / {times[0]:.2f} / "
              f"{times[-1]:.2f} ms/alpha")
        if glb:
            glbm = sum(glb) / len(glb)
            print(f"GLB mean             : {glbm:.2f} ms/alpha")
            print(f"GLB percentile       : "
                  f"{100 * sum(1 for t in times if t <= glbm) / len(times):.0f}% of scopes "
                  f"are cheaper")
        worst = sorted(ok, key=lambda r: -r[5])[:5]
        print("slowest scopes       : " + ", ".join(
            f"{r[0]}/d{r[1]}/{r[2]}={r[5]:.1f}" for r in worst))


if __name__ == "__main__":
    main()
