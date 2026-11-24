"""The result CSVs: one record per line, and a header that is never lost.

A CSV is read by line. A record whose text carries a newline spreads over
several lines, and every line-based reader — grep, awk, a diff, a quick
`wc -l` — then counts fragments instead of records. The readable form of
an alpha (a comment plus named assignments) and the body of an error message
both carry newlines, so the store has to flatten them.

The second thing these tests protect is the header. The result files are
appended, not truncated, so a file that an interrupted run left behind is
empty and has no header: the first row written into it would be read as
the header, and that record would be lost to every reader.

The third thing is the pair of files: every row is written into the
`session_` file of its branch (the alphas of the run that is going on)
and into the `total_` file of the same branch (the alphas of the day).
"""

import csv

from Functions import constants as const
from Functions.submit.result_store import ResultStore

from conftest import branch_rows, day_dir, read_rows, total_rows


def _store(results_dir, mode="theme"):
    return ResultStore(mode=mode, results_root=results_dir, alpha_root=results_dir)


def _metrics(alpha_id="abc123", sharpe=1.5):
    return {
        "alpha_id": alpha_id,
        "sharpe": sharpe,
        "turnover": 0.2,
        "fitness": 0.8,
        "returns": 0.1,
        "drawdown": 0.05,
        "margin": 0.01,
        "pnl": 1000,
        "book_size": 20000000,
        "long_count": 100,
        "short_count": 120,
        "start_date": "2014-01-01",
        "raw": {"dateCreated": "2026-11-09T11:15:43-05:00"},
    }


def _scope(delay=1):
    return {"region": "GLB", "delay": delay, "universe": "TOP3000"}


def test_a_record_with_a_multiline_expression_stays_on_one_line(results_dir):
    """The readable form has newlines; the record must not."""
    store = _store(results_dir)

    store.save_results(
        _metrics(), "original", _scope(),
        "/* comment\n   more text */\nadd(a, b)", "potential",
    )

    path = day_dir(results_dir) / "session_theme_potential.csv"
    lines = path.read_text().splitlines()
    assert len(lines) == 2, "the header and one record, nothing else"
    row = read_rows(path)[0]
    assert "\n" not in row["expression"]
    assert "add(a, b)" in row["expression"]


def test_a_reason_with_a_multiline_body_stays_on_one_line(results_dir):
    """An error message can carry the body of a platform answer."""
    store = _store(results_dir)

    store.save_results(
        _metrics(), "original", _scope(), "add(a, b)", "simulation_error",
        reason="HTTP 500:\n{\"message\": \"boom\"}\n",
    )

    path = day_dir(results_dir) / "session_fail_alphas.csv"
    lines = path.read_text().splitlines()
    assert len(lines) == 2
    row = read_rows(path)[0]
    assert "\n" not in row["reason"]


def test_an_empty_file_gets_the_header(results_dir):
    """A file left behind by an interrupted run is empty, not headerless."""
    path = day_dir(results_dir) / "session_fail_alphas.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")

    _store(results_dir).save_results(
        _metrics(), "original", _scope(), "add(a, b)",
        "sharpe_below_threshold",
    )

    rows = read_rows(path)
    assert len(rows) == 1
    assert rows[0]["outcome"] == "sharpe_below_threshold"


def test_the_first_record_of_a_new_file_keeps_its_own_header(results_dir):
    """The header is written once, and the first record is not mistaken for it."""
    store = _store(results_dir)

    store.save_results(
        _metrics("aaa"), "original", _scope(), "add(a, b)",
        "sharpe_below_threshold",
    )
    store.save_results(
        _metrics("bbb"), "original", _scope(), "add(c, d)",
        "sharpe_below_threshold",
    )

    path = day_dir(results_dir) / "session_fail_alphas.csv"
    with path.open(newline="") as f:
        rows = list(csv.reader(f))
    assert len(rows) == 3
    assert rows[0][0] == "simulated_at"
    assert [row[2] for row in rows[1:]] == ["aaa", "bbb"]


