# 03 — `wq-alpha-research`: Self-Evolving Skill Playbook

> Repo: `Reference-System/wq-alpha-research/`
> Cấu trúc: `SKILL.md` (playbook 12 mục) + `references/` (field catalog USA TOP3000 delay=1, 4367 field) + `scripts/evolve_skill.py` (cơ chế tự tiến hóa) + `pic/`.
> Đây **không phải** repo code nhiều — nó là **playbook dạng code**, và bản thân cách viết playbook là một kỹ thuật mining.

---

## Phần 0 — Vì sao repo này đáng học

Hai repo kia dùng **thuật toán** để tìm alpha. Repo này dùng **tri thức đã đóng lại** để tìm alpha: template vàng, bảng tham số, nguyên nhân lỗi, số liệu thực nghiệm.

Đây là tầng thứ ba:

```
tầng 1: heuristic trong đầu lập trình viên   → không tái lập, không kiểm chứng
tầng 2: thuật toán tìm kiếm                  → worldquant-alpha-mining, worldquant-miner
tầng 3: tri thức đã kiểm chứng + tự cập nhật → wq-alpha-research  ◄── repo này
```

---

## Phần 1 — Cây quyết định (mục 1)

`SKILL.md:12-27` — quyết định được mã hóa thành cây, không phải văn xuôi:

```
开始
  ├── 拉取所有 alpha 列表 ──→ 只看 ACTIVE；算 **日收益** 相关，>0.7 则修改或放弃
  ├── 设计新因子
  │    ├── 字段已验证？ ──否──→ 查第 2 节（本地字段文件搜索 / 模拟 rank(field)）
  │    └── 是
  │         ├── 基本面 ──→ group_rank + ts_rank, SUBINDUSTRY, decay=0
  │         ├── 分析师 ──→ group_rank + ts_rank, INDUSTRY/SUBINDUSTRY, decay=0–4
  │         ├── 技术 ────→ 高 decay(10–30) 或混合基本面降低换手
  │         └── 情绪 ────→ nanHandling=ON, 小窗口谨慎
  └── 提交后 ──→ 验证 status == ACTIVE，否则检查 SELF_CORRELATION
```

**Điểm hay**: nhánh "字段已验证?" đứng **trước** nhánh thiết kế — vì field không hợp lệ thì mọi thứ sau đó vô nghĩa. Đây là thứ tự kiểm tra đúng (fail-fast từ trên xuống).

---

## Phần 2 — Field catalog offline

`SKILL.md:29-110`.

| Category | Count | Ghi chú |
|---|---|---|
| fundamental | 1652 | báo cáo tài chính, phụ lục |
| analyst | 1324 | kỳ vọng phân tích |
| news | 996 | tin tức, sự kiện lợi nhuận |
| pv | 195 | giá–lượng, ADV, VWAP |
| option | 138 | IV, put/call |
| model | 40 | model factors |
| socialmedia | 22 | sentiment |
| univ1 | 6 | universe |

**Tổng 4367 field, USA TOP3000 delay=1.**

Đây là quyết định thiết kế quan trọng: **bundle field metadata vào repo** thay vì gọi API mỗi lần. Lợi ích:
1. Offline, deterministic, không tốn quota.
2. Reproducible — field set được pin theo commit.
3. Search field bằng grep/JSON thay vì phân trang API.

### 2.3 Xác thực field — 3 tầng

`SKILL.md:82-100`:
> 201 表示字段可用；非 201 通常表示字段不存在或参数不匹配

Tầng 1: grep trong file local. Tầng 2: `simulate rank(field)`. Tầng 3: xác nhận type MATRIX/VECTOR + coverage.

**Bài học**: `SKILL.md:559` — "字段先验证，无效字段秒级报错". Không tốn simulation quota cho field không tồn tại.

### 2.4 Khi nào phải re-fetch

`SKILL.md:101-110` — có điều kiện rõ ràng, tránh fetch thừa.

---

## Phần 3 — Template library (mục 4) — phần giá trị nhất

`SKILL.md:128-149`:

```fastexpr
-- 模板 A：ROE 趋势（通过率最高）
group_rank(ts_rank(operating_income / equity, 126), subindustry)

-- 模板 B：EPS 收益率修正
group_rank(ts_rank(est_eps / close, 126), industry)

-- 模板 C：FCF 收益率
group_rank(ts_rank(free_cash_flow_reported_value / equity, 126), industry)

-- 模板 D：多因子混合（高 Fitness）
0.5 * group_rank(ts_rank(operating_income / equity, 126), subindustry)
+ 0.5 * group_rank(ts_rank(est_eps / close, 126), industry)

-- 模板 E：低相关技术+基本面混合
0.5 * rank(-(close / open - 1)) + 0.5 * rank(ts_rank(operating_income / equity, 126))

-- 模板 F：资产周转 × 利润率
rank(ts_rank(operating_income / sales * sales / assets, 126))
```

### 3.1 Vì sao `group_rank(ts_rank(x, N), group)` là tổ hợp vàng

Phân tích kinh tế học của tổ hợp này:

- `ts_rank(x, 126)` — biến giá trị chéo thời gian thành **percentile trong cửa sổ 126 ngày**. Điều này (a) loại bỏ scale (giá trị tuyệt đối của ROE không quan trọng, vị trí của nó so với chính nó mới quan trọng), (b) **bị chặn ở [0,1]** → không nhiễu tail, (c) làm signal **stationary**.
- `group_rank(..., subindustry)` — xếp hạng **trong từng subindustry**. Với ROE, giá trị ROE của ngành bảo hiểm không so sánh được với ngân hàng. Group rank loại bỏ **sector bias** mà không cần biết ngành nào.
- Lồng nhau: `ts_rank` (thời gian) → `group_rank` (cross-section). Đảo thứ tự sẽ ra khác hẳn.

**Đây là template "vừa đủ phức tạp"**: 2 phép biến, không có điều kiện, không có literal rợp → rất dễ vượt IS check.

### 3.2 Bảng tham số theo loại factor (mục 4.2)

`SKILL.md:151-159`:

| 因子类型 | Decay | Neutralization | Truncation | nanHandling | 预期 TO |
|---|---|---|---|---|---|
| 基本面质量 | 0 | SUBINDUSTRY | 0.08 | ON | 2–8% |
| 分析师预期 | 0–4 | INDUSTRY/SUBINDUSTRY | 0.08 | ON | 9–16% |
| 技术反转 | 10–30 | INDUSTRY | 0.08 | OFF | 15–35% |
| 混合因子 | 4–20 | INDUSTRY/SUBINDUSTRY | 0.08 | ON | 10–20% |
| 情绪 | 4–10 | INDUSTRY | 0.05–0.08 | ON | 8–30% |

**Quy luật cốt lõi** (`SKILL.md:557`): "Decay 是控制换手的主杠杆：基本面 0，技术 10–30".

Lý do: fundamental data **thay đổi chậm** (theo quý) → không cần decay, và decay sẽ làm mất thông tin. Giá–lượng **thay đổi mỗi ngày** → cần decay 10–30 để giảm turnover (mà turnover quá cao giết fitness).

Đây là bài học có thể **suy ra từ cấu trúc dữ liệu**, không chỉ từ thử nghiệm.

---

## Phần 4 — Metrics & IS checks (mục 5)

### 4.1 Công thức (SKILL.md:165-176)

| Metric | Công thức | Target |
|---|---|---|
| Sharpe | 日 IR × √252 | ≥ 1.5 (min 1.25) |
| Fitness | Sharpe × √(\|Returns\| / max(TO, 0.125)) | ≥ 1.1 (min 1.0) |
| Returns | 年化收益 / $10M | ≥ 7% |
| Turnover | 日交易额 / Book Size | 1%–20% |
| Drawdown | peak-to-trough | < 15% |
| Margin | PnL / 总交易额 | cao hơn tốt |

**Lưu ý**: floor 0.125 trong công thức Fitness. `worldquant-alpha-mining` dùng cùng con số này để suy luận "dưới floor 0.125 thì gap do returns chứ không phải turnover" (`marginal.py:149-157`). **Ba repo độc lập cùng dùng một công thức → xác nhận đây là công thức thật.**

### 4.2 Bảng chẩn đoán IS check (mục 5.2)

`SKILL.md:178-188`:

| Check | Ngưỡng | Nguyên nhân | Cách sửa |
|---|---|---|---|
| LOW_SHARPE | ≥ 1.25 | signal yếu | đổi field/window, thêm group_rank |
| LOW_FITNESS | ≥ 1.0 | turnover cao | tăng decay, trộn tín hiệu ổn định |
| LOW_TURNOVER | ≥ 1% | signal quá ổn định | rút ngắn window, đổi field năng động |
| HIGH_TURNOVER | ≤ 70% | turnover bùng nổ | tăng decay, trade_when, trộn |
| CONCENTRATED_WEIGHT | < 10% | tập trung | rank(), giảm truncation, ts_backfill |
| LOW_SUB_UNIVERSE_SHARPE | TOP1000 cũng OK | phụ thuộc cổ vốn hóa nhỏ | dùng fundamental, SUBINDUSTRY |
| SELF_CORRELATION | **日收益** corr < 0.7 | quá giống alpha cũ | đổi signal cluster, thêm filter, đổi universe |
| MATCHES_COMPETITION | thông tin | — | không ảnh hưởng |

**Điểm quan trọng ở SELF_CORRELATION**: "不要只调参数" — đổi window/weight không tạo ra khác biệt thật.

### 4.3 Thống kê lỗi (mục 5.3) — số liệu thực nghiệm

`SKILL.md:189-199`:

| Nguyên nhân | Tỉ lệ | Kết luận |
|---|---|---|
| LOW_SHARPE | 90.7% | chất lượng signal là nút thắt lớn nhất |
| LOW_FITNESS | 66.2% | thường là phiên bản mềm của HIGH_TURNOVER |
| LOW_SUB_UNIVERSE_SHARPE | 51.0% | tránh nghiêng cổ vốn hóa nhỏ / thanh khoản |

**Pass rate theo loại dữ liệu**:
> 基本面 40% > 混合 12.7% > 纯技术 5.3% > 其他 0%

**Đây là số liệu quan trọng nhất của cả 3 repo**: nó định lượng rằng **nguồn dữ liệu quyết định tỉ lệ thành công hơn cả thuật toán**. So sánh:
- `hypothesis_search` (kinh tế học + data source) → IS pass 27.8%
- `gp_tree` (tiến hóa thuần) → 5%
- `template_scan` → 0%

Còn ở đây, chỉ bằng cách chọn **đúng loại data**: 40% vs 5.3%.

---

## Phần 5 — Correlation: toàn bộ triết lý (mục 7.2 + 8.3)

### 5.1 Code tham chiếu

`SKILL.md:257-330`. Hàm cốt lõi:

```287:290:Reference-System/wq-alpha-research/SKILL.md
def daily_returns(cum_pnl):
    """累计 PnL 转日收益；相关性应基于日收益，而非累计曲线。"""
    return [cum_pnl[i+1] - cum_pnl[i] for i in range(len(cum_pnl) - 1)]
```

```313:320:Reference-System/wq-alpha-research/SKILL.md
for alpha in active:
    old_id = alpha.get("id")
    try:
        old_pnl = fetch_pnl(session, old_id)
        old_ret = daily_returns(old_pnl)
        if len(new_ret) == len(old_ret) and len(new_ret) > 20:
            corr = float(np.corrcoef(new_ret, old_ret)[0, 1])
```

### 5.2 Quy tắc quyết định

`SKILL.md:332-339`:

| corr (daily) | Hành động |
|---|---|
| abs(corr) < 0.5 | ✅ có thể submit |
| 0.5 ≤ abs(corr) < 0.7 | ⚠️ cẩn thận, cần tăng Sharpe hoặc đổi signal |
| abs(corr) ≥ 0.7 | ❌ bỏ hoặc tái cấu trúc (trừ khi Sharpe mới ≥ Sharpe cũ × 1.1) |

> ⚠️ **不要用累计 PnL 算相关**。累计曲线自带强趋势，会把不同信号的相关性严重夸大。

### 5.3 Số liệu thực nghiệm về correlation (mục 8.3)

`SKILL.md:513-531`:

- **Trong cùng signal cluster, corr cực cao**:
  - 2 alpha open-close reversal + OI/Equity mix (khác weight) → corr **0.84**
  - 2 alpha analyst EPS → corr **0.74**
  - 2 alpha leverage/quality (`-equity/assets` vs `liabilities/assets`) → corr **0.84**
- **Khác cluster cũng không chắc đã đa dạng**: sentiment alpha (`scl12_buzz`) vs analyst alpha (`est_eps/close`) → corr vẫn **0.59–0.67**
- **Cumulative PnL correlation bị đại lượng cực đại**: hai alpha bất kỳ thường có corr cum PnL **> 0.90** → dễ tưởng mọi alpha đều giống nhau.

