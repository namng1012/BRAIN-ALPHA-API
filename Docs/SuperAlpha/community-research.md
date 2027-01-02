# SuperAlpha — nghiên cứu cộng đồng và leaked platform

Mục lục: [README.md](README.md) · [concepts.md](concepts.md) · [selection-syntax.md](selection-syntax.md) · [combo-recipes.md](combo-recipes.md) · [operators.md](operators.md) · [api-endpoints.md](api-endpoints.md) · [workflow.md](workflow.md) · [open-questions.md](open-questions.md)

Tài liệu này tổng hợp **những gì cộng đồng BRAIN leak/đăng công khai** ngoài `Docs/WorldQuant_BRAIN_SuperAlpha_Reference.md`, lấy ngày 2027-01-01. Phạm vi: Reddit, X/Twitter, LinkedIn, GitHub, blog, Scribd mirror. Mọi con số đều ghi **nguồn + ngày + cỡ mẫu nếu có**; không có cỡ mẫu thì ghi rõ là ghi chú không có mẫu. **Chưa có mục nào được đo trên tài khoản của dự án này** — xem bảng độ tin cậy trong [README.md](README.md) §0.

> **Bẫy thuật ngữ:** trên Reddit, "super alpha" thường chỉ *bậc hiệu năng* của một alpha đơn (trên "excellent"/"spectacular"), **không phải** `type="SUPER"` với `selection` + `combo`. Chỉ các nguồn nhắc đến `selection`/`combo`/`generate_stats`/`prod_correlation` mới nói về SuperAlpha nền tảng.

## 1. Bức tranh theo nền tảng

