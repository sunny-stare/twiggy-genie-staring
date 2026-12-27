"""Owner-scoped REST endpoints for G2 memory, favorites, and complete meal combos."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.auth import current_user_session
from app.core.database import get_db
from app.models.identity import User, UserSession
from app.services import favorites as fav_svc
from app.services import preferences as pref_svc

router = APIRouter(prefix="/api", tags=["recommendations"])


@router.get("/recommendations", response_model=pref_svc.RecommendationsResponse)
def list_recommendations(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    time_bucket: Annotated[pref_svc.TimeBucket | None, Query()] = None,
    include_weather: Annotated[bool, Query()] = True,
    limit: Annotated[int, Query(ge=1, le=6)] = 3,
    db: Session = Depends(get_db),  # noqa: B008
) -> pref_svc.RecommendationsResponse:
    user, _ = us
    return pref_svc.get_recommendations(
        db,
        user,
        time_bucket=time_bucket,
        include_weather=include_weather,
        limit=limit,
    )


@router.get("/recommendations/combo", response_model=fav_svc.MealComboResponse)
def get_meal_combos(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    max_budget: Annotated[int | None, Query(ge=0, le=10_000_000)] = None,
    spicy: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=5)] = 3,
    db: Session = Depends(get_db),  # noqa: B008
) -> fav_svc.MealComboResponse:
    user, _ = us
    return fav_svc.build_meal_combos(db, user, max_budget=max_budget, spicy=spicy, limit=limit)


@router.get("/favorites", response_model=list[fav_svc.FavoriteDishView])
def list_favorites(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> list[fav_svc.FavoriteDishView]:
    user, _ = us
    return fav_svc.list_favorites(db, user)


@router.post("/favorites/{dish_id}", response_model=list[fav_svc.FavoriteDishView])
def add_favorite(
    dish_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> list[fav_svc.FavoriteDishView]:
    user, _ = us
    return fav_svc.add_favorite(db, user, dish_id)


@router.delete("/favorites/{dish_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_favorite(
    dish_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> None:
    user, _ = us
    fav_svc.remove_favorite(db, user, dish_id)
