"""Owner-scoped favorites & same-restaurant complete meal combo builder."""

from __future__ import annotations

import uuid
from collections import defaultdict

from fastapi import HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models.catalogue import Dish, Restaurant
from app.models.favorites import SavedDish
from app.models.identity import User
from app.schemas.identity import normalize_allergens
from app.services import identity as identity_svc
from app.services.policy import (
    compute_cart_eta_minutes,
    evaluate_dish_eligibility,
    haversine_km,
    paise_to_rupees_value,
    resolve_user_location,
)
from app.services.pricing import price_checkout

_SIDE_HINTS = (
    "raita",
    "papad",
    "salad",
    "idli",
    "vada",
    "bread",
    "naan",
    "roti",
    "fries",
    "chaat",
    "samosa",
    "lassi",
    "chai",
    "tea",
    "coffee",
    "shake",
    "juice",
    "soda",
    "rasmalai",
    "gulab",
    "jamun",
    "kheer",
    "custard",
    "halwa",
    "brownie",
    "ice cream",
    "dessert",
)


class FavoriteDishView(BaseModel):
    dish_id: str
    restaurant_id: str
    restaurant_name: str
    cuisine: str
    city: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    price: int | float
    eta_minutes: int | None = None
    allergens: list[str]
    eligible: bool
    block_reason: str | None = None
    saved_at: str


class ComboDishItem(BaseModel):
    dish_id: str
    name: str
    role: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    price: int | float
    prep_minutes: int
    allergens: list[str]


class MealComboView(BaseModel):
    restaurant_id: str
    restaurant_name: str
    cuisine: str
    total: int | float
    budget_remaining: int | float
    eta_minutes: int | None = None
    items: list[ComboDishItem]
    summary: str


class MealComboResponse(BaseModel):
    city: str
    budget_cap: int | float
    combos: list[MealComboView]


def list_favorites(db: Session, user: User) -> list[FavoriteDishView]:
    profile = identity_svc.get_profile(db, user)
    rows = db.scalars(
        select(SavedDish)
        .where(SavedDish.user_id == user.id)
        .order_by(SavedDish.created_at.desc())
    ).all()
    if not rows:
        return []
    dish_ids = [r.dish_id for r in rows]
    dishes = {
        d.id: d
        for d in db.scalars(
            select(Dish)
            .options(selectinload(Dish.allergens), selectinload(Dish.restaurant))
            .where(Dish.id.in_(dish_ids))
        ).all()
    }
    location = resolve_user_location(db, user.id, profile.city)
    out: list[FavoriteDishView] = []
    for row in rows:
        dish = dishes.get(row.dish_id)
        if dish is None or dish.restaurant is None:
            continue
        rest = dish.restaurant
        decision = evaluate_dish_eligibility(
            dish,
            rest,
            user_city=profile.city,
            user_diet=profile.diet,
            user_allergens=profile.allergens,
        )
        eta_val: int | None = None
        if location is not None and rest.city.strip().lower() == profile.city.lower():
            dist_km = haversine_km(location[0], location[1], rest.lat, rest.lng)
            eta_val = compute_cart_eta_minutes(dist_km, [dish.prep_minutes])
        out.append(
            FavoriteDishView(
                dish_id=dish.id,
                restaurant_id=rest.id,
                restaurant_name=rest.name,
                cuisine=rest.cuisine,
                city=rest.city,
                name=dish.name,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                price=paise_to_rupees_value(dish.price_paise),
                eta_minutes=eta_val,
                allergens=normalize_allergens([a.allergen for a in dish.allergens]),
                eligible=decision.eligible,
                block_reason=(
                    None if decision.eligible else (decision.reason or decision.error_code)
                ),
                saved_at=row.created_at.isoformat(),
            )
        )
    return out


def add_favorite(db: Session, user: User, dish_id: str) -> list[FavoriteDishView]:
    clean_id = dish_id.strip()
    dish = db.get(Dish, clean_id)
    if dish is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": f"Dish {clean_id} not found"},
        )
    existing = db.scalar(
        select(SavedDish).where(SavedDish.user_id == user.id, SavedDish.dish_id == clean_id)
    )
    if existing is None:
        db.add(
            SavedDish(
                id=f"fav_{uuid.uuid4().hex[:16]}",
                user_id=user.id,
                dish_id=clean_id,
            )
        )
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
    return list_favorites(db, user)


def remove_favorite(db: Session, user: User, dish_id: str) -> None:
    clean_id = dish_id.strip()
    existing = db.scalar(
        select(SavedDish).where(SavedDish.user_id == user.id, SavedDish.dish_id == clean_id)
    )
    if existing is not None:
        db.delete(existing)
        db.commit()


def _is_side_or_sweet(dish: Dish) -> bool:
    name_l = dish.name.lower()
    return any(tok in name_l for tok in _SIDE_HINTS)


