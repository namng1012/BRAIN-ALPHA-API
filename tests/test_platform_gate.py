"""The gate of the modes that follow the platform (`regular`, `theme-regular`).

The route Regular of the platform asks three things of an alpha
(BRAIN Consultant, mục 1 — Regular D1 / D0):

- `|Sharpe|` clears the `LOW_SHARPE` limit (2.69 on delay 0, 1.58 on
  delay 1; 3.49 and 2.07 in CHN);
- `|Fitness|` clears the `LOW_FITNESS` limit (1.5 on delay 0, 1.0 on
  delay 1);
- the turnover sits between the `LOW_TURNOVER` limit (1 %) and the
  `HIGH_TURNOVER` limit (70 %, and 40 % in IND).

The sharpe is checked by the dispatcher for every mode; the fitness and
the turnover are checked only for the two modes that follow the platform.
The mode `theme` is the threshold pool of the Power Pool and is exempt
from both — that exemption is asserted here too, because a gate that
leaks into the `theme` mode changes the population of the Power Pool.

The limits of the fitness and of the turnover are read out of the payload
of the alpha (`is.checks[]`), so the fake platform has to carry them.
"""

import requests
from conftest import FakeLogin, all_rows, branch_rows, run_dispatcher

from Functions import constants as const
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher
from Functions.submit.result_store import ResultStore


def _dispatcher(mock_brain, results_dir, mode):
    """A dispatcher of one mode, wired to the fake platform."""
    login = FakeLogin(mock_brain.base_url)
    guard = SessionGuard(login, requests.Session())
    return SubmitDispatcher(
        guard,
        slots=1,
        store=ResultStore(mode=mode, results_root=results_dir,
                          alpha_root=results_dir),
        trace_path=results_dir / "measured_trace.log",
        measured_log_path=results_dir / "measured_alphas.jsonl",
        mode=mode,
    )


def _run(mock_brain, results_dir, mode, plan, items=1, expression="add(a, b)"):
    """Run one scenario and return the rows of that run only.

    The rows of the earlier runs of the same test are left in the tree, so
    the rows are read from the moment the run started: a test that runs
    two scenarios in a row has to see the second one alone.

    The expression names the alpha: the number inside it is how a scenario
    addresses ONE alpha of the batch (`plan["metrics_error"] = {3: ...}`
    means the alpha whose expression carries a 3).
    """
    mock_brain.plan = plan
    dispatcher = _dispatcher(mock_brain, results_dir, mode)
    before = len(all_rows(results_dir))
    run_dispatcher(dispatcher, items=items, expression=expression)
    return all_rows(results_dir)[before:]


# -- 1. The fitness gate ---------------------------------------------------


def test_a_fitness_above_the_limit_makes_a_candidate(mock_brain, results_dir):
    """A regular alpha with a good sharpe and a good fitness is a candidate."""
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 2.0, "fitness": 1.2})

    assert [row["outcome"] for row in rows] == ["potential"]
    assert branch_rows(results_dir, "regular_potential_D1")


def test_a_fitness_below_the_limit_is_not_a_candidate(mock_brain, results_dir):
    """The sharpe clears the threshold but the fitness does not: it fails."""
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 2.0, "fitness": 0.8})

    assert [row["outcome"] for row in rows] == ["fitness_below_threshold"]
    assert branch_rows(results_dir, const.FAIL_BRANCH)
    assert not branch_rows(results_dir, "regular_potential_D1")


def test_the_fitness_limit_is_the_one_of_the_delay():
    """The limit of the fitness follows the delay: 1.0 on D1, 1.5 on D0.

    The limit is read out of the payload of the alpha, and the payload
    carries the limit of the delay of the alpha. A payload with the limit
    of delay 1 accepts a fitness of 1.2; a payload with the limit of
    delay 0 does not.
    """
    delay_one = [{"name": "LOW_FITNESS", "result": "PASS", "value": 1.2,
                  "limit": 1.0}]
    delay_zero = [{"name": "LOW_FITNESS", "result": "PASS", "value": 1.2,
                   "limit": 1.5}]

    assert const.fitness_threshold(delay_one, 1) == 1.0
    assert const.fitness_threshold(delay_zero, 0) == 1.5
    # A payload with no check at all falls back to the table of the project.
    assert const.fitness_threshold([], 1) == 1.0
    assert const.fitness_threshold([], 0) == 1.5


