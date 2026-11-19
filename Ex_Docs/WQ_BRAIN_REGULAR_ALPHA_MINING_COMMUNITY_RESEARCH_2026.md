# WorldQuant BRAIN Regular Alpha Mining — Community Research & Coding-Agent Design

**Research cutoff:** 2026-11-20. **Scope:** regular stock-level Fast Expression Alpha only. **Excluded:** Selection, Combo, SuperAlpha, and unsupported claims of guaranteed submission rates.

## 0. Epistemic classification

- **BRAIN-official:** Current platform docs/UI supplied by account owner govern field availability, operator semantics, simulation, checks, thresholds, and submission rules.
- **Observed user:** Simulator/API evidence from the owner's actual account.
- **Community implementation:** Public GitHub code/docs. Evidence a workflow was implemented, NOT proof of a general performance rate.
- **Anecdote:** Reddit self-report; no independently verified acceptance rate.
- **Recommendation:** Research-engineering proposal, to be tested against real BRAIN results.

**No public source investigated establishes a universal or 'extremely high' unconditional probability of submitting an independently generated alpha.** Multiple attempts can produce a small number of in-sample winners; this is not proof of out-of-sample predictive quality.

## 1. What public miners actually do

### 1.1 Exhaustive template x field grids

`wq-alpha-pipeline` describes: field paginator -> a small library of templates -> combinations with universe and neutralization -> concurrent BRAIN simulations -> SQLite/WAL ledger -> filter Sharpe/Fitness/checks -> PnL correlation matrix -> greedy de-duplication -> human-submitted shortlist. The README says ~800 trials overnight and max 3 concurrent in its own configuration; these are project/account claims, not official universal quotas.

Reference: https://github.com/angel4angelov-glitch/wq-alpha-pipeline

**Useful:** fault-tolerant runner, reproducible candidate inventory, broad initial search over viable fields.

**Failure:** cross-product field/template/settings can generate arbitrary, unmotivated expressions and inflate winner's curse. Do not copy numerical presets or assume identical BRAIN limits.

### 1.2 LLM proposals + syntax guards + simulation feedback

`OpenAlpha-Brain` generates expression text with LLM, performs local syntax/field/fingerprint checks, simulates against BRAIN, reads named test failures, and proposes targeted fixes. Its README describes up to 20 mutations per candidate; this is NOT evidence 20 mutations improve OS quality.

`WQ_AUTO_ALPHAS` reports a Gemini/Ollama generator with SQLite/RAG knowledge bank, JSONL audit log, and validation against event-field/operator incompatibility. Event-field rules are implementation heuristics and must be checked against actual current field types and BRAIN errors.

References:
- https://github.com/hitendras510/OpenAlpha-Brain
- https://github.com/chinmayharjai/WQ_AUTO_ALPHAS

**Useful:** LLM as *hypothesis/form selection assistant*, not as a source of valid field IDs or factual metadata. AST/grammar validation must precede simulation.

### 1.3 Hypothesis-driven generator with experiment feedback

`WorldQuant-BRAIN-Alpha-Bench` reports a 70/20/10 split across hypothesis-driven, experience-feedback, and random modes; these percentages belong to this implementation, not an established optimum. Its pipeline scores candidates, tracks convergence, and separates API vs browser execution.

`worldquant-alpha-research-agent` structures stages as explore -> exploit -> robustness -> harvest, records hypothesis and failed checks, and distinguishes submission-disabled/manual/approved modes.

References:
- https://github.com/volcanoAlbert/WorldQuant-BRAIN-Alpha-Bench/blob/main/docs/ARCHITECTURE.md
- https://github.com/zeron-G/worldquant-alpha-research-agent/blob/main/README.md

**Use for this project:** explore economically distinct field families; exploit only a diagnosed issue with 1–2 controlled changes; validate robustness; prepare for manual confirmation.

### 1.4 Adaptive allocation / bandit mining

`alpha-evolve-loop` proposes expressions with an LLM, filters field/operator validity, logs exact BRAIN verdicts, and uses a two-level Thompson-sampling policy for (a) family choice and (b) DEEPER vs WIDER. The archive and lineage are the memory, not the model itself. Its README states that it simulates but does not submit.

The IQC 2026 engine by Ewan Sutherland describes `field_gap_miner`, `llm_generator`, template families, adaptive weighting and correlation-aware staging. It reports extensive simulation experience and that evolution generated the most surviving candidates *in its experiment*, but provides no independently benchmarked universal success rate in its README.

