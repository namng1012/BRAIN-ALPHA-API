"""The scope snapshot, and the refresh that keeps it honest.

`config/scopes.yaml` is a snapshot of the scopes the platform accepts. A run
that draws a scope the platform has retired builds an alpha that is rejected
by POST /simulations with a 400, so the snapshot is refreshed from the
platform before the catalog is fetched.

These tests cover the two halves of that: the refresh rewrites the file when
the platform has moved on, and it leaves it alone when it has not.
"""

import shutil

import pytest
import yaml

from Functions import constants as const
from Functions.catalog.data import (
    CatalogBuilder,
    refresh_scopes_file,
    scopes_yaml_text,
)

# The scope tree the fake platform publishes: two regions, one of them with
# two delays, and the universes of each.
SETTINGS = {
    "instrumentType": {"EQUITY": [{"value": "EQUITY", "label": "EQUITY"}]},
    "region": {"EQUITY": [
        {"value": "USA", "label": "USA"},
        {"value": "GLB", "label": "GLB"},
    ]},
    "delay": {"EQUITY": {"region": {
        "USA": [{"value": 0, "label": "0"}, {"value": 1, "label": "1"}],
        "GLB": [{"value": 1, "label": "1"}],
    }}},
    "universe": {"EQUITY": {"region": {
        "USA": [{"value": "TOP3000", "label": "TOP3000"}],
        "GLB": [{"value": "MINVOL1M", "label": "MINVOL1M"}],
    }}},
}


class FakePlatform:
    """The part of the platform a scope refresh reads."""

    def __init__(self, settings=None):
        self.settings_data = settings or SETTINGS
        self.calls = 0

    def settings(self):
        self.calls += 1
        return self.settings_data


def _write_scopes(path, regions=(("USA", 0, ["TOP3000"]),)):
    """Write a scope snapshot the builder can read."""
    pairs = [
        {"region": region, "delay": delay, "universes": list(universes)}
        for region, delay, universes in regions
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"scopes": pairs}), encoding="utf-8")
    return path


# -- the rendering -------------------------------------------------------


def test_the_rendered_snapshot_lists_every_scope_the_platform_accepts():
    """The tree of the platform becomes one entry per (region, delay)."""
    text = scopes_yaml_text(FakePlatform(), "2026-11-24T00:00:00Z")

    scopes = yaml.safe_load(text)["scopes"]
    assert [(s["region"], s["delay"], s["universes"]) for s in scopes] == [
        ("GLB", 1, ["MINVOL1M"]),
        ("USA", 0, ["TOP3000"]),
        ("USA", 1, ["TOP3000"]),
    ]


def test_the_rendered_snapshot_counts_what_it_lists():
    """The counts block lets a reader check the file against itself."""
    text = scopes_yaml_text(FakePlatform(), "2026-11-24T00:00:00Z")

    counts = yaml.safe_load(text)["counts"]
    assert counts == {
        "regions": 2,
        "delays": 2,
        "universe_names": 2,
        "region_delay_pairs": 3,
        "valid_scope_combinations": 3,
    }


def test_the_all_region_is_left_out():
    """`ALL` is a size partition of the platform, not a market."""
    settings = {k: (v if k != "region" else
                    {"EQUITY": [{"value": "ALL", "label": "ALL"}]})
                for k, v in SETTINGS.items()}

    text = scopes_yaml_text(FakePlatform(settings), "2026-11-24T00:00:00Z")

    scopes = yaml.safe_load(text)["scopes"]
    assert [s["region"] for s in scopes] == []
    assert text.count("region: ALL") == 0


def test_the_same_platform_state_renders_to_the_same_text():
    """Two renders of one state are identical, so a diff means a change."""
    first = scopes_yaml_text(FakePlatform(), "2026-11-24T00:00:00Z")
    second = scopes_yaml_text(FakePlatform(), "2026-11-24T00:00:00Z")

    assert first == second


# -- the refresh ---------------------------------------------------------


def test_the_refresh_rewrites_a_snapshot_the_platform_disagrees_with(tmp_path):
    """A retired region is gone from the file after the refresh."""
    path = _write_scopes(tmp_path / "scopes.yaml",
                         regions=(("USA", 0, ["TOP3000"]), ("TWN", 1, ["TOP100"])))

    changed = refresh_scopes_file(FakePlatform(), path, "2026-11-24T00:00:00Z")

    assert changed is True
    regions = {p["region"] for p in yaml.safe_load(path.read_text())["scopes"]}
    assert "TWN" not in regions
    assert regions == {"USA", "GLB"}


