"""The rules that estimate cooking time, difficulty and price for TheMealDB recipes (tools/recipe_estimates.py)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

import recipe_estimates as R  # noqa: E402


@pytest.mark.parametrize(
    ("step", "minutes"),
    [
        ("Simmer for 20-30 minutes.", 25),
        ("Grill for 5 mins per side.", 10),
        ("Bake for 1 1/2 hours.", 90),
        ("Fry for 30 seconds.", 0.5),
        ("Leave to marinate overnight.", 480),
        ("Soak overnight, at least 8-10 hours.", 540),  # "overnight" is not added on top of a stated time
        ("Chill for 1 hr or up to 24 hrs.", 60),  # the longest it can wait is not how long it takes
        ("Heat the oil in a second pan.", None),  # "a second pan" is not a duration
        ("Season to taste.", None),
    ],
)
def test_stated_minutes(step, minutes):
    assert R.stated_minutes(step) == minutes


def test_untimed_methods_parallel_steps_and_preparation():
    pairs = [("2", "Chicken Breasts"), ("1 tsp", "Salt")]  # salt is a staple: no preparation time
    assert R.estimate_minutes(pairs, ["Cook the rice.", "Meanwhile, simmer the sauce for 20 minutes."]) == 15
    assert R.implicit_minutes("Mix the brown sugar and cinnamon.") == 0
    assert R.implicit_minutes("Let the baked cookies cool.") == 0
    assert R.implicit_minutes("Bake until golden.") == 25


def test_difficulty_counts_steps_ingredients_and_techniques_not_waiting():
    short = [("1", "Egg")] * 3
    assert R.estimate_ability(short, ["Mix.", "Chill for 12 hours."], 720) == "Easy"
    assert R.estimate_ability(short, ["Knead the dough.", "Leave to rise."], 90) == "Medium"
    long_steps = [f"Step {i}." for i in range(11)]
    assert R.estimate_ability([("1", "Egg")] * 10, long_steps + ["Knead the dough and roll it out."], 60) == "Hard"


def test_prices_use_weights_counts_and_slices():
    assert R.line_cost("500g", "Beef") == pytest.approx(6.0)
    assert R.line_cost("1/2 kg", "Chorizo") == pytest.approx(7.5)
    assert R.line_cost("2", "Chicken Breasts") == pytest.approx(4.0)
    assert R.line_cost("8 slices", "Prosciutto") == pytest.approx(3.2)
    assert R.line_cost("12", "King Prawns") == pytest.approx(4.8)
    assert R.line_cost("3", "Eggs") == pytest.approx(0.9)
    assert R.price_category("Chicken Stock").kind == "staple"
    assert R.price_category("Red Pepper").kind == "vegetable"
    assert R.price_category("Black Pepper").kind == "staple"
    assert [R.budget_band(c) for c in (4.99, 5, 14.99, 15)] == ["Under $5", "$5–$10", "$10–$15", "Over $15"]


def test_catalog_holds_the_rules_current_output():
    """catalog.json was rebuilt after the last change to the rules (python3 tools/build_mealdb_catalog.py)."""
    records = json.loads((ROOT / "data/recipe-catalog/themealdb/catalog.json").read_text(encoding="utf-8"))
    for record in records:
        pairs = [(line["measure"], line["name"]) for line in record["ingredients"]]
        guess = R.estimate(pairs, record["instructions"])
        assert (record["minutes"], record["ability"], record["budget"]) == (
            guess["minutes"], guess["ability"], guess["budget"]), record["key"]
