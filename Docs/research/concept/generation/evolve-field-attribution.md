# Evolve: ghi công field theo kết quả đo, và cách chống lỗi mòn

> **Ngày: 2026-11-29 (đặc tả) · cập nhật 2026-12-01 (cache 6 tầng đã nối vào draw).**
>
> **Tình trạng:** §11 đã **hiện thực** ở mức *ghi ledger + arm đều + draw có trọng số + cache 6 tầng*. Cơ chế học **đã bật** — nhưng ở mức yếu: ledger chỉ có 24 alpha (2026-11-30) nên mọi posterior có trung bình 0, tức draw có trọng số **chưa khác** draw đều về mặt phân phối. Điều kiện bật đầy đủ ở §11.14 **chưa** đạt. Đã chạy thử online thật (`theme-regular`, `REGION=USA`, 24 alpha, 2026-11-30): vòng đóng **không vỡ**, ledger ghi đúng. Xem §11.6.2 (số đo đầu tiên) và §11.14.
>
> **Tám quyết định đã chốt** (xem §6): attribution bằng hồi quy phân cấp có shrinkage; chống drift bằng Thompson sampling + **discount theo thời gian**, CUSUM **chỉ đánh dấu** (xem §8B.9); mô hình có 4 cấp với 2 cấp trên là confound và 2 cấp dưới là đối tượng ghi công; draw 3 tầng (category → dataset → field); cơ chế dùng cho cả 3 mode với reward chuẩn hóa theo mode; **không có "4 giai đoạn"** mà là **4 tầng luôn bật** (xem §8B); và điểm tổng hợp lưu bằng `npz`, không dùng MySQL (xem §8C).
>
> **Cập nhật 2026-12-01:** draw nay có **4 tầng** (category → subcategory → dataset → field) và cache có **6 tầng** (`Evolve/weights.csv`, xem §11.10.1). Ba tầng scope (region → delay → universe) cũng đã đọc từ cache. Khoá ô bối cảnh giữ nguyên **5 thành phần** `(mode, region, delay, neutralization, decay)` — quyết định của operator sau khi đo độ thưa trên dữ liệu thật (xem §11.6.1).
> **§11 là đặc tả vận hành** (viết ngày 2026-11-30): thứ tự thao tác, công thức chấm điểm, ledger, cache, bộ đếm. Ở chỗ §7 và §11 khác nhau, **§11 thắng**.
> **Baseline của reward phải tính trên mẫu đều, không dùng mẫu đã chọn lọc** — đây là điều kiện tiên quyết của mọi cơ chế chống drift (§8B.9.1). Suy ra: **arm đều là điều kiện tiên quyết**, không phải tối ưu (§11.6.2). (Cập nhật 2026-12-10: cơ chế **không còn trừ baseline** — reward là thô; cache chỉ học từ arm đều, và tỷ lệ arm đều **phụ thuộc mode**: `theme`/`theme-regular` (`EXPLOIT_MODES`) = 0.0 và không ghi `weights.csv`, `regular` = 1.0.)
> Mọi số đo trong §2 đọc từ cache catalog trên đĩa. Mọi mô tả code đều **trích dẫn đường dẫn + số dòng** đã đọc trong lúc viết.

Ngữ cảnh: [research/concept/next-direction.md](next-direction.md) đề xuất draw field theo novelty (độ bão hoà) và một vòng phản hồi. Tài liệu này là **phiên bản sâu hơn** của phần "tiến hóa", trả lời hai câu hỏi mà tài liệu kia để ngỏ: (1) một alpha có 1–3 field thì ghi công thế nào, (2) chống lỗi mòn và drift ra sao.

Phạm vi: **chỉ về cách chọn field**. Không đề xật thay đổi cách dựng expression, ngân sách operator, hay gate ứng viên (xem [research/methodology/candidate-gate.md](../../methodology/candidate-gate.md)).

---

## 1. Vì sao chưa thể code

Hai lý do, độc lập nhau:

1. **Dữ liệu phản hồi chưa tồn tại.** `METRICS_CSV_COLUMNS` ([`Functions/constants.py:947`](../../../../Functions/constants.py)) không có cột `fieldid`, `datasetid` hay `categoryid`. Một dòng kết quả không biết alpha đó đọc field nào. `results/` hiện rỗng (0 file), nên cũng không có corpus để học.
2. **Thông tin field có sẵn ở lúc sinh nhưng bị thả.** `profile["data"]["fields"]` ([`Functions/generation/expression_builder.py:1617`](../../../../Functions/generation/expression_builder.py)) mang **toàn bộ** metadata catalog của field đã bốc, gồm `datasetid`, `categoryid`, `subcategoryid` (do `_field_metadata` dựng lại từ frame của draw — [`expression_builder.py:1667`](../../../../Functions/generation/expression_builder.py)). Nhưng `enqueue_alpha` ([`main.py:568`](../../../../main.py)) chỉ mang sang dispatcher `payload`, `description`, `expression`, `scope`, `source`, hai operator count và `unique_data_fields`. Phần field bị rơi ở ranh giới đó.

⇒ Bước đầu tiên bắt buộc là một **ledger sidecar**: khóa theo `alpha_id`, ghi danh sách field đọc (`fieldid`, `categoryid`, `datasetid`), settings của lần simulate, và metrics sau khi đo. File riêng, không thêm cột vào `results/*.csv` — lý do đã nêu ở [next-direction.md §4.6.1](next-direction.md).

Điểm thuận lợi: `MEASURED_LOG_PATH` ([`Functions/constants.py:628`](../../../../Functions/constants.py)) **đã** là một jsonl append-only của mọi alpha đã đo, và dispatcher ghi vào nó ở mọi nhánh kết quả ([`Functions/submit/dispatcher.py:1140`](../../../../Functions/submit/dispatcher.py)). Ledger có thể mở rộng từ đó thay vì tạo cơ chế ghi thứ hai.

---

## 2. Số đo nền (đo ngày 2026-11-29, cache trên đĩa)

Đọc `cache/USA_1_TOP3000/matrix/` (scope USA, delay 1, TOP3000, snapshot MATRIX sau bộ lọc coverage) cho §2.1–2.2; đo trên **toàn bộ 123 snapshot** (41 scope × 3 field type) cho §2.3.

### 2.1 Cấu trúc ba tầng của catalog

| Tầng | Số giá trị | Quy mô |
|---|---:|---|
| `categoryid` | **16** | trung bình 2 132 field/category |
| `subcategoryid` | **36** | trung bình 947 field/subcategory |
| `datasetid` | **156** | trung bình 219 field/dataset (median 47, min 1, max 2 567) |

Tổng 34 119 field MATRIX trong scope này. Số giá trị của ba tầng **thay đổi theo scope**: đo trên 4 scope, `datasetid` là 156 (USA matrix), 86 (USA vector), 62 (GLB matrix), 33 (GLB vector). (Số liệu toàn cục: 16 category, 40 subcategory, 297 dataset — xem [platform/taxonomy.md](../../../platform/catalog/taxonomy.md).)

### 2.2 Ba tầng lồng nhau hoàn toàn — và đây là phát hiện quan trọng

Đo trên toàn bộ 34 119 dòng:

- **156/156 dataset** thuộc đúng **1** `subcategoryid` và **1** `categoryid`;
- **36/36 subcategory** thuộc đúng **1** `categoryid`.

Tức là `categoryid` **không phải một tầng thông tin độc lập**: nó là tổng hợp của các dataset bên trong. Hệ quả trực tiếp cho thiết kế:

> Weight ở cấp category **không mang thông tin nào mà weight ở cấp dataset không mang**. Nó chỉ là một prior gộp nhóm, có tác dụng *giảm phương sai* khi dữ liệu mỏng — không phải một tín hiệu độc lập để cộng điểm vào.

Đây là lý do dùng **mô hình phân cấp** (field ⊂ dataset ⊂ category) thay vì cộng điểm hai tầng độc lập: cấu trúc lồng đã biết thì phải dùng nó, chứ không phải giả định nó.

### 2.3 Bốn cấp, không phải ba — và chúng không đồng nhất

Tài liệu này ban đầu chỉ coi `categoryid` → `datasetid` là hai tầng của cơ chế. Người vận hành bổ sung `region` và `delay` vào trước, thành **4 cấp**: `region` → `delay` → `categoryid` → `datasetid`. Đo trên cache cho thấy điều đó **đúng về hình dạng nhưng sai về tính đồng nhất**, và sự khác biệt này quyết định mô hình.

#### 2.3.1 `datasetid` → `categoryid` là một **hàm toàn cục**

Đo trên **toàn bộ 41 scope × 3 field type = 123 archive**:

- **297 dataset**, và **0 dataset** nào thuộc nhiều hơn 1 `categoryid`;
- **37 subcategory**, và **0 subcategory** nào thuộc nhiều hơn 1 `categoryid`.

⇒ Ánh xạ `datasetid → categoryid` là **hàm một giá trị, ổn định qua mọi scope và mọi field type**. Một dataset mang một category vĩnh viễn. Đây là điều kiện tiên quyết để cấp `categoryid` có thể dùng làm prior gộp cho cấp `datasetid` mà không mâu thuẫn.

#### 2.3.2 Nhưng `region` và `delay` **không** là hai tầng của cùng hệ thống

Ba phép đo:

| Phép | Kết quả |
|---|---|
| dataset có mặt ở **mọi** 41 scope | **0 / 297** |
| `delay-0` dataset ⊆ `delay-1` dataset (cùng region) | **chỉ 2/6 region** (AMR, CHN đúng; DEU/EUR/GBR/USA lệch) |
| dataset lạch của `delay-0` so với `delay-1` | `analyst44`, `model242` (DEU, GBR), `chart_return_model` (EUR), `other476` (USA) |

Và quan trọng nhất:

| Phép | Kết quả |
|---|---|
| `dataset_valueScore` **khác nhau giữa các scope** | **107 / 201 dataset** (vd `analyst10`: score 1.0 ở một scope, 4.0 ở scope khác) |
| `dataset_valueScore` khác nhau **trong cùng một scope** | **0** (kiểm trên 3 scope: USA_1_TOP3000, USA_0_TOP3000, EUR_1_TOP1200) |

⇒ `dataset_valueScore` là **thuộc tính của (dataset, scope)**, không phải của dataset. Nó nằm trong bộ lọc draw (`MAX_VALUE_SCORE` / `MIN_VALUE_SCORE`), nên một dataset có thể **bị cắt ở scope này và được giữ ở scope khác** — đây là điều `data-field-sampling.md` §3.4 đã ghi về `analyst10`.

#### 2.3.3 Phân tầng scope: 3 tầng thật, không phải 2

| Tầng scope | Số scope | Ví dụ |
|---|---:|---|
| `region` | 11 | USA, GLB, EUR, ASI, KOR, AMR, CHN, DEU, GBR, HKG, IND |
| `(region, delay)` | 16 | USA d0, USA d1, EUR d0, EUR d1, … |
| `(region, delay, universe)` | 41 | `USA_1_TOP3000`, `EUR_1_TOPCS1600`, … |

Đo mức độ lệch giữa các scope cùng tầng:

- **Cùng region, khác delay**: cùng một dataset có **tập field khác nhau** ở đa số region (USA: 38 dataset chung, chỉ 14 có tập field giống hệt; 24 là tập con).
- **Cùng `(region, delay)`, khác universe**: dataset-set **giống hệt** ở EUR (5 universe), GLB (4), HKG (2). Lệch ở ASI (`ASI_1_TOP500` thiếu `model313`, `pv37`, `sentiment21`, `sentiment23`, thêm `analyst14`) và USA (`TOPSP500` thiếu `model257`).

⇒ **`universe` là tầng gần như trong suốt** — khác universe chủ yếu là khác *số lượng field*, không phải khác *tập dataset*. Còn `delay` là ranh giới thật: nó đổi cả tập field lẫn `dataset_valueScore`.

#### 2.3.4 Hệ quả cho mô hình 4 cấp

Bốn cấp không cùng loại, và phải xử lý khác nhau:

| Cấp | Bản chất | Xử lý trong mô hình |
|---|---|---|
| `region` | **hiệu ứng cố định** (fixed effect) | hiệu chỉnh trực tiếp; 11 giá trị |
| `delay` | **hiệu ứng cố định**, lồng trong region | hiệu chỉnh trực tiếp; 16 giá trị |
| `universe` | gần như **trong suốt** trong phạm vi `(region, delay)` | **không cần làm tầng riêng** — nó thuộc về phạm vi draw, không phải về chất lượng tín hiệu |
| `categoryid` | **tầng ngẫu nhiên lồng** trong dataset | prior gộp, có shrinkage |
| `datasetid` | **tầng ngẫu nhiên lồng** trong category | ước lượng chính, có shrinkage |

**Điểm quan trọng nhất**: `region` và `delay` **không phải** hai cấp "giống nhau ngang hàng" với `categoryid` và `datasetid`. Chúng là **confound cần hiệu chỉnh**, còn `categoryid`/`datasetid` là **đối tượng cần ghi công**. Trộn hai loại này vào cùng một cơ chế "cộng điểm" là nhầm lẫn phân loại.

⇒ Cấu trúc mô hình đúng là:

\[
\text{metric}_{\alpha} \sim \underbrace{\beta_{\text{region}} + \beta_{\text{delay}(\text{region})} + \beta_{\text{settings}}}_{\text{hiệu chỉnh confound}} + \underbrace{u_{\text{dataset}} + v_{\text{category}(\text{dataset})}}_{\text{ghi công}}
\]

Ba cấp trên là hiệu chỉnh, hai cấp dưới là ghi công. Mô hình có **3 cấp ngẫu nhiên lồng nhau** (region → delay → category → dataset, với `universe` nằm ngoài vì gần như trong suốt).

#### 2.3.5 Sức chứa thống kê: phải tính trên **pool scope thật**

Cấu hình run hiện tại: `FIELD_COUNTS = (2, 3)` và `ALPHA_COUNT = 45` ([`main.py:828`](../../../../main.py), [`main.py:832`](../../../../main.py)) ⇒ **90 alpha mỗi run**, trung bình 2.5 field/alpha ⇒ khoảng **225 lần chọn field mỗi run**.

**Cảnh báo — bản đo đầu tiên của tài liệu này sai.** Con số "1.4 lần chọn/dataset mỗi run" được tính trên **một scope** (`USA_1_TOP3000`, 156 dataset). Nhưng run mặc định dùng `REGION = ['GLB']` ([`main.py:805`](../../../../main.py)), tức pool scope là **4 scope GLB delay-1** với **62 dataset MATRIX** — không phải 156.

Đo lại bằng mô phỏng draw thật (`region → delay → universe` đều đều, `category` đều trong scope, `field` đều trong category):

| Phạm vi | dataset | Lần chọn field / run | Median hits / dataset sau 100 run |
|---|---:|---:|---:|
| **GLB delay-1 (mặc định)** | 62 | 225 | **58** |
| Toàn pool 41 scope | 211 (MATRIX) | 225 | 22 |

Bảng theo thời gian, cho GLB (mặc định):

| Run | Alpha | dataset ≥ 10 hits | dataset ≥ 20 hits | median hits/dataset |
|---:|---:|---:|---:|---:|
| 1 | 90 | 7/62 (23%) | 1/62 (3%) | 3 |
| 5 | 450 | 22/62 (51%) | 15/62 (35%) | 10 |
| 10 | 900 | 26/62 (57%) | 21/62 (46%) | 16 |
| 30 | 2 700 | 36/62 (71%) | 28/62 (55%) | 37 |
| 100 | 9 000 | 47/62 (78%) | 40/62 (67%) | 58 |

**Kết luận quan trọng — và nó làm thay đổi thiết kế:**

> Ở **một region**, tầng dataset **học được**, chỉ cần ~10–30 run. Ở **toàn pool 11 region**, tầng dataset **không học được** trong thời gian hữu hạn: sau 100 run vẫn còn **34/211 dataset chưa từng được chọn** (`option_chart_model` 2 634 field, `earningscall_sentiment` 1 080 field, `model227` 1 032 field — những dataset lớn mà bản thân việc bốc đều đã bỏ sót).

⇒ **Vì sao phải gom theo region khi học**, chứ không gom toàn cục: hiệu ứng region mạnh hơn nhiều lần hiệu ứng dataset, và ở toàn pool thì hiệu ứng region sẽ hút hết tín hiệu. Đây là lý do `region` là **fixed effect** bắt buộc, không phải tuỳ chọn.

**Ước lượng cần mẫu** (theo công thức, không phải số đo): phát hiện chênh lệch sharpe 0.3 giữa hai nhóm với σ ≈ 1, α = 0.05, power 80% cần khoảng 170 alpha **mỗi nhóm**. Ở GLB, median 58 hits/dataset sau 100 run (5 800 alpha) là vượt ngưỡng đó. Ở toàn pool, không dataset nào đạt.

**Hệ quả của việc thêm `region` và `delay`**: chúng **cắt bớt** mẫu cho mỗi tầng ghi công. Một dataset chỉ tồn tại ở một số region ⇒ số quan sát hiệu dụng của nó giảm. Đây là lý do shrinkage không phải là "kỹ thuật cho đẹp" mà là **bắt buộc**: nếu không co cùng một region là một khối, hiệu ứng region sẽ hút hết tín hiệu và dataset sẽ không còn gì để ước lượng.

### 2.4 `matrix_head100.csv` là gì

Đọc file: 100 dòng, 19 cột, **chỉ 5 category** (`model`, `earnings`, `fundamental`, `analyst`, `shortinterest`), 12 dataset, 9 subcategory. 81/100 field trong file có mặt trong cache `USA_1_TOP3000/matrix`.

⇒ Đây là **mẫu minh họa**, không phải phân phối catalog. Mọi kết luận về phân phối field phải dựa trên cache đầy đủ, không dựa trên file này.

### 2.5 Phân phối thật của category trong một scope

Đo trên `cache/USA_1_TOP3000/matrix/` (34 119 field):

| category | dataset | field | % field |
|---|---:|---:|---:|
| `model` | 44 | 13 744 | 40.3% |
| `other` | 16 | 5 768 | 16.9% |
| `analyst` | 15 | 5 603 | 16.4% |
| `pv` | 20 | 3 752 | 11.0% |
| `fundamental` | 12 | 1 905 | 5.6% |
| `risk` | 5 | 886 | 2.6% |
| `sentiment` | 6 | 827 | 2.4% |
| `news` | 12 | 474 | 1.4% |
| `option` | 6 | 465 | 1.4% |
| `earnings` | 2 | 350 | 1.0% |
| `socialmedia` | 3 | 111 | 0.3% |
| `macro` | 4 | 79 | 0.2% |
| `shortinterest` | 4 | 68 | 0.2% |
| `insiders` | 3 | 59 | 0.2% |
| `institutions` | 3 | 26 | 0.1% |
| `imbalance` | 1 | 2 | 0.0% |

**Đây là phát hiện quan trọng cho cơ chế.** Draw hiện tại bốc **đều trên 16 category** (mỗi category ~14 lần/run), nhưng bên trong category thì bốc **đều trên các field** — nên:

| category | hits/run (đều theo category) | dataset có < 1 hit/run |
|---|---:|---:|
| `model` | 14.1 | **26/44** |
| `other` | 14.1 | 8/16 |
| `analyst` | 14.1 | 8/15 |
| `pv` | 14.1 | 13/20 |
| `fundamental` | 14.1 | 8/12 |
| `news` | 14.1 | **12/12** |
| `option` | 14.1 | 5/6 |
| `socialmedia` | 14.1 | **3/3** |
| `macro` | 14.1 | **4/4** |
| `shortinterest` | 14.1 | **4/4** |
| `insiders` | 14.1 | **3/3** |
| `institutions` | 14.1 | **3/3** |
| `imbalance` | 14.1 | **1/1** |

⇒ **Sáu category cuối không bao giờ được chọn dataset nào đủ mẫu**: `news` (12 dataset, mỗi dataset < 1 hit/run), `macro`, `shortinterest`, `insiders`, `institutions`, `imbalance`. Trong khi `model` có 44 dataset nhưng 26 dataset chưa bao giờ được chọn.

⇒ Đây chính là lý do cơ chế phải bốc **3 tầng** (category → dataset → field), không phải 2. Bốc đều trên field ở tầng category **không phải** là khám phá đều — nó bỏ sót hệ thống các dataset nhỏ, mà đó là phần lớn "chỗ nào còn tiềm năng".

### 2.6 Hệ quả: cái giá của mỗi scope

Một dataset chỉ tồn tại ở vài scope. Đo trên toàn pool, sau **100 run** (9 000 alpha, 18 000 field-hits, draw mô phỏng theo `region → delay → universe → category → field`):

- **177 dataset** được chọn ít nhất 1 lần; median 22 hits, p25 = 5, p75 = 123, max = 997.
- **34/211 dataset MATRIX chưa từng được chọn** — trong đó có những dataset rất lớn: `option_chart_model` (2 634 field), `earningscall_sentiment` (1 080), `model227` (1 032), `expected_move` (588), `nlp_news_scores` (504), `biasfree_analyst` (270).
- **75/211 dataset** có < 5 hits.

⇒ Ở toàn pool, việc "khám phá" bằng draw đều **không bao giờ hoàn tất**. Đây là lý do sàn \(\varepsilon\) ở tầng dataset không phải chi tiết phụ — nó là cơ chế duy nhất đảm bảo dataset chưa từng được chọn vẫn có xác suất > 0.

---

## 3. Câu hỏi 1 — ghi công 1–3 field của một alpha

### 3.1 Vì sao "chia đều" là sai

Cách phổ biến (và cách repo tham chiếu đang làm) là cộng đủ điểm cho mọi field của alpha. Trong `Reference-System/worldquant-alpha-mining/miners/gp_tree/closed_loop.py:98-130`:

```python
mass[f] = mass.get(f, 0.0) + min(reward, 5.0)     # mọi field của alpha đều nhận
...
weights[g] = 1.0 + min(mass.get(raw, 0.0), 12.0) # weight luôn ≥ 1
```

Đây là **chia đều theo tần suất xuất hiện**, không phải ghi công theo giá trị. Một field xuất hiện trong 50 alpha được 50 điểm, một field xuất hiện trong 1 alpha có 1 điểm — kể cả khi alpha thứ nhất có sharpe gấp 10 lần. Với dữ liệu mỏng như §2.3, đây là một confound tần suất, không phải tín hiệu chất lượng.

### 3.2 Các lựa chọn đã cân nhắc

| Cách | Chi phí | Vấn đề |
|---|---|---|
| Chia đều / cộng đủ | 0 | thiên về tần suất, không đo giá trị field |
| Shapley exact | 2ⁿ − 2 simulate thêm mỗi alpha (n=3: 6) | **bỏ field khỏi cây không phải một alpha hợp lệ**; phải thay bằng giá trị trung tính, và kết quả phụ thuộc cách thay |
| Leave-one-out | n simulate thêm mỗi alpha | cùng vấn đề thay thế; đổi cả operator allowance và `rank()` wrap của cây |
| Bandit tổ hợp (CMAB) | mô hình hóa tập field, cần giả định cấu trúc tương tác | đúng về hình thức nhưng tốn dữ liệu hơn mức hiện có |
| **Hồi quy phân cấp có shrinkage** | 0 simulate thêm | giả định tương tác field nhỏ — cần kiểm chứng bằng ablation |

