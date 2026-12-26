"""Shared-link collaborative group ordering service with privacy isolation.

Key invariants:
- Invite tokens are unguessable (`secrets.token_urlsafe(24)`) and stored SHA-256 hashed.
- Members join with their OWN authenticated account (never shared bearer tokens).
- Each member's added dish is validated against that member's OWN diet/allergen profile
  and the group's locked city & single restaurant.
- Other members see ONLY `display_label`, `dish_name`, `quantity`, and price — never
  another member's email, diet, allergens, or budget.
- Host is single payer: checkout recomputes live prices, enforces host budget &
  strictly `> ₹2,000` high-value approval, and atomically flips OPEN -> CHECKED_OUT
  while creating a real host-owned Order tracked by existing SSE lifecycle streams.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from fastapi import HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import CursorResult, select, update
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.models.cart import Cart
from app.models.catalogue import Dish, Restaurant
from app.models.group import GroupOrder, GroupOrderItem, GroupOrderMember
from app.models.identity import User
from app.models.order import Order, OrderConfirmation, OrderEvent, OrderItem
from app.schemas.order import OrderResponse
from app.services import checkout as checkout_svc
from app.services import identity as identity_svc
from app.services.policy import (
    compute_travel_minutes,
    evaluate_dish_eligibility,
    haversine_km,
    paise_to_rupees_value,
    resolve_user_location,
)

_GROUP_TTL_HOURS = 2
_HIGH_VALUE_THRESHOLD_PAISE = 200_000


class CreateGroupRequest(BaseModel):
    title: str = Field(default="Team lunch", min_length=1, max_length=120)


class JoinGroupRequest(BaseModel):
    invite_token: str = Field(..., min_length=8, max_length=128)


class AddGroupItemRequest(BaseModel):
    dish_id: str = Field(..., min_length=1, max_length=32)
    quantity: int = Field(default=1, ge=1, le=20)


class GroupCheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(..., min_length=1, max_length=64)
    expected_version: int = Field(..., ge=1)


class GroupMemberView(BaseModel):
    id: str
    display_label: str
    is_host: bool
    is_me: bool
    joined_at: str


class GroupItemView(BaseModel):
    id: str
    member_id: str
    member_label: str
    dish_id: str
    dish_name: str
    quantity: int
    unit_price: int | float
    line_total: int | float
    can_remove: bool


class GroupOrderView(BaseModel):
    id: str
    title: str
    city: str
    restaurant_id: str | None
    restaurant_name: str | None
    status: str
    version: int
    is_host: bool
    total: int | float
    high_value_required: bool
    order_id: str | None
    expires_at: str
    invite_token: str | None = None
    members: list[GroupMemberView]
    items: list[GroupItemView]


class GroupCheckoutPreviewResponse(BaseModel):
    confirmation_id: str
    group_id: str
    version: int
    restaurant_name: str
    total: int | float
    item_count: int
    eta_minutes: int
    high_value_required: bool
    high_value_approved: bool = False
    approval_url: str | None = None
    within_host_budget: bool
    host_budget: int | float | None
    expires_at: str


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _member_label(db: Session, user: User, fallback_index: int) -> str:
    profile = identity_svc.get_profile(db, user)
    if profile.display_name and profile.display_name.strip():
        return profile.display_name.strip()[:80]
    return f"Member {fallback_index}"


def _load_group_for_member(db: Session, user: User, group_id: str) -> GroupOrder:
    group = db.scalar(
        select(GroupOrder)
        .options(selectinload(GroupOrder.members), selectinload(GroupOrder.items))
        .where(GroupOrder.id == group_id)
        .execution_options(populate_existing=True)
    )
    if group is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "GROUP_NOT_FOUND", "message": "Group order not found."},
        )
    is_member = any(m.user_id == user.id for m in group.members)
    if not is_member and group.host_user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "Join this group via invite link first."},
        )
    return group


def _serialize_group(
    group: GroupOrder,
    user: User,
    *,
    raw_invite_token: str | None = None,
) -> GroupOrderView:
    labels_by_member = {m.id: m.display_label for m in group.members}
    total_paise = sum(it.line_total_paise for it in group.items)
    is_host = group.host_user_id == user.id
    return GroupOrderView(
        id=group.id,
        title=group.title,
        city=group.city,
        restaurant_id=group.restaurant_id,
        restaurant_name=group.restaurant_name,
        status=group.status,
        version=group.version,
        is_host=is_host,
        total=paise_to_rupees_value(total_paise),
        high_value_required=total_paise > _HIGH_VALUE_THRESHOLD_PAISE,
        order_id=group.order_id,
        expires_at=_as_utc(group.expires_at).isoformat(),
        invite_token=raw_invite_token,
        members=[
            GroupMemberView(
                id=m.id,
                display_label=m.display_label,
                is_host=m.user_id == group.host_user_id,
                is_me=m.user_id == user.id,
                joined_at=_as_utc(m.joined_at).isoformat(),
            )
            for m in group.members
        ],
        items=[
            GroupItemView(
                id=it.id,
                member_id=it.member_id,
                member_label=labels_by_member.get(it.member_id, "Member"),
                dish_id=it.dish_id,
                dish_name=it.dish_name,
                quantity=it.quantity,
                unit_price=paise_to_rupees_value(it.unit_price_paise),
                line_total=paise_to_rupees_value(it.line_total_paise),
                can_remove=group.status == "OPEN" and (it.user_id == user.id or is_host),
            )
            for it in group.items
        ],
    )


def _assert_open_and_unexpired(group: GroupOrder) -> None:
    if group.status != "OPEN":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "GROUP_NOT_OPEN",
                "message": f"Group order is {group.status} and cannot be modified.",
            },
        )
    if _as_utc(group.expires_at) <= _utcnow():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "GROUP_EXPIRED", "message": "This group order link has expired."},
        )


def create_group(db: Session, host: User, req: CreateGroupRequest) -> GroupOrderView:
    profile = identity_svc.get_profile(db, host)
    raw_token = secrets.token_urlsafe(24)
    now = _utcnow()
    group = GroupOrder(
        id=_new_id("grp"),
        host_user_id=host.id,
        title=req.title.strip(),
        invite_token_hash=_hash_token(raw_token),
        city=profile.city,
        status="OPEN",
        version=1,
        expires_at=now + timedelta(hours=_GROUP_TTL_HOURS),
        created_at=now,
        updated_at=now,
    )
    db.add(group)
    db.flush()
    host_member = GroupOrderMember(
        id=_new_id("gm"),
        group_id=group.id,
        user_id=host.id,
        display_label=_member_label(db, host, 1),
        joined_at=now,
    )
    db.add(host_member)
    db.commit()
    loaded = _load_group_for_member(db, host, group.id)
    return _serialize_group(loaded, host, raw_invite_token=raw_token)


def list_my_groups(db: Session, user: User) -> list[GroupOrderView]:
    member_group_ids = list(
        db.scalars(
            select(GroupOrderMember.group_id).where(GroupOrderMember.user_id == user.id)
        ).all()
    )
    if not member_group_ids:
        return []
    groups = list(
        db.scalars(
            select(GroupOrder)
            .options(selectinload(GroupOrder.members), selectinload(GroupOrder.items))
            .where(GroupOrder.id.in_(member_group_ids))
            .order_by(GroupOrder.created_at.desc())
            .limit(10)
        ).all()
    )
    return [_serialize_group(g, user) for g in groups]


def get_group(db: Session, user: User, group_id: str) -> GroupOrderView:
    group = _load_group_for_member(db, user, group_id)
    return _serialize_group(group, user)


def join_group(db: Session, user: User, req: JoinGroupRequest) -> GroupOrderView:
    token_hash = _hash_token(req.invite_token)
    group = db.scalar(
        select(GroupOrder)
        .options(selectinload(GroupOrder.members), selectinload(GroupOrder.items))
        .where(GroupOrder.invite_token_hash == token_hash)
    )
    if group is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "INVALID_INVITE", "message": "Invalid group order invite link."},
        )
    _assert_open_and_unexpired(group)

    existing = next((m for m in group.members if m.user_id == user.id), None)
    if existing is not None:
        return _serialize_group(group, user)

    user_profile = identity_svc.get_profile(db, user)
    if user_profile.city.strip().lower() != group.city.strip().lower():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CITY_MISMATCH",
                "message": (
                    f"This group order is in {group.city}. "
                    f"Your profile city is {user_profile.city}."
                ),
            },
        )

    member = GroupOrderMember(
        id=_new_id("gm"),
        group_id=group.id,
        user_id=user.id,
        display_label=_member_label(db, user, len(group.members) + 1),
        joined_at=_utcnow(),
    )
    db.add(member)
    group.version += 1
    group.updated_at = _utcnow()
    db.commit()
    loaded = _load_group_for_member(db, user, group.id)
    return _serialize_group(loaded, user)


def add_group_item(
    db: Session,
    user: User,
    group_id: str,
    req: AddGroupItemRequest,
) -> GroupOrderView:
    group = _load_group_for_member(db, user, group_id)
    _assert_open_and_unexpired(group)
    member = next((m for m in group.members if m.user_id == user.id), None)
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "Not a member of this group order."},
        )

    dish = db.scalar(
        select(Dish).options(selectinload(Dish.allergens)).where(Dish.id == req.dish_id.strip())
    )
    if dish is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "DISH_NOT_FOUND", "message": f"Dish {req.dish_id} not found."},
        )
    rest = db.get(Restaurant, dish.restaurant_id)
    if rest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "RESTAURANT_NOT_FOUND", "message": "Restaurant not found."},
        )

    # Validate strictly against THIS MEMBER's own city, diet & allergens (privacy-preserving!)
    profile = identity_svc.get_profile(db, user)
    if profile.city.strip().lower() != group.city.strip().lower():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CITY_MISMATCH",
                "message": (
                    f"This group order is in {group.city}. "
                    f"Your profile city is {profile.city}."
                ),
            },
        )
    decision = evaluate_dish_eligibility(
        dish,
        rest,
        user_city=group.city,
        user_diet=profile.diet,
        user_allergens=profile.allergens,
    )
    if not decision.eligible:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": decision.error_code or "INELIGIBLE_DISH",
                "message": decision.reason or "Dish violates your active dietary/allergen policy.",
            },
        )

    if group.restaurant_id is not None and group.restaurant_id != rest.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "RESTAURANT_CONFLICT",
                "message": (
                    f"Group order is locked to {group.restaurant_name}. "
                    "Add items from the same restaurant."
                ),
            },
        )

    if group.restaurant_id is None:
        group.restaurant_id = rest.id
        group.restaurant_name = rest.name

    line_total = dish.price_paise * req.quantity
    existing_item = next(
        (it for it in group.items if it.user_id == user.id and it.dish_id == dish.id),
        None,
    )
    if existing_item is not None:
        existing_item.quantity += req.quantity
        existing_item.unit_price_paise = dish.price_paise
        existing_item.line_total_paise = existing_item.quantity * dish.price_paise
    else:
        db.add(
            GroupOrderItem(
                id=_new_id("gi"),
                group_id=group.id,
                member_id=member.id,
                user_id=user.id,
                dish_id=dish.id,
                dish_name=dish.name,
                quantity=req.quantity,
                unit_price_paise=dish.price_paise,
                line_total_paise=line_total,
                created_at=_utcnow(),
            )
        )

    group.version += 1
    group.updated_at = _utcnow()
    db.commit()
    loaded = _load_group_for_member(db, user, group.id)
    return _serialize_group(loaded, user)


def set_group_item_quantity(
    db: Session,
    user: User,
    group_id: str,
    dish_id: str,
    quantity: int,
) -> GroupOrderView:
    """Set exact quantity (0 removes) for THIS member's dish in an open same-city group."""
    if quantity < 0 or quantity > 20:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "VALIDATION_ERROR", "message": "quantity must be between 0 and 20."},
        )
    group = _load_group_for_member(db, user, group_id)
    _assert_open_and_unexpired(group)
    member = next((m for m in group.members if m.user_id == user.id), None)
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "Not a member of this group order."},
        )

    clean_dish_id = dish_id.strip()
    existing_item = next(
        (it for it in group.items if it.user_id == user.id and it.dish_id == clean_dish_id),
        None,
    )
    if quantity == 0:
        if existing_item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "NOT_FOUND",
                    "message": f"You do not have dish {clean_dish_id} in this group order.",
                },
            )
        return remove_group_item(db, user, group.id, existing_item.id)

    profile = identity_svc.get_profile(db, user)
    if profile.city.strip().lower() != group.city.strip().lower():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CITY_MISMATCH",
                "message": (
                    f"This group order is in {group.city}. "
                    f"Your profile city is {profile.city}."
                ),
            },
        )
    dish = db.scalar(
        select(Dish).options(selectinload(Dish.allergens)).where(Dish.id == clean_dish_id)
    )
    if dish is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "DISH_NOT_FOUND", "message": f"Dish {clean_dish_id} not found."},
        )
    rest = db.get(Restaurant, dish.restaurant_id)
    if rest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "RESTAURANT_NOT_FOUND", "message": "Restaurant not found."},
        )
    decision = evaluate_dish_eligibility(
        dish,
        rest,
        user_city=group.city,
        user_diet=profile.diet,
        user_allergens=profile.allergens,
    )
    if not decision.eligible:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": decision.error_code or "INELIGIBLE_DISH",
                "message": decision.reason or "Dish violates your active dietary/allergen policy.",
            },
        )
    if group.restaurant_id is not None and group.restaurant_id != rest.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "RESTAURANT_CONFLICT",
                "message": (
                    f"Group order is locked to {group.restaurant_name}. "
                    "Add items from the same restaurant."
                ),
            },
        )
    if group.restaurant_id is None:
        group.restaurant_id = rest.id
        group.restaurant_name = rest.name

    if existing_item is not None:
        existing_item.quantity = quantity
        existing_item.unit_price_paise = dish.price_paise
        existing_item.line_total_paise = quantity * dish.price_paise
    else:
        db.add(
            GroupOrderItem(
                id=_new_id("gi"),
                group_id=group.id,
                member_id=member.id,
                user_id=user.id,
                dish_id=dish.id,
                dish_name=dish.name,
                quantity=quantity,
                unit_price_paise=dish.price_paise,
                line_total_paise=dish.price_paise * quantity,
                created_at=_utcnow(),
            )
        )
    group.version += 1
    group.updated_at = _utcnow()
    db.commit()
    loaded = _load_group_for_member(db, user, group.id)
    return _serialize_group(loaded, user)


