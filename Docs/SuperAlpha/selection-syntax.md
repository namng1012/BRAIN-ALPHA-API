# Selection mechanics, cú pháp và recipes

Mục lục: [README.md](README.md) · [concepts.md](concepts.md) · [selection-variables.md](selection-variables.md) · [combo-data.md](combo-data.md) · [combo-recipes.md](combo-recipes.md) · [operators.md](operators.md) · [api-contract.md](api-contract.md) · [research-protocol.md](research-protocol.md) · [project-status.md](project-status.md)

Nguồn: [`WorldQuant_BRAIN_SuperAlpha_Reference.md`](../../WorldQuant_BRAIN_SuperAlpha_Reference.md) §3 (`102-123`), §5 (`214-282`), §8.1 (`515-525`). Mức tin cậy: `MIRROR` cho Handling/limit/recipe từ tài liệu BRAIN; `RESEARCH / PROBE` cho recipe tự thiết kế; **chưa có expression nào chạy live**.

## 1. Cơ chế Selection

Selection DSL là **query/scoring language trên metadata của Alpha**. Kết quả là **membership nhị phân** (chọn hoặc không); **điểm Selection không được mặc định là Combo weight**.

### 1.1 Handling — bảng eligibility `[MIRROR]`

| Giá trị expression | Positive | Non-Zero | Non-NaN |
|---:|:---:|:---:|:---:|
| `3` | chọn | chọn | chọn |
| `0` | loại | loại | chọn |
| `-3` | loại | chọn | chọn |
| `NaN` | loại | loại | loại |
| `±Infinity` | probe cụ thể | probe cụ thể | được tài liệu nêu là giữ |

Bảng mô tả **eligible trước top-N**, **không bảo đảm** được chọn cuối cùng. Sort **giảm dần**, không phải absolute score. `True = 1`, `False = 0`. Với `Non-NaN` phải **chủ động output `nan`** khi fail gate.

> Ba enum value ở đây là ngữ nghĩa từ bảng Handling; `generate_alpha` trong `ace_lib.py:233` chỉ có mặc định `"POSITIVE"`. Tên API keyexact của `Non-Zero` / `Non-NaN` phải lấy từ `OPTIONS /simulations`.

### 1.2 `selectionLimit` và resource cap `[MIRROR]`

- Snapshot ghi `selectionLimit` **tối thiểu 10** — lower bound của setting, **không chứng minh** min số component cần submit. Max limit chưa xác minh.
- Snapshot ghi cap **8,000 operators** cho tổng hợp các component; nếu vượt, simulator có thể **bỏ bớt component và trả warning** thay vì lỗi. Exact accounting và cap hiện tại cần kiểm tra.
- Ít Alpha eligible hơn limit → pool thực tế nhỏ hơn limit. Tie-break, pool empty, min actual selected **chưa xác minh**.
- Để lặp lại được: lưu **ID, score, order, operator count và pool snapshot**, không chỉ expression. Cùng Selection có thể chọn tập khác khi có Alpha mới, metadata/permission đổi hoặc IS rolling.

## 2. Cú pháp

```c
// Cú pháp minh họa; comment support phải probe trước khi sinh tự động.
score = min(long_count, short_count);
if_else(turnover < 0.25, score, nan)
```

Tài liệu minh họa: assignment `x = ...;`, final expression, string literal có dấu nháy, số decimal, `nan`, `==`, `>`, `<`, `>=`, `<=`, `&&`, `||`, hàm logic và arithmetic. Cú pháp `!=`, `!`, ternary, comment, escaped string, precedence đầy đủ **đối chiếu Fast Expression parser**; khi chưa chắc dùng `not(equal(...))` hoặc `if_else`. **Không giả định** Python `and`/`or`, list comprehension, SQL, short-circuit Boolean hay lazy `if_else` để né chia 0.

```text
Selection := scalar expression | assignments + scalar expression
Membership := in(collection, "exact_identifier")
Gate := numeric Boolean or if_else(Boolean, score, nan)
Score := metadata scalar / arithmetic / logical transformation
```

Đây là abstraction để thiết kế parser, **không phải EBNF chính thức**. `rank()` và `ts_*` **không nằm** trong Selection appendix. Arithmetic aliases (`+`, `-`, `*`, `/`, `-x`) theo Fast Expression; `^`, `!=`, `!`, `?:` cần xác nhận riêng trong Selection scope.

