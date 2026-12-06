# Rules Index

The single precedence table for `.cursor/rules/`. Every rule file points back here; **this file is the only place the order and the conflict resolutions are defined.**

## Precedence (highest → lowest)

| # | Domain | Rule | Decides |
|---|---|---|---|
| 1 | **Correctness** | `04-science.mdc` | Math, numerics, seeds, evaluation protocol. A request for speed never justifies a wrong number. |
| 2 | **Safety** | `07-silent-control-flow.mdc` | No swallowed exceptions, no unrequested `print`/`raise`. |
| 3 | **Output style** | `02-scope-and-output.mdc` | What the reply says and how long it is. |
| 4 | **Scope** | `02-scope-and-output.mdc` | What work gets done — exactly what was asked, nothing more. |
| 5 | **Data provenance** | `14-no-unrequested-history.mdc` | Cache / log / ledger / history only on explicit request. |
| 6 | **Secrets** | `17-secrets.mdc` | A credential never reaches a tracked file, a diary entry, a memory node or a chat reply. |
| 7 | **Plain language** | `13-plain-language.mdc` | How a concept is explained when the vocabulary would be opaque. |
| 8 | **Docs** | `10-docs.mdc` | Where a doc lives, how it is written, docstring↔code agreement. |
| 9 | **Edit discipline** | `03-edit-discipline.mdc` | Read+grep before edit, red-team the docstring, update it in the same edit, contain the blast radius. |
| 10 | **Investigation & cost** | `05-investigate.mdc` | Read before answering, ground claims in code, detect the spiral. |
| 11 | **Reference & Git** | `09-docs-reference-git.mdc` | Reference folders read-only; **every** git write needs an explicit request. |
| 12 | **Commit guard** | `16-commit-guard.mdc` | The machine that enforces Rule 09 §2 and Rule 15 §2. |
| 13 | **Diary** | `08-diary.mdc` | When a research-log entry is written. |
| 14 | **Tooling** | `12-tooling-uv.mdc` | uv only; `uv.lock` is the source of truth. |
| 15 | **Direct execution** | `15-direct-execution.mdc` | Obey the command; analyse only when asked; never commit without being told to. |

Domain rules always apply: `01` language, `02` scope, `03` edit discipline, `05` investigation, `07` safety, `14` data provenance, `15` direct execution. They rarely collide, so they sit outside the ranking.

## The single gate for asking the user

The agent asks **only** in these two situations (Rule 05 §5):

1. **Grounding gate** — about to change the system's behaviour from a *single* past observation (Rule 03 §3).
2. **Decision gate** — 2+ materially different, defensible ways to do the requested work, with no clear default.

**Exception.** Rule 15 §1 removes the third source of questions: a request that already contains its answer is not a decision gate. If the operator named the file, the value, the knob or the command, there is nothing left to ask.

Everything else is the agent's call. Use `AskQuestion` with 2–4 concrete options. A question the agent could answer itself is friction; the user's time is the scarce resource.

## All rules

| # | File | Scope | One-line |
|---|---|---|---|
| 01 | `01-language.mdc` | always | Vietnamese prose in chat and Docs, English in code and docstrings, standard terms stay English |
| 02 | `02-scope-and-output.mdc` | always | Do exactly what was asked; no over-engineering; short dense replies |
| 03 | `03-edit-discipline.mdc` | always | Read + grep before editing; red-team the docstring; update the docstring in the same edit; contain the blast radius; ask before encoding a past observation |
| 04 | `04-science.mdc` | on numerics | Preserve math, shapes, numerics, seeds, protocol; never fabricate a method |
| 05 | `05-investigate.mdc` | always | Read before answering, default to action, ground claims in code, detect the spiral, tool matrix |
| 06 | `06-memory.mdc` | on memory | MemoryGraph policy: retrieve once per chat, store findings scoring ≥6; mechanics in the `memory-graph` skill |
| 07 | `07-silent-control-flow.mdc` | always | No `try/except`, `print`, `raise` without instruction |
| 08 | `08-diary.mdc` | on diary | Diary written at session end and for entries scoring ≥6; format in the `research-diary` skill |
| 09 | `09-docs-reference-git.mdc` | on reference/git | Reference folders read-only + excluded from tooling; git writes need an explicit request |
| 10 | `10-docs.mdc` | on docs | Docs taxonomy by decision state; Vietnamese prose; docstrings match code; links verified |
| 11 | `11-main-py-style.mdc` | globs `main.py` | Research-code clarity, no parser abstraction |
| 12 | `12-tooling-uv.mdc` | on commands | uv replaces pip; always `uv run`; `uv.lock` committed |
| 13 | `13-plain-language.mdc` | on jargon | Explain a concept once in plain Vietnamese when the vocabulary would be opaque |
| 14 | `14-no-unrequested-history.mdc` | always | Cache / log / ledger / history only on explicit request; every answer says where its data came from |
| 15 | `15-direct-execution.mdc` | always | Obey the command; no unsolicited analysis; **never commit without being told to** |
| 16 | `16-commit-guard.mdc` | on commit | The pre-commit hook and the CI job that enforce Rule 09 §2 and Rule 15 §2 |
| 17 | `17-secrets.mdc` | on credentials | A secret never reaches a tracked file, a diary entry, a memory node or a chat reply |

