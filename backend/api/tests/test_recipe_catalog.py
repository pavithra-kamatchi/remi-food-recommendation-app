"""The TheMealDB catalog in the backend: seeded from the same file the iOS app bundles, keyed by the id the app
uses, with estimated cooking time, difficulty and price marked as estimates. Runs against throwaway SQLite databases only.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.app import create_app

ROOT = Path(__file__).resolve().parents[3]
CATALOG = ROOT / "data/recipe-catalog/themealdb/catalog.json"
APP_COPY = ROOT / "ios/Remmi/Resources/recipe-catalog.json"


def _fake_receipt(path, engine):
    return {"parse": {"items": []}, "prediction": {"image": {}}, "seconds": {}}


def _fake_fridge(path, service):
    return {"items": [], "detections": []}


def _use_database(path: Path):
    """Point the accounts modules at `path`; returns a function that puts the real database back."""
    import database
    import seed

    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    saved = database.engine, database.SessionLocal, seed.SessionLocal
    database.engine, database.SessionLocal, seed.SessionLocal = engine, sessions, sessions

    def restore():
        database.engine, database.SessionLocal, seed.SessionLocal = saved
        engine.dispose()

    return restore


@pytest.fixture(scope="module")
def client():
    restore = _use_database(Path(tempfile.mkdtemp(prefix="remmi-catalog-db-")) / "test.db")
    try:
        app = create_app(engine_factory=object, runner=_fake_receipt, preload=False, detector_factory=object,
                         detector_runner=_fake_fridge, known_foods=lambda: [], accounts=True)
        with TestClient(app) as c:
            yield c
    finally:
        restore()


def test_app_and_backend_use_the_same_catalog_file():
    assert CATALOG.read_bytes() == APP_COPY.read_bytes()


def test_catalog_records_mark_their_estimates():
    records = json.loads(CATALOG.read_text(encoding="utf-8"))
    assert 0 < len(records) <= 500
    assert len({r["key"] for r in records}) == len(records)
    for record in records:
        assert record["key"].startswith("mealdb:")
        assert record["estimated"] == ["minutes", "ability", "budget"]
        assert record["minutes"] >= 5 and record["ability"] in {"Easy", "Medium", "Hard"}
        assert record["budget"] in {"Under $5", "$5\u2013$10", "$10\u2013$15", "Over $15"}
        assert set(record["dietary"]) <= {"Vegetarian", "Vegan"}
        assert record["imageURL"] and record["attribution"]["provider"] == "TheMealDB"
        assert all(line["line"] and line["name"] for line in record["ingredients"])


def test_catalog_is_seeded_once_with_shared_keys(client):
    import seed

    records = json.loads(CATALOG.read_text(encoding="utf-8"))
    assert seed.seed_catalog_recipes() == 0, "start-up already added every catalog recipe"

    r = client.get("/recipes", params={"source": "catalog", "limit": 200, "page": 3})
    assert r.status_code == 200
    total = sum(len(client.get("/recipes", params={"source": "catalog", "limit": 200, "page": p}).json())
                for p in (1, 2, 3))
    assert total == len(records)

    soup = client.get("/recipes/by-key", params={"key": "mealdb:53077"}).json()
    assert soup["name"] == "Cabbage Soup (Shchi)"
    record = next(r for r in records if r["key"] == "mealdb:53077")
    assert (soup["minutes"], soup["ability"], soup["budget"]) == (record["minutes"], record["ability"], record["budget"])
    assert soup["estimated"] is True
    assert soup["ingredients"][0] == "3 tbs Unsalted Butter"
    assert soup["image_url"].startswith("https://www.themealdb.com/")

    original = client.get("/recipes/by-key", params={"key": "recipe:Garlic butter mushroom toast"})
    assert original.status_code == 200 and original.json()["minutes"] == 10
    assert original.json()["estimated"] is False
    assert client.get("/recipes/by-key", params={"key": "mealdb:0"}).status_code == 404


def test_time_filter_skips_recipes_without_a_time(client):
    r = client.get("/recipes", params={"max_minutes": 30, "limit": 200})
    assert r.status_code == 200 and r.json()
    assert all(recipe["minutes"] is not None and recipe["minutes"] <= 30 for recipe in r.json())


def test_rating_and_recommending_catalog_recipes(client):
    client.post("/auth/register", json={"email": "c@example.com", "username": "cat", "password": "pw-123456"})
    token = client.post("/auth/login", json={"email": "c@example.com", "password": "pw-123456"}).json()
    auth = {"Authorization": f"Bearer {token['access_token']}"}
    client.post("/items", headers=auth, json={"name": "Cabbage", "quantity": "1", "location": "fridge"})

    soup = client.get("/recipes/by-key", params={"key": "mealdb:53077"}).json()
    r = client.post("/ratings", headers=auth, json={"recipe_id": soup["id"], "score": 4.5, "cooked": True})
    assert r.status_code == 201, r.text
    rated = client.get("/recipes/by-key", params={"key": "mealdb:53077"}).json()
    assert rated["avg_rating"] == 4.5 and rated["times_cooked"] == 1

    recs = client.get("/recommendations", headers=auth, params={"limit": 50})
    assert recs.status_code == 200, recs.text
    assert any(rec["recipe"]["key"] and rec["recipe"]["key"].startswith("mealdb:") for rec in recs.json())


def test_older_database_gains_keys_without_losing_rows():
    """A remmi.db made before keys existed is upgraded in place: original recipes keep their row (and ratings)."""
    import database
    import seed

    path = Path(tempfile.mkdtemp(prefix="remmi-legacy-db-")) / "legacy.db"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE recipes (id INTEGER PRIMARY KEY, name VARCHAR(300) NOT NULL, cuisine VARCHAR(100),
            minutes INTEGER, ability VARCHAR(20), budget VARCHAR(20), dietary TEXT, ingredients TEXT, instructions TEXT,
            source VARCHAR(20), author_id INTEGER, author_name VARCHAR(100), author_year VARCHAR(50), quote TEXT,
            created_at DATETIME)""")
        db.execute("INSERT INTO recipes (id, name, minutes, ability, budget, source) "
                   "VALUES (5, 'Creamy spinach toast', 12, 'Easy', 'Under $5', 'community')")
    restore = _use_database(path)
    try:
        database.create_tables()
        seed.seed_default_recipes()
        seed.seed_default_recipes()
    finally:
        restore()
    with sqlite3.connect(path) as db:
        rows = db.execute("SELECT id, key FROM recipes WHERE name = 'Creamy spinach toast'").fetchall()
        total = db.execute("SELECT COUNT(*) FROM recipes").fetchone()[0]
    assert rows == [(5, "recipe:Creamy spinach toast")]
    assert total == len(seed.DEFAULT_RECIPES)


def test_catalog_rows_stored_before_estimates_gain_them():
    """A database seeded when catalog recipes had no time, difficulty or price gets the estimates on start-up."""
    import database
    import seed

    path = Path(tempfile.mkdtemp(prefix="remmi-estimates-db-")) / "old.db"
    restore = _use_database(path)
    try:
        database.create_tables()
        assert seed.seed_catalog_recipes() > 0
        with sqlite3.connect(path) as db:
            db.execute("UPDATE recipes SET minutes = NULL, ability = NULL, budget = NULL WHERE source = 'catalog'")
        assert seed.seed_catalog_recipes() == 0, "no recipe is added twice"
    finally:
        restore()
    with sqlite3.connect(path) as db:
        missing = db.execute("SELECT COUNT(*) FROM recipes WHERE source = 'catalog' AND "
                             "(minutes IS NULL OR ability IS NULL OR budget IS NULL)").fetchone()[0]
    assert missing == 0
