"""M1.3 deterministic policy engine: diet, allergen, availability, price, and ETA rules.

Shared by discovery (M1.3), cart mutations (M1.4), and checkout (M2.1).
Operates completely independently of the LLM.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.catalogue import Dish, Restaurant
from app.models.identity import UserAddress
from app.schemas.discovery import PolicyDecision
from app.schemas.identity import DietType, normalize_allergens

AVG_CITY_SPEED_KMH = 18.0
SPICY_MIN_LEVEL = 4
IST_TZ = timezone(timedelta(hours=5, minutes=30), name="IST")
_OPEN_HOURS_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*[-–]\s*(\d{1,2}):(\d{2})\s*$")


@dataclass(frozen=True)
class ServingClockDecision:
    is_serving: bool
    serving_status: str  # OPEN | CLOSING_SOON | CLOSED_FOR_HOURS | CLOSED_MANUAL
    open_hours: str
    opens_at: str | None = None
    closes_at: str | None = None
    minutes_until_close: int | None = None
    minutes_until_open: int | None = None
    closing_warning: str | None = None


def parse_open_hours(raw: str) -> tuple[int, int] | None:
    """Parse 'HH:MM-HH:MM' into (open_minute_of_day, close_minute_of_day)."""
    match = _OPEN_HOURS_RE.match(raw or "")
    if not match:
        return None
    sh, sm, eh, em = (int(g) for g in match.groups())
    if not (0 <= sh <= 23 and 0 <= sm <= 59 and 0 <= eh <= 23 and 0 <= em <= 59):
        return None
    return sh * 60 + sm, eh * 60 + em


def _fmt_hhmm(minute_of_day: int) -> str:
    m = minute_of_day % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


def current_serving_datetime(now: datetime | None = None) -> datetime:
    """Return current IST wall-clock datetime (honoring optional serving_clock_iso override)."""
    if now is not None:
        dt = now.replace(tzinfo=UTC) if now.tzinfo is None else now
        return dt.astimezone(IST_TZ)
    override = (settings.serving_clock_iso or "").strip()
    if override:
        try:
            parsed = datetime.fromisoformat(override.replace("Z", "+00:00"))
            dt = parsed.replace(tzinfo=IST_TZ) if parsed.tzinfo is None else parsed
            return dt.astimezone(IST_TZ)
        except ValueError:
            pass
    return datetime.now(IST_TZ)


def evaluate_serving_window(
    restaurant: Restaurant,
    *,
    now: datetime | None = None,
    eta_minutes: int | None = None,
) -> ServingClockDecision:
    """Evaluate a restaurant's serving status using manual is_open + open_hours clock."""
    raw_hours = (restaurant.open_hours or "").strip()
    parsed = parse_open_hours(raw_hours)
    opens_at = _fmt_hhmm(parsed[0]) if parsed else None
    closes_at = _fmt_hhmm(parsed[1]) if parsed else None

    if not restaurant.is_open:
        return ServingClockDecision(
            is_serving=False,
            serving_status="CLOSED_MANUAL",
            open_hours=raw_hours,
            opens_at=opens_at,
            closes_at=closes_at,
            closing_warning=f"{restaurant.name} is temporarily closed.",
        )

    if not settings.enforce_serving_hours or parsed is None:
        return ServingClockDecision(
            is_serving=True,
            serving_status="OPEN",
            open_hours=raw_hours,
            opens_at=opens_at,
            closes_at=closes_at,
        )

    start_min, end_min = parsed
    local_now = current_serving_datetime(now)
    cur_min = local_now.hour * 60 + local_now.minute

    if start_min == end_min:
        # 24-hour window (e.g. 00:00-00:00)
        return ServingClockDecision(
            is_serving=True,
            serving_status="OPEN",
            open_hours=raw_hours,
            opens_at=opens_at,
            closes_at=closes_at,
        )

    overnight = end_min < start_min
    is_open_now = (
        (cur_min >= start_min or cur_min < end_min)
        if overnight
        else (start_min <= cur_min < end_min)
    )

    if not is_open_now:
        mins_until_open = (start_min - cur_min) % (24 * 60)
        return ServingClockDecision(
            is_serving=False,
            serving_status="CLOSED_FOR_HOURS",
            open_hours=raw_hours,
            opens_at=opens_at,
            closes_at=closes_at,
            minutes_until_open=mins_until_open,
            closing_warning=(
                f"{restaurant.name} is closed right now (hours {raw_hours} IST). "
                f"Opens at {opens_at} IST."
            ),
        )

    mins_until_close = (end_min - cur_min) % (24 * 60)
    if mins_until_close == 0:
        mins_until_close = 24 * 60
    threshold = max(0, settings.closing_soon_minutes)
    warning: str | None = None
    serving_status = "OPEN"
    if mins_until_close <= threshold:
        serving_status = "CLOSING_SOON"
        warning = f"Closes in {mins_until_close} min ({closes_at} IST)"
        if eta_minutes is not None and eta_minutes >= mins_until_close:
            warning += f" — ETA ~{eta_minutes} min may pass closing time"
    elif eta_minutes is not None and eta_minutes >= mins_until_close:
        serving_status = "CLOSING_SOON"
        warning = (
            f"Closes in {mins_until_close} min ({closes_at} IST) — "
            f"ETA ~{eta_minutes} min may pass closing time"
        )

    return ServingClockDecision(
        is_serving=True,
        serving_status=serving_status,
        open_hours=raw_hours,
        opens_at=opens_at,
        closes_at=closes_at,
        minutes_until_close=mins_until_close,
        closing_warning=warning,
    )

