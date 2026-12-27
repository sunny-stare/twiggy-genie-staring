"""Shared-link collaborative group ordering service with privacy isolation.

Key invariants:
- Invite tokens are unguessable (`secrets.token_urlsafe(24)`) and stored SHA-256 hashed.
- Members join with their OWN authenticated account (never shared bearer tokens).
- Each member can order from ONE restaurant (unlimited items/quantities), and DIFFERENT
  members in the same group may order from DIFFERENT restaurants with different ETAs.
- Each member's dishes are validated against that member's OWN city, diet, and allergens;
  budget restrictions do NOT apply when listing/adding/confirming/checking out group orders.
- Payment method is strictly PAY_ON_DELIVERY only.
- Privacy isolation:
  - Non-host members see ONLY their own membership, their own items, and their own total.
    They NEVER see how many people are in the group, who else joined, or others' items.
  - Only the host sees all member IDs and confirmation checkmarks (after confirming their own
    order in the UI), never another member's email, diet, allergens, budget, or private address.
- Confirmation gate:
  - Every member (including the host) must confirm their own order before the host can
    preview or place the group order.
  - Before placing, the host chooses JOINT (all orders delivered to host's address at
    checkout time) or SOLO (each order delivered to that member's own address at checkout time).
  - On checkout, atomic CAS transitions consume the confirmation and flip OPEN -> CHECKED_OUT,
    creating one real Order per member so every member sees their own order in Orders history
    with live SSE lifecycle tracking.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from fastapi import HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import CursorResult, select, update
from sqlalchemy.exc import IntegrityError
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
)

_GROUP_TTL_HOURS = 2
_HIGH_VALUE_THRESHOLD_PAISE = 200_000
_MAX_INT32 = 2_147_483_647
_MAX_GROUP_ITEM_QTY = 10_000


class AddGroupItemRequest(BaseModel):
    dish_id: str = Field(..., min_length=1, max_length=32)
    quantity: int = Field(default=1, ge=1, le=_MAX_GROUP_ITEM_QTY)


class UpdateGroupItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(..., ge=0, le=_MAX_GROUP_ITEM_QTY)

DeliveryMode = Literal["JOINT", "SOLO"]
PaymentMethod = Literal["PAY_ON_DELIVERY"]


class CreateGroupRequest(BaseModel):
    title: str = Field(default="Team lunch", min_length=1, max_length=120)
    delivery_mode: DeliveryMode = "JOINT"
    payment_method: PaymentMethod = "PAY_ON_DELIVERY"


class JoinGroupRequest(BaseModel):
    invite_token: str = Field(..., min_length=8, max_length=128)


class UpdateDeliveryModeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivery_mode: DeliveryMode


class GroupCheckoutPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivery_mode: DeliveryMode | None = None
    payment_method: PaymentMethod = "PAY_ON_DELIVERY"


class GroupCheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)

    confirmation_id: str = Field(..., min_length=1, max_length=64)
    expected_version: int = Field(..., ge=1)
    delivery_mode: DeliveryMode | None = None
    payment_method: PaymentMethod = "PAY_ON_DELIVERY"


class GroupMemberView(BaseModel):
    id: str
    user_id: str | None = None
    display_label: str
    is_host: bool
    is_me: bool
    is_confirmed: bool = False
    confirmed_at: str | None = None
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    item_count: int = 0
    subtotal: int | float = 0
    eta_minutes: int | None = None
    placed_order_id: str | None = None
    joined_at: str


class GroupItemView(BaseModel):
    id: str
    member_id: str
    member_label: str
    restaurant_id: str | None = None
    restaurant_name: str | None = None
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
    delivery_mode: DeliveryMode = "JOINT"
    payment_method: PaymentMethod = "PAY_ON_DELIVERY"
    restaurant_id: str | None
    restaurant_name: str | None
    status: str
    version: int
    is_host: bool
    my_confirmed: bool = False
    all_confirmed: bool | None = None
    member_count: int | None = None
    confirmed_count: int | None = None
    can_place_order: bool = False
    my_total: int | float = 0
    total: int | float
    high_value_required: bool
    order_id: str | None
    expires_at: str
    invite_token: str | None = None
    members: list[GroupMemberView]
    items: list[GroupItemView]


class GroupCheckoutPreviewMemberSummary(BaseModel):
    member_id: str
    user_id: str
    display_label: str
    restaurant_name: str
    item_count: int
    subtotal: int | float
    eta_minutes: int
    delivery_target: str


class GroupCheckoutPreviewResponse(BaseModel):
    confirmation_id: str
    group_id: str
    version: int
    delivery_mode: DeliveryMode = "JOINT"
    payment_method: PaymentMethod = "PAY_ON_DELIVERY"
    restaurant_name: str
    total: int | float
    item_count: int
    eta_minutes: int
    min_eta_minutes: int = 0
    max_eta_minutes: int = 0
    member_orders: list[GroupCheckoutPreviewMemberSummary] = Field(default_factory=list)
    high_value_required: bool
    high_value_approved: bool = False
    approval_url: str | None = None
    within_host_budget: bool = True
    host_budget: int | float | None = None
    expires_at: str


@dataclass
class _MemberOrderPlan:
    member: GroupOrderMember
    user: User
    profile: Any
    restaurant: Restaurant
    resolved_items: list[tuple[GroupOrderItem, Dish]]
    total_paise: int
    max_prep: int
    item_count: int
    dest_addr_id: str | None
    dest_summary: str
    dest_lat: float
    dest_lng: float
    dest_is_est: bool
    eta_minutes: int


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


def _member_items(group: GroupOrder, member: GroupOrderMember) -> list[GroupOrderItem]:
    return [it for it in group.items if it.member_id == member.id]


def _effective_member_restaurant(
    group: GroupOrder, member: GroupOrderMember
) -> tuple[str | None, str | None]:
    if member.restaurant_id:
        return member.restaurant_id, member.restaurant_name
    for it in group.items:
        if it.member_id == member.id and it.restaurant_id:
            return it.restaurant_id, it.restaurant_name
    return None, None


def _estimate_member_eta(
    db: Session,
    *,
    group: GroupOrder,
    member: GroupOrderMember,
    items: list[GroupOrderItem],
    delivery_mode: str,
) -> int | None:
    if not items:
        return None
    rest_id, _ = _effective_member_restaurant(group, member)
    if not rest_id:
        return None
    rest = db.get(Restaurant, rest_id)
    if rest is None:
        return None
    dish_ids = [it.dish_id for it in items]
    dishes = list(db.scalars(select(Dish).where(Dish.id.in_(dish_ids))).all())
    max_prep = max((d.prep_minutes for d in dishes), default=15)
    target_uid = group.host_user_id if delivery_mode == "JOINT" else member.user_id
    try:
        _, _, lat, lng, _ = checkout_svc._resolve_address(db, target_uid, group.city)
        travel = compute_travel_minutes(round(haversine_km(lat, lng, rest.lat, rest.lng), 3))
    except HTTPException:
        travel = 15
    return travel + max_prep


def _load_group_for_member(
    db: Session, user: User, group_id: str, *, for_update: bool = False
) -> GroupOrder:
    if for_update and db.get_bind().dialect.name != "sqlite":
        locked = db.scalar(
            select(GroupOrder).where(GroupOrder.id == group_id).with_for_update()
        )
        if locked is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "GROUP_NOT_FOUND", "message": "Group order not found."},
            )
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


def _assert_safe_paise(amount_paise: int, label: str = "amount") -> None:
    if amount_paise < 0 or amount_paise > _MAX_INT32:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "VALIDATION_ERROR",
                "message": f"Order {label} exceeds maximum supported value.",
            },
        )


def _address_signature(plans: list[_MemberOrderPlan]) -> str:
    payload = [
        {
            "member_id": p.member.id,
            "addr_id": p.dest_addr_id,
            "lat": round(p.dest_lat, 5),
            "lng": round(p.dest_lng, 5),
            "rest_id": p.restaurant.id,
        }
        for p in sorted(plans, key=lambda x: x.member.id)
    ]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _extract_conf_address_signature(conf: OrderConfirmation) -> str | None:
    try:
        parsed = json.loads(conf.items_snapshot_json or "[]")
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, dict):
        sig = parsed.get("address_sig")
        return str(sig) if sig else None
    return None


def _serialize_group(
    group: GroupOrder,
    user: User,
    *,
    db: Session | None = None,
    raw_invite_token: str | None = None,
) -> GroupOrderView:
    labels_by_member = {m.id: m.display_label for m in group.members}
    is_host = group.host_user_id == user.id
    my_member = next((m for m in group.members if m.user_id == user.id), None)
    my_items = [it for it in group.items if it.user_id == user.id]
    my_total_paise = sum(it.line_total_paise for it in my_items)
    my_rest_id, my_rest_name = (
        _effective_member_restaurant(group, my_member) if my_member is not None else (None, None)
    )
    my_confirmed = my_member.confirmed_at is not None if my_member is not None else False
    delivery_mode: DeliveryMode = "SOLO" if group.delivery_mode == "SOLO" else "JOINT"

    def _build_member_view(m: GroupOrderMember, *, expose_id: bool) -> GroupMemberView:
        m_items = _member_items(group, m)
        m_rest_id, m_rest_name = _effective_member_restaurant(group, m)
        m_subtotal_paise = sum(it.line_total_paise for it in m_items)
        m_eta = (
            _estimate_member_eta(
                db,
                group=group,
                member=m,
                items=m_items,
                delivery_mode=delivery_mode,
            )
            if db is not None and m_items
            else None
        )
        return GroupMemberView(
            id=m.id,
            user_id=m.user_id if expose_id else None,
            display_label=m.display_label,
            is_host=m.user_id == group.host_user_id,
            is_me=m.user_id == user.id,
            is_confirmed=m.confirmed_at is not None,
            confirmed_at=_as_utc(m.confirmed_at).isoformat() if m.confirmed_at else None,
            restaurant_id=m_rest_id,
            restaurant_name=m_rest_name,
            item_count=sum(it.quantity for it in m_items),
            subtotal=paise_to_rupees_value(m_subtotal_paise),
            eta_minutes=m_eta,
            placed_order_id=m.placed_order_id,
            joined_at=_as_utc(m.joined_at).isoformat(),
        )

    members_by_id = {m.id: m for m in group.members}

    def _build_item_view(it: GroupOrderItem) -> GroupItemView:
        owner_member = members_by_id.get(it.member_id)
        owner_confirmed = owner_member.confirmed_at is not None if owner_member else False
        return GroupItemView(
            id=it.id,
            member_id=it.member_id,
            member_label=labels_by_member.get(it.member_id, "Member"),
            restaurant_id=it.restaurant_id,
            restaurant_name=it.restaurant_name,
            dish_id=it.dish_id,
            dish_name=it.dish_name,
            quantity=it.quantity,
            unit_price=paise_to_rupees_value(it.unit_price_paise),
            line_total=paise_to_rupees_value(it.line_total_paise),
            can_remove=(
                group.status == "OPEN"
                and not owner_confirmed
                and (it.user_id == user.id or is_host)
            ),
        )

    if is_host:
        total_paise = sum(it.line_total_paise for it in group.items)
        confirmed_count = sum(1 for m in group.members if m.confirmed_at is not None)
        all_confirmed = len(group.members) > 0 and confirmed_count == len(group.members)
        return GroupOrderView(
            id=group.id,
            title=group.title,
            city=group.city,
            delivery_mode=delivery_mode,
            payment_method="PAY_ON_DELIVERY",
            restaurant_id=my_rest_id,
            restaurant_name=my_rest_name,
            status=group.status,
            version=group.version,
            is_host=True,
            my_confirmed=my_confirmed,
            all_confirmed=all_confirmed,
            member_count=len(group.members),
            confirmed_count=confirmed_count,
            can_place_order=group.status == "OPEN" and all_confirmed,
            my_total=paise_to_rupees_value(my_total_paise),
            total=paise_to_rupees_value(total_paise),
            high_value_required=total_paise > _HIGH_VALUE_THRESHOLD_PAISE,
            order_id=(my_member.placed_order_id if my_member else None) or group.order_id,
            expires_at=_as_utc(group.expires_at).isoformat(),
            invite_token=raw_invite_token,
            members=[_build_member_view(m, expose_id=True) for m in group.members],
            items=[_build_item_view(it) for it in group.items],
        )

    # STRICT PRIVACY ISOLATION for non-host members:
    # Return ONLY self in members, ONLY own items, ONLY own total, NEVER group size/confirm state.
    # Mask global version so polling cannot infer other members' activity.
    return GroupOrderView(
        id=group.id,
        title=group.title,
        city=group.city,
        delivery_mode=delivery_mode,
        payment_method="PAY_ON_DELIVERY",
        restaurant_id=my_rest_id,
        restaurant_name=my_rest_name,
        status=group.status,
        version=1,
        is_host=False,
        my_confirmed=my_confirmed,
        all_confirmed=None,
        member_count=None,
        confirmed_count=None,
        can_place_order=False,
        my_total=paise_to_rupees_value(my_total_paise),
        total=paise_to_rupees_value(my_total_paise),
        high_value_required=False,
        order_id=my_member.placed_order_id if my_member else None,
        expires_at=_as_utc(group.expires_at).isoformat(),
        invite_token=None,
        members=[_build_member_view(my_member, expose_id=False)] if my_member else [],
        items=[_build_item_view(it) for it in my_items],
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


def _validate_member_dish(
    db: Session,
    user: User,
    group: GroupOrder,
    member: GroupOrderMember,
    dish_id: str,
) -> tuple[Dish, Restaurant]:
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
        select(Dish).options(selectinload(Dish.allergens)).where(Dish.id == dish_id.strip())
    )
    if dish is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "DISH_NOT_FOUND", "message": f"Dish {dish_id} not found."},
        )
    rest = db.get(Restaurant, dish.restaurant_id)
    if rest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "RESTAURANT_NOT_FOUND", "message": "Restaurant not found."},
        )
    # Budget restrictions intentionally do NOT apply in group orders.
    # Diet, allergen, city, and restaurant-open safety rules remain strictly enforced.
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

    member_rest_id, member_rest_name = _effective_member_restaurant(group, member)
    if member_rest_id is not None and member_rest_id != rest.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "RESTAURANT_CONFLICT",
                "message": (
                    f"You can only order from {member_rest_name} in this group order. "
                    "Remove your items first to switch restaurants."
                ),
            },
        )
    return dish, rest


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
        delivery_mode=req.delivery_mode,
        payment_method="PAY_ON_DELIVERY",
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
    return _serialize_group(loaded, host, db=db, raw_invite_token=raw_token)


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
    return [_serialize_group(g, user, db=db) for g in groups]


def get_group(db: Session, user: User, group_id: str) -> GroupOrderView:
    group = _load_group_for_member(db, user, group_id)
    return _serialize_group(group, user, db=db)


def join_group(db: Session, user: User, req: JoinGroupRequest) -> GroupOrderView:
    token_hash = _hash_token(req.invite_token)
    stmt = (
        select(GroupOrder)
        .options(selectinload(GroupOrder.members), selectinload(GroupOrder.items))
        .where(GroupOrder.invite_token_hash == token_hash)
    )
    if db.get_bind().dialect.name != "sqlite":
        stmt = stmt.with_for_update()
    group = db.scalar(stmt)
    if group is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "INVALID_INVITE", "message": "Invalid group order invite link."},
        )
    _assert_open_and_unexpired(group)

    existing = next((m for m in group.members if m.user_id == user.id), None)
    if existing is not None:
        return _serialize_group(group, user, db=db)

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
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
    loaded = _load_group_for_member(db, user, group.id)
    return _serialize_group(loaded, user, db=db)


def add_group_item(
    db: Session,
    user: User,
    group_id: str,
    req: AddGroupItemRequest,
) -> GroupOrderView:
    group = _load_group_for_member(db, user, group_id, for_update=True)
    _assert_open_and_unexpired(group)
    member = next((m for m in group.members if m.user_id == user.id), None)
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "Not a member of this group order."},
        )
    if member.confirmed_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ORDER_CONFIRMED",
                "message": "Your order is confirmed. Click 'Edit order' before changing items.",
            },
        )

    dish, rest = _validate_member_dish(db, user, group, member, req.dish_id)
    if member.restaurant_id is None:
        member.restaurant_id = rest.id
        member.restaurant_name = rest.name

    existing_item = next(
        (it for it in group.items if it.user_id == user.id and it.dish_id == dish.id),
        None,
    )
    if existing_item is not None:
        new_qty = existing_item.quantity + req.quantity
        if new_qty > _MAX_GROUP_ITEM_QTY:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "VALIDATION_ERROR",
                    "message": f"Quantity cannot exceed {_MAX_GROUP_ITEM_QTY} per dish.",
                },
            )
        new_line_total = new_qty * dish.price_paise
        _assert_safe_paise(new_line_total, "line total")
        existing_item.quantity = new_qty
        existing_item.restaurant_id = rest.id
        existing_item.restaurant_name = rest.name
        existing_item.unit_price_paise = dish.price_paise
        existing_item.line_total_paise = new_line_total
    else:
        line_total = dish.price_paise * req.quantity
        _assert_safe_paise(line_total, "line total")
        db.add(
            GroupOrderItem(
                id=_new_id("gi"),
                group_id=group.id,
                member_id=member.id,
                user_id=user.id,
                dish_id=dish.id,
                restaurant_id=rest.id,
                restaurant_name=rest.name,
                dish_name=dish.name,
                quantity=req.quantity,
                unit_price_paise=dish.price_paise,
                line_total_paise=line_total,
                created_at=_utcnow(),
            )
        )

    group.version += 1
    group.updated_at = _utcnow()
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "GROUP_VERSION_CONFLICT",
                "message": "Item was updated concurrently — please retry.",
            },
        ) from exc
    loaded = _load_group_for_member(db, user, group.id)
    return _serialize_group(loaded, user, db=db)


def update_group_item_by_id(
    db: Session,
    user: User,
    group_id: str,
    item_id: str,
    quantity: int,
) -> GroupOrderView:
    """Set exact quantity (0 removes) for an owned group item by item_id."""
    if quantity < 0 or quantity > _MAX_GROUP_ITEM_QTY:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "VALIDATION_ERROR",
                "message": f"quantity must be between 0 and {_MAX_GROUP_ITEM_QTY}.",
            },
        )
    group = _load_group_for_member(db, user, group_id, for_update=True)
    _assert_open_and_unexpired(group)
    item = next((it for it in group.items if it.id == item_id), None)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ITEM_NOT_FOUND", "message": "Group item not found."},
        )
    if item.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "You can only update your own items."},
        )
    return set_group_item_quantity(db, user, group_id, item.dish_id, quantity)


def set_group_item_quantity(
    db: Session,
    user: User,
    group_id: str,
    dish_id: str,
    quantity: int,
) -> GroupOrderView:
    """Set exact quantity (0 removes) for THIS member's dish in an open same-city group."""
    if quantity < 0 or quantity > _MAX_GROUP_ITEM_QTY:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "VALIDATION_ERROR",
                "message": f"quantity must be between 0 and {_MAX_GROUP_ITEM_QTY}.",
            },
        )
    group = _load_group_for_member(db, user, group_id, for_update=True)
    _assert_open_and_unexpired(group)
    member = next((m for m in group.members if m.user_id == user.id), None)
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "Not a member of this group order."},
        )
    if member.confirmed_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ORDER_CONFIRMED",
                "message": "Your order is confirmed. Click 'Edit order' before changing items.",
            },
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

    dish, rest = _validate_member_dish(db, user, group, member, clean_dish_id)
    if member.restaurant_id is None:
        member.restaurant_id = rest.id
        member.restaurant_name = rest.name

    line_total = quantity * dish.price_paise
    _assert_safe_paise(line_total, "line total")
    if existing_item is not None:
        existing_item.quantity = quantity
        existing_item.restaurant_id = rest.id
        existing_item.restaurant_name = rest.name
        existing_item.unit_price_paise = dish.price_paise
        existing_item.line_total_paise = line_total
    else:
        db.add(
            GroupOrderItem(
                id=_new_id("gi"),
                group_id=group.id,
                member_id=member.id,
                user_id=user.id,
                dish_id=dish.id,
                restaurant_id=rest.id,
                restaurant_name=rest.name,
                dish_name=dish.name,
                quantity=quantity,
                unit_price_paise=dish.price_paise,
                line_total_paise=line_total,
                created_at=_utcnow(),
            )
        )
    group.version += 1
    group.updated_at = _utcnow()
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "GROUP_VERSION_CONFLICT",
                "message": "Item was updated concurrently — please retry.",
            },
        ) from exc
    loaded = _load_group_for_member(db, user, group.id)
    return _serialize_group(loaded, user, db=db)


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
        my_member = next((m for m in g.members if m.user_id == user.id), None)
        my_rest_id, my_rest_name = (
            _effective_member_restaurant(g, my_member) if my_member else (None, None)
        )
        my_items = [it for it in g.items if it.user_id == user.id]
        my_total_paise = sum(it.line_total_paise for it in my_items)
        is_host = g.host_user_id == user.id
        entry: dict[str, Any] = {
            "id": g.id,
            "title": g.title,
            "city": g.city,
            "delivery_mode": "SOLO" if g.delivery_mode == "SOLO" else "JOINT",
            "payment_method": "PAY_ON_DELIVERY",
            "restaurant_id": my_rest_id,
            "restaurant_name": my_rest_name,
            "is_host": is_host,
            "is_confirmed": my_member.confirmed_at is not None if my_member else False,
            "my_total": paise_to_rupees_value(my_total_paise),
            "my_items": [
                {
                    "dish_id": it.dish_id,
                    "dish_name": it.dish_name,
                    "quantity": it.quantity,
                }
                for it in my_items
            ],
        }
        if is_host:
            confirmed_count = sum(1 for m in g.members if m.confirmed_at is not None)
            entry["member_count"] = len(g.members)
            entry["confirmed_count"] = confirmed_count
            entry["all_confirmed"] = len(g.members) > 0 and confirmed_count == len(g.members)
            entry["total"] = paise_to_rupees_value(sum(it.line_total_paise for it in g.items))
        out.append(entry)
    return out


