"""G1 streaming tests: SSE turn endpoint, live tool events, reply deltas, and failover reset."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from itertools import count
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.controller import AgentController, create_session
from app.agent.mcp_client import MCPToolResult
from app.agent.providers import (
    LLMResponse,
    LLMUsage,
    ProviderConfig,
    ToolCall,
    chat_completion_stream,
    chat_completion_stream_with_fallback,
)
from app.models.agent import AgentMessage
from app.models.identity import User


class _StubMCP:
    async def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": "view_cart",
                    "description": "View cart",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> MCPToolResult:
        return MCPToolResult(
            ok=True, data={"items": [], "subtotal": 0}, error_code=None, latency_ms=12.5
        )


def _parse_sse(raw: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw.replace("\r\n", "\n").split("\n\n"):
        if not block.strip():
            continue
        ev_name = "message"
        data_lines: list[str] = []
        for line in block.split("\n"):
            if line.startswith("event:"):
                ev_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((ev_name, json.loads("\n".join(data_lines))))
    return events


async def test_controller_emits_live_tool_and_reply_events(
    client: TestClient, db_session
) -> None:
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
    )
    assert tok.status_code == 200
    user = db_session.query(User).order_by(User.created_at.desc()).first()
    assert user is not None
    session = create_session(db_session, user)

    calls = 0

    async def fake_llm(
        messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> LLMResponse:
        nonlocal calls
        calls += 1
        if calls == 1:
            return LLMResponse(
                provider="nvidia",
                model="test-model",
                content="",
                tool_calls=[
                    ToolCall(
                        id="tc_1",
                        name="view_cart",
                        raw_arguments="{}",
                        arguments={},
                    )
                ],
                finish_reason="tool_calls",
                latency_ms=5.0,
                usage=LLMUsage(),
            )
        return LLMResponse(
            provider="nvidia",
            model="test-model",
            content="Your cart is empty right now.",
            tool_calls=[],
            finish_reason="stop",
            latency_ms=5.0,
            usage=LLMUsage(),
        )

    emitted: list[dict[str, Any]] = []

    async def capture(ev: dict[str, Any]) -> None:
        emitted.append(ev)

    ctrl = AgentController(llm_fn=fake_llm)
    result = await ctrl.run_turn(db_session, session, _StubMCP(), "Show my cart", on_event=capture)

    assert result.terminated_reason == "completed"
    names = [e["event"] for e in emitted]
    assert names == ["tool_call_started", "tool_call_completed", "reply_delta"]
    assert emitted[0]["tool_name"] == "view_cart"
    assert emitted[1]["tool_run"]["status"] == "ok"
    assert emitted[1]["tool_run"]["provider"] == "nvidia"
    assert emitted[2]["delta"] == "Your cart is empty right now."


@pytest.mark.parametrize("middle_empty", [False, True])
async def test_controller_runs_tool_calls_from_empty_reply_fallback(
    client: TestClient, db_session, monkeypatch: pytest.MonkeyPatch, middle_empty: bool
) -> None:
    response = client.post("/api/eval/token", json={"city": "Bengaluru"})
    assert response.status_code == 200
    user = db_session.query(User).order_by(User.created_at.desc()).first()
    assert user is not None
    session = create_session(db_session, user)
    # Force the timestamp collision that used to replay tool results before their call.
    frozen = datetime(2026, 12, 26, tzinfo=UTC)
    monkeypatch.setattr(AgentMessage.__table__.c.created_at.default, "arg", lambda ctx: frozen)
    descending = count(1000, -1)
    monkeypatch.setattr(
        "app.agent.controller._new_id", lambda prefix: f"{prefix}_{next(descending)}"
    )
    primary = ProviderConfig(provider="gemini", model="primary", api_key="test")
    middle = ProviderConfig(provider="nvidia", model="middle", api_key="test")
    last = ProviderConfig(provider="gemini", model="last", api_key="test")
    attempted = []
    emitted: list[dict[str, Any]] = []

    async def capture(event: dict[str, Any]) -> None:
        emitted.append(event)

    async def fake_call(controller, messages, tools, *, on_delta, on_reset) -> LLMResponse:
        config = controller.primary_config
        assert config is not None
        attempted.append(config.model)
        if config == last or (config == middle and not middle_empty):
            await on_delta("Let me check.")
            return LLMResponse(
                provider=config.provider, model=config.model, content="Let me check.",
                tool_calls=[ToolCall("tc_cart", "view_cart", "{}", {})],
                finish_reason="tool_calls", latency_ms=1.0, usage=LLMUsage(),
            )
        reply = "Your cart is empty." if messages[-1]["role"] == "tool" else ""
        if reply:
            await on_delta(reply)
        return LLMResponse(
            provider=config.provider, model=config.model, content=reply, tool_calls=[],
            finish_reason="stop", latency_ms=1.0, usage=LLMUsage(),
        )

    monkeypatch.setattr(AgentController, "_call_llm", fake_call)
    controller = AgentController(primary_config=primary, fallback_configs=[middle, last])
    result = await controller.run_turn(
        db_session, session, _StubMCP(), "Show my cart", on_event=capture
    )

    assert [event["event"] for event in emitted] == [
        "reply_delta", "reply_reset", "tool_call_started", "tool_call_completed", "reply_delta"
    ]
    assert attempted == (["primary", "middle", "last", "primary"] if middle_empty else
                         ["primary", "middle", "primary"])
    assert result.tool_runs[0]["model"] == ("last" if middle_empty else "middle")
    assert emitted[-1]["delta"] == result.reply == "Your cart is empty."


async def test_provider_stream_assembles_tool_deltas_and_extra_content() -> None:
    wire = (
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","type":"function",'
        '"extra_content":{"google":{"thought_signature":"sig_abc"}},'
        '"function":{"name":"view_","arguments":"{"}}]}}]}\n\n'
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
        '"function":{"name":"cart","arguments":"}"}}]},"finish_reason":"tool_calls"}]}\n\n'
        "data: [DONE]\n\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["stream"] is True
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=wire)

    cfg = ProviderConfig(provider="gemini", model="gemini-3.5-flash-lite", api_key="dummy-key")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        resp = await chat_completion_stream(
            cfg, [{"role": "user", "content": "cart"}], client=client
        )

    assert len(resp.tool_calls) == 1
    tc = resp.tool_calls[0]
    assert tc.name == "view_cart"
    assert tc.arguments == {}
    assert tc.extra_content == {"google": {"thought_signature": "sig_abc"}}


async def test_provider_stream_failover_resets_partial_delta() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "nvidia" in str(request.url):
            return httpx.Response(503, text="overloaded")
        wire = (
            'data: {"choices":[{"delta":{"content":"Fallback "}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"ok."},"finish_reason":"stop"}]}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=wire)

    primary = ProviderConfig(
        provider="nvidia", model="nvidia/nemotron-3.5-lightning-30b-a3b", api_key="k1"
    )
    fallback = ProviderConfig(provider="gemini", model="gemini-3.5-flash-lite", api_key="k2")
    deltas: list[str] = []

    async def on_delta(d: str) -> None:
        deltas.append(d)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        resp = await chat_completion_stream_with_fallback(
            primary,
            fallback,
            [{"role": "user", "content": "hi"}],
            on_delta=on_delta,
            client=client,
        )

    assert resp.provider == "gemini"
    assert resp.content == "Fallback ok."
    assert deltas == ["Fallback ", "ok."]


def test_stream_messages_sse_endpoint(
    client: TestClient, db_session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tok_resp = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    )
    assert tok_resp.status_code == 200
    token = tok_resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    sess_resp = client.post("/api/agent/sessions", headers=headers)
    assert sess_resp.status_code == 201
    sid = sess_resp.json()["session_id"]

    class _FakeController:
        async def run_turn(self, db, session, mcp_client, user_text, *, on_event=None):
            assert on_event is not None
            await on_event(
                {"event": "tool_call_started", "tool_name": "view_cart", "turn_index": 1}
            )
            await on_event(
                {
                    "event": "tool_call_completed",
                    "tool_run": {
                        "id": "atr_1",
                        "turn_index": 1,
                        "tool_name": "view_cart",
                        "arguments": {},
                        "status": "ok",
                        "result": {"items": []},
                        "error_code": None,
                        "latency_ms": 9.2,
                        "provider": "nvidia",
                        "model": "test",
                    },
                }
            )
            await on_event({"event": "reply_delta", "delta": "Cart is empty."})
            from app.agent.controller import TurnResult

            return TurnResult(
                session_id=session.id,
                turn_index=1,
                state=session.state,
                reply="Cart is empty.",
                pending_confirmation_id=None,
                active_restrictions={},
                referenced_ids={},
                tool_runs=[],
                events=[],
                terminated_reason="completed",
            )

    monkeypatch.setattr("app.api.agent._build_default_controller", lambda: _FakeController())
    # Ensure user lookup resolves cleanly inside same bound DB.
    assert db_session.query(User).count() >= 1

    resp = client.post(
        f"/api/agent/sessions/{sid}/messages/stream",
        headers=headers,
        json={"message": "What is in my cart?"},
    )
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers.get("content-type", "")
    parsed = _parse_sse(resp.text)
    names = [n for n, _ in parsed]
    assert names == [
        "turn_started",
        "tool_call_started",
        "tool_call_completed",
        "reply_delta",
        "turn_completed",
    ]
    assert parsed[-1][1]["reply"] == "Cart is empty."
