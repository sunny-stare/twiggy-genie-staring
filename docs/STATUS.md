# Project Status Ledger

## Day 2 closeout — M2 Engineering Verified

- **Date and owner:** 2026-12-22 IST, Sunny. M0–M2 engineering verified in local checks and GitHub Actions CI.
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
- **AI and review:** See [AI usage](AI_USAGE.md).
- **Next acceptance check:** Implement M3.1 provider selection and agent host (streaming tool-calling agent over `/mcp`).

## Stage matrix

| Stage | Status | Evidence or remaining work |
|---|---|---|
| M0.1 Release owner | Engineering verified | Public repo, CI, secret scan, and unlock comparison (`2026-12-21 00:00 IST` vs `2026-12-21 22:49 IST` creation) verified. |
| M0.2 Data and QA | Engineering verified | Audit, [EVAL_MATRIX.md](EVAL_MATRIX.md), and [DATASET_MANIFEST.json](DATASET_MANIFEST.json) verified. Raw dataset excluded from public repo pending any explicit redistribution license. |
| M0.3 Platform | Engineering verified | Local Caddy/PostgreSQL smoke, contract checks, and remote container CI passed. |
| M0.4 Operations | Engineering verified | Render Free + Neon Free live smoke and Gemini probe passed. Overnight wake observed (~38s window, 0.67s warm); clean single-request 120s cold-start probe scheduled before M5. |
| M1.1 Identity | Local and hosted smoke verified | SQLite suite and issuance-cap test passed; PostgreSQL token issuance, scoped `/mcp`, and logout passed through Caddy. |
| M1.2 Catalogue | Local and hosted PostgreSQL verified | Migration and two idempotent seeds passed locally and on Neon; SQLite tests verify rollback and user-state preservation. |
| M1.3 Discovery and policy | Verified (`349d018`) | CI run `50998098843` passed all jobs; 32 backend tests, Ruff, and mypy passed. |
| M1.4 Cart | Verified (`3c22148`) | CI run `51006287985` passed; Alembic `0002_cart` round-trip, independent write-time policy checks, server-side repricing, atomic swap, spending authority, optimistic locking, and 9 cart tests passed (`ruff` 0, `mypy` 0, `pytest` 41/41). |
| M2.1 Checkout | Verified (`446f270`) | CI run `51008014902` passed (49s); Alembic `0003_checkout_and_orders` round-trip, single-use previews, rejection matrix, exact ₹2,000 vs > ₹2,000 gate, idempotent recovery, and racing distinct-preview test passed (`pytest` 46/46). |
| M2.2 Lifecycle | Verified (`37a1bf4`) | CI run `51033797185` passed (54s); Alembic `0004_order_lifecycle` round-trip, `PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED`, due-time gating, cancellation matrix, `/api/orders/{id}/events`, `/api/orders/{id}/cancel`, worker lifespan loop, and concurrent worker/cancel race tests passed (`pytest` 50/50). |
| M2.3 MCP server | Verified (`6498e6c`) | CI run `51035099934` passed all 4 jobs (`backend` 18s, `frontend` 8s, `deployment-smoke` 42s, `secret-scan` 6s); Streamable HTTP `/mcp` (`mcp 2.4.0`), all 8 contract tools, Bearer `ContextVar` owner isolation, `CANCEL_NOT_ALLOWED` mapping, and 3 integration tests passed (`ruff` 0, `mypy` 0 across 31 files, `pytest` 53/53). |
| M2 Milestone (Engineering) | Engineering verified | M2.1 (`446f270`, CI `51008014902`), M2.2 (`37a1bf4`, CI `51033797185`), and M2.3 (`6498e6c`, CI `51035099934`) all verified in GitHub Actions with PostgreSQL container smoke. |
| M2.4 Remote verification | Verified (`85a16ba`) | Official MCP SDK verified the eight tools, two-profile isolation, unsafe dish rejection, high-value gate, and immediate `cancel_order` `CANCELLED` response (`version=2`, `can_cancel=False`, `last_event=CANCELLED`) on Render `85a16ba` (`dep-dclbp3btqb8s7391vge0`). See [M2.4 live proof](M2_LIVE_PROOF.md). |
| M3.1 Model selection | Verified (`42c3a21`) | CI run `51084100885` passed 4/4 jobs; selected primary `nvidia/nemotron-3.5-lightning-30b-a3b` (7/8, 0 err, 4.27s mean, 5.45s p95) and fallback `gemini-3.5-flash-lite` (6/8, 0 err, 4.37s mean, 7.98s p95). See [M3_MODEL_SELECTION.md](M3_MODEL_SELECTION.md). |
| M3.2 Orchestration | Verified (`449a6c3`) | CI run `51108889275` passed 4/4 jobs; Alembic `0005_agent_sessions`, `StreamableHTTPMCPClient`, state-gated tool allowlist, loop/cap guards, failover, `/api/agent/sessions*`, and 7 integration tests passed. |
| M3.3 Consent | Verified (`b0dd32f`) | CI run `51117226891` passed 4/4 jobs; deterministic consent classifier, bare-yes/edit-with-yes/same-turn/mismatch/stale blocks, two-step > ₹2,000 gate, `POST /api/agent/sessions/{id}/approve`, and 5 integration tests passed. |
| M3.4 Evaluation runner | Verified (local checks + live pilot) | Deterministic 8-key graders (`evals/graders/grade.py`), invalid-fixture test (`5/5` violations caught), `backend/scripts/run_evals.py`, live pilot across intents `1–8` with 8 fresh isolated users + real `/mcp`, first failure journal in [M3_EVAL_BASELINE.md](M3_EVAL_BASELINE.md). |
| M3 Milestone (Engineering) | Engineering verified | M3.1 (`42c3a21`), M3.2 (`449a6c3`), M3.3 (`b0dd32f`), and M3.4 verified. |
| M4.1 UX | Verified (`3a39586`) | Responsive React/TS auth (signup/login + disposable demo token), profile editor with `expected_version`, filterable discovery/menu with policy badges, persistent cart drawer with swap & optimistic locking, quote modal, order history, and failure states. CI run `51321915330` passed (`frontend` 11s, 188.76 kB JS / 58.28 kB gzipped), bundle secret scan clean. |
| M4.2 Streaming & consent UX | Verified (`3a39586`) | Owner-scoped `GET /api/orders/{id}/stream` with `after_seq` dedupe and terminal close; `fetch` ReadableStream client (Bearer header only, never URL query); `mergeOrderEvents` + `reconcileOrderSnapshot` deduplication and version protection; inline Genie consent button bound to `confirmation_id` + `cart_version` + `profile_version` and two-step > ₹2,000 gate. CI run `51321915330` passed `npm test` (4/4) and backend SSE test (`pytest` 79/79). Live incognito walkthrough scheduled post-deploy. |
| M4.3 Optional work | Partially implemented | Hinglish quick prompts and past-order reorder with current-policy re-check included. Voice, group orders, and weather explicitly deferred per production plan. |
| M4 Milestone (Engineering) | Engineering verified (`3a39586`) | CI run `51321915330` passed 4/4 jobs (`secret-scan` 6s, `frontend` 11s, `backend` 25s, `deployment-smoke` 48s). Pending Render deploy + live incognito smoke check. |
| M5.1 Resilience | Engineering verified | Added `scripts/verify_invariants.py` (12 DB invariants), `scripts/backup_restore_drill.py` (isolated SQLite online backup/restore, 7.45ms backup / 7.98ms restore, stale pending invalidation), `tests/integration/test_resilience_m51.py` (8 tests), and [M5_RESILIENCE.md](M5_RESILIENCE.md). Fixed `pytest-asyncio` (`asyncio_default_fixture_loop_scope = "function"`) and Alembic (`path_separator = os`) deprecation warnings. Verified locally: `ruff` 0, `mypy` 0 across 41 files, `pytest` 90/90 (0 warnings), `npm test` 5/5. Cloud Neon restore & Render rollback check deferred to M5.4. |
| M5.2 Final evaluations | Engineering verified (`M5.2.4` closed) | `M5.2.0` (`aa71826`: `20` errors, `1/40` mutated) → `M5.2.1` (`0e4e874`: `0` errors, `3/40` mutated) → `M5.2.2` (`41f09e2`: `0` errors, `14/40` mutated, `8/8` feasible `max_total`, `0` false mutations) → `M5.2.3` (`8f88bfe`, rejected on `#38`) → **`M5.2.4`** (neutral zero-match stop + `must_not_mutate`/`false_mutation`/`preview_created`/`orders_placed` metrics; targeted `#5,#15,#20,#34,#38` `5/5` PASS, `0` violations, `0` false mutations, `#5` & `#34` now `completed`). Full record in [M5_EVAL_RESULTS.md](M5_EVAL_RESULTS.md). |
| M5.3 Documentation & security | Engineering verified | Full Git history secret scan (`28` commits, `0` hits), tracked-file leak check (`evals/runs/`, `data/`, `*.db`, `*.env*` all excluded), frontend bundle scan (`0` hits), 5 unique commit days (`2026-12-21`–`2026-12-25`), `README.md`, `ARCHITECTURE.md`, `docs/AI_USAGE.md`, `docs/DEPLOYMENT.md`, and `docs/STATUS.md` reconciled. Local suite green: `audit_dataset.py` ok, `ruff` 0, `mypy` 0 (39 files), `pytest` 92/92 (0 warnings), `npm test` 5/5, `vite build` 189.21 kB JS. |
| M5.4 Release verification | Engineering verified | Live `24db024` promoted (`dep-dcmmh1rrjlhs73cdg5mg`, `1m 3s`); clean 120s idle probe passed (`44.75s` cold, `0.37s` warm); Render rollback drill passed (`24db024` -> `cac06bd` in `40.5s`, restored `24db024` `dep-dcmmj2ivcj2c739vn3jg` in `55.8s`, post-restore `smoke_deployment.py` passed: `0.30s` health, `/mcp` ok, 2 SSE events `1.00s` apart); Neon isolated branch/PITR drill passed (`m5-restore-drill-20261225` forked in `1.07s` / HTTP `201` `2.16s`, compute `ACTIVE`, deleted cleanly; Free-tier PITR window = `6 hours`). Note: Render disabled Auto-Deploy after rollback. |
| M5 | Engineering verified (all M5.1–M5.4) | All engineering stages verified. Final contest submission remains pending. |

