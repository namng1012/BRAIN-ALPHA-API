# Operator Diversity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tăng diversity về ý tưởng của các unit operator cấu thành expression (subfamily + anti-repeat theo signature + shared horizon theo leaf), rồi thay 50% lượt rút operator ngẫu nhiên bằng 127 recipe mẫu hình có sẵn (46 MATRIX cũ + 81 ứng viên research Kakushadze / *Finding Alphas*) trong `Functions/generation/recipes.py`. Không thêm operator/class/file sản phẩm khác, không đổi schema profile.

**Architecture:** Mọi thay đổi nằm ở `Functions/generation/expression_builder.py` (lớp gọi), file mới `Functions/generation/recipes.py` (bảng recipe + helper dựng node), cộng tiền đề đã code ở `Functions/generation/operator_builders.py` (forward `d/lag/rettype/seed`, builder `ratio`). Các builder từng operator, `UNARY_FAMILIES`, evaluation settings, `POST_WRAPPERS`, và ngân sách operator giữ nguyên.

**Tech Stack:** Python, `Functions/utils/random.py` (`IntegerSampler.buckets/sample`), pytest, ruff/pyright/pyrefly qua `uv run`.

**Spec:** `Docs/superpowers/specs/2026-12-30-operator-diversity-design.md`

## Chốt hành vi lần cuối trước khi code (2026-12-30) — mốc audit

- **Non-recipe** = đường hiện tại nguyên vẹn: `_leaf` rút `0..max_wrappers` unary/group (VECTOR rút `vec_*` trước), `_join_round` rút `MatrixBinary.get` ngẫu nhiên, `_post_wrap` rút `0..POST_WRAPPERS` trên root.
- **Recipe** = mẫu hình có sẵn thay **trực tiếp** chỗ rút ngẫu nhiên tương ứng; không phải wrapper bổ sung, không phải nhánh riêng của cả alpha. Ba nhóm theo số matrix input + GROUP: **U** (1 matrix, thay vòng wrap trong `_leaf`), **G** (1 matrix + `group_id`, cùng chỗ, ép `mode=1`), **B** (2 matrix, thay `MatrixBinary.get` trong `_join_round`). **Không recipe VECTOR** (VECTOR trả scalar, phải rút gọn sang matrix trước).
- **Xác suất**: coin 50/50 tại `_leaf` (`RECIPE_BRANCH_COIN_STREAM = 95`, chỉ `family is None`, field MATRIX) và coin 50/50 tại `_join_round` (`RECIPE_BINARY_COIN_STREAM = 96`, trước khi rút từ bag). Stream `93`/`94` dành cho chọn recipe (`RECIPE_COIN_STREAM`, `RECIPE_PICK_STREAM`). Một expression có thể thuần non-recipe, thuần recipe, hoặc trộn.
- **`POST_WRAPPERS` không đổi**: `main.py:663` vẫn truyền vào `ExpressionBuilder.__init__`, `build()` vẫn gọi `_post_wrap(tree, ...)` với `0..POST_WRAPPERS` trên root sau join, dù leaf/join có dùng recipe hay không. Không tách nhánh cấp alpha, không tắt post-wrap.
- **Luồng không đổi**: `alpha_worker.py:177-185` (`draw_arm → draw_fields(n) → build`), vòng `levels`/`allowance`, kiểm tra `effective_operator_count <= operator_limit`, `_draw_neutralization/_draw_decay/_draw_truncation`, `_profile`, `replicate()/_replay`. Recipe trả node cùng hình dạng `expression/level/fields/operators/children`, vượt budget hoặc trùng anti-repeat signature thì rơi về đường cũ.

## Global Constraints

- File sản phẩm mới duy nhất: `Functions/generation/recipes.py`; file test mới duy nhất: `tests/test_operator_diversity.py`. Không thêm class/operator platform mới.
- Không thêm operator platform mới; thay đổi duy nhất trong `operator_builders.py` là tiền đề Phase 2 đã code và test: forward `d/lag/rettype/seed` ở `MatrixBinary.get` và builder `ratio` (chia thật, chỉ dùng trong recipe); mọi builder cũ giữ nguyên semantics và chữ ký.
- Không đổi schema `OperatorProfile` (`category/name/config/implicit`); không ghi signature/subfamily vào profile hay ledger.
- Không đụng evaluation protocol: decay/truncation/neutralization, `operator_limit`, `BACKFILL_OPERATORS`, `REPEATING`, các hằng số stream hiện có (chỉ thêm hằng số stream mới, số tiếp theo sau 91).
- Không đọc `cache/`, `results/`, `Evolve/`, `.brain/`, `Diary/` để đo diversity; số đo offline chỉ trên expression sinh trong test/script tạm.
- Mọi lệnh Python qua `uv run`; commit chỉ khi operator yêu cầu riêng (Rule 15) — các bước "Commit" dưới đây thực hiện bằng đúng lệnh git add/commit của file trong task đó khi operator đã bật nhịp commit, nếu không thì bỏ qua và để cây làm việc dirty kèm báo cáo.

