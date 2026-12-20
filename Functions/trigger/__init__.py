"""The trigger: what asks the server for a run.

Three things live here, and they are the three ways a run is asked for:

- `RunTrigger` (process.py): the child run itself — the lock file, the
  process group, the stop;
- `MailTrigger` (mail_trigger.py): the mailbox that carries the order;
- `TriggerServer` (server.py) and `SystemdService` (service.py): the
  server that waits, and the unit that keeps it alive;
- `TriggerKnobs` (knobs.py): the values a trigger may change.
"""

from Functions.trigger.knobs import (
    KNOB_ALIASES,
    MAIL_KNOBS,
    MAX_ALPHA_COUNT,
    MAX_FIELD_COUNT_BY_MODE,
    MAX_WORKERS,
    MODE_ALIASES,
    MODE_REGULAR,
    MODE_THEME,
    MODE_THEME_REGULAR,
    MODES,
    RUN_OVERRIDES_ENV,
    TriggerKnobs,
    canonical_knob,
    canonical_mode,
)
from Functions.trigger.mail_trigger import (
    MAIL_POLL_SECONDS,
    MAIL_SCAN_LIMIT,
    REPORT_PHRASES,
    STOP_PHRASES,
    STOP_SEARCH_SUBJECTS,
    TRIGGER_STOP_SUBJECT,
    TRIGGER_SUBJECT,
    VERIFY_PHRASES,
    MailTrigger,
)
from Functions.trigger.process import (
    LOG_TAIL_LINES,
    MAIL_THREAD_ENV,
    RunTrigger,
    default_lock_path,
)
from Functions.trigger.server import TRIGGER_TOKEN_ENV, TriggerServer
from Functions.trigger.service import SystemdService

__all__ = [
    "KNOB_ALIASES",
    "LOG_TAIL_LINES",
    "MAIL_KNOBS",
    "MAIL_POLL_SECONDS",
    "MAIL_SCAN_LIMIT",
    "MAIL_THREAD_ENV",
    "MAX_ALPHA_COUNT",
    "MAX_FIELD_COUNT_BY_MODE",
    "MAX_WORKERS",
    "MODES",
    "MODE_ALIASES",
    "MODE_REGULAR",
    "MODE_THEME",
    "MODE_THEME_REGULAR",
    "RUN_OVERRIDES_ENV",
    "REPORT_PHRASES",
    "STOP_PHRASES",
    "STOP_SEARCH_SUBJECTS",
    "TRIGGER_STOP_SUBJECT",
    "TRIGGER_SUBJECT",
    "TRIGGER_TOKEN_ENV",
    "VERIFY_PHRASES",
    "MailTrigger",
    "RunTrigger",
    "SystemdService",
    "TriggerKnobs",
    "TriggerServer",
    "canonical_knob",
    "canonical_mode",
    "default_lock_path",
]
