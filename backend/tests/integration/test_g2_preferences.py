"""G2 past-order preference memory & E2.6a time-of-day integration tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.catalogue import Dish, DishAllergen, Restaurant
from app.models.identity import User
from app.models.order import Order
from app.services import preferences as pref_svc
from app.services.lifecycle import advance_order_if_due
from scripts.seed_catalogue import seed_from_dir

DATASET_DIR = Path(__file__).resolve().parents[3] / "data" / "raw" / "twiggy_genie_v1"


def _seed_mini(db: Session) -> None:
    if db.get(Restaurant, "R901") is not None:
        return
    db.add(
        Restaurant(
            id="R901",
            name="Meghana Demo",
            city="Bengaluru",
            cuisine="South Indian",
            description="Safe demo",
            lat=12.9716,
            lng=77.5946,
            rating=4.6,
            open_hours="08:00-23:00",
            is_open=True,
            price_band="2",
        )
    )
    db.add_all(
        [
            Dish(
                id="D901",
                restaurant_id="R901",
                name="Masala Dosa",
                veg_type="veg",
                jain_friendly=False,
                spice_level=2,
                price_paise=18000,
                prep_minutes=12,
                rating=4.7,
                allergens_known=True,
            ),
            Dish(
                id="D902",
                restaurant_id="R901",
                name="Peanut Chutney Thali",
                veg_type="veg",
                jain_friendly=False,
                spice_level=3,
                price_paise=24000,
                prep_minutes=15,
                rating=4.5,
                allergens_known=True,
            ),
        ]
    )
    db.add(DishAllergen(dish_id="D902", allergen="peanut"))
    db.commit()


def _place_order(client: TestClient, token: str, dish_id: str) -> str:
    h = {"Authorization": f"Bearer {token}"}
    add = client.post("/api/cart/items", headers=h, json={"dish_id": dish_id, "quantity": 1})
    assert add.status_code == 200
    prev = client.post("/api/orders/preview", headers=h, json={})
    assert prev.status_code == 201
    cid = prev.json()["confirmation_id"]
    ord_resp = client.post("/api/orders", headers=h, json={"confirmation_id": cid})
    assert ord_resp.status_code == 201
    return str(ord_resp.json()["id"])


def test_g2_fresh_user_empty_memory_and_time_bucket(
    db_session: Session, client: TestClient
) -> None:
    _seed_mini(db_session)
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    ).json()["token"]

    r = client.get(
        "/api/recommendations?time_bucket=morning",
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["has_order_history"] is False
    assert body["usual_orders"] == []
    assert body["time_bucket"] == "morning"
    assert any(p["dish_id"] == "D901" for p in body["time_of_day_picks"])


def test_g2_usual_order_isolation_and_allergy_recheck(
    db_session: Session, client: TestClient
) -> None:
    _seed_mini(db_session)
    tok_a = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    ).json()["token"]
    tok_b = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    ).json()["token"]

    delivered_id = _place_order(client, tok_a, "D902")
    cancelled_id = _place_order(client, tok_a, "D901")
    headers = {"Authorization": f"Bearer {tok_a}"}
    assert (
        client.post(
            f"/api/orders/{cancelled_id}/cancel",
            headers=headers,
            json={"reason": "test"},
        ).status_code
        == 200
    )

    order = db_session.get(Order, delivered_id)
    assert order is not None
    owner = db_session.get(User, order.user_id)
    assert owner is not None
    for status, next_status in (
        ("PLACED", "ACCEPTED"),
        ("ACCEPTED", "PREPARING"),
        ("PREPARING", "OUT_FOR_DELIVERY"),
        ("OUT_FOR_DELIVERY", "DELIVERED"),
    ):
        assert order.status == status
        pending = client.get("/api/recommendations?include_weather=false", headers=headers)
        assert pending.status_code == 200
        assert pending.json()["total_past_orders"] == 0
        assert pending.json()["usual_orders"] == []
        assert pref_svc.get_prompt_memory_summary(db_session, owner) == []
        assert order.next_transition_at is not None
        assert advance_order_if_due(db_session, delivered_id, now=order.next_transition_at) == (
            next_status
        )

    ra = client.get("/api/recommendations?include_weather=false", headers=headers)
    assert ra.status_code == 200
    data_a = ra.json()
    assert data_a["total_past_orders"] == 1
    assert [u["dish_id"] for u in data_a["usual_orders"]] == ["D902"]
    assert "Meghana Demo" in data_a["usual_orders"][0]["prompt_hint"]
    assert pref_svc.get_prompt_memory_summary(db_session, owner)[0]["dish_id"] == "D902"

    # User B MUST NOT see User A's preference memory
    rb = client.get("/api/recommendations", headers={"Authorization": f"Bearer {tok_b}"})
    assert rb.status_code == 200
    assert rb.json()["has_order_history"] is False
    assert rb.json()["usual_orders"] == []

    # After User A adds peanut allergen, D902 must be filtered out on recheck!
    prof = client.get("/api/profile", headers={"Authorization": f"Bearer {tok_a}"}).json()
    upd = client.put(
        "/api/profile",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"allergens": ["peanut"], "expected_version": prof["version"]},
    )
    assert upd.status_code == 200
    ra2 = client.get("/api/recommendations", headers={"Authorization": f"Bearer {tok_a}"}).json()
    assert ra2["usual_orders"] == []
    assert ra2["filtered_out_count"] == 1


def test_ist_time_bucket_mapping() -> None:
    # UTC -> IST (+05:30): 01:30, 06:00, 09:30, 13:30, 18:30, 22:30
    fn = pref_svc.resolve_ist_time_bucket
    assert fn(datetime(2026, 12, 26, 20, 0, tzinfo=UTC)) == "late_night"
    assert fn(datetime(2026, 12, 26, 0, 30, tzinfo=UTC)) == "early_morning"
    assert fn(datetime(2026, 12, 26, 4, 0, tzinfo=UTC)) == "morning"
    assert fn(datetime(2026, 12, 26, 8, 0, tzinfo=UTC)) == "afternoon"
    assert fn(datetime(2026, 12, 26, 13, 0, tzinfo=UTC)) == "evening"
    assert fn(datetime(2026, 12, 26, 17, 0, tzinfo=UTC)) == "night"


def test_g2_full_dataset_time_of_day_respects_policy(
    db_session: Session, client: TestClient
) -> None:
    if not DATASET_DIR.exists():
        return
    seed_from_dir(db_session, DATASET_DIR)
    resp_tok = client.post(
        "/api/eval/token",
        json={"diet": "jain", "allergens": ["dairy"], "city": "Mumbai", "budget": 350},
    )
    assert resp_tok.status_code == 200
    u = db_session.query(User).order_by(User.created_at.desc()).first()
    assert u is not None
    resp = pref_svc.get_recommendations(db_session, u, time_bucket="afternoon")
    for pick in resp.time_of_day_picks:
        assert pick.veg_type == "veg"
        assert pick.jain_friendly is True
        assert "dairy" not in pick.allergens
        assert pick.current_price <= 350
