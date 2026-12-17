"""Held-out test of ingredient matching: recipes the matching rules were never tuned on, labelled blind.

eval_matching.py scores the matcher on the 471 catalog recipes, the same lines the rules were tuned on, so
its scores are optimistic. This script uses the TheMealDB meals in the raw snapshot that are NOT in the
catalog (320 meals, about 4,300 ingredient lines), which no rule or test case was written from.

Protocol (see data/ingredient-rules/holdout/README.md):
  1. prepare  - writes the labelling sheet (no matcher output in it) and freezes the rules by hash.
  2. a person fills in the sheet by hand, from the ingredient names, without running the matcher.
  3. score    - scores the frozen matcher once. The first result is kept and never overwritten; if the
                rules or matcher changed since prepare, the score is refused (it would not be held out).

Usage:
    cd backend
    python -m evaluation.holdout_matching prepare
    python -m evaluation.holdout_matching score            # once every row is labelled
    python -m evaluation.holdout_matching score --final    # or: the rows labelled so far are the sample
    python -m evaluation.holdout_matching bootstrap        # wider intervals that resample whole ingredients/recipes
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import random
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from services import ingredient_matcher as M
from services.ingredient_normalizer import normalize

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from build_mealdb_catalog import ingredient_line, ingredient_pairs  # noqa: E402

HOLDOUT = ROOT / "data/ingredient-rules/holdout"
SHEET = HOLDOUT / "labels.csv"
FROZEN = HOLDOUT / "frozen.json"
FIRST_RESULT = HOLDOUT / "first-result.json"
LABELS = json.loads((ROOT / "data/ingredient-rules/match-labels.json").read_text(encoding="utf-8"))
ITEMS = list(LABELS["matches"])
FROZEN_FILES = [
    "data/ingredient-rules/ingredient-rules.json",
    "ios/Remmi/Resources/ingredient-rules.json",
    "backend/services/ingredient_matcher.py",
    "ios/Remmi/Services/IngredientMatcher.swift",
]


def holdout_lines() -> list[dict]:
    meals = json.loads((ROOT / "data/recipe-catalog/themealdb/raw/meals.json").read_text(encoding="utf-8"))
    catalog = json.loads((ROOT / "data/recipe-catalog/themealdb/catalog.json").read_text(encoding="utf-8"))
    used = {recipe["key"] for recipe in catalog}
    return [
        {"meal": meal["idMeal"], "line": ingredient_line(measure, name), "measure": measure, "name": name}
        for meal in meals if f"mealdb:{meal['idMeal']}" not in used
        for measure, name in ingredient_pairs(meal)
    ]


def label_key(line: dict) -> str:
    """Same as eval_matching: the stored name plus measure words that change the ingredient (juice, zest...)."""
    words = line["measure"].lower().replace("/", " ").split()
    tags = [tag for tag in LABELS["tags"] if tag in words or (tag == "yolk" and "yolkes" in words)]
    name = line["name"].strip().lower()
    return f"{name} [{'+'.join(tags)}]" if tags else name


def hashes() -> dict:
    return {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in FROZEN_FILES}


def prepare() -> None:
    if SHEET.exists():
        sys.exit(f"{SHEET.relative_to(ROOT)} already exists; delete it first to start a new held-out set.")
    lines = holdout_lines()
    groups = defaultdict(list)
    for line in lines:
        groups[label_key(line)].append(line["line"])
    keys = sorted(groups)
    random.Random(20261216).shuffle(keys)  # random order: labelling only the first N rows is a random sample
    HOLDOUT.mkdir(parents=True, exist_ok=True)
    with SHEET.open("w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        out.writerow(["row", "ingredient", "lines", "examples", "can_use"])
        for row, key in enumerate(keys, 1):
            examples = " | ".join(list(dict.fromkeys(groups[key]))[:3])
            out.writerow([row, key, len(groups[key]), examples, ""])
    FROZEN.write_text(json.dumps({
        "prepared": date.today().isoformat(),
        "meals": sorted({line["meal"] for line in lines}, key=int),
        "lines": len(lines),
        "items": ITEMS,
        "sha256": hashes(),
    }, indent=2) + "\n", encoding="utf-8")
    print(f"{len(lines)} held-out lines from {len(set(l['meal'] for l in lines))} meals, "
          f"{len(keys)} distinct ingredients -> {SHEET.relative_to(ROOT)}")
    print(f"rules frozen -> {FROZEN.relative_to(ROOT)}")


def read_labels() -> dict[str, set[str]]:
    by_name = {item.lower(): item for item in ITEMS}
    labels, problems = {}, []
    with SHEET.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            cell = row["can_use"].strip()
            if not cell:
                continue  # not labelled yet
            if cell.lower() == "none":
                labels[row["ingredient"]] = set()
                continue
            items = {part.strip().lower() for part in cell.replace(",", ";").split(";") if part.strip()}
            unknown = items - by_name.keys()
            if unknown:
                problems.append(f"row {row['row']}: unknown item(s) {sorted(unknown)}")
            labels[row["ingredient"]] = {by_name[i] for i in items if i in by_name}
    if problems:
        sys.exit("Fix these cells (use the 24 item names exactly, separated by ';', or 'none'):\n  " + "\n  ".join(problems))
    return labels


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a proportion k/n (Wilson score interval; sound even when k = 0 or n)."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def evaluate(lines, labels, predict) -> dict:
    counts, errors = Counter(), Counter()
    for line in lines:
        truth_items = labels[label_key(line)]
        for item in ITEMS:
            truth, said = item in truth_items, predict(item, line["line"])
            outcome = ("correct" if truth else "false_positive") if said else ("false_negative" if truth else "correct_non_match")
            counts[outcome] += 1
            if outcome.startswith("false"):
                errors[(outcome, item, line["line"])] += 1
    tp, fp, fn = counts["correct"], counts["false_positive"], counts["false_negative"]
    return {
        "correct_matches": tp, "false_positives": fp, "false_negatives": fn,
        "correct_non_matches": counts["correct_non_match"],
        "precision": tp / max(1, tp + fp), "precision_95ci": wilson(tp, tp + fp),
        "recall": tp / max(1, tp + fn), "recall_95ci": wilson(tp, tp + fn),
        "errors": [{"kind": k, "item": i, "line": t, "times": n} for (k, i, t), n in errors.most_common()],
    }


def parsing(lines) -> dict:
    """Lines whose parsed ingredient equals TheMealDB's stored ingredient name (needs no hand labels)."""
    misread = []
    for line in lines:
        name = M.identity(line["name"])
        measure = line["measure"].lower()
        juice, zest = "juice" in measure, "zest" in measure
        stored = name if juice and zest else f"{name} juice" if juice else f"{name} zest" if zest else name
        if M.identity(line["line"]) != stored:
            misread.append({"line": line["line"], "read_as": M.identity(line["line"]), "stored": stored})
    return {"read_as_stored": len(lines) - len(misread), "lines": len(lines),
            "rate_95ci": wilson(len(lines) - len(misread), len(lines)), "misread": misread}


