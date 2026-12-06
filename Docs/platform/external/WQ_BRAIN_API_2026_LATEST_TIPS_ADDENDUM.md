# WorldQuant BRAIN API — Latest Practical Tips Addendum for Coding Agents

**Ngày rà soát:** 2026-11-19 (Asia/Ho_Chi_Minh)  
**Kèm tài liệu gốc:** `WQ_BRAIN_SUBMISSION_API_AGENT_HANDOFF.md`  
**Mục tiêu:** sử dụng API hiệu quả và đáng tin cậy cho sensor-first research / controlled simulations / submission review, **không** tự động sinh expression hàng loạt hay submit vô điều kiện.

## 0. Quy tắc nguồn và phạm vi

- `CURRENT OFFICIAL` = documentation/UI trong account BRAIN hiện tại. Không có tài liệu authenticated API hiện hành nào được kiểm tra bằng account người dùng trong nghiên cứu này.
- `THIRD-PARTY LIVE-OBSERVED` = repo khẳng định đã kiểm tra bằng DevTools/HTTP capture; **không** trở thành official chỉ vì repo dùng từ "official".
- `COMMUNITY IMPLEMENTATION` = kinh nghiệm thiết kế của OSS; ví dụ concurrency=3 chỉ là quan sát/cấu hình của một số tài khoản, không phải limit áp dụng toàn cầu.
- `ENGINEERING RECOMMENDATION` = cách thiết kế agent được khuyến nghị; không phải endpoint contract.
- Mọi thao tác chỉ thực hiện trên tài khoản được phép, theo các điều khoản BRAIN áp dụng. Không dùng TLS impersonation/giải CAPTCHA để né anti-bot, không tạo nhiều tài khoản nhằm né quota.

## 1. Những discovery quan trọng, có hành động cụ thể

| Nhóm | Phát hiện / bằng chứng | Hành động cho agent |
|---|---|---|
| Schema | `GET /operators` trả array; `GET /data-fields` trả `{count,results}`; `GET /users/self/alphas` trả DRF `{count,next,previous,results}` — SDK capture 2026-05/06 | Parser riêng theo endpoint, không một global `result.data` extractor |
| Metadata | `GET /data-fields` có `dateCreated` theo độ chính xác tháng trong ghi nhận 2026-06-11 | Cache catalog có `fetched_at`; diff additions, không suy đoán field tồn tại trên account |
| Search | `/users/self/alphas` hỗ trợ token filter kiểu `is.sharpe>=1.25` *không* phải `is.sharpe__gte=1.25` — live capture 2026-06-07 | Ưu tiên server-side filtering và phân trang |
| Pre-submit | `GET /alphas/{id}/correlations/self` trả `min`, `max`, `records` để gate trước khi POST submit — SDK live 2026-05-19 | Chỉ đánh giá đủ điều kiện khi giá trị đã tính xong; ngưỡng account/UI quyết định; mặc định tài liệu là `<0.7` |
| Async | `Retry-After` có thể là chuỗi float (`"5.0"`); `503 + Retry-After` hoặc `200 empty + Retry-After` = đang chạy ở *một số endpoint* | Parse float; endpoint-specific long-poll, không mặc định mọi 503 đều là success |
| Submit | `POST /alphas/{id}/submit` có thể trả `503` như queued; `303` khi đã in-flight — SDK capture | Giữ state, GET-poll, không blind POST-retry; kiểm tra kết quả cuối |
| Checks | `POST /alphas/{id}/check` cho HTTP 405; dùng `GET` | Fail fast theo method, test fixtures |
| Checks | `SELF_CORRELATION` trên `GET /alphas/{id}` có thể vẫn PENDING nếu alpha chưa submit | Phân biệt pre-submit corr endpoint với kết quả submit endpoint |
| Validation | Check `WARNING` và trường `message` tồn tại; không chỉ PASS/FAIL — SDK 2026-05-31 | Check result union: PASS / FAIL / PENDING / WARNING / ERROR / unknown |
| Schemas | Có metadata đổi từ scalar thành object (`Team` ghi nhận 2026-05-18) | Dùng `unknown`/flexible JSON cho field phụ, lưu raw payload và schema-version |
| 403 | DRF 403 có `detail` có thể là `permission_denied`, không phải ban — SDK thay đổi classification 2026-06 | Dừng endpoint không có quyền; đừng relogin vô hạn / coi mọi 403 là banned |
| Discovery | `GET /users/self/messages` có `ANNOUNCEMENT`, `NOTIFICATION` (capture 2026-05-27); dataset announcements ở `ANNOUNCEMENT` | Sync thông báo, phát hiện thay đổi dataset/feature |
| Submitted library | `GET /users/self/alphas` + `status` + `limit`/`offset`/`next` | Index Alpha ID và code/settings/hash; không chạy lại duplicate |
| Pool comparison | `/users/self/alphas/{id}/before-and-after-performance` được SDK báo cáo live 2026-07-03; contest variant `/competitions/{cid}/alphas/{id}/before-and-after-performance` | Compare yearly *overlapping periods*, không so chênh lệch tổng khi backtest windows khác nhau |
| Metadata mutation | `PATCH /alphas/{id}`; `regular.description` nằm dưới `regular` (live 2026-07-02); `tags` ở top-level | Dùng PATCH có field mask, không overwrite metadata chưa đặt; conditional policies phụ thuộc chương trình |
| Quota day | Go SDK ghi nhận ngày BRAIN lật tại **3 AM US/Eastern**, không phải midnight địa phương | Dùng America/New_York timezone; xác minh clock trên account trước khi dựa vào budget reset |
| MCP | `mcp-server-worldquantbrain` v0.2.2 xuất hiện trên PyPI ngày **19/11/2026** | Xem như lựa chọn triển khai, **không** giả định submit/multi-sim được live-tested đầy đủ |

