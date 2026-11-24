"""What the terminal shows for one alpha: the readable form.

One rule decides what is printed: the readable form belongs to the alpha
that was just generated, so it is printed together with it.

The helper is a pure function over a profile dict, so the wording can be
asserted without running a whole generation.
"""
from Functions.display.display import display_lines


def profile(**extra):
    """A minimal profile, as the alpha worker produces it."""
    base = {
        "expression": "add(a, b)",
        "operator_count": 3,
        "readable_expression": "/* original */\nadd(a, b)",
        "description": "some description",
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
    """Online mode says the payload is ready, with the description."""
    lines = display_lines(
        1, 2, profile(), "add(a, b)", True, online=True
    )

    summary = [line for line in lines if "Payload ready" in line]
    assert len(summary) == 1
    assert "with description" in summary[0]


def test_display_lines_online_without_description():
    """A profile without a description says so, it does not claim one."""
    p = profile()
    del p["description"]

    lines = display_lines(1, 2, p, "add(a, b)", True, online=True)

    summary = [line for line in lines if "Payload ready" in line][0]
    assert "with description" not in summary
