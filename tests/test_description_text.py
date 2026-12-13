"""Safe truncation and structural validation of the model's prose.

The model writes the comment of the readable form and the three lines of the
description, and both are cut to a length limit before they are emitted. The
cut must never leave a fragment: a half word, a half sentence or an open
parenthesis reads as a broken submission. These tests pin the shape of the cut,
not the wording of any model.
"""

from Functions.generation.llm import readable
from Functions.generation.llm.builder import ReadableAlphaBuilder


def test_short_text_is_returned_whole():
    text = "The signal ranks price over 60 days."
    assert readable.safe_trim(text, 400) == text


def test_cut_lands_on_a_clause_boundary():
    text = (
        "The signal combines two rankings. The first one measures price; "
        "the second one measures volume; and the sum of the two is the signal."
    )
    cut = readable.safe_trim(text, 70)
    assert len(cut) <= 70
    assert cut.endswith((";", "."))
    assert cut.count("(") == cut.count(")")


def test_never_cuts_a_word_in_half():
    text = "alpha beta gamma delta epsilon zeta eta theta"
    cut = readable.safe_trim(text, 20)
    for word in cut.split():
        assert word in text.split()


def test_keeps_text_whole_when_no_safe_boundary_exists():
    # One long clause with no `;`, `.` or `)` before the limit: a cut here would
    # be a fragment, so the whole text is kept.
    text = "The signal is a weighted blend of " + "very " * 40 + "long clause"
    assert readable.safe_trim(text, 50) == text


def test_first_sentence_stops_at_the_first_mark():
    text = "Daily returns. The second sentence is padding that nobody reads."
    assert readable.first_sentence(text) == "Daily returns."


def test_first_sentence_never_ends_mid_word():
    text = "word " * 100
    cut = readable.first_sentence(text, limit=20)
    assert cut == "word word word word."


def test_boolean_answer_is_not_valid():
    assert not ReadableAlphaBuilder._valid("true")
    assert not ReadableAlphaBuilder._valid("false")


def test_open_parenthesis_is_not_valid():
    text = "The signal combines imb5_score (SHIELD-OIL composite score and returns."
    assert not ReadableAlphaBuilder._valid(text)


def test_unfinished_sentence_is_not_valid():
    assert not ReadableAlphaBuilder._valid(
        "The signal ranks price over the window and then"
    )


def test_copied_instruction_is_not_valid():
    assert not ReadableAlphaBuilder._valid(
        "always give one, in one or two COMPLETE sentences, built on what the fields measure."
    )


def test_plain_prose_is_valid():
    assert ReadableAlphaBuilder._valid(
        "The signal ranks price over sixty days and adds a weighted volume term."
    )


def test_opening_field_spec_is_not_valid():
    # Measured on the 230M model: it copies the first sentence of a field spec.
    assert not ReadableAlphaBuilder._valid(
        "3 to 6 complete sentences, from the outermost call inwards."
    )


def test_mechanism_without_a_field_is_not_valid():
    # It reads as prose but names no field of the input: a plausible invention.
    assert not ReadableAlphaBuilder._valid(
        "The signal captures analyst sentiment by combining valuation percentiles with earnings revisions.",
        fields={"imb5_score", "cap"},
    )


def test_mechanism_naming_a_field_is_valid():
    assert ReadableAlphaBuilder._valid(
        "The signal captures oil-shock resilience because it follows a smoothed rank of imb5_score.",
        fields={"imb5_score", "cap"},
    )


def test_machine_trace_is_an_instruction():
    trace = "Computes add. Exact operation path (inner calls first): rank, ts_rank(199)."
    assert ReadableAlphaBuilder._is_instruction(trace)
