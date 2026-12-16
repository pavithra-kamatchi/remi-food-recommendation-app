# Bundled recipe catalog

`ios/Remmi/Resources/recipe-catalog.json` contains 3,770 recipes adapted from the **Ye Old American Recipe Book** collection in the [Open Recipe Archive](https://github.com/AdamBouhmad/open-recipe-archive/tree/main/collections/ye-old-american). The upstream collection contains 5,605 public-domain recipes sourced from historical cookbooks. Every included recipe has at most eight listed ingredients and at most eight direction steps.

The upstream records identify cookbook authors, source titles, years, URLs, and public-domain status. That attribution is retained per recipe and displayed on its detail page. Ingredient lines and numbered directions are reformatted for Remmi; recipe text is not presented as a student submission.

To regenerate the app resource from an upstream `recipes.jsonl` file:

```sh
python3 tools/prepare_recipe_catalog.py /path/to/recipes.jsonl ios/Remmi/Resources/recipe-catalog.json
```

Cooking minutes are estimated from step count only to keep the app's existing time filters and recommendation score working. The source does not provide cooking times, budget values, or dietary analysis. Dietary tags are therefore left empty and the budget is set to `Any`; treat the estimated time and `Easy` label as demo metadata, not verified recipe facts.
