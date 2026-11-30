# Rules Index

The single precedence table for `.cursor/rules/`. Every rule file points back here; **this file is the only place the order is defined.**

## Precedence (highest → lowest)

| # | Domain | Rule | Decides |
|---|---|---|---|
| 1 | **Correctness** | `04-science.mdc` | Math, numerics, seeds, evaluation protocol. A request for speed never justifies a wrong number. |
| 2 | **Safety** | `07-silent-control-flow.mdc` | No swallowed exceptions, no unrequested `print`/`raise`. |
| 3 | **Output style** | `02-scope-and-output.mdc` | What the reply says and how long it is. |
| 4 | **Scope** | `02-scope-and-output.mdc` | What work gets done — exactly what was asked, nothing more. |
| 5 | **Plain language** | `13-plain-language.mdc` | How a concept is explained when the vocabulary would be opaque. Refines #3, never lengthens the answer for its own sake. |
| 6 | **Docs** | `10-docs.mdc` | Where a doc lives, how it is written, docstring↔code agreement. |
| 7 | **Edit discipline** | `03-edit-discipline.mdc` | Read+grep before edit, red-team the docstring, contain the blast radius. Applies together with #4, not instead of it. |
| 8 | **Investigation & cost** | `05-investigate.mdc` | Read before answering, ground claims in code, detect the spiral. |
| 9 | **Reference & Git** | `09-docs-reference-git.mdc` | Reference folders read-only + excluded from tooling; git writes need an explicit request. |
| 10 | **Diary** | `08-diary.mdc` | When a research-log entry is written. |
| 11 | **Tooling** | `12-tooling-uv.mdc` | uv only; `uv.lock` is the source of truth. |

**Domain rules always apply** (`01` language, `02` scope, `03` edit discipline, `05` investigation, `06` memory, `07` safety, `08` diary, `13` plain language). They rarely collide with anything, so they sit outside the ranking.

## The single gate for asking the user

The agent asks **only** in these two situations (Rule 05 §5):

1. **Grounding gate** — about to change the system's behaviour from a *single* past observation (Rule 03 §3).
2. **Decision gate** — 2+ materially different, defensible ways to do the requested work, with no clear default.

Everything else is the agent's call. Use `AskQuestion` with 2–4 concrete options. A question the agent could answer itself is friction, not diligence.

## All rules

| # | File | Scope | One-line |
|---|---|---|---|
| 01 | `01-language.mdc` | always | Vietnamese prose outside code, English inside code and in docstrings |
| 02 | `02-scope-and-output.mdc` | always | Do exactly what was asked; minimal abstraction; short dense replies |
| 03 | `03-edit-discipline.mdc` | always | Read + grep before editing; red-team the docstring; contain the blast radius; ask before encoding a past observation |
| 04 | `04-science.mdc` | on numerics | Preserve math, shapes, numerics, seeds, protocol; never fabricate a method |
| 05 | `05-investigate.mdc` | always | Read before answering, default to action, ground claims in code, detect the analysis spiral, tool matrix |
| 06 | `06-memory.mdc` | always | MemoryGraph: retrieve once per chat, store findings scoring ≥6, exact call recipe |
| 07 | `07-silent-control-flow.mdc` | always | No `try/except`, `print`, `raise` without instruction |
| 08 | `08-diary.mdc` | always | Diary written at session end and for entries scoring ≥6 |
| 09 | `09-docs-reference-git.mdc` | on reference/git | Reference folders read-only + excluded from tooling; git writes need an explicit request |
| 10 | `10-docs.mdc` | on docs | Docs taxonomy by decision state; Vietnamese prose; docstrings match code; links verified |
| 11 | `11-main-py-style.mdc` | globs `main.py` | Research-code clarity, no parser abstraction |
| 12 | `12-tooling-uv.mdc` | on commands | uv replaces pip; always `uv run`; `uv.lock` committed |
| 13 | `13-plain-language.mdc` | always | Explain a concept once in plain Vietnamese when the vocabulary would be opaque; keep the standard term |

The `Scope` column is the **current frontmatter**. `always` = injected into every turn; the others are "Apply Intelligently" (`alwaysApply: false` + a `description`), so the agent pulls them in when the description matches the task. The token table below gives the measured cost of each.

