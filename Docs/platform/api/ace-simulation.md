# Multi-Simulation và Single-Simulation (BRAIN API)

**Trạng thái: đọc hiểu code tham khảo + đo trên platform (2026-11-26).** Tài liệu này ghi lại cơ chế gọi simulation của platform, đọc từ `Docs/ACE_API__Gold_/ace_lib.py` và `Docs/ACE_API__Gold_/how_to_use.py` §3, rồi **kiểm chứng bằng số đo thật**. Theo rule 16, `Docs/ACE_API__Gold_/` là **code tham khảo read-only** — không sửa, chỉ đọc và viết lại từ đặc tả.

Phần **đo thật** nằm ở `../research/results/multi-simulation-measurements.md` — đó là nơi có con số, ngày đo và điều kiện. Tài liệu này giữ **cơ chế**.

## 0. Quy ước của dự án: multi là mặc định cho mọi mode; single là lối thoát

Đường đi **không** chọn theo `MODE` nữa mà theo knob `SIM_MODE` (mặc định `multi`), độc lập với mode:

| `SIM_MODE` | Đường đi | Body của `POST /simulations` |
|---|---|---|
| `multi` (mặc định, mọi mode) | **multi-simulation** | một `list` các `dict` (2–10 payload; thực tế theo batch size của mode/region) |
| `single` | **single simulation** | một `dict`, `"type": "REGULAR"` |

Khác biệt cơ chế:

| | Multi | Single |
| --- | --- | --- |
| Body | `list` các `dict` | một `dict` |
| Response progress có | field `children` | field `alpha` |
| Số alpha | 2–10 | 1 |
| Một alpha lỗi | cả batch `ERROR`, các child khác `CANCELLED` — **nhưng** các child sống sót vẫn được đo | chỉ alpha đó |
| Đường đi dữ liệu | hai nhánh, dễ lẫn | một nhánh |

Ba điều kiện của đường multi:

1. **Cùng `region` và cùng `delay`** trong một batch — đây là điều kiện của platform, và dispatcher của dự án **tự phân nhóm** theo cặp `(region, delay)`.
2. **Batch có 2–10 alpha.** Một nhóm không đủ 2 alpha rơi về single.
3. **Một batch chiếm đúng 1 slot của platform**, dù nó mang 10 alpha.

Cơ chế của dự án (gom nhóm, trần concurrency, xử lý child lỗi, căn A theo batch) nằm ở [`../system/submit-pipeline.md`](../../system/submit/submit-pipeline.md) §7.

> **Đo ngày 2026-11-26 xác nhận dòng "một alpha lỗi → cả batch hỏng"**: một multi(4) với 3 expression tốt + 1 expression sai cú pháp ⇒ `status=ERROR`, 1 child `ERROR`, 3 child `CANCELLED`. Xem `../research/results/multi-simulation-measurements.md` §4.4. Đường multi của dự án **chấp nhận** chuyện này: các child `CANCELLED` vẫn được poll và mỗi alpha nhận dòng riêng — child chết **không** được POST lại, vì một POST mới sẽ tạo ra alpha ngoài batch và ngoài khoá `(region, delay)` của nó.
>
> Đo cũng cho thấy multi **có** tăng tốc thật (70 alpha trong 337 s với 7 multi(10), so với 3 alpha trong 177 s với 3 single) — nên dự án dùng multi làm đường mặc định cho mọi mode. Phần "multi chỉ dùng được khi run có đủ alpha trong **cùng một (region, delay)**" vẫn đúng: dispatcher phân nhóm theo cặp đó, và một nhóm không đủ 2 alpha thì rơi về single. Xem `../research/results/multi-simulation-measurements.md` §2 và §7.


## 1. Cùng một endpoint, hai hình dạng body

Cả single và multi đều `POST /simulations`. Khác biệt nằm ở **hình dạng của body**:

| | Body | Response progress có | Số alpha |
| --- | --- | --- | --- |
| Single | một `dict` | field `alpha` | 1 |
| Multi | `list` các `dict` | field `children` | 2–10 |

Đây là điểm dễ sai nhất: endpoint giống nhau, nhưng đường đi dữ liệu khác nhau, và nhầm hai loại là mất alpha id.

## 2. Payload của một alpha

`generate_alpha()` dựng payload:

```python
{
  "type": "REGULAR",          # hoặc "SUPER"
  "settings": {
      "instrumentType": "EQUITY",
      "region": ..., "universe": ..., "delay": ...,
      "decay": ..., "neutralization": ..., "truncation": ...,
      "pasteurization": ..., "testPeriod": ...,
      "unitHandling": "VERIFY", "nanHandling": ..., "maxTrade": ...,
      "language": "FASTEXPR",
      "visualization": ..., "simulationMode": "FULL" | "QUICK",
  },
  "regular": "<FASTEXPR>",    # với type REGULAR
}
```

Với `type == "SUPER"` thì thay `regular` bằng `selection` + `combo`, và `settings` có thêm `selectionHandling` và `selectionLimit`.

`language` và `simulationMode` nằm trong `settings`, không phải ở top-level.

## 3. Single-Simulation

```
start_simulation(s, simulate_data)      # POST /simulations, body là dict
  → response.headers["Location"]        # URL progress
simulation_progress(s, response)         # poll GET <Location>
  → response.json()["alpha"]             # alpha id
get_simulation_result_json(s, alpha_id)  # GET /alphas/{alpha_id}
```

**Điều kiện kết thúc poll:** header `Retry-After` của response progress. Chỉ khi nó bằng `0` thì coi là xong:

```python
if simulation_progress_response.headers.get("Retry-After", 0) == 0:
    if simulation_progress_response.json().get("status", "ERROR") == "ERROR":
        error_flag = True
    break
time.sleep(float(simulation_progress_response.headers["Retry-After"]))
```

