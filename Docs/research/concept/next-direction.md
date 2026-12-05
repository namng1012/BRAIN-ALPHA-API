# Hướng đi tiếp: 2 đề xuất — Draw theo novelty, và Tiến hóa (feedback loop)

> **Ngày: 2026-11-25. Tài liệu đề xuất — chưa có code nào được viết theo nó.**
>
> Mọi số đo đều lấy từ **API platform thật** (read-only) hoặc từ **cache catalog trên đĩa**. Tuyệt đối **không** dùng `results/*.csv` làm nguồn số liệu — lý do ở §1.
>
> Mọi mô tả code đều **trích dẫn đường dẫn + số dòng** đã đọc trong lúc viết. Khi code thay đổi, citation sẽ sai — phải sửa cả hai.

---

## 0. Tóm tắt (đọc phần này thôi nếu chỉ cần quyết định)

| | Đề xuất 1 — Draw theo novelty | Đề xuất 2 — Tiến hóa (feedback loop) |
|---|---|---|
| **Sửa cái gì** | Cách **bốc field** | Cách **dùng kết quả đo** |
| **Vì sao** | Bốc như mù → 75% thời gian rơi vào category người khác đã khai thác | Đo xong **quên luôn** → không tiến bộ |
| **Chi phí** | Rẻ: ~1 ngày code | Đắt: cần ledger + schema mới |
| **Rủi ro** | Thấp | Trung bình (đổi schema `results/`) |
| **Đo được bằng** | share ACTIVE của category novelty-cao phải **tăng** | pass rate giữa các run, so trên cùng scope |
| **Làm trước hay sau** | **Trước** | Sau |

Cả hai đều giải **cùng một bài toán**: nguồn dữ liệu BRAIN bão hoà dần. Alpha mới không đến từ "bốc may mắn" mà từ **chọn đúng chỗ chưa ai đào**.

### 0.1 Pipeline hiện tại — 10 bước, và chỗ 2 đề xuất cắm vào

Các bước lấy từ `Functions/pipeline/pipeline.py:131-305` (`RunPipeline.run`) — đây là thứ tự **thật** của một run, không phải sơ đồ lý thuyết. Bước lấy từ `main.py` đã đổi tên sẽ ghi trong ngoặc.

```mermaid
flowchart TD
    subgraph P1["1 · Đăng nhập"]
        A1["BrainLogin<br/>persona + token 4h"]
    end

    subgraph P2["2 · Catalog builder"]
        A2["CatalogBuilder<br/>đọc config/scopes.yaml"]
        A3["builder.run&#40;data&#41;<br/>→ refresh&#40;&#41; → OPTIONS /simulations<br/>→ scopes.yaml nếu đổi"]
    end

    subgraph P3["3-4 · Bảng operator + catalog trên đĩa"]
        A4["operators.csv<br/>từ API"]
        A5["cache/&lt;scope&gt;/matrix.npz<br/>tải field theo scope"]
    end

    subgraph P4["5-6 · Pool scope + builder"]
        A6["scope_pool<br/>REGION lọc region"]
        A7["ExpressionBuilder<br/>THEME_FIELD lọc category"]
    end

    subgraph P5["7 · Dispatcher"]
        A8["SessionGuard<br/>token còn sống?"]
        A9["Dispatcher<br/>3 slot đồng thời"]
    end

    subgraph P6["8 · Sinh alpha"]
        A10["ProcessPoolExecutor<br/>N worker"]
        A11["draw_scope&#40;&#41;<br/>region/delay/universe"]
        A12["draw_fields&#40;n&#41;<br/>CATEGORY + FIELD ID<br/>⚠️ uniform"]
        A13["build&#40;&#41;<br/>expression + description"]
    end

    subgraph P7["9 · Quyết định"]
        A14["POST /simulations<br/>poll progress"]
        A15{"abs&#40;sharpe&#41;<br/>≥ threshold?"}
        A16["results/&lt;ngày&gt;/<br/>potential CSV"]
        A17["sharpe_below_threshold"]
    end

    subgraph P8["10 · Chốt"]
        A18["run_summary<br/>+ mail"]
    end

    A1 --> A2 --> A3 --> A4 --> A5 --> A6 --> A7 --> A8 --> A9
    A9 --> A10 --> A11 --> A12 --> A13 --> A14 --> A15
    A15 -->|"có"| A16
    A15 -->|"không"| A17
    A16 --> A18
    A17 --> A18

    style A12 fill:#ffe0b2,stroke:#e65100,stroke-width:2px
    style A17 fill:#ffcdd2,stroke:#b71c1c,stroke-width:2px
```

**Đọc diagram:**

- 🟠 **Bước 8, khối `draw_fields`** — nơi **Đề xuất 1** (S3) cắm vào: thay bốc uniform bằng bốc có trọng số.
- 🔴 **Bước 9, nhánh `sharpe_below_threshold`** — nơi **Đề xuất 2** (S5–S7) cắm vào: hiện chỉ ghi log rồi bỏ; sẽ ghi vào ledger để lần sau bốc biết.
- Mọi khối còn lại **không đổi**.

### 0.2 Khác biệt: hiện tại vs sau đề xuất

