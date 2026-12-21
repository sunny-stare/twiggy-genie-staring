# Project Status Ledger

## Day 1 handoff

- **Date and owner:** 2026-12-21 IST, Sunny. M0 closeout in progress.
- **Repository and deployed revision:** Public `main` at `c0a9d5f` at the start of this pass. Public page returned HTTP 200 without authentication. GitHub reports creation at 2026-12-21 17:19:02 UTC. Compare with the organizer’s unlock. Deployment preparation is local. No live revision yet.
- **Inputs and decisions:** Verified the organizer archive checksum. Owner reports a fresh AWS Free account, $140 available, and eligible products including Lambda, API Gateway and DynamoDB. The list excludes EC2 and RDS. Selected Render Free plus Neon Free for the existing Docker/Caddy/PostgreSQL stack. Owner reports Gemini AI Studio trial and NVIDIA Build free access. Gemini, NVIDIA NIM and OpenRouter remain the model candidates with $0 out of pocket.
- **Changes:** Single-service Docker image, Caddy routing, authenticated synthetic SSE check, provider probes, PostgreSQL-backed CI smoke workflow, anonymous eval token issuance limit, and the organizer expectation matrix.
- **Evidence:** [Existing CI run](https://github.com/sunny-stare/twiggy-genie-staring/actions/runs/50857872104) passed backend, frontend and secret scan. Locally Ruff, 12 backend tests and the Vite build passed. Dataset audit passed with 120 restaurants, 3,000 dishes and 40 intents. On PostgreSQL 16.16, Alembic reached head and both seed runs returned 120 restaurants, 3,000 dishes and 3,133 allergen links. Local Caddy served the frontend, passed authenticated prototype discovery and delivered two SSE events 1.00 seconds apart.
- **Blockers:** Owner confirmed the submission deadline as Sunday, 27 December 2026 at 11:59 PM IST and a seven-day build period. Exact unlock wording and dataset redistribution terms are still pending. Render/Neon access and provider keys in a secret environment are needed for hosted and LLM checks. The container build, updated remote CI, public HTTPS and remote stream timing still need verification. Full MCP transport is planned for M2.3.
- **AI and review:** See [AI usage](AI_USAGE.md). Owner validation and M0 interview sign-off are pending. The duplicate-ID drill ran in pytest. The renamed-tool drill is recorded in the private M0 report.
- **Next acceptance check:** Start the verified image on the selected host and run the [deployment and model probes](DEPLOYMENT.md), then record the deploy SHA, PostgreSQL seed counts, and free-tier probe outcomes.

## Stage matrix

| Stage | Status | Evidence or remaining work |
|---|---|---|
| M0.1 Release owner | Public repo and CI verified | Official unlock comparison pending |
| M0.2 Data and QA | Local audit verified | [Expectation matrix](EVAL_MATRIX.md) and [manifest](DATASET_MANIFEST.json) recorded. Redistribution terms pending. |
| M0.3 Platform | Local Caddy and PostgreSQL smoke verified | Container build and updated remote CI awaiting execution |
| M0.4 Operations | Free hosting selected, live checks pending | Render/Neon account access, deployment, and provider probes |
| M1.1 Identity | Local verification passed | SQLite identity suite and issuance-cap test passed. PostgreSQL token issuance, scoped MCP and logout worked through local Caddy. |
| M1.2 Catalogue | Local PostgreSQL verification passed | Migration and two full seeds succeeded. SQLite tests cover rollback and preservation of user state. |
| M1.3–M5 | Pending | Scheduled for Days 2–5 |
