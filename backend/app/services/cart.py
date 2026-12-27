"""M1.4 cart service: persistent owner-scoped cart, policy checks, repricing, optimistic lock."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import cast

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models.cart import Cart, CartItem
from app.models.catalogue import Dish, Restaurant
from app.models.identity import User
from app.schemas.cart import (
    AddCartItemRequest,
    CartConstraintsResponse,
    CartItemResponse,
    CartResponse,
    CartSwapAlternative,
    CartSwapAlternativesResponse,
    SwapCartItemRequest,
    UpdateCartConstraintsRequest,
    UpdateCartItemRequest,
)
from app.schemas.identity import DietType, ProfileResponse, normalize_allergens
from app.services import identity as identity_svc
from app.services.policy import (
    compute_cart_eta_minutes,
    evaluate_dish_eligibility,
    evaluate_serving_window,
    haversine_km,
    is_city_center_location,
    paise_to_rupees_value,
    resolve_effective_diet,
    resolve_user_location,
)
from app.services.pricing import CheckoutPrice, price_checkout


def _cart_price(
    db: Session,
    user: User,
    city: str,
    restaurant: Restaurant | None,
    subtotal_paise: int,
    *,
    has_items: bool = True,
) -> CheckoutPrice:
    location = resolve_user_location(db, user.id, city) if restaurant is not None else None
    if restaurant is None or location is None or restaurant.city.lower() != city.lower():
        return price_checkout(subtotal_paise, None, has_items=has_items)
    lat, lng, estimated = location
    distance = haversine_km(lat, lng, restaurant.lat, restaurant.lng)
    return price_checkout(
        subtotal_paise,
        distance,
        estimated=estimated or is_city_center_location(city, lat, lng),
        has_items=has_items,
    )


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _load_active_allergens(cart: Cart) -> list[str]:
    try:
        raw = json.loads(cart.active_allergens_json or "[]")
        if isinstance(raw, list):
            return normalize_allergens([str(x) for x in raw])
    except json.JSONDecodeError:
        pass
    return []


def _effective_constraints(
    cart: Cart, profile: ProfileResponse
) -> tuple[DietType, list[str], int | None, bool]:
    """Return (effective_diet, effective_allergens, effective_budget_paise, strict)."""
    effective_diet: DietType = profile.diet
    if cart.active_diet is not None:
        tightened, _ = resolve_effective_diet(profile.diet, cast(DietType, cart.active_diet))
        if tightened is not None:
            effective_diet = tightened

    cart_allergens = _load_active_allergens(cart)
    effective_allergens = normalize_allergens([*profile.allergens, *cart_allergens])

    profile_budget_paise = profile.budget * 100 if profile.budget is not None else None
    effective_budget_paise = (
        cart.active_budget_paise
        if cart.active_budget_paise is not None
        else profile_budget_paise
    )
    return effective_diet, effective_allergens, effective_budget_paise, cart.active_budget_strict


def _is_within_budget(subtotal_paise: int, budget_paise: int | None, *, strict: bool) -> bool:
    if budget_paise is None:
        return True
    if strict:
        return subtotal_paise < budget_paise
    return subtotal_paise <= budget_paise


def _raise_budget_exceeded(
    subtotal_paise: int,
    budget_paise: int,
    *,
    strict: bool,
    message: str | None = None,
    unit_price_paise: int | None = None,
    requested_quantity: int | None = None,
    other_items_paise: int = 0,
    quote_total: Callable[[int], int] | None = None,
) -> None:
    op = "<" if strict else "<="
    detail: dict[str, object] = {
        "code": "BUDGET_EXCEEDED",
        "message": message
        or (
            f"Projected cart total ₹{paise_to_rupees_value(subtotal_paise)} "
            f"exceeds authorized limit ({op} ₹{paise_to_rupees_value(budget_paise)})"
        ),
        "projected_total": paise_to_rupees_value(subtotal_paise),
        "authorized_budget": paise_to_rupees_value(budget_paise),
        "budget_strict": strict,
        "proposed_budget": paise_to_rupees_value(subtotal_paise),
    }
    if unit_price_paise is not None and unit_price_paise > 0:
        cap = budget_paise - (1 if strict else 0)
        remaining = max(0, cap - other_items_paise)
        max_qty = remaining // unit_price_paise
        if quote_total is not None:
            low, high = 0, max_qty
            while low < high:
                quantity = (low + high + 1) // 2
                if quote_total(other_items_paise + quantity * unit_price_paise) <= cap:
                    low = quantity
                else:
                    high = quantity - 1
            max_qty = low
        detail["unit_price"] = paise_to_rupees_value(unit_price_paise)
        detail["max_affordable_quantity"] = max_qty
        if requested_quantity is not None:
            detail["requested_quantity"] = requested_quantity
            if max_qty >= 1:
                detail["suggestion"] = (
                    f"Only {max_qty} × at ₹{paise_to_rupees_value(unit_price_paise)} fits "
                    f"within your ₹{paise_to_rupees_value(budget_paise)} budget "
                    f"(requested {requested_quantity} = "
                    f"₹{paise_to_rupees_value(subtotal_paise)}). Ask the user whether to add "
                    f"{max_qty} instead or pick a cheaper option."
                )
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=detail,
    )


def _raise_stale_version(expected_version: int, current_version: int) -> None:
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "STALE_CART_VERSION",
            "message": (
                f"Cart version mismatch: expected {expected_version}, current {current_version}"
            ),
            "expected_version": expected_version,
            "current_version": current_version,
        },
    )


def _check_expected_version(cart: Cart, expected_version: int | None) -> None:
    if expected_version is not None and cart.version != expected_version:
        _raise_stale_version(expected_version, cart.version)


def _load_or_create_cart(db: Session, user_id: str, *, for_update: bool = False) -> Cart:
    stmt = (
        select(Cart)
        .options(selectinload(Cart.items))
        .where(Cart.user_id == user_id)
    )
    if for_update and db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    cart = db.scalar(stmt)
    if cart is not None:
        return cart

    cart = Cart(
        id=f"cart_{uuid.uuid4().hex[:16]}",
        user_id=user_id,
        status="active",
        version=1,
        active_allergens_json="[]",
        active_budget_strict=False,
    )
    db.add(cart)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(stmt)
        if existing is not None:
            return existing
        raise
    db.refresh(cart)
    return cart


def _atomic_bump_version(
    db: Session,
    cart_id: str,
    loaded_version: int,
    *,
    restaurant_id: str | None | object = ...,
    active_diet: str | None | object = ...,
    active_allergens_json: str | object = ...,
    active_budget_paise: int | None | object = ...,
    active_budget_strict: bool | object = ...,
) -> int:
    """Increment cart version atomically; raise STALE_CART_VERSION if raced."""
    values: dict[str, object] = {
        "version": loaded_version + 1,
        "updated_at": _utcnow(),
    }
    if restaurant_id is not ...:
        values["restaurant_id"] = restaurant_id
    if active_diet is not ...:
        values["active_diet"] = active_diet
    if active_allergens_json is not ...:
        values["active_allergens_json"] = active_allergens_json
    if active_budget_paise is not ...:
        values["active_budget_paise"] = active_budget_paise
    if active_budget_strict is not ...:
        values["active_budget_strict"] = active_budget_strict

    result = db.execute(
        update(Cart)
        .where(Cart.id == cart_id, Cart.version == loaded_version)
        .values(**values)
    )
    if result.rowcount != 1:  # type: ignore[attr-defined]
        db.rollback()
        current = db.scalar(select(Cart.version).where(Cart.id == cart_id))
        _raise_stale_version(loaded_version, int(current or 0))
    return loaded_version + 1


def _load_dish_with_restaurant(db: Session, dish_id: str) -> tuple[Dish, Restaurant]:
    stmt = (
        select(Dish)
        .options(selectinload(Dish.allergens), selectinload(Dish.restaurant))
        .where(Dish.id == dish_id.strip())
    )
    dish = db.scalar(stmt)
    if dish is None or dish.restaurant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": f"Dish {dish_id} not found"},
        )
    return dish, dish.restaurant


def _load_dishes_map(db: Session, dish_ids: list[str]) -> dict[str, Dish]:
    if not dish_ids:
        return {}
    stmt = (
        select(Dish)
        .options(selectinload(Dish.allergens), selectinload(Dish.restaurant))
        .where(Dish.id.in_(dish_ids))
    )
    return {d.id: d for d in db.scalars(stmt).all()}


def _require_eligible_dish(
    dish: Dish,
    restaurant: Restaurant,
    *,
    city: str,
    diet: DietType,
    allergens: list[str],
) -> None:
    decision = evaluate_dish_eligibility(
        dish,
        restaurant,
        user_city=city,
        user_diet=diet,
        user_allergens=allergens,
    )
    if not decision.eligible:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": decision.error_code or "VALIDATION_ERROR",
                "message": decision.reason or "Dish is ineligible",
                "dish_id": dish.id,
            },
        )


def _build_cart_response(db: Session, user: User, cart: Cart) -> CartResponse:
    profile = identity_svc.get_profile(db, user)
    eff_diet, eff_allergens, eff_budget_paise, eff_strict = _effective_constraints(cart, profile)

    dish_ids = [item.dish_id for item in cart.items]
    dishes_map = _load_dishes_map(db, dish_ids)

    warnings: list[str] = []
    item_responses: list[CartItemResponse] = []
    subtotal_paise = 0
    prep_minutes_list: list[int] = []
    restaurant_name: str | None = None
    restaurant_obj: Restaurant | None = None

    for item in cart.items:
        dish = dishes_map.get(item.dish_id)
        if dish is None or dish.restaurant is None:
            warnings.append(f"Dish {item.dish_id} is no longer available in catalogue")
            continue

        rest = dish.restaurant
        restaurant_obj = rest
        restaurant_name = rest.name
        decision = evaluate_dish_eligibility(
            dish,
            rest,
            user_city=profile.city,
            user_diet=eff_diet,
            user_allergens=eff_allergens,
        )
        if not decision.eligible:
            warnings.append(
                f"Item {dish.id} ({dish.name}) is currently ineligible: {decision.reason}"
            )
        if decision.metadata_warning:
            warnings.append(decision.metadata_warning)

        # Always reprice server-side from authoritative catalogue price
        unit_price_paise = dish.price_paise
        line_total_paise = unit_price_paise * item.quantity
        subtotal_paise += line_total_paise
        prep_minutes_list.append(dish.prep_minutes)

        item_responses.append(
            CartItemResponse(
                id=item.id,
                dish_id=dish.id,
                restaurant_id=dish.restaurant_id,
                name=dish.name,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                quantity=item.quantity,
                unit_price=paise_to_rupees_value(unit_price_paise),
                line_total=paise_to_rupees_value(line_total_paise),
                prep_minutes=dish.prep_minutes,
                allergens=normalize_allergens([a.allergen for a in dish.allergens]),
                allergens_known=dish.allergens_known,
                eligible=decision.eligible,
                metadata_warning=decision.metadata_warning,
            )
        )

    if restaurant_obj is None and cart.restaurant_id is not None:
        loaded_rest = db.get(Restaurant, cart.restaurant_id)
        if loaded_rest is not None:
            restaurant_obj = loaded_rest
            restaurant_name = loaded_rest.name

    eta_minutes: int | None = None
    dist_km: float | None = None
    fee_estimated = True
    is_eta_estimated = True
    if restaurant_obj is not None and prep_minutes_list:
        location = resolve_user_location(db, user.id, profile.city)
        if location is not None and restaurant_obj.city.strip().lower() == profile.city.lower():
            origin_lat, origin_lng, is_eta_estimated = location
            dist_km = haversine_km(origin_lat, origin_lng, restaurant_obj.lat, restaurant_obj.lng)
            eta_minutes = compute_cart_eta_minutes(dist_km, prep_minutes_list)
            fee_estimated = is_eta_estimated or is_city_center_location(
                profile.city, origin_lat, origin_lng
            )

    serving_status: str | None = None
    closing_warning: str | None = None
    if restaurant_obj is not None:
        serving = evaluate_serving_window(restaurant_obj, eta_minutes=eta_minutes)
        serving_status = serving.serving_status
        if serving.serving_status in ("CLOSING_SOON", "CLOSED_FOR_HOURS", "CLOSED_MANUAL"):
            closing_warning = serving.closing_warning
            if serving.serving_status == "CLOSING_SOON" and closing_warning:
                warnings.append(closing_warning)

    pricing = price_checkout(
        subtotal_paise, dist_km, estimated=fee_estimated, has_items=bool(item_responses)
    )
    return CartResponse(
        id=cart.id,
        restaurant_id=cart.restaurant_id,
        restaurant_name=restaurant_name,
        status=cart.status,
        version=cart.version,
        items=item_responses,
        item_count=sum(i.quantity for i in item_responses),
        subtotal=paise_to_rupees_value(subtotal_paise),
        total=paise_to_rupees_value(pricing.total_paise),
        pricing=pricing.breakdown(),
        eta_minutes=eta_minutes,
        is_eta_estimated=is_eta_estimated,
        serving_status=serving_status,
        closing_warning=closing_warning,
        constraints=CartConstraintsResponse(
            effective_diet=eff_diet,
            effective_allergens=eff_allergens,
            active_budget=(
                paise_to_rupees_value(eff_budget_paise) if eff_budget_paise is not None else None
            ),
            active_budget_strict=eff_strict,
            profile_budget=profile.budget,
        ),
        warnings=warnings,
    )


def get_cart(db: Session, user: User) -> CartResponse:
    """Return owner-scoped cart with live server-side repricing and policy status."""
    cart = _load_or_create_cart(db, user.id)
    return _build_cart_response(db, user, cart)


def _apply_tightening_overrides(
    eff_diet: DietType,
    eff_allergens: list[str],
    eff_budget_paise: int | None,
    eff_strict: bool,
    req: AddCartItemRequest,
) -> tuple[DietType, list[str], int | None, bool, bool]:
    """Apply diet/allergen/budget tightening from AddCartItemRequest; reject relaxations."""
    if req.extra_diet is not None:
        tightened, diet_conflict = resolve_effective_diet(eff_diet, req.extra_diet)
        if tightened is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "INELIGIBLE_DIET", "message": diet_conflict},
            )
        eff_diet = tightened

    if req.extra_allergens:
        eff_allergens = normalize_allergens([*eff_allergens, *req.extra_allergens])

    new_budget_paise = eff_budget_paise
    new_budget_strict = eff_strict
    budget_changed = False
    if req.max_budget is not None or req.max_budget_lt is not None:
        budget_changed = True
        if req.max_budget is not None and req.max_budget_lt is not None:
            req_paise = min(req.max_budget * 100, req.max_budget_lt * 100)
            req_strict = req.max_budget_lt * 100 <= req.max_budget * 100
        elif req.max_budget_lt is not None:
            req_paise = req.max_budget_lt * 100
            req_strict = True
        else:
            req_paise = int(req.max_budget or 0) * 100
            req_strict = False

        if eff_budget_paise is not None:
            is_increase = req_paise > eff_budget_paise or (
                req_paise == eff_budget_paise and eff_strict and not req_strict
            )
            if is_increase:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "BUDGET_EXCEEDED",
                        "message": (
                            f"Cannot raise authorized budget from "
                            f"₹{paise_to_rupees_value(eff_budget_paise)} to "
                            f"₹{paise_to_rupees_value(req_paise)} via add_item; "
                            f"use user-approved constraint update"
                        ),
                        "authorized_budget": paise_to_rupees_value(eff_budget_paise),
                        "proposed_budget": paise_to_rupees_value(req_paise),
                    },
                )
        new_budget_paise = req_paise
        new_budget_strict = req_strict

    return eff_diet, eff_allergens, new_budget_paise, new_budget_strict, budget_changed


def add_item(db: Session, user: User, req: AddCartItemRequest) -> CartResponse:
    """Add, set quantity, remove, or swap a dish in cart with independent write-time checks."""
    profile = identity_svc.get_profile(db, user)
    cart = _load_or_create_cart(db, user.id, for_update=True)
    loaded_version = cart.version
    _check_expected_version(cart, req.expected_version)

    # Remove mode (explicit remove=True or set_quantity=True with quantity=0)
    if req.remove or (req.set_quantity and req.quantity == 0):
        target_id = req.dish_id.strip()
        target = next((i for i in cart.items if i.dish_id == target_id), None)
        if target is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "NOT_FOUND", "message": f"Dish {target_id} is not in the cart"},
            )
        return remove_item(db, user, target.id, expected_version=req.expected_version)

    eff_diet, eff_allergens, eff_budget_paise, eff_strict = _effective_constraints(cart, profile)
    eff_diet, eff_allergens, new_budget_paise, new_budget_strict, budget_changed = (
        _apply_tightening_overrides(eff_diet, eff_allergens, eff_budget_paise, eff_strict, req)
    )

    # Swap mode: replace existing cart item matching swap_dish_id with dish_id
    if req.swap_dish_id is not None:
        old_dish_id = req.swap_dish_id.strip()
        swap_target = next((i for i in cart.items if i.dish_id == old_dish_id), None)
        if swap_target is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "NOT_FOUND",
                    "message": f"Dish {old_dish_id} is not in the cart to swap",
                },
            )
        new_dish, new_rest = _load_dish_with_restaurant(db, req.dish_id)
        _require_eligible_dish(
            new_dish, new_rest, city=profile.city, diet=eff_diet, allergens=eff_allergens
        )
        if (
            cart.restaurant_id is not None
            and new_rest.id != cart.restaurant_id
            and not req.replace_restaurant
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "VALIDATION_ERROR",
                    "message": (
                        f"Swap dish {new_dish.id} belongs to restaurant {new_rest.id}, "
                        f"expected cart restaurant {cart.restaurant_id}"
                    ),
                    "restaurant_conflict": True,
                    "existing_restaurant_id": cart.restaurant_id,
                    "requested_restaurant_id": new_rest.id,
                },
            )
        new_qty = req.quantity if req.set_quantity else swap_target.quantity
        other_items = (
            []
            if (cart.restaurant_id is not None and new_rest.id != cart.restaurant_id)
            else [i for i in cart.items if i.id != swap_target.id]
        )
        merge_target = next((i for i in other_items if i.dish_id == new_dish.id), None)
        dishes_map = _load_dishes_map(db, [i.dish_id for i in other_items])
        projected_subtotal = new_dish.price_paise * new_qty
        for item in other_items:
            retained_dish = dishes_map.get(item.dish_id)
            if retained_dish is None or retained_dish.restaurant is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "code": "VALIDATION_ERROR",
                        "message": f"Dish {item.dish_id} is no longer available",
                    },
                )
            _require_eligible_dish(
                retained_dish,
                retained_dish.restaurant,
                city=profile.city,
                diet=eff_diet,
                allergens=eff_allergens,
            )
            projected_subtotal += retained_dish.price_paise * item.quantity
        projected_total = _cart_price(
            db, user, profile.city, new_rest, projected_subtotal
        ).total_paise
        if not _is_within_budget(projected_total, new_budget_paise, strict=new_budget_strict):
            assert new_budget_paise is not None
            _raise_budget_exceeded(projected_total, new_budget_paise, strict=new_budget_strict)

        now = _utcnow()
        if cart.restaurant_id is not None and new_rest.id != cart.restaurant_id:
            for old_item in list(cart.items):
                db.delete(old_item)
            db.flush()
            db.add(
                CartItem(
                    id=f"ci_{uuid.uuid4().hex[:16]}",
                    cart_id=cart.id,
                    dish_id=new_dish.id,
                    quantity=new_qty,
                    unit_price_paise=new_dish.price_paise,
                    created_at=now,
                    updated_at=now,
                )
            )
        elif merge_target is not None:
            merge_target.quantity += new_qty
            merge_target.unit_price_paise = new_dish.price_paise
            merge_target.updated_at = now
            db.delete(swap_target)
        else:
            swap_target.dish_id = new_dish.id
            swap_target.quantity = new_qty
            swap_target.unit_price_paise = new_dish.price_paise
            swap_target.updated_at = now

        _atomic_bump_version(
            db,
            cart.id,
            loaded_version,
            restaurant_id=new_rest.id,
            active_diet=eff_diet if req.extra_diet is not None else ...,
            active_allergens_json=(
                json.dumps(eff_allergens) if req.extra_allergens else ...
            ),
            active_budget_paise=new_budget_paise if budget_changed else ...,
            active_budget_strict=new_budget_strict if budget_changed else ...,
        )
        db.commit()
        db.expire_all()
        refreshed = _load_or_create_cart(db, user.id)
        return _build_cart_response(db, user, refreshed)

    dish, restaurant = _load_dish_with_restaurant(db, req.dish_id)

    # Independent write-time policy check (guards against direct dish-ID bypass)
    _require_eligible_dish(
        dish, restaurant, city=profile.city, diet=eff_diet, allergens=eff_allergens
    )

    # Single-restaurant rule: ask before replacing existing restaurant
    replacing_restaurant = False
    if (
        cart.restaurant_id is not None
        and cart.restaurant_id != restaurant.id
        and len(cart.items) > 0
    ):
        if not req.replace_restaurant:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "VALIDATION_ERROR",
                    "message": (
                        f"Cart already contains items from restaurant {cart.restaurant_id}. "
                        f"Confirm replace_restaurant=true to switch to {restaurant.id}."
                    ),
                    "restaurant_conflict": True,
                    "existing_restaurant_id": cart.restaurant_id,
                    "requested_restaurant_id": restaurant.id,
                },
            )
        replacing_restaurant = True

    # Revalidate retained items and project the subtotal using live catalogue data.
    existing_items = [] if replacing_restaurant else list(cart.items)
    dishes_map = _load_dishes_map(db, [item.dish_id for item in existing_items])

    existing_item = next((i for i in existing_items if i.dish_id == dish.id), None)
    projected_subtotal = dish.price_paise * req.quantity
    for item in existing_items:
        if item.dish_id == dish.id:
            if not req.set_quantity:
                projected_subtotal += dish.price_paise * item.quantity
            continue
        retained_dish = dishes_map.get(item.dish_id)
        if retained_dish is None or retained_dish.restaurant is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "VALIDATION_ERROR",
                    "message": f"Dish {item.dish_id} is no longer available",
                },
            )
        _require_eligible_dish(
            retained_dish,
            retained_dish.restaurant,
            city=profile.city,
            diet=eff_diet,
            allergens=eff_allergens,
        )
        projected_subtotal += retained_dish.price_paise * item.quantity

    projected_total = _cart_price(
        db, user, profile.city, restaurant, projected_subtotal
    ).total_paise
    if not _is_within_budget(projected_total, new_budget_paise, strict=new_budget_strict):
        assert new_budget_paise is not None
        requested_qty = req.quantity if req.set_quantity else (
            (existing_item.quantity if existing_item is not None else 0) + req.quantity
        )
        other_paise = projected_subtotal - (dish.price_paise * requested_qty)
        _raise_budget_exceeded(
            projected_total,
            new_budget_paise,
            strict=new_budget_strict,
            unit_price_paise=dish.price_paise,
            requested_quantity=requested_qty,
            other_items_paise=max(0, other_paise),
            quote_total=lambda subtotal: _cart_price(
                db, user, profile.city, restaurant, subtotal
            ).total_paise,
        )

    # Atomic mutation with optimistic version bump
    now = _utcnow()
    if replacing_restaurant:
        for old_item in list(cart.items):
            db.delete(old_item)
        db.flush()

    if existing_item is not None:
        existing_item.quantity = req.quantity if req.set_quantity else (
            existing_item.quantity + req.quantity
        )
        existing_item.unit_price_paise = dish.price_paise
        existing_item.updated_at = now
    else:
        db.add(
            CartItem(
                id=f"ci_{uuid.uuid4().hex[:16]}",
                cart_id=cart.id,
                dish_id=dish.id,
                quantity=req.quantity,
                unit_price_paise=dish.price_paise,
                created_at=now,
                updated_at=now,
            )
        )

    _atomic_bump_version(
        db,
        cart.id,
        loaded_version,
        restaurant_id=restaurant.id,
        active_diet=eff_diet if req.extra_diet is not None else ...,
        active_allergens_json=(
            json.dumps(eff_allergens) if req.extra_allergens else ...
        ),
        active_budget_paise=new_budget_paise if budget_changed else ...,
        active_budget_strict=new_budget_strict if budget_changed else ...,
    )
    db.commit()
    db.expire_all()
    refreshed = _load_or_create_cart(db, user.id)
    return _build_cart_response(db, user, refreshed)


def set_item_quantity(
    db: Session,
    user: User,
    item_id: str,
    req: UpdateCartItemRequest,
) -> CartResponse:
    """Update quantity of an owned cart item (0 removes it), repricing and checking budget."""
    if req.quantity == 0:
        return remove_item(db, user, item_id, expected_version=req.expected_version)

    profile = identity_svc.get_profile(db, user)
    cart = _load_or_create_cart(db, user.id, for_update=True)
    loaded_version = cart.version
    _check_expected_version(cart, req.expected_version)

    target = next((i for i in cart.items if i.id == item_id), None)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": f"Cart item {item_id} not found"},
        )

    eff_diet, eff_allergens, eff_budget_paise, eff_strict = _effective_constraints(cart, profile)
    dish, restaurant = _load_dish_with_restaurant(db, target.dish_id)

    decision = evaluate_dish_eligibility(
        dish,
        restaurant,
        user_city=profile.city,
        user_diet=eff_diet,
        user_allergens=eff_allergens,
    )
    if not decision.eligible:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": decision.error_code or "VALIDATION_ERROR",
                "message": decision.reason or "Dish is ineligible",
                "dish_id": dish.id,
            },
        )

    dishes_map = _load_dishes_map(db, [i.dish_id for i in cart.items])
    projected_subtotal = 0
    for item in cart.items:
        d_obj = dishes_map.get(item.dish_id)
        price = d_obj.price_paise if d_obj is not None else item.unit_price_paise
        qty = req.quantity if item.id == target.id else item.quantity
        projected_subtotal += price * qty

    projected_total = _cart_price(
        db, user, profile.city, restaurant, projected_subtotal,
        has_items=len(cart.items) > 1 or req.quantity > 0,
    ).total_paise
    if req.quantity >= target.quantity and not _is_within_budget(
        projected_total, eff_budget_paise, strict=eff_strict
    ):
        assert eff_budget_paise is not None
        other_paise = max(0, projected_subtotal - dish.price_paise * req.quantity)
        _raise_budget_exceeded(
            projected_total,
            eff_budget_paise,
            strict=eff_strict,
            unit_price_paise=dish.price_paise,
            requested_quantity=req.quantity,
            other_items_paise=other_paise,
            quote_total=lambda subtotal: _cart_price(
                db, user, profile.city, restaurant, subtotal
            ).total_paise,
        )

    target.quantity = req.quantity
    target.unit_price_paise = dish.price_paise
    target.updated_at = _utcnow()

    _atomic_bump_version(db, cart.id, loaded_version)
    db.commit()
    db.expire_all()
    refreshed = _load_or_create_cart(db, user.id)
    return _build_cart_response(db, user, refreshed)


def remove_item(
    db: Session,
    user: User,
    item_id: str,
    *,
    expected_version: int | None = None,
) -> CartResponse:
    """Remove an owned cart item and clear restaurant_id when cart becomes empty."""
    cart = _load_or_create_cart(db, user.id, for_update=True)
    loaded_version = cart.version
    _check_expected_version(cart, expected_version)

    target = next((i for i in cart.items if i.id == item_id), None)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": f"Cart item {item_id} not found"},
        )

    remaining = [i for i in cart.items if i.id != target.id]
    new_restaurant_id: str | None = cart.restaurant_id if remaining else None

    db.delete(target)
    _atomic_bump_version(db, cart.id, loaded_version, restaurant_id=new_restaurant_id)
    db.commit()
    db.expire_all()
    refreshed = _load_or_create_cart(db, user.id)
    return _build_cart_response(db, user, refreshed)


def clear_cart(
    db: Session,
    user: User,
    *,
    expected_version: int | None = None,
) -> CartResponse:
    """Remove all items from the owner's cart and clear restaurant_id atomically."""
    cart = _load_or_create_cart(db, user.id, for_update=True)
    loaded_version = cart.version
    _check_expected_version(cart, expected_version)
    if not cart.items and cart.restaurant_id is None:
        return _build_cart_response(db, user, cart)
    for item in list(cart.items):
        db.delete(item)
    _atomic_bump_version(db, cart.id, loaded_version, restaurant_id=None)
    db.commit()
    db.expire_all()
    refreshed = _load_or_create_cart(db, user.id)
    return _build_cart_response(db, user, refreshed)