Hai tài liệu tham chiếu cho hướng attribution:

- **Pan et al., "Context Attribution with Multi-Armed Bandit Optimization"** (doi:10.18653/v1/2026.findings-acl.565) — bài toán attribution của LLM được đặt thành CMAB: mỗi đoạn ngữ cảnh là một cánh tay, dùng Combinatorial Thompson Sampling để khám phá tập con. Bài báo đối chiếu trực tiếp với SHAP và cho thấy CTS cho **chất lượng attribution tương đương với ít truy vấn hơn**.
- **Sharma, Dhamal, Jain, "Meritocratic Fairness in Budgeted Combinatorial Multi-armed Bandits via Shapley Values"** (arXiv:2605.00762) — định nghĩa **K-Shapley value**: đóng góp biên chỉ tính trên các coalition có kích thước ≤ K. Đây là cách *chính đáng* để gắn giá trị Shapley vào ngân sách giới hạn (K = số field của một alpha), và là lý do không nên bỏ qua Shapley hoàn toàn.

### 3.3 Quyết định: hồi quy phân cấp có shrinkage

Mô hình:

\[
\text{metric}_{\alpha} \sim \beta_0 + \beta_{\text{region}(\alpha)} + \beta_{\text{delay}(\alpha)} + \beta_{\text{settings}(\alpha)} + \beta_{\text{ops}(\alpha)} + u_{\text{dataset}(\alpha)} + v_{\text{category}(\alpha)}
\]

trong đó \(u_{\text{dataset}}\) và \(v_{\text{category}}\) là **hiệu ứng ngẫu nhiên lồng nhau** (dataset lồng trong category), ước lượng bằng shrinkage (Bayes thực nghiệm). Khi một dataset chỉ được chọn 1.4 lần/run, hiệu ứng của nó bị kéo về giá trị của category cha — đây chính là cách xử lý đúng bài toán "không đủ dữ liệu ở tầng dataset".

Ba cấp `region`, `delay`, `settings` là **hiệu chỉnh confound**; hai cấp `category`/`dataset` là **đối tượng ghi công**. Xem §2.3.4 để biết vì sao phải tách hai loại này.

**Điểm phải nói rõ:** mô hình này **giả định tương tác giữa các field là nhỏ** so với hiệu ứng chính. Giả định đó **chưa được kiểm chứng**. Nếu muốn kiểm chứng mà không tốn simulate thêm: dùng chính dữ liệu đo, so mô hình có tương tác (field × field) với mô hình không có, bằng cross-validation có giữ theo alpha. Đây là phép so sánh **offline trên corpus đã có**, không cần slot platform.

### 3.4 Confound bắt buộc phải hiệu chỉnh

Scope (region / delay / universe), `decay`, `neutralization`, `truncation` và tập operator **ảnh hưởng sharpe mạnh hơn nhiều lần so với một field**. Nếu không hiệu chỉnh, weight của một field sẽ phản ánh thị trường mà field đó được rút ra, không phải giá trị của field.

Hệ quả cụ thể: sau khi đổi neutralization sang phân phối đều (commit `9e2b90a`, xem [research/results/neutralization-weights.md](../../results/neutralization-weights.md)), mọi alpha mới có phân phối mode khác alpha cũ. **Cách so sánh phải tách theo thời kỳ**, đây là nguyên tắc đã chốt cho neutralization và áp dụng lại ở đây.

**Vì sao `region` và `delay` là confound mạnh**: đo §2.3.2 cho thấy cùng một dataset ở `delay-0` và `delay-1` có **tập field khác nhau** ở đa số region (USA: 38 dataset chung, chỉ 14 có tập field giống hệt), và `dataset_valueScore` **khác nhau giữa các scope** ở 107/201 dataset. Một field vậy không phải "cùng một tín hiệu đo ở hai nơi" — nó là hai tín hiệu khác nhau.

### 3.5 Thiên lệch chọn mẫu

Ledger phải ghi **mọi** alpha đã đo, kể cả các nhánh `sharpe_below_threshold` và `fitness_below_threshold`. Nếu chỉ học từ alpha vượt ngưỡng, weight sẽ học trên tập đã bị lọc theo chính tiêu chí mà ta muốn tối ưu — vòng lặp tự xác nhận.

Cũng phải phân biệt **timeout** với **alpha tệ**. `Reference-System/worldquant-alpha-mining/tests/test_field_attribution.py` ghi rõ: một failure transient (poll timeout) **không phải** nhãn âm, field đó phải giữ prior. Trong dự án này, `dispatcher` đã tách `measurement_error` và `simulation_cancelled` khỏi `sharpe_below_threshold` — ledger phải giữ đúng ranh giới này.

---

## 4. Ba đại lượng — sharpe, fitness, turnover

### 4.1 Chúng không phải ba tín hiệu độc lập

Đã đo trên 493 alpha của account (Diary/methodology.md, entry 2026-11-19T19:20:37Z, score 9):

\[
\text{returns} = 500 \times \text{turnover} \times \text{margin} \qquad (R^2 = 1.000,\ n = 493)
\]

Suy ra, khi \(\text{turnover} \ge 0.125\):

\[
\text{fitness} = \text{sharpe} \times \sqrt{\frac{|\text{returns}|}{\max(\text{turnover}, 0.125)}} = \text{sharpe} \times \sqrt{500 \times |\text{margin}|}
\]

Tức fitness **không chứa thông tin nào ngoài sharpe và margin**. Cộng `sharpe + fitness + turnover` là đếm trùng sharpe và thưởng cho turnover cao.

### 4.2 Turnover là cổng, không phải phần thưởng

Platform áp turnover như một **dải ràng buộc**: `LOW_TURNOVER` = 0.01, `HIGH_TURNOVER` = 0.7 (IND: 0.4). Một alpha turnover 0.65 không "tốt hơn" alpha turnover 0.25 theo bất kỳ nghĩa nào mà platform chấm; nó chỉ ở trong dải. Cộng điểm theo turnover là **định nghĩa lại mục tiêu**, và định nghĩa lại mục tiêu theo hướng sai.

### 4.3 Nút thắt thật là margin, không phải turnover

Cùng entry Diary đó: muốn `fitness ≥ 1.0` ở `sharpe = 1.58` cần \(|\text{margin}| \ge 8.0\times10^{-4}\); ở `sharpe = 2.0` cần \(|\text{margin}| \ge 5.0\times10^{-4}\). **Trung vị \(|\text{margin}|\) của các alpha đã đo chỉ là 1.9e-4.**

⇒ Tín hiệu chất lượng định hướng phải là **margin** (hoặc `gsf` = min \(|\text{value}_i|/\text{limit}_i\) qua các check — một đại lượng composite đã được đo ở Diary), không phải fitness.

### 4.4 Đề xuất tín hiệu

- **Chất lượng**: `margin` (hoặc `gsf`), **trừ** trung bình của cùng scope + cùng settings. Không trừ baseline thì field ở một thị trường dễ sẽ được ghi công công đúng đoạn nào nó xuất hiện.
- **Hướng**: dấu của `sharpe` quyết định nên ưu tiên chiều nào. Dự án dùng `abs()` (độ lớn tín hiệu, không phải hướng đặt cược — xem [candidate-gate.md §3](../../methodology/candidate-gate.md)); giữ nguyên quy ước đó.
- **Turnover**: cổng lọc. Alpha ngoài dải 0.01–0.7 (theo `is.checks[]` của chính alpha) không được cộng điểm, nhưng không bị phạt vì turnover cao.
- **Field GROUP**: tách riêng, không tính vào attribution. Nó không phải input của alpha, mà là cách gom nhóm (xem `_unique_data_fields` — [`expression_builder.py:1633`](../../../../Functions/generation/expression_builder.py)).

### 4.5 Thành phần bị bỏ qua: tương quan

Nếu weight dồn vào một category, các alpha sinh ra sẽ tương quan với nhau. Với BRAIN, self-correlation là ràng buộc nặng: repo `Ewan-Sutherland/WorldQuant---International-quant-competition-2026` báo cáo "4 biến thể của cùng một lõi tín hiệu đều tương quan và đều đốt ngân sách tương quan" (tự báo cáo, chưa kiểm chứng độc lập).

⇒ Hàm chọn phải có **thành phần đa dạng**, không chỉ chất lượng. Nhưng dự án **không submit** (xem [platform/ace-simulation.md §10.7](../../../platform/api/ace-simulation.md)), nên chưa có endpoint tương quan để đo trực tiếp. Cách đo khả thi trước mắt: **tương quan giữa các expression sinh ra** (so khớp cấu trúc) làm proxy, và đo **mức tập trung của phân phối category** trong mỗi đợt. Cả hai là proxy, phải ghi rõ là proxy.

---

## 5. Câu hỏi 2 — lỗi mòn, drift, và vì sao không đảo dấu weight

### 5.1 Cơ chế gây lỗi mòn

Đây là **vòng phản hồi**, không phải hiện tượng bão hoà dữ liệu:

1. Weight quyết định field nào được chọn.
2. Field được chọn quyết định dữ liệu dùng để **cập nhật** weight.
3. Category thắng sớm được chọn nhiều hơn ⇒ có nhiều quan sát hơn ⇒ ước lượng chắc hơn ⇒ được chọn nhiều hơn.

Khi weight là **điểm ước lượng** (như hiện tại), không có tín hiệu nào cho biết category nào chưa từng được khám phá. Vòng lặp tự khuếch đại.

### 5.2 Vì sao "đảo dấu trọng số" (3, 5, 8 → −1, −5, −8) không đúng

Bốn lý do, độc lập nhau:

1. **Không phải phân phối hợp lệ.** `np.random.choice(p=...)` yêu cầu xác suất không âm. Weight −1, −5, −8 buộc phải ánh xạ sang một đại lượng khác, và phép ánh xạ đó chưa được định nghĩa — nó quyết định toàn bộ hành vi, và không có ánh xạ nào là "mặc định đúng".
2. **Đảo là đảo chính sách, không phải thăm dò.** Category tốt nhất bị biến thành category bị tránh nhất. Đó là một chính sách *ngược hoàn toàn*, mà đề xuất lại kèm "mutation" trong tên. Vòng sau lại đảo tiếp ⇒ dao động, không ổn định.
3. **Mutation trong GA là ngẫu nhiên và có chọn lọc.** Đảo có hệ thống các category đứng đầu là phá hoại xác định — tệ hơn mutation ngẫu nhiên, không tốt hơn.
4. **Reward hacking.** Đảo dấu advantage là dạng can thiệp vào tín hiệu thưởng đã biết (arXiv:2604.02986) — dạng lỗi mà tài liệu đó ghi nhận là gây reward hacking.

### 5.3 Các cơ chế đúng nguyên lý

| Cơ chế | Nguồn | Vì sao đúng |
|---|---|---|
| **Thompson sampling** trên phân phối hậu nghiệm | chuẩn của bandit | category ít dữ liệu có phương sai lớn ⇒ **tự được thăm dò**. Đây là cách trực tiếp nhất để "weight không chững" |
| **Discount \(\gamma^t\)** | Qi, Wang, Zhu, "Discounted Thompson Sampling for Non-Stationary Bandit Problems", arXiv:2305.10718 (2023) | regret \(\tilde{O}(\sqrt{T B_T})\) với \(B_T\) số điểm đổi; giảm trọng số dữ liệu cũ một cách có nguyên lý |
| **Sliding window** | Trovo, Paladino, Restelli, Gatti, "Sliding-Window Thompson Sampling for Non-Stationary Settings", JAIR 2020 (doi:10.1613/jair.1.11407) | xử lý cả đổi điểm lẫn trôi mượt; chặn regret trên dynamic pseudo-regret |
| **Discount + window kết hợp** | Raj & Kalyani, "Taming Non-stationary Bandits: A Bayesian Approach", arXiv:1707.09727 | discounting cho trọng số, window cho phần khử nhiễu |
| **CUSUM / Page-Hinkley** phát hiện đổi điểm | phát hiện thay đổi chuỗi | **chỉ khi báo động mới reset posterior của category đó** — đây là bản *đúng* của "mutation": có điều kiện và cục bộ. **Cảnh báo:** đo ở §8B.9 cho thấy bản "reset cứng" **hại**; chỉ giữ phần "đánh dấu" |
| **Sàn thăm dò \(\varepsilon\)** | chuẩn của bandit | bảo hiểm chống trap; không đảo gì cả |
| **Saturation penalty theo số lần đã chọn** | Ewan-Sutherland (tự báo cáo) | "empirical penalties beat theoretical boosts" |

### 5.4 Quyết định

**Thompson sampling + discount theo thời gian; CUSUM chỉ đánh dấu (không reset cứng).**

> **Đã sửa sau red-team §8B.9 (2026-11-29).** Bản gốc của mục này là "Thompson sampling + discount + CUSUM reset theo category". Số đo cho thấy **reset cứng làm hại** (t = +2.2…+4.0 so với discount thuần), và mắt xích quyết định là **baseline** chứ không phải CUSUM. Chi tiết ở §8B.9.

Cụ thể:
- Mỗi category giữ một hậu nghiệm (trung bình và độ lệch chuẩn của reward hiệu chuẩn hóa).
- Lấy mẫu từ hậu nghiệm ở mỗi lần chọn category — không lấy giá trị trung bình.
- Discount \(\gamma\) trên các quan sát cũ, **theo thời gian** (mỗi run nhân toàn bộ posterior với \(\gamma\)), không theo số quan sát (§8B.9.6).
- CUSUM trên chuỗi reward của từng category; khi báo động thì **chỉ đánh dấu** (hoặc soft reset có xác nhận 3 lần liên tiếp), **không** xóa hết posterior của category.
- Sàn \(\varepsilon\) để một phần nhỏ lượt chọn vẫn đều trên toàn pool.
- **Baseline của reward phải tính trên mẫu đều, không dùng mẫu đã chọn lọc** (§8B.9.1) — đây là điều kiện tiên quyết, không phải chi tiết phụ.

**Cushion bắt buộc**: vòng lặp phải **hội tụ**, không dao động. Draw theo trọng số → phân phối category đổi → reward đổi → trọng số đổi. Đây là lý do phải đo lại phân phối category sau **mỗi** đợt, không đo một lần.

---

## 6. Tám quyết định đã chốt (phiên 2026-11-29)

| # | Quyết định | Lý do |
|---|---|---|
| 1 | Attribution bằng **hồi quy phân cấp có shrinkage**, không simulate thêm | mỗi dataset chỉ ~1.4 lần/run (§2.3.5); Shapley/LOCO cần simulate thêm và gặp vấn đề "bỏ field khỏi cây không phải alpha hợp lệ" |
| 2 | Chống drift bằng **Thompson sampling + discount theo thời gian**; CUSUM **chỉ đánh dấu** (hoặc soft reset có xác nhận), **không** reset cứng | đảo dấu không hợp lệ về toán học (§5.2) và là reward hacking; CUSUM là bản có điều kiện và cục bộ của "mutation" — **nhưng** red-team §8B.9 đo được rằng reset cứng **hại** (t = +2.2…+4.0 so với discount thuần) và rằng mắt xích quyết định là **baseline sạch**, không phải CUSUM |
| 3 | Bước đầu tiên là **tài liệu**, chưa code | chưa có ledger nên chưa có gì để học (§1) |
| 4 | Mô hình có **4 cấp**: `region` → `delay` → `categoryid` → `datasetid`, nhưng **2 cấp trên là hiệu chỉnh confound, 2 cấp dưới là đối tượng ghi công** | `datasetid → categoryid` là hàm toàn cục ổn định (§2.3.1) nên `categoryid` làm prior gộp hợp lệ; nhưng `region`/`delay` đổi cả tập field lẫn `dataset_valueScore` (§2.3.2) nên chúng là confound, không phải tín hiệu để cộng điểm |
| 5 | Draw **3 tầng**: category → dataset → field (đều trong dataset), không phải đều trên field của category | đo §2.5: draw đều trên field ở tầng category khiến 6 category (`news`, `macro`, `shortinterest`, `insiders`, `institutions`, `imbalance`) **không dataset nào** đạt 1 hit/run, và 26/44 dataset của `model` chưa từng được chọn — bốc đều trên field **không phải** là khám phá đều |
| 6 | Cơ chế dùng cho **cả 3 mode**; ledger **chung một file** nhưng mô hình **tách theo mode**; ledger phải ghi `mode` | pool scope khác nhau theo mode (1 region vs 11 region) ⇒ sức chứa khác nhau nhưng cơ chế không hỏng (§8A.2); nhưng ngưỡng gate và ngân sách operator khác nhau theo mode ⇒ phải chuẩn hóa reward theo mode và không so yield giữa các mode (§8A.3) |
| 7 | **Không có "4 giai đoạn".** Thay bằng **4 tầng luôn bật**, độ tin cậy là hàm liên tục của số liệu (shrinkage phân cấp) | red-team §8B.4: một mô hình phân cấp thống nhất **thắng** chuyển tiếp tuần tự **+0.29** ở 100 run cuối, và thắng ở mọi mốc thời gian; red-team §8B.3 **bác bỏ** giả thuyết "gate cứng là điểm yếu" (chênh lệch +0.029 ± 0.064, không nhất quán dấu). Vấn đề thật là **tập trung khai thác** (top-3 category chiếm 65–67%), không phải giai đoạn |
| 8 | Điểm tổng hợp lưu bằng **`npz`**, ghi lại atomically ở process cha sau khi ledger đã flush; **không** dùng MySQL | đo §8C.2: ghi lại 684 dòng mất 1.23 ms ⇒ **không có vấn đề tốc độ**; MySQL/SQLite là quá nặng cho 684 dòng và thêm dependency. Cache phải lưu **số liệu thô** (`n`, `mean_reward`, `mean_reward2`), **không** lưu điểm đã chuẩn hóa — để còn dùng lại được khi thuật toán chuẩn hóa đổi |

---

## 7. Kiến trúc đề xuất

Bốn tầng, mỗi tầng độc lập kiểm chứng được.

```mermaid
flowchart LR
    subgraph GEN["Sanh expression"]
        G1["Bốc scope<br/>region → delay → universe<br/><b>đều</b>"] --> G2["Bốc category"]
        G2 --> G3["Bốc dataset"]
        G3 --> G4["Bốc field trong dataset<br/><b>đều</b>"]
        G4 --> G5["Dựng FASTEXPR<br/>không đổi"]
    end

    subgraph RUN["Chạy"]
        G5 --> S1["POST /simulations"]
        S1 --> S2["Poll → metrics"]
    end

    subgraph LEDGER["Tầng 1 — Ledger (sidecar)"]
        L1["results/&lt;ngày&gt;/field_ledger.jsonl<br/>append-only, 1 dòng JSON / alpha"]
    end

    subgraph LEARN["Tầng 2-3 — Học"]
        M1["Tín hiệu<br/>margin − baseline(region,delay,settings)<br/>cổng turnover"] --> M2["Hồi quy phân cấp<br/>region→delay→category→dataset<br/>shrinkage"]
    end

    subgraph PICK["Tầng 4 — Lấy mẫu"]
        P1["Thompson sampling<br/>+ discount γ<br/>+ CUSUM reset<br/>+ sàn ε"]
    end

    S2 --> L1
    L1 --> M1
    M2 --> P1
    P1 -.->|"trọng số category"| G2
    P1 -.->|"trọng số dataset"| G3

    style LEDGER fill:#eef7ee
    style LEARN fill:#eef4fb
    style PICK fill:#fbf4ee
```

Vòng lặp đóng: ledger → học → trọng số → draw. Mũi tên nét đứt là **đường phản hồi duy nhất** — không có đường nào khác từ metric quay lại quyết định draw.

### Tầng 1 — Ledger

| Nội dung | Nguồn trong code |
|---|---|
| `alpha_id`, `simulated_at` | `dispatcher._process_completed` đã có |
| **`mode`** | `item["source"]` hoặc `dispatcher.mode` — bắt buộc, xem §8A.3 |
| danh sách field: `fieldid`, `categoryid`, `datasetid`, `type` | `profile["data"]["fields"]` — phải mang qua `enqueue_alpha` (`main.py:568`) |
| settings: `decay`, `neutralization`, `truncation` | `profile["settings"]` (`expression_builder.py:1614`) |
| scope: region, delay, universe | `profile["scope"]` (`expression_builder.py:1609`) |
| metrics: sharpe, fitness, turnover, returns, margin, drawdown | đã có trong `metrics` |

File: `results/<ngày>/field_ledger.jsonl`, append-only, một dòng JSON mỗi alpha. **Không thêm cột vào `results/*.csv`** — `RunDisplay.run_summary` đọc CSV đó.

**Ledger phải tích luỹ qua các run, không reset mỗi run** — đo §8A.5 cho thấy reset làm median hits/dataset giảm một nửa (USA: 38 → 16 sau 30 run).

**Ledger phải ghi `dataset_valueScore` của từng field** (mà `profile["data"]["fields"]` đã có sẵn từ `_field_metadata`). Lý do: đo §2.3.2 cho thấy `dataset_valueScore` là thuộc tính của **(dataset, scope)**, khác nhau ở 107/201 dataset giữa các scope. Nếu không ghi, không giải thích được vì sao cùng một dataset cho ra kết quả khác nhau ở hai vùng.

**Ledger phải ghi lá lặp** (xem cuối §7).

### Tầng 2 — Tín hiệu

- `reward_raw = margin` (hoặc `gsf`), **trừ** trung bình theo `(region, delay, settings)`.
- **Trung bình trừ đi phải tính trên mẫu đều, không dùng mẫu đã chọn lọc** (§8B.9.1). Nếu tính trên các alpha mà hệ thống đã chọn, baseline trôi theo chính drift và mọi cơ chế chống drift phía sau đều hỏng.
- Cổng turnover lấy từ `is.checks[]` của chính alpha.
- Phân biệt ba loại kết quả: `measured` (có metrics), `measurement_error`, `simulation_cancelled`. Chỉ loại thứ nhất mới vào mô hình.

### Tầng 3 — Mô hình

Hồi quy phân cấp 3 tầng ngẫu nhiên lồng nhau, theo §2.3.4:

```
region  →  delay  →  categoryid  →  datasetid
(confound)      (confound)   (ghi công)      (ghi công)
```

- **Fixed effect**: `region`, `delay`, `settings`, tập operator.
- **Random effect lồng**: `datasetid` trong `categoryid`, ước lượng bằng shrinkage.
- **`universe` không có mặt** trong mô hình: đo §2.3.3 cho thấy nó gần như trong suốt trong phạm vi `(region, delay)` — nó thuộc về phạm vi draw, không phải về chất lượng tín hiệu.

Xuất ra một điểm cho mỗi category (tổng hợp của dataset bên trong, theo §2.2) và một điểm cho mỗi dataset.

### Tầng 4 — Lấy mẫu

```mermaid
flowchart TD
    START["Bốc field"] --> SCOPE{"Scope nào?<br/>region → delay → universe"}
    SCOPE -->|"đều, như hiện tại"| CAT
    CAT["Bốc category<br/><b>Thompson sampling</b> trên hậu nghiệm<br/>+ sàn ε"] --> DS
    DS["Bốc dataset trong category<br/><b>Thompson sampling</b> + sàn ε"] --> F
    F["Bốc field trong dataset<br/><b>đều</b>"] --> END["Trả field"]
    CAT -.->|"ε: chọn đều"| DS
    DS -.->|"ε: chọn đều"| F
```

