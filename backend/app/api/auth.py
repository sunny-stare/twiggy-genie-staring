"""M1.1 REST routes: signup, login, logout, eval token, owner-scoped profile."""

from __future__ import annotations

from collections import deque
from threading import Lock
from time import monotonic
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.models.identity import User, UserSession
from app.schemas.identity import (
    AuthResponse,
    EvalTokenRequest,
    EvalTokenResponse,
    LoginRequest,
    ProfileResponse,
    ProfileUpdateRequest,
    SignupRequest,
)
from app.services import identity as identity_svc

router = APIRouter(prefix="/api", tags=["identity"])
_eval_requests: deque[float] = deque()
_eval_requests_lock = Lock()


def current_user_session(
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),  # noqa: B008
) -> tuple[User, UserSession]:
    return identity_svc.resolve_session_user(db, authorization)


@router.post("/auth/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def signup(req: SignupRequest, db: Session = Depends(get_db)) -> AuthResponse:  # noqa: B008
    user, token = identity_svc.signup_user(db, req)
    return AuthResponse(token=token, user_id=user.id)


@router.post("/auth/login", response_model=AuthResponse)
def login(req: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:  # noqa: B008
    user, token = identity_svc.login_user(db, req.email, req.password)
    return AuthResponse(token=token, user_id=user.id)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> None:
    _, session = us
    identity_svc.revoke_session(db, session)


@router.post("/eval/token", response_model=EvalTokenResponse)
def eval_token(
    req: EvalTokenRequest,
    db: Session = Depends(get_db),  # noqa: B008
) -> EvalTokenResponse:
    # Shared issuance budget for the single-worker Day 1 deployment.
    with _eval_requests_lock:
        now = monotonic()
        while _eval_requests and _eval_requests[0] <= now - 60:
            _eval_requests.popleft()
        if len(_eval_requests) >= settings.eval_token_rate_limit_per_min:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Evaluation token issuance limit reached",
                headers={"Retry-After": "60"},
            )
        _eval_requests.append(now)
    return EvalTokenResponse(token=identity_svc.create_eval_user_token(db, req))


@router.get("/profile", response_model=ProfileResponse)
def read_profile(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> ProfileResponse:
    user, _ = us
    return identity_svc.get_profile(db, user)


@router.put("/profile", response_model=ProfileResponse)
def write_profile(
    req: ProfileUpdateRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> ProfileResponse:
    user, _ = us
    return identity_svc.update_profile(db, user, req)
