# Description của alpha: template BRAIN yêu cầu

**Trạng thái: đã triển khai trong `Functions/generation/llm/description.py`.**

## 1. Template

Mỗi alpha submit lên platform cần một description theo đúng ba dòng:

```
Idea:
Rationale for data used:
Rationale for operators used:
```

## 2. Đây là artifact khác, không phải comment trong FASTEXPR

| | Comment trong FASTEXPR | Description |
|---|---|---|
| Nằm ở đâu | trong chuỗi expression, dạng `/* ... */` | **field riêng của alpha** |
| Set bằng | viết vào expression | `PATCH /alphas/{id}` với `regular_desc` |
| Sinh ra bởi | `ReadableAlphaBuilder.explain` | `description.describe` (không gọi model) |

Hai thứ này không thay thế nhau. `main()` in cả hai: comment để so sánh với expression, description để copy vào form submit.

## 3. Nguyên tắc: model sắp xếp sự thật, không tìm sự thật

Hai trong ba phần là **sự thật catalog đã có**:

| Phần | Nguồn | Tính chất |
|---|---|---|
| `Idea` | cơ chế kinh tế mà tín hiệu có thể bắt | **diễn giải** |
| `Rationale for data used` | `field_description` + `datasetname` | **sự thật, trích nguyên văn** |
| `Rationale for operators used` | `description` trong `cache/operators.csv` + vị trí operator trong cây | **sự thật, trích nguyên văn** |

Payload cho model (`build_payload`) đã chứa sẵn mô tả field và mô tả operator, cùng vị trí của operator trong cây (leaf / join / post). Model chỉ viết lại chúng thành văn xuôi. Nó không được suy ra ý nghĩa của vendor field — cùng nguyên tắc với `readable.py` §6.

## 4. Template là cả wire format lẫn output format

Model được yêu cầu trả về đúng ba dòng `Idea: ...`, `Rationale for data used: ...`, `Rationale for operators used: ...`, rồi `parse` cắt lại bằng **chính các marker đó**. Hệ quả:

- Không cần schema pydantic → `main.py` không phải import lại pydantic.
- Đổi template là đổi một hằng số (`LABELS`, trong `Functions/constants.py`).

**Ba lỗi parser đã gặp và đã sửa:**

1. **Label viết lowercase** → key từ regex là `"idea"`, không khớp `"Idea"`. Sửa bằng `_canonical_label`.
2. **Label viết inline giữa dòng** (model viết `...news vs. Rationale for data used: The fields...`) → label lọt vào body của `Idea` và bị render hai lần. Sửa bằng cách nhận label ở **bất kỳ vị trí nào** (bỏ `^` và `MULTILINE`), cộng thêm `_cut_at_label` cắt phòng thủ.
3. **Markdown còn sót** (backtick quanh tên operator) → `_clean` bỏ fence, `**`, `__`, backtick, và ép ASCII.

## 5. Caveat "operators drawn at random" — ép bằng code, không tin model

Trong dự án này **operator được rút ngẫu nhiên**, không phải chọn vì lý do. Nên "rationale for operators" là **post-hoc**: nó giải thích *operator này làm gì ở đây*, không phải *operator này được chọn để đạt hiệu quả*. Nói sai thứ hai là tuyên bố một điều không có.

Model 0.8b **không** nói câu này đáng tin cậy. Vì vậy:

- Prompt yêu cầu model kết thúc `Idea` bằng câu đó.
- `_with_random_caveat` **tự thêm** câu đó nếu model chưa nói (`"drawn at random"` / `"randomly"` → không thêm).

Câu này là **sự thật về cách alpha được dựng**, không phải suy đoán về thị trường — nên nó phải do code đảm bảo, không giao cho model.

## 6. Ba phần fallback khi không có LLM

`deterministic_idea`, `deterministic_data`, `deterministic_operators` dựng text **chỉ từ catalog**:

- Idea: liệt kê field id có mô tả, kèm câu caveat.
- Data: trích nguyên văn `field_description` của từng field.
- Operators: trích nguyên văn `description` của operator trong bảng, kèm level của nó.

Fallback nói ít hơn, nhưng **không nói điều gì catalog không đỡ đạt**. Đây là đường an toàn khi LLM lỗi.

## 7. Giới hạn độ dài

`PART_LIMIT = 400` ký tự mỗi phần. `_trim` cắt tại ranh giới câu (`. `, `? `, `! `), nếu không có thì cắt cứng. Platform form nhỏ, và một rationale dài chen vào expression bên cạnh.

