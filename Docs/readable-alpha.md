# `Functions/generation/llm/`: biến FASTEXPR thô thành dạng dễ đọc

**Trạng thái: đã triển khai.** Tài liệu này mô tả máy biến một expression thô thành bản có tên biến và comment, thứ sẽ nộp lên platform. Nó **không** nói expression nào có alpha tốt — vấn đề đó nằm ở `Docs/expression-search-experimental.md` §1.

Quy tắc xuyên suốt: **model không bao giờ viết FASTEXPR thực thi.** Python parse expression thành AST, tự chọn node nào được đặt tên, và model chỉ được *đổi tên* một node Python đã chọn. Tương đương được kiểm trên **AST**, không phải trên lexeme, và kiểm tra **fail closed**: expression không parse được thì raise, không sửa.

Hai file trong package này là bản chạy thật của `LLM_example/readable_alpha_agent_v2.py`, tách ra vì đó là code production chứ không phải ví dụ. Theo rule 16, `LLM_example/` là code tham khảo read-only.

| File | Vai trò |
| --- | --- |
| `readable.py` | Cơ học thuần túy: lexer, parser, chọn node, render, verify, pretty-print, payload, mô tả tất định. Không biết LLM là gì. |
| `builder.py` | `ReadableAlphaBuilder`: prompt, schema `Plan`, giới hạn độ dài comment, nhận diện câu sai thể loại, fallback tất định. |
| `description.py` | Description ba dòng mà platform yêu cầu khi submit alpha. Xem `Docs/alpha-description.md`. |

## 1. Ranh giới với `main.py`

| | `Functions/generation/llm/` | `main.py` |
| --- | --- | --- |
| Biết LLM là gì | `builder.py` biết (`ChatOllama`), `readable.py` không | Có (`ChatOllama`) |
| Biết comment trông thế nào | `builder.py` biết | Không, chỉ gọi `ReadableAlphaBuilder.explain` |
| Biết prompt | `builder.py` biết | Không |
| Parse, chọn node, verify | `readable.py` có | Không |

`readable.py` là cơ học thuần túy: không gọi network, không biết model, chỉ nhận AST và trả về text.

`main.py` chỉ còn một điểm chạm: `ExpressionBuilder.build` trong `Functions/generation/expression_builder.py` gọi `ReadableAlphaBuilder.explain(llm, expression, profile, operators)` và gắn kết quả vào `profile["readable_expression"]`, rồi gọi `ReadableAlphaBuilder.explain_reversed(llm, expression, profile, operators)` và gắn vào `profile["reverse_readable_expression"]`.

## 1.1 Bản đảo: `explain_reversed`

`reverse` là phép phủ định của platform — mô tả của nó trong catalog là đúng `- x`. Bọc alpha trong `reverse` cho cùng một signal với dấu đảo, đó là cách biến một correlation âm thành dương.

`explain_reversed` làm đúng những gì `explain` làm, nhưng trên `reverse(<expression>)` thay vì trên `<expression>`: parse, chọn node, đổi tên, verify. Bọc **ở ngoài cùng**, trên alpha, chứ không bọc từng assignment — nên người đọc vẫn thấy đúng các sub-call như bản thường, chỉ khác ở call ngoài cùng.

Cả hai bản đều đi qua `verify_expansion`, nên bản đảo được bảo đảm mở rộng về đúng AST của `reverse(<expression>)`.

## 2. Luồng xử lý

```
source (FASTEXPR thô)
  → tokenize            : lexeme + span chính xác
  → FastExprParser.parse: AST, mỗi node có node_id và depth
  → candidate_nodes     : subexpression nào đáng đặt tên
  → deterministic_choices: chọn node + đặt tên tất định (không cần LLM)
  → merge_model_names   : LLM đề xuất tên, tên không an toàn bị thay
  → compile_aliases     : assignment list + alpha cuối
  → verify_expansion    : 4 kiểm tra, gồm AST phải giống hệt
  → pretty_expression   : xuống dòng, tự kiểm lại token và AST
  → format_output       : ghép comment + assignment + alpha
```