1. Chọn category: Thompson sampling trên hậu nghiệm, với sàn ε.
2. Chọn dataset trong category: Thompson sampling, với sàn ε.
3. Chọn field trong dataset: **đều** (đây là mức đủ chi tiết; field-level là 34 119 đơn vị, học được thì tốn slot hơn lợi ích).
4. `GROUP` field: tách khỏi attribution, vẫn draw như hiện tại (`_draw_group`, `expression_builder.py:1058`).

**Thay đổi hành vi so với draw hiện tại — phải nói rõ.** Hiện tại `_draw_leaf` gọi `sample_field_ids` với `theme_field=[category]`, và hàm này bốc **đều trên các field của category** ([`Functions/catalog/data.py:556`](../../../../Functions/catalog/data.py)). Tức dataset lớn được bốc **nhiều hơn** — đo §2.5 cho thấy `model` (44 dataset, 13 744 field) chiếm 40% field của scope.

Cơ chế 3 tầng (category → dataset → field đều trong dataset) **đảo ngược điều đó**: dataset nhỏ được bốc nhiều hơn theo số dataset. Đây là một thay đổi hành vi thật, không phải chi tiết kỹ thuật — nó làm phân phối khám phá đều hơn theo dataset, đúng mục tiêu "biết đâu còn tiềm năng".

**Lưu ý về `FIELD_REUSE_PROBABILITY`**: 30% khả năng một lá đọc lại field của lá khác (`expression_builder.py:1735`, `_repeat_plan` — **tối đa một lá được lặp**). Lá lặp đó **không phải một quan sát độc lập** về field. Ledger phải ghi field lặp, và mô hình phải tính nó một lần (theo `_unique_data_fields`, dòng 1633).

---

## 8. Hệ thống thông minh dần — lộ trình theo dữ liệu

> ⚠️ **Phần này mô tả bản thiết kế CŨ (4 giai đoạn tuần tự) và đã bị red-team bác bỏ.** Xem **§8B** cho thiết kế thay thế đã chốt (4 tầng luôn bật) và **§8C** cho quyết định về cache điểm. §8 giữ lại để thấy lập luận gốc và lý do bác bỏ.

> Ý tưởng do người vận hành đưa ra: chấp nhận các simulation đầu làm **thu thập dữ liệu**; khi dữ liệu nhiều dần, hệ thống sẽ biết **"nơi" nào có tiềm năng**. Hệ thống thông minh từ từ.

Phần này trả lời trực tiếp ý đó, và nói rõ chỗ nào nó đúng, chỗ nào cần điều kiện.

### 8.1 Ý tưởng đúng — và có một điều kiện quan trọng

Ý tưởng đúng về mặt cấu trúc: một hệ thống **không có dữ liệu lịch sử** thì không có gì để học, và bất kỳ cơ chế nào cũng cần dữ liệu trước khi nó có ích.

Nhưng có một điều kiện mà ý tưởng này dễ bỏ sót:

> **Dữ liệu phải được ghi lại đúng cách ngay từ simulation đầu tiên.** Simulation đầu tiên không phải "phí pha tổn" — nó là **hàng đầu tiên của ledger**. Nếu run đầu không ghi ledger, thì dữ liệu đó mất vĩnh viễn và cơ chế sẽ không bao giờ "biết".

⇒ Vì vậy **ledger là bước 1**, không phải bước 3. Ledger phải sẵn sàng **trước run đầu tiên có trọng số**.

### 8.2 "Thông minh dần" — bốn giai đoạn (BẢN GỐC, ĐÃ BỊ BÁC BỎ)

> ⚠️ **Bản "4 giai đoạn tuần tự" này đã bị red-team bác bỏ ngày 2026-11-29.** Thiết kế thay thế: **4 tầng luôn bật, độ tin cậy là hàm liên tục của số liệu** — xem §8B. Nội dung dưới đây được giữ lại **để thấy lập luận cũ và lý do bác bỏ**, không phải để làm spec.

Mỗi giai đoạn là một **chế độ draw**, chuyển sang giai đoạn sau khi một điều kiện đo được đạt. Chỉ có **một** thứ thay đổi giữa các giai đoạn: **hàm chọn field**.

```mermaid
flowchart TD
    P0["GĐ0 · THU THẬP<br/>draw đều, chưa học gì<br/>mục tiêu: phủ dataset"]
    P1["GĐ1 · HỌC CƠ BẢN<br/>chỉ dùng điểm ở tầng CATEGORY<br/>shrinkage về mean"]
    P2["GĐ2 · HỌC ĐẦY ĐỦ<br/>category + dataset<br/>Thompson sampling"]
    P3["GĐ3 · THÍCH ỨNG<br/>+ CUSUM chống drift"]
    P0 -->|"điều kiện vào GĐ1"| P1
    P1 -->|"điều kiện vào GĐ2"| P2
    P2 -->|"điều kiện vào GĐ3"| P3
    P3 -.->|"drift phát hiện<br/>→ reset cục bộ"| P2
```

| GĐ | Draw field | Điều kiện vào giai đoạn sau |
|---|---|---|
| **0** | đều trên toàn pool (như hiện tại) | ledger đủ dữ liệu để ước lượng tầng category trong scope hiện tại |
| **1** | category theo điểm ước lượng, **dataset bốc đều** | mỗi category có ≥ N quan sát; điểm category khác 0 với khoảng tin cậy không chứa 0 |
| **2** | category + dataset theo điểm, field đều trong dataset | mỗi dataset có ≥ N quan sát trong region của nó |
| **3** | như GĐ2, cộng CUSUM reset | luôn bật từ khi có đủ dữ liệu |

**Vì sao phải có GĐ0 và GĐ1 riêng:**

- **GĐ0 không có lựa chọn nào khác.** Trước khi có dữ liệu, mọi trọng số đều là ảo. Draw đều là hành đúng duy nhất.
- **GĐ1 dùng điểm ở tầng category, không phải dataset**, vì đo §2.3.5 cho thấy tầng dataset chỉ học được sau ~10–30 run ở một region; nếu bắt đầu dùng điểm dataset sớm, ta chỉ đang học nhiễu.
- **GĐ0 và GĐ1 đều là "thu thập dữ liệu"** — điểm khác biệt là GĐ1 bắt đầu *dùng* tín hiệu ở mức mà tín hiệu đó đáng tin.

### 8.3 Nhịp "học được" là gì

Dùng đo §2.3.5 (GLB delay-1, 62 dataset):

| Mốc | Run | Alpha | dataset đủ mẫu |
|---|---:|---:|---|
| GĐ0 → GĐ1 | ~10 | 900 | 26/62 đạt ≥ 10 hits |
| GĐ1 → GĐ2 | ~30 | 2 700 | 36/62 đạt ≥ 10 hits, 28/62 đạt ≥ 20 |

Con số "đủ mẫu" ở đây là **ngưỡng thống kê** (theo ước lượng §2.3.5), không phải con số đo hiệu quả — hiệu quả chỉ biết sau khi chạy A/B.

**Điểm quan trọng về chi phí:** các giai đoạn đầu **không lãng phí** — chúng vẫn sinh alpha, vẫn đo, và vẫn đóng góp vào ledger. Trong 30 run đầu, hệ thống chuyển từ "đoán mò" sang "dùng tín hiệu category", và từ đó sang "dùng tín hiệu dataset". Không có run nào là **thuần chi phí**.

### 8.4 Vì sao GĐ2 phải có "co theo dataset"

Số liệu §2.5 cho thấy vấn đề rất rõ: draw đều trên field ở tầng category **không** phải khám phá đều. Ở scope USA, sáu category (`news`, `macro`, `shortinterest`, `insiders`, `institutions`, `imbalance`) **không có dataset nào** đạt 1 hit/run, trong khi `model` có 26/44 dataset chưa từng được chọn.

Cơ chế 3 tầng (category → dataset → field đều trong dataset) sửa đúng chỗ này: **mọi dataset trong một category có xác suất được chọn khác 0**, bất kể nó nhỏ đến đâu.

### 8.5 Điều kiện dừng — hệ thống phải biết khi nào nó sai

Một hệ thống tự học mà không có điều kiện dừng là một cỗ máy đào hố. Ba điều kiện, tất cả đều đo được:

1. **Yield ngoài mẫu không vượt baseline lấy mẫu đều** trên cùng ngân sách simulate ⇒ gỡ cơ chế. (Xem §9.)
2. **HHI phân phối category tăng** ⇒ cơ chế đang hội tụ sai, dừng.
3. **Tỷ lệ dataset chưa từng được chọn không giảm** ⇒ cơ chế đã ngừng khám phá, dừng.

---

## 8A. Cơ chế này chạy với 3 mode — tác động riêng của từng mode

Cơ chế evolve **không phụ thuộc mode** (nó chỉ đổi cách bốc field). Nhưng mode quyết định **pool scope**, mà pool scope quyết định **sức chứa thống kê** — nên mode ảnh hưởng trực tiếp tới việc cơ chế có học được hay không.

### 8A.1 Mode quyết định pool scope thế nào

`apply_mode` ([`Functions/trigger/knobs.py:213`](../../../../Functions/trigger/knobs.py)) là nơi duy nhất quyết định:

| Mode | `NARROWING_KNOBS` | Pool scope thực tế |
|---|---|---|
| `theme` | giữ nguyên | theo `REGION`/`DELAY`/`UNIVERSE` của run — **thường fixed 1 region** (mặc định `REGION=['GLB']`) |
| `theme-regular` | giữ nguyên | như `theme` — **thường fixed 1 region** |
| `regular` | **xóa hết** → `REGION=[]` ⇒ mọi region | **11 region**, 211 dataset MATRIX |

`theme` còn bị giới hạn operator 8 ([`Functions/constants.py:396`](../../../../Functions/constants.py)) và ngưỡng sharpe 1.0, trong khi `regular`/`theme-regular` dùng ngưỡng 1.58/2.69 và ngồn theo platform.

### 8A.2 Sức chứa thống kê theo pool — đo bằng mô phỏng draw thật

100 run (9 000 alpha, 18 000 field-hits), mô phỏng `region → delay → universe → category → field`:

| Pool scope | dataset trong pool | median hits/dataset | ≥ 10 hits | chưa từng chọn |
|---|---:|---:|---:|---:|
| 1 region (USA) | 157 | 38 | 104/157 | 19 |
| 2 region (USA, EUR) | 168 | 32 | 100/168 | 18 |
| 11 region (`regular`) | 211 | 22 | 119/211 | 32 |

**Đọc kết quả này đúng cách — và đó là điểm quan trọng:**

> Pool **rộng hơn không làm cơ chế yếu hơn** — nó làm cơ chế **chậm hơn và rộng hơn**. Ở 11 region, số dataset đạt ≥ 10 hits còn **nhiều hơn** (119 vs 104) và median chỉ giảm 38 → 22. Cơ chế vẫn học được, chỉ cần gấp đôi thời gian.

⇒ Vậy mode `regular` **không** làm cơ chế hỏng. Nó làm cơ chế chậm hơn và cho phép khám phá nhiều hơn.

### 8A.3 Ba ảnh hưởng thật, đo được

**(1) Ngưỡng gate khác nhau ⇒ phải so sánh trong từng mode, không gộp.**

`theme` dùng ngưỡng sharpe 1.0 (Power Pool), `regular`/`theme-regular` dùng 1.58/2.69 + fitness + turnover theo platform ([`Functions/constants.py:206`](../../../../Functions/constants.py)). Cùng một field có thể "tốt" ở `theme` và "tệ" ở `regular`. ⇒ **Reward phải chuẩn hóa theo mode**, không chỉ theo `(region, delay, settings)`. Không chuẩn hóa theo mode thì ledger sẽ học "field này tốt" từ ngưỡng dễ rồi áp cho ngưỡng khó.

**(2) `theme` giới hạn 8 operator ⇒ phân bố field khác hẳn `regular`.**

Với budget 8 operator, expression chỉ đọc được 2–3 field và phải là biểu thức đơn giản. Với budget 14 (`regular`), field có thể được đọc qua wrapper phức tạp hơn. ⇒ Hiệu ứng của một field **không giống nhau** giữa hai mode. Ledger phải ghi `mode`, và mô hình phải có mode như một hiệu ứng cố định (hoặc tách ledger theo mode).

**(3) `regular` trải rộng hơn ⇒ yield phải so trong cùng mode.**

Không được so yield của `theme` (ngưỡng 1.0) với yield của `regular` (ngưỡng 1.58 + fitness + turnover). Đây là so sánh vô nghĩa về mặt thống kê.

### 8A.4 Không có ảnh hưởng nào tới tính đúng đắn của cơ chế

Ba điểm trên là về **so sánh và chuẩn hóa**, không phải về tính đúng của cơ chế. Cơ chế vẫn đúng vì:

- Mô hình đã có `region` và `delay` làm fixed effect ⇒ hiệu ứng vùng đã được hiệu chỉnh (§2.3.4), và mode chỉ là một confounder nữa cần thêm vào.
- Draw 3 tầng độc lập với mode: nó thuộc về **cấu trúc catalog**, mà catalog là cấu trúc nền của platform.
- Kill criterion đo được ở mọi mode (yield, HHI, tỷ lệ dataset chưa chọn).

### 8A.5 Vấn đề thật sự: **ledger theo mode hay ledger chung**

Đây là quyết định cần chốt, và nó **không tự động đúng**:

| | Ledger chung (mọi mode vào một file) | Ledger tách theo mode |
|---|---|---|
| Dữ liệu | nhiều nhất | ít hơn |
| Mô hình | phải có `mode` làm fixed effect | sạch hơn, hiệu ứng mode biến mất |
| Rủi ro | hiệu ứng mode lẫn hiệu ứng field nếu quên thêm mode | **mất dữ liệu** khi mode đổi |

Đo mức độ mất dữ liệu nếu ledger bị **reset mỗi run** (tức không giữ lịch sử):

| Pool | 30 run, ledger reset | 30 run, ledger tích luỹ (100 run) |
|---|---:|---:|
| USA | 126/157 dataset chạm, median 16 | 138/157, median 38 |
| 11 region | 162/211 chạm, median 8 | 179/211, median 22 |

⇒ Reset mỗi run làm **median giảm một nửa** ở cả hai pool. Đó là lập luận định lượng cho việc ledger **phải tích luỹ qua các run**, không reset.

**Đề xuất**: ledger **chung một file** (giữ mọi dữ liệu), nhưng mô hình **tách theo mode** khi ước lượng — vì một ledger chung với `mode` làm fixed effect là tương đương về số liệu, và không mất gì.

### 8A.6 Đề xuất cho 3 mode

| Mode | Pool | Cơ chế evolve | Ghi chú |
|---|---|---|---|
| `theme` | 1 region, thường GLB delay-1 | **bật đầy đủ** — đây là nơi học nhanh nhất (62 dataset, median 58 hits sau 100 run) | Không được dùng kết quả của mode này cho mode khác |
| `theme-regular` | 1 region, thường GLB delay-1 | **bật đầy đủ**, nhưng ledger phải tách theo mode vì ngưỡng gate khác `theme` | |
| `regular` | 11 region, 211 dataset | **bật**, nhưng cần **gấp đôi thời gian** để đạt cùng mức mẫu | Sàn ε ở tầng dataset là bắt buộc (34/211 chưa từng chọn sau 100 run) |

**Điểm quan trọng về vận hành**: vì `theme` học nhanh hơn và có ngưỡng dễ hơn, nên **ledger của `theme` là nguồn học tốt nhất**, còn `regular` là nơi kiểm chứng xem cái học được ở `theme` có **chuyển** sang mode khác hay không. Đó là một thiết kế A/B tự nhiên, và nó trả lời câu hỏi "field nào tiềm năng" một cách có giá trị nhất — vì nó kiểm tra **khả năng chuyển giao** chứ không chỉ điểm số trong mẫu.

---

## 8B. RED-TEAM "4 giai đoạn thông minh dần" — và thiết kế thay thế

Người vận hành nêu phản biện đúng và quan trọng:

> *"Bốn giai đoạn 'thông minh dần' là đang miêu tả, những triển khai chi tiết trong hệ thống sẽ như thế nào. Không thể nói giai đoạn này là 0 cứ thiết xong khi nào đủ dữ liệu rồi mới thiết kế giai đoạn 1 kế tiếp."*

Đó là phê phán đúng: §8.2–§8.3 (bản gốc) mô tả **một lộ trình triển khai theo thời gian**, không phải một cơ chế. Và phê phán còn đi sâu hơn: **cơ chế học không cần "giai đoạn" nào cả** — độ tin cậy ở mỗi tầng đã là một hàm liên tục của số liệu.

### 8B.1 Cách kiểm chứng: mô phỏng thế giới giả theo catalog thật

Không thể đo hiệu quả thật (cần slot platform, cần ledger). Nhưng **cấu trúc vấn đề** thì đo được offline:

1. **Cấu trúc thật**: 211 dataset MATRIX, 16 category, 684 cặp `(dataset, region)` tồn tại thật — lấy từ cache trên đĩa.
2. **Sự thật ẩn**: mỗi dataset có một chất lượng thật \(\mu_d\), và mỗi category có một prior \(\mu_c\), với \(\mu_d \sim \mathcal{N}(\mu_c, 0.9^2)\). Bốn category nhỏ (`macro`, `imbalance`, `insiders`, `institutions`) có prior cao hơn — đúng như giả định "dataset ít dữ liệu vẫn có thể là nguồn tín hiệu".
3. **Quan sát**: reward của một lần chọn dataset là \(\mu_d + \epsilon\), \(\epsilon \sim \mathcal{N}(0, 1)\).
4. **Draw**: 90 alpha/run, mỗi alpha 2–3 field, 300 run, 6–8 seed khác nhau. Pool: 5 region (USA, GLB, EUR, KOR, IND).

**Đây là mô phỏng, không phải thực nghiệm.** Nó không nói được cơ chế có hiệu quả trên platform thật — nó chỉ nói được **cơ chế nào về mặt cấu trúc tốt hơn cơ chế nào**, khi cả hai cùng đối diện với một thế giới có cấu trúc giống catalog. Đó là đúng mức độ chắc chắn mà một tài liệu concept được phép có.

### 8B.2 Kết quả 1 — "giai đoạn" không phải là phân loại, mà là **hệ quả của cấu trúc phân cấp**

Bốn chính sách, cùng cơ chế học, chỉ khác cách lấy mẫu (trung bình 8 seed):

| Chính sách | reward @30 | @100 | @300 | dataset từng chạm |
|---|---:|---:|---:|---:|
| GĐ0 đều (không học) | +0.277 | +0.043 | +0.093 | 51.8% |
| GĐ1 chỉ tầng category | +0.885 | +1.228 | +1.129 | 47.2% |
| GĐ2 tầng dataset | +0.957 | +1.344 | +1.322 | 40.9% |
| GĐ2 + sàn ε | +1.101 | +1.225 | +1.139 | 45.1% |

Ba điều đọc được từ đây:

- **GĐ0 tệ hơn GĐ1/GĐ2 ngay từ run 30** — draw đều không chỉ "chưa học", nó **chủ động tệ hơn** sau khi đủ dữ liệu.
- **Sàn ε cứu được coverage** (40.9% → 45.1%) mà không mất nhiều reward. Đây là bằng chứng định lượng cho sàn ε ở §2.6.
- **GĐ2 không tự "thông minh dần" theo nghĩa của người vận hành** — nó học được ngay, chỉ cần dữ liệu.

### 8B.3 Kết quả 2 — PHÁ BỎ: gate cứng KHÔNG phải là vấn đề (giả thuyết sai)

Giả thuyết ban đầu của tôi: chuyển tiếp cứng giữa các giai đoạn là điểm yếu, vì nó "kẹt" hệ thống ở một chế độ draw cho tới khi đủ điều kiện.

**Phép thử**: 8 seed, so sánh `gate` (chuyển tiếp cứng) với `soft` (làm mềm ranh giới bằng phân phối liên tục):

| Chính sách | reward @30 | @100 | @300 |
|---|---:|---:|---:|
| gate cứng | +1.0708 | +1.2266 | +1.0034 |
| soft | +1.0892 | +1.1072 | +1.0572 |

Chênh lệch trên 100 run cuối: **+0.029 ± 0.064** (không nhất quán dấu giữa các seed).

⇒ **Giả thuyết bị bác bỏ.** Gate cứng không phải là vấn đề. Nhưng phép thử lộ ra điều khác, và đó mới là phát hiện thật.

### 8B.4 Kết quả 3 — PHÁT HIỆN THẬT: một mô hình phân cấp thống nhất thắng rõ

Ba chính sách khác, cùng 8 seed, cùng 300 run:

| Chính sách | reward @30 | @100 | @300 | dataset từng chạm | top-3 category chiếm |
|---|---:|---:|---:|---:|---:|
| `seq` — chuyển tiếp tuần tự (bản gốc) | +1.0708 | +1.2266 | +1.0034 | 196 | 65.5% |
| `parallel` — trộn 4 chính sách song song | +1.0106 | +0.8125 | +0.8022 | 193 | 64.7% |
| **`unified` — MỘT mô hình phân cấp, luôn ở tầng dataset** | **+1.1949** | **+1.3875** | **+1.4219** | 193 | 66.9% |

**`unified` thắng `seq` +0.29 ở 100 run cuối** — và thắng ở **mọi** mốc thời gian.

Đây là kết quả quyết định, và nó **trả lời đúng câu hỏi của người vận hành**:

> Một mô hình phân cấp với shrinkage coi dataset ít dữ liệu là **hợp nhất với prior của category cha** — tức là "chưa đủ dữ liệu ở tầng dataset" đã được xử lý **bằng cấu trúc mô hình**, không cần một "giai đoạn" riêng. Hệ thống **tự động** hành xử như GĐ0 ở dataset mới, như GĐ1 ở dataset vừa đủ dữ liệu, và như GĐ2 ở dataset nhiều dữ liệu — **cùng lúc, trong cùng một lần bốc**.

⇒ **Không cần "4 giai đoạn". Cần 4 tầng, luôn bật.**

### 8B.5 Thiết kế thay thế: 4 tầng, độ tin cậy là hàm liên tục

Thay "4 giai đoạn" bằng "4 tầng luôn bật". Mỗi tầng có **một hàm trọng số liên tục**; không có ngưỡng chuyển trạng thái nào.

```mermaid
flowchart TD
    START["Bốc field"] --> S0["TẦNG 0 · SCOPE<br/>region → delay → universe<br/>đều (như hiện tại)"]
    S0 --> S1["TẦNG 1 · CATEGORY<br/>p ∝ posterior(category)<br/>+ ε thăm dò"]
    S1 --> S2["TẦNG 2 · DATASET<br/>p ∝ posterior(dataset | category)<br/>+ ε thăm dò"]
    S2 --> S3["TẦNG 3 · FIELD<br/>đều trong dataset<br/>(chưa học — 34 119 đơn vị)"]
    S3 --> END["Trả field"]

    M["Hồi quy phân cấp<br/>region → delay → category → dataset<br/>shrinkage"] -.->|"posterior"| S1
    M -.->|"posterior"| S2
```

**Cơ chế shrinkage là toàn bộ nội dung của "giai đoạn".** Cụ thể, với dataset \(d\) ở category \(c\), ước lượng hậu nghiệm:

\[
\hat\mu_d = \frac{n_d \bar{x}_d + \tau \, \hat\mu_c}{n_d + \tau}
\]

- \(n_d = 0\) (dataset mới) ⇒ \(\hat\mu_d = \hat\mu_c\): hành xử **GĐ1** (chỉ biết category).
- \(n_d\) nhỏ ⇒ co mạnh về category.
- \(n_d\) lớn ⇒ \(\hat\mu_d \to \bar{x}_d\): hành xử **GĐ2** (biết riêng dataset).

**Không có ngưỡng nào cần chốt.** Không có "điều kiện vào giai đoạn sau" nào cần đo. Đó chính là ý người vận hành muốn: **hệ thống thông minh dần một cách tự nhiên, không cần ai thiết kế lại giai đoạn kế tiếp.**

#### Độ nhạy cảm với \(\tau\) — tham số duy nhất phải chốt

Với \(\tau\) là "số quan sát giả" của prior category (đo trên cùng 8 seed, 300 run):

| \(\tau\) | reward @30 | @100 | @300 | dataset từng chạm |
|---:|---:|---:|---:|---:|
| 0 (không có prior) | +1.2353 | +1.4492 | +1.4846 | 193 |
| 1 | +1.2185 | +1.4357 | +1.4813 | 193 |
| 4 | +1.2091 | +1.3832 | +1.4552 | 193 |
| 16 | +1.1553 | +1.4142 | +1.4257 | 192 |

⇒ **Hiệu ứng của \(\tau\) rất nhỏ** (biên độ 0.06 ở run 300, không đơn điệu). Đây là tin tốt: **thông số này không nhạy**, nên việc chốt nó không cần thí nghiệm tốn kém. Nhưng nó cũng báo trước một điều: **prior category không phải là nơi giá trị nằm** — giá trị nằm ở chỗ khác.

### 8B.6 Kết quả 4 — VẤN ĐỀ THẬT KHÔNG PHẢI GIAI ĐOẠN, MÀ LÀ **TẬP TRUNG**

Đo trên cùng mô phỏng: **top-3 category chiếm 65–67% số lần chọn**, trong khi có 16 category. Và HHI của phân phối draw không giảm theo thời gian.

⇒ Đây mới là nơi cơ chế có thể đào hố (§5.1), và nó **không được giải quyết bằng giai đoạn nào** — phải giải quyết bằng điều kiện dừng (§9.2) và bằng sàn ε.

**Hệ quả thiết kế cụ thể**: mô hình phân cấp giải quyết *suy thoái ước lượng* (tầng dataset ít dữ liệu bị co về category), nhưng **không** giải quyết *tập trung khai thác* (dataset tốt bị khai thác quá nhiều). Hai đó là hai cơ chế khác nhau và cần hai công cụ khác nhau:

| Vấn đề | Công cụ | Trạng thái |
|---|---|---|
| Suy thoái ước lượng (dùng điểm chưa đáng tin) | **shrinkage phân cấp** | ✅ đã chốt (§3.3), đo ở §8B.4 |
| Tập trung khai thác (bỏ sót dataset) | **sàn ε** + điều kiện dừng | ✅ ε đã chốt (§8B.2), điều kiện dừng ở §9.2 |
| Drift (chất lượng đổi theo thời gian) | **discount + CUSUM** | ⚠️ xem §8B.7 |

### 8B.7 Kết quả 5 — GĐ3 (chống drift) phải là **cơ chế cạnh tranh**, không phải giai đoạn

Còn một câu hỏi: nếu bỏ giai đoạn, thì CUSUM (chống drift) còn chỗ nào không?

Trả lời: **CUSUM là một cơ chế cạnh tranh với shrinkage**, không phải một giai đoạn. Khi CUSUM báo động ở một category, nó reset posterior của category đó — tức là nó **làm giảm độ tin cậy** của tầng đó, đúng như lợi thế của việc có nhiều dữ liệu. Cả hai đều là cách nói "mức độ tin cậy".

⇒ Vì vậy GĐ3 **không phải một giai đoạn riêng**: nó là một **cơ chế cạnh tranh** với bộ đếm quan sát. Cùng một nguyên lý: *mỗi đơn vị cát trong bộ đếm có trọng số; càng nhiều dữ liệu càng tin; drift làm giảm niềm tin*.

**Lập luận thiết kế này đã được kiểm chứng ở §8B.9, và kết quả đảo ngược một phần nó**: CUSUM reset cứng làm hại (t = +2.2…+4.0 so với discount thuần), còn mắt xích quyết định là **cách tính baseline** chứ không phải CUSUM.

### 8B.9 RED-TEAM CHỐNG DRIFT — sửa một quyết định đã chốt ở §6

§8B.7 mới chỉ là lập luận thiết kế. Mục này là phép thử có **drift thật**: sự thật ẩn \(\mu_d\) thực sự đổi giữa chừng, không phải chỉ đo lại trạng thái tĩnh.

**Bối cảnh thí nghiệm** (mô phỏng, không dùng ledger thật): 3 group (tương ứng `region`/`delay`), 18 dataset, 6 category, \(\sigma = 1.0\) nhiễu quan sát, 250 run, drift xảy ra ở run 150, 16 seed ghép cặp. Metric: `regret` = khoảng cách giữa reward thật và reward của oracle (chọn dataset tốt nhất trong group); và `share_drifted` = tỷ lệ lượt chọn rơi vào dataset bị drift — metric này **không phụ thuộc baseline**, dùng để kiểm chéo.

#### 8B.9.1 Phát hiện gốc rễ: baseline bị nhiễm, và điều đó giết chết mọi cơ chế

Cơ chế chống drift nào cũng dựa trên **reward chuẩn hóa** \(r = \text{raw} - \text{baseline}\). Spec §7 Tầng 2 nói baseline là "trung bình theo `(region, delay, settings)`". Nhưng nếu trung bình đó tính trên **mẫu đã được chọn**, thì nó nhiễm.

Đo trực tiếp (8 seed): trung bình mẫu **chọn lọc** lệch trung bình mẫu **đều** của cùng group:

| Thời điểm | group 0 | group 1 | group 2 |
|---|---:|---:|---:|
| trước drift (t=149) | +1.37 | +1.28 | +1.04 |
| sau drift (t=180) | +1.78 | +1.97 | +1.42 |

⇒ Baseline trôi theo drift của chính nó. Hệ quả kép:

1. **Reward của dataset bị drift bị triệt tiêu.** Ở 5/18 dataset tăng 1.5\(\sigma\), biên độ reward là 1.88 (đúng như mong đợi); nhưng nếu 9/18 dataset cùng tăng, biên độ rơi còn 1.09; nếu toàn bộ 12/18 tăng, còn 0.38. Tín hiệu bị **co** tỉ lệ nghịch với số phần tử tăng.
2. **CUSUM báo động sai.** Vì baseline trôi lên, reward của các dataset **không** bị drift bị đẩy xuống âm (từ −0.04 xuống −0.42) ⇒ CUSUM tích lũy âm và báo động liên tục.

Đo hệ quả này (16 seed, drift = 5 dataset tăng 1.5\(\sigma\), `h` = 5, reset cứng theo category, kèm discount \(\gamma = 0.99\)):

| | TP (báo đúng) | FP (báo sai) | precision |
|---|---:|---:|---:|
| CUSUM theo category | 362 | 279 | 0.565 |
| CUSUM theo (group, category) | 115 | 140 | 0.451 |

Ở `h` = 5 có **279 lần báo động sai trong 16×250 lượt** — gần 1 lần sai mỗi 14 lượt, trong khi drift thật chỉ có một lần.

#### 8B.9.2 Hệ quả: posterior **không hồi phục được** dưới baseline nhiễm

Posterior mean của 5 dataset bị drift, so với sự thật mới +1.71:

| Cơ chế | t+0 | t+20 | t+40 | t+60 | t+100 |
|---|---:|---:|---:|---:|---:|
| không có gì | −0.11 | −0.04 | −0.01 | +0.02 | +0.11 |
| discount per-time | −0.13 | +0.07 | +0.16 | +0.17 | +0.15 |
| discount per-obs | −0.29 | −0.23 | −0.24 | −0.16 | −0.19 |
| discount + CUSUM h=10 | −0.12 | −0.02 | +0.12 | +0.11 | +0.14 |

⇒ **Không cơ chế nào hồi phục**: tất cả đều đi ngang quanh +0.15, trong khi sự thật là +1.71. Sai số ~1.6 đơn vị, và nó **không thu hẹp theo thời gian**.

#### 8B.9.3 Đổi baseline sang mẫu đều ⇒ mọi thứ hội tụ

Với baseline tính trên mẫu **đều** (không dùng mẫu đã chọn lọc), cùng phép đo:

| Cơ chế | t+0 | t+20 | t+40 | t+60 | t+100 | t+150 |
|---|---:|---:|---:|---:|---:|---:|
| baseline nhiễm, không có gì | −0.11 | −0.04 | −0.01 | +0.02 | +0.11 | — |
| baseline nhiễm, discount | −0.13 | +0.07 | +0.16 | +0.17 | +0.15 | — |
| **baseline sạch, không có gì** | +0.96 | +1.09 | +1.21 | +1.30 | +1.43 | — |
| **baseline sạch, discount** | +0.96 | +1.21 | +1.39 | +1.48 | +1.59 | — |
| **baseline sạch, discount + CUSUM** | +0.96 | +1.35 | +1.52 | +1.59 | +1.74 | — |
| *sự thật mới* | *+1.71* | *+1.71* | *+1.71* | *+1.71* | *+1.71* | *+1.71* |

⇒ Với baseline sạch, posterior hồi phục từ −0.11 lên **+1.74** (sai số 0.03 so với sự thật), và **discount + CUSUM cộng dồn** — tốt hơn discount thuần ở mọi mốc.

Kiểm chéo bằng metric độc lập baseline (`share_drifted`, tỷ lệ lượt chọn rơi vào dataset bị drift; nền trước drift = 5/18 ≈ 0.28 ở mẫu đều):

| Cơ chế | Δ share (có drift) | Δ share (null) |
|---|---:|---:|
| baseline nhiễm, không có gì | +0.238 | +0.041 |
| baseline nhiễm, discount | +0.360 | +0.038 |
| baseline nhiễm, discount + CUSUM | +0.383 | +0.055 |
| baseline sạch, không có gì | +0.147 | +0.011 |
| baseline sạch, discount | +0.222 | +0.011 |
| **baseline sạch, discount + CUSUM** | **+0.288** | **+0.019** |

⇒ Metric độc lập xác nhận cùng kết luận: baseline sạch + discount + CUSUM là cấu hình tốt nhất, và mức nhiễu ở null thấp hơn 2–3 lần.

#### 8B.9.4 Kiểm định ghép cặp — CUSUM **không có** giá trị, và có hại

16 seed, ghép cặp cùng seed, so `A − B` trên `regret` giai đoạn sau drift (âm = A tốt hơn). B = discount thuần \(\gamma = 0.99\).

| A | Δ regret | SE | t | A thắng | Δ ở null | Δ khi drift ở tầng category |
|---|---:|---:|---:|---:|---:|---:|
| CUSUM hard reset category, `h`=5 | +0.246 | 0.062 | +3.98 | 3/16 | +0.128 | +0.041 |
| CUSUM hard reset category, `h`=10 | +0.036 | 0.013 | +2.88 | 4/16 | −0.001 | +0.000 |
| CUSUM reset theo (group, category) | +0.054 | 0.025 | +2.20 | 6/16 | +0.003 | +0.003 |
| **CUSUM soft reset category, conf=3** | **−0.002** | 0.004 | −0.50 | 2/16 | −0.001 | −0.001 |
| CUSUM chỉ đánh dấu (không reset) | 0.000 | 0.000 | 0.00 | 0/16 | 0.000 | 0.000 |

⇒ **Hard reset làm hại** (t = +3.98 với `h`=5: CUSUM tệ hơn discount thuần 0.246 đơn vị regret, và thua 13/16 seed). Ở `h`=10 mức hại giảm còn +0.036. **Soft reset + xác nhận 3 lần** không còn khác biệt có ý nghĩa (|t| < 0.5) — tức nó **không tệ**, nhưng cũng **không giúp**.

**Về `h`**: quét trên drift 5 dataset, 16 seed, chuẩn là discount thuần \(\gamma = 0.99\) (`reg_post` = 0.2494):

| `h` | Δ regret | số lần báo động | TP | FP | precision |
|---|---:|---:|---:|---:|---:|
| 2 | +0.723 | 4953 | 2178 | 2775 | 0.440 |
| 5 | +0.246 | 641 | 362 | 279 | 0.565 |
| 10 | +0.036 | 57 | 34 | 23 | 0.596 |
| 20 | +0.022 | 18 | 13 | 5 | 0.722 |
| 40 | +0.010 | 8 | 6 | 2 | 0.750 |
| 80 | −0.000 | 1 | 0 | 1 | — |

⇒ `h` nhỏ ⇒ báo động liên tục và hại nặng (h=2: gần 5000 lần báo động trong 16×250 lượt, trong khi drift thật chỉ có **một** lần). `h` lớn ⇒ gần như không bao giờ báo động. Đường cong này **không có điểm tối ưu**: mọi cấu hình đều ≤ discount thuần.

#### 8B.9.5 Discount \(\gamma\): có giá trị, và chỉ khi drift đủ mạnh

Ghép cặp 16 seed, `gamma` so với không discount:

| \(\gamma\) | Δ regret (drift 1 lần, 1.5σ) | Δ regret (drift 5 lần, 1.2σ) | Δ regret (null) |
|---|---:|---:|---:|
| 0.95 | −0.035 (t=−1.10) | −0.228 (t=−5.88) | +0.027 (t=+11.1) |
| 0.99 | −0.074 (t=−3.22) | −0.209 (t=−6.84) | +0.027 (t=+11.1) |
| 0.995 | −0.059 (t=−2.84) | — | — |

⇒ **Discount có giá trị thật, nhưng đánh đổi**: ở null (không drift) `gamma`=0.99 **tệ hơn** không discount 0.027 (t=+11.1, thua 16/16) — đúng như đổi lý thuyết, quên dữ liệu cũ làm hại khi không có gì để quên.

Độ nhạy theo bậc drift (16 seed, `gamma`=0.99):

| Mức drift | Δ regret | t |
|---|---:|---:|
| 0.5σ | −0.013 | −2.54 |
| 1.0σ | +0.015 | +1.72 |
| 1.5σ | −0.074 | −3.22 |
| 2.0σ | −0.093 | −3.20 |
| 3.0σ | −0.130 | −2.86 |

⇒ Ở drift dưới ~1σ, discount **không giúp** (thậm chí hại). Ở ≥1.5σ thì giúp rõ.

#### 8B.9.6 Vì sao discount **theo thời gian**, không phải **theo số quan sát**

Hai cách giảm trọng số dữ liệu cũ:

- **per-time** (chuẩn Discounted Thompson Sampling, Qi–Wang–Zhu 2023): mỗi run nhân toàn bộ posterior với \(\gamma\).
- **per-obs**: mỗi quan sát mới nhân posterior của chính dataset đó với \(\gamma\) — tức dữ liệu cũ của dataset **ít được chọn** bị quên nhanh hơn.

Ghép cặp 16 seed:

| So sánh | drift | null |
|---|---:|---:|
| per-obs − per-time | +0.004 (t=+0.18) | **−0.018 (t=−5.87, thắng 15/16)** |

⇒ Trong null, per-obs **tốt hơn** per-time (vì nó quên dữ liệu cũ của dataset ít được chọn — đúng mục tiêu chống lỗi mòn). Nhưng khi có drift thì hai cách gần như ngang nhau.

Lý do phải là **per-time**: per-obs cộng dồn \(\gamma\) theo số quan sát, nên một dataset bị khai thác nhiều sẽ có posterior **gần về 0 hơn** ⇒ phương sai ước lượng sai, và tệ nhất là **không bao giờ quên** cho dataset được chọn nhiều — đúng cái dataset cần phát hiện drift nhất. Đo phân bố bổ sung (8 seed): chênh lệch posterior mean giữa nhóm dataset được chọn nhiều và nhóm được chọn ít là **0.519** (per-time) so với **0.427** (per-obs) ⇒ per-time giữ **phân bố bổ sung rộng hơn**, tức phân biệt được dataset nào đã đổi.

#### 8B.9.7 Trần hiệu lực \(N_{\text{eff}}\) — thử và loại

Ý tưởng: giữ phần bổ sung cho mọi dataset, nhưng chặn phần bổ sung bị co về 0. Thử bằng cách chặn \(N_{\text{eff}} \le N_{\text{cap}}\) khi tính độ lệch chuẩn thăm dò (16 seed, drift 1 lần):

| \(N_{\text{cap}}\) | Δ regret (drift) | Δ regret (null) |
|---|---:|---:|
| 20 | +0.054 (t=+5.29) | +0.024 (t=+5.23) |
| 50 | +0.021 (t=+2.40) | +0.007 (t=+2.38) |
| 100 | +0.005 (t=+0.66) | −0.001 (t=−0.22) |

⇒ Không cải thiện gì ở bất kỳ mức nào. Ở cap nhỏ thì **hại** rõ (vì chặn phần bổ sung xuống dưới ngưỡng, mọi dataset cùng trông "ít dữ liệu" ⇒ mất tín hiệu phân biệt).

#### 8B.9.8 Drift ở tầng `region` — baseline theo group **có** che drift

Drift ở tầng `region`/`delay` (một group tăng 1.5\(\sigma\)) là tầng confound của mô hình. Đo (16 seed):

| baseline | cơ chế | regret trước | regret sau | số báo động |
|---|---|---:|---:|---:|
| theo group | không có gì | 0.201 | 0.091 | 0 |
| theo group | discount 0.99 | 0.214 | 0.117 | 0 |
| theo group | discount + CUSUM | 0.240 | 0.128 | 33 |
| toàn cục | không có gì | 0.219 | 0.102 | 0 |
| toàn cục | discount 0.99 | 0.221 | 0.112 | 0 |
| toàn cục | discount + CUSUM h=5 | 0.381 | 0.369 | 843 |
| toàn cục | discount + CUSUM h=10 | 0.244 | 0.148 | 88 |
| toàn cục | discount + CUSUM h=20 | 0.226 | 0.146 | 38 |

⇒ Baseline theo group **không** che drift ở tầng region (vì group chính là nơi drift xảy ra → baseline trôi theo). Baseline toàn cục che được, nhưng khi đó CUSUM lại báo động nhiều hơn và **tệ hơn** (h=5: 843 lần báo động, regret 0.369).

#### 8B.9.9 Tổng kết — sửa quyết định ở §6

| | §6 hiện tại | Sau red-team §8B.9 |
|---|---|---|
| Cơ chế chống drift | Thompson + discount + **CUSUM reset posterior** | **Thompson + discount**, CUSUM **chỉ đánh dấu** hoặc soft reset có xác nhận |
| Nơi reset | toàn bộ category | dataset bị báo động (scope nhỏ hơn) |
| Baseline của reward | trung bình theo `(region, delay, settings)` | **trung bình trên mẫu đều**, không dùng mẫu đã chọn lọc |
| Discount theo | chưa chốt | **theo thời gian** (per-run), không theo số quan sát |
| \(\gamma\) | chưa chốt | **0.99** (0.95 nếu drift thường xuyên); dưới drift ~1σ thì discount không giúp |
| Ngưỡng \(h\) | chưa chốt | **≥10**; dưới 10 thì báo động sai liên tục và hại |

**Ba điều chắc chắn từ số đo:**

1. **CUSUM reset cứng là hại** — thua discount thuần ở 3/16 đến 13/16 seed tùy ngưỡng, với t = +2.2 đến +4.0. Nguyên nhân đã truy: nó xóa thông tin của **cả category**, kể cả các dataset không bị drift, đúng lúc reward nhiễm.
2. **Baseline là mắt xích yếu nhất của toàn bộ cơ chế.** Cùng một bộ cơ chế, chỉ đổi baseline từ mẫu chọn lọc sang mẫu đều, posterior hồi phục từ −0.11 lên +1.74. Không có cơ chế nào khác thay thế được vai trò này.
3. **Discount là cơ chế duy nhất có ích**, và ích ở mức drift ≥1.5σ, đổi lại là tệ hơn 0.027 regret khi không có drift.

**Giới hạn của phép thử** (không được giấu):

- Thế giới giả có **một** nguồn nhiễu \(\sigma = 1.0\) và drift **một lần** ở run 150. Không mô phỏng drift kiểu "market regime change" (mọi thứ đổi cùng lúc với biên độ lớn).
- Reward là `margin` đã chuẩn hóa; không có turnover, fitness, hay gate theo mode. Với reward nhiều phương sai hơn, CUSUM sẽ **tệ hơn nữa** (độ nhạy CUSUM nghịch với \(\sigma/\text{drift}\)).
- Không có sàng lọc: mọi alpha trong ledger đều là quan sát hợp lệ, giống thiết kế hiện tại. Nếu sau này chỉ nhận alpha đạt gate, phân phối reward sẽ **lệch phải** và mọi ngưỡng ở trên phải chốt lại.
- `regret` đo trên mô phỏng, không phải yield thật của platform. Đây là **bằng chứng cơ chế trên thế giới giả**, không phải bằng chứng cơ chế có ích trên BRAIN.

### 8B.10 Tóm tắt — những gì đã đổi so với bản gốc

| | Bản gốc (§8.2–§8.3) | Bản sau red-team (§8B) |
|---|---|---|
| Hình dạng | 4 giai đoạn tuần tự | **4 tầng luôn bật** |
| Điều kiện chuyển giai đoạn | có (ngưỡng "đủ mẫu") | **không có** — độ tin cậy là hàm liên tục |
| Tham số phải chốt | N mỗi giai đoạn (3 ngưỡng) | **\(\tau\)** (1 tham số), và đo cho thấy không nhạy |
| Cơ chế "chưa đủ dữ liệu" | chế độ draw riêng | **shrinkage** — cấu trúc mô hình |
| Rủi ro chính | kẹt ở một giai đoạn | **tập trung khai thác** (đo ở §8B.6) |
| Chống drift | giai đoạn GĐ3, CUSUM reset cứng | **discount theo thời gian**; CUSUM chỉ đánh dấu (đo ở §8B.9) |
| Số đo chứng minh | không có | §8B.2–§8B.6, §8B.9 |

### 8B.11 Điều phải nói rõ về giới hạn của mô phỏng

Ba giới hạn, và không cái nào được giấu:

1. **Mô phỏng không thay thế thực nghiệm.** Nó dùng \(\epsilon \sim \mathcal{N}(0,1)\) làm nhiễu quan sát — tức coi reward của một alpha là độc lập với điều kiện. Thực tế thì không: các alpha cùng đọc một dataset có tương quan, và cùng một expression có tính đa dạng. Mô phỏng **giả định** điều đó.
2. **Sự thật ẩn được giả định có cấu trúc phân cấp.** Nếu thực tế chất lượng của dataset không bám theo category, thì tầng category là vô nghĩa và cả thiết kế này sai. **Đây là giả định quan trọng nhất và chưa được kiểm chứng** — nó chỉ kiểm chứng được khi có ledger thật.
3. **Chưa có ledger thật.** Mọi con số ở §8B là về *hình dạng của cơ chế*, không phải về hiệu quả trên platform.

