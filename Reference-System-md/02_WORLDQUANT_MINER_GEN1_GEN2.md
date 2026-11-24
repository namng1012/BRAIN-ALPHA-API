# 02 — `worldquant-miner`: Generation One & Generation Two

> Repo: `Reference-System/worldquant-miner/`
> Gen1: `generation_one/` — GUI workflow, LLM (Ollama) sinh alpha, BFS/DFS search, slot manager, self-evolving code.
> Gen2: `generation_two/` — **evolution thật sự**: bandit phân cấp, skeleton factory, near-miss multi-layer tuning, shadow scorer (local backtest), forbidden-structure + cooldown.

---

## Phần 0 — Sự khác biệt cốt lõi so với `worldquant-alpha-mining`

| | `worldquant-alpha-mining` | `worldquant-miner` Gen2 |
|---|---|---|
| Nguồn fitness | Metric **thật** từ BRAIN (closed-loop) hoặc surrogate | **Shadow scorer cục bộ** (Pandas/Numba/Yfinance/SimFin) — không cần quota platform |
| Không gian sinh | Typed grammar GP + 9 miner | **Skeleton factory** 2000+ template kinh tế học + LLM (Ollama) đề xuất |
| Điều khiển tham số | Cố định theo universe | **Bandit phân cấp + Self-Optimizer** tự điều chỉnh |
| Xử lý trùng lặp | Deduper 3 lớp + core-skeleton | **Forbidden structures + skeleton cooldown 20 gen** |
| Tinh chỉnh gần đạt | MarginalTuner (1 chiều gap) | **Near-Miss 6 lớp** (A/B/C/D/E/F) |
| Chạy | Batch / closed-loop | **Continuous evolution** (vòng lặp dài, không dừng) |

**Bài học lớn nhất của Gen2**: khi không thể mô phỏng hàng nghìn candidate trên platform (quota), hãy xây **backtest engine cục bộ** đủ sát để xếp hạng, rồi chỉ submit những gì đã qua bộ lọc cục bộ.

---

## Phần 1 — Generation One

### 1.1 LLM (Ollama) sinh alpha thay vì search thuần

`generation_one/ollama/start_ollama.py:85` — `pull_model(model_name="qwen2.5-coder:32b")`. Model 32B coder được chọn vì FASTEXPR là ngôn ngữ lập trình-ish.

`generation_one/ollama/ollama_import.py:16-112` — import **lazy**:
- `import_ollama_library()` → `(module, chat_fn, list_fn)`
- `get_ollama_chat_function()`, `get_ollama_list_function()`

Import trực tiếp `ollama` ở top-level sẽ crash toàn hệ thống nếu chưa cài → dynamic import + guard.

### 1.2 Cheat-sheet operator cho LLM

`generation_one/continuous_evolution.py:286` — `_WQ_OPERATOR_CHEATSHEET` là chuỗi text đưa vào prompt, liệt kê operator hợp lệ + ngữ nghĩa. Đây là kỹ thuật **prompt-grounding**: LLM không nhớ được API BRAIN, nên phải cấp "cheat sheet" trong prompt.

### 1.3 Parse output LLM

`generation_one/continuous_evolution.py:312` — `_parse_ai_alpha_response(raw)` — parse text LLM trả về thành list expression. Cần chịu được output bẩn (code fence, giải thích, nhiều candidate).

### 1.4 BFS / DFS / Hybrid search strategy

`generation_one/core/mining/search_strategy.py:20-150`.

```20:38:Reference-System/worldquant-miner/generation_one/core/mining/search_strategy.py
class SearchStrategy(Enum):
    """Search strategy types"""
    BFS = "breadth_first"  # Breadth-first: explore all regions before diving deep
    DFS = "depth_first"    # Depth-first: dive deep into one template/region
    HYBRID = "hybrid"      # Hybrid: mix of both


class SearchStrategyManager:
    """
    Manages search strategies for continuous mining:
    - BFS: Generate templates across all regions before diving deep
    - DFS: Generate multiple variations of a successful template
    """
```

**BFS**: `deque` region, `popleft()` rồi `append()` lại → **round-robin qua 6 region** (`USA, EUR, CHN, ASI, GLB, IND`).

**DFS**: giữ nguyên region hiện tại, chỉ chuyển khi đã có template thành công (`template_stack[-1]`).

**HYBRID**: BFS 70% / DFS 30% (`search_strategy.py:95-101`):
```95:101:Reference-System/worldquant-miner/generation_one/core/mining/search_strategy.py
            if random.random() < 0.7:
                # BFS mode
                if self.region_queue:
                    region = self.region_queue.popleft()
                    self.region_queue.append(region)
```

**Điểm hay**: `add_successful_template(template, region)` + `get_templates_for_deep_exploration(region, limit=3)` — DFS **chỉ đào sâu template đã thành công**, không đào sâu mù.

### 1.5 Slot manager — chống chạy vượt quota

`generation_one/core/slot_manager.py:17-75` — `SlotStatus` enum, `Slot`, `SlotManager`. Mỗi slot = 1 phiên mô phỏng. Khi slot đầy → job vào hàng đợi thay vì spam API.

### 1.6 Correlation tracker & duplicate detector

