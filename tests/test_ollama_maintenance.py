"""The legacy-store verification of scripts/ollama_maintenance.sh.

A legitimate Ollama model store holds relative symlinks (manifests-v2 points
into blobs), so the check must resolve them instead of refusing every link.
These tests run the real script functions against small fixture stores.
"""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ollama_maintenance.sh"

# The script sources start_server.sh; the fixture drives only the store checks.
# `sudo` is a pass-through here: the fixture stores belong to the test user.
# The script sets LEGACY/DEST itself, so the arguments are captured first.
DRIVER = r"""
set -uo pipefail
sudo() { "$@"; }
legacy_arg=$LEGACY dest_arg=$DEST
source "$SCRIPT" || exit 1
LEGACY=$legacy_arg
DEST=$dest_arg
verify_legacy_copy
"""


def make_store(root, files, links):
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifests").mkdir(exist_ok=True)
    (root / "blobs").mkdir(exist_ok=True)
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    for name, target in links.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(target)


def run(tmp_path, legacy, dest):
    script = tmp_path / "driver.sh"
    script.write_text(DRIVER)
    return subprocess.run(
        ["bash", str(script)],
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path),
             "SCRIPT": str(SCRIPT), "LEGACY": str(legacy), "DEST": str(dest)},
        capture_output=True, text=True,
    )


# The two stores are on one filesystem under pytest, so the layout check of
# the production script (root vs /home) would always fail. It is exercised
# here through a copy of the function with that one check replaced.
LAYOUT_DRIVER = r"""
set -uo pipefail
sudo() { "$@"; }
legacy_arg=$LEGACY dest_arg=$DEST
source "$SCRIPT" || exit 1
LEGACY=$legacy_arg
DEST=$dest_arg
stat() {
    local p=${*: -1}
    case $p in
        "$LEGACY"|"$LEGACY"/*|/) echo 0 ;;
        "$DEST"|"$DEST"/*|/home) echo 1 ;;
        *) command stat "$@" ;;
    esac
}
findmnt() { :; }
verify_legacy_copy
"""


def run_without_layout(tmp_path, legacy, dest):
    script = tmp_path / "driver-layout.sh"
    script.write_text(LAYOUT_DRIVER)
    return subprocess.run(
        ["bash", str(script)],
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path),
             "SCRIPT": str(SCRIPT), "LEGACY": str(legacy), "DEST": str(dest)},
        capture_output=True, text=True,
    )


def base_stores(tmp_path):
    legacy = tmp_path / "root" / "models"
    dest = tmp_path / "home" / "ollama-models"
    files = {"blobs/sha256-aaa": "blob-a", "manifests/hf.co/x/y": "manifest-y"}
    links = {"manifests-v2/hf.co/x/y": "../../../blobs/sha256-aaa"}
    make_store(legacy, files, links)
    make_store(dest, files, links)
    return legacy, dest


def test_valid_symlinks_are_accepted(tmp_path):
    """Relative links into the store's own blobs are legitimate."""
    legacy, dest = base_stores(tmp_path)
    result = run_without_layout(tmp_path, legacy, dest)
    assert result.returncode == 0, result.stderr
    assert "every legacy file matches" in result.stdout


def test_broken_symlink_is_rejected(tmp_path):
    legacy, dest = base_stores(tmp_path)
    (legacy / "manifests-v2/hf.co/x/y").unlink()
    (legacy / "manifests-v2/hf.co/x/y").symlink_to("../../../blobs/missing")
    result = run_without_layout(tmp_path, legacy, dest)
    assert result.returncode == 1
    assert "broken symbolic link" in result.stderr


def test_symlink_leaving_the_store_is_rejected(tmp_path):
    legacy, dest = base_stores(tmp_path)
    outside = tmp_path / "outside"
    outside.write_text("not a model file")
    (legacy / "manifests-v2/hf.co/x/y").unlink()
    (legacy / "manifests-v2/hf.co/x/y").symlink_to(outside)
    result = run_without_layout(tmp_path, legacy, dest)
    assert result.returncode == 1
    assert "leaves the legacy store" in result.stderr


def test_symlink_to_a_special_file_is_rejected(tmp_path):
    legacy, dest = base_stores(tmp_path)
    (legacy / "manifests-v2/hf.co/x/y").unlink()
    (legacy / "manifests-v2/hf.co/x/y").symlink_to("/dev/null")
    result = run_without_layout(tmp_path, legacy, dest)
    assert result.returncode == 1
    assert "not a regular file" in result.stderr


def test_regular_file_mismatch_is_rejected(tmp_path):
    legacy, dest = base_stores(tmp_path)
    (dest / "blobs/sha256-aaa").write_text("different content")
    result = run_without_layout(tmp_path, legacy, dest)
    assert result.returncode == 1
    assert "old and new model files differ" in result.stderr


def test_destination_link_pointing_back_at_legacy_is_rejected(tmp_path):
    """The new store must not depend on anything inside the old one."""
    legacy, dest = base_stores(tmp_path)
    (dest / "manifests-v2/hf.co/x/y").unlink()
    (dest / "manifests-v2/hf.co/x/y").symlink_to(legacy / "blobs/sha256-aaa")
    result = run_without_layout(tmp_path, legacy, dest)
    assert result.returncode == 1
    assert "new store depends on the legacy store" in result.stderr


def test_layout_check_still_rejects_stores_on_one_filesystem(tmp_path):
    """In production, a store not on root or not on /home is refused."""
    legacy, dest = base_stores(tmp_path)
    result = run(tmp_path, legacy, dest)
    assert result.returncode == 1
    assert "unexpected filesystem layout" in result.stderr


def test_repeated_run_makes_no_change(tmp_path):
    """A second verification of the same stores is clean (idempotent)."""
    legacy, dest = base_stores(tmp_path)
    first = run_without_layout(tmp_path, legacy, dest)
    second = run_without_layout(tmp_path, legacy, dest)
    assert (first.returncode, second.returncode) == (0, 0), second.stderr
