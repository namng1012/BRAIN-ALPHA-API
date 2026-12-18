"""Where the measurement of every alpha is written down.

Two things are stored: the row of the outcome CSV (one row per alpha, in
one of the branch files) and the raw JSON of the alpha itself. Both live
in `results/`, which is gitignored.

Every row is written TWICE: into the `session_` file of its branch, which
holds the run that is going on, and into the `total_` file of the same
branch, which holds the whole day. The day is resolved when the row is
written, so a run that crosses midnight puts the rows that come after
midnight into the files of the next day.
"""

import csv
import json
from datetime import datetime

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

    The rows go into the file of their branch (see `const.outcome_branch`):
    the candidates of the mode of the run, or the fail branch for every
    alpha that did not make it. Every branch has a `session_` file and a
    `total_` file, and a row is written into both.

    The CSV files are appended, not truncated: a killed run still keeps the
    alphas it already measured. The `session_` files are the exception —
    the pipeline clears them when the run starts.

    Every record is one physical line: the text of a row is flattened before
    it is written (see `_one_line`), so a row stays readable with the tools
    that read a CSV by the line.
    """

    def __init__(self, mode="theme", results_root=None, alpha_root=None):
        self.mode = mode
        self.results_root = (results_root if results_root is not None
                             else const.RESULTS_ROOT)
        self.alpha_root = (alpha_root if alpha_root is not None
                           else const.RESULTS_ROOT)

    def save_failure(self, item, simulated_at, reason, outcome="simulation_error",
                     alpha_id=None, metrics=None):
        """Write the row of an alpha that failed before it got an alpha_id.

        An alpha that fails at the POST step has no metrics, so the measured
        columns stay empty. The row still goes to the fail branch with the
        outcome that says what happened — the reason sits in the `reason`
        column.

        The outcome is a parameter because not every failure of this kind is
        the same kind of failure: a poll that timed out is a SYSTEM error (the
        simulation is still running on the platform, the alpha may still be
        born), and the `outcome` column is what tells the reader which one it
        is.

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
            outcome, simulated_at=simulated_at, reason=reason,
            operator_count=item.get("operator_count"),
            operator_count_effective=item.get("operator_count_effective"),
            sources=item.get("sources"),
        )

    def save_results(self, metrics, source, scope, expression, outcome,
                     simulated_at=None, reason=None, operator_count=None,
                     operator_count_effective=None, sources=None):
        """Store the result of one alpha in results/.

        `simulated_at` is when we posted /simulations — passed in from outside
        because that moment happens in the slot, not here.

        `reason` is why the alpha did not make it, in words a reader
        understands. By default it comes from const.OUTCOME_REASON[outcome]; the
        caller can pass a more specific reason.

        `operator_count` is the number of operators the platform charges and
        `operator_count_effective` the number the project charges (the
        backfill operators are free). They are the numbers a reader checks
        the Power Pool shape of a candidate against, so they are written on
        every row, not only on the candidates.

        `sources` is the recipe of a `spa-regular` blend, as the builder wrote
        it under that key: the template, the weight it drew, the rows of the
        table and the sharpe of those two rows. It is None for every alpha of
        every other mode, and then the four columns stay empty.
        """
        recipe = self._recipe(sources)
        row = {
            "simulated_at": simulated_at or datetime.now(const.TZ).isoformat(timespec="seconds"),
            "alpha_created_at": (metrics.get("raw") or {}).get("dateCreated"),
            "alpha_id": metrics.get("alpha_id"),
            "source": source,
            "mode": self.mode,
            "region": scope["region"],
            "delay": scope["delay"],
            "universe": scope["universe"],
            "sharpe": metrics.get("sharpe"),
            "turnover": metrics.get("turnover"),
            "fitness": metrics.get("fitness"),
            "fitness_train": metrics.get("fitness_train"),
            "fitness_test": metrics.get("fitness_test"),
            "returns": metrics.get("returns"),
            "drawdown": metrics.get("drawdown"),
            "margin": metrics.get("margin"),
            "pnl": metrics.get("pnl"),
            "book_size": metrics.get("book_size"),
            "long_count": metrics.get("long_count"),
            "short_count": metrics.get("short_count"),
            "start_date": metrics.get("start_date"),
            "operator_count": operator_count,
            "operator_count_effective": operator_count_effective,
            "outcome": outcome,
            "reason": reason or const.OUTCOME_REASON[outcome],
            "expression": expression,
            **recipe,
        }
        row = {key: _one_line(value) for key, value in row.items()}
        delay = scope["delay"]
        branch = const.outcome_branch(self.mode, delay, outcome)
        for path in self._paths(branch):
            self._append(path, row)
        alpha_id = metrics.get("alpha_id")
        if alpha_id:
            folder = self._alpha_folder()
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{alpha_id}.json").write_text(
                json.dumps(metrics["raw"], indent=2, default=str)
            )
        return row

    @staticmethod
    def _recipe(sources):
        """The four columns that say how a blend was made.

        The value is written with `;` between the two of a pair, not with a
        comma: a comma would be read as a column separator by every reader of
        the file that does not quote its fields.
        """
        if not sources:
            return {"template": "", "weight": "", "leg_rows": "", "leg_sharpe": ""}
        rows = sources.get("rows") or []
        sharpes = sources.get("sharpe") or []
        return {
            "template": sources.get("template", ""),
            "weight": sources.get("value", ""),
            "leg_rows": ";".join(str(row) for row in rows),
            "leg_sharpe": ";".join(f"{sharpe:.4f}" for sharpe in sharpes),
        }

    def _paths(self, branch):
        """The session file and the total file of a branch, for today.

        The day is resolved HERE, at the moment the row is written: a run
        that crosses midnight writes the rows that come after midnight into
        the files of the next day.
        """
        day = const.daily_results_dir(root=self.results_root)
        return day / f"session_{branch}.csv", day / f"total_{branch}.csv"

    def _alpha_folder(self):
        """The folder of the per-alpha JSON snapshots, for today."""
        return const.daily_results_dir(root=self.alpha_root) / "alphas"

    @staticmethod
    def _append(path, row):
        """Append one row to a result CSV, writing the header when needed.

        The header is written by whoever creates the file. `exists()` and the
        append are not atomic, but the caller holds the dispatcher's lock
        around this call, so only one slot can be here at a time.
        An empty file counts as a file without a header: a file left behind
        by an interrupted run would otherwise turn its first row into the
        header, and that row would be lost to every reader.
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        write_header = not path.exists() or path.stat().st_size == 0
        with path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=const.METRICS_CSV_COLUMNS)
            if write_header:
                writer.writeheader()
            writer.writerow(row)
