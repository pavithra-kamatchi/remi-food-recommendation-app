"""Seed the database with default recipes and optionally from RecipeNLG dataset.

Usage:
    python seed.py                     # seed default recipes only
    python seed.py --dataset PATH      # also load from RecipeNLG CSV
    python seed.py --dataset PATH -n 5000  # load 5000 recipes from dataset
"""

from __future__ import annotations

import csv
import json
import logging
import random
import re
import sys
from pathlib import Path

from database import SessionLocal, create_tables
from models import Recipe

logger = logging.getLogger(__name__)

# The 13 original recipes, matching MockData.sampleRecipes in the iOS app. Each is stored with the
# key the app uses for it ("recipe:<name>").
DEFAULT_RECIPES = [
    {
        "name": "Creamy spinach toast",
        "cuisine": "Everyday",
        "minutes": 12,
        "ability": "Easy",
        "budget": "Under $5",
        "dietary": ["Vegetarian"],
        "ingredients": ["2 slices sourdough", "1 bag baby spinach", "1/2 cup Greek yogurt", "2 eggs", "1 tsp chilli flakes"],
        "instructions": [
            "Toast the sourdough until golden and crisp.",
            "Wilt the spinach in a nonstick pan over medium heat for 2-3 minutes.",
            "Season the yogurt, then spread it generously over each toast.",
            "Top with spinach and a soft egg. Finish with chilli flakes.",
        ],
        "author_name": "Maya",
        "author_year": "2nd year",
        "quote": "My go-to after a late lecture\u2014quick, comforting, and only one pan.",
    },
    {
        "name": "Avocado breakfast bowl",
        "cuisine": "Fresh",
        "minutes": 10,
        "ability": "Easy",
        "budget": "$5\u2013$10",
        "dietary": ["Vegetarian", "Gluten-free"],
        "ingredients": ["1 ripe avocado", "2 eggs", "1/2 punnet tomatoes", "1/2 cup Greek yogurt", "Handful baby spinach", "1 fresh lime"],
        "instructions": [
            "Boil the eggs for 7 minutes, then cool and peel.",
            "Slice the avocado and cherry tomatoes.",
            "Spoon the yogurt into a bowl and add the spinach.",
            "Arrange everything on top and finish with lime, salt and pepper.",
        ],
        "author_name": "Noah",
        "author_year": "1st year",
        "quote": "Fresh, filling and easy to make before a morning seminar.",
    },
    {
        "name": "Tomato & egg skillet",
        "cuisine": "One pan",
        "minutes": 18,
        "ability": "Easy",
        "budget": "Under $5",
        "dietary": ["Vegetarian", "Gluten-free", "Dairy-free", "No nuts"],
        "ingredients": ["4 eggs", "1 punnet tomatoes", "Handful baby spinach", "2 slices sourdough"],
        "instructions": [
            "Halve the tomatoes and cook in a covered skillet for 6 minutes.",
            "Stir in the spinach and season well.",
            "Make four wells and crack in the eggs.",
            "Cover and cook for 5-7 minutes. Serve with toasted sourdough.",
        ],
        "author_name": "Priya",
        "author_year": "3rd year",
        "quote": "Warm, simple and perfect when the tomatoes need using up.",
    },
    {
        "name": "Garlic chicken stir-fry",
        "cuisine": "Asian",
        "minutes": 20,
        "ability": "Easy",
        "budget": "$5\u2013$10",
        "dietary": ["Dairy-free", "No nuts"],
        "ingredients": ["2 chicken breasts", "3 cloves garlic", "2 tbsp soy sauce", "1 cup basmati rice", "1 tbsp olive oil", "1 bell pepper"],
        "instructions": [
            "Cook the rice according to package directions.",
            "Slice the chicken into thin strips and mince the garlic.",
            "Heat oil in a wok or large pan over high heat. Sear the chicken for 4-5 minutes.",
            "Add garlic and soy sauce, toss for 1 minute. Serve over rice.",
        ],
        "author_name": "Leo",
        "author_year": "2nd year",
        "quote": "My quick weeknight dinner\u2014protein and rice, done in 20 min.",
    },
    {
        "name": "Black bean tacos",
        "cuisine": "Mexican",
        "minutes": 15,
        "ability": "Easy",
        "budget": "Under $5",
        "dietary": ["Vegetarian", "Vegan", "Dairy-free", "No nuts"],
        "ingredients": ["1 can black beans", "1 ripe avocado", "1 lime", "1/2 onion", "4 corn tortillas", "1/2 cup cilantro"],
        "instructions": [
            "Drain and rinse the black beans, then warm in a pan with cumin and salt.",
            "Dice the onion and avocado. Squeeze lime over the avocado.",
            "Warm the tortillas in a dry pan for 30 seconds each side.",
            "Assemble: beans, avocado, onion, cilantro. Squeeze more lime on top.",
        ],
        "author_name": "Sofia",
        "author_year": "3rd year",
        "quote": "The ultimate struggle meal\u2014$3 and you eat like royalty.",
    },
    {
        "name": "One-pan fried rice",
        "cuisine": "Asian",
        "minutes": 15,
        "ability": "Easy",
        "budget": "Under $5",
        "dietary": ["Dairy-free"],
        "ingredients": ["2 cups cooked basmati rice", "2 eggs", "2 tbsp soy sauce", "1 tbsp olive oil", "1/2 onion", "1 cup frozen peas", "2 green onions"],
        "instructions": [
            "Heat oil in a large pan or wok over high heat.",
            "Scramble the eggs and set aside. Saut\u00e9 the diced onion for 2 minutes.",
            "Add the rice and soy sauce, stir-fry for 3-4 minutes until slightly crispy.",
            "Mix in the peas and eggs. Top with sliced green onions.",
        ],
        "author_name": "Jake",
        "author_year": "1st year",
        "quote": "Leftover rice + whatever's in the fridge = best meal ever.",
    },
    {
        "name": "Chicken & rice bowl",
        "cuisine": "Mediterranean",
        "minutes": 25,
        "ability": "Medium",
        "budget": "$5\u2013$10",
        "dietary": ["Gluten-free", "No nuts"],
        "ingredients": ["1 chicken breast", "1 cup basmati rice", "1/2 cup Greek yogurt", "Handful cherry tomatoes", "Handful baby spinach", "2 cloves garlic", "1 cucumber", "1 tsp paprika"],
        "instructions": [
            "Cook the rice. Season and grill the chicken for 6-7 min per side.",
            "Make the sauce: mix yogurt with minced garlic, salt, and lemon.",
            "Dice the tomatoes and cucumber. Let the chicken rest, then slice.",
            "Bowl it up: rice, chicken, veggies, spinach, drizzle with yogurt sauce.",
        ],
        "author_name": "Amara",
        "author_year": "2nd year",
        "quote": "Meal prep Sunday staple. Make a double batch and eat all week.",
    },
    {
        "name": "Spinach & garlic pasta",
        "cuisine": "Italian",
        "minutes": 20,
        "ability": "Easy",
        "budget": "Under $5",
        "dietary": ["Vegetarian", "Vegan", "Dairy-free"],
        "ingredients": ["200g spaghetti", "1 bag baby spinach", "4 cloves garlic", "2 tbsp olive oil", "1/2 lemon", "Chilli flakes"],
        "instructions": [
            "Cook the spaghetti in salted boiling water until al dente. Reserve 1 cup pasta water.",
            "Slice garlic thinly and saut\u00e9 in olive oil over low heat until golden.",
            "Add spinach and toss until wilted. Season with chilli flakes.",
            "Toss with pasta and a splash of pasta water. Finish with lemon juice.",
        ],
        "author_name": "Emma",
        "author_year": "3rd year",
        "quote": "Five-dollar dinner that tastes like a restaurant made it.",
    },
    {
        "name": "Egg fried rice with lime",
        "cuisine": "Asian fusion",
        "minutes": 12,
        "ability": "Easy",
        "budget": "Under $5",
        "dietary": ["Dairy-free", "Vegetarian"],
        "ingredients": ["2 cups cooked rice", "2 eggs", "1 tbsp soy sauce", "1 lime", "1 tbsp olive oil", "1 green onion"],
        "instructions": [
            "Heat oil in a wok over high heat.",
            "Scramble eggs, then push to one side. Add rice and soy sauce.",
            "Stir-fry together for 3 minutes until rice is hot and slightly crispy.",
            "Squeeze lime over the top and garnish with sliced green onions.",
        ],
        "author_name": "Mia",
        "author_year": "1st year",
        "quote": "Added lime to fried rice on a whim and never looked back.",
    },
    {
        "name": "Greek yogurt chicken marinade",
        "cuisine": "Mediterranean",
        "minutes": 30,
        "ability": "Medium",
        "budget": "$5\u2013$10",
        "dietary": ["Gluten-free", "No nuts"],
        "ingredients": ["2 chicken breasts", "1/2 cup Greek yogurt", "3 cloves garlic", "1 lemon", "1 tbsp olive oil", "1 tsp cumin", "Fresh parsley"],
        "instructions": [
            "Mix yogurt, minced garlic, lemon juice, olive oil, cumin, salt and pepper.",
            "Coat the chicken in the marinade. Let sit for at least 15 minutes.",
            "Grill or pan-sear the chicken for 6-7 minutes per side.",
            "Let rest 5 minutes, slice and serve with fresh parsley.",
        ],
        "author_name": "Zara",
        "author_year": "2nd year",
        "quote": "Yogurt marinade makes the chicken so tender it falls apart.",
    },
    {
        "name": "Avocado lime rice bowl",
        "cuisine": "Fresh",
        "minutes": 15,
        "ability": "Easy",
        "budget": "Under $5",
        "dietary": ["Vegetarian", "Vegan", "Gluten-free", "Dairy-free", "No nuts"],
        "ingredients": ["1 cup cooked rice", "1 ripe avocado", "1 lime", "1/2 can black beans", "Handful cherry tomatoes", "Fresh cilantro"],
        "instructions": [
            "Warm the rice and black beans separately.",
            "Slice the avocado and halve the cherry tomatoes.",
            "Build the bowl: rice, beans, avocado, tomatoes.",
            "Squeeze lime generously over everything. Add cilantro and salt.",
        ],
        "author_name": "Carlos",
        "author_year": "1st year",
        "quote": "My go-to girl dinner. Healthy, cheap, and actually delicious.",
    },
    {
        "name": "Spicy black bean soup",
        "cuisine": "Latin American",
        "minutes": 25,
        "ability": "Medium",
        "budget": "Under $5",
        "dietary": ["Vegetarian", "Vegan", "Gluten-free", "Dairy-free", "No nuts"],
        "ingredients": ["2 cans black beans", "1 onion", "3 cloves garlic", "1 tbsp olive oil", "1 lime", "1 tsp cumin", "1 jalape\u00f1o"],
        "instructions": [
            "Dice the onion and mince the garlic. Seed and dice the jalape\u00f1o.",
            "Saut\u00e9 onion in olive oil for 3 minutes. Add garlic, jalape\u00f1o, and cumin.",
            "Add beans (with liquid) and 1 cup water. Simmer 15 minutes.",
            "Blend half the soup for creaminess. Squeeze in lime juice. Serve hot.",
        ],
        "author_name": "Daniela",
        "author_year": "3rd year",
        "quote": "My abuela's recipe simplified for a dorm kitchen. Still hits.",
    },
    {
        "name": "Garlic butter mushroom toast",
        "cuisine": "Everyday",
        "minutes": 10,
        "ability": "Easy",
        "budget": "Under $5",
        "dietary": ["Vegetarian"],
        "ingredients": ["2 slices sourdough", "3 cloves garlic", "1 tbsp olive oil", "1 cup mushrooms", "1 tbsp butter"],
        "instructions": [
            "Slice mushrooms and mince garlic.",
            "Melt butter with olive oil, saut\u00e9 mushrooms until golden (5 min).",
            "Add garlic and cook 1 more minute. Season with salt and pepper.",
            "Pile onto toasted sourdough. Finish with fresh thyme if you have it.",
        ],
        "author_name": "Will",
        "author_year": "2nd year",
        "quote": "When you want something fancy but only have 10 minutes.",
    },
]