## Review Focus

- Pool hẹp theo level (`levels` nghèo nhất không còn unary nào): anti-repeat và recipe phải fallback về đường cũ, không được làm `build` chết hoặc rỗng pool.
- Expression chạm đúng trần `operator_limit`/`allowance`: recipe dùng `divide` (render lặp operand) phải bị chặn bởi ngân sách trước khi áp, không sinh expression vượt limit.
- Leaf VECTOR và GROUP không có `group_id` (scope không có GROUP field): recipe `group_relative` và shared horizon phải bỏ qua an toàn, giữ hành vi cũ cho VECTOR.
- `replicate(profile)` sau mọi thay đổi: expression tái hiện phải khớp từng ký tự, kể cả recipe dùng `divide` và group operator.
- Entropy stream: hằng số stream mới không trùng số với bất kỳ `*_STREAM` nào trong `MatrixBinary/MatrixUnary/Group/ExpressionBuilder` (test `test_entropy_streams.py` đã gác).

---

### Task 1: Subfamily nhãn mịn trong `ExpressionBuilder`

**Files:**
- Modify: `Functions/generation/expression_builder.py` (ngay sau `UNARY_FAMILY_OF`, khoảng dòng 100)
- Test: `tests/test_operator_diversity.py` (tạo mới)

**Interfaces:**
- Consumes: `ExpressionBuilder.UNARY_FAMILIES`, `ExpressionBuilder.UNARY_FAMILY_OF` (không đổi).
- Produces: `ExpressionBuilder.UNARY_SUBFAMILIES: dict[str, tuple[str, ...]]` (subfamily → operator, theo bảng ở spec §1.1) và `ExpressionBuilder.UNARY_SUBFAMILY_OF: dict[str, str]` (operator → subfamily), suy ra bằng dict comprehension kiểu `UNARY_FAMILY_OF`.

- [ ] **Step 1: Write the failing test**

```python
def test_every_unary_operator_has_exactly_one_subfamily_in_its_family():
    seen = {}
    for subfamily, operators in ExpressionBuilder.UNARY_SUBFAMILIES.items():
        for name in operators:
            assert name not in seen
            seen[name] = subfamily
    for family, operators in ExpressionBuilder.UNARY_FAMILIES.items():
        for name in operators:
            assert name in seen, name
            assert ExpressionBuilder.UNARY_SUBFAMILY_OF[name] == seen[name]
```

và assert thêm bảng đóng băng của spec §1.1 (từng subfamily đúng tập operator đó) để đổi nhãn phải sửa test có chủ đích.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_operator_diversity.py -q`
Expected: FAIL với `AttributeError: ... UNARY_SUBFAMILIES`.

- [ ] **Step 3: Implement the subfamily tables**

Thêm `UNARY_SUBFAMILIES` bằng đúng bảng spec §1.1 và `UNARY_SUBFAMILY_OF` suy ra từ nó, đặt ngay sau `UNARY_FAMILY_OF`. Không sửa `UNARY_FAMILIES`/`UNARY_FAMILY_OF`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_operator_diversity.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Functions/generation/expression_builder.py tests/test_operator_diversity.py
git commit -m "add unary subfamily labels for operator diversity"
```

### Task 2: Signature + anti-repeat theo `(subfamily, horizon-bucket)` ở cấp expression

**Files:**
- Modify: `Functions/generation/expression_builder.py` (`__init__` thêm `self._used_signatures`; `build` reset trước vòng `for pools in self.levels`; `_family_wrap` và nhánh unary của `_wrap` lọc pool trước khi `_pick`)
- Test: `tests/test_operator_diversity.py`

**Interfaces:**
- Consumes: `UNARY_SUBFAMILY_OF` (Task 1); `IntegerSampler.buckets(3, 252)` từ `Functions/utils/random.py` (đã có hàm `buckets` tĩnh); `MatrixUnary.WINDOW_DAYS` làm nguồn khoảng window cho bucket.
- Produces: `ExpressionBuilder._signature_of(profile) -> tuple[str, int | None] | None` và hằng số `HORIZON_BUCKETS` (kết quả `IntegerSampler.buckets(*MatrixUnary.WINDOW_DAYS)`, tính một lần ở cấp class). `_family_wrap(expression, unary_pool, budget, family)` giữ nguyên chữ ký công khai; `_wrap(..., family=None)` giữ nguyên chữ ký.

Quy tắc signature (đóng băng cho test):
- tên operator có subfamily → phần tử một là subfamily; không có (`trade_when`) → phần tử một là tên operator;
- bucket: chỉ số 0..4 của `profile["config"]["d"]` (hoặc `"window"` khi không có `"d"`) trong `HORIZON_BUCKETS`; không có cả hai khóa → `None`;
- profile không phải MATRIX_UNARY → `_signature_of` trả `None`.

