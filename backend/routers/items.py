"""Kitchen inventory CRUD endpoints."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth import get_current_user
from database import get_db
from models import KitchenItem, User
from schemas import BulkItemCreate, ItemCreate, ItemResponse, ItemUpdate
from services.ingredient_normalizer import normalize


def _touch_inventory(db: Session, user: User) -> None:
    """Mark that the user's inventory has changed, so recommendations are re-ranked."""
    user.inventory_updated_at = datetime.utcnow()
    db.flush()

router = APIRouter(prefix="/items", tags=["items"])


def _to_response(item: KitchenItem) -> ItemResponse:
    return ItemResponse(
        id=item.id,
        name=item.name,
        normalized_name=item.normalized_name or "",
        quantity=item.quantity,
        location=item.location,
        days_left=item.days_left,
        expiration_date=item.expiration_date,
        added_date=item.added_date,
    )


def _make_item(user_id: int, data: ItemCreate) -> KitchenItem:
    exp_date = data.expiration_date
    if not exp_date and data.days_left is not None:
        exp_date = date.today() + timedelta(days=data.days_left)
    elif not exp_date:
        exp_date = date.today() + timedelta(days=7)

    return KitchenItem(
        user_id=user_id,
        name=data.name,
        normalized_name=normalize(data.name),
        quantity=data.quantity,
        location=data.location,
        expiration_date=exp_date,
    )


@router.get("", response_model=list[ItemResponse])
def list_items(
    location: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(KitchenItem).filter(KitchenItem.user_id == user.id)
    if location:
        q = q.filter(KitchenItem.location == location)
    return [_to_response(i) for i in q.order_by(KitchenItem.expiration_date).all()]


@router.post("", response_model=ItemResponse, status_code=201)
def create_item(
    body: ItemCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    item = _make_item(user.id, body)
    db.add(item)
    _touch_inventory(db, user)
    db.commit()
    db.refresh(item)
    return _to_response(item)


@router.post("/bulk", response_model=list[ItemResponse], status_code=201)
def bulk_create_items(
    body: BulkItemCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    items = [_make_item(user.id, data) for data in body.items]
    db.add_all(items)
    _touch_inventory(db, user)
    db.commit()
    for item in items:
        db.refresh(item)
    return [_to_response(i) for i in items]


@router.put("/{item_id}", response_model=ItemResponse)
def update_item(
    item_id: int,
    body: ItemUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    item = db.query(KitchenItem).filter(KitchenItem.id == item_id, KitchenItem.user_id == user.id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    if body.name is not None:
        item.name = body.name
        item.normalized_name = normalize(body.name)
    if body.quantity is not None:
        item.quantity = body.quantity
    if body.location is not None:
        item.location = body.location
    if body.expiration_date is not None:
        item.expiration_date = body.expiration_date

    _touch_inventory(db, user)
    db.commit()
    db.refresh(item)
    return _to_response(item)


@router.delete("/{item_id}", status_code=204)
def delete_item(
    item_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    item = db.query(KitchenItem).filter(KitchenItem.id == item_id, KitchenItem.user_id == user.id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    db.delete(item)
    _touch_inventory(db, user)
    db.commit()
