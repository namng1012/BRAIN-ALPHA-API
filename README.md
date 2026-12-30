# Brain-Alpha-API

Sinh FASTEXPR cho nền tảng WorldQuant BRAIN, backtest chúng qua API, và ghi lại alpha nào đạt chuẩn.

> **Dự án KHÔNG submit.** Nó simulate, đo, so `abs(sharpe)` với ngưỡng của mode và ghi kết quả xuống CSV.
> Operator tự submit bằng tay trên web, từ file `session_<nhánh>_potential*.csv` của ngày trong `results/`.

## Chạy

```bash
uv sync                 # cài đúng phiên bản trong uv.lock
uv run main.py          # chạy pipeline (lệnh tái lập số liệu)
uv run pytest           # test offline
```

## Setup một máy mới hoàn toàn

Thứ tự dưới đây là thứ tự có phụ thuộc: mỗi bước sau dùng thứ bước trước cài. Bỏ qua một bước thì lỗi xuất hiện ở bước xa hơn, không ở bước bị bỏ.

**1. Hệ điều hành và Python.** Dự án chạy trên Linux với systemd (server là user unit `brain-trigger.service`); `.python-version` ghim Python `3.14`, `pyproject.toml` yêu cầu `>=3.14`. Không cần cài Python vì `uv` tự tải đúng bản ghim.

**2. `uv`** (package manager duy nhất):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
uv --version
```

**3. Clone và cài dependency:**

```bash
git clone <repo> Brain-Alpha-API
cd Brain-Alpha-API
uv sync --dev          # --dev để có pytest, crosshair, mutmut, hypothesis...
```

**4. Ollama + model local** (bắt buộc cho readable alpha, description và mail; nếu không có thì các phần dùng LLM sẽ fallback hoặc timeout):

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M
ollama list
```

Model và context được khai trong `Functions/generation/llm/models.py`. Ollama chạy ở `127.0.0.1:11434`.

**4b. Tinh chỉnh Ollama trên máy này** (tuỳ chọn nhưng nên làm khi RAM/đĩa hạn chế; cả ba đều cần `sudo` và restart Ollama):

```bash
scripts/ollama_kv_cache.sh q8_0   # KV cache lượng tử hoá: f16 885 MB → q8_0 657 MB RSS
                                 # (q4_0 653 MB, không đáng đổi độ chính xác attention)
scripts/ollama_maintenance.sh    # menu: 3) tắt ghi log  5) chuyển model store sang /home
```

- **Tắt ghi log** (menu `3`): Ollama ghi journal liên tục; drop-in `zz-no-logging.conf` tắt nó. Menu `4` phục hồi lại.
- **Chuyển model store sang `/home`** (menu `5`): copy có kiểm chứng từ `/usr/share/ollama/.ollama/models` sang `/home/ollama-models`, set `OLLAMA_MODELS`, xác minh inventory + inference rồi mới xoá bản cũ sau khi bạn đồng ý. Giải phóng đĩa của phân vùng `/`.
- Menu `1`/`2` là chẩn đoán dung lượng và dọn syslog/journal.

Mỗi lần chạy script làm một việc (một action per invocation) và hỏi xác nhận trước khi đổi service.

**5. `.env`** (gitignored; sao từ `.env.example`):

```bash
cp .env.example .env
# sửa: BRAIN_CREDENTIALS=["email","password"]
#      SMTP_HOST/SMTP_PORT/SMTP_USER/SMTP_PASSWORD/NOTIFY_EMAIL nếu bật mail
```

`BRAIN_NOTIFY=1` phải đặt trong `os.environ`, không đặt trong `.env`.

**6. Hook của git** (pre-commit guard của rule system; CI là lớp thứ hai):

```bash
git config core.hooksPath .github/hooks
```

**7. Kiểm tra** trước khi chạy:

```bash
uv run pytest -q       # test offline, không cần BRAIN login
uv run main.py --help 2>/dev/null || true
```

Nếu bước 7 pass, máy đã sẵn sàng cho `uv run main.py`; server trigger (mục tiếp) là tuỳ chọn và cần `.brain/trigger_token`.

