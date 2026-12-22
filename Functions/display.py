"""What the terminal shows while a run is going on.

The display half of a run: `RunDisplay` (the wording of every line the run
prints), the lines of one generated alpha, the progress bar's status line,
and the bar itself.
"""

import csv
import io
import sys
import threading
from collections import Counter
from datetime import datetime

from tqdm import tqdm

from Functions import constants as const
from Functions.trigger.knobs import NARROWING_KNOBS


def display_lines(done, n, profile, expression, identical, online):
    """The lines the terminal shows for one generated alpha.

    Kept separate from the printing so the wording can be asserted without
    running a whole generation. The readable form belongs to the alpha that
    was just generated, so it is printed with it.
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
        desc_str = " (with description)" if has_desc else ""
        lines.append(f"       → Payload ready{desc_str}")
    return lines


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
      `progress_report` reads the count back from those lines.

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
    """Tracks the simulation progress with tqdm."""

    def __init__(self):
        self.simulated_count = 0
        self.lock = threading.Lock()

    def update_simulated(self, inc=1):
        """Increment simulated alpha count."""
        with self.lock:
            self.simulated_count += inc

    def get_status(self):
        """Return current status line."""
        with self.lock:
            return f"Simulated: {self.simulated_count}"


class RunDisplay:
    """Everything the run writes to the terminal.

    One class for the whole output of a run: the mode banner, the session
    countdown, the operator table, the cache expiry, the pool, the per-alpha
    lines and the final summary. Every method only prints — the values they
    print are computed by the logic functions and handed over, so the
    wording can be asserted without running a generation.
    """

    @staticmethod
    def mode(login_allow):
        print(f"LOGIN_ALLOW = {login_allow}")
        if login_allow:
            print("Online mode: LOGIN_ALLOW=True → submit pipeline enabled")
        else:
            print("Offline mode: LOGIN_ALLOW=False → only generate expressions")

    @staticmethod
    def run_mode(mode, knobs):
        """The mode of the run, and the knobs it decided.

        Every narrowing knob is printed, not only the two the run used to
        have: a knob that is not echoed is a knob whose loss nobody can see.
        The simulation mode is printed too, because it decides how every
        alpha reaches the platform. The lines after it say what the run did
        to the knobs the operator cannot see the effect of: the region cut
        to one, and the batch count clamped to the ceiling.
        """
        sim_mode = knobs.get("SIM_MODE", const.SIM_MODE_DEFAULT)
        if mode == "regular":
            print(f"Run mode: regular → every region, every category "
                  f"(sim: {sim_mode})")
            return
        parts = ", ".join(f"{name}={knobs[name]}" for name in NARROWING_KNOBS)
        print(f"Run mode: {mode} → {parts} (sim: {sim_mode})")
        cut = knobs.get("REGION_CUT")
        if cut:
            print(f"Region: {', '.join(cut['requested'])} → "
                  f"{', '.join(cut['used'])} (one region per run)")
        if "NUM_BATCH" in knobs:
            clamped = knobs.get("NUM_BATCH_CLAMPED")
            used = f"Num batch: {knobs['NUM_BATCH']}"
            if clamped:
                used += (f" (asked {clamped['requested']} → clamped to the "
                         f"ceiling of the region)")
            print(used)

    @staticmethod
    def aligned_total(alignment):
        """The total of the run, when it was raised to a whole number of batches.

        The modes that post in batches have a total that does not fill
        whole batches raised to the next one that does (`regular` is
        refused instead). The operator asked for a number, and the run
        uses another one: the difference is printed, so it is never a
        silent change.
        """
        if not alignment:
            return
        print(f"Total alpha: {alignment['requested_total']} → "
              f"{alignment['aligned_total']} "
              f"(divisible by {alignment['batch_divisor']} — alphas per batch)")

    @staticmethod
    def session_countdown(expiry):
        print(
            f"Session valid for {expiry}s "
            f"({expiry / 60:.1f} min); "
            f"re-login at {const.RELOGIN_THRESHOLD_SECONDS}s remaining."
        )

    @staticmethod
    def operators_loaded(operators):
        print(f"Loaded {len(operators)} operators from {const.OPERATORS_CSV_PATH}")

    @staticmethod
    def operators_written(operators):
        print(f"Wrote {len(operators)} operators to {const.OPERATORS_CSV_PATH}")

    @staticmethod
    def operators_unavailable():
        print(
            f"Error: no operator table at {const.OPERATORS_CSV_PATH} and LOGIN_ALLOW "
            "is False, so it cannot be fetched."
        )

    @staticmethod
    def cache_incomplete():
        print("LOGIN_ALLOW is False and the cache is incomplete; nothing fetched.")

    @staticmethod
    def cache_complete():
        print("LOGIN_ALLOW is False: cache only, no alpha generated or simulated.")

    @staticmethod
    def cache_expiry(soonest, scope_count):
        left, key = soonest
        state = "expired" if left <= 0 else "expires in"
        print(
            f"Cache ({scope_count} scopes, {const.CATALOG_MAX_AGE_SECONDS / 86400:.0f}d max age): "
            f"{key} {state} {abs(left):.0f}s ({abs(left) / 86400:.2f} d)"
        )

    @staticmethod
    def pool(scope_key, pools, theme_field):
        # The counts are the counts the DRAW sees: the theme, the
        # subcategory, the dataset and the value-score cut are all applied
        # to them. So the line says which filters narrowed the pool — the
        # number alone does not say what it is a number OF.
        print(f"\nPool in {scope_key} (theme_field={theme_field}): {pools}")

    @staticmethod
    def no_session():
        print("No session — simulation cannot be submitted.")

    @staticmethod
    def pruned_regions(regions, delay_codes, universe_names):
        """The regions the scope knobs left no scope for.

        A region whose every (region, delay) pair is narrowed away is not
        drawn from. It is reported, not dropped in silence: the operator
        asked for it, and the reason it is not there is in the knobs.
        """
        print(
            f"Pruned regions (no scope left): {regions} "
            f"— DELAY={delay_codes}, UNIVERSE={universe_names}"
        )

    @staticmethod
    def skipped_alpha(pbar, done, n, reason=None):
        pbar.update(1)
        pbar.write(f"[{done}] N={n}  skipped: {reason or 'no field available in this scope'}.")

    @staticmethod
    def generated_alpha(pbar, done, n, profile, expression, identical, progress, online):
        # The status is set BEFORE the bar advances: the bar of a terminal
        # then shows the status and the count of the same alpha, and the
        # progress line of a log file holds both too.
        pbar.set_description(f"Generating [{progress.get_status()}]")
        pbar.update(1)
        for line in display_lines(
            done, n, profile, expression, identical, online
        ):
            pbar.write(line)

    @staticmethod
    def session_lost():
        print(
            "Session lost during the run. The run has stopped: a re-login "
            "requires browser verification (persona), and it did not succeed."
        )

    @staticmethod
    def spa_scope(scope, rows, universes=()):
        """The (region, delay) a `spa-regular` run is pinned to, and its tables.

        Printed once, before the generation: the pair is drawn out of the
        store, so the operator has to see which market the run was pinned to
        and which universes its alphas will draw from — the pool line below
        shows the catalog, which this mode never reads.
        """
        drawn = ", ".join(universes) if universes else scope["universe"]
        print(f"\nSPA scope: {scope['region']}_{scope['delay']} "
              f"({rows} measured alphas) — UNIVERSE drawn per alpha from: {drawn}")


    @staticmethod
    def run_summary(dispatcher, guard, session_start=None, mode="theme"):
        """Print what the run did: the verdicts, the session.

        The reader of a long run needs the numbers of the run in one place:
        how many alphas took which branch, whether the session had to be
        replaced, and how often the platform throttled the client. Every one
        of these is read back from the files the run wrote, so the summary
        cannot disagree with the result.

        The rows are read from the `session_` files of the days the run
        touched: those files are cleared when the run starts, so they hold
        the alphas of this run and of nothing else. A run that crosses
        midnight has its first rows in the folder of the day it started on
        and its last rows in the folder of the next one.
        """
        counts = Counter()
        sharpes = []
        alpha_ids = []
        start = (datetime.fromisoformat(session_start)
                 if session_start else None)
        for day in const.day_dirs_from(start):
            for branch in const.all_branches():
                path = day / f"session_{branch}.csv"
                if not path.exists():
                    continue
                with path.open("rb") as f:
                    text = f.read().decode("utf-8")
                if not text.strip():
                    continue
                for row in csv.DictReader(io.StringIO(text, newline="")):
                    # A row whose outcome is not one the run can write is a
                    # row that was cut in half by a run that was killed while
                    # it was writing: only the first letters of the outcome
                    # survived. It is skipped, not fatal: the summary of a
                    # run that took hours must not be lost because of one torn
                    # line at the end of a file.
                    outcome = row.get("outcome")
                    if outcome not in const.OUTCOMES:
                        continue
                    # A row of an EARLIER run. The session files are cleared
                    # for the mode of the run, but a run of another mode
                    # leaves its rows behind, and the summary would count
                    # them as alphas of this one. The moment of the POST
                    # (`simulated_at`) is the moment the run can be judged by.
                    stamp = row.get("simulated_at")
                    if start is not None and stamp:
                        try:
                            if datetime.fromisoformat(stamp) < start:
                                continue
                        except (TypeError, ValueError):
                            pass
                    counts[outcome] += 1
                    if row.get("alpha_id"):
                        alpha_ids.append(row["alpha_id"])
                    try:
                        sharpes.append((float(row["sharpe"]),
                                        const.sharpe_threshold(
                                            row.get("mode") or mode,
                                            row.get("delay"),
                                            region=row.get("region")),
                                        row.get("region")))
                    except (TypeError, ValueError):
                        pass

        print("\n=== run summary ===")
        print(f"  alphas processed : {sum(counts.values())}")
        for outcome, count in counts.most_common():
            print(f"    {outcome:26s} {count:4d}")
        if sharpes:
            # The line counts the alphas whose sharpe clears the threshold
            # of their mode — NOT the candidates. The two are different
            # numbers since 2026-11-28: the modes that follow the platform
            # (`regular`, `theme-regular`, `spa-regular`) also ask for the
            # fitness and the turnover, so an alpha whose sharpe clears the
            # threshold can still be written into the fail branch. The count
            # of the candidates is the count of the outcome `potential`
            # above, and the label of these two lines does not name it.
            #
            # The comparison is the one of the region: CHN compares the
            # SIGNED sharpe, every other region compares its magnitude (see
            # `const.clears_threshold`). The label says so, because the
            # count of CHN is not a count of magnitudes.
            above = sum(1 for s, t, reg in sharpes
                        if const.clears_threshold(s, t, reg))
            below = len(sharpes) - above
            print(f"  sharpe >= mode threshold : {above}")
            print(f"  sharpe <  mode threshold : {below}")
        print(f"  session re-logins: {guard.refresh_count} "
              f"(401 seen: {guard.count_401}, after a refresh: {guard.count_401_after_refresh})")
        print(f"  persona failed   : {getattr(guard, 'persona_failed', False)}")
        print(f"  simulations 429  : {dispatcher.api.sim_429_count}")
        print(f"  duplicate alphas : {len(alpha_ids) - len(set(alpha_ids))}")
        print(f"  trace file       : {const.MEASURED_TRACE_LOG_PATH}")

    @staticmethod
    def llm_stats(line):
        """The LLM counters of the run, as one line at the end of the generation.

        One line per run, not one per alpha: the counters answer "did the model
        contribute anything, and how did it fail", and ninety lines would bury
        that answer. The per-run aggregate is all that is kept.
        """
        print(f"[llm] {line}")
