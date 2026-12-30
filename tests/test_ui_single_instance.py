"""Regression tests for single-instance UI launch and headless test mode."""

import os
import signal
import subprocess
import sys
import time
from typing import Any, cast

import alpha_engine_ui


def test_existing_ui_owner_detects_live_lock_holder():
    code = """
import os, time
import alpha_engine_ui as m
fd = m.acquire_ui_lock()
open(m.ui_lock_path(), 'w').write(str(os.getpid()))
print('READY', flush=True)
time.sleep(30)
"""
    proc = subprocess.Popen([sys.executable, '-c', code], start_new_session=True)
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if alpha_engine_ui.existing_ui_owner() == proc.pid:
                break
            time.sleep(0.1)
        assert alpha_engine_ui.existing_ui_owner() == proc.pid
        env = os.environ.copy()
        env.pop('PYTEST_CURRENT_TEST', None)
        result = subprocess.run([sys.executable, '-c', 'import alpha_engine_ui as m; m.main()'],
                                capture_output=True, text=True, timeout=10, env=env)
        assert result.returncode == 0
        assert 'already running' in result.stderr
    finally:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=5)
    assert alpha_engine_ui.existing_ui_owner() is None


def test_pytest_mode_uses_headless_server_without_native_window():
    calls = []

    def fake_run(**kwargs):
        calls.append(kwargs)

    original = alpha_engine_ui.ui.run
    cast(Any, alpha_engine_ui.ui).run = fake_run
    try:
        alpha_engine_ui.main()
    finally:
        cast(Any, alpha_engine_ui.ui).run = original
    assert len(calls) == 1
    assert calls[0]['native'] is False
    assert calls[0]['show'] is False
    assert calls[0]['port'] == alpha_engine_ui.UI_PORT
