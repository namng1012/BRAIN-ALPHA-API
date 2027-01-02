# WorldQuant BRAIN — SuperAlpha Research & Syntax Reference

**Research snapshot:** 2027-01-01 · **Audience:** BRAIN Consultant / Agent Code / Alpha Engine  
**Scope:** native BRAIN `SUPER` simulation, Selection DSL, Combo DSL, component data, operators, settings, research, submission, and API integration.  
**Language:** Tiếng Việt; giữ nguyên tên field, operator, enum và API key.

> **Status:** Đây là bản reference tổng hợp, không phải tài liệu chính thức WorldQuant và chưa được chạy trực tiếp trên tài khoản của bạn. Trang BRAIN Learn chính thức yêu cầu ứng dụng JavaScript/phiên đăng nhập; nội dung công khai không trả về tài liệu đầy đủ. Danh sách dưới đây đầy đủ theo các snapshot đã truy cập, không khẳng định đầy đủ mọi tính năng được cấp quyền tại ngày 2027-01-01. Không có proprietary alpha, credential hay dữ liệu cá nhân trong tài liệu.

## 0. Source contract

- **MIRROR:** tài liệu có nguồn gốc được ghi là BRAIN nhưng đọc qua bản sao công khai. Đặc tả tham khảo, chưa phải runtime contract. [S1–S8]
- **LEGACY:** thông tin cũ/không rõ ngày cập nhật; chỉ dùng như prior. [S9–S10]
- **RESEARCH:** giả thuyết, toán học, khuyến nghị thiết kế của tài liệu này; không phải quy định BRAIN. [S12–S13]
- **UNKNOWN / PROBE:** tên hoặc behavior còn thiếu chứng cứ; không tự đưa vào production grammar.
- **RUNTIME VERIFIED:** chỉ gắn nhãn này khi người dùng/agent kiểm tra thành công trên đúng tài khoản, region, delay và scope. Chưa có mục nào được chạy live trong lần research này.

Ưu tiên khi xung đột: BRAIN Learn/UI hiện tại của tài khoản > kết quả API/simulation hiện tại > tài liệu BRAIN cũ > mirror > community. Tài liệu project trước đây về Selection/Combo, Special và Reduce được sử dụng để đối chiếu ngữ nghĩa; không dùng chúng để hợp thức hóa tên chưa có trong source.

## Mục lục

