# BRAIN Consultant — Regular & Power Pool Alpha Validity

**Ngày rà soát:** 2026-11-26 | **Scope:** Research Consultant, Single Equity Alpha; không áp dụng mặc định cho Participant, IQC hoặc SuperAlpha.

**Region trong phạm vi project:** USA, EUR, ASI, CHN, GLB, IND, JPN, HKG, KOR, AMR, GBR, DEU. Chỉ xét 12 region này; đây là giới hạn research của project, không phải giới hạn hỗ trợ của BRAIN.

**Trạng thái nguồn:** Public mirrors của tài liệu BRAIN và tài liệu project. Chưa xác minh trực tiếp trong tài khoản Consultant. UI `Check Submission` hiện hành là thẩm quyền cuối cùng. VALID trong file này nghĩa là đủ điều kiện submission theo route tương ứng, không phải đã được submit hay chứng minh có lợi nhuận OS.

## 1. Bảng đối chiếu nhanh

| Check | Regular D1 (ngoài CHN) | Regular D0 (ngoài CHN) | Power Pool (PP) |
|---|---:|---:|---|
| Sharpe IS | > 1.58 | > 2.69 | ≥ 1.0 |
| Fitness | > 1.0 | > 1.5 | Miễn |
| Turnover | > 1%, < 70% | > 1%, < 70% | 1%–70%, gồm hai biên |
| Weight / breadth | PASS | PASS | Không có xác nhận miễn; kiểm tra UI |
| Sub-universe | PASS | PASS | PASS |
| Robust universe | PASS nếu áp dụng | PASS nếu áp dụng | PASS nếu áp dụng |
| Self-correlation | < 0.7 hoặc ngoại lệ | < 0.7 hoặc ngoại lệ | Miễn đối với Alpha ngoài PP |
| Production correlation | < 0.7 hoặc ngoại lệ | < 0.7 hoặc ngoại lệ | Miễn |
| PP correlation | Không bắt buộc | Không bắt buộc | < 0.5 hoặc ngoại lệ |
| IS Ladder | PASS | PASS | Miễn |
| Bias test | PASS | PASS | Không có xác nhận miễn |
| Operator count | Không có giới hạn PP | Không có giới hạn PP | ≤ 8 (có miễn trừ) |
| Unique data fields | Không có giới hạn PP | Không có giới hạn PP | ≤ 3 (có miễn trừ) |
| Active PP theme | Không bắt buộc | Không bắt buộc | Bắt buộc với Pure PP |
| Risk-handled neutralization | Theo điều kiện riêng | Theo điều kiện riêng | Không bắt buộc trừ khi theme yêu cầu |
| Regional / universe checks | Theo scope | Theo scope | Kiểm tra các test áp dụng và theme |

Nguồn: [S1], [S2], [S3]. Ngưỡng vùng đặc biệt ghi ở mục 5. Không hiểu “không có giới hạn PP” là không có bất kỳ giới hạn kỹ thuật nào.

## 2. Regular Alpha — checklist

- [ ] Sharpe, Fitness, Turnover đạt ngưỡng ở mục 1 hoặc ngưỡng region riêng.
- [ ] Weight test: trọng số mỗi instrument < 10%; đủ số cổ phiếu nhận weight trong đủ số ngày. Minimum breadth thay đổi theo universe.
- [ ] Sub-universe PASS.
- [ ] Self-correlation PASS: so với Alpha đã submit của chính Consultant.
- [ ] Production correlation PASS: so với tập Alpha Consultant mà BRAIN quy định.
- [ ] IS Ladder PASS.
- [ ] Bias test PASS; nếu Fast Expression fail bias, liên hệ BRAIN Support.
- [ ] Các check theo region/universe, Max Trade và constraint khác hiển thị trên UI đều đạt.
- [ ] Chạy Check Submission; không còn FAIL/PENDING chưa được giải quyết đối với route Regular.

### 2.1. Ngoại lệ correlation

Khi correlation vượt cutoff 0.7, Regular có thể vẫn pass nếu Sharpe mới cao hơn ít nhất 10% so với **tất cả** Alpha vượt cutoff tương ứng. Kiểm tra riêng Self và Production; dùng Sharpe tham chiếu trong correlation summary, không tự lấy metric từ cửa sổ khác. Biên đúng 0.7 cần xác minh bằng UI.

