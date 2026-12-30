"""BRAIN catalog access, in three tiers.

`CatalogAPI` owns the transport: the session, the per-second rate limit and the
OPTIONS negotiation that enumerates valid scopes. `BrainData` adds the catalog
endpoints themselves, turning their nested JSON into flat frames.
`CatalogBuilder` is the pipeline on top — fetch a scope, keep only the fields
dense enough to backtest on, write one archive per field type, then sample from
those archives. It reaches the platform through a `BrainData` handed to it by
the caller rather than owning one, because the login budget (5 per minute,
25 per day) is spent once for a run that may otherwise need no login at all.
"""

import os
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, cast

import numpy as np
import pandas as pd
import requests
import yaml

from Functions import constants as const
from Functions.catalog.snapshot_cache import (
    CatalogCache,
    ScopeCache,
    frame_id,
    scope_ttl_seconds,
)

# The columns a draw reads out of an archive. The archive holds 22 columns;
# these are the ones that end up in the profile of an alpha, in the ledger
# row and in the payload of the LLM.
#
# The twelve that are NOT read are the ones nobody uses: `dataset_description`
# (read at fetch time only), `coverage` and `dateCoverage` (the filter that
# produced the archive), `pyramidMultiplier`, the catalog metadata
# (`underutilized`, `alphaCount`, `userCount`), and the four that restate the
# scope the draw already knows (`region`, `delay`, `universe`) or the moment
# the field was created (`dateCreated`, `dataset_dateUpdated`).
#
# Leaving them out changes nothing about the draw: the positions come from
# `drawable_positions`, which filters on the stored columns, and the field
# ids that come out of the draw are the same either way. It changes the
# PROFILE, which therefore carries these ten columns and not twenty-two.
DRAW_COLUMNS = (
    "fieldid",
    "type",
    "field_description",
    "categoryid",
    "categoryname",
    "subcategoryid",
    "subcategoryname",
    "datasetid",
    "datasetname",
    "dataset_valueScore",
)



class CatalogAPI:
    """Transport-level access to BRAIN: session, rate limit, OPTIONS negotiation.

    Every catalog endpoint is scoped by (instrumentType, region, delay, universe).
    `instrumentType` is a platform constant (INSTRUMENT_TYPE), so a scope only
    varies in region / delay / universe — and "how much data exists" is only
    meaningful per scope.
    """

    def __init__(self, session: requests.Session, base_url: str = const.BRAIN_API_URL):
        self.session = session
        self.base_url = base_url

    def _get(self, url: str) -> dict[str, Any]:
        """GET a catalog endpoint, respecting the per-second rate limit.

        The rate limit is enforced per second across the whole session, so a
        request can come back with an HTML error body instead of JSON. Retry
        on a non-JSON body until the attempt budget is exhausted.
        """
        for attempt in range(1, const.GET_MAX_ATTEMPTS + 1):
            r = self.session.get(url)
            if int(r.headers.get("X-RateLimit-Remaining-Second", 1)) <= 1:
                time.sleep(1)
            try:
                return r.json()
            except requests.exceptions.JSONDecodeError:
                if attempt == const.GET_MAX_ATTEMPTS:
                    raise
                time.sleep(const.GET_RETRY_INTERVAL_SECONDS)
        raise RuntimeError(f"GET {url} returned no JSON")

    def settings(self) -> dict:
        """Return the valid simulation settings: instrumentType, region, delay, universe.

        Reads the OPTIONS payload of /simulations. The nesting differs per
        setting: instrumentType is a flat list, while region/delay/universe
        nest under instrumentType -> region.
        """
        children = self.session.options(self.base_url + "/simulations").json()[
            "actions"
        ]["POST"]["settings"]["children"]
        return {
            "instrumentType": children["instrumentType"]["choices"],
            "region": children["region"]["choices"]["instrumentType"],
            "delay": children["delay"]["choices"]["instrumentType"],
            "universe": children["universe"]["choices"]["instrumentType"],
        }

    def combinations(self) -> Iterator[dict]:
        """Yield every valid (region, delay, universe) scope."""
        s = self.settings()
        for region in s["region"][const.INSTRUMENT_TYPE]:
            for delay in s["delay"][const.INSTRUMENT_TYPE]["region"][region["value"]]:
                for universe in s["universe"][const.INSTRUMENT_TYPE]["region"][region["value"]]:
                    yield {
                        "region": region["value"],
                        "delay": delay["value"],
                        "universe": universe["value"],
                    }

    def _scope_query(self, scope: dict) -> str:
        return (
            f"instrumentType={const.INSTRUMENT_TYPE}&region={scope['region']}"
            f"&delay={scope['delay']}&universe={scope['universe']}"
        )