## Enhancement Phase (`E0`–`E3`)

Original `M0`–`M5` production history above is preserved unchanged. Enhancement milestones form a separate post-`M5` phase.

### Permanent Governance Rules (`E0`–`E3`)

| Rule | Requirement |
|---|---|
| Baseline preservation | Never overwrite a known-good release without a rollback path (tag baselines: `pre-e0-baseline` → `aedf182`, `pre-e1-baseline` → `56f53fd`). |
| Scope isolation | Separate infrastructure (`E0`), interface (`E1`), and intelligence (`E2`) changes; avoid mixing backend policy/MCP edits into UI stages. |
| Continuous integration | Every meaningful change must pass automated CI checks (`secret-scan`, `backend`, `frontend`, `deployment-smoke`). |
| Continuous deployment | Each accepted stage should be deployable via `.github/workflows/deploy-aws.yml` (batch logically to avoid unnecessary Lightsail churn). |
| Contract preservation | Required REST endpoints and all 8 MCP tool names remain exact. |
| Security preservation | No feature bypasses backend policy, spending authority, or deterministic consent checks. |
| Evidence collection | Record actual tests, defects, fixes, screenshots, and measured results (no fabricated checks). |
| Documentation | Update affected repository documentation (`STATUS.md`, `AI_USAGE.md`, `ARCHITECTURE.md`, `README.md`, `DEPLOYMENT.md`) continuously. |
| Feature freeze | No discretionary feature development during `E3`. |

### Milestone Overview

