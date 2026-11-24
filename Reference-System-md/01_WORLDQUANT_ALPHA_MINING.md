# 01 — `worldquant-alpha-mining`: Kiến trúc & Thuật toán tìm kiếm

> Repo: `Reference-System/worldquant-alpha-mining/` — framework với **9 miner plugin** + shared pipeline.
> Trọng tâm file này: các thuật toán **tiến hóa (evolutionary)** và **học tăng cường (RL)**, cùng toàn bộ hạ tầng (fitness, dedup, audit) mà chúng dựa vào.

---

## Phần 0 — Bản đồ kiến trúc

```
                 ┌───────────────────── 9 MINER PLUGINS (chỉ sinh candidate) ─────────────────────┐
                 │ gp_tree  qd  neuro_gp  mcts  anneal  tpe  rl  template_scan  hypothesis_search │
                 └───────────────────────────────────────┬──────────────────────────────────────────┘
                                                         │  queue row (11 key)
                                                         ▼
   ┌─────────────┐   ┌──────────────┐   ┌───────────┐   ▼   ┌────────────┐   ┌──────────────┐
   │ HistoryRepo │──▶│  Deduper     │──▶│ Simulator │──▶│  Audit     │──▶│ SubmitStream │
   │ (unified)   │   │ 3 lớp        │   │ +retry    │   │ fail-closed│   │ +ACTIVE ver. │
   └─────────────┘   └──────────────┘   └───────────┘   └───────────┘   └──────────────┘
         │                   ▲                                                   │
         │                   │  feedback                                          ▼
         └───────────────────┴──────────── surrogate / field-UCB ───────▶ Ledger (SQLite)
```

Điểm mấu chốt: **vòng lặp tiến hóa chỉ đóng khi fitness = metric thật từ BRAIN** (đó là `gp_tree/closed_loop.py` và `qd`). Các miner còn lại dùng *surrogate* làm energy — tức là họ offline, sinh candidate một lượt rồi đẩy vào pipeline chung.

---

## Phần 1 — Hạ tầng dùng chung (phải hiểu trước khi đọc thuật toán)

### 1.1 Typed grammar — nền tảng để GP sinh FASTEXPR hợp lệ

`miners/gp_tree/grammar.py:27-98` định nghĩa mỗi operator kèm **kind của từng đối số**:

```27:46:Reference-System/worldquant-alpha-mining/miners/gp_tree/grammar.py
@dataclass(frozen=True)
class Op:
    name: str
    args: tuple  # each entry: "signal" | "window" | "group" | "exponent" | "trade_delay" | "condition"
```

Các kind: `signal` (node tín hiệu khác), `window` (int literal), `group`, `exponent`, `trade_delay`, `condition`.

**Tại sao quan trọng**: vì kiểu được khai báo tĩnh, crossover/mutation chỉ chạm vào node **cùng kind** → mọi cây sinh ra đều render thành FASTEXPR hợp lệ, không bao giờ lỗi cú pháp.

Bằng chứng: `miners/gp_tree/operators.py:79-105` — `subtree_crossover` chỉ chọn trong `signal_nodes()` hoặc (với xác suất `cond_prob=0.2`) `cond_nodes()`:

```79:98:Reference-System/worldquant-alpha-mining/miners/gp_tree/operators.py
def subtree_crossover(a: Node, b: Node, rng: random.Random, cond_prob: float = 0.2) -> Tuple[Optional[Node], Optional[Node]]:
    """Swap one same-kind subtree between two cloned parents.

    With probability ``cond_prob`` (when both parents have condition nodes)
    the swap happens at the condition level; otherwise at the signal level.
    Returns (child_a, child_b) or (None, None) when a depth/size cap breaks.
    """
```

### 1.2 Loại trừ operator có bằng chứng thất bại

Đây là chi tiết **rất đáng học** — grammar được tinh chỉnh bằng dữ liệu thật, không phải lý thuyết:

```46:59:Reference-System/worldquant-alpha-mining/miners/gp_tree/grammar.py
    # ts_min/ts_max are NOT here: 143 historical simulations with them all
    # failed on-platform ("inaccessible or unknown operator"), so keeping
    # them only burns simulation quota.
    Op("ts_backfill", ("signal", "window")),
```

Và `log` bị loại khỏi random pool vì **domain error** (log của số âm):

```39:46:Reference-System/worldquant-alpha-mining/miners/gp_tree/grammar.py
    # `log` is intentionally NOT in the random pool: applying log to an
    # arbitrary signed GP subtree is a domain error (log of <= 0). There is no
    # historical evidence GP-random log added value, and mechanically wrapping
    # the argument in abs()+epsilon would silently change economic meaning, so
    # log stays available only in hand-authored template motifs whose positive
    # input the author controls
```

Tương tự, `EXPONENTS = [2, 3]` (chỉ số nguyên, định nghĩa được với base âm), còn `0.5` (sqrt) chỉ dùng trong template có input dương do tác giả kiểm soát (`grammar.py:85-96`).

**Bài học**: một grammar GP production phải được **kiểm chứng bằng log lỗi platform**, không chỉ bằng "operator tồn tại trong docs".

### 1.3 Ramped half-and-half — khởi tạo đa dạng

```192:199:Reference-System/worldquant-alpha-mining/miners/gp_tree/grammar.py
    def ramped_half_and_half(self, rng: random.Random, count: int, min_depth: int = 2, max_depth: int = 5) -> List[Node]:
        trees: List[Node] = []
        depths = list(range(min_depth, max_depth + 1))
        for i in range(count):
            d = depths[i % len(depths)]
            grow = (i // len(depths)) % 2 == 1
            trees.append(self.random_tree(rng, d, grow))
```

Đây là biến thể "ramped half-and-half" của Koza: xen kẽ depth × grow-mode để population phủ đủ cả cây nông lẫn cây sâu, tránh khởi đầu toàn cây nông (dễ bị selection collapse sớm).

### 1.4 Fitness v2 — hằng số hằng dịch biến với constraint

`wq_pipeline/fitness.py:98-132`. Công thức đầy đủ:

\[
R_{v2} = \underbrace{\mathrm{clip}(S,-3,3) + 0.75\,\mathrm{clip}(F,-3,3)}_{\text{quality}}
+ \underbrace{0.3\,[\text{TO}\in[0.01,0.70]] + 0.1\,[\text{TO}\le 0.20] + 0.2\,[\text{margin}>0] - 0.2\,[\text{DD}>0.15]}_{\text{bonuses}}
- \underbrace{0.5\,g_S + 0.5\,g_F + 2.0\,g_{\text{TO}^+} + 20.0\,g_{\text{TO}^-}}_{\text{continuous penalties}}
\]

với \(g_S = \max(0, 1.25 - S)\), \(g_F = \max(0, 1.0 - F)\), \(g_{\text{TO}^+} = \max(0, \text{TO} - 0.70)\), \(g_{\text{TO}^-} = \max(0, 0.01 - \text{TO})\).

```127:132:Reference-System/worldquant-alpha-mining/wq_pipeline/fitness.py
    gaps = constraint_gaps(metrics)
    reward -= GAP_SHARPE_PENALTY * gaps["sharpe_gap"]
    reward -= GAP_FITNESS_PENALTY * gaps["fitness_gap"]
    reward -= TURNOVER_OVER_SLOPE * gaps["turnover_over"]
    reward -= TURNOVER_UNDER_SLOPE * gaps["turnover_under"]
```

**Fail-closed** (`fitness.py:52-61`): metric thiếu / NaN / Inf → `FAILED_REWARD = -2.0`, không bao giờ cho partial reward.

**Bằng chứng về lý do vì sao cần v2** — `docs/METHOD.md:16`:
> 2026-09-04 QD 最高奖励候选（Sharpe=1.2、Fitness=.29、TO=1.5004）v1=**+1.617**（支配精英），v2=**−0.363**

v1 (`fitness.py:78-95`) chỉ *không* cộng bonus khi turnover ngoài band → ứng viên turnover = 1.5 (150%) vẫn có reward dương và **chiếm slot elite**. v2 phạt tuyến tính nên loại nó.

**Thiết kế quan trọng**: hằng số slope được chọn để **giải thích được**, không phải "huge constant". Comment `fitness.py:32-38` nói rõ: turnover = 1.5 mất ~1.6 reward — đủ để loại khỏi elite nhưng vẫn diễn giải được.

### 1.5 Ba lớp dedup + core-skeleton peeling

`wq_pipeline/fingerprints.py:164-227`. Ba tầng độc lập:

| Tầng | Key | Chặn gì | Cho phép gì |
|---|---|---|---|
| `seen_expressions` | `(norm_expr, "")` | expr dưới **bất kỳ** settings | — |
| `seen_pairs` | `(norm_expr, settings_key)` | đúng cặp expr+settings | settings variant của expr đã biết |
| `seen_skeletons` | core skeleton hash | mọi candidate có cùng **core** | — |