### 2.2. IS Ladder

Kiểm tra các cửa sổ tích lũy gần nhất, không phải từng năm độc lập. Full-history Sharpe phải đạt fail floor; bắt đầu ở 2 năm. Nếu dưới fail floor: fail; nếu trên pass threshold: pass; nếu giữa hai ngưỡng: mở rộng thêm một năm. Không tự suy ra cách xử lý bằng đúng cutoff.

| Cửa sổ IS | D1 pass threshold | D0 pass threshold |
|---|---:|---:|
| Fail floor | 1.59* | 2.69 |
| 2 năm | 2.38 | 3.96 |
| 3 năm | 2.38 | 3.96 |
| 4 năm | 2.38 | 3.96 |
| 5 năm | 2.38 | 3.96 |
| 6 năm | 2.22 | 3.64 |
| 7 năm | 2.06 | 3.33 |
| 8 năm | 1.90 | 3.17 |
| 9 năm | 1.74 | 2.85 |
| 10 năm | 1.59 | 2.69 |

Nếu turnover < 30%, pass thresholds nhân 0.85; fail floor không đổi. *Nguồn mirror ghi 1.59 trong bảng nhưng 1.58 trong phần giải thích; không coi chúng là tương đương ở sát biên. Một số status messages còn nhắc hệ số 0.75 và correlation 0.3; chưa đủ bằng chứng để xây dựng rule miễn trừ tự động từ các message này. [S1]

## 3. Power Pool Alpha — checklist

- [ ] Sharpe ≥ 1.0.
- [ ] 1% ≤ Turnover ≤ 70% (kiểm tra cap region nếu có).
- [ ] Tổng số lần sử dụng operator được tính ≤ 8.
- [ ] Số unique data fields được tính ≤ 3.
- [ ] PP correlation < 0.5 hoặc đạt ngoại lệ tương ứng.
- [ ] Sub-universe PASS.
- [ ] Robust universe PASS nếu áp dụng.
- [ ] Các check khác không được miễn và các constraint theo scope đạt theo UI.
- [ ] Nếu Pure PP: match ít nhất một active theme và còn quota.
- [ ] Nếu tham gia thematic awards: description, tag và điều kiện theme đạt.
- [ ] Check Submission xác nhận eligibility PP; không tự kết luận chỉ từ headline metrics.

### 3.1. Đếm expression

- Operator lặp lại vẫn tính từng lần; `ts_backfill` và `group_backfill` không tính.
- Field lặp lại chỉ tính một lần.
- Grouping fields được loại khỏi phép đếm field: `country`, `industry`, `subindustry`, `currency`, `market`, `sector`, `exchange`.
- Không mặc định custom Group field được miễn. Không mặc định arithmetic, logical, vector operators được miễn; dùng operator count của platform nếu có.

Ví dụ minh họa (x là placeholder, không phải field thật): `rank(ts_mean(ts_mean(x,5),22))` có 3 operator calls và 1 unique field.

### 3.2. PP correlation

Chỉ xét tập PP của chính Consultant; Alpha từng được tag PP vẫn nằm trong tập correlation sau khi untag. Nếu vượt 0.5, tài liệu PP cho phép ngoại lệ Sharpe cao hơn 10% so với Alpha tương quan cao nhất. Cách xử lý đúng biên 0.5 chưa nhất quán giữa các bản tài liệu; dùng UI. [S2], [S3], [S5]

### 3.3. Các test được miễn rõ ràng

Fitness; IS Ladder; Production Correlation; Self-correlation với Alpha ngoài PP. Không suy ra rằng mọi test không được liệt kê đều được miễn. [S3]

## 4. Sub-universe và robustness

Với TOPXXX, công thức tham chiếu:

```text
Sharpe_sub >= 0.75 * sqrt(N_sub / N_alpha) * Sharpe_alpha
```

Một số non-TOPXXX dùng `Sharpe_sub >= ratio * Sharpe_alpha`:

| Scope | Ratio trong mirror Consultant |
|---|---:|
| ASI MINVOL1M | 0.295 |
| USA ILLIQUID_MINVOL1M | 0.41 |
| EUR ILLIQUID_MINVOL1M | 0.355 |

