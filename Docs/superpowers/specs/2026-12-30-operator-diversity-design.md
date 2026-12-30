# Operator diversity cho expression builders — design

Ngày: 2026-12-30. Phạm vi: `Functions/generation/operator_builders.py` (các unit
nhỏ nhất cấu thành một expression) và lớp gọi chúng trong
`Functions/generation/expression_builder.py`. Chưa code theo tài liệu này cho
đến khi được duyệt riêng.

## Intent và why

Mục tiêu: expression sinh ra đa dạng hơn về *ý tưởng* (ý tưởng kinh tế mà một
leaf/join diễn tả), không chỉ đa dạng bề mặt, mà không làm cồng kềnh: giữ
nguyên các builder hiện có ở `operator_builders.py` (5 nhóm theo chữ ký:
`MatrixBinary`, `Variadic`, `MatrixUnary`, `Vector`, `Group`), không thêm
operator platform mới, không đổi schema `OperatorProfile`
(`category/name/config/implicit`).

## Hiện trạng (đã đọc code)

- `UNARY_FAMILIES` (`expression_builder.py:74-97`) chia 41 unary operator
  thành 5 family lệch số lượng: CROSS_SECTIONAL 19, LEVEL_SMOOTH 9,
  MOMENTUM 7, VOLATILITY 4, MEAN_REVERSION 2. `_pick` chọn đều trong pool,
  nên gần nửa wrapper là biến đổi hình dạng/ánh xạ hạng na ná nhau.
- Chống trùng ý tưởng hiện chỉ có ở mức family và chỉ cho leaf trùng field
  (`_contrasting_leaf`, `expression_builder.py:1902-1934`). Hai leaf khác
  field vẫn có thể lặp cùng một ý tưởng trong một expression.
- Window được rút độc lập ở từng builder (`WINDOW_DAYS=(3,252)`,
  `operator_builders.py:75,588`; `distribution="balanced"` chia 5 bucket
  theo `IntegerSampler.buckets` ở `Functions/utils/random.py:40-73`), nên
  chuỗi wrap của một leaf không có một horizon thống nhất để gọi là một ý
  tưởng.

## Approaches đã xét

1. **Pattern + chống trùng lặp (đã chọn).** Subfamily nhãn mịn + anti-repeat
   theo signature ở cấp expression + horizon dùng chung theo leaf (Phase 1),
   rồi thêm recipe ghép từ builder sẵn có (Phase 2). Ít code nhất, tăng
   diversity về ý tưởng.
2. Chỉ làm giàu không gian tham số: giữ nguyên cách ghép, chỉnh phân phối
   window/mode/flag. Diff nhỏ nhưng dễ sinh nhiều expression giống nhau về ý
   tưởng — loại.
3. Mở rộng catalog operator của platform rồi mới thêm pattern: giàu nhất
   nhưng cồng kềnh và rủi ro operator không hợp lệ — loại cho đợt này.

## Phase 1 — nhãn mịn + anti-repeat + shared horizon

### 1.1 Subfamily (chỉ là nhãn, không đổi family cũ)

Thêm `UNARY_SUBFAMILY_OF: dict[str, str]` trong `ExpressionBuilder`, suy ra
từ các tuple tĩnh đặt cạnh `UNARY_FAMILIES`, để `UNARY_FAMILIES` và
`UNARY_FAMILY_OF` giữ nguyên giá trị cho mọi caller hiện tại:

| Subfamily | Thuộc family | Operator |
|---|---|---|
| SHAPE | CROSS_SECTIONAL | `abs, log, sqrt, sign, reverse, inverse` |
| RANK_MAP | CROSS_SECTIONAL | `rank, zscore, scale, normalize, quantile, ts_quantile, ts_scale` |
| CLIP | CROSS_SECTIONAL | `tail, winsorize, pasteurize, hump` |
| CHANGE | MOMENTUM | `last_diff_value, ts_delta, ts_returns, ts_av_diff, ts_max_diff` |
| TIMING | MOMENTUM | `ts_arg_max, ts_arg_min` |
| SMOOTH | LEVEL_SMOOTH | `ts_mean, ts_sum, ts_decay_linear, ts_backfill, ts_product` |
| POSITION | LEVEL_SMOOTH | `ts_rank, ts_delay, ts_count_nans, days_from_last_change` |
| MEANREV | MEAN_REVERSION | `ts_ir, ts_zscore` |
| DISPERSION | VOLATILITY | `ts_kurtosis, ts_std_dev` |
| TURNOVER | VOLATILITY | `ts_target_tvr_decay, ts_target_tvr_hump` |

Các operator không nằm trong `UNARY_FAMILY_OF` hôm nay (`trade_when`) không
nhận subfamily; signature của chúng dùng chính tên operator.

### 1.2 Signature và anti-repeat

- Signature của một unary call đã build: `(subfamily, bucket)` trong đó
  `bucket` là chỉ số 0..4 của window config `d`/`window` theo
  `IntegerSampler.buckets(3, 252)` (`MatrixUnary.WINDOW_DAYS`), hoặc
  `None` khi operator không có window. Signature chỉ dùng nội bộ khi sinh,
  không ghi vào profile.