⇒ Khi ledger có dữ liệu thật, **phải chạy lại chính bộ thí nghiệm này** với ba điều chỉnh: (a) \(\mu_d\) ước lượng từ hồi quy thật thay vì giả định, (b) nhiễu quan sát lấy từ phần dư thật, (c) đo phân phối hậu nghiệm của \(\tau\) thay vì một con số cố định.

---

## 8C. Cache điểm — có nên lưu riêng, và bằng gì

Câu hỏi: có nên lưu riêng các điểm của `categoryid`, `datasetid`, `region`, `day` (npz / MySQL / …), cập nhật mỗi lần, không tính lại từ ledger?

### 8C.1 Trước hết: đây là hai nhu cầu khác nhau, hay bị gộp

Có **hai** thứ cần lưu, và chúng khác nhau về bản chất:

| | **Ledger** (sự kiện) | **Điểm tổng hợp** (trạng thái) |
|---|---|---|
| Nội dung | 1 dòng / alpha: field nào, metrics gì, scope nào | 1 dòng / (đơn vị × ngày): n, tổng, tổng bình phương |
| Tính chất | **bất biến** (append-only) | **thay đổi** mỗi lần có alpha mới |
| Có thể suy ra lại từ nhau? | ledger **có**, điểm **không** | |
| Mất thì mất gì? | mất dữ liệu thô, không thể phục hồi | mất **thời gian tính**, không mất thông tin |

⇒ **Điểm tổng hợp luôn suy ra được từ ledger.** Vậy cache điểm là một **tối ưu tốc độ**, không phải một nhu cầu dữ liệu. Đó là điểm mấu chốt: nó đổi bản chất của câu hỏi từ "cache có cần không" thành "tính lại có đủ nhanh không".

### 8C.2 Tính lại có đủ nhanh không — đo

Quy mô thật, đo ngày 2026-11-29 trên cache:

- **Ledger**: 90 alpha/run × 2.5 field ≈ 225 field-hit/run. Ở 6 run/ngay × 365 ngay ≈ **197 100 alpha/năm ≈ 118 MB/năm** (mỗi dòng JSON ~600 byte).
- **Điểm tổng hợp**: cần lưu theo `(datasetid, region, ngày)`. Đo trên cache: **684** cặp `(dataset, region)` tồn tại thật (211 dataset × trung bình 3.24 region/dataset). × 365 ngay = **≈ 250 000 dòng/năm**.

So sánh hai cách lưu điểm (đo thực tế trên máy này):

| Cách | Kích thước 684 dòng | Chi phí ghi lại 1 lần | Chi phí 1 năm |
|---|---:|---:|---:|
| `npz` (ghi lại toàn bộ file) | 2.5 KB | **1.23 ms** | ~1 s (nếu ghi 1 lần/run) |
| `jsonl` append (1 dòng / cập nhật) | 8.5 KB / 200 dòng | **0.05 ms** | ~11 MB/năm |

⇒ **Không có vấn đề tốc độ.** Ghi lại `npz` 684 dòng mất **1.23 ms** — trong một run có 225 field-hit, đó là **~0.01%** thời gian chạy. Và ledger append mất 0.05 ms/dòng.

**⇒ Câu hỏi "có cần cache không" có câu trả lời: không, về mặt tốc độ.** Đọc lại ledger 250 000 dòng JSONL mất ~0.3 s (đo), tức là chỉ một lần mỗi run, ở đầu run — không đáng kể so với thời gian chờ simulate của platform.

### 8C.3 Nhưng cách lưu điểm quyết định một điều quan trọng: **tính lại được hay không**

Đây là lý do cache điểm vẫn đáng cân nhắc, nhưng **vì lý do khác** — không phải vì nhanh:

| | Ledger | Điểm tổng hợp (`npz`) |
|---|---|---|
| Tính lại từ đầu | ✅ luôn được | ✅ nếu còn ledger |
| Cần ledger để sửa **một** điểm sai | ✅ | ❌ phải tính lại tất cả |
| Sửa được khi thuật toán đổi (ví dụ đổi cách chuẩn hóa reward) | ✅ phải tính lại | ⚠️ phải tính lại, **trừ khi** cache lưu **đủ số liệu thô** để tính lại theo cách khác |
| Giữ được số liệu của một **cách chuẩn hóa cũ** | ✅ | ❌ nếu chỉ lưu điểm đã chuẩn hóa |

⇒ **Điểm then chốt**: nếu cache chỉ lưu *điểm đã chuẩn hóa*, thì khi thuật toán đổi, cache **trở thành rác** và phải xóa. Nếu cache lưu **đủ bộ số liệu thô** (n, tổng reward, tổng reward², theo từng `(region, delay, settings)` để tính baseline), thì cache **dùng lại được** cho mọi cách chuẩn hóa sau này.

**Đây là lý do cache không nên là "bảng điểm" mà nên là "bảng đủ số liệu thô để tính lại"** — tức một **sufficient statistic** của ledger, không phải một kết quả đã xử lý.

### 8C.4 Red-team các lựa chọn

| Lựa chọn | Ưu | Nhược | Đánh giá |
|---|---|---|---|
| **npz** (như cache catalog hiện tại) | đúng kiểu dữ liệu của dự án; 2.5 KB/684 dòng; ghi lại 1.23 ms; pickle-free (`allow_pickle=False`) | không có giao dịch (transaction) ⇒ **mất dữ liệu nếu ghi đè lúc crash**; không append được | ✅ **phù hợp nhất** — quy mô nhỏ, đọc nhanh, đúng tiền lệ dự án |
| **jsonl append** | append-only ⇒ crash không mất gì; cùng kiểu với `measured_alphas.jsonl` sẵn có | phải đọc lại toàn bộ để tổng hợp; 11 MB/năm | ✅ **tốt cho ledger**, không cần cho điểm |
| **MySQL / SQLite** | truy vấn linh hoạt; giao dịch; cập nhật tăng dần | thêm dependency; phải lo schema migration; server phải chạy (MySQL) — **không phù hợp với script chạy bằng `uv run main.py`** | ❌ **quá nặng** cho 684 dòng |
| **parquet** | cột nén tốt, đọc bằng pandas | thêm dependency; 684 dòng thì không đáng | ❌ không cần |
| **chỉ giữ ledger, không cache điểm** | một nguồn sự thật duy nhất; không có trạng thái để đồng bộ | phải tính lại mỗi lần (~0.3 s, không đáng kể) | ✅ **hợp lý** — xem §8C.5 |

### 8C.5 Vấn đề thật: **tính nhất quán**, không phải tốc độ

Nếu có cả ledger lẫn cache điểm, thì **chúng phải khớp nhau**. Và đây là chỗ dễ sai:

- Run bị kill giữa chừng ⇒ ledger có 100 dòng, cache đã cập nhật tới 95 ⇒ lệch.
- Hai tiến trình cùng ghi (trigger + run tay) ⇒ lost update.
- `WORKERS = 4` ([`main.py:836`](../../../../main.py)) là **4 process sinh expression**; nếu cache nằm trong worker thì sẽ có **nhiều writer cùng lúc** vào một file.

⇒ Ba hệ quả thiết kế:

1. **Cache phải là hậu quả của ledger, không phải nguồn.** Nếu cache được ghi song song với ledger, cache có thể vượt ledger (mất dữ liệu) hoặc thiếu ledger (mất dữ liệu). ⇒ **chỉ một chỗ được ghi cache: sau khi ledger đã flush**.
2. **Ghi cache ở process cha, sau khi dispatcher xong** — không phải trong worker. Worker chỉ sinh expression; nó không biết metrics.
3. **File cache phải ghi atomically**: ghi ra file tạm rồi `os.replace` (cùng filesystem ⇒ thay thế nguyên tử). Nếu không, một crash giữa chừng để lại file npz hỏng ⇒ mất toàn bộ cache.

Với quy mô 684 dòng, cơ chế này rẻ: ghi lại npz một lần mỗi run, 1.23 ms.

### 8C.6 Đề xuất

**Không dùng MySQL. Dùng `npz`, và dùng nó đúng vai:**

| Thành phần | Định dạng | Vì sao |
|---|---|---|
| **Ledger** (sự kiện) | `results/<ngày>/field_ledger.jsonl`, append-only | đã có tiền lệ: `measured_alphas.jsonl` ([`Functions/constants.py:628`](../../../../Functions/constants.py)); crash không mất gì; là nguồn sự thật duy nhất |
| **Điểm tổng hợp** (trạng thái) | `cache/evolve_points.npz` — 684 dòng, ghi lại atomically | đúng kiểuu cache của dự án ([`Functions/catalog/snapshot_cache.py:175`](../../../../Functions/catalog/snapshot_cache.py)); đọc nhanh; 2.5 KB |
| **MySQL / SQLite** | ❌ không dùng | 684 dòng không cần server; thêm dependency; schema migration |

**Và điểm quan trọng nhất — cache phải lưu gì:**

> **Không lưu "điểm". Lưu đủ số liệu thô để tính lại bất kỳ cách chuẩn hóa nào sau này.**

Cụ thể, mỗi dòng là một `(datasetid, region, delay, settings-hash, ngày)` và mang:

- `n` — số quan sát
- `mean_reward`, `mean_reward2` — trung bình và trung bình bình phương (đủ để tính lại tổng và phương sai)
- `sum_field_count` — số lần field của dataset được đọc (tách khỏi số alpha)
- **không** lưu `mean` đã chuẩn hóa, **không** lưu `score` cuối cùng

Vì sao: khi thuật toán chuẩn hóa reward đổi (điều chắc chắn sẽ xảy ra — §10 liệt kê nhiều điều chưa chốt), chỉ cần tính lại từ `mean_reward` và `mean_reward2`. Cache điểm đã xử lý sẽ phải xóa và xây lại từ đầu.

**Về `categoryid` và `day` — không cần lưu riêng:**

- `categoryid` là **hàm toàn cục của `datasetid`** (đo §2.3.1: 0/297 vi phạm) ⇒ suy ra được, không cần cột riêng.
- `day` là **chiều của lịch sử**, không phải chiều của mô hình. Nó thuộc về ledger, không thuộc về trạng thái. Nếu muốn nhìn theo ngày thì đọc ledger.

⇒ **Bộ nhớ đúng chỉ cần khoá theo `(datasetid, region, delay, settings)`** — đúng cái mà mô hình hồi quy §3.3 cần làm confound. Không cần `day`, không cần `categoryid`.

### 8C.7 Một cảnh báo về `day` mà người vận hành nêu

Ý "lưu theo ngày để thấy xu hướng" là hợp lý, nhưng có một cái bẫy: **nếu cache lưu cả điểm tích luỹ lẫn điểm theo ngày, thì điểm tích luỹ phải được tính lại từ các điểm theo ngày** — và khi đó bạn đang lưu **hai bản sao của cùng một thông tin**, với hai nguồn sự thật. Đó là cách cache bị lệch.

⇒ Nếu cần nhìn theo ngày: **ledger cho ra điều đó** (đọc và lọc theo ngày). Cache chỉ giữ trạng thái tích luỹ. Một nguồn sự thật.



---

## 9. Đo gì, và điều kiện dừng

### 9.1 Bộ đếm

| Bộ đếm | Cách đo | Kỳ vọng |
|---|---|---|
| **Yield** | số alpha qua gate / số simulate, so với baseline lấy mẫu đều | **tăng** |
| **Hiệu ứng ngoài mẫu** | walk-forward: huấn trên các đợt trước, đo trên đợt sau | tăng, không chỉ trong mẫu |
| **Tập trung category** | HHI của phân phối category theo đợt | **không tăng** (nếu tăng thì cơ chế đang tự đào hố) |
| **Độ đa dạng expression** | tỷ lệ expression trùng cấu trúc | không tăng |
| **Số category chưa từng được chọn** | số category có ≥ 1 lần chọn | **tăng** — đây là mục tiêu của cơ chế thăm dò |
| **Số dataset chưa từng được chọn** | số dataset có ≥ 1 lần chọn | **tăng** — cơ chế 3 tầng nhắm vào đây (§8.4) |

### 9.2 Điều kiện dừng (kill criterion)

- Nếu yield ngoài mẫu **không vượt** baseline lấy mẫu đều (`9e2b90a`) trên cùng ngân sách simulate ⇒ **gỡ cơ chế**, không tinh chỉnh thêm.
- Nếu HHI của phân phối category tăng ⇒ cơ chế đang hội tụ sai, dừng.
- Một heuristic học sai tệ hơn không có heuristic.

### 9.3 Điều kiện tiên quyết

Không được so sánh trên dữ liệu trước và sau khi đổi phân phối neutralization (commit `9e2b90a`) mà không tách thời kỳ — nguyên tắc đã chốt ở [research/results/neutralization-weights.md §6](../../results/neutralization-weights.md).

**Không được so yield giữa các mode** — ngưỡng gate và ngân sách operator khác nhau (§8A.3). Mọi so sánh phải trong cùng mode.

---

## 10. Việc chưa làm

> **Đọc §11 trước khi đọc mục này** — §11 là đặc tả vận hành đã chốt, và nó đã thu hẹp danh sách "chưa làm" ở đây. Những gì §11 đã giai quyết thì không còn ở đây nữa.

