# Khái niệm SuperAlpha, mô hình dữ liệu và vòng đời

Mục lục: [README.md](README.md) · [selection-variables.md](selection-variables.md) · [selection-syntax.md](selection-syntax.md) · [combo-data.md](combo-data.md) · [combo-recipes.md](combo-recipes.md) · [operators.md](operators.md) · [api-contract.md](api-contract.md) · [research-protocol.md](research-protocol.md) · [project-status.md](project-status.md)

Nguồn: [`WorldQuant_BRAIN_SuperAlpha_Reference.md`](../../WorldQuant_BRAIN_SuperAlpha_Reference.md) §1 (`39-72`), §2 (`74-100`), §10 (`701-751`), §11 (`753-804`). Mức tin cậy: `MIRROR` cho mô hình/lifecycle, `LEGACY` cho mốc Genius và ngưỡng submission, `RESEARCH` cho công thức khái niệm.

## 1. Định nghĩa

SuperAlpha là **ensemble ở tầng Alpha** `[MIRROR]`: một tập Alpha thành phần được lựa chọn, sau đó kết hợp tín hiệu đã scale bằng trọng số thay đổi theo ngày. Không nhầm với Regular Alpha (expression trực tiếp từ data field) hay một Regular expression ghép nhiều biểu thức.

```text
Eligible submitted Alpha pool
  -> Selection expression: scalar score / component
  -> Selection Handling + sort descending + Selection Limit
  -> operator resource constraint
  -> selected components
  -> component evaluation trên SuperAlpha universe / activation
  -> Combo expression: daily score / component
  -> scaled component signals combined
  -> final portfolio settings / risk processing
  -> SuperAlpha PnL, checks, submit, OS
```

