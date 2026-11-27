import numpy as np
import pytest

from Functions.catalog.data import CatalogBuilder


SCOPE = {"region": "USA", "delay": 1, "universe": "TOP3000"}


def _builder(**kwargs):
    catalog = CatalogBuilder(min_coverage=0.8, max_value_score=4, min_value_score=1)
    from Functions.generation.expression_builder import ExpressionBuilder
    return ExpressionBuilder(catalog, {"regions": [], "pairs_by_region": {},
                                       "universes_by_pair": {}},
                             [], 14, 2, 1), catalog


def _message_of(builder, scope):
    with pytest.raises(ValueError) as excinfo:
        builder._check_theme_field(scope)
    return str(excinfo.value)


def test_a_dataset_of_another_subcategory_says_which_subcategory_it_is_under():
    """A dataset that lives under another subcategory is reported as such.

    The config names a legal dataset and a legal subcategory, but the two
    do not intersect. The operator has to be told the crossing, not that
    the market "does not have" the dataset.
    """
    builder, _ = _builder()
    builder.theme_field = ["model"]
    builder.sub_category = ["model-valuation-models"]
    builder.dataset = ["model238"]

    message = _message_of(builder, SCOPE)

    assert "model-estimates-models" in message
    assert "not under" in message
    assert "not in this scope" not in message


def test_a_dataset_above_the_score_cut_says_the_score_and_the_cut():
    """A dataset that only the value-score cut removes is reported with
    both numbers, so the operator can see which knob to move."""
    builder, _ = _builder()
    builder.theme_field = ["model"]
    builder.sub_category = ["model-estimates-models"]
    builder.dataset = ["model238"]

    message = _message_of(builder, SCOPE)

    assert "dataset_valueScore" in message
    assert "MAX_VALUE_SCORE" in message
    assert "not in this scope" not in message


def test_a_dataset_the_market_does_not_have_says_it_is_not_in_the_scope():
    """A dataset the market has never heard of is still reported as
    missing from the scope — that is the truth about the market."""
    builder, _ = _builder()
    builder.theme_field = ["model"]
    builder.sub_category = ["model-valuation-models"]
    builder.dataset = ["model_does_not_exist"]

    message = _message_of(builder, SCOPE)

    assert "not in this scope" in message
