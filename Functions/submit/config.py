# ---------------------------------------------------------------------------
# The knobs of the submit pipeline, and the paths of the result files.
#
# Every consumer reads them as `cfg.NAME` at call time (never
# `from ... import NAME`), so a test can patch one value on this module and
# every user sees it.
# ---------------------------------------------------------------------------

import os
from pathlib import Path

# Number of simulations running in parallel. Each slot is its own single
# POST /simulations (not a multi-simulation) so one failing slot cannot
# spoil the whole batch. The platform's measured concurrency limit is 7.
SUBMIT_SLOTS = 3

# Sharpe threshold below which the original alpha is considered wrong-signed.
# Its reverse (same signal, negated) is then worth more than a fresh alpha,
# so it is pushed onto the priority queue.
REVERSE_SHARPE_THRESHOLD = -1.0

# Sharpe threshold an alpha has to clear to be considered for submission.
# This is a necessary condition, not a sufficient one: it also has to pass
# the platform check and there has to be submission quota left for the day.
SUBMIT_SHARPE_THRESHOLD = 1.0

# Alphas submitted per day. The quota window is a fixed 24 h anchored at
# 15:00 UTC+7 (3 AM US/Eastern, the hour BRAIN resets its daily counter).
# The anchor does not slide: every run of the same day sees the same one.
# 2 for the phase-C stress test: the quota has to run out inside the run,
# so that the "no quota" branch and the "stop after the quota is gone"
# behaviour are both observable.
SUBMIT_DAILY_QUOTA = 4
SUBMIT_QUOTA_HOUR_UTC7 = 15

# How many times an HTTP error of POST /simulations is retried (a platform
# status of ERROR is not retried: it surfaces during polling).
SUBMIT_RETRY_ATTEMPTS = 2
SUBMIT_RETRY_WAIT_SECONDS = 30

# How long a single poll of a simulation may take before the request is
# given up on. The platform answers the poll with a Retry-After, but a
# simulation that is queued for a long time can hold the connection open
# past this. Without a timeout the slot stays blocked on a socket for as
# long as the server keeps it open, and the run never finishes.
SUBMIT_POLL_TIMEOUT_SECONDS = 120

# On 429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED the platform gives no
# Retry-After header, so the client has to wait on its own. Three slots sit
# below the limit, but a slot stuck in a slow poll can push the total over.
SUBMIT_429_WAIT_SECONDS = 60

# The check in a 403 body that means "no submission quota left today". Only
# this one counts as a system error (tomorrow it can be submitted again);
# every other check in a 403 body is a policy change. We already check the
# quota ourselves before posting, so a 403 REGULAR_SUBMISSION can only mean
# a race with another slot — still a system error, not a policy change.
SUBMIT_QUOTA_CHECK_NAME = "REGULAR_SUBMISSION"

# Where the measurement of every alpha is stored. `results/` is gitignored.
#
# BRAIN_RESULTS_DIR moves the whole output tree somewhere else. It exists
# because `results/` is gitignored: a `git clean -fdx` in another session
# of the same workspace deletes it, and with it the measurement of a run
# that took hours to produce. The stress test points it outside the repo
# for exactly that reason.
RESULTS_DIR = Path(os.environ.get(
    "BRAIN_RESULTS_DIR", Path(__file__).resolve().parents[2] / "results"))
ALPHA_DIR = RESULTS_DIR / "alphas"

# The five result files, split by the decision branch taken once the alpha
# has an id. The boundary is who broke the result: the system, a policy
# change on the platform, or the alpha itself.
#   success_submit.csv   — submitted to the platform successfully
#   submitable.csv       — passed the check, blocked by a system error
#                          (no quota / 429): submit again tomorrow
#   passcheck_unsubmitable.csv — passed the check but blocked by a platform
#                          policy that has changed since: kept so no alpha
#                          ever goes missing
#   potential_submit.csv — the alpha itself is wrong: check FAIL, so the
#                          expression or the data has to be fixed
#   failed_submit.csv    — not eligible for submission (sharpe below threshold)
SUCCESS_CSV_PATH = RESULTS_DIR / "success_submit.csv"
SUBMITABLE_CSV_PATH = RESULTS_DIR / "submitable.csv"
PASSCHECK_UNSUBMITABLE_CSV_PATH = RESULTS_DIR / "passcheck_unsubmitable.csv"
POTENTIAL_CSV_PATH = RESULTS_DIR / "potential_submit.csv"
FAILED_CSV_PATH = RESULTS_DIR / "failed_submit.csv"

