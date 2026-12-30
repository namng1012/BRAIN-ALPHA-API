# Local LLM: mọi vấn đề, một chỗ

Trạng thái: **chưa chốt** — mô tả vấn đề và câu hỏi mở, để nhờ agent khác tư vấn. Không có thay đổi nào vào code từ tài liệu này.

Số đo: phiên 2026-12-17 23:5x–00:1x (UTC+7), máy này, Ollama `localhost:11434`, `temperature=0.6`. Model đang cấu hình: `hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M` (230M, Q4_K_M, context 128k).

## 1. Bản đồ: LLM được dùng ở đâu

Toàn bộ `ChatOllama` của dự án đi qua **một** factory, `local_llm()` (`Functions/generation/llm/models.py:18`). Có hai nơi gọi nó:

| Nơi | Ai gọi | Dùng cho |
|---|---|---|
| Worker process của generation | `Functions/generation/alpha_worker.py:92` (`self.llm = local_llm()`) | hai call cho **mỗi alpha**: readable form và description |
| Mailer (main process) | `Functions/notify/mailer.py:198` (`local_llm().with_structured_output(_MailDraft)`) | đoạn mở đầu của mail persona |

Bốn tác vụ thật sự chạy trên model:

| Tác vụ | Hàm | Dạng prompt | Hậu quả nếu model trả rác |
|---|---|---|---|
| Chọn alias cho subexpression | `ReadableAlphaBuilder.explain` → `Plan` structured (`builder.py:106`) | JSON schema | `merge_model_names` sửa alias không hợp lệ (`readable.py:485`) |
| Chọn hypothesis | `_select_hypothesis` (`builder.py:173`) | enum `Literal[ids]`, `num_predict=32` | về candidate đầu tiên |
| Chọn hint | `_select_hint` (`builder.py:201`) | enum, `num_predict=8` | về hint đầu tiên |
| Viết description | `description.explain` (`description.py:150`) | prose tự do, 3 dòng có nhãn | từng phần rơi về text tất định |
| Viết intro mail | `Mailer._model_draft` (`mailer.py:196`) | prose tự do + structured `intro` | `INTRO_TEMPLATE` nếu `_valid` từ chối |

Ghi chú: `implementation` của readable form là **tất định** từ AST (`render_facts`), model không viết nó. Đây là điểm mạnh của thiết kế hiện tại: model chỉ chọn trong tập ứng viên, không tự do sinh FASTEXPR.

## 2. Vấn đề 1: một model cho mọi việc, và nó quá nhỏ

`MODEL` là một hằng của module (`models.py:14`), dùng chung cho cả hai tác vụ rất khác nhau:

- **Chọn 1 trong N** (enum-constrained) — việc dễ, model nhỏ làm được.
- **Viết prose có ràng buộc** (description, intro mail) — việc khó, model 230M làm kém.

Số đo cho tác vụ prose (mail intro, 6 lần gọi, §3 bên dưới): 4/6 chép lại hướng dẫn, 1/6 bịa chi tiết không có thật, 1/6 chung chung. Không lần nào nói đúng ý.

Hệ quả: hai yêu cầu trái nhau bị gộp vào một knob. Muốn model tốt hơn cho prose thì phải đổi cho cả đường generation, và ngược lại.

Các model có sẵn trên server lúc đo: `LiquidAI/lfm2.5-1.2b-instruct:q4_0` (1.2B), `gemma3:270m`, `smollm2:135m-instruct-q4_0`, và 230M ở trên.

## 3. Vấn đề 2: model chép lại prompt (đo được)

Prompt của mail intro (`mailer.py:103-111`) là một message duy nhất, không system role, không ví dụ. Sáu lần chạy nguyên prompt đó:

**Structured (`with_structured_output(_MailDraft)`):**

| # | `intro` |
|---|---|
| 1 | `At most 1500 characters, two or three sentences, saying the program is waiting for the confirmation and continues as soon as it has it. Do not invent numbers, file names, or paths — the program adds those themselves.` |
| 2 | `The BRAIN platform is waiting for the confirmation of a persona verification, a process that ensures accurate and secure identity assessment.` |
| 3 | `At most 1500 characters, two or three sentences, saying the program is waiting for the confirmation and continues as soon as it has it.` |

