"""Integration tests for Google Identity Services verification, linking, and onboarding."""

from __future__ import annotations

import json
import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import auth
from app.core.config import settings
from app.models.catalogue import Dish, Restaurant
from app.services import google_auth

CLIENT_ID = "test-google-client.apps.googleusercontent.com"


def _make_rsa_jwk(kid: str) -> tuple[Any, dict[str, Any]]:
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(priv.public_key()))
    jwk["kid"] = kid
    jwk["use"] = "sig"
    jwk["alg"] = "RS256"
    return priv, jwk


def _sign_id_token(
    priv_key: Any,
    kid: str,
    *,
    sub: str = "google-sub-123",
    email: str = "guser@example.com",
    email_verified: bool = True,
    name: str = "Google User",
    aud: str = CLIENT_ID,
    iss: str = "https://accounts.google.com",
    exp_offset: int = 300,
) -> str:
    now = int(time.time())
    payload = {
        "iss": iss,
        "aud": aud,
        "sub": sub,
        "email": email,
        "email_verified": email_verified,
        "name": name,
        "iat": now,
        "exp": now + exp_offset,
    }
    return jwt.encode(payload, priv_key, algorithm="RS256", headers={"kid": kid})


def _seed_one_dish(db: Session) -> None:
    db.add(
        Restaurant(
            id="RG1",
            name="Google Cafe",
            city="Bengaluru",
            cuisine="South Indian",
            lat=12.9716,
            lng=77.5946,
            rating=4.5,
            open_hours="10:00-23:00",
            is_open=True,
            price_band="budget",
        )
    )
    db.add(
        Dish(
            id="DG1",
            restaurant_id="RG1",
            name="Idli",
            veg_type="veg",
            jain_friendly=True,
            spice_level=1,
            price_paise=12000,
            prep_minutes=10,
            rating=4.5,
            allergens_known=True,
        )
    )
    db.commit()


@pytest.fixture()
def google_keys(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, str]:
    google_auth.reset_jwks_cache()
    monkeypatch.setattr(settings, "google_client_id", CLIENT_ID)
    monkeypatch.setattr(auth._login_limiter, "limit", 50)
    monkeypatch.setattr(auth._signup_limiter, "limit", 50)
    priv, jwk = _make_rsa_jwk("kid-test-1")
    monkeypatch.setattr(google_auth, "_fetch_jwks", lambda: ({"kid-test-1": jwk}, 3600.0))
    yield priv, "kid-test-1"
    google_auth.reset_jwks_cache()


def test_google_auth_config_and_disabled_mode(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "google_client_id", "")
    cfg = client.get("/api/auth/config")
    assert cfg.status_code == 200
    assert cfg.json() == {"google_enabled": False, "google_client_id": None}
    disabled = client.post("/api/auth/google", json={"credential": "anything"})
    assert disabled.status_code == 503
    assert disabled.json()["detail"]["code"] == "GOOGLE_AUTH_DISABLED"

    monkeypatch.setattr(settings, "google_client_id", CLIENT_ID)
    cfg2 = client.get("/api/auth/config")
    assert cfg2.json() == {"google_enabled": True, "google_client_id": CLIENT_ID}


def test_google_token_verification_rejects_bad_tokens(
    client: TestClient, google_keys: tuple[Any, str]
) -> None:
    priv, kid = google_keys
    wrong_priv, _ = _make_rsa_jwk("kid-test-1")
    cases = [
        _sign_id_token(wrong_priv, kid),
        _sign_id_token(priv, kid, aud="other-client.apps.googleusercontent.com"),
        _sign_id_token(priv, kid, iss="https://evil.example.com"),
        _sign_id_token(priv, kid, exp_offset=-10),
        _sign_id_token(priv, kid, email_verified=False),
        _sign_id_token(priv, kid, sub="   "),
        _sign_id_token(priv, "unknown-kid"),
    ]
    for bad in cases:
        res = client.post("/api/auth/google", json={"credential": bad})
        assert res.status_code == 401, res.text


