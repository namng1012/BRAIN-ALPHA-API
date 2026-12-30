# Submit pipeline: slot của platform, 429, và slot bị rò

Tài liệu này mô tả **cách hệ thống submit dùng slot của platform** — cơ chế client-side giữ dưới giới hạn đồng thời của BRAIN, và mọi nhánh bỏ rơi một simulation.

Cơ chế của platform (giới hạn 8 slot, `DELETE /simulations/{id}`, không có endpoint báo busy) nằm ở [`../platform/ace-simulation.md`](../../platform/api/ace-simulation.md) §7 và §9.5. File này chỉ nói về **dự án**.

## Mục lục

- [1. Vì sao 429 xảy ra](#1-vì-sao-429-xảy-ra)
- [2. Bộ đếm: `holds_count()`](#2-bộ-đếm-holds_count)
- [3. Mọi nhánh bỏ rơi đều phải DELETE](#3-mọi-nhánh-bỏ-rơi-đều-phải-delete)
- [4. 429: xếp lại hàng đợi, không bỏ alpha](#4-429-xếp-lại-hàng-đợi-không-bỏ-alpha)
- [5. Test](#5-test)
- [6. Điều KHÔNG làm được](#6-điều-không-làm-được)
- [7. Multi-simulation](#7-multi-simulation-mọi-mode-sim_modesingle)

## 1. Vì sao 429 xảy ra

Platform giữ **một slot cho mỗi simulation đang chạy trên nó** — kể cả simulation mà client đã bỏ rơi. Giới hạn là **8** (đo 2026-11-26, [`../research/results/multi-simulation-measurements.md`](../../research/results/multi-simulation-measurements.md) §3.1). Khi đủ 8 slot, mọi `POST /simulations` mới bị từ chối:

```
HTTP 429
{"detail":"CONCURRENT_SIMULATION_LIMIT_EXCEEDED"}
```

Hai nguyên nhân, và cả hai đều là lỗi của client:

1. **Rò slot**: một simulation bị bỏ rơi (poll timeout, body rỗng, session chết, exception) vẫn nằm trong queue của platform và giữ slot tới hết ngày. Mọi run sau đó phải trả giá bằng 429.
2. **Quá slot**: client POST nhiều hơn giới hạn vì nó đếm "slot đang bận" thay vì "slot mà platform đang giữ".

## 2. Bộ đếm: `holds_count()`

`SubmitDispatcher` giữ hai con số, và tổng của chúng là số slot của platform mà run đang giữ:

| Biến | Ý nghĩa | Tăng khi | Giảm khi |
|---|---|---|---|
| `_sim_alive` | simulation đã POST, chưa xong | POST trả 2xx | nó xong, hoặc bị huỷ |
| `_posting` | POST đang bay | `_take()` pop payload | POST không tạo ra simulation |

`holds_count() = _sim_alive + _posting`.

**Khác biệt then chốt so với "số slot đang bận":** một slot đang poll một simulation vẫn chạy sẽ **trả lại slot của client** và đi làm việc khác. Nhưng platform thì **không** trả slot đó — simulation vẫn chạy ở đó. Nên hai con số lệch nhau, và **platform đếm cái thứ hai**. Client phải đếm cái thứ hai.

### 2.1 Chỗ đặt bộ đếm: trong `_take()`, dưới cùng lock với việc pop

`_take()` chỉ lấy payload khi `holds_count() < self._platform_limit`; nếu đang ở trần thì nó lấy job poll, hoặc trả `None` để slot ngủ 0.05 s rồi thử lại. `_platform_limit` bắt đầu bằng trần khởi tạo của đường đi hiện tại rồi chỉ đi xuống (§4.1): đường `single` bắt đầu ở `SUBMIT_SLOTS` (= 8, mỗi thread là một simulation); đường `multi` bắt đầu ở tổng trần batch (9 cho `theme`/`theme-regular` = 5 non-GLB + 4 GLB; 4 cho `regular`) và trần hiệu lực của từng nhóm vùng là `min(multi_submit_batches(vùng), _platform_limit)`.

Việc `self._posting += 1` nằm **trong cùng lock** với `self.queue_normal.popleft()`. Nếu không, hai slot cùng thức dậy có thể cùng đọc `holds_count() == 2` rồi cùng POST → 4 slot trong khi giới hạn là 3.

### 2.2 Ai trả lại slot

Chỉ **một** chỗ trả, và nó là **claim của registry**: `SimulationRegistry.complete(progress_url)` trả `True` cho đúng một người gọi. Người thắng claim đó là người duy nhất được trả slot và viết dòng CSV.

Các nơi gọi `_simulation_ended()`:

- `_run_slot`: simulation xong (có alpha), hoặc hết hạn, hoặc timeout, hoặc 404.
- `_run_poll`: poll lại thấy xong.
- `_recover_inflight`: sweep sau khi re-login.
- `_cancel_expired`: simulation quá thời hạn riêng của nó.
- `cancel_pending`: drain cho up, huỷ nốt simulation còn trên platform.
- `_abandon_simulation`: session chết giữa chừng, hoặc exception.

## 3. Mọi nhánh bỏ rơi đều phải DELETE

`BrainAPI.cancel_simulation(progress_url)` gọi `DELETE /simulations/{id}`. Platform trả 200 và simulation biến mất (đo 2026-11-17).

Các nhánh sau **bắt buộc** gọi nó, vì simulation vẫn còn sống trên platform:

| Nhánh | Khi nào | Outcome của dòng CSV |
|---|---|---|
| poll timeout | platform không trả kết quả trong thời hạn | `simulation_cancelled` |
| poll budget hết | platform giữ simulation ở `progress: 0.1` | `simulation_cancelled` |
| body rỗng / HTTP lỗi | `poll_simulation` trả `alive=True` | `simulation_cancelled` |
| session chết giữa chừng | `guard.dead` sau khi POST | `simulation_cancelled` |
| exception trong slot | bất kỳ lỗi nào chưa xử lý | `simulation_cancelled` |

Dòng CSV ghi `outcome=simulation_cancelled` (không phải `measurement_error`): simulation **đã bị xoá**, nó **không** tạo ra alpha, và không có gì để submit ngày mai.

## 4. 429: xếp lại hàng đợi, không bỏ alpha

`429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED` **không phải lỗi của alpha** — platform đang đầy. Nên payload được xếp lại **cuối** hàng đợi (`_requeue_throttled`), chờ platform có chỗ rồi mô phỏng lại.

- Tối đa `SUBMIT_THROTTLE_MAX_REQUEUE` (= 3) lần xếp lại. Lần thứ tư thì payload bị bỏ và dòng của nó được ghi với `outcome=simulation_error` — một platform đầy lâu như vậy sẽ không nhận alpha này nữa, và một payload chờ mãi là một run không bao giờ kết thúc.
- Một lần xếp lại **không tốn phí thời gian chờ cố định**: `post_simulation` trả 429 về ngay lập tức (không retry nội bộ), và run giữ trần đã học được nên payload được POST lại ngay khi platform có chỗ.

Số lần xếp lại đi cùng payload (`item["throttle_count"]`), nên lý do của dòng CSV nói được alpha đã bị từ chối mấy lần.

### 4.1 Học trần thật của platform trong MỘT lần từ chối

Khi platform từ chối, run **hạ trần của mình** xuống đúng số simulation mà platform đang giữ — không đi từng bước 8→7→6→5→4→3.

Cơ chế là **wave** (`_wave_open` / `_wave_post_answered` trong `Functions/submit/dispatcher.py`):

1. **Wave** = nhóm các POST đang bay cùng lúc. Mỗi POST có một record riêng: thời điểm gửi, đã trả lời chưa, platform có nhận không.
2. Khi platform **từ chối** một POST, wave đó bị đánh dấu. Run **không POST thêm** cho tới khi wave lắng xuống (`refusal_pending` trong `_take`) — hỏi một platform vừa báo "đầy" là cách biến một lần từ chối thành cơn bão từ chối.
3. Wave lắng xuống khi **mọi** POST của nó đã trả lời. Lúc đó trần = `base` (số slot run đang giữ lúc wave mở) + **số POST platform đã NHẬN** của wave này − **số simulation đã xong trước lúc platform từ chối**.

Vì sao đếm **số POST được nhận** mà không đếm "số slot run giữ lúc gửi POST bị từ chối":

- Run gửi cả loạt POST **trước khi nghe được bất kỳ câu trả lời nào**. Platform xử lý theo thứ tự của nó, nên POST mà platform từ chối **không phải** cái cuối run gửi, cũng không phải cái đầu (đo 2026-12-06 trên fake platform: run gửi 8 POST, platform nhận 3 và từ chối 5, lần từ chối run nghe được **đầu tiên** là POST thứ ba).
- Vì vậy đọc "số slot run đang giữ" từ lần từ chối đầu tiên cho ra 3 — đúng — nhưng từ lần từ chối **cuối cùng** thì ra 8. Số **được nhận** không phụ thuộc thứ tự trả lời.

Đây cũng là lý do retry 429 bên trong `post_simulation` bị gỡ bỏ: nó làm run chỉ học trần **2 phút sau**, lúc đó các simulation đang giữ platform đã xong và con số đã cũ.

### 4.2 Trần chỉ đi xuống, và sống trong RAM

`_learn_limit` chỉ ghi đè khi con số mới **thấp hơn** trần hiện tại. Trần sống trong RAM của process: run mới bắt đầu lại từ trần khởi tạo của đường đi của nó (đường `single`: `SUBMIT_SLOTS` = 8; đường `multi`: tổng trần batch như §2.1), vì platform có thể đã có chỗ trống.

## 5. Test

`tests/test_platform_slot_budget.py` (5 test) ghim ba hành vi trên:

1. Run không POST khi bộ đếm đang ở trần; bộ đếm về 0 khi run xong.
2. Simulation bị timeout bị DELETE, dòng là `simulation_cancelled`, slot trả lại.
3. Payload bị 429 được xếp lại hàng đợi và cuối cùng bị bỏ với đúng số lần.

`tests/test_adaptive_concurrency_limit.py` (5 test) ghim phần học trần:

1. Run (đường `single`) bắt đầu ở `SUBMIT_SLOTS` (= 8).
2. Một lần từ chối hạ trần xuống dưới 8, không alpha nào bị mất.
3. **Một** lần từ chối là đủ để học đúng trần (3, không phải 3 bước từ 8 xuống).
4. Sau khi học, run không vượt trần nữa.
5. Một alpha bị từ chối liên tục quá `SUBMIT_THROTTLE_MAX_REQUEUE` thì bị bỏ.

Thêm: `tests/test_submit_smoke.py::test_poll_timeout` (DELETE + `simulation_cancelled`) và `tests/test_submit_smoke.py::test_session_401_then_dead` (simulation bị bỏ rơi khi session chết).

## 6. Điều KHÔNG làm được

Platform **không có endpoint** báo các simulation đang chạy của account (`GET /simulations` → 405, `GET /users/self/simulations` → 404). Nên client **không biết** có bao nhiêu simulation của chính nó còn sống trên platform sau khi process chết — bộ đếm chỉ sống trong RAM của process.

Hệ quả: nếu một run bị `kill -9`, các simulation của nó vẫn chiếm slot của platform tới hết ngày, và client không có cách nào biết để DELETE chúng. Run kế tiếp sẽ gặp 429 cho tới khi platform tự dọn. Xem [`../platform/ace-simulation.md`](../../platform/api/ace-simulation.md) §9.5.

## 7. Multi-simulation (mọi mode, `SIM_MODE=multi`)

Đường mặc định của **cả bốn mode**: alpha được post theo **batch** — một `POST /simulations` mang một `list` payload, platform chạy nó thành một simulation cha với danh sách `children`. Một batch chiếm **1 slot** của platform dù mang 10 alpha. `SIM_MODE=single` là lối thoát khi platform từ chối batch: mỗi alpha một simulation, một thread là một slot (`SUBMIT_SLOTS`), không có buffer/batch/pending theo cặp.

Cơ chế ở `Functions/submit/dispatcher.py`; đường đi của platform ở [`../platform/ace-simulation.md`](../../platform/api/ace-simulation.md) §0 và §4.

### 7.1 Gom nhóm: một batch = một cặp `(region, delay)`

Platform **khoá** `region` và `delay` của một batch — sai là `400 multiple values for region`. Nên dispatcher gom alpha theo cặp đó (`_bucket_key`), và một run có `REGION = USA, EUR` với hai delay sinh **bốn** buffer, không bao giờ một batch trộn.

Trong một batch thì `universe`, `neutralization`, `decay`, `truncation`, `testPeriod` và `expression` **được khác nhau** — đó là điều kiện cho phép của platform.

Kích thước batch theo mode và region (`multi_batch_size(region, mode)`): `theme`/`theme-regular`/`spa-regular` — 10 alpha, GLB 4 alpha; `regular` — 4 alpha ở **mọi** region.

Giữa run buffer **chỉ** được seal khi đủ batch chuẩn — không còn đóng thùng non do áp lực hàng đợi (`_flush_under_pressure` đã bỏ). Phần dư chỉ được seal ở cuối run, tại `close_input()`: còn ≥ 2 alpha thì thành batch nhỏ, còn đúng 1 alpha thì rơi về single.

Áp lực lên generator (`pending_limit` của đường multi) được tính theo các cặp `(region, delay)` **đã gặp**: `Σ(batch_size(cặp) − 1) + 1`. Nghĩa là mọi buffer đều có thể thiếu đúng một alpha mà generator vẫn còn chỗ cho alpha làm đầy buffer đầu tiên — dưới trần đó một batch đầy luôn kịp hình thành trước khi generator phải dừng, nên không cần seal sớm để chống deadlock. Ví dụ: `theme` ở USA với hai delay ⇒ `2×9+1 = 19`; chỉ GLB ⇒ `4`; `regular` với 17 cặp ⇒ `17×3+1 = 52`. Đường `single` giữ nguyên `pending_limit` = số slot.

### 7.2 Trần concurrency: theo cặp, theo nhóm vùng, và trần học từ 429

| Hạn mức | `theme` / `theme-regular` / `spa-regular` | `regular` |
|---|---|---|
| Một cặp `(region, delay)` (`multi_concurrent_batches`) | non-GLB: **5** batch; GLB: **4** batch | **1** batch/cặp |
| Toàn run theo nhóm vùng (`multi_submit_batches`) | non-GLB: **5** batch; GLB: **4** batch | **4** batch toàn run |
| Trần học từ 429 (`_platform_limit`) | khởi tạo = tổng trần batch (**9**), chỉ hạ xuống | khởi tạo = **4**, chỉ hạ xuống |

Bộ đếm theo cặp là `_running_by_pair`; nhóm vùng đếm qua `_group_running(region)` (GLB riêng, mọi region khác gộp chung). `_pick_batch()` chỉ lấy batch khi **cả** trần cặp và trần nhóm còn chỗ; khi mọi cặp đều bận nó trả `None` để batch chờ — **không** bốc trùng cặp nữa, vì bốc trùng phá trần cặp. Số thread của đường multi cũng tính theo batch (tổng trần batch), không vay `SUBMIT_SLOTS`.

Batch đồng thời **không** phải số alpha đồng thời: một batch của GLB (4 alpha) vẫn chỉ là 1 slot. Giới hạn vật lý của platform vẫn là **8 simulation đồng thời** (đo 2026-11-26) — vì một batch chỉ là một simulation, các trần trên đều nằm dưới ngưỡng đó.

### 7.3 429: cả batch quay lại hàng đợi

Một `429` của platform là về **list** bị từ chối, không phải về một alpha của nó. Nên **cả batch** quay lại hàng đợi (`_requeue_throttled_batch`), tối đa `SUBMIT_THROTTLE_MAX_REQUEUE` (= 3) lần; lần sau cùng thì mọi alpha của batch nhận dòng `simulation_error` nói rõ đã bị từ chối mấy lần.

Không có vòng retry bên trong `post_multi_simulation`: `429` trả về ngay cho dispatcher, y hệt đường single. Cơ chế học trần (wave) cũng **y hệt** — xem §4.1.

### 7.4 Child chết: chấp nhận, không cứu

Khi một child chết, platform **huỷ các child còn lại** của batch (`CANCELLED`, `alpha = 0`). Đường multi của dự án:

- poll **từng** child, khớp với alpha của batch **theo thứ tự** (thứ tự payload trong list);
- child có alpha → đo như bình thường;
- child không có alpha → dòng riêng của nó, outcome `simulation_error`;
- child chết **không** được POST lại. Một POST mới sẽ tạo ra alpha ngoài batch, ngoài khoá `(region, delay)` của batch, và platform sẽ chạy nó trong lúc các sibling của nó đã bị huỷ.

### 7.5 Căn tổng A theo batch

Tổng alpha của một run là `len(FIELD_COUNTS) * ALPHA_COUNT`. Mode `theme` post theo batch, nên tổng phải **chia hết** cho số alpha của một batch:

| Vùng của run | Số phải chia hết cho |
|---|---:|
| Chỉ non-GLB (`theme`/`theme-regular`/`spa-regular`) | 10 |
| Chỉ GLB (`theme`/`theme-regular`/`spa-regular`) | 4 |
| Có cả GLB lẫn non-GLB (`theme`/`theme-regular`/`spa-regular`) | `LCM(10, 4)` = 20 |
| `regular` (mọi vùng) | 4 — nhưng **từ chối** run nếu tổng không chia hết, không tự nâng |

`spa-regular` chốt **một** scope trước bước sinh alpha, nên run của mode này luôn rơi vào một dòng đơn vùng ở trên — không có chuyện trộn GLB với non-GLB.

Tổng không chia hết thì **tự động nâng** lên bội số kế tiếp (`Functions/constants.py::align_alpha_total`), và `ALPHA_COUNT` chia lại cho `len(FIELD_COUNTS)` để vẫn là số nguyên. Bội số phải chia hết cho **cả** số batch size của mọi vùng trong run — nên `REGION = USA, EUR, GLB` dùng 20, không phải 10 hay 4.

Run in ra dòng báo khi tổng bị nâng (`Total alpha: X → Y`), vì đó là một con số operator đã yêu cầu mà run dùng con số khác.

### 7.6 Test

`tests/test_multi_simulation.py` (28 test) ghim:

1. Mọi alpha của một batch cùng region và cùng delay.
2. Kích thước batch: 10 (non-GLB) và 4 (GLB).
3. Trần batch đồng thời: theo cặp 5 (non-GLB) / 4 (GLB), toàn run theo nhóm vùng 5 / 4, `regular` tối đa 4 batch; tổng tức thời không vượt trần đã cấu hình.
4. 429 quay lại **cả batch**, tối đa `SUBMIT_THROTTLE_MAX_REQUEUE` lần, rồi mọi alpha nhận dòng.
5. Child chết: các sibling vẫn được đo, child chết có dòng riêng, batch chỉ POST **một** lần.
6. Buffer dở được seal khi run kết thúc — không mất alpha nào.
7. Cả bốn mode đều đi đường multi theo mặc định; đường single chỉ chạy khi `SIM_MODE=single` (mọi mode).
8. Căn A theo batch: 10 / 4 / LCM 20.

