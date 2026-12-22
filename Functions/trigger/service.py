"""systemd: the server survives a reboot.

The unit of the server is written as a string and installed by
`main.py --install-service`, so the unit and the code that serves it
live in the same place and cannot drift apart.
"""

import os
import shutil
from pathlib import Path

from Functions import constants as const
from Functions.trigger.server import DEFAULT_SERVER_PORT, SERVER_PORT_ENV, TRIGGER_TOKEN_ENV

SYSTEMD_UNIT = """[Unit]
Description=BRAIN run trigger (uv run main.py --serve)
After=network-online.target
Wants=network-online.target
# A server that keeps failing is retried, but not for ever: five starts
# inside five minutes and systemd gives up. Without this bound the unit of
# a server that cannot bind its port (another instance is already on it)
# restarted every 10 s for hours (measured 2026-12-17: counter 3491).
StartLimitIntervalSec=300
StartLimitBurst=5

[Service]
Type=simple
WorkingDirectory={repo}
ExecStart={uv} run main.py --serve{mail}
# on-failure, not always: a stopped server was stopped on purpose, and a
# restart of it would be the opposite of what the operator asked for.
Restart=on-failure
# A restart brings the watcher back, but only if the server is enabled at
# boot: `WantedBy=default.target` plus linger (`install_autostart.sh
# --linger`) is what makes the mailbox be watched after a reboot.
RestartSec=10
Environment=BRAIN_NOTIFY=1
# The port the server binds. The scripts that probe /health read the same
# variable, so a machine whose port is taken can be moved without editing
# the scripts.
Environment={port_env}={port}
# The stdout of the service is a pipe, and Python buffers a pipe in
# blocks of 8 KB. A diagnostic line ("[mail] trigger refused: ...") then
# sits in the buffer for hours, and `journalctl` shows a service that
# looks silent (measured 2026-12-07).
Environment=PYTHONUNBUFFERED=1
Environment={token_env}={token}
# The PATH of systemd has no ~/.local/bin, so a child process that is
# spawned BY NAME (`uv`) dies with "No such file or directory". The run
# itself is started by the absolute path of ExecStart, but it spawns
# workers of its own, and every one of them inherits this PATH. The
# directory of uv is put back, so a lookup by name works.
Environment=PATH={uv_dir}:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
# The repo is read-only to the service: the two folders the run writes to
# are the only writable ones. Without this the run would crash on its
# first CSV.
ProtectSystem=strict
ReadWritePaths={results} {state}
PrivateTmp=true
NoNewPrivileges=true

[Install]
WantedBy=default.target
"""


class SystemdService:
    """The unit file of the server, and its installation."""

    @staticmethod
    def unit_text(repo_root=None, token=None, uv_path=None, mail=False,
                  port=None):
        """The text of the unit file of the server.

        The paths are absolute: systemd does not run the unit from the
        repository, so a relative path would be resolved against `/`.

        `uv_path` is the absolute path of `uv`, and its DIRECTORY is put
        into the PATH of the unit: the PATH of systemd has no
        `~/.local/bin`, so a child process spawned BY NAME would die with
        "No such file or directory".

        `port` is the port the server binds; `BRAIN_SERVER_PORT` when it is
        not given. It is written into the unit so the service and the
        scripts that probe `/health` read the same value.
        """
        repo_root = Path(repo_root) if repo_root is not None else const.REPO_ROOT
        token = token if token is not None else os.environ.get(TRIGGER_TOKEN_ENV, "")
        uv_path = uv_path if uv_path is not None else shutil.which("uv") or "uv"
        uv_dir = str(Path(uv_path).parent)
        if port is None:
            port = os.environ.get(SERVER_PORT_ENV) or DEFAULT_SERVER_PORT
        return SYSTEMD_UNIT.format(
            repo=repo_root,
            uv=uv_path,
            uv_dir=uv_dir,
            mail=" --mail" if mail else "",
            token_env=TRIGGER_TOKEN_ENV,
            token=token,
            port_env=SERVER_PORT_ENV,
            port=port,
            results=const.RESULTS_ROOT,
            state=const.STATE_DIR,
        )

    @staticmethod
    def install(unit_dir=None, token=None, mail=False):
        """Write the unit file and enable it. The path of the unit is returned."""
        unit_dir = Path(unit_dir) if unit_dir is not None else (
            Path.home() / ".config" / "systemd" / "user")
        unit_dir.mkdir(parents=True, exist_ok=True)
        path = unit_dir / "brain-trigger.service"
        path.write_text(SystemdService.unit_text(token=token, mail=mail), encoding="utf-8")
        # The unit holds the token of the server in clear: only the user may
        # read it.
        path.chmod(0o600)
        return path
