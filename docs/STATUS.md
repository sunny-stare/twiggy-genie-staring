# Project Status Ledger

## Day 1 handoff

- **Date and owner:** 2026-12-21 IST, Sunny. Day 1 engineering and deployment evidence recorded. Owner sign-off pending.
- **Repository and deployed revision:** The [live Render service](https://twiggy-genie-staring.onrender.com) runs the Day 1 application revision `57f5656`. GitHub reports repository creation at 2026-12-21 17:19:02 UTC. Compare with the organizer’s unlock.
- **Inputs and decisions:** Verified the organizer archive checksum. Owner reports a fresh AWS Free account, $140 available, and eligible products including Lambda, API Gateway and DynamoDB. The list excludes EC2 and RDS. Selected Render Free plus Neon Free for the existing Docker/Caddy/PostgreSQL stack. Owner reports Gemini AI Studio trial and NVIDIA Build free access. Gemini, NVIDIA NIM and OpenRouter remain the model candidates with $0 out of pocket.
- **Changes:** Single-service Docker image, Caddy routing, authenticated synthetic SSE check, provider probes, PostgreSQL-backed CI smoke workflow, anonymous eval token issuance limit, and the organizer expectation matrix.
- **Evidence:** [Existing CI run](https://github.com/sunny-stare/twiggy-genie-staring/actions/runs/50857872104) passed backend, frontend and secret scan. Locally Ruff, 12 backend tests and the Vite build passed. Dataset audit passed with 120 restaurants, 3,000 dishes and 40 intents. On PostgreSQL 16.16, Alembic reached head and both seed runs returned 120 restaurants, 3,000 dishes and 3,133 allergen links. Local Caddy served the frontend, passed authenticated prototype discovery and delivered two SSE events 1.00 seconds apart.
- **Hosted evidence:** [Deployment CI](https://github.com/sunny-stare/twiggy-genie-staring/actions/runs/50867560022) passed, including the container and PostgreSQL smoke. Render Free and Neon Free are both in Singapore. Public HTTPS, PostgreSQL-backed eval token issuance, anonymous rejection and authenticated prototype discovery on exact `/mcp`, SSE and logout passed. First observed health request took 9.39 seconds during rollout, and the repeat took 0.48 seconds. The two SSE events arrived 0.98 and 1.00 seconds apart on the two runs. The first run is rollout timing. Cold-start timing after an idle window is pending.
- **Model evidence:** Gemini `gemini-3.1-flash-lite` passed synthetic inference in 1.75 seconds and NVIDIA `qwen/qwen4-35b-a3b` in 21.44 seconds. OpenRouter model discovery passed, while generation attempts failed or were rate-limited. Final model selection is M3.1.
- **Hosted catalogue:** Neon reported `0001_identity_and_catalogue` at migration head. Two successive seeds each produced 120 restaurants, 3,000 dishes and 3,133 allergen links.
- **Blockers:** Owner confirmed the submission deadline as Sunday, 27 December 2026 at 11:59 PM IST and a seven-day build period. Exact unlock wording and dataset redistribution terms are still pending. Full MCP transport is planned for M2.3.
- **AI and review:** See [AI usage](AI_USAGE.md). Owner validation and M0 interview sign-off are pending. The duplicate-ID drill ran in pytest. The renamed-tool drill is recorded in the private M0 report.
- **Next acceptance check:** Begin M1.3 discovery and policy using the verified catalogue and owner-scoped profile. Acceptance is deterministic eligibility and ranking before cart mutations. Recheck [deployment and model probes](DEPLOYMENT.md) as the service changes.

## Stage matrix

| Stage | Status | Evidence or remaining work |
|---|---|---|
| M0.1 Release owner | Public repo and CI verified | Official unlock comparison pending |
| M0.2 Data and QA | Local audit verified | [Expectation matrix](EVAL_MATRIX.md) and [manifest](DATASET_MANIFEST.json) recorded. Redistribution terms pending. |
| M0.3 Platform | Verified | Local Caddy and PostgreSQL smoke and remote container CI passed |
| M0.4 Operations | Live feasibility verified | Public Render/Neon smoke and Gemini inference passed. Idle cold-start measurement and additional provider comparison pending. |
| M1.1 Identity | Local verification passed | SQLite identity suite and issuance-cap test passed. PostgreSQL token issuance, scoped MCP and logout worked through local Caddy. |
| M1.2 Catalogue | Local and hosted PostgreSQL verification passed | Migration and two full seeds succeeded on Neon and locally. SQLite tests cover rollback and preservation of user state. |
| M1.3 Discovery and policy | Local verification passed | Deterministic own-city eligibility, diet/allergen policy, Haversine ETA, price boundaries, stable ranking, and `/api/restaurants` + `/api/restaurants/{id}/menu`. Ruff, mypy, and 32 backend tests passed. |
| M1.4–M5 | Pending | Next: M1.4 Cart. |
