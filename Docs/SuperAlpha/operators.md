# Operator registry theo scope cho SuperAlpha Expression

Mục lục: [README.md](README.md) · [concepts.md](concepts.md) · [selection-variables.md](selection-variables.md) · [selection-syntax.md](selection-syntax.md) · [combo-data.md](combo-data.md) · [combo-recipes.md](combo-recipes.md) · [api-contract.md](api-contract.md) · [research-protocol.md](research-protocol.md) · [project-status.md](project-status.md)

Nguồn: [`WorldQuant_BRAIN_SuperAlpha_Reference.md`](../../WorldQuant_BRAIN_SuperAlpha_Reference.md) §7 (`328-511`), §8.4 (`539-560`). **Nguồn allowlist:** Appendix SuperAlpha Operators [S5], đối chiếu snapshot 30/07/2026 [S7].

> **Ranh giới quan trọng:** đây là *full inventory tên theo snapshot appendix*, **không phải whitelist cuối cùng của tài khoản**. Dấu `?` = tên có trong nguồn nhưng **chưa đủ signature** → **không auto-generate**. Chữ ký dưới đây là dạng gọi tối thiểu/tham khảo; optional/default/overloads và entitlement phải lấy từ `GET /operators` hiện hành. Các dạng có nhãn `[S16/S17; PROBE]` chỉ để đối chiếu, **không runtime-verified**.

## Kiểm kê

| Nhóm | Số tên | Ghi chú |
|---|---:|---|
| Dùng chung Selection + Combo | 42 | §7.1 |
| Selection-only | 2 | `universe_size`, `in` (appendix có 1 + `in` từ nguồn khác) |
| Combo-only | 118 | §7.3, gồm cả 14 Reduce ở §7.4 |
| **Tổng distinct** | **161** | sau khi tách 14 reducers; ngoài appendix có `combo_a` |

Đối chiếu với project: `GET /operators` đo ngày 2026-10-23 cho scope `SELECTION` **27**, `COMBO` **101**, `REGULAR` **84** ([`all-operators.md:20-28`](../platform/catalog/all-operators.md)). **Lệch số** với appendix → bắt buộc lấy catalog thật của tài khoản trước khi khoá grammar production.

## 1. Operators dùng chung Selection + Combo (42)

| Operator | Dạng gọi | Vai trò / caution |
|---|---|---|
| `abs` | `abs(x)` | Magnitude |
| `add` | `add(x,y,...,filter=false)` | Cộng; `filter` đổi missingness |
| `and` | `and(x,y)` | Logic AND |
| `arc_cos` | `arc_cos(x)` | Domain `[-1,1]` |
| `arc_sin` | `arc_sin(x)` | Domain `[-1,1]` |
| `arc_tan` | `arc_tan(x)` | Arctan |
| `ceiling` | `ceiling(x)` | Làm tròn lên |
| `clamp` | `?` | Giới hạn khoảng; contract cần kiểm tra |
| `divide` | `divide(x,y)` | Tỷ lệ; xử lý mẫu số 0 |
| `equal` | `equal(x,y)` | So sánh bằng |
| `exp` | `exp(x)` | Hàm mũ |
| `floor` | `floor(x)` | Làm tròn xuống |
| `frac` | `frac(x)` | Phần phân số; negative convention cần kiểm tra |
| `greater` | `greater(x,y)` | So sánh lớn hơn |
| `if_else` | `if_else(condition,x,y)` | Chọn nhánh; **không giả định lazy** |
| `inverse` | `inverse(x)` | Nghịch đảo |
| `is_finite` | `is_finite(x)` | Kiểm tra hữu hạn |
| `is_nan` | `is_nan(x)` | Kiểm tra NaN |
| `is_not_finite` | `is_not_finite(x)` | Phủ định finite |
| `is_not_nan` | `is_not_nan(x)` | Phủ định NaN |
| `less` | `less(x,y)` | So sánh nhỏ hơn |
| `log` | `log(x)` | Log tự nhiên; domain dương |
| `max` | `max(x,y,...)` | Maximum elementwise |
| `min` | `min(x,y,...)` | Minimum elementwise |
| `multiply` | `multiply(x,y,...,filter=false)` | Nhân; missing filter cần kiểm tra |
| `nan_mask` | `?` | Mask liên quan NaN; semantics cần kiểm tra |
| `nan_out` | `?` | Chuyển theo điều kiện thành NaN; signature chưa khóa |
| `negate` | `negate(x)` | Đổi dấu; alias cần kiểm tra |
| `not` | `not(x)` | Logic NOT |
| `or` | `or(x,y)` | Logic OR |
| `power` | `power(x,y)` | Lũy thừa; domain và sign |
| `purify` | `purify(x)` | Loại giá trị không hợp lệ; chi tiết cần kiểm tra |
| `reverse` | `reverse(x)` | Đổi dấu |
| `round` | `round(x)` | Làm tròn; convention cần kiểm tra |
| `s_log_1p` | `s_log_1p(x)` | `sign(x)·log(1+abs(x))` [S17; PROBE] |
| `sigmoid` | `sigmoid(x)` | Sigmoid; parameter convention cần kiểm tra |
| `sign` | `sign(x)` | Dấu |
| `signed_power` | `signed_power(x,y)` | Lũy thừa giữ dấu |
| `sqrt` | `sqrt(x)` | Căn bậc hai |
| `subtract` | `subtract(x,y,...,filter=false)` | Trừ; `filter` đổi missingness |
| `tanh` | `tanh(x)` | Hyperbolic tangent |
| `to_nan` | `?` | Thay giá trị bằng NaN hoặc ngược lại; signature hiện hành cần kiểm tra |

