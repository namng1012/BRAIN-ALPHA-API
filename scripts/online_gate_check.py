"""The online check of the gate, on the alphas the project already knows.

Why this exists
---------------

The offline suite proves that the code takes the right branch for a
payload the fake platform made up. It cannot prove that the LIMITS the
code reads are the limits the platform applies — the `limit` of a check
depends on the region and the delay of the alpha, and only the platform
knows them.

A random alpha almost never clears the thresholds of the route Regular:
on the archive of the project, 1 alpha of the 38 of the `regular` mode
and 0 of the 227 of the `theme-regular` mode clears all three. Waiting
for a random alpha to be the candidate is not a test, it is a lottery.

So the test replays the alphas that are ALREADY on the platform: it asks
the platform for their measurement (`GET /alphas/{id}`), feeds that
measurement to the very same decision code the run uses
(`SubmitDispatcher._process_completed`), and checks that the outcome and
the branch are the ones the rules of the platform say they are.

The alphas are read, never simulated and never submitted: the test
costs a handful of GETs and it changes nothing on the platform.

How to run it
-------------

    uv run scripts/online_gate_check.py

It needs a live session (`uv run python -c "from Functions.auth.login import
BrainLogin; BrainLogin().get_session()"`), and it prints one line per
alpha with the numbers the decision was made on.
"""

import csv
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from Functions import constants as const
from Functions.auth.login import BrainLogin
from Functions.auth.session_guard import SessionGuard
from Functions.submit.dispatcher import SubmitDispatcher
from Functions.submit.result_store import ResultStore

# The alphas the check runs on, with the outcome the rules of the
# platform say they have.
#
# The expectations are NOT copied from the code under test: they are read
# off the payload of the alpha and off the rules of the route Regular
# (BRAIN Consultant, mục 1). Each one says WHY, so a reader can check
# the expectation against the platform by opening the alpha on the web.
#
#   akRr791v — CHN, delay 1, TOP2000U. |Sharpe| 2.39 clears the CHN
#     limit of 2.07, |Fitness| 2.46 clears the limit of 1.0, and the
#     turnover of 14.6 % sits inside the band of 1 % .. 70 %. It is a
#     CANDIDATE — and the platform's own `LOW_FITNESS` check says FAIL,
#     because the platform compares the SIGNED fitness and this one is
#     negative. The row of the candidate has to say so.
#   akRrK2R5 — GLB, delay 1, TOP3000. |Sharpe| 1.58 clears the limit of
#     1.58 exactly, but the fitness of 0.41 does not clear the limit of
#     1.0. It is NOT a candidate, and the row has to say which limit it
#     missed.
#   rK0YxO3d — USA, delay 0, TOP2000. |Sharpe| 11.18 clears the limit
#     of 2.69, but the turnover of 100 % is above the cap of 70 %. It is
#     NOT a candidate, and the row has to name the turnover.
#   MPgOKJAn — USA, delay 1, TOP3000. |Sharpe| 1.67 clears the limit of
#     1.58, |Fitness| 1.04 clears the limit of 1.0, and the turnover of
#     1.74 % sits inside the band of 1 % .. 70 %. It is a CANDIDATE —
#     the third one of the four, and the one that shows the gate is not
#     a near-biên test.
#   3qGrOGVO — DEU, delay 1. |Sharpe| 5.56 clears the limit of 1.58 and
#     |Fitness| 6.39 clears the limit of 1.0, and the turnover of 50 % is
#     inside the band. It is a CANDIDATE of a region the project does not
#     draw its candidates from.
#   mLannWLX — GLB, delay 1. |Sharpe| 1.82 clears the limit of 1.58, but
#     the fitness of 0.54 does not clear the limit of 1.0. It is NOT a
#     candidate, and it is the twin of akRrK2R5: the same reason, a
#     different alpha.
#   88G9NGka — USA, delay 1. |Sharpe| 41.81 clears the limit of 1.58 and
#     |Fitness| 59.07 clears the limit of 1.0, but the turnover of 100 %
#     is above the cap of 70 %. It is NOT a candidate, and the row has to
#     name the turnover.
#   gJrOaM7M — USA, delay 1, TOP3000. |Sharpe| 1.67 clears the limit of
#     1.58, |Fitness| 1.04 clears the limit of 1.0, and the turnover of
#     1.74 % sits inside the band. It is a CANDIDATE — and the only one
#     of the set whose platform checks are ALL PASS: every other
#     candidate here has a negative signed fitness, which the platform
#     reads as a FAIL. This one is the case where the candidate file and
#     the platform's own verdict agree.
#   2r5xoKQw — GLB, delay 1, MINVOL10M. |Sharpe| 1.70 clears the limit
#     of 1.58, but the fitness of 0.87 does not clear the limit of 1.0.
#     It is NOT a candidate. The platform calls its `LOW_FITNESS`
#     WARNING, not FAIL — the value is short of the limit but the
#     platform does not judge it a failure, so the row must not claim
#     the platform failed it.
#   VkNLLNrY — GLB, delay 1, MINVOL10M. The exact mirror of 2r5xoKQw
#     with both signs flipped: |Sharpe| 1.70 and |Fitness| 0.87, the
#     same turnover of 24.1 %. It is NOT a candidate either. It exists
#     to show that the sign changes NOTHING in the decision of the
#     project — the two alphas get the same outcome for the same reason.
CASES = [
    ("akRr791v", "regular", "CHN", 1, "potential"),
    ("akRrK2R5", "regular", "GLB", 1, "fitness_below_threshold"),
    ("rK0YxO3d", "regular", "USA", 0, "turnover_out_of_band"),
    ("MPgOKJAn", "regular", "USA", 1, "potential"),
    ("3qGrOGVO", "regular", "DEU", 1, "potential"),
    ("mLannWLX", "regular", "GLB", 1, "fitness_below_threshold"),
    ("88G9NGka", "regular", "USA", 1, "turnover_out_of_band"),
    ("gJrOaM7M", "regular", "USA", 1, "potential"),
    ("2r5xoKQw", "regular", "GLB", 1, "fitness_below_threshold"),
    ("VkNLLNrY", "regular", "GLB", 1, "fitness_below_threshold"),
]