Nghĩa là: giá trị `Retry-After` là số giây cần chờ thêm, và nó **không phải** HTTP status. Vòng lặp còn thêm một nhánh retry khi response lỗi (status không 2xx): chờ 30s, tối đa 2 lần retry rồi bỏ.

## 4. Multi-Simulation

```
start_simulation(s, simulate_data_list)  # POST /simulations, body là LIST các dict
  → response.headers["Location"]
multisimulation_progress(s, response)     # poll GET <Location>
  → response.json()["children"]           # danh sách id simulation con
for child in children:
    GET /simulations/{child}              # → json()["alpha"]  (alpha id)
    get_simulation_result_json(s, alpha)  # GET /alphas/{alpha}
```

Multi thêm một tầng: mỗi child là **một simulation con**, và phải gọi thêm một request nữa để lấy alpha id.

```python
for child in children:
    child_progress = s.get(brain_api_url + "/simulations/" + child)
    alpha = child_progress.json().get("alpha", 0)
```

Nếu một child lỗi (`alpha == 0`), toàn bộ multi được coi là thất bại.

## 5. Ba quy tắc vận hành

1. **Multi cần ít nhất 2 alpha.** `simulate_multi_alpha` tự rơi về single khi list chỉ có 1 phần tử:
   ```python
   if len(simulate_data_list) == 1:
       return [simulate_single_alpha(s, simulate_data_list[0])]
   ```
2. **SuperAlpha không dùng được multi.** `simulate_alpha_list_multi` phát hiện `type == "SUPER"` và fallback về `simulate_alpha_list` (single đồng thời).
3. **Mọi alpha trong một list multi phải cùng `region` và `delay`.** Đây là điều kiện của platform. **Code không validate điều này** — người gọi phải tự phân bố alpha vào các list.

> **Đo 2026-11-26 làm rõ điều kiện này**: chỉ `region` và `delay` phải khớp. `universe` khác nhau, `decay` khác nhau, `neutralization` khác nhau, `truncation` khác nhau, `testPeriod` khác nhau — tất cả đều được chấp nhận (HTTP 201). Sai `region` ⇒ `400 multiple values for region`; sai `delay` ⇒ `400 multiple values for delay`. Xem `../research/results/multi-simulation-measurements.md` §4.2.

## 6. Hai lớp song song

`simulate_alpha_list` và `simulate_alpha_list_multi` đều có hai vòng thread:

| Vòng | Việc | Thread pool |
| --- | --- | --- |
| 1 | gửi simulation | `limit_of_concurrent_simulations` (1..8, ngoài khoảng → 3) |
| 2 | lấy stats cho từng alpha | cứng 3 |

Với multi, vòng 1 chạy trên các **chunk** (list con) chứ không phải từng alpha:

```python
tasks = [alpha_list[i:i+limit_of_multi_simulations] for i in range(0, len(alpha_list), limit_of_multi_simulations)]
```

`limit_of_multi_simulations` phải trong `2..10` (ngoài khoảng → reset về 10).

Cuối cùng cả hai đều gọi `_delete_duplicates_from_result`, bỏ các alpha id trùng (giữ nguyên các entry có `alpha_id is None`).

## 7. Điều kiện session

`check_session_and_relogin(s)` được gọi trước mỗi lần simulate: nếu session còn **dưới 2000 giây** thì đăng nhập lại, thất bại thì chờ 100s rồi thử lại. Việc này dùng `s.get_relogin_lock()` — một lock, vì nhiều thread có thể cùng phát hiện session hết hạn.

## 7.1 Huỷ một simulation: `DELETE /simulations/{id}`

Reference code (`ace_lib.py`) **không** có endpoint huỷ — `simulation_progress` chỉ có `while True:` với `Retry-After`, không có đường thoát ngoài `Retry-After == 0`. Đó là lý do một simulation bị platform đẩy vào `progress: 0.1` giữ slot của nó **vô hạn**.

Endpoint huỷ có thật trên platform (đo 2026-11-17):

| Bước | Kết quả |
|---|---|
| `DELETE https://api.worldquantbrain.com/simulations/<id>` | `HTTP 200`, body rỗng |
| `GET https://api.worldquantbrain.com/simulations/<id>` (lại) | `HTTP 404 {"detail":"Not found."}` |

**Vì sao phải huỷ chứ không bỏ đi.** Giới hạn đồng thời của platform là **8 simulation đang chạy** (§9.5), tính trên số simulation **còn nằm trong queue**. Một simulation bị bỏ đi vẫn chiếm 1 slot của platform cho tới khi nó xong hoặc bị đuổi ⇒ mọi simulation mới của run phải trả giá bằng `429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED`.

**Trong dự án này:** `BrainAPI.cancel_simulation(progress_url)` gọi `DELETE` qua `SessionGuard` (nên 401 vẫn re-login một lần như mọi request khác), và trả về HTTP status để ghi xuống trace. Chỉ được gọi khi ngân sách poll hết hạn — xem `../system/notify.md` §15.2.

## 8. Dùng cho dự án này

Project đã có `Functions/catalog/data.py` lấy scope hợp lệ từ `OPTIONS /simulations` (`config/scopes.yaml` là snapshot của nó). Khi nối phần simulation:

- Payload `REGULAR` từ `generate_alpha` khớp đúng shape `simulate_data` mà `simulate_single_alpha` nhận.
- Expression của dự án là FASTEXPR thuần, khớp `settings["language"] = "FASTEXPR"` và field `regular`.
- Ràng buộc "cùng region và delay" có thể tận dụng: `main()` rút **một** (region, delay) pair cho cả batch, nên mọi alpha trong một lần chạy đã cùng region/delay — điều kiện multi được thoả mãn. Universe thì **không** cố định: nó được rút **mỗi alpha** trong số universe hợp lệ của pair đó, nên một run phủ hết các universe của region thay vì dồn vào một book.

