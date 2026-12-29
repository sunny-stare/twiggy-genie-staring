"""OAuth discovery and authorization routes for the authenticated MCP resource."""

from __future__ import annotations

import secrets
from html import escape
from time import time
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from mcp.server.auth.handlers.authorize import AuthorizationHandler
from mcp.server.auth.handlers.register import RegistrationHandler
from mcp.server.auth.handlers.revoke import RevocationHandler
from mcp.server.auth.handlers.token import TokenHandler
from mcp.server.auth.middleware.client_auth import ClientAuthenticator
from mcp.server.auth.provider import AuthorizationParams, construct_redirect_uri
from mcp.server.auth.settings import ClientRegistrationOptions
from mcp.shared.auth import OAuthClientInformationFull
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.auth import _limit_auth, _login_limiter
from app.core.config import settings
from app.core.database import get_db
from app.core.rate_limit import SlidingWindowRateLimiter
from app.models.identity import User, UserSession
from app.services.identity import authenticate_user, resolve_session_user
from app.services.mcp_oauth import (
    CONSENT_PATH,
    CONSENT_TTL,
    PKCE_VERIFIER,
    SCOPE,
    OAuthProvider,
    resource_url,
)

router = APIRouter(include_in_schema=False)
Db = Annotated[Session, Depends(get_db)]
ISSUER_METADATA = "/.well-known/oauth-authorization-server"
RESOURCE_METADATA = "/.well-known/oauth-protected-resource"
AUTHORIZE_PATH = "/api/oauth/authorize"
TOKEN_PATH = "/api/oauth/token"
REGISTER_PATH = "/api/oauth/register"
REVOKE_PATH = "/api/oauth/revoke"
CONSENT_COOKIE = "mcp_oauth_consent"
_registration = ClientRegistrationOptions(
    enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]
)
_registration_limit = SlidingWindowRateLimiter(20)
_authorization_limit = SlidingWindowRateLimiter(30)
_token_limit = SlidingWindowRateLimiter(60)
_no_store = {"Cache-Control": "no-store", "Pragma": "no-cache"}
_client_auth_methods = ["none", "client_secret_post", "client_secret_basic"]


def _issuer() -> str:
    if not settings.mcp_oauth_issuer:
        raise HTTPException(404, "MCP OAuth is disabled")
    return settings.mcp_oauth_issuer


@router.get(RESOURCE_METADATA)
@router.get(RESOURCE_METADATA + "/mcp")
def protected_resource_metadata() -> dict[str, object]:
    issuer = _issuer()
    return {
        "resource": resource_url(),
        "authorization_servers": [issuer],
        "scopes_supported": [SCOPE],
        "bearer_methods_supported": ["header"],
        "resource_name": "Twiggy Genie",
    }


@router.get(ISSUER_METADATA)
def authorization_server_metadata() -> dict[str, object]:
    issuer = _issuer()
    return {
        "issuer": issuer,
        "authorization_endpoint": issuer + AUTHORIZE_PATH,
        "token_endpoint": issuer + TOKEN_PATH,
        "registration_endpoint": issuer + REGISTER_PATH,
        "revocation_endpoint": issuer + REVOKE_PATH,
        "revocation_endpoint_auth_methods_supported": _client_auth_methods,
        "authorization_response_iss_parameter_supported": True,
        "code_challenge_methods_supported": ["S256"],
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "token_endpoint_auth_methods_supported": _client_auth_methods,
        "scopes_supported": [SCOPE],
    }


def current_mcp_session(
    db: Db, authorization: Annotated[str | None, Header()] = None
) -> tuple[User, UserSession]:
    issuer = settings.mcp_oauth_issuer
    try:
        audience = resource_url() if issuer else None
        return resolve_session_user(db, authorization, mcp_audience=audience)
    except HTTPException as exc:
        if exc.status_code != 401 or not issuer:
            raise
        metadata_url = issuer + RESOURCE_METADATA + settings.mcp_path
        challenge = f'Bearer resource_metadata="{metadata_url}", scope="{SCOPE}"'
        if authorization:
            challenge += ', error="invalid_token"'
        raise HTTPException(401, exc.detail, headers={"WWW-Authenticate": challenge}) from exc


@router.post(REGISTER_PATH)
async def register(request: Request, db: Db) -> Response:
    _issuer()
    _limit_auth(request, _registration_limit)
    response = await RegistrationHandler(OAuthProvider(db), _registration).handle(request)
    response.headers.update(_no_store)
    return response


@router.get(AUTHORIZE_PATH)
async def authorize(request: Request, db: Db) -> Response:
    issuer = _issuer()
    _limit_auth(request, _authorization_limit)
    provider = OAuthProvider(db)
    # The SDK validates client registration, redirect URI, scopes and PKCE method.
    response = await AuthorizationHandler(provider).handle(request)
    ticket = provider.consent_ticket
    if ticket is None:
        if "location" in response.headers:
            response.headers["Location"] = construct_redirect_uri(
                response.headers["Location"], iss=issuer
            )
        return response
    row = provider.find_grant(ticket, "consent")
    if row is None:
        raise HTTPException(400, "Authorization request expired")
    client = await provider.get_client(row.client_id)
    if client is None:
        raise HTTPException(400, "Unknown OAuth client")
    params = AuthorizationParams.model_validate(row.details)
    return _consent_page(ticket, client, params)


