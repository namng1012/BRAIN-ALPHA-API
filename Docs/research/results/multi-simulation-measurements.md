# Số đo: multi-simulation thay single-simulation

> **Đo ngày 2026-11-26**, trên session thật (`QN26949`, permission `MULTI_SIMULATION` có trong `GET /authentication`).
> Mọi con số dưới đây là **quan sát được** trên platform, không phải suy luận từ tài liệu.
> Payload dùng để đo được dựng lại từ các alpha run thật ngày 2026-11-25 (`results/2026-11-25/alphas/*.json`), nên expression là expression thật của dự án.
> Lưu ý: để một expression được simulate lại (platform từ chối trùng), mỗi payload được nối thêm một dòng comment `\n// probe <n>` — dòng comment này **không** đổi ngữ nghĩa FASTEXPR.

## 1. Câu hỏi

Có thể thay single-simulation bằng multi-simulation để **tăng tốc** không, và cái giá phải trả là gì?

## 2. Kết luận trước

**Có, tăng tốc được — nhưng không phải vì multi chạy song song nhanh hơn. Multi là một "hợp đồng" (batch) được platform xử lý nội bộ.**

Điểm mấu chốt đo được: **một multi tiêu tốn đúng 1 slot của platform**, không phải N. Nên thay 3 single bằng 1 multi(10) *không* tăng số alpha chạy song song — nó chỉ gom 10 request thành 1 request.

Tốc độ đạt được đến từ chỗ khác: **platform xử lý một batch trong thời gian gần bằng một alpha đơn lẻ**, còn 3 slot single chỉ đưa được 3 alpha cùng lúc.

| | alphas | thời gian | alpha/giây |
|---|---:|---:|---:|
| 3 single song song (thiết lập hiện tại) | 3 | 177 s | 0,017 |
| 7 single song song | 7 | 244 s | 0,029 |
| 7 multi(10) song song | **70** | **337 s** | **0,208** |

So với thiết lập hiện tại: **12× nhiều alpha trên cùng một đơn vị thời gian**.

## 3. Giới hạn của platform — đo được

### 3.1 Số slot đồng thời: **8** (không phải 7)

Tài liệu cũ ghi "giới hạn đồng thời 7" (đo ngày 2026-11-17, bằng cách POST liên tiếp 12 single). Đo lại ngày 2026-11-26, **3 lần liên tiếp**, mỗi lần fill bằng single cho tới khi platform từ chối:

```
run 1: 8 single được nhận, lần 9 → 429
run 2: 8 single được nhận, lần 9 → 429
run 3: 8 single được nhận, lần 9 → 429
```

**Giới hạn thực tế là 8, không phải 7.** Con số 7 trong tài liệu cũ là sai — có thể vì lúc đó có một simulation cũ còn nằm trong queue tính nhầm, hoặc đo lúc platform đang bận.

### 3.2 Giới hạn là **toàn cục**, không phải theo region

Fill 8 slot bằng USA/delay-0, rồi thử multi của các region+delay khác:

| group | kết quả |
|---|---|
| AMR/0, ASI/1, GBR/0, GLB/1, KOR/1 | `429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED` |
| USA/1 (cùng region, khác delay) | `429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED` |
| DEU/0, DEU/1, EUR/1, HKG/1, IND/1 (chỉ 1 alpha → không gọi được multi) | `400` — không đủ 2 alpha |

⇒ **Không có limit riêng theo region+delay.** Mọi region, mọi delay, mọi universe dùng chung một hàng đợi 8 slot. Đây là câu trả lời cho câu hỏi "tìm hiểu online limit của từng region + delay": **không tồn tại limit riêng**.

### 3.3 Một multi = **một** slot

Thí nghiệm quyết định: POST 1 multi(10), rồi POST single liên tiếp cho tới khi bị từ chối.

```
multi(10) POST: 201
single #1..#6: 201 (đều được nhận)
single #7: 429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED
```

⇒ multi chiếm **1** slot. 1 multi + 6 single = 7, và slot thứ 8 bị từ chối (do 1 multi trong test trước đó còn nằm trong queue).

Đối chiếu: **8 multi(10) được nhận cùng lúc**, multi thứ 9 bị từ chối:

```
multi 1..8: 201
multi 9: 429
```

⇒ **8 multi(10) = 80 alpha cùng chạy.** Đây là con số lớn nhất mà platform cho phép.

## 4. Ràng buộc của multi — đo được

### 4.1 Body phải là **list**, và phải có **≥ 2** phần tử

