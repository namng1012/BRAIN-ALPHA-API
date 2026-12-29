# Alpha Engine — Blind Review 01: Visual Shell Only

**To:** Agent Code  
**Decision:** Proposed design, subject to repository reality and user approval.  
**Scope:** Phase 01 — Visual Shell / Design Freeze. No functional integration.

## 1. Mandatory scope boundary

**Modify only `alpha_engine_ui.py`.** This is the sole file authorized for modification in this task.

- Do not create, rename, delete, or modify any other project file, including dependencies, lockfiles, configuration files, core modules, scripts, tests, or documentation.
- Do not integrate the UI with the engine, BRAIN API, trigger server, webmail, Ollama, submission flow, Evolve, or persistent storage. Do not add new endpoints, services, adapters, or background workers.
- Work on the visual shell only: layout, navigation, presentation components, visual states, responsive behavior, and local presentation-only interactions (e.g., tabs, dropdowns, disclosure panels).
- Preserve existing application behavior, entry points, desktop/web launch modes, and existing CPU-only rendering configuration. Keep the existing resource monitor if already implemented; do not introduce a new telemetry subsystem.
- Operational controls may be shown as disabled placeholders. They must not perform real actions or imply that an operation succeeded. Clearly identify all sample values and simulated states as demo data.
- **All user-facing UI text must be in English**, including navigation, labels, headings, tooltips, placeholders, empty states, notifications, and errors. This explicitly supersedes the Vietnamese UI-label proposal in `ui-context.md` §6.1.

The user must be able to inspect and approve the complete visual shell before any further functionality is integrated. Stop at that approval boundary.

## 2. Design proposal, not an implementation mandate

This review is based on `ui-context.md`, especially §§2–6, and the existing Alpha Engine compact prototype. It is a blind review, not a source-code audit of the current repository.

**Use engineering judgment. Adapt the proposal to the actual project and available evidence.** Inspect the current `alpha_engine_ui.py` and relevant repository context read-only before editing. Reuse existing components and styles wherever practical. Do not force the proposed layout, component names, dimensions, or illustrative controls into the code if they conflict with the real project or create unnecessary complexity.

In short: *work with what the project actually has; do not build what it does not need* ("liệu cơm gắp mắm"). If an assumption cannot be verified, use an explicitly unavailable/placeholder state, document the limitation in your response, and continue with the visual design. Do not fabricate runtime capabilities or silently expand the scope.

The only non-negotiable constraints are the single-file boundary, English UI, visual-shell-only scope, preservation of existing behavior, and the user approval gate.

## 3. Visual direction

Preserve the original **Alpha Engine — Compact Dark Cyan** visual identity. Prefer the existing prototype over a generic admin template.

| Element | Suggested target |
|---|---|
| Default native window | 850 × 600 px |
| Minimum native window | 640 × 480 px |
| Main background | `#0b1019` |
| Card background | `#151d2b` |
| Active navigation | `#1c3044` |
| Primary accent | `#38bdf8` |
| Primary / secondary text | `#e2e8f0` / `#94a3b8` |
| Header / footer | ~42 / 24 px |
| Sidebar | ~140–154 px; optional 44 px collapsed rail |
| Card padding / gap | ~8–12 / 6–8 px |
| Body / KPI font | ~12–13 / 22–24 px |
| Input height / table row | ~32 / 28–32 px |

Use a single cyan/blue accent; reserve semantic colors for meaningful status indicators. Maintain thin SVG icons, clean sans-serif typography, compact cards, and high contrast. Avoid heavy animations, unnecessary charts, excessive nesting, or blanket page scaling that harms legibility.

These dimensions are design targets, not hard-coded requirements. Adjust them to the actual **content viewport**, which may be smaller than the native window due to window decorations.

## 4. Fixed application shell

```text
+----------------------------------------------------------------+
| [Logo] ALPHA ENGINE              [System status] [Settings]    |
+----------------+-----------------------------------------------+
| Overview       |                                               |
| Generator      |                                               |
| Simulations    |              Active workspace                 |
| Alpha Library  |                                               |
| Submission     |                                               |
| Evolve         |                                               |
| System Logs    |                                               |
| Settings       |                                               |
+----------------+-----------------------------------------------+
| ALPHA ENGINE                         CPU ...  |  RAM ...       |
+----------------------------------------------------------------+
```