class ScopeSource(Protocol):
    """What a scope refresh reads: the settings tree of the platform.

    `CatalogAPI` is the real thing; a fake platform in the tests carries
    the same one method, so the refresh functions take this slice instead
    of the whole transport class.
    """

    def settings(self) -> dict: ...


def scopes_yaml_text(data: ScopeSource, fetched_at: str) -> str:
    """Render the scope snapshot of the platform as the text of scopes.yaml.

    The shape is the one the file has always had: one entry per (region, delay)
    with the universes legal for that pair, plus the counts that let a reader
    check the file against itself. The `ALL` region is left out, for the reason
    the file documents: it is a size partition of the platform, not a market,
    and its universe names are not usable anywhere else.

    The regions and the delays are sorted, so the same platform state always
    renders to the same text — which is what makes "has the platform changed?"
    answerable by comparing text. The API lists them in its own order, which is
    not this one.
    """
    s = data.settings()
    regions = s["region"][const.INSTRUMENT_TYPE]
    delays = s["delay"][const.INSTRUMENT_TYPE]["region"]
    universes = s["universe"][const.INSTRUMENT_TYPE]["region"]

    pairs = []
    for region in regions:
        name = region["value"]
        if name == "ALL":
            continue
        for delay in sorted(delays.get(name, []), key=lambda d: d["value"]):
            # The universes are sorted, like the regions and the delays: the
            # file is a snapshot, and a snapshot that lists the same scopes in
            # the same order every time is one whose text can be compared
            # against the old one.
            pairs.append((name, delay["value"], sorted(
                u["value"] for u in universes.get(name, [])
            )))

    # The pairs are sorted by region and delay, so the same platform state
    # always renders to the same text. The API lists them in its own order,
    # which is not this one.
    pairs.sort(key=lambda p: (p[0], p[1]))

    lines = [
        "# Valid simulation scopes of the WorldQuant BRAIN API.",
        "#",
        "# Source: OPTIONS /simulations -> actions.POST.settings.children",
        f"# Fetched: {fetched_at}",
        "#",
        "# `instrumentType` is a platform constant (\"EQUITY\"), so the scope space is",
        "# spanned by region / delay / universe only.",
        "#",
        "# A scope is the triple (region, delay, universe). The platform publishes its",
        "# settings as a tree (universe under region under delay), and this file keeps",
        "# that shape: one entry per (region, delay), each listing the universes legal",
        "# for that pair. So a draw is region -> delay -> universe, and every triple",
        "# reachable that way is legal by construction — there is nothing to validate",
        "# after the draw.",
        "#",
        "# The universe set of a region is the same at every delay it supports",
        "# (verified for all 11 regions), so the tree below carries no information the",
        "# flat list did not, and the (region, delay) pair is the unit that matters.",
        "#",
        "# `ALL` region is excluded: it is not an equity market region but a size",
        "# partition of the whole platform, and its universes (LARGE / MEDIUM / SMALL)",
        "# are not usable universe names for any other region.",
        "#",
        "# A universe name is NOT globally unique (e.g. TOP3000 exists for both USA and",
        "# GLB), so a scope must always be carried as the full triple.",
        "#",
        "# NOTE: this is a snapshot of a moving catalog. The platform may add scopes",
        "# later; re-check the API before relying on the count. A run with",
        "# LOGIN_ALLOW=True refreshes this file from OPTIONS /simulations before it",
        "# fetches the catalog (see CatalogBuilder.refresh).",
        "",
    ]

    region_names = sorted({p[0] for p in pairs})
    universe_names = sorted({u for p in pairs for u in p[2]})
    combinations = sum(len(p[2]) for p in pairs)
    delays_seen = sorted({p[1] for p in pairs})
    lines += [
        "counts:",
        f"  regions: {len(region_names)}",
        f"  delays: {len(delays_seen)}",
        f"  universe_names: {len(universe_names)}",
        f"  region_delay_pairs: {len(pairs)}",
        f"  valid_scope_combinations: {combinations}",
        "",
        "# One entry per (region, delay): the universes legal for that pair.",
        "scopes:" if pairs else "scopes: []",
    ]
    for region, delay, unis in pairs:
        lines += [
            f"  - region: {region}",
            f"    delay: {delay}",
            "    universes:",
        ]
        lines += [f"      - {u}" for u in unis]

    lines += [
        "",
        f"# How many of the {len(pairs)} (region, delay) pairs each region contributes."
        " Useful for",
        "# reporting the sampling distribution, and for spotting a region the platform",
        "# has retired.",
        "region_delay_pairs_by_region:" if region_names
        else "region_delay_pairs_by_region: {}",
    ]
    for region in region_names:
        n = sum(1 for p in pairs if p[0] == region)
        lines.append(f"  {region}: {n}")
    lines.append("")
    return "\n".join(lines)


