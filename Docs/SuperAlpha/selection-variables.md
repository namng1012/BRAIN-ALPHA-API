# Toàn bộ Selection variables

Mục lục: [README.md](README.md) · [concepts.md](concepts.md) · [selection-syntax.md](selection-syntax.md) · [combo-data.md](combo-data.md) · [combo-recipes.md](combo-recipes.md) · [operators.md](operators.md) · [api-contract.md](api-contract.md) · [research-protocol.md](research-protocol.md) · [project-status.md](project-status.md)

Nguồn: [`WorldQuant_BRAIN_SuperAlpha_Reference.md`](../../WorldQuant_BRAIN_SuperAlpha_Reference.md) §4 (`125-212`), §16 (`1109-1218`). Mức tin cậy: `MIRROR` từ bảng Selection [S2]; mọi ngưỡng và ví dụ trong cột "Ví dụ" chỉ minh họa DSL, **không phải submission rule**.

## 1. Alpha properties — 24 identifiers

Dữ liệu có thể thiếu với một số Alpha. **Đừng tự gán 0 cho missing.**

| Identifier | Kiểu | Ý nghĩa | Ví dụ |
|---|---|---|---|
| `category` | string | Category do user gán | `category == "FUNDAMENTAL"` |
| `color` | string | Màu gắn nhãn | `color == "BLUE"` |
| `datasets` | collection string | ID dataset Alpha dùng | `in(datasets,"model26")` |
| `decay` | number | Decay gốc | `decay <= 5` |
| `favorite` | bool/0/1 | Cờ favorite | `favorite == 1` |
| `long_count` | number | Trung bình IS số mã long | `long_count > 300` |
| `short_count` | number | Trung bình IS số mã short | `short_count > 300` |
| `name` | string | Tên tự đặt, match chính xác | `name == "pool_A"` |
| `neutralization` | string | Setting neutralization gốc | `neutralization == "INDUSTRY"` |
| `operator_count` | number | Số operator component | `operator_count <= 12` |
| `tags` | collection string | Tags tự đặt | `in(tags,"family_value")` |
| `truncation` | number | Truncation gốc | `truncation <= 0.05` |
| `turnover` | number | Turnover IS, fraction | `turnover < 0.25` |
| `universe` | string | Universe gốc | `universe == "TOP3000"` |
| `datafields` | collection string | ID fields đã dùng | `in(datafields,"returns")` |
| `dataset_count` | number | Số dataset khác nhau | `dataset_count == 1` |
| `self_correlation` | number | Self-correlation metadata | `self_correlation < 0.65` |
| `prod_correlation` | number | Production-correlation metadata | `prod_correlation < 0.6` |
| `os_start_date` | date string | Ngày bắt đầu OS component | `os_start_date <= "2023-12-31"` |
| `datacategories` | collection string | Data categories dùng | `in(datacategories,"analyst")` |
| `datacategory_count` | number | Số category khác nhau | `datacategory_count >= 2` |
| `datafield_count` | number | Số data field khác nhau | `datafield_count <= 3` |
| `classifications` | collection string | Phân loại BRAIN | `in(classifications,"POWER_POOL")` |
| `competitions` | collection string | Competition liên quan | `in(competitions,"HCAC2025")` |

**Lưu ý:**
- `universe_size(universe)` là **operator**, không phải field.
- Bảng nguồn ghi `dataset` (số ít), nhưng ví dụ chạy dùng `datasets` (số nhiều) → **ưu tiên plural**, không thêm alias `dataset` cho tới khi probe.
- `long_count` / `short_count` là metadata **trung bình IS**, không phải current daily count.
- `self_correlation` / `prod_correlation` là metadata, **không phải** correlation giữa các Alpha vừa chọn (đó là `self_corr` trong Combo).

## 2. Author properties — 19 identifiers `[MIRROR, điểm-to-time chưa rõ]`

Theo ngữ nghĩa, đây là aggregate **tầng tác giả**, không phải individual Alpha performance. Phạm vi pool, timestamp snapshot, missingness, conditional start date và quyền dùng cần xác minh. Với own-only pool, mọi Alpha chia sẻ cùng author attributes → **không hữu ích để rank từng Alpha nếu cùng giá trị**.

