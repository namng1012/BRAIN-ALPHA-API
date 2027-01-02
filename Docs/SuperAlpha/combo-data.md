# Combo data, tensor contract và các operator đặc biệt

Mục lục: [README.md](README.md) · [concepts.md](concepts.md) · [selection-variables.md](selection-variables.md) · [selection-syntax.md](selection-syntax.md) · [combo-recipes.md](combo-recipes.md) · [operators.md](operators.md) · [api-contract.md](api-contract.md) · [research-protocol.md](research-protocol.md) · [project-status.md](project-status.md)

Nguồn: [`WorldQuant_BRAIN_SuperAlpha_Reference.md`](../../WorldQuant_BRAIN_SuperAlpha_Reference.md) §6 (`284-326`), §8.2–§8.5 (`526-570`). Mức tin cậy: `MIRROR` cho `alpha`, `generate_stats`, 14 members, `self_corr`, reducers; `MIRROR / PROBE` cho `combo_a`.

## 1. Input `alpha` và `generate_stats(alpha)`

`alpha` là **input đặc biệt** do BRAIN đưa vào Combo — **không phải data field cổ phiếu**, cũng không phải tự gán một Regular Alpha expression vào nó `[MIRROR]`. `generate_stats(alpha)` trả object chứa các statistic matrix, truy bằng member access `s.returns`.

```c
s = generate_stats(alpha);
ts_ir(s.returns, 250)
```

### Full statistic inventory — 14 members

Mọi member có shape $D \times A$ (ngày × component). Nguồn **không cung cấp đủ exact units** cho mọi member.

| Member | Quantity | Research use |
|---|---|---|
| `s.drawdown` | Drawdown lũy kế từ peak | Stress/risk; kiểm tra sign và scale |
| `s.hold_pnl` | PnL từ phần vị thế giữ lại | Holding-driven edge |
| `s.hold_shares` | Lượng shares không giao dịch | Activity composition |
| `s.hold_value` | Giá trị phần shares giữ lại | Holding exposure |
| `s.long_count` | Số instrument weight dương | Daily long breadth |
| `s.long_value` | Tổng positive weights/value | Long exposure |
| `s.pnl` | PnL ròng theo ngày | Return stream/risk |
| `s.returns` | PnL tương đối book size theo mô tả Combo | Daily component return |
| `s.short_count` | Số instrument weight âm | Daily short breadth |
| `s.short_value` | Tổng magnitude phía short | Short exposure |
| `s.trade_pnl` | PnL từ shares được giao dịch | Trading-driven edge |
| `s.trade_shares` | Lượng shares giao dịch | Activity |
| `s.trade_value` | Giá trị shares giao dịch | Trading intensity |
| `s.turnover` | Giá trị giao dịch tương đối book size | Trading cost proxy |

**Không suy ra:** `s.returns` annualized hay cùng denominator với UI `Returns`; shares là số instrument; PnL ròng sau mọi loại chi phí. `s.sharpe`, `s.fitness`, `s.margin`, `s.os_sharpe`, `s.correlation` **không có** trong bảng — có thể tính estimator từ statistic hợp lệ, nhưng không gọi là metric chính thức BRAIN khi formula chưa xác thực.

## 2. Tensor contract

```text
A,D,I -> generate_stats -> stats.member[D,A]
stats.member[D,A] -> ts_* -> weights[D,A] (thông thường)
stats.member[D,A] -> self_corr -> [D,A,A]
[D,A,A] -> reduce_* -> [D,A,1] -> weight per component (documented example)
[D,A] -> reduce_* -> [D,1] -> pool-wide statistic (broadcast cần probe)
```

Phân tách scope:

- **Selection KHÔNG dùng:** `alpha`, `generate_stats`, `stats.*`, `self_corr`, `reduce_*`, `ts_*`.
- **Combo KHÔNG mặc định truy cập:** `author_*`, `tags`, `datafields`, `os_start_date` hay bất kỳ Selection field nào.
- Operator được phép trong Combo **không bảo đảm** mọi input shape đều hợp lệ.
- Cross-sectional ops trên $[D,A]$ dự kiến chạy theo Alpha axis — **phải probe** nếu implementation cần bảo đảm.
- Combo score âm / NaN có semantics chưa xác minh → baseline dùng trọng số **dương, finite**.

## 3. `self_corr(input, lookback)` `[MIRROR]`

