# SuperAlpha — tổng hợp tài liệu để xây SuperAlpha Expression

**Mục tiêu kế tiếp:** xây dựng pipeline sinh **SuperAlpha Expression** (`selection` + `combo`) cho BRAIN. Tài liệu ở thư mục này là nền để thiết kế grammar, registry, validator và probe — **chưa** là contract chạy live trên tài khoản.

**Nguồn chính:** [`WorldQuant_BRAIN_SuperAlpha_Reference.md`](../../WorldQuant_BRAIN_SuperAlpha_Reference.md) (research snapshot 2027-01-01, 1249 dòng, tổng hợp BRAIN Learn qua public mirror + legacy + research). **Nguồn bổ trợ cho API contract):** [`ACE_API__Gold_/`](../ACE_API__Gold_/) — client reference, cho biết payload/endpoint thật mà client gửi.

> **Phân loại độ tin cậy** (giữ nguyên từ reference §0): `MIRROR` = tài liệu BRAIN đọc qua bản sao công khai; `LEGACY` = snapshot cũ, chỉ làm prior; `RESEARCH` = giả thuyết/thiết kế của tài liệu này, không phải quy định BRAIN; `UNKNOWN / PROBE` = chưa có chứng cứ, không đưa vào grammar production; `RUNTIME VERIFIED` = chỉ gắn khi chạy thành công trên đúng tài khoản/scope. **Hiện chưa có mục nào được verify live.**
>
> Thứ tự ưu tiên khi xung đột: BRAIN Learn/UI của tài khoản > kết quả API/simulation hiện tại > tài liệu BRAIN cũ > mirror > community.

## Bản đồ tài liệu

| File | Nội dung | Reference § |
|---|---|---|
| [concepts.md](concepts.md) | SuperAlpha là gì, mô hình tensor, eligibility/lifecycle, settings, activation, results/submission | §1, §2, §10, §11 |
| [selection-variables.md](selection-variables.md) | 24 alpha properties, 19 `author_*`, categorical values, tên bị cấm suy ra, 230 dataset IDs | §4, §16 |
| [selection-syntax.md](selection-syntax.md) | Handling (`POSITIVE`/`Non-Zero`/`Non-NaN`), `selectionLimit`, resource cap, cú pháp, 16 recipe S00–S15 | §3, §5 |
| [combo-data.md](combo-data.md) | Input `alpha`, 14 `generate_stats` members, tensor contract, `self_corr`, `combo_a`, 14 reducer | §6, §8 |
| [combo-recipes.md](combo-recipes.md) | 13 recipe C00–C12: equal weight, IR tilt, inverse vol, correlation penalty, turnover/breadth, smoothing | §9 |
| [operators.md](operators.md) | Registry theo scope: 42 dùng chung, 2 Selection-only, 118 Combo-only, 14 Reduce, bảng xung đột | §7 |
| [api-contract.md](api-contract.md) | Endpoint, payload `type=SUPER`, polling, response, đối chiếu `ace_lib.py` | §12 + `ACE_API__Gold_` |
| [research-protocol.md](research-protocol.md) | Mục tiêu marginal contribution, 7 hypothesis family, giao thức có kiểm soát, diagnostics, probe P0–P9, thiết kế tích hợp | §13, §14, §15 |
| [sources.md](sources.md) | Bảng nguồn S1–S17, phạm vi và hạn chế | §0, §17 |
| [community-research.md](community-research.md) | Leaks và thực hành cộng đồng (GitHub/Reddit/X/LinkedIn/Scribd): expression, settings, gate, mâu thuẫn cần probe | — |
| [project-status.md](project-status.md) | Đối chiếu với code hiện tại của project và đường đi tới SuperAlpha Expression | — |

## Hai câu chốt để không lạc đề

1. **Selection chọn component; Combo phân bổ trọng số theo ngày.** Selection DSL chạy trên *metadata của Alpha* (score vô hướng A), trả về membership nhị phân sau Handling + sort giảm dần + `selectionLimit` — **điểm Selection không phải trọng số Combo**. Combo DSL chạy trên *tensor tín hiệu của component* (`alpha`: A×D×I, `generate_stats(alpha)`: S×D×A), trả về daily component weights (D×A). Công thức tổng hợp: \(s_{t,i}=\sum_j w_{t,j}\tilde a_{j,t,i}\). [Reference §1, §3, §6]
2. **Mọi tên field/operator/threshold chưa verify thì không sinh tự động.** Không tự thêm `sharpe`, `region`, `alpha_id` vào Selection; không tự gán công thức cho `combo_a` hay `combo_weight`; không hardcode ngưỡng submission legacy. Lấy danh sách thật từ `GET /operators`, `OPTIONS /simulations` và UI/API của tài khoản trước khi đưa vào grammar. [Reference §4.4, §7, §11.2, §15]

## Liên kết nhanh khi bắt đầu code

- Minimal viable SuperAlpha để probe: `selection = "1"` (Handling `POSITIVE`), `combo = "1"` (equal weight) — [selection-syntax.md](selection-syntax.md) S00, [combo-recipes.md](combo-recipes.md) C00.
- Payload khung đã có trong `ace_lib.py:294-304` — [api-contract.md](api-contract.md) §2.
- Thứ tự probe không tốn simulation quota trước: `Run Selection` P0–P5, sau đó P6–P9 — [research-protocol.md](research-protocol.md) §5.