def remove_group_item(
    db: Session,
    user: User,
    group_id: str,
    item_id: str,
) -> GroupOrderView:
    group = _load_group_for_member(db, user, group_id, for_update=True)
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
    owner_member = next((m for m in group.members if m.id == item.member_id), None)
    if owner_member is not None and owner_member.confirmed_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ORDER_CONFIRMED",
                "message": "This order is already confirmed and cannot be modified.",
            },
        )

    db.delete(item)
    db.flush()
    remaining_for_member = [
        it for it in group.items if it.id != item_id and it.member_id == item.member_id
    ]
    if owner_member is not None and not remaining_for_member:
        owner_member.restaurant_id = None
        owner_member.restaurant_name = None
    group.version += 1
    group.updated_at = _utcnow()
    db.commit()
    loaded = _load_group_for_member(db, user, group.id)
    return _serialize_group(loaded, user, db=db)


def confirm_member_order(db: Session, user: User, group_id: str) -> GroupOrderView:
    """Confirm the authenticated member's own selection in an open group order."""
    group = _load_group_for_member(db, user, group_id, for_update=True)
    _assert_open_and_unexpired(group)
    member = next((m for m in group.members if m.user_id == user.id), None)
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "Not a member of this group order."},
        )
    my_items = _member_items(group, member)
    if not my_items:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "EMPTY_MEMBER_ORDER",
                "message": "Add at least one item before confirming your order.",
            },
        )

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

    member_rest_id: str | None = None
    member_rest_name: str | None = None
    for it in my_items:
        dish = db.scalar(
            select(Dish).options(selectinload(Dish.allergens)).where(Dish.id == it.dish_id)
        )
        if dish is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "DISH_UNAVAILABLE", "message": f"{it.dish_name} is unavailable."},
            )
        rest = db.get(Restaurant, dish.restaurant_id)
        if rest is None or not rest.is_open:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "RESTAURANT_CLOSED",
                    "message": "Selected restaurant is closed and cannot accept orders.",
                },
            )
        if member_rest_id is None:
            member_rest_id = rest.id
            member_rest_name = rest.name
        elif member_rest_id != rest.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "RESTAURANT_CONFLICT",
                    "message": "All items in your order must be from a single restaurant.",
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
                    "message": decision.reason
                    or f"'{it.dish_name}' violates your active dietary/allergen policy.",
                },
            )
        it.restaurant_id = rest.id
        it.restaurant_name = rest.name

    member.restaurant_id = member_rest_id
    member.restaurant_name = member_rest_name
    member.confirmed_at = _utcnow()
    group.version += 1
    group.updated_at = _utcnow()
    db.commit()
    loaded = _load_group_for_member(db, user, group.id)
    return _serialize_group(loaded, user, db=db)


