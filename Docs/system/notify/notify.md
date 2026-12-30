# Feature notify và server trigger

Ghi lại hai thứ đã ra khỏi `main.py` sang package riêng: **feature notify** (email persona + watchdog session + ngân sách login) và **server trigger** (FastAPI, chạy run từ xa).

Cả hai được viết để một run **không cần terminal** — đó là điều kiện tiên quyết để kích hoạt run từ xa.

## 0. Bản đồ code

```
Brain-Alpha-API/
├── main.py                       # entry point + RunDisplay + RunLogic + main()
├── Functions/
│   ├── constants.py              # PERSONA_TIMEOUT_SECONDS, SUBMIT_DAILY_QUOTA…
│   ├── pipeline.py             # RunPipeline, StopHandler — thứ tự các bước
│   ├── notify/
│   │   ├── __init__.py
│   │   ├── bundle.py             # build_notify() — factory duy nhất
│   │   ├── run_state.py          # RunState — lý do run dừng
│   │   ├── mail_thread.py        # thread của conversation + list mail đã xử lý
│   │   ├── login_budget.py       # LoginTracker, BudgetedSessionGuard, LoginCounter
│   │   ├── mailer.py             # Mailer — gửi mail qua aiosmtplib
│   │   ├── watchers.py           # PersonaWatcher, SessionWatchdog
│   │   ├── session_report.py     # SessionReport — CSV của một run
│   │   ├── summary.py            # RunSummary — mail tổng kết của run
│   │   └── progress_report.py    # báo cáo trạng thái khi operator hỏi
│   └── trigger/
│       ├── __init__.py
│       ├── process.py            # RunTrigger — child process của run
│       ├── mail_trigger.py        # MailTrigger — watcher IMAP
│       ├── server.py             # TriggerServer — FastAPI + token auth
│       ├── service.py            # SystemdService — unit file
│       └── knobs.py              # TriggerKnobs — knob mail được đặt
└── .brain/
    ├── session.json
    ├── persona_url.txt
    ├── login_log.txt             # lịch sử login của ngày (chỉ khi feature bật)
    ├── run.lock                  # lock bền của run (một run tại một thời điểm)
    ├── mail_thread.json          # thread của conversation của mail trigger
    └── mail_handled.json         # Message-ID của mail đã xử lý
```

## 1. Cổng bật/tắt

Feature notify **tắt mặc định**. Cổng đọc từ `os.environ["BRAIN_NOTIFY"]`, **không** từ `.env`:

```python
enabled = config.get("NOTIFY_ENABLED")
if enabled is None:
    enabled = os.environ.get("BRAIN_NOTIFY") == "1"
```

**Vì sao không đọc `.env`.** `.env` trên máy luôn có sẵn. Nếu cổng đọc `.env` thì feature **bật trong mọi lần chạy test** ⇒ 19 test gọi `main.main()` sẽ gửi mail thật và dựng thread ⇒ suite chậm và phụ thuộc SMTP/Ollama ngoài. Đọc `os.environ` giữ trạng thái mặc định là **tắt**, và chỉ bật được **tường minh**.

| Cách bật | Hệ quả |
|---|---|
| `BRAIN_NOTIFY=1 uv run main.py` | feature bật |
| `config["NOTIFY_ENABLED"] = True` | bật, đè lên môi trường (dùng trong test) |
| `config["NOTIFY_ENABLED"] = False` | tắt, đè lên môi trường |

## 2. Ngân sách login của ngày

Platform BRAIN cho **5 login/phút** và **25 login/ngày**, tính theo **ngày UTC**. Mỗi lần `POST /authentication` thật là 1 login.

`LoginCounter` (`Functions/notify/login_budget.py`) đếm theo **ngày UTC** và lưu vào **file** `.brain/login_log.txt`, không phải biến trong RAM — vì ngân sách thuộc về **ngày**, không thuộc về run, và hai run cùng ngày dùng chung.

| Thông số | Giá trị | Nguồn |
|---|---|---|
| `LOGIN_DAILY_LIMIT` | 15 | `main.py` (config của notify) |
| Giới hạn platform | 25/ngày, 5/phút | đo trên platform |

Run dùng **tối đa 15** trong 25 ⇒ 10 login dự phòng cho một run sẽ chết session 3 lần liên tiếp mà vẫn không đụng trần platform.

`LoginTracker` (`Functions/notify/login_budget.py`) là lớp **bọc** `BrainLogin` (composition, **không** subclass) — vì `main.BrainLogin` là seam mà test thay thế; subclass sẽ đóng băng class lúc định nghĩa và test sẽ nói chuyện với platform thật. Lớp bọc đặt `start_session` **trên instance** để `base.get_session()` đi qua bộ đếm, và chặn `start_session` ở `__getattr__` để không ai gọi vòng qua bộ đếm.

## 3. Mailer

`Mailer` (`Functions/notify/mailer.py`) gửi 2 loại mail qua `aiosmtplib`:

| Mail | Dòng đầu của body | Khi nào |
|---|---|---|
| Persona | `[persona verification]` | ngay khi platform viết link xác minh |
| Tổng kết | `[run summary]` | run kết thúc |
| Notice | `[the run could not run]` | run không khởi động được (login fail) |
| Trả lời trigger | `[trigger reply]` | server trả lời một mail lệnh (status, stop, lỗi knob) |

Nội dung các mail (subject, tag, body template, kể cả prompt của model viết intro) là **tiếng Anh**; prose trong `Docs/` vẫn là tiếng Việt.

**Subject là của thread, không phải của loại mail.** Mọi mail của một run mang **cùng một subject**: subject của mail trigger, thêm tiền tố `Re:`. Ví dụ mail trigger có subject `BRAIN RUN` ⇒ persona link, notice và tổng kết đều là `Re: BRAIN RUN`. Nếu mỗi loại mail mang subject riêng, mỗi mail là **một thread riêng** trong mailbox ⇒ đúng cái spam mà người vận hành không muốn.

Header `In-Reply-To` (message-id của mail trigger) + `References` (chuỗi `References` cũ + message-id) làm mail client gom về **một cuộc hội thoại**. `run` mới ⇒ thread mới.

### 3.1 Dòng `Session left: Ns` bị **ẩn** khi chưa có session

Mail persona đầu tiên đi ra **khi login vẫn đang chờ** người vận hành xác minh persona ⇒ lúc đó **chưa có** session. Dòng `Session left: 0s` đọc ra như "session của bạn đã chết", trong khi sự thật là session **chưa tồn tại**.

Vì vậy `stats()` trả thêm cờ `has_session`, và `_expiry_line()` bỏ hẳn dòng đó khi cờ tắt. `expiry == 0` **không** suy ra được "chưa có session" — đó là hai trạng thái khác nhau, nên phải tách.

**Thread đi từ server sang run bằng environment, không chỉ bằng file.** Run là tiến trình con do server spawn; file `.brain/mail_thread.json` là hand-over yếu (bất kỳ ai đụng vào state folder giữa lúc đó là mất thread ⇒ mail của run rơi thành mail rời). Vì vậy:

| Bước | Nơi lưu thread |
|---|---|
| server đọc mail trigger | `write_mail_thread()` → file + `env[BRAIN_MAIL_THREAD]` khi spawn |
| run đọc lại | `build_notify()` đọc `env[BRAIN_MAIL_THREAD]` **trước**, file là fallback |

`POST /run` (HTTP, không có mail) gọi `clear_mail_thread()` — thread của run trước bị xoá, và run mới không có env ⇒ mail của nó đi ra như mail mới.

Subject **không** do model viết và model cũng **không viết prose**: nó chỉ chọn **id** của một đoạn văn trong thư viện `PARAGRAPHS` (`Functions/notify/mailer.py`), qua enum một field (`_model_draft`). Loại mail được nói ở **dòng đầu của body** (`PERSONA_TAG` / `SUMMARY_TAG` / `NOTICE_TAG`). Nếu model đổi subject giữa các mail của run, thread bị chia.

Cấu hình SMTP đọc từ `.env`:

```
SMTP_HOST=smtp.gmail.com
SMTP_PORT=465          # 465 = implicit TLS; 587 = STARTTLS
SMTP_USER=...
SMTP_PASSWORD=...
NOTIFY_EMAIL=...       # người nhận
```

**Prose do thư viện viết, dữ kiện do template viết.** Model (Ollama, `local_llm()` trong `Functions/generation/llm/models.py`) chỉ **chọn một đoạn** trong `PARAGRAPHS` của `Functions/notify/mailer.py`; đoạn được viết tay, đầy đủ và không chứa link hay số. Link, số đếm, tên file do template cố định chèn — một model bịa không thể đặt link sai vào mail. Cổng validate **fail-closed** vẫn giữ ở cuối: intro rỗng hoặc chứa code fence ⇒ **bỏ** lựa chọn, dùng `INTRO_TEMPLATE`.

Mô hình có timeout 10 s và chạy trong thread daemon ⇒ model treo không giữ process sống. Mail gửi trong **event loop riêng** của mailer (thread riêng) ⇒ SMTP bất đồng bộ không chặn run.

## 4. PersonaWatcher — gửi link xác minh bằng email

`PersonaWatcher` (`Functions/notify/watchers.py`) poll `.brain/persona_url.txt` mỗi 2 s và **gửi mail link** ngay khi thấy.

**Vấn đề nó giải quyết:** một run chạy detached (nohup / systemd / cron / server) không có ai nhìn terminal để bấm link persona. Không có watcher này thì run chết ở bước xác minh.

**Dedupe:** watcher giữ tập link đã gửi ⇒ một link chỉ được gửi **một lần**. Link được sinh lại ở mỗi lần login, nhưng một run renew session 10 lần không được gửi 10 mail. Link chỉ được đánh dấu "đã gửi" khi **mail server nhận** nó — nếu server từ chối, link được thử lại sau `RESEND_INTERVAL_SECONDS` (30 s), kịp trong tuổi thọ của link.

**Link chết không được gửi.** Platform giữ một link persona sống `PERSONA_TIMEOUT_SECONDS` (240 s). Watcher đo tuổi mỗi link và **không** gửi link đã quá hạn — gửi nó chỉ khiến người vận hành tới trang "Session expired" và làm mất luôn cơ hội thấy một link **mới**.

**Vì sao đọc cả file lẫn tracker.** Login **xoá** file ngay khi persona được xác minh (`persona_url_path.unlink(missing_ok=True)`). Nếu người dùng bấm link nhanh hơn chu kỳ poll (2 s), file đã bị xoá ⇒ watcher đọc file sẽ **không** thấy link. `LoginTracker` giữ `persona_url` của lần login vừa rồi làm nguồn dự phòng.

Bản nhớ này **không** nói được link còn đang chờ hay không — nó chỉ là URL của inquiry đã từng tồn tại. Câu hỏi "còn đang chờ click không" trả lời bởi login (`pending_inquiry`), xem §5.3.

Watcher khởi động **trước** khi session mở (`main.py`, `build_notify` gọi trước `open_session`) — nếu không, link đầu tiên sẽ không bao giờ được gửi.

