"""The SPA store: measured alphas past the SPA bar, per (region, delay, universe).

Each table is a folder named `{region}_{delay}_{universe}` holding three
aligned files: `sharpe.dat` and `fitness.dat` (float64 arrays, memory
mapped) and `expression.txt` (one raw expression per line). Row i of every
file is the same alpha, so the three files are only ever appended together,
under one lock, by `append`. An expression is stored at most once per table:
a second append of the same string is refused, so a re-measured alpha cannot
grow the table and shift the row index every reader uses as a handle.

Each table also carries `count.txt`, rewritten after every append as a
single `;`-separated line: the real expression count, the `SPA_COUNT_MIN`
it is judged against, and `TRUE` when the real count reached that
minimum (`FALSE` below it).

The folder tree is created on first use, so a fresh clone on another
machine gets `SPAlphas/` from the run itself.
"""

import mmap
import struct
import threading
from pathlib import Path

from Functions import constants as const

_DOUBLE = struct.Struct("<d")


class _Table:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self._files = {}
        self._maps = {}
        for name in ("sharpe", "fitness"):
            path = self.folder / f"{name}.dat"
            if not path.exists():
                path.touch()
            handle = path.open("r+b")
            self._files[name] = handle
            size = path.stat().st_size
            # mmap needs a non-empty mapping; a table starts empty.
            self._maps[name] = (
                mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_WRITE)
                if size
                else None
            )
        self._expressions = (self.folder / "expression.txt").open("a", encoding="utf-8")
        lines = self._expressions_lines()
        self._stored = {line.rstrip("\n") for line in lines}
        self.count = len(lines)
        self._write_count()

    def _write_count(self):
        reached = self.count >= const.SPA_COUNT_MIN
        (self.folder / "count.txt").write_text(
            f"{self.count};{const.SPA_COUNT_MIN};{'TRUE' if reached else 'FALSE'}\n",
            encoding="utf-8",
        )

    def _expressions_lines(self):
        path = self.folder / "expression.txt"
        if not path.exists():
            return []
        with path.open(encoding="utf-8") as handle:
            return handle.readlines()

    def _grow(self, name, offset, data):
        mapping = self._maps[name]
        if mapping is not None and offset + len(data) <= len(mapping):
            mapping[offset : offset + len(data)] = data
            mapping.flush()
            return
        handle = self._files[name]
        handle.seek(offset)
        handle.write(data)
        handle.flush()
        if mapping is not None:
            mapping.close()
        self._maps[name] = mmap.mmap(
            handle.fileno(), 0, access=mmap.ACCESS_WRITE
        )

    def append(self, sharpe, fitness, expression):
        """Write one row, unless `expression` is already in this table.

        True when the row was written, False when the table already held that
        expression — a re-measured alpha would otherwise occupy a second row
        and the row index, which every reader of the table uses as a handle,
        would name a different alpha.
        """
        if expression in self._stored:
            return False
        offset = self.count * _DOUBLE.size
        self._grow("sharpe", offset, _DOUBLE.pack(sharpe))
        self._grow("fitness", offset, _DOUBLE.pack(fitness))
        self._expressions.write(expression + "\n")
        self._expressions.flush()
        self._stored.add(expression)
        self.count += 1
        self._write_count()
        return True

    def read(self):
        """The rows of the table as (sharpe, fitness, expression) tuples."""
        expressions = [
            line.rstrip("\n") for line in self._expressions_lines()
        ]
        rows = []
        for index, expression in enumerate(expressions):
            rows.append(
                (
                    self._value("sharpe", index),
                    self._value("fitness", index),
                    expression,
                )
            )
        return rows

    def _value(self, name, index):
        mapping = self._maps[name]
        if mapping is None:
            return None
        return _DOUBLE.unpack_from(mapping, index * _DOUBLE.size)[0]

    def close(self):
        for mapping in self._maps.values():
            if mapping is not None:
                mapping.close()
        for handle in self._files.values():
            handle.close()
        self._expressions.close()