def get_active_group_summaries_for_agent(db: Session, user: User) -> list[dict[str, Any]]:
    """Return privacy-safe summaries of the user's open, unexpired groups (host or member)."""
    member_group_ids = list(
        db.scalars(
            select(GroupOrderMember.group_id).where(GroupOrderMember.user_id == user.id)
        ).all()
    )
    if not member_group_ids:
        return []
    now = _utcnow()
    groups = list(
        db.scalars(
            select(GroupOrder)
            .options(selectinload(GroupOrder.members), selectinload(GroupOrder.items))
            .where(GroupOrder.id.in_(member_group_ids), GroupOrder.status == "OPEN")
            .order_by(GroupOrder.created_at.desc())
            .limit(10)
        ).all()
    )
    out: list[dict[str, Any]] = []
    for g in groups:
        if _as_utc(g.expires_at) <= now:
            continue
        out.append(
            {
                "id": g.id,
                "title": g.title,
                "city": g.city,
                "restaurant_id": g.restaurant_id,
                "restaurant_name": g.restaurant_name,
                "is_host": g.host_user_id == user.id,
                "my_items": [
                    {
                        "dish_id": it.dish_id,
                        "dish_name": it.dish_name,
                        "quantity": it.quantity,
                    }
                    for it in g.items
                    if it.user_id == user.id
                ],
            }
        )
    return out


