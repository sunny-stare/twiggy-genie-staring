# Project Status Ledger

## Day 2 closeout — M2 Engineering Verified

- **Date and owner:** 2026-12-22 IST, Sunny. M0–M2 engineering verified in local checks and GitHub Actions CI. Human interview rehearsal remains pending for M0, M1, and M2 per the production plan.
- **Repository and deployed revision:** Render promoted `main` at `85a16ba` (`dep-dclbp3btqb8s7391vge0`) on 2026-12-22. See the [M2.4 live proof](M2_LIVE_PROOF.md) for the deploy record and external MCP SDK transcript.
- **Official unlock verification (M0.1 — Closed):** The owner confirmed the official contest start as `2026-12-21 00:00:00 IST` (`2026-12-20 18:30:00 UTC`), with submission due `2026-12-27 23:59:00 IST` (seven-day build window). GitHub records repository creation at `2026-12-21 17:19:02 UTC` (`2026-12-21 22:49:02 IST`), which is 22 hours, 49 minutes, and 2 seconds after the official unlock.
- **Dataset redistribution policy (M0.2 — Closed):** The organizer archive `README.md` specifies seeding instructions but contains no explicit license granting public redistribution. In accordance with Section 5 of the production plan, raw dataset files remain excluded from the public repository (`.gitignore`) and are provisioned locally via the organizer download and SHA-256 verification manifest in [DATASET_MANIFEST.json](DATASET_MANIFEST.json). Revisit only if the organizer issues explicit public redistribution terms.
- **Inputs and decisions:** Verified the organizer archive checksum (`c05d33d4...ce5c68f`). Owner reports a fresh AWS Free account with $140 available covering Lambda, API Gateway, and DynamoDB (excluding EC2 and RDS). Selected Render Free plus Neon Free (both Singapore) to run the existing Docker/Caddy/PostgreSQL stack at $0 out of pocket. Gemini, NVIDIA NIM, and OpenRouter remain the model candidates for M3.1 selection.
- **Changes:**
  - Day 1 (`9f67375`, `c0a9d5f`, `57f5656`, `ceb0952`): Repository setup, dataset audit, identity/catalogue schema and migrations (`0001_identity_and_catalogue`), transactional catalogue seed, single-service Docker/Caddy image, SSE probe, provider probes, and CI smoke workflow.
  - Day 2 — M1 (`349d018`, `3c22148`): M1.3 deterministic policy engine, discovery/menu API; M1.4 persistent cart (`0002_cart`), write-time policy checks, server-side repricing, atomic swap, spending authority, optimistic locking.
  - Day 2 — M2 (`446f270`, `37a1bf4`, `6498e6c`): M2.1 checkout previews/orders (`0003_checkout_and_orders`), high-value gate (> ₹2,000), idempotency recovery; M2.2 lifecycle progression (`0004_order_lifecycle`), cancellation matrix, worker serialization; M2.3 Streamable HTTP MCP server (`mcp 2.4.0`) wired to all 8 contract tools via Bearer `ContextVar` scoping.
- **Evidence:**
  - Latest CI runs all passed 4/4 jobs (`secret-scan`, `backend`, `frontend`, `deployment-smoke`): M1.3 (`50998098843`), M1.4 (`51006287985`), M2.1 (`51008014902`), M2.2 (`51033797185`), M2.3 (`51035099934`), docs (`51035434557`).
  - Local M2.3 verification passed: `ruff check .` (0 issues), `mypy app` (0 issues across 31 source files), and `pytest` (53 passed).
  - Dataset audit passed with 120 restaurants (111 open, 9 closed including `R013`), 3,000 dishes, and 40 intents. Hosted Neon PostgreSQL reached `0001_identity_and_catalogue` and produced identical counts across two successive seeds (120 restaurants, 3,000 dishes, 3,133 allergen links).
- **Hosted cold-start observation (M0.4 — Preliminary measured):**
  - Day 1 rollout health timing: 9.39s initial, 0.48s warm repeat.
  - Day 2 idle wake observation (2026-12-22 ~12:45 IST, after overnight idle): the initial PowerShell wake request encountered a connection abort and 30s timeout while the container resumed; the immediate `httpx` follow-up returned `HTTP 200` in 7.56s (~38s total observed wake window), and the warm repeat returned `HTTP 200` in 0.67s.
  - Follow-up: execute one clean single-request probe with a 120s timeout after a documented 15+ minute idle interval prior to M5 submission.
