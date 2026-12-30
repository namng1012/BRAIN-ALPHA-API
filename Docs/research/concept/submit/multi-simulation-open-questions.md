# Multi-simulation: quyết định có dùng hay không

> **Số đo nền**: `../results/multi-simulation-measurements.md` (đo 2026-11-26 trên platform thật).
> **Cơ chế**: `../../platform/ace-simulation.md`.
> **Cơ chế của dự án**: [`../../system/submit-pipeline.md`](../../../system/submit/submit-pipeline.md) §7.
> Tài liệu này ghi những gì **chưa chốt** — các quyết định cần người quyết, và những số chưa đo.
>
> **Cập nhật 10/12/2026:** multi-simulation là đường **mặc định của cả ba mode** (`SIM_MODE=multi`); `single` chỉ còn là lối thoát theo knob. Các quyết định §4.2, §4.3, §4.4 đã chốt và được ghi tại chỗ. Phần còn mở: §3.1 (tỉ lệ child lỗi), §3.3 (đo phương án "cứu" child), §5. §4.5 (`SUBMIT_SLOTS`) đã bị thay bằng thiết kế trần batch của §7.2 trong `submit-pipeline.md`.
>
> **Cập nhật 11/12/2026:** mode thứ tư `spa-regular` cũng đi multi theo mặc định (10 alpha/batch, GLB 4), nên câu "cả ba mode" ở dưới đọc là "mọi mode". Mode này chốt một scope trước khi sinh alpha, nên run của nó không bao giờ trộn vùng — xem [`../../system/spa-regular.md`](../../../system/submit/spa-regular.md).

## 1. Tóm tắt tình hình

Đo trên platform cho thấy multi-simulation **tăng tốc thật**: 70 alpha trong 337 s (7 multi(10)) so với 3 alpha trong 177 s (3 single). Cơ chế: platform xử lý một batch trong thời gian gần bằng một alpha đơn lẻ.

Vì vậy từ 08/12/2026 mode `theme` **dùng multi**; từ 10/12/2026 **cả ba mode đều multi theo mặc định** (`theme`/`theme-regular`: 10 alpha/batch, GLB 4; `regular`: 4 alpha/batch ở mọi vùng), còn đường single giữ lại sau knob `SIM_MODE=single`. Rủi ro cũ — một child lỗi làm cả batch hỏng — **được chấp nhận có chủ ý**: các alpha sống sót vẫn được đo, alpha chết nhận dòng riêng, và không alpha nào được POST lại ngoài batch.


## 2. Những gì đã biết chắc (không cần đo lại)

| | |
|---|---|
| Giới hạn slot của platform | **8**, toàn cục, không tách theo region+delay |
| Một multi(10) chiếm mấy slot | **1** |
| Số alpha tối đa một multi | **10** (`>10` ⇒ 400) — **giống nhau ở cả 17 region** |
| Điều kiện bắt buộc | cùng `region` + cùng `delay` (universe và setting khác tự do) |
| Một child lỗi | cả batch `ERROR`, các child khác `CANCELLED` |
| Một setting sai | `400` **trước khi** chạy ⇒ không mất alpha nào |
| Chi phí đo lường | 0,36 s / alpha, 20 GET liên tiếp đều 200 |
| Multi có hỏng ở region nào không | **không** — 17/17 cặp region/delay cho `COMPLETE` 10/10 alpha |

## 3. Những gì phải đo trước khi quyết

### 3.1 Tỉ lệ child lỗi

Đây là con số quyết định toàn bộ. Với một batch 10:

- 1 alpha lỗi ⇒ mất **10** alpha (9 alpha tốt bị hủy theo).
- Single ⇒ mất **1**.

Để multi còn đáng, cần: `tỉ_lệ_lỗi × 10 < 1` ⇒ tỉ lệ lỗi dưới **10 %**.

**Chưa đo.** Run thật 25/11 có 486 dòng trong `total_fail_alphas.csv`, nhưng phần lớn là `sharpe_below_threshold` (một **kết luận**, không phải lỗi), không phải `simulation_error` / `measurement_error`. Cần đếm riêng các outcome là lỗi hệ thống.

### 3.2 Độ trễ theo từng region+delay — **ĐÃ ĐO 26/11**

Đo tuần tự trên **cả 17 cặp (region, delay)**, dùng field id thật của cache từng region:

| | single (s) | multi10 (s) | ratio |
|---|---:|---:|---:|
| nhanh nhất | 73,2 (USA/1) | 85,5 (USA/0) | |
| chậm nhất | 657,5 (HKG/1) | 344,7 (HKG/1) | |

Nền backtest khác nhau **gần 9×** giữa các region (73 s → 657 s). Đây là đặc tính của region, **không** phải của multi.

Ratio multi/single dao động **0,52x–1,79x quanh 1,0**: có scope multi nhanh hơn (USA/0 0,59x, HKG/1 0,52x, GLB/1 0,62x, ASI/1 0,67x), có scope multi chậm hơn (USA/1 1,58x, GBR/1 1,76x, CHN/1 1,79x, DEU/0 1,79x). **Không region nào lợi rõ rệt, không region nào bị bất lợi.**

Hệ quả cho thiết kế: **không có lý do để chia batch nhỏ hơn cho region chậm** — độ trễ đó là của backtest, không phải của cơ chế batch. Chi tiết: `../results/multi-simulation-measurements.md` §9.2.

### 3.3 Chi phí của việc "cứu" child lỗi

