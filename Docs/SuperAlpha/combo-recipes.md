# Combo recipes C00–C12 để xây SuperAlpha Expression

Mục lục: [README.md](README.md) · [concepts.md](concepts.md) · [selection-variables.md](selection-variables.md) · [selection-syntax.md](selection-syntax.md) · [combo-data.md](combo-data.md) · [operators.md](operators.md) · [api-contract.md](api-contract.md) · [research-protocol.md](research-protocol.md) · [project-status.md](project-status.md)

Nguồn: [`WorldQuant_BRAIN_SuperAlpha_Reference.md`](../../WorldQuant_BRAIN_SuperAlpha_Reference.md) §9 (`572-699`). **Quy tắc:** đây là các *test family*, không phải danh sách bắt buộc chạy tất cả. Công thức từ nguồn là minh họa; công thức tự thiết kế chưa chạy BRAIN, không bảo đảm pass. Khi so Combo phải **giữ nguyên Selection/Settings**. Trọng số dương/finite là prior an toàn, **không phải** platform constraint đã xác minh.

## Bảng nhanh

| ID | Tên | Nguồn | Ý tưởng |
|---|---|---|---|
| C00 | Equal weight | MIRROR | control bắt buộc |
| C01 | Historical IR | MIRROR | `ts_ir(s.returns,250)` |
| C02 | Positive IR tilt | RESEARCH/PROBE | `1 + max(0,q)` |
| C03 | Inverse volatility | RESEARCH/PROBE | `if_else(v>0, inverse(v), nan)` |
| C04 | Max signed-corr penalty | MIRROR | `1 - reduce_max(c)` |
| C05 | Average signed corr | RESEARCH/PROBE | `1 - reduce_avg(c)` |
| C06 | Squared correlation load | RESEARCH/PROBE | `1 / (1 + reduce_powersum(c,2))` |
| C07 | Turnover-aware | RESEARCH/PROBE | `1 / (1 + ts_mean(s.turnover,63))` |
| C08 | Daily breadth | RESEARCH/PROBE | `ts_mean(min(s.long_count,s.short_count),63)` |
| C09 | BRAIN built-in | MIRROR/PROBE | `combo_a(alpha,...)` |
| C10 | Smooth weight | RESEARCH/PROBE | `ts_mean(q,21)` |
| C11 | Quality + diversification | RESEARCH/PROBE | `q / (1 + reduce_powersum(c,2))` |
| C12 | Lagging stats | DIAGNOSTIC | `ts_delay(ts_ir(...),1)` |

## C00 — Equal weight `[MIRROR]`

```c
1
```

Control chính. Không learning, không rolling window, không covariance estimation. **Nếu dynamic weight không cải thiện robustness so với C00 thì giữ C00.**

## C01 — Historical information ratio `[MIRROR]`

```c
s = generate_stats(alpha);
ts_ir(s.returns, 250)
```

Hypothesis: chất lượng recent performance có persistence. IR âm tạo output âm; **chưa xác minh** simulator xử lý sign thế nào. Kiểm tra thời điểm return có sẵn; nếu muốn không đảo component dùng C02.

## C02 — Positive IR tilt `[RESEARCH / PROBE]`

```c
s = generate_stats(alpha);
q = ts_ir(s.returns, 250);
1 + max(0, q)
```

Mọi component IR finite có baseline 1; IR dương tăng weight, negative không flip. `max`/NaN contract cần probe, **không tự backfill**. Không gắn constant 1 với một tối ưu đã chứng minh. Kiểm tra concentration, IS/OS gap, gross return, drawdown.

## C03 — Inverse volatility `[RESEARCH / PROBE]`

```c
s = generate_stats(alpha);
v = ts_std_dev(s.returns, 250);
if_else(v > 0, inverse(v), nan)
```

Hypothesis: tránh risk budget bị component volatility lớn chi phối. **Không phải true risk parity** khi covariance khác 0. Rủi ro: volatility rất nhỏ do dormant/sparse → trọng số khổng lồ. Gate minimum valid history và activity; nếu cần floor, chọn theo unit đã xác nhận, **không bịa `0.0001`**.

## C04 — Maximum signed-correlation penalty `[MIRROR]`

```c
s = generate_stats(alpha);
c = self_corr(s.returns, 500);
c = if_else(c == 1.0, nan, c);
1 - reduce_max(c)
```