Payload API: `type = "SUPER"` với `selection` + `combo` thay `regular`, thêm `selectionHandling` / `selectionLimit` vào `settings` ([`ace_lib.py:294-304`](../ACE_API__Gold_/ace_lib.py#L294-L304); chi tiết [api-contract.md](api-contract.md)).

Công thức khái niệm \([RESEARCH]\):

$$s_{t,i}=\sum_{j=1}^{A}w_{t,j}\,\tilde a_{j,t,i}$$

$\tilde a$ là component đã scale, $w$ do Combo sinh. Exact normalization, xử lý trọng số âm / all-zero / NaN và thứ tự áp dụng portfolio **không tự giả định** vượt quá nguồn. Không đồng nhất PnL tổng hợp với trung bình PnL thành phần khi đổi universe, neutralization hoặc ràng buộc thực thi.

## 2. Mô hình tensor

Ký hiệu: $A$ = số Alpha đã chọn, $D$ = số ngày, $I$ = số instrument, $S$ = số statistic.

| Object | Shape | Ý nghĩa |
|---|---|---|
| Single Alpha | $D \times I$ | Mỗi ngày, mỗi instrument một signal |
| Selection score | $A$ | Mỗi component một số quyết định chọn/không chọn |
| `alpha` trong Combo | $A \times D \times I$ | Tensor tín hiệu component |
| `generate_stats(alpha)` | $S \times D \times A$ | Object chứa chuỗi thống kê theo component |
| `stats.returns` | $D \times A$ | Một statistic matrix |
| `self_corr(stats.returns,K)` | $D \times A \times A$ | Rolling correlation tensor |
| `reduce_max(corr)` | $D \times A \times 1$ | Giảm chiều cuối; có thể làm score mỗi component |
| Combo output | $D \times A$ | Daily component weights |
| Combined signal | $D \times I$ | Tín hiệu cổ phiếu tổng hợp |

## 3. Quyền truy cập và eligibility

**Eligible pool `[MIRROR]`:** Alpha đã **submit** và đang `ACTIVE`, cùng **language / instrument type / region / delay** với SuperAlpha. Universe gốc của component **không bắt buộc** trùng universe SuperAlpha.

**Genius `[LEGACY]`** — snapshot công khai cũ, **không dùng làm rule**: mốc 100 Alpha submissions; pool mở rộng theo cấp bậc Gold (own), Expert (+ university), Master (+ country), Grand Master (+ global); quota một SuperAlpha/ngày và quyền submit từ pool mở rộng gắn với số lần submit SuperAlpha từ pool riêng. Đã có phản hồi cộng đồng 2026 về tài khoản >100 Alpha vẫn không có quyền chạy `SUPER` → **không suy quyền từ số Alpha, không hardcode mốc/quota**. Không dùng `author_*` để tự cấp quyền đọc Alpha người khác, không bypass persona/biometrics.

**Năm đại lượng phải phân biệt:** số Alpha đã submit · số ACTIVE eligible · `selectionLimit` · số component thực sự được chọn · quota submission. Chưa xác minh SuperAlpha khác có làm component được không, cũng như pool switching key hiện hành.

## 4. Tạo trên UI (tham chiếu quy trình `[MIRROR]`)

1. Simulate → `+` → `New SuperAlpha Simulation` (nếu được cấp quyền).
2. Chọn scope, Selection Handling, Selection Limit, pool (nếu có).
3. Nhập Selection → `Run Selection` → kiểm tra `View All` (bảng preview chỉ hiện nhóm đầu).
4. Nhập Combo, bắt đầu từ `1`.
5. Chọn universe, neutralization, decay, truncation, activation và settings còn lại.
6. Simulate → kiểm tra selected components thực tế, warning, PnL so equal-weight benchmark.
7. Kiểm tra IS/TEST, OS activation, investability, submission checks.
8. Điền riêng **Selection description** và **Combo description**; submit khi đủ điều kiện.

## 5. Settings và Component Activation

Bảng đầy đủ 17 setting tại reference §10.1 (`703-725`). Nhóm quyết định cho SuperAlpha:

| Nhóm | Setting | Tác động |
|---|---|---|
| Định danh scope | `type: SUPER`, `language`, `instrumentType`, `region`, `delay` | Compatibility của component |
| Selection | `selectionHandling`, `selectionLimit` | Lọc score và giới hạn số component |
| Portfólio cuối | `universe`, `neutralization`, `decay`, `truncation` | Áp lên **tất cả component** khi chạy SuperAlpha / lên combined signal |
| Context Combo | `pasteurization`, `nanHandling`, `unitHandling` | Component original giữ nguyên theo docs |
| Khác | `testPeriod`, `maxTrade`, `visualization`, `componentActivation`, pool | `componentActivation` và pool **chưa rõ API key** |

`universe` của SuperAlpha áp khi re-evaluate component; `universe == "TOP1000"` trong Selection là **metadata gốc** của component, không phải universe cuối. Không assume thứ tự chính xác của final transforms, cũng không khẳng định behavior đầy đủ của neutralization/decay/truncation gốc trên component.

### Component Activation `[MIRROR]`

Snapshot Overview mô tả IS rolling window khoảng **10 năm**, dịch **2–3 lần/năm**; OS của component bắt đầu sau IS tại lần submit. **Không hardcode calendar dates.**

- **IS mode:** component đóng góp từ IS start — nhiều lịch sử nhưng double overfitting.
- **OS mode:** mỗi component chỉ active từ OS start riêng → lịch sử ngắn hơn, active count thay đổi theo ngày.
- `os_start_date` trong Selection chỉ lọc cohort, **không thay thế daily activation**. Hai component có OS date khác nhau vẫn lẫn IS/OS nếu chọn IS activation.
- **Component OS ≠ SuperAlpha OOS**: nếu Selection/Combo tune trên cùng dữ liệu OS thì đã dùng nó làm training. Cần holdout riêng hoặc prospective test sau freeze.
- `testPeriod` chỉ là holdout cuối IS nếu thật sự không tune trên đó; **không đồng nghĩa** `Component Activation = OS`.
- Không tự fill 0 cho giai đoạn chưa active; kiểm tra early active count, warm-up và missing statistic.

```text
Calendar time  ──────────────────────────────>
Alpha A        IS history | OS A ───────────>
Alpha B        IS history ──────| OS B ──────>
OS activation             A only | A + B
```

**Region notes (§10.3):** GLB gợi ý `COUNTRY`, Max Trade, component đa dạng, thử `TOP3000` rồi validate `MINVOL1M`; `in(datafields,"country")` chỉ chứng minh field được dùng, không chứng minh neutralize country (`neutralization == "COUNTRY"` mới kiểm tra setting gốc). Không giả định combine trực tiếp Alpha USA/EUR trái region gate. CHN/ASI/IND/JPN/HKG/KOR/EUR/USA có execution rules và thresholds riêng — đọc check của chính SuperAlpha.

## 6. Kết quả, submission, scoring `[MIRROR / LEGACY]`

- UI Results (§11.1) cho xem selected list trước/sau simulation; benchmark là **equal-weight trên cùng component set**. So Sharpe, Returns, Fitness, Drawdown, Margin, Turnover và robustness, không chỉ PnL cuối kỳ. Hai description là bắt buộc riêng.
- **Ngưỡng submission `[LEGACY, chưa certified current]`**: mirror Consultant tests ghi SuperAlpha dùng nhóm test Alpha, ngoại trừ final turnover **2% ≤ turnover < 40%**. Bảng legacy Non-CHN D1/D0: Sharpe >1.58 / >2.69, Fitness >1.0 / >1.5, weight concentration <10% mỗi instrument, SelfCorr <0.7 (hoặc Sharpe cải thiện ≥10%), ProdCorr, sub-universe, IS Ladder, Bias. CHN: D1 Sharpe ≥2.08, Returns ≥8%, Fitness ≥1; D0 Sharpe ≥3.5, Returns ≥12%, Fitness ≥1.5. IS Ladder legacy 2–10 năm: D1 2.38→1.59, D0 3.96→2.69. **Không reimplement validator từ các số cũ**; đọc `limit` thật từ BRAIN, chỉ `PASS` là có thẩm quyền.
- **Scoring/payments/Genius:** SuperAlpha là loại submission khác REGULAR; legacy criteria tính cả hai vào số lượng, combined performance, pyramid diversity. **Không có bằng chứng** công thức payment, allocation, điểm hay quota 2027; không suy ra SuperAlpha trả gấp N lần Regular.

## 7. Checklist thực tế trước khi chốt một ứng viên (§11.4)

- [ ] Selected components có dữ liệu và pool hợp lệ; không bị resource truncation bất ngờ.
- [ ] Output hợp lệ, long/short count đủ, temporal coverage tốt.
- [ ] No look-ahead / bias; timing Combo đã hiểu.
- [ ] Turnover và margin phù hợp; investability / Max Trade nếu yêu cầu.
- [ ] Sharpe, Fitness, IS Ladder, sub-universe, regional tests theo actual result.
- [ ] SelfCorr/ProdCorr đạt yêu cầu và không quá trùng SuperAlpha đã submit.
- [ ] OS activation và holdout độc lập; không chỉ nhìn full IS.
- [ ] Selection description + Combo description giải thích có căn cứ.
- [ ] Permission, quota, pool entitlement, submission checks đều xác nhận.
