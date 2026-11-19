"""Every constant of the project, in one place.

The constants here are read as `const.NAME` at call time (never
`from ... import NAME`), so a test can patch one value on this module and
every user sees it.

What is NOT here:

- The knobs of one run — the coverage threshold, the operator limit, the
  number of alphas. Those live in `main.py`, above `main()`: they are the
  choice of one run, not a property of the project.
- The class-level constants. They are the parameters of one operator
  family (the entropy streams of a sampler, the ranges of a window) and
  are read as `Class.NAME` from the code that owns them.

The paths are derived from the location of this file, so they point at the
repository root no matter where the package is imported from.
"""

import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

# The repository root. Every path below is relative to it.
REPO_ROOT = Path(__file__).resolve().parents[1]

# The timezone every timestamp of the project is written in: UTC+7 (ICT).
# The platform answers with its own timestamps (US/Eastern), so the two are
# not comparable by eye; the files of the project are written in the time
# zone of the person who reads them.
TZ = timezone(timedelta(hours=7))

# ---------------------------------------------------------------------------
# Platform
# ---------------------------------------------------------------------------

# The BRAIN platform. The environment variable points the whole project at
# another host (a mock server in the tests).
BRAIN_API_URL = os.environ.get("BRAIN_API_URL", "https://api.worldquantbrain.com")

# The BRAIN catalog and simulation endpoints are scoped by
# (instrumentType, region, delay, universe), but `OPTIONS /simulations` publishes
# exactly one instrumentType ("EQUITY"), so it is a platform constant rather
# than a free parameter of the experiment.
INSTRUMENT_TYPE = "EQUITY"

# ---------------------------------------------------------------------------
# Filesystem
# ---------------------------------------------------------------------------

# The local catalog cache: one .npz per (scope, field type).
CACHE_DIR = REPO_ROOT / "cache"

# The operator table, next to the scope snapshots in the cache folder.
OPERATORS_CSV_PATH = CACHE_DIR / "operators.csv"

# Every valid scope tuple, as enumerated in config/scopes.yaml. The list is a
# snapshot of OPTIONS /simulations, so a scope the platform has since dropped
# would fail the catalog request instead of being silently skipped.
SCOPES_PATH = REPO_ROOT / "config" / "scopes.yaml"

# The runtime state of the login: the session cache and the persona link.
#
# BRAIN_STATE_DIR moves it somewhere else. A run that is tested offline
# needs its own folder: the login log of the day is shared by every run
# of the machine, so a test that used the folder of the project would
# spend the budget of the day of the operator — and the run would stop
# with "login_cap" before it produced a single alpha.
STATE_DIR = Path(os.environ.get("BRAIN_STATE_DIR", REPO_ROOT / ".brain"))

# Where the measurement of every alpha is stored. `results/` is gitignored.
#
# BRAIN_RESULTS_DIR moves the whole output tree somewhere else. It exists
# because `results/` is gitignored: a `git clean -fdx` in another session
# of the same workspace deletes it, and with it the measurement of a run
# that took hours to produce. The stress test points it outside the repo
# for exactly that reason.
#
# The tree is split by day: every run writes into `results/<YYYY-MM-DD>/`,
# so the files of one day are read together and the alphas of yesterday
# are not mistaken for the alphas of today. The day is the UTC+7 day
# (the timezone every timestamp of the project is written in), taken at
# the moment the module is imported — i.e. when the run starts.
RESULTS_ROOT = Path(os.environ.get("BRAIN_RESULTS_DIR", REPO_ROOT / "results"))


def daily_results_dir(now=None):
    """The folder of the day `now` belongs to, inside the results tree.

    `now` is a datetime; None means the moment of the call. The day is
    the UTC+7 day, so a run that starts at 23:50 and ends at 00:10 writes
    its alphas into the folder of the day it started on.
    """
    stamp = now if now is not None else datetime.now(TZ)
    return RESULTS_ROOT / stamp.astimezone(TZ).strftime("%Y-%m-%d")


