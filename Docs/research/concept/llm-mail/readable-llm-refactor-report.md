# Readable Alpha LLM Refactor — Phase 1 (Reliability) report

**Input spec:** `readable-llm-refactor-spec.md` · **Issues source:** `readable-llm-issues.md`
**Status:** COMPLETED · **Recommendation:** ACCEPT
**Scope of this round:** Phase 1 only. Phase 2–4 not started.

> **Current status (after Phase 4, Round 5):** the report below is a chronological log; this block is the state of the whole line of work.
> Phase 1–3: COMPLETED, accepted. Phase 4 offline evaluation: COMPLETED, including mandatory non-duplication (enforced in production by `builder._verified_rewrite` + `readable.repeated_computations`; `dRaw = 0` on all 14 fixtures in both paths, AST-equivalent 14/14) and operator-sharing safety (allow-list: an unknown or non-deterministic operator is never shared). Local FASTEXPR validity: VERIFIED. BRAIN runtime validity: UNVERIFIED (no platform call). Real-model benchmark: PREPARED, NOT RUN (`uv run python Docs/experiments/readable/eval_readable.py --real --repeats 3`) — model quality, token consumption and latency UNMEASURED. Baseline A: UNAVAILABLE. Production default unchanged; the working tree is dirty and nothing is committed.
> Sections: Phase 1 · Phase 1 acceptance · Phase 2 · Phase 3 · Phase 4 · Phase 4 Round 2 · Phase 4 Round 3 · Phase 4 Round 4 · Phase 4 Round 5.

## 1. Findings confirmed against the source

| Spec claim | Verified | Evidence |
|---|---|---|
| Four LLM requests per alpha | Có | `builder.py` `explain` (`Plan`), `_select_hypothesis`, `_select_hint`; `description.py` `_render_from_model` |
| No bounded request timeout | Có | No timeout anywhere in the chain; the ollama client is built with `timeout=None` (`ollama/_client.py:90`, `:119`) |
| Alias verification failure discards the alpha | Có | `explain` called `readable.verify_expansion` unguarded; `alpha_worker.generate` lets it propagate through `future.result()` |
| Missing regression tests for parser/verifier/selection | Có | No file in `tests/` touched `FastExprParser`, `verify_expansion`, `deterministic_choices`, `merge_model_names` |
| Model tag carries trailing whitespace | Có | `models.py:14` was `"...:Q4_K_M "` |

**Challenges to the spec, with source evidence:**

1. **The timeout cannot be a per-call `timeout=` kwarg.** `ChatOllama` (langchain-ollama 1.1.0) has no `request_timeout` field. Per-call kwargs are merged into the Ollama request body (`_chat_params`, `**kwargs` → `client.chat(**params)`), so a `timeout=` passed to `invoke` would be sent as an unknown request parameter. The only supported path is `client_kwargs` → `httpx.Client(timeout=...)` (`chat_models.py:944-957`). A client-level timeout also survives `bind()` and `with_structured_output()`, which a per-call kwarg would not.
2. **A client timeout is not a cancellation.** httpx resets the read timeout on every byte, so a slow but streaming server is never cut; when the client does give up, Ollama keeps generating. This is documented in `models.py` and is a residual limitation, not something the client can fix.
3. **The spec's "return original expression only if the contract permits it" is satisfied.** `main.py:646-650` (`simulation_payload`) submits the raw expression when `readable_expression` is falsy, so `([], source)` is a legal fallback and needs no verification (it is the input itself).

## 2. Files modified

| File | Change |
|---|---|
| `Functions/generation/llm/models.py` | `MODEL` trailing space removed; new `REQUEST_TIMEOUT_SECONDS = 120`; `local_llm(temperature=TEMPERATURE, timeout=None)` forwards `client_kwargs={"timeout": timeout}` |
| `Functions/generation/alpha_worker.py` | `self.llm = local_llm(timeout=REQUEST_TIMEOUT_SECONDS)`; import updated |
| `Functions/generation/llm/builder.py` | New `ReadableAlphaBuilder._verified_rewrite`; `explain` uses it instead of the unguarded `compile_aliases` + `verify_expansion`; docstring updated |
| `tests/test_alpha_worker_model.py` | The source-count assertion became `source.count("local_llm(") == 1` (same intent: one model built in the worker) |
| `tests/test_readable_pipeline.py` | New file, 25 tests (see §3) |

No change to `description.py`, to the prompts, to mail code, or to any other LLM consumer.

### Fallback behaviour (`_verified_rewrite`)

1. Verify the LLM-named plan as a whole.
2. On `ValueError` / `ParseError`, discard the whole plan (not only the bad name), rebuild the deterministic plan and verify it again.
3. If that also fails, return `([], source)` — the original expression, unaliased.

Each failure is appended to `ReadableAlpha notes`, so a fallback is never silent. `notes` is still not read on the production path (the `ReadableAlpha` object is rendered and dropped), which is the Phase 1 observability limit: it is recorded but not reported to a counter. No logging framework, telemetry or new output channel was introduced, per Rule 07 and the spec's "no new telemetry service".

### The `120 s` default

One HTTP request, not the whole alpha. It matches the inference ceiling already used by `scripts/ollama_maintenance.sh` (`--max-time 120`), and it is far above the ~1 s the worker measures per call. It bounds a wedged server; it does not bound a slow one (§1.2).

## 3. Tests and outcomes

Command: `uv run pytest tests/test_readable_pipeline.py -q` → **25 passed in 1.39 s**

| Acceptance item | Test |
|---|---|
| Nested calls, kwargs, grouping | `test_parser_reads_nested_calls_kwargs_and_grouping` |
| Unary / binary / ternary / attr / index | `test_parser_reads_unary_ternary_attr_and_index` |
| Variadic call, scientific number | `test_parser_reads_variadic_and_scientific_numbers` |
| Unsupported syntax, trailing comma, empty input | `test_parser_rejects_trailing_comma`, `test_parser_rejects_unknown_syntax` |
| Valid deterministic aliases verify | `test_verifier_accepts_the_deterministic_plan` |
| Self-reference, forward reference, unused alias | `test_verifier_rejects_a_self_reference`, `..._a_forward_reference`, `..._an_unused_assignment` |
| Changed operator / parameter / altered AST | `test_verifier_rejects_a_changed_operator`, `..._a_changed_parameter` |
| Alias collision with an identifier | `test_merge_model_names_keeps_python_nodes_and_rejects_a_collision` |
| Unique names, unique ids, postorder | `test_deterministic_choices_is_unique_and_never_shadows_an_identifier`, `..._are_emitted_in_postorder` |
| Fallback verified | `test_a_plan_that_fails_verification_falls_back_to_the_deterministic_one` |
| Fallback itself impossible → unchanged expression | `test_when_no_plan_verifies_the_expression_is_kept_unchanged` |
| Unavailable model | `test_explain_survives_an_unavailable_model` |
| Parser rejection policy | `test_explain_keeps_the_expression_when_the_parser_rejects_it` |
| Real mocked transport timeout | `test_a_silent_server_raises_a_timeout`, `test_explain_returns_the_deterministic_text_after_a_timeout`, `test_description_returns_the_deterministic_text_after_a_timeout` |
| Description fallback | last test above |
| Timeout on the httpx client, tag trimmed | `test_the_client_timeout_is_set_on_the_httpx_client`, `test_the_model_tag_has_no_trailing_whitespace` |
| Worker proceeds to the next alpha | No retry loop was added; a timeout is one `except Exception` in `builder.py` / `description.py`, then the deterministic text. Covered by `tests/test_generation_pool.py` (unchanged, passing) |

**The timeout tests use a real socket**, not a mock that raises: a loopback TCP server accepts the connection and never answers, and a real `ChatOllama` with `client_kwargs={"timeout": 0.2}` raises `httpx.TimeoutException` through the real httpx/ollama stack. No real inference is involved.

**Regression suite:** `uv run pytest tests -q` → **1124 passed, 1 skipped** (290.9 s). The skip is the pre-existing one, not introduced here. No assertion was weakened; the one changed assertion (`test_alpha_worker_model.py`) keeps the same intent.

## 4. Acceptance checklist

- [x] Bounded client timeout, scoped to the worker's model, other consumers unchanged (`mailer.py` still calls `local_llm(temperature=...)` with no timeout).
- [x] Deterministic fallback independent of the LLM response.
- [x] Unsafe plan discarded as a whole; deterministic plan rebuilt and verified again.
- [x] Identifier reservation and collision prevention unchanged and tested.
- [x] No unverified transformed expression can be emitted; the unchanged-expression path is the original input.
- [x] Parser grammar not widened.
- [x] Model unchanged (`LFM2.5-230M`), one model per worker.
- [x] FASTEXPR semantics preserved: the verifier still runs on every rewrite that is emitted.
- [x] No new dependency, agent, service or telemetry.
- [ ] Counters per run (spec §3.5): only recorded in `notes`, not surfaced. Deferred, see §5.

## 5. Remaining risks and open decisions

1. **`notes` is not reported.** The fallback reasons exist on the `ReadableAlpha` object but nothing reads them in production. Surfacing them needs a decision about the output channel (a summary line per run?), which the spec leaves open and which Rule 02/07 forbid adding unasked.
2. **A client timeout is not a server-side cancel** (§1.2). Ollama may keep generating after the client gave up, and a stream that keeps producing bytes is never cut.
3. **Phase 2 is untouched:** the `Plan` prose is still requested and discarded, and the four requests per alpha remain.
4. **`_select_hypothesis` / `_select_hint` still swallow exceptions silently.** They already fall back to the first candidate, and the spec's Phase 1 observability item is the one above.

## 6. Next action

Operator authorizes Phase 2 (efficiency: one bounded structured request, production schema separated from the benchmark `Plan`, deterministic description in the production path). No further Phase 1 work is needed unless the `notes` reporting is in scope.

---

# Round 2 (Blind Review corrections) — Phase 1 corrections

**Status:** COMPLETED · **Recommendation:** ACCEPT

The two remaining Phase 1 items were implemented. The deterministic fallback, the expression integrity protection, the model reuse and the Phase 1 regression tests were left as they were.

## R2.1 Source findings

| Question | Finding (source evidence) |
|---|---|
| Is there a total deadline today? | No. The client timeout (round 1) bounds inactivity only: httpx resets it on every byte (`httpx/_client.py`, `Timeout`), so a slowly streaming answer is never cut. |
| Can the deadline be enforced by `RunnableConfig.max_elapsed_time`? | No. Measured on language-core: `max_elapsed_time` is a metadata field; `invoke(..., config={"max_elapsed_time": 1})` on a silent server still waited 30 s, the HTTP timeout. |
| Can a per-call `timeout=` kwarg bound it? | No, same as round 1: `ChatOllama._chat_params` merges per-call kwargs into the Ollama request body. |
| What can bound an in-flight request? | Streaming. `ChatOllama.stream` yields one chunk per server event, and closing the generator closes the HTTP stream. Measured: a slow NDJSON server had its write fail with `BrokenPipeError` once the stream was closed. Structured output (`with_structured_output`, `json_schema`) streams too: the parser yields a validated object per chunk (measured with a `Literal` enum schema). |
| Is server-side inference cancelled? | No. The connection close stops the WRITE, but the Ollama protocol has no cancel call for inference already running. Not claimed otherwise. |
| Are the LLM counters visible to the parent? | No. The workers are `ProcessPoolExecutor` processes; `ReadableAlpha.notes` lives in the worker and the `ReadableAlpha` object is rendered and dropped. The profile is the only thing that crosses the process boundary (`main.py` `future.result()`). |