def remove_group_item(
    db: Session,
    user: User,
    group_id: str,
    item_id: str,
) -> GroupOrderView:
    group = _load_group_for_member(db, user, group_id)
    _assert_open_and_unexpired(group)
    item = next((it for it in group.items if it.id == item_id), None)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ITEM_NOT_FOUND", "message": "Group item not found."},
        )
    if item.user_id != user.id and group.host_user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "You can only remove your own items."},
        )

    db.delete(item)
    db.flush()
    remaining = [it for it in group.items if it.id != item_id]
    if not remaining:
        group.restaurant_id = None
        group.restaurant_name = None
    group.version += 1
    group.updated_at = _utcnow()
    db.commit()
    loaded = _load_group_for_member(db, user, group.id)
    return _serialize_group(loaded, user)


def _group_conf_prefix(group_id: str) -> str:
    return f"Group:{group_id} "


def _load_and_validate_group_confirmation(
    db: Session,
    host: User,
    group: GroupOrder,
    confirmation_id: str,
) -> OrderConfirmation:
    conf = db.scalar(
        select(OrderConfirmation).where(
            OrderConfirmation.id == confirmation_id.strip(),
            OrderConfirmation.user_id == host.id,
        )
    )
    if conf is None or not conf.address_summary.startswith(_group_conf_prefix(group.id)):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "CONFIRMATION_INVALID",
                "message": "Group checkout confirmation not found.",
            },
        )
    if conf.status == "consumed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_CONSUMED",
                "message": "Group checkout confirmation has already been used.",
            },
        )
    if conf.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_EXPIRED"
                if conf.status == "expired"
                else "CONFIRMATION_INVALID",
                "message": f"Group checkout confirmation is not usable (status={conf.status}).",
            },
        )
    if _as_utc(conf.expires_at) <= _utcnow():
        conf.status = "expired"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_EXPIRED",
                "message": "Group checkout confirmation has expired. Preview again.",
            },
        )
    if conf.cart_version != group.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "GROUP_VERSION_CONFLICT",
                "message": "Group cart changed since preview — please preview again.",
            },
        )
    return conf


