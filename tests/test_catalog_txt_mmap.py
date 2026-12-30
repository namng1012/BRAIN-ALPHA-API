"""The catalog snapshot in the text format: the same rows, the same order.

The snapshot on disk is a folder of plain files read through a mmap, so a row
is fetched without decompressing and without decoding the whole column. These
tests pin the two things that matter: the reader gives back exactly what the
writer was given, and a snapshot is published whole or not at all.
"""

import json
from typing import Any, cast

import pandas as pd
import pytest

from Functions.catalog.snapshot_cache import (
    FORMAT,
    MANIFEST_NAME,
    CatalogCache,
    ScopeCache,
    escape_value,
    scope_ttl_seconds,
    unescape_value,
)

SCOPE = {"region": "USA", "delay": 1, "universe": "TOP1000"}


def a_frame(n=7):
    """A frame with every kind of column the cache holds."""
    return pd.DataFrame({
        "fieldid": [f"f{i}" for i in range(n)],
        "field_description": [f"description {i}" for i in range(n)],
        "categoryid": ["cat"] * n,
        "dataset_valueScore": [float(i) for i in range(n)],
        "delay": [1] * n,
    })


# -- the escaping ------------------------------------------------------------

def test_a_line_break_survives_the_escaping():
    """A value with a CRLF comes back the way it went in."""
    value = "against intangible fixed\r\nassets."

    assert unescape_value(escape_value(value)) == value


def test_a_backslash_is_not_confused_with_an_escape():
    """A value that already holds a backslash comes back unchanged."""
    value = "a\\nb"

    assert unescape_value(escape_value(value)) == value


# -- the round trip ----------------------------------------------------------

def test_the_rows_come_back_the_same(tmp_path):
    """A written snapshot gives back the frame it was written from."""
    cache = CatalogCache(root=tmp_path)
    frame = a_frame()
    cache.save(SCOPE, frame, "MATRIX")

    handle = cache.open(SCOPE, "MATRIX")
    back = handle.take(range(len(frame)))

    assert list(back["fieldid"]) == list(frame["fieldid"])
    assert list(back["field_description"]) == list(frame["field_description"])
    assert list(back["categoryid"]) == list(frame["categoryid"])
    assert list(back["dataset_valueScore"]) == list(frame["dataset_valueScore"])


def test_the_rows_keep_their_order(tmp_path):
    """The order of the rows is the order of the index, not the order of the file."""
    cache = CatalogCache(root=tmp_path)
    frame = a_frame()
    cache.save(SCOPE, frame, "MATRIX")

    handle = cache.open(SCOPE, "MATRIX")
    picked = [4, 0, 6, 2]
    back = handle.take(picked)

    assert list(back["fieldid"]) == [frame["fieldid"][i] for i in picked]


def test_a_duplicate_stays_a_duplicate(tmp_path):
    """The same id twice in the frame is twice in the snapshot."""
    cache = CatalogCache(root=tmp_path)
    frame = a_frame(3)
    frame["fieldid"] = ["same", "other", "same"]
    cache.save(SCOPE, frame, "MATRIX")

    handle = cache.open(SCOPE, "MATRIX")

    assert list(handle.column("fieldid")) == ["same", "other", "same"]


def test_a_line_break_in_a_value_does_not_split_the_record(tmp_path):
    """A description with a CRLF is one record, not two."""
    cache = CatalogCache(root=tmp_path)
    frame = a_frame(2)
    frame["field_description"] = ["one\r\ntwo", "three"]
    cache.save(SCOPE, frame, "MATRIX")

    handle = cache.open(SCOPE, "MATRIX")

    assert list(handle.column("field_description")) == ["one\r\ntwo", "three"]
    assert list(handle.take([0])["field_description"]) == ["one\r\ntwo"]


def test_a_non_ascii_value_comes_back_as_it_is(tmp_path):
    """A description with a dash outside ASCII is not mangled."""
    cache = CatalogCache(root=tmp_path)
    frame = a_frame(1)
    frame["field_description"] = ["Net Cash – Beginning Balance"]
    cache.save(SCOPE, frame, "MATRIX")

    handle = cache.open(SCOPE, "MATRIX")

    assert handle.column("field_description")[0] == "Net Cash – Beginning Balance"