## R2.2 What was implemented

### Per-alpha deadline (P0)

- `Functions/constants.py`: `LLM_ALPHA_DEADLINE_SECONDS = 90` (documented; `None` disables it). It is the budget of one alpha's whole readable + description pipeline, not of one request.
- `Functions/generation/llm/deadline.py` (new): `Deadline` (monotonic, `expired()`, `remaining()`, `finite()`), `DeadlineExpired(TimeoutError)`, and `Deadline.ask(chain, messages, stats)`.
  - Unbounded deadline → plain `chain.invoke`, exactly as before.
  - Finite deadline → `chain.stream`, checked between chunks; on expiry the stream is closed and `DeadlineExpired` is raised.
  - A spent deadline raises before the stream is opened, so the next call costs nothing.
- `builder.ReadableAlphaBuilder.explain(..., deadline=None, stats=None)` makes its three calls (plan, hypothesis, hint) through `deadline.ask`.
- `description.explain(..., deadline=None, stats=None)` does the same for its one call.
- `ExpressionBuilder._explain` creates ONE `Deadline(deadline_seconds)` and hands it to both, so the readable form and the description share the budget.
- `AlphaWorker` builds the deadline seconds from the constant (`alpha_deadline_seconds`), one per alpha, so a cut alpha never poisons the next one.

**Limitation, returned as an Operator decision:** the deadline is checked between chunks, so the call is cut at the next chunk, and the wait for that chunk is bounded only by the HTTP timeout (120 s), not by the deadline. A strict in-flight deadline would need a timer that forcibly closes the stream from another thread while the model generates (the generator cannot be interrupted from outside). That was not implemented: it is exactly the "abandoned thread" the directive excludes, and the gain is bounded by one HTTP timeout. The two bounds together (90 s deadline + 120 s client timeout) are the supported mechanism.

### Observability (P1)

- `Functions/generation/llm/stats.py` (new): `LlmStats`, a lock-guarded counter set with `add`, `snapshot`, `merge`, `summary`. Two groups, kept apart:
  - **alpha-level:** `alphas`, `deterministic_fallbacks`, `original_fallbacks`, `parser_rejections`;
  - **request-level:** `requests`, `responses`, `timeouts`, `transport_failures`, `invalid_outputs`, `invalid_aliases`, `verifier_rejections`, `skipped_by_deadline`.
