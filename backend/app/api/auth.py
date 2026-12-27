"""M1.1 REST routes: signup, login, logout, eval token, owner-scoped profile."""

from __future__ import annotations

from collections import deque
from threading import Lock
from time import monotonic
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.rate_limit import SlidingWindowRateLimiter
from app.models.identity import User, UserSession
from app.schemas.identity import (
    AuthConfigResponse,
    AuthResponse,
    CreateAddressRequest,
    EvalTokenRequest,
    EvalTokenResponse,
    GoogleAuthRequest,
    LoginRequest,
    ProfileResponse,
    ProfileUpdateRequest,
    SavedAddressResponse,
    SignupRequest,
)
from app.services import identity as identity_svc

router = APIRouter(prefix="/api", tags=["identity"])
_eval_requests: deque[float] = deque()
_eval_requests_lock = Lock()


_login_limiter = SlidingWindowRateLimiter(settings.login_rate_limit_per_min)
_signup_limiter = SlidingWindowRateLimiter(settings.signup_rate_limit_per_min)


def _limit_auth(request: Request, limiter: SlidingWindowRateLimiter) -> None:
    allowed, retry = limiter.check(request.client.host if request.client else "unknown")
    if not allowed:
        raise HTTPException(429, "Too many attempts", headers={"Retry-After": str(retry)})


def current_user_session(
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),  # noqa: B008
) -> tuple[User, UserSession]:
    return identity_svc.resolve_session_user(db, authorization)


@router.post("/auth/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def signup(request: Request, req: SignupRequest, db: Session = Depends(get_db)) -> AuthResponse:  # noqa: B008
    _limit_auth(request, _signup_limiter)
    user, token = identity_svc.signup_user(db, req)
    return AuthResponse(token=token, user_id=user.id)


@router.post("/auth/login", response_model=AuthResponse)
def login(request: Request, req: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:  # noqa: B008
    _limit_auth(request, _login_limiter)
    user, token = identity_svc.login_user(db, req.email, req.password)
    return AuthResponse(token=token, user_id=user.id)


@router.get("/auth/config", response_model=AuthConfigResponse)
def auth_config() -> AuthConfigResponse:
    client_id = settings.google_client_id.strip()
    return AuthConfigResponse(
        google_enabled=bool(client_id),
        google_client_id=client_id or None,
    )


@router.post("/auth/google", response_model=AuthResponse)
def google_auth(
    request: Request, req: GoogleAuthRequest, db: Session = Depends(get_db)  # noqa: B008
) -> AuthResponse:
    _limit_auth(request, _login_limiter)
    user, token, onboarding_required = identity_svc.google_login_or_signup(db, req.credential)
    return AuthResponse(
        token=token,
        user_id=user.id,
        onboarding_required=onboarding_required,
        google_linked=True,
    )


@router.post("/auth/google/link", response_model=ProfileResponse)
def google_link(
    req: GoogleAuthRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> ProfileResponse:
    user, _ = us
    return identity_svc.link_google_account(db, user, req.credential)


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
    if settings.production:
        raise HTTPException(404, "Not found")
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


@router.get("/addresses", response_model=list[SavedAddressResponse])
def list_addresses(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> list[SavedAddressResponse]:
    user, _ = us
    return identity_svc.list_addresses(db, user, city_only=True)


@router.post("/addresses", response_model=SavedAddressResponse, status_code=status.HTTP_201_CREATED)
def create_address(
    req: CreateAddressRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> SavedAddressResponse:
    user, _ = us
    return identity_svc.add_address(db, user, req)


@router.post("/addresses/{address_id}/default", response_model=SavedAddressResponse)
def set_default_address(
    address_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> SavedAddressResponse:
    user, _ = us
    return identity_svc.select_default_address(db, user, address_id)


@router.delete("/addresses/{address_id}", response_model=list[SavedAddressResponse])
def remove_address(
    address_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> list[SavedAddressResponse]:
    user, _ = us
    return identity_svc.delete_address(db, user, address_id)
