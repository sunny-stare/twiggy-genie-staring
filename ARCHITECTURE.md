# Architecture

## 1. System overview

Twiggy Genie is a modular FastAPI app with a React frontend, PostgreSQL and a database-backed delivery simulator. Caddy serves the browser app and proxies REST, SSE and MCP on one HTTPS origin. Genie interprets requests and calls the same scoped MCP endpoint as an external assistant. Shared commerce services own the cart, policy checks, quote, order and status transitions.

The live release uses AWS Lightsail and Neon PostgreSQL in Singapore. GitHub Actions builds the container, pushes it to ECR and deploys after CI passes. SQLite supports local review and evals. The documented Render fallback is suspended. [Deployment runbook](docs/DEPLOYMENT.md)

## 2. Components and trust boundaries

```mermaid
flowchart LR
    subgraph Clients["Client boundary"]
        Browser["Browser · React"]
        External["Inspector or external MCP client"]
    end

    subgraph Service["Application boundary · Lightsail"]
        Caddy["Caddy · HTTPS origin"]
        HTTP["FastAPI · REST, auth, SSE"]
        MCP["FastAPI · Streamable HTTP /mcp"]
        Agent["Genie controller and tool allowlist"]
        Commerce["Shared catalogue, cart, checkout and order services"]
        Worker["Delivery simulator"]
    end

    subgraph Data["Database boundary · Neon"]
        DB[("PostgreSQL")]
    end

    subgraph Vendors["External service boundary"]
        Models["NVIDIA, Gemini or configured OpenRouter"]
        Weather["Open-Meteo"]
        Speech["Browser speech services"]
    end

    Browser <-->|"HTTPS · REST and SSE"| Caddy
    External -->|"HTTPS · MCP bearer"| Caddy
    Caddy --> HTTP
    Caddy --> MCP
    HTTP --> Agent
    HTTP --> Commerce
    Agent <-->|"Chat context and proposed tool calls"| Models
    Agent -->|"Loopback · user-scoped bearer"| MCP
    MCP --> Commerce
    HTTP -->|"City coordinates"| Weather
    Browser -.->|"Optional dictation and speech"| Speech
    HTTP --> DB
    Commerce --> DB
    Worker -->|"Compare-and-set order updates"| DB
```

Browser and external clients cross the edge with user-scoped credentials. The model proposes actions inside the turn budget. Its output goes through schema validation and state and consent checks before the MCP adapter receives it. External MCP calls go straight to the shared services and face the same ownership, catalogue and checkout checks. Weather receives city coordinates. Speech recognition and synthesis use the browser APIs.

## 3. Signed-in Genie checkout

This sequence shows the browser-button path. The blocking `POST /api/agent/sessions/{session_id}/messages` serves the same agent logic as the streaming route. A separate manual checkout path uses `/api/orders`.

```mermaid
sequenceDiagram
    actor Diner
    participant Web as React and Caddy
    participant API as FastAPI
    participant Genie as Agent controller
    participant MCP as Scoped MCP
    participant DB as PostgreSQL
    participant Worker as Lifecycle worker

    Diner->>Web: Sign in
    Web->>API: POST /api/auth/login
    API->>DB: Verify password and persist session hash
    API-->>Web: Signed bearer
    Diner->>Web: Ask Genie for dinner or a preview
    Web->>API: Create session and send message with bearer
    API->>DB: Validate active session and chat owner
    API->>Genie: Classify and plan the turn
    Genie->>MCP: Search, cart and preview tools as permitted
    MCP->>DB: Check eligibility, reprice, save versioned quote
    MCP-->>Genie: Quote, versions, expiry and approval requirement
    Genie-->>Web: Stream actions and the quote
    Diner->>Web: Approve the displayed quote
    Web->>API: POST session approve with quote and versions
    API->>DB: Verify owner, pending quote and version freshness
    alt Quote above 2000 INR
        API->>DB: Record first approval and challenge
        API-->>Web: Second approval required
        Web->>API: Refresh session snapshot
        API-->>Web: Pending snapshot with challenge
        Diner->>Web: Confirm the second step
        Web->>API: Approve with current quote and challenge
        API->>DB: Recheck freshness and record high-value approval
    end
    API->>DB: Consume quote and finalize cart in the order transaction
    API-->>Web: Placed order
    Web->>API: Open authenticated order SSE
    Worker->>DB: Persist status transitions and sequenced events
    API-->>Web: Snapshot and updates, replayable after last sequence
```