- [ ] **Step 1: Write the failing tests**

```python
def test_signature_uses_subfamily_and_the_shared_bucket():
    _, profile = MatrixUnary.get("ts_mean", "x", d=10)
    subfamily, bucket = ExpressionBuilder._signature_of(profile)
    assert subfamily == "SMOOTH"
    assert bucket == next(i for i, (lo, hi) in enumerate(ExpressionBuilder.HORIZON_BUCKETS) if lo <= 10 <= hi)

def test_signature_falls_back_to_the_name_without_a_subfamily():
    _, profile = MatrixUnary.get("trade_when", "x")
    name, _ = ExpressionBuilder._signature_of(profile)
    assert name == "trade_when"

def test_a_signature_is_not_repeated_until_the_pool_is_exhausted():
    builder = _builder_with_catalog()  # fixture dùng chung kiểu tests/test_pp_operator_budget.py
    builder._used_signatures = set()
    first = builder._wrap("x", ["ts_mean", "ts_sum"], [], 64)
    # ép signature của lần đầu đã dùng; lần wrap thứ hai cùng pool phải đổi operator
    ...
```

Test thứ ba dùng builder thật qua fixture catalog tối thiểu tự tạo trong file test (không đọc cache máy): pre-seed `_used_signatures` với cả 5 signature `(SMOOTH, bucket)` của `ts_mean`; pool `["ts_mean", "ts_rank"]` → `_wrap` chọn `ts_rank`; pool chỉ `["ts_mean"]` → vẫn trả `ts_mean` (fallback khi pool cạn). Seed cover mọi bucket nên không phụ thuộc lần rút ngẫu nhiên.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_operator_diversity.py -q`
Expected: FAIL (`_signature_of`/`HORIZON_BUCKETS` chưa tồn tại; `_wrap` chưa lọc).

- [ ] **Step 3: Implement signature and pool filtering**

- Thêm `HORIZON_BUCKETS` và `_signature_of` theo quy tắc trên.
- `__init__`: `self._used_signatures: set[tuple[str, int | None]] = set()`.
- `build`: ngay trước `for pools in self.levels:` đặt `self._used_signatures = set()` (reset mỗi expression).
- Thêm helper nội bộ `_fresh_candidate(pool, build)`: `build(name)` trả `(expression, profile)`; thử các tên khác nhau trong pool (thứ tự do `_pick` rút, không rút trùng tên trong một lần thử); ứng viên đầu tiên mà `_signature_of(profile)` chưa nằm trong `_used_signatures` thì thắng (hoặc ứng viên đầu tiên khi signature là `None`); nếu mọi ứng viên đều trùng signature thì giữ ứng viên đầu tiên làm fallback. Áp dụng ở `_family_wrap` (pool đã cắt theo family) và nhánh unary của `_wrap` (pool sau `_family_pool`) bằng cách bọc lời gọi `MatrixUnary.get(name, ...)` hiện có. Lọc theo “mọi bucket đã dùng mới loại operator” là sai invariant — không làm; invariant là đúng signature `(subfamily, bucket)`.
- Sau khi `_wrap`/`_family_wrap` tính `wrapped, operator` và kiểm tra `effective_operator_count(wrapped) <= budget` đạt, ghi `_signature_of(operator)` vào `_used_signatures` (bỏ qua khi `None`, bỏ qua GROUP/VECTOR).
- `build`: snapshot `_used_signatures` trước mỗi lần thử `_tree`/`_post_wrap`; lần thử bị loại bởi ngân sách thì khôi phục snapshot, expression được chấp nhận mới giữ lại — signature không tích luỹ qua các lần thử bị loại.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_operator_diversity.py tests/test_pp_operator_budget.py tests/test_entropy_streams.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Functions/generation/expression_builder.py tests/test_operator_diversity.py
git commit -m "avoid repeating an operator subfamily and horizon within one expression"
```

### Task 3: Shared horizon theo leaf qua tham số `d` forward ở `MatrixUnary.get`

**Files:**
- Modify: `Functions/generation/operator_builders.py` (`MatrixUnary.get` thêm `d: int | None = None` và forward; không đụng `MatrixBinary.get`)
- Modify: `Functions/generation/expression_builder.py` (thêm `HORIZON_STREAM`, `HORIZON_DAYS`; `_leaf` và `_post_wrap` rút một `d` cho cả chuỗi wrap; `_wrap`/`_family_wrap` nhận và forward `d`)
- Test: `tests/test_operator_diversity.py`