def _consent_page(
    ticket: str,
    client: OAuthClientInformationFull,
    params: AuthorizationParams,
    *,
    login_failed: bool = False,
) -> HTMLResponse:
    label = escape(client.client_name or "An MCP client")
    redirect = escape(str(params.redirect_uri))
    problem = '<p role="alert">Invalid email or password.</p>' if login_failed else ""
    response = HTMLResponse(
        f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Connect to Twiggy Genie</title>
<main>
<h1>Connect to Twiggy Genie</h1>
<p><strong>{label}</strong> wants to search menus, manage your cart, and place, view,
or cancel orders using your Twiggy Genie account.</p>
<p>Callback URL <code>{redirect}</code></p>
{problem}
<form action="{CONSENT_PATH}" method="post">
<input type="hidden" name="ticket" value="{ticket}">
<p><label>Email <input type="email" name="email" autocomplete="username" required></label></p>
<p><label>Password <input type="password" name="password" autocomplete="current-password"
required></label></p>
<button name="decision" value="allow">Sign in and allow</button>
<button name="decision" value="deny" formnovalidate>Cancel</button>
</form>
</main></html>""",
        status_code=401 if login_failed else 200,
        headers={
            **_no_store,
            "Content-Security-Policy": (
                "default-src 'none'; form-action 'self'; frame-ancestors 'none'"
            ),
            "Referrer-Policy": "no-referrer",
        },
    )
    response.set_cookie(
        CONSENT_COOKIE, ticket, max_age=CONSENT_TTL, httponly=True, samesite="strict",
        secure=settings.mcp_oauth_issuer.startswith("https://"), path=CONSENT_PATH,
    )
    return response


@router.post(CONSENT_PATH)
async def consent(
    request: Request,
    db: Db,
    ticket: Annotated[str, Form(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")],
    decision: Annotated[str, Form()],
    email: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
) -> Response:
    issuer = _issuer()
    cookie = request.cookies.get(CONSENT_COOKIE, "")
    if request.headers.get("origin") not in (None, issuer) or not secrets.compare_digest(
        ticket.encode(), cookie.encode()
    ):
        raise HTTPException(400, "Authorization request expired")
    provider = OAuthProvider(db)
    row = provider.find_grant(ticket, "consent")
    if row is None:
        raise HTTPException(400, "Authorization request expired")
    params = AuthorizationParams.model_validate(row.details)
    client = await provider.get_client(row.client_id)
    if client is None or decision not in {"allow", "deny"}:
        raise HTTPException(400, "Invalid authorization request")

    user = None
    if decision == "allow":
        _limit_auth(request, _login_limiter)
        if len(email) > 255 or len(password) > 1024:
            return _consent_page(ticket, client, params, login_failed=True)
        try:
            user = await run_in_threadpool(authenticate_user, db, email, password)
        except HTTPException as exc:
            if exc.status_code != 401:
                raise
            return _consent_page(ticket, client, params, login_failed=True)

    client_id = row.client_id
    if not provider.consume_grant(ticket, "consent", client_id):
        raise HTTPException(400, "Authorization request expired")
    result = {"state": params.state, "iss": issuer}
    if user is not None:
        result["code"] = provider.store_grant(
            "code", client_id, user.id, int(time()) + 120, params.model_dump(mode="json")
        )
    else:
        result["error"] = "access_denied"
    db.commit()
    response = RedirectResponse(
        construct_redirect_uri(str(params.redirect_uri), **result),
        status_code=303,
        headers=_no_store,
    )
    response.delete_cookie(CONSENT_COOKIE, path=CONSENT_PATH)
    return response


@router.post(TOKEN_PATH)
async def token(request: Request, db: Db) -> Response:
    _issuer()
    _limit_auth(request, _token_limit)
    form = await request.form()
    indicators = form.getlist("resource")
    if indicators and indicators != [resource_url()]:
        return JSONResponse({"error": "invalid_target"}, status_code=400, headers=_no_store)
    if form.get("grant_type") == "authorization_code":
        verifier = form.get("code_verifier")
        if not isinstance(verifier, str) or not PKCE_VERIFIER.fullmatch(verifier):
            return JSONResponse({"error": "invalid_grant"}, status_code=400, headers=_no_store)
    provider = OAuthProvider(db)
    response: Response = await TokenHandler(provider, ClientAuthenticator(provider)).handle(request)
    return response


@router.post(REVOKE_PATH)
async def revoke(request: Request, db: Db) -> Response:
    _issuer()
    _limit_auth(request, _token_limit)
    provider = OAuthProvider(db)
    return await RevocationHandler(provider, ClientAuthenticator(provider)).handle(request)