## 2. Tối ưu simulation: phân biệt batch và concurrency

### Phần được ghi nhận

- Tài liệu BRAIN được **mirror công khai** cho biết `Multi-Simulation` có thể chứa **tối đa 10 Alpha, chạy lần lượt/sequentially trong batch**. Đây là hướng dẫn được gán nguồn tới trang tài liệu nội bộ BRAIN, nhưng chưa được xem trực tiếp trong account người dùng.
- Một vài repository 2026 dùng **3 concurrent requests/jobs** cho account thường. Nguồn khác ghi giới hạn khác theo account tier. Không coi `3` hay `10` là hardcoded official system-wide cap.
- Batch 10 ≠ 10 chạy song song. Lên lịch batch và số active simulation jobs là hai chiều riêng.

### Khuyến nghị

1. Probe capabilities/permissions, nếu có `multi-simulation` thì bật theo flag; nếu không thì dùng single `POST /simulations`.
2. Dùng `max_active_jobs` cấu hình (bắt đầu thận trọng, tăng chỉ khi được account/platform cho phép), semaphore xuyên các workers/process trên cùng account.
3. Hàng đợi bền vững: `CREATED -> POSTED -> RUNNING -> COMPLETE/FAILED/TIMED_OUT`; lưu simulation URL + IDs ngay khi nhận response.
4. Tắt tự tạo grid trên field/operator. Với WorldQuant project này, chỉ dispatch tối đa 1–2 **controlled hypothesis tests** mỗi round dựa trên field đã xác nhận.
5. Hàng đợi phải có `cancel`, `resume`, `max_attempts`, `cooldown_until` và deadline cho mỗi job.

## 3. HTTP reliability contract (engineering recommendation)

**Do not blindly retry unsafe POST**. Đề xuất tách transport error, rate-limit, long-poll, permission, validation và business fail.

```python
from enum import Enum
from datetime import datetime, timezone
import random

class Action(Enum):
    POLL = 'poll'
    RETRY_SAFE = 'retry_safe'
    AUTH_ACTION_REQUIRED = 'auth_action_required'
    PERMISSION_DENIED = 'permission_denied'
    VALIDATION_FAIL = 'validation_fail'
    STOP = 'stop'


def retry_after_seconds(headers, default=5.0):
    raw = headers.get('Retry-After')
    if raw is None:
        return default
    try:
        return max(0.0, float(raw))  # Handles '5.0' and '0.5'
    except (TypeError, ValueError):
        return default  # Header may not be numeric; use conservative fallback

# Pseudocode; classification must be ENDPOINT-SPECIFIC:
# GET /simulations/{id}, GET /alphas/{id}/submit, GET /.../correlations/self
# may use distinct 200-empty/503 + Retry-After long-poll handshakes.
# 401 -> one authorized re-auth attempt; 403 -> inspect structured detail.
# 429 -> respect Retry-After + per-account cooldown.
# POST timeout / 303 / submit 503 -> reconcile via GET before any new POST.
```

