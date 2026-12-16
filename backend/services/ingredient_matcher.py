"""Ingredient parsing and matching for recommendations: a Python port of the iOS app's `IngredientMatcher`
and `RecipeAvailability` (ios/Remmi/Services/), so the server and the app decide the same way which kitchen
item counts as which recipe ingredient.

The tables (units, preparation words, aliases, variant families, made-from pairs) are not written here: both
sides read them from data/ingredient-rules/ingredient-rules.json (the app bundles a byte-identical copy), and
both test suites check the same expected answers from data/ingredient-rules/test-cases.json. Keep the code
below in step with IngredientMatcher.swift line for line.

Two separate questions:
- Identity (parsing): which ingredient does a text name? ("2 chicken breasts" and "Chicken breast": the
  same.) Amount, unit and preparation words are removed; "juice of 1 lemon" is "lemon juice".
- Compatibility (matching): can what the kitchen holds stand in for what the recipe asks for? A specific
  variant satisfies its generic family ("basmati rice" for "rice"), and a few ingredients are made from
  another ("lemon" for "lemon juice"). Never the other way: "rice" does not satisfy "basmati rice", and
  "milk" is never "coconut milk" or "almond milk".

Matching is by whole names only, never by substring ("salt" is not inside "unsalted butter", "egg" is not
"egg plant").
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parents[2] / "data/ingredient-rules/ingredient-rules.json"


@dataclass(frozen=True)
class Unit:
    singular: str
    dimension: str  # "count", "mass" (g), "volume" (ml), "container:<name>", or "vague"
    factor: float  # size of one unit in the dimension's base


def _load_rules(path: Path = RULES_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


RULES = _load_rules()
UNITS_BY_NAME: dict[str, Unit] = {}
for _entry in RULES["units"]:
    _dimension = _entry["dimension"]
    _unit = Unit(
        _entry["singular"],
        f"container:{_entry['singular']}" if _dimension == "container" else _dimension,
        float(_entry.get("factor", 1)),
    )
    for _name in _entry["names"]:
        UNITS_BY_NAME.setdefault(_name, _unit)
UNITS_WITHOUT_NUMBER = set(RULES["unitsWithoutNumber"])
PREPARATION_WORDS = set(RULES["preparationWords"])
KEEP_AS_IS = set(RULES["keepAsIs"])
IMPLICIT_INGREDIENTS = set(RULES["implicit"])
ALIASES: dict[str, str] = RULES["aliases"]
FAMILIES: dict[str, str] = RULES["families"]
MADE_FROM: dict[str, set[str]] = {need: set(sources) for need, sources in RULES["madeFrom"].items()}
PART_WORDS: dict[str, list[str]] = RULES["partWords"]
PART_NUMBERS: dict[str, float] = RULES["partNumbers"]
UNIT_WORDS_THAT_NAME_INGREDIENTS = set(RULES["unitWordsThatNameIngredients"])
LEADING_NUMBER_WORDS: dict[str, float] = RULES["leadingNumberWords"]
WHOLE_NAMES = set(RULES["wholeNames"])
COUNT_UNIT = Unit("item", "count", 1)

# --- Compatibility (matching) -------------------------------------------------------------------------------

EXACT, VARIANT, SUBSTITUTE, NONE = "exact", "variant", "substitute", "none"
_RANK = {EXACT: 0, VARIANT: 1, SUBSTITUTE: 2, NONE: 3}


def compatibility(have: str, need: str) -> str:
    """Whether the kitchen item `have` can be used where a recipe asks for `need` (texts)."""
    return compatibility_of_identities(identity(have), identity(need))


def compatibility_of_identities(have: str, need: str) -> str:
    if not have or not need:
        return NONE
    if have == need:
        return EXACT
    if family(have) == need:
        return VARIANT
    sources = MADE_FROM.get(need)
    if sources and (have in sources or family(have) in sources):
        return SUBSTITUTE
    return NONE


def is_implicit(identity_: str) -> bool:
    """Ingredients that never need to be in the kitchen."""
    return identity_ in IMPLICIT_INGREDIENTS


def family(identity_: str) -> str:
    """The generic ingredient a listed variant belongs to ("basmati rice" -> "rice"), else itself."""
    return FAMILIES.get(identity_, identity_)


# --- Identity and amounts (parsing) -------------------------------------------------------------------------


@lru_cache(maxsize=None)
def identity(text: str) -> str:
    """Canonical name: amount, unit and preparation words removed, last word singular, aliases applied."""
    return canonical_name(parse(text).name_words)


def canonical_name(words) -> str:
    words = list(words)
    if not words:
        return ""
    words[-1] = singular(words[-1])
    name = " ".join(words)
    return ALIASES.get(name, name)


@dataclass(frozen=True)
class Amount:
    value: float
    unit: Unit

    @property
    def base(self) -> float:
        return self.value * self.unit.factor

    def is_comparable(self, other: Amount) -> bool:
        return self.unit.dimension == other.unit.dimension and self.unit.dimension != "vague"


@dataclass(frozen=True)
class Parsed:
    original: str
    amount: Amount | None
    name_words: tuple[str, ...]


_FRACTIONS = [("\u00bd", "0.5"), ("\u2153", "0.333"), ("\u2154", "0.667"), ("\u00bc", "0.25"), ("\u00be", "0.75")]
_TRIM = ".;:!?\"'"
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_BRACKETED = re.compile(r"\([^()]*\)")


def _decimal(token: str) -> float | None:
    if token.endswith("-") and _DECIMAL.fullmatch(token[:-1]):
        return float(token[:-1])  # "1-" in "1-1/3 cups" (a mixed number)
    return float(token) if _DECIMAL.fullmatch(token) else None


def _number(token: str) -> float | None:
    value = _decimal(token)
    if value is not None:
        return value
    parts = [p for p in token.split("/") if p]
    if len(parts) == 2:
        top, bottom = _decimal(parts[0]), _decimal(parts[1])
        if top is not None and bottom is not None and bottom > 0:
            return top / bottom
    span = [p for p in token.split("-") if p]
    if len(span) == 2:
        low, high = _decimal(span[0]), _decimal(span[1])
        if low is not None and high is not None:
            return low
    return None


def _number_with_unit(token: str) -> tuple[float, str] | None:
    """'200g' -> (200, 'g'); '1-2tbsp' -> (1, 'tbsp'); '150g/6oz' (two measures) -> (150, 'g')."""
    split = next((i for i, ch in enumerate(token) if ch.isalpha()), None)
    if not split:  # None, or a letter first
        return None
    value = _number(token[:split])
    unit = token[split:]
    if value is not None and unit in UNITS_BY_NAME:
        return value, unit
    measures = [part for part in token.split("/") if part]
    if "/" in token and measures:
        return _number_with_unit(measures[0])
    return None


def _tokens(text: str) -> list[str]:
    working = text.lower()
    for glyph, value in _FRACTIONS:
        working = working.replace(glyph, f" {value} ")
    # Notes in brackets are not part of the name: "rice (cooked)", "200g (soaked overnight) peas".
    working = _BRACKETED.sub(" ", working)
    # The name ends at a comma or an unclosed bracket: "chicken breast, diced".
    cut = min((i for i in (working.find(","), working.find("(")) if i >= 0), default=-1)
    if cut >= 0:
        working = working[:cut]
    tokens = [t.strip(_TRIM) for t in re.split(r"[ \t\n]+", working.replace("\u2013", "-"))]
    return [t for t in tokens if t]


def _is_whole_name(words: list[str]) -> bool:
    """A product whose name starts with a preparation word ("chopped tomatoes": the canned product)."""
    return bool(words) and " ".join(words[:-1] + [singular(words[-1])]) in WHOLE_NAMES


def _named(words: list[str]) -> list[str]:
    """The words that name the ingredient: preparation words go, and so does an "and" joining them
    ("peeled and sliced oregano")."""
    kept = [
        w for i, w in enumerate(words)
        if w not in PREPARATION_WORDS
        and not (w == "and" and 0 < i < len(words) - 1
                 and words[i - 1] in PREPARATION_WORDS and words[i + 1] in PREPARATION_WORDS)
    ]
    return kept or words


def _part_of(tokens: list[str]) -> tuple[set[str], list[str]] | None:
    """'juice of 1 lemon', 'zest and juice of 1 lime', 'juice/zest of one lemon': the parts named ({'juice'},
    {'zest'} or both) and the tokens after them (the fruit, possibly with its count first)."""
    parts: set[str] = set()
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in PART_WORDS:
            parts.update(PART_WORDS[token])
        elif not (parts and token == "and"):
            break
        index += 1
    if not parts:
        return None
    if index < len(tokens) and tokens[index] == "of":
        index += 1
    return parts, tokens[index:]


@lru_cache(maxsize=None)
def parse(text: str) -> Parsed:
    """Reads '2 cups cooked basmati rice', '½ onion', '200g spaghetti', 'Handful baby spinach', '6 eggs',
    'Juice of 1 lemon' into an amount and the ingredient's name words."""
    tokens = _tokens(text)

    # Leading number(s): "2", "1.5", "1/2", "1 1/2", "1-2" (the first), "200g" (number and unit).
    value: float | None = None
    attached: str | None = None
    if tokens and tokens[0] in LEADING_NUMBER_WORDS and len(tokens) > 1:
        value = LEADING_NUMBER_WORDS[tokens.pop(0)]  # "half garlic"
    while tokens:
        number = _number(tokens[0])
        if number is not None:
            value = (value or 0) + number
            tokens.pop(0)
            continue
        if value is not None and tokens[0] == "and" and len(tokens) > 1 and _number(tokens[1]) is not None:
            tokens.pop(0)  # "1 and 1/8 cup"
            continue
        if value is not None and tokens[0] == "x" and len(tokens) > 1 and (each := _number_with_unit(tokens[1])):
            value, attached = value * each[0], each[1]  # "2 x 400g": 800 g
            del tokens[:2]
            break
        if value is None and (with_unit := _number_with_unit(tokens[0])):
            value, attached = with_unit
            tokens.pop(0)
        break

    # "Juice of 1 lemon" is lemon juice, "zest of 2 limes" lime zest; zest and juice together need the whole
    # fruit. The amount is the number of fruit.
    if attached is None and (part := _part_of(tokens)):
        parts, rest = part
        if rest:
            count = _number(rest[0])
            if count is None:
                count = PART_NUMBERS.get(rest[0])
            if count is not None:
                value = count
                rest = rest[1:]
        fruit = _named(rest)
        if fruit:
            fruit = fruit[:-1] + [singular(fruit[-1])]
            words = fruit + sorted(parts) if len(parts) == 1 else fruit
            amount = Amount(value, COUNT_UNIT) if value is not None and value > 0 else None
            return Parsed(text, amount, tuple(words))

    unit = UNITS_BY_NAME.get(attached) if attached else None
    # A unit word counts as a unit only after a number ("2 whole"), or when it is vague or can only be a unit
    # ("handful spinach", "bunch spring onions"): "Whole milk" and "Head lettuce" are names.
    # Size and preparation words may come first: "small bunch mint", "large piece ginger".
    unit_word: str | None = None
    if unit is None:
        at = next((i for i, t in enumerate(tokens) if t not in PREPARATION_WORDS), len(tokens))
        found = UNITS_BY_NAME.get(tokens[at]) if at < len(tokens) else None
        if found and (value is not None or found.dimension == "vague" or tokens[at] in UNITS_WITHOUT_NUMBER):
            unit, unit_word = found, tokens.pop(at)
            if at < len(tokens) and tokens[at] == "of":
                tokens.pop(at)
    # A package or piece after the amount describes it ("14 oz jar enchilada sauce", "3cm piece ginger"),
    # when a name follows it: in "1/2 tsp cloves" the word is the ingredient.
    if unit is not None and len(tokens) > 1 and tokens[0] in UNITS_WITHOUT_NUMBER:
        tokens.pop(0)

    # "400g chopped tomatoes" is the canned product; "3 chopped tomatoes" is fresh tomatoes, chopped.
    name_words = tokens if (unit is not None or value is None) and _is_whole_name(tokens) else _named(tokens)
    if not name_words and unit_word in UNIT_WORDS_THAT_NAME_INGREDIENTS:
        # "3 cloves" (the spice): the word is the ingredient, not its unit.
        name_words, unit = [unit_word], None
    if unit is None and value is not None:
        unit = COUNT_UNIT
    if value is None and unit is not None and (unit.dimension == "vague" or unit_word in UNITS_WITHOUT_NUMBER):
        value = 1
    amount = Amount(value, unit) if value is not None and unit is not None and value > 0 else None
    return Parsed(text, amount, tuple(name_words))


