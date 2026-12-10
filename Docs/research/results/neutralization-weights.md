# Trọng số neutralization: số đo, nguồn gốc và lý do bỏ

Tài liệu ghi lại các số đo đã dùng để đặt trọng số `NEUTRALIZATION_WEIGHTS` (trước đây) và lý do trọng số đó được thay bằng phân phối đều. Cấu hình draw hiện tại nằm ở `Functions/generation/expression_builder.py` (`_draw_neutralization`, `NEUTRALIZATIONS_BY_REGION`, `NEUTRALIZATION_WEIGHT_RANGE`): từ 2026-12-10 trọng số không còn là bảng cố định nữa mà được rút ngẫu nhiên mới cho mỗi lần gọi (mỗi mode hợp lệ nhận một trọng số float đều trong 0.9..1.1 qua `FloatSampler` — các mode chỉ nhỉnh/thua nhau một chút trong một lượt rút, không chênh lệch gấp nhiều lần), nên kỳ vọng dài hạn vẫn đều nhưng không còn mode nào giữ lợi thế cố định qua cả run.

Mọi con số dưới đây lấy từ `Diary/methodology.md` (mục ghi ngày được nêu) và từ lịch sử git của `Functions/generation/expression_builder.py`. Chưa chạy lại đo nào để kiểm lại các con số này.

## 1. Trọng số đã dùng và thời gian

Git cho thấy hai bộ trọng số đã nằm trong code:

| Mode | Trọng số cũ (đến commit `20e2e63`, 2026-11-28) | Trọng số hiện tại (commit `9e2b90a`, 2026-11-29) |
| --- | --- | --- |
| NONE | 6 | 1 |
| MARKET | 6 | 1 |
| SECTOR | 4 | 1 |
| INDUSTRY | 3 | 1 |
| SUBINDUSTRY | 3 | 1 |
| STATISTICAL | 2 | 1 |
| REVERSION_AND_MOMENTUM | 3 | 1 |
| CROWDING | 4 | 1 |
| FAST | 3 | 1 |
| SLOW | 2 | 1 |
| SLOW_AND_FAST | 2 | 1 |
| Tổng | 38 | 11 |

Bộ 38 đơn vị xuất hiện lần đầu trong commit `477b3bd` (2026-11-21, "step 17 stage 2").

Diary ghi một bộ khác, tổng 25 đơn vị (SLOW 4, SLOW_AND_FAST 4, CROWDING 4, NONE 2, INDUSTRY 2, SUBINDUSTRY 2, STATISTICAL 2, FAST 2, MARKET 1, SECTOR 1, REVERSION_AND_MOMENTUM 1), `Diary/methodology.md` mục 2026-11-19T20:38:15Z. Lịch sử git không có commit nào chứa bộ này (`git log -S'"SLOW": 4'` trả về rỗng). Vì vậy bộ 25 đơn vị là bộ đề xuất trong diary, không phải bộ đã chạy. Các mục diary sau đó (2026-11-20, 2026-11-20T11:10) nhắc tới trọng số 2 đến 6, khớp với bộ 38.

## 2. Region AMR chỉ chấp nhận 6 / 11 mode

Ở region AMR, platform chỉ nhận 6 trong 11 mode: `NONE`, `MARKET`, `SECTOR`, `INDUSTRY`, `SUBINDUSTRY`, `STATISTICAL`. Năm mode còn lại (`REVERSION_AND_MOMENTUM`, `CROWDING`, `FAST`, `SLOW`, `SLOW_AND_FAST`) bị từ chối với HTTP 400 (đo 2026-11-28, `Diary/code-technique.md`).

Lỗi này đã được sửa ở commit `20e2e63` (2026-11-28, "narrow the neutralization draw to the modes the region accepts"): `_draw_neutralization` hiện chỉ draw trong các mode `region` chấp nhận, bằng cách đọc `NEUTRALIZATIONS_BY_REGION["AMR"]` trước khi áp trọng số. Trước đó, draw không lọc region nên 36.8% lượt draw của AMR (14/38 đơn vị) dẫn tới HTTP 400.

## 3. Trọng số cũ được đo như thế nào, và đo gì

Trọng số được đặt từ archive của account. Số liệu cụ thể:

- Archive 493 alpha (diary 2026-11-19T20:38:15Z, 2026-11-20T00:20:00Z). Một mục diary khác ghi archive 777 alpha cho cùng bộ trọng số. Hai con số không khớp và chưa được giải thích.
- Nhóm `SLOW`, `SLOW_AND_FAST`, `CROWDING` đạt `|sharpe| >= 1.0` ở 12.1% (18/149) so với 2.3% (8/344) của các nhóm còn lại (Fisher exact p < 0.0001, diary 2026-11-19T20:38:15Z).

