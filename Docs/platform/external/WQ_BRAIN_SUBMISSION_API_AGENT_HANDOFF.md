# WorldQuant BRAIN — API Submit Alpha: Technical Handoff for Coding Agent

> **Cập nhật nghiên cứu:** 2026-11-19 (Asia/Ho_Chi_Minh)  
> **Mục đích:** đặc tả kỹ thuật để coding agent triển khai **kiểm tra và submit Alpha đã có** trên tài khoản BRAIN của người dùng, không phải công cụ tự tạo Alpha ngẫu nhiên.  
> **Phạm vi kiểm chứng:** đối chiếu tài liệu, code và các báo cáo thử nghiệm công khai; **không** gọi API bằng session/tài khoản của người dùng; **chưa** xác nhận thực tế trên account hiện tại.  
> **Quan trọng:** Đây **không phải official OpenAPI specification** của WorldQuant. Nhiều chi tiết là reverse-engineered/observed từ frontend, SDK và cộng đồng. Khi có khác biệt, **BRAIN UI/API đang chạy trên tài khoản thật và tài liệu chính thức mới nhất thắng**.

## 0. TL;DR — những điều agent PHẢI hiểu

1. Endpoint submit được nhiều triển khai độc lập ghi nhận: **`POST https://api.worldquantbrain.com/alphas/{alpha_id}/submit`**.
2. Không gửi `POST /simulations` để *submit chính thức*: đó là lệnh chạy backtest. Đầu vào của `/submit` là **Alpha ID đã tồn tại**, không phải Fast Expression.
3. **`GET /alphas/{id}/check`** để chạy/đọc submission checks; **không POST** vào `/check` (các SDK đã quan sát `POST` trả `405 Method Not Allowed`).
4. **`GET /alphas/{id}/correlations/self`** có thể dùng làm pre-submit self-correlation probe; có thể trả `503 + Retry-After` hoặc `200 + body rỗng + Retry-After` khi chưa tính xong. Không phải tài khoản nào cũng có cùng quyền và cùng khả năng trả giá trị.
5. **`POST /alphas/{id}/submit` không phải giao dịch đồng bộ.** `200/201/202` có thể chỉ là tiếp nhận; một số code đã quan sát **`503` ở chính endpoint submit** biểu thị job đang được xếp hàng. Không coi HTTP thành công là đã `ACTIVE`.
6. Nếu đang xử lý, **`GET /alphas/{id}/submit`** để poll; sau đó **`GET /alphas/{id}`** để xác minh trạng thái độc lập. Cần bảo toàn các response thô để debug schema drift.
7. Tiêu chí xác minh submission **mạnh** trong các quan sát cộng đồng: `status == ACTIVE`, `dateSubmitted` khác null, `stage == OS`. `SUBMITTED` có thể xuất hiện như trạng thái chuyển tiếp; **không khẳng định hoàn tất chỉ dựa vào nó**.
8. Một Alpha vẫn có thể `UNSUBMITTED` sau `POST 201` vì `SELF_CORRELATION` bị từ chối. `PENDING` không phải `PASS`.
9. Không tự động retry `POST /submit` sau timeout/503/303 mơ hồ. Trước tiên poll GET và kiểm tra metadata; tránh double-submit và hao quota.
10. Phải hỗ trợ **dry-run / yêu cầu phê duyệt submit**, rate limiting, `Retry-After`, secret hygiene, logging có thể kiểm toán và kiểm tra điều khoản sử dụng BRAIN.

## 1. Chất lượng bằng chứng / thẩm quyền

| Nhãn | Nghĩa | Ghi chú |
|---|---|---|
| `BRAIN_OFFICIAL` | Docs/UI trực tiếp của WorldQuant BRAIN do người dùng cung cấp hoặc tự đối chiếu trong tài khoản | Ưu tiên cao nhất cho API mechanics/submission rules; ở đây **chưa có bản official API schema toàn diện** |
| `FRONTEND_OBSERVED_BY_THIRD_PARTY` | Repo báo cáo đã quan sát Chrome DevTools / production frontend | Có sức nặng cho endpoint/method, nhưng vẫn là **lời xác nhận của tác giả repo** |
| `SDK_OBSERVED_BY_THIRD_PARTY` | SDK có HTTP fixtures và thử nghiệm trên account của tác giả | Có ích cho status, retry, response shape; phải xác nhận lại trên account hiện tại |
| `COMMUNITY_REPORT` | README/blog/issue/pitfall của người dùng khác | Gợi ý, không phải guarantee |
| `DESIGN_RECOMMENDATION` | Quy tắc kỹ thuật đề xuất ở tài liệu này | Không được trình bày như platform rule |
| `UNKNOWN` | Chưa có bằng chứng đủ hoặc phụ thuộc account/version | Phải có probe, fallbacks, và log |

