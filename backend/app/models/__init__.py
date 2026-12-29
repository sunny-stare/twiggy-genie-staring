"""Export all ORM models for Alembic metadata discovery."""

from app.models.agent import AgentMessage, AgentSession, AgentToolRun
from app.models.cart import Cart, CartItem
from app.models.catalogue import Dish, DishAllergen, Restaurant
from app.models.favorites import SavedDish
from app.models.group import GroupOrder, GroupOrderItem, GroupOrderMember
from app.models.identity import User, UserAddress, UserAllergen, UserProfile, UserSession
from app.models.oauth import OAuthClient, OAuthGrant
from app.models.order import Order, OrderConfirmation, OrderEvent, OrderItem, PaymentTransaction

__all__ = [
    "AgentMessage",
    "AgentSession",
    "AgentToolRun",
    "Cart",
    "CartItem",
    "Dish",
    "DishAllergen",
    "GroupOrder",
    "GroupOrderItem",
    "GroupOrderMember",
    "OAuthClient",
    "OAuthGrant",
    "Order",
    "OrderConfirmation",
    "OrderEvent",
    "OrderItem",
    "PaymentTransaction",
    "Restaurant",
    "SavedDish",
    "User",
    "UserAddress",
    "UserAllergen",
    "UserProfile",
    "UserSession",
]
