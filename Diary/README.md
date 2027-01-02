# Research Diary

Research log for the Brain-Alpha-API project. Three files, one per category, append-only.

| File | Contains |
|---|---|
| `conversation-log.md` | chat summaries, requests, outcomes, files touched, open questions |
| `code-technique.md` | reusable coding patterns, non-trivial fixes, helper functions |
| `methodology.md` | data split policy, normalization, evaluation protocol, research decisions |

Each entry carries a 1–10 importance score. Entries are written at the end of a chat session, and mid-session for any item scoring 6 or above; the score is a label for later filtering, not a write gate.

## Tags

Entries **may** carry a `**Tags:**` line. Tags are lowercase, hyphenated, and reused across entries so a topic can be pulled up in one search. A tag is optional — an entry without tags is still valid.

Current tags:

| Tag | Chủ đề |
|---|---|
| `reform alpha with LLM` | Chuyển FASTEXPR thô thành bản dễ đọc bằng LLM |
| `multi vs single simulation` | Cơ chế Multi-Simulation và Single-Simulation của BRAIN API |
| `alpha description template` | Description ba dòng BRAIN yêu cầu khi submit alpha |
| `scope structure` | Cấu trúc `config/scopes.yaml` và cách draw scope |
| `ace-lib-docs` | Đọc hiểu `Docs/ACE_API__Gold_/` |
| `expression-profile` | Cấu trúc `profile` của một expression |
| `scale-fix` | Rank-wrap operand của operator nhạy scale |
| `scope-as-filter` | Dùng scope làm bộ lọc field |
| `parallel-generation` | Sinh alpha song song bằng process pool |
| `field-metadata` | Metadata của field từ catalog |
| `composition-layer` | Ranh giới giữa lớp ghép và primitive operator |
| `diary-tagging` | Chính quy trình ghi diary |
| `Expression-builder accelerate` | Tăng tốc bộ sinh |
| `docs-expression-builder` | Tài liệu bộ sinh |
| `drift` | Cơ chế chống drift (discount, CUSUM) |
| `cusum` | CUSUM / Page-Hinkley change-point detection |
| `discount` | Discounted Thompson Sampling, hệ số gamma |
| `thompson-sampling` | Lấy mẫu Thompson trên hậu nghiệm |
| `baseline` | Cách tính baseline/trung bình chuẩn hóa reward |
| `reward-normalization` | Chuẩn hóa reward theo group/mode |
| `draw-floor` | Sàn khám phá `DRAW_FLOOR` của draw có trọng số |
| `false-alarm` | Báo động sai của cơ chế phát hiện |
| `selection-bias` | Thiên lệch do mẫu đã chọn lọc |
| `feedback-loop` | Vòng phản hồi tự khuếch đại |
| `simulator` | Mô phỏng thế giới giả |
| `null-control` | Phép thử null (không drift) dùng làm đối chứng |
| `corpus-bias` | Cấm dùng alpha của account (sản phẩm policy cũ) làm chuẩn cho hệ thống mới |
| `mcp` | Kiểm tra hoạt động của một MCP server (namespace, tool list, handshake) |
| `memorygraph` | MemoryGraph MCP server và `.cursor/memory.db` |
| `sqlite` | Backend SQLite của MemoryGraph |
| `rules` | Bộ rule `.cursor/rules/` và cơ chế nạp rule của Cursor |
| `token-cost` | Đo chi phí token của context luôn thường trực |
| `evolve-ledger` | Ledger của cơ chế evolve (`Evolve/field_ledger_YYYY-MM.jsonl`) |
| `uniform-probe` | Arm đều (uniform arm) — mẫu không bị chọn lọc |
| `weight-cache` | CSV cache của `WeightCache` (`Evolve/weights.csv`) — 6 tầng, cập nhật sau mỗi alpha |
| `catalog` | Catalog của platform (`Functions/catalog/`) — archive, drawable positions, cache theo scope |
| `flaky-test` | Test chỉ fail khi chạy cả suite, pass khi chạy riêng — thường do draw ngẫu nhiên |
| `baseline-cell` | Ô bối cảnh và chuỗi ô cha của baseline |
| `data-provenance` | Quy tắc 14 — dùng cache/log/ledger/history chỉ khi operator yêu cầu |
| `docstring` | Docstring phải sửa cùng lúc với code (Rule 03 §1c) |
| `superalpha` | Khái niệm `type=SUPER`, selection/combo, scope `SELECTION`/`COMBO` trong BRAIN API |
| `community-research` | Leaks và thực hành cộng đồng về BRAIN (GitHub, Reddit, LinkedIn, Medium) |
| `mail-thread` | Thread mail của một run: gốc, chuỗi References, vòng đời |
| `mail-threading` | Cô lập nhãn và subject giữa các thread mail của nhiều run |
| `closed-thread` | Thread đã đóng (`mail_closed.json`) — trả lời một lần rồi im lặng |
| `docs-drift` | Tài liệu mô tả khác với code hiện hành — rà soát docstring + Docs |
| `exploit-mode` | Mode khai thác bảng trọng số: chỉ đọc, không cập nhật |
| `direct-execution` | Rule 15 — nghe lệnh, không phân tích khi không được yêu cầu |
| `auto-commit` | Quyền commit tự động của agent — **đã bị gỡ** (Rule 15 §2, 2026-12-06) |
| `docs-structure` | Bố cục cây `Docs/` và nguyên tắc phân loại tài liệu |
| `docs-index` | `Docs/README.md` là index bắt buộc của toàn cây |
| `reference-folders` | Folder code tham khảo chỉ đọc và cách loại khỏi analysis tooling |
| `path-refactor` | Truy vết và sửa đường dẫn khi di chuyển file/thư mục |
| `concurrency-limit` | Trần concurrency của platform học từ 429 |
| `429-throttling` | Xử lý 429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED |
| `wave-estimator` | Ước lượng trần từ nhóm POST đang bay (wave) |
| `submit-dispatcher` | `Functions/submit/dispatcher.py` — hàng đợi, slot, nhánh quyết định |
| `shrink-audit` | Audit rút gọn codebase bằng `shrink-anything MCP` |
| `dead-code` | Phát hiện và gỡ code chết / biến chết |
| `unused-dependencies` | Gỡ dependency không ai import |
| `dedup-tests` | Gộp fake/helper trùng lặp trong test |
| `run-label` | Nhãn `YYYYMMDD-HHMMSS` của một run trong subject và body mail |
| `underutilized-fields` | Cờ `underutilized` của BRAIN: miễn quota simulation, theme Power Pool |
| `catalog-cache` | Cache catalog theo scope của `Functions/catalog/data.py` |
| `ast-verify` | Chứng minh tương đương hành vi bằng AST thay vì diff text |
| `test-seam` | Import trong `main.py` mà test patch vào — không được xoá tùy tiện |
| `false-positive` | Kết quả của công cụ phân tích không phải là phát hiện thật |
| `rule-demotion` | Hạ rule khỏi alwaysApply, chuyển cơ chế sang skill |
| `commit-guard` | Pre-commit hook + CI chặn commit tự ý |
| `is-os-gap` | Cơ chế evolve chưa tách dữ liệu IS/OS |
| `session-renewal` | Lịch gia hạn session của notify (hai mốc T-30 / T-5 phút) |
| `persona-link` | Vòng đời link xác minh persona (TTL 240 s của platform) |
| `login-budget` | Ngân sách login của ngày (`LOGIN_DAILY_LIMIT`) |
| `notification` | Feature notify — mail, watcher, thread |
| `concurrency` | Tranh chấp giữa các thread của một run |
| `session-guard` | Guard của session (401 → re-login) |
| `one-shot-relogin` | Re-login một vòng rồi bỏ |
| `architecture-audit` | Audit kiến trúc cấu trúc (directory, module, dependency, chấm điểm) |
| `structural-refactor` | Tái cấu trúc thư mục / module mà không đổi hành vi |
| `coupling` | Coupling giữa module — đo trên production, không phải trên toàn repo |
| `cohesion` | Cohesion của class (LCOM4) và package |
| `dependency-graph` | Đồ thị import dựng bằng AST để tìm hub và cycle thật |
| `cache-ttl` | Tuổi tối đa của snapshot catalog (15 ngày) và cơ chế refetch |
| `txt-mmap` | Định dạng cache TXT + mmap + offset index (`txt-mmap-v1`) |
| `cache-format` | Định dạng lưu trữ của cache trên đĩa |
| `model-selection` | Chọn model LLM cho worker (gate chất lượng trên payload thật) |
| `batch-alignment` | Căn tổng alpha theo bội số của LCM các batch size |
| `spa-store` | Kho `SPAlphas/` — alpha đạt ngưỡng SPA lưu mmap+txt theo bảng scope |
| `secondary-alpha` | Alpha thứ cấp: trộn hai alpha đã đo của cùng một scope bằng một template + một weight |
| `editor-format-drift` | IDE tự format khi lưu, đổi indent mà không đổi logic — phát hiện bằng `git diff -w` rỗng |
| `gpu-contention` | Tranh chấp GPU giữa LLM local (Ollama) và training ngoài làm chậm generation |
| `manual-stop` | Dừng run bằng `kill` ngoài server và dọn `run.lock` |
| `ui-design` | Thiết kế giao diện NiceGUI / thẩm mỹ dashboard cho alpha engine |
| `nicegui` | Sandbox `alpha_engine_ui.py` — UI prototype NiceGUI, demo data |
| `recipe-generation` | Mẫu hình recipe thay random operator trong `_leaf`/`_join_round` |
| `operator-diversity` | Đa dạng ý tưởng operator/subfamily/recipe |
| `post-wrappers` | Tầng `_post_wrap` / `POST_WRAPPERS` trên root sau join |
| `anti-repeat` | Chặn lặp cấu trúc/signature trong một expression |
| `auto-registration` | Tự thu thập registry từ định nghĩa thay vì liệt kê tay |
| `cache-rebuild` | Khôi phục CSV cache dẫn xuất từ ledger gốc |
| `webmail-testing` | Test offline luồng webmail (`BRAIN RUN` / `MODE=...`) |
| `operator-transition` | Chuỗi chuyển operator bậc 2 (`OperatorTransitionCache`) |
| `operators-ledger` | Ledger riêng `Evolve/operators_ledger_YYYY-MM.jsonl` cho `operator_chain` |
| `ci` | CI GitHub Actions (test, lint, rules, commit-guard) |
| `ruff` | Ruff check/format, khác biệt giữa `uvx ruff` và `uv run ruff` |
| `py314` | Python 3.14 / PEP 758 `except A, B:` và `target-version = "py314"` |
| `hooks` | Script trong `.cursor/hooks/` |
| `ssh` | Truy cập máy chạy server qua SSH để chẩn đoán runtime |
| `uvicorn` | Server trigger uvicorn / `brain-trigger.service` |
| `mail-trigger` | `MailTrigger` — watcher IMAP quyết định mail nào kích hoạt run |