## 3. Lexer và parser

**`tokenize(source)`** — tách source thành lexeme. Whitespace bị bỏ; **mọi token khác giữ nguyên chính tả và span** (`start`, `end`). Span là thứ cho phép renderer dựng lại expression từ byte gốc thay vì từ bản in lại gần giống. Ký tự không thuộc lớp nào → `ParseError`, không bỏ qua.

**`FastExprParser`** — Pratt parser. Nó hiểu đúng là các construct FASTEXPR có thể chứa:

| Construct | Node kind |
| --- | --- |
| `f(a, b=1)` | `call` + `kwarg` |
| `123`, `1.5`, `"str"`, `field_id` | `atom` |
| `(x)` | `group` |
| `-x`, `!x`, `not x` | `unary` |
| `a + b` | `binary` |
| `c ? a : b` | `ternary` |
| `a.b`, `a[0]` | `attr`, `index` |

Parser **không biết operator nào làm gì** — nó chỉ khôi phục cấu trúc và text. Mọi construct không nhận ra → `ParseError`. Đoán bừa sẽ dẫn tới việc đọc một expression khác với cái nó viết.

Binding power (`INFIX_BP`) chỉ phục vụ parse và kiểm tra tương đương, không phải định nghĩa ngữ nghĩa.

**`number_nodes(root)`** — gán `node_id` (`n001`, `n002`, …) và `depth` cho mọi node, theo pre-order. `node_id` là handle mà model dùng để gọi tên node, nên nó phải ổn định cho một expression và duy nhất trong expression đó.

## 4. Chọn node nào được đặt tên

**`candidate_nodes(root, source, max_candidates=60)`** — node ứng viên phải thỏa cả ba: là `call`/`binary`/`ternary`, **không phải root**, và span **ít nhất 3 node**. Ba điều kiện này loại các node mà việc đặt tên không nói thêm điều gì: root là cả expression, node 1–2 node thì tên chỉ lặp lại cái đã thấy.

**`desired_alias_count(source, root, eligible_count, limit)`** — số tên một alpha cần có, theo độ dài text và độ sâu call:

| Điều kiện | Số tên |
| --- | --- |
| `len(source) < 110` và `depth <= 3` | 0 |
| `len(source) >= 190` hoặc `depth >= 5` | `max(4, (len+39)//48)` |
| `len(source) >= 110` hoặc `depth >= 4` | 2 |

Đây là **yêu cầu về khả năng đọc**, không phải heuristic tối ưu alpha.

**`deterministic_choices(...)`** — chọn và đặt tên **tất định, không cần LLM**. Node được chấm điểm trên ba trục:

1. Operator có mang tín hiệu không (`key_ops`: `ts_regression`, `ts_covariance`, `group_rank`, `multiply`, …) → `+25`.
2. `rank` — `+8` nếu nó bọc một call khác, `-20` nếu nó bọc một field thuần. Tên một `rank(field)` không nói gì.
3. Kích thước text span (`min(35, size // 7)`) và độ sâu (`min(12, depth * 2)`).

Tên được sinh từ `op_stem` (`ts_regression` → `regression_component`, `rank` → `ranked_value`, …), kèm hậu tố đánh số. Nếu tên trùng identifier của expression hoặc keyword dành riêng, bộ đếm tăng cho tới khi tên rảnh.

**`merge_model_names(required, model_aliases, source, all_operator_names)`** — model chỉ được *đổi tên*, không được bỏ. Tên đề xuất bị loại nếu:
- không khớp `^[a-z][a-z0-9_]*$`, hoặc
- trùng identifier của expression, keyword `RESERVED`, hoặc tên operator.

Trường hợp đó tên tất định được giữ lại và việc thay thế được ghi vào `notes`.

