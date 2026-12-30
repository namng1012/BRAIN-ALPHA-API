"""The state of the simulation of a run, read back from the files it wrote.

The server does not share the memory of the run: the run is a child
process. What the server can read is what the run WROTE — the trace of
the submissions and the log of the run — and those files are enough to
say how far the simulation got.

The counters are read from `measured_trace.log`, the file the run flushes
on every line:

- `[POST] ... -> HTTP 201` / `[POST] multi batch ... n=10 -> HTTP 201` — a
  simulation was put on the platform. The multi line carries `n`, the
  number of alphas of the batch, so the count is in ALPHAS, not requests:
  one accepted batch of ten is ten alphas;
- `[POLL] done status=...` / `[POLL] multi done ... children=10` — the
  platform finished it, and the children of a batch are its alphas;
- `-> <id> sharpe=... outcome=...` — the verdict on one alpha. A batch of
  ten produces ten of these lines, one per child;
- `[ERROR] ...` — a failure of the run, grouped by its first clause.

The file holds every run of the day, so the lines are filtered by the
moment the run started: the numbers of a run are the numbers of ITS
lines, not of the whole day.
"""

import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import TypedDict

from Functions import constants as const

# The timestamp every line of the trace starts with.
_STAMP = re.compile(r"^(\S+)\s")
# A simulation was put on the platform. The status code is the HTTP one.
# The multi line has a `n=` (the alphas of the batch); the single one does
# not, and stands for one alpha.
_POST = re.compile(r"\[POST\] .*?-> HTTP (\d+)")
_POST_ALPHAS = re.compile(r"\bn=(\d+)")
# The platform finished a simulation. The children of a batch are its
# alphas; a single simulation has no `children=`, and is one alpha.
_POLL = re.compile(r"\[POLL\] (?:multi )?done status=(\S+)")
_POLL_CHILDREN = re.compile(r"\bchildren=(\d+)")
# The verdict on an alpha: which branch it landed in.
_VERDICT = re.compile(r"-> \S+ sharpe=\S+ outcome=(\S+)")
# The reason of an error line, after the id and the sharpe.
_ERROR = re.compile(r"\[ERROR\] [^:]*?: (.*)")
# The generation bar of the log of the run: "Generating: 10%|...| 1/90 [".
_GENERATED = re.compile(r"(\d+)/(\d+)\s*\[")
# The progress line of a run whose output is a file: "Generating [...]: 12/90".
# The bar of a terminal is drawn with a carriage return; a file holds one
# plain line per alpha instead, and the count is read back from those.
_GENERATED_LINE = re.compile(r"(\d+)/(\d+)\s*$")


class RunMetrics(TypedDict):
    posted: int
    posted_batches: int
    finished: int
    verdicts: Counter[str]
    errors: int
    error_reasons: Counter[str]


def _trace_path(started_at=None):
    """The trace of the day the run started on.

    The run writes into the folder of the day it started on, and the
    server may live across midnight: the folder of the day of the run is
    the one that holds its trace.
    """
    day = const.daily_results_dir()
    if started_at:
        try:
            day = const.daily_results_dir(datetime.fromisoformat(started_at))
        except ValueError:
            pass
    return day / "measured_trace.log"


def _stamp(line):
    """The moment of a line of the trace, or None when it carries none."""
    match = _STAMP.match(line)
    if not match:
        return None
    try:
        return datetime.fromisoformat(match.group(1))
    except ValueError:
        return None


def run_metrics(started_at=None, trace_path=None):
    """What the simulation of the run did, counted from its trace.

    Every count is in ALPHAS, not in requests: `posted` is the number of
    alphas the platform accepted (a batch of ten counts ten), `finished`
    the number whose simulation ended (the children of a batch), and
    `verdicts` the branches the alphas landed in. The alphas still on the
    platform are the difference between the two.

    `posted_batches` is the number of POSTs that were accepted, so the
    answer can say "1000 alpha (111 batch)".

    `error_reasons` groups the error lines by their first clause: the
    same failure written hundreds of times is one line of the answer.
    """
    path = Path(trace_path) if trace_path is not None else _trace_path(started_at)
    metrics: RunMetrics = {
        "posted": 0,
        "posted_batches": 0,
        "finished": 0,
        "verdicts": Counter(),
        "errors": 0,
        "error_reasons": Counter(),
    }
    if not path.exists():
        return metrics
    start = None
    if started_at:
        try:
            start = datetime.fromisoformat(started_at)
        except ValueError:
            start = None
    text = path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        stamp = _stamp(line)
        if start is not None and stamp is not None and stamp < start:
            continue
        post = _POST.search(line)
        if post:
            if 200 <= int(post.group(1)) < 300:
                alphas = _POST_ALPHAS.search(line)
                metrics["posted"] += int(alphas.group(1)) if alphas else 1
                metrics["posted_batches"] += 1
            continue
        poll = _POLL.search(line)
        if poll:
            children = _POLL_CHILDREN.search(line)
            metrics["finished"] += int(children.group(1)) if children else 1
            continue
        verdict = _VERDICT.search(line)
        if verdict:
            metrics["verdicts"][verdict.group(1)] += 1
            continue
        if "[ERROR]" in line:
            metrics["errors"] += 1
            reason = _ERROR.search(line)
            if reason:
                metrics["error_reasons"][reason.group(1).split("(")[0].strip()] += 1
    return metrics


