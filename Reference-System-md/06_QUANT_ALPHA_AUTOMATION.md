# 06 — `quant-alpha-automation`: Local Oracle, Orthogonality Pool, and the Missing Half of the Mining Loop

> **Repo analysed:** `Reference-System/quant-alpha-automation`
> **Analysed on:** 2026-11-22
> **Scope:** 3,987 LOC across `src/` (40 modules) + `tests/` (24 tests)
> **Purpose:** extract every mining technique that `Brain-Alpha-API` can adopt to raise the
> **number of submittable alphas per run**.
> **Read-only rule:** this report quotes the reference; no file under `Reference-System/` was edited.

---

## 0. Executive verdict

`quant-alpha-automation` is **not** a competitor to `worldquant-alpha-mining` — it is **complementary**.
Where `worldquant-alpha-mining` provides *evolutionary search over real platform metrics*, this repo
provides **the local evaluation layer that neither `Brain-Alpha-API` nor `worldquant-alpha-mining`
has**: a from-scratch FASTEXPR evaluator that runs entirely on local pandas panels.

| | `quant-alpha-automation` | `worldquant-alpha-mining` | `Brain-Alpha-API` (current) |
|---|---|---|---|
| Expression grammar | **Local AST evaluator** (12 ops) | Local AST parser | Local builder (FASTEXPR text) |
| Metric source | **Local pandas backtest** | Real platform sim | Real platform sim |
| Local pre-flight screen | **Yes** | No (surrogate only) | **No** |
| Orthogonality gate | Pool-level (weight level) | Daily-return, fail-closed, vs `ACTIVE` | None local |
| Search | Random templates | GA / GP / MCTS / RL | Random sampling |
| Feedback loop | **Local pool** | Real metrics → reward | **None** |

**The single most valuable idea in this repo:** it *proves locally, for free, before spending a
platform simulation slot*, that a candidate formula can produce a positive-Sharpe, low-turnover
weight matrix — and it does so with an **AST evaluator over local OHLCV panels**
(`src/alpha_engine/expression_parser.py:47-58`, `src/alpha_engine/metrics.py:26-46`).

`Brain-Alpha-API` currently spends **100 % of its platform budget discovering through simulation
what could be screened locally at ~0 cost**. That is the yield ceiling the project is hitting
(measured: 299 backtested alphas, mean Sharpe +0.087, 92.6 % below threshold).

---

## 1. Repository anatomy

```
quant-alpha-automation/
├── src/
│   ├── alpha_engine/          # ← THE VALUABLE PART: local evaluation oracle
│   │   ├── operators.py            12 formulaic operators over 2D panels
│   │   ├── expression_parser.py    AST → weight matrix
│   │   ├── metrics.py              Sharpe / Fitness / Turnover / IC / ICIR / MDD
│   │   ├── correlation_matrix.py   AlphaPool orthogonality gate
│   │   ├── multi_dataset.py        OHLCV + fundamentals panel builder
│   │   └── generator.py            local genetic-ish miner
│   ├── agents/                # multi-agent shell over alpha_engine
│   ├── ml/alpha_stacker.py    # Ridge / ElasticNet / RF meta-alpha
│   ├── signals/               # 11 classic TA strategies + VectorBT grid search
│   ├── backtest/              # VectorBT + MPT / risk parity / VaR / CVaR
│   ├── deploy/                # Alpaca execution
│   ├── flow/alpha_flow.py     # Prefect orchestration + SQLite ledger
│   ├── worldquant/            # ← direct BRAIN REST client + auto-submitter
│   │   ├── brain_client.py
│   │   └── brain_miner.py
│   └── dashboard/app.py       # Streamlit "AI Alpha Discovery Lab"
└── tests/                     24 tests
```

Note the repo is **two systems stapled together**: a serious local quant research stack
(`alpha_engine/`, `backtest/`, `ml/`) and a thin BRAIN auto-submitter (`worldquant/`). Only the
first is worth studying in depth; the second is a naive wrapper (analysed in §6).

---

## 2. The local evaluation oracle — the core contribution

### 2.1 The evaluator: FASTEXPR subset, interpreted locally

`AlphaExpressionEvaluator.evaluate` parses a formula string with Python's `ast` module and
evaluates it against a `MultiDataset` of 2D panels (`dates × symbols`):

```49:57:Reference-System/quant-alpha-automation/src/alpha_engine/expression_parser.py
    def evaluate(self, expression: str) -> pd.DataFrame:
        """Parse and evaluate an alpha formula string into a 2D weight DataFrame."""
        tree = ast.parse(expression, mode="eval")
        result = self._eval_node(tree.body)

        if not isinstance(result, pd.DataFrame):
            # If scalar or 1D, broadcast to full universe matrix
            ref = self.dataset.get("close")
            result = pd.DataFrame(result, index=ref.index, columns=ref.columns)

        # Standardize: neutralize and scale weights
        return scale(neutralize(result))
```

Three properties make this a **screening oracle** rather than a toy:

1. **Line 49** — `ast.parse` instead of `eval`/`exec`: the expression tree is *data*, so it can be
   mutated, re-serialized, and diffed. This is the same AST representation `Brain-Alpha-API`'s
   `ExpressionBuilder` produces, just in the opposite direction (text → tree instead of tree → text).
2. **Line 57** — `scale(neutralize(result))`: every candidate is put through the *same*
   cross-sectional neutralisation and L1 normalisation the platform applies. Two candidates are
   therefore compared on the same footing.
3. **Line 50-55** — the broadcast path means a scalar leaf does not crash the run.

The operator dispatch is a plain dict lookup — extensible without touching the parser:

```34:47:Reference-System/quant-alpha-automation/src/alpha_engine/expression_parser.py
        self.operators = {
            "rank": rank,
            "ts_rank": ts_rank,
            "ts_delay": ts_delay,
            "ts_delta": ts_delta,
            "ts_stddev": ts_stddev,
            "ts_min": ts_min,
            "ts_max": ts_max,
            "ts_correlation": ts_correlation,
            "decay_linear": decay_linear,
            "signed_power": signed_power,
            "neutralize": neutralize,
            "scale": scale,
        }
```

> **Upgrade for `Brain-Alpha-API` — ADOPT #1 (the single highest-ROI change).**
> `Brain-Alpha-API` has the *text* side (`Functions/generation/expression_builder.py` emits FASTEXPR
> strings) but no *tree* side. Adding an `ast`-based re-parser of its own output turns every
> generated expression into an evaluable object that can be screened locally **before** the
> dispatcher burns a simulation slot. The existing `operator_builders.py` already knows the exact
> arity and argument layout of every operator it emits, so the mapping is mechanical.

### 2.2 The metric engine — correct lookahead discipline

This is the piece most likely to be copied wholesale, and the piece where the repo is
**scientifically correct**:

```29:41:Reference-System/quant-alpha-automation/src/alpha_engine/metrics.py
    # 2. Portfolio Daily Returns: R_t = sum(w_{t-1} * r_t)
    # Shifting weights by 1 day to prevent lookahead bias!
    w_lag = w.shift(1).fillna(0.0)
    daily_pnl = (w_lag * r).sum(axis=1)

    # Remove warmup period
    daily_pnl = daily_pnl.iloc[20:]
    w = w.iloc[20:]
    w_lag = w_lag.iloc[20:]
    r = r.iloc[20:]
```

Line 32 — `w.shift(1)` — is the **only thing standing between a local screen and a fake Sharpe**.
A local evaluator that multiplies `w_t` by `r_t` will report a Sharpe of 3–5 on *every* candidate
because the signal is contemporaneous with the return. The repo gets this right.