CATALOG_PATH = Path(__file__).resolve().parent.parent / "data/recipe-catalog/themealdb/catalog.json"


def sample_key(name: str) -> str:
    """The id the iOS app gives an original recipe (`Recipe.id` without a key)."""
    return f"recipe:{name}"


def seed_default_recipes() -> None:
    """Add any of the 13 original recipes that are missing, give older rows their shared key, and
    seed the demo votes."""
    db = SessionLocal()
    try:
        added = 0
        recipes = []
        for data in DEFAULT_RECIPES:
            key = sample_key(data["name"])
            keyed = db.query(Recipe).filter(Recipe.key == key).first()
            if keyed:
                recipes.append(keyed)
                continue
            # Databases seeded before keys existed: match the original row by name.
            existing = (
                db.query(Recipe)
                .filter(Recipe.key.is_(None), Recipe.name == data["name"], Recipe.author_id.is_(None))
                .first()
            )
            if existing:
                existing.key = key
                recipes.append(existing)
                continue
            recipe = (
                Recipe(
                    key=key,
                    name=data["name"],
                    cuisine=data["cuisine"],
                    minutes=data["minutes"],
                    ability=data["ability"],
                    budget=data["budget"],
                    dietary=json.dumps(data["dietary"]),
                    ingredients=json.dumps(data["ingredients"]),
                    instructions=json.dumps(data["instructions"]),
                    source="community",
                    author_name=data.get("author_name"),
                    author_year=data.get("author_year"),
                    quote=data.get("quote"),
                )
            )
            db.add(recipe)
            recipes.append(recipe)
            added += 1
        db.commit()
        if added:
            logger.info(f"Seeded {added} default recipes.")

        # Seed fake votes so the UI has data to show from day one (only if there are no votes yet)
        _seed_fake_votes(db, recipes)
    finally:
        db.close()