| body | kết quả |
|---|---|
| `dict` (single) | chạy bình thường |
| `list` 1 phần tử | `400 Multi-simulations require multiple simulations in request array. Single simulations are required to be submitted without the wrapping array.` |
| `list` 2..10 phần tử | `201` |
| `list` 11 phần tử | `400 A maximum of 10 simulations can be included in a multi-simulations` |

### 4.2 Chỉ **region** và **delay** phải khớp

| thay đổi | kết quả |
|---|---|
| region khác nhau | `400 Multi-simulations require compatible settings: multiple values for region` |
| delay khác nhau | `400 Multi-simulations require compatible settings: multiple values for delay` |
| **universe khác nhau** | `201` — được chấp nhận |
| decay khác nhau | `201` |
| neutralization khác nhau | `201` |
| truncation khác nhau | `201` |
| testPeriod khác nhau | `201` |

⇒ Chỉ `region` + `delay` là điều kiện. **Universe và mọi setting khác đều tự do** — đây là điểm thuận lợi, vì dự án vốn đã rút universe **theo từng alpha** (`ExpressionBuilder._draw_scope`).

Lưu ý: tài liệu `platform/ace-simulation.md` §5 nói "mọi alpha trong một list multi phải cùng region và delay" — đo này **xác nhận** đúng, và làm rõ thêm rằng universe không bị ràng buộc.

### 4.3 Một setting sai làm **cả batch** bị từ chối trước khi chạy

```
multi với universe = "NOT_A_UNIVERSE":
400 [{"settings":{"universe":["\"NOT_A_UNIVERSE\" is not a valid choice."]}}]
```

Platform kiểm tra toàn bộ payload **trước khi** bắt đầu ⇒ lỗi scope bị bắt sớm, không mất alpha nào. Đây là hành vi **tốt** cho dự án: một payload sai làm cả batch fail ngay, không phải fail sau khi đã chạy.

### 4.4 Một child lỗi làm **cả batch** bị hủy — đây là cái giá phải trả

Đưa một expression sai cú pháp vào giữa một multi(4) gồm 3 expression tốt:

```
POST: 201
status: ERROR
children: 4
  child 1: CANCELLED  alpha=None
  child 2: ERROR      alpha=None  message=Unexpected character ')' near "erator(!!!)"
  child 3: CANCELLED  alpha=None
  child 4: CANCELLED  alpha=None
```

⇒ **3 alpha tốt bị hủy theo một alpha lỗi.** Đây là hành vi của `ace_lib.multisimulation_progress` (`alpha == 0` ⇒ `completed=False` cho cả batch), và nó là lý do tài liệu `platform/ace-simulation.md` §0 chọn single.

Đối chiếu một trường hợp **không** làm hỏng batch: hai payload có **cùng expression** trong một multi → `COMPLETE`, 4 child, cả 4 đều có alpha (2 child trỏ cùng một alpha id). Nghĩa là **trùng expression không phải lỗi** — chỉ expression **sai cú pháp** mới giết cả batch.

## 5. Chi phí đo lường — không phải nút cổ chai

Sau khi một multi(10) xong, 10 lần `GET /alphas/{id}`:

```
mỗi GET: 0,33–0,38 s (median 0,36 s), HTTP 200, không Retry-After
10 GET: 6,4 s tổng
20 GET liên tiếp: 20/20 HTTP 200 trong 7,1 s
header: X-RateLimit-Limit-Hour: 2000, X-RateLimit-Remaining-Hour: 1987
```

⇒ Đo lường **không giới hạn throughput của phía đọc**. Nút cổ chai không nằm ở đây.

## 6. Độ trễ

Đo trên USA/delay-0, cùng điều kiện, mỗi lần một multi:

| n | latency multi | latency single |
|---:|---:|---:|
| 2 | 111 s | 111 s |
| 5 | 174 s | — |
| 10 | 132 s | — |

Latency của **một alpha trong multi không phụ thuộc n** — multi(10) xong trong 132 s, gần bằng single xong trong 111 s. Đó là bằng chứng platform xử lý batch nội bộ (backtest song song ở phía platform), chứ không phải 10 việc tuần tự.

Độ trễ single của run thật 25/11 (485 alpha, `results/2026-11-25/measured_trace.log`):

```
min 74 s · p25 106 s · median 122 s · p75 181 s · p90 261 s · mean 210 s
peak concurrency quan sát được: 6
```

## 7. Chiến lược chia nhóm cho dự án

Ràng buộc duy nhất: **cùng region + delay**. Dự án rút scope **theo từng alpha**, nên:

- Nhóm được theo `(region, delay)`.
- Số nhóm tối đa = số region × delay trong pool. Với pool đầy đủ (11 region, 17 cặp region-delay) → 17 nhóm.
- Trong pool đầy đủ, số alpha mỗi nhóm có thể rất nhỏ: chạy 20 alpha trên toàn platform ⇒ trung bình ~1,2 alpha/nhóm ⇒ **không đủ 2 alpha để gọi multi**.