Line 38 — the 20-day warmup strip — removes the NaN-tail of `ts_delta`/`ts_stddev`/`decay_linear`
rolling windows. Without it the first 20 rows contribute NaN or garbage weights.

Line 25-30 — the normalisation is **dollar-neutral + L1**:

```25:30:Reference-System/quant-alpha-automation/src/alpha_engine/metrics.py
    # Normalize weights per day (market neutral & dollar neutral: sum(|w|) = 1, sum(w) = 0)
    w = w.sub(w.mean(axis=1), axis=0)
    denom = w.abs().sum(axis=1).replace(0, np.nan)
    w = w.div(denom, axis=0).fillna(0.0)
```

`sum(w) = 0` (market neutral) and `sum(|w|) = 1` (dollar neutral) — exactly the platform's
`neutralization` + `truncation` semantics.

### 2.3 The Fitness formula — and a **critical discrepancy** vs the platform

```71:74:Reference-System/quant-alpha-automation/src/alpha_engine/metrics.py
    # 5. Fitness
    # Formula: Sharpe * sqrt(|Annualized Return| / max(Annualized Turnover, 0.05))
    effective_turnover = max(ann_turnover, 0.05)
    fitness = float(sharpe * np.sqrt(abs(ann_return) / effective_turnover)) if ann_return > 0 else 0.0
```

Compare with the **platform's** formula, as already measured and documented inside
`Brain-Alpha-API` itself:

```286:286:Functions/generation/expression_builder.py
    # `sharpe * sqrt(|returns| / max(turnover, 0.125))`, so fitness is
```

> **⚠️ FINDING — the reference's Fitness denominator floor is 0.05, the platform's is 0.125.**
> The reference uses `max(ann_turnover, 0.05)`; the platform uses `max(turnover, 0.125)`.
> A candidate with turnover 0.08 gets local fitness
> \(\text{sharpe}\sqrt{|r|/0.08}\) but platform fitness \(\text{sharpe}\sqrt{|r|/0.125}\) —
> a **1.25× local over-estimate**. Any local screen built on this repo's `metrics.py` must
> re-derive the floor from the platform constant, or it will systematically admit
> high-turnover alphas the platform will reject with `LOW_FITNESS`.
>
> **This is the single most important correction required when importing this code.**

Line 74 is also worth noting: `if ann_return > 0 else 0.0` — a negative-return alpha scores
fitness 0 rather than a negative number. This is a deliberate floor that matches the platform's
behaviour (the platform reports `fitness` as a non-negative quantity), but it means a local screen
**cannot distinguish "flat" from "catastrophically negative"** using fitness alone. The
Sharpe term carries that information; a local screen must therefore gate on Sharpe sign
explicitly, not rely on fitness alone.

### 2.4 Turnover, IC, ICIR, MDD

```64:68:Reference-System/quant-alpha-automation/src/alpha_engine/metrics.py
    # 4. Daily and Annualized Turnover
    # Turnover_t = sum(|w_t - w_{t-1}|)
    weight_diff = (w - w_lag).abs().sum(axis=1)
    daily_turnover = float(weight_diff.mean())
    ann_turnover = daily_turnover * 252
```

This is the standard L1 weight-churn definition, matching the platform. Note `w` and `w_lag` are
both already warmup-stripped at line 38-41, so the first turnover observation is correct.

```76:90:Reference-System/quant-alpha-automation/src/alpha_engine/metrics.py
    # 6. Information Coefficient (IC) & ICIR
    # Spearman rank correlation between w_t and forward returns r_{t+1}
    fwd_returns = r.shift(-forward_horizon)
    daily_ic = []
    for dt in w.index[:-forward_horizon]:
        alpha_row = w.loc[dt]
        fwd_row = fwd_returns.loc[dt]
        valid = ~alpha_row.isna() & ~fwd_row.isna()
        if valid.sum() >= 3 and alpha_row[valid].std() > 0 and fwd_row[valid].std() > 0:
            coef, _ = spearmanr(alpha_row[valid], fwd_row[valid])
            if not np.isnan(coef):
                daily_ic.append(coef)

    ic_series = pd.Series(daily_ic)
    mean_ic = float(ic_series.mean()) if len(ic_series) > 0 else 0.0
    ic_std = float(ic_series.std()) if len(ic_series) > 0 else 0.0
    icir = float((mean_ic / ic_std) * np.sqrt(252)) if ic_std > 0 else 0.0
```

**This is the highest-value metric in the whole repo, and `Brain-Alpha-API` does not compute it
anywhere.**

The reasoning: IC is the **rank** correlation between the alpha's weight vector on day \(t\) and the
*forward* return on day \(t+1\). Unlike Sharpe it is:

- **scale-free** — unaffected by the `scale`/`truncate` ambiguity;
- **directly comparable across candidate families**;
- **the closest local proxy for the platform's own gate**, because the platform's `sharpe` is
  itself a rank-based, neutralised, cross-sectional statistic.

A local screen can therefore rank candidates by **mean IC** with much higher fidelity than by a
locally-computed Sharpe (which is noisy, path-dependent, and sensitive to the universe's exact
constituents). ICIR at line 90 — the annualised Sharpe-like ratio of the IC series — measures
*stability* of the predictive relationship, which is what distinguishes a robust alpha from a
lucky one.

**Line 79 is a per-day Python loop** — a performance anti-pattern (Rule 06: vectorise first). It
should be `w.corrwith(fwd_returns, axis=1, method="spearman")` or a single grouped-rank
correlation. Worth noting when importing: do not copy the loop.

### 2.5 Drawdown

```93:97:Reference-System/quant-alpha-automation/src/alpha_engine/metrics.py
    # 7. Max Drawdown
    cum_wealth = (1.0 + daily_pnl).cumprod()
    peak = cum_wealth.cummax()
    drawdown = (cum_wealth - peak) / peak
    max_dd = float(drawdown.min())
```

Standard peak-to-trough on the wealth curve. Note the `daily_pnl` here is a *gross* portfolio
return (no costs). For a local screen this is acceptable — but any local Sharpe should be compared
against a **cost-aware** expectation, because the platform's turnover-based fitness implicitly
charges for trading.

---

## 3. The orthogonality pool — and where it is **methodologically wrong**

### 3.1 What it does

```19:47:Reference-System/quant-alpha-automation/src/alpha_engine/correlation_matrix.py
    def compute_correlation_with_existing(self, new_weights: pd.DataFrame) -> Tuple[float, str]:
        """
        Compute maximum correlation of a new candidate alpha against all existing alphas in the pool.
        Returns: (max_abs_correlation, closest_alpha_name)
        """
        if not self.alphas:
            return 0.0, "NONE"

        max_corr = 0.0
        closest_name = "NONE"

        # Flatten or compute average daily cross-sectional correlation
        for name, existing_w in self.alphas.items():
            common_idx = new_weights.index.intersection(existing_w.index)
            if len(common_idx) < 10:
                continue

            # Compute correlation between flattened weight vectors across time
            v1 = new_weights.loc[common_idx].values.flatten()
            v2 = existing_w.loc[common_idx].values.flatten()

            valid = ~np.isnan(v1) & ~np.isnan(v2)
            if valid.sum() > 20:
                c = np.corrcoef(v1[valid], v2[valid])[0, 1]
                if not np.isnan(c) and abs(c) > max_corr:
                    max_corr = abs(c)
                    closest_name = name

        return round(float(max_corr), 4), closest_name
```

The gate itself is one line:

```49:52:Reference-System/quant-alpha-automation/src/alpha_engine/correlation_matrix.py
    def is_orthogonal(self, new_weights: pd.DataFrame) -> Tuple[bool, float, str]:
        """Check if candidate alpha correlation is below the threshold."""
        corr, closest = self.compute_correlation_with_existing(new_weights)
        passed = corr < self.max_correlation_threshold
        return passed, corr, closest
```

### 3.2 🔴 THE FLAW — correlation on weight *levels*, not on daily *returns*

The platform's `SELF_CORRELATION` check is computed on the **PnL daily-return series**, not on
weight levels. `worldquant-alpha-mining` gets this exactly right:

```38:44:Reference-System/worldquant-alpha-mining/wq_pipeline/audit.py
def daily_returns_by_date(dated: List[Tuple[str, float]]) -> Dict[str, float]:
    """[(date, cum_pnl)] sorted by date -> {date: daily_pnl_change}."""
    dated = sorted(dated, key=lambda item: item[0])
    out = {}
    for i in range(1, len(dated)):
        out[dated[i]][1] - dated[i - 1][1]
    return out
```

and fails closed when the comparison cannot be made:

```155:160:Reference-System/worldquant-alpha-mining/wq_pipeline/audit.py
    if not active_rets:
        entry["max_daily_return_corr"] = None
        entry["max_corr_with"] = None
        entry["corr_ok"] = False
        entry["corr_note"] = "ACTIVE PnL unavailable; cannot verify correlation; submission blocked"
        return
```

**Why weight-level correlation is wrong (mechanically, not philosophically):**

Two alphas can have weight vectors that are near-perfectly correlated at every instant but produce
completely different PnL, or vice-versa. Specifically:

1. **Level correlation confounds "same portfolio" with "same trading pattern".** Weight level
   correlation is dominated by the *static* cross-sectional dispersion of the universe — which field
   the alpha leans on — not by *when* it trades. Two alphas on `fnd6_pe_ratio` vs `fnd6_bv` will
   show high level correlation even if one trades monthly and the other daily.

2. **It is scale-and-constant sensitive.** `rank()` output and `zscore()` output have identical
   *ordering* but wildly different levels. A level correlation will call them near-duplicates; a
   return correlation will not.

3. **The right local proxy for the platform check is the PnL series.** The platform's own
   `SELF_CORRELATION` is computed from `pnl` → daily changes, which is exactly
   `daily_pnl` — already computed at `metrics.py:34`. The correlation of `daily_pnl` series is
   therefore *directly* computable locally, with the same semantics as the platform.

> **✅ HOW TO FIX WHEN IMPORTING (do not copy `correlation_matrix.py` verbatim):**
> Compute `daily_pnl` for every candidate (already available from `compute_alpha_metrics`), store
> the **daily return series** in the pool instead of the weight matrix, and correlate the *return
> series*. The pool's storage changes from `Dict[str, pd.DataFrame]` (weights) to
> `Dict[str, pd.Series]` (daily PnL). This also makes the pool ~1000× smaller in memory
> (a 2000×3000 float panel ≈ 48 MB per alpha → a 2000-float series ≈ 16 KB per alpha).

### 3.3 The fail-open hole

```222:225:Reference-System/worldquant-alpha-mining/wq_pipeline/audit.py
                and entry.get("corr_ok", False)
        )
```

Compare with the reference repo's behaviour when the pool is empty:

```24:25:Reference-System/quant-alpha-automation/src/alpha_engine/correlation_matrix.py
        if not self.alphas:
            return 0.0, "NONE"
```

An empty pool → correlation 0.0 → **pass**. That is correct for the *first* alpha, but the design
means **there is no fail-closed path at all**: the `except Exception` in `compute_correlation_with_existing`
cannot exist, but any future failure mode (NaN-heavy panels, non-overlapping dates) silently
degrades to a pass because `np.corrcoef` on a degenerate slice returns `NaN` and the
`if not np.isnan(c)` check simply *skips* that alpha (line 42-43) — the candidate is then compared
against a **smaller** set than the full pool, and is approved.

`worldquant-alpha-mining` explicitly forbids this:

```180:185:Reference-System/worldquant-alpha-mining/wq_pipeline/audit.py
        if comparable == 0 or comparable != len(expected):
            entry["max_daily_return_corr"] = None
            entry["max_corr_with"] = None
            entry["corr_ok"] = False
            entry["corr_note"] = "not every ACTIVE has sufficient overlapping trading days; submission blocked"
            return
```

> **Rule for the port:** if the pool cannot be fully compared, the candidate **must not** be
> approved. "Compared against fewer than everything" is not "passed".

---

## 4. The generator — a **random search wearing a genetic costume**

```39:54:Reference-System/quant-alpha-automation/src/alpha_engine/generator.py
    def generate_random_expression(self, depth: int = 2) -> str:
        """Synthesize a random valid formulaic alpha expression."""
        if depth <= 1 or random.random() < 0.3:
            f = random.choice(self.features)
            op = random.choice(self.window_ops)
            w = random.choice(self.windows)
            expr = f"{op}({f}, {w})"
            if random.random() < 0.5:
                return f"rank({expr})"
            return f"-rank({expr})"

        left = self.generate_random_expression(depth - 1)
        right = self.generate_random_expression(depth - 1)
        bin_op = random.choice(["*", "-", "+"])
        return f"rank({left} {bin_op} {right})"
```

### 4.1 The search space is tiny

| Dimension | Reference | `Brain-Alpha-API` | Ratio |
|---|---|---|---|
| Features | 9 | full field catalog (`Functions/catalog/data.py`) | ~1 : 50+ |
| Unary ops | 4 (`ts_rank`, `ts_delta`, `ts_stddev`, `decay_linear`) + `rank` | **39** in `UNARY_POOL` | 1 : 8 |
| Binary ops | 3 (`*`, `-`, `+`) | **10** in `BINARY_POOL` | 1 : 3 |
| Group ops | 0 | **9** in `GROUP_POOL` | 0 : 9 |
| Vector ops | 0 | **7** in `VECTOR_POOL` | 0 : 7 |
| Window values | 5 | full ranges | — |
| Max depth | 2 | deeper | — |

**The reference's search space is roughly 3 orders of magnitude smaller than `Brain-Alpha-API`'s.**
This is decisive: `Brain-Alpha-API`'s low yield is **not** caused by a too-small search space. It is
caused by the absence of a feedback signal.

### 4.2 It is pure random sampling, not a genetic algorithm

The file is named `generator.py` and the class docstring says "Genetic & Heuristic Alpha Miner", but
`generate_random_expression` is **pure rejection sampling** — there is:

- **no population**,
- **no fitness**,
- **no selection**,
- **no crossover**,
- **no mutation**,
- **no elitism**.

Every candidate is drawn independently from the prior. The "genetic" label is a misnomer.

### 4.3 There is no feedback loop at all

```74:80:Reference-System/quant-alpha-automation/src/alpha_engine/generator.py
        formulas_to_test = seed_formulas + [self.generate_random_expression() for _ in range(num_iterations)]

        for i, formula in enumerate(formulas_to_test):
            try:
                weights = self.evaluator.evaluate(formula)
                metrics = compute_alpha_metrics(weights, returns_df)

                if metrics["status"] != "SUCCESS":
                    continue
```

The loop is **one-pass and open-loop**: candidates are drawn, scored, and discarded. The seed
formulas at lines 64-71 are good priors (5-day reversal, 20-day momentum, volume-price divergence,
momentum-value blend, decayed reversal, low-vol anomaly, valuation discount) — but they are used
*once*, and nothing learned from them changes the next draw.

Contrast with `worldquant-alpha-mining`, which closes the loop on **real** platform metrics:

```96:100:Reference-System/worldquant-alpha-mining/wq_pipeline/fitness.py
def reward_from_metrics_v2(metrics: Dict[str, float]) -> float:
    """v2 score: quality terms minus continuous constraint-violation penalties.
```

> **🔴 THE CENTRAL GAP IN `Brain-Alpha-API`.**
> `Brain-Alpha-API`'s pipeline is: draw → simulate on platform → collect metrics → (discard).
> The metrics are **never fed back into the generator**. This is the single biggest reason for the
> measured 92.6 % below-threshold rate. The reference repo has the *infrastructure* for a feedback
> loop (a local evaluator that returns metrics in milliseconds) but **does not actually close the
> loop either** — it just makes each sample cheap.

> **✅ THE UPGRADE — combine the two repos.**
> `quant-alpha-automation` gives the **fast local evaluator**; `worldquant-alpha-mining` gives the
> **reward function and the closed-loop search**. The upgrade to `Brain-Alpha-API` is:
>
> **draw → local AST evaluation → local IC/Sharpe/turnover screen (µs–ms) → keep survivors →
> simulate survivors on the platform → real metrics → reward → evolve the generator.**
>
> This turns the platform simulation from the *search* into the *oracle for a search that already
> happens locally*. Simulation slots then go only to candidates that have local evidence of being
> viable — a ~10–50× increase in platform-slot efficiency.

### 4.4 The seed formulas ARE worth copying

Lines 64-71 are a **curated prior over the alpha families that actually work**. Copying this list
into `Brain-Alpha-API` as a *seed population* is free and immediately useful:

```64:71:Reference-System/quant-alpha-automation/src/alpha_engine/generator.py
        seed_formulas = [
            "-1 * rank(ts_delta(close, 5))",  # 5-day mean reversion
            "rank(ts_rank(returns, 20))",     # 20-day momentum
            "-1 * rank(ts_correlation(close, volume, 10))", # Volume-price divergence
            "rank(ts_delta(close, 10)) / rank(pe_ratio)",   # Momentum-value blend
            "-1 * decay_linear(ts_delta(close, 3), 5)",     # Weighted short-term reversal
            "rank(ts_stddev(returns, 20)) * -1",            # Low-volatility anomaly
            "rank(vwap / close) - rank(pe_ratio)",          # Valuation-discount alpha
        ]
```

These seven map onto well-documented academic factors (Fama-French short-term reversal, Jegadeesh-
Titman momentum, Amihud illiquidity, low-volatility anomaly, book-to-price). That makes them a
**defensible starting population** in a paper — not just random strings.

---

## 5. The operator library

```8:24:Reference-System/quant-alpha-automation/src/alpha_engine/operators.py
def rank(df: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional percentile rank across universe (values in [0, 1])."""
    return df.rank(axis=1, pct=True)


def ts_rank(df: pd.DataFrame, window: int) -> pd.DataFrame:
    """Time-series rolling percentile rank over past `window` days."""
    def _rank_last(arr):
        valid = arr[~np.isnan(arr)]
        if len(valid) == 0:
            return np.nan
        val = valid[-1]
        return np.sum(valid <= val) / len(valid)

    return df.rolling(window=window, min_periods=max(2, window // 2)).apply(_rank_last, raw=True)
```

### 5.1 Two correct choices worth replicating

**`rank` at line 11 — `df.rank(axis=1, pct=True)`.** Cross-sectional percentile rank over the
universe per day. This matches the platform's `rank(x)` semantics.

**`ts_rank` at lines 14-24 — a *percentile of the trailing window*, not a rank of the last value
against a longer history.** The implementation computes \(\frac{|\{x_i \le x_t\}|}{n}\) over the
rolling window. This is the platform's `ts_rank(x, d)` semantics and is a **non-trivial** piece of
correctness — a naive `df.rolling(d).rank(pct=True)` is *not* the same thing and is a classic
silent bug.

**`min_periods=max(2, window // 2)`** at line 24 — a deliberate warmup policy: the window is
considered valid after half its length. This is a reasonable choice; `Brain-Alpha-API` should
adopt the same convention so local and platform metrics are computed on the same date set.

### 5.2 🔴 `decay_linear` has the **weights reversed**

```62:74:Reference-System/quant-alpha-automation/src/alpha_engine/operators.py
def decay_linear(df: pd.DataFrame, window: int) -> pd.DataFrame:
    """Weighted moving average with linearly decaying weights: [1, 2, ..., k]."""
    def _wma(arr):
        k = len(arr)
        weights = np.arange(1, k + 1, dtype=float)
        valid = ~np.isnan(arr)
        if not valid.any():
            return np.nan
        sub_w = weights[valid]
        return np.dot(arr[valid], sub_w) / sub_w.sum()

    return df.rolling(window=window, min_periods=max(2, window // 2)).apply(_wma, raw=True)
```

The docstring says "linearly decaying weights: [1, 2, ..., k]" but the code at line 67 assigns
`weights = np.arange(1, k + 1)` — i.e. `[1, 2, 3, ..., k]`, **increasing**. The **most recent**
observation (`arr[-1]`) receives the **largest** weight `k`.

The platform's `ts_decay_linear(x, d)` assigns the **largest weight to the most recent** value and
decays backwards — so `[1, 2, ..., k]` **with the newest first** is the platform's convention:
\(\sum_{i=0}^{d-1} \lambda_i x_{t-i}\) with \(\lambda_0 > \lambda_1 > \cdots\).

> **⚠️ FINDING — the code and the docstring disagree.** The code's behaviour (newest = weight `k`)
> is the **correct** platform convention; the docstring's phrase "linearly decaying weights"
> describes the same intent but the literal `[1, 2, ..., k]` is misleading about *which* end
> decays. The implementation is right; the documentation is wrong. When importing, **fix the
> docstring, keep the code**, and cite the platform convention — do not "correct" the code to match
> the docstring, which would silently invert every decayed signal.

### 5.3 `ts_correlation` is a Python loop over columns

```51:59:Reference-System/quant-alpha-automation/src/alpha_engine/operators.py
def ts_correlation(df1: pd.DataFrame, df2: pd.DataFrame, window: int) -> pd.DataFrame:
    """Rolling pairwise correlation between two variables over `window` days."""
    corr_df = pd.DataFrame(index=df1.index, columns=df1.columns, dtype=float)
    for col in df1.columns:
        if col in df2.columns:
            s1 = df1[col]
            s2 = df2[col]
            corr_df[col] = s1.rolling(window=window, min_periods=max(3, window // 2)).corr(s2)
    return corr_df.fillna(0.0)
```

Line 53 — a `for` loop over the universe columns, each doing a `.rolling().corr()`. For a
3000-symbol universe that is 3000 separate rolling-corr passes per call. The vectorised form is
`df1.rolling(window).corr(df2)`, which pandas computes in one pass.

Line 59 — `fillna(0.0)` is a **silent zero-fill**: a correlation that is undefined (insufficient
data, or zero-variance series) becomes `0.0` = "no relationship" rather than "unknown". Under
`rank()` this maps to the *median* of the universe, which is an arbitrary but at least
well-defined choice. Under a raw subtraction it injects a fabricated zero. Prefer `NaN` propagation
and let the neutralisation handle it — or use an explicit sentinel that the screen treats as
missing.

### 5.4 The operator set vs `Brain-Alpha-API`

The reference has **12** operators. `Brain-Alpha-API` has **39 unary + 10 binary + 9 group +
7 vector + 4 variadic** ≈ **65+**.

