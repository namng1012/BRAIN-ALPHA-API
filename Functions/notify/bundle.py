"""The bundle of the notify feature: the pieces a run holds on to."""

import os

from Functions.notify.login import BudgetedSessionGuard, LoginTracker
from Functions.notify.mailer import Mailer
from Functions.notify.state import LoginCounter, RunState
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


def build_notify(config, login, mailer_class=Mailer):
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
    mailer = mailer_class(
        recipient=os.environ.get("NOTIFY_EMAIL"),
        sender=os.environ.get("SMTP_USER"),
    )
    mailer.start()

    def stats():
        """What the mail says about the run: the numbers, never the model's."""
        session = tracker.session
        expiry = tracker.check_login(session) if session is not None else 0
        return {
            "expiry": expiry,
            "logins_used": counter.used(),
            "login_limit": counter.limit,
        }

    watcher = PersonaWatcher(
        tracker.persona_url_path, mailer,
        interval=config["PERSONA_POLL_INTERVAL"], stats=stats, tracker=tracker,
    )
    watchdog = SessionWatchdog(
        tracker, run_state=run_state,
        interval=config["WATCHDOG_INTERVAL"],
        cooldown=config["PROACTIVE_REFRESH_COOLDOWN"],
        max_failures=config["PROACTIVE_MAX_FAILURES"],
    )
    watcher.start()
    watchdog.start()
    return NotifyBundle(run_state, tracker, counter, mailer, watcher, watchdog)
