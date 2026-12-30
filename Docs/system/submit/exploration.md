# Exploration — trải đều draw bằng Shuffled Cycle

**Trạng thái: đã triển khai (2026-12-17).** Code: `ShuffledCycle` và `ExpressionBuilder.EXPLORATION_SHARE` ở [`Functions/generation/expression_builder.py`](../../../Functions/generation/expression_builder.py), vòng của blend ở [`Functions/generation/secondary.py`](../../../Functions/generation/secondary.py) (`SecondaryExpressionBuilder`).

Tài liệu này mô tả **phương pháp** và **hai mode đang dùng nó**. Draw có trọng số của cơ chế evolve nằm ở [`../research/concept/evolve-field-attribution.md`](../../research/concept/generation/evolve-field-attribution.md); mode `spa-regular` nói chung ở [`spa-regular.md`](spa-regular.md).

## 1. Vấn đề

Một run rút field hoàn toàn ngẫu nhiên thì mỗi dataset của scope có cùng xác suất được chọn ở **mỗi lần rút**, nhưng không có gì bảo đảm nó được chọn **ít nhất một lần** trong cả run. Hai hệ quả:

- Dataset lớn chiếm phần lớn draw, dataset hiếm có khi cả run không thấy mặt.
- Run có thể đo đi đo lại cùng một vùng của không gian, nhất là khi số alpha của run nhỏ so với số dataset.

## 2. Phương pháp: Shuffled Cycle

Tên: **Generalized Random Tessellation Stratified** sampling (GRTS) — cụ thể là hình thức rời rạc của nó, ở đây gọi là **Shuffled Cycle** (vòng xáo không lặp), lớp `ShuffledCycle`. GRTS chia không gian mẫu thành các ô phân cấp (tessellation), rồi rút mẫu đều trong từng ô, nên một tập hữu hạn được phủ đều thay vì rút độc lập từng lần như mẫu ngẫu nhiên thường. Khi danh sách item đã hữu hạn (id dataset, dòng của bảng SPA), hình thức đó rút gọn thành round-robin trên một hoán vị ngẫu nhiên: mỗi item một lần trước khi lặp.

Cách chạy trên một tập item:

1. Xáo ngẫu nhiên tập item thành một hoán vị.
2. Phát lần lượt theo hoán vị đó: mỗi item đúng một lần.
3. Hết vòng: xáo lại từ đầu, phát vòng mới.

Tính chất:

- **Không lặp trong một vòng**: n item ⇒ n lần phát phủ đủ cả tập.
- **Không thiên vị giữa các vòng**: mỗi vòng xáo lại, nên item không giữ vị trí thuận lợi qua các vòng.
- **Tập đổi giữa hai lần phát vẫn chạy được**: item đã mất khỏi tập bị bỏ khỏi vòng đang chạy, item mới được nối vào cuối vòng. Không có bước "reset vì tập đổi".

Nhớ cỡ **một chỉ số** (vị trí trong vòng) cộng danh sách thứ tự của vòng, không nhớ các tổ hợp đã phát. Đó là lý do nó rẻ và không phình theo thời gian run.

## 3. Hai mode đang dùng

| Mode | Dùng ở đâu | Tỉ lệ | Hằng số |
|---|---|---|---|
| `regular` | 6 tầng của draw: region → delay → universe → category → subcategory → dataset | 20% alpha | `EXPLORATION_SHARE = 0.2` |
| `spa-regular` | Vòng chọn leg (dòng của bảng SPA) và vòng chọn template | Toàn bộ vòng tương ứng | không có hằng số tỉ lệ |

Hai mode dùng **cùng cơ chế**, khác nhau ở chỗ đặt: `regular` đặt nó lên draw field, `spa-regular` đặt nó lên hai draw của blend.

## 4. Mode `regular`

Alpha của mode này được rút theo một trong hai arm, mỗi alpha đúng một arm (`ExpressionBuilder.draw_arm`, drawn once per alpha):

| Arm | Tỉ lệ đo được | Cách rút | Dạy cache? |
|---|---|---|---|
| `uniform` | 80.06% | đều ngẫu nhiên ở mọi tầng | **có** |
| `exploration` | 19.94% | Shuffled Cycle ở mọi tầng | không |
| `weighted` | 0% | — (không rút ở mode này) | không |

Số đo: 100 000 lần gọi `draw_arm` với `mode="regular"` (2026-12-17).

Vì sao giữ 20% làm phần "xáo": cache của draw chỉ học từ arm `uniform` (xem `SubmitDispatcher._update_cache` và `WeightCache.rebuild_from_ledger`). Arm `exploration` là lựa chọn của cơ chế, không phải mẫu trung thực, nên nó không dạy gì. Nếu 100% là exploration thì bảng điểm đứng yên.

Thứ tự quyết định của một lần rút, `coin` rút 0–99:

- `coin < 20` ⇒ `exploration`
- `20 ≤ coin < 100` ⇒ `uniform`

Các mode khác không đổi: `theme` và `theme-regular` 100% `weighted`; mode không tên 100% `uniform`.

## 5. Mode `spa-regular`

Mode này không rút field, nó trộn hai leg đã đo thành một blend. Hai draw được đặt lên vòng:

- **Leg**: `_pair` lấy hai index liên tiếp từ một vòng duy nhất trên các dòng của bảng. Mỗi dòng được dùng trước khi có dòng bị dùng lại. Nếu index thứ hai trùng index thứ nhất, lấy tiếp cái kế tiếp.
- **Template**: một vòng trên toàn bộ template, mỗi template một lần trước khi lặp lại.

Không có tỉ lệ ở đây: vòng là cách duy nhất chọn leg và template, không phải một phần của draw. Cũng **không lưu** danh sách cặp đã ghép và **không loại** cặp trùng theo nội dung expression. Giới hạn duy nhất là kích thước bảng: n dòng cho n(n-1)/2 cặp index khác nhau, và vòng quay lại sau khi hết tập.

Arm của blend là `secondary`, nên blend không bao giờ dạy cache.

## 6. Những gì phương pháp này không làm

- Không phải quasi-random đều liên tục (Halton, Sobol): những chuỗi đó dành cho không gian liên tục; áp lên tập hữu hạn rời rạc như id dataset thì mất tính chất đều. GRTS là họ đúng cho tập rời rạc, và hình thức dùng ở đây là bản rút gọn của nó (xem §2).
- Không cân theo trọng số: nó phủ đều, không ưu tiên dataset tốt hơn.
- Không thay draw có trọng số của `theme` / `theme-regular`.
- Không nhớ lịch sử dài hạn: chỉ giữ vị trí vòng trong bộ nhớ của process.

## 7. Kiểm thử

- `tests/test_evolve_ledger.py`: tỉ lệ arm của `regular`, vòng phủ đủ một tầng rồi lặp, và arm `uniform` không đụng vào vòng.
- `tests/test_spa_regular.py`: blend chạy được với template chỉ định và với template rút từ vòng.
- Chạy 2026-12-17: `test_evolve_ledger`, `test_spa_regular`, `test_entropy_streams`, `test_random_samplers`, `test_alpha_worker_retry` — 209 passed.
