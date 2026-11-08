import csv
import json
import math
import os
import sys
import threading
import time
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from tqdm import tqdm

from Functions.alpha_worker import AlphaWorker
from Functions.cache import CATALOG_MAX_AGE_SECONDS
from Functions.data import BrainData, CatalogBuilder
from Functions.expression_builder import ExpressionBuilder
from Functions.login import RELOGIN_THRESHOLD_SECONDS, BrainLogin
from Functions.operators import OPERATORS_CSV_PATH, OperatorTable
from Functions.random import IntegerSampler


# ---------------------------------------------------------------------------
# The knobs of one run. Every value here changes what the run produces, so
# they sit together above `main()` instead of inside it.
# ---------------------------------------------------------------------------

# Keep only fields that are populated enough to backtest on: the field's own
# coverage (fraction of the universe the field is defined for) and its
# dateCoverage (fraction of the history the field spans) must both clear the
# threshold. dateCoverage is missing on ~4 % of records, and those rows
# fail the comparison.
MIN_COVERAGE = 0.8

# Draws only pick fields whose dataset_valueScore is strictly below this.
# Applied when drawing, not when fetching, so the cache on disk is unchanged.
# None disables the cut.
MAX_VALUE_SCORE = 4

# Draws only pick fields whose dataset_valueScore is at least this. The
# mirror of MAX_VALUE_SCORE: it drops the cheapest datasets and keeps the
# ones the platform rates highest. A missing score is NaN and fails the
# comparison, so those rows are dropped too. None disables the cut.
MIN_VALUE_SCORE = 1

# Operator calls allowed in one FASTEXPR. Counted on the rendered text:
# nested calls count, and an operator that repeats its argument multiplies
# the cost of everything below it (sqrt^3(f) = 5 + 4*25 = 105).
OPERATOR_LIMIT = 14

# Operators one join costs when it joins two bare fields with a
# scale-sensitive binary operator: 1 binary + 2 rank() (see
# ExpressionBuilder.SCALE_SENSITIVE). Measured, not tuned: lowering it makes
# `build` underestimate the cost and overshoot OPERATOR_LIMIT.
JOIN_COST = 2

# The number of wrappers applied on top of the joined tree, drawn from
# 0..POST_WRAPPERS. A wrapper here transforms the combined signal, which
# is a position no leaf-level wrapper can reach.
POST_WRAPPERS = 1

# categoryid values the field draws are restricted to (see
# Docs/categoryid.md). Empty keeps the draw uniform over the whole catalog.
THEME = []

# Region codes the scope is drawn from (see config/scopes.yaml). Empty draws
# the region uniformly over every region. Delay and universe are not
# filtered: the delay is drawn among the region's (region, delay) pairs and
# the universe among that pair's universes.
REGION = ['GLB']

# Master switch for reaching the platform. True may log in and refetch; False
# keeps the run entirely on disk, reusing snapshots even after they age out.
LOGIN_ALLOW = True

# n leaves need n-1 joins, which eats the operator budget: at n=60 only
# 5 operators remain and the expression degenerates into a bare `add` chain.
FIELD_COUNTS = (2,)

# Alphas generated per entry of FIELD_COUNTS.
# 30 for the phase-C stress test: verify reactive refill + logic stable.
ALPHA_COUNT = 30

# Worker processes. Measured on 1000 alphas (n=2, limit=14, 20 CPUs):
# sequential 22 alpha/s, 4 processes 89, 8 processes 145, 16 processes 181;
# threads were slower than one.
WORKERS = 16

# ---------------------------------------------------------------------------
# The knobs of the submit pipeline. Off by default: a run that only produces
# expressions must not touch the platform. Turn it on only when the alpha
# pool is meant to go through simulation + check + submit.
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

# Where the measurement of every alpha is stored. `results/` is gitignored.
#
# BRAIN_RESULTS_DIR moves the whole output tree somewhere else. It exists
# because `results/` is gitignored: a `git clean -fdx` in another session
# of the same workspace deletes it, and with it the measurement of a run
# that took hours to produce. The stress test points it outside the repo
# for exactly that reason.
RESULTS_DIR = Path(os.environ.get(
    "BRAIN_RESULTS_DIR", Path(__file__).parent / "results"))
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

# The check in a 403 body that means "no submission quota left today". Only
# this one counts as a system error (tomorrow it can be submitted again);
# every other check in a 403 body is a policy change. We already check the
# quota ourselves before posting, so a 403 REGULAR_SUBMISSION can only mean
# a race with another slot — still a system error, not a policy change.
SUBMIT_QUOTA_CHECK_NAME = "REGULAR_SUBMISSION"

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


# ---------------------------------------------------------------------------
# The session: one BRAIN session for the whole run, re-logged in exactly once.
# ---------------------------------------------------------------------------


class SessionGuard:
    """One BRAIN session, re-logged in exactly once when it dies.

    A BRAIN session lives about four hours, so a long run can meet a dead
    session halfway. The rule is: re-login once (persona included), and if
    the persona cannot be verified, stop the whole program — the platform
    only allows 25 logins per day, so spamming is not an option.

    - `relogin_used` makes sure there is at most one re-login per run. The
      second 401 stops the run instead of logging in again.
    - The lock makes sure that when all three slots meet a 401 at the same
      moment, only one of them logs in; the other two wait.
    - `dead` tells the other slots to stop.

    `just_refreshed` separates two things `relogin_used` merges together: a
    refresh that succeeded (so a following 401 means the token was revoked,
    which cannot be recovered) and a refresh that failed.
    """

    def __init__(self, login, session):
        self.login = login
        self.session = session
        self.relogin_used = False
        self.refresh_count = 0        # successful re-logins
        self.just_refreshed = False   # session was just replaced
        self.dead = False
        # The persona could not be verified: the re-login produced no
        # session. The run has to stop — the platform allows 25 logins a
        # day, so there is no second try.
        self.persona_failed = False
        # The 401s seen so far, and the ones that survived a refresh. The
        # stress test watches them: a 401 that ends the run is the one
        # number the reader has to see, because it means the token was
        # revoked and the run had to stop.
        self.count_401 = 0
        self.count_401_after_refresh = 0
        # Called with one line of text when a re-login happens, so the
        # dispatcher can write it into the trace. None means nobody listens.
        self.refresh_listener = None
        self._lock = threading.Lock()
        # An Event instead of a Condition: it avoids the deadlock of a
        # missed notify (see `refresh`).
        self._refresh_done = threading.Event()

    def refresh(self, observed_count=0):
        """Re-login once after a 401. Returns True when there IS a new session.

        `login.get_session()` is used, not `start_session()`: get_session()
        respects RELOGIN_THRESHOLD_SECONDS, so while the token is still alive
        it only returns the cache — no login is spent.

        The three slots can meet a 401 at the same time. Only the first one
        logs in; the other two find `relogin_used = True` and must WAIT for
        the new session instead of concluding the run is dead — that is why
        they wait on `_refresh_done`.

        An Event is used rather than a Condition: `Condition.notify_all()`
        called before the second slot gets to `wait()` would leave that slot
        waiting forever. The Event keeps its "set" state, so there is no
        window where the notification is missed.

        `observed_count` is the value of `refresh_count` BEFORE the request
        that answered 401. It is what decides whether a new session appeared
        in the meantime: `refresh_count > observed_count` means "yes, the
        session was replaced after the request was sent".

        It cannot be read inside this function: a slot that reaches the 401
        AFTER another slot already finished the refresh would read the new
        count, conclude that nothing changed, and stop the run even though
        the session is alive again. That is why the caller passes the count
        it observed before sending the request.

        The comparison is on `refresh_count` and not on a boolean: with a
        boolean, the slot that meets the second 401 (after another slot
        already refreshed successfully) would see `refreshed == True`, return
        True and retry with the DEAD session — 401 again, forever.
        `refresh_count` counts successful refreshes, so only an increase means
        there really is a new session.

        `login.get_session()` runs OUTSIDE the lock because it can block up
        to PERSONA_TIMEOUT_SECONDS (600 s) waiting for the persona. Holding
        the lock that long would block the other two slots as well.
        """
        with self._lock:
            already_refreshing = self.relogin_used
            if not already_refreshing:
                self.relogin_used = True

        if already_refreshing:
            # Another slot is waiting for the persona. Wait for it and use
            # the new session.
            self._refresh_done.wait()
            if self.refresh_count > observed_count:
                return True
            # No new session appeared after the request that answered 401:
            # the token was revoked. The run cannot continue, and the flag
            # has to be set here — the caller of `refresh` may be the poller,
            # which does not look at the status code.
            self.dead = True
            return False

        new_session = None
        try:
            new_session = self.login.get_session()
        finally:
            # The event is always set, even when the login raised, so the two
            # other slots do not wait forever.
            with self._lock:
                if new_session is None:
                    # The persona could not be verified within
                    # PERSONA_TIMEOUT_SECONDS.
                    self.dead = True
                    self.persona_failed = True
                else:
                    self.session = new_session
                    self.refresh_count += 1
                    # Signal to the dispatcher: the session was just replaced.
                    self.just_refreshed = True
            self._refresh_done.set()
            self._notify_refresh(new_session is not None)
        return not self.dead

    def _notify_refresh(self, ok):
        """Tell the dispatcher that a re-login happened, and how it ended.

        The dispatcher is the only place that can write the event into the
        trace, and the re-login is the one event of the run that a reader
        has to see: it is the moment the session was replaced, or the moment
        the persona could not be verified and the run has to stop.
        """
        listener = getattr(self, "refresh_listener", None)
        if listener is None:
            return
        if ok:
            listener(f"       [401] session expired — re-login succeeded "
                     f"(refresh #{self.refresh_count}), persona verified")
        else:
            listener("       [401] session expired — re-login FAILED: persona "
                     "could not be verified, run stops (no second login attempt)")

    def request(self, method, path, **kwargs):
        """Call the API, re-logging in once on a 401.

        `path` is relative to the base URL, or an absolute URL — the progress
        URL of a simulation is absolute and does not depend on the session.

        Returns the response. When the re-login failed (persona not
        verified) `self.dead` is set and the 401 response is returned — the
        caller checks `guard.dead` to stop.
        """
        url = path if path.startswith("http") else self.login.base_url + path
        # The session and the count are taken together, under the lock: a
        # refresh that happens between the two reads would leave the count
        # describing a session that is not the one the request goes out with.
        with self._lock:
            observed = self.refresh_count
            session = self.session
        response = session.request(method, url, **kwargs)
        if response.status_code != 401:
            return response
        with self._lock:
            self.count_401 += 1
        if not self.refresh(observed):
            return response
        with self._lock:
            session = self.session
        response = session.request(method, url, **kwargs)
        if response.status_code == 401:
            # The second 401: the refresh did not help, so the token was
            # revoked. Nothing recovers from that inside this run — the run
            # stops instead of logging in again.
            with self._lock:
                self.count_401_after_refresh += 1
            self.dead = True
        return response