Không thay Sub-universe test bằng một lần simulate trên universe nhỏ hơn: platform có bước lọc instrument, neutralize và scale lại. Những ratio này cần kiểm tra lại khi scope thay đổi. [S1], [S4]

## 5. Regional / universe exceptions

### 5.1. Hard checks tham chiếu dành cho Consultant

| Region / scope | Regular D1 Sharpe | Regular D0 Sharpe | Additional checks / constraints |
|---|---:|---:|---|
| USA | > 1.58 | > 2.69 | Standard; universe-specific checks nếu áp dụng |
| EUR | > 1.58 | > 2.69 | Standard; universe-specific checks nếu áp dụng |
| ASI | > 1.58 | — | Robust retention 90%; Japan Robustness; Investability |
| CHN | ≥ 2.08 | ≥ 3.50 | Returns D1 ≥ 8%, D0 ≥ 12%; Fitness D1 ≥ 1.0, D0 ≥ 1.5; Robust retention 40% |
| GLB | > 1.58 | — | AMER, APAC, EMEA Sharpe mỗi vùng ≥ 1 |
| IND | > 1.58 | Theo availability | Turnover cap 40%; Robust Universe Sharpe ≥ 1; Max Trade optional |
| JPN | > 1.58 | Theo availability | Investability |
| HKG | > 1.58 | Theo availability | Investability; Max Trade ON theo tài liệu region |
| KOR | > 1.58 | Theo availability | Investability; Max Trade ON theo tài liệu region |
| AMR | > 1.58 | Theo availability | Chưa tìm thấy check riêng |
| GBR | > 1.58 | Theo availability | Standard theo tài liệu project |
| DEU | > 1.58 | Theo availability | Standard theo tài liệu project |

Không suy ra Delay 0 được hỗ trợ chỉ từ ngưỡng generic. Kiểm tra availability của region/universe/delay trên UI. GLB chỉ D1 theo tài liệu project. [S1], [S4], [S7], [P1]

### 5.2. Robust Universe, Japan và Sub-geography

- CHN: `Sharpe_robust >= 0.40 * Sharpe_original` **AND** `Returns_robust >= 0.40 * Returns_original`.
- ASI: `Sharpe_robust >= 0.90 * Sharpe_original` **AND** `Returns_robust >= 0.90 * Returns_original`.
- ASI Japan Robustness: Japan Sharpe ≥ 1. Hai check ASI được mô tả trong các tài liệu khác nhau; xác minh applicability đồng thời trên UI.
- IND: Robust Universe Sharpe ≥ 1 (ngưỡng tuyệt đối, không phải retention ratio). Maximum turnover 40%; kiểm tra đúng biên trên UI.
- GLB: AMER, APAC, EMEA Sharpe đều ≥ 1; không dùng aggregate Sharpe thay cho từng geography.

### 5.3. Investability và Max Trade

ASI, JPN, HKG, KOR: mirror mô tả `Max Trade = ON` **OR** `Investability-Constrained Sharpe > 0.70 * Original Sharpe`. Tuy nhiên tài liệu region HKG/KOR yêu cầu Max Trade ON khi simulate/submit. Chưa xác minh cách giải quyết conflict; ưu tiên ON cho HKG/KOR, không coi nhánh OFF là PASS chắc chắn. IND Max Trade optional theo tài liệu project.

### 5.4. Universe-specific rules

- TOPXXX: công thức Sub-universe ở mục 4.
- ASI MINVOL1M: ratio 0.295; USA ILLIQUID_MINVOL1M: 0.410; EUR ILLIQUID_MINVOL1M: 0.355.
- ILLIQUID_MINVOL1M: `AfterCostSharpe_illiquid50pct > 0.525 * AfterCostSharpe_original` theo mirror; kiểm tra comparator sát biên trên UI.

### 5.5. Research recommendations — không tự nâng thành hard checks

| Scope | Recommendation |
|---|---|
| HKG, KOR | Turnover < 30% nếu có thể |
| IND | Turnover < 20%, margin cao |
| EUR TOPCS1600 | Investability Sharpe > 0.8 hoặc Max Trade ON; rank robustness; large-cap performance |
| EUR TOP2500 | Kiểm tra thêm TOP800 |
| USA TOPSP500 | Liquidity và diversification |
| GLB TOPDIV3000 | Country exposure và geographic diversification |
| CHN TOP2000U | Robust Universe retention |