**Nguồn mạnh nhất trong khảo sát:**
- `zeron-G/worldquant-alpha-research-agent/docs/API_RESEARCH.md`: tác giả báo cáo đối chiếu official frontend **7–10/04/2026**, xác nhận `/authentication`, `/simulations`, `/alphas/{id}`, `GET /check`, `POST /submit`, `GET /submit`; nhấn mạnh không có reference công khai đầy đủ: https://github.com/zeron-G/worldquant-alpha-research-agent/blob/main/docs/API_RESEARCH.md
- `wh0amibjm/brainapi-go-sdk/docs/protocol.md`: tác giả báo cáo capture Chrome DevTools ngày **06/05/2026**, cập nhật hành vi correlation tới **19/05/2026** và filtering tới **07/06/2026**: https://github.com/wh0amibjm/brainapi-go-sdk/blob/main/docs/protocol.md
- `wh0amibjm/brainapi-go-sdk/README.md`: SDK, các endpoint, status/response gotchas, CLI/MCP: https://github.com/wh0amibjm/brainapi-go-sdk
- `jslijb/worldQuantAlpha/docs/project/SDD_pitfalls.md`: báo cáo **30/08/2026** về `201 != success` và kiểm tra ba trường trạng thái: https://github.com/jslijb/worldQuantAlpha/blob/main/docs/project/SDD_pitfalls.md
- `lanzhiwang/worldquantbrain/alpha2.py`: mẫu Alpha detail với `is.checks`/`stage`/`status`: https://github.com/lanzhiwang/worldquantbrain/blob/master/alpha2.py
- Trang điều khoản WorldQuant công khai (lưu ý: cần kiểm tra **đúng** điều khoản áp dụng cho BRAIN account): https://www.worldquant.com/terms-and-conditions/

**Cảnh báo xung đột đáng kể:** `Khdeng/WorldQuant-Alpha-Autosubmission/research/.../01_brain_api_research.md` (03/2026) liệt kê **`POST /alphas/{id}/check`**. Nguồn DevTools/SDK mới hơn (05/2026) cho biết `POST` đã thành `405`; vì vậy **triển khai `GET /check`**, ghi lại 405 nếu account có hành vi khác. Không loại toàn bộ nguồn cũ, chỉ quarantine claim HTTP method lỗi thời.

## 2. Base URL, xác thực, version headers

```text
BASE_URL = https://api.worldquantbrain.com
WEB_UI   = https://platform.worldquantbrain.com/
```

Các repo frontend/SDK quan sát:

```http
POST /authentication
Authorization: Basic <base64(email:password)>
Accept: application/json;version=2.0
```

- Backend sử dụng **session/cookie**, vì vậy sử dụng `requests.Session()` hoặc HTTP client hỗ trợ cookie jar.
- `POST /authentication` được SDK mô tả có đường thành công HTTP `201`; cũng có thể gặp `401`, account challenge hoặc yêu cầu can thiệp xác thực.
- Header `Accept: application/json;version=2.0` được repo 04/2026 ghi nhận ở JSON calls; riêng `OPTIONS /simulations` từng dùng `version=3.0`. **Không hardcode rằng mọi endpoint bắt buộc version này.**
- Không hardcode email/password trong source code, logs, prompts, crash reports; dùng secret store hoặc environment variables.
- Nếu account yêu cầu interactive CAPTCHA/2FA/Persona: dừng tại `AUTH_ACTION_REQUIRED`; không tự suy đoán cách bypass.
- `401`: kiểm tra hết hạn session và đăng nhập lại qua workflow hợp lệ; `403`: **không** mặc định là cookie lỗi (có thể ban/permission/check fail); ghi response body.

**UNKNOWN:** official authentication contract/CSRF requirements của mọi loại account tại 19/11/2026. Trước khi ghi mã production, dùng session của người dùng thực hiện các **read-only** request `GET /users/self` và `GET /alphas/{id}` để kiểm tra.

## 3. Danh mục endpoint liên quan (chỉ định bản chất từng cái)