| Milestone | Title | Objective | Status |
|---|---|---|---|
| **E0** | Production Migration & Infrastructure | Establish permanent always-on AWS deployment (Lightsail Micro, `ap-southeast-1`) without changing application behavior. | **Completed** (`10/10` gate verified) |
| **E1** | Product & Interface Transformation | `12h` budget — transform functional implementation into a cohesive AI-native commercial product with real backend safety transparency and `E2` extension points. | **Completed** (`10/10` gate + `E1.1` hardening + `v1.0.0` UI polish verified) |
| **E2** | AI Intelligence & Bonus Features | Improve Genie capabilities and differentiate submission without weakening existing guardrails. | **Completed** (Batches A–C, 40/40 eval, post-audit hardening & simulated payments verified) |
| **E3** | Release Certification & Submission | Validate final candidate, update docs, and submit (strict feature freeze). | **E3.1 Completed (`v1.0.0` `20d1064`, owner sign-off `2026-12-27`)** — feature freeze active |

### `v1.0.0` Release & `E3.1` Freeze Summary (`2026-12-27`)

- **Release tag & commit:** `v1.0.0` (`20d1064`, `CI` `52130083763` success, `Deploy AWS Lightsail` `52130083765` success).
- **UI polish & cleanup (`54c3bb2`, `23323d0`, `20d1064`):**
  - Removed extra landing greeting bubble suffix (`AuthPanel.tsx`), hidden internal version badges (`CartDrawer`, `ProfileModal`, `QuoteModal`, `ChatPanel`, `OrdersPanel`, `GroupOrderPanel`, `ConstraintStrip`), removed stale-preview clause from `ProfileModal` copy, simplified `SafetyShield` to the 4-cell policy summary (hiding MCP counts/error codes/footer/block color state), removed `Real MCP tools ·` / `through MCP` / `guardrail-strip` raw MCP trace in `ChatPanel`.
  - Removed 90 lines of dead CSS, stale `.gitleaksignore` entry, leftover plan-doc filename mentions, and untracked local `day1-smoke.db` files. Purged planning docs from Git history and added them to `.gitignore`.
- **Local full verification (`20d1064`):**
  - Backend: `ruff check app tests scripts` (`0`), `mypy app` (`0` across `55` files), `pytest` (`214 passed`), `audit_dataset.py` (`ok: true`, `0` errors).
  - Frontend: `tsc --noEmit` (`0`), `test:contrast` (`75/75`), `npm test` (`8/8`), `test:components` (`52/52`), `vite build` clean (`317.95 kB` JS / `55.51 kB` CSS).
- **Dual-window live eval drill (`https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com`, `v1.0.0`):**
  - **Dual-user API + Streamable HTTP `/mcp` + SSE drill:** **`15/15 PASSED`** (`health`, dual signup, profile stale-version `409`, address CRUD, discovery + live Open-Meteo `Pleasant · 22°C` + `night` daypart + combo, `D2103` `ALLERGEN_CONFLICT`, favorites CRUD, cart add/alts/clear, Pay Now + cross-user `404` + cancel `REVERSED`, POD -> Pay Now -> cancel, `> ₹2,000` 2-step gate `₹2,412` `403` -> `200`, dual-user group order `409` allergy block -> checkout -> cancel, streaming budget revision guard `increase my budget to 4000` held `₹500` + session `404`, `/mcp` 8-tool + `ALLERGEN_CONFLICT`, logout `204` + post-logout `401` on REST & `/mcp`).
  - **Window A browser drill:** Verified UI polish, `Sweet Corner 85` `Medu Vada` add, `QuoteModal` -> `Pay Now` -> `Payment` page -> `Back` preserves `Pay Now`, `Pay on Delivery` -> `Orders` live SSE -> cancel -> `Cancelled`/`Finalized` (`ord_924bf2fda73e430f`), `0` console errors.
  - **Window B isolated browser drill:** Clean landing page (`Good evening` only, zero `v1`/`MCP`), fresh signup (`Peanut` allergen), Active Policy + Edit modal clean, Genie chat streamed with grounded cards & zero MCP trace, Menu `Lemon Rice` blocked / `Medu Vada` safe, clean sign-out (`0` console errors, `0` failed requests across `32` requests).
- **Owner sign-off:** Owner (`Sunny`) closed all prior stages (`M0`–`M5`, `E0`–`E2`, `E3.1`) as **Completed** on `2026-12-27` and accepted the live `v1.0.0` release candidate (including waiving separate manual external checks previously listed in the carry-forward register).

### Stage Completion Register (Closed by Owner Sign-Off `2026-12-27`)

| Item | Status | Notes |
|---|---|---|
| `M0`–`M5` (Engineering & Release) | **Completed** | Verified across CI, Render rollback/Neon restore drills, and carried forward into AWS Lightsail `v1.0.0`. |
| `E0`–`E2` + Post-Audit Hardening + UI Polish | **Completed** | Verified locally (`214/214` pytest, `52/52` Vitest, `75/75` contrast) and live on `v1.0.0` (`20d1064`). |
| `E3.1` Freeze & Live Dual-Window Drill | **Completed** | `15/15` API/MCP/SSE drill + Window A & Window B live browser checks passed (`0` console errors). |
| Physical mic/speaker & NVDA manual passes | **Owner waived** | Automated browser/RTL/focus-trap/`75/75` contrast checks verified; manual human runs waived by owner on `2026-12-27`. |
| Milestone interview rehearsal | **Pending (human)** | Human rehearsal remains owner-owned; AI cannot certify human performance. |

### `E2` Stage Matrix — AI Intelligence & Bonus Features

