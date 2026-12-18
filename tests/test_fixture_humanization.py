"""Phase 2 Round 4 tests of the fixture-driven composer: pure Python, no inference.

The composer is deterministic, so what is tested is its own logic: fixture
selection, evidence-weighted mechanism choice, AST-faithful narration and the
conservative fallback when the metadata is missing. The synthetic cases at the
end are the regression cases the reviewer asked for.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Docs"))

import fixture_humanization as fh  # noqa: E402

from Functions.generation.llm import readable  # noqa: E402

OPERATORS = [
    {"name": "group_rank", "expression": "group_rank(x, group)",
     "description": "Ranks each element within its group."},
    {"name": "ts_zscore", "expression": "ts_zscore(x, d)",
     "description": "The z-score of a time series."},
    {"name": "subtract", "expression": "subtract(x, y)",
     "description": "Subtracts inputs left to right."},
    {"name": "rank", "expression": "rank(x)", "description": "Ranks the input."},
    {"name": "ts_rank", "expression": "ts_rank(x, d)",
     "description": "Ranks a value over its past days."},
    {"name": "ts_mean", "expression": "ts_mean(x, d)",
     "description": "The mean of a time series."},
    {"name": "divide", "expression": "divide(x, y)", "description": "Returns x divided by y."},
    {"name": "add", "expression": "add(x, y)", "description": "Adds inputs."},
    {"name": "ts_std_dev", "expression": "ts_std_dev(x, d)",
     "description": "Standard deviation over a window."},
    {"name": "ts_backfill", "expression": "ts_backfill(x, d)",
     "description": "Fills missing values."},
]

PROFILE = {
    "expression": "group_rank(ts_zscore(subtract(close, vwap), 60), subindustry)",
    "scope": {"region": "ASI", "delay": 1, "universe": "MINVOL1M"},
    "data": {
        "fields": [
            {"fieldid": "close", "type": "MATRIX", "field_description": "Daily close price.",
             "datasetid": "pv1", "datasetname": "Price Volume",
             "categoryname": "Price Volume"},
            {"fieldid": "vwap", "type": "MATRIX", "field_description": "Daily volume weighted average price.",
             "datasetid": "pv1", "datasetname": "Price Volume",
             "categoryname": "Price Volume"},
            {"fieldid": "volume", "type": "MATRIX", "field_description": "Daily volume.",
             "datasetid": "pv1", "datasetname": "Price Volume",
             "categoryname": "Price Volume"},
            {"fieldid": "news_article_count", "type": "MATRIX",
             "field_description": "Total number of news articles.",
             "datasetid": "ns1", "datasetname": "News Sentiment",
             "categoryname": "Sentiment"},
        ],
        "group": {"fieldid": "subindustry", "type": "GROUP",
                  "field_description": "Subindustry classification."},
    },
    "levels": {"leaf": {"ts_zscore": [{}], "subtract": [{}]}, "join": {"group_rank": [{}]}},
}

MATERIAL = {"fields": [
    {"fieldid": "close", "dataset": "Price Volume", "category": "Price Volume",
     "description": "Daily close price."},
    {"fieldid": "vwap", "dataset": "Price Volume", "category": "Price Volume",
     "description": "Daily volume weighted average price."},
    {"fieldid": "volume", "dataset": "Price Volume", "category": "Price Volume",
     "description": "Daily volume."},
    {"fieldid": "news_article_count", "dataset": "News Sentiment", "category": "Sentiment",
     "description": "Total number of news articles."},
]}


def facts_of(expression, profile=PROFILE):
    root = readable.FastExprParser(expression).parse()
    return readable.semantic_facts(root, expression, profile, OPERATORS)


def categories_of(material=MATERIAL):
    return {entry["fieldid"]: entry["category"] for entry in material["fields"]}


def compose(expression, material=MATERIAL, profile=PROFILE, mechanism=None):
    return fh.compose(material, facts_of(expression, profile), mechanism=mechanism)


# -- fixture families --------------------------------------------------------

def test_a_data_fixture_quotes_the_catalog_and_names_the_family():
    entry = fh.field_fixture({"fieldid": "close", "description": "Daily close price.",
                              "dataset": "Price Volume"}, "Price Volume")
    assert entry["known"] is True
    assert entry["meaning"] == "Daily close price"
    assert "traded prices" in entry["gloss"]


def test_a_data_fixture_without_a_description_says_so_instead_of_inventing():
    entry = fh.field_fixture({"fieldid": "close"}, "")
    assert entry["known"] is False
    assert "not established" in entry["meaning"]


def test_a_transformation_fixture_falls_back_to_the_catalog_sentence():
    known = fh.transformation_fixture("rank", "catalog text")
    assert known["source"] == "fixture"
    unknown = fh.transformation_fixture("some_new_op", "Does the catalog thing.")
    assert unknown["source"] == "catalog"
    assert unknown["purpose"] == "Does the catalog thing"


def test_composition_fixtures_read_the_tree_shape():
    shape = fh.shape_of(facts_of(PROFILE["expression"]), categories_of())
    sentences = fh.composition_fixtures(shape)
    assert any("normalised after it is formed" in sentence for sentence in sentences)
    assert any("grouping is the last step" in sentence for sentence in sentences)


# -- mechanism selection is conditional on evidence ---------------------------

def test_spread_and_normalisation_support_the_spread_mechanism():
    found = fh.evidence(facts_of(PROFILE["expression"]), categories_of())
    assert {"spread", "normalized"} <= found
    assert fh.compatible_mechanisms(found)[0]["id"] == "spread_position"


def test_a_plain_rank_gets_the_neutral_fallback_not_an_unrelated_mechanism():
    found = fh.evidence(facts_of("rank(close)"), categories_of())
    assert fh.compatible_mechanisms(found)[0]["id"] == "neutral"


def test_the_neutral_fallback_is_always_compatible():
    assert fh.compatible_mechanisms(set())[-1]["id"] == "neutral"


def test_a_field_category_outranks_a_bare_operator_name():
    # Sentiment is field metadata; rank is only an operator. The news mechanism
    # is anchored on the field, so it comes first even though rank adds
    # cross-sectional evidence.
    found = fh.evidence(facts_of("add(rank(close), rank(news_article_count))"), categories_of())
    assert fh.compatible_mechanisms(found)[0]["id"] == "attention_flow"


def test_an_unknown_field_does_not_block_the_composer():
    profile = {"expression": "rank(close)", "data": {"fields": [{"fieldid": "close"}], "group": None}}
    found = fh.evidence(facts_of("rank(close)", profile), {})
    assert "unknown_field" in found
    assert fh.compatible_mechanisms(found)[0]["id"] == "neutral"


def test_no_mechanism_requires_evidence_the_ast_cannot_show():
    possible = {"spread", "normalized", "ratio", "noise_scaling", "smoothing",
                "cross_sectional", "grouped", "news", "model_score", "multiple_fields",
                "unknown_field", "known_fields", "not_single_plain", "repeated_operator"}
    for mechanism in fh.MECHANISMS:
        assert mechanism["requires"] <= possible, mechanism["id"]


# -- the composer ------------------------------------------------------------

def test_the_composer_names_the_real_operators_fields_and_windows():
    note, chosen = compose(PROFILE["expression"])
    text = " ".join(note.model_dump().values())
    for token in ("group_rank", "ts_zscore", "subtract", "close", "vwap", "60", "subindustry"):
        assert token in text, token
    assert chosen["mechanism"] == "spread_position"


def test_the_same_alpha_composes_the_same_text():
    first, _ = compose(PROFILE["expression"])
    second, _ = compose(PROFILE["expression"])
    assert first == second


# -- regression cases the reviewer asked for ---------------------------------

def test_reversed_operands_are_reported_in_written_order():
    forward, _ = compose("ts_zscore(subtract(close, vwap), 60)")
    reversed_, _ = compose("ts_zscore(subtract(vwap, close), 60)")
    assert "reading close, vwap" in forward.implementation
    assert "reading vwap, close" in reversed_.implementation
    assert forward.implementation != reversed_.implementation
    # The economic story names the fields in the order the expression reads them.
    assert "between close and vwap" in forward.hypothesis
    assert "between vwap and close" in reversed_.hypothesis


def test_repeated_operators_keep_their_own_windows_and_operands():
    note, _ = compose("add(ts_zscore(close, 20), ts_zscore(volume, 60))")
    assert "20-day window" in note.operator_rationale
    assert "60-day window" in note.operator_rationale
    assert note.operator_rationale.count("ts_zscore") == 2
    # Both branches are placed under add, each with its own operands.
    assert "Its first operand is ts_zscore over a 20-day window" in note.implementation
    assert "Its second operand is ts_zscore over a 60-day window" in note.implementation
    assert "reading volume" in note.implementation


def test_temporal_ranking_is_distinguished_from_cross_sectional_ranking():
    temporal, _ = compose("ts_rank(close, 60)")
    cross, _ = compose("rank(close)")
    assert "along time" in temporal.operator_rationale
    assert "not across instruments" in temporal.operator_rationale
    assert "cross-sectional" in cross.operator_rationale
    assert "along time" not in cross.operator_rationale


def test_missing_field_metadata_falls_back_to_dataset_and_type():
    profile = {"expression": "rank(close)",
               "data": {"fields": [{"fieldid": "close", "type": "MATRIX",
                                    "datasetname": "Price Volume"}], "group": None}}
    material = {"fields": [{"fieldid": "close", "dataset": "Price Volume", "category": ""}]}
    note, chosen = fh.compose(material, facts_of("rank(close)", profile))
    assert "not established" in note.data_rationale
    assert "no economic reading is given for it" in note.data_rationale
    assert chosen["mechanism"] == "neutral"


def test_an_unsupported_mechanism_is_never_selected():
    found = fh.evidence(facts_of("rank(close)"), categories_of())
    compatible = [entry["id"] for entry in fh.compatible_mechanisms(found)]
    assert "spread_position" not in compatible
    note, chosen = compose("rank(close)", mechanism="spread_position")
    assert chosen["mechanism"] == "neutral"
    assert "between close and" not in note.hypothesis


def test_nested_multi_branch_computation_keeps_the_tree_relationships():
    expression = "ts_rank(ts_mean(divide(ts_backfill(news_article_count, 20), ts_std_dev(close, 20)), 10), 250)"
    note, _ = compose(expression)
    text = note.implementation
    # The outer chain is nested, not summed: each call names its real parent.
    assert "Within ts_mean, its first operand is divide" in text
    assert "Within divide, its first operand is ts_backfill" in text
    assert "Within divide, its second operand is ts_std_dev" in text
    # A window is a parameter, not an operand to read, so it is not listed twice.
    assert "reading news_article_count." in text
    assert "reading news_article_count, 20" not in text
    # The temporal ranking is not described as a cross-sectional one.
    assert "not across instruments" in text


def test_a_unary_call_does_not_claim_to_combine_inputs():
    note, _ = compose("rank(close)")
    assert "combining" not in note.implementation


def test_every_fixture_composes_without_a_model():
    for expression in ("rank(close)",
                       "add(rank(close), rank(vwap))",
                       PROFILE["expression"]):
        note, _ = compose(expression)
        assert all(getattr(note, name).strip() for name in fh.Humanization.model_fields)


def test_the_brief_is_compact_and_reuses_the_fixtures():
    facts = facts_of(PROFILE["expression"])
    brief = fh.brief({"expression": PROFILE["expression"], "scope": {},
                      "fields": MATERIAL["fields"], "group": None}, facts)
    assert set(brief) == {"expression", "scope", "fields", "group", "computation",
                          "compatible_hypotheses", "framing"}
    assert [step["operator"] for step in brief["computation"]] == \
        ["group_rank", "ts_zscore", "subtract"]
    assert brief["computation"][1]["windows"] == ["60"]
    # No pre-written description is sent: the brief is structured material only.
    assert not any(isinstance(value, str) and value.startswith("The outermost call")
                   for value in brief.values())


def test_style_can_come_from_the_planner_selection_without_a_new_request():
    shape = fh.shape_of(facts_of(PROFILE["expression"]), categories_of())
    structural = fh.style_index(shape)
    planned = fh.style_index(shape, {"hint_id": 2})
    assert planned == 2
    assert structural == fh.style_index(shape, {"hint_id": None})
