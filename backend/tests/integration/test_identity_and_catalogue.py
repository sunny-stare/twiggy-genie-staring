"""Integration tests for M1.1 identity & isolation and M1.2 catalogue seeding."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import auth
from app.core.config import Settings, settings
from app.models.catalogue import Dish, Restaurant
from app.models.identity import User
from scripts.seed_catalogue import seed_from_dir


def test_signup_login_profile_roundtrip_and_revocation(client: TestClient) -> None:
    s = client.post(
        "/api/auth/signup",
        json={
            "email": "alice@example.com",
            "password": "StrongPassword123!",
            "display_name": "Alice",
            "diet": "jain",
            "allergens": ["Peanuts", "milk"],
            "city": "Pune",
            "budget": 600,
        },
    )
    assert s.status_code == 201
    token = s.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    prof = client.get("/api/profile", headers=headers)
    assert prof.status_code == 200
    body = prof.json()
    assert body["diet"] == "jain"
    assert body["allergens"] == ["dairy", "peanut"]
    assert body["city"] == "Pune"
    assert body["budget"] == 600
    assert body["delivery_address"] is None
    assert body["version"] == 1

    upd = client.put(
        "/api/profile",
        headers=headers,
        json={
            "diet": "eggetarian",
            "budget": 800,
            "delivery_address": "12 MG Road, Camp",
            "expected_version": 1,
        },
    )
    assert upd.status_code == 200
    assert upd.json()["diet"] == "eggetarian"
    assert upd.json()["delivery_address"] == "12 MG Road, Camp"
    assert upd.json()["version"] == 2

    # Clearing delivery_address removes default address
    cleared = client.put(
        "/api/profile",
        headers=headers,
        json={"delivery_address": "", "expected_version": 2},
    )
    assert cleared.status_code == 200
    assert cleared.json()["delivery_address"] is None
    assert cleared.json()["version"] == 3

    stale = client.put(
        "/api/profile",
        headers=headers,
        json={"diet": "veg", "expected_version": 1},
    )
    assert stale.status_code == 409

    # Logout revokes the session token immediately
    out = client.post("/api/auth/logout", headers=headers)
    assert out.status_code == 204
    assert client.get("/api/profile", headers=headers).status_code == 401

    # Fresh login works
    login = client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "StrongPassword123!"},
    )
    assert login.status_code == 200
    assert login.json()["token"] != token


def test_auth_attempt_limits(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth._login_limiter, "limit", 1)
    monkeypatch.setattr(auth._signup_limiter, "limit", 1)
    account = {"email": "limit@example.com", "password": "test-password"}
    for route, first_status in (("signup", 201), ("login", 200)):
        path = f"/api/auth/{route}"
        assert client.post(path, json=account).status_code == first_status
        limited = client.post(path, json=account)
        assert limited.status_code == 429
        assert int(limited.headers["Retry-After"]) > 0


def test_production_auth_config(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(app_env="production", secret_key="replace-with-32-byte-random-secret")
    monkeypatch.setattr(settings, "app_env", "production")
    response = client.post(
        "/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Pune", "budget": 500}
    )
    assert response.status_code == 404


def test_production_eval_opt_in_keeps_isolation_and_limits(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "production_eval_token_enabled", True)
    monkeypatch.setattr(settings, "eval_token_rate_limit_per_min", 2)
    payload = {"diet": "jain", "allergens": ["peanut"], "city": "Pune", "budget": 500}
    owners = []
    for _ in range(2):
        issued = client.post("/api/eval/token", json=payload)
        assert issued.status_code == 200
        assert set(issued.json()) == {"token"}
        headers = {"Authorization": f"Bearer {issued.json()['token']}"}
        profile = client.get("/api/profile", headers=headers).raise_for_status().json()
        assert all(profile[key] == value for key, value in payload.items())
        owners.append(profile["user_id"])
        assert client.post("/api/auth/logout", headers=headers).status_code == 204
        assert client.get("/api/profile", headers=headers).status_code == 401
    assert owners[0] != owners[1]
    limited = client.post("/api/eval/token", json=payload)
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) > 0


def test_all_four_diets_roundtrip_via_eval_token(client: TestClient) -> None:
    for diet in ("veg", "jain", "eggetarian", "nonveg"):
        tok = client.post(
            "/api/eval/token",
            json={"diet": diet, "allergens": [], "city": "Bengaluru", "budget": 500},
        )
        assert tok.status_code == 200
        assert list(tok.json().keys()) == ["token"]
        prof = client.get(
            "/api/profile",
            headers={"Authorization": f"Bearer {tok.json()['token']}"},
        )
        assert prof.status_code == 200
        assert prof.json()["diet"] == diet


def test_eval_token_applies_fields_and_normalizes_aliases(client: TestClient) -> None:
    resp = client.post(
        "/api/eval/token",
        json={
            "diet": "jain",
            "allergens": ["Peanuts", "milk", "tree nuts"],
            "city": "hyderabad",
            "budget": 750,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert list(body.keys()) == ["token"]
    prof = client.get("/api/profile", headers={"Authorization": f"Bearer {body['token']}"})
    assert prof.status_code == 200
    data = prof.json()
    assert data["diet"] == "jain"
    assert data["allergens"] == ["dairy", "peanut", "tree_nut"]
    assert data["city"] == "Hyderabad"
    assert data["budget"] == 750

    null_budget = client.post("/api/eval/token", json={"budget": None})
    assert null_budget.status_code == 200
    prof2 = client.get(
        "/api/profile",
        headers={"Authorization": f"Bearer {null_budget.json()['token']}"},
    ).json()
    assert prof2["budget"] is None
    assert prof2["diet"] == "veg"
    assert prof2["city"] == "Bengaluru"
    assert prof2["allergens"] == []


@pytest.mark.parametrize(
    "payload",
    [
        {"diet": "keto"},
        {"diet": "vegetarian"},
        {"allergens": ["sesame"]},
        {"allergens": ["peanut", ""]},
        {"city": "Atlantis"},
        {"city": ""},
        {"budget": -1},
        {"budget": True},
        {"diet": "veg", "unknown_field": "x"},
    ],
)
def test_eval_token_rejects_unknown_or_invalid_values(
    client: TestClient, payload: dict[str, object]
) -> None:
    resp = client.post("/api/eval/token", json=payload)
    assert resp.status_code == 422


def test_signup_stores_delivery_address_and_updates_on_city_change(client: TestClient) -> None:
    s = client.post(
        "/api/auth/signup",
        json={
            "email": "addr@example.com",
            "password": "StrongPassword123!",
            "display_name": "Addr User",
            "diet": "veg",
            "allergens": [],
            "city": "Bengaluru",
            "budget": 500,
            "delivery_address": "Flat 4B, 100 Feet Rd, Indiranagar",
        },
    )
    assert s.status_code == 201
    headers = {"Authorization": f"Bearer {s.json()['token']}"}
    prof = client.get("/api/profile", headers=headers).json()
    assert prof["delivery_address"] == "Flat 4B, 100 Feet Rd, Indiranagar"

    moved = client.put(
        "/api/profile",
        headers=headers,
        json={"city": "Mumbai", "expected_version": prof["version"]},
    ).json()
    assert moved["city"] == "Mumbai"
    assert moved["delivery_address"] == "Flat 4B, 100 Feet Rd, Indiranagar"


def test_two_users_isolated_profiles(client: TestClient) -> None:
    t1 = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Mumbai", "budget": 400},
    ).json()["token"]
    t2 = client.post(
        "/api/eval/token",
        json={"diet": "nonveg", "allergens": [], "city": "Delhi", "budget": 900},
    ).json()["token"]
    p1 = client.get("/api/profile", headers={"Authorization": f"Bearer {t1}"}).json()
    p2 = client.get("/api/profile", headers={"Authorization": f"Bearer {t2}"}).json()
    assert p1["user_id"] != p2["user_id"]
    assert p1["diet"] == "veg" and p2["diet"] == "nonveg"
    assert p1["city"] == "Mumbai" and p2["city"] == "Delhi"


def test_seed_idempotent_and_preserves_users(
    client: TestClient,
    db_session: Session,
) -> None:
    repo_root = Path(__file__).resolve().parents[3]
    dataset_dir = repo_root / "data" / "raw" / "twiggy_genie_v1"
    if not dataset_dir.exists():
        pytest.skip("Local dataset not present")

    # Create a user before seeding
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    ).json()["token"]
    uid = client.get("/api/profile", headers={"Authorization": f"Bearer {tok}"}).json()["user_id"]

    c1 = seed_from_dir(db_session, dataset_dir)
    c2 = seed_from_dir(db_session, dataset_dir)
    assert c1 == c2
    assert c1["restaurants"] == 120
    assert c1["dishes"] == 3000

    # User survives reseeding
    assert db_session.get(User, uid) is not None

    # Spot check R001 and D0001
    r001 = db_session.get(Restaurant, "R001")
    d0001 = db_session.get(Dish, "D0001")
    assert r001 is not None and r001.name == "Chaat Hub 1"
    assert d0001 is not None
    assert d0001.name == "Mysore Masala Dosa"
    assert d0001.price_paise == 34300
    assert d0001.veg_type == "veg"
    assert d0001.jain_friendly is False
    assert d0001.spice_level == 4
    assert d0001.prep_minutes == 10


def test_seed_invalid_fk_rolls_back(db_session: Session, tmp_path: Path) -> None:
    (tmp_path / "restaurants.json").write_text(
        json.dumps([
            {
                "id": "R001",
                "name": "Ok",
                "city": "Pune",
                "cuisine": "Indian",
                "lat": 18.5,
                "lng": 73.8,
                "rating": 4.0,
                "is_open": True,
            }
        ]),
        encoding="utf-8",
    )
    (tmp_path / "dishes.json").write_text(
        json.dumps([
            {
                "id": "D0001",
                "restaurant_id": "R999",
                "name": "Bad FK",
                "veg_type": "veg",
                "jain_friendly": False,
                "price": 100,
                "allergens": [],
            }
        ]),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unknown restaurant_id"):
        seed_from_dir(db_session, tmp_path)
    assert db_session.scalars(select(Restaurant)).all() == []
    assert db_session.scalars(select(Dish)).all() == []


def test_auth_validation_alignment_and_login_compat(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.security import hash_password
    from app.models.identity import UserProfile

    monkeypatch.setattr(auth._signup_limiter, "limit", 20)
    monkeypatch.setattr(auth._login_limiter, "limit", 20)

    # Malformed / overlong emails rejected on signup
    for bad_email in ("not-an-email", "a@b", "   ", f"a@{'b' * 252}.com", ".a@example.com"):
        r = client.post(
            "/api/auth/signup", json={"email": bad_email, "password": "ValidPassword1!"}
        )
        assert r.status_code == 422, bad_email

    # Unsupported city, bool budget, overlong display_name, over-cap budget rejected
    assert (
        client.post(
            "/api/auth/signup",
            json={"email": "city@example.com", "password": "ValidPassword1!", "city": "Atlantis"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/signup",
            json={"email": "bool@example.com", "password": "ValidPassword1!", "budget": True},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/signup",
            json={
                "email": "name@example.com",
                "password": "ValidPassword1!",
                "display_name": "x" * 121,
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/signup",
            json={"email": "cap@example.com", "password": "ValidPassword1!", "budget": 10_000_001},
        ).status_code
        == 422
    )

    # Trimmed email normalized, password spaces kept, blank name, ₹505 budget, city normalized
    secret_pw = "  Pass With Spaces  "
    s = client.post(
        "/api/auth/signup",
        json={
            "email": "  Trim.Me@Example.COM  ",
            "password": secret_pw,
            "display_name": "",
            "city": "mumbai",
            "budget": 505,
        },
    )
    assert s.status_code == 201
    headers = {"Authorization": f"Bearer {s.json()['token']}"}
    prof = client.get("/api/profile", headers=headers).json()
    assert prof["email"] == "trim.me@example.com"
    assert prof["display_name"] == ""
    assert prof["city"] == "Mumbai"
    assert prof["budget"] == 505

    # Unsupported city & bool budget rejected on profile update
    assert client.put("/api/profile", headers=headers, json={"city": "Atlantis"}).status_code == 422
    assert client.put("/api/profile", headers=headers, json={"budget": False}).status_code == 422

    # Exact password whitespace required on login
    assert (
        client.post(
            "/api/auth/login",
            json={"email": "trim.me@example.com", "password": secret_pw.strip()},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/login",
            json={"email": "  TRIM.ME@example.com ", "password": secret_pw},
        ).status_code
        == 200
    )

    # Malformed or overlong login email keeps generic 401 response
    for bad_login in ("not-an-email", "", f"a@{'b' * 255}.com"):
        r = client.post("/api/auth/login", json={"email": bad_login, "password": "wrong"})
        assert r.status_code == 401
        assert r.json()["detail"]["message"] == "Invalid email or password"

    # Legacy short password account still logs in cleanly
    legacy = User(
        id="usr-legacy-short",
        email="legacy@example.com",
        password_hash=hash_password("short"),
        is_eval=False,
    )
    db_session.add(legacy)
    db_session.add(
        UserProfile(user_id=legacy.id, display_name="Legacy", diet="veg", city="Pune", version=1)
    )
    db_session.commit()
    assert (
        client.post(
            "/api/auth/login", json={"email": "legacy@example.com", "password": "short"}
        ).status_code
        == 200
    )
