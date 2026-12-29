# Blind Review 02 — Overview Redesign: Repository Feasibility Audit

## Role and objective

Act as the repository-aware Code Agent. Independently assess the proposed Overview redesign for Alpha Engine using the current repository, not the blind reviewer's assumptions. The attached `alpha_engine_overview_v2.png` is a visual reference, not a binding implementation specification. The goal is a compact, information-dense mining and operations dashboard that is genuinely useful, not a collection of decorative charts.

**This pass is audit-only. Do not modify or create any repository files. Do not implement the redesign or integrate functionality yet.** Return your report in the conversation. After the user approves the final visual shell, any subsequent visual-shell implementation must modify only `alpha_engine_ui.py`. Preserve the other seven pages, existing navigation, CLI modes, behavior and all core contracts. No new dependencies, services, databases, schemas, endpoints, instrumentation, or core refactors are authorized. Do not start/stop services, run mining, log in to BRAIN, send mail, mutate state, or make network calls during this audit.

Use engineering judgment: work with what the project actually has. Simplify, replace, merge, or omit proposed panels if the evidence or available space does not justify them. Do not build features simply because they appear in the reference figure. Report deviations and reasons. All user-facing UI text must be **English**.

## 1. Review the existing page

Read `alpha_engine_ui.py`, the relevant project documentation (including `ui-context.md` if available), and only the existing repository sources necessary to establish data provenance. Inspect the current Overview layout and identify why it appears monotonous: visual hierarchy, redundant labels, poorly specified charts, unused workspace, inconsistent time scopes, and lack of outcome/operational context. Distinguish demo fixtures from actual data sources. Do not treat an existing placeholder as proof that corresponding live telemetry exists.

Preserve the existing Alpha Engine visual language: dark surfaces, cyan primary accent, restrained success/warning colors, thin SVG icons, compact spacing, readable type. Preserve the existing shell (header, eight-item sidebar, footer), default 850 × 600 window and 640 × 480 minimum. The figure depicts a nominal 850 × 600 **content viewport**; account for native window decorations and actual available content size. At the normal size the Overview should fit without page-level scrolling or clipped labels. At the minimum size, prioritize legibility and essential status; compact/reflow panels or allow bounded internal scrolling rather than hiding information. Do not force everything into one view by shrinking text to an unreadable size.

## 2. Audit the candidate panels

The figure uses one coherent current-run demo context. Numbers and statuses in the figure are illustrative, not claims about the repository. The preferred panel arrangement is a compact run strip, four KPI cards, a throughput/health row, then an outcomes/events row. These are proposals, not obligations to create missing capabilities.

| ID | Proposed component | Evidence to investigate | Safe fallback |
|---|---|---|---|
| A | Active Run: authoritative lifecycle status, effective mode and simulation mode, trigger source, effective target, configured worker count, progress | Existing run state, effective config, persisted run identity, progress counters | Keep lifecycle state; show `Unavailable` for unsupported details. No simultaneous four-mode workers. |
| B | KPI: Generated, Simulated, Candidates, Submitted | Exact counter semantics, scope, storage and update timing; authoritative submission evidence | Keep supported counts only; `— / Not available` for missing data; never infer Submitted from candidates, mail, or successful simulation. |
| C | Mining throughput: completed alphas per 5 min, optionally generated alphas per 5 min | Timestamped generation/completion events or reliable persisted interval counts; timestamp timezone and gaps | One supported series, or an explicit unavailable state. Do not synthesize historical curves from cumulative totals. |
| D | Operational health: server readiness, BRAIN session, webmail watcher, HTTP 429 count, active/effective simulation slots, login budget | Existing independent state/telemetry sources, actual observed values, limits and freshness | Only show evidence-backed indicators. Show unknown/stale rather than green. Omit latency unless actual timestamps support a meaningful measure. |
| E | Outcome breakdown: candidates, below threshold, fitness/turnover, shape rejection, measurement error, pool skip | Actual classification enum/branches, counters, CSV schemas and exclusivity; whether all branches are observable during a run | Use the real categories and labels; do not invent branches or sum overlapping categories. A simple count table is sufficient. |
| F | Recent events: time, source, short message, severity | Existing bounded log tail / event feed, ordering and sanitization | A short sanitized log tail or explicit unavailable state; never display credential, token or persona verification URL. |

Check whether the existing system already exposes these values through its local HTTP status interface, existing runtime state, results/CSV, log files or other authoritative sources. Confirm exact paths/symbols/fields from the repository; the blind review does not authorize any new data source. Use environment-configured paths when relevant; do not assume fixed absolute paths.

## 3. Metric and state contracts to verify