def test_the_rows_of_every_file_share_one_header(results_dir):
    """The files are read together, so their columns have to match."""
    store = _store(results_dir)

    store.save_results(_metrics("aaa"), "original", _scope(), "add(a, b)",
                       "sharpe_below_threshold")
    store.save_results(_metrics("bbb"), "original", _scope(), "add(c, d)",
                       "potential")

    headers = []
    for name in ("session_fail_alphas.csv", "session_theme_potential.csv"):
        with (day_dir(results_dir) / name).open(newline="") as f:
            headers.append(next(csv.reader(f)))
    assert headers[0] == headers[1]


def test_every_row_is_written_into_the_session_file_and_the_total_file(results_dir):
    """The session file holds the run, the total file holds the day."""
    store = _store(results_dir)

    store.save_results(_metrics("aaa"), "original", _scope(), "add(a, b)",
                       "potential")

    assert [row["alpha_id"] for row in branch_rows(results_dir, "theme_potential")] == ["aaa"]
    assert [row["alpha_id"] for row in total_rows(results_dir, "theme_potential")] == ["aaa"]


def test_the_total_file_keeps_the_rows_of_the_earlier_runs(results_dir):
    """The total file is only appended to: it holds every run of the day."""
    store = _store(results_dir)

    store.save_results(_metrics("aaa"), "original", _scope(), "add(a, b)",
                       "potential")
    store.save_results(_metrics("bbb"), "original", _scope(), "add(c, d)",
                       "potential")

    assert [row["alpha_id"] for row in total_rows(results_dir, "theme_potential")] == ["aaa", "bbb"]
    assert [row["alpha_id"] for row in branch_rows(results_dir, "theme_potential")] == ["aaa", "bbb"]


def test_the_mode_of_the_run_is_written_in_the_row(results_dir):
    """The threshold the alpha was judged by depends on the mode."""
    _store(results_dir, mode="regular").save_results(
        _metrics("aaa"), "original", _scope(delay=0), "add(a, b)", "potential")

    row = branch_rows(results_dir, "regular_potential_D0")[0]
    assert row["mode"] == "regular"


def test_a_regular_run_on_delay_one_writes_to_its_own_branch(results_dir):
    """The D0 and D1 branches of a regular run are two different files."""
    _store(results_dir, mode="regular").save_results(
        _metrics("aaa"), "original", _scope(delay=1), "add(a, b)", "potential")

    assert branch_rows(results_dir, "regular_potential_D1")
    assert branch_rows(results_dir, "regular_potential_D0") == []


# -- the clearing of the session files -------------------------------------


def test_the_start_of_a_run_clears_both_delays_of_the_regular_mode(results_dir):
    """The delay of an alpha is drawn per alpha, so both branches are cleared.

    A run can hold alphas of delay 0 and alphas of delay 1. A file left
    over from an earlier run would be read as the alphas of this one.
    """
    store = _store(results_dir, mode="regular")
    store.save_results(_metrics("aaa"), "original", _scope(delay=0), "add(a, b)",
                       "potential")
    store.save_results(_metrics("bbb"), "original", _scope(delay=1), "add(c, d)",
                       "potential")

    const.clear_session_files("regular", root=results_dir)

    assert branch_rows(results_dir, "regular_potential_D0") == []
    assert branch_rows(results_dir, "regular_potential_D1") == []


def test_the_start_of_a_run_clears_the_fail_branch_as_well(results_dir):
    """The fail branch holds the alphas of the run too, so it is cleared."""
    store = _store(results_dir, mode="regular")
    store.save_results(_metrics("aaa"), "original", _scope(delay=0), "add(a, b)",
                       "sharpe_below_threshold")

    const.clear_session_files("regular", root=results_dir)

    assert branch_rows(results_dir, "fail_alphas") == []


def test_the_start_of_a_run_leaves_the_total_files_alone(results_dir):
    """The total file holds the day: it is only ever appended to."""
    store = _store(results_dir, mode="regular")
    store.save_results(_metrics("aaa"), "original", _scope(delay=0), "add(a, b)",
                       "potential")

    const.clear_session_files("regular", root=results_dir)

    assert [row["alpha_id"] for row in total_rows(results_dir, "regular_potential_D0")] == ["aaa"]