def test_the_refresh_leaves_a_matching_snapshot_alone(tmp_path):
    """A snapshot that already agrees is not rewritten: a file that changes
    on every run is a file nobody can read a diff of."""
    path = _write_scopes(tmp_path / "scopes.yaml",
                         regions=(("USA", 0, ["TOP3000"]),))
    platform = FakePlatform()
    text = scopes_yaml_text(platform, "2026-11-24T00:00:00Z")
    path.write_text(text, encoding="utf-8")
    before = path.read_text()

    changed = refresh_scopes_file(platform, path, "2026-11-25T00:00:00Z")

    assert changed is False
    assert path.read_text() == before


def test_the_refresh_keeps_the_timestamp_of_the_fetch_that_changed_it(tmp_path):
    """The timestamp says when the scopes last changed, not when the file was
    last looked at — so a run that finds nothing to change leaves it alone."""
    path = _write_scopes(tmp_path / "scopes.yaml",
                         regions=(("USA", 0, ["TOP3000"]), ("GLB", 1, ["MINVOL1M"])))
    platform = FakePlatform()
    path.write_text(scopes_yaml_text(platform, "2026-11-24T00:00:00Z"),
                    encoding="utf-8")

    changed = refresh_scopes_file(platform, path, "2026-11-25T00:00:00Z")

    assert changed is False
    assert "Fetched: 2026-11-24T00:00:00Z" in path.read_text()


def test_the_refresh_reads_the_platform_once(tmp_path):
    """One read-only request, no login."""
    path = _write_scopes(tmp_path / "scopes.yaml")
    platform = FakePlatform()

    refresh_scopes_file(platform, path, "2026-11-24T00:00:00Z")

    assert platform.calls == 1


# -- the builder ---------------------------------------------------------


def test_the_builder_draws_from_the_snapshot_it_read(tmp_path):
    """The builder's scope set is the file's."""
    path = _write_scopes(tmp_path / "scopes.yaml",
                         regions=(("USA", 0, ["TOP3000"]),))

    builder = CatalogBuilder(0.7, scopes_path=path)

    assert builder.scopes == [
        {"region": "USA", "delay": 0, "universe": "TOP3000"},
    ]


def test_an_offline_run_leaves_the_snapshot_alone(tmp_path):
    """Without a session there is nothing to ask, so nothing is refreshed."""
    path = _write_scopes(tmp_path / "scopes.yaml")
    before = path.read_text()
    builder = CatalogBuilder(0.7, scopes_path=path)

    changed = builder.refresh(None)

    assert changed is False
    assert path.read_text() == before


def test_the_builder_reads_the_snapshot_again_after_a_refresh(tmp_path):
    """The run draws from the scopes the platform has now, not from the ones
    the file held when the builder was made."""
    path = _write_scopes(tmp_path / "scopes.yaml",
                         regions=(("USA", 0, ["TOP3000"]), ("TWN", 1, ["TOP100"])))
    builder = CatalogBuilder(0.7, scopes_path=path)

    changed = builder.refresh(FakePlatform())

    assert changed is True
    regions = {s["region"] for s in builder.scopes}
    assert "TWN" not in regions
    assert regions == {"USA", "GLB"}


# -- the project's own snapshot -------------------------------------------


def test_the_project_snapshot_matches_the_platform():
    """The file in the repo is the one the platform publishes.

    A snapshot that has drifted is the bug this refresh exists to prevent,
    so the file is checked against the live platform — a read-only request
    that needs no login. The test is skipped when there is no session: the
    check is worth doing, but not worth failing a suite over.
    """
    from Functions.auth.login import BrainLogin

    try:
        login = BrainLogin()
        session = login.load_session()
    except Exception:
        pytest.skip("no session to check the platform against")
    if session is None:
        pytest.skip("no session to check the platform against")

    from Functions.catalog.data import BrainData

    data = BrainData(session, login.base_url)
    live = {(c["region"], c["delay"], c["universe"])
            for c in data.combinations() if c["region"] != "ALL"}
    file_scopes = {
        (p["region"], p["delay"], u)
        for p in yaml.safe_load(const.SCOPES_PATH.read_text())["scopes"]
        for u in p["universes"]
    }

    assert file_scopes == live
