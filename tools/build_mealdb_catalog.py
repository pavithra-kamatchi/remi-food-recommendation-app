#!/usr/bin/env python3
"""Build Remmi's recipe catalog from a raw TheMealDB snapshot (see fetch_mealdb_catalog.py).

    python3 tools/build_mealdb_catalog.py

Reads   data/recipe-catalog/themealdb/raw/meals.json
Writes  data/recipe-catalog/themealdb/catalog.json        (shared by the backend seed and evaluation)
        data/recipe-catalog/themealdb/selection-report.json
        ios/Remmi/Resources/recipe-catalog.json            (byte-identical copy bundled in the app)

The selection is deterministic: the same snapshot always gives the same catalog. TheMealDB gives no
cooking time, difficulty or price, so those are estimated from each recipe's own ingredients and steps by
the fixed rules in recipe_estimates.py, and the record lists them under "estimated". Nutrition is not
stored.
Recipe data and imagery: TheMealDB (https://www.themealdb.com/).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from recipe_estimates import estimate

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = ROOT / "data/recipe-catalog/themealdb/raw/meals.json"
CATALOG = ROOT / "data/recipe-catalog/themealdb/catalog.json"
REPORT = ROOT / "data/recipe-catalog/themealdb/selection-report.json"
APP_COPY = ROOT / "ios/Remmi/Resources/recipe-catalog.json"

TARGET = 500
MAX_INGREDIENTS = 12
MAX_INSTRUCTION_CHARS = 2500
DESSERT_SHARE = 0.15  # desserts are a third of the source; keep the catalog mostly meals
EXCLUDED_CATEGORIES = {"Goat"}

# Ingredients that make a dish costly or hard to find for a student budget, or that require buying
# alcohol (many students are under 21). Matched against whole ingredient names.
PREMIUM = {
    "lobster", "crab meay", "oysters", "mussels", "clams", "monkfish", "sea bass fillets", "duck legs",
    "veal", "saffron", "truffle oil", "squid", "baby squid", "goose fat", "lamb kidney", "salt cod",
    "codfish bulljaw",
}
ALCOHOL = re.compile(
    r"\b(wine|brandy|rum|beer|sherry|grand marnier|stout|cider|vodka|whisk(?:e)?y|cognac|liqueur|"
    r"kirsch|bourbon|tequila|port|marsala|calvados|amaretto|madeira|champagne)\b"
)
NON_ALCOHOLIC = re.compile(r"\b(vinegar|wine jelly)\b|^(rice wine|shaoxing wine|cooking wine)$")

# A source Vegetarian/Vegan label is kept only if no listed ingredient contradicts it.
MEAT_OR_FISH = re.compile(
    r"\b(chicken|beef|pork|bacon|ham|lamb|mutton|turkey|sausages?|chorizo|salami|pancetta|prosciutto|"
    r"fish|anchov\w*|tuna|salmon|cod|prawns?|shrimp|gelatine?|lard|suet|worcestershire)\b"
)
ANIMAL_PRODUCT = re.compile(r"\b(milk|butter|cheese|cream|eggs?|honey|yog(?:h)?urt|ghee|mayonnaise|parmesan)\b")
PLANT_BASED = re.compile(r"\b(vegan|soya?|almond|oat|coconut|flax|rice|plant|cashew|peanut|cocoa)\b")

# Measures that describe how an ingredient is used rather than how much of it.
USAGE_MEASURE = re.compile(r"^(to |for |as )|^(garnish|top|topping|fry|drizzle|sprinkl\w*|dusting)$|^(garnish|topping|drizzle|sprinkl\w*|dusting)\b", re.I)


def ingredient_pairs(meal: dict) -> list[tuple[str, str]]:
    pairs = []
    for i in range(1, 21):
        name = (meal.get(f"strIngredient{i}") or "").strip()
        if name:
            pairs.append(((meal.get(f"strMeasure{i}") or "").strip(), name))
    return pairs


def ingredient_line(measure: str, name: str) -> str:
    """'3 tbs' + 'Unsalted Butter' -> '3 tbs Unsalted Butter'; 'Garnish' + 'Dill' -> 'Dill (garnish)'."""
    if not measure:
        return name
    if USAGE_MEASURE.search(measure):
        return f"{name} ({measure.lower()})"
    return f"{measure} {name}"


def instruction_steps(text: str) -> list[str]:
    steps = []
    for raw in re.split(r"[\r\n]+", text or ""):
        line = raw.strip()
        if re.fullmatch(r"(step\s*)?\d+[.:)]?", line, re.I) or not line:
            continue  # bare "STEP 1" / "1." headings: the app numbers steps itself
        line = re.sub(r"^(step\s*\d+[.:)]?|\d+[.)])\s+", "", line, flags=re.I)
        steps.append(line)
    return steps


def exclusion_reason(meal: dict) -> str | None:
    names = [name.lower() for _, name in ingredient_pairs(meal)]
    tags = {t.strip().lower() for t in (meal.get("strTags") or "").split(",")}
    if meal["strCategory"] in EXCLUDED_CATEGORIES:
        return f"category: {meal['strCategory']}"
    if not meal.get("strMealThumb"):
        return "no photo"
    if not instruction_steps(meal.get("strInstructions")):
        return "no instructions"
    if len(names) > MAX_INGREDIENTS:
        return f"more than {MAX_INGREDIENTS} ingredients"
    if len(meal.get("strInstructions") or "") > MAX_INSTRUCTION_CHARS:
        return f"instructions over {MAX_INSTRUCTION_CHARS} characters"
    if "alcoholic" in tags or any(ALCOHOL.search(n) and not NON_ALCOHOLIC.search(n) for n in names):
        return "requires alcohol"
    if any(n in PREMIUM for n in names):
        return "premium or hard-to-find ingredient"
    return None


def dietary_tags(meal: dict) -> list[str]:
    """Only labels TheMealDB itself gives (category or tags), dropped if an ingredient contradicts them."""
    labels = {meal["strCategory"]} | {t.strip() for t in (meal.get("strTags") or "").split(",")}
    names = [name.lower() for _, name in ingredient_pairs(meal)]
    if any(MEAT_OR_FISH.search(n) for n in names):
        return []
    vegan = "Vegan" in labels and not any(ANIMAL_PRODUCT.search(n) and not PLANT_BASED.search(n) for n in names)
    vegetarian = vegan or "Vegetarian" in labels or "Vegan" in labels
    return (["Vegan"] if vegan else []) + (["Vegetarian"] if vegetarian else [])


def to_record(meal: dict) -> dict:
    pairs = ingredient_pairs(meal)
    steps = instruction_steps(meal["strInstructions"])
    guess = estimate(pairs, steps)
    return {
        "key": f"mealdb:{meal['idMeal']}",
        "name": meal["strMeal"].strip(),
        "category": meal["strCategory"],
        "cuisine": meal.get("strArea") or meal.get("strCountry") or "",
        "minutes": guess["minutes"],
        "ability": guess["ability"],
        "budget": guess["budget"],
        # These three are worked out by recipe_estimates.py, not given by TheMealDB.
        "estimated": ["minutes", "ability", "budget"],
        "estimate_basis": guess["basis"],
        "dietary": dietary_tags(meal),
        "tags": [t.strip() for t in (meal.get("strTags") or "").split(",") if t.strip()],
        "ingredients": [
            {"line": ingredient_line(measure, name), "measure": measure, "name": name} for measure, name in pairs
        ],
        "instructions": steps,
        "imageURL": meal["strMealThumb"],
        "attribution": {
            "provider": "TheMealDB",
            "pageURL": f"https://www.themealdb.com/meal/{meal['idMeal']}",
            "originalSourceURL": meal.get("strSource") or None,
            "license": "TheMealDB free API, educational use; credit TheMealDB",
        },
    }


def select(meals: list[dict]) -> tuple[list[dict], dict]:
    reasons = Counter()
    qualifying = []
    for meal in meals:
        reason = exclusion_reason(meal)
        if reason:
            reasons[reason] += 1
        else:
            qualifying.append(meal)

    # Simplest first: fewer ingredients, then shorter instructions, then id (stable).
    def simplicity(meal: dict) -> tuple:
        return len(ingredient_pairs(meal)), len(meal["strInstructions"]), int(meal["idMeal"])

    target = min(TARGET, len(qualifying))
    dessert_cap = int(target * DESSERT_SHARE)
    desserts = sorted((m for m in qualifying if m["strCategory"] == "Dessert"), key=simplicity)
    meals_only = sorted((m for m in qualifying if m["strCategory"] != "Dessert"), key=simplicity)
    chosen_desserts = desserts[:dessert_cap]
    chosen = meals_only[: target - len(chosen_desserts)] + chosen_desserts
    chosen.sort(key=lambda m: int(m["idMeal"]))

    report = {
        "source_meals": len(meals),
        "qualifying": len(qualifying),
        "selected": len(chosen),
        "target": TARGET,
        "excluded": dict(reasons.most_common()),
        "desserts_qualifying": len(desserts),
        "desserts_selected": len(chosen_desserts),
        "selected_by_category": dict(Counter(m["strCategory"] for m in chosen).most_common()),
        "selected_cuisines": len({m.get("strArea") or m.get("strCountry") for m in chosen}),
        "rules": {
            "max_ingredients": MAX_INGREDIENTS,
            "max_instruction_chars": MAX_INSTRUCTION_CHARS,
            "excluded_categories": sorted(EXCLUDED_CATEGORIES),
            "dessert_share": DESSERT_SHARE,
        },
    }
    return chosen, report


def main() -> None:
    meals = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    chosen, report = select(meals)
    records = [to_record(meal) for meal in chosen]
    report["selected_with_dietary_tags"] = dict(Counter(t for r in records for t in r["dietary"]))
    report["estimated_ability"] = dict(Counter(r["ability"] for r in records).most_common())
    report["estimated_budget"] = dict(Counter(r["budget"] for r in records).most_common())
    minutes = sorted(r["minutes"] for r in records)
    report["estimated_minutes"] = {
        "median": minutes[len(minutes) // 2],
        "30_or_less": sum(m <= 30 for m in minutes),
        "over_60": sum(m > 60 for m in minutes),
    }
    text = json.dumps(records, ensure_ascii=False, indent=1) + "\n"
    CATALOG.write_text(text, encoding="utf-8")
    APP_COPY.write_text(text, encoding="utf-8")
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