**Interfaces:**
- Consumes: các builder unary đã nhận `d` tường minh (mọi `ts_*` một-window, `kth_element`, `last_diff_value`, `tail`, `ts_backfill`).
- Produces: `MatrixUnary.get(name, x, *, distribution=..., d=None)`; `ExpressionBuilder.HORIZON_STREAM = 92`; `ExpressionBuilder.HORIZON_DAYS = MatrixUnary.WINDOW_DAYS`.

Forward rule (đóng băng): chỉ thêm `d` vào `MatrixUnary.get` (không đụng `MatrixBinary.get` — không caller nào truyền `d`, YAGNI). Khi `d is not None`, `get` truyền `d=d` xuống builder đích chỉ khi builder đích có tham số `d` tường minh (mọi `ts_*` một-window, `kth_element`, `last_diff_value`, `tail`, `ts_backfill`): bảng tên tường minh trong `get`, không dùng `inspect`. Miễn trừ khỏi shared horizon (giữ hành vi tự rút hiện tại): `winsorize` (`window`), `trade_when` (`d1/d2` độc lập), `ts_target_tvr_*` (không window) — vẫn đóng góp subfamily vào signature với bucket đọc từ khóa config đầu tiên trong (`d`, `window`, `lookback`) hoặc `None`. Khi `d is None` hành vi y hệt hiện tại. `replicate` không đổi.

- [ ] **Step 1: Write the failing tests**

```python
def test_get_forwards_an_explicit_window_instead_of_drawing():
    expression, profile = MatrixUnary.get("ts_mean", "x", d=10)
    assert profile["config"]["d"] == 10
    assert expression == "ts_mean(x, 10)"

def test_every_wrapper_of_one_leaf_shares_one_horizon_bucket():
    builder = _builder_with_catalog()
    leaf = builder._leaf("some_field", "MATRIX", 3, 64, ExpressionBuilder.UNARY_POOL, [])
    # Chỉ wrapper mang config "d" tham gia shared horizon; các operator miễn trừ
    # (winsorize/trade_when/ts_target_tvr_*) tự rút như hiện tại và không tính vào đây.
    buckets = {
        ExpressionBuilder._signature_of(op)[1]
        for op in leaf["operators"]
        if "d" in op["config"] and ExpressionBuilder._signature_of(op)[1] is not None
    }
    assert len(buckets) <= 1
    assert all("config" in op for op in leaf["operators"])
```

