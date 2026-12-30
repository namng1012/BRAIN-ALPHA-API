# Design review: Persona mail composition

Trạng thái: **đề xuất, chưa chốt, chưa code**. Báo cáo này trả lời proposal *Constrained Sentence Composition for Persona Email* (2026-12-18). Không có dòng code nào bị sửa.

Bối cảnh trước đó: [`local-llm-mail-intro.md`](local-llm-mail-intro.md) (chỉ mail intro) và [`local-llm-open-questions.md`](local-llm-open-questions.md) (toàn bộ local LLM).

## 1. Hiện trạng liên quan

| Thành phần | Vị trí | Hành vi hiện tại |
|---|---|---|
| Prompt | `Functions/notify/mailer.py:103-111` (`PROMPT`) | một chuỗi, một human message, không system role, không ví dụ |
| Sinh intro | `mailer.py:196-199` (`_model_draft`) | `local_llm().with_structured_output(_MailDraft).invoke(prompt).intro`, model được cache ở `self._model` |
| Schema | `mailer.py:16-20` (`_MailDraft`) | một field `intro: str` — prose tự do |
| Cổng | `mailer.py:218-224` (`_valid`) | loại rỗng, > `INTRO_MAX = 1500`, có ` ``` ` |
| Timeout | `mailer.py:226-244` (`_draft_async`) | `asyncio.wait_for(..., LLM_TIMEOUT = 10.0)` trong daemon thread |
| Fallback | `mailer.py:201-216` (`_draft`) | exception / timeout / invalid ⇒ `INTRO_TEMPLATE` (`mailer.py:49-52`) |
| Seam của test | constructor `llm=` | callable `prompt → intro` (string), 10 chỗ dùng trong `tests/test_notify_offline.py` |
| Template | `mailer.py:78-90` (`BODY_TEMPLATE`) | link, số login, TTL, dòng run do template chèn |

Model: `Functions/generation/llm/models.py:14` (`MODEL`), `:18` (`local_llm(temperature=TEMPERATURE)`), `TEMPERATURE = 0.6`, `num_ctx=8192`, `num_predict=512`.

Đo được (§ của hai tài liệu trên): 6 lần gọi prompt hiện tại, 4 lần model chép lại hướng dẫn, 1 lần bịa chi tiết, 1 lần chung chung.

## 2. Trả lời 6 câu hỏi review

### 2.1 Có tái dùng enum selection sẵn có trực tiếp không?

**Một phần.** Cơ chế có thật là `llm.bind(num_predict=N).with_structured_output(schema)` với `schema = create_model(..., choice=(Literal[ids], ...))` (`Functions/generation/llm/builder.py:187-190`, `:207-211`). Nó tái dùng được **nguyên xi** cho một lệnh chọn.

Nhưng nó **không** tái dùng được ở dạng "3 field enum trong 1 call" mà không thêm thứ mới: hiện chỉ có schema một field. Ba field `Literal` trong một `BaseModel` là hợp lệ với pydantic và `with_structured_output`, nhưng đó là một dạng chưa từng chạy với model 230M trong dự án này, nên chưa có bằng chứng.

Cũng lưu ý: seam `llm=` của test là `prompt → string` và được 10 test dùng. Đổi nó thành `messages → selection` sẽ phá cả 10. Cách giữ seam: composition nằm **bên trong** `_model_draft`, còn `_draft` / `_valid` / seam không đổi (§4).

### 2.2 Tổ chức library, selector, validator, composer

Đề xuất tách theo trách nhiệm, cùng file `mailer.py` (Rule 02: không tạo file mới khi code vừa một file):

```python
SENTENCES = {
    "opening":    {"A1": "...", "A2": "...", "A3": "..."},
    "instruction": {"B1": "...", "B2": "...", "B3": "..."},
    "continuation": {"C1": "...", "C2": "...", "C3": "..."},
}
COMPONENTS = ("opening", "instruction", "continuation")
INCOMPATIBLE = frozenset({("A1", "B3"), ...})
```

- **Library**: dữ liệu thuần, không logic.
- **Selector**: `_model_draft` dựng schema từ library và gọi model; trả dict id.
- **Validator**: kiểm id có trong library, đủ ba component, không có cặp `INCOMPATIBLE`, không trùng câu.
- **Composer**: `" ".join(SENTENCES[c][ids[c]] for c in COMPONENTS)`.

### 2.3 Mọi tổ hợp có tự nhiên và chính xác không?

**Không.** Đây là điểm yếu nhất của proposal như viết ra. 27 tổ hợp, và thư viện tự mâu thuẫn về từ vựng:

- `persona` xuất hiện ở cả A1, A2, A3 và B3.
- `verification` xuất hiện ở A1, A2, A3, B2, C2.
- `continue` xuất hiện ở A3, C2, C3.
- `run` xuất hiện ở A2, A3, C1.
- `verify` / `verified` ở B3 và C1 là cùng gốc.

Ví dụ tổ hợp xấu: A3 + C3 → *"Persona verification is required to continue the run. Once confirmed, the program will continue automatically."* (`continue` hai lần). A1 + B2 → *"BRAIN is waiting for your persona verification. Complete your verification using the link below."* (`verification` hai lần).

Nếu áp luật "không lặp lại content word" thì chỉ còn 9/27 tổ hợp hợp lệ, và B2 / B3 gần như không bao giờ dùng được. Như vậy proposal hoặc phải viết lại thư viện cho từ vựng rời nhau, hoặc phải giữ một bảng `INCOMPATIBLE` viết tay mà hầu hết các cặp đều nằm trong đó.

### 2.4 Có thêm phức tạp không cần thiết không?

**Có, ở dạng 3 × 3.** Chi phí mới: thư viện, bảng tương thích, validator, composer, test cho 27 tổ hợp. Lợi ích thông tin so với `INTRO_TEMPLATE` hiện tại: gần như bằng không — cả ba A nói "đang chờ", cả ba B nói "mở link", cả ba C nói "sẽ tiếp tục". Người vận hành không học thêm được gì từ việc nó là A2 hay A3.

`INTRO_TEMPLATE` hiện tại là: *"The BRAIN session of this run is about to expire. Open the link below in your browser and verify the persona; the run continues right after."*

### 2.5 Giữ threading, bảo mật, timeout, fallback

Không có gì trong proposal chạm tới chúng, nếu triển khai đúng chỗ:

- Threading (`_reply_subject`, `In-Reply-To`, `References`, `X-Brain-Trigger`) nằm ở `_send` và `send_persona`, ngoài vùng sửa.
- Bảo mật: model vẫn chỉ viết phần prose; link, số login, TTL vẫn do `BODY_TEMPLATE`.
- Timeout 10 s: giữ nguyên `_draft_async`.
- Fallback: mọi lỗi ⇒ `INTRO_TEMPLATE`, đúng như `_draft` đang làm.

### 2.6 Schema gọn hơn có giúp model 230M không?

**Có.** Với 230M, càng ít bậc quyết định càng tốt. Ba field enum rời là ba chỗ để sai độc lập, và một chỗ sai làm mất cả câu. Một field duy nhất `choice: Literal["p1", ..., "p6"]` (mỗi id là một đoạn văn hoàn chỉnh) chỉ có một bậc, `num_predict=8`, và không thể sinh ra tổ hợp không tương thích.

## 3. Phản biện: hai phương án đơn giản hơn

### Phương án A (khuyến nghị): enum chọn một đoạn văn hoàn chỉnh

- Thư viện gồm **6 đoạn văn viết tay**, mỗi đoạn 2–3 câu, tự nhiên và tự tương thích (người viết đọc cả đoạn).
- Model chọn 1 trong 6 bằng enum một field.
- Không có composer, không có bảng tương thích, không có tổ hợp xấu.
- Vẫn dùng LLM, đúng yêu cầu.

### Phương án B: bỏ LLM khỏi mail persona

`INTRO_TEMPLATE` đã là câu hoàn chỉnh; trong 6 lần đo, model chưa lần nào viết tốt hơn. Mail persona là mail đòi hành động trong 240 s (`PERSONA_TIMEOUT_SECONDS`) — nó cần câu rõ, không cần câu đa dạng. Đây là phương án rẻ và bảo đảm nhất, nhưng **không** còn LLM nên có thể nằm ngoài yêu cầu của operator.

### Phương án C: 3 × 3 như proposal, đã sửa thư viện

Giữ được nếu thư viện được viết lại cho từ vựng rời nhau và có test cho **toàn bộ** 27 tổ hợp (một test đọc hết ma trận và kiểm không lặp content word). Nhiều việc hơn A, ít lợi ích hơn A.

## 4. Kiến trúc chi tiết của phương án A (nếu operator duyệt)

### Data flow

```
send_persona(link, stats)
  └─ _draft_async(PROMPT)                     # không đổi
       └─ _draft(prompt)                     # không đổi
            ├─ llm seam (test) ─────────────► string, qua _valid, như cũ
            └─ _model_draft()                # SỬA
                 ├─ local_llm(temperature=0.2)        # factory giữ nguyên
                 ├─ .bind(num_predict=64)
                 ├─ .with_structured_output(_IntroChoice)   # 1 field enum
                 ├─ .invoke([system, human])                # system + human ngắn
                 └─ PARAGRAPHS[choice]  ──────► intro
       └─ _valid(intro)                      # giữ nguyên, lưới an toàn cuối
  └─ BODY_TEMPLATE.format(intro=..., link=..., ...)   # không đổi
