"""Recipe search and community submission endpoints."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from auth import get_current_user
from database import get_db
from models import Recipe, User
from schemas import CommunityRecipeCreate, RecipeResponse

router = APIRouter(prefix="/recipes", tags=["recipes"])


def _to_response(recipe: Recipe) -> RecipeResponse:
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


@router.get("", response_model=list[RecipeResponse])
def search_recipes(
    q: str | None = None,
    cuisine: str | None = None,
    ability: str | None = None,
    budget: str | None = None,
    dietary: str | None = None,
    max_minutes: int | None = None,
    source: str | None = None,
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    query = db.query(Recipe)

    if q:
        query = query.filter(Recipe.name.ilike(f"%{q}%"))
    if cuisine:
        query = query.filter(Recipe.cuisine.ilike(f"%{cuisine}%"))
    if ability and ability != "Any":
        query = query.filter(Recipe.ability == ability)
    if budget and budget != "Any":
        query = query.filter(Recipe.budget == budget)
    if max_minutes:
        query = query.filter(Recipe.minutes <= max_minutes)
    if source:
        query = query.filter(Recipe.source == source)
    if dietary:
        # Filter recipes that contain ALL specified dietary tags
        for tag in dietary.split(","):
            tag = tag.strip()
            if tag:
                query = query.filter(Recipe.dietary.contains(f'"{tag}"'))

    offset = (page - 1) * limit
    recipes = query.offset(offset).limit(limit).all()
    return [_to_response(r) for r in recipes]


@router.get("/community", response_model=list[RecipeResponse])
def community_recipes(
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    offset = (page - 1) * limit
    recipes = (
        db.query(Recipe)
        .filter(Recipe.source == "community")
        .order_by(Recipe.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [_to_response(r) for r in recipes]


@router.get("/by-key", response_model=RecipeResponse)
def get_recipe_by_key(key: str, db: Session = Depends(get_db)):
    """The recipe the iOS app knows by `key` (its `Recipe.id`, e.g. "mealdb:53077")."""
    recipe = db.query(Recipe).filter(Recipe.key == key).first()
    if not recipe:
        raise HTTPException(status_code=404, detail="Recipe not found")
    return _to_response(recipe)


@router.get("/{recipe_id}", response_model=RecipeResponse)
def get_recipe(recipe_id: int, db: Session = Depends(get_db)):
    recipe = db.query(Recipe).filter(Recipe.id == recipe_id).first()
    if not recipe:
        raise HTTPException(status_code=404, detail="Recipe not found")
    return _to_response(recipe)


@router.post("", response_model=RecipeResponse, status_code=201)
def submit_recipe(
    body: CommunityRecipeCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    recipe = Recipe(
        name=body.name,
        cuisine=body.cuisine or "Student recipe",
        minutes=body.minutes,
        ability=body.ability,
        budget=body.budget,
        dietary=json.dumps(body.dietary),
        ingredients=json.dumps(body.ingredients),
        instructions=json.dumps(body.instructions),
        source="community",
        author_id=user.id,
        author_name=body.author_name or user.first_name,
        author_year=body.author_year,
        quote=body.quote,
    )
    db.add(recipe)
    db.commit()
    db.refresh(recipe)
    return _to_response(recipe)
