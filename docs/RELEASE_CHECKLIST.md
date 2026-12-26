# Release & Testing Checklist

Use this 3-tier split to protect LLM quota while keeping production quality high.

## Tier 1 — Every Local Edit & CI (0 LLM Quota, ~1 min)

Run deterministic, offline checks on every change. Never spend live Gemini quota on UI tweaks, CSS, cart flows, or modal checks.

### Backend
```powershell
cd backend
uv run pytest -q
uv run ruff check app tests scripts
uv run mypy app
```
- Uses mocked `llm_fn` or recorded cassettes (`backend/tests/fixtures/llm_cassette.py`, **test-only** — never imported by `app/`).
- Covers policy rules, serving clock (`18:00-05:00` + `CLOSING_SOON` + `CLOSED_FOR_HOURS`), `BUDGET_EXCEEDED` math, multi-address CRUD, group orders, consent gating, and `/mcp` 8-tool contract.

### Frontend
```powershell
cd frontend
npx tsc --noEmit
npm run test:contrast
npm test
npm run test:components
npm run build
```
- Covers UI flows with mocked `api.*` responses (zero backend/LLM calls).

### Optional Record/Replay Refresh
Refresh a cassette **only** when a prompt, tool schema, or response contract intentionally changes:
```python
cassette = LLMCassette(Path("tests/fixtures/cassettes/<name>.json"), mode="record", live_fn=real_llm)
```
Commit updated cassette JSON only after reviewing it contains no secrets or personal emails.

---

## Tier 2 — Pre-Publish Gate (Minimal Live Quota)

Run live LLM checks **only** when shipping changes to:
- `SYSTEM_PROMPT`, `planner.py`, or tool schemas/descriptions
- `providers.py` / model chain / `reasoning_effort`
- `discovery.py` ranking/hints or policy error messages

Steps:
1. Run targeted live smoke (3–5 core prompts) — or full `10C` compound suite for major agent/policy releases — against the real chain (`gemini-3.5-flash-lite` -> `gemini-3.1-flash-lite`).
2. Confirm:
   - Exact tool calls succeed (no hallucinated writes, no leaked `conf_...`).
   - Failover works if `429` occurs.
   - Latency stays acceptable relative to task complexity.
3. Run a quick local visual check (desktop `1280×800`, compact `900×720`, mobile `390×844`) if UI changed.
   - Tip: set `SERVING_CLOCK_ISO=2026-12-27T19:00:00+05:30` for all shops open, `22:45:00+05:30` for `CLOSING_SOON`, or `02:45:00+05:30` for overnight `18:00-05:00` shops.

---

## Tier 3 — Publish & Post-Deploy Verification

1. Check `git status` — stage **only** intended repo files (no scratch/temp/untracked local files).
2. Commit with concise Conventional Commit message and push `main`.
3. Watch both GitHub Actions workflows to completion:
   - `CI` (offline tests, lint, typecheck, build)
   - `Deploy AWS Lightsail` (Docker build -> ECR -> Lightsail -> idempotent DB scripts -> `/health`, `/mcp`, SSE smoke checks)
4. Verify live production URL (`https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com/`):
   - Zero console errors / unexpected 4xx–5xx.
   - Spot-check only the **new** feature(s) changed in this release (saves live quota).
5. If a deploy regresses, roll back via `Deploy AWS Lightsail` manual dispatch with the previous ECR 7-char image tag.