## 5. Render và verify

**`render_node(source, node, selected, replace_self=True)`** — dựng text của node từ **byte gốc**: phần giữa hai child được copy nguyên văn, nên dấu câu và khoảng trắng sống sót chính xác. `replace_self=False` khi render chính node mà một cái tên đại diện.

**`compile_aliases(source, root, choices)`** — trả `(assignments, alpha)`. Assignment đi theo **postorder**, nên một cái tên không bao giờ tham chiếu tên định nghĩa bên dưới nó.

**`verify_expansion(original, assignments, alpha)`** — bốn kiểm tra, mỗi cái sẽ phá alpha nếu lọt qua:

1. Không assignment nào tự tham chiếu.
2. Không assignment nào tham chiếu tên định nghĩa **sau** nó (platform sẽ đọc là field lạ).
3. Mọi tên đều được dùng ở đâu đó — assignment thừa là code chết trong submission.
4. **Alpha, sau khi mở rộng các assignment, có AST giống hệt expression gốt.** Đây là kiểm tra quan trọng nhất: nó nói alpha tính ra cùng thứ.

`node_signature` so sánh cả **chính tả lexeme của từng lá**, nên `1.0` khác `1.0` vs `1` — khác nhau về mặt ký hiệu cũng bị bắt.

**`pretty_expression(source, line_width=86, indent_step=4)`** — một call nằm trên một dòng khi vừa chiều rộng; không vừa thì tách mỗi argument một dòng. Một call lồng call **vẫn dài** bị tách dù vừa chiều rộng, để người đọc thấy một argument mỗi dòng. Trước khi trả về, hàm tự kiểm: token khác whitespace phải giống hệt bản gốc, và AST phải không đổi. Chỉ layout được đổi.

## 6. Payload cho model và mô tả tất định

**`model_payload(...)`** — mọi thứ model được thấy về một expression: expression gốc, metadata catalog của các field đọc, mô tả các operator dùng, và danh sách node ứng viên.

Hai điểm cốt lõi:

- **Ứng viên được liệt kê dạng text phẳng, không phải JSON array.** Cùng nội dung dạng JSON làm model nhỏ trả lời bằng mô tả của chính cái JSON.
- **`builder_tree_optional`** là cây mà expression được dựng từ. Nó giải thích *tại sao* một operator nằm ở đó, nhưng **parse mới là thứ có thẩm quyền** về nội dung expression.

**`describe_arguments(...)`** — mô tả argument của một call, mỗi dòng một argument. Field được mô tả bằng `field_description` và `datasetname` **nguyên văn từ catalog**, nên model không có cơ hội bịa.

**`factual_implementation(root, source, profile)`** — bản mô tả **tất định**, dựng từ AST + metadata, không cần model. Nó liệt kê operator theo thứ tự lồng nhau và trích nguyên văn mô tả field. Nó chỉ có thể sai vì thiếu sót, không vì bịa.

## 7. Đóng gói

**`format_output(readable, include_comments=True, line_width=86)`** — text cuối:

```
/*
HYPOTHESIS [tentative]: ...
IMPLEMENTATION: ...
HINT TO TEST: ...
*/
name_1 = <biểu thức>;
name_2 = <biểu thức>;
<alpha cuối>
```

Comment là block kiểu C nên platform đọc nó là comment. Mỗi phần wrap theo chiều rộng, thụt lề treo. Assignment được pretty-print ở chiều rộng hẹp hơn vì chính tên của nó đã chiếm chỗ ở mép trái.

## 8. Những gì module này **không** làm

- Không kiểm tra expression có hợp lệ với platform không. `Functions/catalog/operator_table.py` là nơi biết operator nào tồn tại, `Functions/generation/operator_builders.py` là nơi biết render thế nào.
- Không đánh giá alpha có tốt không.
- Không biết model có sẵn sàng không — `main.py` quyết định điều đó và ghi vào `notes`.
