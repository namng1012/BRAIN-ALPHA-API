# RED TEAM — `05_BRAINSTORM_MINING_IMPROVEMENTS.md` đối chiếu hệ thống hiện tại

**Ngày:** 2026-11-22
**Đối tượng:** `Reference-System-md/05_BRAINSTORM_MINING_IMPROVEMENTS.md` (1693 dòng)
**Đối chiếu:** `Functions/`, `main.py`, `tests/`, `config/scopes.yaml`
**Phương pháp:** đọc toàn bộ mã nguồn hiện tại, kiểm chứng **từng** claim của tài liệu bằng
line reference thật, không tin bất kỳ con số nào của tài liệu nếu chưa tự mở file kiểm.

---

## Tóm tắt điều hành

Tài liệu là một **bản thiết kế có chất lượng cao**: phần trích dẫn từ `Reference-System/` chính
xác, phần "giữ nguyên" (§4.10) đúng, và nguyên tắc "prior là trạng thái mặc định, heuristic
chỉ thay thế prior khi đủ bằng chứng" là quyết định thiết kế đúng.

**Nhưng tài liệu đang mô tả một hệ thống khác với hệ thống đang chạy.** Đây là red team, nên
tôi liệt kê những chỗ mà nếu triển khai nguyên văn, hệ thống **sẽ hỏng hoặc học sai**.

| Mức | Số lượng | Tóm tắt |
|---|---|---|
| **BLOCKER** | 5 | Triển khai nguyên văn → hệ thống hỏng, hoặc học sai một cách im lặng |
| **HIGH** | 7 | Học sai có thể, tốn quota, hoặc vi phạm reproducibility |
| **MEDIUM** | 6 | Suy giảm hiệu quả, rủi ro vận hành |
| **LOW** | 5 | Lỗi trích dẫn, lỗi tài liệu |

**Ba phát hiện nặng nhất** (chi tiết ở RT-01, RT-02, RT-03):

1. **`results/` bị chia theo ngày** — `constants.py:85-99`. Tài liệu đề xuất `decisions.csv` /
   `heuristic_ledger.sqlite` ở `results/`, nghĩa là **ledger bị xoá mỗi ngày**. Toàn bộ tiền đề
   "state giữa các run" sụp đổ.
2. **Không có seed ổn định** — `IntegerSampler.sample` với `seed=None` gọi `os.urandom(8)`
   (`Functions/utils/random.py:106-107`). Không thể xây khoá ledger ổn định cho một alpha.
3. **`reverse` được dựng lúc enqueue, không phải lúc dispatch** — `main.py:498-504, 529-549`.
   Đề xuất §4.6 "sinh biến thể trong dispatcher" **không khả thi** mà không thay đổi kiến trúc.

---

## RT-01 — BLOCKER: Ledger đề xuất nằm trong `results/` bị xoá mỗi ngày

**Claim của tài liệu (§4.7):**

```
results/
├── decisions.csv        ← MỚI
├── profiles.jsonl       ← MỚI
└── heuristic_ledger.sqlite  ← MỚI
```

**Thực tế trong code:**

```85:99:Functions/constants.py
RESULTS_ROOT = Path(os.environ.get("BRAIN_RESULTS_DIR", REPO_ROOT / "results"))


def daily_results_dir(now=None):
    """The folder of the day `now` belongs to, inside the results tree.
    ...
    """
    stamp = now if now is not None else datetime.now(TZ)
    return RESULTS_ROOT / stamp.astimezone(TZ).strftime("%Y-%m-%d")


RESULTS_DIR = daily_results_dir()
```

`RESULTS_DIR` = `results/<YYYY-MM-DD>/`, và nó được tính **lúc import module** — tức là
`results/` bên dưới `results/<ngày>/` là thư mục cha, **không phải** nơi ghi file.

**Hậu quả nếu triển khai nguyên văn:**

- `decisions.csv` đặt ở `results/decisions.csv` sẽ **không được đọc** bởi bất kỳ code nào,
  và mọi run sẽ ghi đè lên nhau (file append thì dần thành 1 file vô nghĩa gộp nhiều ngày).
- Nếu đặt đúng chỗ (`results/<ngày>/decisions.csv`) thì **mỗi ngày lại một ledger mới** →
  `MIN_RUN_FOR_LEARNING = 150` (§4.4) không bao giờ đạt được, vì ledger không sống sót qua
  ranh giới ngày.
- `heuristic_ledger.sqlite` mở bằng `sqlite3.connect()` sẽ **tạo file mới mỗi ngày** →
  mất toàn bộ lịch sử TS mỗi lần đổi ngày UTC+7.

**Đây không phải lỗi nhỏ.** Nó phủ định tiền đề cốt lõi của cả Phần 4: *"Ledger là
append-only, nằm ngoài `results/`, để một run đọc được ledger của các run trước"* (§4.1).
Tài liệu **tự mâu thuẫn**: §4.1 nói "nằm ngoài `results/`", §4.7 đặt nó **bên trong** `results/`.

**Fix bắt buộc:** ledger phải nằm ở `const.STATE_DIR` (`constants.py:70`, đã tồn tại sẵn và
**không** bị `git clean` xoá vì nó không nằm trong `results/` gitignored). Cụ thể:

```
.brain/heuristic/
├── decisions.csv       ← append-only, nguồn sự thật
├── profiles.jsonl      ← append-only
└── heuristic_ledger.sqlite  ← materialized view, rebuild được
```

`STATE_DIR` đã được define sẵn:
```70:70:Functions/constants.py
STATE_DIR = Path(os.environ.get("BRAIN_STATE_DIR", REPO_ROOT / ".brain"))
```

**Lưu ý thêm:** `SUBMIT_QUOTA_LOG_PATH = RESULTS_ROOT / "submit_quota.log"`
(`constants.py:147`) đặt ở `RESULTS_ROOT` — **ngoài** `results/<ngày>/`. Đây là tiền lệ
đúng trong chính codebase: **quota state phải sống sót ngày**. Ledger học phải theo cùng quy tắc.

**Lưu ý thứ hai:** nếu ledger nằm ngoài `results/`, nó **không được gitignore** mặc định
(cần kiểm tra `.gitignore`), và sẽ phải quyết định: commit ledger vào repo (dữ liệu nghiên
cứu, có giá trị) hay gitignore nó. Tài liệu chưa đề cập điều này.

---

## RT-02 — BLOCKER: Không có seed ổn định → không thể xây khoá ledger ổn định

**Claim của tài liệu (§4.1):**

```
key = (region, delay, universe, field_family, neutralization, decay_band, truncation_band, op_family)
```

**Vấn đề:** `field_family` và `op_family` được suy ra từ **expression đã sinh**. Để gắn một
quyết định (ví dụ "ta chọn `MARKET` neutralization") vào **đúng một alpha** trong ledger,
hệ thống cần biết alpha đó dùng `MARKET`. Điều đó khả thi — nhưng chỉ khi luồng ghi ledger
chạy **cùng process** với lúc sinh expression, hoặc phải truyền kèm profile.

**Vấn đề sâu hơn — reproducibility:**

```106:108:Functions/utils/random.py
        if seed is None:
            seed = int.from_bytes(os.urandom(8), "big")
        rng = np.random.default_rng([seed, stream])
```

Mọi draw (`_draw_neutralization`, `_draw_decay`, `_draw_truncation`, `sample_field_ids`)
đều dùng `seed=None` → **entropy từ OS**. Nghĩa là:

- Cùng một `run_id` + cùng một key **không tái lập được**. Không thể replay một alpha.
- Không thể kiểm chứng "alpha này fail vì neutralization `SECTOR`" một cách độc lập.
- **Không thể tính `passed` cho một key một cách nhất quán** nếu thuộc tính của alpha (decay
  cụ thể, truncation cụ thể, field cụ thể) là ngẫu nhiên.

