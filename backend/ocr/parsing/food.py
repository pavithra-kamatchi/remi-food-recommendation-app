"""Food / non-food / unknown, for an item that has ALREADY been identified as a purchased product.

Identifying a purchase (parser.py) and deciding whether it is food are separate questions: grocery receipts
carry batteries, bags and detergent, and the parser must keep those as purchases. This classifier is a
transparent, conservative stand-in until the ingredient-normalization component exists:

  evidence  = name words matching generic food cues (lexicon.FOOD) or non-food cues (lexicon.NON_FOOD),
              allowing one OCR edit for words of 5+ letters and plural/prefix forms; a purchase sold by weight
              (lb/kg) is weak food evidence (produce, deli, meat counters)
  decision  = 'food' or 'non_food' only when that side has evidence and the other has none; otherwise
              'unknown' (no evidence, or conflicting evidence such as "fish oil capsules")
No accuracy is reported for this: no dataset in the development set labels food vs non-food.
"""

from __future__ import annotations

import re


from .lexicon import FOOD, NON_FOOD
from .tokens import within_one_edit

FOOD_PREFIXES = tuple(w for w in FOOD if len(w) >= 5)
NON_FOOD_PREFIXES = tuple(w for w in NON_FOOD if len(w) >= 5)


def _words(name: str) -> list[str]:
    return [w for w in re.split(r"[^A-Z]+", name.upper().replace("0", "O")) if len(w) >= 3]


def _hit(word: str, vocab: set, prefixes: tuple) -> str | None:
    if word in vocab:
        return word
    if len(word) >= 6:  # one OCR edit / plural-prefix only on longer words (SHIRO is not SHIRT)
        for v in prefixes:
            if word.startswith(v) or within_one_edit(word, v):
                return v
    return None


def classify(name: str, *, weight_unit: str | None = None) -> dict:
    words = _words(name or "")
    food = sorted({h for w in words if (h := _hit(w, FOOD, FOOD_PREFIXES))})
    non = sorted({h for w in words if (h := _hit(w, NON_FOOD, NON_FOOD_PREFIXES))})
    evidence = [f"food word: {w}" for w in food] + [f"non-food word: {w}" for w in non]
    if weight_unit in ("lb", "kg", "g", "oz"):
        evidence.append(f"sold by weight ({weight_unit})")
    has_food = bool(food) or weight_unit in ("lb", "kg")
    if has_food and not non:
        cls = "food"
    elif non and not food:
        cls = "non_food"
    else:
        cls = "unknown"
    if not evidence:
        evidence = ["no food or non-food cue in the name"]
    elif cls == "unknown":
        evidence.append("conflicting cues")
    return {"class": cls, "evidence": evidence}
