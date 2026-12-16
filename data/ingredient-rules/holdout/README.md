# Held-out test of ingredient matching

The scores from `backend/evaluation/eval_matching.py` come from the 471 catalog recipes. Those are the same lines the matching rules were tuned on, so the scores are optimistic. This folder holds a test the rules never saw: the 320 TheMealDB meals in the raw snapshot that are not in the catalog (4,266 ingredient lines, 724 distinct ingredients).

These meals were left out of the catalog for set reasons: more than 12 ingredients, alcohol, premium ingredients, very long instructions, or goat. So they are a bit more complex than the catalog's recipes. Mention this when you report the result.

| File | What it is |
| --- | --- |
| `labels.csv` | The labelling sheet: one row per distinct ingredient, in random order, with example lines. It contains no matcher output. |
| `frozen.json` | The SHA-256 of the rules and the matcher (Python and Swift) when the sheet was made, plus the meal IDs used. |
| `bootstrap.json` | Wider 95% intervals from `python -m evaluation.holdout_matching bootstrap`, which resamples whole ingredients and whole recipes. Report these alongside the first result. |
| `first-result.json` | Written by the first full scoring run and never overwritten. This is the number to report. |

## Protocol

1. **Don't change the matcher or rules** (`ingredient-rules.json`, `ingredient_matcher.py`, `IngredientMatcher.swift`) until the score is recorded. If any of them changes, scoring is refused, because the result would no longer be held out.
2. **Label by hand, blind.** Fill in the `can_use` column from the ingredient name and the example lines only. Don't run the matcher on these lines, and don't look at what it says.
3. **Score once:**
   ```
   cd backend
   .venv/bin/python -m evaluation.holdout_matching score
   ```
   This runs only when every row is labelled. To stop early, use `score --final`. The rows are in random order, so the rows you labelled are a random sample. Run `--final` only when you're done labelling.
4. **Report `first-result.json`,** including the 95% confidence intervals. If you then fix errors, the held-out score is still the first one. Any later score is no longer held out unless it comes from new unseen data.

## How to fill in `can_use`

Write the kitchen items a cook could use for that ingredient **without changing what the recipe asks for**. Separate items with `;`. Write `none` if no item fits. Leave a cell empty only if you haven't labelled that row yet.

There are 24 kitchen items; write them exactly as here:
Eggs, Spinach, Rice, Chicken breast, Onion, Garlic, Tomatoes, Olive oil, Potatoes, Cheddar cheese, Milk, Butter, Salt, Flour, Sugar, Lemon, Carrots, Pasta, Black beans, Ground beef, Bread, Yogurt, Bell pepper, Soy sauce

These are the same rules as the main answer key (`../match-labels.json`).

**Yes:**
- The same ingredient.
- A specific kind for a general request. For example, Cheddar cheese for "cheese", or Olive oil for "oil".
- The part a recipe asks for. For example, Lemon for "lemon juice" or "zest of 1 lemon", and Eggs for yolks or whites.
- Salted and unsalted butter count as the same ingredient, and so do sea and kosher salt.

**No:**
- A general item for a specified kind. For example, Rice for "basmati rice", Onion for "red onion", Milk for "whole milk", Pasta for "spaghetti", or Tomatoes for canned chopped tomatoes.
- A sibling kind. For example, Milk for "almond milk".
- A different product. For example, Milk for "coconut milk", or anything for stock or powders.

An ingredient tagged `[juice]`, `[zest]`, `[yolk]` and so on had that word in its measure. For example, "Juice of 1" with Lemon gives `lemon [juice]`.

Ideally, ask someone who didn't work on the matcher to label the sheet, or have two people label it separately and report how often they agree.
