"""Performance workload for the expression builder.

Builds N real FASTEXPR expressions with the real `ExpressionBuilder`, so the
profile shows where the generation actually spends its time. The catalog is a
fake that serves every scope the same way — no disk, no network.

    uv run python tools/perf_workload.py 1500 build
"""

import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from Functions.generation.expression_builder import ExpressionBuilder


class FakeCatalog:
    """A catalog that serves every scope the same way. No disk, no network."""

    class FakeCache:
        @staticmethod
        def key(scope):
            return f"{scope['region']}_{scope['delay']}_{scope['universe']}"

        @staticmethod
        def open(scope, field_type):
            return type("Snapshot", (), {"n_rows": 100, "close": lambda self: None})()

    def __init__(self):
        self.cache = self.FakeCache()

    def drawable_positions(self, snapshot, theme_field, sub_category, dataset):
        return np.arange(100)

    def categories_of(self, scope, field_type, sub_category, dataset):
        return {"model": 100, "news": 40}

    def datasets_of(self, scope, field_type, category, sub_category, dataset, exclude=()):
        if category == "news":
            return {"news_set": 40}
        return {"model_set": 60, "risk_set": 30}

    def subcategories_of(self, scope, field_type, category, sub_category, dataset, exclude=()):
        if category == "news":
            return {"news_sub": 40}
        return {"model_sub": 60}

    def fields_of(self, scope, field_type, category, subcategory, dataset, exclude=None):
        return {"f1": 30, "f2": 30, "f3": 20}

    def sample_field_ids(self, region, delay, universe, data_type, n,
                         theme_field=None, sub_category=None, dataset=None, exclude=()):
        pd = globals()["pd"]
        ids = []
        for i in range(100):
            if f"{universe}_{data_type}_{i}" not in exclude:
                ids.append(f"{universe}_{data_type}_{i}")
        return pd.DataFrame({
            "fieldid": ids[:n],
            "categoryid": ["model"] * min(n, len(ids)),
        })


def make_builder():
    pool = {
        "regions": ["GLB"],
        "pairs_by_region": {"GLB": [{"region": "GLB", "delay": 1}]},
        "universes": ["TOP3000", "TOP500"],
        "universes_by_pair": {("GLB", 1): ["TOP3000", "TOP500"]},
    }
    return ExpressionBuilder(FakeCatalog(), pool, [], 14, 2, 1)


def build_loop(n):
    """Build synthetic expressions. Counts the builds that succeeded."""
    builder = make_builder()
    built = 0
    for _ in range(n):
        builder.build(["f1", "f2"], ["MATRIX", "MATRIX"])
    return built


def count_loop(n):
    """Count operators without building anything."""
    for _ in range(n):
        ExpressionBuilder.effective_operator_count({"expression": None})


def real_build_loop(n):
    """Build real expressions with the real builder. Counts the builds that
    succeeded; some draws raise because three leaves do not always fit into
    the operator budget."""
    builder = make_builder()
    built = 0
    for _ in range(n):
        try:
            types, ids, scope, rows = builder.draw_fields(3)
            if not ids:
                continue
            builder.build(ids, types, field_meta=rows, scope=scope)
            built += 1
        except ValueError:
            continue
    return built


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
    mode = sys.argv[2] if len(sys.argv) > 2 else "all"
    t0 = time.perf_counter()
    if mode == "all" or mode == "build":
        real_build_loop(n)
        dt = time.perf_counter() - t0
        print(f"real build {n} built: {dt:.3f}s")
    if mode == "all" or mode == "text":
        t1 = time.perf_counter()
        build_loop(n)
        print(f"code_text   {n} iters: {time.perf_counter() - t1:.3f}s")


if __name__ == "__main__":
    main()
