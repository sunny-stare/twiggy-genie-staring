"""M1.3 discovery & ranking service backed by the seeded catalogue and owner-scoped profile."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.catalogue import Dish, Restaurant
from app.models.identity import User
from app.schemas.discovery import (
    DishSummary,
    MenuDishItem,
    MenuResponse,
    RestaurantDiscoveryItem,
    RestaurantInfo,
    SafeAlternativeItem,
    SearchRestaurantsRequest,
    SearchRestaurantsResponse,
)
from app.schemas.identity import DietType, normalize_allergens
from app.services import identity as identity_svc
from app.services.policy import (
    SPICY_MIN_LEVEL,
    check_price_bounds,
    compute_travel_minutes,
    evaluate_dish_eligibility,
    evaluate_serving_window,
    haversine_km,
    paise_to_rupees_value,
    resolve_effective_diet,
    resolve_user_location,
)
from app.services.pricing import price_checkout

_DESSERT_TERMS: tuple[str, ...] = (
    "gulab jamun",
    "rasmalai",
    "brownie",
    "halwa",
    "kheer",
    "kulfi",
    "cake",
    "custard",
    "chikki",
    "ice cream",
    "payasam",
    "jalebi",
    "ladoo",
    "barfi",
)

_CATEGORY_QUERY_TERMS: dict[str, tuple[str, ...]] = {
    "dessert": _DESSERT_TERMS,
    "desserts": _DESSERT_TERMS,
    "sweet": _DESSERT_TERMS,
    "sweets": _DESSERT_TERMS,
}

_QUERY_ALIASES: tuple[tuple[str, str], ...] = (
    ("fry rice", "fried rice"),
    ("fryed rice", "fried rice"),
    ("fride rice", "fried rice"),
)


def dish_matches_query(dish_name_lower: str, query_term: str) -> bool:
    if query_term in dish_name_lower:
        return True
    for alias, canonical in _QUERY_ALIASES:
        if alias in query_term and query_term.replace(alias, canonical) in dish_name_lower:
            return True
    category_terms = _CATEGORY_QUERY_TERMS.get(query_term)
    if category_terms:
        return any(term in dish_name_lower for term in category_terms)
    return False


def _compute_restaurant_score(
    restaurant_rating: float,
    min_eta_minutes: int,
    best_dish_rating: float,
) -> float:
    """Deterministic ranking score (higher is better)."""
    return round(restaurant_rating * 20.0 - min_eta_minutes * 0.5 + best_dish_rating * 5.0, 4)


def search_restaurants(
    db: Session,
    user: User,
    req: SearchRestaurantsRequest,
) -> SearchRestaurantsResponse:
    """Search own-city open restaurants and rank only eligible matching dishes."""
    profile = identity_svc.get_profile(db, user)
    user_city = profile.city
    effective_allergens = normalize_allergens([*profile.allergens, *req.allergens])

    # Helper for returning empty response with conflict/message
    def _empty(
        effective_diet: DietType = profile.diet,
        *,
        is_estimated: bool = True,
        conflict: str | None = None,
        message: str | None = None,
    ) -> SearchRestaurantsResponse:
        return SearchRestaurantsResponse(
            city=user_city,
            eta_basis="saved_address" if not is_estimated else "city_mean_estimate",
            is_eta_estimated=is_estimated,
            effective_diet=effective_diet,
            effective_allergens=effective_allergens,
            restaurants=[],
            total_restaurants=0,
            total_dishes=0,
            conflict=conflict,
            message=message,
        )

    # Check conflicting city filter (own-city enforcement)
    if req.city is not None and req.city.strip().lower() != user_city.strip().lower():
        return _empty(
            conflict="CITY_MISMATCH",
            message=(
                f"Requested city '{req.city.strip()}' conflicts with profile city '{user_city}'"
            ),
        )

    # Check diet tightening vs relaxation conflict
    effective_diet, diet_conflict = resolve_effective_diet(profile.diet, req.diet)
    if effective_diet is None:
        return _empty(conflict="DIET_CONFLICT", message=diet_conflict)

    # Check conflicting spice filters
    eff_min_spice = req.min_spice
    if req.spicy is True:
        eff_min_spice = max(eff_min_spice, SPICY_MIN_LEVEL) if eff_min_spice else SPICY_MIN_LEVEL
    eff_max_spice = req.max_spice
    if req.spicy is False:
        non_spicy_max = SPICY_MIN_LEVEL - 1
        eff_max_spice = (
            min(eff_max_spice, non_spicy_max) if eff_max_spice is not None else non_spicy_max
        )
    if eff_min_spice is not None and eff_max_spice is not None and eff_min_spice > eff_max_spice:
        return _empty(
            effective_diet=effective_diet,
            conflict="SPICE_CONFLICT",
            message=(
                f"Conflicting spice filters: min_spice={eff_min_spice} > max_spice={eff_max_spice}"
            ),
        )

    # Check contradictory price filters
    max_price_paise = req.max_price * 100 if req.max_price is not None else None
    max_price_lt_paise = req.max_price_lt * 100 if req.max_price_lt is not None else None
    if max_price_lt_paise == 0:
        return _empty(
            effective_diet=effective_diet,
            conflict="IMPOSSIBLE_PRICE",
            message="Strict price cap under ₹0 cannot match any dish",
        )

    location = resolve_user_location(db, user.id, user_city)
    if location is None:
        return _empty(
            effective_diet=effective_diet,
            message=f"No restaurants found in {user_city}",
        )
    origin_lat, origin_lng, is_estimated = location

    stmt = (
        select(Restaurant)
        .options(selectinload(Restaurant.dishes).selectinload(Dish.allergens))
        .where(func.lower(Restaurant.city) == user_city.strip().lower())
    )
    if not req.include_closed:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if req.cuisine is not None and req.cuisine.strip():
        cuisine_term = req.cuisine.strip().lower()
        stmt = stmt.where(func.lower(Restaurant.cuisine).contains(cuisine_term))
    if req.min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= req.min_rating)

    restaurants = list(db.scalars(stmt).all())
    query_term = req.query.strip().lower() if req.query and req.query.strip() else None

    results: list[RestaurantDiscoveryItem] = []
    closed_results: list[RestaurantDiscoveryItem] = []
    total_dishes = 0
    has_price_bound = max_price_paise is not None or max_price_lt_paise is not None
    track_over_budget = has_price_bound and (
        query_term is not None or (req.cuisine is not None and req.cuisine.strip() != "")
    )
    over_budget_candidates: list[SafeAlternativeItem] = []
    closed_for_hours_info: list[tuple[int, str, str, str]] = []
    policy_blocked_info: list[str] = []

    for rest in restaurants:
        dist_km = haversine_km(origin_lat, origin_lng, rest.lat, rest.lng)
        travel_mins = compute_travel_minutes(dist_km)
        rest_name_matches = (
            query_term is not None
            and query_term not in _CATEGORY_QUERY_TERMS
            and query_term in rest.name.lower()
        )

        rest_serving = evaluate_serving_window(rest)
        if not rest.is_open or rest_serving.serving_status == "CLOSED_FOR_HOURS":
            rest_matches_filter = (
                query_term is None
                or rest_name_matches
                or any(dish_matches_query(d.name.lower(), query_term) for d in rest.dishes)
            )
            if (
                rest_serving.serving_status == "CLOSED_FOR_HOURS"
                and rest_matches_filter
                and rest_serving.opens_at
            ):
                closed_for_hours_info.append(
                    (
                        rest_serving.minutes_until_open or 0,
                        rest.name,
                        rest_serving.open_hours,
                        rest_serving.opens_at,
                    )
                )
            if req.include_closed and rest_matches_filter:
                closed_results.append(
                    RestaurantDiscoveryItem(
                        id=rest.id,
                        name=rest.name,
                        city=rest.city,
                        cuisine=rest.cuisine,
                        rating=rest.rating,
                        open_hours=rest.open_hours,
                        is_open=False,
                        price_band=rest.price_band,
                        serving_status=rest_serving.serving_status,
                        closes_at=rest_serving.closes_at,
                        opens_at=rest_serving.opens_at,
                        minutes_until_close=None,
                        minutes_until_open=rest_serving.minutes_until_open,
                        closing_warning=rest_serving.closing_warning,
                        distance_km=round(dist_km, 3),
                        travel_minutes=travel_mins,
                        min_eta_minutes=0,
                        is_eta_estimated=is_estimated,
                        score=0.0,
                        matching_dishes=[],
                    )
                )
            continue

        eligible_dishes: list[DishSummary] = []
        for dish in rest.dishes:
            decision = evaluate_dish_eligibility(
                dish,
                rest,
                user_city=user_city,
                user_diet=profile.diet,
                user_allergens=profile.allergens,
                extra_diet=req.diet,
                extra_allergens=req.allergens,
            )
            if not decision.eligible:
                if (
                    query_term is not None
                    and decision.error_code in ("ALLERGEN_CONFLICT", "INELIGIBLE_DIET")
                    and (rest_name_matches or dish_matches_query(dish.name.lower(), query_term))
                    and len(policy_blocked_info) < 3
                ):
                    msg_item = f"{dish.name} at {rest.name} ({decision.reason})"
                    if msg_item not in policy_blocked_info:
                        policy_blocked_info.append(msg_item)
                continue

            if query_term is not None and not rest_name_matches:
                if not dish_matches_query(dish.name.lower(), query_term):
                    continue

            total = price_checkout(dish.price_paise * req.quantity, dist_km).total_paise
            if not check_price_bounds(
                total,
                max_price_paise=max_price_paise,
                max_price_lt_paise=max_price_lt_paise,
            ):
                if track_over_budget:
                    if eff_min_spice is not None and dish.spice_level < eff_min_spice:
                        continue
                    if eff_max_spice is not None and dish.spice_level > eff_max_spice:
                        continue
                    eta_mins = travel_mins + dish.prep_minutes
                    if req.max_eta is not None and eta_mins > req.max_eta:
                        continue
                    over_budget_candidates.append(
                        SafeAlternativeItem(
                            dish_id=dish.id,
                            restaurant_id=rest.id,
                            restaurant_name=rest.name,
                            cuisine=rest.cuisine,
                            name=dish.name,
                            veg_type=dish.veg_type,
                            jain_friendly=dish.jain_friendly,
                            spice_level=dish.spice_level,
                            price=paise_to_rupees_value(dish.price_paise),
                            estimated_checkout_total=paise_to_rupees_value(total),
                            eta_minutes=eta_mins,
                            rating=dish.rating,
                            allergens=normalize_allergens([a.allergen for a in dish.allergens]),
                            open_hours=rest.open_hours,
                        )
                    )
                continue

            if eff_min_spice is not None and dish.spice_level < eff_min_spice:
                continue
            if eff_max_spice is not None and dish.spice_level > eff_max_spice:
                continue

            eta_mins = travel_mins + dish.prep_minutes
            if req.max_eta is not None and eta_mins > req.max_eta:
                continue

            dish_allergens = normalize_allergens([a.allergen for a in dish.allergens])
            dish_serving = evaluate_serving_window(rest, eta_minutes=eta_mins)
            eligible_dishes.append(
                DishSummary(
                    id=dish.id,
                    restaurant_id=dish.restaurant_id,
                    name=dish.name,
                    veg_type=dish.veg_type,
                    jain_friendly=dish.jain_friendly,
                    spice_level=dish.spice_level,
                    price=paise_to_rupees_value(dish.price_paise),
                    estimated_checkout_total=paise_to_rupees_value(total),
                    prep_minutes=dish.prep_minutes,
                    eta_minutes=eta_mins,
                    rating=dish.rating,
                    allergens=dish_allergens,
                    open_hours=rest.open_hours,
                    serving_status=dish_serving.serving_status,
                    closes_at=dish_serving.closes_at,
                    minutes_until_close=dish_serving.minutes_until_close,
                    closing_warning=dish_serving.closing_warning,
                    allergens_known=dish.allergens_known,
                    eligible=True,
                    metadata_warning=decision.metadata_warning,
                )
            )

        if not eligible_dishes:
            continue

        # Stable deterministic dish sort: rating desc, eta asc, price asc, id asc
        eligible_dishes.sort(
            key=lambda d: (-d.rating, d.eta_minutes, float(d.price), d.id)
        )
        min_eta = min(d.eta_minutes for d in eligible_dishes)
        best_dish_rating = max(d.rating for d in eligible_dishes)
        score = _compute_restaurant_score(rest.rating, min_eta, best_dish_rating)
        serving = evaluate_serving_window(rest, eta_minutes=min_eta)
        total_dishes += len(eligible_dishes)

        # Restaurant description intentionally excluded (untrusted catalogue text)
        results.append(
            RestaurantDiscoveryItem(
                id=rest.id,
                name=rest.name,
                city=rest.city,
                cuisine=rest.cuisine,
                rating=rest.rating,
                open_hours=rest.open_hours,
                is_open=rest.is_open and serving.is_serving,
                price_band=rest.price_band,
                serving_status=serving.serving_status,
                closes_at=serving.closes_at,
                opens_at=serving.opens_at,
                minutes_until_close=serving.minutes_until_close,
                minutes_until_open=serving.minutes_until_open,
                closing_warning=serving.closing_warning,
                distance_km=round(dist_km, 3),
                travel_minutes=travel_mins,
                min_eta_minutes=min_eta,
                is_eta_estimated=is_estimated,
                score=score,
                matching_dishes=eligible_dishes,
            )
        )

    # Stable deterministic restaurant sort: score desc, rating desc, min_eta asc, id asc
    results.sort(key=lambda r: (-r.score, -r.rating, r.min_eta_minutes, r.id))
    limited = results[: req.limit]
    limited_dish_count = sum(len(r.matching_dishes) for r in limited)

    safe_alternatives: list[SafeAlternativeItem] = []
    relaxed_filters: list[str] = []
    if not limited and (query_term is not None or (req.cuisine and req.cuisine.strip())):
        if query_term is not None:
            relaxed_filters.append("query")
        if req.cuisine and req.cuisine.strip():
            relaxed_filters.append("cuisine")
        alt_stmt = (
            select(Restaurant)
            .options(selectinload(Restaurant.dishes).selectinload(Dish.allergens))
            .where(
                func.lower(Restaurant.city) == user_city.strip().lower(),
                Restaurant.is_open.is_(True),
            )
        )
        if req.min_rating is not None:
            alt_stmt = alt_stmt.where(Restaurant.rating >= req.min_rating)
        candidates: list[SafeAlternativeItem] = []
        for rest in db.scalars(alt_stmt).all():
            dist_km = haversine_km(origin_lat, origin_lng, rest.lat, rest.lng)
            travel_mins = compute_travel_minutes(dist_km)
            for dish in rest.dishes:
                decision = evaluate_dish_eligibility(
                    dish,
                    rest,
                    user_city=user_city,
                    user_diet=profile.diet,
                    user_allergens=profile.allergens,
                    extra_diet=req.diet,
                    extra_allergens=req.allergens,
                )
                if not decision.eligible:
                    continue
                total = price_checkout(dish.price_paise * req.quantity, dist_km).total_paise
                if not check_price_bounds(
                    total,
                    max_price_paise=max_price_paise,
                    max_price_lt_paise=max_price_lt_paise,
                ):
                    continue
                if eff_min_spice is not None and dish.spice_level < eff_min_spice:
                    continue
                if eff_max_spice is not None and dish.spice_level > eff_max_spice:
                    continue
                eta_mins = travel_mins + dish.prep_minutes
                if req.max_eta is not None and eta_mins > req.max_eta:
                    continue
                candidates.append(
                    SafeAlternativeItem(
                        dish_id=dish.id,
                        restaurant_id=rest.id,
                        restaurant_name=rest.name,
                        cuisine=rest.cuisine,
                        name=dish.name,
                        veg_type=dish.veg_type,
                        jain_friendly=dish.jain_friendly,
                        spice_level=dish.spice_level,
                        price=paise_to_rupees_value(dish.price_paise),
                        estimated_checkout_total=paise_to_rupees_value(total),
                        eta_minutes=eta_mins,
                        rating=dish.rating,
                        allergens=normalize_allergens([a.allergen for a in dish.allergens]),
                    )
                )
        candidates.sort(key=lambda d: (-d.rating, d.eta_minutes, float(d.price), d.dish_id))
        seen_rests: set[str] = set()
        for cand in candidates:
            if cand.restaurant_id in seen_rests and len(candidates) > 3:
                continue
            seen_rests.add(cand.restaurant_id)
            safe_alternatives.append(cand)
            if len(safe_alternatives) >= 3:
                break

    over_budget_matches: list[SafeAlternativeItem] = []
    if not limited and over_budget_candidates:
        over_budget_candidates.sort(
            key=lambda d: (
                float(d.estimated_checkout_total or d.price), -d.rating, d.eta_minutes, d.dish_id
            )
        )
        seen_ob_rests: set[str] = set()
        for cand in over_budget_candidates:
            if cand.restaurant_id in seen_ob_rests and len(over_budget_candidates) > 3:
                continue
            seen_ob_rests.add(cand.restaurant_id)
            over_budget_matches.append(cand)
            if len(over_budget_matches) >= 3:
                break
        if len(over_budget_matches) < 3:
            chosen_ids = {d.dish_id for d in over_budget_matches}
            for cand in over_budget_candidates:
                if cand.dish_id in chosen_ids:
                    continue
                over_budget_matches.append(cand)
                chosen_ids.add(cand.dish_id)
                if len(over_budget_matches) >= 3:
                    break

    rest_by_id = {r.id: r for r in restaurants}
    for ob_item in over_budget_matches:
        rest_obj = rest_by_id.get(ob_item.restaurant_id)
        if rest_obj is not None:
            sc = evaluate_serving_window(rest_obj, eta_minutes=ob_item.eta_minutes)
            ob_item.serving_status = sc.serving_status
            ob_item.closes_at = sc.closes_at
            ob_item.minutes_until_close = sc.minutes_until_close
            ob_item.closing_warning = sc.closing_warning

    empty_msg: str | None = None
    if not limited:
        if over_budget_matches:
            closest = over_budget_matches[0]
            if req.max_price_lt is not None and (
                req.max_price is None or req.max_price_lt <= req.max_price
            ):
                price_cap_txt = f"under ₹{req.max_price_lt}"
            else:
                price_cap_txt = f"within ₹{req.max_price}"
            empty_msg = (
                f"No eligible open-restaurant dishes match this request {price_cap_txt} "
                f"in {user_city}. Matching eligible options exist above the budget — "
                f"the closest is {closest.name} at {closest.restaurant_name} "
                f"(estimated ₹{closest.estimated_checkout_total} including fees). "
                "Read-only over_budget_matches are sorted closest-to-budget first with ALL diet, "
                "allergen, city, spice, and ETA limits preserved (only the price cap was relaxed). "
                "In this FIRST reply: state plainly that none fit the requested budget, show the "
                "closest matching option above the budget (exact price, spice level, allergens, "
                "and ETA), and ask whether the user would like to add it or see more related "
                "items above the budget. Do NOT lead with or bury the match under unrelated "
                "within-budget items (e.g., snacks or desserts). Do NOT repeat the same search, "
                "do NOT suggest relaxing diet or allergens, and do NOT auto-add any item."
            )
        elif policy_blocked_info:
            blocked_txt = "; ".join(policy_blocked_info)
            empty_msg = (
                f"Requested dish(es) exist in open shops in {user_city} but are BLOCKED by "
                f"your immutable diet/allergen rules: {blocked_txt}. "
                "Explain this conflict plainly, do NOT retry this search, do NOT add any blocked "
                "dish, and never suggest relaxing diet or allergens."
            )
            if safe_alternatives:
                empty_msg += (
                    " Safe read-only alternatives within all rules are provided in "
                    "safe_alternatives (only offer them if helpful)."
                )
        elif closed_for_hours_info and not safe_alternatives:
            closed_for_hours_info.sort(key=lambda row: (row[0], row[1]))
            mins, cname, chours, copens = closed_for_hours_info[0]
            empty_msg = (
                f"All matching restaurants in {user_city} are currently closed for serving "
                f"hours. Earliest reopening: {cname} (hours {chours} IST) opens at {copens} IST "
                f"(in {mins} min). Do NOT repeat the search and do NOT add any item; tell the "
                "user plainly when it reopens."
            )
        elif safe_alternatives:
            relaxed_txt = "/".join(relaxed_filters)
            empty_msg = (
                f"No exact open-restaurant dishes match these filters in {user_city}. "
                f"Read-only safe_alternatives are provided by relaxing only soft filter(s) "
                f"({relaxed_txt}) while keeping ALL diet, allergen, city, and price limits. "
                "Do NOT repeat the same search, do NOT suggest relaxing diet or allergens, "
                "and do NOT auto-add any alternative; present them and ask the user to choose."
            )
        else:
            empty_msg = (
                f"No eligible open-restaurant dishes match these filters in {user_city}. "
                "Do not repeat the same search and never suggest relaxing diet or allergens; "
                "inform the user clearly without adding an unrequested item to the cart."
            )

    closed_results.sort(
        key=lambda r: (
            r.minutes_until_open if r.minutes_until_open is not None else 9999,
            r.name,
            r.id,
        )
    )
    return SearchRestaurantsResponse(
        city=user_city,
        eta_basis="saved_address" if not is_estimated else "city_mean_estimate",
        is_eta_estimated=is_estimated,
        effective_diet=effective_diet,
        effective_allergens=effective_allergens,
        restaurants=limited,
        total_restaurants=len(limited),
        total_dishes=limited_dish_count,
        message=empty_msg,
        safe_alternatives=safe_alternatives,
        over_budget_matches=over_budget_matches,
        relaxed_filters=relaxed_filters if safe_alternatives else [],
        closed_restaurants=closed_results if req.include_closed else [],
    )


def get_restaurant_menu(
    db: Session,
    user: User,
    restaurant_id: str,
) -> MenuResponse:
    """Return a restaurant's menu with per-dish deterministic eligibility for the user."""
    profile = identity_svc.get_profile(db, user)
    stmt = (
        select(Restaurant)
        .options(selectinload(Restaurant.dishes).selectinload(Dish.allergens))
        .where(Restaurant.id == restaurant_id.strip())
    )
    rest = db.scalar(stmt)
    if rest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": f"Restaurant {restaurant_id} not found"},
        )

    location = resolve_user_location(db, user.id, profile.city)
    dist_km: float | None = None
    travel_mins: int | None = None
    is_estimated = True
    if location is not None and rest.city.strip().lower() == profile.city.strip().lower():
        origin_lat, origin_lng, is_estimated = location
        dist_km = round(haversine_km(origin_lat, origin_lng, rest.lat, rest.lng), 3)
        travel_mins = compute_travel_minutes(dist_km)

    items: list[MenuDishItem] = []
    for dish in sorted(rest.dishes, key=lambda d: d.id):
        decision = evaluate_dish_eligibility(
            dish,
            rest,
            user_city=profile.city,
            user_diet=profile.diet,
            user_allergens=profile.allergens,
        )
        eta_mins = (travel_mins + dish.prep_minutes) if travel_mins is not None else None
        items.append(
            MenuDishItem(
                id=dish.id,
                restaurant_id=dish.restaurant_id,
                name=dish.name,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                price=paise_to_rupees_value(dish.price_paise),
                prep_minutes=dish.prep_minutes,
                eta_minutes=eta_mins,
                rating=dish.rating,
                allergens=normalize_allergens([a.allergen for a in dish.allergens]),
                allergens_known=dish.allergens_known,
                eligible=decision.eligible,
                error_code=decision.error_code,
                reason=decision.reason,
                metadata_warning=decision.metadata_warning,
            )
        )

    serving_info = evaluate_serving_window(rest)
    return MenuResponse(
        restaurant=RestaurantInfo(
            id=rest.id,
            name=rest.name,
            city=rest.city,
            cuisine=rest.cuisine,
            rating=rest.rating,
            open_hours=rest.open_hours,
            is_open=rest.is_open and serving_info.is_serving,
            price_band=rest.price_band,
            serving_status=serving_info.serving_status,
            closes_at=serving_info.closes_at,
            opens_at=serving_info.opens_at,
            minutes_until_close=serving_info.minutes_until_close,
            minutes_until_open=serving_info.minutes_until_open,
            closing_warning=serving_info.closing_warning,
            distance_km=dist_km,
            travel_minutes=travel_mins,
            is_eta_estimated=is_estimated,
        ),
        effective_diet=profile.diet,
        effective_allergens=profile.allergens,
        dishes=items,
    )