`generation_one/core/mining/correlation_tracker.py:15` — `CorrelationTracker`: theo dõi corr của candidate mới với alpha đã có.
`generation_one/core/mining/duplicate_detector.py` — phát hiện trùng expression.

### 1.7 On-the-fly tester

`generation_one/evolution/on_the_fly_tester.py:26` — `OnTheFlyTester`, `TestResult`. Test nhanh ngay trong vòng lặp thay vì batch cuối.

### 1.8 Self-evolving code generator

`generation_one/self_evolution/code_generator.py:17-176` — `ModuleTemplate`, `CodeGenerator`, `StrategyConfig`. Sinh **module code mới** từ template (`{strategy_name}Strategy`, `{function_name}(result: Dict) -> float`) dựa trên kết quả thực tế. Đây là "code evolves to fit the data" — meta-level.

---

## Phần 2 — Generation Two: Evolution Core

### 2.1 Thompson Sampling Bandit

`generation_two/evolution/advanced_bandits.py:42-75`:

```42:67:Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py
@dataclass
class ThompsonSamplingArm:
    """Arm for Thompson Sampling bandit"""
    arm_id: str
    alpha: float = 1.0  # Beta distribution parameter (successes)
    beta: float = 1.0   # Beta distribution parameter (failures)
    pulls: int = 0
    total_reward: float = 0.0
    avg_reward: float = 0.0
    last_updated: float = 0.0
    
    def sample(self) -> float:
        """Sample from Beta distribution"""
        return np.random.beta(self.alpha, self.beta)
    
    def update(self, reward: float):
        """Update arm with new reward"""
        self.pulls += 1
        self.total_reward += reward
        self.avg_reward = self.total_reward / self.pulls
        
        # Update Beta parameters
        # Normalize reward to [0, 1] for Beta distribution
        normalized_reward = max(0.0, min(1.0, (reward + 1.0) / 2.0))  # Map [-1, 1] to [0, 1]
        self.alpha += normalized_reward
        self.beta += (1.0 - normalized_reward)
```

**Công thức cập nhật**: với reward \(r \in [-1,1]\), chuẩn hóa \(\tilde{r} = \text{clip}((r+1)/2, 0, 1)\), rồi:
\[
\alpha \leftarrow \alpha + \tilde{r}, \qquad \beta \leftarrow \beta + (1 - \tilde{r})
\]

Đây là **Beta-Bernoulli conjugate update**. Chọn Beta (không phải Gaussian) vì reward được clip về [0,1] → mô hình Bernoulli thành phần là tự nhiên.

**Chọn arm**: sample từ Beta của **mọi** arm, chọn max (`advanced_bandits.py:91-107`):
```91:107:Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py
    def select_arm(self, available_arms: List[str], context: Optional[BanditContext] = None) -> str:
        """Select arm using Thompson Sampling"""
        if not available_arms:
            return None
        
        # Add any new arms
        for arm_id in available_arms:
            self.add_arm(arm_id)
        
        # Sample from each arm's Beta distribution
        samples = {}
        for arm_id in available_arms:
            arm = self.arms[arm_id]
            samples[arm_id] = arm.sample()
        
        # Select arm with highest sample
        selected = max(samples.keys(), key=lambda x: samples[x])
        return selected
```

**Ưu điểm của TS so với UCB**: tự xử lý exploration, và posterior Beta cho phép suy luận confidence (không cần giả định giải phân).

**Confidence = nghịch đảo phương sai** (`advanced_bandits.py:69-75`):
```69:75:Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py
    def get_confidence(self) -> float:
        """Get confidence in arm (inverse of variance)"""
        if self.alpha + self.beta <= 2:
            return 0.0
        variance = (self.alpha * self.beta) / ((self.alpha + self.beta) ** 2 * (self.alpha + self.beta + 1))
        return 1.0 / (1.0 + variance)
```

Với Beta(\(\alpha,\beta\)): \(\mathrm{Var} = \frac{\alpha\beta}{(\alpha+\beta)^2(\alpha+\beta+1)}\).

**Lưu ý**: `decay_factor=0.99` được khai báo ở `__init__` (`advanced_bandits.py:80`) nhưng **không được dùng** trong `update` — đây là code chết (time-decay chưa implement). Đáng ghi nhận như một caveat khi đọc repo.

### 2.2 Hierarchical Contextual Bandit — chọn đường đi qua cây quyết định

`generation_two/evolution/advanced_bandits.py:134-198`.

Hierarchy: `region → strategy → persona → operator`.

```153:169:Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py
    def select_path(self, context: BanditContext) -> Dict[str, str]:
        """Select a path through the hierarchy"""
        path = {}
        current_context = context
        
        for level in self.levels:
            # Get available options for this level
            available = self._get_available_options(level, path, context)
            
            if available:
                # Select using bandit
                selected = self.bandits[level].select_arm(available, current_context)
                path[level] = selected
            else:
                path[level] = None
        
        return path
```

**Mỗi level là một bandit riêng**, nhưng **dùng chung reward** (credit assignment không phân gián):

```171:182:Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py
    def update_path(self, path: Dict[str, str], reward: float, context: BanditContext):
        """Update all bandits in the path with reward"""
        for level in self.levels:
            if path.get(level):
                # Weight reward by level importance
                level_reward = reward * self.level_weights.get(level, 1.0)
                self.bandits[level].update(path[level], level_reward)
        
        # Store context for learning
        self.context_history.append(context)
        if len(self.context_history) > 1000:
            self.context_history = self.context_history[-1000:]
```

