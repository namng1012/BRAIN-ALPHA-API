# Gate ứng viên: quyết định một alpha có vào file ứng viên không

**Trạng thái: đã triển khai và đã kiểm chứng (2026-11-28).** Tài liệu này là nguồn duy nhất cho **gate** của dự án — tức nhánh quyết định trong `Functions/submit/dispatcher.py::_process_completed` mà một alpha đo xong phải đi qua. Nó không mô tả API của platform (đó là `../../platform/ace-simulation.md`) và không mô tả tính năng notify (`../../system/notify.md`).

## 1. Nguyên tắc: một alpha "đạt" là đạt đủ 3 phép, theo đúng thứ tự

**Trước ba phép: hình dạng của sổ.** Mọi mode — `theme` included — đòi `is.longCount >= COUNT_FLOOR` **và** `is.shortCount >= COUNT_FLOOR` (`COUNT_FLOOR = 250`). Một phía không đạt, hoặc count là `None` (platform không đo), ⇒ `count_below_floor` và alpha ra nhánh fail. Cổng này đứng **trước** phép sharpe cố ý: alpha một phía với sharpe 9.0 không phải "alpha sát ngưỡng", nó là alpha không giao dịch được như đã dựng. Xem `Functions/constants.py::book_counts_pass`.

Ba phép của route Regular, theo BRAIN Consultant mục 1:

| # | Phép | Ngưỡng | Nguồn ngưỡng |
|---|---|---|---|
| 1 | `abs(sharpe)` — **CHN: `sharpe` có dấu** | `LOW_SHARPE.limit` — 2.69 (D0) / 1.58 (D1), CHN 3.49 / 2.07 | `is.checks[]` của payload |
| 2 | `abs(fitness)` — **CHN: `fitness` có dấu** | `LOW_FITNESS.limit` — 1.5 (D0) / 1.0 (D1) | `is.checks[]` của payload |
| 3 | `turnover` | `LOW_TURNOVER.limit` < turnover < `HIGH_TURNOVER.limit` — 0.01 < t < 0.7 (IND: 0.4) | `is.checks[]` của payload |

**Ngoại lệ CHN.** Ở mọi region khác, phép so là trên **độ lớn**: một sharpe −2.5 là tín hiệu mạnh y như +2.5 ở thị trường mà cược được cả hai chiều. **CHN thì không**: short selling ở A-share bị hạn chế và bất đối xứng (T+1, giới hạn giá, chi phí vay), nên đảo ngược một alpha thua vẫn là thua — platform cũng so **sharpe có dấu** trong `LOW_SHARPE` của alpha CHN. Vì vậy ở CHN, alpha đang thua **không** là ứng viên. Quy tắc nằm ở `const.clears_threshold` (`SIGNED_REWARD_REGIONS`), và luật reward của cơ chế evolve dùng **cùng quy tắc** (`evolve/scoring.py:reward_of`).

Ngưỡng **đọc từ payload của chính alpha đó**, không hard-code: `limit` phụ thuộc region và delay, và riêng cap turnover của IND (0.4) khác cap chuẩn. Bảng trong `Functions/constants.py` (`FITNESS_LIMITS_BY_DELAY`, `LOW_TURNOVER_LIMIT`, `HIGH_TURNOVER_LIMIT`, `HIGH_TURNOVER_LIMIT_BY_REGION`) chỉ là **fallback** cho payload không mang check nào.

**Biên của phép 1 là inclusive** (`abs(sharpe) >= ngưỡng`; ở CHN: `sharpe >= ngưỡng`). Biên của phép 2 là **strict** (`abs(fitness) > limit`; ở CHN: `fitness > limit`). Biên của phép 3 là **strict** (`low < turnover < high`), vì đó là cách platform viết: `LOW_TURNOVER` fail khi turnover ≤ limit, `HIGH_TURNOVER` fail khi turnover ≥ limit.

**Phép 2 và 3 chỉ áp cho mode `regular`, `theme-regular` và `spa-regular`.** Mode `theme` là **theme power pool**, không phải danh sách submit: nó miễn fitness và miễn dải turnover (consultant mục 3.3 — "Fitness; IS Ladder … được miễn"). Mode `theme` chỉ hỏi sharpe ≥ 1.0 **và** hình dạng Power Pool. `spa-regular` chấm y hệt `regular` (cùng ba phép, cùng `PLATFORM_THRESHOLD_MODES`), chỉ khác nguồn alpha là hai hàng của `SPAlphas/` (xem `../../system/spa-regular.md`).

## 2. Thứ tự là một phần của quyết định

