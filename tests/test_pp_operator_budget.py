"""The shape of a Power Pool Alpha: the operator budget and the field count.

The rules are the ones of BRAIN Consultant, "Power Pool Alpha", mục 3.1:

- at most 8 operators, counting every use of an operator and EXEMPTING
  `ts_backfill` and `group_backfill`;
- at most 3 unique MATRIX and VECTOR data fields, the grouping fields not
  counting — neither the builtin ones nor the GROUP field the group
  operators group by.

What is tested here:

- the two counts of the expression (the platform's and the project's);
- the budget of the mode `theme` (8) and of the other two (14);
- the shape gate that keeps a non-Power-Pool alpha out of the candidate
  branch of the mode `theme`.
"""

import csv

import pytest

from Functions import constants as const
from Functions.catalog.data import CatalogBuilder
from Functions.generation.expression_builder import ExpressionBuilder
from Functions.submit.dispatcher import SubmitDispatcher
from Functions.submit.result_store import ResultStore
from Functions.trigger.knobs import apply_mode
from main import RunLogic


@pytest.fixture(scope="module")
def builder():
    """The catalog builder over the cache of the machine."""
    return CatalogBuilder(min_coverage=0.0)


# -- 1. The counting rule ---------------------------------------------------

def test_the_platform_count_is_the_number_the_platform_reports():
    """The platform counts a call and an infix operator alike.

    `rank(ts_mean(ts_mean(x, 5), 22))` has three calls and one field: the
    count is 3.
    """
    assert ExpressionBuilder.operator_count(
        "rank(ts_mean(ts_mean(x, 5), 22))") == 3


def test_an_infix_operator_counts_as_one():
    """`a + b` is one operator, not zero."""
    assert ExpressionBuilder.operator_count("add(a, b)") == 1
    assert ExpressionBuilder.operator_count("a + b") == 1


def test_the_backfill_operators_are_free():
    """A backfill call costs nothing, however many of them there are."""
    plain = ExpressionBuilder.operator_count("ts_mean(x, 5)")
    with_backfill = ExpressionBuilder.operator_count("ts_mean(ts_backfill(x, 5), 5)")
    assert ExpressionBuilder.effective_operator_count("ts_mean(x, 5)") == plain
    assert ExpressionBuilder.effective_operator_count(
        "ts_mean(ts_backfill(x, 5), 5)") == plain
    assert ExpressionBuilder.operator_count(
        "ts_mean(ts_backfill(x, 5), 5)") == plain + 1


def test_both_backfill_operators_are_free():
    """`group_backfill` is exempt too, not only `ts_backfill`."""
    expression = "group_backfill(x, 5)"
    assert ExpressionBuilder.operator_count(expression) == 1
    assert ExpressionBuilder.effective_operator_count(expression) == 0


def test_a_backfill_in_the_comment_of_the_readable_form_is_not_counted():
    """The readable form carries a comment; it is not code."""
    expression = "/* original */\nrank(ts_mean(x, 5))"
    assert ExpressionBuilder.operator_count(expression) == 2
    commented = "/* original: ts_backfill(x, 5) */\nrank(ts_mean(x, 5))"
    assert ExpressionBuilder.operator_count(commented) == 2
    assert ExpressionBuilder.effective_operator_count(commented) == 2


def test_both_counts_come_from_one_pass_without_changing_either():
    """`_operator_counts` is exactly the pair the two public counts return."""
    for expression in ("rank(ts_mean(ts_backfill(x, 5), 5))",
                       "group_backfill(x, 5)",
                       "a + ts_rank(b, 5)"):
        assert ExpressionBuilder._operator_counts(expression) == (
            ExpressionBuilder.operator_count(expression),
            ExpressionBuilder.effective_operator_count(expression),
        )


def test_the_effective_count_is_never_above_the_platform_count():
    """The exemption only ever takes operators away."""
    for expression in ("ts_backfill(x, 5)",
                       "group_rank(ts_backfill(a, 5) + ts_backfill(b, 5), sector)",
                       "rank(x)"):
        assert (ExpressionBuilder.effective_operator_count(expression)
                <= ExpressionBuilder.operator_count(expression))


# -- 2. The budget of the mode ----------------------------------------------

