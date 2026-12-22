"""M1.4 cart SQLAlchemy models: persistent owner-scoped cart, active constraints, and items."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Cart(Base):
    __tablename__ = "carts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True
    )
    restaurant_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("restaurants.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    # Persisted session-level constraints (cannot relax profile diet/allergens)
    active_diet: Mapped[str | None] = mapped_column(String(32), nullable=True)
    active_allergens_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    active_budget_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active_budget_strict: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    items: Mapped[list[CartItem]] = relationship(
        back_populates="cart", cascade="all, delete-orphan", order_by="CartItem.created_at"
    )


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        UniqueConstraint("cart_id", "dish_id", name="uq_cart_dish"),
        CheckConstraint("quantity >= 1", name="ck_cart_item_qty_positive"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    cart_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("carts.id", ondelete="CASCADE"), index=True, nullable=False
    )
    dish_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("dishes.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    # Server-side repriced snapshot in integer paise
    unit_price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    cart: Mapped[Cart] = relationship(back_populates="items")