| Method | Path | Chức năng | Độ chắc chắn |
|---|---|---|---|
| `POST` | `/authentication` | Đăng nhập | Frontend/SDK observed |
| `GET` | `/authentication` | Probe authentication | SDK observed |
| `DELETE` | `/authentication` | Đăng xuất | SDK observed |
| `GET` | `/users/self` | Thông tin/permission account | SDK observed |
| `GET` | `/users/self/alphas` | Liệt kê Alpha sở hữu; phân trang | SDK observed |
| `OPTIONS` | `/simulations` | Metadata và choices settings nếu account hỗ trợ | Frontend observed |
| `POST` | `/simulations` | Tạo simulation mới (KHÔNG phải submit chính thức) | Frontend/SDK observed |
| `GET` | `/simulations/{simulation_id}` | Theo dõi simulation | SDK observed |
| `GET` | `/alphas/{alpha_id}` | Alpha detail, IS metrics, checks, submission metadata | Frontend/SDK observed |
| `GET` | `/alphas/{alpha_id}/check` | Pre-submit checks | Frontend/SDK observed |
| `GET` | `/alphas/{alpha_id}/correlations/self` | Lấy correlation tối đa/tối thiểu với Alpha khác | SDK DevTools observed |
| `POST` | `/alphas/{alpha_id}/submit` | **KHỞI TẠO SUBMISSION** | Nhiều nguồn đối chiếu |
| `GET` | `/alphas/{alpha_id}/submit` | Poll kết quả submission | Frontend/SDK observed |
| `GET` | `/alphas/{alpha_id}/recordsets/pnl` | PnL time series | SDK observed |
| `GET` | `/users/self/activities/submissions` | Activity/audit submissions | Community/SDK observed; payload có thể khác |
| `GET` | `/operators` | Danh sách operator (JSON array) | SDK observed |
| `GET` | `/data-fields` | Field catalog (`count`, `results`) | SDK observed |

`/submissions` được một frontend repo ghi nhận, nhưng **không phải** endpoint chính của nút Submit cho regular Alpha. Không thay thế `POST /alphas/{id}/submit` bằng `/submissions` khi chưa có bằng chứng mới.

`GET /alphas/{id}/correlations/prod` **không được bảo đảm**: repo SDK đã gặp `403` trên một số account. Không coi đây là check bắt buộc ở mọi tier.

## 4. Cấu trúc Alpha và checks

Quan sát từ một Alpha detail công khai (chỉ là ví dụ shape, không phải fixture của account bạn):

```json
{
  "id": "<ALPHA_ID>",
  "type": "REGULAR",
  "stage": "IS",
  "status": "UNSUBMITTED",
  "dateSubmitted": null,
  "settings": {"region":"USA","universe":"TOP3000","delay":1},
  "regular": {"code":"<expression>"},
  "is": {
    "sharpe": 1.16,
    "fitness": 0.61,
    "turnover": 0.3298,
    "longCount": 1053,
    "shortCount": 1058,
    "checks": [
      {"name":"LOW_SHARPE","result":"FAIL","limit":1.25,"value":1.16},
      {"name":"LOW_FITNESS","result":"FAIL","limit":1.0,"value":0.61},
      {"name":"SELF_CORRELATION","result":"PENDING"}
    ]
  }
}
```

Không dùng số liệu ở ví dụ để suy ra rule universal. Đặc biệt thresholds khác nhau theo **Region, Delay, loại Alpha, competition, account và thời điểm**. Theo tài liệu current BRAIN được người dùng cung cấp trong project, thậm chí có ngoại lệ self-correlation dựa trên cải thiện Sharpe; phải để **API/UI checks trên Alpha đang xét** quyết định, thay vì hardcode mọi con số.

Observed check names gồm `LOW_SHARPE`, `LOW_FITNESS`, `LOW_TURNOVER`, `HIGH_TURNOVER`, `CONCENTRATED_WEIGHT`, `LOW_SUB_UNIVERSE_SHARPE`, `SELF_CORRELATION`, `MATCHES_COMPETITION`; các repo cũng báo cáo `PROD_CORRELATION` xuất hiện ở giai đoạn sau. **Danh sách không đóng; accept unknown names**.

Mỗi check có thể có `name`, `result`, `limit`, `value` và các khóa phụ thuộc check; **giữ nguyên raw JSON**, không drop unknown properties. `result` thông thường có `PASS`, `FAIL`, `PENDING`; một số wrappers có `WARNING`. **Không biến `PENDING`, `WARNING`, `UNKNOWN` thành `PASS`**.

