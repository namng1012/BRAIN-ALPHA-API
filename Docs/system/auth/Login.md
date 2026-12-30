# Đăng nhập WorldQuant BRAIN API

Ghi lại toàn bộ kỹ thuật đăng nhập vào BRAIN platform, dựa trên `Functions/auth/login.py` hiện tại.

## 0. Cấu trúc code

```
Brain-Alpha-API/
├── main.py                    # entry point, gọi BrainLogin
├── Functions/
│   ├── __init__.py
│   ├── constants.py           # PERSONA_TIMEOUT_SECONDS, RELOGIN_THRESHOLD_SECONDS…
│   ├── auth/
│   │   ├── __init__.py
│   │   ├── login.py           # class BrainLogin — toàn bộ logic đăng nhập
│   │   └── session_guard.py   # class SessionGuard — 401 → re-login 1 lần
│   ├── notify/                # feature notify (xem notify.md)
│   │   ├── login_budget.py    # class LoginTracker + LoginCounter
│   │   ├── run_state.py       # class RunState
│   │   ├── mail_thread.py     # thread của hội thoại + list mail đã xử lý
│   │   └── ...
│   ├── catalog/               # cache và catalog của BRAIN
│   ├── generation/            # bộ sinh expression, worker, LLM
│   ├── submit/                # dispatcher, brain_api, result_store, registry
│   ├── trigger/               # mail trigger, server, process, knobs
│   ├── pipeline.py            # thứ tự các bước của một run
│   ├── display.py             # output ra terminal
│   └── utils/                 # sampler có seed tái lập được
├── tests/                     # test offline, mock_brain (fake platform)
└── .brain/                    # runtime state
    ├── session.json           # cache cookie (JWT)
    ├── persona_url.txt        # link xác minh persona (tạm, xoá khi login OK)
    └── login_log.txt          # lịch sử login của ngày (chỉ khi BRAIN_NOTIFY=1)
```

`BrainLogin` là class có state (`base_url`, `state_dir`, các path), nên các method là **instance method** — không dùng global.

| Method | Việc |
|---|---|
| `credentials()` | đọc `[email, password]` từ `.env` |
| `check_login(s)` | số giây còn lại của session, `0` = chết |
| `save_session(s)` / `load_session()` | ghi/đọc cookie cache |
| `start_session(email, password)` | POST `/authentication` + xử lý persona |
| `get_session()` | entry point: cache còn sống → tái dùng, không thì login mới |

## 1. Tổng quan

BRAIN không dùng API key. Auth dựa trên **session cookie** (JWT) + **Persona biometric verification**.

| Khái niệm | Giá trị |
|---|---|
| Base URL | `https://api.worldquantbrain.com` (override qua env `BRAIN_API_URL`) |
| Endpoint login | `POST /authentication` |
| Endpoint check | `GET /authentication` → `{"token": {"expiry": <unix ts>}}` |
| Endpoint persona | `POST /authentication/persona?inquiry=inq_XXX` |
| JWT | session cookie tên `t` |
| File cache | `.brain/session.json` |
| File link persona | `.brain/persona_url.txt` |

## 2. Luồng xác thực

```
POST /authentication
   │
   ├─ 200 ──────────────────────────► đã có JWT, trả cookie "t"
   │
   └─ 401 + WWW-Authenticate: persona
          │
          ├─ Location: /authentication/persona?inquiry=inq_XXX
          │     → in ra terminal + ghi vào .brain/persona_url.txt
          │
          └─ poll POST /authentication/persona?inquiry=inq_XXX
                 ├─ 201 ──► xác minh thành công, server set cookie "t"
                 └─ khác ─► chờ rồi thử lại
```

**Điểm mấu chốt:** `401` + header `WWW-Authenticate: persona` là tín hiệu bắt buộc phải xác minh sinh trắc học. Nếu `WWW-Authenticate` khác `persona` → sai email/password.

## 3. Persona là gì

Persona là dịch vụ xác minh danh tính của WorldQuant. Mỗi lần login là một **`inquiry`** (phiên xác minh) riêng với id dạng `inq_XXX`.

- Bắt buộc làm **thủ công trên trình duyệt**: chụp mặt / giọng nói, v.v.
- Không tự động hoá được — đây là bản chất bảo mật, không phải hạn chế kỹ thuật.
- Nhưng **phần chờ** (poll server) thì tự động hoá được.

## 4. Các kỹ thuật đã dùng

### 4.1 Poll server thay vì chờ Enter

Bản gốc (từ `ace_lib.py`) dùng `input()` để chờ người dùng bấm Enter, rồi mới hỏi server. Điều này buộc phải quay lại terminal.

Bản hiện tại poll tự động:

```python
deadline = time.monotonic() + PERSONA_TIMEOUT_SECONDS
while True:
    if s.post(inquiry_url).status_code == 201:
        break
    if time.monotonic() > deadline:
        print("\nBiometrics authentication timed out ...")
        return None
    time.sleep(PERSONA_POLL_INTERVAL_SECONDS)
```

