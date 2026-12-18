"""Phase 1 tests of the humanization prototype: mocked, no inference.

The model is never called. `FakeTask` stands in for the structured runnable and
returns a `Humanization` built from a dict, so what is tested is the prototype's
own logic: material extraction, payload shape, the presentation checks, and the
two serializers that reuse the production writers.
"""

import json
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Docs"))

import humanize_alpha as hz  # noqa: E402

from Functions import constants as const  # noqa: E402

OPERATORS = [
    {"name": "group_rank", "expression": "group_rank(x, group)",
     "description": "Ranks each element within its group."},
    {"name": "ts_zscore", "expression": "ts_zscore(x, d)",
     "description": "The z-score of a time series."},
    {"name": "subtract", "expression": "subtract(x, y)",
     "description": "Subtracts inputs left to right."},
]

PROFILE = {
    "expression": "group_rank(ts_zscore(subtract(close, vwap), 60), subindustry)",
    "scope": {"region": "ASI", "delay": 1, "universe": "MINVOL1M"},
    "data": {
        "fields": [
            {"fieldid": "close", "type": "MATRIX", "field_description": "Daily close price.",
             "datasetid": "pv1", "datasetname": "Price Volume",
             "categoryid": "pv", "categoryname": "Price",
             "subcategoryid": "price", "subcategoryname": "Price"},
            {"fieldid": "vwap", "type": "MATRIX", "field_description": "Daily volume weighted average price.",
             "datasetid": "pv1", "datasetname": "Price Volume",
             "categoryid": "pv", "categoryname": "Price",
             "subcategoryid": "price", "subcategoryname": "Price"},
            # the same field twice: the material must hold it once
            {"fieldid": "close", "type": "MATRIX", "field_description": "Daily close price.",
             "datasetid": "pv1", "datasetname": "Price Volume",
             "categoryid": "pv", "categoryname": "Price",
             "subcategoryid": "price", "subcategoryname": "Price"},
        ],
        "group": {"fieldid": "subindustry", "type": "GROUP",
                  "field_description": "Subindustry classification."},
    },
    "levels": {"leaf": {"ts_zscore": [{}], "subtract": [{}]}, "join": {"group_rank": [{}]}},
}

# The same operator twice, with different operands and different windows: the
# documentation must stay one entry, the computation must not.
PROFILE_REPEATED = {
    "expression": "add(ts_zscore(close, 20), ts_zscore(volume, 60))",
    "scope": {"region": "ASI", "delay": 1, "universe": "MINVOL1M"},
    "data": {
        "fields": [
            {"fieldid": "close", "type": "MATRIX", "field_description": "Daily close price.",
             "datasetid": "pv1", "datasetname": "Price Volume"},
            {"fieldid": "volume", "type": "MATRIX", "field_description": "Daily traded volume.",
             "datasetid": "pv1", "datasetname": "Price Volume"},
        ],
        "group": None,
    },
    "levels": {"leaf": {"ts_zscore": [{}, {}]}, "join": {"add": [{}]}},
}

OPERATORS_REPEATED = OPERATORS + [
    {"name": "add", "expression": "add(x, y)", "description": "Adds inputs element wise."},
]

GOOD = {
    "hypothesis": "The spread between close and vwap may track short-term repricing of liquidity.",
    "implementation": "The signal ranks, within subindustry, the 60-session z-score of the close minus vwap.",
    "idea": "A speculative reading is that the spread marks where the print drifted from traded price.",
    "data_rationale": "close and vwap are two prices of the same day, so their difference is a spread, not a factor.",
    "operator_rationale": "subtract forms the spread, ts_zscore normalises it, group_rank compares peers.",
}


class FakeSnapshot:
    """A snapshot that stores (or not) the dataset description column."""

    def __init__(self, stored):
        self.columns = ["datasetid", "datasetname", "dataset_description"] if stored else ["datasetid"]
        self._stored = stored

    def column(self, name):
        return {
            "datasetid": ["pv1", "pv1"],
            "datasetname": ["Price Volume", "Price Volume"],
            "dataset_description": ["Daily price and volume fields.", "Daily price and volume fields."],
        }[name]


class FakeRaw:
    """The raw message `_complete_structured` reads: a complete answer."""

    def __init__(self, answer, done=True, done_reason="stop"):
        self.content = answer.model_dump_json()
        self.response_metadata = {"done": done, "done_reason": done_reason}


class FakeTask:
    """The structured runnable: records the messages, returns the answer."""

    def __init__(self, answer):
        self.answer = answer
        self.messages = None

    def _response(self):
        return {"parsed": self.answer, "raw": FakeRaw(self.answer), "parsing_error": None}

    def ask(self, messages, stats=None):
        self.messages = messages
        return self._response()

    def stream(self, messages):
        self.messages = messages
        yield self._response()

    def invoke(self, messages):
        self.messages = messages
        return self._response()