**Điểm mấu chốt:** `key` trong §4.1 chứa `decay_band`, `truncation_band` — những thứ được
draw ngẫu nhiên. Một key có thể tích luỹ 12 quan sát qua **12 alpha khác nhau về mọi thứ
khác decay/truncation cụ thể**. Đó là học trên dữ liệu nhiễu.

**Đề xuất của tài liệu (`decay_band`) chỉ khớp với hiện thực nếu band được định nghĩa từ
`DECAY_BY_FAMILY` (tức theo family), không phải từ giá trị decay thực.** Nhưng `DECAY_BY_FAMILY`
chỉ có **3 family** (`NONE`/`MOD`/`AGGR`, `expression_builder.py:235-239`), và family lại
**được sinh ra từ neutralization** (`NEUTRALIZATION_FAMILY`, `:195-207`). Vậy `decay_band` là
hàm của `neutralization` → **key bị lặp thừa**. Khi đó TS trên `decay_band` là TS trên
`neutralization` — tức **trùng D9**, không phải chiều độc lập.

**Fix:** trước khi có ledger, phải có **seed ghi lại trong profile**. Cụ thể:
`profile["seed"]` + `profile["run_seed"]`, để mỗi alpha mang được điều kiện tái lập. Đây là
**tiền đề (G0)**, không phải chi tiết triển khai. Tài liệu §6.1 nói G0 chỉ ghi `profile` —
nhưng profile hiện tại **không chứa seed**, nên nó không giải quyết được vấn đề này.

---

## RT-03 — BLOCKER: §4.6 "sinh biến thể trong dispatcher" không khả thi với kiến trúc hiện tại

**Claim của tài liệu (§4.6):** mở rộng cơ chế `reverse` thành bảng biến thể 5 nhánh, sinh biến
thể trong lúc dispatcher xử lý kết quả, đẩy lên `queue_reverse`.

**Thực tế:** `reverse` **không được sinh trong dispatcher**. Nó được dựng **lúc enqueue**, trong
process cha, từ profile:

```498:504:main.py
        reversed_readable = profile.get("reverse_readable_expression")
        reversed_payload = None
        if online and reversed_readable:
            reversed_payload = ExpressionBuilder.simulation_payload(
                profile, reversed_readable,
            )
        return payload, reversed_payload, reversed_readable
```

```529:549:main.py
            "reverse": {
                "payload": reversed_payload,
                "description": profile.get("reverse_description", ""),
                "expression": f"reverse({expression})",
                "readable": reversed_readable,
                "scope": profile["scope"],
                "source": "reverse",
            } if reversed_readable else None,
```

Và dispatcher chỉ **đọc** nó:
```616:618:Functions/submit/dispatcher.py
            reverse_item = item.get("reverse")
            if reverse_item:
                self.enqueue(reverse_item, reverse=True)
```

**Hệ quả — 4 vấn đề riêng biệt:**

**(a) Không có profile trong dispatcher.** Để sinh biến thể "tăng decay 1 bậc", dispatcher cần
biết `decay` hiện tại của alpha — nó nằm trong `profile["settings"]["decay"]`, **không** nằm
trong `item`. `item` chỉ có `payload`, `description`, `expression`, `scope`, `source`, `reverse`.
`payload["settings"]["decay"]` **có** decay — nhưng `payload["settings"]["neutralization"]` và
`truncation` cũng có. Điều này **khả thi về mặt kỹ thuật** (đọc từ `item["payload"]["settings"]`),
nhưng tài liệu **không nói** dispatcher sẽ lấy settings từ đâu. Đây là chi tiết bị bỏ sót.

**(b) "Đổi neutralization" là biến đổi ở tầng *settings*, không phải expression.** Nhưng
dispatcher gửi payload qua API — có thể sửa `settings` trong payload. Tuy nhiên `reverse` hiện
tại dùng `simulation_payload(profile, expression)` — hàm này **đọc settings từ profile**
(`expression_builder.py:874-879`). Nếu sinh biến thể trong dispatcher thì phải **tự dựng lại
payload**, vi phạm `simulation_payload` — và vi phạm nguyên tắc mà tài liệu §4.10 tự đặt ra
("toàn bộ logic submit/check/verify: đã fail-closed cẩn thận").

**(c) `operator_count` không được kiểm tra lại.** Biến thể "thêm wrapper" sẽ tăng operator
count. Ràng buộc hiện tại:

```723:728:Functions/generation/expression_builder.py
                if self.operator_count(tree["expression"]) <= self.operator_limit:
                    # The post-join wrappers transform the combined signal, a
                    # position the leaf stage cannot reach. They are charged
                    # against whatever the tree left over, so they never push
                    # the expression past the limit.
                    expression, post = self._post_wrap(tree, pools[1], pools[2])
```

Biến thể sinh trong dispatcher **không đi qua** `_post_wrap` → **không** qua kiểm tra budget →
có thể vượt `PLATFORM_OPERATOR_LIMIT`. Tài liệu §4.10 nói "operator_count chính xác: sai =
simulation fail; đã verify 493/493" — nhưng §4.6 lại đề xuất một đường sinh expression **mới
không qua bộ kiểm tra đó**. **Đây là mâu thuẫn nội bộ của tài liệu.**

**(d) Không có mô hình quản lý vòng đời.** `reverse` hiện tại là **một** biến thể cho mỗi
alpha. Đề xuất §4.6 có **5 nhánh**, mỗi nhánh sinh biến thể → tối đa **5 biến thể/alpha**.
Với `ALPHA_COUNT = 45` × `FIELD_COUNTS = (2,3)` = **90 alpha/run** (`main.py:737, 741`),
worst-case là **450 biến thể**. Xem RT-04.

---

## RT-04 — HIGH: Biến thể nhân sẽ phá quota và backpressure

**Số liệu thật trong code:**

| Hằng | Giá trị | Nguồn |
|---|---|---|
| `SUBMIT_SLOTS` | 3 | `constants.py:334` |
| `SUBMIT_DAILY_QUOTA` | 4 | `constants.py:352` |
| `SUBMIT_QUOTA_HOUR_UTC7` | 15 | `constants.py:353` |
| `ALPHA_COUNT` | 45 | `main.py:741` |
| `FIELD_COUNTS` | `(2,3)` | `main.py:737` |
| Tổng alpha/run | **90** | 45 × 2 |

**Backpressure hiện tại:**

```520:521:main.py
        while dispatcher.pending_count() >= dispatcher.slots:
```

`pending_count()` = `len(queue_reverse) + len(queue_normal)` (`dispatcher.py:100`). Nghĩa là
**tổng** pending của cả hai queue phải < 3.

**Vấn đề 1 — ngân sách mô phỏng.** `SUBMIT_QUOTA_HOUR_UTC7 = 15` là giới hạn **15 simulation
mỗi giờ**. Một run sinh 90 alpha. Nếu §4.6 biến 90 thành 450 payload, thời gian chạy tăng
~5×. Ở 15 sim/giờ, 90 alpha cần ~6 giờ; 450 alpha cần **~30 giờ**. Run vượt qua ranh giới
ngày UTC+7 → **ledger bị chia** (xem RT-01) **và** quota 4 submit/ngày bị đốt trong một
ngày.

**Vấn đề 2 — queue priority làm starvation.** `queue_reverse` được ưu tiên **tuyệt đối**
(`dispatcher.py:168-169`: `if self.queue_reverse: job_item = self.queue_reverse.popleft()`).
Nếu §4.6 đẩy 5 biến thể cho mỗi alpha sai-dấu, `queue_reverse` sẽ **không bao giờ rỗng** →
**mọi alpha `queue_normal` bị đẩy lùi vô hạn**. Đây không phải starvation nhẹ — đây là
**mất hoàn toàn exploration**. Hệ thống chỉ thử biến thể của những alpha đã thất bại, không
thử alpha mới nữa. Và vì biến thể sinh từ alpha thất bại có xác suất pass thấp hơn, hệ thống
đi vào **vòng xoáy tự khuếy đại** (self-amplifying loop).