def _recompute_group_totals(
    db: Session,
    group: GroupOrder,
) -> tuple[Restaurant, list[tuple[GroupOrderItem, Dish]], int, int]:
    if not group.items or not group.restaurant_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "EMPTY_GROUP", "message": "Add at least one item before checkout."},
        )
    rest = db.get(Restaurant, group.restaurant_id)
    if rest is None or not rest.is_open:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "RESTAURANT_CLOSED",
                "message": "Group restaurant is closed and cannot accept orders.",
            },
        )
    members_by_id = {m.id: m for m in group.members}
    resolved: list[tuple[GroupOrderItem, Dish]] = []
    total_paise = 0
    max_prep = 0
    profile_cache: dict[str, Any] = {}
    for it in group.items:
        dish = db.scalar(
            select(Dish)
            .options(selectinload(Dish.allergens))
            .where(Dish.id == it.dish_id)
        )
        if dish is None or dish.restaurant_id != rest.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "DISH_UNAVAILABLE", "message": f"{it.dish_name} is unavailable."},
            )
        # Recheck each member's current diet and allergens against live dish metadata.
        member = members_by_id.get(it.member_id)
        member_uid = member.user_id if member is not None else it.user_id
        member_profile = profile_cache.get(member_uid)
        if member_profile is None:
            member_user = db.get(User, member_uid)
            if member_user is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "MEMBER_NOT_FOUND",
                        "message": f"Member for {it.dish_name} is no longer available.",
                    },
                )
            member_profile = identity_svc.get_profile(db, member_user)
            profile_cache[member_uid] = member_profile
        decision = evaluate_dish_eligibility(
            dish,
            rest,
            user_city=group.city,
            user_diet=member_profile.diet,
            user_allergens=member_profile.allergens,
        )
        if not decision.eligible:
            # Privacy-safe error: never leak another member's diet, allergens, or email.
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": decision.error_code or "MEMBER_ITEM_INELIGIBLE",
                    "message": (
                        f"'{it.dish_name}' is no longer eligible under its member's current "
                        "profile. Remove or replace it before checkout."
                    ),
                    "item_id": it.id,
                    "dish_id": dish.id,
                },
            )
        line_total = dish.price_paise * it.quantity
        total_paise += line_total
        max_prep = max(max_prep, dish.prep_minutes)
        resolved.append((it, dish))
    return rest, resolved, total_paise, max_prep