> **Sửa (2026-11-26):** câu trên mô tả `main()` ở thời điểm viết. **Hiện tại scope được rút per alpha** (`ExpressionBuilder._draw_scope`): region → (region, delay) → universe, mỗi bước uniform trên tầng của nó. Nên một run hiện tại có alpha **rải rác** nhiều (region, delay), và để gom thành batch multi thì phải **phân nhóm theo (region, delay)** ở tầng dispatcher. Universe vẫn tự do (đo 2026-11-26: multi chấp nhận alpha khác universe) — xem `../research/results/multi-simulation-measurements.md` §4.2 và §7.

## 9. Payload builder của dự án

`ExpressionBuilder.simulation_payload` dựng payload. Schema sống từ `OPTIONS /simulations` publish **21** setting, trong đó **16** đánh dấu `required: true` — thiếu một setting required thì platform **từ chối**, không tự default.

### 9.1 Setting cố định cho cả dự án

| Setting | Giá trị | Schema sống |
| --- | --- | --- |
| `instrumentType` | `"EQUITY"` | choice, chỉ 1 giá trị |
| `pasteurization` | `"ON"` | choice `[ON, OFF]` |
| `testPeriod` | `"P1Y"` | string, `P0Y0M0D`–`P6Y0M0D` |
| `unitHandling` | `"VERIFY"` | choice, chỉ 1 giá trị |
| `nanHandling` | `"ON"` | choice `[ON, OFF]` |
| `language` | `"FASTEXPR"` | choice `[PYTHON, FASTEXPR]` |
| `visualization` | `False` | boolean |
| `simulationMode` | `"FULL"` | choice `[FULL, QUICK]`, default `FULL` |

Top-level: `type = "REGULAR"`.

### 9.1.1 `maxTrade` — fixed theo region

`maxTrade` không phải một giá trị cho cả dự án, mà **theo region**:

| Region | `maxTrade` | Lý do |
| --- | --- | --- |
| `ASI` | `"ON"` | Chặn trọng số một lệnh |
| `CHN` | `"OFF"` | Một lệnh đơn lẻ đủ làm dịch chuyển vị thế ở thị trường này |
| còn lại | `"OFF"` | Giá trị mặc định |

Platform **chấp nhận cả hai giá trị ở mọi region** (đã kiểm ở ASI, CHN, USA: 201 cho cả ON và OFF), nên đây là quy tắc của dự án, không phải ràng buộc của platform.

### 9.1.2 Ba setting có thể thay đổi

Ba setting còn lại **không cố định** vì chúng đổi cách platform đo, nên chúng là tham số của `ExpressionBuilder.simulation_payload`:

| Setting | Mặc định | Schema sống | Vì sao để tham số |
| --- | --- | --- | --- |
| `decay` | `0` | integer, `0`–`512` | Làm mượt position → đổi **turnover**, từ đó đổi sharpe |
| `neutralization` | `"INDUSTRY"` | choice, lồng theo region | Bỏ một exposure (market / sector / industry…) → đổi trực tiếp IS stats |
| `truncation` | `0.08` | float, `0`–`1` | Chặn trọng số một mã → đổi **fitness** |

Ba giá trị mặc định lấy đúng của platform. `neutralization` hợp lệ ở **mọi** region của dự án: `INDUSTRY` có trong list của cả 11 region (3 region thêm `COUNTRY`: ASI, EUR, GLB).

**Nhưng list của platform KHÔNG giống nhau giữa các region.** Đo live `OPTIONS /simulations` ngày 2026-11-28:

| Region | Số neutralization | So với 11 mode của dự án |
| --- | --- | --- |
| `AMR` | 7 | thiếu `REVERSION_AND_MOMENTUM`, `CROWDING`, `FAST`, `SLOW`, `SLOW_AND_FAST`; thêm `COUNTRY` |
| `ASI`, `EUR`, `GLB` | 12 | đủ 11, thêm `COUNTRY` |
| `USA`, `CHN`, `DEU`, `GBR`, `HKG`, `IND`, `KOR` | 11 | đủ 11 |

Platform **từ chối trước khi tạo simulation** khi alpha đặt mode không có ở region đó (đo live cùng ngày, `POST /simulations`):

```
HTTP 400 "Neutralization CROWDING is not available for instrument type EQUITY, region AMR and universe TOP600."
```

`COUNTRY` của AMR là mode hợp lệ nhưng dự án **không** rút nó — xem `test_an_unknown_neutralization_is_refused` trong `tests/test_mail_knobs.py`: một alpha phải so sánh được với alpha khác, nên cả 11 mode phải có ở mọi region.

Vì vậy `ExpressionBuilder._draw_neutralization(scope)` **lọc theo region**: `NEUTRALIZATIONS_BY_REGION` giữ 6 mode hợp lệ của AMR (trong 7 mode platform cho, bỏ `COUNTRY`), các region còn lại dùng đủ 11. Trọng số hiện tại được rút ngẫu nhiên mới cho mỗi lần gọi (`NEUTRALIZATION_WEIGHT_RANGE` = 0.9..1.1 qua `FloatSampler` (mode nặng nhất chỉ nặng hơn mode nhẹ nhất tối đa 1.1/0.9 lần), qua `_neutralization_weights`): không có bảng trọng số cố định, mỗi mode hợp lệ của region nhận một trọng số tươi trong mỗi lượt rút, nên kỳ vọng dài hạn là đều nhau nhưng một lượt rút đơn lẻ có nhấn lệch. Trước đây, khi trọng số còn lệch cố định, 5 mode bị platform từ chối mang 36.8 % lượt rút ở AMR.

