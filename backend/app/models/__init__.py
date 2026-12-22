"""Export all ORM models for Alembic metadata discovery."""

from app.models.cart import Cart, CartItem
from app.models.catalogue import Dish, DishAllergen, Restaurant
from app.models.identity import User, UserAddress, UserAllergen, UserProfile, UserSession

__all__ = [
    "Cart",
    "CartItem",
    "Dish",
    "DishAllergen",
    "Restaurant",
    "User",
    "UserAddress",
    "UserAllergen",
    "UserProfile",
    "UserSession",
]
