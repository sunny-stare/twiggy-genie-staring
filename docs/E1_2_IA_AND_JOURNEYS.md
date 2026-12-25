# E1.2 User Journeys, Information Architecture & Feature Accessibility

- **Date:** 2026-12-25
- **Input:** [E1_1_AUDIT.md](E1_1_AUDIT.md) (`94f379c`), `pre-e1-baseline` (`56f53fd`)
- **Design principle:** AI-native food ordering where **Genie is central and always reachable**, deterministic backend policy/consent guardrails stay visible and honest, and **zero** REST/MCP contracts change.

---

## 1. AI-Native Layout & Navigation Architecture

Replaces the current tab-siloed shell (`App.tsx`) where `Browse Menu` and `Orders` completely hide Genie and the mobile header wraps into `3` rows (`~141px`).

### Viewport Breakpoints & Spatial Structure

| Viewport | Top Bar | Persistent Constraint Strip | Primary Workspace | Genie Access | Cart Access | Mobile Bottom Nav |
|---|---|---|---|---|---|---|
| **Desktop (`>= 1200px`)** | Single row `56px`: Brand mark + `Genie` / `Menu` / `Orders` nav + Profile/Sign-out | Slim `36px` bar: `Diet · Excluded allergens · Cap ₹X · City` (click opens `ProfileModal`) | On `Genie`: chat stream + docked `340px` Cart rail. On `Menu` / `Orders`: full-width primary pane (keeps 3-col dish grid unobstructed) + slide-over `440px` `GenieDrawer` | Always visible on `Genie`; one-click `Ask Genie` button or contextual dish/restaurant `Ask Genie` opens `GenieDrawer` | Docked `340px` rail on `Genie`/`Menu`; header pill badge opens slide-over on `Orders` | Hidden |
| **Compact Desktop / Tablet (`768–1199px`)** | Single row `56px`: Brand + nav + Cart badge + Profile | Slim `36px` scrollable strip | Single focused primary pane | Slide-over Genie drawer via top button or `Ask Genie` CTA | Slide-over Cart drawer via top Cart badge | Hidden |
| **Mobile (`< 768px`, tested `390×844`)** | Single row `52px`: Brand mark + Profile pill + Sign out icon | Slim horizontally scrollable strip (`32px`) | `calc(100dvh - 52px - 32px - 60px)` safe height — prevents composer clipping | Bottom nav tab `Genie` + contextual `Ask Genie` jumps straight to prefilled chat | Bottom nav tab `Cart (N)` opens full-height Cart sheet | Sticky bottom bar (`56px + env(safe-area-inset-bottom)`): `Genie` · `Menu` · `Orders` · `Cart` |

### Navigation Mental Model
```text
┌────────────────────────────────────────────────────────────────┐
│ [SVG] Twiggy Genie    [Genie]  [Menu]  [Orders]   [Cart 2] [⋮] │  56px
├────────────────────────────────────────────────────────────────┤
│ Active Policy:  [Veg] [No Peanut] [Cap ₹500] [Bengaluru]  Edit │  36px
├──────────────────────────────────────┬─────────────────────────┤
│                                      │                         │
│   Primary Pane                       │  Contextual Side Rail   │
│   - Genie (default AI home)          │  - Cart (on Genie/Menu) │
│   - Menu / Full Restaurant Menu      │  - OR Genie Drawer      │
│     (each card has [Ask Genie] btn)  │    (toggled on Menu /   │
│   - Orders (SSE live tracker)        │     Orders)             │
│                                      │                         │
└──────────────────────────────────────┴─────────────────────────┘
Mobile (<768px): Bottom nav → [Genie] [Menu] [Orders] [Cart (N)]
```

---

## 2. Core User Journeys (6 End-to-End Flows)

### J1 — First-Time Entry & Onboarding
1. Unauthenticated user lands on upgraded `AuthPanel` (brand identity + 3 concise safety bullets: deterministic diet/allergen checks, explicit checkout consent, live order tracking).
2. Chooses **Sign in**, **Create account** (diet, city, budget, 7 allergen chips), or **Try instant demo session** (clear user-friendly copy; removes raw `POST /api/eval/token` jargon).
3. Enters **Genie Home** directly with personalized greeting, persistent constraint strip, and quick-start prompt chips (English + Hinglish) plus one-click link to Browse Menu.

### J2 — AI-Guided Meal Ordering (Primary Flow)
1. User types request or taps quick prompt (or arrives from J3 via `Ask Genie`).
2. During long LLM turn (E0 baseline `33.5s`, E1.1 live `26.2s`):
   - Submit button disables, displays **real elapsed timer** (`Waiting · 4s`) — zero fake step progress (`"Analyzing diet..."` etc. strictly forbidden).
   - Active constraint strip highlights inside busy banner (`Checking with: veg · no peanut · cap ₹500`).
   - State badge reflects real frontend request state (`Sending turn…`) until backend returns authoritative `session.state`.
