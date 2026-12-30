# Rà soát các vấn đề LLM trong đường convert sang readable

Phạm vi: phần LLM của việc chuyển một FASTEXPR thành "readable alpha" (comment + các assignment có tên), gồm cả phần mô tả alpha ba dòng đi kèm. Viết đủ chi tiết để một agent khác tư vấn mà không cần đọc lại code.

Mọi dòng dưới đây đều đọc từ code hiện tại; số dòng là của bản hiện tại của file.

## 1. Đường đi của một alpha qua LLM

```
ExpressionBuilder.build (expression_builder.py:1385)
  └─ _explain (expression_builder.py:1504)          # tuần tự, không song song
       ├─ ReadableAlphaBuilder.explain(...)          (builder.py:81)
       │    ├─ readable.FastExprParser(source)        # Python parse ra AST
       │    ├─ candidate_nodes / deterministic_choices   # Python chọn node
       │    ├─ llm.with_structured_output(Plan).invoke(...)   # 1 lượt LLM
       │    ├─ merge_model_names                     # model chỉ được đổi tên
       │    ├─ compile_aliases + verify_expansion    # kiểm AST
       │    ├─ ast_facts / render_facts              # comment tất định
       │    ├─ _select_hypothesis (llm enum)         # 1 lượt LLM (num_predict=32)
       │    └─ _select_hint (llm enum)               # 1 lượt LLM (num_predict=8)
       └─ description.explain(...)                   # 1 lượt LLM, 3 dòng
```

Worker dùng **một** model cho cả hai việc (`alpha_worker.py:92`, `local_llm()`), vì Ollama giữ mọi model trên một GPU và serialize request: hai model khác nhau trong một worker gây unload/reload giữa hai lời gọi (số đo trong docstring: 0.39 → 0.51 alphas/s).

## 2. Các vấn đề đã xác nhận

### 2.1 Bốn lượt LLM cho một alpha, ba trong số đó chỉ chọn một id

`explain` gọi model ít nhất một lần (`Plan`: alias + prose), rồi `_select_hypothesis` và `_select_hint` gọi thêm hai lần nữa (`builder.py:126-131`), rồi `description.explain` một lần (`description.py:150`). Mỗi lượt là một request qua HTTP tới Ollama, và Ollama serialize chúng. Ba lượt chọn id là việc mà một lần gọi có thể gộp được, hoặc bỏ hẳn.

### 2.2 Prompt `READABLE_PROMPT` mô tả một output mà đường code mới không còn dùng

`readable.py` / `builder.py` hiện dựng comment hoàn toàn tất định: `implementation` và `hypothesis` trong `Plan` **không được dùng** ở đường `explain` (chỉ alias được đọc, `builder.py:113-118`). Chỉ `explain_freeform` (baseline benchmark, `builder.py:220`) dùng prose của `Plan`. Nhưng `READABLE_PROMPT` vẫn yêu cầu model viết "3 to 6 complete sentences" cho `implementation` và hypothesis, và `Plan` vẫn bắt chúng là field bắt buộc. Model nhỏ trả lời đủ ba phần rồi bị vứt đi, tốn token và thời gian trên mỗi alpha. `local_llm()` (`models.py`) đặt `num_predict=512`, `num_ctx=8192`, `temperature=0.6`; lượt `Plan` không bị bind `num_predict` riêng (chỉ hai lượt chọn id bị: 32 và 8), nên model có thể sinh tới 512 token cho prose bị bỏ. Temperature 0.6 cho việc chọn id là ngẫu nhiên hoá không cần thiết.

### 2.3 Prompt mâu thuẫn: "Never list operator names alone" nhưng không cấm chép field

`READABLE_PROMPT` cấm "Do not copy any sentence of these instructions" nhưng không cấm chép `original_expression` từ payload; `_valid` (dùng ở đường freeform) chỉ bắt được một số cụm hướng dẫn đã biết.

### 2.4 Không có timeout cho lượt LLM trong `explain`

`builder.py:106-111` bọc `invoke` trong `except Exception`, nhưng không có timeout. `inference_ok` ở ollama_maintenance có `--max-time 120`; ở đây thì không. Một Ollama treo giữ worker vô hạn, và `except Exception` không bắt được treo, chỉ bắt được lỗi.

### 2.5 Nuốt mọi exception thành một ghi chú