| Nền tảng | Kết quả tìm được | Giá trị cho SuperAlpha Expression |
|---|---|---|
| **GitHub** | Nguồn thực có giá trị nhất: `mt-monster/wqb`, `residual-lab/alpha-harness`, `JoshuaAnthony6/world-quant-brain-mcp`, `SwufeFox/WorldQuantUser`, `yiyang-xu/worldquant_alpha_creation_engine`, `Crotes/wqbkit`, `Pang-Ke/wqb-agent-tools`, `lavender1203/world-quant-brain-mcp`, `sheldum03/WorldQuant-master` | Expression templates chạy thật, payload, settings, check names, failure modes |
| **Scribd** | `Selec` và `combo` (uploader `dinhwquant23.4.12`, 2026) — mirror của BRAIN Learn docs | Xác nhận lại cấu trúc Selection/Combo; **không** thêm được field/operator mới |
| **LinkedIn** | Yuvansh Sharma (SAC'24 global #1), Yufan Zhao (SAC Month 1 #2), Karthik Gowda, Himanshu Yadav, Pitchayut Ariyachansil (128 submitted, v8 GA cho US d1) | Xác nhận SAC là cuộc thi chính thức; Unlock SuperAlpha sau mốc ~100 alpha; chiến lược GA thay brute force |
| **Medium** | Jerry Jing-Ze Chen, *Jerry's Quiet Notes* (2026-03-19): CSAP/CAP, xếp Global #1 trong 6 cửa sổ rolling 1 tháng; cảnh báo alpha ổn định đơn lẻ có thể thành crowded/unstable khi ghép | Định hướng research, không có expression |
| **Reddit** | `r/quant`, `r/quantfinance`, `r/quantindia` (2025–2026): thảo luận mô hình PM vs researcher, fitness `Sharpe × sqrt(|annual return| / max(turnover, 0.125))`, self/prod < 0.7, sub-universe check | Giải thích *tại sao* cần marginal contribution thay vì Sharpe đơn; **không** có thread leaks expression SuperAlpha |
| **X/Twitter** | Không tìm thấy post kỹ thuật về `selection`/`combo`; chỉ có bài đăng thành tích SAC (`@Alpha_OW24` 1811041801110712757, `@WorldsQuant`) và activity log (`@bhushan4work`) | Không có bằng chứng kỹ thuật mới từ X |
| **Discord / blog** | `discord.gg/K8X5xu2e` (từ `zhutoutoutousan/worldquant-miner`, 2025-03-31), `algocracked.com/blog/brain-alpha` (2026-12-12) | Nội dung bị khoá / không SuperAlpha-specific |

## 2. Selection — công thức cộng đồng dùng thật

### 2.1 Template gate + score phổ biến nhất `[COMMUNITY VERIFIED — 2 repo độc lập]`

Từ `mt-monster/wqb/tools/super_build.py:45-50` (cập nhật 2026-11-20) và được trích lại trong SKILL.md của chính repo đó:

```c
(1 + 0 * (prod_correlation > 0)) * (0.7 - prod_correlation) *
(self_correlation < 0.55) * (turnover > 0.01) * (turnover < 0.5)
```

Ba chi tiết không có trong reference gốc:

1. **`(1 + 0 * (prod_correlation > 0))` là no-op bắt buộc cho USA** — `JoshuaAnthony6/world-quant-brain-mcp/main.py:90-101` có validator `SimulationData.validate_super_selection_rules`: nếu `region == "USA"` và `selection` không khớp regex `\(\s*prod_correlation\s*>\s*0(?:\.0+)?\s*\)` thì raise lỗi. `mt-monster/wqb` ghi nhận phát hiện này từ phép đo USA 2026-08, **chưa xác nhận** platform có hard-require ở mọi region hay chỉ USA. Viết dạng no-op vì nhân trực tiếp `(prod_correlation > 0)` sẽ **loại sạch về 0** component có `prod_correlation ≈ 0` (tức novel nhất).
2. **Logic AND dùng `*`, OR dùng `||`** (`mt-monster/wqb` ghi `&`/`and` bị từ chối trên tài khoản của họ). Điều này **xung đột** với `ex_sa_007.py` dùng `(own)&&(...)` — xem §6.
3. **Điểm Selection ≠ trọng số Combo** được hai repo độc lập xác nhận: `mt-monster/wqb` mô tả selection "lọc component + gán điểm" nhưng component do `selection` chọn lúc runtime, **không** truyền theo danh sách ID; `residual-lab/alpha-harness/labs/super_alpha.py` mô tả selection là *ranking* lấy top `selectionLimit`, còn combo mới là *daily weights*.

### 2.2 Nhắm component theo tên `[SINGLE SOURCE]`

`JoshuaAnthony6/world-quant-brain-mcp/ex_sa_007.py` gán 5 nhóm tên tạm (`group_<timestamp>_0..4`) cho các ACTIVE REGULAR rồi dùng:

```c
(own)&&(name == 'group_20260701000000_0' || name == 'group_20260701000000_1' || ...)
```

Kỹ thuật này **tạo pool có kiểm soát** để chạy quét Combo mà không phụ thuộc thứ tự xếp hạng tự nhiên. `own` là token chưa có trong whitelist reference — **probe trước**, không sinh tự động.

### 2.3 Năm economic ranking của `alpha-harness` `[SINGLE SOURCE — code công khai, tự check được]`

`residual-lab/alpha-harness/backend/src/alpha_harness/labs/super_alpha.py` (DeepWiki 2026-11-24, PR #116 2026-10-20) dùng `cap = SUPER_ALPHA_OPERATOR_LIMIT // max(limit, 10)` = `8000 / selectionLimit`, rồi 5 selection:

```c
(cap) * (self_correlation < 0.7) * (1 - prod_correlation)          // Least correlated
(cap) * (turnover >= 0.02) * (turnover < 0.35) * (1 - self_correlation)  // Tradeable turnover
(cap) * (long_count + short_count) / sqrt(universe_size(universe))  // Broad books
(cap) * (turnover < 0.25) / (turnover + 0.05)                       // Slow core
(cap) * (1 + datacategory_count) * (1 - prod_correlation)           // Many sources
```

`cap` là `(operator_count <= cap)`; gate fail → score 0 → `POSITIVE` loại. Đây là nguồn **xác nhận trực tiếp** `operator_count` là Selection property và cap 8,000 tính trên tổng component (không phải mỗi component).

**Lưu ý kỹ thuật:** `(0.7 - prod_correlation)` và `(1 - prod_correlation)` khác nhau ở dấu cho `prod_correlation > 0.7`: công thức thứ nhất bị điểm âm loại khỏi POSITIVE, công thức thứ hai chỉ giảm điểm. Cả hai đều là *score*, không phải xác suất hay % weight.

### 2.4 Tinh chỉnh gate thực tế `[SINGLE SOURCE — ghi chú vận hành, không có cỡ mẫu]`

| Tình huống | Điều chỉnh của `mt-monster/wqb` |
|---|---|
| Pool đúng 10 component, gate lọc thêm làm < 10 | Nới `self_gate` 0.55 → 0.65 → 0.70 → 0.85; lỗi trả về `At least 10 component alphas are required for Super Alpha.` tại `location.property: combo` |
| Pool có component `turnover` tới 0.5495 | `--turnover-max` 0.5 → 0.6 |
| Pool có component `prod > 0.7` bị `POSITIVE` loại sạch | `--prod-ceiling` 0.7 → 1.0 (để  component vượt ngưỡng vẫn tham gia với điểm thấp) |
| `POSITIVE` loại quá nhiều điểm 0 | Đổi `selectionHandling` sang `NON_NAN` + tự output `nan` khi fail gate (ghi nhận 2026-11-28) |

## 3. Combo — thư viện expression cộng đồng

### 3.1 Bốn combo chuẩn của `alpha-harness` `[SINGLE SOURCE]`

```c
// Equal weight
1

// Rolling Sharpe (tên cũ Rolling IR; PR #116 thay vì ts_ir vì tài khoản không có ts_ir)
stats = generate_stats(alpha);
max(ts_mean(stats.returns, 250) / (ts_std_dev(stats.returns, 250) + 0.0001), 0)

// Least crowded
stats = generate_stats(alpha);
innerCorr = self_corr(stats.returns, 500);
ic = if_else(innerCorr == 1.0, nan, innerCorr);
max(1 - reduce_max(ic), 0.05)

// Inverse volatility
stats = generate_stats(alpha);
1 / (ts_std_dev(stats.returns, 120) + 0.0001)
```

PR #116 ghi nhận **20/80 simulation mất do `Attempted to use inaccessible or unknown operator "ts_ir"`** trên tài khoản không có `ts_ir` (kiểm tra bằng `/operators` scope `COMBO`); fix dùng `ts_mean`/`ts_std_dev` và `+ 0.0001` guard, chạy lại 20/20 thành công. Đây là bằng chứng trực tiếp rằng **scop `COMBO` của từng account có thể khác nhau** — phải lấy `GET /operators` trước khi sinh.

### 3.2 Combo "1 - maxCorr" + power lever của `mt-monster/wqb` `[SINGLE SOURCE]`

```c
stats = generate_stats(alpha);
innerCorr = self_corr(stats.returns, 500);
ic = if_else(innerCorr == 1.0, nan, innerCorr);
maxCorr = reduce_max(ic);
w = 1 - maxCorr;
w            // hoặc w*w*w (power 3), w*w*w*w*w (power 5)
```

Ghi chú vận hành (không nêu cỡ mẫu, metric lấy theo comment trong code): IND `SELF` 0.7581 → 0.7539 (power 3) → 0.7508 (power 5). Window `500` được thừa kế, **chưa so sánh với 504** (đăng ký `SP-08` trong repo). Nhận định quan trọng: **combo chỉ ép được SELF, không ép được PROD** — PROD do chính pool component quyết định.

### 3.3 Hai mươi combo của `ex_sa_007.py` `[SINGLE SOURCE]`

Bộ quét đầy đủ nhất công khai được tìm thấy, gồm 4 nhóm:

| Nhóm | Ví dụ expression |
|---|---|
| Baseline / built-in | `1`; `combo_a(alpha)`; `combo_a(alpha, nlength=250, mode='algo1')`; `combo_a(alpha, nlength=255, mode="algo1")`; `combo_a(normalize(alpha), nlength=250, mode="algo1")` |
| Rolling IR trên `pnl` / `returns`, window 20 / 40 / 250 | `stats = generate_stats(alpha); a = stats.returns; ts_mean(a, 250)/ts_std_dev(a, 250)` |
| Correlation penalty | `stats = generate_stats(alpha); innerCorr = self_corr(stats.returns, 500); ic = if_else(innerCorr == 1.0, nan, innerCorr); maxCorr = reduce_max(ic); 1 - maxCorr` (có bản window 250); `ic = self_corr(stats.returns, 60); inneric = if_else(ic==1, nan, ic); ts_rank(-reduce_min(inneric),500)` |
| Inverse vol / blend / momentum / crowding proxy | `1/ts_std_dev(stat.returns,252)`; `scale(1/ts_std_dev(...)) + scale(combo_a(alpha, nlength=250, mode='algo1'))`; `scale(w1)+scale(w2)+scale(w3)` với 3 mode; `ts_sum(stats.returns,252)/ts_std_dev(stats.returns,252)`; `mom_rank = ts_rank(ts_sum(stats.returns,60),500)` → long/flat/short; `ts_rank(-(std/ts_delay(std,60)),500)`; `ts_rank(-(ts_mean(stats.trade_value,60)/ts_delay(ts_mean(stats.trade_value,60),60)),500)` |

Đã comment-out trong file: `ts_ir(stats.pnl, 20|250)`, `ts_ir(stats.returns, 250)`, `ts_ir(stats.turnover, 3|20|250)` — cho thấy tác giả cũng thử IR rồi bỏ.

**Hai điểm cần probe:** `combo_a` được gọi cả với `alpha` lẫn `normalize(alpha)`; `scale(...)` trong Combo được dùng để cộng các weight đã chuẩn hoá. Cả hai nằm trong §7 reference nhưng chưa có chữ ký chính thức verified trên account dự án.

## 4. Settings, eligibility và lỗi vận hành

| Fact | Nguồn | Ghi chú |
|---|---|---|
| `selectionLimit` ∈ `[10, 1000]` | `SwufeFox/WorldQuantUser/research_app/superalpha.py:33-34` | validate client; không phải chứng cứ platform schema |
| `selectionHandling` ∈ `POSITIVE`, `NON_ZERO`, `NON_NAN` | cùng file `:30`; `mt-monster/wqb` CLI `:460-462` | khớp bảng Handling trong [selection-syntax.md](selection-syntax.md) §1.1 |
| `componentActivation` ∈ `IS`, `OS`; mặc định `IS` | cùng file `:31, :49`; `JoshuaAnthony6/main.py:77` | `OS` được `mt-monster/wqb` gọi là "khuyến nghị chống overfit của platform" (2026-11-28) |
| ≥ 10 ACTIVE REGULAR **cùng region** | `mt-monster/wqb` SKILL.md; `ex_sa_007.py` lọc `status='ACTIVE', type='REGULAR'` | **IS/UNSUBMITTED không tính** vào eligibility |
| `201 Created ≠ SA hợp lệ` | `mt-monster/wqb` SKILL.md | lỗi hiện bất đồng bộ ở `GET /simulations/{id}` → `status: ERROR`, message `At least 10 component alphas are required for Super Alpha.`, `location.property: combo` |
| `maxTrade: ON` giới hạn turnover ngày | `mt-monster/wqb/tools/super_build.py:465-467` (2026-11-15) | dùng để hạ TO / nâng Fitness; `ex_sa_007.py` bật `ON` cho mọi region + ASI |
| `decay=5`, `truncation=0.08|0.05` | `mt-monster/wqb` (`decay 5`, `trunc 0.08`); `alpha-harness` (`DECAYS=(4,10)`, `TRUNCATION=0.05`) | `alpha-harness`: decay 4/10 nhằm đưa turnover vào dải 2%–40% |
| Neutralization **không dùng chung được giữa các region** | `mt-monster/wqb` | USA/GLB = `SUBINDUSTRY`, KOR/IND = `STATISTICAL` (ghi nhận của họ, không có cỡ mẫu); `ex_sa_007.py` có bảng `neut_opt` riêng 11 region |
| SUPER chạy chậm, BRAIN chỉ ~3 slot đồng thời; luôn chạy `FULL_MODE` | `alpha-harness/labs/super_alpha.py` docstring, `api/super_lab.py:73-88` | Quick mode không chạy correlation checks → không submit được |
| `GET /simulations/super-selection` | `yiyang-xu/ace_lib.py::run_selection`, `JoshuaAnthony6/main.py:2225`, `wilkessidney/ai-worker-suite` | **Cảnh báo:** `mt-monster/wqb` nhấn mạnh `run_selection` là *instrument filtering*, **không phải** Selection expression của SUPER. Ba repo gọi tên endpoint này cho mục đích khác nhau → phải probe |
| `selection_description` + `combo_description` mỗi cái ≥ 100 tiếng Anh | `mt-monster/wqb` SKILL.md & `super_build.py:193-235` | PATCH dùng đúng hai khoá này; **không** gửi `descriptions` (khoá đó thêm `regular` vào body → SUPER bị HTTP 400) |

## 5. Gate submission và vận hành sau simulation `[SINGLE SOURCE — mt-monster/wqb, 2026-09…11]`

| Check / quy tắc | Chi tiết |
|---|---|
| `LOW_TURNOVER` | SUPER có **sàn 0.02** (khác REGULAR); trần mục tiêu 40% |
| `SELF_CORRELATION` / `PROD_CORRELATION` | Cả hai < 0.7; **thời điểm check là lúc submit (real-time)** |
| Platform PASS nhưng value > 0.7 | Ghi nhận GLB 0.8094 và KOR 0.8571 vẫn `PASS` → repo áp rule riêng `prod < 0.7` (fail-closed, đã gỡ bỏ `--allow-prod-above-07` ngày 2026-10-18). Không tự suy ranh giới PASS/FAIL từ value; luôn đọc `result` |
| `SUPER_SUBMISSION` | Quota **1 SUPER / ET calendar day** (REGULAR 4 + SUPER 1, reset 00:00 ET) |
| `NON_SELF_SUPER_ALPHA` | Chặn SA "tự reself" cùng chiến lược |
| `LOW_SUB_UNIVERSE_SHARPE`, `LOW_ROBUST_UNIVERSE_SHARPE` | Cái sau **riêng IND** |
| Prod endpoint | `GET /alphas/{id}/correlations/prod` luôn 200; **empty body = platform còn đang tính** (SA chưa submit có thể > 30 phút); **account-level single in-flight slot** → polling đồng thời tự chặn nhau; cần cross-process lock + backoff theo `retry_after` |
| Local SELF probe | Structural blind spot với twin mới submit: ghi nhận `selfcorr-quick` local 0.229 vs platform 0.8392 → chỉ dùng làm cận dưới, phải  liệt kê SA hiện hữu theo `(neutralization, decay)` và lệch cấu hình |
| Thứ tự submit | `sa_probe` GO → simulation `status` không FAIL → probe SELF+PROD →  prod đo thực < 0.7 → xác nhận người dùng → POST → poll `status == ACTIVE` (2–3 phút). `GET /alphas/{id}/submit` **không được dùng  để cho phép submit** (REGULAR 404; SUPER từng 200 nhưng SELF/PROD còn PENDING) |
| Grading báo cáo (2026-11-18) | `REDLINE` (prod ≥ 0.70 hoặc checks FAIL) > `ADMIT` (S ≥ 5 ∧ F ≥ 5 ∧ prod ≤ 0.65) > `REPORT` (prod ≤ 0.68 ∧ S ≥ 0.95·maxS ∧ F ≥ 0.95·maxF) > `NO_EDGE`; baseline là hai giá trị độc lập maxS, maxF |

> Các con số trên là **measurement của tài khoản cộng đồng**,  có ngày nhưng không có cỡ mẫu trừ khi ghi rõ; dùng làm prior cho probe, **không** coi là contract của tài khoản dự án.

## 6. Mâu thuẫn giữa các nguồn (phải probe, không chọn ngầm)

| Điểm | Nguồn A | Nguồn B | Hành động |
|---|---|---|---|
| Toán tử AND trong Selection | `mt-monster/wqb`: `&`/`and` bị từ chối, dùng `*`; `||` cho OR | `ex_sa_007.py`: `(own)&&(name == ...)` | Probe `&&` vs `*` trên tài khoản thật trước khi fix grammar |
| `prod_correlation` trong Combo | `mt-monster/wqb`: dùng gây `unknown variable` | — | Giữ trong whitelist **Selection-only** |
| `ts_ir` trong Combo | Reference §7/§9 có | `alpha-harness` PR #116: không có trên một số account | Lấy `GET /operators` scope `COMBO` mỗi account; fallback `ts_mean/ts_std_dev` |
| `selectionLimit` có phải lever mở rộng pool? | `mt-monster/wqb`: không — USA 1000 và 50 cho kết quả **từng bit giống nhau**; muốn  đổi độ rộng pool phải đổi gate | `alpha-harness` dùng `selection_limit=40` và `cap=8000/limit` | Mặc định dùng gate làm lever; vẫn probe mối quan hệ `selectionLimit` ↔ operator cap |
| `componentActivation` mặc định | `IS` (`JoshuaAnthony6`, `SwufeFox`) | `OS` được khuyến nghị chống overfit (`mt-monster/wqb`, 2026-11-28) | Chạy cả hai như một trục thử nghiệm, không hardcode |
| `run_selection` / `/simulations/super-selection` | 3 repo dùng để đếm/kiểm tra selection | `mt-monster/wqb`: đó là instrument filtering, **không liên quan** SA selection | Không dùng endpoint này làm validator cho SA selection expression |

## 7. Hệ quả cho SuperAlpha Expression Builder `[RESEARCH / PROBE]`

Các quy tắc dưới đây là **input thiết kế rút ra từ cộng đồng**, chưa verify trên tài khoản dự án:

1. **Selection builder** sinh dạng `score_expr = (gate_1 * gate_2 * ...) * base_score`, với `base_score` là một trong: `(prod_ceiling - prod_correlation)`, `(1 - prod_correlation)`, `1`, `(long_count + short_count)/sqrt(universe_size(universe))`, `(1 + datacategory_count)`. Mọi gate fail trả `0` (POSITIVE) hoặc `nan` (NON_NAN). USA thêm no-op `(1 + 0 * (prod_correlation > 0))`.
2. **Budget guard**: sinh `(operator_count <= 8000 // selectionLimit)` vào Selection; kiểm tra tổng operator của pool trước khi gửi.
3. **Combo builder** bắt đầu với `1` (C00), sau đó 4 family có bằng chứng cộng đồng: `1 - maxCorr` (có power 1/3/5), Rolling Sharpe `max(ts_mean(s.returns,W)/(ts_std_dev(s.returns,W)+eps),0)`, inverse vol `1/(ts_std_dev(s.returns,120)+eps)`, và `combo_a(alpha, nlength=250, mode='algo1')` + `scale()` blend. **Mọi `eps`, `W`, `power` là knob có nguồn cộng đồng, không phải hằng số nền tảng.**
4. **Validator** phải chặn trước khi gửi: `selection`/`combo` non-empty, `selectionLimit ∈ [10,1000]`, `selectionHandling ∈ {POSITIVE, NON_ZERO, NON_NAN}`, `componentActivation ∈ {IS, OS}`, `prod_correlation` không xuất hiện trong `combo`, mọi operator nằm trong `GET /operators` của đúng account, `selection_description`/`combo_description` ≥ 100 tiếng Anh (không gửi `descriptions`).
5. **Probe runner** không tin HTTP 201: poll `GET /simulations/{id}`, xử lý `status: ERROR` + `At least 10 component alphas`; khi submit thì tuân thủ prod gate fail-closed và account-level single correlation slot.

## 8. Nguồn

| ID | Nguồn | Ngày / mốc | Loại |
|---|---|---|---|
| C1 | [`mt-monster/wqb` SKILL.md (SkillsMP mirror)](https://skillsmp.com/creators/mt-monster/wqb/claude-skills-wq-brain-superalpha) | verified 2026-11-20 | Leaked workflow + templates + check names |
| C2 | [`mt-monster/wqb/tools/super_build.py`](https://github.com/mt-monster/wqb/blob/main/tools/super_build.py) | 2026-09…11 | Executable templates, prod gate, descriptions |
| C3 | [`residual-lab/alpha-harness/labs/super_alpha.py`](https://github.com/residual-lab/alpha-harness/blob/main/backend/src/alpha_harness/labs/super_alpha.py) + [DeepWiki 3.6](https://deepwiki.com/residual-lab/alpha-harness/3.6-evolution-(ga)-and-super-alpha-labs) | 2026-11-24 | 5 selections, 4 combos, 8000 cap |
| C4 | [PR #116 — replace Rolling IR with Rolling Sharpe](https://github.com/residual-lab/alpha-harness/pull/116) | 2026-10-20 / merged 2026-11-13 | `ts_ir` unavailable, 20/80 failure evidence |
| C5 | [`JoshuaAnthony6/world-quant-brain-mcp/ex_sa_007.py`](https://github.com/JoshuaAnthony6/world-quant-brain-mcp/blob/main/ex_sa_007.py) | 2026 | 20 combo expressions, group-name selection |
| C6 | [`JoshuaAnthony6/world-quant-brain-mcp/main.py`](https://github.com/JoshuaAnthony6/world-quant-brain-mcp/blob/main/main.py) | 2026 | USA `(prod_correlation > 0)` validator, `componentActivation` |
| C7 | [`SwufeFox/WorldQuantUser/research_app/superalpha.py`](https://github.com/SwufeFox/WorldQuantUser/blob/main/research_app/superalpha.py) | 2026 | `selectionLimit [10,1000]`, handling enum, payload |
| C8 | [`yiyang-xu/worldquant_alpha_creation_engine/ace_lib.py`](https://github.com/yiyang-xu/worldquant_alpha_creation_engine/blob/main/ace_lib.py) | 2026 | `generate_alpha(SUPER)`, `/simulations/super-selection` |
| C9 | [Yuvansh Sharma — SAC'24 Global #1](https://www.linkedin.com/posts/yuvansh-sharma-a70929253_quantitativefinance-superalpha-worldquant-activity-7174334205626109953-raQP) · [Yufan Zhao — SAC Month 1 #2](https://www.linkedin.com/posts/worldquant_worldquant-brain-consultant-profile-activity-7217165793531195393-fmyJ) · [Pitchayut Ariyachansil — GA v8](https://www.linkedin.com/posts/pitchayut-ariyachansil_quantitativefinance-quantitativeresearch-activity-7487165831529787393-f_ya) | 2024–2026 | Community practice |
| C10 | [Jerry Jing-Ze Chen — Jerry's Quiet Notes](https://medium.com/@JryChen/jerrys-quiet-notes-a66174eac015) | 2026-03-19 | CSAP/CAP, combining instability |
| C11 | [r/quant — WorldQuant BRAIN](https://www.reddit.com/r/quant/comments/1v6n30n/worldquant_brain/) · [r/quant — How exactly does worldquant work?](https://www.reddit.com/r/quant/comments/1pui91s/how_exactly_does_worldquant_work/) · [r/quantfinance — Spectacular Alpha](https://www.reddit.com/r/quantfinance/comments/1sxunwo/worldquant_brain_spectacular_alpha/) | 2025–2026 | Terminology, fitness formula, marginal contribution |
| C12 | [Scribd `Selec`](https://www.scribd.com/document/1072424514/Selec) · [Scribd `combo`](https://www.scribd.com/document/1072424837/combo) · [`sheldum03/WorldQuant-master` operators](https://github.com/sheldum03/WorldQuant-master/blob/main/docs/Operators/BRAIN_Operators_%E5%AE%8C%E6%95%B4%E6%96%87%E6%A1%A3.md) | 2026 | BRAIN Learn mirrors |
