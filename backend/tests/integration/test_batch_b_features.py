"""Batch B tests: session history, favorites (0007_favorites), and complete meal combos."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from alembic import command
from app.core.config import settings
from app.models.agent import AgentMessage, AgentSession
from app.models.catalogue import Dish, DishAllergen, Restaurant


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _signup(
    client: TestClient,
    email: str,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int = 500,
) -> str:
    res = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword!123",
            "display_name": email.split("@")[0],
            "diet": diet,
            "allergens": allergens or [],
            "city": city,
            "budget": budget,
        },
    )
    assert res.status_code == 201, res.text
    return str(res.json()["token"])


def _seed_combo_fixture(db: Session) -> None:
    if db.get(Restaurant, "R_B1") is not None:
        return
    r = Restaurant(
        id="R_B1",
        name="Spice Garden",
        city="Bengaluru",
        cuisine="South Indian",
        description="Fresh dosas",
        lat=12.9716,
        lng=77.5946,
        rating=4.8,
        open_hours="08:00-23:00",
        is_open=True,
        price_band=2,
    )
    d_main = Dish(
        id="D_MAIN",
        restaurant_id="R_B1",
        name="Masala Dosa",
        veg_type="veg",
        jain_friendly=False,
        spice_level=4,
        price_paise=22000,
        prep_minutes=12,
        rating=4.8,
        allergens_known=True,
    )
    d_side = Dish(
        id="D_SIDE",
        restaurant_id="R_B1",
        name="Filter Coffee",
        veg_type="veg",
        jain_friendly=True,
        spice_level=1,
        price_paise=8000,
        prep_minutes=5,
        rating=4.7,
        allergens_known=True,
    )
    d_peanut = Dish(
        id="D_PNUT",
        restaurant_id="R_B1",
        name="Peanut Chaat",
        veg_type="veg",
        jain_friendly=False,
        spice_level=3,
        price_paise=9000,
        prep_minutes=6,
        rating=4.9,
        allergens_known=True,
    )
    db.add_all([r, d_main, d_side, d_peanut])
    db.flush()
    db.add(DishAllergen(dish_id="D_PNUT", allergen="peanut"))
    db.commit()


def test_alembic_0007_favorites_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "fav_rt.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setattr(settings, "database_url", db_url)
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "0007_favorites")

    from sqlalchemy import create_engine

    eng = create_engine(db_url)
    try:
        tables = set(inspect(eng).get_table_names())
        assert "saved_dishes" in tables
    finally:
        eng.dispose()

    command.downgrade(cfg, "0006_group_orders")
    eng2 = create_engine(db_url)
    try:
        tables_after = set(inspect(eng2).get_table_names())
        assert "saved_dishes" not in tables_after
    finally:
        eng2.dispose()


def test_session_history_list_and_delete_isolation(
    client: TestClient, db_session: Session
) -> None:
    tok_a = _signup(client, "hist_a@example.com")
    tok_b = _signup(client, "hist_b@example.com")

    s1 = client.post("/api/agent/sessions", headers=_auth(tok_a)).json()["session_id"]
    s2 = client.post("/api/agent/sessions", headers=_auth(tok_a)).json()["session_id"]
    row1 = db_session.get(AgentSession, s1)
    assert row1 is not None
    db_session.add(
        AgentMessage(
            id="m_hist_1",
            session_id=s1,
            turn_index=1,
            role="user",
            content="Suggest spicy veg dinner under 300",
        )
    )
    row1.turn_count = 1
    db_session.commit()

    list_a = client.get("/api/agent/sessions", headers=_auth(tok_a))
    assert list_a.status_code == 200
    ids_a = {item["session_id"] for item in list_a.json()}
    assert {s1, s2}.issubset(ids_a)
    s1_item = next(item for item in list_a.json() if item["session_id"] == s1)
    assert s1_item["title"] == "Suggest spicy veg dinner under 300"

    # Cross-user isolation: B cannot see or delete A's session
    assert client.get("/api/agent/sessions", headers=_auth(tok_b)).json() == []
    assert client.delete(f"/api/agent/sessions/{s1}", headers=_auth(tok_b)).status_code == 404

    assert client.delete(f"/api/agent/sessions/{s1}", headers=_auth(tok_a)).status_code == 204
    remaining_resp = client.get("/api/agent/sessions", headers=_auth(tok_a)).json()
    remaining = {item["session_id"] for item in remaining_resp}
    assert s1 not in remaining


def test_favorites_recheck_policy_and_meal_combos(
    client: TestClient, db_session: Session
) -> None:
    _seed_combo_fixture(db_session)
    tok_a = _signup(client, "fav_a@example.com", allergens=["peanut"], budget=350)
    tok_b = _signup(client, "fav_b@example.com", allergens=[], budget=500)

    # Save a dish (idempotent) + save peanut dish (flagged ineligible after policy recheck)
    add1 = client.post("/api/favorites/D_MAIN", headers=_auth(tok_a))
    assert add1.status_code == 200
    assert len(add1.json()) == 1
    assert add1.json()[0]["eligible"] is True
    assert len(client.post("/api/favorites/D_MAIN", headers=_auth(tok_a)).json()) == 1

    add2 = client.post("/api/favorites/D_PNUT", headers=_auth(tok_a))
    assert add2.status_code == 200
    fav_map = {f["dish_id"]: f for f in add2.json()}
    assert fav_map["D_PNUT"]["eligible"] is False
    assert fav_map["D_PNUT"]["block_reason"]

    # User B does not see User A's favorites
    assert client.get("/api/favorites", headers=_auth(tok_b)).json() == []

    # Complete meal combo excludes peanut dish and fits ₹350 budget
    combo_res = client.get(
        "/api/recommendations/combo?max_budget=350&spicy=true",
        headers=_auth(tok_a),
    )
    assert combo_res.status_code == 200, combo_res.text
    combos = combo_res.json()["combos"]
    assert len(combos) >= 1
    first = combos[0]
    assert sum(item["price"] for item in first["items"]) < first["total"] <= 350
    item_ids = {i["dish_id"] for i in first["items"]}
    assert "D_PNUT" not in item_ids
    assert {"D_MAIN", "D_SIDE"} == item_ids

    # Tight budget ₹200 excludes ₹300 combo
    tight = client.get("/api/recommendations/combo?max_budget=200", headers=_auth(tok_a)).json()
    assert tight["combos"] == []

    # Delete favorite
    assert client.delete("/api/favorites/D_MAIN", headers=_auth(tok_a)).status_code == 204
    assert {f["dish_id"] for f in client.get("/api/favorites", headers=_auth(tok_a)).json()} == {
        "D_PNUT"
    }