3. Reply arrives:
   - Blank assistant tool-call rows (`content.trim() === ""`) are filtered out (fixes E1.1 empty pill defect).
   - Safe React inline markdown renderer formats `**bold**`, `*italic*`, `` `code` ``, and bullet/numbered lists without `dangerouslySetInnerHTML`.
   - Real backend `tool_runs` render as visible **guardrail status chips** (`search_restaurants · ok · 793ms`, `add_to_cart · error · BUDGET_EXCEEDED`) with expandable details for raw status/latency/provider metadata and accurate pluralization (`1 call` vs `2 calls`).
4. When `pending_confirmation_id` exists, inline **Approval Card** surfaces restaurant, total, `Cart vN`, `Profile vM`, and button:
   - Normal (`<= ₹2,000`): `Approve & place order`.
   - High-value (`> ₹2,000`): `Step 1: Approve high-value order` → `Step 2: Confirm & place order`.
5. On order placement, switches/offers jump to `Orders` live SSE tracker.

### J3 — Manual Browse Menu → Contextual Genie Handoff
1. User switches to `Menu`; active policy strip remains visible at top; filter bar is compact/collapsible on mobile so restaurants appear above the fold.
2. Restaurant cards display **3 preview dishes** (matching 3-col desktop grid — eliminates E1.1 orphaned 4th card) + `View full menu` + **`Ask Genie`** icon button (prefills e.g. `"Recommend safe dishes from Sweet Corner 85 within my budget"`).
3. Dish cards show consistent humanized badges:
   - Safe / blocked label (`Safe` vs `Diet excluded` / `Contains Peanut` / `Metadata unverified` — maps raw `INELIGIBLE_DIET` etc. in UI helper while preserving optional tooltip/info).
   - Humanized allergen labels (`Tree Nut` instead of `tree_nut`).
   - Consistent spice format (`Spice 2/5`).
   - Actions: `Add` (enabled only if `eligible`) + subtle `Ask Genie` button (on blocked dishes: `"Find a safe alternative to <Dish> at <Restaurant>"`; on safe dishes: `"Build a meal around <Dish> under ₹X"`).
4. Different-restaurant cart conflict opens an accessible **in-app confirm dialog** (`ConfirmDialog`) instead of native `window.confirm`.

### J4 — Cart Management & Optimistic Concurrency
1. Cart rail/sheet shows `Cart vN`, active diet/allergens/budget cap, warnings, restaurant + ETA.
2. Quantity `− / +` and `Remove` send `expected_version`. On `409`, UI auto-syncs latest cart with clear recovery banner.
3. `Swap` loads restaurant menu and shows only `eligible` alternatives with optional quick filter.
4. Empty cart state links interactively to both `Ask Genie` and `Browse Menu`.
5. Over-budget cart disables checkout CTA with clear delta (`₹X over your ₹Y cap`) and shortcut to edit profile budget.

### J5 — Quote Review, High-Value Gate & Stale Recovery
1. `Review checkout quote` fetches fresh cart version and calls `POST /api/orders/preview`.
2. `QuoteModal` (keyboard `Escape` + backdrop dismiss) displays `Cart vN`, `Profile vM`, effective diet/allergens, itemized totals, human-friendly ETA note (`Estimated delivery (~22 min)` instead of raw `City mean estimate`), confirmation ID, and single/two-step high-value approval.
3. Stale confirmation errors (`CONFIRMATION_INVALID`, `CART_VERSION_CONFLICT`, `PROFILE_VERSION_CONFLICT`, etc.) lock place-order button and offer single-click `Refresh quote from latest cart`.

### J6 — Live Order Tracking, Cancel & Policy-Checked Reorder
1. Orders list + detail panel connect owner-scoped `GET /api/orders/{id}/stream` (`fetch` ReadableStream, Bearer header only).
2. Live stream badge (`Live`, `Reconnecting…`, `Finalized`) + step timeline + deduplicated event log (`seq` monotonic).
3. Cancel action shown only when `can_cancel === true`, with clean in-app confirm or direct button.
4. `Reorder` re-checks every item against current dietary/allergen policy and reports clear block reasons if profile changed.
5. Empty state includes direct CTA buttons: `Ask Genie` and `Browse Menu`.

---

## 3. Complete Backend Capability Accessibility Matrix

Zero REST endpoints removed; zero MCP tool names modified.

| Backend Capability | Endpoint / Tool | Accessible From (Target UI) |
|---|---|---|
| Signup / Login / Logout / Demo session | `POST /api/auth/{signup,login,logout}`, `POST /api/eval/token` | `AuthPanel`, Top bar `Sign out` |
| Profile read & versioned update | `GET /api/profile`, `PUT /api/profile` | Persistent `ConstraintStrip` → `ProfileModal` |
| Filtered restaurant & dish discovery | `GET /api/restaurants` | `DiscoveryPanel` (Menu) & Genie |
| Full restaurant menu + policy status | `GET /api/restaurants/{id}/menu` | `DiscoveryPanel` Full Menu & `CartDrawer` Swap |
| Cart read / add / update / remove / swap | `GET /api/cart`, `POST/PATCH/DELETE /api/cart/items*` | `CartDrawer` / mobile Cart sheet & `DiscoveryPanel` |
| Checkout preview & high-value approve & place | `POST /api/orders/preview`, `/confirmations/{id}/approve`, `POST /api/orders` | `QuoteModal` & Genie inline approval card |
| Order list / detail / cancel / SSE stream | `GET /api/orders*`, `POST /api/orders/{id}/cancel`, `GET /api/orders/{id}/stream` | `OrdersPanel` |
| Agent session create / load / turn / approve | `POST/GET /api/agent/sessions*`, `/messages`, `/approve` | `ChatPanel` (primary view + contextual drawer/rail) |
| All 8 MCP tools | `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order` | Invoked by backend Genie, surfaced live via real `tool_runs` chips (cart update/remove/swap remain REST `/api/cart/items*` routes) |

