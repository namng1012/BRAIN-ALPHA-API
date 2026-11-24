# 00 — Tổng quan & So sánh 3 hệ thống Alpha Mining

> Tài liệu này tổng hợp kiến trúc, thuật toán và bằng chứng code (cite theo `file:line`) của toàn bộ 3 repo trong `Reference-System/`.
> Mọi claim về "hiệu quả" đều kèm mức độ bằng chứng: **đo offline** (chỉ dữ liệu lịch sử), **thí nghiệm online có quyền**, hoặc **chưa kiểm chứng**.

---

## 1. Ba hệ thống, ba triết lý

| | `worldquant-alpha-mining` | `worldquant-miner` | `wq-alpha-research` |
|---|---|---|---|
| **Dạng** | Framework + 9 plugin miner | Ứng dụng monolithic 2 generation | Skill/playbook tự tiến hoá |
| **Tầng trừu tượng** | Miner → queue → simulate → audit → submit | Coordinator → generator → simulator → storage | SKILL.md (playbook) + `evolve_skill.py` |
| **Nguồn tín hiệu** | Toán tìm kiếm (GP/MCTS/RL/TPE/QD/SA/…) | Template + skeleton factory + LLM/Ollama | Kinh tế học + heuristic từ thực hành |
| **Điểm mạnh** | Kiểm toán được, fail-closed, đo lường đầy đủ | Tự thích ứng, nhiều lớp heuristic, shadow backtest | Tri thức domain gọn & đúng |
| **Điểm yếu** | Quá nặng, cần online simulation | Không có shared pipeline gate, lịch sử rời rạc | Không có search engine |

### 1.1 Nguyên tắc thiết kế cốt lõi của `worldquant-alpha-mining`

Tài liệu `miners/base.py:1-7` nêu rõ ranh giới trách nhiệm:

```1:7:Reference-System/worldquant-alpha-mining/miners/base.py
"""Miner plugin interface.

A miner only generates candidate rows (the shared queue schema). Everything
after generation - simulation, IS checks, audit gate, submission, ACTIVE
verification and property fill - belongs to wq_pipeline and is identical
for every miner.
"""
```

Đây là quyết định kiến trúc quan trọng nhất: **9 miner chỉ sinh candidate, không tự submit**. Mọi đường submit đi qua cùng một `audit.py` + `submit.py`. Hệ quả: miner nào cũng không thể "đường vòng" gate.

---

## 2. Ma trận 9 thuật toán tìm kiếm (repo 1)

| Miner | Lớp thuật toán | Biến quyết định | Fitness/energy | Cite |
|---|---|---|---|---|
| `template_scan` | Enumeration có hướng dẫn | field × hướng kinh tế | không có (offline) | `miners/template_scan/generator.py:144-180` |
| `neuro_gp` | GP + surrogate + UCB prior | field, window, op | surrogate + field-UCB | `miners/neuro_gp/surrogate.py:65-292` |
| `gp_tree` | Typed GP + MAP-Elites archive | AST đầy đủ | reward v2 từ simulation thật | `miners/gp_tree/evolution.py:79-335` |
| `mcts` | MCTS/UCT | action = (grow leaf, op) | surrogate + field-UCB | `miners/mcts/search.py:125-208` |
| `anneal` | Simulated annealing đa chuỗi | mutate + settings flip | surrogate + field-UCB | `miners/anneal/engine.py:63-88` |
| `tpe` | Bayesian optimization (Optuna TPE) | direction × field × op × window | surrogate + field-UCB | `miners/tpe/__init__.py:103-135` |
| `rl` | PPO token-level trên RPN | token sequence | surrogate + field-UCB | `miners/rl/engine.py:86-185` |
| `qd` | MAP-Elites quality-diversity | niche = (op, win band, TO band) | reward v2 | `miners/qd/archive.py:30-225` |
| `hypothesis_search` | Declarative + stratified budget | field trong role, window | acquisition 4 thành phần | `miners/hypothesis_search/engine.py:126-460` |

### 2.1 Năng lực thực sự của từng lớp (không phải marketing)