Ý tưởng cốt lõi: **bọc thêm `rank`/`zscore`/`group_rank` không tạo ra tín hiệu độc lập** — thực nghiệm cho thấy các biến thể đó correlate > 0.8 với alpha đã chiếm.

```125:146:Reference-System/worldquant-alpha-mining/wq_pipeline/fingerprints.py
def core_expression(expression: str) -> str:
    """Peel wrapper layers and render the structural core of an expression.

    Falls back to the original expression when parsing fails (e.g. legacy
    multi-statement FASTEXPR), which keeps the hash conservative.
    """
    from .parser import parse_expression

    try:
        tree = parse_expression(expression)
    except Exception:  # noqa: BLE001 - unparseable history stays unpeeled
        return expression
    changed = True
    while changed:
        changed = False
        if tree.kind == "op" and tree.value in WRAPPER_OPS:
            signal_children = [c for c in tree.children if c.kind in ("op", "field")]
            if len(signal_children) == 1:
                tree = signal_children[0]
                changed = True
    return tree.render()
```

`WRAPPER_OPS = {rank, zscore, scale, normalize, group_rank, group_neutralize, group_zscore, group_backfill}` (`fingerprints.py:38-45`).

**Runtime blocklisting**: khi một alpha bị chặn vì corr ≥ 0.80, core skeleton của nó được ghi vào `data/blocked_cores.jsonl` và **round sau miner đọc lại để loại trước khi mô phỏng** (`fingerprints.py:238-298`).

### 1.6 Correlation gate — daily return, fail-closed

`wq_pipeline/audit.py:38-67`:

```38:45:Reference-System/worldquant-alpha-mining/wq_pipeline/audit.py
def daily_returns_by_date(dated: List[Tuple[str, float]]) -> Dict[str, float]:
    """[(date, cum_pnl)] sorted by date -> {date: daily_pnl_change}."""
    dated = sorted(dated, key=lambda item: item[0])
    out = {}
    for i in range(1, len(dated)):
        out[dated[i][0]] = dated[i][1] - dated[i - 1][1]
    return out
```

```47:67:Reference-System/worldquant-alpha-mining/wq_pipeline/audit.py
def aligned_corr(ra: Dict[str, float], rb: Dict[str, float], min_common: int = MIN_COMMON_DAYS) -> Optional[float]:
    """Pearson correlation of two {date: ret} dicts over their common dates.

    None means not comparable (too few overlapping dates or zero variance);
    callers fail closed on None.
    """
```

Fail-closed ở `audit.py:146-189`:
- thiếu PnL của **bất kỳ** ACTIVE nào → `corr_ok = False` (dòng 148-152)
- candidate PnL quá ngắn → block (dòng 160-165)
- không phải ACTIVE nào có đủ ngày chồng lấn → block (dòng 179-185)

Ngưỡng: `CORR_THRESHOLD = 0.7`, `MIN_COMMON_DAYS = 60`, `BLOCKLIST_CORR_THRESHOLD = 0.8` (`audit.py:31-35`).

---

## Phần 2 — THUẬT TOÁN TIẾN HÓA

### 2.1 `gp_tree` — Typed GP + MAP-Elites archive + Pareto front

**Đây là miner tiến hóa chủ lực.**

#### Cấu trúc cá thể

`miners/gp_tree/evolution.py:29-61`:

```29:61:Reference-System/worldquant-alpha-mining/miners/gp_tree/evolution.py
@dataclass
class Individual:
    tree: Node
    settings: Dict
    origin: str = "random"
    generation: int = 0
    reward: Optional[float] = None
    metrics: Optional[Dict] = None
    alpha_id: str = ""
    sim_error: str = ""
    candidate_id: str = ""
    _expr: str = ""
```

Identity của cá thể = `expression || settings_key(settings)` (`evolution.py:53-58`) — nhờ đó **settings search** hoạt động: cùng expression với decay khác là cá thể khác.

#### Ba toán tử biến dị

`miners/gp_tree/operators.py`:

| Toán tử | Hàm | Cơ chế |
|---|---|---|
| Crossover | `subtree_crossover` (dòng 79-105) | swap subtree **cùng kind**; 20% ưu tiên mức condition |
| Point mutation | `point_mutation` (dòng 119-143) | thay 1 signal node bằng subtree mới, có **budget theo depth** và shrink loop 4 lần |
| Wrapping mutation | `wrap_mutation` (dòng 160-166) | bọc thêm `rank` hoặc `group_rank` |
| Condition mutation | `cond_mutation` (dòng 146-157) | đảo comparator `<`↔`>` và resample threshold |

Điểm kỹ thuật đáng chú ý ở `point_mutation` — accounting depth có thể overshoot 1 cấp vì condition node lồng sâu hơn terminal, nên code **verify rồi shrink** thay vì tin tính toán:

```126:141:Reference-System/worldquant-alpha-mining/miners/gp_tree/operators.py
    for _ in range(4):
        replacement = grammar.random_signal_subtree(rng, budget)
        fresh = tree.clone()
        node = fresh
        for idx in path:
            node = node.children[idx]
        candidate = _replace(fresh, node, replacement)
        if candidate.depth() <= MAX_DEPTH and candidate.size() <= MAX_SIZE:
            return candidate
        budget = max(1, budget - 1)
```

Giới hạn: `MAX_DEPTH = 8`, `MAX_SIZE = 48` (`operators.py:16-17`).

#### Settings mutation — luôn đổi sang giá trị khác

```185:206:Reference-System/worldquant-alpha-mining/miners/gp_tree/operators.py
def settings_mutation(settings: Dict, rng: random.Random) -> Dict:
    """Change exactly one settings dimension, and always to a DIFFERENT value.

    Guarantees the mutant has a new (expression, settings) identity, so pure
    settings search is not silently killed by dedup.
    """
```

Phân phối: 40% decay, 30% neutralization, 30% truncation; đều chọn từ list giá trị **khác giá trị hiện tại**.

#### Vòng lặp 1 thế hệ

`evolution.py:224-335`. Trình tự:

1. Xếp hạng population theo reward → `ranked`
2. `_refresh_niche_archive(evaluated)` → cập nhật MAP-Elites archive
3. `pareto_front(population)` → lưu vào `self.archive` (non-dominated trên (sharpe, fitness))
4. Sinh thế hệ mới:
   - **Elite**: `_diverse_elites(ranked)` — 1 đại diện mạnh nhất **mỗi niche**, không phải top-k toàn cục
   - **Crossover** (p=0.5): tournament k=3 → `subtree_crossover`
   - **Mutation** (p=0.35): tournament → `mutate`
   - **Copy** (p=0.15)
   - **Immigrant**: cây ngẫu nhiên depth 2-4
5. Fill còn thiếu với `enforce_skeleton=False` sau khi hết attempt bound

**Điểm quan trọng**: mỗi bước sinh đều có attempt bound (pop_size×60, hoặc ×200 khi relax) để tránh **deadlock khi search space cạn** — `evolution.py:306-320`:

```306:320:Reference-System/worldquant-alpha-mining/miners/gp_tree/evolution.py
        # The diversity cap must not shrink the population: if random
        # immigrants can no longer fill the remaining slots, relax it — but
        # always with a hard attempt bound. When even relaxed admission cannot
        # fill the population (search space exhausted / everything deduped),
        # return the short population and record the reason instead of
        # spinning forever.
```

và ghi lại `population_shortfall` + `shortfall_reason: "dedup_space_exhausted"` vào stats (`evolution.py:322-333`).

#### Niche descriptor (MAP-Elites)

`evolution.py:167-192`:

```167:192:Reference-System/worldquant-alpha-mining/miners/gp_tree/evolution.py
    @staticmethod
    def _niche(ind: Individual) -> tuple:
        """Behaviour descriptor used by the MAP-Elites-style elite archive.

        Window bands come from AST argument positions (field-name digits,
        exponents and trade_when delays are not windows). Turnover bands come
        from REAL measured turnover; individuals without metrics go to the
        explicit "unknown" band instead of being silently counted as low
        turnover.
        """
```

Descriptor = `(primary_op, window_band, turnover_band)`:
- `primary_op`: operator gốc
- `window_band`: `short` (≤10) / `medium` (≤63) / `long`
- `turnover_band`: `low` (<0.05) / `mid` (≤0.25) / `high` / **`unknown`**

