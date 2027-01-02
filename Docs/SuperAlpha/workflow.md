# Quy trình làm việc với SuperAlpha qua API

Mục lục: [README.md](README.md) · [concepts.md](concepts.md) · [selection.md](selection.md) · [combo.md](combo.md) · [data-fields.md](data-fields.md) · [api-endpoints.md](api-endpoints.md) · [project-status.md](project-status.md)

Quy trình dưới đây **tái hiện đúng chuỗi hàm trong `ACE_API__Gold_`**, không thêm bước nào mà reference không có. Các bước 1, 3, 5 là nơi cần dữ liệu sống từ platform vì reference không lưu cú pháp operator hay schema choices.

## 1. Sơ đồ

```text
start_session()
   │  POST /authentication
   ▼
get_operators(s)                ──► lọc scope SELECTION / COMBO ──► viết expression
OPTIONS /simulations            ──► lấy choice selectionHandling / selectionLimit
   │
   ▼
generate_alpha(alpha_type="SUPER", selection=..., combo=..., ...)
   │
   ▼
simulate_single_alpha / simulate_alpha_list          [KHÔNG dùng simulate_alpha_list_multi]
   │  POST /simulations  →  GET Location  →  GET /alphas/{id}
   ▼
get_specified_alpha_stats(s, alpha_id, simulate_data, ...)
   │  is_stats, is_tests, pnl, stats, train, test
   ▼
set_alpha_properties(s, alpha_id, selection_desc=..., combo_desc=..., ...)
   │  PATCH /alphas/{id}
   ▼
get_check_submission(s, alpha_id)  →  /alphas/{id}/check
```

## 2. Từng bước

### Bước 1 — Xác thực và lấy contract sống