class FakeModel:
    """A model whose structured output is `FakeTask`, and whose copy is recorded."""

    def __init__(self, answer):
        self.task = FakeTask(answer)
        self.updates = None

    def model_copy(self, update):
        self.updates = update
        return self

    def with_structured_output(self, schema, include_raw):
        self.schema = schema
        assert include_raw is True
        return self.task


# -- material extraction -----------------------------------------------------

def test_material_holds_each_field_once_with_its_catalog_context():
    material = hz.materials(PROFILE, OPERATORS)
    assert [f["fieldid"] for f in material["fields"]] == ["close", "vwap"]
    close = material["fields"][0]
    assert close["dataset"] == "Price Volume"
    assert close["category"] == "Price"
    assert close["categoryid"] == "pv"
    assert close["subcategory"] == "Price"
    assert close["subcategoryid"] == "price"
    assert close["description"] == "Daily close price."


def test_material_holds_scope_group_expression_and_operators():
    material = hz.materials(PROFILE, OPERATORS)
    assert material["scope"] == {"region": "ASI", "delay": 1, "universe": "MINVOL1M"}
    assert material["expression"] == PROFILE["expression"]
    assert material["group"]["fieldid"] == "subindustry"
    by_name = {o["name"]: o for o in material["operators"]}
    assert set(by_name) == {"group_rank", "ts_zscore", "subtract"}
    assert by_name["group_rank"]["level"] == "join"
    assert by_name["ts_zscore"]["level"] == "leaf"
    assert by_name["ts_zscore"]["signature"] == "ts_zscore(x, d)"
    assert by_name["ts_zscore"]["description"] == "The z-score of a time series."


def test_repeated_operator_keeps_one_documentation_and_every_computation():
    material = hz.materials(PROFILE_REPEATED, OPERATORS_REPEATED)
    by_name = {o["name"]: o for o in material["operators"]}
    # Documentation: one record for the two calls.
    assert len(by_name["ts_zscore"]["description"].split(".")) == 2  # one definition, not two pasted
    assert by_name["ts_zscore"]["calls"] == 2
    # Computation: both occurrences, each with its own operand and window.
    # The numeric argument is an operand as written, so it appears in both
    # `operands` and `parameters`; `parameters_classified` says its role.
    assert by_name["ts_zscore"]["computations"] == [
        {"operands": ["close", "20"], "parameters": ["20"],
         "parameters_classified": [{"text": "close", "role": "unknown"},
                                   {"text": "20", "role": "window"}], "windows": ["20"]},
        {"operands": ["volume", "60"], "parameters": ["60"],
         "parameters_classified": [{"text": "volume", "role": "unknown"},
                                   {"text": "60", "role": "window"}], "windows": ["60"]},
    ]


def test_no_metadata_is_invented_for_a_field_without_it():
    profile = {"expression": "rank(close)", "data": {"fields": [{"fieldid": "close"}], "group": None}}
    field = hz.materials(profile, OPERATORS)["fields"][0]
    assert field["dataset"] == "" and field["category"] == "" and field["subcategoryid"] == ""
    assert field["value_score"] is None


def test_dataset_material_only_when_the_snapshot_stores_it():
    assert hz.dataset_material(FakeSnapshot(False), ["pv1"]) == []
    found = hz.dataset_material(FakeSnapshot(True), ["pv1"])
    assert found == [{"datasetid": "pv1", "datasetname": "Price Volume",
                      "description": "Daily price and volume fields."}]
    assert hz.dataset_material(None, ["pv1"]) == []


def test_dataset_material_ignores_datasets_the_fields_do_not_read():
    assert hz.dataset_material(FakeSnapshot(True), ["other"]) == []


def test_payload_lists_the_materials_the_required_fields_and_the_limits():
    data = hz.payload(hz.materials(PROFILE, OPERATORS))
    assert data["required_fields"] == [
        "hypothesis", "implementation", "idea", "data_rationale", "operator_rationale"
    ]
    assert data["character_limits"] == hz.LIMITS
    json.dumps(data, default=str)  # it must serialize as the request body does


# -- the request -------------------------------------------------------------

def test_humanize_asks_once_with_the_task_settings_and_the_material():
    model = FakeModel(hz.Humanization(**GOOD))
    material = hz.materials(PROFILE, OPERATORS)
    note = hz.humanize(model, material)
    assert note.hypothesis == GOOD["hypothesis"]
    assert model.schema is hz.Humanization
    assert model.updates == {"temperature": hz.TEMPERATURE, "num_predict": hz.NUM_PREDICT}
    system, human = model.task.messages
    assert system[0] == "system" and system[1] == hz.PROMPT
    assert "group_rank" in human[1] and "subindustry" in human[1]


def test_humanize_rejects_an_answer_that_fails_the_checks():
    model = FakeModel(hz.Humanization(**{**GOOD, "idea": ""}))
    with pytest.raises(ValueError, match="idea: empty"):
        hz.humanize(model, hz.materials(PROFILE, OPERATORS))


def test_schema_forbids_extra_fields_and_requires_all_five():
    with pytest.raises(ValidationError):
        hz.Humanization(**{**GOOD, "extra": "x"})
    with pytest.raises(ValidationError):
        hz.Humanization(**{k: v for k, v in GOOD.items() if k != "hypothesis"})