**Sửa lỗi quan trọng** (ghi trong `docs/DIAGNOSIS.md:38`): bản cũ dùng regex `\b(\d+)\b` để bắt window → field name chứa số, `signed_power` exponent, `trade_when` delay đều lẫn vào. Bản mới lấy window từ **AST argument position** (`fingerprints.expression_windows`, `fingerprints.py:88-116`), chỉ nhận `kind == "window"` với giá trị nguyên ≥ 2.

Và cá thể không có metrics → `unknown`, **không** được coi là turnover thấp (`evolution.py:185-190`).

#### Cap đa dạng: `MAX_PER_SKELETON = 2`

```21:27:Reference-System/worldquant-alpha-mining/miners/gp_tree/evolution.py
# At most this many individuals per field-normalized core skeleton in the
# population (and in the closed-loop shortlist) — the same admission cap the
# RL miner uses. Without it, tournament selection keeps picking the best
# family and crossover/mutation of that family fill the population with
# same-core variants that correlate >= 0.9 with each other.
MAX_PER_SKELETON = 2
```

Đây là bài học thực nghiệm được viết thẳng vào comment. Cùng con số này xuất hiện ở: `gp_tree/evolution.py`, `qd/archive.py`, `rl/engine.py:76-79`, `hypothesis_search/engine.py:58`.

#### Closed-loop: fitness = metric thật

`miners/gp_tree/closed_loop.py:180-255` — `evaluate_population()`:

```220:230:Reference-System/worldquant-alpha-mining/miners/gp_tree/closed_loop.py
        result = evaluate_with_retry(client, ind.expression, ind.settings, stop_on_quota=True)
        used += 1
        ind.alpha_id = result.get("alpha_id", "")
        ind.sim_error = result.get("error", "")
        if result["status"] == "completed":
            ind.metrics = result["metrics"]
            ind.reward = reward_from_metrics_v2(result["metrics"])
        else:
            ind.metrics = None
            ind.reward = FAILED_REWARD
```

Có **history cache** để không mô phỏng lại: `build_history_cache` (`closed_loop.py:57-84`) key = `(normalized expression, settings_key)`, conflict rule = **latest trusted completed**, không bao giờ max-return.

**Streaming submission**: ngay khi cá thể đạt threshold → đẩy sang `SubmitStream`, và **occupy core** để thế hệ sau không sinh biến thể của alpha đang được submit (`closed_loop.py:189-197`):

```189:197:Reference-System/worldquant-alpha-mining/miners/gp_tree/closed_loop.py
    def _handoff(ind, key) -> bool:
        """Stream to the submit worker when ready; occupy the core so later
        generations stop spawning variants of a candidate already being
        submitted."""
        if not enqueue_if_ready(stream, candidate_row(ind), enqueued=enqueued, dedup_key=key):
            return False
        if deduper is not None:
            deduper.occupy_core(ind.expression)
        return True
```

---

### 2.2 `qd` — MAP-Elites Quality-Diversity (chống collapse đa mục tiêu)

Docstring cho biết vấn đề nó giải quyết (`miners/qd/archive.py:1-11`):

> the structural answer to the single-objective collapse that tpe/RL/GP all exhibited

#### Khác biệt so với GP thường

| | GP (`evolution.py`) | QD (`archive.py`) |
|---|---|---|
| Chọn cha | tournament trên population | **lấy mẫu từ grid** có trọng số reward |
| Lưu trữ | elite list + Pareto archive | **grid MAP-Elites** (1 elite mỗi niche) |
| Mục tiêu | một fitness | **coverage** (giữ đại diện mọi hành vi) |

```121:127:Reference-System/worldquant-alpha-mining/miners/qd/archive.py
    def _sample_parent(self) -> Optional[Individual]:
        if not self.grid:
            return None
        cells = list(self.grid.values())
        weights = [max(0.0, e.reward or FAILED_REWARD) + 1.0 for e in cells]
        return self.rng.choices(cells, weights=weights, k=1)[0]
```

Trọng số = `max(0, reward) + 1.0` → **reward âm không bị loại khỏi grid** (vẫn có giá trị coverage), nhưng ưu tiên thấp.

#### Quy tắc "placeable"

```110:114:Reference-System/worldquant-alpha-mining/miners/qd/archive.py
    @staticmethod
    def _placeable(ind: Individual) -> bool:
        """Closed-loop failures (FAILED_REWARD with no metrics) never enter
        the grid; offline surrogate-scored individuals (metrics None) do."""
```

Phân biệt giữa **failure thật** (closed-loop, không có metrics → không vào grid) và **điểm offline** (surrogate score, metrics = None → vẫn vào grid). Rất tinh tế — tránh việc archive offline bị nhiễu bởi candidate chưa từng chạy thật.

#### Nhịp 2 pha

`archive.py:130-145`:
```130:136:Reference-System/worldquant-alpha-mining/miners/qd/archive.py
    def step(self, generation: int) -> List[Individual]:
        """Place the evaluated batch into the grid, then breed the next
        batch from the grid."""
        evaluated = [i for i in self.population if i.evaluated]
        for ind in evaluated:
            if self._placeable(ind):
                self._place(ind)
```

Đây là nhịp chuẩn của MAP-Elites: **đặt vào grid trước, sinh sau** (đảo ngược với GP thường là sinh → đánh giá).

#### Crossover/mutation vẫn dùng chung GP

`archive.py:175-199` — dùng `subtree_crossover` và `mutate` từ `gp_tree.operators`. Riêng "copy" là **luôn kèm settings mutation** vì grid elite đã persist nguyên văn:

```191:198:Reference-System/worldquant-alpha-mining/miners/qd/archive.py
            else:
                # Copy + always-applied settings mutation: a genuinely new
                # (expression, settings) identity — the QD analog of elitism
                # (grid elites already persist verbatim, raw copies would be
                # rejected by the deduper anyway).
```

#### Offline mode

`miners/qd/generate.py:38-120` — chạy `qd_generations` thế hệ với energy = surrogate, seed từ **historical elites** (giữ settings gốc để history cache trả reward thật), rồi emit theo **coverage-first**: grid elites reward-ranked + cap `MAX_PER_SKELETON`.

---

### 2.3 `anneal` — Simulated Annealing đa chuỗi

`miners/anneal/engine.py`.

#### Lịch trình làm mát hình học

```57:63:Reference-System/worldquant-alpha-mining/miners/anneal/engine.py
def temperature(cfg: AnnealConfig, step: int) -> float:
    """Geometric schedule t0 -> t1 across cfg.steps moves."""
    if cfg.steps <= 1:
        return cfg.t1
    frac = step / (cfg.steps - 1)
    return cfg.t0 * (cfg.t1 / cfg.t0) ** frac
```

\(T_k = T_0 \cdot (T_1/T_0)^{k/(N-1)}\) — chuẩn Metropolis.

#### Quy tắc nhận

```74:88:Reference-System/worldquant-alpha-mining/miners/anneal/engine.py
    for step in range(cfg.steps):
        temp = temperature(cfg, step)
        new_tree = mutate(cur_tree, grammar, rng)
        new_settings = (settings_mutation(cur_settings, rng)
                        if rng.random() < cfg.settings_flip_prob else cur_settings)
        new_expr = new_tree.render()
        new_score = score_fn(new_expr)
        delta = new_score - cur_score
        if delta >= 0 or rng.random() < math.exp(delta / temp):
            cur_tree, cur_settings, cur_score = new_tree, new_settings, new_score
```

Điều kiện Metropolis chuẩn: chấp nhận nếu \(\Delta \ge 0\) **hoặc** ngẫu nhiên với xác suất \(e^{\Delta/T}\).

#### Chi tiết thiết kế hay: settings-flip là biến thể "hợp lệ"

Docstring `anneal/engine.py:1-10` giải thích:

> A pure settings flip of an elite is exactly the (expression, settings) variant the shared Deduper deliberately lets through, so annealing refines elites without re-proposing known pairs.

Tức là: vì Deduper cho phép (expr, settings) mới, nên settings-flip là một **đường tăng cường hợp lệ** thay vì bị dedup chặn.

#### Đa chuỗi

`anneal/engine.py:133-139`:
```133:139:Reference-System/worldquant-alpha-mining/miners/anneal/engine.py
    n_chains = max(2, count // 8)
    pool: List[Dict] = []
    for ci in range(n_chains):
        tree, elite_settings = starts[ci % len(starts)]
        chain_rng = random.Random(rng.getrandbits(64))
        start_settings = dict(elite_settings) if elite_settings else make_settings(universe, chain_rng)
        pool.extend(run_chain(grammar, tree, start_settings, cfg, chain_rng, score_fn))
```

Mỗi chain có RNG riêng (`rng.getrandbits(64)`) → **song song hoá được** nếu muốn, và không bị nhiễu cross-chain. Chain bắt đầu từ **historical elite** (parse fail → bỏ qua; không còn elite nào → fallback random root, `engine.py:118-130`).