### 4.1 Link persona thuộc sở hữu của run đã viết nó

File `.brain/persona_url.txt` bị xoá khi persona **được xác minh** — nhưng **không** bị xoá khi login **timeout**. Run đó kết thúc mà file còn lại ⇒ watcher của run sau đọc file đó và gửi một link **chết** (link sống `PERSONA_TIMEOUT_SECONDS` = 240 s). Hậu quả: 2 mail persona cho 1 run, 1 trong 2 vô dùng, và 1 login của ngày bị phí.

Vì vậy file bị dọn ở **cả hai** đầu:

| Ai | Khi nào | Code |
|---|---|---|
| Run mới | lúc khởi động, trước khi watcher bắt đầu poll | `LoginTracker.__init__` |
| Run cũ | khi login timeout hoặc sai mật khẩu | `BrainLogin.start_session` |

## 5. SessionWatchdog — gia hạn session trước khi nó chết

Token sống **4 giờ**; một run có thể dài hơn. Guard của repo chỉ phản ứng với **401**, tức là session **đã chết**.

`SessionWatchdog` đọc `GET /authentication` (read-only, **không** tốn login) mỗi 30 s. Nó gia hạn ở **hai mốc tuyệt đối**, tính ngược từ lúc token chết: **T-30 phút** và **T-5 phút**.

| Thông số | Giá trị |
|---|---|
| `SESSION_RENEW_POLL_SECONDS` | 30 s |
| `SESSION_RENEW_FIRST_SECONDS` | 1800 s (T-30 phút) |
| `SESSION_RENEW_SECOND_SECONDS` | 300 s (T-5 phút) |

### 5.1 Hai mốc — mỗi mốc **một** link, **một** mail

```
token còn 1800 s → tạo link #1 (1 login) → 1 mail
token còn  300 s → tạo link #2 (1 login) → 1 mail
token còn    0 s → token chết → 401 → guard
```

Mỗi mốc hỏi platform **một lần**, và **mỗi lần là một link mới**: link của mốc T-30 phút đã chết từ lâu (một persona link sống `PERSONA_TIMEOUT_SECONDS` = 240 s, và platform không phân biệt được link đã chết với link chưa ai bấm — `Docs/system/auth/Login.md` §4.1) ⇒ link T-30 phút **không** thể giữ mở tới mốc T-5 phút.

Mốc **T-5 phút thắng** nếu token đã đi qua nó: token còn 4 phút không được nhận mail của mốc T-30 phút — link đó chết trước khi token chết, và nó tốn 1 login của ngày cho một mail vô dụng.

Mốc **gần** hơn thắng là hệ quả của việc mốc là **tuyệt đối** ("còn bao lâu"), không phải "bậc nào của thang". Một token mới (sau khi renew) bắt đầu lại từ mốc T-30 phút.

Chu kỳ lặp lại ≈ `14399 − 1800` ≈ **3,5 h** ⇒ khoảng **6,8 lần gia hạn/ngày**.

### 5.2 Một lần renew thất bại KHÔNG dừng run

Session của run vẫn sống sau một lần renew thất bại, nên dừng run lúc đó là vứt bỏ hàng giờ mô phỏng. Platform cấp **link persona mới** ở mỗi mốc, nên một link bị bỏ lỡ chỉ là một link mà mốc sau thay thế. Hết **hai mốc** thì token được để chết, và nhánh **401** của guard xử lý.

### 5.2b Nhánh 401 KHÔNG mở inquiry mới — mỗi session **một** inquiry

Sau khi token chết thật (HTTP 401), guard **không** hỏi platform lần nữa nếu operator đã được hỏi rồi mà không trả lời.

Cờ `LoginTracker.persona_missed` nói đúng điều đó: nó được bật khi một persona link đã mở mà **không ai xác minh** trong `PERSONA_TIMEOUT_SECONDS`, và được xoá khi một lần xác minh thành công. Chỉ những login **thật sự mở inquiry** mới tính là miss (`BrainLogin.persona_asked`) — một lần bị platform từ chối vì lý do khác (sai credential, rate limit) thì operator chưa từng được hỏi gì.

Hai cổng chặn đứng trước inquiry của `BudgetedSessionGuard.refresh`:

| Cổng | Điều kiện | Hậu quả |
|---|---|---|
| Guard đã chết | `guard.dead` | run đã dừng ⇒ **không** tốn login nào nữa |
| Persona đã hỏi mà không ai trả lời | `tracker.persona_missed` | run dừng với `persona_timeout`, **không** có inquiry #2 |

Đo trên hộp thư thật (2026-12-07, run online thật): một session chết sinh **4 mail** và **4 login** trong 13 phút — mốc T-30 phút (03:19:26), mốc T-5 phút (03:44:22), rồi 2 inquiry của nhánh 401 (03:48:58 và 03:53:03, vì `relogin_used` bị reset trong `finally` nên 401 thứ hai mở vòng login mới).

Sau thay đổi này: **mỗi session tốn đúng 2 login và 2 mail** (T-30 phút + T-5 phút). Nếu operator không bấm link nào, token chết, run dừng — **không** có mail cứu vãn nữa.

### 5.3 Không nhắc lại link — 0 mail, 0 login

`PersonaWatcher` gửi **một** mail cho mỗi link, rồi im. **Không** có mail nhắc lại.

Lý do: link sống 240 s. Một mail nhắc lại gửi lúc 100 s hoặc 200 s vẫn tới kịp, nhưng nó **không** sống lâu hơn link — và link của mốc T-30 phút chết trước mốc T-5 phút, nên một mail nhắc lại về link T-30 phút là mail về một link **đã chết**.

Đo trên hộp thư thật (2026-12-07): một lần renew sinh **9 mail** — link, 2 mail nhắc lại, link của mốc sau, 2 mail nhắc lại nữa, rồi 2 mail của nhánh 401. Trong 9 mail đó chỉ **4** là link sống. Sau thay đổi này: **mỗi mốc đúng 1 mail**, và nhánh 401 **không** gửi mail nữa (§5.2b).

### 5.4 Watchdog không gia hạn session của run đã kết thúc

Khi `run_state.halted` đã đúng, watchdog **tắt mình** và không renew nữa. Một lần renew sau khi run đã kết thúc tốn 1 login của ngày (trong 25) và bắt người vận hành bấm link persona cho một run không còn sinh ra gì.

> Lịch sử: trước đây `PROACTIVE_MAX_FAILURES = 1` — **một** lần click-miss là watchdog tắt vĩnh viễn (`_disabled = True`) và dừng run. Đây chính là nguyên nhân run 2026-11-18 (11:14 → 15:10) chết sau 3h55m dù email persona **đã** gửi đúng thread. Knob này đã bị bỏ.


## 6. RunState — vì sao run dừng

Bốn lý do có thể dừng run trước khi nó có đủ alpha:

| Lý do | Nghĩa |
|---|---|
| `login_cap` | hết `LOGIN_DAILY_LIMIT` login của ngày |
| `persona_timeout` | persona không xác minh trong 240 s |
| `session_dead` | session chết và không gia hạn được |
| `stopped` | operator dừng run (SIGTERM hoặc mail `BRAIN STOP`) |

**Lý do đầu tiên thắng** — nó giải thích các lý do sau. `RunState.halt()` đánh dấu guard chết, báo dispatcher, và set `stop_event` (các submit slot đang chờ event đó ⇒ nếu không set, chúng chờ hết drain timeout).

> `smtp_down` **không còn** là một lý do dừng: mail server hỏng **không** giết run. `Mailer._send()` bỏ qua lỗi SMTP (in ra `[notify] mail not sent: …`) và run đi tiếp — một mail server sập 4 phút không được phép vứt bỏ hàng giờ mô phỏng. Mail persona có cơ chế gửi lại (`PersonaWatcher._retry_at`).

## 7. Server trigger

Server nằm ở `Functions/trigger/server.py` (`TriggerServer`); `main.py` chỉ giữ cờ `--serve` làm entry point thứ hai:

```bash
uv run main.py           # pipeline (lệnh tái lập số liệu — GIỮ NGUYÊN)
uv run main.py --serve   # server trigger, chờ
```

Cờ tường minh (không phải mặc định) vì `uv run main.py` là lệnh đã sinh ra **mọi số liệu** trong `Diary/`; đảo nó thành server sẽ làm mọi lệnh tái lập cũ sai.

### 7.1 Route

| Route | Method | Trả về | Ý nghĩa |
|---|---|---|---|
| `/health` | GET | `{"ok": true, "running": bool}` | server còn sống, run đang chạy hay không |
| `/run` | POST | `{"started": bool, "running": bool}` | `started=false` ⇒ đã có run đang chạy |
| `/docs` | GET | Swagger UI | test bằng mouse |

### 7.2 RunTrigger

`RunTrigger` (`Functions/trigger/process.py`) giữ child process của run:

```python
self._process = subprocess.Popen(
    [UV_EXECUTABLE, "run", "main.py"],
    cwd=const.REPO_ROOT, env=env,
    stdout=log, stderr=subprocess.STDOUT,
    start_new_session=True,
)
```

| Quyết định | Vì sao |
|---|---|
| spawn subprocess, **không** gọi `main()` in-process | `main()` có thread riêng (notify) + `ProcessPoolExecutor`; gọi in-process để lại thread mồ côi khi server restart |
| `start_new_session=True` | run sống tiếp sau khi server tắt, không bị SIGHUP |
| `env` có `BRAIN_NOTIFY=1` | run tự gửi mail persona, nên không cần terminal |
| log → `results/<YYYY-MM-DD>/triggered_run.log` | `results/` đã gitignore; stdout của run bị block-buffer khi redirect. Folder theo ngày được tính lúc trigger, không lúc server khởi động — server có thể sống qua nửa đêm |
| `cwd=const.REPO_ROOT` | `uv run main.py` phải chạy ở gốc repo (đường dẫn tương đối) |
| `uv run main.py` (không phải `python`) | giữ đúng lệnh đã ghi trong `Diary/methodology.md` ⇒ đường tái lập số liệu không đổi |
| `UV_EXECUTABLE` (đường dẫn tuyệt đối), **không** phải `"uv"` | Server chạy dưới systemd, `PATH` của systemd **không có** `~/.local/bin` ⇒ `Popen(["uv", ...])` chết với `No such file or directory: 'uv'`: mail bị ăn, run không chạy, không có dấu vết cho người đọc. `UV_EXECUTABLE` được resolve một lần lúc import (`shutil.which`, rồi `~/.local/bin/uv`, `~/.cargo/bin/uv`) |

**Progress bar trong log:** `tqdm` vẽ bar bằng carriage return (`\r`) để ghi đè trên terminal. File log không có terminal để ghi đè ⇒ mỗi lần redraw đều bị **append**, và một run 90 alpha làm log phình to (đo thực tế: 66% log là bar rác + padding). `Functions/display.py::ProgressBar` vẽ theo đích: stderr là tty ⇒ dùng bar tqdm thật; stderr là file ⇒ **không vẽ bar**, progress thành một dòng phẳng mỗi alpha (`Generating [...]: 12/90`) và `flush()` ngay (stdout bị block-buffer khi redirect, không flush thì status report đọc count cũ). `progress_report.generation_progress` đọc được cả hai dạng.

