"""The display as the user actually sees it: one real terminal stream.

The other display tests check that the RIGHT lines are produced. This one
checks that they arrive in a form a human can read:

- the progress bar is redrawn after every line, so a line never leaves the
  bar half-drawn on screen;
- the lines appear in the order they happened;
- the bar itself is still there at the end, with its final count.

A plain `print()` from another thread breaks the second rule: it writes
over the bar and the bar is never redrawn after it. That is invisible in a
unit test that only captures the lines, and very visible in a terminal.
"""
from Functions.display.display import display_lines
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher

import contextlib
import io
import threading

import pytest
import requests
from tqdm import tqdm

from conftest import FakeLogin


def make_profile(index=1, readable="/* original */\nadd(a, b)",
                 reverse_readable="/* reverse */\nreverse(add(a, b))"):
    """An alpha profile as the worker produces it."""
    return {
        "expression": f"add(field_{index}, b)",
        "operator_count": 3,
        "readable_expression": readable,
        "reverse_readable_expression": reverse_readable,
        "description": "description",
        "reverse_description": "reverse description",
        "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
    }


class _SharedStream(io.StringIO):
    """One stream for both stdout and stderr, so the order is kept.

    tqdm draws the bar on stderr and writes the messages on stdout. In a
    terminal both land on the same tty and the order is what the user
    sees; two separate buffers would lose that order.
    """

    def write(self, text):
        return super().write(text)

    def flush(self):
        return super().flush()


def render(total=3, online=True):
    """Run the display of a whole run over one stream, and return the text.

    This mirrors what main() does: a bar over the generation loop, and the
    dispatcher writing its own line through the same bar.
    """
    stream = _SharedStream()
    with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
        with tqdm(total=total, desc="Generating", unit="alpha",
                  mininterval=0, maxinterval=0) as pbar:
            for done in range(1, total + 1):
                profile = make_profile(index=done)
                pbar.update(1)
                pbar.set_description("Generating [Simulated: 1 | Submitted: 0]")
                for line in display_lines(
                    done, 2, profile, profile["expression"], True, online
                ):
                    pbar.write(line)

            # The dispatcher writes through the same bar.
            dispatcher = SubmitDispatcher(
                SessionGuard(FakeLogin.__new__(FakeLogin), requests.Session()),
                slots=1,
            )
            dispatcher.pbar = pbar
            reverse_item = {
                "payload": {"type": "REGULAR", "settings": {},
                            "regular": {"code": "reverse(add(a, b))"}},
                "description": "reverse description",
                "expression": "/* reverse */\nreverse(add(a, b))",
                "scope": {"region": "GLB", "delay": 1, "universe": "MINVOL1M"},
                "source": "reverse",
            }
            dispatcher.enqueue(reverse_item, reverse=True)
            dispatcher._take()

    return stream.getvalue()


# -- the bar survives the lines --------------------------------------------


def test_every_line_is_followed_by_a_redrawn_bar():
    """After each line the bar is drawn again.

    This is the property a plain print() breaks: the line lands on top of
    the bar and nothing redraws it, so the terminal keeps a half-drawn bar
    until the next update.

    tqdm draws the bar with a carriage return and ends its own lines with a
    newline, so a chunk between two newlines holds one bar drawing plus the
    message that followed it. A message that is NOT preceded by a bar
    drawing is a torn display.
    """
    text = render()

    chunks = [c for c in text.split("\n") if c.strip()]
    assert chunks, "nothing was rendered"

    message_chunks = [c for c in chunks if "readable:" in c or "[PRIORITY]" in c]
    assert message_chunks, "the messages never reached the terminal"

    for chunk in message_chunks:
        # The message is the LAST part of the chunk, after the last
        # carriage return: tqdm redraws the bar, then the message goes on
        # the line the bar just left.
        after_bar = chunk.split("\r")[-1]
        assert after_bar.startswith("[") or after_bar.startswith(" "), (
            f"the message was not written on a line of its own: {after_bar!r}"
        )
        # The bar drawing precedes the message in the same chunk: tqdm
        # redraws the bar, then the message goes on the next line.
        assert "Generating" in chunk, (
            f"the bar was not drawn before the message: {chunk!r}"
        )


