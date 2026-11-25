# Rules Index

Quick reference for all rules in `.cursor/rules/`. Read this first; load a specific rule only when you need its detail.

## Precedence (highest → lowest)

1. **Correctness** — `04-scientific-ml`, `09-research-paper` (merged content)
2. **Safety** — `13-no-silent-control-flow`
3. **Output style** — `15-no-yapping` > `07-output-format` > `12-do-only-what-asked`
4. **Scope** — `12-do-only-what-asked` (default for new work)
5. **Docs** — `20-docs-organization` (where a doc lives, how it is written; a docstring contradicting the code is a defect)
6. **Edit discipline** — `18-audit-before-edit` (audit before edit, contain the blast radius, ask before using past data)
7. **Time & grounding** — `19-no-history-heuristic-no-analysis-spiral` (history is not truth about the present; detect the spiral and ask)
8. **Git** — `17-no-unrequested-git` (no commit/push/branch without explicit request)
9. **Logging** — `14-diary-logging` (mandatory: every assistant turn ends with the diary touched)

## All rules

| # | File | Scope | One-line |
|---|---|---|---|
| 01 | `01-language.mdc` | always | Tiếng Việt for prose, English in code; keep technical terms in English |
| 02 | `02-research-behavior.mdc` | always | Investigate first, think before coding, default to action |
| 03 | `03-code-quality.mdc` | always | Minimalism, no over-engineering, single-responsibility functions |
| 04 | `04-scientific-ml.mdc` | always | Scientific operations & reproducibility (merged into 09; kept for back-compat) |
| 05 | `05-refactoring.mdc` | always | Read first, surgical changes, snapshot before modify |
| 06 | `06-performance.mdc` | always | Vectorize first, scale when justified |
| 07 | `07-output-format.mdc` | always | Concise, grounded, structured only when it helps |
| 08 | `08-tool-usage.mdc` | always | Explicit action, parallel calls when independent |
| 09 | `09-research-paper.mdc` | always | Research-paper hygiene; absorbed scientific-ml content |
| 10 | `10-tooling-uv.mdc` | always | uv replaces pip; always `uv run` |
| 11 | `11-main-py-style.mdc` | globs `main.py` | Research-code clarity, no parser abstraction |
| 12 | `12-do-only-what-asked.mdc` | always | Default priority: do exactly what is asked |
| 13 | `13-no-silent-control-flow.mdc` | always | No try/except/print/raise without instruction |
| 14 | `14-diary-logging.mdc` | always | Every assistant turn writes an entry to one of the 3 files in `Diary/`; score 1-10 is a label, not a filter |
| 15 | `15-no-yapping.mdc` | always | No yap; short, dense, complete replies |
| 16 | `16-reference-code-readonly.mdc` | always (globs list the protected folders) | Reference code is read-only; never edit, never copy verbatim |
| 17 | `17-no-unrequested-git.mdc` | always | Git writes (commit/push/branch/reset…) need an explicit user request; read-only git is fine |
| 18 | `18-audit-before-edit.mdc` | always | Read + grep before every edit; red-team the script against its own docstring; never change other components' behaviour as a side effect; ask before using past data to change the system |
| 19 | `19-no-history-heuristic-no-analysis-spiral.mdc` | always | History is a hypothesis about the past, never truth about the present; detect the analysis spiral (7 signals) and ask the user instead of burning time |
| 20 | `20-docs-organization.mdc` | always (globs `Docs/**`, `README.md`, `**/*.py`) | Docs taxonomy by decision state (`platform`/`system`/`research/{methodology,results,concept}`); prose in Vietnamese; docstrings must match the code; links and §-cross-references verified |

## Loading discipline

- Read this INDEX first (cheap).
- Load a specific rule only when the current task touches its scope (e.g. edit `main.py` → load 11; touch tensor math → load 04+09; write chat prose → load 15; edit any code → load 18).
- Don't load all 20 into context upfront — each one costs tokens.

## For the manager (the user)

This rule set is written for two readers: the **agent** that executes, and the **manager** that owns the research. The manager can read the INDEX and the table above and know exactly what the agent is and is not allowed to do, without reading the individual rule files.

The three rules that exist because the manager asked for them:

| Rule | What it protects | Where the manager sees it |
|---|---|---|
| **18** | The code. Nothing outside the requested change moves; nothing is encoded from a single observation without a green light. | The 3-line report at the end of every non-trivial edit: Changed / Untouched / Open. |
| **19** | The manager's **time**. No spiral, no heuristic from stale history, and a question instead of a silent hour. | The agent stops and asks with a fork instead of continuing on its own. |
| **17** | The repository's history. Nothing is committed, pushed, branched or reset without an explicit instruction. | The working tree is left dirty on purpose; the commit is the manager's call. |
| **20** | The **documentation**. A doc lives where its certainty level belongs, and a docstring that contradicts the code is a defect. | The 5-point pre-finish checklist in Rule 20 §6; `Docs/README.md` stays the index. |

**The one-line summary of the whole set:** the agent does the work that was asked, reads the code rather than the documentation of the code, changes only what was asked to change, says when it is going beyond, and never touches git or the research record without being told to.

## How rules interact

- **Conflict**: higher precedence wins for its domain. See precedence table above.
- **Scope**: `alwaysApply: true` rules apply everywhere. Rule 11 is the only one with `alwaysApply: false` — it loads only when a file matching its glob is open. Rule 16 is `alwaysApply: true`; its `globs` list the **protected folders**, not the trigger.
- **Override**: if the user explicitly contradicts a rule, the user wins — but the agent must surface the conflict in chat, not silently override.

## Known overlaps and their resolutions

These pairs touch the same topic. Each resolution is stated once, here, so no agent has to re-derive it.

| Pair | Overlap | Resolution |
|---|---|---|
| 12 ↔ 14 | Is diary writing opt-in or mandatory? | **Mandatory.** Rule 14 §Triggers is the single definition: every assistant turn ends with the diary touched. Rule 12's precedence list points at Rule 14 instead of restating a trigger. A turn that changes nothing gets a short breadcrumb (score 1–3), not a long entry. |
| 02 ↔ 19 §2 | "Default to action" vs "stop and ask" | **Execute the request, don't extend it.** Rule 02 governs *doing* the task; Rule 19 §2 governs going *beyond* it. Test: *if the request would still be satisfied if the agent stopped now, stopping is correct.* Two exceptions to the ask are listed in Rule 19 §2. |
| 11 ↔ 13 | `print` / `try-except`: required in `main.py` or forbidden? | **Form vs. presence.** Rule 11 fixes the *form* (plain `print`, plain `try/except`, no logging framework) in `main.py`; Rule 13 decides *whether* to use them. Rule 13's intent (no silence, no swallowed bugs) wins. `print` in `main.py` is the script's output channel, not a debugging statement. |
| 13 ↔ 15 | Rule 13 forbids `print`; Rule 15 needs output | **No conflict.** Rule 13 forbids `print` as *debugging*; Rule 15 forbids *not answering*. The reply is the answer, not a print statement. |
| 18 §3 ↔ 19 §1 | Both gate the use of past data | **Different gates.** Rule 19 §1 = *grounding* (verify a past claim against the current code before using it about the present). Rule 18 §3 = *permission* (changing the system code from a past observation needs the user's explicit go-ahead). |
| 05 ↔ 18 | Both say "read before you edit" | **Rule 05 is the refactoring-specific summary; Rule 18 is the general rule** and adds the red-team pass and the containment check. Rule 18 wins where they differ. |
| 04/09 ↔ 13 | Custom `raise` vs "no raise" | **04/09 win** (already stated in both): `raise ValueError` for shape/dtype mismatches is required, not forbidden. |
| 06 ↔ 11 | Vectorize vs readable loops in `main.py` | **11 wins for `main.py` only** (already stated in Rule 11's yield table). |
| 20 ↔ 12 | "Write the docs properly" vs "do only what was asked" | **20 defines the quality bar, 12 defines the scope.** Rule 20 applies to whatever the request touches; it never authorizes rewriting `Docs/` that nobody asked about. |

## Precedence, restated as a decision procedure

When two rules seem to disagree, the agent asks in this order:

1. Does this concern **scientific correctness**? → 04/09 decide.
2. Does it concern **silence, swallowed errors, or unrequested control flow**? → 13 decides.
3. Is it about **how the reply reads**? → 15 decides.
4. Is it about **what work gets done**? → 12 decides, then 19 §2 (does this go beyond the request?).
5. Is it about **a document or a docstring**? → 20 decides (where it lives, whether it matches the code), then 18 decides how to edit it.
6. Is it about **the edit itself**? → 18 decides.
7. Is it about **grounding in the past**? → 19 §1 decides, then 18 §3 (does this change the system? ask).
8. Is it about **git**? → 17 decides.
9. Is it about **the diary**? → 14 decides.

If the question is still open after that, the agent **names the conflict and asks the user** — it does not pick a side silently.