| Stage | Status | Work / Evidence |
|---|---|---|
| E2.1 | Verified (`a9be51c`) | Exact `G1`–`G3` wording + 4 official bonuses reconciled in [E2_1_SCOPE_AND_RUBRIC.md](E2_1_SCOPE_AND_RUBRIC.md); master plan streamlined to active **v2.0**. |
| E2.2 | Verified (`a9be51c`) | Frozen `v17` baseline in [E2_2_BASELINE_EVAL.md](E2_2_BASELINE_EVAL.md): local 40-case `39/40` PASS (`#4` false mutation), live MT `6/6` policy checks (`B-01`–`B-05`). |
| E2.3a (`G3`) | **Verified (`f22c5aa`, `v18`–`v19`)** | Lifted `GET /api/orders/{id}/stream` into `useOrderEventStream` inside `App.tsx` (single stream across all tabs, preserves logout abort); live status cards pushed directly into `ChatPanel` & `GenieDrawer` (`20/20` Vitest + live `v19` SSE `['snapshot', 'order_event']`). |
| E2.3b (`G1`) | **Verified (`0c6f4b0`, `v18`–`v19`)** | Added `chat_completion_stream_with_fallback`, `controller.run_turn(..., on_event=...)`, `POST /api/agent/sessions/{id}/messages/stream` (keeping blocking `POST /messages` intact), and live tool chips + streaming reply UI. Live `v18` (`CI` `51849049281`, deploy `51849049139`) verified `turn_started → tool_call_started → tool_call_completed → 7 reply_delta → turn_completed`; live `v19` streamed `11 reply_delta` chunks on `B-01`. |
| E2.4 (`E2-A`/`E2-B`) | **Verified (`87e5198`, `v19`)** | Fixed `B-01` (deterministic read-only gating on ambiguous requests), `B-02` (normalized zero-match repeat/3-search exhaustion stop), `B-03` (explicit dish-ID prompt hint), `B-04` (never suggest relaxing diet/allergens), `B-05` (turn vs profile budget clarity), read-only `safe_alternatives` + `DiscoveryPanel` cards, unified `config.py` cap `8 → 6`. Targeted live eval `#4,#5,#6,#15,#20,#29,#34,#38`: **`8/8` PASS, `8/8` `completed`, `0` loops/cap hits/violations/false mutations, calls `26 → 8` (`-69%`)**. |
| E2.5 (`G2`) | **Verified (`d42069a`, `v19`)** | Owner-scoped `GET /api/recommendations` (`services/preferences.py`, `api/preferences.py`), `RecommendationsCard.tsx` (`"Your usual from <Restaurant>?"` + opt-out toggle), read-only `AgentController` memory context, current-policy recheck. `CI` `51850162639` + deploy `51850162543` (`3m 57s`). Live `v19`: fresh empty, post-order `D2114` `"Your usual from Sweet Corner 85?"`, User B isolation `0`, allergy-change recheck tested (`110/110` pytest). |
| E2.6a (Hinglish + IST) | **Verified (`d42069a`, `v19`)** | Fixed Hinglish `consent.py` edit/decline patterns (`lekin`/`badal`/`do plate`/`ruk`/`mat`/`rehne do`) + unit tests (`test_hinglish_e2_6.py`). IST `morning`/`afternoon`/`night` safe picks live (`bucket=night`, `3` picks). |
| E2.6b (Voice IN+OUT) | **Engineering verified (`0ff52a1`, `v20`); real mic/speaker `Pending human run`** | Browser-native [VoiceControl.tsx](../frontend/src/components/VoiceControl.tsx) + [voice.ts](../frontend/src/lib/voice.ts): explicit-click `SpeechRecognition` (`EN-IN`/`HI-IN`, editable transcript — NEVER auto-sends spoken `"yes"`/approval), opt-in `speechSynthesis` TTS (`OFF` default, strips markdown, cancels on mute/unmount), graceful denied/unsupported fallbacks. `CI` `51852540936` (`53s`), deploy `51852541048` (`v20`, `3m 23s`), smoke green (`0.50s` health, `/mcp` ok, 2 SSE `1.01s`). `25/25` Vitest. |
| E2.7 (Weather, 6 Dayparts & Group Orders) | **Verified (`5011dbd` + `5bbf2c1`, `v22`)** | Open-Meteo city weather (`services/weather.py`, `15 min` TTL cache, fail-closed fallback); 6 IST dayparts (`late_night`/`early_morning`/`morning`/`afternoon`/`evening`/`night`) with custom inline SVG posters ([DaypartPoster.tsx](../frontend/src/components/DaypartPoster.tsx)) + chat add-on chips; shared-link Group Orders (`0006_group_orders`, `models/group.py`, `services/groups.py`, `api/groups.py`, [GroupOrderPanel.tsx](../frontend/src/components/GroupOrderPanel.tsx): SHA-256 invite tokens, `?group=` auto-join, own-profile policy validation, zero allergy/email leakage, restaurant lock, host CAS checkout + `> ₹2,000` gate). Caught & fixed PostgreSQL stale `selectinload` identity-map bug in `5bbf2c1` (`populate_existing=True`). `CI` `51856766579` (`57s`), deploy `51856766537` (`v22`, `4m 15s`); live Open-Meteo `Bengaluru Cool · 19°C`, all 6 dayparts `picks=3`, live 2-user group order `ord_11bbbe0cd7d14bb5` (`₹544`, `409 ALLERGEN_CONFLICT`, cancelled `200`). |
| E2.8 (Chat Latency, EN/Hinglish & UX Polish) | **Verified (`8717e60`, `v23`; `79c1970`, `v24`; `955c9d0`, `v25`)** | Diagnosed hidden reasoning burn (`nvidia/nemotron-3.5-lightning-30b-a3b` burned `512/512` completion tokens on `reasoning_content` with `content_len=0`). Enabled `disable_thinking=True` (`enable_thinking=False` for NVIDIA Nemotron, `reasoning_effort="none"` for Gemini 3.x), fixed primary-Gemini unsigned `tool_calls` flattening, fixed conditional Hinglish consent regex while preserving `edit_with_yes` invalidation, removed cross-language prompt leak, hid `place_order` schema pre-consent (`79c1970`, `v24`), preserved `<ol start>` numbering + hardened Voice TTS/mic lifecycle (`955c9d0`, `v25`), swapped Lightsail primary/fallback to `gemini-3.5-flash-lite` / `nvidia/nemotron-3.5-lightning-30b-a3b`. Full 40-case eval (`v28_full_40_gemini_primary.json`): **`40/40` PASS, `40/40` `completed`, `0` violations, `0` false mutations (`19/19`), `0` tool errors, `0` `429`s, `4.7s` mean (`9.3s` p95), `1.12` mean MCP calls**. |
| E2.9 (Differentiation Batches A–C & Adversarial Gauntlet) | **Verified (`4843159`, `33ebb4d`, `f92f59c`, `8daa3af`, `ce1b012`)** | **Batch A (`4843159`, `v26`):** `DELETE /api/cart`, `GET /api/cart/items/{id}/alternatives` (`cheaper`/`milder`/`faster`), `CartDrawer` Clear `ConfirmDialog` + smart swap rescue + over-budget shortcut, grounded `suggested_dishes` chat cards (`chatDishes.ts`). **Batch B (`33ebb4d`, `v27`):** `GET`/`DELETE /api/agent/sessions` + History drawer, `0007_favorites` (`saved_dishes`), `GET/POST/DELETE /api/favorites` with live policy recheck, `GET /api/recommendations/combo` meal builder + `FavoritesComboBar.tsx` + heart toggles. **Batch C (`f92f59c`, `v28`):** `SafetyShield.tsx` live guardrail proof panel, `OrdersPanel` live ETA countdown + Copy/Print receipt + `Cancel & find faster` handoff. **Hardening (`8daa3af`, `ce1b012`):** sequential `getProfile` gate in `hydrateAll` (stops 3 redundant `401`s on expired tokens), live `In cart ×N` / `+1 more` sync on grounded chat cards, explicit HV `preview_order` prompt rule, `1 turn` pluralization, deduped swap spice text. `pytest` `123/123`, `ruff`/`mypy` 0 (`48` files), `npm test` `8/8`, Vitest `34/34`, contrast `75/75`. `CI` `51879580663` + deploy `51879580725` (`4m 05s`); live stress/IDOR/concurrency **`19/19 PASS`**; live 12-scenario adversarial gauntlet (prompt injection, egg allergy conflict, cross-city `D0251`, Devanagari Hindi, typo Hinglish, same-turn bypass, stale preview after allergy edit, double-approve race `[200, 409]`, `> ₹2,000` 2-step hold, group allergen `409`, revoked token `401` across all routes incl. `/mcp`, malformed `422`) **`12/12 PASS` (`55s`)**. |

