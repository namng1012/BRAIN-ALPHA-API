# 04 — Tổng hợp: Học được gì để mining alpha hiệu quả

> Mục tiêu file này: **rút ra phương pháp**, không liệt kê lại code.
> Nguồn: `worldquant-alpha-mining`, `worldquant-miner` (Gen1/Gen2), `wq-alpha-research`.
> Áp dụng cho: project `Brain-Alpha-API` (`Functions/submit/`, `Diary/`, `Docs/`).

---

## Phần 1 — Bức tranh lớn: ai quyết định thành công?

### 1.1 Bằng chứng từ cả 3 repo

| Thước đo | Nguồn | Số liệu |
|---|---|---|
| Pass rate theo loại data | `wq-alpha-research/SKILL.md:197` | 基本面 **40%** > 混合 12.7% > 纯技术 5.3% > 其他 0% |
| IS check pass rate (đồng budget) | `worldquant-alpha-mining/docs/VALIDATION.md:104-108` | `hypothesis_search` **27.8%** > `gp_tree` 5% > `template_scan` 0% |
| Số alpha ACTIVE tích luỹ | `docs/VALIDATION.md:129` | 5 ACTIVE / 133 simulation (3.8%) |
| Nguồn data bão hoà | `docs/METHOD.md:44` | ACTIVE 48: pv 47.2%, analyst 35%, fundamental 3.3%, socialmedia 0%, model 0% |

### 1.2 Kết luận trung tâm

> **Thuật toán tìm kiếm không phải là nút thắt. Nút thắt là (1) nguồn tín hiệu có chất lượng kinh tế học, và (2) mức độ bão hoà của nguồn dữ liệu đó trong portfolio hiện có.**

Bằng chứng mạnh nhất: `hypothesis_search` (kinh tế học, không tiến hóa) thắng `gp_tree` (typed GP, MAP-Elites, closed-loop với metric thật) **5.5 lần** về IS pass rate, cùng budget, cùng market, cùng frozen history.

**Hệ quả thực hành**: đừng đầu tư thêm vào thuật toán tiến hóa trước khi đã khai thác hết giá trị của một nguồn dữ liệu chưa bão hoà.

---

## Phần 2 — Kiến trúc chuẩn đề xuất

Từ 3 repo, kiến trúc hiệu quả gồm 6 tầng, theo đúng thứ tự quan trọng:

```
TẦNG 6  Portfolio layer     — ACTIVE occupancy, blocklist core, novelty theo data-source
        ↑ (ngăn bão hoà)
TẦNG 5  Audit layer         — fail-closed: metric thiếu / PnL thiếu → block
        ↑
TẦNG 4  Selection layer     — fitness v2 (phạt constraint liên tục) + near-miss tuner
        ↑
TẦNG 3  Feedback layer      — history repo phân loại outcome, surrogate, field-UCB
        ↑
TẦNG 2  Search layer        — typed grammar / hypothesis cards / skeleton factory
        ↑
TẦNG 1  Knowledge layer     — playbook: template, tham số theo loại, chẩn đoán lỗi
```

**Quy tắc thứ tự**: tầng dưới phải đúng thì tầng trên mới có tác dụng. Sửa tầng 6 khi tầng 1 sai là lãng phí quota.

---

## Phần 3 — 12 kỹ thuật học được, xếp theo ROI

### 3.1 🥇 ROI cao nhất — làm ngay

#### K1. Tính correlation trên **daily return**, không phải cumulative PnL

Công thức bằng chứng: với \(C_t = \sum_{s\le t} r_s\), \(\text{Corr}(C^{(1)},C^{(2)}) \to 1\) khi \(t\to\infty\) bất kể signal. Thực nghiệm: cum-PnL corr của alpha bất kỳ > 0.90 (`wq-alpha-research/SKILL.md:525`).

- `worldquant-alpha-mining/wq_pipeline/audit.py:38-45` — `daily_returns_by_date()`
- `wq-alpha-research/SKILL.md:287-290` — `daily_returns()`

