#!/usr/bin/env python3
"""Check that every rule file in .cursor/rules/ has valid frontmatter.

A rule without frontmatter has no `description`, so Cursor has nothing to
match against when the rule is not always-applied — it would silently never
load. This is the CI-side check for the same invariant the local rule set
relies on.
"""

import sys
from pathlib import Path

RULES_DIR = Path(".cursor/rules")
REQUIRED_KEYS = ("description", "alwaysApply")


def parse_frontmatter(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 4)
    if end == -1:
        return {}, text
    raw = text[4:end]
    keys = {}
    for line in raw.splitlines():
        if ":" in line and not line.startswith((" ", "\t", "-")):
            key, value = line.split(":", 1)
            keys[key.strip()] = value.strip()
    return keys, text[end + 4 :]


def main() -> int:
    if not RULES_DIR.is_dir():
        print(f"no rules directory at {RULES_DIR}")
        return 0

    failures = []
    files = sorted(RULES_DIR.glob("*.mdc"))
    for path in files:
        keys, _ = parse_frontmatter(path)
        missing = [k for k in REQUIRED_KEYS if k not in keys]
        if missing:
            failures.append((path.name, f"missing frontmatter key(s): {', '.join(missing)}"))
            continue
        if keys["alwaysApply"] not in ("true", "false"):
            failures.append((path.name, f"alwaysApply must be true or false, got {keys['alwaysApply']!r}"))
        if not keys.get("description"):
            failures.append((path.name, "description is empty"))

    for name, reason in failures:
        print(f"FAIL {name}: {reason}")

    if failures:
        print(f"\n{len(failures)} rule file(s) failed the frontmatter check.")
        return 1

    print(f"OK — {len(files)} rule files have valid frontmatter.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
