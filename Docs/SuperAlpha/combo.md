# Combo trong SuperAlpha

Mục lục: [README.md](README.md) · [concepts.md](concepts.md) · [selection.md](selection.md) · [data-fields.md](data-fields.md) · [api-endpoints.md](api-endpoints.md) · [workflow.md](workflow.md) · [project-status.md](project-status.md)

Nguồn: [`ace_lib.py:218-308`](../ACE_API__Gold_/ace_lib.py#L218-L308), [`ace_lib.py:1030-1084`](../ACE_API__Gold_/ace_lib.py#L1030-L1084), [`how_to_use.py:186-190`](../ACE_API__Gold_/how_to_use.py#L186-L190), [`all-operators.md:20-28`](../platform/catalog/all-operators.md).

## 1. Combo là gì

`combo` là **chuỗi expression** ở top-level của payload `type="SUPER"`, song song với `selection` ([`ace_lib.py:302`](../ACE_API__Gold_/ace_lib.py#L302)):

```python
elif alpha_type == "SUPER":
    simulation_data = {
        "type": alpha_type,
        "settings": {**settings, "selectionHandling": selection_handling,
                     "selectionLimit": selection_limit},
        "combo": combo,
        "selection": selection,
    }
```

Docstring: *"The combo expression for super alphas"* ([`ace_lib.py:246`](../ACE_API__Gold_/ace_lib.py#L246)); scope tương ứng `COMBO`: *"operator you can use in SuperAlpha Combo Expression"* ([`how_to_use.py:189`](../ACE_API__Gold_/how_to_use.py#L189)).

**Combo = tầng ghép tập alpha đã chọn thành một tín hiệu / một alpha duy nhất.** Khác với `selection` có hai khoá điều khiển trong `settings`, `combo` **không có tham số phụ** trong `generate_alpha` — mọi quy tắc ghép (trọng số, tổ hợp, chuẩn hoá) nếu có phải được thể hiện bằng operator trong chính chuỗi `combo`.

## 2. Tập operator `COMBO`

Đo ngày **2026-10-23** ([`all-operators.md:22-26`](../platform/catalog/all-operators.md)): scope `COMBO` có **101 operator** — lớn hơn cả `REGULAR` (84) và `SELECTION` (27). Sau `explode("scope")` có 212 dòng / 103 operator distinct, nên phần lớn operator thuộc nhiều scope.

Ví dụ tên được ghi nhận là COMBO-only trong cùng lần đo ([`../Diary/code-technique.md:350`](../../Diary/code-technique.md#L350)):

- `generate_stats`
- `reduce_*` (họ operator dạng reduce)
- `combo_a`
- `self_corr`

`cache/operators.csv` của project **chỉ chứa 84 operator `REGULAR`** ([`all-operators.md:3`](../platform/catalog/all-operators.md)); không có danh sách 101 operator `COMBO` trong repo. Cách lấy thật:

```python
ops = ace.get_operators(s)
combo_ops = ops[ops["scope"] == "COMBO"]
```

Cột `expression` của mỗi operator là nguồn cú pháp; không suy đoán cú pháp từ tên.

## 3. Hai nhầm lẫn cần tránh

1. **`COMBO` scope ≠ `combo` payload của một custom expression discharging.** Ở đây `combo` là một field của payload simulation (`super alpha`), không phải hàm ghép tuỳ ý của project.
2. **Operator `self_corr` (scope `COMBO`) ≠ endpoint `/alphas/{id}/correlations/self`.** Endpoint trả về bảng self-correlation của alpha đã sim (`get_self_corr`, [`ace_lib.py:587-622`](../ACE_API__Gold_/ace_lib.py#L587-L622)); operator `self_corr` thuộc ngôn ngữ expression của tầng combo. Reference không kết nối hai cái này.

## 4. Cơ chế ghép: cái gì biết, cái gì không

| Câu hỏi | Trạng thái trong reference |
|---|---|
| Combo có nhận output của selection làm input không? | **Suy luận có tính nhất quán cao** (hai trường cùng payload, tách scope), nhưng không có tài liệu xác nhận dạng dữ liệu truyền giữa hai tầng |
| Có trọng số hoá / equal weight / inverse volatility / mean-variance không? | **Không có bằng chứng.** Reference không chứa bất kỳ công thức hay hệ số nào |
| Có tối ưu danh mục (Markowitz, risk parity, tree-based) không? | **Không có bằng chứng.** Không được trình bày như tính năng của BRAIN |
| Cú pháp của `combo_a`, `reduce_*`, `generate_stats` | **Chưa có** — cần đọc `expression` + `description` từ `GET /operators` |
| `combo.description` dùng để làm gì | Lưu mô tả người dùng qua `PATCH /alphas/{id}`, cùng cơ chế với `selection.description` ([`ace_lib.py:1080-1081`](../ACE_API__Gold_/ace_lib.py#L1080-L1081)) |

Vì vậy mọi mô tả về "combination methods, weighting, aggregation, portfolio construction" đều phải ghi rõ là **giả thuyết cần kiểm chứng bằng catalog operator và simulation thật**, không phải đặc tả API. Xem [open-questions.md](open-questions.md).

## 5. Kết quả của một combo

Combo **không tạo ra nhiều alpha**: nó tạo ra một `alpha_id` duy nhất (cùng đường poll `Location` → `alpha` → `GET /alphas/{id}` như REGULAR, [`ace_lib.py:359-420`](../ACE_API__Gold_/ace_lib.py#L359-L420)). Từ `alpha_id` đó, mọi chỉ số và test đều đọc được bằng endpoint chung:

- `is` stats + `is.checks`, `train`, `test`: `GET /alphas/{id}` ([`ace_lib.py:788-816`](../ACE_API__Gold_/ace_lib.py#L788-L816))
- PnL / yearly stats: `/recordsets/pnl`, `/recordsets/daily-pnl`, `/recordsets/yearly-stats` ([`ace_lib.py:1107`, `:1152`](../ACE_API__Gold_/ace_lib.py#L1107))
- Submission check: `GET /alphas/{id}/check` ([`ace_lib.py:682`](../ACE_API__Gold_/ace_lib.py#L682))

Trong `prettify_result`, khi `simulate_data["type"] == "SUPER"`, cột `expression` được điền bằng **dict `{"selection": ..., "combo": ...}`** thay vì chuỗi `regular` ([`helpful_functions.py:45-56`](../ACE_API__Gold_/helpful_functions.py#L45-L56)). Đây là chi tiết quan trọng nếu phân tích kết quả simulation của SuperAlpha bằng helper của reference.
