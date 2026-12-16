# Recipe catalog: TheMealDB

**Recipe data and imagery: [TheMealDB](https://www.themealdb.com/).**

The app's recipe catalog (`ios/Remmi/Resources/recipe-catalog.json`) and the backend's catalog recipes
both come from `catalog.json` in this folder. The two files are byte-identical (a backend test checks this).

| File | What it is |
|---|---|
| `raw/meals.json` | TheMealDB API output, unchanged: every meal returned by `search.php?f=a…z` and `f=0…9` |
| `raw/manifest.json` | Retrieval date, endpoints and per-letter counts, SHA-256 of `meals.json` |
| `catalog.json` | The selected recipes in Remmi's format (built from the raw snapshot) |
| `selection-report.json` | How many meals qualified, how many were selected, and why the rest were not |

## Source and terms

- Data was fetched only through TheMealDB's official JSON API (`https://www.themealdb.com/api/json/v1/1/`),
  one request per second, using the free test key `1`. TheMealDB allows that key for development and
  educational use. **A public App Store release needs a paid TheMealDB key** and a recheck of its terms.
- Nothing was scraped. Photos are not stored in the repository or bundled with the app: the app loads each
  photo from TheMealDB's image server when it is shown, using TheMealDB's own thumbnail sizes (`/small`,
  `/medium`, `/large`), and caches it on the device (memory and up to 150 MB on disk), so photos seen once
  also work offline. A recipe whose photo cannot be loaded shows the app's usual gradient artwork.
- Every recipe keeps its credit: it says "via TheMealDB" in the list, and its detail page credits TheMealDB
  for the recipe data and photo and links to the recipe on TheMealDB and to the original source TheMealDB
  lists (`strSource`), when there is one.
- TheMealDB marks none of these images as Creative Commons (`strCreativeCommonsConfirmed` is empty for every
  meal), so they are used only as TheMealDB serves them, with credit, not copied.

## Rebuilding

```sh
python3 tools/fetch_mealdb_catalog.py data/recipe-catalog/themealdb/raw   # optional: a new snapshot (about 40 s)
python3 tools/build_mealdb_catalog.py                                     # deterministic: same snapshot, same catalog
```

Evaluation should use the committed snapshot rather than a new fetch: TheMealDB adds and edits meals, so a
new fetch can change the catalog.

## Selection (snapshot of 2026-12-16)

TheMealDB's site reports 793 meals; the API's letter search returned **791**. Of those:

| Step | Meals |
|---|---|
| More than 12 ingredients | −216 |
| Needs alcohol (wine, beer, spirits, sherry, cider, or tagged "Alcoholic") | −33 |
| Premium or hard-to-find ingredient (lobster, crab, oysters, mussels, clams, monkfish, sea bass, duck, veal, saffron, truffle oil, squid, goose fat, kidney, salt cod) | −19 |
| Instructions longer than 2,500 characters | −5 |
| Goat category | −2 |
| **Qualifying** | **516** |
| Desserts capped at 15% of the 500 target (75 of 120 qualifying, simplest first) | −45 |
| **In the catalog** | **471** |

So fewer than 500 recipes meet the criteria; the catalog was not padded to reach 500. Mirin, rice wine and
Shaoxing wine are kept: they are sold as cooking seasonings. Within each group, recipes with fewer
ingredients (then shorter instructions) are preferred, and ties go to the lower TheMealDB id, so the
selection is reproducible. The catalog spans 62 cuisines and 13 categories.

## What is kept, and what is not invented

- **Kept as published:** recipe name, every ingredient with its measure (`"3 tbs"` + `"Unsalted Butter"` →
  `"3 tbs Unsalted Butter"`; usage-only measures such as `"Garnish"` become `"Sour Cream (garnish)"`), and
  the instructions, split into the source's own lines. Only bare `STEP 1` headings and leading step numbers
  are removed, because the app numbers steps itself. Each ingredient's measure and name are also stored
  separately (`ingredients[].measure`, `ingredients[].name`) for quantity matching.
- **Not invented:** TheMealDB gives no cooking time, difficulty, price or nutrition, so `minutes`, `ability`
  and `budget` are `null` and nothing about nutrition is stored. The app shows no time for these recipes; a
  specific time, difficulty or budget filter leaves them out, and the recommendation engine scores an
  unknown value halfway between a match and a mismatch (it neither rewards nor penalises it).
- **Dietary tags:** only `Vegetarian` and `Vegan`, and only when TheMealDB itself labels the meal so (its
  category or tags). A label is dropped when an ingredient contradicts it. Ten meals TheMealDB files under
  Vegetarian list chicken stock, bacon, sausages, ground pork, lard or Worcestershire sauce, so they are not
  tagged. Result: 76 recipes tagged Vegetarian, 6 also Vegan. No other dietary claims (gluten-free, halal…)
  are made.

## Ids

Every catalog recipe's id is `mealdb:<TheMealDB idMeal>`, in the app (`Recipe.id`) and in the backend
(`recipes.key`). The app's 13 original recipes use `recipe:<name>` on both sides. Ratings and community
rankings look recipes up by this key (`GET /recipes/by-key?key=…`), never by name.