A high-value first request can be retried without placing an order. The button sends its second-step challenge only from the refreshed snapshot. The backend rejects stale quote versions, consumed quotes and mismatched challenges. The challenge is filtered out of model context. [Approval handler](backend/app/api/agent.py) · [Lost-response regression](backend/tests/integration/test_agent_consent.py)

## 4. Data model

The diagram shows foreign-key relationships for the business tables. The main schema advances through 13 [Alembic migrations](backend/alembic/versions). The application stores prices as integer paise and exposes INR rupees. ETA adds prep minutes to estimated travel minutes. Prices and items at checkout are retained in quote and order snapshots. Personal quotes include delivery, a platform fee and configured item tax. Group quotes use item subtotals.

```mermaid
erDiagram
    USERS ||--o| USER_PROFILES : has
    USERS ||--o{ USER_ADDRESSES : saves
    USERS ||--o{ USER_ALLERGENS : excludes
    USERS ||--o{ USER_SESSIONS : authenticates_with
    USERS ||--o| CARTS : owns
    USERS ||--o{ ORDER_CONFIRMATIONS : reviews
    USERS ||--o{ ORDERS : places
    USERS ||--o{ SAVED_DISHES : saves
    RESTAURANTS ||--o{ DISHES : serves
    RESTAURANTS o|--o{ CARTS : selected_for
    RESTAURANTS ||--o{ ORDER_CONFIRMATIONS : quoted_for
    RESTAURANTS ||--o{ ORDERS : fulfills
    DISHES ||--o{ DISH_ALLERGENS : declares
    DISHES ||--o{ CART_ITEMS : referenced_by
    DISHES ||--o{ ORDER_ITEMS : referenced_by
    DISHES ||--o{ SAVED_DISHES : bookmarked_by
    CARTS ||--o{ CART_ITEMS : contains
    CARTS ||--o{ ORDER_CONFIRMATIONS : previews_as
    CARTS ||--o{ ORDERS : finalized_into
    ORDER_CONFIRMATIONS ||--o| ORDERS : authorizes
    ORDERS ||--o{ ORDER_ITEMS : records
    ORDERS ||--o{ ORDER_EVENTS : emits
    ORDERS ||--o| PAYMENT_TRANSACTIONS : records
    USERS ||--o{ AGENT_SESSIONS : starts
    AGENT_SESSIONS ||--o{ AGENT_MESSAGES : contains
    AGENT_SESSIONS ||--o{ AGENT_TOOL_RUNS : records
    USERS ||--o{ GROUP_ORDERS : hosts
    USERS ||--o{ GROUP_ORDER_MEMBERS : joins_as
    USERS ||--o{ GROUP_ORDER_ITEMS : contributes
    GROUP_ORDERS ||--o{ GROUP_ORDER_MEMBERS : includes
    GROUP_ORDERS ||--o{ GROUP_ORDER_ITEMS : contains
    GROUP_ORDER_MEMBERS ||--o{ GROUP_ORDER_ITEMS : contributes
    RESTAURANTS o|--o{ GROUP_ORDERS : selected_for
    RESTAURANTS o|--o{ GROUP_ORDER_MEMBERS : selected_for
    RESTAURANTS o|--o{ GROUP_ORDER_ITEMS : selected_for
    DISHES ||--o{ GROUP_ORDER_ITEMS : referenced_by
    ORDERS o|--o{ GROUP_ORDERS : linked_from
    ORDERS o|--o{ GROUP_ORDER_MEMBERS : linked_from
```

| Area | Entities and write constraints | Indexes and access |
|---|---|---|
| Identity | `users`, `user_profiles`, `user_addresses`, `user_allergens`, `user_sessions`. One profile per user. Session rows store a token hash, scope, expiry and revocation. | Unique email and token hash indexes. Profile and address operations use the authenticated owner. |
| Catalogue and cart | `restaurants`, `dishes`, `dish_allergens`, `carts`, `cart_items`. One versioned cart per user. Cart items are unique by cart and dish. | Restaurant city, cuisine and open status, dish restaurant, diet and price, and allergen lookups are indexed. Writes recheck the owner’s active policy, city and serving window. |
| Quote, order and payment | `order_confirmations` store versions, expiry and pricing snapshot. One order per confirmation, with optional owner-scoped idempotency key. `payment_transactions` uses the order ID as its primary key. | Owner and cart indexes support lookup. Orders, receipts and simulated payments are owner-scoped. The order transaction consumes the quote and clears the cart using guarded writes. |
| Lifecycle | `orders` hold status, version and next due time. `order_events` enforce unique sequence per order. | Indexes cover order status, next transition time and event owner order ID. The worker uses compare-and-set, and clients read owner-scoped events. |
| Genie and preferences | `agent_sessions`, `agent_messages`, `agent_tool_runs`, `saved_dishes`. Favorites are unique per user and dish. Delivered-order memory is derived from orders. | Session owner and child foreign keys are indexed. Messages, traces and recommendations are read in the owner’s context. Pending preview references are in session JSON. |
| Groups | `group_orders`, `group_order_members`, `group_order_items`. Invites are stored as hashes, members are unique per group and user, and items are unique per member and dish. | Group host and state, member lookup and group item lookup are indexed. The host sees group coordination state, while a member sees their own contribution. Diet and allergen checks apply per member. Individual profile budgets do not constrain group checkout. |

