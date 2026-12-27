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

`scripts/run_evals.py` defaults to `nvidia/nemotron-3.5-super-vl-120b-a12b` → `gemini-3.5-flash-lite` → `gemini-3.1-flash-lite` when both provider keys are available (matching production deployment). The runner skips fallbacks with missing keys and records the effective chain in its report. To isolate Super VL during a fix session, run the synthetic benchmark from `backend/`:

```powershell
uv run python scripts/bench_models.py --env-file .env --candidate nvidia:nvidia/nemotron-3.5-super-vl-120b-a12b --nvidia-rpm 30
```

Both evaluation CLIs pace each outbound NVIDIA inference request within one process. The default of 30 RPM leaves headroom under this account’s displayed maximum of 40 RPM. Split the budget across simultaneous runs or other clients sharing the account. HTTP 429 starts a cooldown for the next NVIDIA request using `Retry-After`, or 60 seconds if unavailable. A throttled case can still fail or fall back. Both CLIs accept `--timeout` in seconds. Ordinary text/tool evaluations use reasoning off.

NVIDIA confirms it removed the old catalog credit system and says effective rates depend on model and concurrent demand. Trial duration and future availability remain at NVIDIA’s discretion. [Quota guidance](https://forums.developer.nvidia.com/t/cannot-find-the-amount-of-credits-left-on-nim-api/337051) · [Trial terms](https://assets.ngc.nvidia.com/products/api-catalog/legal/NVIDIA%20API%20Trial%20Terms%20of%20Service.pdf)

If Super VL is unavailable, the previously probed alternative is `openrouter:nvidia/nemotron-3.5-super-vl:free` or `openrouter:nvidia/nemotron-3.5-lightning:free` with an OpenRouter key.

Steps:
1. Run targeted live smoke (3–5 core prompts) — or full `10C` compound suite for major agent/policy releases — against the production chain (`nvidia/nemotron-3.5-super-vl-120b-a12b` -> `gemini-3.5-flash-lite` -> `gemini-3.1-flash-lite`).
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