1. [SuperAlpha và mô hình dữ liệu](#1-superalpha-và-mô-hình-dữ-liệu)
2. [Quyền truy cập và lifecycle](#2-quyền-truy-cập-và-lifecycle)
3. [Selection mechanics](#3-selection-mechanics)
4. [Toàn bộ Selection variables](#4-toàn-bộ-selection-variables)
5. [Selection syntax và recipes](#5-selection-syntax-và-recipes)
6. [Combo data và syntax](#6-combo-data-và-syntax)
7. [Operator registry theo scope](#7-operator-registry-theo-scope)
8. [Special và Reduce](#8-special-và-reduce)
9. [Combo recipes](#9-combo-recipes)
10. [Settings và activation](#10-settings-và-activation)
11. [Simulation, metrics, submission](#11-simulation-metrics-submission)
12. [API contract](#12-api-contract)
13. [Research framework](#13-research-framework)
14. [Alpha Engine integration](#14-alpha-engine-integration)
15. [Unknowns và validation probes](#15-unknowns-và-validation-probes)
16. [Dataset ID snapshot](#16-dataset-id-snapshot)
17. [Sources](#17-sources)

## 1. SuperAlpha và mô hình dữ liệu

SuperAlpha là ensemble ở tầng Alpha: một tập các Alpha thành phần được lựa chọn, sau đó kết hợp tín hiệu đã scale bằng trọng số theo thời gian. Không nhầm với Regular Alpha xây expression trực tiếp từ data fields, hoặc một Regular expression ghép các biểu thức khác nhau. [S1–S3]

```text
Eligible submitted Alpha pool
    -> Selection expression: scalar score / component
    -> Selection Handling + sort descending + Selection Limit
    -> operator resource constraint
    -> selected components
    -> component evaluation on SuperAlpha universe / activation
    -> Combo expression: daily score / component
    -> scaled component signals combined
    -> final portfolio settings / risk processing
    -> SuperAlpha PnL, checks, submit, OS
```

| Object | Axes | Meaning |
|---|---|---|
| Single Alpha | D × I | Mỗi ngày mỗi instrument một signal |
| Selection score | A | Mỗi component một số dùng để quyết định được chọn hay không |
| `alpha` trong Combo | A × D × I | Tensor các tín hiệu component |
| `generate_stats(alpha)` | S × D × A | Object chứa các chuỗi thống kê theo component |
| `stats.returns` | D × A | Một statistic matrix |
| `self_corr(stats.returns,K)` | D × A × A | Rolling correlation tensor |
| `reduce_max(corr)` | D × A × 1 | Giảm chiều cuối; có thể dùng làm score mỗi component |
| Combo output | D × A | Daily component weights, theo mô tả tài liệu |
| Combined signal | D × I | Tín hiệu cổ phiếu tổng hợp |

Ký hiệu A = số Alpha đã chọn, D = số ngày, I = số instrument, S = số statistic. Công thức khái niệm:

$$s_{t,i}=\sum_{j=1}^A w_{t,j}\tilde a_{j,t,i}$$

$\tilde a$ là component đã scale; $w$ do Combo sinh. Exact normalization, xử lý weight âm, all-zero, NaN, thứ tự xử lý portfolio không nên tự giả định vượt quá mô tả nguồn. Không đồng nhất PnL tổng hợp với trung bình PnL thành phần nếu thay universe, neutralization hoặc ràng buộc thực thi.

## 2. Quyền truy cập và lifecycle

**MIRROR:** trang Overview mô tả chọn Alpha đã submit và đang `ACTIVE`, cùng language/instrument type/region/delay. Universe gốc không bắt buộc trùng universe SuperAlpha. [S1–S3]

**LEGACY — Genius:** snapshot công khai cũ nêu mốc 100 Alpha submissions, và pool được mở rộng theo cấp bậc như sau. [S9–S10]

| Level | Pool được mô tả trong snapshot cũ |
|---|---|
| Gold | Alpha của chính consultant |
| Expert | Thêm pool consultant cùng university |
| Master | Thêm pool consultant cùng country |
| Grand Master | Thêm pool consultant toàn cầu |

Snapshot cũ nêu quota một SuperAlpha/ngày, quyền submit từ pool mở rộng liên quan đến số lần submit SuperAlpha từ pool riêng. Có phản hồi cộng đồng năm 2026 về tài khoản >100 Alpha vẫn không có quyền chạy `SUPER` [S11]; do đó không suy ra quyền từ số Alpha, không hardcode mốc/quota. Kiểm tra permission và Genius UI hiện tại. Các field `author_*` không tự cấp quyền đọc Alpha người khác. Tôn trọng access controls và policy tài khoản; không bypass persona/biometrics.

**Không nhầm lẫn:** số Alpha đã submit, số ACTIVE eligible, selectionLimit, số component thực sự được chọn và quota submission là năm đại lượng khác nhau. Chưa xác minh việc SuperAlpha khác có thể trở thành component, hoặc pool switching key hiện hành.

### Tạo trên UI

1. Vào Simulate → `+` → `New SuperAlpha Simulation` nếu được cấp quyền.
2. Chọn scope, Selection Handling, Selection Limit, pool (nếu có).
3. Nhập Selection; `Run Selection`; kiểm tra `View All` (bảng preview chỉ hiển thị nhóm đầu).
4. Nhập Combo; bắt đầu từ `1`.
5. Chọn universe, neutralization, decay, truncation, activation và settings còn lại.
6. Simulate; kiểm tra selected components thực tế, warning, PnL với equal-weight benchmark.
7. Kiểm tra IS/TEST, OS activation, investability và submission checks.
8. Điền riêng Selection description và Combo description; submit khi đủ điều kiện. [S1, S4]

## 3. Selection mechanics

Selection DSL là query/scoring language trên metadata của Alpha. Kết quả là **membership nhị phân**: chọn hoặc không chọn; điểm Selection không được mặc định là Combo weight.

### 3.1 Handling

| Giá trị expression | Positive | Non-Zero | Non-NaN |
|---:|:---:|:---:|:---:|
| 3 | chọn | chọn | chọn |
| 0 | loại | loại | chọn |
| -3 | loại | chọn | chọn |
| NaN | loại | loại | loại |
| ±Infinity | không dùng; probe cụ thể | không dùng; probe cụ thể | được tài liệu nêu là giữ |

Bảng diễn tả **eligible trước top-N**, không bảo đảm được chọn cuối cùng. Kết quả sort giảm dần, không phải absolute score. `True` = 1, `False` = 0. Với Non-NaN phải chủ động output `nan` khi fail gate. [S2]

### 3.2 Limit và resource

- Snapshot Selection ghi `selectionLimit` tối thiểu 10; đây là lower bound cho setting, không chứng minh min số component cần submit. Max limit chưa xác minh.
- Snapshot ghi cap 8,000 operators cho tổng hợp các component; nếu vượt, simulator có thể bỏ bớt component và trả warning thay vì lỗi. Exact accounting và cap hiện tại cần kiểm tra.
- Ít Alpha đủ điều kiện hơn limit → pool thực tế có thể nhỏ hơn limit. Tie-break, pool empty và min actual selected chưa xác minh.
- Nếu muốn lặp lại được, lưu ID, score, order, operator count và pool snapshot, không chỉ expression. Cùng Selection có thể chọn tập khác khi có Alpha mới, metadata/permission thay đổi hoặc IS rolling.

## 4. Toàn bộ Selection variables

### 4.1 Alpha properties — 24 identifiers

Các tên sau lấy từ bảng Selection [S2]. Dữ liệu có thể thiếu đối với một số Alpha. Đừng tự gán 0 cho missing. Cột ví dụ do tài liệu này viết lại để minh họa.

| Identifier | Kiểu | Ý nghĩa | Ví dụ |
|---|---|---|---|
| `category` | string | Category do người dùng gán | `category == "FUNDAMENTAL"` |
| `color` | string | Màu gắn nhãn | `color == "BLUE"` |
| `datasets` | collection string | ID dataset Alpha sử dụng | `in(datasets,"model26")` |
| `decay` | number | Decay component gốc | `decay <= 5` |
| `favorite` | bool/0/1 | Cờ favorite | `favorite == 1` |
| `long_count` | number | Trung bình IS số mã long | `long_count > 300` |
| `short_count` | number | Trung bình IS số mã short | `short_count > 300` |
| `name` | string | Tên tự đặt, match chính xác | `name == "pool_A"` |
| `neutralization` | string | Setting neutralization gốc | `neutralization == "INDUSTRY"` |
| `operator_count` | number | Số operator component | `operator_count <= 12` |
| `tags` | collection string | Tags tự đặt | `in(tags,"family_value")` |
| `truncation` | number | Truncation gốc | `truncation <= 0.05` |
| `turnover` | number | Turnover IS, fraction | `turnover < 0.25` |
| `universe` | string | Universe component gốc | `universe == "TOP3000"` |
| `datafields` | collection string | ID fields đã sử dụng | `in(datafields,"returns")` |
| `dataset_count` | number | Số dataset khác nhau | `dataset_count == 1` |
| `self_correlation` | number | Self-correlation metadata | `self_correlation < 0.65` |
| `prod_correlation` | number | Production-correlation metadata | `prod_correlation < 0.6` |
| `os_start_date` | date string | Ngày bắt đầu OS component | `os_start_date <= "2023-12-31"` |
| `datacategories` | collection string | Data categories được sử dụng | `in(datacategories,"analyst")` |
| `datacategory_count` | number | Số category khác nhau | `datacategory_count >= 2` |
| `datafield_count` | number | Số data field khác nhau | `datafield_count <= 3` |
| `classifications` | collection string | Phân loại BRAIN | `in(classifications,"POWER_POOL")` |
| `competitions` | collection string | Competition liên quan | `in(competitions,"HCAC2025")` |

**Special:** `universe_size(universe)` là operator, không phải field. Bảng nguồn ghi `dataset` (số ít), nhưng các ví dụ chạy trong tài liệu dùng `datasets` (số nhiều); ưu tiên plural, không thêm alias `dataset` cho tới khi probe. `long_count`/`short_count` là metadata trung bình IS, không phải current daily count. Correlation metadata không phải correlation giữa các Alpha vừa chọn.

### 4.2 Author properties — 19 identifiers

Nguồn [S2] có thêm nhóm `author_*`; theo ngữ nghĩa đây là aggregate ở tầng tác giả, không phải individual Alpha performance. Phạm vi pool, timestamp snapshot, missingness, cách xác định conditional start date và quyền dùng cần xác minh. Với own-only pool, các Alpha có thể chia sẻ cùng author attributes; chúng không hữu ích để rank từng Alpha nếu cùng giá trị.

| Identifier | Quantity | Ví dụ |
|---|---|---|
| `author_yield_rate` | submissions/simulations × 10000 | `author_yield_rate > 100` |
| `author_quarter_yield_rate` | yield rate cho 90 ngày được mô tả | `author_quarter_yield_rate > 100` |
| `author_tenure` | số ngày từ conditional start date đến submission | `author_tenure > 365` |
| `author_activity` | tỷ lệ ngày có submit trên số ngày tenure | `author_activity > 0.5` |
| `author_distinct_count_regions` | số region distinct | `author_distinct_count_regions >= 2` |
| `author_distinct_count_datasetcategory` | số category distinct | `author_distinct_count_datasetcategory >= 3` |
| `author_distinct_count_dataset` | số dataset distinct | `author_distinct_count_dataset >= 3` |
| `author_distinct_count_datafield` | số datafield distinct | `author_distinct_count_datafield > 100` |
| `author_distinct_count_operator` | số operator distinct | `author_distinct_count_operator > 10` |
| `author_distinct_quarter_count_datasetcategory` | category distinct trong 90 ngày | `author_distinct_quarter_count_datasetcategory >= 2` |
| `author_distinct_quarter_count_dataset` | dataset distinct trong 90 ngày | `author_distinct_quarter_count_dataset > 5` |
| `author_distinct_quarter_count_datafield` | field distinct trong 90 ngày | `author_distinct_quarter_count_datafield > 20` |
| `author_distinct_quarter_count_operator` | distinct operator 90 ngày; nguồn mô tả TS operator | `author_distinct_quarter_count_operator > 5` |
| `author_prod_correlation` | mean production correlation | `author_prod_correlation < 0.6` |
| `author_self_correlation` | mean self correlation | `author_self_correlation < 0.7` |
| `author_sharpe` | mean Sharpe của author | `author_sharpe > 2` |
| `author_turnover` | mean turnover của author | `author_turnover < 0.3` |
| `author_fitness` | mean fitness của author | `author_fitness > 1` |
| `author_returns_to_drawdown` | mean tỷ lệ returns/drawdown | `author_returns_to_drawdown > 1` |

Nguồn viết nhầm whitespace trong một vài keyword quarter; bảng này dùng đúng spelling từ cột example, vẫn cần probe. Không dùng author metrics như causal signal nếu chưa biết point-in-time/as-of semantics. Ví dụ threshold chỉ minh họa DSL, không phải rules.

### 4.3 Categorical values

**`category`** (user-selected, khác `datacategories`):

```text
NONE PRICE_REVERSION PRICE_MOMENTUM VOLUME FUNDAMENTAL ANALYST
PRICE_VOLUME RELATION SENTIMENT
```

**`color`:** `NONE RED YELLOW GREEN BLUE PURPLE`.

**`datacategories`:** snapshot liệt kê 17 IDs:

```text
analyst broker earnings fundamental imbalance insiders institutions macro
model news option other pv risk sentiment shortinterest socialmedia
```

**`classifications`:** `POWER_POOL`, `ATOM` là hai giá trị được xác nhận trong bảng nguồn. Không tự chế `REGULAR`, `THEME`, `PYRAMID`, `SUPER` như classification. **`competitions`:** ví dụ lịch sử `HCAC2025`, `ACE2023`; không phải allowlist đầy đủ. **`universe`:** bảng nguồn ví dụ `TOP200`, `TOP500`, `TOP1000`, `TOP2000`, `TOP3000`; universe khác theo region và entitlement. **`neutralization`:** bảng nguồn có `NONE`, `MARKET`, `SECTOR`, `INDUSTRY`, `SUBINDUSTRY`; tài liệu GLB còn dùng `COUNTRY`. Các risk settings khác chỉ thêm khi UI/API xác nhận. **`datasets`, `datafields`, `tags`, `name`:** open vocabulary phụ thuộc pool; dataset IDs snapshot ở mục 16. [S2, S6]

### 4.4 Những tên không được suy ra

Bảng Selection không liệt kê standalone `sharpe`, `fitness`, `returns`, `pnl`, `drawdown`, `margin`, `alpha_id`, `region`, `delay`, `status`, `author_id`, `type`, `os_sharpe`, `is_sharpe`. Không có cơ sở cho phép chúng làm Selection identifier chỉ vì API có field tương tự. Ví dụ `in(datafields,"returns")` hợp lệ theo nguồn, nhưng `returns > 0` không được xác nhận. `author_sharpe` là một identifier khác `sharpe`. Tương tự `stats.returns` là Combo statistic, không phải giá cổ phiếu hay Selection metadata.

Nếu cần exact component IDs, kiểm tra name/tag có unique không; direct `id` selection chưa xác nhận. Không mặc định có `in(datafields,[...])` hoặc wildcard/regex.

## 5. Selection syntax và recipes

### 5.1 Cú pháp

```c
// Đây là cú pháp minh họa; comment support phải probe trước khi sinh tự động.
score = min(long_count, short_count);
if_else(turnover < 0.25, score, nan)
```

Tài liệu minh họa assignment `x = ...;` và final expression; string literal có dấu nháy, số decimal, `nan`, `==`, `>`, `<`, `>=`, `<=`, `&&`, `||`, các hàm logic và arithmetic. Cú pháp `!=`, `!`, ternary, comment, escaped string, precedence đầy đủ nên đối chiếu Fast Expression parser; `not(equal(...))` hoặc `if_else` là lựa chọn rõ ràng khi chưa chắc. Đừng giả định Python `and`, `or`, list comprehension hoặc SQL. `rank()` và `ts_*` không nằm trong Selection appendix.

```text
Selection := scalar expression | assignments + scalar expression
Membership := in(collection, "exact_identifier")
Gate := numeric Boolean or if_else(Boolean, score, nan)
Score := metadata scalar / arithmetic / logical transformation
```

Grammar ở trên chỉ là abstraction thiết kế parser, không phải EBNF chính thức. Không giả định short-circuit Boolean hoặc lazy `if_else` để né lỗi chia 0.

**Arithmetic aliases (Fast Expression):** `x+y`, `x-y`, `x*y`, `x/y`, `-x` tương ứng phép số học; `x^y`, `!=`, `!`, `?:` có trong general teaching material [S17] nhưng cần xác nhận riêng Selection scope. Không coi operator tương đương Python precedence.

### 5.2 Recipes

| ID | Expression | Handling | Mục đích |
|---|---|---|---|
| S00 | `1` | Positive | Baseline, tie-break phải quan sát |
| S01 | `turnover < 0.20` | Positive | Gate turnover |
| S02 | `-turnover` | Non-Zero | Ưu tiên turnover thấp khác 0 |
| S03 | `if_else(turnover > 0, -turnover, nan)` | Non-NaN | Explicit missing gate |
| S04 | `min(long_count,short_count)` | Positive | Breadth của phía yếu |
| S05 | `in(tags,"family_value")` | Positive | Chọn theo family tag |
| S06 | `in(datafields,"returns")` | Positive | Chọn Alpha có field cụ thể |
| S07 | `in(datasets,"analyst6")` | Positive | Chọn Alpha theo dataset ID |
| S08 | `in(datacategories,"analyst") && not(in(datacategories,"pv"))` | Positive | Analyst không có PV |
| S09 | `in(classifications,"POWER_POOL")` | Positive | Chọn classification |
| S10 | `dataset_count == 1` | Positive | Single dataset metadata |
| S11 | `os_start_date <= "2023-12-31"` | Positive | Cohort OS cũ; ngày minh họa |
| S12 | `self_correlation < 0.6 && prod_correlation < 0.6` | Positive | Lọc correlation metadata |
| S13 | `universe_size(universe) >= 2000` | Positive | Universe size gốc; special universe phải probe |
| S14 | `or(name == "A", name == "B")` | Positive | Match tên chính xác; không suy ra unique |
| S15 | `operator_count <= 10` | Positive | Budget đơn giản |

Các công thức trên là minh họa chưa chạy. Boolean filter tạo nhiều điểm bằng nhau; không có quota mỗi family. Các threshold không phải submission rules. `in(datasets,"analyst6")` chỉ select nếu pool thực có metadata này.

**Breadth + turnover** — so với gate đơn thuần, ưu tiên đủ cả long và short:

```c
breadth = min(long_count, short_count) / universe_size(universe);
if_else(turnover < 0.25, breadth, nan)
```

Handling Non-NaN; probe denominator và missing. Nếu special universe không được map thành số hợp lệ, phải dùng gate riêng hoặc bỏ normalization, không bịa size.

**Pool đa dạng** — OR tạo tập hợp candidate rộng hơn, không bảo đảm balanced quotas:

```c
eligible = in(tags,"family_value") || in(tags,"family_revision");
if_else(eligible, min(long_count,short_count), nan)
```

**Selection dựa trên nhiều author** — chỉ khi entitlement và point-in-time semantics đủ rõ:

```c
if_else(author_tenure > 365 && author_activity > 0.5, author_fitness, nan)
```

Không sử dụng author fields để suy đoán danh tính hoặc access ngoài quyền. Không optimize author metrics chỉ vì tăng IS Sharpe.

## 6. Combo data và syntax

### 6.1 Input object

`alpha` là input đặc biệt được BRAIN đưa vào Combo; không phải data field cổ phiếu và không phải tự gán một Regular Alpha expression vào nó. `generate_stats(alpha)` trả object chứa matrices; sử dụng member access `s.returns`. [S3]

```c
s = generate_stats(alpha);
ts_ir(s.returns, 250)
```

### 6.2 Full statistic inventory — 14 members

| Member | Shape | Quantity | Research use |
|---|---|---|---|
| `s.drawdown` | D×A | Drawdown lũy kế từ peak | Stress/risk, kiểm tra sign và scale |
| `s.hold_pnl` | D×A | PnL từ phần vị thế giữ lại | Holding-driven edge |
| `s.hold_shares` | D×A | Lượng shares không giao dịch | Activity composition |
| `s.hold_value` | D×A | Giá trị phần shares giữ lại | Holding exposure |
| `s.long_count` | D×A | Số instrument weight dương | Daily long breadth |
| `s.long_value` | D×A | Tổng positive weights/value | Long exposure |
| `s.pnl` | D×A | PnL ròng theo ngày | Return stream/risk |
| `s.returns` | D×A | PnL tương đối book size theo mô tả Combo | Daily component return |
| `s.short_count` | D×A | Số instrument weight âm | Daily short breadth |
| `s.short_value` | D×A | Tổng magnitude phía short | Short exposure |
| `s.trade_pnl` | D×A | PnL từ shares được giao dịch | Trading-driven edge |
| `s.trade_shares` | D×A | Lượng shares giao dịch | Activity |
| `s.trade_value` | D×A | Giá trị shares giao dịch | Trading intensity |
| `s.turnover` | D×A | Giá trị giao dịch tương đối book size | Trading cost proxy |

Nguồn Combo mô tả 14 thống kê này nhưng không cung cấp đủ exact units cho mọi member. Không suy ra `s.returns` annualized hay cùng denominator với UI `Returns`; không lấy shares là số instrument; không khẳng định PnL ròng sau mọi loại chi phí. `s.sharpe`, `s.fitness`, `s.margin`, `s.os_sharpe`, `s.correlation` không có trong bảng. Có thể tính estimator bằng các statistic hợp lệ, nhưng không gọi nó là metric chính thức BRAIN nếu formula và convention chưa được xác thực.

### 6.3 Tensor contract

```text
A,D,I -> generate_stats -> stats.member[D,A]
stats.member[D,A] -> ts_* -> weights[D,A] (thông thường)
stats.member[D,A] -> self_corr -> [D,A,A]
[D,A,A] -> reduce_* -> [D,A,1] -> weight per component (documented example)
[D,A] -> reduce_* -> [D,1] -> pool-wide statistic (broadcast cần probe)
```

Selection không dùng `alpha`, `generate_stats`, `stats.*`, `self_corr`, `reduce_*`, `ts_*`. Combo không mặc định truy cập `author_*`, `tags`, `datafields`, `os_start_date` hoặc các field Selection. Một operator được phép trong Combo không đảm bảo mọi input shape đều hợp lệ. Cross-sectional operations trên `[D,A]` dự kiến chạy theo Alpha axis; cần kiểm tra bằng probe nếu implementation cần bảo đảm. Combo score âm/NaN có semantics chưa xác minh, nên baseline dùng weight dương, finite.

## 7. Operator registry theo scope

**Nguồn allowlist:** Appendix SuperAlpha Operators [S5], được đối chiếu snapshot 30/07/2026 [S7]. Đây là full inventory tên theo snapshot appendix; không phải whitelist cuối cùng của tài khoản. Bảng ở dưới phân loại lại theo chức năng. Dấu `?` chỉ operator có tên trong nguồn nhưng chưa đủ signature chính xác; không auto-generate. Các chữ ký phổ biến ở đây là *dạng gọi tối thiểu/tham khảo*; optional/default/overloads và scope entitlement phải lấy từ operator catalog hiện hành [S8].

Các chữ ký bổ sung có nhãn [S16/S17; PROBE] lấy từ teaching notes/community snapshot cũ, chỉ dùng để đối chiếu operator UI, không tự coi là runtime-verified.

### 7.1 Operators dùng chung Selection + Combo

| Operator | Dạng gọi | Vai trò / caution |
|---|---|---|
| `abs` | `abs(x)` | Magnitude tuyệt đối |
| `add` | `add(x,y,...,filter=false)` | Cộng; optional filter thay đổi missingness |
| `and` | `and(x,y)` | Logic AND |
| `arc_cos` | `arc_cos(x)` | Arccos; domain [-1,1] |
| `arc_sin` | `arc_sin(x)` | Arcsin; domain [-1,1] |
| `arc_tan` | `arc_tan(x)` | Arctan |
| `ceiling` | `ceiling(x)` | Làm tròn lên |
| `clamp` | `?` | Giới hạn khoảng; parameter contract cần kiểm tra |
| `divide` | `divide(x,y)` | Tỷ lệ; xử lý mẫu số 0 |
| `equal` | `equal(x,y)` | So sánh bằng |
| `exp` | `exp(x)` | Hàm mũ |
| `floor` | `floor(x)` | Làm tròn xuống |
| `frac` | `frac(x)` | Phần phân số; negative convention cần kiểm tra |
| `greater` | `greater(x,y)` | So sánh lớn hơn |
| `if_else` | `if_else(condition,x,y)` | Chọn nhánh |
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
| `nan_mask` | `?` | Mask liên quan NaN; exact semantics cần kiểm tra |
| `nan_out` | `?` | Chuyển giá trị theo điều kiện thành NaN; chưa khóa signature |
| `negate` | `negate(x)` | Đổi dấu theo tên; alias cần kiểm tra |
| `not` | `not(x)` | Logic NOT |
| `or` | `or(x,y)` | Logic OR |
| `power` | `power(x,y)` | Lũy thừa; domain và sign |
| `purify` | `purify(x)` | Loại giá trị không hợp lệ; chi tiết cần kiểm tra |
| `reverse` | `reverse(x)` | Đổi dấu |
| `round` | `round(x)` | Làm tròn; convention cần kiểm tra |
| `s_log_1p` | `s_log_1p(x)` | Signed logarithmic transform; nguồn cũ mô tả sign(x)·log(1+abs(x)) [S17; PROBE] |
| `sigmoid` | `sigmoid(x)` | Sigmoid; parameter convention cần kiểm tra |
| `sign` | `sign(x)` | Dấu |
| `signed_power` | `signed_power(x,y)` | Lũy thừa giữ dấu |
| `sqrt` | `sqrt(x)` | Căn bậc hai |
| `subtract` | `subtract(x,y,...,filter=false)` | Trừ; filter thay đổi missingness |
| `tanh` | `tanh(x)` | Hyperbolic tangent |
| `to_nan` | `?` | Thay giá trị bằng NaN hoặc ngược lại; cần signature hiện hành |

### 7.2 Selection-only

| Operator | Dạng gọi | Trạng thái |
|---|---|---|
| `universe_size` | `universe_size(universe)` | Appendix xác nhận |
| `in` | `in(collection,"item")` | Ví dụ Selection và general operator catalog xác nhận; appendix bỏ sót |

### 7.3 Combo-only (trong phạm vi SuperAlpha)

| Operator | Dạng gọi | Vai trò / caution |
|---|---|---|
| `bucket` | `bucket(x,range="0,1,0.1")` | Tạo group từ các khoảng; hoặc buckets |
| `combo_weight` | `?` | Được appendix liệt kê; chưa tìm được signature/behavior |
| `convert` | `?` | Conversion; chưa rõ contract |
| `count` | `?` | Count; axis/điều kiện chưa rõ |
| `days_from_last_change` | `days_from_last_change(x)` | Tuổi của thay đổi gần nhất |
| `densify` | `densify(g)` | Nén group labels |
| `filter` | `?` | Filter; chưa rõ input/output |
| `generate_stats` | `generate_stats(alpha)` | Sinh statistic object |
| `group_backfill` | `group_backfill(x,g,d,std=4)` | Backfill từ observations của group |
| `group_count` | `group_count(x,g)` | Count theo group; NaN/axis cần probe [S16/S17; PROBE] |
| `group_extra` | `group_extra(x,weight,g)` | Điền missing theo group; kiểm tra behavior |
| `group_max` | `group_max(x,g)` | Maximum theo group |
| `group_mean` | `group_mean(x,weight,g)` | Group mean có weight; exact formula kiểm tra |
| `group_median` | `group_median(x,g)` | Median theo group |
| `group_min` | `group_min(x,g)` | Minimum theo group |
| `group_neutralize` | `group_neutralize(x,g)` | Trừ group mean |
| `group_normalize` | `group_normalize(x,g)` | Group normalization; optional parameters chưa khóa [S16/S17; PROBE] |
| `group_percentage` | `group_percentage(x,g,percentage=0.5)` | Group percentile; exact interpolation cần probe [S16/S17; PROBE] |
| `group_rank` | `group_rank(x,g)` | Rank trong group |
| `group_scale` | `group_scale(x,g)` | Scale trong group |
| `group_std_dev` | `group_std_dev(x,g)` | Group standard deviation |
| `group_sum` | `group_sum(x,g)` | Tổng group |
| `group_vector_neut` | `group_vector_neut(x,y,g)` | Group residualization; axis cần probe [S16/S17; PROBE] |
| `group_vector_proj` | `group_vector_proj(x,y,g)` | Group projection-related; exact convention cần probe [S16/S17; PROBE] |
| `group_zscore` | `group_zscore(x,g)` | Group z-score |
| `hump` | `hump(x,hump=0.01)` | Hạn chế thay đổi output |
| `hump_decay` | `hump_decay(x,p=0)` | Bỏ thay đổi nhỏ; ngưỡng/behavior cần probe [S16/S17; PROBE] |
| `inst_pnl` | `inst_pnl(x)` | Instrument PnL; Combo input contract cần probe |
| `inst_tvr` | `inst_tvr(x,d)` | Instrument turnover theo window; Combo input cần probe [S16/S17; PROBE] |
| `jump_decay` | `jump_decay(x,d,sensitivity=0.5,force=0.1)` | Xử lý jump theo window; behavior cần probe [S16/S17; PROBE] |
| `keep` | `?` | Giữ state theo điều kiện; chưa khóa signature |
| `kth_element` | `kth_element(x,d,k)` | Quan sát hợp lệ thứ k nhìn ngược |
| `last_diff_value` | `last_diff_value(x,d)` | Giá trị trước đó khác hiện tại |
| `left_tail` | `?` | Tail transform; parameter cần kiểm tra |
| `log_diff` | `log_diff(x)` | Chênh lệch log giữa hai kỳ liền kề [S16/S17; PROBE] |
| `normalize` | `normalize(x,useStd=false,limit=0.0)` | Center, tùy chọn standardized |
| `one_side` | `?` | One-sided transform; chưa rõ signature |
| `pasteurize` | `pasteurize(x)` | Universe/invalid-input masking; axis trong Combo cần kiểm tra |
| `position_safeguard` | `?` | Position constraint; chưa rõ contract |
| `quantile` | `quantile(x,driver="gaussian",sigma=1.0)` | Map rank sang distribution |
| `rank` | `rank(x,rate=2)` | Cross-sectional ordering |
| `rank_by_side` | `?` | Rank riêng theo sign; signature cần kiểm tra |
| `rank_gmean_amean_diff` | `rank_gmean_amean_diff(x,y,...)` | Chênh geometric/arithmetic mean của rank; sign convention cần probe [S16/S17; PROBE] |
| `regression_neut` | `regression_neut(y,x)` | Regression residual; exact conventions cần kiểm tra |
| `regression_proj` | `regression_proj(y,x)` | Regression projection; exact conventions cần kiểm tra |
| `replace` | `?` | Thay thế values; signature chưa khóa |
| `right_tail` | `?` | Tail transform; parameter cần kiểm tra |
| `round_down` | `?` | Round down; precision/step chưa xác nhận |
| `scale` | `scale(x,scale=1,longscale=1,shortscale=1)` | Chuẩn hóa magnitude; axis trong Combo cần kiểm tra |
| `scale_down` | `scale_down(x,constant=0)` | Min-max rescale; offset cần probe [S16/S17; PROBE] |
| `self_corr` | `self_corr(x,K)` | Rolling pairwise correlation |
| `tail` | `tail(x,lower=L,upper=U,newval=0)` | Thay vùng giữa; boundary semantics cần kiểm tra |
| `trade_when` | `trade_when(event,x,exit)` | Stateful update/exit; weight behavior cần probe |
| `truncate` | `truncate(x,maxPercent=0.01)` | Giới hạn magnitude; exact convention cần probe [S16/S17; PROBE] |
| `ts_arg_max` | `ts_arg_max(x,d)` | Recency maximum |
| `ts_arg_min` | `ts_arg_min(x,d)` | Recency minimum |
| `ts_av_diff` | `ts_av_diff(x,d)` | Deviation khỏi rolling mean |
| `ts_backfill` | `ts_backfill(x,lookback=d,k=1)` | Last-known valid state; missingness assumption |
| `ts_co_kurtosis` | `ts_co_kurtosis(y,x,d)` | Rolling co-kurtosis [S16/S17; PROBE] |
| `ts_co_skewness` | `ts_co_skewness(y,x,d)` | Rolling co-skewness [S16/S17; PROBE] |
| `ts_corr` | `ts_corr(x,y,d)` | Rolling correlation |
| `ts_count_nans` | `ts_count_nans(x,d)` | Đếm NaN trong window |
| `ts_covariance` | `ts_covariance(y,x,d)` | Rolling covariance |
| `ts_decay_exp_window` | `ts_decay_exp_window(x,d,factor=f)` | Exponential weighting; default factor chưa xác nhận [S16/S17; PROBE] |
| `ts_decay_linear` | `ts_decay_linear(x,d,dense=false)` | Linear weighting; NaN behavior theo dense |
| `ts_delay` | `ts_delay(x,d)` | Lag d kỳ |
| `ts_delta` | `ts_delta(x,d)` | Thay đổi d kỳ |
| `ts_entropy` | `ts_entropy(x,d)` | Rolling entropy; histogram convention cần probe [S16/S17; PROBE] |
| `ts_ir` | `ts_ir(x,d)` | Mean/std theo window; không phải annualized Sharpe mặc định |
| `ts_kurtosis` | `ts_kurtosis(x,d)` | Rolling kurtosis; estimator cần kiểm tra |
| `ts_max` | `ts_max(x,d)` | Rolling max |
| `ts_max_diff` | `ts_max_diff(x,d)` | Deviation liên quan rolling max; sign convention kiểm tra |
| `ts_mean` | `ts_mean(x,d)` | Rolling mean |
| `ts_median` | `ts_median(x,d)` | Rolling median |
| `ts_min` | `ts_min(x,d)` | Rolling min |
| `ts_min_diff` | `ts_min_diff(x,d)` | Deviation liên quan rolling min; sign convention kiểm tra |
| `ts_min_max_cps` | `ts_min_max_cps(x,d,f=2)` | ts_min(x,d)+ts_max(x,d)−f·x [S16/S17; PROBE] |
| `ts_min_max_diff` | `ts_min_max_diff(x,d,f=0.5)` | x−f·(ts_min(x,d)+ts_max(x,d)) [S16/S17; PROBE] |
| `ts_moment` | `ts_moment(x,d,k=0)` | Rolling central moment; k convention cần probe [S16/S17; PROBE] |
| `ts_partial_corr` | `ts_partial_corr(x,y,z,d)` | Rolling partial correlation [S16/S17; PROBE] |
| `ts_percentage` | `?` | Rolling percentile; signature chưa khóa |
| `ts_poly_regression` | `ts_poly_regression(y,x,d,k=1)` | Polynomial regression; output convention cần probe [S16/S17; PROBE] |
| `ts_product` | `ts_product(x,d)` | Rolling product |
| `ts_quantile` | `ts_quantile(x,d,driver="gaussian")` | Rolling rank-to-quantile transform |
| `ts_rank` | `ts_rank(x,d,constant=0)` | Rank so với lịch sử của chính component |
| `ts_rank_gmean_amean_diff` | `?` | Rolling rank/mean transform; formula chưa khóa |
| `ts_regression` | `ts_regression(y,x,d,lag=0,rettype=0)` | Rolling regression; rettype cần xác nhận |
| `ts_returns` | `ts_returns(x,d,mode=1)` | Relative change; denominator và mode cần probe [S16/S17; PROBE] |
| `ts_scale` | `ts_scale(x,d,constant=0)` | Rolling min-max scale |
| `ts_skewness` | `ts_skewness(x,d)` | Rolling skewness |
| `ts_std_dev` | `ts_std_dev(x,d)` | Rolling standard deviation |
| `ts_step` | `ts_step(1)` | Time counter; input convention cần kiểm tra |
| `ts_sum` | `ts_sum(x,d)` | Rolling sum |
| `ts_theilsen` | `ts_theilsen(x,y,d)` | Theil–Sen slope estimator [S16/S17; PROBE] |
| `ts_triple_corr` | `ts_triple_corr(x,y,z,d)` | Rolling triple correlation; formula chưa khóa [S16/S17; PROBE] |
| `ts_vector_neut` | `?` | Temporal residualization; signature chưa khóa |
| `ts_vector_proj` | `?` | Temporal projection; signature chưa khóa |
| `ts_weighted_decay` | `ts_weighted_decay(x,k=0.5)` | Kết hợp current và previous value [S16/S17; PROBE] |
| `ts_zscore` | `ts_zscore(x,d)` | Rolling standardized deviation |
| `unit` | `?` | Unit transform; semantics chưa xác nhận |
| `vector_neut` | `vector_neut(x,y)` | Orthogonalization; axis cần kiểm tra |
| `vector_proj` | `vector_proj(x,y)` | Projection-related; nguồn cũ mâu thuẫn, không suy đoán |
| `winsorize` | `winsorize(x,std=4)` | Kiểm soát extremes |
| `zscore` | `zscore(x)` | Cross-sectional standardized value |

### 7.4 Reduce operators (Combo-only)

`reduce_avg`, `reduce_choose`, `reduce_count`, `reduce_ir`, `reduce_kurtosis`, `reduce_max`, `reduce_min`, `reduce_norm`, `reduce_percentage`, `reduce_powersum`, `reduce_range`, `reduce_skewness`, `reduce_stddev`, `reduce_sum`. Xem chữ ký và giải thích tại mục 8.

**Kiểm kê:** appendix có 42 tên dùng chung, 1 Selection-only và 118 Combo-only (161 tên duy nhất sau khi tách 14 reducers). Ngoài appendix có `in` và `combo_a` được nguồn khác xác nhận. Các operator chỉ xuất hiện ở general catalog, ví dụ `group_cartesian_product`, không tự hợp nhất vào whitelist production.

### 7.5 Supplemental / conflict candidates

| Identifier | Evidence | Decision |
|---|---|---|
| `in` | Selection examples + general catalog [S2,S8] | Cho phép sau scope check |
| `combo_a` | GLB guide + catalog [S6,S8] | Probe; xem mục 8 |
| `group_cartesian_product` | General catalog ghi Combo/Regular [S8], không có trong appendix | Probe; cần group inputs hợp lệ |
| `combo_weight` | Appendix có, không rõ signature | Block auto-generation |
| `vec_*` | Không nằm trong appendix snapshot | Không thêm vô điều kiện |

## 8. Special và Reduce

### 8.1 `in` và `universe_size` (Selection)

```c
in(datasets, "model26")
in(tags, "my_family")
in(datacategories, "analyst")
universe_size(universe)
```

Membership trên metadata collection; không phải substring search được xác nhận. `TOP3000` → 3000 theo quy ước tài liệu; không suy ra `MINVOL1M` → 1,000,000 instruments. Cần kiểm tra universe đặc biệt.

### 8.2 `generate_stats(alpha)` (Combo)

Xem mục 6. Phân biệt với `inst_pnl`/`inst_tvr` (instrument-level operators trong catalog). `generate_stats` mới là source chính xác của 14 daily statistics đã được tài liệu hóa.

### 8.3 `self_corr(input, lookback)` (Combo)

```c
s = generate_stats(alpha);
c = self_corr(s.returns, 250);
```

Tại mỗi ngày tạo pairwise correlation của các chuỗi trong window. Diagonal thường là 1 nếu có variance và dữ liệu hợp lệ. NaN có thể xuất hiện với constant return, sparse OS hoặc window quá ngắn. Exact rolling window endpoint, minimum samples và handling missing chưa khóa. **Không nhầm** `self_corr` nội bộ của Combo với Selection metadata `self_correlation` hoặc submission SelfCorr.

### 8.4 Full Reduce reference (14)

Với input `x` có shape `D×A` hoặc `D×A×A`, Reduce collapse chiều cuối. Thông số và defaults dưới đây dựa trên appendix [S5,S7]; không khẳng định index base của `nth` hay tỷ lệ threshold `reduce_stddev` khi nguồn không ghi rõ.

| Operator | Dạng gọi | Quantity / parameters |
|---|---|---|
| `reduce_avg` | `reduce_avg(x,threshold=0)` | Mean các observation không NaN; threshold là số lượng tối thiểu valid |
| `reduce_choose` | `reduce_choose(x,nth=k,ignoreNan=true)` | Lấy phần tử vị trí k; không phải percentile; k bắt buộc |
| `reduce_count` | `reduce_count(x,threshold=q)` | Đếm phần tử > q; không đơn thuần đếm non-NaN |
| `reduce_ir` | `reduce_ir(x)` | IR theo chiều cuối; exact zero-variance behavior unknown |
| `reduce_kurtosis` | `reduce_kurtosis(x)` | Kurtosis; estimator convention unknown |
| `reduce_max` | `reduce_max(x)` | Maximum |
| `reduce_min` | `reduce_min(x)` | Minimum |
| `reduce_norm` | `reduce_norm(x)` | Absolute sum theo mô tả nguồn; kiểm tra NaN |
| `reduce_percentage` | `reduce_percentage(x,percentage=0.5)` | Percentile 0–1, median mặc định |
| `reduce_powersum` | `reduce_powersum(x,constant=2,precise=false)` | Tổng lũy thừa; `precise` liên quan calculation với power >4 |
| `reduce_range` | `reduce_range(x)` | Max−min, NaN nếu không có valid element |
| `reduce_skewness` | `reduce_skewness(x)` | Skewness |
| `reduce_stddev` | `reduce_stddev(x,threshold=0)` | Standard deviation; threshold là % valid theo nguồn, scale chưa khóa |
| `reduce_sum` | `reduce_sum(x)` | Sum |

Threshold 0 ở `reduce_avg/stddev` nghĩa không có yêu cầu minimum bổ sung, không bảo đảm all-NaN output là zero. `reduce_choose` dùng thứ tự array, trong khi `reduce_percentage` sắp xếp values. `reduce_count(c,0.7)` còn đếm diagonal nếu không mask trước. Đối với corr âm, dùng signed corr nếu mục đích hedging; dùng absolute corr nếu mục đích phát hiện trùng cơ chế bất kể sign. Không coi hai objective là đồng nhất.

### 8.5 `combo_a` (Combo; supplemental operator)

```c
combo_a(alpha, nlength=250, mode="algo1")
combo_a(alpha, nlength=250, mode="algo2")
combo_a(alpha, nlength=250, mode="algo3")
```

General operator catalog mirror [S8] mô tả operator này là weighting dựa trên performance lịch sử và variability trong `nlength` ngày; modes `algo1`, `algo2`, `algo3` khác nhau ở phương pháp balancing. GLB SuperAlpha guide cũng khuyến nghị thử [S6]. Không có formula chính xác cho mỗi mode, không gán mode nào là mean-variance, minimum variance hoặc risk parity. Không có bằng chứng `combo_weight` là alias của `combo_a`. Probe availability trước; so sánh cùng pool với `1`. Điều kiện OS short history cần kiểm tra.

## 9. Combo recipes

**Quy tắc:** đây là những test family, không phải danh sách bắt buộc chạy tất cả. Ví dụ từ nguồn đã được xác nhận là syntax minh họa tài liệu; ví dụ tự thiết kế chưa chạy BRAIN và không bảo đảm pass. Dùng cùng Selection/Settings khi so Combo. Trọng số dương/finite là prior an toàn, không phải platform constraint đã được xác minh.

### C00 — Equal weight [MIRROR]

```c
1
```

Control chính. Không có learning, rolling window, covariance estimation. Nếu dynamic weight không cải thiện robustness so với C00 thì giữ C00.

### C01 — Historical information ratio [MIRROR]

```c
s = generate_stats(alpha);
ts_ir(s.returns, 250)
```

Hypothesis: chất lượng recent performance có persistence. IR âm tạo output âm; chưa xác minh simulator xử lý sign như thế nào. Kiểm tra thời điểm return có sẵn. Nếu muốn không đảo component, thử C02.

### C02 — Positive IR tilt [RESEARCH / PROBE]

```c
s = generate_stats(alpha);
q = ts_ir(s.returns, 250);
1 + max(0, q)
```

Mọi component có IR finite đều có baseline weight 1. IR dương được tăng weight; negative không flip. Max/NaN contract cần probe, không tự backfill. Không gắn constant 1 với một tối ưu đã chứng minh. Kiểm tra concentration, IS/OS gap, gross return và drawdown.

### C03 — Inverse volatility [RESEARCH / PROBE]

```c
s = generate_stats(alpha);
v = ts_std_dev(s.returns, 250);
if_else(v > 0, inverse(v), nan)
```

Hypothesis: tránh risk budget bị một component volatility lớn chi phối. Không phải true risk parity khi covariance khác 0. Rủi ro: volatility rất nhỏ do dormant/sparse → huge weight. Gate minimum valid history và activity trước khi dùng. Nếu cần floor, chọn theo unit đã xác nhận, không bịa `0.0001` mặc định.

### C04 — Maximum signed-correlation penalty [MIRROR]

```c
s = generate_stats(alpha);
c = self_corr(s.returns, 500);
c = if_else(c == 1.0, nan, c);
1 - reduce_max(c)
```

Hypothesis: redundancy cao làm giảm lợi ích incremental. Alpha A max corr .8 nhận score .2; B max corr .3 nhận .7. Score không nhất thiết là final % weight. Caution: mask `c == 1` xóa cả perfect duplicates ngoài diagonal; exact compare có thể bỏ sót diagonal gần 1. Tất cả peer missing sẽ cho score không xác định. Negative correlation có thể làm score >1. Ưu tiên dedup trước Combo và quan sát OS sample.

### C05 — Average signed correlation [RESEARCH / PROBE]

```c
s = generate_stats(alpha);
c = self_corr(s.returns, 250);
c = if_else(c == 1.0, nan, c);
1 - reduce_avg(c)
```

Khác C04: penalize typical redundancy thay vì nearest duplicate. Một cluster nhỏ rất giống nhau có thể vẫn nhận score lớn vì các cluster khác độc lập. Chỉ dùng khi objective là average relation, không chữa duplicate.

### C06 — Squared correlation load [RESEARCH / PROBE]

```c
s = generate_stats(alpha);
c = self_corr(s.returns, 250);
1 / (1 + reduce_powersum(c, constant=2))
```

Diagonal đóng góp khoảng 1 vào denominator thay vì mask; perfect off-diagonal duplicates vẫn bị tính. Penalize cả corr âm mạnh và dương mạnh. Missing pair giảm sum một cách giả tạo; cần common sample/coverage guard. Đây là redundancy load heuristic, không phải inverse covariance.

### C07 — Turnover-aware weight [RESEARCH / PROBE]

```c
s = generate_stats(alpha);
1 / (1 + ts_mean(s.turnover, 63))
```

Hypothesis: high-turnover component có incremental cost cao hơn. Dạng này giả định turnover nonnegative và fraction; kiểm tra unit trước. Net stock trades có thể offset nhau nên component turnover không bằng marginal transaction cost. Không dùng để ép SuperAlpha final turnover vào threshold một cách cơ học.

### C08 — Daily breadth [RESEARCH / PROBE]

```c
s = generate_stats(alpha);
ts_mean(min(s.long_count,s.short_count), 63)
```

Hypothesis: breadth thấp làm portfolio fragile. Rủi ro component có coverage cao nhưng signal yếu, hoặc penalize sparse genuine event Alpha. Chỉ so cùng re-evaluated universe. `min` elementwise, không phải reduce.

### C09 — BRAIN built-in [MIRROR / PROBE]

```c
combo_a(alpha, nlength=250, mode="algo1")
```

Thử sau khi đã có equal-weight control. Không scan cả 3 mode × hàng chục horizons để chọn IS đẹp nhất; mỗi mode là black-box family cần evidence.

### C10 — Smooth weight [RESEARCH / PROBE]

```c
s = generate_stats(alpha);
q = 1 + max(0, ts_ir(s.returns, 250));
ts_mean(q, 21)
```

Chỉ test sau khi diagnosis weight churn cao; khác với Decay setting (tác động combined stock signal). Smoothing làm phản ứng chậm. Cần đo final stock turnover và component weight turnover riêng.

### C11 — Quality + diversification [RESEARCH / PROBE]

```c
s = generate_stats(alpha);
q = 1 + max(0, ts_ir(s.returns, 250));
c = self_corr(s.returns, 250);
q / (1 + reduce_powersum(c, constant=2))
```

Chỉ thử nếu từng quality tilt và diversity penalty riêng lẻ có evidence. Không mặc định multiplication/ratio sẽ cải thiện. Validate shape, missingness và timing trước khi chạy.

### C12 — Lagging stats [DIAGNOSTIC]

```c
s = generate_stats(alpha);
ts_delay(ts_ir(s.returns,250),1)
```

So với C01 nhằm kiểm tra sensitivity với information timing. Không khẳng định cần thêm lag vào mọi Combo, cũng không khẳng định platform đã tự lag mọi statistics. Nếu performance phụ thuộc same-day component PnL chưa được biết tại execution, reject hoặc sửa timing theo docs/UI.

## 10. Settings và activation

### 10.1 Settings inventory

| Setting UI | API key nếu được mô tả | Tác động |
|---|---|---|
| Simulation type | `type: SUPER` (top-level) | Native SuperAlpha |
| Language | `language` | Candidate compatibility; Fast Expression |
| Instrument Type | `instrumentType` | Candidate compatibility; equity |
| Region | `region` | Candidate compatibility |
| Delay | `delay` | Candidate compatibility; timing |
| Selection Handling | `selectionHandling` | Filter score values |
| Selection Limit | `selectionLimit` | Cap số Alpha chọn |
| Alpha Pool | UNKNOWN | Own / expanded, nếu entitlement hỗ trợ |
| Component Activation | UNKNOWN API key | IS / OS activation |
| Universe | `universe` | Áp cho tất cả component khi chạy SuperAlpha |
| Neutralization | `neutralization` | Áp vào combined signal |
| Decay | `decay` | Smoothing của combined signal |
| Truncation | `truncation` | Final stock weight constraint |
| Pasteurization | `pasteurization` | Combo operator context; component original giữ nguyên theo docs |
| NaN Handling | `nanHandling` | Combo context; component original giữ nguyên theo docs |
| Unit Handling | `unitHandling` | Validation; enum qua OPTIONS |
| Test Period | `testPeriod` | Final 0–6 năm của IS theo snapshot |
| Max Trade | UNKNOWN trong API snapshot | Investability / execution; kiểm tra enum/API hiện tại |
| Visualization | `visualization` | Extra plots / runtime cost |

[S1–S3,S6,S14] Không assume exact order của final transforms. Original neutralization, decay/truncation của component có behavior riêng chưa mô tả đầy đủ; chỉ assert rõ universe re-evaluation và settings preservation mà tài liệu ghi. `universe == "TOP1000"` trong Selection dùng universe metadata gốc, không kiểm tra universe cuối.

### 10.2 Component Activation

Snapshot Overview mô tả IS rolling window khoảng 10 năm, dịch 2–3 lần/năm, và OS bắt đầu sau IS của component tại lần submit. Không hardcode calendar dates. [S1]

- IS mode: component có thể đóng góp từ IS start, nhiều dữ liệu nhưng double overfitting.
- OS mode: mỗi component chỉ được active từ OS start riêng của nó, lịch sử thường ngắn hơn và active count thay đổi theo ngày.
- `os_start_date` filter chỉ chọn component dựa trên cohort; không thay thế daily activation. Hai component OS dates khác nhau vẫn có thể lẫn IS/OS nếu chọn IS activation.
- Component OS không bảo đảm SuperAlpha OOS: nếu Selection và Combo được tune trên cùng dữ liệu OS thì đã dùng dữ liệu đó làm training. Cần holdout riêng hoặc prospective testing sau khi freeze.
- `testPeriod` chỉ là holdout cuối IS nếu researcher thật sự không dùng để tuning. Không đồng nghĩa `Component Activation=OS`.
- Kiểm tra early active count, window warm-up và missing statistic trước khi kết luận OS mode kém. Không tự fill 0 cho periods chưa active.

```text
Calendar time  ──────────────────────────────>
Alpha A        IS history | OS A ───────────>
Alpha B        IS history ──────| OS B ──────>
OS activation             A only | A + B
```

### 10.3 Region notes

GLB guide [S6] gợi ý `COUNTRY`, Max Trade, component đa dạng, thử TOP3000 để giảm runtime rồi validate đúng MINVOL1M nếu đó là universe mục tiêu. `in(datafields,"country")` chỉ chứng minh field được dùng, không chứng minh expression đã neutralize theo country. `neutralization == "COUNTRY"` mới kiểm tra setting gốc. Kiểm tra geographies, liquidity và final portfolio country exposures. Không dùng quy trình GLB để giả định có thể combine trực tiếp USA/EUR regional Alpha trái region gate; tài liệu nói match region. Cross-region exceptions cần runtime xác nhận.

CHN, ASI, IND, JPN, HKG, KOR, EUR, USA và các region khác có execution rules và thresholds khác nhau; lấy current checks của chính SuperAlpha. Không port generic Alpha threshold hoặc Power Pool rules vào mọi SUPER.

## 11. Simulation, metrics, submission

### 11.1 Results

Theo SuperAlpha Results [S4], UI cho xem selected list trước và sau simulation; đường benchmark là equal-weight trên cùng component set. Phải so Sharpe, Returns, Fitness, Drawdown, Margin, Turnover và robustness, không chỉ PnL cuối kỳ. Hai description bắt buộc riêng cho Selection và Combo.

### 11.2 Consultant thresholds — historical, not certified current

Một mirror tổng hợp mục Consultant Submission Tests [S10] nêu SuperAlpha sử dụng cùng nhóm kiểm tra Alpha, ngoại trừ final turnover **2% ≤ turnover < 40%**. Đây là ngưỡng đặc thù tìm được; chưa kiểm tra tài khoản hiện tại. Cũng trong snapshot đó:

| Test | Non-CHN D1 | Non-CHN D0 | Status |
|---|---:|---:|---|
| Sharpe | >1.58 | >2.69 | Legacy; ladder có threshold riêng |
| Fitness | >1.0 | >1.5 | Legacy |
| Turnover SUPER | ≥2%, <40% | ≥2%, <40% | Legacy SUPER-specific |
| Weight concentration | <10% mỗi instrument | <10% | Legacy |
| Self correlation | <0.7 hoặc Sharpe cải thiện ≥10% theo rule | tương tự | Legacy; cần xác nhận SUPER |
| Production correlation | được liệt kê như consultant test | tương tự | Legacy; cutoff/runtime cần xác nhận |
| Sub-universe | threshold theo universe | tương tự | Legacy |
| IS Ladder | recent 2–10 years | tương tự | Legacy |
| Bias | kiểm tra forward bias | tương tự | Legacy |

CHN trong snapshot này: D1 Sharpe ≥2.08, Returns ≥8%, Fitness ≥1; D0 Sharpe ≥3.5, Returns ≥12%, Fitness ≥1.5; robust-universe test riêng. Tài liệu project CHN trước đây ghi các giá trị Sharpe hơi khác (2.07 và 3.49), nên không khóa một giá trị từ nguồn không đồng phiên bản. Mốc phổ biến user/participant (1.25/2.0) cũng không đồng nghĩa Consultant SUPER. Đọc limit trả về từ BRAIN; `PASS` mới là dữ liệu có thẩm quyền theo phiên bản tài khoản.

### 11.3 IS Ladder legacy snapshot [S10]

| Recent years | D1 pass | D0 pass |
|---:|---:|---:|
| 2–5 | 2.38 | 3.96 |
| 6 | 2.22 | 3.64 |
| 7 | 2.06 | 3.33 |
| 8 | 1.90 | 3.17 |
| 9 | 1.74 | 2.85 |
| 10 | 1.59 | 2.69 |

Snapshot còn nêu floor 1.59/2.69, xét cửa sổ gần đây tuần tự, pass-threshold có điều chỉnh khi turnover dưới 30%. Các bảng này chỉ để giải thích failure mode; không reimplement submission validator từ các số cũ, nhất là trường hợp equality, exceptions, region và SUPER.

### 11.4 Checklist thực tế

- [ ] Selected components có dữ liệu và pool hợp lệ; không có resource truncation bất ngờ.
- [ ] SuperAlpha output hợp lệ, long/short count đủ, temporal coverage tốt.
- [ ] No look-ahead / bias; timing Combo đã hiểu.
- [ ] Turnover và margin phù hợp; investability / Max Trade nếu yêu cầu.
- [ ] Sharpe, Fitness, IS Ladder, sub-universe, regional tests theo actual result.
- [ ] SelfCorr/ProdCorr đạt yêu cầu và không quá trùng SuperAlpha đã submit.
- [ ] OS activation và holdout độc lập; không chỉ nhìn full IS.
- [ ] Selection description + Combo description giải thích có căn cứ.
- [ ] Permission, quota, pool entitlement, submission checks đều xác nhận.

### 11.5 Scoring/payments/Genius

SuperAlpha là loại submission khác REGULAR; legacy Genius criteria có tính cả hai vào một số tiêu chí số lượng, combined performance và pyramid diversity [S9–S10]. Không có bằng chứng đủ để khóa daily/quarterly payment formula, allocation riêng, điểm hay quota theo 2027. Không suy ra một SuperAlpha được trả gấp N lần Regular chỉ vì gồm N components. Kiểm tra current Consultant compensation/Genius documentation; đây là thông tin account/program-specific. Không lưu hay truyền bí mật hợp đồng ra ngoài.

## 12. API contract

Base URL: `https://api.worldquantbrain.com`. [S14] Public mirror API là fallback; session hợp lệ và permissions bắt buộc. Không có credentials hay requests nào được thực thi trong nghiên cứu này.

### 12.1 Endpoint map

| Method | Endpoint | Dùng cho |
|---|---|---|
| GET | `/authentication` | Trạng thái session (kiểm tra docs/UI) |
| POST | `/authentication` | Authenticate chính thức, xử lý yêu cầu xác minh hợp lệ |
| OPTIONS | `/simulations` | Schema, allowed values, required fields |
| POST | `/simulations` | Tạo `SUPER` simulation |
| GET | `/simulations/{id}` | Poll status, alpha ID, error location |
| GET | `/alphas/{id}` | Lấy metadata/results; `combo`, `selection`, `settings`, `os` |
| GET | `/alphas/{id}/recordsets` | Discover available recordsets |
| GET | `/alphas/{id}/recordsets/{name}` | Đọc recordset được cung cấp; verify response |

Không tự giả định `Run Selection` endpoint, list selected component endpoint, pool switching API, check/submit endpoint, author metadata endpoint hoặc key Component Activation nếu không có contract. Submission nên dùng workflow UI hoặc API contract đã xác minh. Tách simulation status khỏi submission status.

### 12.2 Example payload (illustrative, validate with OPTIONS)

```json
{
  "type": "SUPER",
  "settings": {
    "instrumentType": "EQUITY",
    "region": "USA",
    "universe": "TOP3000",
    "delay": 1,
    "decay": 0,
    "neutralization": "MARKET",
    "truncation": 0.05,
    "pasteurization": "ON",
    "unitHandling": "VERIFY",
    "nanHandling": "OFF",
    "testPeriod": "P1Y",
    "selectionHandling": "POSITIVE",
    "selectionLimit": 20,
    "language": "FASTEXPR",
    "visualization": false
  },
  "selection": "turnover < 0.25",
  "combo": "1"
}
```

`selectionHandling` enum và `selectionLimit` integer là ví dụ thường dùng, không xác nhận live; mirror API mô tả limit là string nên chọn đúng type runtime. `unitHandling`, `language`, `testPeriod` kiểm tra qua OPTIONS. Không thêm `regular` nếu schema không yêu cầu. Không tự thêm `componentActivation`, `maxTrade` hoặc pool key từ phỏng đoán. Khi chưa biết cách đặt OS activation qua API, không chạy API rồi gắn nhãn OS; xác minh từ UI và response.

### 12.3 Python integration skeleton — chỉ chạy khi chủ động gọi

```python
from urllib.parse import urljoin, urlparse
import time
import requests

BASE = "https://api.worldquantbrain.com/"


def simulate_super(session: requests.Session, payload: dict,
                   *, timeout_s: float = 1800) -> dict:
    if payload.get("type") != "SUPER":
        raise ValueError("Expected SUPER payload")
    if not all(isinstance(payload.get(k), str) and payload[k].strip()
               for k in ("selection", "combo")):
        raise ValueError("Both expressions are required")
    # Caller must validate against current OPTIONS / entitlement first.
    response = session.post(urljoin(BASE, "simulations"),
                            json=payload, timeout=30)
    response.raise_for_status()  # do not blindly retry a POST
    location = response.headers.get("Location")
    if not location:
        raise RuntimeError("Missing simulation Location")
    url = urljoin(BASE, location)
    if (urlparse(url).scheme, urlparse(url).netloc) != ("https", "api.worldquantbrain.com"):
        raise RuntimeError("Unexpected simulation location")
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        r = session.get(url, timeout=30)
        if r.status_code == 429:
            # Numeric Retry-After supported in this minimal skeleton.
            try:
                wait = max(1.0, float(r.headers.get("Retry-After", 10)))
            except ValueError:
                wait = 10.0
            time.sleep(min(wait, max(0.0, deadline - time.monotonic())))
            continue
        r.raise_for_status()
        state = r.json()
        status = state.get("status")
        if status in {"COMPLETE", "WARNING"}:
            if not state.get("alpha"):
                raise RuntimeError(f"Terminal status without alpha id: {status}")
            detail = session.get(urljoin(BASE, f"alphas/{state['alpha']}"), timeout=30)
            detail.raise_for_status()
            return {"simulation": state, "alpha": detail.json()}
        if status in {"ERROR", "FAIL", "TIMEOUT", "CANCELLED"}:
            raise RuntimeError({"status": status,
                                "message": state.get("message"),
                                "location": state.get("location")})
        try:
            wait = max(1.0, float(r.headers.get("Retry-After", 5)))
        except ValueError:
            wait = 5.0
        time.sleep(min(wait, max(0.0, deadline - time.monotonic())))
    raise TimeoutError("Local polling deadline reached; remote state unknown")
```

Skeleton dùng authenticated session có sẵn, không đăng nhập tự động, không submit. Thiếu full schema validation, transient error policy, HTTP-date Retry-After support, durable state/credential lifecycle và batch support; tích hợp vào scheduler hiện hữu thay vì copy như production code. Không retry POST bừa vì có thể tạo duplicate simulation.

### 12.4 API result handling

Mirror mô tả `WAITING`, `SIMULATING`, `COMPLETE`, `WARNING`, `ERROR`, `FAIL`, `TIMEOUT`, `CANCELLED`. Poll theo `Retry-After`; khi WARNING lưu nguyên warning và kiểm tra component count. Error có `location.property` là `selection`, `combo` hoặc `regular`, cùng line/column. [S14]

Multi-simulation schema chung mô tả array 2–10, permission `MULTI_SIMULATION`, cùng type/instrumentType/region/delay/language. Không kết luận account hỗ trợ native SUPER batching hay max concurrent workers = 10; kiểm tra OPTIONS, permission và actual limits. Rate limit 429: backoff, tôn trọng quota, không bypass. 401/403: xử lý auth/permission theo policy. 400: sửa payload hoặc expression dựa trên error, không retry vô hạn.

## 13. Research framework

### 13.1 Objective: marginal portfolio contribution

Đối tượng nghiên cứu giờ là Alpha như một time series, không phải stock sensor. Một component Sharpe cao không nhất thiết có contribution lớn nếu nó giống phần đã có. Ngược lại, correlation thấp không có nghĩa component có predictive power. Với minh họa portfolio linear, mean return và variance:

$$\mu_p=w^\top\mu,\qquad \sigma_p^2=w^\top\Sigma w.$$

Hai Alpha cùng volatility, equal weight, correlation $\rho$ có variance tương đối $(1+\rho)/2$ so với một Alpha đơn. Nếu $\rho=1$ không có lợi ích variance; nếu $\rho=0$ volatility giảm theo $1/\sqrt{2}$. Đây là toán học portfolio, không phải simulator reproduction. Trong BRAIN, final neutralization và execution constraints có thể thay đổi kết quả thực tế.

Kakushadze (2015) nghiên cứu bounded regression để combine alpha streams dưới constraints [S12]. DeMiguel, Garlappi & Uppal (2009) cho thấy 1/N là benchmark khó vượt nhất quán OOS do estimation error [S13]. Không suy ra hai paper này xác thực `combo_a` hay `reduce_*`. Chúng hỗ trợ việc dùng equal-weight control, hạn chế concentration và covariance estimation complexity.

### 13.2 Hypothesis families

| Family | Observable | Hypothesis | Failure mode |
|---|---|---|---|
| Diversity selection | Metadata, family tags, historical PnL | Component bổ sung thông tin | Cluster trùng lặp; tag không đo independence |
| Redundancy-aware allocation | Rolling corr tensor | Giảm exposure đến cluster tương tự | Noisy estimates; sparse OS; bỏ mất hedges |
| Risk weighting | Component volatility/drawdown | Giảm risk concentration | Vol thấp do dormant; bỏ component chất lượng |
| Quality persistence | Rolling return/IR | Skill recent có persistence | Performance chasing, mean reversion |
| Breadth and investability | long/short count, trade_value, turnover | Broad portfolio robust hơn | Loại sparse event edge; net cost khác component cost |
| Weight smoothing | Daily component weights | Noise tạo churn | Chậm khi regime đổi; final signal turnover vẫn cao |
| Cohort stability | OS start date, activation | Mature signals ổn định hơn | Survivorship; OS short sample; cohort bias |

Không test từng reducer × mọi window như một hypothesis mới. `C04` vs `C05` là khác objective; 250 vs 251 ngày là sensitivity, không phải alpha family mới.

### 13.3 Controlled test protocol (tối thiểu)

**Round 0 — Inventory**: pool scope, unique component IDs, OS dates, family, data category, correlation, operator budget, data coverage, original settings, current entitlement. Ghi timestamp/cutoff.

**Round 1 — Selection**: C00 fixed. Chọn baseline pool rộng hợp lệ và một pool có breadth/diversity criterion. Giữ region/delay/universe/activation và số component tương đương nếu muốn cô lập effect của selection. So sánh PnL, breadth, concentration, sub-universe. Nếu pool sizes khác, không kết luận nguyên nhân từ scoring alone.

**Round 2 — Combo**: Freeze chính xác component set. So C00 với một weighting family có rationale từ diagnosis, ví dụ C04 khi redundancy cao. Không đổi neutralization/universe cùng lúc. Có thể dùng UI gray line làm comparator nếu đúng cùng set.

**Round 3 — OS and holdout**: Giữ nguyên logic, kiểm tra OS activation, active count, history warm-up, rolling yearly stability, test period chưa dùng tuning. Với OS ít dữ liệu, báo uncertainty thay vì cherry-pick cohort.

**Decision**: retain only nếu giá trị gia tăng có consistency qua period, cost, risk và robustness. Nếu dynamic weights không tốt hơn equal-weight, quay lại C00. Nếu pool không đủ diverse, ưu tiên tạo component families thực sự mới thay vì thêm operators vào Combo.

### 13.4 External diagnostics (Python; không phải BRAIN DSL)

Khi có daily component returns hợp lệ từ nguồn được cấp quyền, có thể tính covariance shrinkage, cluster, marginal risk contribution, effective number of weights, cross-sectional weight turnover và leave-one-out. Ví dụ với weights nonnegative, normalized sum=1:

$$N_{eff}=1/\sum_j w_j^2$$

$$\text{weight churn}_t=\tfrac12\sum_j |w_{j,t}-w_{j,t-1}|$$

`N_eff` đo concentration của allocation, không đo independent information. Đo covariance / cluster để đánh giá independence riêng. Churn ở component level không đồng nghĩa stock trading turnover. Không tính các diagnostic từ proprietary data nếu không được phép export; dùng BRAIN UI hoặc dữ liệu aggregate được cấp quyền.

### 13.5 Common failure diagnosis

| Symptom | First diagnosis | Next test |
|---|---|---|
| Run Selection trả quá ít/0 | Permission, metadata missing, gate quá chặt, Handling sai | `1` với scope cố định; audit selected pool |
| Warning giảm số component | 8,000 cap theo snapshot hoặc resource issue | operator budget và actual selected list |
| Combo performance thấp hơn gray benchmark | Weighting noise | C00 với pool giữ nguyên |
| IS tốt, OS kém | Double fitting, regime, sparse OS | OS activation + active count + holdout |
| Final turnover cao | Weight churn hoặc component trading | So constant combo; smoothing chỉ khi weight churn cao |
| Final turnover quá thấp | Slow components, cancellation, inactive | Component turnover/activity và final exposure |
| Corr penalty cho NaN | Constant returns, thiếu peers, all-diagonal | Inspect coverage; test with enough active components |
| Low ProdCorr nhưng weak Sharpe | Diversification không đủ edge | Return contribution/quality gate |
| Max weight fail | Concentration stock hoặc breadth | Inspect final stock exposure; truncation theo diagnosis |
| Sub-universe fail | Edge phụ thuộc less-liquid stocks | Fixed logic trên target liquid universe |
| Performance thay đổi khi chạy lại | Pool/metadata/IS rolling/settings | Freeze selected IDs + scope + dates |

## 14. Alpha Engine integration

**RESEARCH / design proposal:** không coi đây là thay đổi contract cho `regular`, `theme`, `theme-regular` hoặc `spa-regular`. Native SUPER nên là pipeline tách riêng, có thể tái sử dụng session, scheduler, parser core, storage và quality evaluator nhưng cần DSL schemas riêng. Không cần LLM để build template-based SuperAlpha.

```text
SuperAlphaEngine
  EntitlementResolver      -> current scope + allowed pools + settings schema
  ComponentCatalog        -> metadata + family IDs + coverage + timestamps
  SelectionRegistry       -> typed scalar properties and predicates
  ComboRegistry           -> alpha tensor + stats + allowed operators
  SelectionBuilder        -> valid AST, score and gate
  ComboBuilder            -> valid AST, daily weight semantics
  SuperAlphaValidator     -> scope, types, shapes, budget, finite/missing guards
  SuperAlphaSimulator     -> native SUPER payload, polling, warnings
  ResultEvaluator         -> equal-weight benchmark, IS/OS, checks
  ResearchLedger          -> hypotheses, selected IDs, config, outcomes
  SubmissionManager       -> verified permission, checks, descriptions
```

### 14.1 Recommended type system

```text
SelectionValue = Number | Bool | String | DateString | StringCollection | NaN
SelectionExpression.output = NumericScalar

ComboValue = Scalar | ComponentTensor[A,D,I] | StatsObject
           | DailyComponentMatrix[D,A] | PairwiseTensor[D,A,A]
           | ReducedMatrix[D,A,1] | PoolStatistic[D,1] | Group
ComboExpression.output = DailyComponentWeights[D,A] or documented broadcast
```

Không dùng cùng field whitelist cho Regular, Selection và Combo. Lưu scope từng operator; `group` inputs không mặc định là stock sectors khi input là component matrix. Không cho raw `alpha` tensor trực tiếp làm final weight nếu không có documented output. AST type system ở đây là local abstraction, không thay thế BRAIN compiler.

### 14.2 Minimal generation policy

1. Chọn scope và pool **đã được cấp quyền**.
2. Chọn một Selection hypothesis family, với gate và positive/explicit-NaN score logic.
3. Kiểm tra actual selected component set, diversity, resource budget.
4. Chọn C00 hoặc một Combo family phù hợp; không random ghép tensor operators vô hướng.
5. Validate scope/shape, serialize expression, kiểm tra current schema.
6. Simulate và lưu cả failed attempts để kiểm soát selection bias.
7. So với equal weight cùng pool; OS check khi major change.
8. Không submit tự động nếu permission, quota, descriptions, checks hoặc actual selected set chưa xác định.

Candidate generation có thể stochastic ở family/parameter choice nhưng phải dựa trên typed registry và hypothesis constraints. Không cần một LLM sinh code mới. Dùng small fixed windows và thay đổi có kiểm soát; parameter values chỉ là policy prior. Không học reward chỉ từ best IS Sharpe; lưu train/test/OS metrics riêng.

### 14.3 Research ledger schema (local, illustrative)

```yaml
candidate_id: local-id
kind: SUPER
hypothesis_family: correlation_weighting
selection: "turnover < 0.25"
combo: "1"
settings: {} # exact accepted payload
scope_snapshot:
  captured_at: null
  pool: null
  operator_catalog_version: null
  component_activation: null
selected_components: [] # IDs, order, scores, original settings if authorized
component_count_requested: null
component_count_actual: null
operator_count_estimated: null
warning: null
simulation_id: null
alpha_id: null
metrics:
  is: null
  test: null
  component_os: null
  equal_weight: null
submission_checks: []
status: UNTESTED
interpretation: null
next_test: null
```

Memory/runtime: stream metadata/records; lưu raw authorized response vào local storage nếu policy cho phép; không giữ tất cả D×A×A corr tensors ở RAM. Chi phí corr tăng theo A², nên giới hạn candidate pool và window theo nhu cầu. Không ghi credentials vào logs; không tự export alpha code của người khác. Tách registry version khỏi research results để revalidation khi docs đổi.

## 15. Unknowns và validation probes

### 15.1 Những phần không thể xác nhận đầy đủ từ nguồn công khai

| Item | Status | Action |
|---|---|---|
| Quyền unlock, max daily submissions, pool current quota | Legacy / conflicting | Genius UI + permission hiện hành |
| Max selectionLimit / min actual components | Unknown | OPTIONS + UI |
| Operator cap accounting chi tiết | 8,000 mirror; exact accounting unknown | Actual WARNING + selected set |
| Scope/operator entitlement mới | Snapshot only | Current operator catalog theo tài khoản |
| `combo_weight` | Signature unknown | Operator UI; không tự sinh |
| `combo_a` exact algo1/2/3 formulas | Proprietary/undocumented trong nguồn đọc được | Không reverse-claim; compare behavior |
| `dataset` vs `datasets` | Conflict | Probe `in(datasets,...)` trước |
| `author_*` point-in-time và coverage | Unknown | Current Learn, preview |
| `universe_size` special universe mapping | Unknown | Probe per universe |
| `reduce_choose` index base | Unknown | Docs/small known vector probe |
| `reduce_stddev` threshold scale | Unknown | Operator UI |
| Combo normalization / negative, zero, NaN weights | Unknown | Controlled probes, no submission |
| Same-day statistics vs execution | Unknown | Bias docs + lag diagnostic |
| Component risk settings exact order | Incomplete | UI documentation / controlled tests |
| API pool and activation keys | Unknown | OPTIONS / authorized UI request schema |
| API native SUPER multi-simulation support | General schema only | Permissions + actual accepted request |
| SUPER-specific current thresholds, scoring/payments | Legacy only | Current checks and consultant docs |
| Official Helpful Tips page full contents | Not retrieved separately | Open through signed-in BRAIN Learn |

### 15.2 Minimal probe plan

Không chạy toàn bộ grid một lúc. Dùng `Run Selection` trước để tránh tốn simulation quota.

| Probe | Scope / expression | What to record |
|---|---|---|
| P0 | Selection `1` | Eligible pool/count/order |
| P1 | Selection `in(datasets,"pv1")` | Membership, spelling |
| P2 | Selection `0`, theo từng Handling nếu cần | Zero eligibility, actual min behavior |
| P3 | Selection `-turnover` + Non-Zero | Negative sorting/filter |
| P4 | Selection `if_else(favorite,1,nan)` + Non-NaN | Missing gate |
| P5 | Selection `universe_size(universe)` | Map special universe |
| P6 | Combo `1` | Baseline and component count |
| P7 | Combo `s=generate_stats(alpha); ts_ir(s.returns,250)` | Signature, timing, warm-up |
| P8 | Combo `combo_a(alpha,nlength=250,mode="algo1")` | Availability and valid output |
| P9 | Same pool, IS vs OS activation | OS dates, active count, historical window |

Chỉ probe với pool authorized, scope và số component cố định, không submit. Negative/NaN Combo weight tests chỉ thực hiện sau khi đọc docs hiện hành và hiểu risk; `-1` không phải khuyến nghị trading. Đối với operators chưa có chữ ký, không thử tham số bừa mà lấy metadata/description từ BRAIN trước.

## 16. Dataset ID snapshot

Selection table [S2] liệt kê một snapshot các IDs có thể được dùng trong `in(datasets,"...")`. Đây **không phải** toàn bộ BRAIN Data Explorer (dataset universe có thể nhiều hơn và thay đổi theo scope). ID xuất hiện không bảo đảm tài khoản được quyền dùng hoặc có component ACTIVE. Danh sách giữ nguyên identifiers; truy vấn Data Explorer/API hiện hành để lấy mô tả, field lists, coverage và danh mục được cấp quyền. Không hardcode whitelist chỉ dựa vào snapshot này.

### `analyst` prefix (19)

```text
analyst11 analyst14 analyst15 analyst16 analyst17 analyst2 analyst20 analyst21 analyst25
analyst27 analyst34 analyst35 analyst4 analyst40 analyst44 analyst6 analyst7 analyst8 analyst9
```

### `earnings` prefix (5)

```text
earnings1 earnings3 earnings4 earnings5 earnings7
```

### `fundamental` prefix (22)

```text
fundamental1 fundamental11 fundamental12 fundamental13 fundamental14 fundamental17 fundamental2
fundamental21 fundamental22 fundamental23 fundamental25 fundamental27 fundamental28 fundamental3
fundamental30 fundamental31 fundamental44 fundamental45 fundamental5 fundamental6 fundamental65
fundamental7
```

### `insiders` prefix (1)

```text
insiders1
```

### `institutions` prefix (6)

```text
institutions1 institutions4 institutions5 institutions6 institutions7 institutions8
```

### `macro` prefix (2)

```text
macro27 macro38
```

### `model` prefix (72)

```text
model10 model106 model109 model11 model110 model113 model115 model116 model117 model119 model12
model122 model133 model135 model136 model139 model14 model140 model141 model15 model16 model162
model163 model165 model169 model17 model170 model175 model176 model182 model194 model2 model20
model21 model210 model211 model22 model23 model25 model26 model27 model28 model29 model30
model31 model32 model33 model36 model37 model38 model39 model4 model40 model42 model43 model44
model46 model47 model5 model50 model51 model52 model53 model54 model55 model56 model57 model58
model7 model77 model8 model9
```

### `news` prefix (18)

```text
news12 news17 news18 news20 news21 news22 news23 news29 news3 news31 news42 news5 news52 news54
news7 news8 news87 news92
```

### `option` prefix (7)

```text
option1 option11 option14 option4 option6 option8 option9
```

### `other` prefix (52)

```text
other1 other127 other131 other137 other143 other15 other160 other17 other176 other193 other238
other32 other326 other327 other33 other349 other351 other376 other378 other384 other401 other407
other41 other411 other416 other419 other42 other423 other424 other425 other427 other429 other432
other434 other455 other461 other47 other479 other486 other492 other510 other54 other62 other65
other7 other72 other74 other76 other78 other83 other84 other85
```

### `pv` prefix (12)

```text
pv1 pv103 pv113 pv13 pv24 pv25 pv27 pv28 pv29 pv3 pv30 pv7
```

### `risk` prefix (2)

```text
risk64 risk69
```

### `sentiment` prefix (1)

```text
sentiment1
```

### `shortinterest` prefix (4)

```text
shortinterest2 shortinterest3 shortinterest6 shortinterest7
```

### `socialmedia` prefix (7)

```text
socialmedia12 socialmedia15 socialmedia3 socialmedia4 socialmedia5 socialmedia7 socialmedia8
```

**Total: 230 unique dataset IDs** trong bảng mirror đã thu thập. Prefix dùng để trình bày, không phải khẳng định taxonomy hiện hành của từng dataset. Ví dụ `in(datasets,"fundamental6")` match ID chứ không match tên mô tả. Với `in(datacategories,"fundamental")` phạm vi rộng hơn.

## 17. Sources

**Ngày tra cứu:** 2027-01-01. Các bản mirror có thể chép cùng một nguồn BRAIN; đồng thuận giữa chúng không phải independent empirical evidence. Các link chính thức được giữ để người dùng kiểm tra trong phiên đăng nhập. Tài liệu này chỉ tổng hợp và diễn giải các facts, identifiers và interfaces liên quan; không tái bản nội dung tài liệu gốc.

| Ref | Source / Link | Jurisdiction |
|---|---|---|
| S1 | [SuperAlpha Overview — official page](https://platform.worldquantbrain.com/learn/documentation/superalpha/superalpha-overview) · [public mirror](https://github.com/Lovevaishnav0820/brain-mcp-docs/blob/main/superalpha-overview.md) | Activation, architecture, UI |
| S2 | [Selection Expression — official page](https://platform.worldquantbrain.com/learn/documentation/superalpha/selection-expression) · [public mirror](https://github.com/Lovevaishnav0820/brain-mcp-docs/blob/main/selection-expression.md) · [06/07/2026 snapshot](https://www.scribd.com/document/1072424514/Selec) | Full Selection properties, author attributes, dataset IDs, examples, limits |
| S3 | [Combo Expression — official page](https://platform.worldquantbrain.com/learn/documentation/superalpha/combo-expression) · [public mirror](https://github.com/Lovevaishnav0820/brain-mcp-docs/blob/main/combo-expression.md) · [28/07/2026 snapshot](https://www.scribd.com/document/1072424837/combo) | 14 statistics, shape, final settings, example syntax |
| S4 | [SuperAlpha Results — official page](https://platform.worldquantbrain.com/learn/documentation/superalpha/superalpha-results) · [public mirror](https://github.com/Lovevaishnav0820/brain-mcp-docs/blob/main/superalpha-results.md) | Benchmark, selected list, descriptions |
| S5 | [SuperAlpha Operators — official page](https://platform.worldquantbrain.com/learn/documentation/superalpha/appendix-operators) · [public mirror](https://github.com/Lovevaishnav0820/brain-mcp-docs/blob/main/appendix-operators.md) | Scope allowlist, self_corr, reducers |
| S6 | [Global SuperAlphas — official page](https://platform.worldquantbrain.com/learn/documentation/superalpha/getting-started-global-superalphas) · [public mirror](https://github.com/Lovevaishnav0820/brain-mcp-docs/blob/main/getting-started-global-superalphas.md) | GLB guidelines; combo_a mention |
| S7 | [SuperAlpha Operators, 30/07/2026 snapshot](https://www.scribd.com/document/1072424833/ops-super) | Cross-check appendix list and signatures |
| S8 | [General operator catalog mirror](https://github.com/sheldum03/WorldQuant-master/blob/main/docs/Operators/BRAIN_Operators_%E5%AE%8C%E6%95%B4%E6%96%87%E6%A1%A3.md) | Supplemental operator signatures; `combo_a`, `in`, scope differences |
| S9 | [Genius documentation public historical mirror](https://github.com/lori-kuo/world_quant_brain_worker/blob/main/cnhkmcp/untracked/AI%E6%A1%8C%E9%9D%A2%E6%8F%92%E4%BB%B6/knowledge/007__Brain_Genius_documentation.json) | Legacy 100 submissions, levels, pool, quota |
| S10 | [BRAIN operator + consultant guide compiled public mirror](https://studylib.net/doc/28174684/wqb) — text section around lines 4561–4718 | Legacy Consultant submission tests, SUPER turnover, ladder, activation-related settings; not current authority |
| S11 | [Community consultant payment/access notes](https://github.com/jslijb/worldQuantAlpha/blob/main/docs/project/%E9%A1%BE%E9%97%AE%E6%94%B6%E5%85%A5%E8%AE%A1%E7%AE%97%E4%B8%8E%E6%8F%90%E5%8D%87%E6%8C%87%E5%8D%97.md) | Observational conflict re 100-submission entitlement; not a rule |
| S12 | Kakushadze, Z. (2015), [Combining Alphas via Bounded Regression](https://www.mdpi.com/2227-9091/3/4/474), *Risks* 3(4) | Research context, not BRAIN DSL |
| S13 | DeMiguel, V., Garlappi, L., Uppal, R. (2009), [Optimal Versus Naive Diversification: How Inefficient Is the 1/N Portfolio Strategy?](https://doi.org/10.1093/rfs/hhm075), *Review of Financial Studies*, 22(5), 1915–1953 | Equal-weight control and estimation risk |
| S14 | [BRAIN API documentation mirror](https://github.com/Lovevaishnav0820/brain-mcp-docs/blob/main/brain-api.md) | POST/OPTIONS/GET simulations, schema, errors, recordsets |
| S15 | [Alpha Submission — official page](https://platform.worldquantbrain.com/learn/documentation/interpret-results/alpha-submission) · [public mirror](https://github.com/Lovevaishnav0820/brain-mcp-docs/blob/main/alpha-submission.md) | Generic participant tests, not current SUPER-specific cutoffs |
| S16 | [Time-series/cross-sectional operator teaching notes](https://www.scribd.com/document/1019390630/Operators) | Supplemental signatures, community reference; verify against current operator UI |
| S17 | [WorldQuant BRAIN teaching slides mirror](https://www.scribd.com/document/710306769/WEEK1-WQ%E5%B9%B3%E5%8F%B0%E4%BB%8B%E7%BB%8D%E5%92%8C%E5%9F%BA%E7%A1%80%E7%9F%A5%E8%AF%86) | Older operator call forms; not current SUPER mechanics |

**Project references:** các tài liệu `Cung cấp expressions BRAIN` về Special, Selection/Combo, Reduce, Cross-Sectional, Time Series; `Cung cấp tài liệu BRAIN` về simulation settings, CHN, GLB, correlation và IS checks. Dùng để bổ sung cách giải thích semantics và giữ nguyên source hierarchy của project. Không có full authenticated current SuperAlpha operator catalog trong dữ liệu đã đọc.

---

**Agent rule:** treat this as a versioned research reference, not a live platform contract. Never invent identifiers, operator signatures or permission flags. Validate against account-visible BRAIN schema; preserve existing engine behavior; keep unknowns explicit. Selection chooses components; Combo allocates daily component weights; only empirical evidence decides whether a new construction improves on equal weighting.