`GET /alphas/{id}/check` có thể cập nhật/check các điều kiện ở server. Nếu HTTP `200` + empty body hoặc `503 + Retry-After`, thực hiện bounded long-poll. Tránh tin `is.checks` trong GET alpha vừa tạo khi correlation còn `PENDING`.

## 5. Self-correlation trước submit

Endpoint:

```http
GET /alphas/{id}/correlations/self
```

SDK 05/2026 quan sát:
- Đang tính: `503 + Retry-After` **hoặc** `200` + body rỗng + `Retry-After`, tùy tier.
- Hoàn tất: `200` + JSON dạng `{ "schema": ..., "records": ..., "min": ..., "max": ... }`.
- `records` là positional tuples, ánh xạ qua `schema.properties[*].name`; đừng coi là array of objects.
- `max` là maximum correlation, có thể là `null`/không có khi dữ liệu chưa có hoặc tài khoản không cho phép xác định.
- SDK quan sát điều kiện phổ biến `max < 0.7` và dùng để hạn chế submit không đạt. **Không diễn giải `>= 0.7` là rejection universal tuyệt đối:** tài liệu BRAIN của người dùng có nêu ngoại lệ nếu Alpha mới cải thiện Sharpe đủ lớn trên Alpha tương quan. **Phải ưu tiên kết quả check thực tế/điều khoản current.**
- Không được tự ý giả định `max=None` nghĩa là `0` hay `PASS`.

**Gate đề xuất:**

```text
if self_corr is available AND unambiguously FAIL per current rules:
    BLOCK_SUBMIT
elif self_corr PENDING, null or permission denied:
    REQUIRE_MANUAL_REVIEW_OR_SERVER_CHECK
else:
    continue with server-side /check
```

**Quan trọng:** tài liệu SDK nói verdict `SELF_CORRELATION` hậu submit thường chỉ được trả qua **`POST + GET /alphas/{id}/submit`**; `GET /alphas/{id}` có thể giữ `SELF_CORRELATION=PENDING` đối với Alpha chưa submit. Vì vậy **không chờ `/alphas/{id}` tự chuyển correlation sang PASS trước khi cho phép submit**, nếu nền tảng chỉ làm check này ở submission phase.

## 6. Core submit request và ý nghĩa HTTP status

```http
POST https://api.worldquantbrain.com/alphas/{alpha_id}/submit
Cookie: <authenticated BRAIN session>
Accept: application/json;version=2.0
```

- Không có bằng chứng bắt buộc phải gửi JSON body khi submit Alpha ID. **Mặc định POST không body**, chỉ bổ sung nếu actual account/frontend cho thấy cần.
- Tránh automatic HTTP redirects khi gửi POST vào endpoint này, đặc biệt `303` có `Location` không nhất quán (`http://` với port `443`) trong một số SDK captures.

| Status/response | Cách hiểu thận trọng | Action |
|---|---|---|
| `200` có JSON | Có response nhưng vẫn kiểm tra verdict/status | Đọc body, GET `/submit`, GET Alpha metadata |
| `201` / `202` | Được tiếp nhận/queued; **chưa xác nhận ACTIVE** | Poll GET `/submit` và xác minh metadata |
| `200` body rỗng | Có thể async, chưa chắc thành công | Poll GET, không suy đoán |
| `503` **đúng ở POST `/submit`** | SDK quan sát `queued` ở đây; **không mặc định 503 của endpoint khác cũng là queued** | GET-poll trên cùng submit URL, không re-POST ngay |
| `303` hoặc redirect bất thường | Có thể in-flight; Location có thể không hợp lệ với client | Không auto-follow POST redirect; kiểm tra GET state |
| `403` | Có thể check/correlation failure hoặc permission issue | Parse body, lưu checks/reason, không retry mù |
| `401` | Cần xác thực lại | Tái xác thực hợp lệ, không auto-submit tới khi state rõ |
| `429` | Throttled/cooldown; có thể thiếu tài nguyên bên server | Respect `Retry-After`, không spam |
| Timeout/network reset sau POST | **Outcome unknown** (request có thể đã đến server) | GET `/submit` và GET Alpha; tuyệt đối không retry POST ngay |
| `5xx` không xác định | Không thể kết luận | Inspect response body + recovery policy, không báo thành công |