Lệnh `uv run main.py` là **lệnh tái lập số liệu** của dự án: nó chạy toàn bộ pipeline. Server chờ (kích hoạt run từ xa) là lệnh khác:

```bash
uv run main.py --serve --mail   # server FastAPI trên 127.0.0.1:8770 + watcher mailbox

export BRAIN_TRIGGER_TOKEN="..." # bắt buộc: không có token thì /run và /stop đều bị từ chối
curl -s localhost:8770/health
curl -s -X POST -H "Authorization: Bearer $BRAIN_TRIGGER_TOKEN" localhost:8770/run
curl -s -X POST -H "Authorization: Bearer $BRAIN_TRIGGER_TOKEN" localhost:8770/stop
```

**Trigger từ xa bằng mail**: gửi mail (từ địa chỉ khác) tới `SMTP_USER` với subject `BRAIN RUN` — watcher poll mỗi 60 s. Không cần mở port: mail đi vào qua kết nối outbound.

Thân mail có thể đặt knob của run, mỗi dòng một `KEY=VALUE` — `REGION`, `DELAY`, `UNIVERSE`, `THEME_FIELD`, `SUB_CATEGORY`, `DATASET`, `NEUTRALIZATION`, `MODE`, `FIELD_COUNTS`, `ALPHA_COUNT`, `WORKERS` (tên cũ `THEME` của `THEME_FIELD` vẫn được nhận):

```
REGION=USA,EUR
FIELD_COUNTS=2,3
ALPHA_COUNT=20
```

Giá trị **rỗng** của một knob list nghĩa là *không lọc gì cả*: `REGION=` ⇒ mọi region, `THEME_FIELD=` ⇒ mọi category (khác với bỏ dòng, khi đó run dùng mặc định của config). Giá trị **có** nghĩa là *ép*: chỉ rút trong phạm vi đó. `MODE=regular` bỏ qua cả bảy knob thu hẹp hoàn toàn — mọi region, mọi category, mọi neutralization. `MODE=theme-regular` thì **theo** các knob đó như `theme`, nhưng chỉ nhận alpha nào vượt giới hạn `LOW_SHARPE` của platform (như `regular`). `MODE=spa-regular` **không rút field**: nó trộn hai alpha đã đo của **một** scope trong `SPAlphas/` (scope chốt một lần trước khi sinh alpha; bảng phải có ít nhất `SPA_MIN_LEGS = 9` dòng). `MODE=theme_regular` là alias của `theme-regular`.

Giá trị sai bị từ chối ngay (region không có trong `config/scopes.yaml`, theme field không có trong `Docs/platform/catalog/categoryid.md`, dataset không có trong `config/taxonomy.yaml`, số vượt trần) ⇒ run không bắt đầu. Chi tiết: `Docs/system/notify/notify.md` §13.

Cài service để server sống qua reboot (đã chạy trên máy này):

```bash
uv run main.py --install-service --mail
```

Lệnh này in ra 3 dòng hướng dẫn tiếp theo — chạy chúng để nạp lại unit và bật service.

**Script tiện lợi** (`scripts/`):

```bash
scripts/brain_server.sh            # mở máy tự bật + listen mail (systemd + linger + boot guard)
scripts/brain_server.sh start      # bật thủ công, luôn listen mail
scripts/brain_server.sh restart    # restart sau khi cập nhật code, luôn listen mail
scripts/brain_server.sh stop       # tắt hẳn: unit, boot guard, linger, desktop entry
scripts/brain_server.sh status     # trạng thái + kiểm tra mail watcher
scripts/ollama_kv_cache.sh         # đổi KV cache của Ollama (f16|q8_0|q4_0), tự restart
scripts/ollama_maintenance.sh      # dọn log Ollama, chuyển model store, chẩn đoán dung lượng
scripts/send_trigger.py           # gửi mail trigger (BRAIN RUN) chạy pipeline từ xa
scripts/online_gate_check.py      # kiểm tra gate online trên các alpha đã có trên platform
```

Token của server nằm ở `.brain/trigger_token` (chmod 600), sinh tự động nếu chưa có. Dùng:

```bash
curl -s -X POST -H "Authorization: Bearer $(cat .brain/trigger_token)" localhost:8770/run
```