- **Scope:** current run is the preferred Overview scope. If only day-level or historical counts are available, explicitly label that scope; do not combine day totals with current-run denominators. Verify run identity across restarts and day boundaries. `session_*` may be overwritten by a subsequent run; do not treat it as immutable run history. Avoid double counting `session_*` and `total_*`.
- **Progress:** use the effective target after the existing engine's adjustments, not an unvalidated requested `ALPHA_COUNT`. Clarify what generated, submitted-to-simulation, completed, measured, classified, skipped and failed each mean. Do not assume they share one denominator. Show progress only if numerator and denominator describe the same scope and unit. No fabricated ETA.
- **Quality:** use the existing classifier as source of truth. A candidate is not necessarily eligible for submission or actually submitted. Candidate yield in the figure is candidates / classified outcomes (18/460 = 3.9%); recommend a different denominator if the repository warrants it and name it explicitly. Do not introduce evaluation logic or thresholds into UI.
- **Throughput:** show counts per time interval, not a cumulative count mislabeled as a rate. Distinguish alphas and batches. Specify timezone, sampling interval and data freshness. Do not manufacture a series from a single aggregate or treat missing intervals as zero without evidence.
- **Capacity:** distinguish configured workers, active workers, configured batch concurrency, actual in-flight slots, adaptive effective limit, and platform ceiling. A batch slot is not an alpha or a worker. Keep single/multi semantics and any regional limits consistent with existing code. Show a configured value as configured, not observed utilization.
- **Lifecycle:** configuration readiness, server readiness, run lifecycle, session health and watcher health are distinct states. One run at a time. Existing states are authoritative; no inferred green health from process existence alone. Account for unconfigured, server unavailable, maintenance, idle, running, finished and stale/unknown data. A demo running view must be explicitly marked and never appear to be a real run.
- **Webmail:** preserve current thread identity and run summary invariants. Overview is read-only; no extra trigger path. Redact secrets and verification links in any future logs.

## 4. Audit visual and implementation feasibility

Evaluate the proposal against the actual NiceGUI version and current components. Prefer existing HTML/CSS/SVG or native NiceGUI elements; `ui.echart` is an option if already supported and useful. Avoid new dependencies, unnecessary animation, gradients used only for decoration, high-frequency full-page refresh, broad file scans and unbounded log rendering. Existing CPU-only native rendering and desktop/web modes must be preserved. No new GPU requirement. No changes to CPU/RAM monitoring in this audit.

Explain which layout is best at 850 × 600 and 640 × 480. If the figure is too dense for the actual content viewport, present a smaller alternative (for example, compact run strip, four KPI cards, one meaningful chart, bounded outcome/events views). Describe what should stay visible first, what can be collapsed, and what belongs in Simulations, Alpha Library or System Logs rather than Overview. Maintain English labels and clear unavailable/empty/demo states. If layout testing is possible later, verify native and web content viewports, wrapping and keyboard access; do not claim a native test that was not run.

## 5. Required audit report — return in chat only

Return a concise report with the following sections:

1. **Current Overview diagnosis** — what is actually present, what is redundant, what is missing.
2. **Feasibility matrix** — one row per metric/status/series (not merely per panel). Include `Panel/Metric | Exact repository evidence (file:line or symbol + field) | Scope/unit | Availability | Cost/risk | Recommendation`. Use the availability definitions below.
3. **Coverage** — count each distinct proposed metric once, report `Direct`, `Derivable`, `Missing`, `Unverified`, and `Not applicable` separately. If giving a coverage percentage, define the denominator as all applicable proposed metrics and calculate `(Direct + Derivable) / applicable`. Do not count demo/placeholder as supported; report visual feasibility separately from live-data feasibility. Do not invent a percentage if the inventory is incomplete.
4. **Recommended final Overview layout** — a compact wireframe/table of retained panels, English labels, unavailable/empty states, and rationale for deviations from the figure. Rank items P0 (critical operational truth), P1 (useful overview), P2 (optional). Explicitly name the smallest useful design.
5. **Implementation plan for a later approval** — list only changes that would be needed within `alpha_engine_ui.py`; identify any data gap needing future core work as deferred, not a task to implement. Indicate how you would demonstrate fit at normal/minimum viewport and preserve existing behavior.
6. **Stop and await approval** — state whether any files were modified (expected: none), any limitations in your inspection, and what is ready for user approval. Do not continue into implementation.

Availability definitions:
- **Direct**: exact data exists in a usable authoritative source, with verified semantics.
- **Derivable**: a simple, bounded read-only derivation from existing verified data is possible without changing core contracts; describe the derivation.
- **Missing**: verified that the required information is not exposed/persisted; do not implement instrumentation.
- **Unverified**: insufficient evidence; identify what is unknown. Never silently promote to Direct.
- **Not applicable**: metric has no meaning in a given mode/state; explain why (do not use to inflate coverage).

## Reference guidance (non-binding)

- Grafana dashboard best practices: https://grafana.com/docs/grafana/latest/visualizations/dashboards/build-dashboards/best-practices/
- Grafana visualization principles: https://grafana.com/docs/learning-hub/build-a-dashboard/03-how-a-dashboard-is-built-and-shared/06-dashboard-reference/ (use the official dashboard design guidance; no Grafana dependency is requested)
- Google SRE, Monitoring Distributed Systems: https://sre.google/sre-book/monitoring-distributed-systems/ — traffic, latency, errors and saturation are a prioritization heuristic, not a requirement to invent missing telemetry.
- NiceGUI ECharts: https://nicegui.io/documentation/echart — only if suitable for the installed version and CPU-only UI.

**Acceptance for this pass:** a repository-grounded recommendation and an honest estimate of what the existing project can support. No code changes. No functional integration. The user will decide whether to approve the revised visual shell before any implementation.