Đây là lỗi nghiêm trọng nhất về mặt hành vi: §4.6 tự mâu thuẫn với §4.4 (`MIN_OBS`) và
§5.3 ("Đừng học từ `results/` để quyết định ngay lập tức") — nó đề xuất học trong-run ở quy
mô lớn nhất.

**Fix bắt buộc:**
- Giới hạn cứng: `queue_reverse` **tối đa N phần tử** (N=3, bằng `SUBMIT_SLOTS`), và khi
  đầy → **drop biến thể mới**, không phải block.
- Tổng payload/run phải có budget (ví dụ `ALPHA_COUNT + 0.3 * ALPHA_COUNT` biến thể), và
  phải **tôn trọng `SUBMIT_QUOTA_HOUR_UTC7`**.
- Mỗi alpha chỉ sinh **1** biến thể, chọn theo nhánh ưu tiên (fail 1 gate > turnover).
- Chỉ sinh biến thể khi **đúng MỘT gate fail** (theo `marginal.py:84-107` mà tài liệu tự
  trích — nhưng bảng §4.6 **không** có cột "ngưỡng hẹp" như tài liệu tự nhận ở `:1017-1021`).

---

## RT-05 — HIGH: `save_results` nằm **trong** `self._lock` → ghi ledger sẽ chặn cả dispatcher

Đây là phát hiện về **concurrency**, và nó là phát hiện nguy hiểm nhất về mặt vận hành.

Dispatcher có **một** lock duy nhất, `threading.Lock` (không reentrant):

```82:83:Functions/submit/dispatcher.py
        self._lock = threading.Lock()  # protects the file writes of the slots
        self._trace_lock = threading.Lock()  # protects the trace file only
```

Và **mọi** lần ghi store đều nằm **bên trong** lock đó:

```611:614:Functions/submit/dispatcher.py
            with self._lock:
                row = self.store.save_results(metrics, item["source"], item["scope"],
                                              item["expression"], None, "sharpe_negative",
                                              simulated_at=simulated_at)
```

(tương tự ở `:626, :633, :653, :666, :686, :699, :824`)

**Điều này có nghĩa:** 3 thread slot (`SUBMIT_SLOTS = 3`) **đang tranh nhau một lock toàn cục**
cho mọi thao tác ghi file. Lock đó được giữ **xuyên suốt** thời gian ghi CSV + ghi
`alphas/<id>.json`.