# -- the presentation checks -------------------------------------------------

def test_a_good_note_has_no_problem():
    assert hz.problems(hz.Humanization(**GOOD)) == []


def test_every_empty_field_is_reported():
    issues = hz.problems(hz.Humanization(**{k: "" for k in GOOD}))
    assert len(issues) == 5
    assert all(issue.endswith("empty") for issue in issues)


def test_an_over_long_field_is_reported():
    issues = hz.problems(hz.Humanization(**{**GOOD, "hypothesis": "x" * 401}))
    assert issues == ["hypothesis: 401 characters, over 400"]


def test_a_prompt_echo_is_reported():
    issues = hz.problems(hz.Humanization(
        **{**GOOD, "implementation": "You are a financial research writer. The signal ..."}))
    assert any("echoes the prompt" in issue for issue in issues)


def test_an_expression_in_a_field_is_reported():
    issues = hz.problems(hz.Humanization(
        **{**GOOD, "operator_rationale": "spread = subtract(close, vwap);"}))
    assert any("looks like FASTEXPR" in issue for issue in issues)


# -- adversarial prose: it must not escape the comment or add executable text --

ADVERSARIAL = {
    "comment terminator": {**GOOD, "hypothesis": "The spread is small. */ add(close, open)"},
    "comment opener": {**GOOD, "idea": "A /* nested block */ is not prose."},
    "code fence": {**GOOD, "implementation": "The signal is\n```\nadd(close, open)\n```\n"},
    "fast expression line": {**GOOD, "data_rationale": "close and vwap:\nrank(subtract(close, vwap))"},
    "section label": {**GOOD, "operator_rationale": "Idea: the operators normalise the spread."},
}


@pytest.mark.parametrize("reason", list(ADVERSARIAL))
def test_adversarial_prose_is_rejected(reason):
    note = hz.Humanization(**ADVERSARIAL[reason])
    assert hz.unsafe(note), reason
    with pytest.raises(ValueError):
        hz.humanize(FakeModel(note), hz.materials(PROFILE, OPERATORS))


def test_prose_with_parentheses_is_not_rejected():
    note = hz.Humanization(**{
        **GOOD,
        "implementation": "The outer call (group_rank) compares peers, then (ts_zscore) normalises.",
    })
    assert hz.unsafe(note) == []


def test_an_incomplete_structured_answer_raises():
    model = FakeModel(hz.Humanization(**GOOD))
    model.task._response = lambda: {
        "parsed": hz.Humanization(**GOOD),
        "raw": FakeRaw(hz.Humanization(**GOOD), done=False),
        "parsing_error": None,
    }
    with pytest.raises(ValueError, match="not confirmed complete"):
        hz.humanize(model, hz.materials(PROFILE, OPERATORS))


def test_a_truncated_structured_answer_raises():
    model = FakeModel(hz.Humanization(**GOOD))
    model.task._response = lambda: {
        "parsed": hz.Humanization(**GOOD),
        "raw": FakeRaw(hz.Humanization(**GOOD), done_reason="length"),
        "parsing_error": None,
    }
    with pytest.raises(ValueError, match="token budget"):
        hz.humanize(model, hz.materials(PROFILE, OPERATORS))


def test_an_unparsable_structured_answer_raises():
    model = FakeModel(hz.Humanization(**GOOD))
    model.task._response = lambda: {
        "parsed": None,
        "raw": None,
        "parsing_error": ValueError("truncated JSON"),
    }
    with pytest.raises(ValueError, match="did not parse"):
        hz.humanize(model, hz.materials(PROFILE, OPERATORS))


# -- transport: the bounded timeout, on the client, not on the copy ----------

def test_the_evaluation_command_bounds_the_transport(monkeypatch):
    seen = {}

    def fake_local_llm(temperature=None, timeout=None):
        seen["timeout"] = timeout
        return FakeModel(hz.Humanization(**GOOD))

    monkeypatch.setattr(hz, "local_llm", fake_local_llm)
    hz.main([PROFILE["expression"], "--infer"])
    assert seen["timeout"] == hz.REQUEST_TIMEOUT_SECONDS == 120


# -- the serializers reuse the production writers ---------------------------

def test_comment_keeps_the_expression_unchanged_and_unaliased():
    note = hz.Humanization(**GOOD)
    text = hz.comment(note, PROFILE["expression"])
    # The expression is only re-wrapped; the tokens are the same, in the same order.
    assert "".join(PROFILE["expression"].split()) == "".join(text.split("*/", 1)[1].split())
    assert "HYPOTHESIS [tentative]:" in text
    assert "IMPLEMENTATION:" in text
    assert "=" not in text.split("*/", 1)[1]  # no assignment after the comment


def test_description_uses_the_platform_template_in_order():
    text = hz.description_text(hz.Humanization(**GOOD))
    labels = [line.split(":", 1)[0] for line in text.splitlines()]
    assert labels == list(const.LABELS)
    assert GOOD["idea"] in text