### 2.1 `in` và `universe_size` `[MIRROR / probe]`

```c
in(datasets, "model26")
in(tags, "my_family")
in(datacategories, "analyst")
universe_size(universe)
```

`in` là membership trên collection metadata, **không phải substring search** được xác nhận. `TOP3000 → 3000` theo quy ước tài liệu; **không suy ra** `MINVOL1M → 1,000,000` instruments — special universe phải probe. Danh sách dataset ID xem [selection-variables.md](selection-variables.md) §5.

## 3. Recipes S00–S15

Tất cả là minh họa chưa chạy; threshold không phải submission rule; Boolean filter tạo nhiều điểm bằng nhau, không có quota mỗi family.

| ID | Expression | Handling | Mục đích |
|---|---|---|---|
| S00 | `1` | Positive | Baseline, tie-break phải quan sát |
| S01 | `turnover < 0.20` | Positive | Gate turnover |
| S02 | `-turnover` | Non-Zero | Ưu tiên turnover thấp khác 0 |
| S03 | `if_else(turnover > 0, -turnover, nan)` | Non-NaN | Explicit missing gate |
| S04 | `min(long_count,short_count)` | Positive | Breadth của phía yếu |
| S05 | `in(tags,"family_value")` | Positive | Chọn theo family tag |
| S06 | `in(datafields,"returns")` | Positive | Chọn Alpha có field cụ thể |
| S07 | `in(datasets,"analyst6")` | Positive | Chọn Alpha theo dataset ID |
| S08 | `in(datacategories,"analyst") && not(in(datacategories,"pv"))` | Positive | Analyst không có PV |
| S09 | `in(classifications,"POWER_POOL")` | Positive | Chọn classification |
| S10 | `dataset_count == 1` | Positive | Single dataset metadata |
| S11 | `os_start_date <= "2023-12-31"` | Positive | Cohort OS cũ; ngày minh họa |
| S12 | `self_correlation < 0.6 && prod_correlation < 0.6` | Positive | Lọc correlation metadata |
| S13 | `universe_size(universe) >= 2000` | Positive | Universe size gốc; special probe |
| S14 | `or(name == "A", name == "B")` | Positive | Match tên chính xác; không suy unique |
| S15 | `operator_count <= 10` | Positive | Budget đơn giản |

## 4. Recipes nâng cao

**Breadth + turnover** — ưu tiên đủ cả long và short, Normalized theo universe gốc `[RESEARCH / PROBE]`:

```c
breadth = min(long_count, short_count) / universe_size(universe);
if_else(turnover < 0.25, breadth, nan)
```

Handling `Non-NaN`; probe denominator và missing. Nếu special universe không map thành số hợp lệ, dùng gate riêng hoặc bỏ normalization — **không bịa size**.

**Pool đa dạng** — OR mở rộng candidate, **không bảo đảm balanced quotas**:

```c
eligible = in(tags,"family_value") || in(tags,"family_revision");
if_else(eligible, min(long_count,short_count), nan)
```

**Selection dựa trên nhiều author** — chỉ khi entitlement và point-in-time semantics rõ:

```c
if_else(author_tenure > 365 && author_activity > 0.5, author_fitness, nan)
```

Không dùng author fields để suy đoán danh tính/access ngoài quyền; không optimize author metrics chỉ vì tăng IS Sharpe.

## 5. Checklist khi sinh Selection expression

1. Mọi identifier nằm trong whitelist [selection-variables.md](selection-variables.md) §1–§2 (không tự thêm `sharpe`, `region`, `alpha_id`, …).
2. Mọi hàm nằm trong scope `SELECTION` [operators.md](operators.md).
3. Output là scalar số/Boolean; gate `Non-NaN` tự output `nan` khi fail.
4. Handling khớp miền giá trị của expression (âm → `Non-Zero`, có `nan` → `Non-NaN`).
5. `selectionLimit` trong miền `OPTIONS /simulations`; ước lượng resource cap 8,000 trước khi gửi.
6. Lưu snapshot pool + selected IDs + score + order để tái lập (xem [research-protocol.md](research-protocol.md) §3).
