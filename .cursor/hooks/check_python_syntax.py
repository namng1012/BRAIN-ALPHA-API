#!/usr/bin/env python3
"""Fail if any project Python file has a syntax error.

Used by CI (`syntax-guard`) and the local pre-commit hook (`--staged`).
Reference folders are excluded from analysis tooling (Rule 09 §1).
"""

import ast
import subprocess
import sys
from pathlib import Path

EXCLUDED_PREFIXES = ("Docs/ACE_API__Gold_/", "Docs/LLM_example/")


def python_files(staged: bool) -> list[str]:
    if staged:
        out = subprocess.check_output(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
            text=True,
        )
    else:
        out = subprocess.check_output(["git", "ls-files", "*.py"], text=True)
    return [
        line.strip()
        for line in out.splitlines()
        if line.strip().endswith(".py") and not line.strip().startswith(EXCLUDED_PREFIXES)
    ]


def main() -> int:
    staged = "--staged" in sys.argv[1:]
    paths = python_files(staged)
    broken = []
    for path in paths:
        source = Path(path)
        if not source.is_file():
            continue
        try:
            ast.parse(source.read_text(encoding="utf-8"), filename=path)
        except SyntaxError as exc:
            broken.append(f"{path}:{exc.lineno}: {exc.msg}")

    if broken:
        print("BLOCKED: Python syntax error(s):")
        for line in broken:
            print(f"  {line}")
        return 1

    print(f"OK — {len(paths)} project Python file(s) parse cleanly.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
