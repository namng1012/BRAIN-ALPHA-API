"""The SPA store: bar, table routing, mmap/txt alignment, mode independence."""

from conftest import FakeLogin, branch_rows, run_dispatcher

from Functions import constants as const
from Functions.submit.spa_store import SpaStore

# A book that clears both new gates: 260 long and 270 short, ratio 0.963.
BOOK = {"long_count": 260, "short_count": 270,
        "fitness_train": 1.0, "fitness_test": 1.0}


def test_spa_bar_boundaries():
    assert const.spa_qualifies(1.3, 0.0, **BOOK) is False
    assert const.spa_qualifies(-1.3, 0.5, **BOOK) is False
    assert const.spa_qualifies(-1.3, 2.0, **BOOK) is True
    assert const.spa_qualifies(1.31, 0.0, **BOOK) is True
    assert const.spa_qualifies(-2.0, None, **BOOK) is True
    assert const.spa_qualifies(1.0, 2.0, **BOOK) is False
    assert const.spa_qualifies(1.01, 1.01, **BOOK) is True
    assert const.spa_qualifies(-1.01, -1.01, **BOOK) is True
    assert const.spa_qualifies(1.01, 1.0, **BOOK) is False
    assert const.spa_qualifies(1.01, 0.99, **BOOK) is False
    assert const.spa_qualifies(1.01, None, **BOOK) is False
    assert const.spa_qualifies(None, 2.0, **BOOK) is False


def test_spa_bar_chn_is_signed_and_higher():
    # CHN compares the SIGNED value against 1.9 / 1.6 and is not satisfied
    # by a strong negative alpha the way a magnitude region is.
    assert const.spa_qualifies(-2.0, 0.0, "CHN", **BOOK) is False
    assert const.spa_qualifies(1.9, 0.0, "CHN", **BOOK) is False
    assert const.spa_qualifies(1.91, 0.0, "CHN", **BOOK) is True
    assert const.spa_qualifies(1.6, 2.0, "CHN", **BOOK) is False
    assert const.spa_qualifies(1.61, 1.01, "CHN", **BOOK) is True
    assert const.spa_qualifies(1.61, 1.0, "CHN", **BOOK) is False
    assert const.spa_qualifies(1.61, -1.5, "CHN", **BOOK) is False
    assert const.spa_qualifies(1.5, 0.0, "CHN", **BOOK) is False
    # The same numbers pass outside CHN: 1.5 > 1.3 on the magnitude.
    assert const.spa_qualifies(1.5, 0.0, "USA", **BOOK) is True
    assert const.spa_qualifies(-2.0, 0.0, "USA", **BOOK) is True
    assert const.spa_qualifies(float("nan"), 2.0, **BOOK) is False
    assert const.spa_qualifies(float("inf"), 2.0, **BOOK) is False


def test_spa_bar_delay0():
    # Delay 0 bar is higher than delay 1: non-CHN 1.7 / 1.3 with fitness 1.3.
    assert const.spa_qualifies(1.7, 0.0, "USA", 0, **BOOK) is False
    assert const.spa_qualifies(1.71, 0.0, "USA", 0, **BOOK) is True
    assert const.spa_qualifies(-1.71, 0.0, "USA", 0, **BOOK) is True
    assert const.spa_qualifies(1.3, 2.0, "USA", 0, **BOOK) is False
    assert const.spa_qualifies(1.31, 1.31, "USA", 0, **BOOK) is True
    assert const.spa_qualifies(1.31, 1.3, "USA", 0, **BOOK) is False
    assert const.spa_qualifies(-1.31, -1.31, "USA", 0, **BOOK) is True
    # The same alpha is judged by the delay-1 bar when delay is 1 / omitted.
    assert const.spa_qualifies(1.31, 1.31, "USA", 1, **BOOK) is True
    assert const.spa_qualifies(1.01, 1.01, "USA", 1, **BOOK) is True
    assert const.spa_qualifies(1.01, 1.01, "USA", 0, **BOOK) is False
    # CHN delay 0: signed, 2.5 / 2.2 with fitness 1.5.
    assert const.spa_qualifies(-3.1, 2.0, "CHN", 0, **BOOK) is False
    assert const.spa_qualifies(2.5, 0.0, "CHN", 0, **BOOK) is False
    assert const.spa_qualifies(2.51, 0.0, "CHN", 0, **BOOK) is True
    assert const.spa_qualifies(2.2, 2.0, "CHN", 0, **BOOK) is False
    assert const.spa_qualifies(2.21, 1.51, "CHN", 0, **BOOK) is True
    assert const.spa_qualifies(2.21, 1.5, "CHN", 0, **BOOK) is False
    assert const.spa_qualifies(2.21, -1.6, "CHN", 0, **BOOK) is False