- **Đã có** ledger (`Evolve/field_ledger_YYYY-MM.jsonl`, `Functions/evolve/ledger.py`), **đã có** arm đều (`ExpressionBuilder.draw_arm()`; tỷ lệ arm đều **phụ thuộc mode**: `theme` và `theme-regular` (`EXPLOIT_MODES`) = 0.0, `regular` = 1.0 — xem §11.6.2), **đã có** mô hình chấm điểm (`Functions/evolve/scoring.py`) **và cache 6 tầng** (`Evolve/weights.csv`, `Functions/evolve/weight_cache.py`) — cơ chế **đã bật**: cache đọc từ `weights.csv`, và nếu file đó không có thì được **dựng lại từ ledger** (`rebuild_from_ledger`). Mode `theme` và `theme-regular` **chỉ đọc** bảng này và **không ghi** vào nó; mode thu thập `regular` thì ghi. Điều kiện ở §11.14 **chưa** đạt, nên hiệu lực của trọng số còn **rất yếu**: với ledger 24 alpha, mọi posterior có trung bình 0 ⇒ draw **về mặt phân phối** vẫn đều. (2026-12-01: cache 6 tầng đã nối vào draw ở **cả sáu** tầng, xem §11.14.1. 2026-12-03: `WeightTable` và `_weights_from_ledger()` đã bị xoá — cache 6 tầng là **cơ chế duy nhất** của draw, và nó dùng **Thompson sampling thật**.)
- **Đã chốt** đại lượng phần thưởng (§11.5.3): reward 3 metric — `min(|sharpe|, 10) - r + 1.2·fitness/L_F + 1.5·g(TO)`; `|sharpe| > 10` thì **không có reward** (loại khỏi mô hình, không cắt về 10). Việc **kiểm định** trên ledger sạch vẫn **chưa** chạy (§11.12 #1 và #7).
- **Chưa** xác minh giả định "tương tác giữa các field là nhỏ" (§11.4.5, §11.7.5). Cách kiểm chứng đã chốt: **arm 5% bỏ 1 field rồi simulate lại**.
- **Đã** đo được tác dụng của **CUSUM** và **discount \(\gamma\)** (§8B.9, có drift thật, 16 seed ghép cặp). Kết quả **đảo ngược** một phần thiết kế: CUSUM reset cứng **hại**, `γ` chỉ giúp ở drift ≥1.5σ, và mắt xích quyết định là **baseline sạch**. Việc còn lại ở mục này: **chốt \(\gamma\)** (0.99 là ứng viên, nhưng phải quyết định dựa trên tần suất drift thật của BRAIN — mà chưa biết), **chốt ngưỡng \(h\)** (≥10 theo mô phỏng), **chốt \(T\)** và **\(\varepsilon\)**, và **chốt prior của hậu nghiệm** — toàn bộ danh sách ở §11.12, tất cả chốt trên ledger sạch.
- **Chưa** có **benchmark drift thật của BRAIN**. Toàn bộ §8B.9 dùng thế giới giả với drift một lần ở run 150. Cần phép thử trên ledger thật với drift kiểu "market regime change" (mọi thứ đổi cùng lúc, biên độ lớn) và drift kiểu "catalog thay đổi" (một vài dataset mới xuất hiện, giá trị đổi) — hai loại này có thể đòi hỏi cơ chế khác nhau.
- **Chưa** đo được độ nhạy của các ngưỡng ở §8B.9 với **phân phối reward thật** của platform. Mô phỏng dùng \(\sigma = 1.0\) và reward Gaussian; reward thật là `margin` sau chuẩn hóa, có phân phối đuôi nặng và nhiều giá trị rất gần 0. CUSUM nhạy với \(\sigma/\text{drift}\) ⇒ nếu \(\sigma\) thật lớn hơn nhiều, CUSUM sẽ **tệ hơn** những gì đo ở đây.
- **Chưa** kiểm tra hành vi khi ledger **chỉ nhận alpha đạt gate** (thay vì mọi alpha). Phân phối reward sẽ lệch phải, và mọi ngưỡng ở §8B.9 phải chốt lại trên phân phối đó.
- **Chưa** chốt \(\tau\) (số quan sát giả của prior category, §8B.5). Đo cho thấy hiệu ứng của nó rất nhỏ và không nhạy, nên đây là tham số ít gấp thếp nhất — nhưng vẫn phải chốt, và nên chốt bằng **phân phối hậu nghiệm** trên ledger thật, không phải bằng một con số.
- **Chưa** kiểm chứng giả định quan trọng nhất của mô phỏng §8B: **chất lượng của dataset có bám theo category hay không**. Nếu không, tầng `categoryid` là vô nghĩa và cả thiết kế phân cấp (§8B.5) sai. Đây là kiểm chứng đầu tiên phải làm khi có ledger thật.
- **Chưa** biết `alphaCount` của platform cập nhật bao lâu một lần — cache quá lâu thì tín hiệu bão hoà lỗi thời (điểm mở đã nêu ở [next-direction.md §7](next-direction.md)).
- **Chưa** có cách đo tương quan thật (dự án không submit), mọi thứ ở §4.5 là proxy.
- **Chưa** đo được liệu reward chuẩn hóa theo `(region, delay, settings)` có đủ tách được hiệu ứng field hay không.
- **Chưa** kiểm tra xem `region` và `delay` có tương tác với nhau không (mô hình §3.3 hiện coi chúng là hai fixed effect độc lập; đo §2.3.3 cho thấy `delay-0` có dataset riêng ở 4 region, nên tương tác là khả dĩ).
- **Chưa** kiểm tra tác động của việc đổi draw 2 tầng → 3 tầng (§7 Tầng 4) lên **chính số liệu hiện tại**: draw 3 tầng làm đổi phân phối field trong mọi scope, nên baseline lấy mẫu đều của §9.1 phải được đo lại trên cùng cơ chế draw.
- **Chưa** đo được hệ số `type` (MATRIX/VECTOR) trong mô hình §11.7.1 — `type` là tầng bắt buộc vì cùng một `datasetid` ở hai type là **hai tập field rời nhau** (đo 2026-11-30: 48 dataset có mặt ở cả hai type, 462 cặp `(dataset, scope)`, nhưng **0 fieldid chung** trong cùng scope), nhưng độ lớn ảnh hưởng của nó chưa đo được.
- **Chưa** biết ngưỡng loại bỏ nào đúng (§11.5.4): đề xuất `|sharpe| > 10` là ngưỡng **định danh** (tất định, không mang bias của mẫu), nhưng phải kiểm bằng phân phối thật của ledger.

---

## 11. Đặc tả chấm điểm — cơ chế vận hành

> **Đặc tả này là phần vận hành của §7.** §7 nói *kiến trúc* (4 tầng); §11 nói *thứ tự thao tác*, *công thức*, và *ranh giới giữa cái đo được và cái đoán*. Ở chỗ hai tài liệu khác nhau, **§11 thắng**.
>
> §11 viết ngày 2026-11-30, sau một lần red-team phát hiện lỗi nghiêm trọng: **corpus alpha của chính account đã bị dùng làm chuẩn định tín hiệu cho hệ thống này** — xem §11.3.

### 11.1 Phạm vi

Đặc tả trả lời hai câu hỏi:

- **Q1.** Một alpha đọc 2–3 field thì cơ chế bắt đầu chấm điểm thế nào?
- **Q2.** Tiêu chí để chấm điểm cho `region`, `delay`, `categoryid`, `datasetid` là gì?

**Ngoài phạm vi:** cách dựng expression, ngân sách operator, gate ứng viên (giữ nguyên [research/methodology/candidate-gate.md](../../methodology/candidate-gate.md)). Đặc tả này chỉ nói về **cách học từ kết quả đo**.

### 11.2 Mốc thời gian: "một alpha generate xong" nghĩa là gì

Câu hỏi Q1 có một điểm mấu chốt đã bị nói sai trong các phiên trước.

**Generation không tạo ra tín hiệu.** Worker sinh expression rồi trả về `profile` — không có metric nào. Chỉ khi dispatcher đo được metrics (`sharpe`, `margin`, `turnover`, `is.checks[]`) mới có tín hiệu.

⇒ **Sự kiện "chấm điểm" là: dispatcher hoàn tất một alpha** (`SubmitDispatcher._process_completed`, [`Functions/submit/dispatcher.py:855`](../../../../Functions/submit/dispatcher.py)). Không phải: worker sinh xong expression.

Hệ quả thiết kế, cả ba đều là bắt buộc:

1. **Worker không được ghi điểm** — worker không có metrics. 4 worker ([`main.py:836`](../../../../main.py)) chỉ sinh expression.
2. **Chỉ process cha ghi** — dispatcher đã giữ `self._lock` ([`dispatcher.py:87`](../../../../Functions/submit/dispatcher.py)) cho các ghi file.
3. **Điểm là batch-per-run** — worker đọc trọng số lúc khởi động pool, nên trọng số của run hôm nay không đổi được run hôm nay. Metrics về hàng giờ sau, sau khi pool đã đóng. ⇒ **độ trễ phản hồi ≈ 1 ngày**, và đây là hệ quả tất yếu, không phải lựa chọn.

### 11.3 Ràng buộc dữ liệu: cái nào được phép dùng, cái nào không

**Cấm: dùng alpha của chính account làm chuẩn cho hệ thống này.**

Có 4412 alpha trong `GET /users/self/alphas` của account. Chúng **không** được dùng để chọn tín hiệu, ngưỡng, hay bất kỳ hằng số nào của cơ chế này, vì chúng là **sản phẩm của policy draw cũ** (bốc đều trên field của category — [next-direction.md §3.3](next-direction.md)). Chúng mang fingerprint của policy cũ trong mọi chiều: phân phối region, phân phối settings, và tập field được bốc. Dùng chúng để định chuẩn cho hệ thống thay thế nó là **đo hệ thống mới bằng hệ thống cũ**.

Điểm đặc biệt của lỗi này: nó **không biểu hiện bằng số xấu**. Các hệ số thu được từ corpus trông rất thuyết phục (corr 0.989, η² 0.0007) nên rất dễ bị tin. Nó chỉ lộ ra khi hỏi "dữ liệu này do ai tạo ra".

Phân loại ba nguồn dữ liệu:

| Nguồn | Được dùng để | Lý do |
|---|---|---|
| **Cache catalog** (`cache/<scope>/<field_type>/`) | cấu trúc phân cấp, tập field của mỗi scope, `dataset_valueScore` | là **sự thật về platform**, không phải về policy draw |
| **Ledger của hệ thống mới** | mọi thống kê, mọi ngưỡng, mọi hằng số | là dữ liệu do cơ chế này sinh ra, có arm đều |
| **Alpha của account** (`/users/self/alphas`) | **chỉ** để mô tả *sự thật về platform* (ngưỡng trong `is.checks[]`) | là sản phẩm của policy cũ; dùng nó để suy ra *quy luật dữ liệu* là vòng tròn |

Nguồn thứ ba còn được phép dùng cho: xác nhận ngưỡng platform (`LOW_SHARPE.limit` = 1.58 / 2.07 / 2.69 / 3.49 theo (region, delay), `HIGH_TURNOVER.limit` = 0.7, cap 0.4 ở IND) — đây là **sự thật về platform**, đọc được từ payload của bất kỳ alpha nào, và đã được ghi ở [platform/ace-simulation.md §10](../../../platform/api/ace-simulation.md).

### 11.4 Q1 — Ghi công một alpha đọc nhiều field

#### 11.4.1 Vấn đề gốc: ta không biết field nào gây ra kết quả

Một alpha đọc 2–3 field. Không có cách nào biết field nào là nguyên nhân mà **không** tốn thêm lượt simulate. Cơ chế phải sống chung với sự mù đó, thay vì giả vờ không có.

Hai cách "biết" đều tốn simulate thêm:

- **Shapley exact**: 2ⁿ − 2 lượt simulate mỗi alpha (n=3 → 6).
- **Leave-one-out**: n lượt simulate mỗi alpha.

Cả hai đều có một vấn đề sâu hơn chi phí: **bỏ một field khỏi cây biểu thức không phải một alpha hợp lệ** — phải thay bằng giá trị trung tính, và kết quả phụ thuộc cách thay.

#### 11.4.2 Ba quy tắc

**R1 — Một alpha là một phiếu, không phải một phiếu mỗi field.**

Nếu mỗi field nhận trọn điểm của alpha, thì dataset nào hay xuất hiện sẽ tự động điểm cao. Đó là *confound tần suất* (tần suất bị trộn lẫn vào giá trị): ta đang đo "dataset nào hay xuất hiện", không phải "dataset nào tốt".

**R2 — Điểm của một dataset là TRUNG BÌNH, không phải TỔNG.**

Đây là chỗ dễ lẫn nhất. Alpha đọc 2 dataset cùng lúc → **cả hai cùng nhận một phiếu của alpha đó**. Không phải mỗi dataset một phiếu riêng, không phải chia điều rồi cộng lại.

Vì sao đúng: ta **không cộng điểm giữa các dataset** — mỗi dataset có điểm riêng, và điểm của dataset *d* là trung bình trên các alpha đọc nó. Một phiếu được dùng cho 2 dataset là hệ quả đúng của việc không biết field nào gây ra outcome, không phải double-count. Double-count thật sự chỉ xảy ra nếu ta **cộng** điểm của các dataset lại — mà ta không làm.

**R3 — Điểm phải là phần DƯ, không phải giá trị thô.**

Điểm của dataset *d* là trung bình **phần dư** của các alpha đọc *d*, trong đó:

\[
\tilde r_i = r_i - \widehat{\text{baseline}}(\text{bối cảnh}_i)
\]

Bối cảnh = `(mode, region, delay, neutralization, decay)` — xem §11.6.

Không trừ baseline ⇒ dataset hay xuất hiện ở một vùng thị trường tốt sẽ được ghi công oan. Ta đang đo vùng, không đo dataset.

#### 11.4.3 Dedupe trước khi tính

Ba loại trùng lặp phải xử lý **trước** khi tính điểm, nếu không thì \(n_d\) bị thổi phồng:

| Loại | Xử lý | Vì sao |
|---|---|---|
| **2 lá đọc cùng dataset** | tính **1** phiếu cho dataset đó | đo được: chiếm 2.67–3.53% các cặp lá (§2.5); nếu không, một alpha cho 2 phiếu vào cùng một dataset ⇒ \(n_d\) giả |
| **Lá lặp (repeat leaf)** | đánh dấu `repeat: true`, **không** tính thêm phiếu | `_repeat_plan` cho phép lặp field với xác suất 0.3; nó là **cùng một field**, không phải một quan sát độc lập |
| **Field GROUP** | **tách khỏi hoàn toàn** | nó không phải input của alpha, mà là cách gom nhóm — không đếm trong `_unique_data_fields` ([`expression_builder.py:1633`](../../../../Functions/generation/expression_builder.py)) vì lý do đó |

#### 11.4.4 Thứ tự thao tác

```
1. đo alpha (dispatcher)            → metrics thô
2. kiểm tra loại kết quả            → đo được / đo lỗi / ngoài dải (không có reward)   §11.5.4
3. tính reward                      → thô, KHÔNG trừ baseline                          §11.5.3
4. ghi vào ledger                   → 1 dòng / alpha, kèm danh sách field đã dedupe
5. (sau mỗi run) tính lại điểm      → từ ledger, không phải từ biến trong RAM
```

Bước 3 **không** được làm trong lúc alpha đang chạy. Reward phải là ước lượng của một tập, không phải của một quan sát.

#### 11.4.5 Arm kiểm chứng 5% — bỏ 1 field rồi simulate lại

Vì Shapley/LOCO không dùng được, cơ chế phải **kiểm chứng giả định** mà nó đang dựa vào, chứ không phải để chạy. Giả định cần kiểm chứng: **tương tác giữa các field là nhỏ** so với hiệu ứng chính (§3.3).

Cách kiểm chứng rẻ: dành ~5% alpha, trước khi simulate, dựng thêm 1 biến thể **bỏ 1 field** (thay bằng giá trị trung tính), simulate cả hai, và so sánh phần dư. Nếu phần dư của biến thể bỏ-field giảm mạnh khi bỏ field *đáng giá*, thì tương tác là nhỏ và cách ghi công theo trung bình là hợp lệ.

Cơ chế này **không** được đưa vào mô hình (nó là một arm riêng, có cờ riêng trong ledger).

### 11.5 Q2 — Tiêu chí chấm điểm

#### 11.5.1 Bốn cấp, nhưng là **hai** loại câu hỏi

Đây là phân loại quan trọng nhất của toàn bộ đặc tả, và nó đã bị viết sai trong các phiên trước (đề xuất gộp cả 4 cấp thành một "điểm").

| Nhóm | Cấp | Câu hỏi | Loại điểm |
|---|---|---|---|
| **Confound** | `region`, `delay` | "Chỗ nào dễ kiếm alpha hơn?" | **hiệu chỉnh** — dùng để *phân bổ scope*, không cộng vào điểm dataset |
| **Đối tượng ghi công** | `categoryid`, `datasetid` | "Nguồn dữ liệu nào đáng dùng?" | **điểm thật** — dùng để *bốc* |

**Vì sao phải tách:** nếu lấy "điểm region" rồi cộng vào điểm dataset, ta **tạo ra đúng cái confound mà ta đang cố hiệu chỉnh**. Điểm của `region` trả lời "region nào tốt"; nó **không** trả lời "dataset nào tốt", và dùng nó để bias lựa chọn field là tự tạo confound.

Quy tắc sử dụng:

- \(\widehat\beta_{\text{region}}\), \(\widehat\beta_{\text{delay}}\) → **phân bổ scope**: region nào có \(\widehat\beta\) cao thì được bốc nhiều hơn.
- \(\hat v_{\text{category}}\), \(\hat\mu_{\text{dataset}}\) → **Thompson sampling** khi bốc field.

Hai nhóm **không trộn**. Không có cái nào "cộng điểm" của region vào điểm của dataset.

#### 11.5.2 Ba loại kết quả, không phải hai

Một alpha rơi vào **3** nhóm, và chỉ nhóm 1 mới vào mô hình:

| Nhóm | Điều kiện | Xử lý |
|---|---|---|
| **Đo được** | metrics hữu hạn, `sharpe` không None, `fitness` không None, `turnover` không None | **vào mô hình** |
| **Đo lỗi** | `measurement_error` (`LOW_FITNESS.result == "ERROR"`), `simulation_cancelled` | **KHÔNG phải nhãn âm** — giữ prior, không ghi vào mô hình |
| **Ngoài dải turnover** | turnover ngoài \([0.01, 0.7]\) (cap 0.4 ở IND) | **không có reward** — giữ trong ledger, **không** vào mô hình, **không** phạt |

Đây là ranh giới mà dispatcher đã vẽ sẵn: `is_broken_metrics` ([`Functions/submit/brain_api.py:461`](../../../../Functions/submit/brain_api.py)) và các nhánh outcome trong `_process_completed`. Ledger phải giữ **đúng** ranh giới đó.

Vì sao loại chứ không phải cho 0: một alpha turnover 0.65 ngoài dải bị cho điểm 0 là một **nhãn âm giả** — ta đang kết luận "dataset này tệ" từ một sự kiện về *cấu hình*, không phải về *nguồn dữ liệu*. Bản chất là **không quan sát được**: alpha đó không có reward, nên nó không dạy gì cho cache, và cũng không bị phạt. (Khái niệm "censored" đã bị gỡ khỏi code: `is_censored()` không còn tồn tại, và cột `censor` không được ghi vào ledger.)

#### 11.5.3 Đại lượng phần thưởng — chưa chốt, và vì sao **không cần** chốt ngay

Đây là thay đổi thiết kế quan trọng nhất so với các phiên trước.

**Ledger lưu metric THÔ, không lưu điểm.** Cụ thể, mỗi dòng ledger mang: `sharpe`, `fitness`, `turnover`, `margin`, `returns`, `drawdown`, và `is.checks[]` nguyên vẹn.

⇒ **Đại lượng phần thưởng được tính LÚC ĐỌC LEDGER, không phải lúc ghi.** Khi thuật toán chuẩn hóa đổi, chỉ cần tính lại từ ledger — không cần xóa cache, không cần chạy lại platform. Đây là cùng nguyên tắc đã chốt ở §8C.3, áp cho một tầng cao hơn.

Ba ứng viên, để đo trên ledger sạch sau này:

| Ứng viên | Công thức | Vì sao / vì sao không |
|---|---|---|
| **Độ lớn tương đối theo ngưỡng platform** | \(r = \lvert\text{sharpe}\rvert / \text{LOW\_SHARPE.limit}\) | `limit` của platform **đã chuẩn theo (region, delay)** ⇒ vô chiều, so sánh được giữa region. Nhưng: phụ thuộc **một** check, và `LOW_SUB_UNIVERSE_SHARPE` có limit **động** (221 giá trị khác nhau trong 4412 alpha) ⇒ không dùng được như một tỷ lệ thứ hai |
| **Fitness tương đối** | \(r = \lvert\text{fitness}\rvert / \text{LOW\_FITNESS.limit}\) | `limit` chỉ có 2 giá trị (1.0 d1 / 1.5 d0). `fitness` mang thông tin về `margin` mà `sharpe` không có (vì `fitness = sharpe × √(500·|margin|)` khi TO ≥ 12.5% — §4.1) |
| **Margin chuẩn hoá** | \(r = \lvert\text{margin}\rvert / (\text{returns}/\text{turnover})\) | margin là đơn vị tiền; phải chia bằng một đại lượng cùng đơn vị mới so sánh được |

**Tiêu chí chọn (chốt sau, khi có ledger sạch):** ứng viên nào, **sau khi trừ baseline theo bối cảnh**, còn phân biệt được các dataset khác nhau (ví dụ: giả thuyết H₀ "mọi dataset có cùng chất lượng" bị bác bỏ trên arm đều). Đây là một phép kiểm định cụ thể, chạy được offline, không cần slot platform.

**Lựa chọn của operator (2026-11-30; chốt lại 2026-12-03): `sharpe_norm` + 2 bonus.** Cụ thể:

\[
\text{reward} = \bigl(\min(\lvert\text{sharpe}\rvert,\ 10) - r\bigr) + 1.2 \cdot \frac{\text{fitness}}{L_F} + 1.5 \cdot g(\text{TO})
\]

trong đó:

- \(r = \text{const.sharpe\_threshold}(\text{mode}, \text{delay}, \text{region})\) — ngưỡng `LOW_SHARPE` của chính alpha đó;
- \(L_F = \text{const.fitness\_threshold}(\text{checks}, \text{delay})\) — ngưỡng `LOW_FITNESS` (1.5 ở delay 0, 1.0 ở delay 1);
- \(g(\text{TO}) = \exp\!\bigl(-\frac{(\text{TO} - \text{TO}^\*)^2}{2\sigma^2}\bigr)\), với \(\text{TO}^\* = (\text{TO}_{\min} + \text{TO}_{\max})/2\) và \(\sigma = (\text{TO}_{\max} - \text{TO}_{\min})/4\) — một đỉnh Gauss tại giữa dải turnover của platform, nên \(g(\text{TO}^\*) = 1\) và \(g\) rơi về \(\exp(-2) \approx 0.135\) ở hai đầu dải.

Hằng số trong code: `REWARD_SHARPE_CAP = 10.0`, `REWARD_FITNESS_WEIGHT = 1.2`, `REWARD_TURNOVER_WEIGHT = 1.5` ([`Functions/constants.py`](../../../../Functions/constants.py)).

**Ba điểm cần nói rõ về công thức này:**

1. **Không có baseline, không có phần dư.** Reward là **thô**: không trừ trung bình của ô bối cảnh nào cả. Lý do: baseline cần hơn một mẫu của một ô, nên alpha đầu tiên của một ô sẽ không dạy được gì. Reward thô nói ngay "alpha này vượt ngưỡng của thị trường của nó bao xa", và alpha đầu tiên của một ô cũng là một mẫu như mọi alpha khác.
2. **Hai bonus là phần thưởng, không phải cổng.** Chúng nâng reward của một alpha đã vượt ngưỡng, và **không** tự biến một alpha thất bại thành thành công — alpha vẫn phải qua `|sharpe| > r` mới có reward dương. Fitness càng cao càng tốt; turnover nhỏ vừa (không quá nhỏ, không quá lớn) là tốt nhất.
3. **Thang của reward là thang của `|sharpe|`.** Không chia cho 10: con số 10 là **ngưỡng loại bỏ**, không phải thang chuẩn hoá, và một tỷ lệ không ai đoán ý nghĩa sẽ làm reward không đọc được trực tiếp trong ledger.

Lý do chọn `|sharpe|` làm đại lượng chính: `fitness` mang thông tin về `margin` (`fitness = sharpe × √(500·|margin|)` khi TO ≥ 12.5%), tức là nó **trộn** hiệu ứng của dữ liệu với hiệu ứng của cấu hình. `sharpe` là đại lượng thuần của chất lượng tín hiệu trên cùng một cấu hình, và hai bonus được cộng vào **sau** để bù lại phần thông tin mà `sharpe` không mang.

**Đây là lựa chọn định danh, chưa phải kết quả kiểm định.** Ngưỡng loại bỏ 10 là con số từ §11.5.4 (định danh, tất định); nó **chưa** được kiểm bằng phân phối thật của ledger (§11.12 #7), và phép kiểm định H₀ ở §11.12 #1 **chưa** chạy. Khi ledger đủ lớn, cả hai phải chạy lại trên nó.

**Đã hiện thực:** `Functions/evolve/scoring.py` — `reward_of()` tính reward 3 metric, `fitness_ratio()` tính `fitness/L_F`, `turnover_shape()` tính `g(TO)`.

**Ngoại lệ CHN (2026-12-02):** Ở CHN (A-share) reward **giữ dấu** của sharpe:

\[
r_{\text{CHN}} = \min(\text{sharpe},\ 10),\qquad r_{\text{khác}} = \min(\lvert\text{sharpe}\rvert,\ 10)
\]

Lý do: ở A-share, short bị hạn chế và bất đối xứng (T+1, giới hạn giá, chi phí vay) ⇒ **đảo dấu một alpha thua ở CHN vẫn thua**, nên `|sharpe|` không phải là "độ mạnh của tín hiệu" mà là "mức độ lệch". Platform đồng ý: check `LOW_SHARPE` trong payload của alpha CHN so sánh **sharpe có dấu** với limit, nên alpha sharpe âm là FAIL.

Đo trên ledger 2026-12-02 (169 alpha, 16 của CHN): với `|sharpe|`, CHN giữ **xác suất bốc cao nhất** (0.110, so với 0.076 của USA) dù 14/16 alpha của nó thua lỗ; với sharpe có dấu, CHN rơi xuống **thấp nhất** (0.071). Nguyên nhân cơ học: trung bình của ô CHN lấy từ 4 alpha arm đều, cả 4 đều sharpe âm ⇒ dưới `|sharpe|` trung bình = +1.08 và mọi alpha thua khác vẫn mang credit dương (+4.42 tổng cộng). Với sharpe có dấu, trung bình = −1.08 và credit đó triệt tiêu.

Giới hạn của ngoại lệ này: nó là **luật riêng cho một region**, được đặt từ đặc tính cấu trúc thị trường chứ **chưa được kiểm định trực tiếp trên platform** (chưa chạy cặp `expr` / `reverse(expr)` ở CHN để đo xem đảo dấu có đổi dấu sharpe không). Hướng tổng quát hơn — dùng sharpe có dấu cho **mọi** region — đã đo: nó làm CHN rơi xuống 0.071, USA tăng từ −0.113 lên +0.039, nhưng EUR tụt từ +0.221 xuống −0.508 và IND từ +0.028 xuống −0.566, đồng thời spread xác suất nới rộng từ 1.48× lên 2.10×. Chưa chọn hướng đó vì nó thay đổi số của mọi region.

**Một điều không được làm (còn lại):**
- Dùng `margin` thô — đơn vị tiền khác nhau giữa các region, không so sánh được.

Hai điều từng nằm trong danh sách này — *"dùng `fitness` và `sharpe` và `turnover` cộng lại"* và *"cộng `turnover` vào phần thưởng"* — **đã bị đảo ngược** (2026-12-03): cả `fitness` và `turnover` giờ là **bonus** của reward, với trọng số `REWARD_FITNESS_WEIGHT = 1.2` và `REWARD_TURNOVER_WEIGHT = 1.5`. Lý do đảo ngược: Brain định nghĩa một alpha pass qua **ba** đại lượng này, nên phần thưởng phải phản ánh cả ba; và turnover **không còn là cổng** nữa — nó là một đại lượng mà alpha nên có ở **mức vừa phải**, nên hình dạng đúng của nó là một đỉnh Gauss ở giữa dải chứ không phải một nhịp cắt.

#### 11.5.4 Cổng, loại bỏ ngoại lệ, và ngoại lệ CHN

**Cổng turnover** — lấy từ `is.checks[]` của chính alpha đó (dải đọc được: `const.turnover_band`, [`Functions/constants.py`](../../../../Functions/constants.py)). Alpha ngoài dải: **không có reward**, không phạt, không vào mô hình (§11.5.2).

**Loại bỏ theo ngưỡng định danh.** Đo trên corpus (mà ta không dùng làm chuẩn, nhưng con số này là **sự thật về phân phối metric của platform**, không phải về policy draw): 8/4412 alpha có `|sharpe| > 5`, và một alpha có `|sharpe| = 350` với turnover = 1.0. Một quan sách như vậy sẽ chi phối điểm của cả dataset.

⇒ Chặn ở **giá trị ngưỡng định danh**, không phải bằng z-score: alpha có `|sharpe| > 10` **không có reward** — nó bị **loại khỏi mô hình**, chứ không bị cắt về 10. (Cách cắt winsorize cũ đã bị gỡ: một alpha có `|sharpe| = 350` bị cắt còn 10 vẫn là một alpha **không thật**, và nó sẽ dạy cache một giá trị không có thật.) Ngưỡng định danh là **tất định** và không phụ thuộc mẫu, nên không mang bias của mẫu.

**Ngoại lệ CHN** — xem §11.5.3.

**Alpha lỗi** (`measurement_error`, `simulation_cancelled`): không vào mô hình, nhưng **vẫn vào ledger** với cờ riêng — vì sự vắng mặt của chúng cũng là thông tin (nếu một dataset nào đó liên tục sinh ra alpha lỗi, đó là dấu hiệu cần xem).

### 11.6 Ô bối cảnh và arm đều

> **Cập nhật 2026-12-03:** cơ chế **không còn trừ baseline** ở bất kỳ đâu. Reward là **thô** (§11.5.3), nên không còn "ô chưa có baseline" và không còn "alpha không dạy được gì vì ô của nó chưa có baseline". Ô bối cảnh (`context_key`) **đã bị xoá khỏi code** — không ai đọc nó. Phần này được viết lại theo hành vi hiện tại; các đoạn cũ nói về baseline được bỏ.

#### 11.6.1 Ô bối cảnh

Ô bối cảnh là `(mode, region, delay, neutralization, decay)`. Cố ý **không** dùng `truncation` trong khoá ô:

- `truncation` là số thực liên tục (`FloatSampler.DECIMALS = 4`) ⇒ mỗi giá trị gần như chỉ xuất hiện 1 lần ⇒ ô có \(n=1\) ⇒ ô không nói được gì về các ô khác.
- Đo trên 30 run: **94.3%** ô settings chính xác có \(n=1\); khoá thô `(neutralization, decay)` cho **145** ô với occupancy > 0.

**Vì sao ô này vẫn được định nghĩa khi không còn ai dùng:** đó là khoá mà một phân tích theo ô sẽ cần, và nó là bản ghi của một quyết định đã chốt (không dùng `truncation` làm khoá ô) — xoá nó là xoá một quyết định, không phải dọn code thừa.

**Về `universe`:** loại khỏi mô hình, nhưng lý do phải đúng: `universe` được **random hóa trong (region, delay)** — đo §2.3.3 cho thấy tập dataset giống hệt giữa các universe ở EUR (5 universe), GLB (4), HKG (2). Nó **trung lập với** \(\widehat\beta\), nên thêm vào chỉ tốn tham số chứ không thêm thông tin. (Ở ASI và USA có lệch, nên đây là lựa chọn có tính đến ngoại lệ, không phải "universe vô hại".)

#### 11.6.2 Arm đều — điều kiện tiên quyết

**Arm đều là những alpha bốc field hoàn toàn ngẫu nhiên**, không dùng trọng số. Ba lý do:

1. **Nguồn thống kê duy nhất không bị chọn lọc** — không bởi policy cũ, không bởi policy mới. Đây là nguồn duy nhất để ước lượng *mức trung bình đều* của mỗi ô bối cảnh mà không bị tự nhiễm.
2. **Cache chỉ học từ arm đều** — đã chốt ở [Diary/methodology.md](../../../../Diary/methodology.md) entry 2026-11-29T15:25:46Z, đo được: mức trung bình tính trên mẫu đã chọn lọc lệch mẫu đều tới +1.04…+1.78. Với reward thô (không trừ baseline) thì lý do này không còn là "posterior không hồi phục được", mà là: nếu cache học từ mẫu đã chọn lọc thì nó sẽ học **chính sự chọn lọc của nó** ⇒ mọi tín hiệu về dataset bị co lại về 0 theo thời gian.
3. **Cơ chế phát hiện lỗi mòn** — nếu yield của arm đều **giảm** cùng yield toàn hệ thống, hệ thống đang tự củng cố. Đây là bộ đếm dừng của cơ chế.

**Cơ chế draw của arm đều phải trùng với arm chính** về mặt phân phối *pool* (cùng scope, cùng settings) — chỉ khác ở chỗ **không dùng trọng số attribution**. Nếu không, arm đều không phải là "mẫu đều" của cùng một bài toán.

**Tỷ lệ của mode thu thập: 100%** (đổi 2026-12-03, operator). `UNIFORM_ARM_PROBABILITY = 1.0` ⇒ **mọi** alpha của run là alpha arm đều. Lý do: run đang ở chế độ **thu thập dữ liệu** — nó đo phân phối, chứ chưa học để draw có trọng số. Ở tỷ lệ này cơ chế **không dạy được gì về dataset nào** (mọi alpha đều là mẫu đều, không có alpha nào được bốc theo trọng số để so sánh), nhưng ledger thì đầy đủ và sạch. Cơ chế chỉ bắt đầu draw có trọng số khi tỷ lệ này **thấp hơn 1.0**.

**Tỷ lệ arm đều phụ thuộc MODE của run** (`const.uniform_arm_probability(mode)`, [`Functions/constants.py`](../../../../Functions/constants.py)):

| Mode | Tỷ lệ arm đều | Ghi `weights.csv`? |
|---|---|---|
| `theme` | **0.0** — 100% arm có trọng số | **không** — chỉ đọc |
| `regular` | `UNIFORM_ARM_PROBABILITY` (1.0) | có |
| `theme-regular` | **0.0** — khai thác như `theme` | **không** — chỉ đọc |

**Hai mode KHAI THÁC (`EXPLOIT_MODES` = `theme`, `theme-regular`).** Chúng đào đúng những alpha mà bảng trọng số đang chỉ tới, nên **không được ghi lại** (`SubmitDispatcher._update_cache` bỏ qua khi `self.mode` nằm trong `const.EXPLOIT_MODES`). Lý do: một run dạy bảng từ chính alpha của nó là **tự trả lời câu hỏi của nó** — bảng sẽ trôi về phía những gì run đó tình cờ vẽ ra, và run sau sẽ bốc theo cái trôi đó. Bảng mà hai mode này đọc là bảng mà run **thu thập** `regular` để lại.

Hệ quả về mặt kỹ thuật: ở hai mode khai thác **không có alpha arm đều nào** ⇒ cache không học gì từ run đó, và ledger của run đó vẫn ghi đủ (ledger là bản ghi, không phải trạng thái).

**Đã hiện thực (2026-11-30):** `ExpressionBuilder.draw_arm()` ([`Functions/generation/expression_builder.py`](../../../../Functions/generation/expression_builder.py)) vẽ arm **một lần cho cả alpha**, trước vòng lặp lá, nên một alpha hoàn toàn thuộc một arm — alpha trộn hai arm sẽ không mô tả được draw của nó, và cờ trong ledger sẽ vô nghĩa. Arm được ghi vào `profile["arm"]` và đi cùng đường với metadata tới dispatcher. Tham số: `ARM_STREAM = 88` (ở `ExpressionBuilder`), `UNIFORM_ARM_PROBABILITY` (ở [`Functions/constants.py`](../../../../Functions/constants.py)).

**Một điểm phải nói rõ, vì nó dễ đọc sai:** arm đều ở bước này **đã tạo ra mẫu đều thật**, chứ không chỉ là cờ. Arm đều bỏ qua trọng số attribution ở **cả sáu tầng của draw** (region → delay → universe → category → subcategory → dataset; field bốc đều trong dataset): mỗi tầng bốc đều trong danh sách ứng viên của tầng đó. Đây là điểm khác biệt then chốt với arm chính, và nó là điều làm cho arm đều là **mẫu đều thật sự** chứ không phải chỉ là "mẫu của một cơ chế draw khác".

**Vì sao phải có arm đều mà không dùng toàn bộ ledger cho cả 2 việc:** vì toàn bộ ledger là mẫu **đã chọn lọc** theo chính trọng số đang được học. Dùng nó để dạy cache là để cơ chế tự định nghĩa mức trung bình của chính nó ⇒ mọi tín hiệu về dataset bị co lại về 0 theo thời gian.

**Đo đầu tiên trên dữ liệu thật (2026-11-30):** run online `MODE=theme-regular`, `REGION=USA`, 24 alpha (`Evolve/field_ledger_2026-11.jsonl`).

| Số đo | Giá trị |
|---|---|
| Số alpha | 24 |
| Arm đều | **2/24 = 8.3%** (mục tiêu 10%; 24 mẫu thì sai số ±1 nhịp đều là bình thường) |
| Dataset mà arm đều chạm | 5 dataset rộng (`behavioral_signals`, `insiders4`, `institutions18`, `model211`, `other176`) |
| Dataset mà arm chính chạm | 36 dataset |
| Category chạm | 14 |
| Delay | 15 alpha ở delay 1, 9 alpha ở delay 0 |
| Kết quả | 1 `potential` (`N1KRpJnX`, sharpe 2.760), 21 `sharpe_below_threshold`, 2 `fitness_unmeasured` |

⇒ Arm đều **thực sự bốc rộng** (5 dataset trên 5 alpha, không lặp) — đúng như thiết kế. Cơ chế học đọc ledger này cho ra: 2 ô bối cảnh có baseline (mỗi ô 1 alpha đều), 5 dataset có điểm, 4 category có hậu nghiệm. **Số đo này chưa nói gì về chất lượng của cơ chế** — 24 alpha là quá nhỏ để kết luận, và nó chỉ chứng minh **vòng đóng không vỡ**, không chứng minh nó học đúng.

#### 11.6.3 Điều mà arm đều **không** giải quyết

Phải nói rõ, vì đây là giới hạn thật:

Arm đều cho ta baseline **trung lập** để hiệu chỉnh, nhưng phần dư của một alpha thuộc arm chính là **"nâng cao so với lựa chọn ngẫu nhiên"**, không phải "chất lượng tuyệt đối". Với arm chính tập trung vào dataset A ở một region, phần dư của region đó bị chi phối bởi A.

⇒ Arm đều **không** loại bỏ self-confirmation ở cấp dataset. Nó loại bỏ self-confirmation ở cấp **bối cảnh** (baseline) và ở cấp **danh sách dataset bị bỏ sót** (dataset mà arm đều chạm tới nhưng arm chính không chạm tới có ước lượng không lệch).

Phần còn lại của self-confirmation được xử lý bằng: **discount theo thời gian** (đã chốt §6 #2), **giới hạn bước nhảy trọng số** (sàn ε + Thompson sampling với nhiệt độ T), và bộ đếm **HHI của phân phối draw** (§11.13).

### 11.7 Mô hình phân cấp

#### 11.7.1 Cấu trúc

\[
r_i = \underbrace{\beta_{\text{mode}(i)} + \beta_{\text{region}(i)} + \beta_{\text{delay}(i)} + \beta_{\text{neutralization}(i)} + \beta_{\text{decay}(i)} + \beta_{\text{truncation}(i)}}_{\text{fixed effect — confound}} + \underbrace{\beta_{\text{type}(i)} + u_{\text{dataset}(i)} + v_{\text{category}(i)}}_{\text{đối tượng ghi công}} + \epsilon_i
\]

Với `datasetid ⊂ categoryid` là **hàm toàn cục** (đo §2.3.1: 0/297 dataset vi phạm) ⇒ `category` làm prior gộp hợp lệ, không mâu thuẫn.

**`type` (MATRIX/VECTOR) là tầng bắt buộc, không phải covariate.** Đo lại ngày 2026-11-30 trên toàn bộ 123 archive (41 scope × 3 field type):

- **212 dataset MATRIX**, **133 dataset VECTOR**.
- **48 dataset có cả hai type** (36% của dataset VECTOR), **85 dataset VECTOR là VECTOR-only** (64%).
- **462 cặp `(dataset, scope)`** có datasetid xuất hiện ở **cả hai type trong cùng scope** — ví dụ `USA_1_TOP3000` có 35 dataset như vậy, `EUR_1_*` có 11.
- Nhưng **0 fieldid chung** giữa MATRIX và VECTOR trong **cùng một scope** (đo cả 41 scope) ⇒ cùng một `datasetid` ở hai type là **hai tập field hoàn toàn khác nhau**.

⇒ Vì sao `type` vẫn là tầng bắt buộc: một `datasetid` có thể mang **hai chất lượng khác nhau** (một bên MATRIX, một bên VECTOR) vì chúng là hai tập field rời nhau. Nếu gộp chung, điểm của dataset đó là trung bình của hai thứ không liên quan ⇒ điểm đó không mô tả được thứ gì.

⇒ **Điểm của dataset phải được ước lượng bên trong `type`**: khóa điểm là `(datasetid, type)`, không phải `datasetid` đơn thuần.

**Cần nói rõ để không đọc quá:** đây **không** phải "tập dataset rời nhau hoàn toàn" — 48 dataset có mặt ở cả hai type. Điều đúng là **tập FIELD rời nhau**. (Bản đầu tiên của mục này ghi "0 dataset chung", và đó là sai; đã sửa theo số đo 2026-11-30.)

#### 11.7.2 Trình tự: residualize rồi mới học

Hai bước, **không** gộp:

1. Ước lượng \(\widehat\beta\) trên **arm đều** (§11.6.2).
2. Tính phần dư \(\tilde r_i = r_i - \widehat\beta' x_i\), rồi chạy mô hình phân cấp trên \(\tilde r\).

Không gộp thành một hồi quy vì \(\widehat\beta\) phải là ước lượng **không lệch** của confound — mà chỉ arm đều mới cho điều đó.

#### 11.7.3 Shrinkage

\[
\hat v_c = \frac{\sum_{d \in c} n_d \bar y_d}{\sum_{d \in c} n_d + \tau_c^2/\sigma^2}
\qquad
\hat\mu_d = \frac{n_d \bar y_d + (\tau_d^2/\sigma^2)\,\hat v_c}{n_d + \tau_d^2/\sigma^2}
\]

trong đó \(n_d\) là số **alpha duy nhất** đọc dataset *d*, và \(\bar y_d\) là trung bình phần dư của chúng.

Hệ quả vận hành: khi \(n_d\) còn nhỏ, \(\hat\mu_d \to \hat v_c\) ⇒ **tự động trở về uniform**. Cơ chế "thông minh dần" không cần bậc hay ngưỡng chuyển trạng thái — **độ tin cậy là hàm liên tục của số liệu** (đã chốt ở §6 #7).

#### 11.7.4 \(\tau\) phải ước lượng, không đặt tay

\[
\hat\tau_d^2 = \max\!\left(0,\ \widehat{\operatorname{Var}}_d(\bar y_d) - \frac{\sigma^2}{\bar n_d}\right)
\]

(method-of-moments). Nếu \(\hat\tau^2 = 0\) ⇒ dữ liệu nói "các dataset không khác nhau" ⇒ **không co**, và đó là hành vi đúng.

#### 11.7.5 Giả định phải nói ra

Mô hình này giả định **tương tác giữa các field là nhỏ** so với hiệu ứng chính. Giả định này **chưa được kiểm chứng** và **chưa thể kiểm chứng trên corpus** (vì corpus bị bias, §11.3).

⇒ Cách kiểm chứng hợp lệ: **arm 5% bỏ-field** (§11.4.5). Ngoài ra, có thể kiểm chứng offline bằng cross-validation **giữ theo alpha**: so mô hình có `field × field` với mô hình không có, trên ledger sạch.

### 11.8 Điểm cuối cùng và cách dùng

| Cấp | Đại lượng | Dùng để |
|---|---|---|
| `region` | \(\widehat\beta_{\text{region}}\) | **phân bổ scope** (bốc region nào nhiều hơn) — không feed vào attribution |
| `delay` | \(\widehat\beta_{\text{delay}}\) | **phân bổ scope** |
| `type` | \(\widehat\beta_{\text{type}}\) | quyết định tỷ lệ MATRIX/VECTOR của draw |
| `categoryid` | \(\hat v_c\) | **Thompson sampling** khi bốc category |
| `datasetid` | \(\hat\mu_d\) | **Thompson sampling** khi bốc dataset trong category |
| `field` | — | **không có** — 34 119 đơn vị ở một scope, không học nổi; tần suất bốc ở tầng field là confound, không phải tín hiệu |

**Thứ tự bốc (đã chốt §6 #5, nay mở rộng thành 4 tầng draw + 6 tầng cache):**

```
scope (region → delay → universe)     ← 3 tầng, đọc từ weights.csv
  → category                          ← Thompson sampling trên v_c
    → subcategory                     ← Thompson sampling trên v_sc
      → dataset                       ← Thompson sampling trên μ_d
        → field (đều trong dataset)    ← đều
```

Lấy mẫu: \(\theta_c \sim \mathcal N(\hat v_c, \text{post.var}_c)\), xác suất \(p_c \propto \exp(\theta_c/T) + \varepsilon\), rồi bốc theo \(p\); arm đều (xem §11.6.2 — hiện là **100%**).

**Đã hiện thực (2026-11-30), ở dạng rút gọn:** bản đầu tiên dùng `WeightTable.pick()` — nó rút \(\theta\) từ hậu nghiệm của từng candidate, đưa qua **softmax**, cộng sàn `DRAW_FLOOR = 0.05`, rồi bốc theo xác suất đó. Ba điểm phải nói rõ vì đặc tả và code **không** khớp ở chỗ này:

- **\(T = 1\) cố định** — chưa có nhiệt độ trong code, và \(T\) chưa được tune (xem §11.12 #2).
- **Sàn là hằng số, không phải tham số \(\varepsilon\)** — `DRAW_FLOOR` (0.05 lúc hiện thực, **0.02 từ 2026-12-20**) được cộng vào **trọng số** trước khi chuẩn hoá, nên nó là **một share cố định** của draw chứ không phải xác suất tối thiểu tuyệt đối. Lý do hạ: đo offline trên `Evolve/weights.csv` (439 dataset), P(chọn top-5) tăng 0.062 → 0.099 khi sàn 0.05 → 0.02, trong khi đổi `DEFAULT_NOISE` hay thêm shrinkage gần như không đổi. Sàn vẫn giữ exploration nên không hạ sâu hơn.
- **Softmax là tương đối, không phải argmax** — mọi candidate đều giữ một xác suất khác 0. Một candidate vừa rút giá trị cao chỉ **thành khả năng cao hơn**, không bao giờ chắc chắn (đo: với hậu nghiệm (3, 0.5) / (0, 0.5) / (−3, 0.5), softmax chọn cái đầu 87% và vẫn để 4% cho cái tệ nhất; argmax chọn 100% và không bao giờ thăm dò).

Một hệ quả của cách softmax xử lý candidate **chưa từng biết**: candidate không có hậu nghiệm nhận giá trị 0.0 cố định, còn candidate đã biết có cùng trung bình rút \(\theta \sim \mathcal N(0, 1)\) ⇒ \(\mathbb E[\exp(\theta)] = e^{1/2} \approx 1.65\). Tức candidate **đã biết** nặng hơn ~65% candidate **chưa biết** ở cùng trung bình. Hệ quả tổng thể vẫn đúng hướng (nhóm chưa biết chiếm phần lớn draw — đo trên scope thật: 5 dataset biết / 39 chưa biết ⇒ 84.4% draw về nhóm chưa biết), nhưng nó là **bias có hệ thống**, không phải tính ngẫu nhiên trung tính.

**Đã hiện thực (2026-12-01), dạng đầy đủ 6 tầng:** `WeightCache.pick()` ([`Functions/evolve/weight_cache.py`](../../../../Functions/evolve/weight_cache.py)) làm đúng phép softmax + sàn trên **sáu tầng** của draw, mỗi tầng đọc trong ngữ cảnh của các tầng cha (xem §11.10.1). Cache giữ **số liệu thô** (`n`, `mean_reward`, `mean_reward2`) và dẫn xuất hậu nghiệm lúc đọc — nên đổi cách chuẩn hoá không cần viết lại file. Tầng `field` vẫn **không học** (§11.8): field được bốc đều trong dataset.

**Cập nhật 2026-12-03 — cache dùng Thompson sampling THẬT, và `WeightTable` đã bị xoá.** `WeightCache.probabilities()` nay **rút \(\theta\) từ hậu nghiệm** rồi đưa qua softmax, thay vì đưa thẳng **trung bình** hậu nghiệm vào. Hệ quả: cột `mean_reward2` **có tác dụng** — nó là thứ nói "tầng này chắc chắn đến đâu", và một candidate trông tốt nhưng mới quan sát 2 lần sẽ bị bốc **nhiều hơn** một candidate tốt và quan sát 50 lần (thăm dò nhiều hơn khai thác). Lấy trung bình làm giá trị softmax sẽ **xoá** thông tin bất định đó và biến hai candidate thành một.

Vì thế `WeightTable` (`Functions/evolve/weights.py`) và `_weights_from_ledger()` (`Functions/pipeline.py`) đã bị **xoá**: chúng là bản rút gọn cũ chỉ 2 tầng, chỉ được khởi tạo mà không ai đọc, và giữ chúng sẽ có **hai** nơi nói khác nhau về cách draw. Cache 6 tầng giờ là **cơ chế duy nhất** của draw.

**Hành vi draw không đổi ở `UNIFORM_ARM_PROBABILITY = 1.0`:** mọi tầng draw kiểm tra `self.arm != "weighted"` trước khi gọi `cache.pick()`, nên khi **100%** alpha là arm đều thì `pick()` **không bao giờ** được gọi và draw vẫn đều tuyệt đối. Khác biệt chỉ xuất hiện khi tỷ lệ arm đều **thấp hơn 1.0** — hoặc khi mode của run là `theme`, tức tỷ lệ arm đều **bằng 0** (§11.6.2).

### 11.9 Ledger

#### 11.9.1 Vì sao không thêm cột vào `results/*.csv`

`METRICS_CSV_COLUMNS` ([`Functions/constants.py:947`](../../../../Functions/constants.py)) là **hợp đồng** với `RunDisplay.run_summary` và với mọi công cụ đọc CSV. Thêm cột là thay đổi hợp đồng đó. Ledger là **file riêng**, append-only — đúng tiền lệ của `MEASURED_LOG_PATH` ([`Functions/constants.py:628`](../../../../Functions/constants.py)).

#### 11.9.1a Ledger nằm ở `Evolve/` ở gốc repo — và bị gitignore

Đây là một quyết định của operator (2026-11-30), và nó có lý do riêng.

**Ledger là dữ liệu nghiên cứu dài hạn.** Nó tích luỹ qua các ngày, và giá trị của nó nằm ở **chuỗi thời gian** — không có cái nào trong một file của một ngày đơn lẻ nói được "điều gì đã xảy ra với dataset này trong ba tuần". Mà `results/` bị gitignore (`.gitignore`: `/results*/`) ⇒ ledger đặt ở đó sẽ **mất trắng** mỗi khi người vận hành dọn thư mục kết quả, và repo sẽ không giữ được lịch sử của chính hệ thống nó đang học.

⇒ **Ledger nằm ở folder `Evolve/` ở gốc repo**: `Evolve/field_ledger_YYYY-MM.jsonl`, ghi theo tháng.

**Nhưng nó KHÔNG được commit** — và đây là điểm phải nói rõ, vì nó ngược với dự đoán mặc định ("dữ liệu nghiên cứu thì nên vào git"):

| | Lý do |
|---|---|
| **Không commit** | `Evolve/` là **sản phẩm của run**, không phải mã nguồn — cùng tiền lệ với `cache/` và `results/`. Không có lý do để commit một file dữ liệu sinh ra mỗi ngày. |
| **Không mất** | Nó **tích luỹ trên đĩa**, không tích luỹ trong git. Và biến môi trường `BRAIN_EVOLVE_DIR` trỏ cả cây ra ngoài repo (ổ backup, thư mục riêng), nên ledger không nằm trong tầm tay của `git clean`. |

Mâu thuẫn "ledger phải tích luỹ" vs "không muốn dữ liệu trong git" được giải quyết **bằng cơ chế, không bằng ý thức**: `.gitignore` giữ `/Evolve/*` (cả thư mục ignore, không còn file nào được commit), và `BRAIN_EVOLVE_DIR` cho phép đặt ledger ngoài repo.

**Hệ quả phải nói với người vận hành:** `git clean -fdx` xoá **mọi** thư mục gitignored, kể cả `Evolve/` ⇒ ledger mất. Cách duy nhất sạch là **sao lưu ra ngoài repo** bằng `BRAIN_EVOLVE_DIR`.

**Vì sao không đặt trong `Docs/research/results/`:** đó là nơi của **số đo đã tổng hợp** (kèm ngày đo, kèm kết luận). Ledger là **dữ liệu thô**, chưa tổng hợp, và sẽ lớn dần theo thời gian — đưa nó vào cây tài liệu làm cây đó mang dữ liệu thô.

⇒ Khi ledger đủ lớn và đã tổng hợp, phần tổng hợp mới chuyển vào `Docs/research/results/` (theo quy tắc thư mục: đã đo, có con số và ngày đo). Ledger thô thì ở lại trong `Evolve/`.

**Đã hiện thực (2026-11-30):** `Functions/evolve/ledger.py` (`ledger_path`, `ensure_ledger_dir`, `append_ledger_row`), `Functions/constants.py` (`EVOLVE_DIR`, `EVOLVE_LEDGER_PREFIX`), `Functions/submit/dispatcher.py` (`_write_ledger`), `.gitignore` (`/Evolve/*`).

**Sự phân biệt về git (2026-12-01):** ledger **không** commit, nhưng cache `Evolve/weights.csv` **có** commit (`.gitignore`: `!/Evolve/weights.csv`). Lý do: cache là **trạng thái hiện tại** của cơ chế — nhỏ, có kích thước giới hạn, và cần được review được để thấy cơ chế đang học gì. Ledger là **lịch sử** — phình vô hạn, và không ai đọc nó bằng mắt. Commit cache làm cho tiến độ của cơ chế nằm trong git; bỏ ledger ra khỏi git làm cho repo không phình theo thời gian.

#### 11.9.2 Schema

`Evolve/field_ledger_YYYY-MM.jsonl` — 1 dòng JSON / alpha (không 1 dòng / field, để giữ quan hệ "alpha này đọc 3 field này"), append-only, **không bao giờ xoá**.

| Nhóm | Trường |
|---|---|
| Định danh | `alpha_id`, `simulated_at`, `mode`, `outcome` |
| Scope | `region`, `delay`, `universe` |
| Settings | `decay`, `neutralization`, `truncation` |
| Fields | `[{fieldid, datasetid, categoryid, subcategoryid, type, dataset_valueScore, leaf, repeat}]` — **đã dedupe theo dataset** |
| Metrics thô | `sharpe`, `fitness`, `turnover`, `margin`, `returns`, `drawdown` |
| Checks | `is.checks[]` nguyên vẹn |
| Cờ arm | `arm`: `"uniform"` \| `"weighted"` \| `"ablate"` |

`dataset_valueScore` phải được ghi vì nó là thuộc tính của **(dataset, scope)**, khác nhau ở 107/201 dataset giữa các scope (§2.3.2) — không ghi thì không giải thích được vì sao cùng một dataset cho kết quả khác nhau ở hai vùng.

#### 11.9.3 Ai ghi, ghi ở đâu, khi nào

- **Ghi bởi dispatcher**, trong `_process_completed`, dưới `self._lock` — nơi duy nhất có metrics.
- **1 dòng cho mọi alpha có `alpha_id`**, kể cả các nhánh lỗi (với cờ outcome tương ứng). Không ghi thêm cho alpha chưa có `alpha_id` (`simulation_error` trước POST) — không có gì để học.
- **Ledger tích luỹ qua các run**, không reset mỗi run: đo §8A.5 cho thấy reset làm median hits/dataset giảm một nửa (USA: 38 → 16 sau 30 run). Vì file nằm trong `Evolve/`, nó **tồn tại qua nhiều ngày và nhiều lần chạy** — đây là điểm mà `results/` không đáp ứng được.
- **Một file JSONL append-only mà không bao giờ được xoá thì sẽ phình.** ⇒ Quy tắc luân chuyển đã hiện thực: **ghi theo tháng** (`field_ledger_2026-11.jsonl`), tách ở `ledger_path()` nên đổi quy tắc sau không đụng code ghi. Số file giữ lại vẫn **chưa chốt** — thuộc §11.12 #9.
- **Folder được tạo khi thiếu**, không phải lỗi: project move qua server khác thì `Evolve/` không theo, và lần chạy đầu tiên trên máy mới phải bắt đầu được (tiền lệ: `CatalogCache.save()` cũng `mkdir(parents=True, exist_ok=True)`).

#### 11.9.4 Đường đi của metadata — chỗ đang **rơi mất**

Đây là thay đổi nhỏ nhất và mở khóa mọi thứ sau.

`profile["data"]["fields"]` ([`expression_builder.py:1617`](../../../../Functions/generation/expression_builder.py)) đã mang **toàn bộ** metadata catalog của field đã bốc (`datasetid`, `categoryid`, `subcategoryid`, `dataset_valueScore` — dựng lại bởi `_field_metadata`, [`expression_builder.py:1667`](../../../../Functions/generation/expression_builder.py)). `profile["settings"]` ([`expression_builder.py:1614`](../../../../Functions/generation/expression_builder.py)) mang `decay`, `neutralization`, `truncation`.

Nhưng `RunLogic.enqueue_alpha` ([`main.py:568`](../../../../main.py)) chỉ mang sang dispatcher: `payload`, `description`, `expression`, `scope`, `source`, hai operator count, `unique_data_fields`.

⇒ **Phần field bị rơi ở đúng ranh giới đó.** Sửa nó là điều kiện tiên quyết để có ledger.

**Một điểm phải nói trước khi code:** `profile["data"]["fields"]` là danh sách field **theo lá** — một lá lặp (repeat leaf) xuất hiện **hai lần** với cùng `fieldid`. Việc dedupe theo dataset (R2 ở §11.4.3) và việc đánh dấu lá lặp phải làm **ở phía dispatcher**, từ dữ liệu sẵn có — **không** sửa `profile`, vì `profile` là hợp đồng với `replicate()` và với `Functions/generation/llm/builder.py` (đọc `profile["data"]["fields"]` ở [`builder.py:94`](../../../../Functions/generation/llm/builder.py) và [`builder.py:213`](../../../../Functions/generation/llm/builder.py)). Sửa nó sẽ đổi hành vi của phần dựng description — ngoài phạm vi yêu cầu.

#### 11.9.5 Cờ arm phải do worker sinh

Worker quyết định draw (nó mới biết nó đang ở arm nào), nên cờ arm phải nằm trong `profile` và đi cùng đường với metadata. Nếu cờ được gán ở process cha, nó sẽ không khớp với draw thực tế.

### 11.10 Cache điểm

`Evolve/weights.csv`, ghi lại atomically (`os.replace`) **ở process cha, sau khi ledger đã flush**.

**Vai đúng:** đây là **chỉ mục dẫn xuất**, không phải nguồn sự thật. Nó tồn tại để không phải đọc lại toàn bộ ledger mỗi lần bốc.

**Phải lưu gì** (theo §8C.6): đủ **số liệu thô** để tính lại bất kỳ cách chuẩn hóa nào — theo ô bối cảnh: `n`, `mean_reward`, `mean_reward2`; cộng hậu nghiệm đã co (`μ`, `var`) và **version của mô hình**. Không lưu `mean` đã chuẩn hóa, không lưu `score` cuối cùng.

**Vì sao không lưu điểm:** khi thuật toán đổi (mà §10 liệt kê nhiều thứ chưa chốt), cache điểm đã xử lý trở thành rác và phải xây lại từ đầu. Cache số liệu thô thì dùng lại được.

**Ba ràng buộc vận hành** (từ §8C.5):
1. Cache là **hậu quả của ledger**, không phải nguồn — chỉ một chỗ được ghi cache, sau khi ledger đã flush.
2. **Chỉ process cha ghi** — 16 worker không được chạm file.
3. Ghi **atomic** — không thì một crash giữa chừng để lại npz hỏng ⇒ mất sạch cache.

#### 11.10.1 Hiện thực hoá — sáu tầng, một dòng mỗi ô

`Functions/evolve/weight_cache.py` (`WeightCache`) hiện thực hoá §11.10 theo **sáu tầng**, mỗi tầng là một phân phối riêng:

| Tầng | Khoá (đường dẫn đầy đủ tới tầng đó) |
|---|---|
| `region` | `region` |
| `delay` | `region, delay` |
| `universe` | `region, delay, universe` |
| `category` | `region, delay, universe, category` |
| `subcategory` | `region, delay, universe, category, subcategory` |
| `dataset` | `region, delay, universe, category, subcategory, dataset, type` |

Khoá của một tầng là **tiền tố** của đường dẫn, nên một tầng luôn được đọc **trong ngữ cảnh của các tầng cha**: điểm của một dataset là điểm của nó *trong scope đó*, không phải trên toàn thế giới.

Vì sao khoá phải đầy đủ: 46/270 dataset id mang **cả** MATRIX và VECTOR, và tập dataset khác nhau giữa các universe của cùng một `(region, delay)` (đo được 89 vs 97 ở ASI, 88 vs 89 ở USA delay 0). Một trung bình chung sẽ trộn hai bản chất dữ liệu.

**File chứa số liệu thô, không chứa điểm.** Mỗi dòng mang `n`, `mean_reward`, `mean_reward2`, `updated_at`. Điểm và xác suất được **dẫn xuất lúc đọc** — đổi cách chuẩn hoá là đọc lại cùng một file khác đi, không phải viết lại file.

**Tầng người vận hành cố định thì không di chuyển.** Khi cấu hình chỉ định một region, tầng đó có một giá trị và xác suất của nó là 1.0 theo định nghĩa — không có gì để học và không có gì để ghi. Các tầng bên dưới vẫn học.

**Tầng chưa ai đo giữ prior trung tính.** Xác suất phẳng, y hệt lần bốc đầu tiên của một run chưa từng thấy ledger.

**Chi phí.** Sau 500 alpha: ~4 500 dòng, ~200 KB. Ghi lại toàn bộ mỗi alpha đo được 3.9 ms — không đáng kể so với thời gian simulate.

**Ràng buộc khoá (dễ sai, đã sửa một lần):** mọi phần tử của khoá phải là **chuỗi** ở cả hai đầu. `delay` trong scope pool là `int`, `categoryid`/`subcategoryid` từ catalog là chuỗi; nếu ghi bằng `int` mà đọc bằng chuỗi thì ô đã đo lại bị coi như chưa đo, và ô đó mất hết lịch sử.

### 11.11 Vòng đóng và ranh giới tiến trình

```mermaid
flowchart LR
    subgraph workers["Worker processes x16"]
        W1["Draw fields<br/>6 tang, doc tu weights.csv<br/>arm uniform hoac weighted<br/>flag ghi vao profile"]
        W2["Dung expression"]
    end
    subgraph parent["Process cha"]
        D1["Dispatcher<br/>do metrics"]
        L1["field_ledger.jsonl<br/>append 1 dong/alpha"]
        C1["Cap nhat 6 tang cua weights.csv<br/>ghi atomic"]
    end
    subgraph nextRun["Run sau"]
        R1["Doc weights.csv<br/>truyen cho worker<br/>luc khoi dong pool"]
    end
    W1 --> W2 --> D1
    D1 --> L1 --> C1 --> R1 --> W1
```

Đường phản hồi **duy nhất** là `ledger → học → trọng số → draw`. Không có đường nào khác từ metric quay lại quyết định draw.

**Một alpha dạy sáu tầng, không phải một.** Alpha đọc 3 dataset sẽ cập nhật 1 region, 1 delay, 1 universe, 3 category, 3 subcategory và 3 dataset — tất cả với **cùng một** reward. Alpha là một phép đo; các tầng dưới là những phần của lựa chọn đã sinh ra nó. Tầng mà alpha không chạm tới thì không được quan sát: alpha không đọc dataset nào của một category thì nói không gì về category đó.

### 11.12 Quyết định còn mở (chốt sau, khi có ledger sạch)

| # | Cần chốt | Chốt bằng gì |
|---|---|---|
| 1 | **Đại lượng phần thưởng** | phép kiểm định H₀ "mọi dataset cùng chất lượng" trên arm đều, sau khi trừ baseline |
| 2 | **\(T\)** (nhiệt độ) | bộ mô phỏng offline trên ledger sạch — **hiện code chạy \(T = 1\)** |
| 3 | **\(\varepsilon\)** (sàn) | như trên — **hiện code dùng hằng số `DRAW_FLOOR = 0.02`** (hạ từ 0.05 ngày 2026-12-20 sau đo offline; cộng vào trọng số trước khi chuẩn hoá, không phải xác suất tối thiểu) |
| 4 | **\(\gamma\)** (discount) | tần suất drift thật của BRAIN — **chưa biết** (§8B.9: \(\gamma=0.99\) chỉ giúp ở drift ≥ 1.5σ, và tệ hơn không discount khi không drift) |
| 5 | **Ngưỡng CUSUM \(h\)** | ≥10 theo mô phỏng, nhưng phải kiểm lại trên **phân phối reward thật** — mô phỏng dùng \(\sigma=1.0\) và reward Gaussian, còn reward thật có đuôi nặng |
| 6 | **Prior của hậu nghiệm** | phân phối hậu nghiệm trên ledger sạch, không phải một con số |
| 7 | **Ngưỡng loại bỏ** | hiện đề xuất `|sharpe| > 10` (định danh, tất định); cần kiểm bằng phân phối thật |
| 8 | **Tỷ lệ arm đều** | đã chốt **10%** (operator, 2026-11-30) |
| 9 | **Quy tắc luân chuyển của ledger** | ghi theo tháng (`field_ledger_YYYY-MM.jsonl`) — **đã hiện thực**; còn mở: số file giữ lại |

### 11.13 Bộ đếm và điều kiện dừng

Bổ sung vào §9 (bộ đếm cũ vẫn giữ nguyên):

| Bộ đếm | Cách đo | Kỳ vọng | Bắt được lỗi gì |
|---|---|---|---|
| **Yield của arm đều** | số alpha qua gate / số simulate, **riêng arm đều** | **không giảm** | tự củng cố — lỗi §11.6.3 |
| **Lệch baseline** | \(|\text{baseline}_{\text{mẫu chọn lọc}} - \text{baseline}_{\text{arm đều}}|\) theo ô | **≈ 0** | baseline trôi theo drift (§11.6.2) |
| **HHI của phân phối draw** | \(\sum_c \text{share}_c^2\) theo đợt | **không tăng** | hội tụ vào vài category |
| **Độ phủ dataset** | số dataset có ≥1 lần chọn / số dataset trong pool | **tăng** | cơ chế chỉ khai thác phần đã biết |
| **Tỷ lệ alpha bị loại** | số alpha không có reward (ngoài dải turnover, `|sharpe| > 10`, metric thiếu) / tổng | ổn định | nếu tăng, cổng đang lọc nhầm |
| **R² của mô hình trên arm đều** | | | nếu thấp, mô hình không giải thích được gì |

**Điều kiện dừng (bổ sung):**

- Nếu **yield của arm đều giảm** cùng yield toàn hệ thống trong 2 đợt liên tiếp ⇒ **dừng và gỡ cơ chế chọn theo điểm**, giữ lại ledger để đo lại.
- Nếu HHI của phân phối draw **tăng** ⇒ cơ chế đang hội tụ sai, dừng (đã có ở §9.2).
- Nếu **giả định tương tác nhỏ** bị arm 5% bác bỏ ⇒ mô hình phân cấp hiện tại không dùng được; phải chuyển sang attribution theo vai trò của field, không theo dataset.

### 11.14 Điều kiện để bắt đầu học

Cơ chế học **không** bắt đầu ngay khi có ledger đầu tiên. Điều kiện:

1. Ledger có **≥ 2 tuần** dữ liệu, và **arm đều đủ lớn** ở mỗi ô bối cảnh để mỗi tầng cache có \(n \geq 5\). (Câu này viết theo thời còn có baseline; nay không còn baseline — điều kiện còn lại là: **mỗi tầng cache phải đủ quan sát** để trung bình của nó có nghĩa.)
2. Mọi quyết định ở §11.12 được chốt **trên dữ liệu đó**, không phải trên corpus.

**Điều kiện này là điều kiện của đặc tả, chưa phải của code.** (2026-11-30) Cơ chế chấm điểm và cơ chế draw có trọng số **đã có trong code** (`Functions/evolve/scoring.py`, `Functions/evolve/weight_cache.py`), nhưng **code không kiểm tra điều kiện này**: cache được dựng từ ledger (`rebuild_from_ledger`) và draw đọc cache ngay khi nó có dòng đầu tiên, tức khi ledger có alpha đầu tiên. ⇒ **Cơ chế bật ngay khi ledger có alpha đầu tiên**, chứ không chờ 2 tuần. (2026-12-03: `_weights_from_ledger()` đã bị xoá — cache 6 tầng là cơ chế duy nhất.)

Hệ quả đo được trên ledger 24 alpha (2026-11-30): draw có trọng số **đã chạy**, nhưng mọi posterior có trung bình 0 (vì mỗi ô bối cảnh chỉ có 1 alpha arm đều), nên draw **về mặt phân phối** vẫn đều. Đây là trạng thái **an toàn**: ledger có 24 dòng thì cơ chế chưa học được gì đáng kể, nhưng nó cũng chưa hại gì.

(2026-12-03: với reward thô, quy tắc "ô chưa có alpha arm đều nào đo được thì ô đó không có baseline, không điền 0" **không còn tồn tại** — không có baseline để điền. Thay vào đó, một alpha arm đều đo được **luôn** dạy cache, kể cả alpha đầu tiên của một tầng.)

**Còn lại (chưa code, theo đặc tả):** (1) ngưỡng bật thật — khi nào thì hậu nghiệm đủ tin cậy để dùng; (2) fallback ô cha; (3) nhiệt độ \(T\) và hệ số discount \(\gamma\) (xem §11.12 #2 và #4) — hiện softmax chạy ở \(T = 1\) và **không** có discount, tức chưa có cơ chế chống drift nào chạy thật.

#### 11.14.1.1 Fallback ô cha và pool arm đều không đóng băng (2026-12-02)

Hai thứ đã viết vào code, cả hai đều là **hệ quả** của việc cache 6 tầng không dạy được gì.

**(a) Fallback ô cha.** Ô bối cảnh 5 thành phần có **5 082 ô lý thuyết**, và trên ledger thật 169 dòng chỉ **14/136** alpha có ô khớp đúng ⇒ `weights.csv` **chưa bao giờ được ghi**. Quy tắc fallback (đã chốt ở §11.14, chưa có code): ô thiếu mẫu dùng ô cha, và chuỗi ô cha là `(mode, region, delay, neutralization, decay)` → `(mode, region, delay, neutralization)` → `(mode, region, delay)` → `(mode, region)`. **Mode và region không bao giờ bị bỏ** — baseline trộn hai thị trường không nói gì về dữ liệu của thị trường nào.

Đo trên ledger thật: khớp đúng **14/136**; có fallback ô cha **101/136** (74 %).

**(b) Pool arm đều không đóng băng.** Pool được gieo từ ledger của quá khứ **và** alpha đều của chính run này được thêm vào khi đo được. Lý do: pool đóng băng ⇒ ô nào chưa có mẫu đều thì cả run đó không dạy được gì ⇒ **cache không bao giờ được ghi**, và cơ chế chỉ bắt đầu học từ run thứ hai. Cái giá của pool online: phần dư của một alpha phụ thuộc **lúc** nó được đo (alpha đo trước mẫu đều đầu tiên của ô không có gì để so).

**Điều này làm hai thang đo lệch nhau và phải nói rõ khi báo cáo:** cache học ở **mức tầng** (một quan sát có reward khác 0 là đủ), còn baseline học ở **mức ô bối cảnh** (cần một mẫu arm đều trong ô, hoặc trong ô cha).

#### 11.14.1 Cache 6 tầng đã nối vào draw (2026-12-01)

`WeightCache` ([`Functions/evolve/weight_cache.py`](../../../../Functions/evolve/weight_cache.py)) được đọc **một lần ở process cha** và truyền cho worker qua `ExpressionBuilder(cache=...)` ([`Functions/pipeline.py`](../../../../Functions/pipeline.py)). Worker **không** tự đọc file, và **không** tự ghi file — chỉ process cha ghi, sau khi ledger đã flush (§11.10 ràng buộc 2).

**Sáu tầng của cache đều dùng trong draw** (`region → delay → universe → category → subcategory → dataset`); tầng `field` vẫn bốc đều trong dataset (§11.8).

**Điều kiện "bắt đầu học" vẫn chưa có code kiểm tra** — và ở dạng cache 6 tầng thì điều kiện đó **lỏng hơn**, không chặt hơn: một tầng bắt đầu có xác suất khác 0 chỉ cần **một** quan sát có reward khác 0, không cần ô bối cảnh (mode, region, delay, neutralization, decay) đầy đủ. Đây là hệ quả có ý nghĩa: **cache học ở mức tầng, còn baseline học ở mức ô bối cảnh** — hai thang đo khác nhau, và phải không nhầm khi báo cáo.

**Việc dùng cache trong draw đã thay đổi hành vi của run khi cache không rỗng.** Run có cache = draw có trọng số ở cả sáu tầng; run không có cache = draw đều ở cả sáu tầng. Đây là hành vi mong muốn, nhưng nó có nghĩa là **mọi số đo của run phải nói rõ run đó có cache hay không** — nếu không, hai lần chạy khác nhau về mặt phân phối mà trông như cùng một cấu hình.

**Cache dựng lại từ ledger khi file không có** (`WeightCache.rebuild_from_ledger`, [§11.14.1.1](#111411-fallback-ô-cha-và-pool-arm-đều-không-đóng-băng-2026-12-02)): cache là dạng dẫn xuất của ledger, nên một máy mất file bắt đầu từ trạng thái ledger đã mô tả thay vì từ con số không. Cùng cách đo: pool arm đều gieo trước, rồi từng dòng đo so với pool đó. Đo trên ledger 169 dòng: cache dựng lại có **474 dòng** (dataset 158 · subcategory 139 · category 127 · universe 30 · delay 12 · region 8), 52 KB.

**Một alpha là một phiếu ở mỗi tầng.** Alpha đọc ba dataset của cùng một category cho category đó **một** phiếu, không phải ba: ba lần đọc là một phép đo của category, đọc ba lần. Không có dedupe thì một category được đọc nhiều lần trong một alpha sẽ nặng gấp số lần đọc.

---

## 12. Nguồn

**Code của dự án (đã đọc, đã trích dẫn ở trên):**
`Functions/constants.py`, `Functions/catalog/data.py`, `Functions/generation/expression_builder.py`, `Functions/generation/alpha_worker.py`, `Functions/submit/dispatcher.py`, `Functions/submit/result_store.py`, `main.py`, `config/scopes.yaml`, `config/taxonomy.yaml`, `cache/*/` (41 scope × 3 field type), `matrix_head100.csv`.

**Reference code (đọc để kiểm chứng, KHÔNG sửa):**
`Reference-System/worldquant-alpha-mining/miners/gp_tree/closed_loop.py`, `.../wq_pipeline/fitness.py`, `.../tests/test_field_attribution.py`, `Reference-System/worldquant-miner/generation_one/evolution/advanced_bandits.py`, `.../alpha_evolution_engine.py`.

**Tài liệu tham chiếu:**
Qi, Wang, Zhu — arXiv:2305.10718 (2023) · Trovo, Paladino, Restelli, Gatti — JAIR 2020, doi:10.1613/jair.1.11407 · Raj & Kalyani — arXiv:1707.09727 · Pan et al. — doi:10.18653/v1/2026.findings-acl.565 · Sharma, Dhamal, Jain — arXiv:2605.00762 · arXiv:2604.02986 (reward hacking khi đảo dấu advantage).

**Repo cộng đồng (đọc README, số liệu tự báo cáo):**
`Ewan-Sutherland/WorldQuant---International-quant-competition-2026` · `ChenNachuan/WorldQuant` (Log+MinMax+Softmax T=0.12) · `lavender1203/worldquant-alpha-aiac` · `zhutoutoutousan/worldquant-miner`.

**Số đo trong tài liệu:**
§2 đo ngày 2026-11-29 từ cache trên đĩa: §2.1–2.2 trên `cache/USA_1_TOP3000/matrix/` (34 119 dòng), §2.3 trên **toàn bộ 123 snapshot** (41 scope × 3 field type), §2.5–2.6 bằng mô phỏng draw thật (region → delay → universe → category → field) trên 100 run. §4.1–4.3 lấy từ `Diary/methodology.md` entry 2026-11-19T19:20:37Z (đo trên 493 alpha, 2026-11-19). §2.3.5 và §8.3 là ước lượng theo công thức, không phải số đo.

**Mô phỏng §8B (ngày 2026-11-29)** — thế giới giả theo cấu trúc catalog thật: 211 dataset MATRIX, 16 category, 684 cặp `(dataset, region)` tồn tại thật, pool 5 region (USA, GLB, EUR, KOR, IND), 90 alpha/run × 2–3 field, 300 run, 6–8 seed. Sự thật ẩn \(\mu_d \sim \mathcal{N}(\mu_c, 0.9^2)\), nhiễu quan sát \(\epsilon \sim \mathcal{N}(0, 1)\). **Đây là mô phỏng, không phải thực nghiệm** — giới hạn ở §8B.11.

**Mô phỏng §8B.9 (red-team chống drift, ngày 2026-11-29)** — thế giới giả riêng: 3 group, 18 dataset, 6 category, \(\sigma = 1.0\), 250 run, drift một lần ở run 150, 16 seed ghép cặp. Metric `regret` (khoảng cách tới oracle) và `share_drifted` (tỷ lệ lượt chọn rơi vào dataset bị drift — độc lập với baseline). Các phát hiện về baseline, CUSUM và \(\gamma\) ở đây là **bằng chứng cơ chế trên thế giới giả**, không phải bằng chứng cơ chế có ích trên BRAIN.

**Số đo §8C (ngày 2026-11-29)** — đo trên máy này: ghi lại `npz` 684 dòng = 1.23 ms/lần; append jsonl = 0.05 ms/dòng; kích thước 2.5 KB (npz) và 11 MB/năm (jsonl 250 000 dòng). Quy mô ledger ước lượng ở 6 run/ngay × 365 ngay.
