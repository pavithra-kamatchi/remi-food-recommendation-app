"""Hybrid recommendation engine: content-based filtering + collaborative filtering.

Content-based (TF-IDF):
  - Builds IDF vocabulary from all recipe ingredient lists
  - Computes cosine similarity between user's inventory and recipe ingredients
  - Quantity-aware matching: uses unit_conversion.has_enough to check whether the
    user actually has sufficient quantity, not just the right ingredient name
  - Weights: ingredient match (0.35), expiration urgency (0.25),
    preference fit (0.20), time fit (0.10), difficulty fit (0.10)

Collaborative filtering (user-based):
  - Builds user-item rating matrix from the ratings table
  - Finds similar users via cosine similarity on shared ratings
  - Predicts unrated recipe scores from similar users' ratings

Hybrid combination: 0.6 * content + 0.4 * collaborative
(Falls back to pure content-based for new users with no ratings.)
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy.orm import Session

from models import KitchenItem, Rating, Recipe, User
from services.ingredient_normalizer import normalize, parse
from services.unit_conversion import has_enough, unit_category

# Preference score for a fact the recipe's source does not give (cooking time, difficulty, price):
# halfway between a match and a mismatch, matching the iOS engine.
UNKNOWN_FIT = 0.5


@dataclass
class ScoredRecipe:
    recipe: Recipe
    total_score: float
    content_score: float
    cf_score: float
    expiration_score: float
    matched_ingredients: list[str]
    missing_ingredients: list[str]
    insufficient_ingredients: list[str]


def _check_quantity(inv_item: KitchenItem, recipe_ingredient: str) -> bool | None:
    """Check whether a kitchen item has enough quantity for a recipe ingredient.

    Returns True (enough), False (not enough), or None (can't compare units).
    """
    inv_parsed = parse(inv_item.quantity)
    rec_parsed = parse(recipe_ingredient)

    if inv_parsed.quantity is None or rec_parsed.quantity is None:
        return None  # can't tell
    if inv_parsed.unit is None or rec_parsed.unit is None:
        # Both are bare numbers: compare directly
        if inv_parsed.unit is None and rec_parsed.unit is None:
            return inv_parsed.quantity >= rec_parsed.quantity
        return None

    ingredient_name = normalize(inv_item.name)
    return has_enough(
        inv_parsed.quantity, inv_parsed.unit,
        rec_parsed.quantity, rec_parsed.unit,
        ingredient=ingredient_name,
    )


class RecommendationService:
    """Generates personalized recipe recommendations."""

    # Weight constants for the Linear Combination Scoring model
    W_INGREDIENT = 0.30
    W_EXPIRATION = 0.25
    W_PREFERENCE = 0.20
    W_TIME = 0.08
    W_DIFFICULTY = 0.08
    W_POPULARITY = 0.09  # community vote popularity

    # Hybrid blend
    CONTENT_WEIGHT = 0.6
    CF_WEIGHT = 0.4

    def recommend(
        self,
        db: Session,
        user: User,
        limit: int = 20,
    ) -> list[ScoredRecipe]:
        """Generate ranked recommendations for the user."""
        inventory = db.query(KitchenItem).filter(KitchenItem.user_id == user.id).all()
        recipes = db.query(Recipe).all()
        all_ratings = db.query(Rating).all()

        # Content-based scores
        content_scores = self._content_based_scores(recipes, inventory, user)

        # Collaborative filtering scores
        cf_scores = self._collaborative_scores(user.id, recipes, all_ratings)

        # Combine and rank
        results: list[ScoredRecipe] = []
        dietary = json.loads(user.dietary_restrictions or "[]")

        for recipe in recipes:
            # Hard constraint: dietary restrictions
            if not self._passes_dietary(recipe, dietary):
                continue

            cs = content_scores.get(recipe.id, (0.0, [], [], []))
            cfs = cf_scores.get(recipe.id, 0.0)

            content_val = cs[0]
            matched = cs[1]
            missing = cs[2]
            insufficient = cs[3] if len(cs) > 3 else []

            # Expiration urgency (part of content score breakdown)
            exp_score = self._expiration_urgency(inventory, recipe)

            # Hybrid combination
            if cf_scores:
                total = self.CONTENT_WEIGHT * content_val + self.CF_WEIGHT * cfs
            else:
                total = content_val  # Cold start: pure content-based

            results.append(ScoredRecipe(
                recipe=recipe,
                total_score=total,
                content_score=content_val,
                cf_score=cfs,
                expiration_score=exp_score,
                matched_ingredients=matched,
                missing_ingredients=missing,
                insufficient_ingredients=insufficient,
            ))

        results.sort(key=lambda r: r.total_score, reverse=True)
        return results[:limit]

    def baseline_recommend(
        self,
        db: Session,
        user: User,
        limit: int = 20,
    ) -> list[ScoredRecipe]:
        """Simple baseline: rank by ingredient overlap only (for evaluation comparison)."""
        inventory = db.query(KitchenItem).filter(KitchenItem.user_id == user.id).all()
        recipes = db.query(Recipe).all()
        inv_names = {normalize(i.name) for i in inventory}

        results: list[ScoredRecipe] = []
        for recipe in recipes:
            ingredients = json.loads(recipe.ingredients or "[]")
            rec_names = [normalize(ing) for ing in ingredients]
            matched = [n for n in rec_names if n in inv_names]
            missing = [n for n in rec_names if n not in inv_names]
            overlap = len(matched) / len(rec_names) if rec_names else 0.0

            results.append(ScoredRecipe(
                recipe=recipe,
                total_score=overlap,
                content_score=overlap,
                cf_score=0.0,
                expiration_score=0.0,
                matched_ingredients=matched,
                missing_ingredients=missing,
                insufficient_ingredients=[],
            ))

        results.sort(key=lambda r: r.total_score, reverse=True)
        return results[:limit]

    # --- Content-Based Filtering ---

    def _content_based_scores(
        self,
        recipes: list[Recipe],
        inventory: list[KitchenItem],
        user: User,
    ) -> dict[int, tuple[float, list[str], list[str], list[str]]]:
        """Compute content-based score for each recipe.

        Returns {recipe_id: (score, matched, missing, insufficient)}.
        Quantity-aware: an ingredient the user has but not enough of counts as
        ``insufficient`` (partial credit) rather than ``matched``.
        """
        idf = self._build_idf(recipes)
        inv_terms = [normalize(item.name) for item in inventory]
        inv_set = set(inv_terms)
        inv_vector = self._tfidf_vector(inv_terms, idf)
        # Build a lookup: normalized name -> list of inventory items
        inv_by_name: dict[str, list[KitchenItem]] = defaultdict(list)
        for item in inventory:
            inv_by_name[normalize(item.name)].append(item)

        time_available = user.time_available or 30
        cooking_ability = user.cooking_ability or "Easy"

        scores: dict[int, tuple[float, list[str], list[str], list[str]]] = {}

        for recipe in recipes:
            ingredients = json.loads(recipe.ingredients or "[]")
            rec_terms = [normalize(ing) for ing in ingredients]
            rec_vector = self._tfidf_vector(rec_terms, idf)

            # TF-IDF cosine similarity
            ingredient_score = self._cosine_similarity(inv_vector, rec_vector)

            # Quantity-aware match tracking
            matched: list[str] = []
            missing: list[str] = []
            insufficient: list[str] = []

            for raw_ing, norm_name in zip(ingredients, rec_terms):
                if norm_name not in inv_set:
                    missing.append(norm_name)
                    continue
                # Check quantity
                items_for_name = inv_by_name.get(norm_name, [])
                if not items_for_name:
                    missing.append(norm_name)
                    continue
                enough = _check_quantity(items_for_name[0], raw_ing)
                if enough is False:
                    insufficient.append(norm_name)
                else:
                    # True or None (can't tell) both count as matched
                    matched.append(norm_name)

            # Adjust ingredient score: insufficient items get partial credit (0.5)
            if rec_terms:
                n_total = len(rec_terms)
                qty_score = (len(matched) + 0.5 * len(insufficient)) / n_total
                # Blend TF-IDF similarity with quantity-aware overlap
                ingredient_score = 0.6 * ingredient_score + 0.4 * qty_score

            # Expiration urgency
            urgency = self._expiration_urgency(inventory, recipe)

            # Preference fit
            pref_score = self._preference_fit(recipe, user)

            # Time fit
            if recipe.minutes is None:
                time_score = (1.0 + 0.3) / 2  # the source gives no cooking time
            else:
                time_score = 1.0 if recipe.minutes <= time_available else 0.3

            # Difficulty fit
            levels = {"Easy": 1, "Medium": 2, "Hard": 3}
            user_level = levels.get(cooking_ability, 2)
            recipe_level = levels.get(recipe.ability, 2)
            if recipe.ability is None:
                difficulty_score = (1.0 + 0.5) / 2  # the source gives no difficulty
            else:
                difficulty_score = 1.0 if recipe_level <= user_level else 0.5

            # Community popularity score (log-scaled net votes, 0-1)
            popularity = self._popularity_score(recipe)

            # Weighted sum
            total = (
                self.W_INGREDIENT * ingredient_score
                + self.W_EXPIRATION * urgency
                + self.W_PREFERENCE * pref_score
                + self.W_TIME * time_score
                + self.W_DIFFICULTY * difficulty_score
                + self.W_POPULARITY * popularity
            )

            scores[recipe.id] = (total, matched, missing, insufficient)

        return scores

    def _build_idf(self, recipes: list[Recipe]) -> dict[str, float]:
        """Build IDF vocabulary from all recipe ingredient lists."""
        total_docs = len(recipes)
        if total_docs == 0:
            return {}

        doc_freq: dict[str, int] = defaultdict(int)
        for recipe in recipes:
            ingredients = json.loads(recipe.ingredients or "[]")
            unique_terms = set(normalize(ing) for ing in ingredients)
            for term in unique_terms:
                doc_freq[term] += 1

        return {
            term: math.log(total_docs / df)
            for term, df in doc_freq.items()
        }

    def _tfidf_vector(self, terms: list[str], idf: dict[str, float]) -> dict[str, float]:
        """Compute TF-IDF vector for a list of terms."""
        if not terms:
            return {}

        total = len(terms)
        tf: dict[str, int] = defaultdict(int)
        for t in terms:
            tf[t] += 1

        return {
            term: (count / total) * idf.get(term, 1.0)
            for term, count in tf.items()
        }

    def _cosine_similarity(self, a: dict[str, float], b: dict[str, float]) -> float:
        """Cosine similarity between two sparse vectors."""
        if not a or not b:
            return 0.0

        dot = sum(a.get(k, 0) * b.get(k, 0) for k in set(a) | set(b))
        norm_a = math.sqrt(sum(v * v for v in a.values()))
        norm_b = math.sqrt(sum(v * v for v in b.values()))

        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    def _expiration_urgency(self, inventory: list[KitchenItem], recipe: Recipe) -> float:
        """Score based on how soon matching ingredients expire (higher = more urgent)."""
        ingredients = json.loads(recipe.ingredients or "[]")
        rec_terms = [normalize(ing) for ing in ingredients]

        urgency_sum = 0.0
        match_count = 0

        for item in inventory:
            normalized = normalize(item.name)
            if normalized in rec_terms:
                # Items expiring sooner get higher urgency
                days = item.days_left
                urgency = max(0.0, 1.0 - days / 30.0)
                urgency_sum += urgency
                match_count += 1

        if match_count == 0:
            return 0.0
        return urgency_sum / match_count

    def _popularity_score(self, recipe: Recipe) -> float:
        """Score based on community votes. Log-scaled to 0-1 range.

        A recipe with 0 net votes scores 0.5; positive votes push towards 1.0,
        negative towards 0.0. Uses log(1 + |net|) for diminishing returns.
        """
        net = recipe.vote_total
        if net == 0:
            return 0.5
        # log1p gives diminishing returns; cap at ~50 net votes → ~1.0
        magnitude = math.log1p(abs(net)) / math.log1p(50)
        magnitude = min(1.0, magnitude)
        return 0.5 + (0.5 * magnitude if net > 0 else -0.5 * magnitude)

    def _preference_fit(self, recipe: Recipe, user: User) -> float:
        """Score how well a recipe matches user preferences."""
        score = 0.0
        factors = 0

        # Cooking ability
        factors += 1
        cooking_ability = user.cooking_ability or "Easy"
        if cooking_ability == "Any" or recipe.ability == cooking_ability:
            score += 1.0
        elif recipe.ability is None:
            score += UNKNOWN_FIT
        else:
            levels = {"Easy": 1, "Medium": 2, "Hard": 3}
            if levels.get(recipe.ability, 2) <= levels.get(cooking_ability, 2):
                score += 0.7
            else:
                score += 0.3

        # Budget
        factors += 1
        budget = user.budget_preference or "Any"
        if budget == "Any" or recipe.budget == budget:
            score += 1.0
        elif recipe.budget is None:
            score += UNKNOWN_FIT
        else:
            score += 0.5

        # Time
        factors += 1
        time_available = user.time_available or 30
        if recipe.minutes is None:
            score += UNKNOWN_FIT
        elif recipe.minutes <= time_available:
            score += 1.0
        elif recipe.minutes <= time_available * 2:
            score += 0.4

        # Fitness goal
        fitness = user.fitness_goal or "None"
        if fitness != "None":
            factors += 1
            dietary = json.loads(recipe.dietary or "[]")
            if fitness == "High protein":
                score += 1.0 if "High protein" in dietary else 0.5
            elif fitness == "Low carb":
                score += 0.8 if ("Low carb" in dietary or "Gluten-free" in dietary) else 0.4
            elif fitness == "Low calorie":
                score += 0.7 if ("Low calorie" in dietary or "Vegetarian" in dietary) else 0.5
            else:
                score += 0.5

        return score / factors if factors > 0 else 0.5

    def _passes_dietary(self, recipe: Recipe, restrictions: list[str]) -> bool:
        """Check if recipe satisfies all dietary hard constraints."""
        if not restrictions:
            return True
        dietary = json.loads(recipe.dietary or "[]")
        return all(r in dietary for r in restrictions)

    # --- Collaborative Filtering ---

    def _collaborative_scores(
        self,
        user_id: int,
        recipes: list[Recipe],
        ratings: list[Rating],
    ) -> dict[int, float]:
        """User-based collaborative filtering with cosine similarity."""
        # Build user-item matrix
        user_ratings: dict[int, dict[int, float]] = defaultdict(dict)
        for r in ratings:
            user_ratings[r.user_id][r.recipe_id] = r.score

        my_ratings = user_ratings.get(user_id)
        if not my_ratings or len(user_ratings) < 2:
            return {}  # Cold start

        # Find similar users
        similarities: list[tuple[int, float, dict[int, float]]] = []
        for other_id, other_ratings in user_ratings.items():
            if other_id == user_id:
                continue
            sim = self._user_cosine_similarity(my_ratings, other_ratings)
            if sim > 0:
                similarities.append((other_id, sim, other_ratings))

        if not similarities:
            return {}

        # Predict scores for unrated recipes
        scores: dict[int, float] = {}
        for recipe in recipes:
            if recipe.id in my_ratings:
                continue
            numerator = 0.0
            denominator = 0.0
            for _, sim, other_ratings in similarities:
                if recipe.id in other_ratings:
                    numerator += sim * other_ratings[recipe.id]
                    denominator += abs(sim)
            if denominator > 0:
                # Normalize to 0-1 range (ratings are 1-5)
                scores[recipe.id] = (numerator / denominator) / 5.0

        return scores

    def _user_cosine_similarity(self, a: dict[int, float], b: dict[int, float]) -> float:
        """Cosine similarity between two users based on shared ratings."""
        shared = set(a.keys()) & set(b.keys())
        if len(shared) < 2:
            return 0.0

        dot = sum(a[k] * b[k] for k in shared)
        norm_a = math.sqrt(sum(a[k] ** 2 for k in shared))
        norm_b = math.sqrt(sum(b[k] ** 2 for k in shared))

        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)


# Singleton instance
recommendation_service = RecommendationService()