def unconfirm_member_order(db: Session, user: User, group_id: str) -> GroupOrderView:
    """Allow a member (or host) to reopen their own selection before final placement."""
    group = _load_group_for_member(db, user, group_id, for_update=True)
    _assert_open_and_unexpired(group)
    member = next((m for m in group.members if m.user_id == user.id), None)
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "Not a member of this group order."},
        )
    if member.confirmed_at is not None:
        member.confirmed_at = None
        group.version += 1
        group.updated_at = _utcnow()
        db.commit()
    loaded = _load_group_for_member(db, user, group.id)
    return _serialize_group(loaded, user, db=db)


def update_delivery_mode(
    db: Session, host: User, group_id: str, req: UpdateDeliveryModeRequest
) -> GroupOrderView:
    """Host-only toggle between JOINT (host's address) and SOLO (each member's address)."""
    group = _load_group_for_member(db, host, group_id, for_update=True)
    if group.host_user_id != host.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "HOST_ONLY", "message": "Only the host can change delivery mode."},
        )
    _assert_open_and_unexpired(group)
    if group.delivery_mode != req.delivery_mode:
        group.delivery_mode = req.delivery_mode
        group.version += 1
        group.updated_at = _utcnow()
        db.commit()
    loaded = _load_group_for_member(db, host, group.id)
    return _serialize_group(loaded, host, db=db)