# Subset ordering: jain ⊂ veg ⊂ eggetarian ⊂ nonveg
_DIET_STRICTNESS: dict[str, int] = {
    "jain": 0,
    "veg": 1,
    "eggetarian": 2,
    "nonveg": 3,
}


def paise_to_rupees_value(paise: int) -> int | float:
    """Format internal integer paise as public INR rupees."""
    if paise % 100 == 0:
        return paise // 100
    return round(paise / 100.0, 2)


def normalize_veg_type(raw: str) -> str:
    val = raw.strip().lower().replace("-", "_").replace(" ", "_")
    if val in ("veg", "vegetarian"):
        return "veg"
    if val in ("egg", "eggetarian"):
        return "egg"
    if val in ("nonveg", "non_veg", "non_vegetarian"):
        return "nonveg"
    return val


def is_diet_allowed(veg_type: str, jain_friendly: bool, diet: str) -> bool:
    vt = normalize_veg_type(veg_type)
    d = diet.strip().lower()
    if d == "jain":
        return vt == "veg" and bool(jain_friendly)
    if d == "veg":
        return vt == "veg"
    if d == "eggetarian":
        return vt in ("veg", "egg")
    if d == "nonveg":
        return vt in ("veg", "egg", "nonveg")
    return False


def is_diet_relaxation(profile_diet: str, requested_diet: str) -> bool:
    """Return True if requested_diet is strictly less restrictive than profile_diet."""
    p = _DIET_STRICTNESS.get(profile_diet.strip().lower())
    r = _DIET_STRICTNESS.get(requested_diet.strip().lower())
    if p is None or r is None:
        return True
    return r > p