```

- `self._model` cache giữ nguyên, nhưng phải dựng lại với `temperature=0.2`.
- Schema: `class _IntroChoice(BaseModel): choice: Literal[tuple(PARAGRAPHS)]`.
- `llm=` seam giữ nguyên chữ ký, nên **không test cũ nào phải sửa**.
- `_valid` giữ nguyên: một đoạn văn trong library mà quá 1500 ký tự là lỗi của library, không phải của model.

### Prompt đề xuất

```
system: You pick one paragraph of an email. Answer with one id, nothing else.
        Never repeat these instructions. Never add facts, links or numbers.
human:  The operator must confirm their identity in the browser for the BRAIN
        run to continue. Pick the clearest paragraph:
        p1: ...
        p2: ...
        ...
```

Human ngắn, **không** còn nhãn `intro: at most 1500 characters...` — chính chuỗi đó là thứ model 230M đang chép lại.

### File bị ảnh hưởng

| File | Thay đổi |
|---|---|
| `Functions/notify/mailer.py` | `PROMPT` → `SYSTEM` + `HUMAN`; thêm `PARAGRAPHS`, `_IntroChoice`; sửa `_model_draft` |
| `tests/test_notify_offline.py` | thêm test: model chọn id hợp lệ ⇒ đúng đoạn; id lạ / exception / timeout ⇒ `INTRO_TEMPLATE`; library không đoạn nào > `INTRO_MAX` |
| `Docs/research/concept/llm-mail/persona-mail-composition-design.md` | chính file này |
| `Docs/system/notify/notify.md` | §3 nếu operator duyệt |

Không đụng: `Functions/generation/**`, `Functions/submit/**`, `Functions/trigger/**`, `local_llm()`.

### Ví dụ output

Với `p3` = *"BRAIN is waiting for you to confirm your identity in the browser. Open the link below and complete the check. The run resumes on its own once it goes through."*, mail là:

```
[persona verification]
Run: 20261218-001503
BRAIN is waiting for you to confirm your identity in the browser. Open the
link below and complete the check. The run resumes on its own once it goes
through.

Persona verification link (open it in your browser):
https://...

---
Session left: 900s
Logins used today: 3/15
The link is only usable for: 240s
```

### Failure modes

| Lỗi | Hành vi |
|---|---|
| Ollama không chạy | `exception` ⇒ `INTRO_TEMPLATE` (đã có) |
| Model trả id ngoài enum | structured output từ chối; nếu không, validator loại ⇒ `INTRO_TEMPLATE` |
| Model trả prose thay vì id | parse lỗi ⇒ `INTRO_TEMPLATE` |
| > 10 s | `asyncio.wait_for` ⇒ `INTRO_TEMPLATE` |
| Đoạn văn > 1500 ký tự | `_valid` loại ⇒ `INTRO_TEMPLATE`; đồng thời là bug của library, test phải bắt |
| Mail server từ chối | `_send` trả `False`, run đi tiếp (đã có) |

### Khuyến nghị

1. Chọn **phương án A** (6 đoạn, enum một field). Nó đáp ứng đúng mục tiêu của proposal với ít bậc quyết định nhất cho model 230M và không có lớp tương thích nào để bảo trì.
2. Nếu operator muốn giữ cấu trúc 3 thành phần vì lý do khác (ví dụ thay đổi từng phần sau này), thì đó là phương án C, và **bắt buộc** phải có test duyệt toàn bộ ma trận tổ hợp.
3. Tham số đề xuất `temperature=0.2`, `num_predict=64`: hợp lý và chưa được kiểm chứng. `num_predict=64` đủ cho một id; với ba field enum có thể cần nhiều hơn.
4. Trước khi code: đo thật 10 lần mỗi phương án với model 230M (đúng cách đã làm ở §3 của tài liệu trước) để biết id có được trả đúng hay không. Không có phép đo đó, cả A và C đều là giả thuyết.
