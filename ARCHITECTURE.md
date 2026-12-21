# Architecture

## Overview

One modular Python application (FastAPI + official MCP SDK over Streamable HTTP), a database-backed simulator worker, and PostgreSQL. Caddy serves React static assets and routes HTTPS to `/api` and `/mcp`.

```text
Browser -> chat controller <-> tool-calling LLM
                 |
          Genie MCP client -+
External MCP client --------+-> /mcp -+
Browser REST requests ------+-> /api -+-> identity + commerce policies -> PostgreSQL
Browser <- streamed events <- authenticated event reader <- persisted order events <- worker
```

## Key invariants
- Backend owns eligibility, pricing (internal integer paise, public rupees), approval checks, and order state.
- REST and MCP adapters call shared commerce services.
- Never accept a tool-supplied owner ID; every request authenticates via `Authorization: Bearer <token>`.
- Untrusted catalogue text (restaurant descriptions) is excluded from routine model context.
- Model calls and human waits stay outside database transactions.
- One order per `confirmation_id` enforced by unique DB constraint.
- Orders > ₹2,000 require a second distinct approval.

## Fixed wire contract
- `POST /api/eval/token` creates a fresh isolated user and returns `{"token":"..."}`.
- Exact HTTPS `/mcp` using Streamable HTTP and `Authorization: Bearer <token>`.
- Core tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
- See [contracts/mcp_tools.json](contracts/mcp_tools.json) for versioned schema snapshot.

## Units
- Public prices: INR rupees.
- Internal storage: integer paise.
- ETA: integer minutes (`ceil(haversine_km * 60 / 18) + max(prep_minutes)`).
- Spice level: 1–5 (`spicy` = 4–5).
