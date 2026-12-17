"""Recommendation endpoints."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from auth import get_current_user
from database import get_db
from models import User
from schemas import RecommendationResponse, RecipeResponse
from services.recommendation_service import recommendation_service

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


def _recipe_response(recipe) -> RecipeResponse:
    return RecipeResponse(
        id=recipe.id,
        key=recipe.key,
        name=recipe.name,
        cuisine=recipe.cuisine,
        minutes=recipe.minutes,
        ability=recipe.ability,
        budget=recipe.budget,
        estimated=recipe.source == "catalog",
        dietary=json.loads(recipe.dietary or "[]"),
        ingredients=json.loads(recipe.ingredients or "[]"),
        instructions=json.loads(recipe.instructions or "[]"),
        source=recipe.source,
        image_url=recipe.image_url,
        source_url=recipe.source_url,
        author_name=recipe.author_name,
        author_year=recipe.author_year,
        quote=recipe.quote,
        avg_rating=recipe.avg_rating,
        times_cooked=recipe.times_cooked,
        upvotes=recipe.upvote_count,
        downvotes=recipe.downvote_count,
        net_votes=recipe.vote_total,
        created_at=recipe.created_at,
    )


@router.get("", response_model=list[RecommendationResponse])
def get_recommendations(
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get personalized recipe recommendations based on inventory, preferences, and ratings.

    Uses a hybrid approach:
    - Content-based: TF-IDF ingredient matching + expiration urgency + preference fit
    - Collaborative: User-based CF from similar users' ratings
    - Combined with Linear Combination Scoring model
    """
    scored = recommendation_service.recommend(db, user, limit)
    inv_ts = user.inventory_updated_at
    return [
        RecommendationResponse(
            recipe=_recipe_response(s.recipe),
            total_score=round(s.total_score, 4),
            content_score=round(s.content_score, 4),
            cf_score=round(s.cf_score, 4),
            expiration_score=round(s.expiration_score, 4),
            matched_ingredients=s.matched_ingredients,
            missing_ingredients=s.missing_ingredients,
            insufficient_ingredients=s.insufficient_ingredients,
            inventory_updated_at=inv_ts,
        )
        for s in scored
    ]


@router.get("/baseline", response_model=list[RecommendationResponse])
def get_baseline_recommendations(
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get baseline recommendations (ingredient overlap only) for comparison."""
    scored = recommendation_service.baseline_recommend(db, user, limit)
    return [
        RecommendationResponse(
            recipe=_recipe_response(s.recipe),
            total_score=round(s.total_score, 4),
            content_score=round(s.content_score, 4),
            cf_score=0.0,
            expiration_score=0.0,
            matched_ingredients=s.matched_ingredients,
            missing_ingredients=s.missing_ingredients,
        )
        for s in scored
    ]
