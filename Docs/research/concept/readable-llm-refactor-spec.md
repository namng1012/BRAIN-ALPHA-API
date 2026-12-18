# Readable Alpha LLM — phased refactor specification

**Author:** Blind Reviewer | **Status:** proposed, subject to repository verification

**Source:** Operator-provided `readable-llm-issues.md`, sections 1–4. This specification is a design proposal, not proof of current implementation. The coding agent owns verification against actual source and installed dependencies; the Operator owns scope and rollout decisions.

## 1. Objective and invariants

Make readable alpha generation reliable, economical and semantically consistent while keeping the existing local model. Python owns expression semantics, structural verification and factual content. The LLM may improve presentation, but is not required for correctness or availability. A model outage must not discard an otherwise valid alpha solely because its readable presentation failed.

- Preserve original FASTEXPR semantics, operator/field identifiers, parameters, evaluation order and submission contracts. Never bypass the equivalence verifier for transformed expressions.
- Preserve the existing model, worker-level model reuse, global inference defaults and mail behavior. Trim the accidental trailing model-tag whitespace only after checking exact configured tag and consumers. Task-specific settings must not mutate the shared model instance.
- Preserve generation, simulation, qualification, Evolve, SPA, dispatcher, authentication and notification behavior. No new model, new agent, service, dependency or batch framework.
- No historical alpha data analysis, live BRAIN calls, submission, production cache changes or production runs. Use synthetic fixtures and mocked transport. Optional local inference benchmark only when the Operator authorizes it and no active workloads are affected.
- Small, reversible changes. Do not optimize parsing, broaden parser syntax, or add concurrency without evidence. Do not suppress integrity failures.

## 2. Baseline and proposed design

Reported production path: `ExpressionBuilder._explain` → `ReadableAlphaBuilder.explain` (AST, alias plan, hypothesis selection, hint selection) → `description.explain` (three-line description). Four LLM requests on the normal path; unused prose in Plan; no bounded request timeout; alias verification failure may discard an alpha. Report also identifies separate factual renderers and missing regression tests. Confirm these facts before editing.

Target path:

```text
Original FASTEXPR + supplied metadata
  -> parse AST
  -> factual representation + deterministic candidate plan
  -> optional ONE bounded structured LLM request
  -> validate proposal against candidate allowlists and name constraints
  -> compile aliases + verify expanded AST
  -> deterministic fallback + verify again on invalid proposal
  -> render readable comment and three-line description from shared facts
```

The LLM may select an eligible hypothesis/hint and suggest names only. No free-form economic claims, expression edits, invented fields or operator semantics. If metadata does not justify an economic hypothesis, use an explicit unknown/neutral candidate, not a fabricated story. Candidate IDs and names are data, never instructions. The benchmark/freeform path is separate from production and must be clearly labeled.

## 3. Phase 1 — Reliability (implement first)

1. Trace all production LLM call sites, existing exception boundaries, parser/verifier APIs, submission requirements and installed ChatOllama transport configuration. Establish what failure currently discards an alpha.
2. Add bounded request/client timeout for readable and description calls, scoped to those calls; preserve other consumers. Validate the actual supported timeout API against pinned versions. Use a finite overall per-alpha budget (propose a documented configurable default, validate it against expected queue/inference latency). No infinite retry, unbounded daemon threads or accumulation of abandoned calls. A client timeout does not prove server-side cancellation; document limitations. If the supported client cannot provide the needed bound, flag blocker rather than fake one.
3. Build deterministic fallback independent of LLM response. On invalid alias or expected verifier error, discard the whole unsafe plan (not only the offending name), rebuild deterministic aliases or no aliases, then verify again. Reserve all identifiers and prevent collisions, unused/forward aliases and cycles. Unexpected internal failures must remain distinguishable from model failures.
4. If deterministic verification fails or parser rejects syntax, do not submit an unverified transformed expression. Return original expression unchanged only if the existing submission contract explicitly permits it and the unchanged path is verified by tests; otherwise use the existing explicit rejection path. Do not silently widen parser grammar.
5. Add concise, bounded observability: attempt, success, timeout, transport/schema failure, invalid proposal, verifier rejection, fallback success/failure and parser rejection. Reuse existing logging/counters if practical; no full prompts, raw secrets or noisy per-token logs. Report counters per run where existing architecture supports it; no new telemetry service.

### Phase 1 acceptance

Synthetic regression tests for nested calls, kwarg, grouping, unary/binary/ternary, attr/index where supported; valid aliases; collision with identifiers/operators and each other; forward/unused references; changed operator or parameter; altered AST; malformed structured output; unavailable model; timeout; fallback verified; fallback itself rejected; unsupported syntax; unchanged expression policy; description fallback. Test a real mocked transport timeout path, not merely a mock that raises instantly. Ensure worker can proceed to the next synthetic alpha without retry storm or unbounded wait. Existing regression suite must remain passing or baseline failures explicitly documented. No assertion weakened to achieve green tests.

**Gate:** stop and report after Phase 1. Do not proceed without Operator approval.

## 4. Phase 2 — Efficiency (after Phase 1 acceptance)

Separate production `ReadablePlan` from legacy `Plan` used by `explain_freeform`/benchmark (names illustrative; follow repo conventions). Remove production prose fields and instructions that are discarded. Combine optional alias naming, hypothesis selection and hint selection in one bounded structured request. Example shape, not a mandatory API:

```json
{"aliases":[{"node_id":1,"name":"revision_signal"}],"hypothesis_id":2,"hint_id":0}
```

Candidate IDs must be valid for this expression; allow empty aliases and an unknown hypothesis. Validate schema, identifier grammar, length, collisions and candidate membership deterministically. No second request to repair invalid output. Use deterministic baseline when rejected. Keep low task-specific temperature (e.g. 0–0.2 as a starting proposal) and output budget derived from maximum aliases/schema size; do not blindly reduce context or global `num_predict`. Account for schema overhead and truncation. Preserve legacy benchmark path and model reuse.

Production description must no longer make an independent LLM request in the target path. Use existing deterministic description behavior as an interim renderer if the shared facts refactor is not yet implemented. Preserve required three-line contract and length limits; if that cannot be done safely, report a blocker instead of claiming one-call compliance.

### Phase 2 acceptance

For each synthetic alpha: at most one actual attempted LLM request, including failure paths; zero when deterministic mode/empty candidate plan permits it. Count underlying transport calls, not just wrapper invocations. No unused prose fields in production prompt. Benchmark path still works. Existing semantics/description tests pass. Measure prompt/output tokens and wall-clock latency where available; do not claim 4× speedup from request count alone. Phase gate: report and stop.

## 5. Phase 3 — Semantic consistency (after Phase 2 acceptance)

Unify existing AST factual extraction and description fact extraction into one authoritative representation, built once per alpha where practical. Prefer reuse of `ast_facts`, `render_facts` and existing metadata structures over a new generic framework. Retain fields, supported metadata, operator and parameter facts, tree/dependency relationships, and explicitly unknown facts. Distinguish observed transformation from a speculative hypothesis. Do not infer predictive direction, mechanism, or unit from identifier spelling alone.

Both readable comments and the platform three-line description consume these facts and the same validated selections. Renderers may differ in wording, length and format, but cannot contradict each other or the AST. `_facts_agree` keyword matching is not a semantic guarantee; correctness comes from constrained facts, deterministic rendering and verifier. Preserve description API and platform formatting, including existing truncation rules where required. Avoid duplicate parsing as a side benefit only if straightforward; no standalone parser performance rewrite.

### Phase 3 acceptance

Fixtures with ambiguous metadata, missing metadata, repeated fields, nested transforms, asymmetric binary operations and different time windows. Assert factual consistency between comment and description, no unsupported economic claim, valid format and AST equivalence. Test all fallback paths against the same facts. No history/live data. Phase gate: report and stop.

## 6. Phase 4 — Evaluation and decision (after Phase 3 acceptance)

Compare three paths on the same fixed synthetic fixture set: A baseline four-call path (capture baseline before editing or use isolated prior revision), B proposed one-call path, C deterministic-only. Do not reintroduce old production paths just to benchmark. Keep model, input set, machine and benchmark conditions comparable. Offline tests do not establish actual inference latency; label mocked timing separately. If local inference is approved, report cold/warm state, repeat count and concurrency; otherwise mark real latency unmeasured.

Metrics: expression equivalence, candidate validity, factual accuracy, description contract, readability (explicit rubric: meaningful names, clarity, no misleading claims), attempted requests, token counts if available, p50/p95 latency when sample size permits, timeouts, fallback frequency, failures and completion count. Report denominator and raw counts. A 90-alpha run theoretically changes from 360 normal-path requests to at most 90 (75% fewer), not a measured speedup. No historical alpha performance/Sharpe analysis.

Decision: retain optional LLM only if B provides meaningful readability benefit over C without integrity regression or unacceptable overhead; otherwise recommend deterministic-only. Operator decides final rollout/default. No unsupported claim of quality improvement.

## 7. Priority and scope boundaries

P0: unbounded hangs, loss of otherwise valid alpha due to presentation, integrity protection and missing regression coverage. P1: unused prose, repeated calls, split factual source, silent failure observability. P2/P3: task settings, model-tag trim, prompt hygiene, parser grammar extensions, repeated parsing and batching. Defer grammar extension, batch/concurrency and profiling-led optimizations unless independently approved. Do not treat structured output as proof of semantic accuracy.

## 8. Mandatory deliverable and phase protocol

Create `readable-llm-refactor-report.md` (use actual project documentation convention; return exact path). Append each phase and correction to the same report, preserving previous evidence. Each phase must include:

- Source-confirmed findings with file/function references; discrepancies with this proposal and rationale.
- Files modified and scope of diff; actual settings/schema and failure behavior.
- Exact tests/commands and outcomes, counts, baseline failures, skipped tests and reasons. Distinguish mocked from real inference evidence.
- Acceptance checklist and remaining risks/blockers; decisions requiring Operator approval.
- Status `COMPLETED`, `PARTIALLY COMPLETED`, or `BLOCKED`; recommendation `ACCEPT` or `BLOCK` for the current phase; smallest next action.

No chat-only deliverable. Maximum four review rounds per phase, stop earlier if accepted; only serious unresolved integrity/runtime risks justify extra rounds. Agent is repository-aware and should challenge unsupported Blind Reviewer assumptions using source evidence. Do not proceed to the next phase automatically. Never claim an unexecuted test passed or a production rollout was verified.
