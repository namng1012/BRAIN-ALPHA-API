# Ngữ cảnh hệ thống cho thiết kế UI NiceGUI

Tài liệu này mô tả **toàn bộ hệ thống ở mức hành vi và vận hành**, dành cho agent làm blind review / lên kế hoạch thiết kế UI. Người đọc **không cần và không được giả định có quyền truy cập bất kỳ file mã nguồn nào**: mọi khái niệm, quy tắc, giá trị mặc định và con số quan trọng đều được trình bày trực tiếp ở đây.

## Mục lục

- [1. Hệ thống đang giải quyết bài toán gì](#1-hệ-thống-đang-giải-quyết-bài-toán-gì)
- [2. Điểm vào và điều phối một run](#2-điểm-vào-và-điều-phối-một-run)
- [3. Webmail đóng vai trò gì](#3-webmail-đóng-vai-trò-gì)
- [4. Cấu hình khởi tạo một run](#4-cấu-hình-khởi-tạo-một-run)
- [5. Dữ liệu trên đĩa và giới hạn vận hành](#5-dữ-liệu-trên-đĩa-và-giới-hạn-vận-hành)
- [6. Khung xương hiển thị của UI (chốt trước khi tích hợp)](#6-khung-xương-hiển-thị-của-ui-chốt-trước-khi-tích-hợp)

---

## 1. Hệ thống đang giải quyết bài toán gì

Đây là một engine tự động **khai thác alpha cho nền tảng WorldQuant BRAIN**. Mỗi lần chạy (gọi là một **run**), hệ thống:

1. Chọn thị trường theo bộ ba `(region, delay, universe)` và chọn data field từ catalog của BRAIN (phân cấp `categoryid → subcategoryid → datasetid`).
2. Sinh biểu thức FASTEXPR từ các field đó, với ngân sách operator và cơ chế rút trọng số học được từ các run trước.
3. Gửi simulation lên API BRAIN, thu kết quả đo (`Sharpe`, `Fitness`, `Turnover`, `PnL`, số vị thế mua/bán `longCount`/`shortCount`).
4. Phân loại từng alpha vào đúng một nhánh: ứng viên, dưới ngưỡng, lỗi fitness/turnover, sai hình dạng, lỗi đo, hoặc bị bỏ qua do pool quá nhỏ.
5. Ghi kết quả ra CSV và vào sổ lịch sử để học cho run sau, rồi gửi báo cáo tổng kết kèm CSV cho người vận hành.

Một run chạy **detached** trên máy Linux, không gắn terminal. Vì vậy toàn bộ giao tiếp người–máy đi qua **webmail**: gửi cấu hình để bắt đầu, nhận link xác thực phiên, hỏi tiến độ, dừng run, nhận kết quả.

### Bốn mode của một run

`MODE` quyết định *chấm alpha thế nào* và *lấy alpha từ đâu*. `SIM_MODE` quyết định *gửi simulation thế nào* — hai trục độc lập.

| Mode | Nguồn alpha | Ý nghĩa | Ngưỡng Sharpe | Lá expression | Ngân sách operator | Học từ lịch sử |
|---|---|---|---|---|---|---|
| `regular` (mặc định khi chạy không có cấu hình mail) | catalog | Khai thác mọi region/category, **bỏ qua cả 7 knob thu hẹp**; rút đều | theo platform: `2.69` (D0) / `1.58` (D1); CHN `3.49` / `2.07` | 1..2 | ≤ 64 (trần platform) | rút đều 100%, có ghi dữ liệu học |
| `theme` | catalog | Theo knob, ngưỡng thấp của theme power pool | `1.2` mọi delay | 1..3 | ≤ 8 | khai thác trọng số học được, không ghi |
| `theme-regular` | catalog | Theo knob như `theme` nhưng chấm bằng ngưỡng platform | như `regular` | ≥ 3 | giữa 8 và giới hạn dự án | khai thác trọng số, không ghi |
| `spa-regular` | trộn 2 alpha đã đo trong kho `SPAlphas/` của một scope chốt sẵn | Không rút field catalog; một cặp leg + một template tạo một alpha | như `regular` | 1 | 2 trên hai leg có sẵn | arm riêng, không ghi dữ liệu học |

`SIM_MODE=multi` (mặc định cho mọi mode): gom alpha thành batch, một `POST` mang cả batch. `SIM_MODE=single`: mỗi alpha là một simulation riêng, dùng khi platform từ chối batch.

Chuỗi xử lý cố định của một run, theo thứ tự: kiểm tra và áp cấu hình → đăng nhập & xác thực persona → nạp bảng operator và catalog → dựng pool scope cùng bảng trọng số học → sinh expression ở nhiều worker process → gom batch → gửi simulation → đo từng alpha → phân loại → ghi CSV và sổ lịch sử → gửi `run summary`.

---

## 2. Điểm vào và điều phối một run

Có ba cách khởi chạy, đều đi qua cùng một pipeline:

| Điểm vào | Vai trò |
|---|---|
| **Webmail** (`BRAIN RUN`) | Đường vận hành chính; cấu hình nằm trong thư. |
| **HTTP nội bộ trên máy** | Dành cho quản trị cục bộ, yêu cầu token xác thực; không gắn thread mail. Có các đường kiểm tra trạng thái, bắt đầu và dừng. |
| **Chạy trực tiếp trên máy** | Đường phát triển/thử nghiệm. |

Nguyên tắc **một run tại một thời điểm**: một khóa bền trên đĩa tồn tại ngay cả khi server khởi động lại. Khi đã có run đang chạy, mọi yêu cầu bắt đầu mới bị từ chối ("A run is already going") và **không** được làm thay đổi thread của run hiện tại.

Trạng thái thật của hệ thống có ba giá trị: `idle` (chưa có run), `running` (đang chạy), `finished` (đã kết thúc), kèm `pid`, thời điểm bắt đầu/kết thúc, mã thoát, đường dẫn file log và vài dòng log cuối. Đây là nguồn thông tin để hiển thị trạng thái, không phải suy đoán từ thời gian.

---

## 3. Webmail đóng vai trò gì

Webmail **không chỉ dùng để thông báo** — nó là toàn bộ kênh điều khiển từ xa. Máy chạy engine nằm sau CGNAT nên không mở cổng kết nối từ internet vào; watcher chỉ **chủ động kết nối ra ngoài** qua IMAP (cổng 993) để đọc lệnh và SMTP để gửi kết quả. Hộp thư vừa là nơi nhận lệnh, vừa là nơi nhận mọi kết quả.

Để tránh vòng lặp tự gửi, thư lệnh phải được gửi **từ một địa chỉ khác** tới hộp thư của tài khoản mà engine dùng để gửi thông báo.

### 3.1. Invariant của một thread mail

> **Một thread bắt đầu bằng đúng 1 mail cấu hình (`BRAIN RUN`) và luôn kết thúc bằng đúng 1 `run summary` kèm CSV của run.** Mọi thư trung gian — link persona, thông báo lỗi, trả lời `report`, xác nhận dừng — phải nằm trong **cùng thread đó**.

Cách hệ thống giữ invariant này, ở mức hành vi:

- Khi chấp nhận lệnh, hệ thống ghi lại danh tính của thread (Message-ID của thư mở đầu, chuỗi tham chiếu, tiêu đề và một nhãn run dạng `YYYYMMDD-HHMMSS`). Nhãn này phân biệt hai run cùng ngày để chúng không bị gộp thành một cuộc hội thoại.
- Mọi thư do hệ thống gửi ra đều là **reply** trong thread đó: giữ tiêu đề `Re: [BRAIN <label>] <subject>`, mang đầy đủ `In-Reply-To`, `References` và `Message-ID` riêng, cùng một header đánh dấu "do server gửi" để watcher không bao giờ đọc lại chính thư của mình như lệnh của người vận hành.
- Watcher **không dùng cờ đã đọc `\Seen`** để biết thư nào đã xử lý: Gmail đánh dấu READ ngay cả thư người dùng tự gửi từ webmail, nên một lệnh `BRAIN RUN` có thể bị bỏ qua. Thay vào đó, `Message-ID` của mỗi thư đã xử lý được lưu bền trên đĩa. Nếu khởi chạy run thất bại, dấu này được thu hồi và thread cũ được khôi phục để lần quét sau thử lại — lệnh không bị mất.
- Sau khi `run summary` được SMTP **chấp nhận**, thread mới được đóng và dấu thread được dọn. Một reply gửi vào thread đã đóng được trả lời đúng một lần: *"The run of this conversation is over. Send your config in a NEW mail"*; các reply sau đó bị im lặng. Nhờ vậy thư cũ không bao giờ vô tình khởi chạy một run mới.
- Khi có run đang chạy, một thư **ngoài thread của run đó** bị từ chối ngay (kèm giải thích), thread đang chạy không bị đụng vào. Nếu người vận hành gửi nhiều lệnh trong cùng cửa sổ, lệnh mới nhất là ý cuối cùng; các lệnh cũ hơn bị đánh dấu đã xử lý và được báo là `superseded`.

### 3.2. Những việc webmail làm được

| Tác vụ | Cách người vận hành gửi | Hành vi của hệ thống |
|---|---|---|
| **Bắt đầu run** | Subject `BRAIN RUN`; body là template cấu hình ở §4 | Kiểm tra toàn bộ knob và pool scope **trước khi tốn lần đăng nhập**; sai thì trả lỗi ngay trong thread, đúng thì khởi chạy và gửi reply "Starting simulation." kèm echo `MODE`, `SIM_MODE` và các knob quyết định run |
| **Xác thực persona / gia hạn phiên** | Hệ thống tự gửi link | Link được gửi đúng **một lần** (chỉ thử lại nếu SMTP từ chối, và chỉ khi link còn hiệu lực trong `240 giây`). Phiên BRAIN sống khoảng 4 giờ; cơ chế gia hạn chủ động ở **30 phút** và **5 phút** trước khi hết hạn, mỗi lần xin một link mới. Một mô hình ngôn ngữ nhỏ chỉ chọn 1 trong 4 đoạn mở đầu viết sẵn; link, số lần login và thời hạn luôn lấy từ mẫu cố định |
| **Dừng run** | Subject `BRAIN STOP`, `STOP`, `STOP THE RUN`, `DỪNG RUN`, `DỪNG` **hoặc** reply trong thread với một dòng đúng một trong các cụm đó | Gửi tín hiệu dừng tới toàn bộ nhóm tiến trình; run dừng gracefully: chờ các simulation đang bay kết thúc trong giới hạn, hủy những cái quá hạn trên platform, rồi **vẫn gửi `run summary` kèm CSV** |
| **Hỏi tiến độ (`report`)** | Reply trong thread, một dòng đúng `report` | Gửi lại ngay các file ứng viên tiềm năng tính tới thời điểm đó dưới dạng đính kèm, kèm số liệu tiến độ. Chỉ đọc dữ liệu, **không dừng và không sửa run**. Không có run thì trả "No run is going." |
| **Gia hạn ngay (`verify`)** | Reply trong thread, một dòng đúng `verify` hoặc `XÁC MINH` | Kích hoạt gia hạn ngay, tối đa **2 lần mỗi run**, chỉ khi còn ngân sách đăng nhập; thư chứa link mới đi trong cùng thread |
| **Ngân sách & an toàn** | Tự động | Tối đa **15 lần đăng nhập/ngày** cho engine (platform cho 25/ngày, 5/phút, tính theo UTC); persona thất bại chỉ thử 1 lần; phiên chết chỉ đăng nhập lại đúng 1 lần; thư do server gửi mang header nhận diện riêng |

Chi tiết quét hộp thư: watcher poll mỗi **60 giây** (10 giây sau lỗi mạng), mỗi thao tác IMAP có timeout **30 giây**; đọc header trước (tối đa 600 thư ứng viên), chỉ tải body của tối đa 60 thư của người vận hành sau khi đã loại thư của server và thư đã xử lý; với subject không phải ASCII (như `DỪNG`), đọc thêm header của **3 ngày gần nhất** vì Gmail từ chối từ khóa tìm kiếm không ASCII.

### 3.3. Kết quả cuối cùng

`run summary` chứa: số alpha của run, bảng lý do skip kèm số lượng, số lần đăng nhập lại, số lần gặp 401, trạng thái persona, số lần đăng nhập trong ngày, lý do dừng (nếu có), và đính kèm **mọi file CSV của từng nhánh** (cả file của riêng run lẫn file gộp của ngày, với mỗi ngày mà run chạm tới). Đây là điểm kết thúc bắt buộc của thread; mọi thiết kế UI sau này nếu thay đổi luồng chạy phải giữ invariant này.

---

## 4. Cấu hình khởi tạo một run

Nội dung dưới đây là template người vận hành đặt trong **body** của mail `BRAIN RUN`:

```ini
# --- scope & mode ---
MODE=regular
REGION=
DELAY=
UNIVERSE=

# --- field narrowing (empty = no narrowing) ---
THEME_FIELD=
SUB_CATEGORY=
DATASET=
NEUTRALIZATION=

# --- generation & submission ---
FIELD_COUNTS=1
ALPHA_COUNT=700
WORKERS=4
SIM_MODE=multi
NUM_BATCH=4

# --- catalog cuts (empty = config default) ---
MIN_COVERAGE=0.6
MAX_VALUE_SCORE=6
MIN_VALUE_SCORE=1
UNDERUTILIZED_MODE=BOTH
MIN_ALPHACOUNT=
```

### 4.1. Quy tắc đọc cấu hình

- Mỗi dòng có dạng `KEY=VALUE`. Dòng trống, dòng bắt đầu bằng `#` và dòng không chứa `=` được bỏ qua; dòng bắt đầu bằng `>` là phần trích dẫn của mail cũ cũng bị bỏ qua. Danh sách cách nhau bằng dấu phẩy.
- Có **18 knob hợp lệ**. Một dòng có hình dạng tên knob (chữ in hoa hoặc chứa `_`) mà tên **không** nằm trong danh sách thì **mail bị từ chối** (`knob unknown: ...`), tuyệt đối không chạy ngầm với giá trị mặc định. Mọi giá trị sai cũng bị từ chối trước khi khởi chạy, kèm thông báo cụ thể trong thread (`region unknown`, `theme field unknown`, `ALPHA_COUNT must be between 1 and 5000`, `No scope left: …`).
- Tên cũ vẫn được chấp nhận: `THEME` → `THEME_FIELD`, `THEME_MODE` → `MODE`, `theme_regular` → `theme-regular`.
- **Rỗng = không thu hẹp** đối với 7 knob thu hẹp, nhưng có hai ngoại lệ quan trọng: `MODE=regular` xoá sạch 7 knob này; và với các mode còn lại, `REGION=` rơi về **`GLB`** trong bước kiểm tra scope (xem §4.2).
- **Tổng alpha của một run** = `len(FIELD_COUNTS) × ALPHA_COUNT`. Với template trên (`FIELD_COUNTS=1`, `ALPHA_COUNT=700`) là **700 alpha**. Ở `SIM_MODE=multi`, tổng này được **nâng lên bội số của kích thước batch** để không có batch dư, rồi `ALPHA_COUNT` chia lại cho nguyên; sự điều chỉnh được báo rõ trong thư mở đầu. `regular` chia hết cho 4, GLB chia hết cho 4, region khác 10, run trộn cả hai dùng `LCM(10, 4) = 20`.

### 4.2. Nhóm `scope & mode`

| Knob | Giá trị hợp lệ | Rỗng nghĩa là gì | Ghi chú |
|---|---|---|---|
| `MODE` | `regular`, `theme`, `theme-regular`, `spa-regular` | mặc định `regular` | `regular` xoá cả 7 knob thu hẹp và ép ngân sách operator lên 64. Các mode `theme`, `theme-regular`, `spa-regular` chỉ giữ **region đầu tiên** nếu nhập nhiều region, và báo rõ phần bị cắt |
| `REGION` | `AMR, ASI, CHN, DEU, EUR, GBR, GLB, HKG, IND, KOR, USA` | `GLB` trong bước kiểm tra scope của `theme`/`theme-regular`/`spa-regular`; với `regular` là mọi region | Điểm dễ nhầm nhất: để trống **không** đồng nghĩa "mọi region" ở mọi mode. UI nên hiển thị rõ hoặc mặc định chọn tường minh |
| `DELAY` | `0`, `1` | mọi delay | `ASI`, `GLB`, `HKG`, `IND`, `KOR` **chỉ có D1**; ép `DELAY=0` sẽ loại các region này |
| `UNIVERSE` | `TOP3000, TOP1000, TOP500, MINVOL1M, MINVOL10M, TOP600, TOP700, TOPDIV3000, ILLIQUID_MINVOL1M` | mọi universe | Tên không duy nhất toàn cục (`TOP3000` tồn tại ở cả USA và GLB), nên scope luôn là bộ ba đầy đủ |

Ba knob scope được kiểm **cùng nhau** đối chiếu danh sách scope mà platform hỗ trợ, trước khi khởi chạy. Nếu không còn scope nào, mail bị từ chối ngay mà không tốn lần đăng nhập. Với `spa-regular`, kiểm tra thêm kho `SPAlphas/`: bảng phải có ít nhất **9 dòng** alpha đã đo mới dùng để trộn được.

### 4.3. Nhóm `field narrowing (empty = no narrowing)`

| Knob | Giá trị hợp lệ | Ghi chú |
|---|---|---|
| `THEME_FIELD` | 16 `categoryid`: `model, analyst, other, pv, fundamental, sentiment, risk, option, news, earnings, socialmedia, insiders, macro, shortinterest, institutions, imbalance` | Lọc **data field** dùng trong expression, **không** phải tournament theme của BRAIN |
| `SUB_CATEGORY` | 40 `subcategoryid`, ví dụ `model-mlai-models` | Lồng trong `THEME_FIELD`; chọn tầng sâu tự động thu hẹp tầng trên |
| `DATASET` | 297 `datasetid`, ví dụ `model109` | Lồng trong `SUB_CATEGORY`; nhiều dataset chỉ có ở đúng 1 scope, nên ép dataset có thể làm rỗng pool |
| `NEUTRALIZATION` | `NONE, MARKET, SECTOR, INDUSTRY, SUBINDUSTRY, STATISTICAL, REVERSION_AND_MOMENTUM, CROWDING, FAST, SLOW, SLOW_AND_FAST` | Rỗng = rút đều; có giá trị = ép đều 1:1 giữa các lựa chọn. Đây là **cài đặt đo**, không phải filter field |

`MODE=regular` xoá cả bốn knob này cùng 3 knob scope. `MODE=spa-regular` xoá `THEME_FIELD`, `SUB_CATEGORY`, `DATASET` (blend không đọc field), nhưng giữ 3 knob scope và `NEUTRALIZATION`.

### 4.4. Nhóm `generation & submission`

| Knob | Kiểu / miền | Mặc định khi thiếu | Hành vi |
|---|---|---|---|
| `FIELD_COUNTS` | `int` hoặc danh sách int, `1..64`, bị giới hạn theo mode (`theme` ≤ 3, `regular` ≤ 2, `theme-regular` ≥ 3, `spa-regular` = 1) | `1` | Số lá của expression; mỗi entry sinh `ALPHA_COUNT` alpha. Để trống bị từ chối, trừ `spa-regular` |
| `ALPHA_COUNT` | `1..5000` | `1000` | Số alpha **cho mỗi entry** của `FIELD_COUNTS`, không phải tổng. Trần 5000 là quota simulation/ngày của platform, áp cho một entry |
| `WORKERS` | `1..8` | `4` | Số tiến trình sinh expression song song |
| `SIM_MODE` | `multi` / `single` | `multi` | `multi` gom batch; `single` một alpha một simulation. Độc lập với `MODE` |
| `NUM_BATCH` | `1..8` (GLB `1..4`) | 5 cho non-GLB, 4 cho GLB | Số batch đồng thời của mỗi nhóm vùng; chỉ có tác dụng khi `SIM_MODE=multi` và `MODE ≠ regular`. **Vượt trần thì bị kẹp xuống**, mail vẫn chạy và báo mức đã kẹp; `regular` cố định 4 batch và bỏ qua knob này |

Ràng buộc của platform: một batch **không bao giờ trộn `(region, delay)`**; `regular` mang 4 alpha/batch và tối đa 4 batch đồng thời; các mode khác mang 10 alpha/batch (GLB 4); mỗi batch chiếm 1 slot, platform giữ tối đa 8 simulation đồng thời. Đường `single` dùng tối đa 8 slot. Khi gặp HTTP 429, trần đồng thời học được của run đi xuống và được đặt lại ở run mới.

### 4.5. Nhóm `catalog cuts (empty = config default)`

Các cắt này áp lên cột đã lưu trong snapshot catalog, có hiệu lực ngay mà không cần tải lại. Khi một scope không còn field MATRIX/VECTOR nào sau cắt, scope đó bị loại khỏi pool; nếu **mọi** scope rỗng thì mail bị từ chối trước khi đăng nhập.

| Knob | Kiểu | Mặc định | Ý nghĩa |
|---|---|---|---|
| `MIN_COVERAGE` | float `0 ≤ x < 1` | `0.8` | Cả `coverage` lẫn `dateCoverage` của field phải đạt |
| `MAX_VALUE_SCORE` | float `≥ 0` | `4` | Trần điểm giá trị dataset |
| `MIN_VALUE_SCORE` | float `≥ 0` | `1` | Sàn điểm giá trị dataset |
| `UNDERUTILIZED_MODE` | `ON` / `OFF` / `BOTH` | `OFF` | `ON` chỉ lấy field có cờ `underutilized`, `OFF` chỉ lấy field không có cờ, `BOTH` lấy cả hai |
| `MIN_ALPHACOUNT` | int `≥ 0` | `100` | Chỉ giữ field có `alphaCount > MIN_ALPHACOUNT`; **không áp** khi `UNDERUTILIZED_MODE=ON` |

Template của người vận hành dùng `MIN_COVERAGE=0.6`, `MAX_VALUE_SCORE=6`, `UNDERUTILIZED_MODE=BOTH`, `MIN_ALPHACOUNT=` — tức nới cắt coverage và trần điểm dataset, cho phép cả field có cờ lẫn không có cờ `underutilized`, và bỏ sàn `alphaCount`.

---

## 5. Dữ liệu trên đĩa và giới hạn vận hành

| Khu vực | Nội dung | Ghi chú |
|---|---|---|
| `cache/` | snapshot catalog theo scope (TXT + mmap + chỉ số offset), bảng operator | tuổi tối đa 15 ngày |
| `results/<YYYY-MM-DD>/` | CSV theo nhánh (`session_*` của riêng run, `total_*` gộp cả ngày), log đo alpha | một thư mục theo ngày UTC+7; `session_*` được xoá đầu mỗi run |
| `Evolve/` | sổ lịch sử alpha theo tháng, bảng trọng số 6 tầng | sổ là bản ghi gốc, bảng trọng số dựng lại được từ sổ; mode `theme` và `theme-regular` chỉ đọc, không ghi |
| `SPAlphas/` | một bảng gồm 3 file song song theo `(region, delay, universe)` | kho leg đã đo cho `spa-regular`; sàn 9 dòng |
| `.brain/` | phiên đăng nhập cache, link persona, log đăng nhập trong ngày, khóa run, trạng thái thread mail, danh sách thư đã xử lý, danh sách thread đã đóng | trạng thái runtime; không chứa credential trong mã nguồn |

Các đường dẫn này có thể dời bằng biến môi trường, nên UI không nên hard-code vị trí tuyệt đối nếu cần hiển thị chúng.

**Kết thúc run**: hết alpha → đóng và seal batch dư → chờ hàng đợi rỗng (mỗi simulation có deadline riêng; quá hạn thì hủy trên platform để không chiếm slot đến hết ngày) → gửi `run summary`. Lệnh `BRAIN STOP` đi cùng đường dừng gracefully này. Dừng bằng can thiệp tay ngoài server không gửi `run summary`, nhưng thread của run vẫn được đóng ở lần quét kế tiếp.

---

## 6. Khung xương hiển thị của UI (chốt trước khi tích hợp)

Mục này **chỉ define cái gì được hiển thị ở đâu**, không define cách tính toán hay cách gọi script. Chức năng sẽ được tích hợp vào khung này sau khi khung xương đã chốt.

### 6.1. Nguyên tắc chốt khung

- UI là **một điểm điều khiển và quan sát duy nhất** trên máy của một người dùng: monitoring, xem kết quả, cấu hình một lần, trigger run, và điều khiển các dịch vụ cục bộ (server trigger, Ollama, script bảo trì). Webmail vẫn là kênh trigger song song, không thay thế UI.
- UI bật **trước** server: khung phải có chỗ cho việc nhập cấu hình lần đầu và trạng thái chưa sẵn sàng của server, trước khi có bất kỳ nút start/check nào.
- Mọi nội dung đều nằm trong **một cửa sổ compact**, tối ưu theo **cả chiều rộng lẫn chiều cao** viewport (vỏ khung chiếm trọn màn hình, cuộn trong vùng làm việc khi cần), bảng màu tối với **một** accent xanh dương, font sans-serif, icon SVG nét mảnh. Nhãn bằng **tiếng Việt**, giữ thuật ngữ chuẩn tiếng Anh (`Sharpe`, `Fitness`, `Turnover`, `PnL`, `run summary`).
- Trạng thái giao diện nằm trong phiên trang; đồng hồ 1 giây cập nhật CPU/RAM ở thanh chân.

### 6.2. Khung cố định: thanh trên, sidebar, vùng làm việc, thanh chân

```text
+---------------------------------------------------------------------------+
| [logo] ALPHA ENGINE          ...   [trạng thái kết nối]  [biểu tượng cài đặt] |
+----------------+----------------------------------------------------------+
| Điều hướng     | Vùng làm việc (đổi theo mục đang chọn)                  |
| 1. Tổng quan   |                                                          |
| 2. Sinh alpha  |                                                          |
| 3. Simulation  |                                                          |
| 4. Kho alpha   |                                                          |
| 5. Nộp alpha   |                                                          |
| 6. Evolve      |                                                          |
| 7. Nhật ký     |                                                          |
| 8. Hệ thống    |                                                          |
+----------------+----------------------------------------------------------+
| ALPHA ENGINE / UI DESIGN CONCEPT        CPU ... · RAM ...                 |
+---------------------------------------------------------------------------+
```

**Thanh trên (cố định):** nhận diện sản phẩm, trạng thái kết nối (đã cấu hình / server READY / đang bảo trì), nút mở nhanh mục Hệ thống. Không đặt nút trigger run ở đây để tránh thao tác nhầm.

**Sidebar (cố định, 8 mục):** `Overview`, `Generator`, `Simulations`, `Alpha Library`, `Submission`, `Evolve`, `System Logs`, `Settings`. Mỗi mục là một vùng nội dung riêng; không mở rộng thêm tab khi chưa chốt xong khung.

**Thanh chân (cố định):** nhãn định danh và tài nguyên máy sống (CPU, RAM).

### 6.3. Danh mục hiển thị theo từng mục (chốt cái nào hiện gì)

| Mục | Khối hiển thị bắt buộc |
|---|---|
| `Overview` | (1) Bốn chỉ số tổng: đã sinh, đã mô phỏng, ứng viên hợp lệ, đã nộp; (2) biểu đồ thông lượng simulation; (3) trạng thái từng worker / mode; (4) dòng sự kiện gần nhất (rút gọn) |
| `Generator` | (1) Bốn nhóm cấu hình của template §4: scope & mode, field narrowing, generation & submission, catalog cuts; (2) vùng xem trước tổng alpha dự kiến và cấu hình đã áp dụng; (3) vùng điều khiển bắt đầu / dừng; (4) trạng thái worker và dòng sự kiện gần nhất |
| `Simulations` | (1) Hàng đợi batch theo cặp `(region, delay)`; (2) trạng thái slot / giới hạn đồng thời; (3) lịch sử backoff / 429; (4) tiến độ sinh so với đã mô phỏng |
| `Alpha Library` | (1) Bảng alpha với `alpha_id`, `Sharpe`, `Fitness`, `Turnover`, nhánh phân loại; (2) bảng lý do skip theo số lượng; (3) vùng xem chi tiết một alpha |
| `Submission` | (1) Danh sách ứng viên đủ điều kiện theo 3 phép kiểm tra và hình dạng; (2) trạng thái kiểm tra / nộp từng ứng viên |
| `Evolve` | (1) Thống kê phần thưởng field; (2) bảng trọng số phân tầng; (3) tỉ lệ rút đều theo mode |
| `System Logs` | (1) Luồng sự kiện có bộ lọc và nút xóa; (2) vùng xem log của run / thread mail |
| `Settings` | Gồm **bốn nhóm hiển thị cố định**, tách biệt bằng tiêu đề riêng: **(A) Tài nguyên máy** (CPU, RAM); **(B) Cấu hình ban đầu một lần** (các trường của `.env.example`, trạng thái đã cấu hình/chưa cấu hình, không hiện plaintext mật khẩu); **(C) Điều khiển dịch vụ** (trạng thái `idle`/`running`/`finished` và READY/NOT READY, start / check status / restart / stop / autostart của server; cổng uvicorn tách biệt với cổng UI); **(D) Bảo trì Ollama & tiện ích** (loại KV cache hiện tại và lựa chọn đổi; menu bảo trì một thao tác mỗi lần; tiện ích phụ trợ). Mỗi nhóm có vùng hiển thị kết quả/thông báo riêng, không trộn output của dịch vụ này vào dịch vụ khác. |

### 6.4. Trạng thái hiển thị xuyên suốt (không gắn riêng một tab)

Khung cần thể hiện nhất quán ở mọi mục, để người dùng luôn biết hệ thống đang ở đâu trong luồng vận hành:

1. **Chưa cấu hình:** chưa có `.env` hợp lệ → ưu tiên mở nhóm (B) của `Settings`; các nút điều khiển dịch vụ và trigger run ở trạng thái chưa khả dụng.
2. **Đã cấu hình, server chưa READY:** cho phép start/check server ở nhóm (C); vẫn chưa trigger run.
3. **Đang bảo trì:** hiển thị rõ cửa sổ bảo trì; khóa nút trigger run trên `Generator` và nhắc tạm dừng webmail cho tới khi bảo trì kết thúc.
4. **Server READY, run `idle` / `running` / `finished`:** `Generator` hiển thị trạng thái run lấy từ server trước khi cho phép bắt đầu; không tạo luồng xung đột giữa trigger UI và trigger webmail.

### 6.5. Red-team khung xương (trước khi tích hợp)

- **Đừng nhồi functionality vào khung:** bảng §6.3 là danh mục *hiển thị*, không phải đặc tả thuật toán. Chưa vẽ logic validate, gọi script, hay xử lý kết quả ở giai đoạn này.
- **Cổng:** `BRAIN_SERVER_PORT` (mặc định `9000`) và cổng UI (mặc định `8080`) là hai trường hiển thị riêng; khung phải cho phép báo xung đột ngay tại nhóm (B) nếu trùng, vì UI bật trước.
- **Bảo trì có hậu quả ngoài UI:** nhóm (D) cần chỗ hiển thị xác nhận và output thực tế, không được tính là "xong" chỉ vì nút đã bấm; sau bảo trì phải làm mới trạng thái ở nhóm (C).
- **Nhạy cảm:** khung không có chỗ hiển thị plaintext `BRAIN_CREDENTIALS` hay `SMTP_PASSWORD` — chỉ nhập/lưu và báo đã cấu hình hay chưa.
- **Webmail vẫn là nguồn chân lý của một run theo mail:** mỗi phiên bắt đầu bằng 1 mail cấu hình (template §4) và kết thúc bằng 1 `run summary` kèm CSV; các mail trung gian là reply trong cùng thread. Run khởi phát từ UI không được tái sử dụng thread mail của run trước.
