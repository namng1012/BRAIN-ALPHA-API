# Multi-simulation: quyết định có dùng hay không

> **Số đo nền**: `../results/multi-simulation-measurements.md` (đo 2026-11-26 trên platform thật).
> **Cơ chế**: `../../platform/ace-simulation.md`.
> Tài liệu này ghi những gì **chưa chốt** — các quyết định cần người quyết, và những số chưa đo.

## 1. Tóm tắt tình hình

Đo trên platform cho thấy multi-simulation **tăng tốc thật**: 70 alpha trong 337 s (7 multi(10)) so với 3 alpha trong 177 s (3 single). Cơ chế: platform xử lý một batch trong thời gian gần bằng một alpha đơn lẻ.

Nhưng dự án **chưa dùng multi**, và `../../platform/ace-simulation.md` §0 vẫn ghi "chỉ single simulation". Lý do đã ghi: một child lỗi làm cả batch hỏng. Đo 2026-11-26 xác nhận lý do đó **đúng** — nhưng không trả lời câu hỏi "lỗi bao nhiêu thì multi vẫn đáng".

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

### 4.2 Nếu dùng: thiết kế nào

| | phương án A | phương án B | phương án C |
|---|---|---|---|
| cách gom | dispatcher nhóm theo (region, delay) | sinh alpha xong rồi gom | giữ single, chỉ gom khi nhiều |
| độ trễ đầu run | có (chờ đủ 10) | có | không |
| run kết thúc với nhóm dưới 10 | phải POST phần dư bằng single | như A | không xảy ra |
| độ phức tạp | cao | cao | thấp |

### 4.3 Xử lý child lỗi thế nào

| | phương án A | phương án B |
|---|---|---|
| hành vi | chấp nhận mất cả batch, ghi `simulation_error` cho cả 10 | POST lại riêng child lỗi, giữ 9 alpha |
| độ phức tạp | thấp | trung bình |
| kỳ vọng | có thể mất nhiều alpha | tốn thêm slot |

### 4.4 Ngân sách poll theo batch

`SUBMIT_POLL_BUDGET_SECONDS` hiện tính **cho một simulation**. Với multi, một child kẹt ở `progress: 0.1` sẽ giữ **cả 10 alpha** chờ theo (thay vì 1 alpha chặn 1 slot). Ngân sách phải tính theo batch, và câu hỏi là: khi hết ngân sách, có bỏ 9 alpha còn tốt chỉ vì 1 child kẹt không?

### 4.5 `SUBMIT_SLOTS` nên tăng không

Đo 2026-11-26 cho thấy platform chịu **8** slot, không phải 7 — dự án dùng 3 là **dưới mức**. Tăng `SUBMIT_SLOTS` lên 7 (chừa 1 cho multi) có thể tăng throughput của single ngay lập tức, **không cần multi**.

Đây là thay đổi rẻ nhất trong toàn bộ câu hỏi. Nhưng: nó tăng rủi ro đụng 429 (client phải xử lý 429 đúng), và chưa đo ảnh hưởng của việc tăng concurrency lên bản thân platform (có thể queue dài hơn ⇒ latency mỗi alpha tăng).

> **Ràng buộc mới, đo được 26/11:** trần 8 slot của platform **không chỉ trả 429 mà còn trả `504 Gateway Time-out`**. Đo 8 luồng song song đã thấy 504 và `status=ERROR` 0/10 alpha ở 4 scope; đo lại tuần tự thì 10/10. ⇒ **mức 8 đã ở rìa quá tải.** Tăng `SUBMIT_SLOTS` từ 3 lên 7 có lẽ an toàn hơn 8, nhưng phải xử lý cả 504 (HTML) chứ không chỉ 429. Xem `../results/multi-simulation-measurements.md` §9.3.

## 5. Việc chưa làm

- [ ] Đếm tỉ lệ lỗi hệ thống (`simulation_error`, `measurement_error`) trong các run thật — con số quyết định toàn bộ.
- [x] Đo độ trễ backtest theo region (đo 26/11, đủ 17 cặp — xem §3.2).
- [ ] Đo multi + cứu child lỗi.
- [ ] Đo `SUBMIT_SLOTS = 7` với single: throughput có tăng không, latency có tăng không.
- [ ] Quyết định: dùng multi, hay chỉ tăng `SUBMIT_SLOTS`.