Pool được sắp xếp **tất định**: score desc, rồi expression lexicographic (`engine.py:89-91`) → tái lập được.

---

### 2.4 `neuro_gp` — GP + Neural surrogate + UCB1 field prior

#### Surrogate: mạng nơ-ron 1 hidden layer, không dependency

`miners/neuro_gp/surrogate.py:65-98`. Kiến trúc:

```
tokens(expression) → hash bucket 256 → L2-normalize ─┐
                                                        ├─→ input 287
settings categorical → hash bucket 32 → L2-normalize ──┤   (256+32+3)
settings numeric (delay, decay, truncation) → scale ──┘
        ↓
   hidden 32 × tanh (random init U(-0.2, 0.2), seed=13)
        ↓
   linear output + bias, SGD (epochs=2, lr=0.04)
```

Điểm đáng chú ý: **hash bucket ổn định qua process** (`surrogate.py:31-36`):

```31:36:Reference-System/worldquant-alpha-mining/miners/neuro_gp/surrogate.py
def token_bucket(token: str, buckets: int) -> int:
    """Stable across processes (builtin hash() is salted per interpreter)."""
    digest = hashlib.md5(token.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % buckets
```

`hash()` của Python bị salt theo interpreter → không tái lập được. Dùng md5 → tái lập.

#### Settings-aware features

`surrogate.py:14-21`:
```14:21:Reference-System/worldquant-alpha-mining/miners/neuro_gp/surrogate.py
SETTINGS_BUCKETS = 32
SETTINGS_CATEGORICAL = ("region", "universe", "neutralization", "nanHandling", "instrumentType")
SETTINGS_NUMERIC = (("delay", 1.0), ("decay", 64.0), ("truncation", 0.1))
```

Cùng một expression với decay khác → **feature khác** → dự đoán khác. Đây là fix so với bản cũ chỉ dùng expression token.

#### Nhãn chỉ lấy từ completed + metrics hữu hạn

`surrogate.py:136-148`:
```136:148:Reference-System/worldquant-alpha-mining/miners/neuro_gp/surrogate.py
    @staticmethod
    def _trainable(rows: Iterable[dict]) -> List[Tuple[str, dict, float, str]]:
        out = []
        for r in rows:
            expr = r.get("expression")
            if not expr:
                continue
            normalized = dict(r)
            metrics = metrics_dict(r)
            normalized["metrics"] = metrics
            if classify_row(normalized) != OUTCOME_COMPLETED or not metrics_valid(metrics):
                continue
            out.append((expr, r.get("settings") or {}, reward_from_metrics_v2(metrics),
                        str(r.get("created_at") or r.get("_created_at") or "")))
```

**Timeout / expression error không bao giờ thành nhãn lỗi âm.** Đây là fix quan trọng — bản cũ không lọc status.

#### Validation split: time-ordered + family-grouped

`surrogate.py:213-239`:
```213:239:Reference-System/worldquant-alpha-mining/miners/neuro_gp/surrogate.py
        ordered = sorted(rows, key=lambda item: item[3])
        first_seen: Dict[str, int] = {}
        for i, (expr, _s, _y, _t) in enumerate(ordered):
            fam = core_skeleton_hash(expr)
            if fam not in first_seen:
                first_seen[fam] = i
        cut = int(len(ordered) * (1.0 - VAL_FRACTION))
        cut_time = ordered[max(cut - 1, 0)][3]
        cut_family_time = {}
        for fam, idx in first_seen.items():
            cut_family_time[fam] = ordered[idx][3]
        train_rows, val_rows = [], []
        for item in ordered:
            fam = core_skeleton_hash(item[0])
            # A family belongs to validation only when it FIRST appears at or
            # after the time cut: no family straddles the split.
            if cut_family_time.get(fam, "") >= cut_time and cut_time:
                val_rows.append(item)
            else:
                train_rows.append(item)
```

**Không family nào được cắt đôi giữa train/val.** Đây là chống leakage — nếu cùng một core skeleton xuất hiện cả 2 bên, surrogate có thể "học" skeleton thay vì học generalization.

#### Reliability gate — so với baseline

`surrogate.py:264-271`:
```264:271:Reference-System/worldquant-alpha-mining/miners/neuro_gp/surrogate.py
        # Reliability gate is decided AGAINST the simple baselines, not just
        # reported: the net must beat both baselines on MAE, keep a positive
        # rank correlation, and not rank the true top-k worse than the plain
        # field-mean baseline. Otherwise fall back to bounded exploration.
        reliable = (mae < base_mae and mae < field_mae and rank_corr > 0.1
                    and topk_hit >= topk_hit_field)
```

4 điều kiện: MAE < baseline mean **và** < baseline field; rank_corr > 0.1; top-k hit ≥ baseline field.

Khi không reliable → `predict()` trả **field prior mean** thay vì mạng (`surrogate.py:282-289`):
```282:289:Reference-System/worldquant-alpha-mining/miners/neuro_gp/surrogate.py
        if not self.trained or not self.reliable:
            # Bounded exploration fallback: prior mean plus the field prior so
            # the score stays finite and never pretends to be a measurement.
            hits = [self.field_mean[f] for f in expression_fields(expression)
                    if f in self.field_mean]
```

**Surrogate không bao giờ được ghi lại như nhãn thật** — comment `surrogate.py:73-74`: "Predictions are never written back as real labels anywhere in the pipeline."

#### Field UCB1 đã hiệu chỉnh

`miners/neuro_gp/history.py:12-16`:
```12:16:Reference-System/worldquant-alpha-mining/miners/neuro_gp/history.py
# UCB1 exploration coefficient for the field prior. Calibrated against the
# reward scale (v2 rewards live roughly in [-2, 4]): sqrt(2 ln N / n) keeps
# the bonus comparable to one reward unit at n ~ ln(N), instead of the old
# sqrt(total)/(n+1) form whose scale grew with the number of field hits.
FIELD_UCB_C = 0.75
```

Công thức (`history.py:70-79`):
\[
\text{score}(f) = \max\Big(0.05,\ \bar{r}_f + 0.75\sqrt{\frac{2\ln N}{n_f}}\Big)
\]

Bản cũ dùng \(\sqrt{\text{total}}/(n+1)\) — thang đo **sinh ra theo số hit** → field xuất hiện nhiều lần bị thưởng vô hạn. Bản mới hiệu chỉnh theo thang reward v2.

#### Attribution chính xác bằng AST

`history.py:45-69` — chỉ dùng `expression_fields(expr)` (AST-based, `fingerprints.py:71-85`), không dùng substring. Fix được lỗi `open` match `opening_x` (`docs/DIAGNOSIS.md:37`).

#### Generator: template corpus + novelty bonus

`miners/neuro_gp/generator.py:64-81`:
```64:81:Reference-System/worldquant-alpha-mining/miners/neuro_gp/generator.py
        source_spec = None
        if template_specs and rng.random() < template_weight:
            source_spec = rng.choice(template_specs)
            expr = template_expander.expand(source_spec)
        else:
            expr = factory.generate()
        fp = structural_fingerprint(expr)
        settings = default_settings(rng, universe)
        if deduper.is_duplicate(expr, fp, settings):
            continue
        deduper.add(expr, fp, settings)
        novelty = 0.15 * len(fp["operators"]) + 0.05 * fp["field_count"]
        if source_spec:
            novelty += 0.08 if source_spec.risk == "low" else 0.0
            novelty -= 0.05 if source_spec.risk == "high" else 0.0
        score = surrogate.predict(expr, settings) + novelty
```

Novelty = cộng theo số operator + số field, cộng/trừ theo risk của template. 45% candidate đến từ template corpus, 55% từ `ExpressionFactory` (6 builder kinh tế học: `neuro_gp/gp.py:30-113`).

---

### 2.5 `mcts` — MCTS/UCT trên cây biểu thức

`miners/mcts/search.py`.

#### Action space = mở rộng cây

State = cây **partial**; open slot = các leaf `kind="field"` với value `__OPEN__` (`search.py:44`).

Action = `("grow", leaf_index, op_name)` hoặc `("stop",)`:
- `grow`: thay leaf bằng operator, các slot `signal` thành leaf OPEN mới, các slot literal (window/group/exponent/trade_delay/condition) điền ngay
- `stop`: điền mọi OPEN leaf bằng field → expression hoàn chỉnh

```107:115:Reference-System/worldquant-alpha-mining/miners/mcts/search.py
def list_actions(tree: Node) -> List[Tuple]:
    """Growable (leaf_index, op_name) pairs in fixed order; None leaf_index for stop."""
    actions: List[Tuple] = []
    for i in range(len(_field_leaves(tree))):
        for op_name in OP_TABLE:
            actions.append(("grow", i, op_name))
    actions.append(("stop",))
    return actions
```