RESULTS_DIR = daily_results_dir()
ALPHA_DIR = RESULTS_DIR / "alphas"

# The five result files, split by the decision branch taken once the alpha
# has an id. The boundary is who broke the result: the system, a policy
# change on the platform, or the alpha itself.
#   success_submit.csv   — submitted to the platform successfully
#   submitable.csv       — passed the check, blocked by a system error
#                          (no quota / 429): submit again tomorrow.
#                          EVERY row here carries an alpha_id: it is an
#                          alpha that EXISTS on the platform and is only
#                          waiting to be submitted. A simulation that was
#                          cancelled never produced an alpha, so it goes to
#                          failed_submit.csv (outcome simulation_cancelled).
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

# The five files, in the order they are read: the file of a successful
# submission first, the file of a wrong alpha last.
OUTCOME_CSV_NAMES = (
    "success_submit.csv",
    "submitable.csv",
    "passcheck_unsubmitable.csv",
    "potential_submit.csv",
    "failed_submit.csv",
)

# History of every alpha that reached the submit step (one JSON line each,
# appended).
SUBMIT_LOG_PATH = RESULTS_DIR / "submitted_alphas.jsonl"

# History of the submissions that consumed quota, so tomorrow's quota can be
# counted. Each line is the UTC+7 timestamp of a successful submission.
#
# This one file stays at the root of the tree, NOT in the folder of the day:
# the quota window is 24 h anchored at 15:00 UTC+7, so it crosses midnight.
# A file per day would let a run before 15:00 and a run after 15:00 both
# count a full quota of 4 — 8 submissions a day against a platform limit
# of 4.
SUBMIT_QUOTA_LOG_PATH = RESULTS_ROOT / "submit_quota.log"

# The trace of every alpha that reached a verdict, in the reading order of
# the report: which alpha, how good it was, what was decided, where the
# decision was written down. It is a file and not a print because a run
# whose stdout is redirected to a file is block-buffered: the lines written
# through the progress bar sit in the buffer and are overwritten by the
# next bar redraw before they are flushed. The file is flushed on every
# line, so the trace survives the run.
SUBMIT_TRACE_LOG_PATH = RESULTS_DIR / "submit_trace.log"

# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------

# Re-auth before the session dies rather than after, so a dead session is never
# observed mid-run. The pattern is the one in ace_lib.check_session_and_relogin,
# but the constant is lower than its 2000s: 1000s (~17 min) is the margin a
# single run gets guaranteed before the token can expire, which trades a
# guaranteed 17-minute window for fewer logins against the 5-logins/minute and
# 25-logins/day limits.
RELOGIN_THRESHOLD_SECONDS = 1000

# The watchdog renews the session EARNEST, and it has its own deadline: the
# one above is the margin of the token (16 min), and 16 min is not enough
# for a persona click that the operator has to see, open and confirm — and
# not enough for a SECOND attempt either. A watchdog that wakes up when the
# token has 16 min left has exactly one chance; if the operator misses it,
# the run has no session left.
#
# So the watchdog wakes up an hour early: it has room for several attempts,
# each one a fresh link and a fresh mail, spread over the hour before the
# token dies. The threshold is the watchdog's own — the margin of the token
# above is untouched, so the reuse of a cached session (get_session) keeps
# its own rule and the other components of the run behave as before.
WATCHDOG_RENEW_THRESHOLD_SECONDS = 3600

# How long a read-only call of the platform may take before it is given up
# on. `check_login` asks the platform how much life the token has left, and
# the watchdog calls it every WATCHDOG_INTERVAL: an answer that never comes
# would block the watchdog thread for ever, and the run would lose its
# renewal without a word.
SESSION_CHECK_TIMEOUT_SECONDS = 30

# The socket-level bound of ONE HTTP call of the submit pipeline. Without a
# timeout on the request itself, a socket the platform never closes holds a
# slot for ever: the loops around the request (the poll of a simulation, the
# verdict of a submit) have their own, larger budgets, but a request that
# never returns never reaches them.
#
# 120 s is the same bound the simulation poll already uses for its request
# (`SUBMIT_POLL_TIMEOUT_SECONDS`): it is long enough for a slow answer and
# short enough that a stuck socket does not eat a slot of the run.
SESSION_REQUEST_TIMEOUT_SECONDS = 120

