# Template mail để yêu cầu run trên webmail

## Cách dùng

| | |
|---|---|
| **Subject** | `BRAIN RUN` — **đúng chữ**, không thêm tiền tố/hậu tố. Không phân biệt hoa thường, nhưng mail client hay thêm khoảng trắng thừa (đã được cắt). |
| **Gửi TỪ** | một địa chỉ **khác** `namduy1012@gmail.com` |
| **Gửi ĐẾN** | `namduy1012@gmail.com` (hộp thư mà watcher IMAP theo dõi — mail gửi tới địa chỉ khác sẽ không ai thấy) |
| **Body** | mỗi knob một dòng, đúng dạng `KEY=VALUE` |

Dòng nào không phải knob thì bị bỏ qua im lặng — mail vẫn có thể chào hỏi trước. Nhưng dòng **có** hình dạng của một knob mà tên không có trong danh sách thì bị **từ chối**, không bị nuốt: xem [Lỗi thường gặp](#lỗi-thường-gặp).

---

## Template đầy đủ (copy body này)

```
MODE=theme-regular
REGION=USA
DELAY=
UNIVERSE=
THEME_FIELD=
SUB_CATEGORY=
DATASET=
NEUTRALIZATION=
FIELD_COUNTS=2
ALPHA_COUNT=20
WORKERS=8
SIM_MODE=multi
```

Dòng trống là **ý nghĩa**: *không lọc gì cả*. Bỏ hẳn dòng thì run dùng mặc định của config — với `DELAY`, `UNIVERSE`, `THEME_FIELD`, `SUB_CATEGORY`, `DATASET`, `NEUTRALIZATION` mặc định cũng là `[]` nên không khác, nhưng `REGION` thì có khác (mặc định là `['GLB']`).

---

## Bảng knob

Bảy knob đầu **đều có cùng một nghĩa**: **rỗng = tất cả**, **có giá trị = ép**. Ngoại trừ `MODE=regular`, chúng bị ép về rỗng.

| Knob | Kiểu | Giá trị hợp lệ | Ghi chú |
|---|---|---|---|
| `MODE` | enum | `theme` / `regular` / `theme-regular` / `spa-regular` | `theme_regular` và `THEME_MODE` cũng chạy (alias). Xem bảng mode bên dưới. |
| `SIM_MODE` | enum | `multi` / `single` | Cách gửi simulation, **độc lập với `MODE`**. Mặc định `multi` (batch, một batch một slot của platform). `single` = mỗi alpha một simulation (lối thoát khi platform từ chối batch). |
| `NUM_BATCH` | int | `1`..`8` (GLB `1`..`4`) | Chỉ có nghĩa khi `SIM_MODE=multi` và `MODE` khác `regular`. Số batch đồng thời của mỗi nhóm vùng; rỗng = 5 cho non-GLB, 4 cho GLB. Giá trị vượt trần bị **kẹp** xuống trần, run không bị từ chối. `MODE=regular` giữ nguyên 4 batch và bỏ qua knob này. |
| `REGION` | list | `AMR, ASI, CHN, DEU, EUR, GBR, GLB, HKG, IND, KOR, USA` | nhiều region cách nhau bằng dấu phẩy. Rỗng = mọi region. Với `theme`, `theme-regular` và `spa-regular`, run chỉ dùng region **đầu tiên** — một batch bị platform khoá theo region nên nhiều region là nhiều batch bị chia nhỏ; phần bị cắt được in ra trong config của run. |
| `DELAY` | list int | `0`, `1` | rỗng = mọi delay. `ASI`, `GLB`, `HKG`, `IND`, `KOR` **chỉ có D1** — ép `DELAY=0` sẽ prune chúng. |
| `UNIVERSE` | list | `TOP3000, TOP1000, TOP500, MINVOL1M, MINVOL10M, TOP600, TOP700, TOPDIV3000, ILLIQUID_MINVOL1M` | rỗng = mọi universe. Tên **không unique toàn cục** (`TOP3000` là của cả USA và GLB). |
| `THEME_FIELD` | list | `model, analyst, other, pv, fundamental, sentiment, risk, option, news, earnings, socialmedia, insiders, macro, shortinterest, institutions, imbalance` | rỗng = mọi category. |
| `SUB_CATEGORY` | list | 40 giá trị `subcategoryid`, ví dụ `model-mlai-models` | rỗng = mọi subcategory. Xem [`config/taxonomy.yaml`](../../../config/taxonomy.yaml). |
| `DATASET` | list | 297 giá trị `datasetid`, ví dụ `model109` | rỗng = mọi dataset. Xem [`config/taxonomy.yaml`](../../../config/taxonomy.yaml). |
| `NEUTRALIZATION` | list | `NONE, MARKET, SECTOR, INDUSTRY, SUBINDUSTRY, STATISTICAL, REVERSION_AND_MOMENTUM, CROWDING, FAST, SLOW, SLOW_AND_FAST` | rỗng = rút đều trong mọi mode region chấp nhận. Có giá trị = **ép đều** 1:1 trong danh sách. |
| `FIELD_COUNTS` | int hoặc list int | `1`..`3`, ví dụ `2` hoặc `2,3` | số lá của expression. Theo mode: `theme` 1..3, `regular` 1..2, `theme-regular` 3..64 (trần platform), `spa-regular` chỉ `1` — và `FIELD_COUNTS=` rỗng được chấp nhận riêng cho `spa-regular` (mode bỏ qua nó), các mode khác bị từ chối. |
| `ALPHA_COUNT` | int | `1`..`5000` | **số alpha MỖI entry của `FIELD_COUNTS`**, không phải tổng. |
| `WORKERS` | int | `1`..`16` | số worker process. |
| `MIN_COVERAGE` | float | `0`..`<1`, rỗng = mặc định `0.8` | cắt field theo `coverage` và `dateCoverage`. |
| `MAX_VALUE_SCORE` / `MIN_VALUE_SCORE` | float | `≥ 0`, rỗng = mặc định `4` / `1` | cắt dataset theo `dataset_valueScore` (trong đoạn `[MIN, MAX]`). |
| `UNDERUTILIZED_MODE` | enum | `ON` / `OFF` / `BOTH`, rỗng = `BOTH` | lọc theo cờ `underutilized` của field: `ON` chỉ lấy field có cờ, `OFF` chỉ lấy field không có cờ, `BOTH` không cắt. |
| `MIN_ALPHACOUNT` | int | `≥ 0`, rỗng = `100` | chỉ giữ field có `alphaCount > MIN_ALPHACOUNT`; **không áp dụng** khi `UNDERUTILIZED_MODE=ON`. |

Năm knob catalog này được áp lên cột đã lưu trong cache v2, nên có hiệu lực ngay trên snapshot có sẵn mà không cần fetch lại. Khi một scope không còn field MATRIX/VECTOR nào drawable sau các cắt này, scope đó bị loại khỏi `scope_pool`; nếu **mọi** scope đều rỗng thì email bị từ chối ngay trong thread, trước khi tốn login. Các cắt này không đổi kiểm tra "scope có chứa category/dataset nào" (`ignore_value_score=True`), nên taxonomy vẫn phân biệt được "không có" với "bị cắt mất".

### ⚠ `ALPHA_COUNT` là số alpha *mỗi* entry của `FIELD_COUNTS`

Tổng alpha của run = `len(FIELD_COUNTS) × ALPHA_COUNT`.

- `FIELD_COUNTS=2` + `ALPHA_COUNT=20` ⇒ **20 alpha**
- `FIELD_COUNTS=2,3` + `ALPHA_COUNT=20` ⇒ **40 alpha**

Mỗi batch multi tốn **1 slot** của platform (platform giữ tối đa 8 simulation đồng thời, đo 2026-11-26; quota 5000 simulation/ngày). Ở đường `single` thì mỗi alpha là một simulation. Gửi mail thiếu `ALPHA_COUNT` ⇒ run dùng mặc định `45` ⇒ với `FIELD_COUNTS=2,3` là **90 alpha**.

**Trần của `ALPHA_COUNT` là 5000 — quota ngày của platform.** Nhưng `ALPHA_COUNT` là số alpha *mỗi* entry của `FIELD_COUNTS`, nên trần nằm trên **một entry**, không phải trên tổng của run: `FIELD_COUNTS=2,3` + `ALPHA_COUNT=5000` ⇒ **10000 alpha**, gấp đôi quota. Khi muốn tổng ≤ 5000 thì đặt `ALPHA_COUNT ≤ 2500` (với 2 entry của `FIELD_COUNTS`).

---

## Bốn mode

| Mode | Bảy knob | Ngưỡng sharpe (CHN: có dấu, region khác: độ lớn) | Ứng viên nằm ở file |
|---|---|---|---|
| `theme` (mặc định) | theo knob | `1.0` mọi delay | `session_theme_potential.csv` |
| `regular` | bị ép về rỗng — mọi region, mọi category, mọi neutralization | platform: `2.69` (D0) / `1.58` (D1); CHN `3.49` / `2.07` | `session_regular_potential_D0.csv` / `_D1.csv` |
| `theme-regular` | theo knob | như `regular` | `session_theme_regular_potential_D0.csv` / `_D1.csv` |
| `spa-regular` | scope giữ, catalog bị ép về rỗng; `FIELD_COUNTS=1` | như `regular` | `session_spa_regular_potential_D0.csv` / `_D1.csv` |

`MODE=regular` **bỏ qua cả bảy knob** hoàn toàn. `theme-regular` thì theo knob như `theme` nhưng chấm điểm như `regular`. `spa-regular` **không rút field**: nó trộn hai alpha đã có trong `SPAlphas/` của **một** scope chốt sẵn — chi tiết ở [`spa-regular.md`](../submit/spa-regular.md).

Bốn mode còn khác nhau ở `FIELD_COUNTS` (`theme` 1..3, `regular` 1..2, `theme-regular` 3..64, `spa-regular` ép về 1), ở dải operator (`theme` = 8, `regular` ≤ 64, `theme-regular` là `8 < operators ≤ OPERATOR_LIMIT` của config, `spa-regular` = 2 operator trên hai leg đã dựng), ở uniform arm (`theme` và `theme-regular` = 0 vì thuộc `EXPLOIT_MODES`; `spa-regular` = 0 vì arm của nó là `secondary`; `regular` = 1, thuần uniform) và ở cách gửi simulation: cả bốn mode đều gửi multi-simulation (batch). `regular` cố định 4 alpha/batch và 4 batch đồng thời, mỗi batch một cặp `(region, delay)` khác nhau; `theme`/`theme-regular`/`spa-regular` dùng 10 alpha/batch (4 cho GLB). Tổng alpha của cả bốn mode được nâng lên bội số của kích thước batch (`regular`: 4).

Về region: non-GLB chạy batch 10 alpha với trần 5 batch/cặp và 5 batch toàn run theo nhóm; GLB chạy 4 alpha với trần 4 batch/cặp và 4 batch toàn run theo nhóm. `regular` chạy 4 alpha/batch và tối đa 4 batch toàn run. Một run trộn cả hai phải có tổng alpha chia hết cho `LCM(10, 4) = 20`, nên `ALPHA_COUNT` có thể bị nâng nhiều hơn so với run một region.

Riêng `spa-regular`: pool là **các bảng của `SPAlphas/`**, không phải catalog. `REGION`/`DELAY`/`UNIVERSE` thu hẹp pool đó, và run chốt **một** scope trước khi sinh alpha. Không scope nào còn lại (hoặc còn nhưng bảng dưới `SPA_MIN_LEGS = 9` dòng) ⇒ mail bị từ chối ngay, không tốn login.

---

## Mẫu thường dùng

**Một region, một theme, ngưỡng platform (mode `theme-regular`):**
```
MODE=theme-regular
REGION=USA
THEME_FIELD=earnings
FIELD_COUNTS=2,3
ALPHA_COUNT=20
WORKERS=8
SIM_MODE=multi
```

**Mọi region, mọi category (mode `regular`):**
```
MODE=regular
FIELD_COUNTS=2,3
ALPHA_COUNT=20
WORKERS=8
SIM_MODE=multi
```

**Trộn alpha đã đo của một scope (mode `spa-regular`):**
```
# --- scope & mode ---
MODE=theme-regular
REGION=USA
DELAY=1
UNIVERSE=

# --- field narrowing (empty = no narrowing) ---
THEME_FIELD=
SUB_CATEGORY=
DATASET=
NEUTRALIZATION=

# --- generation & submission ---
FIELD_COUNTS=3
ALPHA_COUNT=1000
WORKERS=4
SIM_MODE=multi
NUM_BATCH=8

# --- catalog cuts (empty = config default) ---
MIN_COVERAGE=0.6
MAX_VALUE_SCORE=3
MIN_VALUE_SCORE=1
UNDERUTILIZED_MODE=ON
MIN_ALPHACOUNT=
```

Các dòng `#` chỉ để chia nhóm chức năng, server bỏ qua im lặng. Tổng alpha = `len(FIELD_COUNTS) × ALPHA_COUNT` = 1000 ở ví dụ này.

Ở mode này `FIELD_COUNTS` không cần khai (bị ép về 1). Thiếu `REGION`/`DELAY`/`UNIVERSE` cũng chạy được: run rút đều một scope trong số bảng đã đủ `SPA_MIN_LEGS` dòng.

**Ví dụ đầy đủ — mọi knob đều có giá trị (ép tất cả, kể cả 5 knob catalog):**
```
MODE=theme-regular
REGION=USA
DELAY=1
UNIVERSE=TOP3000
THEME_FIELD=model
SUB_CATEGORY=model-valuation-models
DATASET=model109
NEUTRALIZATION=MARKET,SUBINDUSTRY
FIELD_COUNTS=2,3
ALPHA_COUNT=20
WORKERS=8
SIM_MODE=multi
MIN_COVERAGE=0.6
MAX_VALUE_SCORE=3
MIN_VALUE_SCORE=1
UNDERUTILIZED_MODE=ON
MIN_ALPHACOUNT=
```

Cặp scope ở ví dụ này là `USA` + `1` + `TOP3000` — một scope có thật. `model109` có ở `USA_1_*` nhưng **không có ở `USA_0_*`**, nên `DELAY=1` là bắt buộc ở đây: bỏ nó đi thì scope `USA_0_TOP3000` sẽ không còn dataset nào và run dừng bằng `ValueError`. Ba tầng catalog lồng đúng chiều (`model` ⊃ `model-valuation-models` ⊃ `model109`), nên không có xung đột giữa chúng.

**Chỉ một theme, mọi region (mode `theme`, ngưỡng 1.0):**
```
MODE=theme
THEME_FIELD=model
FIELD_COUNTS=2,3
ALPHA_COUNT=20
WORKERS=8
SIM_MODE=multi
```

---

## Dừng run đang chạy

Subject `BRAIN STOP` (riêng một mail), hoặc trả lời trong thread của mail `BRAIN RUN` với body chứa `BRAIN STOP`.

## Lấy kết quả potential giữa run (`report`)

Trả lời **trong thread** của run đang chạy với một dòng đúng `report` (không phân biệt hoa thường) — server gửi lại ngay một mail kèm các file `session_*_potential*.csv` của **run hiện tại** tính tới thời điểm đó, kèm số liệu tiến độ. Nhờ vậy bạn lấy được `alpha_id` để tự check/submit thủ công trên BRAIN trong lúc run vẫn mô phỏng tiếp. Lệnh chỉ đọc file trên đĩa, không dừng và không thay đổi run; không có run đang chạy thì server trả lời `No run is going.` và không đính kèm gì.

---

## Lỗi thường gặp

| Thông báo trả về | Nghĩa là |
|---|---|
| `region unknown: XXX` | region không có trong `config/scopes.yaml` |
| `theme field unknown: XXX` | categoryid không có trong [platform/categoryid.md](../../platform/catalog/categoryid.md) |
| `MODE unknown: XXX` | mode không hợp lệ (chỉ 4 mode ở trên) |
| `SIM_MODE unknown: XXX` | cách gửi không hợp lệ (chỉ `multi` / `single`) |
| `knob unknown: XXX` | tên knob không có trong danh sách — viết sai tên, hoặc dùng tên cũ (`THEME_MODE` → dùng `MODE`) |
| `FIELD_COUNTS must be between 1 and N for MODE=...` | vượt trần của mode (`theme` 3, `regular` 2, `spa-regular` 1), hoặc vượt trần platform 64 |
| `FIELD_COUNTS must be at least 3 for MODE=theme-regular` | `theme-regular` cần ít nhất 3 lá |
| `No scope left for MODE=spa-regular: …` | ba knob scope không chọn được bảng nào của `SPAlphas/` đủ `SPA_MIN_LEGS = 9` dòng; thông báo liệt kê riêng scope chưa có bảng, scope dưới sàn, và scope dùng được |
| `ALPHA_COUNT must be between 1 and 5000` | ngoài trần |
| `WORKERS must be between 1 and 16` | ngoài trần |
| `No scope left: …` | ba knob scope không khớp nhau, **hoặc** 5 knob catalog (`MIN_COVERAGE`, `MAX_VALUE_SCORE`, `MIN_VALUE_SCORE`, `UNDERUTILIZED_MODE`, `MIN_ALPHACOUNT`) làm rỗng pool drawable của mọi scope — mail bị từ chối, **không** tốn login |

Giá trị sai bị **từ chối ngay**, run không bắt đầu — không phải báo lỗi sau vài tiếng bên trong platform. Tên knob lạ cũng bị từ chối theo cùng cách: một knob bị nuốt là knob mà run **chạy bằng giá trị mặc định**, và người vận hành không được báo gì.

Tên cũ vẫn chạy: `THEME` (→ `THEME_FIELD`) và `THEME_MODE` (→ `MODE`) được quy về tên hiện hành.

---

## Cảnh báo về bảy knob

Các knob lọc pool theo scope, nên chúng phải khớp với nhau.

**Scope (`REGION`, `DELAY`, `UNIVERSE`)** — một region mà không còn scope nào sau khi lọc sẽ bị **prune** (in ra danh sách region bị prune), và nếu **không còn scope nào** thì **mail bị từ chối ngay**, không spawn run ⇒ **không tốn login**:

```
Không chạy được: No scope left: REGION=['ASI'], DELAY=[0] select no (region,
delay, universe) the platform accepts. Region bị lọc hết scope: ASI. Scope có
sẵn của region đó: ASI_1_MINVOL10M, ASI_1_MINVOL1M, ASI_1_TOP500.
```

**Catalog (`THEME_FIELD`, `SUB_CATEGORY`, `DATASET`)** — một category không có ở mọi scope: `option` chỉ có ở 12 scope, `imbalance` ở 10, `macro` ở 18. Một dataset có median **10/41 scope**, và **19 dataset chỉ có ở đúng 1 scope**. Ép một dataset ⇒ run chỉ sống được ở những scope có nó.

Cặp không khớp ở tầng catalog ⇒ **run báo lỗi trong thread của mail** (`Run dừng vì cấu hình không hợp lệ: …`) rồi gửi mail tổng kết kèm CSV của các alpha đã tạo được — **không** phải "run ra 0 alpha" trong im lặng. Xem [`Docs/platform/catalog/taxonomy.md`](../../platform/catalog/taxonomy.md) cho độ phủ đầy đủ.

Ba tầng catalog lồng nhau: `DATASET` ⊂ `SUB_CATEGORY` ⊂ `THEME_FIELD`. Ép tầng sâu tự động lọc tầng nông — `DATASET=model109` là đã ép cả `model` lẫn `model-mlai-models`.

**Pool quá nhỏ không chặn run** — alpha đó bị **skip** (không phải lỗi), và mail tổng kết ghi số skip cùng lý do:

```
Alphas của run: 0
Alphas bị skip: 45
    45  no_fields_in_scope (USA_1_TOP3000: MATRIX=0, VECTOR=0, GROUP=0)
```

`MODE=regular` **xoá cả bảy knob** trước khi kiểm, nên `MODE=regular` + `REGION=ASI` + `DELAY=0` **không** bị từ chối: đó là một run mọi region.

