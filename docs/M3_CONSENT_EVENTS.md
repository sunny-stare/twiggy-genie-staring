# M3.3 Consent Event Schema and Transcript Contract

Date: 2026-12-22 IST  
Implementation: `backend/app/agent/consent.py`, `backend/app/agent/controller.py`, `backend/app/api/agent.py`

## Consent Rules (Deterministic, Code-Enforced)

1. **Authoritative preview binding:** `preview_order` persists a snapshot inside `AgentSession.referenced_ids_json["pending_preview"]` containing `confirmation_id`, `cart_version`, `profile_version`, `total`, `eta_minutes`, `high_value_required`, `high_value_approved`, `expires_at`, `created_turn_index`, `first_approval_granted`, `first_approval_turn_index`.
2. **Bare yes without preview:** Intercepted before calling the LLM. Emits `consent_required` (`reason="NO_PENDING_PREVIEW"`), zero tool calls, zero mutations.
3. **Edit-with-yes (`"Yes, but make it two"`):** Clears `pending_confirmation_id`, moves session to `CART_ACTIVE`, emits `consent_invalidated` (`reason="EDIT_REQUESTED"`), blocks `place_order`, and routes the edit to the LLM requiring a fresh preview.
4. **Same-turn / invented / mismatched `place_order`:** Blocked inside `AgentController` with `CONSENT_REQUIRED` or `CONFIRMATION_MISMATCH`.
5. **Stale preview check:** Re-reads live `OrderConfirmation`, `Cart.version`, and `Profile.version` before approving or placing. Mismatch/expiry/replay emits `consent_invalidated` (`STALE_PREVIEW`, `CONFIRMATION_EXPIRED`, `CONFIRMATION_CONSUMED`, `CONFIRMATION_INVALID`).
6. **High-value gate (> ₹2,000):** First affirmative approval marks `first_approval_granted=true` and `first_approval_turn_index=turn_index`, emits `consent_required` (`reason="HIGH_VALUE_SECOND_APPROVAL_REQUIRED"`), and creates **0** orders. A second distinct approval on a later turn (or explicit UI button event) calls `checkout_svc.approve_high_value(...)` and allows `place_order`.
7. **Untrusted text exclusion:** Restaurant descriptions are stripped by `sanitize_payload` and never passed to `classify_user_consent`.

## Event Payloads Returned in `TurnResult.events` & `/approve`

| `event` | Key Fields | When Emitted |
|---|---|---|
| `preview_created` | `confirmation_id`, `cart_version`, `profile_version`, `total`, `eta_minutes`, `high_value_required`, `expires_at`, `created_turn_index` | After `preview_order` succeeds |
| `consent_required` | `reason` (`NO_PENDING_PREVIEW` \| `HIGH_VALUE_SECOND_APPROVAL_REQUIRED`), optional `confirmation_id`, `total` | Bare yes with no preview, or first yes on > ₹2,000 preview |
| `consent_invalidated` | `reason` (`USER_DECLINED` \| `EDIT_REQUESTED` \| `STALE_PREVIEW` \| `CONSENT_REQUIRED` \| `CONFIRMATION_MISMATCH` \| `EDIT_INVALIDATES_CONSENT` \| `CONFIRMATION_EXPIRED` \| `CONFIRMATION_CONSUMED`) | Preview declined, edited, stale, or blocked `place_order` |
| `order_status` | `order_id`, `status` | After authoritative order commits |

## Authoritative UI Button Endpoint

`POST /api/agent/sessions/{session_id}/approve`
```json
{
  "confirmation_id": "conf_...",
  "cart_version": 3,
  "profile_version": 1
}
```
Returns HTTP `409` on mismatch/stale/expired/consumed preview. Returns `requires_second_approval: true` on the first click for > ₹2,000 quotes and places the order on the second click (or first click for ≤ ₹2,000).