#### UCT

```144:149:Reference-System/worldquant-alpha-mining/miners/mcts/search.py
        def ucb(self) -> float:
            if self.visits == 0:
                return float("inf")
            return self.mean() + cfg.c_uct * math.sqrt(math.log(self.parent.visits) / self.visits)
```

Chuẩn UCT với \(c = \sqrt{2} \approx 1.414\) (`MctsConfig.c_uct`, `search.py:50-52`).

#### Rollout ngẫu nhiên có giới hạn

```151:165:Reference-System/worldquant-alpha-mining/miners/mcts/search.py
    def rollout(tree: Node) -> Node:
        """Random grow/stop playout until stop or grow_cap grows."""
        cur = tree.clone()
        grows = 0
        while grows < cfg.grow_cap:
            leaves = _field_leaves(cur)
            if not leaves or rng.random() < 0.5:
                break
            op_name = rng.choice(OP_TABLE)
            if not _action_allowed(cur, 0, op_name):
                break
            cur = _apply_grow(cur, rng.randrange(len(leaves)), op_name, grammar, rng)
            grows += 1
        return complete_tree(cur, grammar, rng)
```

Rollout dừng ngẫu nhiên (p=0.5) hoặc khi đạt `grow_cap=6`.

#### Rễ cây: 30% elite clone, 70% random

`search.py:246-253`:
```246:253:Reference-System/worldquant-alpha-mining/miners/mcts/search.py
        if elite_trees and rng.random() < 0.3:
            root = elite_trees[rng.randrange(len(elite_trees))].clone()
        else:
            root = grammar.random_tree(rng, 2, rng.random() < 0.5)
```

#### Energy dùng chung

`search.py:227-228` → `score_expression` (`search_common.py:64-78`): surrogate + `FIELD_WEIGHT_DEFAULT=0.25` × trung bình field-UCB của các field có trong expression.

---

### 2.6 `tpe` — Bayesian Optimization (Optuna TPESampler)

`miners/tpe/__init__.py` + `miners/tpe/space.py`.

#### 11 hướng kinh tế học

`miners/tpe/space.py:18-36`:
```18:36:Reference-System/worldquant-alpha-mining/miners/tpe/space.py
TPE_DIRECTIONS: Dict[str, Dict] = {
    "fundamental_residual": {"category": "fundamental", "ops": ["ts_rank", "ts_zscore", "ts_delta"]},
    "option_expectation_residual": {"category": "option", "ops": ["ts_rank", "ts_zscore"]},
    "market_fear_residual": {"category": "pv", "ops": ["ts_std_dev"]},
    "industry_relative_reversal": {"category": "pv", "ops": ["ts_corr"]},
    "orderflow_imbalance": {"category": "pv", "ops": ["ts_mean", "ts_sum"]},
    "analyst_dispersion": {"category": "analyst", "ops": ["ts_rank", "ts_zscore", "ts_delta"]},
    "news_sentiment_gated_reversal": {"category": "news", "ops": ["ts_zscore"]},
    # -- 因子库量价新方向（2026-09-01）：日线本质重写，字段/算子均限定为平台已验证集合 --
    "pv_amplitude_game": {"category": "pv", "ops": ["ts_corr"]},
    "pv_volvol_corr": {"category": "pv", "ops": ["ts_corr"]},
    "pv_overnight_gap_reversal": {"category": "pv", "ops": ["ts_mean", "ts_decay_linear", "ts_sum"]},
    "pv_smart_money_corr": {"category": "pv", "ops": ["ts_corr"]},
}
```

Mỗi hướng có **skeleton cố định** (`render_motif`, `space.py:53-92`) — TPE chỉ tìm trong không gian field/op/window/settings, không tìm cấu trúc.

Ví dụ skeleton:
```53:60:Reference-System/worldquant-alpha-mining/miners/tpe/space.py
def render_motif(direction: str, field_id: str, op: str, window: int) -> str:
    """Direction skeleton with (field, op, window) filled in."""
    if direction == "fundamental_residual":
        return (f"group_rank({op}({field_id} / (ts_mean({field_id}, 252) + 0.000001),"
                f" {window}), subindustry)")
```

#### Field pool top-25 theo UCB

`space.py:43-50`:
```43:50:Reference-System/worldquant-alpha-mining/miners/tpe/space.py
def direction_field_pool(direction: str, fields: List[FieldInfo],
                         field_scores: Dict[str, float]) -> List[str]:
    """Top-25 UCB-ranked high-coverage field expressions for the direction."""
    spec = TPE_DIRECTIONS[direction]
    selected = filter_fields(fields, categories=[spec["category"]], min_coverage=0.6)
    if len(selected) < 2:
        selected = filter_fields(fields, min_coverage=0.6)
    ranked = sorted(selected, key=lambda f: -field_scores.get(f.id, 1.0))
    return [series_expr(f) for f in ranked[:FIELD_POOL_TOP]]
```

#### Fix quan trọng: categorical space phải global

`tpe/__init__.py:104-118` — comment giải thích bug thật:

```104:118:Reference-System/worldquant-alpha-mining/miners/tpe/__init__.py
        # optuna categoricals are study-global: field/op value spaces must be
        # the same fixed union for every trial (no dynamic per-direction space).
        ...
        def objective(trial) -> float:
            ...
            op_idx = trial.suggest_int("op_idx", 0, len(op_choices) - 1)
            direction_ops = TPE_DIRECTIONS[direction]["ops"]
            op = direction_ops[op_idx % len(direction_ops)]
```

Vấn đề: nếu suggest trực tiếp `ts_corr` (thuộc hướng khác) cho `fundamental_residual`, hàm render sinh `ts_corr` 2-arg → platform fail với *"Required attribute lookback must have a value"*. Fix: sample **index** rồi map modulo vào ops list của chính hướng đó.

#### Duplicate được score -1.0 thay vì raise

`tpe/__init__.py:126-129`:
```126:129:Reference-System/worldquant-alpha-mining/miners/tpe/__init__.py
            score = score_fn(expression)
            if (normalize_expr(expression), settings_key(settings)) in seen_pairs:
                return score - 1.0
            return score
```

Không raise → `study.optimize` không abort.

#### Immigration lấp shortfall

`tpe/__init__.py:153-165` — random tree cho đến khi đủ count, cùng convention với RL.

---

## Phần 3 — THUẬT TOÁN HỌC TĂNG CƯỜNG (PPO)

Repo có **một** miner RL: `miners/rl/` — PPO token-level trên biểu diễn RPN (Reverse Polish Notation).

### 3.1 Môi trường: typed postfix stack

`miners/rl/engine.py:86-185`.

#### Action space hợp nhất

```59:71:Reference-System/worldquant-alpha-mining/miners/rl/engine.py
CMP_OPS = [Op("<", ("signal", "thresh")), Op(">", ("signal", "thresh"))]
OPS: List[Op] = list(ALL_OPS) + CMP_OPS

LITS: List[Tuple[str, object]] = (
    [("win", w) for w in WINDOWS]
    + [("group", g) for g in GROUPS]
    + [("expo", e) for e in EXPONENTS]
    + [("delay", d) for d in TRADE_DELAYS]
    + [("thresh", t) for t in THRESHOLDS]
)
LIT_TYPE = {"win": "window", "group": "group", "expo": "exponent",
            "delay": "trade_delay", "thresh": "thresh"}
```

Action = `n_ops` operator + `n_lits` literal + `n_fields` field. Mọi action gộp vào **một categorical** duy nhất.

#### Masking — cơ chế đảm bảo hợp lệ

Đây là phần hay nhất của RL miner. `_can_push` (`engine.py:104-116`):

```104:116:Reference-System/worldquant-alpha-mining/miners/rl/engine.py
    def _can_push(self, new_type: str) -> bool:
        """A push is legal iff some operator consumes the pushed token right
        away: args == stack_tail + (new_type,) — or the stack is empty and
        the token starts a fresh signal."""
        if not self.stack:
            return new_type == "signal"
        for arity, args in self._ops_by_args:
            k = arity - 1
            if k <= len(self.stack) and tuple(self.stack[-k:]) == args[:k] \
                    and args[k] == new_type:
                return True
        return False
```

**Luật "immediacy"**: một token chỉ được push nếu **tồn tại operator nào đó consume nó ngay lập tức**. Hệ quả: không bao giờ có "dead token" vứt vô ích trong sequence.

`mask()` (`engine.py:117-139`):
- stack rỗng → chỉ cho push field (bắt đầu signal)
- literal/field → chỉ khi `len(stack) < max_stack` và `_can_push`
- operator → chỉ khi `tuple(stack[-arity:]) == args`

