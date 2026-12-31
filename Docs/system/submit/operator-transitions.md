# Operators ledger và operator transition cache

Tài liệu mô tả **cơ chế đang chạy** của hai thành phần mới nhất: một ledger riêng cho chuỗi operator, và một derived cache học thứ tự operator. Cả hai nằm cùng hệ thống với `weights.csv` (field attribution), nhưng tách biệt nguồn dữ liệu và mục tiêu học.

Đối chiếu: [evolve-field-attribution.md](../../research/concept/generation/evolve-field-attribution.md) (học **field nào** đáng rút), [expression-builder.md](../../research/methodology/expression-builder.md) (cách sinh FASTEXPR), [submit-pipeline.md](submit-pipeline.md) (đường đi của một alpha tới ledger).

## 1. Vì sao tách ledger

`weights.csv` học từ `Evolve/field_ledger_YYYY-MM.jsonl` — mỗi dòng là một alpha đã đo kèm field, dataset, metric. Khi thêm `operator_chain` vào cùng file đó, các dòng cũ (trước khi có tính năng) không có trường này; cache mới đọc được là nhờ `row.get("operator_chain")` trả `None`, nhưng nguồn dữ liệu của hai cache bị trộn trong một file.

Giải pháp đã hiện thực: tách sang `Evolve/operators_ledger_YYYY-MM.jsonl` (`const.OPERATORS_LEDGER_PREFIX = "operators_ledger"`).

| File | Nội dung | Người đọc |
|---|---|---|
| `Evolve/field_ledger_YYYY-MM.jsonl` | field, dataset, scope, metric — **không** có `operator_chain` | `WeightCache` → `weights.csv` |
| `Evolve/operators_ledger_YYYY-MM.jsonl` | `operator_chain` + metric cần tính reward | `OperatorTransitionCache` → `operator_transitions.csv` |

`SubmitDispatcher._write_ledger` ghi hai dòng riêng trong cùng một `self._lock`: `append_ledger_row(row)` và `append_operators_ledger_row(operator_row)`. Cả hai dùng `fsync`.

**Cold start:** `ensure_operators_ledger()` kiểm tra bằng `os.path.exists(operators_ledger_path())` và `touch()` nếu file tháng hiện tại chưa có, trước khi append dòng đầu tiên. `BRAIN_EVOLVE_DIR` (hoặc `BRAIN_TRANSITIONS_PATH` cho riêng cache) chuyển được cả ledger lẫn cache sang thư mục khác.

## 2. State của một operator

Mỗi operator trong chuỗi được mã hoá thành bộ ba `(role, semantics, horizon_bucket)` rồi nối bằng `|` (`encode_state` trong `Functions/evolve/operator_transition.py`):

- `role`: vị trí cấu trúc — `VEC_REDUCE`, `LEAF_WRAP`, `JOIN`, `POST_WRAP` (do `_state_of` suy từ category khi không truyền role).
- `semantics`: nhóm ý nghĩa — unary subfamily của `expression_builder.py`, hoặc semantic family của BINARY/GROUP/VECTOR/VARIADIC.
- `horizon_bucket`: chỉ số `0..4` của cửa sổ trong `HORIZON_BUCKETS`, hoặc `""` nếu operator không mang `d` / `window` / `lookback`.

`ExpressionBuilder._chain_of_tree(tree)` duyệt cây **post-order**, bỏ scaffolding `rank(x)` và các call `implicit` đi kèm group operator, rồi trả danh sách state đã mã hoá. `regular` thêm `START_STATE` ở đầu chuỗi cho mỗi alpha thuần `uniform` để có đủ ngữ cảnh bậc hai ở phần tử đầu tiên.

## 3. Cache bậc hai: nội dung và cách học

`Evolve/operator_transitions.csv` lưu **moment thô** `(n, mean_reward, mean_reward2)` của reward sau mỗi triple `(prev_state, state, next_state)` trong một cell `(region, delay)`, kèm ngưỡng `r` của thang đo mà reward được tính. Cột: `region, delay, prev_state, state, next_state, n, mean_reward, mean_reward2, updated_at, r`. `r` đi cùng dòng để mỗi dòng tự nói rõ thang của nó, **không** nằm trong khoá và **không** tham gia tính xác suất.

Reward là `scoring.reward_of(row)` — cùng số với `WeightCache`, không baseline, không chuẩn hoá riêng. Một alpha đóng góp **một phiếu cho mỗi triple khác nhau** trong chuỗi của nó (`observe_chain` dùng `set`), trùng với quy tắc một phiếu mỗi level của `WeightCache.observe_alpha`.

Cổng học trong `SubmitDispatcher._update_transition_cache`: chỉ `regular` + `arm == "uniform"` + reward tồn tại. `theme`, `theme-regular`, `spa-regular` **không ghi** cache này. Write được debounce theo `SUBMIT_CACHE_WRITE_DEBOUNCE_SECONDS` và flush lúc kết thúc run (`_flush_cache`).