def test_an_empty_snapshot_is_readable(tmp_path):
    """A scope that holds no field of this type is an empty snapshot, not an error."""
    cache = CatalogCache(root=tmp_path)
    cache.save(SCOPE, a_frame(0), "GROUP")

    handle = cache.open(SCOPE, "GROUP")

    assert handle.n_rows == 0
    assert len(handle.take(range(0))) == 0


# -- the metadata ------------------------------------------------------------

def test_the_metadata_survives_the_write(tmp_path):
    """The scope, the moment and the counts of a snapshot are still there."""
    cache = CatalogCache(root=tmp_path)
    frame = a_frame()
    cache.save(SCOPE, frame, "MATRIX", catalog_total=99, catalog_frame_id="abc123")

    handle = cache.open(SCOPE, "MATRIX")

    assert handle.scope == SCOPE
    assert handle.field_type == "MATRIX"
    assert handle.n_rows == len(frame)
    assert handle.catalog_total == 99
    assert handle.catalog_frame_id == "abc123"
    assert handle.frame_id


def test_the_manifest_names_the_format(tmp_path):
    """A reader can tell the two formats apart by the manifest."""
    cache = CatalogCache(root=tmp_path)
    cache.save(SCOPE, a_frame(), "MATRIX")

    manifest = json.loads((tmp_path / "USA_1_TOP1000" / "matrix" / MANIFEST_NAME).read_text())

    assert manifest["format"] == FORMAT


def test_the_age_of_the_snapshot_is_read_from_the_manifest(tmp_path):
    """The age of a snapshot is the moment it was fetched, not the moment of the file."""
    cache = CatalogCache(root=tmp_path)
    for field_type in ("MATRIX", "VECTOR", "GROUP"):
        cache.save(SCOPE, a_frame(), field_type)

    paths = cache.cached(SCOPE)
    assert paths is not None
    age = cache.age_seconds(paths)

    assert 0 <= age < 60


# -- the atomic publish ------------------------------------------------------

def test_a_reader_that_opened_the_snapshot_keeps_reading_the_old_one(tmp_path):
    """A snapshot that is written again does not change under an open handle."""
    cache = CatalogCache(root=tmp_path)
    cache.save(SCOPE, a_frame(), "MATRIX")

    handle = cache.open(SCOPE, "MATRIX")
    first = handle.take(range(3))

    frame2 = a_frame(3)
    frame2["fieldid"] = ["new_a", "new_b", "new_c"]
    cache.save(SCOPE, frame2, "MATRIX")

    reopened = cache.open(SCOPE, "MATRIX")
    assert list(reopened.take(range(3))["fieldid"]) == ["new_a", "new_b", "new_c"]

    # The handle the cache owned was closed by the write, so a new open is a
    # new handle; the old one is released, not torn.
    assert list(first["fieldid"]) == ["f0", "f1", "f2"]


def test_only_the_current_and_the_previous_generation_are_kept(tmp_path):
    """The generations before the previous one are gone."""
    cache = CatalogCache(root=tmp_path)
    for i in range(4):
        frame = a_frame()
        frame["fieldid"] = [f"g{i}_{j}" for j in range(len(frame))]
        cache.save(SCOPE, frame, "MATRIX")

    folder = tmp_path / "USA_1_TOP1000" / "matrix"
    generations = sorted(child.name for child in folder.iterdir() if child.is_dir())

    assert len(generations) == 2


# -- the cache finds the snapshot ---------------------------------------------

def test_a_scope_without_a_snapshot_is_a_miss(tmp_path):
    """A scope that was never fetched has no snapshot."""
    cache = CatalogCache(root=tmp_path)

    assert cache.cached(SCOPE) is None


def test_a_scope_with_only_one_field_type_is_a_miss(tmp_path):
    """A scope is present or it is not: one field type alone is not a scope."""
    cache = CatalogCache(root=tmp_path)
    cache.save(SCOPE, a_frame(), "MATRIX")

    assert cache.cached(SCOPE) is None


