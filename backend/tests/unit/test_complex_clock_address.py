"""Tests for serving clock cycle, multi-address API/tool, BUDGET_EXCEEDED math, and planner."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.agent.controller import AgentController, create_session
from app.agent.planner import analyze_turn_request
from app.agent.policy import validate_tool_arguments
from app.agent.providers import LLMResponse, LLMUsage, ToolCall
from app.core.config import settings
from app.models.catalogue import Dish, Restaurant
from app.models.identity import User
from app.services.policy import evaluate_serving_window
from tests.integration.test_agent_orchestration import _TestClientMCPAdapter

_IST = timezone(timedelta(hours=5, minutes=30))


def _seed_clock_fixture(db: Session) -> None:
    db.add_all(
        [
            Restaurant(
                id="RC01",
                name="Daytime Cafe",
                city="Bengaluru",
                cuisine="Chinese",
                description="untrusted",
                lat=12.9716,
                lng=77.5946,
                rating=4.5,
                open_hours="10:00-23:00",
                is_open=True,
                price_band="mid",
            ),
            Restaurant(
                id="RC02",
                name="Night Owl Kitchen",
                city="Bengaluru",
                cuisine="Chinese",
                description="untrusted",
                lat=12.9716,
                lng=77.5946,
                rating=4.4,
                open_hours="18:00-02:00",
                is_open=True,
                price_band="mid",
            ),
        ]
    )
    db.flush()
    db.add_all(
        [
            Dish(
                id="DC01",
                restaurant_id="RC01",
                name="Veg Hakka Noodles",
                veg_type="veg",
                jain_friendly=False,
                spice_level=1,
                price_paise=28600,
                prep_minutes=20,
                rating=4.6,
                allergens_known=True,
            ),
            Dish(
                id="DC02",
                restaurant_id="RC02",
                name="Midnight Noodles",
                veg_type="veg",
                jain_friendly=False,
                spice_level=2,
                price_paise=22000,
                prep_minutes=20,
                rating=4.3,
                allergens_known=True,
            ),
        ]
    )
    db.commit()


def _signup(client: TestClient, email: str = "clock@example.com") -> str:
    resp = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "display_name": "Clock User",
            "diet": "veg",
            "allergens": [],
            "city": "Bengaluru",
            "budget": 500,
            "delivery_address": "12 MG Road",
        },
    )
    assert resp.status_code == 201
    return str(resp.json()["token"])


def test_serving_clock_normal_and_overnight_windows(db_session: Session) -> None:
    _seed_clock_fixture(db_session)
    day = db_session.get(Restaurant, "RC01")
    night = db_session.get(Restaurant, "RC02")
    assert day is not None and night is not None

    # 22:45 IST -> day is CLOSING_SOON (15m left); night is OPEN
    s_day_soon = evaluate_serving_window(
        day, now=datetime(2026, 12, 27, 22, 45, tzinfo=_IST), eta_minutes=25
    )
    assert s_day_soon.is_serving is True
    assert s_day_soon.serving_status == "CLOSING_SOON"
    assert s_day_soon.minutes_until_close == 15
    assert s_day_soon.closing_warning is not None
    assert "may pass closing time" in s_day_soon.closing_warning

    # 23:30 IST -> day CLOSED_FOR_HOURS (opens 10:00); night OPEN
    s_day_closed = evaluate_serving_window(day, now=datetime(2026, 12, 27, 23, 30, tzinfo=_IST))
    assert s_day_closed.is_serving is False
    assert s_day_closed.serving_status == "CLOSED_FOR_HOURS"
    assert s_day_closed.opens_at == "10:00"

    s_night_open = evaluate_serving_window(night, now=datetime(2026, 12, 27, 23, 30, tzinfo=_IST))
    assert s_night_open.is_serving is True
    assert s_night_open.serving_status == "OPEN"

    # 01:45 IST -> night CLOSING_SOON (15m left)
    s_night_soon = evaluate_serving_window(night, now=datetime(2026, 12, 28, 1, 45, tzinfo=_IST))
    assert s_night_soon.is_serving is True
    assert s_night_soon.serving_status == "CLOSING_SOON"
    assert s_night_soon.minutes_until_close == 15

    # Manual close overrides open hours
    day.is_open = False
    s_manual = evaluate_serving_window(day, now=datetime(2026, 12, 27, 13, 0, tzinfo=_IST))
    assert s_manual.is_serving is False
    assert s_manual.serving_status == "CLOSED_MANUAL"


def test_discovery_respects_serving_clock_override(
    client: TestClient, db_session: Session, monkeypatch: Any
) -> None:
    _seed_clock_fixture(db_session)
    token = _signup(client, "clock-disc@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # At 23:30 IST only Night Owl Kitchen (18:00-02:00) is open
    monkeypatch.setattr(settings, "serving_clock_iso", "2026-12-27T23:30:00+05:30")
    res = client.get("/api/restaurants", headers=headers)
    assert res.status_code == 200
    ids = [r["id"] for r in res.json()["restaurants"]]
    assert ids == ["RC02"]

    # Daytime Cafe menu marks items ineligible with reopen time
    menu = client.get("/api/restaurants/RC01/menu", headers=headers).json()
    assert menu["restaurant"]["serving_status"] == "CLOSED_FOR_HOURS"
    assert menu["restaurant"]["opens_at"] == "10:00"
    assert all(d["error_code"] == "RESTAURANT_CLOSED" for d in menu["dishes"])


def test_budget_exceeded_returns_max_affordable_quantity(
    client: TestClient, db_session: Session
) -> None:
    _seed_clock_fixture(db_session)
    token = _signup(client, "budget-math@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    res = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": "DC01", "quantity": 2},
    )
    assert res.status_code == 409
    detail = res.json()["detail"]
    assert detail["code"] == "BUDGET_EXCEEDED"
    assert detail["projected_total"] == 572
    assert detail["authorized_budget"] == 500
    assert detail["unit_price"] == 286
    assert detail["requested_quantity"] == 2
    assert detail["max_affordable_quantity"] == 1
    assert "Only 1 ×" in detail["suggestion"]


def test_multi_address_crud_and_order_summary(
    client: TestClient, db_session: Session
) -> None:
    _seed_clock_fixture(db_session)
    token = _signup(client, "addr-crud@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # Initial signup address is listed
    initial = client.get("/api/addresses", headers=headers).json()
    assert len(initial) == 1
    assert initial[0]["label"] == "Home"
    home_id = initial[0]["id"]
    prof_v1 = client.get("/api/profile", headers=headers).json()["version"]

    # Add Office address (becomes default, bumps profile version)
    added = client.post(
        "/api/addresses",
        headers=headers,
        json={"label": "Office", "address_line": "88 Church Street", "set_default": True},
    )
    assert added.status_code == 201
    office_id = added.json()["id"]
    prof_v2 = client.get("/api/profile", headers=headers).json()
    assert prof_v2["version"] == prof_v1 + 1
    assert prof_v2["delivery_address_label"] == "Office"
    assert prof_v2["delivery_address"] == "88 Church Street"

    # Preview uses active address label + line
    assert (
        client.post("/api/cart/items", headers=headers, json={"dish_id": "DC01", "quantity": 1})
        .status_code
        == 200
    )
    quote = client.post("/api/orders/preview", headers=headers, json={}).json()
    assert "Office — 88 Church Street, Bengaluru" in quote["address_summary"]

    # Switch back to Home
    switched = client.post(f"/api/addresses/{home_id}/default", headers=headers)
    assert switched.status_code == 200
    assert switched.json()["is_default"] is True

    # Delete Home -> Office promoted back to default
    remaining = client.delete(f"/api/addresses/{home_id}", headers=headers).json()
    assert len(remaining) == 1
    assert remaining[0]["id"] == office_id
    assert remaining[0]["is_default"] is True


def test_planner_decomposes_complex_prompt() -> None:
    prompt = (
        "nvm delete that group, then find me hakka noodle, best one available; "
        "order two servings of it; then make a group order of name super duper, "
        "share the link, then add 1 serving of that same item in my cart there"
    )
    plan = analyze_turn_request(
        prompt,
        profile_budget=500,
        active_groups=[{"id": "grp_1", "title": "super super"}],
        saved_addresses=[{"label": "Home"}, {"label": "Office"}],
        serving_clock_ist="22:45",
    )
    kinds = [t.kind for t in plan.tasks]
    assert plan.is_compound is True
    assert "group_cancel" in kinds
    assert "search_dish" in kinds
    assert "cart_order" in kinds
    assert "group_create" in kinds
    assert "group_add_item" in kinds
    assert plan.requested_quantity == 2
    block = plan.to_prompt_block()
    assert "super duper" in block
    assert "NEVER silently downgrade" in block
    assert "22:45 IST" in block


async def test_controller_compound_turn_cancels_creates_addresses_and_keeps_reply(
    client: TestClient, db_session: Session
) -> None:
    _seed_clock_fixture(db_session)
    token = _signup(client, "compound@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    user = db_session.query(User).filter(User.email == "compound@example.com").one()

    # /mcp contract remains exact 8 tools
    mcp_probe = client.get("/mcp", headers=headers).json()
    assert len(mcp_probe["tools"]) == 8
    assert "manage_address" not in mcp_probe["tools"]
    assert "manage_group_order" not in mcp_probe["tools"]

    old_grp = client.post("/api/groups", headers=headers, json={"title": "super super"}).json()

    # Validator sanity
    ok_bad, _ = validate_tool_arguments("manage_address", {"action": "select"})
    assert ok_bad is False

    session = create_session(db_session, user)
    steps = [
        LLMResponse(
            provider="nvidia",
            model="test",
            content="",
            tool_calls=[
                ToolCall(
                    id="t1",
                    name="manage_group_order",
                    raw_arguments='{"action": "cancel", "group_title": "super super"}',
                    arguments={"action": "cancel", "group_title": "super super"},
                ),
                ToolCall(
                    id="t2",
                    name="manage_address",
                    raw_arguments=(
                        '{"action": "add", "label": "Office", "address_line": "88 Church St"}'
                    ),
                    arguments={"action": "add", "label": "Office", "address_line": "88 Church St"},
                ),
                ToolCall(
                    id="t3",
                    name="add_to_cart",
                    raw_arguments='{"dish_id": "DC01", "quantity": 2}',
                    arguments={"dish_id": "DC01", "quantity": 2},
                ),
                ToolCall(
                    id="t4",
                    name="manage_group_order",
                    raw_arguments='{"action": "create", "group_title": "super duper"}',
                    arguments={"action": "create", "group_title": "super duper"},
                ),
            ],
            finish_reason="tool_calls",
            latency_ms=1.0,
            usage=LLMUsage(),
        ),
        LLMResponse(
            provider="nvidia",
            model="test",
            content="",
            tool_calls=[
                ToolCall(
                    id="t5",
                    name="manage_group_order",
                    raw_arguments=(
                        '{"action": "add", "group_title": "super duper", '
                        '"dish_id": "DC01", "quantity": 1}'
                    ),
                    arguments={
                        "action": "add",
                        "group_title": "super duper",
                        "dish_id": "DC01",
                        "quantity": 1,
                    },
                ),
                ToolCall(
                    id="t6",
                    name="add_to_cart",
                    raw_arguments='{"dish_id": "DC01", "quantity": 1}',
                    arguments={"dish_id": "DC01", "quantity": 1},
                ),
                ToolCall(
                    id="t7",
                    name="preview_order",
                    raw_arguments="{}",
                    arguments={},
                ),
            ],
            finish_reason="tool_calls",
            latency_ms=1.0,
            usage=LLMUsage(),
        ),
        LLMResponse(
            provider="nvidia",
            model="test",
            content=(
                "Completed: cancelled super super, switched delivery to Office, created "
                "super duper with 1 × Veg Hakka Noodles. Blocked: 2 servings exceeded ₹500."
            ),
            tool_calls=[],
            finish_reason="stop",
            latency_ms=1.0,
            usage=LLMUsage(),
        ),
    ]
    idx = {"i": 0}

    async def fake_llm(
        messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> LLMResponse:
        resp = steps[idx["i"]]
        idx["i"] += 1
        return resp

    res = await AgentController(llm_fn=fake_llm).run_turn(
        db_session,
        session,
        _TestClientMCPAdapter(client, token),
        (
            "nvm delete that group, deliver to office, order two servings of hakka noodle, "
            "make a group order of name super duper, share the link, add 1 serving there"
        ),
    )

    # Full compound reply preserved (NOT replaced by canned preview_order message)
    assert "cancelled super super" in res.reply
    assert "super duper" in res.reply
    assert "exceeded ₹500" in res.reply
    assert any(tr["error_code"] == "BUDGET_EXCEEDED" for tr in res.tool_runs)

    # Old group cancelled, new group has 1x DC01, active address is Office
    old_state = client.get(f"/api/groups/{old_grp['id']}", headers=headers).json()
    assert old_state["status"] == "CANCELLED"
    groups = client.get("/api/groups", headers=headers).json()
    new_grp = next(g for g in groups if g["title"] == "super duper")
    assert new_grp["items"][0]["dish_id"] == "DC01"
    assert new_grp["items"][0]["quantity"] == 1
    prof = client.get("/api/profile", headers=headers).json()
    assert prof["delivery_address_label"] == "Office"