- `ExpressionBuilder` giữ `self._used_signatures: set[tuple[str, int | None]]`
  cho từng lần `build()` (reset trước vòng levels trong `build()`), và helper
  `_signature_of(profile) -> tuple[str, int | None] | None` đọc subfamily từ
  tên operator và bucket từ `profile["config"]`.
- Áp dụng anti-repeat tại đúng hai điểm chọn operator sẵn có:
  `_family_wrap` (`expression_builder.py:1956-1973`) và nhánh unary của
  `_wrap` (`expression_builder.py:1974-1999`). Cách làm: thử các operator
  trong pool không lặp lại; operator đầu tiên mà signature
  `(subfamily, bucket)` của nó chưa dùng thì thắng. Nếu mọi operator trong
  pool đều đã dùng signature đó thì giữ kết quả đầu tiên (fallback như
  `_family_pool` hôm nay). Sau khi build thành công và nằm trong ngân sách,
  ghi signature vào set. Lọc theo *toàn bộ bucket của operator* (kiểu
  “operator chỉ bị loại khi cả 5 bucket đã dùng”) là sai với invariant này.
- Không áp anti-repeat cho GROUP wrappers và Vector: chúng đi đường riêng
  (`group_pool`, `_leaf` nhánh VECTOR) và không có subfamily.
- Recipe cũng tôn trọng invariant: `_recipe` trả `None` nếu bất kỳ unary
  profile nào trong node trùng signature đã dùng hoặc tự trùng nhau; thành
  công thì `_leaf` ghi mọi signature đó vào set.
- `_used_signatures` là trạng thái của **một lần thử** trong `build`, không
  tích luỹ qua các lần thử bị loại: snapshot trước `_tree`/`_post_wrap`,
  khôi phục khi lần thử bị loại bởi ngân sách, chỉ giữ lại khi expression
  được chấp nhận.

### 1.3 Shared horizon theo leaf

- Thêm tham số tuỳ chọn `d: int | None = None` vào `MatrixUnary.get`, chỉ
  forward xuống builder có tham số `d` tường minh (mọi `ts_*` một-window,
  `kth_element`, `last_diff_value`, `tail`, `ts_backfill`): khi `d` được
  truyền, builder dùng đúng giá trị đó thay vì rút, không đổi chữ ký từng
  builder. Không đụng `MatrixBinary.get` (không caller nào truyền `d`;
  YAGNI). Các operator window không mang tên `d` được miễn trừ khỏi shared
  horizon: `winsorize` (`window`), `trade_when` (`d1/d2` độc lập),
  `ts_target_tvr_*` (không window) — chúng tự rút như hiện tại và chỉ đóng
  góp phần subfamily vào signature với `bucket=None`, trừ `trade_when`
  dùng tên riêng. `_signature_of` đọc bucket từ khóa config đầu tiên có
  trong (`d`, `window`, `lookback`) cho các lần tự rút đó.
- Thêm `HORIZON_STREAM = 92` (số trống tiếp theo sau max 91 hiện có của
  `ExpressionBuilder`; `test_entropy_streams.py` gác trùng) và
  `HORIZON_DAYS` theo `MatrixUnary.WINDOW_DAYS`. Trong `_leaf`
  (`expression_builder.py:2026-2058`) và `_post_wrap`
  (`expression_builder.py:2001-2024`), rút một `d` cho cả chuỗi wrap của
  node đó bằng `IntegerSampler.sample(HORIZON_DAYS, None, HORIZON_STREAM,
  distribution="balanced")` — cùng một stream, rút riêng từng lần gọi nên
  không tương quan với lần rút trước — truyền xuống `_wrap/_family_wrap`.
  Nhánh GROUP của `_wrap` không nhận `d` này (miễn trừ như VECTOR).
- `_family_wrap` và `_wrap` nhận thêm `d: int | None = None` và forward
  xuống `MatrixUnary.get`. Các đường gọi khác (bên ngoài `_leaf/_post_wrap`)
  giữ nguyên hành vi cũ (`d=None` → builder tự rút).
- Điều kiện dừng: mỗi leaf/node rút horizon một lần; không rút lại giữa
  chuỗi. `replicate()` không đổi vì mọi `d` đã nằm trong `profile["config"]`.

## Phase 2 — 50 recipe đã dịch sang builder hiện tại

Ghi chú lịch sử: bản đầu của mục này có 6 recipe. Nó bị thay bằng danh mục
50 mẫu dưới đây sau hai vòng red-team: (a) loại mọi mẫu trùng một builder
đơn đã có trong `operator_builders.py`; (b) dịch công thức về đúng ngữ
nghĩa builder của project. Điều kiện tiên quyết đã được code và test ở
`tests/test_operator_diversity.py` trước Phase 2: `MatrixBinary.get`
forward `d/lag/rettype/seed` cho `ts_corr`, `ts_covariance`,
`ts_regression`, và `MatrixBinary.ratio` render chia thật
`x / (y + 0.0001)`. `ratio` chỉ dùng trong recipe, không đưa vào
`BINARY_POOL`; `divide` giữ nguyên semantics cũ `x / (x + y + 0.0001)`.

### Quy tắc gắn field và join (chốt với operator 2026-12-30)

- **Ghép field ngẫu nhiên, không ngữ nghĩa**: các recipe hai field lấy
  hai leaf MATRIX đã được `draw_fields` rút; tên và mô tả chỉ nói
  "coupling" (ghép hai tín hiệu), không đặt tên kinh tế riêng như
  Amihud hay beta cho một cặp field ngẫu nhiên.