Chi tiết ở [Docs/system/notify/notify.md](Docs/system/notify/notify.md) §7.4 (cả 5 bước đã xong) và §11.

## Cấu trúc

```
main.py                 # entry point: knob của một run + RunDisplay + RunLogic + main()
Functions/
├── constants.py        # toàn bộ hằng số: đường dẫn, ngưỡng, schema
├── auth/               # BrainLogin (login + persona), SessionGuard (401 → re-login)
├── catalog/            # cache TXT + mmap theo scope × field type, CatalogBuilder, OperatorTable
├── generation/         # ExpressionBuilder, operator_builders, AlphaWorker, llm/
├── submit/             # dispatcher (3 slot), brain_api, result_store, registry
├── display.py          # những gì hiện ra terminal
├── notify/             # email persona, watchdog session, ngân sách login
├── pipeline.py         # RunPipeline, StopHandler — thứ tự các bước của một run
├── trigger/            # RunTrigger, MailTrigger, TriggerServer, SystemdService, knobs
├── utils/              # IntegerSampler, FloatSampler
tests/                  # test offline + mock_brain (fake platform)
config/scopes.yaml      # snapshot của OPTIONS /simulations (41 scope, tự refresh khi run online)
config/taxonomy.yaml    # snapshot taxonomy catalog: 16 category, 40 subcategory, 297 dataset
cache/                  # catalog TXT + mmap + operators.csv (gitignored)
results/                # CSV kết quả + trace, chia theo ngày (gitignored)
│   └── 2026-11-15/       # folder của một ngày (UTC+7): 5 CSV outcome, alphas/,
│                          # measured_trace.log, measured_alphas.jsonl, session_*.csv
.brain/                 # session cookie, link persona, log login, run.lock (gitignored)
Docs/                   # tài liệu kỹ thuật + mọi tài liệu tham khảo
│   ├── platform/        # sự thật về BRAIN (API contract, operator, catalog)
│   ├── system/          # cách hệ thống đang chạy
│   ├── research/        # methodology / results / concept
│   ├── ACE_API__Gold_/  # reference code read-only của WorldQuant
│   └── LLM_example/     # script mẫu đọc FASTEXPR
Diary/                  # nhật ký nghiên cứu (append-only)
```

## Cấu hình một run

Toàn bộ knob nằm trong **một dict `config`** ở đầu `main()`. Những giá trị **đổi số liệu**:

| Knob | Mặc định | Ý nghĩa |
|---|---|---|
| `FIELD_COUNTS` | `(2, 3)` | số field mỗi expression, theo từng batch. Theo mode: `theme` 1..3, `regular` 1..2, `theme-regular` 3..64 (trần platform), `spa-regular` ép về 1 |
| `ALPHA_COUNT` | `45` | số alpha **mỗi** batch ⇒ 90 alpha một lần chạy. Tổng alpha được nâng lên để chia hết cho kích thước batch ở **mọi** mode multi-simulation (10, hoặc 4 với GLB, LCM khi trộn region; `regular` luôn 4) |
| `WORKERS` | `4` | số tiến trình sinh expression |
| `OPERATOR_LIMIT` | `14` | ngân sách operator của một FASTEXPR (trần platform: 64). `theme` dùng 8, `regular` dùng 64, `theme-regular` dùng đúng giá trị này |
| `JOIN_COST` | `2` | chi phí operator của một join (thực tế là 3) |
| `POST_WRAPPERS` | `1` | số wrapper trên cây đã join |
| `MIN_COVERAGE` | `0.8` | ngưỡng coverage + dateCoverage của một field |
| `MAX_VALUE_SCORE` / `MIN_VALUE_SCORE` | `4` / `1` | cắt dataset theo `dataset_valueScore` |
| `UNDERUTILIZED_MODE` | `'OFF'` | `ON` = chỉ field có cờ `underutilized`, `OFF` = chỉ field không có cờ, `BOTH` = không cắt theo cờ |
| `MIN_ALPHACOUNT` | `100` | giữ field có `alphaCount > 100`; **không áp dụng** khi `UNDERUTILIZED_MODE=ON`. Scope không còn field drawable nào bị loại khỏi pool |
| `REGION` | `['GLB']` | region được draw (rỗng = đều 11 region) |
| `DELAY` | `[]` | delay được draw (rỗng = đều 0 và 1) |
| `UNIVERSE` | `[]` | universe được draw (rỗng = đều mọi universe của pair) |
| `THEME_FIELD` | `[]` | giới hạn categoryid của field được rút (rỗng = đều) |
| `SUB_CATEGORY` | `[]` | giới hạn subcategoryid của field được rút (rỗng = đều) |
| `DATASET` | `[]` | giới hạn datasetid của field được rút (rỗng = đều) |
| `NEUTRALIZATION` | `[]` | ép mode neutralization (rỗng = theo trọng số đo được) |
| `MODE` | `'theme'` | `'theme'` theo 7 knob; `'regular'` ⇒ mọi region, mọi category, mọi neutralization; `'theme-regular'` theo knob nhưng chấm như `regular`; `'spa-regular'` trộn hai alpha đã đo của một scope trong `SPAlphas/` |
| `SIM_MODE` | `'multi'` | cách gửi simulation, độc lập với `MODE`: `multi` = batch (mặc định), `single` = mỗi alpha một simulation |
| `NUM_BATCH` | `None` | chỉ cho `SIM_MODE=multi` và `MODE` khác `regular`: số batch đồng thời của mỗi nhóm vùng. Rỗng = 5 (non-GLB) / 4 (GLB). Trần 8 non-GLB, 4 GLB; vượt trần thì bị kẹp xuống, run vẫn chạy |

