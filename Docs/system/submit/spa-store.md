# SPA store — `SPAlphas/`

Kho lưu các alpha đã đo đạt ngưỡng SPA, tách theo `region × delay × universe`,
độc lập với verdict của mode. Code: `Functions/submit/spa_store.py` (`SpaStore`),
hằng số và bộ lọc: `Functions/constants.py` (`SPA_DIR`, `spa_qualifies`).

Kho có hai người đọc. Mode `spa-regular` **tiêu thụ** nó: mỗi alpha của mode đó
là một blend của hai hàng trong một bảng (xem [`spa-regular.md`](spa-regular.md)),
nên bảng phải đủ `SPA_MIN_LEGS = 9` dòng mới được dùng. Và người vận hành
**tra cứu** nó theo scope. Cả hai đều đọc qua chỉ số hàng, nên bảng chỉ được
append và mỗi expression chỉ có đúng một hàng.

## Vì sao có kho này

Verdict của mode (`theme` / `regular` / `theme-regular`) quyết định alpha có
phải ứng viên submit của mode hay không. SPA là một tiêu chí **khác, song
song**: alpha đạt SPA nhưng bị mode loại vẫn được giữ lại trong `SPAlphas/`,
và alpha đạt mode nhưng không đạt SPA thì không vào kho. Kho này là bản sao
để tra cứu nhanh theo scope, không thay thế `results/` — file nguồn trong
`results/` vẫn giữ nguyên.

## Điều kiện SPA

Ngưỡng khác nhau theo `delay`. Ngoài CHN so sánh trên giá trị tuyệt đối.

Delay 1 (`SPA_SHARPE_STRONG` / `SPA_SHARPE_WITH_FITNESS` / `SPA_FITNESS_MIN`):

- `abs(sharpe) > 1.3`, hoặc
- `abs(sharpe) > 1.0` **và** `abs(fitness) > 1.0`.

Delay 0 (`SPA_*_DELAY0`), cao hơn delay 1:

- `abs(sharpe) > 1.7`, hoặc
- `abs(sharpe) > 1.3` **và** `abs(fitness) > 1.3`.

Riêng CHN (thuộc `SIGNED_REWARD_REGIONS`) so sánh trên giá trị **có dấu**, với
ngưỡng cao hơn. Delay 1 (`SPA_*_BY_REGION = {"CHN": ...}`): `sharpe > 1.9`, hoặc
`sharpe > 1.6` **và** `fitness > 1.0` (`SPA_FITNESS_MIN_BY_REGION`). Delay 0
(`SPA_*_DELAY0_BY_REGION`): `sharpe > 2.5`, hoặc `sharpe > 2.2` **và**
`fitness > 1.5`.

Lý do: alpha CHN sai dấu không thể đảo dấu để trade chiều ngược, nên một alpha
lỗ không đạt, cùng quy ước với `clears_threshold`. Đây là lựa chọn của project,
không phải ngưỡng của platform. Số phải hữu hạn
(`math.isfinite`); fitness thiếu/`NaN` chỉ làm nhánh thứ hai không đạt, nhánh
thứ nhất vẫn xét độc lập. Dấu của sharpe/fitness được giữ nguyên khi lưu.

## Cấu trúc trên đĩa

Mỗi bảng là một thư mục `{region}_{delay}_{universe}` trong `SPA_DIR`
(mặc định `SPAlphas/`, đổi được bằng `BRAIN_SPA_DIR`), gồm đúng ba file
thẳng hàng theo chỉ số hàng `i`:

| File | Nội dung |
|---|---|
| `sharpe.dat` | mmap `float64` little-endian, 8 byte/row |
| `fitness.dat` | mmap `float64` little-endian, 8 byte/row |
| `expression.txt` | một dòng = một expression gốc, không qua LLM |
| `count.txt` | một dòng `số-thật;5;TRUE/FALSE` — ngăn cách bằng `;`: số expression thật, ngưỡng tối thiểu (`SPA_COUNT_MIN`), đã thỏa chưa (`TRUE` khi số thật `>= 5`). Ghi lại sau mỗi lần append |

