"""The production path asks the model at most ONCE per alpha.

The four requests of the old path were: the alias plan, the hypothesis, the
hint, and the description. Phase 2 folds the first three into one structured
request and renders the description from the facts alone.

These tests count actual transport attempts (a real ChatOllama against a
local HTTP server, one request per POST), not wrapper invocations: a chain
that is called twice is two POSTs.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from langchain_ollama import ChatOllama

from Functions import constants as const
from Functions.generation.expression_builder import ExpressionBuilder
from Functions.generation.llm import description, prompts, readable
from Functions.generation.llm.builder import ReadableAlphaBuilder
from Functions.generation.llm.deadline import Deadline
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
    },
    "levels": {},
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


class RecordingHandler(BaseHTTPRequestHandler):
    """Answers every request with `ANSWER`, and remembers what was POSTed.

    `cut` truncates the JSON document after that many characters (a stream cut
    mid-answer), `done_reason` is what the final chunk reports: "length" is the
    model stopping on its token budget, and `terminal` False drops the final
    `done: true` chunk entirely (a connection that closes after the JSON).
    """

    requests = []
    answer = {}
    cut: int | None = None
    done_reason = "stop"
    terminal = True

    def log_message(self, format, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
        type(self).requests.append(body)
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        text = json.dumps(type(self).answer)
        if type(self).cut is not None:
            text = text[:type(self).cut]
        for i in range(0, len(text), 4):
            self.wfile.write((json.dumps({
                "model": "x", "created_at": "2026-01-01T00:00:00Z",
                "message": {"role": "assistant", "content": text[i:i + 4]},
                "done": False,
            }) + "\n").encode())
            self.wfile.flush()
        if not type(self).terminal:
            return
        self.wfile.write((json.dumps({
            "model": "x", "created_at": "2026-01-01T00:00:00Z",
            "message": {"role": "assistant", "content": ""},
            "done": True, "done_reason": type(self).done_reason,
        }) + "\n").encode())


@pytest.fixture
def server():
    RecordingHandler.requests = []
    RecordingHandler.answer = {}
    RecordingHandler.cut = None
    RecordingHandler.done_reason = "stop"
    RecordingHandler.terminal = True
    httpd = HTTPServer(("127.0.0.1", 0), RecordingHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def llm_at(httpd, **kwargs):
    return ChatOllama(
        model=MODEL, base_url=f"http://127.0.0.1:{httpd.server_port}", **kwargs
    )


# ---------------------------------------------------------------------------
# One request, zero requests
# ---------------------------------------------------------------------------

def test_a_production_alpha_makes_exactly_one_request(server):
    RecordingHandler.answer = {"aliases": [], "hypothesis_id": None, "hint_id": 2}
    stats = LlmStats()
    text = ReadableAlphaBuilder.explain(
        llm_at(server), COMPLEX, PROFILE, OPERATORS, stats=stats,
    )
    assert len(RecordingHandler.requests) == 1
    assert stats.counts["requests"] == 1
    assert stats.counts["responses"] == 1
    assert "HYPOTHESIS [tentative]:" in text
    assert "HINT TO TEST:" in text


def test_an_expression_with_nothing_to_name_makes_no_request(server):
    """The deterministic-only case: a short expression needs no aliases."""
    stats = LlmStats()
    text = ReadableAlphaBuilder.explain(
        llm_at(server), "rank(close)", PROFILE, OPERATORS, stats=stats,
    )
    assert RecordingHandler.requests == []
    assert stats.counts["requests"] == 0
    assert stats.counts["plan_fallbacks"] == 0
    assert "IMPLEMENTATION:" in text


def test_no_model_makes_no_request():
    stats = LlmStats()
    text = ReadableAlphaBuilder.explain(None, COMPLEX, PROFILE, OPERATORS, stats=stats)
    assert stats.counts["requests"] == 0
    assert "= " in text


def test_a_spent_deadline_makes_no_request(server):
    stats = LlmStats()
    ReadableAlphaBuilder.explain(
        llm_at(server), COMPLEX, PROFILE, OPERATORS,
        deadline=Deadline(0.001), stats=stats,
    )
    import time
    time.sleep(0.01)
    ReadableAlphaBuilder.explain(
        llm_at(server), COMPLEX, PROFILE, OPERATORS,
        deadline=Deadline(0.001), stats=stats,
    )
    assert stats.counts["skipped_by_deadline"] >= 1


def test_an_invalid_answer_is_not_repaired_by_a_second_request(server):
    """The schema constrains the ids; a bad answer falls back, it is not re-asked."""
    RecordingHandler.answer = {"aliases": [{"node_id": "not-a-node", "name": "Bad Name"}],
                               "hypothesis_id": None, "hint_id": 99}
    stats = LlmStats()
    text = ReadableAlphaBuilder.explain(
        llm_at(server), COMPLEX, PROFILE, OPERATORS, stats=stats,
    )
    assert len(RecordingHandler.requests) == 1
    assert "HYPOTHESIS [tentative]:" in text


# ---------------------------------------------------------------------------
# The prompt and the schema
# ---------------------------------------------------------------------------

def test_the_production_prompt_asks_for_no_prose():
    """The three prose fields of the legacy path are gone from the production one."""
    for word in ("implementation:", "hypothesis:", "hint:", "3 to 6 complete sentences"):
        assert word not in prompts.READABLE_PLAN_PROMPT
    assert "aliases" in prompts.READABLE_PLAN_PROMPT
    assert "hypothesis_id" in prompts.READABLE_PLAN_PROMPT
    assert "hint_id" in prompts.READABLE_PLAN_PROMPT


def test_the_legacy_prompt_and_schema_are_kept_for_the_benchmark():
    assert "implementation" in prompts.READABLE_PROMPT
    assert "implementation" in ReadableAlphaBuilder.Plan.model_fields
    assert "hypothesis" in ReadableAlphaBuilder.Plan.model_fields


def test_the_output_budget_follows_the_schema():
    """A schema with more aliases gets a larger budget, never the model default."""
    assert ReadableAlphaBuilder.plan_num_predict(12) > ReadableAlphaBuilder.plan_num_predict(4)
    assert ReadableAlphaBuilder.plan_num_predict(12) < 512


def test_the_task_settings_are_not_written_on_the_shared_model():
    shared = ChatOllama(model=MODEL, temperature=0.6, num_predict=512)
    task = shared.model_copy(update={"temperature": 0.0, "num_predict": 40})
    assert (shared.temperature, shared.num_predict) == (0.6, 512)
    assert (task.temperature, task.num_predict) == (0.0, 40)
    assert ReadableAlphaBuilder.PLAN_TEMPERATURE <= 0.2


# ---------------------------------------------------------------------------
# The description
# ---------------------------------------------------------------------------

def test_the_production_description_makes_no_request():
    text = description.describe(PROFILE, OPERATORS)
    for label in const.LABELS:
        assert f"{label}:" in text
    assert len(text.splitlines()) == 3
    assert "drawn at random" in text


def test_the_descriptions_three_lines_stay_under_the_part_limit():
    text = description.describe(PROFILE, OPERATORS)
    for line in text.splitlines():
        assert len(line) <= const.PART_LIMIT + len(line.split(":")[0]) + 3


def test_the_explain_call_makes_one_request_and_a_deterministic_description(server):
    RecordingHandler.answer = {"aliases": [], "hypothesis_id": None, "hint_id": 0}
    stats = LlmStats()
    readable_text, description_text = ExpressionBuilder._explain(
        llm_at(server), llm_at(server), COMPLEX, PROFILE, OPERATORS, stats=stats,
    )
    assert len(RecordingHandler.requests) == 1
    assert stats.counts["requests"] == 1
    assert "IMPLEMENTATION:" in readable_text
    assert len(description_text.splitlines()) == 3


# ---------------------------------------------------------------------------
# Complete answers only
# ---------------------------------------------------------------------------

def test_an_intermediate_structured_object_is_never_the_answer(server):
    """The stream yields partial objects; the answer is the last, validated one."""
    RecordingHandler.answer = {
        "aliases": [{"node_id": "n004", "name": "first_signal"}],
        "hypothesis_id": None,
        "hint_id": 1,
    }
    stats = LlmStats()
    plan = Deadline(30).ask(
        ReadableAlphaBuilder._planner(
            llm_at(server), [{"id": "f0_repricing", "text": "t"}], 12
        ),
        "hi", stats,
    )
    assert plan["parsed"] is not None
    assert plan["parsing_error"] is None
    # The answer is the whole object, not a prefix of it.
    assert plan["parsed"].aliases == [readable.AliasChoice(node_id="n004", name="first_signal")]
    assert plan["parsed"].hint_id == 1


# ---------------------------------------------------------------------------
# Round 2: a complete answer, not the last partial object
# ---------------------------------------------------------------------------

def _ask_plan(httpd, stats):
    return Deadline(30).ask(
        ReadableAlphaBuilder._planner(
            llm_at(httpd), [{"id": "f0_repricing", "text": "t"}], 12
        ),
        "hi", stats,
    )


def test_a_complete_answer_is_accepted(server):
    RecordingHandler.answer = {
        "aliases": [{"node_id": "n004", "name": "revision_signal"}],
        "hypothesis_id": "f0_repricing",
        "hint_id": 2,
    }
    stats = LlmStats()
    plan = _ask_plan(server, stats)
    assert plan["parsed"].hypothesis_id == "f0_repricing"
    assert plan["parsed"].hint_id == 2
    assert len(RecordingHandler.requests) == 1
    assert stats.counts["requests"] == 1
    assert stats.counts["responses"] == 1


def test_omitted_optional_fields_in_a_complete_answer_are_accepted(server):
    """A complete JSON that leaves the two ids out is valid: they fall back."""
    RecordingHandler.answer = {"aliases": []}
    stats = LlmStats()
    plan = _ask_plan(server, stats)
    assert plan["parsed"].hypothesis_id is None
    assert plan["parsed"].hint_id is None
    assert len(RecordingHandler.requests) == 1
    assert stats.counts["responses"] == 1

    text = ReadableAlphaBuilder.explain(
        llm_at(server), COMPLEX, PROFILE, OPERATORS, stats=LlmStats(),
    )
    assert "HYPOTHESIS [tentative]:" in text
    assert "HINT TO TEST:" in text


def test_a_truncated_json_is_rejected_even_when_it_parses_to_an_object(server):
    """The cut document still yields a valid-looking object; it is not the answer."""
    whole = json.dumps({
        "aliases": [{"node_id": "n004", "name": "revision_signal"}],
        "hypothesis_id": "f0_repricing", "hint_id": 2,
    })
    RecordingHandler.answer = json.loads(whole)
    # Cut right after the aliases: the parser has a complete alias entry and
    # no id yet, which is a valid Pydantic object with the optional fields.
    RecordingHandler.cut = whole.index("],") + 1
    stats = LlmStats()
    with pytest.raises(ValueError):
        _ask_plan(server, stats)
    assert len(RecordingHandler.requests) == 1
    assert stats.counts["invalid_outputs"] == 1
    assert stats.counts["responses"] == 0


def test_a_token_budget_stop_is_rejected(server):
    """Ollama says `done_reason: length`: the answer was cut by the budget."""
    RecordingHandler.answer = {"aliases": [], "hypothesis_id": "f0_repricing", "hint_id": 1}
    RecordingHandler.done_reason = "length"
    stats = LlmStats()
    with pytest.raises(ValueError, match="token budget"):
        _ask_plan(server, stats)
    assert len(RecordingHandler.requests) == 1
    assert stats.counts["invalid_outputs"] == 1


def test_an_interrupted_stream_falls_back_deterministically(server):
    """A cut stream: the alpha keeps its deterministic comment, one POST only."""
    whole = json.dumps({
        "aliases": [{"node_id": "n004", "name": "revision_signal"}],
        "hypothesis_id": "f0_repricing", "hint_id": 2,
    })
    RecordingHandler.answer = json.loads(whole)
    RecordingHandler.cut = whole.index("],") + 1
    stats = LlmStats()
    text = ReadableAlphaBuilder.explain(
        llm_at(server), COMPLEX, PROFILE, OPERATORS, stats=stats,
    )
    assert len(RecordingHandler.requests) == 1
    assert stats.counts["requests"] == 1
    assert stats.counts["plan_fallbacks"] == 1
    assert stats.counts["invalid_outputs"] == 1
    assert "HYPOTHESIS [tentative]:" in text
    # The fallback is the neutral candidate, and the first hint.
    assert readable.hypothesis_candidates(PROFILE)[0]["id"] == "f0_unknown"
    # The comment wraps the text, so only its opening words are compared.
    assert readable.hypothesis_candidates(PROFILE)[0]["text"].split(",")[0] in text
    assert ReadableAlphaBuilder.HINTS[0] in text


def test_a_stream_that_ends_without_the_terminal_event_is_rejected(server):
    """Complete JSON, then the connection closes before `done: true`.

    The raw text is valid JSON and the parser yields a valid object, so only
    the transport's terminal event can tell this apart from a normal end.
    """
    RecordingHandler.answer = {"aliases": [], "hint_id": 1}
    RecordingHandler.terminal = False
    stats = LlmStats()
    with pytest.raises(ValueError, match="terminal completion event"):
        _ask_plan(server, stats)
    assert len(RecordingHandler.requests) == 1
    assert stats.counts["invalid_outputs"] == 1
    assert stats.counts["responses"] == 0

    # And the alpha still gets its deterministic text, from that one POST.
    text = ReadableAlphaBuilder.explain(
        llm_at(server), COMPLEX, PROFILE, OPERATORS, stats=LlmStats(),
    )
    assert len(RecordingHandler.requests) == 2  # one per alpha, two alphas here
    assert "HYPOTHESIS [tentative]:" in text
