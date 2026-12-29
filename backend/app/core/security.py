"""Security utilities: Argon2id password hashing, JWT creation, and session token hashing."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.config import settings

ALGORITHM = "HS256"
_ph = PasswordHasher()


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_access_token(
    subject: str,
    extra: dict[str, Any] | None = None,
    minutes: int | None = None,
    jti: str | None = None,
) -> tuple[str, str, datetime]:
    now = datetime.now(UTC)
    expire = now + timedelta(minutes=minutes or settings.access_token_expire_minutes)
    token_id = jti or uuid.uuid4().hex
    payload: dict[str, Any] = {
        "sub": subject,
        "jti": token_id,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    if extra:
        payload.update(extra)
    encoded = jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)
    return encoded, token_id, expire


def decode_access_token(token: str, *, verify_audience: bool = True) -> dict[str, Any]:
    return jwt.decode(
        token, settings.secret_key, algorithms=[ALGORITHM], options={"verify_aud": verify_audience}
    )
