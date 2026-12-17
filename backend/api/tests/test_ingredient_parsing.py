"""Ingredient parsing: which ingredient a text names, and how much of it (services/ingredient_matcher.py).

Expected answers come from data/ingredient-rules/test-cases.json, which the iOS IngredientParsingTests check
too, so the server and the app read every text the same way.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from services import ingredient_matcher as M

ROOT = Path(__file__).resolve().parents[3]
CASES = json.loads((ROOT / "data/ingredient-rules/test-cases.json").read_text(encoding="utf-8"))
CATALOG = json.loads((ROOT / "data/recipe-catalog/themealdb/catalog.json").read_text(encoding="utf-8"))
CATALOG_LINES = [line for recipe in CATALOG for line in recipe["ingredients"]]


def test_the_app_bundles_the_same_rules():
    rules = ROOT / "data/ingredient-rules/ingredient-rules.json"
    assert rules.read_bytes() == (ROOT / "ios/Remmi/Resources/ingredient-rules.json").read_bytes()


@pytest.mark.parametrize(("text", "identity"), CASES["identities"])
def test_identity(text, identity):
    assert M.identity(text) == identity


@pytest.mark.parametrize(("text", "base", "dimension"), CASES["amounts"])
def test_amount(text, base, dimension):
    amount = M.parse(text).amount
    if base is None:
        assert amount is None
    else:
        assert amount is not None and amount.base == pytest.approx(base, abs=1e-3) and amount.unit.dimension == dimension


def test_vague_amounts_never_compare():
    handful = M.parse("Handful baby spinach").amount
    assert not handful.is_comparable(handful)
    assert not M.amount_of_quantity("1 bottle").is_comparable(M.parse("2 tbsp soy sauce").amount)


def stored_identity(line: dict) -> str:
    """The catalog's own ingredient name for a line, with the juice or zest its measure asks for."""
    name = M.identity(line["name"])
    measure = line["measure"].lower()
    juice, zest = "juice" in measure, "zest" in measure
    if juice and zest:
        return name  # zest and juice together need the whole fruit
    return f"{name} juice" if juice else f"{name} zest" if zest else name


def test_every_catalog_line_reads_as_its_stored_ingredient():
    """All 3,897 lines: the name read from the full line ("3 tbs Olive Oil") is the catalog's stored name
    ("Olive Oil"), except the listed lines, each with its reason."""
    exceptions = {e["line"]: e for e in CASES["catalogExceptions"]}
    assert len(CATALOG_LINES) == 3897
    wrong = []
    for line in CATALOG_LINES:
        got = M.identity(line["line"])
        if line["line"] in exceptions:
            assert got == exceptions[line["line"]]["identity"], line["line"]
            assert got != stored_identity(line), f"{line['line']!r} now reads as stored: remove it from the exceptions"
        elif got != stored_identity(line):
            wrong.append((line["line"], got, stored_identity(line)))
    assert wrong == []
    used = {line["line"] for line in CATALOG_LINES}
    assert set(exceptions) <= used, "every exception is a real catalog line"
