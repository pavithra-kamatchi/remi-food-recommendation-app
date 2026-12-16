"""Ingredient matching: whether a kitchen item can be used for a recipe line, and how kitchen amounts are
shared out between a recipe's lines (services/ingredient_matcher.py).

Compatibility cases come from data/ingredient-rules/test-cases.json, which the iOS IngredientMatchingTests
check too. The availability cases are the iOS RecipeAvailabilityTests with the same expected values.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from services import ingredient_matcher as M
from services.ingredient_matcher import HAVE, IMPLICIT, MISSING, NOT_ENOUGH, UNCERTAIN, VARIANT

ROOT = Path(__file__).resolve().parents[3]
CASES = json.loads((ROOT / "data/ingredient-rules/test-cases.json").read_text(encoding="utf-8"))


def item(item_id: int, name: str, quantity: str, days: int = 7) -> SimpleNamespace:
    return SimpleNamespace(id=item_id, name=name, quantity=quantity, days_left=days)


def statuses(match: M.RecipeMatch) -> list[str]:
    return [line.status for line in match.lines]


@pytest.mark.parametrize(("have", "need", "fit"), CASES["compatibility"])
def test_compatibility(have, need, fit):
    assert M.compatibility(have, need) == fit


def test_water_is_the_only_implicit_ingredient():
    assert M.is_implicit(M.identity("1 cup water"))
    for staple in ["salt", "pepper", "olive oil", "oil", "sugar", "flour"]:
        assert not M.is_implicit(M.identity(staple)), staple


def test_availability_follows_the_kitchen():
    recipe = ["2 chicken breasts", "1 bell pepper", "1 tsp salt"]
    empty = M.match_recipe(recipe, [])
    assert statuses(empty) == [MISSING, MISSING, MISSING] and empty.matched_count == 0
    some = M.match_recipe(recipe, [item(1, "Chicken breast", "2 pieces"), item(2, "Bell pepper", "1 whole")])
    assert statuses(some) == [HAVE, HAVE, MISSING] and some.matched_count == 2


def test_the_same_quantity_is_not_counted_twice():
    match = M.match_recipe(["4 eggs", "2 eggs"], [item(1, "Eggs", "5 eggs")])
    assert statuses(match) == [HAVE, NOT_ENOUGH]
    assert [use.consumed for use in match.lines[1].uses] == [1]


def test_amounts_combine_across_items_soonest_expiring_first():
    kitchen = [item(1, "Free-range eggs", "3 eggs", days=9), item(2, "Eggs", "2 eggs", days=3)]
    match = M.match_recipe(["4 eggs"], kitchen)
    assert statuses(match) == [HAVE]
    assert [kitchen[use.item_index].id for use in match.lines[0].uses] == [2, 1]
    assert [use.consumed for use in match.lines[0].uses] == [2, 2]


def test_water_is_implicit_but_staples_are_not():
    match = M.match_recipe(["1 cup water", "1 tsp salt", "Pepper", "1 tbsp olive oil"], [])
    assert statuses(match) == [IMPLICIT, MISSING, MISSING, MISSING]
    assert match.matched_count == 1 and match.kitchen_matched_count == 0


def test_different_units_are_uncertain_not_assumed():
    kitchen = [item(1, "Soy sauce", "1 bottle"), item(2, "Basmati rice", "1 bag"), item(3, "Baby spinach", "1 bag")]
    match = M.match_recipe(["2 tbsp soy sauce", "2 cups cooked rice", "Handful baby spinach"], kitchen)
    assert statuses(match) == [UNCERTAIN, UNCERTAIN, UNCERTAIN] and match.matched_count == 3
    assert match.lines[1].uses[0].compatibility == VARIANT


def test_distinct_ingredients_do_not_match():
    kitchen = [item(1, "Green onions", "1 bunch"), item(2, "Unsalted butter", "1 block"),
               item(3, "Coconut milk", "1 can"), item(4, "Rice", "1 bag")]
    match = M.match_recipe(["1 onion", "1 tsp salt", "1 cup milk", "1 cup basmati rice"], kitchen)
    assert statuses(match) == [MISSING, MISSING, MISSING, MISSING]


def test_juice_uses_whole_fruit_by_count():
    """'Juice of 2 limes' takes two limes from the kitchen; a bottle of juice cannot be compared, so it is
    usable but uncertain."""
    assert statuses(M.match_recipe(["Juice of 2 Limes"], [item(1, "Limes", "3 limes")])) == [HAVE]
    assert statuses(M.match_recipe(["Juice of 2 Limes"], [item(1, "Limes", "1 lime")])) == [NOT_ENOUGH]
    assert statuses(M.match_recipe(["Juice of 2 Limes"], [item(1, "Lime juice", "1 bottle")])) == [UNCERTAIN]
