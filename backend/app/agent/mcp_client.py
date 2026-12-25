"""Scoped MCP client over Streamable HTTP (/mcp) using the official Python MCP SDK."""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult, TextContent, Tool

from app.agent.policy import sanitize_payload

ResultT = TypeVar("ResultT")


@dataclass(frozen=True)
class MCPToolResult:
    ok: bool
    data: dict[str, Any]
    error_code: str | None
    latency_ms: float


class MCPToolClient(Protocol):
    async def list_tools(self) -> list[dict[str, Any]]:
        ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> MCPToolResult:
        ...


def _extract_result_payload(
    raw_result: CallToolResult, tool_name: str
) -> tuple[bool, dict[str, Any], str | None]:
    """Convert an MCP CallToolResult into a sanitized dict + optional contract error code."""
    payload: dict[str, Any]
    if raw_result.structured_content is not None:
        payload = raw_result.structured_content
    else:
        raw_text = "\n".join(
            block.text for block in raw_result.content if isinstance(block, TextContent)
        ).strip()
        if raw_result.is_error:
            # The SDK wraps server ToolError text in this prefix before sending it.
            raw_text = raw_text.removeprefix(f"Error executing tool {tool_name}: ")
        payload = {}
        if raw_text:
            try:
                decoded = json.loads(raw_text)
                payload = decoded if isinstance(decoded, dict) else {"value": decoded}
            except ValueError:
                payload = {"message": raw_text}

    if raw_result.is_error:
        code = str(payload.get("code", "TOOL_ERROR"))
        return False, sanitize_payload(payload), code
    return True, sanitize_payload(payload), None


def mcp_tools_to_openai_schemas(tools: Sequence[Tool | dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert MCP Tool metadata into OpenAI function-calling tool schemas."""
    schemas: list[dict[str, Any]] = []
    for tool in tools:
        if isinstance(tool, dict):
            name = str(tool.get("name", ""))
            desc = str(tool.get("description", ""))
            params = tool.get("inputSchema") or {"type": "object", "properties": {}}
        else:
            name = tool.name
            desc = tool.description or ""
            params = tool.input_schema
        if name:
            schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": desc,
                        "parameters": params,
                    },
                }
            )
    return schemas


class StreamableHTTPMCPClient:
    """Real scoped Streamable HTTP MCP client hitting exact /mcp with Bearer auth."""

    def __init__(
        self,
        mcp_url: str,
        bearer_token: str,
        *,
        timeout_seconds: float = 15.0,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        self.mcp_url = mcp_url
        self._headers = {"Authorization": f"Bearer {bearer_token}"}
        self.timeout_seconds = timeout_seconds
        self._external_http_client = http_client

    async def _run_with_session(
        self, action: Callable[[ClientSession], Awaitable[ResultT]]
    ) -> ResultT:
        if self._external_http_client is not None:
            async with streamable_http_client(
                self.mcp_url,
                http_client=self._external_http_client,
            ) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await action(session)
        async with httpx2.AsyncClient(
            headers=self._headers,
            timeout=self.timeout_seconds,
        ) as owned_client:
            async with streamable_http_client(
                self.mcp_url,
                http_client=owned_client,
            ) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await action(session)

    async def list_tools(self) -> list[dict[str, Any]]:
        async def _list(session: ClientSession) -> list[dict[str, Any]]:
            resp = await session.list_tools()
            return mcp_tools_to_openai_schemas(resp.tools)

        return await self._run_with_session(_list)

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> MCPToolResult:
        started = time.monotonic()

        async def _call(session: ClientSession) -> CallToolResult:
            return await session.call_tool(name, arguments=arguments)

        try:
            raw = await self._run_with_session(_call)
        except Exception as exc:
            latency_ms = (time.monotonic() - started) * 1000.0
            return MCPToolResult(
                ok=False,
                data={"code": "MCP_TRANSPORT_ERROR", "message": f"{type(exc).__name__}"},
                error_code="MCP_TRANSPORT_ERROR",
                latency_ms=latency_ms,
            )
        latency_ms = (time.monotonic() - started) * 1000.0
        ok, payload, error_code = _extract_result_payload(raw, name)
        return MCPToolResult(ok=ok, data=payload, error_code=error_code, latency_ms=latency_ms)