def _get_or_create_host_cart(db: Session, host: User, now: datetime) -> Cart:
    host_cart = db.scalar(select(Cart).where(Cart.user_id == host.id))
    if host_cart is None:
        host_cart = Cart(
            id=_new_id("cart"),
            user_id=host.id,
            restaurant_id=None,
            status="active",
            version=1,
            created_at=now,
            updated_at=now,
        )
        db.add(host_cart)
        db.flush()
    return host_cart


def preview_group_checkout(
    db: Session,
    host: User,
    group_id: str,
) -> GroupCheckoutPreviewResponse:
    group = _load_group_for_member(db, host, group_id)
    if group.host_user_id != host.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "HOST_ONLY", "message": "Only the group host can checkout."},
        )
    _assert_open_and_unexpired(group)
    rest, resolved, total_paise, max_prep = _recompute_group_totals(db, group)
    host_profile = identity_svc.get_profile(db, host)
    budget_paise = host_profile.budget * 100 if host_profile.budget is not None else None
    loc = resolve_user_location(db, host.id, group.city)
    travel = 15
    is_est = True
    if loc is not None:
        is_est = loc[2]
        travel = compute_travel_minutes(round(haversine_km(loc[0], loc[1], rest.lat, rest.lng), 3))
    eta_minutes = travel + max_prep
    high_value_required = total_paise > _HIGH_VALUE_THRESHOLD_PAISE
    now = _utcnow()
    host_cart = _get_or_create_host_cart(db, host, now)
    expires_at = now + timedelta(minutes=5)
    conf = OrderConfirmation(
        id=_new_id("conf"),
        user_id=host.id,
        cart_id=host_cart.id,
        cart_version=group.version,
        profile_version=host_profile.version,
        restaurant_id=rest.id,
        restaurant_name=rest.name,
        address_summary=f"{_group_conf_prefix(group.id)}{group.city}",
        effective_diet=host_profile.diet,
        effective_allergens_json=json.dumps(host_profile.allergens),
        subtotal_paise=total_paise,
        total_paise=total_paise,
        eta_minutes=eta_minutes,
        is_eta_estimated=is_est,
        high_value_required=high_value_required,
        high_value_approved_at=None,
        status="pending",
        items_snapshot_json=json.dumps(
            [{"dish_id": dish.id, "qty": it.quantity} for it, dish in resolved]
        ),
        expires_at=expires_at,
        consumed_at=None,
        created_at=now,
    )
    db.add(conf)
    db.commit()
    db.refresh(conf)
    return GroupCheckoutPreviewResponse(
        confirmation_id=conf.id,
        group_id=group.id,
        version=group.version,
        restaurant_name=rest.name,
        total=paise_to_rupees_value(total_paise),
        item_count=sum(it.quantity for it, _ in resolved),
        eta_minutes=eta_minutes,
        high_value_required=high_value_required,
        high_value_approved=False,
        approval_url=(
            f"/api/groups/{group.id}/confirmations/{conf.id}/approve"
            if high_value_required
            else None
        ),
        within_host_budget=budget_paise is None or total_paise <= budget_paise,
        host_budget=host_profile.budget,
        expires_at=_as_utc(expires_at).isoformat(),
    )