**Nếu §4.7 thêm ghi SQLite + JSONL vào đúng chỗ đó:**
- Mỗi alpha thành công sẽ ghi: 1 dòng `decisions.csv` (có thể **nhiều dòng** — "một alpha sinh
  ra nhiều dòng (mỗi quyết định một dòng)"), 1 dòng `profiles.jsonl`, và **nhiều** `INSERT`
  vào SQLite.
- Với **15 quyết định/alpha** (§4.5 D1–D15), đó là **15 INSERT + 15 dòng CSV** mỗi alpha,
  tất cả dưới lock toàn cục.
- `sqlite3.connect()` mặc định là **synchronous=FULL** → mỗi commit là **fsync**. 15 fsync
  trên ổ SSD là ~15–150 ms. × 3 thread tranh lock = **stall toàn bộ dispatcher**.

**Đây chính là loại lỗi mà `tests/test_anti_hang.py` được viết để bắt** — file test đó mô tả
đúng cơ chế "slot phải được trả lại". Thêm latency vào critical section sẽ làm hệ thống
**chậm** hơn, và với `SUBMIT_QUOTA_HOUR_UTC7 = 15`, chậm = ít alpha = ít dữ liệu học.

**Fix bắt buộc:**
- **Không** ghi ledger trong `self._lock`. Ghi vào một **queue riêng** + một thread riêng
  drain queue đó (hoặc: ghi vào SQLite ở chế độ `WAL` + `synchronous=NORMAL`, buffer trong
  bộ nhớ rồi flush theo batch).
- Tốt hơn: dùng **một writer thread duy nhất** cho cả `decisions.csv`, `profiles.jsonl`,
  SQLite → loại bỏ hoàn toàn tranh ghi.
- Nhưng dù chọn cách nào: **phải đo** latency của critical section trước và sau, và so với
  `SUBMIT_QUOTA_HOUR_UTC7`.

---

## RT-06 — HIGH: `ProcessPoolExecutor(16)` + `profiles.jsonl` → race condition ghi file

§6.1 G0 đề xuất `Functions/heuristic/profile_writer.py` — ghi `profile` JSONL.

**Vấn đề:** profile được sinh trong **16 worker process**, mỗi process có `ExpressionBuilder`
riêng (`alpha_worker.py:29-31`, `init_worker`). Nếu mỗi worker tự mở file `profiles.jsonl`
để append:

- **Interleaved writes.** 16 process mở cùng một file ở chế độ append. Với append mode
  (`O_APPEND`), mỗi `write()` < `PIPE_BUF` thì **atomic** trên Linux — nhưng một dòng JSON
  profile có thể **vượt 4 KB** (profile chứa `data.fields` với metadata đầy đủ của mỗi
  field, `levels`, `tree`). Line > 4096 bytes **không atomic** → **corrupt JSONL**.
- SQLite trong 16 process → `database is locked` (trừ khi dùng WAL + busy_timeout).

**Fix bắt buộc:**
- `profiles.jsonl` **phải được ghi bởi process cha** (parent), vì parent đã nhận profile qua
  `future.result()` (`main.py:597`). Không cho worker ghi file.
- Parent ghi trong vòng lặp `as_completed` → **tự nhiên tuần tự**, không cần lock.
- Nếu phải cho worker ghi: dùng **file riêng per worker** (`profiles.<pid>.jsonl`) rồi
  merge ở parent.

**Chi phí thực tế của `profiles.jsonl`:** mỗi profile có `data.fields` với metadata đầy đủ
(`_field_metadata`, `expression_builder.py:986-1005`) — `categoryid`, `dataset`,
`dataset_valueScore`, description… Với 90 alpha/run và metadata có thể vài KB, file JSONL
sẽ vài trăm KB/run. Mỗi run lại tăng dần. Nếu không cơ chế prune/rotate → file phình vô hạn.
Cần nêu rõ chính sách retention.

---

## RT-07 — HIGH: Thompson Sampling với `MIN_OBS = 12` là bẫy biến phân khi N=45

**Claim (§4.4):** `MIN_OBS = 12` — key chưa đủ 12 quan sát thì không được ưu tiên hơn key
chưa quan sát.

**Số liệu thật:** `ALPHA_COUNT = 45` mỗi entry của `FIELD_COUNTS`, 2 entry → **90 alpha/run**.

**Vấn đề 1 — MIN_OBS không bao giờ được đạt trong một run.**
§4.8 tự nói: *"Với 11 mode và `ALPHA_COUNT = 45`, G1 là chiều duy nhất có đủ dữ liệu để vượt
ngưỡng `MIN_OBS = 12` trong một run"*. Điều này **chỉ đúng nếu 45 alpha phân bổ đều cho 11
mode** → ~4 quan sát/mode, **không phải 12**. 90 alpha / 11 mode = ~8. **Vẫn < 12.**

Tính đúng hơn: với 11 mode và 90 alpha, **không mode nào** đạt 12 quan sát trong một run
(mong đợi 90/11 = 8.2; P(mode đạt ≥12) rất nhỏ). Nên `MIN_OBS = 12` khiến **toàn bộ** D9 ở
trạng thái "chưa đủ quan sát" **mọi run**. Heuristic **không bao giờ kích hoạt**. Đây là
một hệ thống heuristic **chết ngay từ đầu** — tệ hơn cả việc không có heuristic, vì nó tạo
cảm giác "đang học" (ledger đầy) trong khi hành vi **không đổi một chút**.

**Vấn đề 2 — MIN_OBS chưa giải quyết bẫy biến phân mà nó tuyên bố giải quyết.**
§4.4 nói: *"Nếu 3 quan sát đầu tiên rơi vào một key và ta bắt đầu ưu tiên nó, ta khóa mình
vào một quyết định dựa trên 3 mẫu"*. Nhưng luật `MIN_OBS = 12` **không ngăn được** điều đó:
- TS vẫn **sample** từ Beta cho mọi key, kể cả key mới.
- Với key mới (`α=β=1`), `Beta(2,2)` có mean 0.5 — **cao hơn** mean của key đã thất bại 12 lần
  (`Beta(1,13)` mean ≈ 0.071).
- Nên TS **luôn** ưu tiên key mới ở giai đoạn đầu → hệ thống explore tới khi **mọi** key có
  ≥12 quan sát → rồi **mới** exploit. Với 11 mode × 12 = 132 quan sát, cần ~2 run.
- Nhưng nếu `MIN_RUN_FOR_LEARNING = 150` (§4.4) chặn việc học cho tới khi có 150 alpha
  tích luỹ → cần **2 run** (90/run) để đạt 150. Và sau đó mỗi key mới lại cần 12 quan sát
  nữa.

**Vấn đề 3 — `MIN_RUN_FOR_LEARNING = 150` là ngưỡng tĩnh không có gốc.**
Tài liệu không đưa ra căn cứ định lượng cho 150 (và cho 12). Đây là **magic number** — vi
phạm chính nguyên tắc mà tài liệu §5.4 nêu về việc không dùng magic number, và vi phạm
Rule 09 (mọi magic constant phải có nguồn hoặc phải được ghi rõ).

**Đề xuất sửa (giữ tinh thần, sửa con số):**
- `MIN_OBS` nên là **số quan sát tối thiểu để *không* coi là nhiễu**, và nó phải **tương đối**
  với số arm: `MIN_OBS ≈ 2 × S` với `S = số arm`, hoặc dùng **Beta posterior sau N quan sát**
  với **shrinkage về prior** thay vì hard cut.
- Hoặc (đơn giản hơn, ít rủi ro hơn): dùng **UCB với prior**, không TS thuần, vì UCB có
  bonus exploration **deterministic** → không bị mẫu nhỏ bóp méo.
- Hoặc (đơn giản nhất, ít thay đổi nhất): giữ `NEUTRALIZATION_WEIGHTS` làm prior và dùng
  **posterior mean có shrinkage**: `p = (α + w·p_prior) / (α + β + w)`.

**Nhưng trên hết: `MIN_OBS` và `MIN_RUN_FOR_LEARNING` phải được đo, không được chọn.** Đề xuất
đo: sau khi có ledger 3–5 run, **thống kê phân phối pass rate theo key** và kiểm tra có
thực sự khác nhau không (Fisher exact / logistic regression). Nếu pass rate giữa các mode
**không khác nhau có ý nghĩa**, thì TS không có gì để học và toàn bộ Phần 4 vô nghĩa.
**Đây là phép thử quyết định mà tài liệu thiếu.**

---

## RT-08 — HIGH: `key` thiếu `field` và `op` → thuộc tính của alpha bị gán sai vào key

**Claim (§4.1):**
```
key = (region, delay, universe, field_family, neutralization, decay_band, truncation_band, op_family)
```

**Vấn đề 1 — `op_family` không tồn tại trong code.** §4.5 D8 ghi "TS trên `(scope, op_family)`"
và trỏ tới `expression_builder.py:100-118`. Nhưng §1.3 tự nói: *"**Không có khái niệm "family
của một alpha" sau khi nó được sinh.** `profile` ghi `levels`, `counts`, `tree`, `settings`,
`data` — nhưng `counts` chỉ là tổng số operator theo level/category, **không phải** tần suất
theo *tên*."*

→ Vậy `op_family` là khái niệm **phải chế tác mới**. Tài liệu nói vậy ở §1.3 nhưng §4.1 dùng nó
như thể đã có. Đây là **khoảng trống thiết kế chưa đóng**, không phải chi tiết triển khai.

**Vấn đề 2 — `field_family` mơ hồ.** §4.1 nói `field_family` là "họ của nguồn dữ liệu". Nhưng
tài liệu lại trích `card_source_novelty` (`acquisition.py:379-397`) làm nguồn. Trong code hiện
tại, `profile["data"]["fields"]` có `categoryid` và `dataset`. `categoryid` là *theme* được
truyền vào (`catalog/data.py:335-336`), `dataset` là tên dataset. **Hai tầng khác nhau.** Hệ
thống sẽ học "family" nào? Nếu `categoryid` → số family nhỏ (~vài chục), khả thi. Nếu `dataset`
→ hàng trăm. Tài liệu **không chốt**, và lựa chọn này quyết định toàn bộ hiệu quả của D5.

**Vấn đề 3 — attribution 1 alpha → nhiều key.**
Một alpha có **2–3 field** (`FIELD_COUNTS = (2,3)`) và **nhiều operator**. Nhưng `decisions.csv`
theo thiết kế có **nhiều dòng/alpha** (mỗi quyết định 1 dòng). Vậy:
- Alpha với 3 field khác `categoryid` → **3 giá trị `field_family`** → thuộc tính của alpha
  được credit cho **3 key khác nhau**. Mỗi key nhận **1/3** tín hiệu.
- Kết quả: **mọi key bị pha loãng** → TS học trên tín hiệu bị pha loãng → học chậm hơn nữa,
  trong khi N vẫn là 45/run.

Đây chính là lỗi mà `acquisition.py:387-393` (mà tài liệu tự trích) đã cảnh báo: *"chỉ xét
một primary field role (`break` sau role đầu tiên) — chỉ xét một để không over-attribute"*.
**Tài liệu trích nguồn nhưng không áp dụng.**

**Fix:** phải chốt rõ: attribution là **primary field duy nhất** (field đầu tiên), và `op_family`
là **một** family (mode của operator trên lá, không phải tất cả). Nếu không, D5/D8 sẽ học
trên dữ liệu pha loãng và sẽ **luôn** dưới `MIN_OBS`.

---

## RT-09 — HIGH: `passed` không xác định được — outcome taxonomy của dispatcher không map được

**Claim (§4.7 schema):** `passed INTEGER -- 1 = vượt ngưỡng submit, 0 = không, NULL = chưa biết`.

**Vấn đề:** "vượt ngưỡng submit" là gì? Tài liệu §4.7 nói transient phải `passed = NULL`.
   Nhưng nhánh outcome của dispatcher có **9 outcome string** (`constants.py:568-578` là
`OUTCOME_POOL`, `constants.py:583-593` là `OUTCOME_REASON`), và tài liệu §1.3 tự nói dispatcher
có "8 nhánh quyết định" — con số này sai. Xem thực tế:

| Outcome (`constants.py:568-593`) | Nghĩa | `passed` nên là | Có transient? |
|---|---|---|---|
| `sharpe_negative` | sai dấu | 0 | không |
| `sharpe_below_threshold` | dưới ngưỡng 1.0 | 0 | không |
| `check_failed` | sharpe OK, **check FAIL** | **0 hay NULL?** | không |
| `simulation_error` | lỗi platform | NULL | có |
| `simulation_cancelled` | bị huỷ | NULL | có |
| `measurement_error` | metrics hỏng | NULL | có |
| `theme_potential` | mode theme, sharpe > 1.0, pass check | 1 | không |
| `high_potential` | mode regular, sharpe > ngưỡng pool, pass check | 1 | không |
| `low_potential` | mode regular, 1.0 < sharpe ≤ ngưỡng pool, pass check | **1 hay NULL?** | không |

> **Lưu ý:** `potential_submit` / `submitable` / `passcheck_unsubmitable` / `success_submit` là
> **tên file CSV của một thời đại đã qua**, **không** phải outcome string, và **không còn tồn tại
> trong code**. 5 file CSV hiện tại là `theme_potential.csv` / `high_potential.csv` /
> `low_potential.csv` / `check_failed.csv` / `failed.csv` (`constants.py:607-617`). Bảng này đã
> được sửa lại theo `constants.py:568-593` — bản cũ của bản red-team nhầm hai namespace này,
> và còn nhầm cả **thời đại**: các outcome `submitted` / `no_quota` / `submit_throttled` /
> `submit_error` / `submit_indeterminate` / `policy_drift` thuộc về đường **auto-submit** đã bị
> gỡ khỏi dự án (xem `Diary/conversation-log.md` 2026-11-22: "Xoá code chết sau khi bỏ
> auto-submit"). Dự án **không tự submit** nữa — operator tự submit trên web.

**Ba điểm tài liệu chưa xử lý:**

1. **`check_failed`** (check FAIL) — alpha có sharpe > 1.0 nhưng **check fail**. Đây là
   `passed = 0`? Hay `NULL`? Tài liệu §4.6 lại đề xuất dùng chính nhánh này để sinh biến thể
   ("Pass metrics, fail check → đổi truncation xuống bậc dưới"). Nếu `passed = 0`, thì key đó
   bị phạt vì **check fail**, dù chiến lược là đúng. Nếu `passed = NULL`, thì mất thông tin.
   → Cần **tách**: `passed` (qua metrics) vs `check_passed` (qua platform check). Tài liệu
   §4.7 **chỉ có 1 cột** — thiếu.

2. **`check_failed`** — bị platform check chặn, **không phải lỗi hệ thống tạm thời**
   mà cũng không phải alpha sai (nhánh này sinh ra khi sharpe đạt nhưng check FAIL). Nếu coi là
   transient (`NULL`) thì key đó **không bao giờ được phạt** dù nó thực sự kém. Nếu coi là `0`
   thì hệ thống học sai vì lỗi nằm ở tiêu chí platform, không ở expression. → Đây là cái bẫy mà
   `history_repo.py:60-73` (chính nguồn tài liệu trích) đã giải quyết bằng **9 lớp `OUTCOME_*`**.
   Tài liệu chỉ có 1 cột `outcome` + 1 cột `passed` — **không đủ**.
   *(Bản cũ của mục này nói về `passcheck_unsubmitable` — một outcome của đường auto-submit đã
   bị gỡ khỏi dự án. Sau khi bỏ auto-submit, nhánh tương đương là `check_failed`.)*

3. **`simulation_cancelled`** — chiếm 1 slot rồi bị huỷ, **không tạo ra alpha**. Nhưng nó
   **đã tiêu 1 quota mô phỏng**. Nếu ledger đếm nó là 1 quan sát (kể cả `NULL`), thì số quan
   sát trong ledger **không bằng** số mô phỏng đã trả tiền → `MIN_OBS` đếm sai.

**Fix:** giữ **nguyên văn** taxonomy outcome của dispatcher (không phát minh lại), và thêm
cột `passed` chỉ cho các outcome **có quyết định về chất lượng alpha**; tất cả outcome còn
lại → `NULL` **và không tính vào `α`/`β`**. Cần một cột riêng để phân biệt "chưa biết" với
"không thể biết" (cancel/timeout) — nếu không, `α`/`β` của key sẽ bị lệch.

---

## RT-10 — MEDIUM: `decisions.csv` append trong `results/` sẽ phá `main.py:255-305`

`main.py:255-305` đọc 5 CSV bằng **byte offset** để chỉ đếm phần run vừa ghi:

```255:262:main.py
        `offsets` is how many bytes each file held before the run wrote to
        it. The five files are appended, not truncated, so a file holds the
        alphas of every run ever made; the rows of THIS run are the bytes
        the run appended, and the summary counts those.
        """
```

Nếu `decisions.csv` được đặt cùng thư mục và có tên **không** nằm trong 5 file kia → an toàn.
Nhưng nếu ai đó đặt nhầm `decisions.csv` vào một trong 5 file kia → hỏng. Rủi ro thấp.

**Rủi ro thật hơn:** `OUTCOME_CSV_PATH` (`constants.py:336-344`) là **allow-list** các outcome
hợp lệ. `main.py:295` bỏ qua dòng có outcome không nằm trong allow-list. Nếu `decisions.csv`
dùng chung cột `outcome` với giá trị **không** nằm trong allow-list (ví dụ giá trị rỗng cho
quyết định chưa có kết quả), và file bị đọc nhầm → dòng bị skip âm thầm. Không nên dùng chung
namespace tên cột với 5 file kia.

---

## RT-11 — MEDIUM: `heuristic_ledger.sqlite` là "materialized view" nhưng thiếu cơ chế rebuild

§4.7 nói: *"`decisions.csv` là nguồn sự thật. `heuristic_ledger.sqlite` là **dẫn xuất** — xoá nó
đi thì rebuild được từ CSV."*

**Vấn đề:** không có mã rebuild nào được đề xuất. Và `decisions.csv` theo thiết kế có
**nhiều dòng/alpha** (mỗi quyết định 1 dòng) → rebuild phải **aggregate** (group by key,
count pass/fail). Nếu không có script rebuild, "xoá đi thì rebuild được" là **lời hứa không
kiểm chứng được** — và đây là đúng loại "silent fallback" mà project đã cẩn thận tránh ở
`dispatcher.py` (xem bình luận ở `dispatcher.py:641-648`: endpoint không truy cập được →
system error, không phải alpha sai).

**Fix:** `ledger.py` phải có `rebuild_from_csv(path)` chạy được, và phải cho ra **cùng kết quả**
với đường ghi trực tiếp (bit-exact về số đếm). Nếu không rebuild được → đó là bug. Tài liệu
tự nói vậy ở §4.7 — nhưng không đề xuất cách làm.

---

## RT-12 — MEDIUM: `alpha_id` trong `decisions.csv` — 60% dòng sẽ rỗng, và join ngược sẽ hỏng

Schema `decisions.csv`:
```
run_id, alpha_id, dimension, choice, key, field_family, op_family, sharpe, fitness, turnover, passed, outcome, at
```

**Vấn đề:** quyết định được ghi **lúc sinh expression** (trong worker/parent), còn `alpha_id`
chỉ tồn tại **sau khi platform trả về** (vài phút sau). Schema có `alpha_id` ở cùng dòng
→ nghĩa là **phải cập nhật dòng sau**. CSV append-only không sửa được → phải ghi lại dòng.

Mà `alpha_id` **không tồn tại** cho các alpha bị huỷ / lỗi simulation → `alpha_id` rỗng ở
một phần lớn dòng. Tài liệu §4.7 nói cột `alpha_id` cho phép con người "**join ngược** từ
quyết định về alpha" — nhưng với `alpha_id` rỗng, join **không hoàn chỉnh**.

**Fix:** tách hai sự kiện thành hai bảng/s hai loại dòng:
- `decisions.csv` — quyết định, ghi lúc sinh, có `run_id` + `alpha_ref` (một id nội bộ do
  parent sinh, **không** phải `alpha_id` của platform).
- `outcomes.csv` — kết quả, ghi lúc dispatcher xử lý, khớp qua `alpha_ref`.

Đây là sửa **ít triển khai hơn** so với đề xuất hiện tại (một file + một bảng SQLite thay vì
hai file + hai bảng), và nó khớp với chính nguyên tắc `history_repo.py:19-33` mà tài liệu trích:
*"mọi attempt được giữ thành **các attempt riêng biệt**"*.

---

## RT-13 — MEDIUM: `reverse` đã tốn 1 simulation/alpha — thêm biến thể làm quota tệ hơn

Điều này ít được nói trong tài liệu: **cơ chế `reverse` hiện tại đã tiêu quota**.

Mỗi alpha có `sharpe < -1.0` → sinh 1 payload `reverse` → **1 simulation thêm**. Với
`SUBMIT_QUOTA_HOUR_UTC7 = 15`, nếu 40% alpha sai dấu (sharpe < -1.0), 90 alpha → 36 reverse
→ **126 simulation/run** chứ không phải 90. Đó là **+40% tải platform** mà tài liệu §4.6
không đề cập (nó coi `reverse` là "đã có sẵn, rẻ").

Tệ hơn: `REVERSE_SHARPE_THRESHOLD = -1.0` nghĩa là chỉ alpha **rất** sai dấu mới reverse.
Nhưng §4.6 mở rộng sang nhánh "đúng hướng, dưới ngưỡng" (`-1.0 ≤ sharpe ≤ 1.0`) — đây là
**nhánh đông nhất** (gần như mọi alpha thất bại). Nếu mỗi alpha trong nhánh này sinh **2**
biến thể (tăng decay + đổi neutralization), tổng payload có thể lên **270/run**.

**Fix:** đặt **budget tổng** cho số payload mỗi run (không phải budget cho mỗi alpha), và
đo nó. Ví dụ: `MAX_PAYLOADS_PER_RUN = ALPHA_COUNT * 1.3`.

---

## RT-14 — MEDIUM: §5.3 "Đừng học trong run" bị §4.6 phá

§5.3 nêu rõ: *"Ledger đọc **giữa các run**, không phải trong cùng một run (trừ cơ chế reverse ở
§4.6). Lý do: một run có 45 alpha; 45 quan sát không đủ tách được hiệu ứng thật khỏi nhiễu."*

Nhưng §4.6 đề xuất sinh biến thể **trong run** cho **5 nhánh**, trong đó nhánh "đúng hướng,
dưới ngưỡng" là nhánh đông nhất. Với 90 alpha/run, đây là hàng chục quan sát trong run — đúng
thứ §5.3 cảnh báo.

Cơ chế `reverse` được miễn trừ vì lý do rất cụ thể và **đúng**: *"vì đó là **cùng một
expression đã đo**, không phải suy luận từ mẫu nhỏ"*. Đó là một **cặp đo đối chứng** (paired
comparison) trên cùng expression → phép kiểm định paired có lực lớn hơn nhiều.

