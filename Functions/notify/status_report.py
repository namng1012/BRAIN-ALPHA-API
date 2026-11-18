"""The state of the simulation of a run, read back from the files it wrote.

The server does not share the memory of the run: the run is a child
process. What the server can read is what the run WROTE — the trace of
the submissions and the log of the run — and those files are enough to
say how far the simulation got.

The counters are read from `submit_trace.log`, the file the run flushes
on every line:

- `[POST] ... -> HTTP 201` — a simulation was put on the platform;
- `[POLL] done status=... alpha=...` — the platform finished it;
- `-> <id> sharpe=... outcome=...` — the verdict on the alpha.

The file holds every run of the day, so the lines are filtered by the
moment the run started: the numbers of a run are the numbers of ITS
lines, not of the whole day.
"""

import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from Functions import constants as const

# The timestamp every line of the trace starts with.
_STAMP = re.compile(r"^(\S+)\s")
# A simulation was put on the platform. The status code is the HTTP one.
_POST = re.compile(r"\[POST\] \w+ -> HTTP (\d+)")
# The platform finished a simulation.
_POLL = re.compile(r"\[POLL\] done status=(\S+)")
# The verdict on an alpha: which branch it landed in.
_VERDICT = re.compile(r"-> \S+ sharpe=\S+ outcome=(\S+)")
# The generation bar of the log of the run: "Generating: 10%|...| 1/90 [".
_GENERATED = re.compile(r"(\d+)/(\d+)\s*\[")
# The progress line of a run whose output is a file: "Generating [...]: 12/90".
# The bar of a terminal is drawn with a carriage return; a file holds one
# plain line per alpha instead, and the count is read back from those.
_GENERATED_LINE = re.compile(r"(\d+)/(\d+)\s*$")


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
    return day / "submit_trace.log"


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

    `posted` is the number of simulations the platform accepted, `finished`
    the number it answered, and `verdicts` the branches the alphas landed
    in. The simulations that are still on the platform are the difference
    between the two.
    """
    path = Path(trace_path) if trace_path is not None else _trace_path(started_at)
    metrics = {
        "posted": 0,
        "finished": 0,
        "verdicts": Counter(),
        "errors": 0,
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
                metrics["posted"] += 1
            continue
        if _POLL.search(line):
            metrics["finished"] += 1
            continue
        verdict = _VERDICT.search(line)
        if verdict:
            metrics["verdicts"][verdict.group(1)] += 1
            continue
        if "[ERROR]" in line:
            metrics["errors"] += 1
    return metrics


def generation_progress(log_path):
    """The generation progress of the run: (đã sinh, kế hoạch), or None.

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
            f"Run đang chạy, bắt đầu {started_at}"
            + (f" (đã chạy {elapsed})" if elapsed else "")
        )
    elif state == "finished":
        lines.append(
            f"Run đã kết thúc, bắt đầu {started_at}"
            f", xong lúc {status.get('finished_at') or 'không rõ'}"
        )
    else:
        lines.append("Không có run nào đang chạy.")
        return lines

    metrics = run_metrics(started_at, trace_path=trace_path)
    progress = generation_progress(log_path or status.get("log_path"))
    if progress:
        done, total = progress
        lines.append(f"Expression đã sinh: {done}/{total}")
    lines.append(f"Alphas đã đưa lên platform: {metrics['posted']}")
    lines.append(f"Đã có kết quả: {metrics['finished']}")
    waiting = metrics["posted"] - metrics["finished"]
    lines.append(f"Đang chạy trên platform: {max(0, waiting)}")
    if metrics["verdicts"]:
        breakdown = ", ".join(
            f"{name} {count}"
            for name, count in metrics["verdicts"].most_common()
        )
        lines.append(f"Kết quả: {breakdown}")
    if metrics["errors"]:
        lines.append(f"Lỗi trong lúc chạy: {metrics['errors']}")
    lines.append(_quota_line())
    return lines


def _quota_line():
    """The quota of the day: how many submissions are left."""
    from Functions.submit.quota import SubmitQuota

    quota = SubmitQuota()
    return f"Quota submit hôm nay: {quota.used()}/{quota.daily} (còn {quota.remaining()})"
