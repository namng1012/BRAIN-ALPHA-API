## 2026-10-21T15:53:16Z | methodology | score: 7

**Decision:** Re-authenticate only when the cached session has less than 2000 seconds of validity left; reuse the cached JWT otherwise.

**Alternatives considered:**
- Re-login on every run — rejected, hits the 5 logins/minute rate limit and risks an account lockout.
- Persist the JWT with an absolute expiry timestamp read from the token payload — rejected, the `exp` claim is not the same clock as the server-side session expiry, and a stale-but-unexpired JWT would still 401 mid-run.
- Trust the cached cookie without probing — rejected, a dead session would surface as a confusing 401 on the first real API call instead of at the login gate.

**Rationale:** The 2000-second threshold is the same constant used by `ace_lib.check_session_and_relogin` in `Docs/ACE_API__Gold_/ace_lib.py`, so re-auth happens while the session is still alive rather than after it dies. The probe itself is a cheap `GET /authentication` and does not count against the login rate limit.

**Impact on reported results:** None — this affects only session lifecycle, not any simulation or metric. It does mean a run started more than ~4 hours after the last login will trigger one persona flow, which is the intended behaviour.

**Sentiment:** 7 — defensible via the existing ACE convention, and it prevents a silent account lockout.

## 2026-10-21T16:47:38Z | methodology | score: 7

**Decision:** Treat the BRAIN scope space as the 44 tuples enumerated by the `OPTIONS /simulations` tree, and treat the universe name as **scoped to its region** rather than a global key.

**Alternatives considered:**
- Probe `/data-sets` + `/data-fields` to discover which scopes have data — rejected, it costs 88 requests and cannot separate "invalid scope" from "empty scope", so the resulting scope set would be data-dependent rather than platform-defined.
- Key everything by universe name alone (21 names) — rejected, `TOP3000` exists under both USA and GLB, `MINVOL1M` under both GLB and ASI, and `TOP500` under four different regions; the same name denotes different instruments, so any per-scope statistics would be silently merged.

**Rationale:** The platform publishes the admissible scope set in the `OPTIONS` payload, which is the authoritative and cheapest source. Keeping the tuple `(region, delay, universe)` as the unit of analysis is what makes per-region and per-delay comparisons meaningful later; collapsing to universe names would conflate instruments across markets and make the resulting counts non-comparable.

**Impact on reported results:** Any "how much data is available" figure must be stated per scope and labelled with the full tuple. Aggregating across the 44 scopes double-counts fields that exist in several universes within the same region, so a raw sum of per-scope field counts is **not** a catalog size and must not be reported as one.

**Sentiment:** 7 — affects how the data-availability baseline for the paper is defined, and the universe-name collision is a silent-wrong-answer trap.

## 2026-10-21T16:51:19Z | methodology | score: 8

**Decision:** Report the data-availability baseline as a **per-scope** figure (`EQUITY / USA / delay 1 / TOP3000` → 286 datasets, 75 926 data fields), never as a platform-wide total.

**Alternatives considered:**
- Sum `n_datafields` over all 44 scopes — rejected, the same field id appears in several universes of the same region and across regions, so the sum counts each field many times and is not a catalog size.
- Deduplicate by field `id` across all scopes — deferred, it is the correct catalog size but needs a full 88-request sweep, which currently fails on the missing retry in `BrainData._get`.
- Quote the 75 926 figure without its scope label — rejected, a bare number invites the reviewer to read it as platform-wide.

**Rationale:** 75 926 fields over 286 datasets, of which 18 971 are `Model` and 12 825 are `Price Volume`, describes **one liquid equity universe**, not the platform. `Model` dominating at ~25 % means a large part of the catalog is user-trained published models rather than raw vendor data — which changes how "available features" should be characterised in the paper. `Fundamental` (11 041 fields, 23 datasets) is the cleanest semantic group for a defensible baseline because it is vendor financial-statement data with no model or sentiment dependence.

**Impact on reported results:** The baseline is only defensible if labelled with the full tuple `EQUITY/USA/1/TOP3000`. A per-region figure must not be compared to this USA-only number without saying so, and if the paper later claims breadth across regions the scope tuple must be reported next to every count.

**Sentiment:** 8 — this is the number a reviewer will ask about first, and mislabelling it as platform-wide would be a factual error in the paper.

## 2026-10-21T17:21:58Z | methodology | score: 8

**Decision (đính chính entry trước):** `universe` **không** phải là tham số lọc tập field — nó là tham số chọn *tập instrument* để backtest. Frame hiệu dụng của catalog là **cặp `(region, delay)`**, không phải tuple 4 thành phần.

**Bổ sung (2026-10-22, đo trên cache thật của `main.py`):** nhận định "frame = `(region, delay)`" phải đọc là *"frame = tập **field id**"* — **không** phải "frame = cả nội dung metadata". Đo trên 16 scope đã cache: 16 folder nhưng chỉ **7 `catalog_frame_id` distinct**. `EUR/0/{TOP400,TOP1200,TOP2500,TOP800,TOPCS1600}` có **cùng id và cùng `coverage`/`dateCoverage`** (5 universe → 5 folder, 1 catalog). Nhưng `ASI/1/{TOP500,MINVOL1M,MINVOL10M}` có **cùng id nhưng `coverage` khác ở 1 274 / 15 755 dòng**, và đa số là `TOP500 = 0.0` → `MINVOL1M = 1.0/0.96/0.9` (999 dòng), tập trung ở `pv37` (622), `analyst14` (147), `analyst4` (104). ⇒ `coverage` là **tỉ lệ phủ trên tập instrument của universe đó**, và với `MINVOL1M`/`TOP500` (cùng top ~N theo tiêu chí khác nhau) việc một field không có trong `TOP500` là có thật.

**Alternatives considered:**
- Bỏ qua, coi mọi scope cùng `(region, delay)` là giống hệt nhau (như entry trước) — rejected, sai ở `ASI/1`: `ASI_1_TOP500` có **7 541** field eligible ở `MIN_COVERAGE=0.7`, `ASI_1_MINVOL1M` có **8 161**; tập eligible lệch **626 vị trí** (`|A−B|=3`, `|B−A|=623`).
- Xem `coverage` là thuộc tính không đổi của field — rejected, đo trực tiếp trên cache.
- Gộp 41 scope thành 16 catalog để tiết kiệm tải — deferred, xem entry 2026-10-22T15:46 về weighting.

**Rationale:** `coverage` là tỉ lệ phủ theo universe, nên nó là **thành phần của frame**, không phải metadata cố định. Frame đầy đủ = `(region, delay, universe)` + `catalog_frame_id`, và phải kèm cả fingerprint của tập eligible nếu muốn tái lập *đúng tập field lấy mẫu được*.

**Impact on reported results:** Mọi tỷ lệ "eligible / catalog" phải tính **trong scope đã ghi nhãn**, không được gộp 41 scope rồi chia tổng: `grand_eligible / grand_total` hiện in trong `main.py:193` cộng dồn 41 scope, tức **đếm trùng cùng một field 5–6 lần**. Đây là con số scope-field, không phải catalog size — khác hẳn khi claim "số field dùng được".

**Sentiment:** 8 — sửa một nhận định đã ghi vào `Docs/random-field-pipeline-proposal.md` §2 và vào `Diary/methodology.md`; frame sai thì mọi tỷ lệ eligible sau đó sai.
- Giữ tuple `(region, delay, universe)` làm đơn vị phân tích (như entry 16:51) — rejected, đo overlap thực tế: `USA/1/TOP3000` và `USA/1/TOP500` trả về **cùng một tập 75 926 id** (Jaccard 1.000). Universe không đổi tập id.
- Dùng `dataset` (286) làm frame thứ cấp thay vì `field` — deferred, chưa rõ có hợp với mục tiêu "3 field ngẫu nhiên" hay không.

**Rationale:** Đo trực tiếp trên tập id cho thấy `delay` mới là chiều cắt mạnh (82 % field chỉ ở delay 1; intersection `USA/1` ∩ `USA/0` = 13 547) và `region` gần như tách rời (Jaccard 0.239 với EUR). `ALL/delay 1/LARGE` rỗng. Nghĩa là: universe quyết định *backtest trên tập instrument nào*, còn `(region, delay)` quyết định *field nào tồn tại*.

**Impact on reported results:** Mọi figure "số field trong scope" phải gắn `(region, delay)`; gắn thêm `universe` thì vẫn đúng nhưng gây hiểu nhầm rằng universe đóng vai trò lọc. Entry `16:51` giữ nguyên phần "per-scope, không cộng dồn" — phần đó vẫn đúng; chỉ cần hiểu là dedup theo `id` **trong từng cặp `(region, delay)`**, không phải trong 44 scope.

**Sentiment:** 8 — corrects a claim already written into `Docs/platform/catalog/data-description.md`; a wrong unit of analysis propagates into every count downstream.

## 2026-10-21T17:21:58Z | methodology | score: 7

**Decision:** Với câu hỏi "cho tôi 3 data field ngẫu nhiên", **không dùng một tiêu chí lọc duy nhất** — mọi lựa chọn lọc đều là quyết định nghiên cứu và phải báo cáo kèm, không ẩn.

**Alternatives considered:**
- Lọc theo `coverage ≥ 0.5` (đề xuất v1) — bỏ 5 565 field, còn ~70 361. Rủi ro: đây là tiêu chí *do ta chọn*, nên "random trong 70 361" không còn là random trong catalog.
- Không lọc gì ngoài `coverage == 0` — trung thực hơn về mặt phân phối, nhưng 82 field chết vẫn vào frame và mọi draw có xác suất nhỏ rơi vào chúng.
- Lọc `userCount > 0` (bỏ 25 549 field) — rejected as a silent default: field được dùng nhiều thường là field tốt → bỏ nó là survivorship bias theo hướng *tăng* tỉ lệ thành công, và phải nêu rõ trong paper.
- Lọc theo `dateCreated` gần đây — rejected, 22 736 field sinh trong 2026-03 và 4 042 trong 2026-04 → lọc theo thời gian tạo là data-snooping risk khi backtest trùng kỳ.

**Rationale:** Mỗi bộ lọc khác nhau trả lời một câu hỏi khác nhau và cho ra "random baseline" khác nhau. Bởi vậy frame phải được **ghi rõ trong output** (số field eligible, tỉ lệ lọc, phân phối category sau lọc) để người đọc biết baseline này là baseline của *frame nào*.

**Impact on reported results:** Bảng kết quả phải kèm cột mô tả frame (eligible count, filter đã dùng). Claim "random 3 field" chỉ có nghĩa cùng với claim "random 3 field trong frame F", và F phải được nêu.

**Sentiment:** 7 — this is the "sampling frame" question every reviewer of an empirical paper asks first.

## 2026-10-22T06:42:00Z | methodology | score: 8

**Decision:** Với câu hỏi "khi `valueScore` tăng/giảm thì có gì thay đổi", **đo theo từng nhóm `valueScore` (bảng mean-per-level + crosstab) thay vì suy đoán định nghĩa**. Vì `valueScore` là biến phân loại thứ tự 1–7 và chỉ có 1 quan sát ở mức 7, không dùng được hồi quy tuyến tính.

**Alternatives considered:**
- Suy đoán từ tên + tài liệu chính thức — rejected: BRAIN không publish định nghĩa `valueScore`, sẽ ra khẳng định không nền tảng.
- Chỉ báo cáo Pearson — rejected: che mất quan hệ phi tuyến; kết quả cho thấy nhánh "giảm" mạnh hơn nhánh "tăng", Pearson không nắm được.
- OLS trên 286 điểm — rejected: `alphaCount` cực lệch (5.6M vs 6), residuals vi phạm giả định. Đã log1p trước khi so sánh.

**Rationale:** Cách trung tính nhất là chỉ báo cáo cái quan sát được, không gán nhãn cơ chế khi chưa có bằng chứng — dạng "describe before you explain".

**Impact on reported results:** Nếu ai dùng `valueScore` như proxy "chất lượng dataset", kết quả này **phủ nhận** cách hiểu đó: `valueScore` cao gắn với dataset *ít* dùng hơn, *nhỏ* hơn, độ phủ *thấp* hơn; nhưng lại gắn với `pyramidMultiplier` cao hơn và được cập nhật gần đây hơn. Chưa kết luận được "mới" vs "tốt" — cần dữ liệu theo thời gian mới tách được.

**Kết quả đo (286 dataset, `EQUITY/USA/1/TOP3000`):**

| valueScore | n | pyramidMultiplier | coverage | fieldCount | alphaCount (median) | vector_share | updated 6 tháng |
|---|---|---|---|---|---|---|---|
| 1 | 56 | 1.159 | 0.800 | 363 | 13 340 | 0.285 | 0.66 |
| 2 | 64 | 1.208 | 0.844 | 305 | 2 502 | 0.315 | 0.58 |
| 3 | 70 | 1.239 | 0.797 | 237 | 501 | 0.358 | 0.63 |
| 4 | 48 | 1.248 | 0.762 | 253 | 176 | 0.401 | 0.75 |
| 5 | 33 | 1.364 | 0.730 | 175 | 74 | 0.617 | 0.82 |
| 6 | 14 | 1.350 | 0.726 | 111 | 47 | 0.458 | 0.93 |
| 7 | 1 | 1.400 | 0.438 | 8 | 6 | 1.000 | 1.00 |

Tổng `alphaCount` toàn scope: vs=1 → 5 609 938; vs=7 → 6. `pyramidMultiplier` **lồng nhau** theo `valueScore` (vs=1 có đủ 5 mức 1.0–1.4; vs=7 chỉ 1.4) → không phải hàm xác định của nhau.

**Sentiment:** 8 — đảo ngược cách hiểu mặc định về `valueScore`, ảnh hưởng trực tiếp tới cách chọn dataset cho mọi experiment sau này.

## 2026-10-22T07:20:00Z | methodology | score: 7

**Decision:** Hạ `RELOGIN_THRESHOLD_SECONDS` từ 2000 xuống **1000** (≈ 17 phút) trong `Functions/login.py`.

**Alternatives considered:**
- Giữ 2000s như `ace_lib.check_session_and_relogin` — rejected: đệm 33 phút là quá nhiều so với thời lượng quan sát thực tế của một lần chạy, và mỗi lần login đều tiêu tốn quota (5 lần/phút, 25 lần/ngày theo Persona).
- Suy ra threshold động từ `X-RateLimit-Remaining-*` header — rejected: header này báo rate limit của endpoint, không phải thời hạn session; hai khái niệm khác nhau.
- Bỏ `check_login()` live probe, chỉ so timestamp cache — rejected: `exp` trong JWT không cùng clock với session expiry phía server (đã loại ở entry 2026-10-21).

**Rationale:** Ngưỡng phải lớn hơn thời lượng tối đa của một lần chạy để không bao giờ thấy session chết giữa chừng. Quan sát được trong log: các lần chạy `main.py` kéo dài vài phút, session còn sống 1300–13700 s. 1000 s giữ được đệm ~17 phút — đủ cho một lần chạy thực tế — đồng thời giảm số lần phải login lại so với 2000 s. Đây là hằng số *vận hành*, không ảnh hưởng bất kỳ con số báo cáo nào.

**Impact on reported results:** None. Tác động duy nhất là số lần persona flow được kích hoạt. Với ngưỡng 1000 s, một run bắt đầu cách lần login gần nhất hơn ~17 phút sẽ login lại (trước đây là ~33 phút).

**Sentiment:** 7 — thay đổi nhỏ nhưng cần được nêu trong paper vì nó quyết định số lần chạy có thể thực hiện trong một ngày mà không bị khóa account.

## 2026-10-22T08:27:00Z | methodology | score: 7

**Decision:** Cache catalog trên **đĩa vật lý** dạng `.npz` columnar theo lưới (cột × block 8192 dòng), kèm `frame_id = sha256(sorted(field_ids))[:8]` trong metadata; tập eligible lưu **riêng** dưới dạng `.npy` chỉ chứa row position.

**Alternatives considered:**
- Giữ CSV — rejected: đọc 3 dòng cũng phải parse cả file; CSV không giữ được thứ tự dòng như một khái niệm, nên "lấy vài dòng" không có nghĩa.
- Parquet + `pyarrow` — rejected: cần dependency mới, và parquet cho lazy *row group* nhưng không cho tổ hợp "block × cột" tự do như npz; đổi dependency để lấy lợi ích nhỏ hơn giá trị.
- 1 file npz per (cột, block) — rejected: 47 706 × 19 dòng → hàng trăm file, quản lý file nặng hơn lợi ích.
- Lưu eligible dưới dạng CSV riêng — rejected: nhân bản dữ liệu, và phải parse lại đúng cái ta muốn bỏ.
- Nén toàn bộ 1 array lớn — rejected: một member = một lần giải nén toàn bộ, mất đúng lợi ích lazy.

**Rationale:** Yêu cầu là "chỉ load các idx cần thiết". Điều đó đòi hỏi hai điều kiện: (i) một tập chỉ số dòng tồn tại được ngoài bảng dữ liệu (→ `.npy` row position), và (ii) địa chỉ hóa giữa chỉ số dòng và byte trên đĩa mà không phải parse (→ lưu theo block, block = member). `frame_id` ghi vào metadata để một run sau có thể xác nhận nó đang chạy trên đúng snapshot catalog, không chỉ "đúng seed".

**Impact on reported results:** Không đổi bất kỳ con số nào. Nhưng nó làm *có thể* chốt `frame_id` cho mọi lần lấy mẫu — một điều kiện tiên quyết đã nêu ở `Docs/random-field-pipeline-proposal.md` §7 và chưa có cơ chế thực thi. Lưu ý: cache là snapshot của thời điểm tải; catalog có dòng chảy mạnh (4 042 field mới trong 2026-04) nên `frame_id` phải được báo cáo cùng mọi kết quả.

**Sentiment:** 7 — là quyết định hạ tầng quyết định khả năng tái lập, không đổi kết quả; cần nêu rõ trong paper rằng frame được đóng băng bằng content-hash.

## 2026-10-22T09:27:00Z | methodology | score: 7

**Decision:** Loại region `ALL` khỏi scope space, và **enumerate** toàn bộ 41 scope hợp lệ thay vì mô tả cấu trúc lồng của API.

**Alternatives considered:**
- Giữ `ALL` — rejected: `ALL` không phải một equity market region mà là phân tách theo size của toàn platform; universe của nó (LARGE / MEDIUM / SMALL) không dùng được cho region nào khác. Nếu để vào, sampling sẽ sinh scope có ý nghĩa khác hẳn (cross-section toàn bộ platform thay vì một thị trường).
- Giữ cây `region → delay → universe` như API — rejected: không phục vụ mục tiêu lấy mẫu. Yêu cầu thực tế là "random một scope hợp lệ", mà cây bắt buộc phải biết region trước mới biết delay hợp lệ → 3 bước lồng nhau, mỗi bước là một phép lọc có thể rỗng.
- Liệt kê 462 tổ hợp phẳng (11 × 2 × 21) rồi lọc — rejected: 421 scope không tồn tại; nếu lọc sai thì im lặng sinh ra scope giả.
- Suy ra tập universe chung cho mọi region — rejected: universe phụ thuộc region (TOP3000 có ở USA và GLB nhưng không có ở EUR).

**Rationale:** Kiểm chứng trên live API: tập universe của một region **giống hệt nhau ở mọi delay** mà region đó hỗ trợ (cả 11 region, không ngoại lệ). Nghĩa là lồng của API chỉ là artefact của settings widget chứ không phải ràng buộc dữ liệu → phép cross product `{region} × {delays(region)} × {universes(region)}` **không mất scope nào**. Enumerate kết quả đó thành 41 dòng phẳng: mỗi dòng hợp lệ *by construction*, nên lấy mẫu là một draw duy nhất và không cần bước kiểm tra sau draw.

**Impact on reported results:** Không có con số nào đổi — đây là định nghĩa tập scope, không phải phép đo. Điều cần nêu khi báo cáo: draw đều trên 41 scope là **uniform trên scope**, không uniform trên region (USA 12/41 ≈ 29 %, KOR và IND mỗi region 1/41 ≈ 2.4 %). Nếu mục tiêu là phủ đều các thị trường thì phải draw 2 tầng, và đó là quyết định sampling chưa chốt. `ALL` bị loại là một quyết định định nghĩa tập, cần được nêu rõ vì nó thu hẹp scope space từ 44 xuống 41.

**Sentiment:** 7 — flatten được là có điều kiện (verify trên toàn bộ region, không phải suy ra từ vài ví dụ), và loại `ALL` là quyết định định nghĩa tập mà reviewer sẽ hỏi.

## 2026-10-22T15:46:39Z | methodology | score: 9

**Decision:** Khi lấy mẫu trên 41 scope, **phải ghi rõ đây là uniform trên scope, không phải uniform trên catalog** — và phải báo cáo cái giá của sự khác biệt đó thay vì coi là vô hại.

**Alternatives considered:**
- Draw uniform trên 16 catalog (`(region, delay)`) để mỗi field-set được chọn đều nhau — rejected (chưa quyết định, nhưng đây là ứng viên chính): 41 scope phủ **16** catalog khác nhau, nên draw uniform trên scope **tăng trọng số** cho catalog nhiều universe.
- Draw uniform trên 16 catalog, mỗi catalog lại chọn 1 universe uniform — chưa chốt, xem entry kế.
- Tuyên bố "uniform trên 41 scope" là đủ trung thực — rejected, con số 53.7 % là đủ để reviewer hỏi ngay.

**Rationale (đo trên `config/scopes.yaml`, 41 scope → 16 catalog):**

| catalog | số universe | tỉ trọng draw uniform trên scope |
|---|---|---|
| `USA/0`, `USA/1` | 6 mỗi cái | 14.6 % mỗi cái |
| `EUR/0`, `EUR/1` | 5 mỗi cái | 12.2 % mỗi cái |
| `GLB/1` | 4 | 9.8 % |
| `ASI/1` | 3 | 7.3 % |
| `HKG/1`, `TWN/1` | 2 mỗi cái | 4.9 % mỗi cái |
| 8 catalog còn lại (`CHN/0,1`, `DEU/0,1`, `GBR/0,1`, `IND/1`, `KOR/1`) | 1 mỗi cái | 2.4 % mỗi cái |

Nói cách khác: **`EUR` + `USA` chiếm 22/41 = 53.7 % draw nhưng chỉ 4/16 = 25 % catalog**; ngược lại mỗi catalog "lẻ" (`KOR/1`, `IND/1`, `GBR/0`, …) chỉ 2.4 % thay vì 6.25 % (= 1/16) như kỳ vọng của uniform. Và vì `EUR/1` lớn hơn `KOR/1` rất nhiều (35 225 vs ~3 000), draw uniform trên scope **lệch mạnh về catalog lớn**, không chỉ lệch về region.

**Impact on reported results:** Bảng phân phối draw phải cột **`region` + `delay` + `universe` + `catalog_frame_id`**, và phải có một dòng nêu rõ quy ước weighting. Nếu kết luận phụ thuộc vào việc mẫu có phủ đều 16 catalog hay không (ví dụ: claim "kết luận không nhạy với region"), thì draw uniform trên scope **không** đủ để chứng minh claim đó — phải chạy thêm uniform trên catalog rồi so sánh.

**Sentiment:** 9 — ảnh hưởng trực tiếp kết luận nghiên cứu (liệu claim có nhạy với region hay không), và dễ bị reviewer bắt vì 22/41 là con số rất rõ.

## 2026-10-22T18:31:01Z | methodology | score: 8

**Decision:** `check_login()` chỉ là **điểm kiểm tra một lần lúc đầu run**, không phải đếm ngược liên tục giữa các scope.

**Alternatives considered:**
- Gọi `check_login()` giữa mỗi scope trong `run()` — tốn 41 `GET /authentication`, và chỉ phát hiện hậu quá (token chết ở scope 30 thì 29 scope đã tải xoong rồi mới biết).
- Đặt deadline cứng (`sleep` tới khi hết hạn rồi login lại) — sai với `RELOGIN_THRESHOLD_SECONDS` vốn cố ý *kiểm tra trước khi dùng* chứ không ngủ chờ.
- Gọi lại trước mỗi `fetch_scope` — nhiều nhất khi 41 scope đều miss cùng lúc, tức là đúng trường hợp cần nó nhất.

**Rationale:** Số giây còn lại là thời gian token **sống**, đếm từ lúc `check_login()` chạy — không phải deadline của một run dài. Ước tính 41 scope hết hạn cùng lúc ⇒ vài trăm request; nếu mỗi request ~1 s theo rate limit thì vượt 67 min, tức là có thể vượt cả token 72 min. Một số kiểm tra ở đầu không bảo đảm token sống tới cuối.

**Impact on reported results:** Cache hiện tại đủ tươi (41/41, `ASI_1_MINVOL10M` còn 14.93 d) nên run hiện tại **không gọi API nào** ⇒ token không liên quan, con số `4068s` chỉ là thông tin. Nhưng khi 25 scope chưa cache kia hết hạn đồng loạt thì run đầu tiên là lúc con số này có ý nghĩa, và nếu run đó chết giữa chừng thì phải chạy lại từ đầu (không có resume theo scope). Nếu một reviewer hỏi "run dài bao lâu, token có đủ không", câu trả lời hiện tại là **không được đảm bảo** — cần ghi vào limitation, hoặc thêm checkpoint giữa các scope.

**Sentiment:** 8 — không ảnh hưởng số đã báo cáo, nhưng nó là giới hạn của thiết kế auth hiện tại mà reviewer rất dễ hỏi, và đã được nói ra rõ với user thay vì để ngầm.

## 2026-10-23T07:12:00Z | methodology | score: 6

**Decision:** Bảng operator lọc `scope == "REGULAR"` (84/103), in `level` nguyên trạng, hiển thị `null` thành `-`.

**Alternatives considered:**
- Lọc `level == "ALL"` (66 operator) — bỏ 18 operator chưa xếp hạng; sai vì mọi operator REGULAR đều dùng được trong expression, `level` là metadata quyền hạn chứ không phải điều kiện dùng được.
- Lọc thêm theo `field_type` (MATRIX/VECTOR/GROUP) — `/operators` không mang thông tin này; suy ra từ tiền tố `vec_` là heuristic không có trong API contract.
- Không in `level` — mất thông tin phân quyền mà reviewer cần khi hỏi "alpha này dùng operator có được không".

**Rationale:** `ace_lib.generate_alpha` đặt `"language": "FASTEXPR"` cho **mọi** alpha type, còn `how_to_use.py:186-190` ghi rõ `REGULAR` = operator dùng trong Alpha Expression, `SELECTION` = SuperAlpha Selection, `COMBO` = SuperAlpha Combo. Nên "chỉ REGULAR" = đúng tập operator hợp lệ để viết expression của một REGULAR alpha. `level = null` là một trong hai giá trị hợp lệ của trường, không phải dữ liệu thiếu — hiển thị `-` thay vì `nan` để không bị đọc nhầm là lỗi fetch.

**Impact on reported results:** Không đổi con số nào. Nhưng 84 operator này là **input của bước sinh expression**, và 5 trong 7 category có cả operator `level=null` (`ts_ir`, `vec_max`, `group_sum`, `vector_neut`, `tail`) — quy trình sinh alpha tự động có thể sinh expression mà tài khoản chưa đủ quyền chạy. Nếu sau này gate bằng `level`, phải chấp nhận mất 18 operator.

## 2026-10-23T07:30:00Z | methodology | score: 7

**Decision:** Chia 84 operator REGULAR thành 3 bucket theo **data field type đầu vào** thay vì 7 category của platform: MATRIX 67, VECTOR→MATRIX 7 (`vec_` prefix), GROUP 10 (`group_` prefix hoặc `\bgroup\b` trong definition).

**Alternatives considered:**
- Giữ 7 category của platform (`Time Series`/`Arithmetic`/...) — phân loại theo **hành vi toán học**, không theo **kiểu dữ liệu đầu vào**; không trả lời được câu "với field type nào thì dùng operator nào", tức là thứ quyết định expression có hợp lệ hay không.
- Bucket VECTOR dùng `category == "Vector"` của platform — dùng được nhưng khóa vào taxonomy API có thể đổi; tiền tố `vec_` là quy ước ổn định hơn và là điều `how_to_use.py:173` dùng để giải thích ("use `vec_` operator to aggregate vector data and transform it to a matrix").
- Bucket GROUP chỉ dựa vào arg tên `group` — bỏ sót `group_cartesian_product(g1, g2)`, là group operator không có arg matrix.
- Bucket GROUP dựa vào `category == "Group"` của platform — trùng kết quả, nhưng nhét 1 heuristic (prefix + regex) vào 1 heuristic (category) là thừa.

**Rationale:** Phân loại được kiểm chứng độc lập: `pd.crosstab(category, bucket)` trên dữ liệu live cho khớp **1-1 tuyệt đối** — `Vector` 7/7 vào VECTOR, `Group` 10/10 vào GROUP, 5 category còn lại 67/67 vào MATRIX, overlap `vec_ ∧ group` = 0. Vậy quy tắc suy ra từ tiền tố + nội dung definition **tái tạo đúng** taxonomy platform mà không cần đọc nó — tức là nó bắt đúng cái phân loại đó, chứ không phải một cách chia khác ngẫu nhiên.

Điểm mấu chốt về mặt nghiên cứu: **một operator không phải hàm một-input**. `ts_sum(x, d)` chỉ nhận MATRIX; `vec_avg(x)` chỉ nhận VECTOR và trả MATRIX; `group_zscore(x, group)` cần **cả hai** field type cùng lúc. Nếu bước sinh expression về sau lấy field ngẫu nhiên từ archive mà không biết bucket của operator, nó sẽ sinh ra expression không compile được — đây là lý do việc bucket này phải tồn tại **trước** bước sinh chứ không phải để cho đẹp bảng in ra.

**Impact on reported results:** Không đổi con số nào. Nhưng nó định nghĩa không gian mẫu cho bước sinh expression: 67 operator chấp nhận MATRIX, 7 chấp nhận VECTOR (và trả về MATRIX để đưa tiếp xuống 67 operator kia), 10 cần MATRIX + GROUP. Lưu ý: 6 operator MATRIX viết bằng **infix** chứ không phải hàm (`less` → `input1 < input2`, `greater`, `equal`, `not_equal`, `less_equal`, `greater_equal`) cộng `ts_step(1)` — parser args tự động sẽ không lấy được input cho chúng.

## 2026-10-23T17:31:00Z | methodology | score: 7

**Decision:** Đặt tên bucket của `ts_step` là `MATRIX_GENERATED`, không phải `MATRIX_CONSTANT`.

**Alternatives considered:**
- Giữ `MATRIX_CONSTANT` — sai về mặt ngữ nghĩa: tên gợi ý giá trị không đổi theo thời gian, trong khi `ts_step(1)` sinh ra chuỗi **1, 2, 3, 4, …** — thay đổi mỗi ngày. Tên cũ mô tả sai đối tượng mà nó gán nhãn.
- `MATRIX_NULLARY` — đúng về số argument (0 data field) nhưng nói về **arity** chứ không nói về **vai trò**: nhiều operator khác cũng có 0 data field (`ts_step` là ví dụ duy nhất trong 84, nhưng tên gọi chung sẽ không gợi ra rằng đây là nhóm sinh giá trị).
- Gộp `ts_step` vào `MATRIX_UNARY` — sai về typing: `ts_step` không biến đổi một field nào, nó **sinh** chuỗi. Gộp sẽ làm sai mô tả của cả 40 operator unary.

**Rationale:** `MATRIX_GENERATED` mô tả đúng cả hai vế: không tiêu thụ field nào (khác với `MATRIX_UNARY`) **và** vẫn trả về một MATRIX (khác với `GROUPING` vốn không có matrix nào đi ra). Bucket này có đúng 1 thành viên, nên tên của nó chính là định nghĩa của nhóm — một tên sai sẽ lan ra mọi nơi nó được nhắc tới.

**Impact on reported results:** Không đổi con số nào, không đổi phân loại của operator nào (CSV regenerate ra **byte-identical**, md5 `85b986a9...`). Nhưng tên bucket xuất hiện trong tài liệu (`Docs/platform/catalog/all-operators.md`), trong cột `category` của CSV và trong entry diary cũ — nếu để sai, người đọc tài liệu sẽ hiểu `ts_step` trả về hằng số, tức là không dùng được làm trục thời gian cho `ts_regression`.

**Sentiment:** 7 — tên bucket là thứ reviewer đọc đầu tiên khi tra cứu operator; một tên sai về ngữ nghĩa là lỗi tài liệu, không chỉ là lỗi thẩm mỹ.

## 2026-10-24T07:13:11Z | methodology | score: 8

**Decision:** Rút tham số ngẫu nhiên của FASTEXPR theo **hai phân phối**: `uniform` (mặc định của `sample_int`) và `balanced` (chia 5 bucket theo tỉ lệ, mỗi bucket 20%). Phân phối `balanced` chỉ áp cho **window `d`**; `lag` và `rettype` luôn uniform.

**Alternatives considered:**
- Chỉ giữ `uniform` — đơn giản, nhưng 252 giá trị window có xác suất đều khiến **97.6% lần rút rơi vào 3 bucket đầu** (`d ≤ 66`). Các window dài (`d > 126`, tức 50% năm giao dịch) chỉ chiếm 0.4% mẫu → gần như không được thử.
- Chia bucket theo **số ngày cố định** (`_REFERENCE_CUTS = (5, 22, 66, 126)` scale theo 252) — vẫn hard-code 252, sai khi range không phải 252 ngày.
- Chia **nhiều hơn 5 bucket** (ví dụ 10) — tăng độ phân giải nhưng mỗi bucket càng nhỏ, xác suất rơi vào bucket ngắn vẫn phải bù cho độ dài bucket lớn; 5 là số đủ để phủ 5 vùng horizon mà một rolling window hay được dùng (1 tuần, 1 tháng, 1 quý, nửa năm, 1 năm).
- Áp `balanced` cho `lag` và `rettype` — **không có nghĩa**: `lag` (độ trễ) và `rettype` (loại đầu ra: residual, beta, alpha…) là *enum*, không phải *horizon*. Chia bucket theo tỉ lệ trên tập enum là vô nghĩa, và tạo ra phân phối lệch trong khi không có lý do thống kê.

**Rationale:** Mốc 252 là **năm giao dịch**, và 5 bucket `1-5, 6-22, 23-66, 67-126, 127-252` tương ứng 5 vùng horizon theo thói quen dùng thực tế: 1 tuần, 1 tháng, 1 quý, nửa năm, 1 năm. Tỉ lệ của chúng (`5/252, 22/252, 66/252, 126/252`) được giữ làm hằng số, còn **kích thước khoảng** thay đổi theo từng lần rút — vì vậy bucket không bị gắn cứng vào 252 ngày. Với khoảng `(1, 252)` (window) và `(0, 5)` (lag), cùng một bộ tỉ lệ cho ra 5 bucket trên cả hai, đúng như yêu cầu "252 không fixed nên cut point cũng không fixed được".

Điểm quan trọng về mặt phương pháp: `balanced` **không** làm mọi giá trị bằng nhau. Mỗi giá trị trong bucket thứ 5 (`127-252`, 126 phần tử) có xác suất `0.2/126 ≈ 0.16%`, còn mỗi giá trị trong bucket thứ nhất (`1-5`) có `0.2/5 = 4%`. Đây là hệ quả cố ý: mục tiêu là cân bằng **quy mô horizon** chứ không phải cân bằng **số ngày**.

**Impact on reported results:** Hiện **chưa có con số nào được báo cáo** bị ảnh hưởng — đây là bước sinh expression, chưa phải bước backtest. Nhưng nó quyết định **phân phối không gian alpha**: dưới `uniform`, khoảng thử nghiệm window tập trung ở ngắn hạn, nên alpha sinh ra chủ yếu là momentum/reversal ngắn hạn; dưới `balanced`, 20% mẫu rơi vào window ≥ 127 ngày, nên có alpha trung-dài hạn. Đây là bias **có hệ thống** trong kết quả, không phải nhiễu — reviewer sẽ hỏi "window của các alpha bạn là bao nhiêu" và câu trả lời phải nói rõ phân phối đã dùng.

Lưu ý phát hiện được, **chưa sửa**: default `distribution` không nhất quán giữa các tầng — `sample_int` và `MatrixBinary.get` mặc định `"uniform"`, còn `ts_corr`/`ts_covariance`/`ts_regression` mặc định `"balanced"`. Hệ quả: gọi trực tiếp hàm `ts_*` ra window balanced, còn gọi qua `get()` (đường mà `main.py` dùng) ra uniform. Cần một quyết định chung — hoặc mặc định `"uniform"` ở mọi tầng (giữ hành vi hiện tại của pipeline), hoặc `"balanced"` ở mọi tầng (giữ hành vi hiện tại của hàm `ts_*`). Đã ghi vào bảng giới hạn §9 của `Docs/platform/catalog/all-operators.md`, chưa tự quyết.

**Sentiment:** 8 — quyết định này quyết định **bias của toàn bộ không gian alpha** sinh ra; reviewer chắc chắn hỏi về nó, và mặc định lệch giữa các tầng là loại lỗi âm thầm mà phải nói ra.

## 2026-10-24T08:37:06Z | methodology | score: 8

**Decision:** Trong 40 builder `MATRIX_UNARY`, **chỉ rút tham số có miền giá trị đã được platform document**; tham số mà catalog không liệt kê thì giữ nguyên giá trị platform ship.

**Alternatives considered:**
- Rút `ts_returns`' `mode` từ một miền tự đặt (ví dụ `(1, 2)`) — **bịa thuật toán**: platform chỉ ship `mode = 1`, mô tả chỉ nói "Returns the relative change in the x value", và web search (WorldQuant docs, AlphaLab, Tymen wiki, các repo `world-quant-brain`) **không tìm được** tài liệu nào liệt kê mode. Đây là vi phạm trực tiếp "never fabricate methods" — không có nguồn thì không được giả định miền giá trị.
- Bỏ hẳn `mode` khỏi expression (`ts_returns(x, d)`) — sai: platform ship `mode = 1` **có mặt trong definition**, nên bỏ đi là lệch với cú pháp platform nhận, và `config` sẽ mất thông tin về tham số đó.
- Rút cả `mode` lẫn `constant`/`hump`/`sigma`/`target_tvr` — cùng lý do: các tham số này có giá trị cố định do chính operator định nghĩa, không phải người dùng chọn. Rút chúng sẽ tạo ra biến thể không có ý nghĩa nghiên cứu (ví dụ `hump = 0.37`).

**Rationale:** Ranh giới là **tính chất của tham số**, không phải "tham số nào có thể rút":

| Loại | Ví dụ | Hành động |
|---|---|---|
| Ngưỡng/độ dài | `d` (window), `k` (thứ hạng), `std` (số lệch chuẩn) | rút trong khoảng có ý nghĩa |
| Lựa chọn hữu hạn | `driver` (gaussian/cauchy/uniform), `dense` (bool) | rút trong tập đã nêu ở mô tả platform |
| Hằng của operator | `mode = 1`, `constant = 0`, `sigma = 1.0`, `hump = 0.01`, `lambda_min/max`, `target_tvr` | giữ nguyên, không vào `config` |

`driver` là trường hợp rõ nhất: mô tả platform nêu tên cả ba phân phối ("gaussian, cauchy, or uniform") nên rút được và miền là **có căn cứ**. `std` của `winsorize` cũng vậy: mô tả khuyến nghị "std values range from 2 to 5" và liệt kê xác suất cắt cho từng giá trị — đó là miền có nguồn. Ngược lại `mode` không có bất kỳ mô tả nào, nên rút nó là **đoán**.

**Impact on reported results:** Chưa có con số nào được báo cáo (đây là bước sinh expression, chưa phải backtest). Nhưng nó quyết định **không gian alpha** được khám phá: nếu `mode` được rút trong miền bịa, thì 50% alpha sinh ra sẽ dùng một chế độ tính lợi nhuận mà **không ai biết nó nghĩa là gì** — không giải thích được, không tái lập được, không kiểm chứng được. Giữ `mode = 1` nghĩa là mọi alpha `ts_returns` đều dùng một chế độ đã biết, và biến thể chưa rõ thì để ngỏ cho tới khi có tài liệu.

**Sentiment:** 8 — reviewer sẽ hỏi "alpha nào của bạn dùng `mode` khác 1?" và câu trả lời "không có, vì platform không document mode nào khác" là câu trả lời có căn cứ; ngược lại, miền giá trị bịa sẽ là điểm reviewer bắt được ngay.

## 2026-10-24T19:41:06Z | methodology | score: 9

**Decision:** Tách `OperatorProfile` thành 3 keys (`category`, `name`, `config`) và return tuple `(expression, profile)` từ mọi builder, thay vì return chỉ expression string và giữ inputs/matrics/expression trong profile.

**Alternatives considered:**
- **Giữ `expression` trong `OperatorProfile`**: profile sẽ self-contained, caller chỉ cần nhận một object. Loại bỏ vì expression là artifact phái sinh từ config, không phải config input — ghi lại nó trong profile là trùng lặp thông tin và gây nhầm lẫn về nguồn gốc (config sinh ra expression, hay expression sinh ra config?).
- **Giữ `inputs` và `matrics` trong profile**: có thể truy vết được các toán hạng đầu vào. Loại bỏ vì `inputs` chỉ là tên biến placeholder (`x`, `y`) không mang thông tin tái tạo; `matrics` là typo của "matrices" và chưa rõ ngữ nghĩa — cả hai không phải config mà là metadata về kiểu toán tử, đã có trong `category`.
- **Return chỉ expression, không có profile**: đơn giản nhất, giống code cũ. Loại bỏ vì mất khả năng reproduce — khi một expression tạo ra alpha tốt, không biết được nó dùng `seed` bao nhiêu, `distribution` nào, `d` bao nhiêu để replay hay debug.

**Rationale:** Pipeline tự động sinh alpha cần hai đầu ra riêng biệt:
1. **Expression** (ready-to-run FASTEXPR) để submit lên BRAIN API — đây là sản phẩm cuối.
2. **Config audit trail** (seed/stream/distribution/parameters) để ghi log, replay, debug — đây là metadata cho reproducibility.

Nhét cả hai vào một object thì caller phải biết key nào để lấy expression → coupling tăng. Tách ra tuple thì caller unpack ngay `expr, prof = ...` — code rõ ràng hơn, và caller chỉ dùng expression để submit thường không cần giữ profile (trừ khi ghi log). Convention này khớp với chuẩn Python: function thường return data trước, metadata sau (ví dụ `np.unique(return_counts=True)` return `(values, counts)`, không phải dict).

`config` dict chứa tất cả parameters ảnh hưởng đến expression: `seed`, `stream`, `d`, `method`, `distribution`, `driver`, `useStd`, v.v. — đủ để tái tạo expression bit-exact. Không chứa constant của operator platform (vd. `mode=1`, `constant=0`) vì chúng không phải config được sample mà là hằng số hard-code.

**Impact on reported results:** Chưa có số liệu backtest. Nhưng kiến trúc này quyết định liệu pipeline có thể **tái tạo alpha** hay không: nếu một alpha đạt Sharpe 2.5 nhưng không biết config, thì không thể verify lại expression, không thể ablation study trên từng parameter, không thể giải thích cho reviewer "alpha này khác alpha kia ở chỗ nào". Với `OperatorProfile` chứa đủ config, mọi alpha có audit trail đầy đủ từ lúc sinh ra.

**Sentiment:** 9 — cross-cutting, ảnh hưởng toàn bộ codebase operator (50 operators hiện tại, ~200 operators khi đủ 9 categories), quyết định reproducibility của toàn bộ pipeline, reviewer sẽ bắt buộc hỏi về design choice này.

## 2026-10-25T03:21:00Z | methodology | score: 10

**Decision:** Builder signatures phải nhận tất cả sampled parameters như optional arguments (`d=None`, `k=None`, `hump=None`, v.v.), chỉ sample khi parameter là `None`. Pattern: `if d is None: d = IntegerSampler.sample(...)` thay vì `d = IntegerSampler.sample(...)` luôn.

**Alternatives considered:**
- **Giữ pattern cũ — sample luôn bên trong, signature không nhận parameter:** đơn giản hơn, ít code hơn. Loại bỏ vì `config` lưu `{"d": 238}` nhưng không có cách gọi lại builder với `d=238` → không reproduce được bit-exact expression → phá vỡ audit trail.
- **Tách làm 2 methods — `random_last_diff_value()` và `fixed_last_diff_value(d)`:** rõ ràng về ý đồ (random vs fixed), tránh `if is None`. Loại bỏ vì nhân đôi số method (80 thay vì 40 cho MatrixUnary), và caller phải biết gọi method nào khi replay từ config → coupling tăng, DRY vi phạm.
- **Thêm parameter `seed` vào signature, dùng seed để reproduce:** signature `last_diff_value(x, seed)`, caller truyền seed cũ thì sẽ sample ra `d` giống cũ. Loại bỏ vì: (1) seed là implementation detail, không phải config user-visible; (2) khi cần ablation study (thử `d=21` vs `d=63` giữ nguyên mọi thứ khác), không thể chỉ thay `d` — phải tìm seed nào sinh ra `d=21`, seed nào sinh ra `d=63` → không khả thi.

**Rationale:** Reproducibility requirement của research codebase đòi hỏi: **từ `config` dict có thể tái tạo bit-exact expression**. Config chứa các giá trị đã sample (`{"d": 238, "driver": "gaussian"}`), không chứa seed/stream (vì đó là implementation detail). Khi replay, caller gọi `MatrixUnary.last_diff_value("field_a", d=238, driver="gaussian")` — builder nhận values cụ thể, không sample nữa, return expression giống hệt lần đầu.

Pattern này khớp với convention của MatrixBinary (đã có từ đầu): `ts_corr(x, y, d=None, seed=None)` — có thể gọi random `ts_corr(x, y)` hoặc fixed `ts_corr(x, y, d=96)`. Refactor này làm MatrixUnary đồng nhất với MatrixBinary.

31 trong 40 MatrixUnary operators có sampled parameters được refactor; 9 operators không đổi (không có parameters: `abs_`, `inverse`, `log`, v.v.). Seed logic giữ nguyên 100% (không thay đổi gì về `IntegerSampler.sample` hay stream constants) — chỉ thêm `if param is None:` guard.

Verified: `uv run python main.py` exit 0. Audit: rà soát toàn bộ `IntegerSampler.sample` với `WINDOW_DAYS` → xác nhận tất cả dùng `distribution="balanced"` (không có vi phạm convention).

**Impact on reported results:** Kiến trúc này là **foundation của reproducibility**. Mọi alpha expression từ giờ có thể:
1. **Replay bit-exact:** lưu config vào database, replay sau 6 tháng / 1 năm → expression giống hệt.
2. **Ablation study:** so sánh alpha A (`d=21`) vs alpha B (`d=63`) giữ nguyên mọi thứ khác — chỉ cần gọi builder với `d` khác nhau.
3. **Paper appendix:** liệt kê exact config của 100 top alphas trong table — reviewer có thể verify từng cái một.

Nếu không có pattern này, pipeline chỉ có thể sinh alpha mới, không thể tái tạo alpha cũ → không qualify làm research codebase.

**Sentiment:** 10 — đây là điều kiện tiên quyết (prerequisite) của reproducibility, ảnh hưởng toàn bộ workflow từ alpha generation → backtesting → publication. Không có quyết định này thì không thể đạt publication-grade reproducibility. Reviewer sẽ reject paper nếu không thể verify lại alphas.

## 2026-10-25T17:28:07Z | methodology | score: 6

**Decision:** Ngưỡng t1 (trigger `ts_rank(x, 252) > t1`) và t2 (đối số thứ hai của `ts_zscore`) lấy từ `FloatSampler` trong [0, 0.1], distribution mặc định "balanced", stream 1 và 2.

**Alternatives considered:**
- Giá trị cố định 0.01 và 0.002: bị user thay bằng random.
- Range mặc định 0..3 của `FloatSampler`: quá rộng cho ngưỡng trên ts_rank (∈ [0, 1]).

**Rationale:** Theo yêu cầu user. Range [0, 0.1] giữ trigger ở vùng đuôi thấp của ts_rank.

**Impact on reported results:** Đổi range thay đổi tần suất trigger của `trade_when`, ảnh hưởng turnover và PnL của alpha.

**Sentiment:** 6 — reviewer sẽ hỏi vì sao 0.1 và t2 có phải window hay không.

## 2026-10-25T17:29:46Z | methodology | score: 6

**Decision:** Exit condition của `trade_when` là `abs(ts_zscore(x, 252)) < t2`, t2 ~ FloatSampler [0, 0.1]; window của ts_zscore cố định 252, cùng window với trigger `ts_rank(x, 252) > t1`.

**Alternatives considered:**
- `abs(ts_zscore(x, t2))` với t2 là window: sai, t2 ∈ [0, 0.1] không phải window hợp lệ.

**Rationale:** Theo user. Cả hai thành phần dùng cùng lookback 252 ngày (một năm giao dịch), nhất quán với `if_else`.

**Impact on reported results:** t2 nhỏ nghĩa là chỉ giữ lệnh khi x gần trung bình 252 ngày của chính nó; đổi range của t2 thay đổi turnover.

**Sentiment:** 6 — reviewer sẽ hỏi vì sao range [0, 0.1] và vì sao 252 cố định.

## 2026-10-25T17:30:52Z | methodology | score: 6

**Decision:** Hai window của `trade_when` (d1 cho `ts_rank`, d2 cho `ts_zscore`) rút độc lập từ [1, 252], balanced, stream 3 và 4; stream 1 và 2 giữ nguyên cho t1 và t2 nên giá trị t1, t2 không đổi khi thêm draw.

**Alternatives considered:**
- Một window dùng chung cho cả hai: đơn giản hơn nhưng thu hẹp không gian tìm kiếm.
- Window cố định 252: bị user thay bằng random.

**Rationale:** Theo yêu cầu user. Range lấy từ `MatrixUnary.WINDOW_DAYS` để cùng phân phối với các ts_* operator khác.

**Impact on reported results:** Không gian alpha của `trade_when` rộng ra 4 chiều (d1, d2, t1, t2); window ngắn làm trigger nhiễu hơn và tăng turnover.

**Sentiment:** 6 — reviewer sẽ hỏi vì sao hai window độc lập.

## 2026-10-25T17:34:10Z | methodology | score: 6

**Decision:** Window d1 (`ts_rank`) và d2 (`ts_zscore`) của `trade_when` rút từ [100, 252], balanced, thay cho [1, 252].

**Alternatives considered:**
- [1, 252] (`MatrixUnary.WINDOW_DAYS`): window ngắn làm `ts_rank` và `ts_zscore` nhiễu, trigger thất thường.

**Rationale:** Theo user. Window dài (xấp xỉ nửa năm đến một năm giao dịch) cho ước lượng rank và z-score ổn định hơn.

**Impact on reported results:** Bỏ window < 100 làm giảm turnover và bỏ các biến thể phản ứng nhanh; range này lệch khỏi `WINDOW_DAYS` dùng cho các ts_* khác.

**Sentiment:** 6 — reviewer sẽ hỏi vì sao 100 và vì sao khác range của các ts_* operator còn lại.

## 2026-10-25T17:43:49Z | methodology | score: 7

**Decision:** Window của `ts_rank` bọc operand trong `if_else` rút ngẫu nhiên từ [60, 252] (độc lập cho x và y), thay cho hằng số 252.

**Alternatives considered:**
- Giữ 252 cố định: ổn định nhưng không khám phá được horizon ngắn hơn.
- Dùng chung một window cho x và y: so sánh `s1*rank_x > s2*rank_y` cùng horizon, nhưng user chưa yêu cầu.

**Rationale:** Theo user; cùng range [60, 252] với `trade_when`, nên hai template selector nhất quán.

**Impact on reported results:** Alpha sinh bởi `if_else` không còn tái lập từ expression cũ có 252 cố định. Phải ghi `dx`, `dy` trong profile để replay (đã làm). Hai operand có thể có horizon khác nhau, nên so sánh rank giữa hai thang thời gian khác nhau.

**Sentiment:** 7 — đổi phân phối alpha sinh ra, reviewer sẽ hỏi vì sao dx và dy độc lập.

## 2026-10-25T17:52:00Z | methodology | score: 8

**Decision:** Chốt giai đoạn 1 (expression cơ bản) ở 68/84 operator có builder; không sửa lỗi phát hiện ở `Group` mà ghi lại chờ user quyết định.

**Alternatives considered:**
- Sửa ngay `Group` mode 5: bị loại vì chưa biết mode 5 định dựng gì; sửa đoán là đổi hành vi khoa học mà không có nguồn.
- Đợi làm đủ 84 operator mới chốt: bị loại vì 16 operator còn lại (BOOLEAN, VARIADIC, GROUPING, `ts_step`) có độ phức tạp ghép nối khác hẳn, thuộc phạm vi giai đoạn sau.

**Rationale:** Mốc chốt cần kiểm được. Số 68 lấy bằng cách chạy từng tên của `cache/operators.csv` qua `get()`, không đếm tay.

**Latent scientific issue (không sửa, theo rule 04/09):** `Group` mode 4 và 5 ra cùng chuỗi `densify(group_cartesian_product(bucket(rank(x), ...), group))` cho cả 9 operator. `mode` rút đều `{1..5}` nên dạng này chiếm 40% mẫu thay vì 20%, và mode 5 không phải một biến thể riêng. Cần user chỉ nguồn hoặc ý định của mode 5.

**Impact on reported results:** Phân phối cấu trúc group trong alpha sinh ra bị lệch về dạng cartesian-product. Nếu sửa mode 5 thì mọi alpha `Group` sinh từ mode 5 sẽ đổi expression.

**Sentiment:** 8 — ảnh hưởng phân phối alpha, reviewer sẽ hỏi vì sao mode trùng nhau.

## 2026-10-25T17:52:00Z.1 | methodology | score: 5

**Decision:** Hai builder `SELECT` (`if_else`, `trade_when`) nằm trong class matrix và gắn `category` `MATRIX_BINARY` / `MATRIX_UNARY`, không phải `SELECT`.

**Alternatives considered:**
- Class `Select` riêng với `category="SELECT"`: khớp bảng §5 nhưng user chưa yêu cầu, và hai builder dùng chung `_profile` của class matrix.

**Rationale:** Giữ nguyên hiện trạng; ghi vào Docs §10.3 để giai đoạn 2 quyết định, vì bước ghép expression sẽ cần biết operator nào là selector.

**Impact on reported results:** Không đổi expression; chỉ đổi nhãn trong profile.

**Sentiment:** 5 — nhãn, nhưng có thể gây nhầm khi lọc theo bucket.

## 2026-10-25T18:08:37Z | methodology | score: 7

**Decision:** Chưa implement Theme; ghi lại phân bố `categoryid` của MATRIX `USA_1_TOP3000` (36854 field) làm cơ sở thiết kế.

**Alternatives considered:**
- Implement ngay: bị hoãn theo yêu cầu user. Đã chốt theme = `categoryid` và theme không có field thì bỏ qua; còn chờ chốt trọng số khi có nhiều theme (theo dòng hay đều theo theme).

**Rationale:** Random hiện tại rút đều theo dòng nên bị chi phối bởi vài category lớn: model 14591, analyst 6269, other 5834 (tổng 72.4% field); các category nhỏ như imbalance (2 field) gần như không bao giờ được chọn. Nếu theme chọn nhiều category, rút đều theo dòng sẽ lặp lại độ lệch này bên trong theme.

**Impact on reported results:** Cách trọng số theme (theo dòng hay theo theme) đổi phân phối field đầu vào của mọi expression sinh ra.

**Sentiment:** 7 — đổi phân phối lấy mẫu field, reviewer sẽ hỏi về trọng số.

## 2026-10-25T18:11:26Z | methodology | score: 6

**Decision:** Ghi nhận phạm vi theo scope của `categoryid`: chỉ 4/16 category có mặt ở cả 41 scope.

**Alternatives considered:**
- Chỉ ghi số liệu của `USA_1_TOP3000`: bị loại vì Theme sẽ dùng cho mọi scope, và category vắng làm theme ra rỗng.

**Rationale:** Với quy tắc "theme không có field thì bỏ qua" mà user đã chốt, nếu mọi category của theme đều vắng ở scope đang bốc thì kết quả rỗng. Cần biết điều này trước khi implement để quyết định rỗng thì xử lý thế nào.

**Impact on reported results:** Theme giống nhau cho ra tập field khác nhau giữa các scope; kết quả giữa scope không so sánh trực tiếp được nếu không ghi category thực sự có mặt.

**Sentiment:** 6 — ảnh hưởng thiết kế Theme, reviewer sẽ hỏi về scope thiếu category.

## 2026-10-25T18:15:27Z | methodology | score: 8

**Decision:** Theme khớp `categoryid`; khi có nhiều category, rút đều theo dòng trên tập field thuộc theme (pool), không chia đều theo category.

**Alternatives considered:**
- Chọn category đều trước rồi mới rút field: giữ cân bằng ngữ nghĩa, nhưng đổi cấu trúc rút (nhiều bước, mỗi category cần stream riêng). User chưa chốt nên chưa làm.
- Áp theme cho GROUP: bị loại. GROUP chỉ có 3 category (model, other, pv); với theme ['analyst','model','news'] chỉ còn đúng 1 field (một field `model`), nên mọi expression sẽ dùng cùng một group field.

**Rationale:** Cách đơn giản nhất giữ nguyên cơ chế cũ (`choice` không hoàn lại) trên tập con vị trí. Đo với theme đã thử, MATRIX 2000 draw: model 1383, analyst 578, news 39 (khớp tỉ lệ field 14591 : 6269 : 502). Tức `news` gần như vắng mặt, và độ lệch về category lớn vẫn còn bên trong theme.

**Impact on reported results:** Nếu đổi sang đều theo category, phân phối field đầu vào đổi và mọi alpha sinh ra theo theme không tái lập được với bản này. Theme rỗng không đổi gì (đã kiểm bit-exact với seed 42).

**Sentiment:** 8 — đổi phân phối lấy mẫu; reviewer sẽ hỏi vì sao news chỉ ~2%.

## 2026-10-25T18:17:01Z | methodology | score: 7

**Decision:** Áp `theme` cho cả GROUP theo yêu cầu user, dù pool GROUP dưới theme gần như rỗng.

**Alternatives considered:**
- Không áp theme cho GROUP (làm ở lượt trước): giữ đa dạng group field, nhưng không nhất quán với MATRIX/VECTOR; user yêu cầu áp đủ.

**Rationale:** Đo pool GROUP dưới theme ['analyst','model','news']: rỗng ở 35/41 scope, và là 1 field (`mdl10_group_name`) ở `USA_1_TOPSP500`. GROUP chỉ có 3 category (model, other, pv) nên theme không chứa `other`/`pv` loại gần hết (`other` 1200 và `pv` 469 field ở `USA_1_TOP3000`).

**Impact on reported results:** Mọi expression GROUP trong run dùng cùng một group field; kết quả group-wise không đại diện cho đa dạng group của catalog.

**Sentiment:** 7 — thu hẹp mạnh không gian group field, reviewer sẽ hỏi.

## 2026-10-26T15:54:54Z | methodology | score: 8

**Decision:** (đang chờ user chốt) Dùng `distribution="uniform"` cho bốc kiểu field MATRIX/VECTOR.

**Alternatives considered:**
- `"balanced"` (mặc định của `FloatSampler`) — bucket là quintile của range nên 4/5 bucket rơi vào [0, 0.5) → lệch 80/20 về MATRIX (đo thực tế: MATRIX 1614 / VECTOR 386 trong 2000 draw với seed 12345).
- `"uniform"` — 50/50 thực (đo: MATRIX 974 / VECTOR 1026 trong 2000 draw).

**Rationale:** Bucket của `balanced` thiết kế cho *parameter* có phân phối lệch tự nhiên (window, lag), không phải cho *lựa chọn nhị phân*. Ở đây MATRIX vs VECTOR là hai nhánh ngang hàng, nên phải đều tỉ lệ.

**Impact on reported results:** Quyết định này làm thay đổi tỉ lệ type trong mọi expression → thay đổi phân phối hành vi alpha được sample. Nếu để `balanced`, kết quả bị thiên 80% về MATRIX và reviewer sẽ hỏi tại sao VECTOR (pool chỉ 1794 field) xuất hiện hiếm.

**Sentiment:** 8 — ảnh hưởng trực tiếp phân phối expression, reviewer chắc chắn hỏi.

## 2026-10-26T17:39:16Z | methodology | score: 8

**Decision:** Chưa đưa expression builder vào `main.py` cho tới khi 5 blocker dưới đây được chốt. Đo trước, sửa sau.

**Alternatives considered:**
- Viết builder thẳng vào `main.py` rồi test sau: nhanh hơn nhưng 5 lỗi trên đều là lỗi *âm thầm* (expression vẫn render ra, chỉ hỏng khi tái tạo hoặc khi submit) → phát hiện muộn, tốn slot.
- Test bằng `try/except` bao quanh: che lỗi, không biết lỗi gì.

**Rationale:** Đo được 5 blocker (tất cả trong `/tmp/proto/`, script có thể chạy lại):
1. **Không tái lập được**: cùng seed → 5/5 expression khác nhau. Nguyên nhân: `MatrixUnary`/`Group` sample tham số với `seed=None` (`Functions/operators.py` dòng 743, 763, 789, 818, 846, 862, 881, 922–933, 958–964, 1032–1039, 1073–1080, 1268, 1335–1343, 1364–1372, 1409–1413, 1617–1619, 1632–1634, 1656–1662) và `MatrixBinary` chỉ có `ts_corr`/`ts_covariance`/`ts_regression` nhận `seed`.
2. **`get()` không replay được**: 42/68 builder raise TypeError khi truyền `config`; 4 builder còn lại lệch tên key (`kth_element`, `normalize`, `scale`, `ts_backfill`) và `group_backfill` crash với `ValueError: Unknown format code 'f'` vì `config["std"]` đã bị format thành string.
3. **`Group` bucket range không hợp lệ 9.06%**: `step >= (max - min)` ⇒ `range='a, b, s'` chỉ tạo 1 bucket. `min == max` không xảy ra (đã swap trước).
4. **Field id lặp lại trong 70% expression**: draw field không chống trùng giữa các lá, nên `multiply(f, f)` (alpha hằng) xảy ra.
5. **Slot đầu của platform**: đo lại, **KHÔNG có bug**. `MatrixBinary.get(name, x, y)` gọi builder *theo vị trí*, nên arg đầu của caller luôn vào slot đầu khi render: `get("ts_covariance", A, B)` → `ts_covariance(A, B)` → platform đọc `y=A, x=B`. Việc `ts_covariance` có signature `(y, x, d)` chỉ là quy ước *tên* của platform; builder đã map đúng. Hệ quả: **đảo operand là hợp lệ** cho mọi operator không giao hoán (`subtract`, `divide`, `power`, `signed_power`, `ts_corr`, `ts_covariance`, `ts_regression`, `vector_neut` — đo: cả 8 đều khác nhau khi đảo).

**Impact on reported results:** Không có con số nào được report trước khi sửa 4 điểm blocker đầu. Nếu bỏ qua điểm 1 thì toàn bộ run không replay được ⇒ mọi "alpha tốt" tìm được là do may rủi, không tái tạo. Điểm 4 làm giảm hiệu quả tìm kiếm vì một phần ngân sách chạy rơi vào expression hằng. Điểm 3 làm hỏng 9% expression GROUP. Điểm 5 (sai slot) đã bị bác sau khi đo lại — xem "Tín hiệu sai" bên dưới.

**Tín hiệu sai đã bác (sau khi đo lại):** test đầu tiên báo "`ts_covariance`/`ts_regression` render sai slot đầu platform". Sai. `get()` gọi builder theo vị trí nên arg đầu của caller luôn vào slot đầu khi render; `ts_covariance` có signature `(y, x, d)` chỉ là *tên* platform dùng, builder đã map đúng. Bài học: kiểm tra lại claim bằng một test độc lập trước khi ghi vào diary.

**Sentiment:** 8 — ảnh hưởng trực tiếp mọi con số sẽ report; reviewer sẽ hỏi ở từng điểm.

## 2026-10-26T17:50:41Z | methodology | score: 8

**Decision:** Bộ build trong `main.py` dùng 4 pool operator cố định, `BINARY_POOL` **loại `divide` và `power`**.

**Alternatives considered:**
- Giữ `divide`: không có `filter=true` nên mẫu số 0 raise ngay trên platform ⇒ mất slot. Giữ `power`: base âm + số mũ phân số ⇒ NaN.
- Dùng `multiply` thay cho `divide`: `multiply` có `filter=true` nên NaN thành 1, an toàn hơn, và đã có trong pool.

**Rationale:** Cả hai operator lỗi **chỉ lộ ra lúc simulate**, tức là lúc đã tốn slot. Loại khỏi pool là cách rẻ nhất; nếu sau này muốn giữ chúng thì phải bọc epsilon cho `divide` và ép exponent nguyên cho `power`.

**Số layer thật (đo, không phải suy ra):** tổng layer = 1 + số vòng ghép cặp, số vòng = số lần lặp `m → ceil(m/2)`.

| N | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 12 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| layer | 1 | 2 | 3 | 3 | 4 | 4 | 4 | 4 | 5 | 5 |
| binary op | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 11 |

Công thức `ceil(n/2)+1` mà user đưa ra **đúng tới N=6 và sai từ N=7 trở đi** (N=8: công thức cho 5, thật là 4; N=12: cho 7, thật là 5).

**Impact on reported results:** Độ dài expression tăng nhanh theo N: N=1 → 60–70 ký tự, N=3 → 160–650, N=6 → tới 2603 trong một draw. Không có giới hạn độ dài nào của platform được xác nhận, nên chưa đặt trần; nếu N lớn hơn thì phải đặt.

**Sentiment:** 8 — quyết định loại operator ảnh hưởng không gian tìm kiếm; số layer là thứ user sẽ hỏi lại.

## 2026-10-26T18:05:00Z | methodology | score: 9

**Decision:** Số layer của expression là `1 + ceil(log2 N)`, và bộ build được chứng minh đúng cho **mọi N từ 1 đến 64**.

**Alternatives considered:**
- Dùng công thức `ceil(N/2)+1` của user: sai, vì nó đếm **số expression còn lại sau vòng ghép cặp đầu tiên**, không phải số vòng. Trùng khớp một cách tình cờ khi N ∈ [2,6].
- Dùng `1 + ceil(log2 N)`: đúng với mọi N, đo khớp tuyệt đối trên N=1..1000.

**Rationale:** Mỗi vòng ghép cặp giảm số lá từ `m` xuống `ceil(m/2)`, nên số vòng để còn 1 lá là số lần lặp `m → ceil(m/2)`, tức `ceil(log2 N)`. Ngoài layer lá, còn `ceil(log2 N)` layer ghép cặp ⇒ tổng `1 + ceil(log2 N)`.

| N | 1 | 2 | 3 | 4 | 5 | 6 | **7** | 8 | 9 | 16 | 32 | 64 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `ceil(N/2)+1` (sai) | 2 | 2 | 3 | 3 | 4 | 4 | **5** | 5 | 6 | 9 | 17 | 33 |
| `1+ceil(log2 N)` (đúng) | **1** | 2 | 3 | 3 | 4 | 4 | **4** | 4 | 5 | 5 | 6 | 7 |

**Impact on reported results:** Không con số nào đổi, nhưng công thức layer là thứ dùng để giải thích độ phức tạp của expression trong bài báo. Dùng công thức sai sẽ khiến reviewer đặt nghi vấn về toàn bộ mô tả cây. Độ dài expression đo được: n=1 → 67–343 ký tự, n=6 → 479–1418, n=16 → 2101–4433, n=64 → 16024–18457. Biên độ rất rộng ở n nhỏ vì số wrapper ngẫu nhiên (0..2) nhân với hệ số phình của operator (`if_else` 10.9×, `group_zscore` 12.0×).

**Sentiment:** 9 — sửa được một công thức sai đã đi vào lời giải thích, và chứng minh bằng sweep chứ không bằng suy luận.

## 2026-10-26T18:18:52Z | methodology | score: 8

**Decision:** Một field type chỉ được coi là dùng được khi pool của nó có **≥ 3 field** (VECTOR, GROUP); MATRIX giữ ngưỡng 1. Pool dưới ngưỡng bị coi là rỗng: nhánh operator của type đó **tắt hoàn toàn** trong expression.

**Alternatives considered:**
- Ngưỡng 3 cho cả 3 type: loại bỏ scope có MATRIX < 3 (không có scope nào như vậy trong cache hiện tại, nhưng `DEU_0_TOP500` với `THEME=['pv']` có MATRIX = 0).
- Ngưỡng 1 cho tất cả: `USA_1_*` với `THEME=['model']` có đúng 1 GROUP field (`model10`) ⇒ mọi expression trong scope dùng chung một group id, không có biến thiên ⇒ vô nghĩa về mặt thống kê.

**Rationale:** Ngưỡng 3 là quyết định của user. Một pool 1–2 field không tạo ra biến thiên giữa các expression, nên nhánh đó bị tắt thay vì dùng.

**Impact on reported results:** Với `THEME=['model']`, nhánh group tắt ở **41/41 scope** (GROUP pool = 1 ở `USA_1_*`, = 0 ở phần còn lại) ⇒ không expression nào chứa `group_*`. Với `THEME=[]`, nhánh group chỉ tắt ở `DEU_0_TOP500` và `GBR_0_TOP700` (GROUP pool = 0).

**Quy tắc phân bổ field (đã sửa):** MATRIX và VECTOR là **một pool**, không phải hai pool độc lập. Mỗi type nhận đúng phần draw yêu cầu, bị chặn bởi kích thước pool; phần thiếu chuyển cho type còn dư field. Bản cũ lấy `min(n, pool)` từ *mỗi* type nên tổng bị chặn ở `min(n,M) + min(n,V)` — ở `DEU_0_TOP500` (M=10, V=10) với n=24 chỉ ra 20 field.

**Sentiment:** 8 — ngưỡng ảnh hưởng trực tiếp expression nào được sinh ra, reviewer sẽ hỏi vì sao một số scope không có `group_*`.

## 2026-10-26T19:21:07Z | methodology | score: 9

**Decision:** Giới hạn của platform là **số operator call trong FASTEXPR** (`PLATFORM_OPERATOR_LIMIT = 64`), đếm trên text đã render, kể cả operator lồng bên trong argument của operator khác. Số field `n` bị giới hạn theo hệ quả: một cây n lá cần ≥ n-1 operator cho các join, nên **n ≤ 65**, và để expression còn "thú vị" thì `n ≤ 24` (còn 40 operator cho wrapper).

**Alternatives considered:**
- Chỉ giới hạn `n` bằng hằng số: không đủ, vì cost phụ thuộc operator được bốc, không chỉ số lá. Cùng n=6 đã cho 10..57 operator.
- Bỏ `sqrt`/`trade_when`/`if_else` khỏi pool: mất 4 operator có giá trị (sqrt xử lý âm, trade_when là điều kiện thời gian) để trán một rủi ro hiếm. Giữ pool, chỉ loại khi thật sự cần.

**Rationale:** Mô hình đếm được **xác thực bằng chính lỗi platform**: `sqrt(f)` = 5 operator, `sqrt(sqrt(f))` = 25, `sqrt^3(f)` = 105 — khớp đúng con số "105 found" trong lỗi. Cơ chế nhân: một operator render argument nhiều lần (`sqrt` ×4, `trade_when` ×3, `if_else` ×2, group ×2 qua `bucket(rank(x))`), nên cost của một subtree bị toán tử cha nhân lên, và cost của cây **không phải tổng các phần**.

**Impact on reported results:** `FIELD_COUNTS` đổi từ `(1,2,3,60)` → `(1,2,3,6,12,24)`. Trước đó mọi expression ở n=60 đều vượt 64 và bị platform từ chối, nên **không có con số nào báo cáo được** ở n=60. Các n ≤ 24 giữ nguyên hành vi trước đây.

**Quy tắc cấp ngân sách operator:** mỗi lá được cấp một allowance = (64 - (n-1)) / n operator. Wrapper vượt allowance thì bỏ. Nếu tổng vẫn vượt 64, allowance bị halve và cây dựng lại; các tầng pool sau lần lượt bỏ operator lặp argument, rồi tới fallback `add` thuần.

## 2026-10-27T16:59:10Z | methodology | score: 8 | tag: scale-fix

**Tags:** scale-fix

**Decision:** Before add/subtract/multiply/signed_power, each operand is wrapped in cross-sectional rank(), mapping it to [0, 1].

**Alternatives considered:**
ts_rank(x, 252): per-stock time-series rank, loses cross-sectional level information, 252-day NaN warm-up, hard-coded window.
zscore(x): keeps distribution shape, sensitive to outliers.
No normalization: the larger-scale operand dominates (e.g. ts_arg_max(cap,15) in 0..14 vs ts_delta(returns,4) near 0.0x).

**Rationale:** rank is scale-free, needs no window, costs 1 operator per operand. ts_corr is scale-free and if_else already rank-wraps (Docs/platform/catalog/all-operators.md line 491), so both are excluded.

**Impact on reported results:** every add/subtract/multiply/signed_power join changes meaning and the operator budget shrinks by 2 per join; flipping this restores raw-scale joins. ts_covariance and ts_regression remain unnormalized.

**Sentiment:** 8 — reviewer would ask about scale comparability of joined signals.

## 2026-10-27T18:53:25Z | methodology | score: 8 | tag: composition-layer

**Tags:** composition-layer

**Decision:** Đo độ bão hòa của generator bằng 4 metric riêng biệt thay vì một metric "độ đa dạng" duy nhất, rồi chỉ mở lever ở composition-layer — không thay đổi quy tắc của primitive operator nào.

**Alternatives considered:**
Metric shape duy nhất (đếm skeleton khác nhau): bỏ vì tham số ngẫu nhiên (window, float) tạo ra entropy vô hạn, nên 8000/8000 skeleton khác nhau là hệ quả combinatorics chứ không phải diversity có ý nghĩa.
Thêm operator mới vào `Functions/operators.py` (bucket BOOLEAN): bỏ vì phần lớn trong số đó là so sánh infix (`input1 > input2`), không phải function call — `OPERATOR_CALL` không match nên ngân sách operator sẽ đếm thiếu; cần sửa bộ đếm trước khi dùng.
Dùng lại field (một field xuất hiện ở nhiều slot): bỏ vì đo cho thấy gain cấu trúc ~0 và sinh nhiều case tự triệt tiêu (`rank(f) - rank(f)` = 0).

**Rationale:** bốn metric tách ra bốn câu hỏi khác nhau. Structure (bỏ mọi số) cho câu hỏi "bao nhiêu hình dạng". Topology cho "cây có đủ kiểu không". Binding cho "field nào đi với field nào". Commutativity-normalization cho "có bao nhiêu chuỗi là bản sao giá trị của nhau". Kết quả: shape đã bão hòa (structure 7857/8000 ở N=3, tăng chậm; topology 2860/3000; collapse theo commutativity chỉ 0.1%), binding thấp (32 ở N=2, 180 ở N=4) — nghĩa là generator đã khám phá hết không gian mà kiến trúc cho phép, và nút thắt là **operator chưa dùng** chứ không phải hình dạng.

**Impact on reported results:** mọi expression sinh ra đều khác kiến trúc cũ. Lever post-join wrapper làm mean operator count tăng từ 14.2 lên 20.5 ở N=3 (tỉ lệ expression có transform-above-join 56.3% → 85.7%); lever variadic làm mean operator count giảm từ 14.2 xuống 13.1 ở N=3 và từ 28.5 xuống 26.4 ở N=6, vì một lệnh `max(a,b,c)` tốn 1 operator thay vì 2 join nhị phân. Nếu reviewer hỏi tại sao ngân sách operator thay đổi, đây là con số.

**Sentiment:** 8 — quyết định dựa trên phép đo, và cả hai lever đều mở vị trí biểu thức mà kiến trúc cũ không sinh ra được.

## 2026-10-28T17:05:57Z | methodology | score: 8 | tag: expression-profile

**Tags:** expression-profile

**Decision:** Profile của một expression gồm 3 phần: `data` (field + metadata catalog đầy đủ, gồm cả GROUP field), `levels` (dict theo tầng leaf/join/post → dict tên operator → list profile của các lần gọi), `counts` (operators per level, per category, số field, số operator khác nhau). Operator nội bộ của platform operator đưa vào profile với `config` rỗng, khai báo tường minh qua trường `implicit`. `rank` của scale-fix **không** vào profile.

**Alternatives considered:**
Profile là text đã render: bỏ vì không phân biệt được operator do generator chọn với operator do platform kéo theo, và không mang config.
Mọi operator trong text (kể cả rank của scale-fix) vào profile: bỏ vì `rank` của scale-fix xuất hiện ở *mọi* join scale-sensitive — nó là scaffolding bắt buộc để tạo lovel, không phải lựa chọn của generator. Đếm nó sẽ chiếm ~40% lượt operator và làm mờ phần thông tin còn lại. Quyết định này theo chỉ dẫn tag `scale-fix` trong `Diary/code-technique.md`.
Đếm operator theo số lần render để khớp text: bỏ vì operator lặp argument (`group_*` mode 3/4/5 nhúng lại `x` vào `bucket(rank(x))`; `trade_when` render 3 lần) khiến số lần render ≠ số lần gọi logic. Invariant đúng là coverage hai chiều theo **tên** operator.

**Rationale:** profile là đầu vào cho tầng heuristic/analysis sau, nên nó phải phản ánh **cái đã dựng** (logical call + config của nó), không phải cái đã render. Tách `implicit` khỏi `config` giữ nguyên nguyên tắc "config = tham số do draw sinh ra"; `implicit` là operator bị kéo theo, không có tham số do ta chọn.

**Impact on reported results:** verify bằng coverage hai chiều theo tên operator trên 200 expression ngẫu nhiên (N=1,2,3,6,12): 0 vi phạm. Trước khi thêm `implicit`, sai lệch là 87/100 expression — chủ yếu do `group_*` mode 3/4/5 (3/5 xác suất). Nếu reviewer hỏi "tại sao số operator trong profile ≠ số lần xuất hiện trong text", câu trả lời là operator lặp argument.

**Sentiment:** 8 — quyết định về ranh giới "operator nào thuộc về profile" ảnh hưởng mọi thống kê tầng sau, và chỉ đúng khi invariant verify được.

## 2026-10-28T17:47:35Z | methodology | score: 7

**Decision:** Replay bit-exact bằng config đã ghi, không bằng seed. Ghi thêm `bucket_range` (chỉ mode 3-5) vào config của Group và `tree` vào profile.

**Alternatives considered:**
- Seed replay: Docs §8.5 nói chỉ cố định được stream 1; các stream khác vẫn random.
- Parse lại text expression: dễ sai với implicit operator và tham số lặp.
- Ghi bucket_range ở mọi mode: thừa, mode 1-2 không render nó.

**Rationale:** config là nguồn sự thật duy nhất của tham số đã draw; cây cho cấu trúc.

**Impact on reported results:** Expression sinh ra không đổi: snapshot 260 expression Group trước/sau sửa giống hệt. Chỉ profile đổi hình dạng (thêm `tree`, thêm `bucket_range`, level "rank").

**Sentiment:** 7 — reviewer sẽ hỏi vì sao không dùng seed.

## 2026-10-28T18:05:01Z | methodology | score: 6 | tag: docs-expression-builder

**Tags:** docs-expression-builder

**Decision:** Tài liệu hóa bộ sinh như một thiết bị đã đo (số mẫu, kết quả, độ lệch) và tách rõ ba loại phát biểu: đã đo, chưa kiểm (giả thuyết), lựa chọn thiết kế chưa tối ưu theo kết quả platform.

**Alternatives considered:**
- Ghi một con số duy nhất cho n=22: bỏ vì hai lần đo (2/60 và 0/150) mâu thuẫn nhau, một con số che mất sự bất định.
- Ghi nguyên nhân n=22 như sự thật: bỏ vì chưa có phép đo xác nhận.
- Sửa lỗi n=22 trong lượt này: bỏ vì yêu cầu chỉ là cập nhật tài liệu; sửa sẽ đổi hành vi sinh expression.

**Rationale:** nhất quán với quy tắc không báo cáo kết luận chưa được kiểm chứng. Hằng số `VARIADIC_MAX_OPERANDS`, `VARIADIC_PROBABILITY`, `POST_WRAPPERS`, `max_wrappers` được ghi là lựa chọn thiết kế vì chưa có local oracle để so sánh chúng.

**Impact on reported results:** không đổi code hay expression sinh ra. Nếu reviewer hỏi về tỉ lệ expression vượt giới hạn operator, số liệu hiện có là hiếm (khoảng 1% ở n=22, 0 ở n <= 20) nhưng chưa đủ mẫu để khẳng định.

**Sentiment:** 6 — ranh giới giữa số đo và giả thuyết là thứ reviewer sẽ hỏi.

## 2026-10-28T18:30:18Z | methodology | score: 8 | tag: scope-as-filter

**Tags:** scope-as-filter

**Decision:** Chưa đổi code. Ghi lại số đo độ phong phú của không gian field theo từng trục scope, làm cơ sở cho quyết định coi region/delay/universe như bộ lọc.

**Alternatives considered:**
- Chọn scope đều trên 41 scope: thiên về USA (12) và EUR (10) vốn trùng catalog bên trong vùng; 19 catalog khác nhau.
- Chọn đều theo (region, delay) hoặc theo 19 catalog khác nhau: cân bằng hơn về field, nhưng bỏ qua khác biệt universe về tập cổ phiếu mà phép đo này không thấy.
- Chỉ dùng USA_1: pool lớn nhất (36854 MATRIX) nhưng một vùng duy nhất.

**Rationale:** số đo (cache 2026-10-22, MIN_COVERAGE=0.7, MATRIX+VECTOR theo fieldid):
- Universe: cùng region+delay, Jaccard nhỏ nhất 0.9247 (ASI), 1.0 ở EUR/GLB/HKG/TWN, 0.9785 ở USA d1.
- Delay: cùng region+universe, Jaccard 0.05 đến 0.17; d0-only 2203 id ở USA.
- Region (delay 1): USA vs vùng khác 0.03 đến 0.16; cụm ASI/HKG/KOR/TWN 0.55 đến 0.74; DEU/GBR 0.75.
- Hợp 41 scope 78059 id, scope lớn nhất 46022; 0 id có mặt ở cả 41 scope, 8603 id chỉ có ở 1 scope.
- Kích thước MATRIX min 137, median 7566, max 36854 (gấp 269 lần).
- Số category hiệu dụng (exp entropy, MATRIX, rút đều): min 1.51 (DEU_0, GBR_0: analyst 90%), median 4.41, max 6.19.

**Impact on reported results:** scope được chọn quyết định pool và phân phối category; main.py hiện cố định scopes[-3] = USA_1_TOP3000, scope giàu nhất. Kết quả trên scope này không suy ra được cho vùng khác.

**Latent behaviour found, not fixed:** theme được áp lên cả GROUP field (_pool_size và _sample). GROUP chỉ có category pv (39 scope), other (25), model (6). THEME=['fundamental','model'] đưa GROUP về 0 hoặc 1 field ở cả 41 scope, dưới MIN_POOL_SIZE nên group_* bị tắt ở 39 scope (2 scope còn lại vốn không đủ GROUP). Cần quyết định của user: theme có nên chỉ áp cho MATRIX/VECTOR.

**Sentiment:** 8 — universe gần như không thêm field trong khi bị đếm như 41 lựa chọn, và theme hiện tắt cả một họ operator mà không báo.

## 2026-10-28T18:47:29Z | methodology | score: 8 | tag: scope-as-filter

**Tags:** scope-as-filter

**Decision:** Scope được rút bằng 2 bước: region đều trong REGION (rỗng = cả 11 region), rồi scope đều trong region đó. Theme áp cho cả MATRIX, VECTOR, GROUP.

**Alternatives considered:**
- Rút đều trên 41 scope: USA 12 và EUR 10 chiếm 22/41 dù chỉ có 2 catalog khác nhau mỗi vùng theo delay.
- Rút đều trên 19 catalog khác nhau: cân bằng về field, bị loại vì user chỉ muốn lọc theo region.
- Theme chỉ áp cho MATRIX/VECTOR: bị loại theo quyết định của user.

**Rationale:** user muốn quản lý region như THEME, danh sách do user viết. Rút region trước rồi mới rút scope giữ cho mỗi region cùng xác suất; đo 11000 lần: REGION rỗng cho mỗi region 960 đến 1059 lần, ['USA','EUR'] cho 5425/5575. Trong region, delay và universe được rút đều, nên với USA delay 0 và delay 1 có xác suất ngang nhau (6 scope mỗi delay) dù pool delay 0 nhỏ hơn nhiều (MATRIX 6498 so với 36854).

**Impact on reported results:** mỗi lần chạy main thấy một scope ngẫu nhiên thay vì USA_1_TOP3000, nên số liệu giữa các lần chạy không so sánh trực tiếp. Với THEME = ['fundamental', 'model'], GROUP còn 0 hoặc 1 field ở hầu hết scope, group_* tắt, và pool delay 0 nhỏ hơn rõ (USA_0 MATRIX 1634 so với USA_1 17096).

**Sentiment:** 8 — quyết định ai được thấy field nào, reviewer sẽ hỏi vì sao delay 0 và 1 có trọng số bằng nhau.

## 2026-10-29T15:32:31Z | methodology | score: 6 | tag: ace-lib-docs

**Tags:** ace-lib-docs

**Decision:** Ghi lại 15 bất đối xứng của reference code thay vì sửa chúng, và đánh dấu rõ đây là code tham khảo không phải code dự án.

**Alternatives considered:**
- Copy `ace_lib.py` vào dự án: bị cấm theo rule 16 và làm mất ranh giới giữa code tham khảo và code của dự án.
- Chỉ ghi endpoint và không ghi quy ước: thiếu phần khó nhất, tức là cách biết một simulation đã xong.
- Sửa các bất đối xứng ngay trong reference: bị cấm theo rule 16.

**Rationale:** hai điểm lệch có ảnh hưởng đến kết luận khoa học nếu ai đó dùng lại logic kiểm tra: `check_prod_corr_test` dùng `<= threshold` còn `check_self_corr_test` dùng `<`; và khi thiếu dữ liệu thì prod corr trả "NONE" còn self corr trả "PASS". Code dự án mới phải viết lại với một quy ước thống nhất và ghi rõ quy ước đó.

**Impact on reported results:** không ảnh hưởng số liệu hiện có; dự án chưa dùng các hàm kiểm tra correlation này.

**Sentiment:** 6 — ranh giới giữa "ghi nhận" và "vá" là điều reviewer sẽ kiểm.

## 2026-10-29T15:47:40Z | methodology | score: 6

**Decision:** `if_else` mode 1 trả chỉ báo 0/1 cộng dồn qua `ts_sum(·, dz)`, `dz` rút từ [10, 52] theo `distribution`; `mode` rút đều từ {0, 1}.

**Alternatives considered:**
- `if_else(cond, 1, 0)` trần: user nhận xét đơn điệu.
- `dz` cố định: user yêu cầu random trong 10..52.

**Rationale:** chỉ báo nhị phân thô gần như không mang thông tin xếp hạng; cộng dồn theo cửa sổ (khoảng 2 tuần đến 1 năm giao dịch ở 52 ngày là 1/5 năm) cho tín hiệu liên tục hơn. Khoảng 10..52 do user chọn, chưa có trích dẫn.

**Impact on reported results:** phân phối alpha `if_else` đổi: một nửa số lần gọi cho ra dạng `ts_sum(...)`. Alpha `if_else` sinh trước đây không còn tái lập từ profile cũ (thiếu `mode`).

**Sentiment:** 6 — thay đổi phân phối expression, reviewer sẽ hỏi vì sao 10..52.

## 2026-10-29T15:56:38Z | methodology | score: 7

**Decision:** Chỉ bốc field có `dataset_valueScore < 4`, áp dụng lúc bốc, không lúc fetch.

**Alternatives considered:**
- Lọc lúc fetch như `MIN_COVERAGE`: phải fetch lại toàn bộ cache, và không đổi ngưỡng được bằng một dòng.
- `<= 4`: user viết `< 4`.

**Rationale:** theo yêu cầu user; ngưỡng đặt ở `main.py` như `MIN_COVERAGE`. `valueScore` là thuộc tính của dataset, nên cắt loại cả dataset. Chưa có trích dẫn vì sao 4; `how_to_use.py` dùng `0 < valueScore < 10` làm ví dụ.

**Impact on reported results:** tập field nguồn nhỏ đi (MATRIX còn 71.5 %, VECTOR 61.2 %, GROUP 68.8 % trên 123 archive), nên phân phối alpha đổi. Alpha sinh trước đây có thể dùng field score >= 4.

**Sentiment:** 7 — đổi tập field gốc, reviewer sẽ hỏi vì sao 4.

## 2026-10-29T16:01:03Z | methodology | score: 7

**Decision:** khi n field không thể vừa 64 operator, bỏ field cuối thay vì raise hoặc trả expression vượt giới hạn.

**Alternatives considered:**
- Raise `ValueError` như cũ: user yêu cầu không báo lỗi.
- Trả cây nhỏ nhất vượt giới hạn: platform từ chối.
- Bỏ field ngẫu nhiên: field đã được bốc ngẫu nhiên và độc lập nên bỏ cuối không thiên lệch phân phối field.

**Rationale:** yêu cầu của user: hàm phải luôn sinh expression hợp lệ.

**Impact on reported results:** với n >= 22, expression chứa ít field hơn n; n_data_fields trong profile là số thật. Đo: n = 23..100 cho 21 đến 22 field.

**Sentiment:** 7 — số field trong alpha khác số field yêu cầu.

## 2026-10-29T16:18:48Z | methodology | score: 8

**Decision:** profile là genotype tất định của expression: `tree` đầy đủ (kể cả rank scale-fix, gắn origin), các view đếm là hàm của tree, `rendered` nhân multiplicity đo từ text.

**Alternatives considered:**
- Profile là cây build nguyên trạng: thiếu gene (rank), thừa gene (data.group).
- Profile là bảng đếm theo text: text là phenotype, mất thông tin operator nào do generator chọn.

**Rationale:** lọc nên làm lúc phân tích, không lúc ghi; hệ số lặp của operator đo từ text thay vì hard-code.

**Impact on reported results:** counts của profile đổi nghĩa (unique so với rendered); heuristic stage phải chọn view.

**Sentiment:** 8 — đổi schema profile, ảnh hưởng mọi phân tích phía sau.

## 2026-10-29T16:28:37Z | methodology | score: 8

**Decision:** `build` raise khi operator_limit < 3(n-1) + V, không bỏ field.

**Alternatives considered:**
- Bỏ lá cuối cho tới khi vừa (lượt trước): expression chứa ít field hơn draw, lệch profile/draw.
- Sàn = POST_WRAPPERS * n (đề xuất ban đầu của user): đo cho thấy thấp hơn sàn thật.

**Rationale:** sàn đo trực tiếp trên level nghèo nhất; mọi field draw đều có trong expression, nên draw và expression nhất quán.

**Impact on reported results:** n lớn cần OPERATOR_LIMIT lớn hơn; không còn trường hợp n_data_fields < n.

**Sentiment:** 8 — bảo toàn tương ứng draw và expression.

## 2026-10-29T16:39:40Z | methodology | score: 7

**Decision:** floor của build = JOIN_COST * (n - 1) + n (trường hợp xấu nhất toàn VECTOR), không dùng số VECTOR thật của draw.

**Alternatives considered:**
- 3(n-1) + V (chính xác): V ngẫu nhiên nên raise không nhất quán với cùng một limit.
- POST_WRAPPERS * n: thấp hơn sàn thật.

**Rationale:** ngưỡng chỉ phụ thuộc n nên user đặt OPERATOR_LIMIT một lần là chạy được mọi draw.

**Impact on reported results:** ngưỡng cao hơn mức cần khi draw ít VECTOR; không đổi expression được sinh.

**Sentiment:** 7 — đánh đổi nhất quán lấy ngưỡng bảo thủ.

## 2026-10-29T16:47:38Z | methodology | score: 7

**Decision:** floor không chứa POST_WRAPPERS; post wrapper là best-effort trên phần ngân sách còn dư.

**Alternatives considered:**
- floor = POST_WRAPPERS * n: thấp hơn sàn thật (đo ở lượt trước).
- floor worst case 4^P * floor + 5(4^P - 1)/3 (sqrt lặp 4x, +5): 297 với n = 5, P = 2, vượt trần platform 64 nên không dùng được.

**Rationale:** _post_wrap bỏ wrapper làm vượt limit, nên build không bao giờ vượt limit dù P lớn (0/300 vi phạm ở mọi limit đã đo).

**Impact on reported results:** số post wrapper thực tế <= POST_WRAPPERS và giảm khi limit sát floor (ở limit = floor, 57% build không có wrapper nào so với 33% kỳ vọng).

**Sentiment:** 7 — ảnh hưởng phân phối cấu trúc expression khi limit chặt.

## 2026-10-29T16:54:15Z | methodology | score: 6

**Decision:** giữ floor = join_cost * (n - 1) + n, không thay join_cost bằng POST_WRAPPERS + 1.

**Alternatives considered:**
- (POST_WRAPPERS + 1) * (n - 1) + n: khớp chỉ khi POST_WRAPPERS = 2; thấp hơn sàn thật khi P < 2, cao hơn cần thiết khi P > 2.

**Rationale:** join_cost là chi phí đo của một join (1 binary + 2 rank), không phụ thuộc số post wrapper; post wrapper chỉ áp một lần trên node gốc, không theo từng join.

**Impact on reported results:** none (không đổi code).

**Sentiment:** 6 — tránh ngưỡng sai khi đổi POST_WRAPPERS.

## 2026-10-29T17:10:18Z | methodology | score: 7

**Decision:** add, multiply, subtract được dùng như VARIADIC (n >= 3 operand) bên cạnh max, min; divide không.

**Alternatives considered:**
- Giữ chỉ max, min: không dùng khả năng n-ary của add, multiply, subtract mà mô tả platform ghi.
- Thêm divide: loại, chỉ nhận hai operand, và lý do loại khỏi BINARY_POOL (mẫu số 0) chưa đổi.

**Rationale:** mô tả platform: add "two or more inputs", multiply "two or more inputs", subtract "two or more inputs"; subtract tính trái sang phải. Một lời gọi n-ary tốn n + 1 operator sau khi rank-wrap, so với 3(n - 1) cho chuỗi join nhị phân.

**Impact on reported results:** tăng tỷ lệ join nhiều operand; subtract n-ary là phép trừ liên tiếp nên thứ tự operand ảnh hưởng giá trị. Chưa xác nhận trên simulation thật.

**Sentiment:** 7 — đổi phân phối join, chưa xác nhận bằng simulation.

## 2026-10-29T17:17:43Z | methodology | score: 7

**Decision:** divide trở lại BINARY_POOL, render divide(x, y + 0.0001).

**Alternatives considered:**
- divide(x, add(y, 0.0001)): đúng mô tả platform nhưng tốn thêm 1 operator mỗi lần dùng.
- Để divide ngoài pool (quyết định 2026-10-26): tránh lỗi mẫu số 0 nhưng bỏ một phép toán hợp lệ.

**Rationale:** epsilon 0.0001 lấy từ mô tả platform của divide trong cache/operators.csv; viết infix nên số operator không đổi. Epsilon chỉ chặn mẫu số đúng bằng 0; y gần -0.0001 vẫn cho giá trị rất lớn.

**Impact on reported results:** thêm một operator vào không gian join; divide không scale-fix nên một operand cỡ lớn có thể lấn át tỷ số. Chưa xác nhận trên simulation.

**Sentiment:** 7 — đổi không gian tìm kiếm, chưa kiểm.

## 2026-10-29T17:20:36Z | methodology | score: 8

**Decision:** divide render x / (x + y + 0.0001) thay vì x / (y + 0.0001).

**Alternatives considered:**
- divide(x, y + 0.0001): giữ nghĩa x / y, chỉ chống y = 0 đúng điểm.
- divide(x, add(y, 0.0001)): cùng ý, tốn thêm 1 operator.

**Rationale:** theo yêu cầu của user. Giá trị là tỷ trọng x trong x + y: giữ cùng dấu và cùng bậc với x, bị chặn trong [0, 1] khi x, y cùng dấu dương.

**Impact on reported results:** divide không còn là phép chia x cho y; một reviewer hỏi tên operator sẽ thấy không khớp phép tính. Mẫu số vẫn về 0 khi x + y = -0.0001.

**Sentiment:** 8 — tên operator không còn khớp phép tính, cần nói rõ trong paper.

## 2026-10-29T17:34:13Z | methodology | score: 8

**Decision:** Trạng thái cuối của pool join: VARIADIC_POOL = add, max, min, multiply (4 operator); subtract không phải VARIADIC; divide ở BINARY_POOL và render divide(x, y + x + 0.0001). Entry 2026-10-29T17:10:18Z (subtract là VARIADIC) và entry 2026-10-29T17:17:43Z (divide(x, y + 0.0001)) đã bị thay thế bởi entry này.

**Alternatives considered:**
- subtract n-ary (x - y - z): bị loại theo chỉ dẫn của user; subtract giữ làm join nhị phân.
- divide(x, y + 0.0001): giữ nghĩa x / y; user chọn dạng có x trong mẫu số.
- divide(x, add(y, 0.0001)): đúng mô tả platform nhưng tốn thêm 1 operator mỗi lần dùng.

**Rationale:** theo chỉ dẫn của user. Giá trị của divide là x / (x + y + 0.0001), tức tỷ trọng của x trong x + y, không phải x / y. Epsilon 0.0001 lấy từ mô tả divide trong cache/operators.csv. x được render hai lần nên divide vào REPEATING, nghĩa là level "calm" loại divide khỏi pool binary.

**Impact on reported results:** tên operator divide không còn khớp phép tính, cần nói rõ trong paper. Mẫu số vẫn về 0 khi x + y = -0.0001. divide chưa nằm trong SCALE_SENSITIVE nên không rank-wrap. Chưa xác nhận trên simulation rằng platform chấp nhận cú pháp infix này, hay đếm "+" infix là một operator.

**Sentiment:** 8 — đổi ngữ nghĩa một operator và phân phối join, chưa kiểm trên platform.

## 2026-10-29T17:47:54Z | methodology | score: 7 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Decision:** (đề xuất, chưa code) LLM chỉ sinh phần giải thích đi kèm alpha, không nằm trong đường tạo chuỗi nộp lên BRAIN. Đầu vào của LLM là tree của profile cộng mô tả operator và metadata field, không phải chuỗi đã render.

**Alternatives considered:**
- Cho LLM viết lại expression dễ đọc hơn: loại, mọi lần sinh lại đều có thể đổi behavior.
- Đưa chuỗi đã render cho LLM: loại, chuỗi lặp subtree (group_*, sqrt, if_else, divide render đối số nhiều lần) và không phân biệt rank scaffolding với rank do builder chọn.

**Rationale:** replicate chỉ đọc profile["data"]["group"] và profile["tree"], nên thêm khoá giải thích vào profile không thể đổi chuỗi. Node rank scaffolding có level == "rank" trong tree nên LLM không kể nó như một tín hiệu.

**Impact on reported results:** không đổi số nào; chuỗi nộp vẫn là chuỗi build gốc. Rủi ro còn lại là LLM mô tả sai ngữ nghĩa (thứ tự y, x của ts_regression, ý nghĩa rettype, filter=true biến NaN thành 0 sau rank).

**Sentiment:** 7 — ranh giới giữa phần sinh và phần diễn giải, reviewer sẽ hỏi.

## 2026-10-29T17:52:22Z | methodology | score: 8 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Decision:** (đề xuất, chưa code) Dạng đọc được của alpha là một bước render từ profile["tree"]: header comment /* HYPOTHESIS / IMPLEMENTATION / HINT */, biến gán một lần cho subtree bị render lặp, rồi biểu thức cuối. Ràng buộc là behavior không đổi, không phải chuỗi không đổi; phiên bản trước của trợ lý đã giả định nhầm là chuỗi không đổi.

**Alternatives considered:**
- Giữ chuỗi gốc, chỉ đặt giải thích vào regular_desc qua set_alpha_properties (ace_lib.py): an toàn tuyệt đối với behavior nhưng không giải quyết vấn đề lặp subtree.
- Chuyển mọi call sang infix: loại cho filter=true, vì docstring MatrixBinary ghi filter=true biến NaN thành 0, còn infix chưa được chứng minh làm vậy.

**Rationale:** biến gán một lần giải quyết đúng vấn đề lặp (group_*, sqrt, if_else, divide, trade_when render đối số 2 đến 4 lần). Phần cấu trúc sinh bằng template từ tree; chỉ HYPOTHESIS và HINT cần LLM và phải gắn nhãn giả thuyết.

**Impact on reported results:** nếu platform chấp nhận cú pháp, số liệu không đổi. Chưa xác nhận trong repo: platform có nhận comment block, nhiều câu lệnh, biến, và có đếm operator theo lượt dùng biến hay theo lượt gán; chuỗi dài hơn có chạm giới hạn độ dài không.

**Sentiment:** 8 — định hình lại ràng buộc thiết kế, reviewer sẽ hỏi cách chứng minh tương đương.

## 2026-10-29T17:55:53Z | methodology | score: 9 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Decision:** (tổng hợp, chưa code) Mục tiêu: dùng LLM để alpha do builder sinh ra tường minh và dễ hiểu với con người. Bất biến là behavior của chính expression, không phải từng ký tự của chuỗi. Entry 2026-10-29T17:47:54Z giả định "chuỗi nộp không đổi" và đã bị hiệu chỉnh bởi entry này.

**Dữ kiện quan trọng:**
- Vấn đề (1): máy đọc được, người không. Ví dụ đã phân tích: subtract(rank(min(rank(vec_avg(mdl109_exp_div_payout)), rank(vec_stddev(time_window_labels)), rank(anl11_2tic))), rank(ts_regression(min_last_trade_price_30m_pre_close_2, vec_max(mdl109_es_ebitda_fy1_r3m), 72, lag=4, rettype=0)), filter=true). 11 operator, trong đó 5 là rank scaffolding (level == "rank" trong tree) và 6 do builder chọn; từ chuỗi không phân biệt được hai loại, từ tree thì có.
- Vấn đề (2): lặp phần tử chung. Với rank( và filter=true là lặp nhẹ; với group_*, sqrt, if_else, divide, trade_when cả subtree bị render 2 đến 4 lần.
- Nghĩa nằm ngoài chuỗi: min của các rank là weakest-link; ts_regression nhận y trước, x sau, rettype=0 là residual, lag áp lên x; filter=true chạy sau rank nên NaN thành 0 tức giá trị thấp nhất, không trung tính.
- Template mẫu của người viết: header /* HYPOTHESIS / IMPLEMENTATION / HINT TO IMPROVE THE ALPHA */, câu lệnh gán alpha = -group_rank(fnd2_ebitdm, industry) - group_rank(fnd2_ebitfr, industry); (có dấu ;), câu lệnh cuối không có ; là if_else(group_rank(fn_assets_fair_val_a, industry) > 0.5, alpha * 2, alpha). Cấu trúc là tín hiệu (alpha) cộng cổng (điều kiện từ field khác). Builder hiện không có kiểu tín hiệu cộng cổng.
- Header là metadata bọc ngoài, FASTEXPR không có decorator.

**Alternatives considered:**
- LLM viết lại expression: loại, không có cách kiểm tương đương ngữ nghĩa.
- Đưa chuỗi đã render cho LLM: loại, lặp subtree và lẫn scaffolding. Đưa profile["tree"], mô tả operator (cache/operators.csv) và profile["data"]["fields"] thay vào đó.
- Chỉ gắn giải thích vào alpha qua ace_lib.set_alpha_properties(regular_desc=...): an toàn tuyệt đối nhưng không giải quyết vấn đề lặp.
- Chuyển call sang infix như template mẫu: loại, filter=true của add, subtract, multiply biến NaN thành 0 còn infix thì NaN lan truyền, behavior đổi.

**Rationale:** biến gán một lần giải quyết vấn đề lặp. Phần Implementation sinh được bằng template từ tree, chính xác tuyệt đối. HYPOTHESIS và HINT cần LLM và phải gắn nhãn giả thuyết, vì chọn operator và field là ngẫu nhiên nên lời giải thích chỉ là hậu nghiệm, khác với template của người viết nơi hypothesis có trước. Khớp với system prompt trong Docs/LLM_example/example.py ("Distinguish facts from hypotheses"). Cách kiểm: expand dạng đọc được (bỏ comment, thay biến bằng subtree) rồi so từng ký tự với chuỗi gốc; cách này chỉ chứng minh renderer nhất quán, không chứng minh platform đánh giá biến giống hệt.

**Impact on reported results:** none nếu platform chấp nhận cú pháp. Rủi ro còn lại: LLM mô tả sai thứ tự y/x, rettype, tác dụng filter=true sau rank.

**Chưa xác nhận trong repo:**
- Platform có nhận comment block, nhiều câu lệnh, biến và ; không. ace_lib.generate_alpha đưa chuỗi regular vào payload nguyên văn nên gửi được, nhưng chấp nhận hay không thì chưa biết; chuỗi sai là simulation không chạy.
- Platform đếm operator theo lượt dùng biến hay lượt gán; OPERATOR_CALL đếm theo text nên dạng biến có thể bị đếm thiếu, giống vấn đề infix đã ghi trong Docs/platform/catalog/all-operators.md.
- time_window_labels và anl11_2tic là field gì (không có trong text repo); cột nào trong 19 cột metadata chứa mô tả field.
- Docs/LLM_example/example.py dùng ChatOllama (lfm2.5-thinking, localhost:11434, temperature 0.7) nên cùng alpha có thể ra văn bản khác nhau; cần hạ temperature và cache theo hash profile; langchain_ollama có trong pyproject.toml hay chưa chưa kiểm.

**Trạng thái:** user yêu cầu dừng, chưa code, chưa chọn dạng đầu ra hay nơi lưu. Câu hỏi chờ trả lời: dạng đọc được được nộp thay chuỗi dày đặc, hay chỉ làm mô tả đi kèm.

**Sentiment:** 9 — định nghĩa lại ràng buộc và ranh giới giữa phần sinh và phần diễn giải, nhiều điểm reviewer sẽ hỏi.

## 2026-10-30T16:06:51Z | methodology | score: 8 | tag: parallel-generation

**Tags:** parallel-generation

**Decision:** Sinh alpha song song bằng ProcessPoolExecutor, mỗi worker giữ một bản ExpressionBuilder (pickle qua initargs), trả kết quả theo thứ tự hoàn thành. Giá trị mặc định WORKERS = 8, ALPHA_COUNT = 1000.

**Alternatives considered:**
- Thread: loại, đo thấy chậm hơn tuần tự (3.7 so với 12.8 alpha/s ở 8 thread).
- asyncio: loại, bước sinh là CPU-bound.
- joblib: không thêm, ProcessPoolExecutor trong stdlib làm cùng việc và dự án chưa có joblib.

**Rationale:** thiết kế ablation: một nhánh đối chứng (tuần tự, chạy hai lần để đo nhiễu) và các nhánh pool x1/x4/x8/x16, mỗi nhánh 1000 alpha; so thời gian, số expression khác nhau, replicate khớp, và phân phối (KS trên operator_count, total variation trên operator ngoài cùng). Khoảng nhiễu lấy từ hai lần chạy tuần tự cùng cấu hình.

**Impact on reported results:** phân phối alpha không đổi trong khoảng nhiễu đo được. Hạn chế: một scope, N=2, limit 14; mỗi process dùng entropy OS riêng nên không có hai alpha trùng chuỗi random, nhưng vẫn không tái lập được một lần chạy (seed không lưu).

**Sentiment:** 8 — reviewer sẽ hỏi song song hóa có làm lệch phân phối không; đã có số đo và khoảng nhiễu.

## 2026-10-30T16:21:06Z | methodology | score: 7 | tag: Expression-builder accelerate

**Tags:** Expression-builder accelerate

**Decision:** Giữ tạm WORKERS = 16 cho bước sinh song song.

**Alternatives considered:**
- 20 worker: đo thấy chậm hơn 3 đến 6%, tranh lõi với tiến trình chính.
- 8 worker: 144.7 alpha/s, thấp hơn 16 khoảng 20%.
- Tuần tự: 22.4 alpha/s.

**Rationale:** số đo 1000 alpha, lặp 3 lần, chạy xen kẽ 16 và 20 để loại ảnh hưởng thứ tự. Ablation phân phối: KS(operator_count) từ 0.016 đến 0.039 và TV(operator ngoài cùng) từ 0.107 đến 0.135 so với tuần tự, trong khi nhiễu giữa hai lần chạy tuần tự là 0.027 và 0.132.

**Impact on reported results:** không đổi phân phối alpha trong khoảng nhiễu đo được; đổi WORKERS chỉ đổi tốc độ. Hạn chế: một scope, N=2, limit 14; một lần chạy không tái lập được vì seed của draw field không được lưu.

**Sentiment:** 7 — reviewer sẽ hỏi song song hóa có làm lệch phân phối không.

## 2026-10-30T16:32:30Z | methodology | score: 7 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Decision:** (phân tích, chưa code) Mô hình template mẫu thành ba phần độc lập: tín hiệu S = -r(A) - r(B) với r = group_rank trong ngành (giá trị trong [0,1]), cổng G = 1[r(C) > 0.5] từ field thứ ba, và đầu ra out = S * (1 + G), tức if_else(G, 2S, S). Cổng đổi độ lớn của tín hiệu, không đổi hướng.

**Alternatives considered:**
- Coi cổng như if_else của builder: loại, if_else của builder so sánh s1*ts_rank(x) với s2*ts_rank(y) và trả chính x hoặc y, không có nhánh nhân hệ số.
- Coi alpha = S như một biến: ghi nhận là cùng vấn đề subtree lặp đã nêu (profile tree là cây, S xuất hiện hai lần trong chuỗi).

**Rationale:** S nằm trong [-2, 0] khi không có NaN nên out nằm trong [-4, 0]; dấu của tín hiệu không đổi và việc đưa về trung tính thị trường nằm ở cài đặt simulation (chưa kiểm). Mỗi quyết định trong template có lý do đi trước (chia theo ngành vì tỷ trọng EBIT nội địa và nước ngoài khác nhau theo ngành), trong khi builder chọn ngẫu nhiên nên HYPOTHESIS chỉ có thể là hậu nghiệm.

**Impact on reported results:** none; phân tích, chưa đổi code. Nếu sau này builder sinh kiểu tín hiệu cộng cổng thì phân phối alpha sinh ra đổi.

**Sentiment:** 7 — một cấu trúc alpha phổ biến mà builder chưa phủ, reviewer sẽ hỏi.

## 2026-10-30T17:03:57Z | methodology | score: 7 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Decision:** Bước LLM đầu tiên chỉ viết header comment (HYPOTHESIS / IMPLEMENTATION / HINT) và để nguyên expression. Model theo example.py: lfm2.5-thinking; temperature 0.2 thay vì 0.7 (quyết định của trợ lý, giảm khác biệt giữa các lần chạy, chưa đo).

**Alternatives considered:**
- lfm3:latest (1.7B): loại tạm, 18 đến 19s mỗi alpha và trả rỗng 3/3.
- qwen3:0.6b: cụ thể hơn nhưng quan sát thấy khẳng định sai về operator (kth_element là backfill; nói group_scale khi không có).
- Bỏ HYPOTHESIS: giữ, đúng template mẫu, kèm nhãn "đoán hậu nghiệm" trong prompt.

**Rationale:** IMPLEMENTATION có thể sinh chính xác bằng template từ tree (đã đề xuất trước đó); để LLM viết phần này làm lộ lỗi mô tả sai. Kết quả quan sát: với model cỡ 1B, văn bản hoặc chung chung hoặc sai sự thật, nên phần mô tả "facts" không nên giao cho LLM.

**Impact on reported results:** none; chuỗi expression không đổi. Rủi ro: nếu comment block bị platform từ chối thì chuỗi có comment không chạy được; chưa kiểm.

**Sentiment:** 7 — khẳng định thực nghiệm rằng LLM nhỏ mô tả sai operator, ảnh hưởng thiết kế bước render.

## 2026-10-30T17:13:19Z | methodology | score: 9 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Decision:** LLM được phép một sửa đổi duy nhất lên code: đặt tên cho sub-expression lặp. Mọi đầu ra qua kiểm tương đương bằng text (expand rồi so với chuỗi gốc) trước khi dùng. Đầu ra bị ép vào schema pydantic.

**Alternatives considered:**
- Để LLM viết lại tự do: loại, user chỉ ra nguy cơ đổi behavior.
- Chỉ prompt, không kiểm: loại, quan sát LLM làm hỏng 2/2 alpha phức tạp.
- Dạng đọc được sinh bằng template từ tree, không dùng LLM cho code: chưa làm, vẫn là phương án an toàn nhất và không tốn lần gọi LLM.

**Rationale:** phép kiểm chứng minh chuỗi sau khi thay biến là chuỗi gốc, không chứng minh platform đánh giá "name = ...;" giống hệt; cái đó cần simulate hoặc xác nhận từ docs. Quan sát: lfm2.5-thinking (1.2B) hỏng alpha ở 2/2 mẫu có 3 operator trở lên (mất ngoặc; group_scale thành ts_rank), nên code không giao cho LLM nếu không có phép kiểm này.

**Impact on reported results:** none khi phép kiểm chặn đúng; alpha nộp vẫn đúng chuỗi gốc. Chưa biết tỷ lệ bị từ chối trên mẫu lớn (mới 3 mẫu).

**Sentiment:** 9 — chứng cứ thực nghiệm cho thiết kế LLM chỉ tạo comment cộng phép kiểm.

## 2026-10-30T17:18:02Z | methodology | score: 7 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Decision:** Chưa đổi model; giữ lfm2.5-thinking. Ghi kết quả thử: lfm3:latest 0/3, codegemma:2b 0/3, lfm2.5-thinking 1/3 (n=3 mỗi model, mẫu nhỏ, mẫu không cùng nhau giữa lfm2.5 và hai model còn lại).

**Alternatives considered:**
- lfm3 reasoning=False: JSON hợp lệ nhưng nội dung alpha vô nghĩa ("...", "join", rỗng).
- lfm3 mặc định: thinking ăn hết token, content rỗng; num_ctx 8192 không cứu được.
- codegemma:2b: không thinking, trả alpha rỗng.

**Rationale:** model dưới 2B không giữ nguyên được chuỗi dài chứa nhiều ngoặc và đối số; phép kiểm chặn đúng, nên không ảnh hưởng alpha nộp. Tỷ lệ qua thấp khiến bước LLM chép code không dùng được.

**Impact on reported results:** none; chuỗi nộp không đổi.

**Sentiment:** 7 — đo đạc loại hai model, ủng hộ tách code khỏi LLM.

## 2026-10-30T18:45:13Z | methodology | score: 8 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Decision:** Bước LLM chỉ chọn tên cho lời gọi hàm và viết ba đoạn comment; code render từ chuỗi gốc; không fallback tự động (lỗi thì raise). "supported" luôn hạ về "not_established"; hypothesis rỗng cũng vậy.

**Alternatives considered:**
- LLM tự viết code rồi kiểm (hướng cũ): 1/3 qua với model 1.2B.
- Cho đặt tên cả node nhị phân/ba ngôi (như file tham chiếu): bỏ, không biết thứ tự ưu tiên toán tử của platform; expression của builder có dạng 1.7311 * ts_rank(...) > ...
- Fallback tên xác định khi LLM sai (file tham chiếu): bỏ, im lặng đổi hành vi (Rule 13).

**Rationale:** HYPOTHESIS cho alpha sinh ngẫu nhiên không có bằng chứng, nên mặc định "not_established"; chỉ giữ "tentative" khi LLM tự ghi đó là đoán.

**Impact on reported results:** none; chuỗi alpha nộp (dòng cuối) bằng chuỗi gốc khi bỏ alias. Chưa kiểm platform nhận comment/gán.

**Sentiment:** 8 — quyết định về ranh giới LLM và code, ảnh hưởng độ tin cậy của mọi alpha có chú thích.

## 2026-10-30T19:12:40Z | methodology | score: 8 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Decision:** Model dùng để viết chú thích: qwen3.5:0.8b với reasoning=False. Sửa prompt để cấm tên alias trùng operator (model hay viết đúng tên operator của call).

**Alternatives considered:**
- qwen3.5:0.8b bật reasoning: loại, ăn hết token, content rỗng, 16s/lần và không có JSON.
- json_mode thay json_schema: loại, model trả lại payload đầu vào thay vì kế hoạch.
- num_predict 4096/16384/32768: loại, không cứu được, vẫn done=length với content rỗng.
- lfm2.5-thinking: giữ làm đối chứng, chậm hơn (203s/30 alpha) và ít alias hơn.

**Rationale:** lý do từ chối hầu hết là model đặt tên alias trùng tên operator của chính call đó (group_rank, ts_sum, vec_stddev, rank, ts_corr, abs...). Sửa prompt bằng cấm định danh + ví dụ cụ thể và cho phép trả 0 alias làm tỷ lệ hợp lệ trên 10 payload tăng từ 4/10 lên 9/10.

**Impact on reported results:** none; chuỗi alpha nộp vẫn là chuỗi gốc sau khi mở rộng alias, kiểm bằng phép mở rộng độc lập với hàm verify của pipeline.

**Sentiment:** 8 — số đo so sánh hai model trên cùng bài test.

## 2026-10-30T19:42:46Z | methodology | score: 8 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Decision:** HYPOTHESIS của alpha sinh ngẫu nhiên được gắn nhãn "tentative" khi model nêu được cơ chế kinh tế dựa trên mô tả field; "not_established" khi field không có mô tả. IMPLEMENTATION và HINT là sự thật về cách tính, nên không gắn nhãn giả thuyết.

**Alternatives considered:**
- Cho LLM tự suy ra field từ tên fieldid: loại, tên field không mang ngữ nghĩa.
- Bỏ HYPOTHESIS khỏi schema: loại, template mẫu của BRAIN có phần này và nó hữu ích khi được gắn nhãn đúng.

**Rationale:** trước khi resolve đối số, 0/40 alpha có HYPOTHESIS nội dung; sau đó 33/40 tentative. Ràng buộc "supported" vẫn bị chặn vì pipeline không có bằng chứng độc lập.

**Impact on reported results:** none; chỉ phần comment thay đổi, chuỗi alpha không đổi (kiểm bằng mở rộng alias độc lập).

**Sentiment:** 8 — thay đổi cách diễn giải alpha, ảnh hưởng trực tiếp tới phần người đọc.

## 2026-10-30T21:19:37Z | methodology | score: 8 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Decision:** Mọi alpha đều mang nhãn HYPOTHESIS [tentative] và đều có cả mô tả lẫn giả thuyết. Nhãn "not_established" và dòng mặc định bị bỏ.

**Alternatives considered:**
- Giữ ba nhãn và chỉ ép "tentative" khi có nội dung: loại, vẫn còn nhánh trả về dòng mặc định, tức là vẫn có alpha không được mô tả.
- Bắt model trả hypothesis_status riêng: loại, trường đó không thêm thông tin nào vì mọi giả thuyết đều là phỏng đoán.
- Sinh giả thuyết hoàn toàn bằng code, không cần LLM: chưa làm, vẫn giữ LLM làm nguồn chính và code chỉ làm dự phòng.

**Rationale:** operator rút ngẫu nhiên không bao giờ cho bằng chứng, nên "supported" là bất khả thi và "not_established" khiến người đọc tưởng alpha không có ý nghĩa. Nhãn "tentative" giữ đúng mức độ chắc chắn. Dự phòng từ profile bảo đảm không alpha nào trống.

**Impact on reported results:** none; chỉ phần comment thay đổi, chuỗi alpha không đổi (kiểm bằng mở rộng alias độc lập).

**Sentiment:** 8 — quyết định về cách trình bày alpha, người đọc quyết định dựa vào nó.

## 2026-10-31T16:15:26Z | methodology | score: 9 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Decision:** Chuyển kiểm tra tương đương của alpha từ so lexeme sang so AST, và chuyển việc chọn node đặt tên từ LLM sang Python. LLM chỉ được đổi tên các node Python đã chọn.

**Alternatives considered:**
- Giữ so lexeme và để LLM chọn node: loại, LLM có thể trả 0 alias và alpha không có tên; verify lexeme cũng không bắt được lỗi thứ tự ưu tiên toán tử.
- Dùng v2 thuần, bỏ prose của LLM: loại, xung đột với yêu cầu "mọi alpha luôn có mô tả và giả thuyết" của user.
- Đặt prose là optional trong schema: loại, model trả rỗng 25/25; đặt thành bắt buộc thì 0/25 rỗng.

**Rationale:** AST là đối tượng mà platform thực sự thực thi, nên tương đương phải đo trên AST. Chọn node tất định theo cấu trúc là quyết định đọc-lỗi, không phải tối ưu alpha, nên không cần LLM.

**Impact on reported results:** không đổi chuỗi alpha; chỉ đổi cách hiển thị. Đã kiểm 400 alpha: 400/400 AST sau khi mở rộng alias giống hệt bản gốc.

**Sentiment:** 9 — ảnh hưởng tới tính đúng đắn của thứ được nộp, reviewer sẽ hỏi.

## 2026-10-31T17:13:49Z | methodology | score: 8 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Decision:** LLM chỉ được đổi tên node, không được viết FASTEXPR; Python chọn node và đặt tên tất định khi không có LLM.

**Alternatives considered:**
- LLM viết toàn bộ expression readable: bỏ qua — model nhỏ sẽ bịa hoặc làm đổi ngữ nghĩa, và không có cách kiểm chứng ngoài việc so AST.
- Chỉ dùng tên tất định, bỏ hẳn LLM: giữ làm fallback, nhưng bỏ được phần "đọc như tiếng Anh" mà model đóng góp.
- Cho LLM tự chọn node cần đặt tên: bỏ qua — mở đường cho model thêm hoặc bỏ node, vi phạm bất biến "tên chỉ đổi, không thêm không bớt".

**Rationale:** ranh giới "model đổi tên, Python đổi cấu trúc" biến một bài toán không kiểm chứng được (LLM viết code) thành bài toán kiểm chứng được (so AST). Vì vậy verify_expansion kiểm 4 điều kiện và raise khi lỗi, thay vì sửa: một alpha sai phải bị loại chứ không được sửa âm thầm.

**Impact on reported results:** không có con số nào bị ảnh hưởng, nhưng nó quyết định alpha nào được nộp. Nếu reviewer hỏi "alpha nộp lên có đúng bằng alpha sinh ra không", câu trả lời là có, vì đẳng thức AST được kiểm mỗi lần build, và bằng chứng là trong Docs/research/methodology/readable-alpha.md §5.

**Sentiment:** 8 — ảnh hưởng trực tiếp tính hợp lệ của mọi alpha được nộp.

## 2026-10-31T17:38:21Z | methodology | score: 7 | tag: multi vs single simulation

**Tags:** multi vs single simulation

**Decision:** Khi noi project voi BRAIN simulation, dung multi-simulation cho batch alpha thuong, va single cho SuperAlpha.

**Alternatives considered:**
- Chi dung single-simulation: bo qua — mot request cho mot alpha, lau hon nhieu khi can hàng tram alpha.
- Multi cho moi thu ke ca SuperAlpha: bo qua — platform khong ho tro, code phai fallback ve single de dung.
- Gom alpha theo region/delay roi moi chunk 10: dung — yeu cau cua platform la moi alpha trong mot list multi phai cung region va delay.

**Rationale:** multi-simulation gom nhieu alpha vao mot POST, giam so request va so lan poll. Ranh gioi 2..10 alpha moi multi, 1..8 luong simulation chay song song. Rang buoc "cung region va delay" la dieu kien cua platform, khong phai kiem tra trong code — nen phan bo alpha vao cac list phai do ta chiu trach nhiem.

**Impact on reported results:** khong con so nao bi anh huong hien tai (project chua goi simulation). Nhung no quyet dinh thoi gian chay cua chay loat alpha va do la bien doc khi so sanh so luong alpha moi mo mot phut.

**Sentiment:** 7 — quyet dinh ton tai thoi diem noi vao API.

## 2026-11-01T17:35:34Z | methodology | score: 8 | tag: alpha description template

**Tags:** alpha description template

**Decision:** Phần "Rationale for operators used" được viết theo nghĩa hậu nghiệm: mô tả operator làm gì tại vị trí đó trong cây, KHÔNG nói operator được chọn để đạt hiệu quả. Câu "operators were drawn at random" được code tự thêm vào phần Idea, không giao cho model.

**Alternatives considered:**
- Để model tự viết cả ba phần: bỏ qua — model sẽ bịa ý nghĩa vendor field và bịa lý do chọn operator.
- Dùng schema pydantic riêng cho description: bỏ qua — template đã làm được việc đó, thêm schema là thêm tầng không cần.
- Chỉ dùng text tất định, không dùng LLM: bỏ qua — mất phần diễn giải cơ chế, mà phần đó cần một người đọc.
- Không thêm caveat random: bỏ qua — rationale về operator là hậu nghiệm, đọc như lý do thiết kế sẽ là tuyên bố sai.

**Rationale:** trong dự án này operator được rút ngẫu nhiên từ pool, không phải chọn vì lý do. Vậy "rationale" chỉ có thể là mô tả post-hoc. Ranh giới này phải được giữ bằng code (payload chỉ chứa sự thật catalog; caveat do code thêm), không bằng lời dặn trong prompt — model 0.8b không làm theo lời dặn một cách đáng tin cậy.

**Impact on reported results:** không có con số nào bị ảnh hưởng, nhưng nó quyết định alpha được đọc và chấp nhận thế nào. Nếu reviewer hỏi "rationale này có phải kết quả không", câu trả lời là không, và câu đó nằm ngay trong description.

**Sentiment:** 8 — ranh giới giữa mô tả post-hoc và tuyên bố sai là điều reviewer sẽ soi.

## 2026-11-01T18:22:54Z | methodology | score: 8 | tag: scope structure

**Tags:** scope structure

**Decision:** config/scopes.yaml lưu scope dưới dạng 16 cặp (region, delay) kèm list universes, thay vì 41 bộ ba phẳng. Phân bố draw là 3 tầng, mỗi tầng uniform trên tầng của nó: region -> (region, delay) -> universe.

**Alternatives considered:**
- Giữ 41 scope phẳng, chỉ đổi tên key: bỏ qua — không phản ánh quan hệ thật giữa universe và (region, delay), và không cho draw 3 tầng.
- Cây region -> delay -> universe lồng sâu: bỏ qua — cấp thứ ba không mang thông tin (universe set độc lập delay) nhưng làm file khó đọc.
- Cross product region x delay x universe: bỏ qua — 41 scope là 16 x (1..6), cross product sinh ra scope không tồn tại.

**Rationale:** đo trên cache cho thấy universe set của một region giống nhau ở mọi delay, và phần lớn các universe trong cùng (region, delay) cho field set IDENTICAL — 3 ngoại lệ thật do coverage (ASI/1 TOP500, USA/0 TOPSP500, USA/1 TOPSP500). Nên cặp (region, delay) mới là đơn vị thật, và universe là lựa chọn trong đó. Draw 3 tầng sửa được lệch phân bố của cách cũ: uniform trên 41 scope cho USA 29.3% va EUR 24.4%, con uniform theo region cho 9.1% moi region.

**Impact on reported results:** mau alphas phan bo theo region deu hon nhieu (USA 29.3% -> 9.1%). Neu ket luan nao phu thuoc vao "alpha cua USA" thi phai tinh lai ty le mau nay. Con so bao cao cu (41 scope, eligible counts) khong doi.

**Sentiment:** 8 — thay doi phan bo mau, khong doi tap scope.

## 2026-11-04T15:55:34Z | methodology | score: 8 | tag: simulation settings

**Tags:** simulation settings

**Decision:** Tach settings thanh 3 nhom: 9 setting co dinh cho ca du an (FIXED_SETTINGS), 3 setting tham so (decay, neutralization, truncation), va 4 setting khong gui. Mot alpha = 15 setting + type + regular.

**Alternatives considered:**
- Fix ca 15 setting trong mot khong doi, khong doi giua cac alpha: rejected — ba setting nay doi truc tiep IS stats, fix chung lam cheo mau, va khong tach duoc alpha nao do chat hon alpha nao.
- Gui ca 21 setting ma schema publish: rejected — componentActivation bi platform tu choi voi REGULAR (400), va maxPosition/lookback thua cho alpha REGULAR.
- Bo testPeriod: rejected — schema cho required=false, nhung P1Y la ngan nhat phu mot chu ky thi truong.

**Rationale:** ranh giop la "setting nao mo ta cach do, setting nao mo ta alpha nao". instrumentType/pasteurization/testPeriod/unitHandling/nanHandling/maxTrade/language/visualization/simulationMode deu mo ta cach do -> co dinh cho ca du an, de moi alpha so sanh duoc nhau. region/universe/delay va expression la cua alpha. decay/neutralization/truncation o giua: chung mo ta cach do NHUNG la cac tham so ha nghiem ve mat thong ke, nen de la tham so.

**Impact on reported results:** neu ba tham so nay duoc gan cung cho moi alpha, moi so sanh giua cac alpha la cong bang — khong alpha nao duoc loi vi setting. Do la chuan de dung khi so sanh nhieu alpha. Ha nghiem: chi bang cach doi mot tham so tren mot tap alpha, khong dung de so sanh giua cac alpha.

**Sentiment:** 8 — anh huong truc tiep tinh fair cua moi so sanh, nen phai noi ro trong paper.

## 2026-11-04T15:59:52Z | methodology | score: 7 | tag: simulation settings

**Tags:** simulation settings

**Decision:** maxTrade fix theo region (ASI=ON, CHN=OFF, con lai=OFF) thay vi fix chung cho ca du an.

**Alternatives considered:**
- Fix chung OFF cho tat ca: rejected — user cho biet CHN can OFF trong khi ASI can ON.
- De maxTrade la tham so (cùng decay/neutralization/truncation): rejected — user noi ro no "luon OFF" voi CHN va "luon ON" voi ASI, tuc la rule deterministic theo region, khong phai lua chon tuy bien.

**Rationale:** quy tac deterministic theo region giong nhu region/delay/universe la thuoc tinh cua scope. Platform chap nhan ca hai gia tri o moi region (verify 201), nen day la quy tac cua du an chu khong phai rang buoc platform.

**Impact on reported results:** alpha o ASI va CHN do voi maxTrade khac nhau, nen KHONG so sanh sharpe/fitness giua alpha o cac region khac nhau theo y nghia don vi. So sanh cong bang phai giu maxTrade theo region nhat dinh — quy tac nay dam bao dieu do.

**Sentiment:** 7 — anh huong truc tiep tinh cong bang khi so sanh alpha giua cac region.

## 2026-11-04T16:19:42Z | methodology | score: 9 | tag: simulation settings

**Tags:** simulation settings

**Decision:** Ba setting do (decay, neutralization, truncation) rut moi expression, ghi vao profile["settings"], va truyen nguyen bo do vao payload khi submit. neutralization chi rut trong 11 gia tri CHUNG cua moi region.

**Alternatives considered:**
- Fix ca 3 setting: rejected — user chon bien thien de alpha duoc do duoi nhieu dieu kien khac nhau.
- Rut neutralization tuong doi theo tung region (goi COUNTRY cho ASI/EUR/GLB): rejected — neu chi mot phan nho alpha dung COUNTRY, phan lon dung gia tri chung, thi so sanh giua cac alpha roi vao 11 nhom khac nhau. Chi ruts gia tri chung giu moi alpha so sanh duoc trong bat ky region nao.

**Rationale:** settings quyet dinh nghia cua sharpe/fitness, nen phai nam canh expression. Neu alpha A dung decay=0 va alpha B dung decay=20, thi "A tot hon B" khong co y nghia. Ghi vao profile la cach duy nhat de metrics luon di kem dieu kien do do.

**PHAT HIEN QUAN TRONG ve nghhia cua "balanced":** FloatSampler dung BUCKET_FRACTIONS = (0.0198, 0.0873, 0.2619, 0.5) — day la quintile cua 252 ngay giao dich, KHONG phai 1/5 cua range. Tren range (0.01, 0.15) do rong 5 bucket la 0.0028 / 0.0094 / 0.0244 / 0.0333 / 0.0700, nen xac suat moi gia tri khac nhau rat nhau (do bang mau 72.0/unit o dau vs 2.9/unit o cuoi). Do do share tren 5 phan BANG NHAU cua range la 52.6 / 19.1 / 12.4 / 8.1 / 7.8 % — nghieng manh ve dau thap, khong phai phan bo phang bang. Uniform cho 20/20/20/20/20. "Balanced" trong ten sampler nghia la "moi bucket co 20% xac suat", KHONG phai "moi phan co do rong bang nhau".

**Impact on reported results:** neu ba setting nay tiep tuc bien thien theo tung alpha, thi moi so sanh giua alpha phai ghi kem settings. Ty le mau theo tung gia tri truncation se nghieng ve dau thap (52.6% duoi 0.038) — mau se thieu dong dao o vung truncation cao. Neu can mau phan bo deu o ca 0.01..0.15, phai dung uniform, KHONG dung balanced. Neu can "balanced" theo y nghia 5 phan bang nhau, thi can sua BUCKET_FRACTIONS — nhung sua no se doi hanh vi cua TAT CA noi dung FloatSampler, nen la thay doi khoa hoc va phai bao cao.

**Sentiment:** 9 — phat hien "balanced" khong con nghia phan bo deu la thu reviewer se hoi, va no anh huong truc tiep ty le mau.

## 2026-11-05T16:29:35Z | methodology | score: 7 | tag: reverse readable expression

**Tags:** reverse readable expression

**Decision:** Sinh them mot ban readable nua: cung expression nhung boc reverse o ngoai cung, luu vao profile["reverse_readable_expression"].

**Alternatives considered:**
- Chi them reverse(...) vao expression raw: rejected — user muon ban readable (co comment + ten bien) cua alpha dao, de doc va de submit nhu ban thuong.
- Boc reverse o moi assignment: rejected — se pha vong doi nghia: bien "a" o bang goc va "reverse(a)" o bang dao la hai bien khac nhau, doc se khong hieu gi. Boc o ngoai cung alpha giu nguyen cac sub-call.
- Dung lai chinh explain() tren reverse(expression) ma khong viet method rieng: rejected — explain() ghep nhieu buoc (parse, chon node, hoi model, verify, format); goi lai no se nhan doi ma nhung phai tach code. Method rieng giu doc lap.

**Rationale:** reverse la phep phu dinh "- x" cua platform. Mot alpha co correlation am la mot alpha co tin hieu nguoc dau, va bang cach doi dau ma giu nguyen toan bo phan tinh cua tin hieu, ta lay duoc alpha tot hon ma khong phai sinh lai. Bai viet comment cua ban dao do LLM viet lai cho dung phu dinh, nen no doc dung: implemention cua no bat dau bang "Computes reverse".

**Impact on reported results:** ba setting + expression + ban dao deu nam trong profile, nen khong co thay doi gi so voi truoc. Thoi gian sinh alpha tang: moi alpha goi LLM 3 lan thay vi 2. Khi so sanh hai alpha phai biet alpha nao la ban dao, vi sharpe doi dau.

**Sentiment:** 7 — anh huong thoi gian sinh alpha va cach bao cao so sanh, nen phai noi ro trong paper.

## 2026-11-05T16:45:31Z | methodology | score: 8 | tag: simulation settings

**Decision:** Payload builder nam trong `main.py`, khong tach ra module rieng, va duoi dang `simulation_payload(expression, scope, decay, neutralization, truncation)` tra dict co "type"/"settings"/"regular" theo dung thu tu key cua template.

**Alternatives considered:**
- Module rieng `Functions/simulation.py`: rejected — user da xoa co y module do va noi "chi sua trong main.py"; tach file ra se lap lai dung thu tuc bi loai bo.
- Dung `**FIXED_SETTINGS` de gop setting co dinh: rejected — `**` dat key fixed LEN TRUOC, khong khop thu tu template (instrumentType phai dung dau). Dict literal ghi truc tiep moi setting la de thu tu kiem soat duoc.
- Trong `profile` luon: rejected — profile mo ta alpha, settings la thu do luong khac alpha.

**Rationale:** `main.py` la entry point cua pipeline (Rule 12: pipeline changes go in main()). Payload builder chi phuc vu main va khong duoc dung o cho nao khac. Thu tu key quan trong vi payload nao cung in ra terminal de nhin, va template cua user co thu tu co dinh.

**Impact on reported results:** `decay`, `neutralization`, `truncation` lay tu `profile["settings"]` (random khi build), nen moi alpha co mot bo setting rieng — dung nhu dac ta, nhung alpha so sanh nhau phai dung chung setting. `maxTrade` theo rule region: ASI ON, CHN OFF, con lai OFF.

**Sentiment:** 8 — quyet dinh noi dung payload len platform, anh huong truc tiep ket qua alpha.

## 2026-11-05T16:45:31Z.1 | methodology | score: 8 | tag: reverse description

**Decision:** Alpha dao co `reverse_description` rieng, va shape cua PATCH la `{"regular": {"description": <text>}}`.

**Alternatives considered:**
- Dung chung `description` cua alpha goc: rejected — alpha dao la MOT alpha khac, text phai mo ta `reverse(<expr>)`, dung chung se mo ta sai alpha duoc submit.
- Key `regular_desc`: rejected — platform tra 400 `{"regularDesc":["Unexpected property."]}`. `ace_lib.set_alpha_properties` trong folder reference bien doi `regular_desc` thanh `regular.description` TRUOC khi gui, nen doc reference ma khong bien doi la copy sai shape cua API that.
- `description` co chua `reverse`: rejected — khi `_trim` cat, cau o cuoi bi mat truoc (da gap loi nay).

**Rationale:** Description la field rieng cua alpha, `PATCH /alphas/{id}`. Platform tra ve `regularDesc` trong error nen `regular_desc` khong phai key cua API — key that la nested trong `regular`. Verify duoc bang alpha that: POST 201 -> alpha `9qxlxq8e` COMPLETE -> PATCH 200 -> GET alpha echo lai description DUNG Y HET.

**Impact on reported results:** Khong doi con so. Nhung khi so sanh alpha voi alpha, phai biet alpha nao la ban dao, vi sharpe doi dau. Bai deterministic fallback cua ban dao dat cau "negated" o DAU text, vi `_trim` giu phan dau va cat phan cuoi.

**Sentiment:** 8 — shape sai thi alpha khong duoc submit, nen verify tren platform that chu khong chi doc reference.

## 2026-11-05T16:59:10Z | methodology | score: 7 | tag: refactor

**Tags:** refactor

**Decision:** Payload builder la `static method` cua `ExpressionBuilder`, nhan `profile` thay vi `(expression, scope, **settings)`.

**Alternatives considered:**
- Giu `simulation_payload` la function cap module trong main.py: rejected — user hoi "can nhac dua vao thanh method cua class", va payload doc scope + settings tu profile nen hinh dang cu no se cho phep truyen settings khac alpha (sai).
- Method khong static, dung `self.scope`: rejected — payload duoc dung cho ca alpha goc va ban reverse, hai alpha cung mot bo setting, nen doc tu profile dung hon; `self.scope` la scope cua builder, con ban reverse cung dung scope do nen giong nhau, nhung `self` lam tham so phai truyen rat ro.
- `expression` bat buoc trong tham so: rejected — payload mac dinh lay `profile["expression"]`, `expression` chi de thay bang ban readable/ban reverse.

**Rationale:** Profile la nguon su that duy nhat cua scope va settings cua mot alpha. Payload doc tu profile thi settings khong the lech voi alpha, va `expression` la thu tu chon de doi duy nhat bien do doc. Doi chu ky public API nen phai so payload cu bang dict va thu tu key — bang khong thi thay doi rat de bo so.

**Impact on reported results:** Khong doi gi: payload y het truoc, thu tu key giu nguyen, platform van nhan (verify 201). Doi chu ky nen call site trong main.py va tai lieu phai cap nhat cung luc.

**Sentiment:** 7 — bao dam payload khong lech voi alpha, va co bang so sanh truoc khi doi chu ky.

## 2026-11-05T17:17:15Z | methodology | score: 8 | tag: docs

**Tags:** docs

**Decision:** Mọi con so trong Docs phai do lai tu cache/code hien tai, khong copy tu ban cũ. Cach do: doc truc tiep cot `coverage`/`dateCoverage`/`dataset_valueScore` trong 123 file .npz cua cache (41 scope x 3 type).

**Alternatives considered:**
- Sua duong dan va gia tri dua tren memory: rejected — da sai 3 lan (MIN_COVERAGE 0.7 vs 0.8, MAX/MIN_VALUE_SCORE 3/2 vs 4/1, VARIADIC_PROBABILITY 0.35 vs 0.3).
- Bo so lieu do duoc va ghi "xem code": rejected — tai lieu loi de doc ma con so cu the la thu reviewer doi chieu ngay.
- Fetch lai catalog o nguong moi de co archive sach: rejected — ton 41 request platform va thay doi cache tren dia; cache luu `coverage` va `dateCoverage` nen duoc phuc hoi o nguong moi ma khong can fetch lai.

**Rationale:** Archive duoc loc luc fetch nen so dong trong cache la so DA LOC o nguong luc fetch, khong phai so con lai o nguong hien tai. Doc lai cot `coverage`/`dateCoverage` cho phep tinh so con lai o nguong moi ma khong can goi platform. Bai nay cung lo heo: gap ra `MIN_VALUE_SCORE = 1` khong cat gi vi score thap nhat trong catalog la 1.0 — mot tham so nham co ve gay anh huong nhung khong.

**Impact on reported results:** Tai lieu dung lai so lieu nen khong con dung so dem ngay 2026-10-23. `MIN_COVERAGE = 0.8` lam VECTOR mat 35 % dong (139925 -> 90299) nhieu hon MATRIX (460153 -> 400772, mat 13 %) — nghi do dateCoverage cua vector thap hon vi vector gan voi mot boi so ma.

**Sentiment:** 8 — so lieu trong tai lieu la thu reviewer doi chieu, sai thi ho khong tin tai lieu.

---

## 2026-11-05T17:27:13Z | methodology | score: 8 | tag: platform busy

**Tags:** platform busy

**Decision:** Dung single simulation (`POST /simulations` voi mot `dict`, `"type": "REGULAR"`). KHONG dung multi-simulation (`POST /simulations` voi mot `list`).

**Alternatives considered:**
- Multi-simulation: rejected — trong multi, mot child loi (`alpha == 0`) lam CA batch bi coi la that bai (`Docs/ACE_API__Gold_/ace_lib.py` doc `multisimulation_progress`). Voi batch nho, mat ca batch vi mot alpha loi la doi doi xau. Multi chi duoc loi khi so alpha lon.
- SUPER / `selection` + `combo`: rejected — thuoc loai alpha khac, khong phai alpha expression thuong ma du an sinh ra. Project cung khong sinh `COMBO`/`SELECTION` operator.
- Giu ca hai va chon theo so luong: rejected — ton mot nhanh code va mot tap quy tac mau cho moi duong; du an can mot duong duy nhat de tai lieu va verify khong phai tach hai.

**Rationale:** Endpoint giong nhau (`POST /simulations`) nhung hinh dang body khac nhau: single tra progress co field `alpha`, multi tra field `children`. Nham hai loai la mat alpha id. Single co mot duong duy nhat de doc va verify. Phan con lai cua Docs/platform/api/ace-simulation.md van mo ta ca hai, vi do la ban do day du cua endpoint, nhung khi noi phan simulation chi dung duong single.

**Impact on reported results:** Khong doi con so hien tai. Anh huong o kien truc: lop simulation se co mot duong duy nhat, va phai tu xu ly 429 `CONCURRENT_SIMULATION_LIMIT_EXCEEDED` — reference khong cover case nay.

**Sentiment:** 8 — quyet dinh kien truc lop simulation truoc khi viet, giu mot duong de tai lieu va verify kiem tra duoc.

## 2026-11-07T02:05:00Z | methodology | score: 8 | tag: multi vs single simulation

**Decision:** Documented BRAIN simulation API workflow and `alpha_id` lifecycle management based on `Docs/ACE_API__Gold_/ace_lib.py` and `how_to_use.py`.

**Key findings:**

### Single-Simulation Flow
1. `POST /simulations` with single `dict` payload → returns HTTP 202 + `Location` header
2. Poll `GET {Location}` until `Retry-After == 0`
3. Extract `alpha_id` from response JSON field `"alpha"` (not `"id"`)
4. Fetch full result via `GET /alphas/{alpha_id}` → returns `{"is": {...}, "train": {...}, "test": {...}, "settings": {...}}`

### Multi-Simulation Flow
1. `POST /simulations` with `list[dict]` payload (2–10 alphas, same `region` and `delay`)
2. Poll `GET {Location}` until `Retry-After == 0`
3. Extract `children` list (simulation IDs, not alpha IDs)
4. For each child: `GET /simulations/{child_id}` → extract `"alpha"` field → `alpha_id`
5. Fetch each alpha result via `GET /alphas/{alpha_id}`

**Multi-simulation constraints:**
- All alphas in batch must share identical `region` and `delay`
- Not supported for `type="SUPER"` alphas
- Platform batch limit: 2–10 alphas per multi-simulation

### Managing `alpha_id`
- **Yearly stats:** `GET /alphas/{alpha_id}/recordsets/yearly-stats`
- **PnL:** `GET /alphas/{alpha_id}/recordsets/pnl`
- **Self correlation:** `GET /alphas/{alpha_id}/correlations/self`
- **Production correlation:** `GET /alphas/{alpha_id}/correlations/prod`
- **Submission checks:** `GET /alphas/{alpha_id}/check`
- **Update properties:** `PATCH /alphas/{alpha_id}` with `{"regular": {"description": desc}, "name": name, "color": color, "tags": [...]}`

**Observed error patterns:**
- `componentActivation` field causes HTTP 400 for `REGULAR` alphas (omit it)
- PATCH body uses `{"regular": {"description": ...}}` nested structure, not flat `regular_desc`

**Alternatives considered:**
- Polling at fixed intervals → rejected: `Retry-After` header provides dynamic backoff, reduces API load
- Storing only simulation ID → rejected: `alpha_id` is the permanent identifier; simulation ID is transient
- Batching all alphas in one multi-simulation → rejected: platform constraint (max 10), and failure of one child blocks the entire batch

**Rationale:** Reference implementation (`ace_lib.py`) demonstrates production-tested polling + retry logic with rate-limit awareness. Multi-simulation offers 3× throughput for large-scale generation but requires scope homogeneity (same region/delay). Single-simulation remains fallback for heterogeneous scopes or `SUPER` alphas.

**Impact on reported results:** Understanding this workflow is prerequisite for automated submission pipeline. Enables tracking alpha lifecycle from generation → simulation → post-hoc property updates (description, tags, color) without re-simulating.

**Sentiment:** 8 — critical for next phase (automated submission); reviewer would ask "how do you track alphas post-simulation?" and this documents the contract.

---

## 2026-11-07T02:17:00Z | methodology | score: 8 | tag: simulation status polling

**Decision:** Documented platform polling mechanism to track simulation progress in real-time via `Retry-After` header.

**Key findings:**

### Polling Protocol
1. Sau `POST /simulations`, lấy URL từ header `Location`
2. **Loop polling:** `GET {Location}` lặp lại đến khi điều kiện dừng
3. **Điều kiện dừng:** `Retry-After == 0` (simulation đã hoàn tất hoặc lỗi)
4. **Điều kiện tiếp tục:** `Retry-After > 0` → `sleep(Retry-After)` rồi poll lại

### Xác định trạng thái simulation
- **Đang chạy:** Header `Retry-After` > 0 (đơn vị: giây)
- **Hoàn tất:** `Retry-After == 0` AND `response.json()["status"] != "ERROR"`
- **Lỗi:** `Retry-After == 0` AND `response.json()["status"] == "ERROR"`
- **Thành công:** `response.json()["alpha"]` tồn tại (single) hoặc `response.json()["children"]` tồn tại (multi)

### Flow kiểm tra chi tiết

**Single-simulation:**
```python
while True:
    response = s.get(progress_url)
    if response.headers.get("Retry-After", 0) == 0:
        if response.json().get("status") == "ERROR":
            # simulation lỗi
            return {"completed": False}
        # simulation xong
        alpha_id = response.json()["alpha"]
        return {"completed": True, "alpha_id": alpha_id}
    # vẫn đang chạy
    time.sleep(float(response.headers["Retry-After"]))
```

**Multi-simulation:**
```python
while True:
    response = s.get(progress_url)
    if response.headers.get("Retry-After", 0) == 0:
        if response.json().get("status") == "ERROR":
            return {"completed": False}
        # lấy danh sách children (simulation IDs)
        children = response.json()["children"]
        # query từng child để lấy alpha_id
        for child_id in children:
            child_response = s.get(f"/simulations/{child_id}")
            alpha_id = child_response.json()["alpha"]
        return {"completed": True, "children": children}
    time.sleep(float(response.headers["Retry-After"]))
```

**Alternatives considered:**
- Poll với interval cố định (ví dụ 5s) → rejected: `Retry-After` cung cấp thời gian tối ưu do platform tính toán, tránh poll quá sớm (lãng phí request) hoặc quá muộn (chậm nhận kết quả)
- Chỉ poll 1 lần rồi bỏ qua nếu chưa xong → rejected: simulation mất từ vài giây đến vài phút, bắt buộc phải poll đến khi xong
- Lưu progress_url và poll sau (async) → hợp lý cho batch lớn, nhưng reference code dùng blocking loop vì đơn giản và đủ với throughput 3–8 concurrent simulations

**Rationale:** `Retry-After` header là cơ chế chuẩn của HTTP 202 (Accepted) cho long-running tasks. Platform tính backoff dựa trên queue depth và compute load, client không cần đoán. Blocking loop phù hợp với ThreadPool concurrency (3–8 workers), mỗi thread block trên một simulation riêng.

**Impact on reported results:** Không ảnh hưởng kết quả alpha. Nhưng hiểu polling protocol là điều kiện tiên quyết để build pipeline tự động submit hàng loạt alpha mà không bị timeout hoặc rate-limit.

**Sentiment:** 8 — reviewer hỏi "làm sao biết alpha đã simulate xong?" thì đây là câu trả lời từ reference code production.

## 2026-11-07T04:49:21Z | methodology | score: 8 | tag: session lifecycle, auto submit

**Decision:** Phần submit của pipeline dùng một lớp `SessionGuard` làm cổng duy nhất cho mọi request tới platform. Khi gặp HTTP 401, guard re-login **đúng một lần** qua `login.get_session()` (kèm persona), thử lại request đó; nếu vẫn 401 hoặc persona không verify được thì đánh dấu `dead` và dừng toàn bộ chương trình.

**Alternatives considered:**
- Gọi `login.get_session()` trước mỗi POST trong vòng lặp submit — rejected: `get_session()` chỉ login thật khi `expiry <= RELOGIN_THRESHOLD_SECONDS` (1000s), nên nó vô hại về quota; nhưng nếu để nó tự quyết định thì sẽ có lúc chạy login và persona giữa chừng, khiến chương trình bị chặn chờ verify trong browser. Đưa việc này vào guard với cờ "chỉ 1 lần" làm ranh giới rõ ràng.
- Bọc `requests.Session` bằng một adapter/middleware tự động — rejected: cần thêm tầng trừu tượng, và trường hợp URL progress nằm ngoài `base_url` không dùng được. Một class nhỏ với `request()` + `refresh()` là đủ.
- Không re-login, chỉ dừng run khi gặp 401 — rejected: một run dài có thể mất hàng chục alpha chỉ vì session hết hạn giữa chừng, trong khi session mới sống tiếp ~4 giờ.
- Re-login không giới hạn số lần — rejected: platform chỉ cho 25 lần đăng nhập/ngày; một vòng lặp 401 sẽ đốt hết quota trong vài giây.

**Rationale:** Bốn ràng buộc người dùng xác nhận quyết định kiến trúc: (1) một lần login sống ~4 giờ — nên session phải dùng chung cho cả run, không tạo session per-slot; (2) `RELOGIN_THRESHOLD_SECONDS = 1000` đã có sẵn trong `Functions/login.py` — là hợp đồng, không sửa; (3) session sống thì chạy được nhiều simulation — nên giới hạn thật là concurrency 7 (đã đo) chứ không phải số lần login; (4) login luôn kèm persona, không verify được thì dừng chương trình — nên `SessionGuard` không bao giờ thử login thêm lần thứ hai. Cờ `relogin_used` + `threading.Lock` giải quyết đồng thời hai mối đe doạ: spam quota (1 lần/run) và race khi 3 slot cùng gặp 401 (chỉ 1 thread thực hiện login).

**Impact on reported results:** Không ảnh hưởng số liệu alpha nào — re-login chỉ khôi phục khả năng gọi API. Nhưng nó ảnh hưởng *độ bao phủ* của một run: nếu không có cơ chế này, run dài hơn 4 giờ sẽ mất các alpha đang chờ poll. Vì vậy khi báo cáo số alpha hoàn thành phải ghi kèm đã có re-login hay không, và bao nhiêu lần.

**Sentiment:** 8 — quyết định kiến trúc lớn nhất của hệ thống submit, và là ranh giới giữa "run bị chặn giữa chừng" với "run chạy suốt phiên".

## 2026-11-07T04:49:21Z.1 | methodology | score: 8 | tag: result persistence

**Decision:** Kết quả mỗi alpha lưu ở hai nơi: `results/alpha_metrics.csv` (một dòng per alpha, header cố định, append) và `results/alphas/{alpha_id}.json` (full alpha JSON của platform). Metrics lấy từ block `is`.

**Alternatives considered:**
- Chỉ lưu CSV — rejected: CSV là bảng đọc nhanh nhưng thiếu context (settings, checks, train/test) cần cho phân tích sâu; lại phải gọi lại API mỗi lần muốn xem chi tiết.
- Chỉ lưu JSON per alpha — rejected: muốn xếp hạng 1000 alpha theo sharpe thì phải glob + parse 1000 file; CSV làm việc đó bằng `pd.read_csv`.
- Lưu vào SQLite — rejected: thêm dependency và một tầng quản lý schema, trong khi nhu cầu hiện tại là đọc lại bằng pandas. `jsonl` append đã đủ để không mất `alpha_id` khi run bị giết.
- Lấy metrics từ block `train` — rejected: đã verify hai block khác nhau (`train.sharpe = -1.54` vs `is.sharpe = -1.6`). Lấy `is` để mọi cột trong CSV cùng một kỳ đo.
- Ghi CSV theo kiểu "ghi đè toàn bộ file mỗi lần" — rejected: mất dữ liệu của các alpha đã đo nếu run bị giết giữa chừng; append là hành vi đúng.

**Rationale:** `GET /alphas/{alpha_id}` trả về toàn bộ alpha: `is`, `train`, `test`, `settings`, `regular`, `status`, `grade`, `checks`... Lưu nguyên response JSON cho từng alpha nghĩa là sau này phân tích sâu không phải gọi lại platform — điều quan trọng vì mỗi lần gọi lại đều tốn request trong budget rate limit. CSV tổng phục vụ nhu cầu khác: so sánh, xếp hạng, lọc theo ngưỡng sharpe. Cột `source` (`original` / `reverse`) là bắt buộc vì bản reverse là một alpha khác chứ không phải bản sửa của bản gốc — trộn hai loại mà không đánh dấu sẽ làm sai thống kê.

**Impact on reported results:** Không ảnh hưởng giá trị metric, nhưng nó là nguồn dữ liệu cho mọi phân tích sau này. Cần quyết định duy nhất: thứ tự cột trong CSV là hợp đồng giữa các lần chạy, nên khai báo một lần ở module level chứ không suy ra từ dict.

**Sentiment:** 8 — quyết định lưu trữ quyết định luôn cả câu hỏi "sau này phân tích lại thì lấy dữ liệu ở đâu".

## 2026-11-07T05:00:40Z | methodology | score: 9 | tag: in-flight simulation recovery

**Decision:** Sau khi re-login thành công, dispatcher phải **quét lại** mọi simulation đã POST nhưng chưa xong (theo progress URL đã lưu), phân loại thành ba nhánh: đã xong → lấy metrics + check submission + lưu; còn chạy → đưa vào hàng đợi poll riêng; lỗi → ghi log, **không** simulate lại.

**Alternatives considered:**
- Chỉ poll lại URL của slot đang 401 — rejected: cheo một ca cụ thể, bỏ qua các simulation của slot khác đã POST nhưng chưa xong.
- Poll lại **tất cả** simulation đã POST sau khi re-login, chờ tới khi tất cả xong — rejected: chặn cả run. Simulation mới đã có thể chạy song song; đứng chờ là lãng phí throughput.
- Không làm gì, để các alpha đó tự nằm trong account — rejected: alpha vẫn được tạo, nhưng ta mất metrics, description, và không biết alpha nào đáng reverse. Đó là mất dữ liệu âm thầm, tệ hơn cả lỗi tường minh.
- Quét bằng endpoint liệt kê alpha của account (`/users/self/alphas`) thay vì progress URL — rejected: endpoint này không phân biệt được alpha nào thuộc run hiện tại với alpha nào từ run trước. Progress URL là định danh duy nhất ta tự giữ được.

**Rationale:** Điểm mấu chốt: **session chết không làm simulation trên server dừng** — platform không gắn session vào simulation. Nên "session chết" và "alpha mất" là hai việc khác nhau. `alpha_id` chỉ xuất hiện trong body của progress URL khi simulation **kết thúc**; lúc đang chạy body chỉ có `Retry-After > 0` và chưa có field `alpha`. Vì vậy sau re-login có hai việc phải làm song song: (1) lấy kết quả của các simulation đã xong, (2) poll tiếp các simulation còn chạy.

**Vì sao có hàng đợi `poll_queue` riêng, không dùng chung hàng đợi payload:** hai loại việc khác nhau về bản chất — payload trong hàng đợi thường là payload **chưa POST** (cần `POST /simulations`), còn progress URL là simulation **đã POST** (chỉ cần poll). Trộn chung sẽ phải thêm cờ phân biệt ở mọi nơi dùng và dễ sinh nhánh "poll nhầm payload". Thứ tự ưu tiên: reverse → normal → poll. `poll_queue` để cuối vì payload chưa POST càng sớm càng tốt, còn simulation đã POST sẽ tự xong ở phía server.

**Impact on reported results:** Ảnh hưởng **độ bao phủ** của một run, không ảnh hưởng giá trị metric nào. Một run dài (> 4 giờ) sẽ mất alpha nếu không có cơ chế này. Vì vậy khi báo cáo số alpha hoàn thành phải ghi kèm: đã có re-login chưa, số lần re-login, số alpha phục hồi được, và số simulation còn nằm trong `poll_queue` khi run kết thúc (những cái đó đã tồn tại trong account nhưng chưa lấy được metrics).

**Sentiment:** 9 — chi tiết vận hành này quyết định độ bao phủ của toàn hệ thống, và là điểm reviewer sẽ hỏi "run dài thì mất alpha à?".

## 2026-11-07T05:00:40Z.1 | methodology | score: 8 | tag: concurrency bug in session guard

**Decision:** `SessionGuard.refresh()` phải dùng `threading.Event` để các slot khác **chờ** session mới thay vì kết luận run chết, và phải so sánh `refresh_count` (đếm số lần refresh **thành công**) chứ không chỉ cờ boolean `relogin_used`.

**Alternatives considered:**
- Cờ boolean `relogin_used` + trả `False` ngay khi đã dùng — rejected: đây là **lỗi thật** trong bản plan đầu. Ba slot cùng gặp 401 trong cùng khoảnh khắc ⇒ slot 2 và 3 thấy `relogin_used == True` ⇒ `dead = True` ⇒ **dừng cả run**, dù re-login sẽ thành công. Yêu cầu của người dùng ("relogin thành công thì tiếp tục") bị vi phạm đúng ở ca mà nó quan trọng nhất.
- `threading.Condition` với `notify_all()` — rejected: `notify_all()` có thể được gọi **trước** khi slot thứ hai kịp vào `wait()`, thì slot thứ hai chờ mãi. `Event` có trạng thái "đã set" bền vững nên không có cửa sổ miss.
- Đếm số lần refresh bằng cờ boolean `refreshed` — rejected: khi slot gặp 401 lần thứ hai (sau khi slot khác đã refresh thành công), `refreshed == True` ⇒ trả True ⇒ thử lại request với session **cũ đã chết** ⇒ 401 ⇒ vòng lặp vô hạn. `refresh_count` chỉ tăng khi có session **thực sự mới**, nên "không tăng" ⇒ lần 401 thứ hai ⇒ dừng.
- Giữ `self._lock` trong lúc gọi `login.get_session()` — rejected: `get_session()` có thể block tới `PERSONA_TIMEOUT_SECONDS` (600s) chờ persona. Giữ lock sẽ chặn cả hai slot còn lại vào `refresh()`. Phải gọi login **ngoài** lock.

**Rationale:** Bốn ràng buộc tương tác với nhau theo cách mà chỉ một cách hiện thực là đúng: (1) chỉ 1 lần re-login/run; (2) 3 slot có thể cùng gặp 401; (3) re-login có thể block 600s; (4) sau re-login phải tiếp tục chạy. Yêu cầu (2) + (4) loại trừ cách "trả False ngay"; yêu cầu (3) loại trừ cách "giữ lock"; yêu cầu (1) + khả năng slot gặp 401 lần thứ hai buộc phải đếm số lần refresh thành công thay vì dùng cờ.

**Impact on reported results:** Quyết định này quyết định liệu một run dài có sống sót qua lần session chết đầu tiên hay không. Nếu làm sai (bản plan đầu), mọi run có session chết đều chết hoàn toàn — tức là mất toàn bộ alpha của run, không chỉ mất vài alpha. Đây là lỗi có tác động lớn nhất trong toàn bộ phần session.

**Sentiment:** 8 — lỗi logic tinh vi, chỉ lộ ra khi 3 thread thực sự chạy đồng thời, không thể phát hiện bằng test tuần tự.

## 2026-11-07T05:34:04Z | methodology | score: 8

**Decision:** Phân nhánh kết quả sau khi có `alpha_id` thành ba nhánh theo ngưỡng sharpe, với ba file CSV riêng: `success_submit.csv` (đã submit thành công), `potential_submit.csv` (đủ điều kiện nhưng chưa submit được), `failed_submit.csv` (không đủ điều kiện, hoặc bị 403).

**Alternatives considered:**
- Một CSV chung với cột trạng thái — loại bỏ vì người dùng cần "đọc file này để biết hôm nay còn submit được bao nhiêu alpha" mà không phải lọc.
- Ghi mọi alpha vào `potential_submit.csv`, rồi xóa dần khi submit được — loại bỏ vì file đó phải là bản ghi bất biến của những alpha *đã* trở thành potential; việc submit lại là quyết định của người dùng.
- Cột `outcome` thay cho ba file — loại bỏ vì yêu cầu là ba file tên cụ thể.

**Rationale:** Điều kiện submit là *cần và đủ*: `sharpe > 1.25` **VÀ** check không có FAIL **VÀ** còn quota. Ngưỡng sharpe là điều kiện cần của ý định người dùng; check và quota là điều kiện đủ do platform áp đặt. Ba nhánh tương ứng ba trạng thái vận hành khác nhau: đã vào production / đáng đưa vào hàng đợi ngày mai / không dùng.

**Impact on reported results:** Không có con số nào bị đổi, nhưng nhánh quyết định quyết định **alpha nào thực sự được submit lên platform**. Một alpha sharpe cao nhưng check fail sẽ không bao giờ vào `success_submit.csv`, dù chất lượng tốt. Đây là hệ quả có chủ đích: platform từ chối thì hệ thống không nên giả vờ đã submit.

**Sentiment:** 8 — cấu trúc ba nhánh này là nơi ý định nghiên cứu gặp ràng buộc vận hành của platform; sai một chỗ là submit nhầm alpha hoặc vượt quota 4/ngày.

## 2026-11-07T05:34:04Z | methodology | score: 8

**Decision:** Quota submit = 4 alpha/ngày, cửa sổ **cố định 24h neo tại 15:00 UTC+7**, đếm bằng file `results/submit_quota.log` (append, mỗi dòng một timestamp UTC+7), trừ dưới `threading.Lock`, ghi file **trước** khi `POST /submit`.

**Alternatives considered:**
- Cửa sổ trượt 20h theo mô tả ban đầu (15:00 hôm nay → 11:00 mai) — loại bỏ vì cho 4 slot trong 20h bất kỳ = 4.8 slot/ngày, vượt hạn mức thật của platform. Người dùng đã xác nhận chọn cửa sổ 24h.
- Cửa sổ neo theo 3 AM US/Eastern (= 15:00 UTC+7 mùa đông) — trùng với lựa chọn trên về mặt số giờ; giữ 15:00 UTC+7 cố định quanh năm vì người dùng định nghĩa theo giờ Việt Nam.
- Bộ đếm trong RAM — loại bỏ vì quota là hạn mức theo ngày, không theo process: chạy script 3 lần/ngày với RAM counter sẽ tổng 12 submit.
- Ghi log sau khi POST thành công — loại bỏ vì process bị kill giữa chừng sẽ mất lần ghi ⇒ tính thiếu ⇒ vượt hạn mức.

**Rationale:** Tài liệu `brainapi-go-sdk` ghi rõ BRAIN reset ngày lúc 3 AM US/Eastern = 15:00 UTC+7, nên mốc neo 15:00 UTC+7 trùng với ranh giới ngày của chính platform — đây là cửa sổ đúng chứ không phải lựa chọn tùy ý. Ghi file trước hành động là chấp nhận "tiêu quota quá" (thận trọng, lãng phí 1 slot) hơn là "vượt hạn mức" (vi phạm platform). Có thêm xác nhận từ người dùng: hết quota thì **không dừng run**, vẫn simulate + đo, alpha đủ điều kiện ghi vào `potential_submit.csv`.

**Impact on reported results:** Trong một ngày, tối đa 4 alpha được submit lên platform. Các alpha chất lượng cao bị hạn chế bởi quota sẽ nằm trong `potential_submit.csv` chứ không phải `success_submit.csv` — đây là giới hạn thật của pipeline, không phải lỗi.

**Sentiment:** 8 — quota là ràng buộc không thể đoán; mốc neo sai một giờ là submit vượt hạn mức, và đó là vi phạm tài khoản.

## 2026-11-07T05:48:27Z | methodology | score: 8

**Decision:** Thứ tự hai bước kiểm tra là **check trước, quota sau**. Và tách `submitable.csv` (đã pass check, chỉ thiếu quota) khỏi `potential_submit.csv` (chưa chắc).

**Alternatives considered:**
- Quota trước, check sau — loại bỏ vì khi hết quota ta dừng sớm và không biết alpha pass check hay không; hai file `submitable`/`potential` không phân biệt được.
- Gộp `submitable` vào `potential` — loại bỏ vì hai nhóm cần hành động khác nhau ngày mai: một nhóm submit thẳng, nhóm kia phải xem lại.
- Ghi `submitable` khi hết quota mà không cần check pass — loại bỏ vì "đủ điều kiện" phải là kết luận của platform, không phải suy đoán của ta.

**Rationale:** File kết quả phải trả lời được câu hỏi "ngày mai submit được bao nhiêu alpha?" mà không cần suy nghĩ thêm. `submitable.csv` trả lời "submit thẳng N alpha này"; `potential_submit.csv` trả lời "N alpha này cần xem lại trước". Thứ tự check-trước-quota là điều kiện để phân biệt hai nhóm đó.

**Impact on reported results:** Thứ tự này tốn thêm một lệnh `GET /alphas/{id}/check` cho mọi alpha có sharpe > 1.25 kể cả khi đã hết quota — nhưng không có cách nào khác để biết alpha có submit được hay không. Ngân sách request tăng, độ chính xác của phân loại tăng.

**Sentiment:** 8 — quyết định này quyết định trực tiếp danh sách alpha nào được submit ngày mai; sai thứ tự là mất alpha tốt hoặc submit alpha hỏng.

## 2026-11-07T05:48:27Z | methodology | score: 9

**Decision:** HTTP 403 (`POST /alphas/{id}/submit` bị từ chối) xếp vào `potential_submit.csv`, **không** vào `failed_submit.csv`.

**Alternatives considered:**
- 403 vào `failed_submit.csv` — loại bỏ vì 403 nghĩa là "chưa được submit thành công", không phải "alpha hỏng", và nguyên nhân trong body có thể tạm thời.
- Tách thêm một file `rejected.csv` — loại bỏ vì thêm file không thêm thông tin (đã có `outcome` + `failed_checks`), và file thứ 5 làm loãng quyết định ngày mai.
- Coi 403 là fail vĩnh viễn, bỏ qua alpha — loại bỏ vì mất alpha có thể submit được (correlation đang tính, quota phía platform đã hết).

**Rationale:** Body 403 của BRAIN mang `is.checks[]` với `name`/`result`/`value`/`limit`, và các nguyên nhân rất khác nhau về bản chất: `REGULAR_SUBMISSION` với `value ≥ limit` là **hết quota hôm nay** (tạm thời), còn `SELF_CORRELATION`/`PROD_CORRELATION`/`IS_LADDER_SHARPE` là alpha thật sự bị chặn. Gộp cả hai vào một file "failed" là mất phân biệt giữa "alpha hỏng" và "alpha bị chặn tạm thời". Xếp 403 vào `potential` giữ cả hai loại trong nhóm "cần xem lại", đúng vì cả hai đều có thể trở thành submit được.

**Impact on reported results:** `failed_submit.csv` giờ chỉ chứa alpha không đạt ngưỡng sharpe — tức đây là file của alpha **vô dụng**, sạch, có thể dùng để phân tích chất lượng mà không bị nhiễu bởi alpha bị chặn tạm thời.

**Sentiment:** 9 — đây là điểm phân loại dữ liệu dễ sai nhất trong cả hệ thống, và sai thì hậu quả là mất alpha tốt hoặc lãng phí quota ngày mai.

## 2026-11-07T05:54:33Z | methodology | score: 9

**Decision:** HTTP 403 và 429 từ `POST /alphas/{id}/submit` xếp vào `submitable.csv`, **không** vào `potential_submit.csv`. `potential_submit.csv` giờ chỉ nhận `check_failed` (check FAIL lúc pre-check).

**Alternatives considered:**
- Giữ 403/429 ở `potential_submit.csv` — bị loại bỏ vì nhóm đó mang nghĩa "bản chất alpha sai", cần hành động sửa alpha (đổi expression / đổi data). Alpha bị 403/429 đã pass `/check` nên bản chất nó tốt; hành động đúng là submit lại, không phải sửa.
- Xếp 403/429 vào `failed_submit.csv` — bị loại bỏ vì sẽ loại vĩnh viễn alpha tốt bị chặn tạm thời.
- Tách file thứ 5 `system_error.csv` — bị loại bỏ vì `outcome` + `failed_checks` đã đủ thông tin, thêm file làm loãng quyết định ngày mai.

**Rationale:** Ranh giới phân loại nay là **ai làm hỏng kết quả**: hệ thống hay bản chất alpha. 403 = platform từ chối vì hạn mức phía platform (`REGULAR_SUBMISSION` với `value ≥ limit`) hoặc correlation đang tính (`SELF_CORRELATION`/`PROD_CORRELATION`); 429 = `{"detail":"THROTTLED"}` khi hệ thống submit của BRAIN nghẽn. Cả hai đều tự khỏi theo thời gian và không phản ánh chất lượng alpha. Ngược lại, check FAIL là phán quyết của platform về chất lượng alpha — đó mới là bản chất sai.

**Impact on reported results:** `submitable.csv` giờ là danh sách "ngày mai submit thẳng" bao gồm cả alpha bị 403/429 (có `outcome=submit_rejected`/`submit_throttled` để phân biệt). `potential_submit.csv` thuần hóa thành danh sách alpha cần sửa. Nếu reviewer đổi quyết định này, ranh giới file đổi hoàn toàn.

**Sentiment:** 9 — đảo lại phân loại đã chốt trước đó; sai thì mất alpha tốt hoặc submit alpha hỏng.


## 2026-11-07T06:14:58Z | methodology | score: 9

**Decision:** Thêm file kết quả thứ năm `results/passcheck_unsubmitable.csv`, nhận alpha **đã pass `/check`** nhưng bị `POST /submit` từ chối bởi **chính sách platform đã thay đổi** (403 với check khác `REGULAR_SUBMISSION`). 403 `REGULAR_SUBMISSION` (hết quota) vẫn vào `submitable.csv`; 429 vào `submitable.csv`.

**Alternatives considered:**
- Gộp mọi 403 vào `submitable.csv` — bị loại bỏ vì lẫn alpha chỉ vướng quota (tạm thời) với alpha vướng policy (có thể vĩnh viễn), và ta mất khả năng biết alpha nào còn cơ hội ngày mai.
- Gộp 403 policy vào `potential_submit.csv` — bị loại bỏ vì `potential` mang nghĩa "bản chất alpha sai, cần sửa alpha"; alpha đã pass check thì bản chất không sai.
- Gộp 403 policy vào `failed_submit.csv` — bị loại bỏ vì file đó là của alpha vô dụng (sharpe ≤ ngưỡng); alpha đã pass check không vô dụng.
- Tách file thứ 6 theo từng loại check — bị loại bỏ vì `failed_checks` đã ghi tên check, thêm file chỉ phân mảnh.
- Re-check `GET /alphas/{id}/check` ngay sau 403 để xác nhận policy drift — bị loại bỏ vì tốn 1 request/alpha bị 403 mà không đổi quyết định: tên check trong body 403 đã đủ để phân loại.

**Rationale:** `GET /alphas/{id}/check` và `POST /alphas/{id}/submit` là **hai thời điểm khác nhau**, và BRAIN có thể đổi chính sách giữa chúng (siết/thêm tiêu chí correlation, đổi ngưỡng ladder). Alpha pass check lúc T vẫn bị chặn lúc T+Δ dù bản thân alpha không đổi. Đây là lớp lỗi **thứ ba**, tách biệt với (i) bản chất alpha sai — check FAIL lúc pre-check, và (ii) lỗi hệ thống tạm thời — quota/nghẽn. Ranh giới phân loại vẫn là "ai làm hỏng kết quả", nay có ba nhánh: hệ thống tạm thời / chính sách platform / bản chất alpha. Vì ta **đã tự kiểm tra quota trước khi POST**, một 403 `REGULAR_SUBMISSION` còn xảy ra chỉ do race với slot khác — vẫn là lỗi hệ thống.

**Impact on reported results:** `submitable.csv` giờ là danh sách "ngày mai submit thẳng" chỉ gồm alpha bị lỗi hệ thống tạm thời — đây là danh sách có cơ hội thật. `passcheck_unsubmitable.csv` là kho lưu alpha đã pass check nhưng bị chặn, **không bao giờ bị xóa**, kể cả khi BRAIN đổi policy nhiều lần. Nếu gộp nhóm thứ ba vào `submitable.csv`, mỗi ngày ta đốt 4 quota slot vào alpha vốn không thể submit.

**Sentiment:** 9 — đây là điểm phân loại dữ liệu dễ sai nhất trong hệ thống; sai thì hậu quả là đốt quota vào alpha chết hoặc mất dấu alpha tốt.


## 2026-11-07T06:23:23Z | methodology | score: 9

**Decision:** Quota 4/ngày chỉ bị trừ khi submit **thành công**. Một lần POST bị 403/429/lỗi mạng thì alpha không lên platform, nên không tốn quota. Đổi cơ chế `try_consume()` (ghi log trước POST) thành 3 method: `reserve()` giữ chỗ trong RAM trước POST, `commit()` ghi `results/submit_quota.log` khi verdict thành công, `release()` trả slot về khi thất bại.

**Alternatives considered:**
- Giữ ghi log trước POST — bị loại bỏ vì tính thiếu quota: một lần 403 sẽ mất 1 slot dù không có gì được trừ trên platform. Người dùng xác nhận rõ: submit không thành công thì không tính quota.
- Bỏ hẳn cơ chế giữ chỗ, chỉ đếm sau khi thành công — bị loại bỏ vì 3 slot có thể cùng thấy "còn 4 slot" và cùng POST → tổng 5 submit/ngày vượt hạn mức. `reserve()` đếm cả phần đang bay để chặn điều đó.
- Ghi log sau POST mà không có lock — bị loại bỏ vì race khiến 3 slot cùng ghi.

**Rationale:** Hạn mức 4/ngày là của **platform**, và platform chỉ trừ khi alpha thực sự được nhận. Quy tắc "chỉ thành công mới tốn" đảo ngược đánh đổi trước đây (ghi trước = thận trọng, chấp nhận mất slot; ghi sau = chính xác, chấp nhận rủi ro vượt 1 slot khi process bị kill). Hệ quả trực tiếp và có thể đo được: **performance trong ngày = số alpha thực sự lên platform**; nếu không submit được gì thì performance bằng 0, và quota ngày mai vẫn nguyên 4 slot. Đây là định nghĩa đúng của "performance" mà người dùng dùng để đánh giá hệ thống.

**Impact on reported results:** `submit_quota.log` giờ là lịch sử **submit thành công**, nên số dòng của nó phải bằng số dòng `outcome=submitted` trong `success_submit.csv` — đây là một invariant có thể kiểm tra bằng smoke test. Rủi ro được chấp nhận: process chết sau khi platform nhận alpha nhưng trước khi `commit()` ghi file ⇒ mất 1 lần ghi ⇒ có thể vượt hạn mức 1 (cửa sổ vài ms). Cách tránh duy nhất là ghi log trước — trái với quy tắc đã chốt.

**Sentiment:** 9 — thay đổi định nghĩa của bộ đếm quota và của "performance"; ảnh hưởng trực tiếp tới mọi con số báo cáo.


## 2026-11-07T06:45:00Z | methodology | score: 8

**Decision:** Alpha trong `passcheck_unsubmitable.csv` (và cả `submitable.csv`) **không** được hệ thống tự động re-check hay submit lại. Run ngày mai chỉ **generate random mới** rồi đi vòng lặp simulate → check → quota → submit như bình thường. Hai file kết quả này là **output thuần**, không phải input.

**Alternatives considered:**
- Re-check `GET /alphas/{id}/check` cho alpha trong `passcheck_unsubmitable.csv` rồi submit lại nếu pass — bị loại bỏ vì nguyên nhân chặn là **policy đã đổi** (nằm ở payload, không nằm ở hệ thống): re-check tốn 1 request với khả năng pass lại rất thấp, còn submit lại sẽ đốt 1 slot quota vô ích.
- Tự động submit lại alpha trong `submitable.csv` — đã bị loại bỏ từ trước (người dùng muốn review trước khi đốt quota); quyết định này nhất quán cho cả hai file.

**Rationale:** Quyết định của người dùng. Quan trọng về mặt khoa học: nếu ta tự động re-check rồi submit lại, mỗi lần chạy lại sẽ **tái tạo** alpha cũ thay vì tìm alpha mới, và các biến thể expression sẽ không còn độc lập — làm sai lệch kết luận về hiệu quả của bộ sinh expression ngẫu nhiên. Với `passcheck_unsubmitable.csv` còn có lý do riêng: alpha đó đã bị BRAIN đánh giá là không phù hợp chính sách hiện hành; giữ lại để **không mất dấu** và để người đọc sau này phân tích, chứ không phải để submit lại.

**Impact on reported results:** Định nghĩa "performance trong ngày" giữ nguyên là số alpha submit **thành công**. Không có con số nào bị ảnh hưởng vì các alpha này vốn đã không submit được. Hệ quả vận hành: mỗi ngày là một mẫu alpha độc lập mới — đây là điều kiện cần để phép so sánh giữa các ngày có ý nghĩa.

**Sentiment:** 8 — khóa một quyết định vòng lặp ảnh hưởng tới tính độc lập của mẫu thử qua các ngày.


## 2026-11-07T06:58:00Z | methodology | score: 8

**Decision:** Mọi dòng trong 5 CSV đều phải có (1) **ngày giờ simulate** và (2) **lý do không submit được** bằng lời người đọc hiểu được. Cột mới: `simulated_at` (lúc ta POST `/simulations`, ta tự ghi), `alpha_created_at` (`dateCreated` của platform, mốc chuẩn), `reason` (câu giải thích tiếng Việt). Alpha lỗi ngay ở bước POST (không có `alpha_id`, không có metrics) cũng phải có dòng trong `failed_submit.csv` với `outcome=simulation_error`.

**Alternatives considered:**
- Chỉ dùng `outcome` làm lý do — bị loại bỏ vì là mã tiếng Anh, không đọc được và không phân biệt được 2 alpha cùng outcome nhưng nguyên nhân khác nhau (ví dụ 403 với `SELF_CORRELATION` vs `PROD_CORRELATION`).
- Chỉ giữ mốc `simulated_at` — bị loại bỏ vì lệch vài phút với mốc chuẩn của platform, và không tự phát hiện được alpha được tạo từ run trước.
- Chỉ dùng `dateCreated` của platform — bị loại bỏ vì không biết được thời điểm ta *bắt đầu* simulate, quan trọng khi cần gom nhóm theo ngày chạy.
- Không ghi alpha lỗi ở bước POST vào CSV (chỉ để trong `submitted_alphas.jsonl`) — bị loại bỏ: đọc CSV sẽ không thấy alpha đó, và tổng số alpha đã thử sẽ không khớp số dòng CSV.

**Rationale:** Yêu cầu trực tiếp của người dùng. Về mặt phương pháp: CSV là **artefact nghiên cứu** — người đọc sau này phải trả lời được "alpha này tại sao không lên platform" mà không cần mở code hay gọi lại API. Cột `reason` bằng tiếng Việt làm điều đó; `outcome` giữ vai trò mã để gom nhóm. Về mặt reproducibility: hai mốc thời gian đặt cạnh nhau cho phép đối chiếu đồng hồ máy với đồng hồ platform — chênh > 1h là dấu hiệu alpha được tạo từ run trước hoặc đồng hồ lệch.

**Impact on reported results:** Invariant "tổng dòng 5 CSV = số alpha có `alpha_id`" phải nới thành "= số alpha **đã thử**", và có thêm dòng với `alpha_id` rỗng. Số dòng CSV bây giờ phản ánh **số alpha đã thử**, không phải số alpha có metrics — tức gần với số payload thực sự gửi lên platform hơn. Không có con số báo cáo nào bị đổi, nhưng cách đếm bị đổi.

**Sentiment:** 8 — thay đổi schema CSV và cách đếm alpha; mọi phân tích sau này phải dùng schema mới.


## 2026-11-07T07:05:00Z | methodology | score: 8

**Decision:** Bổ sung **giai đoạn B′ — smoke test offline** với HTTP server ảo (`Functions/mock_brain.py`) + 13 kịch bản pytest (`tests/test_submit_smoke.py`), mỗi kịch bản một run độc lập. Code submit **không đổi một dòng** — vẫn gọi API thật qua `requests.Session`, chỉ khác `base_url`.

**Alternatives considered:**
- Chờ tới sáng mai mới test — bị loại bỏ vì 10 nhánh quyết định của hệ thống sẽ nằm không test suốt 1 đêm, và lỗi ở đây là lỗi *phân loại kết quả* (làm sai báo cáo), không phải lỗi làm hỏng run.
- Mock ở tầng `requests.Session` (patch method) — bị loại bỏ vì bỏ qua chính những chi tiết dễ sai nhất: header `Location`, `Retry-After`, status code, body 403 với `is.checks`. Mock ở tầng HTTP thì tất cả được kiểm tra giống production.
- Gộp 13 kịch bản vào một run — bị loại bỏ vì hai cờ có tính cumulative toàn cục: `mark_platform_exhausted` (sau 403 `REGULAR_SUBMISSION` thì **toàn bộ** submit dừng) và quota 4/ngày (alpha thứ 5 → `no_quota`). Kịch bản sau sẽ bị kịch bản trước ảnh hưởng ⇒ mỗi kịch bản một run riêng với `tmp_path` riêng.
- Test `main()` end-to-end — bị loại bỏ vì cần catalog cache + operator table + `ProcessPoolExecutor`; chậm và phụ thuộc đĩa. Unit test ở tầng dispatcher cô lập được từng nhánh quyết định.

**Rationale:** Nguyên tắc phân tách: hệ thống submit có hai loại rủi ro rất khác nhau. (1) Rủi ro *logic* — phân loại sai alpha vào file nào, `outcome` nào, có tốn quota không. Lỗi này test được offline, và offline test bắt được trong ~1 giây thay vì vài giờ. (2) Rủi ro *hành vi platform* — `Retry-After` thật, concurrency limit 7, tỷ lệ 403 thật, `SELF_CORRELATION` thật, login + persona. Lỗi này **chỉ** test được online. Ranh giới này phải được nêu rõ trong Docs, nếu không người đọc sẽ tưởng offline test đã thay thế được giai đoạn B — và đó là một hiểu lầm nguy hiểm về độ tin cậy của kết quả.

Còn một lý do kỹ thuật cho việc mock ở tầng HTTP: nó làm code submit **được verify trước khi chạm platform**. Mọi bug phân loại (sai file, sai `outcome`, ghi quota o) đều là bug có thể đã được viết vào code mà không ai phát hiện cho tới khi chạy thật — lúc đó alpha đã submit lên platform và không hoàn tác được.

**Impact on reported results:** Không con số nào bị đổi. Nhưng độ tin cậy của phân loại tăng: 13 nhánh được assert tự động thay vì kiểm tra bằng mắt. Assert quan trọng nhất là **số lần `POST /alphas/{id}/submit` mà mock đếm == số alpha `submitted`** — nó bắt được lỗi submit trùng, mà trên platform thật sẽ đốt quota gấp đôi và không phát hiện được nữa.

**Sentiment:** 8 — thay đổi cách kiểm chứng của toàn bộ hệ thống submit; giảm rủi ro "chạy thật mới biết sai".


---

## 2026-11-07T07:13:51Z | methodology | score: 9 | tag: submit triage offline validation

**Decision:** Xác thực toàn bộ logic phân loại kết quả của hệ thống submit bằng một HTTP server ảo (`Functions/mock_brain.py`) + 13 kịch bản pytest offline (`tests/test_submit_smoke.py`), thay vì chờ login được platform.

**Alternatives considered:**
- Chờ tới ngày mai UTC rồi smoke test thật 10 payload: rejected như điều kiện duy nhất — platform chặn login tới 2026-11-08 UTC, và lỗi ở tầng phân loại kết quả (file đích, cột `outcome`, có tốn quota hay không) không cần platform thật để phát hiện.
- Mock ở tầng `requests.Session` (patch method): rejected — bỏ qua đúng những chi tiết dễ sai nhất: header `Location`, `Retry-After`, status code, body 403 với `is.checks`. Mock ở tầng HTTP thì mọi thứ được kiểm tra như production.
- Chạy `main()` end-to-end trong pytest: rejected — `main()` cần catalog cache + operator table + `ProcessPoolExecutor`; đó là integration test chậm và phụ thuộc đĩa. Unit test ở tầng dispatcher cô lập được từng nhánh quyết định.

**Rationale:** Mười nhánh quyết định (sharpe → check → quota → submit) là mười quyết định khoa học riêng, và lỗi ở đó là lỗi **phân loại kết quả** — tức làm sai báo cáo chứ không làm hỏng run. Chạy được ngay hôm nay thay vì chờ. Mỗi kịch bản là một run độc lập vì hai cờ của hệ thống có tính cumulative toàn cục: `mark_platform_exhausted` (sau một 403 `REGULAR_SUBMISSION` thì **toàn bộ** submit dừng) và `SubmitQuota` (4 submit/ngày ⇒ alpha thứ 5 rơi vào `no_quota` dù mock trả 200 cho cả 5).

**Kết quả đo (13/13 pass, 7.2 s):**

| Kịch bản | outcome | File đích | Dòng `submit_quota.log` |
|---|---|---|---|
| submit OK | `submitted` | `success_submit.csv` | +1 |
| 403 `REGULAR_SUBMISSION` | `no_quota` | `submitable.csv` | +0 |
| 403 `SELF_CORRELATION` | `policy_drift` | `passcheck_unsubmitable.csv` | +0 |
| 429 `THROTTLED` | `submit_throttled` | `submitable.csv` | +0 |
| check FAIL | `check_failed` | `potential_submit.csv` | +0 |
| sharpe −2.0 | `sharpe_negative` | `failed_submit.csv` | +0 |
| sharpe 0.5 | `sharpe_below_threshold` | `failed_submit.csv` | +0 |
| POST /simulations 500 | `simulation_error` | `failed_submit.csv` | +0 |
| 5 alpha, quota 4 | 4×`submitted` + 1×`no_quota` | cả hai | +4 |
| POST submit 201 → long-poll | `submitted` | `success_submit.csv` | +1 |
| 401 một lần rồi OK | `submitted` (1 re-login) | `success_submit.csv` | +1 |
| 401 vĩnh viễn | `session_dead=True` | — | +0 |
| persona timeout | `session_dead=True` | — | +0 |

**Invariant bắt buộc mọi kịch bản:** (1) số dòng 5 CSV = số alpha đã thử; (2) mọi dòng có `simulated_at` và `reason` khác rỗng; (3) `outcome` nhất quán với file chứa nó; (4) số dòng `submit_quota.log` **bằng** số dòng `outcome=submitted`; (5) không alpha nào bị POST `/submit` hai lần.

**Hai lỗi thật phát hiện được nhờ test offline:**

1. **Cột `failed_checks` lấy từ đâu.** Bản đầu lấy từ `/check` (lúc pre-check) ⇒ dòng `policy_drift` và `no_quota` có `failed_checks` rỗng, mất đúng thông tin cần giữ. Sửa: khi verdict là 403, `failed_checks` phải lấy từ **body của 403** (`is.checks`), vì 403 mới là phán quyết cuối và là nơi duy nhất nêu tên nguyên nhân.

2. **Bản `reverse` phải đảo dấu sharpe.** Mock ban đầu trả cùng một sharpe cho payload `reverse(...)` ⇒ alpha reverse vẫn ra sharpe âm ⇒ dispatcher nạp tiếp bản reverse ⇒ **vòng lặp vô hạn**, và test treo 60 s (đúng bằng `drain` timeout). Đây là đặc tính của mô phỏng chứ không phải lỗi của pipeline: `reverse(<expr>)` là cùng signal đảo dấu, nên sharpe của nó phải đảo dấu. Sửa ở mock: sharpe của payload có `reverse` trong code = −sharpe.

**Impact on reported results:** Chưa có con số báo cáo nào bị đổi (giai đoạn B chưa chạy). Nhưng hai lỗi trên đều là lỗi **phân loại**, tức nếu không có test offline thì báo cáo ngày mai sẽ phân loại sai mà không ai biết. Đồng thời: `submit_quota.log` được chứng minh là chỉ ghi khi submit **thành công** (kịch bản 403/429/500 cho 0 dòng, kịch bản 5 alpha cho đúng 4 dòng).

**Còn chưa test được (nói rõ để không tưởng là đã xong):** login thật + persona; `Retry-After` thật của platform; giới hạn concurrency 7 simulation; tỷ lệ 403 `REGULAR_SUBMISSION` thật; `SELF_CORRELATION` thật. Giai đoạn B (smoke test thật 10 payload) vẫn là điều kiện bắt buộc.

**Sentiment:** 9 — 13/13 pass chứng minh được toàn bộ logic phân loại, và bắt được hai lỗi phân loại thật mà không tốn một lần login nào.

## 2026-11-07T08:15:00Z | methodology | score: 9

**Decision:** Giai đoạn B′ (mock server offline) đã hoàn thành: **13/13 pytest pass** trong 7.16s. Ba lỗi thật do test offline bắt được trước khi chạm platform: (1) `failed_checks` lấy từ body 403 thay vì `/check`; (2) reverse payload sharpe đảo dấu; (3) POST truyền payload vào handler. Tất cả đã sửa tối thiểu.

**Alternatives considered:** (bỏ qua, đã chốt ở turn 07:05)

**Rationale:** Offline test kiểm chứng được **logic phân loại** — 10 nhánh quyết định của hệ thống. Lỗi ở đây là lỗi *phân loại kết quả* (file nào, outcome nào, quota nào) mà nếu không phát hiện sẽ làm sai báo cáo. Ba lỗi này là bằng chứng: (1) cột `failed_checks` bị rỗng ở 403; (2) reverse vòng lặp — hai lỗi này nếu chạy trên platform sẽ bị ẩn bởi ngắt timeout hoặc panic; (3) POST không truyền payload không phải lỗi logic nhưng cũng là kiểu lỗi "quên tham số" dễ miss.

**Impact on reported results:** Không con số. Nhưng độ tin cậy tăng: logic phân loại đã được verify trước khi chạm platform. Assertion "số lần POST == số submitted" bắt được submit trùng, lỗi không phát hiện được trên platform thật.

**Giai đoạn B (smoke test thật):** Vẫn bị chặn. Platform chặn login tới 2026-11-08 UTC. Sáng mai chạy 10 payload thật, đo throughput + 429 + policy drift.

**Sentiment:** 9 — ba lỗi thật, offline test thay thế được phần lớn giá trị của giai đoạn B (logic kiểm chứng), mà giai đoạn B thật chỉ đo hành vi platform (Retry-After, concurrency limit, tỷ lệ 403).


## 2026-11-07T07:55:00Z | methodology | score: 9

**Decision:** Redteam toàn bộ pipeline submit (SessionGuard, SubmitQuota, SimulationRegistry, SubmitDispatcher, 9 helpers) + thêm test 10 alpha với response time khác nhau. Kết quả: **4 lỗi thật đã sửa**, 20/20 pytest pass.

**Lỗi thật tìm được (đều là lỗi *phân loại* hoặc *mất dữ liệu*, không phải lỗi crash):**

1. **Stale session-pairing trong `SessionGuard.refresh`** (nghiêm trọng nhất). Slot B gửi request bằng session cũ, nhận 401 **sau khi** slot A đã refresh xong. Code cũ đọc `refresh_count` bên trong `refresh()` → `1 > 1` → `guard.dead = True` → **cả run dừng** dù session đã sống lại. Fix: caller truyền `observed_count` (đọc **trước** request) vào `refresh(observed_count=...)`.
2. **`SimulationRegistry.complete()` không phải claim.** Slot đang poll + `_recover_inflight()` sweep thấy cùng 1 simulation đã xong → **cả hai** `_process_completed()` → alpha bị **submit 2 lần**, ăn 2 quota slot. Fix: `complete()` trả `True` cho slot thắng claim.
3. **`check` endpoint không gọi được bị phân loại thành "alpha sai".** `_check_submission` trả `submittable=None` khi endpoint lỗi; `if not check["submittable"]` ⇒ `None` → `check_failed` → alpha **tốt** vào `potential_submit.csv`. Fix: `None` → `submit_error` → `submitable.csv`.
4. **Alpha mất dòng khi exception.** `_run_slot` catch exception chỉ `_log()`, không ghi CSV ⇒ vi phạm invariant "mỗi alpha một dòng". Fix: ghi `_save_failure` trong nhánh except.

**Alternatives considered:**
- Dùng `Condition` thay `Event` cho `_refresh_done`: bỏ — `notify_all()` trước khi slot thứ 2 kịp `wait()` ⇒ treo vĩnh viễn. `Event` giữ trạng thái set, không có cửa sổ miss.
- Đếm quota bằng `has_quota()` rồi submit: bỏ — TOCTOU. `reserve()` là gate duy nhất, đếm cả in-flight.

**Rationale:** Redteam tập trung vào **những lỗi mà test "outcome đúng, file đúng" vẫn pass** — tức lỗi chỉ lộ ra dưới concurrency thật. 3/4 lỗi trên đều thuộc loại đó: chúng không xảy ra khi chạy tuần tự 1 alpha, và không xảy ra trên platform thật theo cách quan sát được (mất alpha là âm thầm). Fix tối thiểu, không thêm abstraction.

**Impact on reported results:** Chưa có con số báo cáo (giai đoạn B chưa chạy). Nhưng lỗi 1 và 2 **chắc chắn** sẽ xảy ra khi chạy 10 payload thật với 3 slot (session 4h, chạy >4h là chuyện bình thường; sweep recovery luôn chạy song song với slot). Lỗi 2 tốn quota thật — 1 alpha ăn 2 slot trong 4 slot/ngày.

**Còn chưa test được (nói rõ):** login thật + persona; `Retry-After` thật của platform; concurrency limit 7 thật; tỷ lệ 403 `REGULAR_SUBMISSION` thật. Giai đoạn B vẫn là điều kiện bắt buộc.

**Sentiment:** 9 — 4 lỗi thật, tất cả đều là lỗi im lặng mà test tuần tự không thấy; 3/4 có regression test chứng minh fix là load-bearing (revert fix ⇒ test fail).

## 2026-11-07T07:55:00Z | methodology | score: 8

**Decision:** Test "10 alpha, response time khác nhau" được thiết kế để **làm lộ thứ tự**, không chỉ để đếm dòng. Mock server giữ mỗi simulation lại một khoảng delay khác nhau (0.1 → 2.0 s), đo từ lúc POST (không phải từ lúc poll) để poll lại không cộng dồn.

**Alternatives considered:**
- Delay tính từ lúc GET (mỗi lần poll lại cộng thêm delay): bỏ — poll lại sẽ không bao giờ xong, và không mô phỏng đúng hành vi queue thật.
- Delay theo `alpha_id` thay vì theo thứ tự POST: chọn **cả hai** — mock nhận key là sim_id, alpha_id, hoặc index; test dùng index (thứ tự POST) vì đó là thứ tự xác định được.

**Rationale:** Slot 3 chạy song song với delay bất đồng bộ ⇒ kết quả về **không** theo thứ tự queue. Đây là điều kiện để bắt lỗi "dòng bị xen kẽ" và "alpha bị xử lý 2 lần" — với delay bằng nhau, race gần như không xảy ra trên máy test.

**Impact on reported results:** Không. Đây là test hạ tầng. Giá trị: 3 slot + delay bất đồng bộ là hình dạng gần nhất với lúc chạy thật (platform trả về theo queue, không đồng bộ).

**Kết quả:** 20/20 pytest pass (13 cũ + 1 test mới theo yêu cầu + 6 regression test). 3 fix đã verify là load-bearing bằng cách revert tạm và xác nhận test fail.

**Sentiment:** 8 — test concurrency chỉ có giá trị nếu nó **thực sự** tạo ra interleaving; delay bằng nhau là test giả.

## 2026-11-07T08:30:48Z | methodology | score: 9

**Decision:** Stress test 8 kịch bản tiêu cực (10 alpha/scenario, 4 outcome trộn lẫn, session chết giữa chừng, poll timeout, metric NaN/null) trên pipeline submit. Kết quả: **3 lỗi thật đã sửa** trong `main.py`, 28/28 pytest pass.

**Lỗi thật tìm được (đều là lỗi *phân loại* / *mất dữ liệu*, không phải lỗi crash):**

1. **NaN sharpe lọt qua mọi ngưỡng và tới bước submit.** `NaN < -1.25` là `False` và `NaN <= 1.25` cũng là `False`, nên alpha có sharpe hỏng rơi thẳng vào nhánh "check rồi submit" và **ăn quota slot thật**. Fix: guard `math.isfinite(sharpe)` + `turnover is None` → `broken_metrics` → row đi `submitable.csv` (`submit_error`), **không** submit. Lý do phân loại: metric hỏng là lỗi *hệ thống*, không phải lỗi của alpha — đi `potential_submit.csv` sẽ bảo người đọc sửa expression hoàn toàn tốt.
2. **Poll không bao giờ có timeout ⇒ slot treo vĩnh viễn.** `_poll_simulation` lặp lại mọi status khác 2xx vô hạn. Platform trả 503 (không kèm `Retry-After`) khi nó bỏ cuộc một request ⇒ client poll lại mãi mãi, run không bao giờ kết thúc. Fix: `SUBMIT_POLL_TIMEOUT_SECONDS` cho từng request + coi 503-không-`Retry-After` là timeout ⇒ `submit_error` (submitable.csv), vì simulation vẫn chạy trên server nên alpha **có thể vẫn được sinh ra**.
3. **`drain()` chờ timeout vô hạn khi session đã chết.** Session chết ⇒ `session_dead = True` ⇒ các slot dừng, nhưng queue còn alpha ⇒ `drain()` đợi hết 600 s rồi trả `False`. Fix: `drain()` trả `True` ngay khi `session_dead`.

**Quyết định phân loại quan trọng nhất phát hiện được (không phải lỗi code, là quy luật hệ thống):**

`SubmitQuota.mark_platform_exhausted()` là **global**: một lần 403 `REGULAR_SUBMISSION` thì `reserve()` trả `False` cho mọi alpha còn lại ⇒ các alpha đứng sau **không bao giờ** tới bước submit ⇒ **không bao giờ** có thể quan sát được là `policy_drift`. Nghĩa là "3 no_quota + 3 policy_drift trong cùng một run" chỉ quan sát được nếu **nhóm policy-drift được submit trước**, khi quota vẫn còn. Đây là hệ quả trực tiếp của quy tắc "không spam 403", và nó là một thuộc tính của hệ thống chứ không phải bug — test phải encode đúng quy luật đó thay vì encode một thứ tự tưởng tượng.

**Alternatives considered:**
- Bỏ `mark_platform_exhausted` để mọi alpha đều thử submit: bỏ — sẽ spam 403 tới cuối run, tốn request vô ích và log rác.
- Timeout poll theo "budget cả vòng lặp" thay vì "mỗi request": bỏ — một simulation chạy vài phút là bình thường, budget cả vòng lặp sẽ giết chính nó. Timeout phải là **per-request**.
- Phân biệt timeout (system error) và `simulation_error` bằng cách dùng lại outcome cũ: bỏ — timeout nghĩa là simulation **vẫn chạy**, alpha **có thể vẫn sinh ra**; ghi vào `failed_submit.csv` ("alpha sai") là phân loại sai.

**Rationale:** Stress test tập trung vào **kịch bản nhiều alpha / nhiều outcome đồng thời**, vì lỗi phân loại chỉ lộ ra khi các nhánh cạnh tranh nhau. NaN và timeout đều là lỗi mà test "outcome đúng, file đúng" của từng nhánh riêng lẻ **không thấy** — cùng một lý do như lần redteam trước.

**Impact on reported results:** Chưa có con số báo cáo (giai đoạn B chưa chạy). Nhưng lỗi 1 **tốn quota thật**: NaN sharpe submit được là mất 1 slot trong 4 slot/ngày, và lỗi 2 làm **run không bao giờ kết thúc** — trên platform thật nghĩa là treo tới khi bị kill giữa chừng, mất kết quả của các alpha đã đo.

**Còn chưa test được (nói rõ):** login thật + persona thật (chỉ mock `persona_fail`); `Retry-After` thật của platform; 429 `CONCURRENT_SIMULATION_LIMIT_EXCEEDED` thật; concurrency limit 7 thật; 403 `REGULAR_SUBMISSION` thật. Giai đoạn B vẫn là điều kiện bắt buộc.

**Sentiment:** 9 — 3 lỗi thật (NaN lọt vào submit, poll treo vĩnh viễn, drain treo), tất cả đều là lỗi im lặng; và phát hiện được một quy luật hệ thống mà không có stress test thì sẽ không bao giờ biết (quota 403 là global ⇒ policy_drift không quan sát được sau nó).

## 2026-11-07T08:41:30Z | methodology | score: 8

**Decision:** Giữ cả hai switch `LOGIN_ALLOW` và `SUBMIT_ALLOW` — chúng kiểm soát **hai quyền khác nhau**, không phải hai mức của cùng một quyền. Nhưng ghi nhận rõ `LOGIN_ALLOW` **không phải** một "offline switch" toàn diện.

**Alternatives considered:**
- Bỏ `SUBMIT_ALLOW`, chỉ giữ `LOGIN_ALLOW`: bỏ — sẽ mất khả năng "submit bằng cached session mà **không** login", tức không tốn 1 trong 25 login/ngày của platform chỉ để chạy pipeline submit.
- Gộp thành một switch `ONLINE`: bỏ — làm mất chính case F/T (submit mà không refetch catalog, không login) và case T/F (refetch catalog + login, không submit) — hai case này có mục đích khác nhau và khác chi phí login.
- Thêm `if LOGIN_ALLOW` vào block 7 để `SUBMIT_ALLOW` không bao giờ chạy khi `LOGIN_ALLOW=False`: **chưa áp dụng, cần user chốt** — vì nó thu hẹp hành vi hợp lệ hiện tại (submit bằng cached session, 0 login) và `LOGIN_ALLOW` được viết là "master switch for reaching the platform", tức ý định có vẻ là *cấm* chạm platform.

**Rationale:** Ba lý do khiến `LOGIN_ALLOW=False` **không** tương đương "không chạm platform": (1) nhánh `else` (`main.py:1515-1522`) vẫn gọi `login.check_login(s)` ⇒ **một GET `/authentication` vẫn đi ra** — offline mode là "không *login* và không *fetch*", không phải "không *gọi mạng*"; (2) `SUBMIT_ALLOW=True` với cached session hợp lệ chạy trọn pipeline (simulate → check → submit) mà **không tốn login** — đã verify bằng mock: không có `POST /authentication` trong log; (3) nếu session chết giữa run, `SessionGuard.refresh` gọi `login.get_session()` ⇒ **login thật dù `LOGIN_ALLOW=False`** — đây là đường vòng thật, đã verify (log mock thấy `POST /authentication`). Điểm (3) là lý do `SUBMIT_ALLOW` vẫn cần giữ: nó là công tắc duy nhất quyết định có chạy pipeline tiêu thụ platform hay không, và nó **không** ngầm cấm login khi pipeline đã chạy.

**Impact on reported results:** Không ảnh hưởng con số nào (giai đoạn B chưa chạy). Ảnh hưởng **ngân sách login**: mỗi run `LOGIN_ALLOW=False` tốn 1 request `GET /authentication` (không tính vào quota login), và một run `SUBMIT_ALLOW=True` có thể tốn **1 login thật** nếu session chết giữa chừng. Đây là hành vi cần nêu rõ trong README vì nó đụng tới giới hạn 25 logins/ngày.

**Còn chưa test được (nói rõ):** với platform thật, `LOGIN_ALLOW=False` + `SUBMIT_ALLOW=True` có thể bị từ chối ngay ở `POST /simulations` nếu cookie cache đã hết hạn mà `check_login` trả 0 (guard `s is None` không bắt được) — mock không mô phỏng được việc cookie `t` bị server từ chối khi vẫn còn trong file cache. Đây là điểm cần smoke test thật.

**Sentiment:** 8 — chốt được câu hỏi "cần cả hai không" bằng bằng chứng thực nghiệm thay vì suy luận, và phát hiện được một edge case (login phát sinh dù `LOGIN_ALLOW=False`) mà chỉ đọc code sẽ bỏ sót.

## 2026-11-07T09:19:08Z | methodology | score: 7

**Decision:** Luật ưu tiên của dispatcher được kiểm chứng như một **quy tắc thứ tự toàn cục**, không phải ưu tiên cục bộ: `queue_reverse` luôn được phục vụ trước `queue_normal`, bất kể item nào được enqueue trước.

**Alternatives considered:**
- Test bằng 3 slot + `run()` như các scenario khác: bỏ — khi 3 slot chạy song song, thứ tự deque thực tế không xác định (race giữa 3 thread), nên assert "reverse ra trước normal" sẽ là flaky. Dùng **1 slot** để thứ tự queue = thứ tự verdict.
- Chỉ assert `queue_reverse` có phần tử sau khi alpha sai dấu: bỏ — chứng minh được *đã enqueue*, nhưng không chứng minh được *được phục vụ trước*, tức không bắt được lỗi "cả hai queue gộp thành một" hoặc "normal được ưu tiên nhầm".

**Rationale:** Đây là quy luật định giá trị của cả pipeline: reverse của một alpha sai dấu là tín hiệu **đã biết là có giá trị** (đảo dấu sharpe âm thành dương), còn alpha gốc mới là mũi tên biểu. Test dùng `sharpe_by_index` để alpha 1 có sharpe -2.0 (dưới `REVERSE_SHARPE_THRESHOLD = -1.25`) và alpha 2 có sharpe 1.8; mock tự đảo dấu cho payload có chứa `reverse` trong code, nên reverse ra sharpe +2.0 và được submit.

**Impact on reported results:** Không đổi số nào, nhưng nó khóa hành vi của `REVERSE_SHARPE_THRESHOLD`: nếu ai đó đổi ngưỡng này, hoặc đổi `_take()` để ưu tiên `queue_normal`, test sẽ đỏ. Assert thứ tự submit (`source == ["reverse", "original"]`) cũng khóa rằng alpha sai dấu **không** bị submit (nó vào `failed_submit.csv` với outcome `sharpe_negative`), tức quota không bị đốt vào một alpha biết là sai dấu.

**Sentiment:** 7 — làm rõ một quy luật ưu tiên đã có trong code nhưng chưa có test bảo vệ; reviewer sẽ hỏi "reverse có thật sự được ưu tiên không, hay chỉ là comment".


## 2026-11-07T09:35:00Z | methodology | score: 6

**Decision:** Thêm `tests/test_progress_tracker.py` — 9 test cho `ProgressTracker` (counters, thread-safety, quota display, wiring với dispatcher). Thêm `SubmitQuota.used()` để display đọc số quota đã dùng trong ngày từ file log, thay vì từ counter của run hiện tại.

**Alternatives considered:**
- Dùng `submitted_count` của tracker cho quota display — bị loại bỏ vì nó đếm riêng run này, còn quota là ngân sách cả ngày. Run thứ hai trong ngày sẽ hiển thị sai (báo còn 4 dù đã dùng 2).
- Không test phần quota display — bị loại bỏ vì đó là phần dễ sai nhất: hai nguồn đếm (RAM vs file) và test đã chứng minh chúng lệch nhau.

**Rationale:** Quota 4/ngày là ràng buộc vận hành quan trọng nhất của hệ thống. Con số hiển thị cho người dùng phải là con số platform sẽ thấy — tức đọc từ log. Test cũng chứng minh `commit()` phải đi sau `reserve()`: `_inflight` có thể âm nếu không, và `remaining()` sẽ trả số lớn hơn `daily`.

**Impact on reported results:** Không con số khoa học nào đổi. Đây là display + một API mới (`used()`). Bug `consumed()` không tồn tại được sửa — nếu không, mọi run online sẽ crash khi render progress bar đầu tiên.

**Sentiment:** 6 — không đổi kết quả nghiên cứu, nhưng chặn được một crash chắc chắn.


## 2026-11-07T10:35:00Z | methodology | score: 9

**Decision:** Ghi nhận trạng thái phiên bản hiện tại của hệ thống submit tự động: **đã verify offline 100%, CHƯA verify online 1 lần nào.** Ghi kèm ranh giới rõ ràng giữa cái đã chứng minh và cái chưa chứng minh, và điều kiện để coi là xong.

**Đã chứng minh (offline, mock server `Functions/mock_brain.py`):**

| Hạng mục | Số test |
|---|---|
| Phân loại 10 nhánh quyết định (file CSV đích + cột `outcome` + lý do) | 29 |
| Ưu tiên reverse (sharpe < -1.25 → `queue_reverse` → phục vụ trước normal) | 1 |
| Quota 4/ngày: chỉ tốn khi submit thành công; `reserve()` → `commit()`/`release()` | đã khoá trong 29 test |
| `SessionGuard`: re-login 1 lần + persona, fail-closed | đã khoá trong 29 test |
| Progress tracker + quota display (thread-safe, đọc log ngày) | 9 |
| Display lines (`readable` / `[PRIORITY] reverse`) | 11 |
| Display qua tqdm bar thật (bar không bị vỡ, 2 thread ghi đồng thời) | 8 |
| 3 lượt end-to-end: lượt 1 sai dấu → lượt 2 in reverse | 7 |
| **Tổng** | **73/73 pass** |

**Chưa chứng minh — cần giai đoạn B (smoke test thật, 10 payload, cần mạng):**

| Hành vi | Vì sao offline không test được |
|---|---|
| Login thật + persona verification | Mock không có browser |
| `Retry-After` thật của platform | Mock trả giá trị cố định |
| Concurrency limit thật (7) | Mock không giới hạn |
| Tỷ lệ 403 thật (policy drift) | Mock trả đúng kịch bản ta đặt |
| `SELF_CORRELATION` / `PROD_CORRELATION` thật | Cần alpha đã submit để có dữ liệu correlation |
| Throughput thật, tỷ lệ 429 thật | Chỉ đo được trên platform thật |
| `main()` end-to-end (sinh payload → `simulation_payload` → enqueue kèm reverse) | Cần catalog cache + ProcessPoolExecutor |

**Alternatives considered:**
- Ghi diary như mọi lần khác (chỉ liệt kê test vừa viết) — bị loại bỏ vì tạo cảm giác "đã xong" trong khi §5.4.5 của plan nói rõ offline test **không** thay thế được giai đoạn B.
- Không ghi gì — bị loại bỏ vì Rule 14 bắt buộc, và trạng thái "chưa test online" là thông tin quan trọng nhất cho reviewer.

**Rationale:** Đây là bản code sẽ đi kèm paper. Người đọc phải phân biệt được: (a) logic phân loại kết quả — đã chứng minh bằng 73 test offline, bao gồm 2 bug thật được bắt (`consumed()` không tồn tại; `_display_reverse_line` chỉ đọc 1 trong 2 shape payload); (b) hành vi phụ thuộc platform — **chưa có bằng chứng nào**, và là nơi rủi ro còn lại tập trung. Ghi rõ điều này trong diary là điều kiện để không vô tình báo cáo kết quả chưa kiểm chứng.

**Impact on reported results:** Không con số khoa học nào được báo cáo ở trạng thái hiện tại — đây là giai đoạn xây dựng hệ thống, chưa có kết quả alpha nào. Điều được báo cáo là **trạng thái kiểm thử**: 73/73 offline, 0 online. Mọi tuyên bố về throughput, tỷ lệ thành công, hay policy drift rate đều phải chờ giai đoạn B.

**Điều kiện để coi là hoàn tất:**
1. Giai đoạn B chạy được (login mở từ 2026-11-08 UTC) — 10 payload, `SUBMIT_SLOTS=3`.
2. Checklist §5.2 của plan đạt: tổng số dòng 5 CSV = số alpha; `outcome` khớp file; `submit_quota.log` ≤ 4 dòng; không alpha nào submit 2 lần.
3. Smoke test lần 2 xác nhận vấn đề đã sửa.
4. Đối chiếu metrics CSV với `GET /alphas/{id}` trực tiếp.
5. Ghi số liệu thật vào `Docs/platform/api/ace-simulation.md` §10 và diary.

**Sentiment:** 9 — thông tin này quyết định liệu hệ thống có được báo cáo như đã kiểm chứng hay không. Việc ghi rõ "0 test online" ngay bây giờ rẻ hơn nhiều so với phát hiện sai sót sau khi paper đi review.


## 2026-11-08T03:54:34Z | methodology | score: 9

**Decision:** Giai đoạn B (smoke test 10 payload trên platform BRAIN thật) chạy thành công với `FIELD_COUNTS=(2,)`, `ALPHA_COUNT=10`, `SUBMIT_SLOTS=3`, `LOGIN_ALLOW=True`. 10 payload → **9 alpha thật + 1 `simulation_error`**. **Không alpha nào đạt ngưỡng sharpe 1.25**, nên **0 submit**, **0 dòng `submit_quota.log` mới**, và 4 nhánh CSV (submitable / passcheck_unsubmitable / potential_submit) **không được tạo** trong run này.

**Số liệu thật đo được (GLB / delay 1 / TOP3000):**

| Alpha | sharpe | turnover | fitness | returns | drawdown |
|---|---|---|---|---|---|
| QPvoYN1r | 0.15 | 0.2783 | 0.02 | 0.0029 | 0.0558 |
| 0mYajgjk | 0.07 | 0.5224 | 0.00 | 0.0009 | 0.0478 |
| RREvE3gd | -0.20 | 0.1157 | -0.03 | -0.0032 | 0.0913 |
| pwdpdrgX | -0.38 | 0.3608 | -0.06 | -0.0079 | 0.1205 |
| qMLwLo7Z | 0.62 | 0.0520 | 0.13 | 0.0058 | 0.0276 |
| KPJ2JY5g | 0.08 | 0.0346 | 0.02 | 0.0079 | 0.2194 |
| Jje2evXO | 0.74 | 0.0363 | 0.93 | 0.1976 | 0.6552 |
| 78L2L6v1 | -0.16 | 0.1092 | -0.03 | -0.0049 | 0.0927 |
| akKgKQAv | 0.82 | 0.2806 | 0.82 | 0.2814 | 0.7205 |
| (không có id) | — | — | — | — | — | `simulation_error` |

**Đo được về hành vi platform:**
- **Throughput POST → alpha_id: 2.3–13.7 phút** (trung vị ~6.5 phút). 3 slot chạy song song đã hấp thụ 10 payload trong ~23 phút ⇒ 3 slot là mức hợp lý, nhưng **1 alpha = ~6.5 phút** nghĩa là throughput ≈ 2.8 alpha/giờ với 3 slot.
- **0 lần 429** trong run. Không cần backoff thêm.
- **0 lần re-login.** Session sống trọn run (còn ~12.7k s validity sau run) ⇒ nhánh `SessionGuard.refresh()` / `persona_failed` **chưa được kích hoạt trên platform thật**.
- **0 alpha có sharpe < -1.25** ⇒ **hàng đợi reverse chưa được kích hoạt lần nào**. Đây là khoảng trống bằng chứng: nhánh `sharpe_negative` + reverse priority **chỉ mới được test offline**.
- 9 alpha đều có `alpha_created_at` lệch `simulated_at` **2.3–13.7 phút** ⇒ đồng hồ máy đồng bộ, không có alpha "từ run trước".

**Rationale:** Đây là lần đầu hệ thống chạy trên platform thật, và kết quả phủ đúng phần "sinh → simulate → đo metrics → phân loại" của pipeline. Ba phần **chưa** có bằng chứng thật: nhánh submit (0 submit), nhánh 403/429, nhánh re-login/persona. Không alpha nào vượt 1.25 là hệ quả của generator hiện tại (2 field, random expression) chứ không phải lỗi hệ thống — nhưng nó có hệ quả thật: **smoke test này không chứng minh được bất kỳ nhánh nào dẫn tới `success_submit.csv`**.

**Impact on reported results:** Bảng trên là baseline đầu tiên của generator trên platform thật. Nếu paper báo cáo "tỷ lệ alpha đạt sharpe > 1.25", con số hiện tại là **0/9** — và đó là số của generator 2-field, không phải của hệ thống submit. Mọi claim về tỷ lệ submit/403/429 phải chờ run có alpha vượt ngưỡng.

**Sentiment:** 9 — đây là số liệu thật đầu tiên của hệ thống trên platform; reviewer sẽ hỏi đúng những con số này, và khoảng trống "chưa nhánh nào submit được" phải được nói rõ chứ không giấu.

## 2026-11-08T03:54:34Z | methodology | score: 8

**Decision:** Đổi cận dưới của `WINDOW_DAYS` từ `(1, 252)` sang `(2, 252)` — **đề xuất, chưa thực thi**.

**Alternatives considered:**
- Sửa ở `MatrixBinary`/`MatrixUnary` riêng biệt → 2 hằng số thay vì 1, lệch với nguyên tắc "một hằng số cho cả nhóm".
- Chặn `d == 1` trong `IntegerSampler.sample` → đụng vào sampler dùng chung cho `lag`, `rettype`, `k` (những tham số mà 1 là hợp lệ).
- Đổi cận dưới `WINDOW_DAYS` → 1 chỗ, đúng phạm vi: `WINDOW_DAYS` chỉ dùng cho window của `ts_*`.

**Rationale:** Platform trả lỗi `Got invalid value "1" for attribute "lookback", should be greater than 1` cho alpha `ts_corr(..., 1)`. `WINDOW_DAYS = (1, 252)` cho phép đúng giá trị bị từ chối, và với `distribution="balanced"` bucket đầu là `1-5` nên `d=1` **có xác suất khác 0**. Kết quả: 1/10 payload chết ở bước POST (`simulation_error`, không có alpha_id) — tốn 1 slot ~8 phút.

**Impact on reported results:** Sửa này làm tỷ lệ `simulation_error` giảm từ 1/10 xuống 0 (theo lý thuyết). Nó **không** đổi bất kỳ con số báo cáo nào của run hiện tại vì run này chưa có alpha nào submit. Cần smoke test lần 2 để xác nhận `d=1` không còn xuất hiện.

**Lưu ý (không sửa, để user quyết):** đây là thay đổi **scientific** — nó thu hẹp không gian mẫu của window từ 252 giá trị xuống 251. Theo Rule 04, thay đổi này cần được user đồng ý trước khi thực thi.

**Sentiment:** 8 — root cause rõ ràng, fix một dòng, nhưng nó đụng vào phân phối của biến tham số nên cần người có quyền quyết định.

## 2026-11-08T10:59:00Z | methodology | score: 7

**Decision:** Sửa `MatrixBinary.WINDOW_DAYS` và `MatrixUnary.WINDOW_DAYS` từ `(1, 252)` → `(3, 252)`.

**Alternatives considered:**
- Track lại, không sửa ngay
- Sửa thành `(2, 252)` (minimal fix)

**Rationale:** Platform cấm `lookback <= 1` → nên minimum phải ≥ 2. Chọn 3 vì: (a) dùng ít nhất 3 điểm để fit meaningful trend; (b) margin chắc chắn; (c) smoke test gặp lỗi 1/10 payload vì sampling đạo hàm bucket `(1-5)` có xác suất nonzero.

**Impact on reported results:** Thu hẹp không gian mẫu window từ `{1,2,...,252}` xuống `{3,4,...,252}`. Số lượng alpha sẽ khác nếu so sánh trực tiếp, nhưng distribution của window vẫn balanced. Baseline (2,3 payload cũ với window=1) không thể tái tạo lại — cần re-simulate để có số liệu mới.

**Sentiment:** 7 — fixing real platform constraint, but it does narrow the hyperparameter space legitimately.

## 2026-11-08T04:48:00Z | methodology | score: 9

**Decision:** Ngưỡng `SUBMIT_SHARPE_THRESHOLD = 1.25` (và `REVERSE_SHARPE_THRESHOLD = -1.25`) là **không reachable** bằng random 2-field FASTEXPR ở quy mô batch nhỏ — đo trên 100 alpha thật của account, phân phối sharpe là p50 ≈ −0.01, p90 ≈ 0.73, max 1.43; chỉ **1/100** vượt +1.25 và **5/100** dưới −1.25.

**Alternatives considered:**
- Hạ ngưỡng xuống 0.5 cho stress test → **không làm**: đổi luôn *định nghĩa* của "alpha đủ tốt để submit", nên phần tử nghiệm cũ (kết quả đã report) không còn đọc được bằng cùng một bộ ngưỡng. Đây là thay đổi hành vi khoa học, không phải thay đổi cấu hình.
- Dùng `FIELD_COUNTS = (2,3)` → vẫn không đủ; sharpe của expression random không scale tuyến tính với số field (p90 vẫn < 1).
- Chạy 120 alpha rồi đếm tỉ lệ hit → **đây là cách đúng**: dùng mẫu đủ lớn để *đo* tần suất branch thay vì *ép* nó.

**Rationale:** Số liệu 100-alpha (1% vượt +1.25, 5% dưới −1.25) cho thấy để trigger nhánh submit bằng random search cần O(100–1000) alpha **mỗi lần submit**, tức tốn quota 4/ngày của chính platform. Đây là bằng chứng định lượng cho một kết luận thiết kế: **ngưỡng 1.25 là quá cao cho random search, và ngân sách quota 4/ngày không đủ để kiểm chứng bằng random search**. Cần alpha có sẵn (đã qua sàng lọc) cho nhánh submit.

**Impact on reported results:** Nếu reviewer hỏi "vì sao stress test không thấy nhánh submit", câu trả lời là **phân phối sharpe của random expression**, không phải bug của pipeline. Con số 1–5% là kết quả đo được, đưa vào bảng.

**Sentiment:** 9 — đổi trực tiếp cách hiểu giới hạn của hệ thống và của thiết kế threshold, và là con số có thể cite.

## 2026-11-08T04:49:00Z | methodology | score: 8

**Decision:** Trong stress test phase C, `SUBMIT_DAILY_QUOTA` hạ từ 4 → 2 **chỉ trong file cấu hình của run**, và sẽ **trả lại 4** sau khi chạy.

**Alternatives considered:**
- Sửa vĩnh viễn `SUBMIT_DAILY_QUOTA = 2` trong `main.py` → **không**: `tests/test_submit_smoke.py` assert quota production = 4 (test_quota_blocks_fifth, test_variable_response_times, test_all_policy_drift_403, test_poll_timeout, test_platform_metrics_error fail khi đổi). Hạ quota là thay đổi *số liệu được report*, không phải cấu hình tạm.
- Thêm biến môi trường để override quota → **không làm**: thêm config knob mà không ai yêu cầu (Rule 12), và làm thay đổi hợp đồng của `SubmitQuota.daily` vốn là hằng số production.

**Rationale:** Run stress test là *thí nghiệm*, không phải *trạng thái production*. Hằng số production của quota là 4/ngày — đó là giới hạn thật của BRAIN, không phải tham số tự do. Stress test dùng 2 để ép nhánh `no_quota` xảy ra trong 1 run.

**Impact on reported results:** 5 test fail tạm thời khi quota = 2; đã verify bằng cách chạy lại với quota = 4 → 29/29 pass, nên lỗi là do **cấu hình**, không phải do instrumentation mới. Sau run sẽ khôi phục 4.

**Sentiment:** 8 — chạm vào số liệu report và cần nói rõ với reviewer là số nào là số production.

## 2026-11-08T08:30:00Z | methodology | score: 9

**Decision:** Kết thúc stress-test phase C ở trạng thái **partial coverage** (2/10 nhánh trigger được trên platform thật) thay vì tiếp tục ép các nhánh còn lại bằng cách hạ ngưỡng Sharpe hoặc giả lập HTTP.

**Alternatives considered:**
- Hạ `SUBMIT_SHARPE_THRESHOLD` xuống 0.3 để ép nhánh `submitted` / `no_quota` / `policy_drift` → **không làm**: đổi định nghĩa của "alpha đủ tốt", làm hỏng khả năng đọc lại kết quả đã report, và vi phạm Rule 04 (không đổi ngưỡng ảnh hưởng số liệu mà không nói rõ).
- Dùng mock HTTP server để giả lập 403/429/500 → **không làm**: chỉ chứng minh logic nội bộ, không chứng minh "hoạt động thật trên platform" như yêu cầu.
- Chạy thêm alpha chờ alpha có Sharpe > 1.25 → **không khả thi**: quota platform 4/ngày + tần suất hit 1% ⇒ cần O(100–1000) alpha; 2 run thực tế đã tiêu ~60 alpha mà không hit nhánh nào.
- Chạy tiếp sau khi Persona verification → **bị chặn**: session hết hạn, Persona không xác minh được tự động, và directive của người dùng là dừng ngay để không spam 25 login/ngày.

**Rationale:** Phân phối Sharpe đo được trên 100 alpha (p50 = −0.01, p90 = 0.73, max 1.43; chỉ 1% vượt +1.25) chứng minh các nhánh submit **không thể trigger bằng random 2-field expression trong ngân sách quota**. Việc còn lại không phải "chạy thêm" mà là **thay đổi phương pháp**: dùng candidate expression đã sàng lọc sẵn (Sharpe > 1.25) cho nhánh submit, và dùng alpha có Sharpe < −1.25 cho nhánh reverse. Đây là kết luận thiết kế có giá trị cite hơn là một lần chạy "10/10 xanh".

**Impact on reported results:** Coverage thực nghiệm trên platform = 2/10 nhánh (`sharpe_below_threshold`, `simulation_error`) + 1 nhánh chứng minh bằng hành vi quan sát được (`401 → Persona fail → dừng`). 8 nhánh còn lại được cover bằng mock smoke test (29/29 pass) chứ không phải bằng platform thật. Không có con số report nào của pipeline bị thay đổi bởi run này.

**Sentiment:** 9 — đổi kết luận thiết kế của cả hệ thống: ngưỡng 1.25 không phải ngưỡng kỹ thuật mà là rào cản nghiệm cứu, và ngân sách quota 4/ngày không tương thích với random search.

## 2026-11-08T08:32:00Z | methodology | score: 8

**Decision:** Phân biệt rõ **cross-file duplicate** và **true duplicate** khi đánh giá tính thread-safe của CSV append.

**Alternatives considered:**
- Báo cáo "6 alpha_id trùng giữa `failed_submit.csv` và `submitted_alphas.jsonl`" như một lỗi concurrency → **sai**: hai file này phục vụ hai mục đích khác nhau.
- Báo cáo "0 duplicate" bằng cách chỉ đếm trong từng file riêng → **thiếu sót**: cần kiểm tra overlap chéo để tìu nhánh ghi trùng thật sự.

**Rationale:** `submitted_alphas.jsonl` là **audit log của mọi alpha đã đi tới bước submit** (kể cả alpha bị reject vì Sharpe thấp, và cả các lần không có `alpha_id` do lỗi trước khi sinh alpha), trong khi 5 CSV là **phân hoạch outcome** — mỗi alpha chỉ nằm trong đúng một CSV theo `OUTCOME_CSV_PATH`. Do đó một alpha Sharpe thấp xuất hiện ở cả hai nơi là **hành vi thiết kế**, không phải race condition. Metric đúng là: trong mỗi outcome partition, `alpha_id` phải unique; và `alpha_id` trong `submitted_alphas.jsonl` phải unique.

**Impact on reported results:** Run 1 + Run 2: 6 alpha thật, 6 unique `alpha_id` trong mỗi file, 0 true duplicate. 25 record `alpha_id: null` là các lần thất bại trước khi sinh alpha (429 concurrency limit + Persona halt) — không phải duplicate. Kết luận thread-safety của `_save_results`/`_log` (dùng `self._lock`) là đúng.

**Sentiment:** 8 — người đọc báo cáo sẽ hỏi "sao trùng?", và câu trả lời phải phân biệt audit log với outcome partition — đây là điểm reviewer hay hỏi về thiết kế file output.

## 2026-11-08T08:58:00Z | methodology | score: 7

**Decision:** Phân biệt **session hết hạn (401)** với **bị rate limit (429)** khi chẩn đoán trạng thái session — và dùng probe có backoff để kiểm chứng thay vì suy đoán từ log.

**Alternatives considered:**
- Suy luận "session đã chết" từ việc API không trả dữ liệu → **sai**: 429 `API rate limit exceeded` (rate limit) và 401 (session hết hạn) là hai lỗi hoàn toàn khác nhau, và chúng dẫn tới hai hành vi khác nhau (chờ vs re-login + Persona).
- Gọi `POST /authentication` để thử login lại → **không làm**: tốn 1/25 lượt login/ngày, và directive của người dùng là dừng ngay khi gặp vấn đề session.

**Rationale:** Run 2 kết thúc lúc 14:36 với `[401] session expired — re-login FAILED: persona could not be verified`. Vài giờ sau đó, probe `GET /users/self/alphas` với session cache trả **429 đúng cả 4 lần thử cách nhau 30 s** — **không một lần nào trả 401**. Kết luận: **session cache vẫn hợp lệ**; account đang bị rate limit trên data endpoint (do 2 run stress song song + các probe lặp lại). Đây là bằng chứng quan trọng vì nó cho biết **không cần re-login** ⇒ **không đốt lượt login 25/ngày** ⇒ có thể chạy tiếp ngay khi rate limit hết mà không cần Persona.

**Impact on reported results:** Không đổi con số nào của các run đã report. Nhưng nó thay đổi *kế hoạch hành động*: bước tiếp theo là **chờ rate limit hạ**, không phải xác minh Persona. Persona chỉ cần thiết khi gặp 401 thật.

**Sentiment:** 7 — trạng thái session là thứ quyết định có thể chạy tiếp hay không, và nhầm 429 với 401 sẽ dẫn tới hành động tốn lượt login (vi phạm chính directive an toàn của người dùng).

## 2026-11-08T09:06:00Z | methodology | score: 8

**Decision:** Chẩn đoán session bằng **3 endpoint có vai trò khác nhau** + đọc `exp` của JWT, thay vì dựa vào một request đơn lẻ.

**Alternatives considered:**
- Probe một endpoint duy nhất và kết luận từ status code → **sai**: ở trạng thái này các endpoint **trả code khác nhau cho cùng một session**: `GET /users/self/alphas` → 429, `GET /alphas` → 401, `GET /authentication` → 204, `POST /simulations` → 401.
- Gọi `POST /authentication` ngay để lấy session mới → **không làm**: tốn 1/25 lượt login/ngày mà chưa chắc người dùng đã xác minh Persona.

**Rationale:** Một endpoint bị rate limit có thể **che mất** lỗi auth (429 đến trước 401), nên kết luận "session còn sống" chỉ hợp lệ khi **write endpoint** cũng còn sống. Ở đây `POST /simulations` trả 401 và JWT `exp` đã qua 35 phút ⇒ session thật sự chết, dù `GET /authentication` vẫn 204 (endpoint này chỉ kiểm tra cookie tồn tại, không hợp lệ hạn). Đọc `exp` trực tiếp từ JWT là bằng chứng không phụ thuộc hành vi server.

**Impact on reported results:** Không đổi số liệu các run đã report. Đổi hành động tiếp theo: **cần login mới** (tạo inquiry Persona mới), không phải "chờ rate limit hạ". Inquiry cũ trả 410 nên URL cũ không tái sử dụng được.

**Sentiment:** 8 — đây là loại chẩn đoán mà nếu làm sai sẽ dẫn tới việc chạy tiếp với session chết (mất thời gian chạy 2 h) hoặc đốt lượt login không cần thiết — cả hai đều vi phạm chỉ dẫn của người dùng.

## 2026-11-08T09:07:00Z | methodology | score: 7 | correction

**Correction to the 2026-11-08T08:58:00Z entry:** kết luận "session cache vẫn hợp lệ, chỉ đang bị rate limit" ở entry trên **chỉ đúng một phần** và đã bị bằng chứng mới bác bỏ. Probe mới cho thấy `GET /users/self/alphas` → 429 (rate limit) **che mất** lỗi auth: `POST /simulations` → 401 và JWT `exp` đã qua 35 phút. Sửa lại thành: **session đã chết thật; cần login mới**.

**Lý do ghi correction thay vì sửa entry cũ:** diary là append-only (Rule 14). Một entry sai bị bỏ đi sẽ mất dấu vết suy luận — và chính suy luận sai đó ("429 ⇒ session còn sống") là thứ đáng giữ lại, vì nó là bài học: **một endpoint bị rate limit không đủ để kết luận session còn sống; phải probe write endpoint và đọc `exp` của JWT**.

**Sentiment:** 7 — tự sửa là cần thiết, nhưng giữ lại cả sai lẫn đúng có giá trị hơn là xoá.

## 2026-11-08T09:15:00Z | methodology | score: 9

**Decision:** Ghi nhận nhánh `sharpe_negative` **đã được trigger thật trên platform** — nâng coverage thực nghiệm từ 2/10 lên 3/10.

**Alternatives considered:**
- Tiếp tục chạy run riêng với `ALPHA_COUNT` lớn để tự tìm alpha Sharpe < −1.25 → **không cần**: nhánh đã được trigger bởi run của session song song, và chạy song song lại sẽ tranh ngân sách concurrency (limit 7) của chính account.
- Giả lập bằng mock → **không đạt mục tiêu**: yêu cầu là "hoạt động thật trên platform".

**Rationale:** Alpha `zq3EXvNG` với `sharpe = -3.310` đã đi trọn đường trên platform: `POST /simulations` → 201 → poll COMPLETE → phân loại `sharpe_negative` → ghi vào `failed_submit.csv` với reason *"Sharpe âm (< -1.25) — sai dấu; đã nạp bản reverse vào hàng đợi ưu tiên cho lượt simulate sau"* → **`[POST] reverse -> HTTP 201 location=yes`**. Bằng chứng quan trọng: **bản reverse không chỉ được enqueue, nó đã thực sự được POST lên platform** — đúng hành vi mà nhánh này cần chứng minh. Trước đó, cả 3 run với tổng ~61 alpha đều không có alpha nào dưới −1.25 (min quan sát −0.96), nên nhánh này bị xem là "không trigger được".

**Impact on reported results:** Coverage thực nghiệm trên platform thay đổi từ **2/10 → 3/10** (`sharpe_below_threshold`, `simulation_error`, `sharpe_negative`). Phân phối Sharpe của random expression **không phải là cơ chế duy nhất quyết định hit rate** — mẫu 61 alpha trước đó chỉ là mẫu nhỏ; khi đủ lớn thì vùng Sharpe âm sâu có thể xuất hiện. Nhánh `sharpe_negative` chỉ đòi `sharpe < -1.25`, không đòi alpha "đẹp", nên tần suất hit của nó **cao hơn hẳn** nhánh `submitted` (cần `sharpe > +1.25`).

**Sentiment:** 9 — sửa lại một kết luận đã được viết vào diary ("nhánh này không trigger được"), và bằng chứng cho thấy kết luận đó là do **mẫu chưa đủ lớn**, không phải do nguyên lý. Đây là loại hiệu chỉnh quan trọng vì nó thay đổi kế hoạch kiểm chứng.

## 2026-11-08T09:26:00Z | methodology | score: 9

**Decision:** Ghi nhận **2 nhánh mới** được trigger thật trên platform trong run 4 — `sharpe_negative` và `policy_drift` — nâng coverage thực nghiệm từ 2/10 lên **4/10**.

**Alternatives considered:**
- Chạy run riêng của mình với `ALPHA_COUNT` lớn để tự tìm alpha Sharpe < −1.25 → **không cần**: run của session song song đã trigger cả hai nhánh, và chạy song song lại sẽ tranh ngân sách concurrency (limit 7) của chính account.
- Sửa `_failed_checks` để lấy cả `ERROR` → **không sửa trong lúc này**: nó là thay đổi hành vi khoa học (định nghĩa "check đã fail") và Rule 04 yêu cầu nói rõ trước khi đổi. Đã ghi nhận + báo cáo, để quyết định sửa cho người dùng.

**Rationale:** Cơ chế đáng chú ý: alpha `zq3EXvNG` có **sharpe = −3.310** (sai dấu) ⇒ `sharpe_negative` ⇒ đã **POST bản reverse** lên platform (HTTP 201). Bản reverse đó cho **sharpe = +3.310** — tức **chính cơ chế reverse đã sản sinh ra alpha vượt ngưỡng 1.25**, đi qua check, tới bước submit, và bị BRAIN từ chối bằng **HTTP 403** ⇒ `policy_drift`. Đây là bằng chứng cho thấy **cơ chế reverse không chỉ là lý thuyết**: nó tự tạo ra alpha đủ tốt để đi tới bước submit.

Điểm về mặt khoa học: `npvlwKxM` **pass** toàn bộ check (0 `FAIL`), nhưng 3 check ở trạng thái `ERROR` (`LOW_GLB_AMER_SHARPE`, `LOW_GLB_APAC_SHARPE`, `CLUSTER_TEST`). Theo tài liệu platform chỉ `FAIL` mới chặn submit, nên check-step đánh giá đúng là submit được; 403 sau đó mới là phán quyết cuối. Vì vậy **`policy_drift` là phân loại đúng** — nhưng cơ chế chẩn đoán (tên check) bị mù.

**Impact on reported results:** Coverage thực nghiệm trên platform: **4/10** — `sharpe_below_threshold`, `simulation_error`, `sharpe_negative`, `policy_drift`. Phân phối Sharpe đo trước đó (mẫu ~61 alpha, min −0.96) **đã bị bác bỏ như một kết luận về quy luật** — nó chỉ là mẫu chưa đủ lớn. Đặc biệt: **cơ chế reverse làm tăng tỉ lệ hit nhánh submit** (sinh ra alpha có sharpe dương lớn từ alpha âm), nên chiến lược hiệu quả hơn random search thuần.

**Sentiment:** 9 — thay đổi cả kết luận về phân phối lẫn chiến lược kiểm chứng; cho thấy giá trị của việc chạy thật thay vì chỉ mô phỏng.

## 2026-11-08T09:45:00Z | methodology | score: 8

**Decision:** Bổ sung **số liệu run-summary chính thức** của run 4 (lấy từ `run_stress_test_4.log`, bản gốc còn nguyên) để chốt số liệu thay vì dựng lại từ trace đã bị xoá.

**Alternatives considered:**
- Dùng trace dựng lại (thiếu phần summary) → **không đủ**: `_print_run_summary` chứa các số mà trace không có (số alpha xử lý, quota dùng hôm nay, số re-login, số 429, số duplicate).
- Chỉ dùng trace → **thiếu** chỉ số quota/re-login/duplicate mà checklist của người dùng yêu cầu.

**Rationale:** Run 4 xử lý **4 alpha**: `sharpe_below_threshold` 2, `policy_drift` 1, `sharpe_negative` 1; **1 alpha > 1.25**, **1 alpha < −1.25**; quota dùng **0/4** (còn 4); **re-login 0** (401 seen: 0); **persona failed: False**; **429: 0**; **duplicate alphas: 0**. Run này chạy hoàn toàn sạch — không một lần 429 hay 401 — vì lúc đó không còn run nào khác tranh concurrency. Điểm đáng chú ý về mặt khoa học: **tỉ lệ hit `sharpe_negative` trong run này là 1/4 = 25%**, cao hơn nhiều so với tỉ lệ 5% đo trên mẫu 100 alpha lịch sử — vì run này có bật **cơ chế reverse**, nên mỗi alpha sai dấu lại sinh thêm một alpha dương, và alpha dương đó lại được ưu tiên simulate.

**Impact on reported results:** Chốt coverage thực nghiệm = **4/10 nhánh**. Số liệu quota/re-login/duplicate của run 4 được xác nhận bằng summary chính thức thay vì suy đoán. Bằng chứng đầy đủ lưu ở `/tmp/stress_test_evidence/run4/` (`main.log` = bản gốc, `submitprobe.log` = raw body 403, `checkprobe.log` = raw check).

**Sentiment:** 8 — số liệu chính thức thay cho bản dựng lại; và tỉ lệ hit 25% là một con số có thể cite, cho thấy cơ chế reverse làm thay đổi hiệu quả tìm kiếm.

## 2026-11-08T15:20:42Z | methodology | score: 6

**Decision:** Tiêu chí "dead code = không có call site nào" (theo cả source lẫn `getattr` dispatch), và giữ lại 3 method có call site bằng 0 nhưng là API sống.

**Alternatives considered:**
- Xóa mọi thứ không có call site trực tiếp — bỏ, vì 84 operator builder method được tra cứu động qua `builders={...}` trong chính file đó; AST scanner báo "unused" là false positive.
- Xóa luôn `BrainAPI.settings()`, `BrainAPI.combinations()`, `BrainData.summary()` — bỏ, vì chúng đọc `OPTIONS /simulations` còn sống và đã được `Docs/platform/catalog/data-description.md` tài liệu hoá; xóa sẽ mất capability, không phải dead code.
- Xóa `SubmitQuota.has_quota()` vì `reserve()` là gate duy nhất — chấp nhận, vì nó chỉ là read-only convenience trùng logic, còn `settings`/`combinations`/`summary` là capability.

**Rationale:** Một lượt refactor "tổ chức lại" không nên lấy đi khả năng. Tiêu chí phân biệt: *dead* = không ai gọi **và** không mang capability mới; *live API* = không ai gọi **nhưng** là đường truy cập platform còn sống. Phần tử "không ai gọi" cho `get_token` (đọc cookie `t` — `requests` tự gửi cookie) và `eligible_positions` (lọc trùng lúc fetch, xem `Diary/methodology.md` về `fetch_scope` lọc trước).

**Impact on reported results:** Không có. Cả 5 mục xóa đều là dead code theo định nghĩa trên; 3 method được giữ lại là capability, không ảnh hưởng số liệu nào. Việc xác nhận "không đổi behavior" dựa vào golden snapshot 20 profile (`replicate` + `simulation_payload` khớp bit-exact) và 73/73 test.

**Sentiment:** 6 — tiêu chí dead-code tự nhiên nhưng cần nêu rõ để reviewer không hỏi vì sao giữ lại 3 method.

## 2026-11-08T16:05:45Z | methodology | score: 7

**Decision:** `Functions/constants.py` giữ **mọi hằng số module-level** của dự án; `main.py` giữ knob của một lần chạy; hằng số class-level (`ExpressionBuilder.PLATFORM_OPERATOR_LIMIT`, `MatrixBinary.WINDOW_DAYS`, `Group.BUCKET_MIN_RANGE`…) vẫn nằm trong class.

**Alternatives considered:**
- Gom cả hằng số class-level — bị loại: 41 hằng số, đọc bằng `Class.NAME`; gom đi sẽ phá ánh xạ 1:1 giữa hằng số và operator family, và làm file hằng số ~600 dòng không có chủ đề.
- Gom cả knob của `main.py` — bị loại (user chọn phương án chỉ module-level): knob đổi *kết quả của một run*, người dùng sửa ở đầu `main.py`; đưa vào file hằng số làm xa chỗ sửa duy nhất của một lần chạy.
- Giữ `Functions/submit/config.py` làm alias — bị loại (user chọn xoá): hai nơi chứa cùng một hằng số là đúng cái "phân tán" cần dẹp.

**Rationale:** Ranh giới là *hằng số nào mô tả tính chất của dự án* (đường dẫn, ngưỡng nền tảng, quota, schema, prompt) — những thứ đọc lúc gọi qua `const.NAME` nên test monkeypatch được một giá trị và mọi nơi thấy cùng giá trị đó. Hằng số class-level là *tham số của một họ operator* và đã có cơ chế riêng (`Class.NAME`); giữ chúng ở class giữ được tính tự chứa của class.

**Impact on reported results:** Không có. Kiểm chứng bằng ba lớp: (1) 73/73 pytest pass; (2) dump giá trị 85 hằng số trước/sau — 85/85 giống hệt, chỉ thêm `REPO_ROOT` và `STATE_DIR` (path `.brain` trước đây viết inline trong `login.py`); (3) golden snapshot của các output tất định (bucket của 13 operator, arg_names, parse/render của description, tokenize + AST signature của 5 expression) — khớp bit-exact.

**Sentiment:** 7 — ảnh hưởng tới cách reviewer tìm knob, nhưng không đổi một con số báo cáo nào.

## 2026-11-08T16:12:42Z | methodology | score: 5

**Decision:** Trong `main.py`, ranh giới display/logic là: **hàm display không trả về giá trị nghiệp vụ và chỉ gọi `print`/`pbar.write`; hàm logic không in gì và trả về kết quả**. `main()` giữ đúng 9 bước đánh số của luồng chạy cũ và là nơi duy nhất quyết định nhánh `return`.

**Alternatives considered:**
- Gom luôn các hàm `_display_*` vào `Functions/display/display.py` — bị loại: user yêu cầu "lần refactor này chỉ edit trong @main.py".
- Tách `main()` thành nhiều step-function (`_step1_catalog()`, `_step2_session()`…) — bị loại: tăng số tầng gián tiếp mà không thu được gì; các bước đã có biến trung gian rõ ràng.

**Rationale:** Luồng chạy có 9 bước với 4 nhánh `return` sớm (login fail, thiếu operator table, cache thiếu, không có session). Giữ các nhánh đó trong `main()` đảm bảo "không có gì chạy tiếp" vẫn quyết định ở một chỗ, còn hàm bên dưới chỉ là phép tính thuần.

**Impact on reported results:** Không có. Kiểm chứng: 73/73 pytest pass, `main.py` import sạch, và thứ tự thao tác `pbar.update(1)` → `pbar.set_description` → `pbar.write` được giữ nguyên để output từng alpha giống hệt bản cũ.

**Sentiment:** 5 — breadcrumb thủ tục, không ảnh hưởng số liệu.

## 2026-11-08T16:28:51Z | methodology | score: 7

**Decision:** Agent chỉ được đọc git; mọi git write (`commit`, `add`, `reset`, `push`, `branch`, `merge`, `stash`, `config`…) cần user yêu cầu tường minh trong hội thoại. Đóng gói thành Rule 17 (`alwaysApply: true`), đặt trong thang precedence ở vị trí 5 (trên Logging).

**Alternatives considered:**
- Chỉ cấm `git commit` — bị loại: `reset`, `push`, `branch`, `stash` cũng thay đổi lịch sử hoặc working tree; cấm hẹp sẽ bị lách.
- Nhúng vào Rule 12 (do-only-what-asked) — bị loại: Rule 12 nói về phạm vi *code*; git write là hành động *lên repo*, cần quy tắc riêng để nổi bật và để kiểm tra được.
- Cho phép commit tự động khi test pass — bị loại: commit là một tuyên bố về trạng thái repo; trong repo đi kèm paper, việc đóng gói thuộc quyền quyết định của người nghiên cứu.

**Rationale:** Working tree là nguồn sự thật của một codebase nghiên cứu; commit tạo ra một claim về những gì đã chạy và cho ra, claim đó thuộc về người dùng. Agent có nghĩa vụ báo cáo file đã sửa (dirty tree) và dừng lại ở đó.

**Impact on reported results:** Không ảnh hưởng số liệu nào; ảnh hưởng quy trình — 2 commit gần nhất trong lịch sử do agent tạo cần user quyết định có gỡ hay giữ.

**Sentiment:** 7 — thay đổi quy trình làm việc, reviewer/người dùng sẽ hỏi vì sao agent không được commit.

## 2026-11-08T18:16:22Z | methodology | score: 8

**Decision:** Mọi lần refactor `main.py` phải kèm **một lượt chạy offline end-to-end** (`LOGIN_ALLOW=False`), không chỉ `pytest`. Lượt offline này dùng chính `main()` với `config["LOGIN_ALLOW"]=False`, `ALPHA_COUNT` nhỏ, `BRAIN_RESULTS_DIR` trỏ ra ngoài repo để không bẩn `results/` thật.

**Alternatives considered:**
- Chỉ chạy `pytest` — bị loại: 73/73 pass trong khi pipeline sinh alpha crash (`AttributeError`); test suite không chạm nhánh `readable.RESERVED`.
- Test end-to-end trong `tests/` — bị loại: cần `ProcessPoolExecutor` + Ollama + cache 41 scope, chậm và phụ thuộc đĩa; làm lượt chạy tay trước khi commit, không làm test tự động.
- Chạy online — bị loại: tốn quota submit và login budget của platform.

**Rationale:** `pytest` chứng minh *logic phân loại* đúng; lượt offline chứng minh *đường đi thực sự chạy được*. Hai loại bằng chứng khác nhau, không thay thế được. Đặc biệt sau một refactor hình thức (gom hàm, đổi tên, gom hằng số) thì "không đổi behavior" chỉ được chứng minh bằng việc chạy thật.

**Impact on reported results:** Không đổi con số nào, nhưng lượt offline đã phát hiện và sửa 1 lỗi chặn toàn bộ pipeline (`readable.RESERVED` → `const.RESERVED`). Trước khi sửa, mọi run online lẫn offline đều crash ở bước sinh alpha đầu tiên.

**Sentiment:** 8 — đổi tiêu chuẩn "đã verify" của cả dự án: giờ "73/73 pass" không đủ, phải có lượt chạy offline.

## 2026-11-08T18:34:58Z | methodology | score: 9

**Decision:** Claim "refactor không đổi behavior" phải kèm **differential test giữa 2 cây git** (pre-refactor commit vs working tree), với 4 lớp kiểm chứng: (1) offline branch end-to-end, (2) ma trận nhánh early-return, (3) online branch với payload dispatcher bị record, (4) đối chiếu giá trị mọi hằng số đã di chuyển.

**Alternatives considered:**
- Chỉ `pytest` — bị loại: 73/73 pass không đảm bảo `main()` còn chạy đúng đường (chính lần trước `readable.RESERVED` crash là bằng chứng).
- Chỉ đọc diff/code review — bị loại: chứng minh *hình thức* tương đương, không chứng minh *thứ tự thực thi* tương đương; refactor dạng "gom hàm + đổi tên tham số + đưa knob vào dict" rất dễ lệch 1 nhánh `if`.
- Chỉ test offline — bị loại: nhánh submit (`dispatcher.enqueue`) là nơi payload được dựng, và đó mới là phần dễ sai nhất sau refactor.
- Chạy online thật — bị loại: tốn quota submit + login budget của platform; thay bằng recorder (fake dispatcher ghi lại payload) — so sánh được *nội dung payload* mà không chạm platform.

**Rationale:** Mỗi lớp kiểm chứng bắt một loại sai lệch khác nhau. (1) bắt lệch về *nội dung sinh ra*; (2) bắt lệch về *điều kiện rẽ nhánh*; (3) bắt lệch về *payload gửi đi*; (4) bắt lệch về *hằng số bị gom sai giá trị*. Không lớp nào thay được lớp khác. Ba nguồn phi tính định (LLM, entropy, process pool) là điều kiện tiên quyết — không có chúng thì diff chỉ toàn nhiễu.

**Impact on reported results:** Không đổi con số nào — và đó chính là kết quả: **0 sai lệch** trên cả 4 lớp. Baseline được chốt là `d84235e` (trước đợt gom hằng số + gom class), không phải `1da480c`, vì `10a9392` đã chứa bản refactor hiện tại.

**Sentiment:** 9 — đây là tiêu chuẩn chứng minh duy nhất chấp nhận được cho claim "không đổi behavior"; đặt nó thành quy trình mặc định cho mọi refactor sau.

## 2026-11-08T18:44:24Z | methodology | score: 8

**Decision:** Thêm `pytest-cov` vào dev group và coi **coverage là báo cáo bắt buộc** của mỗi lần refactor, không phải metric tùy chọn. Ngưỡng chấp nhận cho một refactor hình thức: file vừa sửa phải có test chạm tới, hoặc phải có differential test 2 cây (như lượt trước) làm bằng chứng thay thế.

**Alternatives considered:**
- Chỉ báo "73/73 pass" — bị loại: đo thực nghiệm cho thấy suite **không** bắt được lỗi chặn toàn bộ pipeline.
- Coverage gate cứng trong CI (fail dưới ngưỡng) — bị loại: phần lớn codebase là pipeline sinh alpha cần Ollama + cache 41 scope, đạt ngưỡng cao là bất khả thi và sẽ tạo áp lực viết test vô nghĩa chỉ để lên số.
- Bỏ qua coverage, chỉ dựa vào lượt chạy offline tay — bị loại: lượt offline bắt được lỗi, nhưng nó tốn thời gian và không chạy trong CI nên không chặn được commit sai.

**Rationale:** Coverage không nói "logic đúng", nhưng nó nói **"phần nào không được bảo vệ"** — đây là thông tin quyết định có nên viết test cho file vừa sửa. Với `main.py` (572 dòng, vừa refactor 2 lần) coverage = 0% ⇒ bắt buộc có bằng chứng thay thế, và bằng chứng thay thế đã có (differential test 2 cây, 4 lớp, 0 sai lệch).

**Impact on reported results:** Không đổi con số nào. Đã thay `.gitignore` để `.coverage` không lọt vào repo. Đề xuất tiếp: `tests/test_main.py` cho `RunDisplay`/`RunLogic` để đóng gap 0% của `main.py`.

**Sentiment:** 8 — đặt được tiêu chuẩn đo cho mọi refactor sau; ngưỡng cụ thể và khả thi, không lạc hướng vào metric.

## 2026-11-08T19:49:33Z | methodology | score: 8

**Decision:** Chuẩn chứng minh cho một file được "test đủ" là **mutation score**, không phải coverage. Mục tiêu đặt ra cho `main.py`: mọi mutation trên các dòng quyết định hành vi phải bị ít nhất một test bắt (22/22 đạt được sau 2 vòng).

**Alternatives considered:**
- Chỉ đo coverage — bị loại: coverage cao không bảo đảm assertion có sức bắt (một test assert `assert True` vẫn tính vào coverage).
- Chỉ đọc test để cảm nhận độ bao phủ — bị loại: 2 mutation sống sót đã chứng minh cảm nhận sai.
- Snapshot/golden file của toàn bộ stdout — bị loại: đã thử ở lượt trước và thấy thứ tự in không ổn định (`as_completed` duyệt `set`); golden file sẽ flaky.

**Rationale:** Coverage trả lời "dòng nào chưa chạy", mutation trả lời "hành vi nào chưa được bảo vệ" — đây mới là câu hỏi của reviewer. Với `main.py` (điều phối 9 bước, 3 nhánh early-return, 2 nhánh offline/online) mutation score là đại lượng đúng. Chi phí: 22 lần chạy suite × 38 s ≈ 15 phút — chấp nhận được vì chạy 1 lần sau mỗi đợt refactor, không chạy mỗi commit.

**Impact on reported results:** Không đổi con số nào. Đã thay đổi `main.py` (thêm `overrides`) — đây là **thay đổi API của `main()`**, không đổi hành vi: `main()` không có tham số vẫn chạy đúng như trước (đã xác minh lại bằng differential test 2 cây ở lượt trước, và bằng mutation sweep ở lượt này).

**Sentiment:** 8 — đặt được tiêu chuẩn đo có thể lặp lại cho mọi file quan trọng sau này; gap còn lại đã được ghi nhận rõ (`Functions/generation/**` và `Functions/catalog/**` vẫn 0%).

## 2026-11-09T13:49:08Z | methodology | score: 8

**Decision:** Chạy online test với `ALPHA_COUNT=30` (scope GLB_1_TOPDIV3000, FIELD_COUNTS=(2,)) và đánh giá kết quả bằng 4 tiêu chí: (1) tính đúng đắn của pipeline (POST → poll → measure → check → store), (2) nhánh reverse có kích hoạt đúng, (3) tính nhất quán giữa trace / CSV / JSON per-alpha, (4) không mất quota nhầm.

**Alternatives considered:**
- Chạy `ALPHA_COUNT=30` với `LOGIN_ALLOW=False` — bỏ qua, không chạm được nhánh submit/ reverse, tức phần quan trọng nhất của online path.
- Test với `ALPHA_COUNT` nhỏ hơn (3–5) — bỏ qua, không đủ để quan sát hành vi refill của 3 slot và nhánh reverse (cần ít nhất 1 alpha có sharpe < -1.0).
- Sửa luôn lỗi tìm được trong lúc chạy — bỏ qua, theo Rule 12 (chỉ làm đúng việc được yêu cầu: test online).

**Rationale:** Run online là kiểm chứng end-to-end duy nhất cho toàn bộ dispatcher (3 slot, priority queue, registry, quota, session guard). 30 alpha tạo đủ workload để cả 3 slot chạy đồng thời và đủ để một alpha rơi vào nhánh `sharpe < -1.0` → reverse (ngưỡng `REVERSE_SHARPE_THRESHOLD = -1.0`).

**Impact on reported results:** Run cho kết quả 31 alpha được xử lý (30 original + 1 reverse), 0 submit, quota 0/4. **Phát hiện 1 lỗi thật**: alpha `LLMv3vp2` (reverse, sharpe **+1.70**) bị ghi vào `submitable.csv` với `outcome=submit_error` và reason `Expecting value: line 1 column 1 (char 0)` — root cause: `GET /alphas/{id}/check` trả **HTTP 200 với body rỗng** (len 0, không Content-Type) ngay sau khi alpha vừa được tạo; `BrainAPI.check_submission` gọi `r.json()` không có guard → JSONDecodeError. Đây là **system error của platform**, không phải lỗi của alpha: alpha đó pass `LOW_SHARPE` (1.7), chỉ fail `LOW_FITNESS` / `LOW_GLB_EMEA_SHARPE` / `PROD_CORRELATION` khi poll lại vài giây sau. Lỗi nằm ở `Functions/submit/brain_api.py:233` (`body = r.json()` trong `check_submission`), không nằm ở code sau refactor. **Chưa sửa** — cần user quyết định.

**Sentiment:** 8 — là lần đầu tiên online path chạy hết 30 alpha và lộ ra một lỗi JSON-decode thật mà toàn bộ 137 unit test không thể bắt (vì không có test nào chạm `BrainAPI.check_submission` với body rỗng).

## 2026-11-09T16:06:54Z | methodology | score: 9

**Decision:** Sửa 4 điểm trong submit pipeline sau khi phân tích sâu hành vi thật của platform BRAIN (đo bằng API call trực tiếp, không đoán):

1. **`GET /alphas/{id}/check` trả body RỖNG** (HTTP 200, `Content-Length: 0`, header `Retry-After: 1`) ngay sau khi alpha được tạo; body đầy đủ đến vài giây sau. Client phải chờ `Retry-After` rồi hỏi lại — đúng như reference `ace_lib.get_check_submission` (vòng `while True` + `time.sleep(Retry-After)`). Đặt `SUBMIT_CHECK_RETRY_ATTEMPTS = 12`, `SUBMIT_CHECK_RETRY_WAIT_SECONDS = 5`.
2. **Body không có check** (`{"is": {}}`) = "platform chưa phán xét" → `submittable: None` (system error), KHÔNG phải pass. Reference đọc cùng shape: `result.json().get("is", 0) == 0` → "cant check".
3. **Exception sau khi đo** giữ lại metrics đã đo: `item["metrics"]` được gắn ngay sau `fetch_alpha`, và `save_failure(..., metrics=...)` ghi số thật vào CSV thay vì cột rỗng.
4. **403 do check chuyển PENDING→FAIL** = lỗi của ALPHA (`check_failed`), không phải `policy_drift`. `_pending_at_check_time(check)` lưu tập check đang PENDING lúc hỏi; nếu 403 nêu đúng tên đó → `check_failed`.

**Alternatives considered:**
- **Gate PENDING (không submit khi còn check PENDING)** — **đã thử rồi BỎ**. Đo trên 31 alpha thật: **mọi alpha đều có `PROD_CORRELATION` / `SELF_CORRELATION` ở trạng thái PENDING**, và chúng vẫn PENDING sau hàng giờ. Gate này sẽ chặn **100%** alpha → pipeline chết hoàn toàn. Platform mới là thẩm quyền của quyết định submit; client chỉ đọc để **phân loại** verdict, không tự quyết.
- **Sửa `_run_slot` để bắt exception của từng slot** — bỏ qua, ngoài phạm vi lỗi đã chứng minh.
- **Thêm `alpha_id` vào dòng `[POST]`** — không làm được: POST chưa biết alpha_id (chỉ có progress_url). Dùng `sim=<simulation_id>` thay thế, lấy từ segment cuối của progress_url.
- **Thêm timestamp vào trace** — làm, vì 3 slot ghi đồng thời và thứ tự dòng KHÔNG phải thứ tự alpha.

**Rationale:** Mỗi sửa đổi đều dựa trên **đo đạc thật trên platform**, không phải suy đoán: body rỗng + `Retry-After` đo bằng `curl` trực tiếp; `PENDING` vẫn còn sau hàng giờ đo bằng cách quét 31 alpha; hành vi reference đọc trực tiếp từ `Docs/ACE_API__Gold_/ace_lib.py:681-693`.

**Impact on reported results:**
- Run trước: alpha `LLMv3vp2` (reverse, sharpe **+1.70**) bị ghi vào `submitable.csv` với `sharpe` **rỗng** → báo cáo nói alpha đó không có số nào, trong khi đó là alpha **tốt nhất của cả run**. Sau sửa: giữ sharpe + phân loại đúng.
- Run trước: 1 alpha vào file sai (`submit_error` thay vì verdict thật). Sau sửa: verdict thật (`check_failed` vì `LOW_FITNESS` FAIL).
- Trace trước: 93 dòng, không nối được POST↔POLL, không timestamp. Sau sửa: mỗi dòng có timestamp UTC + `sim=<id>` → nối được 1-1.

**Sentiment:** 9 — ảnh hưởng trực tiếp số liệu báo cáo (một alpha có sharpe +1.70 bị ghi là không có số), và đã ngăn được một thay đổi sai (gate PENDING) bằng đo đạc thay vì suy đoán.

## 2026-11-09T17:43:21Z | methodology | score: 8

**Decision:** Với 3 slot chạy song song, **trace dùng `sim=<simulation_id>` làm khóa nối**, không dùng `alpha_id` — vì dòng `[POST]` được ghi *trước khi* alpha_id tồn tại (alpha_id chỉ biết sau khi poll xong). Mỗi dòng trace mang timestamp UTC ISO-8601.

**Alternatives considered:**
- **Ghi `alpha_id` ở dòng POST** — không làm được (chưa có id tại thời điểm POST). Đã loại.
- **Ghi thứ tự dòng làm thứ tự alpha** — sai: 3 thread ghi đồng thời, thứ tự file KHÔNG phải thứ tự alpha.
- **Ghi `alpha_id` ở dòng outcome** — đã làm, nhưng chỉ giúp khi đã biết alpha; `sim=` giúp nối từ đầu.

**Rationale:** `simulation_id` lấy từ segment cuối của `progress_url` (`.../simulations/<id>`), có sẵn ngay trong response 201. Kết hợp timestamp → trace tự nối được chuỗi POST→POLL→verdict cho từng alpha, kể cả khi 3 slot xen kẽ.

**Impact on reported results:** Trace run trước (93 dòng) không nối được: `[POST] reverse` bị đọc nhầm là không có output. Trace run này: mỗi alpha có 1 chuỗi đầy đủ; verify bằng cách `sim=` của `[POLL]` luôn khớp `sim=` của `[POST]` trước đó. Không đổi con số alpha nào — trace là công cụ kiểm chứng, không phải đầu vào của phép tính.

**Sentiment:** 8 — biến log không kiểm chứng được thành log kiểm chứng được; người đọc trace không còn phải đoán.

## 2026-11-09T18:00:57Z | methodology | score: 8

**Decision:** Cột `expression` của 5 file CSV kết quả ghi **FASTEXPR một dòng** của alpha đã đo — với original là `profile["expression"]`, với reverse là `reverse(<expression>)`. Bản readable (comment + assignment) không nằm trong CSV nữa; nó nằm ở `results/alphas/<alpha_id>.json` (bản `regular.code` mà platform lưu) và ở payload gửi đi.

**Alternatives considered:**
- **Giữ bản readable trong CSV, nén lại 1 dòng** — loại: dài ~1400 ký tự dính comment vào code, đọc như rác; và cột này là **output của LLM**, không tái lập được (không có LLM thì không dựng lại được), trong khi FASTEXPR thì `replicate()` dựng lại được từ profile.
- **Ghi cả hai vào 2 cột** — loại: đổi schema của file mà 5 file phải đọc chung (`main.run_summary` đọc chung, `conftest.read_rows` đọc chung).
- **Giữ nguyên, chỉ ép 1 dòng** — loại: cột vẫn mang hai nghĩa khác nhau (raw ở original, readable ở reverse), tức so sánh giữa các dòng là so sánh hai thứ không cùng loại.

**Rationale:** Một record CSV phải là **một dòng vật lý**. Bản readable có sẵn newline → 1 alpha chiếm 29 dòng, mọi công cụ đọc theo dòng (grep, awk, diff, `wc -l`) đếm mảnh vỡ. Sửa ở tầng lưu trữ (`_one_line` trong `result_store`) nên áp dụng cho cả 5 file và cho cả `reason` (body lỗi HTTP có thể chứa newline). Với reverse, `reverse(<expression>)` đúng là FASTEXPR của alpha bị đảo: `explain_reversed` verify expansion phải có AST của `reverse(expression)`, và `description.build_reversed_payload` cũng dùng đúng lệnh `reverse({expression})` — nên cột này khớp với cái mà platform đã nhận.

**Impact on reported results:** Không đổi con số alpha nào. Đổi **nội dung cột `expression`**: dòng reverse nay ghi `reverse(add(...))` thay vì khối readable 25 dòng. Người đọc muốn xem bản readable đầy đủ thì mở `results/alphas/<alpha_id>.json` (đó là bản platform tự lưu) — không mất thông tin.

**Sentiment:** 8 — cột kết quả phải tái lập được và phải đọc được bằng công cụ dòng; một cột chứa text sinh từ LLM là loại artifact không tái lập được.

## 2026-11-09T19:01:43Z | methodology | score: 7

**Decision:** File CSV kết quả được **append, không truncate** — giữ nguyên — nhưng `run summary` chỉ đếm **phần byte mà run hiện tại append** (offset chụp trước khi dispatcher chạy).

**Alternatives considered:**
- **Truncate 5 file CSV lúc đầu mỗi run** — loại: mất dữ liệu của các run trước khi run bị kill giữa chừng, đúng thứ mà thiết kế "append" bảo vệ.
- **Thêm cột `run_id` vào CSV** — loại: đổi schema của 5 file; header chỉ ghi 1 lần nên file cũ không có cột mới → phải viết lại file cũ.
- **Lọc theo `simulated_at` >= giờ bắt đầu run** — loại: alpha được hồi phục sau khi session chết có `simulated_at` của run TRƯỚC → bị đếm thiếu.

**Rationale:** Các dòng của run này **đúng là** các byte mà run này append vào file, nên offset là ranh giới chính xác, không suy đoán. Header được đọc riêng (dòng đầu file) vì vùng đọc bắt đầu giữa file, không có header.

**Impact on reported results:** `alphas processed`, đếm outcome, đếm duplicate và thống kê sharpe trong summary giờ là **của run hiện tại**, không phải của toàn bộ lịch sử. Đo trên dữ liệu thật: file chứa 40 record (30 cũ + 10 mới), summary in `alphas processed : 10`.

**Sentiment:** 7 — file kết quả phải giữ lịch sử (một run bị kill không được xoá dữ liệu), nhưng báo cáo phải nói về run đang chạy; hai yêu cầu này tách bằng offset.

## 2026-11-10T16:12:00Z | methodology | score: 8

**Decision:** Xác nhận bằng đo đạc trực tiếp trên JWT thật: **1 session BRAIN sống đúng 4.0 h** (`exp - iat` của cookie `t` trong `.brain/session.json`; `exp` = 2026-11-09T20:04:31Z, file được ghi lúc 2026-11-09T16:04:31Z → 14399.66 s).

**Alternatives considered:**
- Tin theo giả định "4 giờ" trong docstring `session_guard.py` — rejected: con số này chỉ được dùng để đặt `RELOGIN_THRESHOLD_SECONDS = 1000`; nó không nói được hạn dùng thực tế của token, nên phải đo từ `exp` của chính cookie.
- Đo bằng `check_login()` (`GET /authentication`) — rejected: chỉ trả số giây *còn lại* tại thời điểm gọi, tức là cần biết thời điểm login để suy ra lifetime; JWT `exp` cho cả hai mốc trong một lần đọc.

**Rationale:** Số 4 h là giới hạn cứng của một token; nó quyết định run dài bao lâu thì chết và quyết định có cần cơ chế renew hay không. Đo trực tiếp từ JWT (không suy đoán từ docstring) là cách duy nhất không tốn login — `exp` nằm ngay trong cookie cache.

**Impact on reported results:** Feature email Persona **không** kéo dài hạn token (vẫn 4 h/session). Nó chỉ gỡ điều kiện "phải có người ngồi trước terminal trong 600 s" khi session chết giữa run. Với `SessionGuard.relogin_used` hiện tại (= 1 lần re-login/run), run tối đa đi được **2 chu kỳ session ≈ 8 h**; muốn dài hơn thì phải nới `relogin_used` (đắt: mỗi lần renew tốn 1/25 lượt login/ngày của platform).

**Sentiment:** 8 — quyết định này quyết định luôn kỳ vọng về feature (email = cứu run chứ không phải gia hạn token) và trả lời trực tiếp câu hỏi "4h có đúng không".

## 2026-11-10T16:25:00Z | methodology | score: 9

**Decision:** Trần 8 h của một run là **lựa chọn thiết kế của ta, không phải giới hạn của platform**. Nguồn: cờ `relogin_used` trong `Functions/auth/session_guard.py` (đặt `True` lần đầu, không bao giờ reset) ⇒ guard chỉ re-login **đúng 1 lần/run**. Giới hạn thật của platform là **25 lần đăng nhập/ngày** (và 5 lần/phút). Yêu cầu của người dùng: vòng lặp renew **tiếp tục đến khi đủ `ALPHA_COUNT` alpha**, mỗi lần renew gửi email link persona → cần bỏ trần "1 lần/run" và thay bằng ngân sách theo ngày.

**Alternatives considered:**
- Giữ `relogin_used = 1` và chỉ dựa vào watchdog renew chủ động — rejected: sau một lần 401 khẩn cấp, mọi 401 kế tiếp mà không có renew của watchdog chen vào giữa sẽ kết luận `dead` ⇒ run chết non, dù platform còn 24 lượt login/ngày.
- Bỏ hẳn `SessionGuard` khỏi vòng lặp — rejected: dispatcher dùng `guard.request()` cho mọi HTTP call; thay nó là viết lại tầng session.
- Sửa `Functions/auth/session_guard.py` — không chọn: ràng buộc "chỉ sửa `main.py`". Thay vào đó, `SessionGuard` được **subclass trong `main.py`** để mở lại ngân sách re-login, giữ nguyên file gốc.

**Rationale:** Con số "8 h" suy ra từ `relogin_used`, tức từ *chính sách nội bộ*, không phải từ hạn dùng của token (4 h, đã đo ở entry trước). Một run chỉ cần sống đủ lâu để đủ `ALPHA_COUNT` alpha; với throughput đo được (~0.5 alpha/phút), `ALPHA_COUNT=30` × `FIELD_COUNTS=(2,)` = 30 alpha ≈ 55 phút ⇒ 1 chu kỳ session là đủ ⇒ vòng lặp chỉ quay thêm khi scale lên. Ngân sách: mỗi lần renew tốn **1 lượt login (trong 25/ngày)** + **1 lần xác minh persona của con người** (600 s) ⇒ ngân sách thực sự là *sự hiện diện của người dùng*, không phải số lượng login.

**Impact on reported results:** Không đổi số liệu alpha nào (renew chỉ khôi phục khả năng gọi API). Nhưng nó đổi **độ bao phủ của một run**: với cờ "1 re-login/run" hiện tại, một run có thể mất đuôi (đúng case đã xảy ra: run 30 alpha dừng ở 26/30 vì session hết hạn giữa chừng). Với vòng lặp có ngân sách, run chỉ dừng khi đủ alpha hoặc hết ngân sách 25 lượt/ngày — và phải báo cáo kèm số lần renew đã dùng.

**Sentiment:** 9 — đảo ngược một quyết định kiến trúc đã ghi trong diary (mục "Re-login không giới hạn số lần — rejected"), và làm rõ ranh giới thật giữa hạn dùng token (4 h) và hạn dùng của cơ chế (1 lần/run).

## 2026-11-10T17:07:39Z | methodology | score: 8

**Decision:** Cổng bật/tắt của toàn bộ cơ chế email Persona đọc từ **`os.environ["BRAIN_NOTIFY"]`**, KHÔNG đọc từ `.env` (`load_dotenv`).

**Alternatives considered:**
- `load_dotenv()` rồi đọc `BRAIN_NOTIFY` từ `.env` — rejected: file `.env` của máy đã có sẵn ⇒ feature **bật trong mọi lần chạy test** ⇒ 19 test gọi `main.main()` sẽ gửi email thật và dựng thread ⇒ suite vừa chậm vừa phụ thuộc SMTP/Ollama ngoài.
- Bật theo `config["NOTIFY_ENABLED"]` mặc định `True` — rejected: test cũ không override ⇒ feature bật ⇒ cùng hậu quả.
- Bật theo `config["NOTIFY_ENABLED"]` mặc định `False`, **không** có đường bật từ môi trường — rejected: người dùng phải sửa code mỗi lần chạy online.

**Rationale:** `os.environ` không bị `.env` ghi đè ⇒ trạng thái mặc định của feature là **tắt**, và chỉ được bật **tường minh** (`BRAIN_NOTIFY=1 uv run python main.py`). Đây là điều kiện đủ để giữ 156 test cũ xanh mà không sửa một dòng test nào: 19 test gọi `main.main()` không có override nào ⇒ feature tắt ⇒ không thread, không file log, không SMTP, không Ollama ⇒ hành vi **y hệt trước refactor**.

**Impact on reported results:** Không đổi số liệu alpha nào. Nó đổi **tiền đề của mọi kết luận về regression**: một test đỏ sau khi thêm feature phải được đọc là "thiết kế feature sai", **không phải** "test cũ cần cập nhật". Điều này làm tài liệu hóa được trạng thái "trước/sau" một cách khách quan.

**Sentiment:** 8 — chốt chặn regression bằng **cơ chế bật/tắt**, không bằng sửa test; sửa test cũ để feature chạy được là dấu hiệu thiết kế sai và làm mất giá trị của baseline 156 test.

## 2026-11-10T18:22:03Z | methodology | score: 9

**Decision:** Ngưỡng **gia hạn chủ động = `expiry < 1000 s`** (=`const.RELOGIN_THRESHOLD_SECONDS`), **cooldown 1800 s**, **dừng sau 3 lần fail liên tiếp** — và ở nhánh renew chủ động, một persona không được xác minh **không** dừng run (giữ session cũ, thử lại sau cooldown); ở nhánh 401, persona không được xác minh **dừng run** sau **đúng 1 lần**.

**Alternatives considered:**
- Dừng run ở cả hai nhánh khi persona timeout — rejected: ở nhánh renew, session của run **vẫn còn sống**; dừng run ở đó nghĩa là một người không bấm link trong 600 s giết cả run, đúng cái sự cố mà cơ chế này sinh ra để chữa.
- Cho phép retry persona ở nhánh 401 — rejected: mỗi lần retry là **1 lượt login thật** trong 25/ngày; người dùng chốt "1 lần duy nhất".
- Cooldown ngắn hơn 1800 s — rejected: 5 lần login/phút của platform ⇒ cooldown phải >> 60 s; 1800 s = 30 phút là độ trễ chấp nhận được cho một session 4 h.
- Sửa `Functions/auth/session_guard.py` để có sẵn multi-relogin — không chọn: ràng buộc "chỉ sửa `main.py`"; `BudgetedSessionGuard` subclass trong `main.py` giữ nguyên file gốc.

**Rationale:** Ba con số này là **ba câu hỏi khác nhau**: (1) *khi nào* thì session đáng gia hạn → 1000 s để còn thời gian xác minh persona (600 s) trước khi token chết; (2) *bao lâu* giữa hai lần gia hạn → 1800 s để không vượt trần 5 lần/phút và không spam người dùng; (3) *khi nào* thôi → 3 lần fail liên tiếp, vì 3 lần thất bại liên tiếp nghĩa là vấn đề không phải tạm thời (người không bấm, link sai) ⇒ để watchdog tiếp tục chỉ đốt lượt login của ngày.

**Impact on reported results:** Số liệu alpha **không đổi** (renew chỉ khôi phục khả năng gọi API). Nhưng nó đổi **kỳ vọng về độ dài của một run**: một run giờ có thể sống qua nhiều chu kỳ session 4 h, và phải báo cáo kèm *số lần renew đã dùng / ngân sách 15 lượt*. Ngưỡng dừng chạy là `ALPHA_COUNT × len(FIELD_COUNTS)`, không phải "session hết hạn".

**Sentiment:** 9 — ba ngưỡng được gắn với ba cơ chế khác nhau của platform (hạn dùng token 4 h, trần 5 lần/phút, trần 25 lần/ngày) thay vì là con số bốc thăm; nhánh 401 và nhánh renew cố tình **không** cùng hành vi vì ngữ cảnh rủi ro khác nhau.

## 2026-11-10T18:22:03Z | methodology | score: 8

**Decision:** Email **không** gia hạn token. Nó chỉ gỡ điều kiện "phải có người ngồi trước terminal trong 600 s". Vì vậy mail được gửi **khi link persona xuất hiện**, không phải theo lịch; và mail **tổng kết cuối run** không chứa link.

**Alternatives considered:**
- Gửi mail định kỳ ("session còn 900 s, hãy chuẩn bị") — rejected: link chỉ tồn tại **sau** khi platform trả 401 + `Location`; gửi mail trước khi có link là mail rỗng, và người dùng không làm được gì.
- Nhúng link vào mail tổng kết — rejected: link chết ngay khi persona được xác minh; mail tổng kết là thứ đọc *sau* run ⇒ link đó đã vô dụng.
- Để LLM viết link/số liệu — rejected: LLM là **sinh văn bản**, không phải nguồn sự thật; số liệu và link đến từ template cứng, LLM chỉ viết subject + đoạn mở đầu, và **fail-closed** (subject >120 ký tự hoặc chứa `http`, intro >1500 ký tự hoặc có code fence ⇒ bỏ, dùng template).

**Rationale:** Token sống đúng 4 h (đo từ JWT `exp` = 14399.66 s). Run có thể dài hơn nhiều. Vấn đề duy nhất khiến run chết là **không ai bấm link persona** ⇒ email là đủ. Việc đưa số liệu vào tay LLM là điểm rủi ro thật: một con số sai trong mail là một con số sai trong log của người dùng ⇒ template cứng giữ cho mọi thứ đo được.

**Impact on reported results:** Không đổi số liệu alpha. Nó định nghĩa lại **vai trò của feature**: email là *kênh thông báo*, không phải *kênh gia hạn*. Một reviewer hỏi "email có gia hạn token không" có câu trả lời ngắn và đúng: không, và không cần.

**Sentiment:** 8 — ràng buộc "LLM không bao giờ chạm vào số liệu" là ranh giới đạo đức khoa học nhỏ nhưng quan trọng: nó biến một lỗi model vô hại thành một lỗi model đáng báo cáo.

## 2026-11-11T12:31:28Z | methodology | score: 8

**Decision:** Mọi timestamp mà project **tự ghi** (CSV kết quả, `submit_trace.log`, `login_log.txt`) được ghi ở **UTC+7** (`const.TZ = timezone(timedelta(hours=7))`), một nguồn duy nhất cho cả project. Timestamp do **platform** trả về (`alpha_created_at` = `dateCreated`, múi giờ US/Eastern) giữ nguyên — không bị bóp méo.

**Alternatives considered:**
- Chuyển cả `alpha_created_at` sang UTC+7 — rejected: đó là **ground truth của platform**, và test `test_alpha_created_at_is_not_before_simulated_at` so sánh nó với `simulated_at` để chứng minh alpha không tồn tại trước lúc ta POST. Bóp méo nó làm mất đúng tính chất cần kiểm.
- Sửa riêng từng chỗ ghi timestamp — rejected: 5 nơi (`result_store`, `dispatcher._now`, `quota`, `main.LoginCounter.record`, `main.session_start`) mỗi nơi một timezone ⇒ dễ quên nơi thứ sáu. Một hằng số + `const.TZ` là cách chống quên.
- Để `quota.py` tự dựng `timezone(timedelta(hours=7))` — rejected: hai nguồn cho cùng một timezone là cách chắc chắn chúng lệch nhau sau này; đã gộp về `const.TZ`.

**Rationale:** Người đọc file là người đọc giờ địa phương; UTC ép họ tự cộng 7 mỗi lần. Nhưng ranh giới quan trọng là: **timestamp ta tạo** thuộc về ta (UTC+7), **timestamp platform tạo** thuộc về platform (giữ nguyên). Hai hệ giờ khác nhau vẫn so sánh được vì `datetime` có offset ⇒ chỉ cần `fromisoformat` và so sánh datetime, không so sánh chuỗi.

**Impact on reported results:** Số liệu alpha **không đổi**. Đổi mặt thời gian của mọi file timestamp ⇒ các file của các run cũ (viết ở UTC) và run mới (viết ở UTC+7) **không so sánh được bằng chuỗi**: `2026-11-10T20:00:00+00:00` < `2026-11-11T03:00:00+07:00` theo chuỗi nhưng là **cùng một thời điểm**. Mọi lọc/sắp xếp theo thời gian phải parse thành datetime — đã sửa ở `_session_rows`.

**Sentiment:** 8 — thay đổi nhìn thấy được trên mọi file đầu ra của project, nhưng là thay đổi **hiển thị**, không phải thay đổi **tính toán**; và nó chặn một lỗi thứ tự âm thầm (sort bằng chuỗi trên hai múi giờ).

## 2026-11-11T12:31:28Z.1 | methodology | score: 9

**Decision:** `results/session_alphas.csv` mang thêm cột **`stt`** đánh số từ 1 theo **thứ tự simulate**, và thứ tự đó được định nghĩa bằng `simulated_at` (thời điểm POST `/simulations`), tie-break bằng `alpha_created_at` rồi `alpha_id`. Mỗi CSV nhánh (một file cho mỗi outcome) cũng mang cột `stt` **cùng hệ số** với file gộp.

**Alternatives considered:**
- Sắp xếp theo thứ tự ghi vào file — rejected: 5 file được đọc lần lượt, nên thứ tự là *nhóm theo outcome*, không phải *thứ tự chạy*. Người đọc không biết alpha nào simulate trước.
- Sắp xếp theo `alpha_created_at` (platform) — rejected: thời điểm platform tạo alpha, **không phải** thời điểm ta gửi expression; alpha tạo sau có thể về đầu danh sách vì queue đa slot ⇒ không phản ánh thứ tự simulate.
- Dùng thứ tự file gốc không đánh số — rejected: yêu cầu rõ ràng của user, và `stt` là cách rẻ nhất để "biết cái nào simulate trước cái nào simulate sau".
- Một `stt` riêng cho mỗi file nhánh (đánh số lại từ 1) — rejected: hai hệ số khác nhau trong hai file làm người đọc phải tra cứu chéo; dùng **cùng** `stt` với file gộp ⇒ cắt ngang hai file vẫn tra được.

**Rationale:** Thứ tự thật của một run là thứ tự **ta POST**, không phải thứ tự platform trả kết quả (3 slot chạy song song, kết quả về lệch thứ tự). `simulated_at` là mốc đúng của thứ tự đó. Tie-break cần vì timestamp chỉ có giây và 3 slot có thể POST cùng giây.

**Impact on reported results:** `stt` là **thứ tự hành động**, không phải thứ tự chất lượng — một alpha có sharpe cao có thể có `stt` lớn. File `session_alphas.csv` đổi header (thêm cột `stt` ở đầu) ⇒ mọi script đọc nó bằng `DictReader` theo **tên cột** vẫn chạy; đọc theo **chỉ số** thì phải dịch chỉ số.

**Sentiment:** 9 — cột thứ tự là thứ reviewer hỏi ("alpha nào được thử trước?") và là câu trả lời cho tính lặp lại của thứ tự; nó cũng là thứ làm cho các file nhánh cắt ngang được nhau.

## 2026-11-11T19:18:17Z | methodology | score: 6

**Decision:** Phân loại lỗi run theo **nguồn**, không theo kết quả alpha: `simulation_error` (platform trả `status=ERROR` khi chạy simulation) và `submit_error` (poll timeout — alpha có thể vẫn được tạo, xếp vào `submitable.csv` để thử lại) đều là **lỗi hệ thống**, tách khỏi `sharpe_below_threshold` (alpha thật sự kém).

**Alternatives considered:**
- Gộp mọi alpha không có verdict vào `failed_submit.csv` — bị vì làm mất thông tin rằng 2 alpha trong số đó có thể vẫn đẹp (nên thử lại ngày mai).
- Không ghi lỗi hệ thống vào CSV — bị vì CSV là nguồn đối chiếu duy nhất khi ngoại tuyến; trace log không có đủ cột metrics.

**Rationale:** Quyết định loại alpha là quyết định của nhà đầu tư, nhưng lỗi hạ tầng không phải tín hiệu alpha. Giữ chúng ở nhánh riêng cho phép đo tỉ lệ lỗi hệ thống theo thời gian (4/30 ở run `FIELD_COUNTS=(3,)` so với 0/15 ở run `(2,)`) mà không làm sai lệch thống kê chất lượng alpha.

**Impact on reported results:** Nếu tính tỉ lệ thành công của pipeline là "alpha có verdict / alpha đã tạo", thì run này là 30/30; nếu tính "alpha dùng được", phải loại 2 `submit_error` (có thể hồi sinh) và 2 `simulation_error` (chết vĩnh viễn). Báo cáo nên nêu cả hai.

**Sentiment:** 6 — ảnh hưởng cách đọc tỉ lệ thành công của pipeline, đáng một dòng trong bảng kết quả.

## 2026-11-12T15:39:32Z | methodology | score: 7

**Decision:** Tách lỗi hệ thống theo **bước của pipeline đã đi tới**: `measurement_error` (alpha có id, chưa đọc được metrics, chưa check) khác `submit_error` (đã đọc metrics, đã pass check, chỉ chết ở bước submit). Cả hai cùng nằm ở `submitable.csv` vì đều là lỗi hệ thống, nhưng khác `outcome` vì hành động ngày mai khác nhau (đo+check lại vs submit lại).

**Alternatives considered:**
- Giữ nguyên gộp vào `submit_error` — bị vì đọc `submitable.csv` sẽ tưởng cả 2 alpha đó đã pass check; cột `reason` là mô tả dài, không ai đọc hết.
- Tạo file CSV thứ sáu riêng cho lỗi đo — bị vì phá vỡ quy ước "5 file theo nhánh quyết định" mà `main.py`, `conftest.py`, `const.OUTCOME_CSV_NAMES` đều dựa vào; lỗi đo vẫn thuộc nhóm "lỗi hệ thống, thử lại ngày mai" nên tách file là thêm khái niệm cho 4 dòng dữ liệu.

**Rationale:** Nguyên tắc đã có trong codebase: "a SYSTEM error goes to submitable.csv, a verdict on the alpha goes to potential_submit.csv". Nguyên tắc mới bổ sung: **system error phải nói lỗi hệ thống ở bước nào**, vì bước quyết định hành động ngày mai. Đây là điều chỉnh phân loại, không thay đổi hành vi số liệu (sharpe, turnover, PnL) của bất kỳ alpha nào.

**Impact on reported results:** Run 2026-11-12 (`FIELD_COUNTS=(3,)`, 30 alpha) trước khi sửa: 25 `sharpe_below_threshold` + 2 `simulation_error` + 2 `submit_error` + 1 `check_failed`. Sau khi sửa: 2 dòng đó thành `measurement_error` ⇒ **tỉ lệ lỗi hệ thống không đổi (4/30 = 13%)**, nhưng phân bố theo bước đã đúng. Không có con số nào của alpha nào bị thay đổi.

**Sentiment:** 7 — ảnh hưởng cách đọc file kết quả và hành động ngày mai; reviewer sẽ hỏi vì sao có alpha không có sharpe.

## 2026-11-13T01:12:55Z | methodology | score: 8

**Decision:** Tách outcome `measurement_error` (alpha đã tạo nhưng chưa đọc được metrics) khỏi `submit_error` (đã pass check, lỗi ở bước submit), cả hai vẫn vào `submitable.csv` nhưng khác nghĩa xử lý ngày mai.

**Alternatives considered:**
- Giữ một outcome `submit_error` cho cả hai — lẫn lộn "đã pass check" với "chưa từng check"; ngày mai xử lý sai.
- Xếp `measurement_error` vào `failed_submit.csv` — sai về mặt ngữ nghĩa: alpha chưa bị platform đánh giá, không có cơ sở gọi nó là "alpha sai".

**Rationale:** Alpha chưa đo được metrics thì **chưa từng được check** ⇒ ngày mai phải đo + check lại, không phải submit lại. `submit_error` thì đã pass check ⇒ ngày mai submit thẳng. Gộp chung làm sai hướng xử lý.

**Impact on reported results:** Tỷ lệ lỗi hệ thống trong báo cáo phải tách 2 nhóm; 2 alpha lịch sử (`QP0JXexG`, `d5aXLekw`) đã được relabel từ `submit_error` → `measurement_error`.

**Sentiment:** 8 — ảnh hưởng cách đọc báo cáo lỗi hệ thống; có tiền lệ chuẩn (phân biệt lỗi từng bước trong pipeline nhiều bước).

## 2026-11-13T01:12:55Z | methodology | score: 7

**Decision:** Alpha được **giữ lại** (submitable / passcheck_unsubmitable / success) thì PATCH description lên platform; alpha **bị loại** (sharpe dưới ngưỡng, check FAIL) thì không PATCH.

**Alternatives considered:**
- PATCH mọi alpha — tốn 1 request/alpha, không cần thiết cho alpha sẽ không bao giờ đọc lại.
- Không PATCH ai — alpha trong submitable.csv mở ra không biết nó là gì.

**Rationale:** Description là thông tin đọc-lại-lần-sau. Alpha bị loại sẽ không được đọc lại ⇒ không PATCH. Trước 2026-11-12 PATCH chỉ chạy ở bước submit cuối ⇒ trong các run thật chưa alpha nào tới được bước đó ⇒ cả 217 alpha trong `results/alphas/` có `regular.description == null`.

**Impact on reported results:** Không đổi số liệu tài chính, nhưng thay đổi khả năng submit được của alpha giữ lại (platform đọc description khi submit).

**Sentiment:** 7 — thay đổi hành vi của pipeline, có lý do kinh tánh rõ ràng.

## 2026-11-13T08:33:00Z | methodology | score: 8

**Decision:** Chấp nhận kết luận "0 alpha vượt ngưỡng sharpe 1.25 ở `GLB/1/TOPDIV3000`" như kết quả của run 90 alpha, và **không** coi đó là lỗi của pipeline.

**Alternatives considered:**
- Tăng `ALPHA_COUNT` thêm để "cải thiện tỷ lệ" — không có cơ sở: 93 alpha với 0 vượt ngưỡng là bằng chứng mạnh về phân bố sharpe của bộ sinh expression hiện tại trên universe này, không phải thiếu mẫu.
- Sửa ngưỡng để "có alpha được submit" — thay đổi khoa học (ngưỡng sharpe 1.25 là tiêu chí nền tảng của BRAIN: `LOW_SHARPE` limit 1.25-1.58), không tự ý đổi.

**Rationale:** `check_failed` (5 alpha) cho thấy ngưỡng đúng: platform tự FAIL các alpha này ở `LOW_SHARPE`. Việc không alpha nào nào đạt ngưỡng là **kết quả khoa học của bộ expression**, không phải hỏng pipeline — bằng chứng: 0 lỗi hệ thống, 0 duplicate, mọi alpha đều có verdict hợp lệ.

**Impact on reported results:** Nhánh `submit` / `PATCH description` **chưa được kiểm chứng trên dữ liệu thật** (0 dòng `[PATCH]` trong trace của run này). Báo cáo phải nói rõ điều này thay vì suy rộng từ test offline.

**Sentiment:** 8 — ảnh hưởng cách diễn giải kết quả run; reviewer sẽ hỏi "vì sao 0 submit?" và câu trả lời phải dựa trên dữ liệu này.

## 2026-11-13T09:56:28Z | methodology | score: 9

**Decision:** Sửa TTL của persona: `PERSONA_TIMEOUT_SECONDS` 600 → 240 (4 phút), đồng thời **không** coi timeout là hết phiên — vòng chờ phải **tạo inquiry mới** khi link cũ chết.

**Alternatives considered:**
- Giữ 600 s — link chết sau ~4 phút, chờ thêm 6 phút vô nghĩa rồi báo timeout; mất 1 lượt login/ngày mà không có cơ hội xác minh.
- Hạ xuống 240 s nhưng vẫn chờ 1 inquiry — inquiry cũ đã chết, poll vẫn trả `INQUIRY_INCOMPLETE` ⇒ vẫn timeout.
- `PERSONA_TIMEOUT_SECONDS = 240` + tạo inquiry mới khi hết hạn — mỗi lần thử có một link sống thật.

**Rationale:** Đo trên platform: `POST /authentication/persona?inquiry=…` trả **403 `INQUIRY_INCOMPLETE`** ngay từ đầu (không phải 401 như code giả định) và trang Persona báo *"Session expired — request a new link"* sau ~3-4 phút. **TTL thật của link nằm ở phía Persona, không phải ở API BRAIN** ⇒ poll API không phát hiện được link đã chết. Nên: (1) trần chờ = TTL thật, (2) hết trần thì xin inquiry mới thay vì báo timeout.

**Impact on reported results:** Không đổi số liệu tài chính. Đổi hành vi: một lần login có thể tạo nhiều inquiry ⇒ **tiêu 25 lượt login/ngày không đổi** (mỗi inquiry vẫn là 1 POST /authentication) nhưng cơ hội xác minh tăng lên.

**Sentiment:** 9 — nguyên nhân gốc của cả 3 lần "persona hết hạn" trong các run trước; sửa được bằng một hằng số + một vòng lặp.

## 2026-11-13T09:56:28Z | methodology | score: 8

**Decision:** `check_login` phải phân biệt "token hết hạn" với "endpoint đổi hành vi" — `GET /authentication` trả **204 No Content** (không phải 200 + JSON `token.expiry`) khi session còn sống ⇒ `check_login` trả 0 ⇒ **cả watchdog lẫn `get_session` đều nghĩ session đã chết**.

**Alternatives considered:**
- Sửa `check_login` để coi 204 là "còn sống" — đúng, nhưng không đủ: endpoint có thể trả 200 với JSON ở lần khác ⇒ cần chấp nhận **cả** hai hình thức.
- Không sửa — watchdog sẽ renew session liên tục mỗi 120 s, mỗi lần tốn 1 lượt login ⇒ 15 lượt/ngày bay mất.

**Rationale:** Đo trên platform lúc 09:54 UTC: `GET /authentication` → **HTTP 204, body rỗng**, `check_login()` → **0**. `ace_lib.check_session_timeout` (reference) cũng trả 0 khi có exception — tức reference cũng coi 204 là "hết hạn", nhưng reference **không có watchdog** nên hậu quả không lộ ra. Ở đây hậu quả là rõ ràng: `SessionWatchdog._tick` coi `expiry <= 0` là "không có token" ⇒ renew.

**Impact on reported results:** Không đổi số liệu, nhưng nó quyết định run có tốn hết lượt login/ngày hay không.

**Sentiment:** 8 — tìm ra từ hành vi thật của platform, không phải từ đọc code; ảnh hưởng trực tiếp ngân sách login 25/ngày.

## 2026-11-13T10:21:41Z | methodology | score: 8

**Decision:** `PERSONA_TIMEOUT_SECONDS = 240` — timeout của poll persona = **thời sống của link**, không phải "ngân sách kiên nhẫn".

**Alternatives considered:**
- Giữ 600 s — chờ link đã chết thêm 6 phút, rồi timeout mà không đưa ra link mới ⇒ mất 1 lượt login/ngày (giới hạn 25) cho một inquiry không bao giờ xác minh được.
- Ngắn hơn (150 s) — đề phòng TTL là 3 phút, nhưng nếu TTL là 4 phút thì cắt ngang một link còn sống.
- Dài hơn (300 s) — poll link chết thêm 1 phút, không đổi kết quả.

**Rationale:** Đo tay trên trình duyệt (2026-11-11 và 2026-11-13): trang Persona báo "Session expired — request a new link" khoảng **4 phút** sau khi inquiry được tạo. Quan trọng: `POST /authentication/persona` trả **403 `INQUIRY_INCOMPLETE`** cả khi link còn sống lẫn khi link đã chết ⇒ **API không báo hết hạn**, client chỉ có thể dừng *trước* lúc link chết. 240 s là giá trị đo được, sát ngưỡng, và sai số chấp nhận được.

**Impact on reported results:** Không đổi số liệu tài chính. Đổi hành vi: mỗi lần persona timeout tốn **một** lượt login thay vì một lượt login + 6 phút chờ vô ích; ngân sách `LOGIN_DAILY_LIMIT = 15` giữ nguyên theo yêu cầu của user.

**Sentiment:** 8 — giá trị có căn cứ đo, lạc quan có lệch nhưng có biện pháp.

## 2026-11-13T10:21:41Z | methodology | score: 7

**Decision:** `check_login` giữ nguyên hành vi "204 ⇒ 0"; giả đoán trước đó (rằng 204 nghĩa là session còn sống) bị **bác bởi phép đo lại**.

**Alternatives considered:**
- Sửa `check_login` để coi 204 là "còn sống" — sai: đo lại token hết hạn cho thấy 204 **chính là** câu trả lời của session đã chết.
- Không đổi gì — hành vi hiện tại đã đúng.

**Rationale:** JWT đọc từ `.brain/session.json` có `exp` đã qua ⇒ `GET /authentication` trả **204**; token sống trả **200** kèm `{"token": {"expiry": …}}` (13915 s quan sát được). `check_login` nuốt exception và trả 0 là **đúng** — 0 nghĩa là "không còn giá trị sử dụng", khiến watchdog chỉ renew khi thật sự cần.

**Impact on reported results:** Không đổi gì. Giá trị chính của lần đo này là **loại bỏ một giả đoán** khỏi danh sách lỗi, tránh sửa nhầm hành vi đang đúng.

**Sentiment:** 7 — một giả đoán bị bác bởi đo lại; đã ghi đè lại entry 09:56 trong `code-technique.md` (vốn mô tả 204 như lỗi) bằng entry này.

## 2026-11-13T17:06:16Z | methodology | score: 7

**Decision:** Run xác minh hậu-sửa đổi `ALPHA_COUNT` 30→60 và xóa sạch `results/` trước khi chạy, để **mọi file kết quả đều thuộc về đúng một run** (không trộn dữ liệu của các run trước).

**Alternatives considered:**
- Không xóa `results/` — run summary đọc **offset** (byte đầu file trước khi run ghi) nên vẫn đếm đúng phần của run mới, nhưng các file `session_*.csv` và `submit_trace.log` sẽ chứa lịch sử của run cũ ⇒ khó kiểm chứng "run này có lỗi gì không".
- Xóa `results/` nhưng giữ `results/alphas/` — không giữ được: `result_store` ghi JSON từng alpha vào đó và không tự tạo thư mục khi `alpha_dir` đã tồn tại ⇒ đã tạo lại `results/alphas/` rỗng.

**Rationale:** Run này là run kiểm chứng sau 6 sửa lỗi, nên điều cần đọc được là: (a) không có lỗi nào trong log, (b) mọi dòng kết quả đều từ run này. Xóa sạch là cách rẻ nhất để có (b) mà không phải lọc thủ công 125 file JSON của run cũ.

**Impact on reported results:** Số liệu của run 60 alpha trước đó (trong `results/` cũ) bị xoá — mất lịch sử, không mất khả năng tái lập (cache catalog và `cache/operators.csv` còn nguyên). Run mới cho **62 alpha có verdict** trong 2h40m.

**Sentiment:** 7 — thao tác phá huỷ dữ liệu cũ nên phải nêu rõ trong log để không ai hiểu nhầm là mất dữ liệu không thể khôi phục.

## 2026-11-13T17:06:16Z | methodology | score: 8

**Decision:** Nhánh "submit thật" **chưa** được chứng minh end-to-end trên platform: 6 alpha có sharpe > 1.0 đều bị platform từ chối bằng check, không phải bằng quota hay lỗi kỹ thuật.

**Alternatives considered:**
- Coi run là thất bại và sửa code tiếp — sai: không có lỗi client nào được phát hiện trong run (0 traceback, 0 HTTP 4xx/5xx, 0 429, quota còn nguyên 4/4).
- Đẩy `SUBMIT_SHARPE_THRESHOLD` xuống để ép submit — sai về mặt khoa học: check của platform (`LOW_FITNESS`, `IS_LADDER_SHARPE`, `LOW_GLB_AMER_SHARPE`, `LOW_SUB_UNIVERSE_SHARPE`) là điều kiện **bắt buộc**, không phải bộ lọc tuỳ chọn; submit một alpha fail check chỉ tốn quota.

**Rationale:** 62 alpha có verdict: 54 `sharpe_below_threshold` (< 1.0), 6 `check_failed` (sharpe 1.02–2.78 nhưng fail check), 2 `sharpe_negative` (sinh alpha đảo dấu). Không alpha nào đạt đồng thời (sharpe ≥ 1.0) ∧ (pass check) ⇒ không có lần submit nào. Đây là hạn chế **của bộ sinh expression**, không phải của pipeline.

**Impact on reported results:** Con số "alpha được submit = 0" của run này là hệ quả của chất lượng expression (sharpe trung bình thấp, fitness thấp), **không** phải của fix persona-TTL hay của 6 lỗi đã sửa. Cần nâng chất lượng expression (chọn field theo value score, tránh `vec_count` trộn với field chất lượng thấp) mới chạm được nhánh submit.

**Sentiment:** 8 — phân biệt rõ "lỗi kỹ thuật" với "giới hạn của phương pháp", tránh việc sửa code theo một hiện tượng không phải lỗi.

## 2026-11-14T12:19:05Z | methodology | score: 7

**Decision:** Ghi nhận `simulation_error` do **platform** ("simulation has been running too long") là lỗi **không thuộc client**, và không hạ `SUBMIT_SLOTS` trong lúc này.

**Alternatives considered:**
- Hạ `SUBMIT_SLOTS` 3 → 2 — sẽ giảm tần suất lỗi, nhưng chạy 90 alpha còn lâu hơn (~+50%) và lỗi chỉ xảy ra **1/91** lần ⇒ đổi throughput lấy 1 lỗi là không đáng, chưa đủ dữ liệu để kết luận.
- Coi đây là lỗi client cần sửa — sai: thông điệp của platform nói rõ *"consider to reduce number of concurrent simulations"*, và trace cho thấy `POST /simulations` trả **201** (đã nhận) rồi mới `status=ERROR` ⇒ client đã làm đúng, platform tự hủy phiên chạy.

**Rationale:** Đây là lần đầu trong các run gần đây xuất hiện lỗi loại này, và nó xuất hiện khi chạy **90 alpha** với `FIELD_COUNTS = (2,3)` (nhiều expression n=3 ⇒ simulation nặng hơn ⇒ hàng đợi dài hơn). Cần thêm dữ liệu (tần suất lỗi theo số alpha đồng thời) trước khi đổi tham số hệ thống.

**Impact on reported results:** 1 alpha trong 91 không có verdict ⇒ 1.1 % mất. Không ảnh hưởng số liệu tài chính, nhưng phải được đưa vào báo cáo để không tính nhầm là alpha "hỏng".

**Sentiment:** 7 — phân biệt lỗi client với giới hạn platform, tránh sửa tham số theo một mẫu 1 điểm.

## 2026-11-14T12:19:05Z | methodology | score: 6

**Decision:** `FIELD_COUNTS = (2,3)` **giảm** chất lượng expression so với `(2,)`: 89/91 alpha rơi dưới ngưỡng sharpe 1.0, chỉ 2 alpha có sharpe > 1.0.

**Alternatives considered:**
- Giữ `(2,3)` — hợp lý nếu mục tiêu là **phủ rộng** (nhiều cấu trúc cây khác nhau) chứ không phải tỉ lệ alpha tốt.
- Quay lại `(2,)` — tối ưu cho tỉ lệ alpha đạt ngưỡng, nhưng giảm độ đa dạng.

**Rationale:** Run hôm qua (`FIELD_COUNTS = (2,)`, 62 alpha): 6 alpha có sharpe > 1.0 (9.7 %). Run hôm nay (`(2,3)`, 91 alpha): 2 alpha (2.2 %). Chênh lệch có thể là do nhiều yếu tố (khoảng thời gian, tải platform), nên **chưa đủ dữ liệu để kết luận**; ghi nhận là quan sát, chưa phải kết luận.

**Impact on reported results:** Không có số liệu tài chính nào bị ảnh hưởng. Điểm đáng chú ý: alpha tốt nhất `mLa2wnV1` (sharpe 1.72) chỉ fail **3** check (`LOW_FITNESS;IS_LADDER_SHARPE;LOW_GLB_EMEA_SHARPE`) — gần đạt hơn bất kỳ alpha nào trước đó ⇒ hướng cải thiện là **fitness**, không phải sharpe.

**Sentiment:** 6 — ghi nhận trung thực kèm cảnh báo chưa đủ bằng chứng.

## 2026-11-14T18:44:25Z | methodology | score: 8

**Decision:** Server trigger đặt **trong `main.py`**, kích hoạt bằng **cờ tường minh `--serve`**; `uv run main.py` (không cờ) **vẫn chạy pipeline y hệt trước**.

**Alternatives considered:**
- `uv run main.py` mặc định mở server, pipeline chạy qua `--run` — rejected: đảo ngược lệnh đã ghi trong `Diary/methodology.md:327` (`uv run python main.py` exit 0) ⇒ lệnh tái lập số liệu trong mọi entry cũ trở nên sai, và một lệnh nhầm tay sẽ **không** sinh alpha nào mà tưởng là có.
- Tách `Functions/server/` + `serve.py` riêng — rejected theo yêu cầu "mọi thứ viết và kiểm soát trong `main.py`".
- Server bind `0.0.0.0` — rejected: lộ cổng ra LAN `192.168.1.22`. Bind `127.0.0.1`; việc expose ra ngoài để dành Bước 5 (tunnel).
- `POST /run` nhận `{"alpha_count": N}` ngay từ Bước 1 — rejected (user chọn "tối giản"): số tham số override của `main()` là `ALPHA_COUNT`, `FIELD_COUNTS`, `REGION`…; mở rộng 1 tham số sẽ là dỡ ở bước sau ⇒ để Bước 2/3.

**Rationale:** Cờ tường minh giữ nguyên **hành vi** của lệnh đã sinh ra mọi số liệu trong diary, đồng thời vẫn cho server là một entry point duy nhất. `BRAIN_NOTIFY=1` được đặt trong **env của child process** (không phải `.env`) vì feature đọc `os.environ` một cách cố ý — `Functions/notify/bundle.py:53` — để `.env` của máy không bật được feature trong test.

**Impact on reported results:** **Không đổi số liệu nào.** Mọi đường đi của pipeline (`main()` → `_run_the_pipeline`) giữ nguyên; phần mới nằm sau `__main__` và chỉ được chạy khi có `--serve`. Test suite: **235 passed, 1 failed** — fail là `test_every_generated_alpha_reaches_the_dispatcher` (assert 4 == 2), **có sẵn từ trước** do `FIELD_COUNTS=(2,3)` trong config, không liên quan tới thay đổi này.

**Ràng buộc hạ tầng đã đo (ảnh hưởng Bước 5):** IP public của máy là `14.169.171.84` (VNPT) nhưng IP LAN là `192.168.1.22` ⇒ **CGNAT**. Probe TCP từ 3 node nước ngoài (Moldova/Sweden/USA) vào `14.169.171.84:7070` cho "Connection refused" ⇒ **không thể nhận inbound trực tiếp**. Máy có IPv6 global `2001:ee0:d784:4720::/64` có default route, nhưng DNS `AAAA` + mạng di động 4G không có IPv6 ⇒ đường expose tin cậy là **Cloudflare Tunnel** (không cần IP public, không cần mở port).

**Sentiment:** 8 — quyết định entry point ảnh hưởng mọi lệnh tái lập số liệu trong diary; ràng buộc CGNAT được đo bằng probe thật nên Bước 5 không phải mò lại từ đầu.

## 2026-11-14T18:58:23Z | methodology | score: 8

**Decision:** `FIELD_COUNTS = (2, 3)` và `ALPHA_COUNT = 45` là **cấu hình hiện hành** của dự án — 2 batch (n=2 và n=3) × 45 alpha = **90 alpha** một lần chạy. Đây là giá trị user đặt, **không** phải giá trị mặc định của repo.

**Alternatives considered:**
- Sửa test để chấp nhận 4 alpha (nới assert): rejected — test sẽ không còn kiểm tra "một batch ⇒ `ALPHA_COUNT` alpha", tức mất đúng cái invariant mà nó sinh ra.
- Đổi config của `main.py` về `(2,)` cho khớp test: rejected — làm mất cấu hình run mà user đang dùng để đo, và mọi số liệu trong diary gần đây là của cấu hình 90 alpha.
- Pin `FIELD_COUNTS` trong `overrides` của test: **chọn** — test tự chứa tham số nó cần, không phụ thuộc knob toàn cục.

**Rationale:** `FIELD_COUNTS = (2,3)` được đặt sau khi đo thấy `n=3` cho expression **phức tạp hơn** (thêm 2 join), đổi lại chất lượng alpha **giảm** — ở run 2026-11-14, 89/91 alpha có sharpe < 1.0, chỉ 2 alpha vượt ngưỡng và cả hai đều fail check của platform. Đây là một đánh đổi **đã đo**, không phải lựa chọn mặc định.

**Impact on reported results:** Mọi số liệu "90 alpha" trong diary đều là của cấu hình này. Đổi `FIELD_COUNTS` là đổi **tập alpha** ⇒ so sánh giữa hai lần chạy chỉ hợp lệ khi `FIELD_COUNTS` và `ALPHA_COUNT` giống nhau. Bảng `Docs/research/methodology/data-field-sampling.md` §10 (câu hỏi mở #6) đã cập nhật theo.

**Sentiment:** 8 — phân biệt "cấu hình của run" với "mặc định của repo" là thứ reviewer cần thấy rõ; test đỏ vì đọc config toàn cục là một lớp lỗi mà repo này còn nhiều chỗ khác dễ mắc.

## 2026-11-14T18:58:23Z | methodology | score: 8 | tag: reference-bug-not-fixed

**Tags:** reference-bug-not-fixed

**Decision:** Ghi lại, **không sửa**, các lỗi đã phát hiện trong reference code `Docs/ACE_API__Gold_/` và trong `Docs/` cũ.

**Alternatives considered:**
- Vá reference code: bị cấm theo rule 16 (`Docs/ACE_API__Gold_/` thuộc danh mục reference, chỉ đọc).
- Sửa `Docs/` cho khớp code: **đã làm** — `Docs/` là tài liệu của dự án, không phải reference.

**Rationale:** Reference code (`ace_lib.py`) có hành vi khác dự án ở những chỗ đã ghi ở `Docs/platform/api/Brain-Instruction-Code.md` (ví dụ: `start_session()` đệ quy không giới hạn khi sai password; `check_session_timeout()` trả **expiry của platform** chứ không phải số giây còn lại). Code dự án mới phải viết đúng từ đầu dựa trên paper/docs, không vá reference.

**Impact on reported results:** không có — reference code không chạy trong pipeline.

**Sentiment:** 8 — ranh giới "ghi nhận" và "vá" là thứ reviewer kiểm; `Docs/` cũ sai 6 chỗ (timeout 600 vs 240, cây `Functions/` thiếu `notify/`, số khối của `main()`, `OPERATOR_LIMIT` bị gọi nhầm là hằng class, `allowance` dùng hằng cứng 64/3, `FIELD_COUNTS` cũ) đã được sửa để tài liệu khớp code.

## 2026-11-14T19:30:32Z | methodology | score: 8

**Decision:** Cây kết quả chia theo ngày: `results/<YYYY-MM-DD>/` (ngày UTC+7) chứa 5 CSV outcome, `alphas/`, `submit_trace.log`, `submitted_alphas.jsonl`, `session_*.csv`. **Ngoại lệ duy nhất:** `submit_quota.log` ở gốc `results/`.

**Alternatives considered:**
- Chia `submit_quota.log` theo ngày như các file khác: rejected — cửa sổ quota là 24h neo 15:00 UTC+7 nên cắt qua nửa đêm; một run trước 15:00 và một run sau 15:00 sẽ cộng độc lập mỗi cửa sổ đủ 4 ⇒ **8 submit/ngày** trong khi platform chỉ cho 4. Đây là lỗi vượt quota thật, không phải lỗi hình thức.
- Đặt folder theo ngày UTC (không UTC+7): rejected — mọi timestamp của dự án ghi ở UTC+7 (`const.TZ`); lệch ở đây tạo ra folder lệch ngày so với timestamp trong file. Test `test_a_moment_of_another_zone_is_put_into_its_utc_plus_seven_day` khoá hành vi này.
- Dùng timestamp của từng alpha để gom file (mỗi alpha một folder): rejected — một run kéo dài qua nửa đêm sẽ tách alpha của cùng một run ra nhiều folder; ngày được lấy **một lần lúc process khởi động** (`daily_results_dir()` lúc import `constants`).
- Giữ nguyên `RESULTS_DIR` là gốc và thêm hằng mới cho folder ngày: rejected — mọi chỗ đọc (`ResultStore`, `dispatcher`, `quota`, `SessionReport`, `main.py`) đều lấy từ `const.RESULTS_DIR`; đổi nghĩa của nó giữ nguyên **một** điểm patch cho test (`tests/conftest.py`).

**Rationale:** Các file outcome được **append, không truncate** — một file chứa alpha của mọi run từ trước (đo được: `failed_submit.csv` hiện có dòng của 2026-11-13, 11-14 và 11-15). Folder theo ngày cho phép đọc trọn file của một ngày mà không phải lọc theo `simulated_at`, và alpha của hôm qua không bị đếm nhầm vào hôm nay. Ngày lấy theo UTC+7 vì đó là timezone của mọi timestamp trong dự án.

**Impact on reported results:** `results/` cũ (file phẳng) **không** được migrate tự động — dữ liệu cũ vẫn nằm phẳng ở gốc và các run mới ghi vào `results/<ngày>/`. `main.py` đọc lại CSV qua `const.RESULTS_DIR`, nên một run mới **không** thấy alpha của các file phẳng cũ ⇒ `RunDisplay.run_summary` và `SessionReport` chỉ đếm alphas của ngày đang chạy. Đây là thay đổi có thật trên số liệu: **tổng alpha của một run giờ là số alpha của ngày đó**, không phải số alpha kể từ đầu lịch sử. Muốn giữ dữ liệu cũ thì copy file phẳng vào `results/<ngày>/` tương ứng (chia theo `simulated_at`).

**Sentiment:** 8 — reviewer sẽ hỏi "vì sao `submit_quota.log` không theo ngày"; đó là câu hỏi đúng, và câu trả lời (cửa sổ 24h cắt qua nửa đêm ⇒ 8 submit/ngày) là lý do có giá trị nghiên cứu. Việc không migrate dữ liệu cũ cũng phải nói rõ, vì nó đổi cách đếm alpha.

## 2026-11-14T19:47:52Z | methodology | score: 7

**Decision:** Kế hoạch trigger từ xa chia thành **5 bước**, làm tuần tự, mỗi bước tự kiểm được mà không cần bước sau: (1) server local ✅ xong · (2) trạng thái thật · (3) token auth + lock file · (4) systemd unit · (5) Cloudflare Tunnel.

**Alternatives considered:**
- Làm cả 5 bước một lần: rejected — mỗi bước có bề mặt lỗi riêng; làm dồn thì lỗi của bước 2 lẫn vào lỗi của bước 3 và không biết chỗ nào hỏng.
- Bỏ bước 2 (trạng thái thật) và vào thẳng auth: rejected — trước khi expose ra ngoài phải nhìn thấy run đang ở đâu; `poll()` trả `None` (đang chạy) **hay** exit code (đã xong) nên phải so sánh với `None`, không dùng truthiness.
- Dùng lock file ngay từ bước 1: rejected — bảo vệ RAM hiện tại đã đủ cho local; lock file là câu hỏi "server restart giữa run thì sao", chỉ thành vấn đề khi server có thể bị restart từ xa (bước 3–4).
- Trigger bằng email (IMAP) thay vì HTTP: rejected **cho bước 5** — không cần expose server ra ngoài (mail đi vào qua outbound port 993, không NAT nào chặn được), độ trễ 30–60 s không đáng kể với run kéo dài hàng giờ. Nhưng `aiosmtplib` **không** làm được: nó là client SMTP (gửi), nhận mail là IMAP (nhận); `imaplib` có sẵn trong stdlib.

**Rationale:** Bước 5 **bắt buộc** phải là Cloudflare Tunnel chứ không phải mở port: IP public `14.169.171.84` bị CGNAT chặn inbound (đã probe từ 3 node nước ngoài ⇒ "Connection refused"). systemd có sẵn trên máy (`systemctl is-system-running` → `running`). Ràng buộc thời gian của vòng kín mail: `PERSONA_TIMEOUT_SECONDS = 240` ⇒ link persona phải bấm trong 4 phút sau khi trigger.

**Impact on reported results:** không có — chưa thay đổi hành vi pipeline. Bước 4 (systemd `ProtectSystem=strict`) làm thư mục repo chỉ đọc ⇒ `results/` và `.brain/` phải được mở riêng bằng `ReadWritePaths`, nếu không run sẽ crash khi ghi file. Điều này sẽ được ghi vào Docs khi làm bước 4.

**Sentiment:** 7 — kế hoạch 5 bước đã chốt từ lâu nhưng chỉ nằm trong chat, không nằm trong Docs ⇒ người đọc repo không thấy hướng đi tiếp theo.

## 2026-11-15T03:12:03Z | methodology | score: 9

**Decision:** Lock file của run giữ **PGID (process group id)**, không phải PID của tiến trình `uv`.

**Alternatives considered:**
- Lock giữ PID của `uv run`: rejected — `uv run main.py` spawn python thật là **con** của tiến trình `uv` (đã kiểm: PID 135050 = PGID 135050 cho `uv`, PID 135054 = PGID 135050 cho python). Nếu `uv` chết nhưng python còn sống, lock báo "run đã xong" ⇒ hai pipeline chạy song song.
- Lock giữ PID của python cháu: rejected — phải tra cứu process tree để biết PID cháu, và điều đó không ổn định giữa các lần start.
- Dùng `psutil`: rejected — dependency mới cho một việc mà `os.killpg(pgid, 0)` đã làm xong.

**Rationale:** `start_new_session=True` làm cho child trở thành leader của session mới ⇒ PGID của nó = PID của nó ⇒ cả `uv` lẫn python nằm trong **một** group. `os.killpg(pgid, 0)` hỏi kernel mà không gửi tín hiệu nào: `ProcessLookupError` ⇒ group rỗng ⇒ run đã chết; `PermissionError` ⇒ group còn sống (thuộc user khác). Cùng logic đó dùng cho `stop()`: tín hiệu `SIGTERM` gửi tới group, không gửi tới `uv` — nếu chỉ kill `uv` thì pipeline vẫn chạy không ai đợi.

**Impact on reported results:** không có — chỉ ảnh hưởng việc server có cho phép khởi động run thứ hai hay không. Đã kiểm thật: server bị kill giữa run, run con vẫn sống, server mới khởi động lại thì `/run` bị từ chối (`started: false`, `state: running`).

**Sentiment:** 9 — reviewer sẽ hỏi "sao không dùng PID?"; câu trả lời nằm ở cây tiến trình, không nhìn thấy trong diff.

## 2026-11-15T03:12:04Z | methodology | score: 8

**Decision:** Server trigger **đóng** khi không có `BRAIN_TRIGGER_TOKEN` trong environment; và trigger bằng mail dùng `imaplib` (stdlib) chứ không thêm dependency.

**Alternatives considered:**
- Token đọc từ `.env` (như SMTP_*): rejected — cùng lý do đã dùng cho `BRAIN_NOTIFY`: file `.env` trên máy không được tay bật được auth. Ngoài ra token nằm trong `.env` sẽ bị commit nhầm.
- Fail-open khi không có token (server mở cho mọi người): rejected — `/run` khởi động pipeline tiêu 1 login + 4 slot simulation của nền tảng; một lần gọi của người lạ là hỏng quota cả ngày.
- `aiosmtplib` để nhận mail: rejected — nó là client SMTP (**gửi**). Nhận mail là IMAP/POP3 (`imaplib` có sẵn trong stdlib).
- Thêm `imapclient`/`imap-tools`: rejected — dependency mới cho một việc stdlib làm được.

**Rationale:** So sánh token bằng `hmac.compare_digest` (constant-time) vì so sánh byte-by-byte rò rỉ token theo thời gian. Mailbox là `SMTP_USER` — cùng account gửi mail thông báo; mail trigger là mail **gửi tới** account đó từ địa chỉ khác ⇒ không có vòng lặp gửi lại. Subject `BRAIN RUN` so khớp chính xác (không phân biệt hoa thường) để mail thường không kích hoạt nhầm.

**Impact on reported results:** không có. Nhưng nó thay đổi cách chạy: `uv run main.py --serve` giờ cần `BRAIN_TRIGGER_TOKEN` thì mới trigger được. Cũng quyết định IMAP host được **suy ra** từ `SMTP_HOST` (`smtp.` → `imap.`) thay vì thêm key mới vào `.env` — hai host thuộc cùng một provider, chỉ một trong hai được viết xuống.

**Sentiment:** 8 — quyết định "fail-closed" là điều reviewer sẽ hỏi, và lý do (quota nền tảng) là lý do thật.

## 2026-11-15T03:12:05Z | methodology | score: 7

**Decision:** Unit file của systemd được **sinh ra từ `main.py`** (`uv run main.py --install-service [--mail]`) thay vì viết tay trong repo; token nằm trong unit file với quyền `0600`.

**Alternatives considered:**
- Commit file `.service` vào repo: rejected — nó chứa đường dẫn tuyệt đối của máy và token của server; và nó có thể trôi lệch với code phục vụ nó.
- `EnvironmentFile=` tách riêng: rejected — thêm một file nữa để quản lý; unit file đã ở `~/.config/systemd/user/` với `0600` là đủ.
- Unit ở `/etc/systemd/system/` (system-wide): rejected — cần root, và máy đã chạy `systemctl --user` (user unit đủ cho trường hợp này).

**Rationale:** Unit và code phục vụ nó nằm cùng chỗ nên không thể trôi lệch nhau: `ExecStart` luôn là `uv run main.py --serve`, `ReadWritePaths` luôn là `results` và `.brain` của chính repo này. `ProtectSystem=strict` làm toàn bộ hệ thống file chỉ đọc ⇒ phải mở riêng hai thư mục mà run ghi vào, nếu không run crash ngay lần ghi file đầu tiên.

**Impact on reported results:** không có — pipeline chạy y hệt; chỉ môi trường ghi file bị thu hẹp đúng bằng hai thư mục nó cần.

**Sentiment:** 7 — reviewer hỏi "sinh unit bằng code thì ai kiểm tra nó đúng?" — câu trả lời là `systemd-analyze verify`, đã chạy và pass.

## 2026-11-15T03:12:06Z | methodology | score: 7

**Decision:** Watcher mailbox chỉ đọc **20 mail mới nhất** và fetch trong **một lệnh** (`MAIL_SCAN_LIMIT = 20`).

**Alternatives considered:**
- Đọc toàn bộ mail chưa đọc: rejected — mailbox của account này có **15.157** mail chưa đọc; fetch từng mail một mất 7.9 s ⇒ vượt chu kỳ poll 60 s, watcher sẽ không kịp quét mail mới.
- Tìm mail bằng `SEARCH SUBJECT "BRAIN RUN"`: rejected — `imaplib` search không lọc được subject một cách đáng tin (Gmail không hỗ trợ search theo subject qua IMAP).
- Dùng Gmail API: rejected — cần OAuth token, dependency + console setup, không cần thiết khi IMAP đã đủ.

**Rationale:** Mail trigger là mail **vừa gửi** nên luôn nằm trong 20 mail mới nhất. Một lệnh `FETCH uid1,uid2,...` thay vì 20 lệnh `FETCH` riêng: cùng dữ liệu, ít round-trip hơn ⇒ 1.2 s thay vì 7.9 s.

**Impact on reported results:** không có. Nhưng nó quyết định độ trễ của trigger: nếu quá 60 s thì watcher quét lại và vẫn thấy mail (nó chưa bị đánh dấu read), nên độ trễ không làm mất trigger.

**Sentiment:** 7 — con số 15.157 mail chưa đọc là điều không ai đoán được, và nó quyết định thiết kế.
## 2026-11-15T03:42:00Z | methodology | score: 7

**Decision:** Mail trigger chỉ được set **5 knob** (`REGION`, `THEME`, `FIELD_COUNTS`, `ALPHA_COUNT`, `WORKERS`), và **giá trị sai bị từ chối trước khi chạy**.

**Alternatives considered:**
- Cho mail set bất kỳ knob nào của `config`: rejected — `LOGIN_ALLOW=False` qua mail là một backdoor tắt submit; danh sách 5 knob là toàn bộ bề mặt mail chạm tới.
- Không validate, để run tự lộ lỗi: rejected — lỗi sẽ nổ ra hàng giờ sau bên trong platform, ở chỗ không ai đọc log; validate ở server là lỗi rẻ và rõ.
- Validate bằng try/except im lặng rồi bỏ qua giá trị: rejected — mail nhìn thành chạy nhưng chạy sai; im lặng là loại lỗi tệ nhất ở đây.

**Rationale:** Nguồn giá trị hợp lệ lấy từ chính repo, không hard-code: region từ `config/scopes.yaml` (11 region), theme từ `Docs/platform/catalog/categoryid.md` (16 categoryid). Trần của `ALPHA_COUNT` (60) và `FIELD_COUNTS` (3) có lý do đo: mỗi alpha tốn 1 slot simulate của platform, và n lá cần n-1 join trong budget operator 14.

**Impact on reported results:** không có — `config` mặc định không đổi. Một mail không set knob nào thì run y hệt lần chạy tay.

**Sentiment:** 7 — "mail là input không tin được" là quyết định thiết kế, reviewer sẽ hỏi vì sao không cho set `LOGIN_ALLOW`.

## 2026-11-15T03:52:00Z | methodology | score: 8

**Decision:** `THEME` lọc **pool theo scope**, nên theme chỉ dùng được khi **region × theme** có chung field. Đã đo ma trận region × theme trên 41 scope trong cache.

**Alternatives considered:**
- Cảnh báo khi pool rỗng (đã có sẵn trong code, `RunDisplay.empty_pool`): rejected như là biện pháp duy nhất — run vẫn chạy và ra **0 alpha**, không phải lỗi.
- Chặn mail có theme không hợp lệ với region: chưa làm — cần quyết định của user.

**Rationale:** `draw_scope` bốc **một** scope cho cả run, và `drawable_positions` lọc theo `categoryid`. Điều kiện có alpha là MATRIX ≥ 1 **và** VECTOR ≥ 3 (`MIN_POOL_SIZE`). Đo trên cache:
- `option` chỉ có ở **USA** (MATRIX 465 ở delay 1, VECTOR **0** ⇒ chỉ lá MATRIX, không có lá VECTOR, không có group operator).
- `imbalance` có ở ASI/KOR/TWN (MATRIX 2, VECTOR 0) và USA (2) ⇒ cũng chỉ lá MATRIX.
- `sentiment` có ở USA/EUR/ASI/HKG/IND/KOR/TWN/GLB nhưng **không** ở CHN/DEU/GBR.
- `macro` chỉ có ở GLB, MỌI vùng khác đều rỗng.
- `pv` có ở hầu hết, nhưng `pv` ở DEU/GBR là 0.
- `earnings`, `socialmedia`, `shortinterest`, `institutions` chỉ có ở USA (vài trăm field).

**Impact on reported results:** nếu `REGION` gồm nhiều region và `THEME` không phải của mọi region, `draw_scope` bốc region **đều** ⇒ xác suất pool rỗng = tỉ lệ region không có theme. Ví dụ `REGION=GLB,USA` + `THEME=option` ⇒ **50%** số run ra 0 alpha. Run không crash, không tốn quota, nhưng mất thời gian.

**Sentiment:** 8 — đây là cái bẫy ngầm của feature mail knob: người dùng set theme hợp lệ *về danh sách* nhưng không hợp lệ *với region đã set*, và run im lặng ra 0 alpha.

## 2026-11-15T04:10:00Z | methodology | score: 9

**Decision:** Red-team kịch bản vận hành mà user mô tả (mail trigger → persona → mine → STOP mail / tự trả CSV). Kết luận: kịch bản **đúng về ý**, nhưng **3 phần chưa có trong code** và **1 phần có bug thật**.

**Rationale (từng điểm đã kiểm chứng bằng code, không suy đoán):**

**(1) "Persona phản hồi lại email đó" — CÓ, nhưng gửi tới mailbox KHÁC.**
`PersonaWatcher` (`Functions/notify/watchers.py`) mail link khi `.brain/persona_url.txt` xuất hiện. `Mailer` gửi tới `NOTIFY_EMAIL` (`namduytw2020@gmail.com`), còn watcher IMAP theo dõi `SMTP_USER` (`namduy1012@gmail.com`). ⇒ link persona **không** quay lại hộp thư mà user gửi trigger; nó tới hộp thư kia. User phải mở mailbox thứ hai.

**(2) "STOP bằng email dừng toàn bộ tiến trình" — CHƯA CÓ.**
`MailTrigger` chỉ nhận subject `BRAIN RUN` (`mail_trigger_matches`). Không có nhánh `STOP`. `RunTrigger.stop()` tồn tại nhưng chỉ gọi từ `POST /stop` (HTTP + token), không từ mail.

**(3) "Trả lại toàn bộ CSV kết quả" — CÓ, nhưng KHÔNG chạy khi bị SIGTERM.**
`_mail_summary()` gửi CSV đính kèm. Nhưng `RunTrigger.stop()` gửi `SIGTERM` (killpg 15) ⇒ Python **không** chạy `finally` ⇒ `notify.stop()` và `_mail_summary()` không chạy ⇒ **không có mail CSV**. Đã kiểm chứng: script có `try/finally`, bị SIGTERM → `finally` không in, exit 143.
⇒ Cần: `signal.signal(SIGTERM, handler)` trong `main()` để halt sạch rồi gửi CSV, hoặc server tự đọc CSV và gửi mail sau khi tiến trình chết.

**(4) "Re-login thì gửi mail" — CÓ (và đúng).**
`BudgetedSessionGuard.refresh()` → `force_login()` → `LoginTracker._tracked_start_session()` → ghi `.brain/persona_url.txt` → `PersonaWatcher` mail link. Watcher poll 2 s (`PERSONA_POLL_INTERVAL`). Không có "relogin mail" riêng, nhưng link persona là thứ user cần.

**(5) "Re-login thất bại → quay lại chờ và trả CSV" — CÓ.**
`LoginTracker._tracked_start_session()` với `fatal=True` → `run_state.halt("persona_timeout")` → `stop_event.set()` → dispatcher dừng → `main()` đi tới `_mail_summary()` ⇒ mail CSV có `Lý do dừng: persona_timeout`. Nhưng vẫn **chưa** quay lại trạng thái chờ nếu bị SIGTERM.

**(6) "Trigger tới hết ALPHA_COUNT × len(FIELD_COUNTS)" — ĐÚNG.**
`generate_alphas` submit `len(field_counts) * alpha_count` future. Nhưng **quota submit 4/ngày** ⇒ phần lớn alpha rơi vào `submitable.csv`/`potential_submit.csv`, không phải `success_submit.csv`. User nói "hết alpha_count" nhưng thực tế là hết *sinh alpha*, còn submit bị chặn bởi quota.

**Impact on reported results:** không đổi số nào; đây là phân tích hành vi của hệ thống.

**Sentiment:** 9 — phát hiện bug SIGTERM làm mất toàn bộ CSV trong đúng nhánh "STOP" mà user đã mô tả là cần.

## 2026-11-15T05:16:13Z | methodology | score: 8

**Decision:** Test trọn kịch bản vận hành (mail trigger → mine → STOP → CSV) với **platform BRAIN giả** (`MockBrain`) và **SMTP giả**, thay vì login platform thật.

**Alternatives considered:**
- Login platform thật — mỗi run tốn 1 login trong 25/ngày, cộng 240 s chờ persona; không chạy lại được nhiều lần.
- Patch `BrainLogin`/`SessionGuard` bằng mock — chỉ chứng minh hành vi của lớp giả, không phải của pipeline thật.

**Rationale:** `MockBrain` nói **đúng protocol BRAIN qua HTTP trên loopback** ⇒ client code là code thật (cùng `BrainLogin`, `SessionGuard`, `SubmitDispatcher`, `Mailer`). Chỉ "phía bên kia socket" là giả. Đây là ranh giới đúng: test chứng minh hành vi của pipeline, không phải của một bản rút gọn.

**Impact on reported results:** Không đổi số liệu nào. Không có login thật, không có slot simulate thật nào bị tiêu. Hệ quả bắt buộc: `BRAIN_STATE_DIR` phải cô lập, vì `login_log.txt` đếm theo ngày UTC và dùng chung cho mọi run của máy.

**Sentiment:** 8 — cho phép test lặp lại không giới hạn, và là điều kiện để kiểm chứng được nhánh STOP mà không tốn quota.

## 2026-11-15T05:16:14Z | methodology | score: 8

**Decision:** Mail cảnh báo của pipeline (link persona, tổng kết run) mặc định về `SMTP_USER` — cùng hộp thư mà watcher IMAP theo dõi và mà mail trigger gửi tới. `NOTIFY_EMAIL` chỉ ghi đè khi được đặt.

**Alternatives considered:**
- Giữ `NOTIFY_EMAIL` trỏ hộp thư thứ hai — người vận hành phải mở thêm một inbox mỗi lần cần xác minh persona.
- Bắt buộc `NOTIFY_EMAIL` — thêm một biến bắt buộc cho một hộp thư mà 99% trường hợp là một.

**Rationale:** Kịch bản vận hành là "gửi mail từ browser → system phản hồi lại cùng email đó". Hộp thư của `SMTP_USER` là hộp thư duy nhất trong vòng đó; link persona về hộp thư khác phá vỡ chính kịch bản đó.

**Impact on reported results:** Không đổi số liệu nào. Đổi hộp thư nhận mail cảnh báo; `NOTIFY_EMAIL` vẫn ghi đè được nếu thật sự muốn hai hộp thư.

**Sentiment:** 8 — sửa một điểm mà kịch bản người dùng mô tả đã đòi từ đầu.

## 2026-11-15T07:05:00Z | methodology | score: 7

**Decision:** Mail của một run (link persona, re-login, tổng kết) là REPLY của mail trigger theo RFC 5322 (`In-Reply-To` + `References` + tiền tố `Re:`), thay vì mail độc lập. Hand-over giữa tiến trình server (đọc mailbox) và tiến trình run là file JSON `.brain/mail_thread.json`.

**Alternatives considered:**
- Gộp mọi thông báo vào **một** mail tổng kết duy nhất — bỏ được mail trung gian nhưng operator không nhận link persona kịp: session chết trước khi mail tổng kết gửi, run chết.
- Gửi từ một địa chỉ `reply-to` riêng — mail client vẫn không gom thread, phải phụ thuộc cấu hình filter của operator.
- Thread qua header đọc từ mailbox (server giữ state trong RAM) — server restart là mất thread; file JSON giữ được qua restart.

**Rationale:** Threading chuẩn RFC 5322 là cơ chế duy nhất mà Gmail/Outlook/Apple Mail gom tự động mà không cần operator cấu hình gì. File JSON là hand-over tối thiểu giữa hai tiến trình, và nó bị xóa khi run khởi động qua HTTP (`POST /run`) vì lúc đó không có mail nào để reply.

**Impact on reported results:** Không đổi số alpha, sharpe hay tỉ lệ submit. Đổi hành vi vận hành: một run = một cuộc hội thoại mail thay vì N mail rời. Ngoài ra có một hệ quả an toàn: watcher bỏ qua mọi mail có header `In-Reply-To`, nên hệ thống không thể tự kích hoạt run bằng mail của chính nó (chống reply loop) — nhưng điều này phụ thuộc việc mọi mail hệ thống gửi đều mang `In-Reply-To`, nên **mail gửi từ đường khác với `NOTIFY_EMAIL` khác `SMTP_USER` cũng phải giữ header** hoặc có thể vô tình kích hoạt run.

**Sentiment:** 7 — quyết định ảnh hưởng trực tiếp vận hành hằng ngày, có hệ quả bảo mật (reply loop) cần nêu rõ khi báo cáo.

## 2026-11-15T07:23:30Z | methodology | score: 6

**Decision:** `BRAIN STOP` qua mail được xác minh là đường dừng run chính thức, và được kiểm chứng bằng integration test (run con thật + SIGTERM thật tới process group), không chỉ bằng test với `trigger` giả.

**Alternatives considered:**
- Chỉ giữ test unit với `trigger` giả (`trigger.stopped == 1`) — nhanh nhưng không chứng minh tín hiệu tới được process group thật, mà đó mới là chỗ dễ hỏng.
- Test chỉ `POST /stop` (đã có) — bỏ qua đúng đường mà operator dùng khi không ở cạnh máy.

**Rationale:** Đường STOP dài và mỗi mắt xích có thể hỏng mà không lộ: mailbox → watcher → `RunTrigger.stop()` → `killpg` → handler SIGTERM → CSV → mail tổng kết. Test integration với run con thật là cách duy nhất chứng minh cả chuỗi.

**Impact on reported results:** Không đổi số alpha. Thay đổi: giờ đã biết `BRAIN STOP` qua mail dừng run thật (exit 143) và run vẫn gửi mail tổng kết có `Lý do dừng: stopped`.

**Sentiment:** 6 — không đổi kết luận khoa học, nhưng xoá được một nghi vấn vận hành mà operator sẽ gặp khi cần dừng run từ xa.

## 2026-11-15T08:52:23Z | methodology | score: 8

**Decision:** Tách hai loại dừng run: **hard halt** (`RunState.halt`) và **graceful stop** (`RunState.stop_gracefully`). Hard halt kill guard + dispatcher (đúng khi session chết — không còn gì để poll). Graceful stop chỉ đóng cửa generate: dispatcher bỏ các payload chưa POST, giữ các poll đang chạy, và run kết thúc khi platform trả hết kết quả.

**Alternatives considered:**
- Dùng `halt` cho cả STOP lẫn re-login fail — rejected: `halt` set `guard.dead = True` và `dispatcher.session_dead = True`, khiến các submit slot từ chối poll ⇒ **mất đúng những kết quả mà operator muốn lấy**. Đây là lý do phải có đường dừng mềm.
- Giữ `halt` nhưng chỉ dừng generation (không chạm dispatcher) — rejected: simulation đã POST vẫn chạy trên platform, nhưng client bỏ nó ⇒ alpha bị mất im lặng.
- Kill process group ngay (SIGKILL) khi STOP — rejected: mất CSV và mất mail summary; user yêu cầu "chờ cho simulation hoàn thành xong".

**Rationale:** Nền tảng BRAIN không bị ta kiểm soát: một `POST /simulations` đã trả 201 thì alpha đó **đang chạy trên server** và sẽ sinh ra `alpha_id` dù ta có dừng hay không. Do đó "dừng" đúng nghĩa là *ngừng sinh việc mới*, không phải *bỏ việc đang chạy*. Đây cũng là lý do `PROACTIVE_MAX_FAILURES` = 1: platform cho 25 login/ngày và persona phải được operator xác nhận trong browser, nên một lần thất bại thì phải dừng chờ người, không phải thử lại.

**Impact on reported results:** Ảnh hưởng **giá trị** của `session_alphas.csv` trong các run bị dừng giữa chừng: giờ run đó có thể chứa alpha của các simulation vốn đang bay (trước đây bị bỏ). Đây là **thay đổi theo hướng không mất dữ liệu**, nhưng nếu so sánh số alpha của một run giữa hai phiên bản code thì phải tính cả alpha được thu thập sau thời điểm dừng. `Lý do dừng` trong summary mail giờ có thể là `stopped` (graceful) *hoặc* `session_dead` (hard) — hai nguyên nhân khác nhau về mặt kỹ thuật, phải phân biệt khi đọc kết quả.

**Sentiment:** 8 — ảnh hưởng trực tiếp tới số alpha của các run bị dừng, và reviewer sẽ hỏi vì sao một run "stopped" vẫn có alpha.

## 2026-11-15T11:00:08Z | methodology | score: 7

**Decision:** Một run = **một cuộc hội thoại email**. Mọi mail của run (link persona, notice login-fail, tổng kết) là reply của mail trigger: header `In-Reply-To` + `References` trỏ về mail trigger, và **subject giống nhau** (`Re: ` + subject của mail trigger).

**Alternatives considered:**
- Mỗi loại mail một subject riêng — bị loại: mỗi subject là một thread trong Gmail ⇒ hộp thoại vỡ.
- Subject do LLM sinh — bị loại: không kiểm soát được ⇒ mỗi lần gửi một subject khác.
- Thread qua `Message-ID` thuần, không `Re:` — bị loại: một số client không gom mail không có tiền tố `Re:`.

**Rationale:** Quy tắc RFC 5322 cho phép client gom thread theo `References`/`In-Reply-To` **và** subject. Để bảo đảm "mọi thứ trong 1 hội thoại", cả hai phải khớp. Loại mail được phân biệt bằng dòng đầu của body (tag), không phải bằng subject.

**Impact on reported results:** Không đổi số liệu alpha. Nó đổi **số mail người vận hành phải đọc**: trước, một run có thể để lại mail rời cho mỗi lần renew session; sau, một run = một thread duy nhất. Đây là tiêu chí vận hành, không phải tiêu chí thống kê — nên không đưa vào bảng số liệu của paper.

**Sentiment:** 7 — ảnh hộp thoại đầy mail rời là bằng chứng, và tiêu chí "một run = một thread" là điều có thể kiểm tra bằng test offline.

## 2026-11-15T16:25:41Z | methodology | score: 8

**Decision:** Một run = **một** conversation của mailbox. Mọi mail của run (link persona, re-login, tổng kết, notice) là reply của mail trigger, với `In-Reply-To` + `References` trỏ về mail trigger và subject `Re: {subject của trigger}`. Không có mail nào của run được gửi như mail độc lập — kể cả mail STOP.

**Alternatives considered:**
- Subject riêng cho từng loại mail (`[BRAIN] Tổng kết run`) — bị loại: tách run thành nhiều thread, đúng thứ user muốn tránh.
- `Re:` dựng từ subject của mail **reply** (`Re: Re: BRAIN RUN`) — bị loại: subject phải là **identity của conversation**, không phải của từng message.
- Thread truyền qua **file** `.brain/mail_thread.json` — giữ làm fallback, nhưng thêm env `BRAIN_MAIL_THREAD` vì file có thể biến mất giữa hai process (run là child process, `POST /run` xóa thread của run trước).
- STOP nhận qua subject **hoặc** body — giữ cả hai: subject cho mail standalone (`BRAIN STOP`), body cho mail reply (Gmail giữ subject gốc khi reply ⇒ subject là `Re: BRAIN RUN`).

**Rationale:** Quy tắc của email client là gom thread theo `In-Reply-To`/`References`; subject chỉ là tiêu đề hiển thị. Bắt buộc cả hai để client nào cũng gom đúng. Thread là **run-scoped**: run mới (trigger mới) = conversation mới, run cũ không bị gộp vào.

**Impact on reported results:** Không đổi số alpha, không đổi CSV. Đổi **số mail** và **cách operator đọc**: trước 1 run có thể để lại 3-4 mail rác ở nhiều thread; nay 1 thread duy nhất. Nếu reviewer hỏi "vì sao subject mọi mail đều giống nhau" — trả lời bằng quy tắc 1 run = 1 conversation.

**Sentiment:** 8 — ảnh hưởng trực tiếp tới cách operator vận hành hệ thống (nó là cách user đã yêu cầu và đã chụp ảnh để báo).

## 2026-11-15T16:25:41Z | methodology | score: 7

**Decision:** Link persona thuộc sở hữu của **run đã viết nó**. Run mới xóa file cũ ở đầu; run cũ xóa file khi timeout/fail.

**Alternatives considered:**
- Giữ file và đánh dấu timestamp — bị loại: watcher vẫn phải phân biệt link nào là của run nào, thêm state phức tạp hơn giải pháp xóa.
- Dùng file riêng theo run (`persona_url_<pid>.txt`) — bị loại: watcher phải biết pid của run, và file cũ vẫn tích tụ.

**Rationale:** Link persona chỉ sống trong `PERSONA_TIMEOUT_SECONDS`. Sau thời điểm đó nó là rác. Xóa ở **cả hai** đầu (đầu run mới, cuối run cũ) là đủ: nếu một trong hai bên chết bất thường, phía còn lại vẫn dọn.

**Impact on reported results:** Không đổi số alpha. Đổi **số mail persona** (2 → 1 mỗi run) và **số login** (mỗi link chết tốn 1 login của 25/ngày — hôm nay đã dùng 21).

**Sentiment:** 7 — reviewer sẽ hỏi về ownership của file state; ngăn được 1 login phí + 1 email rác mỗi run.

## 2026-11-15T17:26:09Z.2 | methodology | score: 7

**Decision:** Một mail trigger chỉ sinh **một** run; các mail action cũ hơn bị supersede, và thread của run đang chạy không bị trigger mới ghi đè.

**Alternatives considered:**
- Giữ mail cũ unseen để poll sau xử lý — bị loại: một `BRAIN RUN` cũ sẽ khởi động run ngay sau khi `BRAIN STOP` dừng run (đúng cái operator không muốn).
- Queue mail trigger cũ lại để chạy tuần tự — bị loại: operator gõ `BRAIN RUN` hai lần khi mail đầu chưa phản hồi, không phải để xin 2 run.
- Chỉ dựa vào lock "một run tại một lúc" — bị loại: lock chặn run thứ 2 nhưng **không** chặn mail cũ hành động lại ở poll kế tiếp (vẫn 1 login phí).

**Rationale:** "Một mail = một hành động" là quy ước mail-trigger: mail mới nhất là lời cuối của operator, mail cũ là bản nháp bị thay thế. Ngân sách login của platform (25/ngày) là hàng rào cứng ⇒ mọi hành động thừa đều tốn login thật.

**Impact on reported results:** Run dài sẽ không tự khởi động lại sau STOP (mất "auto-restart" nếu operator mong đợi). Người vận hành muốn chạy lại phải gửi mail **mới**.

**Sentiment:** 7 — ảnh hưởng hành vi vận hành, phải nói rõ với operator.

## 2026-11-15T18:35:38Z.1 | methodology | score: 7

**Decision:** Watcher mail tìm ứng viên theo **subject** (`BRAIN RUN` / `BRAIN STOP`), không theo cờ `UNSEEN`; idempotency do ledger `Message-ID` tự quản lý đảm nhiệm.

**Alternatives considered:**
- `SEARCH UNSEEN` — bị loại: Gmail set `\Seen` ngay khi bản copy của mail tự-gửi tới chính nó tới hộp thư ⇒ trigger do operator viết trong webmail bị bỏ qua hoàn toàn, không log, không error (đo trên mailbox thật 2026-11-16).
- `SEARCH SUBJECT` + đánh dấu `\Seen` sau khi xử lý — bị loại: `\Seen` là **một** chiều (không có "đã đọc" ⇒ "chưa đọc"), nên vẫn hành động lại trên mail cũ đã đọc.
- Ledger `Message-ID` trong file — chọn: khóa idempotent thật, sống sót restart, chi phí 1 file JSON nhỏ.

**Rationale:** Mail là kênh lệnh của operator — nó phải chạy đúng trên chính client mà operator dùng (webmail/mail app điện thoại), không phải chỉ trên client SMTP thuần. Vì vậy watcher không được phụ thuộc vào cờ mà client tự đặt.

**Impact on reported results:** Không đổi số alpha. Đổi **hành vi kích hoạt**: trigger mail đã đọc giờ chạy (trước đây bị bỏ qua). Một mail có thể hành động **đúng một lần** — nếu ledger bị xoá, mail đó có thể chạy lại (an toàn: single-flight lock chặn run thứ 2, chỉ tốn 1 lần login).

**Sentiment:** 7 — ảnh hưởng trực tiếp việc operator có kích hoạt được run hay không; đo được trên mailbox thật.

## 2026-11-16T17:01:30Z | methodology | score: 8

**Decision:** Mọi mail trigger đều được server **trả lời lại trong đúng thread của nó** (`In-Reply-To` + `References` + subject `Re: {subject của trigger}`), tag `[trả lời trigger]` — cho 3 ca: knob bị từ chối, đã có run đang chạy, và lệnh dừng.

**Alternatives considered:**
- Chỉ ghi vào journal của server (cách cũ) — bị loại: người vận hành không đọc journal của server, và mail chết trong im lặng là mail mà operator chờ hàng giờ (đo trên mailbox thật 2026-11-16).
- Gửi mail **mới** (không phải reply) — bị loại: mỗi lần từ chối là một mail rời trong mailbox ⇒ đúng cái spam mà operator đã phàn.
- Không trả lời, chỉ nới cap `ALPHA_COUNT` — bị loại: cap chỉ là một trong nhiều nguyên nhân refuse; lỗi khác (region lạ, `FIELD_COUNTS` quá lớn) vẫn im lặng.

**Rationale:** Operator giao tiếp qua mail ⇒ lời trả lời cũng phải qua mail, trong cùng một cuộc hội thoại. Đây là cùng nguyên tắc đã dùng cho mail persona và mail tổng kết (mọi mail của một run mang **cùng** subject `Re: BRAIN RUN`).

**Impact on reported results:** Không đổi số liệu alpha. Đổi **hành vi vận hành**: một mail trigger bị từ chối giờ sinh ra 1 mail trả lời trong thread ⇒ mailbox có thêm 1 mail cho mỗi lần refuse. Đây là đánh đổi có chủ ý: im lặng tốn nhiều thời gian của operator hơn một mail.

**Quyết định đi kèm:** mail của server mang header `X-Brain-Trigger: server`, watcher bỏ qua mọi mail mang header đó. Lý do: câu trả lời của server nằm trong cùng thread với trigger, và thân của nó chứa chữ "dừng" — nếu đọc như lệnh thì server **tự dừng** run mà nó vừa khởi động. Đây là cơ chế tự bảo vệ, không phải tuỳ chọn.

**Sentiment:** 8 — ảnh hưởng trực tiếp tới hành vi mà operator quan sát hằng ngày, và có một cái bẫy tự-dừng đã được chặn.

## 2026-11-16T17:13:20Z | methodology | score: 7

**Decision:** Mọi phản hồi của server về mail trigger gửi **in-thread** (`In-Reply-To` + `References` trỏ về Message-ID của mail trigger, subject `Re: <subject gốc>`), và mọi mail của server mang header `X-Brain-Trigger: server` để watcher bỏ qua chính nó.

**Alternatives considered:**
- Gửi mail mới, không reply vào thread — loại bỏ, tạo nhiều mail rời rạc, operator nói rõ không muốn bị spam.
- Không gửi phản hồi khi parse lỗi — loại bỏ, operator không biết vì sao mail bị từ chối (đã xảy ra: mail `ALPHA_COUNT=90` bị báo từ chối im lặng, Message-ID vẫn bị đánh dấu đã xử lý).

**Rationale:** Một run = một luồng hội thoại trong mailbox. Header `X-Brain-Trigger` chặn vòng lặp: reply của server nằm trong thread của mail trigger, nếu watcher đọc cả hai chiều thì lệnh trong body của reply sẽ ra lệnh cho chính nó.

**Impact on reported results:** Không ảnh hưởng số liệu alpha; ảnh hưởng hành vi vận hành. Nếu reviewer muốn mỗi loại mail một subject riêng thì phải đổi `_reply_subject` và bỏ header `X-Brain-Trigger` cùng lúc (nếu không, server tự ra lệnh cho mình).

**Sentiment:** 7 — quyết định vận hành có ảnh hưởng rõ, giải thích được bằng yêu cầu trực tiếp của operator.

## 2026-11-16T17:30:12Z | methodology | score: 6

**Decision:** Mail reply của operator được phân loại là lệnh dừng khi **một dòng** của body, sau khi bỏ dấu câu và so không phân biệt hoa thường, trùng một trong `STOP_PHRASES` — kể cả khi subject của reply là `Re: BRAIN RUN`.

**Alternatives considered:**
- So khớp toàn bộ body bằng `in` — loại bỏ, sẽ khớp nhầm khi body có câu hỏi nhắc tới việc dừng (ví dụ trích dẫn lại lệnh cũ).
- Yêu cầu subject chứa `STOP` — loại bỏ, reply trong thread luôn mang subject của mail gốc.

**Rationale:** Subject của reply là subject của mail được reply, nên lệnh dừng **luôn** nằm ở body. So khớp theo cả dòng giữ đúng ngữ nghĩa "một dòng là một mệnh lệnh" và loại được mail có nhắc tới mà không ra lệnh.

**Impact on reported results:** Không ảnh hưởng số liệu alpha. Rủi ro còn lại: một reply có body chứa đúng dòng "STOP" nhưng ý là hỏi lại → sẽ dừng run. Chấp nhận, vì thiếu lệnh dừng còn tệ hơn.

**Sentiment:** 6 — quyết định hợp lý và có dữ liệu thật để dựa, nhưng chưa có ca lệnh dừng sai để đo.

## 2026-11-16T17:45:00Z | methodology | score: 7

**Decision:** Header `Date` của mọi mail server gửi đi dùng **múi giờ của project** (`const.TZ`, +07), không dùng múi giờ UTC và không để server nhận tự đặt.

**Alternatives considered:**
- Để server nhận đóng dấu — loại bỏ, đo 2026-11-17: mail server nhận đóng dấu `-0800` và mail rơi sang hôm trước trong hộp thư của operator.
- Dùng UTC — loại bỏ, mail sẽ lệch 7 giờ so với mail của operator trong cùng thread, vẫn không nằm cạnh nhau trong danh sách theo ngày.

**Rationale:** Một luồng hội thoại email chỉ đọc được khi các mail trong đó **cùng ngày** theo múi giờ của người đọc. Offset cố định của project giữ được điều đó mà không phụ thuộc cấu hình máy.

**Impact on reported results:** Không ảnh hưởng số liệu alpha. Ảnh hưởng khả năng quan sát của operator: một mail bị lệch ngày là một mail mà operator không tìm thấy — với hệ thống không có log trung tâm, đó là lỗi vận hành nghiêm trọng.

**Sentiment:** 7 — quyết định nhỏ nhưng ảnh hưởng trực tiếp khả năng vận hành từ xa, có bằng chứng đo được.

## 2026-11-16T18:52:53Z | methodology | score: 8

**Decision:** Vòng đời của run được báo cho operator **qua đúng một luồng hội thoại email** (`In-Reply-To` + `References` trỏ về mail trigger, subject `Re: <subject của trigger>`), và mỗi mốc của vòng đời là **một reply** trong luồng đó:

1. Session đã sống → reply "Đã đăng nhập sẵn … Session còn sống: {TTL}s" (TTL của token BRAIN = 4 giờ).
2. Session mới → persona link (qua `PersonaWatcher`), không có reply "đã đăng nhập".
3. Bắt đầu simulate → reply "Bắt đầu simulate." kèm `REGION / FIELD_COUNTS / ALPHA_COUNT / WORKERS`.
4. `BRAIN RUN` khi đang chạy → reply "Một run đang chạy, nên lệnh này không tạo run mới." **trong thread của mail mới** (không ghi đè thread của run đang chạy).
5. "Stop the run" trong thread → dừng graceful, rồi summary + CSV.
6. Persona timeout → **notice text, không CSV** (simulation chưa tồn tại nên không có gì để đính kèm).

**Alternatives considered:**
- Gộp mọi thông báo vào **một** mail duy nhất cuối run — loại bỏ: operator không biết run đã bắt đầu chưa, và phải chờ hàng giờ trong im lặng (run 45 alpha × 2 field count mất hàng giờ).
- Gửi mỗi mốc thành mail mới (không reply) — loại bỏ: đó là spam, đúng thứ operator phản đối.
- Reply "đã đăng nhập" kể cả khi session vừa login mới — loại bỏ: sai thông tin; khi đó persona **đã** được gửi, nói thêm "không cần xác minh persona" là sai.

**Rationale:** Operator vận hành hệ thống từ xa, chỉ có email làm kênh điều khiển. Với kênh duy nhất đó, "một luồng hội thoại" là điều kiện để điều khiển được: mọi phản hồi phải nằm ngay dưới lệnh đã gửi. Nội dung của từng mail được phân biệt bằng **tag ở đầu body** (`[trả lời trigger]`, `[tổng kết run]`, `[run không chạy được]`, `[xác minh persona]`), vì subject phải giữ nguyên để không tách luồng.

**Impact on reported results:** Không ảnh hưởng số liệu alpha. Ảnh hưởng **số lượng mail**: mỗi run giờ sinh tối đa 4–5 mail trong **một** luồng (đăng nhập + bắt đầu simulate + persona nếu có + tổng kết), thay vì nhiều mail rời rạc. Đây là thay đổi hành vi vận hành, cần xác nhận trực quan bằng mail thật sau khi operator ngủ dậy.

**Sentiment:** 8 — đây là hợp đồng vận hành của hệ thống, reviewer của bài báo sẽ hỏi vì sao "email là kênh điều khiển" mà không mô tả được vòng đời.

## 2026-11-16T18:52:53Z | methodology | score: 7

**Decision:** Khi `BRAIN RUN` mới đến trong lúc một run đang chạy, reply "đang có run" được gửi trong **thread của mail mới**, và thread của conversation của run **đang chạy được khôi phục lại** (`restore_mail_thread`).

**Alternatives considered:**
- Trả lời trong thread của run đang chạy — loại bỏ: reply sẽ nằm dưới lệnh của run cũ, và STOP gửi sau đó cũng phải trả lời đúng thread đó (đã có sẵn cơ chế).
- Ghi thread mới và không khôi phục — loại bỏ: mail của run đang chạy (persona, tổng kết) rơi vào thread của một run không tồn tại ⇒ nhiều luồng ⇒ spam.

**Rationale:** Thread là **thuộc tính của lệnh**, không phải của server. Lệnh mới bị từ chối thì lệnh mới không được chiếm thread của lệnh đang có hiệu lực.

**Impact on reported results:** Không ảnh hưởng số liệu alpha. Rủi ro còn lại: nếu `trigger.start()` thất bại vì lý do khác (không phải vì đang chạy), reply "đang có run" vẫn được gửi — chấp nhận, vì `RunTrigger.start()` chỉ trả False khi đã có run.

**Sentiment:** 7 — chi tiết nhỏ nhưng là thứ quyết định luồng hội thoại nào chứa mail nào; đã có sẵn cơ chế `restore_mail_thread` nên chi phí thấp.

## 2026-11-17T01:28:47Z | methodology | score: 8

**Decision:** Chuỗi vận hành "BRAIN RUN → verify persona → chạy 5 phút → Stop the run → 10 phút sau BRAIN RUN nữa" được chấp nhận là **hợp lệ**, với hai điều kiện vận hành mà operator phải biết:

1. **Mail thứ hai phải là mail MỚI (subject `BRAIN RUN`, không có `In-Reply-To`), không phải reply trong luồng cũ.** Watcher bỏ qua mọi mail có `In-Reply-To` (chống vòng lặp tự-trả-lời) ⇒ mail gửi bằng nút Reply của webmail sẽ **không** kích hoạt run thứ hai, và cũng **không** có mail nào báo lỗi.
2. **"10 phút sau" là đủ, nhưng "1 phút sau" thì không.** Lệnh stop là *graceful*: run ngừng sinh expression nhưng chờ các simulation đang chạy trên platform trả kết quả (một slot có thể bị giữ tới `SUBMIT_POLL_TIMEOUT_SECONDS` = 120 s cho một request, và `drain` chờ tới 3600 s). Trong lúc đó run vẫn "sống" ⇒ `RunTrigger.start()` từ chối run mới với lý do "một run đang chạy" và **reply trong thread của mail mới** (đúng như kịch bản).

**Alternatives considered:**
- Cho phép reply trong luồng cũ kích hoạt run — loại bỏ: không phân biệt được "operator muốn chạy lại" với "server trả lời" ⇒ vòng lặp tự kích hoạt. Giữ nguyên nguyên tắc "reply không bao giờ trigger".
- Kill cứng run khi stop (SIGKILL) để lock nhả ngay — loại bỏ: mất CSV của run, đúng thứ operator đã yêu cầu khi stop.
- Báo "còn run đang chạy" bằng mail **không** reply (mail rời) — loại bỏ: phá vỡ quy tắc một luồng hội thoại.

**Rationale:** Cả hai điều kiện đều là hệ quả của hai quyết định đã có (chống loop bằng `In-Reply-To`; stop graceful để giữ CSV), không phải quyết định mới. Chúng chỉ **chưa được nói ra** với operator, và một quyết định vận hành im lặng là một quyết định vận hành sai.

**Impact on reported results:** Không ảnh hưởng số liệu alpha. Rủi ro còn lại: operator gửi mail thứ hai sai cách (reply trong luồng cũ) ⇒ **không có phản hồi nào cả**, và hệ thống trông như đã chết. Đã đo và ghi lại trong `tests/test_second_run_traps.py`.

**Sentiment:** 8 — đây là hợp đồng vận hành của hệ thống; hai cạm bẫy đều im lặng, nên phải nói ra và có test.

## 2026-11-17T01:28:47Z | methodology | score: 7

**Decision:** Chứng minh chuỗi hai-run bằng **integration test với tiến trình con thật** (`tests/test_two_runs_integration.py`), không chỉ bằng test với trigger giả.

**Alternatives considered:**
- Chỉ test với trigger giả — loại bỏ: trigger giả không chứng minh được SIGTERM tới process group làm run kết thúc với exit 143 và lock được nhả, đó là hai điều mà chuỗi của operator phụ thuộc vào.
- Test online với platform thật — loại bỏ: tốn login của ngày và simulation slot của platform cho một câu hỏi về điều khiển.

**Rationale:** Fake platform (`MockBrain`) giữ nguyên toàn bộ client code thật (`BrainLogin`, `SessionGuard`, `SubmitDispatcher`) và chỉ thay phía bên kia socket, nên câu hỏi "run có chết đúng cách không" được trả lời với chi phí bằng 0 login. Exit code 143 là bằng chứng rằng run chết **do bị yêu cầu dừng**, không phải do crash.

**Impact on reported results:** Không ảnh hưởng số liệu alpha. Thời gian của suite tăng khoảng 40 s (2 run thật × ~20 s settle + unwind).

**Sentiment:** 7 — chi phí thấp, bằng chứng mạnh hơn nhiều so với test giả.

## 2026-11-17T10:14:12Z | methodology | score: 6

**Decision:** Câu hỏi `"simulation process"` trong thread được trả lời bằng **snapshot đọc lại từ file**, và câu hỏi **không** huỷ các mail action cũ hơn.

**Alternatives considered:**
- Gửi tín hiệu IPC tới process con để nó tự trả lời — process con không có listener, và thêm socket là thay đổi kiến trúc chỉ để trả lời 1 câu.
- Đếm bằng `ProgressTracker` trong RAM của run — chạy ở process khác, server không đọc được.
- Đọc CSV outcome (`results/<ngày>/*.csv`) — chỉ có alpha đã có verdict, **không** thấy alpha đang bay; trace là nguồn đầy đủ hơn.

**Rationale:** File trace là nguồn duy nhất vừa chứa "đã POST" vừa chứa "đã có kết quả", nên nó cho cả hai số cần thiết. Câu hỏi là **read-only**: nó không thay thế mail action nào, nên `superseded` trả `[]` (nếu không, một "BRAIN RUN" chờ sẽ bị huỷ vì một câu hỏi — mất trigger). STOP vẫn được kiểm **trước** câu hỏi: một mail nói "stop the run" là lệnh dừng, không phải câu hỏi.

**Impact on reported results:** Số liệu trả về là **snapshot của file tại thời điểm reply**, không phải counter thời gian thực của process con — sai số tối đa bằng số alpha ghi trong thời gian giữa lần flush cuối và lúc đọc (vài giây, do flush từng dòng).

**Sentiment:** 6 — lựa chọn có lý do, ảnh hưởng nhỏ đến độ chính xác của con số báo cáo.

## 2026-11-17T13:58:35Z | methodology | score: 7

**Decision:** Log của run (`results/<ngày>/triggered_run.log`) giữ **một dòng progress phẳng mỗi alpha** (`Generating [...]: N/M`) thay vì bar tqdm vẽ lại liên tục; bar tqdm thật chỉ dùng khi stderr là terminal.

**Alternatives considered:**
- `tqdm(disable=not isatty)`: rejected — `disable=True` **không in gì cả**, nên `status_report` mất số "Expression đã sinh: N/M" trong reply "simulation process" (tính năng đã giao ở turn trước).
- `mininterval`/`miniters` lớn để giảm số lần vẽ: rejected — `set_description()` và `pbar.write()` vẫn refresh **không điều kiện**, và padding `\r` vẫn còn.
- Ghi bar vào file riêng (`progress.log`): rejected — thêm một file và một đường đọc, trong khi dòng phẳng đã đủ cho status report.

**Rationale:** Carriage return là **cơ chế của terminal**: nó ghi đè dòng cũ. Khi output bị redirect vào file, cơ chế đó biến thành append ⇒ log phình theo bậc thang. Log là **bản ghi bền** của một run kéo dài vài giờ, nên nó phải đọc được bởi người và bởi máy: một dòng progress mỗi alpha vừa đủ cho cả hai, và giữ **backward compatible** với log format cũ (đọc được cả hai) để run đang chạy lúc deploy không bị đọc sai.

**Impact on reported results:** Không ảnh hưởng số liệu khoa học — chỉ là **định dạng log**. Số "đã sinh" đọc được từ log không đổi (54/90 trước và sau khi deploy, đã verify). Ảnh hưởng duy nhất: dung lượng `triggered_run.log` giảm khoảng 70%, và `status_report` có thêm một nhánh parse (đã có test cho cả hai dạng).

**Sentiment:** 7 — ảnh hưởng cách lưu trữ bằng chứng của run nhưng không đổi số liệu; reviewer sẽ hỏi vì sao log format đổi giữa chừng.

## 2026-11-17T14:30:00Z | methodology | score: 9

**Decision:** Chẩn đoán "STOP nửa tiếng rồi chưa trả CSV" bằng **bằng chứng từ mailbox + trace + platform**. Kết luận: STOP **đã tới và đã có hiệu lực**; run **đang chờ drain** 2 simulation mà platform **không bao giờ cho kết quả**. Đây là **kẹt logic**, không phải "STOP chưa tới".

**Alternatives considered:**
- "STOP chưa tới watcher" — **bị loại trừ bằng chứng**: đọc trực tiếp mailbox (IMAP, 25 mail gần nhất) cho thấy mail `stop the run` (uid 22662, 20:44:23) **có** và server **đã trả lời** (uid 22663, 20:44:55): *"Đã nhận lệnh dừng. Run đang dừng dần"*. `mail_handled.json` sửa đúng lúc 20:44:55 ⇒ watcher đã nhận và đốt mail. (Chẩn đoán đầu tiên của tôi đoán "mail đó không phải STOP" — **sai**, vì lúc đó tôi chỉ nhìn mtime của file chứ không đọc mailbox.)
- "Run bị treo vì `tqdm` spam log" — rejected: log chỉ là output, không điều khiển luồng.
- "Session chết" — rejected: probe trực tiếp `GET /simulations/<id>` bằng token trong `.brain/session.json` trả **HTTP 200** ⇒ session còn sống.
- "Slot kẹt ở `poll_simulation` vô hạn" — **xác nhận**: `poll_simulation()` lặp `while True:` và `timeout` chỉ giới hạn **một** HTTP request, không giới hạn **vòng lặp**.

**Rationale:** Chuỗi bằng chứng đầy đủ:
1. Mailbox: STOP (uid 22662, 20:44:23) → server trả lời (uid 22663, 20:44:55).
2. Mtime `triggered_run.log` = **20:44:55** ⇒ đây là lần ghi cuối của run ⇒ **generation dừng đúng lúc STOP tới** ⇒ SIGTERM **đã** được giao.
3. `submit_trace.log`: 51 POST / 49 POLL done ⇒ **2 sim không bao giờ kết thúc**: `1kbGSa3DX584bi5jdmc4xGA` (POST 18:32:54) và `1nNTGA2oe50ta5tZ1K0idBS` (POST 18:49:36).
4. Probe trực tiếp 2 sim đó (lúc 21:26 và 21:31) trả **HTTP 200 `{"progress":0.1}`** + `Retry-After: 5.0` ⇒ platform **vẫn giữ chúng ở 10%**, không phải client quên.
5. `ps`: 3 thread `_slot` ở `hrtimer_nanosleep` ⇒ 2 slot bị chiếm vô hạn bởi 2 sim kẹt (`poll_simulation` với `timeout=None` ở `_run_slot`, tức `while True`), slot thứ 3 vẫn xử lý việc khác.
6. `SigPnd=0` **không** mâu thuẫn với (2): SIGTERM đã tới và **đã được bắt** (`_install_stop_handler`), nên không còn tín hiệu chờ ⇒ tiến trình đã ở trạng thái unwinding.

**Impact on reported results:** Run **đã dừng đúng** (generation dừng lúc 20:44:55). `session_alphas.csv` của run này **chưa được viết** vì nó chỉ được ghi ở bước summary, **sau** khi drain xong — đúng hành vi thiết kế. Vấn đề thật là **drain không có lối thoát**: `drain_dispatcher` gọi `dispatcher.drain(timeout=3600)` rồi `dispatcher_thread.join()` — `join()` **không có timeout** ⇒ kể cả khi `drain` hết trần (21:44:55) thì `join()` vẫn chờ slot kẹt ⇒ **run không bao giờ thoát**, và `except SystemExit` (đường thoát của SIGTERM) cũng gọi chính `drain_dispatcher` đó ⇒ **tín hiệu dừng không thoát được khỏi chỗ đang chờ**. Đây là **deadlock logic** có thể lặp lại ở mọi run mà platform để lại một simulation treo.

**Sentiment:** 9 — lỗi vận hành thật, lặp lại được, và nằm đúng ở ranh giới giữa "tôn trọng kết quả platform" và "run phải kết thúc". Chưa sửa vì Rule 04/13: đổi hành vi drain là quyết định khoa học/vận hành, phải hỏi operator.

## 2026-11-17T14:50:00Z | methodology | score: 9

**Decision:** Drain của run có **trần thời gian thật**: `SUBMIT_DRAIN_TIMEOUT_SECONDS = 900` (15 phút) dùng cho **cả** `dispatcher.drain(timeout=…)` **và** `dispatcher_thread.join(timeout=…)`. Run luôn kết thúc và luôn viết CSV + gửi mail tổng kết, kể cả khi platform giữ một simulation ở `progress: 0.1` mãi.

**Alternatives considered:**
- `join()` không timeout (bản cũ): rejected — đây chính là lỗi; `drain` có trần nhưng **giá trị trả về bị bỏ qua** nên `join()` vẫn chờ slot kẹt vô hạn.
- SIGKILL sau N giây (bản cũ của `RunTrigger.stop()`): rejected — ném mất CSV của run và mail tổng kết, đúng thứ operator đòi khi họ dừng run.
- Coi một simulation quá hạn là **đã chết** và ghi `submit_error`: rejected theo lựa chọn của operator — giữ nguyên hành vi "tôn trọng kết quả platform"; chỉ thêm trần thời gian.
- Chờ platform mãi (không trần): rejected — run không bao giờ kết thúc.

**Rationale:** Ba tầng lỗi xếp chồng đã được đo trên run thật (2026-11-17): (1) `poll_simulation()` lặp `while True:` — `timeout` chỉ giới hạn **một** HTTP request, không giới hạn **vòng lặp**; (2) `dispatcher.drain(timeout=3600)` có trần nhưng `drain_dispatcher` **bỏ qua** giá trị trả về; (3) `dispatcher_thread.join()` **không có timeout**. Hệ quả: SIGTERM → `except SystemExit` → `drain_dispatcher` → chờ đúng những slot bị kẹt ⇒ **tín hiệu dừng không thoát được khỏi chỗ đang chờ**. Sửa bằng cách cho `join()` **cùng** một ngân sách với `drain`: deadline tính một lần rồi chia cho cả hai, nên tổng thời gian chờ vẫn ≤ 900 s.

**Impact on reported results:** (1) Run **đã dừng đúng** vẫn dừng đúng (generation dừng ngay khi SIGTERM tới) — không đổi. (2) Thay đổi duy nhất: sau STOP, mail tổng kết + CSV về **muộn nhất 15 phút** thay vì **không bao giờ**. (3) Alpha của các simulation treo **không** có trong CSV của run — chúng không sinh ra alpha, và chúng vẫn còn trên platform ⇒ người đọc CSV phải biết rằng "thiếu" có thể do platform treo, không phải do run bỏ sót. (4) Slot là daemon thread ⇒ slot còn kẹt chết cùng tiến trình, không treo tiến trình.

**Sentiment:** 9 — sửa một deadlock logic có thể lặp lại ở mọi run; đổi duy nhất là một trần thời gian, không đổi hành vi khoa học nào.

## 2026-11-17T15:08:30Z | methodology | score: 9

**Decision:** Vòng poll của **một** simulation có trần: `SUBMIT_POLL_BUDGET_SECONDS = 5400` (90 phút) cho **cả vòng lặp**, không chỉ cho một HTTP request. Khi hết trần, slot được trả lại, simulation bị **huỷ trên platform** bằng `DELETE /simulations/{id}`, và alpha được ghi với `outcome=submit_error` (⇒ `submitable.csv`, "thử lại ngày mai") — **không** phải `failed_submit.csv`.

**Alternatives considered:**
- Không thêm trần cho vòng poll (chỉ giữ trần của drain): rejected — drain chỉ cứu được lúc **dừng**; khi run đang chạy, một simulation ở `progress: 0.1` vẫn giữ slot vô hạn và năng suất của run tụt về 1/3 mà không có tín hiệu nào.
- Đặt trần thấp hơn (ví dụ 30 phút): rejected — 30 phút **cắt ngang** những simulation thật (p90 = 16 phút, p99 = 34 phút) ⇒ mất alpha hợp lệ.
- Đặt trần cao hơn (ví dụ 4 giờ): rejected — trần phải ngắn hơn đáng kể so với thời gian treo quan sát được (3 giờ) để còn tác dụng.
- Bỏ đi simulation thay vì huỷ: rejected — một simulation còn nằm trong queue của platform **chiếm 1 slot đồng thời** (trần đo được: 7), nên mọi simulation mới của run phải trả giá bằng `429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED` (đúng như log 2026-11-17 09:31→09:42).
- Ghi `failed_submit.csv` (alpha bị xem là hỏng): rejected — đây là lỗi **hệ thống** của platform, biểu thức của alpha không sai; `failed_submit.csv` là "alpha không đủ tốt", còn `submitable.csv` là "lỗi hệ thống, thử lại".

**Rationale:** Ngân sách 90 phút được chọn từ **đo thật**: 394 simulation đã hoàn tất trên 3 run (2026-11-15..17) có p50 = 7 phút, p90 = 16, p99 = 34, **max = 67 phút**. 90 phút cao hơn simulation chậm nhất từng đo khoảng 1/3 ⇒ **không bao giờ cắt ngang một simulation platform đang thực sự làm việc**. Ranh giới vận hành: đo được `DELETE /simulations/<id>` → `HTTP 200`, `GET` lại → `404` ⇒ huỷ là **thật**, không phải bỏ rơi.

**Impact on reported results:** (1) Alpha của một simulation vượt trần **không** có trong CSV của run ⇒ người đọc phải biết "thiếu" có thể do platform treo. (2) Row của nó là `submit_error` ⇒ `submitable.csv`, tức **được thử lại ngày mai**; nó không đếm vào `failed_submit.csv` (alpha hỏng) nên **không** làm sai thống kê "alpha không đủ tốt". (3) Các simulation bị huỷ **không** còn chiếm slot của platform ⇒ năng suất của các run sau không còn bị 429 do tàn dư của run trước. (4) Không đổi gì ở hành vi khoa học: alpha nào có đủ điều kiện thì vẫn được đo, check và submit như cũ.

**Sentiment:** 9 — sửa tầng gốc của lỗi treo (thay vì chỉ chặn hậu quả lúc dừng), và con số 90 phút có căn cứ đo 394 simulation thật chứ không phải chọn cảm tính.

## 2026-11-17T16:06:31Z | methodology | score: 7

**Decision:** Gỡ toàn bộ code Cloudflare Tunnel khỏi `main.py` và coi là dead code. Cụ thể: xóa `import re`, `CLOUDFLARED`, `tunnel_command()`, `tunnel_url_from_log()`, `start_tunnel()`, tham số `tunnel=` của `serve()`, cờ `--tunnel`; đổi `tests/test_tunnel_and_service.py` → `tests/test_service.py` (chỉ còn test systemd unit); xóa 3 test tunnel trong `tests/test_trigger_server.py`.

**Alternatives considered:**
- Giữ code, chỉ không bật — bị loại: dead code vẫn được test, còn test thì vẫn cảm giác "tính năng có sẵn", và `import re` + subprocess management vẫn nằm trong đường chính.
- Dùng tunnel làm đường trigger chính — bị loại: trigger thật đã chạy ổn qua mail (IMAP outbound, port 993), CGNAT không chặn outbound nên không cần đường vào nào cả.

**Rationale:** Máy sau VNPT CGNAT ⇒ không nhận inbound được. Nhưng trigger qua mail là kết nối **outbound** ra IMAP server nên NAT không chặn được ⇒ toàn bộ giá trị của tunnel (một đường inbound) không dùng tới trong vòng kín thực tế. Đây là điều kiện hạ tầng đã đo (probe từ 3 node nước ngoài ⇒ "Connection refused") và giờ đã được đổi bằng một cơ chế khác không cần inbound.

**Impact on reported results:** Không đổi gì về khoa học — `Functions/` và pipeline không bị đụng tới, chỉ tầng trigger. Hệ quả duy nhất là mất khả năng gọi `POST /run` bằng `curl` từ ngoài; hiện vẫn gọi được qua `127.0.0.1` và qua mail. Nếu sau này cần lại đường vào từ xa thì phải dựng lại từ đầu (và cân nhắc tunnel có tên + domain thay vì URL ngẫu nhiên `trycloudflare.com`).

**Sentiment:** 7 — quyết định xóa dead code đúng hướng và có lý do hạ tầng đo được, nhưng nó là quyết định về khả năng vận hành (operational), không ảnh hưởng số liệu báo cáo.

## 2026-11-17T19:02:07Z | methodology | score: 7

**Decision:** `main.py` giữ vai trò **composition root + API facade**, không phải "file rỗng". Các tên mà test đã dùng (`main.parse_mail_knobs`, `main._run_the_pipeline`, `main.CatalogBuilder`, `main.os`) được giữ lại bằng alias tới đúng object trong `Functions/`, không phải bằng bản sao.

**Alternatives considered:**
- Sửa hết test cho khớp cấu trúc mới — bị loại: 114 test fail, thay đổi lớn không liên quan tới mục tiêu refactor, và làm mất tín hiệu "hành vi có đổi không".
- Copy logic vào `main.py` (vi phạm yêu cầu) — bị loại: tạo hai nguồn sự thật.
- Alias + wrapper + DI như đã làm — được chọn: một nguồn sự thật, seam của test giữ nguyên.

**Rationale:** "Không đổi hành vi" trong một codebase có test nghĩa là **contract của test không đổi**, không chỉ output giống nhau. Run thật có random draw (scope, operator, tham số) nên không deterministic — kiểm chứng hành vi phải dựa vào test suite, không phải diff stdout.

**Impact on reported results:** không đổi số nào. Lỗi 2 test integration có sẵn là do selector của test (`results.glob("*/")` khớp folder state `.brain` trước folder ngày) — đã sửa selector, không sửa code production.

**Sentiment:** 7 — nguyên tắc "seam của test là hợp đồng" đáng ghi vào tài liệu vì nó quyết định toàn bộ hình dạng của refactor.


## 2026-11-18T13:58:42Z | methodology | score: 8

**Decision:** Không sửa gì — chẩn đoán và báo cáo trước, chờ user chọn hướng sửa.

**Alternatives considered:**
- Sửa `PROACTIVE_MAX_FAILURES` 1 → 3: chữa triệu chứng, không chữa "operator không kịp bấm link trong 240s".
- Gửi lại link persona khi file bị xoá sau timeout: giữ `tracker.persona_url` (đã có sẵn trong `LoginTracker._remember_persona_url`) và cho `PersonaWatcher` gửi lại link cũ — nhưng link đó đã chết (platform hết hạn sau ~4 phút, đo 2026-11-11).
- Tách `disabled` (watchdog ngừng renew) khỏi `halt` (run dừng) + backoff hồi lại: giữ đúng ý nghĩa "một lần fail thì đừng spam login" mà vẫn cho watchdog cơ hội sống.

**Rationale:** `PERSONA_TIMEOUT_SECONDS = 240` là **lifetime của link** (đo trên platform 2026-11-11: trang Persona trả "Session expired" sau ~4 phút), không phải ngân sách kiên nhẫn. Nên "chờ lâu hơn" không cứu được; chỉ "gửi link mới" mới cứu được, và link mới tốn một login.

**Impact on reported results:** Run 2026-11-18 11:14→15:10 đã sinh đủ 90/90 expression, 87/90 alpha đưa lên platform, 86 có kết quả, 1 alpha eligible (sharpe 1.0) nhưng **0 được submit** vì quota/điều kiện. Nếu watchdog sống sót qua lần click-miss, run này đã có thể submit được alpha đó.

**Sentiment:** 8 — ảnh hưởng trực tiếp tới số alpha submit được; quyết định cần defensible bằng số đo trên platform, không phải bằng suy đoán.

## 2026-11-18T14:50:00Z | methodology | score: 9

**Decision:** Hạn ngạch của cơ chế renew session đổi từ **"số lần fail liên tiếp"** sang **"số login trong ngày"** (`LOGIN_DAILY_LIMIT = 15`), và ngưỡng renew nâng từ 1000s lên 3600s.

**Alternatives considered:**
- Tăng `PROACTIVE_MAX_FAILURES` 1 → 3: vẫn giữ "một chuỗi fail đủ dài thì chết", vẫn mất trạng thái sau một chuỗi tốt, và không giải quyết việc không đủ runway.
- Hạ `PERSONA_TIMEOUT_SECONDS` (chờ lâu hơn để operator kịp bấm): sai — 240s là **lifetime của link** trên platform (đo 2026-11-11), chờ lâu hơn không tạo ra link sống.
- Gửi lại link cũ sau khi file bị xoá: link đó đã chết trên server.
- **Chọn:** watchdog luôn hồi sinh sau cooldown + ngưỡng 3600s để mỗi lần thử có đủ thời gian cho operator phản ứng, và budget ngày là giới hạn duy nhất.

**Rationale:** `LOGIN_DAILY_LIMIT = 15` đã có sẵn trong `LoginCounter` — nó bảo vệ đúng tài nguyên bị tiêu (số lần đăng nhập platform), còn `PROACTIVE_MAX_FAILURES` bảo vệ cái không cần bảo vệ (một lần click chậm) bằng cách giết watchdog. Ngưỡng 3600s = 1h: token sống 4h, nên vẫn còn ≥3h cho run sau mỗi lần renew, và một lần click-miss vẫn còn thời gian cho lần thứ hai.

**Impact on reported results:** Run 2026-11-18 11:14→15:10 sinh 90/90 expression, 87/90 alpha lên platform, 86 có kết quả, 1 alpha eligible (sharpe 1.0) nhưng **0 submit** được do quota/điều kiện. Với watchdog sống sót qua lần click-miss, run này có thể đã submit được alpha đó — nên con số submit của các run sau **không so sánh được** với run này. Số liệu alpha sinh ra / evaluation không đổi.

**Sentiment:** 9 — thay đổi này quyết định trực tiếp có submit được alpha hay không; và nó làm lộ ra một caveat khi đọc lại kết quả cũ.

## 2026-11-18T15:12:00Z | methodology | score: 7

**Decision:** Khi đối chiếu một sự cố với lịch sử git, phải phân biệt **HEAD** (đã commit) với **working tree** (chưa commit) trước khi kết luận "code đã chạy là phiên bản nào".

**Alternatives considered:**
- Chỉ tin `git show HEAD` — bị loại: `HEAD` có `PROACTIVE_MAX_FAILURES = 3` và **không** có `_stop_the_run`, trong khi code chạy lúc 11:14 có `= 1` và `_stop_the_run` (theo diary 2026-11-15 08:52Z, và transcript trích dẫn `main.py:620`).
- Chỉ tin diary/transcript — bị loại: diary là ghi chép, không phải bằng chứng cấp hành vi.

**Rationale:** Repo này có một working tree lớn chưa commit (refactor `main.py` → `Functions/`, ~178 dòng thêm / 185 dòng xoá ở `main.py`). Chẩn đoán dựa trên HEAD sẽ trỏ nhầm vào một phiên bản đã bị thay. Cách đúng: đối chiếu **cả hai** — `git show HEAD:<file>` cho phiên bản đã commit, và transcript/diary cho phiên bản thực thi.

**Impact on reported results:** không đổi kết luận về run 2026-11-18 (chẩn đoán vẫn đúng cho code chạy lúc 11:14), nhưng **thay đổi** lý do tại sao diff chưa commit phải được xem lại: chứa cơ chế `PROACTIVE_MAX_FAILURES = 1` + `_stop_the_run` đã bị gỡ trong bản fix này.

**Sentiment:** 7 — reviewer sẽ hỏi "phiên bản code nào thực sự chạy?"; câu trả lời phải có bằng chứng ở cả hai phía.

## 2026-11-18T17:05:00Z | methodology | score: 8

**Decision:** Cây kết quả (`results/<YYYY-MM-DD>/`) được tách theo **ngày UTC+7 lúc import** của tiến trình, còn **file quota submit** ở gốc cây (`results/submit_quota.log`), và **state dir** (`BRAIN_STATE_DIR`) là đường dẫn đọc từ môi trường tại import.

**Alternatives considered:**
- Một file CSV cho tất cả các ngày — bị loại: `SessionReport.rows()` lọc theo `simulated_at >= session_start` nên file chung vẫn cho kết quả đúng, nhưng file phình theo thời gian và đọc lại toàn bộ lịch sử mỗi lần gửi mail tổng kết.
- Folder theo ngày cho cả quota log — bị loại: cửa sổ quota 24 h neo ở 15:00 UTC+7 **cắt qua nửa đêm**, nên một file/ngày cho phép một run trước 15:00 và một run sau 15:00 cùng thấy quota đầy ⇒ 8 submit/ngày với trần 4.
- `STATE_DIR` đọc lại ở mỗi lần gọi hàm — bị loại cho hằng số: phần lớn nơi dùng đã đọc `const.STATE_DIR` tại call time (`Functions/notify/state.py::_thread_path`), nhưng `RUN_LOCK_PATH` (`Functions/trigger/process.py`) lại đóng băng lúc import ⇒ hai bên của cùng một state dir có thể trỏ vào hai chỗ khác nhau sau khi test monkeypatch. Đã ghi nhận, chưa sửa (cần quyết định của user).

**Rationale:** Quy ước ngày của dự án là UTC+7 (`const.TZ`), và `daily_results_dir()` lấy ngày theo `datetime.now(TZ)` ⇒ một run bắt đầu 23:50 và kết thúc 00:10 ghi vào folder của ngày nó **bắt đầu**, không phải ngày nó kết thúc. Việc import `constants` xảy ra đúng lúc tiến trình run khởi động ⇒ mốc ngày = mốc bắt đầu run, đúng như tài liệu. Hệ quả bất tiện: `RUN_LOCK_PATH` và `SessionWatchdog.threshold` (default-arg) đóng băng giá trị lúc import ⇒ monkeypatch `const` **không** đổi chúng; test phải truyền tham số tường minh.

**Impact on reported results:** không đổi số liệu alpha nào. Nhưng nó đổi **cách đọc lại kết quả**: `status_report.run_metrics()` lọc trace của ngày bằng mốc `started_at`, và `SessionReport.rows()` lọc CSV của ngày bằng `simulated_at` — nếu một file kết quả bị đọc từ folder sai ngày, báo cáo tổng kết sẽ **rỗng** mà không báo lỗi.

**Sentiment:** 8 — câu hỏi "file kết quả của ngày nào?" không có câu trả lời duy nhất trong codebase (folder theo ngày cho CSV, gốc cây cho quota, import-time cho lock path); reviewer sẽ hỏi ngay.

## 2026-11-18T17:53:30Z | methodology | score: 8

**Decision:** Khi drain của run hết trần mà vẫn còn simulation treo trên platform, run **huỷ chúng** (`DELETE /simulations/{id}`) và ghi mỗi cái thành một row `outcome=submit_error` (⇒ `submitable.csv`, "thử lại ngày mai").

**Alternatives considered:**
- Nâng `SUBMIT_DRAIN_TIMEOUT_SECONDS` lên ≥ 5400 s để poll budget kịp hết hạn trước — bị loại: đổi lại vấn đề gốc (operator dừng run rồi chờ 90 phút), và `Docs/system/notify/notify.md` §15.1 ghi rõ đó là điều đã xảy ra ngày 2026-11-17.
- Để nguyên, chỉ ghi nhận — bị loại: cơ chế "chống treo" (`cancel_simulation`) tồn tại nhưng **không bao giờ được gọi** trong đúng kịch bản nó sinh ra; simulation treo giữ 1 trong 7 slot đồng thời của platform ⇒ mọi simulation mới của run sau trả giá bằng 429.
- Huỷ nhưng **không** viết row — bị loại: bất định (slot có thể hoặc không viết row trước lúc tiến trình thoài) ⇒ CSV của run không tái lập được. Viết row trong `cancel_pending()` làm kết quả **tất định**.
- Huỷ và ghi row vào `failed_submit.csv` — bị loại: đây là lỗi **hệ thống** (biểu thức của alpha không sai), cùng phân loại với nhánh "poll budget hết hạn".

**Rationale:** Bất biến của dự án là "mỗi alpha một dòng, và một lỗi hệ thống không bao giờ nằm trong `failed_submit.csv`". `submit_error` ⇒ `submitable.csv` là phân loại đúng, và cho phép run hôm sau thử lại mà không mất dấu vết. Claim của `registry` được lấy **trước** khi huỷ nên mỗi simulation có **đúng một** dòng, kể cả khi slot đang poll nó đúng lúc đó.

**Impact on reported results:** Số alpha **được đo** (có metrics, có sharpe) của một run không đổi. Số **dòng trong CSV** của run bị dừng với simulation treo **tăng** (trước: 0 dòng cho các alpha treo; sau: 1 dòng `submit_error` cho mỗi cái). Tức là "alphas processed" trong `run summary` của một run bị dừng sẽ **cao hơn** trước đây, dù số alpha thực sự sinh ra không đổi ⇒ **không so sánh được** giữa hai nhóm run (run bị dừng với treo vs run tự nhiên kết thúc). Ngoài ra: sau khi huỷ, platform **không còn** giữ slot đồng thời cho các simulation treo đó ⇒ run kế tiếp không còn trả giá bằng 429 vì lý do này.

**Sentiment:** 8 — thay đổi này ảnh hưởng trực tiếp một số liệu báo cáo (số dòng CSV của run bị dừng) và thay đổi hành vi quan sát được của platform (slot đồng thời được giải phóng sớm hơn).

## 2026-11-19T09:56:00Z | methodology | score: 9

**Decision:** Một simulation bị **huỷ** trên platform (`DELETE /simulations/{id}` → HTTP 200) được ghi với outcome mới `simulation_cancelled` ⇒ **`failed_submit.csv`**, không phải `submitable.csv`.

**Alternatives considered:**
- Giữ `submit_error` ⇒ `submitable.csv` (bản cũ): rejected — `submitable.csv` có contract là **mọi dòng đều là một alpha đã tồn tại** (có `alpha_id`) và chỉ đang chờ quota/submit. Một simulation đã bị xoá **không có alpha**, và ngày mai pipeline sinh expression **ngẫu nhiên mới** chứ không thử lại alpha đã xoá ⇒ lý do "Thử lại ngày mai" là sai thực tế.
- Dùng lại `simulation_error`: rejected — `simulation_error` là lỗi **POST** thất bại (platform không nhận payload); `simulation_cancelled` là simulation **đã chạy** rồi bị xoá. Hai sự kiện khác nhau, reviewer sẽ hỏi vì sao log gộp.
- Để nguyên `submit_error` nhưng sửa câu reason: rejected — sửa câu chữ mà giữ sai **file** thì vẫn sai; file là thứ máy đọc để quyết định, và một dòng không có `alpha_id` trong `submitable.csv` thì không submit được.

**Rationale:** Ranh giới của `submitable.csv` là "alpha tồn tại, chờ submit"; ranh giới của `failed_submit.csv` là "không có alpha". Câu hỏi quyết định không phải "lỗi hệ thống hay lỗi alpha" (cả hai là lỗi hệ thống ở đây) mà là **"ngày mai có gì để submit không"** — câu trả lời là không ⇒ row thuộc `failed_submit.csv`. Nhánh `timeout` (poll request timeout / 503) giữ nguyên `submit_error` ⇒ `submitable.csv`, vì ở đó simulation **còn sống** trên platform và alpha **có thể** còn được sinh ra.

**Impact on reported results:** Run 2026-11-19: `session_submitable.csv` (2 dòng) → xoá; 2 dòng chuyển vào `session_failed_submit.csv` với `outcome=simulation_cancelled` (tổng `failed_submit.csv`: 4 → 6 dòng). Tổng số alpha của run **không đổi** (6), quota **không đổi** (0/4). Chỉ có **phân nhánh** thay đổi. Nếu sau này trả `SUBMIT_DRAIN_TIMEOUT_SECONDS` về 900 s thì đây là hàng mẫu để đối chiếu.

**Sentiment:** 9 — sửa một contract bị vi phạm ngầm trong 2 file kết quả; câu hỏi "ngày mai có gì để submit không" là câu hỏi đúng, và nó áp dụng cho mọi outcome không có `alpha_id`.

## 2026-11-19T09:56:00Z | methodology | score: 8

**Decision:** Trần drain (`SUBMIT_DRAIN_TIMEOUT_SECONDS` = 900 s) được đo từ lúc drain **bắt đầu** (mốc chung cho mọi simulation), không phải từ lúc từng simulation được POST.

**Alternatives considered:**
- Trừ riêng thời gian đã chạy của từng simulation (deadline cá nhân = POST time + 900 s): đúng hơn về mặt mất alpha, nhưng làm trần drain **không còn là trần** — một simulation được POST sau khi drain bắt đầu sẽ có deadline riêng chưa tới, nên `drain()` không bao giờ hết trần ⇒ mất chính cái cơ chế chống treo của §15.1.
- Nâng trần drain lên ≥ trần poll (5400 s): rejected — đổi lại vấn đề gốc (operator dừng run rồi chờ 90 phút), và `Docs/system/notify/notify.md` §15.1 ghi rõ đó là điều đã xảy ra ngày 2026-11-17.
- Giữ nguyên 900 s: giữ được cơ chế chống treo, nhưng vẫn giết simulation đang chạy bình thường ⇒ **mất alpha thật** (2 alpha ngày 2026-11-19).

**Rationale:** Đo trên 394 simulation đã hoàn tất (2026-11-15..17): p50 = 7 phút, p90 = 16, p99 = 34, max = 67. Run 2026-11-19: deadline chung của drain = 10:31:47; alpha #4 bị huỷ ở 9.5 phút, alpha #5 ở 6.6 phút — cả hai **dưới p90**, tức là cả hai còn đang chạy bình thường và bị giết oan. Một trần chung theo thời điểm drain bắt đầu là trần **tương đối** với từng simulation: càng được POST muộn thì càng bị cắt sớm.

**Impact on reported results:** Chưa thay đổi hành vi — đây là **phát hiện**, chưa phải quyết định đã áp dụng. Cần operator chọn giữa (a) trần chung 900 s, (b) trần cá nhân theo POST time nhưng có trần tổng, (c) trần drain dài hơn.

**Sentiment:** 8 — reviewer sẽ hỏi "vì sao 2 simulation mới 6 phút bị giết trong khi p50 là 7 phút"; câu trả lời nằm ở việc deadline là **chung**, không phải **riêng**.

## 2026-11-19T16:30:00Z | methodology | score: 9

**Decision:** Deadline của một simulation được tính từ **lúc chính nó được POST** (`SUBMIT_SIMULATION_DEADLINE_SECONDS` = 2700 s = 45 phút), tách khỏi trần cứng của drain (`SUBMIT_DRAIN_TIMEOUT_SECONDS` = 3600 s = 60 phút). Deadline riêng quyết định trong hầu hết các ca; trần cứng chỉ cắt cái đuôi.

**Alternatives considered:**
- Deadline chung của drain (bản cũ, 900 s): rejected — đã chứng minh hỏng trên run thật: 2 alpha khoẻ (9.5 và 6.6 phút, dưới p50 = 7 phút của platform) bị huỷ vì deadline của drain tới trước.
- Deadline riêng nhưng **không** có trần cứng: rejected — một run có nhiều alpha sẽ kéo drain ra không xác định; operator không có con số để chờ.
- Deadline riêng = 3600 s, trần cứng = 5400 s: rejected — trần cứng 90 phút là trả lại đúng cái đã xảy ra ngày 2026-11-17 (operator dừng run rồi chờ 90 phút).
- Deadline riêng = 3600 s, trần cứng = 3600 s: rejected — bằng nhau thì trần cứng không bao giờ là "cứng hơn", và test thứ tự sẽ fail.
- Deadline riêng = 1800 s (30 phút): rejected — dưới p99 = 34 phút của runtime đo được ⇒ cắt ngang simulation thật.
- Deadline riêng = 2700 s (45 phút): **chọn** — trên p99 = 34 phút ⇒ không cắt ngang simulation platform đang làm việc; max = 67 phút là ngoại lệ đơn lẻ, được trần cứng 60 phút bảo vệ.

**Rationale:** Nguyên tắc: **mọi deadline phải trỏ về đúng thứ nó bảo vệ**. Deadline của một simulation phải trỏ về *thời gian sống của simulation đó* (đo từ POST), không phải *thời gian của drain* — nếu không, thứ bị cắt oan là cái được POST muộn nhất, tức là cái vừa mới bắt đầu. Trần cứng của drain trả lời câu hỏi khác: "operator chờ tối đa bao lâu", nên nó là trần **tuyệt đối** cho mọi thứ.

**Impact on reported results:** Run 2026-11-19 chạy lại với code này sẽ: alpha #4 (POST 10:22:16) và #5 (POST 10:25:08) được chờ tới 11:07:16 và 11:10:08 thay vì bị huỷ lúc 10:31:47 ⇒ 2 alpha có thể lọt qua p50. Trần cứng 60 phút thay cho 15 ⇒ operator chờ tối đa 60 phút thay vì 15, nhưng thực tế run kết thúc sớm hơn vì deadline riêng quyết định. **Đây là thay đổi thời gian, không phải thay đổi số liệu** — không có alpha nào được thêm/bớt khỏi tập kết quả, chỉ là 2 alpha bị mất sẽ không còn bị mất.

**Sentiment:** 9 — reviewer sẽ hỏi "deadline của ai?"; câu trả lời ("của chính simulation đó, đo từ lúc nó được POST") là thứ phân biệt một deadline thật với một deadline chung.

## 2026-11-19T16:30:00Z | methodology | score: 7

**Decision:** Trần của vòng poll được kiểm **sau** mỗi lần poll trả về "đang chạy", không phải **trước** request.

**Alternatives considered:**
- Kiểm trước request (bản cũ): rejected — một simulation vừa xong đúng lúc hết hạn sẽ bị vứt đi mà alpha của nó **đã tồn tại** trên platform ⇒ mất alpha một cách im lặng, và alpha đó không ai lấy measurement.
- Kiểm sau khi nhận "đang chạy": **chọn** — alpha đã xong luôn được đọc ra; chỉ khi platform còn nói "đang chạy" mới tính là hết hạn.

**Rationale:** Thứ tự "kiểm deadline" và "đọc kết quả" quyết định có mất alpha hay không. Deadline là điều kiện để **tiếp tục chờ**, không phải điều kiện để **bỏ qua kết quả đã có**.

**Impact on reported results:** Không ảnh hưởng số đã báo. Nó chỉ ảnh hưởng biên: một alpha xong trong khoảnh 1 giây quanh mốc hạn.

**Sentiment:** 7 — thứ tự kiểm tra trong một vòng poll, nhỏ nhưng quyết định có mất alpha hay không.

## 2026-11-19T17:26:30Z | methodology | score: 8

**Decision:** Một submission chỉ được coi là thành công khi **record của chính alpha** xác nhận: `status == "ACTIVE"`, `dateSubmitted != null`, `stage == "OS"`. HTTP 200/201/202/303/503 của `POST /alphas/{id}/submit` và của long poll `GET /alphas/{id}/submit` **không** phải verdict.

**Alternatives considered:**
- Tin HTTP 200 của long poll ⇒ rejected: 200 chỉ nghĩa là platform **nhận** request; 202 nghĩa là còn đang xử lý; 503 nghĩa là còn trong queue. Ba trạng thái này bị gộp làm một trong code cũ, và cả ba đều có thể đi kèm alpha **chưa** ACTIVE.
- Chỉ dùng `GET /alphas/{id}` mà không poll `/submit` ⇒ rejected: `SELF_CORRELATION` chỉ có verdict trong long poll của `/submit` (`GET /alphas/{id}` giữ PENDING vĩnh viễn — đã quan sát trên alpha thật `results/2026-11-19/alphas/78YjmLP8.json`). Cần cả hai.
- Không xác minh, chỉ ghi log 3 field ⇒ rejected: khi đó `success_submit.csv` vẫn ghi "submitted" cho một alpha chưa lên platform, và **quota bị commit oan** — quota 4/ngày là tài nguyên hữu hạn.

**Rationale:** Quota 4/ngày là tài nguyên hữu hạn và không thể hoàn tác. Một alpha chưa được xác minh thì **không có bằng chứng** rằng nó đã lên platform ⇒ không được commit quota. Ba field lấy từ SDK cộng đồng (2026-08-30), **không** phải spec chính thức; nhưng chúng là trạng thái mà chính record của alpha đọc ra, nên client **tự kiểm chứng** được thay vì tin lời của endpoint.

**Impact on reported results:** `success_submit.csv` giờ chỉ chứa alpha **thật sự** ACTIVE/OS. Alpha mà platform nhận nhưng không xác minh được rơi vào `submitable.csv` với `outcome=submit_indeterminate` — có `alpha_id` nên vẫn submit lại được, và **không** tốn quota. Số "submitted" trong mail tổng kết có thể **thấp hơn** trước đây trong các run mà platform trả 200 sớm: đó là số đúng, không phải số giảm.

**Sentiment:** 8 — đổi trực tiếp định nghĩa "đã submit" và cách quota bị tiêu; đây là ranh giới quyền lực giữa "client tin platform" và "client tự xác minh".

## 2026-11-19T19:20:37Z | methodology | score: 9

**Decision:** Xác lập ngưỡng pass thật của account (GLB/delay1) bằng dữ liệu 493 alpha đã lưu, thay vì dùng ngưỡng cộng đồng: `LOW_SHARPE` = **1.58**, `IS_LADDER_SHARPE` = **1.58**, `LOW_FITNESS` = **1.0**, `LOW_GLB_*_SHARPE` = **1.0** (mỗi khu vực AMER/EMEA/APAC), `LOW_TURNOVER` = 0.01, `HIGH_TURNOVER` = 0.7, `CONCENTRATED_WEIGHT` = 0.1. `LOW_SUB_UNIVERSE_SHARPE` không cố định: limit = **0.592 × sharpe** (hệ số 0.998, resid std 0.019 trên n=478) — tức ngưỡng scale theo sharpe, nên một alpha sharpe thấp vẫn có thể qua được check này.

**Alternatives considered:**
- Dùng ngưỡng cộng đồng 1.25 (SKILL.md của QuantML) — tương đương, nhưng không giải thích vì sao alpha sharpe 1.32 vẫn FAIL.
- Hardcode 1.58 vào code — sai về mặt phương pháp: ngưỡng là thuộc tính của account/region, đọc được từ payload check của chính platform (`limit` trong `is.checks[]`), không phải hằng số nghiệp vụ.

**Rationale:** `is.checks[]` của platform trả về `limit` cho từng check; đọc trực tiếp giá trị này là nguồn chân lý (đúng tinh thần "BRAIN là thẩm phán" của tài liệu cộng đồng). Ba hệ quả định lượng từ 992 alpha đã đo:
1. Chỉ **3/493** alpha (0.6%) qua được toàn bộ hard check.
2. **99.2%** alpha bị loại ở local gate `SUBMIT_SHARPE_THRESHOLD = 1.0` mà không bao giờ tới check — trong khi `LOW_SHARPE` thật là 1.58, nên 23 alpha có sharpe trong [1.0, 1.58) đã tốn 1 slot rồi chết chắc chắn.
3. Fitness là **không độc lập với turnover** khi TO ≥ 12.5%: vì `returns = 500 × turnover × margin` (R² = 1.000, n=493), nên `fitness = sharpe × sqrt(500 × |margin|)`. Muốn fitness ≥ 1.0 ở sharpe 1.58 cần `|margin| ≥ 8.0e-4`; ở sharpe 2.0 cần `|margin| ≥ 5.0e-4`. Trung vị |margin| của các alpha đã đo chỉ là 1.9e-4 → đây là nút thắt thật, không phải turnover.

**Impact on reported results:** Mọi con số "yield" của dự án hiện tại (1/992 submit thành công) bị undercount và đồng thời bị lãng phí slot. Đổi ngưỡng local gate lên 1.58 + dùng `|margin|` làm tín hiệu định hướng sẽ thay đổi cả tỷ lệ pass lẫn phân bổ quota.

**Sentiment:** 9 — đây là số liệu đo trên account thật của chính dự án, thay thế một giả định sai đang tốn ~99% slot simulation.

## 2026-11-19T19:21:00Z | methodology | score: 8

**Decision:** `divide` trong generator phải được coi là **phép chia phần sở hữu** (`x / (x + y + eps)`), không phải phép chia tỷ lệ (`x / y`), và cách thứ hai **không được sinh ra** nếu muốn expression có ý nghĩa kinh tế.

**Alternatives considered:**
- Giữ `divide(a, b + a + 0.0001)` vì builder đã ghi chú "platform raise khi mẫu bằng 0" — giữ nguyên nhưng ghi nhận là **không phải** ratio idiom của cộng đồng.
- Sửa thành `divide(a, b + 0.0001)` — chưa làm vì Rule 04/09: thay đổi semantics của operator đã có là thay đổi hành vi khoa học, phải nói trước với user.

**Rationale:** Đo trên 992 expression đã sinh: **126** dùng dạng "share", **0** dùng dạng ratio thật. Trong khi `divide(a, b + a + eps)` luôn nằm trong (0,1) và bị nghẽn khi `a` và `b` cùng dấu, `divide(a, b)` là idiom "Pattern A — RATIO" mà cộng đồng (Khdeng/Alpha_Construction_Methodology §Pattern A) xếp là nền tảng: `rank(earnings/cap)`, `rank(sales/assets)`, `rank(cashflow_op/enterprise_value)`. Mất idiom này là mất một nhóm họ alpha hoàn toàn khác cơ chế.

**Impact on reported results:** Đây là một trong những lý do generator hiện tại sinh ra ít signal có Sharpe cao: mọi phép "so sánh hai đại lượng" đều bị biến thành "so sánh tỷ trọng", vốn bị mất cả tín hiệu lẫn nghĩa.

**Sentiment:** 8 — reviewer sẽ hỏi ngay "ratio idiom của cộng đồng ở đâu trong corpus của bạn", và câu trả lời là "ở đây, 0/992".

## 2026-11-19T19:22:00Z | methodology | score: 7

**Decision:** Không dùng `MIN_VALUE_SCORE`/`MAX_VALUE_SCORE` như bộ lọc chất lượng field nữa; thay bằng **phân tầng theo `categoryid`** khi vẽ field.

**Alternatives considered:**
- Giữ `MIN_VALUE_SCORE=1, MAX_VALUE_SCORE=4` — đo được trên GLB MATRIX: 92.5% field nằm trong [1,4), nên bộ lọc gần như không lọc gì cả; đây là bộ lọc giả.
- Lọc theo `dataset_valueScore` cao hơn — tương tự, score phân bố chỉ 1..4.

**Rationale:** Đo trên 992 alpha đã sinh, phân bố category: model 37.0%, analyst 30.8%, other 21.7%, news 3.2%, pv 3.2%, fundamental **2.7%**. Nhưng SKILL.md của QuantML (nguồn cộng đồng được cite trong tài liệu dự án) báo cáo tỉ lệ pass theo loại dữ liệu: **fundamental 40% > mixed 12.7% > pure technical 5.3% > khác 0%**. Generator hiện tại đang rút ngẫu nhiên đều theo dòng → mảng lớn chiếm ưu thế → đúng vào vùng tỉ lệ pass thấp nhất. Đây là nguyên nhân gốc của yield 0.6%, không phải thiếu "phong phú".

**Impact on reported results:** Phân tầng category có thể tăng yield mà không đổi bất kỳ operator nào; nó đổi *phân phối field* của các expression đã có.

**Sentiment:** 7 — sửa một bộ lọc đang làm giả (92.5% pass-through) bằng một điều kiện có bằng chứng đo được trên chính account.

## 2026-11-19T19:23:00Z | methodology | score: 8

**Decision:** `OPERATOR_LIMIT` phải được đếm trên **platform operatorCount** (`regular.operatorCount`), không phải trên regex `name(` của text đã render.

**Alternatives considered:**
- Giữ `OPERATOR_CALL` regex + bảng `REPEATING` — đo được: 28/493 alpha có `operatorCount` của platform > 14 (giới hạn ta tự đặt), max = 22; và 8 alpha có text-render count = 14 nhưng platform count = 16–20. Tức bộ đếm hiện tại **vừa thiếu vừa thừa**.

**Rationale:** Platform trả `regular.operatorCount` cho mỗi alpha — đó là thẩm phán. Bộ đếm regex của ta chỉ là xấp xỉ, và xấp xỉ sai theo hai hướng: (a) bỏ qua operator infix (BOOLEAN chưa dùng), (b) đếm sai với operator render lại argument (`trade_when`, `sqrt`, `group_*` mode 3/4/5). Chấp nhận nhịn: vòng lặp generation phải đóng trước khi biết operatorCount → cần một **vòng kiểm tra sau** hoặc giữ đếm 2 lớp (ước lượng + xác nhận sau khi có alpha_id).

**Impact on reported results:** Nếu không sửa, ~6% alpha vượt ngân sách operator mà ta tưởng đã kiểm soát; ngân sách operator ảnh hưởng trực tiếp tới overfitting và tới `LOW_SHARPE`.

**Sentiment:** 8 — reviewer hỏi "bạn đếm operator bằng gì?" và câu trả lời duy nhất chấp nhận được là "bằng chính con số platform trả về".

## 2026-11-19T20:36:40Z | methodology | score: 9

**Decision:** Bộ đếm operator của generator phải bằng **platform `operatorCount`**: `operator_count(expr) = số lời gọi hàm + số toán tử infix`, đo trên text đã render (bỏ comment `/* */`, chuỗi, và tên keyword-argument / assignment). Toán tử infix tính: `+ * / > < <= >= !=`.

**Alternatives considered:**
- Giữ bộ đếm cũ chỉ đếm `name(` — đo được: 28/493 alpha có `operatorCount` của platform > 14 (giới hạn ta tự đặt), max = 22; 8 alpha có count của ta = 14 nhưng platform = 16–20. Bộ đếm cũ vừa thiếu (bỏ qua infix) vừa thừa (đếm sai operator render lại argument).
- Đếm trên raw expression thay vì text đã render — không dùng vì platform chấm trên payload gửi đi (readable form), và đó là bản đã được hiệu chỉnh residual = 0.

**Rationale:** Kiểm chứng lại trên toàn bộ 493 alpha đã lưu trong `results/*/alphas/*.json`: `operator_count(code) == regular.operatorCount` với **residual = 0/493**. Đây là quy tắc của platform, đọc ra từ chính câu trả lời của server chứ không phải suy đoán. Hệ quả: ngân sách operator trước đây được đo trên một thứ khác với cái platform thật sự chấm — nay ngân sách là số thật.

**Impact on reported results:** Cùng `OPERATOR_LIMIT = 14`, expression sinh ra nay *nhỏ hơn* về cấu trúc (một `divide(a, b + a + eps)` nay tốn 3 operator thay vì 1) và **vượt limit** được loại trước khi tốn slot. Số alpha sinh ra không đổi; độ phức tạp và tỷ lệ vượt limit đổi.

**Sentiment:** 9 — con số chấm điểm của platform là thẩm phán; bộ đếm phải khớp nó từng cái một.

## 2026-11-19T20:37:10Z | methodology | score: 8

**Decision:** GROUP field phải được rút **mỗi expression**, không rút một lần ở `__init__` của builder.

**Alternatives considered:**
- Giữ rút một lần ở `__init__` — đo trên CSV lịch sử: tới **48%** alpha trong một session dùng chung đúng một GROUP field; 39/87 alpha của một session đó trùng nhau hoàn toàn. Builder được pickle theo worker nên mọi alpha của worker đó dùng chung field.
- Rút ở tầng pipeline (ngoài builder) — phức tạp hơn và vẫn phải truyền `group_frame` xuống builder; `build` là nơi duy nhất biết expression nào đang dựng.

**Rationale:** `build` vốn đã vẽ `scope`, `theme`… theo expression; GROUP field là một draw như các draw khác. Rút trong `build` giữ nguyên khả năng replay: `profile["data"]["group"]` vẫn ghi đúng field đã dùng, nên `replicate()` tái dựng nguyên văn.

**Impact on reported results:** Phân bổ GROUP field giữa các alpha của một run trở nên độc lập → giảm tương quan cấu trúc giữa các alpha, tăng độ đa dạng của thí nghiệm. Đo sau khi sửa: 349 group field khác nhau trong 400 alpha liên tiếp.

**Sentiment:** 8 — ảnh hưởng trực tiếp độ đa dạng của run, có số liệu đo trước/sau.

## 2026-11-19T20:37:40Z | methodology | score: 7

**Decision:** Bỏ mode 5 của 9 hàm `group_*` khỏi tập rút ngẫu nhiên (chỉ rút mode trong `(1, 4)`), vì mode 4 và mode 5 render ra **cùng một chuỗi FASTEXPR** (`group_op(x, densify(group_cartesian_product(bucket(rank(x)...), group)))`).

**Alternatives considered:**
- Sửa để mode 5 khác mode 4 — cần hiểu định nghĩa `group_cartesian_product` của platform; không có tài liệu chính thức đủ tin cậy trong repo, và việc sửa semantics của operator nằm ngoài phạm vi user cho phép.
- Giữ mode 5 trong rút ngẫu nhiên — giữ nguyên hành vi nhưng 1/5 số lần rút là lãng phí: hai chuỗi giống hệt nhau.

**Rationale:** Nhánh `mode == 5` trong `Group.replicate()` **giữ nguyên** để tương thích ngược với profile đã lưu. Đây là lỗi *sinh ra trùng lặp*, không phải lỗi *render sai*, nên cách vá đúng là bỏ khỏi phân phối rút chứ không sửa builder.

**Impact on reported results:** 20% số lần rút group operator trước đây tạo ra hai alpha giống hệt nhau về hình dạng; nay mỗi lần rút cho một hình dạng khác nhau. Không đổi số lượng alpha, chỉ đổi độ đa dạng.

**Sentiment:** 7 — reviewer có thể hỏi "mode 5 đi đâu rồi", câu trả lời nằm ở chỗ hai mode cho ra cùng chuỗi.

## 2026-11-19T20:38:10Z | methodology | score: 8

**Decision:** Chia 41 unary operator thành **5 family phục vụ câu hỏi** (`CROSS_SECTIONAL`, `MOMENTUM`, `MEAN_REVERSION`, `LEVEL_SMOOTH`, `VOLATILITY`) và cho phép một expression đọc **cùng một field ở hai lá** (xác suất 0.3), với điều kiện hai lá đó phải thuộc **hai family khác nhau** và được join bằng toán tử tương phản (`subtract`, `divide`) với xác suất 0.7.

**Alternatives considered:**
- Không cho dùng lại field (giữ như cũ) — mỗi lá là một field khác nhau, nên expression chỉ hỏi mỗi field một câu; không có mối tương phản nào trong một expression.
- Cho dùng lại field tự do (không ràng buộc family) — hai lá có thể trùng transform, tạo ra expression lặp (`f + f + 0.0001`) — đã thử và thấy sinh ra hằng số.

**Rationale:** Family là các tập rời nhau: hai family khác nhau ⟹ hai transform khác loại, nên cùng một field được hỏi hai câu khác nhau (động lượng vs hồi quy về trung bình). Toán tử tương phản biến hai transform thành một *spread* hay một *ratio*, là hai cách đọc duy nhất có nghĩa khi so hai cách đọc của cùng một đại lượng. Ràng buộc bằng family + join tương phản làm cho cơ chế tái sử dụng field **sinh ra thông tin**, không lặp thông tin.

**Quyết định phụ (sửa lỗi của chính cơ chế trên):** quyết định "lá nào lặp field" **không** được rút ở `draw_fields` mà rút **lúc dựng cây** (`_leaves`), vì nó phụ thuộc ngân sách operator. Lý do: bản đầu rút ở `draw_fields` và gán family ở `_leaf` — nhưng khi ngân sách chặt, lá lặp **không lấy được** transform family, nên nó render **giống hệt** lá gốc và expression sụp thành hằng số. Đo được 2/120 alpha lỗi ở `OPERATOR_LIMIT = 9` (ví dụ `divide(vec_stddev(f), vec_stddev(f) + vec_stddev(f) + 0.0001)`). Cơ chế mới: lá lặp phải mang transform của family **khác family mà lá gốc đang dùng**, và phải render khác lá gốc; nếu không được thì lá đó đọc field riêng. Sau khi sửa: 0/128 cặp lá lặp render giống nhau và 0/128 cặp trùng family, ở các limit 9/12/14/20.

**Impact on reported results:** Đổi *phân bổ hình dạng* của corpus expression: thêm một lớp alpha có tương phản nội tại (spread/ratio của một field với chính nó) thay vì chỉ tổng hợp nhiều field. Kiểm chứng 400 alpha ở limit 14: 106 alpha có field tái sử dụng; 0 alpha có hai lá render giống hệt nhau, 0 vượt limit, 100% replicate khớp từng ký tự.

**Sentiment:** 8 — làm đổi bản chất signal, không chỉ hình thức; có kiểm chứng định lượng.

## 2026-11-19T20:38:15Z | methodology | score: 8

**Decision:** Hiệu chỉnh `decay`, `truncation`, `neutralization` theo số liệu thực nghiệm trên 493 alpha đã simulate, thay vì rút đều: `decay ∈ [0, 14]`, `truncation ∈ [0.01, 0.04]`, và `neutralization` rút theo trọng số (SLOW 4, SLOW_AND_FAST 4, CROWDING 4, NONE 2, INDUSTRY 2, SUBINDUSTRY 2, STATISTICAL 2, FAST 2, MARKET 1, SECTOR 1, REVERSION_AND_MOMENTUM 1).

**Alternatives considered:**
- Rút đều trong khoảng cũ — đo được: `truncation > 0.04` cho tỷ lệ có |Sharpe| ≥ 1.0 chỉ 3.1% (7/229) so với 7.2% (19/264) khi ≤ 0.04 (Fisher exact p = 0.0444); `decay ≥ 15` cho 2.2% (3/139) so với 6.5% (23/354) khi ≤ 14 (p = 0.0708).
- Bỏ hẳn `MARKET`, `SECTOR`, `REVERSION_AND_MOMENTUM` — 0/131 alpha dùng chúng đạt |Sharpe| ≥ 1.0. Giữ lại với trọng số 1 (không loại bỏ hẳn) vì user yêu cầu không thay đổi hành vi ngoài phạm vi.

**Rationale:** Với `decay` cao, turnover bị nén dưới 0.125 ở tới 89.5% alpha, và platform chấm fitness theo `max(Turnover, 0.125)` → phần thưởng biến mất. Với `truncation` cao, alpha bị cắt bớt và mất Sharpe. Với `neutralization`, SLOW / SLOW_AND_FAST / CROWDING đạt 12.1% (18/149) so với 2.3% (8/344) cho các loại còn lại (Fisher exact p < 0.0001). Đây là hiệu chỉnh theo thực nghiệm, không phải sở thích.

**Impact on reported results:** Không đổi *cấu trúc* alpha, chỉ đổi *cách đo* nó. Tỷ lệ pass có thể tăng do đo đúng hơn, nhưng đây cũng là điểm cần nói rõ trong paper: cấu hình đo là một phần của thiết kế thí nghiệm, không phải hậu kỳ tuỳ chỉnh theo kết quả.

**Sentiment:** 8 — có bằng chứng thống kê trên chính account, nhưng là hiệu chỉnh hậu kỳ nên phải khai báo khi viết paper.

## 2026-11-19T20:38:25Z | methodology | score: 7

**Decision:** Ba quyết định bị user khoá lại được giữ nguyên tuyệt đối: `divide` vẫn là `divide(x, y + x + 0.0001)` (nghĩa "phần sở hữu", không phải ratio idiom); `THEME = []` vẫn rút đều, không ép quota theo category; `REGION = ['GLB']` giữ nguyên.

**Alternatives considered:**
- Đổi `divide` sang `divide(a, b + 0.0001)` để có ratio idiom thật — user từ chối, giữ nguyên.
- Ép quota category để nâng tỷ lệ fundamental (tỷ lệ pass cộng đồng: fundamental 40%) — user từ chối, giữ nguyên.

**Rationale:** Ba mục này là quyết định sản phẩm của user, không phải quyết định kỹ thuật của agent. Các điểm đo được (thiếu ratio idiom, phân bổ category lệch) được ghi lại vào diary để dùng cho paper, không dùng để tự ý sửa.

**Impact on reported results:** Đã ghi nhận trong `Diary/methodology.md` 2026-11-19T19:21 và 19:22 — hai hướng nâng yield còn mở, cần user quyết.

**Sentiment:** 7 — ranh giới quyền lực giữa "agent tối ưu" và "user quyết định".

## 2026-11-20T00:20:00Z | methodology | score: 9 | tag: red-team

**Decision:** Đo lại ba hiệu chỉnh settings (`decay ∈ [0,14]`, `truncation ∈ [0.01,0.04]`, trọng số neutralization) bằng **permutation test có tính selection**, và kiểm tra lại điều kiện submit thật của platform thay vì chỉ `|sharpe| ≥ 1.0`.

**Alternatives considered:**
- Giữ nguyên kết luận cũ (`Fisher p = 0.0444` cho truncation, `p = 0.0708` cho decay, `p < 0.0001` cho neutralization) — rejected: các ngưỡng cắt **được chọn trên chính tập 493 alpha** đó, nên p-value Fisher tính trên một cut cố định là lạc quan. Permutation test có selection cho: truncation (cut tối ưu 0.028) p = 0.028; decay (cut tối ưu 14, đúng bằng cut đã chọn) **p = 0.348** → không có bằng chứng; neutralization (3 nhóm tốt nhất) **p = 0.003** → vẫn vững.
- Dùng `|sharpe| ≥ 1.0` làm tiêu chí — rejected: pipeline chỉ submit khi `sharpe ≥ +1.0` (dương), còn platform check `LOW_SHARPE` có limit **1.25** và `LOW_FITNESS` có limit **1.0**. Với `sharpe ≥ +1.0` thay vì `|sharpe| ≥ 1.0`: truncation ≤0.04 p = 0.099 (yếu), decay ≤14 p = 0.116 (yếu), neutralization p = 0.0005 (vững).
- Không kiểm tra `fitness` — rejected: **0 trong 493 alpha** đạt `fitness ≥ 1.0`; **0 alpha** nào qua cả `sharpe ≥ 1.25` lẫn `fitness ≥ 1.0`.

**Rationale:** Đã khôi phục công thức fitness của platform từ dữ liệu: `fitness = sharpe × sqrt(|returns| / max(turnover, 0.125))` — sai số trung vị 1.8%, và sai số nhảy lên 37% nếu bỏ mặt sàn 0.125 (xác nhận mặt sàn có thật). Hệ quả: **fitness bị chi phối bởi `|returns|`, không phải bởi `sharpe`**. Nhóm `NONE` (không trung hóa) có median `|returns| = 0.158` so với 0.010 của các nhóm khác, và là **24/29 alpha** thuộc vùng `turnover ≤ 0.125 ∧ |returns| ≥ 0.08` — tức là vùng duy nhất thoát được cả hai check. Trong khi đó nhóm SLOW/SLOW_AND_FAST/CROWDING có median `|returns|` **thấp hơn 2.4 lần** các nhóm khác (0.0066 vs 0.0143, permutation p < 0.0001) và median fitness bằng 0.000.

**Impact on reported results:** (1) Kết luận "decay ≤ 14 giúp" **không còn đứng vững** khi tính đúng selection (p = 0.348). (2) Trọng số neutralization hiện tại đẩy 48% mẫu vào ba nhóm có `|returns|` thấp nhất — tức là đẩy mẫu **ra xa** vùng thoát `LOW_FITNESS`, dù nó đẩy vào vùng có `|sharpe| ≥ 1`. Đây là mâu thuẫn nội tại giữa hai mục tiêu. (3) Số "89.5% alpha có turnover < 0.125" trong diary 2026-11-19 là con số của riêng `decay = 20`; đúng cho `decay ≥ 15` là **71.9%** (100/139). (4) Khoảng cắt truncation 0.04 không phải cut tối ưu (0.028 mới là), nên đây là cut *giữ đường* chứ không phải cut tối ưu.

**Sentiment:** 9 — phát hiện này đảo ngược kết luận của một hiệu chỉnh đã được ghi vào diary và có thể đã được dùng để kết luận; có số đo kiểm chứng lại bằng permutation + công thức platform.

## 2026-11-20T00:21:00Z | methodology | score: 8 | tag: red-team

**Decision:** Ghi nhận điều kiện submit thật của platform là **hai điều kiện đồng thời** (`LOW_SHARPE` limit 1.25 + `LOW_FITNESS` limit 1.0), và `SUBMIT_SHARPE_THRESHOLD = 1.0` trong dự án là **điều kiện cần**, không phải đủ.

**Alternatives considered:**
- Giữ `SUBMIT_SHARPE_THRESHOLD = 1.0` như tiêu chí tối ưu — rejected (chỉ với lý do sản phẩm): user đã khoá ngưỡng này, nên nó **giữ nguyên**; nhưng tiêu chí *tối ưu hoá* phải là cặp check của platform, không phải một con số.

**Rationale:** Từ archive: 5 alpha có `sharpe ≥ 1.25`, nhưng **0** alpha nào có `fitness ≥ 1.0`; 2 alpha có `fitness ≥ 1.0` nhưng `sharpe` chỉ 0.90/0.91. Tức là **không có alpha nào trong 493** thoát được cả hai. Ngưỡng cần thiết cho `|returns|`: `sharpe = 1.25` cần `|returns| ≥ 0.08` (turnover 0.125), `sharpe = 2.0` cần `≥ 0.031`. Archive có median `|returns| = 0.0118`, p90 = 0.0541 — tức là phần lớn corpus hiện tại **không thể** qua `LOW_FITNESS` dù sharpe cao.

**Impact on reported results:** Mọi tuyên bố "tỷ lệ pass" trong diary đo bằng `|sharpe| ≥ 1.0` **đã đo sai mục tiêu**: nó đo một proxy của `LOW_SHARPE`, không đo `LOW_FITNESS`. Tỷ lệ thật sự thoát cả hai check trên corpus hiện tại là **0/493**. Khi viết paper, phải phân biệt "sinh được alpha có sharpe cao" với "sinh được alpha submit được".

**Sentiment:** 8 — ảnh hưởng trực tiếp mục tiêu của toàn bộ hệ thống, và là điều kiện tiên quyết cho mọi tối ưu hoá tiếp theo.


## 2026-11-20T11:10:00Z | methodology | score: 9 | tag: red-team

**Decision:** Sửa lại ba claim sai đã ghi trong docstring của `Functions/generation/expression_builder.py` (và một câu trong `main.py`), theo đúng số đo:

1. `_draw_decay`: bỏ claim "cut 14 có bằng chứng thống kê". Số đo lại (493 alpha archive, permutation 20 000 lần, **hoán đổi nhãn setting** chứ không phải hoán đổi hàng):
   - decay: cut cố định 14 → permutation **p = 0.0706** (Fisher p = 0.0708); cut tối ưu theo từng lần shuffle → **p = 0.6997**, cut tối ưu là 19 chứ không phải 14.
   - truncation: cut cố định 0.04 → permutation **p = 0.0452** (Fisher p = 0.0444); cut tối ưu theo từng lần shuffle → **p = 0.5320**, cut tối ưu là 0.0115.
   - neutralization (SLOW/SLOW_AND_FAST/CROWDING vs 8 nhóm còn lại, nhãn hoán đổi) → permutation **p = 0.00003**, vẫn vững.
2. `_draw_decay`: số "89.5% turnover < 0.125" là của riêng `decay = 20` (17/19). Đúng cho `decay ≥ 15` là **71.9%** (100/139).
3. `_draw_truncation`: nêu rõ p = 0.045 ở cut cố định và p = 0.53 ở cut tối ưu.

**Alternatives considered:**
- Giữ nguyên docstring cũ — rejected: hai p-value đó là p-value Fisher trên một cut **được chọn trên chính tập 493 alpha**, tức là đã selection. Bài báo reviewer sẽ hỏi đúng câu này.
- Bỏ hẳn các claim thống kê khỏi docstring — rejected: số đo vẫn có giá trị (turnover floor 0.125 là hiện tượng thật, neutralization là hiệu ứng thật). Đúng là **kèm điều kiện**: "cut cố định vs cut tối ưu", nêu cả hai.

**Rationale:** Permutation test có selection là tiêu chuẩn đúng cho bài toán "chọn một ngưỡng trên tập quan sát rồi kiểm tra ngưỡng đó". Fisher exact trên một cut cố định giả định cut được chọn trước, điều kiện không đúng ở đây. Số "89.5%" vẫn đúng cho decay = 20 nhưng đã bị dùng như con số chung của cả đuôi → sai.

**Impact on reported results:** Không đổi hành vi sinh alpha (`DECAY_RANGE`, `TRUNCATION_RANGE`, `NEUTRALIZATION_WEIGHTS` giữ nguyên giá trị). Chỉ đổi **mức độ chắc chắn** mà code nói ra. Điểm cần nói rõ khi viết paper: khoảng cắt decay 14 và truncation 0.04 là **lựa chọn giữ đường**, không phải ngưỡng tối ưu; chỉ trọng số neutralization là kết quả có bằng chứng thống kê.

**Sentiment:** 9 — sửa claim sai đã được ghi trong diary trước đó, và cách sửa có số đo kiểm chứng lại (permutation có selection, không phải Fisher một lần).

## 2026-11-20T11:11:00Z | methodology | score: 9 | tag: red-team

**Decision:** Ghi nhận lại điều kiện submit thật của platform, đọc trực tiếp từ block `is.checks[]` của 493 alpha archive: `LOW_SHARPE` có **limit = 1.58** (không phải 1.0 hay 1.25 như ghi ở entry trước) và `LOW_FITNESS` có **limit = 1.0**. Từ 493 alpha: `sharpe ≥ 1.0` có 19 alpha, `≥ 1.25` có 5, `≥ 1.58` có 4; `fitness ≥ 1.0` có 2; **vượt cả hai: 0**.

**Alternatives considered:**
- Giữ limit 1.25 — rejected: đo trực tiếp từ `checks[].limit` của chính 493 alpha của account, limit là 1.58.
- Dùng `|sharpe| ≥ 1.0` làm tiêu chí đo — rejected: 15/19 alpha có `sharpe ∈ [1.0, 1.58)` đều **fail** `LOW_SHARPE` của platform.

**Rationale:** Điều kiện thật của platform là **hai điều kiện đồng thời**, và chúng kéo theo hai hướng khác nhau:
- `LOW_SHARPE ≥ 1.58` cần `|returns| ≥ 0.4006 × max(turnover, 0.125)`.
- `LOW_FITNESS ≥ 1.0` cần `sharpe ≥ 1.0 / sqrt(|returns| / max(turnover, 0.125))`.

Đo "xác suất đủ điều kiện fitness khi sharpe = 1.58" theo từng neutralization: `NONE` **0.617**, `INDUSTRY` 0.133, `SECTOR` 0.075, `CROWDING` 0.068, `SUBINDUSTRY` 0.037, `MARKET` 0.025, `REVERSION_AND_MOMENTUM` 0.020, còn `SLOW` / `SLOW_AND_FAST` / `FAST` / `STATISTICAL` = **0.000**. Nhóm trọng số cao (`SLOW` 4, `SLOW_AND_FAST` 4, `CROWDING` 4 → 12/25 = 48% mẫu) có xác suất thoát fitness **0.020**; nhóm `NONE` (trọng số 2/25 = 8%) có **0.617**. Đó là mâu thuẫn nội tại: trọng số theo `|sharpe|` đẩy mẫu **ra xa** vùng thoát `LOW_FITNESS`.

**Impact on reported results:** Toàn bộ tuyên bố "tỷ lệ pass" đo bằng `|sharpe| ≥ 1.0` trong diary đo **proxy của `LOW_SHARPE`**, không đo điều kiện submit. Tỷ lệ thật trên corpus hiện tại là **0/493**. Chưa đổi trọng số (ngoài phạm vi yêu cầu) nhưng phải nói rõ mâu thuẫn này.

**Sentiment:** 9 — con số 1.25 trong entry trước đó là sai; đây là ngưỡng quyết định alpha nào được submit, nên sai ở đây là sai ở chỗ quan trọng nhất.

## 2026-11-20T11:12:00Z | code-technique | score: 8

**Where:** `Functions/generation/expression_builder.py` — `ExpressionBuilder.operator_count`; `Functions/generation/llm/readable.py` — `compile_aliases`.

**Pattern:** Bộ đếm operator của platform phải được kiểm chứng trên **đúng dạng text được submit**, và dạng readable **không** rẻ hơn dạng raw.

**Why:** Một giả thuyết trước đó của tôi là "platform đếm trên readable, nên budget phải tính trên readable" — **sai**, và đo đã bác bỏ:
- Với chính `readable.compile_aliases` của dự án: lệch `readable - raw` = **0/395** alpha sinh mới (0 lệch ở mọi mức).
- Lý do: `compile_aliases` đặt tên **từng occurrence** của cây lặp. Với `divide(x, y + x + 0.0001)` và `x = ts_corr(group_std_dev(vec_sum(f)), …)`:
  - raw = 12 operator
  - readable sinh ra **hai** alias riêng (`vector_sum_1`, `vector_sum_2` cho hai lần xuất hiện của `vec_sum(f)`) → vẫn 12 operator.
  Chỉ khi readable **hoist** được `x` thành một alias duy nhất thì mới giảm, và `deterministic_choices` hiện không làm vậy.
- Bộ đếm hiện tại khớp platform **493/493** (residual = 0), kể cả alpha có infix (`+` 136, `*` 113, `>` 59, `/` 13, `<` 5, `>=` 5) và assignment (477/493 alpha có assignment).

**Reusable in:** mọi chỗ ước lượng ngân sách của platform (operator count, độ dài expression, giới hạn 64 operator). Trước khi tối ưu budget trên một dạng text khác, **đo** trên tập thật rồi mới tin.

**Sentiment:** 8 — một giả thuyết sai của chính tôi đã được bác bỏ bằng đo; nếu đã code theo nó thì budget của toàn bộ generator bị siết hơn thực tế.

## 2026-11-20T14:05:00Z | methodology | score: 9

**Decision:** Do not treat the joint-gate metric `gs2 = min(|sharpe|/1.58, |fitness|)` as the objective. The platform applies **seven** quantitative checks, and the binding one is usually a *regional* Sharpe, not `LOW_SHARPE` or `LOW_FITNESS`.

**Alternatives considered:**
- Keep `gs2` as the objective — rejected: it is a sufficient condition for two of the seven checks only.
- Use the platform pass/fail vector as the objective — rejected: binary, zero gradient, and 0 of 778 archived alphas pass all checks.
- Use the composite `gsf = min over the 7 quantitative checks of |value|/limit` — adopted.

**Rationale:** Measured on all 778 archived alphas (each check carries its own `limit` and `value` in the platform payload):

- Binding check by count: `LOW_FITNESS` 387, `LOW_GLB_EMEA_SHARPE` 128, `IS_LADDER_SHARPE` 98, `LOW_GLB_APAC_SHARPE` 75, `LOW_GLB_AMER_SHARPE` 45, `LOW_SUB_UNIVERSE_SHARPE` 24, `LOW_SHARPE` 22.
- `corr(gsf, gs2) = 0.669`, so `gs2` is a decent but clearly imperfect proxy.
- The three regional checks fail on 737-746 of 778 alphas: **regional consistency, not aggregate Sharpe, is the real constraint.** A GLB alpha that works in AMER but not in EMEA cannot be submitted.
- `LOW_SUB_UNIVERSE_SHARPE` has a *dynamic* limit (it is a per-sub-universe figure, observed limits range from -0.8 to +1.37), so it must be read per alpha from the payload, never assumed.

**Impact on reported results:** Every conclusion of the previous session that used `gs2` must be re-checked under `gsf`. Two are confirmed, one is overturned:

- CONFIRMED: MOD with `decay >= 11` and `truncation <= 0.02` vs the rest of MOD: `gsf` +0.0437 (band n=49, mean 0.1099 vs 0.0662); `gs2` +0.0904. This is the only family-conditional cut that survives the real gate.
- CONFIRMED: in-expression `group_neutralize` under `neutralization = NONE` is not the mechanism previously claimed. Under `gsf` the effect vanishes (+0.0061) and under `gs2` it is negative (-0.1453) — the two metrics disagree, so the earlier NONE finding was an artefact of the proxy, not a fact.
- OVERTURNED: the earlier claim that NONE is the strongest family. Under `gsf` NONE has max 0.220 and **zero** alphas above 0.3, while AGGR reaches 0.778 and MOD 0.500. Under `gs2` NONE looked best (mean 0.294 vs MOD 0.143). The ranking inverted because `gs2` ignores the regional checks that NONE fails most.

**Sentiment:** 9 — this changes the objective function of the whole generator, and it reverses a family ranking that was previously used to justify weights.

## 2026-11-20T14:35:00Z | methodology | score: 8

**Decision:** Keep `distribution="balanced"` for the truncation draw. The skew it puts on a narrow band is not a defect — it is what the archive rewards.

**Alternatives considered:**
- Switch `_draw_truncation` to `distribution="uniform"` — rejected on measurement: inside MOD a truncation of 0.01-0.011 carries `gsf` 0.125 against 0.071 for the rest of the family (permutation p = 0.015), with `|sharpe|` 0.514 against 0.333 and fitness 0.278 against 0.147. A uniform draw would spread the mass over the upper half of the band, which is the weaker part.
- Keep `balanced` but shrink the band further — rejected: the band (0.01, 0.02) is already the cut the archive measured (`gsf` +0.0356, positive in 98 % of 60 held-out splits).
- Widen the band back to (0.01, 0.15) — rejected: `truncation <= 0.02` inside MOD is a CONFIRMED cut under `gsf` (+0.0437).

**Rationale:** The balanced draw's lean towards the low end of a narrow band was measured, not assumed. Two facts decide it. First, the low end of the band is where the good alphas are: within MOD, the bottom of the band beats the rest of the family on the joint gate. Second, the balanced draw on the *new* band reproduces the archive's own prior more closely than the uniform draw does: the maximum ECDF difference against the archive is 0.125 for balanced against 0.310 for uniform on (0.01, 0.04). A prior that matches the measured distribution of the population is the right prior here.

The costs are real and are recorded rather than hidden: inside MOD the low band raises the turnover (0.205 against 0.172) and the concentration failures (35.3 % against 21.7 %). Across the whole archive the turnover instead falls (0.166 against 0.191), so the effect is a property of the family, not of the band alone.

**Impact on reported results:** No number changes. The generator keeps drawing `balanced`; what changes is the docstring, which used to say the opposite of what the code does. A reviewer who reads the old text would have concluded the low end of the band was a defect to be removed.

**Sentiment:** 8 — the fix is a description, not a behaviour, and the behaviour had to be defended by measurement first: the intuitive "the distribution is skewed, so fix the distribution" move would have made the results worse.

## 2026-11-20T14:36:00Z | methodology | score: 7

**Decision:** Treat the entropy stream as a **globally unique identifier**, not a per-class counter.

**Alternatives considered:**
- Leave the collisions and rely on `seed=None` — rejected: `seed=None` makes every call draw fresh entropy from the OS CSPRNG, so the collision is invisible in production, and it appears only the day somebody passes a fixed seed. That is the worst time to find it.
- Namespace the stream by class (e.g. `MatrixUnary` gets 1..22, `Group` gets 23..39) — rejected: it still leaves room for the next class to collide, and the collision is invisible in review because the numbers look local.
- Give every draw its own number across the module — adopted.

**Rationale:** A stream is the second coordinate of the entropy: `np.random.default_rng([seed, stream])`. Two draws that share a stream and a seed replay the same random sequence, so they return the same number even when drawn from different ranges. Before this change the module had three overlapping namespaces: `MatrixBinary` used 1-9, `MatrixUnary` 1-35, `Group` 1-18 and 13-17, and `ExpressionBuilder` 1-3, with 13 draw sites in the builder sitting on the sampler's default stream 0. `Docs/platform/catalog/all-operators.md` had already flagged the `if_else` case as a known trap waiting for "if a fixed seed is passed later"; this change closes that and the cases nobody had noticed.

The numbering is now: `MatrixBinary` 1-9, `MatrixUnary` 10-35, `Group` 40-57, `ExpressionBuilder` 60-77, `RunLogic` (main.py) 80-82. The gaps are deliberate: a new draw takes a number in its class's range, and the range itself is checked for collisions.

**Impact on reported results:** None for the current pipeline, because every production draw passes `seed=None`. The change matters for the reproducibility contract: `Functions/catalog/data.py` returns the seed it used so a draw can be replayed bit-exact, and a replay through the builder would have produced a builder draw that was tied to an operator window. With unique streams, a replay of a whole expression is well defined.

**Sentiment:** 7 — a latent trap rather than a live bug, but the fix is cheap and the alternative (discovering it the day a seed is pinned) is expensive.

## 2026-11-20T15:20:00Z | methodology | score: 9

**Decision:** The universe step of the scope draw is **weighted by the measured gate rate** of each universe, for GLB only. The weight of a universe is the rate at which the alphas drawn in it pass the platform's gate; the universes whose sample is too small to measure get the mean of the measured ones.

**Alternatives considered:**
- Keep the uniform draw — rejected on measurement: the four GLB universes pass the gate at 2.27 % (MINVOL10M), 0.46 % (TOP3000) and, on samples too small to call, MINVOL1M and TOPDIV3000. A uniform draw spends a quarter of the alphas on TOP3000, which is the worst of the four. Fisher's exact test on MINVOL10M against TOP3000 gives p = 0.0398, so the gap is not noise.
- Weight every universe by its own measured rate — rejected: MINVOL1M has ONE alpha in the archive and TOPDIV3000 has thirteen. A rate measured on one alpha is not a rate; using it as a weight would be giving a universe a 100 % weight on the strength of a single observation.
- Drop the two unmeasured universes from the draw — rejected: that is an exploration decision, not a measurement decision, and the archive says nothing about them.
- Weight every region, not only GLB — rejected: every run of the archive drew GLB, so the other regions have no measured rate at all. A weight that is not measured is a guess, and a guess in a sampling distribution is a silent prior.

**Rationale:** The rule followed here is the one the module already uses for the operator modes (`Functions/generation/expression_builder.py`): the weight is proportional to the measured expected gate score, the weights are checked out of sample, and a category with no measurement is left where it was rather than removed. The measured rates come from the whole archive with the alphas deduplicated by their id, so an alpha that appears in several CSVs of a day counts once: MINVOL10M 2 of 88 alphas with sharpe >= 1.58 (2.27 %), TOP3000 2 of 437 (0.46 %).

The weights that come out: MINVOL10M 41.6 %, MINVOL1M 25.0 %, TOP3000 8.4 %, TOPDIV3000 25.0 %. The expected gate rate of a drawn GLB alpha rises from 0.68 % (uniform) to 1.16 % — a 1.7x improvement, at the cost of drawing TOP3000 a fifth as often.

**Impact on reported results:** The rate of the alphas that pass the gate changes, and every number that depends on it moves with it. The archive's own composition (437 TOP3000 against 88 MINVOL10M) was itself produced by the uniform draw, so it is NOT an unbiased sample of the populations — it is a sample of the draw. A reviewer who wants the pure population rates would have to re-measure under the weighted draw; the weights are computed from a constant table (`RunLogic.GATE_RATES`), so the correction is a one-line change and the new archive becomes the new measurement.

**Sentiment:** 9 — it changes what the run produces, and the correction is measured rather than assumed.

## 2026-11-20T15:21:22Z | methodology | score: 9

**Decision:** The universe draw is weighted by a **measurement kept in a file**, not by a constant in the code. The weight of a universe is the mean absolute sharpe of the alphas drawn in it; a region the archive has no measurement of is drawn uniformly; a universe with no measurement shares the mean of the measured ones of its region. The measurement is written by `scripts/measure_universe_weights.py` into `config/universe-weights.yaml`.

**Alternatives considered:**
- Keep the first version, a `GATE_RATES` dict and a `WEIGHTED_REGION = "GLB"` in `main.py` — rejected on the user's objection, and the objection was right: it hardcoded one region and two universes into the source. A region the platform adds, or a universe the archive grows, would have needed a code change, and the code would have said "GLB" where the rule is about every region.
- Weight by the gate-pass rate (`P(sharpe >= 1.58)`) — rejected on measurement: the rate is 2/88 against 2/437, a difference that is not significant (Fisher p = 0.0398, but with two hits on each side the estimate is barely better than a coin). The mean absolute sharpe separates the universes far better: 0.4927 against 0.3819, permutation p = 0.0034.
- Weight by the composite gate score `gsf` — rejected on measurement: `gsf` does not separate the universes at all (0.0585 against 0.0512, p = 0.33). `gsf` is dominated by the regional checks (`LOW_GLB_AMER_SHARPE` and its two sisters), and those are not a property of the universe.
- Use one weight per universe across every region (a universe is a universe) — rejected: `TOP3000` is legal in GLB and in USA, but the two are not the same instrument set, and the archive has no USA alphas to compare. The weight is per (region, universe) because that is the level at which the archive can measure.

**Rationale:** The rule follows the one the module already uses for the operator modes: the weight is proportional to a measured quantity, the measurement is kept outside the code because it changes whenever the archive grows, and a category with no measurement is left where it was rather than removed. The measurement is the mean absolute sharpe because it is the metric the archive shows the universes to differ on (permutation p = 0.0034, 30 seeds x 667 shuffles, signed sharpe p = 0.11 and `gsf` p = 0.33 as the controls that do NOT separate them). A universe with fewer than 30 alphas in the archive is not measured: the difference between two such universes is one or two alphas, not a property of the universe. The weights come out MINVOL10M 0.282, MINVOL1M 0.250, TOP3000 0.218, TOPDIV3000 0.250 for GLB, and every other region is uniform.

**Impact on reported results:** The composition of the archive changes: TOP3000 was 82 % of the GLB alphas and becomes about 22 % of the draws. The rate of passing alphas should rise, and the archive that measures it is then no longer a sample of the uniform draw, so the weights have to be re-measured once the new archive exists. The correction is one re-run of the script.

**Sentiment:** 9 — the first version of this decision was a local fix wearing the clothes of a general one, and the metric it used was the wrong one.

## 2026-11-20T15:46:18Z | methodology | score: 7

**Decision:** The universe weight is measured **per (region, universe)**, and a pair of a measured region whose universes are none of the measured ones is drawn UNIFORMLY.

**Alternatives considered:**
- One weight per universe, shared across the regions that have it (TOP3000 is legal in GLB and in USA) — rejected: the universe name is not the instrument set. `TOP3000` of GLB and `TOP3000` of USA are different books, and the archive has no USA alphas to say they behave alike. The measurement has to be at the level at which it can be observed, and that level is (region, universe).
- A region with one measured universe counts as measured for all its pairs — rejected on the arithmetic: with a single measurement the unmeasured universes take its own value as their mean, so the whole region ends up uniform anyway. There is nothing to distinguish the universes with, so the honest answer is the uniform draw.

**Rationale:** The rule is "weight by what was measured, and say so when nothing was". The measurement of GLB speaks about the four universes of GLB; it says nothing about `TOP400` of EUR or `TOP1000` of USA, and the module does not guess. The three situations, all covered by one test: a region with two measured universes (the unmeasured ones take the mean of the two, which lands between them), a region with one (nothing to tell them apart, so uniform), and a region with none (uniform).

**Impact on reported results:** None today — only GLB is measured, so only GLB is weighted. The difference appears the moment a second region is measured: without this rule a region's first measurement would silently weight every pair of that region, including the pairs it says nothing about.

**Sentiment:** 7 — the rule is right, but it was only visible once the shape of the module was simplified enough to be read in one go.

## 2026-11-20T16:00:16Z | methodology | score: 8

**Decision:** The universe of a (region, delay) pair is drawn **uniformly** — every universe of the pair has the same probability. The measured weighting is removed entirely.

**Alternatives considered:**
- Keep the measured weight (mean absolute sharpe) per (region, universe) — rejected: the composite platform gate `gsf` does NOT separate the universes (0.0585 MINVOL10M vs 0.0512 TOP3000, permutation p = 0.33), so the metric the weights were built on does not predict what the platform actually accepts. Weighting by a metric the platform does not use buys nothing and adds a bias that has to be re-measured after every run.
- Weight by the `gsf` score itself — rejected: with one archive and one region measured, the difference is inside the noise, and the archive composition becomes a function of the weights, so the measurement never settles.
- One weight per universe name shared across regions — rejected earlier, and the archive has no data outside GLB anyway.

**Rationale:** The universe is a categorical scope choice, not a ranked one: the platform offers all universes of a region as equally valid and the gate does not prefer one. The uniform draw is the only choice that needs no measurement, and a measurement is only meaningful when it is stable — here it is not (it moves with the archive composition).

**Impact on reported results:** The TOP3000-heavy composition of the old archive (82 % of GLB alphas) is no longer reproduced by the sampler: a GLB draw now spends about 25 % of its alphas on each of MINVOL10M, MINVOL1M, TOP3000, TOPDIV3000. Any pass-rate figure computed on the old archive is therefore NOT comparable with a new run — the sample composition changed. The old archive's skew must be described as a sampling artefact of the previous implementation, not as a property of the universes.

**Sentiment:** 8 — this reverses two earlier decisions in this same session; the archive-composition consequence has to be stated in the paper.

## 2026-11-20T17:40:00Z | methodology | score: 9

**Decision:** The universe is drawn **per alpha**, not once per run. `RunLogic.draw_scope` returns the (region, delay) pair together with the list of its legal universes; `ExpressionBuilder.draw_fields(n)` draws one universe uniformly out of that list for every alpha it builds, on entropy stream `UNIVERSE_STREAM = 83`.

**Alternatives considered:**
- One universe per run (the previous architecture) — rejected: every alpha of a run shared one book, so a 90-alpha run produced 90 alphas on the same universe and the run's archive said nothing about the other universes of the region. This is what produced the "all TOP3000" observation.
- Stratified draw (equal number of alphas per universe) — rejected: it forces the run to serve universes whose pools may be empty, and it changes the sampling law from "each alpha picks a universe" to "the batch is partitioned", which is a different claim about the run.
- Weighted draw (the earlier measured-weight design) — rejected in the previous entry: the gate does not separate the universes.

**Rationale:** The universe of an alpha is the book its fields are read from and the book it is measured on, so it is a property of the alpha, not of the run. Drawing it at the same place as the field draw keeps the two consistent by construction: an alpha cannot read fields from one universe and be measured on another. Uniformity over the pair's universes is the same law as the region and pair draws — each level uniform over its own level.

**Impact on reported results:** A GLB run now spends about 25 % of its alphas on each of MINVOL10M, MINVOL1M, TOP3000, TOPDIV3000, instead of 100 % on one. Verified live: 9 alphas of the run of 2026-11-21 landed on TOP3000 ×5, MINVOL10M ×3, MINVOL1M ×1. Any per-universe pass-rate figure is now estimated on ~n/4 alphas per universe instead of n on one universe, so the confidence interval on each universe widens by roughly a factor of two; the pooled figures are unchanged. The old TOP3000-heavy archive is a sampling artefact of the previous architecture and cannot be pooled with new runs without stating this.

**Sentiment:** 9 — this changes the composition of every future run and therefore every per-universe number reported from them.

## 2026-11-24T05:57:00Z | methodology | score: 9

**Decision:** The platform is re-scoped to **simulation + measurement only**. The pipeline ends at `GET /alphas/{id}/check`; an alpha that passes every platform check is recorded in `success_submit.csv` as a **candidate for the operator to submit by hand** on the BRAIN web UI. No automated submission to WorldQuant BRAIN exists anywhere in the codebase.

**Alternatives considered:**
- Keep auto-submit behind a feature flag — rejected: the quota lifecycle, the submit polling, the `verify_submitted()` re-read and the daily quota log are not a flag's worth of code; they are a second pipeline. A flag would leave the risk of accidental submission alive in the tree.
- Keep `POST /alphas/{id}/submit` only for verification — rejected: `verify_submitted()` needed the submit to have happened; the correct verification of "is this alpha submittable" is `GET /alphas/{id}/check`, which is what the pipeline already calls.
- Rename the five outcome CSVs — rejected by the user: the names are historical and renaming breaks every archive that names them; the semantics are re-documented instead.

**Rationale:** The research question of this project is **which expressions produce alphas that pass the platform's checks**. That question is fully answered by simulation + `check`. Submission is an *account-level* action with a scarce daily quota and a policy surface that is not the project's business; automating it couples the experiment to the operator's quota and to a platform policy that can change under the run. The boundary that remains is defensible: `success_submit.csv` says "these passed every check", and the operator decides what to do with them.

**Impact on reported results:** The outcome taxonomy is redefined, so **every per-outcome number computed from the old CSVs is not comparable with the new ones**. `success_submit.csv` now means "passed all checks" rather than "was submitted"; `submitable.csv` now means "no verdict yet (system error)" rather than "good but waiting for quota"; `potential_submit.csv` now means "check FAIL" rather than "submitted but failing a later check"; `failed_submit.csv` now absorbs `sharpe_below_threshold`, `sharpe_negative`, `simulation_error` and `simulation_cancelled`. Any archive before 2026-11-24 must be labelled with the taxonomy it was produced under. The set of alphas is unchanged — only the labelling changes — so per-alpha metrics (sharpe, turnover, fitness) are directly comparable; only the bucket assignment is not.

**Sentiment:** 9 — the taxonomy boundary between "the platform judged it good" and "the account submitted it" is the thing a reviewer will ask about, and the fact that `success_submit.csv` now means "passed all checks" rather than "was submitted" needs to be stated in the paper.
## 2026-11-24T06:05:00Z | methodology | score: 7

**Decision:** Three gates before any edit to the system: (a) audit - read the whole file and grep every changed symbol; (b) red-team - diff the script against its own docstring and report the findings; (c) containment - no other component may change behaviour as a side effect. A fourth gate applies to *how the edit is justified*: when the agent wants to use a past measurement, a log, an archive, a diary entry or Git history to shape a change to the system code, it must stop and ask the user first, presenting the observation, the inference, the proposed edit and the no-code-change alternative.

**Alternatives considered:**
- Fold everything into Rule 12 (do only what is asked) - rejected: Rule 12 constrains *scope* but says nothing about *blast radius*; a scoped edit can still break an unrelated component. The two failure modes are different and need different instructions.
- Put the "ask first" gate in Rule 02 (research behaviour) - rejected: Rule 02 is about investigating before answering; the gate is about *changing the system from past evidence*, which is a scope question, not an investigation question.
- Require the red-team pass on the whole repository - rejected: cost scales with repo size while the yield is local. It is scoped to the script being edited and its direct dependencies.
- Allow the agent to use past data silently when the change is "obviously correct" - rejected: this is precisely the case where the agent is least able to judge, because the evidence was collected under conditions the current code does not reproduce. The gate has no exceptions; the user can simply say yes.

**Rationale:** The project is a research codebase that accompanies a paper, so every rule in it must be defensible to a reviewer. A rule chosen from one run - "run 2026-11-19 shows X, so the code should do Y" - is not derivable from the method; it is an observation of one sample. Recording the observation in the diary is the right place for it; encoding it in the system is a claim the paper would have to defend. The gate therefore separates *recording* (always allowed) from *encoding* (always asks).

**Impact on reported results:** None directly - no code behaviour changed in this turn, only the instruction set that governs future edits. Indirectly, the gate reduces the risk of a single-sample observation silently becoming a permanent system rule, which is the main way a research codebase drifts away from its stated method without anyone noticing.

**Sentiment:** 7 - the containment gate is a real constraint on the agent's freedom and will make some turns slower; the user asked for it explicitly, which is the point.
## 2026-11-24T06:14:00Z | methodology | score: 6

**Decision:** Two separate rules govern the agent's work, because they answer different questions and fail differently. Rule 18 (`audit-before-edit`) governs the **quality of an edit**: read before edit, red-team the script against its own docstring, contain the blast radius, ask before encoding a past observation into the system. Rule 19 (`no-history-heuristic-no-analysis-spiral`) governs the **grounding and the cost of the work**: a past artefact is a hypothesis about the past, and a runaway investigation must be interrupted with a question.

**Alternatives considered:**
- One combined rule - rejected: the two have different scopes (an edit vs. a whole turn) and different failure symptoms (a wrong change vs. a lost session). Merging them makes each harder to apply and easier to partially ignore.
- Put the spiral rule into Rule 12 (do only what is asked) - rejected: Rule 12 forbids unrequested *output*; it does not give the agent a way to notice that its own investigation has become the output. The detection mechanism needs its own home.
- Put the history rule into Rule 02 (research behaviour) - rejected: Rule 02's "investigate before answering" points the opposite way. A dedicated rule is needed to say that some of the available evidence must not be used.
- Make the spiral signal "any single one" - rejected: signal 1 (more turns than asked) and signal 7 (not describable as the request) are individually ambiguous; requiring two keeps legitimate multi-step work from triggering a check-in on every turn.

**Rationale:** The user asked for these as one request, but they are two mechanisms. The history rule is about **epistemic grounding** - the difference between what the code does and what a document says about the code. The spiral rule is about **cost** - the difference between an investigation that serves the request and one that has replaced it. Both matter for a research codebase, and both have a failure mode that is invisible until it has already consumed the session.

**Impact on reported results:** None directly - no code behaviour changed. Indirectly, the history rule reduces the risk of a stale claim from the diary or the docs silently becoming an answer about the current system, which in a paper codebase is the mechanism by which an outdated number gets reported as a current one.

**Sentiment:** 6 - the rules are sound; whether they actually hold depends on the agent noticing the spiral in itself, which is the hardest part of the mechanism and cannot be verified from the rule text.
## 2026-11-24T06:30:00Z | methodology | score: 7

**Decision:** The rule set is made internally consistent by **distinguishing the axis of each overlap** rather than by arbitrating which rule wins, and the resolutions are published once in `RULES-INDEX.md` in a table plus an eight-step decision procedure. Three of the four axes found are not "who is right" but "which question is each rule about":

- Rule 11 vs 13: **form** (how it is written in `main.py`) vs **presence** (whether it is written at all).
- Rule 18 §3 vs 19 §1: **permission** (may the system change?) vs **grounding** (is the claim even true about the present?).
- Rule 02 vs 19 §2: **executing** the request vs **extending** it.

**Alternatives considered:**
- Delete the overlapping rule - rejected: each rule was written for a distinct failure the user had observed; deleting one re-opens that failure.
- Add a caveat to both sides of every conflict - rejected: it doubles the surface for drift, and the two caveats drift apart from each other over time.
- Keep a single precedence list only - rejected: a list says who wins but not why, so an agent still has to guess. The axis is what makes the resolution mechanical.
- Merge Rules 18 and 19 into one file - rejected: 18 governs an edit, 19 governs a whole turn's cost. Different scopes, different triggers, and merging produces a 250-line rule that is expensive to load and easy to half-apply.

**Rationale:** The user is both the researcher and the manager of this codebase. The rules have to work for an agent that reads them under context pressure and for a human who wants to know what the agent is allowed to do without reading nineteen files. The INDEX now serves the second audience directly (a "For the manager" section), and the decision procedure serves the first. The scientific content of the rule set is unchanged - no rule was weakened, only clarified - so the constraints the user asked for (audit before edit, no behaviour drift, ask before using past data, no spiral) are all still binding.

**Impact on reported results:** None - no research code was touched in this turn, and no rule that constrains scientific behaviour was relaxed. The one rule whose text changed in substance is Rule 14's trigger, which removes a redundant opt-in phrase and adds the breadcrumb rule for no-op turns; the diary's role as the research record is unchanged.

**Sentiment:** 7 - the consistency is now mechanical rather than a matter of my reading order, but whether an agent actually applies the decision procedure under a long session is not something the rule text can guarantee.
## 2026-11-24T06:35:00Z | methodology | score: 7

**Decision:** The knob that filters the field draw is named `THEME_FIELD`, not `THEME`. The name says **what it filters** (the fields the expression is drawn from) rather than reusing a business word that means something else in this domain (the platform's "themes", the concept behind the Power Pool Thematic tournament).

**Alternatives considered:**
- Keep `THEME` and document the difference - rejected: the two senses were already being confused. The knob and the tournament share a word and nothing else; a name that carries two meanings is how a pool rule gets written wrong without anyone seeing it (this is exactly the defect that commit `614eb6d`, later rolled back, had to fix alongside the rename).
- Name it `CATEGORY` - rejected: it would be accurate about the *value* (`categoryid`) but would lose the fact that the knob filters the **draw**; `THEME_FIELD` keeps the "theme" ancestry while marking the layer.
- Rename the platform concept instead - rejected: the platform's "theme" is not ours to rename, and `Docs/ACE_API__Gold_/ace_lib.py` uses `theme` as a bool parameter of `get_datasets`.

**Rationale:** The name of a knob is a claim about what the knob does. When the name can be read two ways, the code that reads it can be written two ways. Putting the layer in the name (`_FIELD`) makes the disagreement impossible to hide: every reader sees immediately that this is about the fields, not about a tournament. The rename itself changes no behaviour - it is a pure disambiguation - which is what makes it safe to apply across the whole tree at once.

**Impact on reported results:** None. The knob's meaning, its default (empty = uniform over the whole catalog), its legal values (the 16 `categoryid`) and the draw it produces are all unchanged; every draw is bit-exact with the pre-rename one. Two operational notes do change: mail triggers must now use `THEME_FIELD=` (a mail still saying `THEME=` is **silently ignored**, so the run falls back to the default), and the CLI flag is now `--theme-field`. The `theme` parameter of the platform's own `get_datasets` is a different thing entirely and was deliberately left alone.

**Sentiment:** 7 - the scientific behaviour is provably untouched, but the silent-ignore of the old mail key is a live operational trap for any trigger already sitting in the mailbox.
## 2026-11-24T06:47:00Z | methodology | score: 7

**Decision:** The old knob name `THEME` is accepted as an alias of `THEME_FIELD` at every point where a knob name enters the system (the body of a trigger mail and the environment hand-over `BRAIN_RUN_OVERRIDES`), and the alias table lives beside `MAIL_KNOBS` as `KNOB_ALIASES`.

**Alternatives considered:**
- Alias only in `parse()` (the mail body) - rejected: it closes one of the two doors through which a knob name enters; the environment hand-over would still drop `THEME` in silence.
- Put `THEME` into `MAIL_KNOBS` as a second knob - rejected: `MAIL_KNOBS` is the whole surface a trigger may reach, and two names for one value would mean two config keys to keep in sync (`main.py` reads only `THEME_FIELD`, so a `THEME` key reaching the config would be a no-op knob, not a knob).
- Drop the alias entirely and tell the operator to resend the mail - rejected: the order is already in the mailbox; making the operator notice a rename is the platform's cost, not the operator's.

**Rationale:** A knob name that is not known is IGNORED, not refused - the parser skips it, so the run starts with the default and there is nothing on screen to say the order was dropped. That silent drop is exactly what a rename must not leave behind. Resolving the alias at each entry point makes the old order behave like the new one, with the same validation (an illegal theme field is still refused).

**Impact on reported results:** None. The knob's meaning, its default, its legal values and the draw it produces are unchanged; only the *spelling a trigger may use* is widened. A mail that says `THEME=model` now sets `THEME_FIELD=['model']` instead of falling back to the default (empty = uniform over the whole catalog) - so a run started from an old mail is now the run the operator asked for, which is a change in behaviour of the trigger, not of the alpha generation.

**Sentiment:** 7 - the alias itself is trivial; the reasoning that it must be applied at every entry point, and not where it was first noticed, is the part worth keeping.

## 2026-11-24T09:46:35Z | methodology | score: 8

**Decision:** Bỏ hoàn toàn hai cơ chế đắt — (1) `GET /alphas/{id}/check` (kèm thang retry 12×5 s) và (2) cơ chế reverse có slot ưu tiên (`queue_reverse` + `reverse(<expr>)` được LLM sinh trước khi đo) — và chuyển sang quyết định **duy nhất** bằng `abs(sharpe)` so với ngưỡng của mode.

**Alternatives considered:**
- Dùng `is.checks` (miễn phí, đã có trong `GET /alphas/{id}`) làm nguồn quyết định thay cho `/check` - rejected: `is.checks` chỉ chứa check in-sample (`LOW_SHARPE`, `LOW_FITNESS`), **không** chứa `PROD_CORRELATION`/`SELF_CORRELATION`; dùng nó sẽ bỏ sót đúng loại rủi ro mà `/check` bắt được, và user đã chốt xoá `/check` hoàn toàn.
- Giữ `/check` nhưng bỏ retry - rejected: retry không phải nguồn chi phí, **endpoint** mới là; endpoint trả body rỗng khi check chưa tính xong là hành vi của platform, không phải lỗi client.
- Giữ reverse nhưng không ưu tiên slot - rejected: user chốt "không cần phí tài nguyên để sim thêm 1 lần nào nữa" — bản thân việc POST `/simulations` + poll + measure cho alpha thứ hai là tài nguyên, không phải thứ tự ưu tiên.
- Dùng `abs(sharpe)` nhưng đưa alpha âm vào cùng file với alpha dương - **accepted, có điều kiện**: cột `sharpe` giữ **nguyên dấu**, nên người đọc vẫn thấy alpha nào đang thua; file "potential" được định nghĩa là "alpha có tiềm năng về độ lớn của |sharpe|", không phải "alpha sẽ submit".

**Rationale:** `/check` là thang retry riêng (12 lần × 5 s ⇒ tối đa ~60 s giữ slot) để hỏi thông tin mà body đã tải (`GET /alphas/{id}`) đã chứa; reference `Docs/ACE_API__Gold_/how_to_use.py:495` nói rõ không cần `get_check_submission` khi đã có test status. Reverse thì tốn **3** nguồn: 2 call LLM mỗi alpha (đọc `qwen3.5:0.8b` + `lfm3`, thời gian sinh alpha tăng ~1/3 khi thêm task thứ ba), 1 POST `/simulations` + poll + measure cho mỗi alpha sai dấu (lịch sử: run 93 alpha → 4 reverse), và một queue ưu tiên riêng. Bỏ cả hai biến một run thành: **sinh → simulate → đo → so `abs(sharpe)` với ngưỡng → ghi dòng**.

**Impact on reported results:** (1) Outcome cũ `passed_check`, `check_failed`, `check_error`, `sharpe_negative` mất nghĩa vì không còn nguồn check và không còn reverse; file/taxonomy giữ **cấu trúc hiện có**, chỉ thay những outcome bắt buộc. (2) Cột `submittable` và `failed_checks` bị **xoá** ⇒ mọi script đọc CSV theo **chỉ số cột** phải đọc theo **tên** (đã khuyến nghị sẵn trong `Diary/methodology.md` về `stt`). (3) Chặn `NaN`/turnover-null phải được kiểm **trước** phép so `abs(sharpe)`, vì `abs(NaN) <= thr` là False và sẽ ghi một alpha hỏng metric vào file "fail" như một alpha hỏng bản chất. (4) Số alpha **đạt** trong các run tương lai không còn đồng nghĩa với "submit được": nó là "|sharpe| vượt ngưỡng" — phải đổi cách diễn đạt trong báo cáo.

**Sentiment:** 8 — quyết định này đổi định nghĩa của "alpha đạt" trong toàn bộ báo cáo, nên nó chạm số liệu; nhưng nó được chốt trên lý do đo được (số request, số call LLM, số slot) chứ không phải trên tiện lợi, và cả hai nguồn chi phí đều là thứ không sinh ra thông tin mới.

## 2026-11-24T10:40:04Z | methodology | score: 8

**Decision:** Taxonomy outcome của pipeline sau khi gỡ `/check` và cơ chế reverse, ánh xạ vào **đúng cấu trúc file 5 nhánh có sẵn** (không phải taxonomy PLAN A):

| Outcome | Điều kiện | File |
|---|---|---|
| `potential` | `abs(sharpe) > SUBMIT_SHARPE_THRESHOLD` (1.0) | `success_submit.csv` |
| `sharpe_below_threshold` | `abs(sharpe) <= 1.0` hoặc `sharpe is None` | `failed_submit.csv` |
| `measurement_error` | metrics hỏng (NaN sharpe / turnover null) hoặc fetch lỗi | `submitable.csv` |
| `simulation_error` | POST `/simulations` hoặc poll lỗi | `failed_submit.csv` |
| `simulation_cancelled` | platform huỷ simulation | `failed_submit.csv` |

Cột `sharpe` giữ **nguyên dấu**: alpha âm vẫn là ứng viên, nhưng người đọc phải tự nhìn dấu.

**Alternatives considered:**
- Tách thêm file cho `abs(sharpe)` dương và âm - rejected: file "tiềm năng" được định nghĩa là "alpha có tiềm năng về độ lớn của |sharpe|"; tách làm hai file cùng nội dung khác dấu, và người đọc phải hợp hai file lại để biết tổng số ứng viên.
- Bỏ hẳn cả `potential_submit.csv` và `passcheck_unsubmitable.csv` khỏi danh sách file - rejected: `OUTCOME_CSV_NAMES` là danh sách đọc file của `SessionReport`, xoá tên khỏi đó làm các archive cũ vẫn còn nhưng không đọc được trong báo cáo session; giữ nguyên danh sách, chỉ thay mapping.

**Rationale:** Ngưỡng quyết định là **một** con số và **một** phép so, nên taxonomy không còn nhánh nào cần nguồn dữ liệu thứ hai (`/check`). Ba file còn lại (`submitable.csv`, `failed_submit.csv`, `success_submit.csv`) giữ đúng nghĩa cũ: "chưa đo được - đo lại", "đo rồi nhưng hỏng", "đo rồi và đủ mạnh". `success_submit.csv` giờ mang nghĩa "`|sharpe|` vượt ngưỡng" chứ không phải "pass check của platform" — đây là thay đổi **định nghĩa**, và mọi báo cáo phải diễn đạt lại theo nghĩa mới.

**Impact on reported results:** Số alpha trong `success_submit.csv` của các run tương lai **không còn** là số alpha submit được; nó là số alpha có `|sharpe| > 1.0`. Tương lai của file là "operator mở ra và submit tay" — alpha vẫn có thể bị platform chặn khi submit, và điều đó **không** được ghi lại ở đâu trong hệ thống nữa, vì `/check` đã bị gỡ. Cột `submittable` và `failed_checks` bị xoá khỏi `METRICS_CSV_COLUMNS` ⇒ mọi script đọc CSV phải đọc theo **tên cột**, không theo chỉ số.

**Sentiment:** 8 - nó đổi định nghĩa của "alpha đạt" trong mọi báo cáo, nên nó phải được nói rõ chứ không được để ngầm.

## 2026-11-24T10:53:49Z | methodology | score: 8

**Decision:** Taxonomy kết quả của PLAN A (chốt ở phiên 2026-11-24, sau khi `/check` và reverse đã bị gỡ): 4 nhánh, mỗi nhánh 2 file — `session_*` (ghi trực tiếp trong lúc chạy, xoá lúc đầu session) và `total_*` (append, tích luỹ cả ngày, không bao giờ bị ghi đè).

| Nhánh | File session | File ngày |
|---|---|---|
| theme potential | `session_theme_potential.csv` | `total_theme_potential.csv` |
| regular potential D0 | `session_regular_potential_D0.csv` | `total_regular_potential_D0.csv` |
| regular potential D1 | `session_regular_potential_D1.csv` | `total_regular_potential_D1.csv` |
| lỗi + dưới ngưỡng | `session_fail_alphas.csv` | `total_fail_alphas.csv` |

Ngưỡng `T` theo (mode, delay): `theme` = 1.0 mọi delay; `regular` D0 = 2.0; `regular` D1 = 1.58. Điều kiện đạt là `|sharpe| >= T` (biên **>=**, đổi từ `>` của code trước). Cột `sharpe` giữ nguyên dấu ⇒ file potential chứa cả alpha âm.

**Alternatives considered:**
- `sharpe >= T` (chỉ alpha dương) - rejected: user chốt `abs`; nhưng ghi rõ hệ quả trong "Impact".
- File `session_system_errors.csv` riêng cho lỗi hệ thống - rejected: user chốt "mọi thứ có lỗi hoặc không đạt đều vào fail_alphas.csv"; phân biệt vẫn làm được bằng cột `outcome`.
- Giữ `session_alphas.csv` (file gộp mọi dòng) bên cạnh 4 file nhánh - rejected: user chốt bỏ; hai bộ file cùng nghĩa là hai nguồn sự thật.
- Song song giữ 5 file outcome cũ + 8 file mới - rejected: nhân đôi số dòng, mỗi dòng có hai nguồn.
- Giữ cơ chế `SessionReport.branch_files()` (dẫn xuết file nhánh từ file outcome lúc cuối run) - rejected: nó ghi ra đúng tên `session_<nhánh>.csv`, nên phải xoá chứ không thêm bên cạnh.

**Rationale:** Sau khi `/check` bị gỡ, quyết định chỉ còn **một** tiêu chí — `|sharpe|` so với ngưỡng của mode. Taxonomy vì thế không còn nhánh nào cần nguồn dữ liệu thứ hai, và mỗi outcome ánh xạ 1-1 vào một file. `total_*` gộp các session của cùng ngày nên phải có cột `mode` (cột `delay` đã có sẵn) — không thì một người đọc `total_fail_alphas.csv` không biết alpha đó đã bị xét dưới ngưỡng nào.

**Impact on reported results:** (1) Với `|sharpe| >= T`, file potential của `regular` D1 chứa alpha `s = -1.6`. Ngưỡng thật của platform là `LOW_SHARPE` limit **1.58 có dấu** (đo trên 493 alpha GLB/delay1 của account) ⇒ operator submit tay alpha âm sẽ bị platform chặn, và hệ thống **không** ghi lại điều đó nữa (đã gỡ `/check`). `reason` của dòng đó phải nói rõ "vượt ngưỡng về độ lớn |sharpe|, dấu giữ nguyên — không phải bản submit được". (2) Contract cũ của `submitable.csv` ("mọi dòng đều có `alpha_id` và cần đo lại ngày mai") **mất**: `measurement_error` giờ nằm trong `fail_alphas.csv` cùng alpha chỉ vì dưới ngưỡng; phân biệt bằng cột `outcome`. (3) Biên đổi từ `>` sang `>=` ⇒ một alpha có `|sharpe|` **đúng bằng** T đổi từ fail sang potential.

**Sentiment:** 8 — nó đổi định nghĩa của "alpha đạt" và của "file kết quả" trong toàn bộ báo cáo, nên nó phải được nói rõ chứ không được để ngầm.

## 2026-11-24T11:59:00Z | methodology | score: 8

**Decision:** Run online kiem chung mode `regular` voi 20 alpha: `MODE=regular`, `ALPHA_COUNT=20`, `FIELD_COUNTS=[2]`, `WORKERS=8`. Ket qua: 20/20 alpha vao nhanh fail voi `outcome=sharpe_below_threshold`, 0 ung vien.

**Alternatives considered:**
- Chi chay offline voi mock platform - rejected: mock khong do duoc sharpe that cua platform, nen khong kiem duoc nganh so sanh ngung.
- `ALPHA_COUNT=45` x `FIELD_COUNTS=(2,3)` (90 alpha, batch mac dinh) - rejected: ton 20 slot platform, cham, va khong can de kiem taxonomy 8 file.
- Bat `BRAIN_NOTIFY=1` de gui mail tong ket - rejected: feature notify la mot lane rieng, khong nam trong pham vi kiem PLAN A.

**Rationale:** `MODE=regular` la mode co nguong khac nhau theo delay (D0 = 2.0, D1 = 1.58), nen run nao co ca hai nhanh D0 va D1 moi kiem duoc ca hai nganh. Mot run online thuoc nhanh duy nhat (`regular_potential_D1.csv` rong) la run online **da** chay trong luc xoa thu muc `results/` (session file cu con lai tu run truoc).

**Impact on reported results:** Khong co so lieu nao duoc bao cao tu run nay - 20 alpha deu duoi nguong, gia tri sharpe thuc te -0.60 den 0.82. Run nay chu dung de chung minh luong ghi CSV dung (session + total cung 20 dong, cung mot noi dung) va phan loai outcome dung. Nguong `2.0` cho D0 van chua co nguon do trong he thong - no la lua chon cua operator, khong phai ket qua do luong.

**Sentiment:** 8 - xac nhan mot quyet dinh thuoc ve nguong (dau bang, bien >=) tren du lieu that la thu reviewer se hoi, va buoc phai noi ro khi nao mot nhanh file rong la do pipeline va khi nao la do run.

## 2026-11-24T15:22:32Z | methodology | score: 8

**Decision:** Scope của **mỗi alpha** được bốc theo 3 bước: `region → delay → universe`, và `theme_field` (`categoryid`) của **mỗi leaf** được bốc từ archive của scope đã bốc `(region, delay, universe)` — theo **loại field** của leaf đó khi bốc type trước, theo **hợp** của 2 loại khi bốc category trước. Thứ tự 2 draw (type trước / category trước) được chọn bằng **coin 70/30** (`p ~ U(0,1)`, `p > 0.7` → type trước).

**Alternatives considered:**
- Lọc category mỏng (< số field cần) trước khi bốc — rejected: 42 ô (scope × type × category) có < 3 field, lọc ở tầng draw sẽ loại mất category hợp lệ ở scope khác. Với per-leaf, thiếu tối đa 1 leaf, không hỏng cả expression.
- Bốc 1 category cho cả alpha (mọi field cùng chủ đề) — rejected: làm mất tính đa dạng field type; mỗi field một category là chủ đích của user.
- Category lấy theo (region, delay) — rejected sau khi user confirm trên web Brain: theme_field phụ thuộc `region + delay + universe`. Đo lại 47/48 cặp (pair × type) có tập category giống hệt, lệch duy nhất `ASI_1` VECTOR (`other` chỉ ở MINVOL10M/MINVOL1M) — nên đọc từ scope thật là chính xác, không tốn kém.
- `THEME_FIELD` không rỗng mà scope không có category đó — báo lỗi dừng run (chọn của user): config sai thì operator phải biết, không fallback im lặng.

**Rationale:** Mỗi region có **cùng tập universe ở cả 2 delay** (đo trên `config/scopes.yaml`: USA 0/1 cùng 6 universe, EUR 0/1 cùng 5, DEU 0/1 cùng TOP500) → "universe random trong region" tự động hợp lệ với delay đã bốc, không cần validate chéo. Coin 70/30 giữ cả 2 tỉ lệ field type: đo cho thấy nếu category-first thì P(MATRIX) lệch lên TB **0.84** (20/41 scope mọi category đều có MATRIX; MATRIX không reachable ở 1 scope; **VECTOR không mất ở scope nào**), còn type-first giữ 50/50.

**Impact on reported results:** (1) Phân phối scope của một run thay đổi hoàn toàn: trước 1 scope cho cả run, giờ mỗi alpha 1 scope (đo: 60 alpha → **24 scope khác nhau**, cả 2 delay). Mọi so sánh theo `region`/`delay`/`universe` của archive cũ phải đọc lại vì mẫu không còn cùng phân phối. (2) `(DEU, 0, TOP500)` có MATRIX = **0 field** sau cắt `MAX_VALUE_SCORE=4` → alpha ở scope đó chỉ đọc VECTOR `risk` (5 field). User chọn **giữ** DEU. (3) `clear_session_files` nay xoá **cả 2 nhánh** D0+D1 của mode `regular` — trước chỉ 1 nhánh, nên 1 run có alpha ở cả 2 delay sẽ lẫn dữ liệu run cũ vào nhánh chưa được xoá.

**Sentiment:** 8 - nó đổi phân phối mẫu của mọi run và đổi định nghĩa "run" (từ 1 scope sang N scope); reviewer sẽ hỏi ngay lý do bốc delay per-alpha và tại sao coin 70/30.

## 2026-11-24T15:22:32Z | methodology | score: 7

**Decision:** `MIN_POOL_SIZE = {"MATRIX": 1, "VECTOR": 3, "GROUP": 3}` giữ nguyên ý nghĩa nhưng áp ở **tầng type trong scope của alpha**, không ở tầng type của cả run: một type mà pool của scope đã bốc thấp hơn ngưỡng thì không được bốc cho leaf nào.

**Alternatives considered:**
- Bỏ hẳn `MIN_POOL_SIZE` — rejected: `USA_delay1_SP500` chỉ có 1 GROUP field; bỏ ngưỡng thì `group_*` đọc lại cùng một id.
- Đặt ngưỡng ở tầng category — rejected: user chọn "cho phép category mỏng" (leaf lấy hết field của category), nên ngưỡng ở category sẽ chặn ngược lại quyết định đó.

**Rationale:** Trước đây pool được đo cho **cả run** (1 universe) và ngưỡng quyết định "type này không được bốc trong run này". Nay scope bốc per-alpha nên pool phải đo theo scope của alpha: cùng một region, `DEU_1` có VECTOR pool 30 (đủ) trong khi `DEU_0` chỉ có 5 (dưới ngưỡng) → alpha ở `DEU_0` không được đọc VECTOR.

**Impact on reported results:** Tỉ lệ field type trong run thay đổi theo phân phối scope: ở scope mà VECTOR dưới ngưỡng, mọi leaf là MATRIX. Đo trên 60 alpha: MATRIX 93 / VECTOR 87 (≈ 51/49).

**Sentiment:** 7 - giữ được một ngưỡng đã có công nghĩa (đọc lại cùng một id là lỗi thật) nhưng phải dời tầng đo theo phạm vi mới; reviewer sẽ hỏi tại sao ngưỡng theo scope chứ không theo run.

## 2026-11-24T15:57:00Z | methodology | score: 8

**Decision:** Ghi nhận `config/scopes.yaml` là **snapshot điển hình của một catalog di động**, và đo độ lệch của nó với API live thay vì tin vào file.

**Đo lệch (2026-11-24T15:45Z, `OPTIONS /simulations`, session thật):**

| | API live | `config/scopes.yaml` (fetch 2026-10-22) |
|---|---|---|
| region | `ALL, USA, GLB, EUR, ASI, CHN, KOR, HKG, AMR, IND, DEU, GBR` | `TWN` có, `AMR` không |
| (region, delay) pairs | 17 (`AMR_0`, `AMR_1` là mới) | 16 |
| universe mismatch | 0 trên các pair chung | — |

**Rationale:** File **tự nhất quán** — `counts` (11/2/18/16/41) và `region_delay_pairs_by_region` khớp đúng với khối `scopes:`. Nên lỗi KHÔNG phải ở lời khai báo mà ở **độ cũ của nội dung**. Hệ quả thực tế: `CatalogBuilder` đọc file làm nguồn scope duy nhất (`Functions/catalog/data.py:197`), và cache `cache/TWN_1_TOP100/` + `cache/TWN_1_TOP500/` vẫn còn ⇒ draw ra scope không hợp lệ không bị `MIN_POOL_SIZE` chặn ⇒ alpha chết ở bước POST với HTTP 400.

**Điều chưa quyết (chờ user):** (1) vá tay file; (2) thêm cơ chế refresh snapshot từ `OPTIONS /simulations` khi `LOGIN_ALLOW=True` — cách này loại bỏ hẳn lớp lỗi "file cũ hơn platform", đổi lại thêm một read-only call mỗi run.

**Alternatives considered:**
- Xoá hẳn `TWN` + thêm `AMR` trong file — nhanh nhưng lỗi tái diễn mỗi khi platform đổi scope.
- Bỏ `config/scopes.yaml`, dựng scope pool từ `OPTIONS /simulations` mỗi run — triệt để nhất nhưng phụ thuộc session sống (run offline sẽ không có pool ⇒ mất tính tái lập).

**Impact on reported results:** Run 2026-11-24 22:33–23:01 mất 2/20 alpha (10%) vào lỗi TWN. Sau khi vá, cùng code sẽ cho 20/20 alpha có kết quả, và phân bố scope sẽ thay `TWN_1_TOP100` bằng các scope của `AMR`.

**Sentiment:** 8 — ảnh hưởng trực tiếp số alpha đo được, và phơi ra một lớp lỗi kiến trúc (snapshot tĩnh vs catalog di động).

## 2026-11-24T16:48:57Z | methodology | score: 9

**Decision:** `config/scopes.yaml` **tự refresh** từ `OPTIONS /simulations` ở mỗi run online, thay vì là snapshot tĩnh vá tay.

**Vì sao (số đo, không phải suy đoán):**
- Run 2026-11-24 22:33–23:01: **2/20 alpha chết** với `HTTP 400: Region TWN is not available` — `TWN` đã bị platform gỡ từ 2026-10-22 nhưng còn trong file.
- Platform đồng thời **thêm `AMR`** (delay 0 + 1, `TOP600`) — region hợp lệ mà file không có ⇒ không bao giờ được vẽ tới.
- Tổng số scope **không đổi** (41 → 41: mất `TWN_1_TOP100` + `TWN_1_TOP500`, thêm `AMR_0_TOP600` + `AMR_1_TOP600`). ⇒ **đếm số không phát hiện được lỗi**; phải so *set* scope.
- `TriggerKnobs.valid_regions()` đọc cùng file ⇒ mail `REGION=AMR` bị từ chối, mail `REGION=TWN` được chấp nhận rồi sinh alpha chết.

**Quyết định thiết kế:** refresh nằm trong `CatalogBuilder.run()` (trước khi duyệt scope), **không** nằm ở pipeline. Lý do:
- Builder là chủ sở hữu tập scope và là nơi duy nhất biết `data` (session) có sống hay không.
- Refresh **trước** khi duyệt scope ⇒ một scope platform vừa thêm được tải luôn trong chính run đó; một scope bị gỡ không được tải.
- Run offline (`data=None`) không refresh: không có session ⇒ không có gì để hỏi ⇒ snapshot cũ vẫn dùng được, tính tái lập giữ nguyên.

**Chi phí:** 1 request read-only, **0 login**. File chỉ được ghi khi nội dung khác — file đổi mỗi run là file không ai đọc diff được.

**Alternatives considered:**
- Vá tay file, không refresh — nhanh hơn, nhưng lỗi tái diễn mỗi khi platform đổi scope (đã xảy ra đúng một lần trong ~1 tháng).
- Bỏ file, dựng pool từ API mỗi run — triệt để nhất, nhưng phụ thuộc session sống ⇒ **run offline mất pool**, mất tính tái lập.
- Refresh ở pipeline (`RunLogic.refresh_scopes`) — đã thử, **phá 15 test** vì mọi test end-to-end phải cô lập một request mạng. Đặt trong builder ⇒ `FakeBuilder` thay thế hoàn toàn ⇒ test cũ pass không cần sửa.

**Quy ước render (chốt):** region, delay, universe đều **sort alphabet**; `ALL` loại khỏi. Sắp xếp làm cho cùng một trạng thái platform luôn render ra cùng một text ⇒ so sánh text chính là so sánh trạng thái.

**Impact on reported results:** sau thay đổi, cùng code cho **20/20 alpha có kết quả** thay vì 18/20; phân bố scope thay `TWN_1_TOP100` bằng `AMR_*.TOP600`. Số đo lịch sử trong `Diary/methodology.md` (đo trên 41 scope có TWN) **không tái kiểm chứng được** vì `cache/TWN_1_*` đã bị xoá.

**Sentiment:** 9 — sửa một lớp lỗi kiến trúc, không chỉ một triệu chứng; ảnh hưởng trực tiếp số alpha đo được, và có số đo (10% alpha chết) đứng sau quyết định.

## 2026-11-25T00:22:00Z | methodology | score: 8

**Decision:** Xác nhận bằng run online 20 alpha (`MODE=regular`, `ALPHA_COUNT=20`, `FIELD_COUNTS=(2,)`) rằng vá scope đã hết lỗi `HTTP 400`.

**Kết quả đo (20/20 alpha có kết quả, không alpha nào chết vì scope):**
- Run trước (2026-11-24 22:35–23:01): **2/20 alpha chết** với `POST /simulations → HTTP 400 {"region":["Region TWN is not available."]}`.
- Run sau (2026-11-24 23:57 → 2026-11-25 00:20): **0/20 alpha chết**; `outcome` của cả 20 đều là `sharpe_below_threshold`.
- Phân bố scope: **10 region** (`AMR 3, USA 3, KOR 4, HKG 1, EUR 1, GBR 2, DEU 2, IND 1, ASI 2, GLB 1`), delay `0: 8 / 1: 12`, **15 scope distinct**.
- `TWN`: 0 dòng. `AMR`: 3 dòng (region mới đã được vẽ tới ⇒ snapshot đã đúng).

**Điểm đáng lưu ý — run qua nửa đêm:** run bắt đầu 23:57 và kết thúc 00:20, nên `ResultStore._paths()` resolve thư mục theo **ngày lúc ghi dòng**: 1 alpha (23:57) vào `results/2026-11-24/`, 19 alpha vào `results/2026-11-25/`. Đây là hành vi cố ý (không nên gộp file của hai ngày), nhưng **phân tích phải gộp cả hai thư mục** — đọc một thư mục sẽ báo sai số alpha.

**max |sharpe| = 0.65** (ngưỡng `regular` là 2.0 ở D0, 1.58 ở D1) ⇒ 0 ứng viên. Đây là kết quả đo của alpha, không phải lỗi pipeline: chưa alpha nào từng đạt ngưỡng 1.0 trong bất kỳ run nào của dự án.

**Impact on reported results:** xác nhận vá scope có hiệu lực (2 alpha chết → 0). Số alpha ứng viên vẫn là 0, nên **không có con số nào trong báo cáo thay đổi** — chỉ có số alpha đo được (18/20 → 20/20).

**Sentiment:** 8 — đóng được một lỗi có số đo trước/sau rõ ràng, và phát hiện ra hành vi "run qua nửa đêm" mà phải nói ra vì nó làm phân tích dễ sai.

## 2026-11-24T18:02:22Z | methodology | score: 9

**Decision:** Thay ngưỡng `regular` của dự án bằng **giới hạn `LOW_SHARPE` thật của platform**, đọc thẳng từ payload `is.checks[]`, và làm ngưỡng **theo region**:

| region | delay 0 | delay 1 |
|---|---|---|
| mọi region trừ CHN | 2.69 | 1.58 |
| CHN | 3.49 | 2.07 |

Mode `theme` **giữ nguyên** 1.0 ở mọi delay — nó là theme power pool, không phải danh sách submit. Mode mới `theme-regular` (alias `theme_regular`) lấy ngưỡng của `regular` nhưng vẫn theo `REGION`/`THEME_FIELD` như `theme`.

**Bằng chứng (không phải suy đoán):**
- **Payload platform, 38 alpha lưu trong `results/*/alphas/`**: `is.checks[]` cho `LOW_SHARPE.limit` là **2.69** (D0) / **1.58** (D1) ở AMR, ASI, DEU, EUR, GBR, GLB, HKG, IND, KOR, USA — **không một ngoại lệ nào** trong 38 mẫu. CHN: **3.49** (D0, 1 mẫu) và **2.07** (D1, 3 mẫu).
- **Ba check độc lập mang cùng một limit** cho một cặp (region, delay): `LOW_SHARPE`, `LOW_2Y_SHARPE`, `IS_LADDER_SHARPE`. Ba hằng số trùng nhau ⇒ đó là **quy tắc của platform**, không phải mẫu ngẫu nhiên. Cùng lập luận cho `LOW_FITNESS` (1.5 ở D0, 1.0 ở D1, **không** đổi theo region).
- **Tài liệu consultant** (`Reference-System/worldquant-miner/generation_two/consultant_tips_summary.md:78-80`): *"Consultant submission thresholds **outside CHN**: Fitness > 1.5 for Delay 0 and > 1 for Delay 1; Sharpe > **2.69** for Delay 0 and > **1.58** for Delay 1"*, và `consultant_auto_miner.py:824-828` code cùng map. Cụm "**outside CHN**" xác nhận CHN có ngưỡng riêng.

**Giả thuyết đã bác bỏ:** CHN bị siết vì là *single data set* / emerging market. Dữ liệu nói ngược lại: một alpha CHN **không** được gắn nhãn `Single Data Set Alpha` vẫn nhận limit **2.07**, còn alpha DEU/USA/KOR **có** nhãn đó vẫn giữ **2.69/1.58**. ⇒ siết chặt gắn với **region CHN**, không gắn với classification. Tỷ lệ D0/D1 của CHN là 3.49/2.07 = 1.686, gần bằng 2.69/1.58 = 1.702 của nhóm chuẩn ⇒ cùng một hệ số nhân, đúng hình dạng của một quy tắc theo region.

**Alternatives considered:**
- Giữ `2.0` ở D0 vì "đã dùng và đã báo cáo" — rejected: 2.0 là giá trị ước lượng cũ, không phải giới hạn của platform; con số thật đã đo được thì dùng con số thật. Tác động số đo: **0/38 alpha đổi phán quyết**, và cả 2 dòng của `total_regular_potential_D1.csv` vẫn là ứng viên ⇒ **không con số báo cáo nào đổi**.
- Dùng một ngưỡng chung cho mọi region kể cả CHN — rejected: 4 alpha CHN đo được cho thấy CHN khác, và tài liệu consultant nói rõ "outside CHN".
- Chạy thêm run `REGION=CHN` để xác nhận thêm — rejected theo chỉ đạo của operator: limit là hằng số của platform, không phải đại lượng lấy mẫu, nên n=4 đã đủ để xác lập quy tắc.

**Ảnh hưởng lên hành vi đã báo cáo:** **không** — 0/38 alpha đổi phán quyết, 2/2 dòng potential vẫn là ứng viên. Thay đổi chỉ có hiệu lực với alpha có `|sharpe|` nằm trong khoảng bị siết (D0: [2.0, 2.69), CHN D1: [1.58, 2.07)).

**Điểm yếu còn lại (nói thẳng):** n=4 cho CHN, chỉ một universe (`TOP2000U`); **EUR D0** và **GBR D1** chưa có mẫu nào ⇒ dùng ngưỡng chuẩn theo quy tắc "trừ CHN". Archive hiện có chỉ 38 alpha (2 ngày chạy), không phải 993 như entry diary cũ ghi.

**Sentiment:** 9 — con số này quyết định alpha nào được coi là ứng viên; lấy từ payload của chính platform thay vì ước lượng là thay đổi có bằng chứng, và ba check độc lập cùng limit là bằng chứng mạnh hơn một con số đơn.

## 2026-11-24T19:00:59Z | methodology | score: 9

**Decision:** Đo mức bão hoà dữ liệu (data-source saturation) theo `categoryid` để định hướng draw field, dùng **ACTIVE set của chính account** làm chuẩn, **không** dùng `results/*.csv`.

**Observation (đo trên API thật, 2026-11-25):**
- `GET /data-fields` trả **19 cột**; `fetch_scope` (`Functions/catalog/data.py:439-460`) chỉ giữ **17** ⇒ bỏ rơi `alphaCount`, `userCount` (và `themes`, rỗng 100% ⇒ vô dụng).
- `alphaCount` là số alpha **toàn platform** đã dùng field: `close`=797 336, `returns`=543 401, `volume`=485 186, `assets`=207 694 ⇒ ngữ nghĩa xác nhận. **14 520 field (25.3%) có `alphaCount==0`** (chưa ai dùng).
- `GET /users/self/alphas?status=ACTIVE` ⇒ **133 ACTIVE**. Trích field từ `regular.code` (regex `\b([a-z][a-z0-9_]{2,})\b`, map qua 79 015 field của 2 scope USA) ⇒ 100 alpha khớp, 396 field-hit. `cat_share`: pv **0.727** / fundamental 0.172 / model 0.068 / option 0.015 / analyst,news,sentiment 0.005 / other 0.003 ⇒ `source_novelty = 1 − share`: pv **0.273**, analyst **0.995**.

**Inference:** Draw hiện tại uniform trên toàn bộ row ⇒ xác suất chọn một field ∝ **số field của category nó thuộc về**. Đo trên 41 scope cache (394 919 field MATRIX): `model` chiếm **39.6%** draw (chỉ 6.8% ACTIVE ⇒ 5.8×), `other` 15.3% (51×), `analyst` 15.2% (30×), trong khi `pv` — category bão hoà nhất — chỉ 15.5% (0.2×). Draw đã đi đúng hướng (75.4% rơi vào category novelty≥0.99) nhưng **sai tỷ lệ**.

**Rationale:**
- **Vì sao không dùng `results/`:** n=59, phân phối lệch ⇒ nhiễu chứ không tín hiệu. `Reference-System-md/05` §5.3 nói thẳng: ledger đọc *giữa các run*, không học trong run.
- **Vì sao tầng `categoryid`, không phải `datasetid`:** HHI (`Σ share²` = xác suất 2 lá rơi cùng nhóm) — `categoryid` 0.2348 (3.8× uniform trên 16 nhóm), `datasetid` 0.0293 (4.6× uniform trên 156). Ở D1 có **156** `datasetid` ⇒ mỗi giá trị được vẽ vài lần trong run 20 alpha ⇒ không đủ dữ liệu để học. Reference cũng **không bao giờ** làm ở tầng field cụ thể (`acquisition.py:320-376`).
- **Vì sao `novelty` ở tầng category vẫn đúng dù 2 lá có thể trùng category:** trùng category **không phải lỗi** (reference cố tình trộn 2 category để giảm tương quan: `HYP_BLEND_QUALITY_*`). Vấn đề không phải "né trùng" mà là **"né category đã bão hoà"**.
- **Vì sao trọng số `w = 1 + β·novelty` (luôn ≥ 1) chứ không phải `w = novelty`:** nếu dùng thuần, `pv` (novelty 0.273) gần biến mất — mất trọn nguồn có thanh khoản và turnover thấp nhất. Mẫu cùng loại trong reference: `gp_tree/closed_loop.py:129` → `weights[g] = 1.0 + min(mass, 12)` (weight ≥ 1 luôn, chỉ boost thêm).

**Alternatives considered:**
- Thêm SQL để làm giàu dữ liệu — rejected: **không có nguồn SQL nào**. Toàn bộ dữ liệu là catalog BRAIN (đã tải đủ vào `cache/`), kết quả alpha (`results/`), và ACTIVE set (1 request). `alphaCount`/`userCount` **đã có sẵn trong payload** — chỉ là bị bỏ khi lưu cache. Mọi phép tính cần (group-by, HHI, share, novelty) là một dòng `pandas` trên DataFrame sẵn có; thêm SQL = thêm dependency + nguồn sự thật thứ hai cho cùng dữ liệu.
- Dùng `alphaCount` toàn platform thay vì ACTIVE set — giữ làm **bước khởi đầu** (offline, dùng được từ cache): share theo `alphaCount` cho `pv` 0.320 / fundamental 0.222 / analyst 0.188 / model 0.052 ⇒ **thứ tự khớp** ACTIVE set. Nhược điểm: đo bão hoà toàn platform nên bớt sắc, và `alphaCount` là cột *cộng hưởng* (field tốt cũng có `alphaCount` cao).
- Học trọng số field từ reward lịch sử (mẫu `gp_tree/closed_loop.py:98-130`) — **chưa làm**: cần feedback loop mà dự án ta chưa có (§ chat-log tương ứng).

**Impact on reported results:** **Chưa có** — đây là đề xuất, chưa có code. Hiện tại mọi alpha vẫn được vẽ uniform; đề xuất cần ≥2 đợt chạy để đo, và bộ đếm quyết định là **share ACTIVE của các category novelty-cao phải tăng**, không phải pass rate trong `results/`.

**Điểm cần cẩn thận (ghi lại để không quên):** cơ chế novelty có **phản hồi ngược** — draw theo novelty → ACTIVE đổi → novelty đổi. Phải theo dõi để chắc nó **hội tụ** chứ không dao động.

**Sentiment:** 9 — con số này quyết định alpha nào bị chặn bởi `SELF_CORRELATION`; đo trên ACTIVE set **thật của account** thay vì suy ra từ `results/` là bằng chứng không thể tranh cãi, và phát hiện `alphaCount`/`userCount` đang bị bỏ rơi trong code của chính dự án là một lỗi lớt cấp độ.


## 2026-11-25T00:17:43Z | methodology | score: 9

**Decision:** Tách "tiến hóa" (feedback loop) khỏi "draw theo novelty" thành **hai đề xuất riêng**, và bổ sung bằng chứng từ nguồn online ngoài reference.

**Observation (search online 2026-11-25, nguồn độc lập với `Reference-System/`):**
- `Ewan-Sutherland/WorldQuant---International-quant-competition-2026` (repo công khai, ~25 version, vài chục nghìn simulation) ghi 4 kết luận thực chiến: (1) *"Decorrelation beats individual quality"* — điểm lớn nhất đến từ category chưa ai dùng, một số field `fn_` cho **+175/+198** điểm gần như toàn bộ nhờ khác biệt; (2) self-correlation là ràng buộc thật, dùng **structural similarity làm proxy** (sim > ~0.5 ⇒ PnL corr > 0.7); (3) *"Empirical penalties beat theoretical boosts"* — bản đầu boost family "trông trang điểm" chỉ dồn compute vào family có eligible rate < 0.1%, thay bằng **saturation penalty theo số submission thực tế** thì tốt hơn; (4) **evolution (mutate alpha mạnh) hit rate 27%** so với 11% khi trộn tín hiệu mù.
- `anky2002/worldquant-swarm-alphas` (`microfish_swarm_v4.py`): `_novelty_penalty` theo **AlphaAgent (KDD 2025)** — exact-duplicate penalty 0.5 + Frequent Subtree Avoidance (phạt dần theo tần suất subtree).
- `zl3311/alpha-mining` (postmortem): nút thắt là **decorrelation**, không phải sinh expression.
- `958136706-create/worldquant-brain-skill`: quy trình khảo sát field mới — coverage → non-zero coverage → update frequency → distribution.

**Inference:** (3) xác nhận novelty phải đến từ **đếm thực tế** (không phải heuristic "trông có vẻ tốt"); (4) xác nhận mutation là động lực mạnh nhất ⇒ **tiến hóa** là hướng đúng, không phải mẹo vặt.

**Rationale vì sao tách 2 đề xuất:** trước đó tài liệu gộp "novelty-weighted draw" (§5) và "feedback loop" (§6.2) vào một bảng verdict 12 dòng, đọc như **một** hướng duy nhất trong khi §5 **không nói gì** về feedback loop. Sai lệch này làm người đọc tưởng đề xuất chỉ là "đổi trọng số bốc".

**Alternatives considered:**
- Giữ nguyên cấu trúc cũ, chỉ thêm mục "tiến hóa" — rejected: vấn đề không phải thiếu nội dung mà là **2 đề xuất khác nhau về bản chất** (rẻ/rủi ro thấp vs đắt/cần ledger) bị chôn trong cùng một danh sách.
- Vẽ method bằng prose dài — rejected (chỉ đạo operator): method phải có **mermaid** + **citation `file:line`** để khi code thay đổi thì thấy ngay chỗ nào sai.

**Impact on reported results:** Chưa có — vẫn là đề xuất, chưa có code. Nhưng nó **thay đổi thứ tự ưu tiên**: trước đây §7 xếp feedback loop ở "giai đoạn sau" với lý do chung chung; nay có con số 27% vs 11% làm căn cứ định lượng cho việc xếp S6–S7 (mutation) lên trên S5 (ledger).

**Hạn chế của bằng chứng mới:** repo `Ewan-Sutherland` có **2 stars**, không có peer review, và số liệu (27%, +175/+198) **không kèm dataset công khai** để tái lập ⇒ coi là **chỉ báo định hướng**, không phải định lượng chuẩn. Cùng cảnh báo cho `SKILL.md:197` và `SKILL.md:155` (không nêu nguồn số liệu).

**Sentiment:** 9 — bổ sung nguồn ngoài reference đã làm đổi cả thứ tự ưu tiên, và tách 2 đề xuất đã sửa được chỗ tài liệu tự mâu thuẫn.


## 2026-11-25T12:32:34Z | methodology | score: 9

**Decision (quan sát, chưa sửa code):** Ngưỡng renew của watchdog phải được đặt theo **tuổi thọ thật của session**, không theo một hằng số tuyệt đối, và mỗi lần renew phải **kèm một cửa sổ đủ rộng để người vận hành bấm link**.

**Observation (đo trên mailbox + log thật, 2026-11-25):**

| Giờ | Login # | Link inquiry | Mail | Kết quả |
|---|---|---|---|---|
| 12:10:48 | 1/15 | `inq_AUAgjsU8Qx9rCVz3uvYtmamJermtQ1` | có | session còn — nhưng run sau đó **tái dùng session** (10505 s) |
| 15:12:51 | 2/15 | `inq_AUAgjsU26ACzD6H8toiUPzZfxLtdxK` | có | **không ai bấm** → `Biometrics authentication timed out after 240s` (log dòng 3941) |
| 15:47:02 | 3/15 | `inq_AUAgjsUa1CgScQ8162a52NAm2yWLxQ` | có | **không ai bấm** (log dòng 4693) |
| 18:48:56 | 4/15 | `inq_AUAgjsUc1pNhbfxanNuVBD4FLAg1Mj` | có | **không ai bấm** (log dòng 9493) |

Cả 3 link đã kiểm bằng `POST <inquiry_url>` lúc 19:12 → **HTTP 410 `{"detail":"Gone"}`** cho cả 3. Nghĩa là cả 3 lượt login hôm nay đều **vô ích**, dù `LOGIN_DAILY_LIMIT = 15` và platform cho 25/ngày.

**Inference:** token BRAIN sống **~14399 s (4 h)** (đo 2026-11-25: `expiry` mới = 14399). Watchdog renew khi `expiry < WATCHDOG_RENEW_THRESHOLD_SECONDS = 3600`. Sau khi renew thành công, token **mới** lại có ~4 h ⇒ `expiry ≈ 14400 > 3600` ⇒ watchdog **không** renew ngay, nhưng sau ~3 h token cũ xuống dưới 3600 ⇒ renew. Chu kỳ lặp lại ≈ **1 h + 240 s chờ persona + 1800 s cooldown**. Mỗi vòng tiêu **1 login + 1 mail persona**, và link chỉ sống **240 s** (`PERSONA_TIMEOUT_SECONDS`) ⇒ nếu người vận hành không bấm trong 4 phút thì lượt login đó mất trắng.

Ba lần trong ~6,5 h (15:12 → 15:47 → 18:48) khớp với chu kỳ này. `cooldown = 1800 s` không chặn được vì nó chỉ chặn **hai lần liên tiếp quá gần**, còn các lần cách nhau 35 phút và 3 giờ.

**Alternative considered:**
- Tăng `PERSONA_TIMEOUT_SECONDS` (240 → 600) — rejected: 240 s là **tuổi thọ của link** trên platform (đo 2026-11-11; xác nhận lại hôm nay bằng 410), chờ lâu hơn chỉ poll một link chết thêm.
- Tăng `WATCHDOG_RENEW_THRESHOLD_SECONDS` (3600 → 14400) — rejected như lời giải: nếu ngưỡng ≥ tuổi thọ token thì watchdog **không bao giờ** renew ⇒ run dài hơn 4 h chết session. Ngưỡng phải **nhỏ hơn** tuổi thọ, nhưng **phải** đủ lớn để người vận hành kịp bấm link.
- Tính ngưỡng theo **phần trăm tuổi thọ token** (renew khi còn < 25 % ⇒ ~1 h với token 4 h) — đây là hướng đúng: ngưỡng **tự co lại theo tuổi thọ thật**, không phải hằng số tuyệt đối.

**Impact on reported results:** chưa có — nhưng nó quyết định **run dài hơn 4 h có sống hay không**, và nó ăn vào **ngân sách login 25/ngày của platform**. Run hôm nay (13:16 → 19:10, 400 alpha, `session re-logins: 2`) vẫn chạy được vì session cache còn sống tới 21:11; nhưng 2 link persona của nó đã chết.

**Hạn chế:** chưa đo được tần suất thật của việc người vận hành bấm link trong 240 s (chỉ có 1/8 link được bấm trong toàn bộ lịch sử quan sát: 11-21 10:36 và 11-25 12:10). Cần nhiều mẫu hơn trước khi chốt con số.

## 2026-11-25T12:38:29Z | methodology | score: 9

**Decision:** Chọn hướng (C) — **chỉ relogin khi token còn < 500 s** — nhưng kèm **sửa bắt buộc** để hướng này thực sự có tác dụng. Chưa code.

**Vấn đề phát hiện khi red-team (mâu thuẫn thật trong lựa chọn (C)):**

`RELOGIN_THRESHOLD_SECONDS = 1000` (`Functions/constants.py:318`) là ngưỡng **dùng lại session cache** trong `get_session()`:

```python
# Functions/auth/login.py:152
if expiry > const.RELOGIN_THRESHOLD_SECONDS:
    print(f"Reusing cached session, valid for {expiry}s")
```

Ngưỡng watchdog mới (500 s) **nhỏ hơn** ngưỡng cache (1000 s). Nhưng hai ngưỡng này ở **hai đường code khác nhau**:
- `get_session()` (dùng khi run bắt đầu, hoặc guard refresh theo 401) → **tái dùng cache** nếu `expiry > 1000`.
- `force_login()` (`Functions/notify/login.py:142`) → **luôn** login mới, **không** qua `get_session()` ⇒ **không** bị ngưỡng 1000 s chặn.

⇒ Với hướng (C), ngưỡng 500 s **có tác dụng**: watchdog gọi `force_login()` ⇒ token mới sống 4 h ⇒ watchdog không renew cho tới khi token còn < 500 s ⇒ **chu kỳ renew ≈ 4 h thay vì ≈ 1 h** ⇒ từ 3 login/6,5 h xuống **~1 login/4 h**. Đây chính là điều (C) muốn.

**Nhưng còn 2 lỗi ẩn phải sửa cùng lúc, nếu không (C) chỉ sửa nửa vấn đề:**

1. **`check_login` trả 0 khi lỗi** (`Functions/auth/login.py:61-62`): `except Exception: return 0`. Watchdog đọc `expiry <= 0` là "token chết" ⇒ **một lần timeout/429 của `GET /authentication` sẽ kích hoạt renew** ⇒ đốt 1 login cho token vẫn sống. Với ngưỡng 500 s, hậu quả nặng hơn trước: watchdog sẽ renew **đúng lúc token sắp chết** ⇒ nếu lỗi mạng xảy ra đúng thời điểm đó, lượt login đó gần như chắc chắn vô ích. Cần tách "hết hạn" (token thật sự chết) khỏi "không đọc được" (lỗi mạng) — ví dụ trả `-1` cho lỗi, và watchdog **bỏ qua** khi giá trị < 0.
2. **Nhánh 401 của guard có trần riêng**: `BudgetedSessionGuard.MAX_REFRESH_PER_REQUEST = 3` (`Functions/notify/login.py:183`) ⇒ 1 run có thể đốt **3 login** khi gặp 401 liên tiếp, **cộng** thêm các login của watchdog. Tổng ngân sách ngày 15 phải chia cho **cả hai** nguồn. Cần một con số tổng hiển thị trong mail tổng kết (hiện `Login hôm nay: 4/15` — nhưng **không** có `watchdog.renewals`/`failures`).

**Impact on reported results:**
- Số login/ngày giảm mạnh (chu kỳ renew 1 h → 4 h) ⇒ **nhiều alpha hơn cho mỗi lượt login**.
- Nhưng **nguy cơ mới**: khi token thật sự còn < 500 s mà người vận hành **không** bấm persona trong 240 s ⇒ **run chết** (session hết hạn, không còn đường gia hạn) thay vì chạy tiếp được. Đây là đánh đổi **được chấp nhận có chủ đích**: 500 s = 8,3 phút trước khi token chết, và link persona sống 240 s ⇒ người vận hành có **1 cửa sổ 240 s** để bấm; nếu bỏ lỡ, run chết cả thay vì chỉ mất 1 login.
- Với ngưỡng 3600 s (hiện tại), người vận hành có **1 h** để bấm ⇒ tỉ lệ bấm trúng cao hơn, nhưng phải đốt 1 login **mỗi giờ** cho mỗi lần bỏ lỡ. Đây là đánh đổi **login ↔ sống của run**, và (C) đổi sang ưu tiên **sống của run** + **tiết kiệm login**.

**Hạn chế:** chưa đo được tỉ lệ người vận hành bấm link trong 240 s (1/8 link trong toàn bộ lịch sử quan sát được bấm). Nếu tỉ lệ thực tế thấp, hướng (C) sẽ làm run chết thay vì chỉ mất login — cần đo thêm trước khi chốt.

## 2026-11-25T13:06:21Z | methodology | score: 9

**Decision:** **Không gộp** `RELOGIN_THRESHOLD_SECONDS` và `WATCHDOG_RENEW_THRESHOLD_SECONDS` thành một. Hai ngưỡng trả lời **hai câu hỏi khác nhau**, và gộp chúng làm sai cả hai.

**Observation (đọc lại code hiện tại, không cần test thêm):**

| Ngưỡng | Hằng số | Dùng ở đâu | Câu hỏi nó trả lời |
|---|---|---|---|
| cache | `RELOGIN_THRESHOLD_SECONDS = 1000` | `Functions/auth/login.py:152` (`get_session`) | "Session cache còn dùng được không?" |
| watchdog | `WATCHDOG_RENEW_THRESHOLD_SECONDS = 3600` | `Functions/notify/watchers.py:136` (`SessionWatchdog._tick`) | "Có cần **gia hạn chủ động** session sắp chết không?" |

**Inference (vì sao set 900 luôn là SAI):**

1. **Chúng nằm ở hai đường code khác nhau.** `get_session()` (dùng lúc run bắt đầu, và khi guard refresh theo 401) **tái dùng cache** khi `expiry > RELOGIN_THRESHOLD_SECONDS`. `SessionWatchdog` gọi `force_login()` (`Functions/notify/login.py:142`) — đường này **luôn** login mới và **không** đi qua `get_session()` ⇒ **không** bị ngưỡng 1000 s chặn. Nếu gộp về 900: `get_session()` sẽ **không bao giờ** tái dùng cache ⇒ **mỗi lần bắt đầu run là 1 login thật**, kể cả khi token cache còn 3,5 h ⇒ **đốt ngân sách 25 login/ngày của platform** vô ích. Đây là hậu quả nghiêm trọng nhất của việc gộp.

2. **Ý nghĩa khác nhau về hậu quả.** Ngưỡng cache = "biên an toàn của token": dưới mức đó thì coi token là không dùng được, login lại. Ngưỡng watchdog = "mốc cảnh báo": còn nhiều hơn mốc này thì **đừng** đụng vào session của người khác. Gộp chúng ⇒ hoặc watchdog quá tham (đốt login) hoặc cache quá bám (dùng token sắp chết).

3. **Ngưỡng 900 s là một con số không có cơ sở đo.** Token sống ~14399 s (đo 2026-11-25). 900 s = 6,3 % tuổi thọ. Con số này **không** suy ra từ tuổi thọ link persona (240 s) một cách tự nhiên — 240 s là **tuổi thọ của link**, không phải ngưỡng. Ngưỡng duy nhất có cơ sở đo là "đủ lâu để người vận hành bấm link" ⇒ ngưỡng phải ≥ `PERSONA_TIMEOUT_SECONDS` (240 s) + độ trễ đọc mail + độ trễ bấm.

**Alternatives considered:**
- Set `RELOGIN_THRESHOLD_SECONDS = 900` cho cả hai — rejected: xem (1) — mỗi lần bắt đầu run mất 1 login, và ngân sách 25/ngày là tài nguyên **khan hiếm**.
- Bỏ `RELOGIN_THRESHOLD_SECONDS`, chỉ giữ một ngưỡng — rejected: `get_session()` **cần** một ngưỡng riêng để quyết định "dùng cache hay login"; bỏ nó thì `get_session()` hoặc luôn dùng cache (token chết) hoặc luôn login mới (đốt quota).
- Set `RELOGIN_THRESHOLD_SECONDS = 1000` **và** `WATCHDOG_RENEW_THRESHOLD_SECONDS = 900` — **đây là phương án đúng**: hai ngưỡng tách bạch, watchdog dùng con số của riêng nó, và `get_session()` vẫn tái dùng cache an toàn.

**Impact on reported results:** ngưỡng watchdog 3600 → 900 **không** đổi số alpha của các run đã chạy (đã chạy xong). Nó đổi: (a) số login/ngày (chu kỳ renew ≈ `14399 − 900` ≈ 3,75 h thay vì ≈ 3 h ⇒ **ít login hơn**); (b) **rủi ro run chết** — với ngưỡng 900 s, nếu người vận hành không bấm link trong 240 s, token còn ~660 s rồi chết ⇒ **run chết**; với 3600 s, còn ~3360 s ⇒ còn cửa sổ cho lần thứ hai.

**Cơ chế "gửi lại link sau 100 s" — điều kiện tiên quyết:** link persona sống 240 s. Gửi lại **cùng link** ở t=100 s là **vô dụng** về mặt vật lý (link chết ở t=240 s) — nhưng nó **vẫn hữu ích** nếu mục tiêu là **nhắc nhở**: "còn 140 s, hãy bấm". Gửi lại **link mới** thì tốn 1 login ⇒ trái với mục tiêu tiết kiệm login. ⇒ chọn **nhắc lại link cũ + đếm ngược**, và **không** tạo link mới.

**Hạn chế:** chưa đo được tỉ lệ người vận hành bấm link trong 240 s (quan sát: 1/8 link trong toàn bộ lịch sử được bấm). Nếu tỉ lệ thật thấp, ngưỡng 900 s sẽ làm run chết thay vì chỉ mất 1 login — đây là đánh đổi mà người vận hành đã chọn (tiết kiệm login, chấp nhận rủi ro chết run).


## 2026-11-25T13:26:48Z | methodology | score: 8

**Decision:** Hai nguong khac nhau giu chung mot khia "so luoi thoi gian con lai cua token" nhung phuc vu hai muc dich KHAC NHAU, va co me "nhac lai cung link kem dem nguoc" de khong ton login.

**Anh du (ELI5):** token cua run la mot **qua khoa**. `RELOGIN_THRESHOLD_SECONDS` va `WATCHDOG_RENEW_THRESHOLD_SECONDS` la **hai quyen khac nhau tren cung mot qua khoa**:

- Quyen 1 ("token con duoi hon 1000 giay thi co dung duoc chua?"): dung khi **moi chay run**, xem token cache con dung khong de tai dung hay phai login moi. Goc do cua no: **tiet kiem login** (platform chi cho 25 lan/ngay).
- Quyen 2 ("token con duoi hon 3600 giay thi lien he lai chu?"): dung khi **run dang chay**, canh xem token sap chet chua de **gia han truoc khi no chet**. Goc do cua no: **khong de run chet giua chung**.

Hai quyen do **khong the gop** vi chung o hai duong code khac nhau: quyen 1 duoc doc trong `get_session()` (`Functions/auth/login.py:152`), quyen 2 trong `SessionWatchdog._tick()` (`Functions/notify/watchers.py:167`) qua `force_login()` — duong nay **khong** di qua `get_session()`.

**Hau qua neu gop (do bang cach dung nguoc):** ha `RELOGIN_THRESHOLD_SECONDS` xuong 900 de khop voi nguong watchdog thi `get_session()` **khong bao gio** tai dung cache nua => **moi lan bat dau run la 1 login that**, ke ca khi token cache con 3,5 gio => dot ngan sach 25 login/ngay. Chiều nguoc lai thi **vo hai**: nguong 1000 khong chan nguong watchdog.

**Co che "nhac lai cung link" (da chot):** `PersonaWatcher` gui lai **CHUNG link** kem dem nguoc ("con N giay"), **khong** tao link moi => **0 login** ton them. Link persona song `PERSONA_TIMEOUT_SECONDS` (240 s) nen link moi **khong** giup gi: no la link moi, ton 1 login, va lam nguoi van hanh phai bam lai tu dau. Nhac lai link cu chi can 1 thao tac.

**Impact on reported results:** khong doi so alpha cua cac run da chay. No doi (a) so login/ngay — chu ky renew = `14399 - T`: T=3600 cho 3,00 h (khop quan sat 2026-11-25: 15:47 -> 18:48 = 3h01m), T=900 cho **3,75 h**; (b) **rui ro run chet** — T=900 thi bo loi 1 lan con ~660 s roi token chet, **run chet**; T=3600 thi con ~3360 s, con cua so cho lan thu hai. Day la **doi doi luu doi voi so song cua run**, va nguoi van hanh da chon phia tiet kiem login.

**Ha che:** chua do duoc ti le nguoi van hanh bam link trong 240 s (quan sat: 1/8 link trong toan bo lich su duoc bam). Neu ti le thuc te thap, nguong 900 lam run chet thay vi chi mat 1 login.

## 2026-11-25T13:47:59Z | methodology | score: 8

**Decision:** Đánh giá cặp `RELOGIN_THRESHOLD_SECONDS = 500` + `WATCHDOG_RENEW_THRESHOLD_SECONDS = 1000` — **chấp nhận về cấu trúc**, **nêu rõ đánh đổi vận hành**, chưa code.

**Alternatives considered:**
- Giữ `(1000, 3600)` — rejected như lựa chọn "an toàn": chu kỳ renew 3,00 h, ~8 login/ngày, và người vận hành nhận mail persona mỗi ~3 h dù token còn 1 h.
- Gộp về một ngưỡng — rejected: hai ngưỡng ở hai đường gọi khác nhau; hạ `RELOGIN` xuống 900 làm `get_session()` không bao giờ tái dùng cache ⇒ mỗi lần bắt đầu run là 1 login thật.
- `WATCHDOG = 900` — rejected: sau 1 lần bấm trượt token còn 660 s, cần 2040 s cho lần thứ 2 ⇒ tệ hơn 1000 mà không đổi gì về chu kỳ (13,499 vs 13,399 s).

**Rationale:**
- Bất biến bắt buộc: `WATCHDOG_RENEW_THRESHOLD_SECONDS > RELOGIN_THRESHOLD_SECONDS` (assert ở `tests/test_notify_offline.py:866`). Cặp (500, 1000) giữ được.
- Độc lập đã kiểm chứng bằng code: `RELOGIN` chỉ được đọc ở `Functions/auth/login.py:152` (`get_session`); `WATCHDOG` chỉ ở `Functions/notify/watchers.py:136` → `:167` qua `force_login()` — `force_login` **không** đi qua `get_session()`, nên hạ `RELOGIN` không làm ngưỡng watchdog vô hiệu và ngược lại ngưỡng watchdog không chặn `get_session`.
- Chu kỳ renew = `L − T` với `L = 14399` (đo 2026-11-25). T=3600 ⇒ 3,00 h (khớp quan sát 15:47→18:48); T=1000 ⇒ 3,72 h ⇒ **~6,4 renew/ngày thay vì ~8** (−19 % quota login).
- Đánh đổi: sau 1 lần bấm trượt, token còn `1000 − 240 = 760` s; lần thứ 2 của watchdog cần `240 + 1800 = 2040` s ⇒ **không kịp**. Với 3600 s còn 3360 s ⇒ còn cửa sổ. Ở 1000 s, lần thứ 2 phải đi qua nhánh 401 của `BudgetedSessionGuard.refresh()` (`Functions/notify/login.py:229`, `fatal=True`) ⇒ **thêm 1 login + 1 mail**, và bấm trượt lần nữa thì `_halt("persona_timeout")` ⇒ run dừng.

**Impact on reported results:** không đổi số alpha của các run đã chạy. Nó đổi (a) số login/ngày (−19 %); (b) số mail persona/ngày (8 → ~6,4); (c) **rủi ro run chết** — 1 lần bấm trượt ở T=3600 còn cửa sổ cho lần 2, ở T=1000 thì không (phải trải qua 401 guard); (d) `RELOGIN = 500` **không** đổi quota, chỉ dời thời điểm login (từ "chặn lúc start" sang "bất đồng bộ ≤ 120 s sau") và thu hẹp dải token còn sống được chấp nhận lúc start — đánh đổi an toàn, không phải quota.

**Hạn chế:** chưa đo được tỉ lệ người vận hành bấm link trong 240 s (quan sát: 1/8 link trong lịch sử được bấm). Nếu tỉ lệ thật thấp, T=1000 làm run chết nhanh hơn. Đây là đánh đổi đã được người vận hành chọn hướng (tiết kiệm login), nhưng **chưa được xác nhận bằng lời** cho con số 1000 cụ thể.

## 2026-11-25T13:58:24Z | methodology | score: 8

**Decision:** Sửa lại phát biểu sai "bấm trượt 1 lần là chết" ⇒ bấm trượt 1 lần **không** giết run; cái giá của `WATCHDOG_RENEW_THRESHOLD_SECONDS = 1000` là **mất 1 cơ hội bấm** (3 → 2).

**Alternatives considered:**
- Nói "1 lần trượt = chết" — rejected: sai; nhánh 401 của `BudgetedSessionGuard.refresh()` (`Functions/notify/login.py:229`) vẫn cấp 1 login + 1 mail persona sau khi token chết, và chỉ chết khi lần đó cũng trượt.
- Không sửa lại, giữ con số cũ — rejected: con số sai sẽ dẫn tới quyết định sai (đánh đổi bị định giá quá nặng).

**Rationale:** công thức 2040 = 240 + 1800 có hai nguồn, đều đọc từ code:
- 240 s = `PERSONA_TIMEOUT_SECONDS` — watchdog block chờ trình duyệt trong `force_login`.
- 1800 s = `PROACTIVE_REFRESH_COOLDOWN` — mốc `_last_attempt` được set **sau** khi `force_login` trả về ⇒ cooldown đo từ **cuối** lúc chờ, không phải từ đầu attempt.
⇒ attempt #2 chỉ bắt đầu được ở t = 2040 kể từ lúc attempt #1 bắt đầu.

**Impact on reported results:** số cơ hội xác minh persona trước khi run chết: `WATCHDOG=3600` ⇒ **3** (watchdog#1, watchdog#2 t=2040, guard t=3600); `WATCHDOG=1000` ⇒ **2** (watchdog#1, guard t=1000). Cơ chế "nhắc lại cùng link sau 100 s" nhắm vào lần trượt đầu (0 login) nên nó **giảm xác suất trượt lần 1**, không đổi số cơ hội.

**Hạn chế:** tỉ lệ bấm trong 240 s chưa đo được (quan sát: 1/8 link lịch sử được bấm) ⇒ chưa biết "mất 1 cơ hội" có đáng không.

## 2026-11-25T14:12:03Z | methodology | score: 8

**Decision:** `PROACTIVE_REFRESH_COOLDOWN` **giữ nguyên 1800 s**; **không** hạ xuống 100 s. Đề xuất cặp `WATCHDOG_RENEW_THRESHOLD_SECONDS = 1000` + `RELOGIN_THRESHOLD_SECONDS = 500` + cơ chế nhắc lại cùng link sau 100 s (0 login).

**Alternatives considered:**
- `cooldown = 100` — rejected vì 3 lý do (xem rationale).
- `cooldown = 600` — rejected: với `T=3600` worst-case đã 24 login/ngày (vượt local 15); `T=1000` + 600 cho 3 login/chu kỳ ⇒ 19,3/ngày (vượt 15).
- `T=1800` — chưa đề xuất chính thức: chu kỳ `14399−1800` = 3,50 h, 2 cơ hội bấm, worst-case 3 login/chu kỷ ⇒ 18,5/ngày (vượt local 15).

**Rationale:**
- Cooldown là **khoảng nghỉ giữa 2 lần watchdog gửi mail persona**, đo từ **cuối** lúc chờ (`_last_attempt` set sau `force_login` trả về, `Functions/notify/watchers.py:194`). Mỗi lần thử = **1 login thật** + 1 mail.
- Link persona sống `PERSONA_TIMEOUT_SECONDS = 240 s` ⇒ cooldown 100 s ⇒ attempt kế tiếp ở t=340 s, tức link mới tới **sau khi** link cũ chết 100 s; và người vận hành nhận 2 mail cách nhau 100 s trong khi mỗi link cần bấm trong 240 s ⇒ mail chồng mail, không kịp xử lý.
- Ngân sách login (giới hạn local `LOGIN_DAILY_LIMIT = 15`, platform 25/ngày): chu kỳ renew = `14399 − T`. Worst case = mọi lần trượt:
  - `T=1000, cool=1800` ⇒ 2 login/chu kỳ ⇒ **12,9/ngày** ✓ (vừa khớp: 6,4/ngày)
  - `T=1000, cool=100` ⇒ 4 login/chu kỳ ⇒ **25,8/ngày** ✗ (vượt cả 15 lẫn 25)
  - `T=3600, cool=1800` ⇒ 3 login/chu kỳ ⇒ **24,0/ngày** ✗ (vượt 15)
  - `T=3600, cool=100` ⇒ 12 login/chu kỳ ⇒ **96,0/ngày** ✗✗
- Cooldown là thuộc tính **đường watchdog**; nhánh 401 của `BudgetedSessionGuard` **không** có cooldown ⇒ hạ cooldown là điều chỉnh duy nhất đường watchdog, không phải hạ cooldown chung.
- Trùng nghĩa: cơ chế "nhắc lại cùng link sau 100 s" **0 login** (cùng inquiry URL, đếm ngược `240 − elapsed`); cooldown tạo inquiry **mới** (1 login). Hai "100 s" khác loại ⇒ không nên trùng số.

**Impact on reported results:** không đổi số alpha của các run đã chạy. Đổi (a) số login/ngày: 8,0 → 6,4 khi vừa khớp; (b) số mail persona/ngày tương ứng; (c) số cơ hội bấm trước khi run chết: 3 → **2**; (d) `RELOGIN=500` không đổi quota, chỉ dời thời điểm login và thu hẹp dải token còn sống được chấp nhận lúc start.

**Hạn chế:** tỉ lệ bấm trong 240 s chưa đo được (quan sát: 1/8 link lịch sử được bấm) ⇒ chưa biết có chấp nhận mất 1 cơ hội bấm hay không; và worst-case 12,9/ngày vẫn gần giới hạn local 15 ⇒ một ngày nhiều lần trượt có thể chạm trần.

## 2026-11-25T14:12:38Z | methodology | score: 7

**Decision:** Chot lai 3 dac luong bang mot an du duy nhat de moi lai giai thich duoc: "binh xang + the quet + nguoi van hanh".

**Alternatives considered:**
- Giai thich rieng tung hang so voi do thi — rejected: nguoi doc da thay "3 hang so" va khong hinh dung duoc; van can mot mo hinh vat ly chung.
- Bo qua `PROACTIVE_REFRESH_COOLDOWN` khi giai thich — rejected: no la thu ba va nguoi van hanh hoi "3 dai luong" ⇒ no la mot phan cua mau hinh.

**Rationale:** token = nhien lieu trong binh (do day 14399 s = 4 h); gia han token = xin the moi (1 login that) + nguoi van hanh quet (link song 240 s). Ba hang so la ba cau hoi ve cung mot he:
- `RELOGIN_THRESHOLD_SECONDS` = "binh con bao nhieu thi xin the moi?" (1 lan, luc khoi dong) — neu binh con > nguong thi dung binh cu, 0 login.
- `WATCHDOG_RENEW_THRESHOLD_SECONDS` = "binh sap can thi bao toi xin the?" (moi 120 s) — binh con < nguong thi gui mail xin the (1 login).
- `PROACTIVE_REFRESH_COOLDOWN` = "the vua dua khong ai quet, bao lau sau moi dua the MOI?" (dong ho bo nghi giua 2 lan xin the) — KHONG phai nguong cua binh xang.
Dieu kien long nhau: RELOGIN < WATCHDOG (tranh 2 login lien tiep luc khoi dong); COOLDOWN >= 240 (mail khong chong mail + khong dot login); chu ky lap = 14399 - WATCHDOG.

**Impact on reported results:** khong doi gi - chi la cach dien dat cho cac quyet dinh da duoc phan tich o cac entry truoc.

**Hạn chế:** an du gia dinh nguoi van hanh "bi xem" ma khong bam - thuc te do la nguon can cua moi rui ro da luu y.

## 2026-11-25T15:16:51Z | methodology | score: 9

**Decision:** Thay hai ngưỡng (`WATCHDOG_RENEW_THRESHOLD_SECONDS`, `PROACTIVE_REFRESH_COOLDOWN`) bang **mot thang gia han 2 link**, cua so = `SESSION_RENEW_WINDOW_SECONDS = 2 * PERSONA_TIMEOUT_SECONDS = 480 s`; poll 30 s; 2 lan nhac lai moi link tai `(100 s, 200 s)`; `RELOGIN_THRESHOLD_SECONDS = 500`.

**Alternatives considered:**
- Giu ngay de 3600 s + cooldown 1800 s (cu) — rejected: tao cac link moi *sau* khi token da gan chet (dead time) va sinh 8,0 renew/ngay.
- Dung 1 link, gia han lai lien tuc — rejected: khi link chet thi het 240 s de xac nhan, khong co link nao dung duoc.
- Cua so 500 s (khop `RELOGIN_THRESHOLD_SECONDS`) — rejected: 500 khong phai boi so cua 240 ⇒ 20 s trong window khong co link; phai chon 480.

**Rationale:** 240 s la **quy dinh platform** (TTL cua persona inquiry). Thang phai la **boi so cua 240** de hai lien ke phu kin toan bo window: link #1 phu `[480 → 240] s`, link #2 phu `[240 → 0] s`. Vong lap = 14399 − 480 = 13919 s ≈ 3,87 h ⇒ 6,2 renew/ngay (giam tu 8,0). Nhac lai link **khong ton login** (cung mot inquiry dang poll) ⇒ bien mot click-bi-miss thanh mot click, chi ton mail.

**Impact on reported results:** So renew/ngay giam 8,0 → 6,2. Worst case (ca 2 lan proactive bi miss) = 2 login proactive + 1 login guard 401 = 3 login/chu ky ≈ 18,6 login/ngay — **vuot** han muc 25/ngay? khong, 18,6 < 25 nhung sat tran. Co 3 co hoi xac nhan (2 link + 1 guard) thay vì 1.

**Sentiment:** 9 — thay doi so luong renew/ngay va cau truc phat sinh login; reviewer se hoi "vi sao 480".

## 2026-11-25T15:53:39Z | methodology | score: 9

**Decision:** Phat hien mot **drop im lang cua knob**: mail trigger viet `THEME_MODE=theme-regular` nhung `THEME_MODE` khong con la knob (da bi doi ten thanh `MODE` tu commit `8724a4c`/`9832aff`) va khong co alias ⇒ `TriggerKnobs.parse` **bo qua** dong do ⇒ run chay mode mac dinh `theme` (nguong 1.0) thay vi `theme-regular` (nguong platform 2.69/1.58).

**Bang chung (do tren mailbox + file ket qua, khong suy doan):**
- Mail 25/11 12:10 va 13:15 (Message-ID `CAE-grg0urp0r...`, `CAE-grg1yjMhgN...`) deu viet `THEME_MODE=theme-regular`; body con la **mau cu** cua `TriggerKnobs.template()` (da xoa o commit `8724a4c`).
- `uv run` parse body that ⇒ `{'THEME_FIELD': [], 'REGION': ['USA'], 'FIELD_COUNTS': (1,2), 'ALPHA_COUNT': 200, 'WORKERS': 8}` — **khong co `MODE`**.
- `triggered_run.log:3` va `:1012` in `Run mode: theme`; `measured_alphas.jsonl` co 439 dong `theme` + 20 dong `theme-regular` (20 dong `theme-regular` la run 01:15 cu, **khong** phai run 12:10/13:15).
- Hieu ung: 14 alpha duoc danh `potential` theo nguong 1.0, trong do **10 alpha khong dat nguong platform** (chi 4 con lai) ⇒ `session_theme_potential.csv` chua 9 dong "potential" sai.

**Alternatives considered:**
- Sua `MAIL_KNOBS` de them `THEME_MODE` lai - rejected: `MODE` va `THEME_MODE` la hai ten cho mot mode; them ca hai nghia la hai config key phai giu dong bo. Lien quan `knobs.py:71` (`MODE_ALIASES`).
- Chi sua tai lieu - rejected: mail **da gui** trong hop thu van ghi `THEME_MODE`; ma khong doc => lenh bi bo qua, chay sai mode. Xem `Diary/methodology.md` 2026-11-24 (alias `THEME` -> `THEME_FIELD`) cho ly do tu quy tung diem vao **moi cua vao**.

**Rationale:** Mot knob la l **`MAIL_KNOBS` la toan bo be mat ma trigger cham toi**. Mot ten bi bo qua im lang (khong bi tu choi) la dang nguy hiem nhat: run chay bang gia tri mac dinh va nguoi van hanh tin la minh da yeu cau khac. Mode quyet dinh nguong cham diem ⇒ sai mode = sai ket qua bao cao.

**Impact on reported results:** Run 12:10 (40 alpha) va 13:15 (400 alpha) tren 25/11 chay **mode `theme`**, khong phai `theme-regular`. `session_theme_potential.csv` (13 dong) va `total_theme_potential.csv` (14 dong) chua **9/13 dong potential sai** theo ngay platform; chi 4/13 dung. `session_theme_regular_potential_D0/D1.csv` rong (0 byte) vi mode that la `theme`.

**Sentiment:** 9 - anh huong truc tiep den so duoc bao cao (ung vien sai) va la loai bug ma "test xanh" khong bat duoc: parser bo qua ten lạ, khong bao loi.

## 2026-11-25T16:14:30Z | methodology | score: 9

**Decision:** Fix bug drop im lang `THEME_MODE` theo 3 lop, va doi hanh vi "knob la" tu **bo qua im lang** sang **tu choi co loi**.

1. **Alias** `THEME_MODE` -> `MODE` trong `KNOB_ALIASES` (ap cho ca thân mail lan bien moi truong, vi `canonical_knob` duoc goi o ca hai cua vao).
2. **Mail mo dau run** ("Bắt đầu simulate.") **echo `MODE` va `THEME_FIELD`** — hai knob quyet dinh run: mode la nguong cham diem, theme field la pool rut expression. Khong echo ⇒ mat knob khong ai thay.
3. **Tu choi** dong `KEY=VALUE` co ten la, chi khi ten co hinh dang knob (HOA hoac co gach duoi); prose co `=` van bi bo qua.

**Alternatives considered:**
- Sua `MAIL_KNOBS` de them lai `THEME_MODE` — rejected: hai ten cho mot mode ⇒ hai config key phai giu dong bo.
- Chi sua tai lieu — rejected: mail **da gui** trong hop thu van ghi `THEME_MODE`; ma khong doc => lenh bi bo qua.
- Giu nguyen hanh vi im lang, chi them alias + echo MODE — rejected: con nguy co typo (`ALPHA_COUNTS`) bi nuot, cung loai bug, cung im lang.
- Relabel/xoá 9 dong potential sai trong CSV 25/11 — rejected (user chon (a)): file do mo ta trung thuc chay sai mode; sua lai la sua lich su do.

**Rationale:** Mot knob bi bo qua la knob mà run **làm bằng gia tri mac dinh**, va nguoi van hanh khong duoc bao gi. Mode quyet dinh nguong cham diem ⇒ sai mode = sai ket qua bao cao. Do la ly do ma test mau ("test xanh") khong bat duoc bug nay: parser khong bao loi.

**Impact on reported results:** Run 25/11 12:10 (40 alpha) va 13:15 (400 alpha) chay **mode `theme`**, khong phai `theme-regular`. `session_theme_potential.csv` (13 dong) va `total_theme_potential.csv` (14 dong) chua **9/13 dong potential sai** theo nguong platform (chi 4/13 dung). File audit rieng `results/2026-11-25/audit_mode_mismatch.csv` (10 dong) danh sach cac dong sai theo nguong platform — **CSV goc khong sua**. Sau fix, mail dang co `THEME_MODE` se chay dung mode, va mail sai ten se bi tu choi co loi thay vi chay sai.

**Sentiment:** 9 - anh huong truc tiep den so duoc bao cao (ung vien sai) va la loai bug ma "test xanh" khong bat duoc: parser bo qua ten la, khong bao loi.

## 2026-11-25T16:25:00Z | methodology | score: 9

**Decision:** Fix bug drop `THEME_MODE` da duoc **xac nhan end-to-end tren mail that** — hieu luc sau khi restart server (23:18:49 +07) va gui mail tu webmail luc 23:20:18.

**Bang chung (do tren mailbox that + file ket qua):**
- Mail trigger 23:20:18 (`Message-ID <CAE-grg2qZP2cOc59g34ipZxxuKJXr9jbSeua_Uhpx0X2h+TeQw@mail.gmail.com>`) van ghi **`THEME_MODE=theme-regular`** (ten cu) + `THEME_FIELD=` + `REGION=USA` + `FIELD_COUNTS=1,2` + `ALPHA_COUNT=10` + `WORKERS=8`.
- `TriggerKnobs.parse(body)` tren chinh body do ⇒ `{'MODE': 'theme-regular', 'THEME_FIELD': [], 'REGION': ['USA'], 'FIELD_COUNTS': (1, 2), 'ALPHA_COUNT': 10, 'WORKERS': 8}` — **co `MODE`**.
- `triggered_run.log:10015` in **`Run mode: theme-regular → REGION=['USA'], THEME_FIELD=[]`** (truoc fix la `Run mode: theme`).
- Mail "Bắt đầu simulate." (23:21:52) gui ra: **`MODE=theme-regular, REGION=['USA'], THEME_FIELD=[], FIELD_COUNTS=(1, 2), ALPHA_COUNT=10, WORKERS=8.`**
- `session_fail_alphas.csv` moi ghi `mode=theme-regular` (truoc fix: `theme`).
- `session_theme_regular_potential_D0/D1.csv` duoc **clear luc run bat dau** (23:21:52) — dau hieu run dung mode (chi mode `theme-regular` moi co 2 file potential D0/D1).

**Impact on reported results:** Run 25/11 12:10 va 13:15 (440 alpha) van chay sai mode `theme`; 9/13 dong potential trong `session_theme_potential.csv` la potential sai theo nguong platform. Cac run **sau** 23:18:49 chay dung mode theo mail. File audit rieng `results/2026-11-25/audit_mode_mismatch.csv` (10 dong) danh sach dong sai; CSV goc khong sua.

**Sentiment:** 9 - xac nhan truc tiep tren he thong that, khong phai tren test.

## 2026-11-25T16:52:14Z | methodology | score: 7

**Decision:** Tach `Docs/` theo **domain** (`platform` / `system` / `research`) va tiep trong `research` theo **trang thai quyet dinh** (`methodology` / `results` / `concept`).

**Alternatives considered:**
- Giu nguyen `Docs/` phang, chi them muc trong README — rejected: nhan trang "vang thau lan lon" van con.
- Phan theo chu de ky thuat (api / pipeline / research) — rejected: "research" chua phai trang thai; mot topic co the chua ca 3 trang thai.

**Rationale:** Ba trang thai research — da chot, da do, chua chot — co **quyen doc** khac nhau. `methodology` la procedure ta reproduce; `results` la so do voi dieu kien; `concept` la gi chua quyet dinh va **khong duoc** doc nhu ket luan. Tach theo trang thai lam rõ tai lieu nao co the cite trong paper (methodology + results) va tai lieu nao phai dung nhu "huong nghien".

**Impact on reported results:** Khong doi ma so bao cao nao. Anh huong o **citation path**: mot claim trong paper phai tro toi `methodology`/`results`; `concept` khong phai nguon cite. Cac cross-reference section va relative link da kiem lai (0 broken) sau khi tach.

**Sentiment:** 7 - thay doi cach truy xuat tai lieu, reviewer se hoi "vi sao mot tai lieu bi tach ba file".

## 2026-11-25T17:02:00Z | methodology | score: 6

**Decision:** Phan loai tai lieu theo **muc do chac chan cua noi dung** (da do / da chot / chua chot / mo ta platform / mo ta he thong), khong theo chu de; va moi docstring duoc coi la tai lieu phai khop code.

**Alternatives considered:**
- Phan theo chu de ky thuat (api / pipeline / research) — rejected: "research" la chu de, khong phai trang thai; mot chu de co the chua ca ba trang thai.
- Chi tach file, khong tach section — rejected: mot file "vang thau" la nguyen nhan goc cua tan doc.

**Rationale:** Ba trang thai research co **quyen cite** khac nhau: `methodology` va `results` duoc cite trong paper; `concept` chi la huong nghien. Khi gop, nguoi doc khong biet phan nao duoc phep dua vao bai bao. Rule moi (`20-docs-organization`) bien quy tac nay thanh **quy uoc repo** thay vi phu thuoc trí nhớ agent.

**Impact on reported results:** Khong doi so do bao cao. Anh huong o citation path va o kha nang tai lap: checklist 5 diem (link, §-cross-reference, ten endpoint/file/hang/branch ton tai, index khop cay file, cite duoc) la dieu kien de mot tai lieu trong `methodology/`/`results/` duoc dung lam nguon.

**Sentiment:** 6 - quy uoc repo, reviewer se hoi "tai lieu nao duoc cite"; cau tra loi la muc do chac chan.

## 2026-11-26T00:05:00Z | methodology | score: 7

**Decision:** Gop phan "doc file ket qua theo nhanh" ve **mot nguon duy nhat**: `const.all_branches()`, thay the danh sach 6 chuoi hard-code o `main.py` va `session_report.py`.

**Alternatives considered:**
- Chi them 2 nhanh thieu vao `session_report.py` (da lam o turn truoc) — rejected: van con 2 danh sach, buoc them mode thu 4 se lech lai.
- Tuyen `BRANCHES` tu `const` o cap module — giong het, bi tu choi vi `main.py` va `session_report.py` deu la noi doc CSV, ca hai deu nen goi cung mot ham.

**Rationale:** Bug "lệch-im-lặng" khong phai do hai noi "khong biet nhau" ma do **khong co noi nao la nguon**. Mot ham sinh danh sach loai bo kha nang lech: them mode moi chi tac `potential_branch()`.

**Impact on reported results:** Khong doi. Danh sach 6 nhanh va thu tu cua no giong het truoc khi sua (kiem bang `uv run python -c "print(const.all_branches())"` ⇒ `['theme_potential', 'regular_potential_D0', 'regular_potential_D1', 'theme_regular_potential_D0', 'theme_regular_potential_D1', 'fail_alphas']`). Full suite: 546 passed, 1 skipped.

**Sentiment:** 7 - la mot quyet dinh kien truc, khong doi so do, nhung lai dong vai "cau noi" giữa cac module.

## 2026-11-26T19:05:00Z | methodology | score: 9

**Decision:** Ghi kết quả đo multi-simulation vào `Docs/research/results/multi-simulation-measurements.md`, phần quyết định còn mở vào `Docs/research/concept/submit/multi-simulation-open-questions.md`; đồng thời sửa `Docs/platform/api/ace-simulation.md` (giới hạn 7 → **8**, và bổ sung điều kiện "chỉ region+delay phải khớp").

**Alternatives considered:**
- Ghi thẳng kết luận "nên dùng multi" vào `platform/ace-simulation.md` — rejected: đó là **quyết định**, không phải **cơ chế**; và quyết định chưa chốt (tỉ lệ child lỗi chưa đo).
- Sửa luôn code dispatcher để dùng multi — rejected: user nói "KHÔNG CODE CHỈ PHÂN TÍCH"; và thiết kế còn 4 quyết định mở.
- Bỏ qua việc đo giới hạn theo region+delay — rejected: câu hỏi của user là "TÌM HIỂU ONLINE LIMIT CỦA TỪNG REGION + DELAY", và đo được câu trả lời quan trọng: **không tồn tại limit riêng theo region+delay**.

**Rationale:** Đo trên platform (2026-11-26, session thật, permission `MULTI_SIMULATION` có) cho 5 kết luận định lượng:
1. Giới hạn đồng thời là **8**, đo 3 lần (lần 9 luôn 429) — con số **7** trong tài liệu cũ là **sai**.
2. **1 multi = 1 slot** (1 multi(10) + 6 single được nhận, single thứ 7 bị 429). 8 multi(10) cùng lúc được nhận ⇒ 80 alpha in flight.
3. Chỉ `region` + `delay` phải khớp; **universe/decay/neutralization/truncation/testPeriod tự do**.
4. 1 child lỗi ⇒ cả batch `ERROR`, 3 child tốt `CANCELLED` (xác nhận cảnh báo cũ §0 là đúng).
5. Throughput: **70 alpha / 337 s** (7 multi(10)) so với **3 alpha / 177 s** (3 single) ⇒ 12× alpha/giây.

**Impact on reported results:** Không đổi số đo của bất kỳ run nào (không sửa code). Nhưng nó **đổi một con số đã nằm trong tài liệu**: giới hạn 7 → 8, và `SUBMIT_SLOTS = 3` của dự án **dưới mức** platform cho phép. Con số 7 là nguồn của cảnh báo "3 slot thì an toàn"; nó sai, nên cảnh báo cũng cần xem lại.

**Sentiment:** 9 — đo thật trên platform lúc 00:00 giữa đêm; sửa được một con số sai đã ăn vào tài liệu, và mở ra một đường tăng tốc 12× mà không cần code.

## 2026-11-26T09:00:00Z | methodology | score: 9

**Decision:** Bo sung §9 vao `Docs/research/results/multi-simulation-measurements.md` — do phan ung cua tung region voi multi tren **toan bo 17 cap (region, delay)**; dong thoi cap nhat `Docs/platform/api/ace-simulation.md` va `Docs/research/concept/submit/multi-simulation-open-questions.md`.

**Alternatives considered:**
- Ghi ket luan "khong co limit rieng theo region" vao `platform/ace-simulation.md` — rejected: tai lieu do giu **co che**, con so do va dieu kien do thuoc `research/results/`.
- Do 8 luong song song va lay so do nhanh — rejected: cho ra 4 scope `ERROR` 0/10 alpha va nhieu `504`, tuc la **nhieu** mau mau khong tin. Phai do tuần tu.
- Chi do USA (nhu lan truoc) — rejected: cau hoi cua user la "các region phản ứng thế nào", cau tra loi phai phu 17/17 cap.

**Rationale:** Do tuần tu (mot scope tai mot thoi diem), payload dung **field id that cua cache tung region** (`cache/<REGION>_<delay>_<universe>/matrix.npz`), 10 expression khac nhau tren 10 field khac nhau. Ket luan:
1. **Khong co limit rieng theo region.** multi(11) bi `400` o **ca 17 cap** ⇒ gioi han batch 2..10 la hang so toan cuc.
2. **Multi khong hong o region nao:** 17/17 cap `COMPLETE`, **10/10 alpha co id**.
3. **Latency cua mot batch khong phu thuoc 1 hay 10 alpha** (ratio 0,52x-1,79x quanh 1,0). Khong region nao loi ro ret, khong region nao bat loi.
4. **Nen backtest khac nhau gap 9x** giua cac region: single 73 s (USA/1) → 657 s (HKG/1). Day la dac tinh cua **region**, khong phai cua multi ⇒ **khong co ly do chia batch nho hon cho region cham**.
5. **Tran 8 slot da gan du de gay `504`**, khong chi 429 ⇒ `SUBMIT_SLOTS` tang phai xu ly ca 504 (HTML) chu khong chi 429.

**Impact on reported results:** Khong doi so do cua run nao (khong sua code). Nhung no sua mot **ket luan dang sai** (region khong ho tro multi — that ra la trieu chung qua tai) va them mot so duoc dung cho quyet dinh `SUBMIT_SLOTS`. §3.2 cua file open-questions chuyen tu "chua do" sang "da do".

**Sentiment:** 9 — do duoc 17/17 cap, sua duoc mot ket luan sai, va phat hien ra rang tran 8 slot kem hon du chung ta nghi (no khong chi chan bang 429 ma con tra 504).

## 2026-11-26T12:15:00Z | methodology | score: 7

**Decision:** Ghi ý tưởng của operator về thang gia hạn session vào `Docs/research/concept/ops/session-renewal-ladder.md`, theo dạng **bảng đối chiếu từng mốc** (ý tưởng ↔ code), thay vì sửa code.

**Alternatives considered:**
- Sửa code cho khớp đúng mốc `t+380`/`t+140` của operator — rejected: hai mốc đó **rơi vào sau khi link persona đã chết** (TTL thật 240 s, đo 2026-11-11 tay) ⇒ mail gửi đi sẽ đưa operator tới trang bị từ chối. Sửa code để khớp sẽ làm cơ chế tệ hơn.
- Coi ý tưởng là "đã xong, không cần ghi" — rejected: có **hai điểm lệch thật**, và một người đọc sau sẽ không biết vì sao lệch. Ghi ra là để lệch được trả lời.
- Sửa `Docs/system/notify/notify.md` §5 để mô tả cách operator nói — rejected: `system/` mô tả **code đang chạy**; ý tưởng của operator là `concept/`.

**Rationale:** Bốn mốc trong ý tưởng đã có trong code dưới dạng khác:
1. "t > RELOGIN_THRESHOLD_SECONDS thì chạy tiếp" ⇒ `SessionWatchdog._tick` dừng khi `expiry >= SESSION_RENEW_WINDOW_SECONDS` (480 s). `RELOGIN_THRESHOLD_SECONDS` (500 s) là knob **khác**: nó quyết định `get_session()` có tái dùng **token cache** lúc bắt đầu run không.
2. "t+480 re-login 1 lần" ⇒ đúng: link #1, 1 login, 1 mail kèm đếm ngược.
3. "t+380 re-login cùng token" ⇒ code **mail lại cùng link** (0 login) tại `PERSONA_REMIND_SECONDS = (100, 200)` tính từ lúc tạo link — tức `t+100`, `t+200`, không phải `t+380`.
4. "t+240 re-login token mới" ⇒ link #2, **1 login mới** (inquiry mới), nhưng **token session chỉ đổi khi inquiry được verify** — nên "token mới" và "inquiry mới" là hai thứ khác nhau.

**Impact on reported results:** Không đổi hành vi code, không đổi số đo nào. Nó **đặt tên** cho hai cơ chế đang tồn tại (reminder 0-login vs renew 1-login) và giải thích vì sao mốc của operator không thể copy nguyên.

**Sentiment:** 7 — hai điểm lệch được nêu rõ, trong đó một điểm là lỗi thiết kế tiềm ẩn đã được tránh (mail link chết).

## 2026-11-26T12:30:30Z | methodology | score: 8

**Decision:** Phân tích (không code, không test) hiện tượng "verify xong vẫn nhận 3 email persona nữa". Kết luận: **đây là hành vi đúng theo code, không phải bug** — và cơ chế reminder **cố ý không hề biết** trạng thái verify.

**Alternatives considered:**
- Coi là bug và sửa ngay: rejected ở lượt này — user nói rõ "chỉ yêu cầu phân tích", và ngưỡng "dừng reminder khi nào" là quyết định vận hành (chờ session mới? chờ `refresh_count` tăng? ngay khi file link bị xoá?) chưa có đáp án.
- Gửi tín hiệu "đã verify" từ login thread sang watcher: là hướng sửa đúng, nhưng **chưa đề xuất chi tiết** trong lượt này.

**Rationale (đối chiếu code hiện tại, không dựa vào tài liệu):**

1. **Nhánh gửi mail đầu tiên** — `PersonaWatcher.run()` (`Functions/notify/watchers.py:60-73`): `url not in self._sent` ⇒ gửi `send_persona`, đánh dấu `_sent`.
2. **Nhánh nhắc lại** — `elif url and url in self._sent: self._remind(url)`. `_remind()` (`:75-97`) chỉ kiểm **ba** điều: (a) `moment in sent` (đã nhắc mốc này chưa), (b) `age < moment` (chưa tới mốc), (c) `remaining > 0` (link còn sống). **Không có** điều kiện nào về trạng thái verify.
3. **Nguồn URL không biết gì về verify** — `_read()` (`:119-129`): đọc file `.brain/persona_url.txt`; nếu rỗng thì lấy `self.tracker.persona_url`. `LoginTracker._remember_persona_url()` (`Functions/notify/login.py:72-84`) **giữ nguyên** URL sau khi persona được verify; file bị xoá nhưng biến nhớ vẫn còn ⇒ `_read()` **không bao giờ** trả về rỗng sau khi link đã từng xuất hiện.
4. **Dấu hiệu duy nhất của "đã verify" là `tracker.session` đổi** — `_tracked_start_session` (`:86-120`) chỉ set `self.session = session` **sau khi** `start_session` trả về session, tức là sau khi platform trả `201` cho inquiry. `SessionWatchdog._tick` (`watchers.py:252-262`) cũng chỉ đặt `_step = 0` **sau** khi `force_login` trả session. **Cả hai đều nằm ở thread khác**, và `PersonaWatcher` **không hề đọc** `tracker.session` hay `guard.refresh_count`.

⇒ Số email dư = số mốc reminder còn nợ trong `PERSONA_REMIND_SECONDS = (100, 200)` tại thời điểm user verify. Với link sống 240 s: verify xong ở t=60 s ⇒ còn mốc 100 và 200 ⇒ **2 email**. Nếu verify xong sớm hơn (t<100 s) ⇒ **2 email**. "3 email" mà user thấy = **1 mail link đầu + 2 mail nhắc lại** — tức đúng bằng `PERSONA_REMIND_SECONDS` có 2 phần tử. Không có mốc thứ ba nào trong code.

**Impact on reported results:** Không đổi số đo nào. Hành vi hiện tại là **spam có tính toán** (nhắc lại đúng 2 lần, mỗi lần kèm đếm ngược) chứ không phải spam vô hạn. Nhưng nó **không phân biệt** "user chưa bấm" với "user đã bấm xong" — hai tình huống đối lập về nghĩa mà cùng sinh ra mail.

**Sentiment:** 8 — tìm ra cơ chế chính xác (thiếu điều kiện huỷ ở `_remind`, không phải lỗi đếm) và giải thích được vì sao con số "3" khớp với code; đồng thời chỉ ra đúng chỗ cần quyết định (ngưỡng dừng reminder) mà không tự ý sửa.

## 2026-11-26T12:38:00Z | methodology | score: 6

**Decision:** Trong 3 phương án dừng reminder, chọn **phương án A** — dừng ngay khi persona **đã verify**, và tín hiệu là một trạng thái "inquiry còn đang chờ" do `LoginTracker` giữ.

**Alternatives considered:**
- **B** (xoá hẳn cơ chế reminder, chỉ giữ 1 mail đầu): rejected — reminder là đường cứu duy nhất khi user **bỏ lỡ** mail đầu; bỏ nó là mất cơ hội recover mà không thu được gì (spam đã bị A xử lý).
- **C** (giữ reminder nhưng đổi nội dung thành "session còn Ns"): rejected — vẫn là mail ⇒ vẫn là spam; chỉ đổi nghĩa, không đổi số lượng.

**Rationale:** Reminder chỉ có **ý nghĩa** khi inquiry **còn đang chờ** user bấm. Nếu user đã bấm xong, link đó đã hết ý nghĩa hoàn toàn ⇒ nhánh "chưa verify" là điều kiện **cần và đủ** để quyết định gửi reminder. Điều kiện này **đã có sẵn trong code** ở một chỗ duy nhất: `BrainLogin.start_session` chỉ trả về session (⇒ đã verify) sau khi platform trả `201` cho inquiry. `_tracked_start_session` biết điều đó (`session is not None`) nhưng **không lưu** nó — nó chỉ set `self.session`. `SessionWatchdog` cũng biết (`force_login` trả session) nhưng ở thread khác.

⇒ Dạng thức thực thi tối thiểu: `LoginTracker` giữ `pending_inquiry` (URL của inquiry đang chờ), set khi `start_session` bắt đầu poll, xoá khi nó kết thúc (verify thành công **hoặc** timeout). `PersonaWatcher._remind()` hỏi `tracker.pending_inquiry` — hỏi **đúng** nơi có câu trả lời, thay vì suy đoán từ `tracker.session` (đó là trạng thái của *session*, không phải của *inquiry*, và nó vẫn đúng sau khi session chết).

**Impact on reported results:** Không đổi số đo. Nó đổi **số mail**: mỗi inquiry mất **tối đa 3 mail** (đầu + 2 nhắc) khi user bấm sớm; sau khi sửa, mỗi inquiry mất **1 mail** nếu user bấm trong 100 s đầu, và **3 mail** nếu user **không** bấm — tức là nhắc lại chỉ còn chạy đúng khi nó hữu ích.

**Sentiment:** 6 — chọn hướng sửa đúng nguyên nhân (thiếu điều kiện), nhưng chi tiết cài đặt (tên biến, chỗ đặt, cách reset) chưa được chốt ⇒ cần user duyệt trước khi code.

## 2026-11-26T13:27:57Z | methodology | score: 8

**Decision:** Implement phương án A — **dừng nhắc lại link khi inquiry đã kết thúc** (đã xác minh **hoặc** timeout). Tín hiệu lấy từ login (`BrainLogin.pending_inquiry`), truyền qua `LoginTracker.awaits_confirmation(url)`, và watcher hỏi trước khi gửi.

**Alternatives considered:**
- Dừng theo `tracker.session` (đổi ⇒ đã verify): rejected — `session` là trạng thái của *session*, không phải của *inquiry*; nó vẫn "đúng" sau khi session chết, nên nó không trả lời được câu hỏi "còn cần click không".
- Bỏ hẳn cơ chế reminder (phương án B): rejected — mất đường cứu duy nhất khi user bỏ lỡ mail đầu.
- Đổi nội dung reminder thành "session còn Ns" (phương án C): rejected — vẫn là mail ⇒ vẫn là spam.
- Tín hiệu "đã verify" đặt ở `LoginTracker` (nơi `_tracked_start_session` thấy `session is not None`): rejected — tracker chỉ thấy kết quả **sau khi** `start_session` trả về, tức là **sau** khi cả quá trình poll đã kết thúc; tín hiệu tới muộn để watcher dùng được trong lúc poll còn chạy. `pending_inquiry` nằm ở login là vì nó thay đổi **trong lúc** poll, đúng lúc watcher cần biết.

**Rationale:** Reminder tồn tại để biến **một cú click bị bỏ lỡ** thành một cú click. Khi user đã bấm xong thì **không còn cú click nào bị bỏ lỡ** ⇒ nhánh đó không còn đúng nghĩa. Điều kiện "còn cần click" là điều kiện **cần và đủ**.

**Hai đường thoát của inquiry đều phải tắt reminder:** xác minh thành công (`201`) **và** timeout. Lý do: sau timeout, link đã chết (platform trả "Session expired" sau ~4 phút) ⇒ mail nhắc lại link chết là mail sai, và nó cũng không giúp được gì.

**Hướng lỗi khi không biết:** login không theo dõi inquiry ⇒ coi như **"còn đang chờ"** ⇒ vẫn nhắc lại. Mail thừa là tổn thất nhỏ; mất link là tổn thất lớn (mất session của run).

**Impact on reported results:** Không đổi số đo, không đổi số login (reminder vẫn 0 login). Đổi **số mail**: mỗi inquiry đã xác minh ⇒ **1 mail** thay vì **3 mail**. Mỗi inquiry **không** xác minh ⇒ vẫn **3 mail** (đúng mục đích của reminder).

**Sentiment:** 8 — sửa đúng nguyên nhân, có test offline chứng minh cả hai nhánh (đã xác minh / chưa xác minh), và hành vi cũ của test cũ **không** bị đổi.

## 2026-11-26T13:41:03Z | methodology | score: 7

**Decision:** (CHƯA CODE — đánh giá) Định nghĩa ngữ nghĩa của 2 knob mới `DELAY` và `UNIVERSE` theo **cùng một hợp đồng** với `REGION`: rỗng = wildcard (không lọc), không rỗng = **giao của các filter**, và một filter không khớp được với bất kỳ scope nào trong vùng đang lọc ⇒ **pool rỗng ⇒ `ValueError` ngay lúc dựng pool** (không fallback, không âm thầm rút bỏ filter).

**Alternatives considered:**
- Fallback im lặng (bỏ filter không khớp, rút scope hợp lệ khác): rejected — lặp lại đúng lỗi của `THEME_FIELD` đã biết: "cặp không khớp ⇒ run ra 0 alpha (không crash, không tốn quota)" (`Docs/system/notify/notify.md` §13). Người vận hành không biết vì sao run rỗng.
- Validate từng giá trị độc lập (`DELAY=0` hợp lệ vì USA có D0): rejected — `DELAY`/`UNIVERSE` **không** có namespace toàn cục độc lập; tính hợp lệ phụ thuộc `REGION`. Validate theo *giao* mới đúng.
- `UNIVERSE` là danh sách "tên universe toàn cục" như `THEME_FIELD`: rejected — 12/17 tên universe chỉ thuộc **một** region (`TOP2000U`→CHN, `TOPCS1600`→EUR, `TOPSP500`→USA, `TOPDIV3000`→GLB…), nên coi nó là namespace toàn cục sẽ tạo ra filter luôn rỗng với 5 region.

**Rationale:** Taxonomy đo từ `config/scopes.yaml` (17 pair, 17 tên universe, 41 scope hợp lệ):
- Delay theo region: `AMR/CHN/DEU/EUR/GBR/USA` = [0,1]; `ASI/GLB/HKG/IND/KOR` = **[1]**.
- `UNIVERSE` là **tên phụ thuộc region**: `TOP3000` ở cả GLB và USA nhưng là 2 thị trường khác nhau; `TOP500` ở 5 region.
⇒ `REGION` là filter **tầng trên**; `DELAY` là filter tầng giữa; `UNIVERSE` là filter tầng dưới. Giao của 3 tầng mới là tập scope hợp lệ.

**Impact on reported results:** Nếu triển khai, phân bổ scope của mọi run sẽ đổi (pool nhỏ hơn ⇒ mỗi alpha dễ rơi vào scope ít field hơn ⇒ nhiều alpha bị skip hơn). Ngưỡng sharpe **không** đổi (mode quyết định ngưỡng, không phải knob). Nhánh kết quả `potential_D0/D1` không đổi tên.

**Sentiment:** 7 — chưa có code, nhưng hợp đồng ngữ nghĩa được chốt trước khi viết để tránh "code trước, nghĩa sau".

## 2026-11-26T14:10:36Z | methodology | score: 8

**Decision:** (CHƯA CODE — đánh giá) Xác nhận `THEME_FIELD` **là** `categoryid` (tầng 4 của cây phân loại), và `subcategoryid` là **tầng 5**, `datasetid` là **tầng 6**; `fieldid` là **lá** (tầng 7), không phải một "tầng" nữa. Đồng thời: `subcategoryid` **không** phải namespace phẳng như `categoryid` — nó phụ thuộc scope.

**Alternatives considered:**
- Xem `fieldid` là "tầng thứ 6" (như đề xuất của user): rejected — `fieldid` là **lá** của cây, không phải một node của phân loại. Không có "bộ fieldid" nào để lọc theo (một fieldid = đúng một field). Lọc theo `fieldid` chỉ có nghĩa là chỉ định đúng những field đó, tức là **thay thế** draw chứ không **giới hạn** nó.
- Xem `datasetid` là tầng 6 và `fieldid` là tầng 7 (thêm 1 tầng nữa): rejected — không có node "field" trong phân loại; `/data-fields` là *payload* của field, mỗi field mang context của dataset nó thuộc về.

**Đo (cache 41 scope, 520 065 dòng field, 2026-11-26):**
- Cây phân loại là **cây nghiêm**: `datasetid` không bao giờ nằm dưới >1 `categoryid` (0/297). `subcategoryid` không bao giờ nằm dưới >1 `categoryid` (0/40) — **toàn cục**, khác `universe`.
- `subcategoryid` **luôn** có tiền tố `<categoryid>-` (520 065/520 065 dòng) ⇒ tên nó tự chứa tầng cha.
- Phạm vi: 16 `categoryid` / 40 `subcategoryid` / 297 `datasetid` toàn cục.
- Nhưng **theo scope**: chỉ **1** subcategory (`news-news`) có mặt ở **mọi** scope; 27/40 ở ≥50% scope. Và **895/998** cặp (subcategory, scope) là **partial** ⇒ một subcategory có mặt trong scope A chưa chắc có mặt trong scope B.

**Rationale:** Ba tầng filter có **tính chất khác nhau**, không phải cùng một loại:
| tầng | ví dụ | không gian tên | phụ thuộc scope? |
|---|---|---|---|
| 4 `categoryid` | `model`, `pv` | **phẳng, 16 tên** | có (4/16 ở mọi scope) |
| 5 `subcategoryid` | `model-mlai-models` | **phẳng, 40 tên**, tự chứa cha | **mạnh** (1/40 ở mọi scope) |
| 6 `datasetid` | `model109` | phẳng, 297 tên | rất mạnh (1–38 scope/dataset) |

⇒ `THEME_FIELD` (tầng 4) hợp đồng "rỗng = wildcard" là hợp lý vì `categoryid` là namespace phẳng. `subcategoryid` **cũng** phẳng — nhưng vì mỗi tên tự mang tiền tố cha, một `subcategoryid` mà scope không có ⇒ **raise sớm** (như `_check_theme_field` đang làm), chứ không phải "im lặng không khớp".

**Impact on reported results:** Nếu thêm knob tầng 5 (`SUB_CATEGORY`) và tầng 6 (`DATASET`), phân bổ field của run đổi ⇒ phải nêu rõ trong báo cáo. `THEME_FIELD` không đổi hành vi.

**Sentiment:** 8 — đo được bằng chứng cho từng khẳng định (cây nghiêm, tiền tố, độ phủ theo scope), và nó chỉ ra một asymmetry quan trọng: `categoryid` phẳng ở mức *tên* nhưng **không** phẳng ở mức *phạm vi scope* — nên "validate từng giá trị độc lập" vẫn là hợp đồng đúng cho tầng 4/5, còn "giao" mới đúng cho tầng scope (region/delay/universe).

## 2026-11-26T14:10:36Z | methodology | score: 7

**Decision:** Phân tầng filter của run nên theo **độ sâu của cây**, và mỗi tầng có một hợp đồng riêng. Đề xuất 3 tầng lọc field (thêm vào `THEME_FIELD`): `SUB_CATEGORY` (tầng 5) và `DATASET` (tầng 6) — nhưng **chỉ khi** có nhu cầu thực nghiệm; `THEME_FIELD` (tầng 4) đã đủ cho "đào một chủ đề".

**Alternatives considered:**
- Gộp `SUB_CATEGORY` + `DATASET` vào một knob `THEME_FIELD` nhiều tầng (giá trị là `model` hoặc `model-mlai-models` hoặc `model109`): rejected — phá vỡ hợp đồng "rỗng = wildcard" (một knob rỗng sẽ không còn nghĩa là "mọi thứ"), và làm tầng lọc mơ hồ: `model` là cha của `model-mlai-models`, nên `THEME_FIELD=model,model-mlai-models` có nghĩa gì?
- Chỉ thêm `DATASET` (bỏ qua tầng 5): rejected — `datasetid` là tầng quá hẹp (1–38 scope/dataset); lọc theo nó gần như chỉ định field, mất tính "chủ đề".
- Có `SUB_CATEGORY` nhưng không có `DATASET`: **đây là phương án hợp lý nhất** — tầng 5 là "chủ đề con" đủ hẹp để là một chủ đề, và 40 tên là namespace phẳng.

**Rationale:** `categoryid` đã rất thô (`model` = 7891+ field, 11 subcategory, 79 dataset). `subcategoryid` là mức chi tiết đúng: trung bình ~1000 field/subcategory ở scope lớn, và tên tự mang cha nên lọc theo nó **không cần biết `THEME_FIELD`** (nhưng nên kiểm tra nhất quán cha-con, nếu không thì `SUB_CATEGORY=model-mlai-models` + `THEME_FIELD=pv` là mâu thuẫn).

**Impact on reported results:** Chưa có. Đề xuất, chưa triển khai.

**Sentiment:** 7 — đề xuất có căn cứ đo, nhưng đề xuất thêm knob thì tốn phạm vi mà chưa có nhu cầu thực nghiệm chứng minh.

## 2026-11-26T14:21:56Z | methodology | score: 7

**Decision:** Bác bỏ "tầng `themes`" và "tầng 7 = Neutralize". Cả hai đều **không phải tầng của cây phân loại field**.

**Lý do bác `themes`:** cột `themes` của `/data-fields` và `/data-sets` đã được **đo**: rỗng 100% (57 356/57 356 dòng MATRIX của `USA/delay1/TOP3000`) → vô dụng, nên `fetch_scope` **cố ý không giữ** nó (`Docs/research/concept/generation/next-direction.md` §2, bảng "Cột bị bỏ"). Tôi đã đọc `Docs/platform/catalog/data-description.md` (chỉ liệt kê tên cột) mà **không** đọc tới nơi đo nó ⇒ đã đưa ra một "tầng 7" trên cơ sở tên cột chứ không phải dữ liệu. **Sai của tôi.**

**Lý do bác "Neutralize = tầng 7":** `neutralization` không thuộc cây phân loại field. Nó là **setting đo** (cùng hạng với `decay`, `truncation`), **rút per-alpha** từ `NEUTRALIZATION_WEIGHTS` đã đo trên archive, và **không** lọc field nào. Ba lý do cụ thể:
1. **Khác hạng:** region/delay/universe/category/subcategory/dataset/field đều là *cái được chọn*; neutralization là *cách đo alpha đã chọn*.
2. **Không phải filter:** không có "trường neutralization" nào để lọc — nó không thu hẹp tập field.
3. **Đã có cơ chế riêng và đã đo:** `NEUTRALIZATION_WEIGHTS` (11 mode, weight 2–6) là kết quả đo trên archive 777 alpha, không phải lựa chọn mặc định.

**Alternatives considered:**
- Gọi `neutralization` là "tầng 7" của scope: rejected — scope là *điều kiện đo* của alpha (region+delay phải khớp để gom multi), còn neutralization là *tham số đo*; trộn hai loại làm mất ranh giới "cái gì được chọn" vs "cái gì đo".
- Đưa `neutralization` vào `scope_pool` như một tầng của cây: rejected — nó **không thu hẹp** pool: mọi scope đều nhận được mọi neutralization hợp lệ ⇒ thêm nó vào pool là thêm một node không lọc gì.
- Thêm knob `NEUTRALIZATION` (list) cho phép ép giá trị: khả thi về kỹ thuật, nhưng đây là **feature mới**, không phải "tầng" của cây — và nó sẽ làm thay đổi hành vi draw của mọi run (mất trọng số đã đo). Cần user duyệt riêng.

**Impact on reported results:** Không đổi gì — đây là phân tích, không code.

**Sentiment:** 7 — sửa được một lỗi của chính mình (đọc tên cột thay vì đọc phép đo), và phân biệt được "tầng của cây" với "tham số đo".

## 2026-11-26T14:21:56Z | code-technique | score: 8

**Where:** `Docs/research/concept/generation/next-direction.md` §2 (bảng "Cột bị bỏ"), `Docs/platform/catalog/data-description.md` §2.1

**Pattern:** Khi một tài liệu **liệt kê** tên cột của API và một tài liệu khác **đo** cột đó, thì tài liệu đo là nguồn sự thật. Cột bị loại khỏi cache không phải vì nó không tồn tại, mà vì **nó rỗng**.

**Why:** Tôi đã đọc `Docs/platform/catalog/data-description.md` (liệt kê `themes` trong 19 cột của `/data-fields`) và kết luận đây là "tầng phân loại thứ 7" của platform — trong khi `Docs/research/concept/generation/next-direction.md` §2 đã đo: `themes` **rỗng 100%** (57 356/57 356) nên `fetch_scope` cố ý không giữ. Tên cột trong danh sách **không** nói được cột đó có dữ liệu hay không.

**Reusable in:** mọi lần đề xuất thêm một chiều phân loại mới: kiểm tra cột đó **có dữ liệu không** trước khi xây cây trên nó. Và khi đọc `Docs/platform/`, luôn đối chiếu với `Docs/research/` — tài liệu research có các phép đo, tài liệu platform chỉ có mô tả API.

**Sentiment:** 8 — lỗi này chỉ lộ ra khi đọc **hai** tài liệu; đọc một tài liệu thôi thì rất dễ đoán sai.

## 2026-11-26T14:57:24Z | methodology | score: 8

**Decision:** Bộ lọc 6 tầng + 1 knob setting cho run, với ngữ nghĩa **thống nhất**: `[]` = ALL (wildcard, không thu hẹp), non-empty = FORCE (ép). Tầng scope (1-3) lọc *trên scope triple* trước khi draw; tầng catalog (4-6) lọc *trên row field* lúc draw. Knob chỉ có tác dụng dưới `MODE=theme` và `MODE=theme-regular`; dưới `MODE=regular` cả 7 knob bị xoá về `[]`.

**Quyết định của operator (đã chốt, 2026-11-26):**
1. **Chính sách lỗi = RAISE.** Filter rỗng ở scope đang rút ⇒ raise, run chết. Giữ đúng tinh thần `_check_theme_field` hiện tại.
2. **`NEUTRALIZATION` ép ĐỀU** trên tập mode được nêu (1:1), **không** giữ trọng số tương đối đã đo trong `NEUTRALIZATION_WEIGHTS`.
3. **Nguồn 40 `subcategoryid` + 297 `datasetid` = snapshot `config/taxonomy.yaml`** (+ `Docs/platform/catalog/taxonomy.md`), theo đúng tiền lệ `config/scopes.yaml`.
4. **Tên knob = `NEUTRALIZATION`** (khớp tên trường `settings.neutralization` của platform), không phải `NEUTRALIZE`.

**Alternatives considered:**
- Chính sách lỗi **skip scope + báo cáo** (thay vì raise) — rejected: operator chọn raise; lý do ủng hộ là "đừng giấu mất một scope không phù hợp", nhưng quyết định là của operator và raise là hành vi hiện tại.
- `NEUTRALIZATION` ép **theo trọng số tương đối đã đo** (MARKET 6, INDUSTRY 3 ⇒ 2:1) — rejected: operator chọn đều, để "test N mode này" có phân phối 1:1 dễ nói.
- **Hardcode** 40+297 id trong `Functions/trigger/knobs.py` — rejected: 297 dòng hằng số phải cập nhật mỗi lần platform thêm dataset.
- **Đọc từ cache lúc runtime** — rejected: chậm (~4 s đọc 123 archive) và clone mới không có cache ⇒ không validate được.
- Đổi tên `THEME_FIELD` → `CATEGORY` cho đúng nghĩa tầng 4 — rejected: tên đã chạy thật, đã có alias `THEME`, đã có trong mail template và `Docs/`; đổi tên là đổi contract của mail trigger.

**Rationale:** Ngữ nghĩa `[]` = ALL cho cả 7 knob là điều kiện để "ép" có nghĩa: một knob rỗng không bao giờ làm mất gì, còn knob có giá trị là yêu cầu tường minh. Mode là quyết định về run, nên nó outrank knob ⇒ `apply_mode` xoá cả 7 knob dưới `regular`. Về khoa học: **ép `NEUTRALIZATION` không chỉ là lọc** mà là **đổi chế độ thực nghiệm** — nó bỏ tính đa dạng setting per-alpha mà `NEUTRALIZATION_WEIGHTS` (đo trên archive 777 alpha) được tối ưu trên đó. Phải ghi rõ điều này trong `Docs/research/methodology/` khi implement.

**Impact on reported results:** Chưa đổi gì — mọi run hiện tại dùng `[]` cho mọi knob ⇒ bit-exact. Nhưng phải snapshot pre/post numerics (rule 09) vì pha 2 đụng `drawable_positions`/`categories_of` — tức là numerics của draw. Đề xuất implement 2 pha: pha 1 scope 3 tầng + `NEUTRALIZATION`; pha 2 catalog 3 tầng.

**Sentiment:** 8 — 4 quyết định thiết kế đã chốt trước khi viết code, tránh phải làm lại.

## 2026-11-26T15:46:00Z | methodology | score: 9

**Decision:** Suy ra ba tầng catalog (`categoryid` → `subcategoryid` → `datasetid`) từ chính cache catalog, và dùng `config/taxonomy.yaml` làm nguồn sự thật cho 40 subcategory + 297 dataset — đúng tiền lệ của `config/scopes.yaml`.

**Alternatives considered:**
- Ghi tay 16/40/297 giá trị vào `Functions/trigger/knobs.py` như `valid_theme_fields()` đang làm — rejected: 297 dataset là con số không ai nhớ nổi, và một giá trị sai trong đó là một trigger bị từ chối sai (một knob hợp lệ mà bị báo "unknown").
- Query `/data-sets` lúc runtime — rejected: tốn request và cần session; còn lúc parse mail thì chưa có session.
- Snapshot một file YAML sinh tay — rejected: không có cách nào biết nó còn đúng sau khi platform đổi catalog.

**Rationale:** Đo trên 123 archive (41 scope × 3 field type): **0** dataset thuộc >1 subcategory, **0** subcategory thuộc >1 category, và **100%** `subcategoryid` có tiền tố `<categoryid>-`. Nghĩa là quan hệ cha–con **đọc được từ chuỗi mã**, không cần bảng tra riêng — và lọc tầng sâu tự động lọc tầng nông, nên **không cần kiểm tra giao rỗng giữa các tầng** (thứ mà 3 knob độc lập bắt buộc phải có).

Độ phủ đo được (đây là con số quyết định hành vi, không phải chi tiết):
- `categoryid`: 4/16 có ở **mọi** scope; thấp nhất `imbalance` 10/41.
- `subcategoryid`: **1/40** có ở mọi scope; median 25/41.
- `datasetid`: **0/297** có ở mọi scope; median 10/41; **19 dataset chỉ có ở đúng 1 scope**.

**Impact on reported results:** Với policy `raise` mà operator đã chốt, ép `DATASET` là một cam kết mạnh: một dataset có median 10/41 scope ⇒ run chỉ sống được ở ~1/4 số scope, và **sẽ raise** ở scope đầu tiên không có nó (scope được rút **per alpha**, nên lỗi tên đúng scope hỏng). Với `SUB_CATEGORY` thì nhẹ hơn (median 25/41). Với `THEME_FIELD` thì 4 category là an toàn (`analyst`, `model`, `news`, `other`).

Hệ quả về GROUP: chỉ **8 dataset** mang GROUP field (`pv30, pv1, pv13, pv20, pv29, model10, other455, pv17`). Ép `DATASET` ngoài tám này ⇒ **tắt hoàn toàn** nhánh group operator trong expression — đây là hành vi đúng (GROUP field là một field của catalog, chịu cùng bộ lọc), nhưng phải nói rõ trong docs để không đọc là bug.

**Sentiment:** 9 — quyết định này ảnh hưởng trực tiếp con số báo cáo (một dataset knob là một cam kết về phạm vi thị trường), và nó làm ra một quan hệ cha–con đơn giản đến mức không cần validate giao rỗng.

## 2026-11-26T16:35:22Z | methodology | score: 7

**Decision:** Gọi vấn đề "run chết im lặng khi knob hẹp" là **P.A** và tách thành **ba mức** thay vì một: P.A.a (pool scope rỗng), P.A.b (scope không chứa dataset/subcategory), P.A.c (pool quá nhỏ dưới `MIN_POOL_SIZE`).

**Alternatives considered:**
- Một mức "knob hẹp quá" — bị loại vì ba mức có **hậu quả khác nhau với operator**: P.A.a không có mail nào, P.A.b có mail mở đầu rồi im lặng, P.A.c có mail kết thúc nói "0 alpha". Một nhãn chung không nói được điều operator cần sửa.
- Gộp P.A.c vào P.A.b bằng cách cho pool quá nhỏ cũng ném lỗi — bị loại: pool quá nhỏ **không phải lỗi cấu hình** mà là hệ quả đo được của bộ lọc hợp lệ; ném lỗi ở đó biến một knob dùng được thành knob không dùng được.

**Rationale:** Ba mức được phân biệt bằng **đường đi lỗi đọc từ code**, không bằng suy đoán: `pipeline.py` chỉ bắt `SystemExit`; `main.py` không bắt `ValueError` quanh `future.result()`; `summary()` chỉ chạy trên đường `SystemExit`. Do đó `ValueError` ⇒ không mail nào, còn pool dưới `MIN_POOL_SIZE` ⇒ `profile=None` ⇒ `skipped_alpha` ⇒ exit 0.

**Impact on reported results:** Chưa ảnh hưởng con số nào — nhưng nó là điều kiện tiên quyết để con số nào của run có knob hẹp **đáng tin**: run `DATASET=model109` + `REGION=USA` không giới hạn `DELAY` có thể chết sau khi đã tốn 1 login, và không có bản ghi nào cho biết nó chết vì sao. Quyết định đã chốt: validate lúc parse mail (từ chối sớm, 0 login), bắt `ValueError` lúc chạy (thành mail lỗi trong thread), và báo số alpha bị skip trong summary mail.

**Sentiment:** 7 — ảnh hưởng tới độ tin cậy của mọi run có knob hẹp, và reviewer sẽ hỏi "run chết thì biết bằng cách nào".

## 2026-11-26T16:46:35Z | methodology | score: 8

**Decision:** Chốt ranh giới **mail thread** cho P.A: P.A.a (pool scope rỗng) được xử lý **hoàn toàn trong tiến trình server** (validate lúc `parse`, từ chối mail, 0 login); P.A.b (scope không chứa dataset) được xử lý trong **tiến trình run** và gửi mail lỗi qua `notify.mailer.send_notice()` — mail vẫn nằm đúng thread (`BRAIN_MAIL_THREAD` qua environment), nhưng **người gửi là run, không phải server**; P.A.c (pool quá nhỏ) **không có mail nào** trong thread — nó là một dòng số trong summary mail.

**Alternatives considered:**
- Gửi **mọi** lỗi P.A từ server — bị loại: server không có cache catalog trong tiến trình của nó, và lỗi P.A.b chỉ biết được **sau** khi run đã rút scope thật. Server không thể biết trước cái mà nó không đọc.
- Đưa cả P.A.b vào validate lúc `parse` bằng cách đọc cache — khả thi (đo 0.10 s) nhưng **không đủ**: cache là snapshot của một thời điểm, còn scope của run được rút per alpha và cache có thể đã cũ ⇒ vẫn phải có đường bắt lỗi ở runtime. Không thay thế được, chỉ *giảm* tần suất.
- Không validate lúc parse, chỉ bắt lỗi ở runtime — bị loại: mỗi lần từ chối muộn đều tốn **1 login** của ngân sách 15/ngày (đo: `open_session` ở bước 2 chạy trước bước 5 và bước 8).

**Rationale:** Nguyên tắc chọn tầng xử lý: **một lỗi phải được báo ở tầng sớm nhất mà tầng đó đủ thông tin để biết lỗi**. P.A.a: `config/scopes.yaml` đủ ⇒ tầng server. P.A.b: cần cache catalog + scope thật của run ⇒ tầng run. P.A.c: cần đếm số alpha bị skip ⇒ tầng `generate_alphas` + `RunSummary`.

**Impact on reported results:** Không đổi con số nào, nhưng nó là điều kiện để con số của **mọi run có knob hẹp** đáng tin: run `DATASET=model109` + `REGION=USA` không giới hạn `DELAY` có thể chết sau khi đã tốn 1 login (`model109` có 175 field ở `USA_1_TOP3000` nhưng **0** ở `USA_0_TOP3000`), và không có bản ghi nào cho biết nó chết vì sao. Đo trên cache 2026-11-26: `model109` có mặt ở 11/41 scope, `news22` pool VECTOR = 1 field (`< MIN_POOL_SIZE['VECTOR'] = 3`) ⇒ 40/40 alpha bị skip, exit 0, summary nói "0 alpha".

**Sentiment:** 8 — quyết định này chốt **ai gửi mail gì**, và nó là chốt "không mất login nào vì một cặp knob không khớp".

## 2026-11-26T17:22:10Z | methodology | score: 8

**Decision:** Chốt **"silent run" bị cấm hoàn toàn**: mọi nhánh mà run không sinh được alpha giờ phải để lại dấu vết — hoặc từ chối sớm kèm danh sách scope hợp lệ (P.A.a), hoặc gửi mail lỗi + summary một phần rồi re-raise (P.A.b), hoặc đếm skip và ghi vào summary mail (P.A.c). Nguyên tắc: **exit code 0 kèm "0 alpha" là trạng thái không chấp nhận được**; phải phân biệt được "hết việc" với "không làm được việc gì".

**Alternatives considered:**
- Chỉ ghi log ra stdout/stderr, không gửi mail — bị loại: operator đọc mail, không đọc log của tiến trình con.
- Báo lỗi nhưng **không** gửi summary kèm kết quả một phần — bị loại: khi chạy được 30/40 alpha rồi chết, không có summary thì mất luôn thông tin 30 alpha đó.
- `sys.exit(1)` thay vì re-raise — bị loại: re-raise giữ nguyên traceback cho log nội bộ, exit code vẫn khác 0 vì exception ném ra khỏi `main()`.

**Rationale:** Ba mức P.A nằm ở ba tầng khác nhau nên cách báo cũng phải khác nhau; dùng chung một cơ chế báo (chẳng hạn mail ở mọi tầng) sẽ tạo mail trùng hoặc báo sai người. Người gửi phải là tiến trình **đang giữ context** của lỗi: server biết scope không hợp lệ (chỉ có `scopes.yaml`), run biết scope không chứa dataset (chỉ run mới rút scope thật).

**Impact on reported results:** Không đổi con số alpha nào. Nó thay đổi **khả năng tin được** của các con số: trước đây một run chết âm thầm và một run skip 40/40 đều cho ra summary "0 alpha" giống hệt nhau; sau bản vá, hai trường hợp đó khác nhau ngay ở dòng đầu của mail và ở exit code. Người đọc `results/` có thể phân biệt "model không match market này" với "pipeline hỏng".

**Sentiment:** 8 — làm thay đổi tín hiệu lẫn nhiễu của toàn bộ lịch sử run, đáng được hỏi ở peer review.

## 2026-11-26T18:09:52Z | methodology | score: 9

**Decision:** Chốt **tiêu chí "không silent run"** thành phép đo được, kiểm chứng online trên 3 mail trigger thật (2026-11-27):

| Tầng | Trigger | Hành vi đo được | Login |
|---|---|---|---|
| a | `REGION=ASI DELAY=0` | mail từ chối lúc parse, reply trong thread ≤ 60 s | **0** |
| b | `REGION=USA DELAY=0 UNIVERSE=TOP3000 DATASET=model109` | notice + summary (kèm CSV) trong thread, run exit ≠ 0 | 1 |
| c | `REGION=USA DELAY=1 UNIVERSE=TOP3000 DATASET=news22` | summary ghi `Alphas bị skip: 5` + lý do theo scope, exit 0 | 0 |

**Alternatives considered:**
- Chỉ kiểm bằng unit test — bị loại: unit test không chạm IMAP/SMTP/Systemd, nên không chứng minh được mail thật có tới hộp thư và có nằm đúng thread.
- Dùng `model109` cho tầng c — bị loại: `model109` có **0 field** ở mọi `USA_0_*` ⇒ nó thuộc tầng b (ValueError), không phải tầng c. Tầng c cần dataset **có** field nhưng **dưới** `MIN_POOL_SIZE`: đo trên cache 2026-11-22, `news22` có đúng 1 VECTOR ở `USA_1_TOP3000` (MATRIX=0, GROUP=0) ⇒ pool < 3 ⇒ mọi alpha bị skip.
- Chạy tầng b trước tầng a để tiết kiệm persona — bị loại: tầng a không cần login, và chạy nó trước chứng minh được điều quan trọng nhất (0 login).

**Rationale:** Nguyên tắc chốt từ lần redteam: *một lỗi phải được báo ở tầng sớm nhất mà tầng đó đủ thông tin*. Online test biến nguyên tắc thành số đo: **số login đã tiêu** (đọc từ `.brain/login_log.txt`, không suy luận) và **số mail trong thread** (đọc từ IMAP, header `X-Brain-Trigger: server` + `In-Reply-To`).

**Impact on reported results:** Không đổi con số alpha nào, nhưng nó biến "silent run" từ lo ngại suông thành **hành vi quan sát được**: hai run "0 alpha" khác nhau giờ phân biệt được bằng mail (`Alphas bị skip: 5` vs `Run dừng vì cấu hình không hợp lệ`), và một run chết vì cặp knob không khớp không còn tốn login nào. Người đọc `results/` không còn phải phân biệt "model không match market" với "pipeline hỏng" bằng cách đoán.

**Sentiment:** 9 — đây là bản vá có tác động tới độ tin cậy của mọi run có knob hẹp, và lần này nó đã được kiểm chứng trên hệ thống thật chứ không chỉ trên test.

## 2026-11-26T23:52:40Z | methodology | score: 9

**Decision:** Mail reply (`In-Reply-To`) **là một trigger khi nó mang knob**. Trước 2026-11-27, mọi mail có `In-Reply-To` bị bỏ qua với lý do "mail của run cũng là reply".

**Alternatives considered:**
- Giữ nguyên (reply không bao giờ là trigger) — bị loại: đo trên mailbox thật 2026-11-27, operator sửa config sai rồi reply trong thread ⇒ **không có run, không có câu trả lời**. Kênh điều khiển duy nhất của hệ thống là email; nuốt reply là nuốt lệnh.
- Mọi reply đều là trigger — bị loại: mail của một run (persona link, tổng kết) nằm cùng hộp thư và cũng là reply ⇒ vòng lặp. Đã có header `X-Brain-Trigger: server` loại chúng riêng, nhưng một reply **không** mang header đó mà cũng không mang knob (operator bấm Reply rồi không gõ) thì không phải lệnh.
- Cửa sổ thời gian (refusal window) như một bản cũ ở nhánh khác (`pending_refusal`, commit `614eb6d`) — bị loại: cửa sổ là đồng hồ, và một operator sửa config từ từ vẫn hết cửa sổ. Điều kiện "mang knob" là điều kiện **nội dung**, không phụ thuộc thời gian.
- Đọc luôn dòng quote `>` — bị loại: mail client trích lại mail được trả lời, nên config sai (`ALPHA_COUNT=9999`) quay lại trong reply ⇒ run chạy đúng giá trị bị từ chối. Dòng quote bị loại ở **cả** `carries_knob` lẫn `TriggerKnobs.parse`.

**Rationale:** Nguyên tắc đã dùng cho P.A: *một lỗi phải được báo ở tầng sớm nhất mà tầng đó đủ thông tin* — và đối xứng của nó: *một lệnh phải được nhận ở tầng sớm nhất mà tầng đó đủ thông tin để phân biệt lệnh với không-lệnh*. "Có `In-Reply-To`" **không** đủ thông tin (reply của run và reply của operator giống nhau ở header đó); "mang knob" thì đủ. Cơ chế chống reply-loop **không suy giảm**: nó dựa trên header `X-Brain-Trigger`, kiểm trước `In-Reply-To`.

**Impact on reported results:** Không đổi con số alpha nào của các run đã có. Nhưng nó đổi **hành vi quan sát được** của một run bị từ chối: trước đây một run không chạy vì config sai bị "chết" trong im lặng sau khi operator đã sửa và gửi lại; nay lệnh sửa đó chạy thật, và **các mail của run nằm trong thread của reply** (một hội thoại cho một yêu cầu). Đây là loại im lặng mà `notify` sinh ra để chấm dứt.

**Sentiment:** 9 — ảnh hưởng trực tiếp độ tin cậy của kênh điều khiển duy nhất, và bằng chứng là đo trên mailbox thật chứ không phải suy luận từ code.

## 2026-11-27T01:44:31Z | methodology | score: 8

**Decision:** Xem `dataset_valueScore = 4.0` là **bị cắt** bởi `MAX_VALUE_SCORE = 4` (điều kiện cắt chặt `< 4`), nên một `DATASET` chỉ tồn tại trong taxonomy vẫn có thể không dùng được.

**Alternatives considered:**
- Sửa cắt thành `<=` — rejected (chưa hỏi operator; đổi hành vi của một hyperparameter ảnh hưởng mọi run).
- Báo "không có field" như hiện tại — accepted: đây là hành vi đúng, và đã kiểm chứng end-to-end (run C2 chết với `ValueError`, notice + summary về thread).

**Rationale:** Cắt `dataset_valueScore` là chất lọc chất lượng dataset, không liên quan tới 6 tầng taxonomy. Nhưng nó giao với tầng 6: `ai_equity_alpha` (EUR) có score 4.0 nên rơi ra khỏi pool dù taxonomy có nó. Vì vậy "6 tầng hợp lệ" phải được kiểm theo cả 6 tầng **và** điều kiện value score.

**Impact on reported results:** Mọi claim "tầng 6 dùng được ở scope X" phải kèm điều kiện `dataset_valueScore < MAX_VALUE_SCORE`. Với `MAX_VALUE_SCORE = 4` (giá trị đang chạy trong `main.py`), các dataset có score = 4 bị loại — đo trên cache EUR_1_TOP2500 VECTOR: `ai_equity_alpha` 582 field, tất cả score = 4.0.

**Sentiment:** 8 — ảnh hưởng trực tiếp tới việc chọn cấu hình 6 tầng hợp lệ; một reviewer hỏi "tại sao dataset trong taxonomy mà không chạy" sẽ đúng điểm này.
## 2026-11-27T13:38:53Z | methodology | score: 8

**Decision:** Cắt `dataset_valueScore` dùng `<=` (không phải `<`) ở `MAX_VALUE_SCORE = 4`, và lỗi cấu hình báo đúng tầng hỏng.

**Alternatives considered:**
- Giữ `< 4` — rejected: 107/296 dataset có score đúng 4.0 bị loại, nên `DATASET` có trong taxonomy vẫn không dùng được; pool nhỏ hơn 26.4 %.
- Nâng `MAX_VALUE_SCORE` lên 5 — rejected: cùng tập kết quả với `<= 4` nhưng đổi ngữ nghĩa của hyperparameter (thành "giữ score tối đa 5") mà không đổi tập field.

**Rationale:** Đo trên 123 archive: `< 4` giữ 362 490 dòng, `<= 4` giữ 458 120 dòng (+26.4 %; MATRIX +22.6 %, VECTOR +35.4 %, GROUP +52.6 %). Lỗi cũ báo sai tầng vì `THEME_FIELD` được kiểm tra trước `DATASET`, trong khi tầng hỏng thật sự là tầng sâu nhất. Sửa: kiểm tra từ tầng sâu lên tầng nông, và mỗi tầng không dùng chính nó làm filter (nếu không, check "scope có giữ dataset này không" sẽ tự trả lời "không" khi chính filter là thứ làm rỗng pool).

**Impact on reported results:** Mọi con số pool cũ (329 085 / 85 594 / 27 006 dòng) không còn đúng; số mới là 346 227 / 81 788 / 30 105. Mọi claim "tầng 6 dùng được ở scope X" giờ đúng hơn: `ai_equity_alpha` (score 4.0) dùng được ở EUR_1_TOP2500 (582 field VECTOR).

**Sentiment:** 8 — đổi một ký hiệu so sánh làm pool lớn hơn 26 %, nhưng đây là điều kiện mà operator đã chốt và tài liệu phải đo lại được.

## 2026-11-27T16:38:12Z | methodology | score: 8

**Decision:** Đề xuất chuyển từ "phân nhánh lúc ghi dòng" sang "phân loại lúc đọc": một ledger duy nhất cho mọi alpha, và route verdict là **cột** (`route_regular`, `route_pp`) chứ không phải tên file.

**Alternatives considered:**
- Giữ 6 nhánh (`theme_potential`, `regular_potential_D0/D1`, `theme_regular_potential_D0/D1`, `fail_alphas`) và chỉ thêm cột verdict — **rẻ hơn nhưng không giải quyết gốc**: nhánh vẫn được chọn bằng mode lúc ghi, nên alpha hợp lệ cho route B vẫn nằm trong `fail_alphas` của route A. Đo: 12/704 alpha mất theo cơ chế này.
- Tách ledger thành nhiều file theo route — **không làm**: nhân bản cùng một dòng vào nhiều file ⇒ hai nguồn sự thật phải đồng bộ.

**Rationale:** Route của một alpha là **thuộc tính của chính alpha** (Sharpe, turnover, hình dạng, theme, correlation), không phải thuộc tính của run. Gộp theo mode ở thời điểm ghi là đặt nhầm thứ tự phép toán: chạy `MODE=regular` không làm mất eligibility của PP của một alpha, nó chỉ quyết định run được vẽ ra sao. Kiến trúc ledger + view giữ đúng điều đó, và làm một run có thể sinh ra ứng viên của cả hai route.

**Impact on reported results:** Mọi con số "số ứng viên" trong diary đo bằng `|sharpe| >= 1.0` **đã đo sai mục tiêu**: 13/16 dòng ứng viên là alpha đang thua (sharpe âm), và 4 alpha có `abs(sharpe) >= limit` vẫn bị platform FAIL `LOW_SHARPE` ⇒ `abs()` đo "độ lớn", không đo "đạt". Nếu chuyển sang signed, số ứng viên sẽ **giảm**, và phải ghi lại con số cũ là đo bằng tiêu chí khác.

**Sentiment:** 8 — đề xuất đổi cấu trúc file nhưng không đổi hành vi khoa học; kèm một phát hiện làm thay đổi cách đọc mọi con số ứng viên trong archive cũ.

## 2026-11-27T16:38:13Z | methodology | score: 9

**Decision:** Route Power Pool **không thể quyết offline**. Kết luận: client chỉ có thể làm *screening* (Sharpe, turnover, hình dạng, theme match) — verdict cuối của route PP phải đến từ `GET /alphas/{id}/check` của platform.

**Alternatives considered:**
- Dùng `is.checks[]` của `GET /alphas/{id}` làm nguồn verdict PP — **không đủ**: block `correlations` vắng ở 704/704 alpha, và check `POWER_POOL_CORRELATION` chỉ xuất hiện ở 2/704 alpha (cả hai đều `PENDING`). Tức là 99.7 % alpha không có tín hiệu PP nào trong payload thường.
- Suy ra PP từ `MATCHES_THEMES` — **không đủ**: 704/704 alpha đều `WARNING` với theme `ASI/D1 Power Pool Dec`26`, kể cả alpha USA D0. Theme khớp không phải eligibility.
- Đọc `classifications` — **không dùng được**: 704/704 alpha có `classifications = []`; không alpha nào mang `POWER_POOL_ELIGIBLE`. Nhãn này do platform đóng sau, không phải tiêu chí có thể kiểm trước.

**Rationale:** Ba nguồn tín hiệu PP mà payload thường mang (classification, theme, check) đều **không phân biệt được** alpha đủ điều kiện với alpha không đủ: nhãn chưa được đóng, theme khớp với mọi alpha, và check PP chỉ xuất hiện khi platform đã bắt đầu đánh giá. Đo trên archive: 12 alpha thoả screening PP (Sharpe ≥ 1.0, TO trong [1 %, 70 %], ops ≤ 8, unique field ≤ 3, có theme), nhưng **chỉ 1** (`9qGZddM1`) có **không check nào FAIL**; 11 còn lại FAIL ít nhất 2 check. ⇒ screening offline cho 12, verdict thật cho 1.

**Impact on reported results:** Mọi tuyên bố "alpha này đủ điều kiện PP" trong tài liệu phải được đổi thành "**ứng viên sàng lọc**", kèm cột `pp_verdict` = `platform_confirmed` | `screening_only` | `not_eligible`. `Screening` và `eligible` là hai đẳng cấp khác nhau và không được trộn.

**Sentiment:** 9 — đây là điều kiện kiến trúc quyết định cách thiết kế file CSV, có bằng chứng đo trên archive và giải thích vì sao mọi nguồn tín hiệu PP "có sẵn" đều không dùng được.

## 2026-11-27T16:54:17Z | methodology | score: 7

**Decision:** Điều kiện operator của PPA được chốt là: **tổng số lần gọi operator ≤ 8**, trong đó `ts_backfill` và `group_backfill` **không tính**; operator lặp lại **vẫn tính từng lần**. Không có miễn trừ nào khác được coi là chắc chắn (arithmetic, logical, vector operator, và custom Group field đều **không** mặc định miễn).

**Alternatives considered:**
- "≤ 8 operator **distinct**" (đếm tên operator khác nhau) — **bác bỏ**: vô lý về mặt ý nghĩa, vì `ts_mean(ts_mean(x,5),22)` tốn 2 operator (2 lần gọi `ts_mean`) chứ không phải 1; tài liệu PP nói rõ "including repeated operators, ≤ 8". (Ví dụ 3 operator của tài liệu là `rank(ts_mean(ts_mean(x,5),22))` — có thêm vòng `rank`.)
- "Chỉ đếm function call, không đếm infix" — **không chắc chắn**: `BRAIN_Consultant_Alpha_Validity.md` §3.1 ghi "dùng operator count của platform nếu có", mà platform đếm cả infix (đo trên 704 alpha: `regular.operatorCount` == calls + infix cho 704/704). Vì vậy dùng calls + infix.
- "Tính cả `densify(...)` / `bucket(...)` / `rank(...)` là plumbing miễn" — **không mặc định**: tài liệu nói rõ không mặc định vector operator được miễn.

**Rationale:** Đo trên 704 alpha của archive: theo luật platform (calls + infix, trừ backfill) thì 523/704 thoả ≤ 8; nếu đếm distinct tên operator thì 672/704 (quá lỏng, loại được alpha có 10–14 operator thật); nếu chỉ đếm function call thì 567/704 (lỏng hơn luật platform 44 alpha, trong đó có alpha 10 operator mà luật platform coi là FAIL). Backfill xuất hiện ở 43/704 alpha; loại backfill làm **4 alpha đổi verdict** từ FAIL → PASS (platform ≥ 9 → PP ≤ 8): `O06YkxrJ`, `np6JxXMa`, `P0Pd9aRw`, `akRZgv09`.

**Impact on reported results:** `OPERATOR_LIMIT = 14` ở `main.py:733` là budget của project cho route Regular, **vượt** giới hạn PP 8. Nếu mode `theme` không có operator limit riêng thì alpha sinh ra có thể tới 14 operator ⇒ **không đủ điều kiện hình dạng PP**. Bộ đếm dùng cho route PP phải là `ExpressionBuilder.operator_count` **trừ** số lần gọi `ts_backfill`/`group_backfill` — khác với bộ đếm hiện tại, vốn tính cả backfill.

**Sentiment:** 7 — luật đếm được đối chiếu với cả tài liệu PP và đo trên archive; nhưng vẫn còn một điểm chưa chắc chắn (infix có được tính trong luật PP hay không) vì chưa có alpha nào mang nhãn `POWER_POOL_ELIGIBLE` để đối chiếu.

## 2026-11-27T17:00:47Z | methodology | score: 8

**Decision:** Mode `theme` (PPA) phải có **operator budget riêng = 8**, tách khỏi `OPERATOR_LIMIT = 14` của route Regular, và phải dùng **bộ đếm riêng** (`pp_operator_count` = platform count trừ `ts_backfill`/`group_backfill`). Ba lớp ràng buộc được chốt theo thứ tự: **(1) budget sinh** (builder không được vượt 8 PP operator), **(2) shape gate** (alpha đo xong phải thoả 8 operator + ≤ 3 field mới vào nhánh `theme_potential`), **(3) backfill vẫn được dùng nhưng miễn khỏi phép đếm**.

**Alternatives considered:**
- Dùng chung `OPERATOR_LIMIT = 14` cho cả `theme` — **bác bỏ**: 14 > 8 ⇒ alpha sinh ra có thể không đủ điều kiện hình dạng PP. Đo trên archive: 181/704 alpha vượt ngưỡng 8 theo luật platform; trong đó 44 alpha chỉ lệch vì phép đếm calls-only không tính infix.
- Dùng `OPERATOR_LIMIT = 8` chung cho **mọi** mode — **bác bỏ**: `theme-regular` và `regular` là route Regular, không có giới hạn operator của PP; siết chung làm thu hẹp không cần thiết và thay đổi hành vi của run đang chạy.
- Cấm hẳn `ts_backfill`/`group_backfill` ở mode `theme` — **không chọn**: backfill là 1 trong 2 operator được luật PP miễn, nên cấm nó là tự tạo hạn chế không có trong luật. Đo trên archive backfill chỉ xuất hiện ở 45 lần / 704 alpha (0.06 operator/alpha) ⇒ chi phí cơ hội gần như bằng 0.
- Gate PP chỉ ở lúc ghi CSV, không gate lúc sinh — **không đủ**: alpha vượt 8 operator vẫn tốn 1 simulation slot của platform (quota 5000/ngày) rồi mới bị loại. Gate lúc sinh rẻ hơn.

**Rationale:** Ba luật PP về operator đều đã đo trên 704 alpha của archive: platform count (calls + infix) khớp `regular.operatorCount` 704/704; backfill có mặt 43/704 alpha và loại nó làm 4 alpha đổi verdict (platform ≥ 9 → PP ≤ 8); calls-only lỏng hơn calls+infix ở 44 alpha (chỉ 138/704 alpha có infix, mỗi alpha trung bình 0.44 infix). Vì luật PP không nói rõ có tính infix hay không, chọn **calls + infix** (bám platform) vì đó là bộ đếm đã được kiểm chứng khớp server 704/704, còn bộ đếm calls-only là xấp xỉ riêng của project.

**Impact on reported results:** Mode `theme` sinh ra ít alpha hơn (ngân sách 8 thay vì 14 ⇒ expression đơn giản hơn) nhưng **mọi alpha của mode `theme` thoả hình dạng PP về operator**. Số liệu Sharpe của mode `theme` trong CSV trước đây lẫn alpha vượt 8 operator ⇒ sau thay đổi, dòng `theme_potential` là tập con thật sự của ứng viên PP, và phải bổ sung cột đếm operator riêng để người đọc tự kiểm. Ước lượng: 100% alpha mode `theme` cũ vẫn thoả (vì ≤ 8 ≤ 14) nhưng **khoảng 26 %** (181/704) sẽ không còn được sinh ra ở dạng phức tạp.

**Sentiment:** 8 — đây là quyết định kiến trúc (budget riêng + bộ đếm riêng + gate 2 tầng), có số đo archive và giải thích vì sao 3 phương án bị loại.

## 2026-11-27T17:04:34Z | methodology | score: 8

**Decision:** User chốt: luật đếm operator **không phải riêng của mode `theme`** — nó là luật **đếm operator của project**, áp cho cả `theme`, `regular`, `theme-regular`. `ts_backfill`/`group_backfill` **không được tính** ở mọi mode. Nhưng **ngân sách** (8 vs 14) vẫn là đặc thù của mode: `theme` = 8, hai mode kia = 14. Tách rõ hai khái niệm: *luật đếm* (chung) và *ngân sách* (theo mode).

**Alternatives considered:**
- Giữ `operator_count` (tính cả backfill) làm luật chung, chỉ dùng bộ đếm PP riêng cho mode `theme` — **bác bỏ** theo phản biện của user: một bộ đếm khác nhau giữa các mode là điều kiện phải giải thích trước reviewer; luật đếm là **đặc tính của cách đếm**, không phải của mode.
- Dùng luật chung cho **budget** luôn (= 8 cho mọi mode) — **bác bỏ**: route Regular không có giới hạn operator của PP; siết chung làm thay đổi hành vi run `regular`/`theme-regular` đang chạy, vượt phạm vi.
- Cấm hẳn backfill để khỏi phải có luật miễn — **bác bỏ**: backfill là 1 trong 2 operator **được luật PP miễn**; cấm là tự đặt hạn chế không có trong luật.

**Rationale:** Đo lại trên 704 alpha: `regular.operatorCount` khớp `ExpressionBuilder.operator_count` cho **704/704** (residual 0) ⇒ bộ đếm hiện tại là bộ đếm của platform, và chi tiết "trừ backfill" là một **luật phía trên** nó, không phải một bộ đếm khác. Backfill có mặt ở 43/704 alpha (45 lần gọi, 0.06/alpha) ⇒ ảnh hưởng nhỏ nhưng **có tính đúng hướng**: 4 alpha đổi verdict từ platform FAIL (≥9) sang PP PASS (≤8).

**Impact on reported results:** `OPERATOR_LIMIT = 14` (main.py) **không đổi**, `operator_count` **không đổi giá trị trả về** (đổi = số đếm được, không phải ngưỡng). Thay đổi là: (a) thêm một hàm đếm **mới** dùng cho gate hình dạng; (b) `profile["operator_count"]` phải giữ **hai** số (platform count và count theo luật project) để người đọc CSV tự kiểm; (c) mode `theme` có budget 8. Với mode `regular`/`theme-regular`, hành vi sinh alpha **không đổi** (vì backfill chiếm 0.06 operator/alpha và budget 14 không bị chạm).

**Sentiment:** 8 — user bắt được một lỗi thiết kế của tôi: tôi đã tạo hai bộ đếm song song thay vì một luật đếm duy nhất. Phân biệt luật-đếm / ngân sách là điều chỉnh đúng và có thể trình bày cho reviewer.

## 2026-11-27T17:13:12Z | methodology | score: 7

**Decision:** Cột CSV mới `operator_count_effective` được định nghĩa bằng **công thức duy nhất**: `operator_count_effective = operator_count − (số lần xuất hiện `ts_backfill` hoặc `group_backfill` trong text đã render)`. Cột `operator_count` (số platform chấm) **giữ nguyên**. Cả hai cột vào CSV.

**Alternatives considered:**
- Đếm backfill **một lần** cho mọi alpha (coi như "backfill là 1 operator miễn duy nhất") — **bác bỏ**: luật PP nói *mỗi lần dùng* backfill đều không tính, nên phải trừ **theo số lần xuất hiện**, không phải theo số loại operator. Archive có 2 alpha có 2 lần backfill (`XgNmzmjX` 13→11, `akRr9dN9` 8→6) — trừ 1 sẽ cho 12 và 7, sai.
- Đếm backfill trên **cây** (`profile["tree"]`) thay vì text render — **bác bỏ**: cây là dữ liệu nội bộ của builder, còn CSV là bản ghi của alpha đã đo; đọc lại từ CSV phải tự suy ra được từ `expression` mà CSV mang. Ngoài ra `group_sum(ts_zscore(group_backfill(...)))` có 1 lần backfill trên cây nhưng text render có 2 lần (một ở chỗ khai báo `intermediate_component_1`, một ở chỗ dùng lại) ⇒ đếm trên cây **sai với text**.

**Rationale:** Kiểm chứng trên 704 alpha: `regular.operatorCount` khớp `ExpressionBuilder.operator_count` cho 704/704 ⇒ hai số "platform − occ" và "project − occ" **luôn bằng nhau** (0/704 sai). Tổng 45 lần backfill trong archive; loại backfill làm **4 alpha đổi verdict** (platform ≥ 9 → effective ≤ 8): `O06YkxrJ`, `np6JxXMa`, `P0Pd9aRw`, `akRZgv09`.

**Impact on reported results:** CSV có thêm 2 cột (`operator_count`, `operator_count_effective`) — người đọc tự kiểm được ngân sách mà mode đang áp: `theme` ≤ 8, `regular`/`theme-regular` ≤ 14. Vì `operator_count_effective` là số **luật project** (không phải số platform), nó là số duy nhất dùng để gate; `operator_count` giữ để đối chiếu với `regular.operatorCount` của server.

**Sentiment:** 7 — công thức đơn, kiểm chứng bằng dữ liệu thật, và bắt được 2 cách đếm sai (trừ 1 thay vì trừ theo số lần; đếm trên cây thay vì text).

## 2026-11-27T18:52:00Z | methodology | score: 8

**Decision:** Ba luật được **triển khai** (không còn là đề xuất):

1. **Luật đếm** (chung cho MỌI mode): `effective_operator_count(expr) = operator_count(expr) − (số lần `ts_backfill`/`group_backfill` trong text đã render)`. `operator_count` giữ nguyên nghĩa và giá trị — nó là **số platform**.
2. **Ngân sách theo mode** (`const.OPERATOR_LIMIT_BY_MODE = {"theme": 8}`), áp trong `apply_mode` (`Functions/trigger/knobs.py`) **sau** mọi override đã đổ ⇒ mail không nâng được ngân sách. `regular` / `theme-regular` **không** đụng `OPERATOR_LIMIT` của run.
3. **Shape gate của mode `theme`** (dispatcher, giữa ngưỡng sharpe và nhánh ứng viên): `effective ≤ 8` **và** `unique_data_fields ≤ 3`. Vi phạm ⇒ `outcome=pp_shape_violation`, vào nhánh `fail_alphas`.

**Alternatives considered:**
- Ép `FIELD_COUNTS ≤ 3` trong code cho mode `theme` — **bác bỏ** (operator đã chốt không ép): `FIELD_COUNTS` ép **số lá**, còn luật PP ép **số field tính được** (một lá VECTOR đọc 1 field, nhưng một lá có thể là custom group field ⇒ count vào). Ép `FIELD_COUNTS` không loại được alpha đọc 4 field; ngược lại nó **loại oan** alpha đọc 2 field (1 lá + 1 custom group field) — số lá ≤ 3 nhưng số field = 2 vẫn hợp lệ. Vì vậy gate phải đo trên **profile**, lúc ghi dòng.
- Gate ở lúc **sinh** thay vì lúc ghi dòng — **không đủ**: điều kiện field phụ thuộc custom group field được rút ngẫu nhiên trong lúc dựng cây, nên chỉ biết được sau khi dựng xong. Điều kiện operator thì đã ép được lúc sinh (budget 8).
- Trả `pp_shape_violation` về **nhánh ứng viên** kèm cột verdict — **bác bỏ**: nhánh ứng viên là nơi operator **mở ra để submit**, mọi dòng trong đó phải là ứng viên thật. Alpha thiếu hình dạng PP không phải ứng viên của mode `theme`, nên nó vào `fail_alphas` với outcome riêng để phân biệt với alpha dưới ngưỡng.

**Rationale:** Luật PP về operator đã kiểm chứng trên 704 alpha (platform count khớp server 704/704; loại backfill làm 4 alpha đổi verdict). Luật PP về field: mục 3.1 nói rõ "Grouping fields được loại khỏi phép đếm field" và liệt kê 7 builtin, đồng thời nói "Không mặc định custom Group field được miễn" ⇒ custom group field **có** tính. Đo trên 26 scope có custom group field: 3 lá + 1 custom group field ⇒ **4 field** ⇒ gate loại đúng.

**Impact on reported results:** Mode `theme` sinh expression **đơn giản hơn** (budget 8 thay vì 14 ⇒ ít wrapper, ít join phức tạp). Dòng `theme_potential` nay là tập con thật sự của ứng viên PP. Đo khả thi (catalog cache thật, USA_0_TOP3000, limit 8): n = 1 → 150/150 build, n = 2 → 150/150, n = 3 → **149/150** (1 raise `ValueError`: "No level fits 3 fields in OPERATOR_LIMIT = 8"). Với `FIELD_COUNTS = (2,3)`, alpha rút trúng custom group field sẽ bị loại khỏi nhánh ứng viên — đây là hành vi **đúng theo luật**, không phải lỗi.

**Sentiment:** 8 — ba luật được đưa vào code với số đo kèm theo; quyết định quan trọng nhất là **gate đo trên profile, không ép `FIELD_COUNTS`**, vì ép số lá không tương đương luật đếm field.

## 2026-11-28T03:20:17Z | methodology | score: 8

**Decision:** `unique_data_fields` chỉ đếm **MATRIX và VECTOR** field. **Mọi grouping field đều bị loại** khỏi phép đếm — cả 7 builtin (`country`, `industry`, `subindustry`, `currency`, `market`, `sector`, `exchange`) lẫn GROUP field mà các `group_*` dùng, **kể cả custom**. Vi phạm chỉ xảy ra khi số unique MATRIX+VECTOR > `PP_MAX_DATA_FIELDS` (3).

Đây là **sửa đảo chiều** quyết định trước (2026-11-27T18:52:00Z), vốn quy mượn câu "Không mặc định custom Group field được miễn" của mục 3.1 để tính custom group field vào.

**Alternatives considered:**
- **Giữ gate, chỉ sửa cách đếm** — **chọn**. Gate field không bao giờ bắt được gì trong mode `theme` (xem "Impact"), nhưng nó vẫn là một kiểm tra có nghĩa nếu `FIELD_COUNTS` tăng lên; bỏ nó là thay đổi contract, không cần thiết cho yêu cầu này.
- **Bỏ hẳn gate field, chỉ giữ gate operator** — **bác bỏ**: thay đổi lớn hơn yêu cầu, và gate field là điều kiện luật PP thật (mục 3.1).
- **Ép `FIELD_COUNTS ≤ 3` cho mode `theme`** — vẫn bác bỏ như lần trước: `FIELD_COUNTS` ép **số lá**, luật PP ép **số field đọc được**; hai thứ khác nhau.

**Rationale:** Một grouping field nói **cổ phiếu được gom theo đâu**, không phải alpha đo cái gì — nó không phải input của alpha. Kiểm chứng bằng catalog cache thật: 82 file `matrix.npz`/`vector.npz` **không** chứa field nào trong 7 builtin; chúng chỉ tồn tại ở `group.npz` với type `GROUP` (`USA_1_TOP500/group.npz`: 1621 field, tất cả type `GROUP`). Nên builtin grouping field **không bao giờ** là lá của expression — lá chỉ có MATRIX và VECTOR (`_draw_leaf`). Vì vậy số unique MATRIX+VECTOR **luôn ≤ số lá**, và loại grouping field là **nới** gate, không siết.

**Impact on reported results:** Gate field **chưa từng bắt được alpha nào** trong mode `theme`, và đó là hệ quả tất yếu: n lá cần tối thiểu `JOIN_COST*(n-1) + n = 3n - 2` operator, mà `3n - 2 ≤ 8` ⇒ **n ≤ 3** ⇒ unique field ≤ 3. (Ngưỡng 3 chỉ bắt được gì khi `FIELD_COUNTS ≥ 4`, mà khi đó `build` đã raise `ValueError` vì `3*4-2 = 10 > 8`.) Hệ quả thực tế của việc sửa này: các alpha có 3 lá + 1 custom group field **không còn** bị loại khỏi nhánh ứng viên của mode `theme` — tức là `pp_shape_violation` vì lý do field **biến mất** khỏi mọi run sau này.

**Phạm vi giữa các mode:** `unique_data_fields` là thuộc tính của **expression**, nên nó được tính cho **mọi** mode và nằm trong profile của mọi alpha. Nhưng chỉ mode `theme` **dùng** nó: `dispatcher._pp_shape_violation` có `if self.mode != "theme": return None`, nên `regular` và `theme-regular` **không** có điều kiện hình dạng. Con số cũng **không** đi vào CSV (`METRICS_CSV_COLUMNS` chỉ có `operator_count` và `operator_count_effective`), nên nó không đọc được trong file của run nào — kể cả run `theme`. Đo thật trên catalog cache (USA_1_TOP500, 40 draw n=3 mỗi mode): `regular` (limit 14) → histogram {2: 11, 3: 29}, `theme-regular` (limit 14) → {2: 11, 3: 29}, `theme` (limit 8) → {2: 6, 3: 34}; **không mode nào vượt 3**, và cả ba mode đều không dùng gate.

**Sentiment:** 8 — đảo chiều một quyết định đã có số đo, kèm phép kiểm bằng catalog thật (82 file) chứng minh builtin grouping field không bao giờ là lá; và phát hiện quan trọng rằng gate field vốn đã là hệ quả tất yếu của budget 8.

## 2026-11-28T04:02:22Z | methodology | score: 9

**Decision:** (chưa chốt — red-team) Trong 5 điều kiện người dùng đề xuất cho mode `regular` / `theme-regular`, **4 điều kiện là bản sao của check mà platform đã trả sẵn** trong `is.checks[]` (`LOW_SHARPE`, `LOW_FITNESS`, `LOW_TURNOVER`, `HIGH_TURNOVER`), mỗi cái mang `limit` và `result` riêng. Điều kiện thứ 5 (`prod_correlation < 0.7`) là cái duy nhất **không** có trong payload của `GET /alphas/{id}`.

**Alternatives considered:**
- **Viết lại 4 điều kiện bằng metric thô + ngưỡng cứng của người dùng** (`abs(fitness) > 1.0`, `0.01 < turnover < 0.7`) — **bác bỏ**: đo trên 704 alpha, cách này **lệch với phán quyết của platform** ở 2 trục độc lập: (i) dấu của fitness (platform so có dấu; `abs()` biến 296 alpha đang thua thành "đạt"), (ii) ngưỡng fitness theo delay (platform dùng 1.5 ở delay 0, 1.0 ở delay 1 — ngưỡng cứng 1.0 **nới** ở delay 0). Biên turnover cũng lệch: platform inclusive, đề xuất exclusive.
- **Dùng `is.checks[]` làm nguồn ngưỡng** (`LOW_FITNESS.limit`, `LOW_TURNOVER.limit`, `HIGH_TURNOVER.limit`) — **chọn**: ngưỡng đến từ chính platform, tự điều chỉnh theo delay và region (archive: `HIGH_TURNOVER.limit = 0.4` ở IND, `0.7` ở region khác; `LOW_FITNESS.limit = 1.0` d1 / `1.5` d0).
- **Giữ `abs()`** như luật của dự án — **cần user chốt**: luật `abs(sharpe)` có tiền lệ (`const.sharpe_threshold` so `abs(sharpe)`), nhưng áp `abs()` lên fitness là **đảo chiều** ý nghĩa "alpha này đang thua". Đo: 692 alpha có cả hai metric, **0** alpha có `fitness` và `sharpe` trái dấu nhau ⇒ `abs(fitness)` và `abs(sharpe)` luôn cùng dấu, tức `abs(fitness) > 1.0` **tương đương** "alpha có |sharpe| đủ lớn VÀ fitness cùng dấu".

**Rationale:** `is.checks[]` là phán quyết của chính platform về alpha đó, tính trên đúng universe/delay/settings mà alpha được đo. Viết lại bằng metric thô + ngưỡng cứng là **đo lại thứ đã có sẵn**, và làm sai ở các case có dấu và ở ngưỡng theo delay. Quy tắc đã được dùng xuyên suốt dự án: `const.MODE_SHARPE_THRESHOLDS` đọc thẳng từ `limit` trong `is.checks[]` (xem `Docs/platform/api/ace-simulation.md` §10) — cùng nguyên tắc, mở rộng sang fitness và turnover.

**Impact on reported results:** Funnel trên 704 alpha (đo 2026-11-28, `results/*/alphas/*.json` + `results/*/total_*.csv`):

| mode | A có metrics | B qua ngưỡng sharpe | C + `abs(fitness)>1.0` | D + band turnover | E + ngưỡng platform | F + band platform | G + sạch weight/sub-univ/ladder |
|---|---:|---:|---:|---:|---:|---:|---:|
| `regular` | 38 | 2 | 1 | 1 | 1 | 1 | **0** |
| `theme-regular` | 227 | **0** | 0 | 0 | 0 | 0 | **0** |
| `theme` | 439 | 14 | 9 | 6 | 7 | 4 | **1** |

Ba phát hiện có tác động đến con số báo cáo:
1. **`theme-regular` không có alpha nào qua ngưỡng sharpe** (0/227) — vì mode này dùng ngưỡng **Regular** (2.69 d0 / 1.58 d1) chứ không phải 1.0. Thêm 4 điều kiện không làm thay đổi con số này.
2. **`abs(fitness)` nới 2× so với ngưỡng platform**: C (theo đề xuất) = 9 ở `theme` so với E (theo platform) = 7. Lý do: `abs()` + ngưỡng cứng 1.0 ở delay 0 (platform dùng 1.5).
3. **Không alpha nào sạch hoàn toàn**: chỉ **1/704** alpha (`9qGZddM1`, USA delay 1) không FAIL bất kỳ check cứng nào (`CONCENTRATED_WEIGHT`, `LOW_SUB_UNIVERSE_SHARPE`, `IS_LADDER_SHARPE`, `LOW_2Y_SHARPE`). Ở `regular`, số này là **0**.

**Rủi ro đo đạc (cần user chốt trước khi code):**
- **Điều kiện 1 không kiểm được trong pipeline hiện tại.** `PROD_CORRELATION` PENDING ở **704/704** alpha ⇒ `prod_correlation` không có trong `GET /alphas/{id}`. Muốn có nó phải gọi thêm `GET /alphas/{id}/correlations/prod` (reference `Docs/ACE_API__Gold_/ace_lib.py:530`), tức **+1 request/alpha** và một payload khác (bin theo correlation, lấy `max` của bin `alphas > 0`). Ước lượng: 704 alpha × 1 request ≈ 704 request, cộng vào 704 `POST /simulations` + 704 `GET /alphas` hiện có.
- **Nghĩa của điều kiện 1 phải chốt.** Đọc theo nghĩa đen (`operator > 8` **OR** `prod_corr < 0.7`) thì alpha có `operatorCount ≤ 8` — tức **đúng** hình dạng Power Pool — lại **không** thoát điều kiện 1 (trừ khi prod_corr < 0.7). Đọc theo nghĩa "điều kiện route" (`operator > 8` ⇒ không phải PP ⇒ phải qua prod_corr; `operator ≤ 8` ⇒ có thể là PP) thì điều kiện là **AND** với prod_corr cho alpha có shape PP. Hai cách đọc cho kết quả khác nhau, và cách thứ hai cũng cần prod_corr thật.
- **Điều kiện 1 có thể vô nghĩa với mode `regular`/`theme-regular`:** trong `BRAIN_Consultant_Alpha_Validity.md` §1, route Regular có "Operator count: Không có giới hạn PP" ⇒ `operator > 8` không phải tiêu chí loại của route Regular. Nó chỉ có nghĩa như **cầu nối**: "alpha này không phải PP → phải đạt prod_corr".
- **Ngưỡng 8 của `operator > 8` là ngưỡng Power Pool**, không phải ngưỡng Regular. Với mode `regular`, ngân sách operator thực tế của dự án là **14** (`main.py:739`), nên `operator > 8` loại alpha ở mức 9–14 — tức một ngưỡng **không có ý nghĩa** với route Regular.
- **Biên `operator > 8` nên dùng ngưỡng nào?** Archive: dùng `operatorCount` của platform (khớp `ExpressionBuilder.operator_count(code)` **704/704** — đã verify) cho 185/704 alpha `> 8`. Nếu dùng `operator_count_effective` (bỏ `ts_backfill`/`group_backfill`) thì **4 alpha** đổi verdict (platform 9 → effective 8). Với mode `theme`, budget 8 đã ép lúc sinh nên `pp_shape_violation` loại trước; với `regular`/`theme-regular` (budget 14) thì con số này có thật sự phân biệt.

**Sentiment:** 9 — 4/5 điều kiện là bản sao của payload có sẵn; `abs(fitness)` đảo chiều ý nghĩa; `prod_correlation` không lấy được từ endpoint hiện tại; và con số 1/704 cho thấy route Regular thực tế còn chặn nhiều hơn 4 điều kiện này.

## 2026-11-28T06:30:28Z | methodology | score: 8

**Decision:** Gate ứng viên của mode `regular` và `theme-regular` là **3 điều kiện do dự án tự kiểm**, không gọi `GET /alphas/{id}/check` của platform:
1. `abs(sharpe) >= limit` (limit đọc từ `is.checks[LOW_SHARPE].limit`)
2. `abs(fitness) > limit` (limit đọc từ `is.checks[LOW_FITNESS].limit`)
3. `0.01 < turnover < limit` (limit đọc từ `is.checks[HIGH_TURNOVER].limit`)

Cả ba đều đạt → `potential`; sai một → `fail_alphas` với outcome riêng.

**Alternatives considered:**
- Gọi `/alphas/{id}/check` để lấy `SELF_CORRELATION`/`PROD_CORRELATION` — rejected: endpoint đắt (thang retry riêng, body rỗng lúc check chưa tính xong), `PENDING` ở 704/704 alpha trong archive ⇒ có thể ra 0 ứng viên vĩnh viễn, và ngoại lệ correlation (§2.1 consultant) cần dữ liệu mà `/check` không trả. Operator vẫn phải mở web để tinh chỉnh, nên verdict cuối nằm ở UI chứ không ở pipeline.
- Dùng `result` của check thay vì tự so số — rejected (cho mode `regular`: 1 → 0 ứng viên): `LOW_FITNESS` của platform so **có dấu**, nên alpha âm luôn FAIL; quy ước `abs()` của dự án là "độ lớn của tín hiệu", không phải "hướng đặt cược".
- Hardcode ngưỡng 1.0 (fitness) và 0.7 (turnover) — rejected: `HIGH_TURNOVER.limit` là **0.4 ở IND** (4/704 alpha), `LOW_FITNESS.limit` là 1.5 ở delay 0. Hardcode sai ở chính các region mà mode `regular` chạy (mode này chạy **mọi** region).

**Rationale:** `is.checks[]` đã nằm sẵn trong payload `GET /alphas/{id}` mà `fetch_alpha` đã tải và `result_store` đã lưu xuống `results/*/alphas/{id}.json` ⇒ 3 điều kiện tốn **0 request thêm**. Ngưỡng đọc từ `limit` của payload là phán quyết của chính platform, đo trên đúng (region, delay, universe) của alpha đó. Phép so (`>=` cho sharpe, `>` cho fitness, strict cho turnover) là quy ước của dự án và được ghi rõ trong code.

**Impact on reported results:** Funnel đo 2026-11-28 trên 704 alpha archive:

| mode | A qua sharpe | + fitness | + turnover | (platform `result` thay vì tự so) |
|---|---:|---:|---:|---:|
| `regular` | 2 | 1 | **1** | 0 |
| `theme-regular` | 0 | 0 | **0** | 0 |
| `theme` | 14 | 14 | 14 (không đổi) | 1 |

Ba hệ quả phải nói ra trong báo cáo: (1) ứng viên duy nhất của mode `regular` là `akRr791v` — CHN delay 1, **sharpe −2.39, fitness −2.46**, và platform đánh FAIL cả `LOW_SHARPE`/`LOW_FITNESS`; (2) mode `theme-regular` cho **0 ứng viên** trên toàn bộ archive (227 alpha, `|sharpe|` tối đa 1.41 so với ngưỡng 2.69 ở delay 0) ⇒ mode này về cơ bản không sinh ra ứng viên với ngưỡng Regular; (3) cột `outcome=potential` **không còn mang nghĩa "Regular-valid"** — nó nghĩa là "đạt 3 bộ lọc của dự án", còn `CONCENTRATED_WEIGHT`/`LOW_SUB_UNIVERSE_SHARPE`/`IS_LADDER_SHARPE`/`LOW_2Y_SHARPE` vẫn có thể FAIL.

**Sentiment:** 8 — bỏ `/check` là quyết định có cơ sở (0 request, tránh PENDING vô hạn, verdict cuối ở UI), nhưng nó làm thay đổi **định nghĩa** của file ứng viên và đưa 1 alpha âm vào danh sách mà operator sẽ phải mở ra rồi đóng lại.


## 2026-11-28T07:04:39Z | methodology | score: 7

**Decision:** Tách outcome `fitness_unmeasured` khỏi `simulation_error`, và ghi 3 check miễn phí của platform (`CONCENTRATED_WEIGHT`, `LOW_SUB_UNIVERSE_SHARPE`, `IS_LADDER_SHARPE`/`LOW_2Y_SHARPE`) vào cột `reason` của dòng ứng viên — **không** đưa chúng vào gate.

**Alternatives considered:**
- Dùng lại `measurement_error` cho alpha có `fitness=None` — rejected: `measurement_error` là lỗi **hệ thống** của lần đo (HTTP không trả / body không phải JSON / poll timeout), còn `fitness=None` là **platform đã trả kết quả** và nói thẳng là không đo được (`LOW_FITNESS=ERROR`). Gộp chung làm người đọc tưởng cần đo lại.
- Đưa 3 check miễn phí vào gate — rejected (đo được): chỉ 1/704 alpha sạch mọi check cứng ⇒ `regular` từ 1 → 0 ứng viên. Gate cứng 3 điều kiện là **screening của dự án**; các check còn lại là phán quyết của platform mà operator đọc trên web.
- Không ghi gì vào `reason` — rejected: ứng viên duy nhất (`akRr791v`) FAIL 8 check của platform; đọc `reason` mới biết ngay cần xem gì khi mở web tinh chỉnh.

**Rationale:** Đo trên 704 alpha archive (2026-11-28): 12 alpha có `fitness=None` và **toàn bộ metric bằng 0** (`pnl=0, bookSize=0, longCount=0, shortCount=0`) ⇒ platform không tạo ra position nào; cả 12 đều `LOW_SHARPE=FAIL, LOW_FITNESS=ERROR, LOW_TURNOVER=FAIL` ⇒ không alpha nào có sharpe ≥ ngưỡng mode, nên nhánh `fitness_unmeasured` là nhánh **an toàn** (không đổi kết quả đo được hôm nay) nhưng tránh `TypeError` khi `abs(None)`. Ba check miễn phí đã nằm sẵn trong `is.checks[]` ⇒ 0 request thêm.

**Impact on reported results:** Funnel `regular` trên archive: 33 `sharpe_below_threshold` + 3 `fitness_unmeasured` + 1 `fitness_below_threshold` + **1 `potential`** (`akRr791v`). `theme-regular`: 225 `sharpe_below_threshold` + 2 `fitness_unmeasured` + 0 ứng viên. Mode `theme` không đổi (14 ứng viên). Cột `reason` của ứng viên nay mang 3 kết quả check platform ⇒ người đọc không phải mở JSON payload.

**Sentiment:** 7 — ảnh hưởng trực tiếp tới danh sách ứng viên mà operator sẽ mở; nhưng mọi quyết định đều có số đo kèm theo.

## 2026-11-28T07:09:58Z | methodology | score: 7

**Decision:** Ghi nhận `abs(fitness)` vs `fitness > limit` (có dấu) là **hai phép so khác nhau**, không phải cùng một thứ qua `abs()` — và chúng khác nhau đúng **1 alpha** trên toàn archive (`akRr791v`, CHN d1, sharpe −2.39 / fitness −2.46). Chưa chốt; user còn treo.

**Alternatives considered:**
- Không coi `abs()` là "chỉ là quy ước tương đương" — rejected: đo được. `fitness = sharpe × sqrt(|returns| / max(turnover, 0.125))` ⇒ fitness **mang đúng dấu của sharpe**: 442/442 alpha mẫu (|fitness| ≥ 0.05) giữ đúng dấu, sai số trung vị 1.0%, p95 6.0%. 61 alpha "khác dấu" trong 692 chỉ là sharpe/fitness ≈ 0 (`fitness = -0.0`). Vậy nên `abs(fitness) > L` **không** tương đương `fitness > L`: với alpha âm, platform FAIL cả hai, còn `abs()` thì PASS.
- Suy ra từ `fitness = sharpe × sqrt(...)` rằng điều kiện fitness là **thừa** so với sharpe — rejected: hằng số nhân `sqrt(|returns|/max(to,0.125))` thay đổi theo alpha, không phải hằng; `akRrK2R5` (sharpe 1.58 = đúng ngưỡng GLB d1) có fitness 0.41 < 1.0 ⇒ điều kiện fitness **bắt được** alpha mà điều kiện sharpe không bắt.

**Rationale:** Nếu giữ `abs(fitness)`, danh sách ứng viên của mode `regular` chứa alpha mà platform chắc chắn từ chối (`LOW_SHARPE=FAIL`, `LOW_FITNESS=FAIL`, `LOW_RETURNS=FAIL`, `CONCENTRATED_WEIGHT=FAIL`, `LOW_SUB_UNIVERSE_SHARPE=FAIL`, `LOW_2Y_SHARPE=FAIL`, `LOW_ROBUST_UNIVERSE_SHARPE.WITH_RATIO=FAIL`, `LOW_ROBUST_UNIVERSE_RETURNS=FAIL` — 8 FAIL). Nếu đổi sang có dấu, mode `regular` có **0 ứng viên** trên 704 alpha archive — kết quả đúng, nhưng không còn gì để kiểm chứng gate.

**Impact on reported results:** Bảng funnel trên archive (2026-11-28, 704 alpha):

| phép so | `regular` potential | `theme-regular` potential | `theme` potential |
|---|---:|---:|---:|
| `abs(sharpe) >= L` **và** `abs(fitness) > L` | **1** (`akRr791v`) | 0 | 14 (không đổi) |
| `abs(sharpe) >= L` **và** `fitness > L` (có dấu) | **0** | 0 | 14 (không đổi) |

Mode `theme` không đụng gate mới ⇒ 13/14 ứng viên `theme` có sharpe âm vẫn giữ nguyên. Đây là điểm duy nhất gate mới lệch với platform.

**Sentiment:** 7 — ảnh hưởng trực tiếp tới ý nghĩa của file ứng viên mà operator sẽ mở; dữ liệu đo được và không mơ hồ.

## 2026-11-28T07:12:00Z | methodology | score: 8

**Decision:** Giữ `abs(fitness) > limit` (so theo **độ lớn**) cho mode `regular` / `theme-regular` — quyết định của user, chốt 2026-11-28.

**Alternatives considered:**
- `fitness > limit` (có dấu, giống platform) — rejected bởi user: làm mode `regular` mất **hết** ứng viên trên toàn archive (0/265), tức không còn dòng nào để kiểm chứng gate có hoạt động. `abs(sharpe)` đã chốt giữ `abs` ⇒ giữ `abs` cho cả hai là **nhất quán**, không phải vô tình.
- Bỏ điều kiện fitness khỏi gate — rejected: `akRrK2R5` (sharpe 1.58 = **đúng** ngưỡng GLB d1) có fitness 0.41 < 1.0 ⇒ điều kiện fitness bắt được alpha mà điều kiện sharpe không bắt. Hằng số nhân `sqrt(|returns|/max(to,0.125))` thay đổi theo alpha, không phải hằng số.

**Rationale:** Quy ước của dự án là "độ lớn của tín hiệu", không phải "hướng đặt cược": một alpha `sharpe = -2.5` mạnh ngang `+2.5`, và dấu được giữ nguyên trong cột `sharpe` để người đọc tự nhìn. Hệ quả **đã biết và được chấp nhận**: file ứng viên của mode `regular` có thể chứa alpha mà platform đánh FAIL (`akRr791v` — 8 check FAIL). Vì vậy cột `reason` của dòng ứng viên bắt buộc phải ghi kèm kết quả 3 check miễn phí của platform (`CONCENTRATED_WEIGHT`, `LOW_SUB_UNIVERSE_SHARPE`, `IS_LADDER_SHARPE`/`LOW_2Y_SHARPE`) để người đọc thấy ngay từ file mà không phải mở web.

**Impact on reported results:** Funnel trên archive (2026-11-28, 704 alpha): `regular` = 33 `sharpe_below_threshold` + 3 `fitness_unmeasured` + 1 `fitness_below_threshold` + **1 `potential`** (`akRr791v`); `theme-regular` = 225 `sharpe_below_threshold` + 2 `fitness_unmeasured` + **0 potential**; `theme` = 14 potential (không đổi). Khi viết báo cáo, phải nói rõ cột `outcome=potential` nghĩa là "đạt 3 bộ lọc **của dự án**", không phải "Regular-valid" của platform.

**Sentiment:** 8 — đây là quyết định ảnh hưởng trực tiếp tới định nghĩa của file ứng viên; đã được đo và được user chốt có ý thức, không phải mặc định.

## 2026-11-28T07:54:26Z | methodology | score: 8

**Decision:** Chốt **thứ tự nhánh** của gate và **ranh giới biên** của từng phép; ghi lại như một tài liệu methodology riêng (`Docs/research/methodology/candidate-gate.md`).

**Alternatives considered:**
- Để Guard 0 (`fitness is None`) sau phép sharpe — rejected: alpha không đo được có sharpe 0.0 nên bị gọi nhầm là "alpha tệ", trong khi sự thật là chưa ai đo nó.
- So biên của turnover **inclusive** (`low <= turnover <= high`) — rejected: đo trên 704 alpha, phán quyết `LOW_TURNOVER`/`HIGH_TURNOVER` của platform nhất quán với phép **strict** (`low < turnover < high`) ở 704/704 alpha, 0 ngoại lệ.
- So biên của sharpe **exclusive** (`abs(sharpe) > limit`) — rejected: đo 1394 check sharpe trên archive, phán quyết platform nhất quán với `>=` (sai số 12 case đều là alpha có sharpe ÂM, tức platform so CÓ DẮU chứ không phải lỗi biên).

**Rationale:** Ba phép của route Regular lấy từ BRAIN Consultant mục 1. Ngưỡng đọc từ `is.checks[].limit` của payload (region + delay quyết định ngưỡng; riêng cap turnover IND là 0.4). Vì dự án so **độ lớn** còn platform so **có dấu**, 12/1394 check sharpe và 7/691 check fitness trên archive lệch dấu — hệ quả này **đã biết và được chấp nhận**, và nó là lý do cột `reason` của dòng ứng viên phải mang cảnh báo `LOW_FITNESS=FAIL` thay vì im lặng.

**Impact on reported results:** Funnel trên archive (2026-11-28, 704 alpha): `regular` = 33 `sharpe_below_threshold` + 3 `fitness_unmeasured` + 1 `fitness_below_threshold` + **1 `potential`** (`akRr791v`); `theme-regular` = 225 `sharpe_below_threshold` + 2 `fitness_unmeasured` + **0 potential**; `theme` = 14 potential (không đổi). Kiểm chứng online replay 14/14 pass (`scripts/online_gate_check.py`). `outcome=potential` nghĩa là "đạt 3 phép của dự án", **không** phải "Regular-valid" của platform.

**Sentiment:** 8 — tài liệu này là nguồn duy nhất cho gate; reviewer sẽ hỏi về thứ tự nhánh và về việc dự án lệch platform, và cả hai câu trả lời đều đã có sẵn ở đây.

## 2026-11-28T09:24:02Z | methodology | score: 8

**Decision:** Ghi nhan vao methodology rang buoc "do khong sua": mot phong dieu tra online phai tach **phat hien** (co bang chung do) khoi **quyet dinh sua** (can nguoi dung chon). Vong audit nay chi ghi lai, khong dong vao code.

**Alternatives considered:**
- Sua luon cac bug phat hien (de xong truoc khi user ve) — rejected: user noi ro "khong sua cho toi ve sua"; va Rule 18 §3 cam ghi hanh vi he thong tu du lieu cua run truoc, ngoai ra khi user cho phep.
- Ghi bao cao bug vao mot file trong `Docs/` — rejected: `Docs/` theo rule 20 chi chua noi dung da chot, co do dac, lai lap. Bug chua duoc sua la **concept** (de xu), va con ca `Docs/research/concept/`. Chua tao file: user chua yeu cau va tao artifact la thuoc Rule 19 §3.

**Rationale:** Phat hien online co bang chung (HTTP status, so alpha quet, xac suat) thi duoc bao cao ngay trong chat, khong can file. Phan "nen sua" can thu tu va phan do co the bien thanh methodology sau khi user chot.

**Impact on reported results:** Khong doi. Nhung phat hien nao chua duoc sua van la hien trang, va phai duoc ghi ro trong bao cao de reviewer khong doc nham rang buoc da duoc chap nhan.

**Sentiment:** 8 — anh huong cach bao cao: mot bug online duoc do la bang chung, nhung quyet dinh sua la cua user, va bao cao phai tach hai thu do.

## 2026-11-28T09:27:50Z | methodology | score: 8

**Decision:** Ghi nhan hanh nghiem do bao cao: phat hien duoc **do duoc** va phat hien **chi co the xay ra** phai tach hai trong bao cao bug; va tran do phu cua mot phep kiem chung online co **truc** (noi ro), khong duoc bao cao nhu day la "toan bo tai khoan".

**Alternatives considered:**
- Bao cao Bug 5 (chenh bien `>` vs `>=` tren `LOW_FITNESS`/turnover) nhu bug dang xay ra — rejected: tren 1100 alpha quet, 0 case co `|fitness|` bang dung `limit` va 0 case turnover bang dung `limit`; chenh bien chi la **latent**, dung de gan choi ngay o ranh gioi.
- Bao cao "quet 1100 alpha cua tai khoan" nhu day la toan bo — rejected: platform chan `offset > 1000` bang HTTP 400; con so 1100 la do con dem sai do phu (nhieu alpha trung `dateCreated`). Tran do phu thuc te phai ghi la "1,000 alpha gan nhat theo `-dateCreated`".

**Rationale:** Rule 19 §1 — khong duoc trinh bay mot gioi han cua phep do nhu bang chung toan dien. Voi nghien cuu, phan biet "da thay" voi "co the xay ra" la phan biet giua mot bug duoc bao cao va mot hypothesis; reviewer se hoi "vi sao ban khong dua bang chung vao?" va cau tra loi phai ton tai.

**Impact on reported results:** Khong doi hanh vi he thong. Nhung phan "bug" duoc ha muc uu tien (Bug 5) hoac chuyen sang muc "latent risk" (Bug 5) de khi user chon thu tu sua, muc do uu tien phai phan anh bang chung chu khong phai so luong bug.

**Sentiment:** 8 — quyet dinh nay quyet dinh cach trinh bay bao cao cho reviewer: bao cao co bang chung va co phan biet, tach biet thuc hanh science khoi convention reporting.

## 2026-11-28T14:25:30Z | methodology | score: 8

**Decision:** Chốt thứ tự sửa 6 bug theo nguyên tắc **rẻ trước, đắt sau, và fix đổi-hành-vị-khoa-học sau cùng**; và tách bước 1 (bảng neutralization) thành hai pha: **đo** trước, **code** sau.

**Alternatives considered:**
- Sửa cả 6 trong một lần — rejected: bước 1 đổi *phân bổ neutralization của AMR*, tức đổi expression sinh ra ⇒ đổi kết quả đo. Gộp nó vào vòng sửa lỗi khiến không tách được "sửa lỗi" và "thay đổi thiết kế", mà reviewer sẽ hỏi cái nào.
- Lọc neutralization theo region **bằng bảng hardcode trong code** — rejected: bảng phải đến từ `OPTIONS /simulations` (nguồn sự thật của platform), và repo đã có cơ chế snapshot cho scopes (`config/scopes.yaml` + `CatalogBuilder.refresh`) nên bảng neutralization đi cùng đường đó, không phải một list trong source.
- Không lọc mà **fallback** về `MARKET` khi mode rút ra không hợp lệ — rejected như phương án chính: nó giữ 11 mode trong pool và để "sự may mắn" quyết định; lọc pool theo region là có kiểm chứng (mọi mode còn lại đều được platform chấp nhận ở region đó).

**Rationale:** Thứ tự theo blast radius: (6) và (4) chỉ đổi *thời gian* của một alpha lỗi, không đổi kết quả của alpha thành công; (3) bảo vệ dữ liệu kết quả đã có (và `results/` không có trong git ⇒ không có bản sao); (2) làm console khớp email; (7) cosmetic; (1) là thay đổi khoa học và phải khai báo.

**Impact on reported results:** Bước 1 làm phân bổ neutralization của AMR thay đổi ⇒ alpha của AMR sinh ra khác ⇒ mọi số liệu sau ngày sửa **không so sánh trực tiếp** với số liệu trước đó cho AMR. Phải ghi vào methodology và giữ nguyên cột `mode`/`region` trong CSV để tách được hai thời kỳ.

**Sentiment:** 8 — quyết định này quyết định cả *thứ tự* lẫn *cách báo cáo*, và nó nói rõ cái nào trong 6 bước là sửa lỗi và cái nào là thay đổi thiết kế.

## 2026-11-28T14:38:47Z | methodology | score: 9

**Decision:** Bảng neutralization hợp lệ **theo region** được đo trực tiếp từ `OPTIONS /simulations` (2026-11-28T14:37Z, session đăng nhập lại lúc 14:35Z) và xác nhận lại bằng `POST /simulations` thật. Kết quả: **chỉ `AMR` là ngoại lệ** — nó nhận 7 mode (`COUNTRY, INDUSTRY, MARKET, NONE, SECTOR, STATISTICAL, SUBINDUSTRY`) và từ chối 5 mode (`CROWDING, FAST, REVERSION_AND_MOMENTUM, SLOW, SLOW_AND_FAST`). 10 region còn lại nhận đủ 11 mode; `GLB`, `EUR`, `ASI` nhận thêm `COUNTRY` (12).

**Alternatives considered:**
- Dùng bảng của `Docs/platform/api/ace-simulation.md` (khẳng định "11 giá trị chung của mọi region") — rejected: **sai**, và đây là bằng chứng cho Rule 19 §1 (doc là giả thuyết về quá khứ, code và platform mới là sự thật). Tài liệu phải sửa.
- Suy ra từ `NEUTRALIZATION_WEIGHTS` (tổng 38, 5 mode bị loại = 14/38 = 36.8 %) — rejected: đó là *hệ quả* của bảng đo, không phải bảng.
- Chỉ sửa AMR, giữ 11 mode cho 10 region kia — đây là hệ quả của chính bảng đo, không phải lựa chọn.

**Rationale:** Bảng đo được, không phải suy đoán. Xác nhận bằng POST thật: AMR `CROWDING` → HTTP 400 "Neutralization CROWDING is not available for instrument type EQUITY, region AMR"; AMR `SLOW_AND_FAST` → HTTP 400 tương tự; AMR `NONE`/`STATISTICAL`/`COUNTRY` → HTTP 201; USA `CROWDING` → 201; GLB `COUNTRY` → 201. Schema và hành vi khớp.

**Impact on reported results:** Sửa theo bảng này làm **phân bổ neutralization của AMR thay đổi** ⇒ alpha AMR sinh ra khác ⇒ số liệu AMR trước/sau ngày sửa **không so sánh trực tiếp**. Với 10 region kia, phân bổ **không đổi** (đủ 11 mode, 11 mode vẫn hợp lệ) ⇒ số liệu của chúng không bị ảnh hưởng. Cột `region` trong CSV cho phép tách hai thời kỳ.

**Sentiment:** 9 — bảng đo được kiểm chứng hai lần (schema + POST thật) nên nó là dữ liệu, không phải giả định; đây là phần khó nhất của 6 bước và nó đã xong.

## 2026-11-28T15:07:23Z | methodology | score: 8

**Decision:** 4xx không phải 429 được coi là **vĩnh viễn** — `post_simulation` trả về ngay, không retry. 429 vẫn retry, nhưng attempt cuối **không ngủ** (không có attempt kế tiếp để chờ). Poll một lần của một simulation luôn có `timeout=SUBMIT_POLL_TIMEOUT_SECONDS` (120 s). Summary của run lọc dòng theo `simulated_at >= session_start` khi có `session_start`. Neutralization lọc theo region theo bảng đo.

**Alternatives considered:**
- Retry mọi 4xx (hiện trạng) — rejected: 400 là câu trả lời cho *payload này*, payload đó sẽ bị từ chối y hệt lần sau; 2 lần ngủ 30 s là 60 s/run cho một alpha đã chết.
- Ngủ 429 cuối (hiện trạng) — rejected: sleep để attempt kế tiếp có cơ hội; attempt cuối không có attempt kế tiếp.
- Lọc summary bằng mốc file (mtime) — rejected: mốc thời gian thật của một alpha là `simulated_at` (lúc POST), và đó cũng là mốc mà `SessionReport` (email) đã dùng từ trước — dùng cùng một mốc là console và email nói cùng một câu.
- Lọc summary **luôn**, kể cả khi `session_start=None` — rejected: `session_start=None` là "không biết lúc nào run bắt đầu", không phải "chạy từ đầu đời"; lọc theo một mốc bịa ra sẽ âm thầm bỏ dòng hợp lệ.

**Rationale:** Cả ba đều là quyết định về *hành vi quan sát được*, không phải về khoa học của alpha: một alpha thành công có cùng kết quả trước và sau. Điểm mấu chốt là **đồng nhất giữa console và email**: email đã lọc theo `simulated_at` từ trước (`SessionReport.rows`), console thì không — nên hai báo cáo của cùng một run có thể nói hai số khác nhau.

**Impact on reported results:** (1) là bước duy nhất đổi kết quả: phân bổ neutralization của **AMR** thay đổi (5 mode bị loại = 14/38 = 36.8 % trọng số) ⇒ alpha AMR sinh ra khác ⇒ số liệu AMR trước/sau ngày sửa không so sánh trực tiếp. 10 region còn lại không đổi. (2) làm summary của run đúng với email ⇒ các số "alphas processed" đã in trước đây có thể **cao hơn** thực tế; đó là sửa báo cáo, không phải mất alpha (mọi alpha vẫn nằm trong CSV).

**Sentiment:** 8 — bốn quyết định đều thay đổi *số được báo cáo* hoặc *thời gian của run*, và mỗi cái đều có một lý do đo được; giá phải trả duy nhất là số liệu AMR phải tách hai thời kỳ.

## 2026-11-28T15:55:30Z | methodology | score: 6

**Decision:** Báo cáo trạng thái bug bằng **ba nhãn riêng** — "đã sửa", "tự biến mất", "còn nửa" — thay vì "xong / chưa xong". Bug 3 (CSV 22 vs 24 cột) được đánh dấu *tự biến mất* sau khi đo lại: `results/` đã bị xóa và mọi file CSV còn lại đều có header 24 cột, không file nào lệch. Bug 6 được đánh dấu *còn nửa*: đã bỏ 60 s ngủ vô ích ở attempt cuối, nhưng 429 hết số lần retry vẫn ghi `simulation_error` thay vì được xếp lại.

**Alternatives considered:**
- Báo "5/7 bug đã fix, 2 bug còn lại" — rejected: Bug 3 không còn là bug (không còn file 22 cột trên đĩa), nên đếm nó là "còn lại" là báo cáo sai trạng thái thật.
- Sửa nốt Bug 6 (re-queue 429) trong lượt trả lời — rejected: user hỏi trạng thái, không yêu cầu sửa thêm; Rule 12 + Rule 19 §2 (hỏi thay vì tự mở nhánh).

**Rationale:** Rule 19 §1 — trạng thái phải đo lại trên code và dữ liệu hiện tại, không lấy từ kế hoạch cũ. Ba nhãn tách biệt giữ "lỗi đã xử lý" với "lỗi không còn tồn tại" với "lỗi còn một phần", và chỉ nhãn cuối mới cần quyết định của user.

**Impact on reported results:** Không đổi hành vi hệ thống. 29 dòng 429 trong `results/2026-11-26/total_fail_alphas.csv` vẫn là bằng chứng rằng một alpha bị throttle sau 3 lần thử vẫn mất; con số này phải được nêu khi báo cáo về ảnh hưởng của việc throttle lên tổng số alpha của một run.

**Sentiment:** 6 — nhãn "còn nửa" quan trọng hơn con số "5/7", vì nó nói đúng phần nào của hành vi vẫn chưa đúng.

## 2026-11-28T17:28:01Z | methodology | score: 6

**Decision:** Đánh giá sức khoẻ code của dự án bằng **scope `Functions/` (45 file, 15.315 dòng)** làm mốc chính, với số liệu toàn repo (213 file, 70.175 dòng) đi kèm để tham chiếu.

**Alternatives considered:**
- Chỉ dùng điểm toàn repo — bị loãng vì 168/181 "security issue" và phần lớn issue quality đến từ reference code (Rule 16, không sửa được).
- Chỉ dùng `analyzer` per-file — bỏ sót type checking (mypy) và complexity grading (Radon), vốn chỉ có ở `python-checkup`.
- Không chạy analyzer, chỉ dùng python-checkup — bỏ sót `BLE001`, `RUF012`, `ISC004`, `RUF059`, `PIE807`, `TRY004`, `UP035/UP017`, `I001`; và Vulture-per-file bắt được `frame`/`signum`/`kwargs` mà Vulture-toàn-repo không báo.

**Rationale:** Mỗi server bỏ sót lớp lỗi khác nhau: `python-checkup` có mypy + Radon + framework-checks nhưng không có rule `RUF*`/`BLE`/`ISC`; `analyzer` có rule set đầy đủ hơn nhưng không có type checker. Cross-check hai nguồn là cách duy nhất để phủ cả 5 nhóm mà yêu cầu nêu (bugs, type, undefined, unused, complexity).

**Impact on reported results:** Điểm "55/100 (Needs work)" và "48/100 (Critical)" là hai số khác nhau đo trên hai phạm vi khác nhau — trong báo cáo phải ghi rõ phạm vi, nếu không sẽ gây hiểu nhầm là repo sụt 7 điểm. Với code dự án thực sự, số lỗi thật là **10 High / 16 Medium / 17 Low, 0 Critical**, và **0 lỗ hổng bảo mật** — con số này có giá trị hơn nhiều so với điểm tổng thể.

**Sentiment:** 6 — quyết định về cách đo, ảnh hưởng trực tiếp tới mọi con số trong báo cáo.
## 2026-11-28T17:35:00Z | methodology | score: 9

**Decision:** Run đếm slot của platform theo `holds_count() = _sim_alive + _posting`, và mọi nhánh bỏ rơi một simulation đều gọi `DELETE /simulations/{id}` trước khi đi tiếp.

**Alternatives considered:**
- Chỉ dựa vào `SUBMIT_SLOTS = 3` slot client — rejected: một slot đang poll vẫn trả slot cho client, nhưng platform không trả; hai bên đếm khác nhau.
- Đếm bằng registry (`len(pending_items())`) — rejected: registry chỉ biết các simulation client còn nhớ; exception/session chết làm nó lệch.
- Bỏ rơi thì để platform tự dọn — rejected: simulation đó giữ slot tới hết ngày, mọi run sau trả giá bằng 429.

**Rationale:** Giới hạn đồng thời của platform là 8 (đo 2026-11-26). Platform đếm simulation *đang chạy trên nó*, kể cả cái client đã bỏ rơi. Client phải đếm đúng cái đó, và phải trả lại slot bằng DELETE khi bỏ rơi. Bộ đếm đặt trong `_take()` dưới cùng lock với việc pop payload, để hai slot cùng thức dậy không cùng quyết định là còn chỗ.

**Impact on reported results:** Dòng CSV của các alpha bị timeout/bỏ rơi đổi từ `measurement_error` sang `simulation_cancelled` — số dòng trong nhánh fail không đổi, nhãn của chúng đổi. Payload bị 429 giờ được xếp lại hàng đợi tối đa 3 lần, nên một alpha thuộc loại "bị throttle" có thể vẫn được mô phỏng ⇒ số alpha thực sự mô phỏng của một run tăng.

**Sentiment:** 9 — nguyên nhân gốc của 429 là rò slot, không phải thiếu thận trọng; sửa được ở client vì DELETE là endpoint có thật.


## 2026-11-28T18:00:00Z | methodology | score: 8

**Decision:** Xác nhận online bằng một run `theme-regular` ở USA với 12 alpha (`FIELD_COUNTS=[2]`, `ALPHA_COUNT=12`), và **đo độc lập** số simulation đang sống trên platform bằng một probe ngoài run (poll `GET /simulations/{id}` của từng sim trong trace, mỗi 14 s) — không tin vào bộ đếm trong RAM của dispatcher.

**Alternatives considered:**
- Tin `dispatcher.holds_count()` — rejected: nó chỉ nói trạng thái client, không nói trạng thái platform; con số cần xác nhận là của platform.
- Không probe, chỉ đọc trace — rejected: trace không cho biết có bao nhiêu simulation *đang chạy* trên platform cùng lúc, mà đó mới là thứ quyết định 429.

**Rationale:** Nguyên nhân 429 là số slot platform đang giữ. Chỉ một phép đo duy nhất trả lời được câu hỏi đó: bao nhiêu simulation của chính run này còn sống trên platform. Kết quả: **max 3 alive cùng lúc** (đo ở 8 mốc, 00:55:36–00:57:28), **0 lần 429**, và sau run **0 simulation còn sống** ⇒ không rò slot.

**Impact on reported results:** Trạng thái hiện tại của cơ chế slot (P1–P5) là đúng trên platform: 3 slot client ⇒ ≤ 3 slot platform ⇒ không 429. Nhưng con số "3" vẫn là **lựa chọn của client**, không phải trần của platform (trần đo là 8). Nếu nâng `SUBMIT_SLOTS` thì phải đo lại theo cùng phép đo này — và cân với cảnh báo đã ghi (`multi-simulation-measurements.md` §9.3: 8 luồng song song đã gây `504` và `status=ERROR`).

**Sentiment:** 8 — sửa đúng trọng tâm (rò slot), nhưng ngưỡng 3 vẫn chưa được chứng minh là tối ưu; đo mới chỉ chứng minh là an toàn.

## 2026-11-28T19:57:33Z | methodology | score: 8

**Decision:** Chạy mutation testing theo **phạm vi hẹp có kiểm soát** (chỉ `Functions/constants.py`) thay vì toàn bộ `Functions/`, và coi kết quả "survived" là **bằng chứng về độ mạnh của test**, không phải bằng chứng về lỗi.

**Alternatives considered:**
- Mutate toàn bộ `Functions/` — 15.519 mutant, 11.853 rơi vào "no tests" (code path không được test chạm tới): tỉ lệ 76% "no tests" làm nhiễu tín hiệu, tốn ~23 phút/run.
- Chỉ chạy `source_paths = ["Functions/constants.py"]` — mutmut chỉ copy file bị mutate vào `mutants/`, nên `Functions.display` của `tests/conftest.py` không tồn tại → `ModuleNotFoundError`. Phải đặt `source_paths = ["Functions/"]` + `paths_to_mutate = ["Functions/constants.py"]` để copy nguyên package.

**Rationale:** Mutant "survived" chỉ có giá trị nếu test suite **có thể** phát hiện thay đổi đó. Kết quả cụ thể đáng chú ý: `HIGH_TURNOVER_LIMIT_BY_REGION.get(region, ...)` → `.get(None, ...)` **survived** ⇒ không có test nào phủ cap turnover 40% của IND, dù code đúng và tài liệu (`BRAIN_Consultant_Alpha_Validity.md` mục 5.1) nói rõ. Tương tự, `check_limit(checks, "LOW_FITNESS")` → `check_limit(checks, "XXLOW_FITNESSXX")` survived ⇒ nhánh "payload mang giới hạn riêng" không được assert trực tiếp.

**Impact on reported results:** Không đổi con số nào đã báo cáo. Giá trị nằm ở việc chỉ ra **khoảng trống kiểm thử**: 2.547 mutant survived trên `Functions/` là con số đo "test suite không bảo vệ được bao nhiêu hành vi", và 11.853 "no tests" là phần code chưa từng được chạy trong test.

**Sentiment:** 8 — ảnh hưởng tới niềm tin vào độ mạnh của test, reviewer sẽ hỏi về tỉ lệ kill, có thể trích số liệu trong footnote.
## 2026-11-29T01:11:45Z | methodology | score: 8

**Decision:** Trước khi sửa bất kỳ bug nào, audit tính bias của test suite hiện tại, và không dùng `pytest xanh` làm bằng chứng "không đổi hành vi".

**Alternatives considered:**
- Sửa code rồi chạy full suite, coi 701 test pass là bằng chứng an toàn — từ chối: suite hiện pass 701 test mà KHÔNG bắt được cả 5 bug, nên nó không phải là chốt chặn.
- Chỉ mutation testing như lượt trước — tốn ~23 phút/run và cho tín hiệu nhiễu; audit bias đọc test+fake là rẻ hơn và đủ để quyết định.

**Rationale:** Audit tập trung vào 4 câu hỏi: (1) mock có tạo ra được case hỏng không; (2) test có khóa message/outcome không; (3) hằng số thời gian nào bị trung hòa trong test; (4) trace thật có chứng minh case đó xảy ra không.

Kết quả audit — 4 điểm bias:
- Mock `MockBrain` KHÔNG tạo được POST 2xx thiếu `Location`: `_post_simulations` luôn gửi header (mock_brain.py:636). Không có test nào phủ BUG-01.
- `fetch_refusals: "always"` + `fetch: "empty_body"` (200 + Retry-After ở MỌI attempt) chưa tồn tại trong test: `empty_body` chỉ được dùng với refusals mặc định = 1. Không có test nào phủ BUG-02.
- `SUBMIT_FETCH_MAX_WAIT_SECONDS` KHÔNG được trung hòa trong `conftest.py` (chỉ `SUBMIT_RETRY_WAIT_SECONDS` và `SUBMIT_429_WAIT_SECONDS` được đặt về 0) ⇒ test `empty_body` ngủ thật theo `Retry-After`.
- Test `poll budget exceeded` dùng `stuck_retry_after: 0.01` và `budget: 0.05` ⇒ `retry_after` luôn nhỏ hơn budget, nên nhánh "ngủ vượt budget" không bao giờ được chạm tới. Không có test nào phủ BUG-04.

**Impact on reported results:** Không đổi con số nào. Giá trị nằm ở việc xác định kế hoạch sửa phải kèm **test hồi quy mới** cho từng bug, vì test hiện có không bảo vệ được bất kỳ bug nào trong 5 bug đó.

**Sentiment:** 8 — đây là phần có giá trị nhất của lượt này: kết luận "701 test pass" là thông tin về độ phủ, không phải về tính đúng.

## 2026-11-29T01:38:13Z | methodology | score: 8

**Decision:** Dung mutation check lam bang chung "test moi bat duoc bug" cho TUNG bug, va giữ nguyên message cua nhanh loi that (4xx/5xx) trong `fetch_alpha` byte-exact.

**Alternatives considered:**
- Chi dua vao full suite xanh — tu chori: baseline 701 test pass MA khong bat duoc bug nao trong 5 bug (mock khong tao duoc 2xx thieu Location; khong co test nao cho 200+Retry-After o moi attempt; test poll dung retry_after < budget nen nhanh "ngu vuot budget" khong bao gio chaym).
- Sua `fetch_alpha` de doi ca message cua duong 4xx/5xx — tu choi: message do duoc ghi vao trace va cot `reason`; doi no la doi cam hon, va khong co gi tri kho hoc nao.

**Rationale:** Voi mot thay doi ma "hanh vi co" la thay doi TEXT, bang chung phai la so sanh byte-exact cua message cu, khong phai su "van raise MeasurementError". Voi BUG-02 da viet test assert chinh xac chuoi message cua 429 va no xanh tren ca code cu va code moi — day la bang chung rang nhanh loi that khong doi.

**Impact on reported results:** Khong doi con so nao da bao cao. BUG-05 chung minh bit-exact bang 1440 draw tren 10 khoang that: 0 khac biet. BUG-02/BUG-01 doi chi TEXT cua cot `reason` — `outcome` giong het (measurement_error / simulation_error) va nhanh CSV giong het. BUG-04 doi thoi gian ngu, khong doi ket qua tra ve.

**Sentiment:** 8 — bien "pytest xanh" tu bang chung thanh chi bao do phu, va day la thu tach quan trong nhat cua ca dot sua nay.

## 2026-11-29T09:50:00Z | methodology | score: 8

**Decision:** Attribution cho cơ chế "evolve" dùng **hồi quy phân cấp có shrinkage** (field ⊂ dataset ⊂ category, cộng fixed effect cho scope và settings), tín hiệu chất lượng là **margin** (hoặc `gsf`) trừ baseline theo scope+settings, turnover là **cổng lọc** chứ không phải phần thưởng, và chống lỗi mòn bằng **Thompson sampling + discount + CUSUM reset theo category**. Không đảo dấu trọng số.

**Alternatives considered:**
- Chia đều điểm cho mọi field của alpha (cách `gp_tree/closed_loop.py:98-130` đang làm) ⇒ loại: đó là chia đều theo **tần suất xuất hiện**, không đo giá trị field; với ~1.4 lần chọn/dataset mỗi run thì đây là confound tần suất.
- Shapley exact (2ⁿ−2 simulate thêm mỗi alpha) và leave-one-out ⇒ loại ở giai đoạn này: **bỏ một field khỏi cây biểu thức không phải một alpha hợp lệ** (phải thay bằng giá trị trung tính, kết quả phụ thuộc cách thay), và chi phí simulate thêm không cần thiết khi mô hình phân cấp xử lý được độ mỏng dữ liệu.
- Đảo dấu trọng số (3,5,8 → −1,−5,−8) theo kiểu "mutation" của GA ⇒ loại: (a) `np.random.choice(p=)` không nhận xác suất âm, phép ánh xạ từ weight âm sang phân phối hợp lệ chưa được định nghĩa; (b) đảo là đảo chính sách, biến category tốt nhất thành category bị tránh nhất, tạo dao động thay vì hội tụ; (c) mutation trong GA là ngẫu nhiên và có chọn lọc, đảo có hệ thống là phá hoại xác định; (d) đảo dấu advantage là dạng reward hacking (arXiv:2604.02986).
- Cộng `sharpe + fitness + turnover` làm điểm ⇒ loại: `returns = 500 × turnover × margin` (R²=1.000, n=493) ⇒ khi turnover ≥ 0.125, `fitness = sharpe × sqrt(500·|margin|)`, tức fitness không có thông tin ngoài sharpe và margin; turnover là dải ràng buộc (0.01–0.7) chứ không phải phần thưởng đơn điệu.

**Rationale:** (1) Đo trên cache `USA_1_TOP3000/matrix.npz` (2026-11-29): 16 category / 36 subcategory / 156 dataset trong 34 119 field, và **156/156 dataset thuộc đúng 1 subcategory + 1 category; 36/36 subcategory thuộc đúng 1 category** ⇒ `categoryid` không phải tầng thông tin độc lập, nó là tổng hợp của dataset bên trong, nên phải dùng mô hình lồng chứ không cộng điểm hai tầng riêng. (2) Cấu hình run hiện tại (`FIELD_COUNTS=(2,3)`, `ALPHA_COUNT=45`) ⇒ 90 alpha/run, ~225 lần chọn field/run ⇒ ~14 lần/category/run nhưng chỉ ~1.4 lần/dataset/run ⇒ tầng dataset không học được nếu không có shrinkage. (3) Nút thắt thật theo số đo 493 alpha (2026-11-19) là **margin** (trung vị |margin| 1.9e-4) chứ không phải turnover. (4) Cơ chế chống drift lấy từ bandit không dừng: discounted TS (arXiv:2305.10718), sliding-window TS (JAIR 2020, doi:10.1613/jair.1.11407), CUSUM để reset posterior **cục bộ** khi phát hiện đổi điểm, và sàn ε.

**Impact on reported results:** Chưa có con số nào đổi — cơ chế chưa có code. Nhưng nó đặt định nghĩa cho mọi so sánh sau này: (a) mọi phép so phải tách thời kỳ trước/sau commit `9e2b90a` (đổi neutralization sang phân phối đều), theo nguyên tắc đã chốt ở `Docs/research/results/neutralization-weights.md` §6; (b) ledger phải ghi **mọi** alpha đã đo (kể cả nhánh fail) và phải phân biệt `measurement_error`/`simulation_cancelled` với alpha tệ, nếu không sẽ học trên tập đã bị lọc; (c) lá lặp field (`FIELD_REUSE_PROBABILITY=0.3`, tối đa 1 lá) **không phải quan sát độc lập**, phải tính một lần theo `_unique_data_fields`; (d) field GROUP không tính vào attribution.

**Sentiment:** 8 — ba quyết định ảnh hưởng trực tiếp mọi con số yield sau này, và giả định còn lại ("tương tác giữa các field nhỏ") chưa được kiểm chứng nên phải nói rõ.

## 2026-11-29T10:20:00Z | methodology | score: 8

**Decision:** Mô hình attribution của cơ chế "evolve" có **4 cấp** `region` → `delay` → `categoryid` → `datasetid`, nhưng hai cấp trên (`region`, `delay`) là **hiệu chỉnh confound**, hai cấp dưới là **đối tượng ghi công**. `universe` **không** có mặt trong mô hình.

**Alternatives considered:**
- Coi `region`/`delay`/`categoryid`/`datasetid` là bốn tầng ngang hàng, cộng điểm vào cả bốn ⇒ loại: đo cho thấy `datasetid → categoryid` là **hàm toàn cục** (297 dataset, 0 vi phạm, qua 123 archive) nên `categoryid` chỉ là prior gộp của dataset; còn `region`/`delay` thay đổi cả tập field lẫn `dataset_valueScore`, tức chúng **làm đổi chính đối tượng đo**, không phải tầng ghi công.
- Thêm `universe` làm tầng thứ năm ⇒ loại: đo cho thấy khác `universe` trong cùng `(region, delay)` gần như không đổi tập dataset (EUR 5 universe giống hệt, GLB 4, HKG 2); lệch ở ASI và USA chỉ 1–4 dataset.
- Bỏ `delay` khỏi mô hình vì nó chỉ là tham số của scope ⇒ loại: `delay-0` có dataset riêng ở 4 region (`analyst44`, `model242`, `chart_return_model`, `other476`) và tập field khác nhau ở đa số region, nên nó là confound thật.

**Rationale:** Đo ngày 2026-11-29 trên toàn bộ 123 archive (41 scope × 3 field type):
- `datasetid → categoryid`: **0/297** vi phạm ⇒ hàm một giá trị, ổn định toàn cục.
- `dataset_valueScore` khác nhau giữa các scope ở **107/201** dataset, nhưng **0** khác nhau trong cùng một scope ⇒ nó là thuộc tính của **(dataset, scope)**, không phải của dataset.
- `delay-0` ⊆ `delay-1` chỉ đúng ở **2/6** region có cả hai.
- Cùng region khác delay: cùng dataset có tập field giống hệt ở 14/38 dataset (USA), 24/38 là tập con.
⇒ Cấu trúc đúng: `region → delay → categoryid → datasetid`, với `region`/`delay` là fixed effect, `categoryid`/`datasetid` là random effect lồng có shrinkage.

**Impact on reported results:** Chưa có con số nào đổi — cơ chế chưa có code. Hệ quả thiết kế: (a) ledger phải ghi thêm `dataset_valueScore` của từng field; (b) reward chuẩn hóa theo `(region, delay, settings)` chứ không phải theo "scope" chung chung; (c) thêm 2 cấp confound **cắt bớt mẫu** cho mỗi dataset — nên shrinkage là bắt buộc, không phải kỹ thuật cho đẹp: nếu không gom theo vùng, hiệu ứng region sẽ hút hết tín hiệu.

**Sentiment:** 8 — đo trên toàn bộ catalog thay vì một scope, phát hiện ra `categoryid` là hàm của `datasetid` và `dataset_valueScore` là hàm của `(dataset, scope)`; hai điều này quyết định hình dạng mô hình.

## 2026-11-29T14:09:20Z | methodology | score: 8

**Decision:** Cơ chế "evolve" đi theo **lộ trình 4 giai đoạn** tùy mức dữ liệu, và draw field là **3 tầng**: `category` → `dataset` → `field` (đều trong dataset), không phải đều trên field của category.

**Alternatives considered:**
- Bật trọng số ngay từ run đầu ⇒ loại: trước khi có dữ liệu, mọi trọng số là ảo; hệ thống sẽ học nhiễu và khóa vào một hướng ngẫu nhiên.
- Dùng điểm dataset ngay khi có ledger ⇒ loại: đo cho thấy tầng dataset chỉ đạt ngưỡng mẫu sau ~10–30 run ở một region; dùng sớm hơn là dùng ước lượng chưa đáng tin.
- Giữ draw 2 tầng (đều trên field của category) ⇒ loại: đo §2.5 cho thấy 6 category (`news`, `macro`, `shortinterest`, `insiders`, `institutions`, `imbalance`) **không dataset nào** đạt 1 hit/run, và 26/44 dataset của `model` chưa từng được chọn. Bốc đều trên field **không phải** là khám phá đều — nó thưởng dataset lớn.
- Xem "simulation đầu là thu thập dữ liệu" là khoản chi phí chấp nhận được ⇒ loại một phần: các run đầu **không lãng phí** — chúng vẫn sinh và đo alpha, chỉ là chưa dùng trọng số. Cái thật sự tốn kém là **không ghi ledger** ở run đầu, vì dữ liệu đó mất vĩnh viễn.

**Rationale:** Đo ngày 2026-11-29, mô phỏng draw thật (`region → delay → universe → category → field`) trên cache:
- Run mặc định dùng `REGION=['GLB']` (`main.py:790`) ⇒ pool là 4 scope GLB delay-1 với **62 dataset MATRIX**, không phải 156 như bản đo đầu (bản đo đó sai vì tính trên một scope).
- GLB: median 58 hits/dataset sau 100 run; 26/62 dataset đạt ≥ 10 hits sau 10 run; 36/62 sau 30 run.
- Toàn pool 11 region: sau 100 run vẫn còn **34/211 dataset MATRIX chưa từng được chọn**, trong đó có `option_chart_model` (2 634 field), `earningscall_sentiment` (1 080), `model227` (1 032). Ở toàn pool, khám phá bằng draw đều **không bao giờ hoàn tất** ⇒ sàn ε ở tầng dataset là cơ chế bắt buộc, không phải tuỳ chọn.
- Phân phối category trong scope USA: `model` 40.3% field, `imbalance` 0.0% (2 field) — bốc đều 16 category rồi bốc đều field bên trong tạo ra phân phối rất lệch ở tầng dataset.

**Impact on reported results:** Chưa có con số nào đổi — cơ chế chưa có code. Hệ quả bắt buộc: (a) draw 3 tầng **đổi phân phối field của mọi scope**, nên baseline lấy mẫu đều dùng để so sánh phải được đo lại trên cùng cơ chế draw, không dùng lại số của draw 2 tầng; (b) ledger phải sẵn sàng **trước run đầu tiên** — không có ledger thì không có gì để học; (c) 3 điều kiện dừng phải đo được: yield ngoài mẫu, HHI phân phối category, và tỷ lệ dataset chưa từng được chọn.

**Sentiment:** 8 — bản đo đầu của chính tài liệu này sai (tính trên 1 scope thay vì pool thật), và việc sửa nó dẫn tới một quyết định thiết kế: draw phải 3 tầng, không phải 2.

## 2026-11-29T14:24:05Z | methodology | score: 8

**Decision:** Cơ chế evolve dùng cho **cả 3 mode**, với hai điều chỉnh bắt buộc: (1) ledger **chung một file** nhưng mô hình ước lượng **tách theo mode**; (2) reward chuẩn hóa theo `(mode, region, delay, settings)`, và **không bao giờ so yield giữa các mode**.

**Alternatives considered:**
- Để mỗi mode có ledger riêng ⇒ loại: tốn dữ liệu, và tổng số dataset trong pool `regular` (211) vốn đã lớn hơn pool 1 region, nên tách ledger làm mất đúng thứ đáng giá nhất — phạm vi khám phá.
- Chuẩn hóa reward chỉ theo `(region, delay, settings)` ⇒ loại: ngưỡng gate khác nhau theo mode (`theme`: sharpe 1.0, budget 8 operator; `regular`/`theme-regular`: sharpe 1.58/2.69 + fitness + turnover theo platform), nên cùng một field có thể "tốt" ở `theme` và "tệ" ở `regular`.
- Cho rằng pool rộng của `regular` làm cơ chế yếu hơn ⇒ loại: đo cho thấy ngược lại — ở 11 region, số dataset đạt ≥10 hits **nhiều hơn** (119/211 vs 104/157 ở USA), median chỉ giảm 38 → 22. Pool rộng làm cơ chế **chậm hơn và rộng hơn**, không làm hỏng.
- Reset ledger mỗi run ⇒ loại: đo cho thấy median hits/dataset giảm một nửa sau 30 run (USA 38 → 16; 11 region 22 → 8).

**Rationale:** Đo ngày 2026-11-29 trên cache (41 scope):
- `apply_mode` (`Functions/trigger/knobs.py:213`) xóa `NARROWING_KNOBS` khi `MODE=regular` ⇒ pool 11 region / 211 dataset MATRIX; `theme`/`theme-regular` giữ knob ⇒ pool 1 region thường là GLB delay-1 (62 dataset).
- Mô phỏng 100 run (9 000 alpha, 18 000 field-hits) theo `region → delay → universe → category → field`: USA pool 157 dataset median 38 hits, ≥10 hits 104/157, chưa từng chọn 19; 11-region pool 211 dataset median 22 hits, ≥10 hits 119/211, chưa từng chọn 32.
- Đo mất dữ liệu khi reset ledger mỗi run (30 run): USA 126/157 chạm, median 16; 11 region 162/211 chạm, median 8.

**Impact on reported results:** Chưa có con số nào đổi — cơ chế chưa có code. Hệ quả bắt buộc: (a) ledger phải ghi `mode` cho mỗi alpha; (b) mọi so sánh yield/HHI phải **trong cùng mode**; (c) `theme` (ngưỡng dễ, 1 region) là nơi học nhanh nhất, `regular` là nơi kiểm chứng **khả năng chuyển giao** của cái đã học — một thiết kế A/B tự nhiên giữa các mode.

**Sentiment:** 8 — đo được rằng mode rộng không làm hỏng cơ chế (giả định ban đầu của tôi là sai), và phát hiện ra confound thứ ba (`mode`) mà mô hình phải có.

## 2026-11-29T14:51:29Z | methodology | score: 9

**Decision:** Bỏ thiết kế "4 giai đoạn tuần tự". Thay bằng **4 tầng luôn bật**, với độ tin cậy ở mỗi tầng là một hàm liên tục của số liệu (shrinkage phân cấp). Điểm tổng hợp lưu bằng `npz`, **không** dùng MySQL.

**Alternatives considered:**
- Giữ 4 giai đoạn tuần tự ⇒ loại: mô phỏng (thế giới giả theo catalog thật, 8 seed, 300 run) cho thấy một mô hình phân cấp **thống nhất** thắng chuyển tiếp tuần tự **+0.29** ở 100 run cuối và thắng ở mọi mốc thời gian.
- Giả thuyết "gate cứng là điểm yếu" ⇒ **bị bác bỏ**: chênh lệch gate vs soft chỉ **+0.029 ± 0.064**, không nhất quán dấu giữa các seed. (Tôi đã sai khi red-team bản thân.)
- Trộn 4 chính sách song song (mỗi tầng một phần ngân sách) ⇒ loại: tệ hơn tuần tự **-0.21** (r@300: +0.80 vs +1.00).
- MySQL/SQLite cho điểm tổng hợp ⇒ loại: 684 dòng không cần server, thêm dependency và schema migration; đo cho thấy ghi lại `npz` mất **1.23 ms** ⇒ không có vấn đề tốc độ.
- Cache lưu "điểm đã chuẩn hóa" ⇒ loại: khi thuật toán chuẩn hóa reward đổi thì cache thành rác. Phải lưu **số liệu thô** (`n`, `sum_reward`, `sum_reward2`).
- Cache ghi theo `day` và theo tích luỹ cùng lúc ⇒ loại: hai bản sao của cùng thông tin ⇒ hai nguồn sự thật. `day` thuộc về ledger, không thuộc về trạng thái.

**Rationale:** Đo ngày 2026-11-29:
- Mô phỏng: 211 dataset MATRIX, 16 category, 684 cặp `(dataset, region)` tồn tại thật, pool 5 region, 90 alpha/run × 2–3 field, 300 run, 6–8 seed. Sự thật ẩn \(\mu_d \sim \mathcal{N}(\mu_c, 0.9^2)\), nhiễu \(\epsilon \sim \mathcal{N}(0,1)\).
- Kết quả: GĐ0 đều tệ hơn GĐ1/GĐ2 **ngay từ run 30** (+0.277 vs +0.957). Sàn ε cứu coverage 40.9% → 45.1%.
- Cảm nhạm \(\tau\) (số quan sát giả của prior category): biên độ chỉ 0.06 ở run 300, **không đơn điệu** ⇒ tham số không nhạy.
- Vấn đề thật: **top-3 category chiếm 65–67%** lần chọn, HHI không giảm theo thời gian ⇒ nguy cơ đào hố, không giải quyết bằng "giai đoạn" nào mà bằng sàn ε + điều kiện dừng.
- Cache: ghi lại npz 684 dòng = **1.23 ms**; append jsonl = **0.05 ms**/dòng; ledger 1 năm ≈ 118 MB, điểm tổng hợp ≈ 250 000 dòng/năm.

**Impact on reported results:** Chưa có con số nào đổi — cơ chế chưa có code. Hệ quả bắt buộc: (a) bỏ 3 ngưỡng "đủ mẫu" ở §8.2, chỉ còn **một** tham số \(\tau\); (b) GĐ3 (CUSUM) không phải giai đoạn mà là **cơ chế cạnh tranh** với shrinkage — cùng nguyên lý "nhiều dữ liệu ⇒ đáng tin"; (c) cache phải là **hậu quả của ledger**, ghi ở process cha sau khi ledger flush, ghi atomically (`os.replace`) — vì `WORKERS=16` là 16 process và cache trong worker sẽ có 16 writer.

**Giới hạn đã nêu:** mô phỏng **không phải thực nghiệm**; giả định chất lượng dataset bám theo category là giả định quan trọng nhất và **chưa kiểm chứng**. Kiểm chứng đầu tiên khi có ledger thật.

**Sentiment:** 9 — bác bỏ được chính thiết kế của mình bằng số đo, phát hiện ra vấn đề thật (tập trung khai thác) nằm ở chỗ khác, và bác bỏ giả thuyết red-team sai của mình.

## 2026-11-29T14:51:29Z | methodology | score: 8

**Decision:** Cache điểm tổng hợp dùng **`npz`** ở `cache/evolve_points.npz`, khoá theo `(datasetid, region, delay, settings-hash)` — **không** khoá theo `day`, **không** lưu `categoryid` (là hàm toàn cục của `datasetid`).

**Alternatives considered:**
- MySQL ⇒ loại: 684 dòng không cần server; thêm dependency; không hợp với script `uv run main.py`.
- parquet ⇒ loại: thêm dependency, không đáng với 684 dòng.
- jsonl append cho điểm ⇒ loại: phải đọc lại toàn bộ để tổng hợp; jsonl là định dạng của **ledger**, không phải của điểm.
- Cache lưu điểm đã chuẩn hóa ⇒ loại: thuật toán chuẩn hóa chắc chắn đổi ⇒ cache thành rác.

**Rationale:** Đo ngày 2026-11-29 trên máy này: ghi lại npz 684 dòng = 1.23 ms (tức ~0.01% thời gian một run có 225 field-hit); append jsonl = 0.05 ms/dòng; npz 2.5 KB, jsonl 11 MB/năm. Đọc lại ledger 250 000 dòng ~0.3 s, chỉ một lần mỗi run ở đầu run — không đáng kể so với thời gian chờ simulate.

**Impact on reported results:** Chưa có con số nào đổi — cơ chế chưa có code. Hệ quả bắt buộc: cache là **hậu quả của ledger** (ghi sau khi ledger flush), ghi ở **process cha** không phải worker, ghi **atomically** (`os.replace`).

**Sentiment:** 8 — biến một câu hỏi "có cần cache không" thành "tính lại có đủ nhanh không", và trả lời bằng số đo.

## 2026-11-29T14:53:02Z | methodology | score: 6

**Decision:** Ghi rõ trong tài liệu rằng tác dụng của **CUSUM** và **discount \(\gamma\)** (§8B.7) là **lập luận thiết kế, chưa phải số đo**, và liệt kê phép thử còn làm trong §10.

**Alternatives considered:**
- Bỏ qua phép thử drift vì nó không cho kết quả ⇒ loại: bỏ qua im lặng là loại "sai lệch tài liệu" mà Rule 03 §1b cấm. §8B.7 đã khẳng định CUSUM là cơ chế đúng; phải nói rõ chỗ nào chưa có bằng chứng.
- Đưa số đo của phép thử drift vào tài liệu ⇒ loại: script dựng drift nhưng **không thực sự đổi** nguồn sinh reward sau mốc drift, nên nó đo lại trạng thái tĩnh — con số đó vô nghĩa và đưa vào là bịa số liệu.

**Rationale:** Thí nghiệm drift ngày 2026-11-29 (task chạy nền) cho ra `r@399` ≈ +1.38 (plain) và +1.24 (cusum), nhưng vì cơ chế không đổi sự thật ẩn giữa chừng nên **không đo được drift** — hai nhánh chỉ khác ở cách reset, không khác ở môi trường. Số đo đó **không** được đưa vào `Docs/research/concept/generation/evolve-field-attribution.md`.

**Impact on reported results:** Chưa có con số nào đổi. Hệ quả bắt buộc: phép thử drift phải **thực sự** đổi sự thật ẩn \(\mu_d\) giữa chừng, rồi so ba nhánh: `CUSUM` vs `discount γ` vs `không`. Đây là việc đầu tiên cần làm sau khi có ledger thật.

**Sentiment:** 6 — giữ được ranh giới giữa "lập luận" và "số đo", tránh bịa số liệu từ một thí nghiệm hỏng.

## 2026-11-29T15:25:46Z | methodology | score: 9

**Decision:** Chống drift bằng **discount theo thời gian** (Discounted Thompson Sampling, mỗi run nhân toàn bộ posterior với `gamma`), kèm **CUSUM chỉ đánh dấu** (không reset cứng). Đồng thời: **baseline của reward phải tính trên mẫu đều, không dùng mẫu đã chọn lọc**.

**Alternatives considered:**
- CUSUM reset cứng posterior của category (thiết kế §6 quyết định #2 trước red-team) ⇒ **loại**, đo được là hại: Δregret +0.246 (h=5, t=+3.98), thua 13/16 seed so với discount thuần.
- Soft reset + xác nhận 3 lần liên tiếp ⇒ **giữ như dự phòng**: không còn khác biệt có ý nghĩa (|t|=0.50), tức không tệ nhưng cũng không giúp.
- CUSUM reset theo (group, category) thay vì category ⇒ loại, Δregret +0.054 (t=+2.20), vẫn hại.
- Discount **theo số quan sát** thay vì theo thời gian ⇒ loại: dữ liệu cũ của dataset ít được chọn bị quên nhanh hơn, nên dataset được khai thác nhiều (đúng cái cần phát hiện drift nhất) gần như không bao giờ quên. Đo độ rộng phân bố bổ sung: per-time 0.519 vs per-obs 0.427.
- Trần hiệu lực `N_eff` để giữ phần bổ sung ⇒ loại: không cải thiện ở cap=20/50/100; cap nhỏ thì hại rõ (Δregret +0.054, t=+5.29).
- Không discount ⇒ loại nếu biết tần suất drift đủ cao: Δregret −0.074 (1 lần drift 1.5σ, t=−3.22) và −0.209 (5 lần drift, t=−6.84).

**Rationale:** Phép thử có drift thật (đổi sự thật ẩn `mu_d` giữa chừng, run 150), 16 seed ghép cặp, 250 run, 3 group / 18 dataset / 6 category, `sigma=1.0`. Metric `regret` (khoảng cách tới oracle) và `share_drifted` (tỷ lệ lượt chọn rơi vào dataset bị drift — độc lập với baseline, dùng để kiểm chéo). Kết quả then chốt: **mắt xích yếu nhất không phải CUSUM mà là baseline**. Baseline tính trên mẫu đã chọn lọc lệch mẫu đều tới +1.04…+1.78 (8 seed) ⇒ baseline trôi theo drift của chính nó ⇒ biên độ reward của dataset bị drift bị co (1.88 khi 5/18 dataset tăng, còn 0.38 khi 12/18 tăng), reward của dataset không drift bị đẩy xuống âm ⇒ CUSUM báo động sai liên tục (279 FP cho 362 TP ở h=5, precision 0.565), và posterior **không hồi phục được** (đi ngang quanh +0.15 trong khi sự thật mới là +1.71). Đổi baseline sang mẫu đều: posterior hồi phục từ −0.11 lên **+1.74** (sai số 0.03), và discount + CUSUM **cộng dồn** (Δshare_drifted 0.147 → 0.222 → 0.288; null 0.011–0.019).

**Impact on reported results:** Chưa có con số nào của hệ thống đổi — cơ chế chưa có code. Hệ quả bắt buộc cho thiết kế: (1) `reward_raw - baseline` phải dùng baseline trên **mẫu đều**; (2) discount theo **thời gian**; (3) `gamma=0.99` là ứng viên nhưng **chỉ giúp ở drift >= 1.5σ** (ở drift 1.0σ thì hại, Δregret +0.015, t=+1.72), và **tệ hơn không discount 0.027 khi không có drift** (t=+11.1, thua 16/16) — nên phải quyết định dựa trên tần suất drift thật của BRAIN, mà chưa biết; (4) ngưỡng CUSUM `h >= 10` (h=2 sinh 4953 lần báo động trong 16×250 lượt, h=80 gần như không bao giờ báo động — đường cong không có điểm tối ưu).

**Sentiment:** 9 — đảo ngược một quyết định đã chốt ở §6, phát hiện ra mắt xích quyết định nằm ở tầng tín hiệu chứ không ở cơ chế phát hiện, và có số đo kiểm định ghép cặp 16 seed cho từng kết luận.

**Tags:** drift, cusum, discount, thompson-sampling, baseline, reward-normalization, false-alarm

## 2026-11-29T18:06:14Z | methodology | score: 9

**Decision:** **Cấm dùng `GET /users/self/alphas` (corpus alpha của chính account) làm nguồn định chuẩn cho hệ thống evolve.** Mọi số đo trên corpus đó bị loại khỏi mọi đề xuất thiết kế. Nguồn hợp lệ duy nhất cho hệ thống mới là **ledger sinh ra bởi chính hệ thống mới** (kể cả arm đều), và mọi quyết định về tín hiệu phải được kiểm chứng bằng **phép thử trên dữ liệu tổng hợp có sự thật ẩn đã biết**, không bằng corpus của account.

**Alternatives considered:**
- Dùng corpus làm chuẩn, coi là "dữ liệu thật của account" ⇒ **loại, đây là lỗi vòng tròn**: 4412 alpha đó do chính policy draw cũ sinh ra (uniform trên field của category, theo `next-direction.md` §3.3), nên nó mang fingerprint của policy cũ — phân phối region, settings, và tập field đều là hệ quả của quy tắc bốc cũ. Dùng nó để chọn tín hiệu/ngưỡng cho hệ thống thay thế = đo hệ thống mới bằng hệ thống cũ.
- Dùng corpus để "hiệu chuẩn" rồi dùng ledger mới để "tinh chỉnh" ⇒ **loại**: hiệu chuẩn đã đóng vòng tròn thì tinh chỉnh cũng thừa kế bias.
- Chỉ dùng corpus cho **mô tả** (vd: ngưỡng platform `LOW_SHARPE.limit` = 1.58/2.07/2.69/3.49) ⇒ **giữ, có điều kiện**: đây là *sự thật về platform*, đọc được từ `Docs/platform/` và từ payload của bất kỳ alpha nào. Không dùng corpus để suy ra *quy luật của dữ liệu* (vd: "median |sharpe| của account là 0.42" ⇒ đó là mô tả sản phẩm của policy cũ, không phải quy luật).

**Rationale:** Người vận hành nêu đúng: "tất cả những gì bạn đo trên corpus đều bias, tôi không khuyến khích bạn phân tích chúng cho hệ thống này". Nguyên tắc chung: **không thể định chuẩn cho hệ thống mới bằng dữ liệu do hệ thống cũ sinh ra** — vì hệ thống cũ đã quyết định cái gì được quan sát, cái gì bị bỏ qua, và cái gì được lặp lại. Đây là dạng riêng của *selection bias* đã ghi ở entry 2026-11-29T15:25:46Z ("baseline phải tính trên mẫu đều"), lên cấp độ **toàn bộ tập dữ liệu** thay vì một baseline trong mô hình. Điểm đặc biệt của lỗi này: nó **không biểu hiện bằng số xấu** — corpus cho ra các hệ số rất "đẹp" (corr 0.989, eta² 0.0007) nên trông rất thuyết phục, và chỉ lộ ra khi hỏi "dữ liệu này do ai tạo ra".

**Impact on reported results:** (1) Đề xuất `gsf` làm tín hiệu chính — **rút lại** (đo trên corpus, không giữ được); (2) đề xuất `sr = |sharpe| / LOW_SHARPE.limit` — **rút lại**; (3) mọi con số "med|sharpe| theo region", "eta² của region", "tỷ lệ ngoài dải turnover" — **rút lại**; (4) các kết luận **còn sống** vì chúng dựa trên cache catalog trên đĩa (`cache/*.npz`), không phải alpha: cấu trúc 3 tầng category→dataset→field, `datasetid → categoryid` là hàm toàn cục (0/297 vi phạm), 0/297 dataset có mặt ở cả 41 scope, `dataset_valueScore` là thuộc tính của (dataset, scope), MATRIX/VECTOR rời nhau hoàn toàn, 15/749 cặp (dataset,type) có tập field phụ thuộc universe, 2 lá cùng dataset chiếm 2.67–3.53%; (5) quyết định **có arm đều (uniform probe)** — **giữ và nâng lên điều kiện tiên quyết**: arm đều là nguồn thống kê **duy nhất** không bị policy cũ hay policy mới chọn lọc.

**Sentiment:** 9 — lỗi của tôi, không phải của dữ liệu; nguyên tắc này phải được viết vào spec để không lặp lại, vì corpus vẫn nằm trên đĩa và rất dễ dùng lại.

**Tags:** selection-bias, feedback-loop, baseline, corpus-bias, uniform-probe

## 2026-11-29T20:08:04Z | methodology | score: 8

**Decision:** **Đại lượng phần thưởng của cơ chế evolve là `sharpe_norm`**: \(r = \min(|sharpe|, 10)\), và phần dư của một alpha là \(r - \text{baseline}_{\text{ô}}\), trong đó baseline là **trung bình của arm đều trong cùng ô bối cảnh** `(mode, region, delay, neutralization, decay)` (và cùng mode).

**Không chia cho 10.** Con số 10 là **ngưỡng winsorize**, không phải thang chuẩn hoá: phần dư là **hiệu** của hai reward cùng ô, nên thang không ảnh hưởng (chia cả hai phía ⇒ hiệu chia 10). Giữ thang `|sharpe|` cho reward **đọc được trực tiếp** trong ledger — reward của một alpha là con số sharpe đã cắt, không phải một tỷ lệ không ai đoán ý nghĩa. *(Sửa 2026-11-30 03:55: bản entry này ban đầu ghi `/10` — công thức trong code không có phép chia, và doc §11.5.3 cũng lệch theo.)*

**Alternatives considered:**
- `fitness` tương đối (\(|fitness|/limit\)) ⇒ **loại**: `fitness = sharpe × √(500·|margin|)` khi TO ≥ 12.5%, tức nó **trộn** hiệu ứng của dữ liệu với hiệu ứng của cấu hình — mà §11.3 cấm dùng đại lượng trộn.
- `margin` chuẩn hoá ⇒ **loại**: margin là đơn vị tiền, khác nhau giữa các region, không so sánh được.
- Tổng của `fitness` + `sharpe` + `turnover` ⇒ **loại**: `fitness` không mang thông tin ngoài `sharpe` và `margin`; `turnover` là **cổng**, không phải phần thưởng.

**Rationale:** `sharpe` là đại lượng thuần của chất lượng tín hiệu trên cùng một cấu hình, và `|sharpe|` là quy ước đã dùng xuyên suốt dự án (ngưỡng gate của platform cũng so trên `abs`). Ngưỡng winsorize 10 là **ngưỡng định danh** (tất định, không mang bias của mẫu) — chọn vì 8/4412 alpha của account có \(|sharpe|>5\) và một alpha có \(|sharpe|=350\), loại đó sẽ chi phối điểm của cả dataset. Baseline **phải** tính trên arm đều: đo được (entry 2026-11-29T15:25:46Z) baseline tính trên mẫu đã chọn lọc lệch mẫu đều tới +1.04…+1.78, hệ quả là posterior **không hồi phục được**.

**Impact on reported results:** Chưa có con số nào đổi (cơ chế chưa bật). Nhưng hai quyết định này **đã vào code** (`Functions/evolve/scoring.py`: `reward_of`, `context_key`, `is_censored`, `DatasetScores`; hằng số `REWARD_SHARPE_CAP = 10.0`), nên chúng là **cam kết** chứ không còn là đề xuất. Hai điều kiện còn mở: (1) phép kiểm định H₀ "mọi dataset cùng chất lượng" trên arm đều **chưa chạy** — nó chọn giữa ba ứng viên và phải chạy trên ledger sạch; (2) ngưỡng winsorize 10 **chưa** được kiểm bằng phân phối thật của ledger.

**Sentiment:** 8 — chốt được đại lượng phần thưởng sau ba phiên còn bỏ ngỏ, và đồng thời ghi rõ hai điều kiện còn mở để không ai đọc "đã chốt" thành "đã kiểm chứng".

**Tags:** reward-normalization, baseline, selection-bias, uniform-probe, feedback-loop

## 2026-11-29T20:08:04Z | methodology | score: 7

**Decision:** **Ledger của cơ chế evolve nằm ở `Evolve/` ở gốc repo, gitignored, ghi theo tháng (`field_ledger_YYYY-MM.jsonl`)** — và **không** được commit.

**Alternatives considered:**
- Commit ledger vào git ⇒ **loại**: nó là **sản phẩm của run**, cùng tiền lệ với `cache/` và `results/`; file dữ liệu sinh ra mỗi ngày không có lý do nằm trong mã nguồn.
- Đặt ledger trong `Functions/evolve/` (đặc tả §11.9.1a cũ) ⇒ **loại**: trộn dữ liệu thô vào cây mã, và mọi lần sửa code cũng phải đụng file dữ liệu.
- Đặt trong `results/` ⇒ **loại**: `results/` bị gitignore và bị dọn ⇒ ledger mất trắng, mất đúng thứ mà ledger giữ: **chuỗi thời gian**.
- Ghi một file duy nhất không luân chuyển ⇒ **loại**: file JSONL append-only không bao giờ xoá thì phình vô hạn.

**Rationale:** Nhu cầu "ledger phải tích luỹ" và nhu cầu "dữ liệu sinh ra không nên vào git" xung đột, và được giải quyết **bằng cơ chế chứ không bằng ý thức**: `.gitignore` giữ `/Evolve/*` + `!/Evolve/README.md`, và biến môi trường `BRAIN_EVOLVE_DIR` trỏ cả cây ra ngoài repo. Hệ quả bắt buộc phải nói với người vận hành: `git clean -fdx` xoá mọi thư mục gitignored kể cả `Evolve/` ⇒ ledger mất; **sao lưu ra ngoài repo bằng `BRAIN_EVOLVE_DIR` là cách duy nhất sạch**, và `Evolve/README.md` (file duy nhất được commit) ghi lại đúng điều đó.

**Impact on reported results:** Không có con số nào đổi. Nhưng nó quyết định **vòng đời dữ liệu của toàn bộ cơ chế học**, nên nó phải được chốt trước khi có ledger thật — chốt muộn thì ledger đầu tiên đã nằm sai chỗ.

**Sentiment:** 7 — quyết định về vòng đời dữ liệu, có hệ quả vận hành (mất dữ liệu khi `git clean`) mà reviewer sẽ hỏi.

**Tags:** feedback-loop, diary-tagging

## 2026-11-29T21:05:00Z | methodology | score: 7

**Decision:** **Ledger 100 000 dòng KHÔNG phải vấn đề về thời gian — nó là vấn đề về bộ nhớ.** Đo thật trên ledger 24 dòng thật nhân bản lên 100 000 dòng (238 MB, 2.4 KB/dòng):

| Cách tính điểm | Thời gian | RAM | Kết luận |
|---|---:|---:|---|
| `read_ledger_rows()` + `DatasetScores()` (code hiện tại) | 2.1 s | **1 486 MB** | ❌ vấn đề |
| 2 lượt streaming (đọc file 2 lần, không giữ row) | 2.0 s | **37 MB** | ✅ khả thi |

⇒ **Chi phí tuyến tính theo số dòng, không phải theo thời gian.** 2.1 s cho 100k dòng là **không đáng kể** so với thời gian chờ simulate của platform (một batch 10 alpha mất ~70–650 s). Cái giết người là **1.5 GB RAM** — và nó tệ hơn vì `ProcessPoolExecutor` **fork** 16 worker **sau** khi ledger đã nạp: fork copy-on-write nên RAM không nhân 16 lần, nhưng 1.5 GB × 16 tiến trình vẫn là áp lực lớn lên máy 32 GB.

**Alternatives considered:**
- **Giảm kích thước dòng (projection)** — bỏ `checks` (1 391 B, 61% dòng) và `categoryid`: 2 264 B → 314 B/dòng, 238 MB → 36 MB, RAM 1 486 → 368 MB. ❌ **không chọn**: `checks` là nguồn **sự thật của platform** về ngưỡng turnover (`HIGH_TURNOVER` = 0.4 ở IND, 0.7 ở region khác) — bỏ nó thì ledger mất khả năng tái tính ngưỡng nếu platform đổi. Và projection **không giải quyết gốc**: vẫn phải giữ 100k row trong RAM để tính.
- **Tính điểm incremental (1 lượt, cập nhật sum/n)** — ❌ vì baseline của ô **phụ thuộc vào arm đều**, tức là phải biết baseline trước khi biết residual. 2 lượt là bắt buộc, trừ khi giữ mọi reward trong RAM (vẫn 1.5 GB).
- **Cache điểm `npz`** (đã có trong §11.10) — ✅ hợp lý nhưng **chưa cần**: đọc lại ledger 100k dòng chỉ 2 s, và §8C.2 đã đo ghi `npz` 684 dòng = 1.23 ms. Cache chỉ đáng khi ledger vượt ~1 triệu dòng.
- **Tách ledger theo mode** — ❌ ledger chung một file là quyết định đã chốt (§11.9.1a); tách theo mode làm phức tạp rotation mà không giải quyết gốc.

**Rationale:** Vấn đề không nằm ở "100k dòng nhiều" — nó nằm ở **code giữ toàn bộ 100k row dưới dạng dict Python trong RAM**. Một dict row JSON đọc được tốn ~15 KB RAM (đo: 1 486 MB / 100k dòng), tức **~6.7×** kích thước file trên đĩa (238 MB). Chấm điểm chỉ cần **vài số thô theo ô và theo dataset**, không cần giữ row. Đọc 2 lượt và giữ:
- pass 1: reward của **chỉ arm đều** → trung bình mỗi ô bối cảnh (vài trăm ô);
- pass 2: residual mỗi alpha → `n`, `sum`, `sum2` theo `(datasetid, type)` và theo category (vài trăm mục).

RAM rơi từ 1 486 MB → 37 MB (40×) với **cùng thời gian** (2.0 s). Đã kiểm chứng **tương đương đúng** với `DatasetScores` hiện tại trên 100k dòng: baseline, `dataset_mean`, `category_mean` khớp trong 1e-12.

**Impact on reported results:** Chưa có con số nào đổi (cơ chế chưa bật). Nhưng nó **giải quyết một ràng buộc vận hành**: ledger có thể lớn tuỳ ý mà không phải đổi kiến trúc. **Chưa code** — quyết định này được chốt để khi nào user yêu cầu.

**Sentiment:** 7 — đo đạc cho thấy giả định "100k dòng là quá nhiều" **sai chỗ**: vấn đề là bộ nhớ, không phải thời gian; và cách sửa không đổi kết quả khoa học (đã kiểm chứng 1e-12).

**Tags:** evolve-ledger, feedback-loop, baseline, memory-footprint

## 2026-11-30T11:22:50Z | methodology | score: 8

**Decision:** **CSV thống kê là CHỈ MỤC DẪN XUẤT, không phải nguồn thay thế ledger.** Đặc tả: CSV ghi từ `Evolve/field_ledger_YYYY-MM.jsonl`, cập nhật mỗi khi ledger có alpha mới (real-time), mang **số liệu thô đủ để tính lại** — `(ô bối cảnh, dataset, type) → {n, sum_reward, sum_reward2}` cộng phần reward của arm đều — và **không** bị gitignore.

**Alternatives considered:**
- **CSV mang sẵn posterior (mean, var) của `(dataset, type)`** ⇒ **loại**: đó là **snapshot**, không phải cache. Mất khả năng tính lại khi thuật toán đổi (đổi reward, đổi cách ước lượng `tau²`), và mất phép kiểm định H₀ §11.12 #1 (cần reward của *từng* alpha arm đều, không phải tổng).
- **CSV thay hẳn ledger** ⇒ **loại**: mất 7 loại thông tin mà ledger giữ — `alpha_id`, `outcome`, `simulated_at`, `checks[]`, `fitness`/`turnover`/`margin`/`returns`/`drawdown`, `repeat_fields`, `fieldid`. Ledger là **nguồn sự thật**; CSV là **chỉ mục**.
- **CSV lưu `residual` thay vì reward thô** ⇒ **loại**: khi một alpha arm đều mới rơi vào ô, baseline của ô **đổi** ⇒ residual cũ của dataset đó **lỗi theo thời gian** (nửa cũ, nửa mới). Phải lưu reward thô theo ô và tính residual lúc đọc.
- **Ghi CSV sau mỗi alpha (real-time đúng nghĩa)** ⇒ **chấp nhận có điều kiện**, xem "Rủi ro vận hành" bên dưới.

**Rationale:** Bốn lý do khiến CSV **không thay** được ledger:

1. **Posterior là hàm của toàn bộ ledger, không phải của một dòng.** Một alpha mới làm thay đổi posterior của dataset *khác*, không chỉ dataset nó đọc. ⇒ "điểm luôn được cập nhật" **bắt buộc phải tính lại toàn bộ**, không thể cập nhật tăng dần trên từng dòng CSV.
2. **Baseline là hàm của arm đều trong ô.** Ô nào chưa có alpha arm đều nào đo được thì **không có baseline** (không điền 0 — 0 là một tuyên bố "ô này không đáng gì", khác hẳn "chưa biết"). Muốn tính lại ⇒ phải còn reward thô **và** biết alpha nào thuộc arm đều.
3. **"Trường fix" phải là (ô, dataset, type), không phải (dataset, type).** Vì `baseline` phụ thuộc ô mà `residual` phụ thuộc baseline. Gộp theo dataset ⇒ **không tính lại được** khi baseline đổi.
4. **Phép kiểm định H₀** (§11.12 #1) cần reward của *từng* alpha arm đều.

**Impact on reported results:** Chưa có con số nào đổi (cơ chế chưa đủ dữ liệu). Đặc tả mới: CSV là **chỉ mục dẫn xuất** được commit (nên tiến bộ của cơ chế review được), ledger vẫn là nguồn sự thật và vẫn gitignored.

**Sentiment:** 8 — đây là quyết định về **vòng đời dữ liệu** của toàn bộ cơ chế học, và nó chặn một sai lầm đắt: coi CSV là nguồn thay thế ledger rồi mất khả năng tính lại + mất phép kiểm định.

**Tags:** evolve-ledger, feedback-loop, baseline, reward-normalization

## 2026-11-30T11:22:50Z | methodology | score: 7

**Decision:** **Rủi ro vận hành của CSV real-time đo được (2026-11-30).** Bốn rủi ro, xếp theo mức độ:

| # | Rủi ro | Số đo | Mức |
|---|---|---|---|
| R1 | **Git phình nếu commit mỗi lần ghi** | 20 lần commit CSV 3.3 MB ⇒ `.git` **19 MB** (~0.95 MB/lần). 180 lần ghi/ngay × 365 = **65 700 lần/năm ⇒ ~61 GB `.git`/năm** | 🔴 **nghiêm trọng** |
| R2 | **Ghi lại toàn bộ CSV sau mỗi alpha** | ở 100k alpha (195 772 dòng, 12 MB): **464 ms/alpha** ⇒ 45 alpha/run = **20.9 s/run**, 4 run/ngày = **83.6 s/ngày** | 🟡 trung bình |
| R3 | **CSV không thay ledger** | mất 7 nhóm thông tin (`alpha_id`, `outcome`, `simulated_at`, `checks[]`, `fitness`/`turnover`/`margin`/`returns`/`drawdown`, `repeat_fields`, `fieldid`) | 🟢 đã xử lý bằng thiết kế |
| R4 | **Nhịp chạy có đủ thời gian không** | nhịp thật đo từ run 30/11: **36 s/alpha** ⇒ ghi CSV chiếm **~1%** thời gian chạy | 🟢 không sao |

**Alternatives considered:**
- **Ghi CSV mỗi alpha** (real-time đúng nghĩa) ⇒ **chấp nhận**: 464 ms/alpha là 1% nhịp chạy (R4), và 84 s/ngày là không đáng kể. Nhưng nó là **ghi lại toàn bộ**, không phải append ⇒ mỗi lần đều phải viết lại 12 MB.
- **Chỉ ghi CSV mỗi N alpha hoặc mỗi run** ⇒ rẻ hơn (1 lần/run = 0.44 s), nhưng mất ý nghĩa "real-time".
- **Ghi CSV kiểu append (một dòng mỗi quan sát mới)** ⇒ **loại**: phải **ghi lại toàn bộ** khi baseline đổi, vì điểm phụ thuộc toàn bộ tập quan sát (quyết định 2026-11-30T11:22:50Z).

**Rationale:** R1 là rủi ro **duy nhất** đáng ngăn, và nó **không nằm ở CSV** mà nằm ở **chính sách commit**. CSV là **chỉ mục dẫn xuất thay đổi theo thời gian** — commit nó mỗi lần ghi là commit **dữ liệu thô với tần suất cao**, đúng cái mà quyết định gitignore của ledger tránh. ⇒ Cần một quy tắc commit cho CSV, và quy tắc đó phải được chốt **trước khi** code, không phải sau.

**Impact on reported results:** Chưa có con số nào đổi. Nhưng R1 quyết định **chi phí vận hành dài hạn của repo**, và nó là lý do để tách câu hỏi "CSV có commit không" ra khỏi câu hỏi "CSV chứa gì".

**Sentiment:** 7 — biến một ý tưởng đúng (chỉ mục thống kê, real-time) thành con số có thể kiểm chứng, và phát hiện ra một rủi ro (61 GB `.git`/năm) hoàn toàn không liên quan tới kích thước ledger mà user đang lo.

**Tags:** evolve-ledger, feedback-loop, selection-bias

## 2026-11-30T11:42:31Z | methodology | score: 8

**Decision:** **CSV thống kê có khoá `(region, delay, category, dataset)` — KHÔNG có ô bối cảnh trong khoá.** Đo trên catalog thật: 17 (region,delay) × 183 (dataset,category) = **6 222 dòng**, **213 KB**. Đây là câu trả lời cho "tại sao CSV lại phình to": **nó không phình** — ước lượng 61 GB `.git`/năm trước đó của tôi là sai, vì tôi đã đo với khoá **sai** (có ô bối cảnh ⇒ 195 772 dòng thay vì 6 222). Sai lệch **31×** về số dòng, **7572×** về dung lượng git.

**Alternatives considered:**
- **Khoá có ô bối cảnh** `(mode, region, delay, neutralization, decay) × dataset` ⇒ **loại**: 195 772 dòng @100k alpha, 12 MB, 464 ms/alpha khi ghi lại toàn bộ. Lý do bỏ không phải kích thước mà là **ý nghĩa**: xem "Vấn đề khoá" bên dưới.
- **CSV mang sẵn posterior (mean, var)** ⇒ **loại** (đã ghi 2026-11-30T11:22:50Z): mất khả năng tính lại + mất phép kiểm định H₀.

**Rationale — vấn đề khoá (đây là phần khó nhất):**

1. **Baseline vẫn phải theo ô bối cảnh**, vì §8B.9.1 (đo 2026-11-29T15:25:46Z) chứng minh baseline tính trên mẫu đã chọn lọc lệch mẫu đều tới +1.04…+1.78 và posterior **không hồi phục được**. ⇒ Baseline là **hằng số ứng viên** (chi tiết ở "Rủi ro A" bên dưới), **không** phải một cột của CSV.
2. **Nếu bỏ ô khỏi khoá điểm, thì phần dư phải được tính theo ô ở lúc đọc** ⇒ CSV phải giữ **reward thô theo ô**, không phải reward theo khoá điểm. Nếu không, phần dư của dataset trong ô A bị tính nhầm sang ô B.
3. **Mode là một chiều của khoá** (spec §6 #6: mô hình tách theo mode, ledger chung một file). Bỏ mode ⇒ hai mode dùng chung baseline ⇒ vi phạm chính spec.
4. **"Fixed" trong webmail = không có biến ngẫu nhiên ở chiều đó** ⇒ điểm của chiều đó **không đổi** giữa các run, nên **không cần cập nhật**. Điều này **đúng** với ý tưởng của operator: chỗ set cố định thì không cần ghi lại.
   - Nhưng: **`region` không bao giờ "fixed"** — region là chiều bốc ngẫu nhiên trong run `regular` ⇒ điểm của region **luôn** phải cập nhật. "Normal" (chuẩn hoá để so sánh giữa các region) là **hằng số ứng viên** đi kèm, không phải một cột riêng.

**Impact on reported results:** Chưa có con số nào đổi (cơ chế chưa đủ dữ liệu: ledger 24 alpha, mọi posterior mean = 0). Nhưng nó **sửa một ước lượng sai đã ghi vào diary** (61 GB/năm → **8 MB/năm**) và nó **chốt khoá** của CSV — điều mọi thứ khác phụ thuộc.

**Sentiment:** 8 — một ước lượng của tôi sai 7572× và người dùng bắt được bằng lập luận đúng; bài học là **đo bằng khoá thật**, không bằng khoá giả định.

**Tags:** evolve-ledger, feedback-loop, baseline, scope-as-filter

## 2026-11-30T11:42:31Z | methodology | score: 7

**Decision:** **Rủi ro còn lại của mô hình CSV theo khoá (region, delay, category, dataset)** — ba rủi ro thật, mỗi cái có một cách xử lý đã đề xuất:

| # | Rủi ro | Vì sao | Cách xử lý |
|---|---|---|---|
| **A** | **Baseline cần ô bối cảnh nhưng khoá không có ô** | baseline phải theo `(mode, region, delay, neutralization, decay)` (§8B.9.1), còn khoá điểm không có ô ⇒ phải giữ **reward thô theo ô** ở đâu đó | **CSV thứ hai**: `(mode, region, delay, neutralization, decay) → {n_uniform, sum_reward_uniform}`. Nhỏ (ô bối cảnh ~vài nghìn dòng), và là thứ **duy nhất** phải cập nhật thật sự, vì baseline đổi mỗi khi có alpha arm đều mới |
| **B** | **"Điểm" phải cập nhật cả khi alpha chỉ đọc dataset đã biết** | một alpha mới làm đổi posterior của dataset **khác** (posterior là hàm của toàn bộ tập quan sát) ⇒ không thể cập nhật tăng dần từng dòng | ghi lại **toàn bộ** CSV mỗi lần. Ở khoá này: 6 222 dòng = **~5 ms** (đo) ⇒ **không phải vấn đề** (so với 464 ms ở mô hình khoá sai) |
| **C** | **Region có "normal" không cập nhật** | nếu "normal" là hằng số chuẩn hoá theo region để so sánh giữa các region, nó **phải** cập nhật khi reward của region đổi | `normal` là **hằng số ứng viên** theo region, tính từ CSV thứ nhất; không phải cột riêng |

**Alternatives considered:**
- **Gộp cả hai vào một CSV** ⇒ **loại**: hai tầng có **vòng đời khác nhau** (điểm theo dataset bão hoà nhanh; baseline theo ô chỉ đổi khi có arm đều mới) ⇒ hai file, hai nhịp cập nhật, hai quy tắc git.
- **Bỏ ô bối cảnh khỏi baseline (chỉ theo region, delay)** ⇒ **loại**: nó phá đúng điều kiện tiên quyết đã đo ở §8B.9.1 — baseline lệch +1.04…+1.78 và posterior không hồi phục được.

**Rationale:** Rủi ro **B** — cái tôi tưởng là vấn đề lớn nhất — **biến mất** khi dùng khoá đúng. Rủi ro **A** là cái thật, và nó **giải quyết được** bằng một file thứ hai nhỏ. Đây là điểm quan trọng: **vấn đề không phải "CSV phình", mà là "CSV phải giữ đủ để tính lại được"** — và hai file vẫn giữ được cả hai, với tổng dung lượng ~250 KB.

**Impact on reported results:** Chưa có con số nào đổi. Nhưng nó xác định **cấu trúc file** của cơ chế học — 2 file, 2 nhịp cập nhật.

**Sentiment:** 7 — red-team tìm ra rủi ro thật, nhưng **rủi ro lớn nhất hoá ra là hệ quả của ước lượng sai**, không phải của thiết kế.

**Tags:** evolve-ledger, feedback-loop, baseline, uniform-probe

## 2026-11-30T16:30:49Z | methodology | score: 8

**Decision:** **Kiến trúc 6 tầng cho CSV cache của WeightTable** — mỗi tầng một bảng phân phối phẳng, khoá = tiền tố đầy đủ của đường đi region -> delay -> universe -> category -> subcategory -> dataset -> field.

**Alternatives considered:**
- Khoá dataset cắt ở `(region, delay)` (1 161 dòng) thay vì đầy đủ (3 448 dòng) => **loại**: lỗi **nhận dạng**, không phải lỗi kích thước. Tầng universe và tầng dataset sẽ giành nhau credit vì cả hai cùng nhận residual.
- Gộp 46 dataset id mang ca matrix va vector => **loai**, khoá phai co `type`.
- Cham diem o tang 7 (field) => **loai**, phan phoi deu trong dataset (field da deu la nen).

**Rationale:** Do lai tren `cache/` (41 scope, 2 archive): region 11 dong, (region,delay) 17 dong, (region,delay,universe) 41 dong, (scope,category) 444 dong, (scope,category,subcategory) 965 dong, (scope,category,subcategory,dataset,type) **3 448 dong** — tong **4 926 dong**. `category` va `subcategory` deu la **ham cua (dataset, type)** (0/1 161 truong hop >1) nen tang 4 va 5 khong thua thong tin, chi la cach gom. Tap dataset **khac nhau** giua cac universe cung mot (region,delay): USA D0 88 vs 89, ASI 89 vs 97.

**Impact on reported results:** Chua co con so nao doi. Nhung no chot khoa va so dong cua toan bo co che hoc.

**Sentiment:** 8 — khoa day du (3 448 dong) la lua chon co ly do nhan dang, khong phai do dung luong.

**Tags:** evolve-ledger, feedback-loop, scope-as-filter

## 2026-11-30T16:30:49Z | methodology | score: 8

**Decision:** **Baseline phai giu, va co 3 co che chong drift** cho mo hinh moi.

**Alternatives considered:**
- Bo baseline (A) => muc tieu thanh **toi uu ky vong**, khong con la attribution; `UNIFORM_ARM_PROBABILITY = 0.10` mat ly do ton tai.
- Baseline tinh online tu `weight.csv` (B) => giu y nghia attribution, **khong can arm deu** nua.

**Rationale:** Ly do baseline ton tai **da doi**: no khong phai de so sanh dataset voi nhau, ma la **co che duy nhat xu ly cac tang bi "dong bang"**. O `theme`/`theme-regular`, region bi fix trong webmail va delay bi fix 0.5/0.5 => hieu ung cell (D0 de hon nhieu: nguong 2.69 vs 1.58) **khong duoc mo hinh hoa** => no nam trong diem cua tang duoi. Bo baseline o `theme` la de confound chay xuong.

Ba co che chong drift cua B: **(a)** discount theo thoi gian `gamma^t` — bat buoc, da do `per-time 0.519` vs `per-obs 0.427`, nhung gamma=0.99 chi giup khi drift >= 1.5 sigma, va **hai** khi khong drift (t=+11.1, thua 16/16); **(b)** CUSUM chi danh dau, `h=10` (h=5 -> 279 bao dong sai/16x250 luot); **(c)** baseline sach.

**Phat hien moi ve (c):** baseline cua B khong trôi theo mau da chon loc (vi no tinh tren *toan bo* ung vien cua node, ke ca chua tung duoc draw) — nhung no **lech ve 0 theo muc cam ket**: co che tap trung cang nhieu, so ung vien chua draw cang nhieu va giu diem 0 => baseline bi co lai => residual cua dataset tot **tang len** => co che **tu cung co**. Neu su that drift xuong, baseline bi co se **che giau** viec drift va CUSUM bao dong muon hon. => **B khong the thay the duoc (a)**; discount la co che bat buoc.

**Impact on reported results:** Chua co con so nao doi. Nhung no chot: co baseline, va discount `gamma` la tham so bat buoc can chon khi co du lieu.

**Sentiment:** 8 — phat hien co che **tu cung co** cua baseline online, va lam ro ly do baseline ton tai (xu ly tang dong bang, khong phai so sanh dataset).

**Tags:** evolve-ledger, baseline, drift, discount, selection-bias

## 2026-11-30T16:30:49Z | methodology | score: 9

**Decision:** **Phong thuc do cua rieng toi (2026-11-30) khong tai tao duoc phat hien cua §8B.9.1** — va ly do khong phai la sai so nho, ma la **dung setup khac**. Cai nay quan trong cho luachon cua co che, nen phai ghi lai day day truoc khi quyet dinh bo arm deu hay giu no.

**Setup §8B.9 (trong tai lieu):** 3 group, 18 dataset, 6 category, sigma = 1.0, 250 run, **drift xay ra o run 150**, 16 seed. Bai do: trung binh mau **chon loc** lech trung binh mau **deu** cua cung group **+1.04…+1.78**.

**Setup cua toi (2026-11-30):** 1 group = 1 cell, K = 18, T = 400, drift = 5/18 dataset tang 1.5 sigma tai t = T/2, 16 seed, co `DRAW_FLOOR = 0.05` va arm deu 10% (coi loi chon ngau nhien truoc khi chon ung vien, dung nhu `draw_arm` chay truoc `draw_fields`).

**Ket qua do duoc (sau drift, so voi trung binh nhom hien tai):**

| Baseline | bias cua baseline | bias cua posterior cua 5 dataset bi drift | regret |
|---|---:|---:|---:|
| `observed` (trung binh mau da chon loc) | −0.333 | −0.913 | 1.4187 |
| `all` (trung binh **tat ca** ung vien, chua draw giu 0) | −0.324 | −0.920 | 1.4219 |
| `probe` (trung binh reward cua alpha arm deu) | −0.288 | −0.953 | 1.4161 |

**Alternatives considered:**
- **B (bo arm deu, baseline online tren tat ca ung vien)** ⇒ **chua duoc chung minh la sach**. Do duoc: `all` khac `observed` **0.009** (bias) va **0.007** (posterior) — **khong phai khoang cach co y nghia**. Ha no khong lam baseline "sach hon".
- **Giu arm deu** ⇒ chua bi loai bo boi phep thu nay.

**Rationale — phat hien ve LY DO, va no lam doi ket luan cua toi:**

1. **Co mot loi trong phong thuc cua toi, va no quyet dinh ket luan.** Ban do dau cua toi **keo drift o cap CELL** (muc cua ca nhom tang 1.5) thay vi **drift het tren o 5/18 dataset** cua §8B.9. Khi drift o cap cell, **residual cua moi dataset khong doi** khi baseline doi ⇒ **chon baseline nao cung khong giup** ⇒ do khong phan biet duoc giua ba uoc luong. Do la ly do cac ban do sau deu ra "khong khac nhau".
2. **Khi drift het tren (setup §8B.9), phat hien §8B.9.1 van khong tai tao duoc**: `observed` va `probe` cho posterior bias gan nhau (−0.913 vs −0.953) va **ca hai deu sai ~0.9** so voi su that. ⇒ **Trong setup nay, arm deu KHONG cứu duoc posterior.**
3. **Cái sai cua toi la o DONG DIEM**: §8B.9.1 do **trung binh reward cua cac alpha chon loc** (reward cua alpha, khong phai trung binh diem cua dataset) lech **+1.04…+1.78** so voi trung binh mau deu. Do la **hieu ung chon loc**: mot mau da chon loc co **gia tri trung binh cao hon** mot mau deu, vi no uu tien phan tu tot. Con **diem cua tung dataset** (mean cua chinh no) thi **khong** co hieu ung chon loc nhu vay — no chi lech khi mau cua dataset **nho**.
   ⇒ **Khac biet goc** giua hai bai do: mau **cap alpha** (co chon loc) vs mau **cap dataset** (co chon loc it hon). Bai do cua toi do cap dataset ⇒ **it nhiem hon** ⇒ ket luan cua toi (baseline it quan trong) va ket luan cua tai lieu (baseline rat quan trong) **khong phai do cung mot hieu ung**, va **khong truc tiep bac bo**.
4. **Hieu ung "tu cung co" ma toi do duoc o ban truoc: sai.** Ban do do baseline "bi co ve 0 theo muc cam ket", nhung do la artefact cua **dung drift cap cell**. O setup het tren, `all` va `observed` giong nhau ⇒ **khong co co che tu cung co do do**.

**Impact on reported results:** Chua co con so nao cua he thong doi. Nhung no **lam doi quyet dinh dang chot**: khong duoc dung co do cua rieng toi de **bo arm deu** — luachon do phai duoc chung minh bang mot phong thuc **bieu dien dung mau cap alpha** (chon loc o cap alpha), hoac bang phep thu tren ledger that cua he thong moi.

**Sentiment:** 9 — phong thuc cua toi sai ve setup, phat hien ra tu phia doi, va ket luan "baseline it quan trong" cua toi **bi rut lai**. Ghi lai de khong dung nham mot ket luan da sai lam co so.

**Tags:** baseline, selection-bias, drift, simulator, null-control, evolve-ledger

## 2026-12-01T02:47:19Z | methodology | score: 8

**Decision:** Khoá baseline của cơ chế học giữ **5 thành phần** `(mode, region, delay, neutralization, decay)` — giữ nguyên khi đo trên dữ liệu thật cho thấy nó quá thưa, và chấp nhận rằng ô chưa có baseline sẽ được bổ khuyết dần theo thời gian.

**Alternatives considered:**
- `(region, delay)` — 17 ô, sau 500 alpha chỉ ~0.8 ô thiếu baseline (4.5%/ô). Bị loại: gộp 11 neutralization và 21 giá trị decay vào cùng một trung bình, tức là confound mạnh giữa cấu hình đo và dữ liệu.
- `(region)` — 11 ô, chắc chắn nhất. Bị loại: gộp D0 với D1, nên độ trôi của chính thị trường thành nhiễu của ô.
- `(region, delay, neutralization)` — 84 ô, ~45 ô thiếu baseline sau 500 alpha (53%/ô). Bị loại: thêm một bậc confound (neutralization) mà bỏ được bậc khác (decay), trong khi decay là bậc biến thiên liên tục khó nhất để gom.

**Rationale:** Quyết định cuối cùng là một câu hỏi về **thời gian**, không phải về kích thước mẫu của một lần chạy: cơ chế được thiết kế để chạy nhiều tháng, nên ô thiếu baseline hôm nay là ô sẽ có baseline sau này. Việc giữ khoá 5 thành phần giữ được tính đúng của ô; việc dùng khoá nhỏ hơn để "lấp ô ngay" sẽ nhét nhiễu vào đúng chỗ cần độ sạch nhất.

**Impact on reported results:** Mọi alpha rơi vào ô chưa có baseline **không dạy gì cho cache** (residual của nó không comparable với alpha khác trong cùng ô) — nó vẫn nằm trong ledger, nhưng không vào mô hình. Sau 500 alpha, khoá 5 thành phần để lại ~70/112 ô chưa có baseline; con số này là giới hạn thực tế của cơ chế ở quy mô 1 lần chạy, không phải lỗi. Báo cáo phải nói rõ tỉ lệ alpha thực sự dạy được cơ chế, không chỉ tổng số alpha.

**Sentiment:** 8 — ảnh hưởng trực tiếp tới số được báo cáo; quyết định bảo vệ tính đúng của ô, đổi lại là chấp nhận độ trễ của cơ chế.

**Tags:** baseline, selection-bias, evolve-ledger, weight-cache

## 2026-12-01T03:19:11Z | methodology | score: 7

**Decision:** Khoá cache 6 tầng dùng **đường dẫn đầy đủ** `(region, delay, universe, category, subcategory, dataset, type)` cho từng tầng, và mỗi tầng là một phân phối riêng đọc trong ngữ cảnh của các tầng cha.

**Alternatives considered:**
- Khoá phẳng toàn cục (chỉ `datasetid`): loại vì 46/270 dataset id mang CẢ MATRIX và VECTOR, và tập dataset khác nhau giữa các universe của cùng một (region, delay) — đo được 89 vs 97 ở ASI, 88 vs 89 ở USA delay 0. Một trung bình chung sẽ trộn hai bản chất dữ liệu.
- Khoá gồm luôn `decay`/`neutralization`: loại vì biến liên tục, mỗi giá trị gần như là một ô riêng → không còn đo được.

**Rationale:** Khoá đầy đủ làm ô của một tầng **đọc được trong ngữ cảnh**: điểm của một dataset trong `USA/1/TOP3000` là điểm của nó *trong scope đó*, không phải trên toàn thế giới. Cơ chế cần điều đó vì mục tiêu của nó là chọn dữ liệu tốt **cho scope đang chạy**, không phải dữ liệu tốt nhất nói chung.

**Impact on reported results:** Kích thước file cache là hàm của số tầng đã đo, không phải số alpha. Mỗi alpha chạm tối đa 3 dataset → 3 dòng dataset + 3 subcategory + 3 category + 1 universe + 1 delay + 1 region. Sau 500 alpha: ~4 500 dòng, ~200 KB. Viết lại toàn bộ mỗi alpha đo được 3.9 ms — không đáng kể so với thời gian simulate.

**Sentiment:** 7 — ảnh hưởng tới cách đọc kết quả của cơ chế; quyết định bảo vệ tính đúng của ô nhưng làm cache phình theo số tầng.

**Tags:** weight-cache, evolve-ledger, baseline


## 2026-12-01T16:53:45Z | methodology | score: 7

**Decision:** Ghi nhận ba hạn chế đo được của cơ chế học sau khi run 2026-12-01 dừng ở 154/250 alpha, và **không** sửa gì trong phiên này.

**Số liệu đo được (run 2026-12-01, ledger `Evolve/field_ledger_2026-12.jsonl`):**
- 145 alpha trong ledger (131 weighted + 14 uniform); cộng ledger 11/2026 (24 dòng) = 169 dòng.
- 162 ô bối cảnh 5 thành phần `(mode, region, delay, neutralization, decay)`.
- Arm uniform 10% chạm 16 ô, **mỗi ô đúng 1 uniform** ⇒ mỗi baseline dựa trên **một** mẫu.
- Weighted alpha rơi vào ô đã có baseline: **1 / 153 = 0.65%**.

**Alternatives considered:**
- Rút khoá baseline xuống `(region, delay)` (17 nhóm): tỉ lệ học được nhảy 0.65% → 67.2%, nhưng gộp 11 neutralization × 21 decay vào một trung bình ⇒ đo sai cái cơ chế cần đo. **Chưa đổi** — user chốt giữ khoá 5 thành phần, "năm tháng sẽ bổ khuyết dần".
- Tăng tỉ lệ arm uniform lên 30–50%: rẻ hơn theo alpha nhưng đổi quyết định §11.12 #8. **Chưa đổi.**
- Chiến lược chạy nhiều đợt ngắn thay vì một run dài: chưa đề xuất trong phiên này.

**Rationale (mô phỏng coupon-collector trên 139 ô, uniform phân bố đều):**
| Tổng alpha | Ô có baseline | Ô ≥5 uniform |
|---|---|---|
| 500 | 30.3% | 0.0% |
| 1 000 | 51.3% | 0.1% |
| 2 000 | 76.4% | 1.5% |
| 5 000 | 97.2% | 29.3% |

Tốc độ đo được của run 2026-12-01: **38.4 alpha/h** (145 alpha / 3.78 h) ⇒ 5 000 alpha cần **~5.4 ngày** sim liên tục.

**Impact on reported results:** Không có con số tài chính nào đổi. Nhưng **mọi kết luận về "cơ chế đã học được gì" trên ledger 2026-12-01 là không đọc được** — 0.65% alpha có residual. Số alpha, số submit, Sharpe/Fitness đều không đổi.

**Sentiment:** 7 — đo được, tái lập được, và thay đổi cách đọc kết quả của cơ chế.

**Tags:** evolve-ledger, uniform-probe, baseline

## 2026-12-01T16:53:45Z | methodology | score: 6

**Decision:** Ghi nhận giới hạn kiến trúc của `SessionWatchdog` — một run **overnight** không thể sống sót với persona bắt buộc, và đây **không phải bug mail**.

**Sự kiện (run 2026-12-01):** run bắt đầu 06:14 với token còn 14 180 s ⇒ token chết ~10:11. Watchdog renew đúng lúc (link #1 lúc 10:03, `inq_AUAgjsUZttEGyT12VoYYXCR6EVKcNS`, `Login đã dùng hôm nay: 1/15`), nhưng **không ai bấm** link. Link #1 chết sau 240 s, link #2 (10:07) chết, token chết, guard thử login cuối (link #3, 10:15) cũng không ai bấm ⇒ `persona_timeout` lúc 10:19.

**Bằng chứng loại trừ giả thuyết "mail hỏng":** mail persona lúc 10:03:33 và 10:15:23 **đã nằm trong hộp thư** (đọc trực tiếp qua IMAP, subject `Re: BRAIN RUN`, đúng thread, đúng body template). Cơ chế watcher/mailer hoạt động đúng như thiết kế.

**Alternatives considered:**
- Tăng `SESSION_RENEW_WINDOW_SECONDS` (hiện = `2 × PERSONA_TIMEOUT_SECONDS` = 480 s): tạo nhiều link hơn, nhưng **link chỉ sống 240 s** nên link sau vẫn chết trước khi người vận hành kịp bấm. Không giải quyết gốc rễ.
- Chạy run theo đợt ngắn (3–4 h) để mỗi đợt nằm gọn trong một vòng renew: hợp lý, **chưa đề xuất** (user bảo dừng).

**Rationale:** Cửa sổ 480 s được thiết kế cho người vận hành **đang nhìn màn hình**. Với người vận hành không có mặt (ngủ, offline), toàn bộ chu kỳ renew vô nghĩa ⇒ với `LOGIN_DAILY_LIMIT = 15` và persona bắt buộc, **mọi run dài hơn 1 vòng đều cần người bấm**. Đây là giới hạn của thiết kế, không phải lỗi gõ.

**Impact on reported results:** Run 2026-12-01 dừng ở 154/250 ⇒ không có kết quả của batch đó. Số liệu của các run trước **không đổi**.

**Sentiment:** 6 — giới hạn kiến trúc đã được đo và đặt tên, chưa có quyết định sửa.

**Tags:** baseline

## 2026-12-01T18:35:32Z | methodology | score: 8

**Decision:** Baseline của ô bối cảnh **dùng ô cha khi ô con thiếu mẫu arm đều**, và pool arm đều **không đóng băng** trong run (alpha đều của chính run được thêm vào khi đo được).

**Alternatives considered:**
- Giữ pool đóng băng (chỉ ledger quá khứ): phần dư của hai alpha cùng run luôn so sánh được, nhưng ô nào chưa có mẫu đều thì **cả run đó không dạy được gì** ⇒ `weights.csv` không bao giờ được ghi ⇒ cơ chế chỉ học từ run thứ hai. **Loại.**
- Hạ khoá ô xuống `(region, delay)`: học được 67.2% thay vì 0.65%, nhưng phá vỡ khoá 5 thành phần mà operator đã chốt (§11.6.1), và trộn `neutralization`/`decay` vào cùng một trung bình. **Loại** — thay vào đó dùng ô cha, vẫn giữ `mode` và `region` ở mọi cấp.
- Điền 0 cho ô không có baseline: 0 là một tuyên bố "ô này không đáng gì", khác hẳn "chưa biết". **Loại** (giữ nguyên từ §11.14).

**Rationale:** Ô bối cảnh 5 thành phần có **5 082 ô lý thuyết**; trên ledger thật 169 dòng chỉ **14/136** alpha có ô khớp đúng — tức cơ chế học được 0.65%. Chuỗi ô cha `(mode, region, delay, neutralization, decay)` → `(mode, region, delay, neutralization)` → `(mode, region, delay)` → `(mode, region)` phủ **101/136** (74%). Mode và region **không bao giờ bị bỏ**: baseline trộn hai thị trường không nói gì về dữ liệu của thị trường nào. Ô nào cả chuỗi đều không có mẫu thì alpha đó không dạy gì — phần dư của nó không so sánh được.

**Giá của pool online:** phần dư của một alpha phụ thuộc **lúc** nó được đo — alpha đo trước mẫu đều đầu tiên của ô không có gì để so. Cái giá này nhỏ hơn cái giá của pool đóng băng (cơ chế không học gì cho tới run thứ hai).

**Impact on reported results:** Không có con số tài chính nào đổi. Nhưng **mọi kết luận "cơ chế học được gì" trên ledger 2026-11/12 trước đây là không đọc được** — 0.65% alpha có residual. Sau khi sửa: 74% alpha có residual, cache dựng lại có **474 dòng / 6 tầng / 52 KB** từ 169 dòng ledger. Số alpha, số submit, Sharpe/Fitness đều không đổi.

**Hệ quả phải nói rõ khi báo cáo:** cache học ở **mức tầng** (một quan sát có reward khác 0 là đủ), còn baseline học ở **mức ô bối cảnh** (cần một mẫu arm đều trong ô, hoặc trong ô cha). Hai thang đo khác nhau.

**Sentiment:** 8 — thay đổi hành vi của toàn bộ cơ chế học, và là điều kiện tiên quyết đã viết trong đặc tả mà code chưa có.

**Tags:** evolve-ledger, weight-cache, baseline, uniform-probe

## 2026-12-02T02:24:53Z | methodology | score: 8 | tag: chn-reward-sign

**Decision:** Reward của alpha ở **CHN giữ dấu** của sharpe (`r = min(sharpe, 10)`), mọi region khác giữ nguyên `r = min(|sharpe|, 10)`. Region nào giữ dấu khai báo ở `const.SIGNED_REWARD_REGIONS` — hiện chỉ có `"CHN"`.

**Alternatives considered:**
- Giữ `|sharpe|` cho **mọi** region: bỏ — đo trên ledger 2026-12-02 cho thấy EUR tụt từ +0.221 xuống −0.508 và IND từ +0.028 xuống −0.566, đồng thời spread xác suất nới rộng từ 1.48× lên 2.10×. Thay đổi số của mọi region, vượt quá phạm vi yêu cầu.
- Chuẩn hoá theo sd của region (`r = sharpe / sd(sharpe|region)`): đo, cho CHN 0.081 (rơi đúng chỗ cần) nhưng spread nới rộng tới **5.93×** — cơ chế phân bổ dồn quá mạnh. Chưa chọn; sd phải đo trên ledger và cập nhật theo run, tức là thêm một đại lượng phải ước lượng.
- Đo cặp `expr` / `reverse(expr)` thật trên platform CHN để kiểm chứng "đảo dấu không giúp": **người dùng chọn không làm** ⇒ giả định đó vẫn là **suy luận từ cấu trúc thị trường**, chưa phải bằng chứng trực tiếp. Ghi rõ trong doc.

**Rationale:** Ở A-share, short bị hạn chế và bất đối xứng (T+1, giới hạn giá ±10/20%, chi phí vay 8–10%/năm, số cổ phiếu cho vay có hạn) ⇒ **đảo dấu một alpha thua ở CHN vẫn thua**, nên `|sharpe|` ở đó không phải "độ mạnh tín hiệu" mà là "mức độ lệch". **Platform đồng ý**: check `LOW_SHARPE` trong `is.checks[]` của alpha CHN so sánh **sharpe có dấu** với limit (2.07 d1 / 3.49 d0) và alpha sharpe âm là FAIL — tức chính BRAIN cũng coi alpha thua là thua, không phải là "tín hiệu mạnh đảo dấu lại được".

Cơ chế lỗi đo được: 14/16 alpha CHN có sharpe âm; 4 alpha arm đều của CHN đều âm (−1.82, −0.67, −3.69, −0.74) ⇒ dưới `|sharpe|`, baseline ô CHN = **+1.08** và **12 alpha thua vẫn mang credit dương +4.42 tổng cộng** (mọi region khác: credit của alpha âm ≈ 0). Với sharpe có dấu, baseline = **−1.08** và credit đó triệt tiêu.

Đo trên ledger thật (169 alpha, rebuild cache): CHN `sum_reward` +3.74 → **−2.94**; P(bốc CHN) 0.110 (cao nhất) → **0.071** (thấp nhất).

**Impact on reported results:** `Evolve/weights.csv` **đã rebuild** từ ledger ⇒ dòng `region,CHN` đổi từ `n=13, sum_reward=+3.743` sang `sum_reward=−2.943`; `sum_reward2` của CHN đổi 9.884 → 11.607. Mọi dòng khác **không đổi** (region khác không nằm trong `SIGNED_REWARD_REGIONS`). Số alpha, số submit, Sharpe/Fitness đều không đổi. **Lưu ý**: `sum_reward` của CHN trong file cũ và file mới **không đọc được bằng cùng một bộ quy tắc** — đây là thay đổi định nghĩa reward, không phải sửa số học thuần.

**Giới hạn phải nói rõ:** đây là **luật riêng cho một region** đặt từ đặc tính cấu trúc thị trường, chưa được kiểm định trực tiếp trên platform. Hướng tổng quát (signed cho mọi region) đã đo và để ngỏ. Ngoài ra, ở CHN **không có cặp alpha đảo dấu nào** trong archive (169 expression, 0 cặp) nên cơ chế chưa từng được đo với reward có dấu ở thị trường này.

**Sentiment:** 8 — sửa được một lỗi có dấu hiệu "credit cho alpha thua" ở đúng thị trường mà platform cũng đánh FAIL, và số đo trước/sau ghi lại được trên ledger thật.

**Tags:** evolve-ledger, weight-cache, reward, chn, market-structure

## 2026-12-02T06:36:50Z | methodology | score: 8

**Decision:** **Không sửa** cơ chế residual của `evolve` sau khi audit 4 tổ hợp liên quan CHN trên ledger 169 dòng. Giữ nguyên `reward = |sharpe|` cho region thường và `reward = sharpe` (có dấu) cho CHN; **không** dịch reward của CHN sang không âm.

**Alternatives considered:**
- **Dịch reward của vùng giữ dấu sang không âm** (`reward = sharpe + OFFSET`, `OFFSET = REWARD_SHARPE_CAP + 1`): **đã thử, đo được, rồi bỏ**. Offset là hằng số ⇒ nó dịch reward của **mọi** alpha CHN **và** baseline của ô cha CHN **cùng một lượng** ⇒ **triệt tiêu trong phép trừ**: **0/101 alpha** đổi residual, thứ hạng region không đổi (CHN vẫn #8). Chỉ làm `baseline` của CHN đổi từ −1.08 sang +9.92 mà **không đổi một quyết định nào** của cơ chế.
- Chuẩn hoá z-score theo region (`residual / sd(residual|region)`): đã đo ở entry trước, spread xác suất nới rộng 5.93× — cơ chế dồn quá mạnh. Không chọn.
- Sửa `baseline_cells` để không giữ `region` trong key: **không** — làm mất khả năng so sánh trong phạm vi region, và 94.3% ô hiện tại chỉ chứa 1 alpha nên fallback về ô cha rộng hơn sẽ trộn hai thị trường.

**Rationale:** Audit 4 tổ hợp liên quan CHN: (1) `reward` giữ dấu — `scoring.py:reward_of`; (2) `baseline` âm của ô cha CHN — `scoring.py:baseline_cells` giữ `mode`+`region` ở **mọi** bậc nên **mọi tầng** của `weights.csv` (region → delay → universe → category → subcategory → dataset) dùng chung baseline −1.08; (3) ngưỡng gate CHN 3.49/2.07 — `constants.py:MODE_SHARPE_THRESHOLDS_BY_REGION`; (4) `MAX_TRADE_BY_REGION["CHN"]="OFF"` — `expression_builder.py`. Tổ hợp 3 và 4 **đúng theo platform**, giữ nguyên.

**Phát hiện quan trọng — "CHN cao" ở run 2026-12-02 là nhiễu mẫu nhỏ, không phải lỗi hệ thống:** trên 169 dòng, mean residual của CHN là **−0.2264, thứ hạng #8/9** (thấp nhất); dataset CHN tốt nhất `shortinterest5` (+0.30), tệ nhất `other561/VECTOR` (−1.63); **không** dataset CHN nào nằm trong top-15 toàn cục. Run hôm nay có **4 mẫu đều của CHN** ⇒ xác suất draw rất dễ bị đẩy lên.

**Phát hiện thứ hai — baseline âm KHÔNG phải lỗi:** 26/169 alpha có sharpe âm nhưng residual dương (ASI 5, EUR 5, GLB 5, CHN 4, IND 3, AMR 2, USA 2). Đây là **cơ chế đúng**: residual đo *"alpha này tốt hơn trung bình ô cha tới mức nào"*, nên alpha âm nhưng **ít âm hơn** trung bình thì residual dương — đúng. Baseline âm của CHN là trung bình **đúng** của ô cha CHN. Entry 2026-12-02 trước đó gọi đây là "credit cho alpha thua" ⇒ **sai**, và audit này đính chính nó.

**Impact on reported results:** **Không có.** Code trả về nguyên trạng (`git diff` rỗng cho `scoring.py`, `constants.py`, `tests/test_evolve_ledger.py` — thay đổi thử nghiệm đã thu hồi sạch). 44/44 test `tests/test_evolve_ledger.py` pass. Số của mọi báo cáo giữ nguyên.

**Giới hạn phải nói rõ:** còn một câu hỏi **chưa trả lời**: `|sharpe|` ở region thường có cho alpha thua credit dương hay không — ở USA có 2 alpha âm mang residual dương, ASI có 5. Nếu muốn "alpha thua phải bị phạt" ở **mọi** region thì cần đổi luật reward cho tất cả, đó là thay đổi khác hẳn và **chưa được yêu cầu**. Cũng chưa đo được: ở CHN có 4 mẫu đều — quá ít để kết luận về thứ hạng region ở thị trường này.

**Sentiment:** 8 — chặn được một sửa đổi sai (offset triệt tiêu trong phép trừ) và đính chính một nhận định sai trong diary về "credit cho alpha thua"; kèm cảnh báo rằng cơ chế **đã đúng** và thứ hạng CHN thấp nhất.

**Tags:** evolve-ledger, weight-cache, reward, chn, residual, baseline, audit

## 2026-12-02T13:58:11Z | methodology | score: 8

**Decision:** Luật phán đoán ứng viên (`potential`) nay dùng **cùng quy tắc dấu** với luật reward của cơ chế evolve: **CHN so sharpe/fitness CÓ DẤU**, mọi region khác so **độ lớn**. Thêm vào đó, luật reward đổi từ `|sharpe|` sang **khoảng cách tới ngưỡng của mode**: `reward = |sharpe| − r` (region thường), `reward = sharpe − r` (CHN), với `r = sharpe_threshold(mode, delay, region)` đọc từ `LOW_SHARPE` của payload platform.

**Alternatives considered:**
- **Cộng lại `r` vào score sau khi trừ baseline** (để alpha trên ngưỡng ở region yếu vẫn thắng): **đo được rồi bỏ**. `r` là hằng số của mode ⇒ nó dịch reward của **mọi** alpha **và** baseline của **mọi** ô cha cùng một lượng ⇒ triệt tiêu trong phép trừ; kết quả là CHN quay lại đứng cuối bảng xác suất ⇒ **mất tác dụng sửa CHN**.
- **So `|sharpe|` cho mọi region ở nhánh potential** (giữ nguyên như cũ): **bỏ** vì dự án sẽ có **hai tiêu chuẩn khác nhau** về CHN — luật reward phạt alpha CHN thua, còn nhánh potential vẫn ghi nó vào file ứng viên để submit bằng tay.
- **Hạ `MIN_BASELINE_SAMPLES`**: **không** chọn — nguyên nhân cache không đầy là *ô cha chỉ có 1 mẫu uniform* (alpha uniform đầu tiên của ô cha luôn có residual 0 vì đo trước khi gia nhập pool), **không** phải ngưỡng 5 mẫu.
- **Thu hẹp ô cha** (bỏ `neutralization`+`decay` khỏi key): **không** thực hiện — sẽ đổi hành vi cơ chế ngoài phạm vi yêu cầu.

**Rationale:** Đối chiếu logic, không dựa vào dữ liệu cũ. Kiểm tra tính nhất quán giữa hai luật bằng cách quét 60 tổ hợp (region × sharpe): **dấu của reward > 0 trùng khớp hoàn toàn** với quyết định "clears threshold" ở cả hai nhánh. Sai lệch duy nhất là **biên**: alpha có `|sharpe| = r` đúng bằng ⇒ `clears = True` (là ứng viên) nhưng `reward = 0` (không thưởng, không phạt) — đúng theo cả hai luật.

**Impact on reported results:** Nhánh `potential` đổi đối với **CHN duy nhất** — alpha CHN có sharpe âm nay bị loại (không còn nằm trong `session_regular_potential_D*.csv`). Các region khác **không đổi** (vẫn so độ lớn). Tổng kết run (`main.py`) nay đếm bằng cùng quy tắc ⇒ nhãn đổi từ `|sharpe| >= ngưỡng` thành `sharpe >= ngưỡng` vì số của CHN không còn là số của độ lớn.

**Giới hạn phải nói rõ:** `r` là hằng số của mode ⇒ nó lùi **cả** reward **và** baseline của cùng một ô ⇒ phần dư **trong** ô không đổi. Luật chỉ đổi thứ hạng **giữa các ô khác nhau** (CHN có `r` riêng, mode có `r` riêng). Vì vậy ở tầng region, cơ chế vẫn so **tương đối** — "alpha trên ngưỡng ở region yếu có thắng alpha dưới ngưỡng ở region mạnh không" phụ thuộc baseline của từng ô, không chỉ ngưỡng.

**Sentiment:** 8 — sửa một tiêu chuẩn phán đoán kép trong dự án; chặn được alpha CHN đang thua nằm trong danh sách ứng viên submit.

**Tags:** chn, reward, sharpe, threshold, potential, signed-reward, candidate-branch

## 2026-12-02T14:38:57Z | methodology | score: 8

**Decision:** `weights.csv` ghi **reward THÔ** (`|sharpe| − r` cho region thường, `sharpe − r` cho CHN, với `r = sharpe_threshold(mode, delay, region)`), **không trừ baseline**. Vì vậy **mỗi alpha arm `uniform` đo xong ghi vào cache ngay** — không chờ ô bối cảnh nào đủ mẫu, không cần chuỗi ô cha. `BaselinePool`, `baseline_cells`, `MIN_BASeline_SAMPLES` bị xoá khỏi `Functions/evolve/scoring.py`; `evolve/scoring.py` (posterior offline) cũng chuyển sang raw reward để hai nơi cùng thang. Mỗi dòng của `weights.csv` mang thêm cột `r` (ngưỡng của chính nó) — thuần thông tin, KHÔNG đọc khi tính xác suất.

**Alternatives considered:**
- **Giữ residual, hạ `MIN_BASELINE_SAMPLES` xuống 1**: **bỏ** — residual của alpha đầu tiên của ô luôn bằng 0 vì nó tự là mẫu của baseline, nên "hạ ngưỡng" không làm ô nào dạy được; và alpha đo trước vẫn không dạy được ⇒ vẫn phụ thuộc thứ tự đo.
- **Dùng `|sharpe|` thô (không trừ `r`)**: **bỏ** — đây chính là nguồn gốc vấn đề "CHN cao": `|sharpe|` so độ lớn thô nên CHN (ngưỡng 2.07, delay 1) bị ưu tiên dù khó nhất. Trừ `r` làm CHN phải vượt xa mới được ưu tiên.
- **Chuẩn hóa theo tương đối `|sharpe| / r`**: **bỏ** — không được yêu cầu và phá vỡ tính đồng nhất của reward (reward có dấu, trừ ngưỡng thì không).
- **Chỉ `weights.csv` dùng raw, `scoring.py` giữ residual**: **bỏ** — hai nơi nói khác nhau về "giá trị của một alpha", và `rebuild_from_ledger` sẽ sinh ra cache khác với cái run sống ghi ra.
- **Cột `r` dùng thật trong softmax**: **bỏ** — sẽ biến phép so sánh về lại thành so `|sharpe|` thô ⇒ CHN ưu tiên trở lại.

**Rationale:** Luật reward đã là **khoảng cách tới ngưỡng** ⇒ nó có nghĩa tuyệt đối, không cần baseline để có nghĩa. Baseline chỉ làm reward **phụ thuộc thứ tự đo**: alpha đo trước khi ô cha đủ mẫu thì không dạy được gì, và reward của hai alpha cùng ô lệch nhau theo thời điểm đo. Bỏ nó làm cơ chế **thứ tự bất biến** và **hết đói lạnh** (cold start): alpha uniform đầu tiên đã ghi được ngay.

**Impact on reported results:** `sum_reward` trong `weights.csv` **đổi nghĩa** — từ "tốt hơn trung bình ô cha bao nhiêu" sang "vượt ngưỡng của chính market bao nhiêu". Hậu nghiệm của `evolve/scoring.py` cũng vậy (dataset mean của `_two_dataset_ledger` đổi 3.0 → 4.0, category mean 1.0 → 2.0, posterior d1 8/3 → 11/3). Ở tầng dataset/category **trong cùng region** thì so sánh vẫn đúng (cùng `r`). Ở tầng region thì **hai region có hai ngưỡng khác nhau ⇒ không cùng thang** — đây là chủ ý: câu hỏi là "dataset vượt ngưỡng của *thị trường của nó* bao xa", không phải "thị trường nào dễ hơn".

**Giới hạn phải nói rõ:** (1) So sánh chéo region ở tầng `region` **không còn nghĩa** như trước — cột `r` cho phép đọc lại thang của từng dòng nhưng code **không** tự chuẩn hóa theo nó. (2) `weights.csv` cũ (không cột `r`) vẫn đọc được, `r = 0.0`. (3) `context_key` còn giữ trong `scoring.py` dù không còn ai dùng để tìm baseline — **chưa xoá** vì nằm ngoài phạm vi và có thể cần cho audit.

**Sentiment:** 8 — bỏ được phụ thuộc thứ tự đo và hết đói lạnh của cache; sửa luật ghi của toàn bộ cơ chế evolve trong khi giữ nguyên quy tắc "chỉ arm đều dạy cache".

**Tags:** evolve-ledger, weight-cache, reward-normalization, baseline, baseline-cell, threshold, chn, uniform-probe

## 2026-12-02T18:08:10Z | methodology | score: 7

**Decision:** Ghi lại công thuc reward 3 metric trong `Docs/research/concept/generation/evolve-field-attribution.md` §11.5.3 va §11.5.4, va sua cac doan doc dang mo ta trung thu reward 1 metric (chi `|sharpe| - r`). Cong thuc hien hanh:

    reward = (min(|sharpe|, CAP) - r) + 1.2 * fitness/L_F + 1.5 * g(TO)

voi `r = sharpe_threshold(mode, delay, region)`, `L_F = fitness_threshold(checks, delay)`, `g(TO)` la dinh Gauss o giua dai turnover. Cap 10 khong con cat winsorize ma **loai alpha khoi mo hinh** (khong co reward). Alpha ngoai dai turnover cung khong co reward.

**Alternatives considered:**
- Giu cach cat winsorize (`|sharpe| > 10` -> 10): **bo** - mot alpha co `|sharpe| = 350` cat con 10 van la alpha khong that, no se day cache mot gia tri khong co that.
- Giu khai niem "censored" cho turnover ngoai dai: **bo** - `is_censored()` da khong con ton tai trong code, va "censored" la tu cua phien truoc.

**Rationale:** Doc tai lieu la **dat hop dong** cua he thong: mot cong thuc sai trong tai lieu lam nguoi doc sau do hieu sai hanh vi dang chay. Do la ly do docstring va tai lieu phai sua **cung luc** voi thay doi code, khong phai sua sau.

**Impact on reported results:** Khong doi so. Day la sua tai lieu theo code hien hanh; khong co hanh vi nao cua he thong bi doi.

**Sentiment:** 7 - giup tai lieu dung voi code, nhung khong sua gi ve khoa hoc.

**Tags:** reward-normalization, docs-drift, evolve-ledger, weight-cache

## 2026-12-02T18:21:28Z | methodology | score: 7

**Decision:** **Xac suat cua draw la mot lan rut Thompson that, khong phai trung binh hau nghiem.** `WeightCache.probabilities()` rut `theta ~ N(mean, var/n)` cho tung candidate roi dua qua softmax cong san `DRAW_FLOOR = 0.05`. Ha gom `WeightTable` va `_weights_from_ledger()`: cache 6 tang la **co che duy nhat** cua draw.

**Alternatives considered:**
- Giu trung binh hau nghiem trong softmax va chi sua tai lieu de noi `mean_reward2` la cot "du phong": **bo** - cot thu hai van duoc ghi va van can cho khi bat lai TS, va hai noi se noi hai dieu ve cach draw.
- Giu ca `WeightTable` lam lop TS thu hai cho `WeightCache`: **bo** - no la ban rut gon 2 tang da khong ai goi; giu no nghia la co hai noi cau truc "cach draw khac nhau".
- Hạ `UNIFORM_ARM_PROBABILITY` xuong 0.9 de chay ca hai arm song song: **bo** - operator chon giu 1.0. Run dang thu thap du lieu, va hanh vi draw **khong doi** o 1.0 nen khong ly do de doi thu muc.

**Rationale:** Variance cua hau nghiem la thu noi **tang do chac chan den dau**. Lay trung binh lam gia tri softmax tao ra truong hop hai candidate khac nhau bi gop lai: mot candidate trong tot nhung moi quan sat 2 lan se duoc boc **it hon** mot candidate tot va quan sat 50 lan. Do chinh la thu TS sua: **tham do nhieu hon khai thac** khi chua chắc chan. `mean_reward2` viet bang cach ghi 6 tang ma khong dung, nen no la cot chet, va thay bang giup no thuc su noi dieu gi.

**Impact on reported results:** **Khong doi.** Voi `UNIFORM_ARM_PROBABILITY = 1.0`, moi tang draw kiem tra `self.arm != "weighted"` truoc khi goi `cache.pick()`, nen `pick()` khong bao giờ duoc goi va draw van deu tuyet doi. Khac biet chi xuat hien khi ty le arm deu thap hon 1.0. Cac so do hien co (ledger, `weights.csv`) van dung nguyen tac cu.

**Sentiment:** 7 - sua mot thu dang chet va lam co che khai thac day du, nhong doi gi khi dang thu thap du lieu.

**Tags:** thompson-sampling, weight-cache, evolve-ledger, uniform-probe

## 2026-12-03T09:22:04Z | methodology | score: 8

**Decision:** **Mode `theme` là mode KHAI THÁC: tỷ lệ arm đều = 0.0 và KHÔNG ghi `Evolve/weights.csv`.** Tỷ lệ arm đều trở thành hàm của mode (`const.uniform_arm_probability(mode)`): `theme` → 0.0 (100% arm có trọng số, mọi tầng draw đọc cache), `regular` / `theme-regular` → `UNIFORM_ARM_PROBABILITY` = 1.0 (vẫn thu thập). `SubmitDispatcher._update_cache` bỏ qua mọi row khi `self.mode` nằm trong `const.EXPLOIT_MODES`; `RunPipeline` cũng không ghi file cache dựng lại từ ledger ở mode khai thác.

**Alternatives considered:**
- Để `theme` vẫn ghi ledger nhưng không ghi cache: **giữ** — ledger là bản ghi, không phải trạng thái; nó vẫn ghi đủ mọi alpha của run khai thác.
- Áp `EXPLOIT_MODES` cho cả `theme-regular`: **bỏ** — operator chọn chỉ `theme`; `theme-regular` là mode thu thập (ngưỡng của platform, theo `REGION`/`THEME_FIELD`) và vẫn phải nuôi bảng trọng số.
- Hạ `UNIFORM_ARM_PROBABILITY` xuống 0.9 thay vì theo mode: **bỏ** — thay đổi đó ảnh hưởng cả hai mode thu thập, còn yêu cầu chỉ nói về `theme`.

**Rationale:** Một run dạy bảng trọng số từ chính alpha của nó là **tự trả lời câu hỏi của nó**: bảng trôi về phía những gì run đó tình cờ vẽ ra, và run sau bốc theo cái trôi đó ⇒ cơ chế tự khoá vào một vùng dữ liệu mà không có tín hiệu nào ủng hộ. Mode khai thác và mode thu thập phải là **hai vai khác nhau**: khai thác đọc bảng, thu thập viết bảng. Đây cũng là lý do arm đều vẫn là điều kiện tiên quyết cho hai mode thu thập: chỉ arm đều mới là mẫu không bị chọn lọc.

**Impact on reported results:** **Không đổi số đã đo.** Với `UNIFORM_ARM_PROBABILITY = 1.0` ở hai mode thu thập, hành vi draw giữ nguyên (mọi alpha arm đều ⇒ `cache.pick()` không bao giờ được gọi). Thay đổi chỉ có hiệu lực ở mode `theme`, và ở đó nó **cố ý** làm draw khác: alpha bốc theo bảng trọng số thay vì đều. `Evolve/weights.csv` hiện có (784 dòng, đo 2026-12-03) là bảng do các run `regular` để lại, và mode `theme` sẽ đọc đúng bảng đó mà không sửa nó.

**Sentiment:** 8 - tách rõ hai vai của cơ chế (khai thác / thu thập) bằng một quy tắc duy nhất đọc được trong code; reviewer sẽ hỏi "vì sao không cho `theme-regular` khai thác?" và câu trả lời nằm ở chỗ mode đó vẫn là nguồn của bảng.

**Tags:** exploit-mode, weight-cache, evolve-ledger, uniform-probe

## 2026-12-03T11:01:41Z | methodology | score: 6

**Decision:** Agent chay theo lenh, khong tu phan tich; moi edit cua agent duoc commit ngay sau khi verify, rieng thay doi rule thi commit mot minh.** Rule 15 moi (`.cursor/rules/15-direct-execution.mdc`, `alwaysApply: true`) tach hai dieu: (1) lenh cua operator la viec can lam, nen default la *act, khong analyse*; chi khi operator noi "phan tich / so sanh / audit / ra soat / giai thich" moi phan tich. (2) Sau moi edit: verify -> `git add` file da sua -> `git commit` -> bao hash. Rule 09 §2 duoc thu hep cho phep `add` + `commit` cua chinh agent; `push`, `reset`, `merge`, `revert`, amend van can chi danh rieng. **Khong co auto-commit:** khong hook, khong watcher, khong process nao commit tu dong trong repo nay.

**Alternatives considered:**
- Chi them vao Rule 02 (scope/output): **khong** — Rule 02 quy dinh *reply* noi gi, khong quy dinh *agent co nen nghi gi truoc khi lam*. Can mot rule rieng cho "co phan tich hay khong".
- Bo het red-team pass o Rule 03 §1b: **khong** — chuyen thanh opt-in (chi chay khi task la dieu tra) thay vi xoa, vi Rule 03 §1b la thu muc ve giang ma nghiem thuc.
- Cho phep `push` luon: **khong** — push cong bo khoi ban lam viec ra ngoai, van la quyen cua operator.
- Gop thay doi rule voi thay doi source vao cung mot commit: **khong** — operator doc va tu chon rule truoc khi no di cung code; tron hai thu lai khong tach duoc.

**Rationale:** Rule 03 + Rule 05 + Rule 14 cung tao ra mot trang thai "nghi truoc khi lam" mac dinh: doc het, so sanh, hoi, roi moi edit. Doi voi thay doi co tinh chat nhung cau hinh co san, do la thoi gian vô ich. Read-before-edit (Rule 03 §1) la **ban phan tich** cua chinh edit, nen giu; phan tich thi khong. Ve git: commit la cach ban "seal" mot edit da xong — de no lai bang moi cau hoi thi phai nho them mot lan, va nho lai chinh la thao tac duoc uu tien nhat cua nguoi viet rule.

**Impact on reported results:** Khong doi gi tren so da do. Rule 15 khong dung vao ma nghien thuc, khong doi tham so, khong doi protocol danh gia. No chi dung quy trinh: mau hinh du lieu va ket qua cua run giong nhu truoc.

**Sentiment:** 6 - quy trinh lam viec, khong phai quyet dinh khoa hoc; nhung no cham vao thoi gian cua operator va lam thay doi hanh vi mac dinh cua agent (khong hoi, khong narrate, co commit).

**Tags:** direct-execution, auto-commit, rules, git-workflow
## 2026-12-05T17:07:20Z | methodology | score: 8

**Decision:** Điều tra multi-simulation cho `theme` / `theme-regular` (không `regular`) và đánh giá rủi ro Evolve. Kết luận: **không dùng multi ở mode `theme`**, và bảng trọng số hiện tại **xếp hạng theo ngưỡng, không theo chất lượng dữ liệu**.

**Alternatives considered:**
- Dùng multi(10) cho `theme` — rejected: tỉ lệ child lỗi-fatal của platform (0,47 %/alpha) ⇒ P(một batch 10 có ≥1 child lỗi) = 4,58 %, mỗi lần mất trắng 9 alpha; multi(1) lấp đầy bằng single.
- Dùng multi cho `theme-regular` — rejected: mode này theo `REGION`/`THEME_FIELD` nên một scope có thể đủ 10 alpha, nhưng ngưỡng của nó là 2,69/1,58 ⇒ yield đo được 0,70 % (uniform) / 1,21 % (bảng), thấp hơn nhiều lần; ưu tiên là tăng ALPHA_COUNT, không là gom batch.
- Sửa bảng trọng số cho mode `theme` dùng ngưỡng 1,0 — **deferred, chưa sửa**: đo cho thấy nó đổi thứ tự region (CHN 0,0096 → 0,0251) nhưng **không** tăng yield (6,32 % so với 6,17 % của bảng hiện tại), vì reward thô vẫn bị chi phối bởi chênh lệch ngưỡng.

**Rationale:**
1. **Giới hạn multi của platform là toàn cục, không theo region.** Đo 2026-11-26 (`Docs/research/results/multi-simulation-measurements.md` §3.1–3.3, §9): 8 slot chạy song song dùng chung cho **mọi** region × delay × universe; một multi tiêu tốn **1** slot; batch phải có **2..10** alpha và mọi alpha trong batch phải cùng `region` + `delay` (universe/decay/neutralization/truncation tự do). Không tồn tại "giới hạn multi riêng cho từng region".
2. **Bảng trọng số đang xếp hạng theo ngưỡng.** Trên 1 861 dòng ledger (`Evolve/field_ledger_2026-12.jsonl`, đo 2026-12-05), mean `|sharpe|` gần như bằng nhau giữa các delay (0,487 vs 0,433) nhưng mean reward của delay 0 thấp hơn delay 1 **đúng 1,11** — bằng đúng chênh lệch ngưỡng (2,69 − 1,58). Spearman giữa xác suất vẽ và mean `|sharpe|` chỉ **0,091**, còn giữa xác suất vẽ và mean reward là **0,90**. Hệ quả: ASI (mean `|sharpe|` thấp nhất, 0,288) vẫn nhận xác suất 0,123, còn CHN (chất lượng tốt nhất, 1,387) chỉ 0,0096.
3. **Bảng dùng ngưỡng của mode *không* phải mode đang chạy.** `weights.csv` được viết bởi các run `regular` (ngưỡng 2,69/1,58) và được đọc bởi `theme` (ngưỡng 1,0). Vì reward thô trừ ngưỡng của **mode ghi bảng**, mọi so sánh giữa các ô của các mode khác nhau là so sánh trên hai thước đo khác nhau.
4. **Yield đo được.** Với ngưỡng đúng của từng mode: `theme` = 4,74 % (uniform region+delay) / 3,95 % (uniform trên 17 ô) / **6,17 %** (bảng trọng số); `theme-regular` = 0,70 % (uniform) / **1,21 %** (bảng). Bảng trọng số **có** giúp, nhưng chỉ ở tầng region/delay, và không giúp ở `theme-regular` vì ngưỡng quá cao.
5. **Chiều sâu bảng không đủ.** 679 dòng `dataset` có median `n = 1` (438 dòng có đúng 1 mẫu); 340 dòng `category` median `n = 2`. Với `n = 1` hậu nghiệm dùng `DEFAULT_NOISE = 1,0` ⇒ mức độ tin cậy gần như bằng 0, nên Thompson sampling ở tầng dataset gần như đều.

**Impact on reported results:**
- Chưa đổi số đã đo; đây là điều tra và đánh giá rủi ro, không phải thay đổi cơ chế.
- Nếu mode `theme` được dùng để *định hướng* (bảng trọng số đáng tin) thì con số yield 6,17 % là con số hiện tại và **không** phải con số tối ưu: bảng học từ ngưỡng của `regular` nên nó tối ưu cho `theme-regular`, không tối ưu cho `theme`.
- Ngưỡng của `theme-regular` (2,69/1,58) là ngưỡng **submit** của platform, không phải ngưỡng **theme**; yield 1,21 % có nghĩa là trung bình ~83 alpha mới ra 1 ứng viên.

**Sentiment:** 8 - phát hiện "bảng trọng số xếp hạng theo ngưỡng chứ không theo chất lượng dữ liệu" là một lỗi thiết kế có thể phá kết quả của mọi run `theme`; reviewer sẽ hỏi ngay.

**Tags:** multi vs single simulation, weight-cache, evolve-ledger, exploit-mode, selection-bias

## 2026-12-06T11:41:54Z | methodology | score: 9

**Decision:** Trần concurrency của run được **học trong MỘT lần 429**, xuống thẳng số simulation mà platform thật sự giữ — không đi từng bước 8→7→6→5→4→3. 429 trả về cho dispatcher **ngay lập tức** (không retry nội bộ nữa), và trần được đọc từ **wave** (nhóm các POST đang bay cùng lúc) chứ không từ bộ đếm `_sim_alive` của client.

**Alternatives considered:**
- Retry 429 bên trong `post_simulation` (2 lần, cách nhau 60 s) — rejected: dispatcher chỉ biết 429 sau ~120 s, lúc đó các simulation đang giữ platform đã xong nên con số học được đã cũ; đồng thời mỗi alpha bị từ chối mất 2 phút chờ.
- Hạ trần theo "số slot client đang giữ lúc gửi POST bị từ chối" — rejected: run gửi cả loạt POST **trước khi nghe bất kỳ câu trả lời nào**, platform xử lý theo thứ tự của nó ⇒ POST bị từ chối không phải cái cuối run gửi. Đo 2026-12-06 trên fake platform: run gửi 8 POST, platform nhận 3 và từ chối 5; lần từ chối nghe được **đầu tiên** là POST thứ ba (đọc 3 — đúng), lần **cuối** là POST thứ tám (đọc 8 — sai).
- Đếm số POST **platform đã nhận** trong wave — **chọn**: không phụ thuộc thứ tự trả lời, nên ổn định tuyệt đối.

**Rationale:**
1. **Wave = nguồn sự thật.** Trong lúc wave đang bay, số simulation platform **nhận** được là hằng số — không đổi theo thời gian như bộ đếm `_sim_alive` của client (bộ đếm đó giảm mỗi khi một simulation xong). Một trần học từ một bộ đếm đang chạy là một trần **đi xuống một bước mỗi lần từ chối**.
2. **Công thức:** `limit = base + taken − ended_before`, trong đó `base` = số slot run giữ lúc wave mở (chính xác: mọi POST của wave trước đã trả lời hết), `taken` = số POST platform **nhận** của wave, `ended_before` = số simulation đã xong **trước** thời điểm run gửi POST bị từ chối (đếm theo **thời gian**, không theo thứ tự client nhìn thấy).
3. **Chặn POST khi còn refusal pending.** Giữa lúc wave chưa lắng xuống, run **không POST thêm** (`refusal_pending` trong `_take`) — hỏi một platform vừa báo "đầy" là cách biến **một** lần từ chối thành **cơn bão** từ chối (mỗi lần từ chối lại tốn một lần xếp lại hàng đợi cho một alpha).
4. **Số POST được nhận là thứ không phụ thuộc thứ tự trả lời.** Đây là điều làm cho trần học được **tất định**: 20/20 lần chạy `tests/test_adaptive_concurrency_limit.py` đều pass, trước đó có lúc fail do việc ghép bản ghi theo thứ tự trả lời.
5. **Trần chỉ đi xuống, sống trong RAM.** Run mới bắt đầu lại từ `SUBMIT_SLOTS` (= 8), vì platform có thể đã có chỗ trống.

**Impact on reported results:**
- **Thay đổi trực tiếp** số 429 và thời gian của run. Run `regular` 20 alpha ngày 2026-12-06 (đo trước khi sửa): 38 alpha xử lý, **18 lần 429**, **1080 s** chờ tổng cộng. Sau khi sửa: 429 trả về ngay, trần học trong một lần ⇒ không còn chuỗi 8→7→6→5→4→3.
- **Không** đổi thuật toán sinh alpha, ngưỡng, protocol đánh giá, hay seed ⇒ **không** đổi số đo được của alpha nào.
- Rủi ro còn lại: trần học từ **số POST platform nhận** trong một wave chỉ đúng nếu wave đó **chứa đủ** POST để vượt trần. Nếu trần thật ≥ 8 thì run **không bao giờ** gặp 429 và không học được gì — hành vi đúng, nhưng nghĩa là "không có 429" không chứng minh "trần = 8".

**Sentiment:** 9 - chạm trực tiếp vào một con số đã báo cáo (18 lần 429, 1080 s chờ), và sửa một lỗi đo làm số liệu báo ra sai (trần học từ bộ đếm đang chạy). Reviewer sẽ hỏi "tại sao không suy ra trần từ con số bị từ chối?" — câu trả lời nằm ở tính không-xác-định của thứ tự trả lời.

**Tags:** concurrency-limit, 429-throttling, wave-estimator, submit-dispatcher

## 2026-12-06T13:51:54Z | methodology | score: 7

**Decision:** Agent **không được commit** nếu chưa có yêu cầu rõ ràng. Rule 15 §2 đổi từ "Commit right after the edit" thành "Never commit without being told to"; Rule 09 §2 đồng bộ: **mọi** git write (kể cả `git add` và `git commit` của chính agent) đều cần operator nói ra.

**Alternatives considered:**
- Chỉ gỡ `push`, giữ `commit` — rejected: operator nói rõ "KHÔNG ĐƯỢC auto commit", và `commit` mà không có `push` vẫn là một quyết định về lịch sử bị lấy khỏi tay operator.
- Giữ `commit` nhưng chỉ khi test pass — rejected: điều kiện "test pass" không phải tiêu chí của operator về việc một thay đổi có nên vào lịch sử hay không.

**Rationale:**
1. **Commit là một tuyên bố về lịch sử.** Operator có thể muốn thay đổi nằm ở commit khác, ở dạng khác, hoặc chưa vào lịch sử cho tới khi họ đọc xong. Agent tự commit lấy mất quyết định đó mà không được hỏi.
2. **Chi phí của việc hỏi là 1 dòng trong reply**; chi phí của một commit không mong muốn là phải viết lại lịch sử (`reset --hard` / `revert`).
3. **Cây bẩn là trạng thái đúng cuối session**, không phải việc làm dở. Agent vẫn báo đầy đủ: file nào đổi, hành vi nào đổi, đã verify gì, còn mở gì — chỉ thiếu hash, và hash là của operator.

**Impact on reported results:**
- Không đổi số đo, không đổi code nghiệ thu, không đổi thuật toán.
- Đổi **hành vi git** của agent: mọi session sau này kết thúc với working tree dirty, và operator tự commit.
- Cần sửa đồng bộ 3 file: `15-direct-execution.mdc` (§2, tiêu đề, description, conflict table, self-check), `09-docs-reference-git.mdc` (§2, description), `RULES-INDEX.md` (precedence, bảng rule, overlap 15↔09, bảng manager, one-line summary).

**Sentiment:** 7 - đảo ngược một quyền hành vi đã có hiệu lực; reviewer (chính là operator) sẽ hỏi "agent có còn tự commit không?" và câu trả lời phải nằm ngay trong rule.

**Tags:** direct-execution, auto-commit, rules, git-workflow

## 2026-12-06T15:44:25Z | methodology | score: 7

**Decision:** `Docs/` là **một** cây tài liệu tham khảo duy nhất, chứa **mọi** thứ tham khảo — kể cả code tham khảo và script — không chỉ tài liệu viết bằng chữ. Cụ thể: reference code của WorldQuant (`Docs/ACE_API__Gold_/`), script mẫu (`Docs/LLM_example/`, `Docs/experiments/email/test_email.py`), tài liệu BRAIN do người ngoài viết (`Docs/platform/external/`), và ảnh chụp dữ liệu thô (`Docs/platform/catalog/matrix_head100.csv`) đều ở trong `Docs/`.

**Alternatives considered:**
- Đưa code tham khảo ra khỏi `Docs/` (về gốc repo, hoặc về `reference/`) — rejected: operator chốt rõ `Docs/` là nơi chứa *tất cả* tài liệu tham khảo, bao gồm code. Việc tách ra làm cây phân tán hai chỗ.
- Bỏ `Docs/platform/external/` và để 3 file tài liệu cộng đồng nằm chung `platform/` — rejected: chúng khác `platform/` ở **mức độ chắc chắn** (chưa kiểm chứng trên account của project), đúng tiêu chí phân loại của Rule 10 §2. Tách riêng giữ được phân loại theo certainty, không theo chủ đề.
- Xoá `Docs/platform/catalog/matrix_head100.csv` vì là dữ liệu thô — rejected: nó là snapshot có giá trị tham chiếu, và index đã ghi rõ giới hạn của nó (100 dòng đầu alphabet `fieldid` ⇒ chỉ 5 categoryid, không đại diện cho 16).

**Rationale:**
1. **Một cây, một index.** Trước đó `Docs/` có 27 file có index đầy đủ, cộng thêm một lớp file lẻ không ai tìm thấy (`Ex_Docs/`, `BRAIN_Consultant_Alpha_Validity.md`, `matrix_head100.csv`, `test_email.py`). Rác không nằm ở chỗ file tệ — nó nằm ở chỗ **file tốt nhưng không ai biết nó ở đâu**. Index là cơ chế duy nhất chữa loại rác đó.
2. **Phân loại theo mức chắc chắn vẫn giữ được khi code nằm chung.** `Docs/ACE_API__Gold_/` không phải tài liệu của project, nhưng nó là **nguồn của API contract** mà `platform/` mô tả lại. Đặt nó cạnh `platform/` làm đúng mối quan hệ đó trở nên thấy hơn, không phải mờ hơn — vì đường dẫn đi từ `platform/ace-simulation.md` tới nó là một lần đọc, không phải một tìm kiếm.
3. **Index bắt buộc là điều kiện để cây lớn lên mà không hỏng.** Rule 10 §4 đã yêu cầu "file mới → cập nhật `Docs/README.md` trong cùng lượt". Lượt này áp dụng ngược lại: file cũ cũng phải có entry.

**Impact on reported results:**
- **Không** đổi số đo, không đổi thuật toán, không đổi hành vi của `main.py`.
- Đổi **đường dẫn** của reference code và script mẫu ⇒ mọi trích dẫn path trong `Diary/` (283 chỗ) và trong `.cursor/rules/` (5 file) phải trỏ lại. Rule 09 §1 là danh sách path của folder bị loại khỏi analysis tooling; nếu không sửa, exclusion sẽ im lặng không áp dụng.
- `Docs/platform/api/BRAIN_Consultant_Alpha_Validity.md` mang **điều kiện submission theo route** (Regular, Power Pool) — đây là *sự thật về platform*, không phải *cách hệ thống này chạy*, nên về `platform/`, không về `system/`.

**Sentiment:** 7 - không đổi khoa học, nhưng thay đổi *bố cục* của toàn bộ tài liệu tham khảo và cách một người sau tìm thấy thứ cần đọc; reviewer sẽ hỏi "vì sao code tham khảo nằm trong Docs/?" và câu trả lời nằm ở quyết định của operator.

**Tags:** docs-structure, docs-index, reference-folders

## 2026-12-06T18:02:19Z | methodology | score: 8

**Decision:** Loại bỏ 4 thuật ngữ `in-sample` / `out-of-sample` / `walk-forward` / `embargo` khỏi vocabulary của Rule 13 và Rule 01, vì chúng **không mô tả** hệ thống này — nhưng khoảng trống khoa học bên dưới được ghi lại thành một điểm mở, không âm thầm xóa đi.

**Alternatives considered:**
- Giữ nguyên 4 thuật ngữ — rejected: Rule 13 định nghĩa chúng là "từ vựng lõi của project", tức là một lời hứa cho người đọc rằng hệ thống có những khái niệm này. Grep `Functions/`, `main.py`, `tests/` cho `out_of_sample` / `walk_forward` / `embargo` / `train_test_split` / `in_sample` → **0 kết quả**. Rule phải khớp với code (Rule 05 §1).
- Sửa cơ chế evolve để tách dữ liệu IS/OS ngay bây giờ — rejected: đây là **thay đổi phương pháp nghiên cứu**, không thuộc phạm vi audit rule. Nó cần checkpoint riêng, và operator chưa chốt hướng.
- Xóa 4 thuật ngữ và coi như đã xong — rejected: xóa khỏi rule chỉ làm cho rule khớp với thực tế; nó **không xóa được** rủi ro khoa học.

**Rationale:**
1. **Rule là lời hứa về hệ thống.** Một rule định nghĩa `embargo` khiến người đọc tin rằng hệ thống có embargo. Không có nó thì rule sai — và Rule 05 §1 nói code thắng tài liệu.
2. **Rủi ro khoa học vẫn tồn tại và được ghi lại ở đây.** Cơ chế evolve chọn alpha bằng trọng số `Evolve/weights.csv`, trọng số này được rebuild từ ledger của các alpha đã đo trước đó. Đó là một vòng lặp phản hồi (feedback loop): alpha được chọn bởi chính kết quả của các alpha trước. Selection bias có thể tích luỹ theo thời gian. Đây **có thể** là thiết kế có chủ ý (một cơ chế tối ưu hóa thích nghi) — nhưng chưa có tài liệu nào xác nhận, và một thiết kế có chủ ý cũng phải được ghi lại là chủ ý.
3. **Điểm mở, không phải kết luận.** Entry này ghi nhận rằng khoảng trống tồn tại. Việc tách dữ liệu hay việc xác nhận "cố ý" là quyết định của operator, không phải của rule audit.

**Impact on reported results:**
- **Không** đổi số đo, không đổi thuật toán, không đổi hành vi của `main.py`.
- Đổi **từ vựng** của rule: 2 file `.mdc` (Rule 01, Rule 13) + `RULES-INDEX.md` không còn liệt kê 4 thuật ngữ đó. Kích thước resident giảm.
- Nếu sau này cơ chế evolve **được** tách dữ liệu, 4 thuật ngữ này phải quay lại Rule 13 — và phải kèm mô tả cách chia cụ thể, không chỉ tên.
- Đây là điểm mở khoa học, không phải lỗi đã sửa.

**Sentiment:** 8 - reviewer sẽ hỏi "số bạn báo cáo có bị selection bias không?" và câu trả lời hiện chưa có trong tài liệu; entry này làm câu hỏi đó hiện ra thay vì giấu nó.

**Tags:** is-os-gap, selection-bias, feedback-loop, rules, token-cost

## 2026-12-07T16:31:30Z | methodology | score: 7

**Decision:** Thay cửa sổ gia hạn session "thang 2 link 480 s" bằng **hai mốc tuyệt đối** `SESSION_RENEW_FIRST_SECONDS = 1800` (T-30 phút) và `SESSION_RENEW_SECOND_SECONDS = 300` (T-5 phút); **xoá** mọi mail nhắc lại link; nhánh 401 còn **một** vòng (`MAX_REFRESH_PER_REQUEST = 1`); waiter của `LoginTracker` **không** tự mở inquiry mới khi login đang chạy thất bại.

**Alternatives considered:**
- Giữ thang 480 s, chỉ xoá mail nhắc lại — rejected: thang vẫn tạo **hai** inquiry cách nhau 240 s, tức link thứ hai chết trước khi token chết, và operator phải bấm link 2 lần trong 4 phút. Vấn đề gốc là **nhịp**, không chỉ là số mail.
- Một mốc duy nhất (T-5 phút) — rejected: operator chọn 2 mốc, chấp nhận tốn 2 login, để có cửa sổ bấm link rộng (link sống 240 s, T-30 phút là mốc duy nhất đủ xa để người vận hành không ở máy).
- Nhánh 401 giữ 3 vòng — rejected: operator chọn 1 vòng; 3 vòng = 3 inquiry + 3 mail + 3 login trong 13 phút (đo 2026-12-07).
- Mở rộng TTL của link persona — không phải knob của ta: TTL 240 s là **sự thật của platform** (đo 2026-11-11).

**Rationale:**
1. **Đo trên mailbox thật (2026-12-07):** một lần renew sinh **9 mail** — link, 2 nhắc lại, link mốc sau, 2 nhắc lại nữa, 2 link của nhánh 401. Chỉ **4/9** mail mang link còn mở được. Số mail là hàm của **cấu trúc nhịp**, không phải của lỗi cụ thể nào.
2. **Mốc tuyệt đối > thang.** Thang hỏi "đang ở bậc nào" ⇒ phải tính lại mỗi lần một link chết ⇒ mỗi lần tính lại là một cơ hội tạo link **sau khi** token đã chết. Mốc hỏi "còn bao lâu" ⇒ mốc khẩn cấp không thể bị bỏ sót bởi một link chết.
3. **Một persona link không thể giữ mở lâu hơn 240 s.** Platform không phân biệt link đã chết với link chưa ai bấm (`403 INQUIRY_INCOMPLETE`) ⇒ link của mốc T-30 phút **chết** trước mốc T-5 phút ⇒ mail nhắc lại về nó là mail về link chết. Đây là lý do bỏ nhắc lại, không phải "ít mail hơn là tốt hơn".
4. **Waiter không được mở inquiry riêng.** `LoginTracker._tracked_start_session` trước đây, khi login đang chạy thất bại, cho caller đi tiếp và tự mở inquiry mới ⇒ nhiều slot đồng thời nhân với nhau. Sửa bằng biến `_login_session`: waiter lấy session của login đang chạy, hoặc nhận **failure** (None).

**Impact on reported results:**
- **Không** đổi số đo, thuật toán sinh alpha, hay protocol chấm điểm.
- Đổi **ngân sách login của ngày**: một chu kỳ gia hạn tốn 2 login thay vì 2 login + 0 (nhắc lại) — tức **ít login hơn**, chu kỳ dài hơn (`14399 − 1800` ≈ 3,5 h ⇒ ~6,8 lần/ngày, so với ~6,2 lần/ngày trước với cửa sổ 480 s nhưng kèm 2 mail nhắc lại mỗi link).
- Đổi **số mail**: từ 9 mail/recovery xuống **2** mail/recovery (đo trực tiếp trên hộp thư thật).
- Nếu reviewer hỏi "vì sao mốc T-30 phút tốn 1 login mà link chết trước mốc T-5 phút": trả lời là đó là **trade-off do operator chọn** (2 mốc thay vì 1), ghi ở `Docs/research/concept/ops/session-renewal-ladder.md` §7.

**Sentiment:** 7 - reviewer sẽ hỏi "vì sao mốc tuyệt đối thay cho thang?" và câu trả lời dựa trên đo thật trên mailbox, không phải suy đoán.

**Tags:** session-renewal, persona-link, login-budget, notification

## 2026-12-08T02:03:01Z | methodology | score: 8

**Decision:** Mỗi session tốn **đúng 2 login và 2 mail** (mốc T-30 phút + mốc T-5 phút); nhánh **401** sau khi session đã chết **không** mở inquiry cứu vãn nữa nếu operator đã được hỏi persona mà không xác minh.

**Alternatives considered:**
- Bỏ hẳn mốc T-30 phút, chỉ giữ T-5 phút — rejected: operator chọn **hai** mốc (2026-12-07) vì link sống 240 s nên link T-5 phút chỉ còn 60 s để bấm; T-30 phút là mốc duy nhất đủ xa.
- Vẫn gửi 1 mail cứu vãn sau 401 — rejected: operator chốt rõ (2026-12-08) "nếu chưa verify thì 5 phút trước khi session dead gửi thêm 1 mail nữa… còn không process sẽ dead theo session" — tức **không** có vòng cứu vãn thứ ba.
- Giữ nguyên 2 mốc nhưng chỉ reset cờ "đang refresh" — rejected: một nửa vấn đề; 401 vẫn mở inquiry mới vì không có ghi nhận "operator đã được hỏi".

**Rationale:**
1. **Đo trên hộp thư thật thật (run online 2026-12-08 03:19 → 03:53):** 4 mail, 4 login trong 13 phút. Mốc T-30 (03:19:26), mốc T-5 (03:44:22), rồi **hai** inquiry của nhánh 401 (03:48:58, 03:53:03) — nguồn: `.brain/login_log.txt` + `results/2026-12-07/triggered_run.log`.
2. **Hai nguyên nhân độc lập, không phải một lỗi:** (a) `BudgetedSessionGuard.refresh` reset `relogin_used` trong `finally` ⇒ 401 thứ hai mở vòng login mới; (b) không có ghi nhận "operator đã được hỏi về session này" ⇒ nhánh 401 không có lý do im lặng.
3. **Hai cổng chặn trước inquiry:** `guard.dead` (run đã dừng ⇒ không tốn login nữa) và `LoginTracker.persona_missed` (operator đã được hỏi mà không trả lời ⇒ không hỏi lại).
4. **Phân biệt "link không ai bấm" với "platform từ chối":** chỉ login **thật sự mở inquiry** mới tính là miss (`BrainLogin.persona_asked`) — một lần bị từ chối vì sai credential thì operator chưa từng được hỏi gì, nên nhánh 401 vẫn được hỏi.

**Impact on reported results:**
- **Không** đổi số đo, thuật toán sinh alpha, hay protocol chấm điểm.
- Đổi **ngân sách login của ngày**: một session = 2 login thay vì tối đa 4 ⇒ trong 25 login/ngày của platform, run sống được lâu hơn mà không đụng trần.
- Đổi **số mail**: từ 4 mail/session xuống **2** mail/session (đo trực tiếp trên hộp thư thật).
- Đổi **thông điệp kết thúc run**: khi operator không bấm link nào, run dừng với `persona_timeout` thay vì nhận mail cứu vãn — reviewer hỏi "vì sao không có mail cứu vãn" thì trả lời: đó là **quyết định của operator** (2026-12-08), ghi ở `Docs/research/concept/ops/session-renewal-ladder.md` §8.

**Sentiment:** 8 - thay đổi này chạm trực tiếp vào một số đo vận hành (số login và số mail mỗi session) mà reviewer sẽ hỏi, và câu trả lời dựa trên log thật của run online.

**Tags:** session-renewal, persona-link, login-budget, notification, session-guard

## 2026-12-08T03:42:17Z | methodology | score: 8

**Decision:** Cache của catalog chuyển từ `.npz` sang **TXT + mmap + offset index** (`txt-mmap-v1`), và **TTL 15 ngày được giữ nguyên** — `CATALOG_MAX_AGE_SECONDS = 15 * 24 * 3600` không đổi, cơ chế `stale_scopes()` → refetch cũng không đổi.

**Alternatives considered:**
- Sửa TTL riêng cho định dạng mới — rejected: TTL gắn với **nhịp cập nhật catalog của platform** (15 ngày), không gắn với định dạng lưu trữ; đổi nó là đổi một quyết định nghiên cứu đã có.
- Dùng `mtime` của file thay vì `fetched_at` trong manifest — rejected: `mtime` đổi khi file bị copy/touch và không phản ánh lúc platform thực sự trả catalog.
- Bỏ cơ chế generation (chỉ giữ một thư mục dữ liệu) — rejected: publish atomic cần đổi tên generation mới vào trước rồi thay manifest sau, nếu không reader có thể thấy nửa snapshot.

**Rationale:**
1. **TTL là hành vi của hệ thống, không phải của định dạng.** Đo trực tiếp trên snapshot mới: `age_seconds` đọc `fetched_at` trong `meta.json`; backdate 16 ngày → `expires_in_seconds = -1.0` ngày và `CatalogBuilder.stale_scopes()` trả về scope đó; restore → trả rỗng. Cơ chế `refetch_stale=effective_submit_allow` trong `Functions/pipeline.py` giữ nguyên, nên `LOGIN_ALLOW=False` vẫn pin snapshot cũ như trước.
2. **Định dạng mới không thay đổi điều kiện "scope có mặt"**: `cached()` đổi từ "file `.npz` tồn tại" sang "manifest `meta.json` tồn tại", cùng ngữ nghĩa "cả ba field type phải có, nếu không thì scope đó là miss".
3. **Refetch sinh generation mới, không phải ghi đè**: sau khi backdate rồi refetch, format vẫn `txt-mmap-v1`, generation `g0001 → g0002`, và chỉ giữ lại generation hiện tại + trước đó.

**Impact on reported results:**
- **Không** đổi giá trị số nào của một alpha: draw vẫn lấy field theo vị trí, thứ tự dòng bất biến, escape CRLF giữ nguyên giá trị.
- Đổi **chi phí vận hành**: disk cache 28.2 MB (`.npz`) → 592 MB (TXT thô, đo ngày 2026-12-08 trên 123 snapshot), draw nhanh hơn, RAM decode gần bằng 0 nhờ mmap + page cache.
- Reviewer hỏi "vì sao TTL vẫn 15 ngày" thì trả lời: TTL thuộc về nhịp cập nhật của platform, định dạng lưu trữ không có quyền đổi nó.

**Sentiment:** 8 - chạm trực tiếp vào quyết định có ảnh hưởng đến số đo vận hành và là câu hỏi reviewer sẽ đặt ra.

**Tags:** catalog, cache-ttl, txt-mmap, data-provenance


## 2026-12-08T04:47:09Z | methodology | score: 8

**Decision:** Giữ `qwen3.5:0.8b` làm model duy nhất của worker. `smollm2:135m-instruct-q4_0` **không thay thế được** nó: nó làm được việc đặt tên alias (schema phẳng `{"names": [...]}`: 6/6 hợp lệ, 0.51 s/alpha) nhưng **không** viết được văn xuôi (`implementation`/`hypothesis`/`hint`/3 phần description) — văn sinh ra là lặp token hoặc số liệu lặp. Kết luận này đo trên payload thật, parser thật, ngày 2026-12-08.

**Alternatives considered:**
- `smollm2` với prompt ngắn + payload ngắn + `num_ctx=8192` — rejected: 5/18 nhãn (tệ hơn prompt production 4/15); output lặp nhãn `Rationale for operators used:`.
- `smollm2` với schema phẳng một-trường (`{idea,data,operators}`) — rejected: 4/6 lỗi parse, độ dài trung bình 13/8/172 ký tự.
- `smollm2` với `repeat_penalty` 1.15/1.2 — rejected: 0/15 nhãn (tệ hơn không đặt).
- `smollm2` cho alias + `qwen3.5` cho văn (2 model) — rejected: server Ollama phải swap model giữa hai call → chậm hơn cả một model (đo trước đó: 0.39 alpha/s so với 0.51).
- `lfm3:latest` làm description + `qwen3.5` làm readable — rejected (đã có): 0.39 alpha/s do swap model.
- `qwen3:0.6b` — rejected (đã có): echo prompt, chép text deterministic.
- `codegemma:2b`, `deepseek-r1:1.5b` — rejected: 0/12 và 10/12 nhãn, 5.9 s và 10.0 s mỗi alpha.

**Rationale:**
1. **Cổng chất lượng đo trên payload production, không phải prompt giả.** Bảng: `qwen3.5:0.8b` 5/5 JSON hợp lệ + 14/15 nhãn description + 2.36 s/alpha; `lfm3:latest` 5/5 + 15/15 + 3.19 s; `smollm2` 3/5 (2 lần `OutputParserException`, lặp `a.b.c…`) + 4/15.
2. **Sức chứa ngữ cảnh không phải nút thắt:** payload thật 2.7–9.5 ký tự (readable) và 1.4–3.0 ký tự (description), prompt 3.1 ký tự / 1.4 ký tự ⇒ tổng ~3–5 k token, vừa `num_ctx=8192`. Vấn đề của `smollm2` là **tuân thủ chỉ dẫn**, không phải thiếu chỗ.
3. **Chi phí thật nằm ở suy luận, không ở Python.** 2.70 s/alpha là LLM (2 call); phần Python là 0.4 ms parse + 3.8 ms dựng profile = 0.15% ⇒ `fast-anything` (port CPU → Rust) có trần tác dụng ~0.15%, không cứu được chất lượng sinh văn của model 135M.
4. **"Lightweight" đã gần đạt:** `qwen3.5:0.8b` giữ 625 MB VRAM / 1.26 GB đĩa; `smollm2` giữ 324 MB VRAM. Chênh lệch 300 MB VRAM không đổi được hiệu suất.

**Impact on reported results:** Không đổi số nào của alpha. Nếu reviewer hỏi "sao không dùng model 135M nhẹ hơn", trả lời: model nhẹ hơn **không sinh được văn xuôi** (lặp token), còn alias thì Python đã có sẵn cách đặt tên tất định; phần LLM thật sự quyết định là văn mô tả và bình luận.

**Sentiment:** 8 - kết luận chặn một thay đổi sẽ làm hỏng chất lượng mô tả alpha, và có bằng chứng đo lặp lại trên payload thật.

**Tags:** reform alpha with LLM, alpha description template, model-selection

## 2026-12-08T07:02:28Z | methodology | score: 8

**Decision:** Mode `theme` dùng **multi-simulation** (`POST /simulations` với body là `list` payload); các mode khác (`regular`, `theme-regular`) giữ nguyên đường single. Ba quyết định kèm theo:

1. **Một batch khoá đúng một cặp `(region, delay)`** — mọi alpha của batch phải có cùng `region` và cùng `delay`; `universe`, `neutralization`, `decay`, `truncation`, `testPeriod`, `expression` thì tự do.
2. **Child chết thì chấp nhận, không cứu**: child `ERROR`/`CANCELLED` nhận dòng riêng (`simulation_error`), các child sống sót vẫn được đo, và **không** POST lại alpha chết.
3. **Tổng A được nâng lên bội số kế tiếp của LCM các batch size**: non-GLB → 10, GLB → 4, `REGION = USA, EUR, GLB` → LCM(10, 4) = 20.

**Alternatives considered:**
- POST lại riêng child chết (single) để giữ các alpha còn lại — rejected: một POST mới tạo ra alpha **ngoài batch**, tức ngoài khoá `(region, delay)` của batch, và platform chạy nó trong lúc các sibling đã bị huỷ; thêm vào đó là một slot trả thêm và một vòng chờ.
- Chia nhỏ batch cho region chậm — rejected: đo 2026-11-26 cho thấy độ trễ nằm ở backtest của region (73 s → 657 s, gần 9×), không phải ở cơ chế batch; ratio multi/single dao động 0,52×–1,79× quanh 1,0 ở mọi region.
- Giữ single cho mode `theme` — rejected: multi tăng tốc thật (70 alpha trong 337 s với 7 multi(10), so với 3 alpha trong 177 s với 3 single, đo 2026-11-26).
- Trần batch đồng thời dùng chung cho mọi region — rejected: trần theo vùng (5 non-GLB, 3 GLB) là cấu hình vận hành của cộng đồng; trần toàn cục 8 slot của platform mới là thứ chặn tổng.

**Rationale:**
1. Điều kiện "cùng region, cùng delay" là **điều kiện của platform** (sai ⇒ `400 multiple values for region`), và code tham khảo không validate nó. Dispatcher tự phân nhóm theo cặp nên một run có `REGION = USA, EUR` và hai delay sinh **bốn** buffer, không bao giờ một batch trộn.
2. Một batch chiếm **đúng 1 slot** của platform dù mang 10 alpha (đo 2026-11-26). Nên trần "batch đồng thời" và trần "slot của platform" là hai thứ khác nhau: 5 batch của USA vẫn là 5 slot.
3. Căn A theo batch là hệ quả trực tiếp của (1): một alpha lẻ dư ở cuối run sẽ không có batch nào chứa nó. Nâng A lên bội số kế tiếp giữ cho mọi vùng trong run, và `ALPHA_COUNT` chia lại cho `len(FIELD_COUNTS)` để vẫn là số nguyên. Run **in ra** dòng báo khi tổng bị nâng — đó là con số operator đã yêu cầu mà run dùng con số khác.
4. 429 giữ **nguyên** ngữ nghĩa của đường single: không retry bên trong POST, trả về ngay cho dispatcher, và cả **batch** quay lại hàng đợi (tối đa `SUBMIT_THROTTLE_MAX_REQUEUE` = 3) — vì platform từ chối *list*, không phải một alpha của nó.

**Impact on reported results:**
- **Đổi số alpha của một run** khi tổng không chia hết: `ALPHA_COUNT` bị nâng, và run in ra `Total alpha: X → Y`. Ví dụ GLB với `FIELD_COUNTS = (2,3)` và `ALPHA_COUNT = 45`: A = 90 → 92, `ALPHA_COUNT` → 46.
- **Không đổi** giá trị số của một alpha: cùng expression, cùng settings, cùng cách đo. Đường multi chỉ khác ở *hình dạng* request và việc một batch mang nhiều alpha.
- Rủi ro reviewer sẽ hỏi: "một child lỗi thì mất cả batch" — trả lời bằng quyết định (2): các alpha sống sót vẫn được đo, và tỉ lệ child lỗi **chưa đo** trên run thật (mở ở `Docs/research/concept/submit/multi-simulation-open-questions.md` §3.1).

**Tags:** multi vs single simulation

## 2026-12-08T07:02:29Z | methodology | score: 7

**Decision:** Tổng alpha của mode `theme` được **tự động nâng** lên bội số kế tiếp của LCM các batch size của các vùng trong run, thay vì yêu cầu operator tự tính.

**Alternatives considered:**
- Bắt operator nhập A đã chia hết sẵn — rejected: operator đặt `ALPHA_COUNT`, không đặt tổng; việc bắt họ tính LCM là chuyển gánh nặng của cơ chế sang người dùng.
- Chấp nhận batch dở ở cuối run (POST phần dư bằng single) — rejected: vẫn chạy được nhưng đường multi sinh ra một nhánh thứ hai phụ thuộc số dư, và tổng A mất ý nghĩa "số alpha của run".
- Nâng `ALPHA_COUNT` thay vì nâng tổng — rejected: `ALPHA_COUNT` là số alpha **mỗi entry** của `FIELD_COUNTS`; nâng nó làm tổng nhảy theo `len(FIELD_COUNTS)`, nên phải nâng tổng rồi chia lại.

**Rationale:**
1. Bội số phải chia hết cho **cả** các batch size của mọi vùng trong run, không phải của một vùng. `REGION = USA, EUR, GLB` ⇒ LCM(10, 4) = 20 — đây là điểm dễ sai nhất, vì dùng 10 sẽ để lại batch dở ở GLB và dùng 4 sẽ để lại batch dở ở USA.
2. Bội số còn phải chia hết cho `len(FIELD_COUNTS)`, vì tổng là `len(FIELD_COUNTS) * ALPHA_COUNT` và số alpha mỗi entry phải là số nguyên. Bước nhân dùng `LCM(divisor, field_count)` — cùng công thức, một bước.
3. Thay đổi phải **hiện ra**: run in `Total alpha: X → Y (chia hết cho D)` để operator thấy con số mình yêu cầu khác con số run dùng.

**Impact on reported results:** Một run có `ALPHA_COUNT` không bị nâng thì không đổi gì. Một run bị nâng thì có **nhiều alpha hơn** so với operator yêu cầu — và con số đó nằm trong log, không phải trong bảng kết quả.

**Tags:** multi vs single simulation, batch-alignment

## 2026-12-09T08:27:57Z | methodology | score: 7

**Decision:** Ba mode khác nhau ở bốn điểm: 7 knob thu hẹp, trần FIELD_COUNTS, ngân sách operator và uniform arm.

**Alternatives considered:**
- Chỉ khác ở ngưỡng sharpe — bỏ, vì `theme` là Power Pool (8 operator, ≤ 3 field) còn route Regular không có giới hạn đó.
- Ép `OPERATOR_LIMIT=14` cho `theme-regular` — bỏ, vì config mới là nguồn sự thật; 14 chỉ là giá trị mặc định.

**Rationale:** `theme` khai thác weights (uniform arm 0) và bám luật Power Pool; `regular` là mẫu thuần uniform để học bảng weights; `theme-regular` là mode trung gian theo knob nhưng chấm theo platform.

**Impact on reported results:** Đổi trần FIELD_COUNTS hoặc ngân sách operator sẽ đổi tập alpha sinh ra, nên mọi so sánh với run cũ phải nêu mode.

**Sentiment:** 7 - reviewer sẽ hỏi vì sao ba mode khác nhau ở đúng bốn điểm này.

## 2026-12-09T15:36:33Z | methodology | score: 6

**Decision:** theme-regular là mode "đốt ngân sách": FIELD_COUNTS >= 3 và 8 < tổng operator hiệu lực <= OPERATOR_LIMIT.

**Alternatives considered:**
- Chặn ở dispatcher thay vì worker — bỏ, vì retry phải xảy ra trước khi tốn slot simulate.
- Cứng 14 thay vì OPERATOR_LIMIT của config — bỏ, config là nguồn sự thật.

**Rationale:** theme-regular theo knob như theme nhưng chấm theo platform; đặt nó trên ngưỡng Power Pool 8 tách nó khỏi pool theme, còn trần OPERATOR_LIMIT giữ chi phí trong ngân sách dự án.

**Impact on reported results:** Đổi sàn field count sẽ đổi tập alpha của mode; so sánh với run theme-regular cũ phải nêu rõ.

**Sentiment:** 6 - ranh giới 8 là quyết định của dự án, không phải hằng số platform.

## 2026-12-09T16:15:26Z | methodology | score: 7

**Decision:** `theme-regular` dùng cùng đường multi-simulation như `theme`; chỉ `regular` giữ single.

**Alternatives considered:**
- Multi có điều kiện (chỉ khi số bucket nhỏ) — bỏ, operator muốn y hệt `theme`.
- Giữ `theme-regular` single và tối ưu riêng — bỏ, mất lợi ích 1 slot cho cả batch.

**Rationale:** Đường multi đã mode-agnostic (buffer theo region/delay, trần batch theo region, wave 429, drain, `_process_completed` dùng chung); sự khác biệt giữa hai mode là ở cách chấm, không ở cách gửi. Đặt chúng cùng một định nghĩa tránh hai bản logic phải sửa song song.

**Impact on reported results:** `ALPHA_COUNT` của `theme-regular` có thể tăng để chia hết cho kích thước batch (tới 20 với run trộn GLB + non-GLB, hơn nữa khi `FIELD_COUNTS` dài). So sánh với run `theme-regular` cũ phải nêu rõ.

**Sentiment:** 7 - reviewer sẽ hỏi vì sao tổng alpha bị đổi; câu trả lời là batch lock của platform.

## 2026-12-09T18:52:46Z | methodology | score: 7

**Decision:** `theme-regular` never writes `weights.csv` and draws every alpha with the table, exactly like `theme` (`EXPLOIT_MODES`, and `uniform_arm_probability` now reads that constant instead of comparing the string `"theme"`).

**Rationale:** `EXPLOIT_MODES` is the single definition of "reads the table, never teaches it"; the arm share and both write guards (`Functions/pipeline.py:253`, `Functions/submit/dispatcher.py:2096`) read it, so a new mode cannot be half-added.

**Impact on reported results:** the alphas of `theme-regular` are now drawn with weights instead of uniformly, so their distribution differs from earlier `theme-regular` runs. The ledger is still written by the platform-side pipeline; only the weights table is not.

**Sentiment:** 7 - changes which distribution the mode samples from, a reviewer would ask.

## 2026-12-09T20:20:14Z | methodology | score: 7

**Decision:** `regular` now posts MULTI-SIMULATIONS, 4 alphas per batch and at most 4 batches at once, whatever the region (GLB included). A batch is locked on its `(region, delay)` pair and a pair runs ONE batch, so the four batches are four different pairs when the run has that many pairs. A total that is not a multiple of 4 is a configuration error (raise), not silently raised.

**Rationale:** the pair is the unit the platform locks; capping by region would let one region hold every slot. The picker shuffles the ready batches with the project's `IntegerSampler` and takes the first free pair; when every pair is busy it still posts on the least-busy pair (a warning in the trace) so a slot is never idle.

**Impact on reported results:** `regular` alphas are now simulated 4 at a time in one POST instead of one per POST. The draw of an alpha is unchanged.

**Sentiment:** 7 - changes how the mode talks to the platform, and the alignment refusal is a behaviour the operator sees.

## 2026-12-10T09:21:35Z | methodology | score: 8

**Decision:** trần concurrency của đường multi được tách khỏi `SUBMIT_SLOTS` của đường single: đếm theo **batch** ở hai tầng — trần một cặp `(region, delay)` (5 non-GLB / 4 GLB; `regular` 1) và trần toàn run theo nhóm vùng (5 non-GLB / 4 GLB; `regular` 4 toàn run) — thay vì mượn trần 8 simulation của đường single.

**Alternatives considered:**
- Giữ trần toàn cục 8 slot:`theme` ở hai vùng có thể giữ 5+5 batch — vội vượt ngưỡng đã đo gây 504; trần theo simulation cũng không khớp đơn vị mà đường multi tiêu thụ (một batch = một slot).
- Trần cố định một số batch cho mọi vùng: GLB batch chỉ 4 alpha nên cùng một số batch đã là tải khác hẳn non-GLB (10 alpha/batch); nhóm vùng giữ tải có trọng số alpha gần nhau hơn.

**Rationale:** đơn vị platform cấp phát là một simulation, và một batch là đúng một simulation — nên trần phải đếm batch, ở đúng hai tầng mà khoá của platform tạo ra (cặp bị khoá; nhóm vùng là cấu hình vận hành đã đo). `SUBMIT_SLOTS` giữ nguyên cho đường `single`, nơi một thread đúng là một simulation.

**Impact on reported results:** số batch đồng thời tối đa của một run thay đổi (tối đa 9 batch cho `theme`/`theme-regular` khi có cả hai nhóm vùng, thay vì bị chặn ở 8 simulation), nên đốc độ chạy và thời điểm gặp 429 khác các run cũ; phân phối alpha được rút không đổi.

**Sentiment:** 8 - đổi đồng thời là đổi điều kiện đo của mọi số liệu throughput về sau; reviewer sẽ hỏi vì sao trần không còn là 8.

**Tags:** concurrency-limit, multi vs single simulation, submit-dispatcher

## 2026-12-10T14:56:59Z | methodology | score: 7

**Decision:** Ngưỡng SPA là `abs(sharpe) > 1.3` hoặc (`abs(sharpe) > 1.1` và `abs(fitness) > 1.0`), check độc lập với verdict mode ngay sau khi đo metrics hợp lệ.

**Alternatives considered:**
- Giữ `1.58 / 1.4 / 1.0` ban đầu — bị operator đánh giá quá khắt khe, chỉ giữ 416 alpha trên lịch sử hiện có
- Chỉ ghi alpha đạt mode — loại mất alpha bị mode loại nhưng vẫn mạnh theo SPA

**Rationale:** Ngưỡng là lựa chọn của project, không phải ngưỡng platform; hạ xuống `1.3 / 1.1` giữ 554 alpha trên cùng lịch sử `results/` (đo 2026-12-10, 10.391 dòng quét) và SPA độc lập với mode để kho không bị verdict của một mode quyết định.

**Impact on reported results:** Đổi ngưỡng đổi tập alpha trong `SPAlphas/` và mọi thống kê suy từ kho này; không đổi verdict/CSV của run.

**Sentiment:** 7 — ngưỡng là lựa chọn có chủ đích và đổi được, số đo đi kèm ngày đo.

**Tags:** spa-store

## 2026-12-11T18:54:18Z | methodology | score: 8

**Decision:** Mode thứ tư `spa-regular` sinh **alpha thứ cấp** bằng cách trộn hai alpha đã đo của CÙNG một scope trong `SPAlphas/`. Run bị **pin vào đúng một scope** (chọn một lần từ pool của store, không rút lại theo từng alpha), sàn là `SPA_MIN_LEGS = 9` dòng, và alpha sinh ra **không** ghi lại vào `SPAlphas/` cũng **không** vào evolve ledger.

**Alternatives considered:**
- Rút scope theo từng alpha (như các mode khác) — platform khoá `(region, delay)` của một batch, nên một run rút nhiều scope sẽ bị chẻ batch và chỉ số dòng của bảng này không còn là handle của bảng kia.
- Cho phép blend dưới 9 dòng — 8 dòng chỉ có 28 cặp, ít hơn số slot một run tiêu, nên run sẽ đo lại gần như cùng vài blend.
- Ghi lại alpha thứ cấp vào store — vòng phản hồi: run sau sẽ trộn một blend của một blend.
- Ghi ledger cho alpha thứ cấp — `arm` là `secondary`, cache của draw chỉ học từ nhánh `uniform`; dòng ledger của một alpha không rút từ field không dạy được gì về dataset.

**Rationale:** Hai leg đều đã vượt bar SPA của platform, nên phần duy nhất chưa biết là **cách trộn**. Mỗi template mang đúng một weight và tốn hai operator trên hai leg — nên ngân sách operator của mode không bao giờ là ràng buộc. Năm template được chọn vì trên bốn tổ hợp dấu của hai leg, không hai template nào cho cùng thứ tự cross-section (đo), và mỗi band weight là phần của trục nơi blend **không** phải một trong hai leg (corr 1.0000 tại `w = 0`, corr 0.96 khi `w > 2.5`).

**Impact on reported results:** Thêm hai branch `spa_regular_potential_D0/D1` và bốn cột `template, weight, leg_rows, leg_sharpe` (append cuối, không chèn giữa) vào CSV kết quả. Các mode khác để bốn cột này rỗng. Không đổi verdict, ngưỡng hay ledger của `theme`, `regular`, `theme-regular`.

**Sentiment:** 8 — quyết định reviewer sẽ hỏi (pin scope, sàn 9, cấm ghi ngược), kèm số đo cho từng band weight và ảnh hưởng trực tiếp tới file kết quả.

**Tags:** secondary-alpha, spa-store, batch-alignment

## 2026-12-12T18:20:00Z | methodology | score: 7

**Decision:** Template của alpha thứ cấp được tách thành **hình dạng × gia số**: 5 hình dạng (cộng có trọng số, nhân-gate hai chiều, `signed_power` hai chiều, và một phép pha hệ số do gate quyết định) × 4 gia số `G ∈ [1, 2]` (`ts_rank`/`rank` trên `reverse(returns)` và trên `cap`) = 20 template.

**Alternatives considered:**
- Giữ 5 template và chỉ tăng số cặp — số cặp bị chặn bởi số dòng của store, không tăng được.
- Chỉ nhân bản mỗi hình dạng với nhiều weight rời rạc — weight là biến liên tục, nhưng cùng một hình dạng với weight khác vẫn là cùng một giả thuyết kinh tế, chỉ khác độ lớn.
- Gate âm hoặc gate vượt `[1, 2]` — gate cắt 0 thì đổi dấu vị thế theo từng mã và phá thứ tự mà leg mang.

**Rationale:** Gia số nằm trong `[1, 2]` nên nó chỉ co giãn, không bao giờ đảo dấu: mỗi template là một alpha "cùng dấu" với leg, và chiều của thông tin mới là thứ phân biệt các template. `returns` và `cap` được đo là hữu dụng và thuộc dataset có sẵn ở mọi scope của ASI.

**Impact on reported results:** Không đổi verdict/ngưỡng/ledger. Cột `template` của CSV có tên mới (`T2_C` thay cho `B1_gate`), nên file cũ và file mới không cùng namespace tên template.

**Sentiment:** 7 — reviewer sẽ hỏi tại sao gate bị giới hạn `[1, 2]` và tại sao `T5` không có weight; đáp án nằm ở dấu và ở `2 - G ≥ 0`.

**Tags:** secondary-alpha

## 2026-12-13T07:14:29Z | methodology | score: 8

**Decision:** Giữ `hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M` (dòng 14 của `Functions/generation/llm/models.py`) làm model inference duy nhất, vì tốc độ là yêu cầu bắt buộc. Prose do model viết (hypothesis / implementation) được chấp nhận chỉ khi qua `_valid` + `_is_instruction`; nếu không thì dùng đoạn tất định (`_deterministic_hypothesis`, `factual_implementation`).

**The problem, as measured today (6 template: T1_A, T2_C, T4_C, T7_E, T9_E, T12_J):**
- Model 230M hỏng theo ba kiểu: chép lại chỉ dẫn trong prompt ("3 to 6 complete sentences, from the outermost call inwards."); chép lại câu ví dụ của prompt dù nó nói về alpha khác; bịa tên field không có trong payload ("analyst sentiment", "valuation percentiles" khi dữ liệu chỉ có `imb5_score`, `cap`, `returns`).
- Tỉ lệ hợp lệ sau khi đo: H 0/6, I 1/6; cột "grounded" (có nêu field thật) còn thấp hơn.
- Đã thử và không cải thiện: temperature 0.1 / 0.2 / 0.6 / 0.8; top_p 0.9 + top_k 40; repeat_penalty 1.15; seed cố định; stop token; prompt ngắn; prompt có one-shot; prompt mở đầu bằng ví dụ; placeholder fill-in; schema đảo thứ tự (hypothesis trước implementation); `fields_used` bắt buộc điền trước.
- Đã thử và có cải thiện cục bộ nhưng không đủ: "anchor" (bắt khai fieldid) cho H 6/6 nhưng chỉ 2/6 grounded; example-first cho hợp lệ hình thức cao nhưng model chép nguyên văn ví dụ.
- Kiểm tra chéo: `num_ctx=2048` làm Ollama trả 400 (request 2597 token), nên 8192 là bắt buộc, không phải sở thích.

**What was changed in code (already done, keep):**
- `Functions/generation/llm/builder.py` — `_valid(text, fields=None)` thêm điều kiện "phải nhắc ít nhất một field thật, so khớp như identifier nguyên vẹn"; `explain` truyền tập fieldid thật vào cho cả H và I. Đây là thứ chặn được kiểu hỏng "bịa field".
- `Functions/generation/llm/readable.py` — `first_sentence` cắt bằng dấu chấm thay vì để lại `...` lửng.
- `Functions/generation/llm/models.py` — một factory `local_llm(temperature=TEMPERATURE)`.

**Open question for the next agent:** làm sao để một model 230M hoặc nhỏ hơn viết được H và I hợp lệ *và grounded* trên payload thật. Hai hướng chưa thử: (a) tách việc thành nhiều call ngắn (mỗi call một câu hỏi hẹp, ví dụ chỉ điền một field một lúc); (b) tự sinh câu từ AST nhưng để model chỉ chọn/thứ tự ý (một bài toán chọn lựa nhỏ thay vì sinh văn). Hướng đã đo là không hiệu quả: chỉnh sampling và chỉnh độ dài prompt.

**Impact on reported results:** Không đổi verdict, ngưỡng hay ledger. Output comment có thể rơi về bản tất định nhiều hơn trước.

**Sentiment:** 8 — reviewer sẽ hỏi vì sao model nhỏ cho prose kém; đáp án là giới hạn của model, có số đo, và hướng đi tiếp được ghi lại.

**Tags:** model-selection, data-provenance

## 2026-12-18T10:55:00Z | methodology | score: 7

**Decision:** The alpha's facts are extracted once, from the AST and the catalog, and both the readable comment and the three-line description render from that one representation (`readable.semantic_facts`); the hypothesis candidates are drawn from the same fields.

**Alternatives considered:**
- Keep the comment on the AST and the description on the profile, and only add a consistency test between them — rejected, the two sources can drift silently and a test can only catch the drift after it happened; one source makes disagreement impossible by construction.
- Merge the two into a generic fact framework with its own model classes — rejected, the spec asks to extend `ast_facts`, and a new abstraction would have one consumer set and no second use.
- Infer the economic mechanism from the field id when the catalog description is missing — rejected: a field id is a name, not a measurement; the id `returns` can point to a listing count, so the description is quoted and a missing one stays explicitly unknown.

**Rationale:** The AST is what the expression is; the profile is how it was built. When they disagree the AST is the authority, so the shared facts follow the AST and the metadata is attached by field id. Missing facts are recorded as `unknowns` rather than omitted, so "the catalog does not say" is a stated fact and not a silence a renderer could fill with a guess.

**Impact on reported results:** None on any simulation or metric; this changes only the text attached to an alpha. It can change a description's field list when the profile and the AST disagree, which is the intended correction.

**Sentiment:** 7 — removes a silent-contradiction class between two artifacts of the same alpha, with the public interfaces unchanged.

## 2026-12-19T20:30:00Z | methodology | score: 8

**Context:** Phase 1 Round 4 của Humanization V2, đánh giá LFM2.5-230M có viết được mô tả alpha đúng tính toán hay không.

**Decision:** Coi semantic verbalization là test quyết định: nếu model thất bại với computation đã viết tay bằng lời (oracle input đã đối chiếu từng dòng với step list) thì một framework verbalization tự động không thể sửa được vấn đề. Kết quả 0/36 đúng tính toán dẫn tới NO-GO.

**Alternatives considered:**
- Xây framework verbalization trước rồi mới đo — bị loại: nếu input tốt nhất (viết tay, đã kiểm) thất bại thì framework chỉ thêm phần có thể sai.
- Đổi sang model lớn hơn để cứu Phase 1 — bị loại: đề bài cấm và không phải việc của round này.
- Đo thêm round với prefill/scaffold khác — bị loại: Round 3 đã đo và thất bại.

**Rationale:** Tách hai câu hỏi "model có hiểu computation bằng lời không" và "prompt có trình bày computation tốt không". Probe cho thấy model hiểu một bước nhưng mất facts qua nhiều bước, nên giới hạn nằm ở retention/suy luận của model, không ở cách trình bày.

**Impact on reported results:** Phase 1 humanization kết luận NO-GO; không đổi số nào của simulation hay pipeline.

**Sentiment:** 8 — kết luận âm nhưng được rút ra từ input đã kiểm tay thay vì từ prompt tự viết, nên một reviewer có thể tái lập lập luận.

## 2026-12-20T01:02:40Z | methodology | score: 7

**Decision:** Hạ sàn khám phá của draw từ `DRAW_FLOOR = 0.05` xuống `0.02`; giữ nguyên `DEFAULT_NOISE = 1.0` và không thêm shrinkage về tầng cha.

**Alternatives considered:**
- Hạ `DEFAULT_NOISE` (0.3) hoặc dùng noise gộp theo tầng — bị loại: P(top-5) chỉ 0.062 → 0.069 (pooled: 0.044), nằm trong nhiễu.
- Shrinkage hậu nghiệm về trung bình tầng cha (k = 1, 2) — bị loại: làm tệ hơn rõ rệt, P(top-5) 0.062 → 0.022 vì kéo mọi ứng viên về trung bình chung.
- Beta Thompson sampling (nhị phân hoá reward quanh ngưỡng) — bị loại: reward là khoảng cách liên tục có dấu, nhị phân hoá mất đúng phần thông tin docstring `reward_of` nói là có tác dụng; và nó không giải quyết phương sai.
- Sàn tương đối theo tổng khối lượng softmax (5%) — tương đương về hiệu quả (P(top-5) 0.197) nhưng là thay đổi lớn hơn về ngữ nghĩa, nên chưa làm.

**Rationale:** Sàn tuyệt đối 0.05 chia một share lớn cho hơn 400 ứng viên, nên phần lớn xác suất rơi vào các mục không phân biệt được. Đo trên chính sổ, hạ sàn là thay đổi duy nhất tăng chất lượng mục được chọn. Không hạ sâu hơn (0.005/0.001) vì `theme`/`theme-regular` có arm đều = 0, sàn là exploration duy nhất của chúng.

**Impact on reported results:** Đổi phân phối draw trong weighted arm, nên alpha sinh ra sẽ khác (không đổi reward, validator hay gate). Không có kết quả nào đã báo cáo bị tính lại.

**Sentiment:** 7 — một quyết định định lượng có bằng chứng offline, nhưng lợi ích thật chỉ xác nhận được qua run tiếp theo.

**Tags:** draw-floor, thompson-sampling

## 2026-12-22T16:39:23Z | methodology | score: 7

**Decision:** `regular` cũng được **tự động nâng** tổng alpha lên bội số của 4 (batch size của nó), thay vì bị từ chối. `_align_batch_total` (`Functions/trigger/knobs.py`) không còn nhánh `raise` riêng cho `regular`: mọi mode trong `MULTI_SIMULATION_MODES` đi cùng một đường `const.align_alpha_total`, và lần nâng được ghi vào `ALPHA_TOTAL_ALIGNED` để run in ra `Total alpha: X → Y`.

**Alternatives considered:**
- Giữ từ chối như quyết định 2026-12-09 (`regular` là multi 4 alpha/batch, tổng không chia hết cho 4 là lỗi cấu hình) — rejected: cùng một vấn đề (batch dở ở cuối run) mà các mode khác đã giải bằng cách nâng; từ chối bắt operator tự nhân `len(FIELD_COUNTS) × ALPHA_COUNT` rồi đoán bội số, đúng gánh nặng đã bị bác ở entry 2026-12-08T07:02:29Z.
- Nâng nhưng không báo — rejected: đổi số alpha operator yêu cầu mà không nói là vi phạm nguyên tắc "thay đổi phải hiện ra" của entry 2026-12-08T07:02:29Z; run vẫn in `Total alpha: X → Y`.
- Chỉ nâng khi tổng chia hết cho `len(FIELD_COUNTS)` sau khi nâng — không cần: `align_alpha_total` đã nhân bước với `LCM(divisor, field_count)` nên `ALPHA_COUNT` luôn là số nguyên.

**Rationale:** Batch size của `regular` là 4 ở mọi region, nên `multi_batch_divisor` chỉ trả về 4; `align_alpha_total` xử lý sẵn phần còn lại. Việc từ chối là một quy ước nội bộ, không phải ràng buộc của platform: platform nhận batch dở, nó chỉ tốn một slot cho một batch không đầy. Thống nhất ba mode về một quy tắc dễ nhớ hơn "theme nâng, regular từ chối".

**Impact on reported results:** Một run `regular` có tổng không chia hết cho 4 giờ chạy **nhiều alpha hơn** operator yêu cầu (ví dụ 10 → 12, `ALPHA_COUNT` 5 → 6 với `FIELD_COUNTS=(2,)`), và con số đó nằm trong log. So sánh với run `regular` cũ phải nêu rõ cấu hình thực tế. Giá trị số của từng alpha không đổi.

**Sentiment:** 7 — một quyết định đã đảo ngược; reviewer sẽ hỏi vì sao `regular` khác ba mode kia trước đây.

**Tags:** batch-alignment, direct-execution
## 2026-12-22T18:34:58Z | methodology | score: 7

**Decision:** `NUM_BATCH` (webmail knob) sets the concurrent batch count of every multi mode except `regular`: default 5 non-GLB / 4 GLB, ceiling 8 non-GLB / 4 GLB, and a value above the ceiling is CLAMPED, never a reason to refuse the mail. `regular` keeps its fixed 4 x 4 behaviour. The three single-region modes (`theme`, `theme-regular`, `spa-regular`) use only the FIRST region the mail names.

**Alternatives considered:**
- Refuse the mail when `NUM_BATCH` is above the ceiling: rejected by the operator — a config mistake must not cost the run.
- Clamp only in the mail parser: rejected, the region may be decided later (empty `REGION` draws from the catalog), so the dispatcher clamps per region group as well.
- Cut `REGION` for every mode: rejected, `regular` empties the knob anyway and its cap is not per region group.

**Rationale:** the platform allocates one simulation per batch, and its measured ceiling is 8 simulations; GLB is run 4 x 4 by the community. A knob may go below the ceiling but never above it, so the guard is a `min` and not a refusal. One region per run for the three modes follows from the batch lock on `(region, delay)`: a run drawing several regions splits its batches, and the operator said these modes are single-region by decision.

**Impact on reported results:** a run with `NUM_BATCH` set holds a different number of batches at once, so throughput and the moment a 429 is met change; the alpha distribution does not. The region cut changes WHICH scopes an existing mail covers when it names several — the operator asked for exactly that.

**Sentiment:** 7 — a platform-facing guard whose failure mode (a stopped run) is what the decision avoids.

**Tags:** concurrency-limit, submit-dispatcher

## 2026-12-30T06:20:58Z | methodology | score: 8

**Decision:** Recipe là mẫu hình có sẵn thay **trực tiếp** lượt rút operator ngẫu nhiên tại `_leaf` (U: 1 matrix, G: 1 matrix + `group_id` ép `mode=1`) và `_join_round` (B: 2 matrix), mỗi chỗ xác suất 50/50; `POST_WRAPPERS` vẫn bọc `0..2` trên root sau join như hiện tại. Không tách nhánh cấp alpha, không tắt post-wrap, không recipe VECTOR (VECTOR trả scalar). Phân loại theo số matrix input + GROUP lấy từ `operator_builders.py`; chấp nhận 31/30/20 = 81 ứng viên mới thay vì padding GROUP tới 30.

**Alternatives considered:**
- Tách nhánh 50/50 cấp alpha (recipe thì dừng, không `_post_wrap`): loại — mất tầng biến đổi tín hiệu tổng hợp và lệch phân phối theo độ dài recipe.
- Coin 50/50 độc lập ở root cho `_post_wrap`: loại — operator muốn giữ nguyên `POST_WRAPPERS`.
- Padding 10 biến thể GROUP đổi input/`mode` để đủ 30: loại — near-duplicate, vi phạm yêu cầu diversity không duplicate.

**Rationale:** Mỗi recipe trả node đúng hình dạng `_leaf`/`_join_round`, nên `_walk`, `_tree_profile`, `_replay` và `replicate` không đổi format; evaluation protocol (decay/neutralization/truncation, `operator_limit`, Power Pool) giữ nguyên. Nguồn công thức từ Kakushadze [101 Formulaic Alphas](https://arxiv.org/abs/1601.00991) và *Finding Alphas*, đã red-team trùng operator multiset/formula shape với 46 mẫu cũ.

**Impact on reported results:** Thay đổi phân phối cấu trúc expression sinh ra (50% thay random draw bằng mẫu hình có nguồn), không đổi protocol đo; mọi so sánh trước/sau phải ghi rõ cơ chế sinh đã đổi.

**Sentiment:** 8 — quyết định định nghĩa lại khối xây dựng của bộ sinh, ảnh hưởng trực tiếp đến mọi expression về sau và là câu trả lời cho "reviewer hỏi tại sao recipe không tắt post-wrap".

**Tags:** recipe-generation, operator-diversity, post-wrappers
