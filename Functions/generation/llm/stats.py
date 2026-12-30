"""Counting what the readable/description LLM path did, per run.

One `LlmStats` per worker process: the counters are incremented where the
calls happen (in the worker) and merged into the parent's totals when the
alpha comes back. So a run's summary is the sum over its workers, not a
per-alpha log.

Two levels are kept apart on purpose:

- alpha-level counters say what happened to an alpha, and each alpha is
  counted ONCE per counter however many times it fell back (`alphas`,
  `deterministic_fallbacks`, `original_fallbacks`, `parser_rejections`);
- request-level counters say what happened to one call to the model
  (`requests`, `responses`, `timeouts`, `transport_failures`,
  `invalid_outputs`, `invalid_aliases`, `verifier_rejections`,
  `skipped_by_deadline`, `plan_fallbacks`). They count EVENTS: one alpha can
  fall back twice, and both are counted.

An alpha makes at most one request in production, but the two levels are
still never the same number and must not be added together: a request that
fails counts under its reason, while the alpha it belonged to counts once as
an alpha and once as a fallback.

A request is counted as ATTEMPTED when it is about to be sent, so a call
that hangs until its timeout is still counted. A request is counted as a
RESPONSE only when the model answered; the failures are counted under their
own reason, so `requests == responses + failures` holds per category.
"""

import threading

# The counters, in the order the summary prints them.
ALPHA_COUNTERS = (
    "alphas",
    "deterministic_fallbacks",
    "original_fallbacks",
    "parser_rejections",
)

REQUEST_COUNTERS = (
    "requests",
    "responses",
    "timeouts",
    "transport_failures",
    "invalid_outputs",
    "invalid_aliases",
    "verifier_rejections",
    "skipped_by_deadline",
    "plan_fallbacks",
    "cpu_fallbacks",
)


class LlmStats:
    """The counters of one worker process."""

    def __init__(self):
        self._lock = threading.Lock()
        self.counts: dict[str, int] = dict.fromkeys(ALPHA_COUNTERS + REQUEST_COUNTERS, 0)

    def add(self, reason=None, **increments):
        """Add `increments` to the counters, and one to `reason` when given.

        `reason` is a request-level failure name (`timeouts`,
        `transport_failures`, `invalid_outputs`, `skipped_by_deadline`).
        """
        with self._lock:
            for name, value in increments.items():
                self.counts[name] = self.counts.get(name, 0) + value
            if reason is not None:
                self.counts[reason] = self.counts.get(reason, 0) + 1

    def count_once(self, reason):
        """Count an alpha-level fallback once per alpha, not once per event.

        `add(reason=...)` counts events; this counts alphas. An alpha that
        falls back twice (a rejected alias plan, then a rejected deterministic
        one) is one alpha that fell back, so the alpha-level counter moves
        once, while the request-level counter keeps both events.
        """
        with self._lock:
            if self.counts.get(reason):
                return False
            self.counts[reason] = 1
            return True

    def snapshot(self):
        """A copy of the counters, safe to send to another process."""
        with self._lock:
            return dict(self.counts)

    def merge(self, other):
        """Add the counters of another snapshot (or another `LlmStats`)."""
        values = other.snapshot() if isinstance(other, LlmStats) else (other or {})
        with self._lock:
            for name, value in values.items():
                self.counts[name] = self.counts.get(name, 0) + value

    def summary(self):
        """One bounded line: the alpha-level counters, then the request-level ones."""
        with self._lock:
            counts = dict(self.counts)
        alpha = " ".join(f"{name}={counts.get(name, 0)}" for name in ALPHA_COUNTERS)
        requests = " ".join(f"{name}={counts.get(name, 0)}" for name in REQUEST_COUNTERS)
        return f"alphas: {alpha} | requests: {requests}"
