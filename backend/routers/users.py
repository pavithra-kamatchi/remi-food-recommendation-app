"""User profile and preferences endpoints."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from auth import get_current_user
from database import get_db
from models import KitchenItem, Rating, Recipe, User
from schemas import PreferencesUpdate, UserProfileResponse, UserResponse, UserStats

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserProfileResponse)
def get_profile(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    items_count = db.query(KitchenItem).filter(KitchenItem.user_id == user.id).count()
    meals_cooked = db.query(Rating).filter(Rating.user_id == user.id, Rating.cooked.is_(True)).count()
    recipes_shared = db.query(Recipe).filter(Recipe.author_id == user.id).count()

    from datetime import date, timedelta
    soon_date = date.today() + timedelta(days=3)
    expiring = (
        db.query(KitchenItem)
        .filter(
            KitchenItem.user_id == user.id,
            KitchenItem.expiration_date <= soon_date,
            KitchenItem.expiration_date >= date.today(),
        )
        .count()
    )

    return UserProfileResponse(
        user=UserResponse(
            id=user.id,
            email=user.email,
            username=user.username,
            first_name=user.first_name,
            dietary_restrictions=json.loads(user.dietary_restrictions or "[]"),
            cooking_ability=user.cooking_ability,
            budget_preference=user.budget_preference,
            time_available=user.time_available,
            fitness_goal=user.fitness_goal,
        ),
        stats=UserStats(
            items_tracked=items_count,
            meals_cooked=meals_cooked,
            recipes_shared=recipes_shared,
            expiring_soon=expiring,
        ),
    )


@router.put("/me/preferences", response_model=UserResponse)
def update_preferences(
    body: PreferencesUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if body.dietary_restrictions is not None:
        user.dietary_restrictions = json.dumps(body.dietary_restrictions)
    if body.cooking_ability is not None:
        user.cooking_ability = body.cooking_ability
    if body.budget_preference is not None:
        user.budget_preference = body.budget_preference
    if body.time_available is not None:
        user.time_available = body.time_available
    if body.fitness_goal is not None:
        user.fitness_goal = body.fitness_goal

    db.commit()
    db.refresh(user)

    return UserResponse(
        id=user.id,
        email=user.email,
        username=user.username,
        first_name=user.first_name,
        dietary_restrictions=json.loads(user.dietary_restrictions or "[]"),
        cooking_ability=user.cooking_ability,
        budget_preference=user.budget_preference,
        time_available=user.time_available,
        fitness_goal=user.fitness_goal,
    )