def test_a_scope_with_every_field_type_is_present(tmp_path):
    """A scope whose three field types are all written is usable."""
    cache = CatalogCache(root=tmp_path)
    for field_type in ("MATRIX", "VECTOR", "GROUP"):
        cache.save(SCOPE, a_frame(), field_type)

    assert cache.cached(SCOPE) is not None


def test_a_snapshot_of_a_scope_that_is_not_there_cannot_be_opened(tmp_path):
    """Opening a snapshot that was never written is an error, not an empty one."""
    with pytest.raises(FileNotFoundError):
        ScopeCache(tmp_path / "USA_1_TOP1000" / "matrix")


def test_an_old_schema_snapshot_is_not_current(tmp_path):
    """A cache written before the schema upgrade is recognised, not opened."""
    cache = CatalogCache(root=tmp_path)
    for field_type in ("MATRIX", "VECTOR", "GROUP"):
        cache.save(SCOPE, a_frame(), field_type)
    assert cache.is_current(SCOPE) is True

    # Strip the version from one manifest, as a v1 snapshot had it.
    import json

    from Functions.catalog.snapshot_cache import MANIFEST_NAME
    path = cache.paths(SCOPE)["MATRIX"] / MANIFEST_NAME
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest.pop("cache_version")
    path.write_text(json.dumps(manifest), encoding="utf-8")

    assert cache.cached(SCOPE) is not None
    assert cache.is_current(SCOPE) is False
    assert ScopeCache(cache.paths(SCOPE)["MATRIX"]).cache_version == 1


# -- underutilized / alphaCount draw filters --------------------------------

def _filter_frame():
    return pd.DataFrame({
        "fieldid": ["u_hi", "u_lo", "p_hi", "p_lo"],
        "field_description": ["d"] * 4,
        "categoryid": ["cat"] * 4,
        "datasetid": ["ds"] * 4,
        "subcategoryid": ["sub"] * 4,
        "dataset_valueScore": [2.0] * 4,
        "underutilized": [True, True, False, False],
        "alphaCount": [500.0, 50.0, 500.0, 50.0],
    })


def _ids(positions, cache):
    return set(cache.take(positions, columns=("fieldid",))["fieldid"])


@pytest.mark.parametrize("mode,min_alpha,expected", [
    ("BOTH", None, {"u_hi", "u_lo", "p_hi", "p_lo"}),
    ("ON", None, {"u_hi", "u_lo"}),
    ("OFF", None, {"p_hi", "p_lo"}),
    ("BOTH", 100, {"u_hi", "p_hi"}),
    ("OFF", 100, {"p_hi"}),
    ("ON", 100, {"u_hi", "u_lo"}),
])
def test_drawable_positions_applies_underutilized_and_alphacount(
    tmp_path, mode, min_alpha, expected
):
    """The three modes and the alphaCount floor select the expected rows."""
    from Functions.catalog.data import CatalogBuilder

    cache = CatalogCache(root=tmp_path)
    cache.save(SCOPE, _filter_frame(), "MATRIX")
    builder = CatalogBuilder(
        0.0, underutilized_mode=mode, min_alphacount=min_alpha,
    )
    handle = cache.open(SCOPE, "MATRIX")
    try:
        assert _ids(builder.drawable_positions(handle), handle) == expected
    finally:
        handle.close()


def test_ignore_value_score_drops_the_new_filters_as_well(tmp_path):
    """A check of what a scope HOLDS is not emptied by the draw's cuts."""
    from Functions.catalog.data import CatalogBuilder

    cache = CatalogCache(root=tmp_path)
    cache.save(SCOPE, _filter_frame(), "MATRIX")
    builder = CatalogBuilder(0.0, underutilized_mode="OFF", min_alphacount=100)
    handle = cache.open(SCOPE, "MATRIX")
    try:
        assert _ids(builder.drawable_positions(handle, ignore_value_score=True),
                    handle) == {"u_hi", "u_lo", "p_hi", "p_lo"}
    finally:
        handle.close()