**Trong thực tế dự án không dùng mặc định:** `ExpressionBuilder.build` rút một bộ riêng cho mỗi expression và ghi vào `profile["settings"]` — `decay` uniform `0`–`20`, `neutralization` rút đều trong các mode mà region chấp nhận, `truncation` balanced `0.01`–`0.15`. Payload dùng đúng bộ đó:

```python
payload = ExpressionBuilder.simulation_payload(profile, expression)
```

Payload builder là **static method** của `ExpressionBuilder` (`Functions/generation/expression_builder.py`): nó đọc scope và settings từ profile, nên không thể lệch với alpha mà nó dựng. Tham số `expression` là tuỳ chọn — bỏ trống thì payload dùng `profile["expression"]`; truyền vào thì chỉ thay **expression**, giữ nguyên settings, đó là cách dựng lại payload của cùng một alpha.

Đã verify end-to-end: platform echo lại `decay`, `neutralization`, `truncation` **giống hệt** profile.

### 9.1.3 Setting không gửi

| Setting | Schema | Vì sao không gửi |
| --- | --- | --- |
| `selectionHandling`, `selectionLimit` | required | Thuộc loại `SUPER`. Payload `REGULAR` thiếu chúng vẫn được chấp nhận (đã verify 201) |
| `componentActivation` | optional, default `IS` | **Platform từ chối**: `"Component activation mode IS is not allowed for simulation type REGULAR."` — HTTP 400 |
| `maxPosition` | optional | Được chấp nhận (201) nhưng không cần cho alpha `REGULAR` |
| `lookback` | optional | Được chấp nhận (201) nhưng không cần cho alpha `REGULAR` |

### 9.2 Đo thật trên platform

| Kiểm tra | Kết quả |
| --- | --- |
| `POST /simulations` với payload của dự án | **201 Created** |
| `+ maxPosition=OFF` / `+ maxPosition=ON` / `+ lookback=252` | 201 (đều được chấp nhận) |
| `+ componentActivation=IS` hoặc `OS` | **400** — không được phép với `REGULAR` |
| Poll tới alpha id | `qML00YaV`, status `WARNING` |
| `is` metrics | sharpe `-1.6`, fitness `-0.7`, turnover `0.5883` |
| `testPeriod` khác nhau (`P0Y0M0D` / `P1Y` / `P2Y`) | **metrics và checks giống hệt nhau** |
| `nanHandling` `ON` vs `OFF` | metrics giống hệt trên expression có coverage đầy đủ |

Điểm đáng chú ý ở dòng cuối: `LOW_2Y_SHARPE` fail ở cả ba giá trị `testPeriod`, và sharpe/fitness không đổi. Nghĩa là `testPeriod` **không** ảnh hưởng kết quả đo trong lần chạy này — check `LOW_2Y_SHARPE` dùng kỳ 2 năm riêng của nó, không phải kỳ test. `testPeriod` vẫn nên để `P1Y` (ngắn nhất phủ một chu kỳ thị trường).

### 9.3 `testPeriod`

`testPeriod` là chu kỳ test của alpha. Schema cho phép `P0Y0M0D` đến `P6Y0M0D`, default `P1Y`.

Đo thật: `testPeriod` ở ba giá trị khác nhau cho **metrics và checks giống hệt**. Nghĩa là nó **không** ảnh hưởng kết quả đo — check `LOW_2Y_SHARPE` dùng kỳ 2 năm riêng của nó, không phải kỳ test. Giữ `P1Y` (ngắn nhất phủ một chu kỳ thị trường).

### 9.4 `visualization`

Cờ boolean bật/tắt **dữ liệu trực quan** (chart) của alpha. Không ảnh hưởng IS stats — chỉ làm response nặng thêm. Schema không có mô tả cho nó (`type=boolean, required=true, no default`). Giữ `False`.

### 9.5 Platform có "busy" không? — đo thật, và không có endpoint nào báo

Câu hỏi: làm sao biết platform đang bận với simulation, để không POST thêm vào. Đo trực tiếp trên platform:

| Cách thử | Kết quả |
| --- | --- |
| `GET /status`, `/health`, `/queue` | 404 |
| `GET /options/simulations` | 404 (schema chỉ đọc được qua `OPTIONS /simulations`) |
| `GET /simulations` | 405 — chỉ nhận `POST` |
| `GET /users/self/status`, `/users/self/simulations` | 404 |
| `GET /users/self/alphas` | 200, nhưng chỉ liệt kê alpha **đã tạo** (`status: UNSUBMITTED`), không phải simulation đang chạy |
| Header `x-ratelimit-*` | chỉ có ở `POST /simulations` và `GET /data-fields`; **không** phản ánh tải simulation |

**Kết luận: platform không có endpoint báo trạng thái busy.** Không có tín hiệu nào đọc được trước khi POST.

**Tín hiệu duy nhất là phản hồi khi đã vượt giới hạn:**

```
HTTP 429
{"detail":"CONCURRENT_SIMULATION_LIMIT_EXCEEDED"}
```

Đo thật (2026-11-17): POST liên tiếp 12 single simulation (0.4 s giữa các lần) cho **7 lần 201** rồi **5 lần 429**. Giới hạn tính trên **số simulation đang chạy**, không phải số request/phút: chạy lại ngay sau đó thì **12/12 đều 429**, vì 7 simulation cũ chưa xong.

