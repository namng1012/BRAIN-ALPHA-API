"""Local columnar cache of the BRAIN catalog: one .npz per (scope, field type).

Each scope gets its own folder named after the three varying scope parts
(region / delay / universe), holding one .npz per field type. The folder
boundary is what keeps scopes apart: the same field type is re-fetched whenever
the scope changes, and a flat cache directory would mix snapshots of different
scopes together.

np.load is lazy per archive member: a member is decompressed only when it is
first touched. Rows are therefore stored in blocks of `CHUNK_ROWS` and each
column is a separate member, so fetching a handful of rows touches only the
blocks and columns it needs instead of the whole catalog.

Two layouts of the same archive are readable. The current one stores every
string column as a fixed-width numpy string (`<U`), so a column of 34 119
short category ids reserves the width of the LONGEST value of the column for
every row. The `bytes` layout stores the utf-8 bytes of each value with the
width it really has, so the archive holds a third of the bytes and the
decompression touches a third of the memory. `meta["layout"]` says which one an
archive uses; an archive without the key is the `<U` one. The reader accepts
both, so a snapshot written by an older build stays usable.

`CHUNK_ROWS` is small on purpose (512): the draw reads a handful of rows out
of tens of thousands, and a block is decompressed whole, so a big block pays
for rows nobody asked for. Measured on a real archive (34 119 rows, 19
columns): one row of ten columns costs 23.3 ms with blocks of 8192 and 1.4 ms
with blocks of 512.

Each archive holds every *eligible* field of one type for one scope: the
coverage filter is applied when the catalog is fetched, before the type split,
so a field too sparse to backtest on is never written to disk. The stored
coverage / dateCoverage columns stay in the snapshot and `catalog_total` keeps
the pre-filter count, so how many fields the filter rejected is still
recoverable from the archive.

The archive also carries what a run needs to be reproducible against it: the
scope it was fetched for, the fetch timestamp, and the frame id (content hash
of the field ids), which pins the catalog snapshot the cache holds.

Two levels, split by what each one owns. `CatalogCache` is the folder level: it
knows where a scope's archives live, whether they are there, how old they are,
and how to write one. `ScopeCache` is the archive level: it opens one .npz and
hands back rows by position. `frame_id` stays a plain function — it is a pure
content hash with no cache state behind it.
"""

import hashlib
import json
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from Functions import constants as const


def frame_id(field_ids) -> str:
    """Content hash of the field id set, so a run can name its catalog snapshot."""
    return hashlib.sha256("\n".join(sorted(str(i) for i in field_ids)).encode()).hexdigest()[:8]