```mermaid
flowchart LR
    subgraph NOW["HIỆN TẠI — open loop"]
        direction TB
        N1["Bốc field<br/><b>uniform</b>"] --> N2["Sinh expression"] --> N3["Simulate"]
        N3 --> N4{"Vượt ngưỡng?"}
        N4 -->|"có"| N5["potential CSV"]
        N4 -->|"không"| N6["Log rồi quên"]
        N5 --> N7["Hết run.<br/>Lần sau bốc lại từ đầu"]
        N6 --> N7
    end

    subgraph NEXT["SAU ĐỀ XUẤT — closed loop"]
        direction TB
        M1["Bốc field<br/><b>có trọng số</b><br/>novelty + reward"] --> M2["Sinh expression"]
        M2 --> M3["Simulate"] --> M4{"Vượt ngưỡng?"}
        M4 -->|"có"| M5["potential CSV"]
        M4 -->|"không"| M6["Ledger: ghi outcome"]
        M4 -->|"lỗi expr"| M6
        M5 --> M6
        M6 --> M7["Ledger đọc lại<br/>ở run sau"] --> M1
    end

    style N1 fill:#ffcdd2,stroke:#b71c1c
    style N6 fill:#ffcdd2,stroke:#b71c1c
    style M1 fill:#c8e6c9,stroke:#2e7d32
    style M6 fill:#c8e6c9,stroke:#2e7d32
```

**Khác biệt duy nhất về hành vi:** vòng `N7 → N1` (bốc lại từ đầu) biến thành `M6 → M7 → M1` (bốc lại, nhưng lần này đã biết lần trước thắng ở đâu).

**Cảnh báo — phản hồi ngược:** cơ chế này có vòng lặp. Draw theo novelty → ACTIVE set đổi → novelty tính lại khác. Nó **phải hội tụ**, không được dao động. Đó là lý do §3.9 đòi đo lại ACTIVE set sau **mỗi** đợt thay vì đo một lần.

---

## 1. Vì sao không dùng `results/` làm nguồn số liệu

`results/` có 59 alpha đo được (2 ngày chạy). Với n = 59 và phân phối lệch, mọi kết luận "category nào tốt hơn" từ đó là **nhiễu, không phải tín hiệu**.

Nguồn thay thế, tất cả nằm ngoài dự án:

| Nguồn | Nội dung | Kích thước | Tính chất |
|---|---|---|---|
| `GET /data-fields` | metadata + `alphaCount`/`userCount` của mọi field | 75 926 field/scope | Toàn platform |
| `GET /users/self/alphas?status=ACTIVE` | ACTIVE set của **chính account này** | 133 alpha | Riêng tài khoản |
| `cache/<scope>/matrix.npz` | catalog đã tải | 41 scope, 394 919 field MATRIX | Toàn platform, offline |

`Reference-System-md/05_BRAINSTORM_MINING_IMPROVEMENTS.md` §5.3 nói thẳng: ledger phải đọc **giữa các run**, không học trong run, vì "45 quan sát không đủ tách được hiệu ứng thật khỏi nhiễu".

---

## 2. Nền: platform có sẵn 2 cột đo độ bão hoà, dự án đang bỏ rơi

`GET /data-fields` trả **19 cột**. `Functions/catalog/data.py` (`fetch_scope`) chỉ giữ **17** cột khi ghi cache — bỏ rơi:

| Cột bị bỏ | Ý nghĩa | Đo được gì |
|---|---|---|
| `alphaCount` | Số alpha **toàn platform** đã dùng field này | Độ bão hoà của field |
| `userCount` | Số user đã dùng field này | Mức độ phổ biến |
| `themes` | Theme của field | **Rỗng 100%** (57 356/57 356) → vô dụng, loại |

Hai cột đầu là biến mà cơ chế "source novelty" cần. Chúng **đã có sẵn trong payload, không tốn thêm request nào**.

### 2.1 Kiểm chứng ngữ nghĩa của `alphaCount`

Đo trên `USA / delay 1 / TOP3000`, 57 356 field MATRIX:

| field | dataset | category | `alphaCount` | `userCount` | coverage |
|---|---|---|---:|---:|---:|
| `close` | pv1 | pv | **797 336** | 74 223 | 1.0 |
| `returns` | pv1 | pv | 543 401 | 53 415 | 1.0 |
| `cap` | pv1 | pv | 498 542 | 47 676 | 1.0 |
| `volume` | pv1 | pv | 485 186 | 54 077 | 1.0 |
| `assets` | fundamental6 | fundamental | 207 694 | 62 920 | 0.5 |
| `adv20` | pv1 | pv | 152 309 | 29 145 | 1.0 |

Field phổ biến nhất platform đúng là `close` với 797 336 alpha ⇒ `alphaCount` **đúng** là "số alpha đã dùng field này", không phải cột rác.

| Phép đo | Kết quả | Đọc ra |
|---|---|---|
| `alphaCount` null | 0 | Luôn có mặt |
| min / median / max | 0 / 3 / 797 336 | Phân phối lệch cực dài |
| Tương quan `alphaCount`–`userCount` | 0.835 | Cùng tín hiệu, khác cân (`ac==uc` chỉ 46.8%) |
| **Field có `alphaCount == 0`** | **14 520 (25.3%)** | Chưa từng ai dùng |

**Cảnh báo bias:** `alphaCount` là số alpha **cộng hưởng**. Field có `alphaCount` lớn **không** có nghĩa nó tốt — nó có nghĩa nó **đã bị khai thác**. Vì vậy phải dùng theo hướng **ngược**: novelty = 1 − share.

---

## 3. Đề xuất 1 — Draw field theo novelty

### 3.1 Công thức

Lấy từ `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:379-397` (`card_source_novelty`):