def seed_catalog_recipes(path: Path = CATALOG_PATH) -> int:
    """Add the TheMealDB catalog recipes (the same file the iOS app bundles) that are not stored yet.

    Rows are matched by key, so reseeding never duplicates a recipe or loses its ratings. Cooking time,
    difficulty and price are the catalog's estimates (TheMealDB gives none); rows already stored take the
    file's current estimates, so a database made before estimates existed gets them too. Returns the
    number of recipes added.
    """
    if not path.exists():
        logger.warning("Recipe catalog not found at %s", path)
        return 0
    records = json.loads(path.read_text(encoding="utf-8"))
    db = SessionLocal()
    try:
        known = {row.key: row for row in db.query(Recipe).filter(Recipe.key.like("mealdb:%"))}
        added = 0
        for record in records:
            row = known.get(record["key"])
            if row is not None:
                row.minutes, row.ability, row.budget = record["minutes"], record["ability"], record["budget"]
                continue
            db.add(
                Recipe(
                    key=record["key"],
                    name=record["name"],
                    cuisine=record["cuisine"],
                    minutes=record["minutes"],
                    ability=record["ability"],
                    budget=record["budget"],
                    dietary=json.dumps(record["dietary"]),
                    ingredients=json.dumps([line["line"] for line in record["ingredients"]]),
                    instructions=json.dumps(record["instructions"]),
                    source="catalog",
                    author_name=record["attribution"]["provider"],
                    image_url=record["imageURL"],
                    source_url=record["attribution"]["pageURL"],
                )
            )
            added += 1
        db.commit()
        if added:
            logger.info(f"Seeded {added} catalog recipes from {path.name}.")
        return added
    finally:
        db.close()


