"""The catalog cache keeps its archives open, and the answers it keeps.

Two things changed in the catalog layer, and both of them are about doing the
same work less often:

  - `CatalogCache.open` hands out the SAME handle for a (scope, field type),
    so a column decoded for one draw is still decoded for the next one, and
    `close()` on the handle does not throw that away;
  - the three level lookups keep their answers, so a draw that asks the same
    question twice does not read the archive twice.

Both must not move a single field id: the answers have to be exactly what a
cold read gives. The tests below pin that.
"""

import pytest

from Functions.catalog.data import CatalogBuilder
from Functions.catalog.snapshot_cache import CatalogCache, ScopeCache


@pytest.fixture(scope="module")
def builder():
    """The catalog builder over the cache of the machine."""
    return CatalogBuilder(min_coverage=0.0, refetch_stale=False)


@pytest.fixture(scope="module")
def scope(builder):
    """One scope the cache holds."""
    return builder.scopes[0]


# -- the archive is kept open ------------------------------------------------

def test_the_same_archive_is_handed_out_twice(builder, scope):
    """`open` gives the same handle, so the decoded column survives."""
    cache = builder.cache

    first = cache.open(scope, "MATRIX")
    second = cache.open(scope, "MATRIX")

    assert first is second


def test_the_decoded_column_is_read_once(builder, scope):
    """The second read of a column is the memo, not another decompression."""
    cache = builder.cache
    handle = cache.open(scope, "MATRIX")

    first = handle.column("categoryid")
    second = handle.column("categoryid")

    assert first is second


def test_the_handles_are_bounded(builder):
    """The cache holds a bounded number of archives, not all of them."""
    cache = builder.cache

    for scope in builder.scopes:
        for field_type in ("MATRIX", "VECTOR", "GROUP"):
            try:
                cache.open(scope, field_type)
            except Exception:
                continue

    assert len(cache._open) <= cache._max_open


def test_an_evicted_archive_is_read_again_correctly(builder, scope):
    """An evicted archive is reopened, and still gives the same rows."""
    cache = builder.cache
    handle = cache.open(scope, "MATRIX")
    expected = handle.take(range(3), columns=["fieldid"])

    cache._max_open = 1
    for other in builder.scopes:
        try:
            cache.open(other, "MATRIX")
        except Exception:
            continue

    reopened = cache.open(scope, "MATRIX")
    assert list(reopened.take(range(3), columns=["fieldid"])["fieldid"]) == list(
        expected["fieldid"]
    )


def test_a_rewritten_archive_is_not_served_from_the_open_handle(builder, scope, tmp_path):
    """A snapshot written again replaces the open handle: the file changed."""
    cache = CatalogCache(root=tmp_path)
    frame = builder.sample_field_ids(
        scope["region"], scope["delay"], scope["universe"], "MATRIX", 3, seed=7,
    )
    frame = frame.copy()
    frame["fieldid"] = ["replaced_a", "replaced_b", "replaced_c"]
    cache.save(scope, frame, "MATRIX")

    handle = cache.open(scope, "MATRIX")
    assert list(handle.take(range(3), columns=["fieldid"])["fieldid"]) == [
        "replaced_a", "replaced_b", "replaced_c",
    ]

    frame2 = frame.copy()
    frame2["fieldid"] = ["again_a", "again_b", "again_c"]
    cache.save(scope, frame2, "MATRIX")

    reopened = cache.open(scope, "MATRIX")
    assert list(reopened.take(range(3), columns=["fieldid"])["fieldid"]) == [
        "again_a", "again_b", "again_c",
    ]


def test_the_cache_can_be_pickled(builder, scope):
    """The builder is sent to the workers, so the cache travels with it."""
    import pickle

    cache = builder.cache
    cache.open(scope, "MATRIX")

    revived = pickle.loads(pickle.dumps(cache))

    assert revived.root == cache.root
    assert revived._open == {}


# -- the answers are kept ----------------------------------------------------

def test_the_kept_answer_is_the_answer_of_a_cold_read(builder, scope):
    """A kept answer is exactly what the archive gives."""
    scope_key = builder.cache.key(scope)
    key = ("categories", scope_key, "MATRIX", (), ())

    builder._level_cache.pop(key, None)
    cold = builder.categories_of(scope, "MATRIX")
    kept = builder.categories_of(scope, "MATRIX")

    assert kept == cold
    assert key in builder._level_cache


def test_a_kept_answer_is_not_shared_with_another_scope(builder):
    """The answers are per scope: two scopes do not share one."""
    first, second = builder.scopes[0], builder.scopes[1]
    builder._level_cache.clear()

    answer_first = builder.categories_of(first, "MATRIX")
    answer_second = builder.categories_of(second, "MATRIX")

    assert answer_first == builder.categories_of(first, "MATRIX")
    assert answer_second == builder.categories_of(second, "MATRIX")


def test_the_exclusion_is_part_of_the_answer(builder, scope):
    """The excluded field ids change the answer, so they are part of the key."""
    builder._level_cache.clear()

    handle = builder.cache.open(scope, "MATRIX")
    positions = builder.drawable_positions(handle)
    excluded = str(handle.column("fieldid")[positions[0]])

    without = builder.datasets_of(scope, "MATRIX")
    with_exclusion = builder.datasets_of(scope, "MATRIX", exclude={excluded})

    assert with_exclusion != without
    assert with_exclusion == builder.datasets_of(scope, "MATRIX", exclude={excluded})


def test_the_kept_answers_are_bounded(builder):
    """The kept answers are the run's memory, so they are bounded."""
    builder._level_cache.clear()

    for scope in builder.scopes:
        for field_type in ("MATRIX", "VECTOR", "GROUP"):
            builder.categories_of(scope, field_type)
            builder.datasets_of(scope, field_type)
            builder.subcategories_of(scope, field_type)

    assert len(builder._level_cache) <= 512


# -- the draw is unchanged ----------------------------------------------------

def test_the_drawn_field_is_the_same_with_and_without_the_kept_answers(builder):
    """The kept answers do not move the draw: the same seed, the same ids."""
    scope = builder.scopes[0]

    builder._level_cache.clear()
    cold = builder.sample_field_ids(
        scope["region"], scope["delay"], scope["universe"], "MATRIX", 5, seed=11,
    )
    builder.categories_of(scope, "MATRIX")
    builder.datasets_of(scope, "MATRIX")
    builder.subcategories_of(scope, "MATRIX")
    warm = builder.sample_field_ids(
        scope["region"], scope["delay"], scope["universe"], "MATRIX", 5, seed=11,
    )

    assert list(warm["fieldid"]) == list(cold["fieldid"])


def test_the_columns_come_back_as_the_archive_holds_them(builder, scope):
    """A row read through the open handle is the row of the archive."""
    handle = builder.cache.open(scope, "MATRIX")
    positions = builder.drawable_positions(handle)

    frame = handle.take(positions[:5], columns=["fieldid", "categoryid"])

    assert len(frame) == 5
    assert frame["categoryid"].tolist() == handle.column("categoryid")[
        positions[:5]
    ].tolist()


def test_the_scope_cache_still_reads_a_file_of_its_own(builder, scope, tmp_path):
    """A handle nobody owns still works, and `release` closes it for good."""
    frame = builder.sample_field_ids(
        scope["region"], scope["delay"], scope["universe"], "MATRIX", 3, seed=3,
    )
    path = CatalogCache(root=tmp_path).save(scope, frame, "MATRIX")

    handle = ScopeCache(path)
    assert len(handle.take(range(3), columns=["fieldid"])) == 3
    handle.release()
