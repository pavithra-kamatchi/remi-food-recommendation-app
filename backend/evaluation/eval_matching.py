"""How accurately kitchen items are matched to catalog ingredient lines, against a hand-written answer key.

For each of 24 common kitchen items and each of the catalog's 3,897 ingredient lines, the matcher says
whether the item can be used for the line; data/ingredient-rules/match-labels.json says whether it should.
Reports correct matches, false positives and false negatives for the current matcher
(services/ingredient_matcher.py, the same rules as the app) and for the old name normalizer, plus how many
lines are read as their stored ingredient.

Usage:
    cd backend
    python -m evaluation.eval_matching
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from services import ingredient_matcher as M
from services.ingredient_normalizer import normalize

ROOT = Path(__file__).resolve().parents[2]
LABELS = json.loads((ROOT / "data/ingredient-rules/match-labels.json").read_text(encoding="utf-8"))
CATALOG = json.loads((ROOT / "data/recipe-catalog/themealdb/catalog.json").read_text(encoding="utf-8"))
CASES = json.loads((ROOT / "data/ingredient-rules/test-cases.json").read_text(encoding="utf-8"))
LINES = [line for recipe in CATALOG for line in recipe["ingredients"]]


def label_key(line: dict) -> str:
    """The stored ingredient name, with the measure words that change which ingredient it is."""
    words = line["measure"].lower().replace("/", " ").split()
    tags = [tag for tag in LABELS["tags"] if tag in words or (tag == "yolk" and "yolkes" in words)]
    name = line["name"].strip().lower()
    return f"{name} [{'+'.join(tags)}]" if tags else name


def score(predict) -> dict:
    counts = Counter()
    errors = {"false_positive": Counter(), "false_negative": Counter()}
    for item, should in LABELS["matches"].items():
        should = set(should)
        for line in LINES:
            truth = label_key(line) in should
            said = predict(item, line["line"])
            if truth and said:
                counts["correct"] += 1
            elif said:
                counts["false_positive"] += 1
                errors["false_positive"][(item, line["line"])] += 1
            elif truth:
                counts["false_negative"] += 1
                errors["false_negative"][(item, line["line"])] += 1
    return {"counts": counts, "errors": errors}


def parsed_lines() -> tuple[int, int]:
    """Lines read as their stored ingredient, and lines deliberately read differently (listed exceptions)."""
    exceptions = {e["line"] for e in CASES["catalogExceptions"]}
    ok = 0
    for line in LINES:
        name = M.identity(line["name"])
        measure = line["measure"].lower()
        juice, zest = "juice" in measure, "zest" in measure
        stored = name if juice and zest else f"{name} juice" if juice else f"{name} zest" if zest else name
        ok += M.identity(line["line"]) == stored
    return ok, len(exceptions)


def main() -> None:
    results = {
        "current matcher": score(lambda item, text: M.compatibility(item, text) != M.NONE),
        "old normalizer": score(lambda item, text: normalize(item) == normalize(text)),
    }
    total = len(LINES) * len(LABELS["matches"])
    should = sum(1 for item, keys in LABELS["matches"].items() for line in LINES if label_key(line) in set(keys))
    print(f"{len(LABELS['matches'])} kitchen items x {len(LINES)} catalog lines = {total} pairs; "
          f"{should} should match")
    for name, result in results.items():
        c = result["counts"]
        precision = c["correct"] / max(1, c["correct"] + c["false_positive"])
        recall = c["correct"] / max(1, c["correct"] + c["false_negative"])
        print(f"\n{name}: correct {c['correct']}, false positives {c['false_positive']}, "
              f"false negatives {c['false_negative']} (precision {precision:.1%}, recall {recall:.1%})")
        for kind in ("false_positive", "false_negative"):
            errors = result["errors"][kind]
            if errors:
                print(f"  {kind.replace('_', ' ')}s:")
                for (item, text), n in errors.most_common(12):
                    print(f"    {item} for {text!r}" + (f" (x{n})" if n > 1 else ""))
    ok, exceptions = parsed_lines()
    print(f"\ncatalog lines read as their stored ingredient: {ok} of {len(LINES)} "
          f"({exceptions} listed exceptions, each with its reason in data/ingredient-rules/test-cases.json)")


if __name__ == "__main__":
    main()
