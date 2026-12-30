# Mode `spa-regular` — alpha thứ cấp trộn từ kho `SPAlphas/`

**Trạng thái: đã triển khai và đã kiểm chứng offline (2026-12-11).** Tài liệu này là nguồn duy nhất cho **mode thứ tư** của một run. Kho mà nó đọc: [`spa-store.md`](spa-store.md). Gate mà nó chấm: [`../research/methodology/candidate-gate.md`](../../research/methodology/candidate-gate.md). Code: `Functions/generation/secondary.py` (`SecondaryExpressionBuilder`), `main.py` (`RunLogic.spa_scope`), `Functions/pipeline.py`, `Functions/submit/spa_store.py` (`spa_pool`).

## 1. Mode này làm gì

Ba mode kia **rút field từ catalog rồi dựng** một biểu thức mới. `spa-regular` không rút gì cả: nó lấy **hai alpha đã đo** của cùng một scope trong `SPAlphas/` và **trộn** chúng bằng một template kèm một weight.

Vì sao đáng làm: hai leg đều đã vượt bar SPA của platform, nên phần duy nhất còn chưa biết là **cách kết hợp chúng**. Một phép trộn tốn hai operator trên hai leg đã dựng sẵn, nên ngân sách operator của mode không bao giờ là ràng buộc (khác `theme-regular`, nơi ngân sách là toàn bộ vấn đề).

## 2. Bốn ràng buộc, và lý do của từng cái

| Ràng buộc | Giá trị | Lý do |
|---|---|---|
| Sàn của bảng | `SPA_MIN_LEGS = 9` dòng | Hai leg là một **cặp**. 8 dòng chỉ cho 28 cặp, ít hơn số slot một run tiêu, nên run sẽ đo lại gần như cùng vài blend. 9 dòng cho 36 cặp. |
| Sàn của sổ | `COUNT_FLOOR = 250` mỗi phía | Một leg chỉ có một phía, hoặc quá mỏng, sẽ được trộn vào **mọi** alpha dựng từ nó. |
| Cân bằng sổ | `SPA_BALANCE_BAND = (0.8, 1.2)` | Tỉ lệ `long/short` lệch ngoài dải này nghĩa là leg đang bet một chiều; trộn hai leg như vậy không tạo ra alpha hai chiều. |
| Scope | **pin một scope cho cả run** | Platform khoá `(region, delay)` của một batch, và chỉ số hàng là handle để replay một blend. Run rút scope theo từng alpha sẽ chẻ batch và trỏ sang bảng khác. |
| Không ghi ngược vào kho | `spa_store.append` bị bỏ qua | Alpha thứ cấp là blend của những gì kho đã có. Ghi lại thì run sau trộn một blend của một blend. |
| Không ghi ledger | `_write_ledger` trả về sớm | Alpha không rút từ field, nên nó không dạy được gì về dataset. Arm của nó là `secondary`, và cache chỉ học từ nhánh `uniform`. |

`SPA_MIN_LEGS = 9` **không** phải `SPA_COUNT_MIN = 5`: cái thứ nhất là sàn để được **tiêu thụ** (do mode này đặt), cái thứ hai là ngưỡng "bảng đã đủ dùng" mà `count.txt` tự ghi (do kho đặt). Một bảng 6 dòng được coi là đủ với kho nhưng vẫn bị `spa-regular` từ chối.

`COUNT_FLOOR = 250` **không** phải `SPA_MIN_LEGS`: cái thứ nhất là hình dạng của **một** alpha (mỗi phía ít nhất 250 mã), cái thứ hai là số **dòng** của một bảng. Một alpha vi phạm `COUNT_FLOOR` không vào được kho, nên nó cũng không thể trở thành một leg — nhưng nó cũng không phải candidate của **bất kỳ** mode nào (xem `Docs/system/submit/submit-pipeline.md`).

Hai tiêu chí của kho **không** được lưu thành cột: bảng vẫn giữ ba file `sharpe.dat` / `fitness.dat` / `expression.txt`. Hệ quả: các dòng đã lưu trước khi hai tiêu chí này ra đời **không** bị dọn lại — muốn prune phải đo lại từng alpha trên platform, vì kho không giữ `longCount`/`shortCount`.

## 3. Knob

`MODE=spa-regular` (`spa_regular` là alias).

| Nhóm knob | Hành vi |
|---|---|
| `THEME_FIELD`, `SUB_CATEGORY`, `DATASET` | **bị xoá rỗng** — alpha không đọc field nào của catalog |
| `REGION`, `DELAY`, `UNIVERSE` | **giữ nguyên**, và là pool để rút scope (xem §4) |
| `NEUTRALIZATION` | **giữ nguyên** — đây là setting của phép đo, không phải filter của một lần rút |
| `FIELD_COUNTS` | **ép về `(1,)`**; khai báo lớn hơn bị từ chối: `FIELD_COUNTS must be between 1 and 1 for MODE=spa-regular` |
| `SIM_MODE` | như mọi mode; mặc định `multi` |