Mọi level trên đường đi đều nhận cùng reward (nhân `level_weights`). Đây là **credit assignment thô** — mọi cấp đều "đáng trách" một phần. `level_weights` cho phép giảm bớt ảnh hưởng của level thấp (operator) so với level cao (region).

**Caveat quan trọng**: `_get_available_options` (`advanced_bandits.py:184-198`) **trả về danh sách cố định**, không thực sự lọc theo context:
```184:198:Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py
    def _get_available_options(self, level: str, current_path: Dict[str, str], context: BanditContext) -> List[str]:
        """Get available options for a level based on context and current path"""
        # This would be implemented based on actual system state
        # For now, return placeholder
        if level == 'region':
            return ['USA', 'EUR', 'CHN', 'ASI', 'GLB', 'IND']
        elif level == 'strategy':
            return ['momentum', 'mean_reversion', 'arbitrage', 'statistical', 'fundamental']
        elif level == 'persona':
            return ['conservative', 'aggressive', 'balanced', 'innovative', 'systematic']
        elif level == 'operator':
            return ['Rank', 'Delta', 'Correlation', 'Ts_ArgMax', 'Ts_ArgMin']
        return []
```

Comment tự thừa nhận "This would be implemented based on actual system state / For now, return placeholder". **Đây là skeleton chưa hoàn thiện** — "contextual" hiện chưa thực sự contextual. Đáng ghi nhận khi học: bandit hierarchy ở đây là **skeleton có khung đúng**, chưa có logic lọc theo context.

### 2.3 Neural Persona Evolution — GA cho persona

`advanced_bandits.py:199-348`. Encode/decode persona thành vector, GA với tournament selection k=3, crossover, mutation.

```309:317:Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py
    def _tournament_selection(self, fitness_values: List[float], tournament_size: int = 3) -> List[Dict]:
        """Tournament selection with configurable tournament size."""
        selected = []
        for _ in range(self.population_size):
            tournament = random.sample(range(len(self.population)), min(tournament_size, len(self.population)))
            best_idx = max(tournament, key=lambda i: fitness_values[i])
            selected.append(self.population[best_idx].copy())
        return selected
```

Default: `population_size=20`, `mutation_rate=0.15`, `crossover_rate=0.7`.

### 2.4 Meta-learning strategy selector & adaptive exploration

`advanced_bandits.py:349-428`:
- `MetaLearningStrategySelector` (dòng 349): chọn strategy theo performance lịch sử
- `AdaptiveExplorationScheduler` (dòng 390): `exploration_rate` trong `[0.05, 0.8]`, tăng khi reward thấp, giảm khi reward cao

```401:428:Reference-System/worldquant-miner/generation_two/evolution/advanced_bandits.py
    def get_exploration_rate(self, context: BanditContext) -> float:
```

### 2.5 Self-Optimizer — tự điều chỉnh tham số hệ thống

`generation_two/evolution/self_optimizer.py:54-155`.

Cửa sổ phân tích = `optimization_interval` vòng gần nhất. Trung bình `success_rate` và `avg_sharpe`:

```100:135:Reference-System/worldquant-miner/generation_two/evolution/self_optimizer.py
        optimized_params = self.current_params.copy()
        
        if avg_success_rate < 0.3:
            # Low success rate: increase exploration
            optimized_params['exploration_rate'] = min(
                0.5, 
                self.current_params['exploration_rate'] * 1.2
            )
            optimized_params['temperature'] = min(
                1.0, 
                self.current_params['temperature'] * 1.1
            )
            optimized_params['mutation_rate'] = min(
                0.3, 
                self.current_params['mutation_rate'] * 1.15
            )
            logger.info("Increasing exploration due to low success rate")
            
        elif avg_success_rate > 0.6:
            # High success rate: increase exploitation
            optimized_params['exploration_rate'] = max(
                0.1, 
                self.current_params['exploration_rate'] * 0.9
            )
            optimized_params['temperature'] = max(
                0.5, 
                self.current_params['temperature'] * 0.95
            )
            optimized_params['mutation_rate'] = max(
                0.05, 
                self.current_params['mutation_rate'] * 0.9
            )
            logger.info("Increasing exploitation due to high success rate")
```

Ngưỡng: `< 0.3` → tăng exploration; `> 0.6` → tăng exploitation; giữa → điều chỉnh nhẹ theo `avg_sharpe` (< 1.0 tăng exploration, > 1.5 giảm).

**Đây là controller tương đương "bandit over hyperparameters"** nhưng dùng heuristic threshold thay vì mô hình thống kê. Đơn giản, dễ debug, hiệu quả đủ.

---

## Phần 3 — Skeleton Factory: kho cấu trúc kinh tế học

`generation_two/skeleton_factory.py`.

### 3.1 Nguyên tắc thiết kế

File chia thành 6 nhóm tín hiệu + wrapper + combiner + condition + post-processor:

| Nhóm | Dòng | Mô tả |
|---|---|---|
| `_SINGLE_SIGNALS` | 21 | tín hiệu đơn |
| `_COMPOUND_SIGNALS` | 73 | tín hiệu ghép |
| `_TRIPLE_SIGNALS` | 110 | tín hiệu 3 phần |
| `_DUAL_SIGNALS` | 128 | tín hiệu 2 nguồn |
| `_WRAPPERS` | 156 | `rank`, `zscore`, `group_rank`... |
| `_COMBINERS` | 175 | phép ghép |
| `_CONDITIONS` | 191 | điều kiện `if_else`/`trade_when` |
| `_POST_PROCESSORS` | 205 | xử lý hậu kỳ |

`build_skeleton_pool()` (dòng 212) → **2000+ skeleton**.

### 3.2 Phân loại Hot vs Cold — kỹ thuật hay nhất của repo này

```293:314:Reference-System/worldquant-miner/generation_two/skeleton_factory.py
_HOT_OPS = frozenset({
    'rank', 'ts_rank', 'ts_delta', 'ts_mean', 'ts_zscore',
    'ts_std_dev', 'ts_backfill', 'ts_decay_linear',
    'group_rank', 'group_neutralize', 'ts_sum', 'ts_ir',
    'ts_corr', 'ts_decay_exp_window', 'ts_skewness',
})

# 冷门算子 — 很少人用、加分的
_COLD_OPS = frozenset({
    'pasteurize', 'purify', 'densify', 'hedge_volatility',
    'bucket', 'kth_element', 'hump', 'jump_decay',
    'ts_entropy', 'ts_herfindahl', 'ts_kurtosis', 'ts_moment',
    'ts_arg_max', 'ts_arg_min', 'ts_product', 'ts_count_nans',
    'ts_theilsen', 'ts_quantile', 'ts_percentage', 'ts_scale',
    'ts_returns', 'ts_decay_exp',
    'left_tail', 'right_tail', 'fraction', 'inverse',
    'signed_power', 'sign', 'days_from_last_change', 'last_diff_value',
    'group_normalize', 'group_scale', 'group_percentage', 'group_quantile',
    'group_zscore', 'ts_regression', 'ts_covariance',
    'winsorize', 'ts_av_diff', 'log', 'sqrt',
})
```

**Ý tưởng cốt lõi**: trên WQ, mọi người đều dùng `rank`/`ts_rank`/`group_rank`. Một alpha dùng toàn hot-op sẽ **correlate cao với hàng nghìn alpha khác** → bị chặn ở bước correlation gate. Ngược lại, operator lạ như `ts_theilsen`, `hump`, `ts_herfindahl` tạo **tín hiệu độc lập** → vượt gate.

**Quy tắc phân loại**:
```316:327:Reference-System/worldquant-miner/generation_two/skeleton_factory.py
def _classify_skeleton(skeleton: str) -> str:
    """将骨架分为 'cold'(含冷门算子) / 'hot'(只含热门算子) / 'mixed'"""
    import re
    ops = set(re.findall(r'[a-z_]+(?=\()', skeleton))
    has_cold = bool(ops & _COLD_OPS)
    # 只要含有任何冷门算子就算冷门骨架
    if has_cold:
        return 'cold'
    # 全是热门算子
    if ops and ops <= _HOT_OPS:
        return 'hot'
    return 'mixed'
```

**Điểm thiết kế**: chỉ cần **một** cold-op là skeleton đó đã "cold" — vì operator lạ đủ để phá vỡ cấu trúc tương quan.

### 3.3 Sampling ưu tiên cold 90%

```365:379:Reference-System/worldquant-miner/generation_two/skeleton_factory.py
def sample_skeleton(cold_ratio: float = 0.90) -> str:
    """按冷门优先策略抽样一个骨架。
    
    cold_ratio: 从冷门池抽样的概率（默认90%）
    """
    import random
    cold_pool, hot_pool = get_classified_pools()
    if cold_pool and random.random() < cold_ratio:
        return random.choice(cold_pool)
    elif hot_pool:
        return random.choice(hot_pool)
    else:
        return random.choice(get_skeleton_pool())
```

**Cơ sở lý thuyết**: sau khi đã có N alpha ACTIVE, không gian "an toàn" (hot-op) đã bão hoà. Vì thế ưu tiên cold-op là hợp lý theo thời gian — và repo này chọn tỉ lệ 90%.

**Đối chiếu với `worldquant-alpha-mining`**: repo đó dùng cách khác — `source_novelty` đo **saturate theo data-source category** (pv 47%, analyst 35%, socialmedia 0%). Cùng một insight ("đi tới vùng chưa bão hoà"), nhưng cách đo khác: operator-level vs data-source-level. **Hai cách bổ sung cho nhau**.

---

## Phần 4 — Near-Miss Multi-Layer Retries (chiến lược "差之毫厘")

`generation_two/continuous_evolution.py:380-510`.

### 4.1 Triết lý

Thay vì bỏ một candidate vì thiếu 0.05 Sharpe, hãy **quyét tham số có hệ thống** quanh nó. Mỗi layer nhắm một nguyên nhân khác nhau.

### 4.2 Layer A — Sharpe 1.0 → 1.25