- **Join lai (hybrid)**: join nội bộ của recipe trên **cùng một field**
  trừ/nhân thẳng, không qua `_rank_wrap`, vì hai vế dùng chung một
  thước đo. Join giữa **hai field khác nhau** với operator thuộc
  `SCALE_SENSITIVE` (`add`, `subtract`, `multiply`, `signed_power`,
  `max`, `min`) thì mỗi operand qua `_rank_wrap` như `_join_round`
  hiện tại. `ts_corr`, `ts_regression`, `vector_neut`, `ratio` không
  rank-wrap: tương quan không nhạy scale, còn mẫu số `ratio` luôn cấu
  tạo không âm (xem bảng).
- Mọi recipe dùng builder trực tiếp với tham số tường minh khi công
  thức cần nó (window dùng chung, `rettype=1, lag=0`, `mode` của group,
  ngưỡng của `trade_when`), không qua đường rút ngẫu nhiên mặc định.

### Điểm tích hợp theo tầng

Recipe vẫn là lựa chọn song song ở các tầng sẵn có, trả node cây đúng
hình dạng `_leaf`/`_join_round` đang tạo, để `_tree_profile/_walk/
_replay` tái hiện bằng `replicate()` không đổi format. Recipe chỉ áp
khi `effective_operator_count` của kết quả không vượt ngân sách truyền
vào; vượt thì bỏ recipe và quay về đường cũ. Signature anti-repeat
(1.2) áp cho mọi unary profile trong node recipe như quy tắc cũ; các
binary của recipe không có signature nên giới hạn đã biết này giữ
nguyên (chống trùng chỉ trong phạm vi recipe tự kiểm tra lẫn nhau).

- **Tầng L (chuỗi một field)** và **tầng S (join nội bộ cùng field)**:
  gắn ở `_leaf` khi `family is None`, thay vòng wrap thường. Tầng S là
  node `join` hai con tự xây cùng đọc field đó, `operators` chứa đúng
  một binary profile, không rank-wrap (xem quy tắc lai).
- **Tầng C (coupling hai field)**: gắn ở `_tree` sau `_leaves`, trước
  các vòng `_join_round`: rút coin, chọn hai leaf MATRIX phân biệt,
  dựng node coupling từ expression của hai leaf, thay hai node đó bằng
  node coupling rồi join tiếp như thường. Cần tối thiểu hai leaf
  MATRIX; leaf VECTOR không tham gia tầng C.
- **Tầng G (group)**: chuỗi/join ở `_leaf` khi `group_id is not None`,
  gọi `Group.get` với `mode=1` ép cứng; `group_mean` thêm
  `weight_mode=1`, `group_backfill` thêm `window=d` dùng chung để
  builder không tự bọc `ts_rank` với window riêng.
- **Tầng V (vector)**: ở nhánh VECTOR của `_leaf`, sau phép `vec_*` đã
  rút, thay chuỗi wrap thường bằng chuỗi/join của recipe trên biểu
  thức đã rút gọn. Không dùng hai phép `vec_*` nối tiếp nhau.

### Danh mục 50 recipe

`A`, `B` là hai field MATRIX do draw quyết định, `G` là `group_id`,
`V` là field VECTOR. Mọi `d` trong một recipe là window dùng chung cho
recipe đó. Cột tầng dùng các nhãn L/S/C/G/V ở trên.

