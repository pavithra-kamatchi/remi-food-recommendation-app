"""The content-based score counts each preference once (backend/services/recommendation_service.py)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from services.recommendation_service import RecommendationService, difficulty_fit, time_fit

USER = SimpleNamespace(time_available=30, cooking_ability="Easy", budget_preference="Under $5", fitness_goal="None")


def _recipe(rid: int, minutes: int, ability: str) -> SimpleNamespace:
    return SimpleNamespace(id=rid, ingredients=json.dumps(["2 eggs"]), minutes=minutes, ability=ability,
                           budget="Under $5", dietary="[]", vote_total=0)


def test_fits():
    assert [time_fit(m, 30) for m in (30, 60, 61, None)] == [1.0, 0.4, 0.0, 0.5]
    assert difficulty_fit("Medium", "Medium") == 1.0
    assert difficulty_fit("Easy", "Medium") == 0.7
    assert difficulty_fit("Hard", "Medium") == 0.3
    assert difficulty_fit("Hard", "Any") == 1.0
    assert difficulty_fit(None, "Easy") == 0.5


def test_time_and_difficulty_are_counted_once():
    service = RecommendationService()
    recipes = [_recipe(1, 20, "Easy"), _recipe(2, 120, "Easy"), _recipe(3, 20, "Hard")]
    scores = service._content_based_scores(recipes, [], USER)
    base, slow, hard = (scores[i][0] for i in (1, 2, 3))
    assert base - slow == pytest.approx(service.W_TIME * 1.0)
    assert base - hard == pytest.approx(service.W_DIFFICULTY * 0.7)
    assert {service._preference_fit(r, USER) for r in recipes} == {1.0}, "preference fit ignores time and difficulty"


def _item(name: str, days_left: int) -> SimpleNamespace:
    return SimpleNamespace(name=name, quantity="", days_left=days_left)


def test_urgency_is_the_share_of_the_recipe_that_is_expiring():
    service = RecommendationService()
    kitchen = [_item("Spinach", 0), _item("Eggs", 15), _item("Tomatoes", 45)]
    recipe = SimpleNamespace(ingredients=json.dumps(["1 bag spinach", "2 eggs", "2 tomatoes", "1 lemon"]))
    # spinach 1.0, eggs 0.5, tomatoes 0 (more than 30 days), lemon 0 (not in the kitchen); 4 lines
    assert service._expiration_urgency(kitchen, recipe) == pytest.approx(1.5 / 4)
    assert service._expiration_urgency([_item("Spinach", -3)], recipe) == pytest.approx(1 / 4), "expired caps at 1"


def test_using_more_of_the_kitchen_beats_one_expiring_item():
    service = RecommendationService()
    kitchen = [_item("Spinach", 2), _item("Eggs", 10), _item("Onion", 14), _item("Tomatoes", 5)]
    one_item = SimpleNamespace(id=1, ingredients=json.dumps(["2 eggs", "1 cup flour", "1 cup milk", "1 tbsp sugar",
                                                             "1 tsp baking powder", "2 tbsp butter"]),
                               minutes=10, ability="Easy", budget="Under $5", dietary="[]", vote_total=0)
    most = SimpleNamespace(id=2, ingredients=json.dumps(["1 bag spinach", "2 eggs", "1 onion", "2 tomatoes",
                                                         "1 tsp cumin", "1 cup rice"]),
                           minutes=10, ability="Easy", budget="Under $5", dietary="[]", vote_total=0)
    scores = service._content_based_scores([one_item, most], kitchen, USER)
    assert scores[2][0] > scores[1][0]
    assert service._expiration_urgency(kitchen, most) > service._expiration_urgency(kitchen, one_item)
