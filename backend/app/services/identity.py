"""M1.1 identity service: user creation, login, revocation, eval users, profile management."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import jwt
from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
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
    CreateAddressRequest,
    EvalTokenRequest,
    ProfileResponse,
    ProfileUpdateRequest,
    SavedAddressResponse,
    SignupRequest,
    normalize_allergens,
    normalize_email,
)
from app.services import google_auth, stream_signals
from app.services.weather import CITY_COORDS

GOOGLE_ONLY_PASSWORD_SENTINEL = "!google-only!"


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


def _lock_profile(db: Session, user_id: str) -> UserProfile | None:
    stmt = select(UserProfile).where(UserProfile.user_id == user_id)
    if db.get_bind().dialect.name != "sqlite":
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def _get_default_address(db: Session, user_id: str, city: str) -> UserAddress | None:
    return db.scalar(
        select(UserAddress).where(
            UserAddress.user_id == user_id,
            UserAddress.is_default.is_(True),
            func.lower(UserAddress.city) == city.strip().lower(),
        )
    )


def _get_default_address_line(db: Session, user_id: str, city: str) -> str | None:
    addr = _get_default_address(db, user_id, city)
    if addr is None:
        return None
    return addr.address_line or addr.label


def list_addresses(
    db: Session, user: User, *, city_only: bool = True
) -> list[SavedAddressResponse]:
    profile = db.get(UserProfile, user.id)
    stmt = select(UserAddress).where(UserAddress.user_id == user.id)
    if city_only and profile is not None:
        stmt = stmt.where(func.lower(UserAddress.city) == profile.city.strip().lower())
    rows = list(db.scalars(stmt.order_by(UserAddress.is_default.desc(), UserAddress.label)).all())
    return [
        SavedAddressResponse(
            id=r.id,
            label=r.label,
            address_line=r.address_line,
            city=r.city,
            is_default=r.is_default,
        )
        for r in rows
    ]


def _bump_profile_version(db: Session, user_id: str) -> None:
    profile = db.get(UserProfile, user_id)
    if profile is not None:
        profile.version += 1


def add_address(
    db: Session, user: User, req: CreateAddressRequest
) -> SavedAddressResponse:
    profile = _lock_profile(db, user.id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Profile not found"},
        )
    label = req.label.strip()
    line = req.address_line.strip()
    if not label or not line:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "VALIDATION_ERROR", "message": "Label and address line are required"},
        )
    city = profile.city.strip()
    existing_same_city = list(
        db.scalars(
            select(UserAddress).where(
                UserAddress.user_id == user.id,
                func.lower(UserAddress.city) == city.lower(),
            )
        ).all()
    )
    make_default = req.set_default or not any(a.is_default for a in existing_same_city)
    if make_default:
        for a in existing_same_city:
            a.is_default = False
    lat, lng = CITY_COORDS.get(city.lower(), (12.9716, 77.5946))
    addr = UserAddress(
        id=f"addr-{uuid.uuid4().hex[:16]}",
        user_id=user.id,
        label=label,
        address_line=line,
        city=city,
        lat=lat,
        lng=lng,
        is_default=make_default,
    )
    db.add(addr)
    if make_default:
        _bump_profile_version(db, user.id)
    db.commit()
    db.refresh(addr)
    return SavedAddressResponse(
        id=addr.id,
        label=addr.label,
        address_line=addr.address_line,
        city=addr.city,
        is_default=addr.is_default,
    )


def select_default_address(db: Session, user: User, address_id: str) -> SavedAddressResponse:
    profile = _lock_profile(db, user.id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Profile not found"},
        )
    target = db.get(UserAddress, address_id.strip())
    if target is None or target.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": f"Address '{address_id}' not found"},
        )
    if target.city.strip().lower() != profile.city.strip().lower():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CITY_MISMATCH",
                "message": (
                    f"Address '{target.label}' is in {target.city}, "
                    f"outside profile city {profile.city}"
                ),
            },
        )
    for row in db.scalars(
        select(UserAddress).where(
            UserAddress.user_id == user.id,
            func.lower(UserAddress.city) == profile.city.strip().lower(),
        )
    ).all():
        row.is_default = row.id == target.id
    _bump_profile_version(db, user.id)
    db.commit()
    db.refresh(target)
    return SavedAddressResponse(
        id=target.id,
        label=target.label,
        address_line=target.address_line,
        city=target.city,
        is_default=target.is_default,
    )


def delete_address(db: Session, user: User, address_id: str) -> list[SavedAddressResponse]:
    profile = _lock_profile(db, user.id)
    target = db.get(UserAddress, address_id.strip())
    if target is None or target.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": f"Address '{address_id}' not found"},
        )
    was_default = target.is_default
    city = target.city
    db.delete(target)
    db.flush()
    if was_default:
        target_city = (profile.city if profile is not None else city).strip().lower()
        replacement = db.scalar(
            select(UserAddress).where(
                UserAddress.user_id == user.id,
                func.lower(UserAddress.city) == target_city,
            )
        )
        if replacement is not None:
            replacement.is_default = True
        _bump_profile_version(db, user.id)
    db.commit()
    return list_addresses(db, user, city_only=True)


def signup_user(db: Session, req: SignupRequest) -> tuple[User, str]:
    email = normalize_email(req.email)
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
    try:
        db.flush()
        token = _issue_session(
            db, user, scope="browser", minutes=settings.access_token_expire_minutes
        )
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "EMAIL_EXISTS", "message": "Email already registered"},
        ) from exc
    return user, token


def login_user(db: Session, email: str, password: str) -> tuple[User, str]:
    try:
        normalized = normalize_email(email)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Invalid email or password"},
        ) from exc
    user = db.scalar(select(User).where(User.email == normalized, User.is_eval.is_(False)))
    if user is None or not verify_password(password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Invalid email or password"},
        )
    token = _issue_session(db, user, scope="browser", minutes=settings.access_token_expire_minutes)
    return user, token


def ensure_onboarding_complete(db: Session, user: User) -> None:
    profile = db.get(UserProfile, user.id)
    if profile is not None and not profile.onboarding_completed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "ONBOARDING_REQUIRED",
                "message": "Complete your diet, allergens, city, and budget setup before ordering.",
            },
        )


def google_login_or_signup(db: Session, credential: str) -> tuple[User, str, bool]:
    g = google_auth.verify_google_id_token(credential)
    user = db.scalar(select(User).where(User.google_sub == g.sub, User.is_eval.is_(False)))
    if user is not None:
        profile = db.get(UserProfile, user.id)
        onboarding_required = profile is not None and not profile.onboarding_completed
        token = _issue_session(
            db, user, scope="browser", minutes=settings.access_token_expire_minutes
        )
        return user, token, onboarding_required

    existing_by_email = db.scalar(
        select(User).where(User.email == g.email, User.is_eval.is_(False))
    )
    if existing_by_email is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "GOOGLE_LINK_REQUIRED",
                "message": (
                    "An account with this email already exists. Sign in with your password "
                    "to link Google and keep your cart, profile, and order history."
                ),
                "email": g.email,
            },
        )

    user = User(
        id=f"usr-{uuid.uuid4().hex}",
        email=g.email,
        google_sub=g.sub,
        password_hash=GOOGLE_ONLY_PASSWORD_SENTINEL,
        is_eval=False,
    )
    db.add(user)
    db.add(
        UserProfile(
            user_id=user.id,
            display_name=g.name[:120],
            diet="veg",
            city="Bengaluru",
            budget_paise=_rupees_to_paise(500),
            onboarding_completed=False,
            version=1,
        )
    )
    try:
        db.flush()
        token = _issue_session(
            db, user, scope="browser", minutes=settings.access_token_expire_minutes
        )
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "GOOGLE_LINK_REQUIRED",
                "message": "An account with this email already exists. Sign in to link Google.",
                "email": g.email,
            },
        ) from exc
    return user, token, True


def link_google_account(db: Session, user: User, credential: str) -> ProfileResponse:
    if user.is_eval:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "EVAL_USER_FORBIDDEN", "message": "Demo accounts cannot link Google."},
        )
    g = google_auth.verify_google_id_token(credential)
    if g.email != user.email.strip().lower():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "EMAIL_MISMATCH",
                "message": "Google account email must match your signed-in account email.",
            },
        )
    if user.google_sub is not None and user.google_sub != g.sub:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "GOOGLE_ALREADY_LINKED",
                "message": "A different Google account is already linked to this profile.",
            },
        )
    other = db.scalar(select(User).where(User.google_sub == g.sub, User.id != user.id))
    if other is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "GOOGLE_SUB_IN_USE",
                "message": "This Google account is already linked to another Twiggy account.",
            },
        )
    if user.google_sub != g.sub:
        user.google_sub = g.sub
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "GOOGLE_SUB_IN_USE",
                    "message": "This Google account is already linked to another Twiggy account.",
                },
            ) from exc
    return get_profile(db, user)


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
    default_addr = _get_default_address(db, user.id, profile.city)
    return ProfileResponse(
        user_id=user.id,
        email=user.email,
        display_name=profile.display_name,
        diet=profile.diet,  # type: ignore[arg-type]
        allergens=allergens,
        city=profile.city,
        budget=_paise_to_rupees(profile.budget_paise),
        delivery_address=(
            (default_addr.address_line or default_addr.label) if default_addr is not None else None
        ),
        delivery_address_label=default_addr.label if default_addr is not None else None,
        delivery_address_id=default_addr.id if default_addr is not None else None,
        onboarding_required=not profile.onboarding_completed,
        google_linked=user.google_sub is not None,
        version=profile.version,
    )


def update_profile(db: Session, user: User, req: ProfileUpdateRequest) -> ProfileResponse:
    profile = _lock_profile(db, user.id)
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
    if req.complete_onboarding:
        profile.onboarding_completed = True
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
