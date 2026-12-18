"""The unit of the server: nothing leaves the machine.

The unit file is written here into a temporary folder and read back.
The network is not touched.
"""

import subprocess

import pytest

import main
from Functions import constants as const


# -- the unit of the server --------------------------------------------------


def test_the_unit_runs_the_server_of_this_repo(tmp_path):
    text = main.systemd_unit_text(repo_root=tmp_path, token="tok",
                                  uv_path="/usr/bin/uv")

    assert f"WorkingDirectory={tmp_path}" in text
    assert "ExecStart=/usr/bin/uv run main.py --serve" in text


def test_the_unit_carries_the_token(tmp_path):
    text = main.systemd_unit_text(repo_root=tmp_path, token="tok")

    assert "Environment=BRAIN_TRIGGER_TOKEN=tok" in text


def test_the_unit_survives_a_reboot(tmp_path):
    text = main.systemd_unit_text(repo_root=tmp_path)

    assert "Restart=on-failure" in text
    assert "WantedBy=default.target" in text


def test_the_unit_gives_up_after_a_few_failures(tmp_path):
    """A server that cannot bind its port must not restart for ever.

    Measured 2026-12-17: with `Restart=always` and the default start
    limit (10 s), the unit of a server whose port was taken restarted
    every 10 s and reached a counter of 3491.
    """
    text = main.systemd_unit_text(repo_root=tmp_path)

    assert "StartLimitIntervalSec=300" in text
    assert "StartLimitBurst=5" in text


def test_the_unit_lets_the_run_write_only_where_it_writes(tmp_path):
    """`ProtectSystem=strict` makes the whole disk read-only.

    The two folders the run writes to — the results tree and the state of
    the login — are the only writable ones. Without them the run would
    crash on its first CSV.
    """
    text = main.systemd_unit_text(repo_root=tmp_path)

    assert "ProtectSystem=strict" in text
    assert f"ReadWritePaths={const.RESULTS_ROOT} {const.STATE_DIR}" in text


def test_the_unit_hardens_the_service(tmp_path):
    text = main.systemd_unit_text(repo_root=tmp_path)

    assert "NoNewPrivileges=true" in text
    assert "PrivateTmp=true" in text


def test_the_unit_is_written_to_the_user_unit_directory(tmp_path):
    path = main.install_service(unit_dir=tmp_path, token="tok")

    assert path == tmp_path / "brain-trigger.service"
    assert "BRAIN_TRIGGER_TOKEN=tok" in path.read_text()


def test_the_unit_is_readable_by_the_user_only(tmp_path):
    """The unit holds the token of the server in clear."""
    path = main.install_service(unit_dir=tmp_path, token="tok")

    assert path.stat().st_mode & 0o077 == 0


def test_the_unit_watches_the_mailbox_when_it_is_asked_to(tmp_path):
    text = main.systemd_unit_text(repo_root=tmp_path, mail=True)

    assert "main.py --serve --mail" in text


def test_the_unit_puts_the_directory_of_uv_into_the_path(tmp_path):
    """The PATH of systemd has no ~/.local/bin, so `uv` is not found.

    The server itself starts by the absolute path of ExecStart, but the
    run it spawns has children of its own, and every one of them inherits
    the PATH of the unit. A child spawned BY NAME would die with "No such
    file or directory".
    """
    text = main.systemd_unit_text(repo_root=tmp_path, uv_path="/home/u/.local/bin/uv")

    assert "Environment=PATH=/home/u/.local/bin:" in text


def test_the_unit_does_not_watch_the_mailbox_by_default(tmp_path):
    text = main.systemd_unit_text(repo_root=tmp_path)

    assert "main.py --serve\n" in text


def test_the_unit_is_valid_for_systemd(tmp_path):
    """`systemd-analyze verify` says what systemd thinks of the unit."""
    import shutil

    if shutil.which("systemd-analyze") is None:
        pytest.skip("systemd-analyze is not on this machine")
    path = main.install_service(unit_dir=tmp_path, token="tok")

    result = subprocess.run(
        ["systemd-analyze", "verify", str(path)],
        capture_output=True, text=True,
    )

    assert result.returncode == 0, result.stderr