## Loading discipline

- This INDEX is the cheap map. Load a specific rule only when the current task touches its scope.
- Don't load all 13 upfront — each costs tokens, and only eight are resident by default.

## Token cost of the always-applied set

Thirteen rule files exist; **eight carry `alwaysApply: true`** (`11-main-py-style` is glob-scoped to `main.py`, and `04`, `09`, `10`, `12` are "Apply Intelligently"). The always-resident text is **~55,300 bytes ≈ 13,820 tokens**. Per the official Cursor docs, `alwaysApply: true` is the most expensive of the four rule types — `alwaysApply: false` with a `description` becomes "Apply Intelligently", where the agent pulls the rule in only when the description matches the task.

| Rule | Bytes | When it must be resident |
|---|---:|---|
| `01-language` | 2,108 | always — language of every reply |
| `02-scope-and-output` | 6,315 | always — what work gets done |
| `03-edit-discipline` | 9,270 | always — any edit passes through the audit gate |
| `05-investigate` | 8,770 | always — read before answering |
| `06-memory` | 12,874 | always — retrieve at chat start |
| `07-silent-control-flow` | 3,597 | always — no swallowed exception, ever |
| `08-diary` | 5,960 | always — session-end logging must never be forgotten |
| `13-plain-language` | 6,380 | always — a finding the manager cannot read is a finding not delivered |
| `04-science` | 5,004 | only when touching math, numerics or protocol |
| `09-docs-reference-git` | 4,040 | only near the reference folders or a git write |
| `10-docs` | 6,872 | only when writing or moving a doc |
| `12-tooling-uv` | 2,557 | only when running commands |

**Applied.** Four rules (`04`, `09`, `10`, `12`) were demoted to `alwaysApply: false` with a description that states what the rule decides. The always-resident set is now **8 rules ≈ 55,300 bytes ≈ 13,820 tokens**, down from ≈ 16,400 — a saving of **~2,600 tokens per turn (16%)**. The rules left resident are the ones whose absence would silently break a guarantee: the edit gate, the investigation behaviour, the exception policy, the diary trigger, and the language of the reply. The risk of demotion is that a rule the agent forgets to pull in is a rule that does not apply; the mitigation is the description, because the description is what the agent matches against.

## How the set fits together

The set has **one** decision procedure, not three. In order:

1. Does this concern **scientific correctness**? → 04.
2. Does it concern **silence, swallowed errors, unrequested control flow**? → 07.
3. Is it about **what work gets done or how the reply reads**? → 02.
4. Is the answer going to use **a term the user may not know**? → 13 (define it once, plainly).
5. Is it about **a document or a docstring**? → 10 (where it lives, whether it matches the code), then 03 (how to edit it).
6. Is it about **the edit itself**? → 03.
7. Is it about **grounding in the past**? → 05 §1 (is it still true?), then 03 §3 (does it change the system → ask).
8. Is it about **reference code or git**? → 09.
9. Is it about **the diary**? → 08.
10. Is it about **the environment**? → 12.

If the question is still open after that, the agent **names the conflict and asks the user** (Rule 05 §5, decision gate) — it does not pick a side silently.

## Known overlaps and their resolutions