def _scope_body(text: str) -> str:
    """The part of the snapshot that says what the scopes are.

    The header of the file carries the time of the fetch, which is not part
    of what the file says — so a snapshot that says the same scopes is the
    same snapshot, whatever its timestamp is.
    """
    body = []
    for line in text.splitlines():
        if line.startswith("# Fetched:"):
            continue
        body.append(line)
    return "\n".join(body)


def refresh_scopes_file(data: ScopeSource, path: Path | None = None,
                        fetched_at: str | None = None) -> bool:
    """Rewrite the scope snapshot when the platform no longer agrees with it.

    Returns True when the file was rewritten, False when the platform still
    says the same thing — the common case, and the reason the file is left
    alone in it: a file that changes on every run is a file nobody can read
    a diff of.

    The comparison is between the SCOPES, not between the whole texts: the
    timestamp of the fetch is part of the file but not part of what it says,
    and a fresh timestamp on every run would make every run dirty the working
    tree for no reason. So the file keeps the timestamp of the fetch that
    actually changed the scope list.

    The file is only a snapshot of what the platform accepts, so letting it
    drift is what makes a run draw a scope the platform no longer has — the
    alpha is built and then rejected by POST /simulations. Refreshing it
    costs one read-only request and no login.
    """
    path = const.SCOPES_PATH if path is None else path
    stamp = fetched_at or datetime.now(UTC).isoformat(timespec="seconds")
    text = scopes_yaml_text(data, stamp)
    if path.exists() and _scope_body(path.read_text(encoding="utf-8")) == _scope_body(text):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True


class BrainData(CatalogAPI):
    """The catalog itself: which datasets and data fields a scope offers.

    The endpoint responses nest, so every record is flattened into its own
    column before it becomes a frame.
    """

    @staticmethod
    def _flatten(obj: Any, prefix: str = "") -> dict:
        """Flatten nested dict/list values into `prefix_sub` columns."""
        out: dict = {}
        if isinstance(obj, dict):
            for k, v in obj.items():
                out.update(BrainData._flatten(v, f"{prefix}{k}"))
        elif isinstance(obj, list):
            out[prefix] = ", ".join(str(x.get("name", x)) if isinstance(x, dict) else str(x) for x in obj)
        else:
            out[prefix] = obj
        return out

    @staticmethod
    def _to_frame(records: list[dict]) -> pd.DataFrame:
        """Build a DataFrame with every nested key flattened into its own column."""
        if not records:
            return pd.DataFrame()
        flat = [dict(BrainData._flatten(r)) for r in records]
        return pd.DataFrame(flat)

    def datasets(self, scope: dict) -> pd.DataFrame:
        """Return every dataset available in one scope, all columns flattened."""
        j = self._get(f"{self.base_url}/data-sets?{self._scope_query(scope)}")
        return self._to_frame(j["results"])

    def datafields(self, scope: dict) -> pd.DataFrame:
        """Return every data field available in one scope, all columns flattened."""
        j = self._get(f"{self.base_url}/data-fields?{self._scope_query(scope)}")
        return self._to_frame(j["results"])

    def summary(self, scopes: list[dict]) -> pd.DataFrame:
        """Count datasets and data fields per scope, with the data field type breakdown.

        One row per scope. `fields_by_type` holds the MATRIX/VECTOR/GROUP/... counts
        so a scope can be compared without re-downloading the field list.
        """
        rows = []
        for scope in scopes:
            ds = self.datasets(scope)
            fs = self.datafields(scope)
            by_type = fs["type"].value_counts().to_dict() if "type" in fs else {}
            rows.append(
                {
                    "region": scope["region"],
                    "delay": scope["delay"],
                    "universe": scope["universe"],
                    "n_datasets": len(ds),
                    "n_datafields": len(fs),
                    "fields_by_type": by_type,
                    "n_dataset_categories": ds["categoryid"].nunique()
                    if "categoryid" in ds
                    else 0,
                    "n_datasets_with_fields": ds["fieldCount"].gt(0).sum()
                    if "fieldCount" in ds
                    else 0,
                }
            )
        return pd.DataFrame(rows)


