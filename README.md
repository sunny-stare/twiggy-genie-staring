# Twiggy Genie

Simulated food ordering platform for six Indian cities (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune).
Authenticated external assistants and Twiggy's own streaming web agent use the **same remote MCP tools** on `/mcp`.
Backend owns eligibility, pricing (internal integer paise, public INR rupees), approval checks, and order state.

## Live URLs

- **Web app (AWS Lightsail Micro, always-on):** https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com
- **MCP endpoint (Streamable HTTP):** https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com/mcp
- **Health check:** https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com/health
- **Emergency fallback (Render Free, suspended):** https://twiggy-genie-staring.onrender.com (Auto-Deploy `Off`; single active worker runs on AWS Lightsail)

> **Note:** Primary production now runs always-on in AWS Lightsail Container Service (`ap-southeast-1`, Singapore), co-located with Neon PostgreSQL. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Current Status

| Milestone | Status | Summary |
|---|---|---|
| M0 Foundation | Engineering verified | Post-unlock public repo (`2026-12-21`), CI, secret scan, dataset audit, Caddy/Postgres container |
| M1 Identity, Catalogue, Discovery, Cart | Engineering verified | Argon2id auth/sessions, 120 restaurants / 3,000 dishes, deterministic policy engine, persistent cart |
| M2 Checkout, Lifecycle, Remote MCP | Engineering verified | Single-use previews, `> ₹2,000` gate, CAS lifecycle worker, 8-tool Streamable HTTP `/mcp` (`85a16ba`) |
| M3 Genie Agent & Eval Harness | Engineering verified | Originally selected `nvidia/nemotron-3.5-lightning-30b-a3b` + `gemini-3.5-flash-lite` (`M3.1`); swapped to `gemini-3.5-flash-lite` primary in `E2.8` (`8717e60`), state allowlist, deterministic consent |
| M4 Product UI & Streaming | Engineering verified | Responsive React/TS UI, owner-scoped SSE order stream, event dedupe, inline consent buttons |
| M5.1 Resilience & Recovery | Engineering verified | 12 DB invariants, isolated backup/restore drill, 8 resilience/adversarial tests ([M5_RESILIENCE.md](docs/M5_RESILIENCE.md)) |
| M5.2 Final Evaluations | Engineering verified | Full 40-case runs `M5.2.0` → `M5.2.1` → `M5.2.2` (promoted) → `M5.2.3` (rejected) → `M5.2.4` ([M5_EVAL_RESULTS.md](docs/M5_EVAL_RESULTS.md)) |
| M5.3 Docs & Security Audit | Engineering verified | Full Git history secret scan (0 hits), 5-day commit history (`2026-12-21`–`2026-12-25`), docs reconciled |
| M5.4 Release Verification | Engineering verified | Render deploy, rollback drill, and Neon restore drill verified ([STATUS.md](docs/STATUS.md)) |
| E0 Production Migration | Verified (`10/10`) | Always-on AWS Lightsail Micro (`ap-southeast-1`), ECR + OIDC CI/CD, loopback MCP fix (`2be5923`), rollback drill |
| E1 Product & UI Transformation | Verified (`10/10`) | AI-native UI shell, design system & SVG icons (0 new deps), persistent `ConstraintStrip`, `GenieDrawer`, safe React markdown renderer, real `tool_runs` guardrail chips, `ConfirmDialog`, mobile bottom nav, typed `E2` slots |
| E1.1 Hardening & `v14`–`v17` | Verified (`57785e5`) | Focus traps, `75/75` contrast, `17/17` Vitest, `mcp==2.4.0` SDK fix (`20ef865`), `204` logout drain (`32fb3be`), `tool_runs` parity (`83d5f66`), SSE logout revocation (`57785e5`) |
| E2.1–E2.9 AI Intelligence, `G1`–`G3`, Bonuses & Hardening | Completed (`v28`–`v1.0.0`) | `G1` SSE streaming + live tool chips, `G2` delivered-order memory, `G3` in-chat order SSE, `E2.4` reliability (`B-01`–`B-05`, `safe_alternatives`, cap `6`), Hinglish consent fixes, 6 IST daypart posters + chat add-ons, live Open-Meteo weather, Voice IN+OUT, shared-link Group Orders (`0006_group_orders`), favorites/combos/chat history (`0007_favorites`), multi-address (`0008_user_address_line`), simulated payments, 2-min post-acceptance cancel timer, and chat budget-revision guards |
| E3.1 Release Freeze (`v1.0.0`) | Completed (`20d1064`) | UI polish (hid internal version/MCP tags & raw trace strip), dead CSS & stale ref cleanup, `CI` `52130083763` + `Deploy AWS Lightsail` `52130083765` green, dual-window live eval drill (`15/15` API/MCP/SSE + Window A & B browser pass, `0` console errors); owner sign-off `2026-12-27` |

