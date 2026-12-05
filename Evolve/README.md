# Evolve — ledger của cơ chế học

Thư mục này chứa **ledger** của cơ chế evolve: một dòng JSON cho mỗi alpha
mà run đã sinh ra và platform đã đo.

Mỗi dòng mang những gì alpha đó đã đọc (`datasetid`, `categoryid`, `type`),
các setting nó được đo với (`decay`, `neutralization`, `truncation`), arm của
nó (`uniform` | `weighted`), và **metric thô** của platform (`sharpe`,
`fitness`, `turnover`, `returns`, `drawdown`, `margin`, `checks[]`).

Ledger là **dữ liệu thô**, không phải điểm. Điểm được tính lúc ĐỌC ledger,
nên đổi cách chuẩn hóa không cần xóa file — chỉ cần đọc lại theo cách khác.

## Vì sao thư mục này không nằm trong git

Ledger là **sản phẩm của run**, không phải mã nguồn: nó được ghi thêm mỗi
ngày và sẽ phình theo thời gian. Cùng tiền lệ với `cache/` và `results/`.

Nhưng ledger là **dữ liệu nghiên cứu dài hạn** — giá trị của nó nằm ở chuỗi
thời gian, không có gì trong một file của một ngày nói được "chuyện gì đã
xảy ra với dataset này trong ba tuần". Nên nó **cần được sao lưu**.

## Cách sao lưu

Đặt `BRAIN_EVOLVE_DIR` trỏ ra ngoài repository:

```bash
export BRAIN_EVOLVE_DIR=/mnt/data/Brain-Alpha-Evolve
```

Thư mục đó sẽ được tạo ở lần ghi đầu tiên, nên không cần thủ tục setup:
một project vừa được move qua server khác sẽ bắt đầu với ledger rỗng thay
vì fail.

Mặc định (không set biến môi trường) ledger nằm ở `Evolve/` ngay gốc repo.

## Cảnh báo khi `git clean`

`git clean -fdx` xoá **mọi** thư mục gitignored, kể cả thư mục này. Ledger
sẽ mất. Hãy sao lưu nó ra ngoài repo, hoặc đừng chạy `git clean -fdx` khi
còn dữ liệu evolve trên đĩa.

## Vòng đóng

```
ledger  →  điểm (reward thô → shrinkage)  →  draw  →  ledger
```

Đây là **đường phản hồi duy nhất** từ metric của alpha về quyết định draw.
Không có đường nào khác.

## `weights.csv` — cache của draw

Bên cạnh ledger, thư mục này chứa `weights.csv`: **trạng thái** mà draw đọc,
là dạng rút gọn của ledger. Sáu tầng, mỗi tầng một dòng mỗi khoá:

| Tầng | Khoá |
|---|---|
| `region` | region |
| `delay` | region, delay |
| `universe` | region, delay, universe |
| `category` | region, delay, universe, category |
| `subcategory` | region, delay, universe, category, subcategory |
| `dataset` | region, delay, universe, category, subcategory, dataset, type |

Cột của một dòng: `n` (số mẫu), `mean_reward`, `mean_reward2` (trung bình của
reward và trung bình của bình phương nó — đủ để tính lại tổng và phương sai),
`updated_at`, và **`r`** — ngưỡng mà reward của dòng đó được đo.

**Giá trị ghi là reward THÔ** — khoảng cách giữa sharpe của alpha và ngưỡng
`r` của mode, delay, region của nó, **cộng** hai bonus: `1.2 × fitness/L_F` và
`1.5 × g(TO)` (xem `Functions/evolve/scoring.py`). Ở CHN, sharpe **giữ dấu** vì
alpha thua không thể đảo ngược. **Không trừ baseline**: một baseline cần hơn
một mẫu của ô bối cảnh, nên nếu trừ thì alpha đầu tiên của mỗi ô sẽ không
dạy được gì. Reward thô không cần baseline và nói ngay alpha đã vượt ngưỡng
của chính nó bao nhiêu.

**Chỉ arm `uniform` ghi vào cache.** Arm đều là phần ledger mà cơ chế **không**
tự chọn, nên là phần duy nhất nói được giá trị của dữ liệu mà không tự trả lời
câu hỏi của chính nó.

Cache được ghi **ngay khi alpha đo xong** — không chờ ô bối cảnh nào đủ mẫu.