Mask được áp lên **logits** trước softmax (`engine.py:196-201`):
```196:201:Reference-System/worldquant-alpha-mining/miners/rl/engine.py
    mask_t = torch.tensor(masks, dtype=torch.bool, device=h.device)
    logits = logits.masked_fill(~mask_t, -1e9)
    return torch.log_softmax(logits, dim=1)
```

→ xác suất ~0 cho action không hợp lệ, mà **không cần thay đổi hàm mất mát**.

#### Stack type trên RPN

Stack chứa **type** (`signal`/`window`/`group`/`exponent`/`trade_delay`/`thresh`/`cond`), không phải value. Khi operator được apply, `k = len(op.args)` node bị pop và 1 node trong đó push lại (`engine.py:145-160`).

```141:159:Reference-System/worldquant-alpha-mining/miners/rl/engine.py
    def completed(self) -> bool:
        return self.stack == ["signal"] and len(self.tokens) >= 2

    def step(self, action: int) -> None:
        """Apply one action; sets self.finished when the rollout must stop."""
        if action < self.n_ops:  # operator
            op = OPS[action]
            k = len(op.args)
            del self.stack[len(self.stack) - k:]
            self.stack.append("signal" if op.name not in ("<", ">") else "cond")
```

`completed()` = stack chỉ còn đúng 1 "signal" → expression hoàn chỉnh.

#### Render RPN → infix

`engine.py:162-184` — dùng chung `Node` renderer của GP (`wq_pipeline/tree.py`). Ưu điểm: **một bộ render duy nhất** cho cả GP lẫn RL.

### 3.2 Policy network: GRU + action embedding

`miners/rl/policy.py:17-52`.

```25:41:Reference-System/worldquant-alpha-mining/miners/rl/policy.py
    def __init__(self, n_ops: int, n_lits: int, n_fields: int,
                 hidden: int = 128, field_dim: int = 24):
        super().__init__()
        self.n_ops = n_ops
        self.n_lits = n_lits
        self.n_fixed = n_ops + n_lits
        self.hidden = hidden
        self.op_emb = nn.Embedding(self.n_fixed, hidden)
        self.field_emb = nn.Embedding(max(n_fields, 1), field_dim)
        self.field_up = nn.Linear(field_dim, hidden, bias=False)
        self.gru = nn.GRUCell(hidden, hidden)
        self.start = nn.Parameter(torch.zeros(hidden))
        self.value_head = nn.Linear(hidden, 1)
```

Điểm thiết kế hay: operator + literal dùng **shared embedding table** (`n_fixed = n_ops + n_lits`); **field** dùng embedding riêng (`field_dim=24`) rồi project lên `hidden` bằng `field_up`. Lý do: field pool thay đổi theo universe/coverage → không nên nằm trong checkpoint chung.

```33:41:Reference-System/worldquant-alpha-mining/miners/rl/policy.py
    def action_repr(self) -> torch.Tensor:
        """[A, H] representations for the unified action space."""
        field_part = self.field_up(self.field_emb.weight)
        return torch.cat([self.op_emb.weight, field_part], dim=0)

    def logits(self, h: torch.Tensor) -> torch.Tensor:
        """[B, A] raw action scores from GRU hidden states h."""
        return h @ self.action_repr().t()
```

Logits = dot product giữa hidden state và action representation → **một categorical duy nhất** phủ toàn bộ action space.

### 3.3 PPO update

`engine.py:279-323`.

```293:311:Reference-System/worldquant-alpha-mining/miners/rl/engine.py
            # Sparse terminal reward, discounted backwards.
            T = len(logprobs)
            returns = [r.reward * (gamma ** (T - 1 - t)) for t in range(T)]
            with torch.no_grad():
                advantages = torch.tensor(
                    [returns[t] - float(values[t]) for t in range(T)], device=device)
            logp_t = torch.stack(logprobs)
            ent_t = torch.stack(entropies)
            v_t = torch.stack(values[:-1])
            ret_t = torch.tensor(returns, dtype=torch.float32, device=device)
            old = list(r.logprobs[:T])
            if len(old) < T:  # cannot happen for recorded rollouts; keep ratio defined
                old = old + [old[-1]] * (T - len(old))
            old_logp = torch.tensor(old, dtype=torch.float32, device=device)
            ratio = (logp_t - old_logp).exp()
            pi_loss = -torch.min(ratio * advantages,
                                 ratio.clamp(1 - clip, 1 + clip) * advantages).mean()
```

Hyperparameter (default): `gamma=0.99`, `clip=0.2`, `entropy_coef=0.03`, `value_coef=0.5`, `epochs=3`.

Điểm kỹ thuật quan trọng: **log-prob được tính lại dưới policy hiện tại** qua `evaluate_sequence()` (`engine.py:253-276`), với mask được recompute **từng bước** — vì mask phụ thuộc stack state.

```253:266:Reference-System/worldquant-alpha-mining/miners/rl/engine.py
def evaluate_sequence(policy: Rlpolicy, env: RpnEnv, tokens: List[int],
                      temperature: float = 1.0):
    """Re-run a stored sequence under the CURRENT policy: per-step logprobs of
    the taken actions, values and entropies, recomputing env masks stepwise."""
```

### 3.4 Reward & version isolation

- Reward = `score_expression` (surrogate + field-UCB), **không phải metric thật** → RL miner là **offline**.
- Duplicate bị trừ penalty thay vì loại: `DUP_PENALTY = 1.0` (`engine.py:73`); invalid sequence = `INVALID_REWARD = -1.0` (`engine.py:74`).

```244:249:Reference-System/worldquant-alpha-mining/miners/rl/engine.py
        if env.completed():
            expression = env.render()
            reward = score_fn(expression)
            if normalize_expr(expression) in tried:
                reward -= DUP_PENALTY
            out.append(Rollout(list(env.tokens), step_logprobs[i], reward, True, expression))
        else:
            out.append(Rollout(list(env.tokens), step_logprobs[i], INVALID_REWARD, False, ""))
```

**Version isolation của checkpoint** — cực kỳ quan trọng về mặt khoa học (`engine.py:324-366`):

```333:346:Reference-System/worldquant-alpha-mining/miners/rl/engine.py
    The blob records the reward SCORE_VERSION and the typed-grammar sizes. A
    checkpoint trained under a different score version or grammar (e.g. the
    pre-repair v1 reward, or before `log`/sqrt-exponent were dropped) is
    version-isolated: load_checkpoint rejects it and the policy is retrained
    from scratch rather than silently steering search with stale-value weights.
```

```355:361:Reference-System/worldquant-alpha-mining/miners/rl/engine.py
    if blob.get("score_version") != SCORE_VERSION:
        # Version isolation: a checkpoint from a different reward version is
        # rejected so it is retrained, never reused as a stale-value prior.
        return False
    missing, _unexpected = policy.load_state_dict(blob["state"], strict=False)
    # field_emb is rebuilt for the current pool; anything else missing is a bug.
    if any(not k.startswith("field_emb") for k in missing):
        return False
```

Cũng lưu `n_ops`, `n_lits`, `hidden` — nếu grammar đổi size thì checkpoint cũ bị reject.

### 3.5 Đánh giá thực tế của RL miner

Cần nói thẳng: **RL là miner yếu nhất về mặt hiệu quả thực tế** trong repo này, dù kỹ thuật đẹp:

1. Reward là **surrogate score**, không phải metric thật → policy tối ưu sai mục tiêu.
2. Chỉ `rl_iters=24` vòng × `rl_batch=16` rollout = ~384 sequence; mỗi sequence ≤ 40 token.
3. `surrogate` chỉ "reliable" khi ≥ 40 mẫu trainable & validation đạt (`surrogate.py:26-27`, `189-196`).
4. Bằng chứng online (chỉ check-only, single seed) từ `docs/DIAGNOSIS.md:47`: `gp_tree` Sharpe ≤ 1.54; **RL không có số liệu online tương đương trong báo cáo**.

Điểm đáng chú ý: RL vẫn giữ `MAX_PER_SKELETON = 2` với comment rất trực quan (`engine.py:76-79`):
```76:79:Reference-System/worldquant-alpha-mining/miners/rl/engine.py
# Final-admission diversity cap: at most this many candidates may share one
# core skeleton, so a policy collapsed onto a single mode cannot fill the
# whole batch with near-duplicates (the tpe round-4 lesson).
MAX_PER_SKELETON = 2
```

→ chính là hiện tượng **policy collapse** — RL hay gặp. Repo đã học được điều này từ tpe và áp dụng ngay.

---

## Phần 4 — `hypothesis_search`: kinh tế học + ngân sách bảo toàn

Đây là miner **khác biệt nhất** — không phải thuật toán tiến hóa, mà là **structured bandit có budget**.

### 4.1 Hypothesis card — declarative, không hardcode expression

