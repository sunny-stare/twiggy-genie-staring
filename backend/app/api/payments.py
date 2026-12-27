"""Local simulated payments and owner-scoped transaction receipts."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.auth import current_user_session
from app.core.database import get_db
from app.models.identity import User, UserSession
from app.schemas.order import OrderResponse
from app.services import payments

router = APIRouter(prefix="/api/payments", tags=["payments"])


class CartPayment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source: Literal["CART"]
    confirmation_id: str = Field(min_length=1, max_length=64)


class OrderPayment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source: Literal["POD"]
    order_id: str = Field(min_length=1, max_length=64)


class TransactionResponse(BaseModel):
    id: str
    source: Literal["CART", "POD"]
    mode: Literal["SIMULATED"] = "SIMULATED"
    status: Literal["SUCCEEDED", "REVERSED"]
    currency: Literal["INR"] = "INR"
    amount: int | float
    created_at: datetime
    reversed_at: datetime | None
    order: OrderResponse


@router.post("/confirm", response_model=TransactionResponse)
def confirm(
    req: Annotated[CartPayment | OrderPayment, Field(discriminator="source")],
    session: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
):
    user, _ = session
    if isinstance(req, CartPayment):
        return payments.confirm_cart(db, user, req.confirmation_id)
    return payments.confirm_order(db, user, req.order_id)


@router.get("/orders/{order_id}", response_model=TransactionResponse)
def transaction(
    order_id: str,
    session: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
):
    user, _ = session
    return payments.get_transaction(db, user, order_id)
