"""ORM models for shared-link collaborative group ordering."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class GroupOrder(Base):
    __tablename__ = "group_orders"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    host_user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    invite_token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False)
    restaurant_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=True
    )
    restaurant_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    delivery_mode: Mapped[str] = mapped_column(String(16), default="JOINT", nullable=False)
    payment_method: Mapped[str] = mapped_column(
        String(32), default="PAY_ON_DELIVERY", nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), default="OPEN", index=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    order_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("orders.id", ondelete="SET NULL"), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    members: Mapped[list[GroupOrderMember]] = relationship(
        back_populates="group", cascade="all, delete-orphan", order_by="GroupOrderMember.joined_at"
    )
    items: Mapped[list[GroupOrderItem]] = relationship(
        back_populates="group", cascade="all, delete-orphan", order_by="GroupOrderItem.created_at"
    )


class GroupOrderMember(Base):
    __tablename__ = "group_order_members"
    __table_args__ = (UniqueConstraint("group_id", "user_id", name="uq_group_member_user"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    group_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("group_orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # Intentionally non-sensitive label ONLY (never expose email, diet, allergens, or budget).
    display_label: Mapped[str] = mapped_column(String(80), nullable=False)
    restaurant_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=True
    )
    restaurant_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    placed_order_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("orders.id", ondelete="SET NULL"), nullable=True
    )
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    group: Mapped[GroupOrder] = relationship(back_populates="members")


class GroupOrderItem(Base):
    __tablename__ = "group_order_items"
    __table_args__ = (
        CheckConstraint("quantity >= 1", name="ck_group_item_qty_positive"),
        UniqueConstraint("member_id", "dish_id", name="uq_group_item_member_dish"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    group_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("group_orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    member_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("group_order_members.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    dish_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("dishes.id", ondelete="RESTRICT"), nullable=False
    )
    restaurant_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=True
    )
    restaurant_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    dish_name: Mapped[str] = mapped_column(String(200), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    group: Mapped[GroupOrder] = relationship(back_populates="items")
