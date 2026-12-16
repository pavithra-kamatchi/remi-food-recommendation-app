"""Grocery list CRUD endpoints."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth import get_current_user
from database import get_db
from models import GroceryItem, KitchenItem, Recipe, User
from schemas import GroceryCreate, GroceryResponse
from services.ingredient_normalizer import normalize

router = APIRouter(prefix="/grocery", tags=["grocery"])


def _to_response(item: GroceryItem) -> GroceryResponse:
    return GroceryResponse(id=item.id, name=item.name, source=item.source, checked=item.checked)


@router.get("", response_model=list[GroceryResponse])
def list_grocery(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    items = db.query(GroceryItem).filter(GroceryItem.user_id == user.id).all()
    return [_to_response(i) for i in items]


@router.post("", response_model=GroceryResponse, status_code=201)
def add_grocery(body: GroceryCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    item = GroceryItem(user_id=user.id, name=body.name, source=body.source)
    db.add(item)
    db.commit()
    db.refresh(item)
    return _to_response(item)


@router.put("/{item_id}/toggle", response_model=GroceryResponse)
def toggle_grocery(item_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.query(GroceryItem).filter(GroceryItem.id == item_id, GroceryItem.user_id == user.id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    item.checked = not item.checked
    db.commit()
    db.refresh(item)
    return _to_response(item)


@router.delete("/{item_id}", status_code=204)
def delete_grocery(item_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.query(GroceryItem).filter(GroceryItem.id == item_id, GroceryItem.user_id == user.id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    db.delete(item)
    db.commit()


@router.delete("/completed", status_code=204)
def clear_completed(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.query(GroceryItem).filter(GroceryItem.user_id == user.id, GroceryItem.checked.is_(True)).delete()
    db.commit()


@router.post("/from-recipe/{recipe_id}", response_model=list[GroceryResponse], status_code=201)
def add_from_recipe(recipe_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    recipe = db.query(Recipe).filter(Recipe.id == recipe_id).first()
    if not recipe:
        raise HTTPException(status_code=404, detail="Recipe not found")

    # Get user's current inventory (normalized names)
    inventory = db.query(KitchenItem).filter(KitchenItem.user_id == user.id).all()
    inventory_names = {normalize(i.name) for i in inventory}

    # Get existing grocery items
    existing = db.query(GroceryItem).filter(GroceryItem.user_id == user.id).all()
    existing_names = {g.name.lower() for g in existing}

    # Find missing ingredients
    recipe_ingredients = json.loads(recipe.ingredients or "[]")
    new_items = []
    for ingredient in recipe_ingredients:
        normalized = normalize(ingredient)
        if normalized not in inventory_names and ingredient.lower() not in existing_names:
            item = GroceryItem(user_id=user.id, name=ingredient, source=recipe.name)
            db.add(item)
            new_items.append(item)

    db.commit()
    for item in new_items:
        db.refresh(item)
    return [_to_response(i) for i in new_items]