Một SDK quan sát `429` với `{"detail":"THROTTLED"}` khi subsystem correlation/submit bị kẹt. Phân biệt với rate limit thông thường; backoff và báo người dùng, không tăng cường độ polling.

## 7. Polling long-running jobs

BRAIN có thể trả `Retry-After` là **số giây thập phân dạng string**, ví dụ `"5.0"`. **Parse bằng `float`**, không parse integer cứng. Nếu header không parse được, fallback về polling interval cấu hình; áp dụng deadline và cap.

Recommended (không phải official thresholds):

```text
max_poll_duration_seconds = configurable
base_poll_seconds = 5
max_poll_seconds = 30
retry_after_parse = float header; clamp to safe positive bounds
max_simultaneous_mutations = 1 by default
```

Với GET `/submit`, stop khi:
- có terminal verdict rõ ràng (thành công/thất bại) và xác minh được Alpha detail; hoặc
- account metadata đã xác minh đủ cả trạng thái/timestamp/stage; hoặc
- hết deadline => `INDETERMINATE`, **không** là `SUCCESS`/`FAILED` tự động.

`GET /submit` response schema không có một official JSON specification công khai cho mọi account/version; lưu body và parse có khả năng mở rộng. Không dựa duy nhất vào HTTP 200. `Retry-After` không tồn tại không đồng nghĩa là terminal; header bằng 0 có thể là dấu hiệu kết thúc nhưng vẫn phải kiểm tra payload và metadata.

## 8. Xác minh submission và trạng thái

Một nguồn community (30/08/2026) yêu cầu kiểm chứng 3 trường metadata:

```text
GET /alphas/{id}
status == "ACTIVE"
dateSubmitted != null
stage == "OS"
```

- Trước submit thường thấy `status=UNSUBMITTED`, `stage=IS`, `dateSubmitted=null`.
- Sau submit thành công trong case report thấy `status=ACTIVE`, `stage=OS`, `dateSubmitted=<timestamp>`.
- Một số báo cáo đề cập `SUBMITTED` như trạng thái được chấp nhận/đang chuyển tiếp. **Ở agent, phân biệt `SUBMISSION_ACCEPTED` với `SUBMISSION_VERIFIED_ACTIVE`**.
- `GET /users/self/activities/submissions` có thể là nguồn reconciliation phụ, nhưng response có records positional và cần schema mapping.
- Nếu verdict GET submit cho thấy fail/corr_rejected, **không** report success ngay cả nếu POST trả 201.

**State machine khuyến nghị (client-side, không phải các giá trị status literal của BRAIN):**

```text
DISCOVERED
  -> AUTHENTICATED
  -> PREFLIGHT_RUNNING
  -> NOT_ELIGIBLE | NEEDS_REVIEW | READY_TO_SUBMIT
  -> WAITING_FOR_HUMAN_CONFIRMATION
  -> SUBMIT_POST_SENT
  -> SUBMIT_PENDING
  -> SUBMISSION_VERIFIED_ACTIVE | SUBMISSION_REJECTED | INDETERMINATE
```

`INDETERMINATE` không tự động trigger POST lại. User hoặc reconciliation job quyết định sau khi đọc current state.

## 9. Algorithm chi tiết cho coding agent

```python
# PSEUDOCODE — source of truth là live API. Không phải thư viện đã test production.

def submit_existing_alpha(alpha_id, confirm=False):
    require_valid_alpha_id(alpha_id)
    session = ensure_authorized_session()         # no secrets in logs
    identity = GET('/users/self')                  # read-only probe
    alpha_before = GET(f'/alphas/{alpha_id}')
    ensure_alpha_belongs_to_user(alpha_before, identity)

    if alpha_before.status == 'ACTIVE' and alpha_before.dateSubmitted:
        return ALREADY_SUBMITTED(alpha_before)

    check = POLL_GET(f'/alphas/{alpha_id}/check')
    checks = extract_is_checks(check)              # tolerate schema drift
    if any(c.result == 'FAIL' for c in checks):
        return NOT_ELIGIBLE(checks)
    if any(c.result not in ['PASS'] for c in checks):
        # Do not silently treat PENDING as PASS.
        flag_for_manual_review()

    corr = TRY_POLL_GET(f'/alphas/{alpha_id}/correlations/self')
    evaluate_corr_per_current_rules_or_flag_unknown(corr)

    if not confirm:
        return DRY_RUN_READY(alpha_id, checks, corr)

    require_explicit_user_approval(alpha_id)
    acquire_per_alpha_submit_lock(alpha_id)
    record_intent_before_post(alpha_id)

    # Exactly one POST attempt in normal flow.
    response = POST(f'/alphas/{alpha_id}/submit',
                    allow_redirects=False)
    store_redacted_response(response)

    if response.status_code == 403:
        return SUBMISSION_REJECTED(parse_reasons(response))

    if response.status_code not in (200, 201, 202, 303, 503):
        return RECONCILE_BEFORE_RETRY(response)

    verdict = BOUNDED_POLL_GET(f'/alphas/{alpha_id}/submit')
    final_alpha = GET(f'/alphas/{alpha_id}')

    if is_explicit_rejection(verdict):
        return SUBMISSION_REJECTED(verdict)

    if (final_alpha.status == 'ACTIVE'
        and final_alpha.dateSubmitted is not None
        and final_alpha.stage == 'OS'):
        return SUBMISSION_VERIFIED_ACTIVE(final_alpha, verdict)

    return INDETERMINATE(verdict, final_alpha)
```

