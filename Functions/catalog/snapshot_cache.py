"""Local columnar cache of the BRAIN catalog: one snapshot per (scope, field type).

Each scope gets its own folder named after the three varying scope parts
(region / delay / universe), holding one snapshot per field type. The folder
boundary is what keeps scopes apart: the same field type is re-fetched whenever
the scope changes, and a flat cache directory would mix snapshots of different
scopes together.

A snapshot is a folder of plain files, read through a read-only mmap. Every
string column is a UTF-8 file with one record per line, next to an index of
byte offsets; every numeric column is a raw array of its own dtype. A row is
therefore fetched without decompressing and without decoding the whole column,
and the file stays where it is on disk instead of being copied into RAM.

Two properties the text format has to keep. The order of the rows and the
order of the records inside a column are the same, because the draw picks rows
by position and a position has to mean the same field in every column. And a
value that contains a line break is stored escaped (`\\n`, `\\r`), so a record
is always one line — 366 of the field descriptions carry a CRLF.

A snapshot is published atomically: the data of a new generation is renamed
into place first, and the manifest that names the generation is replaced
last. A reader therefore sees either the old snapshot or the new one, never
half of each.

The snapshot also carries what a run needs to be reproducible against it: the
scope it was fetched for, the fetch timestamp, and the frame id (content hash
of the field ids), which pins the catalog snapshot the cache holds.

Two levels, split by what each one owns. `CatalogCache` is the folder level: it
knows where a scope's snapshots live, whether they are there, how old they are,
and how to write one. `ScopeCache` is the snapshot level: it opens one of them
and hands back rows by position. `frame_id` stays a plain function — it is a
pure content hash with no cache state behind it.
"""

import hashlib
import json
import mmap
import os
import shutil
from collections import OrderedDict
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from Functions import constants as const

# The name of the manifest that names the generation a snapshot holds.
MANIFEST_NAME = "meta.json"

# The format the writer writes.
FORMAT = "txt-mmap-v1"

# The cache schema version. Version 2 adds the `underutilized` flag to the
# archive; snapshots written before it are recognised by the missing version
# and refetched once instead of being used without the flag.
CACHE_VERSION = 2

# A stable hash of the scope key spreads the 41 scopes fetched in one batch
# across the last quarter of the catalog cadence, so they age out gradually
# instead of stalling the next run with a full download.
TTL_STAGGER_FRACTION = 0.25


def scope_ttl_seconds(key: str) -> float:
    """Per-scope cache lifetime, spread over the last quarter of the cadence."""
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    fraction = int.from_bytes(digest[:4], "big") / 0xFFFFFFFF
    return const.CATALOG_MAX_AGE_SECONDS * (1 - TTL_STAGGER_FRACTION * (1 - fraction))


# The escaping of the values that cannot sit on a line of their own. A
# backslash is escaped first, so the escape of a line break cannot be
# confused with a backslash that was already in the value.
_ESCAPED = {"\\": "\\\\", "\n": "\\n", "\r": "\\r", "\x00": "\\0"}
_UNESCAPED = {"\\": "\\", "n": "\n", "r": "\r", "0": "\x00"}


def escape_value(value: str) -> str:
    """Escape the line breaks of one value, so it fits on a line of its own."""
    return "".join(_ESCAPED.get(ch, ch) for ch in value)


def unescape_value(value: str) -> str:
    """Undo `escape_value`."""
    out = []
    i = 0
    while i < len(value):
        ch = value[i]
        if ch == "\\" and i + 1 < len(value):
            out.append(_UNESCAPED[value[i + 1]])
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def frame_id(field_ids) -> str:
    """Content hash of the field id set, so a run can name its catalog snapshot."""
    return hashlib.sha256("\n".join(sorted(str(i) for i in field_ids)).encode()).hexdigest()[:8]


