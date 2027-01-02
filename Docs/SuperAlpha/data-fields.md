# Trường dữ liệu của SuperAlpha

Mục lục: [README.md](README.md) · [concepts.md](concepts.md) · [selection.md](selection.md) · [combo.md](combo.md) · [api-endpoints.md](api-endpoints.md) · [workflow.md](workflow.md) · [project-status.md](project-status.md)

Nguồn: [`ace_lib.py`](../ACE_API__Gold_/ace_lib.py), [`helpful_functions.py`](../ACE_API__Gold_/helpful_functions.py), [`how_to_use.py`](../ACE_API__Gold_/how_to_use.py), [`ace-simulation.md`](../platform/api/ace-simulation.md).

## 1. Payload `POST /simulations` — `generate_alpha`

Chữ ký đầy đủ tại [`ace_lib.py:218-236`](../ACE_API__Gold_/ace_lib.py#L218-L236). Bảng dưới gồm **mọi tham số** mà reference dùng để dựng payload, kèm nguồn giá trị.

### 1.1 Top-level

| Khoá | Kiểu / mặc định | `REGULAR` | `SUPER` | Nguồn |
|---|---|---|---|---|
| `type` | `"REGULAR"` \| `"SUPER"` | `"REGULAR"` | `"SUPER"` | [`ace_lib.py:221`, `:289`, `:295`](../ACE_API__Gold_/ace_lib.py#L221) |
| `settings` | dict | 16 khoá | 16 khoá + 2 khoá selection | [`ace_lib.py:271-303`](../ACE_API__Gold_/ace_lib.py#L271-L303) |
| `regular` | `str \| None` | có | **không có** | [`ace_lib.py:291`](../ACE_API__Gold_/ace_lib.py#L291) |
| `selection` | `str \| None` | **không có** | có | [`ace_lib.py:303`](../ACE_API__Gold_/ace_lib.py#L303) |
| `combo` | `str \| None` | **không có** | có | [`ace_lib.py:302`](../ACE_API__Gold_/ace_lib.py#L302) |

Nếu `alpha_type` không phải một trong hai giá trị trên, hàm log lỗi và trả `{}` ([`ace_lib.py:305-307`](../ACE_API__Gold_/ace_lib.py#L305-L307)).

### 1.2 `settings` chung (16 khoá)

| Khoá payload | Tham số Python | Mặc định | Ghi chú / nguồn |
|---|---|---|---|
| `instrumentType` | cố định | `"EQUITY"` | [`ace_lib.py:272`](../ACE_API__Gold_/ace_lib.py#L272) |
| `region` | `region` | `"USA"` | [`ace_lib.py:273`](../ACE_API__Gold_/ace_lib.py#L273) |
| `universe` | `universe` | `"TOP3000"` | [`ace_lib.py:274`](../ACE_API__Gold_/ace_lib.py#L274) |
| `delay` | `delay: Literal[0, 1]` | `1` | [`ace_lib.py:225`, `:275`](../ACE_API__Gold_/ace_lib.py#L225) |
| `decay` | `decay: int` | `0` | [`ace_lib.py:226`, `:276`](../ACE_API__Gold_/ace_lib.py#L276) |
| `neutralization` | `neutralization: str` | `"INDUSTRY"` | [`ace_lib.py:227`, `:277`](../ACE_API__Gold_/ace_lib.py#L277) |
| `truncation` | `truncation: float` | `0.08` | [`ace_lib.py:228`, `:278`](../ACE_API__Gold_/ace_lib.py#L278) |
| `pasteurization` | `pasteurization: Literal["ON","OFF"]` | `"ON"` | [`ace_lib.py:229`, `:279`](../ACE_API__Gold_/ace_lib.py#L279) |
| `testPeriod` | `test_period: str` | `"P0Y0M0D"` | [`ace_lib.py:230`, `:280`](../ACE_API__Gold_/ace_lib.py#L280) |
| `unitHandling` | `unit_handling: Literal["VERIFY"]` | `"VERIFY"` | [`ace_lib.py:231`, `:281`](../ACE_API__Gold_/ace_lib.py#L281) |
| `nanHandling` | `nan_handling: Literal["ON","OFF"]` | `"OFF"` | [`ace_lib.py:231`, `:282`](../ACE_API__Gold_/ace_lib.py#L231) |
| `maxTrade` | `max_trade: Literal["ON","OFF"]` | `"OFF"` | [`ace_lib.py:232`, `:283`](../ACE_API__Gold_/ace_lib.py#L232) |
| `language` | cố định | `"FASTEXPR"` | [`ace_lib.py:284`](../ACE_API__Gold_/ace_lib.py#L284) |
| `visualization` | `visualization: bool` | `False` | [`ace_lib.py:235`, `:285`](../ACE_API__Gold_/ace_lib.py#L235) |
| `simulationMode` | `simulation_mode: Literal["FULL","QUICK"]` | `"FULL"` | [`ace_lib.py:236`, `:286`](../ACE_API__Gold_/ace_lib.py#L236) |

Schema sống `OPTIONS /simulations` publish **21 setting**, trong đó **16 required** ([`ace-simulation.md:182-183`](../platform/api/ace-simulation.md#L182-L183)). Năm setting còn lại (`componentActivation`, `maxPosition`, `lookback`, `selectionHandling`, `selectionLimit`) là optional hoặc riêng SUPER; chi tiết tại [`ace-simulation.md:181-255`](../platform/api/ace-simulation.md#L181-L255).

### 1.3 `settings` riêng `SUPER` (2 khoá)

| Khoá payload | Tham số Python | Kiểu / mặc định | Nguồn |
|---|---|---|---|
| `selectionHandling` | `selection_handling: str` | `"POSITIVE"` | [`ace_lib.py:233`, `:299`](../ACE_API__Gold_/ace_lib.py#L233) |
| `selectionLimit` | `selection_limit: int` | `100` | [`ace_lib.py:234`, `:300`](../ACE_API__Gold_/ace_lib.py#L234) |

Mặc dù schema đánh dấu hai khoá này `required`, project đã đo `POST /simulations` với payload `REGULAR` **không có** hai khoá vẫn trả **201** ([`ace-simulation.md:251-253`](../platform/api/ace-simulation.md#L251-L253)). Với `SUPER`, `generate_alpha` luôn thêm cả hai.

### 1.4 Ví dụ payload hoàn chỉnh (suy từ `generate_alpha`)

```python
{
    "type": "SUPER",
    "settings": {
        "instrumentType": "EQUITY",
        "region": "USA",
        "universe": "TOP3000",
        "delay": 1,
        "decay": 0,
        "neutralization": "INDUSTRY",
        "truncation": 0.08,
        "pasteurization": "ON",
        "testPeriod": "P0Y0M0D",
        "unitHandling": "VERIFY",
        "nanHandling": "OFF",
        "maxTrade": "OFF",
        "language": "FASTEXPR",
        "visualization": False,
        "simulationMode": "FULL",
        "selectionHandling": "POSITIVE",
        "selectionLimit": 100,
    },
    "selection": "<SELECTION expression>",
    "combo": "<COMBO expression>",
}
```

> Đây là khung payload do `generate_alpha` dựng; **không có ví dụ expression `selection`/`combo` cụ thể nào trong `ACE_API__Gold_`**. Mọi chuỗi cụ thể phải lấy cú pháp từ `GET /operators`.

## 2. Response và kết quả đo

`simulation_progress` poll URL trong header `Location` cho tới khi `Retry-After == 0`, lấy `json()["alpha"]` rồi gọi `GET /alphas/{alpha_id}` ([`ace_lib.py:359-420`](../ACE_API__Gold_/ace_lib.py#L359-L420)). Cấu trúc record được client đọc tại [`ace_lib.py:788-816`](../ACE_API__Gold_/ace_lib.py#L788-L816):

| Trường | Kiểu / cấu trúc | Cách client dùng |
|---|---|---|
| `id` | `str` (`alpha_id`) | khoá định danh |
| `settings.region` | `str` | lấy region khi lưu PnL / yearly stats |
| `is` | dict | bỏ khoá `checks` → `is_stats` (1 dòng) |
| `is.checks` | list[dict] | `is_tests`: `name`, `limit`, `result`, `value`, `date` |
| `train`, `test` | dict | trả thẳng trong result dict |
| `pnl` | DataFrame | `/recordsets/pnl` hoặc `/recordsets/daily-pnl` ([`ace_lib.py:1107`](../ACE_API__Gold_/ace_lib.py#L1107)) |
| `yearly-stats` | DataFrame | `/recordsets/yearly-stats` ([`ace_lib.py:1152`](../ACE_API__Gold_/ace_lib.py#L1152)) |

`is_stats` là dict các metric phẳng (ví dụ `sharpe`, `fitness`, `turnover` — đo thực tế tại [`ace-simulation.md:267`](../platform/api/ace-simulation.md#L267)). `is_tests` là bảng check với `result` ∈ `PASS` / `FAIL` / `PENDING` / `WARNING` ([`how_to_use.py:488-493`](../ACE_API__Gold_/how_to_use.py#L488-L493)); `prettify_result` bỏ dòng `WARNING` và bỏ cột có bất kỳ `PENDING` nào ([`helpful_functions.py:63-74`](../ACE_API__Gold_/helpful_functions.py#L63-L74)).

Kết quả tổng hợp của `get_specified_alpha_stats` ([`ace_lib.py:825-860`](../ACE_API__Gold_/ace_lib.py#L825-L860)):

```python
{"alpha_id", "simulate_data", "is_stats", "pnl", "stats", "is_tests", "train", "test"}
```

**Chi tiết dễ mất:** với `SUPER`, `simulate_data` mang `{"type", "settings", "selection", "combo"}` (xem [`helpful_functions.py:45-56`](../ACE_API__Gold_/helpful_functions.py#L45-L56)). Nhưng `simulate_multi_alpha` rút gọn `simulate_data` chỉ còn `regular` ([`ace_lib.py:729-739`](../ACE_API__Gold_/ace_lib.py#L729-L739), [`Brain-Instruction-Code.md:291`](../platform/api/Brain-Instruction-Code.md#L291)) — may là SuperAlpha không đi nhánh multi.

## 3. Properties qua `PATCH /alphas/{id}`

Chữ ký tại [`ace_lib.py:1030-1039`](../ACE_API__Gold_/ace_lib.py#L1030-L1039); ánh xạ sang JSON tại [`ace_lib.py:1073-1084`](../ACE_API__Gold_/ace_lib.py#L1073-L1084):

| Tham số | Khoá PATCH | Kiểu / ràng buộc |
|---|---|---|
| `name` | `name` | `str` |
| `color` | `color` | `str` |
| `category` | `category` | 8 giá trị: `PRICE_REVERSION`, `PRICE_MOMENTUM`, `VOLUME`, `FUNDAMENTAL`, `ANALYST`, `PRICE_VOLUME`, `RELATION`, `SENTIMENT` ([`Brain-Instruction-Code.md:19`](../platform/api/Brain-Instruction-Code.md#L19)) |
| `tags` | `tags` | `list[str]`; `[]` xoá tags |
| `osmosis_points` | `osmosisPoints` | `int` 1..100_000, validate kiểu + khoảng ([`ace_lib.py:1067-1071`](../ACE_API__Gold_/ace_lib.py#L1067-L1071)) |
| `regular_desc` | `regular.description` | mô tả regular alpha |
| `selection_desc` | `selection.description` | **mô tả tầng selection của SuperAlpha** |
| `combo_desc` | `combo.description` | **mô tả tầng combo của SuperAlpha** |

Dùng sentinel `_UNSET` để phân biệt "không truyền" (giữ nguyên) với `None` (xoá thuộc tính) ([`ace_lib.py:1049-1062`](../ACE_API__Gold_/ace_lib.py#L1049-L1062), [`Brain-Instruction-Code.md:17`](../platform/api/Brain-Instruction-Code.md#L17)).

`how_to_use.py` xác nhận hàm này áp dụng cho cả Alpha và SuperAlpha: *"set name, color, tag, descriprion to your Alpha or SuperAlpha"*, với `selection_desc` / `combo_desc` trong ví dụ chú thích ([`how_to_use.py:530-541`](../ACE_API__Gold_/how_to_use.py#L530-L541)).

## 4. Trường của `/operators` — nguồn cú pháp `SELECTION` / `COMBO`

`get_operators()` explode cột `scope` ([`ace_lib.py:1313`](../ACE_API__Gold_/ace_lib.py#L1313)). Các cột được dùng trong reference và docs: `scope` (list), `category`, `expression`, `description`; Contract cụ thể của từng operator nằm ở `expression` + `description` do API trả. Lọc:

```python
ops[ops["scope"] == "SELECTION"]   # 27 operator (đo 2026-10-23)
ops[ops["scope"] == "COMBO"]       # 101 operator (đo cùng ngày)
ops[ops["scope"] == "REGULAR"]     # 84 operator
```

Xem [`all-operators.md:13-28`](../platform/catalog/all-operators.md) và [selection.md](selection.md) §3, [combo.md](combo.md) §2.

## 5. Trường kiểm tra submission và tương quan

Dùng chung cho mọi `alpha_id`, kể cả SuperAlpha:

| Endpoint | Hàm | Trả về |
|---|---|---|
| `GET /alphas/{id}/check` | `get_check_submission` ([`ace_lib.py:666-692`](../ACE_API__Gold_/ace_lib.py#L666-L692)) | `is.checks` → `date`, `limit`, `name`, `result`, `value`, `alpha_id` |
| `GET /alphas/{id}/correlations/self` | `get_self_corr` ([`ace_lib.py:587-622`](../ACE_API__Gold_/ace_lib.py#L587-L622)) | `records`, `schema.properties[].name`, `max`, `min`, + `alpha_max_self_corr`, `alpha_min_self_corr` |
| `GET /alphas/{id}/correlations/prod` | `get_prod_corr` ([`ace_lib.py:530-543`](../ACE_API__Gold_/ace_lib.py#L530-L543)) | `records`, `max`, `min`, + `alpha_max_prod_corr`, `alpha_min_prod_corr` |
| `GET /{users/self\|teams/{id}\|competitions/{id}}/alphas/{id}/before-and-after-performance` | `performance_comparison` ([`ace_lib.py:1382-1420`](../ACE_API__Gold_/ace_lib.py#L1382-L1420)) | `stats`, `yearlyStats`, `PnL`, có thể `score` |

Ngưỡng trong `check_self_corr_test` và `check_prod_corr_test` mặc định `0.7`; khác biệt biên: self dùng `<`, prod dùng `<=` ([`Brain-Instruction-Code.md:597-599`](../platform/api/Brain-Instruction-Code.md#L597-L599)).
