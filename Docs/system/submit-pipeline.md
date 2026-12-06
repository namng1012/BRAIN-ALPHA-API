# Submit pipeline: slot của platform, 429, và slot bị rò

Tài liệu này mô tả **cách hệ thống submit dùng slot của platform** — cơ chế client-side giữ dưới giới hạn đồng thời của BRAIN, và mọi nhánh bỏ rơi một simulation.

Cơ chế của platform (giới hạn 8 slot, `DELETE /simulations/{id}`, không có endpoint báo busy) nằm ở [`../platform/ace-simulation.md`](../platform/ace-simulation.md) §7 và §9.5. File này chỉ nói về **dự án**.

## 1. Vì sao 429 xảy ra

Platform giữ **một slot cho mỗi simulation đang chạy trên nó** — kể cả simulation mà client đã bỏ rơi. Giới hạn là **8** (đo 2026-11-26, [`../research/results/multi-simulation-measurements.md`](../research/results/multi-simulation-measurements.md) §3.1). Khi đủ 8 slot, mọi `POST /simulations` mới bị từ chối:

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

`_take()` chỉ lấy payload khi `holds_count() < self._platform_limit`; nếu đang ở trần thì nó lấy job poll, hoặc trả `None` để slot ngủ 0.05 s rồi thử lại. `_platform_limit` bắt đầu bằng `SUBMIT_SLOTS` (= 8) và chỉ đi xuống (§4.1).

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

`_learn_limit` chỉ ghi đè khi con số mới **thấp hơn** trần hiện tại. Trần sống trong RAM của process: run mới bắt đầu lại từ `SUBMIT_SLOTS` (= 8), vì platform có thể đã có chỗ trống.

## 5. Test

`tests/test_platform_slot_budget.py` (5 test) ghim ba hành vi trên:

1. Run không POST khi bộ đếm đang ở trần; bộ đếm về 0 khi run xong.
2. Simulation bị timeout bị DELETE, dòng là `simulation_cancelled`, slot trả lại.
3. Payload bị 429 được xếp lại hàng đợi và cuối cùng bị bỏ với đúng số lần.

`tests/test_adaptive_concurrency_limit.py` (5 test) ghim phần học trần:

1. Run bắt đầu ở `SUBMIT_SLOTS` (= 8).
2. Một lần từ chối hạ trần xuống dưới 8, không alpha nào bị mất.
3. **Một** lần từ chối là đủ để học đúng trần (3, không phải 3 bước từ 8 xuống).
4. Sau khi học, run không vượt trần nữa.
5. Một alpha bị từ chối liên tục quá `SUBMIT_THROTTLE_MAX_REQUEUE` thì bị bỏ.

Thêm: `tests/test_submit_smoke.py::test_poll_timeout` (DELETE + `simulation_cancelled`) và `tests/test_submit_smoke.py::test_session_401_then_dead` (simulation bị bỏ rơi khi session chết).

## 6. Điều KHÔNG làm được

Platform **không có endpoint** báo các simulation đang chạy của account (`GET /simulations` → 405, `GET /users/self/simulations` → 404). Nên client **không biết** có bao nhiêu simulation của chính nó còn sống trên platform sau khi process chết — bộ đếm chỉ sống trong RAM của process.

Hệ quả: nếu một run bị `kill -9`, các simulation của nó vẫn chiếm slot của platform tới hết ngày, và client không có cách nào biết để DELETE chúng. Run kế tiếp sẽ gặp 429 cho tới khi platform tự dọn. Xem [`../platform/ace-simulation.md`](../platform/ace-simulation.md) §9.5.