def get_swap_alternatives(
    db: Session,
    user: User,
    item_id: str,
    *,
    goal: str = "cheaper",
    limit: int = 5,
) -> CartSwapAlternativesResponse:
    """Return policy-safe same-restaurant swap alternatives ranked by goal."""
    if goal not in ("cheaper", "milder", "faster"):
        goal = "cheaper"
    profile = identity_svc.get_profile(db, user)
    cart = _load_or_create_cart(db, user.id)
    target = next((i for i in cart.items if i.id == item_id), None)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": f"Cart item {item_id} not found"},
        )
    eff_diet, eff_allergens, eff_budget_paise, eff_strict = _effective_constraints(cart, profile)
    cur_dish, rest = _load_dish_with_restaurant(db, target.dish_id)
    dishes_map = _load_dishes_map(db, [i.dish_id for i in cart.items])
    other_items = [i for i in cart.items if i.id != target.id]
    other_subtotal_paise = sum(
        (dishes_map[i.dish_id].price_paise if i.dish_id in dishes_map else i.unit_price_paise)
        * i.quantity
        for i in other_items
    )
    current_subtotal_paise = other_subtotal_paise + cur_dish.price_paise * target.quantity

    location = resolve_user_location(db, user.id, profile.city)
    dist_km: float | None = None
    if location is not None and rest.city.strip().lower() == profile.city.lower():
        origin_lat, origin_lng, _ = location
        dist_km = haversine_km(origin_lat, origin_lng, rest.lat, rest.lng)

    current_total_paise = price_checkout(current_subtotal_paise, dist_km).total_paise
    candidates = db.scalars(
        select(Dish)
        .options(selectinload(Dish.allergens))
        .where(Dish.restaurant_id == rest.id, Dish.id != cur_dish.id)
    ).all()

    scored: list[tuple[tuple[int, int, int, int, str], CartSwapAlternative]] = []
    for cand in candidates:
        decision = evaluate_dish_eligibility(
            cand,
            rest,
            user_city=profile.city,
            user_diet=eff_diet,
            user_allergens=eff_allergens,
        )
        if not decision.eligible:
            continue
        projected_paise = other_subtotal_paise + cand.price_paise * target.quantity
        projected_total = price_checkout(projected_paise, dist_km).total_paise
        fits = _is_within_budget(projected_total, eff_budget_paise, strict=eff_strict)
        price_delta_paise = (cand.price_paise - cur_dish.price_paise) * target.quantity
        spice_delta = cand.spice_level - cur_dish.spice_level
        eta_delta = cand.prep_minutes - cur_dish.prep_minutes
        eta_val = (
            compute_cart_eta_minutes(dist_km, [cand.prep_minutes])
            if dist_km is not None
            else None
        )

        reasons: list[str] = []
        if price_delta_paise < 0:
            reasons.append(f"Saves ₹{paise_to_rupees_value(-price_delta_paise)}")
        elif price_delta_paise == 0:
            reasons.append("Same price")
        if eff_budget_paise is not None and fits and not _is_within_budget(
            current_total_paise, eff_budget_paise, strict=eff_strict
        ):
            reasons.append("fits budget")
        if spice_delta < 0:
            reasons.append(f"milder (spice {cand.spice_level}/5)")
        if eta_delta < 0:
            reasons.append(f"~{-eta_delta} min faster")
        reason_text = " · ".join(reasons) if reasons else f"Spice {cand.spice_level}/5"

        if goal == "milder":
            sort_key = (
                0 if cand.spice_level < cur_dish.spice_level else 1,
                cand.spice_level,
                cand.price_paise,
                cand.prep_minutes,
                cand.name,
            )
        elif goal == "faster":
            sort_key = (
                0 if cand.prep_minutes < cur_dish.prep_minutes else 1,
                cand.prep_minutes,
                cand.price_paise,
                cand.spice_level,
                cand.name,
            )
        else:
            sort_key = (
                0 if fits else 1,
                0 if price_delta_paise < 0 else 1,
                cand.price_paise,
                cand.prep_minutes,
                cand.name,
            )

        scored.append(
            (
                sort_key,
                CartSwapAlternative(
                    dish_id=cand.id,
                    name=cand.name,
                    veg_type=cand.veg_type,
                    jain_friendly=cand.jain_friendly,
                    spice_level=cand.spice_level,
                    price=paise_to_rupees_value(cand.price_paise),
                    prep_minutes=cand.prep_minutes,
                    eta_minutes=eta_val,
                    allergens=normalize_allergens([a.allergen for a in cand.allergens]),
                    price_delta=paise_to_rupees_value(price_delta_paise),
                    spice_delta=spice_delta,
                    eta_delta=eta_delta,
                    projected_subtotal=paise_to_rupees_value(projected_paise),
                    projected_total=paise_to_rupees_value(projected_total),
                    fits_budget=fits,
                    reason=reason_text,
                ),
            )
        )

    scored.sort(key=lambda pair: pair[0])
    return CartSwapAlternativesResponse(
        item_id=target.id,
        current_dish_id=cur_dish.id,
        current_name=cur_dish.name,
        current_price=paise_to_rupees_value(cur_dish.price_paise),
        current_spice_level=cur_dish.spice_level,
        current_prep_minutes=cur_dish.prep_minutes,
        restaurant_id=rest.id,
        restaurant_name=rest.name,
        goal=goal,
        authorized_budget=(
            paise_to_rupees_value(eff_budget_paise) if eff_budget_paise is not None else None
        ),
        current_subtotal=paise_to_rupees_value(current_subtotal_paise),
        current_total=paise_to_rupees_value(current_total_paise),
        alternatives=[alt for _, alt in scored[: max(1, min(limit, 10))]],
    )


