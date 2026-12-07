"""Memory of the LEAN cache: open handles + decoded draw-id columns, all 41 scopes.

    uv run python tools/bench_lean_mem.py
"""

import os
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from Functions.catalog.cache import CatalogCache  # noqa: E402


def rss_mb():
    with open("/proc/self/statm") as handle:
        return int(handle.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1024 / 1024


def main():
    data = yaml.safe_load((ROOT / "config" / "scopes.yaml").read_text())
    scopes = []
    for entry in data["scopes"]:
        for universe in entry.get("universes") or ():
            scopes.append({"region": entry["region"],
                           "delay": entry.get("delay", 1),
                           "universe": universe})
    cache = CatalogCache()
    base = rss_mb()
    handles = []
    for scope in scopes:
        for field_type in ("MATRIX", "VECTOR", "GROUP"):
            try:
                handles.append(cache.open(scope, field_type))
            except Exception:
                pass
    opened = rss_mb()
    # the ONLY columns a draw decodes whole (fieldid is read per-row by take())
    for handle in handles:
        for column in ("categoryid", "subcategoryid", "datasetid", "dataset_valueScore"):
            try:
                handle.column(column)
            except Exception:
                pass
    decoded = rss_mb()
    print(f"scopes                : {len(scopes)}")
    print(f"handles open          : {len(handles)}")
    print(f"RSS base              : {base:8.1f} MB")
    print(f"RSS after open        : {opened:8.1f} MB  (+{opened - base:.1f})")
    print(f"RSS after id columns  : {decoded:8.1f} MB  (+{decoded - base:.1f})")
    print(f"per worker, 41 scopes : {decoded - base:.1f} MB")
    print(f"x14 workers           : {(decoded - base) * 14 / 1024:.2f} GB")


if __name__ == "__main__":
    main()