`except Exception as error: notes.append(f"LLM unavailable or invalid: ...")` (`builder.py:110`). `notes` được đặt vào `ReadableAlpha` nhưng không ai đọc ở đường production: alpha vẫn được sinh với alias tất định. Không phân biệt lỗi mạng, lỗi schema, model không load, hay model trả JSON sai. `_select_hypothesis` và `_select_hint` thì `except Exception: choice = None` hoàn toàn im lặng (`builder.py:181`, `builder.py:215`).

### 2.6 `verify_expansion` raise thay vì fallback, và exception đó giết cả alpha

`readable.verify_expansion` (`readable.py:550`) raise `ValueError` nếu alias trùng, tham chiếu xuôi, alias không dùng, hoặc AST khác. Trong `explain` nó không được bọc (`builder.py:123`). Một alias do model đặt (dù đã qua `merge_model_names`) mà trùng với identifier của expression sẽ làm cả việc sinh alpha ném lỗi. Thiết kế là "fail closed" cho chuyện không gửi alpha sai, nhưng hậu quả là mất alpha đó thay vì quay về bản tất định.

### 2.7 Không có test nào chạm vào parser, verifier hay đường chọn alias

`rg` trong `tests/`: không file nào gọi `FastExprParser`, `verify_expansion`, `pretty_expression`, `compile_aliases`, `deterministic_choices`, `merge_model_names`. `tests/test_description_text.py` chỉ test `safe_trim`, `first_sentence`, `_valid`, `_is_instruction`. `tests/test_alpha_worker_model.py` chỉ assert `source.count("local_llm()") == 1`. Toàn bộ phần "đảm bảo alpha readable tương đương alpha gốc" không có test hồi quy; benchmark là script tay `Docs/experiments/readable/bench_readable.py`.

### 2.8 Parser là bộ con của FASTEXPR và ném `ParseError` với cú pháp nó không biết

`FastExprParser` (`readable.py:136`) hiểu call, kwarg, group, unary, binary, ternary, attr, index. Không hỗ trợ: dấu phẩy thừa trong call (raise có chủ đích, `readable.py:217`), literal dạng `inf`/`nan` (IDENT, nên parse được), string với escape lạ (token STRING chấp nhận `\\.`). Nếu platform chấp nhận một cú pháp mà parser không biết, `build` ném `ParseError` và mất alpha. Đây là "fail closed" có chủ ý, nhưng nghĩa là mọi cú pháp mới của platform phải được thêm vào parser trước.

### 2.9 `pretty_expression` được gọi lại nhiều lần và tự parse lại toàn bộ

`format_output` (`readable.py:1077`) gọi `pretty_expression` cho từng assignment **và** cho alpha cuối. Mỗi lần `pretty_expression` parse lại từ đầu, tokenize lại hai lần (input + output) và so AST (`readable.py:601-648`). Với 12 alias, đó là 13 lần parse + 26 lần tokenize cho một alpha.

### 2.10 Hai nguồn mô tả khác nhau cho cùng một alpha

`readable.factual_implementation` / `render_facts` dựng comment trong expression, `description.explain` dựng ba dòng gửi platform. Cả hai đọc cùng metadata nhưng viết bằng code khác nhau (`readable.ast_facts`+`render_facts` vs `description.data_facts`+`deterministic_data`+`deterministic_operators`), với `_first_sentence` được viết hai lần (`readable.py:814`, `description.py:310`). Hai bản có thể trôi lệch nhau và đọc như hai mô tả của hai alpha khác nhau.

### 2.11 `_facts_agree` là kiểm hình thức, không phải kiểm ngữ nghĩa

`builder.py:158`: kiểm rằng mọi fieldid và mọi parameter có mặt trong text. Nếu thiếu thì mới dùng `factual_implementation`. Nhưng text có thể chứa fieldid và parameter mà vẫn mô tả sai hoàn toàn quan hệ giữa chúng; kiểm này không bắt được.

### 2.12 Chuỗi `MODEL` có khoảng trắng cuối

`models.py`: `MODEL = "hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M "`. Tag thật trong `ollama list` không có khoảng trắng đó. `project_model()` của ollama_maintenance strip, nhưng `local_llm()` truyền nguyên chuỗi cho `ChatOllama`. Ollama hiện vẫn chấp nhận (đã chạy được), nhưng đó là phụ thuộc vào việc Ollama tự trim, không phải vào cấu hình đúng.