Nếu chấp nhận multi, có thể **cứu** child lỗi bằng cách POST lại riêng payload của nó (single). Cách này giữ được 9 alpha kia, nhưng tốn thêm 1 vòng đợi.

Chưa đo: trung bình bao nhiêu giây để POST lại một child, và tỉ lệ lỗi có làm multi + cứu chậm hơn single thuần không.

## 4. Những quyết định cần người quyết

### 4.1 Có chuyển sang multi không

Điều kiện để đáng cân nhắc:

| điều kiện | trạng thái |
|---|---|
| run có ≥ 10 alpha cùng (region, delay) | phụ thuộc `REGION` và `ALPHA_COUNT` |
| tỉ lệ child lỗi < 10 % | **chưa đo** |
| không cần tốc độ khi `ALPHA_COUNT` nhỏ | thường đúng (run 20 alpha) |

Với `REGION=USA` và `ALPHA_COUNT=40`+, một nhóm (USA, delay) đủ nuôi nhiều batch. Với pool đầy đủ 11 region và 20 alpha, trung bình ~1,2 alpha/nhóm ⇒ **multi không dùng được**.

### 4.2 Nếu dùng: thiết kế nào — **ĐÃ CHỐT 08/12/2026: phương án A**

Mode `theme` dùng **phương án A**: dispatcher gom theo `(region, delay)`, buffer đầy thì thành batch, buffer dở được seal khi run kết thúc (phần dư dưới 2 alpha rơi về single). Cơ chế ở [`../../system/submit-pipeline.md`](../../../system/submit/submit-pipeline.md) §7.

| | phương án A | phương án B | phương án C |
|---|---|---|---|
| cách gom | dispatcher nhóm theo (region, delay) | sinh alpha xong rồi gom | giữ single, chỉ gom khi nhiều |
| độ trễ đầu run | có (chờ đủ 10) | có | không |
| run kết thúc với nhóm dưới 10 | phải POST phần dư bằng single | như A | không xảy ra |
| độ phức tạp | cao | cao | thấp |

### 4.3 Xử lý child lỗi thế nào — **ĐÃ CHỐT 08/12/2026: phương án A, có điều chỉnh**

Hành vi đã chọn: **chấp nhận**, không POST lại child lỗi. Nhưng khác phương án A gốc ở một điểm: các child `CANCELLED` **vẫn được poll**, và alpha nào sống sót thì **vẫn được đo** — mỗi alpha chết nhận dòng riêng.

| | phương án A | phương án B |
|---|---|---|
| hành vi | chấp nhận mất cả batch, ghi `simulation_error` cho cả 10 | POST lại riêng child lỗi, giữ 9 alpha |
| độ phức tạp | thấp | trung bình |
| kỳ vọng | có thể mất nhiều alpha | tốn thêm slot |

Lý do **không** POST lại: một POST mới sẽ tạo ra alpha **ngoài batch**, tức ngoài khoá `(region, delay)` của batch, và platform sẽ chạy nó trong lúc các sibling của nó đã bị huỷ. Xem [`../../system/submit-pipeline.md`](../../../system/submit/submit-pipeline.md) §7.4.

Phương án B vẫn **chưa đo** (§3.3) — nó là một câu hỏi mở, không phải một việc đã bỏ.

### 4.4 Ngân sách poll theo batch — **ĐÃ XỬ LÝ**

Ngân sách poll của một batch tính từ **POST của chính nó** (`SUBMIT_SIMULATION_DEADLINE_SECONDS`), y hệt đường single. Hết hạn thì **cả batch** bị huỷ (`DELETE`) và mọi alpha của nó nhận dòng `simulation_cancelled`. Câu hỏi "có bỏ 9 alpha còn tốt chỉ vì 1 child kẹt không" **không còn**: trong multi, một child kẹt giữ cả batch — đó là điều kiện của cơ chế, không phải lựa chọn được.


### 4.5 `SUBMIT_SLOTS` nên tăng không — **ĐÃ ĐÓNG 10/12/2026**

Câu hỏi này thuộc thời chưa có multi. Thiết kế hiện tại tách hai trần: `SUBMIT_SLOTS` (= 8) chỉ còn thuộc đường `single`; đường `multi` dùng trần batch riêng (theo cặp `(region, delay)` và theo nhóm vùng, xem `../../system/submit-pipeline.md` §7.2), và mọi trần đều hạ xuống khi platform trả 429. Không còn quyết định "tăng `SUBMIT_SLOTS` lên mấy" cho đường mặc định.

> **Ràng buộc vẫn còn, đo được 26/11:** trần 8 slot của platform **không chỉ trả 429 mà còn trả `504 Gateway Time-out`**. Đo 8 luồng song song đã thấy 504 và `status=ERROR` 0/10 alpha ở 4 scope; đo lại tuần tự thì 10/10. ⇒ **mức 8 đã ở rìa quá tải** — đây là lý do trần khởi tạo giữ nguyên mức đã đo thay vì nâng. Xem `../results/multi-simulation-measurements.md` §9.3.

## 5. Việc chưa làm

- [ ] Đếm tỉ lệ lỗi hệ thống (`simulation_error`, `measurement_error`) trong các run thật — con số quyết định toàn bộ.
- [x] Đo độ trễ backtest theo region (đo 26/11, đủ 17 cặp — xem §3.2).
- [ ] Đo throughput thật ở đường multi trên platform thật (multi(10) cho USA, multi(4) cho GLB/`regular`) theo cùng một giao thức với các số đo 2026-11-26 — hiện mới có đo offline và các run vận hành.