class CatalogBuilder:
    """Cache every enumerated scope's field catalog and report its eligibility.

    Auth is not this class's business: the platform caps logins (5 per minute,
    25 per day), so `BrainData` arrives from the caller and one session serves
    every scope. `run(None)` is the no-auth path, valid only when every scope is
    already cached. That is why `BrainData` is composed in rather than
    inherited from — this class has to be constructible with no session at all.

    `refetch_stale` is the one decision that does belong here rather than in the
    caller, because `stale_scopes` must agree on it: with it off, an aged-out
    snapshot is reused as it is instead of being replaced, and the session is
    then needed only for scopes absent from disk.
    """

    def __init__(
        self,
        min_coverage: float,
        refetch_stale: bool = True,
        scopes_path: Path | None = None,
        max_value_score: float | None = None,
        min_value_score: float | None = None,
        underutilized_mode: str = "BOTH",
        min_alphacount: float | None = None,
    ):
        self.min_coverage = min_coverage
        self.max_value_score = max_value_score
        self.min_value_score = min_value_score
        self.underutilized_mode = underutilized_mode
        self.min_alphacount = min_alphacount
        self.refetch_stale = refetch_stale
        self.scopes_path = const.SCOPES_PATH if scopes_path is None else scopes_path
        # The file holds one entry per (region, delay) with its legal
        # universes, so a scope is a universe drawn from a pair. The flat list
        # of scopes is what the cache and the catalog requests need, because a
        # scope is identified by the full triple.
        self.pairs: list[dict[str, Any]] = yaml.safe_load(self.scopes_path.read_text(encoding="utf-8"))["scopes"]
        self.scopes = [
            {"region": pair["region"], "delay": pair["delay"], "universe": universe}
            for pair in self.pairs
            for universe in pair["universes"]
        ]
        self.cache = CatalogCache()
        # The answers of the three level lookups, kept for the run. A draw asks
        # for them once per leaf, over the same scope and the same filters, and
        # each answer is a full pass over the archive's id columns. The answers
        # depend only on the scope, the field type and the filters — and on the
        # excluded field ids, which change from leaf to leaf. So only the
        # answer with no exclusion is kept: that is the one the draw asks for
        # most (the category and the pool sizes), and it is the one that does
        # not depend on what the leaves before took.
        self._level_cache: dict[tuple, dict[str, int]] = {}

    def reload_scopes(self) -> None:
        """Read the scope snapshot again, after the file was rewritten.

        The builder reads the file once, at its start. A run that refreshes
        the snapshot from the platform has to tell the builder about it, or the
        run would keep drawing from the scopes the file had before the
        refresh — the ones the platform may no longer accept.
        """
        self.pairs: list[dict[str, Any]] = yaml.safe_load(self.scopes_path.read_text(encoding="utf-8"))["scopes"]
        self.scopes = [
            {"region": pair["region"], "delay": pair["delay"], "universe": universe}
            for pair in self.pairs
            for universe in pair["universes"]
        ]

    def needs_download(self) -> bool:
        """True when some scope is absent from disk or written in an old schema."""
        return any(not self.cache.is_current(scope) for scope in self.scopes)

    def stale_scopes(self, scopes: list[dict] | None = None) -> list[dict]:
        """Scopes whose cached snapshot has outlived its TTL or its schema.

        A snapshot from an older schema has no `underutilized` column, so it is
        refetched once even when it is young. That is what upgrades an existing
        cache without deleting it first: a clean machine has no snapshots at all
        and simply fetches them in the ordinary way.

        Each scope has its own TTL spread over the last quarter of
        `CATALOG_MAX_AGE_SECONDS` (see `scope_ttl_seconds`), so a cache fetched
        in one batch ages out gradually instead of all at once. Empty when
        `refetch_stale` is off: an aged-out snapshot is then pinned and reused
        as it is, which is what keeps a run that may not log in from reaching
        the platform at all.
        """
        if not self.refetch_stale:
            return []
        stale = []
        for scope in self.scopes if scopes is None else scopes:
            paths = self.cache.cached(scope)
            if paths is None:
                continue
            if (not self.cache.is_current(scope)
                    or self.cache.age_seconds(paths) > scope_ttl_seconds(
                        self.cache.key(scope))):
                stale.append(scope)
        return stale

    def fetch_scope(self, data: BrainData, scope: dict) -> dict[str, Path]:
        """Download the whole catalog of one scope and cache it per field type.

        Returns the cached archive path of every field type.
        """
        datasets = data.datasets(scope)
        datafields = data.datafields(scope)

        # One row per data field. /data-fields already carries the dataset context
        # (datasetid, datasetname, category, subcategory, region, delay, universe,
        # pyramidMultiplier) with values identical to the dataset record, so only
        # the dataset-only columns are joined in. coverage and dateCoverage exist
        # at both levels with *different* values (field-level is the field's own
        # value), so both are kept.
        dataset_meta = datasets.rename(
            columns={
                "id": "datasetid",
                "description": "dataset_description",
                "valueScore": "dataset_valueScore",
                "dateUpdated": "dataset_dateUpdated",
                "coverage": "dataset_coverage",
                "dateCoverage": "dataset_dateCoverage",
            }
        )[
            [
                "datasetid",
                "dataset_description",
                "dataset_valueScore",
                "dataset_dateUpdated",
                "dataset_coverage",
                "dataset_dateCoverage",
            ]
        ]
        fields: pd.DataFrame = datafields.merge(dataset_meta, on="datasetid", how="left")
        # The platform tags underutilized fields with a boolean flag and also
        # reports how many users and alphas used each field. Older API answers
        # may omit them, so missing values become False / 0 instead of NaN:
        # the archive writes booleans as int8 and numeric columns as float64.
        if "underutilized" not in fields:
            fields["underutilized"] = False
        else:
            fields["underutilized"] = fields["underutilized"].fillna(False).astype(bool)
        for col in ("alphaCount", "userCount"):
            if col not in fields:
                fields[col] = 0
            else:
                fields[col] = fields[col].fillna(0)
        fields = fields.loc[
            :,
            [
                "dateCreated",
                "dataset_dateUpdated",
                "region",
                "delay",
                "universe",
                "id",
                "description",
                "type",
                "datasetid",
                "datasetname",
                "dataset_description",
                "categoryid",
                "categoryname",
                "subcategoryid",
                "subcategoryname",
                "dataset_valueScore",
                "coverage",
                "dateCoverage",
                "pyramidMultiplier",
                "underutilized",
                "alphaCount",
                "userCount",
            ]
        ].rename(columns={"id": "fieldid", "description": "field_description"})

        # Only fields dense enough to backtest on are kept: the field's own
        # coverage (fraction of the universe it is defined for) and its
        # dateCoverage (fraction of the history it spans) must both clear the
        # threshold. A missing dateCoverage is NaN and fails the comparison.
        # Filtering here, before the type split, is what makes every archive
        # hold eligible rows only.
        catalog_total = len(fields)
        eligible = (fields["coverage"] > self.min_coverage) & (
            fields["dateCoverage"] > self.min_coverage
        )
        fields = fields.loc[eligible].reset_index(drop=True)

        # Cache each field type separately: MATRIX and VECTOR feed different
        # expression semantics, GROUP is not an alpha input at all, so keeping the
        # three archives apart stops them being mixed in a backtest.
        #
        # The frame id hashes the rows actually stored, so it pins the snapshot
        # an archive really holds. `catalog_total` keeps the pre-filter count, so
        # the archives stay auditable: it records how many fields the scope
        # offered before the coverage filter rejected any.
        catalog_frame_id = frame_id(fields["fieldid"])
        paths = {}
        for field_type in const.FIELD_TYPES:
            subset = fields.loc[fields["type"] == field_type].reset_index(drop=True)
            paths[field_type] = self.cache.save(
                scope,
                subset,
                field_type,
                catalog_total=catalog_total,
                catalog_frame_id=catalog_frame_id,
            )
        return paths

    def drawable_positions(self, cache: ScopeCache, theme_field: tuple[str, ...] | list[str] = (),
                           sub_category: tuple[str, ...] | list[str] = (),
                           dataset: tuple[str, ...] | list[str] = (),
                           ignore_value_score: bool = False) -> np.ndarray:
        """Row positions of an archive a draw may pick.

        `theme_field` keeps rows whose `categoryid` is in it, `sub_category`
        keeps rows whose `subcategoryid` is in it and `dataset` keeps rows
        whose `datasetid` is in it (empty keeps all rows of that level). The
        three filters are independent, and each one is applied on the stored
        column, so a filter takes effect on snapshots already on disk.
        `max_value_score` keeps rows whose dataset `dataset_valueScore`
        is at most it (None keeps all rows). `min_value_score` keeps rows
        whose score is at least it (None keeps all rows). The score filters are
        applied here, on the stored column, rather than at fetch time, so they
        take effect on snapshots already on disk. A missing score is NaN and
        fails both comparisons.

        `ignore_value_score` drops the two score filters, so the caller can
        ask what the scope HOLDS as opposed to what the draw may pick. It is
        how a level that the scope holds but the score cut empties is told
        apart from a level the scope never held.

        `underutilized_mode` ("ON", "OFF", "BOTH") filters on the stored
        `underutilized` flag; `min_alphacount` keeps rows whose `alphaCount`
        is strictly above it and applies to "OFF" and "BOTH" only. Both are
        dropped by `ignore_value_score`, so a check of what the scope holds
        is not emptied by the draw's eligibility cuts.
        """
        mask = np.ones(cache.n_rows, dtype=bool)
        if len(theme_field):
            mask &= np.isin(cache.column("categoryid"), theme_field)
        if len(sub_category):
            mask &= np.isin(cache.column("subcategoryid"), sub_category)
        if len(dataset):
            mask &= np.isin(cache.column("datasetid"), dataset)
        if not ignore_value_score:
            if self.max_value_score is not None:
                mask &= cache.column("dataset_valueScore") <= self.max_value_score
            if self.min_value_score is not None:
                mask &= cache.column("dataset_valueScore") >= self.min_value_score
            if self.underutilized_mode in ("ON", "OFF"):
                flag = cache.column("underutilized").astype(bool)
                mask &= flag if self.underutilized_mode == "ON" else ~flag
            if (self.min_alphacount is not None
                    and self.underutilized_mode != "ON"):
                mask &= cache.column("alphaCount") > self.min_alphacount
        return np.flatnonzero(mask)

    def categories_of(self, scope: dict, field_type: str,
                      sub_category: tuple[str, ...] | list[str] = (),
                      dataset: tuple[str, ...] | list[str] = ()) -> dict[str, int]:
        """The categories of one scope's archive, and how many fields each holds.

        The count is the number of rows of the archive that a draw may pick
        (see `drawable_positions`), so a category that holds fewer fields than
        the expression needs is visible here before the draw, not after it.

        The category of a field is a property of the SCOPE: it is read off the
        archive of (region, delay, universe) for one field type, so the same
        category holds different numbers of fields in different scopes, and a
        category that is absent from one scope is simply not in its list.

        The answer is kept for the run: the draw asks for it once per leaf and
        the answer does not change while the scope does.
        """
        memo_key = ("categories", self.cache.key(scope), field_type,
                    tuple(sub_category), tuple(dataset))
        kept = self._level_cache.get(memo_key)
        if kept is not None:
            return dict(kept)
        cache = self.cache.open(scope, field_type)
        positions = self.drawable_positions(cache, (), sub_category, dataset)
        categories = cache.column("categoryid")
        cache.close()
        if positions.size == 0:
            return {}
        names, counts = np.unique(categories[positions], return_counts=True)
        answer = {str(name): int(count) for name, count in zip(names, counts, strict=True)}
        self._keep(memo_key, answer)
        return dict(answer)

    def datasets_of(self, scope: dict, field_type: str,
                    category: str | None = None,
                    sub_category: tuple[str, ...] | list[str] = (),
                    dataset: tuple[str, ...] | list[str] = (),
                    exclude: set[str] | frozenset[str] = frozenset()) -> dict[str, int]:
        """The datasets one scope's archive holds, and how many fields each holds.

        `category` narrows the answer to the datasets of one category; None
        keeps every dataset of the scope. The count is the number of rows a
        draw may pick, so a dataset whose rows are all cut away by the
        value-score filters does not count as held.

        `exclude` holds the field ids that may not be drawn again. A dataset
        whose EVERY drawable field is excluded does not count as held: it
        has nothing left to offer a draw. That is what keeps the leaves of
        one expression apart when a dataset holds a single field.

        The dataset id is the key and the type is not part of it: the type
        is the archive the row was read from, and the caller knows which
        one it asked for.

        The answer is kept for the run, under the excluded ids as well: the
        exclusion is part of the answer, so two calls with the same exclusion
        are the same question.
        """
        memo_key = ("datasets", self.cache.key(scope), field_type, category,
                    tuple(sub_category), tuple(dataset), frozenset(exclude))
        kept = self._level_cache.get(memo_key)
        if kept is not None:
            return dict(kept)
        cache = self.cache.open(scope, field_type)
        positions = self.drawable_positions(cache, (), sub_category, dataset)
        datasets = cache.column("datasetid")
        categories = cache.column("categoryid")
        if exclude:
            ids = cache.column("fieldid")
            positions = positions[~np.isin(ids[positions], list(exclude))]
        cache.close()
        if positions.size == 0:
            return {}
        if category is not None:
            positions = positions[categories[positions] == category]
            if positions.size == 0:
                return {}
        names, counts = np.unique(datasets[positions], return_counts=True)
        answer = {str(name): int(count) for name, count in zip(names, counts, strict=True)}
        self._keep(memo_key, answer)
        return dict(answer)

    def subcategories_of(self, scope: dict, field_type: str,
                         category: str | None = None,
                         sub_category: tuple[str, ...] | list[str] = (),
                         dataset: tuple[str, ...] | list[str] = (),
                         exclude: set[str] | frozenset[str] = frozenset()) -> dict[str, int]:
        """The subcategories one scope's archive holds, and how many fields each holds.

        It is the level between the category and the dataset. The count is the
        number of rows a draw may pick, and `exclude` drops the field ids the
        leaves before this one took — a subcategory whose every field is
        excluded has nothing left to offer.

        The answer is kept for the run, under the excluded ids as well: the
        exclusion is part of the answer, so two calls with the same exclusion
        are the same question.
        """
        memo_key = ("subcategories", self.cache.key(scope), field_type, category,
                    tuple(sub_category), tuple(dataset), frozenset(exclude))
        kept = self._level_cache.get(memo_key)
        if kept is not None:
            return dict(kept)
        cache = self.cache.open(scope, field_type)
        positions = self.drawable_positions(cache, (), sub_category, dataset)
        subcategories = cache.column("subcategoryid")
        categories = cache.column("categoryid")
        if exclude:
            ids = cache.column("fieldid")
            positions = positions[~np.isin(ids[positions], list(exclude))]
        cache.close()
        if positions.size == 0:
            return {}
        if category is not None:
            positions = positions[categories[positions] == category]
            if positions.size == 0:
                return {}
        names, counts = np.unique(subcategories[positions], return_counts=True)
        answer = {str(name): int(count) for name, count in zip(names, counts, strict=True)}
        self._keep(memo_key, answer)
        return dict(answer)

    def _keep(self, memo_key, answer):
        """Keep `answer` under `memo_key`, dropping the oldest when it is full.

        The kept answers are the run's memory, so they are bounded. Dropping
        the oldest costs a recomputation, not a wrong answer.
        """
        self._level_cache[memo_key] = answer
        while len(self._level_cache) > const.CATALOG_MAX_KEPT_ANSWERS:
            self._level_cache.pop(next(iter(self._level_cache)))

    def sample_field_ids(
        self,
        region: str,
        delay: int,
        universe: str,
        data_type: str,
        n: int,
        seed: int | None = None,
        theme_field: tuple[str, ...] | list[str] = (),
        sub_category: tuple[str, ...] | list[str] = (),
        dataset: tuple[str, ...] | list[str] = (),
        exclude: set[str] | frozenset[str] = frozenset(),
    ) -> pd.DataFrame:
        """Draw `n` distinct fields at random from one scope's stored catalog.

        Returns one row per drawn field, carrying the ten columns of
        `DRAW_COLUMNS` — the field id, its type, description, category,
        subcategory, dataset and the dataset value score. The row order is the
        draw order, so the caller can pop fields off the front and still know
        which metadata belongs to which field.

        Every stored row already clears the coverage filter (`fetch_scope`
        applies it before writing); the value-score cuts, if set, are applied
        here by `drawable_positions`. Positions are drawn with `replace=False`; asking for
        more than the archive holds returns the whole archive instead of raising,
        because a smaller sample is still a valid answer.

        `theme_field` is a collection of `categoryid` values. Empty keeps the
        draw uniform over the whole archive, bit-exact with the draw before
        the filter existed. Non-empty restricts the draw to rows whose
        `categoryid` is in the theme field, still uniform over those rows: a
        category with more fields in the scope is drawn proportionally more
        often. A category absent from this scope and type matches no row and
        is skipped.

        `sub_category` and `dataset` narrow the draw the same way, one level
        deeper: the rows whose `subcategoryid` (resp. `datasetid`) is in the
        list. The three filters are independent and compose, so naming a
        dataset also narrows the category it belongs to.

        `seed=None` draws fresh entropy from the OS CSPRNG, so the sample is not
        anchored to any fixed constant; the seed actually used is returned with
        the draw (see `main`) and replays it bit-exact. The archive's `frame_id`
        is what pins the catalog the draw applies to: the same seed against a
        different snapshot selects different fields.

        `exclude` holds the field ids that may not be drawn again. It is what
        keeps the leaves of one expression distinct when each of them draws
        its own field: two leaves that drew the same id would read one field
        twice without meaning to.
        """
        scope = {"region": region, "delay": delay, "universe": universe}
        cache = self.cache.open(scope, data_type)
        if seed is None:
            seed = int.from_bytes(os.urandom(8), "big")
        positions = self.drawable_positions(cache, theme_field, sub_category, dataset)
        if exclude:
            ids = cache.column("fieldid")
            positions = positions[~np.isin(ids[positions], list(exclude))]
        picked = positions[
            np.random.default_rng(seed).choice(
                positions.size, size=min(n, positions.size), replace=False
            )
        ]
        frame = cache.take(picked, columns=DRAW_COLUMNS)
        cache.close()
        return frame

    def refresh(self, data: CatalogAPI | ScopeSource | None) -> bool:
        """Bring the scope snapshot back in line with the platform.

        The scope file is a snapshot of what the platform accepts, and it
        drifts: a region the platform has retired stays in the file until
        somebody edits it, and a run that draws it builds an alpha the
        platform then rejects with a 400. Reading the live scope list costs
        one read-only request and no login.

        The builder is told to read the file again, so the run draws from the
        scopes the platform has NOW — not from the ones the file held when
        the builder was made.

        `data` is None on an offline run: there is no session, so there is
        nothing to ask, and the snapshot stays as it is. An offline run
        therefore runs against a scope set that may be out of date, which is
        the price of not having a session to check it with.

        Returns True when the file was rewritten.
        """
        if data is None:
            return False
        changed = refresh_scopes_file(data, self.scopes_path)
        if changed:
            self.reload_scopes()
        return changed

    def run(self, data: BrainData | CatalogAPI | ScopeSource | None, scopes: list[dict] | None = None) -> list[tuple[str, int, int]]:
        """Bring the scopes in `scopes` onto disk, fetching the missing and expired ones.

        Without `scopes`, every scope of the catalog is brought up to date.
        With a narrowed list, the other scopes are left alone — an alpha can
        only draw from the run's pool, so refreshing the rest of the catalog
        would spend requests without changing the run. Returns one (scope key,
        eligible fields, pre-filter total) triple per scope handled.
        """
        totals = []

        # The scope snapshot is refreshed first, so a scope the platform has
        # just added is fetched here instead of being missing from the run,
        # and a scope it has retired is not fetched at all.
        self.refresh(data)

        wanted = self.scopes if scopes is None else scopes
        wanted_keys = {self.cache.key(scope) for scope in wanted}
        stale = {self.cache.key(s) for s in self.stale_scopes(wanted)}

        for scope in self.scopes:
            key = self.cache.key(scope)
            if key not in wanted_keys:
                continue
            paths = None if key in stale else self.cache.cached(scope)
            if paths is None:
                if data is None:
                    continue
                paths = self.fetch_scope(cast(BrainData, data), scope)

            n_eligible = 0
            catalog_total = 0

            for field_type in const.FIELD_TYPES:
                cache = ScopeCache(paths[field_type])
                n_eligible += cache.n_rows
                catalog_total = cache.catalog_total
                cache.close()

            totals.append((key, n_eligible, catalog_total))

        return totals

    def has_drawable(self, scope: dict) -> bool:
        """Whether the scope has any drawable MATRIX or VECTOR field.

        Used by `RunLogic.scope_pool` to prune scopes emptied by the draw's
        filters, so an alpha never draws a scope whose archives have nothing
        to offer. GROUP is excluded because it is not an alpha input.
        """
        for field_type in ("MATRIX", "VECTOR"):
            cache = self.cache.open(scope, field_type)
            try:
                if self.drawable_positions(cache).size:
                    return True
            finally:
                cache.close()
        return False