def test_the_fitness_of_a_negative_value_is_read_by_its_magnitude(
    mock_brain, results_dir
):
    """A fitness of -1.2 clears the limit of 1.0, like a sharpe of -2.0 does.

    The comparison is on `abs(fitness)`, the convention of the sharpe: the
    sign says which way the alpha bets, not how strong it is. The row of
    the candidate keeps the SIGNED value.
    """
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": -2.0, "fitness": -1.2})

    assert [row["outcome"] for row in rows] == ["potential"]
    assert rows[0]["fitness"] == "-1.2"


def test_an_unmeasured_fitness_is_not_a_verdict(mock_brain, results_dir):
    """A fitness the platform could not measure is its own outcome.

    `abs(None)` raises, and "not measured" is not "measured and blocked":
    the alpha is neither a candidate nor a failure — it goes to the fail
    branch with the outcome that says so.
    """
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 2.0,
                 "metrics_error": {7: "fitness_null"}},
                expression="add(a, 7)")

    assert [row["outcome"] for row in rows] == ["fitness_unmeasured"]
    assert branch_rows(results_dir, const.FAIL_BRANCH)
    assert not branch_rows(results_dir, "regular_potential_D1")


def test_the_unmeasured_fitness_is_decided_before_the_sharpe(
    mock_brain, results_dir
):
    """An alpha nobody measured is not an alpha below the threshold.

    The alphas the platform creates when it cannot backtest the expression
    carry a sharpe of 0.0 and a fitness of null. Without the guard, they
    would be counted as "below the threshold" — a verdict on an alpha
    nobody measured. Measured on the archive: 5 alphas of the routes that
    follow the platform are in this shape.
    """
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 0.0,
                 "metrics_error": {7: "fitness_null"}},
                expression="add(a, 7)")

    assert [row["outcome"] for row in rows] == ["fitness_unmeasured"]


# -- 2. The turnover gate ---------------------------------------------------


def test_a_turnover_inside_the_band_makes_a_candidate(mock_brain, results_dir):
    """A turnover of 21 % is inside the band of the platform (1 % .. 70 %)."""
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 2.0, "fitness": 1.2,
                 "turnover": 0.21})

    assert [row["outcome"] for row in rows] == ["potential"]


def test_a_turnover_below_the_low_bound_is_not_a_candidate(
    mock_brain, results_dir
):
    """A turnover of 0.5 % is below the `LOW_TURNOVER` limit of 1 %."""
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 2.0, "fitness": 1.2,
                 "turnover": 0.005})

    assert [row["outcome"] for row in rows] == ["turnover_out_of_band"]
    assert branch_rows(results_dir, const.FAIL_BRANCH)


def test_a_turnover_above_the_high_bound_is_not_a_candidate(
    mock_brain, results_dir
):
    """A turnover of 90 % is above the `HIGH_TURNOVER` limit of 70 %."""
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 2.0, "fitness": 1.2,
                 "turnover": 0.9})

    assert [row["outcome"] for row in rows] == ["turnover_out_of_band"]


def test_the_bounds_of_the_band_are_strict(mock_brain, results_dir):
    """The band is open at both ends: the limit itself is outside it."""
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 2.0, "fitness": 1.2,
                 "turnover": const.LOW_TURNOVER_LIMIT})
    assert [row["outcome"] for row in rows] == ["turnover_out_of_band"]

    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 2.0, "fitness": 1.2,
                 "turnover": const.HIGH_TURNOVER_LIMIT})
    assert [row["outcome"] for row in rows] == ["turnover_out_of_band"]


# -- 3. The order of the gates ---------------------------------------------


def test_the_sharpe_is_checked_before_the_fitness(mock_brain, results_dir):
    """An alpha that fails both is written down as a sharpe failure.

    The sharpe is the first gate of the route, so it is the one the row
    reports: the reader sees the condition that decided the alpha.
    """
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 0.5, "fitness": 0.1})

    assert [row["outcome"] for row in rows] == ["sharpe_below_threshold"]


def test_the_fitness_is_checked_before_the_turnover(mock_brain, results_dir):
    """An alpha that fails both is written down as a fitness failure."""
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 2.0, "fitness": 0.1,
                 "turnover": 0.9})

    assert [row["outcome"] for row in rows] == ["fitness_below_threshold"]


# -- 3b. The count floor is checked before the sharpe ----------------------


def test_a_thin_book_is_not_a_candidate_whatever_the_sharpe(mock_brain, results_dir):
    """A strong sharpe does not buy a book that is thin on one side.

    The floor stands BEFORE the sharpe gate: a one-sided alpha with a
    sharpe of 9.0 is not "an alpha at the threshold", it is an alpha whose
    book cannot be traded as drawn.
    """
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 9.0, "fitness": 9.0,
                 "long_count": 249, "short_count": 400})

    assert [row["outcome"] for row in rows] == ["count_below_floor"]
    assert branch_rows(results_dir, const.FAIL_BRANCH)


