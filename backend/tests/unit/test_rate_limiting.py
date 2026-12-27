"""Tests for hard rolling-window LLM pacing, cooldown circuit breaker, and /mcp throttling."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.providers import (
    EvalRequestPacer,
    ProviderConfig,
    chat_completion_stream_with_fallback,
    chat_completion_with_fallback,
)
from app.api import agent as agent_api
from app.core.config import settings
from app.core.rate_limit import SlidingWindowRateLimiter, parse_retry_after_seconds


def _ok_resp(text: str = "ok") -> httpx.Response:
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": text}, "finish_reason": "stop"}]},
    )


def _ok_stream(text: str = "ok") -> httpx.Response:
    wire = (
        f'data: {{"choices":[{{"delta":{{"content":"{text}"}},"finish_reason":"stop"}}]}}\n\n'
        "data: [DONE]\n\n"
    )
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=wire)


def test_parse_retry_after_bounds() -> None:
    assert parse_retry_after_seconds("7") == 7.0
    assert parse_retry_after_seconds("99999", max_seconds=300.0) == 300.0
    assert parse_retry_after_seconds(None, default=60.0) == 60.0
    assert parse_retry_after_seconds("not-a-date", default=60.0) == 60.0


def test_nvidia_rpm_hard_ceiling_caps_below_40(monkeypatch: pytest.MonkeyPatch) -> None:
    agent_api._nvidia_pacer.cache_clear()
    monkeypatch.setattr(settings, "llm_nvidia_rpm", 120)
    pacer = agent_api._pacer_for("nvidia")
    assert pacer is not None
    assert pacer.rpm == agent_api.NVIDIA_HARD_CEILING_RPM
    assert pacer.rpm < 40
    assert agent_api._pacer_for("gemini") is None
    agent_api._nvidia_pacer.cache_clear()


def test_pacer_rolling_window_never_exceeds_rpm(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 100.0
    monkeypatch.setattr("app.agent.providers.time", SimpleNamespace(monotonic=lambda: now))
    pacer = EvalRequestPacer(30)
    slots: list[float] = []

    for _ in range(45):
        acquired, wait = pacer.try_acquire()
        assert acquired is True
        slots.append(now + wait)

    # Every rolling 60-second window contains at most 30 starts (< 40).
    for idx, ts in enumerate(slots):
        in_window = sum(1 for other in slots if ts <= other < ts + 60.0)
        assert in_window <= 30, f"slot {idx} ({ts}) had {in_window} requests in 60s"


async def test_concurrent_burst_fast_skips_to_gemini_without_breaching_nvidia_rpm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 200.0

    async def fake_sleep(delay: float) -> None:
        # Let queued requests complete without slowing the test suite.
        _ = delay

    monkeypatch.setattr("app.agent.providers.time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr("app.agent.providers.asyncio", SimpleNamespace(sleep=fake_sleep))

    pacer = EvalRequestPacer(30)
    nvidia_primary = ProviderConfig(
        provider="nvidia",
        model="nvidia/nemotron-3.5-super-vl-120b-a12b",
        api_key="k-nv",
        eval_pacer=pacer,
    )
    gemini_35 = ProviderConfig(
        provider="gemini",
        model="gemini-3.5-flash-lite",
        api_key="k-g35",
    )
    gemini_31 = ProviderConfig(
        provider="gemini",
        model="gemini-3.1-flash-lite",
        api_key="k-g31",
    )
    counts = {"nvidia": 0, "gemini": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        if model == nvidia_primary.model:
            counts["nvidia"] += 1
            return _ok_resp("from-nvidia")
        counts["gemini"] += 1
        return _ok_resp("from-gemini")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        responses = await asyncio.gather(
            *[
                chat_completion_with_fallback(
                    nvidia_primary,
                    [gemini_35, gemini_31],
                    [{"role": "user", "content": f"hi {i}"}],
                    client=client,
                )
                for i in range(50)
            ]
        )

    assert len(responses) == 50
    # At t=200 with 2.0s interval and 2.0s max fallback wait, only 2 hit NVIDIA immediately;
    # all remaining 48 overflow straight to Gemini 3.5 with zero wait.
    assert counts["nvidia"] == 2
    assert counts["gemini"] == 48


@pytest.mark.parametrize("stream", [False, True])
async def test_cooldown_circuit_breaker_skips_cooled_model_immediately(
    stream: bool, caplog: pytest.LogCaptureFixture
) -> None:
    nvidia_primary = ProviderConfig(
        provider="nvidia",
        model="nvidia/nemotron-3.5-super-vl-120b-a12b",
        api_key="k-nv",
    )
    gemini_35 = ProviderConfig(
        provider="gemini",
        model="gemini-3.5-flash-lite",
        api_key="k-g35",
    )
    gemini_31 = ProviderConfig(
        provider="gemini",
        model="gemini-3.1-flash-lite",
        api_key="k-g31",
    )
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        calls.append(model)
        if model == nvidia_primary.model:
            return httpx.Response(429, headers={"Retry-After": "60"})
        return _ok_stream("g35") if stream else _ok_resp("g35")

    fn = chat_completion_stream_with_fallback if stream else chat_completion_with_fallback
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        # Turn 1 hits NVIDIA (429), fails over to Gemini 3.5, trips cooldown breaker.
        r1 = await fn(
            nvidia_primary,
            [gemini_35, gemini_31],
            [{"role": "user", "content": "turn 1"}],
            client=client,
        )
        # Turn 2 skips NVIDIA completely (0 HTTP calls to NVIDIA).
        r2 = await fn(
            nvidia_primary,
            [gemini_35, gemini_31],
            [{"role": "user", "content": "turn 2"}],
            client=client,
        )

    assert r1.model == gemini_35.model
    assert r2.model == gemini_35.model
    assert calls == [nvidia_primary.model, gemini_35.model, gemini_35.model]
    assert "llm_provider_skip" in caplog.text
    assert f"next_model={gemini_35.model}" in caplog.text


def test_sliding_window_limiter_isolates_keys_and_computes_dynamic_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 50.0
    monkeypatch.setattr("app.core.rate_limit.time", SimpleNamespace(monotonic=lambda: now))
    limiter = SlidingWindowRateLimiter(limit=2, window_seconds=60.0)

    assert limiter.check("user_a") == (True, 0)
    now = 70.0
    assert limiter.check("user_a") == (True, 0)
    # Oldest hit at 50 expires at 110 -> remaining wait = 40s.
    allowed, retry_after = limiter.check("user_a")
    assert allowed is False
    assert retry_after == 40
    # Other users unaffected.
    assert limiter.check("user_b") == (True, 0)

    # Window rolls past oldest hit.
    now = 111.0
    assert limiter.check("user_a") == (True, 0)


def test_mcp_rate_limit_is_per_user_and_returns_dynamic_retry_after(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "mcp_rate_limit_burst_10s", 2)
    monkeypatch.setattr(settings, "mcp_rate_limit_per_min", 10)

    t1 = client.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru"}).json()["token"]
    t2 = client.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru"}).json()["token"]
    h1 = {"Authorization": f"Bearer {t1}", "Accept": "application/json"}
    h2 = {"Authorization": f"Bearer {t2}", "Accept": "application/json"}

    assert client.get("/mcp", headers=h1).status_code == 200
    assert client.get("/mcp", headers=h1).status_code == 200
    blocked = client.get("/mcp", headers=h1)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    assert blocked.json()["detail"]["code"] == "RATE_LIMITED"

    # Separate user is completely unaffected.
    assert client.get("/mcp", headers=h2).status_code == 200
