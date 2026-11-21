"""What the terminal shows while a run is going on.

The lines of one generated alpha, the line of a reverse payload that leaves
the priority queue, the progress bar's status line, and the bar itself.
"""

import sys
import threading

from tqdm import tqdm


def display_lines(done, n, profile, expression, identical, online):
    """The lines the terminal shows for one generated alpha.

    Kept separate from the printing so the wording can be asserted without
    running a whole generation. Two rules decide what is shown:

    - the ORIGINAL readable form belongs to the alpha that was just
      generated, so it is printed with it;
    - the REVERSE readable form belongs to a different alpha — the negated
      one, which only exists once the original comes out with the wrong
      sign. Printing it here would show an alpha that has not been
      simulated yet, so it is printed later, when the reverse payload is
      taken off the priority queue.
    """
    scope = profile["scope"]
    lines = [
        f"[{done}] N={n} ops={profile['operator_count']} identical={identical}  "
        f"{scope['region']}_{scope['delay']}_{scope['universe']}  {expression}"
    ]
    readable = profile.get("readable_expression")
    if readable:
        lines.append(f"       readable: {readable}")
    if online:
        has_desc = "description" in profile
        has_reverse = profile.get("reverse_readable_expression") is not None
        reverse_str = " + reverse" if has_reverse else ""
        desc_str = " (with description)" if has_desc else ""
        lines.append(f"       → Payload ready{desc_str}{reverse_str}")
    return lines


def display_reverse_line(item):
    """The line printed when a reverse payload leaves the priority queue.

    `None` when the item carries no reverse expression.

    Two shapes are accepted, because the reverse travels in two shapes:
    an item that IS the reverse payload (its expression sits at the top
    level, and that is what the dispatcher puts on the priority queue), and
    an item that CARRIES a reverse payload (nested under "reverse", the
    shape the original alpha uses). Only the second one is a wrapper.

    The readable form is shown, not the FASTEXPR: the readable form is the
    text a reader can act on, and it is what the reverse was built to be.
    """
    if item.get("reverse"):
        reverse = item["reverse"]
    else:
        reverse = item
    expression = reverse.get("readable") or reverse.get("expression") or ""
    if not expression:
        return None
    return f"       [PRIORITY] reverse: {expression}"


class ProgressBar:
    """The progress bar of the generation: a bar on a terminal, one line in a file.

    `tqdm` draws its bar with a carriage return, so the bar OVERWRITES
    itself on a terminal. A log file has no terminal to overwrite: every
    redraw is APPENDED, and a run of ninety alphas fills the log with the
    same bar over and over. Measured on a real run of this project: 66% of
    the log was bar redraws and the padding that clears them.

    So the bar is drawn the way its destination can show it:
    - on a terminal (stderr is a tty) the real tqdm bar is used, and the
      lines are written THROUGH it, so a line never lands on a half-drawn
      bar;
    - in a file the bar is not drawn at all. The progress becomes one plain
      line per alpha — which is what the log is read for — and
      `status_report` reads the count back from those lines.

    The line is flushed on every write: stdout is block-buffered when it is
    redirected to a file, so a line that is not flushed is not in the log
    while the run is going, and the status report would read a stale count.
    """

    def __init__(self, total, desc="Generating", unit="alpha"):
        self.total = total
        self.desc = desc
        self.unit = unit
        self._n = 0
        self._last = None
        self._lock = threading.Lock()
        # A file has no terminal, so the bar would only append itself over
        # and over. The bar is then a line of the log, written when the
        # progress changes.
        self._interactive = sys.stderr.isatty()
        self._bar = tqdm(total=total, desc=desc, unit=unit) if self._interactive else None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if self._bar is not None:
            self._bar.close()
        return False

    def update(self, n=1):
        """Advance the progress by n alphas, and write it out in a file."""
        with self._lock:
            self._n += n
            if self._bar is not None:
                self._bar.update(n)
                return
            self._write_line()

    def set_description(self, desc):
        """Set the status the progress shows.

        The bar of a terminal is NOT refreshed here: the refresh would
        draw the new status with the OLD count, and the bar is redrawn by
        the `update` that follows, with the new count and the new status.
        The bar of a file is not drawn at all: the status is written by
        `update`, which is called right after, so the line of the log
        holds the status and the count of the same alpha.
        """
        with self._lock:
            self.desc = desc
            if self._bar is not None:
                self._bar.set_description(desc, refresh=False)

    def write(self, line):
        """Write one line of the run.

        On a terminal the line goes through the bar, so the bar is redrawn
        after it and the line never lands on a half-drawn bar. In a file
        the line is a plain line of its own.
        """
        with self._lock:
            if self._bar is not None:
                self._bar.write(line)
                return
            print(line, flush=True)

    def _write_line(self):
        """Write the progress of the run as one line of the log.

        The line is only written when the progress changed: a terminal
        redraws its bar on every event, but a file would hold one identical
        line per event.
        """
        line = f"{self.desc}: {self._n}/{self.total}"
        if line == self._last:
            return
        self._last = line
        print(line, flush=True)


class ProgressTracker:
    """Tracks simulation + submission progress with tqdm + daily quota display."""

    def __init__(self, quota=None):
        self.quota = quota
        self.simulated_count = 0
        self.submitted_count = 0
        self.lock = threading.Lock()

    def update_simulated(self, inc=1):
        """Increment simulated alpha count."""
        with self.lock:
            self.simulated_count += inc

    def update_submitted(self, inc=1):
        """Increment successful submission count."""
        with self.lock:
            self.submitted_count += inc

    def get_status(self):
        """Return current status line.

        The quota part names the slots used TODAY, not the slots this run
        submitted: the quota is a daily budget, and an earlier run of the
        same day already spent some of it. `quota.used()` reads the log, so
        the number matches what the platform will see.
        """
        with self.lock:
            quota_info = ""
            if self.quota:
                used = self.quota.used()
                remaining = max(0, self.quota.daily - used)
                quota_info = f" | Quota: {used}/{self.quota.daily} (còn {remaining})"
            return f"Simulated: {self.simulated_count} | Submitted: {self.submitted_count}{quota_info}"