- `s = ace.start_session()` ([`ace_lib.py:152-180`](../ACE_API__Gold_/ace_lib.py#L152-L180)). `check_session_and_relogin` tự tạo session mới khi thời hạn còn < 2000 s ([`ace_lib.py:311-330`](../ACE_API__Gold_/ace_lib.py#L311-L330)).
- `ops = ace.get_operators(s)` → lọc `scope == "SELECTION"` và `scope == "COMBO"`, đọc `expression` + `description` của từng operator ([`ace_lib.py:1298-1315`](../ACE_API__Gold_/ace_lib.py#L1298-L1315)).
- `OPTIONS /simulations` → đọc `actions.POST.settings.children` để biết choice hợp lệ của `selectionHandling` và miền của `selectionLimit` ([`ace_lib.py:1333`](../ACE_API__Gold_/ace_lib.py#L1333)).

### Bước 2 — Dựng payload

```python
payload = ace.generate_alpha(
    alpha_type="SUPER",
    selection=selection_expr,
    combo=combo_expr,
    region="USA",
    universe="TOP3000",
    delay=1,
    selection_handling="POSITIVE",
    selection_limit=100,
)
```

Xem [data-fields.md](data-fields.md) §1.4 cho payload đầy đủ sinh ra. `generate_alpha` **không validate** `selection`/`combo`/`selection_handling`; nó chỉ chọn nhánh dựng dict ([`ace_lib.py:288-307`](../ACE_API__Gold_/ace_lib.py#L288-L307)).

### Bước 3 — Simulate (đường single bắt buộc)

```python
result = ace.simulate_alpha_list(s, [payload], limit_of_concurrent_simulations=3)
```

- Nếu gọi `simulate_alpha_list_multi(s, [payload, ...])` và **bất kỳ** phần tử nào có `type == "SUPER"`, hàm log warning rồi chuyển sang `simulate_alpha_list(..., limit_of_concurrent_simulations=3)` ([`ace_lib.py:976-980`](../ACE_API__Gold_/ace_lib.py#L976-L980)).
- Mỗi `simulate_single_alpha` gọi `check_session_and_relogin` → `start_simulation` → `simulation_progress`, trả `{"alpha_id": ..., "simulate_data": payload}` ([`ace_lib.py:870-897`](../ACE_API__Gold_/ace_lib.py#L870-L897)).
- `_delete_duplicates_from_result` loại trùng `alpha_id` (giữ phần tử `alpha_id is None`) ([`ace_lib.py:1009-1023`](../ACE_API__Gold_/ace_lib.py#L1009-L1023)).

### Bước 4 — Đọc kết quả

```python
stats = ace.get_specified_alpha_stats(
    s, alpha_id, simulate_data,
    get_pnl=True, get_stats=True, check_submission=True,
)
```

`get_specified_alpha_stats` ([`ace_lib.py:744-855`](../ACE_API__Gold_/ace_lib.py#L744-L855)):

- `alpha_id is None` → trả dict với mọi trường stats = `None`.
- `GET /alphas/{id}` → `is_stats` (bỏ `checks`), `is_tests` (`is.checks`), `train`, `test`.
- `get_pnl` → `/recordsets/pnl`; `get_stats` → `/recordsets/yearly-stats`; `save_*_file` → ghi file qua `helpful_functions`.
- `check_submission=True` → **thay** `is_tests` bằng `get_check_submission` rồi return sớm ([`ace_lib.py:825-836`](../ACE_API__Gold_/ace_lib.py#L825-L836)).
- Nếu `check_submission=False`: `check_self_corr` nối test `SELF_CORRELATION` (ngưỡng `0.7`, so sánh `<`), `check_prod_corr` nối `PROD_CORRELATION` (ngưỡng `0.7`, so sánh `<=`), `drop_duplicates(subset=["test"], keep="last")` ([`ace_lib.py:838-848`](../ACE_API__Gold_/ace_lib.py#L838-L848)).
- `DEFAULT_CONFIG` có tất cả 8 cờ `False` ([`ace_lib.py:100-108`](../ACE_API__Gold_/ace_lib.py#L100-L108)), nên mặc định **không** lấy PnL, yearly stats, submission check hay correlation.

### Bước 5 — Đặt thuộc tính và kiểm tra submission

```python
ace.set_alpha_properties(
    s, alpha_id,
    name="MySuperAlpha", color="PURPLE", tags=["super"],
    selection_desc="...", combo_desc="...",
)
checks = ace.get_check_submission(s, alpha_id)
```

`PATCH /alphas/{id}` nhận `selection.description` và `combo.description` tách biệt ([`ace_lib.py:1080-1081`](../ACE_API__Gold_/ace_lib.py#L1080-L1081)). `get_check_submission` polls `/alphas/{id}/check` theo `retry-after`; nếu `json().get("is", 0) == 0` thì log warning và trả DataFrame rỗng ([`ace_lib.py:682-692`](../ACE_API__Gold_/ace_lib.py#L682-L692)).

Notebook chốt nguyên tắc: **alpha không thể submit nếu bất kỳ test nào `FAIL`**; nếu simulation đã có test `FAIL` thì không cần gọi `get_check_submission` ([`how_to_use.py:494-498`](../ACE_API__Gold_/how_to_use.py#L494-L498)).

### Tuỳ chọn — Đo ảnh hưởng lên pool

`ace.performance_comparison(s, alpha_id, team_id=None, competition=None)` → `GET /{part_url}/alphas/{id}/before-and-after-performance`; mặc định `part_url = "users/self"` ([`ace_lib.py:1382-1420`](../ACE_API__Gold_/ace_lib.py#L1382-L1420)). Trả `stats`, `yearlyStats`, `PnL` (và `score` nếu có competition) ([`how_to_use.py:516-525`](../ACE_API__Gold_/how_to_use.py#L516-L525)).

## 3. Phân tích kết quả với `helpful_functions`

`prettify_result(result)` ([`helpful_functions.py:29-77`](../ACE_API__Gold_/helpful_functions.py#L29-L77)):

- Concat `is_stats` của các alpha có stats, sort `fitness` giảm dần.
- Với `type == "SUPER"`, cột `expression` là **dict** `{"selection": ..., "combo": ...}` thay vì chuỗi ([`helpful_functions.py:45-56`](../ACE_API__Gold_/helpful_functions.py#L45-L56)).
- Bỏ dòng `is_tests` có `result == "WARNING"`; pivot thành một cột kết quả mỗi `name`; bỏ cột có bất kỳ `PENDING`.
- Đổi tên cột CamelCase → snake_case (`(?<=[a-z])(?=[A-Z])` → `_`, rồi lower).

`concat_pnl`, `concat_is_tests`, `save_simulation_result`, `save_pnl`, `save_yearly_stats`, `expand_dict_columns` là các helper chung, không phân biệt `REGULAR`/`SUPER` ([`helpful_functions.py:78-180`](../ACE_API__Gold_/helpful_functions.py#L78-L180)).