def _group_conf_prefix(group_id: str) -> str:
    return f"Group:{group_id} "


def _extract_conf_delivery_mode(conf: OrderConfirmation, group_id: str) -> DeliveryMode | None:
    prefix = _group_conf_prefix(group_id)
    if not conf.address_summary.startswith(prefix):
        return None
    rest = conf.address_summary[len(prefix) :].strip()
    token = rest.split(" ", 1)[0].upper() if rest else ""
    if token == "SOLO":
        return "SOLO"
    if token == "JOINT":
        return "JOINT"
    return None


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
                "message": "Group order changed since preview — please preview again.",
            },
        )
    return conf


def _assert_all_members_confirmed(group: GroupOrder) -> None:
    unconfirmed = [m for m in group.members if m.confirmed_at is None]
    if not group.members or unconfirmed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "NOT_ALL_CONFIRMED",
                "message": (
                    "All group members must confirm their orders before the host can place it."
                ),
                "pending_count": len(unconfirmed),
            },
        )


def _build_member_order_plans(
    db: Session,
    host: User,
    group: GroupOrder,
    delivery_mode: DeliveryMode,
) -> tuple[list[_MemberOrderPlan], int]:
    _assert_all_members_confirmed(group)
    if not group.items:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "EMPTY_GROUP", "message": "Add at least one item before checkout."},
        )

    host_addr_id, host_addr_summary, host_lat, host_lng, host_is_est = (
        checkout_svc._resolve_address(db, host.id, group.city)
    )

    plans: list[_MemberOrderPlan] = []
    grand_total_paise = 0

    for member in group.members:
        m_items = _member_items(group, member)
        if not m_items:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "EMPTY_MEMBER_ORDER",
                    "message": "Every confirmed member must have at least one item.",
                },
            )
        member_user = db.get(User, member.user_id)
        if member_user is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "MEMBER_NOT_FOUND",
                    "message": "A group member account is no longer available.",
                },
            )
        member_profile = identity_svc.get_profile(db, member_user)
        if member_profile.city.strip().lower() != group.city.strip().lower():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "CITY_MISMATCH",
                    "message": (
                        "A group member's profile city no longer matches this group order."
                    ),
                },
            )

        rest: Restaurant | None = None
        resolved: list[tuple[GroupOrderItem, Dish]] = []
        m_total_paise = 0
        max_prep = 0
        item_count = 0

        for it in m_items:
            dish = db.scalar(
                select(Dish).options(selectinload(Dish.allergens)).where(Dish.id == it.dish_id)
            )
            if dish is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "DISH_UNAVAILABLE",
                        "message": f"{it.dish_name} is unavailable.",
                    },
                )
            d_rest = db.get(Restaurant, dish.restaurant_id)
            if d_rest is None or not d_rest.is_open:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "RESTAURANT_CLOSED",
                        "message": f"Restaurant for '{it.dish_name}' is closed.",
                    },
                )
            if rest is None:
                rest = d_rest
            elif rest.id != d_rest.id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "RESTAURANT_CONFLICT",
                        "message": "Each member can order from only one restaurant.",
                    },
                )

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
            m_total_paise += dish.price_paise * it.quantity
            max_prep = max(max_prep, dish.prep_minutes)
            item_count += it.quantity
            resolved.append((it, dish))

        assert rest is not None
        if delivery_mode == "JOINT":
            dest_addr_id = host_addr_id
            dest_summary = host_addr_summary
            dest_lat, dest_lng, dest_is_est = host_lat, host_lng, host_is_est
        else:
            dest_addr_id, dest_summary, dest_lat, dest_lng, dest_is_est = (
                checkout_svc._resolve_address(db, member.user_id, group.city)
            )
        travel = compute_travel_minutes(
            round(haversine_km(dest_lat, dest_lng, rest.lat, rest.lng), 3)
        )
        eta_minutes = travel + max_prep
        grand_total_paise += m_total_paise
        plans.append(
            _MemberOrderPlan(
                member=member,
                user=member_user,
                profile=member_profile,
                restaurant=rest,
                resolved_items=resolved,
                total_paise=m_total_paise,
                max_prep=max_prep,
                item_count=item_count,
                dest_addr_id=dest_addr_id,
                dest_summary=dest_summary,
                dest_lat=dest_lat,
                dest_lng=dest_lng,
                dest_is_est=dest_is_est,
                eta_minutes=eta_minutes,
            )
        )

    return plans, grand_total_paise