```python
def card_source_novelty(card, cat_share, field_category) -> float:
    cats = [...]                       # category của primary fields
    if not cats:
        return 0.5                     # trung tính khi không biết
    share = sum(cat_share.get(c, 0.0) for c in cats) / len(cats)
    return max(0.0, min(1.0, 1.0 - share))
```

Tức:

\[
\text{novelty}(c) = 1 - \text{share}_{\text{ACTIVE}}(c),
\qquad
\text{share}_{\text{ACTIVE}}(c) = \frac{\text{số field-hit của category } c}{\text{tổng field-hit}}
\]

### 3.2 Đo trên ACTIVE set thật của account này

Đọc `GET /users/self/alphas?status=ACTIVE` → **133 ACTIVE**. Trích field từ `regular.code` bằng regex `\b([a-z][a-z0-9_]{2,})\b`, map qua 79 015 field của 2 scope USA. 98/100 alpha khớp được field; tổng 396 field-hit.

| category | field-hit | share | **novelty** |
|---|---:|---:|---:|
| `pv` | 288 | 0.727 | **0.273** ← bão hoà nặng |
| `fundamental` | 68 | 0.172 | 0.828 |
| `model` | 27 | 0.068 | 0.932 |
| `option` | 6 | 0.015 | 0.985 |
| `analyst` | 2 | 0.005 | **0.995** |
| `news` | 2 | 0.005 | 0.995 |
| `sentiment` | 2 | 0.005 | 0.995 |
| `other` | 1 | 0.003 | 0.997 |

Tài khoản này đã bão hoà `pv` (72.7% field-hit) và gần như chưa đụng `analyst`/`news`/`sentiment` (mỗi cái 0.5%).

### 3.3 Draw hiện tại chọn sai tỷ lệ — đo được

Draw hiện tại: `Functions/generation/expression_builder.py:463` (`_sample`) → `Functions/catalog/data.py` (`sample_field_ids`) → `drawable_positions` → `np.random.choice(positions.size, ...)` **uniform trên toàn bộ row**. Hệ quả: xác suất một field được chọn **tỉ lệ với số field của category nó thuộc về**.

Đo trên 41 scope cache (394 919 field MATRIX):

| category | draw hiện tại | ACTIVE share | novelty | **draw / ACTIVE** |
|---|---:|---:|---:|---:|
| `model` | 39.6% | 6.8% | 0.932 | **5.8×** |
| `pv` | 15.5% | 72.7% | 0.273 | **0.2×** |
| `other` | 15.3% | 0.3% | 0.997 | **51×** |
| `analyst` | 15.2% | 0.5% | 0.995 | **30×** |
| `fundamental` | 5.8% | 17.2% | 0.828 | 0.3× |
| `sentiment` | 3.3% | 0.5% | 0.995 | 6.6× |
| `risk` | 2.1% | 0.0% | 1.000 | — |
| `news` | 1.1% | 0.5% | 0.995 | 2.1× |
| `option` | 0.9% | 1.5% | 0.985 | 0.6× |

**Đọc**: draw đã đi đúng hướng (75.4% draw rơi vào category novelty ≥ 0.99) nhưng **sai tỷ lệ**:
- `model` nhận 39.6% draw dù chỉ chiếm 6.8% ACTIVE — vì `model-mlai-models` có 6 989 field.
- `pv` bị bỏ qua (15.5%) dù là category bão hoà nhất — mọi alpha `pv` mới đều dễ bị chặn bởi `SELF_CORRELATION`.
- `analyst`/`other` nhận 15% mỗi cái dù ACTIVE chỉ 0.5%/0.3%.

### 3.4 Vì sao `datasetid` không phải đáp án

Câu hỏi ban đầu của operator là dùng `datasetid`/`categoryid` làm không gian phân nhánh. Đo HHI (`Σ share²` = xác suất 2 lá random rơi cùng nhóm):

| Tầng | Số giá trị (USA D1) | HHI | Uniform tương đương |
|---|---:|---:|---:|
| `categoryid` | 16 | 0.2348 | 0.0625 → **3.8× tập trung** |
| `datasetid` | 156 | 0.0293 | 0.0064 → **4.6× tập trung** |

`datasetid` **quá thô**: 156 giá trị ở D1, mỗi giá trị chỉ được vẽ vài lần trong run 20 alpha → không đủ dữ liệu để học hay so sánh. Reference cũng **không bao giờ** làm ở tầng field cụ thể (`acquisition.py:320-376` — chỉ ở mức category/dataset).

**`categoryid` đúng tầng** — nhưng cần nói rõ: 2 lá rơi cùng category **không phải lỗi**. Reference cố tình trộn 2 category để giảm tương quan (`HYP_BLEND_QUALITY_*` trong `Reference-System/worldquant-alpha-mining/docs/METHOD.md` §B.1). Vấn đề không phải "né trùng category" mà là **"né category đã bão hoà"**.

### 3.5 Công thức trọng số

\[
w(f) = 1 + \beta \cdot \text{novelty}(\text{category}(f))
\]

`β` cố định (đề xuất **1.0** ⇒ boost tối đa 2.0×). `novelty` lấy từ ACTIVE set, fallback **0.5** (trung tính) khi chưa có snapshot.

**Vì sao `w ≥ 1` chứ không phải `w = novelty`:** nếu dùng thuần, `pv` (novelty 0.273) gần như biến mất — mất trọn nguồn có thanh khoản và turnover thấp nhất. Mẫu cùng loại trong reference: `Reference-System/worldquant-alpha-mining/miners/gp_tree/closed_loop.py:129` → `weights[g] = 1.0 + min(mass, 12)` — weight luôn ≥ 1, chỉ boost thêm.