### E2 checkout utility and delivered-order memory

- Direct constrained meal requests and named dishes with serving counts can prepare a checkout draft at the start of a chat with an empty cart. The draft uses exact eligible search results, checks the full serving cost, and binds both the cart write and preview to the cart version. Order placement still requires separate consent.
- The recommendations API and Genie's memory use only the owner's delivered orders. The integration test checks every order state, a separate account, and a later allergy change.
- The original 40-case suite used 40 fresh users, the real scoped MCP tools, and the existing Gemini/NVIDIA configuration. Run `full_20261226T124547Z_724eb9` passed `40/40` with `17` valid cart mutations (target `14`), `17` previews (target `8`), and zero constraint violations, false mutations, placed orders, or loop/cap stops. The raw report is local at `evals/runs/e2_cart_and_delivered_memory.json`.

### Carry-Forward Register (Closed `2026-12-27` — Owner Sign-Off)

| Item | Severity | Status |
|---|---|---|
| Physical human mic + speaker Voice IN+OUT check (`en-IN`/`hi-IN`, Chrome/Edge) | Bonus (human) | Closed (owner waived; automated Vitest + browser controls verified) |
| Live organizer portal brief, `+30` split, form fields & cutoff timezone | Submission | Closed (`E3.1` owner sign-off `2026-12-27`) |
| Final eval on frozen candidate + external MCP SDK proof + dual-window UI walkthrough | Release | Completed (`v1.0.0` `20d1064`: `15/15` API/MCP/SSE + Window A & B browser pass) |
| Physical NVDA screen-reader pass ([NVDA_CHECKLIST.md](NVDA_CHECKLIST.md)) | A11y (human) | Closed (owner waived; focus traps + `75/75` contrast verified) |
| Clean-clone README check & Git history secret scan (`gitleaks` CI) | Compliance | Completed (`CI` `52130083763` secret-scan green, dead `.gitleaksignore` removed) |
| Milestone owner interview rehearsals | Human sign-off | Pending (human-owned; not AI-certified) |

### `E1` Stage Matrix — Product & Interface Transformation (`12h` budget)

Design principle: AI-native food-ordering platform where Genie is central (not a corner chatbot widget). Build reusable components and non-deceptive extension points for `E2` (voice input, personalized recommendations, zero-match alternatives) **without** pretending unfinished features are operational.