### 5.6. Regional checks cho Power Pool

| Check | Regular | PP |
|---|---|---|
| CHN-specific Sharpe, Returns | Bắt buộc | UNKNOWN override / exemption |
| CHN / ASI / IND Robust Universe | Bắt buộc nếu áp dụng | Bắt buộc nếu áp dụng |
| ASI Japan Robustness | Theo applicability | Chưa xác nhận miễn |
| Investability | Theo applicability | Chưa xác nhận miễn |
| GLB Sub-geography | Theo applicability | Chưa xác nhận miễn |
| IND turnover cap 40% | Bắt buộc | UNKNOWN override |
| After-cost Sharpe | Theo applicability | Chưa xác nhận miễn |
| Sub-universe | Bắt buộc | Bắt buộc |

PP base Sharpe ≥ 1.0 không tự động override regional rules. PP eligibility tại GBR/DEU chưa xác minh. Giữ UNKNOWN nếu thiếu evidence; dùng Check Submission và active theme để xác nhận route. [S1]–[S4], [S7]

**Conflict / UNKNOWN:** Tài liệu CHN trong project ghi Sharpe 2.07 / 3.49 thay vì 2.08 / 3.50 trong mirror. Dùng ngưỡng cao hơn làm screening bảo thủ, không khóa cutoff sát biên. Các điều kiện regional trên là tổng hợp research trước từ mirror và project, chưa được xác minh mới qua UI Consultant. Không coi recommendation là hard rule.

## 6. Pure PP, ATOM và phân loại chồng lấp

Gọi R = đạt Regular; P = đạt PP; A = đạt ATOM. Đây là các route eligibility, không phải cấp bậc chất lượng.

| R | P | A | Classification |
|---|---|---|---|
| Yes | No | No | Regular only |
| Yes | Yes | No | PP + Regular |
| No | Yes | No | Pure PP (cần theme/quota) |
| No | Yes | Yes | PP + ATOM |
| Yes | Yes | Yes | PP + ATOM + Regular |
| No | No | Yes | ATOM only |
| Yes | No | Yes | ATOM + Regular |
| No | No | No | Chưa đạt ba route này |

ATOM dùng fields từ một dataset (có miễn trừ grouping fields như trên), phải đạt regular IS tests và 2-year Sharpe test thay cho IS Ladder; không đồng nghĩa cứ một dataset là valid. `inst_pnl` tính là sử dụng pv1. File này không triển khai đầy đủ ATOM thresholds. [S4]

## 7. Điều kiện submit và thematic awards (tách khỏi metric eligibility)

- Pure PP phải match ít nhất một active theme. Theme có thể thêm yêu cầu về scope, dataset, robustness, neutralization; không hard-code danh sách theme hiện hành.
- PP + Regular / PP + ATOM có thể submit ngoài theme theo route tương ứng.
- Sau 3 tháng kể từ PP submission đầu tiên: tối đa 1 Pure PP/ngày và 10 Pure PP/tháng trong một scope theo cách phân scope của tài liệu thematic. Scope liệt kê: USA D0/D1, EUR D0/D1, ASI D1, GLB D1, OTHER (JPN, CHN, HKG, KOR, AMR, IND) D0/D1. Kiểm tra cách gộp quota trên UI.
- PP hybrid không tính vào hai quota Pure PP trên; vẫn phải tuân thủ giới hạn submission Consultant chung. Giai đoạn 3 tháng đầu cần xác nhận quota hiện hành (tài liệu tổng quan nêu giới hạn chung 4 Single Alpha/ngày).
- Awards: tối thiểu 5 Alpha được tag PP và match cùng theme vào cuối theme. Có thể dùng Alpha submit trước đó nếu vẫn đủ điều kiện. Không phải cần 5 Alpha mới mỗi tháng.
- Description phải tuân thủ quy tắc PP; dùng Idea và Rationale có nội dung thực. Ngưỡng 100 ký tự được nêu trong tổng hợp trước nhưng chưa xác minh lại nguồn chuyên biệt; kiểm tra UI trước khi coi là hard cutoff.
- Nếu có Test Period bị ẩn, mở Show test period trước khi submit theo mirror Consultant. Submission tests dùng toàn bộ IS, không chỉ Train/Test subset.

Nguồn: [S1]–[S3], [S5], [S6].