# Persona verification is completed in the browser; the script polls the
# inquiry endpoint instead of waiting for a keypress.
#
# The timeout is the lifetime of the link, not a patience budget. Measured on
# the platform (2026-11-11, browser): the Persona page answers "Session
# expired — request a new link" about four minutes after the inquiry was
# created, while the BRAIN API keeps answering POST /authentication/persona
# with 403 INQUIRY_INCOMPLETE — the dead link is indistinguishable from an
# unverified one from the API side. So the client cannot detect the death of
# the link; it can only stop before it happens. Waiting the old 600 s polled
# a dead link for six more minutes and then gave up without ever offering a
# fresh one, spending a login of the day for nothing.
#
# 240 s is the measured lifetime of the link. The poll stops at the deadline
# and reports a timeout, which is what the run's other components already
# know how to handle.
PERSONA_POLL_INTERVAL_SECONDS = 5
PERSONA_TIMEOUT_SECONDS = 240

# How long the watcher waits before it tries to mail a persona link again
# after the mail server refused it. It is well inside the life of the link
# (PERSONA_TIMEOUT_SECONDS): a link that could not be mailed has to be
# mailed while it can still be opened, or the run loses its session for a
# reason that has nothing to do with the platform.
RESEND_INTERVAL_SECONDS = 30

# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------

# Rows per stored block. Large enough that a full scan pays little per-member
# overhead, small enough that one sampled row does not drag in megabytes of
# unrelated text.
CHUNK_ROWS = 8192

# Field types cached separately. MATRIX and VECTOR feed different expression
# semantics; GROUP is not an alpha input at all, so the three are never mixed.
FIELD_TYPES = ("MATRIX", "VECTOR", "GROUP")

# The BRAIN catalog is a moving target: fields are added, deprecated and have
# their coverage revised continuously. A cached .npz is a fixed snapshot, so once
# it is older than this it is re-fetched rather than sampled. Same shape as
# RELOGIN_THRESHOLD_SECONDS — a deadline measured from when the resource was
# obtained, checked before it is used rather than after it turns out to be
# wrong. 15 days is the platform's catalog update cadence.
CATALOG_MAX_AGE_SECONDS = 15 * 24 * 3600

# The per-second rate limit is shared across the whole session, so a catalog GET
# can return an HTML error body instead of JSON. Retry a non-JSON body a few
# times before giving up.
GET_MAX_ATTEMPTS = 5
GET_RETRY_INTERVAL_SECONDS = 2

# ---------------------------------------------------------------------------
# Operator taxonomy
# ---------------------------------------------------------------------------

# The buckets, in the order a FASTEXPR walks through the data flow. The order
# is the order the rows appear in the CSV.
BUCKETS = (
    "MATRIX_BINARY",
    "MATRIX_UNARY",
    "MATRIX_GENERATED",
    "VARIADIC",
    "SELECT",
    "BOOLEAN",
    "VECTOR",
    "GROUP",
    "GROUPING",
)

# The data-field arguments of an operator call. The numeric and keyword
# arguments (d, k, lag, rettype, filter, std) are not matrix fields, so
# ts_corr(x, y, d) counts as two inputs and ts_mean(x, d) as one.
DATA_ARGS = {"x", "y", "z", "input", "input1", "input2", "input3"}

