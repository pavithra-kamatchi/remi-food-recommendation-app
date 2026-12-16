"""One server for everything: the accounts backend (Neha's routers, unchanged) mounted next to receipt and fridge
scanning. Runs against a throwaway SQLite database, never backend/remmi.db, with fake OCR and detector models.
"""

from __future__ import annotations

import io
import tempfile

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from api.app import create_app

_DB_DIR = tempfile.mkdtemp(prefix="remmi-test-db-")


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), "white").save(buf, "JPEG")
    return buf.getvalue()


def _fake_receipt(path, engine):
    return {"parse": {"schema": "receipt-items/1", "items": [], "review_required": False, "review_reasons": []},
            "prediction": {"image": {}}, "seconds": {}}


def _fake_fridge(path, service):
    return {"items": [{"name": "Apple", "quantity": "2 items", "location": "pantry", "days_left": 14,
                       "confidence": 0.8, "food_class": "food"}], "detections": []}


@pytest.fixture(scope="module")
def client():
    """The accounts modules read their database address when first imported (importing api.app does that), so
    the throwaway database is swapped in here, and the real one is put back afterwards."""
    import database
    import seed
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(f"sqlite:///{_DB_DIR}/test.db", connect_args={"check_same_thread": False})
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    saved = database.engine, database.SessionLocal, seed.SessionLocal
    database.engine, database.SessionLocal, seed.SessionLocal = engine, sessions, sessions
    try:
        app = create_app(engine_factory=object, runner=_fake_receipt, preload=False, detector_factory=object,
                         detector_runner=_fake_fridge, known_foods=lambda: ["apple"], accounts=True)
        with TestClient(app) as c:
            yield c
    finally:
        database.engine, database.SessionLocal, seed.SessionLocal = saved
        engine.dispose()


def test_health_answers_for_both_apps(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and "models_loaded" in body


def test_scanning_still_works_with_accounts_mounted(client):
    r = client.post("/v1/receipts/scan", files={"image": ("r.jpg", _jpeg(), "image/jpeg")})
    assert r.status_code == 200 and r.json()["receipt"]["schema"] == "receipt-items/1"
    r = client.post("/v1/fridge/scan", files={"image": ("f.jpg", _jpeg(), "image/jpeg")})
    assert r.status_code == 200 and r.json()["fridge"]["items"][0]["name"] == "Apple"


def test_register_login_inventory_and_recommendations(client):
    r = client.post("/auth/register", json={"email": "t@example.com", "username": "tester", "password": "pw-123456"})
    assert r.status_code == 200, r.text
    r = client.post("/auth/login", json={"email": "t@example.com", "password": "pw-123456"})
    assert r.status_code == 200, r.text
    auth = {"Authorization": f"Bearer {r.json()['access_token']}"}

    assert client.get("/items", headers=auth).json() == []
    r = client.post("/items", headers=auth, json={"name": "Spinach", "quantity": "1 bag", "location": "fridge"})
    assert r.status_code == 201, r.text
    assert [i["name"] for i in client.get("/items", headers=auth).json()] == ["Spinach"]

    recipes = client.get("/recipes", headers=auth)
    assert recipes.status_code == 200 and len(recipes.json()) > 0, "default recipes are seeded at start-up"
    recs = client.get("/recommendations", headers=auth)
    assert recs.status_code == 200 and len(recs.json()) > 0


def test_wrong_password_and_no_token_are_refused(client):
    client.post("/auth/register", json={"email": "u@example.com", "username": "u2", "password": "right-pw"})
    assert client.post("/auth/login", json={"email": "u@example.com", "password": "wrong"}).status_code == 401
    assert client.get("/items").status_code == 401
