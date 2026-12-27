"""M2.2 integration tests: order lifecycle, due times, cancellation matrix, worker races."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.core.database import Base, get_db
from app.main import app
from app.models.catalogue import Dish, Restaurant
from app.models.order import Order, OrderEvent
from app.services.lifecycle import advance_due_orders, advance_order_if_due


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _signup(client: TestClient, *, email: str) -> str:
    res = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "diet": "veg",
            "city": "Bengaluru",
            "budget": 5000,
        },
    )
    assert res.status_code == 201, res.text
    return str(res.json()["token"])


def _seed_fixture(db: Session) -> None:
    db.add(
        Restaurant(
            id="R600",
            name="Lifecycle Kitchen",
            city="Bengaluru",
            cuisine="South Indian",
            description="Test kitchen",
            lat=12.9716,
            lng=77.5946,
            rating=4.5,
            open_hours="09:00-23:00",
            is_open=True,
            price_band="mid",
        )
    )
    db.flush()
    db.add(
        Dish(
            id="D600",
            restaurant_id="R600",
            name="Masala Dosa Combo",
            veg_type="veg",
            jain_friendly=False,
            spice_level=2,
            price_paise=30000,
            prep_minutes=15,
            rating=4.7,
            allergens_known=True,
        )
    )
    db.commit()


def _place_test_order(client: TestClient, token: str) -> dict[str, object]:
    r = client.post(
        "/api/cart/items",
        headers=_auth(token),
        json={"dish_id": "D600", "quantity": 1},
    )
    assert r.status_code == 200, r.text
    p = client.post("/api/orders/preview", headers=_auth(token))
    assert p.status_code == 201, p.text
    o = client.post(
        "/api/orders",
        headers=_auth(token),
        json={"confirmation_id": p.json()["confirmation_id"]},
    )
    assert o.status_code == 201, o.text
    return dict(o.json())


def _as_utc(raw: str) -> datetime:
    return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(UTC)


def test_full_lifecycle_progression_and_due_time_gating(
    client: TestClient, db_session: Session
) -> None:
    _seed_fixture(db_session)
    token = _signup(client, email="flow@example.com")
    order = _place_test_order(client, token)
    order_id = str(order["id"])

    assert order["status"] == "PLACED"
    assert order["payment_method"] == "PAY_ON_DELIVERY"
    assert order["payment_status"] == "DUE"
    assert order["balance_due"] == order["total"]
    assert order["can_pay_now"] is True
    assert order["version"] == 1
    assert order["can_cancel"] is True
    assert order["next_transition_at"] is not None
    assert order["delivered_at"] is None

    # Before due time: worker does nothing
    first_due = _as_utc(str(order["next_transition_at"]))
    assert advance_due_orders(db_session, now=first_due - timedelta(seconds=1)) == []

    expected_sequence = ["ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    cur_due = first_due
    for idx, expected_status in enumerate(expected_sequence, start=2):
        transitioned = advance_due_orders(db_session, now=cur_due)
        assert transitioned == [(order_id, expected_status)]

        refreshed = client.get(f"/api/orders/{order_id}", headers=_auth(token)).json()
        assert refreshed["status"] == expected_status
        assert refreshed["version"] == idx
        assert refreshed["can_pay_now"] is (expected_status in ("ACCEPTED", "PREPARING"))
        if expected_status == "DELIVERED":
            assert refreshed["payment_status"] == "COLLECTION_UNVERIFIED"
            assert refreshed["balance_due"] is None
        else:
            assert refreshed["payment_status"] == "DUE"
            assert refreshed["balance_due"] == order["total"]

        # Calling worker again at the exact same timestamp does not skip another step
        assert advance_due_orders(db_session, now=cur_due) == []

        if expected_status == "DELIVERED":
            assert refreshed["can_cancel"] is False
            assert refreshed["next_transition_at"] is None
            assert refreshed["delivered_at"] is not None
        else:
            assert refreshed["can_cancel"] is (expected_status == "ACCEPTED")
            assert refreshed["next_transition_at"] is not None
            cur_due = _as_utc(refreshed["next_transition_at"])

    # Terminal order stays DELIVERED even far in the future
    assert advance_due_orders(db_session, now=cur_due + timedelta(days=1)) == []

    events = client.get(f"/api/orders/{order_id}/events", headers=_auth(token)).json()
    assert [e["seq"] for e in events] == [1, 2, 3, 4, 5]
    assert [e["status"] for e in events] == [
        "PLACED",
        "ACCEPTED",
        "PREPARING",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
    ]


def test_legacy_personal_order_does_not_gain_a_payable_balance(
    client: TestClient, db_session: Session
) -> None:
    _seed_fixture(db_session)
    token = _signup(client, email="legacy-pod@example.com")
    placed = _place_test_order(client, token)
    legacy = db_session.get(Order, placed["id"])
    assert legacy is not None
    legacy.payment_status = None
    db_session.commit()

    order = client.get(f"/api/orders/{legacy.id}", headers=_auth(token)).raise_for_status().json()
    assert order["payment_status"] is None
    assert order["balance_due"] is None
    assert order["can_pay_now"] is False


def test_cancellation_matrix_and_owner_isolation(
    client: TestClient, db_session: Session
) -> None:
    _seed_fixture(db_session)
    token_a = _signup(client, email="cancel_a@example.com")
    token_b = _signup(client, email="cancel_b@example.com")

    # 1. Cancel in PLACED succeeds; worker ignores cancelled order
    o_placed = _place_test_order(client, token_a)
    oid_placed = str(o_placed["id"])
    due_placed = _as_utc(str(o_placed["next_transition_at"]))

    # Foreign user blocked
    assert (
        client.post(f"/api/orders/{oid_placed}/cancel", headers=_auth(token_b)).status_code == 404
    )
    assert (
        client.get(f"/api/orders/{oid_placed}/events", headers=_auth(token_b)).status_code == 404
    )

    c1 = client.post(
        f"/api/orders/{oid_placed}/cancel",
        headers=_auth(token_a),
        json={"reason": "Changed mind"},
    )
    assert c1.status_code == 200, c1.text
    body1 = c1.json()
    assert body1["status"] == "CANCELLED"
    assert body1["payment_status"] == "VOID"
    assert body1["balance_due"] == 0
    assert body1["can_pay_now"] is False
    assert body1["can_cancel"] is False
    assert body1["next_transition_at"] is None
    assert body1["cancelled_at"] is not None
    assert body1["cancellation_reason"] == "Changed mind"

    # Second cancel rejected
    c1_dup = client.post(f"/api/orders/{oid_placed}/cancel", headers=_auth(token_a))
    assert c1_dup.status_code == 409
    assert c1_dup.json()["detail"]["code"] == "ORDER_ALREADY_CANCELLED"

    # Worker never advances cancelled order
    assert advance_due_orders(db_session, now=due_placed + timedelta(hours=1)) == []

    # 2. Cancel in ACCEPTED succeeds
    o_acc = _place_test_order(client, token_a)
    oid_acc = str(o_acc["id"])
    due_acc = _as_utc(str(o_acc["next_transition_at"]))
    assert advance_order_if_due(db_session, oid_acc, now=due_acc) == "ACCEPTED"

    c2 = client.post(f"/api/orders/{oid_acc}/cancel", headers=_auth(token_a))
    assert c2.status_code == 200
    assert c2.json()["status"] == "CANCELLED"
    assert [e["status"] for e in c2.json()["events"]] == ["PLACED", "ACCEPTED", "CANCELLED"]

    # 3. Cancel in PREPARING, OUT_FOR_DELIVERY, DELIVERED rejected
    o_late = _place_test_order(client, token_a)
    oid_late = str(o_late["id"])
    for expected in ["ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]:
        cur = db_session.get(Order, oid_late)
        assert cur is not None and cur.next_transition_at is not None
        due = cur.next_transition_at
        assert advance_order_if_due(db_session, oid_late, now=due) == expected
        if expected != "ACCEPTED":
            rej = client.post(f"/api/orders/{oid_late}/cancel", headers=_auth(token_a))
            assert rej.status_code == 409
            assert rej.json()["detail"]["code"] == "ORDER_NOT_CANCELLABLE"


def test_worker_serialization_no_duplicate_transitions(tmp_path: Path) -> None:
    """Two concurrent workers polling the same due order produce exactly one transition/event."""
    db_file = tmp_path / "lifecycle_race.db"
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
            _seed_fixture(seed_db)

        with TestClient(app) as tc:
            token = _signup(tc, email="worker_race@example.com")
            order = _place_test_order(tc, token)
            order_id = str(order["id"])
            due_time = _as_utc(str(order["next_transition_at"]))

        def _worker_pass(_idx: int) -> list[tuple[str, str]]:
            with SessionLocal() as s:
                return advance_due_orders(s, now=due_time)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(_worker_pass, [0, 1]))

        winners = [r for r in results if r]
        assert winners == [[(order_id, "ACCEPTED")]]

        with SessionLocal() as verify_db:
            refreshed = verify_db.get(Order, order_id)
            assert refreshed is not None
            assert refreshed.status == "ACCEPTED"
            assert refreshed.version == 2
            events = list(
                verify_db.scalars(
                    select(OrderEvent)
                    .where(OrderEvent.order_id == order_id)
                    .order_by(OrderEvent.seq.asc())
                ).all()
            )
            assert [e.seq for e in events] == [1, 2]
            assert [e.status for e in events] == ["PLACED", "ACCEPTED"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_race_worker_vs_cancel_serialized(tmp_path: Path) -> None:
    """Racing ACCEPTED->PREPARING against cancel yields one valid state and sequential events."""
    db_file = tmp_path / "cancel_race.db"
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
            _seed_fixture(seed_db)

        with TestClient(app) as tc:
            token = _signup(tc, email="cancel_race@example.com")
            order = _place_test_order(tc, token)
            order_id = str(order["id"])
            due_1 = _as_utc(str(order["next_transition_at"]))

        with SessionLocal() as s:
            assert advance_order_if_due(s, order_id, now=due_1) == "ACCEPTED"
            o = s.get(Order, order_id)
            assert o is not None and o.next_transition_at is not None
            due_2 = o.next_transition_at

        def _do_advance() -> str | None:
            with SessionLocal() as s:
                return advance_order_if_due(s, order_id, now=due_2)

        def _do_cancel() -> int:
            with TestClient(app) as tc:
                return tc.post(
                    f"/api/orders/{order_id}/cancel",
                    headers=_auth(token),
                ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_adv = pool.submit(_do_advance)
            f_can = pool.submit(_do_cancel)
            adv_res = f_adv.result()
            can_status = f_can.result()

        with SessionLocal() as verify_db:
            final_order = verify_db.get(Order, order_id)
            assert final_order is not None
            assert final_order.version == 3
            events = list(
                verify_db.scalars(
                    select(OrderEvent)
                    .where(OrderEvent.order_id == order_id)
                    .order_by(OrderEvent.seq.asc())
                ).all()
            )
            assert [e.seq for e in events] == [1, 2, 3]

            if can_status == 200:
                assert adv_res is None
                assert final_order.status == "CANCELLED"
                assert final_order.next_transition_at is None
                assert [e.status for e in events] == ["PLACED", "ACCEPTED", "CANCELLED"]
            else:
                assert can_status == 409
                assert adv_res == "PREPARING"
                assert final_order.status == "PREPARING"
                assert [e.status for e in events] == ["PLACED", "ACCEPTED", "PREPARING"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_cancel_and_advance_refresh_stale_identity_map_with_expire_on_commit_false(
    tmp_path: Path,
) -> None:
    """CAS updates must not return stale rows when expire_on_commit=False."""
    db_file = tmp_path / "expire_false.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    ProdStyleSession = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    def _override_get_db():
        db = ProdStyleSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with ProdStyleSession() as seed_db:
            _seed_fixture(seed_db)

        with TestClient(app) as tc:
            token = _signup(tc, email="stale_session@example.com")

            # 1. cancel_order response reflects committed CANCELLED state immediately
            o1 = _place_test_order(tc, token)
            o1_id = str(o1["id"])
            c1 = tc.post(
                f"/api/orders/{o1_id}/cancel",
                headers=_auth(token),
                json={"reason": "No stale PLACED"},
            )
            assert c1.status_code == 200, c1.text
            body = c1.json()
            assert body["status"] == "CANCELLED"
            assert body["version"] == 2
            assert body["can_cancel"] is False
            assert body["next_transition_at"] is None
            assert body["cancelled_at"] is not None
            assert body["cancellation_reason"] == "No stale PLACED"
            assert [e["status"] for e in body["events"]] == ["PLACED", "CANCELLED"]

            # 2. advance_order_if_due expires cached Order in expire_on_commit=False session
            o2 = _place_test_order(tc, token)
            o2_id = str(o2["id"])
            with ProdStyleSession() as worker_db:
                cached = worker_db.get(Order, o2_id)
                assert cached is not None and cached.status == "PLACED"
                assert cached.next_transition_at is not None
                assert advance_order_if_due(worker_db, o2_id, now=cached.next_transition_at) == (
                    "ACCEPTED"
                )
                assert cached.status == "ACCEPTED"
                assert cached.version == 2
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_order_stream_emits_snapshot_events_dedupes_and_isolates_owner(
    client: TestClient, db_session: Session
) -> None:
    _seed_fixture(db_session)
    owner = _signup(client, email="sse-owner@example.com")
    other = _signup(client, email="sse-other@example.com")
    order = _place_test_order(client, owner)
    order_id = str(order["id"])

    # Foreign user gets 404
    foreign = client.get(f"/api/orders/{order_id}/stream?max_seconds=0", headers=_auth(other))
    assert foreign.status_code == 404

    # Initial stream sends snapshot + event 1 + reconnect done
    res = client.get(
        f"/api/orders/{order_id}/stream?after_seq=0&max_seconds=0", headers=_auth(owner)
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    assert "event: snapshot" in res.text
    assert "event: order_event" in res.text
    assert "id: 1" in res.text
    assert '"reason":"reconnect"' in res.text

    # after_seq=1 skips event 1 (no duplicate delivery)
    res_resume = client.get(
        f"/api/orders/{order_id}/stream?after_seq=1&max_seconds=0", headers=_auth(owner)
    )
    assert res_resume.status_code == 200
    assert "event: snapshot" in res_resume.text
    assert "event: order_event" not in res_resume.text

    # Cancel order -> stream emits terminal close immediately
    cancelled = client.post(f"/api/orders/{order_id}/cancel", headers=_auth(owner))
    assert cancelled.status_code == 200
    res_done = client.get(
        f"/api/orders/{order_id}/stream?after_seq=1&max_seconds=10", headers=_auth(owner)
    )
    assert res_done.status_code == 200
    assert "id: 2" in res_done.text
    assert '"status": "CANCELLED"' in res_done.text
    assert '"reason":"terminal"' in res_done.text


async def test_order_stream_closes_immediately_on_logout_revocation(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    import httpx2

    from app.core.database import get_db
    from app.main import app

    _seed_fixture(db_session)
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db_session)
    transport = httpx2.ASGITransport(app=app)

    async with httpx2.AsyncClient(transport=transport, base_url="http://testserver") as http:
        signup = await http.post(
            "/api/auth/signup",
            json={
                "email": "sse-logout@example.com",
                "password": "StrongPassword123!",
                "diet": "veg",
                "allergens": [],
                "city": "Bengaluru",
                "budget": 1000,
            },
        )
        assert signup.status_code == 201
        tok = signup.json()["token"]
        hdr = {"Authorization": f"Bearer {tok}"}
        added = await http.post(
            "/api/cart/items", headers=hdr, json={"dish_id": "D600", "quantity": 1}
        )
        assert added.status_code == 200
        preview = await http.post("/api/orders/preview", headers=hdr, json={})
        assert preview.status_code == 201
        placed = await http.post(
            "/api/orders",
            headers=hdr,
            json={"confirmation_id": preview.json()["confirmation_id"]},
        )
        assert placed.status_code == 201
        order_id = placed.json()["id"]

        chunks: list[str] = []

        async def _consume() -> None:
            async with http.stream(
                "GET", f"/api/orders/{order_id}/stream?after_seq=0&max_seconds=10", headers=hdr
            ) as stream:
                assert stream.status_code == 200
                async for line in stream.aiter_text():
                    chunks.append(line)

        task = asyncio.create_task(_consume())
        await asyncio.sleep(0.1)
        out = await http.post("/api/auth/logout", headers=hdr)
        assert out.status_code == 204
        await asyncio.wait_for(task, timeout=2.0)
        body = "".join(chunks)
        assert '"reason":"unauthorized"' in body


def test_accepted_two_minute_cancel_window_enforced(
    client: TestClient, db_session: Session
) -> None:
    from app.models.identity import User
    from app.services.lifecycle import cancel_order

    _seed_fixture(db_session)
    token = _signup(client, email="cancel-window@example.com")
    order = _place_test_order(client, token)
    oid = str(order["id"])

    # In PLACED: no acceptance countdown yet, still cancellable
    assert order["can_cancel"] is True
    assert order["cancel_expires_at"] is None

    # Advance PLACED -> ACCEPTED
    due_acc = _as_utc(str(order["next_transition_at"]))
    assert advance_order_if_due(db_session, oid, now=due_acc) == "ACCEPTED"
    accepted = client.get(f"/api/orders/{oid}", headers=_auth(token)).json()
    assert accepted["status"] == "ACCEPTED"
    assert accepted["can_cancel"] is True
    expires_at = _as_utc(str(accepted["cancel_expires_at"]))
    assert expires_at == due_acc + timedelta(seconds=120)

    # Default prepare delay keeps the order ACCEPTED for the full 2-minute window
    assert _as_utc(str(accepted["next_transition_at"])) == expires_at

    # At exact deadline (even if still ACCEPTED), cancel_order rejects with 409
    user = db_session.query(User).filter_by(email="cancel-window@example.com").one()
    with pytest.raises(Exception) as exc_info:
        cancel_order(db_session, user, oid, now=expires_at)
    assert getattr(exc_info.value, "status_code", None) == 409
    assert exc_info.value.detail["code"] == "ORDER_NOT_CANCELLABLE"

    # At deadline - 1s, cancellation still succeeds
    cancelled = cancel_order(db_session, user, oid, now=expires_at - timedelta(seconds=1))
    assert cancelled.status == "CANCELLED"
    assert cancelled.can_cancel is False
    assert cancelled.cancel_expires_at is None
