# Twiggy Genie

Simulated food ordering platform for six Indian cities (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune).
Authenticated external assistants and Twiggy's own streaming web agent use the **same remote MCP tools** on `/mcp`.
Backend owns eligibility, pricing, approval checks, and order state.

## Status

M0–M2 engineering verified (identity, catalogue, discovery/policy, cart, checkout, lifecycle, Streamable HTTP MCP server). Next: M3.1 provider selection & agent host. See [docs/STATUS.md](docs/STATUS.md) for current stage status and [ARCHITECTURE.md](ARCHITECTURE.md) for design.

## Quick start (local)

### Prerequisites
- Python 3.11+ (`uv` recommended)
- Node.js 22+
- PostgreSQL 16 (via Docker Compose or local install)

### Setup
```bash
cp .env.example .env
# Place twiggy_genie_v1 dataset in data/raw/twiggy_genie_v1/
# Expected zip SHA-256: c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f
```

### Dataset audit (M0.2)
```bash
python backend/scripts/audit_dataset.py
```

### Backend checks
```bash
cd backend
uv sync --extra dev
uv run pytest
```

### Run backend (dev)
```bash
cd backend
uv run uvicorn app.main:app --reload --port 8000
```

### MCP tools (fixed contract)
`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`

Contract snapshot: [contracts/mcp_tools.json](contracts/mcp_tools.json)

## Evaluation token endpoint
```bash
POST /api/eval/token
Content-Type: application/json

{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}
```

## AI usage disclosure
See [docs/AI_USAGE.md](docs/AI_USAGE.md).

## License / Redistribution
No explicit public redistribution license was found in the organizer archive. Keep `data/raw/` out of Git; verify local copies with [docs/DATASET_MANIFEST.json](docs/DATASET_MANIFEST.json).