def test_the_short_side_is_asked_the_same_floor(mock_brain, results_dir):
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 9.0, "fitness": 9.0,
                 "long_count": 400, "short_count": 249})

    assert [row["outcome"] for row in rows] == ["count_below_floor"]


def test_the_count_floor_holds_for_the_theme_mode_too(mock_brain, results_dir):
    """Every mode asks for the floor, the theme pool included."""
    rows = _run(mock_brain, results_dir, "theme",
                {"simulate": "ok", "sharpe": 9.0, "long_count": 10,
                 "short_count": 10})

    assert [row["outcome"] for row in rows] == ["count_below_floor"]


def test_the_floor_is_inclusive_and_a_balanced_book_passes(mock_brain, results_dir):
    """`COUNT_FLOOR` positions on each side is enough."""
    floor = const.COUNT_FLOOR
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 3.0, "fitness": 2.0,
                 "long_count": floor, "short_count": floor})

    assert [row["outcome"] for row in rows] == ["potential"]


def test_a_lopsided_book_is_not_a_candidate_whatever_the_sharpe(mock_brain, results_dir):
    """Both sides are thick enough, but the ratio is out of the band."""
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 9.0, "fitness": 9.0,
                 "long_count": 600, "short_count": 260})

    assert [row["outcome"] for row in rows] == ["balance_out_of_band"]
    assert branch_rows(results_dir, const.FAIL_BRANCH)


def test_the_balance_is_asked_symmetrically(mock_brain, results_dir):
    """A short-heavy book is as lopsided as a long-heavy one."""
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 9.0, "fitness": 9.0,
                 "long_count": 260, "short_count": 600})

    assert [row["outcome"] for row in rows] == ["balance_out_of_band"]


def test_the_balance_holds_for_the_theme_mode_too(mock_brain, results_dir):
    """Every mode asks for the balance, the theme pool included."""
    rows = _run(mock_brain, results_dir, "theme",
                {"simulate": "ok", "sharpe": 9.0,
                 "long_count": 600, "short_count": 260})

    assert [row["outcome"] for row in rows] == ["balance_out_of_band"]


def test_an_unmeasured_count_fails_the_floor_first(mock_brain, results_dir):
    """A count the platform did not give is not a balanced book either, but
    the floor is the gate that reports it."""
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 3.0, "fitness": 2.0,
                 "long_count": None, "short_count": 400})

    assert [row["outcome"] for row in rows] == ["count_below_floor"]


# -- 3c. The train/test stability is checked for every mode ---------------


def test_an_alpha_whose_train_half_is_weak_is_not_a_candidate(mock_brain, results_dir):
    """A good overall fitness is not enough: the two halves must agree."""
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 3.0, "fitness": 2.0,
                 "train_fitness": 0.4, "test_fitness": 1.5})

    assert [row["outcome"] for row in rows] == ["fitness_train"]


def test_an_alpha_whose_test_half_is_weak_is_not_a_candidate(mock_brain, results_dir):
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 3.0, "fitness": 2.0,
                 "train_fitness": 1.5, "test_fitness": 0.4})

    assert [row["outcome"] for row in rows] == ["fitness_test"]


def test_the_stability_floor_is_strict(mock_brain, results_dir):
    """`> 0.5`, not `>=`."""
    floor = const.FITNESS_TRAIN_TEST_FLOOR
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 3.0, "fitness": 2.0,
                 "train_fitness": floor, "test_fitness": 1.5})
    assert [row["outcome"] for row in rows] == ["fitness_train"]

    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 3.0, "fitness": 2.0,
                 "train_fitness": 1.5, "test_fitness": 1.5})
    assert [row["outcome"] for row in rows] == ["potential"]


def test_the_stability_is_asked_of_the_theme_mode_too(mock_brain, results_dir):
    """`theme` is exempt from the platform fitness, not from this one."""
    rows = _run(mock_brain, results_dir, "theme",
                {"simulate": "ok", "sharpe": 9.0,
                 "train_fitness": 0.4, "test_fitness": 1.5})

    assert [row["outcome"] for row in rows] == ["fitness_train"]