Hàng `i` của ba file dữ liệu là cùng một alpha. `count.txt` không phải dữ liệu alpha: nó được viết lại sau mỗi lần append (kể cả khi mở lại bảng cũ) dưới dạng một dòng `số-thật;SPA_COUNT_MIN;TRUE/FALSE` — bảng có 2 expression ghi `2;5;FALSE`, bảng có từ 5 expression trở lên ghi `TRUE`. Không lưu `alpha_id`, không lưu thêm
cột nào. Nếu platform không đo được fitness (`None`) mà alpha đạt SPA qua
nhánh mạnh, fitness lưu `0.0` để cột vẫn đủ số và thẳng hàng.

## Đường đi của một alpha

1. Dispatcher đo metrics (`fetch_alpha` trong `_process_completed`).
2. Metrics hỏng (sharpe `NaN`/vô hạn hoặc turnover `None`) → nhánh
   `measurement_error`, không ghi SPA.
3. Metrics hợp lệ → gọi
   `spa_store.append(scope, sharpe, fitness, expression, long_count, short_count, fitness_train, fitness_test)`
   **trước** mọi verdict của mode, với `expression` là `item["expression"]`
   nguyên văn — **trừ** alpha của mode `spa-regular`, vốn là blend của chính
   kho nên không được ghi ngược lại.
4. `SpaStore.append` kiểm tra `spa_qualifies`; không đạt thì không tạo bảng,
   không ghi gì. `spa_qualifies` hỏi **bốn** điều, theo thứ tự: hình dạng sổ
   (`book_counts_pass`, cả hai phía ≥ `COUNT_FLOOR = 250`), cân bằng sổ
   (`book_is_balanced`, `long/short` trong `SPA_BALANCE_BAND = (0.8, 1.2)`),
   độ ổn định của hai nửa (`fitness_train` và `fitness_test` đều phải vượt
   `FITNESS_TRAIN_TEST_FLOOR = 0.5`, so sánh strict, `|fitness|` ngoài CHN và
   có dấu trong CHN), rồi ngưỡng sharpe/fitness của delay và region. Ba cổng đầu
   **không** ghi thành cột — chúng là điều kiện của lần append, kho vẫn giữ ba
   cột dữ liệu.
5. Đạt nhưng bảng **đã có** đúng expression đó → không ghi gì, trả `False`.
   Bảng chỉ chứa một hàng cho mỗi expression, nên chỉ số hàng vẫn là handle
   của đúng một alpha qua mọi lần đo lại.
6. Đạt và chưa có thì dưới một lock: tạo thư mục bảng nếu thiếu, ghi
   sharpe/fitness vào đúng offset `row × 8` qua mmap rồi flush, thêm một dòng
   expression (xuống dòng trong expression được thay bằng space) rồi flush.

## Khởi tạo tự động

`SpaStore` tự `mkdir(parents=True, exist_ok=True)` cho thư mục gốc và từng
bảng khi dùng lần đầu, nên máy clone mới chạy là có sẵn `SPAlphas/`.
Thư mục trống được giữ trong git bằng `SPAlphas/.gitkeep`; dữ liệu sinh ra
bị `.gitignore` loại (`/SPAlphas/*`, trừ `.gitkeep`) — dữ liệu alpha là sản
phẩm của run, không phải source.

## Số đo hiện tại (điểm kiểm chứng, không phải cấu hình)

Move từ lịch sử `results/` (script tạm, chạy 2026-12-10, đã xóa sau mỗi lần):
quét 11 file `results/*/measured_alphas.jsonl`, 10.391 dòng. Lần move gần nhất
(theo ngưỡng delay 0 / delay 1 và ngưỡng CHN riêng) lưu 161 alpha vào 17 bảng,
bảng lớn nhất là `ASI_1_MINVOL1M` (85); không có alpha CHN nào đạt `1.9 / 1.6`
signed trên lịch sử này, và chưa có alpha delay 0 nào đạt ngưỡng delay 0. Các
số này biến thiên theo lịch sử `results/` và ngưỡng đang đặt, không phải hằng
số của hệ thống.