**Plain (`invoke(prompt).content`):**

| # | `intro` |
|---|---|
| 4 | `At most 1500 characters, two or three sentences, describing the BRAIN platform's waiting for persona verification. ...` (lan man) |
| 5 | `At most, a QR code links to the BRAIN research platform for persona verification, which is waiting for confirmation. ...` (bịa) |
| 6 | `At most 1500 characters, two or three sentences, saying the program is waiting for the confirmation ...` |

Vấn đề này **không riêng mail intro**:

- `READABLE_PROMPT` phải tự dặn "Do not copy any sentence of these instructions into your answer" (`prompts.py:28`) — tức là đã biết model có thói này.
- `DESCRIPTION_PROMPT` cũng vậy ("Never answer with null and never refuse", `prompts.py:66-67`).
- `_is_instruction` (`builder.py:257`) và danh sách prefix của `_valid` (`builder.py:300`) là các luật viết tay để chặn đúng lỗi này ở đường free-form.
- Nhãn `intro:` / `Idea:` / `implementation:` nằm ngay trước chỗ model phải điền, và chính là chuỗi nó chép.

## 4. Vấn đề 3: cổng kiểm chỉ là hình thức

`Mailer._valid` (`mailer.py:218-224`) loại: rỗng, > `INTRO_MAX = 1500`, chứa ` ``` `. Câu chép lại prompt qua cả ba.

`ReadableAlphaBuilder._valid` (`builder.py:274-313`) kiểm: độ dài ≥ 40, không phải boolean, ngoặc cân, nháy chẵn, kết thúc bằng `.?!`, không bắt đầu bằng các cụm hướng dẫn đã biết, có nhắc field (khi truyền `fields`), không lặp cụm 6 từ.

Drift giữa docstring và code: docstring (`builder.py:278-280`) nói cổng "can prove the text ... is not a copy of something already in the prompt", nhưng **không có** phép kiểm overlap với prompt nào trong thân hàm. Đây là red-team finding, chưa sửa.

## 5. Vấn đề 4: không có timeout ở đường generation

Chỉ mailer có timeout: `LLM_TIMEOUT = 10.0`, và `_draft_async` dùng `asyncio.wait_for` trong daemon thread (`mailer.py:226-244`).

Các call ở worker (`llm.invoke(...)` trong `builder.py:106`, `:188`, `:210`, `:236`; `description.py:170`) **không có timeout**, không retry, và không có ngân sách. Nếu Ollama treo, worker slot bị giữ. Các ngân sách hiện có (`SUBMIT_*`) chỉ bao phần simulation, không bao generation.

Các `except Exception` ở đó nuốt lỗi và rơi về text tất định:
- `description.py:176-177`: `except Exception: answer = ""` — không ghi lại gì.
- `builder.py:111-113`: ghi một dòng vào `notes` của output, không log ra console.

Nghĩa là một Ollama chết hoàn toàn có thể được nhận ra chỉ bằng cách đọc text tất định trong output, không có cảnh báo nào.

## 6. Vấn đề 5: temperature và tham số không được điều chỉnh theo việc

`TEMPERATURE = 0.6` (`models.py:15`). `local_llm()` nhận `temperature`, nhưng **không call site nào truyền vào**: mọi tác vụ chạy 0.6.

- Việc chọn enum: temperature không cần thiết, chỉ làm tăng xác suất chọn sai.
- Việc viết prose: 0.6 làm văn bản dao động giữa các lần; cùng một alpha ra câu khác nhau.
- Không có seed, không có cache kết quả LLM: hai lần chạy cùng input không tái lập được.

`num_ctx=8192`, `num_predict=512`, `reasoning=False`, `keep_alive="15m"` là các default chung; `num_predict` được bind riêng ở hai chỗ chọn hypothesis/hint (32/8), không ở chỗ khác.

## 7. Vấn đề 6: tên model và ghi chú trong code đã lệch

- `MODEL` có **dấu cách cuối**: `"hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M "` (`models.py:14`). Ollama vẫn resolve (gọi được), nhưng tên lệch so với tag trên server.
- Comment trong `alpha_worker.py:79-90` nói về các model **không còn dùng**: "lfm3", "qwen3.5", "qwen3:0.6b", và các số đo alphas/s đi kèm. Đó là lịch sử của một model đã thay, đọc như thể là hiện tại.
- Comment trong `expression_builder.py:1508-1518` cũng nhắc các cặp model cũ.
- `builder.py:190` dặn "a 0.8b model does not reliably state it" — con số dựa trên model khác model hiện tại.

Hệ quả: một người đọc code sẽ nghĩ project chạy lfm3/qwen3.5, trong khi thực tế là LFM2.5 230M.

## 8. Vấn đề 7: test không chạm model

Không test nào gọi Ollama thật:

- `tests/test_alpha_worker_model.py` chỉ kiểm **source code** (`inspect.getsource`), ví dụ `source.count("local_llm()") == 1`.
- `tests/test_notify_offline.py` dùng seam `llm=lambda prompt: "..."`.
- `tests/test_description_text.py` tương tự.

Vì vậy chất lượng văn bản của model là thứ **không test nào bảo vệ**: mọi hồi quy về chất lượng đều lọt. Không có test golden nào với output thật của model.

## 9. Vấn đề 8: tác vụ LLM đồng bộ trong worker, chia sẻ một GPU

`Ollama` giữ mọi model trên một GPU và serialize request. Mỗi worker process giữ `self.llm` (một `ChatOllama`), `WORKERS` tới 16, nên số request đồng thời tới Ollama có thể lớn hơn cái server phục vụ được. Hai call của một alpha chạy **tuần tự** có chủ ý (`expression_builder.py:1504-1518`, đo 1.13x, trong nhiễu).

Đây là ràng buộc throughput, không phải lỗi, nhưng nó có nghĩa: đổi sang model lớn hơn sẽ làm chậm cả pipeline tỷ lệ thuận với token sinh ra.

## 10. Ràng buộc thiết kế không được phá

- **Dữ kiện do template viết, prose do model viết.** Link, số login, TTL, tên run, `alpha_id` không bao giờ do model sinh.
- **Model không bao giờ viết executable FASTEXPR.** Nó chỉ chọn alias/hypothesis/hint trong tập cho trước; expansion được verify lại (`verify_expansion`).
- **Fail-closed ở mọi nơi.** Không có model, treo, trả rác ⇒ text tất định.
- **Mailer timeout 10 s, thread daemon.** Model treo không giữ process sống.
- **Một factory duy nhất cho `ChatOllama`** (`local_llm()`). Muốn model riêng cho một tác vụ thì thêm tham số vào factory, không tạo `ChatOllama` thứ hai ở call site.
- **`ChatOllama` không pickle được** (httpx cookie jar có lock) nên model phải được tạo **trong** worker process (`alpha_worker.py:26-29`).

## 11. Câu hỏi mở

1. Với model ≤ 1.2B, cấu trúc prompt nào (system + few-shot sai/đúng + human ngắn, không lặp nhãn) đủ để thoát khỏi kiểu chép hướng dẫn? Có cần constrained decoding / grammar cho prose không?
2. Nên tách model theo tác vụ (một model cho selection, một cho prose) hay giữ một model? Đo đã có nói hai model trong một worker làm Ollama unload/reload giữa hai call (0.39 so với 0.51 alphas/s) — nhưng đó là đo với model cũ. Với 230M thì trade-off còn như vậy không?
3. Có nên bỏ LLM khỏi các chỗ prose không? `INTRO_TEMPLATE` và text tất định của description là câu tiếng Anh hoàn chỉnh; trong 6 lần đo, model chưa lần nào viết tốt hơn template của mail.
4. Cổng nên kiểm gì để bắt "chép lại prompt" một cách tổng quát (ví dụ overlap n-gram với prompt) mà không loại oan câu tốt?
5. Có cần timeout / retry / ngân sách cho các call ở worker (hiện không có), và log khi LLM lỗi (hiện nuốt lỗi)?
6. Có nên hạ temperature (tham số đã có sẵn) hoặc thêm seed cho đường prose?
7. Có đáng giữ một model 230M cho selection không, hay selection cũng nên tất định hoàn toàn (bỏ LLM)?
