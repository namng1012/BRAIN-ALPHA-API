# Cách làm: lấy mẫu ngẫu nhiên Data Field

> **Tài liệu này đã được tách.** Phần **đo thật** (số đo trên API, kết quả cache) nằm ở `research/results/data-field-sampling-measurements.md`. Phần **cách làm đã chốt** (pipeline đang chạy, eligibility, reproducibility) nằm ở `research/methodology/data-field-sampling.md`. Phần **chưa chốt** (bias hai chiều, phân phối mẫu, quyết định còn mở) nằm ở `research/concept/data-field-sampling-open-questions.md`.

Ngữ cảnh: [platform/data-description.md](../../platform/catalog/data-description.md) mô tả cấu trúc catalog của BRAIN.

Phạm vi: **chỉ về data**. Chưa đụng tới cách dựng alpha expression hay cách simulate.

---
## 1. Pipeline (đã triển khai)

```
[1] FETCH        GET /data-fields?<scope> + /data-sets?<scope>   (không limit)
                 1 session phục vụ mọi scope; 2 request / scope
[2] MERGE        ghép dataset-only columns vào /data-fields bằng datasetid
[3] FILTER       coverage > MIN_COVERAGE và dateCoverage > MIN_COVERAGE
                 → bỏ trước khi tách theo type
[4] SNAPSHOT     1 thư mục / (scope, field type): TXT + mmap + offset index
[5] SAMPLE       rng = default_rng(seed); choice(n_rows, replace=False)
[6] OUTPUT       fieldid + frame_id đủ để replay
```

Chỉ stage 5 là random; stage 1–4 deterministic. Toàn bộ chi phí nằm ở stage 1.

### 1.1 Ba tầng class (`Functions/catalog/data.py`)


| Tầng      | Class            | Trách nhiệm                                                                  |
| --------- | ---------------- | ---------------------------------------------------------------------------- |
| Transport | `CatalogAPI`     | session, rate limit 1 req/s, `OPTIONS /simulations` để enumerate scope       |
| Catalog   | `BrainData`      | flatten nested JSON thành frame phẳng; endpoint `/data-sets`, `/data-fields` |
| Pipeline  | `CatalogBuilder` | fetch → lọc → cache → sample. **Không sở hữu session.**                      |


`CatalogBuilder` nhận `BrainData` qua tham số thay vì kế thừa, vì platform giới hạn login (5/phút, 25/ngày) và class này phải dựng được với `data=None` cho đường offline.

### 1.2 Scope: snapshot tự refresh

`config/scopes.yaml` là **snapshot** của `OPTIONS /simulations` (41 scope). Một scope mà platform đã bỏ sẽ làm request catalog fail chứ không bị bỏ qua âm thầm — đây là hành vi cố ý.

**Refresh (thêm 2026-11-24):** `CatalogBuilder.run()` gọi `refresh(data)` **trước** khi duyệt scope. Run online (`data` khác None) đọc `OPTIONS /simulations` một lần và ghi lại file nếu platform đã đổi; `CatalogBuilder.reload_scopes()` đọc lại file nên run vẽ từ scope của platform **hiện tại**, và một scope platform vừa thêm được tải luôn trong chính run đó. Run offline (`data=None`) không refresh: không có session thì không có gì để hỏi.

Chi phí: 1 request read-only, 0 login. File chỉ được ghi khi nội dung khác — file đổi mỗi run là file không ai đọc diff được.

**Cấu trúc file:** một entry cho mỗi cặp `(region, delay)`, mỗi entry liệt kê `universes` hợp lệ của cặp đó — 17 entry, bung ra 41 scope. `CatalogBuilder` bung ra danh sách phẳng 41 scope vì cache và request catalog đều định danh scope bằng bộ ba đầy đủ. Cấu trúc 3 tầng khớp với cách API publish settings, và nó là hình thái của draw: region → cặp (region, delay) → universe.

### 1.3 Vì sao lọc trước, tách sau

`fetch_scope` lọc coverage **trước** khi tách theo `type`, nên **mỗi archive chỉ chứa row đã eligible**. Đổi thứ tự sẽ khiến archive chứa field không đủ dùng, và `sample_field_ids` sẽ phải lọc lại lúc sample.

Hệ quả cần nói rõ: `sample_field_ids` **không kiểm tra ngưỡng lần nữa**. Archive ghi bởi `fetch_scope` thì mọi row đều hợp lệ, nên không còn một bước lọc ngưỡng thứ hai trong pipeline.

---



## 2. Eligibility — quyết định đã code

