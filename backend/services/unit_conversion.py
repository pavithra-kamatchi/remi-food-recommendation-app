"""Measurement and unit conversion for ingredient matching.

Handles conversion between volume units, weight units, and count-based measurements.
Cannot convert between volume and weight without density info (e.g., cups to grams
depends on the ingredient).
"""

from __future__ import annotations

# Volume conversions (base unit: milliliters)
VOLUME: dict[str, float] = {
    "ml": 1.0, "milliliter": 1.0, "milliliters": 1.0,
    "l": 1000.0, "liter": 1000.0, "liters": 1000.0,
    "tsp": 4.929, "teaspoon": 4.929, "teaspoons": 4.929,
    "tbsp": 14.787, "tablespoon": 14.787, "tablespoons": 14.787,
    "fl oz": 29.574, "fluid ounce": 29.574, "fluid ounces": 29.574,
    "cup": 236.588, "cups": 236.588,
    "pint": 473.176, "pints": 473.176,
    "quart": 946.353, "quarts": 946.353,
    "gallon": 3785.41, "gallons": 3785.41,
}

# Weight conversions (base unit: grams)
WEIGHT: dict[str, float] = {
    "g": 1.0, "gram": 1.0, "grams": 1.0,
    "kg": 1000.0, "kilogram": 1000.0, "kilograms": 1000.0,
    "oz": 28.3495, "ounce": 28.3495, "ounces": 28.3495,
    "lb": 453.592, "lbs": 453.592, "pound": 453.592, "pounds": 453.592,
}

# Count-based units (conceptually 1:1)
COUNT: dict[str, float] = {
    "item": 1.0, "items": 1.0, "piece": 1.0, "pieces": 1.0,
    "whole": 1.0, "slice": 1.0, "slices": 1.0,
    "can": 1.0, "cans": 1.0, "bag": 1.0, "bags": 1.0,
    "bunch": 1.0, "bunches": 1.0, "head": 1.0, "heads": 1.0,
    "clove": 1.0, "cloves": 1.0, "loaf": 1.0, "carton": 1.0,
    "block": 1.0, "punnet": 1.0, "bottle": 1.0, "handful": 1.0,
}

# Approximate densities (g per ml) for common ingredients, to allow
# volume <-> weight conversion when the ingredient is known.
DENSITIES: dict[str, float] = {
    "water": 1.0, "milk": 1.03, "oil": 0.92, "olive oil": 0.92,
    "flour": 0.53, "sugar": 0.85, "salt": 1.22, "butter": 0.91,
    "honey": 1.42, "rice": 0.75, "oats": 0.34,
}


def convert(value: float, from_unit: str, to_unit: str, ingredient: str | None = None) -> float | None:
    """Convert a quantity between compatible units.

    Returns None if the units are incompatible (e.g., volume to weight
    without a known density for the ingredient).
    """
    f = from_unit.lower().strip()
    t = to_unit.lower().strip()

    if f == t:
        return value

    # Same category: direct conversion
    if f in VOLUME and t in VOLUME:
        return value * VOLUME[f] / VOLUME[t]
    if f in WEIGHT and t in WEIGHT:
        return value * WEIGHT[f] / WEIGHT[t]
    if f in COUNT and t in COUNT:
        return value  # count units are 1:1

    # Cross-category: volume <-> weight (requires density)
    if ingredient:
        density = DENSITIES.get(ingredient.lower())
        if density:
            if f in VOLUME and t in WEIGHT:
                ml = value * VOLUME[f]
                grams = ml * density
                return grams / WEIGHT[t]
            if f in WEIGHT and t in VOLUME:
                grams = value * WEIGHT[f]
                ml = grams / density
                return ml / VOLUME[t]

    return None


def unit_category(unit: str) -> str | None:
    """Return 'volume', 'weight', 'count', or None."""
    u = unit.lower().strip()
    if u in VOLUME:
        return "volume"
    if u in WEIGHT:
        return "weight"
    if u in COUNT:
        return "count"
    return None


def has_enough(
    have_qty: float, have_unit: str,
    need_qty: float, need_unit: str,
    ingredient: str | None = None,
) -> bool | None:
    """Check if the available quantity is >= the required quantity.

    Returns None if the units are incompatible.
    """
    converted = convert(have_qty, have_unit, need_unit, ingredient)
    if converted is None:
        return None
    return converted >= need_qty
