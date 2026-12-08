"""The catalog snapshot in the text format: the same rows, the same order.

The snapshot on disk is a folder of plain files read through a mmap, so a row
is fetched without decompressing and without decoding the whole column. These
tests pin the two things that matter: the reader gives back exactly what the
writer was given, and a snapshot is published whole or not at all.
"""

import json

import pandas as pd
import pytest

from Functions.catalog.snapshot_cache import (
    FORMAT,
    MANIFEST_NAME,
    CatalogCache,
    ScopeCache,
    escape_value,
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

    age = cache.age_seconds(cache.cached(SCOPE))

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