#### K2. Fail-closed mọi gate

Metric thiếu / NaN / Inf → `FAILED_REWARD = -2.0` (`fitness.py:52-61`).
PnL của bất kỳ ACTIVE nào thiếu → `corr_ok = False` (`audit.py:146-189`).
Không có ACTIVE nào đủ ngày chồng lấn → block (`audit.py:179-185`).

**Lý do**: correlation gate là thứ duy nhất chặn bạn khỏi việc submit 100 alpha trùng nhau. Nếu nó "fail open" thì mọi thứ khác vô nghĩa.

#### K3. Đo & dùng **mức bão hoà theo data-source**

Đọc ACTIVE set → tính share theo category → ưu tiên nguồn share thấp.

- `hypothesis_search/acquisition.py:379-397` — `source_novelty = 1 - share(category)`
- `worldquant-miner/skeleton_factory.py:293-314` — phân loại hot/cold operator (phiên bản operator-level của cùng insight)

Hiệu quả đo được: ACTIVE 48 alpha có socialmedia 0%, model 0% → budget tự động dồn sang đó.

#### K4. Fitness phạt constraint **liên tục**, không chỉ "không thưởng"

Bằng chứng: candidate Sharpe 1.2 / Fitness 0.29 / TO 1.5004 → v1 reward **+1.617** (chiếm slot elite), v2 reward **−0.363** (`docs/METHOD.md:16`).

Vì sao: turnover 150% không chỉ vô nghĩa — nó **làm hỏng elite**, và elite quyết định thế hệ sau.

#### K5. Đừng trùng lặp = **core skeleton**, không chỉ expression

Bọc thêm `rank`/`zscore`/`group_rank` không tạo tín hiệu độc lập — thực nghiệm corr > 0.8.

- `worldquant-alpha-mining/wq_pipeline/fingerprints.py:125-146` — `core_expression()` peel wrapper
- `worldquant-miner/generation_two/continuous_evolution.py:1436` — `max_per_skeleton=2`

Hằng số `max_per_skeleton = 2` xuất hiện **độc lập ở cả 2 repo** (và 4 chỗ trong repo alpha-mining) → rất đáng tin.

#### K6. Near-miss tuning: chỉ sửa **đúng chiều** của nguyên nhân

- `worldquant-alpha-mining/wq_pipeline/marginal.py:149-157` — suy luận từ công thức \(F = S\sqrt{|R|/\max(TO,0.125)}\): dưới TO floor 0.125, tăng decay vô ích.
- `worldquant-miner/generation_two/continuous_evolution.py:380-510` — 6 layer (A/B/C/D/E/F), mỗi layer một nguyên nhân.

**Kết hợp**: bảng biến thể rộng (Gen2) + logic suy luận (marginal.py).

#### K7. Validate surrogate bằng **time-ordered + family-grouped split**

`neuro_gp/surrogate.py:213-239` — không family nào được cắt đôi train/val. Nếu không, surrogate học skeleton thay vì học generalization.

### 3.2 🥈 ROI cao — rất nên có

#### K8. Typed grammar + hiệu chỉnh bằng log platform

`gp_tree/grammar.py:27-98`. Loại `ts_min`/`ts_max` vì 143 lần fail ("inaccessible or unknown operator"). Loại `log` khỏi random pool vì domain error (log số âm).

**Nguyên tắc**: grammar phải được kiểm chứng bằng log lỗi thật, không bằng docs.

#### K9. Outcome taxonomy: timeout ≠ alpha tệ

`history_repo.py:62-73`. Timeout/rate-limit/network/auth = transient → không dedup, không làm nhãn, vẫn retry được.

Nếu không phân loại từ đầu, bạn mất dữ liệu và train surrogate trên nhãn rác.

#### K10. Pre-screen theo ACTIVE occupancy — **trước khi** mô phỏng

`hypothesis_search/engine.py:206-213`: ACTIVE core skeletons vào Deduper occupied set → bỏ ứng viên chắc chắn bị chặn **trước** khi tốn quota.

