# Production & Fallback Deployment

## Primary Production — AWS Lightsail Micro (`E0`, `2026-12-25`)

- **Live URL:** https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com
- **MCP Endpoint:** https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com/mcp
- **Service:** AWS Lightsail Container Service `twiggy-genie` (`micro-1`: `$10/mo`, `0.25 vCPU`, `1 GB RAM`, `500 GB` transfer, managed HTTPS) in `ap-southeast-1` (Singapore), co-located with Neon PostgreSQL (`ap-southeast-1`).
- **Pre-`E0` baseline tag:** `pre-e0-baseline` (`aedf182`).
- **AWS Free plan governance:** Live console audit (`2026-12-25`) corrected the Day 1 note below: `271` services (including Lightsail, EC2, ECS/Fargate, ECR, and RDS) are covered by the owner's Free plan credits (`$140.00` issued, `$130.90` est. remaining as of `2026-12-25`; hard Free plan cutoff `Jun 16, 2027`). AWS App Runner remains gated on the Free plan. Monthly Cost Budget `twiggy-monthly-budget` (`$15/mo`, alerts at 85%/100% actual and 100% forecasted) and CloudWatch billing alerts are enabled.
- **CI/CD & Secrets (`.github/workflows/deploy-aws.yml`):**
  - **Authentication:** GitHub Actions OIDC (`token.actions.githubusercontent.com`) assuming least-privilege role `twiggy-genie-gha-deploy` locked to this repository's immutable subject claim on `refs/heads/main`. Zero long-lived AWS access keys in GitHub Secrets.
  - **Registry:** Private Amazon ECR repository `twiggy-genie` (`ap-southeast-1`, `scanOnPush=true`, lifecycle policy keeps last 10 images). Lightsail pulls via its `ecrImagePullerRole` with read-only repository policy (`BatchGetImage`, `GetDownloadUrlForLayer`, `BatchCheckLayerAvailability`).
  - **Secrets stored exclusively in GitHub Secrets:** `DATABASE_URL`, `SECRET_KEY` (freshly generated 64-hex for AWS), `NVIDIA_API_KEY`, `GEMINI_API_KEY`, `AWS_DEPLOY_ROLE_ARN`.
  - **Non-secret configuration:** `LLM_PROVIDER=nvidia`, `LLM_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b`, `LLM_FALLBACK_PROVIDER=gemini`, `LLM_FALLBACK_MODEL=gemini-3.5-flash-lite`, `LLM_TIMEOUT_SECONDS=20.0`, `LLM_MAX_RETRIES=0`, `LIFECYCLE_WORKER_ENABLED` (repo variable), `MCP_INTERNAL_URL=http://127.0.0.1:8000/mcp` (default in `deploy/start.sh`).
- **Rollback Procedure (no rebuild required):**
  ```sh
  gh workflow run deploy-aws.yml --ref main -f image_tag=<PREVIOUS_7CHAR_SHA>
  ```
  Always verify schema compatibility before rolling back across an Alembic migration.
- **Single-Active Worker Rule:** Only one host should poll Neon PostgreSQL with `LIFECYCLE_WORKER_ENABLED=true`. During dual-run validation AWS ran with `false`; after cutover (`2026-12-25`), the Render fallback service (`twiggy-genie-staring`, `srv-dckmrtutlv9c73cnpsn0`) was **suspended** (reversible via *Resume Web Service*, Auto-Deploy `Off`) so AWS Lightsail Micro is the sole active worker. (Order transitions also use CAS row-level locking in `services/lifecycle.py`.)
- **Verified `E0` Evidence & Baseline:**
  - `27352c4` (v1): `CI` `51765955723` (4/4), `Deploy AWS Lightsail` `51765955778` (`3m 59s`), smoke passed (`0.96s` health, `/mcp` ok, 2 SSE events `1.00s` apart). Browser check passed (`0` console errors, `0` failed requests).
  - Real defect caught & fixed: `27352c4` Genie turn returned `MCP_DISCOVERY_ERROR` because Caddy forwards the public `Host` header without `--proxy-headers`, causing `request.base_url` to emit `http://...` → `301` redirect to HTTPS (refused by MCP SDK). Fixed in `2be5923` via `MCP_INTERNAL_URL=http://127.0.0.1:8000/mcp` + `--proxy-headers --forwarded-allow-ips=127.0.0.1`.
  - `2be5923` (v2): `CI` `51767092944` (4/4), `Deploy AWS Lightsail` `51767092966` (`4m 10s`). Full 8-tool MCP flow, cross-user isolation (`HTTP 404`), order SSE stream (`4` events), DB discovery (`402.2ms`, `18` restaurants), manual REST checkout + cancel (`592.3ms`), and live Genie AI turn → `preview_order` (`conf_c593c37d65864509`) → `/approve` (`ord_cedab18ba3b94489`) → cancel passed.
  - Rollback drill (`51767756376`, skip-build `image_tag=27352c4`, v3): passed in `3m 56s` with live smoke check green.
  - Roll-forward (`51768321886`, skip-build `image_tag=2be5923`, `LIFECYCLE_WORKER_ENABLED=true`, v4): passed in `3m 53s` with smoke green; live lifecycle worker auto-advanced `ord_cb09b71397b34b6c` from `PLACED` to `ACCEPTED` in `21.0s` (cancelled cleanly afterward).
  - **Baseline latency (AWS Lightsail Micro vs Render Free):**
    - `/health`: `0.96s` initial smoke; warm ×5 `mean=203.1ms`, steady `104.5–114.5ms` (`580.7ms` first TLS handshake). Compare Render Free: `44.75s` cold / `0.37s` warm.
    - DB discovery (`/api/restaurants?city=Bengaluru`): `402.2ms`.
    - Manual REST checkout + cancel: `592.3ms`.
    - Genie turn 1 (`search_restaurants` + 3× `add_to_cart` + `preview_order`): `33.5s` (LLM multi-call latency baseline for `E1`/`E2`).

---

## Day 1 deployment (historical fallback — Render Free)

*(Historical Day 1 record preserved below. The Day 1 AWS eligibility note was superseded by the `2026-12-25` live console audit above.)*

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
