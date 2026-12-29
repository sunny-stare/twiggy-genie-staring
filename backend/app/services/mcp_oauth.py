"""MCP SDK OAuth provider backed by Twiggy Genie's users and database."""

from __future__ import annotations

import hmac
import re
import secrets
from time import time
from urllib.parse import urlsplit

import jwt
from fastapi import HTTPException
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import decode_access_token, hash_token
from app.models.identity import UserSession
from app.models.oauth import OAuthClient, OAuthGrant
from app.services.identity import resolve_session_user, revoke_session, stage_session

SCOPE = "mcp"
CONSENT_TTL = 600
CONSENT_PATH = "/api/oauth/consent"
PKCE_CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}")
PKCE_VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")


class RotatingRefreshToken(RefreshToken):
    family: str


def resource_url() -> str:
    return settings.mcp_oauth_issuer + settings.mcp_path


def _client_secret(client_id: str) -> str:
    # Derive a distinct secret per client so no reusable secret is stored with its registration.
    return hmac.digest(
        settings.secret_key.encode(), f"mcp-oauth-client:{client_id}".encode(), "sha256"
    ).hex()


class OAuthProvider(
    OAuthAuthorizationServerProvider[AuthorizationCode, RotatingRefreshToken, AccessToken]
):
    def __init__(self, db: Session) -> None:
        self.db = db
        self.consent_ticket: str | None = None

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        if len(client_id) > 64:
            return None
        row = self.db.get(OAuthClient, client_id)
        if row is None:
            return None
        client = OAuthClientInformationFull.model_validate(row.registration)
        if client.token_endpoint_auth_method != "none":
            client.client_secret = _client_secret(client_id)
        return client

    async def register_client(self, client: OAuthClientInformationFull) -> None:
        if client.client_id is None or not client.redirect_uris:
            raise RegistrationError("invalid_client_metadata", "A redirect URI is required")
        for redirect in client.redirect_uris:
            uri = urlsplit(str(redirect))
            loopback = uri.scheme == "http" and uri.hostname in {"127.0.0.1", "::1", "localhost"}
            if (
                (uri.scheme != "https" and not loopback)
                or not uri.hostname
                or uri.username is not None
                or uri.fragment
            ):
                raise RegistrationError("invalid_redirect_uri", "Use HTTPS or a loopback redirect")
        if client.token_endpoint_auth_method != "none":
            client.client_secret = _client_secret(client.client_id)
        registration = client.model_dump(mode="json", exclude={"client_secret"})
        self.db.add(OAuthClient(id=client.client_id, registration=registration))
        self.db.commit()

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        if client.client_id is None:
            raise AuthorizeError("unauthorized_client")
        if params.resource is not None and params.resource != resource_url():
            raise AuthorizeError("invalid_target", "Unknown MCP resource")
        if not PKCE_CHALLENGE.fullmatch(params.code_challenge):
            raise AuthorizeError("invalid_request", "A valid S256 PKCE challenge is required")
        self.db.execute(delete(OAuthGrant).where(OAuthGrant.expires_at <= int(time())))
        self.consent_ticket = self.store_grant(
            "consent", client.client_id, None, int(time()) + CONSENT_TTL,
            params.model_copy(update={"resource": resource_url()}).model_dump(mode="json"),
        )
        self.db.commit()
        return CONSENT_PATH

    def store_grant(
        self,
        kind: str,
        client_id: str,
        user_id: str | None,
        expires_at: int,
        details: dict[str, object],
    ) -> str:
        token = secrets.token_urlsafe(32)
        self.db.add(OAuthGrant(
            token_hash=hash_token(token), kind=kind, client_id=client_id,
            user_id=user_id, expires_at=expires_at, details=details,
        ))
        return token

    def find_grant(self, token: str, kind: str) -> OAuthGrant | None:
        if len(token) != 43:
            return None
        row = self.db.get(OAuthGrant, hash_token(token))
        if row is None or row.kind != kind or row.expires_at <= int(time()):
            return None
        return row

    def consume_grant(self, token: str, kind: str, client_id: str) -> bool:
        used = self.db.execute(
            delete(OAuthGrant).where(
                OAuthGrant.token_hash == hash_token(token),
                OAuthGrant.kind == kind,
                OAuthGrant.client_id == client_id,
                OAuthGrant.expires_at > int(time()),
            ).returning(OAuthGrant.token_hash)
        ).scalar_one_or_none()
        return used is not None

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, code: str
    ) -> AuthorizationCode | None:
        row = self.find_grant(code, "code")
        if not row or row.client_id != client.client_id:
            return None
        params = AuthorizationParams.model_validate(row.details)
        if params.resource != resource_url():
            return None
        return AuthorizationCode(
            code=code, client_id=row.client_id, subject=row.user_id, expires_at=row.expires_at,
            scopes=[SCOPE], code_challenge=params.code_challenge, redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=resource_url(),
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        code = authorization_code
        if not code.subject or not self.consume_grant(code.code, "code", code.client_id):
            raise TokenError("invalid_grant", "Authorization code expired or already redeemed")
        refresh_deadline = None
        if "refresh_token" in client.grant_types:
            refresh_deadline = int(time()) + 30 * 24 * 60 * 60
        return self._issue_tokens(
            code.client_id, code.subject, refresh_deadline, secrets.token_urlsafe(32)
        )

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RotatingRefreshToken | None:
        row = self.find_grant(refresh_token, "refresh") or self.find_grant(
            refresh_token, "used_refresh"
        )
        if (
            not row or row.client_id != client.client_id
            or row.details["resource"] != resource_url()
        ):
            return None
        if row.kind == "used_refresh":
            self._revoke_refresh_family(row.client_id, row.details["family"])
            self.db.commit()
            return None
        return RotatingRefreshToken(
            token=refresh_token, client_id=row.client_id, subject=row.user_id,
            scopes=[SCOPE], expires_at=row.expires_at, resource=resource_url(),
            family=row.details["family"],
        )

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull,
        refresh_token: RotatingRefreshToken, scopes: list[str],
    ) -> OAuthToken:
        refresh = refresh_token
        if not refresh.subject:
            raise TokenError("invalid_grant")
        rotated = self.db.execute(
            update(OAuthGrant).where(
                OAuthGrant.token_hash == hash_token(refresh.token),
                OAuthGrant.kind == "refresh",
                OAuthGrant.expires_at > int(time()),
            ).values(kind="used_refresh").returning(OAuthGrant.token_hash)
        ).scalar_one_or_none()
        if rotated is None:
            self._revoke_refresh_family(refresh.client_id, refresh.family)
            self.db.commit()
            raise TokenError("invalid_grant", "Refresh token expired or already redeemed")
        return self._issue_tokens(
            refresh.client_id, refresh.subject, refresh.expires_at, refresh.family
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        try:
            claims = decode_access_token(token, verify_audience=False)
            client_id = claims.get("client_id")
            if not isinstance(client_id, str) or claims.get("scope") != SCOPE:
                return None
            user, _ = resolve_session_user(
                self.db, f"Bearer {token}", mcp_audience=resource_url()
            )
        except (HTTPException, jwt.PyJWTError):
            return None
        return AccessToken(
            token=token, client_id=client_id, scopes=[SCOPE], expires_at=claims["exp"],
            resource=resource_url(), subject=user.id,
        )

    async def revoke_token(self, token: AccessToken | RotatingRefreshToken) -> None:
        if isinstance(token, RotatingRefreshToken):
            self._revoke_refresh_family(token.client_id, token.family)
            self.db.commit()
            return
        session = self.db.scalar(
            select(UserSession).where(
                UserSession.token_hash == hash_token(token.token), UserSession.revoked_at.is_(None)
            )
        )
        if session is not None:
            revoke_session(self.db, session)

    def _revoke_refresh_family(self, client_id: str, family: str) -> None:
        self.db.execute(delete(OAuthGrant).where(
            OAuthGrant.client_id == client_id,
            OAuthGrant.kind == "refresh",
            OAuthGrant.details["family"].as_string() == family,
        ))

    def _issue_tokens(
        self, client_id: str, user_id: str, refresh_deadline: int | None, family: str
    ) -> OAuthToken:
        minutes = settings.access_token_expire_minutes
        access = stage_session(
            self.db, user_id, SCOPE, minutes,
            audience=resource_url(), issuer=settings.mcp_oauth_issuer, client_id=client_id,
        )
        refresh = None
        if refresh_deadline is not None:
            refresh = self.store_grant(
                "refresh", client_id, user_id, refresh_deadline,
                {"family": family, "resource": resource_url()},
            )
        self.db.commit()
        return OAuthToken(
            access_token=access, expires_in=minutes * 60, scope=SCOPE, refresh_token=refresh
        )