| Identifier | Quantity | Ví dụ |
|---|---|---|
| `author_yield_rate` | submissions/simulations × 10000 | `author_yield_rate > 100` |
| `author_quarter_yield_rate` | yield rate 90 ngày | `author_quarter_yield_rate > 100` |
| `author_tenure` | số ngày từ conditional start date đến submission | `author_tenure > 365` |
| `author_activity` | tỷ lệ ngày có submit / tenure | `author_activity > 0.5` |
| `author_distinct_count_regions` | số region distinct | `author_distinct_count_regions >= 2` |
| `author_distinct_count_datasetcategory` | số category distinct | `author_distinct_count_datasetcategory >= 3` |
| `author_distinct_count_dataset` | số dataset distinct | `author_distinct_count_dataset >= 3` |
| `author_distinct_count_datafield` | số datafield distinct | `author_distinct_count_datafield > 100` |
| `author_distinct_count_operator` | số operator distinct | `author_distinct_count_operator > 10` |
| `author_distinct_quarter_count_datasetcategory` | category distinct 90 ngày | `author_distinct_quarter_count_datasetcategory >= 2` |
| `author_distinct_quarter_count_dataset` | dataset distinct 90 ngày | `author_distinct_quarter_count_dataset > 5` |
| `author_distinct_quarter_count_datafield` | field distinct 90 ngày | `author_distinct_quarter_count_datafield > 20` |
| `author_distinct_quarter_count_operator` | operator distinct 90 ngày | `author_distinct_quarter_count_operator > 5` |
| `author_prod_correlation` | mean production correlation | `author_prod_correlation < 0.6` |
| `author_self_correlation` | mean self correlation | `author_self_correlation < 0.7` |
| `author_sharpe` | mean Sharpe của author | `author_sharpe > 2` |
| `author_turnover` | mean turnover của author | `author_turnover < 0.3` |
| `author_fitness` | mean fitness của author | `author_fitness > 1` |
| `author_returns_to_drawdown` | mean returns/drawdown | `author_returns_to_drawdown > 1` |

Nguồn có lỗi whitespace ở vài keyword quarter; bảng dùng đúng spelling từ cột example, **vẫn cần probe**. Không dùng author metrics như causal signal khi chưa rõ point-in-time/as-of semantics; không optimize chỉ để tăng IS Sharpe.

## 3. Categorical values

**`category`:** `NONE PRICE_REVERSION PRICE_MOMENTUM VOLUME FUNDAMENTAL ANALYST PRICE_VOLUME RELATION SENTIMENT` (khác `datacategories`).

**`color`:** `NONE RED YELLOW GREEN BLUE PURPLE`.

**`datacategories`** (17 IDs): `analyst broker earnings fundamental imbalance insiders institutions macro model news option other pv risk sentiment shortinterest socialmedia`.

**`classifications`:** `POWER_POOL`, `ATOM` là hai giá trị xác nhận. **Không tự chế** `REGULAR`, `THEME`, `PYRAMID`, `SUPER` làm classification.

**`competitions`:** ví dụ lịch sử `HCAC2025`, `ACE2023` — không phải allowlist đầy đủ.

**`universe`:** ví dụ `TOP200`, `TOP500`, `TOP1000`, `TOP2000`, `TOP3000`; universe khác theo region và entitlement.

**`neutralization`:** `NONE`, `MARKET`, `SECTOR`, `INDUSTRY`, `SUBINDUSTRY`; GLB còn dùng `COUNTRY`. Risk settings khác chỉ thêm khi UI/API xác nhận.

**Open vocabulary:** `datasets`, `datafields`, `tags`, `name` phụ thuộc pool.

## 4. Tên KHÔNG được suy ra

Bảng Selection **không liệt kê** standalone: `sharpe`, `fitness`, `returns`, `pnl`, `drawdown`, `margin`, `alpha_id`, `region`, `delay`, `status`, `author_id`, `type`, `os_sharpe`, `is_sharpe`.