# The operator calls a platform operator brings along on its own. They are
# part of the rendered expression, but the caller never chose them and their
# parameters are fixed by the operator's own definition, so they carry no
# configuration. `bucket` is listed under the GROUPING bucket because that is
# where the platform puts it; the rest are MATRIX_UNARY transforms.
IMPLICIT_CATEGORY = {
    "densify": "GROUPING",
    "bucket": "GROUPING",
    "group_cartesian_product": "GROUPING",
    "ts_rank": "MATRIX_UNARY",
    "ts_sum": "MATRIX_UNARY",
    "ts_zscore": "MATRIX_UNARY",
    "abs": "MATRIX_UNARY",
    "rank": "MATRIX_UNARY",
    "sign": "MATRIX_UNARY",
    "sqrt": "MATRIX_UNARY",
    "if_else": "SELECT",
    "ts_step": "MATRIX_GENERATED",
}

# ---------------------------------------------------------------------------
# The description the platform asks for
# ---------------------------------------------------------------------------

# The three labels of the required template, in order. The model must answer
# with exactly these labels, and the answer is parsed by them.
IDEA = "Idea"
DATA = "Rationale for data used"
OPERATORS = "Rationale for operators used"

LABELS = (IDEA, DATA, OPERATORS)

# How long one part of the description may get. The platform form is small,
# and a long rationale crowds out the expression next to it.
PART_LIMIT = 400

# ---------------------------------------------------------------------------
# Submit pipeline
# ---------------------------------------------------------------------------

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

# The longest wait the client accepts from a Retry-After header of the
# measurement endpoint. Measured on the platform (2026-11-13): the GET of
# /alphas/{id} answered HTTP 429 with "Retry-After: 3191" — 53 minutes.
# A slot that slept that long would block the whole run, so the wait is
# capped: the client asks again sooner and the platform either answers or
# refuses again, and the refusal is written down as a system error.
SUBMIT_FETCH_MAX_WAIT_SECONDS = 60

# How many times GET /alphas/{id}/check is asked again while the platform
# answers with an empty body and a Retry-After header. Measured on the
# platform: right after the alpha is created the endpoint answers HTTP 200
# with an EMPTY body and "Retry-After: 1", because the checks that need a
# backtest (PROD_CORRELATION, SELF_CORRELATION) are not computed yet. The
# same body comes back a few seconds later. The reference (ace_lib.
# get_check_submission) waits on the Retry-After header for exactly this
# reason; the client asks again until the body is there.
SUBMIT_CHECK_RETRY_ATTEMPTS = 12

# How long the client waits between two GET /alphas/{id}/check calls when
# the platform gives no Retry-After of its own.
SUBMIT_CHECK_RETRY_WAIT_SECONDS = 5

# How long a single poll of a simulation may take before the request is
# given up on. The platform answers the poll with a Retry-After, but a
# simulation that is queued for a long time can hold the connection open
# past this. Without a timeout the slot stays blocked on a socket for as
# long as the server keeps it open, and the run never finishes.
SUBMIT_POLL_TIMEOUT_SECONDS = 120

# How long the WHOLE poll of one simulation may last, from the POST to the
# verdict. `SUBMIT_POLL_TIMEOUT_SECONDS` above bounds ONE request; this one
# bounds the loop the request lives in.
#
# Measured on three real runs (2026-11-15 .. 2026-11-17, 394 simulations
# that finished): p50 = 7 min, p90 = 16 min, p99 = 34 min, max = 67 min.
# 90 min is above the slowest simulation ever measured, with a margin of
# about a third — so the budget never truncates a simulation that the
# platform is actually working on.
#
# The budget exists because the platform can park a simulation at
# `progress: 0.1` for ever (measured 2026-11-17: two of them sat there for
# three hours and never moved). Such a simulation holds its slot for ever:
# the slot is inside the poll loop, the poll loop has no end, and the run
# has no way to finish. With a budget the slot is given back after 90 min
# and the simulation is cancelled on the platform, so the run keeps going.
SUBMIT_POLL_BUDGET_SECONDS = 5400

# How long the whole verdict of one submission may take. The platform
# answers 503 while the submission is being processed, and it answers 503
# for as long as it likes when the submit system is congested. Without a
# bound the submit slot is held for ever, the queue stops moving and the
# run never finishes. The budget is for the whole poll loop, not for one
# request.
SUBMIT_VERDICT_TIMEOUT_SECONDS = 900