def amount_of_quantity(text: str) -> Amount | None:
    """The amount in a kitchen quantity such as '1 bag', '6 eggs', '0.778 kg' or '3 whole'."""
    return parse(text or "").amount


def singular(word: str) -> str:
    """Makes the last word of a name singular. The same rule is applied to both sides of every comparison."""
    if len(word) <= 3 or word in KEEP_AS_IS:
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith("oes"):
        return word[:-2]
    if word.endswith(("ches", "shes", "sses", "xes", "zes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


# --- Availability -------------------------------------------------------------------------------------------

IMPLICIT, HAVE, UNCERTAIN, NOT_ENOUGH, MISSING = "implicit", "have", "uncertain", "not_enough", "missing"


@dataclass(frozen=True)
class Use:
    item_index: int  # position of the kitchen item in the inventory list
    consumed: float | None  # in the item's base unit; None when it cannot be worked out
    compatibility: str


@dataclass(frozen=True)
class Line:
    text: str
    identity: str
    status: str
    uses: tuple[Use, ...] = ()

    @property
    def is_available(self) -> bool:
        return self.status in (IMPLICIT, HAVE, UNCERTAIN)


@dataclass(frozen=True)
class RecipeMatch:
    lines: tuple[Line, ...] = field(default_factory=tuple)

    @property
    def matched_count(self) -> int:
        """Lines the user can cook with now, water included."""
        return sum(line.is_available for line in self.lines)

    @property
    def kitchen_matched_count(self) -> int:
        """Lines covered by something actually in the kitchen (water excluded)."""
        return sum(line.status in (HAVE, UNCERTAIN) for line in self.lines)


def _tolerance(scale: float) -> float:
    return max(abs(scale), 1) * 1e-6


def match_recipe(ingredients: list[str], inventory: list) -> RecipeMatch:
    """Matches every recipe line against the kitchen (objects with `name`, `quantity`, `days_left`).

    Each line takes kitchen amounts in order: the exact ingredient before a variant or substitute, then the
    item expiring soonest, then the item's id (its position when it has none). An amount taken by one line
    is not available to a later line of the same recipe, so the same quantity is never counted twice.
    """
    kitchen = [
        (index, item, identity(item.name or ""), amount_of_quantity(item.quantity or ""))
        for index, item in enumerate(inventory)
    ]
    remaining = {index: amount.base for index, _, _, amount in kitchen if amount is not None}

    def order(entry_fit):
        (index, item, _, _), fit = entry_fit
        item_id = getattr(item, "id", None)
        return _RANK[fit], item.days_left, item_id if item_id is not None else index

    def has_something_left(entry) -> bool:
        index, _, _, amount = entry
        if index not in remaining:
            return True  # unknown amount
        return remaining[index] > _tolerance(amount.base if amount else 1)

    lines: list[Line] = []
    for text in ingredients:
        need_identity = identity(text)
        if is_implicit(need_identity):
            lines.append(Line(text, need_identity, IMPLICIT))
            continue

        candidates = sorted(
            ((entry, fit) for entry in kitchen
             if (fit := compatibility_of_identities(entry[2], need_identity)) != NONE),
            key=order,
        )
        if not candidates:
            lines.append(Line(text, need_identity, MISSING))
            continue

        need = parse(text).amount
        if need is None or need.unit.dimension == "vague":
            # No amount, or a vague one ("handful"): usable, but how much is used is unknown.
            first = next((c for c in candidates if has_something_left(c[0])), None)
            if first:
                lines.append(Line(text, need_identity, UNCERTAIN, (Use(first[0][0], None, first[1]),)))
            else:
                lines.append(Line(text, need_identity, NOT_ENOUGH))
            continue

        still_needed = need.base
        uses: list[Use] = []
        for (index, _, _, amount), fit in candidates:
            if still_needed <= _tolerance(need.base) or amount is None or not amount.is_comparable(need):
                continue
            left = remaining.get(index)
            if left is None or left <= _tolerance(amount.base):
                continue
            taken = min(left, still_needed)
            remaining[index] = left - taken
            still_needed -= taken
            uses.append(Use(index, taken, fit))

        if still_needed <= _tolerance(need.base):
            lines.append(Line(text, need_identity, HAVE, tuple(uses)))
            continue
        other = next(
            (c for c in candidates
             if not (c[0][3] is not None and c[0][3].is_comparable(need)) and has_something_left(c[0])),
            None,
        )
        if other:
            # The rest may come from an item whose amount is in other units ("1 bottle").
            lines.append(Line(text, need_identity, UNCERTAIN, tuple(uses) + (Use(other[0][0], None, other[1]),)))
        else:
            lines.append(Line(text, need_identity, NOT_ENOUGH, tuple(uses)))
    return RecipeMatch(tuple(lines))
