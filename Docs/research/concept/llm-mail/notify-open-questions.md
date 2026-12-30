# Chưa làm: kiểm tra submission và các quyết định còn mở của notify

> **Tách từ `system/notify.md` §17.7 (2026-11-20).** Đây là phần **chưa chốt** — cần quyết định riêng của operator, chưa có trong code. (Phần này đã bị tách khỏi `notify.md` ngày 2026-11-25.)

## 1. Chưa làm (cần quyết định riêng của operator)

| Đề xuất trong tài liệu | Vì sao chưa làm |
|---|---|
| `GET /alphas/{id}/correlations/self` làm pre-submit gate | dự án không còn hỏi `/check` nữa; thêm endpoint = thêm 1 request/alpha mà chưa chứng minh giá trị |
| Multi-Simulation batch ≤10 (sequential) | đổi kiến trúc của pipeline; batch ≠ song song, trần đồng thời là account-specific |
| `GET /users/self/messages` phát hiện dataset mới | chưa có nhu cầu rõ ràng trong project |
| Dedupe theo hash của expression + **mọi** settings | pipeline hiện sinh expression mới mỗi ngày, chưa có alpha trùng để dedupe |
| Multi-sim/MCP (`mcp-server-worldquantbrain` 0.2.2) | chưa live-tested, tài liệu khuyên "không assume fully live-tested" |

Test: `tests/test_submit_contract.py` (4 test — phần còn sống: `Retry-After` và timeout của mọi HTTP call).

## 2. P.A — run chết im lặng khi knob hẹp

Xem [`problem-pa-silent-run.md`](../ops/problem-pa-silent-run.md): ba mức im lặng (pool rỗng / scope không chứa dataset / pool quá nhỏ), đường đi lỗi đọc từ code, số liệu đo trên cache, và quyết định đã chốt ngày 2026-11-26.

**Đã xử lý trong code ngày 2026-11-26** — xem §6 của file đó. Mức nào đã hết im lặng thì hết, mức nào còn thì còn.

