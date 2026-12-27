"""The summary of a run, by mail.

The mail carries no persona link: the link is only useful while the
persona is waiting, and this mail is about a run that is over.

The attachments are the files of the run: the `session_` file of every
branch (the alphas of the run) and the `total_` file of the same branch
(the alphas of the day). A branch the run never took has no file to
attach.
        """

import time

from Functions.notify.mail_thread import (
    clear_mail_thread,
    close_thread,
    read_mail_thread,
)
from Functions.notify.session_report import SessionReport

SUMMARY_SEND_ATTEMPTS = 3
# The pause between two attempts, doubled after each failure. The three
# attempts used to run back to back, inside the same few seconds: a mail
# server that is briefly saturated answered none of them (measured
# 2026-12-22: three "Timed out waiting for server response" in a row).
SUMMARY_RETRY_PAUSE_SECONDS = 15


class RunSummary:
    """The summary of one run: the numbers and the alphas of this run."""

    def __init__(self, notify, dispatcher, guard, session_start):
        self.notify = notify
        self.dispatcher = dispatcher
        self.guard = guard
        self.session_start = session_start

    def mail(self):
        """Mail the summary of the run to the operator, retrying SMTP failures.

        A failed send leaves the conversation in place: a later attempt has
        to reply in the thread of the run that actually produced the summary.
        The thread is forgotten only after the server takes the mail.
        The attempts are spaced out (15 s, then 30 s): a server that is
        briefly saturated has time to recover between two of them.
        """
        notify = self.notify
        lines = []
        report = SessionReport(self.session_start)
        rows = report.rows()
        attachments = list(report.attachments().items())
        lines.append(f"Alphas of the run: {len(rows)}")
        # The alphas the run SKIPPED, and why. A skipped alpha is not an
        # error — the scope simply could not serve the field count — but a
        # run that skipped every alpha says "Run alphas: 0" and stops
        # there, and the operator cannot tell a run that was stopped from
        # a run that had nothing to draw from. The reasons are counted by
        # the reason itself, so the same scope is not counted twice.
        skips = notify.run_state.skips
        if skips:
            lines.append(f"Alphas skipped: {sum(skips.values())}")
            for reason, count in sorted(skips.items(), key=lambda item: -item[1]):
                lines.append(f"    {count:4d}  {reason}")
        lines.append(f"Session re-logins: {getattr(self.guard, 'refresh_count', 0)}")
        lines.append(f"401 seen: {getattr(self.guard, 'count_401', 0)}")
        lines.append(f"Persona failed: {getattr(self.guard, 'persona_failed', False)}")
        lines.append(f"Logins today: {notify.counter.used()}/{notify.counter.limit}")
        if notify.run_state.reason:
            lines.append(f"Stop reason: {notify.run_state.reason}")
        for attempt in range(1, SUMMARY_SEND_ATTEMPTS + 1):
            if notify.mailer.send_summary(lines, attachments=attachments):
                # The conversation is over: its thread is closed before it is
                # forgotten, so a reply in it is not read as a fresh mail.
                thread = read_mail_thread()
                if thread.get("in_reply_to"):
                    close_thread(thread["in_reply_to"], (thread.get("chain") or "").split())
                clear_mail_thread()
                return
            print(f"[notify] summary send failed (attempt {attempt}/{SUMMARY_SEND_ATTEMPTS})")
            if attempt < SUMMARY_SEND_ATTEMPTS:
                time.sleep(SUMMARY_RETRY_PAUSE_SECONDS * 2 ** (attempt - 1))