```380:397:Reference-System/worldquant-miner/generation_two/continuous_evolution.py
# ── Layer-A：Sharpe 优化变体（针对 Sharpe 1.0~1.25，目标推过 1.25）──────────
# 策略：提升信噪比（decay）、缩小宇宙（TOP2000）、细粒度中性化（SUBINDUSTRY）
NEAR_MISS_SHARPE_MIN_A  = 1.0    # Layer-A: Sharpe 下限
NEAR_MISS_SHARPE_MAX_A  = 1.25   # Layer-A: Sharpe 上限（未过1.25门槛）
NEAR_MISS_FITNESS_MIN_A = 0.9    # Layer-A: Fitness 至少要有这么高才值得重试
MAX_NEAR_MISS_A_PER_GEN = 3      # Layer-A 每代最多重试几个
```

Biến thể:
```387:396:Reference-System/worldquant-miner/generation_two/continuous_evolution.py
NEAR_MISS_VARIANTS_SHARPE = [
    # 提升 Sharpe 的核心手段：平滑 + 缩小宇宙 + 细粒度中性化
    {"name": "[S]decay=4平滑",        "decay": 4,  "truncation": 0.08, "neutralization": "INDUSTRY",    "universe": "TOP3000", "nanHandling": "OFF", "testPeriod": "P5Y0M0D"},
    {"name": "[S]TOP2000宇宙",        "decay": 0,  "truncation": 0.08, "neutralization": "INDUSTRY",    "universe": "TOP2000", "nanHandling": "OFF", "testPeriod": "P5Y0M0D"},
    {"name": "[S]SUBINDUSTRY",        "decay": 0,  "truncation": 0.08, "neutralization": "SUBINDUSTRY", "universe": "TOP3000", "nanHandling": "OFF", "testPeriod": "P5Y0M0D"},
    {"name": "[S]backfill",           "decay": 0,  "truncation": 0.08, "neutralization": "INDUSTRY",    "universe": "TOP3000", "nanHandling": "ON",  "testPeriod": "P5Y0M0D"},
    {"name": "[S]TOP2000+SUBIND",     "decay": 4,  "truncation": 0.08, "neutralization": "SUBINDUSTRY", "universe": "TOP2000", "nanHandling": "OFF", "testPeriod": "P5Y0M0D"},
    {"name": "[S]3年测试期",           "decay": 0,  "truncation": 0.08, "neutralization": "INDUSTRY",    "universe": "TOP3000", "nanHandling": "OFF", "testPeriod": "P3Y0M0D"},
]
```

Ba đòn bẩy: **decay** (làm mượt PnL → tăng SNR), **thu hẹp universe** (bỏ rác, giữ thanh khoản), **fine-grained neutralization** (SUBINDUSTRY). Thêm `nanHandling=ON` (backfill) và `testPeriod=P3Y0M0D`.

### 4.3 Layer B — Fitness 0.85 → 1.0

```399:412:Reference-System/worldquant-miner/generation_two/continuous_evolution.py
NEAR_MISS_FITNESS_MIN_B = 0.85   # Layer-B: Fitness 下限
NEAR_MISS_FITNESS_MAX_B = 1.0    # Layer-B: Fitness 上限（未过1.0门槛）
NEAR_MISS_SHARPE_MIN_B  = 1.0    # Layer-B: Sharpe 至少要有这么高才值得重试
MAX_NEAR_MISS_B_PER_GEN = 3      # Layer-B 每代最多重试几个

NEAR_MISS_VARIANTS_FITNESS = [
    # 提升 Fitness 的核心手段：严格截断（去极值稳fitness）、decay平滑（降波动）、backfill（补数据）
    {"name": "[F]truncation=0.05",    "decay": 0,  "truncation": 0.05, "neutralization": "INDUSTRY",    "universe": "TOP3000", "nanHandling": "OFF", "testPeriod": "P5Y0M0D"},
    {"name": "[F]decay=6+截断0.04",   "decay": 6,  "truncation": 0.04, "neutralization": "INDUSTRY",    "universe": "TOP3000", "nanHandling": "OFF", "testPeriod": "P5Y0M0D"},
    {"name": "[F]backfill+截断",      "decay": 0,  "truncation": 0.05, "neutralization": "INDUSTRY",    "universe": "TOP3000", "nanHandling": "ON",  "testPeriod": "P5Y0M0D"},
    {"name": "[F]TOP2000+截断",       "decay": 0,  "truncation": 0.05, "universe": "TOP2000", "nanHandling": "OFF", "testPeriod": "P5Y0M0D"},
    {"name": "[F]全局最优",            "decay": 4,  "truncation": 0.05, "neutralization": "SUBINDUSTRY", "universe": "TOP2000", "nanHandling": "ON",  "testPeriod": "P5Y0M0D"},
    {"name": "[F]3年+截断",           "decay": 2,  "truncation": 0.05, "neutralization": "INDUSTRY",    "universe": "TOP3000", "nanHandling": "OFF", "testPeriod": "P3Y0M0D"},
]
```

Fitness \(F = S\sqrt{|R|/\max(TO, 0.125)}\) → muốn tăng F: **giảm TO** (truncation chặt) + **giảm volatility** (decay).

### 4.4 Layer C/D — D0 (ngưỡng cao hơn: Sharpe ≥ 2.0, Fitness ≥ 1.3)

