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
THEME_FIELD=
FIELD_COUNTS=2
ALPHA_COUNT=20
WORKERS=8
```

Dòng trống `THEME_FIELD=` là **ý nghĩa**: *không lọc category nào cả* (rút field từ mọi category). Bỏ hẳn dòng thì run dùng mặc định của config — với `THEME_FIELD` mặc định cũng là `[]` nên không khác, nhưng `REGION` thì có khác (mặc định là `['GLB']`).

---

## Bảng knob

| Knob | Kiểu | Giá trị hợp lệ | Ghi chú |
|---|---|---|---|
| `MODE` | enum | `theme` / `regular` / `theme-regular` | `theme_regular` và `THEME_MODE` cũng chạy (alias). Xem bảng mode bên dưới. |
| `REGION` | list | `AMR, ASI, CHN, DEU, EUR, GBR, GLB, HKG, IND, KOR, USA` | nhiều region cách nhau bằng dấu phẩy. Rỗng = mọi region. |
| `THEME_FIELD` | list | `model, analyst, other, pv, fundamental, sentiment, risk, option, news, earnings, socialmedia, insiders, macro, shortinterest, institutions, imbalance` | rỗng = mọi category. |
| `FIELD_COUNTS` | int hoặc list int | `1`..`3`, ví dụ `2` hoặc `2,3` | số lá của expression. |
| `ALPHA_COUNT` | int | `1`..`200` | **số alpha MỖI entry của `FIELD_COUNTS`**, không phải tổng. |
| `WORKERS` | int | `1`..`16` | số worker process. |

### ⚠ `ALPHA_COUNT` là số alpha *mỗi* entry của `FIELD_COUNTS`

Tổng alpha của run = `len(FIELD_COUNTS) × ALPHA_COUNT`.

- `FIELD_COUNTS=2` + `ALPHA_COUNT=20` ⇒ **20 alpha**
- `FIELD_COUNTS=2,3` + `ALPHA_COUNT=20` ⇒ **40 alpha**

Mỗi alpha tốn 1 slot simulate của platform (giới hạn đồng thời 3, ~4 slot/ngày). Gửi mail thiếu `ALPHA_COUNT` ⇒ run dùng mặc định `45` ⇒ với `FIELD_COUNTS=2,3` là **90 alpha**.

---

## Ba mode

| Mode | `REGION` / `THEME_FIELD` | Ngưỡng `abs(sharpe)` | Ứng viên nằm ở file |
|---|---|---|---|
| `theme` (mặc định) | theo knob | `1.0` mọi delay | `session_theme_potential.csv` |
| `regular` | bị ép về rỗng — mọi region, mọi category | platform: `2.69` (D0) / `1.58` (D1); CHN `3.49` / `2.07` | `session_regular_potential_D0.csv` / `_D1.csv` |
| `theme-regular` | theo knob | như `regular` | `session_theme_regular_potential_D0.csv` / `_D1.csv` |

`MODE=regular` **bỏ qua** `REGION`/`THEME_FIELD` hoàn toàn. `theme-regular` thì theo knob như `theme` nhưng chấm điểm như `regular`.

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
```

**Mọi region, mọi category (mode `regular`):**
```
MODE=regular
FIELD_COUNTS=2,3
ALPHA_COUNT=20
WORKERS=8
```

**Chỉ một theme, mọi region (mode `theme`, ngưỡng 1.0):**
```
MODE=theme
THEME_FIELD=model
FIELD_COUNTS=2,3
ALPHA_COUNT=20
WORKERS=8
```

---

## Dừng run đang chạy

Subject `BRAIN STOP` (riêng một mail), hoặc trả lời trong thread của mail `BRAIN RUN` với body chứa `BRAIN STOP`.

---

## Lỗi thường gặp

| Thông báo trả về | Nghĩa là |
|---|---|
| `region unknown: XXX` | region không có trong `config/scopes.yaml` |
| `theme field unknown: XXX` | categoryid không có trong [platform/categoryid.md](../platform/categoryid.md) |
| `MODE unknown: XXX` | mode không hợp lệ (chỉ 3 mode ở trên) |
| `knob unknown: XXX` | tên knob không có trong danh sách — viết sai tên, hoặc dùng tên cũ (`THEME_MODE` → dùng `MODE`) |
| `FIELD_COUNTS must be between 1 and 3` | ngoài trần |
| `ALPHA_COUNT must be between 1 and 200` | ngoài trần |
| `WORKERS must be between 1 and 16` | ngoài trần |

Giá trị sai bị **từ chối ngay**, run không bắt đầu — không phải báo lỗi sau vài tiếng bên trong platform. Tên knob lạ cũng bị từ chối theo cùng cách: một knob bị nuốt là knob mà run **chạy bằng giá trị mặc định**, và người vận hành không được báo gì.

Tên cũ vẫn chạy: `THEME` (→ `THEME_FIELD`) và `THEME_MODE` (→ `MODE`) được quy về tên hiện hành.

---

## Cảnh báo về `THEME_FIELD` và `REGION`

`THEME_FIELD` lọc pool theo scope, nên phải khớp với `REGION` — `option` chỉ có ở USA, `macro` chỉ có ở GLB, `earnings`/`socialmedia`/`shortinterest`/`institutions` chỉ có ở USA. Cặp không khớp ⇒ run ra 0 alpha (không crash, không tốn quota).