def test_the_bar_is_redrawn_between_two_messages():
    """Two messages never share a chunk without a bar in between.

    Without the redraw the second message would overwrite the first one
    on the terminal, because a bar without a newline does not advance the
    line.
    """
    text = render(total=3)

    chunks = [c for c in text.split("\n") if c.strip()]
    message_indexes = [
        i for i, c in enumerate(chunks)
        if "readable:" in c or "[PRIORITY]" in c
    ]
    assert len(message_indexes) >= 4

    for index in message_indexes:
        # The bar is drawn right before the message — it is at the start of
        # the chunk, before the message itself.
        chunk = chunks[index]
        message_at = min(
            chunk.index("readable:") if "readable:" in chunk else len(chunk),
            chunk.index("[PRIORITY]") if "[PRIORITY]" in chunk else len(chunk),
        )
        assert "Generating" in chunk[:message_at], (
            f"no bar drawing before the message at chunk {index}: {chunk!r}"
        )


def test_no_line_is_written_over_a_half_drawn_bar():
    """A line never starts in the middle of a bar drawing.

    tqdm writes the bar on its own line and the messages on their own
    line. A line that begins with a bar fragment means the two were mixed.
    """
    text = render()

    for chunk in text.split("\n"):
        stripped = chunk.strip()
        if not stripped:
            continue
        if "readable:" in stripped or "[PRIORITY]" in stripped:
            # The chunk starts with a bar drawing, then the message on its
            # own line — the message itself is never glued to the bar.
            after_bar = chunk.split("\r")[-1]
            assert after_bar.startswith("[") or after_bar.startswith(" "), (
                f"a message was written over the bar: {after_bar!r}"
            )


# -- the content is there, in order ----------------------------------------


def test_all_three_kinds_of_line_appear():
    """The summary, the readable form and the reverse line are all shown."""
    text = render()

    assert "[1] N=2 ops=3 identical=True" in text
    assert "readable: /* original */" in text
    assert "[PRIORITY] reverse: /* reverse */" in text


def test_the_lines_come_in_the_order_they_happened():
    """The original readable form comes before the reverse line.

    The reverse belongs to a later round: it only exists once the original
    came out with the wrong sign, so it cannot be shown first.
    """
    text = render()

    original_at = text.index("readable: /* original */")
    reverse_at = text.index("[PRIORITY] reverse:")
    assert original_at < reverse_at


def test_the_bar_ends_with_the_full_count():
    """At the end the bar shows every alpha done."""
    text = render(total=3)

    assert "3/3" in text


def test_offline_mode_has_no_payload_summary():
    """Offline: no payload summary, but the readable form is still shown."""
    text = render(online=False)

    assert "readable: /* original */" in text
    assert "Payload ready" not in text


def test_the_display_does_not_raise_when_two_threads_write():
    """The dispatcher thread and the main loop write at the same time.

    tqdm's write() is not documented as thread-safe, but it only writes to
    one stream with a lock of its own; what matters is that nothing is
    lost and nothing raises.
    """
    out = _SharedStream()
    err = _SharedStream()
    errors = []

    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        with tqdm(total=20, desc="Generating", unit="alpha",
                  mininterval=0, maxinterval=0) as pbar:
            dispatcher = SubmitDispatcher(
                SessionGuard(FakeLogin.__new__(FakeLogin), requests.Session()),
                slots=1,
            )
            dispatcher.pbar = pbar

            def write_reverses():
                try:
                    for _ in range(5):
                        dispatcher.enqueue({
                            "payload": {"type": "REGULAR", "settings": {},
                                        "regular": {"code": "reverse(add(a, b))"}},
                            "description": "d",
                            "expression": "/* reverse */\nreverse(add(a, b))",
                            "scope": {"region": "GLB", "delay": 1,
                                      "universe": "MINVOL1M"},
                            "source": "reverse",
                        }, reverse=True)
                        dispatcher._take()
                except Exception as exc:  # pragma: no cover - the assert below
                    errors.append(exc)

            def write_main():
                try:
                    for done in range(1, 11):
                        pbar.update(1)
                        pbar.write(f"[{done}] N=2 ops=3 identical=True  add(a, b)")
                except Exception as exc:  # pragma: no cover - the assert below
                    errors.append(exc)

            threads = [threading.Thread(target=write_reverses),
                       threading.Thread(target=write_main)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

    assert not errors, f"the display raised while two threads wrote: {errors}"
    text = out.getvalue() + err.getvalue()
    assert text.count("[PRIORITY] reverse:") == 5
    assert text.count("identical=True") == 10
