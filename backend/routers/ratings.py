"""Recipe rating endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth import get_current_user
from database import get_db
from models import Rating, Recipe, User
from schemas import RatingCreate, RatingResponse

router = APIRouter(prefix="/ratings", tags=["ratings"])


@router.post("", response_model=RatingResponse, status_code=201)
def rate_recipe(
    body: RatingCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Rate a recipe (1-5 stars) and optionally mark it as cooked."""
    recipe = db.query(Recipe).filter(Recipe.id == body.recipe_id).first()
    if not recipe:
        raise HTTPException(status_code=404, detail="Recipe not found")

    # Upsert: update if already rated
    existing = (
        db.query(Rating)
        .filter(Rating.user_id == user.id, Rating.recipe_id == body.recipe_id)
        .first()
    )

    if existing:
        existing.score = body.score
        existing.cooked = body.cooked or existing.cooked
        db.commit()
        db.refresh(existing)
        return RatingResponse(
            id=existing.id,
            recipe_id=existing.recipe_id,
            score=existing.score,
            cooked=existing.cooked,
            created_at=existing.created_at,
        )

    rating = Rating(
        user_id=user.id,
        recipe_id=body.recipe_id,
        score=body.score,
        cooked=body.cooked,
    )
    db.add(rating)
    db.commit()
    db.refresh(rating)
    return RatingResponse(
        id=rating.id,
        recipe_id=rating.recipe_id,
        score=rating.score,
        cooked=rating.cooked,
        created_at=rating.created_at,
    )


@router.get("/me", response_model=list[RatingResponse])
def my_ratings(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Get the current user's rating history."""
    ratings = db.query(Rating).filter(Rating.user_id == user.id).order_by(Rating.created_at.desc()).all()
    return [
        RatingResponse(
            id=r.id, recipe_id=r.recipe_id, score=r.score,
            cooked=r.cooked, created_at=r.created_at,
        )
        for r in ratings
    ]