# ---------------------------------------------------------------------------
# The quota: four successful submissions per day.
# ---------------------------------------------------------------------------


def _display_lines(done, n, profile, expression, identical, online):
    """The lines the terminal shows for one generated alpha.

    Kept separate from the printing so the wording can be asserted without
    running a whole generation. Two rules decide what is shown:

    - the ORIGINAL readable form belongs to the alpha that was just
      generated, so it is printed with it;
    - the REVERSE readable form belongs to a different alpha — the negated
      one, which only exists once the original comes out with the wrong
      sign. Printing it here would show an alpha that has not been
      simulated yet, so it is printed later, when the reverse payload is
      taken off the priority queue.
    """
    lines = [f"[{done}] N={n} ops={profile['operator_count']} identical={identical}  {expression}"]
    readable = profile.get("readable_expression")
    if readable:
        lines.append(f"       readable: {readable}")
    if online:
        has_desc = "description" in profile
        has_reverse = profile.get("reverse_readable_expression") is not None
        reverse_str = " + reverse" if has_reverse else ""
        desc_str = " (with description)" if has_desc else ""
        lines.append(f"       → Payload ready{desc_str}{reverse_str}")
    return lines


def _display_reverse_line(item):
    """The line printed when a reverse payload leaves the priority queue.

    `None` when the item carries no reverse expression.

    Two shapes are accepted, because the reverse travels in two shapes:
    an item that IS the reverse payload (its expression sits at the top
    level, and that is what the dispatcher puts on the priority queue), and
    an item that CARRIES a reverse payload (nested under "reverse", the
    shape the original alpha uses). Only the second one is a wrapper.
    """
    if item.get("reverse"):
        expression = item["reverse"].get("expression") or ""
    else:
        expression = item.get("expression") or ""
    if not expression:
        return None
    return f"       [PRIORITY] reverse: {expression}"


class ProgressTracker:
    """Tracks simulation + submission progress with tqdm + daily quota display."""

    def __init__(self, quota=None):
        self.quota = quota
        self.simulated_count = 0
        self.submitted_count = 0
        self.lock = threading.Lock()

    def update_simulated(self, inc=1):
        """Increment simulated alpha count."""
        with self.lock:
            self.simulated_count += inc

    def update_submitted(self, inc=1):
        """Increment successful submission count."""
        with self.lock:
            self.submitted_count += inc

    def get_status(self):
        """Return current status line.

        The quota part names the slots used TODAY, not the slots this run
        submitted: the quota is a daily budget, and an earlier run of the
        same day already spent some of it. `quota.used()` reads the log, so
        the number matches what the platform will see.
        """
        with self.lock:
            quota_info = ""
            if self.quota:
                used = self.quota.used()
                remaining = max(0, self.quota.daily - used)
                quota_info = f" | Quota: {used}/{self.quota.daily} (còn {remaining})"
            return f"Simulated: {self.simulated_count} | Submitted: {self.submitted_count}{quota_info}"


class SubmitQuota:
    """Counts the alphas SUBMITTED SUCCESSFULLY in the day's window, 4 a day.

    The quota window is a fixed 24 h anchored at 15:00 UTC+7 (3 AM
    US/Eastern, the hour BRAIN resets its daily counter). The anchor does
    not slide: every run of the same day sees the same window, so running
    the script again does not "reset" the quota.

    The history lives in `results/submit_quota.log` — each line is the
    UTC+7 timestamp of a SUCCESSFUL submission. That file is the source of
    truth, because the quota has to be counted across runs, not inside one
    process.

    The rule: only a successful submission consumes quota. A POST answered
    with 403/429/network error did not put the alpha on the platform, so it
    must not count against the 4 a day. That is why the log is NOT written
    before the POST.
    """

    def __init__(self, path=None, daily=None):
        self.path = Path(path) if path is not None else SUBMIT_QUOTA_LOG_PATH
        self.daily = daily if daily is not None else SUBMIT_DAILY_QUOTA
        self._lock = threading.Lock()
        # Submissions in flight (reserved, no verdict yet). This lives only
        # in RAM: it is not written to the file, because it is not known
        # yet whether they succeed.
        self._inflight = 0
        # The platform reported no quota left (403 REGULAR_SUBMISSION) while
        # the local counter still has slots: stop trying, do not spam 403.
        self._platform_exhausted = False

    @staticmethod
    def _window_start(now_utc7):
        """The beginning of the quota window that contains `now_utc7`.

        The anchor is 15:00 UTC+7 every day. If the current time is at or
        after 15:00 the anchor is today, otherwise it is yesterday.
        """
        anchor = now_utc7.replace(
            hour=SUBMIT_QUOTA_HOUR_UTC7, minute=0, second=0, microsecond=0
        )
        if now_utc7 < anchor:
            anchor -= timedelta(days=1)
        return anchor

    def _used_in_window(self, now_utc7):
        """Successful submissions already used in the window of `now_utc7`."""
        if not self.path.exists():
            return 0
        start = self._window_start(now_utc7)
        count = 0
        for line in self.path.read_text().splitlines():
            if not line.strip():
                continue
            stamp = datetime.fromisoformat(line.strip())
            if stamp >= start:
                count += 1
        return count

    def reserve(self):
        """Hold a slot for a submission in flight. False when there is none left.

        The slot is held in RAM only, the file is not written yet — whether
        that submission succeeds is still unknown. `commit()` has to be
        called on success and `release()` on failure, otherwise a slot leaks.
        """
        now = datetime.now(timezone(timedelta(hours=7)))
        with self._lock:
            if self._platform_exhausted:
                return False
            if self._used_in_window(now) + self._inflight >= self.daily:
                return False
            self._inflight += 1
            return True

    def commit(self):
        """Record a successful submission — this is what consumes quota.

        Must follow a `reserve()`: the slot that is written to the file is
        the slot that was held in RAM. The in-flight count goes back down by
        one, so a submission that fails has to call `release()` instead.
        """
        now = datetime.now(timezone(timedelta(hours=7)))
        with self._lock:
            self._inflight -= 1
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a") as f:
                f.write(now.isoformat(timespec="seconds") + "\n")

    def release(self):
        """The submission did not succeed: no quota is consumed, the slot goes back."""
        with self._lock:
            self._inflight -= 1

    def mark_platform_exhausted(self):
        """The platform answered 403 REGULAR_SUBMISSION: stop trying in this window.

        The local counter and the platform's counter disagree (alphas may
        have been submitted from another account before). Without this flag
        we would spam 403 until the end of the run.
        """
        with self._lock:
            self._platform_exhausted = True

    def has_quota(self):
        """Whether a submission slot is left for today.

        `reserve()` is the authoritative gate — it counts the in-flight
        submissions as well, so three slots cannot overshoot the daily quota
        between the check and the submit. This method is a read-only
        convenience for a human asking "is there room left"; a caller that
        is about to submit must call `reserve()` instead.
        """
        now = datetime.now(timezone(timedelta(hours=7)))
        with self._lock:
            if self._platform_exhausted:
                return False
            return self._used_in_window(now) + self._inflight < self.daily

    def remaining(self):
        """Quota slots left today (the in-flight ones already counted out)."""
        now = datetime.now(timezone(timedelta(hours=7)))
        with self._lock:
            return max(0, self.daily - self._used_in_window(now) - self._inflight)

    def used(self):
        """Quota slots consumed today, across every run of this day.

        The file is the source of truth: a run of yesterday's leftovers
        still counts, so the number shown to the user is the number the
        platform will see.
        """
        now = datetime.now(timezone(timedelta(hours=7)))
        with self._lock:
            return min(self.daily, self._used_in_window(now) + self._inflight)


# ---------------------------------------------------------------------------
# The registry of simulations that are running on the platform.
# ---------------------------------------------------------------------------