# On 429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED the platform gives no
# Retry-After header, so the client has to wait on its own. Three slots sit
# below the limit, but a slot stuck in a slow poll can push the total over.
SUBMIT_429_WAIT_SECONDS = 60

# How long the run waits for the submit slots to finish before it gives up
# on them. The wait has to be bounded: a simulation that the platform keeps
# at `progress: 0.1` for ever holds its slot for ever, and the run would
# never write its CSVs and never mail its summary (measured on a real run,
# 2026-11-17: two simulations stuck at 10 % held the drain open for three
# hours after the operator had stopped the run).
#
# This is the HARD cap of the whole drain: no simulation may live longer
# than this inside the drain, whatever its own deadline says. It is the
# answer to "the operator asked to stop — how long may they wait?" and it
# is deliberately larger than `SUBMIT_SIMULATION_DEADLINE_SECONDS`, so the
# per-simulation deadline is what normally decides, and this cap only ever
# cuts the tail.
SUBMIT_DRAIN_TIMEOUT_SECONDS = 3600

# How long ONE simulation may live, counted from the moment it was POSTed
# (not from the moment the drain started).
#
# Why it has to be counted from the POST: a deadline shared by every
# simulation of the drain is a deadline RELATIVE to the drain, so a
# simulation posted late is cut early. Measured on the real run of
# 2026-11-19: the drain started at 10:16:47 with a 900 s budget, so its
# deadline was 10:31:47; the alpha posted at 10:22:16 (9.5 min old) and
# the one posted at 10:25:08 (6.6 min old) were both cancelled while
# they were still running normally — the platform's own p50 is 7 min and
# its p90 is 16 min. Two healthy alphas were killed by a clock that had
# nothing to do with them.
#
# 45 min is above the p99 of the measured runtimes (34 min, over 394
# finished simulations), so a simulation the platform is really working
# on is never truncated by it. The slowest simulation ever measured (67
# min) is above it, but that one is a single outlier — and the hard cap
# of the drain (60 min) is what bounds it. A simulation parked at
# `progress: 0.1` (2026-11-17: two of them sat there for three hours) is
# over this budget within minutes of the drain starting, and is cancelled
# at once — the anti-hang mechanism keeps its speed.
SUBMIT_SIMULATION_DEADLINE_SECONDS = 2700

# The check in a 403 body that means "no submission quota left today". Only
# this one counts as a system error (tomorrow it can be submitted again);
# every other check in a 403 body is a policy change. We already check the
# quota ourselves before posting, so a 403 REGULAR_SUBMISSION can only mean
# a race with another slot — still a system error, not a policy change.
SUBMIT_QUOTA_CHECK_NAME = "REGULAR_SUBMISSION"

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
    "submitted": "Đã submit thành công lên platform (HTTP 200), và alpha đã được xác minh trên platform (status=ACTIVE, stage=OS, dateSubmitted đã có).",
    "submit_indeterminate": "BRAIN nhận lệnh submit nhưng chưa xác minh được alpha đã lên platform — chưa rõ có submit thành công hay không, nên không tốn quota và không ghi là đã submit.",
    "no_quota": "Đã pass check nhưng hết quota submit 4/ngày (quota chỉ trừ khi submit thành công, nên lần này không tốn quota).",
    "submit_throttled": "Hệ thống submit của BRAIN đang nghẽn (HTTP 429 THROTTLED) — lỗi hạ tầng, không phải lỗi của alpha.",
    "submit_error": "Lỗi HTTP khác khi gọi POST /alphas/<alpha_id>/submit — lỗi hệ thống, alpha vẫn tốt.",
    "policy_drift": "Đã pass check nhưng bị BRAIN từ chối lúc submit (HTTP 403) vì chính sách đã đổi so với lúc check — payload không còn phù hợp tiêu chí hiện hành.",
    "check_failed": "Không pass GET /alphas/<alpha_id>/check — bản chất alpha không đạt tiêu chí nền tảng của BRAIN, cần sửa expression.",
    "sharpe_below_threshold": "Sharpe không vượt ngưỡng 1.0 nên không đủ điều kiện submit.",
    "sharpe_negative": "Sharpe âm (< -1.0) — sai dấu; đã nạp bản reverse vào hàng đợi ưu tiên cho lượt simulate sau.",
    "simulation_error": "Simulation thất bại ở bước POST /simulations hoặc platform báo lỗi — không tạo được alpha_id nên không có metrics.",
    "simulation_cancelled": "Simulation đã bị huỷ trên platform (DELETE /simulations) trước khi sinh ra alpha — không có alpha_id, không có metrics, ngày mai sẽ sinh expression khác chứ không thử lại alpha này.",
    "measurement_error": "Alpha đã được tạo nhưng chưa đọc được metrics (lỗi hệ thống) — cần đo lại và check lại, chưa có kết luận nào về alpha.",
}

