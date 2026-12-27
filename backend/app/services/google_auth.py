"""Server-side Google Identity Services ID token verification via Google JWKS."""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from fastapi import HTTPException, status

from app.core.config import settings
from app.schemas.identity import normalize_email

GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")
_DEFAULT_CACHE_TTL = 3600.0
_MIN_REFRESH_COOLDOWN = 15.0
_MAX_AGE_RE = re.compile(r"max-age=(\d+)")


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str
    email: str
    name: str


_cache_lock = threading.Lock()
_cached_keys: dict[str, dict[str, Any]] = {}
_cache_expires_at = 0.0
_last_fetch_at = 0.0


def reset_jwks_cache() -> None:
    """Clear cached Google signing keys (used by tests)."""
    global _cached_keys, _cache_expires_at, _last_fetch_at
    with _cache_lock:
        _cached_keys = {}
        _cache_expires_at = 0.0
        _last_fetch_at = 0.0


def _fetch_jwks() -> tuple[dict[str, dict[str, Any]], float]:
    resp = httpx.get(GOOGLE_CERTS_URL, timeout=5.0)
    resp.raise_for_status()
    payload = resp.json()
    keys_list = payload.get("keys", [])
    by_kid: dict[str, dict[str, Any]] = {}
    for jwk in keys_list:
        kid = jwk.get("kid")
        if isinstance(kid, str) and kid:
            by_kid[kid] = jwk
    ttl = _DEFAULT_CACHE_TTL
    match = _MAX_AGE_RE.search(resp.headers.get("Cache-Control", ""))
    if match:
        ttl = max(60.0, min(float(match.group(1)), 86400.0))
    return by_kid, ttl


def _get_signing_key(kid: str) -> Any:
    global _cached_keys, _cache_expires_at, _last_fetch_at
    now = time.monotonic()
    with _cache_lock:
        if kid in _cached_keys and now < _cache_expires_at:
            return jwt.algorithms.RSAAlgorithm.from_jwk(_cached_keys[kid])
        if (
            _cached_keys
            and (now - _last_fetch_at) < _MIN_REFRESH_COOLDOWN
            and kid not in _cached_keys
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "INVALID_GOOGLE_TOKEN", "message": "Invalid Google token"},
            )
    try:
        keys, ttl = _fetch_jwks()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "GOOGLE_CERTS_UNAVAILABLE",
                "message": "Could not reach Google sign-in verification service.",
            },
        ) from exc
    with _cache_lock:
        _cached_keys = keys
        _last_fetch_at = time.monotonic()
        _cache_expires_at = _last_fetch_at + ttl
        jwk = _cached_keys.get(kid)
    if jwk is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_GOOGLE_TOKEN", "message": "Invalid Google token"},
        )
    return jwt.algorithms.RSAAlgorithm.from_jwk(jwk)


def verify_google_id_token(credential: str) -> GoogleIdentity:
    client_id = settings.google_client_id.strip()
    if not client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "GOOGLE_AUTH_DISABLED",
                "message": "Google sign-in is not configured on this server.",
            },
        )
    token = credential.strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_GOOGLE_TOKEN", "message": "Missing Google token"},
        )
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_GOOGLE_TOKEN", "message": "Invalid Google token"},
        ) from exc
    kid = header.get("kid")
    if header.get("alg") != "RS256" or not isinstance(kid, str) or not kid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_GOOGLE_TOKEN", "message": "Invalid Google token"},
        )
    key = _get_signing_key(kid)
    try:
        claims = jwt.decode(
            token,
            key=key,
            algorithms=["RS256"],
            audience=client_id,
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_GOOGLE_TOKEN", "message": "Invalid or expired Google token"},
        ) from exc

    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_GOOGLE_TOKEN", "message": "Invalid Google token issuer"},
        )
    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub.strip() or len(sub.strip()) > 255:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_GOOGLE_TOKEN", "message": "Invalid Google account identifier"},
        )
    if claims.get("email_verified") is not True:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "GOOGLE_EMAIL_UNVERIFIED",
                "message": "Your Google email address must be verified before signing in.",
            },
        )
    raw_email = claims.get("email")
    if not isinstance(raw_email, str):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_GOOGLE_TOKEN", "message": "Google token missing email"},
        )
    try:
        email = normalize_email(raw_email)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_GOOGLE_TOKEN", "message": "Invalid Google email"},
        ) from exc
    raw_name = claims.get("name")
    name = raw_name.strip()[:120] if isinstance(raw_name, str) else ""
    return GoogleIdentity(sub=sub.strip(), email=email, name=name)