Hypothesis: redundancy cao giảm lợi ích incremental. Alpha A max corr .8 → score .2; B max corr .3 → .7. Score **không nhất thiết** là final % weight. Caution: mask `c == 1` xóa cả perfect duplicates ngoài diagonal; exact compare có thể bỏ sót diagonal gần 1; tất cả peer missing cho score không xác định; negative corr làm score >1. Ưu tiên dedup trước Combo, quan sát OS sample.

## C05 — Average signed correlation `[RESEARCH / PROBE]`

```c
s = generate_stats(alpha);
c = self_corr(s.returns, 250);
c = if_else(c == 1.0, nan, c);
1 - reduce_avg(c)
```

Khác C04: phạt **redundancy điển hình** thay vì nearest duplicate. Một cluster nhỏ rất giống nhau vẫn nhận score lớn nếu các cluster khác độc lập. Chỉ dùng khi objective là average relation, **không chữa duplicate**.

## C06 — Squared correlation load `[RESEARCH / PROBE]`

```c
s = generate_stats(alpha);
c = self_corr(s.returns, 250);
1 / (1 + reduce_powersum(c, constant=2))
```

Diagonal đóng góp ~1 vào denominator thay vì mask; perfect off-diagonal duplicates vẫn bị tính. Phạt cả corr âm mạnh lẫn dương mạnh. Missing pair giảm sum giả tạo → cần common sample/coverage guard. **Không phải inverse covariance.**

## C07 — Turnover-aware weight `[RESEARCH / PROBE]`

```c
s = generate_stats(alpha);
1 / (1 + ts_mean(s.turnover, 63))
```

Hypothesis: component turnover cao có incremental cost cao hơn. Giả định turnover nonnegative và fraction — **kiểm tra unit**. Net stock trades có thể offset nhau nên component turnover ≠ marginal transaction cost. Không dùng để ép final turnover vào threshold một cách cơ học.

## C08 — Daily breadth `[RESEARCH / PROBE]`

```c
s = generate_stats(alpha);
ts_mean(min(s.long_count,s.short_count), 63)
```

Hypothesis: breadth thấp làm portfolio fragile. Rủi ro: coverage cao nhưng signal yếu, hoặc phạt sparse genuine event Alpha. Chỉ so cùng re-evaluated universe. `min` là elementwise, **không phải reduce**.

## C09 — BRAIN built-in `[MIRROR / PROBE]`

```c
combo_a(alpha, nlength=250, mode="algo1")
```

Thử **sau khi** đã có equal-weight control. Không scan cả 3 mode × hàng chục horizons để chọn IS đẹp nhất; mỗi mode là black-box family cần evidence. Xem [combo-data.md](combo-data.md) §5.

## C10 — Smooth weight `[RESEARCH / PROBE]`

```c
s = generate_stats(alpha);
q = 1 + max(0, ts_ir(s.returns, 250));
ts_mean(q, 21)
```

Chỉ test sau khi chẩn đoán weight churn cao; **khác** với `Decay` setting (tác động lên combined stock signal). Smoothing làm phản ứng chậm. Cần đo **final stock turnover** và **component weight turnover** riêng.

## C11 — Quality + diversification `[RESEARCH / PROBE]`

```c
s = generate_stats(alpha);
q = 1 + max(0, ts_ir(s.returns, 250));
c = self_corr(s.returns, 250);
q / (1 + reduce_powersum(c, constant=2))
```

Chỉ thử nếu từng quality tilt và diversity penalty riêng lẻ đã có evidence. **Không mặc định** multiplication/ratio cải thiện. Validate shape, missingness, timing trước khi chạy.

## C12 — Lagging stats `[DIAGNOSTIC]`

```c
s = generate_stats(alpha);
ts_delay(ts_ir(s.returns,250),1)
```

So với C01 để kiểm tra sensitivity với information timing. **Không khẳng định** cần thêm lag vào mọi Combo, cũng **không khẳng định** platform đã tự lag mọi statistics. Nếu performance phụ thuộc same-day component PnL chưa biết tại execution → **reject hoặc sửa timing** theo docs/UI.

## Gợi ý trình tự thử khi bắt đầu xây Combo builder

1. `C00` làm control bắt buộc (cùng Selection, cùng Settings).
2. Chọn **một** hypothesis family dựa trên diagnosis của pool (redundancy → C04/C05/C06; risk concentration → C03; churn → C10; quality → C01/C02; cost → C07; breadth → C08).
3. Giữ freeze component set, đổi **một** yếu tố mỗi lần; không đổi `universe`/`neutralization` cùng lúc.
4. Nếu dynamic không vượt C00 cả IS lẫn robustness/OS → quay lại C00. Xem [research-protocol.md](research-protocol.md) §3.