Bốn mode khác nhau ở năm điểm, không chỉ ở ngưỡng:

| | `theme` | `regular` | `theme-regular` | `spa-regular` |
|---|---|---|---|---|
| 7 knob thu hẹp | theo knob | bị ép về rỗng | theo knob | scope giữ, catalog ép rỗng |
| `FIELD_COUNTS` | 1..3 | 1..2 | 3..64 | ép về 1 |
| Ngân sách operator | 8 | trần platform (64) | `8 < operators ≤ OPERATOR_LIMIT` của config | 2 (một template trên hai leg có sẵn) |
| Uniform arm | 0 (khai thác weights, không ghi `weights.csv`) | 1 (thuần uniform) | 0 (như `theme`) | 0 (arm `secondary`) |
| Nguồn alpha | catalog | catalog | catalog | hai hàng của `SPAlphas/` |
| Gửi simulation (`SIM_MODE=multi`) | multi: 10/batch (GLB 4) | multi: 4/batch mọi vùng | multi: 10/batch (GLB 4) | multi: 10/batch (GLB 4) |

Một alpha nằm ngoài dải operator của mode không làm dừng run: nó được rút lại tối đa `AlphaWorker.MAX_OPERATOR_RETRIES` lần; hết lượt thì bị bỏ qua với lý do `operator_limit_retry_exhausted`.

Ngưỡng `abs(sharpe)` của mỗi mode (`const.MODE_SHARPE_THRESHOLDS`), biên inclusive (`>=`):

| Mode | Delay | Ngưỡng |
|---|---|---|
| `theme` | mọi delay | `1.0` |
| `regular` | 0 | `2.69` (giới hạn `LOW_SHARPE` của platform) |
| `regular` | 1 | `1.58` (giới hạn `LOW_SHARPE` của platform) |
| `theme-regular` | 0 | `2.69` |
| `theme-regular` | 1 | `1.58` |
| `spa-regular` | 0 | `2.69` |
| `spa-regular` | 1 | `1.58` |

Ba mode sau theo platform, nên ngưỡng còn **theo region** (`const.MODE_SHARPE_THRESHOLDS_BY_REGION`): **CHN** có ngưỡng cao hơn — `3.49` ở delay 0, `2.07` ở delay 1. Con số đọc thẳng từ trường `limit` của payload `is.checks[]` mà platform trả về (xem `Docs/platform/api/ace-simulation.md` §10.7).