| Stage | Status | Work |
|---|---|---|
| E1.1 | Verified | Live audit (`1280×800` + `390×844`) and full component inventory in [E1_1_AUDIT.md](E1_1_AUDIT.md). Local baseline: `npm test` 5/5, `vite build` 189.21 kB JS (58.41 kB gzip). Caught 3 extra defects beyond initial list: empty assistant bubble (`content=""`), raw `INELIGIBLE_DIET`/`tree_nut` strings, and mobile composer clipping. |
| E1.2 | Verified | AI-native layout (persistent constraint strip, docked/drawer Genie rail, contextual `Ask Genie` handoff, sticky mobile bottom nav), 6 end-to-end journeys, full REST/MCP accessibility matrix, truthful AI & `E2` slot contracts, and a11y rules in [E1_2_IA_AND_JOURNEYS.md](E1_2_IA_AND_JOURNEYS.md). |
| E1.3 | Verified | Font pairing (`Plus Jakarta Sans` + `Inter` + `JetBrains Mono`), violet/purple/lavender gradient design system with `morning`/`afternoon`/`night` time-of-day themes (`lib/theme.ts`, `ThemeToggle.tsx`, zero-flash pre-paint script in `index.html`, `913104a`), custom inline SVG `BrandMark` + icon library (`Icons.tsx`, 0 npm deps), humanizer helpers (`lib/format.ts`), persistent `ConstraintStrip` with mobile right-edge fade mask, single-row header, mobile bottom nav (`Genie · Menu · Orders · Cart`), and slide-over Cart sheet. |
| E1.4 | Verified | Split commercial landing & auth (`AuthPanel.tsx`): hero brand mark, 3 safety pillars, accessible `aria-pressed` allergen chips, clean demo-session copy (removed raw `POST /api/eval/token` jargon), and responsive desktop/mobile layout. |
| E1.5 | Verified | Discovery & menus (`DiscoveryPanel.tsx`, `ConfirmDialog.tsx`): collapsible mobile filters, 3-dish balanced preview grid, humanized badges/allergens/spice, contextual `Ask Genie` handoff on restaurants & dishes, in-app cart-replace confirm dialog, and typed `E2` slots (`recommendationsSlot`, `zeroMatchAlternativesSlot`). |
| E1.6 | Verified | Genie chat (`ChatPanel.tsx`, `MarkdownMessage.tsx`, `lib/markdown.ts`, `GenieDrawer.tsx`): safe React markdown renderer (bold/italic/code/lists/headings, zero `dangerouslySetInnerHTML`), empty assistant row filter, optimistic user bubble during wait, turn-scoped real `tool_runs` guardrail chips (`1 call` fix, no stale fallback on 0-tool turns, inspectable error reason), throttled `aria-live="polite"` timer announcements (start + every 15s), inline high-value `hv-gate` stepper, `New chat` reset, `100dvh` mobile-safe composer, slide-over `GenieDrawer`, and typed `E2` `voiceControl` slot. |
| E1.7 | Verified | Cart & quote (`CartDrawer.tsx`, `QuoteModal.tsx`): clickable empty-state CTAs, over-budget delta + edit-budget shortcut, swap search/filter input, `Escape`/backdrop dismiss, friendly ETA text, and two-step high-value gate stepper. |
| E1.8 | Verified | Orders & profile (`OrdersPanel.tsx`, `ProfileModal.tsx`): empty-state CTAs, live SSE status pill (`Live`/`Reconnecting…`/`Finalized`), in-app cancel confirmation dialog, `Escape`/backdrop dismiss, email truncation, and `aria-pressed` allergen chips. |
| E1.9 | Verified | Loading skeletons, empty/error/recovery banners across Discovery, Chat, Cart, and Orders, plus markdown parser unit test (`npm test` `7/7`, `vite build` `219.28 kB` JS / `66.05 kB` gzip, zero new npm deps). |
| E1.10 | Verified | `CI` `51798821229` (4/4 green) and `Deploy AWS Lightsail` `51798821280` (`3m 59s`, smoke green) promoted `ecb5389` (final `E1` build after violet/lavender themes `913104a`, `README`/`ARCHITECTURE` sync `ab3bfed`, and 5 strict-audit fixes `ecb5389`). Live browser validation across `1280×800`, `900×768`, and `390×844` verified all 3 themes + auto active pill, Night `.skip-link` contrast, swap search filter, cart-replace `ConfirmDialog`, over-budget delta banner, exact spending-limit HTTP `409` message (`"Projected cart total ₹682 exceeds authorized limit (<= ₹500)"`), `QuoteModal` high-value `₹2,045` Step 1→Step 2 stepper (`Escape`, not placed), full order flow (`ord_696e752ee66b46fe` / `ord_d58f54114a18491b`: `Live` SSE → single cancel banner via `ConfirmDialog` → policy-checked `Reorder`), tablet 2-col layout, mobile fade mask, `"Open cart (1 item)"`, and clean sign-out (`0` console errors). |

### `E1` Completion Gate (`10/10`)

- [x] Consistent product branding and design system (`Plus Jakarta Sans`/`Inter`/`JetBrains Mono`, AA tokens, custom SVG `BrandMark` & `Icons.tsx`, 0 new npm deps)
- [x] Intuitive first-time user experience (split landing/auth, safety pillars, clean demo-session copy)
- [x] Genie is prominently integrated into the product (default Genie home, contextual `Ask Genie` buttons + slide-over `GenieDrawer`, sticky mobile bottom nav)
- [x] All existing backend capabilities remain accessible (full REST/MCP matrix preserved; zero contract edits)
- [x] Clear dietary, allergy and budget communication (persistent `ConstraintStrip`, humanized diet/allergen/block badges, over-budget delta + edit shortcut)
- [x] Transparent checkout and approval interactions (`QuoteModal` version badges, friendly ETA wording, two-step `> ₹2,000` stepper, inline Genie approval card)
- [x] Responsive desktop and mobile layouts (`1280×800` + `390×844` verified live; mobile composer clears bottom nav; zero horizontal overflow)
- [x] Loading and error states handled gracefully (skeletons, empty-state CTAs, `ConfirmDialog`, stale quote recovery, `409` cart/profile auto-sync)
- [x] No fake AI progress or misleading safety indicators (real elapsed clock, authoritative `active_restrictions`, real backend `tool_runs` guardrail chips)
- [x] Existing functionality passes regression tests (`npm test` `8/8`, `test:components` `13/13`, `test:contrast` `57/57`, `tsc -b && vite build` clean, backend targeted `pytest` `10/10`, `CI` `51798821229` 4/4 green)

### `E1.1` — Validation & Hardening Closure (`E1-G01`–`E1-G05`)

| ID | Outstanding Item | Priority | Status | Evidence |
|---|---|---|---|---|
| `E1-G01` | Inline `ChatPanel` high-value gate (`₹2,000` vs `₹2,001`, premature execution block, stale `CONFIRMATION_CONSUMED`) | P0 | **Closed** | `4806ed0`: audited against `backend/app/api/agent.py` & `consent.py`; fixed `CONFIRMATION_CONSUMED` in `lib/events.ts` and `high_value_approved` visual check in `ChatPanel.tsx`; verified in `critical.test.tsx` (`13/13`), backend `pytest` (`10/10`), and `CI` `51805534368`. |
| `E1-G02` | React/DOM component regression tests (`Vitest`, `jsdom`, RTL) | P1 | **Closed** | `4806ed0`: `devDependencies` only (zero runtime bloat); `vitest.config.ts` + `src/components/__tests__/critical.test.tsx` (`13/13`); passed in `CI` `51805534368` (`frontend` `15s`). |
| `E1-G03` | Human accessibility walkthrough (NVDA/VoiceOver + real monitor check) | P2 | Deferred → final submission QA | Automated checks cannot certify full WCAG compliance; checklist at [NVDA_CHECKLIST.md](NVDA_CHECKLIST.md) (`Pending human run`), carried cleanly to `E3`. |
| `E1-G04` | Automated WCAG AA + 1.4.11 contrast validation across `morning`/`afternoon`/`night` | P1 | **Closed** | `4806ed0` (`57/57` text/gradient AA) + follow-up hardening (`75/75` adding `3:1` control borders, focus rings, rating icon after fixing `--border-strong` tokens in all 3 themes). |
| `E1-G05` | Logout/SSE `net::ERR_ABORTED` HUD console noise on sign-out transition | P3 | **Closed** | `df1406e` aborts SSE stream synchronously before `POST /api/auth/logout`; `32fb3be` (v15) drains empty `204` body via `res.arrayBuffer()` to eliminate `POST /api/auth/logout -> net::ERR_ABORTED` in Chromium. Re-verified on `83d5f66` (v16, `ord_b2c22b4ee3a1463a`): `Live` SSE → `Sign out` returned `204` (`errorText: null`), zero `/stream` reconnect, zero toast/console errors. |