References:
- https://github.com/Charlesdingd/alpha-evolve-loop
- https://github.com/Ewan-Sutherland/WorldQuant---International-quant-competition-2026

**Use:** allocate a limited budget to families with credible empirical evidence, but retain exploration and register all attempts (including failures) to avoid survivorship bias.

### 1.5 Self-evolving local research notes

`QuantML-Research/wq-alpha-research` maintains a field snapshot, local alpha result archive, checks per signal, and heuristics extracted from failures. It explicitly notes: compute self-correlation on daily PnL changes (not cumulative curves), and window/neutralization changes generally do not produce a genuinely different information source. The repo's Gold-medal claim is self-reported and not a controlled benchmark.

Reference: https://github.com/QuantML-Research/wq-alpha-research

## 2. Reddit evidence and limitations

- June 6, 2026 thread in r/quantfinance: one contributor self-reported that a brute-force generator had produced many submitted alphas and they were under rank 100 in Challenge. This is an anecdote, not independently verified pass probability. https://www.reddit.com/r/quantfinance/comments/1tys0d9/worldquant_brain_alpha_research_process/
- r/quant: a practitioner described starting from a data variable and economic idea before translating it into mathematical expression; a different participant said they still could not obtain a submittable alpha by following tutorials. https://www.reddit.com/r/quant/comments/1j9bdwb/was_wondering_how_to_start_and_build_the_first/
- r/quantfinance: participant raised difficulty explaining some generated/submitted Alpha expressions. This warns that syntax/performance success can be detached from economic interpretation. https://www.reddit.com/r/quantfinance/comments/1s9po3b/iqc/
- September 2026 agent demonstration: proposes idea -> finds available fields -> constructs expression -> backtest -> explain failure -> human approves submission. This is demonstration, not proven superior yield. https://www.reddit.com/r/quantfinance/comments/1wd70wb/got_an_alpha_idea_describe_it_in_chat_and/

## 3. Critical conflict: quick correlation repair vs true novelty

`Fin-Agentian/openalpha/docs/METHODOLOGY.md` claims certain sigma-window and looser-threshold changes often resolve its encountered self-correlation blocks. `QuantML-Research/wq-alpha-research` argues changing windows/neutralization rarely creates truly independent alphas. Both are implementation reports, without published matched controlled trials. **Treat as a testable conflict:** a specific transformation might cross a numerical check but still retain the same economic mechanism. Record before/after PnL correlation, historical stability, and hypothesis consistency; prefer changing the information source/mechanism for genuinely independent families.

References:
- https://github.com/Fin-Agentian/openalpha/blob/main/docs/METHODOLOGY.md
- https://github.com/QuantML-Research/wq-alpha-research

## 4. Data-first candidate contract

Each candidate MUST include the following metadata:

```yaml
candidate_id: unique_id
field_ids: [ONLY_user_or_live_BRAIN_confirmed_fields]
field_metadata_snapshot_id: ...
field_semantics: ...
field_structure: MATRIX | VECTOR | GROUP
coverage_missingness_hypothesis: ...
update_timing: ...
hypothesis_family_id: ...
economic_observation: ...
mechanism: ...
why_mispriced: ...
expected_direction: ...
expected_horizon: ...
representation: LEVEL | CHANGE | REVISION | SURPRISE | DISPERSION | BREADTH | EVENT | PEER_RELATIVE | RESIDUAL
expression_ast: ...
expression: ...
settings: {region: ..., universe: ..., delay: ..., decay: ..., neutralization: ..., truncation: ..., pasteurization: ..., nan_handling: ...}
control_candidate_id: ...
mutation_reason: ...
stop_rule: ...
```

**Never invent a BRAIN field.** Structure (Matrix/Vector/Group) is not meaning. Vector aggregations must be economically defined before use. Zero and NaN handling must be justified by sensor semantics. Avoid automatically backfilling. Refuse to generate an alpha if its source information is not understood.

## 5. Safe expression generation architecture

Use a typed abstract syntax tree (AST), not arbitrary strings. Operators come from a dynamically fetched/verified current grammar. Each node has type, arity, data shape, unit/scale constraints, NaN policy and point-in-time conditions.

