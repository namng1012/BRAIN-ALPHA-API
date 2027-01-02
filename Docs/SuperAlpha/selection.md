# Selection trong SuperAlpha

Mục lục: [README.md](README.md) · [concepts.md](concepts.md) · [combo.md](combo.md) · [data-fields.md](data-fields.md) · [api-endpoints.md](api-endpoints.md) · [workflow.md](workflow.md) · [project-status.md](project-status.md)

Nguồn: [`ace_lib.py:218-308`](../ACE_API__Gold_/ace_lib.py#L218-L308), [`ace_lib.py:1298-1315`](../ACE_API__Gold_/ace_lib.py#L1298-L1315), [`how_to_use.py:186-190`](../ACE_API__Gold_/how_to_use.py#L186-L190), [`all-operators.md:20-28`](../platform/catalog/all-operators.md).

## 1. Selection là gì

Trong contract của client, `selection` là **một chuỗi expression** bắt buộc về mặt khái niệm khi `alpha_type="SUPER"` (cùng với `combo`), nằm ở **top-level** của payload:

```python
"selection": selection,
```

([`ace_lib.py:303`](../ACE_API__Gold_/ace_lib.py#L303)).

Vai trò được nêu trong docstring: *"The selection expression for super alphas"* ([`ace_lib.py:245`](../ACE_API__Gold_/ace_lib.py#L245)); scope operator tương ứng là `SELECTION`: *"operator you can use in SuperAlpha Selection Expression"* ([`how_to_use.py:188`](../ACE_API__Gold_/how_to_use.py#L188)).

**Selection = tầng chọn tập alpha thành phần** trước khi combo ghép chúng. Đây là cách đọc duy nhất nhất quán với tên `selection`, với hai tham số `selectionHandling` / `selectionLimit` đi kèm, và với việc tách riêng scope `SELECTION` khỏi `COMBO`. Reference **không** định nghĩa cú pháp của selection expression; cú pháp nằm ở metadata của từng operator do `GET /operators` trả về.

## 2. Hai tham số điều khiển selection

Cả hai nằm **trong `settings`**, chỉ được thêm vào khi `alpha_type == "SUPER"` ([`ace_lib.py:294-304`](../ACE_API__Gold_/ace_lib.py#L294-L304)):

| Tham số Python | Khoá payload | Kiểu / mặc định | Ý nghĩa theo docstring |
|---|---|---|---|
| `selection_handling` | `selectionHandling` | `str`, `"POSITIVE"` | *"The selection handling method for super alphas"* ([`ace_lib.py:233`, `:259`](../ACE_API__Gold_/ace_lib.py#L233)) |
| `selection_limit` | `selectionLimit` | `int`, `100` | *"The selection limit for super alphas"* ([`ace_lib.py:234`, `:260`](../ACE_API__Gold_/ace_lib.py#L234)) |

Tên `"POSITIVE"` gợi ý chế độ xử lý theo dấu / hướng của tín hiệu chọn, nhưng **reference không liệt kê các giá trị hợp lệ khác** và không giải thích thuật toán. Schema sống `OPTIONS /simulations` (đã được project dùng để kiểm tra settings, [`ace-simulation.md:183`](../platform/api/ace-simulation.md#L183)) là nguồn duy nhất để lấy danh sách choice thực tế của `selectionHandling` và khoảng giá trị của `selectionLimit`; `generate_alpha` không validate hai giá trị này.

Trong payload `REGULAR` của project, cả hai **bị bỏ ra** vì schema đánh dấu `required: true` nhưng platform vẫn chấp nhận payload REGULAR thiếu chúng (HTTP 201, đã đo — [`ace-simulation.md:253`](../platform/api/ace-simulation.md#L253)). Nghĩa là hai khoá này **thuộc riêng nhánh SUPER**.

## 3. Tập operator `SELECTION`

`GET /operators` trả về một **list phẳng** (không có vỏ `results`), mỗi operator có cột `scope` dạng **list**; `get_operators()` explode cột này thành một dòng cho mỗi scope ([`ace_lib.py:1298-1315`](../ACE_API__Gold_/ace_lib.py#L1298-L1315)):

```python
df = pd.DataFrame(s.get(brain_api_url + "/operators").json())
return df.explode('scope').reset_index(drop=True)
```

Số đo trực tiếp ngày **2026-10-23** ([`all-operators.md:20-28`](../platform/catalog/all-operators.md), [`../Diary/code-technique.md:350`](../../Diary/code-technique.md#L350)):

| Scope | Số operator | Dùng cho |
|---|---|---|
| `COMBO` | 101 | Combo expression |
| `REGULAR` | 84 | Alpha expression thường |
| `SELECTION` | **27** | Selection expression |

Tổng sau explode: 212 dòng / 103 operator distinct. Một operator có thể thuộc nhiều scope.

Hai tên được ghi nhận là **SELECTION-only** trong lần đo đó: `in`, `universe_size` ([`../Diary/code-technique.md:350`](../../Diary/code-technique.md#L350)). Danh sách đầy đủ 27 operator **không được lưu trong repo** (`cache/operators.csv` chỉ chứa 84 operator `REGULAR`, [`all-operators.md:3`](../platform/catalog/all-operators.md)) — phải gọi lại `GET /operators` để lấy.

### 3.1 Cách khai thác danh sách thật

```python
ops = ace.get_operators(s)
selection_ops = ops[ops["scope"] == "SELECTION"]
```

Các cột của `/operators` theo cách reference dùng: `scope`, `category`, `expression`, `description` (xem [`all-operators.md:36-60`](../platform/catalog/all-operators.md) cho ví dụ cấu trúc record). Trường `expression` mô tả cú pháp của operator — đây là nguồn để viết selection expression hợp lệ, **không đoán từ tên**.

## 4. Những gì chưa được xác nhận về selection

Reference implementation không trả lời các câu sau; không được viết thành sự thật:

1. Selection lọc trên **tập alpha nào** (alpha đã submit của user, alpha trong pool/competition, hay alpha đang tồn tại trong cùng simulation)?
2. `selectionHandling = "POSITIVE"` có các giá trị nào khác (`NEGATIVE`, `BOTH`, …) và tác động của từng giá trị?
3. `selectionLimit = 100` là giới hạn số alpha giữ lại, số combo sinh ra, hay tham số khác?
4. Selection expression có trả về rank/score hay boolean mask, và `selectionHandling` kết hợp với output đó thế nào?
5. Có ràng buộc `region`/`universe`/`delay` giữa các alpha thành phần không (đặc biệt khi SuperAlpha **không** chạy multi-simulation)?

Xem thêm [open-questions.md](open-questions.md).
