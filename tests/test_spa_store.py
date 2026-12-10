"""The SPA store: bar, table routing, mmap/txt alignment, mode independence."""

from Functions import constants as const
from Functions.submit.spa_store import SpaStore
from conftest import FakeLogin, branch_rows, run_dispatcher


def test_spa_bar_boundaries():
    assert const.spa_qualifies(1.3, 0.0) is False
    assert const.spa_qualifies(-1.3, 0.5) is False
    assert const.spa_qualifies(-1.3, 2.0) is True
    assert const.spa_qualifies(1.31, 0.0) is True
    assert const.spa_qualifies(-2.0, None) is True
    assert const.spa_qualifies(1.1, 2.0) is False
    assert const.spa_qualifies(1.11, 1.01) is True
    assert const.spa_qualifies(-1.11, -1.01) is True
    assert const.spa_qualifies(1.11, 1.0) is False
    assert const.spa_qualifies(1.11, 0.99) is False
    assert const.spa_qualifies(1.11, None) is False
    assert const.spa_qualifies(None, 2.0) is False


def test_spa_bar_chn_is_signed_and_higher():
    # CHN compares the SIGNED value against 1.9 / 1.6 and is not satisfied
    # by a strong negative alpha the way a magnitude region is.
    assert const.spa_qualifies(-2.0, 0.0, "CHN") is False
    assert const.spa_qualifies(1.9, 0.0, "CHN") is False
    assert const.spa_qualifies(1.91, 0.0, "CHN") is True
    assert const.spa_qualifies(1.6, 2.0, "CHN") is False
    assert const.spa_qualifies(1.61, 1.01, "CHN") is True
    assert const.spa_qualifies(1.61, 1.0, "CHN") is False
    assert const.spa_qualifies(1.61, -1.5, "CHN") is False
    assert const.spa_qualifies(1.5, 0.0, "CHN") is False
    # The same numbers pass outside CHN: 1.5 > 1.3 on the magnitude.
    assert const.spa_qualifies(1.5, 0.0, "USA") is True
    assert const.spa_qualifies(-2.0, 0.0, "USA") is True
    assert const.spa_qualifies(float("nan"), 2.0) is False
    assert const.spa_qualifies(float("inf"), 2.0) is False


def test_spa_bar_delay0():
    # Delay 0 bar is higher than delay 1: non-CHN 1.7 / 1.5 with fitness 1.3.
    assert const.spa_qualifies(1.7, 0.0, "USA", 0) is False
    assert const.spa_qualifies(1.71, 0.0, "USA", 0) is True
    assert const.spa_qualifies(-1.71, 0.0, "USA", 0) is True
    assert const.spa_qualifies(1.5, 2.0, "USA", 0) is False
    assert const.spa_qualifies(1.51, 1.31, "USA", 0) is True
    assert const.spa_qualifies(1.51, 1.3, "USA", 0) is False
    assert const.spa_qualifies(-1.51, -1.31, "USA", 0) is True
    # The same alpha is judged by the delay-1 bar when delay is 1 / omitted.
    assert const.spa_qualifies(1.51, 1.31, "USA", 1) is True
    assert const.spa_qualifies(1.31, 0.0, "USA", 1) is True
    assert const.spa_qualifies(1.31, 0.0, "USA", 0) is False
    # CHN delay 0: signed, 3.0 / 2.8 (and >2.6) with fitness 1.5.
    assert const.spa_qualifies(-3.1, 2.0, "CHN", 0) is False
    assert const.spa_qualifies(3.0, 0.0, "CHN", 0) is False
    assert const.spa_qualifies(3.01, 0.0, "CHN", 0) is True
    assert const.spa_qualifies(2.8, 2.0, "CHN", 0) is False
    assert const.spa_qualifies(2.81, 1.51, "CHN", 0) is True
    assert const.spa_qualifies(2.81, 1.5, "CHN", 0) is False
    assert const.spa_qualifies(2.81, -1.6, "CHN", 0) is False
    assert const.spa_qualifies(2.0, 2.0, "CHN", 0) is False


def test_append_creates_tables_and_mmap_txt_align(tmp_path):
    root = tmp_path / "SPAlphas"
    store = SpaStore(root)
    scope = {"region": "USA", "delay": 1, "universe": "TOP2000"}
    assert store.root.exists()
    assert store.append(scope, -1.9, -1.2, "rank(a)") is True
    assert store.append(scope, 1.2, 1.1, "add(a, b)") is True
    assert store.append(scope, 1.2, 0.5, "ts_mean(a, 5)") is False
    assert store.read(scope) == [(-1.9, -1.2, "rank(a)"), (1.2, 1.1, "add(a, b)")]
    folder = root / "USA_1_TOP2000"
    assert (folder / "count.txt").read_text() == "2;30;FALSE\n"
    assert (folder / "sharpe.dat").stat().st_size == 16
    assert (folder / "fitness.dat").stat().st_size == 16
    assert (folder / "expression.txt").read_text() == "rank(a)\nadd(a, b)\n"
    other = {"region": "GLB", "delay": 0, "universe": "MINVOL1M"}
    assert store.append(other, 1.71, None, "sqrt(c)") is True
    assert store.read(other) == [(1.71, 0.0, "sqrt(c)")]
    store.close()
    # Reopening reads the persisted rows and keeps appending after them.
    reopened = SpaStore(root)
    assert reopened.append(scope, 2.0, 0.2, "rank(d)") is True
    assert reopened.read(scope)[-1] == (2.0, 0.2, "rank(d)")
    reopened.close()


def test_count_txt_real_minimum_reached(tmp_path):
    root = tmp_path / "SPAlphas"
    store = SpaStore(root)
    scope = {"region": "USA", "delay": 1, "universe": "TOP2000"}
    folder = root / "USA_1_TOP2000"
    for index in range(29):
        assert store.append(scope, 2.0, 0.0, f"rank(f{index})") is True
    assert (folder / "count.txt").read_text() == "29;30;FALSE\n"
    assert store.append(scope, 2.0, 0.0, "rank(f29)") is True
    assert (folder / "count.txt").read_text() == "30;30;TRUE\n"
    assert store.append(scope, 2.0, 0.0, "rank(f30)") is True
    assert (folder / "count.txt").read_text() == "31;30;TRUE\n"
    store.close()
    reopened = SpaStore(root)
    assert (folder / "count.txt").read_text() == "31;30;TRUE\n"
    assert reopened.append(scope, 2.0, 0.0, "rank(f31)") is True
    assert (folder / "count.txt").read_text() == "32;30;TRUE\n"
    reopened.close()


def test_expression_newlines_are_flattened(tmp_path):
    store = SpaStore(tmp_path / "SPAlphas")
    scope = {"region": "EUR", "delay": 0, "universe": "TOP2500"}
    assert store.append(scope, 1.71, 1.0, "rank(\n a)") is True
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
