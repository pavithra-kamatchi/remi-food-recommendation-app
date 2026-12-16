#!/usr/bin/env python3
"""Download a raw snapshot of TheMealDB through its official, free JSON API.

Only the documented v1 endpoints are used (no scraping), with the free test key ``1`` that TheMealDB
offers for development and educational use, and one request per second. The snapshot stores the
API output unchanged so the catalog can be rebuilt (``tools/build_mealdb_catalog.py``) without
calling the API again.

    python3 tools/fetch_mealdb_catalog.py data/recipe-catalog/themealdb/raw

Recipe data and imagery: TheMealDB (https://www.themealdb.com/). Images are not downloaded; the
catalog links to them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import string
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://www.themealdb.com/api/json/v1/1"
USER_AGENT = "remmi-student-course-project/1.0"


def get(endpoint: str) -> dict:
    request = urllib.request.Request(f"{API}/{endpoint}", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("output", type=Path, help="directory for meals.json and manifest.json")
    parser.add_argument("--delay", type=float, default=1.0, help="seconds between requests")
    args = parser.parse_args()

    # Letter search is the free tier's documented way to list full meal records.
    endpoints = [f"search.php?f={c}" for c in string.ascii_lowercase + string.digits]
    meals: dict[str, dict] = {}
    counts: dict[str, int] = {}
    for endpoint in endpoints:
        found = get(endpoint).get("meals") or []
        counts[endpoint] = len(found)
        for meal in found:
            meals[meal["idMeal"]] = meal
        print(f"{endpoint}: {len(found)}")
        time.sleep(args.delay)

    categories = [c["strCategory"] for c in get("list.php?c=list")["meals"]]
    ordered = [meals[key] for key in sorted(meals, key=int)]

    args.output.mkdir(parents=True, exist_ok=True)
    meals_path = args.output / "meals.json"
    meals_path.write_text(json.dumps(ordered, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    manifest = {
        "source": "TheMealDB (https://www.themealdb.com/)",
        "api": API,
        "api_key": "free test key '1' (development and educational use)",
        "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "endpoints": counts,
        "categories": categories,
        "unique_meals": len(ordered),
        "meals_sha256": hashlib.sha256(meals_path.read_bytes()).hexdigest(),
    }
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {len(ordered)} unique meals to {meals_path}")


if __name__ == "__main__":
    main()