# History of every alpha that reached the submit step (one JSON line each,
# appended).
SUBMIT_LOG_PATH = RESULTS_DIR / "submitted_alphas.jsonl"

# History of the submissions that consumed quota, so tomorrow's quota can be
# counted. Each line is the UTC+7 timestamp of a successful submission.
SUBMIT_QUOTA_LOG_PATH = RESULTS_DIR / "submit_quota.log"

# The trace of every alpha that reached a verdict, in the reading order of
# the report: which alpha, how good it was, what was decided, where the
# decision was written down. It is a file and not a print because a run
# whose stdout is redirected to a file is block-buffered: the lines written
# through the progress bar sit in the buffer and are overwritten by the
# next bar redraw before they are flushed. The file is flushed on every
# line, so the trace survives the run.
SUBMIT_TRACE_LOG_PATH = RESULTS_DIR / "submit_trace.log"

# Header of the result CSVs. The column order is the reading order, so it is
# declared once here instead of being derived from a dict. All five files
# share it, so they can be concatenated without fixing up columns.
#
# `simulated_at` = when we posted /simulations (we write it ourselves, so it
# survives a session death). `alpha_created_at` = the platform's dateCreated
# (the ground truth, a few minutes later). Side by side they can be checked
# against each other.
#
# `reason` = why the alpha was not submitted, in words a reader understands;
# `outcome` is the machine-readable code used to group rows.
METRICS_CSV_COLUMNS = [
    "simulated_at", "alpha_created_at", "alpha_id", "source",
    "region", "delay", "universe",
    "sharpe", "turnover", "fitness", "returns", "drawdown", "margin",
    "pnl", "book_size", "long_count", "short_count", "start_date",
    "submittable", "outcome", "reason", "failed_checks", "expression",
]

# The default human-readable reason of every outcome. The `reason` column of
# the CSV comes from here; the finer detail (name of the failing check, its
# value/limit) lives in the `failed_checks` column.
OUTCOME_REASON = {
    "submitted": "Đã submit thành công lên platform (HTTP 200).",
    "no_quota": "Đã pass check nhưng hết quota submit 4/ngày (quota chỉ trừ khi submit thành công, nên lần này không tốn quota).",
    "submit_throttled": "Hệ thống submit của BRAIN đang nghẽn (HTTP 429 THROTTLED) — lỗi hạ tầng, không phải lỗi của alpha.",
    "submit_error": "Lỗi HTTP khác khi gọi POST /alphas/{id}/submit — lỗi hệ thống, alpha vẫn tốt.",
    "policy_drift": "Đã pass check nhưng bị BRAIN từ chối lúc submit (HTTP 403) vì chính sách đã đổi so với lúc check — payload không còn phù hợp tiêu chí hiện hành.",
    "check_failed": "Không pass GET /alphas/{id}/check — bản chất alpha không đạt tiêu chí nền tảng của BRAIN, cần sửa expression.",
    "sharpe_below_threshold": "Sharpe không vượt ngưỡng 1.0 nên không đủ điều kiện submit.",
    "sharpe_negative": "Sharpe âm (< -1.0) — sai dấu; đã nạp bản reverse vào hàng đợi ưu tiên cho lượt simulate sau.",
    "simulation_error": "Simulation thất bại ở bước POST /simulations hoặc platform báo lỗi — không tạo được alpha_id nên không có metrics.",
}

# Which file receives the row of every outcome. The boundary: a SYSTEM error
# (no quota, 429) goes to submitable.csv; a POLICY change (a 403 that is not
# about quota) goes to passcheck_unsubmitable.csv; a wrong alpha (check FAIL)
# goes to potential_submit.csv; a sharpe below threshold goes to
# failed_submit.csv.
OUTCOME_CSV_PATH = {
    "submitted": SUCCESS_CSV_PATH,
    "no_quota": SUBMITABLE_CSV_PATH,
    "submit_throttled": SUBMITABLE_CSV_PATH,
    "submit_error": SUBMITABLE_CSV_PATH,
    "policy_drift": PASSCHECK_UNSUBMITABLE_CSV_PATH,
    "check_failed": POTENTIAL_CSV_PATH,
    "sharpe_below_threshold": FAILED_CSV_PATH,
    "sharpe_negative": FAILED_CSV_PATH,
    "simulation_error": FAILED_CSV_PATH,
}
