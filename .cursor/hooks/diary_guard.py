#!/usr/bin/env python3
"""Require an end-of-session diary entry on Cursor's `stop` hook.

When the agent loop finishes, check whether `Diary/conversation-log.md` has a
`chat-summary` newer than the last user turn. If not, emit `followup_message`
so Cursor sends one automatic follow-up in the same conversation — the agent
writes the entry with its own score and Sentiment, then the hook goes quiet.
"""

import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DIARY_LOG = REPO_ROOT / "Diary" / "conversation-log.md"
TIMESTAMP_RE = re.compile(r"<timestamp>[^<]+</timestamp>")
CHAT_SUMMARY_RE = re.compile(
    r"^##\s+(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)\s*\|\s*chat-summary\s*\|\s*score:", re.MULTILINE
)


def read_payload() -> dict:
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def transcript_path(payload: dict) -> Path | None:
    for candidate in (payload.get("transcript_path"), os.environ.get("CURSOR_TRANSCRIPT_PATH")):
        if isinstance(candidate, str) and candidate:
            path = Path(candidate)
            if path.exists():
                return path
    return None


def parse_stamp(text: str) -> datetime | None:
    try:
        stamp, zone = text.rsplit(" (UTC", 1)
        offset = int(zone.rstrip(")")) if zone.rstrip(")") else 0
    except ValueError:
        stamp = text.rsplit(" (", 1)[0]
        offset = 7
    try:
        local = datetime.strptime(stamp, "%A, %b %d, %Y, %I:%M %p").replace(tzinfo=UTC)
        return local - timedelta(hours=offset)
    except ValueError:
        return None


def last_user_timestamp(transcript: Path) -> datetime | None:
    """The timestamp of the most recent user message."""
    found = None
    with transcript.open(errors="replace") as source:
        for line in source:
            if '"role":"user"' not in line and '"role": "user"' not in line:
                continue
            match = TIMESTAMP_RE.search(line)
            if match:
                stamp = parse_stamp(match.group(0).replace("<timestamp>", "").replace("</timestamp>", ""))
                if stamp is not None:
                    found = stamp
    return found


def transcript_mtime(transcript: Path) -> datetime:
    return datetime.fromtimestamp(transcript.stat().st_mtime, tz=UTC)


def latest_diary_entry() -> datetime | None:
    if not DIARY_LOG.exists():
        return None
    stamps = [
        datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        for s in CHAT_SUMMARY_RE.findall(DIARY_LOG.read_text(encoding="utf-8", errors="replace"))
    ]
    return max(stamps) if stamps else None


def main() -> int:
    payload = read_payload()
    if payload.get("status") != "completed":
        return 0
    loop_count = payload.get("loop_count")
    if isinstance(loop_count, int) and loop_count >= 3:
        return 0

    transcript = transcript_path(payload)
    if transcript is None:
        return 0

    start = last_user_timestamp(transcript)
    latest = latest_diary_entry()
    if start is None or latest is None:
        return 0
    if latest > start or latest >= transcript_mtime(transcript):
        return 0

    message = (
        "Ghi một entry `chat-summary` cho phiên này vào Diary/conversation-log.md "
        "theo Rule 08 và research-diary skill (timestamp UTC thực, score 1-10, "
        "Request/Outcome/Files touched/Open questions/Sentiment). "
        "Kiểm tra đã xong: chưa có entry chat-summary nào sau lượt hỏi cuối cùng. "
        "Chỉ ghi Diary, không đổi code hay rule."
    )
    print(json.dumps({"followup_message": message}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
