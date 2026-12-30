# Số đo: lấy mẫu Data Field

> **Tài liệu này đã được tách.** Phần **đo thật** (số đo trên API, kết quả cache) nằm ở `research/results/data-field-sampling-measurements.md`. Phần **cách làm đã chốt** (pipeline đang chạy, eligibility, reproducibility) nằm ở `research/methodology/data-field-sampling.md`. Phần **chưa chốt** (bias hai chiều, phân phối mẫu, quyết định còn mở) nằm ở `research/concept/data-field-sampling-open-questions.md`.

Ngữ cảnh: [platform/data-description.md](../../platform/catalog/data-description.md) mô tả cấu trúc catalog của BRAIN.

Phạm vi: **chỉ về data**. Chưa đụng tới cách dựng alpha expression hay cách simulate.

---
## 1. Số đo nền (đo trên API thật, scope `EQUITY / USA / delay 1 / TOP3000`)


| Phép đo                           | Kết quả                                                    |
| --------------------------------- | ---------------------------------------------------------- |
| Số field trong 1 GET không filter | **75 926** (`count` khớp `len(results)`, 75 926 id unique) |
| Payload / thời gian               | 41.4 MB / 5.5 s                                            |
| RAM peak khi parse                | ~322 MB                                                    |
| Số dataset                        | 286 (274 tên khác nhau → có dataset trùng tên)             |
| Category / subcategory            | 16 / 41                                                    |
| Id prefix distinct                | 1 278                                                      |




### 1.1 Ràng buộc API (đã dò, tất cả đều trả lỗi rõ ràng)


| Query                                     | Kết quả                                                               |
| ----------------------------------------- | --------------------------------------------------------------------- |
| `/data-fields?<scope>` (không `limit`)    | `200`, ra trọn 75 926 records, `count` = 75 926                       |
| `/data-sets?<scope>` (không `limit`)      | `200`, 286 records, 0.41 MB                                           |
| `?limit=50`                               | `200`, nhưng `count` bị **cap 10 000** (không phải số thật)           |
| `?limit=75`                               | `400 "Invalid query: pagination limit too high."`                     |
| `?limit=1&offset=9990`                    | `400 "Invalid offset. Please use filters to narrow down the result."` |
| `?search=news&limit=50&offset=50`         | `200`, nhưng `search` có cap `offset + limit ≤ 100`                   |
| có filter mà **không** `limit`            | `400 "Invalid query"`                                                 |
| `?type=MATRIX&limit=50&offset=20000`      | `400` — cửa sổ filter chỉ 10 000 item                                 |
| `?sort=`, `?order=`, `?random=`, `?seed=` | `400 "Invalid query"` — server **không** hỗ trợ sort/random           |




### 1.2 Bẫy filter âm thầm — nguy hiểm nhất

Theo `OPTIONS /data-fields`, filter hợp lệ về mặt schema là `dataset.id`, `category.id`, `subcategory.id`… Nhưng thực tế server chỉ thực sự lọc với key **phẳng**:


| Query                                 | `count` | 50 record trả về                                | Có lọc?         |
| ------------------------------------- | ------- | ----------------------------------------------- | --------------- |
| `&category=model`                     | 10 000  | 50/50 `category=model`                          | ✅               |
| `&category=fundamental`               | 10 000  | 50/50 `category=fundamental`                    | ✅               |
| `&category=pv`                        | 10 000  | 50/50 `category=pv`                             | ✅               |
| `&subcategory=model-valuation-models` | 886     | 5/5 đúng subcategory                            | ✅               |
| `&dataset=model109`                   | 544     | 50/50 `dataset=model109`                        | ✅               |
| `&type=MATRIX`                        | 10 000  | 50/50 `type=MATRIX`                             | ✅               |
| `&type=VECTOR`                        | 10 000  | 50/50 `type=VECTOR`                             | ✅               |
| `&category.id=model`                  | 10 000  | trộn `model`/`fundamental`/`earnings`/`analyst` | ❌ **bị bỏ qua** |
| `&dataset.id=model109`                | 544     | đúng (riêng `dataset.id` lại chạy)              | ✅               |
| `&category.name=Model`                | 10 000  | trộn lẫn                                        | ❌ **bị bỏ qua** |


**Hệ quả:** code ghi `category.id=…` sẽ chạy trơn tru, trả HTTP 200, nhưng lấy sai tập dữ liệu — kiểu bug im lặng tệ nhất. Mọi filter phải dùng key phẳng, và **phải verify bằng cách kiểm tra giá trị trong record trả về**, không tin `count`.

### 1.3 Hệ quả kiến trúc

Vì (i) không có sort/random phía server, (ii) filter bị giới hạn cửa sổ 10 000, (iii) `count` bị cap khi có `limit` — **không thể enumerate hết một tập lọc lớn qua API**.

⇒ Quyết định kiến trúc số 1: **tải 1 lần toàn bộ scope (không filter), cache xuống đĩa, mọi lọc và lấy mẫu thực hiện local.** Pipeline hiện tại chọn cách này — xem §3.

---



## 2. Chiều thật của frame



### 2.1 `region` / `delay` mới là chiều lọc thật

Đo trực tiếp trên tập id:


| So sánh                            | Kích thước       | Intersection | Jaccard   |
| ---------------------------------- | ---------------- | ------------ | --------- |
| `USA/1/TOP3000` vs `USA/1/TOP500`  | 75 926 vs 75 926 | **75 926**   | **1.000** |
| `USA/1/TOP3000` vs `USA/0/TOP3000` | 75 926 vs 16 636 | 13 547       | 0.152     |
| `USA/1/TOP3000` vs `EUR/1/TOP2500` | 75 926 vs 35 225 | 21 419       | 0.239     |