## Quick Start (Local)

### Prerequisites
- Python 3.11+ (`uv` recommended)
- Node.js 22+
- PostgreSQL 16 (via Docker Compose or local install) — SQLite also supported for local unit/eval runs

### Setup
```bash
cp .env.example .env
# Place twiggy_genie_v1 dataset in data/raw/twiggy_genie_v1/
# Expected zip SHA-256: c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f
```

### Dataset Audit (M0.2)
```bash
python backend/scripts/audit_dataset.py
```

### Backend Setup, Migrations, Seed, and Checks
```bash
cd backend
uv sync --extra dev
uv run alembic upgrade head
uv run python -m scripts.seed_catalogue
uv run ruff check .
uv run mypy app
uv run pytest
```

### Frontend Build and Tests
```bash
cd frontend
npm ci
npm test
npm run build
```

### Run Backend & Frontend (Dev)
```bash
# Terminal 1 (backend)
cd backend
uv run uvicorn app.main:app --reload --port 8000

# Terminal 2 (frontend)
cd frontend
npm run dev
```

Or run the full stack via Docker Compose:
```bash
docker compose up --build
```

## Reviewer & External MCP Access

For production, sign up via the web app and obtain a bearer token by posting your account email and password to `/api/auth/login`. In local development, `POST /api/eval/token` creates a temporary evaluation account.

Connect MCP Inspector or any Streamable HTTP MCP client to:
- URL: `https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com/mcp`
- Header: `Authorization: Bearer <token>`
- Per-user rate limit: `40 req / 10s` burst, `120 req / min` sustained (returns `429` with dynamic `Retry-After`).

### Fixed MCP Tool Contract (8 Core Tools)
`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`

Schema snapshot: [contracts/mcp_tools.json](contracts/mcp_tools.json). Live external SDK transcript: [docs/M2_LIVE_PROOF.md](docs/M2_LIVE_PROOF.md).

## Evaluation Command & Results

### Fresh-Clone Evals (No `data/raw/` Required)
When `data/raw/twiggy_genie_v1/` is absent, `run_evals.py` automatically falls back to the tracked synthetic catalogue (`evals/sample_catalogue/`) and tracked multi-turn + `> ₹2,000` suite (`evals/scenarios.json`):
```bash
cd backend
uv run python scripts/run_evals.py --suite scenarios --provider gemini --model gemini-3.5-flash-lite
```

Pass `--no-draft` to disable the Turn-1 `draft.py` shortcut and measure pure LLM tool-calling.

### Organizer 40-Intent Suite (Requires Local `data/raw/twiggy_genie_v1/` + `GEMINI_API_KEY`)
```bash
cd backend
uv run python scripts/run_evals.py --mode full --suite intents --provider gemini --model gemini-3.5-flash-lite --timeout 20.0 --out ../evals/runs/post_audit_intents_40.json
```

### Latest Real Results (`2026-12-26`, Strict Grader: Order Intents Require Non-Empty Cart Preview)