def test_new_google_user_onboarding_gate_and_stable_sub(
    client: TestClient, db_session: Session, google_keys: tuple[Any, str]
) -> None:
    _seed_one_dish(db_session)
    priv, kid = google_keys
    tok = _sign_id_token(priv, kid, sub="sub-stable-1", email="NewG@Example.com", name="New G")
    res = client.post("/api/auth/google", json={"credential": tok})
    assert res.status_code == 200
    body = res.json()
    assert body["onboarding_required"] is True
    assert body["google_linked"] is True
    uid = body["user_id"]
    headers = {"Authorization": f"Bearer {body['token']}"}

    # Password login cannot log into Google-only account
    pw_attempt = client.post(
        "/api/auth/login", json={"email": "newg@example.com", "password": "!google-only!"}
    )
    assert pw_attempt.status_code == 401

    # Ordering blocked until onboarding completes
    assert (
        client.post("/api/cart/items", headers=headers, json={"dish_id": "DG1"}).status_code == 200
    )
    blocked = client.post("/api/orders/preview", headers=headers)
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "ONBOARDING_REQUIRED"

    # Complete onboarding with ₹505 budget
    done = client.put(
        "/api/profile",
        headers=headers,
        json={
            "diet": "jain",
            "allergens": ["peanut"],
            "city": "Bengaluru",
            "budget": 505,
            "complete_onboarding": True,
        },
    )
    assert done.status_code == 200
    assert done.json()["onboarding_required"] is False
    assert done.json()["google_linked"] is True
    assert done.json()["budget"] == 505

    # Preview now allowed
    ok_prev = client.post("/api/orders/preview", headers=headers)
    assert ok_prev.status_code == 201

    # Returning Google user matched by stable sub even if email changed
    renamed = _sign_id_token(priv, kid, sub="sub-stable-1", email="renamed@example.com")
    back = client.post("/api/auth/google", json={"credential": renamed})
    assert back.status_code == 200
    assert back.json()["user_id"] == uid
    assert back.json()["onboarding_required"] is False


def test_matching_password_account_requires_authenticated_link(
    client: TestClient, db_session: Session, google_keys: tuple[Any, str]
) -> None:
    _seed_one_dish(db_session)
    priv, kid = google_keys
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "existing@example.com",
            "password": "StrongPassword1!",
            "display_name": "Existing",
            "city": "Bengaluru",
            "budget": 500,
        },
    )
    assert signup.status_code == 201
    existing_uid = signup.json()["user_id"]
    existing_headers = {"Authorization": f"Bearer {signup.json()['token']}"}
    assert (
        client.post(
            "/api/cart/items", headers=existing_headers, json={"dish_id": "DG1"}
        ).status_code
        == 200
    )

    # Direct Google login refuses auto-linking
    g_cred = _sign_id_token(priv, kid, sub="sub-link-99", email="existing@example.com")
    conflict = client.post("/api/auth/google", json={"credential": g_cred})
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "GOOGLE_LINK_REQUIRED"

    # Mismatched email cannot link
    wrong_email = _sign_id_token(priv, kid, sub="sub-wrong", email="someoneelse@example.com")
    assert (
        client.post(
            "/api/auth/google/link", headers=existing_headers, json={"credential": wrong_email}
        ).status_code
        == 409
    )

    # Eval user cannot link
    eval_tok = client.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru"}).json()[
        "token"
    ]
    assert (
        client.post(
            "/api/auth/google/link",
            headers={"Authorization": f"Bearer {eval_tok}"},
            json={"credential": g_cred},
        ).status_code
        == 403
    )

    # Authenticated password owner links Google and preserves user_id + cart
    linked = client.post(
        "/api/auth/google/link", headers=existing_headers, json={"credential": g_cred}
    )
    assert linked.status_code == 200
    assert linked.json()["google_linked"] is True
    assert linked.json()["user_id"] == existing_uid

    # Different Google sub cannot overwrite link
    other_sub = _sign_id_token(priv, kid, sub="sub-other-88", email="existing@example.com")
    assert (
        client.post(
            "/api/auth/google/link", headers=existing_headers, json={"credential": other_sub}
        ).status_code
        == 409
    )

    # Now Google login lands directly in same account with cart intact
    g_login = client.post("/api/auth/google", json={"credential": g_cred})
    assert g_login.status_code == 200
    assert g_login.json()["user_id"] == existing_uid
    assert g_login.json()["onboarding_required"] is False
    cart = client.get(
        "/api/cart", headers={"Authorization": f"Bearer {g_login.json()['token']}"}
    ).json()
    assert cart["item_count"] == 1