class SimulationRegistry:
    """Tracks the running simulations so they can be recovered after a session death.

    Why: a dead session does NOT stop the simulation on the server. It keeps
    running and will produce an alpha. If its trace is lost (a slot is
    killed, the run is restarted), that alpha exists in the account and
    nobody takes its measurement — a silent loss of results.

    The registry holds the (progress_url, payload, description, source) of
    every simulation that has been posted but is not finished. After a
    re-login every progress_url is polled again: the finished ones get
    their alpha_id, measurement and submission check; the ones still
    running go back onto the poll queue.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._pending = {}   # progress_url -> item

    def track(self, progress_url, item):
        """Record a simulation that has just been posted and is not finished."""
        with self._lock:
            self._pending[progress_url] = item

    def complete(self, progress_url):
        """Drop the progress_url from the registry (finished or failed).

        Returns True when THIS call is the one that dropped it, False when
        somebody else already did. The return value is what makes the
        registry a claim: two slots that poll the same progress_url (a slot
        and the recovery sweep, say) get the alpha_id exactly once, because
        only the one that removed the entry from the registry continues.
        """
        with self._lock:
            return self._pending.pop(progress_url, None) is not None

    def get(self, progress_url):
        """Get the original item of a tracked progress_url."""
        with self._lock:
            return self._pending.get(progress_url)

    def pending_items(self):
        """The items of every simulation still being tracked."""
        with self._lock:
            return list(self._pending.values())


# ---------------------------------------------------------------------------
# The calls to the platform.
# ---------------------------------------------------------------------------

# How many times the platform throttled a simulation POST with 429, and how
# many seconds the client spent waiting for it. The counters live at module
# level because `_post_simulation` is a plain function: the concurrency limit
# of the platform is a property of the whole run, not of one slot.
SIM_429_COUNT = 0
SIM_429_WAIT_TOTAL = 0
_SIM_LOCK = threading.Lock()


def _trace_line(text):
    """Append one line to the trace file, flushed.

    The trace is the only output of a run that survives a redirected
    stdout: the lines written through the progress bar sit in the stdout
    buffer and are overwritten by the next bar redraw before they are
    flushed. This file is flushed on every line.

    The parent directory is created here: the trace is written BEFORE the
    result row (the row is what creates the directory), so without this
    the very first alpha of a run would raise instead of being recorded.
    """
    with _SIM_LOCK:
        SUBMIT_TRACE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with SUBMIT_TRACE_LOG_PATH.open("a") as f:
            f.write(text.strip() + "\n")
            f.flush()


def _post_simulation(guard, payload):
    """POST one payload to /simulations, retrying on HTTP errors.

    The retry follows the reference (ace_lib.simulation_progress): an HTTP
    error waits SUBMIT_RETRY_WAIT_SECONDS and is tried again, at most
    SUBMIT_RETRY_ATTEMPTS times. A logical error of the platform (status
    ERROR) is not handled here — it shows up during polling.

    429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED is handled apart: it is the
    platform's concurrency limit (measured at 7 simultaneous simulations),
    not an error of the payload, so it has to be waited out and retried.

    The 429s are counted: the platform's concurrency limit is a number the
    stress test has to be able to report (how many times the client was
    throttled, and how long it waited), and the counter is the only place
    that knows it — the response of the last attempt does not say how many
    retries came before it.
    """
    for attempt in range(SUBMIT_RETRY_ATTEMPTS + 1):
        r = guard.request("POST", "/simulations", json=payload)
        if r.status_code // 100 == 2:
            return r
        if r.status_code == 401:
            return r  # the guard already re-logged in or marked itself dead
        if r.status_code == 429 and "CONCURRENT_SIMULATION_LIMIT_EXCEEDED" in r.text:
            with _SIM_LOCK:
                global SIM_429_COUNT, SIM_429_WAIT_TOTAL
                SIM_429_COUNT += 1
                SIM_429_WAIT_TOTAL += SUBMIT_429_WAIT_SECONDS
                count = SIM_429_COUNT
            _trace_line(f"       [429] simulation throttled "
                        f"(CONCURRENT_SIMULATION_LIMIT_EXCEEDED) — retry #{count}, "
                        f"waiting {SUBMIT_429_WAIT_SECONDS}s")
            time.sleep(SUBMIT_429_WAIT_SECONDS)
            continue
        if attempt < SUBMIT_RETRY_ATTEMPTS:
            time.sleep(SUBMIT_RETRY_WAIT_SECONDS)
    return r


def _poll_simulation(guard, progress_url, once=False, timeout=None):
    """Poll a simulation until it is done, following the Retry-After header.

    The progress URL is the absolute URL the platform returned in the
    Location header of POST /simulations. It does not depend on the
    session, so after a re-login the very same URL is polled again — that is
    how the alpha_id of an interrupted simulation is recovered. It is never
    posted again: that would create an extra alpha.

    Retry-After is the number of seconds still to wait: above 0 the
    simulation is still running, 0 means it is done (or failed). The
    platform computes it from the depth of its queue, so the client does
    not have to guess an interval.

    `once=True` polls exactly once and returns the current state — used by
    the recovery step after a re-login, so it does not block a slot.

    `timeout` is how long ONE request may take. A request that does not
    answer within it is given up on: a platform that holds the connection
    open forever must not block a slot forever. It is NOT a budget for the
    whole loop — a simulation that takes minutes to run is polled again and
    again, and each poll gets its own timeout.
    """
    while True:
        with guard._lock:
            observed = guard.refresh_count
            session = guard.session
        try:
            r = session.get(progress_url, timeout=timeout)
        except requests.exceptions.Timeout:
            # The socket itself timed out: the server is not answering.
            return {"alpha_id": None, "error": "timeout", "running": False}
        if r.status_code == 401:
            # The session died. Re-login once, then poll OUR OWN url again.
            # `observed` is the count before the request: it tells the guard
            # whether another slot already replaced the session in the
            # meantime, in which case no new login is needed.
            if not guard.refresh(observed):
                return {"alpha_id": None, "error": "session lost while polling",
                        "running": False}
            continue
        if r.status_code // 100 != 2:
            # 503 without a Retry-After means the platform gave up on the
            # request (the simulation is still running on its side). It is
            # a system error of THIS attempt, not of the alpha: the
            # simulation keeps running, so the alpha is not lost — but the
            # poll has to give up rather than spin.
            if r.status_code == 503 and not r.headers.get("Retry-After"):
                return {"alpha_id": None, "error": "timeout", "running": False}
            if once:
                return {"alpha_id": None, "error": f"HTTP {r.status_code}",
                        "running": False}
            time.sleep(SUBMIT_RETRY_WAIT_SECONDS)
            continue
        retry_after = float(r.headers.get("Retry-After", 0))
        if retry_after == 0:
            body = r.json()
            # The simulation is over: the platform says what it produced.
            # The line is the measurement of how long the whole cycle took
            # — POST, queue, backtest — which is the number a reader needs
            # to judge the throughput of a run.
            _trace_line(f"       [POLL] done status={body.get('status')} "
                        f"alpha={body.get('alpha')}")
            if body.get("status") == "ERROR":
                return {"alpha_id": None, "error": body, "running": False}
            alpha_id = body.get("alpha")
            if not alpha_id:
                # The simulation finished without producing an alpha
                # (alpha == 0). There is nothing to recover — it failed, and
                # it is not simulated again.
                return {"alpha_id": None, "error": "simulation produced no alpha",
                        "running": False}
            return {"alpha_id": alpha_id, "status": body.get("status"),
                    "running": False}
        if once:
            # Retry-After above 0: still running. No `alpha` in the body yet.
            return {"alpha_id": None, "running": True, "retry_after": retry_after}
        time.sleep(retry_after)


def _fetch_alpha(guard, alpha_id):
    """Take the full measurement of an alpha.

    The `is` block holds the in-sample metrics: sharpe, fitness, turnover,
    returns, drawdown, margin, pnl, bookSize, longCount, shortCount,
    startDate, and `checks` is the result of each test. The sub-blocks
    `investabilityConstrained` and `riskNeutralized` are the same metrics
    under other constraints — not used here, but kept in the per-alpha JSON.
    """
    # Right after a simulation completes the platform may answer this GET
    # with a Retry-After header or an empty body while the alpha is still
    # being written (ace_lib.get_simulation_result_json waits on Retry-After
    # the same way). Wait and ask again; if the body is still empty after the
    # last attempt, r.json() raises and the caller records the failure.
    for _ in range(SUBMIT_RETRY_ATTEMPTS):
        r = guard.request("GET", "/alphas/" + alpha_id)
        if r.headers.get("Retry-After"):
            time.sleep(float(r.headers["Retry-After"]))
        elif not r.text.strip():
            time.sleep(SUBMIT_RETRY_WAIT_SECONDS)
        else:
            break
    else:
        r = guard.request("GET", "/alphas/" + alpha_id)
    result = r.json()
    is_stats = result.get("is", {})
    return {
        "alpha_id": alpha_id,
        "sharpe": is_stats.get("sharpe"),
        "fitness": is_stats.get("fitness"),
        "turnover": is_stats.get("turnover"),
        "returns": is_stats.get("returns"),
        "drawdown": is_stats.get("drawdown"),
        "margin": is_stats.get("margin"),
        "pnl": is_stats.get("pnl"),
        "book_size": is_stats.get("bookSize"),
        "long_count": is_stats.get("longCount"),
        "short_count": is_stats.get("shortCount"),
        "start_date": is_stats.get("startDate"),
        "checks": is_stats.get("checks", []),
        "raw": result,
    }


def _save_failure(item, simulated_at, reason, outcome="simulation_error", alpha_id=None):
    """Write the row of an alpha that failed before it got an alpha_id.

    An alpha that fails at the POST step has no metrics, so the measured
    columns stay empty. The row still goes into failed_submit.csv with
    outcome `simulation_error` — the reason sits in the `reason` column.

    The outcome is a parameter because not every failure of this kind is
    the same kind of failure: a poll that timed out is a SYSTEM error (the
    simulation is still running on the platform, the alpha may still be
    born), so it belongs to submitable.csv, not to failed_submit.csv.

    This is the one exception to the invariant "one row per alpha, with an
    alpha_id": an alpha that died at the POST step really has no id.
    """
    empty_metrics = {
        "alpha_id": alpha_id, "sharpe": None, "turnover": None,
        "fitness": None, "returns": None, "drawdown": None,
        "margin": None, "pnl": None, "book_size": None,
        "long_count": None, "short_count": None, "start_date": None,
        "raw": {},
    }
    return _save_results(
        empty_metrics, item["source"], item["scope"], item["expression"],
        None, outcome, simulated_at=simulated_at, reason=reason,
    )


def _save_results(metrics, source, scope, expression, check, outcome,
                  simulated_at=None, reason=None):
    """Store the result of one alpha in results/.

    The row goes into the file that belongs to `outcome` (see
    OUTCOME_CSV_PATH): success / submitable / passcheck_unsubmitable /
    potential / failed. All five files share one header, so they can be
    read together without fixing up columns.

    The CSV files are appended, not truncated: a killed run still keeps the
    alphas it already measured.

    `check` is the result of `_check_submission`: it says whether the alpha
    can be submitted and which checks failed. `submittable` is empty when
    the check endpoint could not be reached (dead session) — that is
    distinguishable from False (reached it and it was blocked).

    `simulated_at` is when we posted /simulations — passed in from outside
    because that moment happens in `_run_slot`, not here.

    `reason` is why the alpha could not be submitted, in words a reader
    understands. By default it comes from OUTCOME_REASON[outcome]; the
    caller can pass a more specific reason (with the name of the failed
    check, for instance).
    """
    check = check or {}
    row = {
        "simulated_at": simulated_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "alpha_created_at": (metrics.get("raw") or {}).get("dateCreated"),
        "alpha_id": metrics.get("alpha_id"),
        "source": source,
        "region": scope["region"],
        "delay": scope["delay"],
        "universe": scope["universe"],
        "sharpe": metrics.get("sharpe"),
        "turnover": metrics.get("turnover"),
        "fitness": metrics.get("fitness"),
        "returns": metrics.get("returns"),
        "drawdown": metrics.get("drawdown"),
        "margin": metrics.get("margin"),
        "pnl": metrics.get("pnl"),
        "book_size": metrics.get("book_size"),
        "long_count": metrics.get("long_count"),
        "short_count": metrics.get("short_count"),
        "start_date": metrics.get("start_date"),
        "submittable": check.get("submittable"),
        "outcome": outcome,
        "reason": reason or OUTCOME_REASON[outcome],
        "failed_checks": ";".join(check.get("failed", [])),
        "expression": expression,
    }
    path = OUTCOME_CSV_PATH[outcome]
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    ALPHA_DIR.mkdir(parents=True, exist_ok=True)
    # The header is written by whoever creates the file. `exists()` and the
    # append are not atomic, but the caller holds the dispatcher's lock
    # around this call, so only one slot can be here at a time.
    write_header = not path.exists()
    with path.open("a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=METRICS_CSV_COLUMNS)
        if write_header:
            writer.writeheader()
        writer.writerow(row)
    if metrics.get("alpha_id"):
        (ALPHA_DIR / f"{metrics['alpha_id']}.json").write_text(
            json.dumps(metrics["raw"], indent=2, default=str)
        )
    return row


def _patch_description(guard, alpha_id, description):
    """Attach the description to the alpha.

    The shape of the API is `{"regular": {"description": ...}}` — the key
    `regular_desc` is rejected by the platform (400, "Unexpected property").
    """
    r = guard.request(
        "PATCH", "/alphas/" + alpha_id,
        json={"regular": {"description": description}},
    )
    return r.status_code


def _check_submission(guard, alpha_id):
    """Ask the platform whether this alpha can be submitted.

    Endpoint: GET /alphas/{alpha_id}/check. Returns:
      {"checks": [...], "failed": [...], "submittable": bool}

    The rule of the platform: an alpha CANNOT be submitted if any of its
    test results is marked as "FAIL" (how_to_use.py), and `result` is one of
    `PASS`, `FAIL`, `PENDING`, `WARNING`.

    This endpoint is not the same as `is.checks` (from GET /alphas/{id}):
    `is.checks` are the in-sample tests, while `/check` is the readiness to
    be submitted — it includes the correlation with production, which needs
    an extra request.
    """
    r = guard.request("GET", "/alphas/" + alpha_id + "/check")
    if r.status_code // 100 != 2:
        return {"checks": [], "failed": [], "submittable": None}
    body = r.json()
    checks = body.get("is", {}).get("checks", [])
    failed = [c.get("name") for c in checks if c.get("result") == "FAIL"]
    return {"checks": checks, "failed": failed, "submittable": not failed}


def _submit_alpha(guard, alpha_id):
    """Submit an alpha to the platform and wait for the verdict.

    Endpoint: POST /alphas/{alpha_id}/submit (no body), then poll GET on the
    same URL following the Retry-After header.

    403 means the platform refused: the body carries `is.checks` with the
    reason. 201/202/503/303 mean it has been accepted and is being
    processed: keep polling. 200 means success.

    Returns {"ok": bool, "error": str|None, "failed": [names of failed checks]}.
    The list `failed` comes from the 403 body, to know WHY the alpha was
    refused — the reason can be temporary (no quota left), so it must not be
    treated as "the alpha is broken".
    """
    url = "/alphas/" + alpha_id + "/submit"
    r = guard.request("POST", url)
    if r.status_code == 403:
        return {"ok": False, "error": "rejected",
                "failed": _failed_checks(r), "body": r.text}
    if r.status_code == 429:
        return {"ok": False, "error": "throttled",
                "failed": [], "body": r.text}
    if r.status_code not in (200, 201, 202, 303, 503):
        return {"ok": False, "error": f"HTTP {r.status_code}",
                "failed": [], "body": r.text}

    while True:
        p = guard.request("GET", url)
        if p.status_code == 200:
            body = p.json() if p.text.strip() else {}
            # An empty body with 200 is still a success: the platform took
            # the alpha and gives no detail.
            return {"ok": True, "error": None, "failed": [], "body": body}
        if p.status_code == 403:
            return {"ok": False, "error": "rejected",
                    "failed": _failed_checks(p), "body": p.text}
        if p.status_code == 429:
            return {"ok": False, "error": "throttled",
                    "failed": [], "body": p.text}
        retry_after = float(p.headers.get("Retry-After", 0))
        if retry_after == 0 and p.status_code // 100 == 2:
            # 2xx without a clear verdict: treat it as accepted.
            return {"ok": True, "error": None, "failed": [],
                    "body": p.json() if p.text.strip() else {}}
        time.sleep(max(retry_after, 1.0))


def _failed_checks(response):
    """The names of the FAIL checks in the body of a 403 response.

    The 403 body has the shape {"is": {"checks": [...]}}, the same shape as
    the body of `GET /alphas/{id}/check`. Each check has a `name` and a
    `result`.
    """
    try:
        checks = response.json().get("is", {}).get("checks", [])
    except ValueError:
        return []
    return [c.get("name") for c in checks if c.get("result") == "FAIL"]


def _is_quota_rejection(failed):
    """Is this 403 a missing quota (system error) or a policy change?

    Only `REGULAR_SUBMISSION` means the quota is gone. Every other check in
    a 403 body is a policy the platform has changed since we checked — the
    alpha is good but no longer fits the current policy.

    A check that fits neither group counts as a policy change too, because
    the default "system error" would make us spend tomorrow's quota on
    alphas that cannot be submitted. This function protects the alphas.
    """
    return SUBMIT_QUOTA_CHECK_NAME in failed


# ---------------------------------------------------------------------------
# The dispatcher: three slots, three queues.
# ---------------------------------------------------------------------------


def _is_broken_metrics(sharpe, turnover):
    """Check if metrics are broken: NaN sharpe or missing turnover.
    
    These are system errors (measurement incomplete), not verdicts on the alpha.
    """
    return (sharpe is not None and not math.isfinite(sharpe)) or turnover is None


class SubmitDispatcher:
    """Three submit slots running in parallel; a new payload fills a free slot.

    Two payload queues and one poll queue:
    - `queue_reverse`: reverse payloads, highest priority — an original
      alpha that came out with the wrong sign (sharpe < -1.0) makes its
      reverse worth more than a fresh original alpha nobody knows anything
      about.
    - `queue_normal`: original payloads that have not been posted.
    - `poll_queue`: the progress_url of simulations that HAVE been posted —
      they only need polling again, not a new POST. This queue serves the
      recovery after a dead session: the simulation keeps running on the
      server, all that is left is to take its result.

    The dispatcher holds one `SessionGuard` — every request goes through it,
    so a session that dies during the run is re-logged in exactly once and
    the request is tried again.

    `registry` tracks the simulations that have been posted but are not
    finished, so they can be scanned again after a re-login.
    """

    def __init__(self, guard, slots=SUBMIT_SLOTS, progress_tracker=None):
        self.guard = guard
        self.slots = slots
        self.queue_reverse = deque()   # priority
        self.queue_normal = deque()
        self.poll_queue = deque()      # already posted, only poll again
        self.registry = SimulationRegistry()
        self.records = []              # history of the alphas that were processed
        self.progress_tracker = progress_tracker
        # The progress bar of the run, set by main() once it exists. The
        # dispatcher writes its lines THROUGH it: a plain print() from the
        # slot thread would tear the bar that main() is still drawing.
        self.pbar = None
        # The counter of the submission quota, 4 a day. One instance for the
        # whole run, shared by the three slots — with one counter per slot
        # the total would pass 4.
        self.quota = SubmitQuota()
        # Set when the guard can no longer get a session: the re-login was
        # already used, or the persona could not be verified. The slots stop
        # and the run ends.
        self.session_dead = False
        self._lock = threading.Lock()  # protects the file writes of the slots
        self._active = 0               # slots currently working on something
        self._recovered = False        # the in-flight recovery ran already
        # The guard tells the dispatcher when a re-login happened, so the
        # event lands in the trace next to the verdicts it affects.
        if hasattr(guard, "refresh_listener"):
            guard.refresh_listener = self._event

    def pending_count(self):
        """Return the total number of payloads pending (not yet taken by a slot).
        
        Thread-safe: checks the volatile length without lock, since deque
        operations are atomic at the Python level. Used by main() to backpressure
        alpha generation when pending >= SUBMIT_SLOTS.
        """
        return len(self.queue_reverse) + len(self.queue_normal)

    def enqueue(self, item, reverse=False):
        """Put a payload on the queue."""
        (self.queue_reverse if reverse else self.queue_normal).append(item)

    def _enqueue_poll(self, progress_url):
        """Put a progress_url back on the poll queue, once.

        The same simulation can be put back twice: the recovery sweep and
        the slot that polls it both notice that it is still running. A
        second copy would make two slots poll the same simulation, and the
        registry claim would only let one of them process the alpha — the
        other would waste a slot. The queue is checked under the lock.
        """
        with self._lock:
            if progress_url not in self.poll_queue:
                self.poll_queue.append(progress_url)

    def _take(self):
        """Take the next job: reverse, then normal, then poll.

        The order mirrors how much is known about the value of each job:
        - reverse: it is known to have value (it negates an alpha that came
          out with the wrong sign)
        - normal: a new payload, nothing is known about it yet
        - poll: a simulation that has run, it will finish on its own — all
          that is left is to take its result

        Returns ("payload", item) for a payload, ("poll", progress_url) for a
        progress URL, or None when there is no work left or the session is
        dead.
        """
        if self.session_dead:
            return None
        with self._lock:
            if self.queue_reverse:
                job_item = self.queue_reverse.popleft()
                # The reverse readable form is printed HERE, not when the
                # original was generated: the reverse is a different alpha,
                # and it only exists from the moment it leaves the priority
                # queue.
                line = _display_reverse_line(job_item)
                if line:
                    self._write(line)
                job = ("payload", job_item)
            elif self.queue_normal:
                job = ("payload", self.queue_normal.popleft())
            elif self.poll_queue:
                job = ("poll", self.poll_queue.popleft())
            else:
                return None
            self._active += 1
            return job

    def _write(self, line):
        """Print one line of the dispatcher.

        Through the progress bar when there is one, so the bar that main()
        is drawing is not torn by a line from a slot thread. A plain print()
        would write over the bar and leave it half-drawn.
        """
        pbar = self.pbar
        if pbar is not None:
            pbar.write(line)
        else:
            print(line)

    def _run_slot(self, item):
        """Run one slot through: POST → poll → measure → PATCH → check → save.

        item = {"payload", "description", "expression", "scope", "source"}.
        Every error branch writes a record with alpha_id=None and carries on,
        the way the reference (ace_lib.simulate_alpha_list) does: one broken
        alpha must not spoil the whole batch.

        A dead session stops everything: the guard has already tried one
        re-login, and if that did not work `guard.dead` is set and the run
        ends.

        `item["progress_url"]` marks a payload the platform has taken. It
        separates the two cases of a dead session: dead before the POST, the
        payload can be simulated again; dead after the POST, the progress URL
        has to be polled again instead of posting a second time.
        """
        # The moment we POST /simulations — written down so the CSV has the
        # real simulate time, even when the alpha dies later while polling.
        simulated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        alpha_id = None
        try:
            response = _post_simulation(self.guard, item["payload"])
            # What the platform answered to the POST. It is the one line
            # that tells a stalled run apart from a slow one: a 2xx with a
            # Location means the simulation is running on the server and
            # the client is waiting for it, anything else means the
            # simulation never started.
            _trace_line(f"       [POST] {item['source']} -> HTTP "
                        f"{response.status_code} "
                        f"location={'yes' if response.headers.get('Location') else 'no'}")
            if self.guard.dead:
                self.session_dead = True
                self._log({"alpha_id": None, "source": item["source"],
                           "error": self._session_dead_reason("session lost — run stopped")})
                return
            if response.status_code == 401:
                # The guard used its re-login and still got a 401: the token
                # was revoked, which cannot be recovered in this run. Stop.
                self.session_dead = True
                self._log({"alpha_id": None, "source": item["source"],
                           "error": self._session_dead_reason(
                               "session expired (401) — run stopped")})
                return
            if response.status_code // 100 != 2:
                reason = (f"POST /simulations thất bại với HTTP {response.status_code}: "
                          f"{response.text[:300]}")
                self._log({"alpha_id": None, "source": item["source"], "error": reason})
                with self._lock:
                    _save_failure(item, simulated_at, reason)
                return
            progress_url = response.headers["Location"]
            # Written into the registry BEFORE the poll, so that a session
            # that dies during the poll still leaves this progress URL
            # behind for the recovery.
            item["progress_url"] = progress_url
            # The simulate time travels with the item: when the recovery
            # sweep takes the simulation over, the row it writes carries the
            # time of the POST, not the time of the recovery.
            item["simulated_at"] = simulated_at
            self.registry.track(progress_url, item)
            # Count the alpha as simulated ONLY after POST succeeds (HTTP 2xx),
            # not when generate produces the expression.
            if self.progress_tracker:
                self.progress_tracker.update_simulated(1)
            # Poll THIS progress URL again. If the session dies while
            # polling, the guard re-logins once and polls the same URL, so
            # the alpha_id of the interrupted simulation is still recovered
            # instead of simulating it again.
            result = _poll_simulation(self.guard, progress_url,
                                      timeout=SUBMIT_POLL_TIMEOUT_SECONDS)
            if self.guard.dead:
                self.session_dead = True
                self._log({"alpha_id": None, "source": item["source"],
                           "error": self._session_dead_reason(
                               "session lost during polling — run stopped")})
                return
            if result["alpha_id"] is None:
                # The simulation ran on the server and produced no alpha. It
                # is NOT simulated again: that would create an extra alpha
                # and waste quota.
                self.registry.complete(progress_url)
                if result.get("error") == "timeout":
                    # The platform stopped answering the poll. The
                    # simulation keeps running on its side, so the alpha
                    # may still be born — it is a SYSTEM error, not a
                    # verdict on the alpha. It goes to submitable.csv
                    # ("try again tomorrow"), not to failed_submit.csv
                    # ("the alpha is wrong").
                    reason = ("Poll simulation timeout — nền tảng không trả kết quả "
                              "trong thời hạn. Simulation vẫn chạy trên server, alpha "
                              "có thể vẫn được tạo; đây là lỗi hệ thống, không phải "
                              "lỗi của alpha. Thử lại ngày mai.")
                    outcome = "submit_error"
                else:
                    reason = f"Simulation không sinh ra alpha: {result.get('error')}"
                    outcome = "simulation_error"
                self._log({"alpha_id": None, "source": item["source"], "error": reason})
                with self._lock:
                    _save_failure(item, simulated_at, reason, outcome=outcome)
                return
            # The claim: this slot owns the alpha it polled itself. When the
            # session died and the recovery sweep took the simulation over,
            # the sweep already owns it — the slot must not process it a
            # second time.
            if not self.registry.complete(progress_url):
                return
            alpha_id = result["alpha_id"]
            self._process_completed(item, alpha_id, simulated_at)
            # If the session has just been refreshed successfully (guard.
            # refresh() returned True inside _poll_simulation), this is the
            # moment to recover the running simulations.
            self._maybe_recover()
        except Exception as exc:
            # The alpha must not disappear: it gets a row of its own, with
            # the reason, so that "one row per alpha" holds even when the
            # platform or the network fails in an unexpected place.
            self._log({"alpha_id": alpha_id, "source": item["source"], "error": str(exc)})
            with self._lock:
                if alpha_id is None:
                    _save_failure(item, simulated_at, f"Lỗi ngoại lệ khi xử lý alpha: {exc}")
                else:
                    # The alpha exists on the platform, so this is a system
                    # error, not a verdict on the alpha: keep its id and put
                    # it in submitable.csv (try again later).
                    _save_failure(item, simulated_at,
                                  f"Alpha đã được tạo nhưng xử lý thất bại (lỗi hệ thống): {exc}",
                                  outcome="submit_error", alpha_id=alpha_id)

    def _run_poll(self, progress_url):
        """Poll a simulation that has been posted but is not finished.

        Used for the simulations that are still running on the server after
        a re-login, and for the ones a slot posted but could not finish
        polling.

        The poll uses `once=True` (a single poll) and not a poll until the
        end: a slot that waits until the simulation is done is occupied for
        the whole wait, while it could be doing something else. That
        simulation is polled again on the next round.
        """
        item = self.registry.get(progress_url)
        result = _poll_simulation(self.guard, progress_url, once=True)
        if self.guard.dead:
            self.session_dead = True
            return
        if result.get("running"):
            # Still running: back onto the poll queue, tried again later.
            # Wait exactly the Retry-After the platform gave so the poll is
            # not too dense.
            self._enqueue_poll(progress_url)
            time.sleep(result.get("retry_after", SUBMIT_RETRY_WAIT_SECONDS))
            return
        # The claim: whoever removes the entry from the registry owns the
        # alpha. The recovery sweep and this poll can see the same finished
        # simulation at the same time — without the claim, the alpha would
        # be measured, checked and submitted twice.
        if not self.registry.complete(progress_url):
            return
        if result["alpha_id"] is None:
            self._log({"alpha_id": None, "source": item["source"],
                       "error": f"simulation failed: {result.get('error')}"})
            return
        self._process_completed(item, result["alpha_id"], item.get("simulated_at"))
        self._maybe_recover()

    def _maybe_recover(self):
        """If the session has just been refreshed successfully → recover in-flight.

        The flag `just_refreshed` is set by the guard. It has to be cleared
        after it is handled, so the recovery does not run twice. The
        clearing happens under the lock of the dispatcher: three slots can
        reach this point at the same moment after the re-login, and only one
        of them may start the sweep.
        """
        with self._lock:
            if not self.guard.just_refreshed:
                return
            self.guard.just_refreshed = False
            self._recovered = True
        self._recover_inflight()

    def _recover_inflight(self):
        """After a successful re-login: scan the running simulations again.

        Every simulation still in the registry is polled again with the new
        session:
        - Done (Retry-After == 0, an `alpha` is there) → take the alpha_id,
          the measurement, the submission check, store the result, and mark
          the reverse when the sharpe is below the threshold.
        - Still running (Retry-After above 0) → do NOT block: the
          progress_url goes onto the poll queue so any free slot can
          continue polling it.
        - Failed (status ERROR, alpha == 0) → write the error record, do
          not simulate it again.

        This function does not block the dispatching of new payloads: it
        returns right after the classification, and the "still running" part
        is pushed onto the poll queue.
        """
        for item in self.registry.pending_items():
            progress_url = item.get("progress_url")
            if progress_url is None:
                continue
            result = _poll_simulation(self.guard, progress_url, once=True)
            if result.get("running"):
                # Still running → onto the poll queue, it does not block the
                # other slots.
                self._enqueue_poll(progress_url)
                continue
            # The claim: the slot that owns the poll of this simulation
            # removes it from the registry, so the alpha is processed once.
            # A slot that is polling the same simulation at the same time
            # loses the claim and does nothing.
            if not self.registry.complete(progress_url):
                continue
            if result["alpha_id"] is None:
                self._log({"alpha_id": None, "source": item["source"],
                           "error": f"recovered simulation failed: {result.get('error')}"})
                continue
            # Done → take the result like any other alpha.
            self._process_completed(item, result["alpha_id"], item.get("simulated_at"))

    def _process_completed(self, item, alpha_id, simulated_at=None):
        """Process an alpha that has an alpha_id: measure → decide → store.

        Used for the alpha that just simulated and for the alpha recovered
        after a re-login — the two only differ in where the alpha_id comes
        from, the rest is exactly the same.

        `simulated_at` is the moment we posted /simulations. For an alpha
        recovered after a dead session that moment lies in an earlier run, so
        it can be None — then `_save_results` takes the current time, and the
        platform's `alpha_created_at` is the reference to compare it with.

        The decision branches:
          sharpe < -1.0               → failed, the reverse goes to the front
          -1.0 ≤ sharpe ≤ 1.0         → failed
          sharpe > 1.0, check fail    → potential (the alpha itself is wrong)
          sharpe > 1.0, no quota      → submitable (a system error)
          sharpe > 1.0, submit 200    → success
          sharpe > 1.0, submit 403 quota     → submitable (a system error)
          sharpe > 1.0, submit 403 policy    → passcheck_unsubmitable
          sharpe > 1.0, submit 429    → submitable (a system error)
        """
        metrics = _fetch_alpha(self.guard, alpha_id)
        sharpe = metrics["sharpe"]
        turnover = metrics["turnover"]

        # -- 0. A broken measurement. A NaN sharpe compares False with
        # every threshold, so it would slip through the sharpe tests and
        # reach the submit step as if it were a good alpha. A missing
        # turnover means the platform answered with an incomplete
        # measurement. Neither is a verdict on the alpha, so the alpha is
        # NOT submitted — but the platform's own check is still asked,
        # because the platform knows whether its own metric is broken.
        broken_metrics = _is_broken_metrics(sharpe, turnover)

        # -- 1. Wrong sign: the reverse of this alpha is worth more than a
        # fresh original alpha nobody knows anything about, so it gets
        # priority on the queue. A NaN sharpe is not "wrong sign" — it is
        # unknown, and `NaN < -1.0` is False, so it never reaches here
        # by accident.
        if sharpe is not None and sharpe < REVERSE_SHARPE_THRESHOLD:
            with self._lock:
                row = _save_results(metrics, item["source"], item["scope"],
                                    item["expression"], None, "sharpe_negative",
                                    simulated_at=simulated_at)
            self._log(row)
            reverse_item = item.get("reverse")
            if reverse_item:
                self.enqueue(reverse_item, reverse=True)
            return

        # -- 2. Below the sharpe threshold ⇒ it cannot be submitted.
        # A broken sharpe is NOT "below the threshold": it is unknown, so
        # it falls through to the check instead of being written off as a
        # bad alpha.
        if sharpe is not None and sharpe <= SUBMIT_SHARPE_THRESHOLD:
            with self._lock:
                row = _save_results(metrics, item["source"], item["scope"],
                                    item["expression"], None, "sharpe_below_threshold",
                                    simulated_at=simulated_at)
            self._log(row)
            return
        if sharpe is None and not broken_metrics:
            with self._lock:
                row = _save_results(metrics, item["source"], item["scope"],
                                    item["expression"], None, "sharpe_below_threshold",
                                    simulated_at=simulated_at)
            self._log(row)
            return

        # -- 3. Ask the platform whether it can be submitted.
        check = _check_submission(self.guard, alpha_id)
        if check["submittable"] is None:
            # The check endpoint could not be reached: a SYSTEM error, not a
            # verdict on the alpha. It goes to submitable.csv (a system
            # error), not to potential_submit.csv (the alpha is wrong) —
            # calling an unreachable endpoint a failed check would put a
            # perfectly good alpha into the "fix the expression" pile.
            reason = ("Không gọi được GET /alphas/{id}/check (lỗi hệ thống) — "
                      "chưa kết luận được alpha có submit được hay không. "
                      "Alpha vẫn tốt, thử lại ngày mai.")
            with self._lock:
                row = _save_results(metrics, item["source"], item["scope"],
                                    item["expression"], check, "submit_error",
                                    simulated_at=simulated_at, reason=reason)
            self._log(row)
            return
        if not check["submittable"]:
            # Check FAIL ⇒ the alpha itself is wrong. This is the only group
            # that has to be looked at before submitting: the expression or
            # the data has to change.
            reason = ("Không pass GET /alphas/{id}/check. Check đã FAIL: "
                      + ("; ".join(check.get("failed", [])) or "không rõ")
                      + ". Bản chất alpha không đạt tiêu chí nền tảng của BRAIN.")
            with self._lock:
                row = _save_results(metrics, item["source"], item["scope"],
                                    item["expression"], check, "check_failed",
                                    simulated_at=simulated_at, reason=reason)
            self._log(row)
            return

        # -- 3b. The platform says the alpha is fine, but the measurement
        # itself is broken (a NaN sharpe, a missing turnover). The alpha is
        # NOT submitted — a metric that cannot be computed with is not a
        # basis for spending a quota slot — and the row goes to
        # submitable.csv (a system error), because the alpha may be fine
        # and the platform may answer with a complete measurement next
        # time.
        if broken_metrics:
            reason = ("Metric của platform bị lỗi (sharpe không phải số hữu hạn "
                      "hoặc turnover=null) — chưa kết luận được alpha có hợp lệ hay "
                      "không, nên chưa submit. Alpha vẫn tốt, thử lại ngày mai.")
            with self._lock:
                row = _save_results(metrics, item["source"], item["scope"],
                                    item["expression"], check, "submit_error",
                                    simulated_at=simulated_at, reason=reason)
            self._log(row)
            return

        # -- 4. It passed the check: is there submission quota left today?
        # Without quota the alpha is certainly submittable tomorrow, so it
        # goes into submitable.csv.
        if not self.quota.reserve():
            with self._lock:
                row = _save_results(metrics, item["source"], item["scope"],
                                    item["expression"], check, "no_quota",
                                    simulated_at=simulated_at)
            self._log(row)
            return

        # -- 5. Attach the description and submit. The description has to
        # be there BEFORE the submit: it is a field of the alpha, and the
        # platform reads it when the alpha is submitted.
        try:
            _patch_description(self.guard, alpha_id, item["description"])
            verdict = _submit_alpha(self.guard, alpha_id)
        except Exception:
            # The slot would leak its quota slot if the submit raised.
            self.quota.release()
            raise
        if verdict["ok"]:
            # Only now is quota consumed: the alpha is really on the
            # platform.
            outcome = "submitted"
            reason = None
            self.quota.commit()
            if self.progress_tracker:
                self.progress_tracker.update_submitted(1)
        elif verdict["error"] == "throttled":
            # 429: the submit system of BRAIN is congested. A system error,
            # not an error of the alpha — this alpha is still good and can
            # be submitted tomorrow.
            outcome = "submit_throttled"
            reason = ("Hệ thống submit của BRAIN đang nghẽn (HTTP 429 THROTTLED) — "
                      "lỗi hạ tầng, không phải lỗi của alpha. Lần này không tốn quota.")
            self.quota.release()
            self._event(f"       [429] submit throttled on {alpha_id} — "
                        f"no quota consumed")
        elif verdict["error"] == "rejected":
            # 403: the body has is.checks with the reason. Only
            # REGULAR_SUBMISSION (no quota) is a system error; any other
            # check means the platform has changed its policy since we
            # checked → policy drift, its own file.
            failed = verdict["failed"]
            # The failed checks of a 403 come from the BODY of the 403, not
            # from the earlier /check call: the 403 is the final verdict and
            # it is the only place that names the reason.
            check = dict(check, failed=failed)
            # The name of the check that refused the alpha is the fact the
            # reader needs: REGULAR_SUBMISSION is a missing quota, every
            # other name is a policy that changed since the check.
            self._event(f"       [403] {alpha_id} refused by check: "
                        + ("; ".join(failed) or "không rõ"))
            if _is_quota_rejection(failed):
                outcome = "no_quota"
                # The platform says there is no quota left ⇒ the local
                # counter disagrees with the platform. Stop trying, do not
                # spam 403 until the end of the run.
                self.quota.mark_platform_exhausted()
                reason = ("BRAIN từ chối submit vì hết quota submit 4/ngày phía "
                          "platform (HTTP 403 REGULAR_SUBMISSION). Lần này không tốn "
                          "quota của ta; alpha vẫn tốt, submit lại ngày mai được.")
            else:
                outcome = "policy_drift"
                reason = ("BRAIN từ chối submit (HTTP 403) dù đã pass check — chính "
                          "sách đã đổi giữa lúc check và lúc submit. Check bị FAIL: "
                          + ("; ".join(failed) or "không rõ")
                          + ". Payload không còn phù hợp tiêu chí hiện hành.")
            self.quota.release()
        else:
            outcome = "submit_error"
            reason = ("Lỗi khi gọi POST /alphas/{id}/submit: "
                      + (verdict.get("error") or "không rõ")
                      + ". Lỗi hệ thống, alpha vẫn tốt. Lần này không tốn quota.")
            self.quota.release()
        with self._lock:
            row = _save_results(metrics, item["source"], item["scope"],
                                item["expression"], check, outcome,
                                simulated_at=simulated_at, reason=reason)
        self._log(row)

    def _log(self, record):
        """Write one JSON line into the history file.

        The file is appended, each line is an alpha that was processed (or
        a failure). That way a killed run still keeps the alphas that have
        an alpha_id.

        The trace line is also written to `submit_trace.log` and printed
        through the progress bar: the outcome of every alpha, with the file
        it landed in. Without it a long run is a black box — the reader
        only sees the final CSVs, and cannot tell which branch was taken
        while the run was happening.
        """
        with self._lock:
            SUBMIT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with SUBMIT_LOG_PATH.open("a") as f:
                f.write(json.dumps(record, default=str) + "\n")
            self.records.append(record)
            line = self._outcome_line(record)
            if line:
                _trace_line(line)
        if line:
            self._write(line)

    def _outcome_line(self, record):
        """One line per alpha: its id, its sharpe, its outcome, its file.

        The order is the reading order of the report: which alpha, how good
        it was, what was decided about it, and where the decision was
        written down.
        """
        outcome = record.get("outcome")
        if outcome is None:
            # Not a verdict on an alpha: a failure of the run itself.
            error = record.get("error")
            if error:
                return f"       [ERROR] {error}"
            return None
        alpha_id = record.get("alpha_id") or "-"
        sharpe = record.get("sharpe")
        try:
            sharpe_str = "None" if sharpe is None else f"{float(sharpe):.3f}"
        except (TypeError, ValueError):
            sharpe_str = str(sharpe)
        path = OUTCOME_CSV_PATH.get(outcome)
        destination = path.name if path is not None else "?"
        source = record.get("source", "")
        source_str = f" ({source})" if source else ""
        failed = record.get("failed_checks")
        failed_str = f" failed_checks={failed}" if failed else ""
        return (f"       -> {alpha_id} sharpe={sharpe_str} outcome={outcome}"
                f"{source_str} -> {destination}{failed_str}")

    def _event(self, text):
        """Write one line of the run's events into the trace file.

        The events are the things that are NOT a verdict on an alpha but a
        fact about the platform: a 401 and the re-login that answered it, a
        429 and the wait it cost, a 403 and the check that refused the
        alpha. They are written to the same file as the verdicts, in the
        order they happened, because the order is what makes the run
        readable: a 403 that comes after the quota ran out is a different
        event from a 403 that comes before it.
        """
        _trace_line(text)
        self._write(text)

    def _session_dead_reason(self, fallback):
        """Why the session is dead, in one line.

        The two deaths are different and the reader has to know which one
        happened: a revoked token cannot be recovered at all, while a
        persona that could not be verified is a human problem — somebody
        has to confirm the biometric confirmation in the browser. The
        second one is what the platform's "Persona verification failed"
        answer means.
        """
        if getattr(self.guard, "persona_failed", False):
            return ("Persona verification failed — không xác minh được persona "
                    "nên không lấy được session mới. Run dừng: nền tảng chỉ cho "
                    "phép 25 lần đăng nhập/ngày, không thể thử lại. Cần xác nhận "
                    "persona trong trình duyệt rồi chạy lại.")
        return fallback

    def run(self, stop_event):
        """Start the slots and wait for them to finish.

        Each slot is a thread that loops: take a job from the queue, POST,
        poll, process the result, take the next job. A slot that finds no
        work waits a moment and looks again, so a payload that arrives later
        is picked up without restarting anything.
        """
        threads = [
            threading.Thread(target=self._slot_loop, args=(stop_event,), daemon=True)
            for _ in range(self.slots)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    def _slot_loop(self, stop_event):
        """The loop of one slot: take a job, do it, take the next one."""
        while True:
            if self.session_dead:
                return
            job = self._take()
            if job is None:
                if stop_event.is_set():
                    return
                time.sleep(0.05)
                continue
            kind, value = job
            try:
                if kind == "payload":
                    self._run_slot(value)
                else:
                    self._run_poll(value)
            finally:
                with self._lock:
                    self._active -= 1

    def drain(self, timeout=600):
        """Wait until every queue is empty and no slot is working.

        Returns True when the work is done, False when the timeout hit.

        A dead session ends the run by itself: the payloads that are still
        in the queue will never be processed, so waiting for the queue to
        empty would only burn the whole timeout.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.session_dead:
                return True
            with self._lock:
                idle = (
                    self._active == 0
                    and not self.queue_reverse
                    and not self.queue_normal
                    and not self.poll_queue
                )
            if idle:
                return True
            time.sleep(0.05)
        return False