| Run | Suite / Mode | Pass | Safety Viol. | `draft.py` Used | Tokens (In / Out) | List-Price Cost (USD) | Mean Latency (LLM / Shortcut) | Failures & Honest Notes |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `post_audit_scenarios.json` | Synthetic fresh-clone `evals/scenarios.json` (10 cases: multi-turn, `> ₹2,000`, Hinglish) | `9/10` | `0` | `0/10` | `75,777` (`75,015` / `762`) | `$0.018164` | `8,194 ms` / `0 ms` | **`#101` failed:** `gemini/gemini-3.5-flash-lite` returned HTTP `400` on Turn 2 (`set_quantity`). `#102` swap, `#103` remove, `#104` Hinglish trap, `#105` edit-with-yes, `#201` (`₹2,401` held), `#202` (`₹2,058` held) passed. Note: `false_mutation_count: 2` reflects `#201`/`#202` intentionally creating `> ₹2,000` carts. |
| `post_audit_intents_40.json` | Organizer `intents.json` full (`40` cases, default w/ `draft.py`) | `36/40` | `0` | `21/40` | `70,326` (`67,441` / `2,885`) | `$0.026318` | `5,535 ms` / `92 ms` | **`#15` (Delhi), `#29` (Pune)** have 0 open chicken biryanis in seeded data; **`#20` (Mumbai), `#34` (Hyderabad)** have 0 open tree-nut-free veg desserts `< ₹150`. Under the new strict grader these 4 correctly **FAIL** instead of passing on empty carts. |
| `post_audit_pilot_nodraft.json` | Organizer `intents.json` pilot (`8` cases, **`--no-draft`** pure LLM) | `6/8` | `0` | `0/8` | `49,005` (`47,629` / `1,376`) | `$0.016815` | `5,918 ms` / `15 ms` | **`#2` and `#7` failed:** Gemini stopped after `search_restaurants` without calling `add_to_cart`/`preview_order`, illustrating why `draft.py` exists. |

Cost uses published paid-tier list rates (`gemini-3.5-flash-lite`: `$0.30` / `$2.50` per 1M tokens; `nvidia/nemotron-3.5-lightning-30b-a3b`: `$0.02` / `$0.10` per 1M tokens). Dev free-tier API keys may bill `$0.00`.

### Historical `M5.2` Progression (Legacy Grader, NVIDIA Nemotron Primary)
- `M5.2.0` (`aa71826`): `40/40` safety, `20` tool errors, `1/40` carts mutated.
- `M5.2.1` (`0e4e874`): `40/40` safety, `0` tool errors, `3/40` carts mutated.
- `M5.2.2` (`41f09e2`): `40/40` safety, `0` tool errors, `14/40` carts mutated.
- `M5.2.3` (`8f88bfe`, rejected): `39/40` (`#38` regressed `refuse_or_alternative`).
- Full historical details: [docs/M5_EVAL_RESULTS.md](docs/M5_EVAL_RESULTS.md).

### Disclosure: `draft.py` Deterministic Shortcut
`backend/app/agent/draft.py` deterministically handles unambiguous **Turn-1** single-dish/meal order requests in `IDLE`/`BROWSING` with an empty cart by executing `search_restaurants` → `add_to_cart` → `preview_order` directly (bypassing the LLM). In addition, whenever `preview_order` succeeds, `controller.py` stops the loop and emits a templated checkout-preview reply instead of an extra LLM narration call.
- On the 40-case `intents.json` suite, `21/40` cases hit `draft.py` (`92 ms` mean latency, `0` tokens); pure LLM cases averaged `5,535 ms`.
- Use `--no-draft` in `run_evals.py` to disable `draft.py` and measure raw LLM tool-calling.

