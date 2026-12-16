"""Ingredient normalization: synonym mapping, quantity parsing, and name canonicalization.

Python port of the Swift IngredientNormalizer with additional unit conversion support.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Synonym map: variant name -> canonical name
SYNONYMS: dict[str, str] = {
    # Tomatoes
    "roma tomatoes": "tomatoes", "roma tomato": "tomatoes", "cherry tomatoes": "tomatoes",
    "grape tomatoes": "tomatoes", "plum tomatoes": "tomatoes", "heirloom tomatoes": "tomatoes",
    "beefsteak tomatoes": "tomatoes", "vine tomatoes": "tomatoes", "diced tomatoes": "tomatoes",
    "crushed tomatoes": "tomatoes", "canned tomatoes": "tomatoes", "tomato paste": "tomatoes",
    "sun-dried tomatoes": "tomatoes",
    # Eggs
    "free-range eggs": "eggs", "large eggs": "eggs", "medium eggs": "eggs",
    "egg": "eggs", "organic eggs": "eggs",
    # Spinach
    "baby spinach": "spinach", "fresh spinach": "spinach", "frozen spinach": "spinach",
    # Yogurt
    "greek yogurt": "yogurt", "plain yogurt": "yogurt", "natural yogurt": "yogurt",
    "low-fat yogurt": "yogurt", "full-fat yogurt": "yogurt",
    # Rice
    "basmati rice": "rice", "brown rice": "rice", "jasmine rice": "rice",
    "white rice": "rice", "long grain rice": "rice", "short grain rice": "rice",
    "sushi rice": "rice", "wild rice": "rice", "arborio rice": "rice",
    "cooked rice": "rice", "cooked basmati rice": "rice",
    # Bread
    "sourdough bread": "bread", "sourdough": "bread", "whole wheat bread": "bread",
    "white bread": "bread", "rye bread": "bread", "pita bread": "bread",
    "naan bread": "bread", "naan": "bread",
    "tortillas": "flatbread", "flour tortillas": "flatbread",
    "corn tortillas": "flatbread", "wraps": "flatbread",
    # Milk
    "oat milk": "milk", "whole milk": "milk", "skim milk": "milk",
    "almond milk": "milk", "soy milk": "milk", "coconut milk": "milk", "2% milk": "milk",
    # Cheese
    "cheddar cheese": "cheese", "cheddar": "cheese", "mozzarella": "cheese",
    "parmesan": "cheese", "feta": "cheese", "cream cheese": "cheese",
    "gouda": "cheese", "swiss cheese": "cheese", "monterey jack": "cheese",
    # Chicken
    "chicken breast": "chicken", "chicken breasts": "chicken", "chicken thighs": "chicken",
    "chicken thigh": "chicken", "chicken drumsticks": "chicken", "boneless chicken": "chicken",
    "ground chicken": "chicken", "rotisserie chicken": "chicken",
    # Beef
    "ground beef": "beef", "beef steak": "beef", "steak": "beef",
    "sirloin": "beef", "ribeye": "beef", "chuck roast": "beef",
    # Pasta
    "spaghetti": "pasta", "penne": "pasta", "fusilli": "pasta",
    "linguine": "pasta", "fettuccine": "pasta", "macaroni": "pasta",
    "rigatoni": "pasta", "angel hair": "pasta", "elbow pasta": "pasta",
    # Onion
    "red onion": "onion", "white onion": "onion", "yellow onion": "onion",
    "sweet onion": "onion", "green onion": "scallions", "spring onion": "scallions",
    "shallot": "onion", "shallots": "onion",
    # Garlic
    "garlic cloves": "garlic", "garlic clove": "garlic",
    "minced garlic": "garlic", "fresh garlic": "garlic", "cloves garlic": "garlic",
    # Pepper
    "bell pepper": "pepper", "red bell pepper": "pepper", "green bell pepper": "pepper",
    "yellow bell pepper": "pepper", "sweet pepper": "pepper",
    "jalape\u00f1o": "hot pepper", "serrano pepper": "hot pepper",
    # Potato
    "sweet potato": "sweet potato", "russet potato": "potato",
    "yukon gold potato": "potato", "red potato": "potato", "potatoes": "potato",
    # Oil
    "olive oil": "oil", "vegetable oil": "oil", "canola oil": "oil",
    "coconut oil": "oil", "sesame oil": "oil", "avocado oil": "oil",
    # Butter
    "unsalted butter": "butter", "salted butter": "butter",
    # Avocado
    "ripe avocado": "avocado", "avocados": "avocado",
    # Lemon/Lime
    "fresh lemon": "lemon", "lemons": "lemon", "lemon juice": "lemon",
    "fresh lime": "lime", "limes": "lime", "lime juice": "lime",
    # Herbs
    "fresh basil": "basil", "fresh cilantro": "cilantro", "fresh parsley": "parsley",
    "fresh mint": "mint", "fresh rosemary": "rosemary", "fresh thyme": "thyme",
    "dried oregano": "oregano", "dried basil": "basil", "dried thyme": "thyme",
    # Legumes
    "black beans": "beans", "kidney beans": "beans", "pinto beans": "beans",
    "cannellini beans": "beans", "chickpeas": "chickpeas", "garbanzo beans": "chickpeas",
    "lentils": "lentils", "red lentils": "lentils", "green lentils": "lentils",
    # Sauces
    "soy sauce": "soy sauce", "teriyaki sauce": "soy sauce",
    "sriracha": "hot sauce", "hot sauce": "hot sauce",
    "tomato sauce": "tomato sauce", "marinara sauce": "tomato sauce",
    # Spices
    "chilli flakes": "chili flakes", "chili flakes": "chili flakes",
    "red pepper flakes": "chili flakes",
}

# Units to strip from ingredient text
UNITS = frozenset([
    "cup", "cups", "tbsp", "tsp", "tablespoon", "tablespoons",
    "teaspoon", "teaspoons", "oz", "ounce", "ounces", "lb", "lbs",
    "pound", "pounds", "g", "gram", "grams", "kg", "ml", "liter",
    "liters", "can", "cans", "bag", "bags", "bunch", "bunches",
    "head", "heads", "clove", "cloves", "slice", "slices",
    "piece", "pieces", "whole", "pinch", "dash", "handful",
    "punnet", "carton", "block", "loaf", "item", "items",
    "small", "medium", "large", "ripe", "fresh", "frozen",
    "chopped", "diced", "minced", "sliced", "grated", "shredded",
])

FRACTIONS = {
    "\u00bd": 0.5, "\u2153": 0.33, "\u2154": 0.67,
    "\u00bc": 0.25, "\u00be": 0.75,
}


@dataclass
class ParsedIngredient:
    name: str
    quantity: float | None
    unit: str | None
    original: str


def parse(text: str) -> ParsedIngredient:
    """Parse '2 cups chopped tomatoes' into name, quantity, unit."""
    working = text.strip().lower()

    # Replace unicode fractions
    for frac, val in FRACTIONS.items():
        working = working.replace(frac, str(val))

    # Replace slash fractions like 1/2
    working = re.sub(
        r"(\d+)/(\d+)",
        lambda m: f"{int(m.group(1)) / int(m.group(2)):.2f}",
        working,
    )

    words = working.split()
    quantity: float | None = None
    unit: str | None = None
    name_words: list[str] = []
    past_quantity = False

    for word in words:
        try:
            num = float(word)
            if not past_quantity:
                quantity = (quantity or 0) + num
                continue
        except ValueError:
            pass

        if not past_quantity and quantity is not None and word in UNITS:
            unit = word
            past_quantity = True
        elif quantity is None and word in UNITS:
            unit = word
            past_quantity = True
        else:
            past_quantity = True
            if word not in UNITS or not name_words:
                name_words.append(word)

    name = " ".join(name_words)
    return ParsedIngredient(name=name, quantity=quantity, unit=unit, original=text)


def normalize(ingredient: str) -> str:
    """Return the canonical name for an ingredient string."""
    parsed = parse(ingredient)
    lowered = parsed.name.lower()

    # Direct match
    if lowered in SYNONYMS:
        return SYNONYMS[lowered]

    # Try without trailing 's'
    singular = lowered.rstrip("s") if lowered.endswith("s") else lowered
    if singular in SYNONYMS:
        return SYNONYMS[singular]

    # Partial match
    for variant, canonical in SYNONYMS.items():
        if lowered in variant or variant in lowered:
            return canonical

    return lowered


def similarity(a: str, b: str) -> float:
    """Return 0-1 similarity between two ingredient names after normalization."""
    norm_a = normalize(a)
    norm_b = normalize(b)

    if norm_a == norm_b:
        return 1.0
    if norm_a in norm_b or norm_b in norm_a:
        return 0.8

    # Jaccard on character bigrams
    bigrams_a = set(_bigrams(norm_a))
    bigrams_b = set(_bigrams(norm_b))
    if not bigrams_a and not bigrams_b:
        return 0.0
    intersection = len(bigrams_a & bigrams_b)
    union = len(bigrams_a | bigrams_b)
    return intersection / union if union else 0.0


def matches(kitchen_item: str, recipe_ingredient: str) -> bool:
    return similarity(kitchen_item, recipe_ingredient) >= 0.8


def _bigrams(s: str) -> list[str]:
    if len(s) < 2:
        return [s] if s else []
    return [s[i : i + 2] for i in range(len(s) - 1)]


# --- Location and expiration estimation ---

_FRIDGE_ITEMS = [
    "milk", "yogurt", "cheese", "egg", "butter", "cream", "juice",
    "lettuce", "spinach", "carrot", "tomato", "pepper", "cucumber",
    "avocado", "berry", "grape", "chicken", "beef", "fish", "tofu",
    "hummus", "salsa", "dressing",
]
_FREEZER_ITEMS = ["ice cream", "frozen", "pizza", "fries", "popsicle"]


def guess_location(name: str) -> str:
    lowered = name.lower()
    if any(f in lowered for f in _FRIDGE_ITEMS):
        return "fridge"
    if any(f in lowered for f in _FREEZER_ITEMS):
        return "freezer"
    return "pantry"


def estimate_expiration(name: str) -> int:
    lowered = name.lower()
    very_fresh = ["spinach", "lettuce", "berry", "berries", "herbs", "basil", "cilantro", "parsley", "mushroom"]
    if any(f in lowered for f in very_fresh):
        return 3
    fresh = ["milk", "yogurt", "chicken", "beef", "fish", "tomato", "avocado", "cucumber", "pepper", "grape"]
    if any(f in lowered for f in fresh):
        return 7
    moderate = ["cheese", "egg", "butter", "carrot", "apple", "orange", "lemon", "lime", "onion", "bread"]
    if any(f in lowered for f in moderate):
        return 14
    shelf = ["rice", "pasta", "can", "bean", "lentil", "oil", "sauce", "spice", "flour", "sugar", "salt"]
    if any(f in lowered for f in shelf):
        return 90
    return 10
