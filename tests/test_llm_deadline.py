"""The per-alpha LLM deadline, its counters, and the fallbacks that follow it.

The HTTP timeout bounds inactivity; the deadline bounds the whole readable +
description pipeline of one alpha. These tests pin the deadline itself, not
the wording of any model: a local HTTP server streams an answer slowly, and a
real `ChatOllama` talks to it through the real httpx/ollama stack.

The model is never loaded and no inference happens: the server sends chunks
of a fixed JSON and nothing else.
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from langchain_ollama import ChatOllama

from Functions.generation.llm import deadline as deadline_module
from Functions.generation.llm import description, readable
from Functions.generation.llm.builder import ReadableAlphaBuilder
from Functions.generation.llm.models import MODEL
from Functions.generation.llm.stats import LlmStats

COMPLEX = (
    "add(ts_rank(divide(close, open), 20), "
    "multiply(group_zscore(ts_mean(volume, 10), sector), ts_corr(returns, vwap, 60)))"
)

PROFILE = {
    "data": {
        "fields": [
            {"fieldid": "close", "field_description": "The closing price of the instrument."},
            {"fieldid": "open", "field_description": "The opening price of the instrument."},
            {"fieldid": "volume", "field_description": "Shares traded during the period."},
            {"fieldid": "sector", "field_description": "The sector the instrument belongs to."},
            {"fieldid": "returns", "field_description": "The period return of the instrument."},
            {"fieldid": "vwap", "field_description": "The volume weighted average price."},
        ]
    }
}

OPERATORS = [
    {"name": "ts_rank", "description": "Ranks the input over a time window."},
    {"name": "group_zscore", "description": "The z-score of the input within a group."},
    {"name": "ts_corr", "description": "The correlation of two inputs over a window."},
    {"name": "ts_mean", "description": "The mean of the input over a time window."},
    {"name": "multiply", "description": "Multiplies its inputs."},
    {"name": "divide", "description": "Divides its inputs."},
    {"name": "add", "description": "Adds its inputs."},
]


class SlowStreamHandler(BaseHTTPRequestHandler):
    """Answers every chat request with a JSON answer, a few characters at a time."""

    # How many chunks the whole answer takes, and the pause between two of them.
    chunks = 100
    pause = 0.05
    # What the answer says, as one JSON document. It is the production plan
    # schema: the keys the parser of `with_structured_output` yields on, since
    # a key it does not know yields no chunk and the deadline could not be
    # checked between two chunks.
    answer = '{"aliases": [], "hypothesis_id": null, "hint_id": 1}'
    requests = 0

    def log_message(self, format, *args):
        pass

    def do_POST(self):
        type(self).requests += 1
        self.rfile.read(int(self.headers.get("content-length", 0)))
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        pieces = [
            self.answer[i:i + 1] for i in range(len(self.answer))
        ] or [""]
        step = max(1, len(pieces) // self.chunks)
        try:
            for i in range(0, len(pieces), step):
                body = {
                    "model": "x", "created_at": "2026-01-01T00:00:00Z",
                    "message": {"role": "assistant", "content": "".join(pieces[i:i + step])},
                    "done": False,
                }
                self.wfile.write((json.dumps(body) + "\n").encode())
                self.wfile.flush()
                time.sleep(self.pause)
            self.wfile.write((json.dumps({
                "model": "x", "created_at": "2026-01-01T00:00:00Z",
                "message": {"role": "assistant", "content": ""},
                "done": True, "done_reason": "stop",
            }) + "\n").encode())
        except (BrokenPipeError, ConnectionResetError):
            # The client closed the stream: the deadline cut it.
            pass


@pytest.fixture
def slow_server():
    """A streaming server on loopback, and the URL of its base."""
    SlowStreamHandler.requests = 0
    server = HTTPServer(("127.0.0.1", 0), SlowStreamHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def slow_llm(url, timeout=30):
    return ChatOllama(model=MODEL, base_url=url, client_kwargs={"timeout": timeout})


# ---------------------------------------------------------------------------
# The deadline itself
# ---------------------------------------------------------------------------

def test_an_unbounded_deadline_never_expires():
    unbounded = deadline_module.Deadline()
    assert not unbounded.finite()
    assert not unbounded.expired()
    assert unbounded.remaining() is None


def test_a_deadline_expires_and_reports_zero_remaining():
    short = deadline_module.Deadline(0.05)
    assert short.finite()
    remaining = short.remaining()
    assert remaining is not None and remaining <= 0.05
    time.sleep(0.06)
    assert short.expired()
    assert short.remaining() == 0


def test_a_spent_deadline_skips_the_call_without_reaching_the_model():
    calls = []

    class Counting:
        def invoke(self, messages):
            calls.append(messages)
            return "answer"

    stats = LlmStats()
    spent = deadline_module.Deadline(0.01)
    time.sleep(0.02)
    with pytest.raises(deadline_module.DeadlineExpiredError):
        spent.ask(Counting(), "hello", stats)
    assert calls == []
    assert stats.counts["requests"] == 1
    assert stats.counts["skipped_by_deadline"] == 1
    assert stats.counts["responses"] == 0


def test_a_slow_stream_is_cut_between_chunks(slow_server):
    """The whole answer would take ~1 s; a 0.3 s budget cuts it long before."""
    stats = LlmStats()
    budget = deadline_module.Deadline(0.3)
    started = time.monotonic()
    with pytest.raises(deadline_module.DeadlineExpiredError):
        budget.ask(slow_llm(slow_server), "hello", stats)
    elapsed = time.monotonic() - started
    assert elapsed < 2, f"the stream ran {elapsed:.1f}s past a 0.3s deadline"
    assert stats.counts["requests"] == 1
    assert stats.counts["timeouts"] == 1
    assert stats.counts["responses"] == 0


def test_a_fast_answer_under_the_deadline_is_returned(slow_server):
    SlowStreamHandler.pause = 0.001
    try:
        stats = LlmStats()
        answer = deadline_module.Deadline(30).ask(slow_llm(slow_server), "hello", stats)
    finally:
        SlowStreamHandler.pause = 0.05
    assert answer is not None
    assert stats.counts["responses"] == 1
    assert stats.counts["timeouts"] == 0


def test_a_structured_stream_keeps_the_parsed_answer_of_an_earlier_chunk(slow_server):
    """The last chunk of a structured stream can carry only `parsing_error`.

    The parser of `with_structured_output(include_raw=True)` yields one object
    per event, and the terminal event has no `parsed` key. Keeping only the
    last chunk dropped the parsed plan and `builder.explain` raised
    `KeyError: 'parsed'` on the run of 2026-12-19. The parsed object of an
    earlier chunk must survive, and the whole text must still validate.
    """
    from pydantic import BaseModel

    class Plan(BaseModel):
        aliases: list[dict] = []
        hypothesis_id: str | None = None

    SlowStreamHandler.pause = 0.001
    SlowStreamHandler.answer = '{"aliases": [{"node_id": 3, "name": "rsi"}], "hypothesis_id": "h1"}'
    try:
        llm = slow_llm(slow_server).with_structured_output(Plan, include_raw=True)
        answer = deadline_module.Deadline(30).ask(llm, "hello")
    finally:
        SlowStreamHandler.pause = 0.05
        SlowStreamHandler.answer = '{"aliases": [], "hypothesis_id": null, "hint_id": 1}'
    assert answer["parsed"].aliases == [{"node_id": 3, "name": "rsi"}]
    assert answer["parsed"].hypothesis_id == "h1"


def test_without_a_deadline_the_plain_invoke_is_used():
    class Plain:
        def __init__(self):
            self.invoked = False
            self.streamed = False

        def invoke(self, messages):
            self.invoked = True
            return "answer"

        def stream(self, messages):
            self.streamed = True
            return iter(())

    model = Plain()
    assert deadline_module.Deadline().ask(model, "hello") == "answer"
    assert model.invoked and not model.streamed


# ---------------------------------------------------------------------------
# The fallbacks of the pipeline
# ---------------------------------------------------------------------------

def test_explain_falls_back_deterministically_after_the_deadline(slow_server):
    stats = LlmStats()
    started = time.monotonic()
    text = ReadableAlphaBuilder.explain(
        slow_llm(slow_server), COMPLEX, PROFILE, OPERATORS,
        deadline=deadline_module.Deadline(0.3), stats=stats,
    )
    elapsed = time.monotonic() - started
    assert "IMPLEMENTATION:" in text
    assert "HYPOTHESIS [tentative]:" in text
    assert "= " in text  # the deterministic assignments are still emitted
    assert elapsed < 5, f"the one call on a slow server held the alpha {elapsed:.1f}s"
    # One request in production, cut by the deadline: nothing is asked after it.
    assert stats.counts["requests"] == 1
    assert stats.counts["responses"] == 0
    assert stats.counts["timeouts"] == 1
    assert stats.counts["skipped_by_deadline"] == 0


def test_the_description_falls_back_after_the_deadline(slow_server):
    stats = LlmStats()
    profile = dict(PROFILE, levels={})
    text = description.explain(
        slow_llm(slow_server), COMPLEX, profile, OPERATORS,
        deadline=deadline_module.Deadline(0.3), stats=stats,
    )
    assert "Idea:" in text
    assert "Rationale for data used:" in text
    assert "Rationale for operators used:" in text
    assert stats.counts["timeouts"] == 1


def test_the_next_alpha_gets_a_fresh_budget(slow_server):
    """A cut alpha does not poison the one after it: each Deadline is new."""
    llm = slow_llm(slow_server)
    first = LlmStats()
    ReadableAlphaBuilder.explain(
        llm, COMPLEX, PROFILE, OPERATORS,
        deadline=deadline_module.Deadline(0.3), stats=first,
    )
    assert first.counts["requests"] == 1
    assert first.counts["timeouts"] == 1
    SlowStreamHandler.pause = 0.001
    second = LlmStats()
    try:
        text = ReadableAlphaBuilder.explain(
            llm, COMPLEX, PROFILE, OPERATORS,
            deadline=deadline_module.Deadline(30), stats=second,
        )
    finally:
        SlowStreamHandler.pause = 0.05
    assert "IMPLEMENTATION:" in text
    assert second.counts["skipped_by_deadline"] == 0
    assert second.counts["requests"] > 0


def test_an_answer_the_caller_rejects_is_still_a_counted_response():
    class WrongShape:
        """A chain whose answer fails the caller's schema validation."""

        def invoke(self, messages):
            return "not the schema"

        def stream(self, messages):
            yield "not the schema"

    stats = LlmStats()
    with pytest.raises(Exception) as raised:
        answer = deadline_module.Deadline(5).ask(WrongShape(), "x", stats)
        # The caller validates the answer against its schema, right after.
        ReadableAlphaBuilder.Plan.model_validate(answer)
    assert isinstance(raised.value, Exception)
    # The model answered: the failure is the parser's, downstream of `ask`.
    assert stats.counts["responses"] == 1