| Pair | Overlap | Resolution |
|---|---|---|
| 03 ↔ 05 | Both say "read before you edit" | 03 is the edit-specific rule (audit, red-team, containment); 05 is the general investigative behaviour and the tool matrix. 03 wins where they differ. |
| 02 ↔ 05 | "Default to action" vs "stop and ask" | 05 governs *doing* the task; 05 §5 governs going *beyond* it. Test: *if the request would still be satisfied if the agent stopped now, stopping is correct.* |
| 07 ↔ 11 | `print` / `try-except`: required in `main.py` or forbidden? | **Form vs. presence.** 11 fixes the *form* (plain `print`, plain `try/except`, no logging framework) in `main.py`; 07 decides *whether* to use them. 07's intent wins; `print` in `main.py` is the script's output channel, not debugging. |
| 07 ↔ 02 | 07 forbids `print`; 02 needs output | No conflict. 07 forbids `print` as *debugging*; 02 forbids *not answering*. The reply is the answer, not a print statement. |
| 03 ↔ 05 §1 | Both gate the use of past data | **Different gates.** 05 §1 = *grounding* (verify a past claim against current code before using it about the present). 03 §3 = *permission* (changing the system code from a past observation needs the user's go-ahead). |
| 02 ↔ 08 | Is diary writing opt-in or mandatory? | Diary is a **research record**, not scope expansion. 08 defines its own trigger: session end + entries scoring ≥6. |
| 01 ↔ 10 | Vietnamese prose vs English docstrings | **Resolved in 01**: prose outside code is Vietnamese; code — identifiers, comments, docstrings — is English. 10 restates the boundary. |
| 05 ↔ 09 | Which folders are excluded from analysis | **One list, in 09 §1**: `ACE_API__Gold_/`, `Reference-System/`, `Reference-System-md/`. 05 §1 treats those folders as the platform's API contract, not as this project's stale history. |
| 04 ↔ 07 | Custom `raise` vs "no raise" | 04 wins: `raise ValueError` for shape/dtype mismatches is required, not forbidden. |
| 06 ↔ 05 | Memories are context, not truth | 05 wins: verify a stored memory against the current implementation before relying on it. |
| 13 ↔ 01 | Plain Vietnamese vs technical terms kept in English | **No conflict.** 01 decides *which language* (prose Vietnamese, terms English); 13 decides *how simply*. A definition keeps the English term in parentheses and explains around it. Neither overrides the other. |
| 13 ↔ 02 | 02 caps reply length; 13 adds definitions | 13 **refines** 02: 02 still decides *whether* to explain and caps the answer at 20 lines of prose; 13 fills the gap where the vocabulary would be opaque. A definition replaces jargon rather than being appended to it, and the least load-bearing definitions are dropped first if the reply would grow too long. 13 also carries two exemptions (the user already used the term; the term is standard for the field) so it never becomes padding. |
| 13 ↔ 04 | Simplifying the wording vs preserving the number | 04 wins on content. A definition never alters a formula, a number, or a caveat that changes a reported result. |
| 13 ↔ 05 | Explaining terms vs the spiral | 05 §5 still governs scope. Explaining a term the user asked about is in scope; explaining the whole codebase is a spiral. |

## Rules are hypotheses too

A quantitative claim inside a rule file ("the script has three intentional prints") must be **verified against the code** before it is used as the basis of an action — the same standard Rule 05 §1 applies to the diary, docs and archives. When a rule and the code disagree, the code wins and the drift is reported.

## For the manager (the user)

This rule set is written for two readers: the **agent** that executes, and the **manager** that owns the research. The manager can read this INDEX and know exactly what the agent is and is not allowed to do, without reading the individual rule files.

The rules that exist because the manager asked for them:

| Rule | What it protects | Where the manager sees it |
|---|---|---|
| **03** | The code. Nothing outside the requested change moves; nothing is encoded from a single observation without a green light. | The Changed / Untouched / Open report at the end of every non-trivial edit. |
| **05** | The manager's **time**. No spiral, no heuristic from stale history, and a question instead of a silent hour. | The agent stops and asks with a fork instead of continuing on its own. |
| **09 §2** | The repository's **history**. Nothing is committed, pushed, branched or reset without an explicit instruction. | The working tree is left dirty on purpose; the commit is the manager's call. |
| **10** | The **documentation**. A doc lives where its certainty level belongs, and a docstring that contradicts the code is a defect. | The 5-point pre-finish checklist in Rule 10 §6; `Docs/README.md` stays the index. |
| **08** | The **research record**. The diary captures what a later session needs, without polluting every turn. | Entries appear at session end and are flagged when they score ≥6. |
| **13** | The manager's **comprehension**. A correct finding the manager cannot read is a finding not delivered. | Definitions appear inline, once, next to the term they explain. |

**The one-line summary of the whole set:** the agent does the work that was asked, reads the code rather than the documentation of the code, changes only what was asked to change, says when it is going beyond, and never touches git or the research record without being told to.