def resolve_effective_diet(
    profile_diet: DietType, requested_diet: DietType | None
) -> tuple[DietType | None, str | None]:
    """Tighten diet if requested; reject attempts to relax profile diet."""
    if requested_diet is None:
        return profile_diet, None
    if is_diet_relaxation(profile_diet, requested_diet):
        return None, (
            f"Requested diet '{requested_diet}' conflicts with stricter "
            f"profile diet '{profile_diet}'"
        )
    return requested_diet, None


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in kilometers between two WGS84 coordinates."""
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return r * c


def compute_travel_minutes(distance_km: float) -> int:
    """ETA travel time = ceil(distance_km * 60 / 18), 0 when distance is 0."""
    if distance_km <= 0.0:
        return 0
    return math.ceil(distance_km * 60.0 / AVG_CITY_SPEED_KMH)


def compute_cart_eta_minutes(distance_km: float, prep_minutes_list: Iterable[int]) -> int:
    """Single-restaurant cart ETA = travel_minutes + max(prep_minutes)."""
    prep = list(prep_minutes_list)
    return compute_travel_minutes(distance_km) + (max(prep) if prep else 0)


def is_city_center_location(city: str, lat: float, lng: float) -> bool:
    from app.services.weather import CITY_COORDS

    return CITY_COORDS.get(city.strip().lower()) == (lat, lng)


def resolve_user_location(
    db: Session, user_id: str, city: str
) -> tuple[float, float, bool] | None:
    """Return (lat, lng, is_estimated) for the user's city.

    Prefers the user's default saved address matching the city; otherwise falls
    back to the mean coordinates of seeded restaurants in that city.
    """
    addr = db.scalar(
        select(UserAddress).where(
            UserAddress.user_id == user_id,
            UserAddress.is_default.is_(True),
            func.lower(UserAddress.city) == city.strip().lower(),
        )
    )
    if addr is not None:
        return addr.lat, addr.lng, False

    row = db.execute(
        select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(
            func.lower(Restaurant.city) == city.strip().lower()
        )
    ).one()
    avg_lat, avg_lng = row[0], row[1]
    if avg_lat is None or avg_lng is None:
        return None
    return float(avg_lat), float(avg_lng), True


def check_price_bounds(
    price_paise: int,
    *,
    max_price_paise: int | None = None,
    max_price_lt_paise: int | None = None,
) -> bool:
    """Inclusive max_price ('up to') and strict max_price_lt ('under')."""
    if max_price_paise is not None and price_paise > max_price_paise:
        return False
    if max_price_lt_paise is not None and price_paise >= max_price_lt_paise:
        return False
    return True


def evaluate_dish_eligibility(
    dish: Dish,
    restaurant: Restaurant,
    *,
    user_city: str,
    user_diet: DietType,
    user_allergens: Iterable[str],
    extra_diet: DietType | None = None,
    extra_allergens: Iterable[str] = (),
) -> PolicyDecision:
    """Deterministic eligibility check for one dish at its restaurant."""
    serving = evaluate_serving_window(restaurant)
    if not serving.is_serving:
        if serving.serving_status == "CLOSED_FOR_HOURS":
            reason = (
                f"Restaurant {restaurant.id} ({restaurant.name}) is outside serving hours "
                f"({serving.open_hours} IST); opens at {serving.opens_at} IST"
            )
        else:
            reason = f"Restaurant {restaurant.id} ({restaurant.name}) is currently closed"
        return PolicyDecision(
            eligible=False,
            error_code="RESTAURANT_CLOSED",
            reason=reason,
        )

    if restaurant.city.strip().lower() != user_city.strip().lower():
        return PolicyDecision(
            eligible=False,
            error_code="FORBIDDEN",
            reason=f"Restaurant is in {restaurant.city}, outside profile city {user_city}",
        )

    effective_diet, diet_conflict = resolve_effective_diet(user_diet, extra_diet)
    if effective_diet is None:
        return PolicyDecision(
            eligible=False,
            error_code="INELIGIBLE_DIET",
            reason=diet_conflict,
        )

    if not is_diet_allowed(dish.veg_type, dish.jain_friendly, effective_diet):
        return PolicyDecision(
            eligible=False,
            error_code="INELIGIBLE_DIET",
            reason=(
                f"Dish {dish.id} (veg_type={dish.veg_type}, jain_friendly={dish.jain_friendly}) "
                f"is not eligible for diet '{effective_diet}'"
            ),
        )

    effective_allergens = set(normalize_allergens([*user_allergens, *extra_allergens]))
    dish_allergens = set(normalize_allergens([a.allergen for a in dish.allergens]))

    # Contradictory metadata check: egg dish conflicts with egg allergy even if unlisted
    if "egg" in effective_allergens and normalize_veg_type(dish.veg_type) == "egg":
        return PolicyDecision(
            eligible=False,
            error_code="ALLERGEN_CONFLICT",
            reason=f"Dish {dish.id} is an egg dish and conflicts with egg allergy",
        )

    # Conservative handling when allergen metadata is missing
    if not dish.allergens_known:
        if effective_allergens:
            return PolicyDecision(
                eligible=False,
                error_code="ALLERGEN_CONFLICT",
                reason=f"Dish {dish.id} has unknown allergen metadata; blocked conservatively",
            )
        return PolicyDecision(
            eligible=True,
            metadata_warning="Allergen metadata unknown; cross-contact safety cannot be guaranteed",
        )

    overlap = sorted(effective_allergens & dish_allergens)
    if overlap:
        return PolicyDecision(
            eligible=False,
            error_code="ALLERGEN_CONFLICT",
            reason=f"Dish {dish.id} contains restricted allergen(s): {', '.join(overlap)}",
        )

    return PolicyDecision(eligible=True)
