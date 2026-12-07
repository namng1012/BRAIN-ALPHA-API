"""The memory of the worker that draws alphas, with the archive cache in place.

The cache keeps the archives open, so the memory of a worker is the memory of
the archives it holds plus the columns it decoded. This measures both, over
every cached scope.

    uv run python tools/bench_worker_mem.py
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml

from Functions.catalog.cache import CatalogCache
from Functions.catalog.data import CatalogBuilder

SCOPES_PATH = Path(__file__).resolve().parent.parent / "config" / "scopes.yaml"

# The columns a draw decodes whole: the three taxonomy levels and the score.
DRAW_COLUMNS = ("categoryid", "subcategoryid", "datasetid", "dataset_valueScore")


def rss_mb():
    with open("/proc/self/statm") as handle:
        return int(handle.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1024 / 1024


def main():
    data = yaml.safe_load(SCOPES_PATH.read_text())
    scopes = []
    for entry in data["scopes"]:
        for universe in entry.get("universes") or ():
            scopes.append({"region": entry["region"],
                           "delay": entry.get("delay", 1),
                           "universe": universe})

    cache = CatalogCache()
    base = rss_mb()
    for scope in scopes:
        for field_type in ("MATRIX", "VECTOR", "GROUP"):
            try:
                handle = cache.open(scope, field_type)
            except Exception:
                continue
            for column in DRAW_COLUMNS:
                try:
                    handle.column(column)
                except Exception:
                    pass
    decoded = rss_mb()
    print(f"scopes                  : {len(scopes)}")
    print(f"archives held open      : {len(cache._open)} (bound {cache._max_open})")
    print(f"RSS base                : {base:8.1f} MB")
    print(f"RSS after the draw      : {decoded:8.1f} MB  (+{decoded - base:.1f})")
    print(f"x4 workers              : {(decoded - base) * 4 / 1024:.2f} GB")

    # The builder holds the level answers; measure them too.
    builder = CatalogBuilder(min_coverage=0.0, refetch_stale=False)
    before = rss_mb()
    for scope in scopes:
        for field_type in ("MATRIX", "VECTOR", "GROUP"):
            builder.categories_of(scope, field_type)
            builder.datasets_of(scope, field_type)
            builder.subcategories_of(scope, field_type)
    after = rss_mb()
    print(f"kept level answers      : {len(builder._level_cache)}")
    print(f"RSS after the answers   : {after:8.1f} MB  (+{after - before:.1f})")


if __name__ == "__main__":
    main()