class CatalogCache:
    """The folder level of the cache: where a scope's snapshots live and how they age.

    One instance owns one cache root, so the root is threaded through a single
    object instead of a `cache_dir` argument repeated on every call. `ScopeCache`
    reads a single snapshot; this class is everything above that — locating the
    snapshots, deciding whether a scope is usable, and writing new ones.
    """

    def __init__(self, root: Path | None = None):
        self.root = const.CACHE_DIR if root is None else root
        # The snapshots this instance has open, keyed by (scope key, field type).
        # A draw reads the same snapshot twenty-five times over, and every read
        # of a whole column decodes it again. Holding the snapshot open makes
        # the second read free: the decoded column stays in the handle's own
        # memo.
        #
        # The handles are the cache's own memory, so they are bounded: the
        # least recently used snapshot is closed when the bound is reached.
        # The bound is a memory decision, not a correctness one — closing a
        # snapshot only costs the next read of it.
        self._open: OrderedDict[tuple[str, str], ScopeCache] = OrderedDict()
        self._max_open = const.CATALOG_MAX_OPEN_ARCHIVES

    def __getstate__(self):
        """The state that may be pickled: the root and the bound, not the handles.

        The builder is sent to the workers of the pool, so the cache travels
        with it. An open snapshot holds a file handle, which cannot be
        pickled — the worker opens its own.
        """
        return {"root": self.root, "_max_open": self._max_open}

    def __setstate__(self, state):
        self.root = state["root"]
        self._max_open = state["_max_open"]
        self._open = OrderedDict()

    @staticmethod
    def key(scope: dict) -> str:
        """Folder name identifying one scope tuple.

        `instrumentType` is a platform constant (see `catalog/data.py`), so only
        the three varying parts identify a scope.
        """
        return "_".join(str(scope[k]) for k in ("region", "delay", "universe"))

    def dir(self, scope: dict) -> Path:
        """Folder holding the cached snapshots of one scope."""
        return self.root / self.key(scope)

    def paths(self, scope: dict) -> dict[str, Path]:
        """Snapshot location of every field type of one scope, whether or not it exists."""
        folder = self.dir(scope)
        return {ft: folder / ft.lower() for ft in const.FIELD_TYPES}

    def cached(self, scope: dict) -> dict[str, Path] | None:
        """Return the cached snapshot of every field type, or None if any is missing.

        The whole scope is present or none of it is: a partially fetched scope
        would silently mix a fresh catalog with a stale one.
        """
        paths = self.paths(scope)
        if not all((p / MANIFEST_NAME).exists() for p in paths.values()):
            return None
        return paths

    def is_current(self, scope: dict) -> bool:
        """True when every snapshot of a scope was written in the current schema.

        Snapshots from an earlier schema lack columns the current draw may
        read, so they are treated as a miss rather than opened. On a clean
        machine there is no snapshot at all, and this is simply False.
        """
        paths = self.cached(scope)
        if paths is None:
            return False
        return all(self._version(p) == CACHE_VERSION for p in paths.values())

    @staticmethod
    def _version(path: Path) -> int:
        """The schema version named by a snapshot manifest, 1 when absent."""
        manifest = json.loads((path / MANIFEST_NAME).read_text(encoding="utf-8"))
        return int(manifest.get("cache_version", 1))

    def age_seconds(self, paths: dict[str, Path]) -> float:
        """Seconds since the oldest snapshot of one scope was fetched.

        Takes the paths of an already-confirmed scope rather than a scope dict,
        so it cannot be pointed at snapshots that were never written. Age is taken
        from the oldest member rather than the newest: the field types of a scope
        are fetched together and are meant to be one snapshot, so the scope is only
        as fresh as its least fresh part.
        """
        fetched = [
            datetime.fromisoformat(
                json.loads((path / MANIFEST_NAME).read_text(encoding="utf-8"))["fetched_at"]
            )
            for path in paths.values()
        ]
        return (datetime.now(UTC) - min(fetched)).total_seconds()

    def expires_in_seconds(self, paths: dict[str, Path]) -> float:
        """Seconds until the snapshot goes stale, negative once it already is.

        The same deadline as the one `CatalogBuilder.stale_scopes` compares
        against, expressed as a countdown instead of an age, so a caller
        reporting cache health cannot disagree with the run decision about
        whether to refetch.
        """
        key = paths[const.FIELD_TYPES[0]].parent.name
        return scope_ttl_seconds(key) - self.age_seconds(paths)

    def open(self, scope: dict, field_type: str) -> ScopeCache:
        """Open the cached snapshot of one (scope, field type) for reading.

        The snapshot stays open: the same handle is handed out every time, so
        the columns decoded for one draw are still decoded when the next draw
        asks for them. `close()` on the handle is therefore a no-op — the
        snapshot is closed when the cache evicts it.
        """
        key = (self.key(scope), field_type)
        handle = self._open.get(key)
        if handle is None:
            handle = ScopeCache(self.paths(scope)[field_type])
            self._open[key] = handle
            self._evict()
        else:
            self._open.move_to_end(key)
        return handle

    def _evict(self) -> None:
        """Close the least recently used snapshots until the bound is met."""
        while len(self._open) > self._max_open:
            _, handle = self._open.popitem(last=False)
            handle.release()

    def close_all(self) -> None:
        """Close every snapshot this cache holds open."""
        for handle in self._open.values():
            handle.release()
        self._open.clear()

    def save(
        self,
        scope: dict,
        frame: pd.DataFrame,
        field_type: str,
        catalog_total: int | None = None,
        catalog_frame_id: str | None = None,
    ) -> Path:
        """Write one (scope, field type) catalog snapshot to disk.

        The snapshot is a folder: the data of the new generation and a
        manifest that names it. The data is renamed into place first and the
        manifest is replaced last, so a reader never sees half of a snapshot.
        The generation before it is kept, so a reader that is still on it can
        finish its read; the ones before that are deleted.
        """
        folder = self.dir(scope)
        folder.mkdir(parents=True, exist_ok=True)
        final = folder / field_type.lower()
        final.mkdir(parents=True, exist_ok=True)

        previous = self._generation_of(final)
        generation = self._next_generation(final)

        staging = folder / f".staging-{field_type.lower()}-{os.getpid()}"
        shutil.rmtree(staging, ignore_errors=True)
        generation_dir = staging / generation
        generation_dir.mkdir(parents=True)

        # Two dtype maps on purpose: `numpy` is what goes into the snapshot
        # (the numeric columns keep their own dtype), `pandas` is what
        # `ScopeCache.take()` restores, so a round trip returns the original
        # dtypes and not merely equal values.
        numpy_dtypes, pandas_dtypes = {}, {}
        for col in frame.columns:
            series = frame[col]
            pandas_dtypes[col] = str(series.dtype)
            if pd.api.types.is_bool_dtype(series):
                numpy_dtypes[col] = "<i1"
                self._write_numeric(generation_dir, col, series.to_numpy(dtype="int8"))
            elif pd.api.types.is_numeric_dtype(series):
                numpy_dtypes[col] = "<f8"
                self._write_numeric(generation_dir, col, series.to_numpy(dtype="float64", na_value=np.nan))
            else:
                numpy_dtypes[col] = "str"
                self._write_strings(generation_dir, col, series.fillna("").astype(str).tolist())

        manifest = {
            "format": FORMAT,
            "cache_version": CACHE_VERSION,
            "generation": generation,
            "scope": scope,
            "field_type": field_type,
            "fetched_at": datetime.now(UTC).isoformat(),
            "n_rows": len(frame),
            "columns": list(frame.columns),
            "numpy_dtypes": numpy_dtypes,
            "pandas_dtypes": pandas_dtypes,
            "frame_id": frame_id(frame["fieldid"]) if "fieldid" in frame.columns else None,
            "catalog_frame_id": catalog_frame_id,
            "catalog_total": catalog_total,
        }
        (staging / MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")

        self._sync(generation_dir)
        os.replace(generation_dir, final / generation)
        os.replace(staging / MANIFEST_NAME, final / MANIFEST_NAME)
        self._sync(final)
        shutil.rmtree(staging, ignore_errors=True)

        # The generations that are older than the one before this one are gone
        # for good: no reader can still be on them.
        for child in final.iterdir():
            if child.is_dir() and child.name.startswith("g") and child.name not in (generation, previous):
                shutil.rmtree(child, ignore_errors=True)

        # The snapshot this scope held is now stale: the file on disk is a
        # different snapshot. The open handle is closed so the next read of
        # this scope gets the new one.
        key = (self.key(scope), field_type)
        handle = self._open.pop(key, None)
        if handle is not None:
            handle.release()
        return final

    @staticmethod
    def _generation_of(folder: Path) -> str | None:
        """The generation the manifest of a snapshot folder names."""
        manifest = folder / MANIFEST_NAME
        if not manifest.exists():
            return None
        return json.loads(manifest.read_text(encoding="utf-8")).get("generation")

    @classmethod
    def _next_generation(cls, folder: Path) -> str:
        """The name of the generation that follows the one on disk."""
        current = cls._generation_of(folder)
        number = int(current[1:]) + 1 if current else 1
        return f"g{number:04d}"

    @staticmethod
    def _sync(folder: Path) -> None:
        """Flush the files of a folder to the disk, so a crash cannot tear it."""
        for child in sorted(folder.iterdir()):
            if child.is_file():
                fd = os.open(child, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        fd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    @staticmethod
    def _write_strings(folder: Path, col: str, values: list[str]) -> None:
        """Write one string column as a text file and the index of its records.

        The index holds the byte offset of every record and the end of the
        last one, so record `i` is the bytes between offset `i` and offset
        `i + 1` without the line break.
        """
        offsets = [0]
        position = 0
        with (folder / f"{col}.txt").open("wb") as handle:
            for value in values:
                record = escape_value(value).encode("utf-8") + b"\n"
                handle.write(record)
                position += len(record)
                offsets.append(position)
            handle.flush()
            os.fsync(handle.fileno())
        np.array(offsets, dtype="<u8").tofile(folder / f"{col}.idx")

    @staticmethod
    def _write_numeric(folder: Path, col: str, values: np.ndarray) -> None:
        """Write one numeric column as a raw array of its own dtype."""
        values.astype(values.dtype.newbyteorder("<"), copy=False).tofile(folder / f"{col}.bin")


class ScopeCache:
    """Read side of one cached (scope, field type) snapshot: rows by position."""

    def __init__(self, path: Path):
        self.path = Path(path)
        manifest = json.loads((self.path / MANIFEST_NAME).read_text(encoding="utf-8"))
        self.meta = manifest
        self.columns = list(manifest["columns"])
        self.numpy_dtypes = manifest["numpy_dtypes"]
        self.pandas_dtypes = manifest["pandas_dtypes"]
        self.n_rows = int(manifest["n_rows"])
        self.field_type = manifest["field_type"]
        self.scope = manifest["scope"]
        self.catalog_total = manifest.get("catalog_total")
        self.catalog_frame_id = manifest.get("catalog_frame_id")
        self.frame_id = manifest.get("frame_id")
        self.fetched_at = manifest.get("fetched_at")
        self.cache_version = int(manifest.get("cache_version", 1))
        self.generation = manifest["generation"]
        self._dir = self.path / self.generation
        # The files opened for reading, and the indexes of the string columns.
        self._handles: dict[str, tuple] = {}
        self._offsets: dict[str, np.ndarray] = {}
        # The columns read whole and kept in memory. The draw asks for the
        # same few columns again and again, so the second read is free.
        self._memo: dict[str, np.ndarray] = {}

    def _offsets_of(self, col: str) -> np.ndarray:
        """The byte offsets of the records of one string column."""
        offsets = self._offsets.get(col)
        if offsets is None:
            path = self._dir / f"{col}.idx"
            offsets = np.fromfile(path, dtype="<u8") if path.exists() else np.zeros(1, dtype="<u8")
            self._offsets[col] = offsets
        return offsets

    def _mapping_of(self, col: str):
        """The read-only mapping of the text file of one string column."""
        got = self._handles.get(col)
        if got is None:
            handle = (self._dir / f"{col}.txt").open("rb")
            size = os.fstat(handle.fileno()).st_size
            mapping = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) if size else None
            got = (handle, mapping)
            self._handles[col] = got
        return got[1]

    def _array_of(self, col: str) -> np.ndarray | None:
        """The raw array of one numeric column, or None for an empty file."""
        got = self._handles.get(col)
        if got is None:
            path = self._dir / f"{col}.bin"
            handle = path.open("rb")
            size = os.fstat(handle.fileno()).st_size
            mapping = np.memmap(path, dtype=self.numpy_dtypes[col], mode="r") if size else None
            got = (handle, mapping)
            self._handles[col] = got
        return got[1]

    def _decode_records(self, col: str, rows: np.ndarray) -> np.ndarray:
        """The values of the given rows of one string column."""
        offsets = self._offsets_of(col)
        mapping = self._mapping_of(col)
        values = np.empty(rows.size, dtype=object)
        if mapping is None:
            return values
        for i, row in enumerate(rows):
            start = int(offsets[row])
            end = int(offsets[row + 1]) - 1
            values[i] = unescape_value(mapping[start:end].decode("utf-8"))
        return values

    def _decode_column(self, col: str) -> np.ndarray:
        """The whole string column, decoded."""
        offsets = self._offsets_of(col)
        mapping = self._mapping_of(col)
        if mapping is None or offsets.size < 2:
            return np.array([], dtype="U")
        return np.array(
            [
                unescape_value(mapping[int(offsets[i]):int(offsets[i + 1]) - 1].decode("utf-8"))
                for i in range(int(offsets.size) - 1)
            ],
            dtype="U",
        )

    def close(self) -> None:
        """Release the snapshot.

        The cache keeps the snapshot open across draws, so this is a no-op for
        a handle the cache owns: closing it here would throw away the decoded
        columns the next draw is about to ask for again. The cache closes the
        handle itself when it evicts it (see `CatalogCache._evict`).

        A handle nobody owns — one opened directly — is closed with
        `release()`.
        """
        return None

    def release(self) -> None:
        """Close the snapshot for good, dropping the decoded columns with it."""
        self._memo.clear()
        for handle, mapping in self._handles.values():
            if mapping is not None:
                # A `numpy.memmap` wraps an `mmap` of its own.
                getattr(mapping, "_mmap", mapping).close()
            handle.close()
        self._handles.clear()
        self._offsets.clear()

    def column(self, col: str) -> np.ndarray:
        """Read one whole column back."""
        if col in self._memo:
            return self._memo[col]
        if self.numpy_dtypes[col] == "str":
            values = self._decode_column(col)
        else:
            array = self._array_of(col)
            values = np.array([]) if array is None else np.asarray(array)
        self._memo[col] = values
        return values

    def take(self, indices, columns=None) -> pd.DataFrame:
        """Return the rows at the given positions.

        `columns` narrows the read further: each column is a file of its own,
        so reading only the columns a caller needs avoids touching the rest.
        """
        cols = list(self.columns) if columns is None else list(columns)
        idx = np.asarray(indices, dtype=np.int64)
        if idx.size == 0:
            return pd.DataFrame({c: pd.Series(dtype=self.pandas_dtypes[c]) for c in cols})

        # The rows are gathered in the order of the index, so scatter back to
        # the caller's order.
        order = np.argsort(idx, kind="stable")
        sorted_idx = idx[order]
        restore = np.argsort(order)

        data = {}
        for col in cols:
            if self.numpy_dtypes[col] == "str":
                values = self._decode_records(col, sorted_idx)
            else:
                array = self._array_of(col)
                values = np.array([]) if array is None else np.asarray(array[sorted_idx])
            data[col] = values[restore]

        frame = pd.DataFrame(data)
        for col in cols:
            frame[col] = frame[col].astype(self.pandas_dtypes[col])
        return frame