(`_leaf` với VECTOR bỏ qua: test trên dùng field MATRIX.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_operator_diversity.py -q`
Expected: FAIL (`d` chưa được chấp nhận ở `get`; các wrapper chưa cùng bucket).

- [ ] **Step 3: Implement `d` forward and per-leaf horizon draw**

- `operator_builders.py`: thêm `d` vào `MatrixUnary.get` theo forward rule trên (bảng tên tường minh trong hàm, không thêm tham số vào từng builder). Không sửa `MatrixBinary.get`.
- `expression_builder.py`: thêm `HORIZON_STREAM = 92`/`HORIZON_DAYS = MatrixUnary.WINDOW_DAYS`; `_wrap` và `_family_wrap` nhận `d: int | None = None` và truyền `d=d` khi gọi `MatrixUnary.get`; `_leaf` rút `d = IntegerSampler.sample(HORIZON_DAYS, None, HORIZON_STREAM, distribution="balanced")` một lần trước vòng wrap và truyền xuống mọi lần gọi trong vòng (kể cả `_family_wrap` lần đầu khi có `family`); `_post_wrap` làm tương tự với một lần rút riêng cho cả chuỗi post-wrap của node đó (cùng stream 92, rút mới mỗi lần nên không tương quan).
- Nhánh GROUP của `_wrap` và nhánh VECTOR của `_leaf` không nhận `d` này (miễn trừ; đường cũ giữ nguyên).

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_operator_diversity.py tests/test_entropy_streams.py tests/test_pp_operator_budget.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Functions/generation/operator_builders.py Functions/generation/expression_builder.py tests/test_operator_diversity.py
git commit -m "share one horizon across the wrappers of a leaf"
```

### Task 4: Tầng L — recipe chuỗi một field ở `_leaf`

**Files:**
- Modify: `Functions/generation/expression_builder.py` (thêm `RECIPES`, `RECIPE_PROBABILITY`, `RECIPE_COIN_STREAM = 93`, `RECIPE_PICK_STREAM = 94`; hàm `_recipe(name, field_id, field_type, budget) -> dict | None` đặt cạnh `_leaf`; `_leaf` thử recipe trước vòng wrap thường)
- Test: `tests/test_operator_diversity.py`

**Interfaces:**
- Consumes: `MatrixUnary.get(..., d=...)` (Task 3); `effective_operator_count` để chặn ngân sách. Tiền đề `MatrixBinary.get` forward tham số và `MatrixBinary.ratio` đã code kèm test ở bước trước Phase 2 — task này chỉ xác nhận chúng còn chạy, không sửa lại.
- Produces: `_recipe` cho tầng L gồm #3 `decay_momentum`, #4 `acceleration`, #5 `momentum_position`, #8 `sign_breadth`, #10 `realised_vol`, #12 `vol_of_vol`, #13 `total_path`, #50 `threshold_gated_momentum` (bảng spec §Phase 2). Chặn ngân sách đóng băng: build xong node rồi so `effective_operator_count(node["expression"]) <= budget`, vượt trả `None`. Tôn trọng signature: trả `None` nếu unary profile nào trong node trùng `_used_signatures` đã có hoặc tự trùng nhau; `_leaf` chỉ ghi signature sau khi recipe được chấp nhận (snapshot/restore của Task 2 bao phủ).

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("recipe,expected_ops", [
    ("decay_momentum", ["ts_delta", "ts_decay_linear"]),
    ("acceleration", ["ts_delta", "ts_delta"]),
    ("momentum_position", ["ts_returns", "ts_rank"]),
    ("sign_breadth", ["ts_delta", "sign", "ts_sum"]),
    ("realised_vol", ["ts_returns", "ts_std_dev"]),
    ("vol_of_vol", ["ts_std_dev", "ts_std_dev"]),
    ("total_path", ["ts_delta", "abs", "ts_sum"]),
    ("threshold_gated_momentum", ["ts_returns", "trade_when"]),
])
def _all_profiles(node):
    profiles = [op for child in node["children"] for op in _all_profiles(child)]
    return profiles + list(node["operators"])

def test_tier_l_recipe_builds_the_declared_chain(recipe, expected_ops):
    builder = _builder_with_catalog()
    node = builder._recipe(recipe, "some_field", "MATRIX", 64)
    assert node is not None
    assert [p["name"] for p in _all_profiles(node)] == expected_ops
    assert ExpressionBuilder.effective_operator_count(node["expression"]) <= 64

def test_a_recipe_over_budget_falls_back_to_none():
    builder = _builder_with_catalog()
    assert builder._recipe("total_path", "some_field", "MATRIX", 1) is None

def test_threshold_gated_momentum_pins_trigger_threshold():
    builder = _builder_with_catalog()
    node = builder._recipe("threshold_gated_momentum", "some_field", "MATRIX", 64)
    assert _all_profiles(node)[-1]["config"]["t1"] == 0.7

def test_tier_l_recipes_replay():
    builder = _builder_with_catalog()
    for recipe in ("decay_momentum", "sign_breadth", "total_path", "threshold_gated_momentum"):
        node = builder._recipe(recipe, "some_field", "MATRIX", 64)
        assert ExpressionBuilder._replay(node, None) == node["expression"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_operator_diversity.py -q`
Expected: FAIL (`_recipe` chưa tồn tại).

- [ ] **Step 3: Implement tier L and the `_leaf` hook**

- Thêm `RECIPE_COIN_STREAM = 93`, `RECIPE_PICK_STREAM = 94`, `RECIPE_PROBABILITY = 0.25`, và `RECIPES` gồm đủ tên của cả năm tầng (spec §Phase 2) để các task sau không phải đổi bảng tên; `_recipe` với tên thuộc tầng chưa cài đặt trả `None`.
- `_recipe` cho tám recipe tầng L đúng bảng spec: node `leaf` mang chuỗi operator nối tiếp, mọi windowed builder dùng cùng một `d` rút từ `HORIZON_STREAM` như Task 3 (cặp fast/slow của #4, #5 rút `d_fast`, `d_slow` riêng theo bảng); #50 gọi `MatrixUnary.trade_when` trực tiếp với `t1=0.7, d1=d_fast, d2=d_slow`.
- `_leaf`: chỉ khi `family is None` và field không phải VECTOR, rút coin recipe; trúng thì thử đúng một recipe tầng L đã rút và trả node recipe thay leaf thường; thất bại rơi về vòng wrap cũ.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_operator_diversity.py tests/test_pp_operator_budget.py tests/test_readable_one_request.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Functions/generation/expression_builder.py tests/test_operator_diversity.py
git commit -m "add chained single-field recipes at the leaf"
```

### Task 5: Tầng S — join nội bộ cùng field, không rank-wrap

**Files:**
- Modify: `Functions/generation/expression_builder.py` (`_recipe` thêm tầng S; `_leaf` cắt danh sách recipe theo tầng đang cài)
- Test: `tests/test_operator_diversity.py`

**Interfaces:**
- Consumes: cơ chế coin/budget/signature của Task 4; `MatrixBinary.get` với tham số tường minh.
- Produces: `_recipe` cho #1 `signed_efficiency`, #2 `fast_slow_level`, #6 `deviation_from_decay_mean`, #7 `point_deviation`, #9 `horizon_spread`, #11 `vol_expansion`, #14 `dispersion_ratio`, #17 `abnormal_magnitude`, #29 `timing_asymmetry`, #30 `jump_since_last_change`, #31 `timing_gated_flip`, #39 `vol_normalised_spread`, #40 `kurtosis_gated_momentum`, #46 `missingness_damped_momentum`, #47 `breakout_staleness`, #48 `peak_age_momentum`. Mỗi recipe là node `join` hai con leaf tự xây cùng đọc một field, đúng một binary profile ở nút, operand **không** qua `_rank_wrap` (quy tắc lai phía spec). `#31` gọi thẳng `MatrixBinary.if_else(..., s1=1.0, s2=1.0, mode=0)`; các recipe cần chia thật dùng `ratio`, không dùng `divide`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("recipe,expected_ops", [
    ("signed_efficiency", ["ts_delta", "ts_delta", "abs", "ts_sum", "ratio"]),
    ("fast_slow_level", ["ts_mean", "ts_mean", "subtract"]),
    ("deviation_from_decay_mean", ["ts_decay_linear", "subtract"]),
    ("point_deviation", ["kth_element", "subtract"]),
    ("vol_expansion", ["ts_std_dev", "ts_std_dev", "ratio"]),
    ("dispersion_ratio", ["ts_std_dev", "abs", "ts_mean", "ratio"]),
    ("timing_asymmetry", ["ts_arg_max", "ts_arg_min", "subtract"]),
    ("jump_since_last_change", ["last_diff_value", "subtract"]),
    ("kurtosis_gated_momentum", ["ts_returns", "ts_kurtosis", "multiply"]),
    ("peak_age_momentum", ["ts_arg_max", "ts_returns", "abs", "multiply"]),
])
def test_tier_s_recipe_builds_the_declared_chain(recipe, expected_ops):
    builder = _builder_with_catalog()
    node = builder._recipe(recipe, "some_field", "MATRIX", 64)
    assert node is not None
    assert node["level"] == "join"
    assert all(child["level"] != "rank" for child in node["children"])
    assert [p["name"] for p in _all_profiles(node)] == expected_ops

