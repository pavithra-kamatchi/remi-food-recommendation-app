"""SQLAlchemy ORM models."""

from __future__ import annotations

import json
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    username = Column(String(100), unique=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    first_name = Column(String(100), nullable=False, default="")
    dietary_restrictions = Column(Text, default="[]")  # JSON array
    cooking_ability = Column(String(20), default="Easy")
    budget_preference = Column(String(20), default="Any")
    time_available = Column(Integer, default=30)  # minutes
    fitness_goal = Column(String(30), default="None")
    created_at = Column(DateTime, default=datetime.utcnow)
    inventory_updated_at = Column(DateTime, default=datetime.utcnow)  # tracks last inventory change

    items = relationship("KitchenItem", back_populates="user", cascade="all, delete-orphan")
    ratings = relationship("Rating", back_populates="user", cascade="all, delete-orphan")
    grocery_items = relationship("GroceryItem", back_populates="user", cascade="all, delete-orphan")

    @property
    def dietary_list(self) -> list[str]:
        return json.loads(self.dietary_restrictions or "[]")

    @dietary_list.setter
    def dietary_list(self, value: list[str]) -> None:
        self.dietary_restrictions = json.dumps(value)


class KitchenItem(Base):
    __tablename__ = "kitchen_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    normalized_name = Column(String(200), default="")
    quantity = Column(String(100), default="1 item")
    location = Column(String(20), default="fridge")  # fridge, pantry, freezer
    expiration_date = Column(Date, nullable=True)
    added_date = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="items")

    @property
    def days_left(self) -> int:
        if not self.expiration_date:
            return 30
        delta = self.expiration_date - date.today()
        return max(0, delta.days)


class Recipe(Base):
    __tablename__ = "recipes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # The id the iOS app uses for the same recipe ("mealdb:<id>", or "recipe:<name>" for the app's
    # original recipes), so ratings and rankings refer to one recipe on both sides.
    key = Column(String(120), unique=True, index=True, nullable=True)
    name = Column(String(300), nullable=False)
    cuisine = Column(String(100), default="")
    # minutes, ability and budget: the author's values, or for catalog recipes (source "catalog") estimates
    # from tools/recipe_estimates.py, since TheMealDB gives none. NULL when neither exists (no made-up
    # default: every insert states them).
    minutes = Column(Integer, nullable=True)
    ability = Column(String(20), nullable=True)  # Easy, Medium, Hard
    budget = Column(String(20), nullable=True)
    dietary = Column(Text, default="[]")  # JSON array
    ingredients = Column(Text, default="[]")  # JSON array of strings
    instructions = Column(Text, default="[]")  # JSON array of strings
    source = Column(String(20), default="dataset")  # dataset, community, catalog
    image_url = Column(String(500), nullable=True)
    source_url = Column(String(500), nullable=True)
    author_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    author_name = Column(String(100), nullable=True)
    author_year = Column(String(50), nullable=True)
    quote = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    ratings = relationship("Rating", back_populates="recipe", cascade="all, delete-orphan")

    @property
    def dietary_list(self) -> list[str]:
        return json.loads(self.dietary or "[]")

    @property
    def ingredient_list(self) -> list[str]:
        return json.loads(self.ingredients or "[]")

    @property
    def instruction_list(self) -> list[str]:
        return json.loads(self.instructions or "[]")

    @property
    def avg_rating(self) -> float | None:
        if not self.ratings:
            return None
        return sum(r.score for r in self.ratings) / len(self.ratings)

    @property
    def times_cooked(self) -> int:
        return sum(1 for r in self.ratings if r.cooked)


class Rating(Base):
    __tablename__ = "ratings"
    __table_args__ = (UniqueConstraint("user_id", "recipe_id", name="uq_user_recipe"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    recipe_id = Column(Integer, ForeignKey("recipes.id"), nullable=False, index=True)
    score = Column(Float, nullable=False)  # 1.0 - 5.0
    cooked = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="ratings")
    recipe = relationship("Recipe", back_populates="ratings")


class GroceryItem(Base):
    __tablename__ = "grocery_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    source = Column(String(200), default="Added manually")
    checked = Column(Boolean, default=False)

    user = relationship("User", back_populates="grocery_items")


class RecipeVote(Base):
    """Upvote (+1) or downvote (-1) on a recipe by a user."""
    __tablename__ = "recipe_votes"
    __table_args__ = (UniqueConstraint("user_id", "recipe_id", name="uq_user_recipe_vote"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    recipe_id = Column(Integer, ForeignKey("recipes.id"), nullable=False, index=True)
    value = Column(Integer, nullable=False)  # +1 or -1
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User")
    recipe = relationship("Recipe", back_populates="votes")


# Add votes relationship to Recipe
Recipe.votes = relationship("RecipeVote", back_populates="recipe", cascade="all, delete-orphan")


@property
def _recipe_vote_total(self) -> int:
    """Net votes (upvotes minus downvotes)."""
    if not self.votes:
        return 0
    return sum(v.value for v in self.votes)


@property
def _recipe_upvote_count(self) -> int:
    if not self.votes:
        return 0
    return sum(1 for v in self.votes if v.value > 0)


@property
def _recipe_downvote_count(self) -> int:
    if not self.votes:
        return 0
    return sum(1 for v in self.votes if v.value < 0)


Recipe.vote_total = _recipe_vote_total
Recipe.upvote_count = _recipe_upvote_count
Recipe.downvote_count = _recipe_downvote_count
