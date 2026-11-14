"""The daily submission quota: four successful submissions per day."""

import threading
from datetime import datetime, timedelta
from pathlib import Path

from Functions import constants as const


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
        self.path = Path(path) if path is not None else const.SUBMIT_QUOTA_LOG_PATH
        self.daily = daily if daily is not None else const.SUBMIT_DAILY_QUOTA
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
            hour=const.SUBMIT_QUOTA_HOUR_UTC7, minute=0, second=0, microsecond=0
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
            try:
                stamp = datetime.fromisoformat(line.strip())
            except ValueError:
                # A line cut in half by a killed run cannot be read as a
                # timestamp, so it cannot be counted either. It is skipped
                # rather than allowed to break the counter of every later
                # run: the quota must not become unreadable because one
                # write was interrupted.
                continue
            if stamp >= start:
                count += 1
        return count

    def reserve(self):
        """Hold a slot for a submission in flight. False when there is none left.

        The slot is held in RAM only, the file is not written yet — whether
        that submission succeeds is still unknown. `commit()` has to be
        called on success and `release()` on failure, otherwise a slot leaks.
        """
        now = datetime.now(const.TZ)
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
        now = datetime.now(const.TZ)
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

    def remaining(self):
        """Quota slots left today (the in-flight ones already counted out)."""
        now = datetime.now(const.TZ)
        with self._lock:
            return max(0, self.daily - self._used_in_window(now) - self._inflight)

    def used(self):
        """Quota slots consumed today, across every run of this day.

        The file is the source of truth: a run of yesterday's leftovers
        still counts, so the number shown to the user is the number the
        platform will see.
        """
        now = datetime.now(const.TZ)
        with self._lock:
            return min(self.daily, self._used_in_window(now) + self._inflight)
