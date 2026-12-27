"""Unit tests for M3.1 LLM provider client, validation, and timeout isolation."""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.providers import (
    EvalRequestPacer,
    LLMProviderError,
    ProviderConfig,
    chat_completion,
    chat_completion_stream_with_fallback,
    chat_completion_with_fallback,
    estimate_cost_usd,
)


@pytest.mark.parametrize("header,expected_wait", [("7", 7), (None, 60), ("invalid", 60)])
async def test_eval_throttle_paces_actual_attempts(monkeypatch, header, expected_wait) -> None:
    now = 100.0
    starts = []

    async def advance(delay):
        nonlocal now
        now += delay

    monkeypatch.setattr("app.agent.providers.time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr("app.agent.providers.asyncio", SimpleNamespace(sleep=advance))
    cfg = ProviderConfig(
        "nvidia", "nemotron", "test", max_retries=1, eval_pacer=EvalRequestPacer(30)
    )

    def handler(request):
        starts.append(now)
        if len(starts) == 1:
            return httpx.Response(429, headers={"Retry-After": header} if header else {})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await chat_completion(cfg, [], client=client)
        await chat_completion(cfg, [], client=client)
    assert starts == [100, 100 + expected_wait, 102 + expected_wait]


def _make_config(
    *,
    provider: str = "gemini",
    model: str = "gemini-3.1-flash-lite",
    api_key: str = "sk-test-secret-value-do-not-leak",
    max_retries: int = 0,
    allow_paid_openrouter: bool = False,
) -> ProviderConfig:
    return ProviderConfig(
        provider=provider,  # type: ignore[arg-type]
        model=model,
        api_key=api_key,
        timeout_seconds=1.0,
        max_retries=max_retries,
        allow_paid_openrouter=allow_paid_openrouter,
    )


def test_config_rejects_missing_key() -> None:
    cfg = _make_config(api_key="  ")
    with pytest.raises(LLMProviderError) as exc_info:
        cfg.validate()
    assert exc_info.value.kind == "missing_key"


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("nvidia_status", [401, 403, 429])
async def test_provider_chain_reports_last_model(stream: bool, nvidia_status: int, caplog) -> None:
    primary = _make_config(provider="nvidia", model="nvidia/nemotron-3.5-super-vl-120b-a12b")
    middle = _make_config(model="gemini-3.5-flash-lite")
    last = _make_config(model="gemini-3.1-flash-lite")
    attempts = []

    def throttle(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        attempts.append(model)
        return httpx.Response(nvidia_status if model == primary.model else 429)

    call = chat_completion_stream_with_fallback if stream else chat_completion_with_fallback
    async with httpx.AsyncClient(transport=httpx.MockTransport(throttle)) as client:
        with pytest.raises(LLMProviderError) as failure:
            await call(primary, [middle, last], [{"role": "user", "content": "Hi"}], client=client)

    assert attempts == [primary.model, middle.model, last.model]
    assert failure.value.model == last.model
    reason = "rate_limited" if nvidia_status == 429 else "http_error"
    first_transition = (
        f"model={primary.model} reason={reason} status={nvidia_status} next_model={middle.model}"
    )
    second_transition = (
        f"model={middle.model} reason=rate_limited status=429 next_model={last.model}"
    )
    assert first_transition in caplog.text
    assert second_transition in caplog.text
    assert f"model={last.model} reason=rate_limited status=429 next_model=None" in caplog.text


def test_openrouter_requires_free_suffix_by_default() -> None:
    cfg = _make_config(provider="openrouter", model="openai/gpt-4o-mini")
    with pytest.raises(LLMProviderError) as exc_info:
        cfg.validate()
    assert exc_info.value.kind == "invalid_response"

    free_cfg = _make_config(provider="openrouter", model="scaledown/toolcall-fast:free")
    free_cfg.validate()


def test_cost_estimation() -> None:
    assert estimate_cost_usd("scaledown/toolcall-fast:free", 1000, 500) == 0.0
    assert estimate_cost_usd("gemini-3.1-flash-lite", 1000, 500) == 0.0
    assert estimate_cost_usd("gemini-2.5-flash", 1_000_000, 1_000_000) == 2.8
    assert estimate_cost_usd("nvidia/nemotron-3.5-super-vl-120b-a12b", 1_000_000, 1_000_000) == 0.62
    assert estimate_cost_usd("unknown/custom-model", 100, 50) is None


async def test_chat_completion_parses_tool_calls_and_usage() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer sk-test-secret-value-do-not-leak"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "search_restaurants",
                                        "arguments": json.dumps({"diet": "veg", "max_price": 350}),
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 25, "total_tokens": 145},
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        resp = await chat_completion(
            _make_config(),
            [{"role": "user", "content": "veg dosa under 350"}],
            tools=[{"type": "function", "function": {"name": "search_restaurants"}}],
            client=client,
        )

    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "search_restaurants"
    assert resp.tool_calls[0].arguments == {"diet": "veg", "max_price": 350}
    assert resp.tool_calls[0].arguments_valid is True
    assert resp.usage.total_tokens == 145
    assert resp.usage.estimated_cost_usd == 0.0


async def test_malformed_tool_call_json_is_flagged_not_crash() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_bad",
                                    "type": "function",
                                    "function": {
                                        "name": "add_to_cart",
                                        "arguments": "{not valid json",
                                    },
                                }
                            ],
                        },
                    }
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        resp = await chat_completion(
            _make_config(),
            [{"role": "user", "content": "add"}],
            client=client,
        )

    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].arguments_valid is False
    assert resp.tool_calls[0].parse_error is not None