Nhưng các biến thể §4.6 khác **không** có tính chất đó:
- "Tăng decay 1 bậc" → expression **khác** (settings khác) → không phải paired trên cùng
  expression.
- "Đổi neutralization" → cũng vậy.

Vậy tiền đề "miễn trừ" của §5.3 **không áp dụng** cho 4/5 nhánh. Tài liệu cần nói rõ điều này
thay vì để người đọc tự suy.

**Fix:** hoặc (a) giới hạn §4.6 về **đúng 1 nhánh** (sai dấu — đã có), hoặc (b) chấp nhận
rằng các nhánh còn lại là **exploration có kiểm soát** và phải được đo bằng G3 kill criterion
(có trong §4.9 — tốt), hoặc (c) sửa §5.3 để nói rõ phạm vi miễn trừ.

---

## RT-15 — MEDIUM: G1–G3 kill criterion đo trên dữ liệu không đủ để phát hiện tổn hại

§4.9 định nghĩa:
- G1: "tỷ lệ pass **không giảm** so với prior"
- G2: "pass rate **tăng** trên ≥ 2 nhóm"
- G3: "biến thể > pass rate của alpha gốc"

**Vấn đề về mẫu:** với `ALPHA_COUNT = 45`/entry và `pass` là sự kiện hiếm (sharpe > 1.0),
base rate có thể là **2–5%**. Ở base rate 3% và n=45 (hoặc 90), để phát hiện "tăng" cần
mẫu rất lớn. Tính nhanh: n=90, p=0.03 → kỳ vọng 2.7 pass. Để thấy "tăng lên 6%" cần ~5–6
pass — tức gần như **toàn bộ** budget pass của run dồn vào nhóm thử nghiệm. Nhiễu Poisson
chiếm ưu thế: ±2 pass là bình thường.