## 2. Selection-only (2)

| Operator | Dạng gọi | Trạng thái |
|---|---|---|
| `universe_size` | `universe_size(universe)` | Appendix xác nhận |
| `in` | `in(collection,"item")` | Ví dụ Selection + general catalog xác nhận; appendix bỏ sót |

## 3. Combo-only (118)

### 3.1 Group, bucket, transform, state

| Operator | Dạng gọi | Vai trò / caution |
|---|---|---|
| `bucket` | `bucket(x,range="0,1,0.1")` | Tạo group từ khoảng; hoặc `buckets` |
| `combo_weight` | `?` | Appendix liệt kê; **chưa rõ signature/behavior → block auto-generation** |
| `convert` | `?` | Conversion; contract chưa rõ |
| `count` | `?` | Count; axis/điều kiện chưa rõ |
| `days_from_last_change` | `days_from_last_change(x)` | Tuổi thay đổi gần nhất |
| `densify` | `densify(g)` | Nén group labels |
| `filter` | `?` | Filter; input/output chưa rõ |
| `generate_stats` | `generate_stats(alpha)` | Sinh statistic object (14 members) |
| `group_backfill` | `group_backfill(x,g,d,std=4)` | Backfill từ observations của group |
| `group_count` | `group_count(x,g)` | [S16/S17; PROBE] |
| `group_extra` | `group_extra(x,weight,g)` | Điền missing theo group |
| `group_max` / `group_min` / `group_median` | `(x,g)` | Max/min/median theo group |
| `group_mean` | `group_mean(x,weight,g)` | Group mean có weight; formula cần kiểm tra |
| `group_neutralize` | `group_neutralize(x,g)` | Trừ group mean |
| `group_normalize` | `group_normalize(x,g)` | [S16/S17; PROBE] |
| `group_percentage` | `group_percentage(x,g,percentage=0.5)` | [S16/S17; PROBE] |
| `group_rank` / `group_scale` / `group_sum` | `(x,g)` | Theo group |
| `group_std_dev` / `group_zscore` | `(x,g)` | Theo group |
| `group_vector_neut` / `group_vector_proj` | `(x,y,g)` | [S16/S17; PROBE] |
| `hump` | `hump(x,hump=0.01)` | Hạn chế thay đổi output |
| `hump_decay` | `hump_decay(x,p=0)` | [S16/S17; PROBE] |
| `inst_pnl` | `inst_pnl(x)` | Instrument PnL; Combo input cần probe |
| `inst_tvr` | `inst_tvr(x,d)` | [S16/S17; PROBE] |
| `jump_decay` | `jump_decay(x,d,sensitivity=0.5,force=0.1)` | [S16/S17; PROBE] |
| `keep` | `?` | Giữ state theo điều kiện; signature chưa khóa |
| `kth_element` | `kth_element(x,d,k)` | Quan sát hợp lệ thứ k nhìn ngược |
| `last_diff_value` | `last_diff_value(x,d)` | Giá trị trước đó khác hiện tại |
| `left_tail` / `right_tail` | `?` | Tail transform; parameter cần kiểm tra |
| `log_diff` | `log_diff(x)` | [S16/S17; PROBE] |
| `normalize` | `normalize(x,useStd=false,limit=0.0)` | Center, tùy chọn standardized |
| `one_side` | `?` | One-sided transform; chưa rõ signature |
| `pasteurize` | `pasteurize(x)` | Universe/invalid-input masking; axis trong Combo cần kiểm tra |
| `position_safeguard` | `?` | Position constraint; chưa rõ contract |
| `quantile` | `quantile(x,driver="gaussian",sigma=1.0)` | Map rank sang distribution |
| `rank` | `rank(x,rate=2)` | Cross-sectional ordering |
| `rank_by_side` | `?` | Rank riêng theo sign |
| `rank_gmean_amean_diff` | `(x,y,...)` | [S16/S17; PROBE] |
| `regression_neut` / `regression_proj` | `(y,x)` | Regression residual / projection |
| `replace` | `?` | Thay values; signature chưa khóa |
| `round_down` | `?` | Precision/step chưa xác nhận |
| `scale` | `scale(x,scale=1,longscale=1,shortscale=1)` | Chuẩn hóa magnitude; axis cần kiểm tra |
| `scale_down` | `scale_down(x,constant=0)` | [S16/S17; PROBE] |
| `self_corr` | `self_corr(x,K)` | Rolling pairwise correlation |
| `tail` | `tail(x,lower=L,upper=U,newval=0)` | Thay vùng giữa; boundary cần kiểm tra |
| `trade_when` | `trade_when(event,x,exit)` | Stateful update/exit; weight behavior cần probe |
| `truncate` | `truncate(x,maxPercent=0.01)` | [S16/S17; PROBE] |
| `unit` | `?` | Unit transform; chưa xác nhận |
| `vector_neut` | `vector_neut(x,y)` | Orthogonalization; axis cần kiểm tra |
| `vector_proj` | `vector_proj(x,y)` | Nguồn cũ mâu thuẫn, không suy đoán |
| `winsorize` | `winsorize(x,std=4)` | Kiểm soát extremes |
| `zscore` | `zscore(x)` | Cross-sectional standardized value |

