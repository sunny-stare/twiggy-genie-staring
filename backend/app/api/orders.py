"""M2.1 REST routes: checkout preview, high-value approval, place order, order history."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.auth import current_user_session
from app.core.database import get_db
from app.models.identity import User, UserSession
from app.schemas.order import (
    CancelOrderRequest,
    OrderEventResponse,
    OrderResponse,
    PlaceOrderRequest,
    PreviewOrderRequest,
    PreviewOrderResponse,
)
from app.services import checkout as checkout_svc
from app.services import lifecycle as lifecycle_svc

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("/preview", response_model=PreviewOrderResponse, status_code=status.HTTP_201_CREATED)
def preview_order(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    req: PreviewOrderRequest | None = None,
    db: Session = Depends(get_db),  # noqa: B008
) -> PreviewOrderResponse:
    user, _ = us
    return checkout_svc.create_preview(db, user, req or PreviewOrderRequest())


@router.post("/confirmations/{confirmation_id}/approve", response_model=PreviewOrderResponse)
def approve_high_value_order(
    confirmation_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> PreviewOrderResponse:
    user, _ = us
    return checkout_svc.approve_high_value(db, user, confirmation_id)


@router.post("", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def place_order(
    req: PlaceOrderRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> OrderResponse:
    user, _ = us
    return checkout_svc.place_order(db, user, req)


@router.get("", response_model=list[OrderResponse])
def list_orders(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> list[OrderResponse]:
    user, _ = us
    return checkout_svc.list_orders(db, user)


@router.get("/{order_id}", response_model=OrderResponse)
def get_order(
    order_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> OrderResponse:
    user, _ = us
    return checkout_svc.get_order(db, user, order_id)


@router.get("/{order_id}/events", response_model=list[OrderEventResponse])
def list_order_events(
    order_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> list[OrderEventResponse]:
    user, _ = us
    return lifecycle_svc.list_order_events(db, user, order_id)


@router.post("/{order_id}/cancel", response_model=OrderResponse)
def cancel_order(
    order_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    req: CancelOrderRequest | None = None,
    db: Session = Depends(get_db),  # noqa: B008
) -> OrderResponse:
    user, _ = us
    return lifecycle_svc.cancel_order(
        db,
        user,
        order_id,
        reason=req.reason if req is not None else None,
    )
