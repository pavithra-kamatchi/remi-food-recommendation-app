"""Pydantic request/response schemas."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, EmailStr, Field


# ---------- Auth ----------

class RegisterRequest(BaseModel):
    email: str
    username: str
    password: str
    first_name: str = ""


class LoginRequest(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse

    class Config:
        from_attributes = True


# ---------- User ----------

class UserResponse(BaseModel):
    id: int
    email: str
    username: str
    first_name: str
    dietary_restrictions: list[str] = []
    cooking_ability: str = "Easy"
    budget_preference: str = "Any"
    time_available: int = 30
    fitness_goal: str = "None"

    class Config:
        from_attributes = True


class PreferencesUpdate(BaseModel):
    dietary_restrictions: list[str] | None = None
    cooking_ability: str | None = None
    budget_preference: str | None = None
    time_available: int | None = None
    fitness_goal: str | None = None


class UserStats(BaseModel):
    items_tracked: int
    meals_cooked: int
    recipes_shared: int
    expiring_soon: int


class UserProfileResponse(BaseModel):
    user: UserResponse
    stats: UserStats


# ---------- Kitchen Items ----------

class ItemCreate(BaseModel):
    name: str
    quantity: str = "1 item"
    location: str = "fridge"
    days_left: int | None = None
    expiration_date: date | None = None


class ItemUpdate(BaseModel):
    name: str | None = None
    quantity: str | None = None
    location: str | None = None
    expiration_date: date | None = None


class ItemResponse(BaseModel):
    id: int
    name: str
    normalized_name: str
    quantity: str
    location: str
    days_left: int
    expiration_date: date | None
    added_date: datetime

    class Config:
        from_attributes = True


class BulkItemCreate(BaseModel):
    items: list[ItemCreate]


# ---------- Recipes ----------

class RecipeResponse(BaseModel):
    id: int
    key: str | None = None
    name: str
    cuisine: str
    minutes: int | None  # None when neither the source nor an estimate gives one
    ability: str | None
    budget: str | None
    # True for catalog recipes: TheMealDB gives no time, difficulty or price, so minutes, ability and
    # budget are estimates from the recipe's ingredients and steps (tools/recipe_estimates.py).
    estimated: bool = False
    dietary: list[str]
    ingredients: list[str]
    instructions: list[str]
    source: str
    image_url: str | None = None
    source_url: str | None = None
    author_name: str | None
    author_year: str | None
    quote: str | None
    avg_rating: float | None
    times_cooked: int
    upvotes: int = 0
    downvotes: int = 0
    net_votes: int = 0
    created_at: datetime

    class Config:
        from_attributes = True


class CommunityRecipeCreate(BaseModel):
    name: str
    cuisine: str = ""
    minutes: int = 15
    ability: str = "Easy"
    budget: str = "Under $5"
    dietary: list[str] = []
    ingredients: list[str]
    instructions: list[str]
    author_name: str = ""
    author_year: str = ""
    quote: str = ""


# ---------- Recommendations ----------

class RecommendationResponse(BaseModel):
    recipe: RecipeResponse
    total_score: float
    content_score: float
    cf_score: float
    expiration_score: float
    matched_ingredients: list[str]
    missing_ingredients: list[str]
    insufficient_ingredients: list[str] = []
    inventory_updated_at: datetime | None = None


# ---------- Ratings ----------

class RatingCreate(BaseModel):
    recipe_id: int
    score: float = Field(ge=1.0, le=5.0)
    cooked: bool = False


class RatingResponse(BaseModel):
    id: int
    recipe_id: int
    score: float
    cooked: bool
    created_at: datetime

    class Config:
        from_attributes = True


# ---------- Grocery ----------

class GroceryCreate(BaseModel):
    name: str
    source: str = "Added manually"


class GroceryResponse(BaseModel):
    id: int
    name: str
    source: str
    checked: bool

    class Config:
        from_attributes = True


class GroceryFromRecipe(BaseModel):
    recipe_id: int


# ---------- Scan ----------

# ---------- Votes ----------

class VoteCreate(BaseModel):
    recipe_id: int
    value: int = Field(ge=-1, le=1)  # +1 upvote, -1 downvote, 0 to remove


class VoteResponse(BaseModel):
    id: int
    recipe_id: int
    value: int
    created_at: datetime

    class Config:
        from_attributes = True


class RecipeVoteSummary(BaseModel):
    recipe_id: int
    upvotes: int
    downvotes: int
    net_votes: int
    user_vote: int | None = None  # current user's vote, if any


# ---------- Scan ----------

class ScanItemResponse(BaseModel):
    name: str
    quantity: str
    location: str
    days_left: int
    confidence: float = 1.0
    food_class: str = "food"