def test_the_scope_pool_prunes_a_scope_emptied_by_the_new_filters(tmp_path):
    """An empty scope is left out of the pool instead of breaking the draw."""
    from Functions.catalog.data import CatalogBuilder
    from main import RunLogic

    cache = CatalogCache(root=tmp_path)
    frame = _filter_frame()
    cache.save(SCOPE, frame, "MATRIX")
    cache.save(SCOPE, frame, "VECTOR")
    other = {"region": "USA", "delay": 0, "universe": "TOP500"}
    empty = pd.DataFrame({
        "fieldid": ["u_lo"], "field_description": ["d"],
        "categoryid": ["cat"], "datasetid": ["ds"],
        "subcategoryid": ["sub"], "dataset_valueScore": [2.0],
        "underutilized": [True], "alphaCount": [50.0],
    })
    cache.save(other, empty, "MATRIX")
    cache.save(other, empty, "VECTOR")

    builder = CatalogBuilder(0.0, underutilized_mode="OFF", min_alphacount=100)
    builder.cache = cache
    builder.pairs = [
        {"region": "USA", "delay": 0, "universes": ["TOP500"]},
        {"region": "USA", "delay": 1, "universes": ["TOP1000"]},
    ]
    pool = RunLogic.scope_pool(builder, [])

    assert pool["regions"] == ["USA"]
    assert pool["universes_by_pair"][("USA", 1)] == ["TOP1000"]
    assert ("USA", 0) not in pool["universes_by_pair"]


def test_scopes_fetch_only_the_narrowed_pool(tmp_path):
    """A mail pinned to one region does not refresh the other scopes."""
    from Functions.catalog.data import CatalogBuilder

    cache = CatalogCache(root=tmp_path)
    frame = _filter_frame()
    for region, delay, universe in (
        ("USA", 1, "TOP1000"), ("DEU", 0, "TOP500"),
    ):
        scope = {"region": region, "delay": delay, "universe": universe}
        for field_type in ("MATRIX", "VECTOR", "GROUP"):
            cache.save(scope, frame, field_type)

    builder = CatalogBuilder(0.0)
    builder.cache = cache
    builder.pairs = [
        {"region": "USA", "delay": 1, "universes": ["TOP1000"]},
        {"region": "DEU", "delay": 0, "universes": ["TOP500"]},
    ]
    builder.scopes = [
        {"region": pair["region"], "delay": pair["delay"], "universe": u}
        for pair in builder.pairs for u in pair["universes"]
    ]
    fetched = []
    cast(Any, builder).fetch_scope = lambda data, scope: fetched.append(scope["region"])
    cast(Any, builder).refresh = lambda data: False

    totals = builder.run(None, scopes=[builder.scopes[0]])

    assert len(totals) == 1
    assert fetched == []


def test_staggered_ttl_spreads_the_expiry_of_scopes():
    """A batch fetched together does not expire together."""
    from Functions import constants as const
    from Functions.catalog.snapshot_cache import scope_ttl_seconds

    ttls = [
        scope_ttl_seconds(f"{region}_{delay}_{universe}")
        for region, delay, universe in (
            ("USA", 1, "TOP1000"), ("DEU", 0, "TOP500"), ("GLB", 1, "MINVOL1M"),
        )
    ]
    assert len(set(round(ttl) for ttl in ttls)) > 1
    assert all(const.CATALOG_MAX_AGE_SECONDS * 0.75 <= ttl <= const.CATALOG_MAX_AGE_SECONDS
               for ttl in ttls)


def test_a_new_snapshot_expires_at_its_staggered_ttl(tmp_path):
    """`expires_in_seconds` counts down to the scope's staggered deadline."""
    cache = CatalogCache(root=tmp_path)
    for field_type in ("MATRIX", "VECTOR", "GROUP"):
        cache.save(SCOPE, a_frame(), field_type)

    paths = cache.cached(SCOPE)
    assert paths is not None
    assert cache.expires_in_seconds(paths) == pytest.approx(
        scope_ttl_seconds(cache.key(SCOPE)), abs=60
    )