Vì reward thô, hai region có **hai ngưỡng khác nhau** ⇒ reward của dataset CHN
và dataset USA **không cùng thang**. Đó là chủ ý: câu hỏi mà điểm trả lời là
"dataset này vượt ngưỡng của *thị trường của nó* bao xa", không phải "thị
trường nào dễ hơn".

## Đọc một dòng

| Trường | Nghĩa là gì |
|---|---|
| `arm` | `uniform` = alpha bốc field **hoàn toàn ngẫu nhiên**; `weighted` = alpha dùng trọng số attribution. Arm đều là nguồn duy nhất dạy cache. |
| `outcome` | Kết luận của dispatcher về alpha đó. `potential` = ứng viên; `sharpe_below_threshold` / `fitness_unmeasured` = không đạt. |
| `fields[]` | Các field alpha đọc, **đã dedupe theo dataset** (một dataset = một phiếu). Khoá attribution là `(datasetid, type)`. |
| `repeat_fields[]` | Field bị đọc lặp — **không** tính phiếu riêng, vì đó là cùng một field. |
| `sharpe`, `fitness`, `turnover`, `margin` | **Metric thô** của platform. Không phải điểm. |
| `settings` | `decay`, `neutralization`, `truncation` — cùng `mode`/`region`/`delay`, chúng tạo nên **ô bối cảnh** của alpha. |

**Điểm là tính LÚC ĐỌC, không phải lúc ghi.** Đổi cách chuẩn hóa reward thì chỉ cần
đọc lại ledger theo cách khác — không cần xoá file, không cần chạy lại platform.

## Cơ chế có bật chưa

**Đã bật, nhưng còn rất yếu.** Draw có trọng số bật ngay khi cache có dòng đầu
tiên; cache được **dựng lại từ ledger** nếu file không có. Với ledger hiện tại
(24 alpha, 2026-11-30) mọi hậu nghiệm đều có trung bình 0 — vì mỗi ô bối cảnh
chỉ có đúng 1 alpha arm đều — và draw **về mặt phân phối** vẫn đều.

Điều kiện để cơ chế học **có hiệu lực** (≥ 2 tuần dữ liệu, mỗi ô bối cảnh ≥ 5
alpha arm đều) **chưa** đạt — và code hiện **không** kiểm tra điều kiện đó.

Vì reward là **thô**, điều kiện này không còn chặn việc cache **có** số liệu: alpha
đều tiên của một ô đã ghi được ngay. Điều kiện chỉ còn quyết định **độ tin
cậy** của hậu nghiệm, không quyết định việc nó có số liệu hay không.

**Xác suất bốc là một lần rút Thompson, không phải trung bình.** `probabilities()`
của cache rút \(\theta\) từ hậu nghiệm của từng candidate rồi đưa qua softmax,
nên `mean_reward2` **có tác dụng**: nó nói "tầng này chắc chắn đến đâu". Một
candidate trông tốt nhưng mới quan sát 2 lần bị bốc **nhiều hơn** một candidate
tốt và quan sát 50 lần — thăm dò nhiều hơn khai thác. Lấy trung bình hậu nghiệm
làm giá trị softmax sẽ xoá mất thông tin bất định đó.

**Tỷ lệ arm đều phụ thuộc mode của run** (`const.uniform_arm_probability(mode)`):

| Mode | Tỷ lệ arm đều | Ghi `weights.csv`? |
|---|---|---|
| `theme` | **0.0** — 100% arm có trọng số | **không** — chỉ đọc |
| `regular` | `UNIFORM_ARM_PROBABILITY` (1.0) | có |
| `theme-regular` | `UNIFORM_ARM_PROBABILITY` (1.0) | có |

Mode `theme` là mode **khai thác**: nó đào đúng những alpha mà bảng trọng số
đang chỉ tới, nên nó **không được ghi lại** — một run dạy bảng từ chính alpha
của nó là tự trả lời câu hỏi của nó, và bảng sẽ trôi về phía những gì run đó
tình cờ vẽ ra. Bảng trọng số mà mode `theme` đọc là bảng mà một run **thu thập**
(mode `regular` / `theme-regular`) để lại.

## `weights.csv` — cache của draw (CÓ commit)

Khác với ledger, `weights.csv` **được commit** (`.gitignore`: `!/Evolve/weights.csv`).