## 4. Rút scope: một lần cho cả run

`RunLogic.spa_scope` gọi `spa_pool(REGION, DELAY, UNIVERSE)` — pool của **store**, không phải của catalog. Một scope đủ điều kiện khi: platform phục vụ nó (`config/scopes.yaml`), ba knob scope giữ nó, **và** bảng của nó có ít nhất 9 dòng.

- Còn đúng một scope ⇒ dùng nó.
- Còn nhiều ⇒ rút đều một cái.
- Không còn cái nào ⇒ `raise ValueError` với thông báo ba nhóm, liệt kê riêng: scope **chưa có bảng**, scope **dưới sàn**, và scope **đang dùng được**.

```
No scope left for MODE=spa-regular: REGION=['CHN'], DELAY=[0] select no scope of
the store with at least SPA_MIN_LEGS=9 measured alphas. Not stored yet: CHN_0_TOP2000U.
```

Watcher của mailbox gọi **cùng** hàm (`TriggerKnobs.validate_scope_pool`) nên mail bị từ chối **trước khi** run tiêu một login — cùng nguyên tắc với `scope_pool_error` của ba mode kia.

Scope được chốt **trước bước catalog** (`Functions/pipeline.py`), và ba knob scope được thu về đúng scope đó: run này không đọc field, nên để nguyên thì bước catalog sẽ tải về mọi region operator đã nêu.

## 5. Hai mươi template

Một template là một **hình dạng** (shape) nhân với một **gia số** (gate factor): `5 × 4 = 20`.

- **4 gia số** (`G`), mỗi cái là hệ số dương trong `[1, 2]` nên không bao giờ cắt 0:
  - `A` = `add(1, ts_rank(reverse(returns), d))`
  - `B` = `add(1, rank(reverse(returns)))`
  - `C` = `add(1, ts_rank(cap, d))`
  - `D` = `add(1, rank(cap))`

  `d` rút đều từ `[60, 252]`. `returns` và `cap` là field MATRIX của catalog (dataset Earnings Quality Model ở ASI). `-returns` render thành `reverse(returns)` vì không biểu thức lưu trữ nào mang literal âm.

- **5 hình dạng**, `L1`/`L2` là hai leg đã qua `_leg`:

| Hình | Biểu thức | Weight |
|---|---|---|
| `T1` | `add(L1, w * G * L2)` | `[0.4, 2.5]` |
| `T2` | `multiply(L1, add(w * G, L2))` | `[1, 2]` |
| `T3` | `multiply(add(w * G, L1), L2)` | `[1, 2]` |
| `T4` | `add(L1, signed_power(G * L2, w))` | `[0.2, 0.85]` |
| `T5` | `add(G * L1, subtract(2, G) * L2)` | không có — `G` và `2 - G` là hệ số |

Tên template là `<shape>_<gate>` (`T2_C` = hình `T2`, gia số `C`), và `build` tách nó bằng `name.split("_", 1)`.

Các dải không phủ hết trục một cách tuỳ tiện:

- `w = 0` trên một phép cộng là **đúng leg 1** (corr 1.0000 đo được), nên mọi dải đều tránh 0.
- Quá 2.5 thì blend bám theo leg 2 (corr 0.96 đo được) — không còn là blend của hai leg nữa.
- `T2`/`T3` giữ `w ≥ 1` vì shift nhỏ so với leg trong `[-1, 1]` để leg đẩy gate **qua 0**, đổi dấu vị thế theo từng mã và phá thứ tự mà leg mang.
- `T4` dừng ở 0.85 vì 1.0 là identity, và trên 0.9 là một phép cộng thuần trong sai số đo (corr 0.9998).
- `T5` không có weight vì `G ∈ [1, 2]` ⇒ `2 - G ∈ [0, 1]`, cả hai hệ số đều không âm.

Trên bốn tổ hợp dấu của hai leg, **không hai hình dạng nào** cho cùng thứ tự cross-section (đo).

## 6. Một leg

`_leg(row)`:

1. Nếu biểu thức của leg **chưa** ở thang so sánh được (ngoài `BOUNDED`: `rank`, `group_rank`, `zscore`, `group_zscore`, `ts_zscore`, `ts_rank`, `ts_scale`, `group_scale`, `quantile`, `scale`) thì bọc `rank(...)`. Không bọc thì tham số trộn hai đơn vị khác nhau thay vì hai tín hiệu — đo trên 95 dòng ASI, 81 dòng trả giá trị thô và không cặp nào có cả hai leg đã chuẩn hoá.
2. Nếu sharpe của leg **âm** thì bọc `reverse(...)`, để hai số hạng cùng dấu lợi nhuận.