```420:449:Reference-System/worldquant-miner/generation_two/continuous_evolution.py
D0_NEAR_MISS_SHARPE_MIN  = 1.5
D0_NEAR_MISS_SHARPE_MAX  = 2.0
D0_NEAR_MISS_FITNESS_REQ = 1.0
D0_MAX_NEAR_MISS_SHARPE  = 4

D0_NEAR_MISS_VARIANTS_SHARPE = [
    # D0 寻婁: 优先缩小宇宙至 TOP1000，确保流动性
    {"name": "[D0-S]TOP1000",          "decay": 0,  "truncation": 0.08, "neutralization": "INDUSTRY",    "universe": "TOP1000", "nanHandling": "OFF", "testPeriod": "P5Y0M0D"},
    ...
```

D0 dùng **TOP1000/TOP500** (thậm chí TOP500) vì D0 cần thanh khoản cao.

### 4.5 Layer E — VRP (variance risk premium)

```454:469:Reference-System/worldquant-miner/generation_two/continuous_evolution.py
VRP_SEED_EXPR = "implied_volatility_call_120 / parkinson_volatility_120"
VRP_NEAR_MISS_SHARPE_MIN = 1.3   # D0 VRP 开始 near-miss 的 Sharpe 门槛
VRP_MAX_NEAR_MISS       = 6      # 每代最多重试 VRP 变体数
```

`VRP_EXPR_POOL` (dòng 469-479) — 9 biến thể: đảo dấu, `ts_rank`, `ts_zscore`, `ts_delta`, put/call ratio, `trade_when` theo PCR cao và theo volume shock.

**Đây là "expert seeding"**: không chỉ tối ưu tham số mà còn có **pool expression chuyên biệt** do domain expert viết.

### 4.6 Layer F — Ret/DD

```487:492:Reference-System/worldquant-miner/generation_two/continuous_evolution.py
RETDD_LAYER_F_SHARPE_MIN = 1.0    # 只要 Sharpe>1.0 就值得尝试
RETDD_LAYER_F_SHARPE_MAX = 1.5    # Sharpe已经很好的不需要这层
RETDD_LAYER_F_FITNESS_MIN = 0.8   # Fitness至少0.8
MAX_RETDD_LAYER_F_PER_GEN = 5     # 每代最多优化5个
```

Comment giải thích mục tiêu: `当前 OS Score 瓶颈是 Ret/DD = 0.527` → dùng truncation cực chặt (0.02-0.03), decay nặng, TOP500 để giảm drawdown.

**Điểm hay**: mỗi layer có **ngưỡng vào riêng** (`MIN`/`MAX` Sharpe, `MAX_PER_GEN`). Layer F chỉ kích hoạt cho Sharpe 1.0–1.5 — vì Sharpe đã 2.0 thì đó là việc của Layer D.

### 4.7 Đối chiếu với `marginal.py` của repo kia

`worldquant-alpha-mining` có `marginal.py:235-330` — cũng là near-miss tuning, nhưng **dữ liệu-driven**: suy luận từ công thức \(F = S\sqrt{|R|/\max(TO,0.125)}\) rằng dưới TO floor 0.125 thì gap do returns chứ không phải turnover → tăng decay vô ích.

Gen2 dùng **heuristic định sẵn** (bảng biến thể cứng). Repo alpha-mining ở đây **tinh vi hơn**, repo miner **rộng hơn** (6 layer vs 1 chiều).

→ **Kết hợp**: lấy bảng biến thể rộng của Gen2 + logic suy luận theo công thức của `marginal.py`.

---

## Phần 5 — Forbidden Structures & Skeleton Cooldown

### 5.1 Cooldown — cơ chế "nghỉ ngơi" cho skeleton đã khai thác

`generation_two/continuous_evolution.py:1326-1434`.

```1326:1330:Reference-System/worldquant-miner/generation_two/continuous_evolution.py
_SKELETON_COOLDOWN_PATH = os.path.join(
    ...
)
_SKELETON_COOLDOWN_GENERATIONS = 20   # 冷却代数（到期自动解封）
_SKELETON_KILL_THRESHOLD = 3          # 同骨架产出 N 个好因子后触发冷却
```

**Quy tắc**: một skeleton tạo ra **3 alpha tốt** → bị đóng băng **20 thế hệ**.

Lý do: skeleton đã "chín" — nó không còn tạo ra tín hiệu mới, và các biến thể của nó sẽ correlate cao với chính nó. 20 gen là đủ để search chuyển sang vùng khác rồi mới quay lại.

### 5.2 Trích skeleton — chuẩn hóa field về placeholder

```1333:1371:Reference-System/worldquant-miner/generation_two/continuous_evolution.py
def _extract_skeleton(expr: str) -> str:
```

Hàm này thay mọi tên field bằng placeholder → `group_rank(ts_rank(FIELD,126),GROUP)` — để so sánh "cấu trúc" chứ không phải "biểu thức".

```1361:1371:Reference-System/worldquant-miner/generation_two/continuous_evolution.py
    def _replace_field(m):
```

### 5.3 Ghi nhận hit

```1394:1417:Reference-System/worldquant-miner/generation_two/continuous_evolution.py
def _record_skeleton_hit(expr: str, current_gen: int, sharpe: float = 0):
```

### 5.4 Kiểm tra cooled

```1418:1429:Reference-System/worldquant-miner/generation_two/continuous_evolution.py
def _is_skeleton_cooled(expr: str, current_gen: int) -> bool:
```

### 5.5 Enforce diversity của pool

