"""G2 past-order preference memory, 6 IST dayparts & real weather-aware suggestions.

Strictly read-only and owner-scoped:
- Derives soft preferences ONLY from the authenticated user's own delivered orders.
- Revalidates every candidate against current catalogue availability, city, diet,
  allergens, and profile budget before returning it.
- Fresh users with zero orders receive an empty preference list (never fake memory).
- 6 IST dayparts: late_night (00-04), early_morning (05-07), morning (08-11),
  afternoon (12-16), evening (17-20), night (21-23).
- Weather picks use Open-Meteo city-level current conditions with safe empty fallback.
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
from app.services import weather as weather_svc
from app.services.policy import (
    compute_travel_minutes,
    evaluate_dish_eligibility,
    haversine_km,
    paise_to_rupees_value,
    resolve_user_location,
)
from app.services.pricing import price_checkout

TimeBucket = Literal[
    "late_night",
    "early_morning",
    "morning",
    "afternoon",
    "evening",
    "night",
]

_IST = timezone(timedelta(hours=5, minutes=30))

_TIME_BUCKET_KEYWORDS: dict[TimeBucket, tuple[str, ...]] = {
    "late_night": (
        "roll",
        "noodles",
        "fried rice",
        "maggi",
        "biryani",
        "manchurian",
        "momos",
        "burger",
        "pizza",
        "sandwich",
        "brownie",
    ),
    "early_morning": (
        "idli",
        "chai",
        "coffee",
        "poha",
        "upma",
        "vada",
        "dosa",
        "omelette",
        "toast",
    ),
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
    "evening": (
        "chaat",
        "samosa",
        "pakora",
        "tikka",
        "momos",
        "chai",
        "coffee",
        "vada",
        "sandwich",
        "roll",
        "dosa",
        "manchurian",
    ),
    "night": (
        "biryani",
        "tikka",
        "kebab",
        "curry",
        "masala",
        "paneer",
        "noodles",
        "fried rice",
        "pasta",
        "naan",
        "dal",
        "kheer",
    ),
}

_TIME_BUCKET_LABELS: dict[TimeBucket, str] = {
    "late_night": "Late-night cravings (12–5 AM IST)",
    "early_morning": "Early-morning fuel (5–8 AM IST)",
    "morning": "Morning breakfast (8 AM–12 PM IST)",
    "afternoon": "Afternoon lunch (12–5 PM IST)",
    "evening": "Evening bites (5–9 PM IST)",
    "night": "Night dinner (9 PM–12 AM IST)",
}

_TIME_BUCKET_TAGLINES: dict[TimeBucket, str] = {
    "late_night": "Quick, comforting late-night dishes — still filtered to your policy.",
    "early_morning": "Light, warm starts for early risers.",
    "morning": "Fresh South Indian classics, parathas, and morning sips.",
    "afternoon": "Balanced thalis, biryanis, and midday staples.",
    "evening": "Crisp snacks, chai companions, and street-food favorites.",
    "night": "Hearty curries, biryanis, and cozy night bowls.",
}

_WEATHER_KEYWORDS: dict[weather_svc.WeatherCondition, tuple[str, ...]] = {
    "rainy": (
        "pakora",
        "chai",
        "samosa",
        "soup",
        "noodles",
        "manchurian",
        "momos",
        "khichdi",
        "biryani",
        "masala",
    ),
    "hot": (
        "lassi",
        "ice cream",
        "kulfi",
        "raita",
        "salad",
        "curd",
        "juice",
        "kheer",
        "gulab",
        "rasmalai",
    ),
    "cool": (
        "soup",
        "tikka",
        "paratha",
        "chai",
        "coffee",
        "curry",
        "biryani",
        "noodles",
        "dal",
        "masala",
    ),
    "cloudy": ("chaat", "samosa", "chai", "dosa", "pulao", "paneer", "biryani", "roll"),
    "pleasant": ("biryani", "dosa", "thali", "paneer", "tikka", "pulao", "noodles", "curry"),
}

_WEATHER_TAGLINES: dict[weather_svc.WeatherCondition, str] = {
    "rainy": "Warm, crisp rainy-day comforts",
    "hot": "Cool, refreshing heat-beaters",
    "cool": "Cozy, warming plates for cool weather",
    "cloudy": "Easygoing overcast-day favorites",
    "pleasant": "Top-rated picks for pleasant weather",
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


class WeatherPickSuggestion(BaseModel):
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
    condition: weather_svc.WeatherCondition
    reason: str


class DaypartPosterMeta(BaseModel):
    bucket: TimeBucket
    label: str
    tagline: str


class RecommendationsResponse(BaseModel):
    has_order_history: bool
    total_past_orders: int
    filtered_out_count: int
    usual_orders: list[UsualOrderSuggestion]
    time_bucket: TimeBucket
    time_label: str
    time_tagline: str
    daypart_catalog: list[DaypartPosterMeta]
    time_of_day_picks: list[TimeOfDaySuggestion]
    weather: weather_svc.WeatherSnapshot | None = None
    weather_tagline: str | None = None
    weather_picks: list[WeatherPickSuggestion] = []


def resolve_ist_time_bucket(now: datetime | None = None) -> TimeBucket:
    """Map current (or provided) timestamp to 6 exact IST dayparts."""
    ts = now if now is not None else datetime.now(UTC)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    hour = ts.astimezone(_IST).hour
    if 0 <= hour < 5:
        return "late_night"
    if 5 <= hour < 8:
        return "early_morning"
    if 8 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 21:
        return "evening"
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
            .where(Order.user_id == user.id, Order.status == "DELIVERED")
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
        dist_km = haversine_km(location[0], location[1], rest.lat, rest.lng) if location else None
        total = price_checkout(dish.price_paise, dist_km).total_paise
        if budget_paise is not None and total > budget_paise:
            filtered_out += 1
            continue

        travel_mins = compute_travel_minutes(dist_km) if dist_km is not None else 15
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


def _load_eligible_dishes_in_city(
    db: Session,
    user: User,
) -> list[tuple[Restaurant, Dish, int]]:
    profile = identity_svc.get_profile(db, user)
    location = resolve_user_location(db, user.id, profile.city)
    if location is None:
        return []
    origin_lat, origin_lng, _ = location
    budget_paise = profile.budget * 100 if profile.budget is not None else None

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
    out: list[tuple[Restaurant, Dish, int]] = []
    for rest in restaurants:
        dist_km = haversine_km(origin_lat, origin_lng, rest.lat, rest.lng)
        travel_mins = compute_travel_minutes(dist_km)
        for dish in rest.dishes:
            decision = evaluate_dish_eligibility(
                dish,
                rest,
                user_city=profile.city,
                user_diet=profile.diet,
                user_allergens=profile.allergens,
            )
            if not decision.eligible:
                continue
            total = price_checkout(dish.price_paise, dist_km).total_paise
            if budget_paise is not None and total > budget_paise:
                continue
            out.append((rest, dish, travel_mins + dish.prep_minutes))
    return out


def _compute_time_of_day_picks(
    eligible: list[tuple[Restaurant, Dish, int]],
    bucket: TimeBucket,
    *,
    limit: int = 3,
) -> list[TimeOfDaySuggestion]:
    keywords = _TIME_BUCKET_KEYWORDS[bucket]
    candidates: list[TimeOfDaySuggestion] = []
    for rest, dish, eta_mins in eligible:
        name_lower = dish.name.lower()
        matched_kw = next((kw for kw in keywords if kw in name_lower), None)
        if matched_kw is None:
            continue
        candidates.append(
            TimeOfDaySuggestion(
                dish_id=dish.id,
                dish_name=dish.name,
                restaurant_id=rest.id,
                restaurant_name=rest.name,
                cuisine=rest.cuisine,
                current_price=paise_to_rupees_value(dish.price_paise),
                eta_minutes=eta_mins,
                rating=dish.rating,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=normalize_allergens([a.allergen for a in dish.allergens]),
                time_bucket=bucket,
                reason=f"{bucket.replace('_', ' ').title()} IST ({matched_kw})",
            )
        )

    # Graceful fallback to top-rated safe dishes when small fixture has no keyword match
    if not candidates and eligible:
        for rest, dish, eta_mins in eligible:
            candidates.append(
                TimeOfDaySuggestion(
                    dish_id=dish.id,
                    dish_name=dish.name,
                    restaurant_id=rest.id,
                    restaurant_name=rest.name,
                    cuisine=rest.cuisine,
                    current_price=paise_to_rupees_value(dish.price_paise),
                    eta_minutes=eta_mins,
                    rating=dish.rating,
                    veg_type=dish.veg_type,
                    jain_friendly=dish.jain_friendly,
                    spice_level=dish.spice_level,
                    allergens=normalize_allergens([a.allergen for a in dish.allergens]),
                    time_bucket=bucket,
                    reason=f"Top safe pick for {bucket.replace('_', ' ')}",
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


def _compute_weather_picks(
    eligible: list[tuple[Restaurant, Dish, int]],
    weather_snap: weather_svc.WeatherSnapshot,
    *,
    limit: int = 3,
) -> list[WeatherPickSuggestion]:
    if not weather_snap.available or weather_snap.condition is None:
        return []
    cond = weather_snap.condition
    keywords = _WEATHER_KEYWORDS[cond]
    candidates: list[WeatherPickSuggestion] = []
    for rest, dish, eta_mins in eligible:
        name_lower = dish.name.lower()
        matched_kw = next((kw for kw in keywords if kw in name_lower), None)
        if matched_kw is None:
            continue
        candidates.append(
            WeatherPickSuggestion(
                dish_id=dish.id,
                dish_name=dish.name,
                restaurant_id=rest.id,
                restaurant_name=rest.name,
                cuisine=rest.cuisine,
                current_price=paise_to_rupees_value(dish.price_paise),
                eta_minutes=eta_mins,
                rating=dish.rating,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=normalize_allergens([a.allergen for a in dish.allergens]),
                condition=cond,
                reason=f"{weather_snap.label} ({matched_kw})",
            )
        )
    candidates.sort(key=lambda c: (-c.rating, c.eta_minutes, float(c.current_price), c.dish_id))
    picks: list[WeatherPickSuggestion] = []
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
    include_weather: bool = True,
    limit: int = 3,
) -> RecommendationsResponse:
    """Return owner-scoped 'usual' memory, 6-daypart IST picks, and real weather picks."""
    profile = identity_svc.get_profile(db, user)
    bucket: TimeBucket = time_bucket if time_bucket is not None else resolve_ist_time_bucket()
    total_past, filtered_out, usuals = _compute_usual_orders(db, user, limit=limit)
    eligible = _load_eligible_dishes_in_city(db, user)
    picks = _compute_time_of_day_picks(eligible, bucket, limit=limit)

    weather_snap: weather_svc.WeatherSnapshot | None = None
    weather_picks: list[WeatherPickSuggestion] = []
    weather_tagline: str | None = None
    if include_weather:
        weather_snap = weather_svc.get_city_weather(profile.city)
        if weather_snap.available and weather_snap.condition is not None:
            weather_tagline = _WEATHER_TAGLINES[weather_snap.condition]
            weather_picks = _compute_weather_picks(eligible, weather_snap, limit=limit)

    catalog = [
        DaypartPosterMeta(bucket=b, label=_TIME_BUCKET_LABELS[b], tagline=_TIME_BUCKET_TAGLINES[b])
        for b in ("late_night", "early_morning", "morning", "afternoon", "evening", "night")
    ]
    return RecommendationsResponse(
        has_order_history=total_past > 0,
        total_past_orders=total_past,
        filtered_out_count=filtered_out,
        usual_orders=usuals,
        time_bucket=bucket,
        time_label=_TIME_BUCKET_LABELS[bucket],
        time_tagline=_TIME_BUCKET_TAGLINES[bucket],
        daypart_catalog=catalog,
        time_of_day_picks=picks,
        weather=weather_snap,
        weather_tagline=weather_tagline,
        weather_picks=weather_picks,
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