`ensure_alpha_belongs_to_user` là **design recommendation**; cách so sánh `author` / user ID phụ thuộc `GET /users/self` thực tế. Nếu không xác định được quyền sở hữu, block submit. `READY_TO_SUBMIT` chỉ có nghĩa preflight đạt điều kiện **theo bằng chứng hiện có**, không hứa post-submit sẽ thành công.

## 10. Các API data shape cần nhớ khi viết parser

- `GET /users/self/alphas`: SDK mô tả Django REST envelope `{count,next,previous,results}`; hỗ trợ `status`, `limit`, `offset`, các filter đặc thù.
- `GET /data-fields`: được repo SDK mô tả `{count,results}`, **không có `next/previous`** trong capture.
- `GET /operators`: **bare JSON array**, không phải `{"results": [...]}`.
- `GET /alphas/{id}`: object có `id`, `settings`, `regular.code`, `stage`, `status`, `dateSubmitted`, `is`, đôi khi `os`, và các metadata phụ.
- `POST /simulations` request trường `regular` **là expression string**; còn `GET /alphas/{id}` có thể trả `regular` **là object chứa `code`**. Không dùng chung một schema cứng cho request và response.
- `POST /simulations` có thể trả `Location`; `GET /simulations/{id}` mới cho terminal result; `alpha` trong simulation response có thể là **string ID hoặc object**. Dừng nếu `status=ERROR/FAIL` theo actual response, không dùng id hư cấu.
- `GET /alphas/{id}/correlations/self`: `records` positional tuples, mapping bằng `schema.properties`.
- `GET /users/self/activities/{kind}`: `records.records` positional tuples, không phải array các object.
- Một số metadata có thể đổi từ string sang JSON object; SDK ghi nhận drift ở `team`, `color`, `category`. Chấp nhận unknown JSON types khi không cần xử lý.

Ví dụ **simulation request** được repo frontend (04/2026) ghi nhận (chỉ để hiểu origin của Alpha ID, KHÔNG là Alpha đề xuất hoặc cấu hình bắt buộc):

```json
{
  "type": "REGULAR",
  "settings": {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000",
    "delay": 1, "decay": 4, "neutralization": "SECTOR",
    "truncation": 0.08, "pasteurization": "ON",
    "unitHandling": "VERIFY", "nanHandling": "ON",
    "language": "FASTEXPR", "visualization": false
  },
  "regular": "rank(ts_delta(close, 5))"
}
```

Chỉ lấy available settings từ **`OPTIONS /simulations` hoặc BRAIN UI của account**; không reuse mẫu này để giả định field/hypothesis.

## 11. Quan trọng: tiêu chuẩn kiểm tra BRAIN không phải constants bất biến

Project BRAIN của người dùng đã cung cấp tài liệu hiện tại mô tả core IS checks (Sharpe/Fitness theo Delay; turnover; weight; sub-universe; self-correlation và ngoại lệ Sharpe; region-specific tests). Tuy nhiên **đừng hardcode trong agent như universal submission contract**:

- Có thể khác `Delay 0` vs `Delay 1`, vùng CHN/IND/GLB, region-specific requirements, competition, type hoặc chương trình.
- `SELF_CORRELATION` có cutoff phổ biến gần 0.7 trong SDK observations, nhưng current BRAIN materials của project đề cập ngoại lệ nếu Sharpe tốt hơn đáng kể; server verdict mới quyết định.
- `PENDING` có nghĩa chưa kết thúc; ngay cả mọi IS performance checks `PASS` cũng **chưa đảm bảo** submission được accept.
- Agent nên **trình bày** lý do fail và log `name`, `result`, `limit`, `value`; không âm thầm thay settings/field để cho qua gate.
- Không bypass platform checks; không tự submit Alpha fail chỉ vì heuristic local nghĩ đủ.

## 12. Rate limits, quỹ thời gian, quota, ToS

- Tôn trọng **server `Retry-After`**, cả fractional seconds.
- `429`: giảm tốc; không retry liên tục và không phớt lờ cooldown.
- Có báo cáo day cutoff của SDK là **03:00 America/New_York** cho daily quota, nhưng đây là third-party observation, **không hardcode logic reset cho mọi chương trình** nếu không có xác minh theo account.
- Submission có thể dùng daily quota hoặc gây tác động vĩnh viễn; **user confirmation** và idempotency lock nên là bắt buộc.
- Không dùng nhiều account, rotation proxy, fingerprint spoofing, captcha bypass, bulk scraping hay cách né quyền hạn để vượt giới hạn. Các repo có thể chứa kỹ thuật như TLS impersonation/captcha solving; **không coi là yêu cầu triển khai**.
- Điều khoản WorldQuant công khai hạn chế một số hình thức truy cập tự động/không được phép. **Phải kiểm tra BRAIN Terms và quyền sử dụng API áp dụng cho account** trước khi bật tự động gửi hàng loạt. Một endpoint đang hoạt động không đồng nghĩa mọi kiểu automation được cho phép.

## 13. Operational logging + reconciliation (DESIGN RECOMMENDATION)

Trên mỗi Alpha ghi record (JSONL / SQLite / DB) với ít nhất:

```json
{
  "alpha_id": "<ALPHA_ID>",
  "run_id": "<CLIENT_RUN_ID>",
  "created_at_utc": "<TIMESTAMP>",
  "preflight": {"checks": [], "self_corr_max": null},
  "approved_by_user": false,
  "post_attempt_count": 0,
  "post_http_status": null,
  "submit_poll_terminal": null,
  "final_alpha": {
    "status": null, "stage": null, "dateSubmitted": null
  },
  "outcome": "INDETERMINATE",
  "evidence_source": ["GET /alphas/{id}/submit", "GET /alphas/{id}"]
}
```

- Lưu response body **đã redacted**, request timestamps, status code, headers `Retry-After`/`Location`, latency, exception type, correlation values, reason/checks.
- Không log Authorization, session cookies, password, full user profile, hoặc dữ liệu nhạy cảm không cần thiết.
- Resume sau crash: query `GET /submit` và `GET Alpha` trước khi đưa ra bất kỳ quyết định re-POST nào.
- Dedupe theo `alpha_id`, lock đồng thời nhiều worker, đừng cho hai agent POST cùng Alpha.
- Agent không tự sửa Alpha hoặc reset check để đạt submit; nhiệm vụ của API-submission component là kiểm định và truyền kết quả.

## 14. Test plan bắt buộc trước khi production

| Tình huống | Expected outcome |
|---|---|
| Session hợp lệ, Alpha `UNSUBMITTED`, checks `PASS`, user chưa confirm | `DRY_RUN_READY`, **0 POST** |
| Một check `FAIL` | `NOT_ELIGIBLE`, 0 POST |
| Một check `PENDING`/`WARNING`, correlation không rõ | review/poll, không auto-submit |
| Correlation `max` null/403 | không gán 0, flag unknown |
| Correlation >= 0.7 | block hoặc manual review theo rule hiện hành, không blindly submit |
| `POST /check` bị 405 | code không sử dụng POST cho `/check` |
| `GET /correlations/self` trả 200 empty + Retry-After | poll bounded, không JSON parse lỗi |
| `POST /submit` trả 201; GET Alpha vẫn UNSUBMITTED | **không báo thành công**, chờ GET submit verdict |
| `POST /submit` trả 503 | GET-poll, không re-POST ngay |
| `POST /submit` trả 303 Location scheme lạ | không auto-follow, recover bằng GET |
| `POST /submit` timeout | outcome unknown, GET-reconcile, không duplicate submit |
| `GET /submit` 403 correlation fail | `SUBMISSION_REJECTED`, lưu reasons |
| `GET /submit` pending quá deadline | `INDETERMINATE`, không giả success/fail |
| GET Alpha `ACTIVE`, `dateSubmitted` có timestamp, `stage=OS` | `SUBMISSION_VERIFIED_ACTIVE` nếu không có rejection rõ ràng |
| GET Alpha `SUBMITTED` nhưng chưa `OS` | accepted/intermediate, chưa `VERIFIED_ACTIVE` |
| Concurrent submit cùng Alpha | chỉ một worker được POST |
| JSON fields mới hoặc type đổi | raw preserved, parser không crash |
| `Retry-After: 5.0` | parse 5.0 giây chính xác |
| 429 Throttled | backoff và eventual stop, không flood |

