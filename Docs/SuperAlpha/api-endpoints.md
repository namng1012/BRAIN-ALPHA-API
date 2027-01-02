# Endpoint BRAIN API liên quan đến SuperAlpha

Mục lục: [README.md](README.md) · [concepts.md](concepts.md) · [selection.md](selection.md) · [combo.md](combo.md) · [data-fields.md](data-fields.md) · [workflow.md](workflow.md) · [project-status.md](project-status.md)

Base URL: `brain_api_url = os.environ.get("BRAIN_API_URL", "https://api.worldquantbrain.com")` ([`ace_lib.py:111`](../ACE_API__Gold_/ace_lib.py#L111)). `brain_url` (UI) mặc định `https://platform.worldquantbrain.com` ([`helpful_functions.py:8`](../ACE_API__Gold_/helpful_functions.py#L8)).

Reference **không có endpoint nào riêng cho SuperAlpha**: mọi thao tác đi qua endpoint chung của alpha, khác nhau ở *payload* (`type="SUPER"`) và *trường properties*. Bảng dưới liệt kê đầy đủ các endpoint mà client gọi, kèm dòng code.

## 1. Bảng endpoint

| Method | Đường dẫn | Hàm trong `ace_lib.py` | Vai trò với SuperAlpha |
|---|---|---|---|
| `POST` | `/authentication` | `start_session` ([`:167`](../ACE_API__Gold_/ace_lib.py#L167)) | Tạo session; trả `token.expiry` ([`:208-211`](../ACE_API__Gold_/ace_lib.py#L208-L211)) |
| `OPTIONS` | `/simulations` | `get_instrument_type_region_delay` ([`:1333`](../ACE_API__Gold_/ace_lib.py#L1333)) | **Nguồn schema sống**: danh sách choice của `selectionHandling`, `selectionLimit`, các setting khác |
| `GET` | `/operators` | `get_operators` ([`:1313`](../ACE_API__Gold_/ace_lib.py#L1313)) | **Nguồn cú pháp** operator scope `SELECTION` (27) và `COMBO` (101) |
| `POST` | `/simulations` | `start_simulation` ([`:355`](../ACE_API__Gold_/ace_lib.py#L355)) | Gửi payload `type="SUPER"`; trả header `Location` |
| `GET` | `Location` (từ POST) | `simulation_progress` ([`:359-420`](../ACE_API__Gold_/ace_lib.py#L359-L420)) | Poll tới `Retry-After == 0`, lấy `json()["alpha"]` |
| `GET` | `/simulations/{child}` | `multisimulation_progress` ([`:493`, `:504`](../ACE_API__Gold_/ace_lib.py#L493)) | **Chỉ cho multi** — SuperAlpha không đi nhánh này |
| `GET` | `/alphas/{alpha_id}` | `get_simulation_result_json` ([`:439`](../ACE_API__Gold_/ace_lib.py#L439)) | Toàn bộ record: `settings`, `is`, `train`, `test` |
| `PATCH` | `/alphas/{alpha_id}` | `set_alpha_properties` ([`:1084`](../ACE_API__Gold_/ace_lib.py#L1084)) | Đặt `selection.description`, `combo.description` + `name`/`color`/`category`/`tags`/`osmosisPoints` |
| `GET` | `/alphas/{alpha_id}/check` | `get_check_submission` ([`:682`](../ACE_API__Gold_/ace_lib.py#L682)) | Bảng check submission (`date`, `limit`, `name`, `result`, `value`) |
| `GET` | `/alphas/{alpha_id}/correlations/self` | `get_self_corr` ([`:603`](../ACE_API__Gold_/ace_lib.py#L603)) | Tương quan với alpha của chính user |
| `GET` | `/alphas/{alpha_id}/correlations/prod` | `get_prod_corr` ([`:530`](../ACE_API__Gold_/ace_lib.py#L530)) | Tương quan với production alpha |
| `GET` | `/alphas/{alpha_id}/recordsets/pnl` (hoặc `daily-pnl`) | `get_alpha_pnl` ([`:1107`](../ACE_API__Gold_/ace_lib.py#L1107)) | PnL cumulative / daily |
| `GET` | `/alphas/{alpha_id}/recordsets/yearly-stats` | `get_alpha_yearly_stats` ([`:1152`](../ACE_API__Gold_/ace_lib.py#L1152)) | Thống kê theo năm |
| `GET` | `/{users/self\|teams/{id}\|competitions/{id}}/alphas/{id}/before-and-after-performance` | `performance_comparison` ([`:1408`](../ACE_API__Gold_/ace_lib.py#L1408)) | Ảnh hưởng của alpha lên pool / team / competition |

Mọi hàm GET có polling đều xử lý header `Retry-After`: nếu có thì `time.sleep(float(header))` rồi gọi lại ([`ace_lib.py:437-441`, `:601-605`, `:680-686`, `:1105-1109`, `:1150-1154`, `:1404-1408`](../ACE_API__Gold_/ace_lib.py#L437-L441)).

## 2. Chi tiết các endpoint quyết định

### 2.1 `POST /simulations`

```python
simulate_response = s.post(brain_api_url + "/simulations", json=simulate_data)
```

([`ace_lib.py:355`](../ACE_API__Gold_/ace_lib.py#L355)). `simulate_data` hoặc là `dict` (single) hoặc là `list[dict]` (multi). Với SuperAlpha, `start_simulation` **nhận dict đơn** do `simulate_alpha_list_multi` chuyển hướng ([`ace_lib.py:976-980`](../ACE_API__Gold_/ace_lib.py#L976-L980)):

```python
if any(d["type"] == "SUPER" for d in alpha_list):
    logger.warning("Multi-Simulation is not supported for SuperAlphas, single concurrent simulations will be used")
    return simulate_alpha_list(s, alpha_list, limit_of_concurrent_simulations=3, ...)
```

**Hệ quả vận hành:** một batch có **một** SuperAlpha duy nhất cũng đủ làm cả batch rơi về single. `simulate_alpha_list` giới hạn concurrency `1..8`, mặc định `3` ([`ace_lib.py:915-921`](../ACE_API__Gold_/ace_lib.py#L915-L921)). Cấu trúc payload: [data-fields.md](data-fields.md) §1.

### 2.2 `GET Location` → `GET /alphas/{id}`

`simulation_progress` ([`ace_lib.py:359-420`](../ACE_API__Gold_/ace_lib.py#L359-L420)):

1. Nếu `status_code // 100 != 2` → `{"completed": False, "result": {}}`.
2. Lấy `simulate_response.headers["Location"]`.
3. Poll `GET Location`; nếu lỗi HTTP thì ngủ 30 s, tối đa 3 lần rồi `error_flag = True`.
4. Khi `headers.get("Retry-After", 0) == 0`: nếu `json().get("status", "ERROR") == "ERROR"` → lỗi; Otherwise break.
5. Lấy `alpha = json().get("alpha", 0)`; nếu `0` → thất bại; ngược lại gọi `get_simulation_result_json(s, alpha)` → `GET /alphas/{alpha}`.
6. Trả `{"completed": True, "result": <record>}`.

`get_simulation_result_json` ([`ace_lib.py:422-449`](../ACE_API__Gold_/ace_lib.py#L422-L449)) tôn trọng `retry-after` rồi `result.json()`.

### 2.3 `PATCH /alphas/{id}`

```python
response = s.patch(brain_api_url + "/alphas/" + alpha_id, json=params)
```

([`ace_lib.py:1084`](../ACE_API__Gold_/ace_lib.py#L1084)). `params` chỉ chứa các khoá không phải `_UNSET`; trong đó `selection: {"description": selection_desc}` và `combo: {"description": combo_desc}` ([`ace_lib.py:1079-1081`](../ACE_API__Gold_/ace_lib.py#L1079-L1081)). `osmosis_points` bị validate `int` và `1 <= x <= 100_000` trước khi gửi ([`ace_lib.py:1067-1071`](../ACE_API__Gold_/ace_lib.py#L1067-L1071)).

### 2.4 `GET /operators` — nguồn cú pháp chưa có trong repo

```python
df = pd.DataFrame(s.get(brain_api_url + "/operators").json())
return df.explode('scope').reset_index(drop=True)
```

([`ace_lib.py:1313-1314`](../ACE_API__Gold_/ace_lib.py#L1313-L1314)). Khác `/data-fields`, `/data-sets`: `/operators` **không** nhận `region`/`delay`/`universe`, trả **list phẳng** không có `results`, cột `scope` là list ([`all-operators.md:13-19`](../platform/catalog/all-operators.md)).

### 2.5 `OPTIONS /simulations` — nguồn schema sống

```python
settings_options = s.options(brain_api_url + '/simulations').json()['actions']['POST']['settings']['children']
```

([`ace_lib.py:1333`](../ACE_API__Gold_/ace_lib.py#L1333)). Đây là nơi lấy danh sách choice hợp lệ của `selectionHandling` và ràng buộc của `selectionLimit` cho account hiện tại.

## 3. Điểm không có trong reference

- **Không có** `POST /alphas/{id}/submit` trong `ace_lib.py` (dù tồn tại trong tài liệu ngoài — xem [`WQ_BRAIN_SUBMISSION_API_AGENT_HANDOFF.md`](../platform/external/WQ_BRAIN_SUBMISSION_API_AGENT_HANDOFF.md)).
- **Không có** endpoint riêng để liệt kê "các alpha thành phần của một SuperAlpha" hay "các SuperAlpha đã tạo".
- **Không có** endpoint riêng cho selection hoặc combo; cả hai chỉ là nội dung của payload `POST /simulations` và `PATCH /alphas/{id}`.
