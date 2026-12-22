"""M1.4 Pydantic schemas for persistent cart, active constraints, and mutations."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.identity import DietType


class CartItemResponse(BaseModel):
    id: str
    dish_id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    quantity: int
    unit_price: int | float
    line_total: int | float
    prep_minutes: int
    allergens: list[str]
    allergens_known: bool
    eligible: bool = True
    metadata_warning: str | None = None


class CartConstraintsResponse(BaseModel):
    effective_diet: DietType
    effective_allergens: list[str]
    active_budget: int | float | None = None
    active_budget_strict: bool = False
    profile_budget: int | float | None = None


class CartResponse(BaseModel):
    id: str
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    status: str
    version: int
    items: list[CartItemResponse]
    item_count: int
    subtotal: int | float
    eta_minutes: int | None = None
    is_eta_estimated: bool = True
    constraints: CartConstraintsResponse
    warnings: list[str] = Field(default_factory=list)


class AddCartItemRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=32)
    quantity: int = Field(default=1, ge=1, le=50)
    expected_version: int | None = Field(default=None, ge=1)
    replace_restaurant: bool = False
    extra_diet: DietType | None = None
    extra_allergens: list[str] = Field(default_factory=list)
    max_budget: int | None = Field(default=None, ge=0)
    max_budget_lt: int | None = Field(default=None, ge=0)


class UpdateCartItemRequest(BaseModel):
    quantity: int = Field(ge=0, le=50)
    expected_version: int | None = Field(default=None, ge=1)


class SwapCartItemRequest(BaseModel):
    new_dish_id: str = Field(min_length=1, max_length=32)
    quantity: int | None = Field(default=None, ge=1, le=50)
    expected_version: int | None = Field(default=None, ge=1)


class UpdateCartConstraintsRequest(BaseModel):
    diet: DietType | None = None
    allergens: list[str] | None = None
    budget: int | None = Field(default=None, ge=0)
    budget_strict: bool | None = None
    approve_budget_increase: bool = False
    expected_version: int | None = Field(default=None, ge=1)