---

## 4. Truthful AI Transparency & `E2` Extension Slots

### Non-Deceptive AI Rules
- **Never** invent fake progress steps (`"Thinking through allergens…"`, `"Contacting restaurant…"`).
- **Never** render fake working buttons for unimplemented `E2` capabilities.
- Show **only** real backend facts: elapsed request clock during active LLM wait, authoritative `active_restrictions`, and returned `tool_runs` (`tool_name`, `status`, `latency_ms`, `error_code`).

### Typed `E2` Extension Slot Props (Zero Fake Controls)
| Host Component | Prop Name & Type | Placement | Default in `E1` |
|---|---|---|---|
| `ChatPanel` | `voiceControl?: ReactNode` | Inside composer left/right slot | `undefined` (omitted — no dead mic icon) |
| `DiscoveryPanel` | `recommendationsSlot?: ReactNode` | Above filtered restaurant list | `undefined` (omitted) |
| `DiscoveryPanel` | `zeroMatchAlternativesSlot?: ReactNode` | Inside zero-match empty state | `undefined` (omitted) |

---

## 5. Planned Frontend Module Map (`E1.3`–`E1.9`)

| Stage | New / Modified Modules | Delivers |
|---|---|---|
| **E1.3** | `index.html`, `src/styles.css`, `src/components/Icons.tsx`, `src/components/ConstraintStrip.tsx`, `src/lib/format.ts`, `src/App.tsx` | Font pairing, CSS design token system, inline SVG brand mark + icon set (0 npm deps), persistent constraint strip, single-row header, mobile bottom nav, humanizer helpers (`INELIGIBLE_DIET`, allergens, spice) |
| **E1.4** | `src/components/AuthPanel.tsx` | Commercial landing + auth experience, safety value props, clean demo-session copy |
| **E1.5** | `src/components/DiscoveryPanel.tsx`, `src/components/ConfirmDialog.tsx` | Collapsible mobile filters, 3-dish balanced preview grid, humanized badges/allergens/spice, `Ask Genie` handoff on restaurants/dishes, in-app cart-replace dialog, `E2` slots (`recommendationsSlot`, `zeroMatchAlternativesSlot`) |
| **E1.6** | `src/components/ChatPanel.tsx`, `src/components/MarkdownMessage.tsx`, `src/components/GenieDrawer.tsx` | Safe React inline markdown parser (zero `dangerouslySetInnerHTML`), empty-message filter, real `tool_runs` guardrail chips (`1 call` fix), elapsed busy timer + active constraint strip, `100dvh` mobile-safe composer, contextual `Ask Genie` rail/drawer, `E2` `voiceControl` slot |
| **E1.7** | `src/components/CartDrawer.tsx`, `src/components/QuoteModal.tsx` | Clickable empty-cart actions, over-budget delta, swap search filter, `Escape`/backdrop close, clear high-value two-step visual hierarchy, friendly ETA text |
| **E1.8** | `src/components/OrdersPanel.tsx`, `src/components/ProfileModal.tsx` | Orders empty-state CTAs, cleaner live SSE badge + timeline polish, `Escape`/backdrop close + email truncation on `ProfileModal` |
| **E1.9** | All panels + `src/lib/events.ts` + `frontend/tests/events.test.mjs` | Polished loading skeletons, empty/error/recovery banners, unit tests for markdown parser & humanizer helpers |
| **E1.10** | Live verification + deploy | Desktop/tablet/mobile matrix, keyboard & contrast a11y pass, `CI` + `deploy-aws.yml` production release, post-deploy screenshots |

---

## 6. Accessibility & Keyboard Contract

- Skip-to-main link at top of `App.tsx` (visible on keyboard focus).
- Semantic landmarks: `<header>`, `<nav aria-label="...">`, `<main id="main-content">`, `<aside aria-label="...">`.
- `aria-current="page"` on active desktop and mobile navigation buttons.
- All icon-only buttons carry explicit `aria-label`.
- Modals/drawers (`ProfileModal`, `QuoteModal`, `ConfirmDialog`, slide-over Cart/Genie) support `Escape` key and backdrop click close (`role="dialog"`, `aria-modal="true"`).
- `aria-live="polite"` on busy timer announcements (throttled/non-spammy) and order stream status changes; `role="alert"` on errors.
- Minimum `44×44px` tap target on mobile controls; WCAG AA (`>= 4.5:1`) contrast across light warm surface tokens.
