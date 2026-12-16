#!/usr/bin/env python3
"""Convert the public-domain Ye Old American corpus into the archived catalog JSON (no longer bundled)."""

import json
import re
import sys
from pathlib import Path


def list_items(section: str, numbered: bool) -> list[str]:
    pattern = r"^\s*\d+[.)]\s+(\S.*)$" if numbered else r"^\s*[-*+]\s+(\S.*)$"
    return [
        match.group(1).strip()
        for line in section.splitlines()
        if (match := re.match(pattern, line))
    ]


def transform(source: dict) -> dict | None:
    body = source.get("body", "")
    ingredient_section = body.split("## Directions", 1)[0]
    direction_section = body.split("## Directions", 1)[1] if "## Directions" in body else ""
    ingredients = list_items(ingredient_section, numbered=False)
    steps = list_items(direction_section, numbered=True)

    # Keep the catalog firmly focused on short, beginner-friendly recipes.
    if not (1 <= len(ingredients) <= 8 and 1 <= len(steps) <= 8):
        return None

    author = source.get("author") or "Unknown author"
    year = str(source.get("source_year") or "")
    source_title = source.get("source_title") or "Public-domain cookbook"
    minutes = max(10, min(180, len(steps) * 5))
    tones = ("sage", "oat", "clay")
    tone_index = sum(source.get("slug", "").encode("utf-8")) % len(tones)

    return {
        "key": f"open-archive:{source['slug']}",
        "name": source["title"],
        "meta": f"Easy · {len(ingredients)} ingredients",
        "cuisine": "American · historical",
        "minutes": minutes,
        "ability": "Easy",
        "budget": "Any",
        "dietary": [],
        "tone": tones[tone_index],
        "ingredients": ingredients,
        "sharedBy": author,
        "quote": "",
        "cooked": 0,
        "instructions": steps,
        "attribution": {
            "author": author,
            "workTitle": source_title,
            "year": year,
            "sourceURL": source.get("source_url", ""),
            "license": "Public domain",
        },
    }


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: prepare_ye_old_american_catalog.py SOURCE.jsonl OUTPUT.json")
    source_path, output_path = map(Path, sys.argv[1:])
    recipes = []
    with source_path.open(encoding="utf-8") as source_file:
        for line in source_file:
            record = transform(json.loads(line))
            if record:
                recipes.append(record)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(recipes, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Wrote {len(recipes)} recipes to {output_path}")


if __name__ == "__main__":
    main()