def approve_group_checkout(
    db: Session,
    host: User,
    group_id: str,
    confirmation_id: str,
) -> GroupCheckoutPreviewResponse:
    """Explicit host-only second approval for group quotes strictly above ₹2,000."""
    group = _load_group_for_member(db, host, group_id)
    if group.host_user_id != host.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "HOST_ONLY", "message": "Only the group host can approve checkout."},
        )
    _assert_open_and_unexpired(group)
    conf = _load_and_validate_group_confirmation(db, host, group, confirmation_id)
    rest, resolved, total_paise, max_prep = _recompute_group_totals(db, group)
    host_profile = identity_svc.get_profile(db, host)
    if host_profile.version != conf.profile_version or total_paise != conf.total_paise:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_INVALID",
                "message": "Group quote or host profile changed — please preview again.",
            },
        )
    now = _utcnow()
    if conf.high_value_required and conf.high_value_approved_at is None:
        conf.high_value_approved_at = now
        db.commit()
        db.refresh(conf)
    budget_paise = host_profile.budget * 100 if host_profile.budget is not None else None
    loc = resolve_user_location(db, host.id, group.city)
    travel = 15
    if loc is not None:
        travel = compute_travel_minutes(round(haversine_km(loc[0], loc[1], rest.lat, rest.lng), 3))
    return GroupCheckoutPreviewResponse(
        confirmation_id=conf.id,
        group_id=group.id,
        version=group.version,
        restaurant_name=rest.name,
        total=paise_to_rupees_value(total_paise),
        item_count=sum(it.quantity for it, _ in resolved),
        eta_minutes=travel + max_prep,
        high_value_required=conf.high_value_required,
        high_value_approved=conf.high_value_approved_at is not None,
        approval_url=f"/api/groups/{group.id}/confirmations/{conf.id}/approve"
        if conf.high_value_required
        else None,
        within_host_budget=budget_paise is None or total_paise <= budget_paise,
        host_budget=host_profile.budget,
        expires_at=_as_utc(conf.expires_at).isoformat(),
    )


