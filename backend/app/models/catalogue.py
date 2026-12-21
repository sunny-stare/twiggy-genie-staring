"""M1.2 catalogue SQLAlchemy models: restaurants, dishes, dish allergens."""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    city: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    cuisine: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    # Untrusted catalogue text — excluded from routine model context
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False)
    open_hours: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, default=True, index=True, nullable=False)
    price_band: Mapped[str] = mapped_column(String(16), default="", nullable=False)

    dishes: Mapped[list[Dish]] = relationship(
        back_populates="restaurant", cascade="all, delete-orphan"
    )


class Dish(Base):
    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("restaurants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    veg_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    jain_friendly: Mapped[bool] = mapped_column(Boolean, default=False, index=True, nullable=False)
    spice_level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # Internal storage in integer paise (public API renders INR rupees)
    price_paise: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    prep_minutes: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    rating: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # Tracks explicit empty list vs missing metadata conservatively
    allergens_known: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes")
    allergens: Mapped[list[DishAllergen]] = relationship(
        back_populates="dish", cascade="all, delete-orphan"
    )


class DishAllergen(Base):
    __tablename__ = "dish_allergens"
    __table_args__ = (UniqueConstraint("dish_id", "allergen", name="uq_dish_allergen"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dish_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("dishes.id", ondelete="CASCADE"), index=True, nullable=False
    )
    allergen: Mapped[str] = mapped_column(String(32), index=True, nullable=False)

    dish: Mapped[Dish] = relationship(back_populates="allergens")
