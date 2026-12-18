# Local LLM viết đoạn mở đầu mail persona

Trạng thái: **chưa chốt** — mô tả vấn đề và câu hỏi mở, nhờ agent khác tư vấn. Không có thay đổi nào vào code từ tài liệu này.

Số đo: phiên 2026-12-17 23:5x–00:0x (UTC+7), 6 lần gọi model trên máy này, Ollama `localhost:11434`. Model `hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M`, `temperature=0.6`.

## 1. Hiện tượng người vận hành thấy

Mail xác minh persona gửi vào webmail có dạng:

```
[persona verification]
Run: 20261217-231406
At most 1500 characters, two or three sentences, saying the program is
waiting for the confirmation and continues as soon as it has it.

Persona verification link (open it in your browser):
https://...

---
Session left: 900s
Logins used today: 3/15
The link is only usable for: 240s
```

Dòng thứ ba là câu hướng dẫn của prompt, do model chép lại nguyên văn. Đây không phải lỗi hiển thị: chuỗi đó thật sự là nội dung model trả về và được ghép vào mail.

## 2. Đường đi của đoạn text

Chỉ một mail dùng LLM: mail persona. Ba mail còn lại (`[run summary]`, `[the run could not run]`, `[trigger reply]`) là template thuần.

`Functions/notify/mailer.py`:

1. `send_persona()` gọi `_draft_async(PROMPT.format(intro_max=INTRO_MAX))`.
2. `_draft_async` chạy `_draft` trong daemon thread với `asyncio.wait_for(..., timeout=LLM_TIMEOUT)`; timeout hoặc exception ⇒ `INTRO_TEMPLATE`.
3. `_draft` gọi `self.llm` nếu có (seam của test), không thì `_model_draft`; exception ⇒ `INTRO_TEMPLATE`; kết quả được strip rồi qua `_valid`; không hợp lệ ⇒ `INTRO_TEMPLATE`.
4. `_model_draft` tạo `local_llm().with_structured_output(_MailDraft)` (cache trên `self._model`) rồi `invoke(prompt).intro`. `_MailDraft` chỉ có một field `intro: str`.
5. `BODY_TEMPLATE.format(intro=...)` ghép intro với link, số login và TTL do template viết.

Hằng số liên quan: `INTRO_MAX = 1500`, `LLM_TIMEOUT = 10.0` (`mailer.py:44-45`).

Model khai báo ở `Functions/generation/llm/models.py:16`:

```python
MODEL = "hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M "
```

- 230M tham số, Q4_K_M, context 128k; `TEMPERATURE = 0.6`, `num_ctx=8192`, `num_predict=512`, `reasoning=False`, `keep_alive="15m"`.
- Chuỗi có dấu cách cuối. Ollama vẫn resolve được (đo thật, gọi thành công), nhưng tên lệch so với tag trên server.
- `local_llm()` nhận `temperature` chứ không nhận `model`: model là hằng của module, dùng chung với đường sinh readable-alpha.

Prompt hiện tại (`mailer.py:103-111`):

```
You write the opening of an email that tells the operator of a quant research
program that the BRAIN platform is waiting for a browser confirmation
(persona verification).
Answer in English, prose, no markdown.
intro: at most {intro_max} characters, two or three sentences, saying the
program is waiting for the confirmation and continues as soon as it has it.
Do not invent numbers, file names or paths — the program adds those itself.
```

Nó được gửi thành một message duy nhất, không có system role, không có ví dụ mẫu.

Cổng `_valid` (`mailer.py:218-224`) chỉ loại ba thứ: intro rỗng, dài hơn `INTRO_MAX`, hoặc chứa code fence. Câu chép lại hướng dẫn đáp ứng cả ba nên được gửi đi.

## 3. Đo thật

Sáu lần chạy đúng prompt trên, không sửa gì:

**Đường structured (`with_structured_output(_MailDraft)`):**

| # | `intro` |
|---|---|
| 1 | `At most 1500 characters, two or three sentences, saying the program is waiting for the confirmation and continues as soon as it has it. Do not invent numbers, file names, or paths — the program adds those themselves.` |
| 2 | `The BRAIN platform is waiting for the confirmation of a persona verification, a process that ensures accurate and secure identity assessment.` |
| 3 | `At most 1500 characters, two or three sentences, saying the program is waiting for the confirmation and continues as soon as it has it.` |

**Đường plain (`invoke(prompt).content`):**

