# Implementation: reliable LLM email reply

Trạng thái: **PARTIALLY COMPLETED**. Phần code của mail persona xong và đã kiểm chứng; hai test tích hợp của mail summary đỏ vì lý do có sẵn từ trước (mục 7), và server `brain-trigger.service` không restart được vì `/` đầy (mục 10).

## 1. Kiểm kê toàn bộ đường mail (từ source)

| Mail | Người gửi | Model tham gia? |
|---|---|---|
| Persona link (mỗi lần login / renew) | `Mailer.send_persona` ← `PersonaWatcher.run` (`watchers.py:65`), `SessionWatchdog` renew | **có** — chỉ đoạn mở đầu |
| Run summary | `Mailer.send_summary` ← `RunSummary.mail` (`summary.py:50`) | không |
| Run không khởi động được (login fail) | `Mailer.send_notice` ← `pipeline.py:213` | không |
| Session đã sống, không cần persona | `Mailer.send_answer` ← `pipeline.py:222` | không |
| Bắt đầu simulation (echo knobs) | `Mailer.send_answer` ← `pipeline.py:365` | không |
| Run dừng vì config sai | `Mailer.send_notice` ← `pipeline.py:443` | không |
| Trả lời trigger (knob sai / đã có run / STOP / report / verify) | `Mailer.send_answer` ← `mail_trigger.py:382-383` | không |

Chỉ **một** đường có LLM: persona link. Bốn loại mail kia là template thuần.

## 2. Vấn đề xác nhận ở mức source

- `_model_draft` để model viết prose tự do, schema `_MailDraft(intro: str)`.
- Prompt kết thúc bằng `intro: at most 1500 characters, two or three sentences...` — đúng đoạn đuôi mà model 230M chép lại (đo 2026-12-18: 4/6 lần chép, 1/6 bịa, 1/6 chung chung).
- Không có log khi fallback (im lặng).

Đã sửa cả ba.

## 3. File và hàm đã sửa

| File | Thay đổi |
|---|---|
| `Functions/notify/mailer.py` | `PARAGRAPHS`, `CHOICES`, `SYSTEM`, `HUMAN` (module-level); `Mailer.MAIL_TEMPERATURE = 0.2`, `Mailer.MAIL_NUM_PREDICT = 32`; `PROMPT = HUMAN`; `_model_draft` chọn enum một field và resolve id; `_draft` log lý do fallback; bỏ `_MailDraft`; `send_persona` gọi `_draft_async(self.PROMPT)` |
| `tests/test_notify_offline.py` | 2 test mới (resolve id, library hợp lệ) |
| `Docs/system/notify/notify.md` | §3 cập nhật theo hành vi mới |

**Không** sửa: `local_llm()` / `models.py`, đường generation, submit, evolve, SPA, trigger, threading, SMTP, timeout, `INTRO_TEMPLATE`.

## 4. Thư viện, prompt, schema

Thư viện = `PARAGRAPHS` trong `mailer.py`, 4 đoạn 2–3 câu, mỗi đoạn nói BRAIN đang chờ xác nhận persona trong browser và run tiếp tục sau đó. Không đoạn nào chứa link, số, code fence.

Schema (dựng lúc chạy, giống `builder.py`): `create_model("IntroChoice", choice=(Literal[("0","1","2","3")], ...))`.

```
system: You choose one paragraph of an email. Answer with the id of one choice,
        nothing else. Never repeat these instructions.
human:  The email tells the operator that BRAIN waits for a persona confirmation
        in the browser, and that the run goes on after it. Pick the clearest
        paragraph:
        0: ...
        1: ...
```

## 5. Validate và fallback

| Trường hợp | Kết quả |
|---|---|
| Ollama không chạy / exception | log `[notify] mail intro from the template: model failed (<Tên lỗi>)`, dùng `INTRO_TEMPLATE` |
| id ngoài enum / không resolve | `CHOICES.get(choice, "")` ⇒ rỗng ⇒ `_valid` loại ⇒ `INTRO_TEMPLATE` |
| Rỗng / > 1500 / có code fence | `_valid` loại ⇒ `INTRO_TEMPLATE` |
| > 10 s | `asyncio.wait_for` ⇒ `INTRO_TEMPLATE` (không đổi) |

Log chỉ ghi loại lỗi, không link, không credential. Không thêm retry, không nới timeout.

