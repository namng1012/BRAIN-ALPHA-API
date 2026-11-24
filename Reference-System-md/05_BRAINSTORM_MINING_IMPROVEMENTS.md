# 05 — BRAINSTORM: Hệ thống heuristic cho `Brain-Alpha-API`

> **Nguồn phân tích:** code `Functions/` + `main.py` của project này. Không đọc `results/`, không
> đọc archive, không dùng bất kỳ số liệu lịch sử nào. Mọi phát biểu về hành vi hiện tại đều kèm
> trích dẫn `file:line` — đọc được trong code, không suy diễn từ output.
> **Nguồn ý tưởng:** `Reference-System/` — mọi đề xuất trong file này đều truy được về một
> implementation cụ thể trong các repo tham khảo. Bảng ánh xạ đầy đủ ở **Phần 0.1**.
> **Mục tiêu:** thiết kế một hệ thống có **dạng của heuristic** (heuristic seeding) để sinh ra
> nhiều alpha submit được hơn.
> **Ngày:** 2026-11-22. **Trạng thái:** thiết kế, chưa implement.

---

## Phần 0 — Định nghĩa "dạng của heuristic" trong bối cảnh này

Trong `Functions/generation/expression_builder.py`, có **một điều đáng chú ý**: phần lớn logic
"khôn ngoan" của project **đã được viết dưới dạng heuristic có đo đạc kèm theo**, chứ không
phải dưới dạng quy luật cứng:

| Heuristic | Nơi định nghĩa | Dạng của nó | Ý tưởng lấy từ (`Reference-System/`) |
|---|---|---|---|
| Trọng số neutralization | `expression_builder.py:309-321` | Trọng số từ **giá trị kỳ vọng** của gate score, không phải đều | `worldquant-alpha-mining/wq_pipeline/fitness.py:96-133` (phạt constraint liên tục) + `miners/hypothesis_search/acquisition.py:316-317` (trọng số auditable) |
| Dải decay theo family | `expression_builder.py:235-239` | Dải đo trên held-out halves, **pre-registered** | `worldquant-alpha-mining/wq_pipeline/marginal.py:156-167` (decay là lever của near-miss) |
| Dải truncation theo family | `expression_builder.py:257-261` | Dải đo trên held-out halves, **pre-registered** | `worldquant-alpha-mining/wq_pipeline/marginal.py:168-169` (`trunc=0.08` là lever) |
| Pool biến đổi theo mức | `expression_builder.py:428-438` | Thang 5 mức, giảm dần chất lượng pool khi vượt budget | `worldquant-alpha-mining/miners/gp_tree/grammar.py` (typed grammar, pool hạn chế theo log lỗi thật) |
| Family transform cho lá đọc lại field | `expression_builder.py:56-77`, `:1084-1114` | Ép hai lá đọc cùng field phải hỏi hai câu khác nhau | `worldquant-alpha-mining/wq_pipeline/fingerprints.py:125-146` (core skeleton = peel wrapper) |
| Contrast join khi hai lá cùng field | `expression_builder.py:147-149` | Ưu tiên `subtract`/`divide` 70% khi so sánh hai lá cùng nguồn | `worldquant-alpha-mining/wq_pipeline/marginal.py:146-149` (neutralization swap là lever rẻ nhất) |
| Scale-sensitive join → rank trước | `expression_builder.py:153-160` | Sửa lỗi scale 1e9 vs 1e-2 | `worldquant-alpha-mining/miners/gp_tree/grammar.py` (loại operator theo log lỗi thật, không theo docs) |
| Field reuse probability | `expression_builder.py:92` | 0.3 — một lá được đọc lại field của lá khác | `worldquant-alpha-mining/wq_pipeline/fingerprints.py:148-161` (đổi tên field = cùng skeleton) |



### 0.1 Bảng ánh xạ: ý tưởng trong file này lấy từ đâu

Cột **Nguồn** là *implementation cụ thể trong `Reference-System/`* đã đọc và trích dẫn — mở file
đó ra là kiểm chứng được ngay. Cột **Vị trí dùng** là nơi ý tưởng đó được đề xuất áp dụng.

| # | Ý tưởng trong file này | Nguồn trong `Reference-System/` | Vị trí dùng |
|---|---|---|---|
| **I1** | Ledger SQLite append-only, đọc-nhiều-ghi-nhiều | `worldquant-alpha-mining/wq_pipeline/ledger.py:46-60` — bảng `simulations` lưu `settings` + `metrics` + `status` dạng JSON | `Functions/heuristic/ledger.py` (mới) |
| **I2** | Identity = (expression chuẩn hóa, settings key) | `worldquant-alpha-mining/wq_pipeline/history_repo.py:12-16`, `:51-57` — `IDENTITY_SETTINGS` gồm 11 khoá, 4 khoá đầu là market stratum | khoá của ledger (§4.1) |
| **I3** | Outcome taxonomy: transient ≠ alpha tệ | `worldquant-alpha-mining/wq_pipeline/history_repo.py:60-73` — 9 lớp `OUTCOME_*`, `TRANSIENT_OUTCOMES` gồm 4 lớp | cột `passed` của ledger (§4.7) |
| **I4** | Check-level status tách khỏi simulation outcome | `worldquant-alpha-mining/wq_pipeline/history_repo.py:75-80` — `CHECK_METRICS_BELOW` / `CHECK_FAIL` / `CHECK_CORR_REJECT` / `CHECK_PASS` | phân loại nhánh phản hồi (§4.6) |
| **I5** | Thompson Sampling chọn ứng viên | `worldquant-miner/generation_two/evolution/advanced_bandits.py:41-75` — `ThompsonSamplingArm.sample()` = `np.random.beta`; `:91-108` — `select_arm` | `HeuristicLedger.choose` (§4.3) |
| **I6** | Bandit phân cấp theo chiều quyết định | `worldquant-miner/generation_two/evolution/advanced_bandits.py:134-165` — `HierarchicalContextualBandit`, levels `region/strategy/persona/operator` | 15 decision point D1–D15 (§4.5) |
| **I7** | Feedback tích luỹ theo family, có attribution heuristic | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:1-18` — attribution bằng core-operator subset + field role; `:66-80` — `FamilyFeedback` 7 bộ đếm | khoá ledger theo family (§4.1) |
| **I8** | Novelty theo data-source (share của ACTIVE set) | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:320-376` — `load_active_occupancy` → `cat_share`; `:379-397` — `card_source_novelty` = 1 − share | chiều `field_family` (§4.5 D5) |
| **I9** | Prior tĩnh là trạng thái mặc định, có fallback | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:400-433` — 4 thành phần auditable, có prior khi chưa quan sát | quy tắc "prior là mặc định" (§4.9) |
| **I10** | Điều kiện dừng theo bằng chứng | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:117-134` (`gate_stalled`), `:105-116` (`corr_saturated`), `:97-104` (`exhausted`) | kill criterion của G1–G3 (§4.9) |
| **I11** | Near-miss: sửa **đúng chiều** nguyên nhân | `worldquant-alpha-mining/wq_pipeline/marginal.py:121-180` — `make_variants`: `sharpe` → neutralization swap; `fitness` → decay **hoặc** neutralization tùy turnover | bảng biến thể phản hồi (§4.6) |
| **I12** | Ngưỡng "near-miss" hẹp theo từng chiều | `worldquant-alpha-mining/wq_pipeline/marginal.py:56-63` — `MARGINS`: sharpe 0.15, fitness 0.15, turnover_high 0.10, turnover_low 0.005 | điều kiện kích hoạt biến thể (§4.6) |
| **I13** | Đường nâng dần chất lượng của biến thể | `worldquant-alpha-mining/wq_pipeline/marginal.py:110-119` — `window_variant` scale 2.0/0.5; `:176-179` — universe lever **được thêm sau** settings | thứ tự ưu tiên biến thể (§4.6) |
| **I14** | Fitness gap là returns-driven khi turnover < floor | `worldquant-alpha-mining/wq_pipeline/marginal.py:43-45` — `FITNESS_TURNOVER_FLOOR = 0.125`; `:153-166` | suy luận chiều decay (§4.6) |
| **I15** | Core skeleton hash (bất biến dưới phép bọc) | `worldquant-alpha-mining/wq_pipeline/fingerprints.py:125-146` — `core_expression` peel wrapper; `:148-161` — `core_skeleton_hash` thay field bằng `FIELD` | khoá ledger không phụ thuộc wrapper (§4.1) |
| **I16** | Dedup nhiều lớp: expression / skeleton / occupied core | `worldquant-alpha-mining/wq_pipeline/fingerprints.py:164-180` — `Deduper` ba lớp độc lập | chống lặp trong ledger (§4.1) |
| **I17** | Pre-screen bằng ACTIVE occupancy **trước** khi mô phỏng | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:320-329` — snapshot chỉ-đọc, thiếu thì degrade về rỗng (trung tính) | bảng `attempts` (§4.1) |
| **I18** | Fail-closed: metric thiếu → không phải pass | `worldquant-alpha-mining/wq_pipeline/fitness.py:55-62` — `metrics_complete`; `:96-99` — `FAILED_REWARD` | §4.4 (không học từ quan sát thiếu) |
| **I19** | Phân loại "hot / cold" operator theo độ phổ biến | `worldquant-miner/generation_two/skeleton_factory.py:292-313` — `_HOT_OPS`/`_COLD_OPS`; `:316-327` — `_classify_skeleton`; `:365-377` — `sample_skeleton(cold_ratio=0.90)` | chiều D7/D8 (§4.5) |
| **I20** | Evaluator cục bộ sàng lọc trước khi tốn quota | `quant-alpha-automation/src/alpha_engine/expression_parser.py:47-58`; `src/alpha_engine/metrics.py:28-42`, `:75-89` | **không đưa vào** — xem `Reference-System-md/06` §11, §12 |
| **I21** | Multi-agent chỉ là lớp presentation | `quant-alpha-automation/src/agents/orchestration_agent.py:40-56` | **không đưa vào** — `06` §12 mục 12 |
| **I22** | Feedback score **không bao giờ** trở thành nhãn đo | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:16-17` — "The acquisition score NEVER becomes a measured label" | §4.3 — TS chỉ sắp xếp thứ tự sinh |

> **Cách đọc bảng này:** cột "Nguồn" là **đường dẫn đầy đủ từ gốc `Reference-System/`**. Mở
> file đó, tới đúng dòng `file:line` là thấy implementation gốc. Ví dụ `I11` →
> `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:121-180` — hàm
> `make_variants()` sinh biến thể theo chiều deficiency; đó là bản gốc của bảng "biến thể theo
> nhánh phản hồi" ở §4.6.
>
> Các repo được dùng làm nguồn:
> - `Reference-System/worldquant-alpha-mining/` — pipeline thật, có ledger + audit + near-miss tuner
> - `Reference-System/worldquant-miner/` — bandit/Thompson Sampling, hot-cold operator
> - `Reference-System/wq-alpha-research/` — kiến thức domain (pass rate theo họ dữ liệu,
>   bằng chứng daily-return correlation) — chi tiết ở `Reference-System-md/03`
> - `Reference-System/quant-alpha-automation/` — evaluator cục bộ + multi-agent (phần bị loại)
>   — chi tiết ở `Reference-System-md/06`

### 0.2 Phần nào **không** lấy từ đâu — và phải tự nghĩ ra

Để trung thực với yêu cầu "biết đã lấy idea từ đâu", ghi rõ phần nào **không** có tiền lệ:

| Ý tưởng | Không lấy từ đâu | Vì sao phải tự nghĩ |
|---|---|---|
| Ranh giới **loại A / loại B** (heuristic bắt buộc-đúng vs heuristic học được) | Không có trong repo nào | Cả 4 repo đều **không phân biệt** loại này — họ coi mọi tham số là có thể điều chỉnh. Đây là ranh giới an toàn riêng của project này. |
| Quy tắc **"prior là trạng thái mặc định, heuristic chỉ thay thế prior khi đủ bằng chứng"** | `acquisition.py:400-433` **trộn** 4 thành phần, không thay thế | Repo tham khảo blend score; project này cần **fallback** an toàn về hằng số cũ. Là biến thể có chủ đích. |
| **Ledger theo chiều quyết định** (region / universe / field_family / n_fields) thay vì theo hypothesis card | `acquisition.py:66-80` gom theo **card family** | `Brain-Alpha-API` **không có** khái niệm hypothesis card — nó có `ExpressionBuilder`. Phải ánh xạ lại. |
| Điều kiện **≥ 12 quan sát** mới được ưu tiên | `advanced_bandits.py:64-66` cập nhật Beta ngay lần đầu | Bandit chuẩn **không có** ngưỡng khởi đầu. Cần thêm để tránh học trên 3 mẫu. |
| **Ưu tiên `field` (data-source) hơn `operator`** | `acquisition.py:379-397` đã có source novelty nhưng chỉ là *một điểm cộng trong score* | Việc biến nó thành **phân phối draw** (thay vì điểm cộng) là của project này. |

**Đây chính là "dạng của heuristic" của project.** Mỗi heuristic đều có:
1. một **rationale** viết bằng chữ trong comment;
2. một **phạm vi** (family / pool / level) mà nó áp dụng;
3. một **cơ chế fallback** khi heuristic không khả thi với budget hiện tại.

Vấn đề: các heuristic này hiện **chỉ tồn tại ở tầng cấu trúc** (expression shape). Chúng **không
tồn tại ở tầng nội dung** (field nào, family nào, neutralization nào) — và đó mới là tầng quyết
định alpha có ra được hay không.

> **Luận định trung tâm của file này:**
> `Brain-Alpha-API` đã có **heuristic ở tầng cú pháp** nhưng **thiếu heuristic ở tầng phân bổ
> ngân sách**. Mỗi lần chạy, hệ thống dùng **cùng một prior cố định** cho mọi alpha: cùng trọng
> số neutralization, cùng dải decay, cùng phân phối field từ toàn bộ catalog. Không có gì trong
> code cho biết "lần trước, family X trên region Y đã thất bại" — nên hệ thống **không có khả
> năng học**.

---

> **Nguyên tắc khi viết file này:** mỗi đề xuất phải truy được về **một implementation cụ thể**
> đã đọc và kiểm chứng. Nếu không tìm được, mục đó nằm ở bảng này — **không** được trình bày
> như đã có tiền lệ. Đó là lý do bảng này tồn tại: nó là phần trung thực nhất của file.

## Phần 1 — Bản đồ code: heuristic đang sống ở đâu

### 1.1 Chuỗi dữ liệu của một lần chạy

```
main.py:684  config = {...}                     # 15 knob, gồm REGION=['GLB']
    │
    ├─ main.py:820  _run_the_pipeline(...)
    │      │
    │      └─ Functions/pipeline/pipeline.py:130  RunPipeline.run(...)
    │             ├─ pipeline.py:153  CatalogBuilder(MIN_COVERAGE, MAX/MIN_VALUE_SCORE)
    │             ├─ pipeline.py:208  builder.run(data)          # cache 44 scope
    │             ├─ pipeline.py:234  expressions = builder...   # pool
    │             ├─ pipeline.py:260  logic.start_dispatcher(guard, progress)
    │             └─ pipeline.py:275  logic.generate_alphas(...)
    │                    │
    │                    ├─ main.py:566  ProcessPoolExecutor(workers=16)
    │                    └─ main.py:577  pool.submit(AlphaWorker.generate, n)
    │
    └─ Functions/generation/alpha_worker.py
           └─ ExpressionBuilder.build(...)  → FASTEXPR text
                  └─ Functions/submit/dispatcher.py  SubmitDispatcher
                         ├─ queue_reverse (priority)  dispatcher.py:55
                         ├─ queue_normal              dispatcher.py:56
                         └─ _process_alpha            dispatcher.py:548
                                └─ save_results → results/*.csv
```

