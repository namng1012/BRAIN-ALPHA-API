#!/usr/bin/env python3
"""Refresh the code graph after an agent edit.

Graphify owns code structure (graphify-out/graph.json); MemoryGraph owns the
history of decisions (.cursor/memory.db). This hook only keeps the structural
side current via an AST-only rebuild — no API calls, no writes to memory.db.
"""

import json
import subprocess
import sys


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except ValueError, OSError:
        payload = {}

    path = payload.get("file_path") or payload.get("path") or ""
    # graphify update scans the project itself; skip nothing here so first
    # edits in a fresh session also refresh the graph.
    result = subprocess.run(
        ["graphify", "update", "."],
        capture_output=True,
        text=True,
        check=False,
    )
    print(json.dumps({"additional_context": f"graphify update: exit {result.returncode} ({path})"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
