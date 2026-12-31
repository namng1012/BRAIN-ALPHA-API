"""The evolve ledger: the record every alpha leaves behind.

One JSON line per alpha, appended to the file of its month. The line holds
the fields the alpha read and the measurement the platform gave it, so the
mechanism can learn from it without asking the platform again.

Three rules the module keeps, because breaking any of them breaks the
mechanism in a way that is hard to see:

- **The ledger holds RAW metrics, not scores.** The reward is computed when
  the ledger is read, so changing the normalisation does not invalidate the
  file — it only means the file is read differently.
- **Only the parent process writes.** The workers of the pool draw the
  fields; they never touch the file.
- **One line per alpha.** The line is written once, under the lock of the
  dispatcher, so two slots never interleave a line.
"""

import json
import os
from datetime import datetime

from Functions import constants as const


def _monthly_ledger_path(prefix, now=None):
    """The file of the month `now` for the given ledger prefix."""
    stamp = now if now is not None else datetime.now(const.TZ)
    name = f"{prefix}_{stamp.astimezone(const.TZ):%Y-%m}.jsonl"
    return const.EVOLVE_DIR / name


def ledger_path(now=None):
    """The file the ledger of the month `now` belongs to.

    `now` is a datetime; None means the moment of the call. The month is the
    UTC+7 month — the timezone every timestamp of the project is written in.
    """
    return _monthly_ledger_path(const.EVOLVE_LEDGER_PREFIX, now)


def operators_ledger_path(now=None):
    """The file the operator-chain ledger of the month `now` belongs to."""
    return _monthly_ledger_path(const.OPERATORS_LEDGER_PREFIX, now)


def ensure_ledger_dir():
    """Create the folder of the ledger if it is not there.

    A project that was moved to another machine has no `Evolve/` folder, and
    that is not an error: the folder is created on the first write, so the
    very first run of the new machine starts an empty ledger instead of
    failing.
    """
    const.EVOLVE_DIR.mkdir(parents=True, exist_ok=True)


def ensure_operators_ledger():
    """Create the operator-chain ledger for this month on cold start.

    Checked with `os.path.exists` so its first line is appended to a file
    that is already on disk, never to a half-open path.
    """
    ensure_ledger_dir()
    path = operators_ledger_path()
    if not os.path.exists(path):
        path.touch()
    return path


def append_operators_ledger_row(row, now=None):
    """Append one line to the operator-chain ledger, fsynced like the field one."""
    ensure_ledger_dir()
    path = operators_ledger_path(now)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, default=str) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return path


def append_ledger_row(row, now=None):
    """Append one line to the ledger, and make sure it reached the disk.

    The line is flushed and fsynced, because the ledger is the record of a
    run that may be killed at any moment: a line that sits in a buffer is a
    line the mechanism never learns from.
    """
    ensure_ledger_dir()
    path = ledger_path(now)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, default=str) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return path
