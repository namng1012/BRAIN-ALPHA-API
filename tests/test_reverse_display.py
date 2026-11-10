"""The reverse readable form is shown when it is actually used.

The chain the user asked to be verified:

1. an alpha is simulated and comes out with a sharpe below -1.25;
2. its reverse is put on the priority queue;
3. the reverse leaves that queue for the next simulation round;
4. only THEN the reverse readable form is printed.

Step 4 is the one that can silently fail: the reverse payload travels
through the pipeline in a different shape than the original item, and a
display helper that only understands one of the two shapes prints nothing
at all — no error, just a missing line.
"""
from Functions.display.display import display_reverse_line
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher

import threading

import requests

from conftest import FakeLogin, read_rows


def make_item(reverse_expression="/* reverse */\nreverse(add(a, b))"):
    """An original alpha that carries a reverse candidate."""
    return {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "add(field_3, b)"}},
        "description": "original description",
        "expression": "add(a, b)",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "original",
        "reverse": {
            "payload": {"type": "REGULAR", "settings": {},
                        "regular": {"code": "reverse(add(a, b))"}},
            "description": "reverse description",
            "expression": reverse_expression,
            "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
            "source": "reverse",
        },
    }


# -- the helper understands both shapes -------------------------------------


def test_display_reverse_line_reads_the_wrapper_shape():
    """An item that CARRIES a reverse payload: the expression is nested."""
    item = make_item()

    line = display_reverse_line(item)

    assert line is not None
    assert "/* reverse */" in line


def test_display_reverse_line_reads_the_bare_shape():
    """An item that IS the reverse payload: the expression is at the top.

    This is the shape the dispatcher puts on the priority queue — the
    reverse payload of the original, unwrapped. A helper that only reads
    the wrapper shape returns None here and the line never appears.
    """
    item = {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "reverse(add(a, b))"}},
        "description": "reverse description",
        "expression": "/* reverse */\nreverse(add(a, b))",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "reverse",
    }

    line = display_reverse_line(item)

    assert line is not None
    assert "/* reverse */" in line


def test_display_reverse_line_prefers_the_nested_reverse():
    """When both shapes are present the nested reverse wins."""
    item = make_item()
    item["expression"] = "the original expression"

    line = display_reverse_line(item)

    assert "the original expression" not in line


def test_display_reverse_line_shows_the_readable_form():
    """The readable form is shown; the FASTEXPR is what the CSV records.

    The reverse travels with both: the FASTEXPR of the negated alpha (one
    line, the thing the result CSV needs) and the readable form (the thing
    a reader can act on). The line shows the readable one.
    """
    item = {
        "payload": {"type": "REGULAR", "settings": {},
                    "regular": {"code": "reverse(add(a, b))"}},
        "description": "reverse description",
        "expression": "reverse(add(a, b))",
        "readable": "/* reverse */\nreverse(add(a, b))",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
        "source": "reverse",
    }

    line = display_reverse_line(item)

    assert "/* reverse */" in line


# -- the whole chain --------------------------------------------------------


def test_reverse_is_printed_when_it_leaves_the_priority_queue(
    mock_brain, results_dir, capsys
):
    """The sharpe < -1.25 alpha pushes its reverse, and it gets printed."""
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": -2.0}

    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1)

    dispatcher.enqueue(make_item())

    stop_event = threading.Event()
    thread = threading.Thread(target=dispatcher.run, args=(stop_event,), daemon=True)
    thread.start()
    dispatcher.drain(timeout=60)
    stop_event.set()
    thread.join(timeout=60)

    printed = capsys.readouterr().out
    assert "[PRIORITY] reverse:" in printed, (
        "the reverse was never printed — the queue put it there but the "
        "display did not show it"
    )
    assert "/* reverse */" in printed

    # The original was written off as wrong-signed, and the reverse was
    # simulated in the same run.
    rows = read_rows(results_dir / "failed_submit.csv")
    assert any(r["outcome"] == "sharpe_negative" for r in rows)


def test_reverse_printed_before_the_next_simulation(
    mock_brain, results_dir, capsys
):
    """The reverse line appears when the round starts, not at the end."""
    mock_brain.plan = {"simulate": "ok", "check": "pass", "submit": "ok",
                        "sharpe": -2.0}

    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1)

    # The reverse payload of the original, unwrapped — this is what the
    # dispatcher puts on the priority queue.
    reverse_item = make_item()["reverse"]
    dispatcher.enqueue(reverse_item, reverse=True)

    # Take the job by hand: this is the moment the reverse is printed.
    job = dispatcher._take()
    assert job is not None

    printed = capsys.readouterr().out
    assert "[PRIORITY] reverse:" in printed
    assert "/* reverse */" in printed


def test_normal_payload_prints_nothing_for_reverse(
    mock_brain, results_dir, capsys
):
    """A normal item on the normal queue prints no reverse line.

    The reverse line belongs to the priority queue only: an original alpha
    that has not come out with the wrong sign has no reverse to show.
    """
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1)

    item = make_item()
    item["reverse"] = None
    dispatcher.enqueue(item)
    job = dispatcher._take()
    assert job is not None

    printed = capsys.readouterr().out
    assert "[PRIORITY] reverse:" not in printed


# -- the line goes through the progress bar ---------------------------------


def test_reverse_line_goes_through_the_progress_bar(capsys):
    """With a bar attached the line is written through it, not printed.

    A plain print() from the slot thread writes over the bar that main() is
    still drawing, and leaves it half-drawn. The bar has to be the one that
    receives the line.
    """
    from tqdm import tqdm

    class RecordingBar:
        def __init__(self):
            self.lines = []

        def write(self, line):
            self.lines.append(line)

    login = FakeLogin.__new__(FakeLogin)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1)

    bar = RecordingBar()
    dispatcher.pbar = bar
    dispatcher.enqueue(make_item()["reverse"], reverse=True)
    dispatcher._take()

    assert len(bar.lines) == 1
    assert "[PRIORITY] reverse:" in bar.lines[0]
    # Nothing went to the terminal directly.
    assert "[PRIORITY] reverse:" not in capsys.readouterr().out


def test_reverse_line_falls_back_to_print_without_a_bar(capsys):
    """Without a bar (offline run, or a test) the line is printed."""
    login = FakeLogin.__new__(FakeLogin)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1)

    assert dispatcher.pbar is None
    dispatcher.enqueue(make_item()["reverse"], reverse=True)
    dispatcher._take()

    printed = capsys.readouterr().out
    assert "[PRIORITY] reverse:" in printed


def test_dispatcher_pbar_is_none_by_default():
    """A dispatcher without a bar is not broken — it just prints."""
    login = FakeLogin.__new__(FakeLogin)
    guard = SessionGuard(login, requests.Session())
    dispatcher = SubmitDispatcher(guard, slots=1)

    assert dispatcher.pbar is None