| # | Tên | Công thức đã dịch | Tầng |
|---|---|---|---|
| 1 | signed efficiency | `ratio(ts_delta(A,d), ts_sum(abs(ts_delta(A,1)),d))` | S |
| 2 | fast-slow level | `subtract(ts_mean(A,d_fast), ts_mean(A,d_long))`, `d_fast<d_long<=252` | S |
| 3 | decay momentum | `ts_decay_linear(ts_delta(A,1),d)` | L |
| 4 | acceleration | `ts_delta(ts_delta(A,d_fast),d_slow)` | L |
| 5 | momentum position | `ts_rank(ts_returns(A,d_fast),d_slow)` | L |
| 6 | deviation from decay mean | `subtract(A, ts_decay_linear(A,d))` | S |
| 7 | point deviation | `subtract(A, kth_element(A,d,k))` | S |
| 8 | sign breadth | `ts_sum(sign(ts_delta(A,1)),d)` | L |
| 9 | horizon spread | `subtract(ts_returns(A,d_fast), ts_returns(A,d_slow))` | S |
| 10 | realised vol | `ts_std_dev(ts_returns(A,1),d)` | L |
| 11 | vol expansion | `ratio(ts_std_dev(A,d_fast), ts_std_dev(A,d_slow))` | S |
| 12 | vol-of-vol | `ts_std_dev(ts_std_dev(A,d_fast),d_slow)` | L |
| 13 | total path | `ts_sum(abs(ts_delta(A,1)),d)` | L |
| 14 | dispersion ratio | `ratio(ts_std_dev(A,d), ts_mean(abs(A),d))` | S |
| 15 | move-per-volume coupling | `ts_mean(ratio(abs(ts_returns(A,1)), abs(B)),d)` | C |
| 16 | coupling change | `ts_delta(ts_mean(ratio(abs(ts_returns(A,1)), abs(B)),d_fast),d_slow)` | C |
| 17 | abnormal magnitude | `ratio(abs(A), ts_mean(abs(A),d))` | S |
| 18 | weighted momentum coupling | `ratio(ts_sum(multiply(B, ts_returns(A,1)),d), ts_sum(abs(B),d))`, nhân rank-wrap theo quy tắc lai | C |
| 19 | group momentum rank | `group_rank(ts_returns(A,d),G)` ép `mode=1` | G |
| 20 | peer deviation | `subtract(A, group_mean(A,G))` ép `mode=1, weight_mode=1` | G |
| 21 | group rank change | `ts_delta(group_rank(A,G),d)` ép `mode=1` | G |
| 22 | peer magnitude ratio | `ratio(abs(A), group_backfill(abs(A),G,window=d))` ép `mode=1` | G |
| 23 | lagged coupling | `ts_corr(ts_delay(A,1), B, d)` | C |
| 24 | smoothed coupling | `ts_mean(ts_corr(A,B,d_fast),d_slow)` | C |
| 25 | coupling slope change | `ts_delta(ts_regression(A,B,d,lag=0,rettype=1),d_slow)` | C |
| 26 | vector dispersion change | `ts_delta(vec_stddev(V),d)` | V |
| 27 | vector average position | `ts_rank(vec_avg(V),d)` | V |
| 28 | vector coverage change | `ts_delta(vec_count(V),d)` | V |
| 29 | timing asymmetry | `subtract(ts_arg_max(A,d), ts_arg_min(A,d))` | S |
| 30 | jump since last change | `subtract(A, last_diff_value(A,d))` | S |
| 31 | timing-gated flip | `if_else` gọi thẳng builder, `s1=s2=1, mode=0`, hai nhánh `ts_returns(A,d)` và `reverse(ts_returns(A,d))` | S |
| 32 | orthogonal coupling | `vector_neut(ts_returns(A,d), ts_returns(B,d))` | C |
| 33 | hedged coupling | `subtract(ts_returns(A,d), multiply(ts_regression(A,B,d,lag=0,rettype=1), ts_returns(B,d)))`, trừ/nhân rank-wrap theo quy tắc lai | C |
| 34 | spread zscore | `ts_zscore(subtract(A,B),d)`, trừ rank-wrap theo quy tắc lai | C |
| 35 | corr-gated momentum | `multiply(ts_returns(A,d), ts_corr(A,B,d))`, nhân rank-wrap theo quy tắc lai | C |
| 36 | rank divergence | `subtract(rank(ts_delta(A,d)), rank(ts_delta(B,d)))` | C |
| 37 | directional pressure | `multiply(sign(ts_returns(A,1)), ratio(abs(B), ts_mean(abs(B),d)))`, nhân rank-wrap theo quy tắc lai | C |
| 38 | momentum × coupling rank | `multiply(ts_returns(A,d), rank(ts_mean(ratio(abs(ts_returns(A,1)), abs(B)),d)))`, nhân rank-wrap theo quy tắc lai | C |
| 39 | vol-normalised MA spread | `ratio(subtract(ts_mean(A,d_fast), ts_mean(A,d_long)), ts_std_dev(A,d_long))` | S |
| 40 | kurtosis-gated momentum | `multiply(ts_returns(A,d), ts_kurtosis(A,d))` | S |
| 41 | signed coupling vol | `multiply(sign(ts_covariance(A,B,d)), ts_std_dev(ts_returns(A,1),d))`, nhân rank-wrap theo quy tắc lai | C |
| 42 | coupling change | `ts_delta(ts_corr(A,B,d_fast),d_slow)` | C |
| 43 | group momentum dispersion | `group_std_dev(ts_returns(A,d),G)` ép `mode=1` | G |
| 44 | group momentum mean | `group_mean(ts_returns(A,d),G)` ép `mode=1, weight_mode=1` | G |
| 45 | peer momentum deviation | `subtract(ts_delta(A,d), group_mean(ts_delta(A,d),G))` ép `mode=1, weight_mode=1` | G |
| 46 | missingness-damped momentum | `ratio(ts_returns(A,d), add(ts_count_nans(A,d), abs(ts_returns(A,d))))` | S |
| 47 | breakout staleness | `multiply(sign(ts_delta(A,d)), days_from_last_change(A))` | S |
| 48 | peak-age momentum | `multiply(ts_arg_max(A,d), abs(ts_returns(A,d)))` | S |
| 49 | vector revision velocity | `ratio(ts_delta(vec_avg(V),d), ts_mean(abs(vec_avg(V)),d_slow))` | V |
| 50 | threshold-gated momentum | `trade_when(ts_returns(A,d_fast), t1=0.7, d1=d_fast, d2=d_slow)`; `t2` để builder rút như hiện tại | L |

