"""Deterministic compound-request preflight analyzer for Twiggy Genie.

Breaks multi-step user prompts into ordered tasks and upfront constraint/blocker
notes BEFORE the LLM runs, so:
- The LLM follows an explicit checklist instead of dropping clauses.
- Blocked tasks (e.g., 2 servings exceeding budget, closed/closing-soon shop,
  missing group/address) do NOT stop unblocked tasks from completing.
- preview_order does NOT prematurely cut off remaining group/address/blocker replies.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_CLAUSE_SPLIT_RE = re.compile(
    r"(?:\s*[;\n]+\s*|\s*,\s*(?:and\s+)?then\s+|\s+\bthen\b\s+|\s+\balso\b\s+)",
    re.IGNORECASE,
)

_GROUP_CANCEL_RE = re.compile(
    r"\b(?:delete|cancel|close|drop)\s+(?:the\s+|my\s+|this\s+|that\s+|open\s+)?group\b"
    r"|\bgroup(?:\s+order)?\s+(?:delete|cancel|close)\b",
    re.IGNORECASE,
)
_GROUP_CREATE_RE = re.compile(
    r"\b(?:make|create|start|open|initiate)\s+(?:a\s+|an\s+)?(?:new\s+)?group\b"
    r"|\bnew\s+group\s+(?:order|link)\b",
    re.IGNORECASE,
)
_GROUP_ADD_RE = re.compile(
    r"\b(?:add|put|save)\b.*\b(?:group|there|same item)\b",
    re.IGNORECASE,
)
_SHARE_LINK_RE = re.compile(r"\b(?:share|invite|copy)\b.*\blink\b|\blink\b", re.IGNORECASE)
_ADDRESS_CHANGE_RE = re.compile(
    r"\b(?:change|switch|update|use|set|deliver(?:\s+it)?\s+to|send(?:\s+it)?\s+to|"
    r"drop(?:\s+it)?\s+at)\b.*\b(?:address|location|home|office|work|gym|hostel|flat)\b"
    r"|\badd\b.*\b(?:address|location)\b",
    re.IGNORECASE,
)
_SEARCH_RE = re.compile(
    r"\b(?:find|search|show|suggest|recommend|best|compare|look\s+for)\b",
    re.IGNORECASE,
)
_ORDER_RE = re.compile(
    r"\b(?:order|buy|get\s+me|add\s+(?:\d+|one|two|three|four|five))\b",
    re.IGNORECASE,
)
_QTY_RE = re.compile(
    r"\b(\d+|one|two|three|four|five)\s+(?:servings?|plates?|pieces?|bowls?|items?|x|×)\b"
    r"|\b(\d+|one|two|three|four|five)\s*x\b"
    r"|\b(?:for|qty|quantity)\s+(\d+|one|two|three|four|five)\b",
    re.IGNORECASE,
)
_WORD_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_GROUP_NAME_RE = re.compile(
    r"\b(?:named?|called|of\s+name)\s+[\"']?([a-zA-Z0-9][a-zA-Z0-9 _-]{0,60}?)[\"']?"
    r"(?=\s*(?:[,.;]|$|\band\b|\bthen\b|\bshare\b|\bwith\b))",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PlannedTask:
    index: int
    kind: str
    clause: str
    depends_on: list[int] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TurnPlan:
    tasks: list[PlannedTask]
    is_compound: bool
    has_group_action: bool
    has_address_action: bool
    requested_quantity: int | None
    warnings: list[str]

    def to_prompt_block(self) -> str:
        if not self.tasks:
            return ""
        lines = ["Preflight request plan (follow EVERY unblocked step in order):"]
        for t in self.tasks:
            dep_txt = (
                f" [after step {', '.join(str(d) for d in t.depends_on)}]"
                if t.depends_on
                else ""
            )
            meta_txt = (
                f" ({', '.join(f'{k}={v}' for k, v in t.meta.items())})"
                if t.meta
                else ""
            )
            lines.append(f"  {t.index}. {t.kind}{dep_txt}{meta_txt}: \"{t.clause}\"")
        if self.warnings:
            lines.append("Upfront constraints & blocker rules:")
            for w in self.warnings:
                lines.append(f"  - {w}")
        if self.is_compound:
            lines.append(
                "Response structure for multi-step requests: group results clearly into "
                "(a) Completed actions (exact IDs/titles, `share_url`, `{qty} × {dish_name}`, "
                "updated address), (b) Blocked / needs your choice (exact numbers & options — "
                "NEVER silently downgrade requested quantity), and (c) Ready preview / next step."
            )
        return "\n".join(lines)


def _extract_qty(text: str) -> int | None:
    for m in _QTY_RE.finditer(text):
        raw = next((g for g in m.groups() if g), "").lower()
        val = int(raw) if raw.isdecimal() else _WORD_NUM.get(raw)
        if val is not None and 1 <= val <= 20:
            return val
    return None


def analyze_turn_request(
    user_text: str,
    *,
    profile_budget: int | None = None,
    active_groups: list[dict[str, Any]] | None = None,
    saved_addresses: list[dict[str, Any]] | None = None,
    serving_clock_ist: str | None = None,
) -> TurnPlan:
    """Deterministically decompose a user message into ordered tasks + upfront warnings."""
    cleaned = " ".join(user_text.strip().split())
    if not cleaned:
        return TurnPlan([], False, False, False, None, [])

    raw_clauses = [c.strip(" .") for c in _CLAUSE_SPLIT_RE.split(cleaned) if c.strip(" .")]
    if not raw_clauses:
        raw_clauses = [cleaned]

    tasks: list[PlannedTask] = []
    warnings: list[str] = []
    has_group = False
    has_address = False
    last_search_idx: int | None = None
    last_group_create_idx: int | None = None
    requested_qty: int | None = None

    for clause in raw_clauses:
        idx = len(tasks) + 1
        meta: dict[str, Any] = {}
        deps: list[int] = []

        if _GROUP_CANCEL_RE.search(clause):
            has_group = True
            kind = "group_cancel"
            if active_groups and len(active_groups) == 1:
                meta["target"] = active_groups[0]["title"]
            elif not active_groups:
                warnings.append(
                    "User asked to delete/cancel a group, but no active open group exists; "
                    "call manage_group_order(action='list') or state plainly none are open."
                )
        elif _GROUP_CREATE_RE.search(clause):
            has_group = True
            kind = "group_create"
            nm = _GROUP_NAME_RE.search(clause)
            if nm:
                meta["title"] = nm.group(1).strip()
            if _SHARE_LINK_RE.search(clause):
                meta["share_link"] = True
            last_group_create_idx = idx
        elif _SHARE_LINK_RE.search(clause) and last_group_create_idx is not None:
            has_group = True
            kind = "group_share_link"
            deps.append(last_group_create_idx)
        elif _GROUP_ADD_RE.search(clause) and (
            "there" in clause.lower()
            or "same item" in clause.lower()
            or "group" in clause.lower()
        ):
            has_group = True
            kind = "group_add_item"
            q = _extract_qty(clause)
            if q is not None:
                meta["qty"] = q
            if last_search_idx is not None:
                deps.append(last_search_idx)
            if last_group_create_idx is not None:
                deps.append(last_group_create_idx)
        elif _ADDRESS_CHANGE_RE.search(clause):
            has_address = True
            kind = "address_change"
            if saved_addresses:
                meta["saved_labels"] = ",".join(a["label"] for a in saved_addresses[:5])
        elif _SEARCH_RE.search(clause):
            kind = "search_dish"
            last_search_idx = idx
        elif _ORDER_RE.search(clause):
            kind = "cart_order"
            q = _extract_qty(clause)
            if q is not None:
                meta["qty"] = q
                requested_qty = q if requested_qty is None else requested_qty
            if last_search_idx is not None:
                deps.append(last_search_idx)
        else:
            kind = "instruction"

        tasks.append(PlannedTask(index=idx, kind=kind, clause=clause, depends_on=deps, meta=meta))

    distinct_kinds = {t.kind for t in tasks if t.kind != "instruction"}
    is_compound = (
        len(distinct_kinds) >= 2
        or len(tasks) >= 3
        or (has_group and _ORDER_RE.search(cleaned) is not None)
    )

    if requested_qty is not None and requested_qty > 1 and profile_budget is not None:
        warnings.append(
            f"Requested {requested_qty} servings against ₹{profile_budget} budget cap. "
            "Check full total (`qty × unit_price <= budget`). If BUDGET_EXCEEDED occurs, DO NOT "
            "silently downgrade to 1 serving — report the exact blocker & max affordable qty "
            "(and any cheaper matching variant) and ask whether to add 1 or change the dish/qty, "
            "while STILL completing all unblocked group/address steps."
        )
    if has_address:
        warnings.append(
            "Use manage_address (action=list|add|select) for saved delivery addresses in the "
            "same city. Switching address updates profile version and invalidates stale previews, "
            "so change address BEFORE calling preview_order."
        )
    if serving_clock_ist:
        warnings.append(
            f"Current shop serving clock: {serving_clock_ist} IST. Surface any CLOSING_SOON "
            "warning or ETA-past-close risk, and report reopen time if a shop is closed for hours."
        )

    return TurnPlan(
        tasks=tasks,
        is_compound=is_compound,
        has_group_action=has_group,
        has_address_action=has_address,
        requested_quantity=requested_qty,
        warnings=warnings,
    )
