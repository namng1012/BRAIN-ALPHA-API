"""The summary of a run, by mail.

The mail carries no persona link: the link is only useful while the
persona is waiting, and this mail is about a run that is over.

The attachments are the files of the run: the `session_` file of every
branch (the alphas of the run) and the `total_` file of the same branch
(the alphas of the day). A branch the run never took has no file to
attach.
"""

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
        lines.append(f"Alphas của run: {len(rows)}")
        lines.append(f"Session re-logins: {getattr(self.guard, 'refresh_count', 0)}")
        lines.append(f"401 gặp: {getattr(self.guard, 'count_401', 0)}")
        lines.append(f"Persona failed: {getattr(self.guard, 'persona_failed', False)}")
        lines.append(f"Login hôm nay: {notify.counter.used()}/{notify.counter.limit}")
        if notify.run_state.reason:
            lines.append(f"Lý do dừng: {notify.run_state.reason}")
        notify.mailer.send_summary(lines, attachments=attachments)