Bằng chứng: round-2 có 3 ứng viên mạnh bị chặn ở corr 0.74–0.84 **sau khi** mô phỏng.

#### K11. Ghi manifest + **honesty flags**

`hypothesis_search/engine.py:173-178`:
```python
"honesty": {
    "out_of_sample": "offline generation does NOT prove OOS factor performance",
    "time_holdout": "surrogate validation only, not factor-return OOS",
    "stability_probes": "same-data parameter neighbourhoods, NOT out-of-sample",
    "multiple_testing": "trial count and selection recorded below to control selection bias",
}
```

Khi bạn thử nhiều trial, **phải ghi số trial** — nếu không, mọi "phát hiện" đều mang bias chọn lọc.

#### K12. Version-isolate checkpoint theo reward version

`rl/engine.py:333-361`. Checkpoint từ reward version cũ = stale prior → phải reject, không reuse.

### 3.3 🥉 Có giá trị nhưng cần cẩn trọng

| Kỹ thuật | Repo | Cảnh báo |
|---|---|---|
| PPO token-level RL | `alpha-mining/miners/rl/` | Reward là surrogate, không phải metric thật. Không có số liệu online tương đương. Hiệu quả thực tế **kém** GP. |
| Hierarchical bandit | `miner/gen2/evolution/advanced_bandits.py:184-198` | `_get_available_options` trả list cố định — "contextual" chưa thực sự contextual (comment tự thừa nhận). |
| MCTS/UCT | `alpha-mining/miners/mcts/` | Rollout random + surrogate energy → hiệu quả không bằng GP có typed grammar. |
| TPE | `alpha-mining/miners/tpe/` | Chỉ tìm trong 11 skeleton cố định → search space hẹp. |
| Shadow scorer | `miner/gen2/shadow_scorer/` | Approximate — comment thừa nhận "WQ's actual formula is proprietary". Chỉ dùng để **xếp hạng tương đối**. |
| LLM/Ollama sinh alpha | `miner/gen1/` | Cần prompt-grounding (cheat sheet) + parse output bẩn. Chưa có bằng chứng định lượng. |

---

## Phần 4 — Những "anti-pattern" đã được chứng minh tốn kém

Đây là phần học được nhiều nhất, vì mỗi cái đều đã tốn quota thật:

### A1. Tối ưu thuật toán khi nguồn dữ liệu đã bão hoà

Round-2/3 của `worldquant-alpha-mining`: Sharpe 2.33 / 2.25 / 2.19 bị corr gate chặn ở 0.743 / 0.837 / 0.761. Tốn 49 simulation (22+27) để không có ACTIVE nào.

→ **Trước khi refine, hãy hỏi: nguồn này còn bao nhiêu chỗ trống?**

### A2. Đổi window / weight / neutralization để tạo low-correlation

`wq-alpha-research/SKILL.md:513-531` — hai biến thể cùng signal cluster vẫn corr 0.74–0.84. Low-correlation thật đến từ **data source khác**.

### A3. Để candidate vượt ngưỡng chiếm slot elite

Fitness v1 bug → ứng viên TO 150% thắng elite → thế hệ sau bị kéo theo.

### A4. Coi timeout là alpha tệ

→ mất dữ liệu, nhiễu surrogate, dedup vĩnh viễn candidate tốt.

### A5. Cho miner tự submit

`submit.py:215-231` — join timeout 2s → daemon worker còn fetch PnL → process exit → **âm thầm mất candidate**. Round-5: 2 candidate Sharpe 2.38/1.61 không bao giờ được audit.

→ **Streaming submission là một guarantee của pipeline**: "handed to the submit worker" phải nghĩa là audit thực sự chạy.

### A6. Dùng cumulative PnL để tính correlation

→ mọi alpha trông giống nhau.

### A7. Coi HTTP 201 là submit thành công

→ phải verify `status == ACTIVE`.

### A8. Thiếu bound cho vòng lặp tiến hóa

