#!/usr/bin/env python3
"""Refresh the code graph after an agent edit.

Graphify owns code structure (graphify-out/graph.json); MemoryGraph owns the
history of decisions (.cursor/memory.db). This hook only keeps the structural
side current via an AST-only rebuild — no API calls, no writes to memory.db.
It also compiles the just-edited file and runs Ruff + Pyright + Pyrefly
on it, so a syntax slip, a lint error, a type error or a deprecated-API
use is reported in the same turn instead of at the next test, server
restart or editor hover. All three are dev dependencies pinned to the
project venv (Rule 12), so the hook invokes them via
`uv run python -m ...`. An edit is not done while any of the three
reports an error on the edited file (Rule 18 §2).
"""

import json
import py_compile
import subprocess
import sys


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        payload = {}

    path = payload.get("file_path") or payload.get("path") or ""
    compile_note = ""
    if path.endswith(".py"):
        try:
            py_compile.compile(path, doraise=True)
        except (OSError, ValueError, SyntaxError, py_compile.PyCompileError) as exc:
            compile_note = f" py_compile FAILED: {exc}"
        else:
            for module, args in (
                ("ruff", ["check", "--output-format=concise", path]),
                ("pyright", [path]),
                ("pyrefly", ["check", path]),
            ):
                try:
                    checked = subprocess.run(
                        [sys.executable, "-m", module, *args],
                        capture_output=True, text=True, timeout=120, check=False,
                    )
                except (OSError, subprocess.TimeoutExpired) as exc:
                    compile_note += f" {module} FAILED to run: {exc}"
                    continue
                if checked.returncode:
                    detail = (checked.stdout or checked.stderr).strip().splitlines()
                    compile_note += f" {module} FAILED: " + " | ".join(detail[-5:])
    # graphify update scans the project itself; skip nothing here so first
    # edits in a fresh session also refresh the graph.
    result = subprocess.run(
        ["graphify", "update", "."],
        capture_output=True,
        text=True,
        check=False,
    )
    print(json.dumps({"additional_context": f"graphify update: exit {result.returncode} ({path}){compile_note}"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
