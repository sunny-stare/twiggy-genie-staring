"""M1.3 REST routes: authenticated owner-scoped restaurant discovery and menu eligibility."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.auth import current_user_session
from app.core.database import get_db
from app.models.identity import User, UserSession
from app.schemas.discovery import (
    MenuResponse,
    SearchRestaurantsRequest,
    SearchRestaurantsResponse,
)
from app.schemas.identity import DietType
from app.services import discovery as discovery_svc

router = APIRouter(prefix="/api", tags=["discovery"])


@router.get("/restaurants", response_model=SearchRestaurantsResponse)
def list_restaurants(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
    city: str | None = None,
    cuisine: str | None = None,
    diet: DietType | None = None,
    allergens: Annotated[list[str] | None, Query()] = None,
    query: str | None = None,
    quantity: int = Query(default=1, ge=1, le=50),
    max_price: int | None = Query(default=None, ge=0),
    max_price_lt: int | None = Query(default=None, ge=0),
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
    max_eta: int | None = Query(default=None, ge=0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    spicy: bool | None = None,
    include_closed: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=100),
) -> SearchRestaurantsResponse:
    user, _ = us
    req = SearchRestaurantsRequest(
        city=city,
        cuisine=cuisine,
        diet=diet,
        allergens=allergens or [],
        query=query,
        quantity=quantity,
        max_price=max_price,
        max_price_lt=max_price_lt,
        min_rating=min_rating,
        max_eta=max_eta,
        min_spice=min_spice,
        max_spice=max_spice,
        spicy=spicy,
        include_closed=include_closed,
        limit=limit,
    )
    return discovery_svc.search_restaurants(db, user, req)


@router.get("/restaurants/{restaurant_id}/menu", response_model=MenuResponse)
def get_menu(
    restaurant_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> MenuResponse:
    user, _ = us
    return discovery_svc.get_restaurant_menu(db, user, restaurant_id)