`Scope` is the **current frontmatter**. `always` = injected every turn; the others are "Apply Intelligently" (`alwaysApply: false` + a `description`), pulled in when the description matches the task.

## Skills

A rule carries the *policy*; a skill carries the *mechanics* — the long call recipes, the exact file formats, the verified quirks. The split keeps the resident rule set small without losing the detail.

| Skill | Rule it serves | What it holds |
|---|---|---|
| `memory-graph` | `06-memory.mdc` | the `store_memory` call shape, the eight server constraints, the session-hook behaviour |
| `research-diary` | `08-diary.mdc` | the three entry templates, the header format, the tag registration |

Skills live in `.agents/skills/<name>/SKILL.md`. The rule says *when* and *why*; the skill says *how*.

## Loading discipline

- This INDEX is the cheap map. Load a specific rule only when the current task touches its scope.
- Don't load all 17 upfront — each costs tokens, and only seven are resident by default.

## Token cost of the always-applied set

Seventeen rule files exist; **seven carry `alwaysApply: true`** (`11-main-py-style` is glob-scoped to `main.py`; the rest are "Apply Intelligently"). The always-resident text is **~44,054 bytes ≈ 11,013 tokens**.

| Rule | Bytes | When it must be resident |
|---|---:|---|
| `01-language` | 1,505 | always — language of every reply |
| `02-scope-and-output` | 4,711 | always — what work gets done |
| `03-edit-discipline` | 11,342 | always — any edit passes through the audit gate |
| `05-investigate` | 9,175 | always — read before answering |
| `07-silent-control-flow` | 3,540 | always — no swallowed exception, ever |
| `14-no-unrequested-history` | 7,338 | always — provenance of the data behind every answer |
| `15-direct-execution` | 6,443 | always — obey the command; commit the edit |
| `04-science` | 4,702 | only when touching math, numerics or protocol |
| `06-memory` | 7,425 | only when the memory graph is involved |
| `08-diary` | 4,791 | only when a diary entry is written |
| `09-docs-reference-git` | 4,499 | only near the reference folders or a git write |
| `10-docs` | 6,026 | only when writing or moving a doc |
| `11-main-py-style` | 5,257 | only when editing `main.py` |
| `12-tooling-uv` | 2,559 | only when running commands |
| `13-plain-language` | 6,043 | only when the vocabulary would be opaque |
| `16-commit-guard` | 3,811 | only when a commit touches a protected path |
| `17-secrets` | 3,963 | only when a credential is in play |

**Why seven.** The resident set is the rules whose absence would silently break a guarantee: the edit gate, the investigation behaviour, the exception policy, the language of the reply, the provenance of the data behind an answer, and the operator's speed. The risk of demotion is that a rule the agent forgets to pull in is a rule that does not apply; the mitigation is the description, because the description is what the agent matches against.

**What the demotion bought.** `06`, `08` and `13` were `alwaysApply: true` and cost ~6,650 tokens **every turn** for guidance that only matters when the agent actually touches the memory graph, writes a diary entry, or meets an opaque term. Their mechanics moved to two skills; the resident set is now ~11,013 tokens instead of ~17,664.

## How the set fits together

The set has **one** decision procedure, not several. In order:

1. Does this concern **scientific correctness**? → 04.
2. Does it concern **silence, swallowed errors, unrequested control flow**? → 07.
3. Is it about **what work gets done or how the reply reads**? → 02.
4. Is the answer going to use **a term the user may not know**? → 13.
5. Is it about **the data behind the answer**? → 14.
6. Is a **credential** in play? → 17.
7. Is it about **a document or a docstring**? → 10 (where it lives, whether it matches the code), then 03 (how to edit it).
8. Is it about **the edit itself**? → 03.
9. Is it about **grounding in the past**? → 14 (may the past data be used at all?), then 05 §1 (is it still true?), then 03 §3 (does it change the system → ask).
10. Is it about **reference code or git**? → 09, then 16 (if a commit is at stake).
11. Is it about **the diary or the memory graph**? → 08, then 06 — and pull the matching skill for the mechanics.
12. Is it about **the environment**? → 12.

