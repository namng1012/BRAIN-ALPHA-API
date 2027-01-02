# Câu hỏi còn mở về SuperAlpha

Mục lục: [README.md](README.md) · [concepts.md](concepts.md) · [selection.md](selection.md) · [combo.md](combo.md) · [data-fields.md](data-fields.md) · [api-endpoints.md](api-endpoints.md) · [workflow.md](workflow.md) · [project-status.md](project-status.md)

Tài liệu này ghi **những gì `Docs/ACE_API__Gold_` không trả lời được**. Không được coi là tính năng đã xác nhận của BRAIN.

## 1. Về khái niệm và eligibility

1. SuperAlpha bắt buộc phải được xây từ **những alpha đã submitted / qualified**, hay có thể chọn từ tập alpha đang simulate / chưa submit?
2. Có cần tối thiểu bao nhiêu alpha thành phần? `selectionLimit = 100` là trần số lượng thành phần, số tổ hợp, hay tham số khác?
3. Điều kiện submission của SuperAlpha có khác `REGULAR` không (ngưỡng Sharpe/Fitness/turnover, self-correlation, prod-correlation, correlation với chính các leg)?
4. Một SuperAlpha có thể được dùng lại làm thành phần của SuperAlpha khác không?

## 2. Về `selection`

5. Danh sách **27 operator scope `SELECTION`** là gì, cú pháp `expression` và ý nghĩa từng operator? (`cache/operators.csv` của project chỉ có 84 `REGULAR`; phải gọi `GET /operators` để lấy.)
6. Giá trị hợp lệ của `selectionHandling` là gì ngoài `"POSITIVE"` mặc định? Ý nghĩa từng giá trị?
7. `selectionLimit` giới hạn cái gì chính xác và miền giá trị cho phép?
8. Selection expression trả về dạng gì (boolean mask, rank, score, danh sách ID) và tương tác với `selectionHandling` thế nào?
9. Có ràng buộc scope (region, universe, delay) giữa các alpha thành phần không?

## 3. Về `combo`

10. Danh sách **101 operator scope `COMBO`** là gì, cú pháp và ngữ nghĩa của `generate_stats`, `reduce_*`, `combo_a`, `self_corr`, …?
11. Combo có sử dụng trọng số không? Nếu có, trọng số đến từ operator, từ metrics của selection, hay từ tối ưu hoá nội bộ của platform?
12. Có cơ chế nào tương đương equal weighting / inverse volatility / mean-variance / risk parity / tree-based combination không, hay hoàn toàn do người dùng viết bằng operator `COMBO`?
13. Dữ liệu gì đi từ `selection` sang `combo` (danh sách alpha ID, PnL matrix, position matrix, hay stats)?
14. Operator `self_corr` trong scope `COMBO` khác thế nào với endpoint `/alphas/{id}/correlations/self`?

## 4. Về vận hành API

15. `POST /simulations` với `type="SUPER"` trả HTTP status nào, và có field response nào riêng không? (Reference chỉ cho thấy đường poll dùng chung.)
16. Vì sao `simulate_alpha_list_multi` từ chối mọi batch chứa `SUPER` — giới hạn là ở platform hay chỉ ở client reference? (Project đã ghi nhận đây là giới hạn platform tại [`Brain-Instruction-Code.md:321`](../platform/api/Brain-Instruction-Code.md#L321).)
17. `POST /alphas/{id}/submit` có payload/phản hồi riêng cho `SUPER` không? Reference **không chứa** lời gọi submit nào.

## 5. Cách trả lời các câu này (không đoán)

| Câu | Nguồn kiểm chứng |
|---|---|
| 5, 10, 13, 14 | `ace.get_operators(s)` → lọc `scope`, đọc `expression` + `description` ([`ace_lib.py:1298-1315`](../ACE_API__Gold_/ace_lib.py#L1298-L1315)) |
| 6, 7, 15 | `OPTIONS /simulations` → `actions.POST.settings.children` ([`ace_lib.py:1333`](../ACE_API__Gold_/ace_lib.py#L1333)) và một `POST /simulations` thử |
| 1–4, 8, 9, 11, 12, 17 | Tài liệu chính thức của BRAIN về SuperAlpha + thử nghiệm có kiểm soát trên account thật (ghi rõ ngày đo, scope, sample size) |

> Cẩn trọng với suy luận từ tên: `selectionHandling = "POSITIVE"` và sự tồn tại của `reduce_*` / `generate_stats` **không** chứng minh cơ chế weighting hay tối ưu danh mục nào. Chỉ ghi nhận điều đó sau khi đọc định nghĩa operator từ `/operators` hoặc tài liệu chính thức.