→ **G1/G2 với n=90/run gần như không có sức phân biệt.** Một "tăng" 1–2 pass là nhiễu, và
kill criterion "gỡ ra nếu giảm" sẽ **gỡ nhầm** một dimension đang tốt (vì nhiễu âm), hoặc
**giữ nhầm** một dimension đang hại (vì nhiễu dương).

**Fix:**
- G1/G2 phải **gộp nhiều run** (ledger tích luỹ → đây là lý do ledger phải sống qua ngày,
  xem RT-01). Đổi tiêu chí thành "trên **≥ N run** tích luỹ, pass rate của nhóm thử nghiệm
  **không thấp hơn** prior với confidence interval loại trừ".
- Dùng **Fisher exact test** hoặc **logistic regression** với scope làm covariate, thay vì so
  trung bình thô. Tài liệu §4.9 đã tự nhận "phải so trên cùng một scope" — nhưng phải
  **thực hiện** bằng thống kê, không bằng so sánh tỷ lệ thô.
- G3 (paired, cùng expression) là phép so sánh mạnh nhất → nên làm **G3 trước G1/G2**.

---

## RT-16 — MEDIUM: `choose()` trong worker process không thấy được ledger của parent

D7–D14 đề xuất thay draw bằng `ledger.choose(...)` tại các điểm trong `expression_builder.py`.
Nhưng `ExpressionBuilder` được khởi tạo **trong worker process**:

```31:33:Functions/generation/alpha_worker.py
    @classmethod
    def init_worker(cls, expressions, operators):
        """Prepare one worker process: the builder, the table and the model."""
        cls.state = cls(expressions, operators)
```

**Hệ quả:**
1. `ExpressionBuilder` không có field `ledger` → phải thêm → `init_worker` phải truyền ledger
   vào. Nhưng ledger là **object có connection SQLite** → **không picklable** → không thể
   truyền qua `initargs` (`main.py:566-568`).
2. Vậy mỗi worker phải **tự mở connection** riêng → 16 connection tới 1 file SQLite → phải
   bật WAL + `busy_timeout`, và mọi `choose()` sẽ là **read-only query** (tốt) — nhưng
   `record()` thì phải ghi từ parent (dispatcher), dẫn tới vấn đề **mapping key giữa worker và
   parent** (xem RT-17).
3. Hoặc: parent đọc ledger **trước** khi tạo pool, gửi xuống dạng **snapshot dict** (picklable).
   Đây là cách đúng, nhưng nghĩa là **bandit chỉ cập nhật giữa các run**, không trong run →
   mâu thuẫn với §4.6 (học trong run).

**Đây là mâu thuẫn kiến trúc quan trọng:** §4.3/§4.4 nói TS cập nhật liên tục; §4.6 nói học
trong run; nhưng kiến trúc process-pool **không cho phép** worker thấy ledger đang thay đổi
mà không tốn kém.

**Fix:** chốt rõ 1 trong 2 mô hình và ghi vào tài liệu:
- **(A) Inter-run only**: snapshot ledger → parent đọc 1 lần → truyền xuống worker (dict
  picklable) → TS chỉ học giữa các run. Khớp §5.3. Ghi rõ đây là giới hạn.
- **(B) In-run**: parent giữ ledger, worker **gửi quyết định lên parent** qua queue để lấy
  `choose()` → thêm round-trip IPC **trên đường nóng** (mỗi alpha × 15 quyết định) →
  ảnh hưởng throughput.

---

## RT-17 — HIGH: Ánh xạ quyết định → ledger record là chưa giải quyết (không có `alpha_ref`)

Nối RT-16 với RT-12. Khi worker sinh alpha và chọn `MARKET` neutralization, ai ghi
`record("neutralization", "MARKET", key, ...)` và **khi nào**?

