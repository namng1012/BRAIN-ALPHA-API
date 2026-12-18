"""The one fact representation of an alpha, and the two renderers reading it.

`readable.semantic_facts` is built once per alpha from the AST and the catalog.
The readable comment, the hypothesis candidates and the three-line description
all consume it, so these tests pin what it keeps and prove the two renderers
cannot disagree about the fields or the operators of one expression.
"""

from Functions.generation.llm import description, readable

EXPRESSION = (
    "add(ts_rank(divide(close, open), 20), "
    "multiply(group_zscore(ts_mean(volume, 10), sector), ts_corr(returns, vwap, 60)))"
)

PROFILE = {
    "data": {
        "fields": [
            {"fieldid": "close", "field_description": "The closing price of the instrument.",
             "datasetname": "pv1", "type": "MATRIX"},
            {"fieldid": "open", "field_description": "The opening price of the instrument.",
             "datasetname": "pv1", "type": "MATRIX"},
            {"fieldid": "volume", "field_description": "Shares traded during the period.",
             "datasetname": "pv1", "type": "MATRIX"},
            {"fieldid": "sector", "field_description": "The sector the instrument belongs to.",
             "datasetname": "static", "type": "GROUP"},
            {"fieldid": "returns", "field_description": "The period return of the instrument.",
             "datasetname": "pv1", "type": "MATRIX"},
            {"fieldid": "vwap", "field_description": "", "datasetname": "pv1", "type": "MATRIX"},
        ]
    },
    "levels": {
        "leaf": {"ts_rank": [{"config": {}}], "group_zscore": [{"config": {}}]},
        "join": {"add": [{"config": {}}]},
        "post": {},
    },
}

OPERATORS = [
    {"name": "ts_rank", "expression": "ts_rank(x, d, constant = 0)",
     "description": "Ranks the input over a time window."},
    {"name": "group_zscore", "expression": "group_zscore(x, group)",
     "description": "The z-score of the input within a group."},
    {"name": "ts_corr", "expression": "ts_corr(x, y, d)",
     "description": "The correlation of two inputs over a window."},
    {"name": "ts_mean", "expression": "ts_mean(x, d)",
     "description": "The mean of the input over a time window."},
    {"name": "multiply", "expression": "multiply(x, y)", "description": "Multiplies its inputs."},
    {"name": "divide", "expression": "divide(x, y)", "description": "Divides its inputs."},
    {"name": "add", "expression": "add(x, y)", "description": "Adds its inputs."},
    {"name": "signed_power", "expression": "signed_power(x, y)",
     "description": "Raises x to the power y, keeping the sign of x."},
]


def facts():
    root = readable.FastExprParser(EXPRESSION).parse()
    return readable.semantic_facts(root, EXPRESSION, PROFILE, OPERATORS)


def test_each_field_keeps_its_metadata_and_whether_it_is_known():
    by_id = {f["fieldid"]: f for f in facts()["fields"]}
    assert by_id["close"]["dataset"] == "pv1"
    assert by_id["close"]["type"] == "MATRIX"
    assert by_id["close"]["known"] is True
    assert by_id["vwap"]["known"] is False


def test_a_missing_description_is_recorded_as_an_unknown_not_dropped():
    shared = facts()
    assert "vwap" in {f["fieldid"] for f in shared["fields"]}
    unknown = [u for u in shared["unknowns"] if u["kind"] == "field"]
    assert [u["name"] for u in unknown] == ["vwap"]


def test_steps_keep_order_depth_parameters_and_temporal_windows():
    shared = facts()
    names = [s["operator"] for s in shared["steps"]]
    # Preorder: the root first, then the left subtree before the right one.
    assert names[0] == "add"
    assert names.index("ts_rank") < names.index("group_zscore") < names.index("ts_corr")
    ts_corr = next(s for s in shared["steps"] if s["operator"] == "ts_corr")
    assert ts_corr["windows"] == ["60"]
    assert ts_corr["depth"] > 0
    assert [o.get("name") for o in ts_corr["operands"][:2]] == ["returns", "vwap"]

def test_each_distinct_operator_is_listed_once_with_its_call_count_and_level():
    rows = {r["operator"]: r for r in facts()["operators"]}
    assert rows["ts_rank"]["calls"] == 1
    assert rows["ts_rank"]["level"] == "leaf"
    assert rows["add"]["level"] == "join"
    assert rows["ts_corr"]["definition"] == "The correlation of two inputs over a window."


def test_an_operator_the_table_does_not_describe_is_an_unknown():
    root = readable.FastExprParser("rank(close)").parse()
    shared = readable.semantic_facts(root, "rank(close)", PROFILE, OPERATORS)
    assert [u["name"] for u in shared["unknowns"] if u["kind"] == "operator"] == ["rank"]


