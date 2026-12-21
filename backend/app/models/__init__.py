"""Export all ORM models for Alembic metadata discovery."""

from app.models.catalogue import Dish, DishAllergen, Restaurant
from app.models.identity import User, UserAddress, UserAllergen, UserProfile, UserSession

__all__ = [
    "Dish",
    "DishAllergen",
    "Restaurant",
    "User",
    "UserAddress",
    "UserAllergen",
    "UserProfile",
    "UserSession",
]