def test_fast_slow_windows_are_ordered():
    builder = _builder_with_catalog()
    node = builder._recipe("fast_slow_level", "some_field", "MATRIX", 64)
    windows = [c["operators"][0]["config"]["d"] for c in node["children"]]
    assert windows[0] < windows[1] <= 252

def test_tier_s_recipes_replay():
    builder = _builder_with_catalog()
    for recipe in ("signed_efficiency", "fast_slow_level", "timing_gated_flip", "missingness_damped_momentum"):
        node = builder._recipe(recipe, "some_field", "MATRIX", 64)
        assert ExpressionBuilder._replay(node, None) == node["expression"]
```

Walk của `_all_profiles` (con trước, nút sau): giữ đúng thứ tự các bảng trên khi cài đặt; với #1 con phải là chuỗi `[ts_delta(d=1), abs, ts_sum]` và nút `ratio`. Nếu thứ tự walk thực tế khác, sửa kỳ vọng trong test cho khớp walk rồi giữ nguyên công thức — không đổi thứ tự operator cho khớp test cũ.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_operator_diversity.py -q`
Expected: FAIL (các nhánh tầng S chưa cài đặt, `_recipe` trả `None`).

- [ ] **Step 3: Implement tier S**

Thêm mười sáu nhánh vào `_recipe` đúng bảng spec §Phase 2: dựng hai leaf con bằng `MatrixUnary.get` với `d` tường minh (cặp fast/slow rút `d_fast` thuộc bucket 0..1, `d_long = d_fast + delta`, `delta` từ `(10, 126)`, không hợp lệ trả `None`), lắp node `join` bằng `MatrixBinary.get` không qua `_rank_wrap`. Ngân sách và signature theo đúng quy tắc Task 4.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_operator_diversity.py tests/test_pp_operator_budget.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Functions/generation/expression_builder.py tests/test_operator_diversity.py
git commit -m "add same-field join recipes without rank wrap"
```

### Task 6: Tầng C — recipe coupling hai field ở `_tree`

**Files:**
- Modify: `Functions/generation/expression_builder.py` (thêm `_recipe_pair(left, right, budget)`; `_tree` thử coupling trước vòng `_join_round`; `_recipe` của tầng L/S giữ nguyên)
- Test: `tests/test_operator_diversity.py`

**Interfaces:**
- Consumes: hai leaf node do `_leaves` đã dựng; `MatrixBinary.get` forward tham số; `_rank_wrap`/`SCALE_SENSITIVE` sẵn có.
- Produces: `_recipe_pair(name, left, right, budget)` cho #15 `move_per_volume`, #16 `coupling_change`, #18 `weighted_momentum`, #23 `lagged_coupling`, #24 `smoothed_coupling`, #25 `coupling_slope_change`, #32 `orthogonal_coupling`, #33 `hedged_coupling`, #34 `spread_zscore`, #35 `corr_gated_momentum`, #36 `rank_divergence`, #37 `directional_pressure`, #38 `momentum_x_coupling`, #41 `signed_coupling_vol`, #42 `coupling_corr_change` — đúng bảng spec, gồm cả operand rank-wrap ở các join `SCALE_SENSITIVE` theo quy tắc lai. Node coupling mang `fields` là hợp của hai leaf; expression của hai leaf là operand nguyên văn, không dựng lại field.

- [ ] **Step 1: Write the failing tests**

```python
def _leaf_node(builder, field, ops=()):
    node = {"expression": field, "level": "leaf",
            "field": {"fieldid": field, "type": "MATRIX"},
            "fields": {field}, "operators": [], "children": []}
    for op in ops:
        expr, profile = MatrixUnary.get(op, node["expression"])
        node["expression"] = expr
        node["operators"].append(profile)
    return node