`gp_tree/evolution.py:306-333` — khi search space cạn, GP có thể quay vòng vô hạn. Fix: attempt bound + ghi `shortfall_reason: "dedup_space_exhausted"`.

---

## Phần 5 — Công thức & ngưỡng để dùng ngay

### 5.1 Fitness v2 (dùng nguyên xi)

\[
R_{v2} = \underbrace{\mathrm{clip}(S,-3,3) + 0.75\,\mathrm{clip}(F,-3,3)}_{\text{quality}}
+ \underbrace{0.3\,[\text{TO}\in[0.01,0.70]] + 0.1\,[\text{TO}\le 0.20] + 0.2\,[\text{margin}>0] - 0.2\,[\text{DD}>0.15]}_{\text{bonuses}}
- \underbrace{0.5\,g_S + 0.5\,g_F + 2.0\,g_{\text{TO}^+} + 20.0\,g_{\text{TO}^-}}_{\text{penalties}}
\]

\(g_S=\max(0,1.25-S)\), \(g_F=\max(0,1.0-F)\), \(g_{\text{TO}^+}=\max(0,\text{TO}-0.70)\), \(g_{\text{TO}^-}=\max(0,0.01-\text{TO})\).

Nguồn: `wq_pipeline/fitness.py:98-132`.

### 5.2 Ngưỡng submit

| Gate | Ngưỡng |
|---|---|
| Sharpe | ≥ 1.25 (target 1.5) |
| Fitness | ≥ 1.0 (target 1.1) |
| Turnover | 1% – 70% (target 1–20%) |
| Drawdown | < 15% |
| Correlation (daily return) với mọi ACTIVE | < 0.7 |
| IS checks | không FAIL |
| Platform status | == ACTIVE (không phải 201) |

### 5.3 Bảng tham số theo loại factor

| Loại | Decay | Neutralization | Truncation | nanHandling | TO kỳ vọng |
|---|---|---|---|---|---|
| Chất lượng cơ bản | 0 | SUBINDUSTRY | 0.08 | ON | 2–8% |
| Kỳ vọng phân tích | 0–4 | INDUSTRY/SUBINDUSTRY | 0.08 | ON | 9–16% |
| Đảo chiều kỹ thuật | 10–30 | INDUSTRY | 0.08 | OFF | 15–35% |
| Hỗn hợp | 4–20 | INDUSTRY/SUBINDUSTRY | 0.08 | ON | 10–20% |
| Cảm xúc | 4–10 | INDUSTRY | 0.05–0.08 | ON | 8–30% |

### 5.4 Template vàng (đã kiểm chứng)

```
-- A: ROE trend (highest pass rate)
group_rank(ts_rank(operating_income / equity, 126), subindustry)
-- B: EPS yield revision
group_rank(ts_rank(est_eps / close, 126), industry)
-- C: FCF yield
group_rank(ts_rank(free_cash_flow_reported_value / equity, 126), industry)
-- D: multi-factor blend (high fitness)
0.5 * group_rank(ts_rank(operating_income / equity, 126), subindustry)
+ 0.5 * group_rank(ts_rank(est_eps / close, 126), industry)
-- E: low-correlation technical + fundamental
0.5 * rank(-(close / open - 1)) + 0.5 * rank(ts_rank(operating_income / equity, 126))
-- F: asset turnover x margin
rank(ts_rank(operating_income / sales * sales / assets, 126))
```

### 5.5 Ma trận quyết định nhanh

```
Mới bắt đầu?
 ├─ Data source nào chưa bão hoù? → ưu tiên source đó (novelty cao)
 │    └─ Có field coverage ≥ floor? → dựng hypothesis card (rationale + template + role)
 │         └─ Explore budget 50% → sinh candidates theo role × window
 ├─ Có candidate fail 1 gate, gap nhỏ? → near-miss tuner, đúng chiều nguyên nhân
 ├─ Có candidate pass metrics? → audit correlation (daily return) với TẤT CẢ ACTIVE
 │    ├─ corr < 0.7 → submit → verify ACTIVE
 │    └─ corr ≥ 0.7 → ghi core vào blocklist → quay về ô "data source chưa bão hoà"
 └─ Cả family bị corr_saturated? → retire family, chuyển sang source khác
```