## 8. Luồng trong `main()`

`ExpressionBuilder.build` gọi `_explain(llm, description_llm, expression, profile, operators)` **ngay sau** khi dựng expression, rồi gắn kết quả vào `profile["readable_expression"]` và `profile["description"]`. `main()` in chúng theo thứ tự đó.

Từ Phase 2 của readable-LLM refactor, `_explain` chỉ gọi model **một lần**: `ReadableAlphaBuilder.explain` xin một structured answer duy nhất (alias name, `hypothesis_id`, `hint_id`). Ba dòng description do `description.describe` render tất định từ catalog — không có request riêng, và `description_llm` không còn được dùng (giữ trong signature vì worker và script benchmark vẫn gọi qua `_explain`).

### 8.1 Một request, model dùng chung, chạy **tuần tự**

| Task | Model | Sinh ra |
|---|---|---|
| Đổi tên node + chọn hypothesis/hint | `MODEL` của `Functions/generation/llm/models.py` | `profile["readable_expression"]` |
| Viết ba dòng | không gọi model (`description.describe`) | `profile["description"]` |

Request dùng chung một object `local_llm()`. Model hiện tại là `hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M`, cùng model với mailer và các script thử nghiệm dưới `Docs/`; temperature mặc định là `0.6`, còn request production chạy trên một bản copy với temperature `0.0` (`ReadableAlphaBuilder.PLAN_TEMPERATURE`).

Hai task vốn độc lập nhau, nên **có thể** chạy song song. Từ Phase 2 chỉ còn một request, nên câu hỏi song song không còn đặt ra cho một alpha; các phép đo cũ vẫn được giữ vì lý do của chúng áp dụng cho mọi request gửi đồng thời lên cùng server:

| Phép đo | Kết quả |
|---|---|
| Ollama server, hai model khác nhau, gửi đồng thời | request thứ nhất chậm từ 0.89s → 1.91s. Server serialize, chỉ tiết kiệm 0.08s |
| Speedup lý thuyết (max thay vì tổng) | 1.65x |
| Speedup đo được trong worker | **1.13x** — nằm trong nhiễu |
| Throughput pool (8 worker, 24 alpha) | 0.43/s (song song) vs 0.42/s (tuần tự) — **không đổi** |

Lý do: cả hai model nằm trên **một** GPU (RTX 3060 12 GB), nên chạy đồng thời không tăng throughput — chỉ làm GPU bận với hai request thay vì một. Vì vậy code chạy tuần tự: **không mất thời gian, không hư hao GPU**.

Đây là điểm có thể đảo ngược: trên máy có **hai** GPU và Ollama chạy hai instance riêng, song song sẽ có lợi. Điều kiện đó chưa được kiểm tra trong dự án này.

### 8.2 Vì sao MỘT model cho cả hai task

Ollama giữ mọi model trên **một** GPU và serialize request. Nên hai model **khác nhau** trong một worker nghĩa là server phải unload một model rồi load lại model kia giữa hai call — đó đúng là cái giá run phải trả.

Đo trên pool thật (4 worker, 48 alpha, `tools/bench_llm_pool.py`) khi còn chọn giữa các model:

| Cấu hình | Throughput | Ghi chú |
|---|---|---|
| `lfm3` (description) + `qwen3.5` (readable) — trước đây | 0.39 alpha/s | swap model giữa hai call |
| `lfm3` cho cả hai | 0.30 alpha/s | chậm hơn |
| `qwen3.5` cho cả hai | 0.51 alpha/s | từng được chọn |
| `qwen3:0.6b` cho cả hai | 0.91 alpha/s | **bị loại** — xem dưới |

Hiện tại mọi task dùng chung `hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M` (một hằng `MODEL` trong `Functions/generation/llm/models.py`); bảng trên là lịch sử của quyết định chọn model.

`qwen3:0.6b` nhanh hơn nhưng **trượt gate chất lượng**: nó echo lại prompt (`"The economic mechanism the signal could be capturing..."`) và chép lại text deterministic thay vì viết của riêng nó (`"The operators in the expression do the following..."`). Cả ba phần vẫn đủ, nhưng nội dung không phải do model sinh ra.

## 9. Khi nối với platform

Payload `set_alpha_properties` trong `Docs/ACE_API__Gold_/ace_lib.py` dùng `regular_desc`. Description ở đây đã đúng shape: ba dòng, không có markdown, ASCII.

```python
ace.set_alpha_properties(s, alpha_id, regular_desc=profile["description"])
```