## 5. Trade-offs

| Choice | Alternative | Reason | Cost accepted | Revisit when |
|---|---|---|---|---|
| Single Caddy/FastAPI container with Neon | Separate frontend, APIs and workers | One origin and one deployment are easier to operate for the review period (inferred). The host and DB are co-located. [Deployment notes](docs/DEPLOYMENT.md) | Shared CPU and one active service instance. | Availability needs or sustained throughput exceed the Micro instance. |
| REST and MCP share commerce services | Duplicate commerce rules or give the model write access | Direct clients must face the same validation and order rules. (inferred) | Genie adds a loopback request and adapter code for each tool call. | Loopback contributes material latency in measured traces. |
| Versioned one-use quotes and a distinct high-value approval | One-step checkout or client-owned consent state | Checkout needs authoritative pricing and proof that the reviewed inputs are still current. The retry issue showed why the second event must be distinguishable. [Release verification](docs/STATUS.md#v101-approval-retry-verification-2026-12-27) | Extra user interaction, persistent quote records and refreshes after edits. | Adding real payments or handling more concurrent channels requires a unified consent record across them. |
| SSE and sequenced events in PostgreSQL | WebSockets or an external message broker | One-way delivery updates can reuse the order record and resume by sequence number. (inferred) | Polling an active stream adds database queries. | Concurrent streams cause noticeable database load or latency. |
| Deterministic shortcuts plus a bounded model planner | Model-only planning for every turn | The saved evals showed that some tool-capable models stop before adding or quoting. [Eval results](docs/M5_EVAL_RESULTS.md) | More cases to test and model usefulness still varies by prompt. | Provider utility or supported product flows justify changing the boundary. |
| Recommendation memory derived from delivered orders | Separate memory store or cross-session embedding index | It is owner-scoped and can reapply current policy to familiar items. (inferred) | Fresh accounts start without a usual, and history queries grow with usage. | Sustained history queries are slow or customers need explicit memory controls. |

## 6. Security, failures and production gaps

- **Authentication and authorization.** Argon2id protects passwords. The API checks signed, time-limited bearer tokens against hashed, revocable session rows and scopes requests to the authenticated user. The browser stores its bearer in local storage. MCP calls are rate-limited and carry no tool-supplied owner identifier. GitHub Actions uses OIDC for AWS deployment and repository secrets for the database and providers.
- **Policy and failed writes.** Diet, allergens, budget, service city and serving hours are checked at writes and checkout. Untrusted catalogue descriptions are excluded from routine tool or model context. Client edits invalidate old quote inputs. Transaction guards prevent a used confirmation or stale cart from generating another order.
- **Model and connection failures.** The production chain tries Nemotron, then Gemini 3.5 and Gemini 3.1 fallbacks on eligible failures. When inference is unavailable, direct cart and checkout still work. SSE reconnects with the last sequence and the frontend deduplicates older events. Weather uses a short city-level cache and omits unavailable data.
- **Recovery.** The lifecycle worker uses persisted deadlines and versioned updates. The [recovery drill](docs/M5_RESILIENCE.md) covers database invariants, backup/restore, and restart behavior. The [deployment runbook](docs/DEPLOYMENT.md) documents rollback and environment setup.
- **Evaluator access.** `POST /api/eval/token` is available in development. Production requires `PRODUCTION_EVAL_TOKEN_ENABLED=true`, which is set for the hosted reviewer deployment. Anonymous requests with valid profiles receive isolated, 30-minute sessions under a shared issuance limit of 30 per minute. Signed-in diners still use `POST /api/auth/login`.
- **Production gaps.** This release simulates payment and fulfillment and estimates prices and ETAs from catalogue data. Hosting has one active instance and process-local limits. Before production use, review account and chat data retention, browser speech privacy, monitoring, real fulfillment and payment handling, and automatic failover.
- **Dependency audit.** `npm audit` reported five findings in the development dependency graph, including two critical. `npm audit --omit=dev` reported zero npm findings in its production-only check. The advisories concern the development/test toolchain and remain open.
