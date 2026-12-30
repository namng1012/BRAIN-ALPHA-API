"""The progress bar of the generation: a bar on a terminal, a line in a file.

`tqdm` draws its bar with a carriage return, so the bar OVERWRITES itself
on a terminal. A log file has no terminal to overwrite: every redraw is
APPENDED, and a run of ninety alphas fills the log with the same bar over
and over — measured on a real run of this project, 66% of the log was bar
redraws and the padding that clears them.

These tests hold the two shapes apart: on a terminal the bar is a bar, in
a file it is one plain line per alpha and the log holds no carriage
return at all.
"""
import contextlib
import io
import re

from Functions.display import ProgressBar


class Tty(io.StringIO):
    """A stream that claims to be a terminal."""

    def isatty(self):
        return True


def render(total=3, interactive=False, lines=1):
    """Run the progress bar over one stream, and return what was written.

    `interactive` decides whether stderr claims to be a terminal, which is
    what the bar looks at to decide how it can be drawn.
    """
    out = io.StringIO()
    err = Tty() if interactive else io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        with ProgressBar(total=total, desc="Generating", unit="alpha") as bar:
            for done in range(1, total + 1):
                bar.set_description(f"Generating [Simulated: {done}]")
                bar.update(1)
                for _ in range(lines):
                    bar.write(f"[{done}] N=2 ops=3 identical=True  add(a, b)")
    return out.getvalue(), err.getvalue()


# -- the file mode ----------------------------------------------------------


def test_a_file_holds_no_carriage_return():
    """A log file holds no redraw: the bar cannot overwrite itself there."""
    out, _ = render()

    assert "\r" not in out


def test_a_file_holds_one_progress_line_per_alpha():
    """One line of progress per alpha, and the count is right.

    The log is read by a human and by the status report, so the progress
    has to be in it — as a line of its own, not as a bar that was
    appended ninety times.
    """
    out, _ = render(total=3)

    progress = [line for line in out.splitlines() if line.startswith("Generating")]
    assert len(progress) == 3
    assert progress[0].endswith("1/3")
    assert progress[-1].endswith("3/3")


def test_the_progress_line_carries_the_status_of_the_alpha_it_counts():
    """The line holds the count AND the status of the same alpha.

    The status is set before the bar advances, so the line is not one
    alpha behind: a reader who sees "12/90" also sees the state that
    belongs to those twelve alphas.
    """
    out, _ = render(total=3)

    progress = [line for line in out.splitlines() if line.startswith("Generating")]
    assert "Simulated: 1" in progress[0]
    assert "Simulated: 3" in progress[-1]


def test_the_lines_of_the_run_are_kept():
    """The lines of the alphas are still in the log — only the bar is gone."""
    out, _ = render(total=3, lines=2)

    assert out.count("[1] N=2 ops=3 identical=True  add(a, b)") == 2
    assert out.count("[3] N=2 ops=3 identical=True  add(a, b)") == 2


def test_the_progress_is_not_written_twice_for_the_same_state():
    """A progress that did not change is not written again.

    The status of the bar changes on every event, but the count of the
    file only moves when an alpha is done.
    """
    out = io.StringIO()
    err = io.StringIO()
    err.isatty = lambda: False
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        with ProgressBar(total=90, desc="Generating", unit="alpha") as bar:
            bar.set_description("Generating [Simulated: 0]")
            bar.update(1)
            bar.set_description("Generating [Simulated: 0]")
            bar.update(1)

    progress = [line for line in out.getvalue().splitlines()
                if line.startswith("Generating")]
    assert len(progress) == 2
    assert progress[0].endswith("1/90")
    assert progress[1].endswith("2/90")


# -- the terminal mode ------------------------------------------------------


def test_a_terminal_holds_the_bar():
    """On a terminal the bar is drawn the way tqdm draws it.

    The carriage return is what makes the bar overwrite itself, so its
    presence is what says "this is a terminal".
    """
    out, err = render(total=3, interactive=True)

    assert "\r" in err
    assert "Generating" in err


def test_a_terminal_does_not_write_the_progress_as_a_line():
    """The progress of a terminal is the bar, not a line of the log.

    Writing it as well would put one line per alpha under the bar, and
    the terminal would show both.
    """
    out, err = render(total=3, interactive=True)

    assert not [line for line in out.splitlines() if line.startswith("Generating")]


def test_a_terminal_shows_the_status_with_the_count_of_the_same_alpha():
    """The bar of a terminal holds the status AND the count of one alpha.

    The status is set before the bar advances, and the bar is not
    refreshed by the status alone: a refresh would draw the new status
    with the old count, and the reader would see a status that belongs to
    a later alpha than the count.
    """
    _, err = render(total=3, interactive=True)

    drawings = [segment for segment in err.split("\r") if "Simulated:" in segment]
    assert drawings
    for drawing in drawings:
        status_match = re.search(r"Simulated: (\d+)", drawing)
        count_match = re.search(r"(\d+)/(\d+)", drawing)
        assert status_match is not None and count_match is not None
        status = status_match.group(1)
        count = count_match.group(1)
        assert status == count, (
            f"the status and the count belong to different alphas: {drawing!r}"
        )
