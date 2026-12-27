"""M2.1 checkout service: single-use previews, high-value gate, atomic order placement."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import cast

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models.cart import Cart, CartItem
from app.models.catalogue import Restaurant
from app.models.identity import User, UserAddress
from app.models.order import Order, OrderConfirmation, OrderEvent, OrderItem, PaymentTransaction
from app.schemas.identity import DietType, normalize_allergens
from app.schemas.order import (
    OrderEventResponse,
    OrderItemResponse,
    OrderResponse,
    PaymentStatus,
    PlaceOrderRequest,
    PreviewItemSnapshot,
    PreviewOrderRequest,
    PreviewOrderResponse,
)
from app.schemas.pricing import PricingBreakdown
from app.services import cart as cart_svc
from app.services import identity as identity_svc
from app.services.lifecycle import CANCELLABLE_STATUSES, next_due_at
from app.services.policy import (
    compute_cart_eta_minutes,
    evaluate_dish_eligibility,
    haversine_km,
    is_city_center_location,
    paise_to_rupees_value,
    resolve_user_location,
)
from app.services.pricing import CheckoutPrice, price_checkout

PAYABLE_ORDER_STATUSES = ("PLACED", "ACCEPTED", "PREPARING")
PREVIEW_TTL_MINUTES = 5
HIGH_VALUE_THRESHOLD_PAISE = 200_000  # Exact ₹2,000 is ordinary; > ₹2,000 requires second approval


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _load_json_list(raw: str) -> list[str]:
    try:
        parsed = json.loads(raw or "[]")
        if isinstance(parsed, list):
            return [str(x) for x in parsed]
    except json.JSONDecodeError:
        pass
    return []


def _to_preview_response(conf: OrderConfirmation) -> PreviewOrderResponse:
    raw_items = json.loads(conf.items_snapshot_json or "[]")
    items = [
        PreviewItemSnapshot(
            dish_id=item["dish_id"],
            name=item["name"],
            veg_type=item["veg_type"],
            jain_friendly=bool(item["jain_friendly"]),
            spice_level=int(item["spice_level"]),
            quantity=int(item["quantity"]),
            unit_price=paise_to_rupees_value(int(item["unit_price_paise"])),
            line_total=paise_to_rupees_value(int(item["line_total_paise"])),
            prep_minutes=int(item["prep_minutes"]),
        )
        for item in raw_items
    ]
    needs_approval = conf.high_value_required and conf.high_value_approved_at is None
    approval_url = (
        f"/api/orders/confirmations/{conf.id}/approve" if needs_approval else None
    )
    return PreviewOrderResponse(
        confirmation_id=conf.id,
        cart_id=conf.cart_id,
        cart_version=conf.cart_version,
        profile_version=conf.profile_version,
        restaurant_id=conf.restaurant_id,
        restaurant_name=conf.restaurant_name,
        address_summary=conf.address_summary,
        effective_diet=cast(DietType, conf.effective_diet),
        effective_allergens=normalize_allergens(_load_json_list(conf.effective_allergens_json)),
        items=items,
        subtotal=paise_to_rupees_value(conf.subtotal_paise),
        total=paise_to_rupees_value(conf.total_paise),
        pricing=_stored_breakdown(conf),
        eta_minutes=conf.eta_minutes,
        is_eta_estimated=conf.is_eta_estimated,
        high_value_required=conf.high_value_required,
        high_value_approved=conf.high_value_approved_at is not None,
        approval_url=approval_url,
        status=conf.status,
        expires_at=_as_utc(conf.expires_at),
    )


def _to_order_response(order: Order) -> OrderResponse:
    personal = order.group_order_id is None
    payment_status = cast(PaymentStatus | None, order.payment_status) if personal else None
    balance_due = None
    if payment_status == "DUE":
        balance_due = paise_to_rupees_value(order.total_paise)
    elif payment_status in ("VOID", "PAID", "REVERSED"):
        balance_due = 0

    return OrderResponse(
        id=order.id,
        confirmation_id=order.confirmation_id,
        cart_id=order.cart_id,
        cart_version=order.cart_version,
        profile_version=order.profile_version,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant_name,
        address_summary=order.address_summary,
        effective_diet=cast(DietType, order.effective_diet),
        effective_allergens=normalize_allergens(_load_json_list(order.effective_allergens_json)),
        subtotal=paise_to_rupees_value(order.subtotal_paise),
        total=paise_to_rupees_value(order.total_paise),
        pricing=_stored_breakdown(order),
        eta_minutes=order.eta_minutes,
        is_eta_estimated=order.is_eta_estimated,
        status=order.status,
        version=order.version,
        can_cancel=order.status in CANCELLABLE_STATUSES,
        next_transition_at=(
            _as_utc(order.next_transition_at) if order.next_transition_at is not None else None
        ),
        cancelled_at=_as_utc(order.cancelled_at) if order.cancelled_at is not None else None,
        delivered_at=_as_utc(order.delivered_at) if order.delivered_at is not None else None,
        cancellation_reason=order.cancellation_reason,
        high_value_approved=order.high_value_approved,
        payment_method=order.payment_method,
        payment_status=payment_status,
        balance_due=balance_due,
        can_pay_now=(
            payment_status == "DUE"
            and order.total_paise > 0
            and order.payment_method == "PAY_ON_DELIVERY"
            and order.status in PAYABLE_ORDER_STATUSES
        ),
        delivery_mode=order.delivery_mode,
        group_order_id=order.group_order_id,
        placed_at=_as_utc(order.placed_at),
        items=[
            OrderItemResponse(
                id=i.id,
                dish_id=i.dish_id,
                dish_name=i.dish_name,
                veg_type=i.veg_type,
                jain_friendly=i.jain_friendly,
                spice_level=i.spice_level,
                quantity=i.quantity,
                unit_price=paise_to_rupees_value(i.unit_price_paise),
                line_total=paise_to_rupees_value(i.line_total_paise),
                prep_minutes=i.prep_minutes,
            )
            for i in order.items
        ],
        events=[
            OrderEventResponse(
                id=e.id,
                seq=e.seq,
                event_type=e.event_type,
                status=e.status,
                message=e.message,
                created_at=_as_utc(e.created_at),
            )
            for e in order.events
        ],
    )


def _stored_breakdown(record: OrderConfirmation | Order) -> PricingBreakdown | None:
    if record.delivery_fee_paise is None:
        return None
    return CheckoutPrice(
        record.subtotal_paise,
        record.delivery_fee_paise,
        record.platform_fee_paise or 0,
        record.tax_paise or 0,
        bool(record.delivery_fee_estimated),
    ).breakdown()


def _resolve_address(
    db: Session, user_id: str, city: str
) -> tuple[str | None, str, float, float, bool]:
    addr = db.scalar(
        select(UserAddress).where(
            UserAddress.user_id == user_id,
            UserAddress.is_default.is_(True),
            func.lower(UserAddress.city) == city.strip().lower(),
        )
    )
    if addr is not None:
        line = (addr.address_line or "").strip()
        label = (addr.label or "").strip()
        if line and label and label.lower() not in line.lower():
            summary = f"{label} — {line}, {addr.city}"
        else:
            summary = f"{line or label}, {addr.city}"
        return addr.id, summary, addr.lat, addr.lng, False

    loc = resolve_user_location(db, user_id, city)
    if loc is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "VALIDATION_ERROR",
                "message": f"No delivery coordinates available for city '{city}'",
            },
        )
    lat, lng, is_est = loc
    return None, f"City mean estimate ({city})", lat, lng, is_est


def _evaluate_cart_snapshot(
    db: Session,
    user: User,
    cart: Cart,
) -> tuple[
    Restaurant,
    list[dict[str, object]],
    CheckoutPrice,
    int,
    bool,
    str | None,
    str,
    DietType,
    list[str],
    int,
]:
    """Recheck live eligibility, pricing, budget, and ETA for the current cart."""
    profile = identity_svc.get_profile(db, user)
    if not cart.items or cart.restaurant_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "VALIDATION_ERROR", "message": "Cart is empty"},
        )

    eff_diet, eff_allergens, eff_budget_paise, eff_strict = cart_svc._effective_constraints(
        cart, profile
    )

    dishes_map = cart_svc._load_dishes_map(db, [i.dish_id for i in cart.items])
    rest = db.get(Restaurant, cart.restaurant_id)
    if rest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": f"Restaurant {cart.restaurant_id} not found"},
        )

    snapshot_items: list[dict[str, object]] = []
    subtotal_paise = 0
    prep_minutes: list[int] = []

    for item in cart.items:
        dish = dishes_map.get(item.dish_id)
        if dish is None or dish.restaurant is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "VALIDATION_ERROR",
                    "message": f"Dish {item.dish_id} is no longer available",
                },
            )
        decision = evaluate_dish_eligibility(
            dish,
            dish.restaurant,
            user_city=profile.city,
            user_diet=eff_diet,
            user_allergens=eff_allergens,
        )
        if not decision.eligible:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": decision.error_code or "VALIDATION_ERROR",
                    "message": decision.reason or f"Dish {dish.id} is ineligible",
                    "dish_id": dish.id,
                },
            )
        line_total_paise = dish.price_paise * item.quantity
        subtotal_paise += line_total_paise
        prep_minutes.append(dish.prep_minutes)
        snapshot_items.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "spice_level": dish.spice_level,
                "quantity": item.quantity,
                "unit_price_paise": dish.price_paise,
                "line_total_paise": line_total_paise,
                "prep_minutes": dish.prep_minutes,
            }
        )

    addr_id, addr_summary, origin_lat, origin_lng, is_est = _resolve_address(
        db, user.id, profile.city
    )
    dist_km = haversine_km(origin_lat, origin_lng, rest.lat, rest.lng)
    pricing = price_checkout(
        subtotal_paise,
        dist_km,
        estimated=is_est or is_city_center_location(profile.city, origin_lat, origin_lng),
    )
    if not cart_svc._is_within_budget(pricing.total_paise, eff_budget_paise, strict=eff_strict):
        assert eff_budget_paise is not None
        cart_svc._raise_budget_exceeded(pricing.total_paise, eff_budget_paise, strict=eff_strict)
    eta_mins = compute_cart_eta_minutes(dist_km, prep_minutes)

    return (
        rest,
        snapshot_items,
        pricing,
        eta_mins,
        is_est,
        addr_id,
        addr_summary,
        eff_diet,
        eff_allergens,
        profile.version,
    )


def create_preview(
    db: Session,
    user: User,
    req: PreviewOrderRequest,
) -> PreviewOrderResponse:
    """Create a five-minute single-use confirmation bound to owner, cart/profile version, total."""
    identity_svc.ensure_onboarding_complete(db, user)
    cart = cart_svc._load_or_create_cart(db, user.id)
    if req.expected_version is not None and cart.version != req.expected_version:
        cart_svc._raise_stale_version(req.expected_version, cart.version)

    (
        rest,
        snapshot_items,
        pricing,
        eta_mins,
        is_est,
        addr_id,
        addr_summary,
        eff_diet,
        eff_allergens,
        profile_version,
    ) = _evaluate_cart_snapshot(db, user, cart)

    now = _utcnow()
    conf = OrderConfirmation(
        id=f"conf_{uuid.uuid4().hex[:16]}",
        user_id=user.id,
        cart_id=cart.id,
        cart_version=cart.version,
        profile_version=profile_version,
        restaurant_id=rest.id,
        restaurant_name=rest.name,
        address_id=addr_id,
        address_summary=addr_summary,
        effective_diet=eff_diet,
        effective_allergens_json=json.dumps(eff_allergens),
        subtotal_paise=pricing.subtotal_paise,
        total_paise=pricing.total_paise,
        delivery_fee_paise=pricing.delivery_fee_paise,
        platform_fee_paise=pricing.platform_fee_paise,
        tax_paise=pricing.tax_paise,
        delivery_fee_estimated=pricing.delivery_fee_estimated,
        eta_minutes=eta_mins,
        is_eta_estimated=is_est,
        items_snapshot_json=json.dumps(snapshot_items),
        high_value_required=pricing.total_paise > HIGH_VALUE_THRESHOLD_PAISE,
        high_value_approved_at=None,
        status="pending",
        consumed_at=None,
        expires_at=now + timedelta(minutes=PREVIEW_TTL_MINUTES),
        created_at=now,
    )
    db.add(conf)
    db.commit()
    db.refresh(conf)
    return _to_preview_response(conf)


def approve_high_value(
    db: Session,
    user: User,
    confirmation_id: str,
) -> PreviewOrderResponse:
    """Explicit owner-only second approval for quotes strictly above ₹2,000."""
    conf = db.scalar(
        select(OrderConfirmation).where(
            OrderConfirmation.id == confirmation_id.strip(),
            OrderConfirmation.user_id == user.id,
        )
    )
    if conf is None or conf.address_summary.startswith("Group:"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "CONFIRMATION_INVALID",
                "message": "Order confirmation not found",
            },
        )
    if conf.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_CONSUMED"
                if conf.status == "consumed"
                else "CONFIRMATION_INVALID",
                "message": f"Confirmation is no longer pending (status={conf.status})",
            },
        )
    now = _utcnow()
    if _as_utc(conf.expires_at) <= now:
        conf.status = "expired"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_EXPIRED",
                "message": "Order confirmation has expired",
            },
        )

    cart = cart_svc._load_or_create_cart(db, user.id)
    profile = identity_svc.get_profile(db, user)
    if cart.version != conf.cart_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "STALE_CART_VERSION",
                "message": "Cart changed since preview was created",
            },
        )
    if profile.version != conf.profile_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_INVALID",
                "message": "Profile changed since preview was created",
            },
        )

    if not conf.high_value_required:
        return _to_preview_response(conf)

    if conf.high_value_approved_at is None:
        upd_res = db.execute(
            update(OrderConfirmation)
            .where(
                OrderConfirmation.id == conf.id,
                OrderConfirmation.user_id == user.id,
                OrderConfirmation.status == "pending",
            )
            .values(high_value_approved_at=now)
        )
        if upd_res.rowcount != 1:  # type: ignore[attr-defined]
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "CONFIRMATION_INVALID",
                    "message": "Order confirmation is no longer pending",
                },
            )
        db.commit()
        db.refresh(conf)
    return _to_preview_response(conf)


def _load_order_with_details(db: Session, order_id: str, user_id: str) -> Order | None:
    stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events))
        .where(Order.id == order_id, Order.user_id == user_id)
    )
    return db.scalar(stmt)


def place_order(
    db: Session,
    user: User,
    req: PlaceOrderRequest,
    *,
    simulated_payment: bool = False,
) -> OrderResponse:
    """Atomically verify preview, lock cart, consume confirmation, create order, finalize cart."""
    # Lost-response recovery via idempotency key
    if req.idempotency_key:
        existing_idem = db.scalar(
            select(Order)
            .options(selectinload(Order.items), selectinload(Order.events))
            .where(
                Order.user_id == user.id,
                Order.idempotency_key == req.idempotency_key,
            )
        )
        if existing_idem is not None:
            if existing_idem.confirmation_id == req.confirmation_id.strip():
                return _to_order_response(existing_idem)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "CONFIRMATION_INVALID",
                    "message": "Idempotency key already used for a different confirmation",
                    "order_id": existing_idem.id,
                },
            )

    identity_svc.ensure_onboarding_complete(db, user)
    cid = req.confirmation_id.strip()
    conf = db.scalar(
        select(OrderConfirmation).where(
            OrderConfirmation.id == cid,
            OrderConfirmation.user_id == user.id,
        )
    )
    if conf is None or conf.address_summary.startswith("Group:"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "CONFIRMATION_INVALID",
                "message": "Order confirmation not found",
            },
        )

    if conf.status == "consumed":
        existing_order_id = db.scalar(
            select(Order.id).where(
                Order.confirmation_id == conf.id,
                Order.user_id == user.id,
            )
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_CONSUMED",
                "message": "Order confirmation has already been used",
                "order_id": existing_order_id,
            },
        )

    if conf.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_EXPIRED"
                if conf.status == "expired"
                else "CONFIRMATION_INVALID",
                "message": f"Order confirmation is not usable (status={conf.status})",
            },
        )

    now = _utcnow()
    if _as_utc(conf.expires_at) <= now:
        conf.status = "expired"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_EXPIRED",
                "message": "Order confirmation has expired",
            },
        )

    # Lock cart consistently (SELECT ... FOR UPDATE on PostgreSQL)
    cart = cart_svc._load_or_create_cart(db, user.id, for_update=True)
    if cart.id != conf.cart_id or cart.version != conf.cart_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "STALE_CART_VERSION",
                "message": "Cart has changed since preview was created",
                "expected_version": conf.cart_version,
                "current_version": cart.version,
            },
        )

    profile = identity_svc.get_profile(db, user)
    if profile.version != conf.profile_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_INVALID",
                "message": "Profile has changed since preview was created",
            },
        )

    # High-value gate (> ₹2,000 requires second distinct user-controlled approval)
    if conf.high_value_required and conf.high_value_approved_at is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "HIGH_VALUE_APPROVAL_REQUIRED",
                "message": (
                    f"Order total ₹{paise_to_rupees_value(conf.total_paise)} exceeds ₹2000 "
                    f"and requires explicit second approval"
                ),
                "confirmation_id": conf.id,
                "approval_url": f"/api/orders/confirmations/{conf.id}/approve",
            },
        )

    # Live recheck of eligibility and prices inside transaction
    (
        rest,
        snapshot_items,
        pricing,
        eta_mins,
        is_est,
        _addr_id,
        addr_summary,
        eff_diet,
        eff_allergens,
        _profile_version,
    ) = _evaluate_cart_snapshot(db, user, cart)

    if (
        pricing.subtotal_paise != conf.subtotal_paise
        or pricing.total_paise != conf.total_paise
        or pricing.breakdown() != _stored_breakdown(conf)
        or conf.address_id != _addr_id
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_INVALID",
                "message": (
                    f"Price changed since preview: quoted "
                    f"₹{paise_to_rupees_value(conf.total_paise)}, current "
                    f"₹{paise_to_rupees_value(pricing.total_paise)}"
                ),
            },
        )

    # Atomic state transitions: consume confirmation + finalize cart + create order
    try:
        conf_res = db.execute(
            update(OrderConfirmation)
            .where(
                OrderConfirmation.id == conf.id,
                OrderConfirmation.status == "pending",
            )
            .values(status="consumed", consumed_at=now)
        )
        if conf_res.rowcount != 1:  # type: ignore[attr-defined]
            db.rollback()
            existing_order_id = db.scalar(
                select(Order.id).where(
                    Order.confirmation_id == conf.id,
                    Order.user_id == user.id,
                )
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "CONFIRMATION_CONSUMED",
                    "message": "Order confirmation has already been consumed",
                    "order_id": existing_order_id,
                },
            )

        # Bump cart version atomically and clear items/overrides — blocks racing second preview
        cart_res = db.execute(
            update(Cart)
            .where(Cart.id == cart.id, Cart.version == conf.cart_version)
            .values(
                version=conf.cart_version + 1,
                restaurant_id=None,
                active_diet=None,
                active_allergens_json="[]",
                active_budget_paise=None,
                active_budget_strict=False,
                updated_at=now,
            )
        )
        if cart_res.rowcount != 1:  # type: ignore[attr-defined]
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "STALE_CART_VERSION",
                    "message": "Cart was modified or already checked out concurrently",
                },
            )

        db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))

        order_id = f"ord_{uuid.uuid4().hex[:16]}"
        order = Order(
            id=order_id,
            user_id=user.id,
            confirmation_id=conf.id,
            cart_id=cart.id,
            cart_version=conf.cart_version,
            profile_version=conf.profile_version,
            restaurant_id=rest.id,
            restaurant_name=rest.name,
            address_summary=addr_summary,
            effective_diet=eff_diet,
            effective_allergens_json=json.dumps(eff_allergens),
            subtotal_paise=pricing.subtotal_paise,
            total_paise=pricing.total_paise,
            delivery_fee_paise=pricing.delivery_fee_paise,
            platform_fee_paise=pricing.platform_fee_paise,
            tax_paise=pricing.tax_paise,
            delivery_fee_estimated=pricing.delivery_fee_estimated,
            eta_minutes=eta_mins,
            is_eta_estimated=is_est,
            status="PLACED",
            payment_method="SIMULATED_ONLINE" if simulated_payment else "PAY_ON_DELIVERY",
            payment_status="PAID" if simulated_payment else "DUE",
            version=1,
            next_transition_at=next_due_at("PLACED", base_time=now),
            idempotency_key=req.idempotency_key,
            high_value_approved=conf.high_value_approved_at is not None,
            placed_at=now,
            updated_at=now,
        )
        db.add(order)
        db.flush()

        if simulated_payment:
            db.add(PaymentTransaction(
                id=f"txn_{uuid.uuid4().hex}",
                order_id=order_id,
                source="CART",
                amount_paise=pricing.total_paise,
                created_at=now,
            ))

        for item in snapshot_items:
            db.add(
                OrderItem(
                    id=f"oi_{uuid.uuid4().hex[:16]}",
                    order_id=order_id,
                    dish_id=str(item["dish_id"]),
                    dish_name=str(item["name"]),
                    veg_type=str(item["veg_type"]),
                    jain_friendly=bool(item["jain_friendly"]),
                    spice_level=int(cast(int, item["spice_level"])),
                    quantity=int(cast(int, item["quantity"])),
                    unit_price_paise=int(cast(int, item["unit_price_paise"])),
                    line_total_paise=int(cast(int, item["line_total_paise"])),
                    prep_minutes=int(cast(int, item["prep_minutes"])),
                )
            )

        db.add(
            OrderEvent(
                id=f"oe_{uuid.uuid4().hex[:16]}",
                order_id=order_id,
                seq=1,
                event_type="PLACED",
                status="PLACED",
                message=(
                    f"Order placed from {rest.name}. "
                    f"₹{paise_to_rupees_value(pricing.total_paise)} "
                    + ("paid (simulation)." if simulated_payment else "due on delivery.")
                ),
                created_at=now,
            )
        )

        db.commit()
    except IntegrityError as exc:
        db.rollback()
        existing_order_id = db.scalar(
            select(Order.id).where(
                Order.confirmation_id == conf.id,
                Order.user_id == user.id,
            )
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_CONSUMED",
                "message": "Order confirmation conflict",
                "order_id": existing_order_id,
            },
        ) from exc

    loaded = _load_order_with_details(db, order_id, user.id)
    assert loaded is not None
    return _to_order_response(loaded)


def list_orders(db: Session, user: User) -> list[OrderResponse]:
    stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events))
        .where(Order.user_id == user.id)
        .order_by(Order.placed_at.desc())
    )
    return [_to_order_response(o) for o in db.scalars(stmt).all()]


def get_order(db: Session, user: User, order_id: str) -> OrderResponse:
    order = _load_order_with_details(db, order_id.strip(), user.id)
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": f"Order {order_id} not found"},
        )
    return _to_order_response(order)