def checkout_group(
    db: Session,
    host: User,
    group_id: str,
    req: GroupCheckoutRequest,
) -> OrderResponse:
    group = _load_group_for_member(db, host, group_id)
    if group.host_user_id != host.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "HOST_ONLY", "message": "Only the group host can place the order."},
        )
    _assert_open_and_unexpired(group)
    if group.version != req.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "GROUP_VERSION_CONFLICT",
                "message": "Group cart changed — please refresh and review the total again.",
            },
        )

    conf = _load_and_validate_group_confirmation(db, host, group, req.confirmation_id)
    host_profile = identity_svc.get_profile(db, host)
    if host_profile.version != conf.profile_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_INVALID",
                "message": "Host profile changed since preview — please preview again.",
            },
        )

    rest, resolved, total_paise, max_prep = _recompute_group_totals(db, group)
    if total_paise != conf.total_paise:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_INVALID",
                "message": "Prices changed since preview — please preview again.",
            },
        )

    budget_paise = host_profile.budget * 100 if host_profile.budget is not None else None
    if budget_paise is not None and total_paise > budget_paise:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "BUDGET_EXCEEDED",
                "message": (
                    f"Group total ₹{paise_to_rupees_value(total_paise)} exceeds "
                    f"host budget ₹{host_profile.budget}."
                ),
            },
        )

    high_value_required = conf.high_value_required or total_paise > _HIGH_VALUE_THRESHOLD_PAISE
    if high_value_required and conf.high_value_approved_at is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "HIGH_VALUE_APPROVAL_REQUIRED",
                "message": "Group total exceeds ₹2,000; explicit second approval required.",
                "confirmation_id": conf.id,
                "approval_url": f"/api/groups/{group.id}/confirmations/{conf.id}/approve",
            },
        )

    now = _utcnow()
    # Atomically consume server-issued confirmation first.
    conf_res = cast(
        CursorResult[Any],
        db.execute(
            update(OrderConfirmation)
            .where(
                OrderConfirmation.id == conf.id,
                OrderConfirmation.status == "pending",
            )
            .values(status="consumed", consumed_at=now)
        ),
    )
    if conf_res.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_CONSUMED",
                "message": "Group checkout confirmation has already been used.",
            },
        )

    # Atomic CAS flip prevents double-checkout race!
    res = cast(
        CursorResult[Any],
        db.execute(
            update(GroupOrder)
            .where(
                GroupOrder.id == group.id,
                GroupOrder.status == "OPEN",
                GroupOrder.version == req.expected_version,
            )
            .values(status="CHECKED_OUT", version=req.expected_version + 1, updated_at=now)
        ),
    )
    if res.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "GROUP_VERSION_CONFLICT",
                "message": "Group order was already modified or checked out.",
            },
        )

    loc = resolve_user_location(db, host.id, group.city)
    travel = 15
    is_est = True
    if loc is not None:
        is_est = loc[2]
        travel = compute_travel_minutes(round(haversine_km(loc[0], loc[1], rest.lat, rest.lng), 3))
    eta_minutes = travel + max_prep

    order = Order(
        id=_new_id("ord"),
        user_id=host.id,
        confirmation_id=conf.id,
        cart_id=conf.cart_id,
        cart_version=group.version,
        profile_version=host_profile.version,
        restaurant_id=rest.id,
        restaurant_name=rest.name,
        address_summary=f"{group.city} (Group: {group.title})",
        effective_diet=host_profile.diet,
        effective_allergens_json=json.dumps(host_profile.allergens),
        subtotal_paise=total_paise,
        total_paise=total_paise,
        eta_minutes=eta_minutes,
        is_eta_estimated=is_est,
        status="PLACED",
        version=1,
        next_transition_at=now + timedelta(seconds=settings.order_accept_delay_seconds),
        high_value_approved=high_value_required,
        placed_at=now,
        updated_at=now,
    )
    db.add(order)
    db.flush()

    for it, dish in resolved:
        db.add(
            OrderItem(
                id=_new_id("oi"),
                order_id=order.id,
                dish_id=dish.id,
                dish_name=dish.name,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                quantity=it.quantity,
                unit_price_paise=dish.price_paise,
                line_total_paise=dish.price_paise * it.quantity,
                prep_minutes=dish.prep_minutes,
            )
        )

    db.add(
        OrderEvent(
            id=_new_id("oe"),
            order_id=order.id,
            seq=1,
            event_type="status",
            status="PLACED",
            message=f"Group order '{group.title}' placed by host ({len(resolved)} line item(s)).",
            created_at=now,
        )
    )
    group_row = db.get(GroupOrder, group.id)
    if group_row is not None:
        group_row.order_id = order.id
    db.commit()
    return checkout_svc.get_order(db, host, order.id)


def cancel_group(db: Session, host: User, group_id: str) -> GroupOrderView:
    group = _load_group_for_member(db, host, group_id)
    if group.host_user_id != host.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "HOST_ONLY", "message": "Only the host can cancel this group."},
        )
    if group.status == "CHECKED_OUT":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "ALREADY_CHECKED_OUT", "message": "Group order was already placed."},
        )
    group.status = "CANCELLED"
    group.version += 1
    group.updated_at = _utcnow()
    db.commit()
    loaded = _load_group_for_member(db, host, group.id)
    return _serialize_group(loaded, host)
