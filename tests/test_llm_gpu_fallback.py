"""GPU is preferred, never required: CPU fallback for every inference path.

Nousable GPU at client build time -> `num_gpu=0`. A request that fails
*because of* the GPU -> retried once on a CPU copy. Any other failure
(transport, timeout, invalid output) is never retried on the CPU.
"""

from types import SimpleNamespace

import pytest

from Functions.generation.llm import models
from Functions.generation.llm.builder import ReadableAlphaBuilder
from Functions.generation.llm.stats import LlmStats

COMPLEX = (
    "add(ts_rank(divide(close, open), 20), "
    "multiply(group_zscore(ts_mean(volume, 10), sector), ts_corr(returns, vwap, 60)))"
)
PROFILE = {
    "data": {
        "fields": [
            {"fieldid": "close", "field_description": "The closing price."},
            {"fieldid": "open", "field_description": "The opening price."},
            {"fieldid": "volume", "field_description": "Shares traded."},
            {"fieldid": "sector", "field_description": "The sector."},
            {"fieldid": "returns", "field_description": "The period return."},
            {"fieldid": "vwap", "field_description": "Volume weighted average price."},
        ]
    },
    "levels": {},
}
OPERATORS = [
    {"name": "ts_rank", "description": "Ranks over time."},
    {"name": "group_zscore", "description": "Z-score within a group."},
    {"name": "ts_corr", "description": "Correlation over a window."},
    {"name": "ts_mean", "description": "Mean over a window."},
    {"name": "multiply", "description": "Multiplies inputs."},
    {"name": "divide", "description": "Divides inputs."},
    {"name": "add", "description": "Adds inputs."},
]


class _Chain:
    def __init__(self, llm, schema):
        self.llm = llm
        self.schema = schema

    def invoke(self, messages):
        self.llm.calls += 1
        if self.llm.error is not None:
            raise self.llm.error
        parsed = self.schema()
        raw = SimpleNamespace(
            content=parsed.model_dump_json(),
            response_metadata={"done": True, "done_reason": "stop"},
        )
        return {"parsed": parsed, "raw": raw, "parsing_error": None}


class FakeLlm:
    """Planner stand-in: fails like a GPU client, answers like a CPU one."""

    def __init__(self, error=None, num_gpu=None):
        self.error = error
        self.num_gpu = num_gpu
        self.copies = []
        self.calls = 0

    def model_copy(self, update=None):
        update = update or {}
        copied = FakeLlm(error=self.error, num_gpu=update.get("num_gpu", self.num_gpu))
        if update.get("num_gpu") == 0:
            copied.error = None  # the CPU copy does not hit the GPU failure
        self.copies.append(copied)
        return copied

    def with_structured_output(self, schema, include_raw=False):
        return _Chain(self, schema)


def test_gpu_failure_is_detected_through_the_cause_chain():
    try:
        try:
            raise RuntimeError("CUDA error: driver unavailable")
        except RuntimeError as cause:
            raise ConnectionError("runner died") from cause
    except ConnectionError as error:
        assert models.is_gpu_failure(error)


def test_a_plain_transport_failure_is_not_a_gpu_failure():
    assert not models.is_gpu_failure(ConnectionError("connection refused"))
    assert not models.is_gpu_failure(TimeoutError("timed out"))


def test_cpu_fallback_is_none_when_already_on_cpu():
    assert models.cpu_fallback_llm(FakeLlm(num_gpu=0)) is None
    assert models.cpu_fallback_llm(None) is None
    fallback = models.cpu_fallback_llm(FakeLlm())
    assert fallback is not None and fallback.num_gpu == 0


def test_local_llm_pins_cpu_when_no_gpu_is_usable(monkeypatch):
    monkeypatch.setattr(models, "gpu_available", lambda: False)
    assert models.local_llm().num_gpu == 0
    assert models.local_llm(force_cpu=True).num_gpu == 0


def test_local_llm_leaves_gpu_placement_alone_when_a_gpu_is_usable(monkeypatch):
    monkeypatch.setattr(models, "gpu_available", lambda: True)
    assert models.local_llm().num_gpu is None


def test_force_cpu_env_overrides_a_usable_gpu(monkeypatch):
    monkeypatch.setenv("OLLAMA_FORCE_CPU", "1")
    assert models.gpu_available() is False


def test_planner_retries_once_on_cpu_after_a_gpu_failure():
    stats = LlmStats()
    gpu_llm = FakeLlm(error=RuntimeError("CUDA out of memory"))
    text = ReadableAlphaBuilder.explain(gpu_llm, COMPLEX, PROFILE, OPERATORS, stats=stats)
    cpu_copies = [c for c in gpu_llm.copies if c.num_gpu == 0]
    # The planner copies the CPU client once more for its task settings, so
    # the answering call lands on that copy, not on the CPU fallback itself.
    assert cpu_copies and cpu_copies[0].copies and cpu_copies[0].copies[0].calls == 1
    assert stats.counts["cpu_fallbacks"] == 1
    assert stats.counts["plan_fallbacks"] == 0
    assert "IMPLEMENTATION:" in text


def test_planner_never_retries_a_non_gpu_failure_on_cpu():
    stats = LlmStats()
    llm = FakeLlm(error=ConnectionError("connection refused"))
    text = ReadableAlphaBuilder.explain(llm, COMPLEX, PROFILE, OPERATORS, stats=stats)
    assert llm.copies[0].num_gpu is None  # only the planner's own copy
    assert stats.counts["cpu_fallbacks"] == 0
    assert stats.counts["plan_fallbacks"] == 1
    assert "IMPLEMENTATION:" in text