- **MCTS / Anneal / TPE / RL** đều **offline**: chạy trên surrogate, chỉ sinh candidate. Chúng **không** biết kết quả simulation thật trong vòng lặp (trừ khi đóng vòng qua `gp_tree/closed_loop.py`).
  - Vì vậy chúng dùng chung một năng lực ước lượng: `score_expression` = surrogate + field-UCB (`miners/search_common.py:64-78`).
- **GP Tree / QD** là 2 miner duy nhất có **closed-loop với simulation thật** làm fitness (`miners/gp_tree/closed_loop.py:1-10`, `miners/qd/archive.py:112-118`).
- **Hypothesis Search** là miner duy nhất **có kinh tế học đằng trước** và **có ngân sách bảo toàn** (tổng không bao giờ vượt `count`).

---

## 3. Chuỗi gate dùng chung (điểm khác biệt lớn nhất so với repo 2 & 3)

```
generate → (expression, settings) → dedup admit → simulate → metrics
   → coarse screen → submit-ready → IS checks → daily-return corr < 0.7
   → submit → poll ACTIVE → fill properties → ledger
```

Định nghĩa từng bước:

| Bước | Ngưỡng / hành vi | Cite |
|---|---|---|
| Dedup | 3 lớp: expression / (expr,settings) / core-skeleton | `wq_pipeline/fingerprints.py:164-227` |
| Coarse screen | Sharpe≥1.0, Fitness≥0.6, TO≤0.70, margin>0 | `wq_pipeline/fitness.py:164-170` |
| Submit-ready | Sharpe≥1.25, Fitness≥1.0, TO∈[1%,70%] | `wq_pipeline/fitness.py:173-178` |
| Correlation | Pearson của **daily return**, < 0.70, **fail-closed** | `wq_pipeline/audit.py:31-35`, `47-67`, `146-189` |
| Blocklist | corr ≥ 0.80 mới ghi `blocked_cores.jsonl` | `wq_pipeline/audit.py:35`, `230-240` |
| ACTIVE verify | status phải == ACTIVE, 201 ≠ thành công | `wq_pipeline/submit.py:45-50`, `wq_pipeline/audit.py:225-228` |

### 3.1 Vì sao phải dùng daily return chứ không dùng cumulative PnL

Đây là bài học được nhấn mạnh ở cả 3 repo:

- `wq-alpha-research/SKILL.md:336-338`: "**不要用累计 PnL 算相关**。累计曲线自带强趋势，会把不同信号的相关性严重夸大。"
- `wq-alpha-research/SKILL.md:520-528`: quan sát thực nghiệm — *hai alpha khác signal cluster vẫn có corr > 0.90 nếu tính trên cumulative PnL*, trong khi daily-return corr chỉ 0.3–0.6.
- Code tương ứng: `daily_returns_by_date()` chuyển cum_pnl → diff (`wq_pipeline/audit.py:38-45`), `evolve_skill.py:164-166`.

**Đây là điểm mà repo 2 (`worldquant-miner`) KHÔNG làm đúng** — xem mục 5.

---

## 4. Chiến lược dữ liệu lịch sử (điểm khác biệt cốt lõi)

Repo 1 có `HistoryRepo` — một view hợp nhất trên mọi ledger (`wq_pipeline/history_repo.py:1-36`):

- **Identity** = `(normalized expression, full settings key)` (`history_repo.py:143-147`)
- **Outcome classes** phân loại lỗi: transient (timeout/rate-limit/auth/network) vs **permanent** (expression_error/permission_error) vs completed (`history_repo.py:60-73`)
- **Conflict rule**: "trusted completed record is never overridden by a later transient error"; "the representative is the **LATEST** completed measurement (**never the max-return one**)" (`history_repo.py:25-31`)
- **Quan trọng**: timeout **không** bị coi là "negative label" và **không** bị dedup → vẫn retry được (`history_repo.py:319-329`)

Bằng chứng về lỗi mà thiết kế này sửa được, từ `docs/DIAGNOSIS.md:11-13`:

> 旧 `worldquant_cli/paths.py:default_history` 只读单个 `results/simulations.jsonl`（665 行），而完整记录有 63 个账本 + SQLite。修复：统一历史仓库…训练行 665 → 3,533

**Consequence for BRAIN Alpha API**: đây là pattern cần copy nguyên. Một hệ thống không có "outcome taxonomy" sẽ huỷ dữ liệu khi gặp timeout.

