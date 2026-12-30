"""The bundle of the notify feature: the pieces a run holds on to."""

import json
import os
from collections.abc import Callable
from typing import Any

from Functions.notify.login_budget import BudgetedSessionGuard, LoginCounter, LoginTracker
from Functions.notify.mail_thread import (
    MAIL_THREAD_ENV,
    append_thread_chain,
    read_mail_thread,
)
from Functions.notify.mailer import Mailer
from Functions.notify.run_state import RunState
from Functions.notify.watchers import PersonaWatcher, SessionWatchdog


class NotifyBundle:
    """Everything the notify feature adds to a run."""

    def __init__(self, run_state, tracker, counter, mailer, watcher, watchdog):
        self.run_state = run_state
        self.tracker = tracker
        self.counter = counter
        self.mailer = mailer
        self.watcher = watcher
        self.watchdog = watchdog

    def guard_for(self, session):
        """The guard of the run."""
        return BudgetedSessionGuard(self.tracker, session, run_state=self.run_state)

    def stop(self):
        """Stop the threads of the feature. Safe to call twice."""
        self.watcher.stop()
        self.watchdog.stop()
        self.watcher.join(timeout=5)
        self.watchdog.join(timeout=5)
        self.mailer.stop()


def build_notify(config, login, mailer_class: Callable[..., Any] = Mailer) -> NotifyBundle | None:
    """Assemble the notify feature, or None when it is switched off.

    The switch is the environment variable BRAIN_NOTIFY=1, read from
    os.environ and NOT from .env: the .env of a machine must not be able
    to turn the feature on, because a test that calls main() would then
    send real mails. `config["NOTIFY_ENABLED"]` overrides the environment
    when it is True or False.

    `mailer_class` is the seam the tests use: the caller passes the class
    it wants, so replacing the mailer in the caller is enough.

    When the feature is off nothing is built: no thread, no file, no
    connection to the mail server. The run behaves exactly as it did
    before the feature existed.
    """
    enabled = config.get("NOTIFY_ENABLED")
    if enabled is None:
        enabled = os.environ.get("BRAIN_NOTIFY") == "1"
    if not enabled:
        return None

    run_state = RunState()
    counter = LoginCounter(limit=config["LOGIN_DAILY_LIMIT"])
    tracker = LoginTracker(
        login, counter, run_state,
        max_persona_attempts=config["MAX_PERSONA_ATTEMPTS"],
    )

    from dotenv import load_dotenv
    load_dotenv()
    # The recipient is the mailbox of the account the run sends FROM, unless
    # `NOTIFY_EMAIL` says otherwise. The default matters: the persona link
    # has to come back to the operator, and the mailbox the operator reads
    # is the one the trigger mail goes to — the one of `SMTP_USER`. A
    # `NOTIFY_EMAIL` that points somewhere else sends the link to a second
    # inbox the operator has to open as well.
    sender = os.environ.get("SMTP_USER")
    # The thread of the conversation. When the run was started by a mail,
    # the mails of the run are replies to that mail, so the operator reads
    # one conversation instead of a dozen stray mails. When the run was
    # started by `POST /run`, there is no thread and the mails go out as
    # new mails, exactly as before.
    #
    # The thread arrives in the ENVIRONMENT, not only in the file of the
    # state folder: the run is a child process, and the file can be gone
    # by the time the run reads it. The file stays as the fallback for a
    # run that was started some other way.
    thread = {}
    raw = os.environ.get(MAIL_THREAD_ENV)
    if raw:
        try:
            thread = json.loads(raw)
        except ValueError:
            thread = {}
    if not thread:
        thread = read_mail_thread()
    mailer = mailer_class(
        recipient=os.environ.get("NOTIFY_EMAIL") or sender,
        sender=sender,
        in_reply_to=thread.get("in_reply_to"),
        references=thread.get("references"),
        thread_subject=thread.get("subject"),
        run_label=thread.get("label"),
        chain_callback=lambda message_id: append_thread_chain(message_id),
    )
    mailer.start()

    def stats():
        """What the mail says about the run: the numbers, never the model's."""
        session = tracker.session
        return {
            "expiry": tracker.check_login(session) if session is not None else 0,
            # The first persona mail goes out while the login is still
            # waiting for the confirmation, so there is no session yet.
            # The mail must not show a countdown of zero in that case.
            "has_session": session is not None,
            "logins_used": counter.used(),
            "login_limit": counter.limit,
        }

    watcher = PersonaWatcher(
        tracker.persona_url_path, mailer,
        interval=config["PERSONA_POLL_INTERVAL"], stats=stats, tracker=tracker,
    )
    watchdog = SessionWatchdog(
        tracker, run_state=run_state,
        interval=config["SESSION_RENEW_POLL_SECONDS"],
    )
    watcher.start()
    watchdog.start()
    return NotifyBundle(run_state, tracker, counter, mailer, watcher, watchdog)