### 3.6 Cơ chế trọng số — chi tiết

```mermaid
flowchart TD
    subgraph SRC["Nguồn tín hiệu bão hoà"]
        S1["GET /users/self/alphas<br/>status=ACTIVE<br/>→ 133 alpha"]
        S2["Trích field từ regular.code<br/>regex \\b[a-z][a-z0-9_]{2,}\\b"]
        S3["Map qua catalog<br/>79 015 field (2 scope USA)"]
        S4["cat_share&#40;category&#41;<br/>= field-hit / tổng field-hit"]
        S1 --> S2 --> S3 --> S4
    end

    subgraph NOV["Tính novelty"]
        N1["novelty&#40;c&#41; = 1 − cat_share&#40;c&#41;"]
        N2{"Chưa có snapshot?"}
        N3["fallback 0.5<br/>trung tính"]
        S4 --> N2
        N2 -->|"có"| N1
        N2 -->|"không"| N3
    end

    subgraph WT["Tạo trọng số field"]
        W1["w&#40;f&#41; = 1 + β · novelty&#40;category&#40;f&#41;&#41;"]
        W2["β = 1.0<br/>⇒ w ∈ [1.0, 2.0]"]
        N1 --> W1
        N3 --> W1
        W1 --> W2
    end

    subgraph DRAW["Bốc"]
        R1["drawable_positions&#40;scope, type&#41;<br/>→ boolean mask"]
        R2["np.random.choice&#40;positions,<br/>size, p=weights&#41;"]
        R3["field id"]
        W2 --> R2
        R1 --> R2
        R2 --> R3
    end

    style N1 fill:#c8e6c9,stroke:#2e7d32
    style W1 fill:#c8e6c9,stroke:#2e7d32
    style R2 fill:#c8e6c9,stroke:#2e7d32
```

**Ba điều cần giữ đúng khi code:**

1. **`w ≥ 1` luôn** — không field nào bị loại. `pv` (novelty 0.273) vẫn được vẽ, chỉ ít đi. Nếu dùng `w = novelty` thuần thì `pv` gần như biến mất.
2. **`np.random.choice` với `p=`** — `p` phải cùng độ dài với mảng vị trí, và tổng `p` phải = 1 (numpy tự chuẩn hoá). Vị trí bị loại (do `excluded`) phải có `p = 0`, **không** được xoá khỏi mảng — xoá sẽ làm lệch index.
3. **Nhóm theo `category`, không theo field** — trọng số là của **category**, áp cho mọi field trong category đó. Không trọng số riêng cho từng field (mẫu ở §3.4 lý do).

### 3.7 Chỗ cắm trong code

| Bước | File:line | Việc |
|---|---|---|
| 1 | `Functions/catalog/data.py` (`fetch_scope`, ~439) | Thêm `alphaCount`, `userCount` vào danh sách cột giữ (bỏ `themes`) |
| 2 | `Functions/catalog/data.py` (`drawable_positions`) | Cho phép nhận `weights` |
| 3 | `Functions/catalog/data.py` (`sample_field_ids`) | `np.random.choice(..., p=weights)` thay uniform |
| 4 | `Functions/generation/expression_builder.py:463` (`_sample`) | Truyền weight xuống |
| 5 | `Functions/generation/expression_builder.py:539` (`_draw_theme_field`) | Hiện chọn **uniform trong danh sách category** ⇒ cũng nên theo trọng số |
| 6 | module mới `Functions/catalog/occupancy.py` | Đọc ACTIVE set → `cat_share` → snapshot cache |
| 7 | `main.py` (`RunLogic.apply_mode` / `scope_pool`) | Nối snapshot vào builder |

**Điểm cắm tối thiểu** (thử nhanh, không đổi kiến trúc): bước 1 + 3 + 4. `alphaCount` cho phép tính novelty **toàn platform** ngay, không cần ACTIVE set.

**Chỗ gọi `occupancy.py`**: bước 6 phải chạy **trước** khi `ExpressionBuilder` được dựng — tức ngay sau `builder.run(data)` ở `Functions/pipeline/pipeline.py:209`, vì `builder.run()` đã gọi `self.refresh(data)` (`Functions/catalog/data.py:636`) và builder được dựng ở `pipeline.py:221-225`.

### 3.8 `alphaCount` toàn platform là proxy hợp lệ cho ACTIVE set

\[
\text{novelty}_{\text{platform}}(f) = 1 - \frac{\text{alphaCount}(f)}{\max_{f' \in \text{category}} \text{alphaCount}(f')}
\]

Đo trên `USA_1_TOP3000` (share theo `alphaCount`): `pv` 0.320, `fundamental` 0.222, `analyst` 0.188, `model` 0.052. **Thứ tự khớp ACTIVE set** (pv > fundamental > model), chỉ khác chỗ `analyst` bị đẩy lên cao.

- **Ưu**: không cần network, dùng offline từ cache.
- **Nhược**: đo bão hoà toàn platform nên bớt sắc, và `alphaCount` là cột *cộng hưởng*.

### 3.9 Đo gì để biết nó có hiệu quả

| Bộ đếm | Nguồn | Vì sao đáng tin |
|---|---|---|
| **share ACTIVE mới** | `GET /users/self/alphas` đếm lại sau mỗi đợt | **Bộ đếm quyết định** — đo trực tiếp mục tiêu |
| novelty của ACTIVE set sau mỗi đợt | như trên | Phải **tăng**; nếu không thì cơ chế không làm gì |
| số alpha bị chặn `SELF_CORRELATION` | `is.checks` | Tăng = đang khai thác vùng chưa ai động tới |
| pass rate theo category | `results/` **giữa các run**, gộp theo scope giống nhau | `Reference-System-md/05` §4.9 yêu cầu so trên cùng scope |