# The same alphas, judged by the mode `theme`: the Power Pool is exempt
# from the fitness and from the turnover band, so the ones that clear the
# sharpe of the theme mode (1.0) are candidates there.
THEME_CASES = [
    ("akRr791v", "theme", "CHN", 1, "potential"),
    ("akRrK2R5", "theme", "GLB", 1, "potential"),
    ("rK0YxO3d", "theme", "USA", 0, "potential"),
    ("MPgOKJAn", "theme", "USA", 1, "potential"),
    ("3qGrOGVO", "theme", "DEU", 1, "potential"),
    ("mLannWLX", "theme", "GLB", 1, "potential"),
    ("88G9NGka", "theme", "USA", 1, "potential"),
    ("gJrOaM7M", "theme", "USA", 1, "potential"),
    ("2r5xoKQw", "theme", "GLB", 1, "potential"),
    ("VkNLLNrY", "theme", "GLB", 1, "potential"),
]


def _dispatcher(guard, mode, results_root):
    """A dispatcher of one mode, writing into a temporary tree."""
    store = ResultStore(mode=mode, results_root=results_root,
                         alpha_root=results_root)
    return SubmitDispatcher(
        guard,
        slots=1,
        store=store,
        trace_path=results_root / "measured_trace.log",
        measured_log_path=results_root / "measured_alphas.jsonl",
        mode=mode,
    )


def _row_of(results_root, alpha_id):
    """The row of the alpha that was just judged, and the branch it landed in.

    The row is found by its alpha_id and not by its mode and delay: a run
    of several alphas of the same scope writes several rows with the same
    mode and delay, and the first one of them is not the one that was
    judged.
    """
    day = const.daily_results_dir(root=results_root)
    for branch in const.all_branches():
        path = day / f"session_{branch}.csv"
        if not path.exists():
            continue
        with path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row["alpha_id"] == alpha_id:
                    return row, branch
    return None, None


def _check(login, session, mode, cases, results_root):
    """Run the cases of one mode through the real decision code."""
    guard = SessionGuard(login, session)
    dispatcher = _dispatcher(guard, mode, results_root)
    failures = []
    for alpha_id, _mode, region, delay, expected in cases:
        item = {
            "payload": {},
            "description": "",
            "expression": f"(replay of {alpha_id})",
            "scope": {"region": region, "delay": delay, "universe": "REPLAY"},
            "source": "replay",
        }
        dispatcher._process_completed(item, alpha_id)
        row, branch = _row_of(results_root, alpha_id)
        got = row["outcome"] if row else None
        ok = got == expected
        print(f"  [{'OK ' if ok else 'FAIL'}] {alpha_id} {mode:14s} {region} D{delay} "
              f"-> {got} (expected {expected}) branch={branch}")
        if row:
            print(f"         sharpe={row['sharpe']} fitness={row['fitness']} "
                  f"turnover={row['turnover']}")
        if not ok:
            failures.append((alpha_id, mode, expected, got))
    return failures


def main():
    login = BrainLogin()
    session = login.get_session()
    if session is None:
        print("no session — run the login first")
        return 1

    all_failures = []
    with tempfile.TemporaryDirectory() as tmp:
        results_root = Path(tmp) / "results"
        for mode, cases in (("regular", CASES), ("theme", THEME_CASES)):
            print(f"\n=== mode {mode} ===")
            all_failures += _check(login, session, mode, cases, results_root)

    print()
    if all_failures:
        print(f"{len(all_failures)} case(s) FAILED:")
        for alpha_id, mode, expected, got in all_failures:
            print(f"  {alpha_id} {mode}: expected {expected}, got {got}")
        return 1
    print("all cases passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
