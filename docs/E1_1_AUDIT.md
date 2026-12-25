# E1.1 Live Product Audit & Component Inventory

- **Date:** 2026-12-25
- **Baseline tag:** `pre-e1-baseline` (`56f53fd`)
- **Live target:** `https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com`
- **Viewports audited:** Desktop (`1280×800`) and Mobile (`390×844`)
- **Session hygiene:** Disposable demo session created via `POST /api/eval/token`, no order placed, session revoked via `Sign out`.

## 1. Local Frontend Baseline

- `npm test`: `5/5` passed (`frontend/tests/events.test.mjs`)
- `npm run build`: passed (`dist/index.html` `0.40 kB`, `dist/assets/index-BHn6bRZR.css` `10.30 kB` / `2.66 kB` gzip, `dist/assets/index-B6df3h-e.js` `189.21 kB` / `58.41 kB` gzip)
- Dependencies (`frontend/package.json`): `react`, `react-dom` only (zero icon/markdown/UI bloat)
- Fonts (`frontend/index.html`): none loaded (system font stack only)
- Styles (`frontend/src/styles.css`): single `760`-line file, `2` media queries (`960px`, `560px`)

## 2. Full Frontend Component & Module Inventory (`frontend/src/`)

| File | Lines | Purpose | Key Props / Exports | Key Gaps Observed |
|---|---:|---|---|---|
| `App.tsx` | 376 | Shell, auth gate, `localStorage` session hydration, tab router, cart/order/profile state | `Tab = "chat" \| "menu" \| "orders"` | Tab-siloed (`menu`/`orders` hide Genie); no persistent constraint bar; no mobile bottom nav; plain `T` logo mark; no skip link |
| `components/AuthPanel.tsx` | 251 | Sign in, Create account, disposable demo session | `onAuthenticated` | Minimal card; plain `T` mark; exposes raw `POST /api/eval/token` copy; no product value overview |
| `components/ChatPanel.tsx` | 255 | Genie chat, quick prompts, inline approval banner, collapsed MCP trace | `token`, `profile`, `session`, `onSessionChange`, `onRefreshCart`, `onOrderPlaced`, `onNewSession`, `onGoToMenu` | Raw `{m.content}` markdown leak (`**bold**`); empty assistant bubble (`content=""`); `tool_runs` buried in `<details>` with pluralization bug (`1 calls`); `Thinking…` only busy state with `State: IDLE` during wait; no `E2` voice slot |
| `components/DiscoveryPanel.tsx` | 307 | Filter bar, restaurant list, full restaurant menu | `token`, `profile`, `cart`, `onAddDish` | No `Ask Genie` action on restaurants/dishes; 4 preview dishes in 3-col grid orphan 4th card; raw `INELIGIBLE_DIET` badge & Python-style reason text; raw `tree_nut` snake_case; `Spice N` vs `Spice N/5` mismatch; native `window.confirm` for cart replace; no `E2` recs/zero-match slots |
| `components/CartDrawer.tsx` | 245 | Persistent sidebar cart, quantity stepper, atomic swap, quote trigger | `token`, `cart`, `busy`, `onRefreshCart`, `onCartUpdated`, `onOpenPreview` | Non-clickable empty-state copy mentioning Genie; inline swap picker lacks filter/search |
| `components/OrdersPanel.tsx` | 351 | Order list, SSE timeline (`fetch` ReadableStream), cancel, policy-checked reorder | `token`, `orders`, `selectedOrderId`, `onSelectOrder`, `onOrderUpdated`, `onRefreshOrders`, `onReorderDish` | Empty state has no CTA button to Genie or Menu |
| `components/ProfileModal.tsx` | 176 | Dietary preferences editor with `expected_version` optimistic locking | `token`, `profile`, `onClose`, `onSaved` | No `Escape` key or backdrop click close; long eval emails wrap without truncation |
| `components/QuoteModal.tsx` | 178 | Checkout preview quote, two-step `> ₹2,000` high-value gate, confirm order | `token`, `preview`, `onClose`, `onRefreshQuote`, `onOrderPlaced`, `onPreviewUpdated` | No `Escape` key or backdrop click close; exposes raw `City mean estimate` wording |
| `lib/api.ts` | 338 | Typed REST client + `streamOrderEvents` SSE reader (Bearer header only) | `api`, `ApiError`, `streamOrderEvents` | Preserved unchanged in E1 |
| `lib/events.ts` | 182 | Options, formatters, `mergeOrderEvents`, `reconcileOrderSnapshot`, `parseSseChunk`, `formatAgentError` | Pure helpers + constants | No safe markdown parser, no humanizer for `INELIGIBLE_DIET` / allergen labels |
| `types/api.ts` | 324 | Shared TypeScript interfaces mirroring backend API | All REST + agent types | Add typed E2 slot types only when wiring E1.5/E1.6 |
| `styles.css` | 760 | Design tokens + component layout + 2 breakpoints | CSS variables | Needs design token hierarchy, font pairing, SVG icon sizing, mobile bottom-nav layout |
| `main.tsx` | 10 | React root mount | — | — |

## 3. Live Product Audit Findings