- Nếu ghi lúc sinh → `metrics` chưa có (`sharpe`, `fitness` chưa biết) → `passed = NULL` →
  không thể update sau (CSV append-only) → ledger **chỉ có "đã thử"**, không có "đã pass".
  Vậy TS không bao giờ nhận reward → **vô dụng**.
- Nếu ghi lúc dispatcher → dispatcher không biết `neutralization` nào đã chọn, trừ khi đọc
  `item["payload"]["settings"]["neutralization"]` (khả thi, nhưng tài liệu không nói) — và
  **cũng** không biết `field_family`/`op_family` (đó là trong `profile["data"]`/`profile["levels"]`,
  mà dispatcher **không có**).

→ **Đây là lỗ hổng thiết kế trung tâm.** Không có cơ chế nào trong tài liệu nói **ai** ghi
`record()` **với payload nào** **ở thời điểm nào**.

**Fix bắt buộc (đề xuất cụ thể):**
- Thêm `alpha_ref` (id nội bộ, parent sinh) vào `item` khi enqueue (`main.py:529`).
- Thêm vào `item` một dict `decisions`: `{dimension: choice}` — **15 cặp**, do
  `ExpressionBuilder` thu thập trong lúc build và trả về trong `profile`.
  (`profile` đã là cấu trúc dict sẵn có — đổi schema `profile` là rẻ, khác với việc sửa
  5 CSV.)
- Dispatcher ghi `record()` **một lần khi có kết quả**, dùng `item["decisions"]` + metrics.
- `field_family`/`op_family` tính **một lần** trong builder (nơi đã có `profile["data"]` và
  `profile["levels"]`) và đưa vào `profile["decisions"]`.

Điều này giữ nguyên nguyên tắc "1 quyết định = 1 dòng" mà vẫn cho phép update reward.

---

## RT-18 — LOW: Lỗi trích dẫn line number trong tài liệu

Đã kiểm chứng từng cái bằng cách mở file:

| Claim của tài liệu | Thực tế | Ghi chú |
|---|---|---|
| `main.py:737` = `ALPHA_COUNT: 45` (§1.3, §4.5 D6) | `main.py:737` là `FIELD_COUNTS`; `ALPHA_COUNT` ở **`main.py:741`** | Sai |
| `main.py:729` = `REGION: ['GLB']` (§1.2 D1) | Đúng (`main.py:729`) | ✓ |
| `dispatcher.py:548` = `_process_alpha` (§1.1, §4.6) | Hàm tại `:546` tên **`_process_completed`** | Sai tên |
| `expression_builder.py:309-321` = `NEUTRALIZATION_WEIGHTS` | Đúng | ✓ |
| `expression_builder.py:235-239` = `DECAY_BY_FAMILY` | Đúng | ✓ |
| `expression_builder.py:257-261` = `TRUNCATION_BY_FAMILY` | Đúng | ✓ |
| `expression_builder.py:584-604` = `_draw_neutralization` | `:584` là `def`, `:596-604` là phần thân | ✓ |
| `expression_builder.py:563-582` = `_draw_decay` | Đúng | ✓ |
| `expression_builder.py:606-634` = `_draw_truncation` | Đúng | ✓ |
| `expression_builder.py:524-525` = coin flip field type | Đúng | ✓ |
| `catalog/data.py:384-390` = uniform draw | Đúng | ✓ |
| `expression_builder.py:790-838` = `_profile` | Đúng | ✓ |
| `dispatcher.py:610-619` = reverse branch | Đúng | ✓ |
| `constants.py:339` = `REVERSE_SHARPE_THRESHOLD` | `:339` đúng | ✓ |

**Tổng: 3 sai / 14 kiểm chứng.** Không nhiều, nhưng §1.2 là bảng "bản đồ chính xác các nơi
code hiện ra quyết định" — sai ở đó là đáng kể. `main.py:737` bị dùng cho **hai** claim khác
nhau (D6 và ALPHA_COUNT) trong khi chỉ một đúng.

---

## RT-19 — LOW: Khối §1.3 bị lặp trong tài liệu

`Reference-System-md/05_BRAINSTORM_MINING_IMPROVEMENTS.md:199-236` chứa **hai lần** cùng một
khối bảng "Nguồn (mỗi dòng 'không có' này đều có một đối chiếu ở repo tham khảo)" + bảng 6
dòng — lần đầu ở `:199-213`, lần hai ở `:221-235`. Cùng nội dung, khác biệt duy nhất là
`:212` có "Đây là toàn bộ khoảng cách." và `:219` không có.

Không gây sai logic, nhưng là dấu hiệu file bị edit chồng — nên rà lại toàn bộ file tìm
thêm khối lặp.

---

## RT-20 — LOW: `MIN_OBS` / `MIN_RUN_FOR_LEARNING` là magic number không có gốc

Đã nêu ở RT-07. Về mặt tài liệu: §4.4 nêu `MIN_OBS = 12` và `MIN_RUN_FOR_LEARNING = 150`
mà **không** đưa ra con số nào để suy ra chúng. Tài liệu dùng chúng như hằng số đã biết
("đề xuất 12", "đề xuất 150"). Theo Rule 09, mỗi magic constant phải là (a) hyperparameter có
document, hoặc (b) được gắn comment với nguồn/equation. Chưa có cái nào.

**Đề xuất:** đặt cả hai vào `config/scopes.yaml` hoặc `constants.py` **kèm comment nêu cách
suy ra**, và ghi vào `Diary/methodology.md` là **pre-registered** (giống cách `DECAY_BY_FAMILY`
được ghi ở `expression_builder.py:210-234` là "pre-registered" trên 60 splits).

---

## RT-21 — LOW: `decisions.csv` không có `run_id` ổn định giữa các run

Schema có `run_id`. Nhưng trong `main.py`, run có thể bị **resume/retry** (dispatcher có
`_process_completed` dùng chung cho "alpha vừa simulate" và "alpha recover sau re-login" —
`dispatcher.py:548-556`). `run_id` phải phân biệt **attempt** với **run**.

`history_repo.py:19-33` (chính nguồn tài liệu trích) nói rõ: *"các lần completed lặp lại
của cùng một identity được giữ thành **các attempt riêng biệt** (kèm timestamp)"*. Schema
hiện tại có `at` (timestamp) → đủ để phân biệt attempt. OK — nhưng nên nói rõ trong tài liệu
rằng `run_id` + `at` là cặp định danh attempt.

---

## RT-22 — MEDIUM: `profiles.jsonl` sẽ chứa dữ liệu mà `results/` cố tình giữ ngoài repo

