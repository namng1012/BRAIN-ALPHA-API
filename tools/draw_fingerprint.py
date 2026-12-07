"""The fingerprint of what the catalog layer returns, over every cached scope.

The cache change must not move a single field id. This prints a hash of every
catalog answer that feeds a draw: the three level lookups, the pool sizes and
the sampled field ids under fixed seeds. Run it before and after the change;
the two outputs must be identical.

    uv run python tools/draw_fingerprint.py > /tmp/before.txt
"""

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml

from Functions.catalog.data import CatalogBuilder

SCOPES_PATH = Path(__file__).resolve().parent.parent / "config" / "scopes.yaml"


def scopes():
    data = yaml.safe_load(SCOPES_PATH.read_text())
    out = []
    for entry in data["scopes"]:
        for universe in entry.get("universes") or ():
            out.append({"region": entry["region"],
                        "delay": entry.get("delay", 1),
                        "universe": universe})
    return out


def main():
    builder = CatalogBuilder(min_coverage=0.0, refetch_stale=False)
    digest = hashlib.sha256()
    measured = 0
    for scope in scopes():
        for field_type in ("MATRIX", "VECTOR", "GROUP"):
            record = {
                "scope": scope,
                "field_type": field_type,
                "categories": builder.categories_of(scope, field_type),
                "datasets": builder.datasets_of(scope, field_type),
                "subcategories": builder.subcategories_of(scope, field_type),
                "datasets_in_category": builder.datasets_of(
                    scope, field_type, category="model"),
                "subcategories_in_category": builder.subcategories_of(
                    scope, field_type, category="model"),
                "excluded": builder.datasets_of(
                    scope, field_type, exclude={"model109", "other351"}),
            }
            for seed in (1, 2, 3):
                frame = builder.sample_field_ids(
                    scope["region"], scope["delay"], scope["universe"],
                    field_type, 5, seed=seed,
                )
                record[f"sample_{seed}"] = frame.to_dict("records")
            digest.update(json.dumps(record, sort_keys=True, default=str).encode())
            measured += 1
    print(f"records measured : {measured}")
    print(f"fingerprint      : {digest.hexdigest()}")


if __name__ == "__main__":
    main()