- `PERSONA_POLL_INTERVAL_SECONDS = 5` — nhịp hỏi server
- `PERSONA_TIMEOUT_SECONDS = 240` — bỏ sau **4 phút**
- Dùng `time.monotonic()` chứ không phải `time.time()`: monotonic không bị ảnh hưởng bởi đổi đồng hồ hệ thống (NTP sync, đổi múi giờ).

**Vì sao 240 s, không 600 s.** Timeout này **không phải** ngân sách kiên nhẫn — nó là **thời gian sống của link**. Đo trên platform (2026-11-11, trình duyệt): trang Persona trả lời *"Session expired — request a new link"* khoảng **4 phút** sau khi inquiry được tạo, trong khi API vẫn trả `403 INQUIRY_INCOMPLETE` — link chết **không phân biệt được** với link chưa xác minh từ phía API. Nên client không thể phát hiện link chết; nó chỉ có thể dừng **trước khi** nó xảy ra.

Bản cũ chờ 600 s ⇒ poll một link đã chết thêm 6 phút rồi bỏ, **không** đưa ra link mới nào, và tiêu 1 login của ngày vào việc vô ích. Đổi sang 240 s là chờ đúng bằng tuổi thọ của link.

### 4.2 Link persona lưu ra file

Khi script chạy detached (nohup / systemd / cron) thì `print` có thể không hiện ra terminal đang nhìn. Nên link được ghi song song vào `.brain/persona_url.txt`:

```python
self.persona_url_path.write_text(inquiry_url + "\n")
print(..., flush=True)
```

`flush=True` ép flush buffer ngay để output không bị đẩy lên khi process kết thúc.

File được xoá khi login thành công (`self.persona_url_path.unlink(missing_ok=True)`) để không đọc nhầm link cũ.

### 4.2b `pending_inquiry` — link còn đang chờ click không

File trên đĩa **không** nói được điều đó: nó bị xoá khi persona được xác minh, nhưng bộ nhớ của tracker thì không — nên một watcher đọc file sẽ không thấy link đã xác minh, còn watcher đọc bộ nhớ sẽ thấy nó và tưởng link vẫn còn việc.

`BrainLogin` giữ `pending_inquiry`: URL của inquiry **đang chờ** xác minh. Nó được set khi inquiry vừa tạo và **xoá** khi poll kết thúc — dù xác minh thành công (platform trả `201`) hay timeout:

```python
self.pending_inquiry = inquiry_url      # inquiry vừa tạo
...
self.pending_inquiry = ""              # poll kết thúc: xác minh xong hoặc timeout
```

Đây là tín hiệu duy nhất đáng tin về "inquiry còn sống hay không", vì login là bên duy nhất poll nó. Xem `notify.md` §5.3 để biết ai hỏi tín hiệu này.

### 4.3 Cache session để không login lại mỗi lần chạy

`.brain/session.json` lưu toàn bộ cookie (name/value/domain/path):

```python
json.dumps([{"name": c.name, "value": c.value, "domain": c.domain, "path": c.path}
            for c in s.cookies])
```

Lần sau `load_session()` dựng lại `requests.Session` từ cookie cache.

### 4.4 Ngưỡng re-login trước khi session chết

`RELOGIN_THRESHOLD_SECONDS = 500` (~8 phút): session còn sống ≥ ngưỡng này thì tái dùng, ngược lại login mới.

Logic: re-auth **trước khi** session chết, chứ không phải sau — để không bao giờ gặp session chết giữa lúc chạy (giống `ace_lib.check_session_and_relogin`).

`ace_lib.check_session_and_relogin` dùng 2000s. Ngưỡng của dự án là **500s** — thấp hơn, để giảm số lần login (giới hạn 5 lần/phút và 25 lần/ngày) trong khi vẫn giữ ≥ 8 phút đệm cho một lần chạy.

Ngưỡng này **chỉ** được đọc ở `get_session()`, tức là **một lần lúc khởi động run**. Nó không giới hạn đời sống của session đang chạy: việc đó là của **hai mốc gia hạn** ở feature notify.

`check_login()` bắt lỗi trả về `0` = coi như hết hạn → login lại.

**Hai lớp bảo vệ quanh session.** `RELOGIN_THRESHOLD_SECONDS` chỉ là *ngưỡng thời gian*; cơ chế **chủ động** gia hạn session nằm ở feature notify:

| Lớp | Cơ chế | Khi nào |
|---|---|---|
| Phản ứng | `SessionGuard` (stock) | 401 trả về → re-login **1 lần** rồi bỏ |
| Phản ứng | `BudgetedSessionGuard` (notify) | 401 → re-login **1 lần** (`MAX_REFRESH_PER_REQUEST = 1`); thất bại thì dừng run. Nếu operator đã được hỏi persona mà không trả lời (`LoginTracker.persona_missed`) thì **không** mở inquiry mới — xem `notify.md` §5.2b |
| Chủ động | `SessionWatchdog` (notify) | đọc `GET /authentication` (read-only, **không** tốn login) mỗi 30 s; gia hạn ở **hai mốc**: T-30 phút và T-5 phút |