**Kill criterion**: nếu sau 2 đợt, share ACTIVE của các category novelty cao **không tăng** → gỡ, không tinh chỉnh thêm.

---

## 4. Đề xuất 2 — Tiến hóa (feedback loop)

### 4.1 ELI5

**Hiện tại:**
```
Bốc ngẫu nhiên → 20 alpha → simulate → ghi điểm → BỎ ĐI
```
Cứ bốc như mới, không bao giờ nhớ lần trước thắng ở đâu.

**Có tiến hóa:**
```
Bốc → simulate → ghi điểm → LƯU "cái này thắng" → lần sau bốc, ưu tiên cái đó hơn
```

Không có DNA, không có lai ghép. Chỉ là **ghi nhớ kinh nghiệm và đổi xác suất bốc**.

### 4.2 Vì sao đây là nút thắt — kiểm chứng trên code dự án ta

| Kiểm tra | Kết quả |
|---|---|
| `Functions/generation/` có đọc `results/` không? | **Không** (grep toàn thư mục: 0 kết quả) |
| Khi sharpe dưới threshold thì làm gì? | `Functions/submit/dispatcher.py` (`_process_completed`, bước 2) — ghi log rồi `return`. Không đường nào quay lại bộ sinh. So sánh theo `const.clears_threshold`: CHN so sharpe có dấu, region khác so độ lớn. |
| Worker có nhận trọng số không? | `main.py:540` — `pool.submit(AlphaWorker.generate, n)`: không có tham số trọng số nào. |

⇒ Cấu trúc **open-loop**: draw → simulate → ghi log → quên.

### 4.3 Mẫu đáng học nhất: `gp_tree` của reference

Đọc code thật `Reference-System/worldquant-alpha-mining/miners/gp_tree/closed_loop.py:98-130`:

```python
mass[f] = mass.get(f, 0.0) + min(reward, 5.0)      # chỉ reward dương, cap 5
...
weights[g] = 1.0 + min(mass.get(raw, 0.0), capped_cap)   # cap 12
```

Ba điều đáng học:
1. Chỉ reward **dương** mới đóng góp — alpha tệ không làm hỏng bộ sinh.
2. Weight **luôn ≥ 1** — field chưa từng thắng không bị loại, chỉ không được ưu tiên.
3. Reward map theo **field ID gốc** (AST-exact), rồi mới map ngược lên dạng wrapper (`vec_avg(x)`).

Điểm bổ sung từ `Reference-System/worldquant-alpha-mining/miners/gp_tree/history.py:96-102` (`elites`): top-k expression theo reward được dùng làm **hạt giống** cho thế hệ sau.

**Đính chính một claim sai trong tài liệu reference**: `Reference-System-md/06_QUANT_ALPHA_AUTOMATION.md` §4.3 nói `hypothesis_search` "đóng vòng lặp" còn `gp_tree` thì không — **sai**. `gp_tree` có vòng lặp đầy đủ. Bài học đúng không nằm ở "GP hay heuristic" mà ở chỗ **mọi miner đều cần reward → generator**, và đó là thứ dự án ta thiếu.

### 4.4 Bằng chứng thực chiến từ ngoài (search online)

`Ewan-Sutherland/WorldQuant---International-quant-competition-2026` (repo công khai, 25 version, vài chục nghìn simulation) ghi lại 4 kết luận:

1. **"Decorrelation beats individual quality"** — điểm số lớn nhất đến từ category chưa ai dùng (`fn_` financial, supply chain, options-implied vol), không phải vì alpha đó mạnh mà vì **không tương quan** với phần còn lại. Một số field `fn_` cho điểm **+175 / +198** gần như toàn bộ nhờ khác biệt.
2. **"Self-correlation is the real constraint"** — dùng **structural similarity làm proxy** cho PnL correlation: similarity > ~0.5 thường ⇒ PnL correlation > 0.7. Giới hạn số biến thể của một core signal.
3. **"Empirical penalties beat theoretical boosts"** — bản đầu boost family "trông trang điểm" thì dữ liệu cho thấy nó chỉ dồn compute vào family có eligible rate < 0.1%. Thay bằng **saturation penalty dựa trên số submission thực tế** thì tốt hơn nhiều. *"the allocation wants to be driven by measured EV per simulation, not by what looks good in theory."*
4. **"Evolution out-generated everything else"** — mutate alpha mạnh có **27% hit rate** (positive score) so với **11%** khi trộn tín hiệu mù.

**Điểm 3 và 4 xác nhận hai đề xuất ở đây**: novelty phải đến từ **đếm thực tế** (đề xuất 1), và **tiến hóa bằng mutation** (đề xuất 2) là động lực mạnh nhất.

Cơ chế field-gap mining trong repo đó (`field_gap_miner.py`) — "đi săn field ít được dùng, vì field chưa dùng thì nhiều khả năng không tương quan với mọi thứ đã submit" — giống đề xuất 1 nhưng ở **tầng field** thay vì category.

### 4.5 Một hướng nữa: novelty ở tầng **expression** (chưa có trong dự án ta)

`AlphaAgent` (KDD 2025), được dùng trong `microfish_swarm_v4.py` (`_novelty_penalty`):

