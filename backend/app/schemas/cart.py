"""M1.4 Pydantic schemas for persistent cart, active constraints, and mutations."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from app.schemas.identity import DietType
from app.schemas.pricing import PricingBreakdown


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
    total: int | float
    pricing: PricingBreakdown
    eta_minutes: int | None = None
    is_eta_estimated: bool = True
    serving_status: str | None = None
    closing_warning: str | None = None
    constraints: CartConstraintsResponse
    warnings: list[str] = Field(default_factory=list)


class AddCartItemRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=32)
    quantity: int = Field(default=1, ge=0, le=50)
    set_quantity: bool = False
    remove: bool = False
    swap_dish_id: str | None = Field(default=None, min_length=1, max_length=32)
    expected_version: int | None = Field(default=None, ge=1)
    replace_restaurant: bool = False
    extra_diet: DietType | None = None
    extra_allergens: list[str] = Field(default_factory=list)
    max_budget: int | None = Field(default=None, ge=0, le=10_000_000)
    max_budget_lt: int | None = Field(default=None, ge=0, le=10_000_000)

    @model_validator(mode="after")
    def _validate_mode(self) -> AddCartItemRequest:
        if self.remove and self.swap_dish_id is not None:
            raise ValueError("Cannot combine remove=true with swap_dish_id")
        if self.swap_dish_id is not None and self.quantity == 0:
            raise ValueError("quantity must be >= 1 when swapping an item")
        if self.quantity == 0 and not (self.remove or self.set_quantity):
            raise ValueError("quantity must be >= 1 unless remove=true or set_quantity=true")
        return self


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
    budget: int | None = Field(default=None, ge=0, le=10_000_000)
    budget_strict: bool | None = None
    approve_budget_increase: bool = False
    expected_version: int | None = Field(default=None, ge=1)


class CartSwapAlternative(BaseModel):
    dish_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    price: int | float
    prep_minutes: int
    eta_minutes: int | None = None
    allergens: list[str]
    price_delta: int | float
    spice_delta: int
    eta_delta: int
    projected_subtotal: int | float
    projected_total: int | float
    fits_budget: bool
    reason: str


class CartSwapAlternativesResponse(BaseModel):
    item_id: str
    current_dish_id: str
    current_name: str
    current_price: int | float
    current_spice_level: int
    current_prep_minutes: int
    restaurant_id: str
    restaurant_name: str
    goal: str
    authorized_budget: int | float | None = None
    current_subtotal: int | float
    current_total: int | float
    alternatives: list[CartSwapAlternative] = Field(default_factory=list)