def test_coupling_recipe_needs_two_distinct_matrix_leaves():
    builder = _builder_with_catalog()
    left = _leaf_node(builder, "a")
    assert builder._recipe_pair("lagged_coupling", left, left, 64) is None
    right = _leaf_node(builder, "b")
    node = builder._recipe_pair("lagged_coupling", left, right, 64)
    assert node is not None
    assert node["fields"] == {"a", "b"}

def test_scale_sensitive_coupling_rank_wraps_operands():
    builder = _builder_with_catalog()
    left = _leaf_node(builder, "a", ["ts_returns"])
    right = _leaf_node(builder, "b", ["ts_returns"])
    node = builder._recipe_pair("hedged_coupling", left, right, 64)
    assert node is not None
    names = [p["name"] for p in _all_profiles(node)]
    assert "subtract" in names and "multiply" in names

def test_beta_coupling_pins_regression_output():
    builder = _builder_with_catalog()
    left, right = _leaf_node(builder, "a"), _leaf_node(builder, "b")
    node = builder._recipe_pair("coupling_slope_change", left, right, 64)
    regression = next(p for p in _all_profiles(node) if p["name"] == "ts_regression")
    assert regression["config"]["rettype"] == 1
    assert regression["config"]["lag"] == 0

def test_coupling_recipes_replay():
    builder = _builder_with_catalog()
    left = _leaf_node(builder, "a", ["ts_returns"])
    right = _leaf_node(builder, "b", ["ts_returns"])
    for recipe in ("move_per_volume", "lagged_coupling", "orthogonal_coupling", "rank_divergence"):
        node = builder._recipe_pair(recipe, left, right, 64)
        assert node is not None
        assert ExpressionBuilder._replay(node, None) == node["expression"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_operator_diversity.py -q`
Expected: FAIL (`_recipe_pair` chưa tồn tại).

- [ ] **Step 3: Implement tier C and the `_tree` hook**

- `_recipe_pair`: dựng node từ expression của hai leaf theo đúng bảng spec; với join thuộc `SCALE_SENSITIVE`, bọc mỗi operand bằng `_rank_wrap` trước khi gọi `MatrixBinary.get` (ghi chú: node rank sinh ra là scaffolding như `_join_round`, không vào profile); `ts_corr`/`ts_regression`/`vector_neut`/`ratio` gọi thẳng với `d` dùng chung, `ts_regression` thêm `lag=0, rettype=1`. Chặn ngân sách và signature như Task 4, áp trên toàn node.
- `_tree`: sau `_leaves`, rút coin trên `RECIPE_COIN_STREAM`; trúng và có ít nhất hai leaf MATRIX phân biệt thì rút một tên tầng C và thử `_recipe_pair` trên cặp đó; thành công thì thay hai leaf bằng node coupling và tiếp tục vòng join như cũ; thất bại giữ nguyên danh sách leaf. Leaf lặp-field (đường `_contrasting_leaf`) tham gia theo expression đã dựng, không đổi hành vi của nó.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_operator_diversity.py tests/test_pp_operator_budget.py tests/test_readable_one_request.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Functions/generation/expression_builder.py tests/test_operator_diversity.py
git commit -m "add two-field coupling recipes at the tree"
```

### Task 7: Tầng G và V — recipe group (ép mode) và vector

**Files:**
- Modify: `Functions/generation/expression_builder.py` (`_recipe` thêm tầng G/V; `_leaf` cắt danh sách theo `group_id` và field type VECTOR)
- Test: `tests/test_operator_diversity.py`

**Interfaces:**
- Consumes: `Group.get(..., mode=1, weight_mode=1, window=d)` và cơ chế coin của Task 4; `self.group_id` (set trong `build`).
- Produces: tầng G gồm #19 `group_momentum_rank`, #20 `peer_deviation`, #21 `group_rank_change`, #22 `peer_magnitude_ratio`, #43 `group_momentum_dispersion`, #44 `group_momentum_mean`, #45 `peer_momentum_deviation` — chỉ khi `group_id is not None`, mọi `Group.get` truyền `mode=1` (kèm `weight_mode=1` cho `group_mean`, `window=d` cho `group_backfill`); tầng V gồm #26 `vector_dispersion_change`, #27 `vector_average_position`, #28 `vector_coverage_change`, #49 `vector_revision_velocity` — chỉ khi field VECTOR, áp trên biểu thức sau đúng một phép `vec_*`, không nối hai `vec_*`.

- [ ] **Step 1: Write the failing tests**

```python
def test_group_recipes_need_a_group_field_and_pin_mode():
    builder = _builder_with_catalog()
    builder.group_id = None
    assert builder._recipe("group_momentum_rank", "some_field", "MATRIX", 64) is None
    builder.group_id = "some_group"
    node = builder._recipe("group_momentum_rank", "some_field", "MATRIX", 64)
    assert node is not None
    group_ops = [p for p in _all_profiles(node) if p["category"] == "GROUP"]
    assert group_ops and all(p["config"]["mode"] == 1 for p in group_ops)

def test_vector_recipes_apply_after_one_reduction():
    builder = _builder_with_catalog()
    node = builder._recipe("vector_revision_velocity", "some_vector", "VECTOR", 64)
    assert node is not None
    vec_ops = [p for p in _all_profiles(node) if p["category"] == "VECTOR"]
    assert len(vec_ops) == 1

def test_group_and_vector_recipes_replay():
    builder = _builder_with_catalog()
    builder.group_id = "some_group"
    for recipe, field, ftype in [
        ("peer_deviation", "some_field", "MATRIX"),
        ("peer_magnitude_ratio", "some_field", "MATRIX"),
        ("vector_coverage_change", "some_vector", "VECTOR"),
    ]:
        node = builder._recipe(recipe, field, ftype, 64)
        assert node is not None
        assert ExpressionBuilder._replay(node, "some_group") == node["expression"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_operator_diversity.py -q`
Expected: FAIL (các nhánh G/V chưa cài đặt, `_recipe` trả `None`).

- [ ] **Step 3: Implement tiers G and V**

Thêm các nhánh G/V vào `_recipe` đúng bảng spec và cắt ứng viên rút trong `_leaf`: tầng G chỉ khi `group_id is not None`, tầng V chỉ trong nhánh VECTOR (trước đây mọi recipe đều bỏ qua VECTOR). Không đổi coin/budget rule của Task 4.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_operator_diversity.py tests/test_pp_operator_budget.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add Functions/generation/expression_builder.py tests/test_operator_diversity.py
git commit -m "add group and vector recipes"
```

### Task 8: Số đo diversity offline + bộ kiểm tra đầy đủ

**Files:**
- Create-then-delete: script tạm ngoài repo (`/tmp/diversity_check.py`, không commit).
- Test: `tests/test_operator_diversity.py` (chỉ thêm nếu số đo phát hiện hồi quy cần gác bằng test cố định; mặc định không thêm)

**Interfaces:**
- Consumes: `ExpressionBuilder.build` qua fixture catalog tối thiểu của `tests/test_operator_diversity.py`, `_signature_of` (Task 2).
- Produces: báo cáo ba số trên 1.000 expression (distinct signatures, tỉ lệ expression chứa trùng subfamily, entropy phân phối tên operator) — chỉ để đọc, không ghi vào repo/ledger.

- [ ] **Step 1: Run the measurement script (before/after bằng cùng tập seed của fixture)**

Script dựng builder với fixture catalog của file test, sinh 1.000 expression qua `build`, gom mọi `MATRIX_UNARY` profile, tính ba số. Chạy hai lần: bản hiện tại (đã có Phase 1+2) và bản đối chứng bằng cách tạm đặt `RECIPE_PROBABILITY = 0` trong script (không sửa code sản phẩm). Ghi ba số vào báo cáo cuối, không ghi file.

- [ ] **Step 2: Full verification**

Run: `uv run pytest tests/test_operator_diversity.py tests/test_pp_operator_budget.py tests/test_entropy_streams.py tests/test_readable_one_request.py tests/test_main_logic.py -q`
Run: `uv run ruff check . && uv run pyright . && uv run pyrefly check .`
Run: `uv run pytest -q`
Expected: tất cả PASS/0 lỗi.

- [ ] **Step 3: Commit (chỉ khi operator yêu cầu)**

```bash
git add Functions/generation/expression_builder.py Functions/generation/operator_builders.py tests/test_operator_diversity.py Docs/superpowers/specs/2026-12-30-operator-diversity-design.md Docs/superpowers/plans/2026-12-30-operator-diversity.md
git commit -m "increase operator idea diversity without new operators"
```