Watchdog renew **trước** khi session chết, không phải sau. Lý do: stock guard chỉ thấy 401 ⇒ phản ứng *sau* khi session đã chết, tức là giữa chừng một run có thể gặp session chết. Watchdog đọc thời gian còn lại nên đi trước. Xem `notify.md` §5.

### 4.5 `s.auth = (email, password)`

`requests` gửi HTTP Basic Auth header. Ở bước POST `/authentication` đầu tiên, server dùng header này để biết *ai* đang xin xác minh, rồi mới trả về `inquiry` tương ứng.

## 5. Credentials

`.env`:

```
BRAIN_CREDENTIALS=["email@example.com","password"]
```

Đọc bằng `json.loads(os.environ["BRAIN_CREDENTIALS"])` — dạng JSON array để password chứa ký tự đặc biệt (`"`, `,`) không vỡ.

> `.env` chứa credential thật → **không commit**. Folder `.brain/` cũng phải gitignore (chứa cookie + link xác minh).

## 6. Cách dùng thực tế

### 6.1 Chạy thường

```bash
uv run main.py
```

Cache còn sống → in `Reusing cached session, valid for <n>s`. Hết hạn → in link persona, chờ xác minh.

> `uv run main.py` là lệnh **tái lập số liệu** của dự án — nó chạy pipeline. Lệnh này được ghi lại trong `Diary/methodology.md` và phải giữ nguyên hành vi. Server chờ (trigger từ xa) là lệnh khác: `uv run main.py --serve` — xem `notify.md`.

### 6.2 Case SSH: máy A chạy code, máy B xác minh

**Cách 1 — copy link trực tiếp:**
```bash
# trên A
ssh user@machine-A
cd ~/Brain-Alpha-API && uv run main.py
# copy link → mở trên trình duyệt máy B
```

**Cách 2 — chạy detached, đọc link từ file:**
```bash
# trên A
nohup uv run main.py > login.log 2>&1 &
sleep 5
cat .brain/persona_url.txt     # copy link này sang máy B
```

**Cách 3 — theo dõi log real-time:**
```bash
# trên B
ssh user@machine-A 'tail -f ~/Brain-Alpha-API/login.log'
```

Cả 3 cách đều chỉ cần **mở link trên máy B**; script tự hoàn tất sau khi xác minh.

**Cách 4 — không cần terminal nào: link được gửi bằng email.** Bật feature notify (`BRAIN_NOTIFY=1`) thì `PersonaWatcher` theo dõi `.brain/persona_url.txt` và **gửi mail link xác minh** tới `NOTIFY_EMAIL` ngay khi platform viết ra link. Người nhận chỉ cần mở link trên điện thoại; run không cần terminal, không cần SSH. Xem `notify.md`.

## 7. Kiểm tra session đã sống chưa

```bash
uv run python -c "
from Functions.auth.login import BrainLogin
login = BrainLogin()
s = login.load_session()
print(login.check_login(s), 'seconds left')
"
```

## 8. Lỗi thường gặp

| Triệu chứng | Nguyên nhân |
|---|---|
| `Incorrect email or password` | `401` mà `WWW-Authenticate` ≠ `persona` → sai credential |
| `Biometrics authentication timed out` | Xác minh persona chưa hoàn tất trong **4 phút** (`PERSONA_TIMEOUT_SECONDS = 240`) — link đã chết, cần link mới |
| Persona từ chối | Ảnh/giọng không đạt chuẩn → làm lại inquiry mới |
| `401` khi gọi API dù cache còn "sống" | Session bị server revoke → xoá `.brain/session.json` rồi chạy lại |
| Run dừng với `persona_timeout` | Tín hiệu của `MAX_PERSONA_ATTEMPTS = 1`: không có lần thử thứ hai, vì platform chỉ cho 25 login/ngày |
| Run dừng với `login_cap` | Đã dùng hết `LOGIN_DAILY_LIMIT = 15` login của ngày (UTC) |
| Run dừng với `session_dead` | Session chết và **không** gia hạn được (watchdog đã hết **hai mốc**: T-30 phút và T-5 phút) |
| Run dừng với `persona_timeout` sau khi session đã chết | Operator đã được hỏi persona (T-30 phút hoặc T-5 phút) mà không xác minh ⇒ nhánh 401 **không** mở inquiry cứu vãn nữa (`notify.md` §5.2b) |

## 9. Ghi chú lịch sử

- `Functions/auth/login.py` là bản rút gọn từ `Docs/ACE_API__Gold_/ace_lib.py`: thay logic `input()` bằng poll + timeout, bổ sung cơ chế lưu link persona ra file cho môi trường SSH, và gom toàn bộ vào class `BrainLogin`.
- `main.py` là entry point: knob của một run + `main()` + `_run_the_pipeline()` + `RunTrigger`/`serve()` (server trigger). Xem [notify.md](../notify/notify.md) §7.
