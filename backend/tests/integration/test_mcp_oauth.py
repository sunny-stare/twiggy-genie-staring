"""Exercise discovery and an owner-authorized OAuth connection over HTTP."""

from base64 import urlsafe_b64encode
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings

ISSUER = "http://localhost"
RESOURCE = ISSUER + "/mcp"
CALLBACK = "https://example.com/oauth/callback"
VERIFIER = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG"
CHALLENGE = urlsafe_b64encode(sha256(VERIFIER.encode()).digest()).decode().rstrip("=")
AUTH_HEADERS = {"Accept": "application/json, text/event-stream"}


def test_mcp_oauth_authorization_and_refresh(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "mcp_oauth_issuer", ISSUER)
    rejected = client.get("/mcp")
    assert rejected.status_code == 401
    metadata = "/.well-known/oauth-protected-resource/mcp"
    assert f'resource_metadata="{ISSUER}{metadata}"' in rejected.headers["WWW-Authenticate"]
    assert client.get(metadata).json() == client.get("/.well-known/oauth-protected-resource").json()
    assert client.get(metadata).json()["resource"] == RESOURCE
    discovery = client.get("/.well-known/oauth-authorization-server").json()
    assert discovery["issuer"] == ISSUER
    assert discovery["code_challenge_methods_supported"] == ["S256"]

    email = "oauth-owner@example.com"
    password = "StrongPassword123!"
    owner = client.post("/api/auth/signup", json={
        "email": email, "password": password, "city": "Bengaluru", "diet": "veg",
    })
    assert owner.status_code == 201, owner.text
    registered = client.post(discovery["registration_endpoint"], json={
        "redirect_uris": [CALLBACK],
        "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
    })
    assert registered.status_code == 201, registered.text
    client_id = registered.json()["client_id"]
    query = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": CALLBACK,
        "state": "client-state",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "resource": RESOURCE,
    }
    bad_redirect = client.get(
        discovery["authorization_endpoint"], params={**query, "redirect_uri": CALLBACK + "/other"},
        follow_redirects=False,
    )
    assert bad_redirect.status_code == 400
    prompt = client.get(discovery["authorization_endpoint"], params=query)
    assert prompt.status_code == 200
    assert prompt.headers["Cache-Control"] == "no-store"
    ticket = prompt.cookies["mcp_oauth_consent"]
    no_cookie = client.post("/api/oauth/consent", data={
        "ticket": "a" * 43, "decision": "allow", "email": email, "password": password,
    })
    assert no_cookie.status_code == 400
    consent = client.post("/api/oauth/consent", data={
        "ticket": ticket, "decision": "allow", "email": email, "password": password,
    }, follow_redirects=False)
    assert consent.status_code == 303, consent.text
    callback = urlsplit(consent.headers["Location"])
    assert callback.netloc == "example.com"
    result = parse_qs(callback.query)
    assert result["state"] == ["client-state"]
    assert result["iss"] == [ISSUER]
    data = {
        "grant_type": "authorization_code",
        "code": result["code"][0],
        "client_id": client_id,
        "redirect_uri": CALLBACK,
        "code_verifier": VERIFIER,
        "resource": RESOURCE,
    }
    bad_target = client.post(discovery["token_endpoint"], data={**data, "resource": ISSUER})
    assert bad_target.json()["error"] == "invalid_target"
    bad_verifier = client.post(
        discovery["token_endpoint"], data={**data, "code_verifier": "x" * 43}
    )
    assert bad_verifier.json()["error"] == "invalid_grant"
    tokens = client.post(discovery["token_endpoint"], data=data)
    assert tokens.status_code == 200, tokens.text
    assert client.post(discovery["token_endpoint"], data=data).json()["error"] == "invalid_grant"
    access = tokens.json()["access_token"]
    headers = {**AUTH_HEADERS, "Authorization": f"Bearer {access}"}
    mcp = client.get("/mcp", headers={"Authorization": headers["Authorization"]})
    assert mcp.json()["probe"]["owner_id"] == owner.json()["user_id"]
    listed = client.post("/mcp", headers=headers, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/list",
    })
    assert len(listed.json()["result"]["tools"]) == 8
    assert client.get("/api/profile", headers=headers).status_code == 401

    refresh_data = {
        "grant_type": "refresh_token",
        "client_id": client_id,
        "refresh_token": tokens.json()["refresh_token"],
        "resource": RESOURCE,
    }
    refreshed = client.post(discovery["token_endpoint"], data=refresh_data)
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["refresh_token"] != refresh_data["refresh_token"]
    replay = client.post(discovery["token_endpoint"], data=refresh_data)
    assert replay.json()["error"] == "invalid_grant"
    replay_successor = client.post(discovery["token_endpoint"], data={
        **refresh_data, "refresh_token": refreshed.json()["refresh_token"],
    })
    assert replay_successor.json()["error"] == "invalid_grant"
    revoked = client.post(discovery["revocation_endpoint"], data={
        "client_id": client_id, "token": access,
    })
    assert revoked.status_code == 200
    assert client.get("/mcp", headers=headers).status_code == 401


def test_mcp_oauth_refuses_unsafe_registration_and_allows_denial(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "mcp_oauth_issuer", ISSUER)
    discovery = client.get("/.well-known/oauth-authorization-server").json()
    registration = discovery["registration_endpoint"]
    invalid = client.post(registration, json={"redirect_uris": ["http://example.com/callback"]})
    assert invalid.json()["error"] == "invalid_redirect_uri"
    registered = client.post(registration, json={"redirect_uris": [CALLBACK]})
    assert registered.status_code == 201, registered.text
    query = {
        "client_id": registered.json()["client_id"],
        "response_type": "code",
        "redirect_uri": CALLBACK,
        "state": "state",
        "code_challenge": CHALLENGE,
    }
    rejected = client.get(
        discovery["authorization_endpoint"], params={**query, "code_challenge_method": "plain"},
        follow_redirects=False,
    )
    rejection = parse_qs(urlsplit(rejected.headers["Location"]).query)
    assert rejection["error"] == ["invalid_request"]
    assert rejection["iss"] == [ISSUER]
    prompt = client.get(discovery["authorization_endpoint"], params=query)
    denied = client.post("/api/oauth/consent", data={
        "ticket": prompt.cookies["mcp_oauth_consent"], "decision": "deny",
    }, follow_redirects=False)
    assert denied.status_code == 303
    denial = parse_qs(urlsplit(denied.headers["Location"]).query)
    assert denial == {"state": ["state"], "iss": [ISSUER], "error": ["access_denied"]}