### 2.13 Model được chọn cho mọi việc, với các giới hạn chỉ đúng cho một việc

`local_llm` đặt `num_ctx=8192`, `num_predict=512`, `keep_alive="15m"`, `reasoning=False` cho **mọi** lời gọi. Ba lượt chọn id chỉ cần vài token và không cần ctx 8192. Không có lời gọi nào đặt riêng `temperature`: 0.6 cho cả prose lẫn chọn id.

### 2.14 Không có cơ chế phát hiện model chép prompt

`local-llm-mail-intro.md` đã ghi hiện tượng model chép lại prompt cho mail. Với readable, `_is_instruction` chỉ được dùng ở đường freeform. Đường `explain` không kiểm prose (vì prose do Python viết), nhưng nếu `_select_hypothesis` bị lỗi enum, fallback là candidate đầu tiên, im lặng.

### 2.15 Không có thống kê/trace về tỉ lệ fallback

Không có counter nào cho "LLM lỗi", "LLM trả alias sai", "fallback hypothesis". Một run 90 alpha không cho biết model có đóng góp gì hay toàn bộ là đường tất định. Log chỉ có một dòng `[notify]` khi mail fail; readable không log gì.

### 2.16 Serialize có chủ ý nhưng không có batch

`_explain` ghi rõ hai việc chạy tuần tự vì Ollama serialize (đo 1.13x, trong nhiễu). Với 4 worker và 90 alpha, mỗi alpha vẫn tốn ~4 lượt model tuần tự trong worker của nó.

## 3. Bảng tổng hợp

| # | Vấn đề | File:line | Mức |
|---|---|---|---|
| 2.1 | 4 lượt LLM/alpha, 3 lượt chỉ để chọn id | builder.py:126-131, description.py:150 | trung bình |
| 2.2 | Prompt yêu cầu prose mà đường mới vứt đi | prompts.py:13-29, builder.py:113-118 | cao |
| 2.3 | Prompt không cấm chép expression, `_valid` chỉ bắt cụm đã biết | prompts.py:28, builder.py:274 | thấp |
| 2.4 | Không timeout cho lượt LLM | builder.py:106-111 | cao |
| 2.5 | `except Exception` nuốt mọi lỗi, `notes` không ai đọc | builder.py:110,181,215 | trung bình |
| 2.6 | `verify_expansion` raise giết alpha thay vì fallback | builder.py:123, readable.py:550 | cao |
| 2.7 | Không test cho parser/verifier/alias | tests/ | cao |
| 2.8 | Parser chỉ là bộ con FASTEXPR, fail closed | readable.py:136 | thấp (có chủ ý) |
| 2.9 | `pretty_expression` parse lại 13 lần | readable.py:1077-1116 | thấp |
| 2.10 | Hai nguồn mô tả, `_first_sentence` viết hai lần | readable.py:814, description.py:310 | trung bình |
| 2.11 | `_facts_agree` là kiểm hình thức | builder.py:158 | trung bình |
| 2.12 | `MODEL` có khoảng trắng cuối | models.py | thấp |
| 2.13 | Một cấu hình model cho mọi loại việc | models.py | trung bình |
| 2.14 | Không phát hiện model chép prompt | builder.py:274 | thấp |
| 2.15 | Không có counter fallback | — | trung bình |
| 2.16 | 4 lượt model tuần tự mỗi alpha, không batch | expression_builder.py:1504 | thấp |

## 4. Câu hỏi cho agent tư vấn

1. Nên gộp ba lượt chọn id vào một lượt có schema enum nhiều field, hay bỏ chúng và chọn tất định (deterministic_choices đã chọn được node)?
2. Có nên tách `Plan` thành hai schema: một cho alias (bắt buộc) và một cho prose (chỉ dùng ở benchmark), để prompt không yêu cầu thứ bị vứt?
3. `verify_expansion` raise là đúng cho đường submit (không bao giờ gửi alpha sai), nhưng có nên bắt nó ở `explain` và quay về bản tất định không alias?
4. Có nên thêm timeout ở lớp LLM (ví dụ `request_timeout` của ChatOllama) thay vì bọc ở đây?
5. Test hồi quy tối thiểu cho parser/verifier nên là gì, khi `tests/` hiện không chạm vào chúng?
6. Có nên thống nhất `readable.factual_implementation` và `description.deterministic_*` thành một nguồn fact duy nhất?
