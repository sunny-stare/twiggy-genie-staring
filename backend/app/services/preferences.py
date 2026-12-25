"""G2 past-order preference memory & E2.6a deterministic time-of-day suggestions.

Strictly read-only and owner-scoped:
- Derives soft preferences ONLY from the authenticated user's own non-cancelled orders.
- Revalidates every candidate against current catalogue availability, city, diet,
  allergens, and profile budget before returning it.
- Fresh users with zero orders receive an empty preference list (never fake memory).
- Time-of-day suggestions use Asia/Kolkata (IST) with zero external API dependencies.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.catalogue import Dish, Restaurant
from app.models.identity import User
from app.models.order import Order, OrderItem
from app.schemas.identity import normalize_allergens
from app.services import identity as identity_svc
from app.services.policy import (
    compute_travel_minutes,
    evaluate_dish_eligibility,
    haversine_km,
    paise_to_rupees_value,
    resolve_user_location,
)

TimeBucket = Literal["morning", "afternoon", "night"]

_IST = timezone(timedelta(hours=5, minutes=30))

_TIME_BUCKET_KEYWORDS: dict[TimeBucket, tuple[str, ...]] = {
    "morning": (
        "dosa",
        "idli",
        "vada",
        "poha",
        "upma",
        "uttapam",
        "paratha",
        "omelette",
        "egg",
        "chai",
        "coffee",
        "sandwich",
    ),
    "afternoon": (
        "thali",
        "biryani",
        "pulao",
        "dal",
        "rice",
        "curry",
        "paneer",
        "roti",
        "naan",
        "chana",
        "rajma",
        "bowl",
    ),
    "night": (
        "tikka",
        "kebab",
        "noodles",
        "fried rice",
        "pasta",
        "pizza",
        "biryani",
        "curry",
        "masala",
        "paneer",
        "manchurian",
        "soup",
        "roll",
    ),
}

_TIME_BUCKET_LABELS: dict[TimeBucket, str] = {
    "morning": "Morning picks (IST)",
    "afternoon": "Afternoon picks (IST)",
    "night": "Evening & night picks (IST)",
}


class UsualOrderSuggestion(BaseModel):
    dish_id: str
    dish_name: str
    restaurant_id: str
    restaurant_name: str
    cuisine: str
    order_count: int
    last_ordered_at: str
    current_price: int | float
    eta_minutes: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    prompt_hint: str


class TimeOfDaySuggestion(BaseModel):
    dish_id: str
    dish_name: str
    restaurant_id: str
    restaurant_name: str
    cuisine: str
    current_price: int | float
    eta_minutes: int
    rating: float
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    time_bucket: TimeBucket
    reason: str


class RecommendationsResponse(BaseModel):
    has_order_history: bool
    total_past_orders: int
    filtered_out_count: int
    usual_orders: list[UsualOrderSuggestion]
    time_bucket: TimeBucket
    time_label: str
    time_of_day_picks: list[TimeOfDaySuggestion]


def resolve_ist_time_bucket(now: datetime | None = None) -> TimeBucket:
    """Map current (or provided) timestamp to IST morning / afternoon / night bucket."""
    ts = now if now is not None else datetime.now(UTC)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    hour = ts.astimezone(_IST).hour
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    return "night"


@dataclass
class _PastDishStats:
    count: int = 0
    last_ordered_at: datetime | None = None
    restaurant_id: str = ""
    dish_id: str = ""


def _compute_usual_orders(
    db: Session,
    user: User,
    *,
    limit: int = 3,
) -> tuple[int, int, list[UsualOrderSuggestion]]:
    profile = identity_svc.get_profile(db, user)
    past_orders = list(
        db.scalars(
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.user_id == user.id, Order.status != "CANCELLED")
            .order_by(Order.placed_at.desc())
        ).all()
    )
    if not past_orders:
        return 0, 0, []

    stats: dict[tuple[str, str], _PastDishStats] = defaultdict(_PastDishStats)
    for ord_row in past_orders:
        for item in ord_row.items:
            if not isinstance(item, OrderItem):
                continue
            key = (ord_row.restaurant_id, item.dish_id)
            st = stats[key]
            st.count += 1
            st.restaurant_id = ord_row.restaurant_id
            st.dish_id = item.dish_id
            if st.last_ordered_at is None or ord_row.placed_at > st.last_ordered_at:
                st.last_ordered_at = ord_row.placed_at

    location = resolve_user_location(db, user.id, profile.city)
    budget_paise = profile.budget * 100 if profile.budget is not None else None

    ranked_stats = sorted(
        stats.values(),
        key=lambda s: (-s.count, -(s.last_ordered_at.timestamp() if s.last_ordered_at else 0.0)),
    )

    suggestions: list[UsualOrderSuggestion] = []
    filtered_out = 0
    for st in ranked_stats:
        dish = db.scalar(
            select(Dish)
            .options(selectinload(Dish.allergens))
            .where(Dish.id == st.dish_id)
        )
        rest = db.get(Restaurant, st.restaurant_id)
        if dish is None or rest is None:
            filtered_out += 1
            continue
        decision = evaluate_dish_eligibility(
            dish,
            rest,
            user_city=profile.city,
            user_diet=profile.diet,
            user_allergens=profile.allergens,
        )
        if not decision.eligible:
            filtered_out += 1
            continue
        if budget_paise is not None and dish.price_paise > budget_paise:
            filtered_out += 1
            continue

        travel_mins = 15
        if location is not None:
            origin_lat, origin_lng, _ = location
            dist_km = round(haversine_km(origin_lat, origin_lng, rest.lat, rest.lng), 3)
            travel_mins = compute_travel_minutes(dist_km)
        eta_mins = travel_mins + dish.prep_minutes
        last_iso = st.last_ordered_at.isoformat() if st.last_ordered_at else ""
        suggestions.append(
            UsualOrderSuggestion(
                dish_id=dish.id,
                dish_name=dish.name,
                restaurant_id=rest.id,
                restaurant_name=rest.name,
                cuisine=rest.cuisine,
                order_count=st.count,
                last_ordered_at=last_iso,
                current_price=paise_to_rupees_value(dish.price_paise),
                eta_minutes=eta_mins,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=normalize_allergens([a.allergen for a in dish.allergens]),
                prompt_hint=f"Your usual from {rest.name}?",
            )
        )
        if len(suggestions) >= limit:
            break

    return len(past_orders), filtered_out, suggestions


def _compute_time_of_day_picks(
    db: Session,
    user: User,
    bucket: TimeBucket,
    *,
    limit: int = 3,
) -> list[TimeOfDaySuggestion]:
    profile = identity_svc.get_profile(db, user)
    location = resolve_user_location(db, user.id, profile.city)
    if location is None:
        return []
    origin_lat, origin_lng, _ = location
    budget_paise = profile.budget * 100 if profile.budget is not None else None
    keywords = _TIME_BUCKET_KEYWORDS[bucket]

    restaurants = list(
        db.scalars(
            select(Restaurant)
            .options(selectinload(Restaurant.dishes).selectinload(Dish.allergens))
            .where(
                func.lower(Restaurant.city) == profile.city.strip().lower(),
                Restaurant.is_open.is_(True),
            )
        ).all()
    )

    candidates: list[TimeOfDaySuggestion] = []
    for rest in restaurants:
        dist_km = round(haversine_km(origin_lat, origin_lng, rest.lat, rest.lng), 3)
        travel_mins = compute_travel_minutes(dist_km)
        for dish in rest.dishes:
            name_lower = dish.name.lower()
            matched_kw = next((kw for kw in keywords if kw in name_lower), None)
            if matched_kw is None:
                continue
            decision = evaluate_dish_eligibility(
                dish,
                rest,
                user_city=profile.city,
                user_diet=profile.diet,
                user_allergens=profile.allergens,
            )
            if not decision.eligible:
                continue
            if budget_paise is not None and dish.price_paise > budget_paise:
                continue
            candidates.append(
                TimeOfDaySuggestion(
                    dish_id=dish.id,
                    dish_name=dish.name,
                    restaurant_id=rest.id,
                    restaurant_name=rest.name,
                    cuisine=rest.cuisine,
                    current_price=paise_to_rupees_value(dish.price_paise),
                    eta_minutes=travel_mins + dish.prep_minutes,
                    rating=dish.rating,
                    veg_type=dish.veg_type,
                    jain_friendly=dish.jain_friendly,
                    spice_level=dish.spice_level,
                    allergens=normalize_allergens([a.allergen for a in dish.allergens]),
                    time_bucket=bucket,
                    reason=f"{bucket.capitalize()} IST match ({matched_kw})",
                )
            )

    candidates.sort(key=lambda c: (-c.rating, c.eta_minutes, float(c.current_price), c.dish_id))
    picks: list[TimeOfDaySuggestion] = []
    seen_rests: set[str] = set()
    for cand in candidates:
        if cand.restaurant_id in seen_rests and len(candidates) > limit:
            continue
        seen_rests.add(cand.restaurant_id)
        picks.append(cand)
        if len(picks) >= limit:
            break
    return picks


def get_recommendations(
    db: Session,
    user: User,
    *,
    time_bucket: TimeBucket | None = None,
    limit: int = 3,
) -> RecommendationsResponse:
    """Return owner-scoped past-order 'usual' memory + IST time-of-day safe picks."""
    bucket: TimeBucket = time_bucket if time_bucket is not None else resolve_ist_time_bucket()
    total_past, filtered_out, usuals = _compute_usual_orders(db, user, limit=limit)
    picks = _compute_time_of_day_picks(db, user, bucket, limit=limit)
    return RecommendationsResponse(
        has_order_history=total_past > 0,
        total_past_orders=total_past,
        filtered_out_count=filtered_out,
        usual_orders=usuals,
        time_bucket=bucket,
        time_label=_TIME_BUCKET_LABELS[bucket],
        time_of_day_picks=picks,
    )


def get_prompt_memory_summary(
    db: Session,
    user: User,
    *,
    limit: int = 2,
) -> list[dict[str, str | int]]:
    """Compact read-only soft preference memory for AgentController context note."""
    _, _, usuals = _compute_usual_orders(db, user, limit=limit)
    return [
        {
            "restaurant": u.restaurant_name,
            "dish": u.dish_name,
            "dish_id": u.dish_id,
            "orders": u.order_count,
        }
        for u in usuals
    ]
