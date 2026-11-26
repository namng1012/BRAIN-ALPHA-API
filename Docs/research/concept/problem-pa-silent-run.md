# P.A — run chết im lặng khi knob hẹp

> **Vấn đề mở, chưa có trong code.** Chốt ngày 2026-11-26. Nhãn `P.A` dùng để tra cứu nhanh trong thread mail và trong `Docs/system/notify.md`.

## 1. Vấn đề

Một run được khởi động từ mail (`BRAIN RUN`) có thể **chết mà không gửi mail nào nói lý do**. Người vận hành thấy "Bắt đầu simulate." rồi im lặng — đúng cái silence mà feature notify sinh ra để chấm dứt.

Có **ba mức**, tất cả đều do bảy knob thu hẹp quá hẹp so với scope:

| Mức | Khi nào | Operator thấy gì | Login tốn |
|---|---|---|---|
| **P.A.a** | pool scope rỗng: `REGION`/`DELAY`/`UNIVERSE` không khớp nhau | **không có mail nào** — kể cả "Bắt đầu simulate." | 1 |
| **P.A.b** | scope có, nhưng scope đó **không chứa** `DATASET`/`SUB_CATEGORY` | "Bắt đầu simulate." rồi **im lặng**; không có mail kết thúc, không có mail lỗi | 1 |
| **P.A.c** | scope chứa dataset, nhưng **pool quá nhỏ** | summary mail nói "Alphas của run: 0", **không nói lý do** | 1 |

Cả ba mức đều tốn **1 login** của ngân sách 15/ngày: `open_session` chạy ở bước 2 (`pipeline.py`), còn các lỗi này nổ ra ở bước 5 và bước 8.

## 2. Vì sao im lặng — đọc code, không phải phỏng đoán

| Mức | Đường đi của lỗi |
|---|---|
| P.A.a | `RunLogic.scope_pool` ném `ValueError` (`main.py`, "No scope left: …"). Bước 5 nằm **trước** mail "Bắt đầu simulate." (bước 8) ⇒ không có mail nào. `pipeline.py` chỉ có `except SystemExit` ⇒ `ValueError` chạy thẳng ra, process chết exit code 1. |
| P.A.b | `ExpressionBuilder._check_theme_field` ném `ValueError` ("DATASET=[…] has no field in <scope>"). Lỗi nổ trong worker ⇒ `main.py` `future.result()` ném lại ⇒ không có `except ValueError` ⇒ `pipeline.py` không bắt ⇒ chết im lặng. |
| P.A.c | Không có lỗi: pool dưới `MIN_POOL_SIZE` (`MATRIX: 1, VECTOR: 3, GROUP: 3`) ⇒ `_draw_leaf` trả `None` ⇒ `draw_fields` trả `field_ids=[]` ⇒ `AlphaWorker.generate` trả `profile=None` ⇒ `RunDisplay.skipped_alpha`. Run exit code 0, summary gửi mail với 0 alpha. |

**Điểm cốt lõi:** `notify` chỉ gửi mail ở ba chỗ — `send_answer` ("Bắt đầu simulate."), `send_notice` (run không khởi động được: login fail), `send_summary` (kết thúc). `summary()` chỉ được gọi trên đường `except SystemExit`. Một `ValueError` không đi qua đường đó ⇒ **không có mail nào cả**.

## 3. Số liệu đo được

Đo trên cache catalog của máy (41 scope × 3 field type), ngày 2026-11-26.

**Độ phủ dataset** (xem `../platform/taxonomy.md`): median **10/41 scope**; **19 dataset chỉ có ở đúng 1 scope**.

**Ví dụ đo được:** `model109` chỉ có ở 11 scope `USA_1_*`, **không có ở `USA_0_*`**. Với `REGION=USA` và `DELAY` không giới hạn: 40 lần rút scope cho **24 scope hợp lệ / 16 scope lỗi**.

**Pool quá nhỏ — `USA_1_TOP3000`:**

| field type | dataset trong scope | median field/dataset | p10 | dataset có <3 field |
|---|---|---|---|---|
| MATRIX | 156 | 47 | 4 | 11 |
| VECTOR | 86 | 21.5 | 3 | 2 (`fundamental1`, `news22`) |
| GROUP | 7 | 4 | 1 | 2 |

Pool đã lọc theo dataset: `model109` → MATRIX 175 / VECTOR 176 / GROUP 0; `news22` → MATRIX 0 / VECTOR 1 / GROUP 0.

Với `DATASET=news22` và `FIELD_COUNTS=2,3`: **40/40 alpha bị skip, 0 alpha sinh ra**, exit code 0.

## 4. Quyết định đã chốt (operator, 2026-11-26)

1. **Validate lúc parse mail** — từ chối mail kèm danh sách scope hợp lệ / không hợp lệ, **chưa start gì**. Không tốn login.
2. **Bắt exception lúc chạy** — `ValueError` của pool phải thành **mail lỗi** trong thread của trigger.
3. **Pool quá nhỏ** — **không** ném lỗi; **báo trong summary mail**: số alpha bị skip và lý do.

## 5. Việc còn để ngỏ

- Prune scope không hợp lệ thay vì `raise` (chính sách `raise` hiện tại) — là một quyết định riêng, chưa chốt. Nếu chọn prune thì scope bị loại **phải được in ra** (như `pruned_regions` hiện làm cho `REGION`/`DELAY`/`UNIVERSE`), không được prune lặng.
- Bộ đếm alpha bị skip: số lượng và lý do phải đi từ worker về parent (worker trả `profile=None` ⇒ parent không biết vì sao).
