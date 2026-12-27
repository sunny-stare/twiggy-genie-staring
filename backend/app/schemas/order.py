"""M2.1 Pydantic schemas for checkout previews, high-value approvals, and immutable orders."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.identity import DietType
from app.schemas.pricing import PricingBreakdown

PaymentStatus = Literal["DUE", "VOID", "COLLECTION_UNVERIFIED", "PAID", "REVERSED"]


class PreviewItemSnapshot(BaseModel):
    dish_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    quantity: int
    unit_price: int | float
    line_total: int | float
    prep_minutes: int


class PreviewOrderRequest(BaseModel):
    expected_version: int | None = Field(default=None, ge=1)


class PreviewOrderResponse(BaseModel):
    confirmation_id: str
    cart_id: str
    cart_version: int
    profile_version: int
    restaurant_id: str
    restaurant_name: str
    address_summary: str
    effective_diet: DietType
    effective_allergens: list[str]
    items: list[PreviewItemSnapshot]
    subtotal: int | float
    total: int | float
    pricing: PricingBreakdown | None = None
    eta_minutes: int
    is_eta_estimated: bool
    high_value_required: bool
    high_value_approved: bool
    approval_url: str | None = None
    status: str
    expires_at: datetime


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(min_length=1, max_length=64)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class OrderItemResponse(BaseModel):
    id: str
    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    quantity: int
    unit_price: int | float
    line_total: int | float
    prep_minutes: int


class OrderEventResponse(BaseModel):
    id: str
    seq: int
    event_type: str
    status: str
    message: str
    created_at: datetime


class CancelOrderRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


class OrderResponse(BaseModel):
    id: str
    confirmation_id: str
    cart_id: str
    cart_version: int
    profile_version: int
    restaurant_id: str
    restaurant_name: str
    address_summary: str
    effective_diet: DietType
    effective_allergens: list[str]
    subtotal: int | float
    total: int | float
    pricing: PricingBreakdown | None = None
    eta_minutes: int
    is_eta_estimated: bool
    status: str
    version: int
    can_cancel: bool
    cancel_expires_at: datetime | None = None
    next_transition_at: datetime | None = None
    cancelled_at: datetime | None = None
    delivered_at: datetime | None = None
    cancellation_reason: str | None = None
    high_value_approved: bool
    payment_method: str = "PAY_ON_DELIVERY"
    payment_status: PaymentStatus | None = None
    balance_due: int | float | None = None
    can_pay_now: bool = False
    delivery_mode: str | None = None
    group_order_id: str | None = None
    placed_at: datetime
    items: list[OrderItemResponse]
    events: list[OrderEventResponse]


class TrackOrderResponse(BaseModel):
    """Typed MCP response for track_order: single order fields OR orders list."""

    orders: list[OrderResponse] | None = None
    id: str | None = None
    confirmation_id: str | None = None
    cart_id: str | None = None
    cart_version: int | None = None
    profile_version: int | None = None
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    address_summary: str | None = None
    effective_diet: DietType | None = None
    effective_allergens: list[str] | None = None
    subtotal: int | float | None = None
    total: int | float | None = None
    pricing: PricingBreakdown | None = None
    eta_minutes: int | None = None
    is_eta_estimated: bool | None = None
    status: str | None = None
    version: int | None = None
    can_cancel: bool | None = None
    cancel_expires_at: datetime | None = None
    next_transition_at: datetime | None = None
    cancelled_at: datetime | None = None
    delivered_at: datetime | None = None
    cancellation_reason: str | None = None
    high_value_approved: bool | None = None
    payment_method: str | None = None
    payment_status: PaymentStatus | None = None
    balance_due: int | float | None = None
    can_pay_now: bool | None = None
    delivery_mode: str | None = None
    group_order_id: str | None = None
    placed_at: datetime | None = None
    items: list[OrderItemResponse] | None = None
    events: list[OrderEventResponse] | None = None