def _seed_fake_votes(db, recipes: list) -> None:
    """Create fake vote counts for the seeded recipes.

    Uses deterministic per-recipe counts so every fresh database looks the same.
    Creates lightweight "ghost" user accounts (not real login accounts) to hold
    the votes.
    """
    from models import RecipeVote, User
    from auth import hash_password

    # Predetermined vote distributions: (upvotes, downvotes) per recipe index
    VOTE_DISTRIBUTIONS = [
        (24, 2),   # Creamy spinach toast – popular
        (18, 1),   # Avocado breakfast bowl
        (31, 3),   # Tomato & egg skillet – most popular
        (15, 4),   # Garlic chicken stir-fry
        (42, 1),   # Black bean tacos – top rated
        (28, 2),   # One-pan fried rice
        (12, 3),   # Chicken & rice bowl
        (20, 1),   # Spinach & garlic pasta
        (9, 2),    # Egg fried rice with lime
        (16, 0),   # Greek yogurt chicken marinade
        (35, 2),   # Avocado lime rice bowl – very popular
        (22, 5),   # Spicy black bean soup
    ]

    existing_votes = db.query(RecipeVote).count()
    if existing_votes > 0:
        return

    logger.info("Seeding fake vote data...")
    # Create ghost voters
    ghost_users = []
    for i in range(50):
        user = User(
            email=f"voter{i}@remmi.internal",
            username=f"voter{i}",
            hashed_password=hash_password(f"ghost{i}"),
            first_name=f"Voter {i}",
        )
        db.add(user)
        ghost_users.append(user)
    db.flush()

    total_votes = 0
    for idx, recipe in enumerate(recipes):
        if idx >= len(VOTE_DISTRIBUTIONS):
            break
        up, down = VOTE_DISTRIBUTIONS[idx]
        db.refresh(recipe)

        # Assign upvotes from the first `up` ghost users
        for i in range(min(up, len(ghost_users))):
            vote = RecipeVote(user_id=ghost_users[i].id, recipe_id=recipe.id, value=1)
            db.add(vote)
            total_votes += 1

        # Assign downvotes from the end of the ghost user list
        for i in range(min(down, len(ghost_users))):
            voter_idx = len(ghost_users) - 1 - i
            # Skip if this user already voted on this recipe
            if voter_idx < up:
                continue
            vote = RecipeVote(user_id=ghost_users[voter_idx].id, recipe_id=recipe.id, value=-1)
            db.add(vote)
            total_votes += 1

    db.commit()
    logger.info(f"Seeded {total_votes} fake votes across {len(recipes)} recipes.")