**Mock/server fixture tests** trước, rồi chỉ **một** Alpha thật đã vượt các điều kiện và có sự cho phép rõ ràng của người dùng. Không chạy test bằng một submission hàng loạt.

## 15. Các đầu việc cụ thể giao cho coding agent

**P0 — read-only:** auth/session; `GET /users/self`; `GET /alphas/{id}`; `GET /check`; `GET /correlations/self`; bounded polling; `preflight(alpha_id)` trả data, reasons, UNKNOWN và dry-run.

**P1 — safe submit:** `submit(alpha_id, confirm=true)` yêu cầu phê duyệt tường minh; đúng một POST; GET-poll; 3-field final verification; persistence; resume/reconcile; structured errors.

**P2 — integrations:** `list_alphas(status=UNSUBMITTED)`; lấy Alpha từ simulation; filter/search owned Alpha; audit activity; CLI hoặc MCP wrapper **read-only mặc định**, write feature flag rõ ràng.

**Definition of Done:** agent không bao giờ gọi `POST /submit` nếu chưa confirm; không coi `POST 201` là thành công; không tự đánh đồng PENDING với PASS; nhận đúng các trạng thái từ server; không lộ secrets; mọi POST có evidence về decision, request và final outcome; mọi error cần có cách resume an toàn.

## 16. Lệnh giao việc mẫu để đưa thẳng cho coding agent

> Đọc file này như **research handoff, không phải official API contract**. Trước hết audit codebase và tìm HTTP/session abstractions hiện có. Triển khai read-only `preflight(alpha_id)`; chỉ tạo `submit_existing_alpha` sau khi tests được viết. Tuyệt đối không generate Alpha, không thay threshold theo cảm tính và không auto-submit. Tách `accepted`, `pending`, `rejected`, `verified_active`, `indeterminate`. Mọi mutating action yêu cầu explicit `confirm=true`. Xử lý `Retry-After` fractional, POST timeout unknown, POST 503 queued, GET `/check` (không POST), GET `/submit` async và independent metadata confirmation. Viết mock tests cho toàn bộ bảng mục 14. Những điểm không xác định phải trả `UNKNOWN` và yêu cầu live read-only probe; không invent schema hoặc bypass check.

## 17. Tài liệu tham khảo phụ

- https://github.com/wh0amibjm/brainapi-go-sdk/blob/main/README.md
- https://pkg.go.dev/github.com/wh0amibjm/brainapi-go-sdk/pkg/brainapi
- https://github.com/zeron-G/worldquant-alpha-research-agent/blob/main/docs/API_RESEARCH.md
- https://github.com/jslijb/worldQuantAlpha/blob/main/docs/project/SDD_pitfalls.md
- https://github.com/luocont/worldquant_agent/blob/main/SKILL.md
- https://github.com/aircrushin/wq-alpha-agent
- https://github.com/tukorama/mcp-server-worldquantbrain
- https://github.com/Khdeng/WorldQuant-Alpha-Autosubmission/blob/main/research/worldquant-automation-pipeline/01_brain_api_research.md (**legacy POST /check claim**)
- https://www.worldquant.com/terms-and-conditions/ (điều khoản website công khai; **xác nhận chính xác scope BRAIN riêng**)

---

**Kết luận kỹ thuật:** Đã có bằng chứng công khai tương đối mạnh rằng `POST /alphas/{id}/submit` được dùng để gửi Alpha đủ điều kiện trên WorldQuant BRAIN. Rủi ro lớn nhất của automation không nằm ở cú POST mà nằm ở **submission checks bất đồng bộ, pre-submit correlation, idempotency khi POST không rõ kết quả, và xác minh Alpha thực sự chuyển sang trạng thái ACTIVE/OS**. Đây phải là nơi agent tập trung kiểm soát.