## Tra cứu

```bash
# Mọi entry có một tag
rg -n "tag: multi vs single simulation" Diary/

# Chỉ một file, một tag
rg -n -A 12 "tag: multi vs single simulation" Diary/methodology.md

# Liệt kê các tag đang dùng và số lần dùng
rg -o "\*\*Tags:\*\* (.+)" -r '$1' Diary/*.md | sort | uniq -c | sort -rn
```

Một tag mới phải được thêm vào bảng trên khi được tạo lần đầu.

## Mẫu entry

### `conversation-log.md`

```markdown
## 2026-09-20T10:06:00Z | chat-summary | score: 6

**Request:** <user's exact phrasing, ≤ 2 sentences>

**Outcome:** <what was done / what changed, ≤ 3 sentences>

**Files touched:** <one per line>

**Open questions:** <or "none">

**Sentiment:** 6 — solid breadcrumb for replaying the session.
```

### `code-technique.md`

```markdown
## 2026-09-20T10:06:00Z | code-technique | score: 7

**Where:** <file:line-range, or function name>

**Pattern:** <one-line name>

**Why:** <what problem it solves, what bug it prevented>

**Reusable in:** <other modules where the same pattern should apply>

**Sentiment:** 7 — non-obvious, reviewer would ask why not `df.loc[t1:t2]`.
```

### `methodology.md`

```markdown
## 2026-09-20T10:06:00Z | methodology | score: 8

**Decision:** <the choice that was made>

**Alternatives considered:** <one per line, with one-line reason each>

**Rationale:** <why this choice, citing domain convention when relevant>

**Impact on reported results:** <what changes if a reviewer asks us to flip this>

**Sentiment:** 8 — affects IS/OS numbers, defensible via quant convention.
```

Header: `## <ISO-8601 UTC> | <kind> | score: <1-10>`, `<kind>` ∈ {`chat-summary`, `code-technique`, `methodology`}. Một timestamp không dùng lại trong cùng file — thêm `Z.1`, `Z.2` nếu hai entry rơi cùng giây.