def test_the_count_floor_is_asked_of_every_leg():
    """Both sides must reach `COUNT_FLOOR`; a missing count fails."""
    floor = const.COUNT_FLOOR
    HALVES = {"fitness_train": 1.0, "fitness_test": 1.0}
    assert const.spa_qualifies(2.0, 2.0, "USA", 1, floor, floor, **HALVES) is True
    assert const.spa_qualifies(2.0, 2.0, "USA", 1, floor - 1, floor, **HALVES) is False
    assert const.spa_qualifies(2.0, 2.0, "USA", 1, floor, floor - 1, **HALVES) is False
    assert const.spa_qualifies(2.0, 2.0, "USA", 1, None, floor, **HALVES) is False
    assert const.spa_qualifies(2.0, 2.0, "USA", 1, floor, None, **HALVES) is False
    # A sharpe strong enough for the top route does not buy a thin book.
    assert const.spa_qualifies(9.0, 9.0, "USA", 1, 10, 10, **HALVES) is False


def test_the_train_test_floor_is_asked_of_every_leg():
    """Both halves must clear `FITNESS_TRAIN_TEST_FLOOR`; a missing half fails."""
    floor = const.FITNESS_TRAIN_TEST_FLOOR
    L, S = 260, 270
    # A sharpe strong enough for the top route does not buy an unstable leg.
    assert const.spa_qualifies(9.0, 9.0, "USA", 1, L, S,
                               fitness_train=floor + 0.5, fitness_test=floor + 0.5) is True
    assert const.spa_qualifies(9.0, 9.0, "USA", 1, L, S,
                               fitness_train=floor, fitness_test=floor + 0.5) is False
    assert const.spa_qualifies(9.0, 9.0, "USA", 1, L, S,
                               fitness_train=floor + 0.5, fitness_test=floor) is False
    assert const.spa_qualifies(9.0, 9.0, "USA", 1, L, S,
                               fitness_train=None, fitness_test=floor + 0.5) is False
    assert const.spa_qualifies(9.0, 9.0, "USA", 1, L, S,
                               fitness_train=floor + 0.5, fitness_test=None) is False
    # The comparison is on the magnitude outside CHN, signed inside it.
    assert const.spa_qualifies(9.0, 9.0, "USA", 1, L, S,
                               fitness_train=-1.0, fitness_test=-1.0) is True
    assert const.spa_qualifies(9.0, 9.0, "CHN", 1, L, S,
                               fitness_train=-1.0, fitness_test=-1.0) is False


def test_the_balance_band_is_asked_only_by_the_store():
    """`long/short` must sit in `SPA_BALANCE_BAND`; an empty side fails."""
    low, high = const.SPA_BALANCE_BAND
    HALVES = {"fitness_train": 1.0, "fitness_test": 1.0}
    assert const.book_is_balanced(250, 250) is True
    assert const.book_is_balanced(250, 0) is False
    assert const.book_is_balanced(0, 250) is False
    # 260/270 sits inside the band, 260/100 does not.
    assert const.spa_qualifies(2.0, 2.0, "USA", 1, 260, 270, **HALVES) is True
    assert const.spa_qualifies(2.0, 2.0, "USA", 1, 260, 100, **HALVES) is False
    # The edges of the band are inclusive.
    assert const.book_is_balanced(high * 1000, 1000) is True
    assert const.book_is_balanced(low * 1000, 1000) is True
    assert const.book_is_balanced(high * 1000 + 1, 1000) is False


def test_append_creates_tables_and_mmap_txt_align(tmp_path):
    root = tmp_path / "SPAlphas"
    store = SpaStore(root)
    scope = {"region": "USA", "delay": 1, "universe": "TOP2000"}
    assert store.root.exists()
    assert store.append(scope, -1.9, -1.2, "rank(a)", **BOOK) is True
    assert store.append(scope, 1.2, 1.1, "add(a, b)", **BOOK) is True
    assert store.append(scope, 1.2, 0.5, "ts_mean(a, 5)", **BOOK) is False
    assert store.read(scope) == [(-1.9, -1.2, "rank(a)"), (1.2, 1.1, "add(a, b)")]
    folder = root / "USA_1_TOP2000"
    assert (folder / "count.txt").read_text() == "2;5;FALSE\n"
    assert (folder / "sharpe.dat").stat().st_size == 16
    assert (folder / "fitness.dat").stat().st_size == 16
    assert (folder / "expression.txt").read_text() == "rank(a)\nadd(a, b)\n"
    other = {"region": "GLB", "delay": 0, "universe": "MINVOL1M"}
    assert store.append(other, 1.71, None, "sqrt(c)", **BOOK) is True
    assert store.read(other) == [(1.71, 0.0, "sqrt(c)")]
    store.close()
    # Reopening reads the persisted rows and keeps appending after them.
    reopened = SpaStore(root)
    assert reopened.append(scope, 2.0, 0.2, "rank(d)", **BOOK) is True
    assert reopened.read(scope)[-1] == (2.0, 0.2, "rank(d)")
    reopened.close()


