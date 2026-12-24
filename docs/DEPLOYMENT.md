# Day 1 deployment

Keep out-of-pocket spend at $0. The owner's AWS Free plan has $140 in credits. The applicable products include Lambda, API Gateway and DynamoDB, and the list excludes EC2 and RDS. Serving the current Docker/Caddy app through the eligible AWS compute path would require a Lambda deployment adapter and a separate PostgreSQL host. Use Render Free plus Neon Free for Day 1 and record cold-start latency after an idle period before judging.

## Deploy the fallback

1. Create a Neon PostgreSQL project on the Free plan. Use a TLS-enabled connection string with the `postgresql+psycopg://` scheme.
2. Create a Render Blueprint from the repository root using `render.yaml`. It selects the Free Docker service in Singapore and generates `SECRET_KEY`. Enter the Neon connection string as `DATABASE_URL` in the dashboard. The service receives a port and public HTTPS endpoint from Render. Set `ALLOWED_ORIGINS` to the browser client's origin if it is hosted separately.
3. Deploy a single instance. Startup runs `alembic upgrade head` before Caddy serves the frontend and proxies API and MCP requests. Configure `/health` as the service health check.
   The instance enforces a shared rolling limit on anonymous eval token issuance. The default is 30 requests per minute. Keep one API worker for this deployment.
4. From the local checkout, point the backend process at the deployment database and run these commands with the organizer dataset left in its ignored local directory. Run the seed twice and record the counts.

   ```sh
   cd backend
   uv run --locked alembic current
   uv run --locked python -m scripts.seed_catalogue
   uv run --locked python -m scripts.seed_catalogue
   uv run --locked python scripts/smoke_deployment.py https://YOUR-SERVICE.onrender.com
   ```

The smoke command checks HTTPS, anonymous rejection on exact `/mcp`, eval token issuance, authenticated prototype discovery and ping, and delivery of two SSE events without buffering. Full Streamable HTTP MCP and real commerce tool calls are scheduled for M2.3.

Record the hostname, Git SHA, Alembic revision, seed counts, cold and warm health times, and smoke output in the handoff. For app rollback, redeploy the last verified revision, then run the smoke command. Check schema compatibility before rolling back across a migration, and restore from a verified database backup if necessary.

### Observed Render Free latency

- **2026-12-21 (rollout):** initial `/health` 9.39s, repeat 0.48s.
- **2026-12-22 (~12:45 IST, overnight idle wake):** initial wake attempt aborted and timed out at 30s while the instance resumed; immediate `httpx` retry returned `HTTP 200` in 7.56s (~38s total observed wake window), warm repeat `HTTP 200` in 0.67s.
- **2026-12-25 (~00:07 IST, clean single-request 120s idle probe):** `HTTP 200` in **44.75s** cold (`{"status":"ok","version":"0.1.0"}`), warm repeat `HTTP 200` in **0.37s**. Follow-up `smoke_deployment.py` passed: health `0.64s`, authenticated `/mcp` discovery and prototype probe passed, two SSE events arrived `1.00s` apart.

## LLM feasibility

Use Gemini, NVIDIA NIM and OpenRouter as access permits. Check the exact model's free allowance in each account. Supply keys through the process environment and run the synthetic probe once per accessible provider. For a local-only environment file, put the keys in ignored `backend/.env.local` and insert `--env-file .env.local` before `python` in the commands below. API keys are unnecessary on the public application for Day 1.

```sh
cd backend
uv run --locked python scripts/probe_llm.py gemini YOUR_GEMINI_MODEL
uv run --locked python scripts/probe_llm.py nvidia YOUR_NVIDIA_MODEL
uv run --locked python scripts/probe_llm.py openrouter YOUR_OPENROUTER_MODEL:free
```

Record the exact model IDs, access or quota failures and latency. Use named candidates for the M3.1 comparison so results can be reproduced.
