# Recipe catalogs

| Folder | Status |
|---|---|
| [`themealdb/`](themealdb/README.md) | **Current.** 471 recipes, bundled in the app and seeded into the backend |
| [`ye-old-american/`](ye-old-american/README.md) | Archived. 3,770 historical recipes, kept for earlier experiments; not shown |

The app always also shows its 13 original recipes (`MockData.sampleRecipes`) and community-submitted recipes.

## Notes for related work (recommendation integration, quantity matching)

- Recipe ids are now shared: `mealdb:<id>` (catalog), `recipe:<name>` (the 13 originals) and
  `community:<uuid>` / `backend:<id>` (community). The backend stores the first two in `recipes.key`.
- `Recipe.minutes`, `ability` and `budget` are optional (`Int?` / `String?` in Swift; nullable in the
  backend). Catalog recipes carry estimates (see [`themealdb/README.md`](themealdb/README.md)), flagged by
  `Recipe.isEstimated` in the app and `estimated` in the backend. A recipe with no value at all is scored
  0.5 by both recommenders (`RecommendationEngine.unknownFit`, `UNKNOWN_FIT` in
  `backend/services/recommendation_service.py`).
- Ingredient lines keep TheMealDB's measures, which include British units and words (`"3 tbs"`, `"1 large"`,
  `"Garnish"`, `"to taste"`, `"½ tsp"`). `catalog.json` also stores the measure and the ingredient name
  separately for each line.
