"""Remmi backend: FastAPI application entry point."""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import HOST, PORT
from database import create_tables
from routers import auth, grocery, items, ratings, recipes, recommendations, scan, users, votes

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Remmi API",
    description="Backend API for the Remmi food recommendation app. "
    "Provides inventory management, recipe recommendations, OCR scanning, "
    "and community recipe sharing.",
    version="1.0.0",
)

# CORS: allow iOS app and local development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, restrict to app's domain
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routers
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(items.router)
app.include_router(recipes.router)
app.include_router(recommendations.router)
app.include_router(ratings.router)
app.include_router(grocery.router)
app.include_router(scan.router)
app.include_router(votes.router)


@app.on_event("startup")
def startup():
    logger.info("Creating database tables...")
    create_tables()
    logger.info("Database ready.")

    # Seed default recipes if DB is empty
    from seed import seed_default_recipes
    seed_default_recipes()


@app.get("/")
def root():
    return {
        "app": "Remmi API",
        "version": "1.0.0",
        "docs": "/docs",
    }


@app.get("/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=HOST, port=PORT, reload=True)