`rank` đứng **trước** `reverse`: leg phải không âm trước khi bị đảo dấu, vì `signed_power` sống được với cơ số âm nhưng `power` thì không.

Bọc `reverse` **không bao giờ chạy ở CHN**: kho chỉ giữ alpha CHN có sharpe **có dấu** vượt bar (`const.spa_qualifies`), nên mọi leg CHN trong bảng đã dương.

## 7. Profile: có `levels`, không có `tree`

- **Không `tree`.** Alpha không rút từ field nên `ExpressionBuilder.replicate` không có gì để replay. `main.py` bỏ qua phép kiểm "bản dựng lại bằng bản gốc" khi profile không mang `tree` — không phải vì nghi ngờ alpha, mà vì không có bản dựng thứ hai.
- **Có `levels`**, dựng bằng cách parse chính text sẽ được đo chứ không từ một cây không tồn tại. Đây là key mà `operator_facts` đọc; thiếu nó thì mô tả deterministic của mọi blend nói alpha "không dùng operator nào bảng operator mô tả" — sai, và sai **im lặng** vì câu vẫn đọc được.
- **`arm = "secondary"`**, không phải `uniform`, để cache của cơ chế evolve không nhận nó.

Ba setting đo (`decay`, `neutralization`, `truncation`) rút bằng **chính** các phương thức của `ExpressionBuilder`, nên một alpha thứ cấp được đo với cùng phân phối như alpha sơ cấp. `NEUTRALIZATION` của run được truyền vào builder, nên knob đó vẫn ép được.

## 8. Đường đi và file kết quả

Verdict giống hệt `regular` (mode thuộc `PLATFORM_THRESHOLD_MODES`): ngưỡng `LOW_SHARPE` của platform, theo region và delay, **sau** cổng hình dạng sổ (`count_below_floor`, xem `Docs/system/submit/submit-pipeline.md`). Alpha là ứng viên vào **nhánh riêng của mode**:

| Delay | Nhánh |
|---|---|
| 0 | `spa_regular_potential_D0.csv` |
| 1 | `spa_regular_potential_D1.csv` |
| mọi | `fail_alphas.csv` khi không đạt |

`FIELD_COUNTS=(1,)` nên tổng alpha `= ALPHA_COUNT`; mode vẫn đi đường `multi` và tổng được nâng lên bội số của kích thước batch như `theme` (10 alpha/batch, 4 với GLB).

Một lần rút không lặp lại một alpha: `_pair` lấy hai chỉ số hàng **khác nhau** trong bảng, và bảng chỉ chứa một hàng cho mỗi expression.

## 9. Bốn cột recipe trong CSV

Bốn cột được **append cuối** `METRICS_CSV_COLUMNS` (không chèn giữa — file cũ trên đĩa đọc theo tên cột), để lại một blend replay được:

| Cột | Nội dung |
|---|---|
| `template` | tên template, ví dụ `T2_C` |
| `weight` | weight template đã rút |
| `leg_rows` | hai chỉ số hàng, cách nhau `;` — ví dụ `3;9` |
| `leg_sharpe` | sharpe của hai hàng đó, cách nhau `;` |

Cặp dùng `;` chứ không `,`: dấu phẩy sẽ bị reader không quote đọc thành ranh giới cột. Mọi mode khác để bốn cột này **rỗng** — giá trị `None` ghi xuống `csv.writer` sẽ thành chuỗi `"None"`, nên `save_results` chuyển nó thành chuỗi rỗng trước khi ghi.

Chỉ số hàng là handle ổn định vì bảng chỉ **append**: một hàng đã ghi không bao giờ đổi vị trí.

## 10. Kiểm chứng

`tests/test_spa_regular.py` (27 test): knob của mode, sàn và ba nhóm lý do của pool, guard không ghi ngược (đọc source của `_process_completed` và `_write_ledger`), năm template đều mang recipe, leg âm bị `reverse`, profile không có `tree` nhưng có `levels`, arm là `secondary`, và bốn cột CSV (rỗng với mode khác).

Toàn bộ chạy offline: mock platform trong `tests/mock_brain.py`, không tốn login và không tốn slot. Một request đầy đủ đi qua dispatcher thật đã xác nhận dòng rơi đúng `spa_regular_potential_D1.csv`, `SPAlphas/` **không tăng**, và không có file ledger nào được tạo.
