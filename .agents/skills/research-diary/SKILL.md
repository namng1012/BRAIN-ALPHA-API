---
description: The research diary mechanics — entry templates for the three Diary/ files, the ISO-8601 UTC header format, the timestamp uniqueness rule, and how a new tag is registered. Use when writing a diary entry
alwaysApply: false
---

# Research diary — entry format

The policy — *when* to write, and the sentiment rubric — is in Rule 08 (`.cursor/rules/08-diary.mdc`). This skill holds the *format*. The authoritative templates also live in `Diary/README.md`; if the two disagree, `Diary/README.md` wins.

## The three files

```
Diary/
├── README.md
├── conversation-log.md   # chat summaries: what was asked, outcome, files touched, open questions
├── code-technique.md     # reusable coding patterns, non-trivial fixes, slicing tricks, layouts
└── methodology.md        # paper-worthy scientific decisions
```

Each file is **append-only**, sorted by timestamp (oldest at top, newest at bottom). Entries are separated by a blank line.

## Header format

```
## <ISO-8601 UTC> | <kind> | score: <1-10>
```

`<kind>` ∈ {`chat-summary`, `code-technique`, `methodology`}. One timestamp per entry, never reused in the same file — append `Z.1`, `Z.2` if two land in the same second.

**Timestamps** are UTC, ISO 8601, second precision: `YYYY-MM-DDTHH:MM:SSZ`. Source: the system reminder or `date -u +%FT%TZ`. Never invented.

## Templates

### `conversation-log.md`

```markdown
## <ts> | chat-summary | score: <n>

**Request:** <user's exact phrasing, ≤ 2 sentences>

**Outcome:** <what was done / what changed, ≤ 3 sentences>

**Files touched:** <one per line>

**Open questions:** <or "none">

**Sentiment:** <n> — <one-line reason>
```

### `code-technique.md`

```markdown
## <ts> | code-technique | score: <n>

**Where:** <file:line-range, or function name>

**Pattern:** <one-line name>

**Why:** <what problem it solves, what bug it prevented>

**Reusable in:** <other modules where the same pattern should apply>

**Sentiment:** <n> — <one-line reason>
```

### `methodology.md`

```markdown
## <ts> | methodology | score: <n>

**Decision:** <the choice that was made>

**Alternatives considered:** <one per line, with one-line reason each>

**Rationale:** <why this choice, citing domain convention when relevant>

**Impact on reported results:** <what changes if a reviewer asks us to flip this>

**Sentiment:** <n> — <one-line reason>
```

## Tags

Entries **may** carry a `**Tags:**` line with lowercase, hyphenated tags reused across entries so a topic can be pulled up in one search. Tags are **optional** — an entry without tags is still valid.

When a tag is used for the first time, add it to the table in `Diary/README.md`.

```bash
rg -o "\*\*Tags:\*\* (.+)" -r '$1' Diary/*.md | sort | uniq -c | sort -rn
```

## What never goes in an entry

- Raw tool output, file contents, long code snippets (point to file:line instead).
- The user's PII, API keys, paths under `~/.cursor/`.
- Anything the user said to keep private.
- Self-congratulation, restated code, filler.