- `delay` cắt rất mạnh: **62 379 field (82 %) chỉ tồn tại ở delay 1**, không có ở delay 0.
- `region` gần như tách rời: overlap 21 419 chủ yếu là nhóm `model` / `pv` dùng chung.

⇒ **Frame hiệu dụng là 16 cặp** `(region, delay)`**, không phải 44 scope.** `universe` quyết định *backtest chạy trên tập instrument nào*.

### 2.2 `universe` *không* hoàn toàn bỏ qua — đo lại trên cache

Các universe của cùng `(region, delay)` trả về **cùng một** `catalog_frame_id` — hash nội dung các field trước khi lọc coverage — **trừ một ngoại lệ đo được**:


| Scope            | `catalog_total` | `catalog_frame_id` |
| ---------------- | --------------- | ------------------ |
| `USA_1_TOP3000`  | 75 926          | `c7cc3b2e`         |
| `USA_1_TOP1000`  | 75 926          | `c7cc3b2e`         |
| `USA_1_TOP2000`  | 75 926          | `c7cc3b2e`         |
| `USA_1_TOP500`   | 75 926          | `c7cc3b2e`         |
| `USA_1_TOP200`   | 75 926          | `c7cc3b2e`         |
| `USA_1_TOPSP500` | **74 769**      | `d411bf99`         |


`TOPSP500` (super-sector, không phải cap của instrument count) có ít field hơn 1 157 và tập id của nó là **tập con thật** của `TOP3000`: 35 866 MATRIX eligible trong `TOPSP500`, 36 854 ở `TOP3000`, intersection đúng bằng 35 866, phần chỉ có ở `TOP3000` là 988, phần chỉ có ở `TOPSP500` là **0**.

**Kết luận đã sửa so với bản tài liệu cũ:** "universe không lọc gì" chỉ đúng với các cap dựa trên số lượng instrument, **không** đúng với `TOPSP500`. Không nên suy rẛng rộng rằng mọi universe trong một `(region, delay)` chia sẻ tập id.

### 2.3 Còn cần kiểm tra

Với `delay = 0` (non-delayed), danh sách field là *tập con* của `delay = 1` hay bản khác nhau về nội dung? Đo được: `USA/0 − USA/1` = 3 089 field → **có** field chỉ tồn tại ở delay 0.

---



## 3. Mô tả dữ liệu field (đã đo)

**Key presence trên 75 926 record:**

```
id 75926 · description 75926 · dataset 75926 · category 75926 · subcategory 75926
region 75926 · delay 75926 · universe 75926 · type 75926 · coverage 75926
userCount 75926 · alphaCount 75926 · pyramidMultiplier 75926 · themes 75926
dateCreated 75926 · dateCoverage 72667          ← thiếu 3 259 record (4.3 %)
```

`type`**:** MATRIX 57 356 · VECTOR 16 514 · GROUP 2 041 · SYMBOL 8 · UNIVERSE 7

`category`**:** model 18 971 · analyst 17 215 · pv 12 825 · fundamental 11 041 · other 9 203 · news 2 548 · sentiment 1 207 · risk 941 · option 619 · earnings 588 · socialmedia 232 · insiders 185 · macro 153 · shortinterest 110 · institutions 86 · imbalance 2

**Category × type:**


| category      | n      | MATRIX | VECTOR | GROUP | SYM | UNIV |
| ------------- | ------ | ------ | ------ | ----- | --- | ---- |
| model         | 18 971 | 16 517 | 2 449  | 1     | 4   | —    |
| analyst       | 17 215 | 11 184 | 6 031  | —     | —   | —    |
| pv            | 12 825 | 11 357 | 617    | 840   | 4   | 7    |
| fundamental   | 11 041 | 7 993  | 3 048  | —     | —   | —    |
| other         | 9 203  | 6 238  | 1 765  | 1 200 | —   | —    |
| news          | 2 548  | 637    | 1 911  | —     | —   | —    |
| sentiment     | 1 207  | 1 065  | 142    | —     | —   | —    |
| socialmedia   | 232    | 111    | 121    | —     | —   | —    |
| risk          | 941    | 920    | 21     | —     | —   | —    |
| option        | 619    | 619    | —      | —     | —   | —    |
| earnings      | 588    | 357    | 231    | —     | —   | —    |
| insiders      | 185    | 118    | 67     | —     | —   | —    |
| macro         | 153    | 105    | 48     | —     | —   | —    |
| shortinterest | 110    | 79     | 31     | —     | —   | —    |
| institutions  | 86     | 54     | 32     | —     | —   | —    |
| imbalance     | 2      | 2      | —      | —     | —   | —    |


`coverage`**:** min 0.0 · p10 0.50 · median 0.894 · p90 1.0 · max 1.0
→ `coverage == 0`: **82 field** (chết) · `< 0.5`: 5 565 · `≥ 0.95`: 30 291

`dateCreated`**:** 2022-05 → 2026-04. Đáng chú ý: **22 736 field tạo trong 2026-03**, 4 042 trong 2026-04 → catalog có dòng chảy mạnh, không phải tập tĩnh.

`id`**:** 100 % khớp `[a-z0-9_]`, độ dài 3–95 (median 29), 75 926 id unique. Không cần sanitize.

`userCount` **/** `alphaCount`**:** **25 549 field (33.6 %) có cả hai bằng 0** — chưa ai từng dùng. Số này **bằng nhau tuyệt đối** giữa hai cột (không field nào user>0 mà alpha=0) → có vẻ server dùng chung một cờ "đã dùng".

---