def generation_progress(log_path):
    """The generation progress of the run: (generated, planned), or None.

    The run writes its progress in one of two shapes, and both are read:
    - on a terminal the bar is drawn with a carriage return, so ONE line of
      the file holds every redraw of the bar: the state of the bar is its
      LAST redraw, and the last redraw of the file is the state of the run
      that is going;
    - in a file the bar is not drawn, and the progress is one plain line
      per alpha: "Generating [...]: 12/90". The last such line is the
      state of the run that is going.
    """
    if not log_path:
        return None
    path = Path(log_path)
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    # The log of the day holds every run: the runs are separated by the
    # banner each of them prints ("LOGIN_ALLOW = ..."). Only the text
    # after the LAST banner is the run that is going.
    marker = text.rfind("LOGIN_ALLOW =")
    if marker >= 0:
        text = text[marker:]
    done = total = None
    for line in text.splitlines():
        if "Generating" not in line:
            continue
        # Every redraw of the bar is in this line: the last one is the
        # state of the bar.
        for match in _GENERATED.finditer(line):
            done, total = int(match.group(1)), int(match.group(2))
        # The plain progress line of a run whose output is a file.
        match = _GENERATED_LINE.search(line)
        if match:
            done, total = int(match.group(1)), int(match.group(2))
    if total is None:
        return None
    return done, total


def potential_report_lines(status, log_path=None, trace_path=None):
    """Lines + attachments of a "report" ask: the candidates so far.

    Read-only against the run: it reads the session files the run has
    written up to this moment. The body carries the moment of the
    snapshot and one count per potential file, then the progress lines
    of `status_lines`, so the operator sees both what can be submitted
    now and how far the run got.

    Returns (lines, attachments) where attachments is a list of
    (filename, text) pairs — empty when no potential alpha exists yet.
    """
    from Functions.notify.session_report import SessionReport

    started_at = status.get("started_at")
    lines = ["Potential report (snapshot of the run at this moment)."]
    attachments = []
    if started_at:
        try:
            files, counts = SessionReport(started_at).potential_attachments()
        except ValueError:
            files, counts = {}, {}
        total = sum(counts.values())
        lines.append(f"Snapshot taken at {datetime.now(const.TZ).isoformat()}")
        lines.append(f"Potential alphas so far: {total}")
        for name, count in counts.items():
            lines.append(f"  - {name}: {count}")
        if total == 0:
            lines.append("No potential alpha yet — nothing is attached.")
        attachments = list(files.items())
    lines += status_lines(status, log_path, trace_path=trace_path)
    return lines, attachments


def _elapsed(started_at):
    """How long the run has been going, in a short human form."""
    try:
        start = datetime.fromisoformat(started_at)
    except (TypeError, ValueError):
        return None
    seconds = int((datetime.now(const.TZ) - start).total_seconds())
    if seconds < 0:
        return None
    hours, rest = divmod(seconds, 3600)
    minutes = rest // 60
    if hours:
        return f"{hours}h{minutes:02d}m"
    return f"{minutes}m"


def status_lines(status, log_path=None, trace_path=None):
    """The lines of the answer: what the simulation is doing right now.

    `status` is the dict of `RunTrigger.status()`: the state of the run,
    when it started and when it ended.
    """
    state = status.get("state") or "idle"
    started_at = status.get("started_at")
    lines = []
    if state == "running":
        elapsed = _elapsed(started_at)
        lines.append(
            f"Run is going, started {started_at}"
            + (f" (elapsed {elapsed})" if elapsed else "")
        )
    elif state == "finished":
        lines.append(
            f"Run is over, started {started_at}"
            f", finished at {status.get('finished_at') or 'unknown'}"
        )
    else:
        lines.append("No run is going.")
        return lines

    metrics = run_metrics(started_at, trace_path=trace_path)
    progress = generation_progress(log_path or status.get("log_path"))
    if progress:
        done, total = progress
        lines.append(f"Expressions generated: {done}/{total}")
    lines.append(f"Alphas posted to the platform: {metrics['posted']} "
                 f"({metrics['posted_batches']} batch)")
    # The verdict is the one count that is per alpha: a batch of ten writes
    # ten of them, so it is what "answered" means, and the breakdown
    # below is its split.
    answered = sum(metrics["verdicts"].values())
    lines.append(f"Alphas answered: {answered}")
    lines.append(f"Alphas still on the platform: "
                 f"{max(0, metrics['posted'] - metrics['finished'])}")
    if metrics["verdicts"]:
        breakdown = ", ".join(
            f"{name} {count}"
            for name, count in metrics["verdicts"].most_common()
        )
        lines.append(f"Results: {breakdown}")
    if metrics["errors"]:
        lines.append(f"Errors during the run: {metrics['errors']}")
        for reason, count in metrics["error_reasons"].most_common(5):
            lines.append(f"  - {reason}: {count}")
    return lines