```
metrics lỗi (NaN / turnover null)      → measurement_error      (nhánh fail)
longCount/shortCount < COUNT_FLOOR     → count_below_floor      (nhánh fail)
mode platform + fitness is None        → fitness_unmeasured     (nhánh fail)
abs(sharpe) < ngưỡng của mode          → sharpe_below_threshold (nhánh fail)
mode platform + abs(fitness) <= limit   → fitness_below_threshold(nhánh fail)
mode platform + turnover ngoài dải     → turnover_out_of_band   (nhánh fail)
mode theme + thiếu hình dạng PP        → pp_shape_violation     (nhánh fail)
còn lại                                → potential              (nhánh ứng viên)
```

`mode platform` = `theme-regular`, `regular`, `spa-regular` (`const.PLATFORM_THRESHOLD_MODES`). Nhánh potential tách theo mode và delay, nên `spa-regular` rơi vào `spa_regular_potential_D0/D1` — cùng một phép chấm, khác file.

(Ở CHN, ba phép đầu so giá trị **có dấu** — xem §1.)

**Guard `fitness is None` đứng TRƯỚC phép sharpe, cố ý.** Alpha mà platform tạo ra nhưng không đo được có toàn bộ metric bằng 0 (`pnl=0`, `bookSize=0`, `longCount=0`) và `LOW_FITNESS.result = ERROR`. Nếu guard đứng sau, alpha đó rơi vào `sharpe_below_threshold` — tức bị gọi là "alpha tệ", trong khi sự thật là **chưa ai đo nó**. Đây là lỗ hổng đo của hệ thống, không phải phán quyết về alpha. (`abs(None)` cũng ném `TypeError` trong Python 3, nên nếu không có guard thì code crash chứ không phải cho kết quả sai.)

Đo trên archive 704 alpha (2026-11-28): 5 alpha của các route theo platform có hình dạng này. Không có alpha nào trong chúng có sharpe ≥ ngưỡng của mode ⇒ guard không đổi kết quả đo được hôm nay, nhưng nó giữ phân loại đúng khi platform đo được một alpha có sharpe cao.

## 3. Dấu của sharpe và của fitness: dự án so ĐỘ LỚN, platform so CÓ DẮU

Cả hai phép dùng `abs()`. Lý do: quy ước của dự án là **"tín hiệu mạnh bao nhiêu"**, không phải **"cược hướng nào"**; dấu được giữ nguyên trong CSV để người đọc tự nhìn.

Hệ quả **đã biết và được chấp nhận**: dự án có thể đưa vào file ứng viên một alpha mà platform đánh FAIL, vì platform so `fitness` có dấu (`LOW_FITNESS` fail khi `fitness <= limit`). Vì vậy **cột `reason` của dòng ứng viên bắt buộc ghi** hai thứ:

1. kết quả của các check mà dự án **không** gate (`CONCENTRATED_WEIGHT`, `LOW_SUB_UNIVERSE_SHARPE`, `IS_LADDER_SHARPE` / `LOW_2Y_SHARPE`) — lấy từ `is.checks[]`, **0 request thêm**;
2. một dòng cảnh báo riêng khi `LOW_FITNESS.result == "FAIL"` (platform so có dấu, dự án so `abs`), để người đọc thấy ngay từ CSV rằng alpha này sẽ hiện đỏ trên web.

`IS_LADDER_SHARPE` và `LOW_2Y_SHARPE` là **hai tên của cùng một check**: payload mang tùy region và delay (đo: 382 alpha mang `IS_LADDER_SHARPE`, 322 mang `LOW_2Y_SHARPE`, không alpha nào mang cả hai).

## 4. Cách kiểm chứng

### 4.1 Offline

`tests/test_platform_gate.py` (18 test) — mỗi nhánh của gate, thứ tự các nhánh, miễn trừ của mode `theme`, nội dung `reason`, và việc dòng rơi vào đúng nhánh file. Chạy: `uv run pytest tests/test_platform_gate.py`.

### 4.2 Online — replay trên alpha đã có sẵn trên platform

```bash
uv run scripts/online_gate_check.py
```

Script này **đọc**, không simulate và không submit: nó gọi `GET /alphas/{id}` cho các alpha đã tồn tại trên tài khoản, đưa measurement đó vào **đúng code quyết định của run** (`SubmitDispatcher._process_completed`), rồi so outcome và nhánh file với kỳ vọng viết tay theo luật của route Regular.

**Vì sao phải có script này.** Alpha ngẫu nhiên gần như không bao giờ đạt ngưỡng của route Regular: trên archive của dự án, **1 alpha trong 38** của mode `regular` và **0 trong 227** của mode `theme-regular` đạt đủ ba phép. Chờ một alpha ngẫu nhiên là xổ số, không phải test. Bộ test offline chỉ chứng minh code rẽ đúng nhánh với một payload do fake platform bịa ra; nó **không** chứng minh các `limit` mà code đọc là đúng `limit` mà platform áp — cái đó chỉ platform biết.