> **Nguồn (vì sao map này dừng ở `save_results` — vì đó cũng là nơi repo tham khảo dừng):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:1-16` — `HistoryRepo` là
> **tầng đọc** nằm *trên* simulator/submit, gom lịch sử từ nhiều nguồn về một view chung.
> Trong map trên, `save_results` là điểm tương ứng — và thiếu đúng là tầng đọc đó.
> `Reference-System/worldquant-alpha-mining/wq_pipeline/audit.py:150-189` là ví dụ về tầng đọc
> đó: nó **đọc lại** PnL của các alpha ACTIVE đã lưu, để kiểm tra tương quan.

### 1.2 Các điểm quyết định (decision points) — nơi một heuristic có thể cắm vào

Đây là bản đồ **chính xác** các nơi code hiện ra quyết định. Mỗi dòng là một candidate điểm
chèn của một heuristic.

| # | Quyết định | Hàm / dòng | Hiện tại | Heuristic nên thay | Nguồn ý tưởng (`Reference-System/`) |
|---|---|---|---|---|---|
| **D1** | Region của run | `main.py:729` `REGION: ['GLB']` | **hard-coded** | chọn theo hiệu suất lịch sử | `wq_pipeline/history_repo.py:51-57` (`STRATUM_SETTINGS` — region là tầng trên cùng của khoá) |
| **D2** | (region, delay) pair | `main.py:404-431` | uniform trong region | chọn theo hiệu suất lịch sử | `wq_pipeline/history_repo.py:51-57` (market stratum) |
| **D3** | Universe của **từng alpha** | `expression_builder.py:481-490` | uniform trong pair | chọn theo hiệu suất lịch sử | `wq_pipeline/marginal.py:74-82` (`UNIVERSE_NEIGHBORS` — lane liền kề trên breadth ladder) |
| **D4** | Loại field (MATRIX/VECTOR) | `expression_builder.py:524-525` | **coin flip 50/50** | theo độ hiếm của loại trong scope | `miners/hypothesis_search/acquisition.py:320-376` (`cat_share` — tần suất theo nhóm) |
| **D5** | Field nào trong catalog | `catalog/data.py:386-389` | **uniform trong drawable rows** | theo novelty + giá trị field | `miners/hypothesis_search/acquisition.py:379-397` (`card_source_novelty` = 1 − share của ACTIVE) |
| **D6** | Số field / expression | `main.py:737` `FIELD_COUNTS: (2,3)` | cố định | theo operator budget đã học | `miners/hypothesis_search/acquisition.py:1-18` (attribution theo card + field role) |
| **D7** | Family transform của lá | `expression_builder.py:56-77` | uniform trong family | theo family nào đã thắng gần đây | `worldquant-miner/generation_two/skeleton_factory.py:292-327` (`_HOT_OPS`/`_COLD_OPS`) |
| **D8** | Toán tử join | `expression_builder.py:100-118` | uniform | theo toán tử đã thắng | `skeleton_factory.py:316-327` + `:365-377` (`sample_skeleton(cold_ratio=0.90)`) |
| **D9** | Neutralization | `expression_builder.py:309-321`, `:584-604` | trọng số **tĩnh** | trọng số **động** theo lịch sử | `wq_pipeline/marginal.py:146-149` (neutralization swap là lever rẻ nhất) |
| **D10** | Decay | `expression_builder.py:235-239`, `:563-582` | dải **tĩnh** theo family | dải **động** theo lịch sử | `wq_pipeline/marginal.py:153-167` (decay là lever khi gap không returns-driven) |
| **D11** | Truncation | `expression_builder.py:257-261`, `:606-634` | dải **tĩnh** theo family | dải **động** theo lịch sử | `wq_pipeline/marginal.py:167-169` (`trunc=0.08`) |
| **D12** | Có lặp lại field không | `expression_builder.py:92`, `:1064-1072` | **xác suất cố định 0.3** | theo hiệu quả đo được | `wq_pipeline/fingerprints.py:148-161` (đổi tên field = cùng skeleton → biến thể rẻ) |
| **D13** | Có contrast join không | `expression_builder.py:149` | **xác suất cố định 0.7** | theo hiệu quả đo được | `wq_pipeline/marginal.py:146-149` (lever theo tình huống, không phải theo tỷ lệ cố định) |
| **D14** | Bao nhiêu wrapper trên lá | `expression_builder.py:1215-1217` | uniform `0..max_wrappers` | theo hiệu quả đo được | `wq_pipeline/fingerprints.py:125-146` (peel wrapper) + `:164-180` (`Deduper` chặn expression dưới mọi settings) |
| **D15** | Reverse khi sai dấu | `dispatcher.py:610-619` | ngưỡng cố định `-1.0` | ngưỡng động theo lịch sử | `wq_pipeline/marginal.py:56-63` (`MARGINS` — ngưỡng hẹp theo chiều, thay vì một ngưỡng chung) |

> **Nguồn (vì sao có đúng 15 điểm cắm như này):**
> `Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py:134-165` —
> `HierarchicalContextualBandit` với levels `['region', 'strategy', 'persona', 'operator']` và
> `select_path()` đi **tuần tự** từng level, mỗi level một bandit riêng. Bảng trên là cùng
> một ý tưởng, hiện thực hoá cho decision point thật của `Brain-Alpha-API`.
>

**Và điểm mấu chốt để không phá vỡ hiện tại**: mọi `choose()` phải có **đường thoát an toàn**
trả về giá trị hằng số cũ khi ledger rỗng, ledger hỏng, hoặc chưa đủ quan sát. Đây là **một
thay đổi additive**, không phải một rewrite.



### 1.3 Những gì code **không** có

Đọc toàn bộ `Functions/` và `main.py`, không tìm thấy:

- ❌ **Không có bất kỳ đọc nào từ `results/` trong đường sinh expression.** `ResultStore` chỉ
  **ghi** (`result_store.py:87-124`). Không có đường đi từ kết quả về lại bộ sinh.
- ❌ **Không có state giữa các run.** `ExpressionBuilder.__init__` (`expression_builder.py:381-425`)
  chỉ giữ `catalog`, `scope`, `theme`, `pools`, `empty`, `group_frame`, `group_id` — không có
  bảng tần suất, không có bảng phần thưởng.
- ❌ **Không có khái niệm "family của một alpha" sau khi nó được sinh.** `profile`
  (`expression_builder.py:790-837`) ghi `levels`, `counts`, `tree`, `settings`, `data` — nhưng
  `counts` chỉ là tổng số operator theo level/category, **không phải** tần suất theo *tên*.
- ❌ **Không có khái niệm outcome taxonomy.** `dispatcher.py:559-567` liệt kê 8 nhánh quyết định
  nhưng chúng là *nhánh hành động*, không phải *nhãn để học*.
- ❌ **Không có budget theo family/region.** `main.py:737` `ALPHA_COUNT: 45` là một con số cho
  **toàn bộ** run.

> **Nguồn (mỗi dòng "không có" này đều có một đối chiếu ở repo tham khảo):**
>
> | Thiếu gì trong project | Có ở đâu trong `Reference-System/` |
> |---|---|
> | State giữa các run | `worldquant-alpha-mining/wq_pipeline/history_repo.py:1-33` — `HistoryRepo` gom **mọi** bản ghi từ `results/*simulations*.jsonl`, `records/results/*`, và SQLite ledger vào **một** view |
> | Outcome taxonomy | `worldquant-alpha-mining/wq_pipeline/history_repo.py:60-73` — 9 lớp `OUTCOME_*` + `TRANSIENT_OUTCOMES` |
> | Check-level status riêng | `worldquant-alpha-mining/wq_pipeline/history_repo.py:75-80` — `CHECK_METRICS_BELOW` / `CHECK_FAIL` / `CHECK_CORR_REJECT` / `CHECK_PASS` |
> | "Family của một alpha" | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:1-18` — attribution heuristic gắn mỗi simulation lịch sử vào một card family |
> | Budget theo family | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:400-433` — `family_cap` và `headroom` điều tiết ngân sách theo family |
> | Chống lặp trước khi mô phỏng | `worldquant-alpha-mining/wq_pipeline/fingerprints.py:164-180` — `Deduper` ba lớp |
> | Tần suất theo *tên* thay vì tổng | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:379-397` — `cat_share` theo category |
>
> Nói cách khác: **mỗi dòng trong danh sách "không có" ở trên đều là một thứ đã tồn tại, đã được
> viết, và đã được kiểm chứng ở repo tham khảo.** Việc port sang đây là chuyển đổi, không phải
> phát minh.

> **Đây là toàn bộ khoảng cách.** Hệ thống có **prior tĩnh** rất tốt (Phần 2) nhưng **không có
> posterior**. Một heuristic hệ thống cần đúng ba thứ: prior (đã có), **bằng chứng** (đang có ở
> dạng CSV), và **cơ chế cập nhật** (đang thiếu).

---

> **Nguồn (mỗi dòng "không có" này đều có một đối chiếu ở repo tham khảo):**
>
> | Thiếu gì trong project | Có ở đâu trong `Reference-System/` |
> |---|---|
> | State giữa các run | `worldquant-alpha-mining/wq_pipeline/history_repo.py:1-33` — `HistoryRepo` gom **mọi** bản ghi từ `results/*simulations*.jsonl`, `records/results/*`, và SQLite ledger vào **một** view |
> | Outcome taxonomy | `worldquant-alpha-mining/wq_pipeline/history_repo.py:60-73` — 9 lớp `OUTCOME_*` + `TRANSIENT_OUTCOMES` |
> | Check-level status riêng | `worldquant-alpha-mining/wq_pipeline/history_repo.py:75-80` — `CHECK_METRICS_BELOW` / `CHECK_FAIL` / `CHECK_CORR_REJECT` / `CHECK_PASS` |
> | "Family của một alpha" | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:1-18` — attribution heuristic gắn mỗi simulation lịch sử vào một card family |
> | Budget theo family | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:400-433` — `family_cap` và `headroom` điều tiết ngân sách theo family |
> | Chống lặp trước khi mô phỏng | `worldquant-alpha-mining/wq_pipeline/fingerprints.py:164-180` — `Deduper` ba lớp |
> | Tần suất theo *tên* thay vì tổng | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:379-397` — `cat_share` theo category |
>
> Nói cách khác: **mỗi dòng trong danh sách "không có" ở trên đều là một thứ đã tồn tại, đã được
> viết, và đã được kiểm chứng ở repo tham khảo.** Việc port sang đây là chuyển đổi, không phải
> phát minh.

## Phần 2 — Prior tĩnh đang có trong code (giữ nguyên, chỉ làm mốc so sánh)

Trước khi đề xuất thay đổi, phải ghi nhận những gì **đã đúng** và không được phá.



### 2.1 `NEUTRALIZATION_WEIGHTS` — heuristic theo giá trị kỳ vọng

```309:321:Functions/generation/expression_builder.py
    NEUTRALIZATION_WEIGHTS = {
        "NONE": 6,
        "MARKET": 6,
        "SECTOR": 4,
        "INDUSTRY": 3,
        "SUBINDUSTRY": 3,
        "STATISTICAL": 2,
        "REVERSION_AND_MOMENTUM": 3,
        "CROWDING": 4,
        "FAST": 3,
        "SLOW": 2,
        "SLOW_AND_FAST": 2,
    }
```

Đây là một heuristic **đúng hình dạng**: trọng số ∝ expected gate score của mode. Nhưng nó là
**hằng số**. Nó không biết rằng ở region GLB, `SECTOR` đã thất bại 12 lần liên tiếp.

> **Nguồn (mẫu "trọng số có thể chứng minh được"):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:316-317` —
> ```python
> DEFAULT_WEIGHTS = {"feasibility": 0.30, "quality": 0.35, "uncertainty": 0.20, "novelty": 0.15}
> ```
> và `:425-433` — mỗi candidate lưu lại **từng thành phần lẻ** cùng `weights` đã dùng. Đó là
> điểm mà `NEUTRALIZATION_WEIGHTS` nên đạt tới: không chỉ có con số, mà **con số đó có
> provenance** — biết nó đến từ đo trên held-out halves, và biết hiện tại nó đang bị ledger
> phủ định vì dữ liệu thật của account này nói khác.



### 2.2 `DECAY_BY_FAMILY` / `TRUNCATION_BY_FAMILY` — đo trên held-out halves, pre-registered

```235:239:Functions/generation/expression_builder.py
    DECAY_BY_FAMILY = {
        "NONE": DECAY_RANGE,
        "MOD": (11, 20),
        "AGGR": DECAY_RANGE,
    }
```

```257:261:Functions/generation/expression_builder.py
    TRUNCATION_BY_FAMILY = {
        "NONE": TRUNCATION_RANGE,
        "MOD": (0.01, 0.02),
        "AGGR": TRUNCATION_RANGE,
    }
```

Hai điều đáng chú ý về mặt phương pháp:

1. **Đây là prior có kiểm chứng.** Comment (`:210-234`, `:241-256`) mô tả protocol đo: held-out
   halves của 60 random splits, "pre-registered". Đây là tiêu chuẩn mà mọi heuristic mới phải
   đạt.
2. **Nhưng chỉ có 3 family, và family là hằng số theo neutralization** (`NEUTRALIZATION_FAMILY`,
   `:195-207`). Một heuristic tốt hơn: **dải decay/truncation theo (neutralization × region ×
   data-source)** — vì cùng một `INDUSTRY` neutralization nhưng một field fundamental và một field
   price-volume cần decay khác nhau.

> **Nguồn (repo tham khảo cũng nhận ra decay phải theo ngữ cảnh, không phải một dải cố định):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:153-166` — decay tăng
> **chỉ khi** gap không phải returns-driven, và mức tăng phụ thuộc `decay` hiện tại
> (`decay=8`, `decay=16`, hoặc `decay*2` giới hạn `MAX_DECAY=64`). Cùng file `:167-169` —
> truncation chỉ được nới lên `0.08` **khi** điều kiện đó đúng. Tức là `DECAY_BY_FAMILY` tĩnh
> chỉ là **điểm khởi đầu** của một cây quyết định theo ngữ cảnh.
>
> **Nguồn (vì sao `data-source` phải nằm trong khoá):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:379-397` —
> `card_source_novelty()` đánh giá novelty **theo category của data-source**, và
> `Reference-System-md/03` (`wq-alpha-research/SKILL.md:197`) ghi nhận pass rate khác biệt lớn
> giữa các họ dữ liệu (Fundamental ~40% vs Technical ~5.3%). Một dải decay chung cho cả hai họ
> là chắc chắn tối ưu sai một trong hai.



### 2.3 `levels` — thang giảm chất lượng khi vượt budget

```428:438:Functions/generation/expression_builder.py
        calm = tuple(
            [name for name in pool if name not in self.REPEATING]
            for pool in (self.BINARY_POOL, self.UNARY_POOL, self.GROUP_POOL)
        )
        self.levels = (
            (self.BINARY_POOL, self.UNARY_POOL, self.GROUP_POOL, self.VARIADIC_POOL),
            (self.BINARY_POOL, self.UNARY_POOL, self.GROUP_POOL, []),
            calm + ([],),
            (["add"], self.UNARY_POOL, self.GROUP_POOL, []),
            (["add"], [], [], []),
        )
```

Đây là **heuristic dự phòng có thứ tự**: thử pool tốt nhất trước, nếu không vừa budget thì hạ
chất lượng dần. Nó xử lý đúng tình huống "operator budget ép buộc phải hạ chất lượng".

**Nhưng**: `levels` là **danh sách cố định theo thứ tự**, không phải theo *kinh nghiệm*. Nếu ở
một region, mức 3 (chỉ `add` + `rank`) thực sự cho Sharpe cao hơn mức 1, hệ thống vẫn thử mức 1
trước.

> **Nguồn (repo tham khảo học được *thứ tự* ưu tiên, không chỉ học được *nội dung*):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:400-433` —
> `acquisition_components()` tính `headroom = max(0, 1 - n_family_selected / family_cap)` và
> `:418-422` đưa nó vào thành phần `novelty`, tức là **mức đã dùng có ảnh hưởng đến lựa chọn
> tiếp theo** — một dạng "học theo thứ tự". Đây là mô hình gần nhất trong repo tham khảo cho
> việc làm `levels` trở thành chiều học được.
>
> **Nguồn (vì sao "mức nào thắng" phải đo trên cùng scope):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:33-36` — identity định
> nghĩa bằng (expression, settings), trong đó region/universe/delay là **stratum**. So sánh pass
> rate giữa hai `levels` mà không giữ cùng stratum là so sánh khác điều kiện.



### 2.4 Các heuristic "hình dạng" còn lại

| Heuristic | Vị trí | Ghi chú |
|---|---|---|
| `FIELD_REUSE_PROBABILITY = 0.3` | `:92` | xác suất cố định |
| `CONTRAST_JOIN_PROBABILITY = 0.7` | `:149` | xác suất cố định |
| `VARIADIC_PROBABILITY = 0.3` | `:131` | xác suất cố định |
| `SCALE_SENSITIVE` → rank trước | `:153-160` | sửa lỗi scale — **luôn đúng**, không cần học |
| `_contrasting_leaf` | `:1084-1114` | ép 2 lá cùng field hỏi 2 câu khác nhau — **luôn đúng** |
| `min_periods` / warmup trong operator builders | `operator_builders.py` | thuộc về đúng đắn, không học được |

**Phân loại then chốt:**

- **Loại A — không thể học, chỉ có thể sai**: `SCALE_SENSITIVE`, `_contrasting_leaf`,
  `operator_count` chính xác, `min_periods`. Sửa sai = hỏng. Giữ nguyên vĩnh viễn.
- **Loại B — có thể học**: `FIELD_REUSE_PROBABILITY`, `CONTRAST_JOIN_PROBABILITY`,
  `VARIADIC_PROBABILITY`, số wrapper, pool theo level, `FIELD_COUNTS`, `REGION`, `UNIVERSE`,
  trọng số neutralization, dải decay/truncation, họ của field.

> **Đây là ranh giới của toàn bộ thiết kế.** Heuristic hệ thống chỉ được phép động hóa **loại B**.
> Đụng vào loại A là hỏng hệ thống.

---

> **Nguồn (mỗi heuristic "hình dạng" đều có một cơ sở ở repo tham khảo):**
>
> | Heuristic của project | Cơ sở tương ứng ở `Reference-System/` |
> |---|---|
> | `SCALE_SENSITIVE` → rank trước | `worldquant-alpha-mining/miners/gp_tree/grammar.py` — loại operator theo **log lỗi thật** của platform, không theo docs |
> | `_contrasting_leaf` (ép 2 lá cùng field hỏi 2 câu) | `worldquant-alpha-mining/wq_pipeline/fingerprints.py:125-146` — peel wrapper cho thấy `rank(x)` và `x` là **cùng skeleton**: một lá bọc không mang thông tin mới |
> | `operator_count` chính xác | `worldquant-alpha-mining/wq_pipeline/history_repo.py:60-62` — `OUTCOME_EXPRESSION_ERROR`: sai số operator là **fail**, mỗi lần fail là mất quota |
> | `min_periods` / warmup | `worldquant-alpha-mining/wq_pipeline/marginal.py:43-45` — cùng hằng số `0.125` với platform fitness floor cho thấy các hằng số ngành đã được kiểm chứng một lần và dùng lại |

## Phần 3 — Vì sao prior tĩnh không đủ: phân tích từ code, không từ kết quả

Đây là phần lập luận chính. Nó dùng **cấu trúc code**, không dùng số liệu lịch sử.



### 3.1 Draw của region là **một quyết định cho cả run**, không phải cho từng alpha

```410:431:main.py
    def draw_scope(builder, region_codes):
        """Draw the (region, delay) pair this run works on, and its universes.

        The draw follows the shape of config/scopes.yaml: region, then the
        (region, delay) pair. Each step is uniform over its own level, so a
        region with many pairs (USA 2, EUR 2) is not favoured over one with a
        single pair.

        The two steps sit on two entropy streams. A stream is the second
        coordinate of the entropy, so two draws that shared one would replay the
        same number — the region and the pair would then be tied together.

        The UNIVERSE is NOT drawn here: it is drawn per alpha, out of the
        universes of this pair (see `ExpressionBuilder._draw_universe`). A run
        that drew one universe for all of its alphas would spend the whole run
        on one book, and its archive would say nothing about the other
        universes of the region.
        """
```

Docstring ở dòng 419-424 **tự nói ra** vấn đề: một run dồn toàn bộ `ALPHA_COUNT = 45` vào **một**
region, **một** delay, và chia đều cho các universe của region đó.

Hệ quả: nếu region đó kém, **cả run** kém — và hệ thống không có cách nào biết cho tới khi
đọc `results/` sau run.

> **Nguồn (vì sao region/universe phải là tầng quyết định trên cùng):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:51-57` —
> `STRATUM_SETTINGS = ("region", "universe", "delay", "instrumentType")` được tách riêng khỏi
> `IDENTITY_SETTINGS`, với lý do rõ ràng: đây là **market stratum**. Cùng file `:33-36` —
> *"different region/universe/delay/instrumentType are different identities (stratified by
> design), so cross-market records never mix silently."* Một ledger gộp region sẽ học trộn hai
> thị trường không liên quan.
>
> **Nguồn (vì sao nên có `UNIVERSE_NEIGHBORS` thay vì uniform):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:69-82` — `UNIVERSE_NEIGHBORS`
> định nghĩa "adjacent lanes on the breadth ladder" và `:176-179` cho thấy lever này được **thêm
> sau** các knob settings. Lý do được ghi ngay trong comment: *"A different universe re-samples
> the whole cross-section, so it can move sharpe/fitness/turnover at once."* Universe là lever
> **mạnh** — nên nó phải là một chiều học được (D3), không phải một hằng số.



### 3.2 Draw của field là **uniform trong toàn bộ drawable rows**

```384:390:Functions/catalog/data.py
        scope = {"region": region, "delay": delay, "universe": universe}
        cache = self.cache.open(scope, data_type)
        if seed is None:
            seed = int.from_bytes(os.urandom(8), "big")
        positions = self.drawable_positions(cache, theme)
        picked = positions[
            np.random.default_rng(seed).choice(
                positions.size, size=min(n, positions.size), replace=False
            )
        ]
```

Dòng 386-390: `np.random.default_rng(seed).choice(positions.size, ...)` — **uniform trên tất cả
drawable positions**. `positions` đã bị lọc bởi:

```334:341:Functions/catalog/data.py
        mask = np.ones(cache.n_rows, dtype=bool)
        if len(theme):
            mask &= np.isin(cache.column("categoryid"), theme)
        if self.max_value_score is not None:
            mask &= cache.column("dataset_valueScore") < self.max_value_score
        if self.min_value_score is not None:
            mask &= cache.column("dataset_valueScore") >= self.min_value_score
        return np.flatnonzero(mask)
```

Tức là lọc hiện tại là **boolean threshold**, không phải **phân phối ưu tiên**. Một dataset có
`dataset_valueScore` = 1 (được đánh giá cao nhất) và một dataset có score = 3.9 (vẫn dưới
`MAX_VALUE_SCORE = 4`) có **cùng xác suất** được vẽ.

Đây là một heuristic đang **lãng phí thông tin**: score là một tín hiệu liên tục đã có sẵn trên
đĩa, nhưng code dùng nó như một cái bật/tắt.

> **Nguồn (repo tham khảo cũng gặp đúng bài toán này — và giải nó ở tầng *category*):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:320-376` —
> `load_active_occupancy()` tính `cat_share` = **tỷ lệ hit field theo category** trong tập ACTIVE,
> rồi `:379-397` — `card_source_novelty()` = 1 − share, dùng để dồn ngân sách ra khỏi các
> signal cluster đã bị chiếm. Cả hai đều **làm việc ở mức category**, không bao giờ ở mức
> tên field cụ thể — vì field cụ thể có hàng chục nghìn giá trị, mỗi giá trị chỉ được vẽ vài
> lần (đúng lập luận ở §4.1).
>
> **Nguồn (bài học về việc dùng tín hiệu liên tục):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:404-433` —
> `acquisition_components()` giữ **bốn** thành phần [0,1] và ghi lại từng thành phần cùng
> trọng số (`:425-433`), để **luôn truy được** vì sao một candidate được chọn. Đó là nguyên tắc
> khi thay một boolean threshold bằng một tín hiệu liên tục: **phải để lại được dấu vết của
> quyết định**.



### 3.3 Draw của loại field là **coin flip**

```525:526:Functions/generation/expression_builder.py
        types = ("MATRIX", "VECTOR")
        wanted = [types[IntegerSampler.sample((0, 1), None, ExpressionBuilder.FIELD_TYPE_STREAM)] for _ in range(n)]
```

Dòng 525: `IntegerSampler.sample((0, 1), ...)` — mỗi lá có 50% là MATRIX, 50% là VECTOR. Không
quan tâm pool nào lớn hơn, không quan tâm loại nào đã thắng, không quan tâm `MIN_POOL_SIZE` có
đủ không (điều đó chỉ được xử lý **sau**, ở `:526-538`, bằng cách dồn shortfall sang loại còn
lại).

> **Nguồn (repo tham khảo dùng tần suất thực tế, không dùng coin flip):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:320-376` —
> `cat_share` được tính từ **tần suất thực** của các category trong tập ACTIVE, tức là "loại nào
> đã thắng" **được suy ra từ dữ liệu**, không giả định trước. Cùng file `:416` —
> `feasibility = min(1, fb.feasible_rate)` với `feasible_rate` là
> `n_completed / (n_completed + n_expression_error)` (`:83-88`) — tức xác suất **khả thi** cũng
> được học từ tần suất thật, với prior `0.85` khi chưa có mẫu nào.
>
> **Nguồn (nguyên tắc "chưa biết = hãy thử"):** cùng file `:417` —
> `uncertainty = 1/sqrt(1 + n_trials)` cho **giá trị cao nhất** khi `n_trials == 0`. Đây là nền
> tảng để D4 (loại field) là một chiều học được: loại chưa có dữ liệu phải được thử nhiều hơn,
> không phải bị đặt 50/50 mãi.



### 3.4 Không có đường đi từ kết quả về bộ sinh

Đây là điểm quyết định nhất, và nó đọc được trực tiếp từ code:

```88:124:Functions/submit/result_store.py
    def save_results(self, metrics, source, scope, expression, check, outcome,
                     simulated_at=None, reason=None):
        """Store the result of one alpha in results/.
```

`save_results` **chỉ ghi**. Không có `load_*`, không có `read_history`, không có caller nào đọc
CSV kết quả trong `main.py` hay `Functions/pipeline/pipeline.py`.

Trong khi đó, dispatcher **có** sẵn một cơ chế phản hồi nhỏ:

```610:619:Functions/submit/dispatcher.py
        if sharpe is not None and sharpe < const.REVERSE_SHARPE_THRESHOLD:
            with self._lock:
                row = self.store.save_results(metrics, item["source"], item["scope"],
                                              item["expression"], None, "sharpe_negative",
                                              simulated_at=simulated_at)
            self._log(row)
            reverse_item = item.get("reverse")
            if reverse_item:
                self.enqueue(reverse_item, reverse=True)
            return
```

Dòng 616-618: khi một alpha ra **sai dấu**, hệ thống **lập tức** sinh ra biến thể `reverse` của
chính nó và đẩy lên queue ưu tiên. Đây là **một vòng lặp phản hồi đóng, hoạt động tốt, chạy
trong-run** — đã có sẵn!

Nhưng nó chỉ xử lý **một loại phản hồi duy nhất**: sai dấu. Không có phản hồi cho:

- alpha đúng hướng nhưng Sharpe dưới ngưỡng → nên thử **biến thể cấu trúc** khác;
- alpha pass metrics nhưng fail platform check → nên thay **neutralization** hoặc **decay**;
- alpha pass nhưng bị chặn bởi correlation → nên đổi **nguồn dữ liệu**;
- alpha có turnover quá cao → nên tăng decay.

> **Đây là khoảng trống lớn nhất và là nơi "dạng của" tạo ra giá trị lớn nhất.**
> Cơ chế `reverse` đã chứng minh mô hình "sinh biến thể từ kết quả" chạy được trong kiến trúc
> hiện tại. Chỉ cần **mở rộng nó từ 1 loại phản hồi lên nhiều loại**, và **làm nó nhớ qua các
> run**.

> **Nguồn (vì sao "đọc lại lịch sử" là bài toán đã được giải ở repo tham khảo — và bài học ở đây):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:1-33` — docstring mở
> đầu nêu đúng vấn đề: *"the default history used to be a single JSONL file (665 rows) while the
> full record set spans 60+ files and the SQLite ledger, so dedup knew about candidates whose
> simulation outcomes never reached the training path."* Cùng file `:19-33` định nghĩa bốn
> nguyên tắc mà ledger của project này phải giữ:
> - **identity = (normalized expression, full simulation-settings key)** — cùng expression nhưng
>   khác settings là **khác identity**.
> - **không optimistic merge** — bản ghi completed đáng tin không bị lỗi transient sau ghi đè.
> - **attempt lặp được giữ riêng** — bản đại diện là lần completed **mới nhất**, không phải lần
>   có return cao nhất.
> - **retryable()** — identity mà mọi attempt đều transient thì không dedupe và **không phải nhãn
>   âm**.
>
> Bốn nguyên tắc đó chính là câu trả lời cho câu hỏi "đọc lại lịch sử thế nào cho đúng" — và
> cũng là lý do cột `passed` trong §4.7 phải là `NULL` (chưa biết) chứ không phải `0` khi
> outcome là transient.

> **Nguồn (vì sao phải biết "đã thử identity này chưa" trước khi sinh lại):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/fingerprints.py:164-180` — `Deduper`
> theo dõi ba lớp: expression đã thấy, skeleton đã mô phỏng, core đã bị chiếm bởi ACTIVE. Một
> ledger mà không chặn lặp sẽ tốn quota mà không tăng giá trị.



### 3.5 Ngưỡng của cơ chế reverse cũng là hằng số

```336:344:Functions/constants.py
# Sharpe threshold below which the original alpha is considered wrong-signed.
# Its reverse (same signal, negated) is then worth more than a fresh alpha,
# so it is pushed onto the priority queue.
REVERSE_SHARPE_THRESHOLD = -1.0

# Sharpe threshold an alpha has to clear to be considered for submission.
# This is a necessary condition, not a sufficient one: it also has to pass
# the platform check and there has to be submission quota left for the day.
SUBMIT_SHARPE_THRESHOLD = 1.0
```

Hằng số `-1.0` nghĩa là: alpha có Sharpe `-0.3` bị **coi như không có giá trị gì** và bị loại
(`dispatcher.py:625-631`, outcome `sharpe_below_threshold`). Nhưng `reverse` của một alpha có
Sharpe `-0.3` sẽ có Sharpe `+0.3` — vẫn dưới ngưỡng submit, **nhưng** nó có thể là một tín
hiệu đúng hướng mà chỉ cần **điều chỉnh decay/truncation** là lên được ngưỡng.

Đây chính là **near-miss tuning** mà `Reference-System-md/04` mô tả (`marginal.py:149-157`):
suy luận từ công thức fitness \(F = S\sqrt{|R|/\max(TO,0.125)}\) để biết **sửa gì**.

> **Nguồn (ngưỡng của repo tham khảo không phải một hằng số chung — nó là ngưỡng *theo chiều*):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:56-63` —
> ```python
> MARGINS: Dict[str, float] = {
>     "sharpe": 0.15,
>     "fitness": 0.15,
>     "turnover_high": 0.10,
>     "turnover_low": 0.005,
> }
> ```
> Tức là "chênh một chút" được định nghĩa **riêng cho từng chiều**: thiếu sharpe 0.15 thì
> đáng sửa; thiếu turnover 0.10 thì đáng sửa; thiếu turnover 0.005 thì **không** đáng sửa (sửa
> cũng không lên được ngưỡng).
> Và `:84-107` — `narrow_dim()` chỉ trả về `(dimension, gap)` khi **ĐÚNG MỘT** metrics gate
> thất bại. Đây là điều kiện tiên quyết mà bảng biến thể ở §4.6 phải giữ: khi thiếu hai gate,
> "đúng chiều" không còn xác định.
>
> **Nguồn (vì sao dưới ngưỡng submit không đồng nghĩa là bỏ):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:1-16` — mô tả chính xác
> tình huống *"差之毫厘"* (chênh một chút): candidate fail **đúng một** gate với biên hẹp, và
> nó vẫn đáng để thử biến thể. Ngưỡng `-1.0` của project hiện tại gộp **hai** tình huống
> khác nhau: "sai dấu" (nên reverse) và "đúng hướng nhưng dưới ngưỡng" (nên điều chỉnh
> biến số) — và xử lý cả hai như nhau.

---



## Phần 4 — Hệ thống heuristic đề xuất: "Cỏ Heuristic" (Heuristic Seed Bank)

### 4.1 Trái tim: một bảng phần thưởng tích luỹ, có kiểm soát

Thiết kế mới: một **ledger** (`Functions/heuristic/ledger.py`) lưu, theo **khóa có cấu trúc**, điểm
tích luỹ của mọi quyết định đã dùng. Ledger là **append-only**, nằm ngoài `results/`, để một
run đọc được ledger của các run trước.

> **Nguồn:** `Reference-System/worldquant-alpha-mining/wq_pipeline/ledger.py:46-60` — bảng
> `simulations` lưu `expression`, `settings`, `metrics`, `status`, `error` dạng JSON, với
> `sim_id UNIQUE` và `candidate_id` làm khoá ngoại. Đó chính là hình dạng ledger này.
> `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:12-16` cho thấy vì sao
> phải có **một** nguồn sự thật thay vì rải nhiều JSONL: lịch sử cũ chỉ nằm trong một file
> 665 dòng trong khi tập bản ghi thật trải trên 60+ file.

**Khóa phải là cấu trúc, không phải chuỗi.** Một expression có thể viết lại vô hạn cách
(bọc thêm `rank`), nên khoá phải là *bất biến dưới phép bọc*. Đề xuất:

```
key = (region, delay, universe, field_family, neutralization, decay_band, truncation_band, op_family)
```

Trong đó `field_family` là **họ của nguồn dữ liệu** chứ không phải tên field cụ thể — vì field
cụ thể có hàng chục nghìn giá trị và mỗi giá trị chỉ được vẽ vài lần, không đủ dữ liệu để học.

> **Nguồn (cấu trúc khoá):** `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:51-57`
> định nghĩa `IDENTITY_SETTINGS` gồm 11 khoá và `STRATUM_SETTINGS` gồm 4 khoá đầu
> (`region`, `universe`, `delay`, `instrumentType`) là **market stratum** — cùng expression nhưng
> khác region là **khác identity**, không bao giờ trộn. Cũng ở đó, `history_repo.py:19-33` quy
> định **không optimistic merge**: một bản ghi completed đáng tin không bao giờ bị ghi đè bởi
> lỗi transient sau, và bản ghi completed lặp lại được giữ thành **các attempt riêng** — bản
> đại diện là lần completed **mới nhất**, không phải lần có return cao nhất. Đó là nguyên tắc
> ledger này phải giữ.
>
> **Nguồn (bất biến dưới phép bọc):** `Reference-System/worldquant-alpha-mining/wq_pipeline/fingerprints.py:125-146`
> — `core_expression()` lặp peel các wrapper (`rank`, `zscore`, `group_rank`, …) cho tới khi còn
> lại đúng một node tín hiệu; `:148-161` — `core_skeleton_hash()` thay *mọi* tên field bằng chữ
> `FIELD` rồi hash SHA-1 12 ký tự. Kết quả: hai expression khác nhau chỉ ở tên field hay lớp bọc
> **có cùng skeleton** — đúng cái khoá mà `attempts` cần.
>
> **Nguồn (dedup nhiều lớp):** `Reference-System/worldquant-alpha-mining/wq_pipeline/fingerprints.py:164-180`
> — class `Deduper` theo dõi *ba* lớp độc lập: expression đã thấy, skeleton đã mô phỏng, core đã
> bị chiếm bởi ACTIVE. `attempts` trong ledger này là lớp đầu; hai lớp còn lại thuộc về tầng
> sinh expression, không thuộc ledger.
>
> **Nguồn (vì sao `field_family` thay vì tên field):** `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:320-376`
> — `load_active_occupancy()` tính `cat_share` = tỷ lệ **hit field theo category** trong tập
> ACTIVE, rồi `:379-397` — `card_source_novelty()` = 1 − share. Cơ chế này chỉ hoạt động ở mức
> *category/dataset*, không bao giờ ở mức tên field, với lý do giống hệt lý do ở đây.
>
> **Nguồn (pre-screen theo ACTIVE trước khi mô phỏng):** cùng file `:320-329` — đọc
> `state/active_occupancy_snapshot.json` (fetch chỉ-đọc), nếu thiếu thì **degrade về rỗng (trung
> tính)** chứ không raise. Nguyên tắc "thiếu dữ liệu = trung tính, không phải = cấm" này phải
> giữ nguyên khi port.

**Hai bảng, không phải một:**

| Bảng | Nội dung | Dùng để |
|---|---|---|
| `attempts` | (key) → (số lần thử, số lần vượt ngưỡng) | **novelty** — tránh lặp lại |
| `outcome` | (key) → Σ Sharpe, Σ fitness, số pass, số fail-check | **ưu tiên** — chọn cái nào để thử tiếp |

> **Nguồn (vì sao tách "số lần thử" khỏi "số lần vượt ngưỡng"):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:66-80` —
> `FamilyFeedback` giữ **bảy bộ đếm tách bạch**: `n_trials`, `n_completed`,
> `n_expression_error`, `n_pass_coarse`, `n_pass_submit`, `n_corr_blocked`, `n_active`,
> `n_gate_pass`. Điểm cốt lõi: `n_pass_submit` (đếm heuristic) và `n_gate_pass` (đếm *chính
> xác* qua audit path) là **hai số khác nhau**, vì `:126-131` giải thích heuristic over-count —
> mọi blend row chia sẻ core field đều "pass" nên nó che mất sự thật của PCR. Bài học cho
> ledger này: **mọi bộ đếm phải ghi rõ nó là chính xác hay heuristic**, và khi là heuristic thì
> không được dùng nó làm tín hiệu quyết định.
>
> **Nguồn (outcome taxonomy):** `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:60-73`
> — chín lớp `OUTCOME_*` với `TRANSIENT_OUTCOMES` gồm `timeout`, `rate_limit`,
> `auth_failure`, `network_error`. `history_repo.py:22-25` nói rõ: identity mà *mọi* attempt
> đều transient thì **không dedupe và không phải nhãn âm** — `sim_id`/`alpha_id` được giữ để
> polling có thể tiếp tục. Nếu ledger này coi timeout là "thất bại" thì nó sẽ học sai.
>
> **Nguồn (tách check-level khỏi outcome):** `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:75-80`
> — `CHECK_METRICS_BELOW`, `CHECK_FAIL`, `CHECK_CORR_REJECT`, `CHECK_PASS`, `CHECK_UNKNOWN` là
> **check-level statuses, kept separate from simulation outcomes**. `history_repo.py:75-79`:
> metric không đạt / check không đạt / bị từ chối vì tương quan là **ba khái niệm audit khác
> nhau** — cột `outcome` của ledger phải phân biệt được chúng.



### 4.2 Nguồn dữ liệu cho ledger: phải là **cây expression đã có**, không phải CSV phẳng

Đây là phần khó nhất về mặt kỹ thuật, và nó quyết định toàn bộ giá trị của hệ thống.

`results/*.csv` hiện chỉ ghi: `expression` (text), `scope`, `sharpe`, `fitness`, `turnover`,
`outcome`. **Không có** field nào được vẽ, **không có** neutralization của riêng alpha đó, **không
có** decay.

Nhưng `profile` **có** đủ tất cả:

```790:838:Functions/generation/expression_builder.py
    def _profile(self, expression, tree, field_meta, settings, universe=None):
        """Assemble the profile of one built expression.

        The profile has six parts:

        - `scope`: the (region, delay, universe) the expression was built for.
          It is the scope the fields were drawn from, so the profile says
          where its data comes from, not only what the data is.
        - `settings`: the simulation settings the alpha is measured with —
          decay, neutralization and truncation. They are not part of the
          expression, but they change what its statistics mean, so they
          belong next to it.
        - `data`: the fields the expression reads, each with its full metadata
          from the catalog. A MATRIX or VECTOR field is a leaf of the
          expression; the GROUP field is the one every group operator groups by.
        - `levels`: the operators of each stage of the tree — the leaf stage,
          the join stage and the stage on top of the joined tree. Each level
          maps an operator name to the profiles of the calls that used it.
        - `counts`: what follows from the two parts above.
        - `tree`: the expression as a tree of those operators, which is what
          `replicate` rebuilds the expression from. `levels` only groups the
          operators by name, so it cannot say which operator wraps which.

        The tree is walked rather than the rendered text parsed, so the profile
        holds exactly the operators that were built, with the configuration
        each call was drawn with.
        """
```

Đặc biệt, `profile["data"]["fields"]` mang **metadata đầy đủ của catalog** cho mỗi field
(`_field_metadata`, `:986-1005`) — mà metadata đó có `categoryid`, `dataset`, `dataset_valueScore`.
Đó là đủ để tính `field_family` và để tính novelty.

**Vậy thay đổi tối thiểu ở đây là:**

> **Ghi `profile` vào cùng chỗ với kết quả.** `save_results` nhận `metrics` và `expression`;
> nó không nhận `profile`. Sửa chữ ký để nhận thêm `profile`, và ghi nó vào một file JSONL
> riêng (`results/profiles.jsonl`) — **một dòng JSON cho mỗi alpha**, gồm expression, settings,
> field metadata, và các nhánh quyết định.

Chi phí: một dòng JSON ~2–5 KB × 45 alpha/run ≈ 150 KB/run. Không đáng kể.

> **Nguồn (vì sao phải lưu cây, không lưu text):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/fingerprints.py:125-146` — `core_expression()`
> gọi `parse_expression()` để **peel** các lớp bọc, tức chuẩn hoá **đòi hỏi AST**. Nếu chỉ có
> text, mỗi lần tính skeleton đều phải parse lại — và parser sẽ vỡ mỗi khi platform thêm
> operator.
>
> **Nguồn (vì sao cần lưu metadata field, không chỉ tên field):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:320-376` —
> `load_active_occupancy()` cần **category** của mỗi field để tính `cat_share`, tức là
> `categoryid` là thông tin *bắt buộc*, không phải tuỳ chọn. `profile["data"]["fields"]` của
> project đã có sẵn `categoryid` (`expression_builder.py:986-1005`) — đúng thứ cần.
>
> **Nguồn (vì sao `settings` phải nằm cạnh expression):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:51-57` —
> `IDENTITY_SETTINGS` gồm 11 khoá, trong đó `decay`, `neutralization`, `truncation` là **ba
> setting** thay đổi trực tiếp ý nghĩa của metrics. Bảng `simulations`
> (`ledger.py:46-60`) lưu `expression` và `settings` **riêng biệt** — vì chúng là hai thứ
> khác nhau.

**Điều này phải làm TRƯỚC mọi heuristic khác**, vì không có nó thì không có gì để học.



### 4.3 Thuật toán chọn: **Thompson Sampling trên mỗi quyết định**

Vì sao Thompson Sampling chứ không phải UCB hay greedy:

- **Đơn giản, và quan trọng hơn: nó tự cân bằng exploration/exploitation** mà không cần
  hằng số exploration rate (UCB cần `c`, và hằng số đó luôn là một phỏng đoán).
- Phù hợp với **phân phối Beta** cho nhị phân "vượt ngưỡng / không" — và mỗi key trong ledger
  đúng là một Bernoulli.

> **Nguồn (implementation tham chiếu):**
> `Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py:41-75` —
> class `ThompsonSamplingArm` giữ `alpha`/`beta` khởi tạo bằng `(1.0, 1.0)` (uniform prior),
> `sample()` gọi `np.random.beta(self.alpha, self.beta)`, và `update()` cập nhật
> `alpha += normalized_reward; beta += (1 - normalized_reward)`.
> Cùng file `:91-108` — `select_arm()` sample **mọi** arm rồi chọn `max(samples)`.
> Cùng file `:69-74` — `get_confidence()` dùng nghịch đảo phương sai Beta và **trả về 0.0 khi
> `alpha + beta <= 2`** — tức là arm chưa có quan sát nào bị coi là *không chắc chắn*, đúng ý
> `MIN_OBS` ở §4.4.
>
> **Nguồn (bandit phân cấp theo chiều quyết định):** cùng file `:134-165` —
> `HierarchicalContextualBandit` với levels mặc định `['region', 'strategy', 'persona', 'operator']`
> và `select_path()` đi từng level, mỗi level một bandit riêng. Đây chính là hình dạng của
> D1–D15 trong §4.5 — mỗi decision point là một level, mỗi level có một bandit riêng.
>
> **Nguồn (nguyên tắc "score chỉ sắp xếp, không thành nhãn đo"):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:16-17` —
> *"The acquisition score NEVER becomes a measured label — it only orders generation; all
> candidates still go through the real simulator/check/audit."* Đây là ranh giới bắt buộc:
> xác suất TS của một key **không bao giờ** được ghi vào ledger như một kết quả đo được.

**Công thức:**

```
θ_k ~ Beta(α_k + 1, β_k + 1)        # draw mỗi lần cần quyết định
chọn k = argmax θ_k                 # trong số các k ứng viên
```

Với `α_k` = số lần vượt ngưỡng, `β_k` = số lần không vượt (cộng 1 để Beta không suy biến khi
chưa có quan sát nào — **đây là điều bắt buộc**: một key mới phải có xác suất vượt ngưỡng *khác
0*, nếu không nó sẽ không bao giờ được thử).

**Điểm mấu chốt:** Thompson Sampling **không cần biết trước candidate nào tốt**. Nó chỉ cần
biết **tỷ lệ vượt ngưỡng của mỗi lựa chọn trong quá khứ**, rồi để may mắn dẫn đường. Điều này
khớp với bản chất của `Brain-Alpha-API`: mỗi alpha là một mô phỏng độc lập, kết quả về sau
và không dự đoán trước được.



### 4.4 Cỡ mẫu tối thiểu: **không học trước khi đủ quan sát**

Một heuristic hệ thống hỏng nhanh nhất khi nó **học quá sớm**. Nếu 3 quan sát đầu tiên rơi
vào một key và ta bắt đầu ưu tiên nó, ta khóa mình vào một quyết định dựa trên 3 mẫu.

**Luật cứng:**

```
Nếu tổng số quan sát của một key < MIN_OBS (đề xuất 12):
    key này KHÔNG được ưu tiên hơn key chưa quan sát
    → nằm trong nhóm "khám phá", không phải nhóm "khai thác"
```

> **Nguồn (tiền lệ gần nhất):**
> `Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py:64-66` —
> `update()` cập nhật Beta **ngay lần đầu tiên** (`alpha += normalized_reward` với prior
> `(1,1)`), tức là bandit chuẩn **không có** ngưỡng khởi đầu. Ngưỡng `MIN_OBS = 12` là **bổ
> sung riêng của project này**, không phải sao chép — lý do ghi ở §0.2.
>
> **Nguồn (ngưỡng tương tự trong cùng hệ):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:92-94` —
> `no_gain` chỉ kích hoạt khi `n_trials >= 8` **và** `n_pass_coarse == 0`; cùng file `:117-134`
> — `gate_stalled` dùng `GATE_STALL_TRIALS` cộng `GATE_STALL_MIN_COARSE`. Nguyên tắc chung —
> **không kết luận về một family trước khi đủ số lần thử** — là đúng, chỉ là hằng số khác.
>
> **Nguồn (prior là mặc định):** `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:400-433`
> — `acquisition_components()` luôn có prior tĩnh khi chưa quan sát: `feasible_rate` trả `0.85`
> (xem `:83-88`), `uncertainty` là `1/sqrt(1 + n_trials)` nên arm mới có **giá trị cao nhất**,
> `quality` fallback về field-prior, `novelty` fallback về budget headroom. Cơ chế "chưa quan
> sát = hãy thử" của file này là hệ quả trực tiếp của điều đó.

Và ở mức **toàn hệ thống**:

```
Nếu tổng số alpha đã chạy < MIN_RUN_FOR_LEARNING (đề xuất 150):
    → chạy ở chế độ PRIOR (đúng như code hiện tại)
    → đồng thời ghi ledger để tích lũy
```

> **Đây là bảo đảm quan trọng nhất của thiết kế.** Hệ thống **không được hành xử khác hệt so
> với hiện tại** cho tới khi có đủ bằng chứng. Điều này bảo vệ khỏi việc một ledger sơ cấp dẫn
> hệ thống vào ngõ cụt.



### 4.5 Ánh xạ vào từng decision point

| # | Quyết định | Hiện tại | Heuristic mới | Nơi sửa |
|---|---|---|---|---|
| **D1** | Region | hard-code `['GLB']` | TS trên `(region)` | `main.py:729` → `RunLogic.draw_scope` |
| **D2** | (region, delay) | uniform | TS trên `(region, delay)` | `main.py:404-431` |
| **D3** | Universe | uniform | TS trên `(region, delay, universe)` | `expression_builder.py:481-490` |
| **D4** | Field type | coin flip | TS trên `(scope, type)` | `expression_builder.py:524-525` |
| **D5** | Field nào | uniform | **TS trên `(scope, field_family)`** → uniform trong family đã chọn | `catalog/data.py:384-390` |
| **D6** | Số field | cố định `(2,3)` | TS trên `(scope, n_fields)` | `main.py:737` |
| **D7** | Family transform | uniform | TS trên `(scope, family)` | `expression_builder.py:1084-1114` |
| **D8** | Toán tử join | uniform | TS trên `(scope, op_family)` | `expression_builder.py:100-118` |
| **D9** | Neutralization | trọng số tĩnh | **TS thay cho trọng số tĩnh** | `expression_builder.py:309-321, :591-604` |
| **D10** | Decay | dải tĩnh | TS trên `(scope, neutralization, decay_band)` | `expression_builder.py:563-582` |
| **D11** | Truncation | dải tĩnh | TS trên `(scope, neutralization, trunc_band)` | `expression_builder.py:606-634` |
| **D12** | Field reuse | p = 0.3 | TS trên `(scope, reuse)` | `expression_builder.py:1064-1072` |
| **D13** | Contrast join | p = 0.7 | TS trên `(scope, contrast)` | `expression_builder.py:149` |
| **D14** | Số wrapper | uniform | TS trên `(scope, wrapper_count)` | `expression_builder.py:1215-1217` |
| **D15** | Ngưỡng reverse | `-1.0` | TS trên `(scope, sign_bucket)` | `constants.py:339` |

> **Nguồn (vì sao bảng này có hình dạng này):**
> `Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py:134-165` —
> `HierarchicalContextualBandit` với levels `['region', 'strategy', 'persona', 'operator']` và
> `select_path()` đi tuần tự từng level. Bảng D1–D15 là **hiện thực hoá cùng một ý tưởng** cho
> decision point thật của `Brain-Alpha-API`.
>
> **Nguồn cho từng chiều:**
>
> - **D1–D3 (region / delay / universe)** — `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:51-57`:
>   `STRATUM_SETTINGS = ("region", "universe", "delay", "instrumentType")` là **market stratum**,
>   tức bốn chiều này phải là tầng trên cùng của khoá, tách biệt khỏi phần "expression đặc
>   trưng". Thứ tự D1 → D2 → D3 trong bảng khớp với thứ tự này.
>   Ngoài ra `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:176-179` cho thấy
>   **universe là lever rẻ nhất**: `UNIVERSE_NEIGHBORS` xác định các lane liền kề trên "breadth
>   ladder" (`TOP3000 → [TOP2000, TOP1000]`, `TOP500 → [TOP2000, TOP200]`), và lever này được
>   **thêm sau** các knob settings — vì đổi universe re-sample toàn bộ cross-section nên nó vừa
>   động sharpe vừa động fitness lẫn turnover cùng lúc, mạnh hơn nhưng cũng "cháy" hơn.
> - **D4–D6 (loại field / field nào / số field)** — `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:320-397`:
>   novelty tính ở mức **category** (`cat_share`) chứ không phải tên field, và chỉ xét **primary
>   field role** (`:387-393` có `break` sau role đầu tiên) — "chỉ xét một" để `close` không
>   over-attribute cho mọi card. Ba chiều D4/D5/D6 là hiện thực hoá đúng nguyên tắc đó.
> - **D5 (ưu tiên data-source)** — `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:379-397`:
>   `card_source_novelty()` = 1 − share của ACTIVE. Cơ chế này **trong repo tham khảo chỉ là
>   một điểm cộng trong score**; ở đây nó được biến thành **phân phối draw** (mục D5).
>   Đây là điểm biến đổi có chủ đích — ghi ở §0.2.
> - **D7–D8 (family transform / toán tử join)** — `Reference-System/worldquant-miner/generation_two/skeleton_factory.py:292-313`:
>   phân loại `_HOT_OPS` (đã phổ biến trên WQ: `rank`, `ts_rank`, `ts_delta`, `ts_mean`,
>   `ts_zscore`, `group_rank`, `ts_corr`, …) và `_COLD_OPS` (ít dùng, "được cộng điểm":
>   `ts_entropy`, `ts_herfindahl`, `ts_theilsen`, `ts_quantile`, `signed_power`, `group_zscore`,
>   `winsorize`, `ts_regression`, …); `:316-327` — `_classify_skeleton()` trả `cold` nếu có **bất
>   kỳ** cold op nào, `hot` nếu toàn hot ops, còn lại `mixed`; `:365-377` —
>   `sample_skeleton(cold_ratio=0.90)` lấy 90% mẫu từ cold pool. D7/D8 là hai chiều tương ứng,
>   với cùng nguyên tắc: **giảm xác suất chọn cái mọi người đã chọn**.
> - **D9 (neutralization)** — `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:146-149`:
>   khi thiếu sharpe, biến thể đầu tiên là **đổi neutralization** qua
>   `("SUBINDUSTRY", "INDUSTRY", "MARKET")` — vì đổi neutralization không tốn operator nào, chỉ
>   đổi cách bình quân hoá. Đây là lever rẻ nhất sau khi đã tốn một lần mô phỏng.
> - **D10–D11 (decay / truncation)** — `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:153-169`:
>   nếu fitness gap **không** phải returns-driven thì tăng decay (`decay=8`, `decay=16`, hoặc
>   `decay*2` giới hạn `MAX_DECAY=64`); nếu returns-driven thì **không** tăng decay mà đổi
>   neutralization và nới truncation lên `0.08`. `TRUNCATION_BY_FAMILY` ở `expression_builder.py:257-261`
>   đã có sẵn dải đo — việc port chỉ là thêm nhánh "gap là returns-driven hay turnover-driven".
> - **D12–D13 (reuse / contrast)** — `Reference-System/worldquant-alpha-mining/wq_pipeline/fingerprints.py:125-146`:
>   peel wrapper cho thấy `rank(x)` và `x` là **cùng skeleton** — tức wrapper là biến thể rẻ,
>   đáng thử trước. Đó là cơ sở để D12/D13 là ứng viên TS thay vì hằng số.
> - **D14–D15 (số wrapper / ngưỡng reverse)** — `Reference-System/worldquant-alpha-mining/wq_pipeline/fingerprints.py:164-180`:
>   `Deduper` lớp `seen_expressions` chặn expression dưới **bất kỳ** settings nào — tức wrapper
>   count là thứ dedup quan tâm trực tiếp, nên biến nó thành chiều học được là hợp lý.



### 4.6 **Phản hồi trong-run**: mở rộng cơ chế `reverse`

Đây là phần **giá trị cao nhất và rẻ nhất**, vì nó tái dùng cơ chế đã chạy.

```610:619:Functions/submit/dispatcher.py
        if sharpe is not None and sharpe < const.REVERSE_SHARPE_THRESHOLD:
            with self._lock:
                row = self.store.save_results(metrics, item["source"], item["scope"],
                                              item["expression"], None, "sharpe_negative",
                                              simulated_at=simulated_at)
            self._log(row)
            reverse_item = item.get("reverse")
            if reverse_item:
                self.enqueue(reverse_item, reverse=True)
            return
```

**Đề xuất: bảng "biến thể theo nhánh phản hồi".** Mỗi nhánh phản hồi sinh ra một biến thể cụ
thể, và biến thể đó đẩy lên `queue_reverse` (đã có sẵn cơ chế ưu tiên):

| Nhánh phản hồi | Điều kiện hiện tại | Biến thể sinh ra | Vì sao đúng chiều |
|---|---|---|---|
| Sai dấu | `sharpe < -1.0` | `reverse(expr)` | đã có |
| **Đúng hướng, dưới ngưỡng** | `-1.0 ≤ sharpe ≤ 1.0` | **tăng decay 1 bậc** | decay cao giảm turnover → fitness tăng |
| **Đúng hướng, dưới ngưỡng** | `-1.0 ≤ sharpe ≤ 1.0` | **đổi neutralization sang family khác** | neutralization là biến quyết định, không tốn operator |
| **Pass metrics, fail check** | `sharpe > 1.0` + check FAIL | **đổi truncation xuống bậc dưới** | `CONCENTRATED_WEIGHT` là check phổ biến nhất khi truncation cao |
| **Turnover quá cao** | `turnover > 0.70` | **tăng decay mạnh** | \(F = S \sqrt{abs(R) / max(TO, 0.125)}\) |
| **Fitness thấp dù Sharpe cao** | `sharpe > 1.58` nhưng `fitness < 1.0` | **giảm turnover qua decay**, hoặc đổi truncation | fitness bị turnover trần |

> **Nguồn (toàn bộ bảng trên):** `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py`
> — module "Narrow-margin auto-tuning" (:1-16). Đây là **bản gốc** của ý tưởng "sửa đúng chiều
> nguyên nhân", và nó xác nhận từng dòng:
>
> - **`:121-180` — `make_variants()`** là hàm sinh biến thể theo chiều deficiency. Cấu trúc
>   của nó khớp bảng trên *từng nhánh*:
>   - `sharpe` (:146-150) → đổi neutralization qua `("SUBINDUSTRY", "INDUSTRY", "MARKET")`, và
>     nới truncation lên `0.08` **nếu** truncation hiện tại `< 0.08`.
>   - `fitness` (:152-166) → **ràng buộc theo turnover**: `returns_driven = 0 < turnover <
>     FITNESS_TURNOVER_FLOOR`. Nếu **không** returns-driven thì tăng decay (`decay=8`,
>     `decay=16`, hoặc `decay*2` với `MAX_DECAY=64`); nếu returns-driven thì **không** tăng
>     decay, mà đổi neutralization và nới truncation lên `0.08`.
>   - `turnover_high` (:167-170) → tăng decay, thử hai bậc liên tiếp
>     (`max(decay*2, decay+8)` rồi `decay+16`).
>   - `turnover_low` (:170-175) → `decay=0`, và nếu cho phép thì `window_variant(expression,
>     base, 0.5)` — rút ngắn cửa sổ thời gian.
> - **`:43-45` — `FITNESS_TURNOVER_FLOOR = 0.125`**, kèm comment: *"Fitness = Sharpe *
>   sqrt(|returns| / max(TO, 0.125)): below this turnover floor the denominator stops
>   responding, so a fitness gap is returns-driven."* Đây chính là cơ sở toán học cho dòng
>   "fitness thấp dù Sharpe cao" — và nó **trùng khớp** với hằng số `0.125` mà
>   `Reference-System-md/06` §11 chỉ ra là platform fitness floor.
> - **`:56-63` — `MARGINS`** định nghĩa ngưỡng "差之毫厘" cho từng chiều: `sharpe: 0.15`,
>   `fitness: 0.15`, `turnover_high: 0.10`, `turnover_low: 0.005`. Bảng trên cần một cột
>   "ngưỡng hẹp" theo đúng các hằng số này — nếu không, hệ thống sẽ đẩy biến thể cho cả
>   những alpha thất bại nặng (lãng phí quota).
> - **`:84-107` — `narrow_dim()`** chỉ trả về `(dimension, gap)` khi **ĐÚNG MỘT** metrics gate
>   thất bại. Đây là điều kiện tiên quyết: thiếu hai gate thì "đúng chiều" không còn xác định.
> - **`:110-119` — `window_variant()`** chỉ scale **một tầng** nesting của `ts_(...)`
>   (regex `_TS_WINDOW` ở `:84` khớp *outermost* window của từng segment, window bên trong
>   giữ nguyên), với `MIN_WINDOW=5`, `MAX_WINDOW=512`.
> - **`:176-179`** — universe lever được **thêm sau** các knob settings, với `UNIVERSE_NEIGHBORS`
>   (`:74-82`) định nghĩa các lane liền kề trên breadth ladder.
>
> **Điểm khác biệt cần nói rõ:** `marginal.py:1-16` ghi rõ chỉ **một** metrics dimension
> được tune, và *"Deficiencies that surface later at the audit stage (check failures, correlation
> blocks) are never re-tuned retroactively."* Bảng trên có dòng "Pass metrics, fail check →
> đổi truncation" — đó là **mở rộng so với repo tham khảo**, không phải sao chép. Sự khác
> biệt nằm ở chỗ: `marginal.py:8-11` nói rõ biến thể pass local gate thì đi vào **cùng
> `SubmitStream`** với candidate thường, nên audit (IS checks + daily-return corr < 0.7,
> fail-closed) vẫn y hệt. Ở đây, dòng "fail check" đi qua `dispatcher.py`'s outcome path —
> cần kiểm tra `dispatcher.py:548-639` xem có nhánh check-fail nào để gắn biến thể vào.
>
> **Nguồn (vì sao bảng trên có dòng "đúng hướng, dưới ngưỡng"):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:1-16` — mô tả chính xác
> tình huống *"差之毫厘"* (chênh một chút): candidate fail **đúng một** gate với biên **hẹp**.
> Đây là tiền lệ trực tiếp cho việc phân biệt "sai dấu" (cần `reverse`) với "đúng hướng nhưng
> dưới ngưỡng" (cần **điều chỉnh biến số**, không phải đảo dấu). Cơ chế `reverse` hiện tại của
> project chỉ xử lý nhánh "sai dấu" — nhánh còn lại là khoảng trống.

**Bằng chứng cho chiều "tăng decay"**: chính comment trong code đã nói:

> `#   AGGR  decay <= 8 against decay > 8:  gs2 -0.0238, positive in 5 %
> #       of the splits. The short decay raises |sharpe| (+0.0385 on
> #       P(|sharpe| >= 1.58), permutation p = 0.0027) but lowers the
> #       returns that fitness needs, and the joint gate is the product of
> #       the two. The family is left alone for the same reason.`
> — `expression_builder.py:227-233`

Đọc kỹ: **decay ngắn làm Sharpe TĂNG nhưng fitness GIẢM**. Vậy:

- Alpha có **Sharpe cao, Fitness thấp** → **tăng decay** (giữ Sharpe, hồi returns, hạ turnover).
- Alpha có **Sharpe thấp, Fitness cao** → **giảm decay**.

Đây là suy luận **đúng chiều** dựa trên cấu trúc công thức fitness, không phải đoán mò.

**Bằng chứng cho chiều "đổi neutralization"**: `NEUTRALIZATION_WEIGHTS` (`:309-321`) đã đo được
gate score kỳ vọng khác nhau cho 11 mode. Đổi neutralization **không tốn operator nào** (nó là
*setting*, không phải expression) — nên nó là **phép biến đổi rẻ nhất** trong toàn bộ hệ thống.



### 4.7 Ledger: format và vòng đời

**Nguyên tắc bất di bất dịch:** **con người phải đọc được kết quả alpha.** Bất kỳ dữ liệu nào
mà người không mở ra xem được thì không tồn tại với mục đích "lưu lại data". Vì vậy thiết kế
**hai tầng**, không phải một:

```
results/
├── success_submit.csv  ... (5 CSV hiện có)   # ← KHÔNG đổi schema, không đổi tên
├── alphas/<alpha_id>.json                    # ← KHÔNG đổi: raw metrics của từng alpha
├── decisions.csv                             # ← MỚI: MỘT DÒNG MỘT QUYẾT ĐỊNH (người đọc được)
├── profiles.jsonl                            # ← MỚI: cây expression + metadata (người đọc được)
└── heuristic_ledger.sqlite                   # ← MỚI: chỉ là index cho máy đọc TS
```

| Tầng | File | Ai đọc | Mục đích |
|---|---|---|---|
| **Người** | `decisions.csv` | con người, `open`/pandas/`grep` | **xem** quyết định nào dẫn tới alpha nào |
| **Người** | `profiles.jsonl` | con người, `jq` | xem cây expression và metadata field |
| **Người** | 5 CSV hiện có + `alphas/*.json` | con người | **kết quả alpha** — không đổi |
| **Máy** | `heuristic_ledger.sqlite` | `Functions/heuristic/ledger.py` | truy vấn nhanh cho Thompson Sampling |

**Vì sao SQLite vẫn cần, dù đã có `decisions.csv`:** TS cần **truy vấn theo điều kiện** (key nào
có tỷ lệ vượt ngưỡng cao nhất) **mỗi lần quyết định** — đọc và tổng hợp toàn bộ CSV mỗi lần
thì O(n) file I/O cho mỗi alpha. SQLite là **materialized view** của `decisions.csv`, không phải
nơi lưu duy nhất.

> **Quy tắc bất di bất dịch:** `decisions.csv` là nguồn sự thật. `heuristic_ledger.sqlite` là
> **dẫn xuất** — xoá nó đi thì rebuild được từ CSV. Nếu không rebuild được, thì đó là bug.

**Cấu trúc `decisions.csv`** (phẳng, một dòng một quyết định):

```
run_id, alpha_id, dimension, choice, key, field_family, op_family,
sharpe, fitness, turnover, passed, outcome, at
```

Một alpha sinh ra **nhiều dòng** (mỗi quyết định một dòng) — đó là lý do CSV phẳng không thay
thế được SQLite cho phần truy vấn, và cũng là lý do cần `alpha_id` để người đọc **join ngược**
từ quyết định về alpha.

> **Nguồn (vì sao con người vẫn cần đường đọc phẳng):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/ledger.py:29-60` giữ **cả hai**:
> SQLite cho truy vấn, *và* bảng `candidates` với `expression`, `name`, `description`,
> `tags`, `category`, `fingerprint` — tức là **bản ghi đọc được của con người** nằm cạnh
> bảng phụ thuộc máy đọc. Đó chính là mô hình hai tầng ở trên.
>
> **Nguồn (vì sao `fingerprint` là cột quan trọng cho người đọc):**
> cùng file `:39` — cột `fingerprint` được lưu ngay cạnh `expression`, và
> `Reference-System/worldquant-alpha-mining/wq_pipeline/fingerprints.py:148-161` định nghĩa nó
> là skeleton hash bất biến dưới phép bọc. Người đọc CSV thấy `rank(close)` và `close` là **hai
> dòng khác nhau** nhưng cùng `fingerprint` — đó là thứ giúp đọc hiểu vì sao hai alpha giống
> nhau lại khác kết quả.

> **Nguồn:** `Reference-System/worldquant-alpha-mining/wq_pipeline/ledger.py:46-60` — bảng
> `simulations` (`sim_id UNIQUE`, `alpha_id`, `candidate_id`, `expression`, `settings`, `metrics`,
> `status`, `error`, `created_at`) với `FOREIGN KEY (candidate_id)` trỏ về bảng `candidates`
> (`:29-43`). Ledger của project này có **cùng hình dạng**: một bảng phụ thuộc, cột JSON cho
> payload phức tạp, khoá ngoại giữa "candidate" và "simulation".
>
> **Nguồn (một bài học cụ thể về SQLite):** cùng file `:61-65` — *"SQLite UNIQUE permits
> multiple NULL values but only one empty string. Older failed simulations used `sim_id=""`, so
> `INSERT OR REPLACE` made every later failure overwrite the previous one."* Bài học: cột
> `sim_id` phải là `NULL` (không phải `''`) khi chưa có, nếu không mọi lần thất bại sẽ đè lên
> nhau và ledger sẽ mất lịch sử.

**Bảng:**

```sql
CREATE TABLE IF NOT EXISTS decisions (
    run_id       TEXT NOT NULL,
    key          TEXT NOT NULL,     -- khoá cấu trúc, xem 4.1
    dimension    TEXT NOT NULL,     -- 'region' | 'universe' | 'neutralization' | ...
    choice       TEXT NOT NULL,     -- giá trị cụ thể được chọn
    alpha_id     TEXT,
    sharpe       REAL,
    fitness      REAL,
    turnover     REAL,
    passed       INTEGER,           -- 1 = vượt ngưỡng submit, 0 = không, NULL = chưa biết
    outcome      TEXT,              -- outcome của dispatcher, để phân loại transient
    at           TEXT NOT NULL
);
```

**Phân loại transient là bắt buộc.** `Reference-System-md/04` §K9 (`history_repo.py:62-73`):
timeout / rate-limit / network / auth là **transient**, không phải "alpha tệ". Nếu gộp chúng,
ledger sẽ học sai. Trong code hiện tại, `dispatcher.py` đã phân biệt:

```596:603:Functions/submit/dispatcher.py
        # -- 0. A broken measurement. A NaN sharpe compares False with
        # every threshold, so it would slip through the sharpe tests and
        # reach the submit step as if it were a good alpha. A missing
        # turnover means the platform answered with an incomplete
        # measurement. Neither is a verdict on the alpha, so the alpha is
        # NOT submitted — but the platform's own check is still asked,
        # because the platform knows whether its own metric is broken.
        broken_metrics = is_broken_metrics(sharpe, turnover)
```

→ outcome `measurement_error` và `simulation_error` là **transient**, phải `passed = NULL`, không
được tính vào `β`.



### 4.8 Đường ứng dụng: một nguyên tắc, không phải một kiến trúc mới

> **Không thêm tầng kiến trúc mới. Thêm một đối tượng truy vấn, và thay các hằng số bằng kết
> quả của nó.**

Cụ thể, `Functions/heuristic/ledger.py` cung cấp:

```python
class HeuristicLedger:
    def choose(self, dimension, candidates, default_weights=None) -> str:
        """Chọn ứng viên theo Thompson Sampling. Trả về default nếu chưa đủ dữ liệu."""

    def record(self, dimension, choice, key, metrics, outcome) -> None:
        """Ghi một quan sát."""

    def family_of(self, field_row) -> str:
        """Họ nguồn dữ liệu của một field, để dùng làm khoá."""
```

Rồi thay:
- `expression_builder.py:584-604` (`_draw_neutralization`) → dùng `ledger.choose("neutralization", ...)`.
- `expression_builder.py:563-582` (`_draw_decay`) → `ledger.choose("decay", ...)`.
- `catalog/data.py:384-390` → `ledger.choose("field_family", ...)` rồi uniform trong family.

> **Nguồn (vì sao neutralization là chiều đầu tiên):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:146-149` — đổi
> neutralization **không tốn operator nào** (nó là *setting*, không phải expression), nên nó là
> phép biến đổi rẻ nhất để thử trên một alpha đã đo. Với 11 mode
> (`expression_builder.py:309-321`) và `ALPHA_COUNT = 45`, G1 là chiều duy nhất có đủ dữ liệu
> để vượt ngưỡng `MIN_OBS = 12` trong một run — và đồng thời là chiều rẻ nhất để thử.
>
> **Nguồn (ngưỡng so sánh phải công bằng):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:33-36` — region/universe/
> delay là **stratum**; hai neutralization phải được so trong cùng scope mới so sánh được.



### 4.9 Đường giảm rủi ro: 4 giai đoạn, mỗi giai đoạn **đo trước khi mở rộng**

| Giai đoạn | Thêm gì | Đo bằng gì | Điều kiện đi tiếp |
|---|---|---|---|
| **G0** | Ghi `profile` vào `profiles.jsonl` | đếm được bao nhiêu profile / run | ledger có dữ liệu để học |
| **G1** | Ledger + `choose()` cho **một** dimension (neutralization) | tỷ lệ vượt ngưỡng của nhóm neutralization, theo ledger | tỷ lệ pass **không giảm** so với prior |
| **G2** | TS cho 4 dimension cấu trúc (region, universe, field_family, n_fields) | pass rate theo nhóm | pass rate **tăng** trên ≥ 2 nhóm |
| **G3** | Phản hồi trong-run (bảng 4.6) | tỷ lệ biến thể sinh ra từ nhánh phản hồi mà vượt ngưỡng | **> pass rate của alpha gốc** trên cùng nhánh |

**Quy tắc dừng (kill criterion)**: nếu một dimension làm pass rate giảm ở G1/G2 → **gỡ nó ra**,
không phải tinh chỉnh thêm. Một heuristic học sai tệ hơn không có heuristic.

> **Nguồn (mẫu kill criterion đã được kiểm chứng):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:92-134` —
> bốn điều kiện dừng, mỗi cái gắn với một bằng chứng cụ thể:
> - `:92-94` — `no_gain`: `n_trials >= 8` **và** `n_pass_coarse == 0` → family không cho ra gì cả.
> - `:97-104` — `exhausted`: đã có **1 ACTIVE xác minh** *và* **1 lần bị corr-block** → cấu trúc
>   này đã hết năng suất, chuyển ngân sách sang cặp nguồn mới.
> - `:105-116` — `corr_saturated`: `n_corr_blocked >= CORR_BLOCK_STOP` **và** `n_active == 0` →
>   chất lượng **không phải** vấn đề; tập ACTIVE đã phủ hết cluster tín hiệu này.
> - `:117-134` — `gate_stalled`: `n_trials >= GATE_STALL_TRIALS` **và**
>   `n_pass_coarse >= GATE_STALL_MIN_COARSE` **và** `n_gate_pass == 0` → family có vượt screen
>   thường xuyên nhưng **chưa bao giờ** vượt gate.
>
> Bốn điều kiện này là **mẫu** để G1/G2 dùng: mỗi điều kiện dừng phải gắn với **một bộ đếm
> cụ thể** và **một ngưỡng cụ thể** — không dừng kiểu "cảm giác nó không ăn".
>
> **Nguồn (cảnh báo về bộ đếm heuristic):** cùng file `:126-131` — `n_gate_pass` tồn tại vì
> `n_pass_submit` (heuristic) **over-count**: mọi blend row chia sẻ core field đều được tính là
> pass, che mất sự thật. Bài học cho G1/G2: **đo pass rate bằng đường audit thật**, không bằng
> proxy dễ tính.
>
> **Nguồn (vì sao G3 đo bằng "pass rate của biến thể"):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:8-11` — biến thể pass local
> gate thì đi vào **cùng `SubmitStream`** với candidate thường, nên nó chịu **đúng** quy trình
> audit (IS checks + daily-return corr < 0.7, fail-closed) như candidate gốc. Vì vậy so sánh
> "> pass rate của alpha gốc" là so trên **cùng một tiêu chuẩn**, không phải so hai thứ khác nhau.

> **Lưu ý về tính khoa học:** vì ledger tích lũy qua các run, "pass rate tăng" phải được so
> trên **cùng một scope** (region/universe/neutralization), nếu không thì tăng có thể chỉ là do
> run tình cờ rơi vào scope dễ hơn. Đây là lý do `key` phải chứa scope — không chỉ để định
> danh, mà để so sánh công bằng.



### 4.10 Phần phải giữ nguyên tuyệt đối

| Thứ | Vì sao |
|---|---|
| `operator_count` chính xác | sai = simulation fail; đã verify 493/493 |
| `SCALE_SENSITIVE` rank trước | sửa lỗi scale thật |
| `_contrasting_leaf` | chống biểu thức hằng |
| `levels` thang giảm chất lượng | xử lý vượt budget đúng cách |
| `DECAY_BY_FAMILY` / `TRUNCATION_BY_FAMILY` làm **prior** | chúng là đo có kiểm chứng; heuristic chỉ được **điều chỉnh quanh** chúng, không xoá |
| `NEUTRALIZATION_WEIGHTS` làm **prior** | cùng lý do |
| Toàn bộ logic `submit` / `check` / `verify` | đã fail-closed cẩn thận, không liên quan mining |
| `dispatcher` reverse-queue + backpressure | đã chạy, đã có test |

**Cách phối hợp prior và heuristic (quan trọng):**

```
P(choice) = TS(ledger)          nếu ledger đủ quan sát
P(choice) = NEUTRALIZATION_WEIGHTS[choice] / Σ    nếu chưa đủ   ← prior
P(choice) = uniform                              nếu chưa có gì
```

Nghĩa là: **prior là trạng thái mặc định**, heuristic chỉ thay thế prior khi đã có bằng chứng.
Và khi ledger đủ, nó **thay** prior chứ không **trộn** với nó — trộn sẽ làm hệ thống chậm
thích nghi và làm mất ý nghĩa của việc học.

> **Nguồn (đối chiếu — và là điểm khác biệt có chủ đích):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:400-433` —
> `acquisition_components()` **trộn** bốn thành phần bằng trọng số cố định
> (`DEFAULT_WEIGHTS = {"feasibility": 0.30, "quality": 0.35, "uncertainty": 0.20,
> "novelty": 0.15}`, khai báo ở `:316-317`), **không hề thay thế** prior.
> Cơ chế đó dùng tốt cho **sắp xếp thứ tự sinh** trong một round, nhưng không đáp ứng được
> yêu cầu "không hành xử khác hệt so với hiện tại cho tới khi có bằng chứng" của project này.
> Đây là **biến thể có chủ đích**, đã ghi ở §0.2 — không phải chỗ khác biệt vô tình.
>
> **Nguồn (nguyên tắc "chưa quan sát = ưu tiên thử"):** cùng file `:417` —
> `uncertainty = 1.0 / (1.0 + fb.n_trials) ** 0.5` cho **giá trị cao nhất** khi `n_trials == 0`;
> `:383-388` — `feasible_rate` trả `0.85` (prior) khi chưa có mẫu nào. Nguyên tắc "chưa biết =
> hãy thử" của `MIN_OBS` là cùng nguyên tắc đó, chuyển thành luật cứng.

---



## Phần 5 — Những gì **không** nên làm (chống lại bản thân)

### 5.1 Đừng thêm GP/PPO/MCTS

`Reference-System-md/04` §3.3 đã ghi: `hypothesis_search` (kinh tế học, không tiến hóa) thắng
`gp_tree` (typed GP, MAP-Elites, closed-loop) **5.5×** về IS pass rate, cùng budget. Và
`Reference-System-md/06` kết luận: repo `quant-alpha-automation` mà tên "Genetic Alpha Miner"
thực chất là **random sampling thuần** — không có population, không có selection, không có
mutation.

Trong `Brain-Alpha-API`, thuật toán tiến hóa còn tệ hơn: **không có fitness thật để tối ưu**
trong vòng loop (kết quả chỉ về sau run), và quota là **4 submit/ngày** — một thuật toán tiến hóa
tiêu 200 simulation để đổi lấy 1 ACTIVE là thất bại về mặt kinh tế.

> **Nguồn (vì sao TS/bandit thì được mà GP thì không):**
> `Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py:41-108` —
> Thompson Sampling ở đây là **một arm = một lựa chọn rời rạc** với phản hồi nhị phân
> (vượt ngưỡng / không). Đó đúng là hình dạng của quyết định trong `Brain-Alpha-API`: chọn
> neutralization nào, region nào — rồi nhận về pass/fail. GP/MCTS cần **fitness liên tục trong
> một vòng lặp**, mà vòng lặp ở đây là **một run** (kết quả về sau run) — không dùng được.
>
> **Nguồn (cảnh báo về cái bẫy của bandit):** cùng file `:110-131` và `:349-380` —
> `MetaLearningStrategySelector` theo dõi hiệu năng của chính các chiến lược bandit, và
> `:372-374` chỉ lấy **50 mẫu gần nhất** để quyết định. Đó là một cảnh báo: ngay cả trong
> repo tham khảo, học trên mẫu nhỏ là nguồn rủi ro — lý do `MIN_OBS` ở §4.4 tồn tại.



### 5.2 Đừng dùng weight-level correlation

Đã phân tích đầy đủ ở `Reference-System-md/06` §3.2: `quant-alpha-automation` tính correlation
trên **mức weight** (`correlation_matrix.py:33-44`), trong khi platform tính trên **daily return**
(`worldquant-alpha-mining/wq_pipeline/audit.py:38-44`). Sai thống kê → chặn nhầm alpha tốt.

> **Nguồn (bản đúng — fail-closed):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/audit.py:38-44` — `daily_returns_by_date()`
> dựng **chuỗi daily return** từ PnL của ACTIVE alpha; `audit.py:150-189` — kiểm tra tương
> quan **fail-closed**: nếu thiếu PnL của một alpha ACTIVE, hoặc số ngày giao dịch chồng lấn
> không đủ, thì **chặn** chứ không bỏ qua. Đây là hành vi đúng — im lặng bỏ qua một kiểm tra
> là cách tự bán mình một alpha sẽ bị reject.



### 5.3 Đừng học từ `results/` để quyết định "ngay lập tức"

Ledger đọc **giữa các run**, không phải trong cùng một run (trừ cơ chế reverse ở §4.6). Lý do:
một run có 45 alpha; 45 quan sát không đủ tách được hiệu ứng thật khỏi nhiễu. Nếu học trong run,
hệ thống sẽ phản ứng với nhiễu.

**Ngoại lệ duy nhất**: `reverse` — vì đó là **cùng một expression đã đo**, không phải suy luận từ
mẫu nhỏ.

> **Nguồn (tương tự trong hệ tham khảo):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:19-33` — quy tắc
> *"no optimistic merging"*: một bản ghi completed đáng tin **không bao giờ** bị ghi đè bởi
> lỗi transient sau; các lần completed lặp lại của cùng một identity được giữ thành **các
> attempt riêng biệt** (kèm timestamp), và bản đại diện là lần completed **mới nhất** —
> *không phải* lần có return cao nhất. Hành vi này chính là "không học trong run": chỉ khi
> một identity đã đo xong mới ghi, và ghi **mọi** lần đo, không chọn lần đẹp nhất.
>
> **Nguồn (vì sao phải có `retryable()`):** cùng file `:22-25` — identity mà *mọi* attempt đều
> transient thì **không dedupe** và **không phải nhãn âm**, `sim_id`/`alpha_id` được giữ để
> polling có thể tiếp tục. Nếu ledger coi timeout là thất bại thì nó học sai theo đúng cơ chế
> này — đó là lý do cột `outcome` và cột `passed` phải tách.



### 5.4 Đừng **sửa schema** của `results/*.csv` — nhưng vẫn phải **lưu lại** đủ để đọc

Năm CSV hiện tại có **schema ổn định** và được đọc lại ở nhiều nơi (`main.py:262-302` đọc chúng
để tổng kết). Thêm cột vào đó sẽ phá vỡ `RunDisplay.run_summary`.

Nhưng "không thêm cột vào CSV cũ" **không** có nghĩa là "ghi dữ liệu ra file khác rồi bỏ". Người
đọc phải thấy được:

| Nhu cầu | Cách đáp ứng |
|---|---|
| Xem kết quả alpha | **5 CSV hiện có + `alphas/*.json`** — không đổi, vẫn là nơi đọc kết quả |
| Xem **quyết định** nào dẫn tới alpha nào | `decisions.csv` — mở ra bằng `csv`/`pandas`/`grep` là hiểu |
| Xem **cây expression** và metadata field | `profiles.jsonl` — mở ra bằng `jq` là hiểu |
| Máy truy vấn nhanh cho TS | `heuristic_ledger.sqlite` — dẫn xuất, rebuild được từ `decisions.csv` |

> **Nguồn (mô hình "bản ghi người đọc nằm cạnh bảng máy đọc"):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/ledger.py:29-43` — bảng `candidates`
> lưu `expression`, `name`, `description`, `tags`, `category`, `fingerprint`, `duplicate_risk`:
> toàn bộ là **thông tin để con người đọc và hiểu**, không phải khoá máy. Bảng `simulations`
> (`:46-60`) mới là bảng phụ thuộc máy đọc. Hai tầng tách bạch — đúng như §4.7.
>
> **Nguồn (vì sao `description`/`tags` quan trọng):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/fingerprints.py:125-161` định nghĩa
> `core_expression()` và `core_skeleton_hash()` — cột `fingerprint` cho phép người đọc thấy hai
> expression khác bề mặt nhưng cùng cấu trúc cốt lõi. Không có cột đó, người đọc `decisions.csv`
> sẽ không bao giờ hiểu vì sao `rank(close)` và `close` lại là hai quyết định khác nhau.

**Không được làm:**

- ❌ Thêm cột mới vào `METRICS_CSV_COLUMNS` (`constants.py:476-482`) — phá vỏ `main.py:262-302`.
- ❌ Ghi quyết định vào file JSON phẳng không có header — không ai đọc nổi sau 3 tháng.
- ❌ Chỉ ghi vào SQLite rồi coi đó là "lưu data" — không ai mở SQLite bằng mắt.



### 5.5 Đừng dùng LLM để quyết định cấu trúc expression

`Functions/generation/llm/` đang được dùng để **diễn giải** expression thành readable form +
description (theo `expression_builder.py:755-788`) — đó là **sau khi** expression đã quyết định.
Dùng LLM để *sinh* expression sẽ:
- tốn thời gian hơn (LLM: 0.43 alphas/s — đã đo trong docstring `:757`);
- không đảm bảo operator count vừa budget;
- không cho tính trước được quyết định nào của nó đúng hay sai (không học được).

**LLM phù hợp ở tầng diễn giải, không phù hợp ở tầng quyết định.**

> **Nguồn (vì sao LLM không phải là tầng quyết định — và không repo nào làm vậy):**
> Cả bốn repo tham khảo đều **không** dùng LLM để sinh expression:
> `worldquant-alpha-mining/miners/gp_tree/` dùng typed grammar + genetic operators;
> `worldquant-miner/generation_two/skeleton_factory.py:281-286` sinh skeleton từ **template có
> định nghĩa sẵn**; `quant-alpha-automation` — dù tên "Genetic Alpha Miner" — thực chất là
> **random sampling thuần** (chi tiết ở `Reference-System-md/06`).
>
> **Nguồn (điều kiện tiên quyết mà LLM không thỏa):**
> `worldquant-alpha-mining/wq_pipeline/history_repo.py:60-62` — `OUTCOME_EXPRESSION_ERROR` là
> một outcome class riêng, tức platform **trả lỗi khi expression sai cú pháp**. Một LLM sinh
> expression không bảo đảm điều đó, và mỗi lần sai là một lần mất quota. Trái lại, các
> `grammar.py` của `gp_tree` **đóng** — operator sai là biết trước là fail, không tốn quota.
>
> **Nguồn (điều LLM làm tốt trong hệ tham khảo):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/ledger.py:29-43` — bảng `candidates`
> lưu `name`, `description`, `tags`, `category` cạnh `expression`. Đó là **tầng diễn giải**:
> sau khi expression đã quyết định, dùng để con người đọc và tìm lại. Đúng vị trí của LLM.

---



## Phần 6 — Kế hoạch triển khai cụ thể

### 6.1 G0 — Thu thập dữ liệu (không đổi hành vi)

**Thêm:**
- `Functions/heuristic/__init__.py`
- `Functions/heuristic/profile_writer.py` — ghi `profile` JSONL
- `Functions/heuristic/ledger.py` — SQLite append-only + `choose()` + `record()`

> **Nguồn (hình dạng module):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/ledger.py:1-60` — SQLite schema với
> bảng `candidates` (bản ghi đọc được của con người: `expression`, `name`, `description`,
> `tags`, `fingerprint`) và bảng `simulations` (bảng phụ thuộc máy đọc). G0 của project này
> dựng đúng hai bảng tương ứng: `profiles.jsonl` + `decisions.csv` (đọc được) và
> `heuristic_ledger.sqlite` (máy đọc).
>
> **Nguồn (vì sao phải có `profiles.jsonl` riêng thay vì parse lại CSV):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:1-16` — identity cần
> **normalized expression**; `Reference-System/worldquant-alpha-mining/wq_pipeline/fingerprints.py:125-146`
> cho thấy việc chuẩn hoá đòi hỏi **parse AST** (`parse_expression`), không phải regex trên
> text. Một CSV phẳng chỉ có text thì buộc phải parse lại mỗi lần — và sẽ vỡ mỗi khi thêm
> operator mới. `profile` là cây có cấu trúc, nên không có vấn đề đó.

**Sửa (nhỏ):**
- `Functions/submit/result_store.py:87` — `save_results` nhận thêm `profile=None`
- `Functions/submit/dispatcher.py:612, 627` — truyền `item["profile"]` vào `save_results`
- `main.py:507-541` (`enqueue_alpha`) — đưa `profile` vào `item`

**Không đổi:** bất kỳ quyết định sinh expression nào. G0 là **thu thập thụ động**.

**Rủi ro:** gần như không có. Đây là bước duy nhất có thể làm **không có lợi ích ngay** — và
đó là chấp nhận được, vì nó là điều kiện tiên quyết của mọi bước sau.



### 6.2 G1 — Heuristic 1 chiều: neutralization

**Sửa:** `expression_builder.py:584-604` — `_draw_neutralization` gọi
`ledger.choose("neutralization", self.NEUTRALIZATIONS, prior=self.NEUTRALIZATION_WEIGHTS)`.

**Đo:** tỷ lệ vượt ngưỡng theo từng neutralization, trên ledger, **so sánh trong cùng scope**.

**Điều kiện đi tiếp:** tỷ lệ pass của nhóm neutralization được TS chọn **≥** nhóm prior.

> **Nguồn (vì sao D9 là lever rẻ nhất):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:146-149` — khi thiếu sharpe,
> biến thể đầu tiên là đổi neutralization qua `("SUBINDUSTRY", "INDUSTRY", "MARKET")`. Đổi
> neutralization **không tốn operator nào** — nó là *setting*, không phải expression.



### 6.3 G2 — Bốn chiều cấu trúc

`region`, `universe`, `field_family`, `n_fields`. Mỗi chiều thêm một `choose()`.

> **Nguồn (vì sao đúng bốn chiều này):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:400-433` —
> bốn thành phần của score là `feasibility`, `quality`, `uncertainty`, `novelty`, và chúng được
> tính trên **family** (mức tương đương `field_family`), **budget cap** (mức tương đương
> `n_fields`), **source novelty** (mức tương đương `field_family` × region) và **prior**
> (mức tương đương prior tĩnh).
> `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:51-57` — region và
> universe là **stratum** (tầng trên cùng), nên chúng là hai chiều đầu tiên phải học.
>
> **Nguồn (vì sao `n_fields` là chiều học được):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:121-180` — độ phức tạp
> expression ảnh hưởng trực tiếp tới `feasible_rate`
> (`acquisition.py:83-88`: `n_completed / (n_completed + n_expression_error)`). Expression quá
> phức tạp thì **fail cú pháp**, và fail cú pháp không phải là "alpha tệ" — nó là **không
> khả thi**.

**Đo:** pass rate theo nhóm, kiểm tra **không giảm** ở bất kỳ nhóm nào.



### 6.4 G3 — Phản hồi trong-run

Thêm bảng biến thể (§4.6) vào `dispatcher._process_alpha`. Mỗi nhánh phản hồi sinh **một**
biến thể, đẩy lên `queue_reverse` (đã có sẵn cơ chế ưu tiên + backpressure).

> **Nguồn (bản gốc của bảng biến thể):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:121-180` — `make_variants()`
> sinh biến thể **theo chiều deficiency** với thứ tự ưu tiên cố định: settings knob trước,
> window rescale sau, universe lever cuối cùng (`:176-179`). Bảng ở §4.6 phải giữ đúng thứ tự
> ưu tiên này, vì nó phản ánh **chi phí tăng dần** của mỗi lever.
>
> **Nguồn (điều kiện kích hoạt):**
> cùng file `:84-107` — `narrow_dim()` chỉ trả về khi **đúng một** metrics gate thất bại, và
> `:56-63` — `MARGINS` giới hạn biên gap. G3 phải có cả hai điều kiện, nếu không hệ thống sẽ
> đẩy biến thể cho cả những alpha thất bại nặng — lãng phí quota mà không có kỳ vọng.

**Đo:** tỷ lệ biến thể vượt ngưỡng so với tỷ lệ của alpha gốc trên cùng nhánh.



### 6.5 G4 — Điều chỉnh quanh prior thay vì thay prior

Khi ledger đủ mạnh, thay vì thay trọng số, **giới hạn TS trong vùng prior cho phép**:

- `neutralization`: chỉ cho TS chọn trong top-5 theo prior, trừ khi TS tự tin rõ ràng
  (θ vượt ngưỡng tin cậy).
- `decay`: chỉ cho TS chọn trong `DECAY_BY_FAMILY[family]` — **không bao giờ ra ngoài dải đã đo**.

> Lý do: `DECAY_BY_FAMILY` và `NEUTRALIZATION_WEIGHTS` là kết quả đo có kiểm chứng trên held-out
> halves. Heuristic chạy trên dữ liệu thực của account này phải **bị ràng buộc bởi** kết quả
> đó, không được phép vượt nó — nếu không, mọi "cải thiện" chỉ là overfit vào dữ liệu của chính
> account.

> **Nguồn (mẫu "ràng buộc trong, không tự do"):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py:68-82` — `UNIVERSE_NEIGHBORS`
> **giới hạn** biến thể chỉ trong các lane liền kề đã định nghĩa sẵn, và `:74-82` ghi rõ
> *"Universes outside the ladder (or missing from settings) get no universe variants."* Tức là
> ngay cả trong repo tham khảo, lever cũng **không** được thử ở đâu tuỳ ý.
>
> **Nguồn (vì sao cần một "escape hatch" hẹp):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:383-397` —
> `card_source_novelty()` trả về `1.0` cho data-source mà ACTIVE set **chưa** dùng. Tức là
> "cho phép ra ngoài dải đã đo" là có cơ sở — nhưng chỉ khi dữ liệu thật chỉ về nguồn đó.
> Ngưỡng `0.5` là hằng số **đề xuất**, phải hiệu chỉnh sau G1/G2, không phải giá trị đã kiểm chứng.

---



## Phần 7 — Câu hỏi cần trả lời trước khi viết code

| # | Câu hỏi | Vì sao chặn | Cách trả lời |
|---|---|---|---|
| 1 | `categoryid` của field có phân biệt được các họ nguồn dữ liệu không? | `field_family` là khoá chính của ledger | đọc `Docs/categoryid.md` + vài dòng metadata trong cache |
| 2 | Có bao nhiêu scope **thực sự** khác nhau trong `config/scopes.yaml`? | quyết định kích thước ledger | đọc `config/scopes.yaml` |
| 3 | `results/*.csv` có đủ cột để suy ra `field_family` không? | nếu đủ thì khỏi cần `profiles.jsonl` | đọc header của 1 CSV (chỉ header, **không** đọc dữ liệu) |
| 4 | `IntegerSampler` / `FloatSampler` có hỗ trợ phân phối Beta không? | TS cần Beta | đọc `Functions/utils/random.py` |
| 5 | `dispatcher` chạy ở thread, ledger ghi từ nhiều thread — khóa gì? | ledger phải nhất quán | dùng SQLite `BEGIN IMMEDIATE` + WAL, hoặc ghi theo batch |

> **Nguồn (câu 1 — `categoryid` có đủ để làm `field_family` không):**
> `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:320-376` —
> `load_active_occupancy()` **chỉ dùng `category` của field** để tính `cat_share`, và
> `:379-397` — `card_source_novelty()` chỉ xét **primary field role** (`:387-393` có `break`).
> Nếu `categoryid` của project đủ để tách các họ nguồn, thì nó tương đương `category` ở đó và
> câu hỏi được trả lời "có". Nếu không, phải xuống sâu hơn (`dataset`) — cũng được, vì cơ chế
> đó chỉ cần **một** khoá category, không cần tên field.
>
> **Nguồn (câu 4 — sampler có hỗ trợ Beta không):**
> `Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py:52-54` —
> `ThompsonSamplingArm.sample()` dùng `np.random.beta(self.alpha, self.beta)`, tức là **không
> cần** sampler nội bộ nào — `numpy` có sẵn. Nhưng lưu ý: `np.random.beta` **không** seed
> được từ `IntegerSampler`/`FloatSampler` của project, nên phải kiểm tra xem `Functions/utils/
> random.py` có cơ chế seed chung hay không — nếu có, TS sẽ phá tính tái lập (Rule 04:
> *"Pin the seed at every entry point"*).
>
> **Nguồn (câu 5 — ghi ledger từ nhiều thread):**
> `Reference-System/worldquant-alpha-mining/wq_pipeline/ledger.py:46-65` — bảng có `sim_id TEXT
> UNIQUE`, và `:61-65` cảnh báo về `INSERT OR REPLACE` với `sim_id=''`. Bài học cho thiết kế
> đồng thời: **`UNIQUE` + `NULL` thay vì `''`**, và **không** dùng `INSERT OR REPLACE` cho bảng
> append-only.

**Câu 3 đáng chú ý:** nếu CSV hiện tại **đã** đủ cột (chứa `expression` + `scope`), thì có thể
bỏ qua `profiles.jsonl` và suy ra family từ `expression` bằng cách parse lại. Nhưng `expression`
là **text**, còn `profile` là **cây có cấu trúc** — parse text để suy ra family là **thỏa
thuận tệ hơn** và sẽ vỡ khi thêm operator. Đây là lý do `profiles.jsonl` đáng giá dù CSV đủ.

---



## Phần 8 — Tóm tắt

> `Brain-Alpha-API` **đã có** một hệ thống heuristic tốt ở **tầng cấu trúc**: prior có đo đạc cho
> neutralization (`expression_builder.py:309-321`), dải decay/truncation theo family
> (`:235-239`, `:257-261`), thang giảm chất lượng pool khi vượt budget (`:428-438`), và các quy
> tắc chống lỗi (`:153-160`, `:1084-1114`).
>
> Nó **thiếu** ở **tầng phân bổ**: không có đường đi từ kết quả về bộ sinh
> (`result_store.py:87-124` chỉ ghi, không ai đọc), không có state giữa các run, không có khái
> niệm outcome taxonomy, và các quyết định cấu trúc lớn nhất — region, universe, field, số field —
> đều là hằng số hoặc uniform (`:524-525`, `catalog/data.py:384-390`, `main.py:729, 737`).
>
> Cơ chế phản hồi **đã có sẵn một ví dụ đang chạy tốt**: alpha sai dấu thì `reverse` của nó
> được đẩy lên queue ưu tiên (`dispatcher.py:610-619`). Đó là mẫu để mở rộng.
>
> **Đề xuất:** xây một **ledger** (`Functions/heuristic/ledger.py`) gom mọi quyết định dưới
> khoá cấu trúc, điều khiển chọn bằng **Thompson Sampling** với **prior tĩnh làm trạng thái mặc
> định**, mở rộng cơ chế `reverse` thành **bảng biến thể theo nhánh phản hồi** (tăng/giảm
> decay theo chiều suy ra từ công thức fitness, đổi neutralization — phép biến đổi rẻ nhất vì
> không tốn operator), và triển khai theo **4 giai đoạn có kill criterion**, bắt đầu bằng G0
> thu thập `profile` — vì không có nó thì không có gì để học.
>
> **Mọi cơ chế trên đều có tiền lệ đã đọc và trích dẫn trong `Reference-System/`:**
> Thompson Sampling → `worldquant-miner/generation_two/evolution/advanced_bandits.py:41-108`;
> ledger SQLite → `worldquant-alpha-mining/wq_pipeline/ledger.py:46-60`; khoá identity +
> outcome taxonomy → `worldquant-alpha-mining/wq_pipeline/history_repo.py:12-16`, `:51-73`;
> bảng biến thể theo nhánh phản hồi → `worldquant-alpha-mining/wq_pipeline/marginal.py:56-63`,
> `:121-180`; điều kiện dừng → `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:92-134`;
> novelty theo data-source → cùng file `:320-397`; phân loại hot/cold operator →
> `worldquant-miner/generation_two/skeleton_factory.py:292-377`.
> **Bảng tra đầy đủ ở §0.1; phần tự nghĩ thêm — §0.2.**

---

> **Đọc theo hướng ngược:** mỗi đề xuất trong file này đều có **hai** đường về nguồn —
> (1) cột "Nguồn" ở bảng §0.1 nếu muốn xem implementation gốc; (2) khối `> **Nguồn (...)**`
> ngay dưới từng section nếu muốn xem **vì sao** cơ chế đó áp dụng được.
> Nếu một đề xuất không có cả hai, đó là chỗ cần bổ sung hoặc bỏ.

## Phần 9 — Phụ lục: bảng tra nhanh

### 9.1 Heuristic nào học được, heuristic nào không

| Heuristic | Vị trí | Học được? | Vì sao | Nguồn `Reference-System/` |
|---|---|---|---|---|
| `operator_count` | `:441-455` | **Không** | phải đúng tuyệt đối | `worldquant-alpha-mining/miners/gp_tree/grammar.py` (grammar đóng — operator sai = expression error, xem `history_repo.py:62`) |
| `SCALE_SENSITIVE` rank trước | `:153-160` | **Không** | sửa lỗi scale | `worldquant-alpha-mining/miners/gp_tree/grammar.py` (loại operator theo log lỗi thật) |
| `_contrasting_leaf` | `:1084-1114` | **Không** | chống biểu thức hằng | `worldquant-alpha-mining/wq_pipeline/fingerprints.py:125-146` (peel wrapper — lá phải mang thông tin) |
| `levels` 5 mức | `:428-438` | **Có** (mức nào thắng) | thứ tự là heuristic | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:92-116` (điều kiện dừng theo bằng chứng) |
| `NEUTRALIZATION_WEIGHTS` | `:309-321` | **Có** (trọng số) | đo được | `worldquant-alpha-mining/wq_pipeline/fitness.py:96-133` + `miners/hypothesis_search/acquisition.py:316-317` |
| `DECAY_BY_FAMILY` | `:235-239` | **Có** (dải) | đo được | `worldquant-alpha-mining/wq_pipeline/marginal.py:153-167` (decay là lever, `MAX_DECAY=64`) |
| `TRUNCATION_BY_FAMILY` | `:257-261` | **Có** (dải) | đo được | `worldquant-alpha-mining/wq_pipeline/marginal.py:167-169` (`trunc=0.08` là lever) |
| `FIELD_REUSE_PROBABILITY` | `:92` | **Có** | xác suất | `worldquant-alpha-mining/wq_pipeline/fingerprints.py:148-161` (đổi field = cùng skeleton) |
| `CONTRAST_JOIN_PROBABILITY` | `:149` | **Có** | xác suất | `worldquant-alpha-mining/wq_pipeline/marginal.py:146-149` (neutralization swap là lever rẻ) |
| `VARIADIC_PROBABILITY` | `:131` | **Có** | xác suất | `worldquant-alpha-mining/miners/gp_tree/grammar.py` (arity constraint) |
| Số wrapper | `:1215-1217` | **Có** | phân phối | `worldquant-alpha-mining/wq_pipeline/fingerprints.py:164-180` (`Deduper` chặn expression dưới mọi settings) |
| Region / delay / universe | `main.py:404-431`, `expression_builder.py:481-490` | **Có** | lựa chọn rời rạc | `worldquant-alpha-mining/wq_pipeline/history_repo.py:51-57` (`STRATUM_SETTINGS`) + `wq_pipeline/marginal.py:74-82` (`UNIVERSE_NEIGHBORS`) |
| Field / field type | `:524-525`, `catalog/data.py:384-390` | **Có** | lựa chọn rời rạc | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:320-397` (category share, primary role only) |
| `FIELD_COUNTS` | `main.py:737` | **Có** | lựa chọn rời rạc | `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:1-18` (attribution theo card) |
| Ngưỡng reverse | `constants.py:339` | **Có** | ngưỡng | `worldquant-alpha-mining/wq_pipeline/marginal.py:56-63` (`MARGINS` — ngưỡng hẹp theo chiều) |
| **Hiệu năng mô phỏng** | — | **Có** | mỗi lần mô phỏng là một mẫu | `worldquant-alpha-mining/wq_pipeline/marginal.py:43-45` (`FITNESS_TURNOVER_FLOOR = 0.125`) |
| **Tương quan với ACTIVE** | — | **Có** | quyết định có submit được không | `worldquant-alpha-mining/wq_pipeline/audit.py:38-44`, `:150-189` (fail-closed daily-return corr) |

> **Nguồn (cột cuối cho từng dòng):**
> - Dòng "loại A" (không học được): `worldquant-alpha-mining/wq_pipeline/history_repo.py:60-62`
>   (`OUTCOME_EXPRESSION_ERROR` — sai là fail, không phải tín hiệu) và
>   `wq_pipeline/fingerprints.py:125-146` (wrapper không đổi skeleton).
> - Dòng "loại B" (học được): `worldquant-miner/generation_two/evolution/advanced_bandits.py:41-108`
>   (mỗi key = một arm Bernoulli) và
>   `worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:400-433` (prior + uncertainty
>   + budget headroom).
> - Ranh giới loại A / loại B là **của riêng project này** — không repo nào phân biệt (xem §0.2).

### 9.2 Ba câu hỏi phải trả lời để biết hệ thống có học được không

1. **Có đủ tín hiệu không?** Một key cần ≥ 12 quan sát. Nếu `ALPHA_COUNT = 45` và có 15 key
   ứng viên ở một chiều, thì **45 < 12 × 15** → một chiều đơn lẻ **không đủ dữ liệu**. Đây là
   lý do G1 phải bắt đầu từ **một** chiều có **ít** ứng viên (neutralization có 11, nhưng
   `family` chỉ có 3 — **family là chiều đầu tiên nên làm**).
2. **Đo được gì?** Pass rate theo key, **trong cùng scope**, trên **cùng bộ điều kiện**. Nếu
   không kiểm soát scope, mọi so sánh là vô nghĩa.
3. **Biết khi nào học sai?** Kill criterion: một chiều làm pass rate giảm → **gỡ**, không sửa.

> **Nguồn (ba câu hỏi này là bản dịch của ba điều kiện đã có tiền lệ):**
>
> 1. *"Có đủ tín hiệu không?"* ↔ `Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py:69-74`
>    — `get_confidence()` trả `0.0` khi `alpha + beta <= 2`, tức arm chưa quan sát được coi là
>    **không chắc chắn**. Và
>    `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:92-94` —
>    `no_gain` chỉ kích hoạt khi `n_trials >= 8`: **không kết luận trước khi đủ mẫu**.
> 2. *"Đo được gì?"* ↔ `Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py:33-36`
>    — region/universe/delay là **stratum**: so sánh phải giữ cùng stratum. Và
>    `acquisition.py:126-131` — `n_gate_pass` tồn tại vì đếm heuristic **over-count**: phải đo
>    bằng **đường audit thật**, không bằng proxy dễ tính.
> 3. *"Biết khi nào học sai?"* ↔
>    `Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py:92-134` —
>    bốn điều kiện dừng, mỗi cái gắn với **một bộ đếm cụ thể** và **một ngưỡng cụ thể**.