- Keep exactly eight primary navigation destinations at this stage. No new modules or primary tabs.
- Header: branding, compact system readiness indicator, shortcut to Settings. No Start Run button in the global header.
- Sidebar: clear selected state, compact English labels, optional responsive collapse.
- Workspace: change by active page without moving the global shell.
- Footer: product identification and CPU/RAM readout (existing monitor only, if present).
- At the default window size, prioritize an Overview with no full-page scrolling. At smaller sizes, preserve readable content and reachable controls rather than clipping content to claim zero scrolling. Scroll only the workspace or individual tables/log panels when necessary. Keep header, navigation, and footer accessible.

## 5. Required visual coverage of all eight pages

Every page should have a concrete, inspectable visual composition. Do not leave an entire page as an empty heading or a generic "Coming soon" card. Use small, clearly labeled demo fixtures or honest empty states where needed. The following is the recommended content inventory; adapt the detailed arrangement to the available space.

| Page | Proposed visual composition |
|---|---|
| **Overview** | Four KPI cards (Generated, Simulated, Candidates, Submitted), current run summary and progress, compact throughput chart, worker/process status, recent events. Include system readiness without duplicating large panels. |
| **Generator** | Four configuration groups, requested/effective configuration preview, run control area, worker/event summary. Show common controls first and advanced fields via compact disclosure or internal tabs. |
| **Simulations** | Queue summary, simulation slot visualization, configured/effective concurrency labels, queue table grouped or filtered by region and delay, progress, recent HTTP 429/backoff events. |
| **Alpha Library** | Filter toolbar, compact result table (`Alpha ID`, `Sharpe`, `Fitness`, `Turnover`, `Classification`), skip-reason counts, selectable alpha details panel or drawer. |
| **Submission** | Candidate table, check-status placeholders, submission-status area. Clearly distinguish candidate, verified eligibility and confirmed submission; do not assume the engine supports automatic submission. |
| **Evolve** | Six-level hierarchy/breadcrumb, reward summary, weights table, sampling-policy information. Read-only visual concept. |
| **System Logs** | Compact terminal-style panel, source/severity/run filters, run/mail-thread log view, display-only Clear View affordance (never delete stored logs). |
| **Settings** | Four internal sections: Resources, Configuration, Services, Maintenance. Each has its own output/status area; see §7. |

### Overview — recommended priority

Prefer four KPI cards in one row when width permits; reflow at narrow widths. Place run progress and throughput in the central area, with compact workers and recent events beneath or alongside. Avoid showing the four run modes as four concurrent workers: the project permits **one run at a time**, with multiple worker processes inside that run. Use a mode label on the run card, not four simultaneously active mode cards.

## 6. Generator — visual form and mode states

Represent the 18 knobs from `ui-context.md` §4 across the four groups. The form must make their locations and intended controls inspectable, but does not need production validation, persistence, catalog loading, or a working configuration compiler.

| Group | Fields |
|---|---|
| Mode & Scope | `MODE`, `REGION`, `DELAY`, `UNIVERSE` |
| Field Narrowing | `THEME_FIELD`, `SUB_CATEGORY`, `DATASET`, `NEUTRALIZATION` |
| Generation & Submission | `FIELD_COUNTS`, `ALPHA_COUNT`, `WORKERS`, `SIM_MODE`, `NUM_BATCH` |
| Catalog Cuts | `MIN_COVERAGE`, `MAX_VALUE_SCORE`, `MIN_VALUE_SCORE`, `UNDERUTILIZED_MODE`, `MIN_ALPHACOUNT` |

Use English display labels; retain technical configuration keys where helpful. `MODE` and `SIM_MODE` are independent controls. Support visual exploration of all four modes through presentation-only interactions.

| Mode | Visual treatment |
|---|---|
| `regular` | Seven narrowing knobs shown as not applicable; field counts 1–2; batch concurrency fixed by engine when multi. |
| `theme` | Scope and narrowing groups available; field counts 1–3. |
| `theme-regular` | Scope and narrowing groups available; field counts ≥3 within actual project limits. |
| `spa-regular` | Scope and neutralization available; catalog category/subcategory/dataset not applicable; field count fixed at 1; source is SPAlphas. Do not assume catalog-cut behavior without evidence. |