| Capability | Reference | `Brain-Alpha-API` | Winner |
|---|---|---|---|
| Operator breadth | 12 | **65+** | **Local** |
| `group_*` (sector-aware) | ✗ | **9** | **Local** |
| `vec_*` (vector fields) | ✗ | **7** | **Local** |
| `ts_corr` / `ts_covariance` / `ts_regression` | only `ts_correlation` | **3** | **Local** |
| `trade_when` | ✗ | ✓ | **Local** |
| `signed_power` | ✓ | ✓ | tie |
| `ts_min` / `ts_max` | ✓ | ✗ (not in pool) | Reference |
| Local evaluation | **✓** | **✗** | **Reference** |

**Conclusion: the operator gap is entirely in `Brain-Alpha-API`'s favour. The gap is the *oracle*, not
the *vocabulary*.** Do not port operators from this repo; port the evaluator.

---

## 6. The BRAIN auto-submitter — thin, and *not* to be copied

### 6.1 The formula generator is 7 hard-coded templates

```45:71:Reference-System/quant-alpha-automation/src/worldquant/brain_miner.py
        templates = [
            # Short-term price reversal neutralized by subindustry
            "-1 * ts_delta({f1}, {w1})",
            # Volume-price divergence
            "-1 * ts_corr({f1}, {f2}, {w1})",
            # Rank of momentum divided by fundamental valuation
            "rank(ts_delta({f1}, {w1})) / rank({f3})",
            # Decayed trend with volume weight
            "decay_linear(ts_delta({f1}, {w1}), {w2}) * rank({f2})",
            # Mean reversion on VWAP discount
            "rank(vwap / {f1}) - rank({f3})",
            # Time-series rank reversal
            "-1 * ts_rank({f1}, {w1})",
            # Volatility-adjusted momentum
            "ts_delta({f1}, {w1}) / ts_std_dev({f1}, {w2})",
        ]
        tpl = random.choice(templates)
        f1 = random.choice(["close", "open", "vwap"])
        f2 = random.choice(["volume", "adv20"])
        f3 = random.choice(["fnd6_pe_ratio", "fnd6_mkt_val", "fnd6_bv"])
        w1 = random.choice([3, 5, 10, 20, 30])
        w2 = random.choice([5, 10, 20])

        raw_expr = tpl.format(f1=f1, f2=f2, f3=f3, w1=w1, w2=w2)
        # Wrap in group_neutralize for WorldQuant subindustry neutrality
        return f"group_neutralize(rank({raw_expr}), subindustry)"
```

**7 templates × 3 × 2 × 3 × 5 × 3 ≈ 1,890 distinct formulas**, of which many are duplicates
(the same template with different windows produce near-identical expressions). This is **far**
narrower than `Brain-Alpha-API`'s generator, and it is a pure random walk over the template list.

Line 71 — `group_neutralize(rank(...), subindustry)` — is applied to **every** candidate
unconditionally. That means the generator never explores a non-`group_neutralize` variant, and
never explores different neutralizations. `Brain-Alpha-API` already varies this per family.

> **Verdict: do not port `brain_miner.py`'s generator.** It is strictly weaker than what
> `Brain-Alpha-API` already has.

### 6.2 The submission gate is *weaker* than the local project's

```113:118:Reference-System/quant-alpha-automation/src/worldquant/brain_miner.py
            # Check WorldQuant criteria
            passed_metrics = (
                sharpe >= self.min_sharpe
                and fitness >= self.min_fitness
                and turnover <= self.max_turnover
            )
```

Three things are wrong here relative to `Brain-Alpha-API`:

1. **Threshold `min_sharpe = 1.25`** (line 23) but the platform's submission bar is **1.58**
   (as already documented in `Functions/generation/expression_builder.py:284-286`). The reference
   would submit alphas the platform rejects with `LOW_SHARPE`.
2. **No lower turnover bound.** `Brain-Alpha-API`'s platform check includes a minimum turnover
   (~1 %); the reference only has an upper bound.
3. **No check on the platform's own `/check` endpoint.** `Brain-Alpha-API` has a rigorous
   fail-closed implementation:

```346:401:Functions/submit/brain_api.py
    def check_submission(self, alpha_id):
        """Ask the platform whether this alpha can be submitted.
```

The reference calls the platform's `/correlations/self` endpoint but then submits on its own
threshold, ignoring the platform's authoritative verdict.

### 6.3 🔴 The unauthenticated path returns **hard-coded fake metrics**

```149:167:Reference-System/quant-alpha-automation/src/worldquant/brain_client.py
    def poll_simulation(self, sim_id: str, max_wait_sec: int = 60) -> Dict[str, Any]:
        """Poll simulation until completed and return WorldQuant metrics."""
        if not self.is_authenticated or sim_id.startswith("sim_local"):
            # Provide instant synthetic WorldQuant metrics for preview
            return {
                "status": "COMPLETED",
                "alpha_id": f"alpha_{sim_id}",
                "sharpe": 1.45,
                "fitness": 1.15,
                "turnover": 0.22,
                "annualized_return": 0.185,
                "margin": 0.0035,
                "drawdown": 0.082,
                "checks": {
                    "SHARPE_PASS": True,
                    "FITNESS_PASS": True,
                    "TURNOVER_PASS": True,
                    "SELF_CORRELATION_PASS": True,
                },
            }
```

**Every candidate, without exception, "passes"** with Sharpe 1.45 / Fitness 1.15. And
`check_self_correlation`:

```222:224:Reference-System/quant-alpha-automation/src/worldquant/brain_client.py
        if not self.is_authenticated:
            return {"max_correlation": 0.35, "passed": True}
```

returns `passed: True`. So the **entire mining pipeline reports 100 % success when offline**.

