"""The transition cache of the operator chain: second-order Markov moments.

`weights.csv` learns WHICH FIELDS a draw should read; this cache learns HOW
an expression is written, in the order the operators appear. It is the OTHER
half of the same arrangement: the ledger is the record, this file is a small
derived snapshot the draw reads.

One operator is described by a three-part state:

    (role, semantics, horizon_bucket)

`role` is the structural position of the call (`VEC_REDUCE`, `LEAF_WRAP`,
`JOIN`, `POST_WRAP`); `semantics` is the question it asks (the unary
subfamily of `expression_builder.py`, or a semantic family for BINARY,
GROUP, VECTOR and VARIADIC); `horizon_bucket` is the 0..4 index of the
window in `HORIZON_BUCKETS`, or "" when the operator carries no window.

The cache holds the RAW moments `(n, mean_reward, mean_reward2)` of the
reward that followed each triple `(prev_state, state, next_state)` inside a
`(region, delay)` cell, plus the threshold `r` of the scale the rewards were
measured against. The reward is `Functions.evolve.scoring.reward_of` and the
threshold is `threshold_of` — the SAME numbers `WeightCache` reads, with no
baseline and no normalisation of its own. `r` is stored with the row so a row
says on its own which scale it lives on; it is NOT part of the key and is
NOT read when a probability is computed.

The draw runs `regular` with recipes off and collects the chain of every
measured `uniform` alpha; `theme` and `theme-regular` read it when picking
an operator outside a recipe. `spa-regular` never reads or writes it.
"""

import csv
import math
import os
from datetime import datetime
from pathlib import Path

from Functions import constants as const
from Functions.evolve.weight_cache import DRAW_FLOOR

# The columns of the file. The two path columns open the cell, the three
# state columns hold the second-order transition, and the moments are the
# same raw numbers `weights.csv` keeps.
COLUMNS = (
    "region", "delay",
    "prev_state", "state", "next_state",
    "n", "mean_reward", "mean_reward2",
    "updated_at", "r",
)

# The minimum observations of an order-2 cell before the draw uses it;
# below it the draw falls back to order 1, and then to a uniform pick.
MIN_ORDER_SAMPLES = 3


def cache_path():
    """The file the transition cache lives in."""
    return const.OPERATOR_TRANSITION_CACHE_PATH


def encode_state(state) -> str:
    """The CSV representation of a three-part operator state."""
    return "|".join("" if part is None else str(part) for part in state)