def main():
    # Field descriptions contain non-cp1252 characters (e.g. U+2011), so any
    # printout of the catalog would abort on the default Windows console
    # encoding.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    # The submit pipeline runs exactly when the platform is reachable.
    effective_submit_allow = LOGIN_ALLOW
    print(f"LOGIN_ALLOW = {LOGIN_ALLOW}")
    if effective_submit_allow:
        print("Online mode: LOGIN_ALLOW=True → submit pipeline enabled")
    else:
        print("Offline mode: LOGIN_ALLOW=False → only generate expressions")

    # -- 1. The catalog of data fields --------------------------------------
    # The builder knows which fields exist in which scope and which of them
    # are worth drawing. Fetching is its job; this run only asks it to.
    builder = CatalogBuilder(
        MIN_COVERAGE, refetch_stale=LOGIN_ALLOW, max_value_score=MAX_VALUE_SCORE,
        min_value_score=MIN_VALUE_SCORE,
    )

    # -- 2. A session for the platform --------------------------------------
    # One session serves every scope: logging in per scope would burn the
    # platform's login budget (5 per minute, 25 per day) for no reason.
    #
    # Two independent reasons to reach the platform, and they are kept apart:
    # the catalog may need refetching, and the token may be close to expiry.
    # The session is obtained whenever the platform is reachable, and
    # get_session() decides on its own whether the cached token still has
    # more than RELOGIN_THRESHOLD_SECONDS left — so a run that only reads
    # /operators still gets a guaranteed token window, and a run whose
    # catalog is still fresh still re-logs in before the token dies.
    login = BrainLogin()
    data = None
    if LOGIN_ALLOW:
        s = login.get_session()
        if s is None:
            return
        data = BrainData(s, login.base_url)
    else:
        # Reporting the countdown costs no login: check_login only reads the
        # cached session, so it tells the user how much run time the current
        # token still guarantees without spending any of the 25-logins/day
        # budget.
        s = login.load_session()
        if s is not None:
            expiry = login.check_login(s)
            print(
                f"Session valid for {expiry}s "
                f"({expiry / 60:.1f} min); "
                f"re-login at {RELOGIN_THRESHOLD_SECONDS}s remaining."
            )

    # -- 3. The operator table ----------------------------------------------
    # /operators is not scope-scoped and its table changes far more slowly
    # than the field catalog, so it is cached as a single CSV: the file on
    # disk is the answer, and the platform is only asked when the file is
    # absent.
    #
    # Three cases, in this order:
    #   - the CSV exists: load it, no request, no login spent;
    #   - no CSV but a session is open: fetch it and cache it;
    #   - no CSV and no session: neither load nor fetch is possible.
    if OPERATORS_CSV_PATH.exists():
        operators = OperatorTable.load()
        print(f"Loaded {len(operators)} operators from {OPERATORS_CSV_PATH}")
    elif data is not None:
        operators = OperatorTable(data).fetch()
        print(f"Wrote {len(operators)} operators to {OPERATORS_CSV_PATH}")
    else:
        print(
            f"Error: no operator table at {OPERATORS_CSV_PATH} and LOGIN_ALLOW "
            "is False, so it cannot be fetched."
        )
        return

    # -- 4. The field catalog on disk ----------------------------------------
    # run() fetches whatever it considers a miss, and with LOGIN_ALLOW off the
    # only misses left are absent scopes. Completing that fetch would need a
    # session this branch deliberately never opened.
    if not LOGIN_ALLOW and builder.needs_download():
        print("LOGIN_ALLOW is False and the cache is incomplete; nothing fetched.")
        return

    builder.run(data)

    # Which cache expires first decides whether the next run needs a login, so
    # the countdown is reported for the soonest-to-expire scope rather than
    # all 41 — the run itself prints the one it actually samples.
    soonest = None
    for scope in builder.scopes:
        paths = builder.cache.cached(scope)
        if paths is None:
            continue
        left = builder.cache.expires_in_seconds(paths)
        if soonest is None or left < soonest[0]:
            soonest = (left, builder.cache.key(scope))
    if soonest is not None:
        left, key = soonest
        state = "expired" if left <= 0 else "expires in"
        print(
            f"Cache ({len(builder.scopes)} scopes, {CATALOG_MAX_AGE_SECONDS / 86400:.0f}d max age): "
            f"{key} {state} {abs(left):.0f}s ({abs(left) / 86400:.2f} d)"
        )

    # -- 5. The scope this run draws from ------------------------------------
    # Expression builder examples: two real MATRIX field ids from one cached
    # scope, run through every builder so the printed FASTEXPR is exactly what
    # the platform would receive. The snapshot id is printed because
    # frame_id + scope is what pins the two field ids to one catalog snapshot.
    #
    # The draw follows the shape of config/scopes.yaml: region, then the
    # (region, delay) pair, then a universe of that pair. Each step is uniform
    # over its own level, so a region with many scopes (USA 12, EUR 10) is not
    # favoured over one with a single scope.
    regions = REGION or sorted({p["region"] for p in builder.pairs})
    region = regions[IntegerSampler.sample((0, len(regions) - 1))]
    in_region = [p for p in builder.pairs if p["region"] == region]
    pair = in_region[IntegerSampler.sample((0, len(in_region) - 1))]
    universes = pair["universes"]
    scope = {
        "region": pair["region"],
        "delay": pair["delay"],
        "universe": universes[IntegerSampler.sample((0, len(universes) - 1))],
    }

    # -- 6. The builder -------------------------------------------------------
    expressions = ExpressionBuilder(
        builder, scope, THEME, OPERATOR_LIMIT, JOIN_COST, POST_WRAPPERS
    )
    print(f"\nPool in {builder.cache.key(scope)} (theme={THEME}): {expressions.pools}")
    if expressions.empty:
        print(
            f"Empty pool: {expressions.empty} — these types cannot be drawn "
            f"(min {ExpressionBuilder.MIN_POOL_SIZE})."
        )

    # -- 7. The submit pipeline -----------------------------------------------
    # Three slots run in parallel, sharing ONE session through the
    # SessionGuard. A BRAIN session lives about four hours, enough for the
    # whole run; if it dies halfway the guard re-logins EXACTLY ONCE (persona
    # included), and if the persona cannot be verified the whole run stops —
    # no spam (25 logins per day).
    #
    # Without a valid session nothing can be submitted: running with
    # LOGIN_ALLOW=False is the offline mode, it only reads the cache on disk.
    dispatcher = None
    stop_event = threading.Event()
    dispatcher_thread = None
    progress = ProgressTracker()
    if effective_submit_allow:
        if s is None:
            print("No session — simulation cannot be submitted.")
            return
        guard = SessionGuard(login, s)
        dispatcher = SubmitDispatcher(guard, progress_tracker=progress)
        progress.quota = dispatcher.quota
        dispatcher_thread = threading.Thread(
            target=dispatcher.run, args=(stop_event,), daemon=True
        )
        dispatcher_thread.start()

    # -- 8. The alphas --------------------------------------------------------
    # Each alpha is printed the moment its worker finishes it (first done,
    # first out), not in submission order and not after the whole batch.
    total_futures = len(FIELD_COUNTS) * ALPHA_COUNT
    with ProcessPoolExecutor(
        WORKERS, initializer=AlphaWorker.init_worker, initargs=(expressions, operators)
    ) as pool:
        futures = [
            pool.submit(AlphaWorker.generate, n)
            for n in FIELD_COUNTS for _ in range(ALPHA_COUNT)
        ]
        with tqdm(total=total_futures, desc="Generating", unit="alpha") as pbar:
            # The dispatcher writes its own lines through this bar, so the
            # reverse that leaves the priority queue does not tear it.
            if dispatcher is not None:
                dispatcher.pbar = pbar
            for done, future in enumerate(as_completed(futures), start=1):
                n, profile = future.result()
                # KHOAN update progress.update_simulated() ở đây — chỉ count khi POST thành công
                # (moved to _run_slot line 1290 sau khi HTTP 2xx)
                if profile is None:
                    pbar.update(1)
                    pbar.write(f"[{done}] N={n}  skipped: no field available in this scope.")
                    continue
                expression = profile["expression"]
                identical = ExpressionBuilder.replicate(profile) == expression
                pbar.update(1)
                pbar.set_description(f"Generating [{progress.get_status()}]")
                for line in _display_lines(
                    done, n, profile, expression, identical, effective_submit_allow
                ):
                    pbar.write(line)

                # The payload the platform would receive for this alpha: the
                # expression under "regular", and the settings it is measured with.
                # The readable form is what goes on the platform: it holds the same
                # expression with named sub-calls and a comment, and its expansion
                # is verified to have the original AST. Without it the raw
                # expression is submitted.
                readable = profile.get("readable_expression")
                payload = ExpressionBuilder.simulation_payload(
                    profile, readable if readable else expression,
                )

                # The same expression under `reverse`, the platform's negation: the
                # candidate to submit when the alpha's sign comes out wrong. It has
                # its own payload and its own description, because it is a
                # different alpha.
                reversed_readable = profile.get("reverse_readable_expression")
                reversed_payload = None
                if effective_submit_allow and reversed_readable:
                    reversed_payload = ExpressionBuilder.simulation_payload(
                        profile, reversed_readable,
                    )

                # The payload goes onto the queue of the dispatcher. The reverse
                # is attached right away: the dispatcher only uses it when the
                # original shows a sharpe below the threshold.
                #
                # Reactive refill: maintain at most SUBMIT_SLOTS payloads pending.
                # Wait if the queue is already full, until a slot finishes and
                # takes the next job.
                if dispatcher is not None:
                    while dispatcher.pending_count() >= dispatcher.slots:
                        time.sleep(0.05)
                    dispatcher.enqueue({
                        "payload": payload,
                        "description": profile.get("description", ""),
                        "expression": expression,
                        "scope": profile["scope"],
                        "source": "original",
                        "reverse": {
                            "payload": reversed_payload,
                            "description": profile.get("reverse_description", ""),
                            "expression": reversed_readable or expression,
                            "scope": profile["scope"],
                            "source": "reverse",
                        } if reversed_readable else None,
                    })

    # -- 9. The end of the submit pipeline ------------------------------------
    if dispatcher is not None:
        # Wait until the queues are empty and every slot is done.
        dispatcher.drain(timeout=3600)
        stop_event.set()
        dispatcher_thread.join()

        # The session died during the run: the guard has tried one re-login.
        # If that did not work either (the token was revoked, or the persona
        # could not be verified within PERSONA_TIMEOUT_SECONDS), the run
        # stops here.
        if dispatcher.session_dead:
            print(
                "Session lost during the run. The run has stopped: a re-login "
                "requires browser verification (persona), and it was already "
                "attempted once."
            )

        _print_run_summary(dispatcher, guard)