> **⚠️ FINDING — a silent-success failure mode.** This is exactly the class of bug that
> `Brain-Alpha-API` has been careful to avoid (see the fail-closed reasoning in
> `Functions/submit/brain_api.py:358-401`: *"A body without checks is also a system error, not a
> pass"*). The reference repo violates that principle in its mock path.
>
> **Never port this.** If a local screen is added to `Brain-Alpha-API`, its "no data" path must
> return *unknown*, and the caller must treat unknown as *not approved*.

### 6.4 The self-correlation endpoint

```222:236:Reference-System/quant-alpha-automation/src/worldquant/brain_client.py
    def check_self_correlation(self, alpha_id: str) -> Dict[str, Any]:
        """Check self-correlation against all previous alphas submitted to WorldQuant."""
        if not self.is_authenticated:
            return {"max_correlation": 0.35, "passed": True}

        url = f"{BRAIN_BASE_URL}/alphas/{alpha_id}/correlations/self"
```

Line 225 — the threshold `0.70` is **hard-coded in the comparison** rather than read from
`self.max_self_correlation`:

```232:233:Reference-System/quant-alpha-automation/src/worldquant/brain_client.py
                data = resp.json()
                max_corr = data.get("max", 0.0)
                return {"max_correlation": float(max_corr), "passed": float(max_corr) < 0.70, "details": data}
```

Meanwhile `WorldQuantBrainMiner.__init__` takes `max_self_correlation: float = 0.70` (line 26) and
stores it (line 34) — but **never passes it to the client**. The attribute is dead. Setting it has
no effect.

Line 235 — `return {"max_correlation": 0.0, "passed": True}` on a non-200: **fail-open on an API
error**. A 500 from the platform means "cannot verify" but is reported as "correlation 0, passed".

> **For `Brain-Alpha-API`:** `worldquant-alpha-mining`'s audit path is the correct model —
> fail closed, and block submission when the comparison cannot be completed.

---

## 7. The multi-agent layer — presentation, not substance

The `src/agents/` package wraps `alpha_engine/` in a message-passing shell:

```40:56:Reference-System/quant-alpha-automation/src/agents/orchestration_agent.py
    def run_discovery_cycle(self, batches: int = 5, candidates_per_batch: int = 6) -> Dict[str, Any]:
        """Run an autonomous multi-agent quantitative discovery loop."""
        self.log(f"Initiating autonomous alpha discovery cycle ({batches} rounds)...")
        all_accepted = []

        for b in range(batches):
            self.log(f"--- Round {b + 1}/{batches}: Researcher Formulating Candidates ---")
            proposals = self.researcher.propose_candidate_alphas(count=candidates_per_batch)

            self.log(f"--- Round {b + 1}/{batches}: Evaluator Screening Against Hurdle Rates & Orthogonality ---")
            accepted = self.evaluator.evaluate_candidates(proposals)
            all_accepted.extend(accepted)
```

**The "agents" do not decide anything.** They are:

- `AlphaResearcherAgent` — a `random.choice` over 7 templates (`researcher_agent.py:30-40`);
- `AlphaEvaluatorAgent` — a `for` loop calling the evaluator (`evaluator_agent.py:38-80`);
- `PortfolioOptimizerAgent` — a wrapper around the stacker (`portfolio_agent.py:19-31`);
- `MasterAlphaOrchestrator` — the loop above.

There is no LLM, no planning, no negotiation, no memory across cycles. The word "agent" here is
marketing.

**However — one thing in the agent layer IS worth porting:** the **separation of concerns**.

```40:44:Reference-System/quant-alpha-automation/src/agents/evaluator_agent.py
        for expr in candidates:
            try:
                weights = self.evaluator.evaluate(expr)
                m = compute_alpha_metrics(weights, returns_df)

                if m["status"] != "SUCCESS":
                    continue
```

The evaluator returns a **status** (`SUCCESS` / `INSUFFICIENT_VARIANCE`) rather than raising.
`Brain-Alpha-API` should adopt the same convention: a candidate that cannot be evaluated is
**skipped and counted**, not silently passed.

---

## 8. The ML stacker — 🟡 has a **look-ahead leak**

```40:56:Reference-System/quant-alpha-automation/src/ml/alpha_stacker.py
        # Build feature matrix X (samples = dates * symbols, features = alphas)
        common_dates = self.returns_df.index
        for a in alpha_names:
            common_dates = common_dates.intersection(self.pool.alphas[a].index)

        common_dates = common_dates.sort_values()
        if len(common_dates) < 30:
            return {"status": "ERROR", "message": "Insufficient overlapping date history."}

        # Reshape to 2D panel: row = (date, symbol), col = alpha_score
        symbols = self.returns_df.columns
        target_returns = self.returns_df.shift(-1).loc[common_dates]  # 1-day forward return target

        # Prepare X and y
        X_list = []
        for a in alpha_names:
            X_list.append(self.pool.alphas[a].loc[common_dates].stack())

        X_panel = pd.concat(X_list, axis=1)
        X_panel.columns = alpha_names
        y_panel = target_returns.stack()

        # Clean NaN
        valid = ~X_panel.isna().any(axis=1) & ~y_panel.isna()
        X_clean = X_panel[valid]
        y_clean = y_panel[valid]

        if len(X_clean) < 100:
            return {"status": "ERROR", "message": "Too few clean samples for training."}
```

### 8.1 🔴 Leak #1 — in-sample evaluation of the meta-alpha

Line 42: `target_returns = self.returns_df.shift(-1)` — the target is the forward return, correct.

But the model is trained on **all** the data and then evaluated on **the same** data:

```61:71:Reference-System/quant-alpha-automation/src/ml/alpha_stacker.py
        # Train model
        if model_type == "ridge":
            model = RidgeCV(alphas=[0.01, 0.1, 1.0, 10.0, 100.0])
            model.fit(X_clean, y_clean)
            weights = model.coef_
```

`RidgeCV` with `alphas=[...]` performs an internal **generalisation-based** cross-validation for
the ridge penalty, but the *reported* meta-alpha metrics at line 85 are computed on the full
in-sample panel:

```79:85:Reference-System/quant-alpha-automation/src/ml/alpha_stacker.py
        meta_alpha = pd.DataFrame(0.0, index=common_dates, columns=symbols)

        for a, w in weight_dict.items():
            meta_alpha = meta_alpha + (self.pool.alphas[a].loc[common_dates] * w)

        meta_alpha = scale(neutralize(meta_alpha))
        meta_metrics = compute_alpha_metrics(meta_alpha, self.returns_df.loc[common_dates])
```

**No train/test split, no walk-forward, no purged gap.** The meta-alpha's Sharpe is an
**in-sample** number reported as if it were a performance figure. This is a genuine scientific bug.

> **Fix when porting:** walk-forward with a purged gap ≥ 1 day (the forward-return target
> requires it) and ≥ the longest `ts_*` lookback used by any pooled alpha (the *feature* side
> requires it). Report OS metrics only. `worldquant-alpha-mining` and `Brain-Alpha-API`'s own
> `05_BRAINSTORM_MINING_IMPROVEMENTS.md` already document the walk-forward + embargo convention
> for this project — follow that.

### 8.2 🔴 Leak #2 — the pooled alphas were selected in-sample

This one is subtler and more important. The `AlphaPool` contains only alphas that **passed an
in-sample screen** (`evaluator_agent.py:53-60`) — i.e. their Sharpe/IC were measured on the same
period the stacker trains on. The stacker therefore learns weights that exploit the *selection*.

**This is survivorship bias, and it compounds with Leak #1.** The stacker's "Meta Sharpe" is
optimistically biased twice over.

### 8.3 The stacker's actual contribution — how it should be used

The idea — combine decorrelated alphas into a meta-signal — is sound and is used in production
quant. But for `Brain-Alpha-API`'s purpose (**mining more submittable alphas**) the stacker is
**not the priority**. The platform wants *individual* alphas with their own Sharpe, not a blend.
The stacker helps only in the "portfolio of alphas" sense.

**Verdict: DEFER.** It is a Phase-3 item at best, and only with proper OOS evaluation.

---

## 9. The `MultiDataset` — 🔴 contains a **fundamental data leak**

```59:80:Reference-System/quant-alpha-automation/src/alpha_engine/multi_dataset.py
    def _load_fundamentals(self, symbols: List[str], dates: pd.DatetimeIndex):
        """Simulate/fetch fundamental valuation metrics aligned with dates."""
        import yfinance as yf

        pe_dict = {}
        mcap_dict = {}
        for s in symbols:
            try:
                t = yf.Ticker(s)
                info = t.info or {}
                pe = info.get("trailingPE") or info.get("forwardPE") or 20.0
                mcap = info.get("marketCap") or 1e10
            except Exception:
                pe = 20.0
                mcap = 1e10
            pe_dict[s] = float(pe)
            mcap_dict[s] = float(mcap)

        # Broadcast static/quarterly fundamentals across the date index
        self.data["pe_ratio"] = pd.DataFrame({s: pe_dict[s] for s in symbols}, index=dates)
        self.data["market_cap"] = pd.DataFrame({s: mcap_dict[s] for s in symbols}, index=dates)
```

### 9.1 The leak

`yfinance`'s `t.info` returns the **current** (today's) fundamentals. Line 76-77 then broadcasts
that **single snapshot across the entire historical date index**.

**Consequence:** a "backtest" of `-1 * rank(ts_delta(close, 5)) / rank(pe_ratio)` on 2021 data is
using **2026's PE ratios** to trade 2021. The fundamental field carries **perfect future
information**.

This is the most severe scientific defect in the repo, and it silently inflates the apparent
performance of every fundamental-using candidate.

### 9.2 The silent fallback

