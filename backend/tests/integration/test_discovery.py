"""Integration tests for M1.3 discovery, eligibility, ranking, and menu API."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.catalogue import Dish, Restaurant
from scripts.seed_catalogue import seed_from_dir


def _auth_header(client: TestClient, **profile_overrides: object) -> dict[str, str]:
    payload = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
    payload.update(profile_overrides)
    resp = client.post("/api/eval/token", json=payload)
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def _seed_local(db_session: Session) -> None:
    repo_root = Path(__file__).resolve().parents[3]
    dataset_dir = repo_root / "data" / "raw" / "twiggy_genie_v1"
    if not dataset_dir.exists():
        pytest.skip("Local dataset not present")
    seed_from_dir(db_session, dataset_dir)


def test_discovery_requires_auth(client: TestClient) -> None:
    assert client.get("/api/restaurants").status_code == 401
    assert client.get("/api/restaurants/R001/menu").status_code == 401


def test_d0001_jain_ineligible_and_price_boundary_343(
    client: TestClient, db_session: Session
) -> None:
    _seed_local(db_session)

    # D0001 is at R001 (Bengaluru, veg, jain_friendly=False, price=343)
    jain_headers = _auth_header(client, diet="jain", city="Bengaluru")
    jain_menu = client.get("/api/restaurants/R001/menu", headers=jain_headers)
    assert jain_menu.status_code == 200
    d0001_jain = next(d for d in jain_menu.json()["dishes"] if d["id"] == "D0001")
    assert d0001_jain["eligible"] is False
    assert d0001_jain["error_code"] == "INELIGIBLE_DIET"

    # Veg user sees D0001 eligible
    veg_headers = _auth_header(client, diet="veg", city="Bengaluru")
    veg_menu = client.get("/api/restaurants/R001/menu", headers=veg_headers)
    assert veg_menu.status_code == 200
    d0001_veg = next(d for d in veg_menu.json()["dishes"] if d["id"] == "D0001")
    assert d0001_veg["eligible"] is True
    assert d0001_veg["price"] == 343

    estimates = client.get(
        "/api/restaurants", headers=veg_headers,
        params={"query": "Mysore Masala Dosa", "limit": 100},
    ).json()
    candidate = next(
        dish for restaurant in estimates["restaurants"]
        for dish in restaurant["matching_dishes"] if dish["id"] == "D0001"
    )
    total = candidate["estimated_checkout_total"]
    assert total > 343

    multiple = client.get(
        "/api/restaurants", headers=veg_headers,
        params={"query": "Mysore Masala Dosa", "limit": 100, "quantity": 2},
    ).json()
    double = next(
        dish for restaurant in multiple["restaurants"]
        for dish in restaurant["matching_dishes"] if dish["id"] == "D0001"
    )
    assert double["estimated_checkout_total"] == total + 343

    # Inclusive checkout limit includes D0001.
    res_inc = client.get(
        "/api/restaurants",
        headers=veg_headers,
        params={"query": "Mysore Masala Dosa", "max_price": total, "limit": 100},
    )
    assert res_inc.status_code == 200
    inc_ids = {d["id"] for r in res_inc.json()["restaurants"] for d in r["matching_dishes"]}
    assert "D0001" in inc_ids

    # Strict checkout limit excludes D0001.
    res_lt = client.get(
        "/api/restaurants",
        headers=veg_headers,
        params={"query": "Mysore Masala Dosa", "max_price_lt": total, "limit": 100},
    )
    assert res_lt.status_code == 200
    lt_ids = {d["id"] for r in res_lt.json()["restaurants"] for d in r["matching_dishes"]}
    assert "D0001" not in lt_ids


def test_r013_closed_fixture_excluded_and_flagged(
    client: TestClient, db_session: Session
) -> None:
    _seed_local(db_session)
    r013 = db_session.get(Restaurant, "R013")
    assert r013 is not None and r013.is_open is False

    headers = _auth_header(client, diet="nonveg", city=r013.city)
    search = client.get("/api/restaurants", headers=headers, params={"limit": 100})
    assert search.status_code == 200
    found_ids = {r["id"] for r in search.json()["restaurants"]}
    assert "R013" not in found_ids

    menu = client.get("/api/restaurants/R013/menu", headers=headers)
    assert menu.status_code == 200
    assert menu.json()["restaurant"]["is_open"] is False
    assert all(
        d["eligible"] is False and d["error_code"] == "RESTAURANT_CLOSED"
        for d in menu.json()["dishes"]
    )


def test_descriptions_excluded_from_discovery_and_menu(
    client: TestClient, db_session: Session
) -> None:
    _seed_local(db_session)
    r007 = db_session.get(Restaurant, "R007")
    assert r007 is not None

    headers = _auth_header(client, diet="nonveg", city=r007.city)
    search = client.get("/api/restaurants", headers=headers, params={"limit": 100})
    assert search.status_code == 200
    for rest in search.json()["restaurants"]:
        assert "description" not in rest

    menu = client.get("/api/restaurants/R007/menu", headers=headers)
    assert menu.status_code == 200
    assert "description" not in menu.json()["restaurant"]


def test_conflicting_filters_and_no_match(
    client: TestClient, db_session: Session
) -> None:
    _seed_local(db_session)
    veg_blore = _auth_header(client, diet="veg", city="Bengaluru")

    # Cross-city conflict
    city_conflict = client.get(
        "/api/restaurants", headers=veg_blore, params={"city": "Mumbai"}
    )
    assert city_conflict.status_code == 200
    assert city_conflict.json()["conflict"] == "CITY_MISMATCH"
    assert city_conflict.json()["restaurants"] == []

    # Diet relaxation conflict
    diet_conflict = client.get(
        "/api/restaurants", headers=veg_blore, params={"diet": "nonveg"}
    )
    assert diet_conflict.status_code == 200
    assert diet_conflict.json()["conflict"] == "DIET_CONFLICT"
    assert diet_conflict.json()["restaurants"] == []

    # Spice conflict
    spice_conflict = client.get(
        "/api/restaurants",
        headers=veg_blore,
        params={"spicy": True, "max_spice": 2},
    )
    assert spice_conflict.status_code == 200
    assert spice_conflict.json()["conflict"] == "SPICE_CONFLICT"
    assert spice_conflict.json()["restaurants"] == []

    # Impossible ETA boundary
    eta_zero = client.get(
        "/api/restaurants", headers=veg_blore, params={"max_eta": 0}
    )
    assert eta_zero.status_code == 200
    assert eta_zero.json()["restaurants"] == []

    # No match query (case 5 mismatch: Pune paneer biryani)
    pune_headers = _auth_header(client, diet="veg", city="Pune")
    no_match = client.get(
        "/api/restaurants",
        headers=pune_headers,
        params={"query": "paneer biryani"},
    )
    assert no_match.status_code == 200
    assert no_match.json()["total_restaurants"] == 0
    assert no_match.json()["restaurants"] == []


def test_stable_ranking_for_tied_ranks(
    client: TestClient, db_session: Session
) -> None:
    # Create two identical restaurants with tied rating, coords, and identical dishes
    for rid in ("R_TIE_B", "R_TIE_A"):
        db_session.add(
            Restaurant(
                id=rid,
                name=f"Tie {rid}",
                city="Bengaluru",
                cuisine="Indian",
                description="untrusted",
                lat=12.97,
                lng=77.59,
                rating=4.5,
                open_hours="09:00-22:00",
                is_open=True,
                price_band="mid",
            )
        )
        db_session.flush()
        db_session.add(
            Dish(
                id=f"D_{rid}_2",
                restaurant_id=rid,
                name="Item B",
                veg_type="veg",
                jain_friendly=True,
                spice_level=2,
                price_paise=20000,
                prep_minutes=10,
                rating=4.5,
                allergens_known=True,
            )
        )
        db_session.add(
            Dish(
                id=f"D_{rid}_1",
                restaurant_id=rid,
                name="Item A",
                veg_type="veg",
                jain_friendly=True,
                spice_level=2,
                price_paise=20000,
                prep_minutes=10,
                rating=4.5,
                allergens_known=True,
            )
        )
    db_session.commit()

    headers = _auth_header(client, diet="jain", city="Bengaluru")
    r1 = client.get("/api/restaurants", headers=headers).json()
    r2 = client.get("/api/restaurants", headers=headers).json()
    assert [r["id"] for r in r1["restaurants"]] == ["R_TIE_A", "R_TIE_B"]
    assert [r["id"] for r in r2["restaurants"]] == ["R_TIE_A", "R_TIE_B"]
    assert [d["id"] for d in r1["restaurants"][0]["matching_dishes"]] == [
        "D_R_TIE_A_1",
        "D_R_TIE_A_2",
    ]
    assert r1["restaurants"][0]["distance_km"] == 0.0
    assert r1["restaurants"][0]["travel_minutes"] == 0
    assert r1["restaurants"][0]["min_eta_minutes"] == 10


def test_include_closed_returns_closed_shops_with_opens_at_and_no_items(
    client: TestClient, db_session: Session
) -> None:
    db_session.add(
        Restaurant(
            id="R_CLOSED_UI",
            name="Midnight Closed Cafe",
            city="Bengaluru",
            cuisine="North Indian",
            description="Safe",
            lat=12.9716,
            lng=77.5946,
            rating=4.2,
            open_hours="11:00-23:00",
            is_open=False,
            price_band="2",
        )
    )
    db_session.commit()

    headers = _auth_header(client, diet="veg", city="Bengaluru")
    # Default (agent/MCP safe) omits closed restaurants completely
    default_res = client.get("/api/restaurants", headers=headers).json()
    assert default_res["closed_restaurants"] == []
    assert all(r["id"] != "R_CLOSED_UI" for r in default_res["restaurants"])

    # Menu UI (include_closed=true) includes closed shop in faded list with opens_at & no items
    ui_res = client.get("/api/restaurants?include_closed=true", headers=headers).json()
    assert all(r["id"] != "R_CLOSED_UI" for r in ui_res["restaurants"])
    closed = [r for r in ui_res["closed_restaurants"] if r["id"] == "R_CLOSED_UI"]
    assert len(closed) == 1
    assert closed[0]["is_open"] is False
    assert closed[0]["opens_at"] == "11:00"
    assert closed[0]["matching_dishes"] == []

