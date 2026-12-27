"""M3.2 agent state machine, tool allowlist, argument validation, and payload sanitization."""

from __future__ import annotations

import re
from typing import Any, Literal

AgentState = Literal[
    "IDLE",
    "BROWSING",
    "CART_ACTIVE",
    "PREVIEW_PENDING",
    "HIGH_VALUE_PENDING",
    "ORDER_PLACED",
    "CANCELLED",
]

# Exact state-gated tool allowlist.
# place_order is ONLY exposed in PREVIEW_PENDING (and never in IDLE, CART_ACTIVE,
# or HIGH_VALUE_PENDING). In M3.3, an explicit user consent event further gates it.
ALLOWED_TOOLS_BY_STATE: dict[str, frozenset[str]] = {
    "IDLE": frozenset(
        {
            "search_restaurants",
            "get_menu",
            "view_cart",
            "add_to_cart",
            "track_order",
            "manage_group_order",
            "manage_address",
        }
    ),
    "BROWSING": frozenset(
        {
            "search_restaurants",
            "get_menu",
            "view_cart",
            "add_to_cart",
            "track_order",
            "manage_group_order",
            "manage_address",
        }
    ),
    "CART_ACTIVE": frozenset(
        {
            "search_restaurants",
            "get_menu",
            "view_cart",
            "add_to_cart",
            "preview_order",
            "track_order",
            "manage_group_order",
            "manage_address",
        }
    ),
    "PREVIEW_PENDING": frozenset(
        {
            "search_restaurants",
            "get_menu",
            "view_cart",
            "add_to_cart",
            "preview_order",
            "place_order",
            "track_order",
            "manage_group_order",
            "manage_address",
        }
    ),
    "HIGH_VALUE_PENDING": frozenset(
        {"view_cart", "preview_order", "track_order", "cancel_order"}
    ),
    "ORDER_PLACED": frozenset(
        {
            "search_restaurants",
            "get_menu",
            "view_cart",
            "add_to_cart",
            "track_order",
            "cancel_order",
            "manage_group_order",
            "manage_address",
        }
    ),
    "CANCELLED": frozenset(
        {
            "search_restaurants",
            "get_menu",
            "view_cart",
            "add_to_cart",
            "track_order",
            "manage_group_order",
            "manage_address",
        }
    ),
}

# Required parameter checks + allowed keys (never permit owner/user_id overrides).
_TOOL_PARAM_SPECS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "search_restaurants": (
        frozenset(),
        frozenset(
            {
                "city",
                "cuisine",
                "diet",
                "exclude_allergens",
                "query",
                "quantity",
                "max_price",
                "max_price_lt",
                "min_rating",
                "max_eta",
                "min_spice",
                "max_spice",
                "spicy",
                "limit",
            }
        ),
    ),
    "get_menu": (frozenset({"restaurant_id"}), frozenset({"restaurant_id"})),
    "add_to_cart": (
        frozenset({"dish_id"}),
        frozenset(
            {
                "dish_id",
                "quantity",
                "set_quantity",
                "remove",
                "swap_dish_id",
                "expected_version",
                "replace_restaurant",
                "extra_diet",
                "extra_allergens",
                "max_budget",
                "max_budget_lt",
            }
        ),
    ),
    "view_cart": (frozenset(), frozenset()),
    "preview_order": (frozenset(), frozenset({"expected_version"})),
    "place_order": (
        frozenset({"confirmation_id"}),
        frozenset({"confirmation_id", "idempotency_key"}),
    ),
    "track_order": (frozenset(), frozenset({"order_id"})),
    "cancel_order": (frozenset({"order_id"}), frozenset({"order_id", "reason"})),
    "manage_group_order": (
        frozenset({"action"}),
        frozenset({"action", "group_id", "group_title", "dish_id", "quantity"}),
    ),
    "manage_address": (
        frozenset({"action"}),
        frozenset({"action", "address_id", "label", "address_line", "set_default"}),
    ),
}

# Keys stripped from tool responses before sending back to LLM or storing in tool traces.
_UNTRUSTED_OR_SECRET_KEYS = frozenset(
    {
        "description",
        "raw_description",
        "token",
        "access_token",
        "password",
        "password_hash",
        "secret",
        "api_key",
        "authorization",
        "second_approval_challenge",
    }
)


def allowed_tools_for_state(state: str) -> frozenset[str]:
    return ALLOWED_TOOLS_BY_STATE.get(state, ALLOWED_TOOLS_BY_STATE["IDLE"])


def filter_tool_schemas_for_state(
    schemas: list[dict[str, Any]],
    state: str,
) -> list[dict[str, Any]]:
    allowed = allowed_tools_for_state(state)
    filtered: list[dict[str, Any]] = []
    for schema in schemas:
        fn = schema.get("function")
        if isinstance(fn, dict) and fn.get("name") in allowed:
            filtered.append(schema)
    return filtered