> **Đo lại ngày 2026-11-26: giới hạn là 8, không phải 7.** Fill bằng single cho tới khi platform từ chối, lặp 3 lần: cả 3 lần đều nhận **8** rồi lần thứ 9 trả 429. Con số 7 ở trên là sai — xem `../research/results/multi-simulation-measurements.md` §3.1.
>
> Đo cũng cho thấy: **một multi tiêu tốn đúng 1 slot**, không phải N (1 multi(10) + 6 single được nhận, single thứ 7 bị từ chối). Và **giới hạn là toàn cục** — không có limit riêng theo region+delay: khi 8 slot đã đầy bằng USA/delay-0, multi của AMR, ASI, GBR, GLB, KOR, USA/delay-1 đều trả 429. Xem `../research/results/multi-simulation-measurements.md` §3.2–§3.3.

> **Trần 8 slot đã gần đủ để gây lỗi, không chỉ 429.** Đo 8 luồng song song (17 scope cùng lúc) đã thấy `504 Gateway Time-out` và `status=ERROR` 0/10 alpha ở 4 scope; đo lại tuần tự thì cả 4 scope ra `COMPLETE` 10/10. Xem `../research/results/multi-simulation-measurements.md` §9.3.

> **Đo đầy đủ 17 cặp (region, delay) ngày 2026-11-26** xác nhận: giới hạn batch `2..10` là **hằng số toàn cục, y hệt ở mọi region** (multi(11) bị `400` ở cả 17 scope), và multi(10) cho ra **10/10 alpha ở cả 17 scope**. Không region nào hỏng với multi, không region nào có limit riêng. Xem `../research/results/multi-simulation-measurements.md` §9.
>
> **Cảnh báo đo được:** chạy 8 luồng đo song song làm platform quá tải ⇒ `status=ERROR` kèm 0/10 alpha ở 4 scope, kèm `504 Gateway Time-out`. Đo lại tuần tự thì cả 4 scope ra `COMPLETE` 10/10. Vậy `ERROR` 0/10 **không** phải đặc tính region, mà là triệu chứng quá tải — và mức 8 slot đã gần đủ để gây 504. Xem `../research/results/multi-simulation-measurements.md` §9.3.

Response 429 **không** có header `Retry-After` — client phải tự quyết định chờ bao lâu, rồi thử lại.

**Cách duy nhất để biết đang bận trước khi POST:** giữ số simulation đồng thời dưới giới hạn (client-side), vì giới hạn không công bố.

**Cơ chế client-side của dự án (2026-11-28):** `SubmitDispatcher` đếm số slot của platform mà run đang giữ — `holds_count() = _sim_alive + _posting`:

- `_sim_alive`: số simulation đã POST mà chưa xong (đếm lên khi POST 2xx, trừ khi nó xong hoặc bị huỷ).
- `_posting`: số POST đang bay (đếm lên ngay trong `_take()`, dưới cùng lock với việc pop payload — để hai slot cùng thức dậy không cùng quyết định "còn chỗ").

`_take()` chỉ lấy job mới khi `holds_count() < _platform_limit` (trần khởi tạo của đường đi: `SUBMIT_SLOTS` ở đường single, tổng trần batch ở đường multi; xem `../system/submit-pipeline.md` §2.1 và §7.2); nếu đang ở trần thì nó lấy job poll, hoặc trả `None` để slot chờ.

**Và quan trọng hơn: phải trả lại slot.** Một simulation bị bỏ rơi (poll timeout, body rỗng, session chết) vẫn nằm trong queue của platform và giữ 1 slot cho tới hết ngày. Mọi nhánh bỏ rơi đều gọi `DELETE /simulations/{id}` (`BrainAPI.cancel_simulation`) trước khi đi tiếp — xem §7 và `../system/submit-pipeline.md`.

### 9.6 Reference code không xử lý 429

`Docs/ACE_API__Gold_/ace_lib.py` có `_check_rate_limit` (dòng 1166) đọc 4 header `x-ratelimit-{limit,remaining}-{minute,second}` và ngủ 1 s / 60 s khi hết. Đó là **rate limit theo request**, không phải giới hạn concurrency — và tên header trong reference **đúng** với header live (`X-RateLimit-Remaining-Second`, `X-RateLimit-Limit-Minute`, …).

Nhưng reference **không** xử lý `429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED`: nó chỉ giới hạn concurrency ở phía client (`limit_of_concurrent_simulations` 1..8, mặc định 3). Nghĩa là giới hạn concurrency của platform là **thứ mà reference không biết** — nó chỉ chọn con số 3 vì kinh nghiệm, và nếu đặt 8 thì vẫn có thể đụng 429.

Code mới của dự án phải tự xử lý 429: nhận diện `detail == "CONCURRENT_SIMULATION_LIMIT_EXCEEDED"`, chờ, rồi thử lại — thay vì coi như lỗi.

## 10. Refill reactive: 3 slot, nạp payload khi có slot trống

`main.py` không gửi cả batch cùng lúc. `SubmitDispatcher` chạy một pool thread (slot): đường `single` là `SUBMIT_SLOTS` (= 8) thread, đường `multi` là tổng trần batch (9 cho `theme`/`theme-regular`, 4 cho `regular`). Mỗi slot lặp: lấy job → `POST /simulations` → poll → xử lý kết quả → lấy job tiếp. Slot nào xong trước thì nhận job mới trước.

### 10.1 Hai tầng giới hạn

| Tầng | Đường `single` | Đường `multi` |
| --- | --- | --- |
| Simulation/batch đang chạy trên platform | `_platform_limit`, khởi tạo `SUBMIT_SLOTS` = 8, hạ xuống khi gặp 429 | trần cặp + trần nhóm vùng (§7.2 của `submit-pipeline.md`) **và** `_platform_limit` khởi tạo bằng tổng trần batch |
| Payload đã sinh, đang chờ | `pending_limit` = số slot | `pending_limit` = `Σ(batch_size(cặp) − 1) + 1` theo các cặp đã gặp |