| # | `intro` |
|---|---|
| 4 | `At most 1500 characters, two or three sentences, describing the BRAIN platform's waiting for persona verification. The program emphasizes the importance of accurate information, ...` (dài, lan man) |
| 5 | `At most, a QR code links to the BRAIN research platform for persona verification, which is waiting for confirmation. ...` (bịa chi tiết không có thật) |
| 6 | `At most 1500 characters, two or three sentences, saying the program is waiting for the confirmation and continues as soon as it has it. ...` |

Tóm lại: 4/6 chép hướng dẫn, 1/6 bịa, 1/6 chung chung nhưng không sai. Không lần nào nói đúng ý "chương trình đang chờ xác nhận và tiếp tục ngay khi có".

Các model có sẵn trên server Ollama lúc đo: `LiquidAI/lfm2.5-1.2b-instruct:q4_0` (1.2B), `gemma3:270m`, `smollm2:135m-instruct-q4_0`, và model 230M ở trên.

## 4. Nguyên nhân, xếp theo mức chắc chắn

1. **Model quá nhỏ cho prose có ràng buộc.** 230M, và các lần trả lời cho thấy nó không phân biệt "hướng dẫn" với "nội dung cần sinh". Có bằng chứng trực tiếp ở §3.
2. **Không có system role.** Toàn bộ prompt là một human message; model nhỏ thường chỉ coi system message là luật.
3. **Không có few-shot.** Không có ví dụ nào cho thấy một intro hợp lệ trông thế nào.
4. **Nhãn `intro:` chính là chuỗi bị chép.** Model bắt chước văn bản ngay trước chỗ nó phải điền.
5. **Temperature 0.6, không cache.** Cùng một alpha ra văn bản khác nhau mỗi lần, chất lượng dao động.
6. **`_valid` là cổng hình thức.** Nó bắt code fence và độ dài, không bắt "chép lại prompt" hay "bịa chi tiết".
7. **Test không chạm model thật.** Mọi test dùng seam `llm=` với chuỗi cố định, nên không test nào phát hiện được chất lượng văn bản.

## 5. Ràng buộc thiết kế không được phá

- **Dữ kiện do template viết, prose do model viết.** Link, số login, TTL, tên run không bao giờ do model sinh. Model chỉ được viết `intro`. Đây là ranh giới bảo mật: model bịa không thể đặt link sai vào mail.
- **Fail-closed.** Model không có, treo, hoặc trả rác ⇒ `INTRO_TEMPLATE`.
- **Timeout 10 s, thread daemon.** Model treo không được giữ process sống hay chặn run.
- **Mail đi trong thread của mail trigger.** Subject `Re: ...`, có `In-Reply-To` / `References`; mail của server mang header `X-Brain-Trigger: server` để watcher không đọc nó như lệnh.
- **Một factory duy nhất cho `ChatOllama`** (`local_llm()`). Nếu mailer cần model riêng thì thêm tham số `model=` vào factory, không tạo `ChatOllama` thứ hai ở call site.
- **Ràng buộc thời gian:** persona link sống `PERSONA_TIMEOUT_SECONDS = 240` giây; intro tệ làm giảm độ tin vào chính link đó.

## 6. Đã loại trừ

- Không phải lỗi SMTP hay thread: mail tới đúng hộp thư, đúng thread, đúng header.
- Không phải lỗi template: link và số đếm in đúng.
- Không phải timeout: 6 lần gọi mất tổng cộng khoảng 2.4 s.
- Không phải thiếu model trên server: model 230M có mặt và trả lời.
- Không phải code fence: không lần nào có ` ``` `.

## 7. Câu hỏi mở

1. Với model ≤ 1.2B, cấu trúc prompt nào (system + few-shot sai/đúng + human ngắn) là đủ để thoát khỏi kiểu chép hướng dẫn? Có cần constrained decoding / grammar không?
2. Nên đổi model riêng cho mailer (`lfm2.5-1.2b-instruct` có sẵn) hay giữ một model cho cả project? Nếu đổi, thêm tham số `model=` vào `local_llm()` có ảnh hưởng đường sinh alpha không?
3. Có nên bỏ LLM khỏi mail persona và dùng template thuần? `INTRO_TEMPLATE` hiện tại là câu tiếng Anh hoàn chỉnh: *"The BRAIN session of this run is about to expire. Open the link below in your browser and verify the persona; the run continues right after."* Trong 6 lần đo, model chưa lần nào viết tốt hơn câu này.
4. `_valid` nên kiểm thêm gì để bắt được "intro chép lại prompt" một cách tổng quát (không hard-code chuỗi), mà không loại oan intro tốt?
5. Có nên hạ temperature cho riêng đường mail (tham số đã có sẵn) thay vì đổi model?