```1436:1456:Reference-System/worldquant-miner/generation_two/continuous_evolution.py
def _enforce_pool_diversity(pool: list, max_per_skeleton: int = 2) -> list:
```

**`max_per_skeleton = 2`** — **trùng khớp chính xác** với `MAX_PER_SKELETON = 2` trong `worldquant-alpha-mining` (GP/QD/RL/hypothesis_search). Hai repo độc lập cùng đi đến cùng một hằng số. Đây là bằng chứng mạnh rằng con số này là **điều chỉnh đúng**, không phải tùy ý.

### 5.6 Forbidden structures — blacklist bền vững

```1282:1307:Reference-System/worldquant-miner/generation_two/continuous_evolution.py
_FORBIDDEN_STRUCTURES_PATH = os.path.join(
    ...
)
def _load_forbidden_skeletons() -> set:
def _is_forbidden_structure(expr: str, forbidden_set: set = None) -> bool:
def _add_forbidden_structure(expr: str):
```

Khác `worldquant-alpha-mining`: repo đó ghi `data/blocked_cores.jsonl` khi bị **correlation block**; repo này ghi khi skeleton **sinh ra kết quả tệ** (hoặc bị chặn).

### 5.7 Xử lý D0 / D1 riêng

```830:905:Reference-System/worldquant-miner/generation_two/continuous_evolution.py
def _classify_d0_or_d1(expr: str) -> str:
def fix_divide_group_rank(expr: str) -> str:
def sanitize_for_d0(expr: str) -> str:
```

`fix_divide_group_rank` — sửa lỗi cú pháp phổ biến: `group_rank(a/b, g)` → `group_rank(a, g)/group_rank(b, g)` (tránh chia 0 trong group). Đây là **fix operator semantics** chứ không phải search.

---

## Phần 6 — Shadow Scorer: backtest engine cục bộ

`generation_two/shadow_scorer/scoring/__init__.py`.

### 6.1 Chuỗi xử lý weight (mô phỏng đúng engine WQ)

```
raw signal
  → pasteurize_weights   (NaN → 0)
  → truncate_weights     (clip ±max_position, re-normalize)
  → normalize_weights    (Σ|w| = 1)
  → neutralize_weights   (demean cross-section)
  → compute_pnl
```

#### Pasteurize — chống look-ahead bias

```143:151:Reference-System/worldquant-miner/generation_two/shadow_scorer/scoring/__init__.py
def pasteurize_weights(weights: pd.DataFrame) -> pd.DataFrame:
    """WQ Pasteurization: replace NaN weights with 0.

    This prevents NaN stocks from being excluded from the universe,
    which could create look-ahead bias. After filling NaN with 0,
    the neutralization and normalization steps treat them as 'no opinion'.
    """
    return weights.fillna(0.0)
```

**Điểm cực kỳ quan trọng về mặt khoa học**: nếu NaN bị **loại khỏi universe** thì universe thay đổi theo thời gian → look-ahead bias. Điền 0 = "không có ý kiến" → giữ universe cố định.

#### Truncate

```128:141:Reference-System/worldquant-miner/generation_two/shadow_scorer/scoring/__init__.py
def truncate_weights(
    weights: pd.DataFrame, max_position: float = 0.08,
) -> pd.DataFrame:
    """Truncate individual position weights to ±max_position.

    WQ's truncation=0.08 limits any single stock to 8% of booksize.
    After clipping, re-normalize so abs sum = 1.
    """
    clipped = weights.clip(-max_position, max_position)
    # Re-normalize after clipping
    abs_sum = clipped.abs().sum(axis=1).replace(0, np.nan)
    result = clipped.div(abs_sum, axis=0)
    return result.replace([np.inf, -np.inf], np.nan)
```

**Quan trọng**: sau clip **phải re-normalize**, nếu không tổng weight < 1 → PnL underestimate.

#### Normalize

```115:126:Reference-System/worldquant-miner/generation_two/shadow_scorer/scoring/__init__.py
def normalize_weights(weights: pd.DataFrame) -> pd.DataFrame:
    """Normalize so abs(weights).sum(axis=1) == 1 each day (booksize = 1).

    Rows where all weights are zero (or NaN) get NaN weights,
    which are later dropped from PnL.
   """
    abs_sum = weights.abs().sum(axis=1).replace(0, np.nan)
    result = weights.div(abs_sum, axis=0)
    # Replace any inf that might arise from division edge cases
    result = result.replace([np.inf, -np.inf], np.nan)
    return result
```

#### Neutralize (dollar-neutral)

```109:113:Reference-System/worldquant-miner/generation_two/shadow_scorer/scoring/__init__.py
def neutralize_weights(weights: pd.DataFrame) -> pd.DataFrame:
    """Dollar-neutralize: demean cross-sectionally so long = short exposure."""
    row_mean = weights.mean(axis=1)
    return weights.sub(row_mean, axis=0)
```

### 6.2 PnL — shift đúng 1 ngày

