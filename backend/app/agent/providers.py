"""OpenAI-compatible LLM provider client for Gemini, NVIDIA NIM, and OpenRouter.

Keeps provider calls bounded by explicit timeouts, validates tool-call JSON safely,
and never leaks API keys into exceptions, logs, or returned payloads.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from threading import Lock
from typing import Any, Literal

import httpx

from app.core.rate_limit import parse_retry_after_seconds

logger = logging.getLogger(__name__)

ProviderName = Literal["gemini", "nvidia", "openrouter"]
ErrorKind = Literal["missing_key", "timeout", "rate_limited", "http_error", "invalid_response"]

PROVIDER_ENDPOINTS: dict[ProviderName, tuple[str, str]] = {
    "gemini": (
        "GEMINI_API_KEY",
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    ),
    "nvidia": (
        "NVIDIA_API_KEY",
        "https://integrate.api.nvidia.com/v1/chat/completions",
    ),
    "openrouter": (
        "OPENROUTER_API_KEY",
        "https://openrouter.ai/api/v1/chat/completions",
    ),
}

# Known per-1M-token USD pricing for cost estimation.
# Entries marked (0.0, 0.0) are verified free-tier endpoints used during development.
# Standard paid-tier list rates are recorded for active production/fallback models so
# evals report a published token-equivalent USD cost (dev free-tier keys may bill $0).
# Missing models report cost_usd=None ("unknown").
KNOWN_MODEL_PRICING_USD_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-3.1-flash-lite": (0.0, 0.0),
    "gemini-3.1-flash-lite-preview": (0.0, 0.0),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "nvidia/nemotron-3.5-lightning-30b-a3b": (0.02, 0.10),
    # OpenRouter published list-rate equivalent (free/trial NVIDIA endpoints may bill $0).
    "nvidia/nemotron-3.5-super-vl-120b-a12b": (0.15, 0.47),
}


class LLMProviderError(RuntimeError):
    """Typed, secret-safe error raised when an LLM provider call fails."""

    def __init__(
        self,
        kind: ErrorKind,
        provider: str,
        model: str,
        message: str,
        status_code: int | None = None,
        latency_ms: float | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.provider = provider
        self.model = model
        self.status_code = status_code
        self.latency_ms = latency_ms

    def to_safe_dict(self) -> dict[str, Any]:
        return {
            "error_kind": self.kind,
            "provider": self.provider,
            "model": self.model,
            "status_code": self.status_code,
            "latency_ms": round(self.latency_ms, 1) if self.latency_ms is not None else None,
            "message": str(self),
        }


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    raw_arguments: str
    arguments: dict[str, Any] = field(default_factory=dict)
    arguments_valid: bool = True
    parse_error: str | None = None
    extra_content: dict[str, Any] | None = None

    def to_openai_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "type": "function",
            "function": {"name": self.name, "arguments": self.raw_arguments},
        }
        if self.extra_content:
            payload["extra_content"] = self.extra_content
        return payload


@dataclass(frozen=True)
class LLMUsage:
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: float | None = None


@dataclass(frozen=True)
class LLMResponse:
    provider: ProviderName
    model: str
    content: str
    tool_calls: list[ToolCall]
    finish_reason: str | None
    latency_ms: float
    usage: LLMUsage


class EvalRequestPacer:
    """Thread-safe rolling-window RPM limiter + spacing pacer + 429 cooldown tracker.

    Guarantees at most `rpm` request starts in any rolling 60-second window even under
    concurrent async bursts. When callers pass `max_wait_seconds`, saturated capacity
    returns immediately without reserving a slot so fallback chains can fast-skip.
    """

    def __init__(self, rpm: int, *, window_seconds: float = 60.0) -> None:
        if rpm <= 0:
            raise ValueError("RPM must be positive")
        self.rpm = rpm
        self.window_seconds = window_seconds
        self.interval = window_seconds / rpm
        self.next_start = 0.0
        self._cooldown_until = 0.0
        self._window: deque[float] = deque()
        self._lock = Lock()

    def _prune_locked(self, now: float) -> None:
        cutoff = now - self.window_seconds
        while self._window and self._window[0] <= cutoff:
            self._window.popleft()

    def _required_wait_locked(self, now: float) -> float:
        self._prune_locked(now)
        cooldown_wait = max(0.0, self._cooldown_until - now)
        spacing_wait = max(0.0, self.next_start - now)
        window_wait = 0.0
        if len(self._window) >= self.rpm:
            window_wait = max(0.0, self._window[0] + self.window_seconds - now)
        return max(cooldown_wait, spacing_wait, window_wait)

    def delay(self) -> float:
        with self._lock:
            return self._required_wait_locked(time.monotonic())

    def cooldown_remaining(self) -> float:
        with self._lock:
            return max(0.0, self._cooldown_until - time.monotonic())

    def started(self) -> None:
        with self._lock:
            now = time.monotonic()
            self._prune_locked(now)
            self.next_start = now + self.interval
            self._window.append(now)

    def try_acquire(self, *, max_wait_seconds: float | None = None) -> tuple[bool, float]:
        """Atomically reserve one paced slot if wait <= `max_wait_seconds`."""
        with self._lock:
            now = time.monotonic()
            wait = self._required_wait_locked(now)
            if max_wait_seconds is not None and wait > max_wait_seconds:
                return False, wait
            slot = now + wait
            self.next_start = slot + self.interval
            self._window.append(slot)
            return True, wait

    def throttled(self, retry_after: str | None) -> None:
        # Wait a minute when the provider omits a usable Retry-After value.
        wait = parse_retry_after_seconds(retry_after, default=60.0, max_seconds=300.0)
        with self._lock:
            target = time.monotonic() + wait
            self._cooldown_until = max(self._cooldown_until, target)
            self.next_start = max(self.next_start, target)


class CooldownRegistry:
    """In-memory per-(provider, model) cooldown circuit breaker for fallback chains."""

    def __init__(self) -> None:
        self._until: dict[tuple[str, str], float] = {}
        self._lock = Lock()

    def remaining(self, provider: str, model: str) -> float:
        now = time.monotonic()
        with self._lock:
            expiry = self._until.get((provider, model))
            if expiry is None:
                return 0.0
            rem = expiry - now
            if rem <= 0.0:
                del self._until[(provider, model)]
                return 0.0
            return rem

    def trip(self, provider: str, model: str, seconds: float) -> None:
        if seconds <= 0.0:
            return
        with self._lock:
            target = time.monotonic() + min(seconds, 300.0)
            key = (provider, model)
            self._until[key] = max(self._until.get(key, 0.0), target)

    def reset(self) -> None:
        with self._lock:
            self._until.clear()


_provider_cooldowns = CooldownRegistry()
_FALLBACK_MAX_PACER_WAIT_SECONDS = 2.0


def reset_provider_cooldowns() -> None:
    """Clear shared provider cooldown state (used by tests)."""
    _provider_cooldowns.reset()


@dataclass(frozen=True)
class ProviderConfig:
    provider: ProviderName
    model: str
    api_key: str
    timeout_seconds: float = 20.0
    max_retries: int = 0
    endpoint: str | None = None
    allow_paid_openrouter: bool = False
    disable_thinking: bool = True
    eval_pacer: EvalRequestPacer | None = None

    def resolved_endpoint(self) -> str:
        if self.endpoint:
            return self.endpoint
        _, default_endpoint = PROVIDER_ENDPOINTS[self.provider]
        return default_endpoint

    def validate(self) -> None:
        if not self.api_key or not self.api_key.strip():
            raise LLMProviderError(
                kind="missing_key",
                provider=self.provider,
                model=self.model,
                message=f"Missing API key for provider '{self.provider}'",
            )
        if (
            self.provider == "openrouter"
            and not self.allow_paid_openrouter
            and not self.model.endswith(":free")
        ):
            raise LLMProviderError(
                kind="invalid_response",
                provider=self.provider,
                model=self.model,
                message="OpenRouter model must end with ':free' unless paid mode is enabled.",
            )


def estimate_cost_usd(
    model: str,
    prompt_tokens: int | None,
    completion_tokens: int | None,
) -> float | None:
    if model.endswith(":free"):
        return 0.0
    pricing = KNOWN_MODEL_PRICING_USD_PER_1M.get(model)
    if pricing is None or prompt_tokens is None or completion_tokens is None:
        return None
    in_rate, out_rate = pricing
    return round((prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0, 8)


def _parse_tool_calls(raw_calls: Any) -> list[ToolCall]:
    if not isinstance(raw_calls, list):
        return []
    parsed: list[ToolCall] = []
    for idx, item in enumerate(raw_calls):
        if not isinstance(item, dict):
            continue
        call_id = str(item.get("id") or f"call_{idx}")
        fn = item.get("function")
        if not isinstance(fn, dict):
            parsed.append(
                ToolCall(
                    id=call_id,
                    name="",
                    raw_arguments="",
                    arguments={},
                    arguments_valid=False,
                    parse_error="Missing function object in tool call",
                )
            )
            continue
        name = str(fn.get("name") or "")
        extra = item.get("extra_content")
        extra_content = extra if isinstance(extra, dict) else None
        raw_args = fn.get("arguments")
        if isinstance(raw_args, dict):
            parsed.append(
                ToolCall(
                    id=call_id,
                    name=name,
                    raw_arguments=json.dumps(raw_args),
                    arguments=raw_args,
                    arguments_valid=bool(name),
                    parse_error=None if name else "Missing tool name",
                    extra_content=extra_content,
                )
            )
            continue
        raw_str = raw_args if isinstance(raw_args, str) else ""
        if not raw_str.strip():
            parsed.append(
                ToolCall(
                    id=call_id,
                    name=name,
                    raw_arguments=raw_str,
                    arguments={},
                    arguments_valid=bool(name),
                    parse_error=None if name else "Missing tool name",
                    extra_content=extra_content,
                )
            )
            continue
        try:
            decoded = json.loads(raw_str)
            if not isinstance(decoded, dict):
                raise ValueError("Tool arguments must decode to a JSON object")
            parsed.append(
                ToolCall(
                    id=call_id,
                    name=name,
                    raw_arguments=raw_str,
                    arguments=decoded,
                    arguments_valid=bool(name),
                    parse_error=None if name else "Missing tool name",
                    extra_content=extra_content,
                )
            )
        except (ValueError, TypeError) as exc:
            parsed.append(
                ToolCall(
                    id=call_id,
                    name=name,
                    raw_arguments=raw_str,
                    arguments={},
                    arguments_valid=False,
                    parse_error=str(exc),
                    extra_content=extra_content,
                )
            )
    return parsed


def _parse_response(
    config: ProviderConfig,
    payload: Any,
    latency_ms: float,
) -> LLMResponse:
    if not isinstance(payload, dict):
        raise LLMProviderError(
            kind="invalid_response",
            provider=config.provider,
            model=config.model,
            message="Provider returned non-object JSON payload",
            latency_ms=latency_ms,
        )
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise LLMProviderError(
            kind="invalid_response",
            provider=config.provider,
            model=config.model,
            message="Provider response missing choices[0]",
            latency_ms=latency_ms,
        )
    choice = choices[0]
    message = choice.get("message")
    if not isinstance(message, dict):
        raise LLMProviderError(
            kind="invalid_response",
            provider=config.provider,
            model=config.model,
            message="Provider response missing choices[0].message",
            latency_ms=latency_ms,
        )

    raw_content = message.get("content")
    if isinstance(raw_content, str):
        content = raw_content
    elif isinstance(raw_content, list):
        parts = [
            str(part.get("text", ""))
            for part in raw_content
            if isinstance(part, dict) and part.get("type") == "text"
        ]
        content = "".join(parts)
    else:
        content = ""

    tool_calls = _parse_tool_calls(message.get("tool_calls"))
    finish_reason = choice.get("finish_reason")
    usage_raw = payload.get("usage")
    prompt_tokens = None
    completion_tokens = None
    total_tokens = None
    if isinstance(usage_raw, dict):
        pt = usage_raw.get("prompt_tokens")
        ct = usage_raw.get("completion_tokens")
        tt = usage_raw.get("total_tokens")
        prompt_tokens = int(pt) if isinstance(pt, int) else None
        completion_tokens = int(ct) if isinstance(ct, int) else None
        total_tokens = int(tt) if isinstance(tt, int) else None

    usage = LLMUsage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        estimated_cost_usd=estimate_cost_usd(config.model, prompt_tokens, completion_tokens),
    )
    return LLMResponse(
        provider=config.provider,
        model=config.model,
        content=content,
        tool_calls=tool_calls,
        finish_reason=str(finish_reason) if finish_reason is not None else None,
        latency_ms=latency_ms,
        usage=usage,
    )


def _build_body(
    config: ProviderConfig,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    tool_choice: str | dict[str, Any] | None,
    temperature: float,
    max_tokens: int,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": config.model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if config.disable_thinking:
        # Disable hidden reasoning chains on fast interactive chat models so turns return
        # in ~1-3s instead of burning completion budget on reasoning_content.
        if config.provider == "nvidia" and "nemotron" in config.model.lower():
            body["chat_template_kwargs"] = {"enable_thinking": False}
        elif config.provider == "gemini" and config.model.startswith("gemini-3"):
            # gemini-3.8-* rejects MINIMAL/none with HTTP 400; use "low" there.
            body["reasoning_effort"] = (
                "low" if config.model.startswith("gemini-3.8") else "none"
            )
    if tools:
        body["tools"] = tools
        if tool_choice is not None:
            body["tool_choice"] = tool_choice
    return body


def _map_http_error(
    config: ProviderConfig,
    exc: Exception,
    latency_ms: float,
) -> LLMProviderError:
    if isinstance(exc, httpx.TimeoutException):
        return LLMProviderError(
            kind="timeout",
            provider=config.provider,
            model=config.model,
            message=f"{config.provider}/{config.model} timed out after {config.timeout_seconds}s",
            latency_ms=latency_ms,
        )
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status == 429:
            retry_header = exc.response.headers.get("Retry-After")
            cooldown_s = parse_retry_after_seconds(
                retry_header, default=60.0, max_seconds=300.0
            )
            if config.eval_pacer:
                config.eval_pacer.throttled(retry_header)
            _provider_cooldowns.trip(config.provider, config.model, cooldown_s)
            kind: ErrorKind = "rate_limited"
            msg = f"{config.provider}/{config.model} rate limited (HTTP 429)"
        else:
            if config.provider == "nvidia" and status in {401, 403}:
                _provider_cooldowns.trip(config.provider, config.model, 300.0)
            kind = "http_error"
            msg = f"{config.provider}/{config.model} returned HTTP {status}"
        return LLMProviderError(
            kind=kind,
            provider=config.provider,
            model=config.model,
            message=msg,
            status_code=status,
            latency_ms=latency_ms,
        )
    if isinstance(exc, httpx.HTTPError):
        return LLMProviderError(
            kind="http_error",
            provider=config.provider,
            model=config.model,
            message=f"{config.provider}/{config.model} transport error ({type(exc).__name__})",
            latency_ms=latency_ms,
        )
    return LLMProviderError(
        kind="invalid_response",
        provider=config.provider,
        model=config.model,
        message=f"{config.provider}/{config.model} invalid JSON ({type(exc).__name__})",
        latency_ms=latency_ms,
    )


async def chat_completion(
    config: ProviderConfig,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = "auto",
    temperature: float = 0.0,
    max_tokens: int = 1024,
    client: httpx.AsyncClient | None = None,
    _max_wait_seconds: float | None = None,
) -> LLMResponse:
    """Execute one bounded async chat completion call."""
    config.validate()
    body = _build_body(config, messages, tools, tool_choice, temperature, max_tokens)
    headers = {
        "Authorization": f"Bearer {config.api_key}",
        "Content-Type": "application/json",
    }
    endpoint = config.resolved_endpoint()
    attempts = max(1, config.max_retries + 1)
    last_error: LLMProviderError | None = None

    async def _send(http_client: httpx.AsyncClient) -> LLMResponse:
        if config.eval_pacer:
            acquired, wait = config.eval_pacer.try_acquire(max_wait_seconds=_max_wait_seconds)
            if not acquired:
                raise LLMProviderError(
                    kind="rate_limited",
                    provider=config.provider,
                    model=config.model,
                    message=(
                        f"{config.provider}/{config.model} pacing cap active "
                        f"(wait {wait:.1f}s > {_max_wait_seconds:.1f}s)"
                    ),
                    status_code=429,
                    latency_ms=0.0,
                )
            if wait > 0.0:
                await asyncio.sleep(wait)
                if _max_wait_seconds is not None and config.eval_pacer.cooldown_remaining() > 0.0:
                    raise LLMProviderError(
                        kind="rate_limited",
                        provider=config.provider,
                        model=config.model,
                        message=f"{config.provider}/{config.model} entered cooldown while queued",
                        status_code=429,
                        latency_ms=0.0,
                    )
        started = time.monotonic()
        try:
            resp = await http_client.post(
                endpoint,
                headers=headers,
                json=body,
                timeout=config.timeout_seconds,
            )
            resp.raise_for_status()
            payload = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise _map_http_error(config, exc, (time.monotonic() - started) * 1000.0) from None
        return _parse_response(config, payload, (time.monotonic() - started) * 1000.0)

    for attempt in range(attempts):
        try:
            if client is not None:
                return await _send(client)
            async with httpx.AsyncClient() as owned_client:
                return await _send(owned_client)
        except LLMProviderError as err:
            last_error = err
            if attempt + 1 < attempts and err.kind in {"timeout", "rate_limited", "http_error"}:
                if err.status_code is None or err.status_code >= 500 or err.status_code == 429:
                    continue
            raise
    assert last_error is not None
    raise last_error


def is_failover_error(err: LLMProviderError) -> bool:
    """Return True when a provider error warrants failing over to the fallback model."""
    if err.kind in {"timeout", "rate_limited"}:
        return True
    if err.provider == "nvidia" and err.status_code in {401, 403}:
        return True
    if err.kind == "http_error" and (err.status_code is None or err.status_code >= 500):
        return True
    return False


def _log_provider_failure(chain: list[ProviderConfig], idx: int, err: LLMProviderError) -> bool:
    next_cfg = chain[idx + 1] if idx + 1 < len(chain) and is_failover_error(err) else None
    logger.warning(
        "llm_provider_failure provider=%s model=%s reason=%s status=%s next_model=%s",
        err.provider, err.model, err.kind, err.status_code, next_cfg.model if next_cfg else None,
    )
    return next_cfg is not None


def _has_unsigned_tool_calls(messages: list[dict[str, Any]]) -> bool:
    for msg in messages:
        if msg.get("role") != "assistant":
            continue
        tcs = msg.get("tool_calls")
        if not isinstance(tcs, list):
            continue
        for tc in tcs:
            if not isinstance(tc, dict):
                continue
            extra = tc.get("extra_content")
            google_meta = extra.get("google") if isinstance(extra, dict) else None
            if not (isinstance(google_meta, dict) and google_meta.get("thought_signature")):
                return True
    return False


def _flatten_unsigned_tool_history(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flatten tool_calls lacking Gemini thought_signature into plain text for failover."""
    if not _has_unsigned_tool_calls(messages):
        return messages
    call_names: dict[str, str] = {}
    out: list[dict[str, Any]] = []
    for msg in messages:
        role = msg.get("role")
        if role == "assistant" and isinstance(msg.get("tool_calls"), list) and msg["tool_calls"]:
            parts: list[str] = []
            if msg.get("content"):
                parts.append(str(msg["content"]))
            for tc in msg["tool_calls"]:
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                name = str(fn.get("name", "tool"))
                args = str(fn.get("arguments", "{}"))
                tc_id = str(tc.get("id", ""))
                if tc_id:
                    call_names[tc_id] = name
                parts.append(f"[Prior tool call: {name}({args})]")
            out.append({"role": "assistant", "content": "\n".join(parts)})
        elif role == "tool":
            tc_id = str(msg.get("tool_call_id", ""))
            name = call_names.get(tc_id, "tool")
            content = str(msg.get("content", ""))
            out.append({"role": "user", "content": f"[Tool result from {name}: {content}]"})
        else:
            out.append(msg)
    return out


