# Multi-Simulation và Single-Simulation (BRAIN API)

**Trạng thái: đọc hiểu code tham khảo.** Tài liệu này ghi lại cơ chế gọi simulation của platform, đọc từ `ACE_API__Gold_/ace_lib.py` và `ACE_API__Gold_/how_to_use.py` §3. Theo rule 16, `ACE_API__Gold_/` là **code tham khảo read-only** — không sửa, chỉ đọc và viết lại từ đặc tả.

Dự án hiện **chưa** có lớp gọi simulation; nó mới chỉ sinh expression. Tài liệu này là bản đồ để nối tiếp.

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

## 8. Dùng cho dự án này

Project đã có `Functions/data.py` lấy scope hợp lệ từ `OPTIONS /simulations` (`config/scopes.yaml` là snapshot của nó). Khi nối phần simulation:

- Payload `REGULAR` từ `generate_alpha` khớp đúng shape `simulate_data` mà `simulate_single_alpha` nhận.
- Expression của dự án là FASTEXPR thuần, khớp `settings["language"] = "FASTEXPR"` và field `regular`.
- Ràng buộc "cùng region và delay" có thể tận dụng: `main()` hiện đã rút **một** scope cho cả batch, nên mọi alpha trong một lần chạy đã cùng region/delay — điều kiện multi được thoả mãn.