def _get_or_create_user_cart(db: Session, user_id: str, now: datetime) -> Cart:
    cart = db.scalar(select(Cart).where(Cart.user_id == user_id))
    if cart is not None:
        return cart
    cart = Cart(
        id=_new_id("cart"),
        user_id=user_id,
        restaurant_id=None,
        status="active",
        version=1,
        created_at=now,
        updated_at=now,
    )
    try:
        with db.begin_nested():
            db.add(cart)
            db.flush()
        return cart
    except IntegrityError:
        existing = db.scalar(select(Cart).where(Cart.user_id == user_id))
        if existing is not None:
            return existing
        raise


def _build_preview_response(
    *,
    conf: OrderConfirmation,
    group: GroupOrder,
    plans: list[_MemberOrderPlan],
    total_paise: int,
    delivery_mode: DeliveryMode,
    host_budget: int | None,
) -> GroupCheckoutPreviewResponse:
    unique_rests = {p.restaurant.name for p in plans}
    rest_summary = (
        next(iter(unique_rests))
        if len(unique_rests) == 1
        else f"{len(unique_rests)} restaurants"
    )
    etas = [p.eta_minutes for p in plans]
    min_eta = min(etas) if etas else 0
    max_eta = max(etas) if etas else 0
    member_summaries = [
        GroupCheckoutPreviewMemberSummary(
            member_id=p.member.id,
            user_id=p.member.user_id,
            display_label=p.member.display_label,
            restaurant_name=p.restaurant.name,
            item_count=p.item_count,
            subtotal=paise_to_rupees_value(p.total_paise),
            eta_minutes=p.eta_minutes,
            delivery_target=(
                p.dest_summary
                if delivery_mode == "JOINT" or p.member.user_id == group.host_user_id
                else "Member's saved address"
            ),
        )
        for p in plans
    ]
    return GroupCheckoutPreviewResponse(
        confirmation_id=conf.id,
        group_id=group.id,
        version=group.version,
        delivery_mode=delivery_mode,
        payment_method="PAY_ON_DELIVERY",
        restaurant_name=rest_summary,
        total=paise_to_rupees_value(total_paise),
        item_count=sum(p.item_count for p in plans),
        eta_minutes=max_eta,
        min_eta_minutes=min_eta,
        max_eta_minutes=max_eta,
        member_orders=member_summaries,
        high_value_required=conf.high_value_required,
        high_value_approved=conf.high_value_approved_at is not None,
        approval_url=(
            f"/api/groups/{group.id}/confirmations/{conf.id}/approve"
            if conf.high_value_required and conf.high_value_approved_at is None
            else None
        ),
        within_host_budget=True,
        host_budget=host_budget,
        expires_at=_as_utc(conf.expires_at).isoformat(),
    )


