# Thiết kế hệ thống: từ mail tới dòng CSV

Tài liệu này là **bản đồ duy nhất** của hệ thống đang chạy: các tầng, invariant của từng tầng, và đường đi của một alpha. Tài liệu chi tiết của từng nhánh nằm ở các file được liên kết — file này không lặp lại nội dung mà chỉ nối chúng thành một quy trình. Khi code và tài liệu khác nhau, **code thắng** và sai lệch phải được sửa trong cùng lần sửa (xem `.cursor/rules/10-docs.mdc` §5–§6).

## Mục lục

- [1. Ba điểm vào, một pipeline](#1-ba-điểm-vào-một-pipeline)
- [2. Các tầng của một run](#2-các-tầng-của-một-run)
- [3. Bốn mode và hai cách gửi](#3-bốn-mode-và-hai-cách-gửi)
- [4. Đường đi của một alpha](#4-đường-đi-của-một-alpha)
- [5. Invariant toàn hệ thống](#5-invariant-toàn-hệ-thống)
- [6. Trạng thái trên đĩa](#6-trạng-thái-trên-đĩa)
- [7. Dừng và kết thúc run](#7-dừng-và-kết-thúc-run)
- [8. Kiểm chứng offline](#8-kiểm-chứng-offline)

## 1. Ba điểm vào, một pipeline

| Điểm vào | Ai gọi | Ghi chú |
|---|---|---|
| Mail `BRAIN RUN` (IMAP watcher) | `Functions/trigger/` + `Functions/notify/watchers.py` | knob trong body — xem [`email-template.md`](../notify/email-template.md) |
| `POST /run` trên server trigger | `Functions/trigger/server.py` (`--serve`, mặc định cổng 8770) | cần token; trả lời trong cùng thread mail khi có `reply_to` |
| Chạy trực tiếp | `main.py::main()` với dict `config` | đường phát triển; cùng pipeline với hai đường trên |

Cả ba điểm đều hội tụ về `Functions/pipeline.py::RunPipeline.run` rồi `main.py::main`. Không có đường tắt nào bỏ qua pipeline — vì vậy mọi knob, mail mở đầu và mail tổng kết chỉ có **một** nguồn.

## 2. Các tầng của một run

```text
trigger (mail / HTTP / CLI)
  └─> parse + validate knob        Functions/trigger/knobs.py
        └─> áp mode + căn tổng A    Functions/trigger/knobs.py::_align_batch_total
              └─> session + persona Functions/auth/ (login, SessionGuard)
                    └─> catalog + scope pool + operators
                          Functions/catalog/, main.py::RunLogic.scope_pool
                          └─> sinh expression (worker processes)
                                Functions/generation/ (ExpressionBuilder, AlphaWorker)
                                └─> submit dispatcher (thread pool)
                                      Functions/submit/dispatcher.py + brain_api.py
                                      └─> đo + quyết định nhánh
                                            Functions/submit/dispatcher.py::_process_completed
                                            └─> ghi CSV + ledger + evolve cache
                                                  Functions/submit/result_store.py,
                                                  Functions/evolve/ (ledger, scoring, weight_cache)
  notify chạy song song suốt run:  Functions/notify/ (mail mở đầu, watchdog, tổng kết)
```

Thứ tự các bước trong `RunPipeline.run` là cố định và có ý nghĩa: session và dispatcher được dựng **trước** mail mở đầu, và mail mở đầu chỉ gửi ngay trước khi sinh alpha đầu tiên (`Functions/pipeline.py` bước 8). Một lỗi cấu hình nổ ra trước bước đó sẽ không có mail mở đầu — đó là nguồn gốc của lớp run chết im lặng đã phân tích ở [`../research/concept/problem-pa-silent-run.md`](../../research/concept/ops/problem-pa-silent-run.md).

## 3. Bốn mode và hai cách gửi

**Mode** quyết định *chấm* alpha thế nào — và với `spa-regular`, cả *lấy alpha từ đâu*; **`SIM_MODE`** quyết định *gửi* alpha thế nào. Hai trục này độc lập:

| | `theme` | `regular` | `theme-regular` | `spa-regular` |
|---|---|---|---|---|
| 7 knob thu hẹp | theo knob | bị ép về rỗng | theo knob | scope giữ, catalog ép rỗng |
| `FIELD_COUNTS` | 1..3 | 1..2 | 3..64 | ép về 1 |
| Ngân sách operator | 8 (Power Pool) | trần platform 64 | `8 < operators ≤ OPERATOR_LIMIT` | 2 (một template trên hai leg sẵn có) |
| Uniform arm | 0 — khai thác weights | 1 — thuần uniform | 0 — khai thác như `theme` | 0 — arm `secondary` |
| Ghi `weights.csv` | không (`EXPLOIT_MODES`) | có | không (`EXPLOIT_MODES`) | không: cache chỉ được ghi khi file thiếu và dựng lại từ ledger, như mọi mode không thuộc `EXPLOIT_MODES`; alpha của run không dạy cache (arm `secondary`, không ghi ledger) |
| Ngưỡng sharpe | 1.0 | ngưỡng platform theo delay/region | như `regular` | như `regular` |
| Nguồn alpha | catalog | catalog | catalog | hai hàng của `SPAlphas/` |

| `SIM_MODE` | Cơ chế | Trần đồng thời |
|---|---|---|
| `multi` (mặc định, mọi mode) | gom theo `(region, delay)`, một `POST` mang cả batch | theo cặp + theo nhóm vùng; `regular`: 4 alpha/batch, tối đa 4 batch |
| `single` | mỗi alpha một simulation | `SUBMIT_SLOTS` = 8 thread |

Chi tiết trần, buffer và 429: [`submit-pipeline.md`](../submit/submit-pipeline.md) §7. Tổng alpha `A = len(FIELD_COUNTS) × ALPHA_COUNT`: ở mọi mode multi-simulation (`theme`/`theme-regular`/`spa-regular`/`regular`) được nâng lên bội số của batch size (LCM khi trộn vùng; `regular` luôn 4) và `ALPHA_COUNT` chia lại để vẫn là số nguyên.

Riêng `spa-regular`, bước **draw** ở §4 không chạy: scope được chốt một lần trước bước catalog (`RunLogic.spa_scope`), và mỗi alpha là một template áp lên một cặp hàng của bảng đó. Chi tiết: [`spa-regular.md`](../submit/spa-regular.md).

## 4. Đường đi của một alpha

1. **Draw**: worker rút scope, field và template → `ExpressionBuilder` dựng FASTEXPR + `profile` (arm, operator count, scope). Pool quá nhỏ thì alpha bị *skip* có lý do, không phải lỗi. (`spa-regular` thay bước này bằng một template trên hai hàng của `SPAlphas/`.)
2. **Buffer**: dispatcher gom alpha theo `(region, delay)` — cặp mà platform khoá cho một batch. Buffer chỉ seal khi đủ batch chuẩn; phần dư seal ở `close_input()` cuối run (≥2 alpha thành batch nhỏ, 1 alpha rơi về single).
3. **POST**: `_take()` chỉ lấy job khi còn chỗ theo **cả** trần của cặp, trần nhóm vùng (đường multi) hoặc trần platform đã học (mọi đường). Một batch = 1 slot của platform.
4. **Poll**: slot poll simulation cha (multi) hoặc simulation đơn (single) tới trạng thái cuối hoặc hết ngân sách thời gian — ngân sách được kiểm ở **mọi** nhánh, kể cả nhánh lỗi liên tiếp.
5. **Đo**: từng child có alpha id được đo (`fetch_alpha`); child không có alpha nhận dòng `simulation_error` riêng. **Không** POST lại child lỗi — sẽ tạo alpha ngoài batch và ngoài khoá `(region, delay)`.
6. **Quyết định**: `_process_completed` xếp alpha vào đúng một nhánh (potential theo mode, below-threshold, fitness/turnover của platform, shape Power Pool, measurement error) — thứ tự và lý do ở [`../research/methodology/candidate-gate.md`](../../research/methodology/candidate-gate.md).
7. **Ghi**: dòng CSV vào file của nhánh; một dòng ledger cho **mọi** alpha có id; cache evolve chỉ cập nhật từ arm đều của mode thu thập.

## 5. Invariant toàn hệ thống

1. **Một batch không bao giờ trộn `(region, delay)`.** Đây là khoá của platform, không phải lựa chọn nội bộ.
2. **Không POST khi bộ đếm đang ở trần.** Trần học được từ 429 chỉ đi xuống trong một run và reset ở run mới.
3. **Mọi simulation bị bỏ đều bị DELETE.** Simulation bị bỏ rơi vẫn giữ slot của platform tới hết ngày.
4. **Không alpha nào bị mất âm thầm.** Mỗi alpha đều có dòng kết quả hoặc dòng lỗi có outcome; tổng alpha đã nâng (alignment) được in ra, không nâng âm thầm.
5. **Knob không được nêu trong mail mở đầu là knob không ai kiểm chứng được.** Mail mở đầu echo `MODE`, `SIM_MODE` và mọi knob thu hẹp (`Functions/pipeline.py` bước 8).
6. **Draw không đổi khi chỉ đổi cách gửi.** Chuyển single↔multi hay đổi batch size không được đổi phân phối alpha được rút — chỉ đổi đường đi và độ trễ.

## 6. Trạng thái trên đĩa

| Nơi | Nội dung | Ghi chú |
|---|---|---|
| `cache/` | snapshot catalog (TXT + mmap + offset index), `operators.csv` | tuổi tối đa 15 ngày (`CATALOG_MAX_AGE_SECONDS`) |
| `results/<YYYY-MM-DD>/` | CSV theo nhánh, `measured_alphas.jsonl`, `measured_trace.log` | một thư mục theo ngày UTC+7 |
| `Evolve/` | `field_ledger_YYYY-MM.jsonl` (append theo tháng), `weights.csv` (cache 6 tầng) | ledger là bản ghi; cache dựng lại được từ ledger |
| `.brain/` | session đã cache, token trigger, trạng thái watcher | không bao giờ chứa credential trong code (`.cursor/rules/17-secrets.mdc`) |
| `config/` | `scopes.yaml`, `taxonomy.yaml` | nguồn của knob validation phía mail |

Đường dẫn đều đi qua hằng số ở `Functions/constants.py` (`CACHE_DIR`, `RESULTS_ROOT`, `EVOLVE_DIR`, `STATE_DIR`) — đổi đường dẫn là đổi hằng số, không rải chuỗi đường dẫn khắp code.

## 7. Dừng và kết thúc run

- **Dừng thường**: hết alpha cần sinh → `close_input()` seal phần dư → `drain()` chờ hàng đợi rỗng (kèm deadline riêng cho từng simulation, quá hạn thì DELETE + dòng `simulation_cancelled`).
- **Dừng khẩn (mail `BRAIN STOP` / thread)**: dispatcher ngừng nhận job mới; simulation đang chạy được cho cơ hội kết thúc trong drain, quá hạn bị huỷ trên platform.
- **Dừng bằng tay ngoài server** (`kill` vào process group của run, ví dụ khi GPU bị tiến trình training khác chiếm): `run.lock` chỉ được server dọn khi `/health` thấy group không còn process sống; nếu server chưa kịp dọn, xoá `.brain/run.lock` sau khi chắc chắn group đã chết, rồi mới gửi trigger tiếp. Không gửi mail tổng kết trên đường này.
- **Session chết**: guard re-login đúng một lần; không được thì run kết thúc và nói rõ trong tổng kết — không spam login.
- Mọi đường kết thúc đều gửi mail tổng kết kèm CSV của run. Ngoại lệ lịch sử (lỗi nổ ra trước mail mở đầu) là bài học của [`../research/concept/problem-pa-silent-run.md`](../../research/concept/ops/problem-pa-silent-run.md).

## 8. Kiểm chứng offline

Toàn bộ hành vi trên được ghim bằng test offline dùng fake platform (`tests/mock_brain.py`) — không cần account thật:

- `tests/test_multi_simulation.py`: gom nhóm theo cặp khoá, batch size, trần cặp/nhóm vùng, 429 quay cả batch, child lỗi, seal phần dư, alignment.
- `tests/test_multi_simulation_failures.py`: lỗi trong lúc drain/dừng — session chết, poll treo, huỷ batch đang bay, parents rỗng.
- `tests/test_platform_slot_budget.py`, `tests/test_adaptive_concurrency_limit.py`: bộ đếm slot, DELETE khi bỏ, học trần từ 429.
- `tests/test_run_lifecycle_mail.py`: mail mở đầu (echo `MODE`/`SIM_MODE`), tổng kết, dừng run.
- `tests/test_mail_report_reply.py`: reply `report` lấy snapshot potential giữa run (đọc dở khi đang ghi, 0 potential, không có run).

Chạy: `uv run pytest -q`. Số đo thật trên platform (không phải test) nằm ở [`../research/results/`](../../research/results) và luôn kèm ngày đo.
