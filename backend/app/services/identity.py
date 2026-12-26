"""M1.1 identity service: user creation, login, revocation, eval users, profile management."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import jwt
from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.models.identity import User, UserAddress, UserAllergen, UserProfile, UserSession
from app.schemas.identity import (
    EvalTokenRequest,
    ProfileResponse,
    ProfileUpdateRequest,
    SignupRequest,
    normalize_allergens,
)
from app.services import stream_signals
from app.services.weather import CITY_COORDS


def _issue_session(db: Session, user: User, scope: str, minutes: int) -> str:
    jti = uuid.uuid4().hex
    token, token_id, expires_at = create_access_token(
        subject=user.id,
        extra={"scope": scope},
        minutes=minutes,
        jti=jti,
    )
    session = UserSession(
        id=token_id,
        user_id=user.id,
        token_hash=hash_token(token),
        scope=scope,
        expires_at=expires_at,
    )
    db.add(session)
    db.commit()
    return token


def _rupees_to_paise(rupees: int | None) -> int | None:
    if rupees is None:
        return None
    return rupees * 100


def _paise_to_rupees(paise: int | None) -> int | None:
    if paise is None:
        return None
    return paise // 100


def _upsert_default_address(
    db: Session, user_id: str, city: str, address_line: str | None
) -> None:
    cleaned = (address_line or "").strip()
    existing = db.scalar(
        select(UserAddress).where(
            UserAddress.user_id == user_id,
            UserAddress.is_default.is_(True),
        )
    )
    if not cleaned:
        if existing is not None:
            db.delete(existing)
        return
    lat, lng = CITY_COORDS.get(city.strip().lower(), (12.9716, 77.5946))
    if existing is not None:
        existing.address_line = cleaned
        existing.city = city.strip()
        existing.lat = lat
        existing.lng = lng
        return
    db.add(
        UserAddress(
            id=f"addr-{uuid.uuid4().hex[:16]}",
            user_id=user_id,
            label="Home",
            address_line=cleaned,
            city=city.strip(),
            lat=lat,
            lng=lng,
            is_default=True,
        )
    )


def _get_default_address_line(db: Session, user_id: str) -> str | None:
    addr = db.scalar(
        select(UserAddress).where(
            UserAddress.user_id == user_id,
            UserAddress.is_default.is_(True),
        )
    )
    if addr is None:
        return None
    if addr.address_line:
        return addr.address_line
    return addr.label


def signup_user(db: Session, req: SignupRequest) -> tuple[User, str]:
    email = req.email.strip().lower()
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "EMAIL_EXISTS", "message": "Email already registered"},
        )
    user = User(
        id=f"usr-{uuid.uuid4().hex}",
        email=email,
        password_hash=hash_password(req.password),
        is_eval=False,
    )
    db.add(user)
    db.add(
        UserProfile(
            user_id=user.id,
            display_name=req.display_name.strip(),
            diet=req.diet,
            city=req.city.strip(),
            budget_paise=_rupees_to_paise(req.budget),
            version=1,
        )
    )
    for allergen in normalize_allergens(req.allergens):
        db.add(UserAllergen(user_id=user.id, allergen=allergen))
    if req.delivery_address and req.delivery_address.strip():
        _upsert_default_address(db, user.id, req.city.strip(), req.delivery_address)
    db.flush()
    token = _issue_session(db, user, scope="browser", minutes=settings.access_token_expire_minutes)
    return user, token


def login_user(db: Session, email: str, password: str) -> tuple[User, str]:
    normalized = email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized, User.is_eval.is_(False)))
    if user is None or not verify_password(password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Invalid email or password"},
        )
    token = _issue_session(db, user, scope="browser", minutes=settings.access_token_expire_minutes)
    return user, token


def create_eval_user_token(db: Session, req: EvalTokenRequest) -> str:
    """Create a fresh isolated eval user on every call and return a DB-backed bearer token."""
    uid = f"eval-{uuid.uuid4().hex}"
    user = User(
        id=uid,
        email=f"{uid}@eval.local",
        password_hash=hash_password(uuid.uuid4().hex),
        is_eval=True,
    )
    db.add(user)
    db.add(
        UserProfile(
            user_id=user.id,
            display_name="Eval User",
            diet=req.diet,
            city=req.city.strip(),
            budget_paise=_rupees_to_paise(req.budget),
            version=1,
        )
    )
    for allergen in normalize_allergens(req.allergens):
        db.add(UserAllergen(user_id=user.id, allergen=allergen))
    db.flush()
    return _issue_session(db, user, scope="eval", minutes=settings.eval_token_expire_minutes)


def resolve_session_user(db: Session, authorization: str | None) -> tuple[User, UserSession]:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Missing Bearer token"},
        )
    raw = authorization.removeprefix("Bearer ").strip()
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Empty Bearer token"},
        )
    try:
        claims = decode_access_token(raw)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Invalid or expired token"},
        ) from exc

    token_hash = hash_token(raw)
    session = db.scalar(
        select(UserSession).where(
            UserSession.token_hash == token_hash,
            UserSession.user_id == str(claims.get("sub", "")),
        )
    )
    if session is None or session.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Session revoked or not found"},
        )
    now = datetime.now(UTC)
    exp = session.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=UTC)
    if exp <= now:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Session expired"},
        )
    user = db.get(User, session.user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "User not found"},
        )
    return user, session


def revoke_session(db: Session, session: UserSession) -> None:
    session_id = session.id
    session.revoked_at = datetime.now(UTC)
    db.commit()
    stream_signals.notify_session_revoked(session_id)


def get_profile(db: Session, user: User) -> ProfileResponse:
    profile = db.get(UserProfile, user.id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Profile not found"},
        )
    allergens = list(
        db.scalars(
            select(UserAllergen.allergen)
            .where(UserAllergen.user_id == user.id)
            .order_by(UserAllergen.allergen)
        )
    )
    return ProfileResponse(
        user_id=user.id,
        email=user.email,
        display_name=profile.display_name,
        diet=profile.diet,  # type: ignore[arg-type]
        allergens=allergens,
        city=profile.city,
        budget=_paise_to_rupees(profile.budget_paise),
        delivery_address=_get_default_address_line(db, user.id),
        version=profile.version,
    )


def update_profile(db: Session, user: User, req: ProfileUpdateRequest) -> ProfileResponse:
    profile = db.get(UserProfile, user.id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Profile not found"},
        )
    if req.expected_version is not None and profile.version != req.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "STALE_PROFILE_VERSION",
                "message": "Profile version mismatch",
                "current_version": profile.version,
            },
        )
    if req.display_name is not None:
        profile.display_name = req.display_name.strip()
    if req.diet is not None:
        profile.diet = req.diet
    if req.city is not None:
        profile.city = req.city.strip()
    if "budget" in req.model_fields_set:
        profile.budget_paise = _rupees_to_paise(req.budget)
    if req.allergens is not None:
        db.execute(delete(UserAllergen).where(UserAllergen.user_id == user.id))
        for allergen in normalize_allergens(req.allergens):
            db.add(UserAllergen(user_id=user.id, allergen=allergen))
    if "delivery_address" in req.model_fields_set:
        _upsert_default_address(db, user.id, profile.city, req.delivery_address)
    elif req.city is not None:
        existing_addr = db.scalar(
            select(UserAddress).where(
                UserAddress.user_id == user.id,
                UserAddress.is_default.is_(True),
            )
        )
        if existing_addr is not None and existing_addr.city.lower() != profile.city.lower():
            lat, lng = CITY_COORDS.get(profile.city.strip().lower(), (12.9716, 77.5946))
            existing_addr.city = profile.city
            existing_addr.lat = lat
            existing_addr.lng = lng
    profile.version += 1
    db.commit()
    return get_profile(db, user)