**Đặc biệt:** `429 {"detail":"THROTTLED"}` được một SDK gắn với sự cố subsystem submission/correlation; đó là quan sát của một tác giả, **không** contract official. Nên dừng/circuit-breaker sau lặp lại, không tăng tốc retry.

## 4. Server-side filter đúng wire format

Go SDK ghi nhận cách filter dưới đây từ request thật:

```text
GET /users/self/alphas?status=UNSUBMITTED&is.sharpe%3E%3D1.25&is.fitness%3E%3D1&is.turnover%3C%3D0.7
```

Những fragment `is.sharpe%3E%3D1.25` không phải key=value. Nếu dùng `requests.params` dạng dict thông thường hoặc `is.sharpe__gte=1.25`, có thể tạo request không được backend chấp nhận. Hãy viết test cho URL serializer. Threshold ở ví dụ chỉ **minh họa**, không universal submission rules.

## 5. Safe submit state machine

```text
ALPHA_EXISTING
  -> READ_METADATA
  -> CHECK_IN_SAMPLE
  -> CHECK_IS_FINAL (FAIL/PENDING/ERROR => stop/defer)
  -> CHECK_SELF_CORRELATION (unknown => defer; over threshold => stop)
  -> OPTIONAL_COMPARE_POOL (period overlap)
  -> HUMAN_APPROVAL
  -> POST_SUBMIT_ONCE
  -> POLL_GET_SUBMIT
  -> INSPECT_FINAL_ALPHA
  -> CONFIRMED_ACTIVE | REJECTED | STILL_PENDING | UNKNOWN
```

- HTTP 201/503/303 tại submit **không** đủ để gọi thành công.
- Không chỉ dựa vào `GET /alphas/{id}.is.checks[*].SELF_CORRELATION` ở trạng thái UNSUBMITTED.
- `GET /alphas/{id}/correlations/prod` có thể `403` tùy account; không vòng lặp vô hạn. Submission production-correlation check có thể vẫn fail dù pre-submit self-corr pass.
- Logs phải có alpha ID, job ID, response code, correlation max, check status, gate decision, timestamps, `request_id` nếu server cấp; **không** log credentials/cookies.

## 6. Dedupe / local ledger / cache

- Khóa duy nhất cho simulation: `canonical_expression + region + universe + delay + neutralization + decay + truncation + pasteurization + nanHandling + unitHandling + other settings affecting output`, cộng account/tier nếu cần. Hash cả config chuẩn hóa; đừng chỉ hash text expression.
- Tạo `simulations`, `alpha_checks`, `submissions`, `fields_catalog`, `api_observations` tables. Dùng SQLite WAL khi một máy/nhóm workers nhỏ; không có cross-host coordination nếu không có database/lock chung.
- Lưu raw response (redacted) cùng parser version; test replay các status 200/201/303/400/401/403/405/429/503, 200 empty + Retry-After, timeout.
- Cache `/operators`, `/data-fields` theo region/universe/delay/tier; ETag nếu server hỗ trợ, TTL và manual invalidation; kiểm tra `dateCreated` để phát hiện field mới, không đoán field xuất hiện trong account.
- Catalog và research logs tách biệt; **không** giả định biết toàn bộ BRAIN fields qua một public repo.

## 7. Khi chọn MCP / SDK (tháng 11/2026)

| Candidate | Điểm mạnh | Rủi ro |
|---|---|---|
| `wh0amibjm/brainapi-go-sdk` (2026) | Protocol notes với live fixtures; stable JSON CLI, error taxonomy, read-only-by-default MCP | Không chính thức; một số feature/tier khác nhau; đọc source/fixtures trước khi dùng |
| `tukorama/mcp-server-worldquantbrain` PyPI **0.2.2** ngày 19/11/2026 | Python MCP và LangGraph tools, auth user-assisted, ledger/catalog cache | Maintainer nói multi-sim, update, submit, prod-corr chủ yếu mới đối chiếu response clients khác; tránh assume fully live-tested |
| `aaditya-v-more/worldquant-orchestrator` | Pacing `Retry-After`, configurable budgets/jitter, CLI agent workflow | Không coi repo defaults là limit BRAIN |
| `angel4angelov-glitch/wq-alpha-pipeline` | Dedupe SQLite, bounded active futures, persisted results | Template-grid brute force không hợp hypothesis-first protocol của project này; chỉ học orchestration |