```python
def _novelty_penalty(self, tree):
    tree_hash = tree.structural_hash()
    if tree_hash in self.seen_hashes:
        return 0.5                      # phạt nặng bản trùng
    subtrees = self._extract_subtrees(tree, min_size=2, max_size=4)
    fsa_penalty = sum(self.subtree_frequency.get(st.to_string(), 0) * 0.01 for st in subtrees)
    return min(fsa_penalty, 0.3)         # Frequent Subtree Avoidance
```

Hai ý:
- **Exact-duplicate penalty**: expression trùng cấu trúc ⇒ phạt 0.5.
- **Frequent Subtree Avoidance**: dùng lại một subtree đã xuất hiện nhiều lần ⇒ phạt dần. Chống hội tụ về một công thức.

**Dự án ta chưa có nền cho việc này**: grep `Functions/` cho `skeleton|structural_hash|canonicaliz|normalize_expr` → **0 kết quả**; cũng không có `import ast`.

Nhưng **nền tảng đã có**: `Functions/generation/llm/readable.py` chứa FASTEXPR parser riêng:
- `FastExprParser` (line 136), `Node` (line 117, có `kind`/`label`/`children`/`node_id`/`depth`)
- `walk` (267), `postorder` (274), `node_size` (285), `operator_name` (290), `node_signature` (299)

⇒ Có thể dựng skeleton hash từ đó mà không cần viết parser mới.

### 4.6 Đề xuất cụ thể: ledger + tiến hóa

#### 4.6.1 Ledger

Schema cố định, append-only, **nằm ngoài `results/`** (để một run đọc được ledger của các run trước).

| Bảng | Nội dung | Dùng để |
|---|---|---|
| `attempts` | (key) → (số lần thử, số lần vượt ngưỡng) | **novelty** — tránh lặp lại |
| `outcome` | (key) → Σ Sharpe, Σ fitness, số pass, số fail-check | **ưu tiên** — chọn cái nào để thử tiếp |

**Khoá phải là cấu trúc, không phải chuỗi** (`Reference-System-md/05` §4.1):

```
key = (region, delay, universe, field_family, neutralization, decay_band, truncation_band, op_family)
```

`field_family` là **họ của nguồn dữ liệu** (category), không phải tên field — vì field cụ thể có hàng chục nghìn giá trị, mỗi giá trị chỉ được vẽ vài lần, không đủ dữ liệu để học.

**Ràng buộc quan trọng**: `Reference-System-md/05` §5.4 cảnh báo **không được thêm cột vào `results/*.csv`** (sẽ phá `RunDisplay.run_summary` ở `main.py:249`). Ledger phải là file riêng.

#### 4.6.1.1 Cấu trúc ledger và luồng ghi/đọc

```mermaid
flowchart LR
    subgraph FILES["File layout"]
        L1["ledger/attempts.parquet<br/>append-only"]
        L2["ledger/outcome.parquet<br/>append-only"]
        L3["ledger/snapshot.json<br/>cat_share + timestamp"]
        L4["results/&lt;ngày&gt;/*.csv<br/>KHÔNG đụng vào"]
    end

    subgraph KEY["Khoá cấu trúc"]
        K1["region, delay, universe,<br/>field_family, neutralization,<br/>decay_band, truncation_band,<br/>op_family"]
    end

    subgraph RUN["Trong một run"]
        R1["Đọc ledger<br/>của các run trước"]
        R2["Tính reward_mass<br/>từ outcome"]
        R3["Bốc + simulate"]
        R4["Ghi outcome mới<br/>vào ledger"]
        R1 --> R2 --> R3 --> R4
    end

    L1 --> R1
    L2 --> R1
    R4 --> L1
    R4 --> L2
    L3 -.-> R2
    R3 -.-> L4

    style K1 fill:#ffe0b2,stroke:#e65100
    style L4 fill:#ffcdd2,stroke:#b71c1c
```

**Vì sao `field_family` là category chứ không phải tên field:** field cụ thể có ~75 926 giá trị ở một scope; một run 20 alpha chỉ chạm vài chục ⇒ mỗi giá trị có **n = 0 hoặc 1** quan sát, không học được gì. Category có 16 giá trị ⇒ sau 10 run đã có mẫu.

**Vì sao `decay_band` / `truncation_band` là dải chứ không phải giá trị:** decay là số nguyên 0–30, truncation là số thực ⇒ gom thành dải (`decay_band = 0`, `1-5`, `6-15`, `16+`) để mỗi ô có đủ quan sát.

**Vì sao tách `attempts` khỏi `outcome`:** `attempts` đếm **đã thử bao nhiêu lần** (kể cả lần không có kết quả) — đó là tín hiệu novelty của *cấu trúc* đó. `outcome` đếm **kết quả**. Tách ra vì một cấu trúc có thể thử 5 lần mà chỉ 1 lần có metrics (4 lần kia timeout) — nếu gộp, ta tưởng nó "tệ" thay vì "chưa biết".

#### 4.6.2 Vòng lặp tiến hóa

```mermaid
flowchart TD
    A["Ledger<br/>(đọc giữa các run)"] --> B["Tính trọng số<br/>w = 1 + β·novelty(category)<br/>+ γ·reward_mass(field_family)"]
    B --> C["Bốc field có trọng số<br/>np.random.choice(p=w)"]
    C --> D["Sinh expression<br/>(có thể mutate từ alpha mạnh)"]
    D --> E["POST /simulations"]
    E --> F["Đọc metrics<br/>sharpe, fitness, turnover"]
    F --> G["Quyết định"]
    G -->|"vượt ngưỡng"| H["Ghi vào results/<br/>potential CSV"]
    G -->|"dưới ngưỡng"| I["Ghi outcome=negative<br/>vào ledger"]
    G -->|"lỗi expression"| I
    H --> I
    I --> A
```