- **Model evidence:** Gemini `gemini-3.1-flash-lite` completed synthetic inference in 1.75s and NVIDIA `qwen/qwen4-35b-a3b` in 21.44s. OpenRouter model discovery succeeded, while generation calls failed or were rate-limited. Final selection occurs in M3.1.
- **Milestone sign-off status:** M0, M1, and M2 are **Engineering verified / human interview rehearsal pending.** Per Section 1 of the production plan, an AI-generated summary cannot certify human rehearsal performance.
- **AI and review:** See [AI usage](AI_USAGE.md).
- **Next acceptance check:** Implement M3.1 provider selection and agent host (streaming tool-calling agent over `/mcp`).

## Stage matrix

| Stage | Status | Evidence or remaining work |
|---|---|---|
| M0.1 Release owner | Engineering verified | Public repo, CI, secret scan, and unlock comparison (`2026-12-21 00:00 IST` vs `2026-12-21 22:49 IST` creation) verified. |
| M0.2 Data and QA | Engineering verified | Audit, [EVAL_MATRIX.md](EVAL_MATRIX.md), and [DATASET_MANIFEST.json](DATASET_MANIFEST.json) verified. Raw dataset excluded from public repo pending any explicit redistribution license. |
| M0.3 Platform | Engineering verified | Local Caddy/PostgreSQL smoke, contract checks, and remote container CI passed. |
| M0.4 Operations | Engineering verified | Render Free + Neon Free live smoke and Gemini probe passed. Overnight wake observed (~38s window, 0.67s warm); clean single-request 120s cold-start probe scheduled before M5. |
| M0 Gate (Interview) | Pending human rehearsal | Technical drills recorded; owner live walkthrough/rehearsal pending per production plan Section 1. |
| M1.1 Identity | Local and hosted smoke verified | SQLite suite and issuance-cap test passed; PostgreSQL token issuance, scoped `/mcp`, and logout passed through Caddy. |
| M1.2 Catalogue | Local and hosted PostgreSQL verified | Migration and two idempotent seeds passed locally and on Neon; SQLite tests verify rollback and user-state preservation. |
| M1.3 Discovery and policy | Verified (`349d018`) | CI run `50998098843` passed all jobs; 32 backend tests, Ruff, and mypy passed. |
| M1.4 Cart | Verified (`3c22148`) | CI run `51006287985` passed; Alembic `0002_cart` round-trip, independent write-time policy checks, server-side repricing, atomic swap, spending authority, optimistic locking, and 9 cart tests passed (`ruff` 0, `mypy` 0, `pytest` 41/41). |
| M1 Gate (Interview) | Pending human rehearsal | Technical drills covered in tests (₹343 strict boundary; unsafe swap). Owner live walkthrough/rehearsal pending per production plan Section 1. |
| M2.1 Checkout | Verified (`446f270`) | CI run `51008014902` passed (49s); Alembic `0003_checkout_and_orders` round-trip, single-use previews, rejection matrix, exact ₹2,000 vs > ₹2,000 gate, idempotent recovery, and racing distinct-preview test passed (`pytest` 46/46). |
| M2.2 Lifecycle | Verified (`37a1bf4`) | CI run `51033797185` passed (54s); Alembic `0004_order_lifecycle` round-trip, `PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED`, due-time gating, cancellation matrix, `/api/orders/{id}/events`, `/api/orders/{id}/cancel`, worker lifespan loop, and concurrent worker/cancel race tests passed (`pytest` 50/50). |
| M2.3 MCP server | Verified (`6498e6c`) | CI run `51035099934` passed all 4 jobs (`backend` 18s, `frontend` 8s, `deployment-smoke` 42s, `secret-scan` 6s); Streamable HTTP `/mcp` (`mcp 2.4.0`), all 8 contract tools, Bearer `ContextVar` owner isolation, `CANCEL_NOT_ALLOWED` mapping, and 3 integration tests passed (`ruff` 0, `mypy` 0 across 31 files, `pytest` 53/53). |
| M2 Milestone (Engineering) | Engineering verified | M2.1 (`446f270`, CI `51008014902`), M2.2 (`37a1bf4`, CI `51033797185`), and M2.3 (`6498e6c`, CI `51035099934`) all verified in GitHub Actions with PostgreSQL container smoke. |
| M2.4 Remote verification | Verified (`85a16ba`) | Official MCP SDK verified the eight tools, two-profile isolation, unsafe dish rejection, high-value gate, and immediate `cancel_order` `CANCELLED` response (`version=2`, `can_cancel=False`, `last_event=CANCELLED`) on Render `85a16ba` (`dep-dclbp3btqb8s7391vge0`). See [M2.4 live proof](M2_LIVE_PROOF.md). |
| M2 Gate (Interview) | Pending human rehearsal | Technical drills covered in tests (race two distinct previews; worker vs cancel race; unsafe MCP `add_to_cart`; high-value gate). Owner live walkthrough/rehearsal pending per production plan Section 1. |
| M3.1 Model selection | Verified (`42c3a21`) | CI run `51084100885` passed 4/4 jobs; selected primary `nvidia/nemotron-3.5-lightning-30b-a3b` (7/8, 0 err, 4.27s mean, 5.45s p95) and fallback `gemini-3.5-flash-lite` (6/8, 0 err, 4.37s mean, 7.98s p95). See [M3_MODEL_SELECTION.md](M3_MODEL_SELECTION.md). |
| M3.2 Orchestration | Verified (`449a6c3`) | CI run `51108889275` passed 4/4 jobs; Alembic `0005_agent_sessions`, `StreamableHTTPMCPClient`, state-gated tool allowlist, loop/cap guards, failover, `/api/agent/sessions*`, and 7 integration tests passed. |
| M3.3 Consent | Verified (`b0dd32f`) | CI run `51117226891` passed 4/4 jobs; deterministic consent classifier, bare-yes/edit-with-yes/same-turn/mismatch/stale blocks, two-step > ₹2,000 gate, `POST /api/agent/sessions/{id}/approve`, and 5 integration tests passed. |
| M3.4 Evaluation runner | Verified (local checks + live pilot) | Deterministic 8-key graders (`evals/graders/grade.py`), invalid-fixture test (`5/5` violations caught), `backend/scripts/run_evals.py`, live pilot across intents `1–8` with 8 fresh isolated users + real `/mcp`, first failure journal in [M3_EVAL_BASELINE.md](M3_EVAL_BASELINE.md). |
| M3 Milestone (Engineering) | Engineering verified | M3.1 (`42c3a21`), M3.2 (`449a6c3`), M3.3 (`b0dd32f`), and M3.4 verified. |
| M3 Gate (Interview) | Pending human rehearsal | Owner live walkthrough/rehearsal pending per production plan Section 1. |
| M4.1 UX | Verified (local build + bundle scan) | Responsive React/TS auth (signup/login + disposable demo token), profile editor with `expected_version`, filterable discovery/menu with policy badges, persistent cart drawer with swap & optimistic locking, quote modal, order history, and failure states. Built cleanly (`tsc -b && vite build`, 188.76 kB JS / 58.28 kB gzipped), bundle secret scan clean. |
| M4.2 Streaming & consent UX | Verified (local unit + backend SSE tests) | Owner-scoped `GET /api/orders/{id}/stream` with `after_seq` dedupe and terminal close; `fetch` ReadableStream client (Bearer header only, never URL query); `mergeOrderEvents` + `reconcileOrderSnapshot` deduplication and version protection; inline Genie consent button bound to `confirmation_id` + `cart_version` + `profile_version` and two-step > ₹2,000 gate. `frontend/tests/events.test.mjs` (4/4) and backend SSE test passed. Incognito live walkthrough scheduled after deploy. |
| M4.3 Optional work | Partially implemented | Hinglish quick prompts and past-order reorder with current-policy re-check included. Voice, group orders, and weather explicitly deferred per production plan. |
| M4 Milestone (Engineering) | Local verified / CI pending | Pending push + GitHub Actions CI + live incognito smoke after deploy. |
| M4 Gate (Interview) | Pending human rehearsal | Coding drills covered in `frontend/tests/events.test.mjs` (duplicated event replay; stale snapshot/confirmation protection). Owner live walkthrough pending. |
| M5 | Pending | Next: M5.1 resilience/backup drill, M5.2 full 40-case eval suite, M5.3 docs/history scan, M5.4 release smoke & clean 120s cold-start probe. |
