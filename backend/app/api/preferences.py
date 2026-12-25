"""Owner-scoped REST endpoint for G2 preference memory and time-of-day safe picks."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.auth import current_user_session
from app.core.database import get_db
from app.models.identity import User, UserSession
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