def preview_group_checkout(
    db: Session,
    host: User,
    group_id: str,
    req: GroupCheckoutPreviewRequest | None = None,
) -> GroupCheckoutPreviewResponse:
    group = _load_group_for_member(db, host, group_id, for_update=True)
    if group.host_user_id != host.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "HOST_ONLY", "message": "Only the group host can checkout."},
        )
    _assert_open_and_unexpired(group)

    requested_mode: DeliveryMode | None = req.delivery_mode if req is not None else None
    delivery_mode: DeliveryMode = (
        requested_mode
        if requested_mode is not None
        else ("SOLO" if group.delivery_mode == "SOLO" else "JOINT")
    )
    if group.delivery_mode != delivery_mode:
        group.delivery_mode = delivery_mode
        group.version += 1
        group.updated_at = _utcnow()

    plans, total_paise = _build_member_order_plans(db, host, group, delivery_mode)
    _assert_safe_paise(total_paise, "total")
    host_plan = next((p for p in plans if p.member.user_id == host.id), plans[0])
    host_profile = identity_svc.get_profile(db, host)
    high_value_required = total_paise > _HIGH_VALUE_THRESHOLD_PAISE
    now = _utcnow()
    host_cart = _get_or_create_user_cart(db, host.id, now)
    expires_at = now + timedelta(minutes=5)
    max_eta = max(p.eta_minutes for p in plans)
    conf = OrderConfirmation(
        id=_new_id("conf"),
        user_id=host.id,
        cart_id=host_cart.id,
        cart_version=group.version,
        profile_version=host_profile.version,
        restaurant_id=host_plan.restaurant.id,
        restaurant_name=host_plan.restaurant.name,
        address_summary=f"{_group_conf_prefix(group.id)}{delivery_mode} {group.city}"[:255],
        effective_diet=host_profile.diet,
        effective_allergens_json=json.dumps(host_profile.allergens),
        subtotal_paise=total_paise,
        total_paise=total_paise,
        eta_minutes=max_eta,
        is_eta_estimated=all(p.dest_is_est for p in plans),
        high_value_required=high_value_required,
        high_value_approved_at=None,
        status="pending",
        items_snapshot_json=json.dumps(
            {
                "items": [
                    {
                        "member_id": p.member.id,
                        "dish_id": dish.id,
                        "qty": it.quantity,
                    }
                    for p in plans
                    for it, dish in p.resolved_items
                ],
                "address_sig": _address_signature(plans),
            }
        ),
        expires_at=expires_at,
        consumed_at=None,
        created_at=now,
    )
    db.add(conf)
    db.commit()
    db.refresh(conf)
    return _build_preview_response(
        conf=conf,
        group=group,
        plans=plans,
        total_paise=total_paise,
        delivery_mode=delivery_mode,
        host_budget=host_profile.budget,
    )


