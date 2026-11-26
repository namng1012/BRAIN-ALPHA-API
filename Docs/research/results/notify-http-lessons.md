# Bài học từ HTTP: khoảng trống giữa câu trả lời của platform và sự thật

> **Tách từ `system/notify.md` §17 (2026-11-20).** Đây là phần **đo được / đã xảy ra** — khoảng trống giữa HTTP 200 và kết quả thật. Phần **đang chạy** (timeout, `Retry-After`) nằm ở `system/notify.md`; phần **chưa làm** nằm ở `research/concept/notify-open-questions.md`.

## 1. Redirect của POST /submit (F1) — bug thật, nhánh xử lý chết

`requests` **tự follow redirect** (mặc định `allow_redirects=True`). Với `POST /alphas/{id}/submit` trả `303`, client **không bao giờ nhìn thấy 303** — nó đi theo `Location` và biến POST thành GET.

Đo (server cục bộ trả 303 với `Location` khác): `POST` → `GET` trên đích redirect, `history=[303]`. `Location` của một 303 thật đã được quan sát với scheme/port không thuộc API (`http://` trên port 443), và redirect sang host khác **mang theo cookie session**.

⇒ Sửa: `POST` submit dùng `allow_redirects=False`. 303 đọc đúng nghĩa ("đang xử lý"), verdict lấy từ poll **cùng URL**.

Test: `tests/test_submit_contract.py::test_the_submit_post_does_not_follow_the_redirect` — bỏ fix thì test **fail** với `Connection refused` tới `127.0.0.1:443` (chứng minh client đã đi theo redirect).

**2026-11-24:** cả nhánh submit lẫn test này đã bị xoá. Bài học còn lại: `requests` **tự follow redirect**, nên bất kỳ endpoint nào của platform trả 3xx đều phải đọc với `allow_redirects=False` — redirect sang host khác **mang theo cookie session**.

## 2. 403 `permission_denied` ≠ policy drift (F2)

DRF trả 403 với `{"detail": "permission_denied"}` khi **endpoint** không cho account quyền — **không** phải verdict về alpha, **không** phải chính sách đã đổi. Body đó **không có** `is.checks` ⇒ `failed_checks()` trả `[]` ⇒ code cũ rơi vào nhánh `policy_drift` ⇒ alpha tốt bị ghi vào `passcheck_unsubmitable.csv` với lý do *"chính sách đã đổi"* — **sai**.

⇒ Sửa: `is_permission_denied()` phân biệt. Phân loại mới: `outcome=submit_error` ⇒ `submitable.csv` (alpha còn tốt, chưa có kết luận nào), **không** tốn quota.

**2026-11-24:** nhánh submit không còn, nên `is_permission_denied()` và `failed_checks()` đã bị xoá. Bài học còn lại: một 403 của DRF với `{"detail": "permission_denied"}` là **endpoint** từ chối account, không phải verdict về alpha — phải phân biệt với một 403 mang `is.checks`.

## 5. Xác minh submission bằng chính record của alpha (F5) — thay đổi lớn nhất

**Câu trả lời HTTP của endpoint submit KHÔNG phải verdict.** Platform trả `201`/`202`/`303`/`503` khi submission mới **vào queue**; long poll `GET /alphas/{id}/submit` trả `200` ngay khi platform **nhận** request.

Bằng chứng trên chính alpha thật của project (`results/2026-11-19/alphas/78YjmLP8.json`): alpha **chưa submit** đọc `status=UNSUBMITTED`, `stage=IS`, `dateSubmitted=null`, với `SELF_CORRELATION`/`PROD_CORRELATION`/`REGULAR_SUBMISSION` vẫn `PENDING`.

**Ba field là bằng chứng** (SDK cộng đồng, 2026-08-30): `status == "ACTIVE"`, `dateSubmitted != null`, `stage == "OS"`.

⇒ Sửa: `verify_submitted()` đọc `GET /alphas/{id}` sau khi poll. **Quota chỉ commit khi xác minh được.**

**2026-11-24:** nhánh submit không còn, nên `verify_submitted()` đã bị xoá. Bài học còn lại vẫn dùng được khi operator submit tay: **câu trả lời HTTP của endpoint submit không phải verdict** — để biết alpha thật sự đã lên platform, phải đọc chính record của nó (`status == "ACTIVE"`, `dateSubmitted` có, `stage == "OS"`), không phải tin vào HTTP 200.

| Tình huống | Trước | Sau |
|---|---|---|
| Submit thành công (alpha ACTIVE/OS) | `submitted`, tốn quota | `submitted`, tốn quota — **không đổi** |
| Platform nhận nhưng alpha chưa ACTIVE | `submitted`, **tốn quota oan** | `submit_indeterminate` ⇒ `submitable.csv`, **không tốn quota**, giữ `alpha_id` |
| Poll trả `202` (đang xử lý) | coi là **thành công** | **tiếp poll**, verdict lấy từ record của alpha |

**2026-11-24:** nhánh submit không còn tồn tại — bảng trên là **lịch sử** của thứ đã bị xoá. Cột "Sau" mô tả hành vi của phiên bản đã bỏ, không phải hành vi hiện tại. Bài học còn lại: **mọi lần "ghi nhận" một alpha đã lên platform phải dựa trên chính record của alpha** (`GET /alphas/{id}`), không dựa trên HTTP status của endpoint submit.

Outcome mới `submit_indeterminate` ⇒ `submitable.csv`: alpha **có** `alpha_id` (đã tồn tại trên platform), nên nó vẫn submit lại được ngày mai — đúng contract của file. **2026-11-24:** outcome `submit_indeterminate` cũng không còn tồn tại.

## 6. Phần tài liệu xác nhận hệ thống **đã** làm đúng (không sửa)

| Điều trong tài liệu | Code của project |
|---|---|
| `GET /alphas/{id}/check` (POST trả 405) | đúng — dùng GET (**đã bỏ 2026-11-24**, cờ `[x]`) |
| `PENDING` ≠ `PASS` | đúng — `check_submission()` phân biệt check chưa tính xong với check FAIL (**đã bỏ 2026-11-24**) |
| `POST /alphas/{id}/submit` (no body) rồi poll `GET` cùng URL | đúng — nhưng dự án không dùng nữa |
| 503 ở POST submit = queued, poll tiếp | đúng — nhưng dự án không dùng nữa |
| 429 `{"detail":"THROTTLED"}` = nghẽn hạ tầng | đúng — nhưng dự án không dùng nữa |
| Quota reset lúc **3 AM US/Eastern** | đúng — nhưng dự án không còn quota submit |