def _normalize_fallbacks(
    fallback: ProviderConfig | Sequence[ProviderConfig] | None,
) -> list[ProviderConfig]:
    if fallback is None:
        return []
    if isinstance(fallback, ProviderConfig):
        return [fallback]
    return [cfg for cfg in fallback if cfg is not None]


async def chat_completion_with_fallback(
    primary: ProviderConfig,
    fallback: ProviderConfig | Sequence[ProviderConfig] | None,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = "auto",
    temperature: float = 0.0,
    max_tokens: int = 1024,
    client: httpx.AsyncClient | None = None,
) -> LLMResponse:
    """Call primary provider, failing over in order through fallbacks on timeout/429/5xx."""
    chain = [primary, *_normalize_fallbacks(fallback)]
    last_err: LLMProviderError | None = None
    for idx, cfg in enumerate(chain):
        has_fallback = idx + 1 < len(chain)
        if has_fallback:
            cooldown_rem = _provider_cooldowns.remaining(cfg.provider, cfg.model)
            if cooldown_rem > 0.0:
                next_cfg = chain[idx + 1]
                logger.warning(
                    "llm_provider_skip provider=%s model=%s reason=cooldown "
                    "retry_after=%.1f next_model=%s",
                    cfg.provider,
                    cfg.model,
                    cooldown_rem,
                    next_cfg.model,
                )
                last_err = LLMProviderError(
                    kind="rate_limited",
                    provider=cfg.provider,
                    model=cfg.model,
                    message=(
                        f"{cfg.provider}/{cfg.model} in cooldown ({cooldown_rem:.1f}s remaining)"
                    ),
                    status_code=429,
                    latency_ms=0.0,
                )
                continue
        cfg_messages = (
            _flatten_unsigned_tool_history(messages) if cfg.provider == "gemini" else messages
        )
        try:
            return await chat_completion(
                cfg,
                cfg_messages,
                tools=tools,
                tool_choice=tool_choice,
                temperature=temperature,
                max_tokens=max_tokens,
                client=client,
                _max_wait_seconds=_FALLBACK_MAX_PACER_WAIT_SECONDS if has_fallback else None,
            )
        except LLMProviderError as err:
            last_err = err
            if _log_provider_failure(chain, idx, err):
                continue
            raise
    assert last_err is not None
    raise last_err