**Một run tại một thời điểm:** `RunTrigger.start()` trả `False` nếu đang có run. Đây là bảo vệ **trong RAM** — nếu server restart giữa run, trạng thái mất. Bảo vệ bền là **lock file** `.brain/run.lock` (đã có, xem §7.4 Bước 3).

### 7.3 Bind loopback

`serve()` mặc định `host="127.0.0.1"`. Không bind `0.0.0.0` ⇒ không lộ cổng ra LAN `192.168.1.22`.

### 7.4 Kế hoạch 5 bước còn lại

Bước 1 (server local) **đã xong**. Bốn bước còn lại, làm **từng bước một** — mỗi bước tự kiểm được mà không cần bước sau.

| Bước | Nội dung | Kết quả | Trạng thái |
|---|---|---|---|
| **1** | `uvicorn` + app tối giảu, bind `127.0.0.1`; `POST /run` spawn `uv run main.py`; `GET /health` | Test bằng `curl` local | ✅ **xong** |
| **2** | Trạng thái thật: PID, exit code, tail log; phân biệt `idle` / `running` / `finished` | Xem được run đang ở đâu | ✅ **xong** |
| **3** | Token auth + single-flight lock file (`.brain/run.lock`) chống trigger trùng | An toàn khi mở ra ngoài | ✅ **xong** |
| **4** | systemd unit (`Restart=always` + hardening) | Server sống qua reboot | ✅ **xong** |
| **5** | Trigger từ xa bằng mail (IMAP) | Trigger từ xa qua email | ✅ **xong** |

Tất cả nằm ở `Functions/trigger/` (`process.py`, `mail_trigger.py`, `server.py`, `service.py`, `knobs.py`) và phần pipeline ở `Functions/pipeline.py`. `main.py` giữ lại `RunDisplay`, `RunLogic`, `main()` và các tên mà test tiếp cận qua nó.

#### Bước 2 — trạng thái thật

`/health` trả về trạng thái đầy đủ:

| Trường | Nguồn | Vì sao cần |
|---|---|---|
| `state` | `idle` / `running` / `finished` | biết run đang ở đâu |
| `pid` | `self._process.pid` | để `kill` thủ công khi run kẹt |
| `started_at` | lúc `start()` | biết run đã chạy bao lâu |
| `finished_at` | lúc `poll()` báo đã xong | run kết thúc lúc nào |
| `exit_code` | `self._process.poll()` khi đã xong | run kết thúc mã 0 hay lỗi |
| `log_path` | nơi run ghi log | log của run đang chạy nằm ở đâu |
| `tail` | 20 dòng cuối của log | nhìn được tiến độ mà không cần `tail` |

**Ranh giới trạng thái:**

| Trạng thái | Điều kiện | Nghĩa |
|---|---|---|
| `idle` | chưa có run nào lần nào | server mới, chưa trigger |
| `running` | `poll() is None` | run đang chạy |
| `finished` | `poll() is not None` | run đã xong, `exit_code` nói kết quả |

Lưu ý: `poll()` trả `None` khi process còn sống, và **giá trị exit** khi đã xong — cùng một lệnh trả về hai kiểu dữ liệu khác nhau, nên phải so sánh với `None` chứ không dùng truthiness. Exit code `0` là falsy: đọc bằng truthiness sẽ báo "đang chạy" mãi mãi.

#### Bước 3 — token auth + lock file

| Việc | Vì sao |
|---|---|
| Token trong header (ví dụ `Authorization: Bearer <token>`) | `/run` khởi động một pipeline tiêu 1 login + 3 slot simulation. Ai cũng gọi được là hỏng quota. |
| So sánh constant-time (`hmac.compare_digest`) | tránh rò rỉ token theo thời gian |
| Lock file `.brain/run.lock` | bảo vệ hiện tại chỉ là **RAM**: server restart giữa run là mất dấu run, và run cũ vẫn chạy ⇒ hai run chạy song song. Lock file sống qua restart. |

Token phải đọc từ `os.environ` (như `BRAIN_NOTIFY`), **không** từ `.env` — cùng lý do: `.env` trên máy không được tay bật được auth trong test.

**Server không có token thì đóng**: `_authorised()` trả `False` khi `BRAIN_TRIGGER_TOKEN` không được đặt. Một server mở cho mọi người là mỗi lần gọi là một login + 3 slot simulation của nền tảng.

**Lock file chứa process group, không phải PID.** `uv run main.py` spawn python thật là **con** của tiến trình `uv`:

```
PID    PGID   CMD
135050 135050 uv run main.py
135054 135050 .venv/bin/python3 main.py     ← pipeline thật
```

Nếu lock chỉ giữ PID của `uv`, một run mà `uv` đã chết nhưng python còn sống sẽ không bị phát hiện. Lock giữ **PGID** và sống bằng `os.killpg(pgid, 0)` — hỏi kernel mà không gửi tín hiệu nào. `ProcessLookupError` ⇒ group rỗng ⇒ run đã chết; `PermissionError` ⇒ group còn sống.

**Lock file là JSON** (`pgid`, `started_at`, `log_path`) để server vừa restart còn kể lại được cả câu chuyện của run nó thừa tưởng, không chỉ "có gì đó đang chạy".

#### Bước 4 — systemd unit

Máy có `systemd` đang chạy (`systemctl is-system-running` → `running`) ⇒ unit file làm được.

| Chỗ | Cấu hình |
|---|---|
| `ExecStart` | `uv run main.py --serve` (+ `--mail` nếu bật watcher mailbox) |
| `WorkingDirectory` | gốc repo (đường dẫn tương đối của `uv run`) |
| `Restart` | `on-failure`, `RestartSec=10`, `StartLimitIntervalSec=300`, `StartLimitBurst=5` ⇒ server sống qua crash nhưng không vòng restart vô hạn (đo ngày 2026-12-17: `Restart=always` đạt counter 3491 khi cổng bị chiếm) |
| `Environment` | `BRAIN_NOTIFY=1` (để run gửi mail persona) + token của Bước 3 |
| Hardening | `NoNewPrivileges`, `PrivateTmp`, `ProtectSystem=strict` + `ReadWritePaths=<repo>/results <repo>/.brain` |

`ProtectSystem=strict` làm thư mục repo **chỉ đọc**, nên `results/` và `.brain/` phải được mở riêng — nếu không, run sẽ crash khi ghi file.

Unit file được **sinh ra từ `main.py`** (`uv run main.py --install-service [--mail]`) chứ không viết tay: unit và code phục vụ nó nằm cùng chỗ nên không thể trôi lệch nhau. File unit giữ token dạng rõ nên được đặt quyền `0600`.

Đã kiểm: `systemd-analyze verify` ⇒ OK; service chạy thật dưới `ProtectSystem=strict` và ghi được vào `results/`.

#### Bước 5 — trigger từ xa

IP public `14.169.171.84` bị **CGNAT** chặn inbound (đã probe từ 3 node nước ngoài ⇒ "Connection refused"). Không mở port trực tiếp được.

**Đã từng dùng Cloudflare Tunnel** (`cloudflared`) để expose server ra ngoài. Cách này đã bị **gỡ bỏ khỏi codebase ngày 2026-11-17** vì không dùng tới: trigger thật đi qua mail, mail vào máy bằng kết nối **outbound** (port 993) nên không NAT nào chặn được. `main.py` không còn code tunnel, không còn cờ `--tunnel`.

**Gửi mail để trigger** (`imaplib`, stdlib, không cần dependency mới): mail đi vào máy qua kết nối outbound (port 993), không có NAT nào chặn được. Độ trễ = chu kỳ poll (30–60 s), không đáng kể với run kéo dài hàng giờ.

Nhưng `aiosmtplib` **không** làm được: nó là client SMTP (**gửi**), còn nhận mail là IMAP/POP3 (**nhận**). `imaplib` có sẵn trong stdlib, có `search` / `fetch` / `store` / `idle`.

Ràng buộc thời gian: `PERSONA_TIMEOUT_SECONDS = 240` (4 phút). Trigger bằng mail ⇒ link persona phải được bấm trong 4 phút, nếu không run chết. Cơ chế mail persona (`PersonaWatcher`) đã sẵn sàng cho việc này — vòng kín là: gửi mail trigger → run chạy → mail persona → bấm link → run tiếp tục → mail tổng kết.

**Đã làm (`MailTrigger` trong `Functions/trigger/mail_trigger.py`):**

| Việc | Chi tiết |
|---|---|
| Mailbox | `SMTP_USER` — cùng account gửi mail thông báo. Mail trigger là mail **gửi tới** account đó từ địa chỉ khác ⇒ không có vòng lặp gửi lại. |
| Subject | `BRAIN RUN`, không phân biệt hoa thường, bỏ khoảng trắng thừa. `Re:` / `Fwd:` **không** kích hoạt. |
| Chỉ mail chưa đọc | mail đã đọc là mail đã xử lý ⇒ một mail, một run. |
| Poll | mỗi 60 s, thread daemon |
| IMAP host | suy ra từ `SMTP_HOST` (`smtp.` → `imap.`), không thêm key mới vào `.env` |

**Vấn đề đã gặp và cách sửa:** mailbox có **15.157 mail chưa đọc**. Fetch từng mail một mất **7.9 s** ⇒ vượt quá chu kỳ poll. Sửa: chỉ đọc **20 mail mới nhất** và fetch **một lệnh** (thay vì 20 lệnh) ⇒ còn **1.2 s**.

> `imaplib` trả về payload xen kẽ `(tuple, b')')` — mỗi mail một tuple rồi một dấu ngoặc. Code lọc `isinstance(part, tuple)` mới khớp đúng với uid; nếu `zip` thẳng sẽ lệch và đọc subject của mail khác.

**Đã kiểm:** gửi mail `BRAIN RUN` thật vào INBOX ⇒ watcher bắt được ⇒ run start ⇒ `POST /stop` dừng được (exit code 143).

## 8. Mạng: vì sao không expose thẳng được

Máy chạy dự án: IP public `14.169.171.84` (VNPT), IP LAN `192.168.1.22` ⇒ **CGNAT**. Probe TCP từ 3 node nước ngoài (Moldova/Sweden/USA) vào `14.169.171.84:7070` ⇒ **"Connection refused"** ở cả 3.

Máy có IPv6 global `2001:ee0:d784:4720::/64` có default route, nhưng mạng di động 4G không có IPv6 ⇒ DNS `AAAA` không phải đường tin cậy.

**Kết luận:** không mở cổng trực tiếp được. Trigger từ xa đi qua **mail** (outbound IMAP) nên không cần đường vào nào cả. Cloudflare Tunnel từng là cách để có đường vào, nay đã gỡ.

## 9. Test

`tests/test_notify_offline.py` (56 test) + `tests/fake_persona_platform.py` (fake HTTP server trên 127.0.0.1 mô phỏng đúng flow persona của platform).