If the question is still open after that, the agent **names the conflict and asks the user** (Rule 05 §5, decision gate) — it does not pick a side silently.

## Known overlaps and their resolutions

| Pair | Overlap | Resolution |
|---|---|---|
| 03 ↔ 05 | Both say "read before you edit" | 03 is the edit-specific rule (audit, red-team, docstring update, containment); 05 is the general investigative behaviour and the tool matrix. 03 wins where they differ. |
| 02 ↔ 05 | "Default to action" vs "stop and ask" | 05 governs *doing* the task; 05 §5 governs going *beyond* it. Test: *if the request would still be satisfied if the agent stopped now, stopping is correct.* |
| 07 ↔ 11 | `print` / `try-except`: required in `main.py` or forbidden? | **Form vs. presence.** 11 fixes the *form* in `main.py`; 07 decides *whether*. 07's intent wins — `print` in `main.py` is the script's output channel, not debugging. |
| 07 ↔ 02 | 07 forbids `print`; 02 needs output | No conflict. 07 forbids `print` as *debugging*; 02 forbids *not answering*. The reply is the answer, not a print statement. |
| 03 ↔ 05 ↔ 14 | Three gates on past data | **Three different gates.** 14 = *provenance* (may the past data be used at all, and who asked). 05 §1 = *grounding* (verify a past claim against current code). 03 §3 = *permission* (changing system code from a past observation needs a go-ahead). 14 is the outermost. |
| 14 ↔ 05 §1 | 05 §1 says history is good for explaining *why* | 14 narrows it: history answers a question **about the past**; it does not answer a question **about what to do next** without being asked. Exceptions in 14 §3. |
| 14 ↔ 03 §3 | 03 §3 lets the agent ask before encoding a past observation | 14 is stricter: the default is **not to use** the past data at all. 03 §3's gate is a question; 14's gate is permission already granted (if 03's question was asked and answered yes, 14 is satisfied). |
| 14 ↔ 02 | 02 says "do exactly what was asked" | 02 says *how much* work; 14 says *where the data comes from*. |
| 14 ↔ 06 | 06 retrieves memories at chat start; the hook injects a briefing | The briefing is **context, not a specification**. A memory never substitutes for the operator's current request, and never unlocks a past-data source on its own. |
| 14 ↔ 08 | 08 writes the diary from the session's own observations | 08 records *this* session. Reading an older diary entry to shape an answer is history use and needs the operator's request. |
| 14 ↔ 09 | 09 §2 lets the agent read git history freely | Reading is allowed; using git history as **design input** needs the operator's request. |
| 14 ↔ 10 | 10 §6 requires every relative link in `Docs/` to be alive | Checking a link is a check of *document structure*, not a use of past content. Still allowed. |
| 02 ↔ 08 | Is diary writing opt-in or mandatory? | Diary is a **research record**, not scope expansion. 08 defines its own trigger: session end + entries scoring ≥6. Only an explicit "don't write the diary" stops it. |
| 01 ↔ 10 | Vietnamese prose vs English docstrings | **Resolved in 01**: prose outside code is Vietnamese; code — identifiers, comments, docstrings — is English. |
| 05 ↔ 09 | Which folders are excluded from analysis | **One list, in 09 §1**: `Docs/ACE_API__Gold_/`. 05 §1 treats that folder as the platform's API contract, not this project's stale history. |
| 04 ↔ 07 | Custom `raise` vs "no raise" | 04 wins: `raise ValueError` for shape/dtype mismatches is required, not forbidden. |
| 06 ↔ 05 | Memories are context, not truth | 05 wins: verify a stored memory against the current implementation before relying on it. |
| 03 ↔ 10 | Who owns the docstring? | 03 §1c owns the **edit** (update the docstring in the same edit as the code); 10 §5 owns the **rule** (a docstring must match the running code, and after an API-contract change the affected docstrings are re-scanned). Same requirement, two angles. |
| 13 ↔ 01 | Plain Vietnamese vs technical terms kept in English | **No conflict.** 01 decides *which language*; 13 decides *how simply*. A definition keeps the English term in parentheses and explains around it. |
| 13 ↔ 02 | 02 caps reply length; 13 adds definitions | 13 **refines** 02: 02 decides *whether* to explain and caps the answer at 20 lines of prose. A definition replaces jargon rather than being appended to it; the least load-bearing definitions are dropped first if the reply would grow too long. Two exemptions keep it from becoming padding. |
| 13 ↔ 04 | Simplifying the wording vs preserving the number | 04 wins on content. A definition never alters a formula, a number or a caveat that changes a reported result. |
| 13 ↔ 05 | Explaining terms vs the spiral | 05 §5 still governs scope. Explaining a term the user asked about is in scope; explaining the whole codebase is a spiral. |
| 15 ↔ 03 | "Read before you edit" vs "act, do not analyse" | **The read is not analysis.** 03 §1's minimal read (the touched function + its caller) is part of the edit. 03 §1b's full red-team pass is opt-in — it applies when the task is an investigation, not to a mechanical change. |
| 15 ↔ 09 §2 | Git writes need an explicit request | 09 §2 stands as written: **every** git write needs an explicit request, including the commit of the agent's own edit. 15 §2 says the same thing — the agent leaves the tree dirty. |
| 15 ↔ 16 | The rule says don't commit; the hook enforces it | 16 is the **enforcement** of 09 §2 / 15 §2, not a second policy. If the operator asks for a commit and the hook blocks it, the operator's instruction wins — `--no-verify` is the way to honour it. The agent never uses `--no-verify` on its own initiative. |
| 15 ↔ 05 §5 | The decision gate vs a request that answers itself | 15 §1 removes the gate when the operator named the file, the value or the command. The gate stays for a genuinely forked choice (2+ defensible ways, no default). |
| 17 ↔ 04 | A protocol credential vs a real one | 04 wins on scientific content: a credential that is part of a reproducible protocol (a test key, a fixture token) is described by its **role**, never by its value. |
| 06 ↔ 08 | The same event in two places | The diary is the narrative record, the graph is the retrievable index. Do not store the same event twice: 06 says store the *fact and its pointer*, 08 says write the story. |
| 08 ↔ 06 (skill) | Policy vs mechanics | The rule says *when* and *why*; the skill says *how*. Neither overrides the other. |

## Rules are hypotheses too

A quantitative claim inside a rule file ("the script has three intentional prints") must be **verified against the code** before it is used as the basis of an action — the same standard Rule 05 §1 applies to the diary, docs and archives. When a rule and the code disagree, the code wins and the drift is reported.

## For the manager (the user)

This rule set is written for two readers: the **agent** that executes, and the **manager** that owns the research. The manager can read this INDEX and know exactly what the agent is and is not allowed to do, without reading the individual rule files.

| Rule | What it protects | Where the manager sees it |
|---|---|---|
| **03** | The code. Nothing outside the requested change moves; nothing is encoded from a single observation without a green light; **the docstring is updated in the same edit as the code**. | The Changed / Untouched / Open report at the end of every non-trivial edit, including which docstrings were updated. |
| **05** | The manager's **time**. No spiral, no heuristic from stale history, a question instead of a silent hour. | The agent stops and asks with a fork instead of continuing on its own. |
| **09 §2** | The repository's **history**. Nothing is staged, committed, pushed, branched or reset without an explicit instruction — not even the agent's own edit. | The working tree is left dirty on purpose; the commit is the manager's call. |
| **16** | The **same** history, enforced by a machine. A commit that touches `.cursor/rules/` or `tests/` needs the `operator-approved:` marker. | The pre-commit hook refuses the commit and says why; CI refuses the push. |
| **10** | The **documentation**. A doc lives where its certainty level belongs, and a docstring that contradicts the code is a defect. | The 5-point pre-finish checklist in Rule 10 §6; `Docs/README.md` stays the index. |
| **08** | The **research record**. The diary captures what a later session needs, without polluting every turn. | Entries appear at session end and are flagged when they score ≥6. |
| **13** | The manager's **comprehension**. A correct finding the manager cannot read is a finding not delivered. | Definitions appear inline, once, next to the term they explain. |
| **14** | The manager's **intent**. The answer comes from the request in front of it, not from what the machine happened to remember. | Every answer can say where its data came from, when it was measured, and who asked for it. |
| **15** | The manager's **time**. The command is executed, not debated; the edit is finished and verified, not left half-done. | Every reply says what changed and that the tree is dirty; no plan slides unless analysis was requested. |
| **17** | The manager's **credentials**. A token stays in `.env` and `.brain/`, never in a tracked file or a reply. | The agent reports the shape of the problem and points at the file. |

**The one-line summary of the whole set:** the agent does the work that was asked, obeys the command instead of debating it, reads the code rather than the documentation of the code, keeps the docstring in step with the code it documents, changes only what was asked to change, says when it is going beyond, never stages, commits, pushes or rewrites history without being told to, never lets old data answer a question the manager did not ask, and never writes a credential where a stranger could read it.
