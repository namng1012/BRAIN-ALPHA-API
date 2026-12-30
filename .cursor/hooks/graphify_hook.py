#!/usr/bin/env python3
"""Refresh the code graph after an agent edit.

Graphify owns code structure (graphify-out/graph.json); MemoryGraph owns the
history of decisions (.cursor/memory.db). This hook only keeps the structural
side current via an AST-only rebuild — no API calls, no writes to memory.db.
It also compiles the just-edited file and runs Ruff + Pyright + Pyrefly on
    10|the WHOLE project, so a syntax slip, a lint error, a type error or a
deprecated-API use is reported in the same turn instead of at the next
test, server restart or editor hover. Project-wide (not just the edited
file) is deliberate: a `bad-assignment` / `bad-argument-type` caused by a
changed signature explodes at the CALL sites and in the tests, not in the
file that was edited, and a file-scoped check stays green while the
project is red (Rule 18 §2b). All three are dev dependencies pinned to the
project venv (Rule 12), so the hook invokes them via
`uv run python -m ...`. An edit is not done while any of the three
reports an error anywhere in the project (Rule 18 §2).
"""

import json
import py_compile
import subprocess
import sys


def _check_note(module: str, args: list[str]) -> str:
    """Run one checker project-wide; return a note naming its errors."""
    try:
        checked = subprocess.run(
            [sys.executable, "-m", module, *args],
            capture_output=True,
            text=True,
            timeout=240,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f" {module} FAILED to run: {exc}"
    if not checked.returncode:
        return ""
    lines = (checked.stdout or "").splitlines() or (checked.stderr or "").splitlines()
    errors = []
    for i, line in enumerate(lines):
        if line.startswith("ERROR") or " - error:" in line:
            errors.append(line.strip())
            if i + 1 < len(lines) and lines[i + 1].lstrip().startswith("-->"):
                errors.append(lines[i + 1].strip())
    detail = errors or [line.strip() for line in lines[-5:] if line.strip()]
    return f" {module} FAILED({len(errors)}): " + " | ".join(detail[:10])


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except ValueError, OSError:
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
                ("ruff", ["check", "--output-format=concise", "."]),
                ("pyright", ["."]),
                ("pyrefly", ["check"]),
            ):
                compile_note += _check_note(module, args)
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