## 4. Cold start và rebuild

`RunPipeline.run` dựng `OperatorTransitionCache` một lần ở tiến trình cha, rồi gán cho `expressions` và truyền vào dispatcher:

- Nếu `operator_transitions.csv` đã có → `load()`.
- Nếu chưa có → `rebuild_from_ledger(read_ledger_rows(prefix=const.OPERATORS_LEDGER_PREFIX))` **trong RAM**. Chế độ thu thập (`regular`) ghi file ngay; chế độ khai thác (`theme`, `theme-regular`) không ghi đĩa.
- `spa-regular` bỏ qua hoàn toàn: không load, không rebuild, không ghi, không đọc.

Hệ quả: xoá `operator_transitions.csv` trên máy đã có `operators_ledger_*` không làm mất quá khứ — run exploit kế tiếp vẫn học lại được trong RAM mà không làm nhiễu file cache.

## 5. Cách đọc khi sinh expression

`ExpressionBuilder._chain_pick(candidates, key_fn)` chỉ hoạt động khi `mode in EXPLOIT_MODES` (`theme`, `theme-regular`), cache có dữ liệu và danh sách ứng viên không rỗng. Ngữ cảnh là `(region, delay, _chain_context[-2], _chain_context[-1])`; `OperatorTransitionCache.pick` chọn theo thứ tự ưu tiên:

1. **Bậc hai** khi *mọi* ứng viên có `n >= MIN_ORDER_SAMPLES` (3) trong cell `(prev, state, next)`; xác suất = Thompson sampling trên moment thô + `DRAW_FLOOR = 0.02`.
2. **Bậc một** khi mọi ứng viên đạt 3 mẫu ở cell `(state, next)`.
3. **Uniform** nếu chưa đủ mẫu — cache rỗng không làm đổi hành vi.

Điểm gọi: `_pick_with_chain` (chọn operator trong pool), `_leaves` (unary/group), `_join_round` (binary/variadic). `_note_chain` cập nhật `_chain_context` sau mỗi lựa chọn. `regular` và `spa-regular` không bao giờ đi vào nhánh này.

## 6. Pattern recipes

`Functions/generation/recipes_builders.py` định nghĩa ba lớp recipe theo số matrix đầu vào: `UnaryRecipe` (1 matrix), `BinaryRecipe` (2 matrix), `GroupRecipe` (1 matrix + GROUP field). Mỗi recipe dựng một node cùng hình dạng với `_leaf` / `_join_round`, nên `_walk`, `_tree_profile`, `_replay` và `ExpressionBuilder.replicate` không cần đổi. `VECTOR` không dùng recipe trực tiếp (phải reduce về matrix trước).

`recipes_builders.pick(builder, recipes, field_ids, d=None, budget=None, *, group_id=None)` thử các ứng viên theo `_pick`, bỏ qua ứng viên lặp `(subfamily, bucket)` unary hoặc trùng skeleton đã dùng trong cùng expression, và chỉ commit chữ ký/skeleton sau khi vượt cả hai ngân sách `PLATFORM_OPERATOR_LIMIT` và `operator_limit`.

Trong `ExpressionBuilder`:

- `_leaf`: tung `RECIPE_BRANCH_COIN_STREAM` (stream 95), **chỉ** rẽ nhánh recipe khi `coin == 1` **và** `mode != "regular"`.
- `_join_round`: tung `RECIPE_BINARY_COIN_STREAM` (stream 96) với điều kiện `mode != "regular"` tương tự.

Vì vậy `regular` tắt hẳn nhánh recipe để học chuỗi operator thuần uniformly; `theme` / `theme-regular` dùng cả recipe lẫn transition cache; `spa-regular` có recipe nhưng không đọc transition cache.

## 7. Kiểm chứng offline

`tests/test_redteam_simulation.py` chạy ba giai đoạn qua `MailTrigger` + `ExpressionBuilder` + `SubmitDispatcher` thật trên `MockBrain`, trong `tmp_path` (không đụng `Evolve/`, `results/`, `.brain/` thật):

1. `MODE=regular`, 50 alpha → `weights.csv` và `operator_transitions.csv` được học; 0 recipe, 0 lần đọc transition cache.
2. `MODE=theme-regular`, 50 alpha → 50/50 recipe dùng được, mọi lần `_chain_pick` đều trả ứng viên từ cache; **byte-for-byte** hai file cache không đổi; ledger có 100 dòng operator.
3. `MODE=spa-regular`, 10 alpha sau khi xoá `operator_transitions.csv` → file không được tạo, không có lần đọc cache.

Cuối test xoá toàn bộ 120 alpha ảo bằng `DELETE /alphas/{id}` trên `MockBrain` và kiểm tra platform rỗng (`_alphas`, `_simulations`, `alive_count` đều 0). Full suite tại commit này: 1366 passed, 0 failed, 1 skipped.