### 3.2 Time-series operators

`ts_arg_max`, `ts_arg_min`, `ts_av_diff`, `ts_backfill`, `ts_co_kurtosis` [PROBE], `ts_co_skewness` [PROBE], `ts_corr`, `ts_count_nans`, `ts_covariance`, `ts_decay_exp_window` [PROBE], `ts_decay_linear`, `ts_delay`, `ts_delta`, `ts_entropy` [PROBE], `ts_ir`, `ts_kurtosis`, `ts_max`, `ts_max_diff`, `ts_mean`, `ts_median`, `ts_min`, `ts_min_diff`, `ts_min_max_cps` [PROBE], `ts_min_max_diff` [PROBE], `ts_moment` [PROBE], `ts_partial_corr` [PROBE], `ts_percentage` (`?`), `ts_poly_regression` [PROBE], `ts_product`, `ts_quantile`, `ts_rank`, `ts_rank_gmean_amean_diff` (`?`), `ts_regression`, `ts_returns` [PROBE], `ts_scale`, `ts_skewness`, `ts_std_dev`, `ts_step`, `ts_sum`, `ts_theilsen` [PROBE], `ts_triple_corr` [PROBE], `ts_vector_neut` (`?`), `ts_vector_proj` (`?`), `ts_weighted_decay` [PROBE], `ts_zscore`.

Chữ ký tham khảo và caution cho từng tên nằm tại reference §7.3 (`450-495`). Đặc biệt: `ts_ir(x,d)` là **mean/std theo window, không phải annualized Sharpe mặc định**; `ts_rank(x,d,constant=0)` rank so với lịch sử của chính component.

### 3.3 Reduce operators (14, Combo-only)

`reduce_avg`, `reduce_choose`, `reduce_count`, `reduce_ir`, `reduce_kurtosis`, `reduce_max`, `reduce_min`, `reduce_norm`, `reduce_percentage`, `reduce_powersum`, `reduce_range`, `reduce_skewness`, `reduce_stddev`, `reduce_sum`. Chữ ký đầy đủ tại [combo-data.md](combo-data.md) §4.

## 4. Bảng supplemental / xung đột

| Identifier | Evidence | Decision |
|---|---|---|
| `in` | Selection examples + general catalog [S2,S8] | Cho phép **sau scope check** |
| `combo_a` | GLB guide + catalog [S6,S8] | **Probe**; [combo-data.md](combo-data.md) §5 |
| `group_cartesian_product` | General catalog ghi Combo/Regular [S8], **không có trong appendix** | Probe; cần group inputs hợp lệ |
| `combo_weight` | Appendix có, không rõ signature | **Block auto-generation** |
| `vec_*` | Không nằm trong appendix snapshot | **Không thêm vô điều kiện** |

## 5. Nguyên tắc khi dựng operator registry cho grammar

1. **Không dùng chung field/operator whitelist** giữa `REGULAR`, `SELECTION`, `COMBO`.
2. Mỗi operator lưu: `name`, `scope`, `signature` (từ `GET /operators`), `input_shape`, `output_shape`, `missingness contract`, `runtime_status`.
3. Mọi tên có `?` hoặc `[PROBE]` bị chặn khỏi auto-generation cho tới khi probe/đọc docs hiện hành.
4. Scope `group` trong Combo **không mặc định** là stock sector khi input là component matrix.
5. Không cho raw `alpha` tensor trực tiếp làm final weight nếu chưa có output documented.