def validate_tool_arguments(tool_name: str, arguments: dict[str, Any]) -> tuple[bool, str | None]:
    """Validate required/allowed keys and basic types before calling MCP."""
    spec = _TOOL_PARAM_SPECS.get(tool_name)
    if spec is None:
        return False, f"Unknown tool '{tool_name}'"
    required, allowed = spec
    if "user_id" in arguments or "owner_id" in arguments:
        return False, "Tool callers cannot supply user_id or owner_id overrides"
    unknown = sorted(k for k in arguments if k not in allowed)
    if unknown:
        return False, f"Unexpected argument(s) for {tool_name}: {', '.join(unknown)}"
    missing = sorted(k for k in required if k not in arguments or arguments[k] in (None, ""))
    if missing:
        return False, f"Missing required argument(s) for {tool_name}: {', '.join(missing)}"
    if tool_name == "search_restaurants":
        if "quantity" in arguments:
            qty = arguments["quantity"]
            if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1 or qty > 50:
                return False, "quantity must be an integer between 1 and 50"
    if tool_name == "add_to_cart":
        if "set_quantity" in arguments and not isinstance(arguments["set_quantity"], bool):
            return False, "set_quantity must be a boolean"
        if "remove" in arguments and not isinstance(arguments["remove"], bool):
            return False, "remove must be a boolean"
        if "swap_dish_id" in arguments and arguments["swap_dish_id"] is not None:
            swap_id = arguments["swap_dish_id"]
            if not isinstance(swap_id, str) or not swap_id.strip():
                return False, "swap_dish_id must be a non-empty string"
        is_remove = bool(arguments.get("remove", False))
        is_set = bool(arguments.get("set_quantity", False))
        has_swap = arguments.get("swap_dish_id") is not None
        if is_remove and has_swap:
            return False, "Cannot combine remove=true with swap_dish_id"
        if "quantity" in arguments:
            qty = arguments["quantity"]
            if not isinstance(qty, int) or isinstance(qty, bool) or qty < 0 or qty > 50:
                return False, "quantity must be an integer between 0 and 50"
            if qty == 0 and has_swap:
                return False, "quantity must be >= 1 when swapping an item"
            if qty == 0 and not (is_remove or is_set):
                return False, "quantity must be >= 1 unless remove=true or set_quantity=true"
    if tool_name == "manage_group_order":
        action = str(arguments.get("action", "")).strip()
        if action not in {"list", "create", "cancel", "add", "set_quantity", "remove"}:
            return False, "action must be one of: list, create, cancel, add, set_quantity, remove"
        if action == "create" and "group_title" in arguments:
            gt = arguments["group_title"]
            if gt is not None and (
                not isinstance(gt, str) or not gt.strip() or len(gt.strip()) > 120
            ):
                return False, "group_title must be a non-empty string up to 120 characters"
        if action in {"add", "set_quantity", "remove"}:
            did = arguments.get("dish_id")
            if not isinstance(did, str) or not did.strip():
                return False, f"dish_id is required for manage_group_order action '{action}'"
        if action in {"add", "set_quantity"} and "quantity" in arguments:
            qty = arguments["quantity"]
            if not isinstance(qty, int) or isinstance(qty, bool) or qty < 0 or qty > 10_000:
                return False, "quantity must be an integer between 0 and 10000"
            if action == "add" and qty == 0:
                return False, "quantity must be >= 1 for action 'add'"
    if tool_name == "manage_address":
        action = str(arguments.get("action", "")).strip()
        if action not in {"list", "add", "select", "delete"}:
            return False, "action must be one of: list, add, select, delete"
        if action == "add":
            if "set_default" in arguments and not isinstance(arguments["set_default"], bool):
                return False, "set_default must be a boolean"
            lbl = arguments.get("label")
            line = arguments.get("address_line")
            if not isinstance(lbl, str) or not lbl.strip():
                return False, "label is required for manage_address action 'add'"
            if not isinstance(line, str) or not line.strip():
                return False, "address_line is required for manage_address action 'add'"
        if action in {"select", "delete"}:
            aid = arguments.get("address_id")
            lbl = arguments.get("label")
            if (not isinstance(aid, str) or not aid.strip()) and (
                not isinstance(lbl, str) or not lbl.strip()
            ):
                return False, f"address_id or label is required for manage_address '{action}'"
    return True, None


def sanitize_payload(value: Any) -> Any:
    """Recursively strip untrusted descriptions and secret-bearing keys from tool results."""
    if isinstance(value, dict):
        return {
            str(k): sanitize_payload(v)
            for k, v in value.items()
            if str(k).lower() not in _UNTRUSTED_OR_SECRET_KEYS
        }
    if isinstance(value, list):
        return [sanitize_payload(item) for item in value]
    return value