def test_the_comment_and_the_description_name_the_same_fields():
    shared = facts()
    comment = readable.render_facts(shared)
    text = description.describe(PROFILE, OPERATORS, shared)
    for field in shared["fields"]:
        assert field["fieldid"] in comment
        assert field["fieldid"] in text


def test_the_description_reads_the_shared_operators_not_the_profile_again():
    shared = facts()
    without_profile = description.describe({"data": {"fields": []}}, OPERATORS, shared)
    assert "group_zscore (leaf level): The z-score of the input within a group." in without_profile


def test_a_field_the_expression_does_not_read_yields_no_hypothesis():
    candidates = readable.hypothesis_candidates(PROFILE, facts=facts())
    text = " ".join(c["text"] for c in candidates)
    assert "The volume weighted average price" not in text
    assert "The closing price of the instrument" in text


def test_no_described_field_gives_the_explicitly_neutral_candidate():
    profile = {"data": {"fields": [{"fieldid": "vwap", "field_description": ""}]}}
    root = readable.FastExprParser("rank(vwap)").parse()
    shared = readable.semantic_facts(root, "rank(vwap)", profile, OPERATORS)
    candidates = readable.hypothesis_candidates(profile, facts=shared)
    assert [c["id"] for c in candidates] == ["f0_unknown"]


def test_the_candidates_keep_stable_ids():
    candidates = readable.hypothesis_candidates(PROFILE, facts=facts())
    assert candidates[0]["id"] == "f0_unknown"
    assert candidates[1]["id"] == "f0_repricing"
    assert candidates[2]["id"] == "f0_co-movement"


def test_asymmetric_binary_operands_keep_their_order():
    root = readable.FastExprParser("divide(close, open)").parse()
    shared = readable.semantic_facts(root, "divide(close, open)", PROFILE, OPERATORS)
    step = shared["steps"][0]
    assert [o.get("name") for o in step["operands"]] == ["close", "open"]


def test_different_time_windows_stay_distinct_per_call():
    root = readable.FastExprParser("add(ts_mean(volume, 10), ts_mean(volume, 250))").parse()
    shared = readable.semantic_facts(
        root, "add(ts_mean(volume, 10), ts_mean(volume, 250))", PROFILE, OPERATORS
    )
    windows = [s["windows"] for s in shared["steps"] if s["operator"] == "ts_mean"]
    assert windows == [["10"], ["250"]]
    # One distinct operator row with two calls, not two rows.
    row = next(r for r in shared["operators"] if r["operator"] == "ts_mean")
    assert row["calls"] == 2


def test_a_repeated_field_is_one_fact():
    source = "add(close, ts_rank(close, 20))"
    root = readable.FastExprParser(source).parse()
    shared = readable.semantic_facts(root, source, PROFILE, OPERATORS)
    assert [f["fieldid"] for f in shared["fields"]].count("close") == 1


def test_nested_transforms_keep_the_call_nesting_in_the_operands():
    source = "rank(ts_mean(ts_rank(close, 20), 5))"
    root = readable.FastExprParser(source).parse()
    shared = readable.semantic_facts(root, source, PROFILE, OPERATORS)
    by_name = {s["operator"]: s for s in shared["steps"]}
    assert by_name["rank"]["operands"][0] == {"kind": "call", "operator": "ts_mean"}
    assert by_name["ts_mean"]["operands"][0] == {"kind": "call", "operator": "ts_rank"}


def test_ambiguous_metadata_is_not_resolved_by_the_field_name():
    # A field named `returns` whose catalog description says something else:
    # the description is quoted, the name is never parsed for meaning.
    profile = {"data": {"fields": [
        {"fieldid": "returns", "field_description": "The count of active listings."},
    ]}, "levels": {}}
    root = readable.FastExprParser("rank(returns)").parse()
    shared = readable.semantic_facts(root, "rank(returns)", profile, OPERATORS)
    candidates = readable.hypothesis_candidates(profile, facts=shared)
    field_candidate = candidates[1]
    assert "The count of active listings" in field_candidate["text"]
    # The quantity sentence is the catalog's, not a reading of the id.
    assert "the quantity that The count of active listings measures" in field_candidate["text"]


def test_the_three_line_description_contract_holds_for_the_shared_facts():
    from Functions import constants as const

    text = description.describe(PROFILE, OPERATORS, facts())
    assert len(text.splitlines()) == len(const.LABELS)
    for label in const.LABELS:
        assert f"{label}:" in text
    assert "drawn at random" in text