# Which file receives the row of every outcome. The boundary: a SYSTEM error
# (no quota, 429) goes to submitable.csv; a POLICY change (a 403 that is not
# about quota) goes to passcheck_unsubmitable.csv; a wrong alpha (check FAIL)
# goes to potential_submit.csv; a sharpe below threshold goes to
# failed_submit.csv.
OUTCOME_CSV_PATH = {
    "submitted": SUCCESS_CSV_PATH,
    # The alpha exists and is still good, but the platform never confirmed
    # that the submission went through. It goes back into the pile of
    # alphas waiting to be submitted — with its id, so it can be submitted
    # another day. It does NOT consume quota: nothing was confirmed.
    "submit_indeterminate": SUBMITABLE_CSV_PATH,
    "no_quota": SUBMITABLE_CSV_PATH,
    "submit_throttled": SUBMITABLE_CSV_PATH,
    "submit_error": SUBMITABLE_CSV_PATH,
    "policy_drift": PASSCHECK_UNSUBMITABLE_CSV_PATH,
    "check_failed": POTENTIAL_CSV_PATH,
    "sharpe_below_threshold": FAILED_CSV_PATH,
    "sharpe_negative": FAILED_CSV_PATH,
    "simulation_error": FAILED_CSV_PATH,
    "simulation_cancelled": FAILED_CSV_PATH,
    "measurement_error": SUBMITABLE_CSV_PATH,
}

# ---------------------------------------------------------------------------
# The prompt of the readable-alpha builder
# ---------------------------------------------------------------------------

READABLE_PROMPT = """You document quantitative expressions for human readers.
You do NOT write, edit, simplify or reorder executable FASTEXPR.

Python has already chosen which subexpressions get a name. For each entry in
requested_node_ids, propose a short name for it. You may not add a node that is
not requested, and you may not drop one: Python keeps a name either way.

Every argument below is already resolved for you. A field argument carries what
that field measures, a call argument carries what that operator does together
with its own resolved arguments, a number argument carries the literal value.
Use those meanings. Never guess what a field means from its name.

Return JSON matching the supplied schema, nothing else.

aliases: one entry per requested_node_ids, and no other entries. If you cannot
name one, leave it out; Python will supply a safe deterministic name.
- The name must NOT be any word in forbidden_alias_names. That list holds every
  operator name, every field name and every keyword used by the expression.
- The name must NOT be the name of the operator it names, nor a near copy of it.
  "vec_avg" cannot be called "vec_avg" or "vec_average"; call it
  "average_vector" instead. "ts_regression" cannot be called "ts_regression";
  call it "regression_fit" instead. "rank" cannot be called "rank" or "ranked";
  call it "relative_score" instead.
- Name what the call computes, in your own words. NEVER invent what a vendor
  field means; rely only on the supplied metadata.
- Do not name every rank(). A rank of a field is usually not worth a name.

implementation: describe what the expression computes, step by step, starting at
the outermost call and working inwards. For each step, say what it measures in
the terms of the field descriptions you were given, and keep the exact numeric
parameters. Do not invent units or timing that the metadata does not state.
Write it as flowing prose, not as a list of the instruction lines above.
Keep it under 700 characters. Describe the expression only: no code examples, no
"the user wants to" framing, no closing summary, no usage instructions.

hypothesis: always give one, in one or two sentences, built on what the fields
measure. State the economic mechanism the signal could be capturing. For example,
a signal built from analyst earnings revisions and a valuation field could be
capturing the market underreacting to changes in expected profitability. Say
inside the text that the operators were drawn at random, so this is a guess about
the mechanism and not a finding. Never answer with null and never refuse: a
field without a description still measures something, and you can say what the
signal combines even when you cannot say what the vendor field means.
Keep it under 400 characters.

hint: one concrete next step to test, written as a full sentence. For example,
"test whether the signal still works on the TOP500 universe". Never repeat the
wording of these instructions, and never answer with null unless you truly have
no idea; an empty field is worse than an ordinary suggestion. Keep it under 300
characters.
"""