def test_the_stability_is_signed_in_chn():
    """A negative half is a fail in CHN, whatever its magnitude; outside
    CHN the magnitude is what counts."""
    dispatcher = SubmitDispatcher.__new__(SubmitDispatcher)
    metrics = {"fitness_train": -0.9, "fitness_test": 1.5}
    gate = dispatcher._stability_gate(metrics, {"scope": {"region": "CHN"}})
    assert gate is not None
    assert gate[0] == "fitness_train"
    assert dispatcher._stability_gate(
        metrics, {"scope": {"region": "GLB"}}) is None


def test_an_unmeasured_half_fails(mock_brain, results_dir):
    """An unmeasured half is not a passing one."""
    rows = _run(mock_brain, results_dir, "theme",
                {"simulate": "ok", "sharpe": 9.0, "train_fitness": None})

    assert [row["outcome"] for row in rows] == ["fitness_train"]




# -- 4. The mode `theme` is exempt ------------------------------------------


def test_the_theme_mode_ignores_the_fitness_and_the_turnover(
    mock_brain, results_dir
):
    """The Power Pool is a threshold pool: only the sharpe decides.

    A `theme` run whose alphas have no fitness at all and a turnover of
    90 % still writes its candidates: the Power Pool is exempt from the
    route Regular. It is NOT exempt from the stability gate of the two
    halves, which is a property of the measurement, not a bar of the
    platform.
    """
    rows = _run(mock_brain, results_dir, "theme",
                {"simulate": "ok", "sharpe": 1.5, "fitness": 0.1,
                 "train_fitness": 1.0, "test_fitness": 1.0,
                 "turnover": 0.9})

    assert [row["outcome"] for row in rows] == ["potential"]
    assert branch_rows(results_dir, "theme_potential")


def test_the_theme_regular_mode_follows_the_platform(mock_brain, results_dir):
    """`theme-regular` is the route Regular with the theme's own scope."""
    rows = _run(mock_brain, results_dir, "theme-regular",
                {"simulate": "ok", "sharpe": 2.0, "fitness": 0.1})

    assert [row["outcome"] for row in rows] == ["fitness_below_threshold"]
    assert branch_rows(results_dir, const.FAIL_BRANCH)
    assert not branch_rows(results_dir, "theme_regular_potential_D1")


# -- 5. The reason of the row ------------------------------------------------


def test_the_reason_of_a_failure_names_the_limit_it_missed(
    mock_brain, results_dir
):
    """The reason of the row says which limit the alpha missed."""
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 2.0, "fitness": 0.8})
    assert "LOW_FITNESS" in rows[0]["reason"]

    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 2.0, "fitness": 1.2,
                 "turnover": 0.9})
    assert "HIGH_TURNOVER" in rows[0]["reason"]


def test_the_reason_of_a_candidate_carries_the_free_checks(
    mock_brain, results_dir
):
    """The candidate's row says what the platform's own checks answered.

    The checks the project does not gate on are in the payload already:
    the weight test, the sub-universe test and the IS ladder. The operator
    reads them on the web when it tunes the alpha by hand, so they are
    written on the row of the candidate.
    """
    rows = _run(mock_brain, results_dir, "regular",
                {"simulate": "ok", "sharpe": 2.0, "fitness": 1.2})

    assert rows[0]["outcome"] == "potential"
    assert "CONCENTRATED_WEIGHT" in rows[0]["reason"]
    assert "LOW_SUB_UNIVERSE_SHARPE" in rows[0]["reason"]


# -- 6. The names of the branches --------------------------------------------


def test_the_names_of_the_branches_do_not_change(mock_brain, results_dir):
    """The gate is stricter, but the files the operator opens are the same."""
    assert list(const.all_branches()) == [
        "theme_potential",
        "regular_potential_D0",
        "regular_potential_D1",
        "theme_regular_potential_D0",
        "theme_regular_potential_D1",
        "spa_regular_potential_D0",
        "spa_regular_potential_D1",
        const.FAIL_BRANCH,
    ]


def test_every_new_outcome_is_written_into_the_fail_branch(
    mock_brain, results_dir
):
    """The three new outcomes are failures, so they land in the fail file."""
    for plan, outcome in (
        ({"simulate": "ok", "sharpe": 2.0, "fitness": 0.1},
         "fitness_below_threshold"),
        ({"simulate": "ok", "sharpe": 2.0, "fitness": 1.2, "turnover": 0.9},
         "turnover_out_of_band"),
        ({"simulate": "ok", "sharpe": 2.0, "metrics_error": {7: "fitness_null"}},
         "fitness_unmeasured"),
    ):
        rows = _run(mock_brain, results_dir, "regular", plan,
                    expression="add(a, 7)")
        assert [row["outcome"] for row in rows] == [outcome]
        assert branch_rows(results_dir, const.FAIL_BRANCH)