`FIELD_COUNTS` can represent multiple entries when supported; `ALPHA_COUNT` is per entry, not necessarily the total. Show a requested total and a separate effective configuration area. Do not present client-side guesses as engine-normalized values. If illustrating normalization, label it as demo. In production, scope compatibility and batch rounding belong to the existing backend, not this shell.

For non-regular modes, an empty region is not equivalent to all regions: the documented scope check falls back to GLB. Communicate this distinction visually. Do not hard-code a new authoritative catalog, platform rule set, or validation engine.

## 7. Settings — four internal sections

Keep all four groups visible through compact internal navigation; do not force the user to scroll through a long settings form.

| Section | Visual inventory |
|---|---|
| **Resources** | CPU, RAM and resource summary. Reuse existing psutil display where available. |
| **Configuration** | First-time configuration form layout based on the actual `.env.example` if it is available for read-only inspection. Mask secret fields; no credential values, saving, or file writes in this phase. Separate UI port from trigger-server port (documented defaults: 8080 and 9000). Reserve an area for configuration errors. |
| **Services** | Trigger-server readiness, run status, webmail status if available as a concept, Start / Check Status / Restart / Stop controls, Autostart affordance, dedicated output area. All new operational controls are non-functional placeholders. |
| **Maintenance** | Ollama KV cache display/selection, maintenance action selector, confirmation and separate output area, utility placeholders as justified by the real project. No commands executed. |

Do not invent environment variable names, service commands, or available maintenance actions. If exact details cannot be verified, represent the region of the interface without pretending those capabilities exist.

## 8. Cross-page visual states

Provide an inspectable presentation-only representation of the following states. A small demo-state selector is acceptable if needed for review; clearly label it and keep it separate from real service status.

| System state | Expected visual treatment |
|---|---|
| Not Configured | Prioritize Configuration; operational controls unavailable. |
| Configured / Not Ready | Show server readiness separately; service setup area accessible, run controls unavailable. |
| Maintenance | Prominent maintenance notice; run controls unavailable; indicate that remote triggering must be considered before real integration. |
| Ready | Show distinct run states: Idle, Running, Finished. Represent availability rules visually without actually triggering anything. |

Server readiness is not run status. A run may originate from Webmail, local HTTP, or direct execution; show source only when known or explicitly illustrative. Never imply that UI-only disabling prevents remote webmail triggers. Preserve the future requirement for one run at a time and the mail-thread invariants, without implementing them here.

## 9. Performance, security, and behavior guardrails

- Stay with the installed NiceGUI / psutil / pywebview stack. No dependency changes, separate frontend, or new framework.
- Preserve CPU-only native rendering and existing desktop/web launch compatibility. Do not add GPU or WebGL requirements.
- Use bounded demo tables/logs; avoid expensive animations, unnecessary refresh loops, or loading historical results into memory for a visual prototype.
- No plaintext credentials, SMTP passwords, tokens, persona URLs, or real confidential alpha expressions in demo content.
- Do not read or write live run locks, mail-thread state, Evolve weights, result files, or other runtime artifacts for the purpose of populating the shell.
- Preserve original business behavior. No hidden engine calls behind a visual control.

## 10. Acceptance and stop condition

Before returning, verify as far as the available environment allows:

- [ ] The only file modified is `alpha_engine_ui.py` (inspect the relevant diff; do not revert unrelated pre-existing user changes).
- [ ] All eight navigation pages are visually inspectable and consistently styled in English.
- [ ] The original Alpha Engine visual identity remains recognizable.
- [ ] The default compact window and minimum-size layout are usable; no full-window overflow, inaccessible controls, or overlapping panels. Overview fits without scrolling at the default viewport where practical.
- [ ] Generator mode differences, all configuration groups, and all four Settings groups are visible or reachable through presentation-only interactions.
- [ ] Readiness and run status are distinct; mock data and unsupported operations are clearly labeled.
- [ ] No new real operational integration, persistent writes, external calls, or changes to core behavior have been introduced.
- [ ] Existing desktop/web entry points remain intact; run a syntax check and visual smoke test if feasible. State which checks were actually performed and which were not.

Return a concise implementation report **in the agent response**, not a new repository file. Include: changes to the visual shell, deviations from this proposal and reasons, checks performed, known limitations, and confirmation of the single-file scope. Show screenshots or previews in the response if the environment supports this without modifying other repository files.

**STOP after completing the visual shell. Do not proceed to functional integration, even if it appears easy. The next phase requires explicit user approval of the UI design.**
