"""M2.1 integration tests: checkout previews, rejections, high-value gate, concurrency, recovery."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.core.database import Base, get_db
from app.main import app
from app.models.catalogue import Dish, Restaurant
from app.models.order import Order, OrderConfirmation, PaymentTransaction


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _signup(
    client: TestClient,
    *,
    email: str,
    diet: str = "veg",
    budget: int | None = 5000,
    city: str = "Bengaluru",
) -> tuple[str, str]:
    res = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "diet": diet,
            "city": city,
            "budget": budget,
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    return body["token"], body["user_id"]


def _seed_checkout_fixture(db: Session) -> None:
    db.add(
        Restaurant(
            id="R500",
            name="Royal Kitchen",
            city="Bengaluru",
            cuisine="North Indian",
            description="Untrusted text",
            lat=12.9716,
            lng=77.5946,
            rating=4.6,
            open_hours="09:00-23:00",
            is_open=True,
            price_band="mid",
        )
    )
    db.flush()
    db.add_all(
        [
            Dish(
                id="D500",
                restaurant_id="R500",
                name="Paneer Thali",
                veg_type="veg",
                jain_friendly=True,
                spice_level=2,
                price_paise=50000,  # ₹500
                prep_minutes=15,
                rating=4.6,
                allergens_known=True,
            ),
            Dish(
                id="D501",
                restaurant_id="R500",
                name="Grand Feast Platter",
                veg_type="veg",
                jain_friendly=True,
                spice_level=3,
                price_paise=197500,  # Delivery and platform fees bring the total to ₹2,000
                prep_minutes=25,
                rating=4.8,
                allergens_known=True,
            ),
            Dish(
                id="D502",
                restaurant_id="R500",
                name="Luxury Banquet",
                veg_type="veg",
                jain_friendly=True,
                spice_level=2,
                price_paise=197600,  # A ₹1 difference crosses the approval threshold
                prep_minutes=30,
                rating=4.9,
                allergens_known=True,
            ),
        ]
    )
    db.commit()


def test_happy_path_checkout_finalizes_cart_and_creates_immutable_order(
    client: TestClient, db_session: Session
) -> None:
    _seed_checkout_fixture(db_session)
    token, _ = _signup(client, email="buyer@example.com")

    cart = client.post(
        "/api/cart/items",
        headers=_auth(token),
        json={"dish_id": "D500", "quantity": 2},
    ).json()
    assert cart["subtotal"] == 1000
    pre_version = cart["version"]

    preview_res = client.post("/api/orders/preview", headers=_auth(token))
    assert preview_res.status_code == 201, preview_res.text
    preview = preview_res.json()
    assert preview["total"] == cart["total"] == 1025
    assert preview["pricing"] == cart["pricing"] == {
        "delivery_fee": 20, "platform_fee": 5, "tax": 0, "delivery_fee_estimated": True,
    }
    assert preview["high_value_required"] is False
    assert preview["approval_url"] is None
    assert preview["cart_version"] == pre_version

    order_res = client.post(
        "/api/orders",
        headers=_auth(token),
        json={"confirmation_id": preview["confirmation_id"], "idempotency_key": "key-1"},
    )
    assert order_res.status_code == 201, order_res.text
    order = order_res.json()
    assert order["status"] == "PLACED"
    assert order["total"] == 1025
    assert order["pricing"] == preview["pricing"]
    assert len(order["items"]) == 1
    assert order["items"][0]["dish_id"] == "D500"
    assert order["items"][0]["quantity"] == 2
    assert len(order["events"]) == 1
    assert order["events"][0]["event_type"] == "PLACED"

    # Cart finalized: empty & version bumped
    after_cart = client.get("/api/cart", headers=_auth(token)).json()
    assert after_cart["items"] == []
    assert after_cart["total"] == 0
    assert after_cart["restaurant_id"] is None
    assert after_cart["version"] == pre_version + 1

    # Idempotent retry recovers exact same order (lost-response recovery)
    retry_res = client.post(
        "/api/orders",
        headers=_auth(token),
        json={"confirmation_id": preview["confirmation_id"], "idempotency_key": "key-1"},
    )
    assert retry_res.status_code == 201
    assert retry_res.json()["id"] == order["id"]

    # Replay without idempotency key fails with CONFIRMATION_CONSUMED + recovery order_id
    replay_res = client.post(
        "/api/orders",
        headers=_auth(token),
        json={"confirmation_id": preview["confirmation_id"]},
    )
    assert replay_res.status_code == 409
    assert replay_res.json()["detail"]["code"] == "CONFIRMATION_CONSUMED"
    assert replay_res.json()["detail"]["order_id"] == order["id"]


def test_checkout_rejection_matrix(client: TestClient, db_session: Session) -> None:
    _seed_checkout_fixture(db_session)
    token_a, _ = _signup(client, email="owner_a@example.com")
    token_b, _ = _signup(client, email="owner_b@example.com")

    # Missing confirmation
    r = client.post("/api/orders", headers=_auth(token_a), json={"confirmation_id": "conf_missing"})
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "CONFIRMATION_INVALID"

    # Setup item & preview for Alice
    client.post("/api/cart/items", headers=_auth(token_a), json={"dish_id": "D500", "quantity": 1})
    p1 = client.post("/api/orders/preview", headers=_auth(token_a)).json()

    # Foreign confirmation (Bob cannot use Alice's confirmation)
    r = client.post(
        "/api/orders", headers=_auth(token_b), json={"confirmation_id": p1["confirmation_id"]}
    )
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "CONFIRMATION_INVALID"

    # Expired confirmation
    conf = db_session.get(OrderConfirmation, p1["confirmation_id"])
    assert conf is not None
    conf.expires_at = datetime.now(UTC) - timedelta(seconds=10)
    db_session.commit()
    r = client.post(
        "/api/orders", headers=_auth(token_a), json={"confirmation_id": p1["confirmation_id"]}
    )
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "CONFIRMATION_EXPIRED"

    # Modified cart invalidates preview
    p2 = client.post("/api/orders/preview", headers=_auth(token_a)).json()
    client.post("/api/cart/items", headers=_auth(token_a), json={"dish_id": "D500", "quantity": 1})
    r = client.post(
        "/api/orders", headers=_auth(token_a), json={"confirmation_id": p2["confirmation_id"]}
    )
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "STALE_CART_VERSION"

    # Modified profile invalidates preview
    p3 = client.post("/api/orders/preview", headers=_auth(token_a)).json()
    client.put("/api/profile", headers=_auth(token_a), json={"display_name": "Alice Updated"})
    r = client.post(
        "/api/orders", headers=_auth(token_a), json={"confirmation_id": p3["confirmation_id"]}
    )
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "CONFIRMATION_INVALID"

    # Restaurant closed after preview rejects without consuming cart
    p4 = client.post("/api/orders/preview", headers=_auth(token_a)).json()
    rest = db_session.get(Restaurant, "R500")
    assert rest is not None
    rest.is_open = False
    db_session.commit()
    r = client.post(
        "/api/orders", headers=_auth(token_a), json={"confirmation_id": p4["confirmation_id"]}
    )
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "RESTAURANT_CLOSED"
    rest.is_open = True
    db_session.commit()

    # Price changed after preview rejects without consuming cart
    dish = db_session.get(Dish, "D500")
    assert dish is not None
    dish.price_paise = 55000
    db_session.commit()
    r = client.post(
        "/api/orders", headers=_auth(token_a), json={"confirmation_id": p4["confirmation_id"]}
    )
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "CONFIRMATION_INVALID"

    # No orders were created
    assert len(db_session.scalars(select(Order)).all()) == 0
    assert len(client.get("/api/cart", headers=_auth(token_a)).json()["items"]) == 1


def test_exact_2000_ordinary_and_above_2000_high_value_gate(
    client: TestClient, db_session: Session
) -> None:
    _seed_checkout_fixture(db_session)
    token_a, _ = _signup(client, email="hv_a@example.com", budget=5000)
    token_b, _ = _signup(client, email="hv_b@example.com", budget=5000)

    # Exact ₹2,000 follows ordinary checkout
    client.post("/api/cart/items", headers=_auth(token_a), json={"dish_id": "D501", "quantity": 1})
    p_exact = client.post("/api/orders/preview", headers=_auth(token_a)).json()
    assert p_exact["total"] == 2000
    assert p_exact["high_value_required"] is False
    ok_exact = client.post(
        "/api/orders", headers=_auth(token_a), json={"confirmation_id": p_exact["confirmation_id"]}
    )
    assert ok_exact.status_code == 201

    # ₹2,001 requires explicit second approval
    client.post("/api/cart/items", headers=_auth(token_a), json={"dish_id": "D502", "quantity": 1})
    p_hv = client.post("/api/orders/preview", headers=_auth(token_a)).json()
    assert p_hv["total"] == 2001
    assert p_hv["high_value_required"] is True
    assert p_hv["high_value_approved"] is False
    assert p_hv["approval_url"] == f"/api/orders/confirmations/{p_hv['confirmation_id']}/approve"

    blocked = client.post(
        "/api/orders", headers=_auth(token_a), json={"confirmation_id": p_hv["confirmation_id"]}
    )
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "HIGH_VALUE_APPROVAL_REQUIRED"

    # Foreign user cannot approve Alice's high-value quote
    foreign_approve = client.post(p_hv["approval_url"], headers=_auth(token_b))
    assert foreign_approve.status_code == 404

    # Owner approves explicitly, then checkout succeeds
    approved = client.post(p_hv["approval_url"], headers=_auth(token_a))
    assert approved.status_code == 200
    assert approved.json()["high_value_approved"] is True

    placed = client.post(
        "/api/orders", headers=_auth(token_a), json={"confirmation_id": p_hv["confirmation_id"]}
    )
    assert placed.status_code == 201
    assert placed.json()["high_value_approved"] is True


def test_race_two_distinct_previews_same_cart_version(tmp_path: Path) -> None:
    """M2 drill: racing two distinct confirmation IDs on the same cart creates only one order."""
    db_file = tmp_path / "checkout_race.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )

    @event.listens_for(engine, "connect")
    def _set_pragma(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def _override_get_db():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with SessionLocal() as seed_db:
            _seed_checkout_fixture(seed_db)

        with TestClient(app) as setup_client:
            token, _ = _signup(setup_client, email="racer@example.com")
            setup_client.post(
                "/api/cart/items",
                headers=_auth(token),
                json={"dish_id": "D500", "quantity": 1},
            )
            p1 = setup_client.post("/api/orders/preview", headers=_auth(token)).json()
            p2 = setup_client.post("/api/orders/preview", headers=_auth(token)).json()
            assert p1["confirmation_id"] != p2["confirmation_id"]
            assert p1["cart_version"] == p2["cart_version"]

        def _place(cid: str) -> int:
            with TestClient(app) as tc:
                return tc.post(
                    "/api/orders",
                    headers=_auth(token),
                    json={"confirmation_id": cid},
                ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            cids = [p1["confirmation_id"], p2["confirmation_id"]]
            statuses = sorted(list(pool.map(_place, cids)))

        assert statuses == [201, 409]

        with SessionLocal() as verify_db:
            orders = list(verify_db.scalars(select(Order)).all())
            assert len(orders) == 1
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_order_history_owner_isolation(client: TestClient, db_session: Session) -> None:
    _seed_checkout_fixture(db_session)
    token_a, _ = _signup(client, email="hist_a@example.com")
    token_b, _ = _signup(client, email="hist_b@example.com")

    client.post("/api/cart/items", headers=_auth(token_a), json={"dish_id": "D500", "quantity": 1})
    p = client.post("/api/orders/preview", headers=_auth(token_a)).json()
    order = client.post(
        "/api/orders", headers=_auth(token_a), json={"confirmation_id": p["confirmation_id"]}
    ).json()

    assert len(client.get("/api/orders", headers=_auth(token_a)).json()) == 1
    assert client.get("/api/orders", headers=_auth(token_b)).json() == []
    assert client.get(f"/api/orders/{order['id']}", headers=_auth(token_b)).status_code == 404

def test_simulated_cart_payment_is_atomic_and_owner_scoped(
    client: TestClient, db_session: Session
) -> None:
    _seed_checkout_fixture(db_session)
    token, _ = _signup(client, email="sim-cart@example.com")
    foreign, _ = _signup(client, email="sim-foreign@example.com")
    headers = _auth(token)
    cart = client.post("/api/cart/items", headers=headers, json={"dish_id": "D500"}).json()
    quote = client.post("/api/orders/preview", headers=headers).json()
    request = {"source": "CART", "confirmation_id": quote["confirmation_id"]}
    payment_url = "/api/payments/confirm"
    injected = client.post(payment_url, headers=headers, json={**request, "amount": 1})
    assert injected.status_code == 422
    assert client.post(payment_url, headers=_auth(foreign), json=request).status_code == 404
    assert db_session.query(Order).count() == 0

    receipt = client.post(payment_url, headers=headers, json=request).raise_for_status().json()
    order = receipt["order"]
    assert receipt["status"] == "SUCCEEDED" and receipt["mode"] == "SIMULATED"
    assert receipt["amount"] == cart["total"] == order["total"]
    assert order["payment_method"] == "SIMULATED_ONLINE" and order["payment_status"] == "PAID"
    assert order["balance_due"] == 0 and order["can_pay_now"] is False
    assert client.get("/api/cart", headers=headers).json()["items"] == []
    assert client.post(payment_url, headers=headers, json=request).json()["id"] == receipt["id"]
    receipt_url = f"/api/payments/orders/{order['id']}"
    assert client.get(receipt_url, headers=_auth(foreign)).status_code == 404
    assert client.get(receipt_url, headers=headers).json()["id"] == receipt["id"]
    assert db_session.query(Order).count() == db_session.query(PaymentTransaction).count() == 1

    cancelled = client.post(f"/api/orders/{order['id']}/cancel", headers=headers).json()
    assert cancelled["payment_status"] == "REVERSED"
    reversed_receipt = client.get(receipt_url, headers=headers).json()
    assert reversed_receipt["status"] == "REVERSED"
    assert reversed_receipt["reversed_at"] is not None


def test_pod_simulation_rechecks_eligibility_and_recovers_retries(
    client: TestClient, db_session: Session
) -> None:
    _seed_checkout_fixture(db_session)
    token, _ = _signup(client, email="sim-pod@example.com")
    headers = _auth(token)

    def place() -> dict:
        client.post("/api/cart/items", headers=headers, json={"dish_id": "D500"}).raise_for_status()
        quote = client.post("/api/orders/preview", headers=headers).raise_for_status().json()
        return client.post(
            "/api/orders", headers=headers, json={"confirmation_id": quote["confirmation_id"]}
        ).raise_for_status().json()

    order = place()
    request = {"source": "POD", "order_id": order["id"]}
    assert client.get(f"/api/payments/orders/{order['id']}", headers=headers).status_code == 404
    response = client.post("/api/payments/confirm", headers=headers, json=request)
    receipt = response.raise_for_status().json()
    assert receipt["source"] == "POD" and receipt["amount"] == order["balance_due"]
    assert receipt["order"]["id"] == order["id"]
    assert receipt["order"]["version"] == order["version"] + 1
    assert receipt["order"]["payment_status"] == "PAID"
    replay = client.post("/api/payments/confirm", headers=headers, json=request)
    assert replay.json()["id"] == receipt["id"]
    assert db_session.query(Order).count() == db_session.query(PaymentTransaction).count() == 1

    dispatched = place()
    row = db_session.get(Order, dispatched["id"])
    assert row is not None
    row.status = "OUT_FOR_DELIVERY"
    db_session.commit()
    rejected = client.post(
        "/api/payments/confirm", headers=headers, json={"source": "POD", "order_id": row.id}
    )
    assert rejected.status_code == 409
    assert rejected.json()["detail"]["code"] == "PAYMENT_NOT_AVAILABLE"
    assert db_session.query(PaymentTransaction).count() == 1


def test_simulated_checkout_preserves_high_value_and_stale_quote_checks(
    client: TestClient, db_session: Session
) -> None:
    _seed_checkout_fixture(db_session)
    token, _ = _signup(client, email="sim-high-value@example.com")
    headers = _auth(token)
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D502"}).raise_for_status()
    quote = client.post("/api/orders/preview", headers=headers).raise_for_status().json()
    request = {"source": "CART", "confirmation_id": quote["confirmation_id"]}
    pay = "/api/payments/confirm"
    assert client.post(pay, headers=headers, json=request).status_code == 403
    client.post(quote["approval_url"], headers=headers).raise_for_status()
    client.delete("/api/cart", headers=headers).raise_for_status()
    assert client.post(pay, headers=headers, json=request).status_code == 409
    assert db_session.query(Order).count() == db_session.query(PaymentTransaction).count() == 0