`CatalogBuilder(min_coverage)` lọc bằng một ngưỡng duy nhất, áp cho **cả hai** cột:

```python
eligible = (fields["coverage"] > min_coverage) & (fields["dateCoverage"] > min_coverage)
```


| Tiêu chí                 | Dữ liệu                        | Code hiện tại                           | Ghi chú                                   |
| ------------------------ | ------------------------------ | --------------------------------------- | ----------------------------------------- |
| `coverage`               | p10 = 0.50                     | `> MIN_COVERAGE`                        | `main.py` đặt `MIN_COVERAGE = 0.8`        |
| `dateCoverage`           | thiếu 4.3 %                    | `> MIN_COVERAGE`                        | NaN fail so sánh → tự động bị loại        |
| `type`                   | xem §3                         | tách 3 archive: MATRIX / VECTOR / GROUP | **không** lọc bỏ type nào                 |
| `userCount`/`alphaCount` | 25 549 field = 0               | **không lọc**                           | xem `../concept/data-field-sampling-open-questions.md` §1                                    |
| `dateCreated`            | 2026-03/04 có 26 778 field mới | không lọc                               | data-snooping risk, ghi lại chứ không lọc |
| `id`                     | 100 % sạch                     | không lọc                               | —                                         |


**Ngưỡng dùng** `>` **chứ không phải** `>=`**.** Với `MIN_COVERAGE = 0.8`, đây là ngưỡng nghiêm hơn đề xuất `≥ 0.5` của tài liệu cũ. Chênh lệch này là quyết định nghiên cứu, chưa có lý do sinh học — xem §4.

**Ba type được cache đều nhau.** Bản tài liệu cũ đề xuất MATRIX-only với lý do "VECTOR cần chính sách aggregate riêng". Code hiện tại lưu cả ba. Đây là lựa chọn *giữ lựa chọn*: pipeline không quyết type nào hợp lệ, việc đó để cho tầng alpha.

### 2.1 Số eligible thực tế trong cache

Đọc từ `cache/` ngày 2026-11-06, tổng 41 scope. Archive trên đĩa được fetch với `MIN_COVERAGE = 0.7`, nên cột "trong cache" là số dòng đã lọc ở 0.7 và cột "còn lại ở 0.8" là số dòng trong đó vẫn vượt ngưỡng 0.8 hiện tại:

| Type   | Trong cache (lọc ở 0.7) | Còn lại ở 0.8 |
| ------ | ----------------------- | ------------- |
| MATRIX | 460 153                 | 400 772       |
| VECTOR | 139 925                 | 90 299        |
| GROUP  | 39 274                  | 36 732        |

Vài scope đơn lẻ, để thấy độ lệch giữa scope:

| Scope             | catalog_total | MATRIX eligible | VECTOR | GROUP |
| ----------------- | ------------- | --------------- | ------ | ----- |
| `USA_1_TOPSP500`  | 74 769        | 33 162          | 6 757  | 1 621 |
| `ASI_1_MINVOL10M` | 23 512        | 6 412           | 2 060  | 1 393 |

**Vì sao VECTOR mất nhiều nhất:** `dateCoverage` của field vector thường thấp hơn field matrix — vector gắn với một bội số mã, nên lịch sử của nó thường ngắn hơn. Ở `USA_1_TOPSP500`, VECTOR rớt từ 9 167 xuống 6 757 (giữ 74 %) trong khi MATRIX giữ 92 %. Vì `MIN_POOL_SIZE` là 3, pool vector vẫn đủ ở mọi scope đã kiểm, nhưng đây là thứ cần theo dõi nếu ngưỡng còn tăng.


Mỗi archive giữ `catalog_total` (số trước khi lọc) và `catalog_frame_id` (hash tập field trước khi lọc), nên vẫn truy được filter đã loại bao nhiêu.

---



## 3. Reproducibility



### 3.1 `frame_id` chứ không chỉ seed

Catalog là mục tiêu động (4 042 field mới trong 2026-04). Cùng `seed = 42` ở tuần sau sẽ ra bộ khác.

```
frame_id = sha256("\n".join(sorted(field_ids)))[:8]
```

Cache lưu **hai** hash khác nhau, và phân biệt này quan trọng:


| Hash               | Hash cái gì                              | Ví dụ `USA_1_TOPSP500`                                   |
| ------------------ | ---------------------------------------- | -------------------------------------------------------- |
| `catalog_frame_id` | toàn bộ field **trước** khi lọc coverage | `d411bf99`                                               |
| `frame_id`         | field **đã lọc** trong riêng archive đó  | MATRIX `d08d2f41` · VECTOR `fb679e43` · GROUP `f55798bc` |


