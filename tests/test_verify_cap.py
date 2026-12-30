"""The verify cap: one run (one mail thread) spends at most two asks.

The server is the side that reads the mails, so it is the side that counts:
`RunTrigger.verify` refuses the third ask of a thread, and the count is reset
when a new run starts. Nothing here touches the network.
"""

import os

from Functions import constants as const
from Functions.trigger import process
from Functions.trigger.process import RunTrigger


class FakeProcess:
    pid = 4242
    returncode: int | None = None

    def poll(self):
        return None

    def wait(self, timeout=None):
        return None


def _trigger(tmp_path, monkeypatch, count_file):
    monkeypatch.setattr(process, "VERIFY_COUNT_FILE", count_file)
    monkeypatch.setattr(process, "LoginCounter",
                        lambda: type("C", (), {"remaining": lambda self: 5})())
    monkeypatch.setattr(os, "kill", lambda pid, sig: None)
    monkeypatch.setattr(os, "getpgid", lambda pid: 4242)
    trigger = RunTrigger(log_path=tmp_path / "run.log",
                         lock_path=tmp_path / "run.lock")
    trigger._process = FakeProcess()
    return trigger


def test_a_thread_spends_at_most_two_verify_asks(tmp_path, monkeypatch):
    trigger = _trigger(tmp_path, monkeypatch, tmp_path / "verify_asks.json")

    assert trigger.verify() is True
    assert trigger.verify() is True
    assert trigger.verify() is False
    assert const.MAX_VERIFY_ASKS == 2


def test_the_cap_belongs_to_the_thread_and_a_new_run_resets_it(tmp_path, monkeypatch):
    count_file = tmp_path / "verify_asks.json"
    trigger = _trigger(tmp_path, monkeypatch, count_file)
    assert trigger.verify() is True
    assert trigger.verify() is True
    assert trigger.verify() is False

    # A new run removes the file: the next thread starts with its two asks.
    count_file.unlink(missing_ok=True)
    assert trigger.verify() is True