def score() -> None:
    if not FROZEN.exists():
        sys.exit("Run 'prepare' first.")
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    changed = [path for path, digest in hashes().items() if frozen["sha256"].get(path) != digest]
    if changed and "--allow-changed" not in sys.argv:
        sys.exit("The matcher or its rules changed after the held-out set was frozen, so this would no longer be "
                 "a held-out score:\n  " + "\n  ".join(changed) +
                 "\nReport the first result (first-result.json), or prepare a new held-out set from unseen data. "
                 "(--allow-changed runs anyway, for diagnosis only; the result is not kept.)")
    lines = holdout_lines()
    labels = read_labels()
    labelled = [line for line in lines if label_key(line) in labels]
    total_keys = len({label_key(line) for line in lines})
    if not labelled:
        sys.exit("No rows labelled yet: fill the can_use column of labels.csv.")
    if len(labels) < total_keys and "--final" not in sys.argv:
        sys.exit(f"{len(labels)} of {total_keys} rows labelled. Scoring shows the matcher's answers, which could sway "
                 "the rest of the labelling, so it runs only on a finished sheet. To stop early, run with --final: "
                 "the rows are in random order, so the labelled ones are a random sample.")
    result = {
        "scored": date.today().isoformat(),
        "labelled_ingredients": f"{len(labels)} of {total_keys}",
        "labelled_lines": f"{len(labelled)} of {len(lines)}",
        "pairs": len(labelled) * len(ITEMS),
        "current_matcher": evaluate(labelled, labels, lambda item, text: M.compatibility(item, text) != M.NONE),
        "old_normalizer": evaluate(labelled, labels, lambda item, text: normalize(item) == normalize(text)),
        "parsing": parsing(lines),
    }
    print(f"Held-out set: {result['labelled_lines']} lines labelled ({result['labelled_ingredients']} ingredients), "
          f"x {len(ITEMS)} kitchen items = {result['pairs']} pairs")
    if len(labels) < total_keys:
        print("  (partial labelling: rows are in random order, so this is a random sample of ingredients)")
    for name in ("current_matcher", "old_normalizer"):
        r = result[name]
        p, (plo, phi), rc, (rlo, rhi) = r["precision"], r["precision_95ci"], r["recall"], r["recall_95ci"]
        print(f"\n{name.replace('_', ' ')}: correct matches {r['correct_matches']}, false positives "
              f"{r['false_positives']}, false negatives {r['false_negatives']}")
        print(f"  precision {p:.1%} (95% CI {plo:.1%}-{phi:.1%}), recall {rc:.1%} (95% CI {rlo:.1%}-{rhi:.1%})")
        if name == "current_matcher":
            for e in r["errors"]:
                print(f"    {e['kind'].replace('_', ' ')}: {e['item']} for {e['line']!r}" + (f" (x{e['times']})" if e["times"] > 1 else ""))
    pr = result["parsing"]
    lo, hi = pr["rate_95ci"]
    print(f"\nlines read as their stored ingredient: {pr['read_as_stored']} of {pr['lines']} "
          f"({pr['read_as_stored'] / pr['lines']:.1%}, 95% CI {lo:.1%}-{hi:.1%})")
    if changed:
        print("\nNOT A HELD-OUT RESULT: the rules changed after freezing. Not saved.")
    elif FIRST_RESULT.exists():
        print(f"\nThe held-out result to report is the first one, kept in {FIRST_RESULT.relative_to(ROOT)}.")
    else:
        FIRST_RESULT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(f"\nFirst result saved to {FIRST_RESULT.relative_to(ROOT)}; this is the number to report.")