`results/` bị **gitignore** (`constants.py:72`: *"Where the measurement of every alpha is
stored. `results/` is gitignored."*). Nếu `profiles.jsonl` đặt trong `results/` → cũng bị
gitignore → **người khác clone repo không có** → mất giá trị "con người đọc được" mà §4.7
nhấn mạnh.

Nếu đặt ở `STATE_DIR` (`.brain/`) → cần quyết định gitignore. Nếu muốn **commit** (vì nó là
tài sản nghiên cứu), phải nằm ở đường dẫn được track — có thể là `data/heuristic/` hoặc tương
tự. Tài liệu **chưa đề cập** vấn đề này, dù nó trực tiếp ảnh hưởng mục tiêu "con người phải
đọc được".

---

## RT-23 — LOW: `decay_band` / `trunc_band` không tồn tại và là hàm của `neutralization`

Nêu ở RT-02. Tóm tắt:
- `DECAY_BY_FAMILY` có **3** giá trị (`expression_builder.py:235-239`).
- `TRUNCATION_BY_FAMILY` có **3** giá trị (`:257-261`).
- `NEUTRALIZATION_FAMILY` map neutralization → family (`:195-207`).
- Vậy `decay_band` = `f(neutralization)`, `trunc_band` = `f(neutralization)`.

→ TS trên `decay_band` **không phải chiều độc lập**. Hoặc phải bỏ khỏi key, hoặc phải định
nghĩa lại theo giá trị decay thực (nhưng xem RT-02 — decay thực là ngẫu nhiên, không ổn định
để gom nhóm).

---

## RT-24 — LOW: `D15` (ngưỡng reverse) không phải là quyết định có thể học được

§4.5 D15: "TS trên `(scope, sign_bucket)`", thay `constants.py:339` (`REVERSE_SHARPE_THRESHOLD = -1.0`).

**Vấn đề:** ngưỡng reverse không phải là **lựa chọn** của hệ thống — nó là **hằng số quyết định
hành vi**, không phải tham số được draw từ phân phối. Không có "biến phân" để học. TS trên
một ngưỡng là vô nghĩa.

Hơn nữa, `REVERSE_SHARPE_THRESHOLD` là **safety guard**: nó quyết định alpha nào đáng bị
đảo dấu thử lại. Hạ/thả ngưỡng này theo lịch sử = thay đổi **policy**, không phải heuristic
chọn tham số. Cần bỏ khỏi D-list, hoặc nói rõ nó là **policy** và không học.

---

## RT-25 — MEDIUM: Ghi `decisions.csv` làm tăng write amplification lên nền tảng

Không phải lỗi của tài liệu, nhưng tài liệu không cân nhắc: `decisions.csv` có **15 dòng/alpha**
× 90 alpha = **1350 dòng/run**, và `profiles.jsonl` có 90 dòng với profile đầy đủ. Cộng vào
đó `save_results` đã ghi 5 CSV + 1 JSON/alpha. Tổng IO tăng đáng kể trên một filesystem
có thể là network mount (`BRAIN_RESULTS_DIR` cho phép trỏ ra ngoài repo).

→ Nên đo: **I/O time per alpha** trước và sau, và so với thời gian chờ platform
(`SUBMIT_QUOTA_HOUR_UTC7 = 15` ⇒ 4 phút/simulation). Nếu I/O tăng 1 s/alpha × 90 = 90 s —
vẫn nhỏ hơn 6 giờ. Nhưng **nếu** ghi dưới `self._lock` (RT-05) và SQLite fsync, con số này
nhân lên 15.

---

## Ma trận ưu tiên sửa

| # | Mức | Vấn đề | Sửa |
|---|---|---|---|
| RT-01 | BLOCKER | Ledger trong `results/` bị xoá mỗi ngày | Chuyển sang `const.STATE_DIR` (`.brain/heuristic/`) |
| RT-02 | BLOCKER | Không có seed ổn định | Thêm `profile["seed"]`; định nghĩa band theo family |
| RT-03 | BLOCKER | §4.6 không khả thi với kiến trúc hiện tại | Sinh biến thể ở builder (nơi có profile), không ở dispatcher |
| RT-05 | HIGH | Ghi ledger trong `self._lock` | Writer thread riêng / WAL + batch flush |
| RT-06 | HIGH | 16 process ghi `profiles.jsonl` | Parent ghi, không worker ghi |
| RT-07 | HIGH | `MIN_OBS=12` không đạt được → heuristic chết | Sửa ngưỡng hoặc dùng shrinkage/UCB; đo trước |
| RT-08 | HIGH | `op_family` chưa tồn tại; attribution pha loãng | Chốt định nghĩa; attribute primary field duy nhất |
| RT-09 | HIGH | `passed` không map được từ outcome | Tách `passed` / `check_passed`; giữ taxonomy dispatcher |
| RT-17 | HIGH | Không ai ghi `record()` với payload nào | `profile["decisions"]` + `item["decisions"]` |
| RT-16 | MEDIUM | Worker process không thấy ledger | Chốt mô hình inter-run snapshot |
| RT-12 | MEDIUM | `alpha_id` rỗng ở phần lớn dòng | Tách `decisions.csv` và `outcomes.csv` với `alpha_ref` |
| RT-04 | HIGH | Biến thể phá quota + starvation | Budget payload/run; giới hạn `queue_reverse`; 1 biến thể/alpha |
| RT-15 | MEDIUM | G1/G2 không có sức phân biệt ở n=90 | Gộp nhiều run; Fisher exact / logistic |
| RT-22 | MEDIUM | `profiles.jsonl` bị gitignore | Chốt đường dẫn được track |
| RT-13 | MEDIUM | `reverse` đã tốn quota, chưa tính | Budget tổng payload/run |
| RT-14 | MEDIUM | §5.3 bị §4.6 phá | Nói rõ phạm vi miễn trừ |
| RT-11 | MEDIUM | "rebuild được" không có mã | `rebuild_from_csv()` + test tương đương |
| RT-25 | MEDIUM | Write amplification chưa đo | Đo I/O per alpha |
| RT-18 | LOW | 3 sai line number | Sửa §1.2, §1.3, §4.5 |
| RT-19 | LOW | Khối §1.3 lặp | Xoá bản lặp |
| RT-20 | LOW | Magic number 12 / 150 | Đưa vào config + nêu cách suy ra |
| RT-21 | LOW | `run_id` chưa phân biệt attempt | Nói rõ `run_id` + `at` |
| RT-23 | LOW | `decay_band` trùng D9 | Bỏ khỏi key hoặc định nghĩa lại |
| RT-24 | LOW | D15 không học được | Bỏ khỏi D-list, xếp là policy |

---

## Kết luận

Tài liệu **đúng về hướng** và **đúng về nguyên tắc**:
- Prior là trạng thái mặc định, heuristic chỉ thay thế khi đủ bằng chứng — đúng.
- Đừng thêm GP/PPO/MCTS — đúng, với lý do kinh tế hợp lý (quota 4 submit/ngày).
- Đừng dùng LLM để quyết định cấu trúc — đúng.
- Hai tầng lưu trữ (người đọc / máy đọc) — đúng, và là sửa đúng cho điểm người dùng đã nêu.
- Kill criterion theo giai đoạn — đúng về ý, thiếu về thống kê (RT-15).

**Ba lỗi chí mạng** là những chỗ tài liệu **tự mâu thuẫn với chính nó**:
1. §4.1 nói ledger "nằm ngoài `results/`", §4.7 đặt nó **trong** `results/` — mà `results/` bị
   chia theo ngày (`constants.py:85-99`).
2. §4.10 nói "operator_count chính xác: sai = simulation fail", §4.6 đề xuất một đường sinh
   expression **không** qua bộ kiểm tra đó.
3. §5.3 nói "đừng học trong run", §4.6 đề xuất học trong-run ở nhánh đông nhất, với tiền đề
   miễn trừ (paired trên cùng expression) **không áp dụng** cho 4/5 nhánh.

**Thứ tự đúng để triển khai:**

1. **G0'** — `profile["seed"]` + `profile["decisions"]` + `alpha_ref`. Không có bước này, **không
   có gì để học** và không có gì để join. Đây là điều kiện tiên quyết tuyệt đối.
2. **G0''** — ledger ở `STATE_DIR`, `decisions.csv` + `outcomes.csv` tách riêng, writer thread
   riêng, **không** ghi dưới `self._lock`.
3. **Đo** — chạy 3–5 run ở chế độ PRIOR (không TS), thu ledger. Kiểm tra: pass rate có khác
   nhau giữa các `neutralization` / `field_family` không (Fisher exact). **Nếu không khác →
   toàn bộ Phần 4 vô nghĩa, dừng lại.**
4. **G1** — TS trên **một** chiều (neutralization), với ngưỡng **đã đo** chứ không phải 12.
5. Chỉ khi đó mới cân nhắc §4.6 — và **luôn** với budget payload/run + giới hạn
   `queue_reverse`.

**Kết luận cuối:** tài liệu nên được coi là **bản thiết kế ý tưởng**, chưa phải bản thiết kế
triển khai. 5 BLOCKER ở trên là các lỗi **cấu trúc**, không phải lỗi chi tiết — sửa được
trong tài liệu trước khi viết một dòng code nào.