def extract_referenced_ids(
    current_refs: dict[str, Any],
    tool_name: str,
    arguments: dict[str, Any],
    result: dict[str, Any],
) -> dict[str, Any]:
    """Track last unambiguous dish/restaurant/cart/confirmation/order IDs across turns."""
    refs = dict(current_refs)
    if tool_name == "search_restaurants":
        restaurants = result.get("restaurants")
        if isinstance(restaurants, list) and len(restaurants) == 1:
            rid = restaurants[0].get("id") or restaurants[0].get("restaurant_id")
            if rid:
                refs["last_restaurant_id"] = str(rid)
    elif tool_name == "get_menu":
        rid = arguments.get("restaurant_id") or result.get("restaurant_id")
        if rid:
            refs["last_restaurant_id"] = str(rid)
    elif tool_name == "add_to_cart":
        did = arguments.get("dish_id")
        is_remove = bool(arguments.get("remove")) or (
            bool(arguments.get("set_quantity")) and arguments.get("quantity") == 0
        )
        if is_remove:
            items = result.get("items")
            if isinstance(items, list) and len(items) == 1 and isinstance(items[0], dict):
                rem_id = items[0].get("dish_id")
                if rem_id:
                    refs["last_dish_id"] = str(rem_id)
            elif did and refs.get("last_dish_id") == str(did):
                refs.pop("last_dish_id", None)
        elif did:
            refs["last_dish_id"] = str(did)
        if result.get("restaurant_id"):
            refs["last_restaurant_id"] = str(result["restaurant_id"])
        else:
            refs.pop("last_restaurant_id", None)
        if isinstance(result.get("version"), int):
            refs["last_cart_version"] = result["version"]
    elif tool_name == "view_cart":
        items = result.get("items")
        if isinstance(items, list) and len(items) == 1:
            item = items[0]
            if isinstance(item, dict) and item.get("dish_id"):
                refs["last_dish_id"] = str(item["dish_id"])
        if result.get("restaurant_id"):
            refs["last_restaurant_id"] = str(result["restaurant_id"])
        if isinstance(result.get("version"), int):
            refs["last_cart_version"] = result["version"]
    elif tool_name == "preview_order":
        cid = result.get("confirmation_id")
        if cid:
            refs["last_confirmation_id"] = str(cid)
        if isinstance(result.get("cart_version"), int):
            refs["last_cart_version"] = result["cart_version"]
    elif tool_name == "place_order":
        oid = result.get("order_id") or result.get("id")
        if oid:
            refs["last_order_id"] = str(oid)
    elif tool_name == "track_order":
        oid = result.get("order_id") or result.get("id")
        if oid:
            refs["last_order_id"] = str(oid)
    elif tool_name == "cancel_order":
        oid = result.get("order_id") or result.get("id") or arguments.get("order_id")
        if oid:
            refs["last_order_id"] = str(oid)
    return refs


def next_state_after_tool(
    current_state: str,
    tool_name: str,
    result: dict[str, Any],
    *,
    is_error: bool,
) -> tuple[str, str | None]:
    """Derive next AgentState and pending_confirmation_id from an authoritative MCP result."""
    if is_error:
        return current_state, None
    if tool_name == "search_restaurants" or tool_name == "get_menu":
        if current_state == "IDLE":
            return "BROWSING", None
        return current_state, None
    if tool_name == "add_to_cart":
        items = result.get("items")
        if isinstance(items, list) and len(items) == 0:
            return "BROWSING", None
        return "CART_ACTIVE", None
    if tool_name == "view_cart":
        items = result.get("items")
        if isinstance(items, list) and len(items) > 0:
            if current_state in ("IDLE", "BROWSING"):
                return "CART_ACTIVE", None
        elif current_state in ("CART_ACTIVE", "PREVIEW_PENDING"):
            return "BROWSING", None
        return current_state, None
    if tool_name == "preview_order":
        cid = result.get("confirmation_id")
        high_val = bool(
            result.get("high_value_approval_required") or result.get("high_value_required")
        )
        if cid:
            if high_val:
                return "HIGH_VALUE_PENDING", str(cid)
            return "PREVIEW_PENDING", str(cid)
        return current_state, None
    if tool_name == "place_order":
        return "ORDER_PLACED", None
    if tool_name == "cancel_order":
        status = str(result.get("status", "")).upper()
        if status == "CANCELLED":
            return "CANCELLED", None
        return current_state, None
    return current_state, None