class SpaStore:
    """Append-only SPA tables under one root folder, thread-safe."""

    def __init__(self, root=None):
        self.root = Path(const.SPA_DIR if root is None else root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._tables = {}

    def table_name(self, scope):
        return f"{scope['region']}_{scope['delay']}_{scope['universe']}"

    def _table(self, scope):
        name = self.table_name(scope)
        table = self._tables.get(name)
        if table is None:
            table = _Table(self.root / name)
            self._tables[name] = table
        return table

    def append(self, scope, sharpe, fitness, expression, long_count=None, short_count=None,
               fitness_train=None, fitness_test=None):
        """Store one alpha if it clears the SPA bar and is new to its table; True when stored.

        Fitness is stored as 0.0 when the platform did not measure it: the
        alpha only qualified through the strong-sharpe route then, and the
        column has to stay numeric and aligned.

        `long_count`/`short_count` are the two sides of the book, read from the
        platform payload. They are asked of `const.spa_qualifies` and are NOT
        written down: the table keeps three aligned columns, and the shape of
        the book is a condition of the append, not a column of the row.

        `fitness_train`/`fitness_test` are the fitness of the two halves of the
        simulation. They are asked of `const.spa_qualifies` the same way and are
        not written down either: a leg whose performance does not hold on both
        halves would be blended into every alpha built from it.

        False has two causes, and both mean "nothing was written": the alpha
        is below the bar, or the table already holds that expression.
        """
        if not const.spa_qualifies(sharpe, fitness, scope.get("region"), scope.get("delay"),
                                   long_count=long_count, short_count=short_count,
                                   fitness_train=fitness_train, fitness_test=fitness_test):
            return False
        with self._lock:
            return self._table(scope).append(
                float(sharpe),
                float(fitness) if fitness is not None else 0.0,
                expression.replace("\n", " "),
            )

    def read(self, scope):
        with self._lock:
            folder = self.root / self.table_name(scope)
            if not folder.exists():
                return []
            return self._table(scope).read()

    def counts(self):
        """The row count of every table on disk, keyed by its folder name.

        Read from `count.txt` and not from the tables: opening a table CREATES
        its folder and its three files, and a run that only asks "what is
        stored" must not litter the store with empty ones.
        """
        counts = {}
        if not self.root.exists():
            return counts
        for folder in self.root.iterdir():
            path = folder / "count.txt"
            if not folder.is_dir() or not path.exists():
                continue
            try:
                counts[folder.name] = int(path.read_text(encoding="utf-8").split(";")[0])
            except (OSError, ValueError):
                continue
        return counts

    def close(self):
        with self._lock:
            for table in self._tables.values():
                table.close()
            self._tables.clear()


def _scope_pairs():
    """The (region, delay, universe) triples of the platform, and their universes."""
    import yaml

    return yaml.safe_load(const.SCOPES_PATH.read_text(encoding="utf-8"))["scopes"]


def spa_pool(regions=(), delays=(), universes=(), pairs=None, root=None):
    """The scopes a `spa-regular` run may blend from, and the ones it may not.

    A scope is eligible when the platform serves it (`config/scopes.yaml`), the
    three scope knobs keep it, and its table holds at least `SPA_MIN_LEGS`
    measured alphas. The floor is a count of PAIRS in disguise: two legs are
    drawn from the table, so a table below the floor offers too few distinct
    blends for the slots the run would spend on them.

    An empty knob does not narrow, exactly as in `TriggerKnobs.scope_pool`: an
    empty `REGION` means every region of the platform, and so on.

    Returns a dict with four keys, and the three that are not `scopes` are what
    the operator needs to read to know what to write instead:

    - `scopes`: `[(region, delay, universe, count)]`, eligible, sorted;
    - `not_stored`: the names of the scopes the knobs keep that have no table
      at all — the region has never produced an alpha past the SPA bar, or the
      scope has never been run;
    - `below_floor`: `[(name, count)]`, tables that exist but are too small;
    - `pairs`: the triples the knobs keep, eligible or not.
    """
    if pairs is None:
        pairs = _scope_pairs()
    want_regions = set(regions)
    want_delays = set(delays)
    want_universes = set(universes)
    counts = SpaStore(root=root).counts()
    scopes, not_stored, below_floor, kept = [], [], [], []
    for pair in pairs:
        region = pair["region"]
        if want_regions and region not in want_regions:
            continue
        if want_delays and pair["delay"] not in want_delays:
            continue
        for universe in pair["universes"]:
            if want_universes and universe not in want_universes:
                continue
            name = f"{region}_{pair['delay']}_{universe}"
            kept.append(name)
            count = counts.get(name)
            if count is None:
                not_stored.append(name)
            elif count < const.SPA_MIN_LEGS:
                below_floor.append((name, count))
            else:
                scopes.append((region, pair["delay"], universe, count))
    return {
        "scopes": scopes,
        "not_stored": not_stored,
        "below_floor": below_floor,
        "pairs": kept,
    }


def spa_pool_error(regions=(), delays=(), universes=(), pairs=None, root=None) -> str | None:
    """Why a `spa-regular` mail leaves no scope, or None when one is left.

    One wording, used by BOTH ends — the watcher of the mailbox, which refuses
    the mail before a run spends a login, and the run itself. The three
    reasons a scope is missing are listed apart, because they ask the operator
    for three different actions: run the mode elsewhere, run it again on a
    table that is filling up, or accept that the platform has no such scope.
    """
    pool = spa_pool(regions, delays, universes, pairs, root)
    if pool["scopes"]:
        return None
    named = ", ".join(
        f"{name}={list(value)}" for name, value in (
            ("REGION", regions), ("DELAY", delays), ("UNIVERSE", universes))
        if value
    ) or "REGION=[], DELAY=[], UNIVERSE=[]"
    parts = [
        f"No scope left for MODE={const.SPA_MODE}: {named} select no scope of "
        f"the store with at least SPA_MIN_LEGS={const.SPA_MIN_LEGS} measured alphas."
    ]
    if pool["not_stored"]:
        parts.append(f"Not stored yet: {', '.join(pool['not_stored'][:12])}.")
    if pool["below_floor"]:
        parts.append("Below the floor: " + ", ".join(
            f"{name} ({count})" for name, count in pool["below_floor"][:12]) + ".")
    store = SpaStore(root=root)
    available = sorted(
        f"{name} ({count})" for name, count in store.counts().items()
        if count >= const.SPA_MIN_LEGS
    )
    if available:
        parts.append(f"Scopes available: {', '.join(available)}.")
    return " ".join(parts)
