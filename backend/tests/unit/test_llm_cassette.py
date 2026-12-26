"""Unit tests for the test-only LLMCassette record/replay helper."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.agent.providers import LLMResponse, LLMUsage, ToolCall
from tests.fixtures.llm_cassette import CassetteMissError, LLMCassette

_TOOLS = [{"type": "function", "function": {"name": "search_restaurants"}}]


async def test_cassette_records_then_replays_zero_live_calls(tmp_path: Path) -> None:
    cassette_path = tmp_path / "flow.json"
    calls = {"n": 0}

    async def fake_live(
        messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> LLMResponse:
        calls["n"] += 1
        if calls["n"] == 1:
            return LLMResponse(
                provider="gemini",
                model="gemini-3.5-flash-lite",
                content="",
                tool_calls=[
                    ToolCall(
                        id="tc_1",
                        name="search_restaurants",
                        raw_arguments='{"query":"fried rice"}',
                        arguments={"query": "fried rice"},
                        extra_content={"google": {"thought_signature": "sig_abc"}},
                    )
                ],
                finish_reason="tool_calls",
                latency_ms=120.0,
                usage=LLMUsage(prompt_tokens=100, completion_tokens=20, total_tokens=120),
            )
        return LLMResponse(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            content="Closest option is Schezwan Fried Rice at ₹228.",
            tool_calls=[],
            finish_reason="stop",
            latency_ms=95.0,
            usage=LLMUsage(prompt_tokens=150, completion_tokens=15, total_tokens=165),
        )

    recorder = LLMCassette(cassette_path, mode="record", live_fn=fake_live)
    r1 = await recorder([{"role": "user", "content": "show fry rice under 200"}], _TOOLS)
    r2 = await recorder(
        [
            {"role": "user", "content": "show fry rice under 200"},
            {"role": "tool", "tool_call_id": "tc_1", "content": "{}"},
        ],
        _TOOLS,
    )
    assert recorder.live_calls == 2
    assert r1.tool_calls[0].extra_content == {"google": {"thought_signature": "sig_abc"}}
    assert "₹228" in r2.content
    assert cassette_path.exists()

    # Replay mode runs purely offline with zero live calls
    replayer = LLMCassette(cassette_path, mode="replay")
    p1 = await replayer([{"role": "user", "content": "show fry rice under 200"}], _TOOLS)
    p2 = await replayer(
        [
            {"role": "user", "content": "show fry rice under 200"},
            {"role": "tool", "tool_call_id": "tc_1", "content": "{}"},
        ],
        _TOOLS,
    )
    assert replayer.live_calls == 0
    assert replayer.replay_calls == 2
    assert p1.tool_calls[0].arguments == {"query": "fried rice"}
    assert p1.tool_calls[0].extra_content == {"google": {"thought_signature": "sig_abc"}}
    assert p2.content == r2.content


async def test_cassette_replay_miss_raises_clear_error(tmp_path: Path) -> None:
    replayer = LLMCassette(tmp_path / "missing.json", mode="replay")
    with pytest.raises(CassetteMissError, match="mode='record'"):
        await replayer([{"role": "user", "content": "unrecorded prompt"}], _TOOLS)
