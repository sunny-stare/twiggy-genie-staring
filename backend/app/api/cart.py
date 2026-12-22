"""M1.4 REST routes: authenticated owner-scoped cart and active constraints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.auth import current_user_session
from app.core.database import get_db
from app.models.identity import User, UserSession
from app.schemas.cart import (
    AddCartItemRequest,
    CartResponse,
    SwapCartItemRequest,
    UpdateCartConstraintsRequest,
    UpdateCartItemRequest,
)
from app.services import cart as cart_svc

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("", response_model=CartResponse)
def get_cart(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> CartResponse:
    user, _ = us
    return cart_svc.get_cart(db, user)


@router.post("/items", response_model=CartResponse)
def add_cart_item(
    req: AddCartItemRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> CartResponse:
    user, _ = us
    return cart_svc.add_item(db, user, req)


@router.patch("/items/{item_id}", response_model=CartResponse)
def update_cart_item(
    item_id: str,
    req: UpdateCartItemRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> CartResponse:
    user, _ = us
    return cart_svc.set_item_quantity(db, user, item_id, req)


@router.delete("/items/{item_id}", response_model=CartResponse)
def delete_cart_item(
    item_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
    expected_version: int | None = Query(default=None, ge=1),
) -> CartResponse:
    user, _ = us
    return cart_svc.remove_item(db, user, item_id, expected_version=expected_version)


@router.post("/items/{item_id}/swap", response_model=CartResponse)
def swap_cart_item(
    item_id: str,
    req: SwapCartItemRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> CartResponse:
    user, _ = us
    return cart_svc.swap_item(db, user, item_id, req)


@router.patch("/constraints", response_model=CartResponse)
def update_cart_constraints(
    req: UpdateCartConstraintsRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> CartResponse:
    user, _ = us
    return cart_svc.update_constraints(db, user, req)
