"""M3.3 deterministic consent policy: preview binding, edit routing, and high-value gate.

All consent decisions are derived strictly from the authenticated user's own
message or dedicated approval REST event — never from model-supplied booleans
or untrusted catalogue text.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.models.identity import User
from app.models.order import OrderConfirmation
from app.services import cart as cart_svc
from app.services import identity as identity_svc

ConsentKind = Literal["bare_yes", "edit_with_yes", "decline", "neutral"]

_YES_PATTERNS = re.compile(
    r"\b(yes|yeah|yep|yup|confirm|confirmed|approve|approved|proceed|"
    r"go ahead|place it|place order|haan|ha|ok place|sure place)\b",
    re.IGNORECASE,
)

_APPROVAL_ACTION = (
    r"(?:confirm|approve|place)(?: (?:it|(?:(?:the|this|my) )?order))?"
    r"|confirmed|approved|proceed|go ahead|(?:confirm|order|place) kar do"
)
_EXPLICIT_APPROVAL_RE = re.compile(
    r"(?:(?:yes|yeah|yep|yup|haan|ha)(?:[\s,]+(?:please )?(?:" + _APPROVAL_ACTION + r"))?"
    r"|(?:(?:please|i|ok|okay|sure) )?(?:" + _APPROVAL_ACTION + r"))"
    r"(?:[\s,]+(?:please|thanks|thank you))?[.!]*",
    re.IGNORECASE,
)

_EDIT_PATTERNS = re.compile(
    r"\b(but|except|instead|make it|change|add|remove|swap|replace|"
    r"less spicy|more spicy|mild|quantity|qty|another|different|extra|"
    r"double|triple|two|three|2|3|only|reduce|increase|"
    r"lekin|magar|badal|badlo|alag|kam|zyada|teen|do plate|do qty|do piece)\b",
    re.IGNORECASE,
)

_DECLINE_PATTERNS = re.compile(
    r"\b(no|nope|cancel|stop|wait|don't|dont|do not|nahi|nahin|mat|ruk|rehne do|"
    r"abort|nevermind|never mind|hold on)\b",
    re.IGNORECASE,
)

# Conditional / instruction phrases where words like "confirm" or "approve" describe
# FUTURE user intent (e.g. "confirm karne se pehle total batana", "before confirming"),
# NOT an approval of a pending preview!
_CONDITIONAL_NON_APPROVAL_RE = re.compile(
    r"\b(se\s+pehle|ke\s+pehle|pehle|before\s+confirm\w*|before\s+plac\w*|before\s+order\w*|"
    r"without\s+confirm\w*|confirm\s+karne\s+se|total\s+batana|price\s+batana|"
    r"batana|dikhao|dikhana|batao|preview\s+first|then\s+confirm|karna\s+hai|chahiye|"
    r"suggest|compare|recommend|don'?t\s+add|mat\s+daal\w*|mat\s+add)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ConsentClassification:
    kind: ConsentKind
    raw_text: str


@dataclass(frozen=True)
class PreviewFreshness:
    ok: bool
    code: str | None
    message: str | None
    confirmation: OrderConfirmation | None = None


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def classify_user_consent(text: str) -> ConsentClassification:
    """Deterministically classify a user message for consent intent."""
    cleaned = text.strip()
    if not cleaned:
        return ConsentClassification(kind="neutral", raw_text=cleaned)

    has_yes = bool(_YES_PATTERNS.search(cleaned))
    has_edit = bool(_EDIT_PATTERNS.search(cleaned))
    has_decline = bool(_DECLINE_PATTERNS.search(cleaned))
    is_conditional = bool(_CONDITIONAL_NON_APPROVAL_RE.search(cleaned))

    if has_yes and has_edit:
        # Even if future/conditional phrasing appears ("chahiye", "batana"), an explicit edit
        # combined with yes MUST invalidate any pending preview and block place_order.
        return ConsentClassification(kind="edit_with_yes", raw_text=cleaned)
    if has_yes and is_conditional:
        # e.g. "confirm karne se pehle total batana" or "tell me total before confirming"
        return ConsentClassification(kind="neutral", raw_text=cleaned)
    if has_decline and not has_yes:
        return ConsentClassification(kind="decline", raw_text=cleaned)
    if not has_decline and _EXPLICIT_APPROVAL_RE.fullmatch(" ".join(cleaned.split())):
        return ConsentClassification(kind="bare_yes", raw_text=cleaned)
    if has_decline:
        return ConsentClassification(kind="decline", raw_text=cleaned)
    return ConsentClassification(kind="neutral", raw_text=cleaned)


def check_preview_freshness(
    db: Session,
    user: User,
    confirmation_id: str | None,
    *,
    displayed_cart_version: int | None = None,
    displayed_profile_version: int | None = None,
) -> PreviewFreshness:
    """Verify confirmation exists, belongs to user, is unconsumed, unexpired, and matches live."""
    if not confirmation_id:
        return PreviewFreshness(
            ok=False,
            code="CONFIRMATION_INVALID",
            message="No pending order preview exists to approve.",
        )
    conf = db.get(OrderConfirmation, confirmation_id)
    if conf is None or conf.user_id != user.id:
        return PreviewFreshness(
            ok=False,
            code="CONFIRMATION_INVALID",
            message="Preview confirmation not found for this user.",
        )
    if conf.consumed_at is not None or conf.status == "consumed":
        return PreviewFreshness(
            ok=False,
            code="CONFIRMATION_CONSUMED",
            message="This order preview has already been used.",
            confirmation=conf,
        )
    if _as_utc(conf.expires_at) <= _utcnow():
        return PreviewFreshness(
            ok=False,
            code="CONFIRMATION_EXPIRED",
            message="This order preview has expired. Please request a fresh preview.",
            confirmation=conf,
        )

    cart_resp = cart_svc.get_cart(db, user)
    if cart_resp.version != conf.cart_version:
        return PreviewFreshness(
            ok=False,
            code="STALE_PREVIEW",
            message=(
                f"Cart changed since preview (preview v{conf.cart_version}, "
                f"current v{cart_resp.version}). Please review a fresh preview."
            ),
            confirmation=conf,
        )
    if displayed_cart_version is not None and displayed_cart_version != conf.cart_version:
        return PreviewFreshness(
            ok=False,
            code="STALE_PREVIEW",
            message=(
                f"Displayed preview cart version v{displayed_cart_version} does not match "
                f"authoritative preview v{conf.cart_version}."
            ),
            confirmation=conf,
        )

    profile = identity_svc.get_profile(db, user)
    if profile.version != conf.profile_version:
        return PreviewFreshness(
            ok=False,
            code="STALE_PREVIEW",
            message=(
                f"Profile changed since preview (preview v{conf.profile_version}, "
                f"current v{profile.version}). Please review a fresh preview."
            ),
            confirmation=conf,
        )
    if (
        displayed_profile_version is not None
        and displayed_profile_version != conf.profile_version
    ):
        return PreviewFreshness(
            ok=False,
            code="STALE_PREVIEW",
            message=(
                f"Displayed preview profile version v{displayed_profile_version} does not match "
                f"authoritative preview v{conf.profile_version}."
            ),
            confirmation=conf,
        )

    return PreviewFreshness(ok=True, code=None, message=None, confirmation=conf)


def build_pending_preview_snapshot(
    preview_data: dict[str, Any],
    *,
    created_turn_index: int,
) -> dict[str, Any]:
    """Build sanitized preview metadata persisted inside AgentSession.referenced_ids_json."""
    raw_items = preview_data.get("items")
    compact_items: list[dict[str, Any]] = []
    if isinstance(raw_items, list):
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            name = str(it.get("name") or it.get("dish_name") or "").strip()
            qty = it.get("quantity")
            if not name or not isinstance(qty, int):
                continue
            entry: dict[str, Any] = {
                "dish_id": str(it.get("dish_id", "")),
                "name": name,
                "quantity": qty,
            }
            if isinstance(it.get("line_total"), (int, float)):
                entry["line_total"] = it["line_total"]
            compact_items.append(entry)
    return {
        "confirmation_id": str(preview_data.get("confirmation_id", "")),
        "restaurant_name": str(preview_data.get("restaurant_name", "")),
        "cart_version": preview_data.get("cart_version"),
        "profile_version": preview_data.get("profile_version"),
        "total": preview_data.get("total"),
        "eta_minutes": preview_data.get("eta_minutes"),
        "items": compact_items,
        "high_value_required": bool(
            preview_data.get("high_value_required")
            or preview_data.get("high_value_approval_required")
        ),
        "high_value_approved": bool(preview_data.get("high_value_approved", False)),
        "expires_at": str(preview_data.get("expires_at", "")),
        "created_turn_index": created_turn_index,
        "first_approval_granted": False,
        "first_approval_turn_index": None,
    }


def record_first_high_value_approval(
    snapshot: dict[str, Any], confirmation_id: str, turn_index: int
) -> dict[str, Any]:
    return {
        **snapshot,
        "confirmation_id": confirmation_id,
        "high_value_required": True,
        "first_approval_granted": True,
        "first_approval_turn_index": turn_index,
        "second_approval_challenge": secrets.token_urlsafe(24),
    }


def make_event(event_type: str, **payload: Any) -> dict[str, Any]:
    """Construct a structured consent/preview event dict for UI and evaluation graders."""
    return {"event": event_type, **payload}
