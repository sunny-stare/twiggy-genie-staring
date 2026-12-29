# Twiggy Genie

Twiggy Genie is a simulated food-ordering app for diners and external AI assistants. It lets reviewers browse six Indian cities, order through Genie or a regular cart, and follow simulated delivery. The browser agent and external clients use the same authenticated MCP tools.

[Live demo](https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com/) · [Health](https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com/health) · [Live build verification](https://github.com/sunny-stare/twiggy-genie-staring/actions/runs/52144552945) · [MIT License](LICENSE)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

## Screenshots

![Twiggy Genie landing and sign-in screen](docs/screenshots/01-landing.png)

| Menu discovery and live weather picks | Genie AI chat and verified cart |
|---|---|
| ![Menu discovery and live weather picks](docs/screenshots/02-menu-discovery.png) | ![Genie AI chat with verified safe menu cards and cart](docs/screenshots/03-genie-chat.png) |

| Version-locked quote approval | Live order tracking |
|---|---|
| ![Version-locked order quote approval modal](docs/screenshots/04-quote-approval.png) | ![Live order tracking timeline and cancel window](docs/screenshots/05-order-tracking.png) |

## Tech stack

| Layer | Versions |
|---|---|
| Frontend | React 18.3.1, TypeScript 5.9.3, Vite 6.4.6 |
| API and validation | FastAPI 0.168.4, Uvicorn 0.58.0, Pydantic 2.14.4, Pydantic Settings 2.16.4 |
| Data and MCP | SQLAlchemy 2.1.10, Psycopg 3.3.10, Alembic 1.20.1, MCP SDK 2.4.0 |
| Tests | pytest 9.2.0 and Vitest 3.2.7 |
| Runtime images | Python 3.11 and Node.js 22 in [Dockerfile](Dockerfile). PostgreSQL 16 in [Docker Compose](docker-compose.yml), SQLite for local review, and Caddy 2 in the container. |

Package versions come from [backend/uv.lock](backend/uv.lock) and [frontend/package-lock.json](frontend/package-lock.json).

## Setup

Install Git, Python 3.11 or later, uv, and Node.js 22 with npm. The default walkthrough below uses PowerShell and SQLite. It needs neither Docker nor the organizer dataset. Set a model key for open-ended Genie chat. Manual commerce and deterministic requests such as **Preview my cart** can be tried without one.

### 1. Clone, migrate, seed, and test the backend

```powershell
git clone https://github.com/sunny-stare/twiggy-genie-staring.git
cd twiggy-genie-staring
Copy-Item .env.example backend/.env
(Get-Content backend/.env) -replace '^DATABASE_URL=.*$', 'DATABASE_URL=sqlite:///./twiggy.db' -replace '^SERVING_CLOCK_ISO=.*$', 'SERVING_CLOCK_ISO=2026-12-27T19:00:00+05:30' | Set-Content -Encoding ascii backend/.env
cd backend
uv sync --locked --extra dev
uv run alembic upgrade head
uv run python -c "from pathlib import Path; from app.core.database import SessionLocal; from scripts.seed_catalogue import seed_from_dir; db = SessionLocal(); print(seed_from_dir(db, Path('../evals/sample_catalogue'))); db.close()"
uv run pytest -q
uv run ruff check .
uv run mypy app
uv run uvicorn app.main:app --reload --port 8000
```

The sample seed loads three Bengaluru restaurants and eight dishes. The fixed serving clock keeps the sample review repeatable. Clear `SERVING_CLOCK_ISO` to use the real IST clock. On Bash, copy with `cp .env.example backend/.env` and edit the two settings in `backend/.env` before running the same `uv` commands.

### 2. Test and start the frontend

In a second terminal at the clone root:

```powershell
cd frontend
npm ci
npm test
npm run test:components
npm run test:contrast
npm run build
npm run dev
```

Open [http://localhost:5173](http://localhost:5173/). The Vite proxy sends API calls to port 8000. Check [local health](http://localhost:5173/health) if the frontend starts and API requests fail.

In a clean release clone, the sample setup passed 209 backend tests with six dataset-dependent skips. With the full catalogue, all 215 passed. The frontend passed 60 tests, 75 contrast checks and the production build. The local proxy also passed signup, sign-in, evaluator, group host/member and simulated checkout checks.

### Full catalogue, PostgreSQL, and evaluations

- **Full catalogue.** Before seeding a fresh database, unpack the organizer’s Round 2 archive into `data/raw/twiggy_genie_v1/`. Run `uv run python -m scripts.seed_catalogue` from `backend/` in place of the sample seed. The original IDs, archive checksum, and counts are in the [dataset manifest](docs/DATASET_MANIFEST.json). Dataset-dependent tests skip when the archive is absent.
- **PostgreSQL.** From the clone root, run `docker compose up -d db` and retain the example PostgreSQL `DATABASE_URL` before running the backend steps. Compose starts the database service. The two app processes use the same commands above.
- **Live inference.** To use the example NVIDIA configuration, set `NVIDIA_API_KEY` in `backend/.env`. Add `GEMINI_API_KEY` for the configured fallbacks. Restart the backend after editing `.env`.
- **Eval runner.** In a dedicated PowerShell terminal in `backend/`, set the local test host below. Use `--suite scenarios` for the tracked scenarios or `--suite intents` with the organizer archive. The runner writes JSON under `evals/runs/`. Add `--no-draft` to measure model-only planning. It uses a temporary SQLite database and real inference.

```powershell
$env:MCP_ALLOWED_HOSTS = 'testserver'
uv run python -X utf8 scripts/run_evals.py --mode full --suite scenarios --env-file .env
```

If the eval runner reports `Invalid Host header: 'testserver'`, check that the override is set in the terminal running the eval. Keep it scoped to the eval terminal. If migrations try to reach PostgreSQL during the SQLite walkthrough, confirm that `DATABASE_URL` is set in `backend/.env` and that the current directory is `backend/`.

## Environment variables

Copy [`.env.example`](.env.example) to `backend/.env`. Defaults below are application defaults unless a row says otherwise. The example selects the deployed provider chain and a local PostgreSQL URL.

| Name | Purpose | Required | Default | Where to get it |
|---|---|---|---|---|
| `APP_ENV` | Runtime mode. Production requires an explicit opt-in for anonymous eval-token issuance. | For hosted production | `development` | Choose `production` for deployment. |
| `PRODUCTION_EVAL_TOKEN_ENABLED` | Allows `POST /api/eval/token` in production. The local route remains available. | For hosted evaluator access only | `false` | Set the Lightsail GitHub repository variable to `true` for the reviewer deployment. |
| `APP_HOST`, `APP_PORT` | Host setting reserved in config. Port also selects internal MCP loopback. | No | `0.0.0.0`, `8000` | Match the actual Uvicorn port. Set the bind address with Uvicorn flags. |
| `LOG_LEVEL` | Reserved setting. Uvicorn uses its own `--log-level` flag. | No | `INFO` | Pass the logging level to Uvicorn if needed. |
| `DATABASE_URL` | SQLAlchemy connection string. | Required by container | Local Compose PostgreSQL DSN | Compose credentials, a SQLite path, or your hosted database connection settings. |
| `SECRET_KEY` | Signs bearer sessions. | Required by container and production validation | Development-only string | Generate a fresh random value of at least 32 bytes for production. |
| `ACCESS_TOKEN_EXPIRE_MINUTES`, `EVAL_TOKEN_EXPIRE_MINUTES` | Signed-in and local evaluator session lifetimes. | No | `60`, `30` | Choose session lifetimes. |
| `EVAL_TOKEN_RATE_LIMIT_PER_MIN`, `LOGIN_RATE_LIMIT_PER_MIN`, `SIGNUP_RATE_LIMIT_PER_MIN` | Evaluator issuance, login and signup throttles. | No | `30`, `15`, `5` | Tune limits for the expected traffic. |
| `ALLOWED_ORIGINS` | Browser CORS origin list. | For custom origins | `http://localhost:5173,http://localhost:8000` | List the frontend origins. |
| `MCP_ALLOWED_HOSTS`, `RENDER_EXTERNAL_HOSTNAME` | MCP host allowlist and optional platform-provided hostname. | For public MCP hostname | Localhost and loopback names from template, empty | Use the deployed hostname and internal loopback host. Render can supply its hostname. |
| `DATASET_DIR` | Reserved setting. The seed CLI resolves the fixed repository-relative path. | No | `./data/raw/twiggy_genie_v1` | Put organizer data at the path described in Setup. |
| `MCP_PATH`, `MCP_INTERNAL_URL` | Advertised MCP path and internal client URL override. | No | `/mcp`, empty (loopback fallback) | Keep the fixed public path. The container startup supplies the internal URL. |
| `MCP_MAX_TOOL_CALLS_PER_TURN`, `MCP_RATE_LIMIT_PER_MIN`, `MCP_RATE_LIMIT_BURST_10S` | Agent tool budget and MCP traffic limits. | No | `12`, `120`, `40` | Tune for the app workload. The eval runner uses a six-call cap. |
| `LLM_PROVIDER`, `LLM_MODEL` | Primary provider and model ID. | For model-backed chat | Empty. Example selects NVIDIA Nemotron. | Choose an available model from NVIDIA, Gemini, or OpenRouter. |
| `LLM_FALLBACK_CHAIN`, `LLM_FALLBACK_PROVIDER`, `LLM_FALLBACK_MODEL` | Ordered `provider:model` list, or fallback pair if the chain is empty. | No | Empty. Example sets a Gemini chain and pair. | Use model IDs from your provider account. |
| `NVIDIA_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | Inference credentials. | One per enabled provider | Empty | Obtain privately from the provider. |
| `LLM_TIMEOUT_SECONDS`, `LLM_MAX_RETRIES`, `LLM_NVIDIA_RPM` | Inference timeout, retries, and NVIDIA pacing. | No | `20`, `0`, `0` (example pacing `30`) | Use the provider’s quota and latency budget. |
| `CHECKOUT_ITEM_TAX_BPS` | Added item tax, in basis points. | No | `0` | Set for the intended pricing policy. |
| `ENFORCE_SERVING_HOURS`, `CLOSING_SOON_MINUTES`, `SERVING_CLOCK_ISO` | Serving window enforcement, closing-soon marker, and test clock override. | No | `true`, `30`, empty | Use the real clock or pin an ISO timestamp locally. |
| `LIFECYCLE_WORKER_ENABLED`, `LIFECYCLE_WORKER_POLL_SECONDS` | Delivery simulator switch and poll interval. | No | `true`, `5` | Enable one worker for the deployed simulator. |
| `ORDER_ACCEPT_DELAY_SECONDS`, `ORDER_PREPARE_DELAY_SECONDS`, `ORDER_CANCEL_WINDOW_SECONDS`, `ORDER_DISPATCH_DELAY_SECONDS`, `ORDER_DELIVER_DELAY_SECONDS` | Simulated order transitions and post-acceptance cancellation window. | No | `15`, `120`, `120`, `45`, `60` | Change locally to exercise transitions. |
| `PORT`, `CADDY_TRUSTED_PROXIES` | Container proxy port and trusted upstream CIDRs. | No | `8080`, `127.0.0.1/32` | Supply as container variables for your ingress. |
| `SMOKE_EMAIL`, `SMOKE_PASSWORD` | Optional authenticated smoke test account. The smoke script reads the shell environment. | For authenticated production smoke | Empty | Create a disposable account and supply its credentials privately. |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Compose database bootstrap values. | Set by Compose | Local-only values in Compose | [docker-compose.yml](docker-compose.yml). |
| `AWS_REGION`, `ECR_REPOSITORY`, `LIGHTSAIL_SERVICE_NAME`, `LIGHTSAIL_PUBLIC_URL`, `AWS_DEPLOY_ROLE_ARN` | Release workflow configuration and OIDC role. | For AWS deployment only | GitHub repository configuration | Set the first four as repository variables and the role ARN as a secret. [Deployment runbook](docs/DEPLOYMENT.md) |

GitHub Actions provides job tokens and metadata. Vite provides `import.meta.env.DEV`. Reviewers do not need to configure either for local startup.

## Test logins and reviewer walkthrough

**There are no seeded user accounts or passwords.** The seed loads the catalogue. Use a different disposable address and a password you choose for each reviewer account.

| Role or access mode | How to enter | What it can do |
|---|---|---|
| Signed-in diner | Choose **Create account** locally or on the live app, then reuse your credentials under **Sign in**. Try Bengaluru, vegetarian, peanut excluded, ₹500. | Manage your cart, profile, addresses, chats, favorites, and simulated orders. |
| Group host and member | Create two ordinary diner accounts. Start a group in one session, then open the shared invite in the other. | The host configures and checks out the group. Members manage their own contributions and confirmation. These are group roles of ordinary accounts. |
| Evaluator | In the Vite development app, choose **Try instant demo session**. On the hosted app, call `POST /api/eval/token` with `diet`, `allergens`, `city`, and `budget`. | Gets a fresh isolated session without signup. The returned bearer works with `/mcp`. The hosted reviewer deployment explicitly enables token issuance. |
| External MCP user | Sign up, then obtain your bearer with `POST /api/auth/login`. | Use the same owned commerce operations through the [live MCP endpoint](https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com/mcp). |

Start the browser walkthrough in an incognito or private window to avoid an existing Twiggy session or old site state. Use another browser profile for a second account if your private windows share session state. For voice, try a supported browser with microphone access and allow the site’s permission prompt. Private mode provides a clean session, while speech recognition availability still depends on the browser and its settings. Try a regular clean profile or typed chat if speech is unavailable. Review the dictated text before sending, and enable speech output separately.

For a deterministic demo, add an eligible item from **Menu**, ask Genie to **Preview my cart**, approve the quote, then watch the order progress in **Orders** or chat. On the full catalogue, six servings of `D0001` produce a quote above ₹2,000 when available and within the profile budget. Use a fresh profile with a ₹4,000 cap for that walkthrough. [Live approval verification](docs/STATUS.md#v101-approval-retry-verification-2026-12-27)

## Feature status

Requirements use the recovered Round 2 rubric and dataset notes. The [rubric traceability notes](docs/E2_1_SCOPE_AND_RUBRIC.md) document the source and its limits.

| Requirement | Status | Evidence | Known limits |
|---|---|---|---|
| M1 Identity and owner isolation | Done | [Identity and catalogue tests](backend/tests/integration/test_identity_and_catalogue.py), [MCP integration tests](backend/tests/integration/test_mcp_server.py) | Sessions expire. Group access is scoped by membership. |
| M1 Anonymous hosted evaluator token | Done | [Auth route](backend/app/api/auth.py), [isolation and rate-limit regression](backend/tests/integration/test_identity_and_catalogue.py), [live deploy smoke](https://github.com/sunny-stare/twiggy-genie-staring/actions/runs/52144552945) | The reviewer deployment opts in. Tokens expire after 30 minutes, with a shared issuance limit of 30 per minute. |
| M2 Catalogue, filters, availability and ETA | Done | [Discovery tests](backend/tests/integration/test_discovery.py), [serving clock tests](backend/tests/unit/test_complex_clock_address.py) | ETA is estimated. The local sample is Bengaluru-only. |
| M2 Cart, checkout, lifecycle and cancellation | Done | [Cart](backend/tests/integration/test_cart.py), [checkout](backend/tests/integration/test_checkout.py), [lifecycle](backend/tests/integration/test_lifecycle.py) | Ordering, payment and delivery are simulated. |
| M3 Exact HTTPS `/mcp` and eight tools | Done | [Contract snapshot](contracts/mcp_tools.json), [SDK contract tests](backend/tests/integration/test_mcp_server.py), live `tools/list` | Bearer required. Per-user limits are 40 requests per 10 seconds and 120 per minute. |
| M4 Genie orchestration and usable product UI | Done | [Orchestration tests](backend/tests/integration/test_agent_orchestration.py), [UI tests](frontend/src/components/__tests__/critical.test.tsx) | Natural-language requests can stop before a quote. Blocking `POST /api/agent/sessions/{session_id}/messages` and the SSE variant are both present. |
| M5 Policy, consent, replay, and injection guardrails | Done | [Consent tests](backend/tests/integration/test_agent_consent.py), [resilience tests](backend/tests/integration/test_resilience_m51.py), [live release verification](docs/STATUS.md#v101-approval-retry-verification-2026-12-27) | Unknown allergen data fails closed under a relevant restriction. Pricing and consent decisions are enforced by the backend. |
| M6 Reproducible evals with at least 25 original intents | Done | [Runner](backend/scripts/run_evals.py), [graders](evals/graders/grade.py), [saved 40-case runs](docs/M5_EVAL_RESULTS.md) | The organizer archive and provider keys are needed for a new full run. Strict saved baseline passed 36/40. The targeted live release checks passed 8/8. |
| Engineering, release and recovery | Done | [CI workflow](.github/workflows/ci.yml), [deploy workflow](.github/workflows/deploy-aws.yml), [recovery evidence](docs/M5_RESILIENCE.md) | One Lightsail instance. Physical NVDA, microphone and speaker runs were waived. |
| G1 Streaming replies and readable tool-call trace | Partial | [Streaming tests](backend/tests/integration/test_agent_streaming.py), [chat UI tests](frontend/src/components/__tests__/critical.test.tsx) | Live replies and readable current action labels are exposed. The final UI hides the full raw trace. |
| G2 “Your usual” from past orders | Done | [Preference tests](backend/tests/integration/test_g2_preferences.py), [live delivery and memory](docs/STATUS.md#e34-frozen-candidate-evaluation-and-review-2026-12-27) | Memory comes from delivered orders and is rechecked against current policy. |
| G3 Live order tracking in chat | Done | [Order stream tests](backend/tests/integration/test_lifecycle.py), [chat UI tests](frontend/src/components/__tests__/critical.test.tsx) | Uses authenticated SSE events from the simulated lifecycle. |
| Bonus voice input and output | Partial | [Voice controls](frontend/src/components/VoiceControl.tsx), [browser API stubs in component tests](frontend/src/components/__tests__/critical.test.tsx) | Input is editable and output is opt-in. Hardware input and output were not verified in this pass. |
| Bonus Hinglish | Done | [Hinglish tests](backend/tests/unit/test_hinglish_e2_6.py), [live multi-turn result](docs/STATUS.md#e34-frozen-candidate-evaluation-and-review-2026-12-27) | Tested primarily for Romanized input, edits, and consent. |
| Bonus time-of-day and weather suggestions | Done | [Weather and IST tests](backend/tests/integration/test_weather_dayparts.py) | Weather is city-level and can be unavailable. Weather requests are stubbed in the tests. |
| Bonus shared-link group ordering | Done | [Group tests](backend/tests/integration/test_group_orders.py), [group UI tests](frontend/src/components/__tests__/critical.test.tsx) | Same-city, dietary and allergen checks apply to each member. Group checkout uses item subtotals and does not enforce individual profile budgets. |
| Product extras: favorites, address book, chat history, meal combos, and simulated payments | Done | [Batch B tests](backend/tests/integration/test_batch_b_features.py), [address tests](backend/tests/unit/test_complex_clock_address.py), [checkout tests](backend/tests/integration/test_checkout.py), [UI tests](frontend/src/components/__tests__/critical.test.tsx) | Payments, fee estimates, and saved preferences are local to the simulated service. |

The exact tool names are `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, and `cancel_order`. The Streamable HTTP path is `/mcp` with `Authorization: Bearer <token>`.

The [eval ledger](docs/M5_EVAL_RESULTS.md) and [release status](docs/STATUS.md) preserve the earlier run details. In the saved strict baseline, two intents lacked available chicken biryani and two lacked eligible desserts at the requested price. The release rerun also observed an intermittent missed high-value quote with zero orders on every attempt. The default runner includes the deterministic [draft shortcut](backend/app/agent/draft.py) for clear first-turn requests.

## AI usage log

This is the validation and evaluation index for the [detailed AI usage log](docs/AI_USAGE.md).

| Stage | AI-assisted validation or evaluation |
|---|---|
| M0.1–M0.3 and Day 1 operations and closeout | Checked dataset checksum, contract baseline, hosting and provider smoke results, and setup evidence. |
| M1.1–M1.4 | Checked identity and isolation, catalogue seed counts, discovery safety and availability, and cart regression results. |
| M2.1–M2.3 | Validated quote expiry and replay, lifecycle transition and cancellation cases, and external SDK tool round-trips. |
| M3.1–M3.4 | Compared providers, reviewed tool orchestration and consent traces, and ran and checked the pilot eval. |
| M4 | Validated UI tests, order SSE, and event deduplication. |
| M5.1 | Checked order invariants, failure and resilience scenarios, and backup/restore evidence. |
| M5.2.0–M5.2.4 | Ran the 40-case baseline and follow-ups. Checked diet parsing, dessert search, zero-match behavior, and grading metrics. |
| M5.3–M5.4 and E0 | Reviewed secret-scan and live smoke evidence. Validated Render and Lightsail rollout, rollback, and Neon restore. |
| E1.1–E1.10 and E1 maintenance | Checked responsive UI, contrast, focus and live announcements, SDK compatibility, logout, and tool trace parity. |
| E2.1–E2.2 | Reviewed rubric mapping and measured the baseline against the original and multi-turn scenarios. |
| E2.3a–E2.3b | Verified streamed chat deltas and in-chat order events. |
| E2.4–E2.6a | Validated reliability cases, safe alternatives, delivered-order preferences, and Hinglish approvals. |
| E2.6b | Checked voice input, opt-in speech output, and unsupported or denied browser states using test doubles. |
| E2.7 | Checked weather fallback, IST suggestions, and shared-link ordering. |
| E2.8 and v24–v25 | Validated latencies, consent and language behavior, voice state, and Markdown rendering. |
| E2.9 and the pre-release adversarial run | Ran full and targeted evals. Checked favorites, freshness, isolation, and refusal outcomes. |
| E3.1 | Verified the frozen release through CI and live dual-window checks. |
| E3.4 and v1.0.1 | Ran companion and multi-turn cases. Reproduced the lost-response bug, validated the regression and reran live approval checks. |
| E3.5, E3.7 and E3.8 | Verified the external SDK, fresh-clone setup, and public history scan. |
| Submission audit | Compared exact route and tool names, checked reviewer login, and verified local setup and documentation. |

## Architecture

[Architecture, checkout sequence, data model, and trade-offs](ARCHITECTURE.md)

## License

Source code and documentation in this repository are licensed under the [MIT License](LICENSE). Any third-party organizer dataset archive referenced during setup is excluded from this repository and is not covered by the MIT License.

[![M8ven Score](https://m8ven.ai/badge/mcp/sunny-stare-twiggy-genie-staring-3utpwj?v=1320f092922f4de7445d8d3145a71a60)](https://m8ven.ai/mcp/sunny-stare-twiggy-genie-staring-3utpwj?s=readme)