---

## Phần 6 — Áp dụng vào `Brain-Alpha-API`

### 6.1 Khoảng cách hiện tại (theo git status)

Repo đang sửa: `Functions/constants.py`, `Functions/submit/brain_api.py`, `Functions/submit/dispatcher.py`.

### 6.2 Checklist 12 mục, đánh giá nhanh

| # | Mục | Trạng thái | Hành động |
|---|---|---|---|
| 1 | Correlation trên daily return | cần verify | grep `cum_pnl` / `cumulative` trong code audit |
| 2 | Fail-closed khi metric/PnL thiếu | cần verify | đảm bảo thiếu → block, không phải pass |
| 3 | Core-skeleton dedup (peel wrapper) | chưa thấy | thêm `core_expression()` + `core_skeleton_hash()` |
| 4 | Fitness phạt constraint liên tục | cần verify | đối chiếu `fitness.py:98-132` |
| 5 | Outcome taxonomy (timeout ≠ tệ) | cần verify | tách transient khỏi permanent fail |
| 6 | ACTIVE occupancy pre-screen | chưa thấy | load ACTIVE → occupied core set → bỏ ứng viên trước simulate |
| 7 | Novelty theo data-source | chưa thấy | đọc ACTIVE set → share category → ưu tiên nguồn thấp |
| 8 | Near-miss tuner theo nguyên nhân | chưa thấy | port `marginal.py` logic (đúng chiều gap) |
| 9 | Version-isolate checkpoint | N/A (chưa có RL) | nếu thêm surrogate/RL, ghi score_version |
| 10 | Manifest + honesty flags | cần verify | ghi trial count, budget, selection/rejection reason |
| 11 | Submit flow: verify ACTIVE, không chỉ 201 | cần verify | check `status == ACTIVE` + properties backfill |
| 12 | Drain submit queue khi stop | cần verify | join tới khi queue rỗng (bug 2s timeout) |

### 6.3 Thứ tự đề xuất

1. **Audit pass** (mục 1, 2, 11) — không có cái này thì mọi thứ khác là ảo.
2. **Dedup core skeleton + occupancy pre-screen** (mục 3, 6) — tiết kiệm quota ngay lập tức.
3. **Novelty theo data-source** (mục 7) — định hướng ngân sách về nơi còn chỗ.
4. **Near-miss tuner** (mục 8) — biến candidate 1-gate-fail thành ACTIVE.
5. **Manifest + honesty** (mục 10) — để claim được defend.

Các mục 4–11 (thuật toán tiến hóa/RL) **chưa nên làm** — chưa đủ bằng chứng rằng chúng giúp.

---

## Phần 7 — Danh sách câu hỏi cần trả lời trước khi scale

1. Portfolio ACTIVE hiện tại có share category nào? → xác định nguồn còn trống.
2. Pass rate theo loại data của chính account này là bao nhiêu? (skill nói 40% vs 5.3%, nhưng đó là số của tác giả khác).
3. Có bao nhiêu candidate bị chặn ở correlation gate vs fail metrics? → biết nút thắt là ở đâu.
4. Có bao nhiêu simulation bị timeout/rate-limit? → biết quota thực dùng.
5. Trong 10 quyết định gần nhất, quyết định nào dựa trên **correlation trên cum PnL**? → audit lại.

---

## Phần 8 — Một câu tóm tắt

> Cả 3 repo, dù khác nhau về thuật toán, đều hội tụ về cùng một kết luận:
>
> **Alpha mining hiệu quả = chọn đúng nguồn tín hiệu chưa bão hoà × dùng đúng cấu trúc đã kiểm chứng × đo tương quan trên daily return × fail-closed mọi gate × tinh chỉnh đúng chiều nguyên nhân.**
>
> Thuật toán tiến hóa và RL là **công cụ tăng tốc** trên nền tảng đó — không phải nền tảng.
