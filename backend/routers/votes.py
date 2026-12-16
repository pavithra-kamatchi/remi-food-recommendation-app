"""Recipe voting endpoints: upvote/downvote community recipes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth import get_current_user
from database import get_db
from models import Recipe, RecipeVote, User
from schemas import RecipeVoteSummary, VoteCreate, VoteResponse

router = APIRouter(prefix="/votes", tags=["votes"])


@router.post("", response_model=VoteResponse, status_code=201)
def cast_vote(
    body: VoteCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cast or change a vote on a recipe. value=+1 upvote, -1 downvote, 0 removes the vote."""
    recipe = db.query(Recipe).filter(Recipe.id == body.recipe_id).first()
    if not recipe:
        raise HTTPException(status_code=404, detail="Recipe not found")

    existing = (
        db.query(RecipeVote)
        .filter(RecipeVote.user_id == user.id, RecipeVote.recipe_id == body.recipe_id)
        .first()
    )

    if body.value == 0:
        # Remove vote
        if existing:
            db.delete(existing)
            db.commit()
        # Return a placeholder
        raise HTTPException(status_code=204)

    if existing:
        existing.value = body.value
        db.commit()
        db.refresh(existing)
        return existing
    else:
        vote = RecipeVote(
            user_id=user.id,
            recipe_id=body.recipe_id,
            value=body.value,
        )
        db.add(vote)
        db.commit()
        db.refresh(vote)
        return vote


@router.get("/recipe/{recipe_id}", response_model=RecipeVoteSummary)
def get_recipe_votes(
    recipe_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get vote summary for a recipe, including the current user's vote."""
    recipe = db.query(Recipe).filter(Recipe.id == recipe_id).first()
    if not recipe:
        raise HTTPException(status_code=404, detail="Recipe not found")

    votes = db.query(RecipeVote).filter(RecipeVote.recipe_id == recipe_id).all()
    upvotes = sum(1 for v in votes if v.value > 0)
    downvotes = sum(1 for v in votes if v.value < 0)

    user_vote = None
    for v in votes:
        if v.user_id == user.id:
            user_vote = v.value
            break

    return RecipeVoteSummary(
        recipe_id=recipe_id,
        upvotes=upvotes,
        downvotes=downvotes,
        net_votes=upvotes - downvotes,
        user_vote=user_vote,
    )
