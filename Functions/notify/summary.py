"""The summary of a run, by mail.

The mail carries no persona link: the link is only useful while the
persona is waiting, and this mail is about a run that is over.

The attachments are the files of the run: the `session_` file of every
branch (the alphas of the run) and the `total_` file of the same branch
(the alphas of the day). A branch the run never took has no file to
attach.
"""

from Functions.notify.mail_thread import clear_mail_thread
from Functions.notify.session_report import SessionReport


class RunSummary:
    """The summary of one run: the numbers and the alphas of this run."""

    def __init__(self, notify, dispatcher, guard, session_start):
        self.notify = notify
        self.dispatcher = dispatcher
        self.guard = guard
        self.session_start = session_start

    def mail(self):
        """Mail the summary of the run to the operator."""
        notify = self.notify
        lines = []
        report = SessionReport(self.session_start)
        rows = report.rows()
        attachments = list(report.attachments().items())
        lines.append(f"Alphas of the run: {len(rows)}")
        # The alphas the run SKIPPED, and why. A skipped alpha is not an
        # error — the scope simply could not serve the field count — but a
        # run that skipped every alpha says "Alphas của run: 0" and stops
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
        notify.mailer.send_summary(lines, attachments=attachments)
        # The conversation of the run is over: the thread is forgotten, so
        # the next run starts its own thread instead of answering the
        # conversation of the run that is finished.
        clear_mail_thread()