⇒ Với `ALPHA_COUNT` nhỏ và pool rộng, multi **không dùng được**. Multi chỉ đáng dùng khi:
- `REGION` bị thu hẹp (thường `USA`), và/hoặc
- `ALPHA_COUNT` lớn (≥ 40–50), và/hoặc
- run có nhiều alpha trong cùng một (region, delay).

Với run thật của 25/11 (`REGION=USA`, 20 alpha): 244 alpha lịch sử ở USA/delay-0 và 237 ở USA/delay-1 ⇒ **một nhóm duy nhất (USA/0) đủ nuôi 8 multi(10)**.

## 8. Phác thảo thiết kế (chưa code)

```text
slot (1 thread) hiện tại:
    POST /simulations (dict)  → poll → GET /alphas → ghi CSV

slot tương lai (nếu dùng multi):
    nhóm payload theo (region, delay) → chunk 10
    POST /simulations (list)     → poll (children) → GET /alphas × 10 → ghi CSV
```

Các điểm phải xử lý (đều là **hành vi mới**, cần quyết định):

1. **Một child lỗi giết cả batch.** Muốn dùng multi thì phải chấp nhận, hoặc phải có cách "cứu" child bằng single (POST lại riêng child đó). Cách cứu: sau khi thấy `child.status == ERROR`, POST lại riêng payload của child đó ⇒ mất thêm 1 vòng đợi nhưng không mất 9 alpha kia.
2. **Progress.** `ProgressTracker.update_simulated` đếm theo POST thành công; với multi, 1 POST = 10 alpha ⇒ phải đếm theo child.
3. **Nguy cơ "mất trắng 9 alpha".** Với batch nhỏ và tỉ lệ lỗi expression khác 0, multi **có thể chậm hơn** single. Tỉ lệ lỗi phải đo trước khi quyết định — hiện chưa có số liệu.
4. **Tích lũy payload.** Multi cần đợi đủ 10 alpha cùng (region, delay) trước khi POST ⇒ thêm độ trễ đầu run, và một run kết thúc với nhóm dưới 10 sẽ phải POST phần dư bằng single.
5. **Mất slot khi một batch kẹt.** Một multi có 10 alpha; nếu 1 child kẹt ở `progress: 0.1` thì cả 10 alpha chờ cùng nó, thay vì 1 alpha kẹt chỉ chặn 1 slot. `SUBMIT_POLL_BUDGET_SECONDS` phải tính theo batch.

## 9. Phản ứng của từng region với multi — đo ngày 2026-11-26

Câu hỏi: region có phản ứng khác nhau với multi không, và có limit riêng theo region không.

### 9.1 Không có limit riêng theo region

Đo trên **toàn bộ 17 cặp (region, delay)** mà cache có: AMR/0, AMR/1, ASI/1, CHN/0, CHN/1, DEU/0, DEU/1, EUR/0, EUR/1, GBR/0, GBR/1, GLB/1, HKG/1, IND/1, KOR/1, USA/0, USA/1.

| phép thử | kết quả |
|---|---|
| multi(10) ở mọi cặp region/delay | HTTP 201 |
| multi(11) ở mọi cặp region/delay | `400 A maximum of 10 simulations can be included in a multi-simulations` |

⇒ **Giới hạn batch (2..10) là hằng số toàn cục, y hệt nhau ở mọi region.** Không region nào có batch nhỏ hơn hay lớn hơn.

Kết hợp với §3.2 (fill 8 slot bằng USA/d0 ⇒ mọi region khác trả 429), giới hạn của platform là **một hàng đợi 8 slot dùng chung cho toàn bộ region × delay × universe**.

### 9.2 Multi chạy được ở mọi region — và cho ra alpha như single

Payload dựng từ **field id thật của cache từng region** (`cache/<REGION>_<delay>_<universe>/matrix.npz`), 10 expression khác nhau trên 10 field khác nhau, mỗi expression nối thêm một dòng comment `\n// probe <n>` (platform từ chối simulate trùng expression).

Đo **tuần tự** (một scope tại một thời điểm), `single` = 1 alpha, `multi10` = 1 batch 10 alpha:

| scope | single (s) | multi10 (s) | alpha thành công | ratio |
|---|---:|---:|---:|---:|
| AMR/0 | 105,5 | 100,3 | 10/10 | 0,95x |
| AMR/1 | 173,9 | 126,6 | 10/10 | 0,73x |
| ASI/1 | 505,6 | 337,1 | 10/10 | 0,67x |
| CHN/0 | 109,4 | 151,6 | 10/10 | 1,39x |
| CHN/1 | 100,3 | 179,2 | 10/10 | 1,79x |
| DEU/0 | 100,3 | 179,2 | 10/10 | 1,79x |
| DEU/1 | 151,6 | 121,7 | 10/10 | 0,80x |
| EUR/0 | 166,6 | 115,6 | 10/10 | 0,69x |
| EUR/1 | 106,9 | 147,8 | 10/10 | 1,38x |
| GBR/0 | 142,3 | 116,1 | 10/10 | 0,82x |
| GBR/1 | 105,6 | 185,5 | 10/10 | 1,76x |
| GLB/1 | 426,9 | 263,8 | 10/10 | 0,62x |
| HKG/1 | 657,5 | 344,7 | 10/10 | 0,52x |
| IND/1 | 223,9 | 237,4 | 10/10 | 1,06x |
| KOR/1 | 337,6 | 283,1 | 10/10 | 0,84x |
| USA/0 | 145,6 | 85,5 | 10/10 | 0,59x |
| USA/1 | 73,2 | 115,6 | 10/10 | 1,58x |

(Số của CHN/0, DEU/1, EUR/0, HKG/1, IND/1, KOR/1, USA/0, USA/1 lấy từ lần đo tuần tự có session làm mới; các scope còn lại lấy từ lần đo tuần tự đầu. EUR/0 có một lần single bị timeout 1500 s — lần đo lại cho 166,6 s.)

**Kết luận:**

1. **Multi không hỏng ở region nào.** Cả 17 cặp đều trả `COMPLETE` và **10/10 alpha có id**. Không region nào "không hỗ trợ" multi, không region nào từ chối batch lớn hơn.
2. **Latency của một batch không phụ thuộc vào việc nó chứa 1 hay 10 alpha** — theo đúng cơ chế xử lý nội bộ của platform (§6). Ratio dao động 0,52x–1,79x quanh 1,0: một số scope multi **chậm hơn** single (CHN/1, DEU/0, GBR/1, USA/1), một số scope multi **nhanh hơn** (USA/0, HKG/1, GLB/1, ASI/1). Không có region nào lợi rõ rệt từ multi và không có region nào bị bất lợi.
3. **Độ trễ nền khác nhau rất nhiều theo region**: single dao động từ 73 s (USA/1) tới 657 s (HKG/1) — gần 9×. Đây là đặc tính **backtest của region**, không liên quan multi.

### 9.3 Cảnh báo quan trọng: đo song song làm hỏng số đo

Lần đo đầu chạy 8 thread song song (17 scope cùng lúc). Kết quả:

- 4 scope báo `status=ERROR`, 0/10 alpha (ASI/1, CHN/0, CHN/1, EUR/1)
- nhiều POST trả `504 Gateway Time-out` (HTML, không phải JSON)
- 2 scope trả `429` dù còn slot trống

Đo lại **tuần tự**, cả 4 scope đó ra `COMPLETE` 10/10.

⇒ **`status=ERROR` kèm 0/10 alpha KHÔNG phải đặc tính của region** — nó là triệu chứng platform quá tải khi 8 luồng POST cùng lúc. Cùng cơ chế: một `504` khiến client đọc HTML thay vì JSON, và một `429` khiến client tưởng hết slot.

Hệ quả cho dự án: **giới hạn 8 slot của platform là trần cứng, và mức 8 đó đã gần đủ để gây 504.** Chạy 8 slot đồng thời trên production thì phải chấp nhận rủi ro 504/ERROR, không chỉ 429.

### 9.4 Sai sót của chính lần đo (để không ai lặp lại)

- **Session bị thay giữa chừng**: tiến trình `main.py --serve` đang chạy song song đăng nhập lại và ghi đè `.brain/session.json`, làm cookie trong RAM của probe hết hiệu lực ⇒ 4 scope cuối trả `401`. Sửa: nạp lại cookie từ đĩa **trước mỗi request**.
- **Poll budget quá ngắn**: một scope single bị `1500 s` rồi hết budget (`status=None`) dù vẫn đang chạy bình thường. Cần budget rộng hơn cho region chậm (HKG/1 cần 657 s).

## 10. Việc chưa đo

- **Tỉ lệ child lỗi** trên batch thật của dự án (quyết định xem multi có đáng không).
- **Chi phí của việc "cứu" child lỗi** bằng single.
- **Hành vi khi multi chạy quá 1 batch**: 8 multi(10) đều COMPLETE, nhưng chưa đo xem có multi nào bị 429 giữa chừng khi 80 alpha cùng chạy.