Ba quyết định thiết kế:

1. **Chỉ reward dương mới đóng góp** (`min(reward, 5.0)`) — alpha tệ không làm hỏng bộ sinh.
2. **Weight luôn ≥ 1** — không field nào bị loại, chỉ bị ưu tiên ít đi.
3. **Hai ngưỡng tách bạch**: `outcome` (đo được) khác `passed` (suy ra). `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:22-25` nói rõ: identity mà **mọi** attempt đều transient thì **không** phải nhãn âm, `sim_id`/`alpha_id` phải được giữ để polling tiếp tục. Nếu ledger coi timeout là "thất bại" thì nó học sai.

#### 4.6.3 Mutation (nếu làm đến bước tiến hóa)

Theo kinh nghiệm thực chiến (§4.4 điểm 4): mutate alpha mạnh có 27% hit rate. Ba kiểu mutation từ `alpha_evolver.py` của repo đó: **đổi field**, **đổi operator**, **lai hai alpha tốt từ category khác nhau**.

Nền có sẵn trong dự án: `Functions/generation/expression_builder.py` đã có `REPEATING`, `NON_COMMUTATIVE` (line 134), `CONTRAST_JOIN_POOL`, `levels` (line 434) — tức đã có khái niệm "biến đổi có kiểm soát".

### 4.7 Đo gì để biết tiến hóa có hiệu quả

| Bộ đếm | Nguồn | Ghi chú |
|---|---|---|
| pass rate theo `field_family` | ledger | So **trên cùng scope** (region/universe/neutralization), nếu không tăng có thể chỉ do run rơi vào scope dễ hơn |
| n_attempts vs n_pass theo family | ledger | Tỷ lệ thử mà không có kết quả = đang lãng phí |
| EV mỗi simulation | ledger | *"the allocation wants to be driven by measured EV per simulation"* |

**Kill criterion**: nếu một chiều làm pass rate giảm ở bước đầu → **gỡ nó ra**, không tinh chỉnh thêm. Một heuristic học sai tệ hơn không có heuristic.

---

## 5. Những ý tưởng từ reference ĐÃ LOẠI (có căn cứ, không phải "không thích")

| Ý tưởng | Verdict | Căn cứ |
|---|---|---|
| **SQL** để làm giàu dữ liệu | ❌ Loại | Không có nguồn SQL nào. `alphaCount`/`userCount` **đã có sẵn trong payload** — chỉ là bị bỏ khi lưu cache. Mọi phép tính cần là một dòng `pandas` trên DataFrame sẵn có. Thêm SQL = thêm dependency + nguồn sự thật thứ hai cho cùng dữ liệu. |
| **Local evaluator** (chấm alpha offline) | ❌ Loại | `Reference-System/quant-alpha-automation/src/alpha_engine/expression_parser.py:32-45` chỉ có **12 operator** (thiếu `group_rank`/`trade_when`/vector — phần lớn expression dự án ta sinh). `multi_dataset.py:14-17` dùng danh sách ticker + `yfinance`, không phải TOP3000 của platform; `multi_dataset.py:59-77` fundamental là hằng số tĩnh broadcast. `operators.py:68` — `decay_linear` dùng `np.arange(1, k+1)` ⇒ trọng số **tăng** về ngày mới nhất, **ngược** platform. `metrics.py:71` floor Fitness `0.05` vs platform `0.125` ⇒ local over-estimate 1.25×. |
| **FSS / Fish School Search** | ❌ Loại | `microfish_swarm_v4.py` dùng **YFinance** (100 ticker S&P500) ⇒ cùng giới hạn local evaluator. Nó là bài học **ý tưởng** (novelty penalty ở tầng AST), không phải mã tái dùng. |
| **Fitness v2** (reward phạt constraint) | ❌ Loại (chưa) | Dự án ta chưa có feedback loop ⇒ chưa có chỗ dùng reward. Xếp sau §4. |
| Tầng `datasetid` | ❌ Loại | 156 giá trị ở D1, HHI 0.0293 — quá thô để học (§3.4). |
| Pass rate theo data type (fundamental 40% > technical 5.3%) | ❌ Loại làm số liệu | `Reference-System/wq-alpha-research/SKILL.md:197` không nêu sample size / market / giai đoạn → không kiểm chứng được. |
| Bảng tham số theo loại factor (decay 0 cho fundamental, 10-30 cho technical) | ⚠️ Cân nhắc | `SKILL.md:155` — cùng vấn đề nguồn. Chỉ dùng như gợi ý, không định lượng. |
| Bỏ `ts_min`/`ts_max` khỏi pool | ✅ Đã làm sẵn | Không có trong `cache/operators.csv` ⇒ platform không có operator này ⇒ bắt buộc phải bỏ. |
| Bỏ `log` khỏi pool | ⚠️ Cần operator quyết | `Functions/generation/operator_builders.py:829-831` sinh trần `f"log({x})"`, không bọc domain. Mô tả platform (`cache/operators.csv`): *"transform data that has positive values"*. Trong khi `sqrt` **đã** bọc đúng (`operator_builders.py:933-945`). |

### 5.1 Một điểm phải nói rõ về `log`