`main()` chờ khi `dispatcher.pending_count() >= dispatcher.pending_limit()` rồi mới `enqueue` (`RunLogic.enqueue_alpha`). Ở đường multi, `pending_count()` đếm **mọi** alpha chưa POST: trong buffer, trong batch đã seal và trong hàng đợi single phần dư.

### 10.2 Luồng

```
main(): sinh alpha ─► chờ pending < pending_limit ─► enqueue
                                                       │
slot: _take() ─► batch (multi) / payload (single) > poll
      _run_batch/_run_slot: POST → poll → fetch → quyết định → ghi dòng
```

- Vòng chờ trong `main()` ngủ 0.05 s mỗi lần kiểm tra. Slot rảnh gọi `_take()` ngay (cũng ngủ 0.05 s khi không có việc), nên độ trễ nạp lại tối đa cỡ 0.1 s, nhỏ so với thời gian một simulation (phút).
- `_take()` lấy `queue_normal` trước, rồi `poll_queue`.
- `enqueue()` do `main()` gọi. Hàng đợi có thể tạm vượt 3; `main()` chỉ chờ cho tới khi hàng đợi xuống dưới 3 rồi mới sinh tiếp.
- Cuối `main()`, `dispatcher.drain()` chờ cả ba hàng đợi rỗng và không còn slot hoạt động.

### 10.3 Vì sao không enqueue hết rồi để slot tự lấy

Yêu cầu của người dùng: chỉ giữ tối đa 3 payload ở trạng thái chờ/chạy, payload mới chỉ được nạp khi có slot xong. Bản đầu của `main()` đưa cả batch vào `queue_normal` ngay khi sinh, nên số payload đang chờ bằng `ALPHA_COUNT` thay vì 3. Vòng chờ ở 10.1 sửa đúng điểm này.

### 10.4 Bài học khi viết vòng chờ

Bản đầu giữ `dispatcher._lock` trong vòng `sleep` khi chờ hàng đợi, trong khi `_take()` cần chính lock đó để lấy job. Các slot bị chặn, hàng đợi không bao giờ giảm, `main()` treo. `pending_count()` không lấy lock chính để tránh deadlock này.

### 10.5 `ProgressTracker.update_simulated`

Bộ đếm "đã simulate" tăng ở `_run_slot` ngay sau khi `POST /simulations` trả HTTP 2xx, không phải lúc sinh alpha, và không tăng khi POST trả 429 hay 5xx.

### 10.6 Chưa kiểm chứng

Hành vi trên được kiểm tra bằng `tests/test_submit_smoke.py` (mock) và các lần stress test online với `ALPHA_COUNT = 20` và `30`. Tôi chưa đo số simulation đồng thời thực sự trên platform trong lúc chạy (chỉ suy ra từ số slot), nên "không vượt 3" là bảo đảm của client, chưa phải số đo.

### 10.7 Dự án **không** submit

Từ 2026-11-24 pipeline chỉ **simulate**: `POST /simulations` → poll → `GET /alphas/{id}` (đo) → chạy qua **gate** để quyết định ứng viên → ghi dòng vào CSV. Không có `POST /alphas/{id}/submit` ở đâu trong mã nguồn, không có bộ đếm quota submit, và **không** hỏi `GET /alphas/{id}/check` của platform.

Gate gồm nhiều hơn một phép so sharpe: hai mode theo platform còn hỏi fitness và turnover. Xem [`../research/methodology/candidate-gate.md`](../../research/methodology/candidate-gate.md).

Việc submit là của **operator**, làm tay trên web, từ file `results/<ngày>/session_theme_potential.csv` (mode `theme`), `session_regular_potential_D0.csv` / `session_regular_potential_D1.csv` (mode `regular`), hoặc `session_theme_regular_potential_D0.csv` / `session_theme_regular_potential_D1.csv` (mode `theme-regular`) — đó là những file chứa alpha có sharpe vượt ngưỡng của mode (so **độ lớn**, trừ CHN — xem bên dưới).

**Ngưỡng theo mode** (`const.MODE_SHARPE_THRESHOLDS`):

| mode | delay 0 | delay 1 | theo region? |
|---|---|---|---|
| `theme` | 1.0 | 1.0 | không |
| `regular` | 2.69 | 1.58 | có |
| `theme-regular` | 2.69 | 1.58 | có |

Mode `theme` là một **theme power pool**, không phải danh sách submit: ngưỡng của nó là 1.0 ở mọi delay và mọi region.

**Mode `theme` còn một điều kiện nữa: hình dạng của Power Pool Alpha.** Ứng viên của mode `theme` không chỉ cần vượt ngưỡng 1.0, mà còn phải có đúng hình dạng:

| Điều kiện | Ngưỡng | Nguồn |
|---|---|---|
| Operator hiệu lực | ≤ 8 | BRAIN Consultant, "Power Pool Alpha" mục 3.1 (backfill miễn) |
| Unique MATRIX/VECTOR field | ≤ 3 | mục 3.1 ("Grouping fields được loại khỏi phép đếm field") |

Alpha có `abs(sharpe)` vượt ngưỡng nhưng **thiếu hình dạng** thì đi vào nhánh `fail_alphas` với `outcome=pp_shape_violation`, không phải ứng viên. Ngân sách 8 được áp lúc **sinh** (`const.OPERATOR_LIMIT_BY_MODE`, xem `../research/methodology/expression-builder.md` §4.0), nên run `theme` vốn đã sinh ra expression vừa ngân sách.

