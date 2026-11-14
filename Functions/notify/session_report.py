"""The CSVs of one run: the alphas of the run and the file of every branch."""

import csv
import io
from datetime import datetime
from pathlib import Path

from Functions import constants as const


def _created_at_key(row):
    """The platform's creation time of an alpha, as a sort key.

    A row without one (an alpha that died before it got an id) sorts last.
    """
    stamp = row.get("alpha_created_at")
    if not stamp:
        return datetime.max.replace(tzinfo=const.TZ)
    return datetime.fromisoformat(stamp)


class SessionReport:
    """The rows of ONE run, read back from the outcome files.

    The five outcome files hold every run ever made. The rows of THIS run
    are the ones stamped at or after the moment the run started, so the
    summary mail can carry the alphas of the run alone.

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

    def rows(self):
        """The rows of the run, in the order the alphas were simulated."""
        rows = []
        for name in const.OUTCOME_CSV_NAMES:
            path = const.RESULTS_DIR / name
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

    @staticmethod
    def branch_files(rows):
        """The rows of the run, one CSV per outcome branch.

        The file of a branch is written to `results/session_<name>.csv` and
        travels with the mail under its own name (`success_submit.csv`), so
        the reader gets a file that means the same thing as the one on disk
        while holding only the alphas of this run.

        A branch the run never took has no file: the mail carries no empty
        attachment, so the reader sees only the branches that happened.
        """
        fieldnames = ["stt"] + const.METRICS_CSV_COLUMNS
        grouped = {}
        for row in rows:
            outcome = row.get("outcome")
            outcome_file = const.OUTCOME_CSV_PATH.get(outcome)
            if outcome_file is None:
                continue
            grouped.setdefault(outcome_file.name, []).append(row)
        files = {}
        for name in const.OUTCOME_CSV_NAMES:
            branch_rows = grouped.get(name)
            if not branch_rows:
                continue
            buffer = io.StringIO()
            writer = csv.DictWriter(buffer, fieldnames=fieldnames)
            writer.writeheader()
            for row in branch_rows:
                writer.writerow({key: row.get(key, "") for key in fieldnames})
            path = const.RESULTS_DIR / f"session_{name}"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(buffer.getvalue(), encoding="utf-8")
            files[name] = buffer.getvalue()
        return files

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


# The three calls of the report, as plain functions: the seam the callers
# and the tests use. They hold no state of their own.
def session_rows(session_start):
    """The rows of the run, in the order the alphas were simulated."""
    return SessionReport(session_start).rows()


def session_branch_csvs(rows):
    """The rows of the run, one CSV per outcome branch, as (name, text)."""
    return SessionReport.branch_files(rows)


def session_csv(session_start, out_path):
    """The rows of the run, in one CSV, numbered by simulation order."""
    return SessionReport(session_start).write_csv(out_path)
