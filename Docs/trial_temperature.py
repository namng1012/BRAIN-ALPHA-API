"""Sweep the temperature over 50 values with 5 seeds, on the same pairs.

The temperature only moves the prose: the readable form is checked on the AST
(a rewrite that is not the original expression raises), and the description
falls back to the deterministic text part by part. So the sweep scores what
the model can actually change:

  fallback   how many builds had to fall back to the deterministic text;
  repeat     the share of repeated 5-word runs inside one text (a loop);
  length     characters per part, against the limits of the builder;
  similar    Jaccard of the 5-word runs against the same pair at 0.3.

FAIRNESS: the five pairs are drawn ONCE, from fixed seeds, and every
temperature runs on those same five pairs with the same template. The only
thing that differs between two temperatures is the temperature itself.

Cost: 50 temperatures x 5 seeds x 2 model calls. Each build is one readable
form and one description, so the whole sweep is 250 builds.
"""

import random
import statistics

import numpy as np

from Functions.catalog.operator_table import OperatorTable
from Functions.generation.llm.models import local_llm
from Functions.generation.secondary import SecondaryExpressionBuilder
from Functions.submit.spa_store import SpaStore

SCOPE = {"region": "ASI", "delay": 1, "universe": "MINVOL1M"}

# 50 values in [0.3, 0.7], inclusive at both ends.
TEMPERATURES = tuple(round(0.3 + i * (0.4 / 49), 4) for i in range(50))

# The seeds of the PAIR draw: one pair per seed, shared by every temperature.
SEEDS = (11, 23, 37, 58, 71)

TEMPLATE = "T1_A"

# The temperature the "similar" column compares against.
ANCHOR = 0.3


def _runs(text, width=5):
    words = text.lower().split()
    return {tuple(words[i:i + width]) for i in range(len(words) - width + 1)}


def _repeat_share(text, width=5):
    words = text.lower().split()
    runs = [tuple(words[i:i + width]) for i in range(len(words) - width + 1)]
    return 0.0 if not runs else 1 - len(set(runs)) / len(runs)


def _similarity(left, right):
    a, b = _runs(left), _runs(right)
    return 0.0 if not a or not b else len(a & b) / len(a | b)


store = SpaStore()
rows = store.read(SCOPE)
store.close()
operators = OperatorTable.load()
builder = SecondaryExpressionBuilder(SCOPE, operators, None)

# One pair per seed, drawn once and reused at every temperature.
pairs = {}
for seed in SEEDS:
    random.seed(seed)
    pairs[seed] = builder._pair(rows)
print(f"scope {SCOPE}  rows {len(rows)}  template {TEMPLATE}")
print("pairs: " + "  ".join(f"seed {s} -> {p}" for s, p in pairs.items()))
print()

# results[temperature][seed] = the metrics of one build. The sweep is long, so
# every temperature is written to a checkpoint as soon as it is done and read
# back on the next start: a sweep that was cut in half continues from there.
import json
import os

CHECKPOINT = "/tmp/temp_sweep.json"
results = {}
if os.path.exists(CHECKPOINT):
    with open(CHECKPOINT, encoding="utf-8") as handle:
        results = {float(k): {int(s): v for s, v in per_seed.items()}
                   for k, per_seed in json.load(handle).items()}
    print(f"resuming: {len(results)} temperatures already done")

for temperature in TEMPERATURES:
    if temperature in results:
        continue
    builder.llm = local_llm(temperature=temperature)
    per_seed = {}
    for seed in SEEDS:
        i, j = pairs[seed]
        # build() draws its own pair, so the pair is forced by handing it the
        # two rows in that order: the index travels in `sources`.
        rows_here = [rows[i], rows[j]]
        profile = builder.build(rows_here, template=TEMPLATE)
        per_seed[seed] = {
            "description": profile["description"],
            "readable": profile["readable_expression"],
            "fallback": "LLM unavailable or invalid" in profile["readable_expression"],
        }
    results[temperature] = per_seed
    with open(CHECKPOINT, "w", encoding="utf-8") as handle:
        json.dump({str(k): v for k, v in results.items()}, handle)
    print(f"done {temperature:.4f}", flush=True)

print()
header = (f"{'temp':>6} {'fallback':>8} {'repeat':>7} {'+-':>6} "
          f"{'len desc':>8} {'len read':>8} {'similar':>7}")
print(header)
summary = []
for temperature in TEMPERATURES:
    per_seed = results[temperature]
    repeats = [_repeat_share(v["description"]) for v in per_seed.values()]
    sims = [_similarity(v["description"],
                        results[ANCHOR][seed]["description"])
            for seed, v in per_seed.items() if temperature != ANCHOR]
    fallbacks = sum(1 for v in per_seed.values() if v["fallback"])
    row = (
        temperature,
        fallbacks,
        statistics.mean(repeats),
        statistics.stdev(repeats) if len(repeats) > 1 else 0.0,
        statistics.mean(len(v["description"]) for v in per_seed.values()),
        statistics.mean(len(v["readable"]) for v in per_seed.values()),
        statistics.mean(sims) if sims else 1.0,
    )
    summary.append(row)
    print(f"{row[0]:>6.4f} {row[1]:>5}/5 {row[2]:>7.3f} {row[3]:>6.3f} "
          f"{row[4]:>8.0f} {row[5]:>8.0f} {row[6]:>7.3f}")

# A trend over the sweep, with no scipy: the slope of repeat and length
# against the temperature, and its share of the variance it explains.
temps = np.array([r[0] for r in summary])
for name, index in (("repeat", 2), ("len desc", 4), ("len read", 5)):
    values = np.array([r[index] for r in summary])
    slope, intercept = np.polyfit(temps, values, 1)
    predicted = slope * temps + intercept
    r2 = 1 - ((values - predicted) ** 2).sum() / ((values - values.mean()) ** 2).sum()
    print(f"\ntrend {name:8}: slope {slope:+.3f} per 0.1  R^2 {r2:.3f}")
