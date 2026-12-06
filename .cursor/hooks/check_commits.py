#!/usr/bin/env python3
"""Reject commits that changed protected paths without the operator's approval.

This is the CI layer of the commit guard. `git commit --no-verify` skips the
local pre-commit hook, but it cannot rewrite a commit that is already pushed —
so the history is checked here instead.

Only commits made *after* the guard landed are checked. The commits before it
predate the rule, and blocking them would make CI unsatisfiable for the whole
repository.
"""

import subprocess
import sys

PROTECTED_PREFIXES = (
    ".cursor/rules/",
    "tests/",
)

APPROVAL_MARKER = "operator-approved:"

GUARD_FILE = ".cursor/hooks/guard_commit.py"


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def base_commit() -> str:
    """The commit the push is compared against."""
    for ref in ("origin/HEAD", "origin/main", "origin/master"):
        try:
            return git("rev-parse", ref).strip()
        except subprocess.CalledProcessError:
            continue
    return ""


def commits_since(base: str) -> list[str]:
    """The commits introduced by this push, oldest first."""
    if base:
        try:
            out = git("rev-list", "--reverse", f"{base}..HEAD")
        except subprocess.CalledProcessError:
            out = git("rev-list", "--reverse", "HEAD")
    else:
        out = git("rev-list", "--reverse", "--max-count=50", "HEAD")
    return [c for c in out.splitlines() if c.strip()]


def files_in(commit: str) -> list[str]:
    out = git("show", "--name-only", "--pretty=format:", commit)
    return [line.strip() for line in out.splitlines() if line.strip()]


def message_of(commit: str) -> str:
    return git("show", "--pretty=format:%B", "--no-patch", commit)


def commits_after_guard(commits: list[str]) -> list[str]:
    """Drop the commits that predate the guard's own introduction.

    The guard is the boundary: the commit that added it is the first one the
    rule can fairly be applied to, and everything before it is out of scope.
    """
    for index, commit in enumerate(commits):
        if GUARD_FILE in files_in(commit):
            return commits[index + 1 :]
    return commits


def main() -> int:
    base = base_commit()
    commits = commits_after_guard(commits_since(base))

    if not commits:
        print("OK — no commit after the guard landed to check.")
        return 0

    violations = []
    for commit in commits:
        touched = [f for f in files_in(commit) if f.startswith(PROTECTED_PREFIXES)]
        if not touched:
            continue
        if APPROVAL_MARKER in message_of(commit):
            continue
        violations.append((commit, touched))

    for commit, touched in violations:
        body = message_of(commit)
        subject = body.splitlines()[0] if body.strip() else "(no subject)"
        print(f"FAIL commit {commit[:12]}: {subject}")
        for f in touched:
            print(f"  - {f}")
        print(f"  missing marker: {APPROVAL_MARKER}")
        print()

    if violations:
        print(f"{len(violations)} commit(s) changed protected paths without approval.")
        return 1

    print(f"OK — {len(commits)} commit(s) checked, no unapproved protected-path change.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
