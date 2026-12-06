#!/usr/bin/env python3
"""Block a commit that changes protected paths without the operator's approval.

The rules say the agent must never commit on its own (Rule 09 §2, Rule 15 §2).
A rule is a promise the agent can forget; this hook is the machine that checks.
It reads the staged file list and the commit message, and refuses the commit
unless the operator's approval marker is present.

Bypassing it is possible with `git commit --no-verify`. CI (the second layer)
is what actually holds the line.
"""

import subprocess
import sys
from pathlib import Path

PROTECTED_PREFIXES = (
    ".cursor/rules/",
    "tests/",
)

APPROVAL_MARKER = "operator-approved:"


def staged_files() -> list[str]:
    out = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        capture_output=True,
        text=True,
        check=True,
    )
    return [line.strip() for line in out.stdout.splitlines() if line.strip()]


def commit_message() -> str:
    """The message of the commit being made.

    Two sources, because git writes them at different moments. With `git
    commit -m "..."`, git passes the message to the hook in argv and only
    writes `.git/COMMIT_EDITMSG` afterwards — so reading that file alone
    would miss the message entirely and the guard would block every
    `-m` commit. With an editor, the message is in the file and argv holds
    only the path. Reading both covers either case.
    """
    parts = [" ".join(sys.argv[1:])]

    path = Path(".git/COMMIT_EDITMSG")
    if path.exists():
        parts.append(path.read_text(errors="replace"))

    return "\n".join(parts)


def main() -> int:
    touched = [f for f in staged_files() if f.startswith(PROTECTED_PREFIXES)]
    if not touched:
        return 0

    if APPROVAL_MARKER in commit_message():
        return 0

    print("BLOCKED: this commit changes protected paths without the operator's approval.")
    print()
    for f in touched:
        print(f"  - {f}")
    print()
    print(f"Protected paths: {', '.join(PROTECTED_PREFIXES)}")
    print("Rule 09 §2 / Rule 15 §2: the agent must not commit on its own.")
    print()
    print("Ask the operator to approve, then commit with a message containing:")
    print(f"    {APPROVAL_MARKER} <one line>")
    print()
    print("To skip this check (operator's own decision): git commit --no-verify")
    return 1


if __name__ == "__main__":
    sys.exit(main())