def seed_from_recipenlg(csv_path: str, limit: int = 10000) -> None:
    """Load recipes from the RecipeNLG dataset CSV.

    RecipeNLG has columns: title, ingredients (JSON string), directions (JSON string), link, source, NER
    """
    db = SessionLocal()
    try:
        existing_dataset = db.query(Recipe).filter(Recipe.source == "dataset").count()
        if existing_dataset > 0:
            logger.info(f"Already have {existing_dataset} dataset recipes. Skipping.")
            return

        path = Path(csv_path)
        if not path.exists():
            logger.warning(f"RecipeNLG CSV not found at {csv_path}")
            return

        logger.info(f"Loading up to {limit} recipes from {csv_path}...")
        with open(path, encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = []
            for i, row in enumerate(reader):
                rows.append(row)
                if i >= limit * 3:  # Read extra so we can sample
                    break

        sample = random.sample(rows, min(limit, len(rows)))
        added = 0

        for row in sample:
            try:
                title = row.get("title", "").strip()
                if not title:
                    continue

                ingredients = json.loads(row.get("ingredients", "[]"))
                instructions = json.loads(row.get("directions", "[]"))

                if len(ingredients) < 2 or len(instructions) < 1:
                    continue

                recipe = Recipe(
                    name=title,
                    cuisine=_detect_cuisine(title, ingredients),
                    minutes=_estimate_cook_time(instructions),
                    ability=_estimate_difficulty(ingredients, instructions),
                    budget=_estimate_budget(ingredients),
                    dietary=json.dumps(_detect_dietary(ingredients)),
                    ingredients=json.dumps(ingredients),
                    instructions=json.dumps(instructions),
                    source="dataset",
                )
                db.add(recipe)
                added += 1
            except (json.JSONDecodeError, KeyError):
                continue

        db.commit()
        logger.info(f"Seeded {added} recipes from RecipeNLG.")
    finally:
        db.close()


def _estimate_cook_time(instructions: list[str]) -> int:
    """Estimate cook time from instruction text."""
    text = " ".join(instructions).lower()

    # Look for explicit time mentions
    times = re.findall(r"(\d+)\s*(?:min|minute)", text)
    if times:
        return min(sum(int(t) for t in times), 120)

    hour_times = re.findall(r"(\d+)\s*(?:hour|hr)", text)
    if hour_times:
        return min(sum(int(t) * 60 for t in hour_times), 120)

    # Heuristic: ~5 min per instruction step
    return min(len(instructions) * 5, 60)


def _estimate_difficulty(ingredients: list[str], instructions: list[str]) -> str:
    """Estimate difficulty based on ingredient count and instruction complexity."""
    n_ing = len(ingredients)
    n_steps = len(instructions)
    text = " ".join(instructions).lower()

    hard_words = ["braise", "deglaze", "fold", "temper", "julienne", "blanch", "reduce"]
    if any(w in text for w in hard_words) or n_ing > 12 or n_steps > 8:
        return "Hard"
    if n_ing > 7 or n_steps > 5:
        return "Medium"
    return "Easy"


def _estimate_budget(ingredients: list[str]) -> str:
    """Rough budget estimate based on ingredient types."""
    text = " ".join(ingredients).lower()
    expensive = ["salmon", "shrimp", "steak", "lamb", "lobster", "crab", "saffron", "truffle"]
    if any(e in text for e in expensive):
        return "Over $15"
    moderate = ["chicken", "beef", "pork", "cheese", "avocado"]
    hits = sum(1 for m in moderate if m in text)
    if hits >= 2:
        return "$10\u2013$15"
    if hits >= 1:
        return "$5\u2013$10"
    return "Under $5"


def _detect_cuisine(title: str, ingredients: list[str]) -> str:
    """Detect cuisine from title and ingredients."""
    text = (title + " " + " ".join(ingredients)).lower()
    if any(w in text for w in ["soy sauce", "sesame", "ginger", "tofu", "wok", "stir-fry", "rice noodle"]):
        return "Asian"
    if any(w in text for w in ["tortilla", "salsa", "cilantro", "jalape", "cumin", "taco", "burrito"]):
        return "Mexican"
    if any(w in text for w in ["pasta", "parmesan", "basil", "mozzarella", "marinara", "risotto"]):
        return "Italian"
    if any(w in text for w in ["curry", "turmeric", "garam masala", "naan", "dal"]):
        return "Indian"
    if any(w in text for w in ["feta", "hummus", "pita", "tahini", "olive"]):
        return "Mediterranean"
    return "Everyday"


def _detect_dietary(ingredients: list[str]) -> list[str]:
    """Detect dietary tags from ingredients."""
    text = " ".join(ingredients).lower()
    tags = []

    meat = ["chicken", "beef", "pork", "lamb", "bacon", "sausage", "turkey", "fish", "salmon", "shrimp"]
    dairy = ["milk", "cheese", "cream", "butter", "yogurt"]
    gluten = ["flour", "bread", "pasta", "noodle", "tortilla", "cracker"]
    nuts = ["almond", "walnut", "pecan", "peanut", "cashew", "pistachio"]

    has_meat = any(m in text for m in meat)
    has_dairy = any(d in text for d in dairy)
    has_gluten = any(g in text for g in gluten)
    has_nuts = any(n in text for n in nuts)

    if not has_meat:
        tags.append("Vegetarian")
        if not has_dairy:
            tags.append("Vegan")
    if not has_dairy:
        tags.append("Dairy-free")
    if not has_gluten:
        tags.append("Gluten-free")
    if not has_nuts:
        tags.append("No nuts")

    return tags


if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO)
    create_tables()

    parser = argparse.ArgumentParser(description="Seed Remmi database with recipes")
    parser.add_argument("--dataset", help="Path to RecipeNLG CSV file")
    parser.add_argument("-n", "--limit", type=int, default=10000, help="Max recipes to load from dataset")
    args = parser.parse_args()

    seed_default_recipes()
    seed_catalog_recipes()
    if args.dataset:
        seed_from_recipenlg(args.dataset, args.limit)
