"""Estimated cooking time, difficulty and price for recipes whose source gives none (TheMealDB).

Every value is worked out from the recipe's own ingredients and instructions with the fixed rules below, so
the same recipe always gets the same estimate. They are estimates, not facts: the catalog marks them as such
(`"estimated": ["minutes", "ability", "budget"]`) and the app labels them "est.".

    from recipe_estimates import estimate
    estimate(pairs, steps)  # pairs: [(measure, name)], steps: [instruction]

Run this file to compare the rules with the 13 original recipes, whose time, difficulty and price their
authors gave:

    python3 tools/recipe_estimates.py

Time (minutes)
    stated durations in the steps ("simmer for 20-30 minutes" counts 25, "5 minutes per side" counts 10,
    "overnight" counts 8 hours unless the step also gives a time; "or up to 24 hrs" is not counted; durations in a "meanwhile"/"while" step run alongside another and are
    not added)
    + a typical duration for a step that names a cooking method but no time (bake 25, roast 30, cook rice 15,
      simmer 15, cook pasta 10, boil 10, chill or rise 60, marinate 30, fry/sear/grill 5, toast 3)
    + 1.5 minutes of preparation per ingredient that is not a seasoning or pantry staple
    rounded to the nearest 5 minutes, at least 5.

Difficulty (points: 0-1 Easy, 2-3 Medium, 4 or more Hard)
    +1 for 7 or more steps, +1 more for 11 or more
    +1 for 10 or more ingredients
    +1 for each advanced technique named, at most 2 (kneading, dough, pastry, deep-frying, letting dough rise,
      rolling out, folding in, caramel, custard, roux, meringue or stiff peaks, tempering, blind baking)
    Waiting time (chilling, rising, marinating) makes a recipe longer, not harder, so time is not counted.

Price (the whole recipe as written, not per serving; US dollars)
    each ingredient line costs a typical amount for its kind (seasoning $0.30, vegetable $1, cheese $2,
    chicken $4.50, beef/pork/lamb $6, fish $6, ...: see PRICES). Meat and fish with a weight are priced per
    kilogram, with a count per piece, and by the slice at $0.40; eggs are $0.30 each.
    Bands: under $5, $5-$10, $10-$15, over $15.
    The prices are rough, hand-set typical US supermarket prices, not taken from a price survey.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# --- Time ---------------------------------------------------------------------------------------------------

_WORD_NUMBERS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45,
    "a few": 3, "a couple of": 2, "a couple": 2, "half an": 0.5, "half a": 0.5,
}
_FRACTIONS = {"½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3}
_NUMBER = (
    r"(?:\d+\s*[½¼¾⅓⅔]|[½¼¾⅓⅔]|\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?|"
    + "|".join(sorted((re.escape(w) for w in _WORD_NUMBERS), key=len, reverse=True))
    + r")"
)
_UNIT = r"(minutes?|mins?|hours?|hrs?|seconds?|secs?)\b"
DURATION = re.compile(
    rf"\b(?P<low>{_NUMBER})\s*(?:-|–|to|or)?\s*(?P<high>{_NUMBER})?\s*-?\s*{_UNIT}(?P<side>\s+(?:per|each|on each)\s+side)?",
    re.I,
)
OVERNIGHT = re.compile(r"\bovernight\b", re.I)
PARALLEL = re.compile(r"^\s*while\b|\bmeanwhile\b|\bin the meantime\b", re.I)

# A cooking method named without a time: (pattern, minutes). The first that matches a step counts.
IMPLICIT_STEPS = [
    (re.compile(r"\b(rise|prove|proof)\b|\b(chill|refrigerate|freeze)\b", re.I), 60),
    (re.compile(r"\broast", re.I), 30),
    (re.compile(r"\bmarinate", re.I), 30),
    (re.compile(r"\bbake\b|\bin the oven\b", re.I), 25),
    (re.compile(r"\b(cook|boil)\b[^.]*\brice\b|\brice\b[^.]*\b(cook|boil)", re.I), 15),
    (re.compile(r"\bsimmer", re.I), 15),
    (re.compile(r"\b(cook|boil)\b[^.]*\b(pasta|spaghetti|noodles|macaroni|penne|linguine|tagliatelle)\b", re.I), 10),
    (re.compile(r"\bboil", re.I), 10),
    (re.compile(r"\b(fry|saut[ée]|sear|grill|stir-fry)\b|\bbrown (?:the|it|them|on)\b", re.I), 5),
    (re.compile(r"\btoast", re.I), 3),
]
PREP_MINUTES_PER_INGREDIENT = 1.5


def _number(text: str) -> float:
    text = text.strip().lower()
    if text in _WORD_NUMBERS:
        return float(_WORD_NUMBERS[text])
    for symbol, value in _FRACTIONS.items():
        if symbol in text:
            whole = text.replace(symbol, "").strip()
            return (float(whole) if whole else 0.0) + value
    if " " in text and "/" in text:
        whole, fraction = text.split(None, 1)
        top, bottom = fraction.split("/")
        return float(whole) + float(top) / float(bottom)
    if "/" in text:
        top, bottom = text.split("/")
        return float(top) / float(bottom)
    return float(text)


def stated_minutes(step: str) -> float | None:
    """Minutes a step states ("bake for 20-25 mins" -> 22.5), or None when it states no time."""
    total = 0.0
    found = False
    for match in DURATION.finditer(step):
        unit = match[3].lower()
        if step[: match.start()].lower().rstrip().endswith("up to"):
            continue  # "chill for 1 hr or up to 24 hrs": the longest it can wait, not how long it takes
        if match["low"].lower() in ("a", "an") and unit.startswith("s"):
            continue  # "a second pan"
        low = _number(match["low"])
        high = _number(match["high"]) if match["high"] else low
        value = (low + high) / 2
        if unit.startswith("h"):
            value *= 60
        elif unit.startswith("s"):
            value /= 60
        if match["side"]:
            value *= 2
        total += value
        found = True
    if not found and OVERNIGHT.search(step):
        total, found = 480.0, True  # "overnight" counts only when the step gives no time of its own
    return total if found else None


def implicit_minutes(step: str) -> float:
    for pattern, minutes in IMPLICIT_STEPS:
        if pattern.search(step):
            return minutes
    return 0.0


def estimate_minutes(pairs: list[tuple[str, str]], steps: list[str]) -> int:
    cooking = 0.0
    for step in steps:
        if PARALLEL.search(step):
            continue
        stated = stated_minutes(step)
        cooking += implicit_minutes(step) if stated is None else stated
    prep = PREP_MINUTES_PER_INGREDIENT * sum(1 for _, name in pairs if price_category(name).kind != "staple")
    return max(5, int(5 * round((cooking + prep) / 5)))


# --- Difficulty ---------------------------------------------------------------------------------------------

ADVANCED_TECHNIQUES = {
    "kneading": re.compile(r"\bknead", re.I),
    "dough": re.compile(r"\bdough\b", re.I),
    "pastry": re.compile(r"\bpastry\b", re.I),
    "deep-frying": re.compile(r"\bdeep[- ]?fr|\bhot oil\b|\boil (?:is )?(?:hot|smoking)\b", re.I),
    "rising": re.compile(r"\b(rise|prove|proof)\b", re.I),
    "rolling out": re.compile(r"\broll(?:ing)? (?:it |them |the \w+ )?out\b", re.I),
    "folding in": re.compile(r"\bfold (?:in|through)\b", re.I),
    "caramel": re.compile(r"\bcaramel", re.I),
    "custard": re.compile(r"\bcustard\b", re.I),
    "roux": re.compile(r"\broux\b", re.I),
    "meringue": re.compile(r"\bmeringue|\bstiff peaks\b", re.I),
    "tempering": re.compile(r"\btemper", re.I),
    "blind baking": re.compile(r"\bblind[- ]bak", re.I),
}
LEVELS = ["Easy", "Medium", "Hard"]


def difficulty_points(pairs: list[tuple[str, str]], steps: list[str], minutes: int) -> int:
    text = " ".join(steps)
    points = 0
    points += (len(steps) >= 7) + (len(steps) >= 11)
    points += len(pairs) >= 10
    points += min(2, sum(1 for pattern in ADVANCED_TECHNIQUES.values() if pattern.search(text)))
    return points


def estimate_ability(pairs: list[tuple[str, str]], steps: list[str], minutes: int) -> str:
    points = difficulty_points(pairs, steps, minutes)
    return "Easy" if points <= 1 else "Medium" if points <= 3 else "Hard"


# --- Price --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PriceCategory:
    kind: str
    pattern: re.Pattern
    line: float  # typical cost of the amount one recipe line uses
    per_kg: float | None = None  # when the measure gives a weight
    per_piece: float | None = None  # when the measure is a bare count


def _words(*words: str) -> re.Pattern:
    return re.compile(r"\b(?:" + "|".join(words) + r")\b", re.I)


# Checked in order: the first that matches an ingredient name prices it.
PRICES = [
    PriceCategory("staple", _words(r"stock", r"broth", r"bouillon", r"stock cubes?", r"gravy"), 0.50),
    PriceCategory("specialty", _words(r"coconut (?:milk|cream)", r"tahini", r"curry paste", r"\w+ curry paste"), 1.50),
    PriceCategory("staple", _words(r"peanut butter"), 0.50),
    PriceCategory("vegetable", re.compile(r"\b(?:red|green|yellow|orange|bell|sweet)\s+peppers?\b(?!\s*flakes)|\bpeppers\b", re.I), 1.00),
    PriceCategory("vegetable", _words(r"egg ?plants?", r"aubergines?"), 1.20),
    PriceCategory("staple", _words(
        r"salt", r"(?:black |white |ground |cayenne |)pepper", r"peppercorns?", r"\w+ flakes", r"cumin", r"paprika",
        r"turmeric", r"cinnamon", r"nutmeg", r"ground \w+", r"garam masala", r"\w* ?powder", r"allspice", r"cardamom",
        r"cloves", r"bay leaf", r"bay leaves", r"dried \w+", r"oregano", r"star anise", r"saffron", r"mustard",
        r"\w* ?oil", r"\w* ?vinegar", r"water", r"ice", r"\w* ?sugar", r"honey", r"\w* ?syrup", r"treacle",
        r"\w* ?flour", r"cornstarch", r"cornflour", r"baking soda", r"bicarbonate of soda", r"yeast",
        r"vanilla(?: extract)?", r"soy sauce", r"fish sauce", r"oyster sauce", r"worcestershire sauce",
        r"hot ?sauce", r"tabasco", r"sriracha", r"ketchup", r"mayonnaise", r"tomato (?:puree|paste)",
        r"sesame seeds?", r"breadcrumbs", r"food colouring", r"lemon juice", r"lime juice", r"mixed spice",
        r"italian seasoning", r"chilli", r"chili",
    ), 0.30),
    PriceCategory("fish", _words(r"tuna", r"sardines", r"anchov\w*"), 1.50),
    PriceCategory("seafood", _words(r"prawns?", r"shrimps?", r"king prawns", r"scallops"), 5.00, per_kg=18.0, per_piece=0.40),
    PriceCategory("fish", _words(
        r"salmon", r"cod", r"haddock", r"mackerel", r"trout", r"tilapia", r"fish", r"\w* ?fish fillets?",
    ), 6.00, per_kg=20.0, per_piece=3.50),
    PriceCategory("cured meat", _words(
        r"bacon", r"chorizo", r"ham", r"pancetta", r"prosciutto", r"salami", r"sausages?", r"pepperoni",
    ), 3.00, per_kg=15.0, per_piece=0.75),
    PriceCategory("red meat", _words(
        r"beef", r"steak", r"lamb", r"pork", r"mince", r"minced \w+", r"veal", r"brisket", r"ribs",
    ), 6.00, per_kg=12.0, per_piece=3.00),
    PriceCategory("poultry", _words(r"chicken", r"turkey"), 4.50, per_kg=9.0, per_piece=2.00),
    PriceCategory("eggs", _words(r"eggs?", r"egg yolks?", r"egg whites?"), 0.60, per_piece=0.30),
    PriceCategory("cheese", _words(
        r"cheese", r"cheddar", r"parmesan", r"parmigiano", r"mozzarella", r"feta", r"halloumi", r"ricotta",
        r"mascarpone", r"gruy[eè]re", r"paneer", r"goats? cheese", r"brie", r"stilton", r"pecorino", r"emmental",
    ), 2.00),
    PriceCategory("dairy", _words(
        r"\w* ?cream", r"cr[eè]me fra[iî]che", r"yog(?:h)?urt", r"condensed milk", r"evaporated milk",
    ), 1.20),
    PriceCategory("dairy", _words(r"\w* ?milk", r"\w* ?butter", r"ghee"), 0.60),
    PriceCategory("nuts and chocolate", _words(
        r"almonds?", r"walnuts?", r"cashews?", r"pecans?", r"pine nuts", r"peanuts", r"hazelnuts?",
        r"pistachios?", r"\w* ?chocolate", r"cocoa", r"desiccated coconut", r"nuts",
    ), 2.00),
    PriceCategory("staple", _words(r"garlic", r"garlic cloves?"), 0.40),
    PriceCategory("herb", _words(
        r"parsley", r"coriander", r"cilantro", r"basil", r"mint", r"dill", r"thyme", r"rosemary", r"chives",
        r"sage", r"tarragon", r"ginger", r"lemongrass",
    ), 0.75),
    PriceCategory("vegetable", _words(r"onions?", r"red onions?", r"shallots?", r"lemons?", r"limes?"), 0.60),
    PriceCategory("vegetable", _words(r"avocados?", r"mushrooms?", r"asparagus"), 1.50),
    PriceCategory("fruit", _words(r"raspberries", r"blueberries", r"strawberries", r"blackberries", r"berries", r"cherries"), 3.00),
    PriceCategory("pastry", _words(r"puff pastry", r"filo pastry", r"shortcrust pastry", r"pastry"), 2.00),
    PriceCategory("grain", _words(
        r"\w* ?rice", r"pasta", r"spaghetti", r"penne", r"macaroni", r"linguine", r"tagliatelle", r"fusilli",
        r"lasagne sheets", r"\w* ?noodles", r"couscous", r"quinoa", r"oats", r"bread", r"\w* ?bread", r"tortillas?",
        r"pitta?s?", r"wraps", r"buns?", r"baguette", r"potato(?:es)?", r"lentils", r"\w* ?beans", r"chickpeas",
        r"tofu", r"tinned tomato(?:e)?s?", r"chopped tomatoes", r"passata",
    ), 1.00),
]
DEFAULT_PRICE = PriceCategory("other", re.compile(""), 1.00)
BUDGET_BANDS = [(5.0, "Under $5"), (10.0, "$5–$10"), (15.0, "$10–$15")]
OVER_TOP_BAND = "Over $15"

_WEIGHT = re.compile(r"(\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)\s*(kg|g|grams?|lbs?|pounds?|oz|ounces?)\b", re.I)
_KG = {"kg": 1.0, "g": 0.001, "gram": 0.001, "grams": 0.001, "lb": 0.4536, "lbs": 0.4536,
       "pound": 0.4536, "pounds": 0.4536, "oz": 0.02835, "ounce": 0.02835, "ounces": 0.02835}
_COUNT = re.compile(r"^\s*(\d+(?:\.\d+)?|[½¼¾])\s*(?:large|medium|small|whole|fillets?|pieces?|links?)?\s*$", re.I)
_SLICES = re.compile(r"^\s*(\d+)\s*(?:thin |thick )?(?:slices?|rashers?|strips?)\b", re.I)
PER_SLICE = 0.40  # a slice or rasher of meat or fish


def price_category(name: str) -> PriceCategory:
    for category in PRICES:
        if category.pattern.search(name):
            return category
    return DEFAULT_PRICE


def line_cost(measure: str, name: str) -> float:
    category = price_category(name)
    weight = _WEIGHT.search(measure or "")
    if category.per_kg and weight:
        return _number(weight[1]) * _KG[weight[2].lower()] * category.per_kg
    slices = _SLICES.match(measure or "")
    if category.per_kg and slices:
        return int(slices[1]) * PER_SLICE
    count = _COUNT.match(measure or "")
    if category.per_piece and count:
        return _number(count[1]) * category.per_piece
    return category.line


def estimate_cost(pairs: list[tuple[str, str]]) -> float:
    return round(sum(line_cost(measure, name) for measure, name in pairs), 2)


def budget_band(cost: float) -> str:
    for limit, band in BUDGET_BANDS:
        if cost < limit:
            return band
    return OVER_TOP_BAND


# --- All three ----------------------------------------------------------------------------------------------


def estimate(pairs: list[tuple[str, str]], steps: list[str]) -> dict:
    """{'minutes', 'ability', 'budget'} plus the working ('basis') behind them."""
    minutes = estimate_minutes(pairs, steps)
    cost = estimate_cost(pairs)
    return {
        "minutes": minutes,
        "ability": estimate_ability(pairs, steps, minutes),
        "budget": budget_band(cost),
        "basis": {
            "cost_usd": cost,
            "difficulty_points": difficulty_points(pairs, steps, minutes),
        },
    }


def split_line(line: str) -> tuple[str, str]:
    """'2 chicken breasts' -> ('2', 'chicken breasts'); '200g spaghetti' -> ('200g', 'spaghetti')."""
    match = re.match(r"^\s*((?:\d+(?:[./]\d+)?\s*(?:g|kg|ml|oz|lb)?|[½¼¾])\s*(?:cups?|tbsp|tsp|slices?|cloves?|cans?|bags?|punnets?)?)\s+(.*)$", line, re.I)
    return (match[1].strip(), match[2]) if match else ("", line)


def _compare_with_original_recipes() -> None:
    """Print the rules' estimates next to the values the 13 original recipes' authors gave."""
    import ast
    from pathlib import Path

    # Read the list from backend/seed.py without importing the backend (and its dependencies).
    seed = ast.parse((Path(__file__).resolve().parent.parent / "backend/seed.py").read_text(encoding="utf-8"))
    DEFAULT_RECIPES = next(
        ast.literal_eval(node.value) for node in seed.body
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "DEFAULT_RECIPES"
    )

    errors, same_ability, same_budget = [], 0, 0
    print(f"{'recipe':34} {'min':>4} {'est':>4}  {'ability':8} {'est':8} {'budget':10} {'est':10} cost")
    for recipe in DEFAULT_RECIPES:
        pairs = [split_line(line) for line in recipe["ingredients"]]
        guess = estimate(pairs, recipe["instructions"])
        errors.append(abs(guess["minutes"] - recipe["minutes"]))
        same_ability += guess["ability"] == recipe["ability"]
        same_budget += guess["budget"] == recipe["budget"]
        print(f"{recipe['name'][:34]:34} {recipe['minutes']:>4} {guess['minutes']:>4}  {recipe['ability']:8} "
              f"{guess['ability']:8} {recipe['budget']:10} {guess['budget']:10} ${guess['basis']['cost_usd']:.2f}")
    n = len(DEFAULT_RECIPES)
    print(f"\n{n} recipes: time off by {sum(errors) / n:.1f} min on average (largest {max(errors)}); "
          f"difficulty agrees {same_ability}/{n}; price band agrees {same_budget}/{n}")


if __name__ == "__main__":
    _compare_with_original_recipes()
