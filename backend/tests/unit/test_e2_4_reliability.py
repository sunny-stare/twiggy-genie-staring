"""E2.4 regression tests covering B-01..B-04, normalized zero-match stop, and E2-B alternatives."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.agent.controller import AgentController, _compact_tool_result_for_llm, create_session
from app.agent.draft import parse_order_draft
from app.agent.mcp_client import MCPToolResult
from app.agent.policy import (
    extract_explicit_dish_ids,
    is_ambiguous_request,
    normalize_search_signature,
)
from app.agent.providers import LLMResponse, LLMUsage, ToolCall
from app.models.identity import User
from app.schemas.cart import CartConstraintsResponse
from app.schemas.discovery import SearchRestaurantsRequest
from app.services import discovery as discovery_svc
from scripts.seed_catalogue import seed_from_dir

DATASET_DIR = Path(__file__).resolve().parents[3] / "data" / "raw" / "twiggy_genie_v1"


def test_b01_ambiguous_request_detection() -> None:
    assert is_ambiguous_request("something nice", has_cart_items=False) is True
    assert is_ambiguous_request("surprise me!", has_cart_items=False) is True
    assert is_ambiguous_request("make it two", has_cart_items=False) is True
    assert is_ambiguous_request("Could you make it two?", has_cart_items=False) is True
    assert is_ambiguous_request("make it two", has_cart_items=True) is False
    assert is_ambiguous_request("Find something less spicy", has_cart_items=False) is False
    assert is_ambiguous_request("order spicy veg under 300", has_cart_items=False) is False
    assert is_ambiguous_request("add 10 of D0251", has_cart_items=False) is False
    assert is_ambiguous_request("chicken biryani for two", has_cart_items=False) is False


def test_b02_normalize_search_signature_collapses_stopwords() -> None:
    s1 = normalize_search_signature({"city": "Mumbai", "query": "chinese food please"})
    s2 = normalize_search_signature({"city": "mumbai", "query": "Chinese"})
    assert s1 == s2
    assert s2 != normalize_search_signature({"city": "mumbai", "query": "chinese", "spicy": False})


def test_direct_food_requests_are_distinguished_from_browsing() -> None:
    assert parse_order_draft("a vegetarian breakfast under 250") is not None
    jain = parse_order_draft("Jain food without wheat")
    assert jain is not None and jain.diet == "jain" and jain.excluded == ("gluten",)
    assert parse_order_draft("show vegetarian breakfast options under 250") is None
    assert parse_order_draft("paneer wraps for three, don't add them yet") is None
    assert parse_order_draft("which Jain dinner is under 300?") is None
    assert parse_order_draft("something nice") is None


def test_count_first_order_draft_uses_the_cart_budget_for_all_servings() -> None:
    draft = parse_order_draft("order 10 paneer biryanis for the office")
    assert draft is not None and draft.query == "paneer biryani" and draft.quantity == 10
    constraints = CartConstraintsResponse(
        effective_diet="veg", effective_allergens=[], active_budget=400
    )
    assert draft.search_arguments(constraints)["max_price"] == 40
    assert draft.affordable_alternatives(
        {"safe_alternatives": [{"price": 39}, {"price": 41}]}, constraints
    ) == [{"price": 39}]
    assert parse_order_draft("order 10 paneer biryanis, don't add them yet") is None
    assert parse_order_draft("order two dosas for someone allergic to eggs") is None
    assert parse_order_draft("order two dosas without peanuts") is None
    assert parse_order_draft("order chicken biryani for two") is not None


def test_draft_uses_full_serving_cost_and_excludes_alternatives() -> None:
    draft = parse_order_draft("paneer wraps for two under 500")
    assert draft is not None
    constraints = CartConstraintsResponse(
        effective_diet="veg", effective_allergens=["peanut"], active_budget=700
    )
    assert draft.search_arguments(constraints)["max_price"] == 250
    results = {
        "restaurants": [{"matching_dishes": [
            {"id": "wrong_dish", "name": "Paneer curry", "price": 100, "eligible": True},
            {"id": "too_costly", "name": "Paneer wraps", "price": 250, "eligible": True},
            {"id": "ineligible", "name": "Paneer wraps", "price": 200, "eligible": False},
            {"id": "eligible", "name": "Paneer wraps", "price": 249, "eligible": True},
        ]}],
        "safe_alternatives": [{"dish_id": "not_requested", "price": 150}],
    }
    assert draft.cart_arguments(results, constraints, 4) == {
        "dish_id": "eligible", "quantity": 2, "expected_version": 4,
        "extra_diet": "veg", "extra_allergens": ["peanut"], "max_budget_lt": 500,
    }
    results["restaurants"] = []
    assert draft.cart_arguments(results, constraints, 4) is None
    results["safe_alternatives"].append({"dish_id": "over_strict_cap", "price": 250})
    assert draft.affordable_alternatives(results, constraints) == [
        {"dish_id": "not_requested", "price": 150}
    ]

    constraints.active_budget = 499
    results["restaurants"] = [{"matching_dishes": [
        {"id": "eligible", "name": "Paneer wraps", "price": 249, "eligible": True},
    ]}]
    args = draft.cart_arguments(results, constraints, 4)
    assert args is not None and "max_budget_lt" not in args


def test_compacted_menu_keeps_explicit_dish_and_policy_refusal() -> None:
    dishes = [{"id": f"D{i:04d}"} for i in range(25)]
    dishes[-1].update(eligible=False, error_code="ALLERGEN_CONFLICT", reason="Contains peanut")
    compact = _compact_tool_result_for_llm("get_menu", {"dishes": dishes}, ["D0024"])
    assert compact["dishes"][-1] == dishes[-1]
    assert compact["truncated_dishes"] == 4


def test_b03_extract_explicit_dish_ids() -> None:
    assert extract_explicit_dish_ids("add 10 of Veg Manchurian (d0251) please") == ["D0251"]
    assert extract_explicit_dish_ids("compare D0251 and D0461, maybe D0251") == ["D0251", "D0461"]
    assert extract_explicit_dish_ids("something spicy under 300") == []


async def test_b01_controller_clarifies_without_model_or_tools(
    client: TestClient, db_session: Session
) -> None:
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Delhi", "budget": 500},
    )
    assert tok.status_code == 200
    user = db_session.query(User).order_by(User.created_at.desc()).first()
    assert user is not None
    session = create_session(db_session, user)

    class _StubMCP:
        async def list_tools(self) -> list[dict[str, Any]]:
            raise AssertionError("Ambiguous turns should clarify before fetching schemas")

        async def call_tool(self, name: str, arguments: dict[str, Any]) -> MCPToolResult:
            raise AssertionError(f"Unexpected MCP mutation/call: {name}")

    async def fake_llm(
        messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> LLMResponse:
        raise AssertionError("Ambiguous turns should clarify without a model call")

    ctrl = AgentController(llm_fn=fake_llm)
    res = await ctrl.run_turn(db_session, session, _StubMCP(), "something nice")
    assert res.terminated_reason == "completed"
    assert res.tool_runs == []
    assert res.reply == "Which dish or cuisine would you like?"


async def test_b02_controller_stops_after_two_zero_match_searches(
    client: TestClient, db_session: Session
) -> None:
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["soy"], "city": "Mumbai", "budget": 500},
    )
    assert tok.status_code == 200
    user = db_session.query(User).order_by(User.created_at.desc()).first()
    assert user is not None
    session = create_session(db_session, user)

    class _ZeroMCP:
        async def list_tools(self) -> list[dict[str, Any]]:
            return [
                {
                    "type": "function",
                    "function": {
                        "name": "search_restaurants",
                        "description": "Search",
                        "parameters": {"type": "object", "properties": {"query": {}}},
                    },
                }
            ]

        async def call_tool(self, name: str, arguments: dict[str, Any]) -> MCPToolResult:
            return MCPToolResult(
                ok=True,
                data={
                    "restaurants": [],
                    "total_dishes": 0,
                    "safe_alternatives": [
                        {
                            "dish_id": "D0001",
                            "restaurant_name": "Chaat Hub 1",
                            "name": "Safe Dosa",
                            "price": 180,
                        }
                    ],
                },
                error_code=None,
                latency_ms=5.0,
            )

    step = 0

    async def fake_llm(
        messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> LLMResponse:
        nonlocal step
        step += 1
        q = ("chinese", "hakka", "dim sum")[min(step - 1, 2)]
        return LLMResponse(
            provider="nvidia",
            model="test",
            content="",
            tool_calls=[
                ToolCall(
                    id=f"tc_{step}",
                    name="search_restaurants",
                    raw_arguments=f'{{"query":"{q}"}}',
                    arguments={"query": q},
                )
            ],
            finish_reason="tool_calls",
            latency_ms=1.0,
            usage=LLMUsage(),
        )

    ctrl = AgentController(llm_fn=fake_llm)
    res = await ctrl.run_turn(db_session, session, _ZeroMCP(), "chinese food, allergic to soy")
    assert res.terminated_reason == "no_match_exhausted"
    assert len(res.tool_runs) == 3
    assert "Safe Dosa" in res.reply
    assert all(run["tool_name"] == "search_restaurants" for run in res.tool_runs)
    assert "remove" not in res.reply.lower()


def test_e2b_soy_chinese_returns_safe_alternatives_only(
    client: TestClient, db_session: Session
) -> None:
    if not DATASET_DIR.exists():
        return
    seed_from_dir(db_session, DATASET_DIR)
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["soy"], "city": "Mumbai", "budget": 500},
    )
    assert tok.status_code == 200
    user = db_session.query(User).order_by(User.created_at.desc()).first()
    assert user is not None

    resp = discovery_svc.search_restaurants(
        db_session,
        user,
        SearchRestaurantsRequest(cuisine="Chinese", max_price=500),
    )
    assert resp.total_restaurants == 0
    assert resp.relaxed_filters == ["cuisine"]
    assert 1 <= len(resp.safe_alternatives) <= 3
    for alt in resp.safe_alternatives:
        assert alt.veg_type == "veg"
        assert "soy" not in alt.allergens
        assert alt.price <= 500
    assert resp.message is not None
    msg_l = resp.message.lower()
    assert "never suggest relaxing" in msg_l or "do not suggest relaxing" in msg_l
