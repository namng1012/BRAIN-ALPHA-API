"""Expression builds with recipe builders: registry, replay and anti-repeat."""

import pandas as pd

from Functions.generation import recipes_builders
from Functions.generation.expression_builder import ExpressionBuilder


def _builder():
    return ExpressionBuilder(None, pd.DataFrame(), (), 64, 2, 0)


def _tree_nodes(node):
    yield node
    for child in node["children"]:
        yield from _tree_nodes(child)


def test_recipe_builders_are_auto_registered_without_duplicates():
    for cls in (recipes_builders.UnaryRecipe, recipes_builders.BinaryRecipe,
                recipes_builders.GroupRecipe):
        static = tuple(value.__func__ for value in vars(cls).values()
                       if isinstance(value, staticmethod))
        assert cls.ALL == static
        assert len(cls.ALL) == len(set(cls.ALL))


def test_every_recipe_replays_its_expression_with_a_distinct_skeleton():
    builder = _builder()
    builder.group_id = "group_1"
    skeletons = set()
    all_recipes = (recipes_builders.UnaryRecipe.ALL
                   + recipes_builders.BinaryRecipe.ALL
                   + recipes_builders.GroupRecipe.ALL)
    for recipe in all_recipes:
        builder._used_signatures = set()
        node = recipe(builder, "f1", "f2", 20)
        assert ExpressionBuilder._replay(node, "group_1") == node["expression"]
        assert builder.operator_count(node["expression"]) <= builder.PLATFORM_OPERATOR_LIMIT
        skeleton = ("RECIPE", recipes_builders._skeleton(node))
        assert skeleton not in skeletons, recipe.__name__
        skeletons.add(skeleton)
    assert len(skeletons) == len(all_recipes)


def test_expression_builds_with_recipes_replay_and_respect_operator_limit(monkeypatch):
    monkeypatch.setattr(
        ExpressionBuilder, "_draw_group",
        lambda self, scope, field_meta: pd.DataFrame([{"fieldid": "group_1"}]),
    )
    picked = []
    original_pick = recipes_builders.pick

    def spy(builder, recipes, field_ids, d=None, budget=None, *, group_id=None):
        node = original_pick(builder, recipes, field_ids, d=d, budget=budget, group_id=group_id)
        if node is not None:
            picked.append(("RECIPE", recipes_builders._skeleton(node)))
        return node

    monkeypatch.setattr(recipes_builders, "pick", spy)
    builder = _builder()
    group_operators = set()
    for _ in range(50):
        before = len(picked)
        profile = builder.build(["f1", "f2"], ["MATRIX", "MATRIX"], 2)
        assert ExpressionBuilder.replicate(profile) == profile["expression"]
        assert profile["operator_count_effective"] <= builder.operator_limit
        build_skeletons = picked[before:]
        assert len(build_skeletons) == len(set(build_skeletons))
        for node in _tree_nodes(profile["tree"]):
            group_operators.update(op["name"] for op in node["operators"]
                                   if op["category"] == "GROUP")
    assert any(name in {"group_rank", "group_mean", "group_zscore",
                        "group_neutralize", "group_count", "group_backfill"}
               for name in group_operators)


def test_pick_commits_skeleton_only_when_a_recipe_is_accepted():
    builder = _builder()
    builder.group_id = "group_1"
    recipes = recipes_builders.GroupRecipe.ALL
    node = recipes_builders.pick(builder, recipes, ["f1"], d=20, budget=0)
    assert node is None
    assert not any(str(key[0]) == "RECIPE" for key in builder._used_signatures)

    accepted = recipes_builders.pick(builder, recipes, ["f1"], d=20, budget=64)
    assert accepted is not None
    skeleton = ("RECIPE", recipes_builders._skeleton(accepted))
    assert skeleton in builder._used_signatures
    same = [fn for fn in recipes
            if ("RECIPE", recipes_builders._skeleton(
                fn(builder, "f1", None, 20))) == skeleton]
    assert recipes_builders.pick(builder, same, ["f1"], d=20, budget=64) is None
