#!/usr/bin/env python3
"""Report the always-applied rule set and the context it costs every turn.

The resident set is whatever `.cursor/rules/*.mdc` declares with
`alwaysApply: true`; the token figure is bytes / 4, the same rough ratio
`RULES-INDEX.md` used by hand. Nothing here is stored: the numbers are
printed on demand so a prose table cannot drift from the files.
"""

import sys
from pathlib import Path

RULES_DIR = Path(".cursor/rules")


def always_applied(path: Path) -> bool:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("alwaysApply:"):
            return line.split(":", 1)[1].strip() == "true"
    return False


def main() -> int:
    if not RULES_DIR.is_dir():
        print(f"no rules directory at {RULES_DIR}")
        return 0

    files = sorted(RULES_DIR.glob("*.mdc"))
    resident = [p for p in files if always_applied(p)]
    total = sum(len(p.read_bytes()) for p in resident)

    for path in resident:
        print(f"{len(path.read_bytes()):>7} B  {path.name}")
    print()
    print(f"{len(files)} rule files, {len(resident)} always applied, {total} bytes ≈ {total // 4} tokens every turn.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
# probe