Fake platform mô phỏng:

| Endpoint | Hành vi |
|---|---|
| `POST /authentication` | 401 + `WWW-Authenticate: persona` + `Location` **mới cho mỗi lần** (như platform thật) |
| `POST /persona/inquiry/<id>` | 201 khi test đã approve, 401 khi chưa |
| `GET /authentication` | thời gian còn lại của token (read-only, không tốn login) |

Nguyên tắc test của feature: **không sửa test cũ**. Mọi tham số mới có default `None` ở cuối, feature mặc định tắt, không I/O ngoài khi tắt, mọi thread daemon + join trong `finally`.

## 10. Kế hoạch dựng server: bước nào xong, bước nào chưa

Đây là **Bước 2–5** của kế hoạch §7.4. Bảng dưới ghi trạng thái thật của từng bước: phần lớn đã xong, một bước còn chưa, một bước đã bị gỡ có chủ ý. Mỗi bước phải tự kiểm được mà không cần bước sau — đó là lý do chúng được làm theo thứ tự.

| Việc | Bước | Trạng thái |
|---|---|---|
| Exit code + PID + tail log trong `/health` | 2 | ✅ **xong** — `/health` trả `state`/`pid`/`started_at`/`finished_at`/`exit_code`/`log_path`/`tail` |
| `POST /run` nhận tham số (`alpha_count`) | 2 | ⬜ **chưa** — dùng config mặc định của `main.py` |
| Token auth cho `/run` | 3 | ✅ **xong** — `Authorization: Bearer <token>`, so sánh constant-time; không có token thì server **đóng** |
| Lock file bền (`.brain/run.lock`) | 3 | ✅ **xong** — JSON, giữ **PGID** (không phải PID) để sống qua restart của server |
| systemd unit | 4 | ✅ **xong** — sinh từ `main.py --install-service`, `systemd-analyze verify` OK, service đang chạy |
| Cloudflare Tunnel | 5 | 🚫 **đã gỡ** — không dùng tới; trigger đi qua mail (outbound IMAP) nên không cần đường vào. Code đã xóa khỏi `main.py` ngày 2026-11-17 |
| Trigger qua email (IMAP) | 5 | ✅ **xong** — `MailTrigger` dùng `imaplib` (stdlib); đã test với mail thật |

## 11. Dùng server

Mọi thao tác vận hành đi qua **một script duy nhất**: `scripts/brain_server.sh` (xem docstring ở đầu file). systemd user unit `brain-trigger.service` là chủ sở hữu duy nhất của server; script không dựng tiến trình thủ công.

```bash
./scripts/brain_server.sh            # mặc định = autostart: cài unit --mail, enable + linger, guard timer, desktop entry, rồi start
./scripts/brain_server.sh start      # bật thủ công (idempotent, không ngắt run đang chạy)
./scripts/brain_server.sh restart    # nạp lại unit sau khi cập nhật code, chờ READY
./scripts/brain_server.sh stop       # tắt hẳn: unit, guard timer, linger, desktop entry
./scripts/brain_server.sh status     # báo unit, cổng listen, --mail trên unit + process, health
```

**Hợp đồng "listen mail"**: `start`, `restart`, `autostart` chỉ trả `READY ... mail watcher enabled` khi **cả** unit đã nạp **lẫn** tiến trình đang listen `BRAIN_SERVER_PORT` đều chạy `main.py --serve --mail` và `/health` trả lời. Nếu unit bị cài thiếu `--mail`, `ensure_mail_unit` tự cài lại từ `uv run main.py --install-service --mail` (giữ token cũ ở `.brain/trigger_token`) rồi `daemon-reload` trước khi bật.

**Hợp đồng `stop`**: `systemctl stop` → `disable` unit + guard timer + linger → xóa `brain-trigger-guard.timer/service` và `~/.config/autostart/brain-trigger.desktop` → xác nhận cổng trống, không còn tiến trình `--serve --mail`. Không có timer/channel nào bật lại server; muốn listen mail lại thì gọi `autostart` hoặc `start`.

**Auto-start lúc mở máy**: `autostart` bật `linger` (unit chạy trước cả khi đăng nhập desktop), cài file `.desktop` làm dự phòng khi máy không bật được `linger`, và một guard timer `OnBootSec=60s` **chạy một lần** — xử lý trường hợp mạng/Ollama chưa sẵn lúc boot. Timer **không có chu kỳ lặp**, nên không bao giờ phá lệnh `stop`.

**`.env`**: gitignored, bắt buộc có credentials thật; script chặn sớm nếu thiếu hoặc còn giá trị mẫu của `.env.example` (không tự copy). Cổng đọc `BRAIN_SERVER_PORT` từ `.env` (mặc định của server là `9000`).

```bash
# Gọi HTTP trực tiếp (cần token)
curl -s http://127.0.0.1:9000/health
curl -s -X POST -H "Authorization: Bearer $(cat .brain/trigger_token)" http://127.0.0.1:9000/run
curl -s -X POST -H "Authorization: Bearer $(cat .brain/trigger_token)" http://127.0.0.1:9000/stop
```

**Trigger từ xa bằng mail**: gửi mail (từ địa chỉ khác) tới `SMTP_USER` với subject `BRAIN RUN`. Watcher poll mỗi 60 s.

**Token** đọc từ `BRAIN_TRIGGER_TOKEN` trong environment; service systemd đặt nó trong unit file (quyền `0600`). Không có token thì mọi lệnh `/run` và `/stop` đều bị từ chối.

## 12. Gửi mail trigger

Script mẫu: `scripts/send_trigger.py`.

```bash
uv run scripts/send_trigger.py           # DRY RUN — chỉ in, không gửi
uv run scripts/send_trigger.py --send    # gửi thật
```

Mặc định:

| | |
|---|---|
| From | `NOTIFY_EMAIL` (`namduy1012@gmail.com`) |
| To | `SMTP_USER` (`namduy1012@gmail.com`) — **mailbox watcher theo dõi** |
| Subject | `BRAIN RUN` |

Ghi đè bằng `--sender`, `--to`, `--subject`.

**Đã kiểm:** gửi lúc 10:16:30 → watcher bắt được lúc 10:16:47 (17 s) → run start → `POST /stop` dừng được (exit 143).

**Chú ý:** mail trigger phải gửi **tới** `SMTP_USER` — đó là mailbox watcher theo dõi. Gửi sai chỗ thì không có gì xảy ra.

**Ngược lại**, mail *cảnh báo* của pipeline (link persona, tổng kết run) mặc định về `SMTP_USER` — cùng hộp thư đó. Trước đây `NOTIFY_EMAIL` trỏ tới hộp thư thứ hai (`namduytw2020@gmail.com`), nên link persona về nhầm chỗ: người vận hành phải mở thêm một inbox. Nay `.env` đặt `NOTIFY_EMAIL=namduy1012@gmail.com`, trùng với `SMTP_USER`. `NOTIFY_EMAIL` vẫn ghi đè được nếu thật sự muốn hai hộp thư khác nhau.

## 13. Knob của run đặt trong mail

Thân mail mang các knob của run, **mỗi dòng một `KEY=VALUE`**. Dòng không phải knob bị bỏ qua, nên mail vẫn có thể chào hỏi.

| Knob | Kiểu | Ví dụ | Nguồn giá trị hợp lệ |
|---|---|---|---|
| `REGION` | list | `REGION=USA,EUR` | 11 region của `config/scopes.yaml` (`AMR, ASI, CHN, DEU, EUR, GBR, GLB, HKG, IND, KOR, USA`) |
| `DELAY` | list int | `DELAY=0,1` | delay của `config/scopes.yaml` (0 và 1) |
| `UNIVERSE` | list | `UNIVERSE=TOP3000` | tên universe của `config/scopes.yaml` (tên **không** unique toàn cục) |
| `THEME_FIELD` | list | `THEME_FIELD=model,news` | 16 `categoryid` của `../platform/categoryid.md` |
| `SUB_CATEGORY` | list | `SUB_CATEGORY=model-mlai-models` | 40 `subcategoryid` của `config/taxonomy.yaml` |
| `DATASET` | list | `DATASET=model109` | 297 `datasetid` của `config/taxonomy.yaml` |
| `NEUTRALIZATION` | list | `NEUTRALIZATION=MARKET,INDUSTRY` | 11 mode của `ExpressionBuilder.NEUTRALIZATIONS` |
| `MODE` | enum | `MODE=theme` / `MODE=regular` / `MODE=theme-regular` / `MODE=spa-regular` | `theme`, `regular`, `theme-regular` hoặc `spa-regular` |
| `FIELD_COUNTS` | tuple int | `FIELD_COUNTS=2,3` | theo mode: `theme` 1..3, `regular` 1..2, `theme-regular` 3..64, `spa-regular` 1 |
| `ALPHA_COUNT` | int | `ALPHA_COUNT=20` | 1..5000 (mỗi alpha tốn 1 slot simulate) |
| `WORKERS` | int | `WORKERS=8` | 1..16 |

Dòng khác không nằm trong danh sách này **không set được** — danh sách là toàn bộ bề mặt mà mail chạm tới. Dòng có `=` mà tên **không phải knob** thì **bị từ chối**: mail trả lời `Không chạy được: knob unknown: <TÊN>` và không có run nào chạy.

Phân biệt "tên lạ" với "prose có `=`" bằng **hình dạng tên**: tên viết HOA (`ALPHA_COUNT`) hoặc có gạch dưới (`THEME_MODE`) là tên knob; `thanks=alot` là prose và bị bỏ qua.

Lý do từ chối chứ không bỏ qua: knob bị bỏ qua là knob mà run **làm bằng giá trị mặc định**, và người vận hành không được báo gì. Mode quyết định ngưỡng chấm điểm ⇒ mất mode là sai toàn bộ kết quả của run. Sự cố đo được ngày 25/11/2026: mail ghi `THEME_MODE=theme-regular` (tên cũ, chưa có alias) bị nuốt ⇒ run chạy mode `theme` (ngưỡng 1.0) thay vì `theme-regular` (2.69/1.58).

**Bốn mode của run:**

| Mode | 7 knob thu hẹp | Ngưỡng sharpe | Ngân sách operator | Uniform arm | Nghĩa là |
|---|---|---|---|---|---|
| `theme` (mặc định) | theo knob | 1.0 (mọi delay) | 8 | 0 | chạy theo các knob đó; knob rỗng = không lọc gì cả |
| `regular` | bị ép về `[]` | giới hạn platform: 2.69 (D0) / 1.58 (D1), CHN 3.49 / 2.07 | trần platform 64 | 1 | **mọi** region, **mọi** category, **mọi** neutralization |
| `theme-regular` | theo knob | giới hạn platform: 2.69 (D0) / 1.58 (D1), CHN 3.49 / 2.07 | `8 < operators ≤ OPERATOR_LIMIT` của config | 0 (khai thác weights, như `theme`) | chạy theo các knob đó, nhưng chỉ nhận alpha mà platform chấp nhận |
| `spa-regular` | scope giữ, catalog ép về `[]` | giới hạn platform: 2.69 (D0) / 1.58 (D1), CHN 3.49 / 2.07 | 2 (một template trên hai leg có sẵn) | 0 | trộn hai alpha đã đo của **một** scope trong `SPAlphas/`, không rút field |