## 6. Bảo toàn hành vi

Subject, `In-Reply-To`, `References`, `X-Brain-Trigger`, link, số login, TTL, `Date`, SMTP và return value không bị chạm — diff chỉ ở phần prose. Seam `llm=` giữ chữ ký `prompt → string`, nên cả 10 test cũ dùng nó vẫn qua mà không sửa.

## 7. Test đã chạy

```
uv run pytest tests/test_notify_offline.py tests/test_mail_trigger.py tests/test_mail_thread.py \
  tests/test_mail_thread_integrity.py tests/test_mail_report_reply.py \
  tests/test_run_lifecycle_mail.py tests/test_stop_without_notify.py -q
→ 208 passed in 32.82s
```

Toàn bộ suite (trừ `tests/test_service.py`, xem dưới):

```
uv run pytest tests -q --deselect tests/test_service.py
→ 1077 passed, 1 skipped, 1 failed: tests/test_run_signals.py::test_a_run_that_is_stopped_with_sigterm_still_mails_its_csvs
```

Hai test đỏ, **cả hai đỏ trên cây HEAD sạch** (đã kiểm bằng `git stash` và bằng cách trả `mailer.py` về HEAD):

- `tests/test_mail_stop_integration.py::test_a_stop_mail_ends_the_run_and_the_run_still_mails_its_csvs`
- `tests/test_run_signals.py::test_a_run_that_is_stopped_with_sigterm_still_mails_its_csvs`

Cả hai là test tích hợp chạy `main.py` như tiến trình con; child gửi mail summary qua SMTP thật thay vì fake server (`[notify] mail not sent: the test must not reach the network`) và không sinh CSV. Lý do có thể là môi trường (máy đầy đĩa / cấu hình .env của máy). Không do thay đổi này. `tests/test_service.py` không chạy được vì `systemd-analyze verify` hỏng trên máy này.

## 8. Kiểm chứng với model local thật

`Mailer()._model_draft(HUMAN)` gọi 6 lần với `hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M`, `temperature=0.2`, `num_predict=32`:

```
0: The persona of this run still has to be verified. Follow the link below, ...
1: Persona verification is still pending. Use the link below ...
2: The persona of this run still has to be verified. ...
3: Persona verification is still pending. ...
4: Persona verification is still pending. ...
5: The persona of this run still has to be verified. ...
```

**6/6** hợp lệ, không chép prompt, không bịa, mỗi câu đều nằm trong thư viện. Trước đó (cùng model, prose tự do): 4/6 chép prompt, 1/6 bịa, 1/6 chung chung.

## 9. Còn chặn / quyết định của operator

- Hai test tích hợp ở mục 7 cần điều tra riêng (môi trường, không phải mailer).
- Mail summary / notice / answer: giữ template thuần. Cho LLM tham gia được không? Được, nhưng không có lý do: chúng mang số và danh sách file, và proposal yêu cầu không thêm blocking call. Đề xuất: **không mở rộng**.
- Thư viện 4 đoạn là điểm khởi đầu; operator có thể muốn thêm/bớt.

## 10. Vì sao không restart được

`brain-trigger.service` (user unit, `uv run main.py --serve --mail`) đang ở vòng auto-restart. `systemctl --user restart` trả về:

```
Failed to spawn 'start' task: Permission denied
brain-trigger.service: Failed with result 'resources'
```

Restart counter đã ở ~3486. Nguyên nhân khớp với môi trường: `/` (nvme0n1p6) **100% đầy, còn 0 byte**. Hệ điều hành không tạo được tiến trình mới khi không còn chỗ ghi. Đã **stop** unit để dừng vòng restart.

Cần operator: giải phóng chỗ trên `/` rồi chạy `systemctl --user start brain-trigger.service`. Đây là thao tác trên máy, không phải code.

(Một tiến trình `main.py --serve --mail` cũ, pid 2894429, vẫn chạy từ trước; nó không mang thay đổi mới cho đến khi được khởi động lại.)

## 11. Khuyến nghị

**ACCEPT** cho thay đổi mail persona: giữ nguyên seam, toàn bộ test mail cũ qua, 6/6 lần chọn đúng trên model thật, không đường bịa nào còn ghi được prose. **BLOCK** cho việc restart server cho đến khi `/` có chỗ trống.