Sau đó diary đo lại bằng permutation test có tính selection, vì các ngưỡng và nhóm được chọn trên chính tập dữ liệu đó (diary 2026-11-20T11:10:00Z):

- Hiệu ứng neutralization giữ vững: nhãn của setting được hoán đổi 20 000 lần, p = 0.00003.
- Hiệu ứng decay và truncation thì không: decay p = 0.07 ở cut cố định 14, p = 0.70 khi cut được tối ưu lại theo từng lần shuffle. Truncation p = 0.045 ở cut cố định 0.04, p = 0.53 khi tối ưu lại.

Kết luận: chỉ phần neutralization có bằng chứng thống kê sau khi tính selection. Phần decay và truncation không đủ bằng chứng.

## 4. Tiêu chí thật của platform làm trọng số đi sai hướng

Trọng số cũ được đặt theo `|sharpe|`. Nhưng platform chấm alpha theo hai check cùng lúc (diary 2026-11-20T11:11:00Z, đọc từ `is.checks[]` của 493 alpha):

- `LOW_SHARPE` có limit 1.58 (không phải 1.0 hay 1.25 như các mục diary trước ghi).
- `LOW_FITNESS` có limit 1.0, với `fitness = sharpe × sqrt(|returns| / max(turnover, 0.125))` (diary 2026-11-20T00:20:00Z, sai số trung vị 1.8%).

Trên 493 alpha: 19 alpha có `sharpe >= 1.0`, 4 có `sharpe >= 1.58`, 2 có `fitness >= 1.0`, và **0** alpha vượt cả hai check.

Fitness phụ thuộc vào `|returns|`, không phụ thuộc vào `sharpe`. Đo xác suất đủ điều kiện fitness khi `sharpe = 1.58`, theo từng mode:

| Mode | P(qua LOW_FITNESS \| sharpe = 1.58) |
| --- | --- |
| NONE | 0.617 |
| INDUSTRY | 0.133 |
| SECTOR | 0.075 |
| CROWDING | 0.068 |
| SUBINDUSTRY | 0.037 |
| MARKET | 0.025 |
| REVERSION_AND_MOMENTUM | 0.020 |
| SLOW, SLOW_AND_FAST, FAST, STATISTICAL | 0.000 |

Nhóm `SLOW`, `SLOW_AND_FAST`, `CROWDING` có median `|returns|` thấp hơn 2.4 lần các nhóm khác (0.0066 so với 0.0143, permutation p < 0.0001). Trọng số cũ đưa 48% lượt draw (12/25 trong bộ 25 đơn vị của diary) vào đúng nhóm này. Tức là trọng số cũ đẩy mẫu ra khỏi vùng alpha có thể submit.

Tỷ lệ alpha vượt cả hai check trên 493 alpha là 0/493.

## 5. Vì sao chuyển sang phân phối đều

Hai lý do tách rời:

1. **Lý do khoa học:** Trọng số cũ được đặt theo `|sharpe|` trên một archive. Nhưng mục tiêu thật của platform là hai check đồng thời (`LOW_SHARPE` và `LOW_FITNESS`, mục 4). Trọng số cũ đẩy mẫu ra khỏi vùng alpha có thể submit.

2. **Lý do chính sách:** Yêu cầu của người vận hành là mọi mode chấp nhận được ở một region có xác suất rút như nhau — "CHÚNG SINH BÌNH ĐẲNG". Đây là quyết định của người dùng (commit message), không phải của agent.

Phân phối đều được áp trên tập mode mà region chấp nhận: 1/6 cho mỗi mode ở AMR (sau khi lỗi mục 2 được sửa), 1/11 ở các region khác.

## 6. Tác động lên các số đo đã có

- Từ 2026-11-29, mọi alpha mới được draw neutralization theo phân phối đều. Alpha sinh trước đó dùng trọng số cũ, và phân phối mode của hai thời kỳ khác nhau.
- Khi so sánh số liệu, phải tách theo thời kỳ. Cột `mode` và `region` trong CSV là cách tách (diary 2026-11-20 ghi cùng nguyên tắc cho thay đổi phân bổ của AMR).
- Số "tỷ lệ pass" trong diary đo bằng `|sharpe| >= 1.0` là proxy của `LOW_SHARPE`, không phải điều kiện submit (diary 2026-11-20T11:11:00Z).

## 7. Điều chưa biết

- Chưa đo xem phân phối đều có làm tăng tỷ lệ alpha vượt `LOW_FITNESS` và `LOW_SHARPE` so với trọng số cũ hay không. Cần một run mới với đủ mẫu.
- Chưa giải thích được vì sao archive có 493 hay 777 alpha (mục 3).
- Chưa biết có nên học lại trọng số từ kết quả đo trong tương lai hay không. Nếu có, đó là đề xuất mới và cần đặt trong `research/concept/` trước khi làm.
