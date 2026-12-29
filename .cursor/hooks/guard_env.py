#!/usr/bin/env python3
"""Block any agent access to `.env` unless the operator approved it.

Wired to Cursor's `preToolUse` hook. The operator grants ONE access by creating
`.cursor/hooks/.env-allow`; the hook deletes it after allowing that single call.
Every other tool call returns `{"permission": "allow"}` so the hook never
blocks unrelated work.
"""

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = (REPO_ROOT / ".env").resolve()
ALLOW_TOKEN = REPO_ROOT / ".cursor/hooks" / ".env-allow"


def allow() -> int:
    print(json.dumps({"permission": "allow"}))
    return 0


def deny(reason: str) -> int:
    print(
        json.dumps(
            {
                "permission": "deny",
                "user_message": f"BLOCKED: {reason}",
                "agent_message": (
                    "Access to .env is forbidden without explicit operator approval. "
                    "Ask the operator to grant a one-time allowance; do not work around it."
                ),
            }
        )
    )
    return 0


def mentions_env(tool_input: dict) -> bool:
    raw_paths = [
        tool_input.get("file_path"),
        tool_input.get("path"),
        tool_input.get("filePath"),
    ]
    for value in raw_paths:
        if not isinstance(value, str) or not value:
            continue
        try:
            if Path(value).resolve() == ENV_FILE:
                return True
        except OSError:
            continue

    command = tool_input.get("command")
    if isinstance(command, str) and command:
        tokens = command.replace("=", " ").replace("(", " ").replace(")", " ").split()
        for token in tokens:
            stripped = token.strip("'\"")
            if stripped == ".env" or stripped.startswith(".env/") or stripped.endswith("/.env"):
                return True
        if "Path('.env')" in command or 'Path(".env")' in command:
            return True
    return False


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        return allow()

    tool_input = payload.get("tool_input")
    if isinstance(tool_input, str):
        try:
            tool_input = json.loads(tool_input)
        except ValueError:
            tool_input = {}
    if not isinstance(tool_input, dict):
        tool_input = {}

    if not mentions_env(tool_input):
        return allow()

    if ALLOW_TOKEN.exists():
        ALLOW_TOKEN.unlink()
        return allow()

    return deny("access to .env without operator approval")


if __name__ == "__main__":
    sys.exit(main())