def test_the_mode_theme_has_a_budget_of_eight():
    """The Power Pool charges at most 8 operators."""
    assert const.OPERATOR_LIMIT_BY_MODE["theme"] == 8


def test_regular_uses_the_platform_ceiling():
    """`regular` has no project budget: the platform limit is the bound."""
    config = apply_mode({"MODE": "regular", "OPERATOR_LIMIT": 14})
    assert config["OPERATOR_LIMIT"] == 64


def test_theme_regular_keeps_the_project_budget():
    """`theme-regular` is bounded by OPERATOR_LIMIT as configured."""
    assert "theme-regular" not in const.OPERATOR_LIMIT_BY_MODE

    config = apply_mode({"MODE": "theme-regular", "OPERATOR_LIMIT": 14})
    assert config["OPERATOR_LIMIT"] == 14

    config = apply_mode({"MODE": "theme-regular", "OPERATOR_LIMIT": 12})
    assert config["OPERATOR_LIMIT"] == 12


def test_the_mode_theme_overrides_the_operator_limit():
    """The mode decides the budget, so a mail cannot raise it."""
    config = apply_mode({"MODE": "theme", "OPERATOR_LIMIT": 14})
    assert config["OPERATOR_LIMIT"] == 8


def test_a_run_without_a_mode_keeps_its_own_budget():
    """A run that names no mode is not a Power Pool run."""
    config = apply_mode({"OPERATOR_LIMIT": 14})
    assert config["OPERATOR_LIMIT"] == 14


# -- 3. The shape gate ------------------------------------------------------

def _dispatcher(tmp_path, mode):
    return SubmitDispatcher(
        None,
        slots=1,
        store=ResultStore(mode=mode, results_root=tmp_path, alpha_root=tmp_path),
        trace_path=tmp_path / "measured_trace.log",
        measured_log_path=tmp_path / "measured_alphas.jsonl",
        mode=mode,
    )


def _item(**overrides):
    item = {
        "payload": {},
        "description": "",
        "expression": "rank(ts_mean(x, 5))",
        "scope": {"region": "USA", "delay": 1, "universe": "TOP3000"},
        "source": "original",
        "operator_count": 2,
        "operator_count_effective": 2,
        "unique_data_fields": 1,
    }
    item.update(overrides)
    return item


def test_an_alpha_of_the_right_shape_is_a_candidate(tmp_path):
    """An alpha that has the shape clears the gate."""
    dispatcher = _dispatcher(tmp_path, "theme")
    assert dispatcher._pp_shape_violation(_item()) is None


def test_too_many_operators_is_not_a_candidate(tmp_path):
    """Nine operators is over the budget of the Power Pool."""
    dispatcher = _dispatcher(tmp_path, "theme")
    reason = dispatcher._pp_shape_violation(
        _item(operator_count_effective=9))
    assert reason is not None
    assert "9" in reason


def test_too_many_data_fields_is_not_a_candidate(tmp_path):
    """Four unique data fields is over the limit of the Power Pool."""
    dispatcher = _dispatcher(tmp_path, "theme")
    reason = dispatcher._pp_shape_violation(_item(unique_data_fields=4))
    assert reason is not None
    assert "4" in reason


# -- 3b. The rule of the field count ----------------------------------------

def _builder():
    """A builder that counts fields without drawing anything."""
    return ExpressionBuilder.__new__(ExpressionBuilder)


def test_a_field_that_is_read_twice_counts_once():
    """The rule: "Field lặp lại chỉ tính một lần"."""
    fields = [
        {"fieldid": "a", "type": "MATRIX"},
        {"fieldid": "a", "type": "MATRIX"},
        {"fieldid": "b", "type": "VECTOR"},
    ]
    assert _builder()._unique_data_fields(fields) == 2


def test_a_group_field_is_not_a_data_field():
    """A GROUP field says how the stocks are grouped, not what is measured.

    It is a grouping field, so it does not count — whether it is a builtin
    one or a custom one.
    """
    fields = [
        {"fieldid": "a", "type": "MATRIX"},
        {"fieldid": "b", "type": "VECTOR"},
        {"fieldid": "country", "type": "GROUP"},
        {"fieldid": "oth455_custom", "type": "GROUP"},
    ]
    assert _builder()._unique_data_fields(fields) == 2


