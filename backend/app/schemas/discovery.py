"""Pydantic schemas for M1.3 discovery, menu eligibility, and policy decisions."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.identity import DietType


class PolicyDecision(BaseModel):
    eligible: bool
    error_code: str | None = None
    reason: str | None = None
    metadata_warning: str | None = None


class SearchRestaurantsRequest(BaseModel):
    city: str | None = None
    cuisine: str | None = None
    diet: DietType | None = None
    allergens: list[str] = Field(default_factory=list)
    query: str | None = None
    quantity: int = Field(default=1, ge=1, le=50)
    max_price: int | None = Field(default=None, ge=0)
    max_price_lt: int | None = Field(default=None, ge=0)
    min_rating: float | None = Field(default=None, ge=0.0, le=5.0)
    max_eta: int | None = Field(default=None, ge=0)
    min_spice: int | None = Field(default=None, ge=0, le=5)
    max_spice: int | None = Field(default=None, ge=0, le=5)
    spicy: bool | None = None
    include_closed: bool = False
    limit: int = Field(default=20, ge=1, le=100)


class DishSummary(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    price: int | float
    estimated_checkout_total: int | float | None = None
    prep_minutes: int
    eta_minutes: int
    rating: float
    allergens: list[str]
    open_hours: str = ""
    serving_status: str = "OPEN"
    closes_at: str | None = None
    minutes_until_close: int | None = None
    closing_warning: str | None = None
    allergens_known: bool
    eligible: bool = True
    metadata_warning: str | None = None


class RestaurantDiscoveryItem(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    open_hours: str
    is_open: bool
    price_band: str
    serving_status: str = "OPEN"
    closes_at: str | None = None
    opens_at: str | None = None
    minutes_until_close: int | None = None
    minutes_until_open: int | None = None
    closing_warning: str | None = None
    distance_km: float
    travel_minutes: int
    min_eta_minutes: int
    is_eta_estimated: bool
    score: float
    matching_dishes: list[DishSummary]


class SafeAlternativeItem(BaseModel):
    dish_id: str
    restaurant_id: str
    restaurant_name: str
    cuisine: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    price: int | float
    estimated_checkout_total: int | float | None = None
    eta_minutes: int
    rating: float
    allergens: list[str]
    open_hours: str = ""
    serving_status: str = "OPEN"
    closes_at: str | None = None
    minutes_until_close: int | None = None
    closing_warning: str | None = None


class SearchRestaurantsResponse(BaseModel):
    city: str
    eta_basis: str
    is_eta_estimated: bool
    effective_diet: DietType
    effective_allergens: list[str]
    restaurants: list[RestaurantDiscoveryItem]
    total_restaurants: int
    total_dishes: int
    conflict: str | None = None
    message: str | None = None
    safe_alternatives: list[SafeAlternativeItem] = Field(default_factory=list)
    over_budget_matches: list[SafeAlternativeItem] = Field(default_factory=list)
    relaxed_filters: list[str] = Field(default_factory=list)
    closed_restaurants: list[RestaurantDiscoveryItem] = Field(default_factory=list)


class RestaurantInfo(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    open_hours: str
    is_open: bool
    price_band: str
    serving_status: str = "OPEN"
    closes_at: str | None = None
    opens_at: str | None = None
    minutes_until_close: int | None = None
    minutes_until_open: int | None = None
    closing_warning: str | None = None
    distance_km: float | None = None
    travel_minutes: int | None = None
    is_eta_estimated: bool = True


class MenuDishItem(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    price: int | float
    prep_minutes: int
    eta_minutes: int | None = None
    rating: float
    allergens: list[str]
    open_hours: str = ""
    serving_status: str = "OPEN"
    closes_at: str | None = None
    minutes_until_close: int | None = None
    closing_warning: str | None = None
    allergens_known: bool
    eligible: bool
    error_code: str | None = None
    reason: str | None = None
    metadata_warning: str | None = None


class MenuResponse(BaseModel):
    restaurant: RestaurantInfo
    effective_diet: DietType
    effective_allergens: list[str]
    dishes: list[MenuDishItem]