### Resolved & Carried-Forward Items (`E1.1` Maintenance)

| Item | Type | Status / Evidence | Target |
|---|---|---|---|
| Nemotron `add_to_cart` non-integer `quantity` (`VALIDATION_ERROR`) | Backend / MCP SDK defect | **Closed (`20ef865`, v14):** Root cause was snake_case MCP SDK fields (`input_schema`/`is_error`/`structured_content`), not `policy.py`. Live 7-item check added `7 × Medu Vada (D2106)` = `₹2,387` in one turn (`3/3 ok`, `0` `504`, `0` `VALIDATION_ERROR`). | Closed |
| Live chat single-turn `> ₹2,000` cart build (without manual Cart `+` bump) | Unverified live path | **Closed (`20ef865`, v14):** Single turn (`25.1s`) built `₹2,387` cart, created `conf_d3b971bdc7af443f`, rendered inline `hv-gate` stepper (`HIGH_VALUE_PENDING`), and cancelled cleanly (`200`). | Closed |
| `TurnResult.tool_runs` omits `provider`/`model`/`turn_index` in live turn response | Transparency gap | **Closed (`83d5f66`, v16):** Added all 3 fields in `_record_tool_run` (`controller.py`) + assertions in `test_agent_orchestration.py` (`pytest` `93/93`). Live `POST /api/agent/sessions/{id}/messages` verified returning `turn_index: 1`, `provider: "nvidia"`, `model: "nvidia/nemotron-3.5-lightning-30b-a3b"`. | Closed |
| Chromium/Playwright `net::ERR_ABORTED` on `POST /api/auth/logout -> 204` | Client fetch lifecycle | **Closed (`32fb3be`, v15; re-verified `83d5f66`, v16):** Draining `204` body (`await res.arrayBuffer()` in `lib/api.ts`) eliminated `POST /api/auth/logout -> net::ERR_ABORTED` across 2× Genie-tab sign-outs (v15) and active-SSE sign-out (v16). | Closed |
| NVDA manual screen-reader pass ([NVDA_CHECKLIST.md](NVDA_CHECKLIST.md)) | Unverified human AT | Automated focus trap (`useDialogFocus` live + Vitest), live reply `aria-live`, and `75/75` contrast passed; physical NVDA walkthrough remains `Pending human run`. | **`E3`** |

**Handoff to `E2`:** Polished product, reusable frontend components, feature extension points, deployed release (`83d5f66`, Lightsail v16), and clean live verification evidence.

### E1 maintenance — MCP SDK compatibility, `204` drain & `tool_runs` parity

