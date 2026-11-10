"""What the terminal shows while a run is going on.

The lines of one generated alpha, the line of a reverse payload that leaves
the priority queue, and the progress bar's status line.
"""

import threading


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
    lines = [f"[{done}] N={n} ops={profile['operator_count']} identical={identical}  {expression}"]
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
