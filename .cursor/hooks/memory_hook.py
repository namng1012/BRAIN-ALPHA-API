#!/usr/bin/env python3
"""Session hooks for the MemoryGraph MCP server.

sessionStart
    Reads the project knowledge graph and injects a compact briefing into the
    new conversation, so the agent starts with prior context instead of
    re-deriving it.

sessionEnd
    Reads the transcript of the session that just ended, extracts the durable
    findings, and writes them to the graph.

Both hooks talk to the server over stdio JSON-RPC; the server itself has no
daemon, so without these hooks the graph only changes when the agent
explicitly calls store_memory.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

SERVER = os.environ.get("MEMORYGRAPH_BIN", str(Path.home() / ".local/bin/memorygraph"))
DB_PATH = os.environ.get("MEMORY_SQLITE_PATH", "")
PROJECT_PATH = os.environ.get("CURSOR_PROJECT_DIR") or os.environ.get("CLAUDE_PROJECT_DIR") or ""
PROJECTS_DIR = Path.home() / ".cursor/projects"

# A briefing longer than this costs more context than it saves.
MAX_BRIEFING_CHARS = 4000


class MemoryGraph:
    def __init__(self, db_path: str):
        env = dict(os.environ)
        if db_path:
            env["MEMORY_SQLITE_PATH"] = db_path
        self.proc = subprocess.Popen(
            [SERVER, "--backend", "sqlite", "--profile", "extended"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            text=True,
            bufsize=1,
        )
        self._id = 0
        self._rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "cursor-hooks", "version": "1"},
            },
        )

    def _rpc(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        msg = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            msg["params"] = params
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("memorygraph closed the connection")
            data = json.loads(line)
            if data.get("id") == self._id:
                return data

    def call(self, tool: str, arguments: dict) -> str:
        result = self._rpc("tools/call", {"name": tool, "arguments": arguments})
        parts = [c.get("text", "") for c in result.get("result", {}).get("content", [])]
        return "\n".join(parts)

    def close(self) -> None:
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


def read_hook_input() -> dict:
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}


def db_path_for(project: str) -> str:
    if DB_PATH:
        return DB_PATH
    # A path that starts with a literal `~` is not a home directory: `Path()`
    # keeps it relative, so opening it writes a `~` tree under the repository
    # (a runaway copy of the project, megabytes per session). Expand first.
    return str(Path(project).expanduser() / ".cursor" / "memory.db")


def build_briefing(graph: MemoryGraph, project: str) -> str:
    """Summarise the graph into a context block for the new conversation."""
    stats = graph.call("get_memory_statistics", {})
    recent = graph.call("get_recent_activity", {})

    lines = []
    for block in (stats, recent):
        for raw in block.splitlines():
            text = raw.strip()
            if not text or text.startswith("**") and text.endswith("**"):
                continue
            lines.append(text)

    body = "\n".join(lines)
    if not body.strip():
        return ""
    if len(body) > MAX_BRIEFING_CHARS:
        body = body[:MAX_BRIEFING_CHARS].rsplit("\n", 1)[0]

    return (
        "## Project memory (from .cursor/memory.db)\n"
        "Prior verified findings for this project. Treat them as supporting context, "
        "not unquestionable facts: verify against the current code before relying on them.\n\n"
        f"{body}\n"
    )


def find_transcript(session_id: str) -> Path | None:
    """Locate the .jsonl transcript for a session id.

    Layout: ~/.cursor/projects/<project-slug>/agent-transcripts/<session_id>/<session_id>.jsonl
    """
    if not session_id:
        return None
    for project_dir in PROJECTS_DIR.iterdir():
        candidate = project_dir / "agent-transcripts" / session_id / f"{session_id}.jsonl"
        if candidate.exists():
            return candidate
    return None


# A section qualifies only if its heading carries one of these markers. A
# heading alone is not enough: the agent's chat headings ("Đã xong", "Còn một
# điểm") say nothing durable, and storing them fills the graph with chatter.
HEADING_MARKERS = (
    "Root cause",
    "root cause",
    "Verified",
    "verified",
    "Confirmed",
    "confirmed",
    "Decision",
    "decision",
    "Bug",
    "bug",
    "drift",
    "Fix",
    "fix",
    "Rule",
    "rule",
    "Gotcha",
    "gotcha",
    "Lesson",
    "lesson",
    "Note",
    "note",
    "Rủi ro",
    "rủi ro",
    "Ngang",
    "Phát hiện",
    "phát hiện",
    "Sai lệch",
)

# Headings that read like a chat turn, never like a finding.
REJECT_HEADINGS = (
    "Đã xong",
    "Xong",
    "Đã rõ",
    "Còn một điểm",
    "Trả lời",
    "Câu trả lời",
    "Đã đọc",
    "Đã hoạt động",
    "Báo cáo",
    "Tóm tắt",
    "Kết luận",
    "Cảm ơn",
    "Kết quả",
    "Bạn muốn",
    "Tôi sẽ",
    "Đơn giản",
)

# Words that mean the section is about the conversation, not the project.
REJECT_BODY = (
    "**Tags:**",
    "Sentiment",
    "conversation-log",
    "code-technique.md",
    "methodology.md",
    "AskQuestion",
    "Open questions:",
    "Files touched:",
)

# A heading that offers rather than states is a hypothesis, and Rule 06
# requires the distinction to be visible in the title itself.
HYPOTHESIS_HEADINGS = (
    "Đề xuất",
    "đề xuất",
    "Nên ",
    "nên ",
    "Có thể",
    "có thể",
    "Hypothesis",
    "hypothesis",
    "Nếu ",
    "nếu ",
    "Cách ",
    "cách ",
    "Nên làm",
    "gợi ý",
    "gợi ý",
)

MIN_HEADING_CHARS = 12
MIN_SECTION_CHARS = 200
MAX_SECTIONS = 3
MAX_TITLE_CHARS = 180


def split_sections(text: str) -> list[tuple[str, str]]:
    """Split one assistant message into (heading, body) pairs on markdown headings."""
    sections: list[tuple[str, str]] = []
    heading = ""
    body: list[str] = []

    for line in text.splitlines():
        if line.startswith(("## ", "### ")):
            if heading:
                sections.append((heading, "\n".join(body).strip()))
            heading = line.lstrip("#").strip()
            body = []
        elif heading:
            body.append(line)

    if heading:
        sections.append((heading, "\n".join(body).strip()))

    return sections


def classify_title(heading: str) -> str:
    """Prefix the title so a later retrieval cannot mistake a proposal for a fact."""
    if any(word in heading for word in HYPOTHESIS_HEADINGS):
        return f"[HYPOTHESIS] {heading}"
    return f"[VERIFIED] {heading}"


def extract_findings(transcript: Path) -> list[dict]:
    """Pull the durable findings out of a transcript.

    Strict filter: a section qualifies only when its heading carries a marker
    and its body is substantial. Chat turns and diary drafts are rejected.
    """
    findings: list[dict] = []

    for line in transcript.read_text(errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("role") != "assistant":
            continue
        content = record.get("message", {}).get("content")
        if not isinstance(content, list):
            continue

        for block in content:
            if block.get("type") != "text":
                continue
            text = block.get("text", "").strip()
            if not text:
                continue

            for heading, body in split_sections(text):
                if len(heading) < MIN_HEADING_CHARS:
                    continue
                if any(bad in heading for bad in REJECT_HEADINGS):
                    continue
                if not any(marker in heading for marker in HEADING_MARKERS):
                    continue
                if len(body) < MIN_SECTION_CHARS:
                    continue
                if any(bad in body for bad in REJECT_BODY):
                    continue
                findings.append(
                    {
                        "title": classify_title(heading)[:MAX_TITLE_CHARS],
                        "content": f"{heading}\n\n{body}"[:4000],
                    }
                )
                if len(findings) >= MAX_SECTIONS:
                    return findings

    return findings


def existing_titles(graph: MemoryGraph, project: str) -> set[str]:
    """The titles already stored for this project, matched exactly.

    `search_memories` returns a formatted text blob, so the titles have to be
    pulled out of it. A plain substring test against the whole blob would
    treat "Rule 06" as present when only "Rule 06 memorygraph" is stored.
    """
    blob = graph.call(
        "search_memories",
        {
            "tags": ["session-finding"],
            "search_tolerance": "strict",
            "project_path": project,
        },
    )

    titles = set()
    for line in blob.splitlines():
        line = line.strip()
        if not line.startswith("**"):
            continue
        # "**1. [VERIFIED] Some title** (ID: ...)"
        match = re.match(r"^\*\*\d+\.\s*(.+?)\*\*", line)
        if match:
            titles.add(match.group(1).strip())
    return titles


def store_findings(graph: MemoryGraph, project: str, findings: list[dict]) -> int:
    """Write findings, skipping any whose title already exists in the graph.

    sessionEnd can fire more than once for the same conversation (window close
    then user close); without this check the graph would grow duplicates.
    """
    existing = existing_titles(graph, project)

    stored = 0
    for finding in findings:
        title = finding["title"]
        if title in existing:
            continue
        graph.call(
            "store_memory",
            {
                "type": "general",
                "title": title,
                "content": finding["content"],
                "tags": ["session-finding", "brain-alpha-api"],
                "context": {"project_path": project},
            },
        )
        stored += 1
    return stored


def main() -> None:
    """Entry point selected by argv[1]; Cursor does not set a hook-name variable."""
    hook = sys.argv[1] if len(sys.argv) > 1 else ""
    payload = read_hook_input()
    project = PROJECT_PATH
    session_id = payload.get("session_id", "")

    if not project:
        print(json.dumps({}))
        return

    graph = MemoryGraph(str(Path(db_path_for(project)).expanduser()))
    try:
        if hook == "sessionStart":
            briefing = build_briefing(graph, project)
            print(json.dumps({"additional_context": briefing}))
        elif hook == "sessionEnd":
            transcript = find_transcript(session_id) if session_id else None
            if transcript and transcript.exists():
                findings = extract_findings(transcript)
                store_findings(graph, project, findings)
            print(json.dumps({}))
        else:
            print(json.dumps({}))
    except Exception:
        # A hook must never break the session it is decorating.
        print(json.dumps({}))
    finally:
        graph.close()


if __name__ == "__main__":
    main()
