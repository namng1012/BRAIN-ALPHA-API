# P.A — run chết im lặng khi knob hẹp

> **Vấn đề đã được xử lý trong code ngày 2026-11-26.** Ba mức im lặng không còn im lặng nữa: xem §6. Tài liệu này giữ lại phần **đo** và **đường đi lỗi** — vì đó là bằng chứng cho quyết định đã chốt. Nhãn `P.A` dùng để tra cứu nhanh trong thread mail và trong `Docs/system/notify/notify.md`.

## 1. Vấn đề

Một run được khởi động từ mail (`BRAIN RUN`) có thể **chết mà không gửi mail nào nói lý do**. Người vận hành thấy "Starting simulation." rồi im lặng — đúng cái silence mà feature notify sinh ra để chấm dứt.

Có **ba mức**, tất cả đều do bảy knob thu hẹp quá hẹp so với scope:

| Mức | Khi nào | Operator thấy gì | Login tốn |
|---|---|---|---|
| **P.A.a** | pool scope rỗng: `REGION`/`DELAY`/`UNIVERSE` không khớp nhau | **không có mail nào** — kể cả "Starting simulation." | 1 |
| **P.A.b** | scope có, nhưng scope đó **không chứa** `DATASET`/`SUB_CATEGORY` | "Starting simulation." rồi **im lặng**; không có mail kết thúc, không có mail lỗi | 1 |
| **P.A.c** | scope chứa dataset, nhưng **pool quá nhỏ** | summary mail nói "Alphas của run: 0", **không nói lý do** | 1 |

Cả ba mức đều tốn **1 login** của ngân sách 15/ngày: `open_session` chạy ở bước 2 (`pipeline.py`), còn các lỗi này nổ ra ở bước 5 và bước 8.

## 2. Vì sao im lặng — đọc code, không phải phỏng đoán

| Mức | Đường đi của lỗi |
|---|---|
| P.A.a | `RunLogic.scope_pool` ném `ValueError` (`main.py`, "No scope left: …"). Bước 5 nằm **trước** mail "Starting simulation." (bước 8) ⇒ không có mail nào. `pipeline.py` chỉ có `except SystemExit` ⇒ `ValueError` chạy thẳng ra, process chết exit code 1. |
| P.A.b | `ExpressionBuilder._check_theme_field` ném `ValueError` ("DATASET=[…] has no field in <scope>"). Lỗi nổ trong worker ⇒ `main.py` `future.result()` ném lại ⇒ không có `except ValueError` ⇒ `pipeline.py` không bắt ⇒ chết im lặng. |
| P.A.c | Không có lỗi: pool dưới `MIN_POOL_SIZE` (`MATRIX: 1, VECTOR: 3, GROUP: 3`) ⇒ `_draw_leaf` trả `None` ⇒ `draw_fields` trả `field_ids=[]` ⇒ `AlphaWorker.generate` trả `profile=None` ⇒ `RunDisplay.skipped_alpha`. Run exit code 0, summary gửi mail với 0 alpha. |

**Điểm cốt lõi:** `notify` chỉ gửi mail ở ba chỗ — `send_answer` ("Starting simulation."), `send_notice` (run không khởi động được: login fail), `send_summary` (kết thúc). `summary()` chỉ được gọi trên đường `except SystemExit`. Một `ValueError` không đi qua đường đó ⇒ **không có mail nào cả**.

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

## 6. Đã xử lý trong code (2026-11-26)

Ba mức, ba cơ chế khác nhau. Mỗi mức xử lý ở **chỗ sớm nhất** mà lỗi còn lộ ra được.

### P.A.a — pool scope rỗng: từ chối **mail**, không tốn login

`TriggerKnobs.parse()` kiểm tra ba knob scope **với nhau** (`REGION`, `DELAY`, `UNIVERSE`) dựa trên `config/scopes.yaml`, rồi mới trả knob cho run. Mail bị từ chối thì watcher trả lời ngay trong thread của mail (`Không chạy được: …`) và **không** spawn tiến trình run ⇒ **0 login**.

```
No scope left: REGION=['ASI'], DELAY=[0] select no (region, delay, universe)
the platform accepts. Region bị lọc hết scope: ASI. Scope có sẵn của region đó:
ASI_1_MINVOL10M, ASI_1_MINVOL1M, ASI_1_TOP500.
```

**Mode được áp TRƯỚC khi kiểm.** `MODE=regular` xoá cả bảy knob thu hẹp, nên `MODE=regular` + `REGION=ASI` + `DELAY=0` là một run mọi region — **không** phải mail sai. Kiểm trước khi áp mode sẽ từ chối nhầm một mail hợp lệ.

**Cùng một câu chữ ở hai đầu.** `TriggerKnobs.scope_pool_error()` sinh câu báo lỗi, và `RunLogic.scope_pool()` ném `ValueError` **với đúng câu đó** ⇒ người vận hành đọc cùng một câu dù bắt lỗi ở đầu nào.

**Nơi quyết định sống:** `NARROWING_KNOBS` và `apply_mode()` nằm trong `Functions/trigger/knobs.py`, **không** nằm trong `main.py`. Lý do: hai tiến trình cần chúng — run áp mode (`RunLogic.apply_mode`) và watcher mailbox áp mode (`parse`). Hai bản sao ⇒ watcher từ chối mail mà run vẫn chạy được, hoặc ngược lại.

### P.A.b — scope không chứa theme/dataset: báo lỗi trong thread, vẫn trả CSV

`RunPipeline.run()` bắt `ValueError` (ngoài `except SystemExit` sẵn có) và theo đúng thứ tự:

1. **Drain dispatcher trước** — simulation đang nằm trên platform giữ 1 trong 8 slot đồng thời (giới hạn đo 2026-11-26); bỏ qua thì run sau phải trả giá bằng `429` cả ngày.
2. **`send_notice`** trong thread của mail trigger: `Run dừng vì cấu hình không hợp lệ: <lý do>`.
3. **`summary()`** — mail tổng kết với CSV của các alpha đã tạo được trước lúc lỗi nổ ra.
4. Rồi mới `raise` — lỗi vẫn nổi lên, không bị nuốt.

`ValueError` của builder **không** bị bắt trong worker: nó là một sự thật về cấu hình, và traceback phải về tới parent (`future.result()` ném lại nó).

### P.A.c — pool quá nhỏ: đếm và báo trong summary

`AlphaWorker.generate()` trả `(n, profile, skip_reason)` thay vì `(n, profile)`. `skip_reason` là **một trong hai** lý do, phân biệt được:

| Lý do | Nghĩa |
|---|---|
| `no_fields_in_scope` | scope không có field nào của kiểu dùng được |
| `pool_below_min_size` | scope có field, nhưng ít hơn `MIN_POOL_SIZE` (`MATRIX: 1, VECTOR: 3, GROUP: 3`) |

Hai lý do là **hai sự thật khác nhau** về scope, nên phải phân biệt: "thị trường này rỗng" khác "cấu hình này hẹp quá cho thị trường này".

`RunState.note_skip()` đếm theo lý do; `RunSummary.mail()` in ra khi có skip:

```
Alphas của run: 0
Alphas bị skip: 45
    45  no_fields_in_scope (USA_1_TOP3000: MATRIX=0, VECTOR=0, GROUP=0)
```

Một run skip hết alpha vẫn nói **vì sao** — đó là điều mà "Alphas của run: 0" không nói.

**Đã kiểm:** `tests/test_problem_pa.py` (19 test) + full suite **620 passed, 1 skipped** (baseline 601 ⇒ +19, 0 fail).