- One `LlmStats` per alpha in the worker, attached to the profile as `profile["llm_stats"]` (`AlphaWorker._with_stats`), merged by the parent in `RunLogic.generate_alphas` into one run total, and printed ONCE at the end of the generation as `[llm] ...` (new `RunDisplay.llm_stats` in `main.py`, via `Functions/display.py`'s `ProgressBar` log line conventions).

Where each counter is incremented:

| Counter | Site |
|---|---|
| `requests` | `Deadline.ask`, before the call (so a hung call is counted) |
| `responses` | `Deadline.ask`, on a returned answer |
| `timeouts` | `Deadline.ask`, on `DeadlineExpired` or `httpx.TimeoutException` |
| `transport_failures` | `Deadline.ask`, on any other exception |
| `invalid_outputs` | `Deadline.ask`, on `ValidationError` / `ValueError` |
| `skipped_by_deadline` | `Deadline.ask`, when the deadline is spent before the call |
| `invalid_aliases` | `builder.explain`, per name repaired by `merge_model_names` |
| `verifier_rejections` | `builder._verified_rewrite`, per rejected plan |
| `deterministic_fallbacks` | `builder._verified_rewrite` and `description._render_from_model` |
| `original_fallbacks` | `builder._verified_rewrite` when no plan verifies |
| `parser_rejections` | `builder.explain` when `FastExprParser` raises |
| `alphas` | `alpha_worker.AlphaWorker._with_stats` (once per generated alpha) |
The failures of `_select_hypothesis`, `_select_hint` and the description are counted by the same `Deadline.ask` they go through, so they are in the same counters, not in a separate set.

No prompt, no per-alpha line, no file and no new service: one line per run.

## R2.3 Files modified in round 2

`Functions/constants.py`, `Functions/generation/llm/deadline.py` (new), `Functions/generation/llm/stats.py` (new), `Functions/generation/llm/builder.py`, `Functions/generation/llm/description.py`, `Functions/generation/expression_builder.py`, `Functions/generation/secondary.py`, `Functions/generation/alpha_worker.py`, `main.py`, `tests/test_llm_deadline.py` (new), `tests/test_generation_pool.py`.

## R2.4 Tests

`uv run pytest tests/test_llm_deadline.py -q` → **18 passed**

| Correction item | Test |
|---|---|
| Overall deadline exhaustion | `test_a_deadline_expires_and_reports_zero_remaining`, `test_an_unbounded_deadline_never_expires` |
| Remaining calls skipped after exhaustion | `test_a_spent_deadline_skips_the_call_without_reaching_the_model`, and the 1 timeout + 2 skipped assertion of `test_explain_falls_back_deterministically_after_the_deadline` |
| Slow streaming response | `test_a_slow_stream_is_cut_between_chunks` (real httpx/ollama stack against a slow NDJSON server), `test_a_fast_answer_under_the_deadline_is_returned` |
| Deterministic fallback after timeout | `test_explain_falls_back_deterministically_after_the_deadline`, `test_the_description_falls_back_after_the_deadline` |
| Production counter accuracy | `test_a_parser_rejection_is_counted_and_still_raises`, `test_a_verifier_rejection_and_its_fallback_are_counted`, `test_an_original_expression_fallback_is_counted`, `test_an_invalid_answer_inside_the_chain_is_counted_as_invalid_output`, `test_a_transport_failure_is_counted_as_such` |
| Concurrent worker aggregation | `test_workers_merge_into_one_aggregate` (4 threads), `test_the_llm_counters_of_every_worker_are_aggregated_once` (real pool, 10 alphas, one `[llm]` line with `requests=40`) |
| Subsequent alphas still processed | `test_the_next_alpha_gets_a_fresh_budget` |

**Full suite:** `uv run pytest tests -q -p no:cacheprovider` → **1143 passed, 1 skipped** (299.7 s, after the last edit). The skip is pre-existing. No existing assertion was weakened.

**Mocked vs real:** the HTTP server is a real local socket and the client is a real `ChatOllama`; the slow answer is a real stream. No model is loaded and no inference happens, so no real inference latency is claimed.

## R2.5 Acceptance checklist

- [x] Supported ChatOllama client timeout preserved (`models.local_llm(timeout=...)`, unchanged in round 2).
- [x] Configurable monotonic deadline across readable and description (`const.LLM_ALPHA_DEADLINE_SECONDS`, one `Deadline` per alpha).
- [x] Remaining LLM calls skipped when the budget is exhausted.
- [x] Deterministic fallback used and verified (the verifier still runs on the emitted rewrite).
- [x] In-flight streaming request bounded: between chunks, stream closed; the strict version documented as a limitation.
- [x] HTTP inactivity timeout and total deadline are distinct mechanisms, documented as such.
- [x] No claim of server-side cancellation.
- [x] No abandoned thread, no retry, no extra model, no extra concurrency.
- [x] All requested counters, request-level and alpha-level, from every LLM call site.
- [x] One bounded aggregate line per run; no prompt dump, no per-alpha log, no persistent dataset.

## R2.6 Remaining limitations

1. **The deadline cuts at the next chunk.** The strict in-flight deadline (a timer closing the stream from another thread) is not implemented; it is the Operator's decision (§R2.2).
2. **The `[llm]` line is printed at the end of the generation**, not in the run summary mail. The mail is a separate consumer, and changing it was out of scope.
3. **A skipped alpha reports no counters.** A profile that is None carries no `llm_stats`; its calls, if any, are not counted. In practice a skipped alpha made no model call.
4. **The counters are per run, not persisted.** They are printed once and lost with the terminal, which is the "bounded summary" the correction asked for.


---

# Phase 1 acceptance

The Operator accepts the documented cooperative deadline limitation (§R2.6.1) and does not ask for a strict cancellation framework or extra concurrency. Phase 1 is **closed** on this report.

---

# Phase 2 (Efficiency) report

**Status: COMPLETED · Recommendation: ACCEPT** (for the Operator's review)

Goal: at most ONE actual LLM request per production alpha, zero when the deterministic-only path is taken, with the same verified output and the same fallbacks.

## P2.1 Source findings (confirmed before editing)

- `ReadableAlphaBuilder.explain` made three requests: `Plan` (`READABLE_PROMPT`, prose `implementation`/`hypothesis`/`hint`), `_select_hypothesis` (`HypothesisChoice`), `_select_hint` (`HintChoice`). `ExpressionBuilder._explain` then called `description.explain` for a fourth.
- The production path used only `plan.aliases` from the `Plan` answer; `implementation`, `hypothesis` and `hint` were discarded and re-rendered deterministically. The prose was paid for and thrown away.
- The implementation and the hypothesis text were already deterministic (`render_facts` / `factual_implementation`, `hypothesis_candidates`); the hint was already a fixed list. The model's only real contribution was renaming and choosing ids.
- `llm.bind(num_predict=32)` did **not** set an Ollama option: `num_predict` was forwarded to `ollama.Client.chat`, which rejects it (`TypeError: Client.chat() got an unexpected keyword argument 'num_predict'`). The old per-call budgets never reached the server; the model's global `num_predict=512` applied. Verified by calling a real `ChatOllama` against a local HTTP server.
- `with_structured_output(...).stream(...)` yields a Pydantic object after **each key** the JSON parser completes. An intermediate object is a valid-looking partial answer (e.g. `aliases` filled, `hint_id` still `None`), so "the last chunk wins" is what makes only the complete answer count.

## P2.2 What was implemented

1. **Production schema separated from the legacy one** (`builder.py`). `_planner` builds a per-expression `ReadablePlan`: `aliases: list[AliasChoice]`, `hypothesis_id: Literal[<ids of this expression>] | None`, `hint_id: Literal[0..3] | None`. It is a Pydantic model and not a class attribute because the enums depend on the expression (hypothesis ids) and the candidate set. `Plan` stays, unchanged in shape, as the legacy free-form schema of `explain_freeform` (benchmark).
2. **One production prompt** (`prompts.py`): `READABLE_PLAN_PROMPT` asks only for `aliases`, `hypothesis_id`, `hint_id` and the name constraints. No `implementation`, no `hypothesis` prose, no `hint` sentence, no instruction to write sentences. `READABLE_PROMPT`, `SELECT_PROMPT`, `SELECT_HINT_PROMPT` and `DESCRIPTION_PROMPT` remain for the benchmark and are labelled as such in the module docstring.
3. **One request** (`explain`): `deadline.ask(cls._planner(...), ...)` is the only call. `_chosen_hypothesis` and `_chosen_hint` read the ids out of the validated answer, and fall back to candidate 0 / hint 0 when the answer is missing or carries an id the schema did not offer. `_select_hypothesis` and `_select_hint` were removed.
4. **Deterministic description** (`description.describe`): the three lines are `deterministic_idea` / `deterministic_data` / `deterministic_operators`, trimmed to `PART_LIMIT`, the idea carrying the forced random-operator caveat. `ExpressionBuilder._explain` calls it; `description.explain` (the model path) stays for the benchmark.
5. **Task-specific settings on a copy** (`_planner`): `llm.model_copy(update={"temperature": PLAN_TEMPERATURE (0.0), "num_predict": plan_num_predict(MAX_ALIASES)})`. `model_copy` keeps the same HTTP client, so `REQUEST_TIMEOUT_SECONDS` still applies; the shared instance's temperature and `num_predict` are untouched (asserted in a test).
6. **Output budget derived from the schema** (`plan_num_predict`): `24 + 24 * max_aliases` = 312 tokens for 12 aliases, instead of the model default 512, with 24 tokens per alias entry as a generous ceiling.
7. **Fallback counters**: `stats.count_once` counts an alpha-level fallback once per alpha (a rejected plan followed by a rejected deterministic plan is one alpha that fell back, not two), while the request-level counters keep every event. `plan_fallbacks` counts requests whose answer did not arrive, and stays 0 when no request was attempted (deterministic-only). The `stats.py` docstring now states the two levels and their difference.
8. **Streaming**: `deadline._keep_complete` replaces `_combine`. Message chunks still add; a structured object is never summed with the next one (the parser re-emits every key it has seen, so summing duplicates the `aliases`), the last chunk is the answer, and the deadline is checked between chunks as before.

Preserved unchanged: `deterministic_choices`, `merge_model_names`, `_verified_rewrite`, `verify_expansion`, the `([], source)` last-resort fallback, the `Deadline`, the HTTP client timeout, `mask`-free `LlmStats` aggregation, the `explain_freeform` path.

## P2.3 Files modified

| File | Change |
|---|---|
| `Functions/generation/llm/builder.py` | `ReadablePlan` via `_planner`, `plan_num_predict`, `_plan_payload`, `_chosen_hypothesis`, `_chosen_hint`; `explain` makes one request; `_select_*` removed; `PLAN_TEMPERATURE = 0.0`; `Plan` documented as legacy |
| `Functions/generation/llm/prompts.py` | `READABLE_PLAN_PROMPT` added; module docstring separates production from benchmark prompts |
| `Functions/generation/llm/description.py` | `describe` added; `explain` documented as the model/benchmark path; module docstring updated |
| `Functions/generation/llm/deadline.py` | `_combine` → `_keep_complete` (last complete structured chunk, never a sum) |
| `Functions/generation/llm/stats.py` | `plan_fallbacks` counter, `count_once`, docstring on alpha-level vs request-level |
| `Functions/generation/expression_builder.py` | `_explain` imports `describe`; the description makes no request |
| `Functions/generation/alpha_worker.py` | Docstrings: the timeout covers one request, the description makes none |
| `tests/test_llm_deadline.py` | Slow-server answer is the production schema (the parser yields nothing on unknown keys); one-request assertions |
| `tests/test_readable_one_request.py` | New: 13 tests (§P2.4) |
| `Docs/research/methodology/readable-alpha.md`, `alpha-description.md` | Stale "3 calls / 2 tasks" text updated to one request |

No new dependency, model, agent or abstraction. The working tree is dirty; nothing was committed.

## P2.4 Tests and outcomes

Commands (all with `uv run`):

```text
uv run pytest tests/test_readable_one_request.py -q
  13 passed in 3.58s

uv run pytest tests/test_llm_deadline.py -q
  18 passed in 8.29s

uv run pytest -q -x --ignore=pytest-of-namduy1012
  1156 passed, 1 skipped, 12 warnings in 302.38s
```

The new tests (`test_readable_one_request.py`) count actual POSTs on a local HTTP server answered by a real `ChatOllama`:

- exactly one request for a production alpha, with `requests == 1` and `responses == 1`;
- zero requests when there is nothing to name (`rank(close)`), when `llm is None`, and after the deadline; `plan_fallbacks` stays 0 in the first case (no request was attempted, so no request fell back);
- one request, and a deterministic fallback, when the answer names a node that does not exist, has an invalid alias name or an out-of-range `hint_id` (no repair request);
- the production prompt contains no prose field; the legacy prompt and `Plan` still do;
- the output budget grows with the alias count and stays below 512;
- `model_copy` leaves the shared model at `(0.6, 512)` and gives the task `(0.0, 40)`; `PLAN_TEMPERATURE <= 0.2`;
- `description.describe` makes no request, returns exactly three labelled lines under the part limit, with the random-operator caveat;
- `ExpressionBuilder._explain` makes one POST and returns a deterministic description;
- the streamed answer is the last, complete chunk.

The two baseline failures in `test_llm_deadline.py` were assertions about the old three-call path (`requests == 3`, `skipped_by_deadline == 2`); they were rewritten to the one-request counts, not weakened. The slow-server fixture's answer was changed to the production schema because the JSON parser yields nothing for a key it does not know, so the old answer could not exercise the between-chunk deadline any more.

**Mocked vs real:** the HTTP server is a real local socket and the client a real `ChatOllama`; no model is loaded and no inference happens. No real inference benchmark was run (the Operator's approval was not given), so no latency or speedup claim is made. The theoretical change is 4 → 1 request (360 → 90 for 90 alphas), which is a request count, not a measured speedup.

## P2.5 Acceptance checklist

- [x] At most one attempted LLM request per production alpha, including failure paths (counted as POSTs).
- [x] Zero requests when the deterministic-only path is selected (empty candidate plan, no model, spent deadline).
- [x] No unused prose generated in production.
- [x] FASTEXPR equivalence still verified (`verify_expansion` unchanged; full suite green).
- [x] Complete deterministic fallback when the model is unavailable or invalid.
- [x] Valid three-line description (deterministic renderer, part limit, caveat).
- [x] No incomplete streaming object accepted (last chunk only, never a sum).
- [x] Request and fallback counters: events at request level, alphas at alpha level.
- [x] Existing regression tests pass (1156 passed, 1 skipped; baseline failures documented above).
- [x] Legacy benchmark path (`explain_freeform`, `Plan`, `description.explain`) preserved.
- [x] Scope: no Phase 3 work, no mail change, no new dependency, no global inference setting mutated.

## P2.6 Remaining limitations

1. **`hypothesis_id` and `hint_id` are optional in the schema.** The small model may leave them out; the fallback is candidate 0 / hint 0. Making them required was rejected: an answer without them would then be an invalid answer, and the spec forbids a repair request.
2. **The alias names are still repaired, not rejected, when unsafe** (`merge_model_names`: collision or bad grammar → deterministic name, note kept). The whole plan is still verified afterwards, and a rejected plan falls back to the deterministic one.
3. **The request budget is a ceiling, not a measurement.** `plan_num_predict` was checked against the schema, not against a real model's token count; a real inference run would confirm it does not truncate.
4. **The deadline still cuts at the next chunk** (§R2.6.1), accepted by the Operator.
5. **`description_llm` is now unused inside `_explain`** (`del description_llm`). It stays in the signature because `AlphaWorker.generate` and `Docs/experiments/spa/trial.py` call `_explain` with it; removing the parameter would be a wider change than this phase.
6. **The `[llm]` counters are not in the mail** (§R2.6.2), unchanged.

## P2.7 Smallest next action

Operator review of this report, then Phase 3 only if approved: unify `ast_facts` and the description facts into one representation per alpha.

---

# Phase 2, Round 2 (Blind Review corrections) — structured response completeness

**Status: COMPLETED · Recommendation: ACCEPT**

## R2.1 Source findings

The review's concern is real, and was confirmed against the installed packages rather than assumed:

- `langchain_ollama` 1.1.0 (`chat_models.py`, `with_structured_output`) streams through a `PydanticOutputParser`. The parser yields an object **after each JSON key** it completes, so the sequence is `aliases=[...]` → `aliases=[...], hint_id=...` and so on. The intermediate object is not a token prefix: it is a valid Pydantic object.
- With `hypothesis_id` and `hint_id` optional, that intermediate object validates. "The last object of the stream exists" was therefore not proof that the model finished, and the previous `_keep_complete` accepted it.
- `include_raw=True` keeps the raw `AIMessage` next to `parsed` and `parsing_error`. The raw message carries the final chunk's `response_metadata`, where `done_reason` is `"stop"` for a normal end and `"length"` when Ollama stopped on the token budget (checked on a local HTTP server: the metadata is present in the streamed message).
- On a cut stream the parser does **not** raise: `parsing_error` stays `None` and `parsed` holds the last partial object (checked with a JSON document cut at 40 characters: `R(aliases=[{'node_id': 'n004'}], hypothesis_id=None, hint_id=None)`). Only the raw text shows the truncation (`json.loads` fails).

## R2.2 What was implemented (smallest change)

1. `_planner` now builds the chain with `with_structured_output(schema, include_raw=True)` (`builder.py`). Same schema, same prompt, same one request.
2. `deadline._complete_structured` (`deadline.py`) is the single acceptance check, run inside `ask` on the structured answer:
   - a non-`None` `parsing_error` raises `ValueError`;
   - `raw.response_metadata["done_reason"] == "length"` raises `ValueError` (token-budget truncation, where the transport reports it);
   - a missing `parsed` raises `ValueError`;
   - otherwise the object is **rebuilt from the whole raw text** (`type(parsed).model_validate_json(raw.content)`), so a prefix cannot pass even if the parser produced it.
   The `ValueError` is counted as `invalid_outputs` by the existing handler, the call is not retried, and `explain` falls back to the deterministic plan (`plan_fallbacks`, plus `count_once` for the alpha-level fallback).
3. `explain` and `_chosen_hypothesis` / `_chosen_hint` read `plan["parsed"]` instead of the object directly (`builder.py`).

Not done, on purpose: no new parser, no thread, no dependency, no second request, no change to the schema (optional ids stay optional), no change to the model or its configuration.

## R2.3 Tests (all against the local HTTP test server, real `ChatOllama`, one POST counted per scenario)

In `tests/test_readable_one_request.py` (the handler gained `cut` and `done_reason`):

| Scenario | Test | Result |
|---|---|---|
| Complete valid structured response | `test_a_complete_answer_is_accepted` | accepted, `requests=1 responses=1` |
| Complete response, optional fields intentionally omitted | `test_omitted_optional_fields_in_a_complete_answer_are_accepted` | accepted, ids `None`, deterministic text emitted |
| Truncated JSON with an intermediate valid-looking object | `test_a_truncated_json_is_rejected_even_when_it_parses_to_an_object` | `ValueError`, `invalid_outputs=1`, `responses=0`, one POST |
| Token-budget exhaustion | `test_a_token_budget_stop_is_rejected` | `ValueError` ("token budget"), `invalid_outputs=1`, one POST |
| Interrupted stream after a valid-looking object | `test_an_interrupted_stream_falls_back_deterministically` | deterministic hypothesis and hint, `plan_fallbacks=1`, one POST |
| Deterministic fallback and counters | same test | `requests=1`, `plan_fallbacks=1`, `invalid_outputs=1` |
| At most one POST in every scenario | every test above asserts `len(RecordingHandler.requests) == 1` | passes |

Commands:

```text
uv run pytest tests/test_readable_one_request.py -q
  18 passed in 6.49s

uv run pytest tests/test_llm_deadline.py tests/test_readable_one_request.py \
    tests/test_readable_pipeline.py tests/test_generation_pool.py tests/test_description_text.py -q
  80 passed in 15.65s

uv run pytest -q --ignore=pytest-of-namduy1012
  1158 passed, 1 skipped, 3 failed in 302.83s
```

The three failures are in the SIGTERM / stop-mail tests (`test_run_signals.py`, `test_stop_without_notify.py`, `test_mail_stop_integration.py`). Each passes when re-run on its own (1 passed, 3 passed), and none imports or exercises the LLM path: they are timing-dependent subprocess tests, and their flakiness under a full-suite load is pre-existing, not introduced by this change.

**Mocked vs real:** a real local socket with a real `ChatOllama`; no model loaded, no inference. The "token budget" case is the `done_reason: length` metadata the transport really sends, not a real generation that hit its limit.

## R2.4 Remaining limitations

1. **`done_reason` covers `stop` and `length`.** Other reasons (`load`, `unload`) carry no content and already fall in the parser-error branch.
2. **An interrupted TCP stream without `done_reason`** is caught by the raw-text re-validation (the JSON is incomplete), which is the reason the raw text is checked and not only the metadata.
3. **The re-validation parses the JSON twice** (once in the parser, once here). The text is a few hundred tokens; no separate parser was written.

## R2.5 Files changed in round 2 and final verification

| File | Change |
|---|---|
| `Functions/generation/llm/builder.py` | `_planner` uses `with_structured_output(..., include_raw=True)`; `explain`, `_chosen_hypothesis`, `_chosen_hint` read `plan["parsed"]` |
| `Functions/generation/llm/deadline.py` | `_complete_structured` (complete answer only: parsing error, `done_reason == "length"`, missing object, re-validation from the whole raw text); module docstring updated |
| `tests/test_readable_one_request.py` | The recording server gained `cut` and `done_reason`; 5 tests added (complete, omitted optional fields, truncated, token budget, interrupted → fallback) |

Re-verified after the round:

```text
uv run pytest tests/test_readable_one_request.py tests/test_llm_deadline.py \
    tests/test_readable_pipeline.py tests/test_generation_pool.py tests/test_description_text.py -q
  80 passed in 15.68s
```

**Status of Phase 2 after round 2: COMPLETED · Recommendation: ACCEPT.** No real inference was run, so no latency or quality claim is made. The working tree is dirty; nothing was committed.

---

# Phase 2, Round 3 (final targeted corrections)

**Status: COMPLETED · Recommendation: ACCEPT**

## R3.1 Terminal completion

**Source finding (verified on the installed packages, not assumed):** `langchain_ollama` puts the final Ollama chunk's metadata on the last `AIMessageChunk` (`response_metadata` with `done: true` and `done_reason`, `chat_models.py::_iterate_over_stream`). A server that sends a complete JSON document and then closes the connection **without** that chunk leaves `response_metadata` empty: `done` is `None` and `done_reason` is `None` (checked with a local HTTP server). The parser still returns a valid object and `parsing_error` stays `None`, so the raw-JSON check alone accepted it. The review's edge case was real.

**Correction (smallest):** `deadline._complete_structured` now requires `raw.response_metadata["done"] is True` before returning the answer; a missing terminal event raises `ValueError`. `done_reason == "length"` is checked after it, as before. Nothing else changed: optional fields stay optional, the JSON is still re-validated from the whole raw text, the fallback and counters are the existing ones, and the request count is unchanged (one POST; the rejected answer is not retried).

**Test:** `test_a_stream_that_ends_without_the_terminal_event_is_rejected` (the recording server gained `terminal`): it asserts the `ValueError`, `invalid_outputs=1`, `responses=0`, one POST for that alpha, and that a second alpha still gets its deterministic text from its own single POST.

## R3.2 Regression failures: not attributable to these changes

The three tests run real `main.py` child processes and stop them with SIGTERM after a fixed `sleep(12)`; they assert the child is still alive at that moment.

- Each passes alone, and the three pass together (6 passed in 67.91s; the pair 3 passed in 48.93s).
- Repeating the group, **a different test fails each time** (`test_a_run_that_is_stopped_twice_still_mails_its_csvs`, then `test_a_stop_mail_ends_the_run_and_the_run_still_mails_its_csvs`, then `test_a_run_without_the_notify_feature_stops_on_sigterm`), with the same message: `the run ended before it was stopped` (`poll()` returned 1). A failure that moves between tests is timing, not a deterministic regression.
- The child exits with code 1, not a hang: the run finished or crashed **before** the 12 s mark, so the race is between the child's own progress and the fixed sleep, under the load of a full suite (and of the long-running local server on this machine, `main.py --serve --mail`, which shares the CPU and the Ollama server).
- None of these tests imports the readable/description path; they set `BRAIN_NO_LLM=1` or run the notify/stop path of `main.py`.

Conclusion: baseline timing instability. No signal or mail behaviour was modified, and no assertion was weakened.

## R3.3 Version documentation

`langchain-ollama` installed version: **1.1.0** (`uv pip show`, pinned `>=1.1.0` in `pyproject.toml`, `uv.lock`). Round 2's text said 0.x; it is corrected above. The Phase 1 report's 1.1.0 was right.

## R3.4 Tests

```text
uv run pytest tests/test_readable_one_request.py -q
  19 passed in 6.93s
```

The full-suite failures remain the SIGTERM timing tests described in R3.2; the readable, deadline, pool and description tests pass.

---

# Phase 3 (Semantic consistency)

**Status: COMPLETED · Recommendation: ACCEPT**

## P3.1 Source-confirmed findings

The spec's claim was confirmed: one alpha's facts were extracted twice, from two different inputs, by two code paths.

| Where | What it extracted | From |
|---|---|---|
| `readable.ast_facts` | fields (id + first sentence), steps (operator, definition, parameters, operands in written order) | AST + catalog |
| `readable.factual_implementation` | fields, calls, parameters | AST + catalog, by a second walk |
| `description.data_facts` | fields (id, description, dataset, type) | `profile["data"]["fields"]` |
| `description.operator_facts` | one record per call (operator, level, description, config) | `profile["levels"]` |
| `description.deterministic_idea` | field ids with a description | `profile["data"]["fields"]` |

Two consequences. The comment followed the AST while the description followed the profile, so a drift between them could make the two artifacts name different fields, and nothing would report it. And the hypothesis candidates were built from the profile's field list, not from the fields the expression really reads.

## P3.2 The shared representation

`readable.semantic_facts(root, source, profile, operators)` is `ast_facts` extended, not a new framework (the spec asked to prefer exactly this). It keeps the AST structure and adds:

- Per field: `dataset`, `type`, `known` (whether the catalog describes it).
- Per step: `depth` (AST distance from the root), `level` (the build stage, from `profile["levels"]`), `windows` (the parameters that are temporal windows, kept as written). The operands stay in written order, so an asymmetric call keeps its left/right roles, and a nested call stays an operand of kind `call` with its operator.
- `operators`: each distinct operator once, with definition, level and call count.
- `unknowns`: one record per missing fact (field without description, operator without definition), so a gap is stated rather than silent.

Built once per alpha in `ReadableAlphaBuilder.explain`, before the hypothesis candidates, and passed to the description by `ExpressionBuilder._explain`. `explain` gained an optional `facts` dict that it fills; `describe` gained an optional `facts` argument. Both defaults keep the old behaviour, so every existing caller is unchanged.

## P3.3 Hypothesis and hint selection

`hypothesis_candidates` now reads the shared fields when given: a field the expression does not read yields no candidate, and a field the catalog does not describe yields none either. With nothing described, the only candidate is `f0_no_metadata`, which claims no mechanism. The ids are unchanged (`f0_repricing`, `f0_co-movement`, ...), so the constrained schema and the pinned tests are unaffected. The selected `hypothesis_id`, `hint_id` and aliases travel in `facts["selections"]`; the comment is the only consumer of that choice today, and the description quotes the same fields and operators.

## P3.4 What did not change

- `_facts_agree` stays a keyword check. As the spec says, it is not a semantic guarantee; it decides only whether the rendered comment needs the `factual_implementation` fallback, and both renderers read the same facts.
- The readable comment format, the three-line contract, the length limits, the random-operator caveat, AST equivalence and the original-expression fallback are untouched.
- No economic meaning is derived from a field id: a field named `returns` whose description says something else is quoted as the catalog says it (test: `test_ambiguous_metadata_is_not_resolved_by_the_field_name`).

## P3.5 Files

- `Functions/generation/llm/readable.py` — `semantic_facts` added; `hypothesis_candidates` takes the shared facts.
- `Functions/generation/llm/description.py` — `describe`, `deterministic_data`, `deterministic_operators` take the shared facts.
- `Functions/generation/llm/builder.py` — one facts build per alpha; optional `facts` output.
- `Functions/generation/expression_builder.py` — passes the facts from the readable form to the description.
- `tests/test_semantic_facts.py` — new.

## P3.6 Tests

The fixtures cover what the acceptance asks for: ambiguous metadata, missing metadata, repeated fields, nested transforms, asymmetric binary calls and different time windows.

```text
uv run pytest tests/test_semantic_facts.py tests/test_readable_one_request.py tests/test_readable_pipeline.py tests/test_llm_deadline.py -q
72 passed in 16.03s

uv run pytest -q --deselect tests/test_run_signals.py --deselect tests/test_stop_without_notify.py --deselect tests/test_mail_stop_integration.py
1 failed, 1165 passed, 1 skipped, 6 deselected in 239.18s (0:03:59)
```

The one failure was `test_two_runs_integration.py::test_the_server_survives_a_stopped_run_and_a_second_run`, which passes alone (2 passed in 42.76s) and is the same subprocess timing class as R3.2. `test_evolve_ledger.py::test_a_run_that_collects_keeps_the_share_of_the_constant` failed once under `-x` (0.178 against 0.2 ± 0.02, a 4000-draw sample) and passes on its own file. The SIGTERM/stop-mail tests stay on the backlog item, untouched.

## P3.7 Acceptance checklist

- [x] One representation, built once per alpha where practical.
- [x] Fields, metadata, operators, parameters, order, nesting, windows, unknowns retained.
- [x] Comment, description, deterministic fallback and the plan read the same facts.
- [x] Explicit neutral candidate when metadata justifies no mechanism.
- [x] Phase 1/2 guarantees intact: one request at most, zero for deterministic, no change to deadline/validation/stats.
- [x] No history or live data.

**Risks:** `windows` is a numeric-parameter heuristic (a numeric positional argument that is not a field is treated as a window); it is a fact label only, nothing renders from it yet. The description's field list now follows the AST rather than the profile, which is the intended correction but changes the text when the two disagree.

**Smallest next action:** Phase 4 needs the Operator's approval; the benchmark path (`explain_freeform`) is still separate and labelled.

---

# Phase 3, Round 2 (blind review corrections + non-duplication)

**Status: COMPLETED · Recommendation: ACCEPT**

The shared representation of Round 1 is kept as accepted. The corrections below are the targeted ones the review asked for.

## R2.1 Shared hypothesis consumption

**Finding:** the hypothesis text was selected in `builder.explain` and rendered only in the comment; `description.deterministic_idea` wrote its own economic sentence from the field ids. Two renderers, two claims.

**Correction:** `describe` reads `facts["selections"]["hypothesis"]`, the text of the validated selection, and `deterministic_idea(profile, facts, hypothesis)` states the observed fields and then that one hypothesis, prefixed `Hypothesis, not established:`. With the neutral selection (`f0_unknown`) the Idea line names no mechanism. Different wording, one claim, still zero requests.

**Tests:** `test_the_same_selected_hypothesis_reaches_both_renderers` (parametrised over the neutral and two field candidates) asserts the selected sentence appears in the comment and in the Idea line, and that the neutral selection produces no mechanism in either.

## R2.2 Temporal parameter classification

**Finding:** the Round 1 heuristic called every numeric positional argument a window. `signed_power(x, 2)` was therefore reported with a "window" of 2, which it is not.

**Correction:** the role comes from the platform signature in `cache/operators.csv` (`expression`, e.g. `ts_mean(x, d)`). `signature_parameters` reads the positional slot names; `parameter_role` maps `d`/`days`/`lookback` to `window`, `lag`, `k`, `constant`, `rettype` to their own roles, and anything else to `unknown`. Each parameter is kept in `parameters_classified` with its role; `windows` keeps only the `window` ones. An operator the table does not list, or a slot beyond its signature, is `unknown` and its value is kept as written. Keyword parameters are classified by name. No taxonomy was invented: the table is the authority.

**Tests:** `test_a_d_slot_is_a_temporal_window`, `test_a_non_temporal_numeric_parameter_is_not_a_window` (`signed_power(close, 2)`), `test_an_operator_absent_from_the_table_has_an_unknown_role`, `test_a_keyword_window_is_classified_by_its_name`, `test_different_windows_are_different_computations`.

## R2.3 Economic hypothesis eligibility

**Finding:** a non-empty description was treated as enough: the first field candidate was the default, so an invalid or missing answer still asserted a repricing story.

**Correction:** `hypothesis_candidates` is now the neutral candidate (`f0_unknown`, always first, claiming no mechanism) followed by the field candidates (`field_mechanism_candidates`, unchanged shapes, always caveated). The LLM schema is built from that list, so it can only answer with an eligible id, and `_chosen_hypothesis` falls back to the neutral candidate, not to a mechanism. The Idea line and the comment both keep the random-operator caveat. No retrieval, no new framework.

**Tests:** `test_the_neutral_candidate_is_offered_even_when_metadata_exists`, `test_a_non_empty_description_is_not_evidence_for_a_mechanism`, `test_an_invalid_selection_gets_the_neutral_hypothesis_and_one_request`.

## R2.4 Duplication

**Structural (`compile_aliases`):** a subtree whose exact AST signature was already named reuses that name instead of adding a second assignment. The key is `node_signature`, literal tokens included, so `ts_mean(x, 22)` and `ts_mean(x, 66)` stay two computations and reversed operands of an asymmetric call stay two. A body that is only another name is collapsed (guard: `verify_expansion` would reject the chain as unused). `deterministic_choices` also skips a candidate whose signature is already chosen. The expanded alpha is verified by the existing `verify_expansion` against the original AST, unchanged.

**Semantic (`render_facts`):** a field is described once, however many calls read it. Calls of the same operator with the same parameters share one sentence that lists their distinct operand lists, so a repeated call is not repeated and distinct operands are not lost.

**Source level:** `description.data_facts` / `operator_facts` stay as the single extractors for the model path (`build_payload`, `_render_from_model`); the production path reads `semantic_facts`. Parameter classification and hypothesis eligibility exist once, in `readable`, and both renderers call them. No new abstraction was added.

**Tests** (`tests/test_phase3_round2.py`): identical subtrees share a name, nested repeated subtrees share each name, the same operator with different parameters is not merged, reversed operands are not merged, the alias chain guard, a field described once, a repeated operator sentence not repeated, deterministic selection unique by signature, and `verify_expansion` after every deduplication.

## R2.5 Regression

```text
uv run pytest tests/test_phase3_round2.py -q
21 passed in 0.74s

uv run pytest tests/test_semantic_facts.py tests/test_readable_one_request.py tests/test_readable_pipeline.py tests/test_llm_deadline.py tests/test_description_text.py tests/test_description_attachment.py tests/test_main_logic.py tests/test_alpha_worker_model.py -q
141 passed in 21.72s

uv run pytest -q --deselect tests/test_run_signals.py --deselect tests/test_stop_without_notify.py --deselect tests/test_mail_stop_integration.py
1193 passed, 1 skipped, 6 deselected in 240.60s (0:04:00)
```

The one-request and zero-request guarantees are covered by the existing `test_readable_one_request.py` (transport POSTs counted) and by the new server-backed test above.

## R2.6 The Evolve failure, recorded accurately

Earlier in this phase, `tests/test_evolve_ledger.py::test_a_run_that_collects_keeps_the_share_of_the_constant` failed once under a full-suite run: 4000 draws gave an exploration share of 0.178 against `EXPLORATION_SHARE = 0.2 ± 0.02`. It is a stochastic sample of a random draw: the assertion is a two-sigma tolerance on 4000 draws, and it passes on its own file and in the full suite of this round. It is not attributable to the readable/description changes, which that test does not import. Evolve sampling and its assertion were not modified.

## R2.7 Remaining limitations

- A parameter's role is only as good as the signature text in the operator table; an operator with no signature keeps `unknown`.
- Alias reuse is by exact AST signature, so a subtree that is mathematically equal but written differently is not merged (by design).
- The subprocess timing tests (`test_run_signals.py`, `test_stop_without_notify.py`, `test_mail_stop_integration.py`) remain the separate backlog item.

**Smallest next action:** Phase 4 needs the Operator's approval.

---

# Phase 4 (final evaluation)

**Status: PARTIALLY COMPLETED · Recommendation: RETAIN BOTH MODES PENDING ADDITIONAL EVIDENCE**

Phase 3 is accepted and closed. This phase evaluates; it changes no production code. The only new file is the evaluation script `Docs/experiments/readable/eval_readable.py`, plus this report.

## P4.1 Configurations

| Config | What it is | Status |
|---|---|---|
| A | The legacy four-call pipeline (alias plan, hypothesis, hint, description) | **UNAVAILABLE** |
| B | The current pipeline, one structured request per alpha | Run |
| C | The current pipeline, deterministic only (`llm=None`) | Run |

A is unavailable without restoring obsolete production code, which the directive forbids: `ReadableAlphaBuilder.explain_freeform` still exists, but the free-form prompt and the separate hypothesis/hint/description calls it belonged to were removed in Phase 2, and `git status` shows the working tree carries uncommitted Phase 1-3 changes, so there is no isolated previous revision to run. Rebuilding it would be a production refactor, not an evaluation.

B and C share the fixture set, the `semantic_facts`, the alias selection, the renderers and the verifier. The only difference is the model argument. B's model is a **scripted stand-in** that answers over the real per-expression schema of `_planner` (it validates through the same Pydantic model and goes through the same `Deadline.ask` / merge / fallback code), so the run needs no inference and measures the pipeline, not the model.

## P4.2 Fixture set (fixed, synthetic)

`Docs/experiments/readable/eval_readable.py::FIXTURES`, 12 cases: `simple`, `deeply_nested`, `repeated_subtree`, `many_fields_repeated`, `different_windows`, `non_temporal_number`, `asymmetric_operands`, `missing_metadata`, `ambiguous_metadata`, `complex_aliases`, `group_operator`, `invalid_answer` (a raw answer with an unknown node id, an unknown hypothesis id and an out-of-range hint id). Fields, metadata and operator signatures are synthetic: no historical alpha data, no live BRAIN data.

## P4.3 Rubric

The metrics are mechanical, and a metric is only counted as a quality claim when it is one:

- **Expression integrity / AST equivalence**: the expanded alpha has the original AST (`verify_expansion`), for every fixture, aliased or not.
- **Unique assignments / duplicate computation**: distinct alias names and distinct assignment bodies.
- **Duplicate semantic statements**: repeated sentences in the comment, and repeated labels in the description.
- **Alias naming quality**: count of names that are not the generic `intermediate_component_N` stem.
- **Factual accuracy**: every field of the AST is named in the IMPLEMENTATION line, and every undescribed field is explicitly stated as undescribed.
- **Hypothesis eligibility**: the selected id is one of the candidates the schema allowed.
- **Unsupported economic claim**: a mechanism phrase in the HYPOTHESIS line that names no field of the expression. A caveated mechanism that does name a field counts as *grounded*, and that is still a weak signal, not a positive factual score: the mechanism sentence is a template over the field's description, not a finding.
- **Description format compliance**: exactly the three labels, and the random-operator caveat.
- **Requests / invalid responses / fallbacks / completion**: counted from the transport boundary of the stand-in (`invoke` calls), not from wrapper calls.

A valid JSON answer or a passing AST check is **not** counted as readability: both are integrity signals only.

## P4.4 Raw result

```text
uv run python Docs/experiments/readable/eval_readable.py
ast_equivalent: 24/24 | unique_assignments: 24/24 | description_compliant: 24/24 | description_caveat: 24/24 | neutral_hypothesis: 23/24 | grounded_mechanism: 1/24 | unsupported_claim: 0/24
duplicate_bodies: 0 | duplicate_sentences: 0 | meaningful_names: 12
fixture                path  req asn dupB dupS astEq uniq desc neut grnd unsup
simple                 B       0   0    0    0  True True True True False False
simple                 C       0   0    0    0  True True True True False False
deeply_nested          B       1   2    0    0  True True True False True False
deeply_nested          C       0   2    0    0  True True True True False False
repeated_subtree       B       0   0    0    0  True True True True False False
repeated_subtree       C       0   0    0    0  True True True True False False
many_fields_repeated   B       0   0    0    0  True True True True False False
many_fields_repeated   C       0   0    0    0  True True True True False False
different_windows      B       0   0    0    0  True True True True False False
different_windows      C       0   0    0    0  True True True True False False
non_temporal_number    B       0   0    0    0  True True True True False False
non_temporal_number    C       0   0    0    0  True True True True False False
asymmetric_operands    B       0   0    0    0  True True True True False False
asymmetric_operands    C       0   0    0    0  True True True True False False
missing_metadata       B       0   0    0    0  True True True True False False
missing_metadata       C       0   0    0    0  True True True True False False
ambiguous_metadata     B       0   0    0    0  True True True True False False
ambiguous_metadata     C       0   0    0    0  True True True True False False
complex_aliases        B       1   2    0    0  True True True True False False
complex_aliases        C       0   2    0    0  True True True True False False
group_operator         B       0   0    0    0  True True True True False False
group_operator         C       0   0    0    0  True True True True False False
invalid_answer         B       1   2    0    0  True True True True False False
invalid_answer         C       0   2    0    0  True True True True False False

B: 12 alphas, completion 12/12, requests 3, AST-equivalent 12/12, duplicate bodies 0, duplicate sentences 0, unsupported claims 0, grounded mechanisms 1
C: 12 alphas, completion 12/12, requests 0, AST-equivalent 12/12, duplicate bodies 0, duplicate sentences 0, unsupported claims 0, grounded mechanisms 0
model under test: hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M; A: unavailable (see the report)
real inference latency: UNMEASURED (no inference was run)
```

## P4.5 Reading of the result

- **Integrity is equal**: both paths are AST-equivalent on 12/12, with unique names and no duplicated assignment bodies or sentences.
- **B adds a hypothesis and a hint**; C says the mechanism is not established and keeps the first hint. B's one grounded mechanism (`deeply_nested`) is a caveated template over a described field, so it is not evidence that B is *more accurate*.
- **Cost**: B makes 3 requests on these 12 alphas (only where aliases exist to name), C makes 0.
- **Invalid answer**: the model's unknown ids are rejected, the aliases fall back to the deterministic names and the hypothesis to the neutral one; the request is still counted (one attempt), and nothing is retried.
- **Non-duplication gate**: satisfied on every fixture (reused identical subtrees, no chain, no unused name, no repeated statement, different windows and reversed operands kept apart, AST verified).

## P4.6 Non-duplication acceptance gate

| Check | Result |
|---|---|
| Identical eligible subtrees reuse an alias | Pass (`tests/test_phase3_round2.py`, and `dupB = 0` here) |
| Unnecessary alias chains absent | Pass (`_alias_chain`) |
| Unused assignments absent | Pass (`verify_expansion`) |
| Repeated factual statements eliminated | Pass (`dupS = 0`) |
| Different computations remain distinct | Pass (`different_windows`, `asymmetric_operands`) |
| Original FASTEXPR semantics preserved | Pass (`astEq` 24/24) |

## P4.7 Performance

Real local inference was **not authorized** in this phase, so it was not run. Actual inference latency, tokens per second and throughput are **UNMEASURED**. The scripted stand-in's timings are not reported as inference benchmarks. The reproducible command for a later authorized run, with the same model, inputs and warm/cold control, is:

```text
uv run python Docs/experiments/readable/bench_readable.py       # the A/B/C comment benchmark on real templates
uv run python Docs/experiments/readable/eval_readable.py        # this fixed fixture set, with a real ChatOllama in place of the stand-in
```

The second one currently runs with the scripted stand-in; swapping in `llm_at(...)` against a local Ollama is the only change needed for a real measurement.

## P4.8 Limitations

- A is unavailable, so no baseline comparison against the legacy four-call path could be made.
- B's model is scripted: the run measures the pipeline's handling of a selection, not the 230M model's selection quality. The model's actual choices are unmeasured here.
- The fixture set is small (12) and synthetic; the mechanisms it triggers are template sentences, not validated economic readings.
- The latency and token metrics are unmeasured.

## P4.9 Recommendation

**Retain both modes pending additional evidence.** On this fixture set, B is not measurably more readable or more factually accurate than C: both are AST-equivalent, deduplicated and format-compliant, and B's only additions are a hypothesis line and a hint, at the cost of one request per alpha with aliases. Nothing here shows the LLM is needed, and nothing shows it is harmful. Preferring one mode needs the real-model measurement above, which was not authorized; the production default is not changed without the Operator's approval.

## P4.10 Acceptance checklist

- [x] Fixed fixture set covering the requested cases.
- [x] B and C on the same facts, renderers and verifier.
- [x] A documented as unavailable, with the reason.
- [x] Non-duplication gate verified.
- [x] Metrics reported per configuration; mocked timing not presented as inference.
- [x] No production code changed in this phase.
- [ ] Real inference benchmark (needs Operator approval).
- [ ] Baseline A (needs an isolated prior revision).

---

# Phase 4, Round 2 (evaluation corrections)

**Status: PARTIALLY COMPLETED · Recommendation: CORRECT THE SELECTION BEFORE RETAINING B**

The offline integrity results are accepted. This round corrects the evaluation methodology: the duplication gate now audits the emitted text, the rubric separates naming quality from economic support, and the script can run a real model on request. It is an evaluation round: no production code and no production default changed.

## P4R2.1 Non-duplication audit of the emitted text

**Finding: the earlier "duplicate bodies 0" was vacuous.** It counted repeated *assignment bodies*, and `repeated_subtree` has no assignments. The emitted alpha is:

```text
add(
    ts_rank(divide(close, open), 20),
    ts_rank(divide(close, open), 20)
)
```

The same eligible subtree, `ts_rank(divide(close, open), 20)`, is computed twice, and `divide(close, open)` twice inside it. There is no assignment, so no name is reused and no computation is shared.

**Cause, at `file:line`.** `Functions/generation/llm/readable.py:376-377` (`desired_alias_count`): `if len(source) < 110 and depth <= 3: return 0`. This source is 74 characters with a call depth of 3, so the selection wants zero names, and `deterministic_choices` returns `[]` before it ever looks at the candidates (`readable.py:401`). Length and depth decide, repetition does not. The model can only rename nodes Python already selected, so an empty selection is also an empty request (`builder.py:147`, `asked = llm is not None and bool(required)`).

**What the audit counts now** (`Docs/experiments/readable/eval_readable.py::duplication_audit`), over every assignment body, every nested assignment expression and the final expression, after expanding the aliases:

| Fixture | dRaw (no expansion) | dExp (expanded) | Repeated references | Unused assignments | Chains |
|---|---|---|---|---|---|
| `repeated_subtree` B / C | 2 | 2 | 0 | 0 | 0 |
| `nested_repeated` B / C | 0 | 0 | 4 | 0 | 0 |
| `complex_aliases` B / C | 0 | 0 | 2 | 0 | 0 |
| `wide_blend` B / C | 0 | 0 | 4 | 0 | 0 |

A repeated **reference** (`historical_rank_1` used twice) is not a repeated computation: the name is defined once and used twice, which is what naming is for. A repeated **computation** is the same subtree written or expanded more than once. `dRaw` counts it in the emitted text as it stands, before expansion; `dExp` after expanding the aliases to their definitions. Every other fixture is 0/0. The AST equivalence check passes on all 14 fixtures in both configurations (`astEq 14/14`), so nothing merged wrongly; the failure is only that nothing was merged at all when it should have been.

**Smallest proposed correction** (not applied): give the selection one name per repeated eligible signature even when the length threshold says zero. Applied in the script only (`proposed_dedup_choices`), against the production limit and forbidden names, with the result verified by `verify_expansion`:

```text
--- repeated_subtree: with the proposed correction ---
repeated_component_1 = divide(close, open);
repeated_component_2 = ts_rank(repeated_component_1, 20);
add(repeated_component_2, ts_rank(divide(close, open), 20))
(verified: the expanded alpha has the original AST)

--- nested_repeated: with the proposed correction ---
repeated_component_1 = divide(close, open);
repeated_component_2 = ts_mean(repeated_component_1, 5);
repeated_component_3 = ts_rank(repeated_component_2, 20);
interaction_component_1 = multiply(repeated_component_3, ts_mean(divide(close, open), 5));
add(repeated_component_3, interaction_component_1)
(verified: the expanded alpha has the original AST)

--- complex_aliases: with the proposed correction ---
repeated_component_1 = divide(close, volume);
interaction_component_1 = multiply(ts_mean(close, 10), ts_corr(close, volume, 60));
historical_rank_1 = ts_rank(divide(close, volume), 250);
add(ts_rank(repeated_component_1, 20), interaction_component_1, historical_rank_1)
(verified: the expanded alpha has the original AST)
```

The one-name minimal form of the `repeated_subtree` fix, checked directly: one name `historical_rank_1 = ts_rank(divide(close, open), 20)` and `add(historical_rank_1, ts_rank(divide(close, open), 20))`, verified. It removes one of the two copies; the full correction above removes both by naming the inner `divide` too. No operator is merged: the key is the exact AST signature, so `ts_mean(x, 22)` and `ts_mean(x, 66)` stay apart, and reversed operands of an asymmetric call stay apart.

## P4R2.2 Rubric

The non-generic-name count is replaced by four classes, and the hypothesis is scored on three separate axes.

**Naming** (`classify_name`), judged against the operator the node actually is:

| Class | Meaning | This run |
|---|---|---|
| accurate | the stem describes the operator (`moving_average_1` on `ts_mean`) | 13 |
| generic | no claim (`intermediate_component_N`) | 1 |
| misleading | another operator's stem, or a market-mechanism word (`momentum`, `trend`) the expression does not establish | 0 |
| invalid | not an identifier the platform accepts | 0 |

**Hypothesis** (`hypothesis_audit`), three independent columns instead of one:

- `elig`: the selected id is one the schema allowed (`schema_eligible`).
- `fldOK`: the mechanism sentence names a field the expression reads (`field_reference_valid`).
- `unsup`: a mechanism is asserted that no field backs (`unsupported_economic`). A mechanism that does name a field is `speculative_economic`, reported as a speculation, never as a positive factual score.
- `cav`: the random-operator caveat. `neut`: the neutral text, no mechanism. `idea`: the comment's hypothesis and the description's Idea line make the same claim.

The full text of each fixture's output is printed by `--show`, and the tables are per configuration, not combined.

## P4R2.3 Per-configuration result

```text
uv run python Docs/experiments/readable/eval_readable.py
```

```text
B (14 alphas): requests 5, assignments 14, dRaw 2, dExp 2, repeated refs 14,
               unused 0, chains 0, names accurate 13 / generic 1 / misleading 0 / invalid 0,
               AST-equivalent 14/14, schema-eligible 4/14, mechanism claimed 2/14,
               field-backed mechanism 2/14, caveated 14/14, unsupported economic 0/14,
               neutral 12/14, comment/Idea consistent 14/14, description compliant 14/14
C (14 alphas): requests 0, assignments 14, dRaw 2, dExp 2, repeated refs 14,
               unused 0, chains 0, names accurate 13 / generic 1 / misleading 0 / invalid 0,
               AST-equivalent 14/14, schema-eligible 0/14, mechanism claimed 0/14,
               field-backed mechanism 0/14, caveated 14/14, unsupported economic 0/14,
               neutral 14/14, comment/Idea consistent 14/14, description compliant 14/14
```

Reading it:

- **Integrity is equal and clean**: AST-equivalent 14/14, no chain, no unused name, no misleading or invalid name in either configuration.
- **The duplication gate fails on `repeated_subtree`** (2 repeated computations, both configurations), and that is the finding of this round.
- **Facts are consistent**: the comment and the Idea line agree on all 14, and the description has the three labels with the caveat on all 14.
- **B's hypothesis is not more accurate than C's**: B selects a mechanism on 2 alphas, and both name a field, so both are speculative templates over a field description, not findings. C claims no mechanism at all. `unsupported economic` is 0 in both, because the neutral candidate is always offered and never names a field it does not have.

## P4R2.4 Real-model benchmark (prepared, not run)

`Docs/experiments/readable/eval_readable.py --real` runs the same fixtures through the project's own local model (`models.local_llm()`, `hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M`) instead of the scripted stand-in, one warm-up run per fixture first (excluded), then `--repeats` measured runs. It records the model's actual answer through `LlmStats`: requests, responses, timeouts, transport failures, invalid outputs (a truncated or unconfirmed answer), plan fallbacks, and the median measured latency per fixture.

The fixtures are identical for B and C (same `FIXTURES`, same facts, same verifier), and the alias-bearing ones are `deeply_nested`, `nested_repeated`, `complex_aliases`, `wide_blend`, `invalid_answer`, plus the new `nested_repeated` and `wide_blend`, which repeat subtrees at depth so the model has more than one node to name.

Exact command:

```text
uv run python Docs/experiments/readable/eval_readable.py --real --repeats 3
```

**Not run in this round.** Real inference needs the Operator's separate authorization, and the local model server must be up. The scripted default (`uv run python Docs/experiments/readable/eval_readable.py`) needs neither.

## P4R2.5 Executed tests

```text
uv run pytest -q tests/test_readable_one_request.py tests/test_readable_pipeline.py tests/test_semantic_facts.py tests/test_phase3_round2.py
81 passed in 8.49s

uv run ruff check Docs/experiments/readable/eval_readable.py
All checks passed!
```

## P4R2.6 Remaining limitations

- The real-model benchmark is prepared and not run: no latency, truncation or fallback frequency is measured yet.
- A stays unavailable: no isolated prior revision exists without restoring obsolete production code.
- The naming classes are judged by rule (stem against operator, mechanism words), not by a reader: a name can be accurate by this rule and still be unhelpful.
- The correction is demonstrated in the evaluation script only; the production selection is unchanged until the Operator approves it.

---

# Phase 4, Round 3 (mandatory non-duplication correction)

**Status: COMPLETED · Recommendation: ACCEPT**

The Round 2 finding is confirmed and corrected in production code, as authorized for this defect only.

## P4R3.1 Root cause (two defects, not one)

**a. The selection could choose nothing.** `readable.desired_alias_count` returns 0 when `len(source) < 110 and depth <= 3` (`Functions/generation/llm/readable.py:376-377`), and `deterministic_choices` returned `[]` before inspecting any candidate. Repetition was never a criterion.

**b. The rewrite replaced only some occurrences.** `compile_aliases` built `selected = {choice.node_id: choice.name}`: only the exact node id that was chosen was substituted. The second `ts_rank(divide(close, open), 20)` occurrence had a different node id, so it stayed inline even when its signature was named. Round 2's proposed correction inherited this: it added assignments without replacing every occurrence, which is exactly the failure the directive names.

## P4R3.2 Implementation

`Functions/generation/llm/readable.py`, reusing the existing parser, `node_signature` and `verify_expansion`:

- `shareable(node)`: a call, binary or ternary spanning 3+ nodes, excluding the root and excluding operator families in `UNSHAREABLE_OPERATORS` (`random`, `sample`, `shuffle`, `noise`, `jitter`, `stoch`). AST equality is used as equivalence only for pure operators: within one expression a shared subtree has the same fields, grouping context and literal parameters, because the signature carries all three. The catalog (`cache/operators.csv`, 84 operators) lists no stochastic operator today, so the exclusion is a guard, not a measured behaviour.
- `repeated_signatures(root)`: every shareable signature with more than one occurrence, in postorder.
- `mandatory_dedup_nodes(root)`: one node per repeated signature, largest subtree first. Coverage is recorded for EVERY occurrence of a chosen signature, so a child whose occurrences all lie inside a named parent is skipped (`add(ts_rank(ts_mean(close, 5), 20), ts_rank(ts_mean(close, 5), 20))` gets one name, not two).
- `deterministic_choices`: the mandatory names come first, then the optional score-based ones up to `max_aliases - len(mandatory)`. If the mandatory names alone exceed `max_aliases`, they are all kept and the cap is exceeded: deduplication is the requirement, the cap is a readability preference. That is the documented conflict, resolved in favour of deduplication; it is reported here for the Operator rather than silently ignored.
- `compile_aliases`: the map is by **signature** (`named_signatures`), so every occurrence of a chosen signature is substituted, in every assignment body and in the final expression. Postorder emission keeps dependency order; the first occurrence defines the name, later ones reuse it. `_alias_chain` still drops a body that is only a name, and `verify_expansion` still rejects self-references, forward references and unused names.
- Naming is unchanged and separate: stems are assigned after the structural selection (`op_stem`), with collisions resolved against `original_identifiers`, `lexer.RESERVED` and operator names. The model may still only rename selected nodes (`merge_model_names`); deduplication never depends on it.

## P4R3.3 Before / after

Fixture `repeated_subtree`, `add(ts_rank(divide(close, open), 20), ts_rank(divide(close, open), 20))` (74 characters, depth 3):

Before (Round 2 emitted, both B and C):

```text
add(
    ts_rank(divide(close, open), 20),
    ts_rank(divide(close, open), 20)
)
```

After (production, both B and C):

```text
historical_rank_1 = ts_rank(divide(close, open), 20);
add(historical_rank_1, historical_rank_1)
```

The directive's minimal form (`historical_rank = ...; add(historical_rank, historical_rank)`) is met modulo the deterministic numeric suffix. For `nested_repeated` the production output is `divide(close, open)` named once, `ts_mean` once, `ts_rank` once and `multiply` once, with no second inline copy.

## P4R3.4 Corrected benchmark

The audit (`Docs/experiments/readable/eval_readable.py::duplication_audit`) now inspects the emitted text:

- `dRaw`: eligible calls repeated in the text as written, over the final expression and every assignment body. **The mandatory gate: must be 0.**
- `dExp`: the same after expanding every name. **Expected to be non-zero** when a name is referenced twice: expansion restores exactly the repetition the name removed. It is not a deduplication failure. `repeated_subtree` shows `dExp = 1` with `dRaw = 0`, which is the correct reading.
- `refs`: repeated alias references (a name used more than once).
- `unus`: assignments no name references. `chn`: bodies that are only another name.

All 14 fixtures, both configurations:

```text
uv run python Docs/experiments/readable/eval_readable.py
B (14 alphas): requests 6, assignments 18, dRaw 0, dExp 1, repeated refs 25, unused 0, chains 0,
               names accurate 14 / generic 4 / misleading 0 / invalid 0,
               AST-equivalent 14/14, schema-eligible 5/14, mechanism claimed 2/14,
               field-backed mechanism 2/14, caveated 14/14, unsupported economic 0/14,
               neutral 12/14, comment/Idea consistent 14/14, description compliant 14/14
C (14 alphas): requests 0, assignments 18, dRaw 0, dExp 1, repeated refs 25, unused 0, chains 0,
               names accurate 14 / generic 4 / misleading 0 / invalid 0,
               AST-equivalent 14/14, schema-eligible 0/14, mechanism claimed 0/14,
               field-backed 0/14, caveated 14/14, unsupported economic 0/14,
               neutral 14/14, comment/Idea consistent 14/14, description compliant 14/14
```

`dRaw = 0` on every fixture in both paths. Every expanded alpha is AST-equivalent to the original (14/14). Names are never misleading or invalid. The model path makes 6 requests, the deterministic path 0.

## P4R3.5 Regression tests

`tests/test_phase4_round3.py` (16 tests): short repeated expression below the threshold; parent name eliminating the child; nested repeats; a subtree shared across an assignment body and the final expression; repeated parent-and-child; different windows kept apart; reversed asymmetric operands kept apart; a zero optional limit still deduplicating; identifier shadowing; no unused name and no chain (both rejected by `verify_expansion`); deterministic and model paths agreeing; a parse failure rejected, not rewritten; and three negative controls:

- the audit reports a deliberately duplicated inline computation as duplication (`> 0`);
- the audit does not count a repeated reference as duplication (`== 0`);
- a stochastic operator is never shared (`random_uniform` twice → no mandatory node).

```text
uv run pytest -q tests/test_phase4_round3.py tests/test_phase3_round2.py tests/test_readable_pipeline.py tests/test_readable_one_request.py tests/test_semantic_facts.py
97 passed in 8.82s

uv run ruff check Functions/generation/llm/readable.py tests/test_phase4_round3.py Docs/experiments/readable/eval_readable.py
All checks passed!
```

Full suite (`--deselect` of the three SIGTERM/mail subprocess tests):

```text
1 failed, 1208 passed, 1 skipped, 6 deselected in 239.25s
FAILED tests/test_two_runs_integration.py::test_the_server_survives_a_stopped_run_and_a_second_run
```

The one failure is a subprocess start-up timing failure ("the first run died before it was stopped") in a test that imports nothing from the readable module (`rg readable tests/test_two_runs_integration.py` is empty). It passes on its own (`2 passed in 43.21s`). It is reported as an environment/timing flake, not attributed to this change.

## P4R3.6 Remaining limitations

- The mandatory names can exceed `MAX_ALIASES` (12) on a pathological expression with more than 12 distinct repeated subtrees; deduplication wins and the cap is exceeded by design. No fixture reaches this.
- Sharing assumes pure operators. The catalog lists none that are not, and the family guard is a name match, not a semantic proof from the operator table.
- The real-model benchmark is still prepared and not run (`uv run python Docs/experiments/readable/eval_readable.py --real --repeats 3`): no latency or model selection quality is measured here.
- A stays unavailable: no isolated prior revision without restoring obsolete production code.
- The one full-suite failure (`test_two_runs_integration.py`) is a subprocess timing flake unrelated to this change; it passes alone.

**Recommendation: ACCEPT.** The mandatory gate holds (`dRaw = 0` on all 14 fixtures in both paths), the directive's minimal output is met, every expanded alpha is AST-equivalent, and the negative controls prove the audit can fail.

---

# Phase 4, Round 4 (final review)

**Status: COMPLETED (implementation) · real-model performance UNMEASURED · Recommendation: RETAIN THE OPTIONAL LLM PATH PENDING REAL-MODEL EVALUATION**

Final targeted verification only. Two minimal corrections were made, both from tests that exposed an actual defect.

## P4R4.1 Alias budget

Synthetic fixture: 13 distinct repeated subtrees (`ts_mean(close, i)` twice each, `i = 2..14`), so mandatory deduplication needs 13 names, more than `MAX_ALIASES = 12`.

| Check | Result |
|---|---|
| Mandatory structural aliases preserved | Pass: all 13 are selected; the optional selection gets `max(0, 12 - 13) = 0` |
| Expanded alpha AST-equivalent | Pass (`verify_expansion`) |
| No duplicate computation left | Pass (`dRaw = 0`) |
| Structured response schema consistent with the count | Pass: `aliases` is a list with no length cap in the schema; the hypothesis and hint ids are the only constrained fields |
| LLM token budget not silently insufficient | **Defect found and corrected.** `plan_num_predict` was called with the fixed `MAX_ALIASES`, so a 13-name answer had a budget computed for 12. `builder.py` now passes `max(MAX_ALIASES, len(required))` to `_planner`, and the docstring of `plan_num_predict` says the argument is the count the answer may have to name, not the readability cap. Budget for 13 names: 336 tokens instead of 312. |
| Deterministic fallback valid when the LLM cannot handle the count | Pass: an unusable answer still yields 13 assignments, the original AST, and `dRaw = 0` |

## P4R4.2 Operator sharing safety

**Defect found and corrected: indirect sharing.** The purity check looked only at the top node of a candidate. `add(rank(random_uniform(close)), rank(random_uniform(close)))` named the enclosing `rank(...)`, sharing the stochastic call inside it. `shareable` now descends the whole subtree (`all(... for n in walk(node))`), so a name is refused when anything inside it is unshareable.

| Check | Result |
|---|---|
| Unshareable operator not shared indirectly | Pass: `rank(random_uniform(...))` twice → no name; `ts_mean(random_uniform(...), 5)` twice → no name |
| Mandatory selection respects the restriction | Pass (`mandatory_dedup_nodes` filters through `shareable`) |
| Optional selection respects the restriction | **Defect found and corrected.** The optional loop did not call `shareable` at all: it could name a rank-of-random even with no repetition. The loop now skips a node that is not shareable. |
| Unknown semantics handled conservatively | Conservative by family name: an operator whose name carries `random`, `sample`, `shuffle`, `noise`, `jitter` or `stoch` is refused anywhere in a subtree. An operator the catalog does not list (`mystery_op`) is shared, because within one expression the AST signature is the evidence; only a known non-deterministic family is refused. |
| AST equivalence mandatory | Pass: `verify_expansion` runs on every rewrite in the pipeline and in every test below |

No other production change was made.

## P4R4.3 Benchmark (14 fixtures, scripted stand-in)

```text
uv run python Docs/experiments/readable/eval_readable.py
B and C: dRaw 0, dExp 1, unused 0, chains 0, AST-equivalent 14/14
```

`dExp = 1` is `repeated_subtree`, where one name is referenced twice: expansion restores exactly the repetition the name removed. It is not a failure. The mandatory gate (`dRaw`) is 0 in both paths.

## P4R4.4 Tests

```text
uv run pytest -q tests/test_phase4_round3.py
22 passed in 0.49s

uv run pytest -q tests/test_readable_one_request.py tests/test_readable_pipeline.py tests/test_semantic_facts.py tests/test_phase3_round2.py tests/test_phase4_round3.py tests/test_llm_deadline.py tests/test_alpha_worker_model.py
124 passed in 16.75s

uv run ruff check Functions/generation/llm/readable.py Functions/generation/llm/builder.py tests/test_phase4_round3.py Docs/experiments/readable/eval_readable.py
All checks passed!

uv run pytest -q --deselect tests/test_run_signals.py --deselect tests/test_stop_without_notify.py --deselect tests/test_mail_stop_integration.py
1 failed, 1214 passed, 1 skipped, 6 deselected in 238.72s
FAILED tests/test_two_runs_integration.py::test_the_server_survives_a_stopped_run_and_a_second_run
```

The same subprocess start-up timing flake as in Round 3 ("the first run died before it was stopped"); the file imports nothing from the readable module and passes when run alone. Not attributed to this change.

## P4R4.5 Real-model evaluation

Command preserved, unchanged:

```text
uv run python Docs/experiments/readable/eval_readable.py --real --repeats 3
```

Real inference was not authorized and was not run. **Model quality, token consumption per alpha and inference latency: UNMEASURED.** No scripted output is reported as model performance.

## P4R4.6 Final assessment

| Aspect | Finding |
|---|---|
| Reliability | Strong: AST equivalence is enforced on every rewrite, invalid LLM plans fall back to verified deterministic ones, and an unverifiable plan falls back to the original expression. No name is unused, no chain survives. |
| Efficiency | One request per alpha with names, zero without; the deterministic path is the whole product and needs no model. Token budget now tracks the required alias count. |
| Semantic consistency | Comment, Idea line and description read one facts dict; they agree on 14/14 fixtures. |
| Non-duplication | The mandatory gate holds on all 14 fixtures in both paths, with negative controls proving the audit can fail. Stochastic operators are never shared, directly or indirectly. |
| Remaining LLM contribution | It can rename selected nodes, choose an eligible hypothesis and choose a hint. It never writes FASTEXPR, never selects nodes, and never deduplicates. On the scripted stand-in its hypothesis is a template over a field description, not a finding. |
| Known limitations | The real model's naming and selection quality is unmeasured; A remains unavailable; the mandatory-vs-cap conflict is resolved in favour of deduplication; the purity guard is a family-name match, not a semantic proof from the operator table; `test_two_runs_integration` is a timing flake in this environment. |

**Recommendation: retain the optional LLM path, pending real-model evaluation.** Nothing measured here shows the model is needed, and nothing shows it is harmful: it adds a hypothesis and a hint at the cost of one bounded request. The deterministic path is complete without it. The production default is unchanged.

**Acceptance recommendation: ACCEPT** for the implementation and the offline evaluation; the real-model benchmark remains the one open item.

---

# Phase 4, Round 5 (readable integrity audit)

**Status: COMPLETED · Recommendation: ACCEPT (BRAIN runtime validity UNVERIFIED)**

Targeted integrity audit only. Three defects were found, each by a failing check, each fixed minimally.

## P4R5.1 Operator sharing safety

**Finding.** Round 4's report said an operator the catalog does not list (`mystery_op`) was shared "because the AST signature is the evidence". That defaults unknown semantics to safe sharing, which the directive rejects: AST equality does not establish runtime equivalence. The `shareable` docstring claimed conservative treatment that the code did not implement.

**Correction** (`Functions/generation/llm/readable.py`): the policy is now an **allow-list**. `shareable(node, known_operators)` descends the whole subtree and refuses a name when any call inside it

- belongs to a non-deterministic family (`UNSHAREABLE_OPERATORS`: `random`, `sample`, `shuffle`, `noise`, `jitter`, `stoch`), or
- is **not** in `known_operators`, the catalog's own operator names.

With `known_operators=None` nothing is shared at all, which is the reading of "no authoritative metadata": the default is conservative, and silence never means safe. `repeated_signatures`, `mandatory_dedup_nodes` and `deterministic_choices` take the same parameter, so the mandatory and the optional selections apply one policy. `builder.py` passes the catalog names it already holds (`readable.operator_rows(operators)`).

The catalog has 84 operators and no purity column, so the taxonomy is not extended: the two families plus membership in the catalog are the whole policy. Evaluation context is preserved because a shared subtree keeps the same fields, grouping context and literal parameters inside one expression, and the signature carries all three.

## P4R5.2 Final readable validity

The exact text handed to `simulation_payload` (`main.py:658-660` → `ExpressionBuilder.simulation_payload`) is: a C-style block comment, then `name = expression;` lines, then the final expression without a trailing semicolon (`readable.format_output`).

| Contract | Evidence | Result |
|---|---|---|
| Comment syntax and termination | one `/* ... */`, balanced; final expression unterminated by `;` | VERIFIED locally (`tests/test_phase4_round5.py::check`) |
| Assignment dependency order | postorder emission; `verify_expansion` rejects forward and self references | VERIFIED |
| Identifier restrictions | names avoid `original_identifiers`, `lexer.RESERVED` and operator names | VERIFIED |
| MATRIX / VECTOR / GROUP operands, literal-only positions, keyword arguments, conditionals | the parser accepts them (`wide_blend`, `group_operator`, `non_temporal_number`, the ternary fixture, `ts_rank(x, d, constant = 0)`) and the signature keeps each token distinct | VERIFIED locally |
| Stateful or context-sensitive operators | none in the catalog, and none is shared by policy | VERIFIED by policy |
| Structural equivalence | `verify_expansion` on every emitted alpha | VERIFIED |
| **BRAIN runtime validity** | no platform call was made | **UNVERIFIED** |

The reference in `Docs/ACE_API__Gold_/ace_lib.py:355` submits `regular` to `POST /simulations` and the platform's expression check is server-side. Local parser acceptance is not evidence of it, and nothing here claims otherwise.

## P4R5.3 Production non-duplication invariant

Before this round the pipeline verified AST equivalence and (inside `verify_expansion`) unique names, no chain and no unused name, but **not** zero remaining repeated computations in the emitted text.

**Correction:** `readable.repeated_computations(assignments, alpha, known_operators)` and its use in `builder._verified_rewrite`, which now rejects a plan as a whole when the emitted text still repeats a shareable computation. It reuses the existing AST helpers and does not import the benchmark code. A rejected plan falls back to the verified deterministic plan, then to the original expression (`original_fallbacks`), the existing safe policy.

Recorded separately, never as an unconditional pass:

- **Safety-excluded duplicates** (an unshareable subtree written twice, e.g. `random_uniform(close)` twice): counted by the audit as `excluded`, not as a non-duplication pass.
- **Original-expression fallbacks**: the alpha is submitted unchanged; `stats` counts the alpha under `original_fallbacks`.

## P4R5.4 Adversarial tests

`tests/test_phase4_round5.py` (17 tests), all through `ReadableAlphaBuilder.explain`, not a separate implementation: unknown operator; unsafe operator nested in a safe call; repeated unary, binary and ternary subtrees; identical computation across a body and the final expression; parent-child repetition; 13 mandatory aliases; a literal and a group argument position; a malformed LLM proposal; an expression with no safe sharing keeps the original; the invariant inside the production verifier. Negative controls: a duplicated inline output fails the gate (`(2, 0)`), a safety-excluded duplicate is reported and not passed (`(0, 1)`), a repeated reference is not duplication (`(0, 0)`), a half-replaced plan passes the AST check but fails the duplication gate, and a self or forward reference is rejected.

`tests/test_phase4_round3.py` was updated for the allow-list (22 tests). The shared-operator call sites in `tests/test_readable_pipeline.py` and `tests/test_llm_deadline.py` now pass the catalog set explicitly, since the default shares nothing.

Modified files: `Functions/generation/llm/readable.py`, `Functions/generation/llm/builder.py`, `Docs/experiments/readable/eval_readable.py`, `tests/test_phase4_round5.py` (new), `tests/test_phase4_round3.py`, `tests/test_readable_pipeline.py`, `tests/test_llm_deadline.py`.

## P4R5.5 Emitted examples

`add(ts_rank(divide(close, open), 20), ts_rank(divide(close, open), 20))`:

```text
historical_rank_1 = ts_rank(divide(close, open), 20);
add(historical_rank_1, historical_rank_1)
```

`add(rank(random_uniform(close)), rank(random_uniform(close)))`:

```text
add(rank(random_uniform(close)), rank(random_uniform(close)))
```

The second keeps the original expression: sharing the enclosing `rank` would share the stochastic call inside it, and no assignment is a non-duplication pass.

## P4R5.6 Commands and results

```text
uv run pytest -q tests/test_phase4_round5.py
17 passed

uv run pytest -q tests/test_readable_one_request.py tests/test_readable_pipeline.py tests/test_semantic_facts.py tests/test_phase3_round2.py tests/test_phase4_round3.py tests/test_phase4_round5.py tests/test_llm_deadline.py tests/test_alpha_worker_model.py
141 passed

uv run ruff check Functions/generation/llm/readable.py Functions/generation/llm/builder.py Docs/experiments/readable/eval_readable.py tests/test_phase4_round3.py tests/test_phase4_round5.py
All checks passed!

uv run python Docs/experiments/readable/eval_readable.py
B and C: dRaw 0, dExp 1, unused 0, chains 0, AST-equivalent 14/14

uv run pytest -q --deselect tests/test_run_signals.py --deselect tests/test_stop_without_notify.py --deselect tests/test_mail_stop_integration.py
1232 passed, 1 skipped, 6 deselected in 238.20s
```

The `test_two_runs_integration` flake of the two previous rounds did not recur.

## P4R5.7 Acceptance, per item

| # | Item | Result |
|---|---|---|
| 1 | Structural non-duplication | **ACCEPT**: `dRaw = 0` on all 14 fixtures in both paths; 17 adversarial tests with negative controls; the invariant is now enforced in production. |
| 2 | Local FASTEXPR validity | **ACCEPT**: parseable, one balanced comment, final expression unterminated, dependency order and identifier restrictions verified. |
| 3 | AST equivalence | **ACCEPT**: `verify_expansion` on every rewrite, 14/14 fixtures, every test. |
| 4 | Operator sharing safety | **ACCEPT**: allow-list policy; unknown and non-deterministic operators are not shared, directly or indirectly, in either selection. |
| 5 | BRAIN runtime validity | **UNVERIFIED**: no platform call was made; the server-side expression check has not been exercised. |

## P4R5.8 Real-model benchmark

Command unchanged: `uv run python Docs/experiments/readable/eval_readable.py --real --repeats 3`. Not authorized, not run. **Model quality, token consumption and latency: UNMEASURED.** No scripted output is presented as model performance.

## P4R5.9 Remaining limitations

- BRAIN runtime validity is unverified; only the local parser and the verifier were exercised.
- Unknown operators are never shared, so an expression built only from catalog-absent operators keeps its repetitions; the catalog is the authority and a missing entry is a conservative loss of readability, not a correctness risk.
- The purity policy is family-name matching plus catalog membership, not a semantic proof: an operator with hidden state whose name carries none of the markers and is listed in the catalog would still be shared.
- Mandatory names can exceed `MAX_ALIASES`; deduplication wins and the cap is exceeded by design.
- The real model's naming and hypothesis quality is unmeasured; baseline A remains unavailable.