**Kết luận**:
- Đổi window / weight / neutralization **không tạo ra low-correlation thật**.
- Low-correlation thật đến từ **data source hoàn toàn khác hoặc logic kinh tế khác** (macro event, option flow, cross-border, alternative data).
- Trong USA TOP3000 cơ bản/pv/analyst pool, "low correlation" thực tế là **0.3–0.6** daily corr — **đừng kỳ vọng 0**.

### 5.4 Vì sao điều này mang tính toán học

Cumulative PnL \(C_t = \sum_{s\le t} r_s\). Với hai chuỗi có cùng mean return \(\mu\) và cùng volatility \(\sigma\):

\[
\text{Corr}(C^{(1)}_t, C^{(2)}_t) \approx \frac{\mu^2 t^2}{\mu^2 t^2 + \sigma^2 t} = \frac{\mu^2 t}{\mu^2 t + \sigma^2} \to 1 \quad (t \to \infty)
\]

→ **Corr cum PnL → 1 theo thời gian bất kể signal khác nhau**. Đây là lý do toán học, không chỉ là heuristic.

**Đối chiếu với repo alpha-mining**: `audit.py:38-45` `daily_returns_by_date()` làm đúng điều này. Ba repo độc lập, cùng kết luận.

---

## Phần 6 — Quy trình submit (mục 7.3-7.5)

### 6.1 Payload chuẩn

`SKILL.md:341-350`:

```python
payload = {
    "type": "REGULAR",
    "settings": {
        "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000",
        "delay": 1, "decay": 0, "neutralization": "SUBINDUSTRY",
        "truncation": 0.08, "pasteurization": "ON", "unitHandling": "VERIFY",
        "nanHandling": "ON", "language": "FASTEXPR", "visualization": False,
    },
    "regular": "group_rank(ts_rank(operating_income/equity, 126), subindustry)",
}
```

**11 key settings** — khớp với `make_settings_fn` của repo alpha-mining.

### 6.2 Poll simulation

```353:361:Reference-System/wq-alpha-research/SKILL.md
resp = session.post("https://api.worldquantbrain.com/simulations", json=payload)
sim_id = resp.headers["Location"].rstrip("/").split("/")[-1]

while True:
    data = session.get(f"https://api.worldquantbrain.com/simulations/{sim_id}").json()
    if data.get("status") == "COMPLETE":
        alpha_id = data["alpha"]
        break
    time.sleep(8)
```

### 6.3 "201 ≠ ACTIVE" (mục 7.5, 10.3)

`SKILL.md:453-466`:
```465:466:Reference-System/wq-alpha-research/SKILL.md
# 如果 status == UNSUBMITTED，查看 checks 中 SELF_CORRELATION 结果
```

`SKILL.md:554`: "201 响应 ≠ 提交成功：提交后必须确认 `status == ACTIVE`".

**Đây là bug im lặng kinh điển** — POST trả 201 = "đã nhận yêu cầu", không phải "đã lên sóng". Repo alpha-mining xử lý bằng `save_submission` + `sync_submit_streams()` chỉ đánh dấu ACTIVE khi **platform xác nhận**.

### 6.4 Rate limit (mục 7.6)

`SKILL.md:447-452` — xử lý 429 với backoff.

---

## Phần 7 — Checklist trước khi submit (mục 9)

`SKILL.md:532-548`:

```
- [ ] 已获取 **所有** alpha 列表（含 ACTIVE / UNSUBMITTED），不只是本次模拟
- [ ] 新因子与已有 ACTIVE alpha **日收益** 相关性 < 0.7（或新 Sharpe ≥ 旧 Sharpe × 1.1）
- [ ] 相关性基于 **日收益** 计算，不是累计 PnL
- [ ] 字段已验证
- [ ] 模拟无报错
- [ ] Sharpe ≥ 1.3（理想 ≥ 1.5）
- [ ] Fitness ≥ 1.1
- [ ] Turnover 1%–20%（可放宽至 ≤ 35%）
- [ ] Drawdown < 15%
- [ ] 所有 IS 检查 PASS
- [ ] 多空数量合理
- [ ] 提交后 **再次确认 status == ACTIVE**，201 不代表上线
```

**Điểm hay**: dòng đầu tiên — "lấy **tất cả** alpha (kể cả UNSUBMITTED), không chỉ lần simulate này". Vì UNSUBMITTED có thể trở thành ACTIVE sau, và cũng là "ẩn số" cạnh tranh.

---

## Phần 8 — Self-Evolution Mechanism (mục 11)

### 8.1 Vòng lặp