def approve_group_checkout(
    db: Session,
    host: User,
    group_id: str,
    confirmation_id: str,
) -> GroupCheckoutPreviewResponse:
    """Explicit host-only second approval for group quotes strictly above ₹2,000."""
    group = _load_group_for_member(db, host, group_id, for_update=True)
    if group.host_user_id != host.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "HOST_ONLY", "message": "Only the group host can approve checkout."},
        )
    _assert_open_and_unexpired(group)
    conf = _load_and_validate_group_confirmation(db, host, group, confirmation_id)
    delivery_mode: DeliveryMode = _extract_conf_delivery_mode(conf, group.id) or (
        "SOLO" if group.delivery_mode == "SOLO" else "JOINT"
    )
    plans, total_paise = _build_member_order_plans(db, host, group, delivery_mode)
    expected_addr_sig = _extract_conf_address_signature(conf)
    if expected_addr_sig is not None and _address_signature(plans) != expected_addr_sig:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_INVALID",
                "message": "A delivery address changed since preview — please preview again.",
            },
        )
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
        upd_res = cast(
            CursorResult[Any],
            db.execute(
                update(OrderConfirmation)
                .where(
                    OrderConfirmation.id == conf.id,
                    OrderConfirmation.user_id == host.id,
                    OrderConfirmation.status == "pending",
                )
                .values(high_value_approved_at=now)
            ),
        )
        if upd_res.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "CONFIRMATION_INVALID",
                    "message": "Group checkout confirmation is no longer pending.",
                },
            )
        db.commit()
        db.refresh(conf)
    return _build_preview_response(
        conf=conf,
        group=group,
        plans=plans,
        total_paise=total_paise,
        delivery_mode=delivery_mode,
        host_budget=host_profile.budget,
    )