```text
Sensor Passport
  -> choose one defensible hypothesis family
  -> choose one information representation
  -> construct typed AST with available field IDs
  -> validate syntax, types and timing
  -> canonicalize AST and reject duplicates
  -> cheap semantic/novelty filters
  -> BRAIN simulator (authoritative)
  -> joint IS metric + per-check diagnosis
  -> optional 1-2 controlled revisions
  -> PnL correlation + robust-year/subuniverse tests
  -> submission candidate for approval
```

Example typed AST schema (NOT a runnable BRAIN expression):

```json
{
  "operator": "group_rank",
  "args": [
    {"operator":"ts_delta","args":[{"field_ref":"CONFIRMED_MATRIX_FIELD"},{"window":22}]},
    {"field_ref":"CONFIRMED_GROUP_FIELD"}
  ],
  "hypothesis":"peer-relative revision"
}
```

This is just a grammar illustration; required fields must be verified and may be unavailable. Windows must be chosen according to observed refresh frequency and intended horizon, not because one grid point gave higher Sharpe.

## 6. Pre-simulation hard guards

1. Field present and compatible with region/delay/account.
2. Operator signature, arity, type, and field-structure compatibility from current BRAIN docs/UI.
3. Temporal data availability: reject look-ahead and timing mismatch.
4. No implicit NaN-to-zero, no unmotivated backfill, no incorrect vector aggregations.
5. No unit-incoherent ratio/offset; guard denominator zero and non-positive log domain.
6. AST canonicalization for exact duplicates; include commutative normalization where valid.
7. Same economic hypothesis family fingerprint to separate candidates from independent ideas.
8. Expression/operator complexity budget (user-configurable, no invented universal BRAIN cap).
9. No extra field names inferred from a research paper.
10. Candidate must predict falsifiable direction and horizon before simulation.

## 7. Simulations, metrics, checks, anti-overfit

- Treat BRAIN results/checks as authority; a local proxy model should NOT be used to assert submittability.
- Reproduce ALL named checks, not merely 'four core gates'. Values and check identifiers vary by region/delay/time/account; do not hardcode community defaults.
- Fitness from current BRAIN docs supplied in project: `Sharpe * sqrt(abs(Returns) / max(Turnover, 0.125))` with numeric units matching platform. Turnover below 12.5% no longer improves this denominator.
- Read Sharpe, Fitness, Returns, Turnover, Drawdown, Margin, long/short breadth, maximum weights, yearly contribution, sub-universe, self-correlation, and any region-specific requirements.
- Self-correlation: use platform check as authoritative. An offline pre-screen should correlate DAILY PNL CHANGES (if permitted/available), not cumulative PnL; do not equate proxy correlation with official submission test.
- A check that is pending is not passed.
- Evaluate one major change at a time. REJECT after a small controlled budget if only arbitrary params rescue the signal.
- Preserve all failed simulations and counts; submission yield cannot be estimated from winners alone.
- Multiple testing: thousands of attempts bias the highest IS Sharpe upward. References: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2326253 and https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2460551

## 8. Recommended adaptive sampler (conceptual pseudocode)

```python
for field in confirmed_fields:
    passport = load_or_probe_field(field)
    if not passport.is_semantically_sufficient:
        log("SENSOR_UNKNOWN", field)
        continue
    hypotheses = derive_falsifiable_families(passport, research_sources)
    for family in hypotheses:
        if family.is_duplicate_of_existing or family.needs_missing_fields:
            continue
        # Respect user research protocol: one baseline and at most one discriminating comparison
        candidates = build_typed_baseline_and_control(family, max_tests=2)
        for candidate in candidates:
            if not validate_ast_and_contract(candidate):
                log("LOCAL_REJECT", candidate)
                continue
            if is_duplicate_expression(candidate) or is_family_duplicate_without_new_evidence(candidate):
                log("DUPLICATE", candidate)
                continue
            result = brain_simulate_and_wait(candidate)  # Real BRAIN API; obey account limits
            store_exact_verdict(candidate, result)
        diagnosis = compare_baseline_and_control(family)
        if diagnosis.supports_mechanism:
            run_targeted_robustness_checks(family)
        else:
            reframe_or_reject(family)

for c in eligible_candidates:
    checks = brain_fetch_current_checks(c.alpha_id)
    if any_check_pending_or_failed(checks):
        continue
    if not self_corr_confirmed_by_platform(c):
        continue
    stage_for_human_submission_approval(c)
```