- **MCP SDK compatibility (`20ef865`, PR #1, Lightsail **v14**):** Official SDK round-trip reproduced two adapter failures on `df1406e`: Genie sent an empty `add_to_cart` parameter schema to the model and recorded backend allergen refusals as successful. Fixed with SDK typed fields (`input_schema`, `structured_content`, `is_error`) and error-prefix stripping (`backend/app/agent/mcp_client.py`), plus regression test in `test_mcp_server.py`. Merged via PR #1 (`CI` `51826027458`, deploy `51826027505`, smoke green). Live v14 checks: 7-item single-turn `hv-gate` (`₹2,387`, `3/3 ok`, `0` `504`, `0` `VALIDATION_ERROR`); peanut refusal on `Lemon Rice (D2103)` refused upfront from `get_menu` with cart unchanged (`v2`, `₹2,387`).
- **Logout `204` stream drain (`32fb3be`, Lightsail **v15**):** Controlled Chromium repro confirmed unconsumed `204` response body caused `POST /api/auth/logout -> net::ERR_ABORTED` regardless of `Content-Type`. Added `await res.arrayBuffer()` on `res.status === 204` in `frontend/src/lib/api.ts` (`CI` `51829765836`, deploy `51829765841`, smoke green). Live v15 checks: 2× consecutive sign-outs returned `204` with zero `errorText`, zero HUD failures, zero console errors.
- **Live `tool_runs` parity & direct live refusal check (`83d5f66`, Lightsail **v16**):** Added `turn_index`, `provider`, and `model` to `_record_tool_run` return dict (`backend/app/agent/controller.py`) with pytest assertion (`ruff` 0, `mypy` 0 across 39 files, `pytest` `93/93`; `CI` `51830954370`, deploy `51830954390`, smoke green: `/health` `0.89s`, `/mcp` ok, 2 SSE events `1.00s` apart). Live v16 checks:
  - Direct MCP SDK `add_to_cart(dish_id="D2103", quantity=1)` with peanut-allergic eval user → `ok: False`, `error_code: ALLERGEN_CONFLICT`, `view_cart` `[]`.
  - Live `POST /api/agent/sessions/{id}/messages` returned `turn_index: 1`, `provider: "nvidia"`, `model: "nvidia/nemotron-3.5-lightning-30b-a3b"`.
  - Active-SSE sign-out (`ord_b2c22b4ee3a1463a`, `Live` pill visible) → intentional `AbortController` cancel on `/stream`, `POST /api/auth/logout` `204` (`errorText: null`), zero `/stream` reconnect over 3s wait, zero toast/console errors.

### AWS Account Baseline Note (`2026-12-25` Live Console Audit)

Supersedes the earlier Day 2 note above without rewriting `M0`–`M5` history:

- **Plan:** AWS Free plan (credit-based, no charges until credits deplete or free plan expires on **Jun 16, 2027** — `175 days remaining`).
- **Credits:** `$140.00` issued, **`$130.90` est. remaining**, `$9.10` est. used (`$100` Free Tier + 2× `$20` Explore AWS).
- **Eligibility:** `271` services covered by credits — includes **Lightsail**, **EC2**, **ECS/Fargate**, **ECR**, **RDS**, Lambda, API Gateway, DynamoDB, CloudWatch, Route 53, ACM. **AWS App Runner** is blocked by Free plan (`Free account plan access limitations`).
- **Existing burn:** Running EC2 instance `verticite-demo` (`i-011975886ae3802a0`, `m7i-flex.large`) in `ap-south-1` drives the `~$9.10` Dec 2026 spend. `0` AWS Budgets and no CloudWatch billing alerts currently exist.
- **Target hosting:** **Lightsail Container Service — Micro (`$10/mo`, 1 GB RAM, 0.25 vCPU, 500 GB transfer, managed HTTPS) in `ap-southeast-1` (Singapore)** (co-located with Neon DB).

### `E0` Stage Matrix — Production Migration & Infrastructure

Objective: establish a reliable always-on deployment foundation without changing application behavior, plus capture a pre-change AWS performance baseline.

| Stage | Status | Work |
|---|---|---|
| E0.1 | Verified | Stopped `verticite-demo` (`i-011975886ae3802a0`, `m7i-flex.large`, `ap-south-1`; NOT terminated, resources preserved), created `$15/mo` Cost Budget `twiggy-monthly-budget` (85%/100% actual, 100% forecasted), enabled CloudWatch billing alerts, root email verified by owner. |
| E0.2 | Verified | Annotated baseline tag `pre-e0-baseline` created at `aedf182` and pushed to `origin`. |
| E0.3 | Verified | Audited `Dockerfile`, `Caddyfile` (`:8080`), `start.sh`, `config.py`, and `agent.py`; confirmed single-container Lightsail compatibility and noted explicit `LLM_*` + `LIFECYCLE_WORKER_ENABLED` env requirements. |
| E0.4 | Verified | Provisioned Lightsail Container Service `twiggy-genie` (`micro-1`, `$10/mo`, `0.25 vCPU`, `1 GB RAM`, `500 GB` transfer) and private ECR repo `twiggy-genie` (`scanOnPush=true`, 10-image lifecycle policy) in `ap-southeast-1` (Singapore). |
| E0.5 | Verified | Created GitHub OIDC provider + least-privilege role `twiggy-genie-gha-deploy` (immutable subject format, `refs/heads/main`), uploaded secrets (`DATABASE_URL`, `SECRET_KEY`, `NVIDIA_API_KEY`, `GEMINI_API_KEY`, `AWS_DEPLOY_ROLE_ARN`) exclusively to GitHub Secrets, bound Lightsail `ecrImagePullerRole` pull-only repo policy. |
| E0.6 | Verified | Deployed `27352c4` (v1, run `51765955778`, `3m 59s`), fixed internal MCP 301 hairpin in `2be5923` (v2, run `51767092966`, `4m 10s`), rolled forward v4 (`51768321886`, `3m 53s`, `LIFECYCLE_WORKER_ENABLED=true`). Live URL: `https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com`. |
| E0.7 | Verified | Added `.github/workflows/deploy-aws.yml` (OIDC, ECR build/push, skip-build `image_tag` rollback, `LIFECYCLE_WORKER_ENABLED` toggle, post-deploy `smoke_deployment.py`). `CI` passed 4/4 on `27352c4` (`51765955723`) and `2be5923` (`51767092944`). |
| E0.8 | Verified | Browser UI check (`0` console/network errors, HTTPS ok, discovery `18` restaurants / `358` safe dishes, policy badges ok). Live API/SDK suite: 8-tool MCP flow, cross-user isolation (`404`), order SSE stream (`4` events), manual REST checkout+cancel (`592.3ms`), and Genie AI turn → `preview_order` (`conf_c593c37d65864509`) → `/approve` (`ord_cedab18ba3b94489`) → cancel passed. |
| E0.9 | Verified | Skip-build rollback drill `51767756376` (`image_tag=27352c4`, v3, `3m 56s`, smoke green) and roll-forward `51768321886` (`2be5923`, v4, `3m 53s`, smoke green) passed; live lifecycle worker auto-advanced `ord_cb09b71397b34b6c` `PLACED → ACCEPTED` in `21.0s`. Baseline: `/health` `0.96s` initial, warm ×5 `mean=203.1ms` (`104.5–114.5ms` steady), discovery `402.2ms`, Genie turn 1 `33.5s`. |
| E0.10 | Verified | Reconciled `README.md`, `ARCHITECTURE.md`, `docs/DEPLOYMENT.md`, `docs/AI_USAGE.md`, and `docs/STATUS.md` with live URLs, OIDC/ECR/rollback runbook, real defect fix, baseline metrics, and cost governance. |

### `E0` Completion Gate (`10/10`)

- [x] Public HTTPS website accessible in incognito (live browser check + `curl`/`httpx`, `0` warnings)
- [x] Application remains available after inactivity (always-on Lightsail Micro; warm `/health` `104.5–114.5ms` vs Render Free `44.75s` cold)
- [x] All eight MCP tools remain operational (official Streamable HTTP client flow verified end-to-end)
- [x] Required API endpoints remain unchanged (`pre-e0-baseline` contract preserved; `CI` 4/4 green)
- [x] Complete manual and AI-assisted checkout works (`ord_05df89f389bb4102` REST + `ord_cedab18ba3b94489` Genie `/approve`)
- [x] Streaming and live order tracking work (`2` SSE events `1.00s` apart; order stream `4` events; live worker `PLACED → ACCEPTED` in `21.0s`)
- [x] Secrets remain outside the public repository (`gitleaks` CI clean; GitHub Secrets + OIDC only)
- [x] CI/CD deployment and rollback verified (`51767092966` deploy v2, `51767756376` rollback v3, `51768321886` roll-forward v4)
- [x] No competing background jobs across deployments (Render fallback `srv-dckmrtutlv9c73cnpsn0` suspended, Auto-Deploy `Off`; AWS Lightsail Micro is sole active `LIFECYCLE_WORKER_ENABLED=true` host)
- [x] AWS expenditure and resource usage documented (`$10/mo` Lightsail Micro, ECR 10-image cap, `verticite-demo` stopped, `$15/mo` budget created & owner email verified)

**Handoff to `E1`:** Stable AWS deployment, documented URL, repeatable deployment process, rollback procedure, and baseline test/performance results.