def test_an_invalid_answer_inside_the_chain_is_counted_as_invalid_output():
    class InvalidChain:
        """A chain that raises the parser's error, as json_schema parsing does."""

        def invoke(self, messages):
            raise ValueError("Invalid json output")

        def stream(self, messages):
            raise ValueError("Invalid json output")

    stats = LlmStats()
    with pytest.raises(ValueError):
        deadline_module.Deadline(5).ask(InvalidChain(), "x", stats)
    assert stats.counts["requests"] == 1
    assert stats.counts["invalid_outputs"] == 1


def test_a_transport_failure_is_counted_as_such():
    class Unreachable:
        def invoke(self, messages):
            raise ConnectionError("no server")

        def stream(self, messages):
            raise ConnectionError("no server")

    stats = LlmStats()
    with pytest.raises(ConnectionError):
        deadline_module.Deadline(5).ask(Unreachable(), "x", stats)
    assert stats.counts["transport_failures"] == 1
    assert stats.counts["responses"] == 0


# ---------------------------------------------------------------------------
# The counters
# ---------------------------------------------------------------------------

def test_a_parser_rejection_is_counted_and_still_raises():
    stats = LlmStats()
    with pytest.raises(readable.ParseError):
        ReadableAlphaBuilder.explain(
            None, "rank(close,)", PROFILE, OPERATORS, stats=stats,
        )
    assert stats.counts["parser_rejections"] == 1