**Safety defaults:** MCP dùng read-only tools mặc định; write tools được bật riêng; submit cần explicit confirmation; không để AI tự chọn Alpha rồi tự POST hàng loạt.

## 8. Điều cần cập nhật trong handoff cũ

1. Bổ sung `GET /users/self/alphas` **comparison filter syntax** và encoder đặc biệt.
2. Bổ sung `GET /users/self/messages` để phát hiện dataset/feature release.
3. Bổ sung pool before/after endpoint và cảnh báo khác time window.
4. Bổ sung `PATCH /alphas/{id}` dưới `regular.description` (chỉ nếu cần mutation properties).
5. Bổ sung multi-simulation batch <=10 **sequential** (source BRAIN mirror) và concurrency **account-specific**.
6. Bổ sung check enum `WARNING` + `message`; 403 `permission_denied` ≠ ban.
7. Bổ sung daily budget rollover 3 AM US/Eastern dưới nhãn third-party observation.
8. Bổ sung MCP 0.2.2 ngày 19/11/2026 với cảnh báo validation.
9. Bổ sung endpoint-shaped response parsers + schema-drift fixtures + backend-regression tests.

## 9. Acceptance tests cho coding agent

- [ ] `retry_after_seconds({"Retry-After":"5.0"}) == 5.0` và `"0.5" == 0.5`.
- [ ] 503 trên GET correlation/submit khi có `Retry-After` được poll đúng; 503 trên endpoint khác không tự coi thành queued.
- [ ] 200 empty body + `Retry-After` không bị decode JSON sai.
- [ ] 303 submit redirect không tự follow URL bất hợp lệ; reconcile theo GET.
- [ ] `GET /check` chạy; `POST /check` không được gọi.
- [ ] Unsupported/permission 403 thoát an toàn; 401 có giới hạn auth retry.
- [ ] 429 cool-down shared across concurrent jobs.
- [ ] `WARNING` không bị mất `message`; `PENDING` != PASS.
- [ ] Filter raw token wire format đúng; phân trang đầy đủ.
- [ ] Mọi `POST /submit` phải có phê duyệt; crash-resume không double-post.
- [ ] Simulation hash bao gồm expression + *all* settings.
- [ ] Before/after chỉ so overlapping years.
- [ ] Không tự động backfill NaN hoặc tạo Alpha ngẫu nhiên vì batch rẻ hơn.

## 10. Nguồn và thứ tự kiểm chứng

1. Frontend-observed API inventory (2026-04): https://github.com/zeron-G/worldquant-alpha-research-agent/blob/main/docs/API_RESEARCH.md
2. Chrome DevTools live-captured protocol (2026-05/06): https://github.com/wh0amibjm/brainapi-go-sdk/blob/main/docs/protocol.md
3. SDK changelog (thêm pool comparison + metadata properties 2026-07): https://github.com/wh0amibjm/brainapi-go-sdk/blob/main/CHANGELOG.md
4. SDK README / MCP safety gating: https://github.com/wh0amibjm/brainapi-go-sdk
5. BRAIN Multi-Simulation doc *mirror* (không phải official site đọc trực tiếp): https://github.com/Lovevaishnav0820/brain-mcp-docs/blob/main/multi-alpha-simulation.md
6. MCP release **0.2.2, Nov 19 2026**, metadata trên PyPI: https://pypi.org/project/mcp-server-worldquantbrain/0.2.2/
7. MCP tool set/limitations: https://github.com/tukorama/mcp-server-worldquantbrain
8. WQO pacing/configurable budgets: https://github.com/aaditya-v-more/worldquant-orchestrator/blob/main/docs/cli-reference.md
9. SQLite ledger bounded dispatcher example: https://github.com/angel4angelov-glitch/wq-alpha-pipeline

**Điểm dừng:** mọi cơ chế khác với API/UI đang quan sát trên account thật phải được ghi `SCHEMA_DRIFT_OR_ACCOUNT_DIFFERENCE`, lưu payload redacted, và tạm ngưng mutation/submit cho đến khi xác minh.
