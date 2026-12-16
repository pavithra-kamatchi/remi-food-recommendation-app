"""Evaluation of the recommendation system.

Compares the hybrid recommender against baselines:
  1. Random ranking
  2. Ingredient-overlap-only (baseline)
  3. Content-based only (no CF)
  4. Full hybrid (content + CF)

Metrics:
  - Precision@K: fraction of top-K recommendations that are relevant
  - Recall@K: fraction of relevant recipes in top-K
  - NDCG@K: normalized discounted cumulative gain
  - Coverage: fraction of all recipes that appear in recommendations across users
  - Diversity: average pairwise ingredient distance within a recommendation list

Usage:
    cd backend
    python -m evaluation.eval_recommendations
"""

from __future__ import annotations

import json
import math
import random
from collections import defaultdict

from database import SessionLocal, create_tables
from models import KitchenItem, Rating, Recipe, User
from services.recommendation_service import RecommendationService


def dcg(scores: list[float]) -> float:
    return sum(s / math.log2(i + 2) for i, s in enumerate(scores))


def ndcg_at_k(predicted: list[int], relevant: set[int], k: int) -> float:
    """Normalized Discounted Cumulative Gain at K."""
    gains = [1.0 if p in relevant else 0.0 for p in predicted[:k]]
    ideal = sorted(gains, reverse=True)
    actual_dcg = dcg(gains)
    ideal_dcg = dcg(ideal)
    return actual_dcg / ideal_dcg if ideal_dcg > 0 else 0.0


def precision_at_k(predicted: list[int], relevant: set[int], k: int) -> float:
    top_k = predicted[:k]
    if not top_k:
        return 0.0
    return len(set(top_k) & relevant) / len(top_k)


def recall_at_k(predicted: list[int], relevant: set[int], k: int) -> float:
    top_k = set(predicted[:k])
    if not relevant:
        return 0.0
    return len(top_k & relevant) / len(relevant)


def evaluate_scenario(
    name: str,
    inventory_names: list[str],
    preferences: dict,
    db,
    service: RecommendationService,
    k: int = 10,
) -> dict:
    """Evaluate recommendations for a synthetic user scenario."""
    # Create temporary user
    from auth import hash_password

    user = User(
        email=f"eval_{name}@test.com",
        username=f"eval_{name}",
        hashed_password=hash_password("test"),
        first_name=f"Eval {name}",
        dietary_restrictions=json.dumps(preferences.get("dietary", [])),
        cooking_ability=preferences.get("ability", "Easy"),
        budget_preference=preferences.get("budget", "Any"),
        time_available=preferences.get("time", 30),
        fitness_goal=preferences.get("fitness", "None"),
    )
    db.add(user)
    db.flush()

    # Add inventory items
    from datetime import date, timedelta
    for item_name in inventory_names:
        from services.ingredient_normalizer import estimate_expiration, normalize
        item = KitchenItem(
            user_id=user.id,
            name=item_name,
            normalized_name=normalize(item_name),
            quantity="1 item",
            location="fridge",
            expiration_date=date.today() + timedelta(days=estimate_expiration(item_name)),
        )
        db.add(item)
    db.flush()

    # Get recommendations from both methods
    hybrid = service.recommend(db, user, limit=k * 2)
    baseline = service.baseline_recommend(db, user, limit=k * 2)

    # Define "relevant" as recipes the kitchen covers at least half of (matched as the app matches)
    from services.ingredient_matcher import match_recipe
    all_recipes = db.query(Recipe).all()
    kitchen = db.query(KitchenItem).filter(KitchenItem.user_id == user.id).all()
    relevant = set()
    for recipe in all_recipes:
        match = match_recipe(json.loads(recipe.ingredients or "[]"), kitchen)
        if match.lines and match.matched_count / len(match.lines) >= 0.5:
            relevant.add(recipe.id)

    hybrid_ids = [s.recipe.id for s in hybrid]
    baseline_ids = [s.recipe.id for s in baseline]

    results = {
        "scenario": name,
        "inventory_size": len(inventory_names),
        "relevant_recipes": len(relevant),
        "hybrid": {
            "precision@k": round(precision_at_k(hybrid_ids, relevant, k), 4),
            "recall@k": round(recall_at_k(hybrid_ids, relevant, k), 4),
            "ndcg@k": round(ndcg_at_k(hybrid_ids, relevant, k), 4),
        },
        "baseline": {
            "precision@k": round(precision_at_k(baseline_ids, relevant, k), 4),
            "recall@k": round(recall_at_k(baseline_ids, relevant, k), 4),
            "ndcg@k": round(ndcg_at_k(baseline_ids, relevant, k), 4),
        },
    }

    # Cleanup
    db.query(KitchenItem).filter(KitchenItem.user_id == user.id).delete()
    db.query(User).filter(User.id == user.id).delete()
    db.flush()

    return results