def test_a_verifier_rejection_and_its_fallback_are_counted(monkeypatch):
    root = readable.FastExprParser(COMPLEX).parse()
    candidates = readable.candidate_nodes(root, COMPLEX)
    required = readable.deterministic_choices(
        root, candidates, COMPLEX, known_operators={o["name"] for o in OPERATORS}
    )
    bad = [readable.AliasChoice(node_id=required[0].node_id, name="close")]
    stats = LlmStats()
    notes = []
    ReadableAlphaBuilder._verified_rewrite(COMPLEX, root, required, bad, notes, stats)
    assert stats.counts["verifier_rejections"] == 1
    assert stats.counts["deterministic_fallbacks"] == 1
    assert stats.counts["original_fallbacks"] == 0


def test_an_original_expression_fallback_is_counted():
    expression = "rank(close)"
    root = readable.FastExprParser(expression).parse()
    bad = [readable.AliasChoice(node_id=root.node_id, name="close")]
    stats = LlmStats()
    assignments, alpha = ReadableAlphaBuilder._verified_rewrite(
        expression, root, bad, bad, [], stats
    )
    assert assignments == [] and alpha == expression
    assert stats.counts["original_fallbacks"] == 1


def test_workers_merge_into_one_aggregate():
    """Four workers, each counting its own alphas: the parent adds them up."""
    total = LlmStats()

    def worker(failures):
        mine = LlmStats()
        for _ in range(failures):
            mine.add(requests=1, timeouts=1)
        mine.add(requests=4 - failures, responses=4 - failures, alphas=1)
        total.merge(mine.snapshot())

    threads = [threading.Thread(target=worker, args=(k,)) for k in (0, 1, 2, 3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert total.counts["alphas"] == 4
    assert total.counts["requests"] == 16
    assert total.counts["responses"] == 10
    assert total.counts["timeouts"] == 6


def test_every_counter_appears_in_the_one_line_summary():
    stats = LlmStats()
    stats.add(alphas=3, requests=12, responses=9, timeouts=2, transport_failures=1,
              invalid_outputs=0, invalid_aliases=1, verifier_rejections=1,
              skipped_by_deadline=0, deterministic_fallbacks=1, original_fallbacks=0,
              parser_rejections=0)
    line = stats.summary()
    assert "\n" not in line
    for name in ("alphas=3", "requests=12", "responses=9", "timeouts=2",
                 "transport_failures=1", "invalid_aliases=1",
                 "verifier_rejections=1", "deterministic_fallbacks=1"):
        assert name in line
    assert line.index("alphas=") < line.index("requests=")


def test_the_worker_attaches_the_counters_to_the_profile():
    from Functions.generation.alpha_worker import AlphaWorker

    stats = LlmStats()
    stats.add(alphas=1, requests=2, responses=2)
    profile = AlphaWorker._with_stats({"expression": "rank(close)"}, stats)
    assert profile is not None
    assert profile["llm_stats"]["requests"] == 2
    assert AlphaWorker._with_stats(None, stats) is None
