"""What the terminal shows for one alpha: the readable form and the reverse.

Two rules decide what is printed, and they are the reason the display is
split into two helpers:

- the ORIGINAL readable form belongs to the alpha that was just generated,
  so it is printed together with it;
- the REVERSE readable form belongs to a DIFFERENT alpha — the negated one.
  It does not exist yet when the original is generated: it is only born
  once the original comes out with the wrong sign (sharpe < -1.25) and the
  dispatcher pushes it onto the priority queue. Printing it at generation
  time would show an alpha that has never been simulated.

The helpers are pure functions over a profile dict, so the wording can be
asserted without running a whole generation.
"""
from Functions.display.display import display_lines, display_reverse_line



def profile(**extra):
    """A minimal profile, as the alpha worker produces it."""
    base = {
        "expression": "add(a, b)",
        "operator_count": 3,
        "readable_expression": "/* original */\nadd(a, b)",
        "reverse_readable_expression": "/* reverse */\nreverse(add(a, b))",
        "description": "some description",
        "reverse_description": "some reverse description",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
    }
    base.update(extra)
    return base


# -- the original readable form --------------------------------------------


def test_display_lines_prints_original_readable():
    """The readable form of the alpha just generated is shown."""
    lines = display_lines(
        1, 2, profile(), "add(a, b)", True, online=True
    )

    assert lines[0] == (
        "[1] N=2 ops=3 identical=True  GLB_1_MINVOL1M  add(a, b)"
    )
    assert any("readable: /* original */" in line for line in lines)


def test_display_lines_does_not_print_reverse_readable():
    """The reverse form is NOT printed with the original.

    The reverse is a different alpha that has not been simulated yet, so
    showing it here would show something that does not exist.
    """
    lines = display_lines(
        1, 2, profile(), "add(a, b)", True, online=True
    )

    assert not any("/* reverse */" in line for line in lines)
    assert not any("reverse:" in line for line in lines)


def test_display_lines_without_readable_skips_that_line():
    """A profile without a readable form shows no readable line."""
    p = profile()
    del p["readable_expression"]

    lines = display_lines(1, 2, p, "add(a, b)", True, online=True)

    assert not any("readable:" in line for line in lines)


def test_display_lines_offline_has_no_payload_summary():
    """Offline mode shows the alpha, not the payload status."""
    lines = display_lines(
        1, 2, profile(), "add(a, b)", True, online=False
    )

    assert not any("Payload ready" in line for line in lines)


def test_display_lines_online_has_payload_summary():
    """Online mode says the payload is ready, with description and reverse."""
    lines = display_lines(
        1, 2, profile(), "add(a, b)", True, online=True
    )

    summary = [line for line in lines if "Payload ready" in line]
    assert len(summary) == 1
    assert "with description" in summary[0]
    assert "+ reverse" in summary[0]


def test_display_lines_online_without_description():
    """A profile without a description says so, it does not claim one."""
    p = profile()
    del p["description"]

    lines = display_lines(1, 2, p, "add(a, b)", True, online=True)

    summary = [line for line in lines if "Payload ready" in line][0]
    assert "with description" not in summary


def test_display_lines_online_without_reverse():
    """A profile without a reverse form does not claim one."""
    p = profile()
    del p["reverse_readable_expression"]

    lines = display_lines(1, 2, p, "add(a, b)", True, online=True)

    summary = [line for line in lines if "Payload ready" in line][0]
    assert "+ reverse" not in summary


# -- the reverse readable form ---------------------------------------------


def test_display_reverse_line_prints_reverse_expression():
    """When a reverse payload leaves the priority queue, its form is shown."""
    item = {
        "source": "original",
        "reverse": {
            "expression": "/* reverse */\nreverse(add(a, b))",
        },
    }

    line = display_reverse_line(item)

    assert line is not None
    assert "[PRIORITY] reverse:" in line
    assert "/* reverse */" in line


def test_display_reverse_line_none_when_no_reverse():
    """An item without a reverse produces no line at all."""
    assert display_reverse_line({"source": "original", "reverse": None}) is None
    assert display_reverse_line({"source": "original"}) is None
    assert display_reverse_line({"source": "original", "reverse": {}}) is None


def test_display_reverse_line_none_when_reverse_has_no_expression():
    """A reverse without an expression prints nothing."""
    item = {"source": "original", "reverse": {"payload": {"code": "x"}}}
    assert display_reverse_line(item) is None


# -- the two are complementary ---------------------------------------------


def test_the_two_helpers_never_print_the_same_thing():
    """The original is printed at generation, the reverse at dequeue.

    Together they cover both readable forms, and neither one prints the
    other's form — that is the whole point of the split.
    """
    p = profile()

    generation = display_lines(1, 2, p, "add(a, b)", True, online=True)
    generation_text = "\n".join(generation)

    dequeue = display_reverse_line(
        {"source": "original", "reverse": {"expression": p["reverse_readable_expression"]}}
    )
    dequeue_text = dequeue or ""

    assert "/* original */" in generation_text
    assert "/* original */" not in dequeue_text

    assert "/* reverse */" in dequeue_text
    assert "/* reverse */" not in generation_text