class CatalogCache:
    """The folder level of the cache: where a scope's archives live and how they age.

    One instance owns one cache root, so the root is threaded through a single
    object instead of a `cache_dir` argument repeated on every call. `ScopeCache`
    reads a single archive; this class is everything above that — locating the
    archives, deciding whether a scope is usable, and writing new ones.
    """

    def __init__(self, root: Path = const.CACHE_DIR):
        self.root = root
        # The archives this instance has open, keyed by (scope key, field type).
        # A draw reads the same archive twenty-five times over, and every read
        # of a whole column decompresses it again — the cost of a draw was
        # 488 `.npz` chunk decompressions per alpha. Holding the archive open
        # makes the second read free: the decoded column stays in the handle's
        # own memo.
        #
        # The handles are the cache's own memory, so they are bounded: the
        # least recently used archive is closed when the bound is reached.
        # The bound is a memory decision, not a correctness one — closing an
        # archive only costs the next read of it.
        self._open: OrderedDict[tuple[str, str], ScopeCache] = OrderedDict()
        self._max_open = const.CATALOG_MAX_OPEN_ARCHIVES

    def __getstate__(self):
        """The state that may be pickled: the root and the bound, not the handles.

        The builder is sent to the workers of the pool, so the cache travels
        with it. An open archive holds a file handle, which cannot be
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
        """Folder holding the cached archives of one scope."""
        return self.root / self.key(scope)

    def paths(self, scope: dict) -> dict[str, Path]:
        """Archive path of every field type of one scope, whether or not it exists."""
        folder = self.dir(scope)
        return {ft: folder / f"{ft.lower()}.npz" for ft in const.FIELD_TYPES}

    def cached(self, scope: dict) -> dict[str, Path] | None:
        """Return the cached archive of every field type, or None if any is missing.

        The whole scope is present or none of it is: a partially fetched scope
        would silently mix a fresh catalog with a stale one.
        """
        paths = self.paths(scope)
        if not all(p.exists() for p in paths.values()):
            return None
        return paths

    def age_seconds(self, paths: dict[str, Path]) -> float:
        """Seconds since the oldest archive of one scope was fetched.

        Takes the paths of an already-confirmed scope rather than a scope dict,
        so it cannot be pointed at archives that were never written. Age is taken
        from the oldest member rather than the newest: the field types of a scope
        are fetched together and are meant to be one snapshot, so the scope is only
        as fresh as its least fresh part.
        """
        fetched = []
        for path in paths.values():
            with np.load(path, allow_pickle=False) as npz:
                fetched.append(
                    datetime.fromisoformat(json.loads(npz["meta"].item())["fetched_at"])
                )
        return (datetime.now(timezone.utc) - min(fetched)).total_seconds()

    def expires_in_seconds(self, paths: dict[str, Path]) -> float:
        """Seconds until the snapshot goes stale, negative once it already is.

        The same deadline as the one `CatalogBuilder.stale_scopes` compares
        against, expressed as a countdown instead of an age, so a caller
        reporting cache health cannot disagree with the run decision about
        whether to refetch.
        """
        return const.CATALOG_MAX_AGE_SECONDS - self.age_seconds(paths)

    def open(self, scope: dict, field_type: str) -> "ScopeCache":
        """Open the cached archive of one (scope, field type) for reading.

        The archive stays open: the same handle is handed out every time, so
        the columns decoded for one draw are still decoded when the next draw
        asks for them. `close()` on the handle is therefore a no-op — the
        archive is closed when the cache evicts it.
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
        """Close the least recently used archives until the bound is met."""
        while len(self._open) > self._max_open:
            _, handle = self._open.popitem(last=False)
            handle.release()

    def close_all(self) -> None:
        """Close every archive this cache holds open."""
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
        """Write one (scope, field type) catalog snapshot to disk as a chunked .npz."""
        columns = list(frame.columns)
        n_chunks = max(1, (len(frame) + const.CHUNK_ROWS - 1) // const.CHUNK_ROWS)

        # Two dtype maps on purpose: `numpy` is what goes into the archive (pickle-free,
        # so allow_pickle=False stays valid), `pandas` is what `ScopeCache.take()`
        # restores, so a round trip returns the original dtypes and not merely
        # equal values.
        numpy_dtypes, pandas_dtypes = {}, {}
        arrays = {}
        for col in columns:
            series = frame[col]
            pandas_dtypes[col] = str(series.dtype)
            if pd.api.types.is_bool_dtype(series):
                numpy_dtypes[col] = "int8"
                encoded = series.to_numpy(dtype="int8")
            elif pd.api.types.is_numeric_dtype(series):
                numpy_dtypes[col] = "float64"
                encoded = series.to_numpy(dtype="float64", na_value=np.nan)
            else:
                numpy_dtypes[col] = "str"
                # utf-8 bytes, one per value, each with the width it really
                # has: the fixed-width `<U` layout reserves the width of the
                # longest value of the column for every row, which is what
                # made the archives three times bigger than the data in them.
                encoded = series.fillna("").astype(str).map(str.encode).to_numpy(dtype="S")
            for k in range(n_chunks):
                arrays[f"c::{col}::{k}"] = encoded[k * const.CHUNK_ROWS : (k + 1) * const.CHUNK_ROWS]

        arrays["meta"] = np.array(
            json.dumps(
                {
                    "scope": scope,
                    "field_type": field_type,
                    "fetched_at": datetime.now(timezone.utc).isoformat(),
                    "n_rows": len(frame),
                    "chunk_rows": const.CHUNK_ROWS,
                    "n_chunks": n_chunks,
                    "columns": columns,
                    "numpy_dtypes": numpy_dtypes,
                    "pandas_dtypes": pandas_dtypes,
                    "layout": "bytes",
                    "frame_id": frame_id(frame["fieldid"]) if "fieldid" in frame.columns else None,
                    "catalog_frame_id": catalog_frame_id,
                    "catalog_total": catalog_total,
                }
            )
        )

        folder = self.dir(scope)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{field_type.lower()}.npz"
        np.savez_compressed(path, **arrays)
        # The archive this scope held is now stale: the file on disk is a
        # different snapshot. The open handle is closed so the next read of
        # this scope gets the new one.
        key = (self.key(scope), field_type)
        handle = self._open.pop(key, None)
        if handle is not None:
            handle.release()
        return path


class ScopeCache:
    """Read side of one cached (scope, field type) snapshot: rows by position, block by block."""

    def __init__(self, path: Path):
        self._npz = np.load(path, allow_pickle=False)
        meta = json.loads(self._npz["meta"].item())
        self.meta = meta
        self.columns = list(meta["columns"])
        self.numpy_dtypes = meta["numpy_dtypes"]
        self.pandas_dtypes = meta["pandas_dtypes"]
        self.chunk_rows = int(meta["chunk_rows"])
        self.n_rows = int(meta["n_rows"])
        self.field_type = meta["field_type"]
        self.scope = meta["scope"]
        self.catalog_total = meta.get("catalog_total")
        self.catalog_frame_id = meta.get("catalog_frame_id")
        self.frame_id = meta.get("frame_id")
        self.fetched_at = meta.get("fetched_at")
        # "bytes" means the string columns hold utf-8 bytes; anything else
        # (an archive written before the key existed) holds fixed-width
        # numpy strings. Both are readable.
        self.layout = meta.get("layout", "u")
        # The columns read whole and kept in memory. The draw asks for the
        # same few columns again and again, so the second read is free.
        self._memo: dict[str, np.ndarray] = {}

    def close(self) -> None:
        """Release the archive.

        The cache keeps the archive open across draws, so this is a no-op for
        a handle the cache owns: closing it here would throw away the decoded
        columns the next draw is about to ask for again. The cache closes the
        handle itself when it evicts it (see `CatalogCache._evict`).

        A handle nobody owns — one opened directly — is closed with
        `release()`.
        """
        return None

    def release(self) -> None:
        """Close the archive for good, dropping the decoded columns with it."""
        self._memo.clear()
        self._npz.close()

    def _numpy_dtype(self, col: str) -> np.dtype:
        kind = self.numpy_dtypes[col]
        return np.dtype("O") if kind == "str" else np.dtype(kind)

    def _is_bytes(self, col: str) -> bool:
        return self.layout == "bytes" and self.numpy_dtypes[col] == "str"

    def _decode(self, values: np.ndarray) -> np.ndarray:
        if values.dtype.kind == "S":
            return np.array([value.decode() for value in values], dtype="U")
        return values

    def column(self, col: str) -> np.ndarray:
        """Read one whole column back, joining its blocks."""
        if col in self._memo:
            return self._memo[col]
        blocks = [
            self._npz[f"c::{col}::{k}"]
            for k in range(int(self.meta["n_chunks"]))
        ]
        if not blocks:
            return np.array([])
        values = self._decode(np.concatenate(blocks))
        self._memo[col] = values
        return values

    def take(self, indices, columns=None) -> pd.DataFrame:
        """Return the rows at the given positions, touching only the blocks they fall in.

        `columns` narrows the read further: each column is a separate archive
        member, so reading only the columns a caller needs avoids decompressing
        the rest.
        """
        cols = list(self.columns) if columns is None else list(columns)
        idx = np.asarray(indices, dtype=np.int64)
        if idx.size == 0:
            return pd.DataFrame({c: pd.Series(dtype=self.pandas_dtypes[c]) for c in cols})

        # Rows are gathered block by block, so scatter back to caller's order.
        order = np.argsort(idx, kind="stable")
        sorted_idx = idx[order]
        blocks = sorted_idx // self.chunk_rows
        restore = np.argsort(order)

        data = {}
        for col in cols:
            is_bytes = self._is_bytes(col)
            values = np.empty(sorted_idx.size, dtype=object if is_bytes else self._numpy_dtype(col))
            for block in np.unique(blocks):
                mask = blocks == block
                local = sorted_idx[mask] - int(block) * self.chunk_rows
                raw = self._npz[f"c::{col}::{int(block)}"][local]
                values[mask] = self._decode(raw) if is_bytes else raw
            data[col] = values[restore]

        frame = pd.DataFrame(data)
        for col in cols:
            frame[col] = frame[col].astype(self.pandas_dtypes[col])
        return frame