`FIELD_COUNTS` cũng theo mode: `theme` 1..3, `regular` 1..2, `theme-regular` 3..64, `spa-regular` ép về 1.

**Bốn mode của run**, và mode quyết định **nguồn alpha** chứ không chỉ ngưỡng: `theme` / `regular` / `theme-regular` rút field từ catalog và dựng expression mới; `spa-regular` trộn hai alpha đã đo của **một** scope trong `SPAlphas/` mà không rút field nào. Đây là khác biệt ở **bước 1** của §4, không phải chỉ ở ngưỡng chấm.

Mode **thắng** knob: `MODE=regular` cùng `REGION=USA` ⇒ chạy mọi region, không phải USA. Mode là quyết định về cả run, nên nó quyết định luôn các knob nó phủ.

Mode `theme-regular` là mode **theo knob như `theme`, chấm điểm như `regular`**: nó dành cho "đào đúng region, đúng theme này — nhưng chỉ đưa tôi cái mà platform chấp nhận". Ngưỡng của nó là giới hạn `LOW_SHARPE` của platform, đọc thẳng từ payload `is.checks[]` (xem `../platform/ace-simulation.md` §10.7).

Tên mode cũng có alias: `theme_regular` và `theme-regular` là **cùng một mode**. Tên được quy về tên hiện hành ở **mọi** cửa vào: thân mail lẫn biến môi trường `BRAIN_RUN_OVERRIDES`.

**Giá trị rỗng = không lọc gì cả.** `REGION=` ⇒ rút region từ **mọi** region. `THEME_FIELD=` ⇒ rút field từ **mọi** category. Khác với bỏ hẳn dòng: bỏ dòng thì run dùng **mặc định của config** (`REGION=['GLB']` — chỉ GLB), còn `REGION=` rỗng thì là *tất cả*. Người vận hành viết đúng ý mà không phải nhớ dòng nào nên bỏ.

**Tên cũ vẫn chạy:** `THEME` là tên cũ của `THEME_FIELD` (knob lọc *field* theo `categoryid`, khác với "theme" của platform), và `THEME_MODE` là tên cũ của `MODE`. Mail đã soạn sẵn trong hộp thư vẫn ghi `THEME=model` và `THEME_MODE=theme-regular` và vẫn set được knob hiện hành. Tên cũ được quy về tên hiện hành ở **mọi** cửa vào: thân mail lẫn biến môi trường `BRAIN_RUN_OVERRIDES`. Lý do phải quy ở mọi cửa: tên knob lạ bị **từ chối** — nếu chỉ quy ở một cửa thì cửa kia sẽ âm thầm bỏ yêu cầu và chạy với giá trị mặc định.

**Giá trị sai bị từ chối ngay**, không chạy run: region không có trong `scopes.yaml`, theme field không có trong `categoryid.md`, subcategory/dataset không có trong `config/taxonomy.yaml`, neutralization không có trong danh sách 11 mode, `ALPHA_COUNT` vượt 5000, `FIELD_COUNTS` vượt 3, và **tên knob không có trong danh sách**. Lý do: lỗi đó nếu bỏ qua sẽ nổ ra hàng giờ sau, bên trong platform, khó đọc hơn nhiều.

**Mail mở đầu run báo cả bảy knob.** Chúng *quyết định* run: mode là ngưỡng mà alpha bị chấm, các knob còn lại là pool mà expression được rút ra. Mail "Starting simulation." ghi `MODE=…, SIM_MODE=…, REGION=…, DELAY=…, UNIVERSE=…, THEME_FIELD=…, SUB_CATEGORY=…, DATASET=…, NEUTRALIZATION=…, FIELD_COUNTS=…, ALPHA_COUNT=…, WORKERS=…` — đó là nơi duy nhất người vận hành thấy được run thực sự chạy mode nào và trên phạm vi nào.

**Đường đi của knob:** mail → `parse_mail_knobs()` → `RunTrigger.start(overrides=...)` → biến môi trường `BRAIN_RUN_OVERRIDES` của tiến trình con (JSON) → `main()` đọc lúc khởi động qua `run_overrides_from_env()` → `config.update(...)`.

JSON không có tuple, nên `FIELD_COUNTS` được đặt lại thành tuple khi đọc từ môi trường — nếu không, run sẽ thấy list ở nơi mặc định là tuple.

### 13.1 Mail bị từ chối khi **ba knob scope** không khớp nhau

Ba knob scope được kiểm **với nhau**, không kiểm riêng lẻ: một scope là bộ ba `(region, delay, universe)`, nên ba knob mà mỗi knob đều hợp lệ vẫn có thể để lại **không scope nào** (`ASI` không có delay 0).

| Mức | Chặn ở đâu | Login tốn | Operator thấy |
|---|---|---|---|
| pool scope rỗng | **mail** (`TriggerKnobs.parse`) | **0** | `Không chạy được: No scope left: REGION=['ASI'], DELAY=[0] …` |
| scope không chứa theme/dataset | **run** (`RunPipeline.run` bắt `ValueError`) | 1 | notice trong thread + mail tổng kết có CSV |
| pool quá nhỏ dưới `MIN_POOL_SIZE` | **không chặn** — alpha bị skip | 1 | mail tổng kết ghi `Alphas bị skip: N` + lý do |

**Mode được áp TRƯỚC khi kiểm.** `MODE=regular` xoá cả bảy knob thu hẹp, nên `MODE=regular` + `REGION=ASI` + `DELAY=0` là một run mọi region — **không** phải mail sai. Kiểm trước khi áp mode sẽ từ chối nhầm một mail hợp lệ.

**Cùng một câu chữ ở hai đầu:** `TriggerKnobs.scope_pool_error()` sinh câu báo lỗi, và `RunLogic.scope_pool()` ném `ValueError` **với đúng câu đó** ⇒ người vận hành đọc cùng một câu dù bắt lỗi ở đầu nào.

**`MODE=spa-regular` đổi pool, không đổi cửa kiểm.** `validate_scope_pool` rẽ sang `spa_pool_error` (`Functions/submit/spa_store.py`): pool là các bảng của `SPAlphas/` có ít nhất `SPA_MIN_LEGS = 9` dòng, thay vì các scope của `config/scopes.yaml`. Mail bị từ chối ở **cùng** chỗ, tốn **0** login, với câu mở đầu `No scope left for MODE=spa-regular: …` kèm ba nhóm: scope chưa có bảng, scope dưới sàn, scope dùng được. Chi tiết: [`spa-regular.md`](../submit/spa-regular.md).

**Vì sao `NARROWING_KNOBS` và `apply_mode()` nằm trong `Functions/trigger/knobs.py` chứ không ở `main.py`.** Hai tiến trình cần chúng: run áp mode (`RunLogic.apply_mode`) và watcher mailbox áp mode (`parse`). Hai bản sao ⇒ watcher từ chối mail mà run vẫn chạy được, hoặc ngược lại. `main.py` chỉ alias (`RunLogic.NARROWING_KNOBS = _NARROWING_KNOBS`).

Chi tiết đầy đủ (đường đi lỗi, số đo, quyết định): [`../research/concept/problem-pa-silent-run.md`](../../research/concept/ops/problem-pa-silent-run.md).


Script mẫu có sẵn các cờ tương ứng:

```bash
uv run scripts/send_trigger.py --region USA --theme-field model \
    --field-counts 2,3 --alpha-count 20
```

Chạy mọi region, mọi category (mode `regular`):

```bash
uv run scripts/send_trigger.py --mode regular --field-counts 2,3 --alpha-count 20
```

Theo region và theme, nhưng chỉ nhận alpha platform chấp nhận (mode `theme-regular`):

```bash
uv run scripts/send_trigger.py --mode theme-regular --region USA --theme-field model \
    --field-counts 2,3 --alpha-count 20
```

Ép cả ba tầng catalog (mỗi tầng tự lọc tầng nông):

```bash
uv run scripts/send_trigger.py --mode theme --region USA --delay 1 \
    --universe TOP3000 --theme-field model --sub-category model-valuation-models \
    --dataset model109 --neutralization MARKET --field-counts 2 --alpha-count 20
```

> **Ba tầng catalog phải khớp với nhau.** Chúng lồng nhau theo mã: `subcategoryid` có tiền tố `<categoryid>-`, và 1 dataset thuộc **đúng 1** subcategory. Ví dụ trên dùng `model109` ⇒ subcategory của nó là `model-valuation-models`; ghi `model-mlai-models` cùng `model109` là **cặp không tồn tại** ⇒ run dừng với `DATASET=['model109'] has no field in …` (xem P.A.b bên dưới). Bảng cha–con của 40 subcategory và 297 dataset nằm ở `config/taxonomy.yaml`.

Lưu ý: các knob lọc pool **theo scope**, nên phải khớp với nhau — `option` có ở 12 scope, `imbalance` ở 10, và một `dataset` có median **10/41 scope** (19 dataset chỉ có ở đúng 1 scope).

> **P.A — cặp không khớp.** Ba mức và cách xử lý: [`../research/concept/problem-pa-silent-run.md`](../../research/concept/ops/problem-pa-silent-run.md). Tóm tắt: pool scope rỗng bị **từ chối ngay ở mail** (0 login); scope không chứa theme/dataset **báo lỗi trong thread** rồi vẫn trả CSV; pool quá nhỏ **được đếm và báo trong mail tổng kết**.

**Đã kiểm:** gửi mail thật `REGION=USA, FIELD_COUNTS=2, ALPHA_COUNT=6` → watcher bắt được → `/proc/<pid>/environ` của tiến trình con có `BRAIN_RUN_OVERRIDES={"REGION": ["USA"], "FIELD_COUNTS": [2], "ALPHA_COUNT": 6}` ⇒ knob tới đúng tiến trình run.

## 14. Dừng run bằng mail (`BRAIN STOP`)

Mail có subject `BRAIN STOP` dừng run đang chạy. Subject **chính xác** (không phân biệt hoa thường, bỏ khoảng trắng thừa) — cùng quy tắc với `BRAIN RUN`: một mail chỉ *nhắc* tới "stop" không được dừng run ngoài ý muốn.

| | |
|---|---|
| Subject | `BRAIN STOP` (hoặc `Re: BRAIN STOP`) |
| Thân mail | không có knob nào — mail này không phải một run |
| Kết quả | `RunTrigger.stop()` → `os.killpg(pgid, SIGTERM)` |

Mail mới hơn thắng: một `BRAIN STOP` gửi sau một `BRAIN RUN` là lời cuối của người vận hành.

```bash
uv run scripts/send_trigger.py --stop --send
```

### 14.1 STOP nằm **trong** thread của run

Subject của một reply là subject của mail nó trả lời. Người vận hành trả lời vào thread `BRAIN RUN` bằng chữ `BRAIN STOP` ⇒ mail đó có subject `Re: BRAIN RUN` + header `In-Reply-To`, **không** phải subject `BRAIN STOP`. Nên STOP được nhận theo **hai** đường:

| Đường | Khi nào | Hàm |
|---|---|---|
| Subject | mail standalone: `BRAIN STOP` hoặc `Re: BRAIN STOP` | `mail_stop_matches()` |
| Body | mail reply: subject `Re: BRAIN RUN`, body có một **dòng** đúng bằng `BRAIN STOP` | `mail_body_stop_matches()` |

Và STOP phải được kiểm tra **trước** khi bỏ qua mail có `In-Reply-To`. Logic cũ bỏ qua mọi mail reply (để chống reply loop) ⇒ STOP trong thread bị nuốt, run chạy tiếp hàng giờ.

**Đo trên mailbox thật (2026-11-16):** người vận hành trả lời vào thread bằng **`Stop the run`** (không phải `BRAIN STOP`). So khớp đúng một chuỗi ⇒ không nhận ra ⇒ **run chạy tiếp tới 11:10** (kết thúc vì `persona_timeout`, không phải vì lệnh dừng).

Vì vậy `STOP_PHRASES` là một tập **đóng** các cách nói, so khớp theo **cả dòng** (dấu câu cuối bỏ đi trước khi so):

```
BRAIN STOP · STOP · STOP THE RUN · STOP RUN · DỪNG RUN · DỪNG
```

Một dòng chỉ *nhắc* tới việc dừng mà còn hỏi thêm thì không phải lệnh dừng ("Please stop the run" ⇒ không dừng).

Mailbox còn cần tìm theo **subject** của STOP: `STOP_SEARCH_SUBJECTS` gồm `BRAIN RUN`, `BRAIN STOP`, `STOP THE RUN`, `STOP RUN`. Chữ `STOP` trần **không** được dò: mailbox có hàng chục mail chỉ *nhắc* tới nó (thông báo broker, newsletter) và chúng sẽ chiếm hết cửa sổ scan.

### 14.2 `send_trigger.py --stop` gửi **trong** thread

`--stop` đọc `.brain/mail_thread.json` và gửi subject `Re: {subject của thread}` + `In-Reply-To` + `References`, body là `BRAIN STOP`. Không có thread (run qua HTTP) ⇒ subject `BRAIN STOP`, không header reply.

### 14.3 Một mail action cũ hơn bị supersede

Watcher chỉ hành động trên mail **mới nhất** có subject hành động. Các mail action **cũ hơn** trong cùng cửa sổ scan được ghi vào danh sách "đã xử lý" cùng lúc (`_superseded()`), vì để chúng chưa xử lý thì poll sau sẽ hành động lại:

| Tình huống | Không có supersede | Có supersede |
|---|---|---|
| Operator gửi `BRAIN RUN` hai lần | 2 run, 2 login, 2 link persona | 1 run (mail mới thay mail cũ) |
| `BRAIN RUN` cũ, `BRAIN STOP` mới | STOP dừng run, nhưng poll sau khởi động run mới từ mail `BRAIN RUN` cũ | STOP dừng run, mail `BRAIN RUN` cũ đã xử lý |
| `BRAIN STOP` cũ, `BRAIN RUN` mới | STOP cũ dừng nhầm run vừa khởi động | RUN mới là lời cuối, STOP cũ bị bỏ qua |

Thread của conversation cũng phải **giữ nguyên** khi mail trigger không khởi động được run (đã có run đang chạy): `restore_mail_thread()` đặt lại thread cũ, vì run đang chạy và STOP trả lời nó thuộc thread **của nó**.

## 14.4 Watcher dò mail theo **subject**, không theo cờ `\Seen`

Đây là điều kiện **tiên quyết** của toàn bộ mail-trigger: nếu watcher không nhìn thấy mail thì mọi thứ còn lại vô nghĩa.

Cờ `\Seen` **không** dùng được làm tín hiệu "mail chưa xử lý", vì **Gmail đánh dấu `\Seen` ngay khi mail tới** nếu mail do chính operator gửi vào chính inbox của ông ta: mail đã được "đọc" bởi client đã gửi nó.

Đo trên mailbox thật (2026-11-16): mail `BRAIN RUN` operator gửi từ webmail lúc 00:28:37 tới với cờ `\Seen` **đã bật**. Watcher dò bằng `SEARCH UNSEEN` ⇒ không thấy mail đó ⇒ **run không khởi động, không có log, không có mail báo lại**. Khi xóa cờ `\Seen` thủ công, watcher tìm thấy mail ngay lập tức và run chạy bình thường.

Cách sửa:

| | Cũ | Mới |
|---|---|---|
| Dò mail | `SEARCH UNSEEN` | `SEARCH SUBJECT "BRAIN RUN"` + `SEARCH SUBJECT "BRAIN STOP"` |
| "Đã xử lý" | cờ `\Seen` của mailbox | `Message-ID` trong `.brain/mail_handled.json` |
| Số ứng viên | ~15.000 mail chưa đọc | vài mail có subject hành động |

Danh sách `Message-ID` đã xử lý nằm trong **file** chứ không trong RAM: server hay bị restart (terminal mới, autostart), và danh sách trong RAM sẽ biến mọi trigger thành trigger lần đầu sau mỗi lần restart.

Hệ quả phụ: watcher không còn **tự** đánh dấu mail đã đọc. Mail trigger vẫn hiện là "chưa đọc" trong Gmail — không sao, vì cờ đó không mang ý nghĩa gì với hệ thống nữa.

## 14.5 Server **trả lời** trong thread của mail trigger

Mỗi mail trigger được server **trả lời lại trong đúng thread của nó** (`In-Reply-To` + `References` + subject `Re: {subject của trigger}`), tag `[trigger reply]`:

| Tình huống | Nội dung câu trả lời |
|---|---|
| Knob sai (`ALPHA_COUNT=9999`) | `Không chạy được: ALPHA_COUNT must be between 1 and 5000.` + nhắc gửi lại |
| Đã có run đang chạy | `Một run đang chạy, nên lệnh này không tạo run mới.` + giờ bắt đầu của run đó |
| Có lệnh dừng | `Đã nhận lệnh dừng. Run đang dừng dần: …` |

**Vì sao cần:** đo trên mailbox thật (2026-11-16) mail `BRAIN RUN` với `ALPHA_COUNT=90` bị **từ chối âm thầm** — `parse_mail_knobs` trả lỗi, watcher chỉ `print` vào journal của server, rồi `mark_mail_handled` đốt `Message-ID`. Người vận hành **không nhận được gì** và không biết vì sao. Một trigger chết trong im lặng là một trigger mà người vận hành chờ hàng giờ.

Cap của `ALPHA_COUNT` cũng bị nâng từ 60 lên 200: batch mặc định của dự án là `FIELD_COUNTS=(2,3)` + `ALPHA_COUNT=45` ⇒ **90 alpha**, nên cap 60 từ chối chính mail hợp lệ của người vận hành.

**Mail của server được đánh dấu** bằng header `X-Brain-Trigger: server` và watcher **bỏ qua** mọi mail mang header đó. Lý do: câu trả lời của server nằm trong cùng thread, và thân của nó có chữ "dừng" — đọc như lệnh thì server tự dừng run mà nó vừa khởi động.

## 14.6 Reply trong thread **là** một trigger, nếu nó mang knob

Từ 2026-11-27: một mail có `In-Reply-To` **không** bị bỏ qua nữa — nó là một trigger khi và chỉ khi nó mang knob của run.

| Mail | Có `In-Reply-To` | Mang knob | Kết quả |
|---|---|---|---|
| Mail của server (persona link, tổng kết) | có | không (đã bị loại bằng `X-Brain-Trigger`) | bỏ qua |
| Mail của server | có | có (`MODE=…` trong mail "Starting simulation") | bỏ qua (header) |
| Reply của operator, **không** có knob | có | không | bỏ qua |
| **Reply của operator, sửa config** | có | **có** | **chạy run** |
| Mail mới `BRAIN RUN` | không | có | chạy run |

**Vì sao đổi (đo trên mailbox thật, 2026-11-27):** operator gửi `BRAIN RUN` với config sai (`ALPHA_COUNT=9999` vượt cap 200) ⇒ server từ chối và yêu cầu gửi lại trong **đúng thread đó**. Operator bấm Reply, viết config đúng, gửi lại. **Không có run, không có câu trả lời** — im lặng. Nguyên nhân: `_find_action_mail` bỏ qua **mọi** mail có `In-Reply-To`, vì các mail của một run cũng là reply và nằm cùng hộp thư.

Cơ chế chống reply-loop không bị đụng tới: mail của server đã bị loại **riêng**, bằng header `X-Brain-Trigger: server`, ngay trước khi kiểm tra `In-Reply-To`. Cái bị bỏ qua trước đây là **tất cả** reply, kể cả reply của operator.

**Dòng quote không được đọc.** Mail client trích lại mail nó trả lời, nên config sai (`ALPHA_COUNT=9999`) quay lại trong reply. Đọc nó thì run chạy đúng giá trị bị từ chối. Vì vậy:

- `TriggerKnobs.parse` **bỏ qua** dòng bắt đầu bằng `>`;
- `carries_knob` (cùng file) cũng bỏ qua dòng đó, để reply không mang knob cũng không bị coi là trigger.

**Reply mang knob sai vẫn bị từ chối, trong thread.** Đúng luật của một mail trigger mới: `Không chạy được: ALPHA_COUNT must be between 1 and 5000.` — cùng một parser, cùng một câu chữ.

**Đã kiểm:** offline (`tests/test_mail_reply_correction.py`, 8 test) + **online trên mailbox thật**: gửi config sai → server từ chối → reply trong thread với config đúng → run khởi động với đúng knob của reply (`REGION=['USA'], DELAY=[1], UNIVERSE=['TOP3000']`), và các mail của run nằm trong thread của reply.

### 14.7 Reply `report` — potential tính tới thời điểm hiện tại, giữa run

Reply trong thread của run đang chạy với một dòng đúng `report` (mọi kiểu chữ) là lệnh lấy **snapshot**: server trả lời ngay trong thread với các file `session_*_potential*.csv` của run hiện tại (chỉ dòng thuộc run đó, lọc theo `simulated_at`), kèm số potential từng file và dòng tiến độ như lệnh status. Đây là đường để operator lấy `alpha_id` tự check/submit thủ công trên BRAIN trong lúc run hàng nghìn alpha vẫn đang mô phỏng dở.

Ba ràng buộc cứng:

- **Chỉ khi run đang chạy.** Không có run thì trả `No run is going.` — snapshot của run đã kết thúc là việc của mail tổng kết cuối run, không phải của lệnh này.
- **Chỉ đọc.** Lệnh không đụng dispatcher, không đánh dấu alpha đã lấy; gọi lặp lại cho snapshot đầy đủ hơn, không mất dòng nào.
- **Chống đọc dở:** file được đọc toàn bộ một lần; dòng cuối không kết thúc bằng newline (đang được ghi) bị bỏ nguyên dòng, không parse nửa vời. Chưa có potential nào thì không đính kèm file — một đính kèm rỗng đọc như mail lỗi.

