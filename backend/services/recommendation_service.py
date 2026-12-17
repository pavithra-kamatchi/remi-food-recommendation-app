"""Hybrid recommendation engine: content-based filtering + collaborative filtering.

Content-based (TF-IDF):
  - Which kitchen item counts as which recipe line is decided by services/ingredient_matcher.py,
    a port of the iOS app's IngredientMatcher and RecipeAvailability, so the server and the app agree
    (whole names only; a specific variant satisfies its generic ingredient; amounts are compared and
    never counted twice)
  - Builds IDF vocabulary from all recipe ingredient lists (ingredient identities)
  - Ingredient match: 0.6 x TF-IDF cosine similarity between the kitchen and the recipe + 0.4 x the
    share of lines the kitchen covers (half credit for a line it has too little of)
  - Expiration urgency: the average, over the recipe's lines, of the urgency of the kitchen item each
    line uses (0 for a line the kitchen does not have)
  - Weights: ingredient match (0.30), expiration urgency (0.25), preference fit (0.20),
    time fit (0.08), difficulty fit (0.08), community popularity (0.09)
  - Each preference counts once: time and difficulty only in their own terms, budget and
    fitness goal in preference fit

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
from services.ingredient_matcher import HAVE, IMPLICIT, MISSING, NOT_ENOUGH, UNCERTAIN, RecipeMatch, identity, match_recipe

# Score for a fact the recipe does not state (cooking time, difficulty, price): between a match and the
# lowest mismatch, matching the iOS engine.
UNKNOWN_FIT = 0.5
LEVELS = {"Easy": 1, "Medium": 2, "Hard": 3}


def time_fit(minutes: int | None, available: int) -> float:
    """1 within the user's time, 0.4 up to twice it, 0 beyond (the only place time is scored)."""
    if minutes is None:
        return UNKNOWN_FIT
    if minutes <= available:
        return 1.0
    if minutes <= available * 2:
        return 0.4
    return 0.0