```153:174:Reference-System/worldquant-miner/generation_two/shadow_scorer/scoring/__init__.py
def compute_pnl(
    weights: pd.DataFrame,
    returns: pd.DataFrame,
) -> pd.Series:
    """Compute daily PnL from weights and forward returns.

    weights[t] are the positions taken at end of day t.
    returns[t+1] are the returns earned from day t to t+1.
    So PnL[t+1] = sum(weights[t] * returns[t+1]).

    Inf values in the product (from extreme returns on small-cap stocks)
    are replaced with NaN before summation to prevent inf contamination.
    """
    # Shift weights by 1 day (positions from yesterday)
    shifted_w = weights.shift(1)
    # Product of position × return; replace inf with NaN
    product = shifted_w * returns
    product = product.replace([np.inf, -np.inf], np.nan)
    # Daily PnL = sum of valid (position × return) across stocks
    pnl = product.sum(axis=1, min_count=1)  # min_count=1: return NaN if all NaN
    return pnl
```

**`shift(1)` là điểm mấu chốt chống look-ahead**: vị thế cuối ngày \(t\) sinh lợi nhuận ngày \(t+1\).

`min_count=1` → nếu tất cả NaN thì PnL = NaN (không phải 0) — tránh giảm turnover/return giả.

### 6.3 Turnover

```176:182:Reference-System/worldquant-miner/generation_two/shadow_scorer/scoring/__init__.py
def compute_turnover(weights: pd.DataFrame) -> float:
    """Average daily turnover: mean of abs(weight_change).sum(axis=1) / 2."""
    weight_diff = weights.diff()
    daily_tvr = weight_diff.abs().sum(axis=1) / 2.0
    # Skip first row (NaN from diff)
    return float(daily_tvr.iloc[1:].mean())
```

Chia 2 vì turnover đếm **một chiều** (mua = bán): \(\frac{1}{2}\sum|w_t - w_{t-1}|\).

### 6.4 Sharpe & Fitness

```184:194:Reference-System/worldquant-miner/generation_two/shadow_scorer/scoring/__init__.py
def compute_sharpe(pnl: pd.Series) -> float:
    """Annualized Sharpe ratio from daily PnL series."""
    pnl_clean = _clean_series(pnl)  # removes both NaN and inf
    if len(pnl_clean) < 10:
        return np.nan
    mean_daily = pnl_clean.mean()
    std_daily = pnl_clean.std()
    if std_daily == 0 or np.isnan(std_daily):
        return np.nan
    return float(mean_daily / std_daily * math.sqrt(TRADING_DAYS_PER_YEAR))
```

```196:208:Reference-System/worldquant-miner/generation_two/shadow_scorer/scoring/__init__.py
def compute_fitness(sharpe: float, ann_return: float, turnover: float) -> float:
    """WQ approximate fitness: sharpe * sqrt(|returns|) / max(1, turnover/target).
    
    Simplified version. WQ's actual formula is proprietary.
    """
```

\[
F \approx \frac{S\sqrt{|R|}}{\max(1,\ TO/0.15)}
\]

**Comment rất trung thực**: "Simplified version. WQ's actual formula is proprietary." — repo này **thừa nhận** khác biệt so với engine thật. Đây là thông tin quan trọng: **shadow score chỉ dùng để xếp hạng tương đối, không dùng làm ngưỡng tuyệt đối**.

### 6.5 Các nguồn dữ liệu cục bộ

`generation_two/shadow_scorer/data/`:
- `yfinance_source.py` — Yahoo Finance
- `simfin` (qua `data_fetcher`)
- `wind_source.py` — Wind (China)
- `tushare_source.py` — Tushare

`config.py` — cấu hình universe, ngày, nguồn.
`storage.py` — cache dữ liệu.

### 6.6 Bộ parser & operator cục bộ

`shadow_scorer/parser/`:
- `lexer.py` — tokenize FASTEXPR
- `ast_nodes.py` — AST
- `evaluator.py` — đánh giá
- `operators/` tách theo nhóm: `time_series.py`, `cross_sectional.py`, `group.py`, `vector.py`, `logical.py`, `transformational.py`, `special.py`

→ Đây là **FASTEXPR engine chạy offline**. Nó cho phép backtest hàng nghìn candidate/ngày mà không tốn quota BRAIN.

### 6.7 Báo cáo

`shadow_scorer/reports/field_coverage.py` — báo cáo coverage của field trên dữ liệu cục bộ. Hữu ích để loại field không có data trước khi tốn quota platform.

---

## Phần 7 — Bài học từ Gen2

1. **Skeleton factory + phân loại hot/cold** là cách rẻ nhất để né correlation gate: thay đổi *operator* tạo tín hiệu độc lập mà không cần đổi data source.
2. **Cooldown 20 gen sau 3 hit** — chống khai thác cạn một cấu trúc.
3. **Near-miss multi-layer** — mỗi tầng vấn đề có một bộ "đòn bẩy" riêng; tầng theo ngưỡng để không tốn quota cho candidate đã rất tốt.
4. **Shadow scorer** cho phép search offline; nhưng phải hiểu rõ nó **xấp xỉ** engine thật → chỉ dùng để xếp hạng.
5. **Thompson Sampling** với Beta conjugate update là lựa chọn đúng cho reward ∈ [0,1] (sau normalize).
6. **Hierarchical bandit** cho phân bổ ngân sách theo nhiều tầng quyết định — nhưng cần ghi rõ credit assignment thô.
7. **max_per_skeleton = 2** — xác nhận độc lập từ hai repo.
8. **P/S: Pasteurize trước, shift(1) khi tính PnL** — hai bước chống look-ahead thường bị quên.