Không cấp phép các tên này chỉ vì API có field tương tự. `in(datafields,"returns")` hợp lệ (kiểm tra field được dùng), nhưng `returns > 0` **không được xác nhận**. `author_sharpe` là identifier khác `sharpe`; `stats.returns` là Combo statistic, không phải Selection metadata. Chưa xác nhận direct `id` selection, `in(datafields,[...])` hay wildcard/regex — nếu cần ID cụ thể phải kiểm tra `name`/`tag` có unique không.

## 5. Snapshot 230 dataset IDs cho `in(datasets,"...")` `[MIRROR]`

Không phải toàn bộ Data Explorer và không bảo đảm entitlement/ACTIVE component. Prefix chỉ để trình bày, không khẳng định taxonomy hiện hành. Truy vấn Data Explorer/API hiện hành trước khi hardcode whitelist.

<details>
<summary>Bảng đầy đủ theo prefix (tổng 230)</summary>

| Prefix | Số lượng | IDs |
|---|---:|---|
| `analyst` | 19 | `analyst11 analyst14 analyst15 analyst16 analyst17 analyst2 analyst20 analyst21 analyst25 analyst27 analyst34 analyst35 analyst4 analyst40 analyst44 analyst6 analyst7 analyst8 analyst9` |
| `earnings` | 5 | `earnings1 earnings3 earnings4 earnings5 earnings7` |
| `fundamental` | 22 | `fundamental1 fundamental11 fundamental12 fundamental13 fundamental14 fundamental17 fundamental2 fundamental21 fundamental22 fundamental23 fundamental25 fundamental27 fundamental28 fundamental3 fundamental30 fundamental31 fundamental44 fundamental45 fundamental5 fundamental6 fundamental65 fundamental7` |
| `insiders` | 1 | `insiders1` |
| `institutions` | 6 | `institutions1 institutions4 institutions5 institutions6 institutions7 institutions8` |
| `macro` | 2 | `macro27 macro38` |
| `model` | 72 | `model10 model106 model109 model11 model110 model113 model115 model116 model117 model119 model12 model122 model133 model135 model136 model139 model14 model140 model141 model15 model16 model162 model163 model165 model169 model17 model170 model175 model176 model182 model194 model2 model20 model21 model210 model211 model22 model23 model25 model26 model27 model28 model29 model30 model31 model32 model33 model36 model37 model38 model39 model4 model40 model42 model43 model44 model46 model47 model5 model50 model51 model52 model53 model54 model55 model56 model57 model58 model7 model77 model8 model9` |
| `news` | 18 | `news12 news17 news18 news20 news21 news22 news23 news29 news3 news31 news42 news5 news52 news54 news7 news8 news87 news92` |
| `option` | 7 | `option1 option11 option14 option4 option6 option8 option9` |
| `other` | 52 | `other1 other127 other131 other137 other143 other15 other160 other17 other176 other193 other238 other32 other326 other327 other33 other349 other351 other376 other378 other384 other401 other407 other41 other411 other416 other419 other42 other423 other424 other425 other427 other429 other432 other434 other455 other461 other47 other479 other486 other492 other510 other54 other62 other65 other7 other72 other74 other76 other78 other83 other84 other85` |
| `pv` | 12 | `pv1 pv103 pv113 pv13 pv24 pv25 pv27 pv28 pv29 pv3 pv30 pv7` |
| `risk` | 2 | `risk64 risk69` |
| `sentiment` | 1 | `sentiment1` |
| `shortinterest` | 4 | `shortinterest2 shortinterest3 shortinterest6 shortinterest7` |
| `socialmedia` | 7 | `socialmedia12 socialmedia15 socialmedia3 socialmedia4 socialmedia5 socialmedia7 socialmedia8` |

</details>

`in(datasets,"fundamental6")` match **ID**, không match tên mô tả; `in(datacategories,"fundamental")` phạm vi rộng hơn. Xem [selection-syntax.md](selection-syntax.md) §1 để dùng ID này trong membership.