Thứ tự ưu tiên trong một reply: `STOP` trước, `report` trước status ask, vì `report` là lệnh cụ thể hơn. Helper đọc snapshot là `SessionReport.potential_attachments()`, thân mail dựng bởi `progress_report.potential_report_lines()`, và `send_answer` nhận thêm `attachments`.

## 15. Run bị dừng vẫn trả lại CSV (SIGTERM)

`RunTrigger.stop()` gửi `SIGTERM` cho **cả nhóm** tiến trình. Python xử lý SIGTERM bằng cách **chết ngay** — `finally` không chạy ⇒ không có mail tổng kết, không có CSV.

`main.py` bắt SIGTERM (`_install_stop_handler`):

1. `run_state.halt("stopped")` — dừng run qua đúng đường của các kết thúc khác (`login_cap`, `persona_timeout`, `session_dead`), nên dispatcher và các submit slot dừng đúng cách.
2. `raise SystemExit(143)` — main thread tháo ra ngay, kể cả khi nó đang chờ persona (chỗ duy nhất mà không có gì khác nhận ra lệnh dừng trong nhiều phút).

`SystemExit` bay khỏi `_run_the_pipeline` **trước** bước 10 ⇒ `_mail_summary` không chạy. Vì vậy `_run_the_pipeline` bọc thân trong `try/except SystemExit` và gọi lại `_mail_summary` trên đường đó: CSV của run phải về tới người vận hành, và đó là lý do họ dừng run.

**Tín hiệu đến HAI LẦN.** `killpg` gửi tín hiệu cho group, và `uv` chuyển tiếp tín hiệu của nó xuống python nó spawn — python nhận SIGTERM hai lần. Handler chỉ hành động ở lần đầu (`acted`); lần thứ hai phải **không** ném lại `SystemExit`, vì đó là đúng lúc summary đang được viết.

**Worker của process pool không kế thừa handler** (`SIG_DFL`) ⇒ chết theo ⇒ `future.result()` ném `BrokenProcessPool`. `_run_the_pipeline` bắt nó, và chỉ bỏ qua khi run đã halt; nếu không, lỗi nổi lên như mọi lỗi khác.

**Đã kiểm (offline, xem §16):** run thật là child process thật, nhận SIGTERM thật cho group → CSV trên đĩa + mail tổng kết có `Lý do dừng: stopped` + đính kèm CSV. Cả trường hợp nhận 2 tín hiệu.

**Không bao giờ SIGKILL.** Bản cũ của `RunTrigger.stop()` đợi 10 s rồi `os.killpg(pgid, 9)`. Mười giây đó **rơi vào giữa lúc drain**: run cần chờ các simulation đang nằm trên platform (tới 3600 s), và một SIGKILL giữa chừng ném mất CSV của run + mail tổng kết — đúng thứ người vận hành đòi khi họ dừng run. `stop()` giờ chỉ gửi SIGTERM và **không đợi**: run tự tháo ra theo đường `except SystemExit`.

**Lock file chỉ mất khi group đã chết.** `_clear_lock()` hỏi **kernel** (`os.killpg(pgid, 0)`), không hỏi RAM của server. Bản cũ hỏi `self._pgid` — mà nó là `None` khi server chưa từng start run ⇒ lock của một run đang unwind bị xoá ⇒ run thứ hai khởi động chạy song song với run thứ nhất.

## 15.1 Drain có trần: vì sao run phải kết thúc được

`RunLogic.drain_dispatcher()` chờ các submit slot xong rồi mới viết CSV và gửi mail tổng kết. Chờ đó **phải có trần**, vì một simulation mà platform giữ mãi ở `progress: 0.1` chiếm slot của nó **vĩnh viễn**:

| Tầng | Trước | Sau |
|---|---|---|
| `poll_simulation()` | `while True:` — không có ngân sách cho vòng lặp (chỉ có `timeout` cho **một** request) | `budget=SUBMIT_POLL_BUDGET_SECONDS` (5400 s) — xem §15.2 |
| `dispatcher.drain(timeout=…)` | `3600` — có trần nhưng **giá trị trả về bị bỏ qua** | `SUBMIT_DRAIN_TIMEOUT_SECONDS` (3600 s), và **giá trị trả về được dùng** |
| `dispatcher_thread.join()` | **không có timeout** ⇒ chờ slot kẹt vô hạn, kể cả khi `drain` đã hết trần | `join(timeout=…)` với **cùng** ngân sách |

**Đo trên run thật (2026-11-17):** operator gửi STOP lúc 20:44:23, server nhận và trả lời lúc 20:44:55, generation dừng đúng lúc đó. Nhưng **3 giờ sau** vẫn chưa có CSV: hai simulation (`1kbGSa3DX584bi5jdmc4xGA` POST 18:32:54, `1nNTGA2oe50ta5tZ1K0idBS` POST 18:49:36) vẫn ở `progress: 0.1` trên platform — probe trực tiếp trả `HTTP 200 {"progress":0.1}` + `Retry-After: 5.0`. Hai slot bị chiếm vô hạn, `join()` không trần nên run không thoát được, và `except SystemExit` (đường thoát của SIGTERM) gọi **cùng** `drain_dispatcher` ⇒ **tín hiệu dừng không thoát được khỏi chỗ đang chờ**.

**Hệ quả với người vận hành:** sau khi STOP, mail tổng kết và CSV về **muộn nhất `SUBMIT_DRAIN_TIMEOUT_SECONDS`** (60 phút) kể từ lúc dừng, thay vì không bao giờ. Trong thực tế nó về **sớm hơn nhiều**: mỗi simulation có deadline riêng của nó (§15.3), nên một simulation treo bị huỷ trong vài phút. Alpha của các simulation treo **không** có trong CSV của run — chúng không sinh ra alpha nào, và chúng vẫn nằm trên platform.

Slot là **daemon thread** ⇒ những slot còn kẹt chết cùng tiến trình khi run kết thúc; run không bị treo vì chúng.

#### 15.1.1 Drain hết trần thì **huỷ** simulation còn treo (2026-11-19)

Trần drain **ngắn hơn** trần poll ⇒ nhánh huỷ nằm trong poll (`_run_slot`, khi hết `SUBMIT_POLL_BUDGET_SECONDS`) **không bao giờ kịp chạy** trong đúng kịch bản nó sinh ra: run dừng lúc một simulation đang bị platform đẩy vào `progress: 0.1`.

Đo lại bằng mock platform (`stuck` mode): `drain finished cleanly: False`, `DELETE /simulations calls: 0`, `simulations still alive on the platform: 1`. Simulation treo **giữ 1 trong 8 slot đồng thời của platform** (giới hạn đo lại 2026-11-26 là 8, xem [`../platform/ace-simulation.md`](../../platform/api/ace-simulation.md) §9.5) ⇒ mọi simulation mới của run sau đó trả giá bằng `429`.

Cách sửa: khi drain **hết trần** mà vẫn còn slot đang làm việc, run **chủ động huỷ** mọi simulation còn treo (`SubmitDispatcher.cancel_pending()` — `DELETE /simulations/{id}`) và viết một row cho mỗi cái:

| | |
|---|---|
| Row | `outcome=simulation_cancelled` ⇒ `fail_alphas` — simulation đã bị **xoá** trên platform nên **không có alpha_id**, không có metrics, ngày mai sẽ sinh expression khác chứ không thử lại alpha này (sửa 2026-11-19, xem §15.3) |
| Claim | `registry.complete()` được gọi **trước** ⇒ một simulation chỉ có **một** row, kể cả khi slot đang poll nó đúng lúc đó (slot thua claim ⇒ không viết row thứ hai) |
| Poll sau khi huỷ | `GET` trả `404` ⇒ `poll_simulation` trả về `simulation gone (HTTP 404)` **ngay**, thay vì quay vòng tới hết budget trên một simulation vĩnh viễn không trả lời |

### 15.2 Ngân sách của vòng poll: chống treo ở tầng gốc

§15.1 chặn hậu quả (run treo khi dừng). Nhưng khi run **đang chạy**, một simulation bị platform đẩy vào `progress: 0.1` vẫn giữ slot của nó **vô hạn** ⇒ 3 slot mất 2 ⇒ năng suất của run tụt còn 1/3 mà không có gì báo.

Đo trên 3 run thật (2026-11-15..17, **394 simulation đã hoàn tất**): p50 = 7 phút, p90 = 16, p99 = 34, max = 67 phút. Simulation bị đẩy vào `progress: 0.1` thì **không bao giờ** đi tiếp (đo 2026-11-17: hai cái nằm đó 3 tiếng, không nhúc nhích).

| Tầng | Trước | Sau |
|---|---|---|
| `poll_simulation()` — 1 request | `timeout=SUBMIT_POLL_TIMEOUT_SECONDS` (120 s) | giữ nguyên |
| `poll_simulation()` — **cả vòng lặp** | `while True:` — **không có trần** | `budget=SUBMIT_POLL_BUDGET_SECONDS` (5400 s = 90 phút) |
| Simulation bị bỏ | nằm vô hạn trong queue của platform | `DELETE /simulations/{id}` → HTTP 200, GET sau đó 404 |

**Vì sao 90 phút.** Cao hơn simulation chậm nhất từng đo (67 phút) khoảng 1/3 ⇒ **không bao giờ cắt ngang một simulation platform đang thực sự làm việc**. Ngắn hơn thì mất alpha; dài hơn thì slot vẫn kẹt.

**Vì sao phải `DELETE` chứ không chỉ bỏ đi.** Một simulation còn nằm trong queue của platform thì **chiếm 1 slot đồng thời của platform** (trần đo được: 7). Bỏ đi không chỉ mất alpha đó — nó còn làm **mọi simulation mới của run** phải trả giá bằng `429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED` (đúng như log 2026-11-17: hai simulation kẹt đã làm run phải chờ 429 liên tục 09:31→09:42).

**Phân loại kết quả.** Hết ngân sách ⇒ row `outcome=simulation_cancelled` ⇒ nhánh fail, **không** phải nhánh ứng viên: simulation đã bị **xoá** trên platform, nó **không có alpha**, và ngày mai run sinh expression **khác** chứ không thử lại alpha này. (Trước 2026-11-19 dòng này là `outcome=submit_error` ⇒ `submitable.csv` — sai, xem §15.3.)

**Đo trên platform (2026-11-17):** `DELETE /simulations/1kbGSa3DX584bi5jdmc4xGA` → HTTP 200; `GET` lại → `404 {"detail":"Not found."}`. Tương tự với `1nNTGA2oe50ta5tZ1K0idBS`. Cả hai simulation treo đã **bị huỷ thật**, không còn chiếm slot của platform.

**Bốn tầng bảo vệ, từ trong ra ngoài:**