def test_only_matrix_and_vector_fields_count():
    """The count is the number of unique MATRIX and VECTOR fields."""
    fields = [
        {"fieldid": "a", "type": "MATRIX"},
        {"fieldid": "b", "type": "VECTOR"},
        {"fieldid": "c", "type": "VECTOR"},
    ]
    assert _builder()._unique_data_fields(fields) == 3


def test_a_built_expression_counts_only_its_leaves(builder):
    """A real expression counts its leaves, the group field not.

    The GROUP field the group operators group by is not a leaf of the
    expression, so it is not in the count — whatever it is.
    """
    pool = RunLogic.scope_pool(builder, ["USA"], [1], ["TOP500"])
    expr = ExpressionBuilder(builder, pool, [], 8, 2, 1)

    counted = 0
    for _ in range(20):
        types, ids, scope, rows = expr.draw_fields(3)
        if len(rows) == 0:
            continue
        try:
            profile = expr.build(ids, types, field_meta=rows, scope=scope)
        except ValueError:
            # Three leaves do not always fit into eight operators: the join
            # cost of a draw is random, so some draws raise instead of
            # building. The rule under test is the count, not the fit.
            continue
        leaves = {str(field["fieldid"]) for field in profile["data"]["fields"]}
        assert profile["unique_data_fields"] == len(leaves)
        assert profile["unique_data_fields"] <= 3
        counted += 1

    assert counted > 0, "the draw left nothing to build"


def test_the_other_modes_have_no_shape(tmp_path):
    """The modes of the route Regular count no operator and no field."""
    dispatcher = _dispatcher(tmp_path, "regular")
    assert dispatcher._pp_shape_violation(
        _item(operator_count_effective=99, unique_data_fields=99)) is None


def test_a_count_that_is_not_known_is_not_a_violation(tmp_path):
    """An alpha of the recovery sweep has no profile to count from.

    A missing count is an absence of information, not a verdict.
    """
    dispatcher = _dispatcher(tmp_path, "theme")
    assert dispatcher._pp_shape_violation(
        _item(operator_count=None, operator_count_effective=None,
              unique_data_fields=None)) is None


# -- 4. The CSV columns -----------------------------------------------------

def test_the_two_counts_are_columns_of_the_csv():
    """The reader of the file has to see both numbers."""
    assert "operator_count" in const.METRICS_CSV_COLUMNS
    assert "operator_count_effective" in const.METRICS_CSV_COLUMNS


def test_the_row_carries_the_two_counts(tmp_path):
    """A written row holds the counts it was given."""
    store = ResultStore(mode="theme", results_root=tmp_path, alpha_root=tmp_path)
    row = store.save_results(
        {"alpha_id": "a1", "sharpe": 1.5, "turnover": 0.2, "fitness": 1.0,
         "returns": 0.1, "drawdown": 0.1, "margin": 0.1, "pnl": 1.0,
         "book_size": 1.0, "long_count": 1, "short_count": 1,
         "start_date": "2026-01-01", "raw": {}},
        "original",
        {"region": "USA", "delay": 1, "universe": "TOP3000"},
        "rank(ts_mean(x, 5))",
        "potential",
        operator_count=4,
        operator_count_effective=3,
    )
    assert row["operator_count"] == 4
    assert row["operator_count_effective"] == 3

    path = const.daily_results_dir(root=tmp_path) / "total_theme_potential.csv"
    with path.open() as f:
        written = list(csv.DictReader(f))
    assert written[0]["operator_count"] == "4"
    assert written[0]["operator_count_effective"] == "3"


def test_a_failure_row_carries_the_counts_too(tmp_path):
    """An alpha that failed before it was measured still says what it cost."""
    store = ResultStore(mode="theme", results_root=tmp_path, alpha_root=tmp_path)
    item = _item()
    store.save_failure(item, "2026-01-01T00:00:00", "boom")

    path = const.daily_results_dir(root=tmp_path) / "total_fail_alphas.csv"
    with path.open() as f:
        written = list(csv.DictReader(f))
    assert written[0]["operator_count"] == "2"
    assert written[0]["operator_count_effective"] == "2"


def test_the_new_outcome_is_known():
    """The outcome of a shape violation is a known one, so it is counted."""
    assert "pp_shape_violation" in const.OUTCOMES
    assert const.OUTCOME_REASON["pp_shape_violation"]
