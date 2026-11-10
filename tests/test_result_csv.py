"""The result CSVs: one record per line, and a header that is never lost.

A CSV is read by line. A record whose text carries a newline spreads over
several lines, and every line-based reader — grep, awk, a diff, a quick
`wc -l` — then counts fragments instead of records. The readable form of an
alpha (a comment plus named assignments) and the body of an error message
both carry newlines, so the store has to flatten them.

The second thing these tests protect is the header. The five result files
are appended, not truncated, so a file that an interrupted run left behind
is empty and has no header: the first row written into it would be read as
the header, and that record would be lost to every reader.
"""

import csv

from Functions.submit.result_store import ResultStore

from conftest import read_rows


def _store(results_dir):
    return ResultStore(results_dir, results_dir / "alphas", None)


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


def _scope():
    return {"region": "GLB", "delay": 1, "universe": "TOP3000"}


def test_a_record_with_a_multiline_expression_stays_on_one_line(results_dir):
    """The readable form has newlines; the record must not."""
    store = _store(results_dir)

    store.save_results(
        _metrics(), "reverse", _scope(),
        "/* comment\n   more text */\nadd(a, b)", None, "check_failed",
    )

    lines = (results_dir / "potential_submit.csv").read_text().splitlines()
    assert len(lines) == 2, "the header and one record, nothing else"
    row = read_rows(results_dir / "potential_submit.csv")[0]
    assert "\n" not in row["expression"]
    assert "add(a, b)" in row["expression"]


def test_a_reason_with_a_multiline_body_stays_on_one_line(results_dir):
    """An error message can carry the body of a platform answer."""
    store = _store(results_dir)

    store.save_results(
        _metrics(), "original", _scope(), "add(a, b)", None, "simulation_error",
        reason="HTTP 500:\n{\"message\": \"boom\"}\n",
    )

    lines = (results_dir / "failed_submit.csv").read_text().splitlines()
    assert len(lines) == 2
    row = read_rows(results_dir / "failed_submit.csv")[0]
    assert "\n" not in row["reason"]


def test_an_empty_file_gets_the_header(results_dir):
    """A file left behind by an interrupted run is empty, not headerless."""
    path = results_dir / "failed_submit.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")

    _store(results_dir).save_results(
        _metrics(), "original", _scope(), "add(a, b)", None,
        "sharpe_below_threshold",
    )

    rows = read_rows(path)
    assert len(rows) == 1
    assert rows[0]["outcome"] == "sharpe_below_threshold"


def test_the_first_record_of_a_new_file_keeps_its_own_header(results_dir):
    """The header is written once, and the first record is not mistaken for it."""
    store = _store(results_dir)

    store.save_results(
        _metrics("aaa"), "original", _scope(), "add(a, b)", None,
        "sharpe_below_threshold",
    )
    store.save_results(
        _metrics("bbb"), "original", _scope(), "add(c, d)", None,
        "sharpe_below_threshold",
    )

    path = results_dir / "failed_submit.csv"
    with path.open(newline="") as f:
        rows = list(csv.reader(f))
    assert len(rows) == 3
    assert rows[0][0] == "simulated_at"
    assert [row[2] for row in rows[1:]] == ["aaa", "bbb"]


def test_the_rows_of_every_file_share_one_header(results_dir):
    """The five files are read together, so their columns have to match."""
    store = _store(results_dir)

    store.save_results(_metrics("aaa"), "original", _scope(), "add(a, b)",
                       None, "sharpe_below_threshold")
    store.save_results(_metrics("bbb"), "reverse", _scope(), "reverse(add(a, b))",
                       {"submittable": False, "failed": ["LOW_SHARPE"]},
                       "check_failed")

    headers = []
    for name in ("failed_submit.csv", "potential_submit.csv"):
        with (results_dir / name).open(newline="") as f:
            headers.append(next(csv.reader(f)))
    assert headers[0] == headers[1]