def bootstrap(reps: int = 10_000) -> None:
    """Cluster-bootstrap 95% intervals for the held-out precision and recall.

    The Wilson intervals in first-result.json treat all pairs as independent, but one ingredient appears in many
    lines and one label decision covers all of them, so those intervals are too narrow. This resamples whole
    ingredients (the unit of labelling) and, separately, whole recipes, with replacement. It uses the same frozen
    matcher and labels, changes neither, and leaves first-result.json untouched.
    """
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    if any(frozen["sha256"].get(path) != digest for path, digest in hashes().items()):
        sys.exit("The matcher or its rules changed after freezing; the bootstrap would not describe the held-out result.")
    if not FIRST_RESULT.exists():
        sys.exit("Run 'score' first.")
    labels = read_labels()
    lines = [line for line in holdout_lines() if label_key(line) in labels]
    by_ingredient, by_recipe = defaultdict(lambda: [0, 0, 0]), defaultdict(lambda: [0, 0, 0])
    for line in lines:
        truth_items = labels[label_key(line)]
        for item in ITEMS:
            truth, said = item in truth_items, M.compatibility(item, line["line"]) != M.NONE
            slot = 0 if truth and said else 1 if said else 2 if truth else None
            if slot is not None:
                by_ingredient[label_key(line)][slot] += 1
                by_recipe[line["meal"]][slot] += 1
    all_keys = {label_key(line) for line in lines}
    all_meals = {line["meal"] for line in lines}

    def intervals(clusters: dict, universe: set) -> dict:
        counts = [clusters.get(c, [0, 0, 0]) for c in sorted(universe)]  # clusters with no matches still count
        rng = random.Random(20261216)
        precision, recall = [], []
        for _ in range(reps):
            tp = fp = fn = 0
            for c in rng.choices(counts, k=len(counts)):
                tp, fp, fn = tp + c[0], fp + c[1], fn + c[2]
            precision.append(tp / max(1, tp + fp))
            recall.append(tp / max(1, tp + fn))
        pick = lambda xs: (sorted(xs)[int(0.025 * reps)], sorted(xs)[int(0.975 * reps) - 1])
        return {"clusters": len(counts), "precision_95ci": pick(precision), "recall_95ci": pick(recall)}

    first = json.loads(FIRST_RESULT.read_text(encoding="utf-8"))["current_matcher"]
    result = {"reps": reps, "point": {"precision": first["precision"], "recall": first["recall"]},
              "by_ingredient": intervals(by_ingredient, all_keys), "by_recipe": intervals(by_recipe, all_meals)}
    print(f"held-out precision {first['precision']:.1%}, recall {first['recall']:.1%} (from first-result.json)")
    print(f"  pairs as independent (Wilson): precision {first['precision_95ci'][0]:.1%}-{first['precision_95ci'][1]:.1%}, "
          f"recall {first['recall_95ci'][0]:.1%}-{first['recall_95ci'][1]:.1%}")
    for name in ("by_ingredient", "by_recipe"):
        r = result[name]
        print(f"  cluster bootstrap {name.replace('_', ' ')} ({r['clusters']} clusters, {reps} reps): "
              f"precision {r['precision_95ci'][0]:.1%}-{r['precision_95ci'][1]:.1%}, "
              f"recall {r['recall_95ci'][0]:.1%}-{r['recall_95ci'][1]:.1%}")
    (HOLDOUT / "bootstrap.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"saved to {(HOLDOUT / 'bootstrap.json').relative_to(ROOT)}")


if __name__ == "__main__":
    {"prepare": prepare, "score": score, "bootstrap": bootstrap}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: sys.exit(__doc__))()
