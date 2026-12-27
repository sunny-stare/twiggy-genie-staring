# Production & Fallback Deployment

On Lightsail, Caddy trusts the private ingress proxy and reads the forwarded IP chain from right to left. It sends a single resolved client address to Uvicorn on loopback. Other deployments default to trusting loopback only. Enable ingress proxy trust only where direct access to Caddy is restricted to the trusted proxy network.

Production smoke checks sign in to a dedicated test account. Provision that account and set the GitHub Actions secrets `SMOKE_EMAIL` and `SMOKE_PASSWORD`. For a custom domain, include its authority in `MCP_ALLOWED_HOSTS` alongside the internal MCP authority, and its browser origin in `ALLOWED_ORIGINS`.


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
  - **Non-secret configuration:** `LLM_PROVIDER=nvidia`, `LLM_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b`, `LLM_FALLBACK_CHAIN=gemini:gemini-3.5-flash-lite,gemini:gemini-3.1-flash-lite`, `LLM_NVIDIA_RPM=30`, `LLM_TIMEOUT_SECONDS=20.0`, `LLM_MAX_RETRIES=0`, `LIFECYCLE_WORKER_ENABLED` (repo variable), `MCP_INTERNAL_URL=http://127.0.0.1:8000/mcp` (default in `deploy/start.sh`).
  - **Rate-limiting & failover protection (single-worker in-memory):**
    - Outbound NVIDIA calls use a thread-safe rolling 60-second window + spacing limiter (`EvalRequestPacer`, `LLM_NVIDIA_RPM=30`, hard ceiling `35` in `api/agent.py` — strictly under 40 RPM). When bursts would wait `> 2.0s`, fallback chains fast-skip immediately to `gemini-3.5-flash-lite` → `gemini-3.1-flash-lite` without reserving a slot or stalling.
    - Per-`(provider, model)` `CooldownRegistry` circuit-breaks `429` (using bounded `Retry-After`, default `60s`, cap `300s`) and NVIDIA `401`/`403` (`300s`), skipping cooled models immediately in `0 ms` (`llm_provider_skip`).
    - `/mcp` enforces generous **per-user** sliding-window limits (`MCP_RATE_LIMIT_BURST_10S=40`, `MCP_RATE_LIMIT_PER_MIN=120`, dynamic `Retry-After`) so runaway clients cannot starve the `micro-1` worker while parallel judge users remain unaffected.
    - Scaling note: in-memory limiters reset on restart and assume one `uvicorn` worker; multi-worker/replica deployments require a shared store (e.g., Redis).
  - In Lightsail container logs, search for `llm_provider_failure`, `llm_provider_skip`, `next_model=gemini-3.5-flash-lite`, or `next_model=gemini-3.1-flash-lite` to inspect failover transitions. A failure with `model=gemini-3.1-flash-lite` and `next_model=None` ends provider failover for that call.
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

## Emergency Fallback — Render Free (Suspended)

- **Service:** `twiggy-genie-staring` (`srv-dckmrtutlv9c73cnpsn0`), Docker Free tier in Singapore, **suspended** with Auto-Deploy `Off` so AWS Lightsail Micro remains the sole active lifecycle worker.
- **Blueprint:** `render.yaml` (`DATABASE_URL` = Neon TLS `postgresql+psycopg://`, `SECRET_KEY`, `ALLOWED_ORIGINS`, single worker, `/health` probe).
- **Measured Render Free cold-start history (why AWS Lightsail replaced it):**
  - `2026-12-21` rollout: `9.39s` initial / `0.48s` warm.
  - `2026-12-22` overnight wake: `~38s` wake window / `0.67s` warm.
  - `2026-12-25` clean 120s idle probe: **`44.75s` cold / `0.37s` warm** (`smoke_deployment.py`: `/health` `0.64s`, `/mcp` ok, 2 SSE events `1.00s` apart).
- **Cutover safety:** Only resume Render if AWS fails and after fencing AWS `LIFECYCLE_WORKER_ENABLED=false` (never run two active workers against the same Neon DB).
- **LLM probes:** `uv run --locked python scripts/probe_llm.py <nvidia|gemini> <MODEL_ID>` (active deployed chain: `nvidia/nemotron-3.5-super-vl-120b-a12b` → `gemini-3.5-flash-lite` → `gemini-3.1-flash-lite` with `LLM_NVIDIA_RPM=30`).