**Kết quả đo (2026-11-28, 20/20 pass):**

| alpha | region / delay | sharpe | fitness | turnover | mode `regular` | mode `theme` |
|---|---|---:|---:|---:|---|---|
| `akRr791v` | CHN D1 | −2.39 | −2.46 | 0.146 | `potential` | `potential` |
| `akRrK2R5` | GLB D1 | 1.58 | 0.41 | 0.406 | `fitness_below_threshold` | `potential` |
| `rK0YxO3d` | USA D0 | −11.18 | −2.49 | 1.000 | `turnover_out_of_band` | `potential` |
| `MPgOKJAn` | USA D1 | −1.67 | −1.04 | 0.017 | `potential` | `potential` |
| `3qGrOGVO` | DEU D1 | −5.56 | −6.39 | 0.500 | `potential` | `potential` |
| `mLannWLX` | GLB D1 | 1.82 | 0.54 | 0.470 | `fitness_below_threshold` | `potential` |
| `88G9NGka` | USA D1 | 41.81 | 59.07 | 1.000 | `turnover_out_of_band` | `potential` |
| `gJrOaM7M` | USA D1 | 1.67 | 1.04 | 0.017 | `potential` | `potential` |
| `2r5xoKQw` | GLB D1 | 1.70 | 0.87 | 0.241 | `fitness_below_threshold` | `potential` |
| `VkNLLNrY` | GLB D1 | −1.70 | −0.87 | 0.241 | `fitness_below_threshold` | `potential` |

Bảng này cho thấy đủ ba loại kết luận khác nhau, và cho thấy mode `theme` **không** bị gate mới đụng tới (`rK0YxO3d` và `88G9NGka` có turnover 100 % mà vẫn là ứng viên của `theme`, đúng luật miễn của power pool).

Ba ca đáng chú ý:

- **`gJrOaM7M`** là ứng viên mà **platform cũng PASS cả ba check** (`LOW_SHARPE` PASS, `LOW_FITNESS` PASS, `HIGH_TURNOVER` PASS). Mọi ứng viên khác trong bảng có fitness âm nên platform đọc là FAIL. Đây là ca duy nhất chứng minh file ứng viên của dự án và phán quyết của platform **trùng nhau**.
- **`2r5xoKQw`** có `LOW_FITNESS` = **WARNING**, không phải FAIL: value 0.87 thiếu limit 1.0 nhưng platform không kết luận là thất bại. Vì vậy cột `reason` của dự án **không được** nói "platform FAIL" — dòng đó chỉ nói `|Fitness| = 0.8700 không vượt ngưỡng của platform (LOW_FITNESS = 1.0)`, tức nêu con số ngưỡng mà không đòi platform phán quyết là thất bại.
- **`VkNLLNrY`** là bản mirror dấu âm của `2r5xoKQw` (cùng độ lớn, cùng turnover): nó chứng minh dấu **không** ảnh hưởng gì tới quyết định của dự án — hai alpha nhận cùng outcome vì cùng lý do.

`akRr791v` là ca còn lại đáng chú ý: `LOW_FITNESS` của platform trên web là FAIL (fitness âm), nhưng dự án coi là ứng viên ⇒ cột `reason` của dòng đó phải có dòng cảnh báo.

## 5. Funnel đo trên archive (2026-11-28, 704 alpha)

| mode | `sharpe_below_threshold` | `fitness_unmeasured` | `fitness_below_threshold` | `turnover_out_of_band` | `potential` |
|---|---:|---:|---:|---:|---:|
| `regular` | 33 | 3 | 1 | 0 | **1** (`akRr791v`) |
| `theme-regular` | 225 | 2 | 0 | 0 | 0 |
| `theme` | — | — | — | — | **14** (không đổi so với trước gate) |

**Cột `outcome=potential` nghĩa là "đạt 3 phép của dự án", KHÔNG phải "Regular-valid" của platform.** Khi viết báo cáo phải nói rõ điều đó.

## 6. Điều KHÔNG được gate

Ba check miễn phí ở §3 không vào gate: dự án không tự quyết được weight test, sub-universe test và IS ladder — đó là phán quyết của platform. Dự án chỉ **ghi lại** chúng cho người đọc.

Self-correlation, production correlation, bias test, robust-universe retention và các check riêng của region (consultant mục 4, 5) cũng không vào gate: chúng cần endpoint `/check` và trạng thái submit mà dự án không có (dự án **không** submit — xem `../../platform/ace-simulation.md` §10.7).
