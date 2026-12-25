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
        {"search_restaurants", "get_menu", "view_cart", "add_to_cart", "track_order"}
    ),
    "BROWSING": frozenset(
        {"search_restaurants", "get_menu", "view_cart", "add_to_cart", "track_order"}
    ),
    "CART_ACTIVE": frozenset(
        {
            "search_restaurants",
            "get_menu",
            "view_cart",
            "add_to_cart",
            "preview_order",
            "track_order",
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
        }
    ),
    "CANCELLED": frozenset(
        {"search_restaurants", "get_menu", "view_cart", "add_to_cart", "track_order"}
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
    if tool_name == "add_to_cart" and "quantity" in arguments:
        qty = arguments["quantity"]
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1 or qty > 50:
            return False, "quantity must be an integer between 1 and 50"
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
        if did:
            refs["last_dish_id"] = str(did)
        if result.get("restaurant_id"):
            refs["last_restaurant_id"] = str(result["restaurant_id"])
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
    r"\b(make\s+it\s+(?:two|three|2|3|double)|double\s+it|add\s+another|one\s+more|"
    r"same\s+again|less\s+spicy|more\s+spicy|make\s+that)\b",
    re.IGNORECASE,
)
_READ_ONLY_TOOLS = frozenset({"search_restaurants", "get_menu", "view_cart", "track_order"})


def read_only_tools_for_state(state: str) -> frozenset[str]:
    """Return only read-only tools permitted in the given state (no cart/order mutations)."""
    return allowed_tools_for_state(state) & _READ_ONLY_TOOLS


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
    if not has_cart_items and _DEICTIC_EDIT_RE.search(cleaned):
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
        f"|p={max_p}|plt={max_plt}|e={max_eta}|a={','.join(allergens)}"
    )