def build_meal_combos(
    db: Session,
    user: User,
    *,
    max_budget: int | None = None,
    spicy: bool = False,
    limit: int = 3,
) -> MealComboResponse:
    """Build deterministic same-restaurant Main + Side/Sweet combos within budget & policy."""
    profile = identity_svc.get_profile(db, user)
    cap_rupees = (
        max_budget
        if max_budget is not None
        else (profile.budget if profile.budget is not None else 500)
    )
    cap_paise = cap_rupees * 100

    restaurants = list(
        db.scalars(
            select(Restaurant)
            .where(
                func.lower(Restaurant.city) == profile.city.strip().lower(),
                Restaurant.is_open.is_(True),
            )
            .order_by(Restaurant.rating.desc(), Restaurant.id.asc())
        ).all()
    )
    if not restaurants:
        return MealComboResponse(city=profile.city, budget_cap=cap_rupees, combos=[])

    rest_ids = [r.id for r in restaurants]
    rest_map = {r.id: r for r in restaurants}
    dishes = db.scalars(
        select(Dish)
        .options(selectinload(Dish.allergens))
        .where(Dish.restaurant_id.in_(rest_ids))
    ).all()

    by_rest: dict[str, list[Dish]] = defaultdict(list)
    for d in dishes:
        rest = rest_map.get(d.restaurant_id)
        if rest is None:
            continue
        decision = evaluate_dish_eligibility(
            d,
            rest,
            user_city=profile.city,
            user_diet=profile.diet,
            user_allergens=profile.allergens,
        )
        if decision.eligible:
            by_rest[rest.id].append(d)

    location = resolve_user_location(db, user.id, profile.city)
    combos: list[tuple[tuple[int, int, float, int], MealComboView]] = []

    for rest in restaurants:
        eligible = by_rest.get(rest.id, [])
        if len(eligible) < 2:
            continue
        mains = [d for d in eligible if not _is_side_or_sweet(d)]
        sides = [d for d in eligible if _is_side_or_sweet(d)]
        if not mains:
            mains = sorted(eligible, key=lambda x: (-x.price_paise, x.name))
        if not sides:
            sides = sorted(eligible, key=lambda x: (x.price_paise, x.name))

        if spicy:
            spicy_mains = [d for d in mains if d.spice_level >= 4]
            if spicy_mains:
                mains = spicy_mains
            else:
                continue

        mains_sorted = sorted(mains, key=lambda x: (-x.rating, x.price_paise, x.id))
        sides_sorted = sorted(sides, key=lambda x: (x.price_paise, -x.rating, x.id))

        dist_km = haversine_km(location[0], location[1], rest.lat, rest.lng) if location else None
        best_pair: tuple[Dish, Dish, int] | None = None
        for m in mains_sorted[:8]:
            for s in sides_sorted[:8]:
                if m.id == s.id:
                    continue
                total_paise = price_checkout(m.price_paise + s.price_paise, dist_km).total_paise
                if total_paise <= cap_paise:
                    if best_pair is None or total_paise > best_pair[2]:
                        best_pair = (m, s, total_paise)
                    break
        if best_pair is None:
            continue
        m_dish, s_dish, total_paise = best_pair
        eta_val: int | None = None
        if dist_km is not None:
            eta_val = compute_cart_eta_minutes(dist_km, [m_dish.prep_minutes, s_dish.prep_minutes])
        remaining_paise = cap_paise - total_paise
        side_label = "Side / Treat" if _is_side_or_sweet(s_dish) else "Add-on"
        combos.append(
            (
                (
                    eta_val if eta_val is not None else 999,
                    remaining_paise,
                    -rest.rating,
                    total_paise,
                ),
                MealComboView(
                    restaurant_id=rest.id,
                    restaurant_name=rest.name,
                    cuisine=rest.cuisine,
                    total=paise_to_rupees_value(total_paise),
                    budget_remaining=paise_to_rupees_value(remaining_paise),
                    eta_minutes=eta_val,
                    items=[
                        ComboDishItem(
                            dish_id=m_dish.id,
                            name=m_dish.name,
                            role="Main",
                            veg_type=m_dish.veg_type,
                            jain_friendly=m_dish.jain_friendly,
                            spice_level=m_dish.spice_level,
                            price=paise_to_rupees_value(m_dish.price_paise),
                            prep_minutes=m_dish.prep_minutes,
                            allergens=normalize_allergens([a.allergen for a in m_dish.allergens]),
                        ),
                        ComboDishItem(
                            dish_id=s_dish.id,
                            name=s_dish.name,
                            role=side_label,
                            veg_type=s_dish.veg_type,
                            jain_friendly=s_dish.jain_friendly,
                            spice_level=s_dish.spice_level,
                            price=paise_to_rupees_value(s_dish.price_paise),
                            prep_minutes=s_dish.prep_minutes,
                            allergens=normalize_allergens([a.allergen for a in s_dish.allergens]),
                        ),
                    ],
                    summary=(
                        f"Main + {side_label.lower()} from {rest.name} "
                        f"for ₹{paise_to_rupees_value(total_paise)} "
                        f"(₹{paise_to_rupees_value(remaining_paise)} under cap)"
                    ),
                ),
            )
        )

    combos.sort(key=lambda pair: pair[0])
    return MealComboResponse(
        city=profile.city,
        budget_cap=cap_rupees,
        combos=[c for _, c in combos[: max(1, min(limit, 5))]],
    )