Sửa `log` có 2 cách:
- **(a)** Bỏ `log` khỏi `UNARY_POOL` — giống reference. Rẻ, an toàn, mất một operator.
- **(b)** Bọc `log(abs(x))` — giữ operator nhưng **đổi ý nghĩa kinh tế**. Reference từ chối (bọc máy móc sẽ đổi ý nghĩa âm thầm).

⇒ Chọn (a). Nhưng đây là thay đổi hành vi sinh expression → **cần bạn xác nhận**, tôi không tự làm.

---

## 6. Trình tự đề xuất

| Bước | Nội dung | Rủi ro | Đo được | Phụ thuộc |
|---|---|---|---|---|
| **S0** | Quyết về `log` (§5.1) | Rất thấp | tỉ lệ expression error | — |
| **S1** | Giữ `alphaCount`/`userCount` khi ghi cache (bỏ `themes`) | Rất thấp | Không đổi hành vi draw | — |
| **S2** | `occupancy.py`: đọc ACTIVE set → `cat_share` → snapshot cache | Thấp | novelty thay đổi theo thời gian | S1 |
| **S3** | Trọng số draw theo novelty (β = 1.0) | Trung bình | share ACTIVE của category novelty-cao **tăng** | S2 |
| **S4** | `theme` mode dùng trọng số thay uniform category | Trung bình | pass rate theo category, so trên cùng scope | S3 |
| **S5** | Ledger (`attempts` + `outcome`) | Cao | ledger có dữ liệu để học | S1 |
| **S6** | Reward → trọng số generator | Cao | EV mỗi simulation | S5 |
| **S7** | Mutation từ alpha mạnh | Cao | hit rate của biến thể | S6 |
| **S8** | Skeleton hash + AST novelty penalty | Trung bình | tỉ lệ expression trùng | S5 |

**S1–S3 đủ để có kết quả đo được.** S5–S7 là thay đổi lớn nhất, nên làm riêng.

---

## 7. Câu hỏi còn mở

1. **Chưa** đo được liệu novelty-aware draw có thật sự làm tăng share ACTIVE ở category novelty-cao. Cần ≥2 đợt chạy sau S3 rồi đo lại `GET /users/self/alphas`.
2. **Chưa** quyết định β cho `w = 1 + β·novelty` (đề xuất 1.0; thử 0.5 / 1.0 / 2.0).
3. **Chưa** biết `alphaCount` cập nhật bao lâu một lần trên platform — cache quá lâu thì novelty lỗi thời.
4. **Chưa** xét `userCount` như tín hiệu riêng. Nó đo "phổ biến" chứ không đo "bão hoà" — hướng dùng nó sẽ **ngược** mục tiêu tìm alpha mới.
5. **Chưa** xác định `datasetid` có phải "một nguồn kinh tế" không: `model-mlai-models` (6 989 field) là 1 hay nhiều dataset? Nếu 1 dataset = 1 nguồn thì tầng này vẫn dùng được để *gợi ý*, dù không làm trọng số học.
6. **Chưa** biết cơ chế novelty có **hội tụ** hay **dao động** — draw theo novelty → ACTIVE đổi → novelty đổi. Phải theo dõi nhiều đợt.
7. **Chưa** biết có nên dùng `alpha_count`/`user_count` làm **filter phía server** không: BRAIN client (`search_fields_limited`) hỗ trợ `alpha_count: FilterRange` và `user_count: FilterRange`. Nếu endpoint `/data-fields` của ta nhận được, thì có thể lọc ngay trên API thay vì tải 75 926 field về — **S1 sẽ rẻ hơn nhiều**.
   **Đã thử 3 lần → HTTP 429 "API rate limit exceeded"** (ngày 2026-11-25, sau một chuỗi gọi nặng để đo ACTIVE set). Chưa kết luận được là filter **không được hỗ trợ** hay chỉ là **hết quota**. Cần thử lại khi rate limit hết — **1 request duy nhất, `alpha_count=0,100`**, và so `count` với response không filter.

---

## 8. Phụ lục — nguồn đã đọc

**Code của dự án ta (đã đọc, đã trích dẫn ở trên):**
`Functions/catalog/data.py`, `Functions/generation/expression_builder.py`, `Functions/generation/operator_builders.py`, `Functions/generation/llm/readable.py`, `Functions/submit/dispatcher.py`, `Functions/constants.py`, `main.py`, `cache/operators.csv`

**Reference code (đọc để kiểm chứng, KHÔNG sửa — Rule 16):**
`Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py`, `.../miners/gp_tree/closed_loop.py`, `.../miners/gp_tree/history.py`, `.../wq_pipeline/history_repo.py`, `.../docs/METHOD.md`, `.../docs/VALIDATION.md`, `.../docs/DIAGNOSIS.md`, `Reference-System/quant-alpha-automation/src/alpha_engine/*`, `Reference-System/wq-alpha-research/SKILL.md`

**Nguồn online (search 2026-11-25):**
- `Ewan-Sutherland/WorldQuant---International-quant-competition-2026` — kinh nghiệm thực chiến: evolution 27% hit rate, saturation penalty theo số submission thực tế, structural similarity proxy.
- `anky2002/worldquant-swarm-alphas` (`microfish_swarm_v4.py`) — AST novelty penalty (theo AlphaAgent, KDD 2025), FSS (Bastos-Filho 2008).
- `eslazarev/alphawinnow` — typed GP + semantic dedup + feedback-guided search (Rust, offline).
- `zl3311/alpha-mining` — postmortem: nút thắt là **decorrelation**, không phải sinh expression.
- `958136706-create/worldquant-brain-skill` — quy trình kiểm tra field mới: coverage → non-zero coverage → update frequency → distribution.