`SKILL.md:564-600`:

1. Trigger: submit alpha / batch backtest / query thấy status đổi / phát hiện field失效 mới
2. Chạy `scripts/evolve_skill.py` (preview) → `scripts/evolve_skill.py --apply`
3. Script:
   - Pull `/users/self/alphas` (phân trang)
   - So với `alpha_db.json` → tìm alpha **mới** hoặc **đổi status/metrics**
   - Với alpha mới: fetch `recordsets/pnl` → tính daily-return corr với ACTIVE hiện có
   - Sinh entry tự động (đánh giá metrics + đánh giá correlation + tóm tắt expression)
4. `--apply`: append vào §12, lưu `alpha_db.json`

### 8.2 Preview mode là bắt buộc

`SKILL.md:585-587`:
> **不带 `--apply` 的预览模式不会修改 `alpha_db.json` 和 `SKILL.md`**，你可以先审查再提交。

Đây là **human-in-the-loop** cho việc tự sửa tri thức. Quan trọng: LLM tự viết playbook mà không review sẽ tích tụ thông tin sai.

### 8.3 AI phải tự lọc kinh nghiệm (mục 11.3)

`SKILL.md:604-610`:
- **Giữ**: case high-Fitness low-turnover, signal cluster low-correlation mới, failure mode bất ngờ
- **Rút gọn**: nhiều entry cùng cluster → gộp thành một quy luật
- **Cập nhật template/threshold**: nếu field/template hỏng nhiều lần → sửa §4, §5, §6

**Nguyên tắc**: **không ghi mọi thứ**. `alpha_db.json` giữ data thô; `SKILL.md` giữ **luật tổng quát hóa**.

### 8.4 Bảo mật dữ liệu (mục 11.4 + 12)

`SKILL.md:612-620`:
- `alpha_db.json` chứa alpha id, PnL, submit status → **gitignore**, không commit
- `SKILL.md` §12 chỉ giữ kinh nghiệm **đã khử định danh**

**Pattern tốt**: raw data ở local (gitignore), knowledge đã khử định danh commit vào repo. Đúng nguyên tắc "reproducible cho người khác, private cho mình".

---

## Phần 9 — 10 nguyên tắc cốt lõi (mục 10)

`SKILL.md:550-560`:

1. **先生成因子前先拉取所有 ACTIVE alpha 的 PnL**，避免高相关重复。
2. **相关性必须算日收益**，累计 PnL 相关会把所有因子看成同一个。
3. **201 响应 ≠ 提交成功**：提交后必须确认 `status == ACTIVE`。
4. **基本面 > 混合 > 技术**：`operating_income/equity`、`est_eps/close`、`free_cash_flow_reported_value/equity` 是最稳起点。
5. **group_rank + ts_rank 是黄金组合**。
6. **SUBINDUSTRY 中性化通过率最高**。
7. **Decay 是控制换手的主杠杆**：基本面 0，技术 10–30。
8. **50/50 正交混合能降低换手，但未必能降低相关**；相关靠信号来源，不靠权重。
9. **字段先验证**，无效字段秒级报错。
10. **USA TOP3000 里真正的低相关很难做**；同一数据池的 "不同" 表达式往往高度相关。

**Nguyên tắc #4 và #8 là hai kết luận đắt giá nhất**, và chúng **trùng khớp với dữ liệu của repo alpha-mining**:
- #4 ↔ `hypothesis_search` vượt trội vì dùng family fundamental/analyst.
- #8 ↔ `source_novelty` đo theo data-source category; `blend_low_corr` family được thiết kế để đánh "2 nguồn thật khác nhau" (option PCR × fundamental quality), không phải "2 biến thể cùng nguồn".

---

## Phần 10 — Bài học cho project `Brain-Alpha-API`

1. **Đóng gói field catalog offline** — deterministic, không tốn quota, pin theo commit.
2. **Viết "playbook" dạng markdown có cấu trúc** (decision tree + template + tham số + chẩn đoán) như một tài sản nghiên cứu — dễ review, dễ version.
3. **Bắt buộc preview mode** cho mọi thay đổi tự động vào tri thức.
4. **Tách raw data (gitignore) khỏi knowledge (commit)**.
5. **Đo pass rate theo loại data** để biết nên đầu tư nguồn nào.
6. **Bảng "nguyên nhân → cách sửa"** cho từng IS check — rẻ hơn nhiều so với debug từ đầu mỗi lần.