def swap_item(
    db: Session,
    user: User,
    item_id: str,
    req: SwapCartItemRequest,
) -> CartResponse:
    """Atomically replace an owned cart item with a new eligible dish at the same restaurant."""
    profile = identity_svc.get_profile(db, user)
    cart = _load_or_create_cart(db, user.id, for_update=True)
    loaded_version = cart.version
    _check_expected_version(cart, req.expected_version)

    target = next((i for i in cart.items if i.id == item_id), None)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": f"Cart item {item_id} not found"},
        )

    eff_diet, eff_allergens, eff_budget_paise, eff_strict = _effective_constraints(cart, profile)
    new_dish, new_rest = _load_dish_with_restaurant(db, req.new_dish_id)

    # Independent write-time eligibility check before touching existing item
    decision = evaluate_dish_eligibility(
        new_dish,
        new_rest,
        user_city=profile.city,
        user_diet=eff_diet,
        user_allergens=eff_allergens,
    )
    if not decision.eligible:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": decision.error_code or "VALIDATION_ERROR",
                "message": decision.reason or "Replacement dish is ineligible",
                "dish_id": new_dish.id,
            },
        )

    if cart.restaurant_id is not None and new_rest.id != cart.restaurant_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "VALIDATION_ERROR",
                "message": (
                    f"Swap dish {new_dish.id} belongs to restaurant {new_rest.id}, "
                    f"expected cart restaurant {cart.restaurant_id}"
                ),
                "restaurant_conflict": True,
                "existing_restaurant_id": cart.restaurant_id,
                "requested_restaurant_id": new_rest.id,
            },
        )

    new_qty = req.quantity if req.quantity is not None else target.quantity
    other_items = [i for i in cart.items if i.id != target.id]
    merge_target = next((i for i in other_items if i.dish_id == new_dish.id), None)

    dishes_map = _load_dishes_map(db, [i.dish_id for i in other_items])
    projected_subtotal = new_dish.price_paise * new_qty
    for item in other_items:
        d_obj = dishes_map.get(item.dish_id)
        price = d_obj.price_paise if d_obj is not None else item.unit_price_paise
        projected_subtotal += price * item.quantity

    projected_total = _cart_price(
        db, user, profile.city, new_rest, projected_subtotal
    ).total_paise
    if not _is_within_budget(projected_total, eff_budget_paise, strict=eff_strict):
        assert eff_budget_paise is not None
        _raise_budget_exceeded(projected_total, eff_budget_paise, strict=eff_strict)

    now = _utcnow()
    if merge_target is not None:
        merge_target.quantity += new_qty
        merge_target.unit_price_paise = new_dish.price_paise
        merge_target.updated_at = now
        db.delete(target)
    else:
        target.dish_id = new_dish.id
        target.quantity = new_qty
        target.unit_price_paise = new_dish.price_paise
        target.updated_at = now

    _atomic_bump_version(db, cart.id, loaded_version, restaurant_id=new_rest.id)
    db.commit()
    db.expire_all()
    refreshed = _load_or_create_cart(db, user.id)
    return _build_cart_response(db, user, refreshed)


