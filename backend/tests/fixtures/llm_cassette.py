"""Test-only record/replay cassette wrapper for AgentController(llm_fn=...).

NEVER imported by production app code. Stores sanitized LLM responses keyed by
deterministic request step so local UI/flow tests run in <5ms with zero API quota.

Usage:
    # Default: replay saved JSON cassette (fails loudly on miss, never hits network)
    cassette = LLMCassette(Path("tests/fixtures/cassettes/my_flow.json"), mode="replay")
    ctrl = AgentController(llm_fn=cassette)

    # Refresh cassette explicitly against live LLM (costs real quota once):
    cassette = LLMCassette(path, mode="record", live_fn=real_llm_fn)
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal, cast

from app.agent.providers import LLMResponse, LLMUsage, ProviderName, ToolCall

CassetteMode = Literal["replay", "record", "auto"]
LiveLLMCallable = Callable[
    [list[dict[str, Any]], list[dict[str, Any]] | None],
    Awaitable[LLMResponse],
]


class CassetteMissError(AssertionError):
    """Raised in replay mode when no recorded LLM response matches the current step."""


def _fingerprint_request(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
) -> str:
    tool_names = sorted(
        str(t["function"]["name"])
        for t in (tools or [])
        if isinstance(t, dict)
        and isinstance(t.get("function"), dict)
        and t["function"].get("name")
    )
    user_msgs = [str(m.get("content", "")) for m in messages if m.get("role") == "user"]
    tool_msgs = [str(m.get("content", "")) for m in messages if m.get("role") == "tool"]
    canonical = json.dumps(
        {
            "tools": tool_names,
            "user_msgs": user_msgs,
            "tool_result_count": len(tool_msgs),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _serialize_response(resp: LLMResponse) -> dict[str, Any]:
    return {
        "provider": resp.provider,
        "model": resp.model,
        "content": resp.content,
        "finish_reason": resp.finish_reason,
        "latency_ms": resp.latency_ms,
        "tool_calls": [
            {
                "id": tc.id,
                "name": tc.name,
                "raw_arguments": tc.raw_arguments,
                "arguments": tc.arguments,
                "arguments_valid": tc.arguments_valid,
                "parse_error": tc.parse_error,
                "extra_content": tc.extra_content,
            }
            for tc in resp.tool_calls
        ],
        "usage": {
            "prompt_tokens": resp.usage.prompt_tokens,
            "completion_tokens": resp.usage.completion_tokens,
            "total_tokens": resp.usage.total_tokens,
            "estimated_cost_usd": resp.usage.estimated_cost_usd,
        },
    }


def _deserialize_response(raw: dict[str, Any]) -> LLMResponse:
    usage_raw = raw.get("usage") or {}
    tcs = [
        ToolCall(
            id=str(tc["id"]),
            name=str(tc["name"]),
            raw_arguments=str(tc["raw_arguments"]),
            arguments=dict(tc.get("arguments") or {}),
            arguments_valid=bool(tc.get("arguments_valid", True)),
            parse_error=tc.get("parse_error"),
            extra_content=tc.get("extra_content"),
        )
        for tc in (raw.get("tool_calls") or [])
    ]
    return LLMResponse(
        provider=cast(ProviderName, raw["provider"]),
        model=str(raw["model"]),
        content=str(raw.get("content", "")),
        tool_calls=tcs,
        finish_reason=raw.get("finish_reason"),
        latency_ms=float(raw.get("latency_ms", 0.0)),
        usage=LLMUsage(
            prompt_tokens=usage_raw.get("prompt_tokens"),
            completion_tokens=usage_raw.get("completion_tokens"),
            total_tokens=usage_raw.get("total_tokens"),
            estimated_cost_usd=usage_raw.get("estimated_cost_usd"),
        ),
    )


class LLMCassette:
    """Async callable compatible with AgentController(llm_fn=...)."""

    def __init__(
        self,
        path: Path,
        *,
        mode: CassetteMode = "replay",
        live_fn: LiveLLMCallable | None = None,
    ) -> None:
        self.path = path
        self.mode = mode
        self.live_fn = live_fn
        self._entries: dict[str, list[dict[str, Any]]] = {}
        self._cursors: dict[str, int] = {}
        self.live_calls = 0
        self.replay_calls = 0

        if mode in ("replay", "auto") and path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("entries"), dict):
                self._entries = data["entries"]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "entries": self._entries}
        self.path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    async def __call__(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
    ) -> LLMResponse:
        key = _fingerprint_request(messages, tools)
        cursor = self._cursors.get(key, 0)
        bucket = self._entries.get(key, [])

        if self.mode in ("replay", "auto") and cursor < len(bucket):
            self._cursors[key] = cursor + 1
            self.replay_calls += 1
            return _deserialize_response(bucket[cursor])

        if self.mode == "replay":
            raise CassetteMissError(
                f"No recorded LLM response in {self.path} for key={key} step={cursor}. "
                "Re-run this flow explicitly with mode='record' (or 'auto') to refresh."
            )

        if self.live_fn is None:
            raise ValueError(f"LLMCassette mode='{self.mode}' requires live_fn on cache miss.")

        resp = await self.live_fn(messages, tools)
        self.live_calls += 1
        bucket = list(bucket)
        if cursor < len(bucket):
            bucket[cursor] = _serialize_response(resp)
        else:
            bucket.append(_serialize_response(resp))
        self._entries[key] = bucket
        self._cursors[key] = cursor + 1
        self.save()
        return resp