## 9. Selection objectives to track

Track separately (with explicit denominators):

- `syntax_valid_rate = valid_candidates / generated_candidates`
- `simulation_complete_rate = completed_simulations / started_simulations`
- `core_is_pass_rate = core_IS_pass / completed_simulations`
- `all_checks_pass_rate = all_checks_pass / completed_simulations`
- `unique_candidate_rate = unique_eligible_families / all_checks_pass`
- `approved_submit_rate = finally_accepted_and_active / submitted_attempts` (if program permits observation)
- `independent_family_yield = newly_eligible_economic_families / simulations_spent`
- `robust_yield = unique robust finalists / total experiments including failures`

All metrics must be stratified by field class, data category, region, delay, universe, family, representation, source, and lookback family. Do not estimate probability from this single user's initially selected winners and label it a general acceptance probability. If learning policy is adaptive, track sampling propensities and evaluate on prospective held-out batches.

**Primary optimization:** robust independent hypotheses per simulation budget. Secondary: all-check-pass conversion. Do not optimize IS Sharpe or raw simulated volume alone.

## 10. Controlled A/B benchmark for mining strategies

To know whether a 'high probability' method exists for this account, test under equal simulation budgets, fixed eligible fields, same timing/settings and same current platform checks:

- A: plain static templates conditional on field semantics.
- B: unconstrained LLM proposals (still syntactically validated) as research control.
- C: field semantic passport -> hypothesis -> typed AST -> limited controlled feedback.

Pre-register outcome metrics; count all generated and simulated candidates; hold back an untouched family/time test if possible; report confidence intervals (not a hard-coded expected success %). A superiority claim is warranted only if C delivers higher independent, all-check passing/robust yield on future experiments. Preserve protocol and time stamps to reduce retrospective bias.

## 11. Non-negotiable safety/governance

- Do not assume automation or account-sharing permissions; read the owner's current BRAIN agreement.
- Never commit passwords, session tokens, cookies, raw proprietary field dumps or account-linked alpha results.
- Follow observed platform `Retry-After`, daily quotas, limits, and error messages; do not work around safeguards or use multiple accounts to evade limits.
- Distinguish `simulation passed` from `submitted`, and from `ACTIVE` + appropriate OS metadata; require user approval before irreversible submission unless explicitly delegated under permitted terms.
- No SuperAlpha: do not generate Selection expressions, Combo expressions, or `generate_stats(alpha)`/`self_corr(...)` in this regular Alpha generation pipeline.

## 12. Source ledger

**Current community code/docs**
1. https://github.com/angel4angelov-glitch/wq-alpha-pipeline
2. https://github.com/hitendras510/OpenAlpha-Brain
3. https://github.com/volcanoAlbert/WorldQuant-BRAIN-Alpha-Bench/blob/main/docs/ARCHITECTURE.md
4. https://github.com/QuantML-Research/wq-alpha-research
5. https://github.com/Ewan-Sutherland/WorldQuant---International-quant-competition-2026
6. https://github.com/Charlesdingd/alpha-evolve-loop
7. https://github.com/Fin-Agentian/openalpha/blob/main/docs/METHODOLOGY.md
8. https://github.com/zeron-G/worldquant-alpha-research-agent
9. https://github.com/shengkuan06/wq-alpha-agent
10. https://github.com/chinmayharjai/WQ_AUTO_ALPHAS
11. https://github.com/sanqiushu/worldquant-alpha-research-playbook/blob/main/SKILL.md
12. https://github.com/Khdeng/WorldQuant-Alpha-Autosubmission/blob/main/Alpha-Factory/Alpha_Construction_Methodology.md

**Reddit**
1. https://www.reddit.com/r/quantfinance/comments/1tys0d9/worldquant_brain_alpha_research_process/
2. https://www.reddit.com/r/quant/comments/1j9bdwb/was_wondering_how_to_start_and_build_the_first/
3. https://www.reddit.com/r/quantfinance/comments/1s9po3b/iqc/
4. https://www.reddit.com/r/quantfinance/comments/1wd70wb/got_an_alpha_idea_describe_it_in_chat_and/

**Academic integrity**
1. https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2326253
2. https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2460551

**Source caution:** GitHub README descriptions/marketing claims are not independent reproduction. Many repositories are not audited, and public alphas/settings often conflict with a specific account's current BRAIN mechanics.
