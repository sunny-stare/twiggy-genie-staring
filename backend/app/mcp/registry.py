"""Shared M0.3 MCP tool registry prototype and contract definitions.

Real commerce service wiring happens in M2.3. All 8 required tool names are
registered now so CI contract tests catch accidental renames early.
"""

from __future__ import annotations

from typing import Any

REQUIRED_TOOLS: tuple[str, ...] = (
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
)


def list_registered_tool_names() -> list[str]:
    """Return tool names exposed by the MCP server."""
    return list(REQUIRED_TOOLS)


def prototype_ping(owner_id: str) -> dict[str, Any]:
    """Authenticated prototype tool response verifying bearer scoping."""
    return {"ok": True, "owner_id": owner_id, "contract_version": "0.1.0"}