Mẫu cũ 26 (`vec_stddev/vec_avg`) và 27 (`vec_min/vec_max` vị trí) bị
bỏ vì chuỗi hai phép `vec_*` vô nghĩa; 26–28 ở bảng này là bản thay
thế trên biểu thức đã rút gọn một lần. Sáu recipe bản đầu không giữ
nguyên văn, ý tưởng của chúng được kế thừa dưới dạng biến thể đã dịch
ở trên (deviation-from-decay-mean #6, fast-slow #2, smoothed momentum
#3, group-relative #19/#21, dispersion ratio #14); riêng dạng chuẩn
hoá rủi ro bằng `ts_delta/ts_std_dev` chưa có nguyên văn trong 50 mẫu
này và không được tính là đã bao hàm.

Điểm tích hợp: thêm `RECIPES` (tuple tên, theo tầng), `RECIPE_PROBABILITY`
và `RECIPE_COIN_STREAM` trong `ExpressionBuilder`. Ở `_leaf` chỉ khi
`family is None` mới rút coin recipe của tầng L/S/G/V (V kèm điều kiện
field VECTOR); ở `_tree` rút coin tầng C. Một leaf/node áp tối đa một
recipe; thất bại (ngân sách, thiếu `group_id`, thiếu leaf MATRIX thứ
hai) thì rơi về đường cũ.

### Chốt mở rộng 2026-12-30: 3 nhóm recipe, ~30 mỗi nhóm

Quyết định của operator: giữ 46 mẫu MATRIX cũ (#1–25, #29–50; bỏ 4 mẫu
VECTOR #26–28, #49 vì VECTOR trả scalar, không phải matrix để tiếp tục
sinh expression), rồi research bổ sung từ Kakushadze [101 Formulaic
Alphas](https://arxiv.org/abs/1601.00991) và *Finding Alphas* (Kakushadze &
Tulchinsky) để đạt ~30 mẫu **mỗi nhóm**. Red-team trung thực: **UNARY 31 /
BINARY 30 / GROUP 20 = 81 ứng viên mới**; GROUP dừng ở 20 vì chỉ có 9 group
operator, 10 mẫu còn lại chỉ là biến thể đổi input `A ↔ ts_delta/ts_returns`
hoặc đổi `mode`, tức near-duplicate — không padding.

**Phân loại theo `operator_builders.py`** (số matrix input + GROUP, không
theo root operator): `unary` = 1 matrix in (`MatrixUnary`, 24 mẫu cũ),
`binary` = 2 matrix in (`MatrixBinary`, 31 mẫu cũ S+C), `group` = 1 matrix +
`group_id` (`Group`, 7 mẫu cũ G). Mọi recipe trả matrix.

**Cơ chế 50/50 thay random operator** (thay cho phần "Điểm tích hợp theo
tầng" ở trên, chỉ áp cho 81 ứng viên mới): coin bốc **tại `_leaf`** (unary/
group thay vòng `max_wrappers`; group khi có `group_id`) và **tại
`_join_round`** (binary thay `MatrixBinary.get` ngẫu nhiên). `_post_wrap`
trên root **không đổi** — vẫn `0..POST_WRAPPERS` như hiện tại. Không tách
nhánh cấp alpha, không tắt post-wrap. Các mẫu cũ được giữ làm hạt nhân trong
bảng gốc ở trên; khi triển khai, rà trùng chéo với 81 ứng viên mới theo
operator multiset trước khi đưa vào `recipes.py`.

**3 lỗi dịch đã sửa khi chốt** (đối chiếu trực tiếp `operator_builders.py`):
- `if_else` (`operator_builders.py:449-464`): nếu operand không bắt đầu bằng
  `rank/ts_rank/scale/ts_scale`, builder tự bọc `ts_rank(*, dx/dy)` với
  `dx/dy` rút `60..252`. Mọi recipe `if_else` phải pin `dx`, `dy` tường minh
  hoặc cho operand đã ở dạng rank, nếu không sẽ lệch công thức gốc.
- `trade_when` (`operator_builders.py:1021-1047`): chỉ nhận một biểu thức `x`
  và lấy chính `x` làm giá trị; không có tham số nhánh giá trị riêng. Công
  thức Kakushadze dạng `trade_when(điều_kiện, giá_trị, ...)` phải viết lại
  bằng `x` duy nhất (như #50 đã làm).
- `kth_element` (`operator_builders.py:651`): `k ∈ {1, 2}`; mọi recipe dùng
  `k` phải pin trong tập này và pin `d`.

**Bảng 81 ứng viên mới** (đã sửa 3 lỗi ở trên; `A`, `B` là hai field MATRIX,
`G` là `group_id`, `d` là window dùng chung; mỗi hàng có nguồn và operator
multiset riêng, không trùng 46 mẫu cũ lẫn nhau):

#### UNARY (31)

| Nguồn | Công thức đã dịch |
|---|---|
| Kakushadze #4 | `ts_rank(rank(A), d)` |
| Kakushadze #38 | `multiply(ts_rank(A, d), rank(reverse(A)))` |
| Kakushadze #17 | `multiply(rank(ts_rank(A, d)), rank(ts_delta(ts_delta(A,1),1)))` |
| Kakushadze #34 | `subtract(rank(ratio(ts_std_dev(A,d), ts_std_dev(A,1))), rank(ts_delta(A,1)))` |
| Kakushadze #8 | `ts_delta(multiply(ts_sum(A,d), ts_sum(ts_returns(A,1),d)), d_slow)` |
| Kakushadze #29 | `ts_sum(ts_product(ts_rank(rank(reverse(ts_delta(A,d))),1),1),d_slow)` |
| Kakushadze #32 | `add(scale(subtract(ts_mean(A,d),A)), scale(ts_corr(A,ts_delay(A,1),d_slow)))` |
| Kakushadze #33 | `rank(reverse(ratio(subtract(1,A),1)))` (dịch bằng biểu thức infix `(1 - A)`) |
| Kakushadze #52 | `multiply(subtract(ts_delay(A,d),A), rank(ts_sum(ts_returns(A,1),d_slow)))` |
| Kakushadze #57 | `ratio(subtract(A,ts_decay_linear(A,1)), ts_decay_linear(ts_arg_max(A,d),1))` |
| Kakushadze #60 | `subtract(scale(rank(multiply(ts_delta(A,1),A))), scale(rank(ts_arg_max(A,d))))` |
| Kakushadze #46/49/51 | `trade_when(subtract(ts_mean(A,d_fast), ts_mean(A,d_long)), t1=0.1, d1=d_fast, d2=d_slow)` (chỉ 1 operand `x`) |
| Finding Alphas ch.7 | `reverse(ts_delta(A,d))` |
| Finding Alphas ch.12 | `log(ratio(add(1,rank(A)), subtract(1,rank(A))))` (infix `1 ± rank(A)`) |
| Finding Alphas ch.12 | `ts_zscore(winsorize(A),d)` |
| Finding Alphas ch.7 | `ts_sum(hump(ts_delta(A,1)),d)` |
| Finding Alphas ch.7 | `ts_decay_linear(hump(ts_delta(A,1)),d)` |
| Finding Alphas ch.10 | `rank(zscore(A))` |
| Finding Alphas ch.12 | `quantile(ts_rank(A,d))` |
| Finding Alphas ch.6 | `subtract(kth_element(A,d,k=2), kth_element(A,d,k=1))` |
| Finding Alphas ch.13 | `ts_rank(reverse(ratio(A,ts_mean(A,d))),d_slow)` |
| Kakushadze #35 | `multiply(ts_rank(A,d), multiply(reverse(ts_rank(A,d_fast)), reverse(ts_rank(ts_returns(A,1),d_slow))))` |
| Kakushadze #19 | `multiply(sign(add(ts_delta(A,d),ts_delta(A,1))), add(1,rank(add(1,ts_sum(ts_returns(A,1),d_long)))))` |
| Kakushadze #39 | `multiply(reverse(rank(multiply(ts_delta(A,d), reverse(rank(ts_decay_linear(ratio(A,ts_mean(A,d)),d_fast)))))), add(1,rank(ts_sum(ts_returns(A,1),d_long))))` |
| Kakushadze #84 | `signed_power(ts_rank(subtract(A,ts_mean(A,d)),d_slow), ts_delta(A,d))` |
| Kakushadze #81 | `rank(log(ts_product(rank(signed_power(rank(ts_corr(A,A,d)),2)),d_slow)))` |
| Kakushadze #73 | `if_else(rank(ts_decay_linear(ts_delta(A,d),d_slow)), ts_rank(ts_decay_linear(reverse(ratio(ts_delta(A,d_fast),A)),d),d_long), s1=1, s2=1, dx=1, dy=1, mode=0)` (cả hai operand đã rank) |
| Kakushadze #56 | `multiply(rank(ratio(ts_sum(ts_returns(A,1),d), ts_sum(ts_sum(ts_returns(A,1),1),d_slow))), rank(multiply(A,A)))` |
| Kakushadze #23 | `if_else(A, ts_mean(A,d), s1=1, s2=1, dx=d, dy=d, mode=0)` (pin `dx/dy`) |
| Finding Alphas ch.7 | `ts_decay_linear(tail(A),d)` |
| Finding Alphas ch.12 | `log(ratio(add(1,ts_quantile(A)), subtract(1,ts_quantile(A))))` (infix `1 ± ts_quantile(A)`) |

#### BINARY (30)

| Nguồn | Công thức đã dịch |
|---|---|
| Kakushadze #2 | `ts_corr(ts_delta(log(B),2), ratio(subtract(A,B),B), d)` |
| Kakushadze #3 | `reverse(ts_corr(rank(A), rank(B), d))` |
| Kakushadze #5 | `multiply(rank(subtract(A, ts_mean(B,d))), reverse(abs(rank(subtract(A,B)))))` |
| Kakushadze #6 | `reverse(ts_corr(A,B,d))` |
| Kakushadze #13 | `reverse(rank(ts_covariance(rank(A), rank(B), d)))` |
| Kakushadze #14 | `multiply(reverse(rank(ts_delta(A,d))), ts_corr(ts_returns(A,1),B,d_slow))` |
| Kakushadze #15 | `reverse(ts_sum(rank(ts_corr(rank(A), rank(B), d)), d_slow))` |
| Kakushadze #18 | `reverse(rank(add(add(ts_std_dev(abs(subtract(A,B)),d), subtract(A,B)), ts_corr(A,B,d_slow))))` |
| Kakushadze #22 | `multiply(reverse(ts_delta(ts_corr(A,B,d),d_slow)), rank(ts_std_dev(A,d_long)))` |
| Kakushadze #28 | `scale(subtract(add(ts_corr(B,A,d), ratio(add(A,B),2)), A))` |
| Kakushadze #37 | `add(rank(ts_corr(subtract(A,ts_delay(A,1)),B,d_long)), rank(subtract(A,B)))` |
| Kakushadze #40 | `multiply(reverse(rank(ts_std_dev(A,d))), ts_corr(A,B,d_long))` |
| Kakushadze #43 | `multiply(ts_rank(ratio(A,B),d_long), ts_rank(reverse(ts_delta(A,d)),d_fast))` |
| Kakushadze #44 | `reverse(ts_corr(A, rank(B), d))` |
| Kakushadze #55 | `reverse(ts_corr(rank(ratio(subtract(A,ts_mean(B,d)),subtract(ts_mean(A,d),ts_mean(B,d)))), rank(B), d_slow))` |
| Kakushadze #58 | `reverse(ts_rank(ts_decay_linear(ts_corr(A,B,d),d_slow),d_long))` |
| Kakushadze #69 | `reverse(signed_power(rank(ts_delta(A,d)), ts_rank(ts_corr(A,B,d),d_slow)))` |
| Kakushadze #74 | `if_else(rank(ts_corr(A,ts_sum(B,d),d_slow)), rank(ts_corr(rank(A),rank(B),d)), s1=1, s2=1, dx=1, dy=1, mode=0)` |
| Kakushadze #77 | `min(rank(ts_decay_linear(ratio(subtract(add(A,B),A),B),d)), rank(ts_decay_linear(ts_corr(ratio(add(A,B),2),B,d_slow),d_long)))` |
| Kakushadze #79 | `if_else(rank(ts_delta(A,d)), rank(ts_corr(ts_rank(A,d_fast),ts_rank(B,d_slow),d_long)), s1=1, s2=1, dx=1, dy=1, mode=0)` |
| Kakushadze #85 | `reverse(signed_power(rank(ts_corr(A,B,d)), rank(ts_corr(ts_rank(ratio(add(A,B),2),d_fast),ts_rank(B,d_slow),d_long))))` |
| Kakushadze #87 | `if_else(rank(ts_decay_linear(ts_delta(A,d),d_slow)), ts_rank(ts_decay_linear(abs(ts_corr(B,A,d_long)),d),d_fast), s1=1, s2=1, dx=1, dy=1, mode=0)` |
| Kakushadze #89 | `subtract(ts_rank(ts_decay_linear(ts_corr(A,B,d),d_slow),d_long), rank(ts_decay_linear(ts_delta(A,d),d_fast)))` |
| Kakushadze #97 | `subtract(rank(ts_decay_linear(ts_delta(A,d),d_long)), ts_rank(ts_decay_linear(ts_rank(ts_corr(rank(A),rank(B),d),d_slow),d_fast),d))` |
| Kakushadze #101 | `ratio(subtract(A,B), add(subtract(A,B),0.001))` |
| Finding Alphas Table 1.2 | `multiply(ratio(A, ts_delay(A,3)), rank(B))` |
| Finding Alphas ch.8 eq.6 | `ts_regression(A, B, d, lag=0, rettype=5)` |
| Finding Alphas ch.21 | `ts_regression(A, ts_mean(B,d), d_slow, lag=0, rettype=1)` |
| Finding Alphas ch.13 | `subtract(ratio(A, ts_mean(A,d)), ratio(B, ts_mean(B,d)))` |
| Finding Alphas ch.7 / Table 1.1 | `ratio(A, ts_delay(A,d))` |

#### GROUP (20)

Mọi `Group.get` ép `mode=1`; `group_mean` thêm `weight_mode=1`,
`group_backfill` thêm `window=d` dùng chung để builder không tự bọc
`ts_rank` với window riêng.

| Nguồn | Công thức đã dịch |
|---|---|
| Kakushadze #48/#100; Finding Alphas ch.3 | `group_neutralize(A, G, mode=1)` |
| Finding Alphas ch.20 | `group_zscore(A, G, mode=1)` |
| Finding Alphas ch.20 | `group_scale(A, G, mode=1)` |
| Finding Alphas ch.20 | `group_sum(A, G, mode=1)` |
| Finding Alphas ch.20 | `group_count(A, G, mode=1)` |
| Finding Alphas ch.20 | `group_backfill(A, G, mode=1, window=d)` |
| Finding Alphas ch.13 | `group_neutralize(rank(A), G, mode=1)` |
| Finding Alphas ch.21 | `group_neutralize(ts_returns(A,d), G, mode=1)` |
| Finding Alphas ch.21 | `group_std_dev(A, G, mode=1)` |
| Finding Alphas ch.21 | `group_mean(A, G, mode=1, weight_mode=1)` |
| Finding Alphas ch.21 | `group_zscore(ts_delta(A,d), G, mode=1)` |
| Finding Alphas ch.21 | `ts_delta(group_mean(A,G,mode=1,weight_mode=1), d)` |
| Finding Alphas ch.21 | `ts_delta(group_std_dev(A,G,mode=1), d)` |
| Finding Alphas ch.21 | `ts_rank(group_rank(A,G,mode=1), d)` |
| Finding Alphas ch.21 | `ratio(A, group_mean(A,G,mode=1,weight_mode=1))` |
| Finding Alphas ch.21 | `subtract(group_mean(A,G,mode=1,weight_mode=1), group_backfill(A,G,mode=1,window=d))` |
| Finding Alphas ch.21 | `group_scale(ts_returns(A,d), G, mode=1)` |
| Finding Alphas ch.21 | `group_zscore(ts_returns(A,d), G, mode=1)` |
| Finding Alphas ch.21 | `group_sum(ts_returns(A,d), G, mode=1)` |
| Finding Alphas ch.21 | `group_backfill(ts_returns(A,d), G, mode=1, window=d)` |

Lưu ý khi triển khai: `add` / `multiply` / `signed_power` chỉ là builder
`MatrixBinary` (2 operand), còn `min` / `max` là `Variadic`. Mọi công thức
dùng các tên này giữa nhiều vế phải tách thành node nhị phân từng cặp, không
gọi một hàm with nhiều đối số. Các hằng số infix (`1 - A`, `1 ± rank(A)`,
`1 ± ts_quantile(A)`, `0.001`) được dựng bằng node join/add thẳng trên hằng
số, không gọi builder giả; mọi `ratio(...,2)` dùng `ratio` chia thật với
epsilon, không dùng `divide` giữ nghĩa share cũ.

## Guardrails

- File mới `Functions/generation/recipes.py` chứa bảng recipe (46 MATRIX cũ
  phân loại U/B/G + 81 ứng viên mới) và helper dựng node; không import
  `ExpressionBuilder` để tránh vòng lặp. Không thêm operator platform mới;
  không đổi schema profile. Trong `operator_builders.py` chỉ có hai thay đổi
  đã duyệt ở bước tiền đề Phase 2: forward `d/lag/rettype/seed` ở
  `MatrixBinary.get` (kèm `d` ở `MatrixUnary.get` của Phase 1) và builder
  `ratio` mới; mọi builder cũ giữ nguyên semantics và chữ ký.
- Không đụng evaluation protocol: settings decay/truncation/
  neutralization, `operator_limit`, ngân sách Power Pool
  (`BACKFILL_OPERATORS`, `REPEATING`) giữ nguyên. Recipe tôn trọng trần
  ngân sách truyền vào như `_wrap` hiện tại.
- Không đọc `cache/`, `results/`, `Evolve/`, `.brain/`, `Diary/` hay lịch sử
  để đo diversity (Rule 14): chỉ đếm trên expression sinh offline.
- Giữ nguyên các hằng số family cũ; subfamily là nhãn mới phía trên nó.

## Verification (khi triển khai)

- Test mới `tests/test_operator_diversity.py`:
  - subfamily bao phủ đúng 41 operator của `UNARY_FAMILIES`, mỗi operator
    đúng một subfamily thuộc family cha của nó;
  - trong một expression tích luỹ, không có hai unary call trùng signature
    `(subfamily, bucket)` trừ khi pool đã cạn (fallback);
  - mọi `config["d"]` của các wrapper trong một leaf thuộc cùng một bucket
    horizon;
  - từng recipe: số profile và thứ tự operator đúng bảng trên,
    `ExpressionBuilder.replicate(profile)` tái hiện đúng expression;
  - recipe bị ngân sách chặn thì rơi về đường cũ, expression vẫn hợp lệ và
    không vượt `operator_limit`;
  - các recipe tầng G chỉ khi có `group_id` và mọi `Group.get` trong
    chúng mang `mode=1`; tầng C chỉ khi có ít nhất hai leaf MATRIX phân
    biệt; các join tầng C thuộc `SCALE_SENSITIVE` có operand qua
    `_rank_wrap`, còn join nội bộ tầng S thì không.
- Chạy: test mới + các test chạm `ExpressionBuilder`
  (`tests/test_pp_operator_budget.py`, `tests/test_entropy_streams.py`,
  `tests/test_readable_one_request.py`, `tests/test_main_logic.py`) +
  `uv run ruff check .`, `uv run pyright .`, `uv run pyrefly check .` và
  full pytest trước khi chốt.
- Offline diversity check (script tạm ngoài repo hoặc test có seed cố định):
  sinh 1.000 expression, báo cáo số signature distinct, tỉ lệ expression
  chứa trùng subfamily, entropy của phân phối tên operator — trước/sau
  Phase 1 trên cùng một tập seed. Đây là số đo offline, không phải kết quả
  đo trên nền tảng.

## Ngoài phạm vi

- Không thêm operator platform (`power` đang bị loại ở
  `expression_builder.py:114-117` giữ nguyên).
- Không đổi cách chọn field/dataset/scope, không đổi neutralization,
  decay, truncation.
- Không ghi signature/subfamily vào profile hay ledger.

## Thứ tự thực hiện

Phase 1 (1.1 → 1.3, test sau mỗi mục) → đo offline → Phase 2 theo 3 nhóm
U/B/G (test từng nhóm) → bộ kiểm tra đầy đủ. Cả 81 ứng viên mới và 46 mẫu
MATRIX cũ (tổng 127) là bắt buộc; số đo offline chỉ để báo cáo trước/sau,
không có ngưỡng cắt recipe. Stream mới đóng băng: `HORIZON_STREAM=92`,
`RECIPE_COIN_STREAM=93`, `RECIPE_PICK_STREAM=94`,
`RECIPE_BRANCH_COIN_STREAM=95` (coin 50/50 U/G tại `_leaf`),
`RECIPE_BINARY_COIN_STREAM=96` (coin 50/50 B tại `_join_round`) — không
trùng bất kỳ `*_STREAM` nào hiện có (max 91).