# ---------------------------------------------------------------------------
# The prompt of the description builder
# ---------------------------------------------------------------------------

# What `reverse` does, stated plainly. The operator table's own description of
# it is "- x", which is exact but says nothing about the effect on the alpha:
# the negation flips the ranking, so the same alpha ranks the opposite stocks.
REVERSE_DESCRIPTION = (
    "reverse(x) is -x: it negates the signal, so the alpha ranks the same "
    "stocks in the opposite order"
)

DESCRIPTION_PROMPT = """You write the description of a quantitative alpha for the platform.

You do NOT write, edit, simplify or reorder executable FASTEXPR.

Answer with exactly three lines, each starting with one of these labels:
Idea:
Rationale for data used:
Rationale for operators used:

Idea: the economic mechanism the signal could be capturing, in one or two
sentences. Build it on what the fields measure. You MUST end it with the
sentence "The operators were drawn at random, so this is a guess about the
mechanism and not a finding." Never answer with null and never refuse.

Rationale for data used: why these fields, in the terms of the descriptions you
were given. Quote what each field measures and say why that quantity belongs
in this signal. Never invent what a vendor field means; rely only on the
supplied descriptions.

Rationale for operators used: why these operators, in the terms of the
descriptions you were given. Say what each one does to the signal, and where
it sits in the expression. The operators were drawn at random, so write the
reasoning as what the operator does here, not as a claim that the operator was
chosen to achieve an effect.

Use the supplied field and operator descriptions. If a field has no
description, say that the field's meaning is not established rather than
guessing.

Keep each part under 400 characters. Write plain prose, no markdown, no code.
"""

# ---------------------------------------------------------------------------
# The grammar of the FASTEXPR parser
# ---------------------------------------------------------------------------

TOKEN_RE = re.compile(
    r'''(?P<WS>\s+)
       |(?P<STRING>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
       |(?P<NUMBER>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)
       |(?P<IDENT>[A-Za-z_][A-Za-z_0-9]*)
       |(?P<OP>\*\*|<=|>=|==|!=|&&|\|\||[()+\-*/%<>=!~?:,.\[\]])
       |(?P<BAD>.)''',
    re.VERBOSE | re.DOTALL,
)

# Binding powers used solely for parsing and equivalence validation. An
# unrecognized syntax fails the parse rather than guessing its meaning.
INFIX_BP: dict[str, tuple[int, int]] = {
    "||": (10, 11), "or": (10, 11),
    "&&": (20, 21), "and": (20, 21),
    "==": (30, 31), "!=": (30, 31),
    "<": (40, 41), "<=": (40, 41), ">": (40, 41), ">=": (40, 41),
    "+": (50, 51), "-": (50, 51),
    "*": (60, 61), "/": (60, 61), "%": (60, 61),
    "**": (80, 80),
}

PREFIX_OPS = {"+", "-", "!", "~", "not"}

RESERVED = {
    "true", "false", "nan", "null", "none", "and", "or", "not", "if", "else",
    "alpha", "inf", "infinity",
}

ALIAS_RE = re.compile(r"^[a-z][a-z0-9_]*$")