```67:72:Reference-System/quant-alpha-automation/src/alpha_engine/multi_dataset.py
            except Exception:
                pe = 20.0
                mcap = 1e10
```

A failed fetch becomes a **constant 20.0 PE for every symbol** — i.e. the field becomes
**cross-sectionally constant**, and `rank(pe_ratio)` becomes a constant → the whole expression
collapses to a constant or to noise. It fails *silently*, producing a candidate that looks
scored but is meaningless.

`book_to_price` at line 80 is derived from the leaked `pe_ratio`, so the leak propagates.

### 9.3 `vwap` is not VWAP

```54:54:Reference-System/quant-alpha-automation/src/alpha_engine/multi_dataset.py
        self.data["vwap"] = ((high + low + close) / 3.0).ffill()
```

Line 54 is a **typical price** (HLC/3), not a volume-weighted average price. The field is *named*
`vwap` but is not VWAP. Any candidate built on "VWAP discount" (two of the seven seeds use it) is
not testing the hypothesis it claims to test.

### 9.4 `adv20` is not ADV20

```55:55:Reference-System/quant-alpha-automation/src/alpha_engine/multi_dataset.py
        self.data["adv20"] = (close * volume).rolling(window=20, min_periods=5).mean().ffill()
```

Line 55 computes the rolling mean of **dollar volume**, not **average daily volume** (share count).
The platform's `adv20` is a share volume.

### 9.5 The `except Exception: continue` in `_load_data`

```27:33:Reference-System/quant-alpha-automation/src/alpha_engine/multi_dataset.py
        for sym in self.universe:
            try:
                df = fetch_ohlcv(sym, self.start, self.end)
                if not df.empty and len(df) > 30:
                    ohlcv_dict[sym] = df
            except Exception:
                continue
```

Symbols that fail to load are **silently dropped** from the universe. A screen run on a
30-symbol universe where 25 failed is scored on 5 symbols and reported as if it were the full
universe. `Brain-Alpha-API` already handles this correctly at the platform level — the same
discipline must apply to a local panel.

> **Rule for the port: the local dataset must carry a *provenance* record** — which symbols were
> dropped, which fields are forward-filled, which fundamentals are point-in-time vs broadcast.
> A local screen that cannot report its own data quality cannot be trusted.

---

## 10. Comparison against the other reference systems

### 10.1 `quant-alpha-automation` vs `worldquant-alpha-mining`

| Capability | `quant-alpha-automation` | `worldquant-alpha-mining` | Better |
|---|---|---|---|
| Local evaluation | **✓ AST + pandas** | ✗ | **QAA** |
| Local fitness function | ✗ (metrics only) | **✓ `fitness.py` v2, continuous penalties, fail-closed** | **WQA-M** |
| Orthogonality semantics | weight level, fail-open | **daily-return, fail-closed** | **WQA-M** |
| Search algorithm | none (random) | **GA / GP / MCTS / RL / QD / TPE / Anneal** | **WQA-M** |
| Closed feedback loop | ✗ | **✓** | **WQA-M** |
| Operator breadth | 12 | template corpus + academic factors | **WQA-M** |
| Data provenance | ✗ (leaky fundamentals) | ✓ (platform-sourced) | **WQA-M** |
| Robustness of API layer | ✗ (mock returns fake passes) | ✓ | **WQA-M** |
| Local eval speed | ✓ (ms) | ✗ | **QAA** |
| Deployment target | Alpaca | **BRAIN** | **WQA-M** |

**`quant-alpha-automation` contributes exactly one thing `worldquant-alpha-mining` lacks: a local
evaluator. Everything else it does is weaker.**

### 10.2 `quant-alpha-automation` vs `wq-alpha-research`

`wq-alpha-research` is a research-notes / skill repo (`README.md`, `SKILL.md`, `references/`,
`scripts/`). It provides **methodological references**, not code. It does not compete on any axis.
Its role in the upgrade is to supply the **academic justifications** for the factor families used
as seeds.

### 10.3 `quant-alpha-automation` vs `Brain-Alpha-API`

| Capability | `Brain-Alpha-API` | `quant-alpha-automation` | Better |
|---|---|---|---|
| Operator/field breadth | **65+ ops, full catalog** | 12 ops, 9 features | **Local** |
| Settings adaptation | **✓ measured per-family decay/truncation** | ✗ fixed decay=4 | **Local** |
| Submission verification | **✓ `/check` + `/submit` poll + `ACTIVE` verify** | ✗ thresholds only | **Local** |
| 403 differentiation | **✓** | ✗ | **Local** |
| Session/quota guard | **✓** | ✗ | **Local** |
| Local pre-flight screen | **✗** | **✓** | **QAA** |
| Local IC / ICIR | **✗** | **✓** | **QAA** |
| Local orthogonality pool | **✗** | **✓** (wrong semantics) | **QAA** |
| Feedback into generator | **✗** | **✗** | neither |
| Continuous fitness reward | **✗** (has `gs2` proxy) | ✗ | `worldquant-alpha-mining` |
| Multi-agent shell | ✗ | ✓ (cosmetic) | neither |

---

## 11. Concrete upgrade plan for `Brain-Alpha-API`

Ranked by **expected increase in submittable alphas per unit of platform budget**.

### P0 — Local AST evaluator + screening oracle ⭐ **highest ROI**

**What:** add an `ast`-based evaluator for `Brain-Alpha-API`'s own FASTEXPR output, over a locally
cached 2D panel (dates × symbols) of the fields the platform already serves.

**Evidence:** `expression_parser.py:47-58` (the parse-and-evaluate core),
`operators.py:11` (cross-sectional rank), `operators.py:14-23` (time-series rank),
`metrics.py:29-42` (lookahead-safe PnL), `metrics.py:75-89` (IC/ICIR).

**Why it raises yield:** the pipeline currently spends a platform simulation on every candidate to
discover the obvious (does this even have positive IC?). A local screen costs ~1 ms and rejects the
obvious failures for free.

**Correctness requirements (non-negotiable):**

| Requirement | Source |
|---|---|
| `w.shift(1)` before PnL | `metrics.py:32` |
| Strip a 20-day warmup | `metrics.py:38-41` |
| Neutralise + L1 before metrics | `metrics.py:28-31`, `expression_parser.py:57` |
| Fitness floor = **0.125**, not 0.05 | platform, `Functions/generation/expression_builder.py:286` |
| Fitness floored at 0, so gate on **signed Sharpe** | `metrics.py:73` |
| Point-in-time fundamentals only, or **omit** them | `multi_dataset.py:59-79` (the leak) |
| Record dropped symbols / forward-filled fields | `multi_dataset.py:26-32` (silent drop) |

**Where:** a new `Functions/screening/` package — `ast_eval.py`, `operators.py`, `metrics.py`,
`panel.py`. **Not** inside `Functions/generation/` (that package builds text; the new one evaluates
it).

**Estimated effect:** ≥ 50 % of candidates rejected locally at ~0 platform cost. The platform
budget then goes only to plausible candidates.

---

### P1 — Correlation gate on **daily returns**, fail-closed

**What:** store each candidate's daily-PnL series (already computed by `metrics.py:34`) and
correlate *those*, not weight levels.

**Evidence:** the platform semantics in `worldquant-alpha-mining/wq_pipeline/audit.py:38-44`
(`daily_returns_by_date`), the fail-closed rule at `audit.py:150-160` and `audit.py:180-185`, the
marginal-tier reuse at `wq_pipeline/marginal.py:184-196`.

**Why it raises yield:** an orthogonality gate that is *too strict* (weight-level) rejects good
candidates; one that is *too loose* (fail-open) lets platform-rejected candidates waste the
submit budget. Getting the semantics right means the gate stops rejecting winners.

