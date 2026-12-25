# Architecture

## Overview

One modular Python application (FastAPI `0.168.4` + SQLAlchemy `2.1.10` + Psycopg `3.3.10` + Alembic `1.20.1` + official MCP SDK `2.4.0` over Streamable HTTP), a database-backed order lifecycle simulator worker, and PostgreSQL (SQLite supported for local tests and eval runs). Caddy serves built React `18.3` / TypeScript `5.7` / Vite `6.0` static assets and routes HTTPS requests to `/api` and `/mcp` on a single origin.

```text
Browser (React/TS) -> REST /api/agent/sessions* <-> AgentController <-> Tool-calling LLM
                                                        |       (primary: gemini-3.5-flash-lite)
                                                        |       (fallback: nvidia/nemotron-3.5-lightning-30b-a3b)
                                           StreamableHTTPMCPClient -+
External MCP Client (Inspector / SDK) ------------------------------+-> /mcp -+
Browser REST requests ----------------------------------------------+-> /api -+-> Shared commerce services -> PostgreSQL
Browser <- SSE /api/orders/{id}/stream <- persisted OrderEvent rows <- CAS lifecycle worker
```

## Components & Data Model

- **Identity (`0001_identity_and_catalogue`):** `users`, `profiles` (with `version`, `diet`, `budget_paise`), `addresses`, `user_allergens`, `sessions` (Argon2id password hashing, hashed Bearer tokens, revocation, expiry).
- **Catalogue (`0001_identity_and_catalogue`):** `restaurants` (120 rows, 9 closed incl. `R013`), `dishes` (3,000 rows), `dish_allergens` (3,133 rows). Restaurant descriptions are treated as untrusted data and excluded from routine model/tool context.
- **Cart (`0002_cart`):** `carts` (optimistic `version`, `active_budget_paise`), `cart_items`. Independent write-time policy checks, server-side repricing, atomic swap, spending authority enforcement.
- **Checkout & Lifecycle (`0003_checkout_and_orders`, `0004_order_lifecycle`):** `order_confirmations` (single-use, 5-min expiry, version-bound), `orders` (`version`, `next_transition_at`, `PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED` or `CANCELLED`), `order_items`, `order_events` (append-only, monotonic sequence).
- **Group Orders (`0006_group_orders`):** `group_orders` (SHA-256 `invite_token_hash`, city, locked `restaurant_id`, optimistic `version`, single-payer `host_user_id`), `group_order_members` (non-sensitive `display_label` only — zero email/diet/allergen exposure), `group_order_items` (validated against each member's OWN profile; host CAS checkout creates a real host-owned `Order` tracked by existing `G3` SSE).
- **Weather & 6-Daypart Engine (`services/weather.py`, `services/preferences.py`):** Open-Meteo city-level current weather (`15 min` TTL cache, `2.5s` timeout, fail-closed fallback) + 6 IST dayparts (`late_night`/`early_morning`/`morning`/`afternoon`/`evening`/`night`) rendered as inline SVG posters (`DaypartPoster.tsx`) and chat add-on chips.
- **Agent Host (`0005_agent_sessions`):** `agent_sessions` (state, `referenced_ids_json` incl. `pending_preview`, active restrictions), `agent_messages`, `agent_tool_runs`.
- **Frontend (`frontend/src/`, `E1`–`E1.1`):** Zero-bloat React `18.3.1` / TypeScript `5.7.2` / Vite `6.0.0` app with custom CSS design system (0 CSS/router/query/icon/markdown runtime dependencies; `75/75` WCAG AA + 1.4.11 contrast across `morning`/`afternoon`/`night`). Single-row topbar + persistent `ConstraintStrip`, split landing/auth (`AuthPanel`), default Genie home (`ChatPanel` + safe AST markdown renderer `lib/markdown.ts`/`MarkdownMessage.tsx` + turn-scoped real `tool_runs` guardrail chips + optimistic user bubble + throttled `aria-live` busy timer + live reply announcement), slide-over `GenieDrawer` with contextual `Ask Genie` handoffs from `DiscoveryPanel`, docked/sheet `CartDrawer`, `QuoteModal` (two-step `> ₹2,000` `hv-gate` stepper), `OrdersPanel` (owner-scoped SSE live tracker + cancel `ConfirmDialog` + policy-checked reorder), `ProfileModal` (optimistic locking), `useDialogFocus` hook, and sticky mobile bottom nav.
- **Delivered `E2` intelligence (`v19`–`v23`):**
  - `G1`: `POST /api/agent/sessions/{id}/messages/stream` SSE over `fetch` `ReadableStream` (`providers.py:chat_completion_stream_with_fallback`, `controller.py` live `on_event`, blocking `POST /messages` preserved).
  - `G2` + IST picks: `GET /api/recommendations` (`services/preferences.py`) derives soft `"Your usual"` memory strictly from owner's non-cancelled orders (rechecked against current diet/allergens/budget/hours) + deterministic 6 IST daypart safe picks (`late_night`/`early_morning`/`morning`/`afternoon`/`evening`/`night`) and live Open-Meteo city weather (`services/weather.py`).
  - `G3`: `useOrderEventStream` lifted into `App.tsx` keeps a single SSE stream across tabs and pushes deduplicated live status cards directly into `ChatPanel` / `GenieDrawer`.
  - `E2.4`: deterministic read-only gating on ambiguous requests (`B-01`), normalized zero-match stop (`B-02`), explicit dish-ID prompt context (`B-03`), no-allergen-relax prose rules (`B-04`), read-only `safe_alternatives` on zero-match discovery, and unified `mcp_max_tool_calls_per_turn=6`.
  - `E2.6b` (`v20`, `0ff52a1`): browser-native `VoiceControl` (`SpeechRecognition` `en-IN`/`hi-IN` editable transcript, never auto-sends spoken `"yes"`/approval; opt-in `speechSynthesis` TTS `OFF` default, stops on mute/unmount).
  - `E2.7` (`v22`, `5bbf2c1`): shared-link Group Orders (`0006_group_orders`), Open-Meteo weather + 6 IST daypart posters & chat add-ons.
  - `E2.8` (`v23`, `8717e60`): `disable_thinking=True` (`reasoning_effort="none"` on Gemini 3.x, `enable_thinking=False` on NVIDIA Nemotron), primary-Gemini unsigned `tool_calls` flattening, per-turn EN vs Roman-Hinglish directive, `place_order` schema hidden until `turn_consent_granted` (runtime check preserved), `AbortController` Stop button, live tool labels, smart auto-scroll.

## Key Invariants

- Backend owns eligibility, pricing (internal integer paise, public INR rupees), approval checks, and order state.
- REST and MCP adapters call the same shared commerce services (`services/discovery.py`, `services/cart.py`, `services/checkout.py`, `services/lifecycle.py`).
- Never accept a tool-supplied owner ID; every request authenticates via `Authorization: Bearer <token>` scoped through a request-level `ContextVar`.
- Untrusted catalogue text (restaurant descriptions) is stripped by `app/agent/policy.py:sanitize_payload` before reaching the LLM.
- Model calls and human waits stay outside database transactions.
- One order per `confirmation_id` enforced by unique DB constraint and atomic cart finalization.
- Orders strictly `> ₹2,000` require a second distinct approval step (`high_value_required=True`).
- Deterministic consent binding (`app/agent/consent.py`): bare yes without preview, edit-with-yes, same-turn `place_order`, and stale/mismatched `cart_version`/`profile_version` previews are blocked in code.

## Failure Recovery & Concurrency

- **Checkout & worker races:** `SELECT ... FOR UPDATE` / CAS `UPDATE` with `version` checks and `db.expire(order)` after commit serialize concurrent checkout attempts and cancel-vs-worker transitions.
- **Provider outages:** `LLM_TIMEOUT_SECONDS=20.0`, `LLM_MAX_RETRIES=0` on interactive turns; fails over from Gemini (`gemini-3.5-flash-lite`) to NVIDIA NIM (`nvidia/nemotron-3.5-lightning-30b-a3b`) on timeout/429/5xx, flattening unsigned `tool_calls` before calling Gemini in either role. When both providers fail, REST and MCP commerce flows remain fully usable.
- **SSE reconnect:** `GET /api/orders/{id}/stream` supports `after_seq` replay and closes on terminal states. Frontend reconciles snapshots and deduplicates events via `frontend/src/lib/events.ts`.
- **Database recovery:** `backend/scripts/verify_invariants.py` checks 12 DB invariants; `backend/scripts/backup_restore_drill.py` validates online backup/restore with stale confirmation/session invalidation.

## Trade-offs & Scale Path

- **Delivered (`E0`):** Always-on **AWS Lightsail Container Service — Micro** (`1 GB RAM`, `0.25 vCPU`, managed HTTPS, `ap-southeast-1` Singapore) + **Neon Free PostgreSQL** (`ap-southeast-1`, co-located). Images build in GitHub Actions via **OIDC** (immutable subject claim, zero long-lived AWS keys), push to private **Amazon ECR** (`scanOnPush`, 10-image lifecycle cap), and deploy with least-privilege pull-only access. Internal Genie MCP calls route via loopback (`MCP_INTERNAL_URL=http://127.0.0.1:8000/mcp`) to avoid proxy HTTP->HTTPS 301 hairpins. Render Free remains documented as a fallback host (single active lifecycle worker rule applies).
- **Trade-offs:** Single Lightsail Micro node has no automatic failover/multi-AZ HA and shares 0.25 vCPU across Caddy + FastAPI + lifecycle worker. In-process anonymous eval-token rate limiting (30 req/min) assumes one API worker.
- **Scale path:** Tune indexes/queries first, move rate limiting to Redis/shared store, add stateless API replicas, and separate the simulator worker from the API process when measured load requires it.

## Fixed Wire Contract

- `POST /api/eval/token` creates a fresh isolated user and returns `{"token":"..."}`.
- Exact HTTPS `/mcp` using Streamable HTTP and `Authorization: Bearer <token>`.
- Core tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
- See [contracts/mcp_tools.json](contracts/mcp_tools.json) for the versioned schema snapshot.

## Units

- Public prices: INR rupees.
- Internal storage: integer paise.
- ETA: integer minutes (`ceil(haversine_km * 60 / 18) + max(prep_minutes)`).
- Spice level: 1–5 (`spicy` = 4–5).