---

## 5. Repo 2 (`worldquant-miner`) — những gì nên lấy và những gì không nên

### 5.1 Nên lấy

| Kỹ thuật | Cite | Giá trị |
|---|---|---|
| Thompson Sampling bandit (Beta posterior) | `generation_two/evolution/advanced_bandits.py:42-75` | chọn operator/strategy theo phản hồi thật |
| Hierarchical bandit region→strategy→persona→operator | `advanced_bandits.py:136-198` | cấu trúc quyết định phân cấp |
| Self-Optimizer: exploration/temperature/mutation_rate tự chỉnh | `generation_two/evolution/self_optimizer.py:54-155` | tự thích ứng theo success rate |
| Skeleton Factory + Hot/Cold operator grading | `generation_two/skeleton_factory.py:212-290`, `293-377` | tránh "ai cũng làm rank/ts_rank" |
| Skeleton Cooldown (3 hit → cool 20 gen) | `generation_two/continuous_evolution.py:1394-1417` | chống khai thác 1 skeleton |
| Near-Miss multi-layer retry (Layer A–F) | `continuous_evolution.py:395-510` | tận dụng ứng viên "gần đạt" |
| Shadow Scorer: local backtest WQ-compatible | `generation_two/shadow_scorer/scoring/__init__.py:107-235` | lọc offline trước khi tốn quota |
| D0/D1 threshold khác nhau | `shadow_scorer/scoring/__init__.py:28-32` | D0 khắt hơn D1 |

### 5.2 Không nên lấy (đã xác định là anti-pattern)

| Vấn đề | Cite | Vì sao |
|---|---|---|
| Crossover là string concat `(a + b) / 2` | `generation_one/evolution/alpha_evolution_engine.py:219-230` | phá vỡ ngữ nghĩa toán học, không typed |
| Mutation chỉ đổi số `±1,±2` | `alpha_evolution_engine.py:310-319` | không đổi cấu trúc tín hiệu |
| Fitness tự chế `sharpe*0.5 + fitness*0.3 + (1/(1+to))*0.2` | `alpha_evolution_engine.py:79-81` | không liên hệ với gate thật của BRAIN |
| Parse expression bằng `if op in expression` | `alpha_evolution_engine.py:139-150` | `open` match `opening_x` → attribution sai |
| Crossover/mutation có thể sinh expression không hợp lệ | `alpha_evolution_engine.py:190-188` (`expression_to_string` trả về `"close"`) | tạo rác trong queue |

Đây chính là các lỗi mà repo 1 đã sửa lại bằng **typed grammar** (`miners/gp_tree/grammar.py:27-98`).

---

## 6. Repo 3 (`wq-alpha-research`) — tri thức domain có giá trị cao

Đây không phải search engine mà là **playbook kinh tế học + cơ chế tự tiến hoá**. Ba phần đáng lấy:

### 6.1 Template vàng & tham số mặc định

`SKILL.md:126-160` — 6 template đã verify + bảng default settings theo loại factor:

| Loại | Decay | Neutralization | Truncation | TO kỳ vọng |
|---|---|---|---|---|
| Chất lượng cơ bản | 0 | SUBINDUSTRY | 0.08 | 2–8% |
| Kỳ vọng analyst | 0–4 | INDUSTRY/SUBINDUSTRY | 0.08 | 9–16% |
| Technical reversal | 10–30 | INDUSTRY | 0.08 | 15–35% |
| Mixed | 4–20 | INDUSTRY/SUBINDUSTRY | 0.08 | 10–20% |

### 6.2 Bảng chẩn đoán lỗi IS check

`SKILL.md:176-190` — ánh xạ symptom → nguyên nhân → cách sửa. Đặc biệt:
- `LOW_SHARPE` chiếm **90.7%** failure → **bottleneck là chất lượng tín hiệu, không phải thiếu thuật toán search** (`SKILL.md:192-196`).
- Pass rate theo data type: **fundamental 40% > mixed 12.7% > technical 5.3% > khác 0%**.

Điều này khớp hoàn toàn với `docs/DIAGNOSIS.md:22` của repo 1: *"真正的瓶颈在质量而非数量… 不是缺少搜索算法"*.

