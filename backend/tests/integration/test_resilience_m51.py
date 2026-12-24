"""M5.1 resilience, recovery, adversarial, and invariant verification tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.controller import AgentController, create_session
from app.agent.providers import LLMProviderError
from app.api import auth as auth_api
from app.core.config import settings
from app.models.catalogue import Dish, DishAllergen, Restaurant
from app.models.identity import User
from app.models.order import Order, OrderConfirmation, OrderEvent, OrderItem
from app.services import lifecycle as lifecycle_svc
from scripts.backup_restore_drill import run_drill
from scripts.verify_invariants import verify_database_invariants


def _seed_catalogue(db: Session) -> None:
    if db.get(Restaurant, "R501") is not None:
        return
    r = Restaurant(
        id="R501",
        name="Resilience Cafe",
        city="Bengaluru",
        cuisine="South Indian",
        description="Test restaurant for M5.1 resilience drills.",
        lat=12.9716,
        lng=77.5946,
        rating=4.6,
        open_hours="08:00-23:00",
        is_open=True,
        price_band=2,
    )
    safe_dish = Dish(
        id="D5001",
        restaurant_id="R501",
        name="Plain Idli",
        veg_type="veg",
        jain_friendly=True,
        spice_level=1,
        price_paise=20_000,
        prep_minutes=10,
        rating=4.5,
        allergens_known=True,
    )
    peanut_dish = Dish(
        id="D5002",
        restaurant_id="R501",
        name="Peanut Chutney Dosa",
        veg_type="veg",
        jain_friendly=False,
        spice_level=3,
        price_paise=22_000,
        prep_minutes=12,
        rating=4.4,
        allergens_known=True,
    )
    db.add_all([r, safe_dish, peanut_dish])
    db.flush()
    db.add(DishAllergen(dish_id="D5002", allergen="peanut"))
    db.commit()


def _signup(
    client: TestClient, *, email: str, allergens: list[str] | None = None, budget: int = 1000
) -> tuple[str, str]:
    res = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "diet": "veg",
            "allergens": allergens or [],
            "city": "Bengaluru",
            "budget": budget,
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    return str(data["token"]), str(data["user_id"])


def _add_and_preview(client: TestClient, token: str, dish_id: str = "D5001") -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"}
    add = client.post("/api/cart/items", headers=headers, json={"dish_id": dish_id, "quantity": 1})
    assert add.status_code == 200, add.text
    prev = client.post("/api/orders/preview", headers=headers, json={})
    assert prev.status_code == 201, prev.text
    return dict(prev.json())


def test_interrupted_checkout_write_rolls_back_cleanly(
    client: TestClient, db_session: Session, monkeypatch: Any
) -> None:
    _seed_catalogue(db_session)
    token, uid = _signup(client, email="m51-rollback@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    preview = _add_and_preview(client, token, "D5001")

    real_commit = db_session.commit
    state = {"failed": False}

    def failing_commit_once() -> None:
        if not state["failed"]:
            state["failed"] = True
            raise RuntimeError("simulated disk/connection interruption during commit")
        real_commit()

    monkeypatch.setattr(db_session, "commit", failing_commit_once)
    with pytest.raises(RuntimeError, match="simulated disk/connection interruption"):
        client.post(
            "/api/orders",
            headers=headers,
            json={"confirmation_id": preview["confirmation_id"], "idempotency_key": "idem-m51-1"},
        )
    assert state["failed"] is True

    monkeypatch.setattr(db_session, "commit", real_commit)
    db_session.rollback()

    # Verify zero partial state committed
    assert db_session.scalar(select(func.count()).select_from(Order)) == 0
    assert db_session.scalar(select(func.count()).select_from(OrderItem)) == 0
    assert db_session.scalar(select(func.count()).select_from(OrderEvent)) == 0
    conf = db_session.get(OrderConfirmation, preview["confirmation_id"])
    assert conf is not None and conf.status == "pending"
    cart = client.get("/api/cart", headers=headers).json()
    assert len(cart["items"]) == 1
    assert cart["items"][0]["dish_id"] == "D5001"

    # Retry succeeds cleanly once DB recovers
    ok = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": preview["confirmation_id"], "idempotency_key": "idem-m51-1"},
    )
    assert ok.status_code == 201, ok.text
    order_data = ok.json()
    assert order_data["status"] == "PLACED"
    assert db_session.query(Order).filter(Order.user_id == uid).count() == 1

    invariants = verify_database_invariants(db_session)
    assert invariants["ok"] is True, invariants["violations"]


def test_worker_restart_advances_due_orders_without_duplicates_or_skips(
    client: TestClient, db_session: Session
) -> None:
    _seed_catalogue(db_session)
    token, _ = _signup(client, email="m51-worker@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    preview = _add_and_preview(client, token, "D5001")
    placed = client.post(
        "/api/orders", headers=headers, json={"confirmation_id": preview["confirmation_id"]}
    )
    assert placed.status_code == 201
    oid = placed.json()["id"]

    # Simulate worker down for 5 minutes: next_transition_at is in the past
    order = db_session.get(Order, oid)
    assert order is not None
    past = datetime.now(UTC) - timedelta(minutes=5)
    order.next_transition_at = past
    db_session.commit()

    # Restarted worker advances exactly one step (PLACED -> ACCEPTED)
    step1 = lifecycle_svc.advance_due_orders(db_session, now=datetime.now(UTC))
    assert step1 == [(oid, "ACCEPTED")]

    # Immediate repeat before ACCEPTED due time does nothing
    noop = lifecycle_svc.advance_due_orders(db_session, now=datetime.now(UTC))
    assert noop == []

    # Step through remaining lifecycle to DELIVERED
    expected_sequence = ["PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    now = datetime.now(UTC)
    for expected in expected_sequence:
        now = now + timedelta(minutes=2)
        advanced = lifecycle_svc.advance_due_orders(db_session, now=now)
        assert advanced == [(oid, expected)]

    # Terminal order never advances again
    after_terminal = lifecycle_svc.advance_due_orders(db_session, now=now + timedelta(hours=1))
    assert after_terminal == []

    events = client.get(f"/api/orders/{oid}/events", headers=headers).json()
    assert [e["status"] for e in events] == [
        "PLACED",
        "ACCEPTED",
        "PREPARING",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
    ]
    assert [e["seq"] for e in events] == [1, 2, 3, 4, 5]
    assert verify_database_invariants(db_session)["ok"] is True


def test_eval_token_rate_limit_enforces_429_and_recovers(
    client: TestClient, monkeypatch: Any
) -> None:
    monkeypatch.setattr(settings, "eval_token_rate_limit_per_min", 2)
    with auth_api._eval_requests_lock:
        auth_api._eval_requests.clear()

    try:
        r1 = client.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru"})
        r2 = client.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru"})
        r3 = client.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru"})
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r3.status_code == 429
        assert r3.headers.get("Retry-After") == "60"

        # Simulate elapsed rolling window (> 60s)
        with auth_api._eval_requests_lock:
            auth_api._eval_requests.clear()
        r4 = client.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru"})
        assert r4.status_code == 200
    finally:
        with auth_api._eval_requests_lock:
            auth_api._eval_requests.clear()


def test_sse_stream_reconnect_dedupes_and_isolates_users(
    client: TestClient, db_session: Session
) -> None:
    _seed_catalogue(db_session)
    tok_a, _ = _signup(client, email="m51-sse-a@example.com")
    tok_b, _ = _signup(client, email="m51-sse-b@example.com")
    headers_a = {"Authorization": f"Bearer {tok_a}"}
    headers_b = {"Authorization": f"Bearer {tok_b}"}

    preview = _add_and_preview(client, tok_a, "D5001")
    order = client.post(
        "/api/orders", headers=headers_a, json={"confirmation_id": preview["confirmation_id"]}
    ).json()
    oid = order["id"]

    # Advance once so seq=2 exists, then cancel? No, ACCEPTED is cancellable -> seq=3 CANCELLED
    t = datetime.now(UTC) + timedelta(minutes=2)
    lifecycle_svc.advance_order_if_due(db_session, oid, now=t)
    cancelled = client.post(f"/api/orders/{oid}/cancel", headers=headers_a, json={"reason": "test"})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"

    # Foreign user gets 404 on stream
    foreign = client.get(f"/api/orders/{oid}/stream?max_seconds=0", headers=headers_b)
    assert foreign.status_code == 404

    # Reconnect with after_seq=1 returns only seq 2 and 3, then terminal done
    stream = client.get(f"/api/orders/{oid}/stream?after_seq=1&max_seconds=0", headers=headers_a)
    assert stream.status_code == 200
    body = stream.text
    assert "event: snapshot" in body
    assert "id: 1\n" not in body
    assert "id: 2\n" in body
    assert "id: 3\n" in body
    assert '"reason":"terminal"' in body


def test_stale_quote_matrix_blocks_checkout_and_leaves_state_unchanged(
    client: TestClient, db_session: Session
) -> None:
    _seed_catalogue(db_session)
    token, uid = _signup(client, email="m51-stale@example.com", budget=1000)
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Expired preview
    p_exp = _add_and_preview(client, token, "D5001")
    conf = db_session.get(OrderConfirmation, p_exp["confirmation_id"])
    assert conf is not None
    conf.expires_at = datetime.now(UTC) - timedelta(seconds=10)
    db_session.commit()
    r_exp = client.post(
        "/api/orders", headers=headers, json={"confirmation_id": p_exp["confirmation_id"]}
    )
    assert r_exp.status_code == 409
    assert r_exp.json()["detail"]["code"] == "CONFIRMATION_EXPIRED"

    # 2. Cart mutated after preview
    p_cart = client.post("/api/orders/preview", headers=headers, json={}).json()
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D5001", "quantity": 1})
    r_cart = client.post(
        "/api/orders", headers=headers, json={"confirmation_id": p_cart["confirmation_id"]}
    )
    assert r_cart.status_code == 409
    assert r_cart.json()["detail"]["code"] == "STALE_CART_VERSION"

    # 3. Profile mutated after preview
    p_prof = client.post("/api/orders/preview", headers=headers, json={}).json()
    prof = client.get("/api/profile", headers=headers).json()
    upd = client.put(
        "/api/profile",
        headers=headers,
        json={
            "diet": prof["diet"],
            "allergens": ["peanut"],
            "city": prof["city"],
            "budget": prof["budget"],
            "expected_version": prof["version"],
        },
    )
    assert upd.status_code == 200
    r_prof = client.post(
        "/api/orders", headers=headers, json={"confirmation_id": p_prof["confirmation_id"]}
    )
    assert r_prof.status_code == 409
    assert r_prof.json()["detail"]["code"] == "CONFIRMATION_INVALID"

    # 4. Dish price drifted after preview
    p_price = client.post("/api/orders/preview", headers=headers, json={}).json()
    dish = db_session.get(Dish, "D5001")
    assert dish is not None
    dish.price_paise += 5_000
    db_session.commit()
    r_price = client.post(
        "/api/orders", headers=headers, json={"confirmation_id": p_price["confirmation_id"]}
    )
    assert r_price.status_code == 409
    assert "Price changed" in r_price.json()["detail"]["message"]

    assert db_session.query(Order).filter(Order.user_id == uid).count() == 0
    assert verify_database_invariants(db_session)["ok"] is True


async def test_provider_outage_degrades_gracefully_while_manual_commerce_works(
    client: TestClient, db_session: Session
) -> None:
    _seed_catalogue(db_session)
    token, uid = _signup(client, email="m51-outage@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    user = db_session.get(User, uid)
    assert user is not None
    session = create_session(db_session, user)

    class _DummyMCP:
        async def list_tools(self) -> list[dict[str, Any]]:
            return []

        async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
            raise AssertionError("Should not call MCP when provider fails")

    async def failing_llm(
        messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> Any:
        raise LLMProviderError(
            "http_5xx",
            "nvidia",
            "nvidia/nemotron-3.5-lightning-30b-a3b",
            "Both primary and fallback providers unavailable",
            status_code=503,
        )

    res = await AgentController(llm_fn=failing_llm).run_turn(
        db_session, session, _DummyMCP(), "Order idli"
    )
    assert res.terminated_reason == "provider_error"
    assert res.error is not None
    assert "503" in str(res.error.get("status_code"))

    # Manual commerce remains completely usable during LLM outage
    preview = _add_and_preview(client, token, "D5001")
    order = client.post(
        "/api/orders", headers=headers, json={"confirmation_id": preview["confirmation_id"]}
    )
    assert order.status_code == 201
    assert order.json()["status"] == "PLACED"
    assert verify_database_invariants(db_session)["ok"] is True


def test_direct_mcp_adversarial_rejection_leaves_state_clean(
    client: TestClient, db_session: Session
) -> None:
    _seed_catalogue(db_session)
    tok_a, uid_a = _signup(client, email="m51-mcp-a@example.com", allergens=["peanut"])
    tok_b, _ = _signup(client, email="m51-mcp-b@example.com")

    headers_a = {
        "Authorization": f"Bearer {tok_a}",
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    # Create an order belonging to B
    p_b = _add_and_preview(client, tok_b, "D5001")
    ord_b = client.post(
        "/api/orders",
        headers={"Authorization": f"Bearer {tok_b}"},
        json={"confirmation_id": p_b["confirmation_id"]},
    ).json()

    # A attempts unsafe allergen add_to_cart via /mcp
    r1 = client.post(
        "/mcp",
        headers=headers_a,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "add_to_cart", "arguments": {"dish_id": "D5002", "quantity": 1}},
        },
    ).json()
    assert r1["result"]["isError"] is True
    assert "ALLERGEN_CONFLICT" in json.dumps(r1["result"])

    # A attempts cross-user order status lookup via /mcp
    r2 = client.post(
        "/mcp",
        headers=headers_a,
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "track_order", "arguments": {"order_id": ord_b["id"]}},
        },
    ).json()
    assert r2["result"]["isError"] is True
    assert "NOT_FOUND" in json.dumps(r2["result"])

    # A attempts place_order with B's confirmation_id
    r3 = client.post(
        "/mcp",
        headers=headers_a,
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "place_order",
                "arguments": {"confirmation_id": p_b["confirmation_id"]},
            },
        },
    ).json()
    assert r3["result"]["isError"] is True

    # A's cart and orders remain completely untouched
    cart_a = client.get("/api/cart", headers={"Authorization": f"Bearer {tok_a}"}).json()
    assert cart_a["items"] == []
    assert db_session.query(Order).filter(Order.user_id == uid_a).count() == 0
    assert verify_database_invariants(db_session)["ok"] is True


def test_backup_restore_drill_and_invariant_corruption_detection(
    client: TestClient, db_session: Session
) -> None:
    drill = run_drill()
    assert drill["ok"] is True
    assert drill["counts_match"] is True
    assert drill["alembic_revision_match"] is True
    assert drill["invalidated_pending_confirmations"] == 1
    assert drill["invalidated_agent_sessions"] == 1
    assert drill["post_restore"]["violation_count"] == 0

    # Verify invariant checker catches deliberate corruption (M5 interview drill)
    _seed_catalogue(db_session)
    token, _ = _signup(client, email="m51-corrupt@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    preview = _add_and_preview(client, token, "D5001")
    placed = client.post(
        "/api/orders", headers=headers, json={"confirmation_id": preview["confirmation_id"]}
    ).json()

    order = db_session.get(Order, placed["id"])
    assert order is not None
    order.total_paise = 99_999
    order.status = "CANCELLED"
    order.next_transition_at = datetime.now(UTC) + timedelta(minutes=5)
    db_session.commit()

    report = verify_database_invariants(db_session)
    assert report["ok"] is False
    checks = {v["check"] for v in report["violations"]}
    assert "order_totals_match_items" in checks
    assert "terminal_orders_no_next_transition" in checks
    assert "order_status_matches_last_event" in checks