Điều kiện field **chưa từng bắt được alpha nào** trong mode `theme`, và đó là hệ quả tất yếu chứ không phải tình cờ: một expression n lá tối thiểu cần `JOIN_COST*(n-1) + n = 3n - 2` operator, mà `3n - 2 ≤ 8` ⇒ **n ≤ 3**. Số unique MATRIX/VECTOR field ≤ số lá ≤ 3 = `PP_MAX_DATA_FIELDS`. (Ngưỡng 3 chỉ bắt được gì khi `FIELD_COUNTS ≥ 4`, mà khi đó `build` đã raise `ValueError` vì `3*4-2 = 10 > 8`.)

**Grouping field không bao giờ tính** — kể cả GROUP field custom mà các `group_*` dùng. Quyết định chốt 2026-11-28; chi tiết và phép kiểm trong `../research/methodology/expression-builder.md` §5.

Hai mode còn lại dùng **giới hạn `LOW_SHARPE` của platform** (`const.MODE_SHARPE_THRESHOLDS_BY_REGION`):

| region | delay 0 | delay 1 |
|---|---|---|
| mọi region trừ CHN | 2.69 | 1.58 |
| **CHN** | **3.49** | **2.07** |

Con số này **không phải do dự án đặt ra**: chúng đọc thẳng từ trường `limit` trong payload `is.checks[]` mà platform trả về. Ba check độc lập — `LOW_SHARPE`, `LOW_2Y_SHARPE`, `IS_LADDER_SHARPE` — mang **cùng một** limit cho một cặp (region, delay) trên toàn bộ archive, nên đó là quy tắc của platform chứ không phải mẫu ngẫu nhiên. Tài liệu consultant (`Reference-System/worldquant-miner/generation_two/consultant_tips_summary.md:78-80`) ghi rõ ngưỡng "**outside CHN**" là 2.69/1.58 — tức CHN có ngưỡng riêng, đúng như số đo được.

CHN bị siết vì là emerging market của platform, **không** phải vì classification: một alpha CHN không được gắn nhãn `Single Data Set Alpha` vẫn nhận 2.07, còn alpha DEU/USA/KOR **có** nhãn đó vẫn giữ 2.69/1.58. `LOW_FITNESS` thì theo delay một mình (1.5 ở delay 0, 1.0 ở delay 1) và **không** đổi theo region, kể cả CHN.

Biên là **inclusive**: `abs(sharpe) >= ngưỡng` thì là ứng viên. Dấu của sharpe giữ nguyên trong CSV — file ứng viên chứa cả alpha âm.

**Ngoại lệ CHN: so sharpe CÓ DẤU.** Ở CHN, short selling bị hạn chế và bất đối xứng, nên đảo ngược một alpha thua vẫn là thua — platform cũng so sharpe có dấu trong `LOW_SHARPE` của alpha CHN. Vì vậy alpha CHN đang thua **không** nằm trong file ứng viên, dù `abs(sharpe)` của nó vượt ngưỡng. Mọi region khác giữ so độ lớn. Quy tắc ở `const.clears_threshold` (`SIGNED_REWARD_REGIONS`).

**Hai mode theo platform còn hai phép nữa** (fitness và dải turnover), và thứ tự các nhánh cũng là một phần của quyết định. Toàn bộ gate, cùng kỳ vọng và cách kiểm chứng, nằm ở [`../research/methodology/candidate-gate.md`](../../research/methodology/candidate-gate.md).

Tính đến 2026-11-14: qua nhiều lần run online với `FIELD_COUNTS = (2, 3)` và `ALPHA_COUNT = 45` (90 alpha), **chưa alpha nào** đạt ngưỡng `1.0`. Run online ngày 2026-11-24 với `MODE=regular`, `ALPHA_COUNT=20` cũng vậy: 20/20 alpha rơi vào `session_fail_alphas.csv` với `outcome=sharpe_below_threshold`, không ứng viên nào. Đó là kết quả đo của alpha, không phải lỗi của pipeline.

## 11. Bản đồ module của simulation pipeline

Từ lượt refactor này, `main.py` chỉ còn knob của một run + `main()`. Toàn bộ simulation pipeline nằm trong `Functions/submit/`, mỗi module một concept:

| Module | Class / hàm | Concept |
|---|---|---|
| `Functions/constants.py` | hằng số | toàn bộ hằng số của dự án: đường dẫn, knob, ngưỡng, schema |
| `Functions/auth/session_guard.py` | `SessionGuard` | một session BRAIN, re-login đúng một lần |
| `Functions/submit/simulation_registry.py` | `SimulationRegistry` | các simulation đang chạy, phục hồi sau session chết |
| `Functions/submit/brain_api.py` | `BrainAPI` | mọi lệnh gọi platform: simulate, poll, measure |
| `Functions/submit/result_store.py` | `ResultStore` | ghi dòng CSV + JSON của từng alpha |
| `Functions/display.py` | `display_lines`, `ProgressTracker` | cái hiện ra terminal |
| `Functions/submit/dispatcher.py` | `SubmitDispatcher` | 3 slot, hàng đợi payload, các nhánh quyết định |

Quy ước: hằng số của dự án đọc lúc gọi qua `const.NAME` (không `from ... import NAME`), nên một test chỉ cần patch một giá trị trên `Functions.constants` là mọi nơi thấy giá trị đó.

### 11.0 Cây kết quả: một folder cho mỗi ngày

Mọi thứ run ghi ra nằm trong `results/<YYYY-MM-DD>/` — ngày UTC+7, tức ngày mà `const.TZ` dùng, lấy theo thời điểm process khởi động:

```
results/
└── 2026-11-15/
    ├── session_theme_potential.csv    # ứng viên của mode theme (|sharpe| >= 1.0)
    ├── total_theme_potential.csv      # ứng viên của mode theme, cả ngày
    ├── session_regular_potential_D0.csv   # ứng viên regular delay 0 (|sharpe| >= 2.69; CHN >= 3.49)
    ├── total_regular_potential_D0.csv
    ├── session_regular_potential_D1.csv   # ứng viên regular delay 1 (|sharpe| >= 1.58; CHN >= 2.07)
    ├── total_regular_potential_D1.csv
    ├── session_theme_regular_potential_D0.csv   # ứng viên theme-regular delay 0
    ├── total_theme_regular_potential_D0.csv
    ├── session_theme_regular_potential_D1.csv   # ứng viên theme-regular delay 1
    ├── total_theme_regular_potential_D1.csv
    ├── session_fail_alphas.csv        # lỗi hệ thống + alpha dưới ngưỡng
    ├── total_fail_alphas.csv
    ├── alphas/<alpha_id>.json
    ├── measured_trace.log
    └── measured_alphas.jsonl
```

**Mỗi nhánh có hai file: `session_` và `total_`.** `session_<branch>.csv` là file của run đang chạy — nó bị **xoá (truncate)** lúc run bắt đầu, nên nó luôn chỉ chứa alpha của run hiện tại. `total_<branch>.csv` là file của cả ngày — nó chỉ được **append**, không bao giờ ghi đè. Cùng một dòng được ghi vào cả hai file.

**Ngày được resolve lúc ghi dòng, không lúc import.** Một run qua nửa đêm sẽ ghi các dòng phía sau nửa đêm vào file của ngày mới (`daily_results_dir(now)`), nên `session_` của ngày cũ giữ đúng phần đầu của run và `session_` của ngày mới giữ phần cuối.

**Nhánh theo mode và delay.** Ứng viên của một run đi vào nhánh `theme_potential` (mode `theme`), `regular_potential_D0` / `regular_potential_D1` (mode `regular`, theo delay của scope), hoặc `theme_regular_potential_D0` / `theme_regular_potential_D1` (mode `theme-regular`, theo delay của scope). Mọi thứ còn lại — lỗi hệ thống (`measurement_error`, `simulation_error`, `simulation_cancelled`), alpha có sharpe dưới ngưỡng của mode, và alpha thiếu hình dạng Power Pool (`pp_shape_violation`, chỉ mode `theme`) — đi vào `fail_alphas`; cột `outcome` phân biệt chúng.

**Cột `operator_count` và `operator_count_effective`.** Mỗi dòng mang **hai** con số operator: `operator_count` là con số platform tính, `operator_count_effective` là con số dự án tính (trừ mọi lần dùng `ts_backfill` / `group_backfill`, vì luật Power Pool miễn hai operator đó). Người đọc file ứng viên kiểm tra hình dạng Power Pool bằng cột thứ hai. Lý do và cách đếm ở `../research/methodology/expression-builder.md` §4.0.

**Vì sao chia theo ngày:** các file outcome được **append**, không truncate — một file chứa alpha của mọi run từ trước. Tách theo ngày cho phép đọc trọn vẹn file của một ngày mà không phải lọc theo timestamp, và alpha của hôm qua không bị đếm nhầm vào hôm nay.

**Mọi thứ nằm trong folder của ngày:** không còn ngoại lệ nào. (`submit_quota.log` từng nằm ở gốc vì cửa sổ quota là 24h neo 15:00 UTC+7 nên cắt qua nửa đêm; dự án không còn quota submit nên file đó biến mất.)

### 11.1 Cây package của `Functions/`

`Functions/` được chia theo concept, mỗi thư mục một pipeline:

| Thư mục | Nội dung |
|---|---|
| `Functions/constants.py` | toàn bộ hằng số module-level của dự án (ngoài `main.py`) |
| `Functions/auth/` | `login.py` (`BrainLogin`), `session_guard.py` (`SessionGuard`) |
| `Functions/catalog/` | `snapshot_cache.py` (snapshot TXT + mmap theo scope × field type), `data.py` (`CatalogAPI`/`BrainData`/`CatalogBuilder`), `operator_table.py` (`OperatorTable`) |
| `Functions/generation/` | `expression_builder.py`, `operator_builders.py`, `alpha_worker.py`, `llm/` (`builder.py`, `description.py`, `readable.py`, `lexer.py`, `prompts.py`) |
| `Functions/submit/` | `dispatcher.py`, `brain_api.py`, `result_store.py`, `simulation_registry.py` |
| `Functions/pipeline.py` | `RunPipeline`, `StopHandler` — thứ tự các bước của một run |
| `Functions/trigger/` | `knobs.py` (`TriggerKnobs`), `mail_trigger.py` (`MailTrigger`), `process.py` (`RunTrigger`), `server.py` (`TriggerServer`), `service.py` (`SystemdService`) |
| `Functions/display.py` | `display_lines`, `ProgressTracker`, `ProgressBar` |
| `Functions/utils/` | `random.py` (`IntegerSampler`, `FloatSampler`) |
| `tests/` | `mock_brain.py` (fake platform cho test offline) |
| `Functions/notify/` | feature notify: `bundle.py` (`build_notify`), `run_state.py` (`RunState`), `mail_thread.py` (thread của hội thoại + list mail đã xử lý), `login_budget.py` (`LoginTracker`, `BudgetedSessionGuard`, `LoginCounter`), `mailer.py` (`Mailer`), `watchers.py` (`PersonaWatcher`, `SessionWatchdog`), `session_report.py` (`SessionReport`), `summary.py` (`RunSummary`), `progress_report.py` — xem [notify.md](../../system/notify/notify.md) |