```c
s = generate_stats(alpha);
c = self_corr(s.returns, 250);
```

Tại mỗi ngày tạo **pairwise correlation** của các chuỗi trong window → $[D,A,A]$. Diagonal thường là `1` nếu có variance và dữ liệu hợp lệ. NaN có thể xuất hiện với constant return, sparse OS hoặc window quá ngắn. Exact rolling endpoint, minimum samples và missing handling **chưa khóa**.

**Ba khái niệm khác nhau, không trộn:**
| Tên | Ở đâu | Ý nghĩa |
|---|---|---|
| `self_corr(x,K)` | Combo DSL | Rolling pairwise correlation giữa các component |
| `self_correlation` | Selection metadata | Self-correlation metadata của từng Alpha |
| `SelfCorr` | Submission check | Check tương quan với alpha đã submit |

## 4. Full Reduce reference — 14 operators `[MIRROR]`

Với input `x` có shape $D \times A$ hoặc $D \times A \times A$, Reduce **collapse chiều cuối**. Thông số/default lấy từ appendix; không khẳng định index base của `nth` hay scale của threshold `reduce_stddev` khi nguồn không ghi rõ.

| Operator | Dạng gọi | Quantity / parameters |
|---|---|---|
| `reduce_avg` | `reduce_avg(x,threshold=0)` | Mean các observation không NaN; `threshold` = số lượng tối thiểu valid |
| `reduce_choose` | `reduce_choose(x,nth=k,ignoreNan=true)` | Phần tử vị trí k; **không phải percentile**; `k` bắt buộc |
| `reduce_count` | `reduce_count(x,threshold=q)` | Đếm phần tử `> q`; **không đơn thuần** đếm non-NaN |
| `reduce_ir` | `reduce_ir(x)` | IR theo chiều cuối; zero-variance behavior unknown |
| `reduce_kurtosis` | `reduce_kurtosis(x)` | Kurtosis; estimator convention unknown |
| `reduce_max` | `reduce_max(x)` | Maximum |
| `reduce_min` | `reduce_min(x)` | Minimum |
| `reduce_norm` | `reduce_norm(x)` | Absolute sum theo nguồn; kiểm tra NaN |
| `reduce_percentage` | `reduce_percentage(x,percentage=0.5)` | Percentile 0–1, median mặc định |
| `reduce_powersum` | `reduce_powersum(x,constant=2,precise=false)` | Tổng lũy thừa; `precise` liên quan power >4 |
| `reduce_range` | `reduce_range(x)` | `max − min`, NaN nếu không có valid element |
| `reduce_skewness` | `reduce_skewness(x)` | Skewness |
| `reduce_stddev` | `reduce_stddev(x,threshold=0)` | Standard deviation; `threshold` là **% valid** theo nguồn, scale chưa khóa |
| `reduce_sum` | `reduce_sum(x)` | Sum |

`threshold=0` ở `reduce_avg/stddev` nghĩa **không có yêu cầu minimum bổ sung**, **không bảo đảm** all-NaN output là 0. `reduce_choose` dùng thứ tự array; `reduce_percentage` sắp xếp values. `reduce_count(c,0.7)` còn đếm diagonal nếu không mask trước.

Với correlation âm: dùng **signed corr** nếu mục đích hedging; dùng **absolute corr** nếu mục đích phát hiện trùng cơ chế bất kể sign. Hai objective **không đồng nhất**.

## 5. `combo_a` `[MIRROR / PROBE]`

```c
combo_a(alpha, nlength=250, mode="algo1")
combo_a(alpha, nlength=250, mode="algo2")
combo_a(alpha, nlength=250, mode="algo3")
```

General operator catalog mirror [S8] mô tả `combo_a` là **weighting dựa trên performance lịch sử và variability trong `nlength` ngày**; ba mode khác nhau ở phương pháp balancing. GLB SuperAlpha guide [S6] cũng khuyến nghị thử.

**Không có formula chính xác** cho từng mode; **không gán** mode nào là mean-variance, minimum variance hay risk parity. **Không có bằng chứng** `combo_weight` là alias của `combo_a`. Probe availability trước, so cùng pool với `1`; kiểm tra điều kiện OS short history.

Xem [combo-recipes.md](combo-recipes.md) cho 13 recipe C00–C12 và [operators.md](operators.md) cho registry đầy đủ.