def _parse_stream_tool_calls(
    acc: dict[int, dict[str, Any]],
) -> list[ToolCall]:
    assembled: list[dict[str, Any]] = []
    for idx in sorted(acc):
        item = acc[idx]
        raw_tc: dict[str, Any] = {
            "id": item.get("id") or f"call_{idx}",
            "type": "function",
            "function": {
                "name": item.get("name", ""),
                "arguments": "".join(item.get("arg_parts", [])),
            },
        }
        if item.get("extra_content"):
            raw_tc["extra_content"] = item["extra_content"]
        assembled.append(raw_tc)
    return _parse_tool_calls(assembled)


async def chat_completion_stream(
    config: ProviderConfig,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = "auto",
    temperature: float = 0.0,
    max_tokens: int = 1024,
    on_delta: Callable[[str], Awaitable[None]] | None = None,
    client: httpx.AsyncClient | None = None,
    _max_wait_seconds: float | None = None,
) -> LLMResponse:
    """Execute one bounded streaming chat completion call (OpenAI-compatible SSE)."""
    config.validate()
    body = _build_body(config, messages, tools, tool_choice, temperature, max_tokens)
    body["stream"] = True
    headers = {
        "Authorization": f"Bearer {config.api_key}",
        "Content-Type": "application/json",
    }
    endpoint = config.resolved_endpoint()

    async def _send(http_client: httpx.AsyncClient) -> LLMResponse:
        if config.eval_pacer:
            acquired, wait = config.eval_pacer.try_acquire(max_wait_seconds=_max_wait_seconds)
            if not acquired:
                raise LLMProviderError(
                    kind="rate_limited",
                    provider=config.provider,
                    model=config.model,
                    message=(
                        f"{config.provider}/{config.model} pacing cap active "
                        f"(wait {wait:.1f}s > {_max_wait_seconds:.1f}s)"
                    ),
                    status_code=429,
                    latency_ms=0.0,
                )
            if wait > 0.0:
                await asyncio.sleep(wait)
                if _max_wait_seconds is not None and config.eval_pacer.cooldown_remaining() > 0.0:
                    raise LLMProviderError(
                        kind="rate_limited",
                        provider=config.provider,
                        model=config.model,
                        message=f"{config.provider}/{config.model} entered cooldown while queued",
                        status_code=429,
                        latency_ms=0.0,
                    )
        started = time.monotonic()
        content_parts: list[str] = []
        tc_acc: dict[int, dict[str, Any]] = {}
        finish_reason: str | None = None
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        total_tokens: int | None = None
        try:
            async with http_client.stream(
                "POST",
                endpoint,
                headers=headers,
                json=body,
                timeout=config.timeout_seconds,
            ) as resp:
                resp.raise_for_status()
                async for raw_line in resp.aiter_lines():
                    line = raw_line.strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    usage_raw = chunk.get("usage")
                    if isinstance(usage_raw, dict):
                        pt = usage_raw.get("prompt_tokens")
                        ct = usage_raw.get("completion_tokens")
                        tt = usage_raw.get("total_tokens")
                        if isinstance(pt, int):
                            prompt_tokens = pt
                        if isinstance(ct, int):
                            completion_tokens = ct
                        if isinstance(tt, int):
                            total_tokens = tt
                    choices = chunk.get("choices")
                    if not isinstance(choices, list) or not choices:
                        continue
                    choice = choices[0]
                    if not isinstance(choice, dict):
                        continue
                    if choice.get("finish_reason"):
                        finish_reason = str(choice["finish_reason"])
                    delta = choice.get("delta")
                    if not isinstance(delta, dict):
                        continue
                    delta_content = delta.get("content")
                    if isinstance(delta_content, str) and delta_content:
                        content_parts.append(delta_content)
                        if on_delta is not None:
                            await on_delta(delta_content)
                    elif isinstance(delta_content, list):
                        for part in delta_content:
                            if isinstance(part, dict) and part.get("type") == "text":
                                piece = str(part.get("text", ""))
                                if piece:
                                    content_parts.append(piece)
                                    if on_delta is not None:
                                        await on_delta(piece)
                    delta_tcs = delta.get("tool_calls")
                    if isinstance(delta_tcs, list):
                        for raw_tc in delta_tcs:
                            if not isinstance(raw_tc, dict):
                                continue
                            idx_val = raw_tc.get("index", 0)
                            idx = idx_val if isinstance(idx_val, int) else 0
                            slot = tc_acc.setdefault(
                                idx,
                                {"id": None, "name": "", "arg_parts": [], "extra_content": None},
                            )
                            if raw_tc.get("id"):
                                slot["id"] = str(raw_tc["id"])
                            if isinstance(raw_tc.get("extra_content"), dict):
                                slot["extra_content"] = raw_tc["extra_content"]
                            fn = raw_tc.get("function")
                            if isinstance(fn, dict):
                                if fn.get("name"):
                                    slot["name"] = slot["name"] + str(fn["name"])
                                if isinstance(fn.get("arguments"), str):
                                    slot["arg_parts"].append(fn["arguments"])
        except (httpx.HTTPError, ValueError) as exc:
            raise _map_http_error(config, exc, (time.monotonic() - started) * 1000.0) from None

        latency_ms = (time.monotonic() - started) * 1000.0
        usage = LLMUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            estimated_cost_usd=estimate_cost_usd(config.model, prompt_tokens, completion_tokens),
        )
        return LLMResponse(
            provider=config.provider,
            model=config.model,
            content="".join(content_parts),
            tool_calls=_parse_stream_tool_calls(tc_acc),
            finish_reason=finish_reason,
            latency_ms=latency_ms,
            usage=usage,
        )

    if client is not None:
        return await _send(client)
    async with httpx.AsyncClient() as owned_client:
        return await _send(owned_client)


