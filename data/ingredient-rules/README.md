# Ingredient rules

`ingredient-rules.json` is the one set of rules for reading recipe lines ("2 cloves crushed Garlic") and
deciding whether a kitchen item can be used for them. The app (`ios/Remmi/Services/IngredientMatcher.swift`)
and the server (`backend/services/ingredient_matcher.py`) both load this file, and the code in the two
languages follows the same steps, so they give the same answers.

## What the rules hold

| Key | Meaning |
| --- | --- |
| `units`, `unitsWithoutNumber` | Unit names, their dimension (mass, volume, count, vague) and size; units that can stand without a number ("bunch mint") |
| `unitWordsThatNameIngredients` | Unit words that are the ingredient when nothing else is named ("1/2 tsp cloves") |
| `leadingNumberWords`, `partWords`, `partNumbers` | "half an onion", "juice of 1 lemon", "zest of two limes" |
| `preparationWords` | Words that describe preparation and are dropped from the name ("chopped onion" is onion) |
| `wholeNames` | Products whose name starts with a preparation word. They are kept whole when the line has a unit or no number: "400g chopped tomatoes" is the canned product, but "3 chopped tomatoes" is fresh tomatoes, chopped |
| `keepAsIs`, `aliases` | Names that must not be singularised; different names for the same product |
| `families` | A specific item can be used for a general line: basmati rice for "rice". Never the other way round: plain rice is not used for "basmati rice", milk is not used for "almond milk" |
| `madeFrom` | A whole item can supply a part: a lemon for "juice of 1 lemon", eggs for "2 egg yolks". Never the other way round |
| `implicit` | Lines assumed to be available (water) |

Juice and zest keep their preparation in the name: "Juice of 1 Lemon" reads as `lemon juice`, so bottled lemon
juice matches it exactly, and a whole lemon matches it as a substitute.

## Changing the rules

1. Edit `data/ingredient-rules/ingredient-rules.json`.
2. Copy it into the app: `cp data/ingredient-rules/ingredient-rules.json ios/Remmi/Resources/ingredient-rules.json`.
   A test fails if the two copies differ. The Swift test package reads the app copy through a symlink.
3. Add a case to `test-cases.json` for the change, and check that both test suites pass.

Prefer a narrow rule (an alias for one product) to a broad one (a family or a new preparation word). A broad rule
raises the number of matches, but it can match products that are not the same.

## Test data

- `test-cases.json`: cases shared by both test suites. `identities` and `amounts` test reading a line; `compatibility`
  tests matching a kitchen item to a line. `catalogExceptions` lists the catalog lines that are not read as
  their stored ingredient name, each with the reason (mostly malformed source data).
- `match-labels.json`: the hand-made answer key used by `backend/evaluation/eval_matching.py`. It says which
  catalog lines each of 24 kitchen items should match.

## Running the checks

```sh
cd backend
.venv/bin/python -m pytest -q api/tests/test_ingredient_parsing.py api/tests/test_ingredient_matching.py
.venv/bin/python -m evaluation.eval_matching

cd ../ios/LogicTests
swift test   # needs Xcode, not just the Command Line Tools
```

## Held-out test

The rules were tuned on the catalog lines, so `eval_matching.py` scores are optimistic. For an unbiased score, see [holdout/README.md](holdout/README.md): it uses 320 TheMealDB meals that are not in the catalog, labelled blind, and scored once.