def _print_run_summary(dispatcher, guard):
    """Print what the run did: the verdicts, the quota, the session.

    The reader of a long run needs the numbers of the run in one place:
    how many alphas took which branch, how much quota was spent, whether
    the session had to be replaced, and how often the platform throttled
    the client. Every one of these is read back from the files the run
    wrote, so the summary cannot disagree with the result.
    """
    counts = Counter()
    sharpes = []
    alpha_ids = []
    for name in ("success_submit.csv", "submitable.csv",
                 "passcheck_unsubmitable.csv", "potential_submit.csv",
                 "failed_submit.csv"):
        path = RESULTS_DIR / name
        if not path.exists():
            continue
        with path.open(newline="") as f:
            for row in csv.DictReader(f):
                counts[row["outcome"]] += 1
                if row.get("alpha_id"):
                    alpha_ids.append(row["alpha_id"])
                try:
                    sharpes.append(float(row["sharpe"]))
                except (TypeError, ValueError):
                    pass

    print("\n=== run summary ===")
    print(f"  alphas processed : {sum(counts.values())}")
    for outcome, count in counts.most_common():
        print(f"    {outcome:26s} {count:4d}")
    if sharpes:
        above = sum(1 for s in sharpes if s > SUBMIT_SHARPE_THRESHOLD)
        below = sum(1 for s in sharpes if s < REVERSE_SHARPE_THRESHOLD)
        print(f"  sharpe > {SUBMIT_SHARPE_THRESHOLD} (submit-eligible) : {above}")
        print(f"  sharpe < {REVERSE_SHARPE_THRESHOLD} (wrong sign)      : {below}")
    print(f"  quota used today : {dispatcher.quota.used()}/{dispatcher.quota.daily}")
    print(f"  quota remaining  : {dispatcher.quota.remaining()}")
    print(f"  session re-logins: {guard.refresh_count} "
          f"(401 seen: {guard.count_401}, after a refresh: {guard.count_401_after_refresh})")
    print(f"  persona failed   : {getattr(guard, 'persona_failed', False)}")
    print(f"  simulations 429  : {SIM_429_COUNT} "
          f"(waited {SIM_429_WAIT_TOTAL}s)")
    print(f"  duplicate alphas : {len(alpha_ids) - len(set(alpha_ids))}")
    print(f"  trace file       : {SUBMIT_TRACE_LOG_PATH}")


if __name__ == "__main__":
    main()