| # | Tầng | Hết hạn thì | Chặn được cái gì |
|---|---|---|---|
| 1 | `SUBMIT_SIMULATION_DEADLINE_SECONDS` (45 phút, **từ lúc POST**) | slot được trả lại, simulation bị huỷ | simulation bị cắt oan vì deadline của drain tới trước (§15.3) |
| 2 | `SUBMIT_POLL_BUDGET_SECONDS` (90 phút) | slot được trả lại, simulation bị huỷ | run mất slot khi platform đẩy simulation vào `progress: 0.1` |
| 3 | — | (đã bỏ: nhánh submit không còn tồn tại) | — |
| 4 | `SUBMIT_DRAIN_TIMEOUT_SECONDS` (60 phút) | run kết thúc, **simulation còn treo bị huỷ** (§15.1.1), CSV + mail về | run treo lúc dừng; simulation treo giữ slot của platform |

Test: `tests/test_anti_hang.py` (8 test) — poll hết ngân sách, simulation bị huỷ + row không có alpha, run vẫn đi tiếp sau một simulation treo, **drain hết trần thì huỷ simulation còn treo**, **deadline tính từ POST của chính nó** (simulation POST muộn không bị cắt), **simulation quá deadline riêng bị drain huỷ ngay**, và **trần cứng của drain dài hơn deadline riêng**.

### 15.3 Một simulation bị huỷ **không** phải alpha để submit lại (2026-11-19)

> **Cập nhật 2026-11-24:** toàn bộ taxonomy cũ 5 file đã bị thay bằng taxonomy 8 file (`session_`/`total_` × 4 nhánh). Mọi outcome không phải `potential` — kể cả `simulation_cancelled` — nay đi vào nhánh `fail_alphas`. Tên file cũ trong phần dưới đây là **lịch sử** của bug 2026-11-19, không phải hành vi hiện tại.

**Phát hiện.** Run 2026-11-19 ghi 2 dòng vào `submitable.csv` với `outcome=submit_error`, `alpha_id` **rỗng**, sharpe rỗng — cùng lý do *"Run kết thúc trước khi simulation xong — simulation đã bị huỷ trên platform (HTTP 200) … Thử lại ngày mai."*

**Vì sao sai.** `submitable.csv` có một contract rõ ràng: **mọi dòng trong đó đều là một alpha đã TỒN TẠI trên platform** (có `alpha_id`), chỉ đang chờ quota hoặc hệ thống submit. Đó là lý do tên file là "submitable" — thứ sẽ được submit. Một simulation bị huỷ thì **không có alpha**: nó đã bị `DELETE /simulations/{id}` (HTTP 200) trước khi sinh ra thứ gì. Ngày mai pipeline **sinh expression ngẫu nhiên mới**, nó **không** thử lại alpha đã xoá. Vậy nên câu *"Thử lại ngày mai"* là **sai thực tế**: ngày mai không có gì để thử lại.

Đòi hỏi contract cũng đúng: một dòng trong `submitable.csv` mà không có `alpha_id` thì không submit được — người vận hành mở file ra thấy một dòng trống mọi chỗ, không biết phải làm gì với nó.

**Sửa.** Outcome mới `simulation_cancelled` ⇒ nhánh fail (cùng nhánh với `simulation_error`: không có alpha, không có metrics). Ba chỗ ghi nó: `cancel_pending()` (drain hết trần), nhánh `poll budget exceeded`, và nhánh `simulation gone (HTTP 404)`.

Nhánh `timeout` (poll request timeout / 503) **giữ nguyên** là `measurement_error` ⇒ cũng nhánh fail: ở đó simulation **còn sống** trên platform, alpha **có thể** còn được sinh ra, nên "đo lại được" là đúng.

**Root cause tầng 2 — drain huỷ quá sớm.** Trần drain (900 s) được đo từ lúc drain **bắt đầu**, không phải từ lúc mỗi simulation được POST. Timeline thật của run 2026-11-19:

| Giờ | Việc |
|---|---|
| 10:16:26–10:16:37 | 3 simulation đầu được POST (3 slot) |
| ~10:16:47 | generation xong (6/6) ⇒ drain bắt đầu ⇒ deadline = **10:31:47** |
| 10:22:16 | slot 1 rảnh ⇒ POST alpha #4 |
| 10:25:08 | slot 2 rảnh ⇒ POST alpha #5 |
| 10:26:08 | slot 3 rảnh ⇒ POST alpha #6 |
| 10:31:47 | drain hết trần ⇒ huỷ alpha #4 (**9.5 phút** trên platform) và #5 (**6.6 phút**) |

Đo trên 394 simulation đã hoàn tất (2026-11-15..17): **p50 = 7 phút, p90 = 16, p99 = 34, max = 67**. Alpha #4 bị huỷ ở 9.5 phút (p50–p90), alpha #5 ở 6.6 phút (dưới p50). Cả hai **còn đang chạy bình thường** và đã bị giết vì deadline chung của drain tới trước. Đây là mất alpha thật, không phải lỗi phân loại.

**Sửa tầng 2 — hai tầng deadline thay vì một.** Mỗi simulation có **deadline riêng của nó**, đếm từ lúc **chính nó** được POST (`SUBMIT_SIMULATION_DEADLINE_SECONDS` = **45 phút**); drain giữ một **trần cứng** (`SUBMIT_DRAIN_TIMEOUT_SECONDS` = **60 phút**) là trần tuyệt đối cho mọi thứ.

| | Trước (sai) | Sau |
|---|---|---|
| Deadline của một simulation | deadline **chung** của drain, đo từ lúc drain bắt đầu | deadline **riêng**, đo từ lúc simulation được POST |
| Simulation treo (`progress: 0.1`, 2026-11-17: nằm đó 3 tiếng) | chờ hết deadline chung rồi mới bị huỷ | quá deadline riêng ngay khi drain bắt đầu ⇒ **bị huỷ trong vài phút** |
| Simulation được POST muộn (hôm nay: 9.5 và 6.6 phút) | bị huỷ dưới p50 của platform | được chờ tới hết deadline riêng của nó |
| Trần cứng (operator chờ tối đa) | 15 phút | 60 phút |

**Vì sao 45 phút cho deadline riêng.** Trên 394 simulation đã hoàn tất: p99 = 34 phút, max = 67. 45 phút nằm **trên p99** ⇒ không cắt ngang một simulation mà platform đang thực sự làm việc. (67 phút của max là ngoại lệ đơn lẻ, và nó vẫn nằm dưới trần cứng 60 phút của drain.)

**Vì sao trần cứng 60 phút.** Đây là câu trả lời cho *"operator bấm STOP thì chờ tối đa bao lâu?"*. Nó phải **lớn hơn** deadline riêng, nếu không thì drain hết trần trước khi deadline riêng kịp quyết định ⇒ cơ chế bảo vệ alpha biến mất. 60 > 45 là đúng thứ tự, và test `test_the_hard_cap_of_the_drain_is_longer_than_the_deadline_of_a_simulation` chốt thứ tự đó.

**Vì sao cơ chế chống treo không bị chậm lại.** Simulation treo đã POST từ lâu ⇒ `posted_at` cũ ⇒ vượt deadline riêng ngay khi drain bắt đầu ⇒ bị huỷ trong vài phút, **không** phải chờ 45 phút. `dispatcher.drain()` gọi `_cancel_expired()` mỗi vòng, và `_cancel_expired()` lấy **claim** của registry **trước** khi `DELETE` ⇒ một simulation chỉ có **một** row, kể cả khi slot đang poll nó đúng lúc đó.

**Trần của vòng poll cũng được tính lại.** `poll_simulation(budget=…)` nhận **phần đời còn lại** của riêng simulation đó (`posted_at + 45 phút − giờ hiện tại`), thay vì một ngân sách chung. Nhánh "poll budget exceeded" do đó **là** deadline riêng hết hạn, và `SUBMIT_POLL_BUDGET_SECONDS` (90 phút) chỉ còn là lưới an toàn tuyệt đối của vòng lặp.

**Một thay đổi phụ đáng kể trong `poll_simulation`.** Trần được kiểm **sau** mỗi lần poll trả về "đang chạy", không phải **trước** request. Lý do: một simulation vừa xong khi hết hạn thì phải được **đọc ra** — nếu kiểm trước request, alpha đã tồn tại trên platform mà vẫn bị vứt đi.

## 16. Test offline: không login platform thật

Có thể test trọn kịch bản vận hành **không** login BRAIN thật — không tốn login nào trong 25/ngày, không tốn slot simulate nào.

| Thành phần | Bản thật | Bản giả |
|---|---|---|
| Platform BRAIN | `api.worldquantbrain.com` | `tests/mock_brain.py` — `MockBrain`, nói đúng protocol BRAIN qua HTTP trên loopback |
| Mail server | Gmail SMTP 465 | `tests/fake_smtp_server.py` — SMTP thật trên loopback, có STARTTLS với cert self-signed (`tests/fixtures/`) |
| Mailbox (watcher) | IMAP Gmail | `tests/test_scenario_offline.py` — `FakeImap` trả đúng shape của `imaplib` |
| Persona | browser thật | `tests/fake_persona_platform.py` — `FakePersonaPlatform` |

**Code client là code thật** — cùng `BrainLogin`, cùng `SessionGuard`, cùng `SubmitDispatcher`, cùng `Mailer`. Chỉ "phía bên kia socket" là giả. Đó là điểm: test chứng minh hành vi của pipeline thật, không phải của một bản rút gọn.

```bash
uv run pytest tests/test_scenario_offline.py tests/test_run_signals.py -q
```

**`BRAIN_STATE_DIR`**: test phải có state dir riêng. `login_log.txt` đếm login của **ngày**, dùng chung cho mọi run của máy — test dùng chung folder của project sẽ **tiêu hạn mức login của người vận hành** và run dừng với `login_cap` trước khi sinh alpha nào. Biến môi trường `BRAIN_STATE_DIR` đổi thư mục state (`Functions/constants.py`).

**Hệ quả cho `NOTIFY_EMAIL`**: mail của pipeline về mặc định tới `SMTP_USER` — cùng hộp thư mà watcher IMAP theo dõi và mà mail trigger gửi tới. `NOTIFY_EMAIL` vẫn ghi đè được nếu thật sự muốn hai hộp thư khác nhau.

## 17. `Retry-After` không phải lúc nào cũng là số (F3)

Header là số giây dạng **string**, và string có thể là **float** (`"5.0"`, `"0.5"` — đo trên platform). RFC 9110 còn cho phép dạng **HTTP-date** ⇒ `float()` ném `ValueError` ⇒ **slot chết giữa run**.

⇒ Sửa: helper `retry_after_seconds(headers, default)` — parse float, không parse được thì dùng `default` (**không bao giờ 0**, vì 0 nghĩa là "không chờ" ⇒ biến platform chậm thành hot loop).

## 18. Mọi HTTP call cần timeout (F4)

`SessionGuard.request()` không truyền `timeout` ⇒ socket platform không đóng giữ slot **vô hạn**. Các vòng lặp quanh request có ngân sách riêng, nhưng một request không bao giờ trả về thì không bao giờ tới được chúng.

⇒ Sửa: `SESSION_REQUEST_TIMEOUT_SECONDS = 120` (bằng trần của một request trong `poll_simulation`).

