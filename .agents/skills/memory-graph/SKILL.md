---
description: Persistent project knowledge graph (MemoryGraph MCP) — the exact store_memory / recall_memories call shapes, the eight server constraints, the session hook behaviour, and the strict rules on what may be stored. Use when retrieving prior findings, storing a new finding, or wiring the memory hooks
alwaysApply: false
---

# MemoryGraph — the project knowledge graph

The graph lives in `.cursor/memory.db`, reachable through the MemoryGraph MCP server (project scope, namespace `project-0-Brain-Alpha-API-memorygraph`, configured in `.cursor/mcp.json`).

This skill holds the *mechanics* of the graph. The *policy* — when to recall, when to store, what counts as a finding — is in Rule 06 (`.cursor/rules/06-memory.mdc`).

## The session hooks

`.cursor/hooks.json` wires two hooks to `.cursor/hooks/memory_hook.py`:

| Hook | What it does |
|---|---|
| `sessionStart` | Reads the graph and injects a briefing as `additional_context`, so prior findings are in the conversation before the first prompt. |
| `sessionEnd` | Reads the transcript of the session that just ended, extracts the durable findings, and writes them to the graph. |

The graph changes at the **edges** of a conversation, not only when the agent calls `store_memory`. The agent's explicit calls still work and are still the right tool for a fact discovered mid-task — the hook only sees the transcript at session end.

## The exact call shape that works

```json
{
  "type": "technology",
  "title": "<one line: the fact, not the topic>",
  "content": "<what was verified and how — file:line, command output, date>",
  "tags": ["<domain>", "<subsystem>", "<tool>"],
  "context": { "project_path": "/home/namduy1012/Desktop/Brain-Alpha-API" }
}
```

**Put every acronym and proper noun in `tags`.** The official guidance is explicit: *"Always include acronyms AS TAGS (e.g., `tags=["jwt", "auth"]`) — fuzzy search struggles with acronyms in content; tags provide exact match fallback for reliable retrieval."* A tag is the only reliable path back to a memory whose title mentions `MCP`, `SQLite` or a file name.

## Eight server constraints, each verified against the running server

1. **`context.project_path` is mandatory.** Without it the node has no `context_project_path` property, and every project-scoped tool (`get_recent_activity`, and `recall_memories`/`search_memories` when given `project_path`) filters the node out — the graph looks empty while `get_memory_statistics` still counts the row.
2. **Never pass numeric arguments.** Cursor's MCP bridge serializes numbers as strings and the server's schema rejects them: `importance`, `limit`, `offset`, `min_importance`, `days` all fail with `'<value>' is not of type 'number'/'integer'`. Omit them and take the server default.
3. **`type` must be one of** `task`, `code_pattern`, `problem`, `solution`, `project`, `technology`, `error`, `fix`, `command`, `file_context`, `workflow`, `general`, `conversation`. The tool description mentions `pattern` and `decision`; the enum does not contain them.
4. **`create_relationship.relationship_type` must be an enum member** (`RELATED_TO`, `SOLVES`, `CAUSES`, …), not a free-form string.
5. **Retrieval is fuzzy and narrow.** `recall_memories` matches on title, content and tags with fuzzy tolerance; a longer query does not retrieve more, it retrieves **less**. Verified 2026-11-30 on a 5-node graph: `"Rule 06"` → 1 hit, `"Rule 06 memorygraph"` → 0 hits, `"numeric"` → 2 hits. Query one or two keywords, shorten on a miss.
6. **The server does not track access.** `usage_count` stayed `0` and `last_accessed` stayed `null` across repeated recalls — the graph carries no "hot" signal, so relevance must come from the query, not from a ranking the server maintains.
7. **`create_relationship` accepts a free-text `context`** and auto-extracts it into `scope` / `components` / `conditions` / `evidence` / `temporal` / `exceptions` (`utils/context_extractor.py`). That structure is what `search_relationships_by_context` queries — pass a descriptive sentence, not a keyword.
8. **`memory_mode` does not exist.** The PyPI page documents `memory_mode: immediate | on-commit | session-end`, but a grep of the whole installed package returns zero hits — it is guidance for Claude Code, not a server setting. Setting it changes nothing.

## The hook implementation

```json
{
  "version": 1,
  "hooks": {
    "sessionStart": [
      { "command": "uv run python .cursor/hooks/memory_hook.py sessionStart", "timeout": 60 }
    ],
    "sessionEnd": [
      { "command": "uv run python .cursor/hooks/memory_hook.py sessionEnd", "timeout": 120 }
    ]
  }
}
```

The hook speaks MCP JSON-RPC over stdio to `~/.local/bin/memorygraph` itself, with `MEMORY_SQLITE_PATH` pointing at the project database. It runs the server as a subprocess, so it must not assume the server Cursor spawned is reachable — it starts its own.

Two facts about Cursor's hook surface, verified from the docs:

- **There is no hook-name environment variable.** The documented variables are `CURSOR_PROJECT_DIR`, `CURSOR_VERSION`, `CURSOR_USER_EMAIL`, `CURSOR_TRANSCRIPT_PATH`, `CURSOR_CODE_REMOTE`, `CURSOR_PLUGIN_ROOT`, `CLAUDE_PROJECT_DIR` — none of them names the hook. The hook therefore takes its identity from `argv[1]`, and `hooks.json` passes `sessionStart` / `sessionEnd` explicitly.
- **The transcript lives at** `~/.cursor/projects/<project-slug>/agent-transcripts/<session_id>/<session_id>.jsonl` — one directory per session, with the file named after it. A glob for `*/<session_id>.jsonl` under `~/.cursor/projects` finds nothing.

The PyPI page and `memorygraph.dev` advertise **"Session Briefings: Yes"** for both profiles. In the installed 0.12.4 the briefing machinery lives in `memorygraph/proactive/session_briefing.py` and is **not wired into the server** — `server.py` carries the comment *"Removed: intelligence_tools, integration_tools, proactive_tools (moved to experimental/)"*, and no tool exposes it. `MEMORY_SESSION_BRIEFING` still defaults to `true` in `config.py`, but toggling it has no effect. Do not build a workflow on it; use `get_recent_activity` instead, which is the working substitute.

## What the `sessionEnd` hook writes, and what it deliberately does not

The `sessionEnd` hook is a filter, not a transcriber. It keeps a section only when **all** of these hold:

- the message has a markdown heading (`## ` or `### `), so it is a structured answer and not a chat line;
- the heading carries a marker — `Verified`, `Root cause`, `Decision`, `Bug`, `drift`, `Rule`, `Gotcha`, `Lesson`, `Phát hiện`, `Rủi ro`, …;
- the body is substantial (≥ 200 characters);
- the body is not a diary draft (`**Tags:**`, `Sentiment`, `Files touched:` …).

Chat-shaped headings (`Đã xong`, `Còn một điểm`, `Trả lời`) are rejected outright. Titles are prefixed `[VERIFIED]` or `[HYPOTHESIS]` so a later retrieval cannot mistake a proposal for a fact. Duplicate titles are skipped, so `sessionEnd` firing twice does not double the graph. At most **3 nodes per session**.

**The agent's explicit `store_memory` remains the better path** for anything that must be indexed precisely: the hook writes whole sections, the agent writes one fact with a file:line pointer. When a finding is worth citing later, store it explicitly.
