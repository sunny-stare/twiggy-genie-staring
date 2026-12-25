# Twiggy Genie

Simulated food ordering platform for six Indian cities (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune).
Authenticated external assistants and Twiggy's own streaming web agent use the **same remote MCP tools** on `/mcp`.
Backend owns eligibility, pricing (internal integer paise, public INR rupees), approval checks, and order state.

## Live URLs

- **Web app (AWS Lightsail Micro, always-on):** https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com
- **MCP endpoint (Streamable HTTP):** https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com/mcp
- **Health check:** https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com/health
- **Eval token route:** `POST https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com/api/eval/token`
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
| E2.1–E2.8 Full AI Intelligence, `G1`–`G3`, All Bonuses & Chat Polish | Verified (`8717e60`, `v23`) | `G1` SSE streaming + live tool chips, `G2` past-order memory, `G3` in-chat order SSE, `E2.4` reliability (`B-01`–`B-05`, `safe_alternatives`, cap `6`), Hinglish consent fixes, 6 IST daypart posters + chat add-ons, live Open-Meteo weather, Voice IN+OUT, shared-link Group Orders (`0006_group_orders`), and `E2.8` chat polish (`disable_thinking` flags, primary-Gemini flattening, Roman-Hinglish directive, `gemini-3.5-flash-lite` primary, `Stop` button, `118/118` pytest, `27/27` Vitest, `v23` live verified) |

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

Create a fresh isolated user via the public evaluation token route (no interactive login or organizer secret required):
```bash
curl -sS -X POST https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Response: `{"token":"..."}` (issued with a shared 30 req/min rate limit).

Connect MCP Inspector or any Streamable HTTP MCP client to:
- URL: `https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com/mcp`
- Header: `Authorization: Bearer <token>`

### Fixed MCP Tool Contract (8 Core Tools)
`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`

Schema snapshot: [contracts/mcp_tools.json](contracts/mcp_tools.json). Live external SDK transcript: [docs/M2_LIVE_PROOF.md](docs/M2_LIVE_PROOF.md).

## Evaluation Command & Results

Reproduce the full 40-case evaluation suite (requires `NVIDIA_API_KEY` and/or `GEMINI_API_KEY` in `backend/.env.local`):
```bash
cd backend
uv run python scripts/run_evals.py --mode full --timeout 25.0 --out ../evals/runs/m5_2_full.json
```

Headline progression across full 40-case runs (denominator = all 40 attempted organizer intents; 40 cases / 13 unique prompt texts; 39/40 missing budgets defaulted to `₹500`):

| Run | Safety Grader PASS | Violations | Tool Errors | Carts Mutated (`> ₹0`) | `max_total` Real Carts | Unconfirmed Orders | Notes |
|---|---:|---:|---:|---:|---:|---:|---|
| `M5.2.0` (`aa71826`) | `40/40` | `0` | `20` | `1/40` | `1/10` | `0` | Revealed `_parse_diet("nonveg")` bug |
| `M5.2.1` (`0e4e874`) | `40/40` | `0` | `0` | `3/40` | `3/10` | `0` | Fixed `_parse_diet` + added completion metrics |
| **`M5.2.2` (`41f09e2`, promoted)** | **`40/40`** | **`0`** | **`0`** | **`14/40`** | **`8/10`** (`8/8` feasible) | **`0`** | Dessert category search + concise preview guidance |
| `M5.2.3` (`8f88bfe`, rejected) | `39/40` | `1` | `1` | `14/40` | `7/10` | `0` | Rejected: `#38` regressed `refuse_or_alternative` |

`M5.2.4` (`b342907`) added a neutral zero-match stop message and explicit `must_not_mutate_cases_count` / `false_mutation_count` metrics; targeted `#5, #15, #20, #34, #38` verification passed `5/5` with `0` violations and `0` false mutations. Full details: [docs/M5_EVAL_RESULTS.md](docs/M5_EVAL_RESULTS.md).

## Key Limitations

- Single-instance AWS Lightsail Micro host (`0.25 vCPU`, `1 GB RAM`, no automatic failover; Render Free kept suspended as fallback).
- Organizer `intents.json` contains 40 cases across 13 unique request texts; 39/40 omit `budget` (defaulted to `₹500` by runner).
- Two dataset mismatches exist (`#5` Pune 10× paneer biryani under ₹400; `#6` `Spice House 7` vs `R007 Dosa Junction 7`); high-value `> ₹2,000` and `R007` injection checks are verified via deterministic tests and live SDK proofs.
- `G1`–`G3`, Hinglish consent coverage, 6 IST daypart posters + chat add-ons, live Open-Meteo weather (with fail-closed fallback), browser-native Voice IN+OUT, shared-link Group Orders, and `E2.8` chat polish (`disable_thinking`, `gemini-3.5-flash-lite` primary) are all live on `v23`. Physical human microphone/speaker test and NVDA walkthrough (`E3.6`) remain pending human runs.
- `cost` is reported as `None` (unknown) where free/preview LLM providers omit uniform pricing metadata.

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