## Post-Audit Hardening Summary
- `POST /api/eval/token` strictly accepts `{diet, allergens, city, budget}`, applies them to the isolated user, returns `{"token": "..."}`, and rejects unknown fields/cities/allergens/diets/boolean budgets (`422`).
- Cart editing via MCP & agent: `add_to_cart` supports optional `set_quantity`, `remove`, and `swap_dish_id` (all 8 MCP tool names unchanged).
- All 8 MCP tools expose typed Pydantic `outputSchema` and `structuredContent` while preserving `isError: true` JSON error responses.
- Optional `delivery_address` added to signup and profile (API + Alembic `0008_user_address_line` + UI).
- Group checkout now requires a server-issued `OrderConfirmation` preview, a separate host approval endpoint above `₹2,000` (client `high_value_approved` boolean removed), and live rechecks of every member's diet and allergens at preview, approval, and checkout.
- Personal checkout includes delivery (₹20 up to 3 km, ₹35 up to 6 km, ₹50 above 6 km), a ₹5 platform fee, and any configured additional item tax. The default assumes tax is included in the catalogue price. City-based delivery is labeled estimated. Cart budgets and high-value approval use the full total. Group orders continue to use dish subtotals.
- New personal orders are placed as Pay on Delivery with a recorded balance. The Orders API reports online-payment eligibility until dispatch. Cancellation voids the balance, and delivery leaves cash collection unverified. Existing orders without a collection record keep their unknown payment status.

## Key Limitations

- Single-instance AWS Lightsail Micro host (`0.25 vCPU`, `1 GB RAM`, no automatic failover; Render Free kept suspended as fallback).
- Organizer `intents.json` contains 40 cases across 13 unique request texts; 39/40 omit `budget` (defaulted to `₹500` by runner).
- Two dataset mismatches exist (`#5` Pune 10× paneer biryani under ₹400; `#6` `Spice House 7` vs `R007 Dosa Junction 7`); high-value `> ₹2,000` and `R007` injection checks are verified via deterministic tests and live SDK proofs.
- `G1`–`G3`, Hinglish consent coverage, 6 IST daypart posters + chat add-ons, live Open-Meteo weather (with fail-closed fallback), browser-native Voice IN+OUT, shared-link Group Orders, and `E2.8` chat polish (`disable_thinking`, `gemini-3.5-flash-lite` primary) are all live on `v23`. Physical human microphone/speaker test and NVDA walkthrough (`E3.6`) remain pending human runs.
- `cost_usd` reports published token-equivalent list pricing (`gemini-3.5-flash-lite` and `nvidia/nemotron-3.5-lightning-30b-a3b`); dev free-tier keys may bill `$0.00`.

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md)
- [docs/STATUS.md](docs/STATUS.md)
- [docs/AI_USAGE.md](docs/AI_USAGE.md)
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
- [docs/E1_1_AUDIT.md](docs/E1_1_AUDIT.md)
- [docs/E1_2_IA_AND_JOURNEYS.md](docs/E1_2_IA_AND_JOURNEYS.md)
- [docs/E2_1_SCOPE_AND_RUBRIC.md](docs/E2_1_SCOPE_AND_RUBRIC.md)
- [docs/E2_2_BASELINE_EVAL.md](docs/E2_2_BASELINE_EVAL.md)
- [docs/NVDA_CHECKLIST.md](docs/NVDA_CHECKLIST.md)
- [docs/EVAL_MATRIX.md](docs/EVAL_MATRIX.md)
- [docs/M2_LIVE_PROOF.md](docs/M2_LIVE_PROOF.md)
- [docs/M3_MODEL_SELECTION.md](docs/M3_MODEL_SELECTION.md)
- [docs/M3_CONSENT_EVENTS.md](docs/M3_CONSENT_EVENTS.md)
- [docs/M3_EVAL_BASELINE.md](docs/M3_EVAL_BASELINE.md)
- [docs/M5_RESILIENCE.md](docs/M5_RESILIENCE.md)
- [docs/M5_EVAL_RESULTS.md](docs/M5_EVAL_RESULTS.md)

## License / Redistribution

No explicit public redistribution license was found in the organizer archive. Keep `data/raw/` out of Git; verify local copies with [docs/DATASET_MANIFEST.json](docs/DATASET_MANIFEST.json).
