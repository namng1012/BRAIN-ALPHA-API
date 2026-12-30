## 2026-10-21T15:53:16Z | code-technique | score: 7

**Where:** `main.py` — `check_login` / `save_session` / `load_session` / `get_session`

**Pattern:** Session cache via persisted cookies + live expiry probe

**Why:** The BRAIN platform rate-limits `POST /authentication` (header `X-RateLimit-Limit-Minute: 5`, and Persona warns against more than 25 logins/day). Re-logging on every development run risks an account lockout. The JWT is issued as the session cookie `t`, and `GET /authentication` returns `{"token": {"expiry": <seconds_remaining>}}` for a live session (401 for a dead one) — so a cached cookie jar can be validated with a cheap GET instead of a full login.

**Reusable in:** Any script in this project that talks to the BRAIN API; the same `check_login` probe should gate every entry point before calling simulation endpoints.

**Sentiment:** 7 — non-obvious that the JWT lives in a cookie rather than the JSON body, and a reviewer would ask how lockout was avoided.

## 2026-10-21T16:08:34Z | code-technique | score: 8

**Where:** `main.py` — `start_session` (persona branch), `PERSONA_URL_PATH`

**Pattern:** Poll-based Persona verification with an out-of-band URL file

**Why:** The upstream `ace_lib.py` blocks on `input()` after printing the Persona inquiry URL, which forces the operator back to the terminal. Replaced with a `time.monotonic()`-based poll loop against the inquiry endpoint (`201` = verified) plus a 600 s deadline, so the script progresses unattended. Because a run may be detached (nohup/systemd/cron) or driven over SSH from a second machine, the inquiry URL is also written to `.brain_persona_url.txt` alongside the `print(..., flush=True)` — otherwise the link is lost to stdout buffering when no TTY is attached.

**Reusable in:** Any long-running BRAIN job that may need re-auth mid-run (simulation submits, data downloads) — the same "expose the link through a file, not just stdout" pattern applies to every interactive-auth step.

**Sentiment:** 8 — cross-cutting: it removes a hard human-in-the-loop block from every unattended run and is the only way the operator can verify from a different machine.

## 2026-10-21T16:15:16Z | code-technique | score: 6

**Where:** `Functions/login.py` — `class BrainLogin`

**Pattern:** Session-scoped class instead of module-level functions with globals

**Why:** The login logic needed per-instance state (`base_url`, `state_dir`, resolved file paths) that were previously module-level constants. `BrainLogin.__init__` resolves `state_dir` relative to the *package* (`Path(__file__).parent.parent / ".brain"`) rather than the CWD, so the script works regardless of where it is invoked from — relevant because the project is driven over SSH from arbitrary directories. The class also makes the `base_url` and `state_dir` overridable for tests without monkeypatching module globals.

**Reusable in:** Every future BRAIN module (simulation submit, data download) should take a `BrainLogin` instance rather than re-deriving the session — the session object is stateful and must be shared, not rebuilt per call.

**Sentiment:** 6 — a reviewer would ask why the state paths are not CWD-relative; the answer (SSH + arbitrary CWD) is not obvious from the diff.

## 2026-10-21T16:26:18Z | code-technique | score: 7

**Where:** `Functions/data.py` — `_flatten` / `_to_frame` / `BrainData.settings`

**Pattern:** Recursive flatten of nested catalog JSON into flat DataFrame columns

**Why:** The BRAIN catalog endpoints return nested objects (`category: {id, name}`, `dataset: {id, name}`, `themes: [...]`) whose key names collide across records — the existing `ace_lib.expand_dict_columns` renames to `category_id` but loses the sibling `name` key entirely when the nested dicts have different shapes, and it indexes `data[x].iloc[0]` which breaks on an empty result set. `_flatten` recurses with a `prefix` accumulator so every leaf becomes `parent_child` (`categoryid`, `categoryname`, `datasetid`, `datasetname`) with no collision and no row loss.

**Reusable in:** Any BRAIN endpoint returning nested JSON — simulations, alphas, `/options` settings payloads. The same helper replaces `expand_dict_columns` from `Docs/ACE_API__Gold_/helpful_functions.py` (which should then be deleted to avoid two divergent flatteners).

**Sentiment:** 7 — reviewer would ask "why not `json_normalize`"; the answer is that the BRAIN payload has same-named nested dicts with different inner keys, which `pd.json_normalize` leaves partly ambiguous.

## 2026-10-21T16:47:38Z | code-technique | score: 7

**Where:** `Functions/data.py` — `BrainData.settings`, `BrainData.combinations`

**Pattern:** Enumerate the valid scope space from a single `OPTIONS` call, not from N data calls

**Why:** The set of valid `(instrumentType, region, delay, universe)` scopes is fully described by the `OPTIONS /simulations` payload: `region` nests under `instrumentType` directly, but `delay` and `universe` nest one level deeper under `instrumentType -> region`. Reading that tree directly yields **44 valid scopes** (12 regions × their allowed delays × their allowed universes) in one HTTP request. The alternative — deriving the scope space by probing `/data-sets` and `/data-fields` — costs 2 requests per scope and cannot distinguish "scope is invalid" from "scope has no data", so it is both 88× more expensive and logically wrong. A separate check confirmed the counts: 30 universe names across regions but only **21 distinct** names, so `TOP3000` under USA and `TOP3000` under GLB are different scopes and a universe name alone is not a valid key.

**Reusable in:** Any simulation-submit / data-download module that needs to fan out over the scope space; the same `OPTIONS` tree is the authoritative source for what the platform accepts, and it should be fetched once and reused rather than re-fetched per call (see `combinations()` calling `settings()` on every invocation).

**Sentiment:** 7 — the "scope space is a tree, not a flat list" nesting difference is invisible until you diff the raw JSON, and a reviewer would question why a single universe name was being treated as a unique key.

## 2026-10-21T16:47:38Z | code-technique | score: 6

**Where:** `Functions/data.py` — `BrainData._get`, `BrainData.summary`

**Pattern:** Known fragility: catalog GET has no retry on a non-JSON body

**Why:** `BrainData._get` sleeps based on the `X-RateLimit-Remaining-Second` header and then calls `r.json()` with no error handling. Running `summary()` over the full 44-scope space (88 catalog requests) reproduces a crash: `GET /data-fields` returns a non-JSON body under rate limiting, and `requests` raises `requests.exceptions.JSONDecodeError: Expecting value: line 1 column 1 (char 0)`. The header-based sleep is not sufficient protection because the limit applies per-second across the whole session, and a single scope's two requests are back-to-back.

**Reusable in:** Any long fan-out over the BRAIN catalog — a retry-on-non-JSON wrapper (parse attempt, sleep, re-request) belongs in `_get` so that every caller inherits it, rather than being re-implemented per script.

**Sentiment:** 6 — a reproducible failure of the main catalog path; not a subtle scientific issue but it blocks the full-scope sweep.

## 2026-10-21T16:47:38Z | code-technique | score: 5

**Where:** ad-hoc enumeration scripts (not committed)

**Pattern:** Reading the settings tree by hand instead of reusing `BrainData.settings`

**Why:** The first attempt at listing regions/delays/universes re-derived the `OPTIONS` nesting inline and called `settings()` three times in one script, wasting requests against the rate limit. The committed `BrainData.settings` already normalises the tree into `{"instrumentType": [...], "region": {...}, "delay": {...}, "universe": {...}}` and should be the single entry point.

**Reusable in:** All ad-hoc catalog exploration scripts.

**Sentiment:** 5 — routine mistake, no paper impact, recorded only as a reminder that `settings()` is the canonical accessor.

## 2026-10-21T17:21:58Z | code-technique | score: 8

**Where:** `Docs/random-field-pipeline-proposal.md` §1.2 — filter key phẳng vs phân cấp trên `GET /data-fields`

**Pattern:** API filter dạng phân cấp bị server bỏ qua âm thầm; chỉ key dạng phẳng mới lọc thật

**Why:** Theo schema `OPTIONS /data-fields`, filter hợp lệ về mặt tài liệu là `category.id` / `category.name` / `dataset.id`. Thực tế đo được: `&category=model` lọc đúng (50/50 record đúng category), còn `&category.id=model` và `&category.name=Model` bị **bỏ qua hoàn toàn** — HTTP 200, `count=10000`, 50 record trả về trộn `model`/`fundamental`/`earnings`/`analyst`. Riêng `&dataset.id=model109` thì lại chạy đúng (count=544). Thêm nữa, `count` bị cap 10 000 khi có `limit`, nên `count` không phản ánh số lượng thật của tập đã lọc.

**Bài học (generalise):** với API filter phân cấp kiểu `a.b=c`, phải **verify bằng cách kiểm tra giá trị trong record trả về**, không tin `count` và không tin schema. Một query trả 200 nhưng lọc sai là kiểu bug im lặng tệ nhất vì không có tín hiệu nào báo sai.

**Reusable in:** Mọi lần gọi `GET /data-fields` / `GET /data-sets` có filter; và bất kỳ API nào khác trong project có filter dạng phân cấp.

**Sentiment:** 8 — silent-wrong-answer trap, ảnh hưởng trực tiếp tính đúng của mọi tập dữ liệu lấy từ catalog.

## 2026-10-21T17:21:58Z | code-technique | score: 8

**Where:** `Docs/random-field-pipeline-proposal.md` §1.1, §2 — pagination window và ý nghĩa thật của `universe`

**Pattern:** API chỉ cho cửa sổ 10 000 item, nhưng một request không filter trả ra toàn bộ; và `universe` là tham số trang trí, `region`/`delay` mới là tham số thật

**Why:** Hai phát hiện đo được bằng cách so tập `id` giữa các scope: (1) `GET /data-fields?<scope>` **không** `limit` trả về đúng 75 926 records trong 1 request 41.4 MB / 5.5 s, `count` khớp `len(results)`; nhưng `limit` tối đa 50, `offset+limit ≤ 10 000`, có filter mà không `limit` → 400, và `type=MATRIX` (57 356 field) không enumerate hết được → buộc phải tải unfiltered rồi lọc local. (2) `USA/1/TOP3000` và `USA/1/TOP500` trả về **cùng một tập 75 926 id** (Jaccard 1.000), còn `delay` cắt 82 % field (13 547/75 926 chung) và `region` gần như tách rời (Jaccard 0.239). Server cũng không hỗ trợ `sort`/`random`/`seed` (đều 400).

**Bài học (generalise):** trước khi xây pipeline phân trang, hãy thử **bỏ tham số phân trang** — nhiều API trả toàn bộ collection trong một response. Và đừng giả định mọi tham số scope đều có tác dụng: phải đo overlap thực tế để biết tham số nào thực sự lọc.

**Reusable in:** `Functions/data.py` (`_get`, `datafields`) và bất kỳ module fan-out nào sau này; mọi tính toán "kích thước catalog" phải dedup theo `id` chứ không cộng dồn theo scope.

**Sentiment:** 8 — thay đổi kiến trúc pipeline (1 request thay vì 44 request × phân trang) và sửa một nhận định sai đã viết trong `Docs/platform/catalog/data-description.md`.

## 2026-10-21T17:21:58Z | methodology | score: 8

**Decision:** Frame lấy mẫu phải được **đóng băng bằng content-hash của tập field id**, không chỉ bằng `seed`; và `frame_id` phải ghi kèm cặp `(region, delay)`.

**Alternatives considered:**
- Chỉ pin `seed` — rejected, catalog là mục tiêu động (4 042 field mới sinh trong 2026-04, 22 736 trong 2026-03), nên cùng `seed=42` ở tuần sau ra bộ khác → kết quả không tái lập được.
- Ghi `scope` chuỗi vào log — insufficient, vì `universe` không đổi tập id: `USA/1/TOP3000` và `USA/1/TOP500` cho cùng tập id nhưng là hai backtest khác nhau về ngữ nghĩa.
- Pin theo timestamp tải — rejected, timestamp không xác định nội dung tập; phải là hash của chính tập id.

**Rationale:** Reproducibility của một nghiên cứu alpha phụ thuộc vào việc "3 field này" có tái lập được hay không, và điều đó phụ thuộc tập field chứ không phụ thuộc tham số RNG. `frame_id = sha256(sorted(field_ids))[:8]` + `(region, delay)` là đại lượng tối thiểu để tái lập bit-exact sau này.

**Impact on reported results:** Mọi bảng kết quả phải kèm `frame_id` và `(region, delay)`; nếu không, "random 3 field" là một claim không kiểm chứng được. Khi catalog thay đổi, `frame_id` đổi → kết quả cũ không cộng dồn được với mới → phải tái chạy toàn bộ.

**Sentiment:** 8 — a reviewer will ask "which 3 fields, and can I re-run that?"; the hash is the whole answer.

## 2026-10-21T17:21:58Z | methodology | score: 7

**Decision:** Trong `Docs/random-field-pipeline-proposal.md` §8, đề xuất chạy **song song hai phương án lấy mẫu**: A (uniform trên field, làm null baseline) và D (cluster-aware, mỗi id-prefix family 1 field), kèm báo cáo phân phối category/dataset của các draw.

**Alternatives considered:**
- Chỉ A — rejected, uniform trên field cho phân phối Model+Analyst ≈ 47 %, nên "random feature baseline" thực chất là *Model-heavy baseline*; gọi tên như vậy là sai lệch.
- Chỉ D — rejected, D dễ bị reviewer chất vấn là đã cấu trúc sẵn (mỗi draw đều "đẹp" theo family) → thiếu null baseline để so sánh.
- Chỉ B (stratified theo category) — deferred, phủ nghĩa 16 nhóm nhưng vẫn để lệch ở cấp dataset (dataset lớn nhất chiếm 8.8 % field, HHI 0.0216 → hiệu dụng 46.3/286 dataset).
- Bỏ qua kiểm soát family — rejected: 1 278 id-prefix nhưng top 5 prefix đã chiếm 12 972 field; 3 field có thể ra 3 biến thể của cùng khái niệm → chỉ 1 feature độc lập, và đây là lỗi thiết kế reviewer dễ chỉ ra.

**Rationale:** Bất kỳ baseline ngẫu nhiên nào cũng phải trả lời được "feature của bạn có thực sự độc lập không" và "baseline của bạn thiên về nhóm nào". A cho null trung thực, D cho kiểm soát independence, và báo cáo phân phối mẫu là câu trả lời bắt buộc cho cả hai.

**Impact on reported results:** Hai bảng kết quả riêng, không gộp; mọi claim về "random feature" phải kèm phương án lấy mẫu đã dùng. Nếu chỉ chạy A và bỏ D, claim "3 feature độc lập" không đứng được.

**Sentiment:** 7 — this is the difference between a defensible null baseline and a reviewer-obvious design flaw.

## 2026-10-22T04:25:00Z | code-technique | score: 7

**Where:** `Functions/data.py` — `BrainData._get`; `sweep_scopes.py`

**Pattern:** Retry-on-non-JSON trong `_get`, và phải suy ra `universe` hợp lệ từ `combinations()` chứ không hardcode

**Why:** (1) Rate limit tính theo *giây* trên toàn session, nên request liên tiếp có thể nhận body HTML; `r.json()` raise `JSONDecodeError`. Bọc `for attempt in range(GET_MAX_ATTEMPTS)` với `except requests.exceptions.JSONDecodeError` → sleep → thử lại, giữ nguyên hành vi cũ (raise) khi hết attempt. Sau khi sửa, 61 request sweep chạy sạch. (2) Lần sweep đầu **âm thầm cho kết quả sai**: hardcode `universe="TOP3000"` cho mọi cặp `(region, delay)` → 13/17 cặp trả 0 field, tổng field chỉ 89 629 thay vì 125 753. `TOP3000` chỉ hợp lệ với USA; phải map `(region, delay) → universe` từ `combinations()`.

**Bài học (generalise):** scope không hợp lệ **không** báo lỗi — API trả HTTP 200 với tập rỗng. Số 0 là tín hiệu của tham số sai, không phải "vùng dữ liệu trống". Khi fan-out catalog, luôn lấy giá trị tham số từ `OPTIONS` thay vì viết cứng.

**Reusable in:** Mọi module gọi catalog; `sweep_scopes.py` là script đo baseline dùng lại được.

**Sentiment:** 7 — lỗi "0 record" là loại bug im lặng tệ nhất: sweep vẫn chạy xong, vẫn in số liệu, nhưng số liệu sai 29 %.

## 2026-10-22T04:25:00Z | methodology | score: 8

**Decision:** Kích thước catalog toàn platform phải báo cáo là **số id duy nhất sau dedup** (441 dataset id, 125 753 field id), không phải tổng cộng theo scope (6 805 dataset-scope, 332 171 field-scope).

**Alternatives considered:**
- Báo tổng theo scope — rejected, đếm trùng 12–15 lần; con số 332 171 gây ấn tượng giả và sai về mặt khoa học.
- Chỉ báo scope `USA/1/TOP3000` (286 dataset / 75 926 field) — insufficient, đây là 1 trong 44 scope hợp lệ và không đại diện platform.

**Rationale:** "Có bao nhiêu data trên BRAIN" là một câu hỏi phải trả lời được ở cấp *catalog*, không phải cấp *scope*. `region` và `delay` cắt tập id gần như tách rời (Jaccard 0.239 giữa USA và GLB) nên cộng dồn theo scope đòi hỏi giả định overlap mà ta đo được chứ không giả định.

**Impact on reported results:** Mọi claim về "toàn bộ data của BRAIN" trong paper phải ghi rõ: 441 dataset id, 125 753 field id, dedup theo `id` trên 17 cặp `(region, delay)` + 44 scope. Ứng dụng chỉ dùng 1 scope thì con số là 286/75 926, và phải nói rõ đó là phạm vi nghiên cứu chứ không phải giới hạn nền tảng.

**Sentiment:** 8 — con số này sẽ xuất hiện trong abstract/intro; reviewer sẽ hỏi "platform-wide hay scope-specific?" và câu trả lời phải là con số dedup.

## 2026-10-22T05:00:00Z | code-technique | score: 6

**Where:** `main.py` — `sys.stdout.reconfigure(encoding="utf-8", errors="replace")`

**Pattern:** Re-encode stdout trước khi in text lớn chứa ký tự ngoài cp1252

**Why:** `datasets.to_string()` với cột `fielddescriptions` sinh ~11 MB text có chứa `U+2011` (non-breaking hyphen). Trên Windows console mặc định cp1252, `print` raise `UnicodeEncodeError: 'charmap' codec can't encode character '\u2011' in position 10393792` — tức là crash **sau khi** toàn bộ API call đã xong, mất công. `sys.stdout.reconfigure(encoding="utf-8", errors="replace")` ở đầu `main()` sửa cả hai vấn đề: encoding và ký tự thay thế.

**Bài học (generalise):** trên Windows, bất kỳ code nào in text tải từ API có thể gặp ký tự ngoài cp1252 thì phải re-encode stdout **trước** khi in, không phải sửa sau khi đã crash. `errors="replace"` biến ký tự lạ thành `?` thay vì abort cả job.

**Reusable in:** Mọi entry point in dữ liệu thô ra stdout; `sweep_scopes.py` hiện chỉ in số đếm nên chưa cần, nhưng nếu in danh sách field thì cần.

**Sentiment:** 6 — lỗi môi trường đặc thù Windows, không phải vấn đề khoa học, nhưng chặn cả pipeline.

## 2026-10-22T08:27:00Z | code-technique | score: 8

**Where:** `Functions/cache.py` — `save_cache`, `ScopeCache.take`

**Pattern:** Lưu table vào `.npz` theo lưới (cột × block) để đọc là lazy theo từng archive member, rồi trả về đúng thứ tự yêu cầu

**Why:** `np.load` giải nén **mỗi member khi member đó được chạm tới**, không phải cả archive. Nên nếu mỗi (cột, block 8192 dòng) là một member riêng, thao tác "lấy 3 dòng ở 4 cột" chỉ nạp ≤ 12 member thay vì toàn bộ 115. Đo thật trên catalog 47 706 dòng × 19 cột (4.4 MB): đọc 3 dòng × 4 cột = **12.2 ms**, đọc 3 dòng × 19 cột = 168 ms, full scan = 820 ms → chọn lọc nhanh hơn full scan 66.9×.

Hai lỗi phải sửa khi làm:
1. **Thứ tự**: gom dòng theo block rồi phải scatter về thứ tự gọi — cần `restore = np.argsort(order)` với `order = np.argsort(idx)`. Thiếu bước này trả về đúng *dữ liệu* nhưng sai *thứ tự*, và test bằng `frame.iloc[idx].equals(...)` mới bắt được.
2. **dtype**: một bản dtype không đủ. `numpy_dtypes` (bản ghi vào archive, dùng `U`/`int8`/`float64` để **không cần pickle**, nên `allow_pickle=False` vẫn hợp lệ) khác `pandas_dtypes` (bản khôi phục, phải trả về `str`/`bool`/`int64` gốc). Lưu 1 bản → round-trip đổi `str`→`object`, `bool`→`int8`, `int`→`float64`.

**Bài học (generalise):** format "phẳng" một cột (CSV) buộc phải parse toàn bộ file để biết record nào ở dòng nào. Format lưu trữ theo *block* + *lazy member* biến "đọc vài dòng" thành thao tác O(cột cần × block chạm), và quan trọng hơn là **giữ được thứ tự dòng bằng row position** — nên tập eligible phải lưu là `.npy` chỉ chứa index, không phải một bản copy của dữ liệu.

**Reusable in:** Mọi cache catalog cần đọc theo lựa chọn (sample, filter, backtest theo tập field); và mọi bảng lớn cần tra cứu ngẫu nhiên mà không muốn nạp hết vào RAM.

**Sentiment:** 8 — reviewer sẽ hỏi "vì sao không parquet"; câu trả lời là parquet cần `pyarrow` (dependency mới) và không cho lazy row-block trong khi npz có sẵn trong numpy.

## 2026-10-22T08:53:00Z | code-technique | score: 7

**Where:** `Functions/cache.py` — `save_cache`, `ScopeCache.eligible`; `main.py` — vòng lặp `FIELD_TYPES`

**Pattern:** Một archive per (scope, field type), với tập eligible là **member bên trong** archive chứ không phải file `.npy` rời

**Why:** Layout cũ (`1 npz` + `3 npy` rời) có 2 vấn đề: (1) người đọc phải biết quy ước ghép file nào với file nào, và phải chịu 4 file cho 3 khái niệm; (2) file `.npy` rời không mang metadata scope/type nên không tự mô tả được. Layout mới: `{scope_key}_{type.lower()}.npz` chứa snapshot **chưa lọc** của type đó + member `eligible` (row position) + `meta` có `field_type` và `catalog_frame_id` (hash chung của toàn catalog → biết 3 archive cùng snapshot).

Lỗi logic phải tránh: layout cũ cache `fields` **đã** lọc `coverage`/`dateCoverage` rồi mới tính `eligible_idx` → tập eligible trùng toàn bộ. Layout mới cache snapshot chưa lọc, suy ra eligible local → đúng nguyên tắc "cache raw, lọc local".

**Bài học (generalise):** khi một file cache phục vụ nhiều "view" (type, split, filter), để các view nằm **trong** file chính dưới dạng member thay vì là file rời — file chính tự mô tả đầy đủ, và không có "orphan index" khi copy/move cache. Đồng thời: điều kiện lọc phải được áp dụng **đúng một lần**, và cache phải chứa trạng thái *trước* lọc nếu ta muốn đổi ngưỡng lọc mà không tải lại.

**Reusable in:** Mọi cache cần tách nhiều "view" từ một tải về; mọi pipeline có bước lọc tham số hoá (`MIN_COVERAGE`) — ngưỡng lọc phải nằm ngoài cache để đổi được mà không tải lại.

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao eligible nằm trong npz chứ không phải file riêng"; câu trả lời là khả năng tái lậc (self-describing cache) và tránh lỗi lọc hai lần.

## 2026-10-22T09:22:00Z | code-technique | score: 7

**Where:** `Functions/cache.py` — `cached_scope`, `ScopeCache.eligible_positions`; `main.py` — `fetch_scope` / `main`

**Pattern:** Cache-hit theo *folder scope* (all-or-nothing), và suy ra view từ raw snapshot thay vì lưu sẵn view

**Why:** Folder scope là ranh giới tự nhiên của một lần tải: nếu `cache/{region}_{delay}_{universe}/` tồn tại với đủ 3 file type thì snapshot đã được pin, không cần login và tải lại 41 MB (đo: 22.7 s → 9.0 s). Điều kiện **all-or-nothing** là bắt buộc: scope chỉ có 2/3 file thì phải tải lại toàn bộ, vì nếu chấp nhận partial thì sẽ trộn catalog mới với catalog cũ trong cùng một "scope" — đúng loại bug im lặng.

Bước thứ hai là bỏ member `eligible` khỏi archive: `eligible_positions(min_coverage)` tính lại từ cột raw `coverage`/`dateCoverage` đã lưu. Lý do: `eligible` lưu sẵn là **giá trị đóng băng tại thời điểm save** — đổi `MIN_COVERAGE` thì phải tải lại catalog, tức là ngưỡng lọc biến thành tham số "đòi tải lại". Với raw snapshot, ngưỡng là tham số sống. Chi phí: đọc 2 cột float64 × N dòng thay vì đọc 1 member int64 — vô hại (vài chục ms).

**Bài học (generalise):** khi cache phục vụ nhiều view, cache **dữ liệu gốc + hàm suy ra view**, không cache từng view. Và ranh giới "cache hit" phải là đơn vị nguyên tử: nếu một scope gồm nhiều file thì cache hit = đủ bộ file, không phải "file này tồn tại".

**Reusable in:** Mọi cache nhiều file theo scope; mọi pipeline có bước lọc tham số hoá sau bước tải.

**Sentiment:** 7 — "all-or-nothing" là điều kiện dễ bỏ sót (partial cache trông vẫn chạy được và cho ra kết quả sai).

## 2026-10-22T09:20:00Z | code-technique | score: 6

**Where:** `config/scopes.yaml`

**Pattern:** Ghi scope space của API dưới dạng cây region → delay → universe, kèm block `counts`, thay vì list phẳng

**Why:** `OPTIONS /simulations` **lồng** delay và universe dưới region, nên phép toán "region × delay × universe" (12 × 2 × 21) cho ra 504 tổ hợp — trong đó chỉ **44** là hợp lệ. Ghi list phẳng 504 dòng sẽ khẳng định những scope không tồn tại, và đó là loại bug im lặng đã ghi nhận ở sweep (scope sai trả HTTP 200 với 0 record). Cây giữ đúng quan hệ API và cho phép đếm lại 44 bằng `sum(n_scopes)`.

**Bài học (generalise):** khi snapshot một API có cấu trúc phân cấp, **giữ nguyên cấu trúc** trong file config. Dạng phẳng làm mất đúng thông tin quan trọng nhất (tổ hợp nào hợp lệ) và thay bằng một con số lớn hơn trông có vẻ "đầy đủ" nhưng sai.

**Reusable in:** Mọi config sinh từ API có nested choices; mọi tài liệu tham chiếu scope.

**Sentiment:** 6 — nguyên tắc rõ ràng nhưng file hiện chưa được code nào đọc nên chưa có tác dụng chống bug.

## 2026-10-22T09:27:00Z | code-technique | score: 7

**Where:** `config/scopes.yaml` (bản enumerate)

**Pattern:** Enumerate tập hợp hợp lệ thành list phẳng, thay vì giữ cấu trúc lồng của API

**Why:** Entry trước (09:20) khuyên "giữ nguyên cấu trúc API" — **sai trong trường hợp này**, và đây là correction. Lồng của API là artefact của settings widget, không phải ràng buộc: tập universe của một region không đổi theo delay (verify cả 11 region). Nên cây vừa phức tạp hơn, vừa không thuận tiện cho lấy mẫu. List phẳng 41 dict `{region, delay, universe}` làm mọi draw hợp lệ *by construction* → một lần `random.choice` là xong, không cần bước lọc/validate sau draw.

**Bài học (generalise):** "giữ nguyên cấu trúc nguồn" chỉ đúng khi cấu trúc mang **ý nghĩa**. Trước khi flatten, phải kiểm tra tính chất độc lập bằng dữ liệu thật chứ không suy ra từ vài ví dụ — ở đây mối quan hệ "universe ⊥ delay | region" là điều kiện để flatten mà không mất scope nào. Và cấu trúc phải phục vụ **cách sử dụng dự kiến**, không phục vụ hình dạng của API.

**Reusable in:** Mọi config sinh từ API nested; mọi bảng tra cứu mà mục đích là lấy mẫu.

**Sentiment:** 7 — sửa lại một khuyến nghị trước đó bằng bằng chứng đo trên live API, và làm file dùng được ngay cho mục đích đã nêu.

## 2026-10-22T09:36:00Z | code-technique | score: 7

**Where:** `main.py` — `load_scopes`, `fetch_scope(data, scope)`, `main`

**Pattern:** Tách session khỏi hàm tải scope, để **một** session phục vụ toàn bộ vòng lặp scope

**Why:** `fetch_scope` trước đây tự gọi `BrainLogin().get_session()` — chạy lặp 41 scope sẽ tốn **41 lần login**, vượt giới hạn nền tảng (5 lần/phút, 25 lần/ngày). Tách `BrainData` ra tham số và đăng nhập một lần ở `main()` giữ toàn bộ vòng lặp trong **1 session**. Điều kiện: chỉ login khi thật sự còn scope thiếu cache — nếu đã cache đủ thì cả run không cần auth, và phần "Login successful. JWT" không lộ token ra log.

**Bài học (generalise):** khi lặp trên một tài nguyên bị **giới hạn tần suất theo chính sách** (login, quota API), đơn vị tài nguyên phải được nâng lên một tầng — tách thứ bị giới hạn (auth) ra khỏi thứ bị lặp (tải scope), và chỉ xin nó khi thật sự cần. Ngược lại thì một vòng lặp hợp lệ vẫn chết vì hết quota.

**Reusable in:** Mọi batch job gọi API có auth rate-limit; mọi vòng lặp trên phạm vi lớn hơn số lần auth cho phép.

**Sentiment:** 7 — lỗi này chỉ lộ ra khi quy mô lặp vượt ngưỡng (41 > 25), nên dễ bị bỏ sót trong review.

## 2026-10-22T15:46:39Z | code-technique | score: 8

**Where:** `main.py` — `main()` (vòng lặp scope), `totals` / `grand_eligible` / `grand_total`

**Pattern:** Duyệt N scope dùng chung **một** biến tổng `catalog_total` gán đè trong vòng lặp, rồi cộng dồn — tạo ra con số scope-field bị đếm trùng mà vẫn trông như catalog size

**Why:** `catalog_total` được khởi tạo `0` **bên trong** mỗi scope, rồi `catalog_total = cache.catalog_total` gán đè 3 lần (MATRIX → VECTOR → GROUP), sau đó `totals.append((scope_key, n_eligible, catalog_total))`. Vì cả 3 archive của một scope cùng mang `catalog_total` nên bản thân vòng trong đúng; nhưng khi `grand_total = sum(t for _, _, t in totals)` cộng trên 41 scope thì **cùng một field được đếm 5–6 lần** (`EUR/1` có 5 universe cùng catalog). Đo trên cache hiện tại: 16 scope đã tải mới dùng **7** `catalog_frame_id` distinct → `grand_total` lớn hơn tổng field thật khoảng 2–3×, và `grand_eligible / grand_total` là **tỷ lệ theo scope-field**, không phải tỷ lệ field dùng được.

Cách phát hiện lỗi loại này không cần sửa code: đếm `catalog_frame_id` distinct trong cache và so với số folder. Không khớp ⇒ đang cộng dồn scope, chưa cộng dồn catalog.

**Bài học (generalise):** khi một pipeline duyệt nhiều "phiên bản" của cùng một dữ liệu và in tổng cuối, phải hỏi **"tổng này đếm cái gì, theo đơn vị nào?"**. Nếu 2 scope có cùng `content_hash`, chúng là cùng một đối tượng và mọi phép cộng phải deduplicate trước. Đây là biến thể của lỗi đã ghi ở `Docs/platform/catalog/data-description.md` §4.

**Reusable in:** Mọi chỗ in "tổng X / tổng Y" cuối pipeline; mọi bảng tổng hợp nhiều partition có nội dung trùng nhau.

**Sentiment:** 8 — con số in ra trông hợp lệ và sẽ vào bảng kết quả, nhưng đơn vị đo sai; reviewer chỉ cần hỏi "trong số field này có bao nhiêu field thật" là lộ.

## 2026-10-22T15:46:39Z | code-technique | score: 7

**Where:** `main.py:147` — `rng = np.random.default_rng()`; `Functions/cache.py` — `save_cache` (khối `meta`)

**Pattern:** RNG không seed, còn snapshot thì đã được pin bằng content-hash — độ lặp được chỉ đúng một nửa

**Why:** `main.py` dùng `np.random.default_rng()` **không truyền seed** → mỗi lần chạy ra bộ 5 field khác nhau, không tái lập được. Nhưng phần "có thể tái lập" thì đã làm rất chặt: `save_cache` ghi `meta` chứa `fetched_at`, `frame_id`, `catalog_frame_id`, `scope`, `field_type`. Thiếu duy nhất là `seed` của RNG (và index draw) trong `meta` hoặc output. Vấn đề phụ: 41 scope có 16 catalog khác nhau nhưng `catalog_frame_id` trùng nhau, nên `meta` **không phân biệt được scope nào sinh ra draw** nếu ta chỉ nhìn `frame_id`.

**Bài học (generalise):** "có seed" và "có seed + fingerprint của dữ liệu mà seed áp dụng lên" là hai mức tái lập khác nhau. `default_rng()` không seed = mức 0; `default_rng(42)` = mức 1, vẫn hỏng nếu cache đổi; `frame_id + seed + scope` = mức 2. Repo đã ở mức 2 cho phần dữ liệu nhưng mức 0 cho phần draw.

**Reusable in:** Mọi `rng` dùng để lấy mẫu trong pipeline nghiên cứu; và mọi output cần tái lập.

**Sentiment:** 7 — fix một dòng, nhưng thiếu nó thì toàn bộ công sức pin snapshot (`frame_id`, cache all-or-nothing) trở nên vô nghĩa vì không biết draw đó là từ đâu.

## 2026-10-22T18:31:01Z | code-technique | score: 7

**Where:** `main.py` — nhánh `else` của `if builder.needs_auth():`

**Pattern:** Báo cáo trạng thái hết hạn của một tài nguyên bằng cách gọi hàm kiểm tra **ở nhánh không tiêu thụ tài nguyên đó**, thay vì nhét hàm kiểm tra vào đường dẫn vốn đã tiêu thụ nó

**Why:** Cơ chế đếm ngược session **đã có sẵn** — `login.check_login()` trả về số giây còn lại qua `GET /authentication`. Nhưng nó nằm trong `get_session()`, mà `get_session()` chỉ chạy khi `needs_auth()` là `True`. Khi cache còn tươi thì nhánh login bị bỏ qua hoàn toàn ⇒ không có gì để in ⇒ user hỏi "tôi không thấy còn bao lâu". Đây không phải lỗi cơ chế mà là dòng báo cáo chưa từng được viết ra terminal.

Cách sửa đúng: `else: load_session()` rồi `check_login()`. Nhánh này **vốn đã có session trên đĩa** nên `check_login()` chỉ là 1 `GET` read-only — không tốn login nào, giữ nguyên ngân sách 25 login/ngày. Nếu đặt báo cáo vào `get_session()` thì bắt buộc phải login mới được báo cáo login → tự phá mục đích.

**Bài học (generalise):** khi một API có sẵn hàm "còn bao lâu", đừng gọi nó ở đường dẫn đắt tiền nhất. Tách báo cáo (read-only) khỏi hành động (tiêu thụ tài nguyên) — báo cáo thuộc về nhánh rẻ. Cách phổ biến hơn: `if needs_auth(): spend() else: report()`.

**Reusable in:** Mọi cặp "tiêu thụ / báo cáo" — token, quota, file lock, license seat.

**Sentiment:** 7 — không phải mới, nhưng dễ làm ngược lại: đặt báo cáo vào đường dẫn login vẫn "chạy được" nên trông như đúng cho tới khi người dùng hỏi không thấy gì.

## 2026-10-22T18:31:01Z.1 | code-technique | score: 7

**Where:** `Functions/cache.py` — `CatalogCache.expires_in_seconds()`

**Pattern:** Suy ra countdown từ **chính** hằng số mà quyết định hành vi dùng, thay vì khai một hằng số thứ hai cho mục đích hiển thị

**Why:** `CatalogBuilder.stale_scopes()` quyết định refetch bằng cách so `age_seconds(paths) > CATALOG_MAX_AGE_SECONDS`. Nếu viết `expires_in = MAX_AGE - age` với một hằng số riêng cho báo cáo, số in ra và quyết định của run có thể lệch nhau sau nàa khi ai đó đổi cadence. Viết `return CATALOG_MAX_AGE_SECONDS - self.age_seconds(paths)` buộc hai bên dùng **cùng một nguồn sự thật**, nên báo cáo không bao giờ tương phản với hành vi.

Quy ước dấu: âm = đã hết hạn. Cùng kiểu với `RELOGIN_THRESHOLD_SECONDS` trong `login.py` — deadline đo từ lúc lấy tài nguyên, kiểm tra **trước** khi dùng chứ không phải sau khi hỏng.

Một quyết định khác đáng ghi: chỉ in scope **hết hạn sớm nhất** (`min` theo `expires_in`) thay vì cả 41 scope. Vì `min` chính là cái quyết định run mai có phải login không — in hết sẽ làm nhiễu đúng thông tin cần đọc.

**Bài học (generalise):** mọi biểu hiển thị trạng thái hết hạn nên là hàm của điều kiện quyết định, không phải phép tính độc lập. Nếu đường báo cáo và đường quyết định tách rời, chúng sẽ nói dối nhau.

**Reusable in:** Quota theo tháng, EOL của thư viện, TTL của cache key khác.

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao không hardcode 15 ngày trong chuỗi in?", và câu trả lời (buộc dùng chung hằng số quyết định) là điều đáng giữ.

## 2026-10-23T07:12:00Z | code-technique | score: 7

**Where:** `Functions/data.py` — `BrainData.operators()`; `main.py` — khối in bảng operator cuối `main()`

**Pattern:** `/operators` là endpoint **duy nhất** của BRAIN không scope-scoped: không nhận `instrumentType`/`region`/`delay`/`universe`, trả list phẳng (không có `{"results": [...]}` như `/data-sets` và `/data-fields`), và `scope` là **list** cần `explode()`.

**Why:** Đọc được `/operators` mà **không tốn login**: `login.load_session()` đọc cookie đã cache, `check_login` xác nhận còn sống, `GET /operators` trả 200 — quota 25/ngày không bị trừ. Khác `/data-fields`: cái đó cần `BrainData` có session nên `run(None)` chỉ an toàn khi cache đầy đủ, còn `/operators` không có cache layer (không cần — 103 record, ~0.2 MB) và chỉ cần một session bất kỳ.

**Đo (2026-10-23, live):** 103 operator publish; `scope` = COMBO 101 / REGULAR 84 / SELECTION 27 → **84 REGULAR** trong 7 category: Time Series 30, Arithmetic 16, Logical 11, Group 10, Cross Sectional 7, Vector 7, Transformational 3. `level` chỉ có 2 giá trị thật: `"ALL"` (66/84) và `null` (18/84) — **không phải thiếu key** (đã kiểm tra: cả 103 record đều có key `level`), mà là platform chưa xếp hạng operator đó. `generate_stats`, `reduce_*`, `combo_a`, `self_corr` là COMBO-only; `in`, `universe_size` là SELECTION-only — không cái nào dùng được cho REGULAR alpha.

**Reusable in:** Bất kỳ endpoint BRAIN nào cần trả lời "có thực sự cần session không" trước khi đưa vào đường cache-only — câu trả lời phụ thuộc endpoint có scope-scoped hay không, không phụ thuộc nó nằm chung "nhóm catalog".

## 2026-10-23T17:31:00Z | code-technique | score: 7

**Where:** `Functions/operators.py` — class `OperatorTable` (`load` / `fetch` / `arg_names` / `bucket_of`); `main.py` — khối `/operators` sau login

**Pattern:** Tách quy tắc thuần tuý (`arg_names`, `bucket_of`) và đường I/O (`fetch`, `load`) vào **một** class, với `staticmethod` cho phần không phụ thuộc session. Đường đọc và đường ghi **trả cùng kiểu** (`DataFrame`), nên `main.py` chỉ cần một biến `operators` bất kể CSV có sẵn trên đĩa hay không.

**Why:** `save()` trả `Path` còn lời gọi muốn dữ liệu để dùng tiếp → buộc phải đọc lại CSV (`pd.read_csv`) lần nữa. Đổi cả hai vế thành `DataFrame` làm một lần đọc là đủ. Đồng thời `load()` là `staticmethod` vì đọc từ đĩa **không cần session** — đây là điểm quan trọng với `LOGIN_ALLOW = False`: bảng operator vẫn dùng được khi pipeline bị cấm gọi platform.

**Thứ tự trong `main.py`:** login → `/operators` → catalog. Nhánh 3 của `/operators` (không có CSV **và** `LOGIN_ALLOW = False`) phải **dừng** — không có gì để load, cũng không được phép fetch. Nhưng `return` ở nhánh lỗi phải nằm **sau** khối `/operators`, không phải trong nhánh `else` của login: nếu check `builder.needs_download()` nằm trong nhánh login thì `LOGIN_ALLOW = False` với catalog thiếu sẽ `return` **trước** khi tới xử lý `/operators`, và bảng operator trên đĩa sẽ không bao giờ được load.

**Reusable in:** mọi bước xử lý có hai đường (cache-hit / fetch) — cache-hit phải **trả cùng kiểu** với fetch, nếu không thì người gọi phải biết nó đang ở đường nào.

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao `load` là staticmethod?", và câu trả lời (đọc đĩa không cần session → `LOGIN_ALLOW=False` vẫn dùng được) là điều đáng giữ; bug thứ tự early-return là loại reviewer tìm ra khi đọc luồng điều khiển.

## 2026-10-23T17:31:00Z.1 | code-technique | score: 6

**Where:** `Functions/operators.py` — `bucket_of()`; `Docs/platform/catalog/all-operators.md`

**Pattern:** Verify refactor bằng **byte-identical**, không bằng "trông giống": `cmp` file CSV trước và sau, cộng md5. Với bảng phân loại, byte-identical là bằng chứng mạnh hơn nhiều so với so sánh shape/dtype.

**Why:** Khi đổi tên bucket (`MATRIX_CONSTANT` → `MATRIX_GENERATED`) hoặc refactor hàm → class, rủi ro lớn nhất là **âm thầm** đổi phân loại. `cmp` trên file CSV regenerate loại bỏ khả năng đó: cùng md5 `85b986a9...` nghĩa là 84 dòng, thứ tự, bucket, `expression`, `description` — tất cả y nguyên. Ba nhánh còn lại (CSV có / CSV không + login / CSV không + không login) chạy thật để xác nhận luồng điều khiển, không chỉ đọc code.

**Reusable in:** mọi thay đổi có thể tác động tới bảng sinh ra — cache CSV, parquet, snapshot archive. Chụp baseline trước khi sửa, `cmp` sau.

**Sentiment:** 6 — kỹ thuật quen thuộc nhưng dễ bỏ qua; ở đây nó là thứ duy nhất chứng minh việc đổi tên không đổi dữ liệu.

## 2026-10-24T07:13:11Z | code-technique | score: 7

**Where:** `Functions/operators.py` — `_balanced_buckets()`, `sample_int()`, `class MatrixBinary`

**Pattern:** Chia một khoảng số nguyên thành N bucket **theo tỉ lệ**, không theo số tuyệt đối: `_BUCKET_FRACTIONS = (5/252, 22/252, 66/252, 126/252)` × `count = max - min + 1`, rồi mỗi bucket được chọn **đều** (20% mỗi bucket) và một giá trị bên trong bucket được chọn đều.

**Why:** Khoảng lấy mẫu trong codebase này **không cố định** — window là `(1, 252)`, lag là `(0, 5)`. Bản đầu dùng `_REFERENCE_RANGE_SIZE = 252` + `_REFERENCE_CUTS = (5, 22, 66, 126)` rồi scale `round(count * cut / 252)`: nhìn có vẻ động nhưng vẫn **hard-code 252**, và cắt sai ở range không cùng tham chiếu. Chuyển sang tỉ lệ làm 252 thành **tham chiếu định nghĩa tỉ lệ** chứ không phải giả định về range: `(0, 100)` → `0-1, 2-8, 9-25, 26-49, 50-100` (đúng 1.98/8.73/17.46/23.81/48.02%) thay vì cắt theo ngày.

Kỹ thuật quan trọng đi kèm: **clamp cut để mọi bucket có ít nhất một số nguyên**. `cuts.append(max(cuts[-1] + 1, min(scaled_cut, count - (BUCKET_COUNT - index))))` — nếu không clamp, một khoảng lệch tỉ lệ có thể tạo bucket rỗng, và `rng.integers(low, high+1)` với `low > high` sẽ raise. Bucket rỗng cũng làm mất tính chất "mỗi bucket 20%".

**Reusable in:** mọi bài "chia khoảng thành bucket có xác suất bằng nhau" — sampling horizon, bucketing feature, stratified draw. Cùng pattern cho `bin_edges` khi cần dùng lại nhưng không phải uniform trong bucket.

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao không dùng `_REFERENCE_CUTS` scale theo 252?", và câu trả lời (252 là tham chiếu định nghĩa tỉ lệ, không phải giả định về range) là điều đáng giữ; kỹ thuật clamp cut chống bucket rỗng là thứ chỉ lộ ra khi range lệch tỉ lệ.

## 2026-10-24T07:13:11Z.1 | code-technique | score: 7

**Where:** `Functions/operators.py` — `OperatorProfile`, `MatrixBinary._profile()`

**Pattern:** Builder trả về **profile dict có kiểu** thay vì trả chuỗi: `category` + `name` + `config` (tham số **được rút ngẫu nhiên**, kèm giá trị platform thực sự nhận) + `inputs matrics` (field theo đúng thứ tự platform) + `expression` (FASTEXPR cuối). `TypedDict` dùng **functional syntax** vì key `'inputs matrics'` có khoảng trắng — class syntax của `TypedDict` không biểu diễn được key có space (đã verify: `SyntaxError` trên Python 3.14).

**Why:** Chuỗi FASTEXPR là **sink** — không parse được ngược, không biết field nào là input, không biết tham số nào được rút ngẫu nhiên. Bước sinh alpha sau này cần đúng ba thứ: danh sách field để chọn, giá trị tham số để replay, và chuỗi để gửi. Profile giữ cả ba trong một object, và `config` tách **tham số đã rút** khỏi **expression** đã render — nên replay chỉ cần `(seed, stream)` chứ không cần parse lại chuỗi.

Ranh giới của `config` là **tham số biến theo seed**, không phải "mọi tham số không phải matrix field": tham số cố định của operator (ví dụ `filter = true` của `add`/`multiply`/`subtract`) **không** nằm trong `config` — nó không đổi theo seed nên không cần lưu để replay. Đưa cả nó vào `config` sẽ làm profile phải chứa dữ liệu tĩnh, tức là dữ liệu mà đọc ra từ `expression` là biết.

Điểm dễ sai: thứ tự field. Platform đặt tên tham số **không nhất quán** — `ts_corr(x, y, d)` nhưng `ts_covariance(y, x, d)` và `ts_regression(y, x, d, …)`. Nên `inputs matrics` ghi theo thứ tự platform **thực sự nhận** (`ts_corr` → `[x, y]`, `ts_covariance`/`ts_regression` → `[y, x]`), và mỗi builder tự biết thứ tự riêng thay vì `get()` áp một quy tắc chung.

**Reusable in:** mọi bước sinh expression cho bucket còn lại (`MATRIX_UNARY` 40 operator, `VECTOR` 7, `GROUP` 9) — mỗi bucket một class, cùng kiểu `OperatorProfile`, thêm `category` riêng.

**Sentiment:** 7 — ranh giới "config chỉ chứa tham số biến theo seed" là điều reviewer sẽ hỏi khi thấy `filter` không nằm trong `config`; trả lời bằng lập luận replay là điều đáng giữ.

## 2026-10-24T07:23:07Z | code-technique | score: 7

**Where:** `Functions/operators.py` — `class IntegerSampler` (`buckets()`, `sample()`)

**Pattern:** Gom hằng số + hàm module-level thành class dùng `classmethod` khi hàm **đọc hằng số của chính class**: `BUCKET_FRACTIONS` / `BUCKET_COUNT` là hằng số class, `buckets()` và `sample()` là `classmethod` vì `buckets()` cần `cls.BUCKET_FRACTIONS` để cắt bucket.

**Why:** `staticmethod` sẽ buộc viết `IntegerSampler.BUCKET_FRACTIONS` thủ công ở mọi chỗ dùng — mỗi lần gõ tên class là một cơ hội để lệch. Với `classmethod`, `cls.BUCKET_FRACTIONS` là **một nguồn sự thật duy nhất**, và subclass đổi hằng số thì mọi method tự động theo. Đây là cùng nguyên tắc đã dùng cho `OperatorTable.arg_names()` / `bucket_of()`: quy tắc thuần tuý → `staticmethod`; quy tắc đọc hằng số class → `classmethod`.

Tên method cũng đổi theo: `_balanced_buckets()` → `buckets()`. Tiền tố `_balanced_` chỉ có tác dụng phân biệt với hàm module-level; bên trong class, "balanced" đã là ngữ nghĩa mặc định của `distribution="balanced"`, nhắc lại là thừa.

**Reusable in:** mọi cặp "hằng số + hàm dùng hằng số" — bảng tham số + hàm tra cứu, danh sách bucket + hàm chia bucket, từ điển + hàm build. Khi đó dùng `classmethod` chứ không phải module-level constant + `staticmethod`.

**Sentiment:** 7 — reviewer sẽ hỏi "vì sao `classmethod` chứ không phải `staticmethod`?", và câu trả lời (một nguồn sự thật cho hằng số bucket) là điều đáng giữ; verify bit-exact 240/240 trên bản refactor là thứ chứng minh việc đổi cấu trúc không đổi số.

## 2026-10-24T08:37:06Z | code-technique | score: 7

**Where:** `main.py` — 40 builder `MATRIX_UNARY` (dòng ~40-540), `MATRIX_UNARY_BUILDERS`, `abs_`

**Pattern:** Sinh FASTEXPR theo bucket dạng **hàm module-level, không class** — mỗi operator một `def` trả về profile dict, cộng một dict `MATRIX_UNARY_BUILDERS` làm bảng tra. Không dùng `get(name, x)` như `MatrixBinary` vì 40 operator unary **không cùng chữ ký**: `ts_mean(x, d)` nhận window, còn `abs(x)` không nhận gì, `kth_element(x, d, k)` nhận hai tham số phụ.

**Why:** Điểm cần giữ cho mọi builder trong nhóm này:

1. **Tên hàm không được trùng builtin.** `def abs(...)` ở cấp module đã shadow builtin `abs`, khiến `abs(left)` trong `main()` gọi nhầm function của tôi → `TypeError: unsupported format string passed to dict.__format__`. Sửa bằng `abs_` (tên platform vẫn là `abs` qua key trong dict). Bài học: traceback chỉ ra dòng lỗi nhưng không chỉ ra nơi gây ra; phải `hasattr(builtins, name)` quét toàn bộ tên module-level mới ra. Ruff **không** cảnh báo loại này.

2. **Chỉ rút tham số có miền giá trị đã được platform document.** `d` (1-252), `k` (1-d), `std` (2-5, khoảng platform khuyến nghị), `driver` (gaussian/cauchy/uniform, nêu tên trong mô tả), `dense` (bool) được rút. `ts_returns` **không** rút `mode`: platform chỉ ship `mode = 1`, mô tả không liệt kê mode khác, và web search không tìm được tài liệu — giữ nguyên `mode = 1` thay vì bịa miền.

3. **Render đúng cú pháp của platform, không đồng nhất giữa các operator.** `quantile` dùng `driver = gaussian` (identifier trần) còn `ts_quantile` dùng `driver="gaussian"` (chuỗi có quotes) — hai operator cùng tên tham số nhưng cú pháp khác nhau, theo đúng definition platform.

4. **`config` chỉ chứa tham số biến theo seed.** Tham số cố định (`hump = 0.01`, `sigma = 1.0`, `constant = 0`, `mode = 1`, `lambda_min/max`, `target_tvr`) không vào `config` — chúng đọc ra từ `expression` là biết.

**Reusable in:** bucket `VECTOR` (7), `GROUP` (9), `GROUPING`, `MATRIX_GENERATED` — cùng nguyên tắc: một `def` mỗi operator, key trong dict tra, tham số rút chỉ khi có miền đã document, render bám definition của từng operator.

**Sentiment:** 7 — reviewer sẽ hỏi "vì sao `mode` không rút mà `std` thì rút?" và "vì sao `quantile` và `ts_quantile` render khác nhau"; hai câu trả lời đều dựa trên definition platform, đáng giữ.

## 2026-10-24T08:52:51Z | code-technique | score: 7

**Where:** `main.py` — 40 builder `MATRIX_UNARY` (đã đổi từ profile sang chuỗi thuần)

**Pattern:** Builder trả về **chuỗi FASTEXPR thuần** (`-> str`) thay vì profile dict. `_unary_profile()` và `UnaryProfile` TypedDict bị xóa hoàn toàn; `main()` in thẳng `builder(x)`.

**Why:** Profile chỉ hữu ích khi cần **replay** — tức là biết tham số nào đã được rút để tái tạo lại lời gọi. Ở tầng hiện tại chưa có bước replay nào, nên profile là dữ liệu dư thừa: chuỗi FASTEXPR đã chứa đủ thông tin để đọc lại tham số bằng `parse`, và thêm `category`/`name`/`config` chỉ là nhân bản thứ đã biết từ tên hàm.

Điểm đáng lưu: đây là **sự phân tách trách nhiệm** đúng — `MATRIX_BINARY` vẫn trả profile (`Functions/operators.py`), vì tầng đó có `MatrixBinary.get(name, x, y)` với chữ ký đồng nhất cho mọi operator nên profile là điều kiện cần để dispatch. Ngược lại 40 operator unary có **chữ ký khác nhau** (`abs(x)` vs `ts_mean(x, d)` vs `kth_element(x, d, k)`), nên chỉ cần một `def` riêng mỗi operator — và chỉ cần trả về thứ duy nhất mà caller dùng.

**Bài học (về refactor bằng script):** lần đầu tôi chuyển đổi 40 chỗ bằng script parse-string. Script **làm hỏng 6 hàm** có f-string chứa quote lồng nhau (`f'kth_element({x}, {d}, {k}, ignore = "NaN")'`, `f'ts_quantile(..., driver = "{driver}")'`, `f"... dense = {'true' if dense else 'false'}"`) — parser string-aware của tôi không phân biệt được quote của f-string với quote của biểu thức, nên 6 hàm bị cắt thành `return` rỗng. Ruff **không bắt** (`return` rỗng là code hợp lệ về cú pháp) và `py_compile` cũng không bắt — chỉ đến khi chạy verify "return type là `str`" mới lộ ra 6/40 hỏng. Bài học: refactor hàng loạt bằng script **phải** có một assert hậu kiểm về *kiểu trả về*, không chỉ lint + compile.

**Reusable in:** mọi builder sinh expression — nếu chưa có bước replay thì trả chuỗi; khi nào thực sự cần replay (log tham số đã rút, regenerate expression từ seed) mới nâng lên profile.

**Sentiment:** 7 — ranh giới "profile chỉ đáng có khi đã có bước replay" là nguyên tắc reviewer sẽ hỏi ("tại sao bạn bỏ thông tin replay?"), và câu trả lời là chưa tới lúc dùng.

## 2026-10-24T15:29:51Z | code-technique | score: 7

**Where:** `Functions/operators.py` — `class FloatSampler` (đặt ngay sau `IntegerSampler`)

**Pattern:** Float sampler **song song cấu trúc** với `IntegerSampler`: cùng `BUCKET_FRACTIONS` / `BUCKET_COUNT` (tái dùng trực tiếp từ `IntegerSampler` qua `BUCKET_FRACTIONS = IntegerSampler.BUCKET_FRACTIONS`, không copy giá trị), cùng cặp `seed` / `stream`, cùng `distribution="uniform" | "balanced"`, cùng `rng = np.random.default_rng([seed, stream])`.

**Khác biệt cần thiết so với `IntegerSampler`:**
- Range là **liên tục** nên `buckets()` dùng **span** (`count = max - min`) thay vì **số phần tử** (`count = max - min + 1`), và cut là `count * fraction` chứ không phải `round(count * fraction)` — số phần tử nguyên cần làm tròn, span thập phân thì không.
- Giá trị trả về được `round(value, 4)` → **4 chữ số sau dấu phẩy**, để FASTEXPR render ổn định giữa các lần chạy.
- `rng.uniform(lo, hi)` thay cho `rng.integers`.

**Về ranh giới bucket:** công thức chặn dưới/nhưng phải dùng `upper_bound = count * (1 - (BUCKET_COUNT - index) / BUCKET_COUNT)` — đây là ranh giới *tương đối* (phần còn lại phân bổ đều cho các bucket sau), khác `IntegerSampler` dùng `count - (BUCKET_COUNT - index)` (ranh giới *tuyệt đối* theo số phần tử). Sai chỗ này thì bucket cuối có thể bị âm.

**Vì sao dùng chung `BUCKET_FRACTIONS` thay vì copy:** copy sẽ tạo **hai nguồn sự thật** — đổi một bên thì bên kia lệch, và phân phối balanced của int và float sẽ không còn cùng hình dạng. Ràng buộc bằng tham chiếu để `IntegerSampler` và `FloatSampler` **luôn** cùng tỉ lệ.

**Reusable in:** mọi sampler thêm sau này (bool sampler, categorical sampler) — lặp lại y hệt khuôn này: `BUCKET_FRACTIONS` tham chiếu chéo, `seed`/`stream` độc lập, `round()` ở cuối để text ổn định.

**Sentiment:** 7 — khác biệt "span vs số phần tử" và "ranh giới tương đối vs tuyệt đối" là hai chỗ dễ sai im lặng; reviewer sẽ hỏi tại sao float không dùng lại logic của int.

## 2026-10-24T15:32:12Z | code-technique | score: 7

**Where:** `main.py` — `hump()` builder (dòng ~49-60), `HUMP_STREAM = 6`

**Pattern:** Gắn `FloatSampler` vào một operator float của catalog. Platform định nghĩa `hump(x, hump = 0.01)` — keyword `hump` là **float**. Builder đổi từ hằng số cứng `0.01` sang rút ngẫu nhiên trong window `[0, 3]`, với `FloatSampler.sample(seed=seed, stream=HUMP_STREAM)`.

**Vì sao tên tham số là `hump_value` chứ không phải `hump`:** `hump` đã là tên của chính operator; tham số cùng tên sẽ che mất ý nghĩa khi đọc `hump(x, hump = {hump})`. Tên `hump_value` phân biệt được *tham số* với *operator*.

**Vì sao cần `HUMP_STREAM = 6` riêng:** `FloatSampler` dùng chung `np.random.default_rng([seed, stream])` với `IntegerSampler`. Nếu để `stream=0` (mặc định) thì `hump` sẽ dùng **chung** sub-stream với các draw khác trên `stream=0` → thêm một draw mới có thể **dịch chuyển giá trị** của các draw cũ. Stream riêng giữ đúng tính chất "thêm draw không làm đổi draw cũ" mà `IntegerSampler` đã cam kết. Đã dùng `stream=6` vì `1..5` đã cấp cho window / kth_element k / winsorize std / driver / dense.

**Về `P(hump < 0.01) = 0.36%`:** đây là hệ quả trực tiếp của việc rút uniform trên `[0, 3]` — giá trị **gần 0** (gần nghĩa "không giới hạn gì") rất hiếm. Với `hump` càng nhỏ thì turnover càng **ít** bị dẹp → alpha gần như không còn tác dụng giảm turnover. Đây là điểm cần reviewer hỏi: **uniform trên [0,3] không phải phân phối tự nhiên của tham số này**, và nếu kết quả phụ thuộc vào `hump` thì nên cân nhắc log-scale hoặc range hẹp hơn quanh 0.01.

**Reusable in:** mọi operator có tham số float trong catalog — `winsorize(std)`, `normalize(limit)`, `quantile(sigma)`, `ts_target_tvr_*(target_tvr, lambda_min, lambda_max)` — cùng khuôn: `FloatSampler.sample(seed=seed, stream=<riêng>)` + tham số tường minh để override.

**Sentiment:** 7 — "stream riêng cho float" và "tên tham số tránh trùng operator" là hai chi tiết dễ bỏ sót; phân phối uniform trên [0,3] cho tham số ngưỡng là một quan sát sẽ bị hỏi khi review.

## 2026-10-24T15:37:48Z | code-technique | score: 7

**Where:** `main.py` — `kth_element()`, hằng số `KTH_ELEMENT_KS` / `KTH_ELEMENT_IGNORE`

**Pattern:** Rút `k` của `kth_element` từ `(1, d)` (rút trong **toàn bộ** cửa sổ) → `(1, 2)` (uniform trên 2 giá trị), và **buộc `ignore` bám theo `k`** qua bảng tra `KTH_ELEMENT_IGNORE = {1: "NaN", 2: "NaN 0"}`.

**Vì sao `ignore` phải là hàm của `k` chứ không phải hằng số:** theo mô tả của platform, `k=1` bỏ qua NaN, còn `k=2` lấy "giá trị khác 0 và khác NaN gần nhất thứ hai" → phải bỏ qua **cả** 0 lẫn NaN. Nếu giữ `ignore = "NaN"` cố định, `k=2` sẽ trả về giá trị 0 — trái với ý nghĩa mà tham số khai báo. Vì vậy `ignore` được **tính từ** `k` sau khi rút, không phải hằng số viết cứng trong f-string.

**Vì sao `(1, 2)` chứ không phải `(1, d)`:** trước đây `k` được rút trong `1..d` với lý do "k chỉ số vào cửa sổ vừa đọc". Nhưng mô tả của platform chỉ định nghĩa **đúng hai** ý nghĩa cho `k` (1 = backfill NaN, 2 = second most recent non-zero non-NaN). Một `k` lớn hơn sẽ chỉ số vào cửa sổ vừa đọc nhưng **không có ý nghĩa đã được tài liệu hoá** → không có "domain đã biết" để lấy mẫu (cùng lập luận đã dùng cho `ts_returns`' `mode`). Rút trên 2 giá trị = uniform, `P(k=1) ≈ P(k=2) ≈ 50%`.

**Hệ quả cần lưu ý (`k > d`):** vì `k` không còn bị ràng buộc bởi `d`, trường hợp `k=2, d=1` là hợp lệ về hình thức nhưng "giá trị khác 0 và khác NaN thứ hai trong 1 ngày" không tồn tại. Đo trên 50k mẫu: **0.246%** rơi vào `k > d`, và **toàn bộ** đều là `d=1 & k=2` (`d==1` chiếm 0.446%). Trước đây (rút trong `1..d`) tỉ lệ này là **0%** — đây là một thay đổi hành vi đã đo được, không phải suy đoán.

**Reusable in:** mọi operator có tham số *phụ thuộc lẫn nhau* — bảng tra là cách rẻ nhất để buộc chúng nhất quán; đặc biệt khi một tham số là **hàm** của tham số kia (`ignore` là hàm của `k`).

**Sentiment:** 7 — "k độc lập với d làm sinh trường hợp k>d ở 0.246%" là thay đổi hành vi đo được mà reviewer sẽ hỏi ("k có luôn ≤ d không?").

## 2026-10-24T15:40:56Z | code-technique | score: 7

**Where:** `main.py` — `normalize()`, hằng số `NORMALIZE_USE_STD_STREAM = 7`, `NORMALIZE_LIMIT_STREAM = 8`

**Pattern:** Operator có **hai tham số khác kiểu** → mỗi tham số một entropy stream riêng. `useStd` là bool nên rút bằng `IntegerSampler.sample((0, 1), ...)` rồi ép `bool(...)` (giống `ts_decay_linear`'s `dense`); `limit` là float nên rút bằng `FloatSampler.sample(seed=..., stream=...)` trên window `[0, 3]`. Platform định nghĩa `normalize(x, useStd = false, limit = 0.0)`.

**Vì sao `limit` phải dùng stream riêng (8) chứ không dùng chung stream 7 với `useStd`:** cả hai đều là draw từ `default_rng([seed, stream])`. Dùng chung stream thì `useStd` sẽ **tiêu tốn entropy** trước `limit`, và giá trị `limit` sẽ phụ thuộc vào giá trị `useStd` — hai tham số **không độc lập**, và thêm/bớt một draw sẽ dịch chuyển draw kia. Tách stream giữ được tính chất "thêm draw không làm đổi draw cũ".

**Về khoảng giá trị của `limit` — điểm khoa học cần chú ý:** `limit` là **bán kính clamp** của kết quả đã chuẩn hoá, nên nó **không cùng đơn vị** giữa hai chế độ:
- `useStd=true` → kết quả tính bằng **sigma**, nên `limit=0.05` là "chỉ giữ 0.05 sigma".
- `useStd=false` → kết quả vẫn tính bằng **đơn vị gốc của x** (chỉ trừ mean), nên `limit=0.05` là "0.05 đơn vị của x".

Hệ quả: **cùng một ngưỡng `limit` có ý nghĩa khác hẳn** giữa hai chế độ, và với field có đơn vị lớn (vd. `compustat_liquidity_metric_two`) thì `limit` uniform trên `[0,3]` gần như **không clamp gì cả** → `useStd=false` + `limit` nhỏ coi như vô nghĩa. Đo trên 100k mẫu: `P(limit < 0.1) = 3.28%`, `P(limit < 0.25) = 8.29%`. Trước đây `limit` **cố định 0.0** (nghĩa là **không clamp**, vì clamp về 0 sẽ xoá hết tín hiệu) → hành vi đã đổi, và theo hướng *bớt* nhất quán với việc chuẩn hoá.

**Reusable in:** `rank(rate=2)`, `scale(scale/longscale/shortscale=1)`, `tail(lower/upper/newval=0)`, `quantile(sigma=1.0)` — cùng khuôn "mỗi tham số float một stream riêng, rút bằng `FloatSampler`".

**Sentiment:** 7 — "cùng `limit` nhưng khác đơn vị giữa `useStd=true/false`" là điểm reviewer sẽ hỏi; và việc `limit` cố định 0.0 thực ra là *tắt* clamp chứ không phải "clamp về 0" — dễ hiểu sai.

## 2026-10-24T19:41:06Z | code-technique | score: 8

**Where:** `Functions/operators.py` — `OperatorProfile`, tất cả builder methods trong `MatrixBinary` và `MatrixUnary`

**Pattern:** Builders return `tuple[str, OperatorProfile]` thay vì chỉ `str`

**Why:** Trước đây builders chỉ return expression string, config parameters (seed/stream/distribution) không được lưu lại → không thể replay hay audit được cách một expression được sinh ra. Giờ `OperatorProfile` chứa 3 keys: `category` (e.g. "MATRIX_BINARY"), `name` (e.g. "ts_corr"), `config` (dict chứa tất cả parameters đã sample: `seed`, `stream`, `d`, `method`, v.v.). Caller unpack `expression, profile = MatrixBinary.get(...)` — expression dùng để submit lên BRAIN API, profile dùng để ghi log/replay/debug. Tách rời expression rendering (ready-to-run FASTEXPR) khỏi metadata (reproducibility audit trail).

**Reusable in:** Tất cả operator categories còn lại (`MATRIX_GENERATED`, `VARIADIC`, `SELECT`, `BOOLEAN`, `VECTOR`, `GROUP`, `GROUPING`) — cùng signature `get(...) -> tuple[str, OperatorProfile]`. Đặc biệt quan trọng cho pipeline tự động sinh alpha: mỗi alpha phải ghi lại toàn bộ config để có thể reproduce kết quả hoặc debug khi performance sụt.

**Sentiment:** 8 — ảnh hưởng kiến trúc cross-cutting, reviewer sẽ hỏi tại sao không nhét `expression` vào trong `profile` (câu trả lời: expression là artifact phái sinh, không phải config; và caller thường chỉ cần expression để submit, không cần profile cho đến lúc cần audit).

## 2026-10-25T03:21:00Z | code-technique | score: 9

**Where:** `Functions/operators.py:695-1335` — tất cả 31 MatrixUnary builders có sampled parameters

**Pattern:** Signature nhận sampled parameters như optional arguments, chỉ sample khi `param is None`

**Why:** Trước đây signature chỉ nhận `x: str` và `distribution`, các parameters như `d`, `k`, `hump`, `std` được sample bên trong function → `config` lưu `{"d": 238}` nhưng không có cách nào gọi lại builder với `d=238` để tái tạo bit-exact expression. Pattern mới:

```python
def last_diff_value(x: str, d: int | None = None, *, distribution="balanced"):
    if d is None:
        d = IntegerSampler.sample(WINDOW_DAYS, None, WINDOW_STREAM, distribution)
    return _profile("last_diff_value", {"d": d}, f"last_diff_value({x}, {d})")
```

Giờ caller có thể:
1. **Random sampling:** `expr, profile = MatrixUnary.last_diff_value("field_a")` → profile chứa `{"d": 238}`
2. **Bit-exact replay:** `expr2, _ = MatrixUnary.last_diff_value("field_a", d=238)` → `expr2 == expr`

Điều này giữ nguyên 100% seed logic (không thay đổi gì về `IntegerSampler.sample` hay stream constants), chỉ thay đổi **interface** để caller có thể bypass sampling và truyền giá trị cụ thể vào.

**Reusable in:** Mọi builder trong `MATRIX_GENERATED`, `VARIADIC`, `SELECT`, `BOOLEAN`, `VECTOR`, `GROUP`, `GROUPING` categories — cùng pattern: parameters đã sample phải xuất hiện trong signature như optional arguments. Đây là foundation cho:
- **Audit trail:** lưu `config` vào database/log, replay bất cứ lúc nào.
- **A/B testing:** so sánh hai alpha chỉ khác một parameter (e.g. `d=21` vs `d=63`).
- **Publication-grade reproducibility:** paper appendix có thể liệt kê exact config của mọi alpha.

**Sentiment:** 9 — quyết định này ảnh hưởng reproducibility của toàn bộ alpha generation pipeline. Không có pattern này thì không thể tái tạo bit-exact expression từ `config`, phá vỡ audit trail requirement của research codebase.

## 2026-10-25T17:31:47Z | code-technique | score: 4

**Where:** `main.py` — `trade_when`

**Pattern:** tham số ngẫu nhiên là `None` mặc định, chỉ rút khi caller không truyền; mỗi draw một stream cố định (1 đến 4).

**Why:** cho phép replay một alpha cụ thể bằng cách truyền lại config, và rút phần còn lại ngẫu nhiên. Stream cố định nên thêm draw mới không làm lệch giá trị của draw cũ.

**Reusable in:** mọi builder có tham số rút ngẫu nhiên (`MatrixBinary.if_else`).

**Sentiment:** 4 — pattern đã có trong codebase.

## 2026-10-25T17:36:11Z | code-technique | score: 4

**Where:** `main.py` — `trade_when`

**Pattern:** một tham số `distribution` keyword-only điều khiển toàn bộ draw của builder, truyền xuống từng `FloatSampler.sample` / `IntegerSampler.sample`.

**Why:** caller chọn uniform hoặc balanced một lần cho cả template, thay vì mỗi draw hardcode riêng.

**Reusable in:** mọi builder mới có tham số rút ngẫu nhiên.

**Sentiment:** 4 — giống `if_else`.

## 2026-10-25T17:39:06Z | code-technique | score: 3

**Where:** `Functions/operators.py` — `MatrixUnary.trade_when`

**Pattern:** builder chuyển từ `main.py` sang class operator; stream 1 đến 4 của `trade_when` trùng số với `WINDOW_STREAM=1`... nhưng không xung đột vì mỗi lần gọi dùng `seed=None` (entropy mới).

**Why:** nếu sau này truyền seed cố định vào `trade_when`, các stream 1 đến 4 nên chuyển thành hằng số `*_STREAM` riêng như các builder còn lại.

**Reusable in:** các builder khác của `MatrixUnary`.

**Sentiment:** 3 — ghi chú nhỏ.

## 2026-10-25T17:41:43Z | code-technique | score: 4

**Where:** `Functions/operators.py` — `MatrixUnary.get`, `MatrixUnary.trade_when`

**Pattern:** thêm builder mới vào `MatrixUnary` cần 3 chỗ: dict `builders`, tuple tên nhận `distribution` trong `get`, và trả `_profile(...)` để config replay được.

**Why:** thiếu chỗ nào là `get` lỗi `KeyError` hoặc `TypeError` (builder bị gọi với/không có `distribution`).

**Reusable in:** mọi builder mới của `MatrixUnary`.

**Sentiment:** 4 — checklist nhỏ.

## 2026-10-25T18:15:27Z | code-technique | score: 6

**Where:** `Functions/data.py` — `CatalogBuilder.sample_field_ids`

**Pattern:** lọc vị trí trước (`np.isin` trên cột), rồi `positions[rng.choice(positions.size, ...)]`; theme rỗng thì `positions = np.arange(n_rows)`.

**Why:** Với theme rỗng `positions[idx] == idx` và `choice(n_rows)` cùng seed ra cùng chỉ số, nên giữ bit-exact với bản trước khi có theme (đã kiểm seed 42). `ScopeCache.column` chỉ giải nén cột `categoryid`.

**Reusable in:** mọi bộ lọc theo cột khác (datasetid, subcategoryid) trước khi rút mẫu.

**Sentiment:** 6 — không phá tái lập khi thêm bộ lọc.

## 2026-10-26T15:50:38Z | code-technique | score: 6

**Where:** `main.py` — block "Pool in {scope} (theme=...)"

**Pattern:** đo pool size trước khi random bằng `np.isin(snapshot.column("categoryid"), THEME).sum()`, mở/đóng `ScopeCache` theo từng type.

**Why:** `sample_field_ids` trả về list rỗng khi pool của type đó không có field nào khớp theme → `[0]` ném `IndexError` ở chỗ không liên quan. Đếm pool trước biết ngay type nào không dùng được, và in ra pool size để đánh giá tính đại diện của draw.

**Reusable in:** mọi lần bổ sung bộ lọc trước khi rút mẫu (datasetid, subcategoryid) — cùng cách đếm trên cột rồi mới draw.

**Sentiment:** 6 — chặn lỗi im lặng, pattern tái dùng được.

## 2026-10-26T15:53:29Z | code-technique | score: 6

**Where:** `main.py` — vòng for bốc N field type

**Pattern:** dùng bảng `pools` đo trước số field theo type để làm guard cho mọi lần pick: type rỗng thì fallback sang type còn lại, cả hai rỗng thì print + break.

**Why:** `sample_field_ids` trả về list rỗng khi pool rỗng → `[0]` ném IndexError ở ngữ cảnh không liên quan (không biết vì sao field không tồn tại). Guard bằng pool size biến lỗi thành thông báo có kiến thức.

**Reusable in:** mọi bước rút mẫu từ pool hữu hạn (field, operator, dataset) — đo pool trước, pick sau.

**Sentiment:** 6 — chặn IndexError im lặng, tái dùng được.

## 2026-10-26T17:39:16Z | code-technique | score: 8

**Where:** `/tmp/proto/test_builder.py` — probe `get()` vs builder trực tiếp của cả 4 class trong `Functions/operators.py`.

**Pattern:** để replay được `profile["config"]`, phải gọi **builder trực tiếp** (`MatrixUnary.ts_mean(x, d=...)`), không phải `get()`. `get()` có signature cứng `(name, x, y, *, distribution)` nên không forward `**kwargs` ⇒ `get(name, *args, **config)` raise TypeError. Ngược lại builder trực tiếp vẫn hỏng ở 5 chỗ vì tên key trong `config` không khớp tên tham số: `kth_element` (`ignore` không có tham số), `normalize` (`useStd` vs `use_std`), `scale` (`scale` vs `book_size`), `ts_backfill` (`lookback` vs `d`), `group_backfill` (`std` bị format thành string `"{std:.2f}"` nên replay crash với `ValueError: Unknown format code 'f'`). Ngoài ra 5 operator `group_*` có **MISMATCH** (không raise, nhưng ra expression khác): `config` không lưu 3 tham số `bucket_range` nên `min`/`max`/`step` của `bucket` được bốc lại.

**Why:** `Docs/platform/catalog/all-operators.md` §8.2 nói "bit-exact replay từ config (recommended)" — đo thực tế thì đường đó hỏng cho 41/68 builder. Đây là loại bug im lặng: expression vẫn chạy, chỉ hỏng lúc cần tái tạo.

**Reusable in:** bất kỳ chỗ nào `config` được dùng làm "replay key" — phải kiểm tra `inspect.signature(builder)` khớp key của `config` trước, hoặc lưu `config` theo đúng tên tham số của builder.

**Sentiment:** 8 — tài liệu hứa một khả năng mà code không có; reviewer sẽ yêu cầu chứng minh reproducibility.

## 2026-10-26T17:50:41Z | code-technique | score: 8

**Where:** `main.py` — `build_expression()` và các pool `BINARY_POOL` / `UNARY_POOL` / `VECTOR_POOL` / `GROUP_POOL`.

**Pattern:** đếm lời gọi builder để kiểm tra cấu trúc cây, thay vì đếm bằng regex trên chuỗi expression. Regex không phân biệt được "node của cây" với "operator mà operator tự nhúng" (`MatrixUnary.sqrt` render ra `if_else`, `Group` mode 3–5 render ra `bucket(rank(x))`), nên đếm sai tới 25/480 cây. Monkey-patch `MatrixBinary.get` / `MatrixUnary.get` / `Group.get` / `Vector.get` bằng hàm đếm, rồi assert count ⇒ kết quả 0 vi phạm trên 480 cây.

**Why:** Cấu trúc cây là thứ quyết định "layer" mà user hỏi, và nó phải đúng thì mọi đo đạc phía sau mới có nghĩa. Đếm bằng chuỗi là loại kiểmm tra cho kết quả sai.

**Reusable in:** bất kỳ cây biểu thức nào dựng bằng cách ghép chuỗi — kiểm tra số node bằng cách đếm lời gọi hàm dựng, không bằng cách đếm ký tự.

**Sentiment:** 8 — phát hiện ra lỗi trong chính cách kiểmm tra; reviewer sẽ hỏi "làm sao biết cây đúng?".

## 2026-10-26T18:05:00Z | code-technique | score: 8

**Where:** `main.py` — `draw_fields()`.

**Pattern:** khi một pool rỗng và phải fallback sang pool khác, **phải ghi lại type theo nguồn id thực sự**, không phải theo type đã định bốc. Ở đây type quyết định lá có cần bọc `vec_*` hay không; ghi sai type ⇒ `vec_*` bọc một matrix field ⇒ expression sai chỉ lộ ra lúc simulate.

**Why:** Bản đầu đổi `drawn_ids["VECTOR"] = drawn_ids["MATRIX"]` mà vẫn ghi `field_types.append("VECTOR")` ⇒ một field matrix bị bọc `vec_avg(...)`, tức là toán học sai (vec trên field scalar) chứ không chỉ là lỗi cú pháp.

**Reusable in:** mọi fallback pool-đến-pool: gắn nhãn theo nguồn, không theo ý định.

**Sentiment:** 8 — loại bug âm thầm chỉ lộ ra ở bước simulate, tốn slot; reviewer sẽ hỏi về type correctness.

## 2026-10-26T18:18:52Z | code-technique | score: 7

**Where:** `main.py` — `draw_fields()`, phân bổ field giữa MATRIX và VECTOR.

**Pattern:** khi hai pool field phải cùng thoả một yêu cầu số lượng, **coi chúng là một pool duy nhất**, không phải hai lần `min(n, pool)` độc lập. Cấp phần theo draw trước, chặn bởi kích thước pool, rồi chuyển phần thiếu sang pool còn dư.

**Why:** `min(n, M) + min(n, V)` nhỏ hơn `n` khi cả hai pool cùng nhỏ hơn n. Ở `DEU_0_TOP500` (M=10, V=10) với n=24 chỉ ra 20 field ⇒ expression có 20 lá thay vì 24 ⇒ số binary op là 19 thay vì 23 ⇒ cây lệch khỏi thiết kế.

**Reusable in:** mọi bài toán chia ngân sách lấy mẫu từ nhiều pool với tổng cố định.

**Sentiment:** 7 — lỗi im lặng, chỉ lộ ra khi sweep nhiều scope với theme hẹp.

## 2026-10-26T18:33:18Z | code-technique | score: 7

**Where:** `main.py` — `build_expression()` và `draw_fields()`.

**Pattern:** dùng `IntegerSampler.sample(value_range)` (seed mặc định `None`) cho **mọi** quyết định ngẫu nhiên: chọn operator, chọn số wrapper, coin-flip group/unary, thứ tự ghép cặp, loại field. Không giữ `np.random.Generator` song song.

**Why:** dự án đã có sẵn `Functions/random.py` với `IntegerSampler` / `FloatSampler`; giữ `np.random` ở `main.py` tạo ra hai hệ thống entropy cùng tồn tại, khó kiểm soát khi tái lập. Với `seed=None` mỗi draw lấy fresh entropy từ OS CSPRNG ⇒ mỗi alpha độc lập, không cần stream/scheme nào.

**Reusable in:** mọi entry point sinh alpha. Lưu ý: `FloatSampler.sample` mặc định `distribution="balanced"` (chia 5 bucket) nên **không** dùng nó cho coin-flip 50/50 — dùng `IntegerSampler.sample((0, 1))`.

**Bẫy khi verify:** không thể đếm cây bằng substring trên text FASTEXPR — `if_else` render thêm `multiply`/`ts_rank` bên trong, `tail` lặp lại field id. Phải instrument ở mức lời gọi builder (`MatrixBinary.get` v.v.) thì mới đếm đúng n-1 binary op và n field id lá.

**Sentiment:** 7 — reviewer sẽ hỏi vì sao có hai hệ thống random trong cùng một dự án.

## 2026-10-26T19:21:07Z | code-technique | score: 8

**Where:** `main.py` — `operator_count()`, `PLATFORM_OPERATOR_LIMIT`, `build_expression()`.

**Pattern:** đếm operator của một FASTEXPR bằng **regex trên text đã render** (`\b([A-Za-z_][A-Za-z0-9_]*)\s*\(`), không phải bằng cách đếm lời gọi builder.

**Why:** một số operator **render argument nhiều lần** — `sqrt` 4 lần, `trade_when` 3 lần, `if_else` 2 lần (mỗi argument), group 2 lần (qua `bucket(rank(x))`). Nên cost của subtree bị toán tử cha **nhân**, không cộng: `sqrt^3(f)` = 5 + 4·25 = 105, đúng bằng con số platform báo lỗi. Đếm bằng lời gọi builder sẽ **undercount** và bỏ sót lỗi.

**Reusable in:** mọi bước validate expression trước khi gửi platform. Cùng bài học: khi một builder sinh template có lặp, phải kiểm budget trên **text render**, không trên số lời gọi.

**Bẫy khi verify:** substring count trên text FASTEXPR không đáng tin cho *cấu trúc* (`if_else` render thêm `multiply`/`ts_rank` bên trong, `tail` lặp lại field id) — nhưng nó **đúng** cho *số operator*, vì mỗi operator đều là một lời gọi có ngoặc mở.

## 2026-10-27T15:23:08Z | code-technique | score: 4

**Where:** main.py ExpressionBuilder (draw_fields, build, _tree, _leaf, _join_round)

**Pattern:** Class holds scope-derived state (pools, group_id, fallback levels) once; per-N methods stay stateless.

**Why:** The old code recomputed pool sizes in main() and passed group_id and 6 pool arguments through build_expression/_build_tree. Verified with 30 draws x 6 scopes x N in (1,2,3,6,12,24): operator count never exceeds 64.

**Reusable in:** any later stage that needs the same scope/theme pools.

**Sentiment:** 4 — obvious in hindsight.

## 2026-10-27T16:59:10Z | code-technique | score: 6 | tag: scale-fix

**Tags:** scale-fix

**Where:** main.py ExpressionBuilder._join_round, SCALE_SENSITIVE, JOIN_COST

**Pattern:** rank-wrap operands at join time, charge the wrapper cost to the operator budget

**Why:** The operator budget (64) is checked on rendered text, so extra rank() calls must be counted up front (JOIN_COST=3 per join: 1 binary + 2 rank) or build() would only discover overflow after rendering.

**Reusable in:** any builder step that inserts fixed operators around operands.

**Sentiment:** 6 — small, but the budget accounting is easy to forget.

## 2026-10-27T18:53:25Z | code-technique | score: 7 | tag: composition-layer

**Tags:** composition-layer

**Where:** `main.py` `ExpressionBuilder._post_wrap`, `_variadic_join`, `_join_round`

**Pattern:** hai lever composition-layer nằm ngoài tầng lá — wrapper phủ lên cây đã join, và join nhiều operand trong một lệnh gọi

**Why:** tầng lá chỉ bọc từng field riêng lẻ, nên giá trị đã kết hợp của hai field trở lên không bao giờ tới được một phép biến đổi. Đo trên 4000 mẫu N=3: 21/50 operator unary+group không bao giờ xuất hiện ở vị trí trên join; `rank` chiếm 1370 lần vì scale-fix bọc rank mọi operand của join. Lever `_post_wrap` nâng tỉ lệ expression có transform-above-join từ 56.3% lên 85.7%.

**Reusable in:** bất kỳ builder nào ghép cây từ nhiều field — ngân sách operator tính trên text render, nên phải charge wrapper sau khi biết cây còn dư bao nhiêu chỗ.

**Sentiment:** 7 — reviewer sẽ hỏi vì sao `ts_zscore(add(a, b))` không bao giờ xuất hiện; câu trả lời nằm trong kiến trúc tầng.

## 2026-10-28T16:12:17Z | code-technique | score: 7 | tag: field-metadata

**Tags:** field-metadata

**Where:** `Functions/data.py` `CatalogBuilder.sample_field_ids`, `main.py` `ExpressionBuilder.draw_fields` / `_sample` / `__init__`

**Pattern:** trả DataFrame đầy đủ cột thay vì list id, và giữ frame theo đúng thứ tự draw

**Why:** archive đã lưu 19 cột metadata nhưng `take(picked, columns=["fieldid"])` chỉ lấy 1 cột rồi `.tolist()` — phần metadata bị bỏ dù đã nằm trên đĩa. `draw_fields` phải pop từ `queues[source]` theo thứ tự draw, nên frame phải được slice theo vị trí (`iloc[0]`, `iloc[1:]`), không phải `pd.concat` (concat gom theo type, sai thứ tự). Với DataFrame, `self._sample("GROUP", 1)[0]` không còn là id mà là Series theo cột → phải đổi thành `["fieldid"].iloc[0]`.

**Reusable in:** bất kỳ hàm nào sample từ cache theo vị trí rồi trả về cho call site — giữ quan hệ thứ tự giữa giá trị và metadata là điều kiện tiên quyết.

**Sentiment:** 7 — ba chỗ `[0]` trở thành Series/Series-of-Series là bug im lặng, reviewer sẽ hỏi tại sao đổi kiểu trả về mà không sửa hết call site.

## 2026-10-28T17:05:57Z | code-technique | score: 8 | tag: expression-profile

**Tags:** expression-profile

**Where:** `main.py` `ExpressionBuilder.build` / `_profile` / `_walk` / `_rank_wrap`, `Functions/operators.py` `OperatorProfile` + `implicit_profile`

**Pattern:** profile ba tầng — `data` (field + metadata), `levels` (operator name → list of calls), `counts` — dựng bằng cách đi trên cây đã build, không parse text render

**Why:** profile phải mô tả đúng cái đã dựng thì mới phân tích được. Ba điểm dễ sai: (1) operator nội bộ — `group_*` mode 3/4/5 kéo theo `densify`/`bucket`/`group_cartesian_product`, `sqrt` kéo theo `if_else`/`sign`/`abs`, `trade_when` kéo theo `ts_rank`/`ts_zscore`/`abs`, `if_else` kéo theo `ts_rank` — không có trong `get()` nên phải khai báo tường minh qua `implicit`; (2) operator **lặp argument** (`group_*` mode 3+ nhúng lại `x` vào `bucket(rank(x))`, `trade_when` 3x) nên đếm *rendered occurrence* trong text ≠ đếm *logical call* trong profile — invariant đúng là coverage hai chiều theo **tên operator**, không phải theo số lần; (3) `rank` của scale-fix là scaffolding bắt buộc để join, không phải lựa chọn của generator ⇒ loại khỏi profile, nếu không nó chiếm ~40% số lượt operator và drown phần còn lại.

**Reusable in:** bất kỳ hệ thống nào sinh rồi giải thích một biểu thức — nguyên tắc "profile đếm cái đã dựng, text đếm cái đã render, hai thứ khác nhau ở operator lặp argument" áp dụng cho mọi IR/query planner.

**Sentiment:** 8 — invariant phải chọn đúng mới verify được; đếm số lần sẽ báo động giả âm và che mất lỗi thật.

## 2026-10-28T17:47:35Z | code-technique | score: 8

**Where:** Functions/operators.py (`*.replicate`, `MatrixUnary.CONFIG_PARAMETER`, `Group.replicate`); main.py `ExpressionBuilder.replicate/_replay/_apply/_tree_profile`

**Pattern:** replay từ cây profile, không từ `levels`

**Why:** `levels` gom operator theo tên nên mất thông tin "ai bọc ai" và thứ tự toán hạng; replay cần cây. Probe 21000 lời gọi cho thấy 3 chỗ config không replay được: (1) `config` ghi tên platform (`useStd`, `lookback`, `scale`, `longscale`, `shortscale`) khác tên tham số builder; (2) `kth_element` ghi `ignore` là hàm của `k`, không phải tham số; (3) Group mode 3-5 vẽ `bucket_range` ngẫu nhiên nhưng không ghi vào config, nên text khác sau replay. Ngoài ra flags Group lưu dạng "True"/"False" và `std` dạng chuỗi 2 chữ số, replicate phải đổi ngược. Nhánh fallback của `build` trước đây truyền tree=None nên profile rỗng; nay giữ tree nhỏ nhất. Node `rank` scaffolding có level riêng "rank" (không operator) để replay đặt lại đúng.

**Reusable in:** mọi nơi cần serialize rồi dựng lại một biểu thức sinh ngẫu nhiên.

**Sentiment:** 8 — non-obvious, ngăn một lỗi im lặng (replay ra expression khác mà không báo).

## 2026-10-28T18:05:01Z | code-technique | score: 5 | tag: docs-expression-builder

**Tags:** docs-expression-builder

**Where:** Docs/research/methodology/expression-builder.md §4.1, §5.1

**Pattern:** đo lại một kết quả bất thường trước khi ghi nguyên nhân vào tài liệu

**Why:** lần đo đầu cho n=22 vượt 64 operator ở 2/60 mẫu, tôi đã viết một lời giải thích. Đo lại 150 mẫu cho 0 vượt, nên lời giải thích đó không còn đứng được như một kết luận. Tài liệu giờ ghi cả hai số đo và đánh dấu nguyên nhân là giả thuyết chưa kiểm. Tương tự, đọc code thay vì tin docstring cho thấy `_field_metadata` không giữ `fieldid` khi thiếu metadata.

**Reusable in:** mọi phần Docs có con số đo; kèm cỡ mẫu và đánh dấu giả thuyết chưa kiểm.

**Sentiment:** 5 — kỷ luật ghi chép, không phải kỹ thuật mới.

## 2026-10-29T15:32:31Z | code-technique | score: 7 | tag: ace-lib-docs

**Tags:** ace-lib-docs

**Where:** Docs/ACE_API__Gold_/ace_lib.py (toàn bộ), Docs/platform/api/Brain-Instruction-Code.md

**Pattern:** các quy ước API quan sát được từ reference code, gom thành một bảng

**Why:** hợp đồng với platform không nằm ở tài liệu chính thức nào trong repo, mà nằm rải trong code: hết hạn token là `json["token"]["expiry"]`; một simulation "xong" khi header `Retry-After` **bằng 0** chứ không phải khi status code thành công; rate limit nằm ở header `x-ratelimit-remaining-second`/`-minute`; tên cột của mọi response tabular nằm ở `schema.properties[].name`. Ba quy ước đầu là những thứ dễ làm sai nhất nếu chỉ đoán từ HTTP thông thường.

**Reusable in:** mọi code mới gọi BRAIN API của dự án.

**Sentiment:** 7 — điều kiện tiên quyết để kết nối platform đúng, reviewer sẽ hỏi vì sao biết.

## 2026-10-29T15:47:40Z | code-technique | score: 6

**Where:** Functions/operators.py, `MatrixBinary.if_else`; `IMPLICIT_CATEGORY`

**Pattern:** tham số chỉ tồn tại ở một nhánh (`dz` chỉ khi `mode=1`) được ghi vào `config` đúng nhánh đó, kèm stream riêng (5 cho `mode`, 6 cho `dz`).

**Why:** `replicate` gọi lại builder bằng `**config`, nên mọi giá trị đã rút phải nằm trong `config`, và giá trị không dùng thì không được nằm trong đó. Stream mới không dịch giá trị của các stream cũ (1 đến 4).

**Reusable in:** mọi operator có nhánh render khác nhau.

**Sentiment:** 6 — giữ replay đúng, nhưng là mẫu có sẵn trong file.

## 2026-10-29T15:56:38Z | code-technique | score: 6

**Where:** Functions/data.py `CatalogBuilder.drawable_positions`; main.py `ExpressionBuilder._pool_size`

**Pattern:** một hàm duy nhất quyết định "hàng nào được phép bốc" (theme AND value-score), cả bốc lẫn đếm pool cùng gọi.

**Why:** trước đây `_pool_size` và `sample_field_ids` mỗi nơi tự viết lọc theme; thêm điều kiện thứ hai ở hai nơi dễ làm pool báo to hơn số bốc được, và `draw_fields` sẽ xin quá số có.

**Reusable in:** mọi bộ lọc thêm vào sau trên cột đã lưu.

**Sentiment:** 6 — ngăn lệch pool và draw, nhưng là refactor nhỏ.

## 2026-10-29T16:01:03Z | code-technique | score: 6

**Where:** main.py `ExpressionBuilder.build`

**Pattern:** vòng ngoài giảm n đến khi vừa ngân sách, thay cho "giữ cây nhỏ nhất làm fallback".

**Why:** fallback cũ có thể trả cây vượt 64 operator; platform từ chối và slot simulation bị mất. Một lá luôn vừa, nên vòng lặp luôn dừng.

**Reusable in:** mọi bộ build có ngân sách cứng.

**Sentiment:** 6 — bỏ biến `smallest`, đơn giản hơn và đúng hơn.

## 2026-10-29T17:34:13Z | code-technique | score: 5

**Where:** Functions/operators.py `MatrixBinary.divide`; main.py `REPEATING`, `OPERATOR_CALL`

**Pattern:** viết epsilon guard bằng toán tử infix (`y + x + 0.0001`) thay vì gọi `add(...)`, để regex đếm operator (chỉ đếm `name(`) không thấy thêm call.

**Why:** tránh tốn 1 operator trong ngân sách 64. Đổi lại `x` xuất hiện hai lần trong text, nên toán tử phải vào REPEATING để chi phí cây con được nhân đúng.

**Reusable in:** mọi guard hoặc phép cộng hằng số muốn tránh một call. Rủi ro: nếu platform tính `+` là operator thì ngưỡng 64 bị vượt mà main.py không biết; chưa xác nhận.

**Sentiment:** 5 — thủ thuật nhỏ, nhưng phụ thuộc cách platform đếm operator.

## 2026-10-30T15:26:02Z | code-technique | score: 5

**Where:** Functions/cache.py:244 ScopeCache.take, gọi từ ExpressionBuilder._sample / draw_fields

**Pattern:** đo trước khi tối ưu; điểm nóng của một lần draw+build là giải nén block npz, không phải logic sinh expression.

**Why:** tránh viết lại _tree, _join_round, _leaf mà không được gì (dưới 8% thời gian). Mỗi draw_fields giải nén mọi cột (kể cả cột metadata) của các block chứa hàng được chọn, 2 lần take mỗi lần gọi.

**Reusable in:** bất kỳ vòng lặp sinh hàng loạt alpha; nếu cần tăng tốc, nên cache block đã giải nén trong ScopeCache hoặc dùng lại draw giữa các n, và đo lại.

**Sentiment:** 5 — hữu ích cho quyết định, nhưng không đổi code.

## 2026-10-30T15:32:55Z | code-technique | score: 7

**Where:** main.py ExpressionBuilder._wrap, gọi từ _leaf và _post_wrap

**Pattern:** kiểm tương đương refactor bằng thay nguồn ngẫu nhiên: ghi đè IntegerSampler.sample, FloatSampler.sample và os.urandom bằng một random.Random cùng seed, rồi chạy bản cũ và bản mới và so chuỗi expression, profile JSON, replicate.

**Why:** mọi draw lấy entropy OS nên không thể so từng bit; cố định dòng ngẫu nhiên thì thứ tự và số lần gọi sampler phải y hệt, nên phép so bắt được cả việc đổi thứ tự draw (ví dụ gọi _pick trước hay sau IntegerSampler.sample((0, 1))). Có kiểm phản chứng: 25 seed ra 25 expression khác nhau.

**Reusable in:** mọi refactor của builder, _join_round, draw_fields.

**Sentiment:** 7 — cách kiểm không tầm thường, reviewer sẽ hỏi làm sao biết refactor không đổi phân phối.

## 2026-10-30T15:52:45Z | code-technique | score: 7

**Where:** (đề xuất, chưa code) vòng sinh alpha trong main()

**Pattern:** sinh song song bằng process, mỗi worker dựng ExpressionBuilder một lần trong initializer, kết quả lấy theo thứ tự hoàn thành (as_completed, hoặc joblib.Parallel(return_as="generator_unordered") từ joblib 1.3).

**Why:** thread chậm hơn tuần tự (3.7/s với 8 thread so với 12.8/s với 1) còn process tăng từ 13.1 lên 86.8 alpha/s với 8 process; mỗi worker mở snapshot một lần thay vì mỗi tác vụ.

**Reusable in:** bất kỳ bước sinh hàng loạt; điều kiện là tác vụ không giữ trạng thái chung và kết quả nhỏ (chuỗi expression và profile).

**Sentiment:** 7 — số đo, không phải phỏng đoán, và đổi quyết định thiết kế.

## 2026-10-30T16:21:06Z | code-technique | score: 7 | tag: Expression-builder accelerate

**Tags:** Expression-builder accelerate

**Where:** main.py _init_worker, _generate, và vòng ProcessPoolExecutor trong main()

**Pattern:** process pool với initializer: mỗi worker nhận ExpressionBuilder qua initargs một lần, tác vụ chỉ mang N; kết quả lấy theo as_completed để xong cái nào in cái đó.

**Why:** thread chậm hơn tuần tự vì bước sinh là CPU-bound và chi phí nằm ở giải nén zlib; process tránh tranh chấp đó. initializer tránh dựng lại builder cho từng alpha. Số worker nên nhỏ hơn số CPU (16 trên 20 CPU nhanh hơn 20 khoảng 3 đến 6%).

**Reusable in:** bất kỳ bước sinh hàng loạt khác; hàm giao cho pool phải ở cấp module.

**Sentiment:** 7 — mẫu tái dùng, kèm số đo chọn số worker.

## 2026-10-30T17:03:57Z | code-technique | score: 6 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Where:** main.py explain_expression, EXPLAIN_PROMPT

**Pattern:** LLM chỉ sinh comment, expression được ghép lại từ biến gốc (f"/*\n{text}\n*/\n{expression}"); "*/" trong văn bản LLM được thay bằng "* /" để không đóng comment sớm.

**Why:** LLM không có đường nào sửa được chuỗi nộp; hàm trả về expression đúng từng ký tự theo cấu trúc, không cần kiểm so sánh. Prompt dùng tree thay vì chuỗi render, và chỉ gửi định nghĩa của operator có trong chuỗi (lọc bằng OPERATOR_CALL) để prompt ngắn.

**Reusable in:** bước render dạng đọc được có biến (cùng tag), cache theo hash profile.

**Sentiment:** 6 — ranh giới an toàn giữa LLM và chuỗi nộp.

## 2026-10-30T17:13:19Z | code-technique | score: 8 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Where:** main.py ReadableAlpha, explain_expression, _outside_quotes

**Pattern:** ép đầu ra LLM bằng schema pydantic rồi không tin nó: expand ngược các phép gán, so với chuỗi gốc sau khi bỏ khoảng trắng nằm ngoài '...'; sai thì raise.

**Why:** schema chỉ đảm bảo hình dạng, không đảm bảo nội dung. Kiểm bằng so sánh chuỗi bắt được các lỗi đã quan sát: mất dấu ngoặc, đổi tên operator. Khoảng trắng bên trong chuỗi trong dấu nháy được giữ vì đó là dữ liệu của tham số, không phải định dạng. Tên gán trùng với identifier có sẵn trong expression bị từ chối để regex thay thế theo \b không đụng nhầm field.

**Reusable in:** mọi bước cho LLM sửa code phải đúng ngữ nghĩa.

**Sentiment:** 8 — kiểm xác định đã bắt được 2/2 lỗi thật của model.

## 2026-10-30T18:45:13Z | code-technique | score: 9 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Where:** main.py _calls, _verify_aliases, explain_expression

**Pattern:** LLM chọn id của node, chương trình dựng code. Lexer một regex (chuỗi nháy, số, identifier, ký tự đơn), tìm lời gọi hàm bằng ngăn xếp ngoặc, dựng alias bằng cắt khoảng từ chuỗi gốc, rồi kiểm lại bằng cách mở rộng alias và so danh sách lexeme với chuỗi gốc.

**Why:** đầu ra LLM không chứa code nên không thể làm hỏng code; lexeme so sánh bắt đổi số, đối số, ngoặc; khoảng trắng trong chuỗi nháy giữ nguyên vì là dữ liệu. Chỉ cho đặt tên lời gọi hàm (tự đóng ngoặc) nên không phụ thuộc thứ tự ưu tiên toán tử của platform, vốn chưa kiểm. Danh sách tên cấm gửi kèm payload (toàn bộ tên operator, field, từ khóa) vì chạy thật thấy LLM đặt tên alias trùng tên operator của chính nó (ts_sum, ts_regression, group_rank).

**Reusable in:** mọi bước cần LLM biến đổi code mà không được đổi ngữ nghĩa.

**Sentiment:** 9 — chuyển từ "kiểm rồi từ chối" sang "không cho LLM chạm vào code", từ 1/3 lên 8/8 trên LLM thật.

## 2026-10-30T19:20:42Z | code-technique | score: 8 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Where:** main.py _repair_aliases

**Pattern:** sửa đầu ra LLM ở mức nhãn thay vì loại bỏ cả kết quả: tên trùng được đổi thành tên dẫn xuất có hậu tố, alias thừa bị cắt, và mọi thay đổi được log ra stderr.

**Why:** tên alias chỉ là nhãn cho sub-expression; tên nó không đổi ngữ nghĩa alpha, nên hỏng tên không phải lý do để bỏ cả alpha. LLM nhỏ hay đặt tên trùng operator (log, rank, group_rank), nên trước đây 1/30 alpha mất chú thích. Sau khi sửa 40/40 qua, và tỷ lệ có alias tăng từ 4/28 lên 36/40 vì không còn bị loại.

**Reusable in:** mọi bước LLM sinh nhãn (tên biến, tên hàm, slug) cho dữ liệu đã sinh bởi chương trình.

**Sentiment:** 8 — phân biệt lỗi nhãn với lỗi nội dung, áp dụng rộng.

## 2026-10-30T19:42:46Z | code-technique | score: 8 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Where:** main.py _split_arguments, _resolve_arguments, comment()

**Pattern:** resolve đối số cho từng lời gọi hàm: tách đối số ở độ sâu 0, phân loại field/call/literal, gắn metadata của field và mô tả operator, rồi lồng đệ quy. Lọc markdown ở lớp comment (bỏ fence, heading, **, `, giữ nội dung bên trong fence).

**Why:** payload cũ chỉ có danh sách field và chuỗi thô, nên model phải tự đoán field nào nằm ở đâu; với group_mean, group_*, ts_* đối số lồng nhau thì đoán sai ngay. Sau khi resolve, model mô tả đúng field nào đóng góp vào phép tính nào. Lọc markdown vì model trả code fence vào comment, và parser comment của platform chưa được kiểm.

**Reusable in:** mọi bước đưa code cho LLM đọc; mọi bước đưa văn bản LLM vào nơi cú pháp đặc biệt.

**Sentiment:** 8 — mẫu resolve đối số tái dùng được cho bất kỳ ngôn ngữ nào có cấu trúc lồng.

## 2026-10-30T19:52:15Z | code-technique | score: 7 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Where:** main.py, khối LLM (explain_expression và các hàm trợ giúp)

**Pattern:** snapshot-diff bằng fake LLM đối kháng. Một LLM giả, xác định theo hash của prompt, trả alias trùng tên operator/field/từ khoá, node không tồn tại, node lặp, status "supported", và text có markdown, `*/`, `/*`, unicode, rỗng, None. Chạy trên 600 alpha cố định, ghi cả messages gửi cho LLM, kết quả, và stderr; so file JSON bằng cmp trước và sau refactor.

**Why:** LLM thật không xác định nên không so được. Fake LLM ép đi qua mọi nhánh sửa lỗi (đổi tên alias, bỏ node lạ, lọc comment) mà LLM thật hiếm khi chạm. Kiểm độ nhạy bằng 4 mutation: cả 4 đều bị phát hiện.

**Reusable in:** mọi refactor của code bọc quanh LLM hoặc nguồn ngẫu nhiên.

**Sentiment:** 7 — kiểm chứng được hành vi không đổi dù thành phần chính là LLM.

## 2026-10-31T02:14:42Z | code-technique | score: 7 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Where:** main.py _trim, _is_instruction, _fallback_description

**Pattern:** cắt văn bản LLM theo ranh giới câu thay vì theo ký tự, kèm một bộ tiền tố để phát hiện văn bản viết sai thể loại và thay bằng mô tả dự phòng dựng từ profile.

**Why:** model 0.8b hay viết dài kèm ví dụ Python và khung "The user wants to create...". Cắt theo ký tự hay cắt giữa câu; cắt theo ranh giới câu giữ được mạch văn. Nhận diện thể loại sai rồi thay bằng nguồn tin cậy (profile) tốt hơn là cắt.

**Reusable in:** mọi nơi đưa văn bản do LLM sinh ra vào chỗ có dung lượng hạn chế.

**Sentiment:** 7 — mẫu nhỏ nhưng tái dùng được.

## 2026-10-31T16:15:26Z | code-technique | score: 9 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Where:** Functions/readable.py, main.py explain_expression

**Pattern:** payload gửi cho model LLM phải là văn bản thuần, không phải JSON lồng nhau. Chi tiết node và đối số được dựng thành text nhiều dòng (describe_arguments) thay vì dict lồng.

**Why:** Model 0.8b đọc candidate_AST_nodes dạng JSON rồi tưởng đó là đề bài và mô tả chính cái JSON ("The user has provided a JSON-like structure..."). Đo trên 25 alpha: impl_instruction 10/25 khi payload JSON, 0/25 khi payload văn bản thuần. Bỏ builder_tree_optional không giải quyết được; chỉ đổi candidate node sang text mới có tác dụng.

**Reusable in:** mọi prompt gửi JSON phức tạp cho model nhỏ.

**Sentiment:** 9 — lỗi khó đoán, phải loại từng giả thuyết mới tìm ra.

## 2026-10-31T16:46:54Z | code-technique | score: 7 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Where:** main.py ReadableAlphaBuilder

**Pattern:** khi gom code module-level vào class, literal nhiều dòng (prompt) phải để ở module level, không đưa vào class body.

**Why:** thụt lề một triple-quoted string sẽ chèn khoảng trắng vào từng dòng của chuỗi, nên nội dung prompt thay đổi byte. Class attribute trong Python cho phép giữ literal ở cấp module mà vẫn dùng được qua tên lớp nếu tách riêng.

**Reusable in:** mọi lần refactor có chuỗi nhiều dòng cần giữ nguyên.

**Sentiment:** 7 — dễ sai lặng lẽ, reviewer có thể hỏi tại sao prompt không nằm trong class.

## 2026-10-31T17:13:49Z | code-technique | score: 7 | tag: reform alpha with LLM

**Tags:** reform alpha with LLM

**Where:** Functions/readable.py verify_expansion, node_signature

**Pattern:** kiểm tra tương đương bằng chữ ký AST kèm chính tả lexeme của từng lá, rồi fail closed bằng raise.

**Why:** một AST giống nhau về cấu trúc không bảo đảm expression giống nhau nếu một literal đổi chính tả (1 vs 1.0). So sánh (kind, label, children) của từng lá bắt được khác biệt đó. Raise thay vì sửa: expression sửa sai phải chết trước khi lên platform, không được đẩy lên rồi hy vọng.

**Reusable in:** mọi chỗ rewrite code do LLM sinh — parser, optimizer, formatter. Kèm bước kiểm token không-whitespace trước khi so AST.

**Sentiment:** 7 — reviewer sẽ hỏi tại sao không so string, và đáp án là "string so sẽ bỏ sót khác biệt chính tả số".

## 2026-10-31T17:38:21Z | code-technique | score: 7 | tag: multi vs single simulation

**Tags:** multi vs single simulation

**Where:** Docs/ACE_API__Gold_/ace_lib.py — simulate_single_alpha, simulate_multi_alpha, simulation_progress, multisimulation_progress

**Pattern:** phân biệt single và multi-simulation bằng HÌNH DẠNG BODY của POST /simulations và bằng CẤU TRÚC body progress.

**Why:** một dict -> response có field "alpha"; một list các dict -> response có field "children", mỗi child là một simulation con và phải gọi thêm GET /simulations/{child} để lấy alpha id. Endpoint giống nhau nhưng đường đi dữ liệu khác nhau, và nhầm hai loại là mất alpha id.

**Reusable in:** mọi client gọi BRAIN simulation. Kèm ba quy tắc vận hành: multi cần it nhat 2 alpha (list 1 phan tu phai tu dong lui ve single), SuperAlpha khong dung duoc multi (fallback ve single), va tat ca alpha trong mot list multi phai cung region va delay.

**Sentiment:** 7 — reviewer se hoi tai sao code tach hai nhanh thay vi mot ham, dap la shape body khac nhau.

## 2026-11-01T17:57:53Z | code-technique | score: 8 | tag: alpha description template

**Tags:** alpha description template

**Where:** Functions/alpha_worker.py, main.py ExpressionBuilder._explain

**Pattern:** đo xem Ollama có thực sự chạy song song hai model khác nhau trước khi dùng thread để chạy đồng thời.

**Why:** hai task độc lập thì chạy song song là điều hiển nhiên, nhưng server giữ cả hai model trên một GPU và serialize request. Đo trực tiếp bằng requests.post /api/generate với hai thread cho thấy request đầu chậm 0.89s thành 1.91s, tổng thời gian gần như không giảm. Nếu chỉ tin vào lý thuyết, code sẽ giữ một thread pool vô ích và làm GPU bận gấp đôi.

**Reusable in:** mọi chỗ dùng Ollama hoặc một server suy luận cục bộ với nhiều model. Bộ đo gồm ba tầng: (1) hai request thô cùng lúc so với tuần tự, (2) speedup một task đơn lẻ, (3) throughput thật của cả pool — tầng 3 mới là tầng quyết định, vì tầng 1 và 2 có thể nhiễu.

**Sentiment:** 8 — reviewer sẽ hỏi "tại sao không chạy song song", và câu trả lời là vì đo thấy không được lợi.

## 2026-11-04T15:42:33Z | code-technique | score: 8 | tag: simulation settings

**Tags:** simulation settings

**Where:** Functions/simulation.py, verify bang OPTIONS /simulations

**Pattern:** dung chinh schema song cua platform (OPTIONS /simulations) lam chuan kiem tra payload, thay vi dua reference code.

**Why:** schema publish 21 setting, 16 required=True. Hai setting (selectionHandling, selectionLimit) duoc danh dau required nhung chi ap dung cho type SUPER — payload REGULAR thieu chung van duoc platform chap nhan (POST 201). Neu chi doc reference code se khong biet required nao that su bat buoc, va se gui thieu field hoac du field thua.

**Reusable in:** moi khi goi mot endpoint co settings. Bai kiem tra dung: (1) moi setting required deu co mat, (2) moi value nam trong choices/range, (3) moi key gui di deu ton tai trong schema. Sau do POST that len platform de chung minh chu nguoi doc reference.

**Sentiment:** 8 — reviewer se hoi "sao biet setting nao bat buoc", cau tra loi la tu schema song chu phai tu tai liieu.

## 2026-11-05T16:42:02Z | code-technique | score: 7 | tag: trim keeps the head

**Tags:** trim keeps the head

**Where:** Functions/LLM_Explain/description.py — _trim, deterministic_idea, deterministic_operators

**Pattern:** Khi them mot cau giai thich vao mot text da bi gioi han do dai, cau do phai nam o DAU text, khong phai o cuoi.

**Why:** _trim cat text o ranh gioi cau va giu PHAN DAU. Mot cau them o cuoi se bi cat truoc khi nguoi doc thay. Test bat loi: reverse_description trong 3 lan chay lien tiep VAN giong het description thuong, vi cau "This alpha is the negated form..." nam o cuoi idea nen bi _trim cat mat khi text vuot 400 ky tu. Sua bang cach chuyen cau sang dau.

**Reusable in:** moi noi trien khai them thong tin vao mot chuoi co gioi han do dai (description, comment cua readable, ten bieu thi). Bat buoc: sau khi sua, test phai so sanh output cua hai bien the (co/khong tham so) chu khong chi kiem tra "co chay khong".

**Sentiment:** 7 — loi rat de bo qua, output sai ma khong bao gio loi.

## 2026-11-05T16:45:31Z | code-technique | score: 7 | tag: reference api shape

**Tags:** reference api shape

**Where:** Functions/LLM_Explain/description.py — shape cua PATCH /alphas/{id}

**Pattern:** Doc reference code de hieu HAM, nhung lay shape cua API tu platform that chu khong copy tu reference.

**Why:** `Docs/ACE_API__Gold_/ace_lib.py` het ham `set_alpha_properties` nhan tham so `regular_desc`, roi bien doi thanh `{"regular": {"description": ...}}` TRUOC khi PATCH. Copy nguyen `regular_desc` vao payload thi platform tra 400 `Unexpected property`. Shape that chi lay duoc tu request that.

**Reusable in:** moi khi can biet request body cua platform, va moi khi reference code co lop bien doi ten tham so.

**Sentiment:** 7 — mat mot vong chay that neu khong verify shape tren platform.

## 2026-11-07T04:49:21Z | code-technique | score: 7 | tag: session guard, one-shot relogin

**Tags:** session guard, one-shot relogin

**Where:** `main.py` — class `SessionGuard` (sẽ implement trong plan auto-submit-pipeline)

**Pattern:** Cổng request duy nhất với cờ "chỉ dùng một lần" + lock, thay vì login lại ở từng nơi gọi API.

**Why:** Bốn ràng buộc của platform BRAIN tạo ra một bẫy thiết kế: session sống ~4 giờ nên một run dài có thể gặp session chết giữa chừng; nhưng login **luôn** kèm persona (verify trong browser) và platform chỉ cho 25 lần/ngày. Nếu xử lý 401 ở nhiều nơi, mỗi nơi sẽ tự login → tự persona → tự retry, tức là một lỗi hệ thống nhỏ sẽ đốt hết quota đăng nhập. Mẫu:

- `request(method, path)` gặp 401 → gọi `refresh()` → thử lại request đó
- `refresh()` nằm trong `threading.Lock`, kiểm cờ `relogin_used`: nếu đã dùng thì đặt `dead = True` và trả False — đây là chốt chặn spam
- `dead` là tín hiệu duy nhất để các worker khác biết phải dừng

Điểm quan trọng: `refresh()` phải gọi `login.get_session()` chứ không gọi `login.start_session()` trực tiếp — `get_session()` mới tôn trọng `RELOGIN_THRESHOLD_SECONDS` (1000s), nên khi token còn sống thì không tốn lần login nào, chỉ dùng lại cache.

**Reusable in:** Mọi script dài hạn gọi BRAIN API. Cùng mẫu này áp dụng cho bất kỳ API nào có token ngắn hạn + quota login hữu hạn + re-auth cần thao tác thủ công.

**Sentiment:** 7 — mẫu tránh được việc đốt quota đăng nhập, và tránh được việc một exception hệ thống nhỏ biến thành 25 lần persona chờ browser.

## 2026-11-07T04:49:21Z.1 | code-technique | score: 6 | tag: csv append concurrency

**Where:** `main.py` — `_save_results` (sẽ implement trong plan auto-submit-pipeline)

**Pattern:** Ghi CSV append từ nhiều thread với `threading.Lock`, header chỉ ghi khi file chưa tồn tại.

**Why:** `csv.DictWriter` không thread-safe, và ba slot submit chạy song song sẽ ghi cùng một file. Hai lỗi cần tránh: (1) file hỏng do ghi chồng byte — chặn bằng lock quanh thao tác mở/ghi; (2) header bị viết nhiều lần — chặn bằng cách kiểm `METRICS_CSV_PATH.exists()` **trước** khi mở file, rồi chỉ ghi header nếu file vừa được tạo. Lưu ý thứ tự: phải `exists()` rồi mới `open("a")`, và phải quanh cả hai trong lock — nếu kiểm `exists()` ngoài lock thì ba slot vẫn có thể cùng thấy file chưa tồn tại và cùng ghi header.

**Reusable in:** Mọi nơi ghi file append từ worker pool trong dự án này (log jsonl cũng vậy).

**Sentiment:** 6 — lỗi race rất dễ bỏ sót khi review, nhưng pattern thì quen thuộc.

## 2026-11-07T05:00:40Z | code-technique | score: 8 | tag: event vs condition, miss-notify

**Where:** `main.py` — `SessionGuard.refresh()` (sẽ implement trong plan auto-submit-pipeline)

**Pattern:** Khi nhiều thread cùng chờ một kết quả, dùng `threading.Event` (trạng thái bền vững) thay vì `threading.Condition` (mất tín hiệu nếu notify trước khi wait).

**Why:** `Condition.notify_all()` chỉ tác động tới các thread **đang chờ tại thời điểm notify**. Nếu thread B gọi `notify_all()` rồi thread A mới vào `wait()`, A sẽ chờ tới lần notify kế tiếp — mà lần đó có thể không bao giờ tới ⇒ treo vĩnh viễn. `Event.set()` lưu trạng thái "đã set" vĩnh viễn, nên `wait()` sau đó trả về ngay ⇒ không có cửa sổ miss.

Mẫu an toàn:

```python
with self._lock:
    already = self.relogin_used
    if not already:
        self.relogin_used = True
    before = self.refresh_count

if already:
    self._refresh_done.wait()
    return self.refresh_count > before   # chỉ True nếu có session THỰC SỰ mới
```

Ba điều kiện phải có cùng nhau:
1. `Event` thay `Condition` (không miss-notify).
2. So sánh **counter** (`refresh_count > before`), không so sánh cờ boolean — nếu dùng cờ, thread chờ sẽ thấy "đã refresh" và thử lại với session cũ đã chết ⇒ 401 ⇒ lặp vô hạn.
3. `login.get_session()` gọi **ngoài** lock — vì nó có thể block 600s chờ persona; giữ lock sẽ chặn các thread khác vào `refresh()`.

**Reusable in:** Mọi chỗ có nhiều thread chờ một sự kiện xảy ra đúng một lần (kết nối DB dùng chung, token refresh, handoff giữa các thread). Đặc biệt khi "sự kiện" có thể xảy ra trước cả khi thread kia kịp chờ.

**Sentiment:** 8 — loại deadlock/miss-notify rất dễ mắc, và test tuần tự không bao giờ bắt được.

## 2026-11-07T05:34:04Z | code-technique | score: 7

**Where:** plan `auto-submit-pipeline` §3.6.1, class `SubmitQuota`

**Pattern:** Counter quota sống sót qua các lần chạy — file append làm nguồn sự thật, trừ dưới lock, ghi **trước** khi hành động.

**Why:** Hạn mức "4 submit/ngày" là theo *ngày lịch*, không phải theo process. Bộ đếm trong RAM sẽ cho 12 submit nếu script chạy 3 lần trong ngày. Ghi file trước `POST` biến "mất 1 slot khi process bị kill" (thận trọng) thành "vượt hạn mức platform" (vi phạm) — chọn cái nào đánh đổi tốt hơn.

**Reusable in:** Mọi hạn mức bền vững theo thời gian (rate limit theo ngày, số lần đăng nhập/ngày của BRAIN, số lần chạy script). Khuôn chung: `try_consume()` dưới `Lock`, kiểm tra đếm file, ghi timestamp, trả bool.

**Sentiment:** 7 — reviewer sẽ hỏi "vì sao quota lưu file chứ không giữ trong RAM"; câu trả lời nằm ở việc hạn mức theo ngày.

## 2026-11-07T05:34:04Z | code-technique | score: 7

**Where:** plan `auto-submit-pipeline` §3.6.2, hàm `_submit_alpha`

**Pattern:** Phân loại response của `POST /alphas/{id}/submit` theo *ý nghĩa nghiệp vụ*, không theo mã lỗi HTTP: 200 = thành công; 201/202/503/303 = **đã nhận, đang xử lý** (tiếp tục poll, không phải lỗi); 403 = từ chối; 429 = hệ thống nghẽn.

**Why:** `503` trên endpoint này là *acceptance* chứ không phải *failure* — coi nó là lỗi sẽ bỏ sót alpha đã được nhận. `303` trỏ về chính URL với scheme `http://` mà `requests` từ chối redirect ⇒ phải poll bằng `GET` trực tiếp trên URL đã biết, không theo redirect. `429` với body `{"detail":"THROTTLED"}` là lỗi hạ tầng, không phải lỗi candidate ⇒ xếp vào nhóm "thử lại được" chứ không phải "thất bại".

**Reusable in:** Mọi endpoint long-poll của BRAIN (`/simulations`, `/alphas/{id}/check`, `/alphas/{id}/submit`) — cùng một hợp đồng `Retry-After` và cùng câu hỏi "2xx nghĩa là xong hay là đã nhận?".

**Sentiment:** 7 — không đọc tài liệu thì dễ coi 503 là lỗi và mất alpha đã submit được.

## 2026-11-07T05:48:27Z | code-technique | score: 7

**Where:** plan `auto-submit-pipeline` §3.6.2, hàm `_failed_checks(response)`

**Pattern:** Parse nguyên nhân từ body của response lỗi, thay vì suy luận từ status code.

**Why:** Body 403 của BRAIN có shape `{"is": {"checks": [...]}}` — **giống hệt** body của `GET /alphas/{id}/check`. Nên cùng một parser dùng được cho cả hai, và cho biết *vì sao* bị từ chối (`REGULAR_SUBMISSION` với `value ≥ limit` = hết quota, tạm thời; `SELF_CORRELATION` = alpha thật sự bị chặn). Status code `403` một mình không phân biệt được hai trường hợp.

**Reusable in:** Mọi endpoint BRAIN trả lỗi kèm `is.checks` — `/alphas/{id}/check`, `POST /alphas/{id}/submit`, `/alphas/{id}/correlations/{self,prod}`. Một helper parse, dùng lại nhiều chỗ.

**Sentiment:** 7 — reviewer sẽ hỏi "vì sao 403 không vào failed mà vào potential"; câu trả lời nằm ở body, không nằm ở status code.

## 2026-11-07T05:54:33Z | code-technique | score: 6

**Where:** plan `auto-submit-pipeline` §3.6, dict `OUTCOME_CSV_PATH`

**Pattern:** Tách cột `outcome` (lý do) khỏi việc chọn file (mức độ) — nhiều outcome cùng map về một file.

**Why:** `submitable.csv` nay nhận 4 outcome khác nhau (`no_quota`, `submit_rejected`, `submit_throttled`, `submit_error`) nhưng cùng một mức độ "lỗi hệ thống". Nếu gộp thành một nhãn thì mất thông tin khi phân tích nguyên nhân; nếu tách mỗi outcome một file thì loãng. Giải pháp: file = nhóm nguyên nhân, `outcome` = nguyên nhân cụ thể.

**Reusable in:** Mọi hệ thống phân loại kết quả theo nhiều tầng (success / retryable / permanent) — dùng dict mapping outcome → path, cột `outcome` giữ chi tiết.

**Sentiment:** 6 — pattern gọn nhưng reviewer sẽ hỏi vì sao 403 cùng file với hết quota.


## 2026-11-07T06:14:58Z | code-technique | score: 7

**Where:** plan `auto-submit-pipeline` §3.6.2, hàm `_is_quota_rejection(failed)`

**Pattern:** Phân loại một HTTP error thành nhánh "tạm thời" vs "vĩnh viễn" bằng cách đọc **tên check** trong body, không dựa vào status code.

**Why:** Status code `403` là một giá trị duy nhất nhưng che giấu hai tình huống đối lập về hành động: `REGULAR_SUBMISSION` (`value ≥ limit`) = hết quota → submit lại ngày mai được; các check khác = BRAIN đã đổi chính sách → submit lại vẫn bị chặn. Body 403 có shape `{"is": {"checks": [...]}}` giống hệt body của `GET /alphas/{id}/check`, nên cùng một parser `_failed_checks` dùng cho cả hai.

**Reusable in:** Mọi endpoint BRAIN trả lỗi kèm `is.checks` — `/check`, `/submit`, `/correlations/{self,prod}`. Với bất kỳ lỗi nào có body cấu trúc, hày phân loại theo nội dung body chứ không theo status code.

**Sentiment:** 7 — reviewer sẽ hỏi "vì sao 403 tách thành hai file"; câu trả lời nằm ở body, không nằm ở status code.


## 2026-11-07T06:23:23Z | code-technique | score: 7

**Where:** plan `auto-submit-pipeline` §3.6.1, lớp `SubmitQuota`

**Pattern:** Tách "kiểm tra hạn mức" thành hai pha: **reserve** (giữ chỗ tạm trong RAM) và **commit/release** (ghi log thật hoặc trả chỗ về) — thay vì một hàm `try_consume()` trừ ngay.

**Why:** Khi quota chỉ được tính khi thành công, việc ghi log trước hành động sẽ tính thiếu. Nhưng vẫn cần chặn 3 slot cùng vượt hạn mức khi chạy đồng thời. `reserve()` đếm cả phần **đang bay** (chưa ghi file) nên chặn được race, còn `commit()` mới là chỗ duy nhất ghi file — tức file chỉ chứa các lần thực sự thành công.

**Reusable in:** Mọi hạn mức định lượng mà "chỉ tiêu khi thành công": API quota theo request, giới hạn credit, số lần ghi file. Pattern reserve/commit/release là dạng chung của "two-phase accounting".

**Sentiment:** 7 — reviewer sẽ hỏi "vì sao không ghi log trước cho an toàn"; câu trả lời nằm ở yêu cầu quota chỉ tính khi thành công.


## 2026-11-07T06:58:00Z | code-technique | score: 7

**Where:** plan `auto-submit-pipeline` §3.5.1 (helper mới `_save_failure`), §3.6 (`_save_results`)

**Pattern:** Tách `_save_results` (alpha có metrics) và `_save_failure` (alpha lỗi trước khi có `alpha_id`) thành hai hàm, cùng ghi vào cùng một header CSV. Hàm lỗi tự tạo dict metrics rỗng rồi gọi lại hàm chính.

**Why:** Alpha lỗi ở bước `POST /simulations` không có `alpha_id` và không có metrics. Nếu để trong `submitted_alphas.jsonl` thì đọc CSV sẽ bỏ sót, và tổng số alpha đã thử sẽ không khớp số dòng CSV. Dùng `.get()` cho metrics trong `_save_results` cho phép dòng thiếu dữ liệu mà không cần nhánh riêng trong mọi lệnh ghi.

**Reusable in:** Mọi hệ thống ghi log có nhiều tầng: tầng trên có đầy đủ metadata, tầng dưới chưa có. Pattern "hàm lỗi tự tạo payload rỗng rồi tái sử dụng hàm chính" giữ một schema duy nhất cho toàn bộ log.

**Sentiment:** 7 — reviewer sẽ hỏi "vì sao có dòng alpha_id rỗng"; câu trả lời nằm ở yêu cầu "mọi alpha đều phải có dòng trong CSV".


## 2026-11-07T07:05:00Z | code-technique | score: 7

**Where:** `Functions/mock_brain.py` (mới), `tests/conftest.py` (mới), `tests/test_submit_smoke.py` (mới)

**Pattern:** Mock ở tầng HTTP thật bằng `http.server.ThreadingHTTPServer` của stdlib, cấu hình bằng dict `plan` theo kịch bản, thay vì mock ở tầng `requests.Session`.

**Why:** (1) Tầng HTTP kiểm tra được đúng những chi tiết dễ sai nhất — header `Location` của `POST /simulations`, header `Retry-After` của progress, status code, body 403 với `is.checks`. Patch ở tầng `requests` bỏ qua toàn bộ. (2) `ThreadingHTTPServer` bắt buộc vì dispatcher chạy 3 slot song song: `HTTPServer` đơn tuần tự sẽ deadlock — slot thứ hai chờ socket của slot thứ nhất đang `time.sleep`. (3) `plan` phải đếm được số lần gọi để mô phỏng hành vi "401 một lần rồi OK".

**Reusable in:** Mọi hệ thống giao tiếp HTTP với API bên ngoài mà ta không kiểm soát: tạo một protocol-faithful fake server, định nghĩa hành vi bằng data (dict `plan`) chứ không bằng code branch — kịch bản mới thêm = thêm 1 entry dict, không sửa logic server.

**Lưu ý về default argument:** `BrainLogin.__init__(self, base_url: str = BRAIN_API_URL)` — default được đánh giá **lúc import module**, nên đặt `os.environ["BRAIN_API_URL"]` sau khi import `Functions.login` là vô dụng. Test phải truyền `BrainLogin(base_url=mock.base_url)` tường minh. Đây là hạn chế thật của code production, không phải của test.

**Sentiment:** 7 — reviewer sẽ hỏi "vì sao không patch `requests`"; câu trả lời nằm ở việc mock tầng HTTP là mức kiểm chứng cao hơn, và chi tiết nằm ở `Location`/`Retry-After`.


---

## 2026-11-07T07:13:51Z | code-technique | score: 8 | tag: mock server at the HTTP layer

**Where:** `Functions/mock_brain.py`, `tests/conftest.py`, `tests/test_submit_smoke.py`

**Pattern:** Mock BRAIN ở tầng HTTP (ThreadingHTTPServer) + `plan` dict điều khiển hành vi theo kịch bản.

**Why:** Lỗi dễ sai nhất của pipeline submit nằm ở *protocol* (header `Location`, `Retry-After`, status code 403 với `is.checks`), không nằm ở logic Python. Mock ở tầng HTTP kiểm tra đúng những thứ đó, giống production; patch ở tầng `requests.Session` thì bỏ qua được chính xác những thứ cần kiểm tra.

**Reusable in:** Mọi endpoint có long-poll theo `Retry-After`; mọi hệ thống phân loại kết quả theo nhiều nhánh.

**Bốn chi tiết làm mock hoạt động đúng:**
- `ThreadingHTTPServer`, không phải `HTTPServer`: dispatcher chạy 3 slot song song, server tuần tự sẽ deadlock khi một slot đang `time.sleep` trong poll.
- `plan` là dict, không phải code: `{"simulate": "ok", "check": "pass", "submit": "quota_403", "sharpe": 1.8}`. Một kịch bản = một dict literal.
- Server tự sinh `alpha_id` **và** `dateCreated`: cột `alpha_created_at` của CSV lấy từ `dateCreated`; mock không trả nó thì cột đó luôn rỗng và invariant "đối chiếu `simulated_at` với `alpha_created_at`" không test được.
- Payload `reverse(...)` phải **đảo dấu** sharpe: `reverse` là cùng signal đảo dấu, nên sharpe đảo dấu. Mock trả cùng sharpe cho cả hai ⇒ alpha reverse vẫn sai dấu ⇒ dispatcher nạp tiếp reverse ⇒ **vòng lặp vô hạn**, test treo đúng bằng timeout của `drain`.

**Kỹ thuật assert chống submit trùng (quan trọng nhất):** không được so `số lần POST /submit` với `số dòng outcome=submitted` — một lần submit bị **từ chối** vẫn đã POST rồi. Cách đúng: trích `alpha_id` từ path của từng POST và assert **không có alpha_id nào lặp lại**; rồi assert mỗi dòng `outcome=submitted` có đúng một POST tương ứng.

**Reusable in:** mọi bộ test có "không được làm hai lần" (idempotency, no double-charge).

**Sentiment:** 8 — kỹ thuật tái dùng được, và vòng lặp vô hạn của bản reverse chỉ lộ ra được khi có mock biết đảo dấu.

---

## 2026-11-07T07:13:51Z.1 | code-technique | score: 7 | tag: failed_checks from the 403 body

**Where:** `main.py`, `SubmitDispatcher._process_completed` (nhánh `verdict["error"] == "rejected"`)

**Pattern:** Khi verdict là 403, `failed_checks` phải lấy từ **body của 403** (`is.checks`), không phải từ kết quả `/check` lúc pre-check.

**Why:** `/check` và `POST /submit` là hai thời điểm khác nhau; body 403 là nơi duy nhất nêu tên nguyên nhân (`REGULAR_SUBMISSION` = hết quota, `SELF_CORRELATION` = lệch chính sách). Lấy nhầm từ `/check` ⇒ dòng `policy_drift` và `no_quota` có `failed_checks` rỗng ⇒ mất đúng thông tin cần giữ để biết alpha nào còn cơ hội ngày mai.

**Reusable in:** Mọi hệ thống có pre-check và final-verdict riêng: log của final-verdict phải thắng log của pre-check.

**Sentiment:** 7 — lỗi dễ bỏ sót vì test "outcome đúng và file đúng" vẫn pass, chỉ có assert vào nội dung cột mới bắt được.

## 2026-11-07T08:15:00Z | code-technique | score: 8

**Where:** `main.py` (+1240 dòng), `Functions/mock_brain.py` (new 322 dòng), `tests/test_submit_smoke.py` (new 273 dòng)

**Pattern:** Mock server ở tầng HTTP với ThreadingHTTPServer, cấu hình bằng dict `plan` per kịch bản, log mọi request, tự sinh alpha_id. 13 kịch bản độc lập mỗi cái một run. Pytest assert: (1) tổng dòng CSV = số alpha; (2) mọi dòng có simulated_at + reason; (3) `outcome` khớp file; (4) số dòng submit_quota.log == số alpha submitted; (5) **số lần POST /alphas/{id}/submit == số alpha submitted** — bắt lỗi submit trùng.

**Why:** (1) Ba lỗi thật do test offline bắt được rồi sửa tối thiểu:
- `failed_checks` phải lấy từ **body 403** (`is.checks`), không phải `/check` lúc pre-check → trước đó cột này rỗng ở `no_quota` và `policy_drift`
- Payload `reverse` phải trả sharpe **đảo dấu** — trước đó alpha reverse vẫn sai dấu ⇒ dispatcher nạp tiếp reverse ⇒ vòng lặp vô hạn
- `POST /simulations` phải truyền payload vào handler mock

(2) ThreadingHTTPServer bắt buộc vì dispatcher 3 slot chạy song song — HTTPServer đơn tuần tự deadlock.

(3) Assertion "số lần POST == số submitted" bắt được lỗi submit trùng, mà trên platform thật không phát hiện được.

**Reusable in:** Mọi hệ thống giao tiếp HTTP với API bên ngoài: mock ở tầng HTTP + log request + assert call count.

**Sentiment:** 8 — offline test bắt được lỗi thật (3 cái) và cho phép sửa trước khi chạy platform.


## 2026-11-07T07:55:00Z | code-technique | score: 8

**Where:** `main.py`, `SessionGuard.refresh` / `SessionGuard.request` / `SessionGuard._poll_simulation`

**Pattern:** Session phải được so sánh bằng **danh tính quan sát trước request**, không phải bằng trạng thái đọc được ở thời điểm refresh.

**Why:** Race thật giữa 3 slot: slot A refresh session xong (`refresh_count = 1`), slot B gửi request bằng session **cũ** và nhận 401 **sau đó**. Nếu `refresh()` đọc `refresh_count` bên trong hàm (code cũ), B thấy `1 > 1` → `False` → `guard.dead = True` → **cả run dừng** dù session đã sống lại. Fix: caller truyền `observed_count` (giá trị đọc **trước** khi gửi request) vào `refresh(observed_count=...)`. Kèm theo: đọc `session` + `refresh_count` dưới cùng lock để không ghép cặp session/count lệch nhau.

**Reusable in:** Mọi pool thread dùng chung 1 token/credential có thể bị thu hồi: so sánh "token mình đã dùng" với "token hiện tại", đừng so sánh với trạng thái hiện tại.

**Sentiment:** 8 — reviewer sẽ hỏi "sao không dùng boolean `refreshed`?"; bug này làm sập cả run, không chỉ 1 alpha.

## 2026-11-07T07:55:00Z | code-technique | score: 8

**Where:** `main.py`, `SimulationRegistry.complete`

**Pattern:** Registry là **claim**, không phải xóa: `complete()` trả `True` cho slot nào thực sự lấy được entry, `False` cho slot tới trễ.

**Why:** Slot đang poll simulation của chính nó và `_recover_inflight()` (sweep sau khi re-login) có thể thấy **cùng một** simulation đã xong cùng lúc. Code cũ: cả hai gọi `registry.complete()` (pop, trả None) rồi **cả hai** đều `_process_completed()` → alpha bị đo 2 lần, check 2 lần, **submit 2 lần** → ăn 2 quota slot cho 1 alpha. Fix: chỉ slot thắng claim mới xử lý.

**Reusable in:** Mọi work-queue nơi một job có thể được nhiều consumer thấy cùng lúc (dedup, exactly-once processing).

**Sentiment:** 8 — "submit 2 lần cùng 1 alpha" là lỗi tốn tiền thật trên platform, không phát hiện được sau đó.

## 2026-11-07T07:55:00Z | code-technique | score: 7

**Where:** `main.py`, `SubmitDispatcher._enqueue_poll`

**Pattern:** Poll queue là **set có kiểm tra trùng dưới lock**, không phải `deque.append` thẳng.

**Why:** Cùng một `progress_url` có thể được đẩy lại poll queue 2 lần: slot poll thấy "đang chạy" push vào, đồng thời `_recover_inflight()` sweep cũng thấy "đang chạy" push vào. Hai slot sẽ poll cùng 1 simulation → 1 slot bị chiếm vô ích. Fix: `_enqueue_poll` kiểm tra `progress_url not in self.poll_queue` dưới lock.

**Reusable in:** Mọi hàng đợi re-queue (retry queue, poll queue) — trùng entry thường là "slot bị lãng phí", không phải "làm nhanh hơn".

**Sentiment:** 7 — reviewer sẽ hỏi "deque append là đủ chứ?"; không tự nhiên.

## 2026-11-07T07:55:00Z | code-technique | score: 7

**Where:** `main.py`, `_process_completed` (nhánh `check["submittable"] is None`)

**Pattern:** Phân biệt 3 trạng thái của check: `True` (pass), `False` (FAIL — alpha sai), `None` (không gọi được endpoint — lỗi hệ thống).

**Why:** Code cũ dùng `if not check["submittable"]` → `None` (endpoint không trả lời) bị phân loại thành `check_failed` ⇒ alpha **tốt** bị đưa vào `potential_submit.csv` ("bản chất alpha sai, sửa expression đi"). Đây là lỗi **phân loại** làm hỏng báo cáo. Fix: `None` → `submit_error` → `submitable.csv`.

**Reusable in:** Mọi chỗ gọi API có thể fail: "không biết" ≠ "sai". Trạng thái `None` phải có nhánh riêng, không được để Python truthiness quyết định.

**Sentiment:** 7 — lỗi phân loại, ảnh hưởng trực tiếp báo cáo ngày mai.

## 2026-11-07T08:30:48Z | code-technique | score: 7

**Where:** `Functions/mock_brain.py` — `_index_of_code`, `_plan_for`

**Pattern:** Định danh alpha theo số trong expression, không theo thứ tự POST

**Why:** `response_delay` cũ dùng index của *thứ tự POST*, nên "alpha 3 chậm" phụ thuộc vào cách 3 slot xen kẽ — không xác định được. `_index_of_code` đọc số trong expression (`add(field_3, b)` → 3) nên scenario gọi tên đúng alpha cần nói đến, bất kể interleaving. Kèm `_plan_for` để override per-alpha (`by_index` / `by_alpha`) chồng lên mode global.

**Reusable in:** mọi scenario cần "alpha này khác alpha kia" — delay, 403, metrics lỗi, session chết.

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao index nằm trong expression?"; không trực giác; dùng lại được ở mọi scenario stress.

## 2026-11-07T08:30:48Z | code-technique | score: 7

**Where:** `main.py` — `_poll_simulation(timeout=...)`, `SubmitDispatcher.drain`

**Pattern:** Timeout per-request cho poll, không phải budget cả vòng lặp

**Why:** Simulation chạy vài phút là bình thường — budget cả vòng lặp sẽ giết chính các simulation hợp lệ. Timeout phải là **mỗi HTTP request** (`session.get(url, timeout=...)`), và 503 không kèm `Retry-After` phải được coi là timeout chứ không phải lỗi để retry mãi. Song song: `drain()` phải trả về ngay khi `session_dead`, nếu không nó đợi hết timeout dù các slot đã dừng.

**Reusable in:** mọi vòng poll có Retry-After (submit verdict, simulation progress).

**Sentiment:** 7 — phân biệt per-request vs per-loop là điểm dễ sai nhất; comment giải thích là load-bearing.

## 2026-11-07T08:41:30Z | code-technique | score: 7

**Where:** `Functions/login.py` — `load_session()`, `main.py:1515-1522` (nhánh offline), `main.py:1620-1623` (guard `if s is None`)

**Pattern:** `load_session()` trả `Session` non-None khi cache rỗng — cần phân biệt "không có session object" với "session object không có cookie"

**Why:** `load_session()` chỉ return `None` khi **file `.brain/session.json` không tồn tại**. Nếu file tồn tại (kể cả nội dung `[]` — cookie jar rỗng), nó trả về một `requests.Session` **không có cookie `t`**. Hệ quả trực tiếp: guard `if s is None` ở `main.py:1621` **không phải** guard "session có hợp lệ không" — nó chỉ là guard "cache file có tồn tại không". Một session đã chết (cookie hết hạn) vẫn lọt qua guard này và được đưa vào `SessionGuard`, chỉ chết sau khi platform trả 401. Verify bằng mock: với `session.json` = `[]`, `load_session()` trả `Session` non-None, `check_login()` trả 0, và `POST /authentication` **vẫn xảy ra** khi guard refresh.

**Reusable in:** mọi chỗ dùng `load_session()` làm cờ "có session hợp lệ hay không" — phải kiểm tra `check_login(s) > 0` (hoặc `s.cookies.get("t")`) chứ không kiểm tra `s is None`. Đây là cùng class lỗi với `boolean vs null` trong config: `None` là "không có object", không phải "object không dùng được".

**Sentiment:** 7 — không trực giác (tên hàm gợi ý "session"), reviewer sẽ hỏi "tại sao guard này không bắt được session chết", và nó tạo ra đường vòng login thật.

## 2026-11-07T09:19:08Z | code-technique | score: 7

**Where:** `tests/test_submit_smoke.py::test_reverse_alpha_priority_queue`, `main.py` — `SubmitDispatcher._take()` (vùng `queue_reverse` / `queue_normal`)

**Pattern:** Test priority queue bằng cách gọi `_take()` trực tiếp thay vì chạy slot thread, và tự giảm `_active` sau mỗi lần `_take()`

**Why:** `_take()` **tăng** `self._active += 1` (để `drain()` biết slot đang bận). Nếu test gọi `_take()` rồi không giảm `_active`, `drain()` sẽ không bao giờ thấy idle ⇒ treo tới hết timeout. Đây là invariant nội bộ của dispatcher mà chỉ lộ ra khi test chạm tay vào `_take()` thay vì đi qua `run()`. Kết quả: thứ tự dequeue được kiểm chứng **tức thời** (reverse phải ra trước normal), không phụ thuộc timing của thread, rồi hai item được **đưa lại vào queue** để pipeline thật chạy nốt (verify outcome + quota + thứ tự submit).

**Reusable in:** mọi test có cạnh tranh ưu tiên giữa nhiều queue (poll queue vs payload queue trong `SubmitDispatcher`).

**Sentiment:** 7 — invariant `_active` là load-bearing và không có tài liệu nào nói; reviewer sẽ hỏi vì sao test lại giảm `_active` bằng tay.


## 2026-11-07T09:35:00Z | code-technique | score: 7

**Where:** `main.py` — `ProgressTracker.get_status()`, `SubmitQuota.used()`, `SubmitQuota.commit()`

**Pattern:** Quota display phải đọc từ file log (`used()`) chứ không từ counter in-RAM (`submitted_count`), vì quota là ngân sách theo ngày còn counter là số của run hiện tại.

**Why:** Test đầu tiên fail: `get_status()` in `Quota: 1/4 (còn 3)` trong khi `remaining()` từ file trả `còn 4` — hai nguồn đếm khác nhau. Nguyên nhân gốc: `get_status()` gọi `self.quota.consumed()` — method **không tồn tại**, sẽ crash `AttributeError` lúc chạy thật. Fix: thêm `SubmitQuota.used()` đọc `_used_in_window() + _inflight`, và `get_status()` dùng nó.

**Phát hiện thêm:** `commit()` giảm `_inflight` — gọi `commit()` mà không `reserve()` trước làm `_inflight` âm, `remaining()` trả > daily. Test bắt được. Đã document contract trong docstring: `commit()` phải đi sau `reserve()`.

**Reusable in:** Mọi bộ đếm có scope nhỏ hơn scope hiển thị (per-run counter vs per-day budget, per-request vs per-session counter). Display phải đọc nguồn có scope rộng hơn.

**Sentiment:** 7 — bug `consumed()` không tồn tại chỉ lộ ra khi có test; nếu chạy thật sẽ crash ngay lúc hiển thị progress bar đầu tiên.


## 2026-11-07T09:50:00Z | code-technique | score: 7

**Where:** `main.py` — `_display_lines()`, `_display_reverse_line()`

**Pattern:** Tách logic display thành 2 pure function trả về list of strings, thay vì in trực tiếp trong main loop. Main loop chỉ gọi `pbar.write(line)` cho từng dòng.

**Why:** (1) Terminal display không test được khi nằm trong main loop với ProcessPoolExecutor — phải chạy cả generation pipeline. Tách ra thành pure function ⇒ assert chính xác wording mà không cần generate thật. (2) `pbar.write()` (tqdm) khác `print()`: `print` sẽ phá progress bar, `pbar.write` in ra dòng riêng rồi vẽ lại bar. Với 2 dòng output (readable + payload status) cần cả 2 dùng `pbar.write`.

**Quy tắc display (quan trọng về mặt khoa học):** `readable_expression` in cùng lúc với alpha gốc; `reverse_readable_expression` in khi reverse payload rời `queue_reverse`. Lý do: reverse là **alpha khác**, chỉ tồn tại sau khi alpha gốc ra sharpe < -1.25. In nó lúc generate sẽ hiển thị 1 alpha chưa từng được simulate.

**Reusable in:** Mọi progress display có nhiều dòng output xen với progress bar: tách "quyết định in gì" (pure) khỏi "in ra sao" (tqdm write).

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao reverse không in cùng lúc với original"; câu trả lời nằm ngay trong docstring và được test bảo vệ.


## 2026-11-07T09:55:00Z | code-technique | score: 8

**Where:** `main.py` — `_display_reverse_line()`; `tests/test_reverse_display.py` (new, 6 test)

**Pattern:** 1 payload có **2 shape** khác nhau trong pipeline: (a) item WRAPPER — original alpha mang reverse lồng bên trong (`item["reverse"]`), (b) item BARE — chính reverse payload (`item["expression"]` ở top level). Dispatcher đẩy shape (b) vào `queue_reverse`.

**Why:** Display helper ban đầu chỉ đọc shape (a) ⇒ khi reverse thực sự rời priority queue, helper trả `None` ⇒ **không in gì, không báo lỗi**. Đây là kiểu failure im lặng: mọi thứ chạy đúng, chỉ thiếu 1 dòng terminal. Test bắt được ngay khi assert `"[PRIORITY] reverse:" in printed`.

**Fix:** helper đọc cả 2 shape — ưu tiên `item["reverse"]["expression"]` nếu có, else `item["expression"]`.

**Bài học:** Khi 1 giá trị đi qua nhiều stage với nhiều representation, mọi consumer phải xử lý TẤT CẢ shape, hoặc phải normalize shape tại 1 chỗ duy nhất. Ở đây chọn cách consumer chịu cả 2 vì normalize sẽ đụng vào logic queue đang chạy.

**Reusable in:** Mọi pipeline có payload đi qua nhiều hình dạng (raw ↔ wrapped ↔ envelope).

**Sentiment:** 8 — reviewer sẽ hỏi "tại sao có 2 shape"; đây là câu trả lời từ code, và giờ đã có test bảo vệ.


## 2026-11-07T10:20:00Z | code-technique | score: 7

**Where:** `main.py` — `SubmitDispatcher.pbar`, `SubmitDispatcher._write()`; `tests/test_reverse_display.py` (+3 test)

**Pattern:** Thread của dispatcher viết qua progress bar của main loop: `dispatcher.pbar = pbar`, và mọi dòng dispatcher in đi qua `self._write(line)` → `pbar.write(line)` nếu có bar, `print(line)` nếu không.

**Why:** `print()` thuần từ slot thread sẽ ghi đè lên progress bar mà main loop vẫn đang vẽ → bar bị vỡ nửa (đúng lỗi user gặp lúc trước với `print()` trong generation loop). `tqdm.write()` in dòng riêng rồi vẽ lại bar, nên bar không bị phá.

**Ràng buộc:** `dispatcher.pbar` phải được gán SAU khi `pbar` tồn tại — tức sau `with tqdm(...) as pbar:`. Dispatcher thread đã chạy từ trước, nên gán phải thread-safe (gán 1 reference trong Python là atomic).

**Reusable in:** Mọi hệ thống có progress bar ở 1 thread và log từ thread khác.

**Sentiment:** 7 — pattern quen thuộc nhưng dễ quên; test dùng `RecordingBar` để assert line đi qua bar chứ không qua stdout.


## 2026-11-07T10:30:00Z | code-technique | score: 7

**Where:** `tests/test_display_integration.py` (new, 8 test)

**Pattern:** Test display "như người dùng thấy" bằng cách capture **cả stdout và stderr vào CÙNG 1 stream** (`contextlib.redirect_stdout` + `redirect_stderr` cùng target). tqdm vẽ bar ra **stderr**, `pbar.write()` ghi message ra **stdout**. Capture riêng 2 stream sẽ MẤT THỨ TỰ thật của terminal.

**Kỹ thuật assert:** tqdm dùng `\r` (carriage return) để vẽ lại bar, message kết thúc bằng `\n`. Nên 1 "chunk" (giữa 2 newline) chứa: bar drawing + message. Message là phần **sau `\r` cuối cùng**. Đây là cách assert "bar không bị vỡ": message phải nằm sau 1 lần vẽ bar, không phải dán đè lên bar.

**Why:** Test cũ chỉ assert "đúng dòng được sinh ra" — không bắt được lỗi hiển thị (bar vỡ, 2 message dán lên nhau, thứ tự sai). Test này assert trên **render thật** của tqdm với `mininterval=0, maxinterval=0` để mọi lần update đều vẽ lại.

**Reusable in:** Mọi test output của progress bar / spinner / rich console.

**Sentiment:** 7 — không bắt được bug mới trong code, nhưng bảo vệ display không hỏng khi refactor sau này.


## 2026-11-07T10:35:00Z | code-technique | score: 8

**Where:** `main.py` + `tests/` (6 kỹ thuật đáng giữ trong phiên này)

**Pattern:** Tóm tắt các kỹ thuật đã dùng, kèm lý do và phạm vi tái dùng.

**6 kỹ thuật:**

1. **Tách quyết định in ra khỏi cách in** — `_display_lines()` / `_display_reverse_line()` trả về list of strings, main loop chỉ `pbar.write(line)`. Cho phép assert wording mà không cần chạy generation pipeline (`ProcessPoolExecutor` + catalog cache).

2. **Consumer phải chịu cả 2 shape của payload** — reverse đi qua pipeline ở 2 dạng: wrapper (`item["reverse"]["expression"]`) và bare (`item["expression"]`). Helper chỉ đọc 1 dạng ⇒ failure **im lặng**. Sửa: đọc cả hai, ưu tiên nested.

3. **Quota display đọc nguồn có scope rộng hơn** — `SubmitQuota.used()` đọc file log (ngân sách cả ngày), không dùng counter in-RAM (chỉ run này). Run thứ hai trong ngày sẽ hiển thị sai nếu dùng counter.

4. **Contract `reserve()` → `commit()`/`release()` phải được document** — `commit()` giảm `_inflight`; gọi nó mà không `reserve()` trước làm `_inflight` âm ⇒ `remaining()` trả số > `daily`. Test bắt được, docstring ghi rõ.

5. **Thread khác ghi qua progress bar** — `dispatcher.pbar = pbar` + `self._write(line)`. `print()` thuần từ slot thread ghi đè lên bar ⇒ bar vỡ nửa.

6. **Test display thật: capture stdout + stderr vào CÙNG 1 stream** — tqdm vẽ bar ra stderr, `write()` ghi message ra stdout. Capture riêng 2 stream mất thứ tự terminal. Bar dùng `\r`, message kết thúc `\n` ⇒ 1 chunk = bar drawing + message; message là phần sau `\r` cuối.

**Reusable in:** pipeline nhiều tầng có payload đi qua nhiều representation; mọi hệ thống có progress display + quota/budget hiển thị cho người dùng.

**Lưu ý quan trọng (giống `methodology.md` score 9):** toàn bộ 73 test là **offline** với mock server. Phiên bản này **chưa chạy 1 lần nào trên platform BRAIN thật**. Các kỹ thuật ở trên đã được verify, nhưng **hành vi phụ thuộc platform** (login thật, `Retry-After` thật, concurrency limit 7, tỷ lệ 403 thật, `SELF_CORRELATION` thật, throughput) **chưa có bằng chứng nào**. Xem §5.4.5 của plan.

**Sentiment:** 8 — 6 kỹ thuật đều là loại dễ quên và dễ sai khi refactor; gom lại 1 chỗ để reviewer đọc được.


## 2026-11-08T03:54:34Z | code-technique | score: 7

**Where:** `main.py` — `SubmitDispatcher._run_slot`, `main()` (dòng ~1843), `Functions/operators.py` `MatrixBinary.WINDOW_DAYS` / `MatrixUnary.WINDOW_DAYS`

**Pattern:** Phân biệt "alpha lỗi ở bước POST" với "alpha lỗi ở bước measure" bằng `outcome`, và để `alpha_id` rỗng cho nhánh POST.

**Why:** Một payload mà platform từ chối ở `POST /simulations` (vd `lookback=1` không hợp lệ) **không tạo ra alpha**, nên không có `alpha_id`. Nếu ghi nó như một alpha bình thường thì invariant "mỗi alpha đúng một dòng, có `alpha_id`" sẽ sai và đối chiếu với `GET /users/self/alphas` sẽ lệch. `_save_failure()` xử lý riêng nhánh này: metrics rỗng, `outcome=simulation_error`, `reason` chứa **nguyên văn message của platform** (kèm `location` và link troubleshooting) để đọc là biết vì sao chết.

**Reusable in:** Mọi pipeline "gửi payload → chờ id → đo → phân loại" có nhánh server-side reject.

**Pattern (kèm):** `reason` phải chứa **lỗi gốc của platform**, không phải lời diễn giải chung. Lý do: người đọc CSV phải tự ra được quyết định sửa gì (sửa generator: `WINDOW_DAYS`) mà không phải mở code.

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao dòng này không có `alpha_id`?", và câu trả lời nằm ngay trong `reason`.

## 2026-11-08T03:54:34Z | code-technique | score: 7

**Where:** `main.py` — `SubmitQuota._window_start`, `_used_in_window`, `SUBMIT_QUOTA_LOG_PATH`

**Pattern:** Cửa sổ quota cố định 24 h neo 15:00 UTC+7, đọc từ **file** làm nguồn sự thật, không phải counter trong RAM.

**Why:** Chạy nhiều lần trong một ngày vẫn phải cộng dồn đúng 4 submit; và một POST thất bại (403/429/lỗi mạng) **không** được ghi dòng vì alpha không lên platform. `reserve()` giữ chỗ trong RAM dưới lock (3 slot không vượt 4 giữa lúc check và lúc submit), `commit()` ghi file **sau** verdict thành công, `release()` trả chỗ khi thất bại.

**Phát hiện thật khi smoke test:** `results/submit_quota.log` đã có **1 dòng từ mock server** (timestamp `2026-11-07T15:41:08+07:00`, còn nằm trong cửa sổ hôm nay `2026-11-07T15:00` → `2026-11-08T15:00`) ⇒ `used()` báo **1/4** dù platform thật chưa bị trừ gì. Đây là dữ liệu mock lẫn vào ledger thật — reviewer sẽ hỏi. **Không tự xóa** (xóa là sửa sổ sách quota để cho đẹp); đã báo user để quyết định.

**Reusable in:** Mọi hệ thống có budget theo ngày mà nhiều process cùng dùng.

**Sentiment:** 7 — cơ chế đúng nhưng ledger bị mock pollution là loại bẩn reviewer nhìn thấy ngay.

## 2026-11-08T10:59:00Z | code-technique | score: 6

**Where:** `Functions/operators.py` line 271 + line 771 (MatrixBinary.WINDOW_DAYS, MatrixUnary.WINDOW_DAYS)

**Pattern:** Constraint-driven parameter range fix

**Why:** Platform rejects `lookback <= 1`. Generator allowed min=1, so 1/10 smoke payloads failed at POST with `"lookback should be > 1"`. Fix: clamp min from 1 → 3, ruling out invalid values before simulation (fail-fast).

**Reusable in:** Any operator parameter that has platform/math constraints (e.g. correlation min thresholds, numerator/denominator ranges).

**Sentiment:** 6 — straightforward constraint fix, prevents 10% silent POST fail rate downstream.

## 2026-11-08T04:46:00Z | code-technique | score: 8

**Where:** `main.py` — `SubmitDispatcher._log`, `SubmitDispatcher._event`, `_trace_line`, `SUBMIT_TRACE_LOG_PATH`

**Pattern:** Ghi trace ra **file riêng** thay vì chỉ print qua `pbar.write()`.

**Why:** Khi stdout bị redirect (nohup/CI) thì Python chuyển sang **block buffering** (`line_buffering=False`). `tqdm.write()` ghi vào buffer đó, nhưng mỗi lần tqdm redraw lại ghi đè chuỗi `\r`-separated trong **cùng** buffer, nên dòng `pbar.write()` biến mất trước khi flush. Triệu chứng: log 45 KB mà `grep -c "N="` = 0, `grep -c "outcome="` = 0 — trông như code chết, nhưng CSV/JSONL ghi bình thường (file close ⇒ flush). Đã tốn ~20 phút debug nhầm là bug pipeline. Cách đúng: `PYTHONUNBUFFERED=1` cho biến môi trường **và** một file trace riêng có `f.flush()` từng dòng.

**Reusable in:** Mọi run dài ghi log ra file (training loop, backtest, crawler). Đặc biệt khi dùng `tqdm`/`rich` + redirect.

**Sentiment:** 8 — reviewer sẽ hỏi "tại sao log rỗng"; đây là loại bug mà mất thời gian debug vô ích nếu không biết buffering.

## 2026-11-08T04:47:00Z | code-technique | score: 7

**Where:** `main.py` — `_post_simulation`, `SIM_429_COUNT`, `SIM_429_WAIT_TOTAL`, `SessionGuard.count_401`, `SessionGuard.refresh_listener`

**Pattern:** Đếm sự kiện platform ở **tầng module** (counter + lock), listener callback cho event cần ghi log.

**Why:** `_post_simulation` là hàm module-level nên không có dispatcher để ghi log; 429 concurrency-limit là property của **cả run** chứ không của một slot. `SessionGuard.refresh()` là nơi duy nhất biết re-login thành công hay persona fail, nên nó gọi `refresh_listener` (dispatcher set) để event rơi vào trace cạnh verdict.

**Reusable in:** Bất kỳ client nào cần báo cáo "platform đã throttle bao nhiêu lần / session phải refresh mấy lần".

**Sentiment:** 7 — instrumentation tối thiểu, không đổi hành vi pipeline.
## 2026-11-08T05:41:00Z | code-technique | score: 7

**Where:** `tests/conftest.py` — fixture `results_dir`

**Pattern:** Mọi path ghi ra disk của `main.py` phải được `monkeypatch` trong fixture, **kể cả path mới thêm sau này**.

**Why:** Fixture `results_dir` patch `RESULTS_DIR`, `ALPHA_DIR`, `SUBMIT_LOG_PATH`, `SUBMIT_QUOTA_LOG_PATH`, `OUTCOME_CSV_PATH`. Khi thêm `SUBMIT_TRACE_LOG_PATH` mà quên patch, **test suite ghi đè vào `results/` thật** — chạy `pytest` âm thầm làm bẩn sổ sách của run production. Phát hiện được vì trace có alpha_id `alpha0001` (mock fixture) lẫn vào giữa alpha_id thật 8 ký tự.

**Reusable in:** Bất kỳ repo nào có "data thật" nằm cạnh "data test" trên cùng đường dẫn.

**Sentiment:** 7 — lỗi âm thầm, không crash, chỉ lộ ra khi đối chiếu id.

## 2026-11-08T05:42:00Z | code-technique | score: 8

**Where:** `main.py` — `RESULTS_DIR` (biến môi trường `BRAIN_RESULTS_DIR`)

**Pattern:** Đường dẫn output ra ngoài repo khi chạy thí nghiệm dài, vì `results/` bị gitignore ⇒ `git clean -fdx` của session khác xoá mất.

**Why:** Trong workspace dùng chung, một session khác chạy `git clean -fdx` xoá `results/`, `logs/`, `scripts/` — mất toàn bộ số liệu của run đang chạy (52 dòng CSV, 184 dòng trace) mà không có lỗi nào được báo. `BRAIN_RESULTS_DIR` trỏ output ra `/tmp` là biện pháp tối thiểu để dữ liệu thí nghiệm sống sót qua đổi môi trường ngoài dự kiến.

**Reusable in:** Mọi run dài ghi ra thư mục gitignored trong workspace dùng chung.

**Sentiment:** 8 — không phải bug của code mình, nhưng nếu không có biện pháp thì toàn bộ stress test là vô nghĩa.

## 2026-11-08T08:34:00Z | code-technique | score: 8

**Where:** `main.py` — `_trace_line()`

**Pattern:** File trace phải tự tạo parent directory (`mkdir(parents=True, exist_ok=True)`) trước khi mở, vì nó được ghi **trước** khi dòng kết quả tạo ra thư mục đó.

**Why:** `_trace_line` ghi vào `results/submit_trace.log` nhưng thư mục `results/` chỉ được tạo bởi `_save_results` (qua `OUTCOME_CSV_PATH[outcome].parent.mkdir(...)`), và `_save_results` chạy **sau** trace. Ở lần chạy đầu tiên của một thư mục kết quả mới, `open("a")` ném `FileNotFoundError` — exception này nằm trên đường ghi kết quả nên **làm mất alpha đầu tiên của mọi run**, chứ không chỉ mất dòng trace. Triệu chứng rất khó đoán: 25/29 test fail với thông báo `[Errno 2] No such file or directory: .../submit_trace.log`, trông như lỗi của mock chứ không phải lỗi đường dẫn.

**Reusable in:** Bất kỳ writer nào ghi vào thư mục mà một writer khác (chạy sau) mới tạo. Quy tắc: **thứ tự ghi phải không được là điều kiện tiên quyết cho việc thư mục tồn tại** — mỗi writer tự chịu trách nhiệm tạo parent của mình.

**Sentiment:** 8 — lỗi âm thầm làm mất dữ liệu, không phải lỗi hiển thị; người đọc sẽ nghĩ pipeline hỏng chứ không nghĩ đến thứ tự ghi file.

## 2026-11-08T08:36:00Z | code-technique | score: 7

**Where:** `main.py` — `SessionGuard.refresh()` + `refresh_listener`

**Pattern:** Gắn callback (`refresh_listener`) vào `SessionGuard` để **tầng ngoài** biết kết quả re-login mà không phải sửa logic của lớp.

**Why:** `SessionGuard` chỉ biết "refresh thành công / thất bại"; nó không biết người chạy muốn ghi sự kiện này vào đâu. Với `refresh_listener`, trace file nhận được dòng `[401] ... persona failed` đúng lúc nó xảy ra, thay vì phải poll log. Đây là mẫu quan sát (observer) tối giản: lớp giữ trách nhiệm của mình, tầng ngoài quyết định cách ghi nhận.

**Reusable in:** Bất kỳ lớp nào có nhánh lỗi cần báo cáo ra nhiều nơi (file, UI, metric) mà không nên phụ thuộc vào tầng trên.

**Sentiment:** 7 — pattern gọn, nhưng không hiển nhiên là cần thiết; reviewer sẽ hỏi "tại sao không đọc log sau khi chạy?".

## 2026-11-08T08:54:00Z | code-technique | score: 7

**Where:** `main.py` — `ProgressTracker.update_simulated()` (gọi từ `_run_slot` sau POST 2xx) + `tests/test_progress_tracker.py`

**Pattern:** Khi một counter đổi **ý nghĩa** (đếm cái khác), test cũ phải được cập nhật theo — không phải revert code về hành vi cũ.

**Why:** Session khác trong workspace đã chuyển `update_simulated(1)` từ `main()` (đếm expression **đã generate**) sang `_run_slot` (đếm POST **thành công**), kèm comment tiếng Việt `KHOAN update progress.update_simulated() ở đây`. Ý nghĩa mới đúng hơn: một expression bị 429 từ chối thì **chưa từng được simulate**, nên không được tính vào nhãn `Simulated: N` của progress bar. Nhưng test cũ assert `simulated_count == 0` với comment "the tracker counts submissions, not generations" — test đang bảo vệ hành vi cũ. Cách xử lý đúng: cập nhật assert thành `== 1` kèm comment giải thích *tại sao* ngữ nghĩa mới đúng, thay vì sửa code để làm hài lòng một assert đã lỗi thời.

**Reusable in:** Bất kỳ khi nào một metric hiển thị (progress bar, metric log, bảng) đổi định nghĩa, test phải được sửa **cùng lúc** và phải ghi lại lý do trong comment — nếu không, comment của test sẽ thành mô tả sai về hệ thống.

**Sentiment:** 7 — dễ làm revert code để "test xanh" và kết quả là giữ một nhãn metric sai; sửa test kèm lý do là lựa chọn đúng nhưng cần nói rõ với người khác.

## 2026-11-08T09:25:00Z | code-technique | score: 8

**Where:** `main.py` — `_failed_checks()` (dòng ~1066) và `_check_alpha()` (dòng ~1009)

**Pattern:** Khi lọc trạng thái check của platform, **phải biết đủ các giá trị `result` thực tế** — `PASS`/`FAIL`/`WARNING`/`PENDING`/**`ERROR`** — chứ không chỉ `FAIL`.

**Why:** Nhánh `policy_drift` đã được trigger thật (alpha `npvlwKxM`, sharpe 3.31, HTTP 403). Body thật của 403 có shape `{"is":{"checks":[...]}}` với các `result` thực tế: `PASS`, `WARNING`, `PENDING`, **`ERROR`** — và **không có `FAIL` nào cả**. `_failed_checks` chỉ lấy `result == "FAIL"` ⇒ trả `[]` ⇒ trace ghi *"refused by check: không rõ"* và reason ghi *"Check bị FAIL: không rõ"*. Ba check thật sự chặn submit là `LOW_GLB_AMER_SHARPE`, `LOW_GLB_APAC_SHARPE`, `CLUSTER_TEST` — cả ba đều `ERROR` — **bị ẩn hoàn toàn**. Đây là "silent failure" theo nghĩa đen: outcome vẫn đúng, nhưng chẩn đoán bị bỏ trống.

Điểm quan trọng: `_check_alpha` dùng **cùng cách lọc `FAIL`**, nên check-step coi alpha này là `submittable=True` (vì không có `FAIL`) — dù 3 check `ERROR` đang ở trạng thái lỗi. Đó là hành vi **đúng theo tài liệu platform** (`how_to_use.py`: chỉ `FAIL` mới chặn submit) và là hành vi **cần giữ nguyên** — sửa nó sẽ đổi hành vi khoa học. Vấn đề chỉ nằm ở **phần chẩn đoán**: khi 403 xảy ra, phải báo cả các check `ERROR`/`WARNING`, không chỉ `FAIL`.

**Reusable in:** Bất kỳ tích hợp API nơi enum trạng thái có nhiều giá trị và logic phân nhánh chỉ xử lý một giá trị. Bài học chung: **đừng suy ra tập giá trị của enum từ logic đang viết** — hãy đọc body thật của API một lần và ghi lại.

**Sentiment:** 8 — bug không làm sai outcome, nhưng làm mất đúng thông tin mà người đọc báo cáo cần nhất (vì sao platform từ chối). Đáng chú ý: chính stress-test phase C đã làm lộ ra nó — nếu không chạy thật thì không ai biết `ERROR` tồn tại.

## 2026-11-08T09:55:00Z | code-technique | score: 7

**Where:** `main.py` — `_poll_simulation()` (dòng ~773) + `_run_poll()` (dòng ~1352)

**Pattern:** **Khi phân biệt "run bị treo" với "run chậm", đừng chỉ nhìn trace** — hãy nhìn **mốc thời gian ghi ra disk của pipeline** (file JSON trong `results/alphas/`) và **trạng thái thread** (`/proc/<pid>/task/*/wchan`).

**Why:** Trace của run 5 đứng yên 7 phút (15:18:33 → 15:25:33) với một dòng `[POST] original -> HTTP 201` chưa có `[POLL]` tương ứng. Trông như deadlock — đặc biệt vì `main.py` vừa được thêm vòng refill backpressure (`while dispatcher.pending_count() >= dispatcher.slots: time.sleep(0.05)`), và đúng một thread nằm ở `hrtimer_nanosleep` ⇒ rất dễ nghi ngờ deadlock ở vòng đó. Kiểm tra `results/alphas/` mới cho thấy file `88RZ78Pv.json` **mới được ghi lúc 15:26** ⇒ run **không treo**, chỉ là platform xếp hàng simulation lâu. Các thread còn lại ở `futex_do_wait` là chờ việc, bình thường.

Bài học: `Retry-After` của BRAIN được tính từ **độ sâu hàng đợi phía server**, nên có thể lên tới nhiều phút. Trace chỉ ghi `[POLL] done` **khi simulation kết thúc**, nên một simulation còn chạy sẽ để lại một "khoảng trống" dài trong trace — **đó không phải lỗi**.

**Reusable in:** Mọi pipeline có bước chờ server-side (`Retry-After`, long-poll, webhook). Dấu hiệu phân biệt: **file đầu ra có mốc thời gian mới** ⇒ tiến trình vẫn chạy; **không file nào mới + tất cả thread đều `futex_do_wait`** ⇒ mới thực sự treo.

**Sentiment:** 7 — suýt kết luận deadlock và báo động sai; đã tự kiểm chứng bằng mốc thời gian ghi file thay vì tin dấu hiệu "trace đứng yên".

## 2026-11-08T11:03:46Z | code-technique | score: 7

**Where:** main.py `_fetch_alpha`, `_run_slot` except-branch, `_save_failure(alpha_id=...)`

**Pattern:** Retry GET /alphas/{id} on Retry-After or empty body; keep the known alpha_id when failing after the poll.

**Why:** Reverse alpha ZYQ9mWq1 (sharpe 1.02 on the platform) was written to failed_submit.csv with alpha_id=None because `r.json()` raised JSONDecodeError right after the poll returned COMPLETE. The exception handler dropped the alpha_id and labelled a system error as `simulation_error`. Raw response of the failing GET was never captured, so the empty-body cause is inferred, not observed.

**Reusable in:** any GET that follows a COMPLETE poll (_check_submission, _submit_alpha).

**Sentiment:** 7 — prevented a good alpha from being filed as failed; not verified online.

## 2026-11-08T14:46:24Z | code-technique | score: 7

**Where:** main.py → Functions/{submit_config, session_guard, submit_quota, simulation_registry, brain_api, result_store, display, submit_dispatcher}.py

**Pattern:** Tách main.py theo concept, mỗi concept một class; hằng số đọc lúc gọi qua `cfg.NAME`.

**Why:** main.py đã 2132 dòng, vượt ngưỡng "few hundred lines" của rule 11-main-py-style. `cfg.NAME` thay vì `from ... import NAME` là điều kiện để test monkeypatch được một giá trị và mọi nơi thấy cùng giá trị đó (trước đây test patch `main.SUBMIT_RETRY_WAIT_SECONDS`, sau refactor phải patch `Functions.submit_config`).

**Reusable in:** mọi lần tách một file lớn của dự án này.

**Sentiment:** 7 — cấu trúc mới là reviewable, nhưng chưa chạy online.

## 2026-11-08T15:20:42Z | code-technique | score: 7

**Where:** `Functions/catalog/cache.py:49`, `Functions/catalog/data.py:48`, `Functions/auth/login.py:40`, `Functions/submit/config.py:68`

**Pattern:** Bẫy độ sâu `Path(__file__)` khi chuyển module thành sub-package.

**Why:** Các file nằm ở `Functions/*.py` (depth 2) dùng `Path(__file__).parent.parent` để trỏ về repo root. Sau khi xuống một tầng thành `Functions/<subpkg>/*.py` (depth 3), `parent.parent` trỏ vào `Functions/` — tức là `CACHE_DIR` thành `Functions/cache`, `SCOPES_PATH` thành `Functions/config/scopes.yaml`, `RESULTS_DIR` thành `Functions/results`. Lỗi này **âm thầm**: file đọc/ghi sai chỗ nhưng không raise, nên chỉ lộ ra khi cache rỗng hoặc kết quả không xuất hiện. Sửa bằng `Path(__file__).resolve().parents[2]` — `resolve()` cần thiết vì `parents` đếm theo chuỗi symlink chưa resolve.

**Reusable in:** mọi lần đổi độ sâu thư mục của một module; đặc biệt các module có path tới repo root (`cache/`, `results/`, `config/`, `.brain/`).

**Sentiment:** 7 — reviewer sẽ hỏi "sao không giữ `parent.parent`"; lỗi âm thầm này đã làm hỏng 4 đường dẫn runtime.

## 2026-11-08T16:05:30Z | code-technique | score: 8

**Where:** `Functions/constants.py`, `Functions/{auth,catalog,generation,submit}/*.py`

**Pattern:** Gom hằng số bằng AST, không bằng regex — `ast.Name` trong `Load` context mới là "tham chiếu code", nên tên nằm trong string/docstring không bị đụng.

**Why:** Lần đầu dùng `re.sub(r"(?<![\w.\"'])NAME\b", "const.NAME", text)` đã phá 3 thứ: (1) dòng định nghĩa `NAME = ...` bị đổi thành `const.NAME = ...` (SyntaxError); (2) comment/docstring trong code bị đổi; (3) tên trong chuỗi (prompt LLM, regex) bị đổi. Cách đúng: `ast.parse` → duyệt `tree.body` tìm `Assign`/`AnnAssign` module-level với `target.id.isupper()` → cắt khối (kèm comment ngay phía trên) → `ast.walk` tìm `ast.Name` với `ctx=ast.Load` để biết chính xác vị trí byte-offset cần thay. Một lỗi khác: giới hạn khối bắt đầu bằng `i = start - 1` rồi lùi thêm 1 dòng → nuốt dòng `}` của khối trước, sinh `}` thừa. Phải là `i = start` rồi lùi khi dòng trước là comment.

**Reusable in:** mọi lần "gom hằng số về một file" hoặc "đổi tên một symbol ở quy mô repo" — đặc biệt khi tên xuất hiện trong cả code lẫn chuỗi.

**Sentiment:** 8 — reviewer sẽ hỏi "sao không dùng find-and-replace thường"; câu trả lời nằm ở ba lỗi regex đã gây ra.

## 2026-11-08T16:12:42Z | code-technique | score: 6

**Where:** `main.py` — khối `_display_*` (dòng ~93–200) và khối logic (dòng ~205–360)

**Pattern:** Tách "in ra terminal" khỏi "tính toán" bằng cách trả về giá trị thay vì in, và để `main()` chỉ gọi lại.

**Why:** `main()` cũ dài 270 dòng, xen kẽ `print` với fetch/draw/dispatch, nên đọc một luồng thì phải lọc qua ~15 lệnh `print`. Mẫu: hàm logic (`_load_operators`, `_draw_scope`, `_soonest_cache_expiry`) **trả về dữ liệu** (`("loaded"/"written"/"missing")`, dict scope, tuple `(left, key)`), còn hàm display (`_display_operators_loaded`, `_display_cache_expiry`) chỉ nhận dữ liệu đó và in. Nhờ vậy hàm logic test được độc lập, không cần capture stdout.

**Reusable in:** mọi entrypoint script dài (>200 dòng) trong dự án; đặc biệt `main.py` nếu sau này có thêm chế độ chạy song song.

**Sentiment:** 6 — mẫu quen thuộc nhưng tách "logic trả về / display in" là bước đi đáng ghi.

## 2026-11-08T16:18:18Z | code-technique | score: 5

**Where:** `main.py` — `class RunDisplay` (dòng ~92–215)

**Pattern:** Gom nhóm hàm "chỉ in" thành class với `@staticmethod`, gọi `RunDisplay.xxx(...)` — namespace thay vì tiền tố `_display_` trong tên hàm.

**Why:** 14 hàm `_display_*` rải rác ở module level làm file rốt; tiền tố `_display_` đã đóng vai trò namespace nhưng vẫn phải gõ dài ở mọi call site. Class với staticmethod gom đúng nhóm và rút tên call site xuống `RunDisplay.mode()`. Dùng `@staticmethod` vì các hàm không giữ state — biến thành method thường sẽ thêm `self` không dùng.

**Reusable in:** mọi script có nhóm hàm output; đặc biệt khi nhóm đó lớn (>5 hàm) và cần gọi từ nhiều nơi.

**Sentiment:** 5 — breadcrumb thủ tục.

## 2026-11-08T16:20:59Z | code-technique | score: 5

**Where:** `main.py` — `class RunLogic` (dòng ~236–455)

**Pattern:** Đối xứng với `RunDisplay`: `RunLogic` = các hàm tính toán (không in), `RunDisplay` = các hàm in (không tính), `main()` = điều phối.

**Why:** Sau khi gom display vào class, phần còn lại của `main.py` vẫn là 10 hàm module-level trải dọc file, xen với class. Gom vào `RunLogic` cho file có cấu trúc: knobs → `RunDisplay` → `RunLogic` → `main()`. `RunLogic.generate_alphas` gọi `RunDisplay.*` — phụ thuộc một chiều, không vòng.

**Reusable in:** mọi entrypoint script có nhiều bước; mẫu "class hàm tĩnh + một hàm điều phối" đọc theo thứ tự trên xuống.

**Sentiment:** 5 — breadcrumb thủ tục.

## 2026-11-08T16:26:10Z | code-technique | score: 5

**Where:** `main.py` — dict `config` ở đầu `main()` (dòng ~400–455)

**Pattern: chuyển knob module-level thành dict cục bộ, truyền tường minh xuống hàm cần dùng.

**Why:** Knob của một lần chạy không còn là hằng số của module nữa — nó là *đầu vào* của một lần chạy. Đặt vào dict cục bộ giữ đúng tính chất "cấu hình runtime": không ai ngoài `main()` thấy được, không thể bị đổi bởi module khác. Hệ quả bắt buộc: hàm nào cần knob thì phải nhận nó qua tham số (`mode(login_allow)`, `draw_scope(builder, region_codes)`, `generate_alphas(..., field_counts, alpha_count, workers)`), thay vì đọc global — đây là điểm làm API của các hàm này trở nên rõ ràng hơn trước đây.

**Reusable in:** mọi script có tập tham số chạy (knob) và entrypoint duy nhất; đặc biệt khi muốn chạy nhiều cấu hình trong cùng một process.

**Sentiment:** 5 — breadcrumb thủ tục.

## 2026-11-08T17:18:31Z | code-technique | score: 7

**Where:** `test_email.py`

**Pattern: `use_tls` vs `start_tls` phải chọn theo port, không phải theo thói quen.

**Why:** `aiosmtplib` có 2 chế độ mã hoá **loại trừ lẫn nhau**: `use_tls=True` = implicit TLS (SSL ngay từ byte đầu, port 465), `start_tls=True` = nâng cấp sau EHLO (port 587). Set sai sẽ ra `ConnectionError` hoặc handshake lỗi. Port 465 + `start_tls=True` → server chờ STARTTLS trên kênh đã bọc TLS → treo. Port 587 + `use_tls=True` → tài liệu nói rõ "typically result in a connection error". Quy tắc dùng trong script: `use_tls = (port == 465)`, `start_tls = None if use_tls else True` — `None` nghĩa là "tự nâng cấp nếu server quảng bá", an toàn cho cả hai loại server.

**Reusable in:** mọi chỗ gửi mail trong dự án (`Functions/notify/mailer.py` sẽ dùng lại đúng quy tắc này); đặc biệt khi cấu hình SMTP đổi theo provider.

**Sentiment:** 7 — lỗi dễ gặp, reviewer sẽ hỏi "tại sao phải rẽ nhánh theo port".

## 2026-11-08T18:10:26Z | code-technique | score: 8

**Where:** `Functions/generation/llm/builder.py:98,183` (và bản cũ `Functions/LLM_Explain/builder.py:147,232` đã bị xoá)

**Pattern:** Đổi tên/thu dọn hằng module trong refactor phải cập nhật **mọi** nơi tham chiếu, kể cả nơi chỉ dùng qua `module.NAME` gián tiếp.

**Why:** `RESERVED` sống trong `readable.py` ở commit `6331e89`. Commit `10a9392` ("big refactor") chuyển nó sang `Functions/constants.py` và sửa `readable.py` thành `const.RESERVED`, nhưng `builder.py` vẫn gọi `readable.RESERVED` — chạy đến lúc sinh alpha đầu tiên mới lộ (`ReadableAlphaBuilder.explain` → dòng 98). `readable.py` bản thân đã tự tham chiếu `const.RESERVED` nên không ai thấy. 73 test hiện có không test `ReadableAlphaBuilder.explain()` nên suite vẫn xanh. Bài học: sau khi di dời một hằng sang module khác, grep toàn repo theo tên cũ (`readable.RESERVED`), không chỉ file vừa sửa.

**Reusable in:** mọi lần tách package / đổi tên module trong `Functions/`; đặc biệt các hằng dùng chéo nhiều sub-package (`RESERVED`, `PREFIX_OPS`, `INFIX_BP` từng nằm trong `readable.py`).

**Sentiment:** 8 — chặn cả pipeline online; reviewer sẽ hỏi "làm sao 73 test xanh mà code chết".

## 2026-11-08T18:16:22Z | code-technique | score: 9

**Where:** `Functions/generation/llm/builder.py:98,183`

**Pattern:** Chuyển hằng số sang module khác bằng AST rewrite có một lỗ hổng cụ thể: **tham chiếu dạng attribute qua module** (`readable.RESERVED`) không phải `ast.Name` nên rewriter không đụng tới; nó chỉ thay `ast.Name` ở `Load` context.

**Why:** `RESERVED` sống trong `readable.py`, được `builder.py` dùng bằng `readable.RESERVED` (import `from . import readable`, không `from .readable import RESERVED`). Khi `RESERVED` chuyển vào `constants.py`, `readable.py` đổi sang `const.RESERVED` nhưng **hai chỗ trong `builder.py` bị bỏ sót** ⇒ `AttributeError` lúc runtime, không phải lúc import ⇒ **73/73 pytest vẫn pass** (không test nào chạy tới nhánh đó) và chỉ lộ ra khi chạy offline thật.

**Bài học (2 tầng):**
1. Khi gom hằng số, phải soát **cả** `mod.NAME` với `NAME` nằm ở module khác — regex/ast trên `Name` bỏ sót nhánh này. Trước khi chuyển, grep `NAME` trong file đích để biết hằng số đó còn được dùng qua attribute ở đâu.
2. `AttributeError` kiểu "module X has no attribute Y" là **thuộc loại chỉ lộ ra lúc chạy**. Test import không đủ; phải có một lượt chạy end-to-end offline.

**Reusable in:** mọi lần refactor "gom hằng số vào một file" hoặc "đổi tên symbol ở quy mô repo", đặc biệt khi hằng số được dùng chéo module bằng `module.NAME`.

**Sentiment:** 9 — lỗi chặn toàn bộ pipeline sinh alpha mà test suite không bắt được; mẫu lỗi tái sử dụng được.

## 2026-11-08T18:34:58Z | code-technique | score: 9

**Where:** harness `/tmp/diff_harness.py` (offline), `/tmp/diff_harness_online.py` (online), `/tmp/diff_branches.py` (branch matrix), `/tmp/const_equiv.py` (hằng số)

**Pattern:** **Differential test bằng 2 cây git** để chứng minh refactor không đổi behavior — dựng cây cũ (`git archive <commit>`) và cây mới, chạy cùng một `main()` với 3 nguồn phi tính định đã thay, rồi diff stdout + payload byte-for-byte.

**Why:** Đọc code không chứng minh "không đổi behavior" — chỉ đối chiếu *thứ tự statement* mới chứng minh được. Ba thay thế phi tính định đủ để so sánh:
1. **LLM** → stub `ChatOllama` luôn raise ⇒ cả 2 cây rơi vào nhánh fallback tất định, không có text model nào lọt vào diff.
2. **`os.urandom`** → counter tăng dần ⇒ mọi seed mà pipeline rút ra (`IntegerSampler.sample`, `sample_field_ids`) giống nhau giữa 2 cây.
3. **`ProcessPoolExecutor`** → pool inline + `as_completed` trả về list ⇒ worker chạy trong process chính nên pin (1) và (2) có hiệu lực, và thứ tự in ổn định.

**Bẫy phát hiện được:** `as_completed` duyệt futures theo thứ tự **set** ⇒ thứ tự in alpha là ngẫu nhiên giữa 2 lần chạy *cùng một cây*. Không phải hồi quy refactor, nhưng nếu so trực tiếp sẽ báo "khác" giả. Phải sort tập alpha trước khi kết luận.

**Reusable in:** mọi refactor hình thức trong dự án này (gom hàm, tách class, gom hằng số, đổi tên module) — đặc biệt khi có randomness, LLM, process pool hay thread; cùng kỹ thuật này dùng để so 2 phiên bản của một hằng số (`/tmp/const_equiv.py` đọc AST cả 2 bên, so giá trị literal).

**Sentiment:** 9 — mẫu kiểm chứng tái sử dụng được cho mọi refactor sau này; reviewer sẽ hỏi "bằng chứng nào cho claim không đổi behavior".

## 2026-11-08T18:44:24Z | code-technique | score: 9

**Where:** `tests/` (73 test), `Functions/generation/llm/builder.py:98,183`

**Pattern:** **Mutation test bằng tay để đo độ nhạy của test suite** — cố tình đưa lại bug đã biết vào code rồi xem test có đỏ không.

**Why:** 73/73 PASSED là thông tin không có nghĩa nếu không biết suite có bắt được lỗi thật hay không. Lần này đã đo: revert `const.RESERVED` → `readable.RESERVED` (bug `AttributeError` chặn **mọi** lần sinh alpha, từng lọt qua 73 test) → suite **vẫn xanh hoàn toàn**. Kết luận: suite hiện tại bảo vệ `Functions/display`, `Functions/submit`, `Functions/constants` (77–100%) nhưng **không bảo vệ** `main.py` (0%), `Functions/generation/**` (0%) và `Functions/catalog/**` (0%).

**Reusable in:** mỗi lần thêm test mới, chạy mutation check trên nhánh vừa thêm; và mỗi lần refactor, hỏi "test nào đỏ nếu hành vi này đổi?" — test chỉ chứng minh điều gì đó **khi nó đỏ được**.

**Sentiment:** 9 — biến "73/73 pass" từ tín hiệu an toàn giả thành số đo có nghĩa; đồng thời chỉ ra gap thật trong test suite.

## 2026-11-08T19:49:33Z | code-technique | score: 9

**Where:** `tests/test_main_display.py`, `tests/test_main_logic.py`, `tests/test_main_run.py`, `main.py:398` (`def main(overrides=None)`)

**Pattern:** **Mutation sweep có script** — `sed` từng dòng/điều kiện của file cần bảo vệ, chạy suite, ghi lại mutation nào sống sót. Chỉ con số "test pass" không nói được suite có bảo vệ hay không.

**Why:** 22 mutation trên `main.py` (xoá từng dòng `print`, đảo từng `if` quyết định) cho tỉ lệ bắt 22/22. Lần đầu chỉ 20/22 — 2 survivor **lộ ra gap thật**: không test nào kiểm tra alpha có thực sự được đưa vào dispatcher (chỉ kiểm tra nó được *in* ra), và không test nào kiểm tra nhánh `source == "written"` (bảng operator vừa fetch). Cả hai đều là hành vi quan trọng: in mà không submit thì run online vô nghĩa.

**Bài học về testability:** gom knob vào **dict cục bộ** trong `main()` làm mất khả năng lái nhánh từ test — `main.LOGIN_ALLOW` (module-level) patch được, `config["LOGIN_ALLOW"]` (local) thì không. Cách sửa tối thiểu: `def main(overrides=None)` + `config.update(overrides)`, 2 dòng, không thêm abstraction nào.

**Reusable in:** mọi lần thêm test cho một file quan trọng — chạy mutation sweep trước khi tự nhận "đã test đủ"; đặc biệt cho code có nhiều nhánh `if` quyết định hành vi (dispatch, submit, skip). Mẫu "assert hành vi chứ không assert text" cũng vậy: `dispatcher.items` mạnh hơn `assert "[1] N=2" in text`.

**Sentiment:** 9 — biến "tôi đã viết test" thành "tôi đã đo được test này bảo vệ cái gì"; 2 survivor đầu tiên đã tìm ra gap thật.

## 2026-11-09T16:06:54Z | code-technique | score: 7

**Where:** `Functions/submit/brain_api.py::check_submission`

**Pattern:** Retry có điều kiện theo **tín hiệu của platform** (header `Retry-After` + body rỗng), không theo số lần cố định.

**Why:** `GET /alphas/{id}/check` của BRAIN trả HTTP 200 với **body rỗng** (`Content-Length: 0`) và header `Retry-After: 1` khi các check cần backtest (PROD_CORRELATION, SELF_CORRELATION) chưa tính xong. Body đầy đủ đến vài giây sau. Code cũ gọi `r.json()` ngay → `JSONDecodeError` → alpha **đã đo xong** bị ghi vào CSV với cột metrics rỗng (mất sharpe +1.70 của alpha tốt nhất run).

**Reusable in:** mọi endpoint của BRAIN có thể trả body rỗng khi kết quả chưa sẵn sàng. Reference (`ace_lib.get_check_submission`) dùng đúng pattern này: vòng `while True`, `if "retry-after" in result.headers: time.sleep(...)` — nhưng **không có giới hạn**, nên phải thêm `SUBMIT_CHECK_RETRY_ATTEMPTS` để không treo slot vô hạn.

**Bài học:** `r.json()` trên body có thể rỗng phải được bảo vệ bằng `r.text.strip()` trước, và phải phân biệt 3 trạng thái: *chưa có verdict* (retry) ≠ *verdict là fail* ≠ *endpoint chết* (system error). Gộp 3 cái này về một nhánh `except` là lỗi phân loại — nó biến alpha tốt thành alpha không có số.

## 2026-11-09T18:00:57Z | code-technique | score: 7

**Where:** `Functions/submit/result_store.py::_one_line`, `Functions/submit/result_store.py::ResultStore.save_results`

**Pattern:** Ép **mọi giá trị chuỗi** của một dòng CSV về một dòng vật lý tại đúng chỗ dòng được dựng (`row = {k: _one_line(v) for k, v in row.items()}`), thay vì xử lý từng field.

**Why:** CSV là định dạng **theo dòng**. Một field có newline làm record tràn nhiều dòng, và mọi đọc theo dòng (grep, awk, `cut -d,`, diff, `wc -l`) đếm sai. Bản readable của alpha và body lỗi HTTP đều mang newline theo bản chất, nên đây không phải trường hợp hiếm mà là điều kiện thường trực. Ép ở tầng lưu thay vì ở từng call site: 5 file CSV dùng chung một writer, nên một chỗ sửa là đủ.

**Bài học:** Khi ghi CSV bằng `csv.DictWriter`, **quoted field có newline vẫn hợp lệ theo RFC 4180** — `pandas` và `Excel` đọc đúng. Nhưng "hợp lệ" ≠ "dùng được": file vẫn phá mọi công cụ đọc theo dòng, và người đọc bằng mắt thấy 1 record chiếm 29 dòng. Nếu mục tiêu là CSV **đọc được bằng `grep`/`awk`/diff** thì phải ép một dòng; nếu mục tiêu là round-trip byte-exact thì đừng ép.

**Reusable in:** mọi writer CSV mà nội dung do LLM sinh (comment, mô tả, body lỗi), và mọi file log định dạng dòng mà người khác sẽ `grep` theo.

## 2026-11-10T17:07:39Z | code-technique | score: 8

**Where:** `main.py::build_notify`, `main.py::LoginTracker`, `tests/test_main_run.py:207,224`

**Pattern:** Khi một lớp test đang patch **module-global của module sản phẩm** (ở đây `monkeypatch.setattr(main, "BrainLogin", ...)` và `monkeypatch.setattr(main, "SessionGuard", ...)`), thì lớp mới **không được subclass** lớp bị patch — phải dùng **composition**, và phải tra cứu tên ở **module-global lúc chạy** (không gắn cứng lúc import).

**Why:** `class LoginTracker(BrainLogin)` gắn `BrainLogin` vào `__bases__` **lúc import module**. `monkeypatch.setattr(main, "BrainLogin", lambda: login)` chỉ đổi **attribute** của module `main`, không đổi `__bases__` ⇒ `main()` vẫn dựng login thật ⇒ **test gọi mạng thật** (và với `LoginTracker` còn ghi file log thật). Tương tự, `SessionGuard` phải được đọc ở thời điểm gọi thay vì gắn cứng.

**Bài học:** "Subclass để override" và "monkeypatch một class ở module level" là hai thứ **không tương thích**. Nguyên tắc chung: **mọi seam mà test đang patch phải được tra cứu muộn** (late binding). Nếu không tra cứu muộn, test không chỉ fail — nó **chạy sai đường** (network, disk, SMTP) và fail muộn, hoặc tệ hơn là pass giả.

**Reusable in:** mọi lần thêm một lớp bọc (decorator/proxy/adapter) quanh một dependency mà test đang stub — luôn hỏi "test này stub cái gì, và tên đó được tra cứu ở đâu?".

## 2026-11-10T17:07:39Z | code-technique | score: 7

**Where:** `main.py::RunLogic.enqueue_alpha`, `main.py::RunLogic.generate_alphas`

**Pattern:** Thêm tham số mới vào hàm đã có test ⇒ **tham số có default `None` ở cuối danh sách**, và dùng `None` làm cờ "tính năng tắt" ⇒ lời gọi cũ không đổi hành vi.

**Why:** `tests/test_main_logic.py` gọi `RunLogic.enqueue_alpha(dispatcher, profile, expr, payload, None, None)` — **6 tham số vị trí**. Thêm `run_state` bắt buộc (không default) sẽ làm `TypeError` ngay, và để sửa phải đụng file test cũ ⇒ vi phạm ràng buộc "không sửa test cũ".

**Bài học:** "không sửa test cũ" là ràng buộc **thiết kế API**, không phải ràng buộc hành vi. API mới phải **tương thích nguồn** (source-compatible) với lời gọi cũ: tham số mới luôn có default, và default phải là giá trị "tính năng tắt" để hành vi cũ được giữ nguyên tuyệt đối.

**Reusable in:** mọi lần mở rộng hàm/classmethod trong project này — `RunDisplay.*` và `RunLogic.*` đều được test gọi trực tiếp với số tham số cố định.

## 2026-11-10T18:22:03Z | code-technique | score: 8

**Where:** `main.py::BudgetedSessionGuard.refresh`, `main.py::BudgetedSessionGuard.request`

**Pattern:** Khi gỡ trần "1 lần re-login/run" của `SessionGuard`, **phải giữ nguyên nghĩa của tham số `observed_count`**: nó là số refresh mà caller đã *thấy* trước khi gửi request, và `refresh_count > observed_count` nghĩa là "session đã bị thay, đừng login lần nữa". Reset `relogin_used = False` sau mỗi vòng thành công ⇒ caller gọi `refresh()` **không truyền** `observed_count` sẽ luôn thấy `refresh_count > 0` ⇒ **vòng thứ hai trở đi không login nữa** ⇒ trần "1 re-login/run" quay lại, chỉ khác chỗ.

**Why:** Test T13 (session chết 3 lần liên tiếp → 3 lần refresh) là bằng chứng cho việc gỡ trần. Viết `guard.refresh()` trong test mà không truyền count đã khiến `refresh_count == 1` thay vì 3 — đúng cái lỗi mà trần cũ gây ra, chỉ là do caller sai, không phải do guard.

**Bài học:** Khi lift một giới hạn của code cũ, **giữ nguyên hợp đồng của tham số** của nó. `SessionGuard.refresh(observed_count=0)` có mặc định `0` nghĩa là "tôi chưa thấy refresh nào" ⇒ mặc định này **chỉ đúng cho lần gọi đầu**. Lần thứ hai phải truyền `guard.refresh_count` (đúng như `request()` làm: đọc `observed = self.refresh_count` dưới lock rồi truyền vào).

**Reusable in:** mọi lần subclass một lớp có cờ "đã dùng" và muốn cho phép dùng lại nhiều lần — cờ phải được **reset kèm một tín hiệu thời gian/thứ tự** để caller cũ vẫn phân biệt được "vòng cũ" với "vòng mới".

## 2026-11-10T18:22:03Z | code-technique | score: 7

**Where:** `main.py::Mailer.start`, `main.py::Mailer.stop`

**Pattern:** Thread có event loop riêng được dựng **dưới một `threading.Lock`**, và loop được publish vào `self._loop` **từ trong thread** (qua holder dict) chỉ sau khi thread đã bắt đầu — không publish trước rồi mới start.

**Why:** `Mailer.send_persona` có thể được gọi đồng thời từ nhiều thread (watcher + watchdog + summary). Không có lock, mỗi thread thấy `self._loop is None` và **tự dựng một loop riêng** ⇒ mỗi lần đó một thread tên `MailerLoop` ⇒ thread rò rỏ, không ai `join` được, và test "run không còn thread nào" đỏ. Lock + publish sau `start()` ⇒ chỉ một loop tồn tại.

**Bài học:** "lazy init một tài nguyên sở hữu thread" phải có lock, và phải có **đường kiểm tra lại** (nếu thread tạo ra bị chết giữa chừng thì phải dựng lại được, không phải trả về một loop đã chết).

**Reusable in:** `Mailer`, và bất kỳ lớp nào có `start()`/`stop()` kiểu "pool 1 thread + 1 event loop".

## 2026-11-11T12:31:28Z | code-technique | score: 7

**Where:** `main.py::_session_rows`, `main.py::_created_at_key`

**Pattern:** Lọc và sắp xếp dòng CSV theo thời gian phải **parse ISO string thành `datetime`**, không so sánh chuỗi — và tie-break bằng một cột thời gian thứ hai (`alpha_created_at`) trước khi xuống tới khoá chuỗi (`alpha_id`).

**Why:** Sau khi chuyển timestamp của project sang UTC+7, file kết quả chứa **hai múi giờ**: dòng của run cũ ghi `+00:00`, dòng của run mới ghi `+07:00`. So sánh chuỗi cho kết quả sai: `"2026-11-10T20:00:00+00:00"` > `"2026-11-11T03:00:00+07:00"` theo chuỗi, dù hai thời điểm đó **bằng nhau**. `datetime.fromisoformat` giữ offset nên so sánh là so sánh thời điểm thật. Ngoài ra timestamp chỉ có giây và có 3 slot POST song song ⇒ cần tie-break, nếu không `stt` sẽ gán ngẫu nhiên giữa các alpha có cùng giây.

**Reusable in:** mọi lần đọc file do project tự ghi mà có thể chứa dữ liệu của nhiều phiên bản format (đổi timezone, đổi tên cột). Đặc biệt là các file **append** (`success_submit.csv`…) — chúng tích luỹ mọi run, nên format cũ và mới cùng nằm trong một file.

**Sentiment:** 7 — lỗi âm thầm (sort sai thứ tự) trong file kết quả là thứ reviewer không phát hiện ngay nhưng làm hỏng mọi phân tích theo thứ tự.

## 2026-11-11T12:31:28Z.1 | code-technique | score: 6

**Where:** `main.py::Mailer.send_summary`, `main.py::Mailer._send`

**Pattern:** `EmailMessage.add_attachment` chỉ giả định **một** file; để đính kèm nhiều CSV, `send_summary` nhận `attachments: list[tuple[str, str]]` (tên file + nội dung text) và `_send` lặp `for filename, text in attachments: message.add_attachment(...)`. Vẫn chấp nhận một tuple đơn để không phá caller cũ.

**Why:** Mail tổng kết cần mang theo `session_alphas.csv` **và** một file cho mỗi nhánh outcome mà run thực sự đi qua. Một attachment duy nhất buộc phải gộp mọi thứ vào một file, mất ngữ nghĩa "nhánh nào của quyết định".

**Reusable in:** mọi báo cáo mail có nhiều file kèm theo; nhớ `add_attachment` giả định `maintype`/`subtype` — CSV là `text/csv`.

**Sentiment:** 6 — mẫu nhỏ nhưng lặp lại nhiều lần trong codebase.

## 2026-11-11T16:51:43Z | code-technique | score: 7

**Where:** `Functions/auth/login.py::start_session` (vòng poll `s.post(inquiry_url)`), `const.PERSONA_TIMEOUT_SECONDS`

**Pattern:** Link persona có **hai múi sống khác nhau**: API BRAIN (`POST /authentication/persona?inquiry=…` → `403 {"detail":"INQUIRY_INCOMPLETE"}`) và trang Persona (`worldquantbrain.withpersona.com/verify?inquiry-id=…`). Khi trang Persona báo *"Session expired — request a new link"* thì API BRAIN **vẫn** báo `INQUIRY_INCOMPLETE` ⇒ chỉ poll API không phát hiện được link đã chết, và code chờ tới hết 600 s rồi báo timeout.

**Why:** Chẩn đoán phải mở trang Persona trong browser và đọc tiêu đề lỗi; `curl` trên link trả 302 sang `withpersona.com/verify` nên phải theo redirect để thấy trạng thái. Một inquiry hỏng làm run treo trọn 10 phút rồi chết, mỗi vòng lặp tốn 1 lượt login trong ngân sách 25/ngày.

**Reusable in:** mọi luồng có link xác minh do bên thứ ba cấp (email, SMS, webhook). Nên coi "link còn sống" là trạng thái **hai phía**, và hạ ngưỡng chờ khi phát hiện phía UI báo hết hạn.

**Sentiment:** 7 — reviewer sẽ hỏi "vì sao 10 phút chờ rồi mới biết link chết", và đây là lo lắng thật về ngân sách login.

## 2026-11-12T15:39:32Z | code-technique | score: 8

**Where:** `Functions/submit/brain_api.py::BrainAPI.fetch_alpha`, `Functions/submit/dispatcher.py::SubmitDispatcher._process_completed`

**Pattern:** Kiểm tra **status code trước nội dung body** khi đọc JSON từ API, và retry theo `Retry-After` khi status không phải 2xx. Body rỗng hoặc body của lỗi (HTML, text) đều làm `r.json()` ném `Expecting value: line 1 column 1 (char 0)` — lỗi này **che mất** status code thật, nên người đọc không phân biệt được rate-limit với platform hỏng.

**Why:** Run online 2026-11-12 (`FIELD_COUNTS=(3,)`, 30 alpha) ghi 2 alpha vào `submitable.csv` với `outcome=submit_error` và lý do `Expecting value: line 1 column 1 (char 0)`, trong khi trace cho thấy alpha **đã** có `alpha_id` và `status=COMPLETE`. Hai alpha đó là **không đo được metrics** (chưa từng tới bước check), nhưng lại bị gán cùng outcome với "đã pass check rồi bị chặn lúc submit" — hai sự việc khác hẳn nhau về mặt khoa học.

**Reusable in:** mọi lần đọc JSON từ HTTP. Với BRAIN: `GET /alphas/{id}` trả 429 với `Retry-After` khi bị rate-limit (đã đo: `Retry-After: 3191`), 5xx khi server lỗi, 200 rỗng khi alpha còn đang được ghi. `fetch_alpha` cũ chỉ xử lý "body rỗng + Retry-After", còn 429 thì `break` ngay rồi `r.json()` raise.

**Sentiment:** 8 — lỗi âm thầm làm sai phân loại alpha trong file kết quả; reviewer sẽ hỏi "tại sao alpha không có sharpe".

## 2026-11-12T15:39:32Z.1 | code-technique | score: 7

**Where:** `Functions/submit/dispatcher.py` (except `MeasurementError`), `Functions/constants.py` (`OUTCOME_REASON`, `OUTCOME_CSV_PATH`)

**Pattern:** Tách **lỗi đo lường** (`measurement_error`) khỏi **lỗi submit** (`submit_error`) bằng exception type riêng (`MeasurementError`), thay vì gộp tất cả exception vào một nhánh. Outcome mới đi vào `submitable.csv` nhưng với `outcome` riêng, nên đọc file vẫn phân biệt được "chưa đo" với "đo rồi mà bị chặn".

**Why:** `submit_error` trong hệ thống cũ mang nghĩa "đã pass check, submit bị lỗi hệ thống ⇒ ngày mai submit lại". Alpha chưa đo được metrics thì **chưa từng được check** ⇒ ngày mai phải đo + check, không phải submit lại. Gộp chung làm sai hướng xử lý ngày mai.

**Reusable in:** mọi pipeline nhiều bước (measure → check → submit) có nhánh "bước trước thất bại" khác "bước sau thất bại".

## 2026-11-13T01:12:55Z | code-technique | score: 8

**Where:** `Functions/submit/brain_api.py::fetch_alpha`, `Functions/constants.py::SUBMIT_FETCH_MAX_WAIT_SECONDS`

**Pattern:** Trần (cap) cho `Retry-After` khi polling endpoint đọc metrics.

**Why:** Platform trả HTTP 429 kèm `Retry-After: 3191` (53 phút) cho `GET /alphas/{id}`. Client sleep thẳng số đó ⇒ một slot của dispatcher bị chiếm 53 phút, cả run đứng. Sửa: `wait = min(wait, SUBMIT_FETCH_MAX_WAIT_SECONDS=60)`. Retry-After vẫn được tôn trọng nếu ≤ 60s (đủ để platform ghi alpha xong).

**Reusable in:** mọi HTTP client có vòng retry dựa trên `Retry-After` — luôn có trần, vì header do server kiểm soát, không phải do mình.

**Sentiment:** 8 — reviewer sẽ hỏi "tại sao không sleep đúng Retry-After?"; đây là câu trả lời đo được trên platform thật.

## 2026-11-13T01:12:55Z | code-technique | score: 7

**Where:** `Functions/submit/dispatcher.py::_attach_description`, `Functions/submit/brain_api.py::patch_description`

**Pattern:** Gắn description vào alpha NGAY SAU khi biết alpha được giữ lại, và đồng bộ ngược description vào `metrics["raw"]` để snapshot local khớp platform.

**Why:** Measurement được lấy TRƯỚC PATCH ⇒ snapshot `results/alphas/*.json` ghi `description: ""` trong khi platform có text ⇒ hai nguồn mâu thuẫn. Fix: `raw.setdefault("regular", {})["description"] = description`. Ngoài ra `patch_description` không kiểm tra status ⇒ PATCH bị từ chối (400/429) im lặng; giờ trace `[PATCH] ... -> HTTP <code>`.

**Reusable in:** bất kỳ pipeline nào ghi snapshot local từ dữ liệu đọc trước khi ghi (write) lên remote.

**Sentiment:** 7 — chống mâu thuẫn local/remote, nhưng đã có ở dạng file test mô tả sẵn.

## 2026-11-13T09:56:28Z | code-technique | score: 9

**Where:** `Functions/auth/login.py::start_session`, `Functions/constants.py::PERSONA_TIMEOUT_SECONDS`

**Pattern:** Link persona có **hai vòng đời khác nhau**: inquiry của API BRAIN và trang Persona. TTL nằm ở trang Persona (~3-4 phút), API BRAIN vẫn trả `INQUIRY_INCOMPLETE` cho một link đã chết ⇒ **poll API không phát hiện được link chết**.

**Why:** Code cũ poll `POST /authentication/persona?inquiry=…` trong 600 s rồi báo timeout. Nhưng link đã chết từ phút thứ 4 ⇒ 9 phút chờ vô nghĩa, rồi mất 1 lượt login/ngày (giới hạn 25) mà không có cơ hội xác minh. Đây là nguyên nhân gốc của **cả 3** lần "persona hết hạn" trong các run 11-11, 11-13.

**Reusable in:** mọi flow xác thực hai bước có link có TTL phía server (magic link, OTP, e-mail verification): thời sống của link phải lấy từ phía phát, không đo bằng phản hồi của API kiểm tra.

**Sentiment:** 9 — reviewer sẽ hỏi "tại sao 600 s?"; câu trả lời nằm ở hành vi thật của Persona.

## 2026-11-13T09:56:28Z | code-technique | score: 8

**Where:** `Functions/auth/login.py::check_login`

**Pattern:** Phải đo **hình thức** phản hồi của endpoint, không chỉ mã lỗi: `GET /authentication` trả **204 No Content** (body rỗng) khi token còn sống, chứ không phải 200 + `{"token": {"expiry": …}}`.

**Why:** `check_login` đọc `["token"]["expiry"]` và nuốt exception ⇒ 204 ⇒ trả 0 ⇒ cả `SessionWatchdog` lẫn `get_session` nghĩ session đã chết. Watchdog renew mỗi 120 s ⇒ mỗi lần tốn 1 lượt login ⇒ hết 15 lượt/ngày trong ~30 phút. `ace_lib.check_session_timeout` (reference) **cũng** trả 0 khi có exception — reference chỉ "đúng" vì không có watchdog.

**Reusable in:** mọi health-check dựa trên body JSON: 204 là "sống" chứ không phải "lỗi"; phải kiểm tra status **trước** khi parse body.

**Sentiment:** 8 — âm thầm, không crash, chỉ lộ ra qua số liệu login.

## 2026-11-13T10:21:41Z | code-technique | score: 7

**Where:** `main.py::RunDisplay.run_summary`

**Pattern:** Nhận diện dòng CSV bị cắt bằng **cái tên outcome hợp lệ**, không phải bằng "thiếu outcome".

**Why:** Một dòng bị ghi dở có thể còn giữ *tiền đoạn* của tên outcome (`subm` thay vì `submitted`). Kiểm tra `if not outcome` cho qua dòng đó ⇒ nó bị đếm như một verdict riêng ("alphas processed" sai). Cách đúng: `outcome not in const.OUTCOME_CSV_PATH` — mọi outcome mà run có thể ghi đều là key của bảng này, nên một tiền đoạn không thể là outcome hợp lệ.

**Reusable in:** mọi bộ đọc CSV kết quả (`success_submit.csv`, `submitable.csv`, …) và mọi parser log append-only: hãy kiểm tra giá trị thuộc tập hợp hợp lệ, đừng chỉ kiểm tra "có rỗng không".

**Sentiment:** 7 — non-obvious; reviewer sẽ hỏi vì sao không dùng `if not outcome`.

## 2026-11-13T10:21:41Z | code-technique | score: 7

**Where:** `Functions/testing/mock_brain.py`, `tests/test_submit_smoke.py`

**Pattern:** Plan mode `never_verdict` để test đường "platform nhận submit nhưng không bao giờ trả verdict".

**Why:** `submit_alpha` trước đây có `while True` — chỉ có thể chứng minh là có deadline bằng cách cho mock trả 503 vô hạn rồi khẳng định run kết thúc và alpha bị ghi là `submit_error` (không phải `submitted`, vì timeout không phải xác nhận thành công ⇒ **không tiêu quota**).

**Reusable in:** mọi vòng poll có deadline: luôn có một plan "không bao giờ trả lời" để test deadline thay vì đo bằng mắt.

**Sentiment:** 7 — tái dùng được cho mọi poll loop.

## 2026-11-13T10:21:41Z.1 | code-technique | score: 6

**Where:** `Functions/auth/login.py::check_login` — **cảnh báo đính chính** cho entry 09:56 cùng file.

**Pattern:** Đo lại trước khi sửa: phép đo thứ hai bác bỏ giả đoán của phép đo thứ nhất.

**Why:** Entry 09:56 khẳng định 204 = "session còn sống" và `check_login` sai. Đo lại với JWT hết hạn: **204 = session đã chết**, 200 + `token.expiry` = session sống. ⇒ `check_login` trả 0 là đúng, **không sửa code nào**. Entry cũ giữ nguyên (append-only) nhưng bị entry này đính chính.

**Reusable in:** mọi khi một endpoint trả nhiều hình thức phản hồi (200 JSON / 204 rỗng / 401): phải đo **cả hai** chiều (token sống, token chết) trước khi kết luận hành vi.

**Sentiment:** 6 — giá trị chính là tránh sửa nhầm một hành vi đang đúng.

## 2026-11-13T17:06:16Z | code-technique | score: 6

**Where:** `Functions/auth/login.py::start_session`

**Pattern:** Timeout của persona poll nên bằng **đúng TTL của link**, và bằng chứng là link có sống hay không phải từ API poll.

**Why:** Run kiểm chứng 60 alpha: token hết hạn lúc 15:19, run bắt buộc re-login, link persona được xác minh trong khoảng **2–4 phút** ⇒ `PERSONA_TIMEOUT_SECONDS = 240` vừa đủ và **không** phải chờ link chết thêm 6 phút như bản 600s. Sau khi xác minh, `POST /authentication/persona` trả 201 ⇒ session mới, và **0 re-login** xảy ra trong suốt 2h40m của run.

**Reusable in:** mọi flow có link/OTP có TTL: đặt timeout = TTL đo được, không phải ngân sách kiên nhẫn; và đừng dựa vào phản hồi của endpoint kiểm tra để biết link đã chết (API trả `403 INQUIRY_INCOMPLETE` cho cả hai trạng thái).

**Sentiment:** 6 — xác nhận thực tế cho hằng số đã sửa.

## 2026-11-14T12:19:05Z | code-technique | score: 6

**Where:** `Functions/submit/dispatcher.py` → `POST /simulations` → `GET /simulations/{id}`

**Pattern:** Phân biệt "platform hủy phiên chạy" với "client hỏng" bằng **mã ở bước POST**, không phải ở verdict.

**Why:** Trace của run 90 alpha ghi `POST /simulations -> HTTP 201 location=yes` rồi mới `[POLL] done status=ERROR` với message *"Your simulation has been running too long"*. 201 nghĩa là platform **đã nhận** việc; lỗi đến sau đó ở phía platform (hàng đợi quá tải). Nếu chỉ nhìn verdict thì sẽ tưởng client hỏng và sửa nhầm.

**Reusable in:** mọi hàng đợi bất đồng bộ (submit, poll, job queue): **mã của lệnh gửi** và **lý do của kết quả cuối** là hai nguồn bằng chứng độc lập; dùng cả hai để phán đoán ai có lỗi.

**Sentiment:** 6 — hữu ích khi chẩn đoán, nhưng chỉ là kỹ thuật đọc trace.

## 2026-11-14T18:44:25Z | code-technique | score: 7

**Where:** `main.py` — `class RunTrigger`, `_build_trigger_app()`, `serve()`

**Pattern:** **Trigger server in-process, run as child process** — FastAPI app định nghĩa ngay trong `main.py`, nhưng pipeline chạy bằng `subprocess.Popen(["uv","run","main.py"])`, **không** gọi `main.main()` in-process.

**Why:** 3 lý do cụ thể — (1) `main()` của repo có thread riêng (notify feature: `PersonaWatcher`, `SessionWatchdog`, `Mailer` loop) và `ProcessPoolExecutor`; gọi in-process sẽ để lại thread mồ côi khi server restart; (2) `start_new_session=True` cắt run khỏi session của terminal ⇒ run sống tiếp sau khi server tắt; (3) `uv run main.py` tái dùng đúng lệnh đã ghi trong `Diary/methodology.md` (`uv run python main.py` exit 0) ⇒ đường tái lập số liệu không đổi.

**Reusable in:** mọi pipeline Python dài hạn cần trigger từ xa; cũng là cách test endpoint mà **không** spawn job thật: monkeypatch `main.subprocess.Popen` bằng một stub có `poll()` → `None` (đang chạy) hoặc `0` (đã xong), rồi gọi route qua `fastapi.testclient.TestClient` (chạy được vì `httpx` đã có sẵn trong env). Cần `PYTHONPATH=<repo>` khi script scratch chạy ngoài repo root.

**Sentiment:** 7 — reviewer sẽ hỏi "sao không gọi `main()` trực tiếp cho đỡ spawn process"; câu trả lời là cô lập thread + tái lập số liệu, đáng ghi lại.

## 2026-11-14T18:58:23Z | code-technique | score: 8

**Where:** `tests/test_main_run.py` — `test_every_generated_alpha_reaches_the_dispatcher`, `test_the_batch_size_of_the_run_is_the_number_of_alphas`

**Pattern:** **Test đo cái gì thì pin cái đó trong `overrides`, đừng đọc config toàn cục.**

**Why:** Hai test này override `ALPHA_COUNT` nhưng **không** override `FIELD_COUNTS`, nên số alpha thực tế là `len(FIELD_COUNTS) * ALPHA_COUNT`. Khi user đổi config của run từ `(2,)` → `(2,3)`, test đỏ (`assert 4 == 2`) — nhưng test **không** hỏng, test đang đo **2 batch** trong khi tưởng đo 1 batch. Pin `FIELD_COUNTS: (2,)` trong `overrides` làm test đo đúng phạm vi của nó, và thay đổi config của run không còn làm đỏ suite.

**Reusable in:** Mọi test đếm output của một lần chạy (`generate_alphas` nhân với `len(field_counts)`, `ALPHA_COUNT`, `WORKERS`, `OPERATOR_LIMIT`…). Nguyên tắc: **test không được phụ thuộc vào knob mà run đang dùng**, trừ khi test cố ý kiểm tra knob đó.

**Sentiment:** 8 — reviewer sẽ hỏi "vì sao lại đổi test thay vì sửa config"; câu trả lời là test đang đo 2 batch trong khi tưởng đo 1, và đó là lỗi của test chứ không phải của config.

## 2026-11-14T19:30:32Z | code-technique | score: 7

**Where:** `Functions/constants.py` — `RESULTS_ROOT`, `daily_results_dir()`, `RESULTS_DIR`, `ALPHA_DIR`; `main.py` — `RunTrigger.start()`

**Pattern:** **Đổi nghĩa của một hằng `RESULTS_DIR` (gốc → folder của ngày) thay vì thêm hằng mới**, và để hằng gốc là `RESULTS_ROOT`.

**Why:** Cả cây kết quả được đọc qua `const.RESULTS_DIR` ở 6 chỗ (`ResultStore`, `dispatcher`, `quota`, `SessionReport`, `main.py` ×3). Nếu thêm `DAILY_RESULTS_DIR` và đổi từng chỗ, mỗi chỗ lại một cách gọi khác nhau và test phải patch nhiều hằng. Đổi nghĩa của `RESULTS_DIR` giữ **một** điểm patch duy nhất (`tests/conftest.py` monkeypatch `RESULTS_DIR` ⇒ mọi thứ bên dưới đi theo). Hằng được đọc lúc **import** (`RESULTS_DIR = daily_results_dir()`) ⇒ ngày của run là ngày process khởi động, không phải ngày của từng lần ghi file.

**Reusable in:** mọi pipeline ghi output theo ngày. Kinh nghiệm cụ thể: **hằng nào phụ thuộc một cửa sổ thời gian cắt qua ranh giới ngày thì phải nằm ngoài folder ngày** — ở đây `SUBMIT_QUOTA_LOG_PATH = RESULTS_ROOT / "submit_quota.log"` (cửa sổ 24h neo 15:00 UTC+7), còn mọi thứ khác theo ngày. `RunTrigger` cũng phải gọi `const.daily_results_dir()` **tại lúc trigger**, không dùng `const.RESULTS_DIR` đã import: server có thể sống qua nửa đêm.

**Sentiment:** 7 — không hiển nhiên từ diff: reviewer thấy `RESULTS_DIR` đổi nghĩa mà không thấy lý do, và dễ "sửa" ngược lại về phẳng rồi làm vỡ quota.

## 2026-11-15T03:12:10Z | code-technique | score: 8

**Where:** `main.py` — `RunTrigger.start()`, `RunTrigger.stop()`

**Pattern:** Signal và trạng thái của một cây tiến trình dùng **process group**, không dùng PID.

**Why:** `uv run main.py` không chạy python trực tiếp — nó spawn python thật là con. Kiểm chứng trên máy: `uv` có PID=PGID=135050, python con có PID=135054, PGID=135050. Nếu lock/kill chỉ dùng PID của `uv` thì (a) một run mà `uv` đã chết nhưng python còn sống sẽ không bị phát hiện, và (b) `kill` vào `uv` sẽ để lại pipeline chạy không ai đợi. `os.getpgid(pid)` lấy PGID (bằng PID vì `start_new_session=True` làm child thành session leader), `os.killpg(pgid, 0)` hỏi kernel mà không gửi tín hiệu, `os.killpg(pgid, sig)` dừng cả cây.

**Reusable in:** mọi chỗ spawn tiến trình con rồi cần biết "nó còn sống không" hoặc "dừng cả cây" — watcher, worker pool, supervisor.

**Sentiment:** 8 — không thấy được trong diff; phải đọc cây tiến trình mới hiểu.

## 2026-11-15T03:12:11Z | code-technique | score: 7

**Where:** `main.py` — `RunTrigger.status()`

**Pattern:** `poll()` trả hai kiểu dữ liệu khác nhau trong cùng một lệnh.

**Why:** `poll()` trả `None` khi process còn sống, và **giá trị exit** khi đã xong. Exit code `0` là falsy, nên đọc bằng truthiness sẽ báo "đang chạy" mãi mãi — và không bao giờ tự hết, vì exit code của một process đã chết không đổi. Phải so sánh với `None` (`process.poll() is None`), và exit code phải được so với `None` chứ không phải với `0`.

**Reusable in:** mọi wrapper của `subprocess`/`multiprocessing`; cũng là lý do `subprocess.run(...).returncode` không được dùng như boolean.

**Sentiment:** 7 — cặp bẫy kinh điển, reviewer sẽ hỏi nếu thấy test không cover exit code 0.

## 2026-11-15T03:12:12Z | code-technique | score: 8

**Where:** `main.py` — `MailTrigger._find_trigger_mail()`

**Pattern:** Payload của `imaplib.fetch` xen kẽ tuple và bytes; phải lọc trước khi `zip` với danh sách uid.

**Why:** Với nhiều uid, `imaplib` trả về `[tuple, b')', tuple, b')', ...]` — mỗi mail một tuple `(envelope, bytes)` rồi một dấu ngoặc đóng. `zip(wanted_uids, payload)` thẳng sẽ lệch chỉ số ⇒ đọc subject của mail khác ⇒ trigger nhầm hoặc không trigger. Lọc `isinstance(part, tuple)` trước rồi mới `zip`.

**Reusable in:** mọi code đọc mail qua `imaplib`; cũng là lý do không nên `zip` payload của `imaplib` với danh sách uid mà không lọc.

**Sentiment:** 8 — lỗi này im lặng: subject đúng vẫn có thể match nhầm mail khác, và chỉ lộ ra khi mailbox có nhiều mail.

## 2026-11-15T03:12:13Z | code-technique | score: 7

**Where:** `main.py` — `imap_host()`

**Pattern:** Suy ra host của một protocol khác từ host của protocol đã có, thay vì thêm key mới vào `.env`.

**Why:** `.env` đã có `SMTP_HOST=smtp.gmail.com`. Host IMAP là `imap.gmail.com` — **không phải** cùng chuỗi. Thêm `IMAP_HOST` vào `.env` là một chỗ nữa phải đồng bộ, và hai chỗ có thể lệch nhau. Suy ra bằng tiền tố (`smtp.` → `imap.`) giữ đúng quan hệ "cùng provider" mà không thêm key nào. Kiểm tra live: login IMAP bằng app password 16 ký tự đã có ⇒ OK.

**Reusable in:** mọi cặp protocol cùng provider (smtp/imap, smtp/pop3, api/v1).

**Sentiment:** 7 — reviewer sẽ hỏi "sao không đặt IMAP_HOST trong .env cho rõ?"; câu trả lời là tránh hai nơi phải đồng bộ.

## 2026-11-15T03:12:14Z | code-technique | score: 6

**Where:** `main.py` — `_build_trigger_app(trigger=None)`

**Pattern:** Factory nhận sẵn dependency qua tham số, thay vì tự tạo bên trong.

**Why:** Test cần thay thế `RunTrigger` bằng một bản giả (log và lock file tạm). Monkeypatch `main.RunTrigger` sẽ **đệ quy vô hạn** vì lambda thay thế lại gọi `main.RunTrigger` — chính là lambda đó. Truyền dependency qua tham số làm chỗ tiêm thành điểm cắm rõ ràng, không cần monkeypatch module.

**Reusable in:** mọi factory app (`_build_*_app`) trong dự án.

**Sentiment:** 6 — lỗi recursion này rất dễ gặp và rất tốn thời gian nếu không biết nguyên nhân.

## 2026-11-15T03:18:00Z | code-technique | score: 6

**Where:** `scripts/send_trigger.py`

**Pattern:** `argparse` không nhận được tên đối số `--from` — `from` là từ khoá Python nên `args.from` là SyntaxError.

**Why:** Viết `--from` theo thói quen của CLI khác (git, curl) sẽ hỏng ngay lúc parse. Tên khác: `--sender`.

**Reusable in:** mọi script CLI trong dự án; và cũng là lý do nên chạy script ngay sau khi viết thay vì tin rằng nó đúng.

**Sentiment:** 6 — lỗi syntax lộ ra ngay, nhưng lãng phí một vòng chạy nếu không test.
## 2026-11-15T03:42:00Z | code-technique | score: 7

**Where:** `main.py` — `run_overrides_from_env()`, `MailTrigger._body_of()`

**Pattern:** JSON trong environment + đặt lại tuple sau khi parse.

**Why:** Knob của mail phải qua hàng rào `execve` (biến môi trường của tiến trình con) nên không truyền được object Python. JSON giữ được list, nhưng **không có tuple**: `FIELD_COUNTS=(2,3)` thành `[2,3]`, và run sẽ thấy list ở nơi mặc định là tuple. Sửa: đặt lại thành tuple ngay khi đọc từ môi trường.

**Reusable in:** mọi kênh truyền tham số xuyên tiến trình (cron, systemd `Environment=`, subprocess env).

**Pattern 2:** `message.get_body()` chỉ có trên `EmailMessage`; `email.message_from_bytes` trả về `Message` thường khi header không có MIME. Dùng `get_payload(decode=True)` + `get_content_charset()` — chạy được với cả hai loại.

**Sentiment:** 7 — bug tuple/list này im lặng, chỉ lộ ra ở test so sánh shape.

## 2026-11-15T03:52:00Z | code-technique | score: 7

**Where:** `Functions/catalog/data.py::drawable_positions()`, `Functions/generation/expression_builder.py::MIN_POOL_SIZE`

**Pattern:** Đo pool của theme trực tiếp trên cache thay vì suy đoán.

**Why:** `THEME` không phải cờ "bật/tắt" mà là **bộ lọc `categoryid`** áp trên từng snapshot của scope. Vì `draw_scope` bốc scope ngẫu nhiên, pool rỗng chỉ xuất hiện ở một số lần chạy ⇒ rất khó tái hiện bằng cách đọc code.

**Reusable in:** mọi knob lọc catalog (`MAX_VALUE_SCORE`, `MIN_VALUE_SCORE` cũng lọc theo snapshot, tương tự).

**Mẹo đo:** `np.unique(snapshot.column("categoryid"), return_counts=True)` cho số field của mỗi category trong một scope, rồi so với `MIN_POOL_SIZE` để biết scope nào đủ dùng.

**Sentiment:** 7 — ma trận region × theme là thứ không ai đoán được, và nó quyết định feature có dùng được hay không.

## 2026-11-15T04:10:00Z | code-technique | score: 8

**Where:** `main.py::RunTrigger.stop()`, `main.py::_mail_summary()`

**Pattern:** SIGTERM giết tiến trình ⇒ `finally` KHÔNG chạy ⇒ mất phần dọn dẹp cuối.

**Why:** `RunTrigger.stop()` gửi `os.killpg(pgid, 15)` cho **cả nhóm** tiến trình. Python xử lý SIGTERM bằng cách **chết ngay**, không phải bằng exception ⇒ `try/finally` trong `main()` không chạy ⇒ `notify.stop()` (dừng thread mailer/watcher) và `_mail_summary()` (gửi CSV) đều bị bỏ qua. Đã kiểm chứng bằng script tối giản: `finally` không in, exit code 143.

**Reusable in:** mọi child process mà parent kill bằng signal: cần `signal.signal(SIGTERM, handler)` để chuyển signal thành cơ chế dừng sạch, hoặc parent phải tự làm phần "gửi kết quả" sau khi tiến trình chết.

**Sentiment:** 8 — lỗi này âm thầm: run kết thúc, exit code có vẻ bình thường, chỉ thiếu mail CSV.

## 2026-11-15T05:16:10Z | code-technique | score: 8

**Where:** `main.py::_install_stop_handler()`, `main.py::_run_the_pipeline()`, `main.py::RunLogic.generate_alphas()`

**Pattern:** Bắt SIGTERM thành `SystemExit` + bắt lại `SystemExit` để ghi tổng kết trước khi exception thoát ra.

**Why:** Handler của SIGTERM gọi `run_state.halt("stopped")` rồi `raise SystemExit(143)`. Nhưng `SystemExit` bay khỏi `_run_the_pipeline` **trước** bước 10 (`_mail_summary`) ⇒ CSV của run không bao giờ được mail. Vì vậy thân của `_run_the_pipeline` được bọc trong `try/except SystemExit` và gọi lại `_mail_summary` trên đường đó.

**Reusable in:** mọi pipeline có bước "gửi kết quả" ở cuối mà phải chạy cả khi bị signal.

**Sentiment:** 8 — lỗi này im lặng: run dừng, exit code có vẻ bình thường, chỉ thiếu mail CSV.

## 2026-11-15T05:16:11Z | code-technique | score: 9

**Where:** `tests/test_run_signals.py`, `tests/fake_smtp_server.py`, `tests/fake_persona_platform.py`, `Functions/testing/mock_brain.py`

**Pattern:** Test end-to-end với **child process thật** + signal thật, chỉ thay "phía bên kia socket".

**Why:** Đo được 3 hành vi mà đọc code không biết: (1) `uv` **không** chết ngay khi nhóm nhận SIGTERM — nó sống tiếp chờ con; (2) con python nhận SIGTERM **hai lần** (một lần từ `killpg`, một lần nữa từ `uv` chuyển tiếp) ⇒ handler phải idempotent; (3) worker của `ProcessPoolExecutor` **không** kế thừa handler (`SIG_DFL`) ⇒ chết theo và `future.result()` ném `BrokenProcessPool`. Mỗi điều đo bằng script tối giản trước khi viết code.

**Reusable in:** mọi tính năng liên quan signal, subprocess, process group.

**Sentiment:** 9 — không có cách nào khác để biết `uv` chuyển tiếp tín hiệu thế nào; đo thật là bắt buộc.

## 2026-11-15T05:16:12Z | code-technique | score: 8

**Where:** `Functions/constants.py::STATE_DIR`, `tests/test_run_signals.py::_child_env()`

**Pattern:** State dir của run phải cô lập được bằng biến môi trường (`BRAIN_STATE_DIR`).

**Why:** `login_log.txt` đếm login của **ngày UTC**, dùng chung cho mọi run của máy. Test E2E dùng chung `.brain/` của project đã **tiêu 10 login** trong hạn mức 15/ngày của người vận hành ⇒ các test sau đó dừng với `login_cap` trước khi sinh alpha nào. `BRAIN_STATE_DIR` tách state dir của test ra khỏi state dir của project.

**Reusable in:** bất kỳ test nào chạy pipeline thật (có login, có quota, có state trên đĩa).

**Sentiment:** 8 — test âm thầm ăn hạn mức của người vận hành; phải cô lập state, không chỉ output.

## 2026-11-15T05:35:00Z | code-technique | score: 6

**Where:** `scripts/start_server.sh` (dòng 60–75), `scripts/install_autostart.sh`

**Pattern:** `setsid nohup ... &` + health-check loop để khởi động daemon tách khỏi terminal.

**Why:** `uv run main.py --serve` spawn thêm một tiến trình python con (pid khác, cùng process group). Nếu kill theo pid thì python con sống lại và giữ port 8770 ⇒ script `stop` phải kill **cả group** (`kill -TERM -$(ps -o pgid=)`), và `start` phải dùng `setsid` để group của server không dính vào group của shell — đóng shell không được giết server, và một `killpg` nhắm vào shell không vô tình giết server.

**Reusable in:** mọi daemon của project (tunnel `cloudflared` cũng là child trong group riêng).

**Sentiment:** 6 — mẫu quen thuộc nhưng dễ sai ở chi tiết process group, đáng ghi lại.

## 2026-11-15T07:05:00Z | code-technique | score: 7

**Where:** `Functions/notify/state.py` (`_thread_path`), `tests/test_mail_thread.py` (fixture `mailer`)

**Pattern:** Đường dẫn state resolve lúc gọi, không phải lúc import.

**Why:** `MAIL_THREAD_PATH = const.STATE_DIR / "mail_thread.json"` ở module-level bị "đóng băng" lúc import. Test override `const.STATE_DIR = tmp_path` (pattern chuẩn của repo) nhưng hằng số đã tính rồi nên test vẫn ghi/xóa file thật trong `.brain/` — trong lúc server thật đang chạy, điều này phá luồng mail của run đang chạy (triệu chứng: server đánh dấu mail `\Seen` nhưng `.brain/mail_thread.json` biến mất). Sửa: `_thread_path(path=None)` gọi `const.STATE_DIR` mỗi lần, giống `LoginCounter` với `login_log.txt`.

**Reusable in:** mọi state file của `Functions/notify/` và `Functions/constants.py` (`STATE_DIR`, `RESULTS_ROOT`) — bất kỳ hằng số nào dẫn `STATE_DIR`/`RESULTS_ROOT` và được đọc ở module-level.

**Sentiment:** 7 — reviewer sẽ hỏi "sao không dùng `BRAIN_STATE_DIR` cho test"; lỗi hiện âm thầm phá state thật.

## 2026-11-15T07:05:00Z | code-technique | score: 6

**Where:** `tests/test_mail_thread.py` — fixture `mailer`

**Pattern:** Fixture dọn thread nền của đối tượng có event loop riêng.

**Why:** `Mailer.start()` tạo thread tên `MailerLoop`; test không `stop()` thì tên thread còn lại trong `threading.enumerate()` và làm test khác (check danh sách thread của một run) fail trong full suite nhưng pass khi chạy riêng — dấu hiệu test pollution. Fixture `mailer` build + `stop()` mọi instance khi test kết thúc.

**Reusable in:** mọi test tạo `Mailer`, `Notifier`, hay đối tượng có thread nền.

**Sentiment:** 6 — pattern quen thuộc nhưng dễ quên, và triệu chứng (fail chỉ khi chạy cả suite) tốn thời gian chẩn đoán.

## 2026-11-15T07:23:30Z | code-technique | score: 7

**Where:** `tests/test_mail_stop_integration.py`

**Pattern:** Test "mail → hành vi" với tiến trình con thật, chỉ giả phần biên (platform, SMTP).

**Why:** `MailTrigger.poll_once()` với `trigger` giả chỉ chứng minh "watcher gọi `stop()`" — không chứng minh tín hiệu tới được process group của run thật, và đó mới là chỗ dễ hỏng (`killpg` tới group đã chết ⇒ im lặng). Test integration: spawn `main.py` thật với `start_new_session=True`, cho nó chạy vài giây, rồi để watcher với mail `BRAIN STOP` gọi `RunTrigger.stop()` (truyền `trigger._process` / `trigger._pgid` của tiến trình con) — rồi assert run kết thúc, CSV có trên đĩa, và mail tổng kết có `Lý do dừng: stopped`.

**Reusable in:** mọi đường "tín hiệu từ ngoài vào một tiến trình đang chạy" (HTTP stop, mail stop, systemd stop).

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao test lại chạy process thật"; câu trả lời là hai lần lỗi thật trong đời thực đều nằm ngoài tầm test với `trigger` giả.

## 2026-11-15T07:23:30Z | code-technique | score: 6

**Where:** `main.py` (`RunTrigger.start` / `_recover_running`)

**Pattern:** Lock file của run là trạng thái bền của "một run tại một thời điểm", và phải được kiểm tra bằng kernel chứ không chỉ bằng việc file tồn tại.

**Why:** `run.lock` của một run đã chết vẫn nằm trên đĩa. Nếu chỉ kiểm "file có tồn tại" thì một run mới sẽ bị từ chối vô lý. `_group_alive()` hỏi kernel (`os.killpg(pgid, 0)`) để biết group còn sống hay không — và đây chính là nguyên nhân lần test online đầu tiên tưởng "STOP không dừng được run": lock trỏ tới group đã chết.

**Reusable in:** mọi lock file bền trong `Functions/` (`run.lock`, `login_log.txt`).

**Sentiment:** 6 — dễ quên mắt xích "file còn ⇒ không có run", và hậu quả là im lặng.

## 2026-11-15T08:52:23Z | code-technique | score: 7

**Where:** `Functions/notify/state.py::RunState.stop_gracefully()`, `Functions/submit/dispatcher.py::SubmitDispatcher.begin_drain()` / `_take()`

**Pattern:** "Graceful drain" — tách cờ *dừng việc mới* khỏi cờ *giết session*, và để dispatcher biết chế độ nào bằng một state riêng (`_draining`).

**Why:** `RunState.halt()` gộp 3 việc vào 1: set event, `guard.dead = True`, `dispatcher.session_dead = True`. `dispatcher.session_dead = True` là thứ **giết** các simulation đang bay: `_take()` trả `None` ngay khi `session_dead`, và `_run_slot` thoát vòng lặp. Nên với một STOP bình thường (session còn sống), dùng `halt` ⇒ mất đúng những alpha operator muốn. Giải pháp: `begin_drain()` set `_draining` + clear 2 queue payload; `_take()` khi `_draining` **chỉ** lấy job từ `poll_queue`; `enqueue()` từ chối payload mới. Run kết thúc khi `poll_queue` rỗng và `_active == 0` ⇒ `drain()` trả True ⇒ summary viết ra.

**Reusable in:** bất kỳ pipeline nào có bước "post ra hệ thống ngoài rồi poll kết quả" — nguyên tắc chung: **job đã được hệ thống ngoài nhận thì phải thu thập, không được bỏ**; chỉ job chưa gửi mới được bỏ.

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao STOP vẫn có alpha trong CSV", và câu trả lời nằm ở chỗ tách này.

## 2026-11-15T11:00:08Z | code-technique | score: 7

**Where:** `Functions/notify/mailer.py::Mailer._reply_subject()`, `Functions/notify/mailer.py::Mailer.__init__` (`thread_subject`)

**Pattern:** Subject của reply lấy từ **subject của mail trigger** (`Re: {thread_subject}`), không phải từ loại mail và không phải từ model.

**Why:** Mail client gom thread theo **subject** + `In-Reply-To`. Nếu mỗi loại mail mang subject riêng (`Re: [BRAIN] Cần xác minh persona` vs `Re: [BRAIN] Tổng kết run`), mỗi mail là một thread riêng ⇒ hộp thoại vỡ thành nhiều mảnh rời — đúng cái spam người vận hành không muốn. Trước đây subject còn do LLM sinh ⇒ mỗi lần gửi một subject khác nhau. Sửa: `_MailDraft` chỉ còn field `intro`; loại mail nói ở dòng đầu body (`PERSONA_TAG`/`SUMMARY_TAG`/`NOTICE_TAG`).

**Reusable in:** mọi hệ thống gửi mail nhiều loại cho một sự kiện (alert, deploy, incident): **một sự kiện = một subject**, phân biệt loại ở body.

**Sentiment:** 7 — thuộc loại bug mà người dùng phải chụp ảnh mailbox mới báo, nhưng nguyên nhân thì nằm ở RFC 5322.

## 2026-11-15T11:00:08Z.1 | code-technique | score: 8

**Where:** `main.py::RunTrigger.start()` (env `BRAIN_MAIL_THREAD`), `Functions/notify/bundle.py::build_notify()`

**Pattern:** Hand-over trạng thái giữa tiến trình cha (server) và tiến trình con (run) bằng **environment**, file chỉ là fallback.

**Why:** Run là `subprocess.Popen(..., env=...)` ⇒ env là bản sao **riêng của run**, không ai ghi đè được giữa lúc server spawn và lúc run đọc. File `.brain/mail_thread.json` thì yếu: `POST /run` của run trước gọi `clear_mail_thread()`, test dời state folder, `git clean` — bất kỳ cái nào cũng lấy mất thread ⇒ mail của run rơi thành **mail rời** ngoài thread ⇒ spam. Env loại bỏ cửa sổ tranh chấp đó.

**Reusable in:** mọi hand-over server→worker (token, config, tenant id, correlation id). Nguyên tắc: **trạng thái thuộc về run thì đi cùng run**, không đi qua đường dẫn dùng chung.

**Sentiment:** 8 — reviewer sẽ hỏi "sao không dùng file?" và đây là câu trả lời có bằng chứng (file đã bị xoá giữa chừng trong lúc run online).

## 2026-11-15T16:25:41Z | code-technique | score: 8

**Where:** `main.py::MailTrigger._find_action_mail`, `main.py::mail_body_stop_matches`

**Pattern:** Kiểm tra STOP **trước** filter `In-Reply-To`, và nhận STOP trong **body** của mail reply.

**Why:** Subject của một reply là subject của mail nó trả lời. Operator reply vào thread `BRAIN RUN` bằng chữ "BRAIN STOP" ⇒ mail có subject `Re: BRAIN RUN` + header `In-Reply-To`. Logic cũ bỏ qua mọi mail có `In-Reply-To` (để chống reply loop) ⇒ STOP bị nuốt, run chạy tiếp hàng giờ. Sửa: STOP check trước, và `mail_body_stop_matches` chỉ match khi một **dòng** của body strip() rồi upper() == "BRAIN STOP" (không match câu có chứa từ đó).

**Reusable in:** Mọi watcher đọc mailbox: quy tắc "action signal phải được kiểm tra trước khi filter reply-loop" và "reply mang signal trong body vì subject bị client giữ nguyên".

**Sentiment:** 8 — reviewer sẽ hỏi "tại sao STOP trong thread không dừng được run?"; non-obvious; pattern áp dụng lại được cho mọi hệ thống email-trigger.

## 2026-11-15T16:25:41Z | code-technique | score: 7

**Where:** `Functions/notify/login.py::LoginTracker.__init__`, `Functions/auth/login.py::BrainLogin.start_session`

**Pattern:** Xóa file "state của run" (`.brain/persona_url.txt`) ở **đầu** run và khi run **thất bại**, chứ không chỉ khi thành công.

**Why:** File được xóa bởi login khi persona được verify. Khi timeout, file còn lại ⇒ watcher của run sau đọc file đó và mail một link **chết** ⇒ 2 mail persona cho 1 run, 1 trong 2 vô dụng. Đây là loại bug chỉ lộ ra khi run trước crash/timeout — loại rất khó tái hiện trong test.

**Reusable in:** Mọi file "cờ trạng thái" ghi bởi một actor và đọc bởi actor khác (cache, lock, handoff file) — phải có owner rõ ràng và phải được dọn khi owner chết.

**Sentiment:** 7 — reviewer sẽ hỏi "link persona của run trước là của run nào?"; ngăn được 1 email rác + 1 login phí.

## 2026-11-15T16:25:41Z | code-technique | score: 6

**Where:** `Functions/notify/mailer.py::Mailer._expiry_line`, `Functions/notify/bundle.py::build_notify.stats`

**Pattern:** Truyền `has_session` riêng, thay vì suy ra từ `expiry == 0`.

**Why:** `expiry == 0` là mơ hồ: có thể là "chưa có session" (login đang chờ verify persona) hoặc "session chết". Dòng `Session còn: 0s` trong mail persona đầu đọc ra như "session của bạn đã chết". Tách thành 2 trạng thái rõ ràng. `expiry == 0` vẫn là fallback khi caller cũ không nói `has_session`.

**Reusable in:** Mọi chỗ hiển thị "còn bao lâu" cho một tài nguyên mà có thể chưa tồn tại.

**Sentiment:** 6 — solid choice, một dòng diff trong diff.

## 2026-11-15T17:26:09Z.1 | code-technique | score: 7

**Where:** `main.py::MailTrigger._superseded` + `poll_once`, `Functions/notify/state.py::restore_mail_thread`

**Pattern:** Supersede theo **thứ tự thời gian** (mail cũ hơn bị đánh dấu `\Seen`), kèm **rollback** side-effect khi hành động bị từ chối.

**Why:** Một trigger có thể tới khi run đã chạy. Lúc đó `trigger.start()` trả `False` — nhưng file thread đã bị ghi đè ⇒ mail của run đang chạy (và STOP trả lời nó) rơi vào thread của một run không tồn tại. Rollback bằng cách đọc thread cũ **trước** khi ghi và khôi phục nếu start thất bại.

**Reusable in:** Mọi hành động có side-effect ghi ra ngoài (file state, thread, lock) và có thể bị từ chối — phải là transaction: prepare → act → rollback.

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao file thread vẫn còn đúng khi run bị từ chối?"; non-obvious từ diff.

## 2026-11-15T18:35:38Z.1 | code-technique | score: 7

**Where:** `main.py::MailTrigger._candidate_uids` / `_find_action_mail` / `poll_once`, `Functions/notify/state.py::mark_mail_handled`

**Pattern:** Dedupe mail trigger bằng **ledger `Message-ID` trên đĩa** thay vì bằng cờ `\Seen` của IMAP.

**Why:** Gmail đánh dấu `\Seen` ngay khi bản copy của mail tự-gửi tới chính nó tới hộp thư — mail mà operator viết trong webmail của chính mình. `SEARCH UNSEEN` ⇒ watcher không bao giờ thấy mail đó, và im lặng (không log, không error). Đổi sang `SEARCH SUBJECT "BRAIN RUN"` / `"BRAIN STOP"` thì tìm được cả mail đã đọc, nhưng phải tự nhớ đã xử lý: `.brain/mail_handled.json` giữ tối đa 200 `Message-ID`. File trên đĩa (không phải RAM) vì server hay bị restart — RAM ⇒ mọi mail lại thành "mail mới" sau restart.

**Reusable in:** Mọi watcher đọc hộp thư mà hành vi client có thể tự set flag (read receipt, auto-mark-read) — không dùng cờ của protocol làm khóa idempotency.

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao không dùng `\Seen`?"; non-obvious, ngăn được mail trigger im lặng.

## 2026-11-16T17:01:30Z | code-technique | score: 7

**Where:** `main.py::RunTrigger._clear_lock`, `main.py::RunTrigger.stop`

**Pattern:** Hỏi **kernel** về trạng thái của một process group (`os.killpg(pgid, 0)`), không hỏi RAM của process hiện tại.

**Why:** Bản cũ dùng `self._pgid` — mà nó là `None` khi server chưa từng start run ⇒ nhánh `if pgid is None and self._group_alive(...)` có điều kiện ⇒ lock của một run **đang unwind** bị xoá ⇒ run thứ hai khởi động chạy song song với run thứ nhất. Điều kiện trên RAM *tự thay đổi* theo vòng đời của server, còn câu hỏi về group thì không.

**Reusable in:** Mọi lock file đặt theo process group; `Functions/notify/state.py` (`thread_of`, `read_handled_mails`) cũng theo nguyên tắc "trạng thái thật nằm ở nơi không mất theo RAM".

**Sentiment:** 7 — reviewer sẽ hỏi "sao không dùng `self._pgid` cho gọn?", và câu trả lời (group có thể sống lâu hơn process) không hiển nhiên.

## 2026-11-16T17:01:30Z | code-technique | score: 7

**Where:** `main.py::RunTrigger.stop`, `main.py::_install_stop_handler`

**Pattern:** `stop()` gửi SIGTERM và **không đợi, không SIGKILL**.

**Why:** Bản cũ đợi 10 s rồi `os.killpg(pgid, 9)`. Mười giây đó rơi vào **giữa lúc drain**: run cần chờ các simulation đang nằm trên platform (tới 3600 s, `RunLogic.drain_dispatcher`). SIGKILL giữa chừng ném mất CSV của run + mail tổng kết — đúng thứ operator đòi khi họ dừng run. Run tự tháo ra qua `except SystemExit` trong `_run_the_pipeline`, nên `stop()` không cần đợi; nó chỉ cần **không giết**.

**Reusable in:** Mọi chỗ gửi tín hiệu cho một tiến trình đang có công việc dở dang cần bàn giao.

**Sentiment:** 7 — "kill cứng sau timeout" là mặc định rất dễ rơi vào, và ở đây nó phá đúng thứ operator cần.

## 2026-11-16T17:01:30Z | code-technique | score: 6

**Where:** `main.py::mail_body_stop_matches`, `main.py::STOP_PHRASES`

**Pattern:** Tập **đóng** các cách nói lệnh dừng, so khớp theo **cả dòng** sau khi bỏ dấu câu cuối.

**Why:** So khớp đúng một chuỗi (`"BRAIN STOP"`) không nhận ra `"Stop the run"` — câu mà operator thật sự viết (đo trên mailbox 2026-11-16). Dấu câu cuối dòng phải bị bỏ trước khi so, vì operator viết `"Stop the run."`. Tập đóng (không phải regex "có chứa stop") là để một dòng chỉ *nhắc* tới việc dừng mà còn hỏi thêm thì không phải lệnh dừng.

**Reusable in:** Mọi lệnh tự nhiên từ người dùng; nguyên tắc "so cả dòng, tập đóng, bỏ dấu câu" áp dụng cho cả subject lẫn body.

**Sentiment:** 6 — mẫu hữu dụng, đo được trên dữ liệu thật, nhưng không có gì mới lắm.

## 2026-11-16T17:13:20Z | code-technique | score: 8

**Where:** `tests/conftest.py::no_network`, `tests/test_notify_offline.py` (guard đã gỡ)

**Pattern:** **Guard chặn network phải nằm ở `conftest.py` (autouse), không nằm trong một file test.**

**Why:** `MailTrigger._answer` tạo `Mailer` thật khi `mailer_factory` là None, và `Mailer` gọi SMTP thật. Guard `socket.socket.connect` trước đây nằm trong `tests/test_notify_offline.py` nên `tests/test_scenario_offline.py` (dựng `MailTrigger` không có factory) đã gửi mail thật vào mailbox của operator — 9 mail có `In-Reply-To: <m0@test>` (đo 2026-11-16). Đưa guard vào `conftest.py` với `autouse=True` biến nó thành bất biến của **mọi** test file, kể cả file viết sau này.

**Reusable in:** Mọi repo có side effect ra ngoài (mail, HTTP, file ngoài tmp_path). Loopback vẫn được cho phép vì fake platform nghe ở `127.0.0.1`.

**Sentiment:** 8 — guard ở đúng chỗ loại bỏ hẳn lớp lỗi "test gửi mail thật", reviewer sẽ hỏi ngay.

## 2026-11-16T17:45:00Z | code-technique | score: 8

**Where:** `Functions/notify/mailer.py::_send`

**Pattern:** Mail gửi đi **phải tự đặt header `Date`** bằng `format_datetime(datetime.now(const.TZ))`.

**Why:** `email.message.EmailMessage` **không** tự thêm `Date`, và `Mailer._send` cũng không đặt — nên RFC 5322 §3.6.1 bị vi phạm và **server nhận tự đóng dấu bằng đồng hồ của nó**. Đo trên mailbox 2026-11-17: mail của operator có `Date: Tue, 17 Nov 2026 00:02:46 +0700`, còn mail trả lời của server có `Date: Mon, 16 Nov 2026 09:03:36 -0800 (PST)` — cùng một thời điểm nhưng Gmail xếp theo offset nên mail của server rơi vào **hôm trước** trong hộp thư, và operator tưởng không có mail nào tới. Đặt `Date` với offset của project (+07) làm mail của run nằm cạnh mail kích hoạt nó.

**Reusable in:** Mọi mail gửi bằng Python `EmailMessage` + `aiosmtplib`. Bất kỳ chỗ nào `EmailMessage()` được dựng mà không có `Date` là bug cùng loại.

**Sentiment:** 8 — reviewer sẽ hỏi ngay "mail của server mà thiếu Date header"; lỗi đã đo được trên dữ liệu thật.

## 2026-11-16T18:52:53Z | code-technique | score: 8

**Where:** `Functions/notify/state.py::unfolded`, `Functions/notify/mailer.py::Mailer._reply_subject`

**Pattern:** **Mọi header lấy từ mail phải được "unfold" (gộp whitespace) trước khi đưa vào `EmailMessage`.**

**Why:** Header dài bị sending server **gấp dòng** (RFC 5322 §2.2.3): giá trị đến tay Python vẫn chứa `\n`. `EmailMessage` từ chối giá trị header có newline ⇒ `ValueError: Header values may not contain linefeed or carriage return characters` ⇒ **reply của server chết ngay**, và `MailTrigger.run_forever` chỉ log `poll failed` rồi thử lại — trigger vẫn "chạy" nhưng không bao giờ trả lời được. Đo trên log server 2026-11-17. Gấp dòng là whitespace ⇒ gộp bằng `" ".join(v.split())`.

**Reusable in:** Mọi chỗ đọc header của mail rồi đặt lại vào message mới (`In-Reply-To`, `References`, `Subject`, `Message-ID`). Áp dụng ở **hai** đầu: nơi đọc (`thread_of`) và nơi đặt (`_reply_subject`) — vì subject có thể đến từ cả hai đường.

**Sentiment:** 8 — lỗi âm thầm (server vẫn "sống" nhưng chết ngầm mỗi lần có header dài); reviewer sẽ hỏi vì sao có `poll failed` không dẫn tới dừng server.

## 2026-11-16T18:52:53Z | code-technique | score: 7

**Where:** `Functions/notify/login.py::LoginTracker.get_session` + `_tracked_start_session`

**Pattern:** **Phân biệt "session mới" và "session tái sử dụng" bằng một cờ do chính đường chi tiêu login bật lên (`self._login_spent`).**

**Why:** `base.get_session()` trả về session cache khi token còn sống, ngược lại mới login mới — nhưng cả hai đường trả về "một session", nên run không biết có cần persona hay không. Cờ `_login_spent` được bật **trong** `_tracked_start_session` (nơi duy nhất `counter.record()` chạy) ⇒ đúng bằng chứng "đã tốn 1 login". Không dùng `counter.used()` trước/sau: đọc lại file log là đọc trạng thái ngoài, và một login của run khác sẽ làm sai phép so sánh.

**Reusable in:** Bất kỳ wrapper nào cần biết "thao tác này có tốn quota không" — quota login, quota API call, quota GPU.

**Sentiment:** 7 — non-obvious (đọc diff không thấy), reviewer hỏi "làm sao biết session cũ hay mới".

## 2026-11-17T01:28:47Z | code-technique | score: 7

**Where:** `tests/test_two_runs_integration.py`, `tests/test_two_runs_chain.py`, `tests/test_second_run_traps.py`

**Pattern:** **Chứng minh "run có chết đúng cách không" bằng exit code, không bằng "process còn sống hay không".**

**Why:** `RunTrigger.stop()` gửi SIGTERM tới **process group**. Bằng chứng rằng run chết *đúng cách* là exit code **143** (128+SIGTERM) — một crash cũng làm process chết, nhưng với code khác (1, 139, -11…). Test dùng `assert first.returncode == 143` ⇒ phân biệt được "bị dừng" với "chết vì lỗi". Kèm theo: lock của run chết phải **không** còn chặn (`_recover_running()` trả None).

**Reusable in:** Mọi hệ thống có "dừng có kiểm soát" bằng signal: server, worker pool, batch job.

**Sentiment:** 7 — non-obvious (exit code là bằng chứng duy nhất phân biệt stop với crash), tái dùng được rộng.

## 2026-11-17T10:14:12Z | code-technique | score: 7

**Where:** `Functions/notify/status_report.py`, `main.py` (`MailTrigger._find_action_mail`)

**Pattern:** **Đếm trạng thái tiến trình con từ file trace của nó, không từ IPC.**

**Why:** Run là **process con** (`uv run main.py`), server là process cha — chúng không chia sẻ memory. Nhưng run **flush từng dòng** vào `submit_trace.log`, nên server đọc lại file đó để biết: `[POST] ... HTTP 201` = đã đưa alpha lên platform, `[POLL] done` = đã có kết quả, `-> <id> sharpe=... outcome=...` = verdict theo nhánh. Chênh lệch `posted - finished` = số simulation **đang bay**. Trace của ngày chứa mọi run ⇒ phải lọc theo `started_at` (timestamp đầu dòng, so sánh bằng `datetime`, không so sánh chuỗi).

**Reusable in:** Mọi hệ thống "cha theo dõi con bằng file log" — CI, worker, ETL. Kèm mẹo: thanh `tqdm` ghi bằng `\r` nên **một dòng file chứa mọi lần vẽ**, phải lấy match **cuối cùng** trong dòng, và cắt file tại banner `LOGIN_ALLOW =` cuối để chỉ lấy run đang chạy.

**Sentiment:** 7 — non-obvious (phải biết log chứa nhiều run và tqdm dùng `\r`), tái dùng được cho bất kỳ watcher nào.

## 2026-11-17T13:58:35Z | code-technique | score: 8

**Where:** `Functions/display/display.py::ProgressBar`, `main.py::RunLogic.generate_alphas`, `Functions/notify/status_report.py::generation_progress`

**Pattern:** **Progress bar phải vẽ theo khả năng hiển thị của đích, không theo thư viện.**

**Why:** `tqdm` vẽ bar bằng **carriage return (`\r`)** để **ghi đè** trên terminal. File log không có terminal để ghi đè ⇒ mỗi lần redraw đều bị **append**. Ba nguồn redraw: `update(1)`, `set_description()` (gọi `refresh()` không điều kiện), `pbar.write()` (`external_write_mode` → `clear()` + `refresh()`). Đo thực tế trên `triggered_run.log`: **71% dung lượng log là bar rác + padding** (279 KB bar + 85 KB padding trên 505 KB). Fix: `ProgressBar` kiểm tra `sys.stderr.isatty()` — tty ⇒ bar tqdm thật; file ⇒ **không vẽ bar**, progress thành **một dòng phẳng mỗi alpha** (`Generating [...]: 12/90`) và `flush()` ngay (stdout bị block-buffer khi redirect, không flush thì status report đọc count cũ).

**Reusable in:** Mọi progress bar / spinner / rich console khi output có thể là TTY **hoặc** file. Hai điểm dễ sai: (1) `set_description` phải gọi **trước** `update` và với `refresh=False`, nếu không bar sẽ hiện status của alpha N+1 với count của alpha N; (2) `status_report` phải đọc **cả hai** dạng log (`\r`-bar cũ và dòng phẳng mới) để log của run đang chạy không bị đọc sai.

**Sentiment:** 8 — reviewer sẽ hỏi "tại sao không dùng `tqdm(disable=not isatty)`"; câu trả lời là `disable=True` **xoá mất count** mà status report cần đọc lại từ log.

## 2026-11-17T14:30:00Z | code-technique | score: 9

**Where:** `Functions/submit/dispatcher.py::SubmitDispatcher.drain` + `_slot_loop`, `main.py::RunLogic.drain_dispatcher`, `Functions/submit/brain_api.py::BrainAPI.poll_simulation`

**Pattern:** **`timeout` của một request ≠ ngân sách của một vòng lặp; và `drain()` có trần không cứu được `join()` không trần.**

**Why:** Ba tầng lỗi xếp chồng:
1. `poll_simulation()` lặp `while True:`; `timeout` chỉ giới hạn **một** HTTP request. Platform trả `Retry-After: 5.0` mãi (một simulation kẹt ở `progress: 0.1`) ⇒ vòng lặp không bao giờ kết thúc ⇒ **slot submit bị chiếm vô hạn**.
2. `dispatcher.drain(timeout=3600)` **có** trần và trả `False` khi hết trần — nhưng `main.py::drain_dispatcher` **bỏ qua giá trị trả về** và gọi `dispatcher_thread.join()` **không có timeout** ⇒ kể cả khi drain hết trần thì `join()` vẫn chờ slot kẹt.
3. Cả hai đường thoát (`return` thường và `except SystemExit` của SIGTERM) đều gọi **cùng** `drain_dispatcher` ⇒ **tín hiệu dừng không thoát được khỏi chỗ đang chờ kết quả**.

**Reusable in:** Mọi hệ thống "chờ việc bên ngoài rồi mới kết thúc". Ba mẹo chẩn đoán Linux **không cần py-spy**: `ps -eo pid,stat,wchan` cho biết thread nào ngủ (`hrtimer_nanosleep` = đang chờ `Retry-After`, `futex_do_wait` = đang chờ lock); `/proc/<pid>/status` cho biết `SigPnd` (**tín hiệu đã tới chưa** — nhưng `SigPnd=0` **không** có nghĩa là tín hiệu chưa tới: tín hiệu đã bắt thì không còn chờ); và **đọc mailbox thật qua IMAP** thay vì suy từ mtime của file state.

**Sentiment:** 9 — dạng bug này rất dễ tái diễn, rất khó đoán từ log, và bài học lớn nhất là **đừng suy luận từ artefact của state** (mtime của `mail_handled.json`) mà **đọc nguồn thật** (mailbox).

## 2026-11-17T14:50:00Z | code-technique | score: 8

**Where:** `main.py::RunLogic.drain_dispatcher`, `Functions/constants.py::SUBMIT_DRAIN_TIMEOUT_SECONDS`, `tests/test_main_logic.py`

**Pattern:** **Một deadline, nhiều lần chờ — `join(timeout=)` phải dùng CHUNG ngân sách với `drain(timeout=)`.**

**Why:** `dispatcher.drain(timeout=…)` có trần nhưng trả `False` khi hết trần, và code bỏ qua giá trị trả về; `dispatcher_thread.join()` không có timeout nên chờ slot kẹt vô hạn. Sửa: tính `deadline = time.monotonic() + SUBMIT_DRAIN_TIMEOUT_SECONDS` **một lần**, rồi mỗi lần chờ dùng `max(0, deadline - time.monotonic())` ⇒ tổng thời gian chờ ≤ ngân sách, không phải 2× ngân sách.

**Reusable in:** Mọi chỗ có hai lần chờ nối tiếp (`drain` rồi `join`, `condition.wait` rồi `wait_for`, `poll` rồi `sleep`). Mẹo: dùng **deadline tuyệt đối** (`monotonic() + budget`) chứ không dùng **budget cho mỗi lần** — nếu không, mỗi lần chờ lại bắt đầu từ đầu và tổng vượt trần.

**Sentiment:** 8 — mẹo "deadline tuyệt đối" nhỏ nhưng chính là thứ phân biệt một trần thật với một trần giả.

## 2026-11-17T15:09:30Z | code-technique | score: 8

**Where:** `Functions/submit/brain_api.py::BrainAPI.poll_simulation` / `BrainAPI.cancel_simulation`, `Functions/submit/dispatcher.py::SubmitDispatcher._run_slot`, `Functions/testing/mock_brain.py` (`do_DELETE`, mode `stuck`)

**Pattern:** **Trần cho CẢ vòng lặp, không chỉ cho một request — và khi hết trần thì huỷ việc bên ngoài, đừng chỉ bỏ rơi.**

**Why:** `timeout=` của một HTTP request không giới hạn được vòng `while True:` bao quanh nó: platform trả `Retry-After: 5.0` mãi ⇒ mỗi request đều "thành công" trong 5 s ⇒ request timeout không bao giờ kích hoạt ⇒ slot kẹt vô hạn. Sửa: thêm `budget=` tính deadline tuyệt đối (`time.monotonic() + budget`) kiểm tra **đầu** mỗi vòng ⇒ trả về lỗi riêng (`"poll budget exceeded"`) thay vì lặp mãi. Bước thứ hai quan trọng không kém: khi bỏ rơi một việc bên ngoài còn **đang chiếm tài nguyên của bên đó** (ở đây: 1 slot đồng thời của platform, trần 7), thì phải **huỷ** nó (`DELETE /simulations/{id}` → 200, GET lại → 404), không phải chỉ quên nó.

**Reusable in:** Mọi lặp `while True` quanh một lời gọi mạng có thể trả "vẫn đang chạy" mãi (poll của provider, đọc queue, chờ job). Mẹo chẩn đoán: hỏi "nếu câu trả lời là **'chưa xong'** vô hạn, thì có gì đang bị giữ?" — ở đây là **slot của provider**, và câu trả lời (huỷ) là thứ làm cho trần có ý nghĩa thật.

**Reusable in (test):** `MockBrain` cần `do_DELETE` + một mode `stuck` trả `{"progress": 0.1}` + `Retry-After` mãi, đúng như platform thật — nếu không, test không dựng được kịch bản treo. Lưu ý khi viết test: poll một id **không tồn tại** là 404 ⇒ client đi vào nhánh retry 30 s ⇒ test chậm bất thường; phải POST trước để mock biết id.

**Sentiment:** 8 — mẫu lỗi "timeout mà không có budget" rất phổ biến, và việc thêm bước huỷ làm cơ chế chống treo có tác dụng thật thay vì chỉ dời vấn đề.

## 2026-11-17T16:06:31Z | code-technique | score: 5

**Where:** `main.py` (khối trước `# Bước 5 — mail`), `tests/test_service.py`, `tests/test_trigger_server.py`

**Pattern:** Dọn feature theo "đường vào" — xoá cả tầng code lẫn tầng test cùng lúc.

**Why:** Feature Cloudflare Tunnel có 3 hàm production + 10 test. Xoá hàm mà giữ test thì test chết; xoá test mà giữ hàm thì hàm thành dead code. Xoá cả hai và đổi tên file test cho khớp nội dung (`test_tunnel_and_service.py` → `test_service.py`) để tên file không còn trỏ tới feature đã chết.

**Reusable in:** mọi lần bỏ một feature khỏi hệ thống đã chạy thật — luôn kiểm tra 4 nơi: code production, test, tài liệu (`Docs/`), và CLI flag.

**Sentiment:** 5 — mẫu quen thuộc nhưng đáng nhớ vì dễ sót (tên file, docstring, cờ CLI).

## 2026-11-17T16:22:55Z | code-technique | score: 6

**Where:** `scripts/start_server.sh` (hàm `restart()` và `case` ở cuối file)

**Pattern:** Lệnh `restart` phải nhận ra *ai* đang giữ port trước khi dừng.

**Why:** Server có hai "chủ": `systemd` (unit `brain-trigger.service`) và chính script này (`setsid nohup` + `.brain/server.pid`). Chúng tranh cùng port 8770. Nếu `restart` chỉ gọi `stop` (đọc pid file) rồi `start`, thì khi systemd đang giữ port: `stop` không tìm thấy pid file của mình ⇒ không dừng được, `start` thấy server đã up ⇒ no-op ⇒ **code cũ vẫn chạy** và người dùng tưởng đã restart. Vì vậy `restart` kiểm tra `systemctl --user is-active` trước: nếu unit đang active thì `systemctl --user restart` và chờ `/health` trả lời; nếu không thì rơi về `stop` + `start` của script.

**Reusable in:** mọi script quản lý daemon mà tồn tại hai cơ chế giám sát cùng lúc (systemd vs. supervisor nội bộ, Docker vs. host).

**Sentiment:** 6 — lỗi "restart im lặng không làm gì" là loại bug nguy hiểm vì trông như đã thành công.

## 2026-11-17T19:02:07Z | code-technique | score: 8

**Where:** `main.py` (khối alias + wrapper) và `Functions/pipeline/pipeline.py` (`RunPipeline.__init__`)

**Pattern:** Chuyển code sang package khác mà **giữ nguyên seam của test** bằng alias (cùng object, không phải copy) + wrapper mỏng, kèm dependency injection cho các collaborator.

**Why:** Test suite dùng `main` như namespace API: nó patch `main.CatalogBuilder`, `main.SessionGuard`, `main.os`, `main.subprocess`, và gọi `main.parse_mail_knobs`, `main._run_the_pipeline`, `main._mail_summary`. Nếu code biến mất khỏi `main.py` mà không có alias, 114 test fail với `AttributeError`. Ba kỹ thuật giữ được tất cả:
1. **Alias của staticmethod**: `parse_mail_knobs = TriggerKnobs.parse` — cùng object, nên patch `main.parse_mail_knobs` hay patch trong package đều hiệu lực như nhau.
2. **Wrapper mỏng**: `_run_the_pipeline` gọi `RunPipeline(...)` — tên vẫn nằm ở `main` để test patch được.
3. **Constructor injection**: `RunPipeline(builder_class=..., expression_class=..., guard_class=..., summary=...)` — `main.py` truyền `CatalogBuilder`/`ExpressionBuilder`/`SessionGuard`/`_mail_summary` (chính là object mà test patch) tại call time, nên monkeypatch `main.CatalogBuilder` lan xuống package.

**Reusable in:** mọi lần tách `main.py` (entry point) ra package mà test đã viết theo kiểu "import main rồi dùng tên". Đặc biệt: stdlib monkeypatch (`main.os`, `main.subprocess`) patch object module toàn cục nên import vào `main.py` là đủ — không cần wrapper.

**Sentiment:** 8 — reviewer sẽ hỏi "tại sao còn giữ alias trong khi đã tách package"; câu trả lời là test contract, và nó đã được ghi vào docstring của `main.py`.


## 2026-11-18T01:42:00Z | code-technique | score: 4

**Where:** `main.py` (nhánh `--install-service`), `README.md`, `Docs/system/notify/notify.md`

**Pattern:** Hướng dẫn dạng lệnh shell chỉ nên có **một nguồn sinh**; nơi khác chỉ dẫn tới nguồn đó.

**Why:** `main.py --install-service` in ra 3 dòng lệnh tiếp theo, nhưng cùng 3 dòng đó lại bị chép lại trong `README.md` và `Docs/system/notify/notify.md` — ba bản có thể trôi lệch nhau khi unit đổi. Giữ `print` trong `main.py` (nơi sinh ra unit) làm nguồn duy nhất; hai tài liệu chỉ còn lệnh cài và một câu "lệnh này in ra 3 dòng hướng dẫn".

**Reusable in:** mọi lần một CLI tự in hướng dẫn tiếp theo (cài service, khởi tạo config, tạo token) — tài liệu không nên chép lại lệnh mà code đã in.

**Sentiment:** 4 — quy tắc dễ thấy nhưng dễ phạt; ba bản của cùng một lệnh là loại trôi lệch âm thầm.


## 2026-11-18T13:58:42Z | code-technique | score: 7

**Where:** `Functions/notify/watchers.py` (`SessionWatchdog._tick`, `_stop_the_run`), `main.py` (`PROACTIVE_MAX_FAILURES = 1`)

**Pattern:** Watchdog tự tắt vĩnh viễn sau M lần renew fail liên tiếp

**Why:** `_tick` gọi `force_login(fatal=False)` (block tới 240s chờ persona). Khi trả `None`, `failures += 1`; khi `failures >= max_failures` thì `self._disabled = True` + `_stop_the_run()` → `run_state.stop_gracefully("persona_timeout")`. Với `PROACTIVE_MAX_FAILURES = 1`, **một** lần click-miss là watchdog không bao giờ thử lại nữa — kể cả khi operator đã mở mail. Đây là cơ chế "fail-closed" được cài để tiết kiệm 25 login/ngày, nhưng hậu quả là một nhấp chuột chậm 5 phút giết luôn watchdog.

**Reusable in:** Mọi cơ chế retry có hạn mức budget nên tách "ngừng thử" (disabled) khỏi "dừng run" (halt) — và budget nên là *ngày* (đếm login), không phải *số lần liên tiếp* (mất trạng thái sau một nhịp tốt).

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao 1 lần thất bại là tắt luôn, trong khi budget 15 login/ngày dư rất nhiều?".

## 2026-11-18T14:50:00Z | code-technique | score: 8

**Where:** `Functions/notify/watchers.py` (`SessionWatchdog._tick`, `PersonaWatcher._alive`, `PersonaWatcher._may_send`), `Functions/auth/login.py` (`check_login`, `start_session`)

**Pattern:** Retry có backoff phải tách "mất một lần" khỏi "mất trạng thái"; và một link có vòng đời phải được kiểm tra sống/chết trước khi gửi lại.

**Why:** (a) Watchdog cũ tự `_disabled` sau 1 fail → không bao giờ thử lại. Mới: `failures += 1; return` — session cũ vẫn sống, watchdog ngủ `cooldown` rồi thử lại, không bao giờ halt run. (b) `PersonaWatcher` đánh dấu link đã gửi vào `self._sent` **chỉ khi SMTP nhận**; bị từ chối thì `_retry_at = now + RESEND_INTERVAL_SECONDS` để gửi lại, vì link chết sau 240s — mail server sập 4 phút sẽ giết run nếu không retry. (c) `_alive()` giữ mốc `time.monotonic()` đầu tiên thấy link; link già hơn `PERSONA_TIMEOUT_SECONDS` thì bỏ qua, tránh gửi link chết làm operator mất thời gian.

**Reusable in:** mọi watcher dựa trên file trung gian (`*.tmp`, `*.url`) — nên có cả "đã gửi", "gửi lại sau", và "còn sống không" thay vì một cờ `sent`.

**Sentiment:** 8 — reviewer sẽ hỏi "tại sao watchdog không dừng run khi renew fail?"; câu trả lời nằm ở việc session cũ vẫn còn hiệu lực, và budget 15 login/ngày mới là thứ thực sự giới hạn.

## 2026-11-18T15:12:00Z | code-technique | score: 7

**Where:** `Functions/notify/watchers.py` (`SessionWatchdog._tick`), `tests/test_watchdog_regression.py`

**Pattern:** Mốc thời gian của một backoff phải đặt **sau** thao tác có thời lượng biến thiên, không phải trước.

**Why:** `_last_attempt = now` được set **trước** `force_login()`, mà `force_login()` block tới `PERSONA_TIMEOUT_SECONDS` (240s) chờ operator xác nhận persona. Cooldown 1800s vì thế bị ăn mất 240s: lần thử kế tới đến sớm hơn 240s so với mức khai báo, và comment trong file lại mô tả ngược lại (nói tính từ cuối lần chờ). Đã chuyển `self._last_attempt = time.monotonic()` xuống **sau** `force_login()`.

**Reusable in:** mọi retry có backoff quanh một lời gọi không trả về ngay (HTTP timeout, subprocess, human-in-the-loop). Nguyên tắc: backoff tính từ lúc lời gọi **xong**, vì đó là lúc "đã thử xong một lần" có ý nghĩa.

**Sentiment:** 7 — lỗi kiểu này không bao giờ lộ ra khi test dùng mock trả về tức thì; chỉ lộ khi thao tác thật có độ trễ.

## 2026-11-18T17:05:00Z | code-technique | score: 8

**Where:** `main.py::RunLogic.drain_dispatcher`, `Functions/constants.py` (`SUBMIT_DRAIN_TIMEOUT_SECONDS`, `SUBMIT_POLL_BUDGET_SECONDS`), `Functions/submit/dispatcher.py::_run_slot`, `Functions/submit/brain_api.py::poll_simulation`

**Pattern:** Hai tầng trần thời gian lồng nhau phải **thỏa mãn thứ tự**, nếu không tầng ngoài sẽ hết trần trước tầng trong và làm tầng trong **vô hiệu**.

**Why:** `poll_simulation` có budget 5400 s; khi hết, `dispatcher._run_slot` gọi `cancel_simulation` (DELETE /simulations/{id}) để giải phóng slot đồng thời của platform. Nhưng `drain_dispatcher` chỉ chờ `SUBMIT_DRAIN_TIMEOUT_SECONDS` = 900 s rồi bỏ các slot (daemon thread) và thoát. Với 900 < 5400, tầng drain luôn **hết trần trước** khi poll budget kịp hết hạn ⇒ nhánh cancel không bao giờ chạy ⇒ simulation treo vẫn nằm trên platform. Chứng minh bằng script thật với mock platform (`stuck` mode): `DELETE /simulations calls: 0`, `simulations still alive on the platform: 1`. Điều kiện để tầng ngoài hữu ích: **trần của tầng ngoài ≥ trần của tầng trong** (theo cùng đơn vị, cùng mốc thời gian), hoặc tầng ngoài phải chủ động huỷ phần việc còn treo của tầng trong.

**Reusable in:** mọi chuỗi "trần ngoài bao trùn trần trong": timeout của HTTP client vs timeout của hàng đợi; deadline của job vs deadline của cụm; drain của worker pool vs timeout của từng task. Nguyên tắc: **trước khi tuyên bố một cơ chế "chống treo" là có hiệu lực, phải kiểm tra nó có thật sự được gọi trong điều kiện mà nó sinh ra** — ở đây nhánh cancel chỉ chạy khi budget hết hạn, mà budget không bao giờ kịp hết hạn.

**Sentiment:** 8 — cơ chế chống treo tồn tại, có test riêng (`tests/test_anti_hang.py`), và vẫn **không hoạt động** trong đúng kịch bản nó sinh ra; reviewer sẽ hỏi ngay khi đọc luồng drain.

## 2026-11-18T17:53:30Z | code-technique | score: 8

**Where:** `Functions/submit/dispatcher.py::cancel_pending`, `main.py::RunLogic.drain_dispatcher`, `Functions/submit/brain_api.py::poll_simulation`, `Functions/submit/dispatcher.py::_run_slot`

**Pattern:** Khi một tầng bảo vệ bên ngoài hết trần **trước** tầng trong, tầng ngoài phải **chủ động dọn** phần việc còn treo của tầng trong — và phải **giữ claim** để mỗi đối tượng chỉ được ghi một lần.

**Why:** `SUBMIT_DRAIN_TIMEOUT_SECONDS` (900 s) < `SUBMIT_POLL_BUDGET_SECONDS` (5400 s) ⇒ nhánh huỷ nằm trong poll không bao giờ chạy. Cách sửa: `drain()` trả `False` ⇒ `cancel_pending()` lấy claim (`registry.complete()`) **trước**, rồi mới `DELETE`; slot đang poll cùng lúc thua claim ⇒ không viết row thứ hai. `poll_simulation` cũng phải trả về ngay khi gặp 404 (simulation đã bị huỷ ⇒ GET sau là 404), nếu không nó quay vòng tới hết budget trên một simulation vĩnh viễn không trả lời.

**Reusable in:** mọi cặp "trần ngoài bao trùn trần trong" — timeout HTTP client vs timeout hàng đợi, deadline job vs deadline cụm, drain worker pool vs timeout từng task. Nguyên tắc: **tầng ngoài không được bỏ rơi tài nguyên của tầng trong** (ở đây là slot đồng thời của platform), và **claim phải được lấy trước khi hành động** để không có hai row cho một alpha.

**Sentiment:** 8 — reviewer sẽ hỏi "nếu drain hết trần và slot vẫn đang poll, ai viết row?"; câu trả lời nằm ở thứ tự claim → cancel → write.

## 2026-11-18T17:53:30Z | code-technique | score: 7

**Where:** `Functions/trigger/process.py::default_lock_path`, `Functions/notify/watchers.py::SessionWatchdog.__init__`

**Pattern:** Default argument của hàm được **đánh giá một lần, lúc import** — nên một hằng số cấu hình đặt trong default-arg bị **đóng băng** và không còn phản ánh giá trị đang chạy.

**Why:** `RUN_LOCK_PATH = const.STATE_DIR / "run.lock"` ở cấp module ⇒ đường dẫn đóng băng lúc import; test monkeypatch `const.STATE_DIR` sẽ không đổi nó ⇒ lock ghi vào `.brain/` thật. Tương tự `threshold=const.WATCHDOG_RENEW_THRESHOLD_SECONDS` trong `SessionWatchdog.__init__`. Cả hai đã chuyển sang giải ở **call time** (`default_lock_path()`; `threshold=None` → đọc `const` trong `__init__`).

**Reusable in:** mọi hằng số cấu hình (`const.*`, env var, path) dùng làm default-arg — đặc biệt trong codebase có test monkeypatch hằng số. Nguyên tắc: **default-arg chỉ nên chứa hằng số thật sự bất biến**; hằng số cấu hình phải đọc ở call time.

**Sentiment:** 7 — loại lỗi này không bao giờ lộ ra khi test truyền tham số tường minh, và hậu quả là **ghi vào thư mục thật của máy** giữa lúc test.

## 2026-11-19T09:56:00Z | code-technique | score: 7

**Where:** `Functions/constants.py::OUTCOME_CSV_PATH`, `Functions/submit/dispatcher.py::_run_slot` / `cancel_pending`

**Pattern:** Phân loại kết quả theo **câu hỏi "ngày mai có gì để submit không"**, không theo "lỗi hệ thống hay lỗi alpha".

**Why:** `outcome` trong project này gộp 2 trục: *ai sai* (hệ thống / chính sách / alpha) và *còn gì để làm tiếp*. `submitable.csv` là file của trục thứ hai: mọi dòng trong đó là một alpha **đã tồn tại** với `alpha_id`, chỉ đang chờ quota hoặc hệ thống submit. Gộp "simulation bị xoá" (không có alpha) vào cùng outcome `submit_error` đã vi phạm contract đó ⇒ 2 dòng rỗng mọi chỗ nằm trong file mà người vận hành sẽ mở ra để submit.

**Reusable in:** Mọi taxonomy kết quả có file đầu ra theo "trạng thái hành động". Quy tắc: **một dòng trong file "để làm tiếp" phải mang đủ thông tin để làm tiếp** (ở đây là `alpha_id`). Dòng nào không mang được ⇒ sang nhánh "hết việc". Và **câu trong `reason` phải kiểm được bằng dữ kiệu**: "Thử lại ngày mai" chỉ đúng nếu ngày mai có cái gì đó để thử lại.

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao dòng này không có `alpha_id` mà lại nằm trong file submitable"; câu trả lời là outcome taxonomy gộp hai trục.

## 2026-11-19T09:56:00Z | code-technique | score: 8

**Where:** `Functions/submit/dispatcher.py` (3 nhánh ghi row), `Functions/constants.py::OUTCOME_REASON` / `OUTCOME_CSV_PATH`

**Pattern:** Outcome mới phải được thêm vào **cả ba** chỗ cùng lúc: `OUTCOME_REASON` (reason mặc định), `OUTCOME_CSV_PATH` (file đích), và **map trong test** (`tests/conftest.py`, `tests/test_submit_smoke.py::CSVS`, `tests/test_scenario_offline.py`).

**Why:** `OUTCOME_CSV_PATH` được monkeypatch trong fixture của test (map được build lúc import), nên thêm outcome mới vào `constants.py` mà quên test map ⇒ `KeyError` trong `result_store.save_results` (`self.outcome_csv_path[outcome]`). Ba map này phải khớp nhau, và không có test nào bắt được sự lệch đó nếu outcome mới không xuất hiện trong test nào.

**Reusable in:** Mọi taxonomy có "key → file" và được dựng lại ở nhiều nơi (hằng, fixture, mock). Mẹo: khi thêm một key mới, grep chính xác tên key đó trong toàn repo trước khi chạy test — 3 map phải cùng lúc.

**Sentiment:** 8 — lỗi "thêm key thiếu ở map thứ hai" là loại lỗi mà test suite xanh vẫn không bắt được.

## 2026-11-19T16:30:00Z | code-technique | score: 9

**Where:** `Functions/submit/dispatcher.py` (`_run_slot`, `drain`, `_cancel_expired`), `Functions/submit/brain_api.py::poll_simulation`, `Functions/constants.py`

**Pattern:** **Deadline phải trỏ về đúng vật thể nó bảo vệ — dùng `posted_at` (monotonic) làm mốc riêng cho từng simulation, không dùng mốc chung của drain.**

**Why:** Deadline chung của drain là deadline **tương đối** với từng simulation: càng được POST muộn thì càng bị cắt sớm. Run thật 2026-11-19: drain bắt đầu 10:16:47 với trần 900 s ⇒ deadline 10:31:47; alpha POST lúc 10:22:16 (9.5 phút) và 10:25:08 (6.6 phút) bị huỷ, trong khi p50 của platform là 7 phút ⇒ **2 alpha khoẻ bị giết**. Sửa: `item["posted_at"] = time.monotonic()` lúc POST; `poll_simulation(budget=…)` nhận **phần đời còn lại** của chính simulation đó; `drain()` gọi `_cancel_expired()` mỗi vòng để huỷ đúng cái nào quá hạn.

**Reusable in:** Mọi hàng đợi có deadline: job queue, connection pool, retry loop, worker slot. Nguyên tắc: **deadline tính từ mốc riêng của đối tượng** (`enqueued_at`, `opened_at`), không từ mốc của hàng đợi — trừ khi bạn *cố ý* muốn "dưới tải cao thì bỏ việc mới" (đó là một chính sách khác, phải nói rõ). Mẹo phụ: trần của một vòng lặp nên kiểm **sau** khi nhận kết quả "đang chạy", không phải trước request — nếu không, kết quả đã có sẽ bị bỏ qua.

**Sentiment:** 9 — đây là loại lỗi mà không thấy được trong diff: code đúng, test xanh, nhưng **deadline của người này bị áp cho người khác**. Reviewer sẽ hỏi "tại sao alpha 6 phút bị huỷ" và phải đào tới timeline mới hiểu.

## 2026-11-19T16:30:00Z | code-technique | score: 7

**Where:** `Functions/submit/dispatcher.py::_cancel_expired`

**Pattern:** **Lấy claim TRƯỚC, hành động SAU** — và hành động bên ngoài (HTTP DELETE) không được nằm trong critical section.

**Why:** `_cancel_expired()` chạy trong vòng `drain()` — cùng lúc với các slot đang poll. Nếu nó `DELETE` trước rồi mới lấy claim, thì slot đang poll simulation đó sẽ thấy 404 và tự viết row ⇒ **hai row cho một simulation**. Thứ tự đúng: `registry.complete()` (claim) → `cancel_simulation()` (DELETE) → `save_failure()` (row). Claim đảm bảo chỉ một bên viết row.

**Reusable in:** Mọi cơ chế "thu hồi tài nguyên mà người khác đang giữ": lease hết hạn, retry sau timeout, failover. Nguyên tắc: **claim phải là thao tác đầu tiên**, và phần I/O chậm (HTTP, ghi đĩa) nên nằm **ngoài** lock nếu có thể — ở đây `save_failure` vẫn giữ `self._lock` vì nó ghi file CSV dùng chung.

**Sentiment:** 7 — "claim trước, hành động sau" là mẹo nhỏ nhưng cứu khỏi double-write; đã có tiền lệ ở `cancel_pending` (2026-11-18) nênnay áp lại cho deadline riêng.

## 2026-11-19T17:26:30Z | code-technique | score: 8

**Where:** `Functions/submit/brain_api.py` — `submit_alpha()`, helper `retry_after_seconds()`, `is_permission_denied()`, `verify_submitted()`

**Pattern:** `allow_redirects=False` trên mọi POST có side-effect, và một lớp xác minh độc lập sau khi HTTP báo "ok".

**Why:** `requests` mặc định `allow_redirects=True`. Với `POST /alphas/{id}/submit` trả `303`, client **không bao giờ nhìn thấy 303** — nó đi theo `Location` và biến POST thành GET. Đo trên server cục bộ: `POST` → `GET` trên đích, `history=[303]`. Nhánh xử lý 303 trong code cũ là **dead code**. Tệ hơn: `Location` thật đã được quan sát với `http://` trên port 443, và redirect sang host khác mang theo cookie session.

**Reusable in:** Mọi POST không idempotent (submit, POST /simulations, POST /authentication). Quy tắc chung: **HTTP status là gợi ý, không phải verdict** — nếu endpoint có một cách đọc trạng thái độc lập (ở đây là `GET /alphas/{id}` → `status`/`stage`/`dateSubmitted`), hãy dùng nó để quyết định, đừng dùng status code.

**Sentiment:** 8 — "status code ≠ verdict" là mẹo tổng quát, và ở đây nó còn bảo vệ quota 4/ngày; bug 303 đã được chứng minh bằng test fail khi bỏ fix.

## 2026-11-19T17:26:30Z | code-technique | score: 6

**Where:** `tests/test_submit_contract.py::test_every_http_call_carries_a_timeout`

**Pattern:** Test timeout bằng cách chặn `session.request` và đọc `kwargs["timeout"]`, thay vì assert trên hằng số.

**Why:** Assert `const.SESSION_REQUEST_TIMEOUT_SECONDS > 0` là test **rỗng** — nó xanh cả khi fix bị bỏ. Test thật phải chứng minh **request đi ra** có mang timeout: một session giả ghi lại `kwargs` rồi ném, và test kiểm tra giá trị đã ghi.

**Reusable in:** Mọi thay đổi về cách một HTTP request được tạo ra (headers, timeout, allow_redirects). Kỹ thuật chung: **test hành vi của lớp trung gian**, không test hằng số mà nó dùng.

**Sentiment:** 6 — kỹ thuật test nhỏ, nhưng nó bắt được loại test rỗng tự dễ tạo ra.

## 2026-11-19T20:38:55Z | code-technique | score: 8

**Where:** `Functions/generation/expression_builder.py::ExpressionBuilder.operator_count`

**Pattern:** Đếm operator theo cách platform chấm: đếm lời gọi hàm (`name(`) **cộng** toán tử infix (`+ * / > < <= >= !=`), sau khi gỡ comment `/* */`, chuỗi literal, và tên keyword-argument/assignment.

**Why:** Bộ đếm cũ chỉ đếm lời gọi hàm, nên lệch với `operatorCount` của platform theo cả hai chiều: thiếu (bỏ qua infix) và thừa (đếm sai operator render lại argument như `sqrt`, `trade_when`, `group_*`). Đo lại trên toàn bộ 493 alpha đã lưu (`results/*/alphas/*.json`): residual **0/493**. Đây là cách hiệu chỉnh một bộ đếm không có tài liệu: lấy con số server trả về làm chuẩn, rồi đo lại cho tới khi khớp tuyệt đối.

**Reusable in:** Bất kỳ chỗ nào cần đo "chi phí expression" của BRAIN — ngân sách `OPERATOR_LIMIT`, ước lượng chi phí, hay kiểm tra một expression đã sinh có vượt limit không.

**Sentiment:** 8 — bộ đếm đúng là điều kiện tiên quyết của mọi thay đổi "phong phú hơn": sinh giàu hơn mà đếm sai thì chỉ tốn slot.

## 2026-11-19T20:39:10Z | code-technique | score: 7

**Where:** `Functions/generation/expression_builder.py::ExpressionBuilder._leaves` + `_contrasting_leaf` + `_carries_family`

**Pattern:** Ràng buộc *cấu trúc* của cây bằng thông tin mang theo node: mỗi node giữ `fields: set[str]` (tập field mà subtree đó đọc); lá có field trùng lá khác thì bắt buộc mang transform của một family khác; hai node có `fields` giao nhau thì join bằng toán tử tương phản với xác suất 0.7.

**Why:** Ràng buộc "hai lá không được giống nhau" không thể kiểm bằng so sánh text sau khi dựng — phải ràng buộc *trong lúc* dựng. Giữ tập field trên từng node làm thông tin đó đi theo subtree, nên điều kiện "cùng đọc một field" kiểm được ở mọi cấp join, không chỉ ở cấp lá.

**Reusable in:** Mọi quy tắc "trong expression này, hai phần không được lặp nhau" — dùng chung kỹ thuật mang tập khóa theo node, rồi ràng buộc ở nơi hai node gặp nhau.

**Sentiment:** 7 — kỹ thuật gọn, chặt, và ngăn được một lớp lỗi (expression hằng số) mà kiểm tra hậu kỳ rất khó thấy.

## 2026-11-19T20:52:00Z | code-technique | score: 8

**Where:** `Functions/generation/expression_builder.py::ExpressionBuilder._leaves` / `_contrasting_leaf`

**Pattern:** Quyết định có tính chất "lặp lại phần tử" phải rút **ở nơi có đủ thông tin để kiểm tra kết quả**, không phải ở nơi tiện tay. Ở đây: rút "lá nào lặp field" trong `draw_fields` (chỉ có danh sách id) là sai — ngân sách operator quyết định lá lặp có lấy được transform riêng hay không, nên quyết định phải nằm ở `_leaves` (nơi dựng lá). Sau đó **kiểm tra bằng chứng cứu**: lá lặp phải (a) mang transform đúng family và (b) render khác lá gốc; nếu không thì lá đó đọc field riêng.

**Why:** Bản đầu sinh `divide(vec_stddev(f), vec_stddev(f) + vec_stddev(f) + 0.0001)` — expression hằng số, 0/992 alpha lịch sử có dạng này nên rất dễ lọt vào corpus mà không ai thấy. Regex kiểm trên text (`(\w+\([^()]*\))\s*,\s*\1`) **không bắt được** vì hai lá nằm ở hai vị trí khác nhau trong cây; phải so trên *tree*.

**Reusable in:** Mọi generator sinh cấu trúc (expression, prompt, chương trình) — quy tắc chung: **ràng buộc cấu trúc phải được kiểm trên cấu trúc, không phải trên bề mặt của nó**, và ràng buộc phải kèm đường lùi (fallback) an toàn.

**Sentiment:** 8 — lỗi này âm thầm, không ai thấy bằng mắt, và chỉ lộ ra khi đo bằng cách kiểm đúng bản chất.

## 2026-11-20T00:22:00Z | code-technique | score: 8

**Where:** `Functions/generation/expression_builder.py::ExpressionBuilder.operator_count`

**Pattern:** Bo dem operator phai kiem tren CA hai dang: dang raw (nested, khong bien) va dang readable (co assignment). Kiem chi mot dang la du de sai.

**Why:** Do 85/85 mau co raw count == readable count, nhung do khac nhau. Ly do: `divide` render argument `x` hai lan (`divide(x, y + x + 0.0001)`), nen raw dem `x` hai lan con readable dem mot (bien hoa). Do do budget tren raw co xu huong *phong* so voi platform, va mau nao co `divide` se bi thiet ke nhieu hon can.

**Reusable in:** Bat ky bo dem nao phai khop mot bo dem cua ben ngoai (platform, compiler) — luon kiem tren ca hai dang duoc submit.

**Sentiment:** 8 — la loi im lang, chi lo ra khi do ca hai dang.


## 2026-11-20T11:13:00Z | code-technique | score: 7

**Where:** `Functions/generation/expression_builder.py` — `ExpressionBuilder._leaves` / `_contrasting_leaf`.

**Pattern:** Khi một lá lặp lại field của lá khác, **chi phí operator của cây lặp phải được tính hai lần** — vì text FASTEXPR render nó hai lần (`divide(x, y + x + 0.0001)` render `x` hai lần), và platform đếm trên text.

**Why:** `operator_count` đếm trên text, không đếm trên cây. Lặp field làm tăng chi phí thật, không phải chi phí ảo. Đo trên 600 alpha sinh: tỷ lệ expression có lặp field = **0.236**; trong số đó, chi phí operator của cây lặp có median **3** (max 5) — nghĩa là trung bình mỗi expression có reuse tốn thêm ~3 operator trong 14 operator budget, tức ~21% ngân sách.

**Reusable in:** mọi nơi ước lượng ngân sách operator khi cây có node dùng chung. Kỹ thuật đo: duyệt `profile["tree"]`, gom node có `level == "leaf"`, đếm theo `fieldid`.

**Sentiment:** 7 — không phải bug (budget vẫn đúng, chỉ phí đúng), nhưng là con số reviewer sẽ hỏi khi đọc phần "reuse field" trong thiết kế generator.


## 2026-11-20T11:45:00Z | code-technique | score: 8

**Where:** `Functions/generation/expression_builder.py` — `ExpressionBuilder._contrasting_leaf` / `_leaves`.

**Pattern:** Khi thêm tính năng "một lá lặp lại field của lá khác", phải đo **tỉ lệ lá lặp thực sự mang transform khác family**, không chỉ đo tỉ lệ có lặp field.

**Why:** Đo trên 1000 alpha sinh:
- 252 alpha có lặp field (25.2 %).
- Trong đó **90/252 = 35.7 %** có ít nhất một lá **hoàn toàn trống** (0 operator), và 90/504 = **17.9 %** lá lặp là trống.
- Cặp family của hai lá lặp: phổ biến nhất là `() × (CROSS_SECTIONAL,)` 55 và `(CROSS_SECTIONAL,) × ()` 49 — tức lá lặp thường **rơi về field thô**, không phải "hỏi field một câu hỏi khác".
- Hai lá lặp **không bao giờ** có cùng operator cuối (1/310, 0.3 %) → không có alpha hằng số do lặp.
- Join giữa hai nhánh có field chung: **117/158** dùng `subtract`/`divide`; **0** trường hợp dùng contrast trên field **không** lặp → cơ chế không "trúng nhầm".

**Reusable in:** mọi tính năng sinh expression dựa trên việc lặp lại input. Đo tỉ lệ *degenerate* (nhánh rơi về dạng thô) mới biết tính năng có thực sự tạo ra đa dạng hay không.

**Sentiment:** 8 — không phải bug (không có alpha hằng, không có contrast giả), nhưng là con số phải nói ra khi mô tả tính năng "field reuse" trong paper: 1/3 số alpha có reuse có một nhánh thô.

## 2026-11-20T14:06:00Z | code-technique | score: 8

**Where:** `Functions/utils/random.py` — `IntegerSampler.buckets` / `FloatSampler.buckets` / `FloatSampler.sample`

**Pattern:** "Balanced" bucket draw gives every **bucket** an equal probability, not every **point** of the range an equal probability — the bucket *widths* are uneven on purpose.

**Why:** This is the one piece of the randomness contract that is easy to misread, and the docstrings contradict each other:

- `IntegerSampler.buckets` cuts the range at its quintiles: (1,252) splits into widths 5/17/44/60/126 days = 2.0 / 6.7 / 17.5 / 23.8 / 50.0 % of the range, but the drawn **mass** per bucket is 19.9 / 20.0 / 19.9 / 19.8 / 20.4 %.
- `FloatSampler.buckets` does the same on a float range. Measured for (0.01, 0.04): widths 2.0 / 6.7 / 17.5 / 23.8 / 50.0 %, mass 18.4 / 21.7 / 19.7 / 19.8 / 20.3 %.

Two traps this creates:

1. **The `FloatSampler` docstring is wrong.** It says "each bucket covers a fifth of the range, so each carries the same probability" — the second half is true, the first half is false (the buckets cover 2.0 / 6.7 / 17.5 / 23.8 / 50.0 %). `IntegerSampler`'s docstring states the same wrong claim.
2. **A narrow range collapses towards its low end.** `FloatSampler.buckets(0.01, 0.02)` cuts at 0.0102 / 0.0109 / 0.0126 / 0.0150, so a *balanced* draw on the MOD truncation band has mean 0.01273 while a *uniform* draw on the same band has mean 0.01501. The balanced draw puts 41.9 % of its mass at or below 0.011 against 10.8 % for uniform.

**Reusable in:** any code that picks a *parameter band* (decay, truncation, window) and wants a uniform prior over the band. If the intent is "flat over the parameter", use `distribution="uniform"`; "balanced" means "flat over the *horizon quintiles*", which deliberately over-weights the short horizon.

**Sentiment:** 8 — the docstrings state the opposite of what the code does, and the consequence (a truncated band skews low) is invisible unless the buckets are printed.

## 2026-11-20T14:37:00Z | code-technique | score: 8

**Where:** `Functions/utils/random.py` (`IntegerSampler.buckets`, `FloatSampler.buckets`, both `sample` docstrings); `Functions/generation/expression_builder.py` (`_draw_truncation`); `Functions/generation/operator_builders.py` (stream constants); `main.py` (`RunLogic.draw_scope`)

**Pattern:** A "balanced" sampler is flat over its BUCKETS, not over its values. The buckets are the quintiles of a 252-trading-day year, so they cover 2.0 / 6.7 / 17.5 / 23.8 / 50.0 % of the range and each carries 20 % of the mass. The consequence on a narrow band is severe: over (0.01, 0.02) the first bucket is 0.0100-0.0102 and already holds 20 % of the draws.

**Why:** The docstrings said "each bucket covers a fifth of the range" and "every point of the range is equally likely", both of which are false. A reader who believed them would draw `uniform` to get a flat prior over the parameter — and get the opposite of what the code does. The fix is to state the bucket widths and the consequence at every place the term is used.

**Reusable in:** any parameter band drawn with `distribution="balanced"`. The rule to remember: *balanced means "flat over the horizon quintiles"*, so it over-weights the short end; if the intent is "flat over the parameter", ask for `"uniform"`.

**Sentiment:** 8 — the code was right and the description was wrong, which is the hardest kind of defect to see, because the wrong description is what a reviewer reads.

## 2026-11-20T14:38:00Z | code-technique | score: 8

**Where:** `Functions/generation/operator_builders.py` (`MatrixBinary`, `MatrixUnary`, `Group` stream constants), `Functions/generation/expression_builder.py` (`ExpressionBuilder` stream constants), `main.py` (`RunLogic` scope streams)

**Pattern:** The entropy stream is the second coordinate of the RNG: `np.random.default_rng([seed, stream])`. Two draws that share a stream and a seed replay the **same number**, even from different ranges. So a stream number is a globally unique identifier, not a local counter.

**Why:** The module had three overlapping namespaces (`MatrixBinary` 1-9, `MatrixUnary` 1-35, `Group` 1-18, `ExpressionBuilder` 1-3) plus thirteen builder draws left on the sampler's default stream 0. Under `seed=None` every call draws fresh OS entropy, so nothing was wrong in production — the trap only opened the day somebody pinned a seed. `Docs/platform/catalog/all-operators.md` had already recorded one instance of it as a known hazard.

**Reusable in:** every module that draws from a seeded RNG. Two rules: (1) give each draw its own stream, globally unique; (2) never leave a draw on the default stream — name it, so a reviewer can see it. `tests/test_entropy_streams.py` enforces both by reading the `*_STREAM` constants off the classes and failing on a collision, and by parsing the source for a `Sampler.sample(...)` call that names no stream.

**Sentiment:** 8 — a silent wrong-answer class that only appears under a configuration nobody was using yet.

## 2026-11-20T14:39:00Z | code-technique | score: 7

**Where:** `Functions/generation/expression_builder.py` (`RunLogic`-style scope draw in `main.py`)

**Pattern:** One scope per run, not one per alpha. `RunLogic.draw_scope` draws region → (region, delay) pair → universe **once**, at step 5 of the pipeline, and every worker of that run builds its alphas against that single scope.

**Why:** This is what made `results/2026-11-20/failed_submit.csv` show 47 alphas all in `TOP3000`, and it looks exactly like a broken sampler. It is not: a 20 000-draw test of `draw_scope` gives `MINVOL1M` 25.3 %, `TOPDIV3000` 25.1 %, `MINVOL10M` 24.9 %, `TOP3000` 24.7 %, and the archive shows other universes in the other days' runs (2026-11-15 had three, 2026-11-19 was 100 % `TOPDIV3000`). The CSV was also cross-checked against the platform payload of every alpha — zero mismatches over all six days.

**Reusable in:** whenever a per-run draw is mistaken for a per-item draw. The check that settles it: compare the CSV against the platform payload of the same alphas, and look at a second run before suspecting the sampler.

**Sentiment:** 7 — the suspicion was wrong as a bug but led to a real measurement (that `TOP3000` is the worst of the four universes to submit into: `P(sharpe >= 1.58)` is 0.46 % against 2.3-3.2 % for the `MINVOL*` ones, Fisher p = 0.0398).

## 2026-11-20T15:07:24Z | code-technique | score: 9

**Where:** `main.py` (`RunLogic.generate_alphas`), `Functions/pipeline/pipeline.py` (`StopHandler`, `RunPipeline.run`)

**Pattern:** A `with ProcessPoolExecutor(...)` block answers an exception with a WAIT, not with an end. `__exit__` calls `shutdown(wait=True)`, which waits for every task that is already running in a worker and — without `cancel_futures` — even starts the ones that were still pending. A `SystemExit` raised in the middle of the generation therefore unwinds into a wait of minutes.

**Why:** measured on the real pool (16 workers, 90 tasks, 30 s per task): `shutdown(wait=True)` did not finish within 105 s; `kill_workers()` followed by `shutdown(wait=True, cancel_futures=True)` finished in **0.0 s**. The SIGTERM of the run arrives exactly in that window, so "stop the run" was answered by waiting for the alphas the operator had just cancelled. Three fixes had to go together, because each alone leaves the other path open:

- `pool.kill_workers()` when an exception is unwinding the generation — the expressions being built were never posted, so nothing the operator asked for is lost by dropping them;
- `shutdown(wait=True, cancel_futures=True)` always — the pending tasks must not be *started* on the way out;
- the halt check moved BEFORE the first `pool.submit` — the check inside the `as_completed` loop comes too late, because the workers have already picked the tasks up by then.

**Reusable in:** every pool in the codebase; and more generally, every `with` block whose `__exit__` waits. The general lesson: the cost of an exception is decided by the `__exit__` of the block it unwinds through, not by the exception itself.

**Sentiment:** 9 — it changed the behaviour of the operator's "stop" and it is invisible in the diff of the stop handler alone.

## 2026-11-20T15:07:24Z | code-technique | score: 7

**Where:** `Functions/pipeline/pipeline.py` (`StopHandler.__init__`), `main.py` (`_install_stop_handler`, `main`)

**Pattern:** The stop handler carries a `RunState` of its own when the notify feature is off. Without it there was nothing for the generation to watch, so a plain `main.py` run could not be stopped at all.

**Why:** the notify bundle owns the run state (`notify.run_state`), and the pipeline only passed it down when `notify is not None`. A run without the feature — the plain `python main.py` — therefore had `run_state=None` all the way down, and the SIGTERM could not cancel anything. The handler now creates the state when there is no bundle, and `main()` hands it to the pipeline.

**Reusable in:** any optional feature that owns the state the rest of the run watches. The state has to be created by the component that can stop the run, not by the component that happens to be enabled.

**Sentiment:** 7 — the run and the feature had different stop paths, and only one of them was tested.

## 2026-11-20T15:21:22Z | code-technique | score: 8

**Where:** `config/universe-weights.yaml`, `Functions/catalog/universe_weights.py`, `scripts/measure_universe_weights.py`, `main.py` (`RunLogic.draw_universe`)

**Pattern:** A measurement that a sampling distribution depends on belongs in a file, next to the snapshot it was measured from — not in a constant of the module that reads it. The file is written by a script, so the numbers have a provenance and can be regenerated.

**Why:** the first version put `GATE_RATES = {"MINVOL10M": (2, 88), "TOP3000": (2, 437)}` and `WEIGHTED_REGION = "GLB"` in `main.py`. It worked for the region and the two universes the archive happened to cover, and it was wrong for every other one: a new universe of GLB, or any other region, would have needed a source change. The file fixes the shape of the problem: the rule ("weight by the measured mean; uniform where there is no measurement") is written once and holds for every region and every universe, and the numbers are data.

**Reusable in:** every place a sampling distribution depends on a measurement — the operator modes, the neutralizations, the universe draw. The three rules to keep: (1) the file holds the RAW measurement, not the normalised weight, because the normalisation depends on the set of candidates and that set changes; (2) a category with no measurement is not removed, it shares the mean of the measured ones; (3) a group with no measurement at all (a region) is uniform — a weight that is not measured is a guess.

**Sentiment:** 8 — the shape of the fix (a rule that holds for every case) matters more here than the numbers, which will be measured again anyway.

## 2026-11-20T15:46:18Z | code-technique | score: 6

**Where:** `Functions/catalog/universe_weights.py`

**Pattern:** A module that only reads a file and maps it needs two functions, not a class. The cache is `lru_cache` on the reader, the rule is a plain `def`, and the caller imports the function.

**Why:** the first version was a class with `__init__`, `measured()`, `_read()` and `weights()` — 87 lines for what is 40 lines of logic. Two things were dead weight: `measured()` was public but no caller outside the module used it (the caller wants the *normalised* weights, not the raw measurement), and the class held no state that the module-level cache could not hold. `Rule 03` says a class is for stateful components; this one had a path and a cache, and neither needs an instance.

**Reusable in:** every "read a config file and apply a rule" module of the codebase. The test that settles it: if the caller can be written as `f(region, universes)` with the path as a default argument, the class is not needed — and the tests get simpler too, because a path can be passed per test instead of a class being constructed.

**Sentiment:** 6 — the behaviour was right and the shape was wrong; a reviewer would have asked why the class existed.

## 2026-11-20T16:00:16Z | code-technique | score: 6

**Where:** `main.py` — `RunLogic.draw_scope`

**Pattern:** Uniform categorical draw on a dedicated entropy stream.

**Why:** `IntegerSampler.sample((0, len(universes) - 1), None, RunLogic.SCOPE_UNIVERSE_STREAM)` draws an index into the pair's universe list. Uniform by construction, one integer draw, no bucket table, no config file, no re-normalisation — and the same stream (82) as before, so a seeded run still replays.

**Reusable in:** any categorical scope draw in the pipeline (region, delay, data field families). The rule: if the category set has no measured ordering, draw an index; do not build a weight table.

**Sentiment:** 6 — the trivial version of a mechanism that had grown a measurement file, a YAML config and a normalisation step.

## 2026-11-20T17:41:00Z | code-technique | score: 8

**Where:** `Functions/generation/expression_builder.py` — `ExpressionBuilder._draw_universe`, `_pools_of`, `draw_fields`

**Pattern:** Move a scope draw down to the level of the object that carries it, and keep the pool lookup keyed by that scope.

**Why:** The universe used to be drawn once per run and threaded through `scope["universe"]`, which forced every alpha of the run onto one book. Moving the draw into `draw_fields(n)` — the place where the fields are drawn — makes the universe a per-alpha quantity by construction: `draw_fields` returns `(field_types, field_ids, universe, drawn)`, and `build(..., universe=universe)` writes it into `profile["scope"]["universe"]`, so the payload, the result store and the display all read the same value that the fields were drawn from. The pools follow the same move: `self.pools` became `{universe: {field_type: count}}` for every universe of the pair, and the pool of the drawn universe is the one that caps the field count.

**Reusable in:** every scope that is drawn per object rather than per run — the group field (drawn per alpha, not once in `__init__`, because a field of one universe may not exist in another), the neutralization (drawn per alpha, because `COUNTRY` only exists for ASI/EUR/GLB). The test: if a value can differ between two objects of the same run, it must not be stored on the run.

**Sentiment:** 8 — the rule generalises, and the failure it prevents (a whole run on one book) was invisible in the diff.

## 2026-11-24T05:57:00Z | code-technique | score: 7

**Where:** `Functions/submit/dispatcher.py` — `SubmitDispatcher._process_completed`

**Pattern:** Replace a multi-step irreversible action with a single verdict call, and let the outcome taxonomy carry the rest.

**Why:** The old chain was `check_submission()` → `submit_alpha()` → poll `GET /alphas/{id}/submit` → `verify_submitted()` → quota commit. Removing the submit half collapses it to `check_submission()` → record `passed_check`. The quota bookkeeping (reserve before the action, commit on success, release on failure) existed only to bound an action that consumed a scarce platform resource; with no submit, there is nothing to reserve, so the whole three-phase lifecycle disappears and the dispatcher no longer needs to know about quotas at all.

**Reusable in:** any pipeline that owns an irreversible remote action. The rule: the bookkeeping that guards a scarce resource is dead weight once the action is gone — delete it rather than leaving it at zero. The same applies to `MockBrain` (its `/submit` route existed only to serve the deleted path) and to the progress display (a "submitted" counter has no meaning without a submit).

**Sentiment:** 7 — the quota lifecycle was three-phase state that a reviewer would otherwise ask why it vanished; the deletion is the correct answer but needs the reasoning on record.
## 2026-11-24T06:05:00Z | code-technique | score: 8

**Where:** `.cursor/rules/18-audit-before-edit.mdc` - section 1b (red-team pass)

**Pattern:** Treat the docstring as a hypothesis and the function body as the evidence; classify every disagreement instead of silently trusting one side.

**Why:** The agent reads the docstring first because it is the fastest description of the function, and a fluent docstring reads as authoritative. In a research codebase where the docstring often carries the *reasoning* for a magic constant, a stale docstring does not just mislead - it silently becomes the specification the next editor codes against. Forcing an explicit docstring-vs-body diff before the first edit turns a silent drift into a reported finding, and the three verdicts (Bug / Stale doc / Naming drift) force the agent to say which side is wrong rather than picking whichever is convenient to change.

**Reusable in:** every language and every repo - the pattern is "the artifact that is cheap to write and easy to believe is not the artifact that is enforced". The same distinction applies to comments vs code, config docs vs config, and README claims vs CLI behaviour. The generalisation: for every claim that is *stated* but not *checked*, name who checks it.

**Sentiment:** 8 - this is the single highest-yield pre-edit step in a research codebase, and the verdict taxonomy is what stops it from turning into a rewrite.
## 2026-11-24T06:14:00Z | code-technique | score: 7

**Where:** `.cursor/rules/19-no-history-heuristic-no-analysis-spiral.mdc` - section 1 va section 2

**Pattern:** Turn "this is probably fine" into a one-line falsifiable test, and turn "I am going too deep" into a numeric signal with a mandatory stop.

**Why:** The heuristic problem is not that the agent ignores history - it is that the agent accepts history at the same evidentiary weight as the code. History and code look different on the page (a prose diary entry vs. a constant) but the agent's confidence treats them the same. The fix is a test the agent can apply in one line: does the current code *enforce* this, or does only a document *claim* it? That forces a read of the code before the claim can be used.

The spiral problem is not that the agent works a lot - it is that the work has no stopping criterion, so the agent cannot tell a legitimate deep investigation from a runaway one. The fix is to enumerate the signals *in advance* (7 of them, chosen so that two firing is unambiguous), and to make the response a question with a fork rather than a decision: finish now, or continue with X taking Y. Asking costs one turn; a spiral costs the session.

**Reusable in:** any agent-instruction file, any research codebase, any long-running assistant session. The two generalisations: (a) for every claim, name who *enforces* it; (b) for every unbounded activity, define the numeric signal that triggers a check-in, and make the check-in a question, not a self-assessment.

**Sentiment:** 7 - the spiral signal list is the reusable part; the "ask before using history" part overlaps Rule 18 §3 and could drift apart over time unless cross-referenced.
## 2026-11-24T06:30:00Z | code-technique | score: 8

**Where:** `.cursor/rules/RULES-INDEX.md` - "Known overlaps and their resolutions" + "Precedence, restated as a decision procedure"

**Pattern:** Resolve a rule conflict by naming the distinction the two rules actually make, then state the resolution once in a table instead of in both rule files.

**Why:** A conflict between two instruction files does not get fixed by adding a caveat to both of them - it gets fixed by identifying the axis on which they differ and writing that axis down once. The three real cases here were all of that kind: 11 vs 13 was form-vs-presence, 18 §3 vs 19 §1 was permission-vs-grounding, 02 vs 19 §2 was executing-vs-extending. Once the axis is named, the resolution is a single sentence an agent can apply without holding both files in mind. Putting the table in the INDEX (which is read first and cheap) also means the resolution is available before the expensive rule files are loaded.

The decision procedure is the second half: a precedence *list* says which rule wins, but a precedence *procedure* says which question to ask first. The agent that knows the axis can resolve most conflicts alone; the axis list tells it which axis each conflict lives on.

**Reusable in:** any multi-document instruction set (style guides, contributing rules, agent rule files). The generalisation: a conflict is cheap to fix when both sides agree on the goal and differ on the mechanism - name the mechanism difference instead of arbitrating the outcome.

**Sentiment:** 8 - the table makes the rule set self-consistent without adding a single "read this first" caveat to every rule file.
## 2026-11-24T06:35:00Z | code-technique | score: 8

**Where:** `Functions/trigger/knobs.py`, `Functions/catalog/data.py`, `Functions/generation/expression_builder.py`, `main.py`, `scripts/send_trigger.py`

**Pattern:** Rename a knob by renaming EVERY layer it crosses - the config key, the mail key, the CLI flag, the constructor parameter, the attribute, the keyword argument at the call site, the error message, the test fixture and the docs.

**Why:** A knob is a single value that lives in six different namespaces at once. Renaming only the config key would leave the mail parser writing `THEME` into a config that reads `THEME_FIELD` - and the failure would be silent, because a trigger that names an unknown key is ignored, not rejected. The same is true of the CLI flag and of the keyword argument `theme=` on `sample_field_ids`: a keyword argument renamed on only one side raises `TypeError` at runtime, deep inside a run, hours after the change. The rule that makes a rename safe is: **grep the old token, and treat every hit as a call site until proven otherwise** - including the docstring, the error message and the test fixture, which are the three places a rename is usually forgotten.

**Reusable in:** any rename that crosses a process boundary (config -> env -> subprocess -> mail -> CLI). The generalisation: the places a name lives are not the places the code lives - a name that crosses a boundary needs a table, and the table is the grep.

**Sentiment:** 8 - the interesting part was not the rename but the three things the rename exposed: a dead file, a homonym in the platform API, and a mail key still in flight.
## 2026-11-24T06:47:00Z | code-technique | score: 8

**Where:** `Functions/trigger/knobs.py` (`KNOB_ALIASES`, `canonical_knob`), `Functions/trigger/__init__.py`

**Pattern:** Resolve an old knob name at EVERY entry point that accepts a knob name, not at the one where it was noticed - mail body AND environment hand-over - behind one shared function.

**Why:** An unknown knob name is IGNORED, not refused: the parser skips a key that is not in `MAIL_KNOBS`, so the run starts with the default and nothing on screen says the order was dropped. A rename therefore has two silent-drop doors - the mail body and `BRAIN_RUN_OVERRIDES`. Resolving the alias only in `parse()` closes one door and leaves the other open; the alias has to be applied at each place a name enters the system. Putting the resolution in one function (`canonical_knob`) is what makes "every entry" checkable by reading one place, instead of by grepping for `.get(` calls.

**Reusable in:** any config/CLI/mail rename that crosses a process boundary. The generalisation: an alias is not a convenience, it is a **compatibility contract**, and a compatibility contract is only as strong as its weakest entry point.

**Sentiment:** 8 - the same silent-drop mechanism that made the rename dangerous is the reason the alias has to live in two places; the failure mode and the fix have one common cause.

## 2026-11-24T09:00:53Z | code-technique | score: 7

**Where:** `Functions/submit/brain_api.py` (`fetch_alpha`, `check_submission`), `Functions/submit/dispatcher.py` (`_process_completed`), `Functions/testing/mock_brain.py` (`_get_check`)

**Pattern:** The platform gives the submission thresholds in two different places, and only the expensive one is read. `GET /alphas/{id}` carries `is.checks[]` with the `limit` of each quantitative check (`LOW_SHARPE`, `LOW_FITNESS`, ...); `GET /alphas/{id}/check` carries the readiness-to-submit vector including PROD_CORRELATION. The client downloads both and decides from the second one only.

**Why:** `metrics["checks"]` is written by `fetch_alpha` and saved into `results/alphas/<id>.json`, but no decision anywhere reads it. The `/check` call has its own retry ladder (12 attempts, waiting on `Retry-After`) because the endpoint answers 200 with an empty body while the correlation checks are still being computed. So the project pays a request ladder to learn what the body it already downloaded said for free. The rule that decides submittability is also narrower than the platform's: only `result == "FAIL"` blocks, so a check that comes back `ERROR` (measured on a real 403 body: `LOW_GLB_AMER_SHARPE`, `LOW_GLB_APAC_SHARPE`, `CLUSTER_TEST` all ERROR) is read as a pass.

**Reusable in:** every place that asks a platform "is this good enough" - the cheap source of the truth (the object we already fetched) should be read before paying for the derived endpoint, and a result code that is neither PASS nor FAIL must not be collapsed into PASS.

**Sentiment:** 7 - a reviewer would ask why the project hardcodes a sharpe threshold while the platform's own limit sits unused in the payload it already downloaded.

## 2026-11-24T09:00:53Z | code-technique | score: 7

**Where:** `main.py` (`build_payloads`, `enqueue_alpha`), `Functions/submit/dispatcher.py` (`_take`, `_process_completed`), `Functions/generation/expression_builder.py` (`_explain`)

**Pattern:** A negated twin is built BEFORE the measurement and travels inside the item. The LLM writes `reverse(<expr>)` in readable form at generation time (`reverse_readable_expression`, plus its own `reverse_description`), the payload is compiled from it, and it is attached under the item's `"reverse"` key with the SAME scope as the original. The priority queue is then nothing more than "the reverse item, enqueued when the original comes out wrong-signed" - `enqueue(item, reverse=True)` puts it on `queue_reverse`, and `_take()` serves `queue_reverse` before `queue_normal` before `poll_queue`.

**Why:** the reverse is a different alpha (its own alpha_id, its own `source="reverse"` row), not a patch of the original, so it has to be a first-class payload with its own description and its own readable form - describing the original in the negated alpha's record would make the submitted alpha's text describe something else. Two consequences of the design that are worth knowing: the reverse item carries no `"reverse"` key of its own, so a reverse that comes out wrong-signed too does NOT spawn another reverse (the chain stops at depth one); and `enqueue(reverse=True)` is called by the slot directly, bypassing the `pending_count() >= slots` backpressure of the generator, so the queue can temporarily exceed three.

**Reusable in:** any queue that ranks by "known value" rather than by arrival - the item that carries the alternative is built with the original and ranked at the moment the original proves wrong.

**Sentiment:** 7 - the depth-one limit and the bypassed backpressure are both invisible from the code that spawns them, and both change what the run actually spends platform slots on.

## 2026-11-24T09:46:35Z | code-technique | score: 8

**Where:** `Functions/testing/mock_brain.py::_sharpe_for`, `Functions/generation/expression_builder.py` (`UNARY_POOL`)

**Pattern:** A mock that infers the identity of a payload from a SUBSTRING of its code breaks as soon as that substring becomes a legal operator name. `mock_brain._sharpe_for()` negated the sharpe whenever `"reverse"` appeared in the FASTEXPR, on the assumption that only the reverse twin could produce that text. But `reverse` is also a randomly drawn member of `UNARY_POOL` (`expression_builder.py:103`), so an ordinary generated alpha whose leaf happens to be `reverse(close)` gets its sharpe negated by the mock - silently, and only in tests.

**Why:** the mock and the generator shared a name for two different things: the *twin* `reverse(<alpha>)` and the *operator* `reverse(field)`. The substring test cannot tell them apart, and the failure is invisible: the mock still answers a plausible number, so every assertion about sharpe downstream is quietly wrong. The generalisation: a mock that recognises a payload by a substring must have that substring guaranteed unique to the payload class it means - otherwise the mock and the generator must agree on an explicit marker (a field, a key) instead.

**Reusable in:** any fake platform or fake API whose behaviour switches on a fragment of the request body.

**Sentiment:** 8 - this bug is invisible in the diff that introduced it and it silently invalidates the sharpe of every test that draws a `reverse` leaf; removing the reverse twin without fixing it would have left the corruption in place.

## 2026-11-24T10:40:04Z | code-technique | score: 7

**Where:** `Functions/submit/dispatcher.py::_process_completed`, `Functions/submit/result_store.py::save_results`, `Functions/constants.py::METRICS_CSV_COLUMNS`

**Pattern:** Gỡ một nhánh quyết định theo thứ tự ưu tiên, không phải theo thứ tự lỗi. Với quyết định duy nhất còn lại (`abs(sharpe) > ngưỡng`), điều kiện `is_broken_metrics(sharpe, turnover)` phải được kiểm **trước** phép so `abs(sharpe) <= ngưỡng`: `abs(NaN) <= thr` là `False`, nên NaN sẽ trượt qua nhánh "dưới ngưỡng" và bị ghi vào file fail như một alpha hỏng bản chất thay vì một alpha chưa đo được. Thứ tự kiểm là một phần của định nghĩa outcome, không phải chi tiết hiển thị.

**Why:** khi hai tiêu chí quyết định cùng tồn tại, tiêu chí "tôi chưa biết" phải thắng tiêu chí "tôi biết nó không đủ". NaN không phải là một giá trị nhỏ, nó là một giá trị **không so sánh được**, và Python trả `False` cho mọi phép so với nó — đó là loại bug chỉ lộ ra ở dữ liệu thật.

**Reusable in:** mọi nhánh phân loại kết quả có một tiêu chí "dữ liệu hỏng/missing" bên cạnh tiêu chí "giá trị nằm ngoài vùng" — và cả hai đều dẫn tới cùng một file fail nếu bị đảo thứ tự.

**Sentiment:** 7 - thứ tự hai điều kiện là thứ reviewer sẽ hỏi, và nếu đảo thì hành vi sai chỉ xuất hiện khi platform trả metrics hỏng.

## 2026-11-24T11:58:00Z | code-technique | score: 7

**Where:** `Functions/notify/session_report.py::SessionReport._session_text`

**Pattern:** Khi file `session_` bi truncate luc dau run, no van dung de lam bo loc dong theo timestamp cho mail. Phai doc file, giu lai dong co `simulated_at >= session_start`, roi ghi lai bang `csv.DictWriter` de header dung.

**Why:** file session tren dia chua dong cua run truoc (neu run bi kill truoc khi truncate), va file total thi chua ca ngay. Mail summary phai chi carry dong cua run hien tai. Doc lai file session ra bang DictReader roi ghi lai vao StringIO giu nguyen header la cach nhat mot file CSV khong phai ghi dinh file tren dia.

**Reusable in:** moi noi doc lai CSV theo mot khoang thoi gian roi gui kem theo mail.

**Sentiment:** 7 - thuoc dang bug "file session la cua run" nhung khong duoc loc theo timestamp nhu taxonomy cu.

## 2026-11-24T13:18:00Z | code-technique | score: 9

**Where:** `tests/conftest.py::isolated_results` (fixture autouse), `Functions/pipeline/pipeline.py` (goi `const.clear_session_files(mode, delay)`)

**Pattern:** Fixture `autouse` patch **moi** hang so path cua mot cay ket qua vao thu muc tam. Mot test suite chay tren cay `results/` that se **truncate** file session cua run that neu pipeline goi `clear_session_files()` ma khong truyen `root`.

**Why:** `clear_session_files(mode, delay)` ghi vao `const.daily_results_dir()` voi `root=None` => `RESULTS_ROOT` that. Fixture `results_dir` chi duoc goi trong nhung test goi `run_dispatcher` truc tiep; test nao goi `main.main()` (test_main_run.py, test_notify_offline.py) thi **khong** patch `RESULTS_ROOT` => tien trinh pytest xoa file session cua run online that cua ngay. Do la: 2026-11-24 18:32-18:55 run online 20 alpha, 18:58 test suite truncate `session_fail_alphas.csv` va `session_theme_potential.csv` — test suite van **pass** 489 dong, va khong ai biet du lieu run that da mat. Fixture `autouse` la cach duy nhat dong nhat: khong test nao duoc quyen ghi vao cay ket qua cua mayy no chay tren.

**Reusable in:** moi test suite nao chay tren mayy co **du lieu production** trong thu muc lam viec (cache, results, log). Kiem chung bang cach so timestamp cua file ket qua truoc va sau khi chay suite.

**Sentiment:** 9 - bug nay khong hien ra bang test fail ma bang **du lieu mat**; test suite xoa du lieu cua run that la loai bug ma chi lo duong qua khi doc timestamp cua file, va no duoc chua ngay tu khi fixture `isolated_results` duoc them vao conftest.

## 2026-11-24T15:22:32Z | code-technique | score: 7

**Where:** `Functions/catalog/data.py::categories_of`, `sample_field_ids(exclude=...)`, `Functions/generation/expression_builder.py::_draw_scope`, `_draw_leaf`, `_narrowed`, `_check_theme_field`

**Pattern:** Thêm `exclude` vào `sample_field_ids` (lọc `fieldid` **trước** khi `choice(replace=False)`) để mỗi leaf tự bốc field mà vẫn giữ tính distinct của 1 expression, và thêm `categories_of(scope, field_type)` trả về `{categoryid: n_fields}` — index build 41 scope × 3 type chỉ **0.084 s**, pickle **11 KB**.

**Why:** Trước đây 1 lần `sample_field_ids(n)` trả n field distinct của **cùng một category**. Nay mỗi leaf bốc category riêng → 2 leaf có thể rơi vào cùng category và bốc trùng id (category `pv` ở `USA_1_TOP500` có 1255 field, trùng là chuyện thường). `exclude` giữ nguyên đảm bảo "id trong 1 expression luôn khác nhau" mà không cần sample 1 lần cho cả expression.

**Bài học (generalise):** Khi tách một draw "gộp" thành nhiều draw nhỏ, phải truyền kỹ thuật loại trừ xuống tầng đọc dữ liệu — nếu không, tính chất của draw gốc (distinct) bị mất im lặng. Và `np.isin` trên cột `fieldid` là cách rẻ nhất để làm việc đó, vì nó lọc **trước** khi chọn, nên `min(n, positions.size)` vẫn đúng.

**Reusable in:** mọi nơi một draw "n phần tử từ 1 tập" bị tách thành nhiều draw "1 phần tử" (lấy mẫu theo tầng, theo nhóm, theo cụm).

**Sentiment:** 7 - `exclude` là thứ dễ bỏ sót khi tách draw, và nó quyết định trực tiếp expression có đọc trùng field hay không.

## 2026-11-24T15:22:32Z | code-technique | score: 6

**Where:** `Functions/generation/expression_builder.py::_draw_leaf`

**Pattern:** Coin 70/30 bốc **thứ tự** của 2 draw (type trước / category trước), dùng `IntegerSampler.sample((0, 99), None, LEAF_ORDER_COIN_STREAM) > 70`.

**Why:** 2 thứ tự cho tỉ lệ field type khác nhau (type-first giữ 50/50; category-first kéo P(MATRIX) lên TB 0.84). Bốc thứ tự ngẫu nhiên thay vì chọn cứng 1 thứ tự giữ **cả 2 tỉ lệ** trong run, mà vẫn không thêm knob cấu hình.

**Bài học (generalise):** Khi 2 thứ tự bốc cho ra phân phối khác nhau nhưng cả 2 đều hợp lý, bốc thứ tự ngẫu nhiên theo tỉ lệ là cách giữ cả 2 mà không cần thêm tham số. Nhưng phải **đo** cả 2 phân phối trước khi chọn tỉ lệ — ở đây nếu đo sai sẽ tưởng 50/50 là cân bằng trong khi thực tế lệch 0.84.

**Reusable in:** mọi nơi có 2 thứ tự bốc cho ra phân phối khác nhau (ví dụ thứ tự bốc feature và thứ tự bốc transform).

**Sentiment:** 6 - kỹ thuật gọn, nhưng tỉ lệ 70/30 là lựa chọn của operator chứ không tự nhiên ra từ dữ liệu.

## 2026-11-24T16:48:57Z | code-technique | score: 7

**Where:** `Functions/catalog/data.py` — `scopes_yaml_text`, `refresh_scopes_file`, `CatalogBuilder.refresh` / `reload_scopes`; `Functions/testing/mock_brain.py` — `settings_payload` + `do_OPTIONS`

**Pattern:** Render một snapshot từ cây API rồi so **text** để quyết định có ghi lại không; và đặt refresh ở lớp sở hữu tập scope, không ở pipeline.

**Why:**
1. **So text, không so object.** Nếu so hai object YAML thì phải định nghĩa thứ tự key; render ra text rồi so text thì "đã đổi" và "chưa đổi" là một phép so sánh byte, và file sinh ra **tất định** (region/delay/universe đều sort) nên cùng một trạng thái platform luôn cho cùng một text. Điều này làm điều kiện "chỉ ghi khi khác" trở nên rẻ và đúng.
2. **Đặt refresh trong `CatalogBuilder`, không trong pipeline.** Pipeline gọi mọi thứ theo thứ tự, nên refresh ở đó bắt mọi test end-to-end phải cô lập một request mạng (đo được: **15 test fail** khi đặt ở `RunLogic.refresh_scopes`). Đặt trong `CatalogBuilder.run()` thì `FakeBuilder` trong test thay thế hoàn toàn ⇒ **test cũ pass không cần sửa**. Quy tắc: *tính năng mới có side effect ra ngoài nên nằm ở lớp mà test đã thay thế được, không ở lớp điều phối.*
3. **Mock platform phải nói được "platform chấp nhận scope nào".** `mock_brain` trước đây không có `do_OPTIONS`; thêm nó, dựng cây settings **từ `config/scopes.yaml`** ⇒ mock và project luôn nhất quán, và test con nào chạy `main.py` thật cũng đi qua đúng đường refresh.

**Bài học (generalise):** khi thêm một request mạng vào đường chạy, hỏi *"lớp nào sở hữu cái mà request này cần?"* — rồi đặt feature vào đó. Đặt vào tầng điều phối là cách nhanh nhất để phá test của người khác.

**Reusable in:** bất kỳ chỗ nào một file cache phải đồng bộ với nguồn sống (catalog của BRAIN, bảng operator, danh sách universe).

**Sentiment:** 7 — bài học về tầng đặt feature đáng giá hơn bản thân feature; đo được (15 test) chứ không phải suy đoán.

## 2026-11-24T18:02:22Z | code-technique | score: 8

**Where:** `Functions/constants.py` — `sharpe_threshold(mode, delay, region=None)`, `MODE_SHARPE_THRESHOLDS_BY_REGION`; `Functions/submit/dispatcher.py:600`; `main.py` (`run_summary`)

**Pattern:** **Chuẩn hoá kiểu ở đúng chỗ đọc dữ liệu thô**, và **truyền ngữ cảnh (region) xuống hàm ngưỡng** thay vì để hàm tự tra cấu hình toàn cục.

**Why:**
1. **`delay` là string khi đọc từ CSV, int khi đi qua dispatcher.** Bảng ngưỡng có key int, nên `by_delay[delay]` với `delay="1"` rơi vào fallback `by_delay[min(by_delay)]` = **ngưỡng của delay 0**. Hệ quả đo được: `main.py` đếm "số alpha vượt ngưỡng" của mọi alpha delay 1 bằng **2.0 thay vì 1.58** ⇒ summary báo thiếu ứng viên. Sửa bằng cách ép `int(delay)` **trong hàm ngưỡng**, không phải ở call site: một chỗ chuẩn hoá giữ được mọi call site (kể cả call site mới) đúng. Và hàm phải chịu được cả hai kiểu, vì dispatcher truyền int còn CSV mang string.
2. **Region là ngữ cảnh, không phải tham số cấu hình toàn cục.** `scope` đã mang `region` sẵn (`item["scope"]["region"]`), nên dispatcher chỉ việc truyền xuống. Hàm ngưỡng không cần biết scope pool, không cần đọc `scopes.yaml` — nó chỉ cần `region` và `delay`.
3. **`delay` thiếu (CSV tối giản, dòng bị cắt) ⇒ dùng ngưỡng chặt nhất.** Delay 0 là ngưỡng chặt nhất ⇒ hành vi "không chắc thì không khen" thay vì khen.

**Bài học (generalise):** một bảng tra cứu có key kiểu `int` mà dữ liệu đi vào từ CSV (string) là một lỗi ngủ. Rà lại **mọi** nơi đọc từ CSV rồi tra bảng, kể cả khi bảng tra cứu đó "chỉ dùng ở một chỗ".

**Reusable in:** bất kỳ bảng tra cứu nào trong dự án (`MODE_SHARPE_THRESHOLDS`, `OUTCOMES`, `FIELD_COUNTS`, từ điển knob) — luôn ép kiểu ở **hàm tra cứu**, vì đó là nơi mọi call site đi qua.

**Sentiment:** 8 — bug "string key rơi vào fallback" là loại lỗi im lặng, không nổ ra cho tới khi có dữ liệu rơi vào khoảng ngưỡng sai; nó đã ở trong summary từ lâu và sẽ sai ngay khi có alpha delay 1 đạt khoảng [1.58, 2.0).

## 2026-11-24T19:00:59Z | code-technique | score: 8

**Where:** `Functions/catalog/data.py:439-460` (`fetch_scope`), `Functions/catalog/data.py` (`drawable_positions`, `sample_field_ids`), `Functions/generation/expression_builder.py:463` (`_sample`), `:539` (`_draw_theme_field`)

**Pattern:** Bỏ 2 cột đo độ bão hoà (`alphaCount`, `userCount`) khi lưu cache, dù data đã có sẵn trong response.

**Why:** `GET /data-fields` trả **19 cột**; `fetch_scope` chọn 17 cột bằng một list literal, nên `alphaCount` và `userCount` rơi khỏi cache. Hai cột này là cột **duy nhất** trong payload cho biết field đã bị khai thác bao nhiêu — không cần thêm request nào, không tốn quota. Việc bỏ rơi chỉ lộ ra khi đọc lại payload thô; từ cache thì không có dấu vết, nên rất dễ tồn tại lâu mà không ai thấy.

**Cách phát hiện lại (tái dùng được):** so **số cột payload thô** với **số cột được giữ** trong `fetch_scope`. `BrainData._to_frame` (`data.py:276-281`) giữ *mọi* cột phẳng hóa — nên phần bị mất là do list chọn cột, không phải do parse.

**Reusable in:** Mọi endpoint của platform trả về nhiều hơn cái dự án dùng. Cùng kiểu kiểm tra nên áp cho `/data-sets` (6 cột dataset-only: `dataset_coverage`, `dataset_dateCoverage`…), và cho `operators.csv` — cột `description` của platform đã trả lời chính xác câu hỏi domain (`sqrt`: *"for x < 0 the result is undefined"*, `log`: *"transform data that has positive values"*), tức là **operator catalog là nguồn kiểm chứng domain sẵn có**, không cần đoán.

**Ghi chú liên quan:** `themes` cũng bị bỏ, nhưng đo trên 57 356 field thì **rỗng 100%** ⇒ bỏ là đúng, không phải lỗi.

**Sentiment:** 8 — cột đo sẵn có bị bỏ là loại lỗi mà không có test nào bắt được; reviewer sẽ hỏi "tại sao không dùng `alphaCount`", và câu trả lời là "vì không ai để ý đến cột thứ 18".


## 2026-11-25T00:17:43Z | code-technique | score: 7

**Where:** `Functions/generation/llm/readable.py:117-136` (`Node`, `FastExprParser`), `:267-299` (`walk`, `postorder`, `node_size`, `operator_name`, `node_signature`)

**Pattern:** Tái dùng parser FASTEXPR sẵn có để dựng skeleton hash, thay vì viết AST mới.

**Why:** Đề xuất "novelty ở tầng expression" (AST novelty penalty theo AlphaAgent KDD 2025, và structural-similarity proxy cho self-correlation) cần biểu diễn **cấu trúc** của expression. Grep `Functions/` cho `skeleton|structural_hash|canonicaliz|normalize_exec|import ast` → **0 kết quả**: dự án ta không có AST nào. Nhưng `readable.py` **đã có** FASTEXPR parser riêng do FASTEXPR không phải Python: `Node` mang `kind`/`label`/`children`/`node_id`/`depth`, kèm `walk`/`postorder`/`node_size`/`operator_name`/`node_signature`.

⇒ Skeleton hash = canonicalize `operator_name(node)` + hình dạng cây, bỏ qua tên field và hằng số cụ thể. Không cần thêm dependency, không cần `ast` của Python.

**Reusable in:** (a) novelty penalty tầng expression; (b) chặn expression trùng cấu trúc trước khi tốn quota; (c) **giới hạn số biến thể của một core signal** — kinh nghiệm thực chiến từ `Ewan-Sutherland/WorldQuant---International-quant-competition-2026`: 4 biến thể của cùng một core đều tương quan và chỉ đốt quota self-correlation.

**Lưu ý khi đọc code repo khác:** `rg` trong repo này hiển thị sai (bỏ chữ `n` trong `skeleton` → `n`, `normalize_exec` → `n`): output của `rg` bị mangle, phải dùng `grep -E` để kiểm chứng. Đã dùng `grep` cho các lần xác nhận trong entry này.

**Sentiment:** 7 — không phải phát minh mới, nhưng tránh được việc viết lại một parser FASTEXPR (và tránh được cái bẫy dùng `ast` của Python cho ngôn ngữ không phải Python).


## 2026-11-25T00:41:12Z | code-technique | score: 6

**Where:** `Docs/research/concept/generation/next-direction.md` — 5 khối `mermaid`

**Pattern:** Validate diagram bằng `mermaid-cli` + Chromium của puppeteer, trước khi giao tài liệu cho người khác.

**Why:** Mermaid là **text**, nên cú pháp sai vẫn hiện ra bình thường trong editor — lỗi chỉ lộ khi render. 5 diagram viết tay (ký hiệu `&#40;`, `&lt;`, `\\b` trong label, `subgraph` lồng nhau) rất dễ sai mà không có compiler nào bắt.

**Cách làm (không cần browser của máy):**
```bash
npx --yes puppeteer browsers install chrome
export PUPPETEER_EXECUTABLE_PATH=<đường dẫn chrome vừa cài>
echo '{"args":["--no-sandbox","--disable-setuid-sandbox","--disable-dev-shm-usage"]}' > pc.json
npx --yes @mermaid-js/mermaid-cli -i d1.mmd -o d1.svg -p pc.json
```
Bắt buộc có `pc.json` với `--no-sandbox` — không có thì lỗi *"Failed to launch the browser process"*.

**Vì sao không dùng `@mermaid-js/parser`:** package đó **không** có initializer cho `flowchart` (thử `flowchart`, `flowchart-v2`, `graph`, `flowchart-elk` → đều *"Unknown diagram type"*). Chỉ `mermaid-cli` mới render được flowchart.

**Reusable in:** Mọi tài liệu có diagram trong repo này nên qua bước validate này trước khi commit — 5/5 diagram render thành công sau khi validate (1 lần phải sửa: `-w` không phải option hợp lệ của `mermaid-cli`).

**Sentiment:** 6 — thủ tục quen thuộc nhưng chắc chắn, và tránh được việc giao tài liệu có diagram vỡ.


## 2026-11-25T12:32:34Z | code-technique | score: 7

**Where:** `Functions/notify/watchers.py::SessionWatchdog._tick` (L167–L194), `Functions/auth/login.py::BrainLogin.check_login` (L58–L62), `Functions/auth/login.py::BrainLogin.start_session` (L106–L116)

**Pattern:** Phân biệt **"hết hạn"** với **"không đọc được"** bằng cách trả về một giá trị khác 0 cho trường hợp lỗi, thay vì gộp cả hai về `0`.

**Why:** `check_login` bọc `s.get(...)` trong `except Exception: return 0`, còn watchdog dùng `if expiry <= 0 or expiry >= self.threshold` ⇒ **một lần timeout hoặc 429 của `GET /authentication` bị đọc thành "token đã chết"** ⇒ watchdog đi vào nhánh renew ⇒ tạo inquiry persona mới ⇒ **tốn 1 login của ngày** cho một token vẫn còn sống. Đo hôm nay: `GET /authentication` ×25 liên tiếp → 200 hết (endpoint này không bị rate limit), nhưng mọi lỗi mạng/429 vẫn đi vào đúng nhánh đó.

**Reusable in:** mọi nơi đọc "còn bao lâu" từ một endpoint có thể lỗi, và nơi giá trị 0 được dùng làm tín hiệu "hết hạn".

**Sentiment:** 7 — im lặng và tốn login; không có test nào chặn vì test không mô phỏng được việc endpoint lỗi.

## 2026-11-25T12:32:34Z.1 | code-technique | score: 6

**Where:** `Functions/notify/watchers.py::SessionWatchdog` (L138–L139, L199–L202), `Functions/notify/summary.py::RunSummary.mail`

**Pattern:** Bộ đếm nội bộ của một thread phải được **đưa vào báo cáo cuối**, nếu không nó vô hình với người vận hành.

**Why:** `SessionWatchdog` có `self.renewals` và `self.failures`, nhưng `RunSummary.mail` chỉ in `guard.refresh_count` (đếm refresh theo 401) ⇒ **số lần renew chủ động của watchdog không bao giờ hiện ra**. Hôm nay `session re-logins: 2` trong mail tổng kết là của guard, không phải của watchdog ⇒ nhìn mail tổng kết **không thấy** rằng watchdog đã đốt 3 login. Đây là lý do bug bị phát hiện muộn: dấu vết duy nhất nằm ở `.brain/login_log.txt`.

**Reusable in:** mọi thread nền của một run (watcher, watchdog) — số đếm của chúng phải nằm trong summary.

## 2026-11-25T12:38:29Z | code-technique | score: 7

**Where:** `Functions/constants.py:318` (`RELOGIN_THRESHOLD_SECONDS = 1000`), `Functions/auth/login.py:152`, `Functions/notify/login.py:142` (`force_login`)

**Pattern:** Hai ngưỡng cùng nói về "còn bao lâu thì login lại" nhưng nằm ở **hai đường code khác nhau** — đường `get_session()` (tái dùng cache) và đường `force_login()` (luôn login mới) — nên **thứ tự của chúng quyết định hành vi**, không chỉ giá trị của chúng.

**Why:** `get_session()` dùng cache khi `expiry > RELOGIN_THRESHOLD_SECONDS` (1000 s). `force_login()` — đường watchdog dùng — **không** qua `get_session()` nên **không** bị ngưỡng 1000 s chặn. Hệ quả: đặt ngưỡng watchdog là 500 s (< 1000) **không** bị "1000 s chặn ngược lại" như một người đọc nhanh có thể tưởng; nó **có tác dụng đúng như mong muốn** (chu kỳ renew 4 h thay vì 1 h). Ngược lại, nếu watchdog gọi `get_session()`, ngưỡng 500 s sẽ **vô hiệu** vì cache vẫn "đủ sống" theo 1000 s.

**Reusable in:** mọi cặp ngưỡng cùng ý nghĩa nhưng khác đường gọi — cần vẽ sơ đồ đường gọi trước khi chọn con số, không chỉ nhìn giá trị.

**Sentiment:** 7 — tránh được một "fix" vô hiệu nếu ai đó chỉ nhìn giá trị số mà không đọc đường gọi.

## 2026-11-25T13:06:21Z | code-technique | score: 7

**Where:** `Functions/auth/login.py:152` (`get_session`), `Functions/notify/login.py:142` (`force_login`), `Functions/notify/watchers.py:136` (`SessionWatchdog.__init__`)

**Pattern:** Khi hai hằng số cùng đơn vị (giây) và cùng nói về "session", phải vẽ **đường gọi** trước khi gộp chúng — giá trị của hai hằng số không nói lên được chúng có thể gộp hay không.

**Why:** `RELOGIN_THRESHOLD_SECONDS` chỉ được đọc trong `get_session()`; `SessionWatchdog` đi qua `force_login()` ⇒ ngưỡng watchdog **không** bị ngưỡng cache chặn. Nhưng **chiều ngược lại thì có**: nếu hạ `RELOGIN_THRESHOLD_SECONDS` xuống 900 cho khớp ngưỡng watchdog thì `get_session()` **không bao giờ** tái dùng cache nữa ⇒ mỗi lần bắt đầu run là **1 login thật**, kể cả khi token còn 3,5 h ⇒ đốt ngân sách 25 login/ngày của platform. Một thay đổi "cho nhất quán" đã đi ngược mục tiêu của nó.

**Reusable in:** mọi cặp ngưỡng cùng đơn vị trong cùng hệ thống — đặc biệt là khi một ngưỡng nằm trên đường "tiết kiệm" và ngưỡng kia nằm trên đường "an toàn".

**Sentiment:** 7 — ngăn được một thay đổi tiêu cực mà trông rất hợp lý.

## 2026-11-25T13:47:59Z | code-technique | score: 7

**Where:** `Functions/auth/login.py:152` (`get_session`), `Functions/notify/watchers.py:136`+`:167` (`SessionWatchdog._tick`), `Functions/notify/login.py:229` (`BudgetedSessionGuard.refresh`), `tests/test_notify_offline.py:866`

**Pattern:** Khi hạ một ngưỡng cache, phải kiểm tra **đường gọi cụ thể** chứ không chỉ so số — ở đây `RELOGIN` (đọc trong `get_session`) và `WATCHDOG` (đọc trong watchdog, qua `force_login`) là hai ngưỡng độc lập, nên hạ `RELOGIN` 1000→500 **không** làm watchdog vô hiệu và **không** đổi quota.

**Why:** Người đọc nhanh sẽ nghĩ "500 < 1000 nên watchdog bị chặn" hoặc "hạ xuống 500 thì mỗi run đều login mới" — cả hai đều sai, nhưng chỉ biết được sau khi đọc `force_login()` (không gọi `get_session()`) và `get_session()` (chỉ login mới khi `expiry <= 500`, tức dải (500, 1000] thì vẫn dùng cache).

**Reusable in:** mọi cặp ngưỡng cùng đơn vị trong cùng hệ thống — vẽ đường gọi trước khi chọn con số; và kiểm tra bất biến thứ tự bằng **test** (`WATCHDOG > RELOGIN`), không bằng đọc mắt.

**Sentiment:** 7 — ngăn được một "fix" vô hiệu và một "fix" đốt quota.

## 2026-11-25T13:58:24Z | code-technique | score: 7

**Where:** `Functions/notify/watchers.py:190-191` (`_last_attempt` set sau `force_login`), `main.py:732` (`PROACTIVE_REFRESH_COOLDOWN = 1800`), `Functions/constants.py:369` (`PERSONA_TIMEOUT_SECONDS = 240`), `Functions/notify/login.py:229` (`BudgetedSessionGuard.refresh` → `force_login`)

**Pattern:** Khi một nhánh retry có **cả** timeout chờ bên ngoài lẫn cooldown, thời điểm attempt kế tiếp phải cộng **cả hai**, và cooldown phải được đo từ **cuối** lúc chờ (mốc được set sau khi hàm chờ trả về) — không phải từ đầu attempt.

**Why:** `2040 = 240 + 1800`. Nếu đo cooldown từ đầu attempt thì attempt #2 sẽ bắt đầu ở t=1800 thay vì 2040 — sai 240 s, và trong trường hợp ngưỡng watchdog sát token chết thì sai đúng cái biên quyết định "còn cửa sổ hay không".

**Reusable in:** mọi vòng lặp retry có wait + cooldown; vẽ timeline theo mốc thời gian thật của từng nhánh thay vì so số trừ chéo.

**Sentiment:** 7 — sửa được một con số sai đã nói ra, và làm rõ biên quyết định của ngưỡng watchdog.

## 2026-11-25T14:12:03Z | code-technique | score: 8

**Where:** `main.py:732` (`PROACTIVE_REFRESH_COOLDOWN = 1800`), `Functions/notify/watchers.py:172-173` + `:190-194`, `Functions/constants.py:369` (`PERSONA_TIMEOUT_SECONDS = 240`), `Functions/notify/state.py:119` (`LoginCounter`, `limit=15`)

**Pattern:** Khi một hằng số là **khoảng nghỉ giữa 2 lần thử**, không được hạ nó xuống dưới thời gian sống của **tài nguyên mà lần thử đó xin** — ở đây link persona sống 240 s, nên cooldown < 240 s là "hỏi lại trước khi lần trước kịp chết".

**Why:** Mỗi lần watchdog thử = 1 login thật của platform. Cooldown 100 s ⇒ 4 login/chu kỳ renew với `T=1000` ⇒ 25,8 login/ngày (vượt cả `LOGIN_DAILY_LIMIT=15` lẫn hạn 25/ngày của platform). Ràng buộc thật sự là **ngân sách login/ngày**, không phải "cảm giác spam".

**Reusable in:** mọi retry/backoff gắn với một tài nguyên hữu hạn (link, token, phiếu) — ràng buộc tối thiểu phải suy ra từ (a) độ dài sống của tài nguyên và (b) hạn mức quota, chứ không phải từ cảm giác.

**Sentiment:** 8 — biến một câu hỏi "hạ được không" thành một ràng buộc định lượng có thể kiểm chứng bằng test.

## 2026-11-25T14:12:38Z | code-technique | score: 6

**Where:** `Functions/constants.py:318`, `:332`, `main.py:732`

**Pattern:** Khi nhieu hang so cung don vi ma cau hoi khac nhau, gom chung vao MOT mo hinh vat ly (mot vat + mot tai nguyen han han + mot nguoi van hanh) roi gan moi hang so vao mot hanh dong cua mo hinh - nguoi doc hieu mo hinh thi hieu ca ba hang so.

**Why:** "Binh xang" (token), "the quet" (link persona, song 240 s), "nguoi van hanh" (bam xac nhan). RELOGIN = luc khoi dong doi the; WATCHDOG = canh binh sap can; COOLDOWN = cho nghi giua 2 the. Sau khi co mo hinh, moi con so va moi so phai "long" vao nhau deu hien ra tu dong.

**Reusable in:** moi gom hang so van hanh ma nguoi van hanh bao "khong hinh dung duoc".

**Sentiment:** 6 - breadcrumb; an du nen duoc giu lai de dung lai.

## 2026-11-25T15:16:51Z | code-technique | score: 7

**Where:** `Functions/notify/watchers.py` (`SessionWatchdog._tick`, `PersonaWatcher._remind`), `Functions/constants.py:360-391`

**Pattern:** Thang hai link "tile" mot cua so, khong dung ngay de. Watchdog nho **bac** hien tai (`_step`), khong so sanh voi ngay; moi link duoc tao reset dong ho (`_step_started`), va nhay sang bac sau khi het `PERSONA_TIMEOUT_SECONDS`. Khi token duoc gia han (`expiry >= window`), `_step` reset ve 0 ⇒ thang chay lai tu dau.

**Why:** Ngay de ("con bao lau thi renew") phai **tinh lai** sau moi link chet ⇒ moi lan tinh lai la mot co hoi tao link *sau* khi token da chet. Thang hoi "dang o bac nao" ⇒ khong bao gio co dead time.

**Reusable in:** moi co chu ky renew co dieu kien "gia han truoc khi het han" va nhung nguon tai nguyen co TTL co dinh.

**Sentiment:** 7 - reviewer se hoi "vi sao khong dung expiry < threshold".

## 2026-11-25T15:53:39Z | code-technique | score: 8

**Where:** `Functions/trigger/knobs.py::TriggerKnobs.parse` (dong 165: `if key not in MAIL_KNOBS: continue`), `Functions/trigger/knobs.py::canonical_knob`

**Pattern:** Mot ten knob **da bi doi** phai co **alias**, va alias phai duoc quy o **MOI cua vao** (than mail + bien moi truong). Parser bo qua ten lạ bang `continue` (khong tu choi) ⇒ lenh bi nuot.

**Why:** `THEME_MODE` -> `MODE` (24/11) khong kèm alias. Mail cu trong hop thu (da soan san tu `TriggerKnobs.template()` cu) van ghi `THEME_MODE=theme-regular` ⇒ parse tra ve khong co `MODE` ⇒ run chay mode mac dinh `theme`. Da ton tai truoc ca quy tac "ten cu van chay" (alias `THEME` -> `THEME_FIELD`) — quy tac duoc lap dat sau khi gap loi tuong tu, lan nay thi quy tac co san va **khong duoc dung**.

**Reusable in:** moi he thong co bang bam ten tham so (env var, header, config key) co the doi ten; viec doi ten phai kem bang alias + test bao phu ca hai cua vao.

**Sentiment:** 8 - reviewer se hoi "tai sao khong co `MODE` trong log cua run"; cau tra loi la parser bo qua ten la.

## 2026-11-25T16:14:30Z | code-technique | score: 8

**Where:** `Functions/trigger/knobs.py::TriggerKnobs.parse` (dong ~168-180), `Functions/trigger/knobs.py::is_knob_name`

**Pattern:** Phan biet **"ten knob sai"** va **"prose co `=`"** bang **hinh dang ten** (HOA hoac co gach duoi), roi **tu choi** ten la thay vi bo qua im lang.

**Why:** Parser bo qua dong ten la bang `continue` ⇒ lenh bi nuot, run chay bang gia tri mac dinh, nguoi van hanh khong duoc bao gi. Sau khi `THEME_MODE` co alias, con nguy co chung van con: mot typo (`ALPHA_COUNTS`) van bi nuot. Quy tac moi: dong co `=` ma ten khong phai knob ⇒ `knob unknown: <TEN>` va **khong co run nao chay**. De khong bat nham prose (`thanks=alot`), chi dong co `=` ma ten **khong** co hinh dang knob moi bi bo qua.

**Reusable in:** moi parser "KEY=VALUE" tu nhan gia tri tu van ban (config, env, HTTP header) — tach "gia tri sai" (tu choi) khoi "dong van ban" (bo qua) bang hinh dang, khong bang im lang.

**Sentiment:** 8 - reviewer se hoi "tai sao mot dong sai lai bi bo qua, sao khong bao loi?"; cau tra loi la im lang khong bao gi cho nguoi van hanh.

## 2026-11-25T16:52:14Z | code-technique | score: 8

**Where:** `Docs/research/methodology/data-field-sampling.md` -> 3 file, `Docs/system/notify/notify.md` §17 -> `Docs/research/results/notify-http-lessons.md` + `Docs/research/concept/llm-mail/notify-open-questions.md`

**Pattern:** Tach 1 doc thanh 3 theo **trang thai quyet dinh** (implemented / measured / undecided) — khong tach theo chu de.

**Why:** Mot file bao gio "tinh trang" cua mot quyet dinh research, nhung ba phan do tra loi 3 cau hoi khac nhau: cai gi da lam (methodology), cai gi do do duoc (results), cai gi con dang nghi (concept). Khi gop, nguoi doc khong phan biet duoc "da chot" va "de xem" ⇒ ton tai quyet dinh sai. Sau khi tach, moi file co **mot trang thai**, va section renumber khong lan sang file nao.

**Reusable in:** moi doc mo ta pipeline research: tach khi mot section chua quyet dinh (idea) chen giua cac section da chot.

**Sentiment:** 8 - reviewer se hoi "tai sao ba file cho mot pipeline"; cau tra loi la trang thai quyet dinh khac nhau.

## 2026-11-25T16:52:14Z | code-technique | score: 7

**Where:** `Functions/submit/dispatcher.py`, `Functions/submit/brain_api.py`, `Functions/constants.py`, `Functions/notify/state.py`, `Functions/auth/session_guard.py`, `main.py`

**Pattern:** Docstring audit — doi chieu **moi claim** trong docstring voi code hien tai, dung reference implementation (`Docs/ACE_API__Gold_/`) lam nguon API contract.

**Why:** Docstring la **gia thuyet** ve code, khong phai bang chung. `dispatcher.py` va `brain_api.py` van mo ta `submitable.csv` / `failed_submit.csv` / `/check` / `check_submission()` — nhung endpoint do da bi go trong code. Docstring sai la doc nho tim nguoi doc tin tuong do la "co tinh" — mot gi doc sai hon mot dong comment sai.

**Reusable in:** moi lan doi API contract hoac bien doi ten file output: quet lai docstring cua file touched, doc reference implementation de chot endpoint nao that su con.

**Sentiment:** 7 - reviewer se hoi "tai sao docstring van nhac endpoint da xoa"; cau tra loi la audit docstring chay dinh ky theo doi contract.

## 2026-11-25T16:58:00Z | code-technique | score: 7

**Where:** `Functions/notify/session_report.py:22` — `BRANCHES`

**Pattern:** Danh sach nhanh cua report **phai khop** danh sach nhanh ma pipeline ghi; su khac bi an trong email, khong loi.

**Why:** `main.py` duyet 6 nhanh (`theme_potential`, `regular_potential_D0/D1`, `theme_regular_potential_D0/D1`, `fail_alphas`) de tong hop ket qua, nhung `session_report.py` chi co 4 ⇒ run mode `theme-regular` **khong** dinh kem 2 file CSV potential trong email. Loi doc: email ve van "co 1 run", nguoi doc khong thay danh sach ung vien — chi biet sau khi mo file.

**Reusable in:** moi noi doc file CSV theo nhanh (email, bao cao tong hop, script tinh tong): lay danh sach nhanh tu mot noi duy nhat (`const.potential_branch` + `FAIL_BRANCH`), khong hard-code lai.

**Sentiment:** 7 - loi im lang trong kenhai bao cao, reviewer se hoi "tai sao email thieu attachment".

## 2026-11-26T00:05:00Z | code-technique | score: 8

**Where:** `Functions/constants.py::all_branches` (moi), `main.py:274`, `Functions/notify/session_report.py:22`

**Pattern:** Danh sach "vong doi" (cau truc lap lai) phai co **mot nguon su that**, va nguon do phai sinh ra danh sach chu khong phai hard-code.

**Why:** Mot danh sach bi hard-code o hai cho se lech ngay khi co them mot muc — va lech **im lang**: cho ghi dung, cho doc sai, khong test nao bat. `all_branches()` sinh danh sach tu `potential_branch(mode, delay)` + `FAIL_BRANCH`, nen them mode moi chi can sua ham nay.

**Reusable in:** moi danh sach "cau truc" duoc lap lai o nhieu cho (ten file output, danh muc API, danh sach nhanh, danh muc UI) — sinh tu mot ham, khong hard-code lan 2.

**Sentiment:** 8 - reviewer se hoi "tai sao co hai danh sach branch"; cau tra loi la nay da loai bo danh sach thu hai.

## 2026-11-26T19:05:00Z | code-technique | score: 8

**Where:** `.gitignore` (dòng `results*/`), `Docs/research/results/`

**Pattern:** `.gitignore` pattern khả năng chứa `/` giữa các tầng thư mục — **anchor nó vào gốc repo** bằng dấu `/` đầu dòng.

**Why:** Pattern `results*/` khớp **mọi** thư mục tên bắt đầu bằng `results` ở bất kỳ đâu trong cây — kể cả `Docs/research/results/`. Hậu quả: **toàn bộ** thư mục kết quả đo của tài liệu bị nuốt im lặng, không phải 1 file mà là cả 3 file `*.md` (chưa file nào được track). Sửa thành `/results*/` — chỉ khớp ở gốc repo, `Docs/research/results/` hiện ra.

**Reusable in:** mọi pattern gitignore có thể khớp nhầm — luôn kiểm bằng `git check-ignore -v <path>` sau khi viết, và nhớ rằng **file bị ignore cũng là file chưa được commit** (git không báo lỗi, nó im lặng — giống hệt "bug lệch-im-lặng").

**Sentiment:** 8 — đã ăn vào 3 file tài liệu đo mà không ai biết; reviewer hỏi "sao file này không có trong repo" là câu trả lời.

## 2026-11-26T09:00:00Z | code-technique | score: 8

**Where:** probe đo multi-simulation theo region (đã xoá sau khi đo)

**Pattern:** Đo latency backtest theo region phai **tuần tự**, va phai **nap lai cookie tu dia truoc moi request**.

**Why:** Hai sai sot da lam sai ca mot bang so do:
1. Do 8 luong song song => platform qua tai: 4 scope tra `status=ERROR` 0/10 alpha, nhieu POST tra `504 Gateway Time-out` (HTML, khong phai JSON). Do lai tuần tự => ca 4 scope ra `COMPLETE` 10/10. Neu khong do lai, se ghi nham rang "region CHN/EUR/ASI khong ho tro multi" — mot ket luan sai lam bang mot trieu chung cua tai nguyen.
2. Tien trinh `main.py --serve` chay song song da dang nhap lai va ghi de `.brain/session.json` => cookie trong RAM cua probe het hieu luc, 4 scope cuoi tra `401`. Sua: doc lai file cookie truoc moi request.

**Reusable in:** moi do tren platform voi nhieu luong. Bai hoc chung: **mot trieu chung ha tang (503/504/401) va mot dac tinh du lieu (region khong ho tro) khong duoc phan biet chi bang mot lan do** — phai do lai tuần tu truoc khi ghi ket luan.

**Sentiment:** 8 — sua duoc mot ket luan sai (region "khong ho tro" multi) va mot loi do sai (404/401) thay vi chi them mot bang so do.

## 2026-11-26T12:30:30Z | code-technique | score: 7

**Where:** `Functions/notify/watchers.py::PersonaWatcher._remind` (:75-97), `::PersonaWatcher._read` (:119-129), `Functions/notify/login.py::LoginTracker._remember_persona_url` (:72-84), `::_tracked_start_session` (:86-120)

**Pattern:** Vòng poll hai nguồn — file **và** bộ nhớ — khiến một "tín hiệu kết thúc" (verify xong ⇒ xoá file) **không bao giờ làm vòng poll dừng**. Bộ nhớ giữ lại giá trị cũ ⇒ vòng poll vẫn thấy nó ⇒ nhánh "đã xử lý rồi" vẫn chạy.

**Why:** `LoginTracker.persona_url` là **nguồn dự phòng** có chủ ý: login xoá file ngay khi persona verify, nếu user bấm link nhanh hơn chu kỳ poll (2 s) thì watcher chỉ đọc file sẽ **không** thấy link ⇒ mất mail. Nhưng bộ nhớ **không có đường xoá tương ứng** khi verify thành công ⇒ nó biến từ "dự phòng" thành "nguồn vĩnh viễn". Hệ quả: `PersonaWatcher` không bao giờ biết run đã qua bước verify.

**Reusable in:** mọi watcher đọc trạng thái từ **file + RAM**; khi file là nguồn "sự kiện" (đã xảy ra ⇒ xoá) và RAM là nguồn "giá trị cuối" thì **phải có đường xoá cho RAM** theo cùng sự kiện, nếu không vòng poll sẽ lặp lại hành vi của một sự kiện đã kết thúc. Ở đây vòng lặp còn "bị" bởi `PERSONA_REMIND_SECONDS` nên hậu quả có giới hạn — nhưng nguyên nhân thì chung.

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao watcher không dừng khi đã verify"; câu trả lời nằm ở việc hai nguồn trạng thái có **vòng đời khác nhau** mà code chỉ quản lý vòng đời của một.

## 2026-11-26T13:27:57Z | code-technique | score: 8

**Where:** `Functions/auth/login.py::BrainLogin.__init__` / `::start_session`, `Functions/notify/login.py::LoginTracker.awaits_confirmation`, `Functions/notify/watchers.py::PersonaWatcher._remind`

**Pattern:** Tín hiệu "việc còn đang chờ" phải được **giữ ở nơi biết nó**, và nơi đó phải **trả lời được** câu hỏi — không phải nơi chỉ *giữ URL*.

**Why:** `BrainLogin.start_session` là bên duy nhất poll inquiry, nên bên duy nhất biết lúc `201` (đã xác minh) và lúc timeout. `pending_inquiry` được set **trước** khi ghi file (để watcher thấy file thì cũng thấy trạng thái) và được xoá ở **cả hai** đường thoát của vòng poll. `LoginTracker.awaits_confirmation(url)` trả lời "link này còn đang chờ click không" bằng cách so `pending_inquiry` với URL. `PersonaWatcher._remind()` hỏi câu đó **trước** khi gửi.

**Fail-safe quan trọng:** login **không** theo dõi inquiry (một `BrainLogin` thay thế trong test, hoặc `FakeBaseLogin`) thì `getattr(..., None) is None` ⇒ trả **"có"** ⇒ vẫn nhắc lại. Mail thừa tệ hơn là mất link — hướng lỗi phải về phía "gửi thêm" chứ không phải "im bặt".

**Reusable in:** mọi cơ chế "nhắc lại / retry" của hệ thống: retry chỉ có nghĩa khi cái được retry **còn cần**. Nếu trạng thái "còn cần" chỉ nằm ở dạng *URL đã từng có* thì cơ chế retry không bao giờ tự tắt.

**Sentiment:** 8 — sửa đúng nguyên nhân (thiếu điều kiện huỷ) thay vì thêm bộ đếm hay thêm timer; và hướng lỗi fail-safe được chọn có chủ ý.

## 2026-11-26T14:57:24Z | code-technique | score: 7

**Where:** `Functions/catalog/data.py::drawable_positions` (496-514), `Functions/generation/expression_builder.py::_narrowed` (637-643), `::_draw_group` (644-682)

**Pattern:** Khi thêm một chiều lọc vào một draw, phải lọc **cả tầng trên** (category mà lá rút ra), không chỉ tầng dưới (row field). Lọc tầng dưới mà không sửa tầng trên ⇒ tầng trên rút ra giá trị mà tầng dưới đã loại hết ⇒ lá rỗng ⇒ alpha bị skip **im lặng**.

**Why:** Đo trên 123 archive: chỉ 8 dataset mang field GROUP, `pv17` là GROUP-only. `_draw_group` narrow pool GROUP theo **category** của lá, không theo `DATASET`/`SUB_CATEGORY` ⇒ expression có thể group bằng một dataset mà knob đã cấm ⇒ rò rỉ ý nghĩa của knob. Đồng thời `_narrowed` lấy category từ pool thô, nên sau khi lọc `DATASET` một category có thể còn 0 field mà vẫn được rút.

**Reusable in:** mọi lần thêm filter vào `sample_field_ids`/`drawable_positions`: filter phải được phản chiếu ở **mọi** tầng đọc cùng archive — `categories_of`, `_narrowed`, `_draw_group`, `_pool_size`.

**Sentiment:** 7 — lỗi im lặng kiểu này không hiện ra cho tới khi alpha bị skip, và log chỉ ghi "no field available in this scope".

## 2026-11-26T15:46:00Z | code-technique | score: 8

**Where:** `main.py` (`RunLogic.scope_pool`), `Functions/generation/expression_builder.py` (`_holds`, `_check_theme_field`), `Functions/catalog/data.py` (`drawable_positions`)

**Pattern:** Lọc theo tầng sâu bằng cách **lọc ở tầng đọc thấp nhất** (`drawable_positions` — mask trên `subcategoryid`/`datasetid`) rồi **phản chiếu filter ở mọi tầng đọc cùng archive**: `categories_of`, `_pool_size`, `_narrowed`, `_draw_group`. Kèm một hàm `_holds(scope, level, name)` để hỏi "scope này có field của tầng này không" mà không cần biết cấu trúc category.

**Why:** Nếu chỉ lọc ở `sample_field_ids`, thì `categories_of` vẫn trả về category mà draw không được phép chạm tới ⇒ `_draw_theme_field` rút ra một category không có field ⇒ lá rụng trong im lặng, và log chỉ ghi "no field available in this scope". Đây là lỗi im lặng kiểu "knob có giá trị nhưng không ép gì cả" — tệ hơn hẳn việc knob không có tác dụng.

**Reusable in:** mọi lần thêm filter vào draw path. Quy tắc: **một filter mới phải được phản chiếu ở mọi nơi đọc archive đó**, và mỗi nơi phải trả về *cùng tập* với nơi draw — nếu không, bộ đếm và draw sẽ lệch nhau.

**Kỹ thuật phụ:** `scope_pool` trả thêm `pruned_regions` (region mà `DELAY`/`UNIVERSE` lọc hết scope) thay vì im lặng bỏ — một region bị prune là một sự kiện mà operator phải thấy, và không có scope nào còn lại thì `raise` (lỗi cấu hình, không phải lỗi platform).

**Sentiment:** 8 — nguyên tắc "filter phải phản chiếu ở mọi tầng đọc" là thứ reviewer sẽ hỏi khi thấy `drawable_positions` nhận 3 filter nhưng `categories_of` thì không.

## 2026-11-26T16:46:35Z | code-technique | score: 8

**Where:** `Functions/trigger/knobs.py` (`TriggerKnobs.parse`), `Functions/trigger/mail_trigger.py` (`poll_once`), `Functions/pipeline/pipeline.py` (`RunPipeline.run`), `main.py` (`RunLogic.scope_pool`, `RunLogic.generate_alphas`), `Functions/notify/summary.py` (`RunSummary.mail`)

**Pattern:** Phân loại lỗi theo **nơi phát hiện** chứ không theo nơi gửi mail. Ba mức P.A rơi vào ba tầng khác nhau: validate tĩnh ở `parse` (mail watcher, 0 login) / bắt exception ở `RunPipeline.run` (tiến trình con, gửi mail qua `notify.mailer.send_notice()`) / đếm bộ đếm ở `RunLogic.generate_alphas` rồi đưa vào `RunSummary.mail()`.

**Why:** `mail_trigger.py` sống trong tiến trình **server**; `pipeline.py` sống trong tiến trình **con** (`uv run main.py`, `start_new_session=True`). Một lỗi nổ trong worker không thể được `mail_trigger` bắt — mailer của server chỉ biết mail đã parse. Nếu ta gắn "validate mọi thứ ở parse" thì P.A.b vẫn lọt, vì `parse` **không** có cache catalog trong tiến trình server.

**Reusable in:** mọi lần thêm một "từ chối sớm" vào hệ thống có nhiều tiến trình: hỏi "tiến trình nào đang giữ context của lỗi này" trước khi quyết định đặt validate ở đâu.

**Kỹ thuật phụ — index phủ scope đọc trực tiếp từ `.npz`:** quét `c::datasetid::{chunk}` của mọi scope × field type trong `cache/` tốn **0.10 s** cho 41 scope (297 dataset) ⇒ có thể dựng index `dataset → scope → pool size` ngay trong `parse` mà không tốn login và không gọi platform. So với `drawable_positions` (mở từng archive) thì cách này rẻ hơn nhiều lần.

**Sentiment:** 8 — phân loại theo nơi phát hiện là thứ quyết định toàn bộ hình dạng của bản vá, và đo được (0.10 s) để biết nó không tốn gì.

## 2026-11-26T17:22:10Z | code-technique | score: 7

**Where:** `Functions/generation/alpha_worker.py` (`AlphaWorker.generate`), `Functions/generation/expression_builder.py` (`ExpressionBuilder.skip_reason`), `main.py` (`RunLogic.generate_alphas`), `Functions/notify/state.py` (`RunState.note_skip`)

**Pattern:** Worker trả **3-tuple** `(n, profile, skip_reason)` thay vì 2-tuple, kèm `skip_reason` là chuỗi đã format sẵn; `skip_reason` phải lấy pool size **đã lọc** theo scope (`self._pool_size(scope, field_type)`), không dùng `pools_of(scope)` — nếu không, số báo ra là pool chung chứ không phải pool của scope đang chạy.

**Why:** `profile is None` là tín hiệu "không sinh được alpha" nhưng không mang lý do, nên parent không thể phân biệt "scope rỗng" với "pool nhỏ hơn MIN_POOL_SIZE". Chuyển lý do về dạng chuỗi ở tầng worker giữ đúng nguyên tắc "tầng sở hữu context phải sinh lời giải thích", và giữ parent (`main.py`) không cần biết gì về `ExpressionBuilder`.

**Reusable in:** mọi worker song song trả kết quả về parent process — khi cần phân biệt nhiều nhánh thất bại, trả **lý do đã format** chứ không trả mã lỗi để parent phải tra cứu ngược lại.

**Sentiment:** 7 — reviewer sẽ hỏi "tại sao 3-tuple mà không phải dataclass", và câu trả lời nằm ở ranh giới process.

## 2026-11-26T17:22:10Z | code-technique | score: 7

**Where:** `Functions/pipeline/pipeline.py` (`RunPipeline.run`, `except ValueError`)

**Pattern:** Khi bắt lỗi ở tầng pipeline, phải **drain dispatcher** trước khi re-raise: mọi slot simulate đang giữ sẽ không được trả về cho platform ⇒ 7 slot concurrency của ngày đó bị rò vĩnh viễn.

**Why:** `dispatcher` giữ semaphore slot của platform simulate. `ValueError` ném ra giữa chừng để lại task đang chờ ⇒ các task đó treo mãi và giữ slot. Drain bằng cách chờ/thu hồi hết trước khi gửi mail và re-raise.

**Reusable in:** bất kỳ chỗ nào có dispatcher/semaphore giới hạn concurrency với tài nguyên bên ngoài (API quota, worker slot của platform).

**Sentiment:** 7 — lỗi rò quota là loại "chạy xong vẫn tưởng ổn", reviewer sẽ hỏi về nó.

## 2026-11-26T23:54:10Z | code-technique | score: 8

**Where:** `Functions/trigger/knobs.py` (`carries_knob`), `Functions/trigger/mail_trigger.py` (`_find_action_mail`)

**Pattern:** Phân biệt "reply của hệ thống" với "reply của operator" bằng **nội dung**, không bằng header `In-Reply-To`. Điều kiện: mail có `In-Reply-To` là một trigger khi và chỉ khi thân nó mang một dòng tên knob.

**Why:** Header `In-Reply-To` nói "mail này trả lời mail khác" — nó **không** nói ai viết. Mail của run (persona link, tổng kết) và mail của operator đều mang header đó. Dùng header để loại bỏ cả hai ⇒ nuốt luôn lệnh của operator. Cách đúng: loại mail của hệ thống bằng header **riêng** của nó (`X-Brain-Trigger`), còn lệnh thì nhận ra bằng **nội dung**.

**Reusable in:** mọi watcher đọc hộp thư mà phải phân biệt thư của hệ thống với thư của người vận hành. Kèm kỹ thuật phụ: **bỏ dòng quote (`>`)** ở cả bộ dò knob lẫn bộ parse — mail client trích lại mail được trả lời, nên không bỏ thì lệnh sửa cấu hình mang luôn giá trị sai đang sửa.

**Sentiment:** 8 — reviewer sẽ hỏi "sao không dùng `In-Reply-To` để phân biệt?", và câu trả lời là ở chỗ header đó không mang thông tin về tác giả.

## 2026-11-27T01:44:31Z | code-technique | score: 7

**Where:** `Functions/generation/expression_builder.py` — `_check_theme_field` / `_scope_categories`; `Functions/catalog/data.py` — `drawable_positions`

**Pattern:** Kiểm chứng 6 tầng phải đọc `GET /alphas/{id}.settings` trên platform, không đọc CSV

**Why:** CSV/JSONL của run chỉ lưu `region/delay/universe` — **không** lưu `neutralization`, và cũng không lưu `categoryid/subcategoryid/datasetid` của field đã dùng. Nên verify bằng file cục bộ là verify *label*, không verify *thu hẹp*. Cách đúng: (1) đọc `settings` của alpha trên platform để kiểm tầng 1/2/3 + knob; (2) map ngược `expression` → `fieldid` qua archive cache (`categoryid`/`subcategoryid`/`datasetid`) để kiểm tầng 4/5/6.

**Reusable in:** mọi lần verify "knob có thật sự thu hẹp pool hay không" — mỗi tầng cần một nguồn sự thật khác nhau.

**Sentiment:** 7 — reviewer sẽ hỏi "làm sao biết knob có tác dụng"; đây là câu trả lời có số đo được.
## 2026-11-27T13:38:53Z | code-technique | score: 8

**Where:** `Functions/generation/expression_builder.py` — `_check_theme_field` / `_holds` / `_why_not_drawable`; `Functions/catalog/data.py` — `drawable_positions(ignore_value_score=...)`

**Pattern:** Kiểm tra "tầng catalog này có trong scope không" phải bỏ chính tầng đó khỏi filter, và phải đọc archive hai lần (có và không cắt value-score) để phân biệt "scope không có" với "scope có nhưng bị cắt".

**Why:** Hai lỗi đo được trong cùng một check: (1) `_holds(scope, "DATASET", name)` lọc bằng `self.dataset`, nên khi kiểm tra tầng DATASET thì filter chính là tầng đó — pool rỗng và check trả lời "scope không có", dù scope có. (2) Thông điệp lỗi báo tầng 4 trong khi tầng 6 mới hỏng, vì các tầng được kiểm tra từ nông sang sâu. Sửa: mỗi tầng kiểm tra dùng filter của các tầng khác; thứ tự kiểm tra từ sâu lên nông; `ignore_value_score` cho phép đọc "scope có giữ tầng này không" tách khỏi "draw được gì".

**Reusable in:** mọi check "cấu hình có hợp với dữ liệu không" — luôn tách câu hỏi "dữ liệu có không" khỏi "bộ lọc khác có làm rỗng nó không", và báo tầng sâu nhất vì đó là tầng operator đặt sai.

**Sentiment:** 8 — reviewer sẽ hỏi "tại sao có 2 nhánh lỗi cho cùng một nguyên nhân"; câu trả lời nằm ở việc đọc archive hai lần.

## 2026-11-27T14:46:12Z | code-technique | score: 8

**Where:** `Functions/generation/expression_builder.py` — `_holds` / `_why_not_drawable` / `_why_empty_intersection`

**Pattern:** Check "tầng này có trong scope không" phải bỏ TẤT CẢ tầng khác khỏi filter, và phải tách ba nguyên nhân rỗng pool: không có trong scope / có nhưng thuộc tầng cha khác / có nhưng bị value-score cắt.

**Why:** Ba tầng catalog lồng nhau (dataset thuộc đúng một subcategory, subcategory thuộc đúng một category). Một config gọi dataset của subcategory A và subcategory B là một giao cắt RỗNG dù cả hai giá trị đều hợp lệ. Nếu check DATASET lọc theo subcategory thì nó trả lời "không có" cho đúng cái case operator cần biết. Thứ tự read: (1) đọc không filter gì, không cắt score → tầng có tồn tại không; (2) đọc với filter tầng khác → giao cắt có rỗng không; (3) đọc với filter tầng khác + score → score cắt bao nhiêu.

**Reusable in:** mọi check "cấu hình nhiều tầng có hợp với dữ liệu không" — báo nguyên nhân cụ thể (tầng cha thật của dataset, score cụ thể của dataset) thay vì một câu chung chung.

**Sentiment:** 8 — ba nhánh lỗi, ba câu chữ khác nhau, và chỉ một trong ba là lỗi của operator thật; gộp chung chúng là lỗi thông tin liên quan đến quyết định của operator.

## 2026-11-27T16:54:17Z | code-technique | score: 6

**Where:** `Functions/generation/expression_builder.py` — `ExpressionBuilder.operator_count` (line ~453), `OPERATOR_INFIX` (line 44)

**Pattern:** Bộ đếm operator của platform = (số function call) + (số infix arithmetic/comparison), trừ comment, string literal, keyword argument. Bộ đếm riêng cho Power Pool = bộ đếm đó **trừ** số lần gọi `ts_backfill` / `group_backfill`.

**Why:** `ts_backfill`/`group_backfill` là operator "miễn phí" theo luật Power Pool nhưng vẫn là operator thật mà platform đếm trong `regular.operatorCount`. Nếu dùng thẳng `operator_count` để gate mode `theme` thì alpha hợp lệ vẫn bị loại oan, và ngược lại alpha vượt ngân sách PP vẫn lọt. Đo trên 704 alpha: sai số 4 alpha (platform ≥ 9 nhưng PP ≤ 8).

**Reusable in:** bất kỳ gate hình dạng nào theo luật riêng của Power Pool: `pp_operator_count(expr) = operator_count(expr) - count(ts_backfill|group_backfill)`. Cần cẩn thận: `operator_count` hiện trả về **tổng** (không distinct), và backfill phải được loại **trước** khi so ngưỡng, không phải loại sau.

**Sentiment:** 6 — pattern đơn giản, đo được, nhưng dễ sai vì tên hàm nghe giống nhau giữa hai bộ đếm.

## 2026-11-27T18:52:00Z | code-technique | score: 7

**Where:** `Functions/generation/expression_builder.py` — `_code_text()`, `operator_count()`, `effective_operator_count()`; `Functions/submit/dispatcher.py` — `_pp_shape_violation()`

**Pattern:** Tách phần "loại bỏ cái không phải code" ra khỏi bộ đếm, rồi dựng bộ đếm thứ hai **trên cùng nền đó**:
```python
text = cls._code_text(expression)          # bỏ comment, string literal, keyword arg
count = len(cls.OPERATOR_CALL.findall(text)) + len(cls.OPERATOR_INFIX.findall(text))
effective = count - len(cls.OPERATOR_BACKFILL.findall(text))
```
`_code_text` phải bỏ **comment trước** (backfill nằm trong comment của bản đọc được không được tính).

**Why:** Một bộ đếm phải trả lời **hai** câu hỏi khác nhau (số platform vs số của dự án), và chúng chỉ khác nhau ở một phép trừ. Tách `_code_text` ra giữ cho hai bộ đếm **không thể lệch** nhau — nếu viết riêng, một lần sửa comment của bộ đếm này sẽ quên bộ đếm kia.

**Reusable in:** mọi cặp "số của platform" / "số của luật riêng" (ví dụ `operator_count` vs `operator_count_effective`); và cho shape gate: **thiếu số thì KHÔNG phải vi phạm** — alpha của recovery sweep không có profile để đếm, nên `item.get("operator_count_effective") is None` phải trả về "không vi phạm", không phải "vi phạm".

**Sentiment:** 7 — tách nền chung là cách chống lệch hai bộ đếm; và quy tắc "thiếu số ≠ vi phạm" là bẫy dễ gặp trong mọi gate đọc từ dữ liệu mang theo.

## 2026-11-28T03:20:17Z | code-technique | score: 7

**Where:** `Functions/generation/expression_builder.py` — `_unique_data_fields()`; `Functions/constants.py` — `PP_GROUPING_FIELDS`, `PP_MAX_DATA_FIELDS`

**Pattern:** Đếm field của một expression bằng **bộ lọc theo type**, không bằng danh sách tên field được miễn:
```python
return len({str(field["fieldid"]) for field in fields
            if field.get("type") in ("MATRIX", "VECTOR")})
```

**Why:** Cách cũ loại miễn bằng **danh sách tên** (`PP_GROUPING_FIELDS`) rồi cộng thêm GROUP field của expression — hai luật chồng lên nhau, và kết quả là một custom group field bị đếm vào. Lọc theo type là **một luật duy nhất**: "field là input của alpha ⇔ nó là lá ⇔ type là MATRIX/VECTOR". Danh sách tên chỉ còn là **văn bản mô tả luật** (7 builtin), không còn là logic.

Bất biến đã kiểm bằng dữ liệu thật: 7 builtin grouping field **không** xuất hiện trong bất kỳ `matrix.npz`/`vector.npz` nào (82 file) — chúng chỉ tồn tại ở `group.npz` với type `GROUP`. Nên lọc theo type không loại nhầm gì.

**Reusable in:** mọi phép đếm "input của alpha" (field, operator, dataset) nên lọc theo **type của node** thay vì theo danh sách tên miễn trừ — danh sách tên dễ lệch với dữ liệu thật, còn type là thuộc tính của chính node.

**Sentiment:** 7 — một luật thay vì hai luật chồng nhau; và bài học là danh sách tên miễn trừ là nơi dễ sinh ra bug nhất (vì nó phải được bảo trì song song với dữ liệu).

## 2026-11-28T04:02:22Z | code-technique | score: 8

**Where:** `Functions/submit/brain_api.py::fetch_alpha` (trả `metrics["checks"]`), `Functions/submit/result_store.py::save_results` (ghi `metrics["raw"]` vào `results/*/alphas/{id}.json`)

**Pattern:** Payload `GET /alphas/{id}` của platform đã chứa **phán quyết của chính platform** về alpha, dưới dạng `is.checks[]` — mỗi phần tử có `name`, `result` (`PASS`/`FAIL`/`WARNING`/`ERROR`/`PENDING`), `limit`, `value`. Tên check **không phải ngẫu nhiên**: `LOW_SHARPE`, `LOW_FITNESS`, `LOW_TURNOVER`, `HIGH_TURNOVER`, `CONCENTRATED_WEIGHT`, `LOW_SUB_UNIVERSE_SHARPE`, `IS_LADDER_SHARPE`, `LOW_2Y_SHARPE`, `SELF_CORRELATION`, `PROD_CORRELATION`, `REGULAR_SUBMISSION`, `POWER_POOL_CORRELATION`, `D0_SUBMISSION`, `CLUSTER_TEST`, `DATA_DIVERSITY`.

**Why:** Đo trên 704 alpha: `LOW_SHARPE.limit` = 1.58 / 2.69 / 2.07 / 3.49 theo (region, delay) — **khớp đúng** bảng ngưỡng mà dự án đã hard-code trong `const.MODE_SHARPE_THRESHOLDS_BY_REGION` (đọc từ `limit` này, xem `Docs/platform/api/ace-simulation.md` §10). `LOW_FITNESS.limit` = 1.0 (delay 1) / 1.5 (delay 0). `HIGH_TURNOVER.limit` = 0.7, nhưng **0.4 ở IND** (cap region). `LOW_TURNOVER.limit` = 0.01 và platform so **inclusive** (FAIL khi value = 0.0; PASS nhỏ nhất quan sát = 0.0105). Nghĩa là: mọi ngưỡng route Regular đều **đọc được từ payload**, không cần hard-code lần nữa — và đọc từ đó thì tự điều chỉnh theo delay/region thay vì phải bảo trì bảng song song.

Ba điểm phải biết trước khi dùng:
- **`limit` không phải lúc nào cũng có.** `ERROR` chỉ mang `name`/`result`/`limit` (không `value`); `LOW_SUB_UNIVERSE_SHARPE` khi `ERROR` không có cả `limit`. `PROD_CORRELATION` và `SELF_CORRELATION` **luôn PENDING** và **không có `value`** ở 704/704 alpha ⇒ correlation chỉ lấy được qua endpoint riêng `GET /alphas/{id}/correlations/prod` và `/correlations/self` (reference `Docs/ACE_API__Gold_/ace_lib.py:530,603`).
- **`result` không phải boolean.** `WARNING` không phải `PASS` (1 alpha có `LOW_SHARPE=WARNING` với value 1.46 < limit 1.58; 1 alpha có `LOW_FITNESS=WARNING` với value 0.41 < limit 1.0). `ERROR` = platform **không đo được**, không phải alpha sai. `PENDING` = check cần bước khác (correlation, submission check).
- **Platform so fitness CÓ DẤU.** `LOW_FITNESS` FAIL khi `fitness ≤ limit`, tức fitness âm luôn FAIL. Archive: 296/704 alpha có `fitness < 0`, và **0** alpha có `fitness` và `sharpe` trái dấu nhau ⇒ `abs(fitness)` tương đương "cùng dấu với sharpe".

**Reusable in:** mọi gate "alpha có đủ điều kiện submit không" nên đọc `is.checks[]` thay vì tự tính lại từ metric thô. Nguồn đã có sẵn: `brain_api.fetch_alpha` đã lưu `metrics["checks"]`, và `result_store.save_results` đã ghi `metrics["raw"]` xuống `results/*/alphas/{id}.json` ⇒ phân tích offline được mà không cần gọi API lại.

**Sentiment:** 8 — phát hiện này làm 4/5 điều kiện người dùng đề xuất trở thành việc đọc lại payload đã có; và nó chỉ ra rằng dự án đang hard-code bảng ngưỡng trong khi platform đã gửi kèm con số đó.

## 2026-11-28T06:30:28Z | code-technique | score: 7

**Where:** `Functions/submit/brain_api.py::fetch_alpha` (trả `metrics["checks"]`), `Functions/submit/dispatcher.py::_process_completed`, `Functions/constants.py::OUTCOME_REASON`

**Pattern:** Ngưỡng của platform nằm **trong chính payload** dưới `is.checks[].limit`, và `result` của check là **phán quyết đã có sẵn** — không cần gọi endpoint `/check` để biết ngưỡng, cũng không cần tự tính lại từ metric thô.

**Why:** Đo trên 704 alpha archive: `LOW_SHARPE.limit` = {1.58, 2.69, 2.07, 3.49} theo (region, delay); `LOW_FITNESS.limit` = {1.0 delay 1, 1.5 delay 0} — **không** đổi theo region; `HIGH_TURNOVER.limit` = 0.7 nhưng **0.4 ở IND**. Bảng ngưỡng hardcode trong dự án vốn đã lệch ở CHN và sẽ lệch thêm ở IND. Đọc `limit` từ payload loại bỏ cả hai lệch, tốn 0 request.

**Reusable in:** mọi gate định lượng trên alpha của BRAIN — so số với `limit` của payload, không hardcode; nhưng **phép so** (`>=` hay `>`) là quyết định của dự án và phải ghi rõ, vì `LOW_FITNESS` của platform so có dấu (`fitness ≤ limit` ⇒ FAIL) còn dự án dùng `abs()`.

**Sentiment:** 7 — reviewer sẽ hỏi "sao không dùng luôn `result` của check"; câu trả lời nằm ở chỗ platform so có dấu còn dự án so theo độ lớn, và 1 alpha của archive minh hoạ cho khác biệt đó.


## 2026-11-28T07:04:39Z | code-technique | score: 7

**Where:** `Functions/submit/brain_api.py::fetch_alpha`, `Functions/submit/dispatcher.py::_process_completed`, `Functions/constants.py::OUTCOME_REASON`

**Pattern:** Phân biệt "alpha chưa tạo" với "alpha đã tạo nhưng không đo được" bằng **chữ ký metric**, không chỉ bằng `alpha_id`: alpha không đo được có `pnl == 0` **và** `bookSize == 0` **và** `longCount == 0` **và** `fitness is None`, kèm `LOW_FITNESS.result == "ERROR"` trong `is.checks[]`.

**Why:** `fitness=None` không phải alpha tệ — nó là platform báo "không đo được". Nhưng `abs(None)` và `None > limit` đều ném `TypeError` trong Python 3, nên gate phải chặn `fitness is None` **trước** khi so. Không có chữ ký `pnl/bookSize/longCount == 0` thì không phân biệt được với một alpha thật sự có sharpe 0.

**Reusable in:** mọi gate đọc metric của BRAIN; và mọi chỗ đọc `is.checks[]` cần biết `result` có 4 giá trị chứ không phải 2: `PASS` / `FAIL` / `WARNING` (chưa chắc, nhưng không FAIL) / `ERROR` (platform **không đo được**, khác hẳn FAIL) / `PENDING` (cần bước khác).

**Sentiment:** 7 — reviewer sẽ hỏi "vì sao `fitness=None` không vào `measurement_error`"; câu trả lời nằm ở chỗ `measurement_error` là lỗi của lần đo, còn đây là phán quyết của platform về chính alpha.

## 2026-11-28T07:54:24Z | code-technique | score: 8

**Where:** `scripts/online_gate_check.py`, `Functions/submit/dispatcher.py::_process_completed`

**Pattern:** Kiểm chứng một nhánh quyết định online bằng cách **replay alpha đã tồn tại** (`GET /alphas/{id}`) vào đúng hàm quyết định của run, thay vì chờ một alpha ngẫu nhiên rơi vào nhánh đó.

**Why:** Alpha ngẫu nhiên gần như không bao giờ đạt đủ 3 phép của route Regular — đo trên archive: **1/38** alpha của mode `regular` và **0/227** của mode `theme-regular` đạt đủ. Vậy mà test offline chỉ chứng minh code rẽ đúng nhánh với payload do fake platform bịa ra; nó **không** chứng minh `limit` mà code đọc từ payload là `limit` platform áp. Replay trên alpha thật là cách duy nhất đóng khoảng trống đó, và nó tốn vài GET, không simulate, không submit.

**Reusable in:** mọi quyết định phân loại alpha (gate, taxonomy, điều kiện region). Kỹ thuật phụ: dòng CSV phải tìm theo `alpha_id` chứ không theo (mode, delay) — nhiều alpha cùng scope ghi nhiều dòng giống nhau ở hai cột đó, và dòng đầu tiên không phải dòng vừa được quyết định.

**Sentiment:** 8 — reviewer sẽ hỏi "test offline đã đủ chưa, sao cần script online"; câu trả lời nằm ở tỉ lệ 1/38 và 0/227, và ở việc `limit` chỉ platform biết.

## 2026-11-28T07:54:25Z | code-technique | score: 7

**Where:** `Functions/submit/dispatcher.py::_process_completed`

**Pattern:** Guard "số liệu không đo được" phải đứng **trước** phép so ngưỡng, không phải sau.

**Why:** Alpha mà platform tạo ra nhưng không backtest được có `pnl=0`, `bookSize=0`, `longCount=0`, `sharpe=0.0` và `fitness=None`. Nếu guard `fitness is None` đứng sau phép sharpe, alpha đó rơi vào `sharpe_below_threshold` — tức bị gọi là "alpha tệ" trong khi sự thật là **chưa ai đo nó**. Đây là lỗ hổng đo của hệ thống, không phải phán quyết về alpha. Lý do kỹ thuật thêm: `abs(None)` ném `TypeError` trong Python 3, nên thiếu guard thì code crash chứ không cho kết quả sai — dễ bị bỏ sót trong review.

**Reusable in:** mọi gate đọc metric của platform; thứ tự: lỗi hệ thống → chưa đo được → dưới ngưỡng → đủ ngưỡng.

**Sentiment:** 7 — thứ tự các nhánh là thứ reviewer kiểm tra kỹ, và lỗi "phân loại sai thành chất lượng kém" là loại lỗi nguy hiểm nhất trong hệ thống chấm điểm.

## 2026-11-28T09:24:01Z | code-technique | score: 7

**Where:** `.probe/probe_limits_table.py`, `.probe/probe_gate_consistency.py`

**Pattern:** Dung `GET /users/self/alphas` co phan trang `next` de **do bang ngay rang cua platform** thay vi tin bang so sanh rieng cua project.

**Why:** Bang `MODE_SHARPE_THRESHOLDS` / `FITNESS_LIMITS_BY_DELAY` / `HIGH_TURNOVER_LIMIT_BY_REGION` cua project la **hardcode**. De biet co dung khong, phai lay `is.checks[].limit` cua chinh alpha do ve va so sanh voi bang cua project theo tung (region, delay). Ket qua 2026-11-28 tren 1100 alpha: LOW_SHARPE khop 17/17 cap (region, delay), LOW_FITNESS khop 17/17, HIGH_TURNOVER khop 17/17 — **bang cua project dung**, ke ca ngoai le CHN (3.49 / 2.07) va cap turnover IND (0.4). Chi mot truong hop lech: `IS_LADDER_SHARPE.limit = 2.02` tren 4 alpha (USA D1 va GLB D1) trong khi LOW_SHARPE.limit = 1.58 — check ladder chua bao gio duoc project doc.

**Reusable in:** moi bang so sanh hardcode trong project (threshold, cap, taxonomie) — cach kiem chung la lay gia tri tu payload cua chinh object ma platform do, roi dem so (region, delay) ma bang phai dung. Khong dung archive cua project lam chuan.

**Sentiment:** 7 - ky thuat nay bien "tin tuong" thanh "do duoc", va no lo ra mot truong hop lech thuoc nhom check khong gate.

## 2026-11-28T09:27:40Z | code-technique | score: 7

**Where:** `.probe/probe_gate_looseness.py`, `.probe/probe_amr_neutralization.py`, `GET /users/self/alphas`

**Pattern:** Phan biet "hang doi dung" voi "loi cau hinh" khi quet live endpoint, va phan biet "loi bien" (latent) voi "loi da quan sat".

**Why:** Mot probe quet 59 cap (region, delay, universe, neutralization) nhan 58 HTTP 429 `CONCURRENT_SIMULATION_LIMIT_EXCEEDED` — neu dem mot 429 la "bi tu choi cau hinh" thi se bao cao sai rang buoc cua 5/11 neutralization o AMR. Cach dung: chi ket luan tu phan hoi 400 co `settings.neutralization` trong body, va phai **huy** simulation vua tao (`DELETE <Location>`) ngay de giai phong slot. Them: `GET /users/self/alphas` tra HTTP 400 `Cannot display more than the first 1,000 alphas` khi `offset > 1000` → khong the quet deep bang pagination thuần; phai loc theo `region`/`status` de phu them.

**Reusable in:** moi probe quet live endpoint co tao tai nguyen (simulate, submit), va moi so sanh gate so voi payload that cua platform.

**Sentiment:** 7 — "hang doi dung" la nguon nhieu ghi sai nhat trong bao cao online; tach no ra khoi "loi cau hinh" la ky nang tai su dung lai duoc.

## 2026-11-28T14:25:20Z | code-technique | score: 7

**Where:** `Functions/submit/result_store.py::ResultStore._append`, `Functions/constants.py::METRICS_CSV_COLUMNS`

**Pattern:** CSV append với header cũ khác header mới phải **migrate theo tên cột**, không theo vị trí.

**Why:** `METRICS_CSV_COLUMNS` chèn `operator_count`/`operator_count_effective` ở giữa bảng, nên file `total_*.csv` cũ (22 cột) + dòng mới (24 cột) lệch cột khi đọc bằng `csv.DictReader`: `outcome` đọc ra là `"7"` (số operator), `expression` đọc ra là `"potential"`. Tên cột là khóa bất biến, vị trí thì không — nên migrate bằng `DictReader`/`DictWriter` với `fieldnames` mới giữ được dữ liệu cũ nguyên vẹn. Cách rẻ hơn (chuyển 2 cột mới xuống cuối) chỉ đổi lỗi "đọc sai tên cột" thành "mất 2 trường", vẫn là mất dữ liệu.

**Reusable in:** mọi bảng kết quả append-only của dự án (`results/`, `measured_alphas.jsonl`), và bất kỳ schema CSV nào được chèn cột giữa sau khi đã có dữ liệu.

**Sentiment:** 7 — nguyên nhân là "chèn cột giữa", cách sửa là "migrate theo tên"; đơn giản nhưng dễ làm hỏng dữ liệu cũ nếu chọn sai.

## 2026-11-28T15:07:23Z | code-technique | score: 7

**Where:** `Functions/submit/brain_api.py::BrainAPI.post_simulation`, `Functions/generation/expression_builder.py::ExpressionBuilder._draw_neutralization`

**Pattern:** Phân loại HTTP error theo **tính vĩnh viễn** trước khi retry, và lọc một **draw có điều kiện theo scope** bằng cách thu hẹp tập ứng viên trước khi trọng số được áp.

**Why:** (1) 4xx (trừ 429) là câu trả lời cho *payload này* — payload đó bị từ chối y hệt lần sau, nên retry chỉ thêm 60 s/run. 429 là giới hạn đồng thời của platform, nên phải chờ. Phân biệt theo `400 <= status < 500` trước khi tới nhánh 5xx giữ được cả hai. (2) `_draw_neutralization` không thay đổi trọng số đo được (đó là tham số của archive, đã kiểm tra ngoài mẫu) — nó chỉ **loại các mode mà region không có**, rồi trọng số áp lên các mode còn lại. Draw giữ nguyên hình dạng bên trong region.

**Reusable in:** mọi lớp gọi HTTP có vòng retry (dispatcher, poll, measurement); mọi draw có điều kiện theo scope (region/delay/universe) trong `ExpressionBuilder`.

**Sentiment:** 7 — hai mẫu này đều "trả lời dứt khoát ⇒ không hỏi lại", và reviewer sẽ hỏi vì sao 400 không retry trong khi 5xx thì có.

## 2026-11-28T17:28:01Z | code-technique | score: 6

**Where:** audit session 2026-11-29 (MCP `analyzer` + `python-checkup`)

**Pattern:** Chạy `python_checkup_diagnose` ở cấp thư mục gốc để lấy điểm tổng thể, **rồi chạy lại ở cấp package** (`Functions/`) và tách riêng `security` scan cho `Docs/ACE_API__Gold_/` + `Reference-System/` + `.probe/` + `Docs/LLM_example/`.

**Why:** `diagnose` quét theo cây thư mục, không có khái niệm "source của dự án" — repo này chứa reference code theo Rule 16, nên điểm gốc (55/100) pha trộn 168 issue của reference với 9 issue thật. Chạy scoped lại biến "1.611 vấn đề quality" thành con số có thể hành động. Tương tự, `python_checkup_security` trong thực tế chỉ chạy Ruff với rule set `S*`/`SIM*` — **không phải Bandit/CWE**; gọi nó là "security scan" mà không đọc `ruleId` sẽ ra báo cáo sai.

**Reusable in:** mọi lần audit repo có `Docs/ACE_API__Gold_/`, `Reference-System/`, `.probe/` — luôn tách phần reference trước khi chấm điểm hoặc xếp severity.

**Sentiment:** 6 — kỹ thuật tổ chức cuộc audit, dùng lại được cho mọi repo có reference tree.
## 2026-11-28T17:36:00Z | code-technique | score: 7

**Where:** `Functions/submit/dispatcher.py` — `_take()`, `_simulation_started()`, `_simulation_ended()`, `_abandon_simulation()`

**Pattern:** Đặt việc tăng bộ đếm **bên trong** lock của hàm lấy việc, không phải ở đầu hàm xử lý.

**Why:** Hai slot cùng thức dậy sẽ cùng đọc `holds_count()` rồi cùng quyết định "còn chỗ" nếu việc tăng bộ đếm nằm ở hàm khác. Tăng ngay trong `_take()` (dưới lock, cùng lệnh `popleft()`) làm việc kiểm tra và việc đặt chỗ là **một hành động nguyên tử**.

**Reusable in:** mọi hàng đợi có giới hạn tài nguyên dùng chung (kết nối, worker, quota) — bộ đếm phải tăng ở nơi quyết định lấy việc, không ở nơi xử lý việc.

**Sentiment:** 7 — reviewer sẽ hỏi "sao không kiểm tra ở đầu `_run_slot`?"; câu trả lời nằm ở race condition giữa hai thread.


## 2026-11-28T19:57:33Z | code-technique | score: 8

**Where:** `Functions/utils/random.py` — `FloatSampler.sample` (dòng ~233, `return round(value, cls.DECIMALS)`)

**Pattern:** Rounding-after-draw có thể đẩy giá trị ra ngoài khoảng inclusive đã yêu cầu.

**Why:** `round(value, 4)` làm tròn *sau* khi rút, nên khi cận của khoảng có >4 chữ số thập phân (ví dụ `(1.65625, 1.65625)`) giá trị trả về rơi ra ngoài `[min, max]`: `1.65625 → 1.6562`. Đã tái hiện bằng Hypothesis (`Failing test case: lo=1.65625, hi=1.65625`). Lưu ý: **không** reachable với các khoảng thật của pipeline (mọi khoảng đều align 2 chữ số thập phân: `(0.01,0.02)`, `(1.0,2.0)`, `(0.0,1.0)`, `(0.0,0.7)`, `(0.3,1.0)`, `(0.0,0.1)`, `(0.0,0.8)`, `(0.2,1.0)`, `(0.02,0.15)`) — đo 20.000 draw/khoảng ra 0 case vi phạm. Vì vậy đây là **latent bug** (xếp hạng Medium), chỉ thành bug thật nếu ai đó thêm một khoảng không align.

**Reusable in:** mọi sampler có bước làm tròn hậu kỳ. Bài học chung: một bước hậu kỳ (rounding, clamping, filtering) phải được kiểm tra lại tính bất biến "kết quả nằm trong miền đầu vào", vì nó là nơi dễ phá invariant mà không raise.

**Sentiment:** 8 — reviewer sẽ hỏi "tại sao không clamp sau khi round?"; không thấy được trong diff; tái sử dụng được cho mọi sampler.
## 2026-11-29T01:11:45Z | code-technique | score: 7

**Where:** `Functions/submit/brain_api.py` — `fetch_alpha` (vong for/else), `poll_simulation`; `Functions/testing/mock_brain.py` — `_get_alpha`

**Pattern:** `for ... else` khong phan biet duoc "platform tu choi" voi "platform chua san sang", va mock bao gio cung cap case loi.

**Why:** `fetch_alpha` vong `for/else` — khi moi attempt tra HTTP 2xx kem `Retry-After` (alpha chua duoc ghi xong) thi `continue` het luot va rơi vao `else`, raise `MeasurementError("... answered HTTP 200 after 3 attempts")` — bao loi la platform DA TU CHOI, trong khi su that la no CHUA TRA LOI. Da tai hien: message chua "answered HTTP 200 after 3 attempts", so 3 request. Da xac minh `imaplib` gom moi literal thanh tuple `(dat, data)` voi `dat` = dong response tho, nen UID doc duoc tu payload bang regex `UID\s+(\d+)` — dung cho BUG-03.

**Reusable in:** moi vong retry co `else` nen tach "het luot" thanh "het cach", va moi mock HTTP nen co it nhat mot che do sinh ra response khong hop le (thieu header, body rong, so lan tra loi > so attempt) — neu khong, test suite khong bao gio chaym nhanh.

**Sentiment:** 7 — `for/else` la mau hinh sai nham vao; reviewer se hoi "tai sao 200 lai bi bao la tu choi?".

## 2026-11-29T01:38:13Z | code-technique | score: 8

**Where:** `Functions/trigger/mail_trigger.py` — `_messages_from_payload`, `_pair_uids`; `Functions/submit/brain_api.py` — `fetch_alpha`

**Pattern:** Do NOT pair two lists by position unless their lengths are equal — read the identity from the payload itself when the server sends it.

**Why:** `imaplib` gom moi literal thanh tuple `(dat, data)` voi `dat` = dong response tho cua server, va dong do chua UID ("1 (UID 12345 BODY[] {50}"). Ma mail bi expunge giua SEARCH va FETCH thi vang ra nhung moi mail sau no lech MOT vi tri — `zip(reversed(wanted), reversed(messages))` gan UID 104 voi mail cua UID 103. Fix: doc UID tu payload bang regex, va chi fallback sang ghep theo vi tri khi so mail == so uid; mail nao khong xac dinh duoc UID thi BO (khong doan). Verified: mutant "tin vi tri" va mutant "khong doc UID" deu bi test moi giet.

**Reusable in:** moi noi doc danh sach tu server roi ghep theo vi tri — luon hoi "server co gui dinh danh khong?" truoc khi ghep theo thu tu. Ke sung cho `_fetch_alpha`: `for/else` khong phan biet "platform tu choi" voi "platform chua san sang" — phai luu `last_status` de thong diep phan biet.

**Sentiment:** 8 — reviewer se hoi "tai sao doi `(BODY.PEEK[])` thanh `(UID BODY.PEEK[])`?"; cau tra loi nam o payload imaplib, va khong co cach nao khac.

## 2026-11-29T15:25:46Z | code-technique | score: 8

**Where:** Mô phỏng red-team drift — `/tmp/evo/drift4.py` (simulator), `/tmp/evo/paired_test.py` (kiểm định ghép cặp), `/tmp/evo/clean_baseline.py` (baseline sạch vs nhiễm).

**Pattern:** Khi một cơ chế phải học từ chính hành vi của nó, **baseline phải tính trên mẫu đều, không phải mẫu đã chọn lọc** — nếu không, vòng phản hồi đóng lại và tín hiệu tự triệt tiêu.

**Why:** Baseline = rolling mean của reward raw trong group. Nếu tính trên các alpha mà hệ thống **đã chọn**, thì baseline là trung bình của một mẫu đã bị lọc theo chính giá trị reward ⇒ nó trôi theo drift của chính nó. Đo trên 8 seed: trung bình mẫu chọn lọc lệch mẫu đều tới +1.04…+1.78. Hệ quả: biên độ reward của dataset bị drift bị **co** (1.88 khi 5/18 dataset tăng → 0.38 khi 12/18 tăng), reward của dataset không drift bị đẩy xuống âm (−0.04 → −0.42) ⇒ CUSUM báo động sai liên tục, và posterior không hồi phục được. Đổi sang mẫu đều: posterior hồi phục từ −0.11 lên +1.74 (sự thật +1.71).

**Reusable in:** mọi cơ chế khép kín có "chọn → đo → cập nhật chính nó": bandit, A/B test tu chọn, active learning, curriculum. Khi đó, thống kê chuẩn hóa phải lấy từ nguồn **độc lập với quyết định chọn**, hoặc phải dùng **leave-one-out** để baseline của một quan sát không chứa chính nó. Mẹo kiểm tra: dựng **null control** (không drift) và đo metric trước/sau — nếu metric đổi trong null, thì cơ chế đang tự nhiễm.

**Sentiment:** 8 — đây là loại bug âm thầm không thấy được bằng mắt: mọi thứ "chạy", posterior "có số", nhưng số đó vô nghĩa vì cơ chế tự xóa dấu vết của sự thật.

**Tags:** baseline, selection-bias, feedback-loop, simulator, null-control, drift

## 2026-11-29T18:20:00Z | code-technique | score: 7

**Where:** probe MCP server không nằm trong `GetDynamicTools` (kiểm tra `memorygraph`).

**Pattern:** Handshake JSON-RPC trực tiếp qua stdin/stdout — `initialize` → `notifications/initialized` → `tools/list` → `tools/call`, pipe bằng `printf '%s\n'`.

**Why:** Phân biệt "server hỏng" với "Cursor chưa nạp server". Ở đây server chạy tốt (12 tools, tool call thành công) nhưng namespace không xuất hiện trong `GetDynamicTools` ⇒ lỗi nằm ở phía client (Cursor), không phải server.

**Reusable in:** mọi lần debug "MCP không hoạt động".

**Gotchas (3 điều rút ra, đều đã tốn thời gian):**
1. Phải **giữ stdin mở** (thêm `sleep 5` cuối pipe). Nếu stdin đóng ngay, tiến trình `memorygraph` **segfault (exit 139)** trước khi kịp trả lời — nhưng đây là *hậu quả*, không phải nguyên nhân: nguyên nhân là `TypeError: unsupported format string passed to NoneType.__format__` trong `tools/activity_tools.py:75` (`stats['avg_importance']['avg_importance']` là `None` khi `AVG()` trả NULL) — đóng stdin chỉ khiến crash không còn cơ hội trả lỗi. Giữ stdin mở thì tool vẫn trả lỗi `Failed to get memory statistics: ...` ⇒ **phải phân biệt segfault với lỗi tool**.
2. `tools/call` cần tool đúng signature; `create_relationship` yêu cầu `relationship_type` thuộc enum `RelationshipType` của package, không phải chuỗi tự do.
3. Tool MCP của Cursor ép kiểu tham số theo JSON schema: `importance: 0.5` (float) và `days: 30` (int) bị từ chối với lỗi kiểu "is not of type 'number'/'integer'" — phải truyền **số nguyên JSON** cho cả hai, và `get_recent_activity` không nhận `days` kiểu chuỗi.

**Tên namespace của project-scope MCP trong Cursor:** `<project>-<server>`, ví dụ `project-0-Brain-Alpha-API-memorygraph` — không phải tên server gốc (`memorygraph`). `GetDynamicTools({namespace: "memorygraph"})` sẽ báo không tìm thấy dù server đang chạy.

**Gốc rễ của "DB không hoạt động":** `get_recent_activity` (và `recall_memories`/`search_memories` khi truyền `project_path`) lọc theo `json_extract(properties, '$.context_project_path')`. Memory lưu **không kèm `context`** sẽ **không có** field này ⇒ tool trả về 0 dòng ⇒ nhìn như DB rỗng trong khi `get_memory_statistics` vẫn thấy đủ. `store_memory` chỉ ghi `context_project_path` khi truyền `context: {"project_path": "/<abs/path>"}` (`memory_tools.py:50-52`). Sửa: backfill field này vào `properties` của các node cũ (UPDATE JSON, không đụng field khác).

**Khi nào Cursor tự spawn server (đã kiểm bằng log `mcpprocess.log`):**
- **Tự động** mỗi khi bắt đầu một phiên agent / mở workspace: `connecting stdio for "memorygraph"` → `connect_success`, không kèm `reason=`. Lần này: 2026-11-30 01:16:06, khởi động ngay khi có turn đầu tiên.
- **KHÔNG tự động** sau khi sửa `.cursor/mcp.json` lúc Cursor đang chạy: log chỉ có `stopped connection: project-0-Brain-Alpha-API-memorygraph` (2026-11-29 13:46:02, đúng lúc file bị sửa) mà **không** có `connecting stdio` kế tiếp ⇒ cần reload tay (`reason=user_requested`).

**Sentiment:** 7 — mẹo phân định lỗi client/server, tái dùng được cho mọi MCP khác.

**Tags:** mcp, memorygraph, sqlite

## 2026-11-29T19:29:24Z | code-technique | score: 8

**Where:** `.cursor/rules/06-memory.mdc` (recipe section) + `.cursor/rules/RULES-INDEX.md` (token-cost table).

**Pattern:** "Đo chi phí context của rule set, rồi hạ những rule có điều kiện xuống `alwaysApply: false`."

**Why:** 12/13 rule file có `alwaysApply: true` ⇒ toàn bộ text (~65.800 byte ≈ 16.400 token) bị nạp vào context **mỗi lượt**. Đo theo `wc -c` trên `.cursor/rules/*.mdc` rồi phân loại theo `alwaysApply` cho ra con số cụ thể. Sau khi hạ 8 rule có điều kiện xuống `alwaysApply: false` + `description` giàu thông tin: set thường trực còn **4 rule ≈ 23.800 byte ≈ 5.950 token** ⇒ tiết kiệm **~10.700 token/lượt (65%)**. Cơ chế: theo docs Cursor, `alwaysApply: false` + `description` ⇒ "Apply Intelligently" (agent tự kéo rule vào khi mô tả khớp task), còn `alwaysApply: true` luôn nạp. **Lưu ý sau khi user phản hồi:** hạ cả 8 rule là quá tay — rule mà việc thiếu nó sẽ âm thầm phá vỡ một guarantee (edit gate, exception policy, diary trigger) thì phải giữ `alwaysApply: true`. Số cuối cùng: hạ 4 rule (`04`, `09`, `10`, `12`) ⇒ **8 rule ≈ 49.000 byte ≈ 12.250 token**, tiết kiệm **~4.200 token/lượt (25%)**.

**Reusable in:** bất kỳ project nào có nhiều `.cursor/rules/*.mdc`.

**Gotchas:**
1. `description` phải nói **rule đó quyết định gì**, không chỉ nêu tiêu đề — đây là thứ agent match để kéo rule vào. Mô tả quá ngắn ⇒ rule không bao giờ được kéo vào ⇒ rule đó không còn hiệu lực.
2. Rule luôn cần (language, scope, investigate, memory, **edit discipline, silent-control-flow, diary, plain-language**) thì **giữ** `alwaysApply: true`; rule chỉ cần khi đụng số / viết docs / chạy lệnh / đụng reference folder ⇒ hạ. Tiêu chí: *thiếu rule này, agent sẽ làm sai một điều mà không có tín hiệu báo lỗi* ⇒ giữ.
3. Đo trước, đo sau. Không có số thì "tiết kiệm token" là claim không kiểm chứng được.
4. `alwaysApply: false` **không** có nghĩa là rule bị vô hiệu — Cursor có 4 kiểu nạp: `true` (luôn), `false`+`description` (Apply Intelligently), `false`+`globs` (theo file), `false` trần (chỉ khi @-mention). Chỉ hàng cuối mới là "chỉ dùng khi được gọi tên".

**Sentiment:** 8 — con số 65% là thứ reviewer hỏi khi thấy rule set phình to, và cách đo lại dùng được cho mọi repo.

**Tags:** mcp, memorygraph, sqlite, rules, token-cost

## 2026-11-29T19:45:30Z | code-technique | score: 8

**Where:** `.cursor/rules/06-memory.mdc` (Before starting a task + Recipe) và `Docs/system/ops/Tool-Install.md` (Bước 11.3).

**Pattern:** "Chọn tool truy vấn theo *loại* truy vấn, không theo tên tool."

**Why:** Đọc mô tả tool chính thức của MemoryGraph 0.12.4 (PyPI + memorygraph.dev) cho thấy `recall_memories` là **fuzzy conceptual matcher** và "LESS EFFECTIVE FOR: acronyms, proper nouns, exact technical terms" — còn `search_memories` được dặn dùng "FIRST (not recall)" cho đúng các loại đó. Đây chính là nguyên nhân gốc của hiện tượng `recall_memories(query="Rule 06 memorygraph")` → 0 hit. Kiểm chứng sống: `search_memories(tags=["memorygraph"])` trả **3 node**, trong khi `recall_memories(query="memorygraph")` chỉ trả **1**.

**Reusable in:** mọi MCP server có cặp tool "fuzzy search" + "exact search" (memorygraph, và các server tương tự).

**Gotchas:**
1. **Acronym phải nằm trong `tags`, không chỉ trong `content`.** Docs: "tags provide exact match fallback for reliable retrieval." `tags` cũng tự normalize lowercase.
2. **Fuzzy match càng dài càng hụt** — truy vấn dài không trả về nhiều hơn, mà trả về **ít hơn**.
3. **`create_relationship` nhận `context` text tự do** và tự parse thành `scope`/`components`/`conditions`/`evidence`/`temporal`/`exceptions` (`utils/context_extractor.py`) ⇒ đó là cấu trúc mà `search_relationships_by_context` truy vấn. Truyền **một câu mô tả**, không truyền từ khoá.
4. **Drift docs ↔ code 0.12.4**: (a) docs quảng cáo "Session Briefings: Yes" nhưng `server.py` ghi *"Removed: intelligence_tools, integration_tools, proactive_tools (moved to experimental/)"* ⇒ briefing **không** được expose; `MEMORY_SESSION_BRIEFING` vẫn mặc định `true` nhưng vô tác dụng → dùng `get_recent_activity` thay thế. (b) `memory_mode` **không tồn tại** trong package (grep 0 kết quả) — hướng dẫn cho Claude Code, không phải setting server. (c) docs nói `MEMORYGRAPH_DATA_DIR`, build cài đặt đọc `MEMORY_SQLITE_PATH`. (d) `temporal_tools.py` (`query_as_of`, `get_relationship_history`, `what_changed`) + `migrate_database` có trong code nhưng **không** thuộc profile nào.
5. **Không có daemon.** Docs nói rõ: *"MemoryGraph is an MCP tool provider, not an autonomous agent… nothing is saved without explicit instruction."* Server không watcher, không session hook. DB đổi **chỉ** khi Agent gọi tool ⇒ một phiên không lưu gì thì DB giữ nguyên, và đó là hành vi đúng.

**Sentiment:** 8 — nguyên nhân gốc của một lỗi retrieval đã lặp lại nhiều lượt, và cách dùng đúng theo tài liệu chính thức.

**Tags:** mcp, memorygraph, sqlite, retrieval

## 2026-11-29T19:52:00Z | code-technique | score: 8

**Where:** `.cursor/hooks.json` + `.cursor/hooks/memory_hook.py` (mới), `.cursor/rules/06-memory.mdc`, `Docs/system/ops/Tool-Install.md` (Bước 11.7 mới).

**Pattern:** "Bắt đồ thị tự cập nhật ở hai đầu phiên bằng Cursor hook, thay vì cấm agent ghi."

**Why:** MemoryGraph không có daemon (docs: *"nothing is saved without explicit instruction"*) ⇒ chỉ Rule 06 thì DB chỉ đổi khi Agent *chủ động* gọi `store_memory`. Cursor có sẵn hai hook đúng chỗ: `sessionStart` (inject `additional_context` = briefing ký ức vào context đầu chat) và `sessionEnd` (đọc transcript vừa kết thúc ⇒ ghi DB). Hook nói chuyện MCP JSON-RPC qua stdio với `memorygraph` (không dùng đường dẫn MCP của Cursor — hook không nằm trong agent loop).

**Reusable in:** mọi project dùng MCP server có storage riêng (memorygraph, và bất kỳ server stateful nào).

**Gotchas:**
1. **Cursor KHÔNG có biến môi trường tên hook.** Documented vars chỉ gồm `CURSOR_PROJECT_DIR`, `CURSOR_VERSION`, `CURSOR_USER_EMAIL`, `CURSOR_TRANSCRIPT_PATH`, `CURSOR_CODE_REMOTE`, `CURSOR_PLUGIN_ROOT`, `CLAUDE_PROJECT_DIR`. ⇒ Hook nhận danh tính qua `argv[1]`, `hooks.json` truyền tường minh `sessionStart` / `sessionEnd`. Thử `CURSOR_HOOK_NAME` là **chạy được nhưng rơi vào nhánh else ⇒ hook im lặng, không ghi gì** — đây là lý do lần test đầu ra 0 node.
2. **Transcript nằm ở** `~/.cursor/projects/<project-slug>/agent-transcripts/<session_id>/<session_id>.jsonl` — mỗi session một thư mục, tên file trùng session id. Glob `*/<id>.jsonl` dưới `~/.cursor/projects` **không** tìm thấy gì (đã thử, ra `None`).
3. **Transcript format**: mỗi dòng là JSON `{role, message:{content:[{type:"text"|"tool_use", ...}]}}`; `role` chỉ có `user`/`assistant`; **không có** block `tool_result` trong file — chỉ có `tool_use` và `text`. Nên hook chỉ đọc được phần agent **đã nói**, không đọc được output của tool ⇒ phải chấp nhận giới hạn này khi thiết kế bộ lọc.
4. **`search_memories` với `query` + `tags` cùng lúc thì không khớp** (query phải xuất hiện trong title/content). Chống trùng ⇒ chỉ dùng `tags`, không kèm `query`.
5. **Bộ lọc phải theo *tiêu đề markdown*, không theo *đoạn text***: cắt theo `## `/`### ` rồi yêu cầu (a) tiêu đề có marker, (b) thân ≥ 200 ký tự, (c) loại tiêu đề dạng chat. Cắt theo đoạn text ⇒ 10 node/phiên toàn text rác.
6. **Tiêu đề dạng đề xuất phải ghi tiền tố `[HYPOTHESIS]`** — Rule 06 đòi phân biệt fact với hypothesis *ngay trong title* để lần sau không nhầm.
7. **Hook phải tự spawn server** (`MEMORY_SQLITE_PATH` trỏ đúng DB) — không giả định server do Cursor spawn reachable được.
8. `uv run python ...` chạy được từ hook (Python 3.14.3 trong env của project) — nhất quán với Rule 12.

**Sentiment:** 8 — biến một giới hạn kiến trúc (không có daemon) thành cơ chế tự động thật sự, có bằng chứng chạy được.

**Tags:** mcp, memorygraph, hooks, tooling

## 2026-11-29T20:08:04Z | code-technique | score: 7

**Where:** `tests/conftest.py` (`isolated_evolve`), `Functions/evolve/ledger.py`, `Functions/constants.py`.

**Pattern:** **Mọi side-effect ghi ra đĩa của test suite phải được dẫn vào `tmp_path` bằng một autouse fixture**, và **không** được dựa vào việc "test kết thúc thì thread cũng kết thúc".

**Why:** Test suite đã ghi 125 dòng vào `Evolve/field_ledger_2026-11.jsonl` thật — mỗi dòng là một alpha **giả** (`alpha_id` lặp `alpha0001`, `sharpe: 1.8`, `turnover: 0.21` — giá trị hard-code của `MockBrain`). Nguyên nhân **không** phải fixture thiếu: fixture `isolated_evolve` **đã** monkeypatch `const.EVOLVE_DIR`, và `ledger.py` đọc `const.EVOLVE_DIR` **lúc ghi** (runtime), nên monkeypatch có hiệu lực trong phạm vi test.

Nguyên nhân thật là **tiến trình con**, và nó phải được tìm bằng phép thử loại trừ (chạy từng file test một, xem file ledger có bị ghi không): 4 file integration (`test_two_runs_integration`, `test_run_signals`, `test_stop_without_notify`, `test_mail_stop_integration`) — chúng gọi `subprocess.Popen([sys.executable, "main.py"])`, tức **một tiến trình mới**, không phải thread. Tiến trình mới **không thừa hưởng** monkeypatch của test, nên nó đọc `const.EVOLVE_DIR` từ đường dẫn gốc và ghi vào đó.

⇒ Hai lớp sửa, và **cả hai** đều cần:

1. **Fixture `isolated_evolve` phải `scope="session"`**, dùng `tmp_path_factory` (một thư mục cho cả session). Lý do: `monkeypatch` là function-scoped và bị undo ngay khi test kết thúc, còn thread của dispatcher có thể còn sống và ghi **sau** đó ⇒ nó ghi vào đường dẫn gốc, vì đường dẫn gốc là giá trị mà hằng số mang lại. `tmp_path` function-scoped bị xoá khi test kết thúc nên không dùng được; `tmp_path_factory` giữ thư mục sống suốt session.
2. **Tiến trình con phải được nói đường dẫn bằng biến môi trường**, không bằng fixture: `env["BRAIN_EVOLVE_DIR"] = str(results_dir / "Evolve")`. Đây là lý do `Functions/constants.py` đọc `EVOLVE_DIR` từ `os.environ` — **biến môi trường là hợp đồng duy nhất với một tiến trình mới**, monkeypatch không vượt qua được ranh giới đó.

Bài học rút ra: **khi một side-effect ra đĩa phải được cô lập, hãy cô lập ở TẦNG ĐÍCH (đường dẫn file), không chỉ ở tầng cấu hình**. Tầng cấu hình (`monkeypatch` một module attribute) chỉ giữ được trong phạm vi đồng bộ của test; nó không vượt qua được ranh giới tiến trình, và cũng không vượt qua được thời điểm teardown của test.

**Reusable in:** mọi feature mới ghi ra đĩa (`results/`, `cache/`, `Evolve/`), mọi test có thread nền.

**Sentiment:** 7 — lỗi này gần như không thể phát hiện bằng cách nhìn code (mọi thứ đều "đúng"), và hậu quả là **dữ liệu nghiên cứu bị nhiễm** — loại lỗi mà reviewer không thấy nhưng lại làm mọi con số sau này sai.

**Tags:** evolve-ledger, feedback-loop, diary-tagging

## 2026-11-29T20:08:04Z | code-technique | score: 6

**Where:** `Functions/generation/expression_builder.py` (`_draw_theme_field`, `_draw_dataset`), `Functions/evolve/weights.py`.

**Pattern:** **Draw 3 tầng: category → dataset → field.** Tầng category và dataset bốc theo **posterior** (Thompson sampling) khi có trọng số; tầng field bốc **đều trong dataset** đã chọn.

**Why:** Bốc field đều trên **toàn bộ category** sẽ khiến dataset lớn được bốc nhiều hơn dataset nhỏ — đo được: category `model` chứa 40% field của một scope. Bốc theo tầng làm phân phối field phản ánh **chất lượng của dataset**, không phải **kích thước của dataset**. Đây cũng là lý do attribution dùng khoá `(datasetid, type)`: cùng một `datasetid` ở MATRIX và ở VECTOR là **hai tập field rời nhau** (0 fieldid chung trong 41 scope).

**Reusable in:** mọi cơ chế chọn phân tầng; nguyên lý chung — **tầng trên định khung, tầng dưới lấy đều trong khung đã chọn**.

**Sentiment:** 6 — reviewer sẽ hỏi "tại sao không bốc đều field trong category", và câu trả lời nằm ở số đo.

**Tags:** field-metadata, scope-as-filter, feedback-loop

## 2026-11-30T10:24:41Z | code-technique | score: 7

**Where:** `Functions/evolve/weights.py` (docstring module + `WeightTable.pick`), `Functions/generation/expression_builder.py` (`_draw_theme_field`).

**Pattern:** **Docstring phải mô tả đúng thuật toán đang chạy — và "Thompson sampling" có hai biến thể khác nhau về hành vi.**

**Why:** Docstring cũ của `weights.py` nói draw "takes the one it drew highest" (argmax), trong khi code làm **softmax phân phối theo giá trị đã rút**. Khác biệt không phải hình thức — đo trên 3 candidate với hậu nghiệm `(3, 0.5)` / `(0, 0.5)` / `(-3, 0.5)`: argmax chọn cái đầu **100%** (không bao giờ thăm dò candidate còn lại), còn softmax chọn 87% và vẫn để 4% cho cái tệ nhất. Code đúng hơn docstring — nhưng người đọc docstring sẽ hiểu sai cơ chế, và §5.3/§6 của đặc tả cũng lặp lại claim sai.

Một hệ quả thứ hai phát sinh từ cách softmax xử lý candidate **chưa từng biết**: candidate không có hậu nghiệm nhận giá trị `0.0` **cố định**, còn candidate đã biết ở cùng trung bình rút \(\theta \sim \mathcal N(0,1)\) ⇒ \(\mathbb E[e^\theta] = e^{1/2} \approx 1.65\). Tức candidate **đã biết** nặng hơn ~65% candidate **chưa biết**. Tổng thể vẫn đúng hướng (đo trên scope thật: 5 dataset biết / 39 chưa biết ⇒ 84.4% draw về nhóm chưa biết, thay vì 88.6% đều) — nhưng đó là **bias có hệ thống**, không phải tính ngẫu nhiên trung tính, và phải được ghi ra thay vì coi là "đều".

**Reusable in:** mọi cơ chế lấy mẫu từ phân phối hậu nghiệm (bandit, Thompson sampling, softmax sampling); và mọi lần docstring mô tả thuật toán xác suất — phải **đo** phân phối ra, không suy từ tên hàm.

**Sentiment:** 7 — sửa được một claim sai đang lặp ở 3 nơi (docstring, `expression_builder.py`, đặc tả §11.8), và phát hiện ra một bias có hệ thống mà tên hàm che giấu.

**Tags:** evolve-ledger, thompson-sampling, feedback-loop

## 2026-11-30T16:37:58Z | code-technique | score: 7

**Where:** `Functions/evolve/scoring.py` (`context_key`, `DatasetScores._build`), `Functions/evolve/ledger.py`, `Functions/submit/dispatcher.py` (`_write_ledger`).

**Pattern:** **O bối cảnh phai la hang so voi so mau, va mau phai tach theo cap.**

**Why:** Hai cap cua mot mau cho hai ket luan **trai nhau**, va phai tach ra moi dung:

- **Mau cap alpha** (reward cua tung alpha): mot mau **da chon loc** co gia tri trung binh CAO hon mot mau deu. Do la hieu ung chon loc. §8B.9.1 do duoc: lech +1.04…+1.78.
- **Mau cap dataset** (trung binh reward cua tung dataset): mot dataset bi chon loc nhieu hon cung co nhieu quan sat hon, nhung **diem cua no** khong lech nhieu, no chi lech khi mau cua no nho.

⇒ Mot phong thuc do baseline phai noi ro **no do cap nao**. Do cap alpha thi baseline rat quan trong (arm deu bat buoc); do cap dataset thi it quan trong hon nhieu.

**Ky thuat do:** `context_key` dung `(mode, region, delay, neutralization, decay)` va **khong** dung `truncation` — `truncation` la float lien tuc (`FloatSampler.DECIMALS = 4`) ⇒ 94.3% o settings co n = 1 ⇒ baseline lap ve 0. Do tren ledger that 2026-11-30: **23 o cho 24 dong**, 22 o co dung 1 alpha. ⇒ **O cell rat nho** ⇒ can do tren mot run `regular` that truoc khi chot khoa baseline.

**Reusable in:** moi noi can uoc luong "gia tri trung binh cua mot nhom"; va moi khi doc mot claim do cua tai lieu, **kiem tra no do cap nao** truoc khi dung.

**Sentiment:** 7 — tach duoc hai cap mau la mat xo giup tranh chap giua mot claim cua tai lieu va ket luan cua rieng toi.

**Tags:** baseline, selection-bias, evolve-ledger, scope-as-filter

## 2026-12-01T02:47:19Z | code-technique | score: 7

**Where:** `Functions/catalog/data.py:556` (`CatalogBuilder.datasets_of`) và `Functions/generation/expression_builder.py:673` (`_draw_dataset`)

**Pattern:** Loại dataset đã cạn khỏi ứng viên của draw 3 tầng bằng cách truyền `exclude` (tập field id lá trước đã lấy) xuống tầng catalog.

**Why:** Draw 3 tầng (category → dataset → field) rút ra một dataset rồi mới rút field trong dataset đó. Một dataset chỉ còn MỘT field (`other351` ở USA delay 0 TOPSP500) thì lá 2 không còn field nào để lấy → alpha chỉ có 1 field thay vì 2. Test `test_a_drawn_field_is_inside_the_named_category` fail với tỉ lệ ~0.3%/draw (1/300) — pass khi chạy riêng, fail khi chạy cả suite, nên nó là flaky chứ không phải pollution. Sửa: `datasets_of` nhận `exclude` và loại các dataset mà **mọi** field drawable của nó đã bị lấy. Sau sửa: 0/600 fail.

**Reusable in:** Mọi draw phân tầng mà tầng dưới là tập con của tầng trên — draw theo nhóm, draw theo ngành, hay bất kỳ hierarchy nào mà một node có thể cạn.

**Sentiment:** 7 — reviewer sẽ hỏi "sao không chỉ cần loại dataset đã dùng?"; câu trả lời nằm ở việc field bị loại (không phải dataset) mới là thứ cạn, và test double trong `tests/test_main_logic.py` phải theo đúng chữ ký của contract.

**Tags:** expression-builder, catalog, flaky-test, field-metadata


## 2026-12-01T03:19:11Z | code-technique | score: 8

**Where:** `Functions/evolve/cache.py:307` (`WeightCache.observe_alpha`), `Functions/generation/expression_builder.py:713` (`_draw_scope`), `Functions/generation/expression_builder.py:723` (`_draw_theme_field`)

**Pattern:** Chuẩn hoá **mọi** phần tử của khoá cache thành `str` ở cả hai đầu (ghi và đọc), và trả khoá đã chọn từ `cache.pick` theo đường dẫn chứ không phải tên rời.

**Why:** Ba lỗi cùng một nguyên nhân — khoá của cache là chuỗi, còn dữ liệu sống là hỗn hợp (`delay` là `int` ở scope pool, `categoryid`/`subcategoryid` là chuỗi từ catalog). Hệ quả: (1) `observe_alpha` đọc `row["scope"]` trong khi ledger row phẳng lưu `region`/`delay`/`universe` ở top-level → cache **không bao giờ nhận quan sát nào**; (2) `cache.pick` trả về cả khoá `(region, delay)` nên `pairs_by_region[('GLB',)]` → `KeyError` làm run chết; (3) khoá đọc từ file (string) lệch khoá ghi (int) nên ô đã đo lại bị coi như chưa đo. Sửa: `str()` mọi bước khi tạo khoá, và dùng `next(name for name in names if str(name) == picked[i])` để **map ngược** về giá trị gốc của catalog — vì tên dataset/category trong catalog không phải luôn là chuỗi đã biết.

**Reusable in:** Mọi cache phân tầng mà khoá ghép từ nhiều nguồn dữ liệu khác nhau (catalog, scope pool, ledger).

**Sentiment:** 8 — ba bug im lặng, trong đó một bug làm toàn bộ cơ chế học không học gì mà không có lỗi nào được báo; reviewer sẽ hỏi "tại sao key là string".

**Tags:** weight-cache, evolve-ledger, catalog, expression-builder


## 2026-12-01T18:35:32Z | code-technique | score: 8

**Where:** `Functions/evolve/cache.py:observe_alpha`, `Functions/evolve/scoring.py:BaselinePool`, `Functions/submit/dispatcher.py:_update_cache`, `Functions/pipeline/pipeline.py:cache = WeightCache()`.

**Pattern:** **Một alpha là một phiếu ở mỗi tầng của cache** — dedupe theo *đường dẫn* (`category`, `subcategory`, `dataset`) trong `observe_alpha`, không theo *field*. Và: **pool của mẫu đều phải có cả cha** — `BaselinePool.add` ghi một mẫu vào **mọi** ô trong chuỗi `baseline_cells`, nên mẫu dồn lên ở ô rộng và ô cha trả lời được khi ô con thiếu.

**Why:** Hai lỗi cùng một dạng — *một phép đo, nhiều lần đếm*. (1) `observe_alpha` lặp `row["fields"]` và gọi `observe("category", ...)` mỗi vòng: alpha đọc 3 dataset cùng category cho category đó **3** phiếu, nên một category bị đọc nhiều lần trong một alpha nặng gấp số lần đọc. (2) `BaselinePool` chỉ lưu ô đúng ⇒ ô cha **không bao giờ** có mẫu ⇒ fallback ô cha là chữ rỗng. Sửa: dedupe theo đường dẫn, và `add` ghi vào cả chuỗi ô.

**Kẹt chặt quan trọng:** `BaselinePool.baseline` trả về `(baseline, n, cell)` — `cell` đi kèm là để biết **baseline rộng bao nhiêu**. Ô con với 1 mẫu không tự trả lời (mẫu đó chính là alpha đang đo ⇒ phần dư bằng 0), nhưng khi **không** ô nào trong chuỗi đạt `MIN_BASELINE_SAMPLES` thì ô có **nhiều mẫu nhất** trả lời — một ô rộng có 3 mẫu vẫn nói giá trị thị trường tốt hơn là không có gì.

**Reusable in:** Mọi cơ chế attribution phân tầng: mỗi đơn vị đo (alpha, experiment) là một phiếu ở mỗi tầng; mọi bảng chuẩn hoá theo nhóm cần fallback nhóm cha.

**Sentiment:** 8 — hai bug im lặng trong chính cơ chế học; bug (2) làm toàn bộ cơ chế **chưa bao giờ** ghi được một byte, và không có lỗi nào được báo.

**Tags:** weight-cache, evolve-ledger, baseline

## 2026-12-02T04:18:28Z | code-technique | score: 9

**Where:** `Functions/trigger/mail_trigger.py:_candidate_uids` (SEARCH), `_find_action_mail` (FETCH), `_pair_uids`.

**Pattern:** **IMAP có hai hệ số đánh số mail, và chúng trôi xa nhau theo thời gian.** `client.search()` trả về **sequence number** (vị trí của mail trong INBOX); `client.fetch()` trả về **UID** trong header (`UID 45769`). Chỉ khi mailbox còn non trẻ thì hai hệ số trùng nhau. Sửa: dùng `client.uid("SEARCH", ...)` và `client.uid("FETCH", ...)` — cả hai theo UID, khớp 1-1 với UID trong header.

**Why:** Watcher ghép cặp mail bằng `uid in by_uid` (an toàn: mail không xác định được uid thì **drop**, không đoán). Nhưng SEARCH trả sequence ⇒ **không key nào trùng** ⇒ mọi mail của window bị drop ⇒ `_find_action_mail` trả `None` ⇒ watcher im lặng, **không một dòng log nào**. Đo trên mailbox thật (2026-12-02, 23 262 mail): mail cuối có sequence `23262` nhưng UID `45769`; `giao(seq, uid) = 0`. Run trước đó vẫn chạy được vì lúc đó mailbox còn nhỏ và hai hệ số còn trùng.

**Bài học:** một cơ chế *âm thầm* chết dần theo kích thước dữ liệu là kiểu lỗi tệ nhất — nó chạy đúng khi viết và hỏng khi dùng thật. Test với fake IMAP **phải có `uid()`**, nếu không test sẽ xanh trong khi code chết.

**Reusable in:** Mọi client IMAP; và tổng quát: **mọi chỗ ghép kết quả của hai lệnh khác nhau phải dùng cùng một hệ số định danh.**

**Sentiment:** 9 — chặn toàn bộ trigger từ xa; không có lỗi nào được log, chỉ có "run không chạy".

**Tags:** imap, trigger, mail, uid, sequence-number, silent-failure

## 2026-12-02T13:58:11Z | code-technique | score: 7

**Where:** `Functions/constants.py:clears_threshold` (helper mới), `Functions/submit/dispatcher.py:_process_completed` (bước 2) và `_platform_gate` (bước 3), `main.py:run_summary`.

**Pattern:** **Quy tắc so sánh có dấu phải nằm ở MỘT chỗ, không rải `if region == "CHN"` ở từng nơi.** Helper `clears_threshold(value, threshold, region, strict=False)` gộp luật: CHN so giá trị có dấu, region khác so độ lớn; `strict` phân biệt hai ngữ nghĩa biên mà hai chỗ gọi **không đồng ý** — sharpe đạt ngưỡng khi **bằng** (`>=`), fitness phải **vượt** (`>`).

**Why:** Trước đó `abs()` nằm rải ở 3 nơi khác nhau (dispatcher bước 2, `_platform_gate`, `main.py` tổng kết) và luật reward của `evolve/scoring.py` nằm ở nơi thứ 4 với công thức riêng. Bốn cách nói về cùng một câu hỏi ("alpha này có đạt không?") là cách chắc chắn chúng sẽ trôi khỏi nhau. Helper một chỗ + một hằng số `SIGNED_REWARD_REGIONS` làm cho "CHN là ngoại lệ duy nhất" trở thành **một điều kiện duy nhất** thay vì ba.

**Reusable in:** Mọi nơi có ngoại lệ theo vùng địa lý (region, market, sàn giao dịch). Pattern tổng quát: **tách "so sánh" khỏi "ngữ nghĩa biên"**, và khi hai chỗ gọi cần hai ngữ nghĩa biên khác nhau thì để tham số tường minh thay vì sửa logic ở từng chỗ.

**Bài học:** Khi sửa một quy tắc phán đoán, phải **grep toàn repo** theo biểu thức (`abs(`, tên biến) chứ không chỉ sửa chỗ đang có triệu chứng. Ở đây `main.py` tổng kết cũng dùng `abs()` — sửa thiếu nó thì tổng kết của run sẽ **đếm khác** với số ứng viên mà dispatcher ghi ra.

**Sentiment:** 7 — 4 chỗ gộp còn 1, không đổi hành vi ngoài CHN.

**Tags:** helper, threshold, chn, signed-reward, single-source-of-truth

## 2026-12-02T18:08:10Z | code-technique | score: 6

**Where:** `Docs/research/concept/generation/evolve-field-attribution.md` (17 trich dan so dong), `Functions/evolve/scoring.py`, `Functions/evolve/cache.py`, `Functions/submit/dispatcher.py`.

**Pattern:** **So sanh hieu luc docstring voi body, va so sanh con so dong cua trich dan voi code that.** Mot tai lieu co the dung ve *khai niem* nhung sai ve *vi tri*: `constants.py:801` tro toi mot dong comment trang tri, khong phai `METRICS_CSV_COLUMNS` (thuoc dong 947).

**Why:** Hai loai drift tach biet va deu khong loi ra bang test: (1) tai lieu mo ta hanh vi da doi - chi doc code moi bat; (2) trich dan so dong lech - chi doc lai file moi bat, va chi xay ra khi file bi sua o cho khac. Ca hai cung gay "doc sai ma test van xanh".

**Reusable in:** Moi tai lieu co trich dan `file.py:NNN`. Kiem tra bang script doc so dong thay vi tin vao con so.

**Sentiment:** 6 - quy trinh kiem tra dung, nhung kiem tra bang tay.

**Tags:** docs-drift, docstring

## 2026-12-02T18:21:28Z | code-technique | score: 7

**Where:** `Functions/evolve/cache.py` (`probabilities`, `pick`), `Functions/evolve/weights.py` (xoá), `Functions/pipeline/pipeline.py` (`_weights_from_ledger`, xoá), `Functions/generation/expression_builder.py` (`__init__`).

**Pattern:** **Khi cache giữ hai moment (mean va mean_reward2) nhung doc chi dung mean, thi cot thu hai la cot chet — va phai sua o noi doc chu khong phai o noi ghi.**

**Why:** `probabilities()` lay `mean, _ = self.posterior(...)` roi dua `mean` thang vao softmax. Variance bi bo, nen `mean_reward2` khong anh huong gi den draw. Sua bang cach rut `theta` tu hau nghiem (`rng.normal(mean, sqrt(var))`) roi softmax gia tri rut — day la Thompson sampling that, va no dung nguyen tac cua `WeightTable.pick()` da bi xoa. Cach nay **khong doi hanh vi draw** o `UNIFORM_ARM_PROBABILITY = 1.0`: moi tang draw kiem tra `self.arm != "weighted"` truoc khi goi `cache.pick()`, nen khi 100% alpha la arm deu thi `pick()` khong bao gio duoc goi.

**Reusable in:** moi noi doc mot hau nghiem ma bo mot phan cua no. Phan bi bo khong phai "du phong" — no la thu **dang quyet dinh** giua tham do va khai thac, va bo no la lam hai candidate khac nhau tro thanh mot.

**Sentiment:** 7 - reviewer se hoi "tai sao `mean_reward2` duoc ghi ma khong dung", va cau tra loi phai la "vi no dang dung".

**Tags:** thompson-sampling, weight-cache, evolve-ledger

## 2026-12-02T18:21:28Z | code-technique | score: 7

**Where:** `Functions/evolve/weights.py` (xoá), `Functions/pipeline/pipeline.py` (`_weights_from_ledger`, xoá), `Functions/generation/expression_builder.py` (`__init__` — tham so `weights=` xoá), `Functions/evolve/scoring.py` (`context_key` — giu).

**Pattern:** **Mot lop trung gian bi khoi tao nhung khong ai doc la mot mau hinh "hai noi noi hai dieu" — va phai xoa, khong giu lam du phong.**

**Why:** `WeightTable` duoc truyen vao `ExpressionBuilder` qua `weights=` va **khong co cho nao doc `self.weights`**. `_weights_from_ledger()` goi `DatasetScores()` de dung ledger, roi ket qua bi bo qua. Ca hai deu la **ban rut gon cu** (2 tang, category + dataset) cua co che 6 tang. Giu chung la nghia la co hai noi cau truc "cach draw khac nhau", va mot trong hai se chet lai ma nguoi doc khong biet. `context_key` thi khac: no khong ai goi trong code runtime nhung **quyet dinh thiet ke** cua no (khong dua `truncation` vao khoa o) duoc ghi trong test — xoa no la xoa mot quyet dinh da chot, nen giu lai va sua docstring cho dung (no la khoa cho **phan tich** theo o, khong phai cho draw).

**Reusable in:** moi lop trung gian giua nguon su lieu va noi dung. Neu khong co `self.<ten>` nao doc no, xoa. Neu no mang mot **quyet dinh** (khong phai mot tinh nang), giu va goi ro no la gi.

**Sentiment:** 7 - xoa code chet la de, nhung phan biet "code chet" voi "quyet dinh da chot" thi can tinh.

**Tags:** weight-cache, evolve-ledger, docs-drift

## 2026-12-03T09:22:04Z | code-technique | score: 7

**Where:** `Functions/constants.py` (`EXPLOIT_MODES`, `uniform_arm_probability()`), `Functions/generation/expression_builder.py` (`draw_arm()`), `Functions/submit/dispatcher.py` (`_update_cache()`), `Functions/pipeline/pipeline.py` (bước 6)

**Pattern:** **Một hằng số hằng (hằng số + hàm tra cứu) ở `constants.py`, và các nơi tiêu thụ đọc hàm chứ không đọc hằng số.** `UNIFORM_ARM_PROBABILITY` giữ nguyên là "tỷ lệ của mode thu thập"; `uniform_arm_probability(mode)` là hàm duy nhất trả lời "tỷ lệ của mode này" — mode khai thác trả 0.0. Nơi tiêu thụ: `draw_arm()` (đọc `self.mode` của builder) và `_update_cache()` (đọc `self.mode` của dispatcher). `mode` được gán **sau** khi builder được dựng (`expressions.mode = mode`), không phải qua kwarg của `__init__` — vì `RunPipeline` nhận `expression_class` từ tham số, và test thay nó bằng một fake không có kwarg đó.

**Why:** Nếu `mode` là kwarg của `__init__`, mọi fake builder trong test phải nhận kwarg mới ⇒ mọi test phải sửa. Gán thuộc tính sau khi khởi tạo giữ **seam** của pipeline: `expression_class` chỉ cần có `pools_of()` và `draw_arm()`. Đồng thời: quy tắc "mode khai thác không ghi cache" phải nằm ở **hai** nơi — nơi vẽ arm (để mọi alpha là arm có trọng số) và nơi ghi cache (để không dạy lại bảng) — và cả hai đọc cùng một danh sách `EXPLOIT_MODES`, nên chỉ có một nơi nói "mode nào khai thác".

**Reusable in:** mọi cặp "hằng số + ngoại lệ theo mode"; mọi khi một tham số phải trở thành hàm của mode mà vẫn giữ hằng số cũ nguyên vẹn cho mode còn lại.

**Sentiment:** 7 - reviewer sẽ hỏi "vì sao không set `UNIFORM_ARM_PROBABILITY = 0.0` cho mode theme?" và câu trả lời là hằng số đó phục vụ **hai** mode thu thập cùng lúc; đổi nó sẽ phá cả hai.

## 2026-12-06T11:41:58Z | code-technique | score: 8

**Where:** `Functions/submit/dispatcher.py` — `_wave_open` / `_wave_post_answered` (khoảng dòng 260–370)

**Pattern:** **Wave estimator** — suy ra một ngưỡng của server từ *nhóm request đang bay cùng lúc*, bằng cách đếm **số request server đã nhận**, chứ không phải số request server đã **trả lời trước**.

**Why:** Khi N request được gửi đồng loạt, câu trả lời về **không theo thứ tự gửi**. Nên "request bị từ chối" không phải cái cuối cùng client gửi, và cũng không phải cái client nghe thấy đầu tiên. Đếm *câu trả lời đã đến* lúc bị từ chối ⇒ kết quả phụ thuộc thứ tự ⇒ **flaky**. Đếm *số request server đã nhận* trong wave ⇒ kết quả **không phụ thuộc thứ tự** ⇒ tất định.

Ba mảnh ghép:
1. Mỗi request mang **record riêng** của nó (`[generation, sent_at, answered?, accepted?]`) — record được khớp bằng `sent_at` (mốc thời gian **gửi**), không phải bằng thứ tự câu trả lời.
2. `sent_at` được mang **theo job** từ lúc pop khỏi hàng đợi tới lúc POST, vì có độ trễ giữa "pop" và "gửi socket" ⇒ `sent_at` phải đo ở đúng chỗ gửi.
3. Ngưỡng chỉ được **chốt** khi wave **lắng xuống** (mọi request đã trả lời), vì một request còn bay có thể vẫn được nhận ⇒ đếm thiếu.

**Reusable in:** bất kỳ chỗ nào client phải suy ra giới hạn của server từ tín hiệu từ chối — rate limit, connection pool, số worker, quota.

**Sentiment:** 8 - reviewer sẽ hỏi "tại sao không đếm số slot client đang giữ?"; câu trả lời nằm ở tính không-xác-định của thứ tự trả lời, và đó là điều khó thấy trong diff.

## 2026-12-06T15:44:25Z | code-technique | score: 7

**Where:** `Docs/README.md` (toàn bộ), `Diary/*.md`, `.cursor/rules/09-docs-reference-git.mdc` §1

**Pattern:** **Đổi chỗ một thư mục ⇒ phải truy vết đường dẫn ở ba nơi, không chỉ file bên trong nó.** Khi `ACE_API__Gold_/` chuyển từ gốc repo vào `Docs/`, có ba loại tham chiếu chết theo, và mỗi loại cần cách sửa khác nhau:

1. **Link tương đối trong markdown** (`](../research/...)`) — tự đúng lại khi file đứng yên ở thư mục con; chỉ hỏng nếu file bị dời sang nhánh khác. Kiểm bằng cách resolve từng link trong `Docs/`.
2. **Đường dẫn tuyệt đối ghi trong prose** (`` `Docs/ace-simulation.md` ``) — phải sửa tay, và sửa bằng `sed` trần sẽ **ăn mất tiền tố đã sửa**: `Docs/Docs/ace-simulation.md`. Dùng lookbehind `(?<!Docs/)\bACE_API__Gold_/` để chỉ thay lần chưa có tiền tố.
3. **Đường dẫn nằm trong rule file** — Rule 09 §1 là *danh sách path* của reference folder, nên nó phải theo khi folder đổi chỗ; nếu không, exclusion khỏi analysis tooling sẽ trỏ vào thư mục không tồn tại và im lặng bỏ sót.

**Why:** Rule 10 §6 yêu cầu "mọi relative link còn sống" nhưng chỉ nói về *link*. Path ghi trong prose, path trong rule, và path trong docstring là ba thứ khác, và cả ba đều chỉ chết khi folder đổi chỗ. Một lần `git mv` để lại 283 tham chiếu chết trong Diary — Diary là log append-only nên sửa path trong đó là chấp nhận được (nó là *record* của việc đọc file, không phải bản ghi lịch sử file nào tồn tại).

**Reusable in:** Mọi lần di chuyển thư mục trong repo. Quy trình: (1) `git mv` để git ghi nhận rename; (2) `git add -A` tạm rồi `git status --short` để **xem git nhận dạng rename** — `R old -> new` với 0 dòng diff nghĩa là nội dung không đổi; (3) quét path cũ bằng `grep -rn` trên toàn repo, kể cả `.cursor/rules/` và `Diary/`; (4) verify bằng script resolve từng link và từng path.

**Sentiment:** 7 - reviewer sẽ hỏi "sau khi move thì đường dẫn nào còn hỏng?" và câu trả lời cần là một quy trình kiểm tra, không phải một danh sách link đã sửa tay.

**Tags:** docs-structure, path-refactor, reference-folders, git-rename

## 2026-12-06T16:44:59Z | code-technique | score: 7

**Where:** `tests/conftest.py` (3 fake dùng chung), `tests/test_knob_run_offline.py`, `tests/test_notify_offline.py`

**Pattern:** **Khi gom một fake class ra `conftest.py`, phải chứng minh bằng AST rằng thân các method giống hệt — không được so bằng `diff` text.** Một fake nằm trong một hàm test (thụt 4 space) và bản ở `conftest.py` (thụt 0) luôn khác nhau về text, nên `diff` báo sai khác biệt thật. Cách đúng là parse cả hai bằng `ast` rồi so `ast.dump()` của từng `FunctionDef`:

```python
def norm(cls):
    return [(f.name, ast.dump(ast.parse(ast.unparse(f))))
            for f in cls.body if isinstance(f, ast.FunctionDef)]
```

Kết quả: `FakeBuilder` 3 method, `FakeExpressions` 4 method, `FakeWorker` 2 method — **identical = True** cả với bản trong `test_notify_offline.py`. Khác biệt duy nhất là docstring thêm vào.

**Why:** Một `diff` text trên code thụt lồi nhau báo "khác" cho mọi lần di chuyển, và người đọc dừng lại để hỏi "thay đổi này có làm hỏng gì không?". AST so **ý nghĩa**: cùng tên hàm + cùng bytecode ⇒ cùng hành vi, bất kể vị trí hay docstring. Đây cũng là cách kiểm tra an toàn cho mọi lần rút gọn: *tương đương hành vi* chứ không phải *tương đương văn bản*.

**Reusable in:** mọi lần dời helper/fake/stub giữa các file test. Đặc biệt đáng dùng khi có hai bản "trông giống nhau" nhưng một bản là con lồng trong hàm — lúc đó `diff` sẽ báo khác ở mọi dòng.

**Reusable in (2):** **Một import trong `main.py` trông thừa có thể là seam mà test patch vào — và cách grep sai sẽ xoá nhầm.** Grep `main, "os"` không bắt dạng `main.subprocess`; phải grep cả dạng **dấu chấm**: `grep -rn "main\.subprocess\|main\.os\b" tests/`. Ở đây 18 chỗ dùng trong 4 file test đã bị bỏ sót, xoá đi làm **10 test fail**. Quy tắc: một import được comment giải thích là "seam cho test" thì **không bao giờ xoá khi chưa grep cả hai dạng**; nếu xoá rồi phát hiện hỏng thì khôi phục nguyên vẹn, không sửa test để làm pass.

**Sentiment:** 7 - reviewer sẽ hỏi "làm sao biết fake gộp lại không đổi hành vi?" và câu trả lời là bằng chứng AST, không phải mắt thường.

**Tags:** dedup-tests, ast-verify, conftest-fixtures, test-seam, false-positive


## 2026-12-06T18:02:19Z | code-technique | score: 8

**Where:** `.cursor/hooks/guard_commit.py`, `.cursor/hooks/check_commits.py`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`

**Pattern:** Enforce a behavioural rule with a machine, not with prose. A rule says "never commit without being told"; the hook checks the staged file list against a protected-path prefix and refuses the commit unless the message carries an approval marker.

**Why:** A rule the agent can forget is not a control. Two details make the difference between a working guard and a decorative one:
1. **The approval marker is checked against the commit message**, not against the agent's intent — the operator's words are the input, so the marker is a record of a real instruction.
2. **The CI layer checks history, not the working tree.** `git commit --no-verify` skips the local hook, but it cannot rewrite a commit that is already pushed. The CI job walks `rev-list base..HEAD` and rejects a protected-path commit without the marker.

A third detail that cost a debugging round: the CI check must **skip the commits that predate the guard**. Scanning the whole history on a repository with 46 older commits made CI permanently unsatisfiable. The fix is to find the commit that added `guard_commit.py` and treat it as the boundary — only what came after it can be a violation.

**Reusable in:** any rule that forbids an agent action the agent controls — pushing, deleting, publishing. The shape is the same: a protected-path list, an approval marker, a local fast check, and a CI check over pushed history.

**Sentiment:** 8 - reviewer sẽ hỏi "agent có tự lách được không?" và câu trả lời là có, nhưng việc lách phải để lại dấu vết trong lịch sử.

**Tags:** commit-guard, rules, auto-commit

## 2026-12-07T16:31:30Z | code-technique | score: 7

**Where:** `Functions/notify/login.py::LoginTracker._tracked_start_session`, `Functions/notify/watchers.py::SessionWatchdog`

**Pattern:** Waiter của một login dùng **session của login đang chạy**, không phải session của chính nó.

**Why:** Trước đây waiter đọc `self.session` — mà `self.session` là session của **run**, nên nó có thể là token đã chết; và khi login đang chạy thất bại, waiter đi tiếp và **tự mở inquiry mới**. Nhiều slot đồng thời ⇒ nhiều inquiry ⇒ nhiều mail và nhiều login của ngày (đo 2026-12-07: 4 login trong 13 phút). Sửa bằng biến riêng `_login_session`, set **chỉ** khi login đó thành công: waiter lấy nó, còn không có thì nhận `None` — thất bại là câu trả lời, và mốc kế tiếp của lịch là cơ hội kế tiếp.

**Reusable in:** mọi nơi có "một thao tác đắt đang chạy, người khác chờ kết quả" — waiter phải lấy **kết quả** của thao tác, không phải trạng thái toàn cục, và không được tự mở thao tác thứ hai khi thao tác thứ nhất thất bại.

**Sentiment:** 7 - sửa được một lớp cascade mà không đổi hợp đồng của guard; reviewer sẽ hỏi "waiter lấy session nào".

**Tags:** session-renewal, persona-link, login-budget, notification, concurrency, session-guard, one-shot-relogin

## 2026-12-07T17:56:00Z | code-technique | score: 7

**Where:** `Functions/generation/expression_builder.py`, `Functions/notify/state.py`, `Functions/constants.py`, `Functions/testing/mock_brain.py`

**Pattern:** Hub thật của một codebase không phải module **được import nhiều nhất trong repo** — mà là module được import nhiều nhất trong **code production**, cộng với module mà *test phải patch*.

**Why:** Trong repo này `expression_builder` trông là hub (79 "importer" theo MCP Architect), nhưng 27 file thật sự import nó thì **24 là `tools/` + `tests/`**; trong production chỉ có 3. Hub thật là `constants` (29 importer production, 85 lần `setattr(const, ...)` trong test) và `notify.state` (8 production / 19 file). Đếm sai hub ⇒ chọn sai mục tiêu refactor. Cách đo đúng: dựng đồ thị import bằng AST (không phải grep), tách riêng edge `production → production` và `test/tool → production`, rồi **kiểm chéo bằng DFS tìm cycle thật** — ở đây `MCP Architect` báo 3 circular dependency trong `generation` nhưng cả 3 module đó chỉ import `constants`; AST DFS cho `0 cycle`, và `uv run python -c "import ..."` xác nhận.

**Reusable in:** mọi lần refactor theo "hub": đo hub trên **production**, đo lại hub trên **test patch surface** (ở đây `main.py` là API của test — 38 `setattr(main, X)`), và **không tin báo cáo cycle của công cụ** nếu chưa tự xác minh bằng import thật. Cùng nguyên tắc cho `docs-drift`: link có số dòng (`file.py:123`) là loại phụ thuộc mà công cụ refactor không sửa được — ở đây 23 link trong `Docs/` có số dòng và 570 ref trong `Diary/` (append-only ⇒ không sửa).

**Sentiment:** 7 - sửa được cách chọn mục tiêu refactor (hub sai ⇒ 2.000+ LOC đổi sai chỗ), và có 2 ví dụ cụ thể về công cụ báo sai để không lặp lại.

**Tags:** architecture-audit, coupling, false-positive, dependency-graph, path-refactor, ast-verify

## 2026-12-07T18:45:00Z | code-technique | score: 7

**Where:** `Functions/notify/run_state.py`, `Functions/notify/mail_thread.py`, `Functions/notify/login_budget.py` (tách từ `Functions/notify/state.py`)

**Pattern:** Tách một module nhiều trách nhiệm bằng **cắt nguyên văn theo ranh giới hàm**, rồi chứng minh bằng AST diff rằng thân hàm không đổi một byte.

**Why:** Đổi tên hàng loạt là loại refactor dễ làm **hỏng âm thầm**: nếu chép lại thân hàm bằng tay thì một dấu phẩy lạc có thể đổi hành vi mà test không bắt được. Ở đây `notify/state.py` mang ba trách nhiệm (`RunState`, thread của hội thoại + list mail đã xử lý, `LoginCounter`), nên tách nó ra ba module là việc hợp lý — nhưng chỉ an toàn khi nội dung **di chuyển**, không được **viết lại**.

Kỹ thuật đã dùng: cắt file bằng marker (`class X:` / `# comment`), ghép lại bằng script, rồi verify bằng `ast.get_source_segment` đối chiếu từng symbol giữa bản cũ (từ `git show HEAD:file`) và bản mới. Kết quả: 14 symbol của `state.py`, 2 class của `login.py` và 7 hằng của `constants.py` **giống hệt** — nên "không đổi behavior" là điều đã kiểm chứng, không phải điều hy vọng.

Bài học phụ: `Functions/notify/mail_thread.py` phải dùng **raw docstring** (`r"""`) — `\Seen` trong docstring thường là `SyntaxWarning` trên Python 3.12+.

**Reusable in:** bất kỳ lần tách module nào trong `Functions/` (đặc biệt `constants.py` còn 1.024 LOC với 24 nhóm hằng).

**Sentiment:** 7 - kỹ thuật tách đã được dùng ở 6 batch và cho phép khẳng định zero-behavior-change bằng bằng chứng, không bằng cảm tính.

## 2026-12-08T02:04:00Z | code-technique | score: 7

**Where:** `Functions/notify/login_budget.py` (`LoginTracker.persona_missed`, `BudgetedSessionGuard.refresh`), `Functions/auth/login.py` (`BrainLogin.persona_asked`)

**Pattern:** Cờ "operator đã được hỏi mà không trả lời" phải nằm ở **lớp tracker**, không ở lớp guard — và nó phải phân biệt "inquiry đã mở" với "platform từ chối".

**Why:** Lớp guard chỉ thấy 401; nó không biết operator đã được hỏi chưa. Lớp tracker là nơi duy nhất biết một login đã mở inquiry và nó đã hết hạn chưa. Thêm cờ ở guard ⇒ phải truyền thêm tham số qua mọi call site. Nhưng "login thất bại" KHÔNG đồng nghĩa "operator không bấm": một lần bị platform từ chối vì sai credential cũng trả `None`, và nó chưa từng hỏi operator gì. Nên cần **hai** cờ: `BrainLogin.persona_asked` (inquiry có mở không — sự thật của platform) và `LoginTracker.persona_missed` (operator đã được hỏi mà không trả lời — sự thật của run).

**Reusable in:** mọi lần một hệ thống hỏi người dùng một câu hỏi cần trả lời và có giới hạn ngân sách lần hỏi: cần một cờ ở lớp **đã hỏi** và một cờ ở lớp **hỏi rồi mà không nhận câu trả lời** — gộp hai thứ lại là mất phân biệt giữa "người dùng phớt lờ" và "hệ thống hỏi hụt".

**Sentiment:** 7 - reviewer sẽ hỏi "sao không dùng chung một cờ?" và câu trả lời nằm ở việc hai sự thật đó thuộc hai lớp khác nhau.

**Tags:** session-renewal, persona-link, session-guard, notification

## 2026-12-08T03:43:00Z | code-technique | score: 7

**Where:** `Functions/catalog/snapshot_cache.py` (`CatalogCache.save`, `ScopeCache._decode_records`, `_write_strings`)

**Pattern:** Định dạng text có **offset index** để lấy dòng theo vị trí: mỗi cột string là một file UTF-8 (một record mỗi dòng) kèm một file `.idx` của `uint64` little-endian chứa byte offset đầu của từng record và offset cuối file; record `i` là byte giữa `offsets[i]` và `offsets[i+1] - 1` (không kể `\n`).

**Why:** Draw chọn field **theo vị trí**, không theo id — nên "record thứ k" phải chỉ cùng một field trong mọi cột, và phải lấy được nó mà không giải nén/giải mã cả cột. Offset index cho phép điều đó bằng một `mmap` read-only: một dòng là một lát byte. Ba thứ phải giữ cùng lúc: (a) thứ tự dòng bất biến giữa các cột; (b) record luôn là **một dòng** — nên `\n`, `\r`, `\\` phải escape, vì 366 mô tả field trên đĩa mang CRLF; (c) publish **atomic**: dữ liệu generation mới rename vào trước, manifest tên generation thay sau, reader thấy snapshot cũ hoặc mới chứ không bao giờ thấy nửa nào.

**Reusable in:** mọi bảng lớn trên đĩa mà truy vấn theo vị trí dòng — đặc biệt khi muốn bỏ phụ thuộc `pyarrow`/parquet mà vẫn giữ được random access O(1).

**Sentiment:** 7 - reviewer sẽ hỏi "vì sao không dùng parquet", và câu trả lời là ràng buộc dependency của dự án.

**Tags:** catalog, txt-mmap, cache-format


## 2026-12-08T07:02:30Z | code-technique | score: 7

**Where:** `Functions/submit/dispatcher.py` (`_bucket_key`, `_seal_full_buckets`, `_seal_one_partial_bucket`, `close_input`, `_take`, `_run_batch`, `_process_batch_children`)

**Pattern:** Gom alpha theo **khoá** `(region, delay)` rồi đóng băng từng nhóm thành một đơn vị gửi đi, và mỗi đơn vị giữ **một** slot của platform cho tới khi nó xong.

**Why:** Platform khoá `region` và `delay` của một batch (sai ⇒ `400 multiple values for region`), nên "gom nhóm" phải là gom theo đúng cặp đó chứ không theo region hay theo delay riêng. Ba hệ quả buộc phải xử lý cùng nhau:
- **Buffer dở phải được seal**: một run có nhiều nhóm nhỏ (nhiều region × nhiều delay) không nhóm nào đủ đầy — không seal thì các alpha đó không bao giờ được gửi, và `drain()` chờ một buffer không ai sẽ điền. Seal ở `close_input()`, mà `drain()` gọi `close_input()` vì **drain chính là khoảnh khắc kết thúc của run**.
- **Trần theo vùng là bộ đếm riêng**: một run trên hai vùng có thể giữ 5 batch mỗi vùng; thứ chặn tổng là trần slot của platform, không phải trần của một vùng. Bộ đếm phải **trả lại** khi batch kết thúc, nếu không vùng đó ngừng gửi batch dù platform còn chỗ.
- **429 quay lại cả batch**: platform từ chối *list*, không phải một alpha của nó — nên cả list quay lại hàng đợi như một đơn vị, tối đa `SUBMIT_THROTTLE_MAX_REQUEUE` lần.

**Reusable in:** mọi hệ thống gửi **một yêu cầu mang nhiều mục** tới API giới hạn đồng thời: cần khoá nhóm theo thuộc tính mà API khoá, cần đường seal cho nhóm dở, và cần một đơn vị quay lại làm tròn hơn là một mục.

**Sentiment:** 7 - ba hệ quả (seal, bộ đếm trần theo vùng, quay lại cả batch) đều là chỗ reviewer sẽ hỏi "vì sao không đơn giản hơn".

**Tags:** multi vs single simulation, submit-dispatcher


## 2026-12-08T07:39:47Z | code-technique | score: 7

**Where:** `Functions/submit/brain_api.py::poll_multi_simulation` / `poll_simulation`, `Functions/submit/dispatcher.py::begin_drain`

**Pattern:** Ngân sách của một vòng poll phải được kiểm ở **mọi** nhánh kết thúc, không chỉ ở nhánh "còn đang chạy".

**Why:** Hai lỗi thật, cùng một hình dạng:
- Vòng poll của một simulation trả `5xx` (platform bị bệnh) rơi vào nhánh `time.sleep(RETRY_WAIT); continue` — **không hề đụng tới deadline**. Một platform trả 5xx mãi mãi ⇒ slot giữ mãi ⇒ run không bao giờ kết thúc, dù `budget` đã cấp. Sửa: nhánh lỗi cũng cắt ngân sách còn lại và trả `poll budget exceeded` khi hết. Đã sửa cho **cả** `poll_simulation` và `poll_multi_simulation` (cùng hình dạng, cùng lỗi).
- `begin_drain()` xóa `queue_normal` và `_buckets` nhưng **không xóa `_ready_batches`**. Batch đã seal mà chưa POST không bao giờ được lấy khi đang draining ⇒ `drain()` không bao giờ thấy idle ⇒ treo tới hết `SUBMIT_DRAIN_TIMEOUT_SECONDS` (3600 s).

**Reusable in:** mọi vòng lặp có ngân sách thời gian: ngân sách phải được kiểm ở mọi đường thoát, kể cả đường "lỗi rồi thử lại"; và mọi hàng đợi "đã đóng gói nhưng chưa gửi" phải được dọn khi run dừng, nếu không drain chờ một việc không bao giờ xảy ra.

**Sentiment:** 7 - reviewer sẽ hỏi "budget có được kiểm ở mọi nhánh không", và đó chính là câu hỏi này đã lộ ra hai lỗi treo run.

**Tags:** multi vs single simulation, submit-dispatcher

## 2026-12-09T08:27:57Z | code-technique | score: 6

**Where:** `Functions/generation/alpha_worker.py` (`AlphaWorker.generate`)

**Pattern:** Retry có giới hạn cho draw vượt ngân sách, phân biệt theo lý do lỗi

**Why:** Join cost là ngẫu nhiên nên cùng một field count có draw vừa budget và draw vượt. Bắt `ValueError` chỉ khi message nói tới `OPERATOR_LIMIT` để retry, còn lỗi cấu hình khác vẫn nổi lên; giới hạn số lần để tổ hợp bất khả thi không treo run.

**Reusable in:** Mọi worker có draw ngẫu nhiên phải thỏa một ràng buộc cứng (scope pool, dataset filter).

**Sentiment:** 6 - phân loại lỗi theo message là mẹo dễ vỡ nếu builder đổi câu chữ; một exception class riêng sẽ bền hơn.

## 2026-12-10T09:21:35Z | code-technique | score: 7

**Where:** `Functions/submit/dispatcher.py` (`pending_limit`, `_seen_pairs`, `_pick_batch`, `_pair_has_room`, `concurrent_batches_cap`), `Functions/constants.py` (`multi_submit_batches`)

**Pattern:** sizing hàng đợi chờ theo **khoá đã gặp** thay vì một hằng số toàn cục: `pending_limit = Σ(batch_size(cặp) − 1) + 1` trên mọi cặp `(region, delay)` từng xuất hiện.

**Why:** giới hạn cũ (`slots + batch_size`) hoặc phải đoán số cặp (quá nhỏ thì generator dừng trước khi buffer đầy — deadlock), hoặc đóng thùng non giữa run để phá deadlock (batch `n=2` lặt vặt). Với công thức theo cặp đã gặp, mọi buffer đều thiếu đúng một alpha mà generator vẫn còn chỗ cho alpha làm đầy buffer đầu tiên; tại trần thì một batch đầy đã chờ sẵn nên run vẫn tiến triển. Hệ quả kèm theo: buffer giữa run **chỉ** seal khi đủ batch chuẩn, phần dư chỉ seal ở `close_input()`; và `_pick_batch` không còn bốc trùng cặp khi mọi cặp bận (trả `None` để chờ) vì bốc trùng phá trần cặp.

**Reusable in:** mọi pipeline gom nhóm theo khoá mà tốc độ sản xuất bị chặn bởi dung lượng hàng đợi — trần phải suy từ số khoá đang mở, không từ một hằng số.

**Sentiment:** 7 - reviewer sẽ hỏi vì sao không dùng một trần cố định lớn hơn; câu trả lời là trần theo cặp đã gặp vừa đủ và không cần seal sớm.

**Tags:** submit-dispatcher, multi vs single simulation

## 2026-12-10T14:56:59Z | code-technique | score: 7

**Where:** `Functions/submit/spa_store.py` (`SpaStore.append`, `_Table._grow`)

**Pattern:** Bảng ba file thẳng hàng theo row index — `sharpe.dat`/`fitness.dat` mmap float64 + `expression.txt` append cùng lock, flush sau mỗi row; mở lại bảng thì count suy từ số dòng txt.

**Why:** Giữ các cột số đọc bằng mmap nhanh mà expression biến thiên vẫn là txt thuần; append đồng bộ dưới một lock ngăn dispatcher song song làm lệch hàng giữa ba file, và suy count từ txt khiến mở lại không cần file metadata riêng.

**Reusable in:** Mọi kho append-only cần cột số mmap đi cùng cột văn bản dài theo cùng thứ tự row.

**Sentiment:** 7 — reviewer sẽ hỏi vì sao không lưu một file nhị phân chung; câu trả lời là txt giữ expression đọc/sửa được và count tự suy.

**Tags:** spa-store, txt-mmap

## 2026-12-11T18:54:18Z | code-technique | score: 7

**Where:** `Functions/generation/secondary.py` — `SecondaryExpressionBuilder._levels`

**Pattern:** Dựng `levels` bằng cách parse chính text sẽ được đo, thay vì bằng cây AST đã sinh ra nó.

**Why:** Mọi profile khác mang `levels` do `ExpressionBuilder._profile` dựng từ cây; alpha thứ cấp không có cây (không rút từ field). Thiếu `levels` thì `operator_facts` rơi vào nhánh mặc định và mô tả deterministic của mọi blend thành "uses no operator the operator table describes" — sai, và sai im lặng vì câu vẫn đọc được. Parse của chính text cũng là thứ đúng hơn: nó mô tả cái sẽ được đo, không phải cái đã được dựng.

**Reusable in:** Bất kỳ builder nào dựng expression từ chuỗi (không qua cây) mà vẫn phải đi qua `operator_facts` / `deterministic description`.

**Sentiment:** 7 — non-obvious, tránh được một lỗi im lặng, và là chỗ reviewer sẽ hỏi "levels lấy từ đâu khi không có tree".

**Tags:** secondary-alpha

## 2026-12-11T18:54:18Z | code-technique | score: 6

**Where:** `Functions/submit/result_store.py` — `save_results(sources=...)`, `_recipe`

**Pattern:** Cột recipe của một alpha thứ cấp là `None`-safe và ghi hai giá trị của một cặp bằng `;`, không bằng `,`.

**Why:** Bốn cột mới nằm cuối `METRICS_CSV_COLUMNS` và phải rỗng với mọi mode khác; ghi `None` xuống `csv.writer` cho chuỗi `"None"` chứ không phải ô trống. Dấu `,` trong một ô sẽ bị reader không quote đọc thành ranh giới cột, nên cặp được nối bằng `;`.

**Reusable in:** Mọi cột CSV ghi một cặp giá trị, và mọi cột thêm sau mà file cũ đã có trên đĩa.

**Sentiment:** 6 — nhỏ nhưng là loại lỗi chỉ lộ ra khi ai đó mở file bằng công cụ khác.

**Tags:** secondary-alpha

## 2026-12-12T18:20:00Z | code-technique | score: 6

**Where:** `Functions/generation/secondary.py` — `TEMPLATES`

**Pattern:** Dict class-level tham chiếu method của chính class được khai báo **sau** class, bằng `getattr(cls, ...)`, thay vì trong thân class.

**Why:** Một comprehension trong thân class không thấy được các method vừa định nghĩa (scope của comprehension là hàm riêng, không phải namespace của class) — `NameError`. Khai báo sau class thì tên method đã có trong namespace của module.

**Reusable in:** Mọi bảng dispatch dựng bằng comprehension từ method của class.

**Sentiment:** 6 — lỗi scope của comprehension là loại lỗi chỉ lộ ra khi chạy, và cách sửa thì không hiển nhiên từ thông báo lỗi.

**Tags:** secondary-alpha

## 2026-12-13T04:15:00Z | code-technique | score: 7

**Where:** `Functions/generation/llm/models.py` (mới) — `MODEL`, `worker_llm()`, `mail_llm()`, `trial_llm()`

**Pattern:** Một module duy nhất sở hữu mọi `ChatOllama` của dự án; call site chỉ import factory.

**Why:** Model từng được khai báo rải rác (worker, mailer, script), nên đổi model phải sửa nhiều nơi và không nơi nào là nguồn sự thật. Gom về một hằng `MODEL` làm thay đổi model thành một dòng, và giữ nguyên lý do của từng tham số (`reasoning=False`, `num_ctx`, `keep_alive`) ngay cạnh nơi dựng object.

**Reusable in:** Mọi client có tham số cấu hình (Ollama, SMTP, HTTP session) nên có một factory như vậy thay vì constructor rải rác.

**Sentiment:** 7 — đổi model là thay đổi ảnh hưởng mọi mode; một điểm khai báo là điều reviewer sẽ hỏi ngay.

**Tags:** model-selection

## 2026-12-13T04:15:00Z.1 | code-technique | score: 6

**Where:** `tests/test_alpha_worker_model.py` — `test_the_description_model_is_the_readable_model`

**Pattern:** Test pin "một model cho hai call" bằng `inspect.getsource(...).count("worker_llm()") == 1` thay vì đếm `ChatOllama(`.

**Why:** Test cũ đếm constructor trong `AlphaWorker`; khi model được dựng qua factory, constructor không còn trong class và test fail dù quyết định vẫn đúng. Đếm lời gọi factory pin đúng điều cần pin: worker dựng model một lần, dùng cho cả hai call.

**Reusable in:** Mọi test pin "chỉ một instance" trên source của class sử dụng factory.

**Sentiment:** 6 — sửa test theo đúng chủ ý của nó, không nới lỏng assertion.

**Tags:** model-selection, ast-verify

## 2026-12-13T08:12:04Z | code-technique | score: 8

**Where:** `Functions/generation/llm/readable.py` — `ast_facts`, `render_facts`, `hypothesis_candidates`; `Functions/generation/llm/builder.py` — `explain`, `_facts_agree`, `_select_hypothesis`, `_select_hint`

**Pattern:** Thay sinh văn tự do bằng "tất định + chọn có ràng buộc": Python dựng mọi câu từ AST và metadata; model chỉ trả một id trong enum do schema pydantic (`create_model` với `Literal[ids]`) giới hạn, `num_predict=32`. Không parse được thì dùng default ngay, không retry.

**Why:** Model 230M viết tự do luôn hỏng theo ba kiểu (chép chỉ dẫn, chép ví dụ, bịa field). Đưa không gian trả lời về một tập id hữu hạn loại bỏ cả ba kiểu cùng lúc: không thể chép prompt nếu chỉ được trả một id, không thể bịa field nếu mọi candidate đều neo vào field thật. Đo trên 6 template: grounded hypothesis 0/6 → 6/6.

**Reusable in:** Mọi chỗ dùng model nhỏ để "viết" một phần của output mà Python có thể dựng được: cho model chọn trong danh sách thay vì sinh chuỗi.

**Sentiment:** 8 — loại bỏ hẳn một nhóm lỗi thay vì giảm tần suất của nó, và giữ được fallback tất định.

**Tags:** model-selection, ast-verify

## 2026-12-27T07:37:35Z | code-technique | score: 8

**Where:** `scripts/brain_server.sh` — `unit_watches_mail_loaded`, `owner_watches_mail`, `ensure_mail_unit`, `remove_autostart`

**Pattern:** Readiness that verifies the process's own argv, plus a single reversible teardown of every autostart channel

**Why:** `/health` and `systemctl is-active` say nothing about the mail watcher: a unit launched with `main.py --serve` (without `--mail`) serves HTTP while INBOX is never polled — the exact "restart succeeded but webmail ignored" failure on 2026-12-27. Every live command now passes READY only when the loaded unit AND the process listening on the port both carry `--mail`, and repairs the unit from `--install-service --mail` if not. Conversely, a boot guard timer with `OnUnitActiveSec=5min` resurrects a server after an operator's `stop`; using `OnBootSec=60s` once (no repeat) and having `stop` disable unit + guard timer + linger + desktop entry makes the stopped state durable.

**Reusable in:** Any systemd-managed service whose functional contract is a flag in `ExecStart` rather than an HTTP endpoint, and any operator-facing stop that must not be undone by a supervisor loop.

**Sentiment:** 8 — fixes a silent operational bug (mail watcher absent while health is green) and a supervisor-vs-operator conflict, both verified live on the project's own systemd unit.

**Tags:** systemd, mail-watcher, readiness, boot-guard

## 2026-12-27T09:00:40Z | code-technique | score: 8

**Where:** `Functions/trigger/knobs.py` (`_drawable_pool_error`), `Functions/catalog/data.py` (`stale_scopes`, `run`), `Functions/catalog/snapshot_cache.py` (`scope_ttl_seconds`, `expires_in_seconds`), `Functions/pipeline.py`

**Pattern:** Defer uncached-scope validation to the run, narrow the refresh to the effective scope pool, and stagger per-scope TTL by a stable hash of the scope key

**Why:** On a cold machine `_drawable_pool_error()` used `has_drawable()` on every scope before the run spawned, so a missing `cache/` raised `FileNotFoundError` and the webmail was consumed without launching the run — persona verification could never happen. A scope whose snapshot is missing or of an older schema is now marked `unknown` (never refuses the mail); only a pool whose EVERY cached scope is empty is rejected, while `RunLogic.scope_pool` still prunes empties after `builder.run(data)`. Separately, refreshing all 41 scopes on every webmail and expiring them together after 15 days caused a full-catalog stall; `builder.run(data, scopes=effective_scopes(...))` limits downloads to the run's knobs, and `scope_ttl_seconds` spreads expiry across 11.25..15 days via a SHA-256 hash of the scope key so `expires_in_seconds` and `stale_scopes` agree on one deadline.

**Reusable in:** Any watcher that pre-validates data produced by a later authenticated stage, and any batch-fetched cache with a hard TTL that would otherwise expire in a thundering herd.

**Sentiment:** 8 — fixes a cold-start webmail failure and a synchronized 41-scope expiry cliff, both verifiable from the code path and covered by regression tests.

**Tags:** cold-start, catalog-cache, ttl-stagger, mail-trigger

## 2026-12-30T06:20:58Z | code-technique | score: 7

**Where:** `Functions/generation/expression_builder.py` (`_leaf`, `_join_round`, `build`, `_post_wrap`), file mới dự kiến `Functions/generation/recipes.py`

**Pattern:** Recipe trả node cây cùng hình dạng primitive, cắm bằng coin thay chỗ rút operator

**Why:** Giữ nguyên `_walk`, `_tree_profile`, `_replay`, `replicate` và schema profile; coin 50/50 tại `_leaf`/`_join_round` thay trực tiếp vòng wrap và `MatrixBinary.get`, còn `_post_wrap` đứng riêng trên root. Tránh được nhánh cấp alpha lệch phân phối theo độ dài recipe.

**Reusable in:** Mọi lớp sinh expression có lớp pattern nằm trên primitive operator và cần `replicate` tái hiện từ profile.

**Sentiment:** 7 — non-obvious điểm: không tạo wrapper bổ sung, không đổi profile, chỉ thay nơi rút ngẫu nhiên; dễ audit bằng diff 2 điểm cắm.

**Tags:** recipe-generation, expression-profile, composition-layer

## 2026-12-30T07:43:58Z | code-technique | score: 7

**Where:** `Functions/generation/recipes.py` — `Recipe.__init_subclass__`, `_skeleton`, `pick`

**Pattern:** Tự đăng ký `@staticmethod` theo class + skeleton nhận diện `EXPR` leaf

**Why:** Ba tuple `ALL` viết tay (107 dòng) khiến thêm recipe dễ quên đăng ký; `_skeleton` cũ gom 26/107 recipe vào 3 nhóm trùng vì `_rank_wrap`/`_b` giấu cây con sau `field["fieldid"]` type `EXPR`. Đưa `re.findall` tên operator của `EXPR` vào khóa skeleton tách được 107/107 skeleton mà không đổi stream hay thứ tự `_pick`.

**Reusable in:** Mọi registry pattern-based khác trong `Functions/generation/` có node `EXPR`leaf.

**Sentiment:** 7 — chặn lỗi im lặng (recipe tồn tại nhưng không bao giờ được chọn) và tăng diversity mà không đụng generator.

**Tags:** recipe-generation, anti-repeat, auto-registration