### 6.3 Cơ chế tự tiến hoá (feedback loop)

`scripts/evolve_skill.py`:
- Snapshot fingerprint mỗi alpha: status, expression, settings, sharpe, fitness, returns, turnover, drawdown, margin, long/short count (`evolve_skill.py:178-197`)
- Phân loại family bằng token heuristic (`evolve_skill.py:199-216`)
- Tính daily-return corr với mọi ACTIVE trong DB (`evolve_skill.py:218-236`)
- Sinh "lesson" 1 dòng từ metrics + corr (`evolve_skill.py:238-262`)
- Chế độ `--apply` append vào SKILL.md + cập nhật `alpha_db.json` (`evolve_skill.py:362-375`)

**Bài học kiến trúc**: biến *playbook* thành artifact có version, có máy đọc được, và tự cập nhật từ dữ liệu thật — thay vì viết tài liệu tay.

---

## 7. Những bài học đã được chứng minh bằng số liệu

Từ `docs/DIAGNOSIS.md:11-23` (repo 1, đo offline trên 63 ledger + SQLite):

| Mốc | Giá trị |
|---|---|
| Raw simulation events | 4,016 |
| Unique identity | 3,858 |
| Completed + finite metrics (trainable) | 3,533 (91.6% của identity) |
| Qua coarse screen | 639 (18.1% của completed) |
| Qua submit metrics gate | **243 (6.9% của completed)** |
| Đạt submitted_active (local history) | 28 |

**Kết luận định lượng**: tỉ lệ sàng lọc ~7%. Nghĩa là 100 candidate → ~7 đạt metrics gate → ~1 đạt ACTIVE. Đây là con số để lên kế hoạch quota.

### 7.1 Bằng chứng đối chiếu có kiểm soát

`docs/DIAGNOSIS.md:44-48` — fix surrogate giảm MAE trên holdout thật:

| Metric | Trước | Sau |
|---|---|---|
| MAE trên holdout | 1.3159 | **1.2527** |
| Baseline mean MAE | 1.6236 | — |
| Baseline field MAE | 1.8037 | — |

Và `docs/DIAGNOSIS.md:45-49` — pilot online (58 check-only sim, USA TOP3000 delay1, seed=1):

| Miner | Tỉ lệ sim hợp lệ | Qua IS check | Sharpe max |
|---|---|---|---|
| hypothesis_search | 1.00 | 27.8% (5/18) | 2.25 (Fitness 2.12) |
| gp_tree | — | 5% (1/20) | ≤1.54 |
| template_scan | — | 0% | ≤0.75 |

**Giới hạn được nêu rõ** (`DIAGNOSIS.md:49`): single seed, single market, check-only, chưa submit, chưa kiểm SELF_CORRELATION → **không phải kết quả thống kê có ý nghĩa**. Đây là ví dụ rất tốt về cách báo cáo khoa học trung thực.

---

## 8. Bản đồ file → nội dung

| File tài liệu | Phạm vi |
|---|---|
| `00_OVERVIEW_AND_COMPARISON.md` | file này |
| `01_WORLDQUANT_ALPHA_MINING.md` | 9 miner, fitness v2, typed grammar, audit pipeline, history repo |
| `02_WORLDQUANT_MINER_GEN1_GEN2.md` | Gen1/Gen2, bandit, skeleton factory, near-miss, shadow scorer |
| `03_WQ_ALPHA_RESEARCH_SKILL.md` | playbook, field catalog, self-evolution |
| `04_BEST_PRACTICES_SYNTHESIS.md` | tổng hợp + khuyến nghị cho BRAIN Alpha API |

---

## 9. Ba nguyên tắc không được vi phạm (rút từ cả 3 repo)

1. **Fail-closed**: thiếu metric / NaN / fetch lỗi → **block**, không phải "coi như 0" hay "bỏ qua".
   - `wq_pipeline/fitness.py:52-61`, `wq_pipeline/audit.py:150-160`, `history_repo.py:88-97`
2. **Đo trên daily return, không trên cumulative PnL** khi kiểm tra correlation.
3. **201 ≠ ACTIVE**: phải poll lại `status == ACTIVE` sau khi submit.
   - `wq-alpha-research/SKILL.md:455-470`, `wq_pipeline/audit.py:225-228`
