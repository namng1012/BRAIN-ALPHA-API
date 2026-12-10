"""The CSVs of one run: the alphas of the run and the files of the day.

Every branch of a run has two files in the folder of the day:
`session_<branch>.csv` (the alphas of the run that is going on) and
`total_<branch>.csv` (the alphas of every run of the day).

The report reads the session files of the days the run touched: a run
that crosses midnight has its first rows in the folder of the day it
started on and its last rows in the folder of the next one.
"""

import csv
import io
from datetime import datetime
from pathlib import Path

from Functions import constants as const


# The branches a report reads, in the order they are read: the candidates
# of the run first, the alphas that did not make it last.
BRANCHES = const.all_branches()


def _created_at_key(row):
    """The platform's creation time of an alpha, as a sort key.

    A row without one (an alpha that died before it got an id) sorts last.
    """
    stamp = row.get("alpha_created_at")
    if not stamp:
        return datetime.max.replace(tzinfo=const.TZ)
    return datetime.fromisoformat(stamp)


class SessionReport:
    """The rows of ONE run, read back from the session files.

    The order is the order of the simulation: the rows are sorted by
    `simulated_at` — the moment we POSTed /simulations — and numbered
    from 1. `simulated_at` is compared as a datetime, not as a string:
    the rows of the earlier runs were written in UTC and the rows of the
    newer ones in UTC+7, and a string comparison of the two would order
    them by the offset instead of by the moment.

    Two alphas posted in the same second share their `simulated_at`; the
    platform's own `alpha_created_at` breaks that tie, and the alpha id
    breaks a tie that is left.
    """

    def __init__(self, session_start):
        self.start = datetime.fromisoformat(session_start)

    def day_dirs(self):
        """The folders of the days the run may have written into."""
        return const.day_dirs_from(self.start)

    def rows(self):
        """The rows of the run, in the order the alphas were simulated."""
        rows = []
        for day in self.day_dirs():
            for branch in BRANCHES:
                path = day / f"session_{branch}.csv"
                if not path.exists():
                    continue
                with path.open(newline="", encoding="utf-8") as source:
                    for row in csv.DictReader(source):
                        stamp = row.get("simulated_at")
                        if not stamp:
                            continue
                        if datetime.fromisoformat(stamp) < self.start:
                            continue
                        rows.append((datetime.fromisoformat(stamp), row))
        rows.sort(key=lambda pair: (pair[0], _created_at_key(pair[1]),
                                    pair[1].get("alpha_id") or ""))
        return [dict(row, stt=index) for index, (_, row) in enumerate(rows, start=1)]

    def attachments(self):
        """The files of the run, as (name, text) pairs, for the mail.

        Both files of every branch travel: the session file (the alphas of
        the run) and the total file (the alphas of the day). A branch the
        run never took has no file, so the mail carries no empty
        attachment.

        The rows of a session file are the rows of the run: the session
        files are cleared when the run starts, and a row stamped before
        the start of the run is not one of its alphas. The total file
        holds the alphas of every run of the day and is sent whole.
        """
        files = {}
        for day in self.day_dirs():
            for branch in BRANCHES:
                for prefix in ("session", "total"):
                    path = day / f"{prefix}_{branch}.csv"
                    if not path.exists():
                        continue
                    if prefix == "session":
                        files[path.name] = self._session_text(path)
                    else:
                        files[path.name] = path.read_text(encoding="utf-8")
        return files

    def potential_attachments(self):
        """The potential CSVs of this run, as (filename, text) pairs + counts.

        Only the `session_*_potential*` files: a "report" ask while the
        run is going wants the candidates so far, not the fail branch
        and not the total files of the day. A file with no row of this
        run carries no attachment — an empty attachment reads as a
        broken mail. The reader tolerates a row being appended at this
        moment: a last line without a newline is dropped whole, never
        parsed half-written.

        Returns (files, counts): files maps name -> text in branch
        order, counts maps name -> number of rows of this run.
        """
        files, counts = {}, {}
        for day in self.day_dirs():
            for branch in BRANCHES:
                if "potential" not in branch:
                    continue
                path = day / f"session_{branch}.csv"
                if not path.exists():
                    continue
                text, kept = self._snapshot_text(path)
                if kept:
                    files[path.name] = text
                    counts[path.name] = kept
        return files, counts

    def _snapshot_text(self, path):
        """The rows of this run in one file, as (text, row_count)."""
        raw = path.read_text(encoding="utf-8", errors="replace")
        lines = raw.splitlines()
        if lines and raw and not raw.endswith("\n"):
            lines = lines[:-1]  # a row is being written right now
        if not lines:
            return "", 0
        reader = csv.DictReader(lines)
        fieldnames = reader.fieldnames or const.METRICS_CSV_COLUMNS
        keep = []
        for row in reader:
            stamp = row.get("simulated_at")
            if stamp and datetime.fromisoformat(stamp) < self.start:
                continue
            keep.append(row)
        if not keep:
            return "", 0
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in keep:
            writer.writerow(row)
        return buffer.getvalue(), len(keep)

    def _session_text(self, path):
        """The rows of a session file that belong to this run, as text."""
        keep = []
        with path.open(newline="", encoding="utf-8") as source:
            reader = csv.DictReader(source)
            fieldnames = reader.fieldnames or const.METRICS_CSV_COLUMNS
            for row in reader:
                stamp = row.get("simulated_at")
                if stamp and datetime.fromisoformat(stamp) < self.start:
                    continue
                keep.append(row)
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=fieldnames)
        writer.writeheader()
        for row in keep:
            writer.writerow(row)
        return buffer.getvalue()

    def write_csv(self, out_path):
        """The rows of the run, in one CSV, numbered by simulation order."""
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = ["stt"] + const.METRICS_CSV_COLUMNS
        with out_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for row in self.rows():
                writer.writerow({key: row.get(key, "") for key in fieldnames})
        return out_path
