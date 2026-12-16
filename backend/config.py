"""Application configuration."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

# Database
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'remmi.db'}")

# JWT auth
SECRET_KEY = os.getenv("SECRET_KEY", "remmi-dev-secret-key-change-in-production")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 1 week

# YOLO
YOLO_MODEL = os.getenv("YOLO_MODEL", "yolo11n.pt")

# Recipe dataset
RECIPE_DATASET_PATH = os.getenv("RECIPE_DATASET_PATH", str(BASE_DIR / "data" / "recipes"))
RECIPE_SEED_LIMIT = int(os.getenv("RECIPE_SEED_LIMIT", "10000"))

# Server
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8000"))