def merge_restrictions(
    current: dict[str, Any],
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Persist monotonic tightening of session restrictions inferred from tool calls."""
    updated = dict(current)
    if tool_name in ("search_restaurants", "add_to_cart"):
        if arguments.get("max_spice") is not None:
            ms = arguments["max_spice"]
            prev = updated.get("max_spice")
            updated["max_spice"] = min(prev, ms) if isinstance(prev, int) else ms
        if arguments.get("spicy") is False:
            prev = updated.get("max_spice")
            updated["max_spice"] = min(prev, 2) if isinstance(prev, int) else 2
        extra_allergens = arguments.get("exclude_allergens") or arguments.get("extra_allergens")
        if isinstance(extra_allergens, list) and extra_allergens:
            prev_allergens = updated.get("allergens", [])
            merged = sorted({*prev_allergens, *(str(a).lower() for a in extra_allergens)})
            updated["allergens"] = merged
        budget = arguments.get("max_price") or arguments.get("max_budget")
        if isinstance(budget, (int, float)):
            prev_b = updated.get("max_budget")
            updated["max_budget"] = (
                min(prev_b, budget) if isinstance(prev_b, (int, float)) else budget
            )
    return updated


_DISH_ID_RE = re.compile(r"\bD\d{4}\b", re.IGNORECASE)
_SEARCH_STOPWORDS = frozenset(
    {
        "food",
        "dish",
        "dishes",
        "meal",
        "item",
        "items",
        "please",
        "pls",
        "for",
        "two",
        "the",
        "a",
        "an",
        "me",
        "i",
        "want",
        "order",
        "some",
        "something",
        "under",
        "in",
        "of",
        "with",
        "without",
        "no",
    }
)
_AMBIGUOUS_OPEN_RE = re.compile(
    r"^\s*(?:something\s+(?:nice|good|tasty|yummy|different|else)|"
    r"anything\s+(?:good|nice|tasty)?|"
    r"surprise\s+me|what(?:'s|\s+is)\s+good|what\s+should\s+i\s+(?:eat|order)|"
    r"recommend\s+something|idk|suggest\s+something)\s*[?.!]*\s*$",
    re.IGNORECASE,
)
_DEICTIC_EDIT_RE = re.compile(
    r"^(?:(?:please|(?:can|could|would)\s+you)\s+)*"
    r"(make\s+it\s+(?:two|three|2|3|double)|double\s+it|add\s+another|one\s+more|"
    r"same\s+again|less\s+spicy|more\s+spicy|make\s+that)\b",
    re.IGNORECASE,
)
def is_ambiguous_request(user_text: str, *, has_cart_items: bool) -> bool:
    """Detect clearly ambiguous requests that must clarify before any cart/order mutation.

    Covers:
      - Open-ended non-actionable prompts (e.g. 'something nice', 'surprise me').
      - Deictic cart edits (e.g. 'make it two') when the user's cart is empty.
    """
    cleaned = user_text.strip()
    if not cleaned:
        return True
    if _AMBIGUOUS_OPEN_RE.match(cleaned):
        return True
    if not has_cart_items and _DEICTIC_EDIT_RE.match(cleaned):
        return True
    return False


def extract_explicit_dish_ids(user_text: str) -> list[str]:
    """Extract deduplicated canonical dish IDs (D0001-D9999) explicitly named by the user."""
    seen: list[str] = []
    for match in _DISH_ID_RE.findall(user_text):
        upper = match.upper()
        if upper not in seen:
            seen.append(upper)
    return seen


def normalize_search_signature(arguments: dict[str, Any]) -> str:
    """Normalize search_restaurants arguments to catch semantically equivalent repeat loops."""

    def _norm_tokens(raw: Any) -> str:
        if not raw:
            return ""
        parts = re.split(r"[^a-z0-9]+", str(raw).lower())
        kept = sorted({p for p in parts if p and p not in _SEARCH_STOPWORDS})
        return " ".join(kept)

    city = str(arguments.get("city") or "").strip().lower()
    diet = str(arguments.get("diet") or "").strip().lower().replace("non_veg", "nonveg")
    cuisine = _norm_tokens(arguments.get("cuisine"))
    query = _norm_tokens(arguments.get("query"))
    max_p = arguments.get("max_price")
    max_plt = arguments.get("max_price_lt")
    max_eta = arguments.get("max_eta")
    allergens = sorted(
        {str(a).strip().lower() for a in (arguments.get("exclude_allergens") or []) if a}
    )
    return (
        f"c={city}|d={diet}|cu={cuisine}|q={query}"
        f"|qty={arguments.get('quantity', 1)}|p={max_p}|plt={max_plt}|e={max_eta}"
        f"|a={','.join(allergens)}"
        f"|rating={arguments.get('min_rating')}|min_spice={arguments.get('min_spice')}"
        f"|max_spice={arguments.get('max_spice')}|spicy={arguments.get('spicy')}"
    )