Hai scope có cùng `catalog_frame_id` nghĩa là cùng tập field; archive MATRIX và VECTOR của một scope có `frame_id` khác nhau là bình thường vì tập id khác nhau.

### 3.2 Seed

`sample_field_ids(seed=None)` lấy entropy từ OS CSPRNG (`os.urandom(8)`), không gắn vào hằng số cố định. Seed thực tế được in ra cùng kết quả để replay bit-exact. **Cùng seed trên hai snapshot khác sẽ cho field khác** — đó là hành vi đúng, vì seed chỉ có nghĩa khi đi kèm `frame_id`.

### 3.3 Draw trả về metadata đầy đủ

`sample_field_ids` trả **một DataFrame, một dòng cho mỗi field được bốc**, mang **toàn bộ 19 cột** mà archive giữ: `fieldid`, `type`, `field_description`, `categoryid`, `categoryname`, `subcategoryid`, `subcategoryname`, `datasetid`, `datasetname`, `dataset_description`, `coverage`, `dateCoverage`, `dataset_valueScore`, `pyramidMultiplier`, `region`, `delay`, `universe`, `dateCreated`, `dataset_dateUpdated`. Thứ tự dòng là thứ tự bốc.

Áp dụng cho cả ba field type (`MATRIX`, `VECTOR`, `GROUP`) — không có ngoại lệ nào.

Trước đây hàm trả `list[str]` (chỉ `fieldid`) và bỏ phần metadata vốn đã nằm trên đĩa. Metadata đó là đầu vào cho tầng heuristic sau này.

**Chi phí đo được** (`USA_1_TOP3000`, archive MATRIX, 36 854 dòng) — đo trên định dạng `.npz` cũ, giữ lại để so sánh với bảng ở §4:

| Cách đọc | Thời gian | Memory |
| --- | --- | --- |
| `fieldid` only (cách cũ) | 0.016 s | 2.9 MB |
| sample n=6, đủ 19 cột | 0.173 s | — |
| toàn bộ 19 cột, toàn archive | 0.332 s | 69 MB |

Đọc metadata cho vài dòng gần như miễn phí so với trước: mỗi cột là một member riêng của `.npz`, nên `np.load` phải decompress **cả cột** bất kể lấy bao nhiêu dòng. Đọc cột `field_description` (text dài) cho 6 dòng tốn gần bằng đọc 19 cột cho 36 854 dòng.

### 3.4 Cắt theo `dataset_valueScore`

`CatalogBuilder(max_value_score=..., min_value_score=...)` giữ lại khi bốc những field có `min_value_score <= dataset_valueScore <= max_value_score` (`None` tắt từng cắt). `main.py` đặt `MAX_VALUE_SCORE = 4` và `MIN_VALUE_SCORE = 1`.

Cắt áp dụng lúc **bốc** (`drawable_positions`, dùng chung cho `sample_field_ids` và `_pool_size`), không phải lúc fetch, nên cache trên đĩa không đổi và có hiệu lực ngay trên snapshot cũ. Khác với `MIN_COVERAGE` (cắt lúc fetch, đã nằm trong archive).

`dataset_valueScore` là score của **dataset**, không phải của field: mọi field cùng dataset có cùng score. Đo trên 123 archive đang có (41 scope × 3 type): không có NaN, score từ 1.0 đến 8.0 (MATRIX, VECTOR) và 1.0 đến 6.0 (GROUP). Cắt `score <= 4` giữ 346 227/394 919 dòng MATRIX (87.7 %), 81 788/89 360 VECTOR (91.5 %), 30 105/35 786 GROUP (84.1 %) — tổng 458 120 dòng.

**Cắt là `<=` không phải `<`.** Trước 2026-11-27 điều kiện là `score < 4`, nên 107/296 dataset có score **đúng 4.0** bị loại — trong đó `ai_equity_alpha`, `analyst10`, `analyst_consensus`. Hệ quả đo được: một `DATASET` có trong `config/taxonomy.yaml` vẫn không dùng được ở một scope, và lỗi báo ra là `THEME_FIELD=['model'] has no field in ...` — sai tầng (thiếu tầng 4 trong khi tầng 6 mới là tầng hỏng). Đổi sang `<=` làm pool lớn hơn 26.4 % (362 490 → 458 120 dòng), và lỗi giờ báo đúng tầng.

Hệ quả: pool nhỏ đi, nên `MIN_POOL_SIZE` có thể loại thêm field type ở scope nhỏ; `pools` in ra ở đầu `main` đã phản ánh số sau cắt.