## 8. Runtime decision protocol cho project

```text
SIMULATION COMPLETE
  -> kiểm tra scope, Delay, region, universe, theme
  -> kiểm tra region trong phạm vi project
  -> kiểm tra performance + robustness + expression count
  -> áp dụng regional / universe checks ở mục 5 cho từng route
  -> đánh giá Regular route độc lập với PP route
  -> chạy correlation checks phù hợp từng route
  -> kiểm tra ATOM nếu cần xác định Pure PP
  -> kiểm tra quota / theme / description / settings
  -> Check Submission xác nhận route
  -> VALID_REGULAR / VALID_PP / VALID_BOTH / NOT_VALID / UNKNOWN
```

- UNKNOWN nếu thiếu check, PENDING, có mâu thuẫn cutoff hoặc chưa rõ region rule. Không biến UNKNOWN thành PASS.
- NOT_VALID chỉ dùng khi đã xác định không đạt các route đang xét, không đồng nghĩa hypothesis chết.
- Không dùng Sharpe/Fitness để suy ra correlation; không dùng số operator để suy ra robustness.
- Không tự ép signal pass bằng random tuning. VALID là eligibility, không phải bằng chứng economic mechanism hoặc OS quality.
- Sau submission thành công mới gọi SUBMITTED; không đồng nhất với VALID.

### Mẫu ghi nhận từng Alpha

```yaml
alpha_id:
region:
universe:
delay:
sharpe:
fitness:
returns:
turnover:
operator_count_effective:
unique_fields_effective:
weight_test:
bias_test:
sub_universe_test:
robust_universe_test:
regional_checks:
robust_sharpe_retention:
robust_returns_retention:
japan_robustness_sharpe:
investability_sharpe:
sub_geography_sharpe:
after_cost_sharpe_test:
max_trade:
is_ladder:
self_corr:
production_corr:
power_pool_corr:
correlation_exception_verified:
atom_eligible:
active_pp_theme:
quota_available:
description_valid:
regular_route: UNKNOWN
pp_route: UNKNOWN
submission_status: UNKNOWN
blockers:
source_version:
```

## 9. Nguồn và thứ tự ưu tiên

- [S1] Consultant Submission Tests — [đường dẫn BRAIN](https://platform.worldquantbrain.com/learn/documentation/consultant-information/consultant-submission-tests); [mirror tổng hợp](https://studylib.net/doc/28174684/wqb), phần Consultant Submission Tests, Max Trade và Test Period.
- [S2] [Power Pool Alphas — mirror](https://www.scribd.com/document/1069276969/Power-Pool-Alphas-WorldQuant-BRAIN).
- [S3] [Power Pool Thematic Eligibility — mirror](https://www.scribd.com/document/1069276843/Which-Alphas-are-eligible-for-Power-Pool-Alphas-Thematic-Competition-WorldQuant-BRAIN).
- [S4] [Alpha Submission — mirror](https://github.com/Lovevaishnav0820/brain-mcp-docs/blob/main/alpha-submission.md). Phần generic user thresholds không áp dụng cho Consultant; dùng phần special types và regional checks để tham chiếu.
- [S5] [Adding/removing PP Alpha — mirror](https://www.scribd.com/document/1069200911/How-Do-I-Add-or-Remove-Alphas-From-the-Power-Pool-WorldQuant-BRAIN).
- [S6] [Thematic competition overview — mirror](https://www.scribd.com/document/1069276838/Overview-of-Power-Pool-Alphas-Thematic-Competition-WorldQuant-BRAIN).
- [S7] [Consultant Submission Tests — GitHub mirror](https://github.com/Lovevaishnav0820/brain-mcp-docs/blob/main/consultant-submission-tests.md), tham chiếu regional checks.
- [P1] Tài liệu project đã cung cấp: China Alphas, India Alphas, HKG/KOR, Global Alphas, Sub-universe test. Đây là ghi chú project, không thay thế tài liệu Consultant hiện hành.

**Ưu tiên:** BRAIN Consultant UI/docs hiện hành > hành vi submission quan sát được > tài liệu legacy > public mirrors. Cập nhật file khi có screenshot/check result mới. Các bất nhất đã ghi ở mục 2, 3, 5 và 7; không tự hòa giải bằng phỏng đoán.
