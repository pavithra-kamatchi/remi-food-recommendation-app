# Archived catalog: Ye Old American (not shown in the app)

This was Remmi's bundled catalog until it was replaced by the TheMealDB catalog (`../themealdb/`). It is
kept unchanged so earlier experiments can be reproduced; the app no longer loads it.

`recipe-catalog.json` holds 3,770 recipes adapted from the **Ye Old American Recipe Book** collection in the
[Open Recipe Archive](https://github.com/AdamBouhmad/open-recipe-archive/tree/main/collections/ye-old-american).
The upstream collection has 5,605 public-domain recipes from historical cookbooks. Every included recipe has
at most eight listed ingredients and at most eight direction steps. Author, source title, year, URL and
public-domain status are kept per recipe.

To regenerate it from an upstream `recipes.jsonl` file:

```sh
python3 tools/prepare_ye_old_american_catalog.py /path/to/recipes.jsonl data/recipe-catalog/ye-old-american/recipe-catalog.json
```

Caveat for anyone reusing it: cooking minutes in this file were *estimated* from step count (5 minutes
per step, 10 to 180) and every recipe is labelled `Easy` with budget `Any`. Those are demo values, not
facts from the source. Dietary tags are empty.

To decode it with the current app code, note that its records use the older shape (`minutes` as a number,
plain-string `ingredients`, attribution with `author`/`workTitle`/`year`/`sourceURL`).