### Console & Network Health
- **Console errors:** `0`
- **Observed 401s on initial load:** `GET /api/profile`, `/api/cart`, `/api/orders` returned `401` on initial load before sign-in (only triggered if browser `localStorage` held a prior stale token; `App.tsx` clears session on `401` cleanly).
- **Sign-out request:** `POST /api/auth/logout` returned `HTTP 204`; browser HUD logged `net::ERR_ABORTED` alongside `204`.
- **Functional API checks:** `POST /api/eval/token` `200`, `POST /api/agent/sessions` `201`, `POST /api/agent/sessions/{id}/messages` `200`, `GET /api/restaurants` `200`, `GET /api/restaurants/R085/menu` `200`, `POST /api/cart/items` `200`, `POST /api/orders/preview` `201`.

### Responsive Overflow (`1280×800` & `390×844`)
- No horizontal scrollbar observed on Auth, Genie Chat, Browse Menu, Full Menu, or Orders at either viewport.
- Mobile (`390×844`) defect: sticky header wraps into `3` rows (`~141px`), pushing Genie Chat composer bottom slightly below `844px` viewport height; Browse Menu filter form occupies most of the initial fold.

### Prioritized UX & Defect List (Mapped to E1 Stages)

| Severity | Finding | Evidence | Target Stage |
|---|---|---|---|
| High | Raw markdown leak (`**Sweet Corner 85**`, `**Masala Dosa (Large)**`) rendered as literal text | `ChatPanel.tsx:161`, live desktop + mobile chat | E1.6 |
| High | Empty assistant message bubble (`<div class="msg msg-assistant"></div>`) rendered above reply | `ChatPanel.tsx:130-132`, live desktop + mobile chat | E1.6 |
| High | Real MCP `tool_runs` buried in collapsed `<details>` (`search_restaurants · ok · 793.1ms`) + pluralization bug (`1 calls`) | `ChatPanel.tsx:194-209`, live chat | E1.6 |
| High | Weak busy feedback during ~26.2s live turn (E0 measured ~33.5s): button only says `Thinking…`, badge stays `State: IDLE` | `ChatPanel.tsx:138, 251`, live chat | E1.6 / E1.9 |
| High | Tab-siloed layout hides Genie on Browse Menu and Orders; no contextual `Ask Genie` on dishes/restaurants; no mobile bottom nav | `App.tsx:23, 250-340`, live desktop + mobile | E1.2 / E1.3 / E1.5 / E1.6 |
| Medium | Raw internal error badge `INELIGIBLE_DIET` and reason `Dish D2121 (veg_type=nonveg, jain_friendly=False) is not eligible for diet 'veg'` | `DiscoveryPanel.tsx:191-208`, live full menu (`R085`) | E1.5 |
| Medium | Raw snake_case allergen text `tree_nut` (vs `Tree Nut` in profile/signup) and `Spice 1` vs `Spice 0/5` inconsistency | `DiscoveryPanel.tsx:196, 200, 274` | E1.5 |
| Medium | Orphaned 4th card in 3-col restaurant preview grid on `1280×800` | `DiscoveryPanel.tsx:269`, live browse menu | E1.5 |
| Medium | Mobile `390×844` header wraps to 3 rows (`~141px`), clipping Genie composer bottom | Live mobile Genie Chat + Browse Menu | E1.3 / E1.6 |
| Medium | Modals (`ProfileModal`, `QuoteModal`) lack `Escape` key and backdrop click dismiss | `ProfileModal.tsx:66`, `QuoteModal.tsx:74` | E1.7 / E1.8 |
| Medium | Minimal visual identity: plain `T` mark, no font pairing, zero SVG icons, `760`-line monolithic `styles.css` | `index.html`, `styles.css`, `App.tsx:246` | E1.3 |
| Low | Auth footer exposes developer route copy (`POST /api/eval/token`); Orders empty state lacks CTA button | `AuthPanel.tsx:246`, `OrdersPanel.tsx:167` | E1.4 / E1.8 |
| Low | No typed `E2` extension slots for voice input, personalized recommendations, or zero-match alternatives | `ChatPanel.tsx`, `DiscoveryPanel.tsx` | E1.5 / E1.6 |

### Out-of-Scope Note (Backend Data)
- Synthetic dataset labels observed on live browse menu (e.g., `Biryani Express 31` under `Desserts`, `Chaat Hub 1` under `South Indian`). Left untouched per `E0–E3` scope isolation (do not alter seed/catalogue data during UI stage).

## 4. Pre-E1 Check on the 6 User-Flagged Items

All 6 items map cleanly inside E1 stages; none block starting E1:
1. Raw markdown leak (`ChatPanel.tsx`) → **E1.6**
2. Hidden backend guardrails (`tool_runs`) → **E1.6** (+ **E1.7**)
3. Weak busy feedback (elapsed timer + active constraint strip) → **E1.6** (+ **E1.9**)
4. Tab-siloed layout (`App.tsx`) → **E1.2 / E1.3 / E1.5 / E1.6**
5. Minimal styling & zero icons (`styles.css`, `index.html`) → **E1.3**
6. Clean `E2` extension slots → **E1.5 / E1.6**