def checkout_group(
    db: Session,
    host: User,
    group_id: str,
    req: GroupCheckoutRequest,
) -> OrderResponse:
    group = _load_group_for_member(db, host, group_id, for_update=True)
    if group.host_user_id != host.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "HOST_ONLY", "message": "Only the group host can place the order."},
        )
    if req.idempotency_key:
        existing = db.scalar(select(Order).where(
            Order.user_id == host.id, Order.idempotency_key == req.idempotency_key
        ))
        if existing:
            if (
                existing.cart_version == req.expected_version
                and (req.delivery_mode is None or existing.delivery_mode == req.delivery_mode)
                and existing.group_order_id == group.id
                and existing.confirmation_id == req.confirmation_id
            ):
                return checkout_svc.get_order(db, host, existing.id)
            raise HTTPException(409, detail={"code": "IDEMPOTENCY_CONFLICT"})
    _assert_open_and_unexpired(group)
    if group.version != req.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "GROUP_VERSION_CONFLICT",
                "message": "Group order changed — please refresh and review the total again.",
            },
        )
    identity_svc.ensure_onboarding_complete(db, host)

    conf = _load_and_validate_group_confirmation(db, host, group, req.confirmation_id)
    conf_mode = _extract_conf_delivery_mode(conf, group.id)
    delivery_mode: DeliveryMode = conf_mode or (
        "SOLO" if group.delivery_mode == "SOLO" else "JOINT"
    )
    if req.delivery_mode is not None and req.delivery_mode != delivery_mode:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DELIVERY_MODE_CONFLICT",
                "message": "Delivery mode changed since preview — please preview again.",
            },
        )
    if group.delivery_mode != delivery_mode:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DELIVERY_MODE_CONFLICT",
                "message": "Delivery mode changed since preview — please preview again.",
            },
        )

    host_profile = identity_svc.get_profile(db, host)
    if host_profile.version != conf.profile_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_INVALID",
                "message": "Host profile changed since preview — please preview again.",
            },
        )

    plans, total_paise = _build_member_order_plans(db, host, group, delivery_mode)
    _assert_safe_paise(total_paise, "total")
    expected_addr_sig = _extract_conf_address_signature(conf)
    if expected_addr_sig is not None and _address_signature(plans) != expected_addr_sig:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_INVALID",
                "message": "A delivery address changed since preview — please preview again.",
            },
        )
    if total_paise != conf.total_paise:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_INVALID",
                "message": "Prices changed since preview — please preview again.",
            },
        )

    # Budget restrictions intentionally do NOT block group checkout.
    # High-value (> ₹2,000) explicit second approval remains enforced for host safety.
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

    mode_label = "Joint" if delivery_mode == "JOINT" else "Solo"
    host_order_id: str | None = None
    first_order_id: str | None = None

    for plan in plans:
        is_host_plan = plan.member.user_id == host.id
        member_cart = _get_or_create_user_cart(db, plan.member.user_id, now)
        if is_host_plan:
            order_conf_id = conf.id
        else:
            order_conf_id = _new_id("conf")
            db.add(
                OrderConfirmation(
                    id=order_conf_id,
                    user_id=plan.member.user_id,
                    cart_id=member_cart.id,
                    cart_version=group.version,
                    profile_version=plan.profile.version,
                    restaurant_id=plan.restaurant.id,
                    restaurant_name=plan.restaurant.name,
                    address_id=plan.dest_addr_id,
                    address_summary=(
                        f"{_group_conf_prefix(group.id)}Member:{plan.member.id} {group.city}"[:255]
                    ),
                    effective_diet=plan.profile.diet,
                    effective_allergens_json=json.dumps(plan.profile.allergens),
                    subtotal_paise=plan.total_paise,
                    total_paise=plan.total_paise,
                    eta_minutes=plan.eta_minutes,
                    is_eta_estimated=plan.dest_is_est,
                    items_snapshot_json=json.dumps(
                        [
                            {"dish_id": dish.id, "qty": it.quantity}
                            for it, dish in plan.resolved_items
                        ]
                    ),
                    high_value_required=False,
                    high_value_approved_at=None,
                    status="consumed",
                    consumed_at=now,
                    expires_at=now,
                    created_at=now,
                )
            )
            db.flush()

        if delivery_mode == "JOINT" and not is_host_plan:
            addr_summary = f"Host's delivery address (Group {mode_label}: {group.title})"[:255]
        else:
            addr_summary = f"{plan.dest_summary} (Group {mode_label}: {group.title})"[:255]
        order = Order(
            id=_new_id("ord"),
            user_id=plan.member.user_id,
            confirmation_id=order_conf_id,
            idempotency_key=req.idempotency_key if is_host_plan else None,
            cart_id=member_cart.id,
            cart_version=req.expected_version,
            profile_version=plan.profile.version,
            restaurant_id=plan.restaurant.id,
            restaurant_name=plan.restaurant.name,
            address_summary=addr_summary,
            effective_diet=plan.profile.diet,
            effective_allergens_json=json.dumps(plan.profile.allergens),
            subtotal_paise=plan.total_paise,
            total_paise=plan.total_paise,
            eta_minutes=plan.eta_minutes,
            is_eta_estimated=plan.dest_is_est,
            status="PLACED",
            version=1,
            next_transition_at=now + timedelta(seconds=settings.order_accept_delay_seconds),
            high_value_approved=high_value_required if is_host_plan else False,
            payment_method="PAY_ON_DELIVERY",
            delivery_mode=delivery_mode,
            group_order_id=group.id,
            placed_at=now,
            updated_at=now,
        )
        db.add(order)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            if is_host_plan and req.idempotency_key and db.scalar(
                select(Order.id).where(
                    Order.user_id == host.id, Order.idempotency_key == req.idempotency_key
                )
            ):
                raise HTTPException(409, detail={"code": "IDEMPOTENCY_CONFLICT"}) from None
            raise

        for it, dish in plan.resolved_items:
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
                message=(
                    f"Group order '{group.title}' ({mode_label}, Pay on Delivery) placed by host "
                    f"from {plan.restaurant.name} ({plan.item_count} item(s), "
                    f"ETA ~{plan.eta_minutes} min)."
                ),
                created_at=now,
            )
        )
        member_row = db.get(GroupOrderMember, plan.member.id)
        if member_row is not None:
            member_row.placed_order_id = order.id
        if is_host_plan:
            host_order_id = order.id
        if first_order_id is None:
            first_order_id = order.id

    target_order_id = host_order_id or first_order_id
    assert target_order_id is not None
    group_row = db.get(GroupOrder, group.id)
    if group_row is not None:
        group_row.order_id = target_order_id
    db.commit()
    return checkout_svc.get_order(db, host, target_order_id)


def cancel_group(db: Session, host: User, group_id: str) -> GroupOrderView:
    group = _load_group_for_member(db, host, group_id, for_update=True)
    if group.host_user_id != host.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "HOST_ONLY", "message": "Only the host can cancel this group."},
        )
    now = _utcnow()
    res = cast(
        CursorResult[Any],
        db.execute(
            update(GroupOrder)
            .where(
                GroupOrder.id == group.id,
                GroupOrder.host_user_id == host.id,
                GroupOrder.status == "OPEN",
            )
            .values(status="CANCELLED", version=GroupOrder.version + 1, updated_at=now)
        ),
    )
    if res.rowcount != 1:
        db.rollback()
        fresh = db.get(GroupOrder, group.id)
        if fresh is not None and fresh.status == "CHECKED_OUT":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "ALREADY_CHECKED_OUT",
                    "message": "Group order was already placed.",
                },
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "GROUP_NOT_OPEN",
                "message": "Group order is no longer open and cannot be cancelled.",
            },
        )
    db.commit()
    loaded = _load_group_for_member(db, host, group.id)
    return _serialize_group(loaded, host, db=db)