Nhánh CSV theo mode/delay: `theme_potential`, `regular_potential_D0`, `regular_potential_D1`, `theme_regular_potential_D0`, `theme_regular_potential_D1`, `spa_regular_potential_D0`, `spa_regular_potential_D1`; mọi lỗi hệ thống và alpha dưới ngưỡng vào `fail_alphas`. Mỗi nhánh có file `session_` (run hiện tại, bị truncate lúc bắt đầu) và `total_` (cả ngày, chỉ append). Riêng nhánh của `spa-regular` mang thêm bốn cột recipe (`template`, `weight`, `leg_rows`, `leg_sharpe`); mọi mode khác để trống. Chi tiết mode này: [`Docs/system/submit/spa-regular.md`](Docs/system/submit/spa-regular.md).
| `LOGIN_ALLOW` | `True` | `False` ⇒ offline, chỉ đọc cache |
| `LOGIN_DAILY_LIMIT` | `15` | số login tối đa của ngày (platform cho 25) |

## Ngân sách

| Tài nguyên | Giới hạn | Nơi kiểm soát |
|---|---|---|
| Login / ngày | platform 25, dự án dùng **15** | `LoginCounter` (`.brain/login_log.txt`, ngày UTC) |
| Login / phút | platform 5 | không vượt 1 login mỗi lần cần |
| Simulation đồng thời | platform 7, dự án dùng **3** | `SUBMIT_SLOTS` |
| Operator / expression | platform 64, dự án dùng **14** | `OPERATOR_LIMIT` |
| Tuổi link persona | **240 s** (đo trên platform) | `PERSONA_TIMEOUT_SECONDS` |

## Tài liệu

Bản đồ đầy đủ: [Docs/README.md](Docs/README.md).

| File | Nội dung |
|---|---|
| [Docs/system/auth/Login.md](Docs/system/auth/Login.md) | đăng nhập BRAIN, persona, cache session, ngưỡng re-login |
| [Docs/system/notify/notify.md](Docs/system/notify/notify.md) | feature notify (email persona, watchdog, ngân sách login) + server trigger |
| [Docs/platform/catalog/data-description.md](Docs/platform/catalog/data-description.md) | cấu trúc dữ liệu, scope, catalog |
| [Docs/research/methodology/data-field-sampling.md](Docs/research/methodology/data-field-sampling.md) | cách lấy mẫu field, coverage, valueScore |
| [Docs/research/methodology/expression-builder.md](Docs/research/methodology/expression-builder.md) | sinh FASTEXPR, ngân sách operator, profile, replicate |
| [Docs/platform/api/ace-simulation.md](Docs/platform/api/ace-simulation.md) | simulation pipeline, 429, cách đo alpha |
| [Docs/platform/catalog/all-operators.md](Docs/platform/catalog/all-operators.md) | bảng operator của platform |
| [Docs/research/methodology/readable-alpha.md](Docs/research/methodology/readable-alpha.md) | dựng bản đọc được của expression |
| [Docs/research/methodology/alpha-description.md](Docs/research/methodology/alpha-description.md) | sinh description cho alpha |
| [Docs/platform/catalog/categoryid.md](Docs/platform/catalog/categoryid.md) | categoryid và cách lọc theo theme field |
| [Docs/research/concept/generation/expression-search-experimental.md](Docs/research/concept/generation/expression-search-experimental.md) | hướng tìm expression tốt (chưa triển khai) |

## Biến môi trường

`.env` (gitignored):

```
BRAIN_CREDENTIALS=["email@example.com","password"]
BRAIN_API_URL=https://api.worldquantbrain.com     # tuỳ chọn
BRAIN_RESULTS_DIR=/path/to/results                 # tuỳ chọn
```

`.env` cho feature notify (gitignored, giá trị thật):

```
SMTP_HOST=smtp.gmail.com
SMTP_PORT=465
SMTP_USER=...
SMTP_PASSWORD=...
NOTIFY_EMAIL=...
```

`BRAIN_NOTIFY=1` bật feature notify. Biến này được đọc từ `os.environ`, **không** từ `.env` — xem [Docs/system/notify/notify.md](Docs/system/notify/notify.md) §1.

## Quy ước

- `uv` là package manager duy nhất. `uv.lock` là nguồn sự thật.
- `Docs/ACE_API__Gold_/` là **reference code** của WorldQuant, chỉ đọc — không sửa.
- Mọi thay đổi hành vi đều ghi vào `Diary/` (3 file: `conversation-log.md`, `code-technique.md`, `methodology.md`).