async def test_timeout_and_retry_never_leak_api_key() -> None:
    attempts = 0
    secret = "sk-super-secret-xyz-123"

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout(f"timed out talking with {secret}")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(LLMProviderError) as exc_info:
            await chat_completion(
                _make_config(api_key=secret, max_retries=1),
                [{"role": "user", "content": "hi"}],
                client=client,
            )

    assert attempts == 2
    err = exc_info.value
    assert err.kind == "timeout"
    assert secret not in str(err)
    assert secret not in json.dumps(err.to_safe_dict())


async def test_non_retryable_400_stops_immediately() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(400, json={"error": "bad request"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(LLMProviderError) as exc_info:
            await chat_completion(
                _make_config(max_retries=2),
                [{"role": "user", "content": "hi"}],
                client=client,
            )

    assert attempts == 1
    assert exc_info.value.kind == "http_error"
    assert exc_info.value.status_code == 400


async def test_provider_timeout_leaves_commerce_api_usable(client: TestClient) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("upstream stalled")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as mock_http:
        with pytest.raises(LLMProviderError) as exc_info:
            await chat_completion(
                _make_config(),
                [{"role": "user", "content": "hello"}],
                client=mock_http,
            )
    assert exc_info.value.kind == "timeout"

    # Commerce health, eval token, and cart remain fully operational despite LLM timeout.
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    tok_resp = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
    )
    assert tok_resp.status_code == 200
    token = tok_resp.json()["token"]

    cart_resp = client.get("/api/cart", headers={"Authorization": f"Bearer {token}"})
    assert cart_resp.status_code == 200
    assert cart_resp.json()["items"] == []


async def test_failover_to_gemini_flattens_unsigned_tool_calls() -> None:
    captured_fallback_messages: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "integrate.api.nvidia.com" in str(request.url):
            raise httpx.ReadTimeout("nvidia stalled")
        body = json.loads(request.content.decode("utf-8"))
        captured_fallback_messages.extend(body["messages"])
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "Found Sweet Corner."},
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "veg restaurants"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "search_restaurants", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": '{"restaurants":[{"id":"R085"}]}'},
    ]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_http:
        resp = await chat_completion_with_fallback(
            _make_config(provider="nvidia", model="nvidia/nemotron-3.5-lightning-30b-a3b"),
            _make_config(provider="gemini", model="gemini-3.5-flash-lite"),
            messages,
            client=mock_http,
        )

    assert resp.provider == "gemini"
    assert resp.content == "Found Sweet Corner."
    # Gemini must not receive raw unsigned tool_calls or role="tool"
    assert all("tool_calls" not in m for m in captured_fallback_messages)
    assert all(m.get("role") != "tool" for m in captured_fallback_messages)
    assert any(
        "search_restaurants" in str(m.get("content", "")) for m in captured_fallback_messages
    )


def test_build_body_disables_hidden_thinking_for_supported_models() -> None:
    from app.agent.providers import _build_body

    nv_body = _build_body(
        _make_config(provider="nvidia", model="nvidia/nemotron-3.5-lightning-30b-a3b"),
        [{"role": "user", "content": "hi"}],
        None,
        None,
        0.15,
        1024,
    )
    assert nv_body["chat_template_kwargs"] == {"enable_thinking": False}

    gm_body = _build_body(
        _make_config(provider="gemini", model="gemini-3.5-flash-lite"),
        [{"role": "user", "content": "hi"}],
        None,
        None,
        0.15,
        1024,
    )
    assert gm_body["reasoning_effort"] == "none"

    disabled_opt = _build_body(
        ProviderConfig(
            provider="nvidia",
            model="nvidia/nemotron-3.5-lightning-30b-a3b",
            api_key="k",
            disable_thinking=False,
        ),
        [{"role": "user", "content": "hi"}],
        None,
        None,
        0.15,
        1024,
    )
    assert "chat_template_kwargs" not in disabled_opt


@pytest.mark.asyncio
async def test_primary_gemini_flattens_unsigned_tool_history() -> None:
    captured_primary: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_primary.extend(body["messages"])
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "Preview ready."},
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
            },
        )

    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "veg dosa"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_nv",
                    "type": "function",
                    "function": {"name": "search_restaurants", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_nv", "content": '{"restaurants":[]}'},
    ]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_http:
        resp = await chat_completion_with_fallback(
            _make_config(provider="gemini", model="gemini-3.5-flash-lite"),
            _make_config(provider="nvidia", model="nvidia/nemotron-3.5-lightning-30b-a3b"),
            messages,
            client=mock_http,
        )

    assert resp.provider == "gemini"
    assert all("tool_calls" not in m for m in captured_primary)
    assert all(m.get("role") != "tool" for m in captured_primary)


