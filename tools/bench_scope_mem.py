"""Decoded-memory cost of one scope, measured in a clean process per scope.

`ru_maxrss` is a high-water mark and never falls, so it cannot measure a
sequence of scopes in one process. Each scope therefore gets its own
subprocess, and the delta is the RSS the scope's decoded columns cost.

    uv run python tools/bench_scope_mem.py
"""

import json
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CHILD = r"""
import json, os, sys
sys.path.insert(0, {root!r})
from Functions.catalog.cache import CatalogCache
scope = json.loads(sys.argv[1])
field_types = json.loads(sys.argv[2])

def rss():
    with open("/proc/self/statm") as handle:
        return int(handle.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1024 / 1024

base = rss()
cache = CatalogCache()
handles = []
for ft in field_types:
    try:
        handles.append(cache.open(scope, ft))
    except Exception:
        pass
opened = rss()
for handle in handles:
    for column in handle.columns:
        handle.column(column)
decoded = rss()
print(json.dumps({{"base": base, "opened": opened, "decoded": decoded}}))
"""


def child(scope, field_types):
    code = CHILD.format(root=str(ROOT))
    out = subprocess.run(
        [sys.executable, "-c", code, json.dumps(scope), json.dumps(field_types)],
        capture_output=True, text=True, cwd=str(ROOT),
    )
    if out.returncode != 0:
        return None
    return json.loads(out.stdout.strip().splitlines()[-1])


def main():
    data = yaml.safe_load((ROOT / "config" / "scopes.yaml").read_text())
    scopes = []
    for entry in data["scopes"]:
        for universe in entry.get("universes") or ():
            scopes.append({"region": entry["region"],
                           "delay": entry.get("delay", 1),
                           "universe": universe})
    field_types = ["MATRIX", "VECTOR", "GROUP"]
    rows = []
    for scope in scopes:
        result = child(scope, field_types)
        if result is None:
            print(f"{scope['region']:4s} d{scope['delay']} {scope['universe']:12s} "
                  f"NOT CACHED", flush=True)
            continue
        decoded = result["decoded"] - result["base"]
        opened = result["opened"] - result["base"]
        rows.append((scope, opened, decoded))
        print(f"{scope['region']:4s} d{scope['delay']} {scope['universe']:12s} "
              f"open {opened:7.1f} MB  decoded {decoded:7.1f} MB", flush=True)

    rows.sort(key=lambda row: -row[2])
    print()
    total = sum(row[2] for row in rows)
    print(f"all 41 scopes decoded : {total:8.1f} MB")
    for cap in (4, 8, 12, 16):
        worst = sum(row[2] for row in rows[:cap])
        print(f"LRU cap {cap:2d} -> worst-case {worst:7.1f} MB/worker | "
              f"x14 workers {worst * 14 / 1024:5.2f} GB")
    print()
    print("heaviest scopes:")
    for scope, _opened, decoded in rows[:6]:
        print(f"  {scope['region']:4s} d{scope['delay']} {scope['universe']:12s} "
              f"{decoded:7.1f} MB")


if __name__ == "__main__":
    main()