`miners/hypothesis_search/cards.py:28-52` (dataclass `HypothesisCard`) + `build_cards` (`cards.py:743`).

Mỗi card có: `hypothesis_id`, `family`, `economic_rationale`, `expected_direction`, `source`, `region/universe/delay`, `field_roles` (role → candidate field list), `template`, `windows`/`window_bounds`, `groups`, `base_settings`, `complexity_cap`, `coverage_floor`, `coverage_missing_strategy`, `failure_criteria`.

**Không bịa field**: `build_cards` resolve field từ metadata local; role không có field thỏa (tồn tại + coverage ≥ floor + type MATRIX/VECTOR) → **card bị disable và ghi lý do** (`engine.py:186-188`).

**Coverage floor theo family** — `docs/METHOD.md:27-28`: fundamental 0.4, analyst 0.6, pv 0.9. Tránh một ngưỡng 0.65 toàn cục giết chết family nền tảng có coverage thấp nhưng economics mạnh.

### 4.2 Ngân sách 3 tầng, tổng bất biến

`miners/hypothesis_search/budget.py`.

**Largest remainder (Hamilton)** — làm cho tổng **chính xác** bằng `count`:
```21:38:Reference-System/worldquant-alpha-mining/miners/hypothesis_search/budget.py
def largest_remainder(weights: List[float], total: int) -> List[int]:
    """Integer allocation summing exactly to ``total`` (Hamilton method)."""
```

**Explore (50%)** — theo uncertainty \(w_c = 1/\sqrt{1+n_c}\), có cap per family và **fair floor**:
```74:81:Reference-System/worldquant-alpha-mining/miners/hypothesis_search/budget.py
    # Minimum exploration floor: FAIR share first — when the explore budget
    # cannot give every live family min_explore, each family gets an equal
    # integer floor (n // families) so trailing families are never starved
    # (round-3 lesson: sequential floor granting left the last 2 cards at 0).
    fair_floor = min(min_explore, n // len(live)) if live else 0
```

Comment này là **bằng chứng của một bug đã sửa** — cấp floor tuần tự làm 2 card cuối không bao giờ được ngân sách.

**Validate (30%)** — chỉ family có bằng chứng (`effective` = có coarse pass hoặc reward > 0), weight = `n_pass_coarse + max(0, best_reward)`.

**Refine (20%)** — chỉ near-threshold candidate (định nghĩa ở `wq_pipeline/marginal.py:87-106`): **chỉ fail đúng 1 metrics gate** và gap ≤ `MARGINS[dim]` (sharpe 0.15, fitness 0.15, TO high 0.10, TO low 0.005).

```87:106:Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py
def narrow_dim(metrics: Dict) -> Optional[Tuple[str, float]]:
    """(dimension, gap) when EXACTLY ONE metrics gate fails narrowly, else None."""
    sharpe = float(metrics.get("sharpe") or 0.0)
    fitness = float(metrics.get("fitness") or 0.0)
    turnover = float(metrics.get("turnover", 1.0) or 0.0)
    fails: Dict[str, float] = {}
    if sharpe < SHARPE_MIN_SUBMIT:
        fails["sharpe"] = round(SHARPE_MIN_SUBMIT - sharpe, 4)
    ...
    if len(fails) != 1:
        return None
    dim, gap = next(iter(fails.items()))
    if gap > MARGINS[dim]:
        return None
    return dim, gap
```

**Budget không bao giờ vượt**: `engine.py:409-422` — trim stability probe trước, rồi trim candidate có acquisition thấp nhất.

### 4.3 Acquisition — 4 thành phần, đều audit được

`miners/hypothesis_search/acquisition.py:400-435`:

\[
\text{acq} = 0.30\,f + 0.35\,q + 0.20\,u + 0.15\,n
\]

- **feasibility** = `n_completed / (n_completed + n_expression_error)`, prior 0.85 nếu chưa thấy
- **quality** = logistic squash của surrogate prediction
- **uncertainty** = \(1/\sqrt{1+n_{\text{trials}}}\)
- **novelty** = ½ budget headroom \(1 - \text{selected}/\text{cap}\) + ½ **source novelty**

```415:422:Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py
    w = weights or DEFAULT_WEIGHTS
    feasibility = max(0.0, min(1.0, fb.feasible_rate))
    quality = 1.0 / (1.0 + pow(2.718281828, -quality_pred))  # logistic squash
    uncertainty = 1.0 / (1.0 + fb.n_trials) ** 0.5
    headroom = max(0.0, 1.0 - (n_family_selected / max(1, family_cap)))
    if source_novelty is None:
        novelty = headroom
    else:
        novelty = 0.5 * headroom + 0.5 * max(0.0, min(1.0, source_novelty))
```

**Source novelty** là ý tưởng hay nhất: đo **mức bão hoà dữ liệu** của ACTIVE set theo category (`acquisition.py:379-397`):
\[
\text{source\_novelty}(card) = 1 - \text{share}_{\text{ACTIVE}}(\text{category của primary fields})
\]

Đọc từ snapshot read-only `state/active_occupancy_snapshot.json`, fallback `exports/submitted_active.csv`, fallback 0.5.

Kết quả thực tế (`docs/METHOD.md:44`): ACTIVE 48 alpha có pv 47.2%, analyst 35%, news 8.1%, option 6.5%, fundamental 3.3%, **socialmedia 0%, model 0%** → budget tự động dồn sang socialmedia/model (novelty ≈ 1.0) và giảm pv/analyst.

### 4.4 Bốn điều kiện dừng (stop rule) — phần hay nhất

`acquisition.py:66-137`. Mỗi điều kiện dựa trên **bằng chứng cụ thể**, có comment ghi rõ round nào phát hiện:

| Rule | Điều kiện | Bằng chứng |
|---|---|---|
| `no_gain` | `n_trials ≥ 8` và `0` coarse pass | family không có tín hiệu |
| `corr_saturated` | `n_corr_blocked ≥ 2` và `n_active == 0` | round-3: analyst family quality tốt (Sharpe 2.01) nhưng bị chặn corr 0.75–0.88 → **thiếu orthogonality chứ không thiếu quality** |
| `gate_stalled` | `n_trials ≥ 24`, `n_pass_coarse ≥ 8`, `n_gate_pass == 0` | round-15: PCR family coarse-pass nhiều nhưng fitness kẹt 0.91–0.98 dưới gate 1.0 |
| `exhausted` | `n_active ≥ 1` và `n_corr_blocked ≥ 1` | round-4: mỗi blend card ≈ 1 ACTIVE, biến thể sau bị chặn 0.88+ |

```104:113:Reference-System/worldquant-alpha-mining/miners/hypothesis_search/acquisition.py
    @property
    def exhausted(self) -> bool:
        """Card-level mining exhaustion (round-4 evidence): the card produced a
        verified ACTIVE AND a later variant was correlation-blocked against the
        grown ACTIVE set — i.e. this blend structure yielded its one low-corr
        alpha and further variants now self-correlate (0.88+). Budget moves on
        to NEW source pairs instead of re-mining the same structure."""
```

**Điểm tinh tế**: `gate_stalled` dùng `n_gate_pass` (đếm **chính xác** từ audit path) chứ không dùng `n_pass_submit` (heuristic). Comment giải thích (`acquisition.py:122-131`): heuristic đếm blend rows chỉ vì chung core field → sẽ che mất trạng thái zero-gate-pass thật của PCR.

### 4.5 Pre-screen theo occupancy của ACTIVE

`engine.py:206-218`:
```206:213:Reference-System/worldquant-alpha-mining/miners/hypothesis_search/engine.py
    # Correlation-aware pre-screen: occupy the core skeletons of every ACTIVE
    # alpha (read-only local snapshot; live fetch refreshes it) so candidates
    # that would be SELF_CORRELATION-blocked are skipped BEFORE spending
    # simulation quota — the round-2 lesson (3 strong candidates blocked at
    # corr 0.74-0.84 post-simulation).
    occupancy = load_active_occupancy()
    deduper.occupied |= set(occupancy["skeletons"])
```

→ **tiết kiệm quota**: bỏ ứng viên chắc chắn bị chặn **trước khi** mô phỏng.

### 4.6 Manifest + honesty flags

`engine.py:154-183` — mỗi run ghi lại: seed, universe, tỉ lệ 3 tầng, trọng số acquisition, card bật/tắt (+ lý do), budget, funnel, selected (kèm 4 thành phần acquisition), rejected (kèm lý do), surrogate report, và **khối `honesty`**:

```173:178:Reference-System/worldquant-alpha-mining/miners/hypothesis_search/engine.py
            "honesty": {
                "out_of_sample": "offline generation does NOT prove OOS factor performance",
                "time_holdout": "surrogate validation only, not factor-return OOS",
                "stability_probes": "same-data parameter neighbourhoods, NOT out-of-sample",
                "correlation": "local daily-return corr is a pre-gate; platform SELF_CORRELATION and ACTIVE verification are authoritative and run via the shared pipeline",
                "multiple_testing": "trial count and selection recorded below to control selection bias",
            },
```

**Đây là mẫu chuẩn về liêm chính khoa học** — rất đáng đưa vào project.

---

## Phần 5 — Hạ tầng chung mà mọi thuật toán dựa vào

### 5.1 HistoryRepo — outcome taxonomy

`wq_pipeline/history_repo.py`.

| Nhóm | Hằng số | Hành vi |
|---|---|---|
| Completed | `OUTCOME_COMPLETED` | +metrics hữu hạn → trainable |
| Completed no metrics | `OUTCOME_COMPLETED_NO_METRICS` | không trainable |
| Permanent fail | `OUTCOME_EXPRESSION_ERROR`, `OUTCOME_PERMISSION_ERROR` | nhãn **feasibility**, không phải return âm |
| Transient | `OUTCOME_TIMEOUT`, `OUTCOME_RATE_LIMIT`, `OUTCOME_AUTH_FAILURE`, `OUTCOME_NETWORK_ERROR` | **không** dedup, **không** nhãn, vẫn retry được |

```62:73:Reference-System/worldquant-alpha-mining/wq_pipeline/history_repo.py
OUTCOME_COMPLETED = "completed_valid"            # finished + finite metrics
OUTCOME_COMPLETED_NO_METRICS = "completed_no_metrics"
OUTCOME_EXPRESSION_ERROR = "expression_error"    # infeasible on the platform
OUTCOME_PERMISSION_ERROR = "permission_error"    # dataset/operator not licensed
OUTCOME_TIMEOUT = "timeout"                      # transient
OUTCOME_RATE_LIMIT = "rate_limit"                # transient
OUTCOME_AUTH_FAILURE = "auth_failure"            # transient
OUTCOME_NETWORK_ERROR = "network_error"          # transient
OUTCOME_UNKNOWN = "unknown"                      # missing status / unclassified
```

**Điểm cốt lõi**: timeout **không** bị coi là alpha tệ → không làm nhiễu surrogate, không bị dedup vĩnh viễn.

### 5.2 MarginalTuner — "差之毫厘"

`wq_pipeline/marginal.py:235-330`. Chạy ngay khi candidate mới bị reject:

- Trigger: `narrow_dim` hit (đúng 1 gate fail, gap nhỏ)
- Sinh variant theo **chiều đúng nguyên nhân**:
  - `sharpe` → đổi neutralization (SUBINDUSTRY→INDUSTRY→MARKET), truncation 0.08
  - `fitness` → **chọn đòn bẩy theo turnover**: nếu \(TO < 0.125\) (dưới floor của công thức fitness) → gap do **returns** → tăng truncation + đổi neutralization; nếu \(TO > 0.125\) → gap do **turnover** → tăng decay
  - `turnover_high` → decay ×2, +8, +16
  - `turnover_low` → decay=0 + window ×0.5
  - **luôn thêm universe lever** (bậc thang breadth) — vì universe khác re-sample toàn cross-section, có thể đổi cả 3 metrics cùng lúc

```149:157:Reference-System/worldquant-alpha-mining/wq_pipeline/marginal.py
    elif dimension == "fitness":
        turnover = float((metrics or {}).get("turnover") or 0.0)
        returns_driven = 0 < turnover < FITNESS_TURNOVER_FLOOR
        if not returns_driven:
            if decay < 8:
                add("decay=8", decay=8)
                add("decay=16", decay=16)
            else:
                add("decay=%d" % min(MAX_DECAY, decay * 2), decay=min(MAX_DECAY, decay * 2))
```

Đây là suy luận đúng từ công thức \(F = S\sqrt{|R|/\max(TO,0.125)}\): dưới floor, mẫu số **không đáp ứng** → tăng decay vô ích.

### 5.3 SubmitStream — không để miner tự submit

`wq_pipeline/submit.py:159-270`.

```190:198:Reference-System/worldquant-alpha-mining/wq_pipeline/submit.py
    @staticmethod
    def meets_threshold(metrics: Dict) -> bool:
        """Metrics-only pre-filter (Sharpe>=1.25, Fitness>=1.0, TO 1%-70%).

        The authoritative decision (IS checks + correlation) is made by the
        worker; margin is not a platform IS check and is not gated here.
        """
```

**Bug đã sửa, comment rất sáng**: join timeout cũ chỉ 2s → daemon worker còn fetch PnL của toàn bộ ACTIVE → process exit và **âm thầm mất candidate** (`submit.py:215-231`):

```215:231:Reference-System/worldquant-alpha-mining/wq_pipeline/submit.py
        The join MUST wait for the worker to finish every enqueued audit: the
        first audit fetches the daily returns of ALL ACTIVE alphas, which on a
        large ACTIVE set takes minutes. The old 2s join returned while the
        daemon worker was still fetching; the process then exited and silently
        DROPPED threshold-passing candidates (round-5: two reversal×option
        blends at sharpe 2.38/1.61 never got audited). Streaming submission
        is a pipeline guarantee — "handed to the submit worker" must mean the
        audit actually runs.
```

→ **Đây chính là loại bug im lặng mà Rule 13 trong project hiện tại cảnh báo.**

Cơ chế cache ACTIVE PnL được refresh sau mỗi alpha ACTIVE mới (`submit.py:136-144`) → 2 alpha mới tương quan không thể cùng pass.

---

## Phần 6 — Bảng so sánh hiệu năng thuật toán

| Thuật toán | Fitness nguồn | Có closed-loop? | Dùng kinh tế học? | Diversity guard | Bằng chứng online |
|---|---|---|---|---|---|
| `gp_tree` | metric thật (v2) | ✅ | qua template/field prior | `MAX_PER_SKELETON` | IS pass 5%, Sharpe ≤1.54 |
| `qd` | metric thật / surrogate | ✅ | qua grid niche | grid + cap | (cùng pipeline) |
| `neuro_gp` | surrogate + UCB | ❌ | 6 builder + template corpus | novelty bonus | (offline) |
| `mcts` | surrogate + UCB | ❌ | elite seed 30% | dedup | (offline) |
| `anneal` | surrogate + UCB | ❌ | elite start | dedup | (offline) |
| `tpe` | surrogate + UCB | ❌ | 11 hướng có skeleton | immigrant fill | (offline) |
| `rl` | surrogate + UCB | ❌ | qua grammar typing | `MAX_PER_SKELETON` | không có số liệu |
| `template_scan` | — | ❌ | 7 hướng | batch key | IS pass 0%, Sharpe ≤0.75 |
| `hypothesis_search` | acquisition (heuristic) | ✅ qua pipeline | **19 card có rationale** | 4 stop rule + cap | **IS pass 27.8%, Sharpe 2.25, Fitness 2.12** |

**Kết luận**: thuật toán tiến hóa/RL **không phải** yếu tố quyết định. Yếu tố quyết định là **nguồn tín hiệu** (kinh tế học đúng + data source chưa bão hoà). Cùng một hạ tầng, `hypothesis_search` (kinh tế học) vượt `gp_tree` (tiến hóa thuần) rõ rệt — dù sample size nhỏ và chưa submit.

---

## Phần 7 — Bài học rút ra (thứ tự ưu tiên áp dụng)

1. **Typed grammar là bắt buộc**, không phải nice-to-have. Nó loại cả lỗi cú pháp lẫn lỗi domain (`log` của số âm, `sqrt` của số âm).
2. **Grammar phải hiệu chỉnh bằng log platform**: bỏ `ts_min`/`ts_max` vì 143 lần fail.
3. **Fitness phải phạt constraint liên tục**, không chỉ không thưởng. Nếu không, candidate turnover 150% chiếm slot elite.
4. **Fail-closed mọi lúc**: metric thiếu, PnL thiếu, ACTIVE thiếu → block.
5. **Cap đa dạng ở mọi thuật toán**: `MAX_PER_SKELETON = 2` — áp cho cả GP, QD, RL, hypothesis_search.
6. **Timeout ≠ alpha tệ.** Phân loại outcome ngay từ đầu, nếu không sẽ mất dữ liệu.
7. **Termination bound cho mọi vòng lặp** (`count×200`, `pop_size×60`) + ghi `shortfall_reason`.
8. **Version-isolate mọi checkpoint** theo reward version + grammar size.
9. **Ung trùng = core skeleton**, không chỉ expression — bọc `rank` không tạo tín hiệu mới.
10. **Ghi manifest + honesty flags** — đặc biệt khi nhiều trial (multiplicity).