class OperatorTransitionCache:
    """Second-order operator transitions learned from uniform `regular` alphas.

    Built once in the parent process and handed to the workers, like
    `WeightCache`: the workers never read or write the file themselves.
    """

    def __init__(self, path=None):
        self.path = Path(path) if path is not None else cache_path()
        # (region, delay, prev_state, state, next_state)
        #   -> (n, mean_reward, mean_reward2, r)
        self.rows: dict[tuple[str, str, str, str, str], tuple[int, float, float, float]] = {}

    def load(self):
        """Read the file, if it is there. A missing file is a neutral prior."""
        if not self.path.exists():
            return self
        with self.path.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                key = (str(row.get("region") or ""), str(row.get("delay") or ""),
                       row.get("prev_state") or "", row.get("state") or "",
                       row.get("next_state") or "")
                try:
                    n = int(row.get("n") or 0)
                    mean_reward = float(row.get("mean_reward") or 0.0)
                    mean_reward2 = float(row.get("mean_reward2") or 0.0)
                    r = float(row.get("r") or 0.0)
                except ValueError:
                    continue
                if n > 0:
                    self.rows[key] = (n, mean_reward, mean_reward2, r)
        return self

    def stats(self, key) -> tuple[int, float, float, float]:
        """The (n, mean reward, mean of squared rewards, r) of one triple."""
        return self.rows.get(tuple(key), (0, 0.0, 0.0, 0.0))

    def posterior(self, key) -> tuple[float, float] | None:
        """The (mean, variance of the mean) of one triple, or None if unseen."""
        n, mean, mean2, _ = self.stats(key)
        if n <= 0:
            return None
        if n <= 1:
            return (mean, 0.0)
        variance = max(n * mean2 - n * mean * mean, 0.0)
        return (mean, variance / n)

    def observe(self, key, reward, r=0.0):
        """Add one observation to one triple, with the incremental means."""
        key = tuple(key)
        n, mean, mean2, _ = self.rows.get(key, (0, 0.0, 0.0, 0.0))
        n += 1
        mean += (reward - mean) / n
        mean2 += (reward * reward - mean2) / n
        self.rows[key] = (n, mean, mean2, r)

    def observe_chain(self, chain, reward, r=0.0, region=None, delay=None):
        """Add ONE vote per distinct second-order triple of one alpha.

        `chain` is the list of encoded operator states of one alpha, starting
        with `START_STATE`. An alpha is one measurement, so a triple that
        occurs more than once in its tree gets one vote, matching the
        one-vote-per-group rule of `WeightCache.observe_alpha`.
        """
        if not chain or len(chain) < 3 or reward is None:
            return
        cell = (str(region or ""), str(delay or ""))
        keys = set()
        for index in range(2, len(chain)):
            keys.add(cell + (chain[index - 2], chain[index - 1], chain[index]))
        for key in sorted(keys):
            self.observe(key, reward, r)

    def probabilities(self, context, candidates, rng) -> dict[str, float]:
        """Thompson draw probabilities of the candidates, with `DRAW_FLOOR`."""
        if not candidates:
            return {}
        region, delay = str(context[0] or ""), str(context[1] or "")
        prev, current = encode_state(context[2]), encode_state(context[3])
        values = {}
        for candidate in candidates:
            posterior = self.posterior(
                (region, delay, prev, current, encode_state(candidate)))
            if posterior is None:
                values[candidate] = 0.0
                continue
            mean, variance = posterior
            values[candidate] = float(rng.normal(mean, math.sqrt(max(variance, 0.0))))
        largest = max(values.values())
        weights = {
            candidate: DRAW_FLOOR + math.exp(value - largest)
            for candidate, value in values.items()
        }
        total = sum(weights.values())
        return {candidate: weight / total for candidate, weight in weights.items()}

    def pick(self, context, candidates, rng):
        """Pick one next state by Thompson sampling, with adaptive order.

        `context` is `(region, delay, prev_state, state)` and `candidates` are
        encoded next states. Order 2 is used when EVERY candidate has at
        least `MIN_ORDER_SAMPLES` observations in its `(prev, state, next)`
        cell; otherwise order 1 (the current state alone); otherwise a
        uniform pick. An empty or unseen cache therefore changes nothing.
        """
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]
        region, delay = str(context[0] or ""), str(context[1] or "")
        prev, current = encode_state(context[2]), encode_state(context[3])
        order2 = all(
            self.stats((region, delay, prev, current, encode_state(c)))[0] >= MIN_ORDER_SAMPLES
            for c in candidates
        )
        order1 = all(
            self._order1_count(region, delay, current, encode_state(c)) >= MIN_ORDER_SAMPLES
            for c in candidates
        )
        if order2:
            probabilities = self.probabilities(context, candidates, rng)
        elif order1:
            probabilities = self._order1_probabilities(
                (region, delay, current), candidates, rng
            )
        else:
            return candidates[int(rng.integers(0, len(candidates)))]
        names = sorted(probabilities)
        point = float(rng.random()) * sum(probabilities[name] for name in names)
        cumulative = 0.0
        for name in names:
            cumulative += probabilities[name]
            if point <= cumulative:
                return name
        return names[-1]

    def _order1_count(self, region, delay, current, candidate):
        """Observations of `(current -> candidate)` across all prev states."""
        return sum(
            n for n, _, _, _ in self._order1_rows(
                self.rows, region, delay, current, candidate)
        )

    @staticmethod
    def _order1_rows(rows, region, delay, current, candidate):
        """The order-2 cells that make up one `(current -> candidate)` cell."""
        return [
            (n, mean, mean2, row_r)
            for (r, d, _, prev, _next), (n, mean, mean2, row_r) in rows.items()
            if (r, d, prev, _next) == (region, delay, current, candidate)
        ]

    def _order1_probabilities(self, cell, candidates, rng):
        """Thompson probabilities over the pooled order-1 cells."""
        region, delay, current = cell
        pooled = {}
        for (r, d, _, prev, _next), cell_row in self.rows.items():
            if (r, d, prev) != (region, delay, current):
                continue
            key = (r, d, current, current, _next)
            a, am, am2, ar = pooled.get(key, (0, 0.0, 0.0, 0.0))
            n, mean, mean2, row_r = cell_row
            pooled[key] = (a + n, (a * am + n * mean) / (a + n),
                           (a * am2 + n * mean2) / (a + n), ar or row_r)
        saved = self.rows
        self.rows = {**saved, **pooled}
        try:
            return self.probabilities((region, delay, current, current), candidates, rng)
        finally:
            self.rows = saved

    def write(self, now=None):
        """Write the whole file, atomically."""
        stamp = now if now is not None else datetime.now(const.TZ)
        updated_at = stamp.isoformat(timespec="seconds")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        with temporary.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(COLUMNS))
            writer.writeheader()
            for (region, delay, prev, state, next_state), (n, mean, mean2, r) in sorted(
                    self.rows.items()):
                writer.writerow({
                    "region": region,
                    "delay": delay,
                    "prev_state": prev,
                    "state": state,
                    "next_state": next_state,
                    "n": str(n),
                    "mean_reward": repr(float(mean)),
                    "mean_reward2": repr(float(mean2)),
                    "updated_at": updated_at,
                    "r": repr(float(r)),
                })
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(self.path)
        return self.path

    def size(self):
        """The number of rows the file holds."""
        return len(self.rows)

    def rebuild_from_ledger(self, rows=None):
        """Fill the cache from the operator ledger, the way a live run fills it.

        Only `uniform` alphas of `regular` that carry an `operator_chain`
        teach anything, and only when `reward_of` has a reward: the same
        gate as `WeightCache.rebuild_from_ledger`. `rows` may be passed by a
        test; otherwise the operator ledger of all months is read.
        """
        from Functions.evolve.scoring import read_ledger_rows, reward_of, threshold_of

        self.rows = {}
        if rows is None:
            rows = read_ledger_rows(prefix=const.OPERATORS_LEDGER_PREFIX)
        for row in rows:
            if row.get("arm") != "uniform" or row.get("mode") != "regular":
                continue
            chain = row.get("operator_chain")
            if not chain:
                continue
            reward = reward_of(row)
            if reward is None:
                continue
            self.observe_chain(chain, reward, threshold_of(row),
                               row.get("region"), row.get("delay"))
        return self