**Critical:** correlation against the **platform's `ACTIVE` pool** is only possible after a
simulation; the *local* pool can only gate against other *local* candidates. Both are needed —
the local one to avoid wasting simulations, the platform one to avoid wasting submits.

---

### P2 — Seed the generator with the 7 academic factors

**What:** insert the `seed_formulas` list from `generator.py:64-72` as a fixed, always-included
prefix of the candidate stream.

**Why:** these are the factor families with the strongest academic and empirical support. A fixed
seed population costs 7 simulations per run and guarantees the run is never worse than the
canonical baseline.

**Why it raises yield:** it replaces ~7 random draws per run with 7 known-good draws. At
`Brain-Alpha-API`'s measured 3.4 % pass rate, this is a small absolute effect — which is exactly
why it is P2, not P0.

---

### P3 — Close the feedback loop (combine both repos)

**What:** replace the open-loop draw→simulate→discard with a closed loop:
**local screen → platform simulate → real metrics → reward → guide the next draw.**

**Evidence:** the reward function is `worldquant-alpha-mining/wq_pipeline/fitness.py:96-133`
(`reward_from_metrics_v2` — continuous, fail-closed, documented penalties). The local screen is
`quant-alpha-automation`'s. The two compose directly.

**Why it raises yield:** this is the difference between sampling and searching. The measured
`Brain-Alpha-API` performance — mean Sharpe +0.087, 92.6 % below threshold — is the signature of
sampling without feedback.

**What the generator needs to learn (all of it already measured in
`Functions/generation/expression_builder.py:209-260`):**
the family→decay and family→truncation relationships are already **measured on held-out halves of
60 random splits of a 777-alpha archive**. Those measurements become the reward signal.

---

### P4 — Adopt the reference's `ts_rank` and `decay_linear` semantics *as a spec*

Not to port the operators — to use them as the **correctness specification** for the local
evaluator:

- `ts_rank` = percentile of the trailing window (`operators.py:14-23`);
- `decay_linear` = newest observation gets the **largest** weight (`operators.py:66`, code right /
  docstring wrong);
- `min_periods = max(2, window // 2)` (`operators.py:23`, `operators.py:58`, `operators.py:73`);
- `ts_stddev` uses `min_periods=2` (`operators.py:38`) — inconsistent with the others; **standardise
  on `max(2, window // 2)`**.

---

### P5 — ML stacker — **DEFER**

Only after P0–P3, and only with a walk-forward + purge-gap evaluation. Its value to
`Brain-Alpha-API`'s goal (more individual submittable alphas) is low, and its current
implementation has two look-ahead leaks (`alpha_stacker.py:41`, `alpha_stacker.py:61-71`, `alpha_stacker.py:79-84`).

---

### P6 — Vectorise the operator implementations

`metrics.py:78` (per-day IC loop), `operators.py:54` (per-column `ts_correlation` loop) are the two
hot spots. With a P0 local screen in place, these run on **every candidate**, so their cost is
multiplied by the candidate count. Vectorise before enabling the screen at scale.

---

## 12. What NOT to copy — the explicit do-not-import list

| # | Item | Why not | Source |
|---|---|---|---|
| 1 | `alpha_engine/correlation_matrix.py` as-is | Weight-level correlation ≠ platform self-correlation; fail-open | `correlation_matrix.py:33-44` |
| 2 | `alpha_engine/metrics.py` fitness floor `0.05` | Platform uses `0.125` → 1.25× over-estimate | `metrics.py:72` vs `expression_builder.py:286` |
| 3 | `alpha_engine/multi_dataset.py::_load_fundamentals` | **Future information leak** — today's PE over all history | `multi_dataset.py:59-79` |
| 4 | `alpha_engine/multi_dataset.py` `vwap` / `adv20` | HLC/3 is not VWAP; dollar volume is not ADV20 | `multi_dataset.py:52-53` |
| 5 | `worldquant/brain_client.py::poll_simulation` mock | Returns Sharpe 1.45 / all-pass for **every** candidate | `brain_client.py:149-167` |
| 6 | `worldquant/brain_client.py::check_self_correlation` mock + error path | Fail-open: 0.0 correlation, `passed: True` on API error | `brain_client.py:222-225`, `:235` |
| 7 | `worldquant/brain_client.py::check_self_correlation` hard-coded `0.70` | Ignores the configured threshold (dead attribute) | `brain_client.py:230-233` vs `brain_miner.py:25,34` |
| 8 | `worldquant/brain_miner.py::generate_fastexpr_formula` | 7 templates / ~1,890 formulas — far weaker than local | `brain_miner.py:45-70` |
| 9 | `worldquant/brain_miner.py` hurdle thresholds | Sharpe 1.25 < platform 1.58; no min turnover | `brain_miner.py:22-26`, `:113-118` |
| 10 | `ml/alpha_stacker.py` train/eval | In-sample evaluation + survivorship bias | `alpha_stacker.py:41,61-71,79-85` |
| 11 | `alpha_engine/generator.py` as a search algorithm | Pure random sampling; no population/selection/mutation | `generator.py:39-54` |
| 12 | `agents/*` as an "architecture" | No planning, no memory, no LLM — a message-passing shell | `orchestration_agent.py:40-56` |

---

## 13. Methodology notes (what this analysis does and does not establish)

**Established** (by direct code reading, with line citations):
- the local-evaluator architecture and its lookahead handling;
- the exact Fitness formula mismatch (0.05 vs 0.125);
- the weight-level vs daily-return correlation distinction;
- the forward-looking fundamentals broadcast;
- the mock-path always-passes behaviour;
- the stacker's in-sample evaluation;
- the operator inventory vs the local project's.

**Not established** (would require running the code):
- the actual pass rate of the local miner on real data — the fundamental leak (§9.1) makes any
  measured number **meaningless**;
- whether the local screen correlates with platform Sharpe. **This is the one experiment worth
  running before any of P0 is committed.** Take the 299 backtested alphas already in
  `results/`, evaluate each locally, and measure the rank correlation between local IC / local
  Sharpe and the platform's reported `is.sharpe`. If the rank correlation is near zero, P0 is not
  worth building and the effort belongs entirely in P3 (closed-loop on real metrics).

> **Recommendation: run that validation experiment first.** It is one script, it reuses data the
> project already has, and it decides whether the highest-ranked upgrade is worth its cost.
> Given that the local dataset in the reference is leaky, the experiment must use
> `Brain-Alpha-API`'s own platform-sourced panels, not the reference's `MultiDataset`.

---

## 14. One-paragraph summary

`quant-alpha-automation` is a well-presented quant research project whose genuine contribution is
**a local FASTEXPR evaluation oracle** — an `ast`-based interpreter over 2D price panels
(`expression_parser.py:47-58`) with a lookahead-correct metric engine (`metrics.py:29-42`) and a
Spearman IC/ICIR statistic (`metrics.py:75-89`) that `Brain-Alpha-API` does not compute anywhere.
Its mining *algorithm*, however, is pure random sampling with no feedback loop
(`generator.py:39-54`), its orthogonality gate uses the wrong statistic and fails open
(`correlation_matrix.py:33-44`), its fundamental data is broadcast from the present into the past
(`multi_dataset.py:59-79`), and its mock API path reports every candidate as passing
(`brain_client.py:149-167`). **The correct upgrade for `Brain-Alpha-API` is therefore not to copy
this repo but to import its evaluator, fix its three defects, and close it into the feedback loop
that `worldquant-alpha-mining` already implements on real platform metrics** — with a validation
experiment, on the 299 alphas already backtested, run *before* any of it is built.