def test_count_txt_real_minimum_reached(tmp_path):
    root = tmp_path / "SPAlphas"
    store = SpaStore(root)
    scope = {"region": "USA", "delay": 1, "universe": "TOP2000"}
    folder = root / "USA_1_TOP2000"
    for index in range(4):
        assert store.append(scope, 2.0, 0.0, f"rank(f{index})", **BOOK) is True
    assert (folder / "count.txt").read_text() == "4;5;FALSE\n"
    assert store.append(scope, 2.0, 0.0, "rank(f4)", **BOOK) is True
    assert (folder / "count.txt").read_text() == "5;5;TRUE\n"
    assert store.append(scope, 2.0, 0.0, "rank(f5)", **BOOK) is True
    assert (folder / "count.txt").read_text() == "6;5;TRUE\n"
    store.close()
    reopened = SpaStore(root)
    assert (folder / "count.txt").read_text() == "6;5;TRUE\n"
    assert reopened.append(scope, 2.0, 0.0, "rank(f6)", **BOOK) is True
    assert (folder / "count.txt").read_text() == "7;5;TRUE\n"
    reopened.close()


def test_expression_newlines_are_flattened(tmp_path):
    store = SpaStore(tmp_path / "SPAlphas")
    scope = {"region": "EUR", "delay": 0, "universe": "TOP2500"}
    assert store.append(scope, 1.71, 1.0, "rank(\n a)", **BOOK) is True
    assert store.read(scope) == [(1.71, 1.0, "rank(  a)")]
    store.close()


def test_spa_is_independent_of_mode_verdict(mock_brain, dispatcher, results_dir, tmp_path):
    mock_brain.plan = {"simulate": "ok", "sharpe": 1.45, "fitness": 1.1}
    # theme threshold is 1.0 on delay 1, so this also clears theme; the
    # store must have it regardless of the mode branch.
    run_dispatcher(dispatcher, items=1, expression="add(spa_field, b)")
    scope = {"region": "GLB", "delay": 1, "universe": "MINVOL1M"}
    rows = dispatcher.spa_store.read(scope)
    assert rows == [(1.45, 1.1, "add(spa_field, b)")]
    dispatcher.spa_store.close()


def test_below_spa_bar_is_not_stored(mock_brain, dispatcher, results_dir):
    mock_brain.plan = {"simulate": "ok", "sharpe": 0.5}
    run_dispatcher(dispatcher, items=1)
    scope = {"region": "GLB", "delay": 1, "universe": "MINVOL1M"}
    assert dispatcher.spa_store.read(scope) == []
    dispatcher.spa_store.close()


def test_mode_rejected_alpha_still_enters_spa(mock_brain, results_dir):
    # regular delay-1 threshold is 1.58: |sharpe|=1.2 fails the mode, but
    # 1.2 > 1.1 with |fitness| > 1.0 clears SPA.
    import requests

    from Functions.auth.session_guard import SessionGuard
    from Functions.submit.dispatcher import SubmitDispatcher
    from Functions.submit.result_store import ResultStore

    mock_brain.plan = {"simulate": "ok", "sharpe": 1.2, "fitness": 1.2}
    guard = SessionGuard(FakeLogin(mock_brain.base_url), requests.Session())
    dispatcher = SubmitDispatcher(
        guard, slots=1, multi=False, mode="regular",
        store=ResultStore(mode="regular", results_root=results_dir, alpha_root=results_dir),
        trace_path=results_dir / "measured_trace.log",
        measured_log_path=results_dir / "measured_alphas.jsonl",
    )
    run_dispatcher(dispatcher, items=1, expression="add(spa_field, b)")
    scope = {"region": "GLB", "delay": 1, "universe": "MINVOL1M"}
    assert dispatcher.spa_store.read(scope) == [(1.2, 1.2, "add(spa_field, b)")]
    assert branch_rows(results_dir, const.FAIL_BRANCH)
    dispatcher.spa_store.close()