**`MIN_VALUE_SCORE = 1` hiện không cắt gì.** Score thấp nhất trong catalog là 1.0, nên điều kiện `dataset_valueScore >= 1` luôn đúng và tập giữ được **đúng bằng** tập của `score <= 4`: 346 227 / 81 788 / 30 105 dòng (đo trên cache). Cắt dưới chỉ có tác dụng nếu `MIN_VALUE_SCORE` được nâng lên 2 trở lên.

`MIN_VALUE_SCORE` là chiều ngược của `MAX_VALUE_SCORE`: nó loại các dataset rẻ nhất và giữ lại dataset platform đánh giá cao. Đặt `MIN_VALUE_SCORE = None` trả về hành vi chỉ cắt trên.

---



## 4. Chi phí vận hành


| Việc                                        | Quy mô                            |
| ------------------------------------------- | --------------------------------- |
| Tải 1 scope lớn                             | 41 MB / 5.5 s                     |
| Tải 1 scope nhỏ (`USA/0/TOP3000`)           | 8.9 MB                            |
| Tải 16 cặp `(region, delay)`                | ~150–250 MB, ~2–3 phút            |
| Toàn bộ 41 scope trong `config/scopes.yaml` | 2 request / scope = 82 request    |
| Rate limit                                  | 1 req/s → **không phải nút thắt** |
| RAM lúc parse                               | ~322 MB peak (đo thật)            |


Sau khi cache một lần, mọi lần sample chỉ đọc local → gần như tức thì.

Cache format là **TXT + mmap + offset index**, không phải parquet: `pyproject.toml` không có `pyarrow`. Mỗi cột string là một file UTF-8 (một record mỗi dòng) kèm một index `uint64` của byte offset; mỗi cột numeric là một mảng thô của dtype riêng. Draw lấy dòng theo vị trí nên đi qua index, không phải quét file.

Ba điều kiện của định dạng này:

- **Thứ tự là bất biến.** Vị trí dòng trong mọi cột phải chỉ cùng một field, vì draw chọn field theo vị trí.
- **Giá trị có xuống dòng được escape** (`\n`, `\r`, `\\`). 366 mô tả field trên đĩa mang CRLF, nên record luôn là một dòng.
- **Publish atomic.** Dữ liệu của generation mới được rename vào trước, manifest tên generation được thay sau: reader thấy snapshot cũ hoặc snapshot mới, không bao giờ thấy nửa nào.

**Chi phí đo được** (`USA_1_TOP1000`, MATRIX, 34 119 dòng, 19 cột):

| Cách đọc | `.npz` (cũ) | TXT + mmap |
| --- | ---: | ---: |
| `take` 25 dòng, 10 cột | 18.0 ms | 0.09 ms |
| Quét 14 cột string | 89.2 ms | 14.1 ms |
| Disk (toàn cache, 123 snapshot) | 28.2 MB | 592 MB |
| RAM decode `<U` của `field_description` | 148.8 MB | 0 (mmap + page cache) |

Đổi lại là **disk lớn hơn ~21×** (TXT thô, không nén) và **draw nhanh hơn ~200×**, RAM gần bằng 0 vì file nằm trên đĩa và OS page cache giữ nó.

**TTL không đổi theo định dạng.** Snapshot cũ hơn `CATALOG_MAX_AGE_SECONDS` (15 ngày) vẫn được tải lại y như cũ: tuổi đọc từ `fetched_at` trong `meta.json`, `stale_scopes()` quyết định refetch, và `LOGIN_ALLOW=False` vẫn pin snapshot cũ. Khi tải lại, snapshot mới là **generation mới** (`g0001 → g0002`) trong cùng định dạng, không phải ghi đè.

---



## 5. Ghi chú lịch sử

- Số đo §1 lấy từ API thật ngày **2026-10-21**, scope `EQUITY / USA / delay 1 / TOP3000` trừ khi ghi rõ khác. Số eligible §2.1 đọc từ `cache/` ngày **2026-10-23**. Phần đo còn lại của tài liệu gốc nằm ở `../results/data-field-sampling-measurements.md`.
- Bản đầu tiên của tài liệu này (`random-field-pipeline-proposal.md`) là **ý tưởng + số đo kiểm chứng giả định**, đã bị thay thế sau khi phần lớn ý tưởng được code. Kết luận đã sửa: "universe không lọc gì" — xem `../results/data-field-sampling-measurements.md` §2.2.
- Phần mở rộng (expression, simulation) **chưa đề cập** — cố ý, để tách bạch vấn đề data với vấn đề alpha.

