"""M1.3 deterministic policy engine: diet, allergen, availability, price, and ETA rules.

Shared by discovery (M1.3), cart mutations (M1.4), and checkout (M2.1).
Operates completely independently of the LLM.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.catalogue import Dish, Restaurant
from app.models.identity import UserAddress
from app.schemas.discovery import PolicyDecision
from app.schemas.identity import DietType, normalize_allergens

AVG_CITY_SPEED_KMH = 18.0
SPICY_MIN_LEVEL = 4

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
    if not restaurant.is_open:
        return PolicyDecision(
            eligible=False,
            error_code="RESTAURANT_CLOSED",
            reason=f"Restaurant {restaurant.id} ({restaurant.name}) is currently closed",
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
