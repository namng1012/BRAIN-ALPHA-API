"""systemd: the server survives a reboot.

The unit of the server is written as a string and installed by
`main.py --install-service`, so the unit and the code that serves it
live in the same place and cannot drift apart.
"""

import os
import shutil
from pathlib import Path

from Functions import constants as const
from Functions.trigger.server import TRIGGER_TOKEN_ENV

SYSTEMD_UNIT = """[Unit]
Description=BRAIN run trigger (uv run main.py --serve)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory={repo}
ExecStart={uv} run main.py --serve{mail}
Restart=always
RestartSec=10
Environment=BRAIN_NOTIFY=1
Environment={token_env}={token}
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
    def unit_text(repo_root=None, token=None, uv_path=None, mail=False):
        """The text of the unit file of the server.

        The paths are absolute: systemd does not run the unit from the
        repository, so a relative path would be resolved against `/`.
        """
        repo_root = Path(repo_root) if repo_root is not None else const.REPO_ROOT
        token = token if token is not None else os.environ.get(TRIGGER_TOKEN_ENV, "")
        uv_path = uv_path if uv_path is not None else shutil.which("uv") or "uv"
        return SYSTEMD_UNIT.format(
            repo=repo_root,
            uv=uv_path,
            mail=" --mail" if mail else "",
            token_env=TRIGGER_TOKEN_ENV,
            token=token,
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