def update_constraints(
    db: Session,
    user: User,
    req: UpdateCartConstraintsRequest,
) -> CartResponse:
    """Update active cart constraints with safety & spending authority enforcement."""
    profile = identity_svc.get_profile(db, user)
    cart = _load_or_create_cart(db, user.id, for_update=True)
    loaded_version = cart.version
    _check_expected_version(cart, req.expected_version)

    eff_diet, eff_allergens, eff_budget_paise, eff_strict = _effective_constraints(cart, profile)

    new_active_diet: str | None | object = ...
    if req.diet is not None:
        tightened, diet_conflict = resolve_effective_diet(eff_diet, req.diet)
        if tightened is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "INELIGIBLE_DIET", "message": diet_conflict},
            )
        new_active_diet = tightened

    new_active_allergens_json: str | object = ...
    if req.allergens is not None:
        requested = set(normalize_allergens(req.allergens))
        required = set(profile.allergens)
        missing = sorted(required - requested)
        if missing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "ALLERGEN_CONFLICT",
                    "message": (
                        f"Cannot remove profile allergen restriction(s): {', '.join(missing)}"
                    ),
                },
            )
        new_active_allergens_json = json.dumps(sorted(requested))

    new_budget_paise: int | None | object = ...
    new_budget_strict: bool | object = ...
    target_strict = req.budget_strict if req.budget_strict is not None else eff_strict

    if req.budget is not None:
        target_paise = req.budget * 100
        if eff_budget_paise is not None:
            is_increase = target_paise > eff_budget_paise or (
                target_paise == eff_budget_paise and eff_strict and not target_strict
            )
            if is_increase and not req.approve_budget_increase:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "BUDGET_EXCEEDED",
                        "message": (
                            f"Raising authorized budget from "
                            f"₹{paise_to_rupees_value(eff_budget_paise)} to "
                            f"₹{paise_to_rupees_value(target_paise)} requires explicit "
                            f"user approval (approve_budget_increase=true)"
                        ),
                        "authorized_budget": paise_to_rupees_value(eff_budget_paise),
                        "proposed_budget": paise_to_rupees_value(target_paise),
                    },
                )
        new_budget_paise = target_paise
        new_budget_strict = target_strict
    elif req.budget_strict is not None:
        if eff_strict and not req.budget_strict and not req.approve_budget_increase:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "BUDGET_EXCEEDED",
                    "message": (
                        "Relaxing strict budget boundary requires explicit user approval "
                        "(approve_budget_increase=true)"
                    ),
                },
            )
        new_budget_strict = req.budget_strict

    _atomic_bump_version(
        db,
        cart.id,
        loaded_version,
        active_diet=new_active_diet,
        active_allergens_json=new_active_allergens_json,
        active_budget_paise=new_budget_paise,
        active_budget_strict=new_budget_strict,
    )
    db.commit()
    db.expire_all()
    refreshed = _load_or_create_cart(db, user.id)
    return _build_cart_response(db, user, refreshed)