def difficulty_fit(ability: str | None, preferred: str) -> float:
    """1 at the user's level (or "Any"), 0.7 easier, 0.3 harder (the only place difficulty is scored)."""
    if preferred == "Any" or ability == preferred:
        return 1.0
    if ability is None:
        return UNKNOWN_FIT
    return 0.7 if LEVELS.get(ability, 2) <= LEVELS.get(preferred, 2) else 0.3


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

            content_val, matched, missing, insufficient, exp_score = content_scores[recipe.id]
            cfs = cf_scores.get(recipe.id, 0.0)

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

        results: list[ScoredRecipe] = []
        for recipe in recipes:
            match = match_recipe(json.loads(recipe.ingredients or "[]"), inventory)
            matched, missing, insufficient = self._line_names(match)
            overlap = match.matched_count / len(match.lines) if match.lines else 0.0

            results.append(ScoredRecipe(
                recipe=recipe,
                total_score=overlap,
                content_score=overlap,
                cf_score=0.0,
                expiration_score=0.0,
                matched_ingredients=matched,
                missing_ingredients=missing,
                insufficient_ingredients=insufficient,
            ))

        results.sort(key=lambda r: r.total_score, reverse=True)
        return results[:limit]

    # --- Content-Based Filtering ---

    def _content_based_scores(
        self,
        recipes: list[Recipe],
        inventory: list[KitchenItem],
        user: User,
    ) -> dict[int, tuple[float, list[str], list[str], list[str], float]]:
        """Compute the content-based score for each recipe.

        Returns {recipe_id: (score, matched, missing, insufficient, expiration urgency)}. Lines are matched
        as the app matches them: a line the kitchen has too little of is ``insufficient`` (half credit).
        """
        idf = self._build_idf(recipes)
        time_available = user.time_available or 30
        cooking_ability = user.cooking_ability or "Easy"

        scores: dict[int, tuple[float, list[str], list[str], list[str], float]] = {}

        for recipe in recipes:
            match = match_recipe(json.loads(recipe.ingredients or "[]"), inventory)
            ingredient_score = self._ingredient_match_score(inventory, match, idf)
            matched, missing, insufficient = self._line_names(match)

            # Expiration urgency
            urgency = self._expiration_urgency(inventory, recipe, match)

            # Preference fit
            pref_score = self._preference_fit(recipe, user)

            # Time and difficulty: scored here only, not again in preference fit
            time_score = time_fit(recipe.minutes, time_available)
            difficulty_score = difficulty_fit(recipe.ability, cooking_ability)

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

            scores[recipe.id] = (total, matched, missing, insufficient, urgency)

        return scores

    def _ingredient_match_score(self, inventory: list[KitchenItem], match: RecipeMatch, idf: dict[str, float]) -> float:
        """0.6 x TF-IDF cosine similarity + 0.4 x the share of lines covered, as in the iOS engine.

        A kitchen item used by a recipe line counts as that line's term (so "Basmati rice" counts as the
        recipe's "rice"); any other item counts as its own identity. Water counts as present.
        """
        term_for_item: dict[int, str] = {}
        for line in match.lines:
            for use in line.uses:
                term_for_item.setdefault(use.item_index, line.identity)
        inventory_terms = [term_for_item.get(i, identity(item.name or "")) for i, item in enumerate(inventory)]
        inventory_terms += [line.identity for line in match.lines if line.status == IMPLICIT]
        recipe_terms = [line.identity for line in match.lines]

        similarity = self._cosine_similarity(
            self._tfidf_vector(inventory_terms, idf), self._tfidf_vector(recipe_terms, idf)
        )
        if not match.lines:
            return similarity
        covered = sum(1.0 if line.status in (HAVE, IMPLICIT, UNCERTAIN) else 0.5 if line.status == NOT_ENOUGH else 0.0
                      for line in match.lines)
        return 0.6 * similarity + 0.4 * covered / len(match.lines)

    @staticmethod
    def _line_names(match: RecipeMatch) -> tuple[list[str], list[str], list[str]]:
        """(matched, missing, insufficient) ingredient names; water counts as matched."""
        matched = [line.identity for line in match.lines if line.status in (HAVE, IMPLICIT, UNCERTAIN)]
        missing = [line.identity for line in match.lines if line.status == MISSING]
        insufficient = [line.identity for line in match.lines if line.status == NOT_ENOUGH]
        return matched, missing, insufficient

    def _build_idf(self, recipes: list[Recipe]) -> dict[str, float]:
        """Build IDF vocabulary from all recipe ingredient lists."""
        total_docs = len(recipes)
        if total_docs == 0:
            return {}

        doc_freq: dict[str, int] = defaultdict(int)
        for recipe in recipes:
            ingredients = json.loads(recipe.ingredients or "[]")
            unique_terms = set(identity(ing) for ing in ingredients)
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

    def _expiration_urgency(self, inventory: list[KitchenItem], recipe: Recipe, match: RecipeMatch | None = None) -> float:
        """How much of the recipe is food that is about to expire, as in the iOS engine.

        Each recipe line scores the urgency of the most urgent kitchen item it uses (1 if it expires today,
        falling to 0 at 30 days; 0 when it uses none), and the score is the average over all of the
        recipe's lines. Using up a lot of the kitchen therefore beats touching a single expiring item.
        """
        if match is None:
            match = match_recipe(json.loads(recipe.ingredients or "[]"), inventory)
        if not match.lines:
            return 0.0
        urgency = [min(1.0, max(0.0, 1.0 - item.days_left / 30.0)) for item in inventory]
        return sum(max((urgency[use.item_index] for use in line.uses), default=0.0)
                   for line in match.lines) / len(match.lines)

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
        """Budget and, when the user has one, fitness goal. Time and difficulty have their own terms."""
        score = 0.0
        factors = 0

        # Budget
        factors += 1
        budget = user.budget_preference or "Any"
        if budget == "Any" or recipe.budget == budget:
            score += 1.0
        elif recipe.budget is None:
            score += UNKNOWN_FIT
        else:
            score += 0.5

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
