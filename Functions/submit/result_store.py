"""Where the measurement of every alpha is written down.

Two things are stored: the row of the outcome CSV (one row per alpha, in
one of five files) and the raw JSON of the alpha itself. Both live in
`results/`, which is gitignored.
"""

import csv
import json
from datetime import datetime, timezone

from Functions import constants as const


def _one_line(value):
    """Put a text on one line.

    A CSV record is one physical line: a value with a newline in it spreads
    the record over many lines, and every line-based reader — grep, awk, a
    diff, a spreadsheet import that splits on lines — then reads a fragment of
    the record as if it were a whole one. The readable form of an alpha and
    the body of an error message both carry newlines, so the text is
    flattened here, where the row is built.
    """
    if not isinstance(value, str):
        return value
    return " ".join(value.split())


class ResultStore:
    """Writes the rows of the outcomes and the per-alpha JSON.

    The rows go into the file that belongs to `outcome` (see
    const.OUTCOME_CSV_PATH): success / submitable / passcheck_unsubmitable /
    potential / failed. All five files share one header, so they can be
    read together without fixing up columns.

    The CSV files are appended, not truncated: a killed run still keeps the
    alphas it already measured.

    Every record is one physical line: the text of a row is flattened before
    it is written (see `_one_line`), so a row stays readable with the tools
    that read a CSV by the line.
    """

    def __init__(self, results_dir=None, alpha_dir=None, outcome_csv_path=None):
        self.results_dir = results_dir if results_dir is not None else const.RESULTS_DIR
        self.alpha_dir = alpha_dir if alpha_dir is not None else const.ALPHA_DIR
        self.outcome_csv_path = (outcome_csv_path if outcome_csv_path is not None
                                 else const.OUTCOME_CSV_PATH)

    def save_failure(self, item, simulated_at, reason, outcome="simulation_error",
                     alpha_id=None, metrics=None):
        """Write the row of an alpha that failed before it got an alpha_id.

        An alpha that fails at the POST step has no metrics, so the measured
        columns stay empty. The row still goes into failed_submit.csv with
        outcome `simulation_error` — the reason sits in the `reason` column.

        The outcome is a parameter because not every failure of this kind is
        the same kind of failure: a poll that timed out is a SYSTEM error (the
        simulation is still running on the platform, the alpha may still be
        born), so it belongs to submitable.csv, not to failed_submit.csv.

        `metrics` is the measurement that WAS obtained, when the alpha was
        measured and the failure came later. Then the numbers are real and
        the row carries them: an alpha written down with empty numbers reads
        as an alpha the platform never measured, which is a different thing
        from an alpha whose processing failed after it was measured.

        This is the one exception to the invariant "one row per alpha, with an
        alpha_id": an alpha that died at the POST step really has no id.
        """
        if metrics is None:
            metrics = {
                "alpha_id": alpha_id, "sharpe": None, "turnover": None,
                "fitness": None, "returns": None, "drawdown": None,
                "margin": None, "pnl": None, "book_size": None,
                "long_count": None, "short_count": None, "start_date": None,
                "raw": {},
            }
        return self.save_results(
            metrics, item["source"], item["scope"], item["expression"],
            None, outcome, simulated_at=simulated_at, reason=reason,
        )

    def save_results(self, metrics, source, scope, expression, check, outcome,
                     simulated_at=None, reason=None):
        """Store the result of one alpha in results/.

        `check` is the result of `BrainAPI.check_submission`: it says whether
        the alpha can be submitted and which checks failed. `submittable` is
        empty when the check endpoint could not be reached (dead session) —
        that is distinguishable from False (reached it and it was blocked).

        `simulated_at` is when we posted /simulations — passed in from outside
        because that moment happens in the slot, not here.

        `reason` is why the alpha could not be submitted, in words a reader
        understands. By default it comes from const.OUTCOME_REASON[outcome]; the
        caller can pass a more specific reason (with the name of the failed
        check, for instance).
        """
        check = check or {}
        row = {
            "simulated_at": simulated_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "alpha_created_at": (metrics.get("raw") or {}).get("dateCreated"),
            "alpha_id": metrics.get("alpha_id"),
            "source": source,
            "region": scope["region"],
            "delay": scope["delay"],
            "universe": scope["universe"],
            "sharpe": metrics.get("sharpe"),
            "turnover": metrics.get("turnover"),
            "fitness": metrics.get("fitness"),
            "returns": metrics.get("returns"),
            "drawdown": metrics.get("drawdown"),
            "margin": metrics.get("margin"),
            "pnl": metrics.get("pnl"),
            "book_size": metrics.get("book_size"),
            "long_count": metrics.get("long_count"),
            "short_count": metrics.get("short_count"),
            "start_date": metrics.get("start_date"),
            "submittable": check.get("submittable"),
            "outcome": outcome,
            "reason": reason or const.OUTCOME_REASON[outcome],
            "failed_checks": ";".join(check.get("failed", [])),
            "expression": expression,
        }
        row = {key: _one_line(value) for key, value in row.items()}
        path = self.outcome_csv_path[outcome]
        self.results_dir.mkdir(parents=True, exist_ok=True)
        self.alpha_dir.mkdir(parents=True, exist_ok=True)
        # The header is written by whoever creates the file. `exists()` and the
        # append are not atomic, but the caller holds the dispatcher's lock
        # around this call, so only one slot can be here at a time.
        # An empty file counts as a file without a header: a file left behind
        # by an interrupted run would otherwise turn its first row into the
        # header, and that row would be lost to every reader.
        write_header = not path.exists() or path.stat().st_size == 0
        with path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=const.METRICS_CSV_COLUMNS)
            if write_header:
                writer.writeheader()
            writer.writerow(row)
        if metrics.get("alpha_id"):
            (self.alpha_dir / f"{metrics['alpha_id']}.json").write_text(
                json.dumps(metrics["raw"], indent=2, default=str)
            )
        return row