| | Ledger | `weights.csv` |
|---|---|---|
| Vai trò | **lịch sử** — mọi alpha, mọi ngày | **trạng thái hiện tại** — cái draw đọc |
| Kích thước | phình vô hạn | nhỏ, có giới hạn (~4 500 dòng / ~200 KB sau 500 alpha) |
| Git | không commit | **commit** — để thấy cơ chế đang học gì |

**Sáu tầng, mỗi dòng là một ô của một tầng.** Khoá của tầng là **đường dẫn đầy đủ**
tới tầng đó, nên một tầng luôn được đọc trong ngữ cảnh của các tầng cha:

| Tầng | Khoá |
|---|---|
| `region` | `region` |
| `delay` | `region, delay` |
| `universe` | `region, delay, universe` |
| `category` | `region, delay, universe, category` |
| `subcategory` | `region, delay, universe, category, subcategory` |
| `dataset` | `region, delay, universe, category, subcategory, dataset, type` |

File chứa **số liệu thô** (`n`, `mean_reward`, `mean_reward2`), không chứa điểm. Điểm
và xác suất được dẫn xuất lúc đọc — nên đổi cách chuẩn hoá là đọc lại cùng một file
khác đi, không phải viết lại file.

Chỉ **process cha** ghi file này (sau khi ledger đã flush), và ghi **atomic** —
nếu không thì một crash giữa chừng để lại file hỏng.

Đặt `BRAIN_WEIGHTS_PATH` trỏ ra ngoài repository nếu muốn giữ nó ngoài git.

### Reward thô, không baseline

Số liệu trong cache là **reward thô**: khoảng cách giữa sharpe của alpha và
ngưỡng `r` của mode, delay, region của nó, **cộng** hai bonus `1.2 × fitness/L_F`
và `1.5 × g(TO)`.

**Không trừ baseline.** Một baseline cần hơn một mẫu của ô bối cảnh
`(mode, region, delay, neutralization, decay)` — nếu trừ, alpha đầu tiên của mỗi
ô sẽ không dạy được gì và cache sẽ đứng trống rất lâu. Reward thô không cần
baseline: nó nói ngay alpha đã vượt ngưỡng của **chính nó** bao nhiêu, và không
phụ thuộc vào việc alpha đó được đo trước hay sau.

**Reward của một alpha là `min(|sharpe|, 10) − r` cộng hai bonus `1.2·fitness/L_F`
và `1.5·g(TO)` — nhưng ở CHN thì sharpe giữ dấu.** Ở A-share, short bị hạn chế
và bất đối xứng (T+1, giới hạn giá, chi phí vay) nên
đảo dấu một alpha thua vẫn thua: `|sharpe|` không phải "độ mạnh của tín hiệu" mà là
"mức độ lệch". Platform cũng vậy — check `LOW_SHARPE` của alpha CHN so sánh sharpe
**có dấu**, nên alpha sharpe âm là FAIL. Với `|sharpe|`, CHN giữ xác suất bốc **cao
nhất** (0.110 so với 0.076 của USA) dù 14/16 alpha của nó thua lỗ; với sharpe có
dấu, CHN rơi xuống **thấp nhất** (0.071). Region nào giữ dấu thì khai báo ở
`const.SIGNED_REWARD_REGIONS`.

**Alpha có `|sharpe| > 10` không có reward** — nó bị **loại khỏi mô hình**, chứ
không bị cắt về 10. Một alpha có `|sharpe| = 350` bị cắt còn 10 vẫn là một alpha
không thật, và nó sẽ dạy cache một giá trị không có thật. Ngoài ra, alpha thiếu
`sharpe` / `fitness` / `turnover`, hoặc có turnover ngoài dải của platform, cũng
không có reward.

Hệ quả của việc dùng reward thô: **hai region có hai ngưỡng khác nhau**, nên
reward của dataset CHN và dataset USA **không cùng thang**. Trong một region thì
cùng thang (cùng `r`), nên so sánh dataset trong region vẫn đúng.

### Dựng lại từ ledger

`weights.csv` là dạng **dẫn xuất** của ledger. Nếu file bị mất (chuyển máy, `git
clean`), run sau **dựng lại** nó từ ledger — cùng cách một run sống đo: chỉ các
alpha **arm đều** được ghi, với reward thô và ngưỡng `r` của chúng.