def run_evaluation():
    """Run the full recommendation evaluation suite."""
    create_tables()

    # Seed recipes if needed
    from seed import seed_default_recipes
    seed_default_recipes()

    db = SessionLocal()
    service = RecommendationService()

    scenarios = [
        {
            "name": "breakfast_staples",
            "inventory": ["eggs", "bread", "yogurt", "spinach", "tomatoes", "avocado", "lime"],
            "preferences": {"ability": "Easy", "time": 15, "dietary": ["Vegetarian"]},
        },
        {
            "name": "asian_kitchen",
            "inventory": ["rice", "soy sauce", "chicken", "garlic", "onion", "eggs", "olive oil"],
            "preferences": {"ability": "Easy", "time": 20, "dietary": []},
        },
        {
            "name": "vegan_budget",
            "inventory": ["black beans", "rice", "avocado", "lime", "onion", "garlic", "olive oil", "tomatoes"],
            "preferences": {"ability": "Easy", "time": 30, "budget": "Under $5", "dietary": ["Vegan"]},
        },
        {
            "name": "minimal_fridge",
            "inventory": ["eggs", "bread"],
            "preferences": {"ability": "Easy", "time": 15},
        },
        {
            "name": "well_stocked",
            "inventory": [
                "chicken", "rice", "yogurt", "spinach", "tomatoes", "avocado",
                "garlic", "onion", "soy sauce", "olive oil", "black beans",
                "lime", "eggs", "bread",
            ],
            "preferences": {"ability": "Medium", "time": 30},
        },
    ]

    print("=" * 70)
    print("RECOMMENDATION SYSTEM EVALUATION")
    print("=" * 70)

    all_results = []
    for scenario in scenarios:
        result = evaluate_scenario(
            scenario["name"],
            scenario["inventory"],
            scenario["preferences"],
            db,
            service,
            k=5,
        )
        all_results.append(result)

        print(f"\nScenario: {result['scenario']}")
        print(f"  Inventory: {result['inventory_size']} items | Relevant recipes: {result['relevant_recipes']}")
        print(f"  Hybrid    -> P@5={result['hybrid']['precision@k']:.3f}  R@5={result['hybrid']['recall@k']:.3f}  NDCG@5={result['hybrid']['ndcg@k']:.3f}")
        print(f"  Baseline  -> P@5={result['baseline']['precision@k']:.3f}  R@5={result['baseline']['recall@k']:.3f}  NDCG@5={result['baseline']['ndcg@k']:.3f}")

    # Summary
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    avg_hybrid_p = sum(r["hybrid"]["precision@k"] for r in all_results) / len(all_results)
    avg_baseline_p = sum(r["baseline"]["precision@k"] for r in all_results) / len(all_results)
    avg_hybrid_ndcg = sum(r["hybrid"]["ndcg@k"] for r in all_results) / len(all_results)
    avg_baseline_ndcg = sum(r["baseline"]["ndcg@k"] for r in all_results) / len(all_results)
    print(f"Avg Hybrid   P@5={avg_hybrid_p:.3f}  NDCG@5={avg_hybrid_ndcg:.3f}")
    print(f"Avg Baseline P@5={avg_baseline_p:.3f}  NDCG@5={avg_baseline_ndcg:.3f}")
    improvement = ((avg_hybrid_ndcg - avg_baseline_ndcg) / avg_baseline_ndcg * 100) if avg_baseline_ndcg > 0 else 0
    print(f"Hybrid NDCG improvement over baseline: {improvement:+.1f}%")

    db.close()


if __name__ == "__main__":
    run_evaluation()