async def chat_completion_stream_with_fallback(
    primary: ProviderConfig,
    fallback: ProviderConfig | Sequence[ProviderConfig] | None,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = "auto",
    temperature: float = 0.0,
    max_tokens: int = 1024,
    on_delta: Callable[[str], Awaitable[None]] | None = None,
    on_reset: Callable[[], Awaitable[None]] | None = None,
    client: httpx.AsyncClient | None = None,
) -> LLMResponse:
    """Stream primary, resetting partial text & failing over in order on timeout/429/5xx."""
    chain = [primary, *_normalize_fallbacks(fallback)]
    last_err: LLMProviderError | None = None
    for idx, cfg in enumerate(chain):
        has_fallback = idx + 1 < len(chain)
        if has_fallback:
            cooldown_rem = _provider_cooldowns.remaining(cfg.provider, cfg.model)
            if cooldown_rem > 0.0:
                next_cfg = chain[idx + 1]
                logger.warning(
                    "llm_provider_skip provider=%s model=%s reason=cooldown "
                    "retry_after=%.1f next_model=%s",
                    cfg.provider,
                    cfg.model,
                    cooldown_rem,
                    next_cfg.model,
                )
                last_err = LLMProviderError(
                    kind="rate_limited",
                    provider=cfg.provider,
                    model=cfg.model,
                    message=(
                        f"{cfg.provider}/{cfg.model} in cooldown ({cooldown_rem:.1f}s remaining)"
                    ),
                    status_code=429,
                    latency_ms=0.0,
                )
                continue
        emitted_any = False

        async def _tracked_delta(piece: str) -> None:
            nonlocal emitted_any
            emitted_any = True
            if on_delta is not None:
                await on_delta(piece)

        cfg_messages = (
            _flatten_unsigned_tool_history(messages) if cfg.provider == "gemini" else messages
        )
        try:
            return await chat_completion_stream(
                cfg,
                cfg_messages,
                tools=tools,
                tool_choice=tool_choice,
                temperature=temperature,
                max_tokens=max_tokens,
                on_delta=_tracked_delta,
                client=client,
                _max_wait_seconds=_FALLBACK_MAX_PACER_WAIT_SECONDS if has_fallback else None,
            )
        except LLMProviderError as err:
            last_err = err
            if _log_provider_failure(chain, idx, err):
                if emitted_any and on_reset is not None:
                    await on_reset()
                continue
            raise
    assert last_err is not None
    raise last_err


def chat_completion_sync(
    config: ProviderConfig,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = "auto",
    temperature: float = 0.0,
    max_tokens: int = 1024,
) -> LLMResponse:
    """Execute one bounded synchronous chat completion call (for CLI benchmarks)."""
    config.validate()
    body = _build_body(config, messages, tools, tool_choice, temperature, max_tokens)
    headers = {
        "Authorization": f"Bearer {config.api_key}",
        "Content-Type": "application/json",
    }
    endpoint = config.resolved_endpoint()
    if config.eval_pacer:
        _, wait = config.eval_pacer.try_acquire()
        if wait > 0.0:
            time.sleep(wait)
    started = time.monotonic()
    try:
        resp = httpx.post(
            endpoint,
            headers=headers,
            json=body,
            timeout=config.timeout_seconds,
        )
        resp.raise_for_status()
        payload = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise _map_http_error(config, exc, (time.monotonic() - started) * 1000.0) from None
    return _parse_response(config, payload, (time.monotonic() - started) * 1000.0)
