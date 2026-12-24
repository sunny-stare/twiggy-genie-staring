# M5.1 Resilience, Recovery, and Rollback Evidence

## Scope

M5.1 verifies failure handling, transactional integrity, rate limiting, SSE reconnection, adversarial MCP rejections, and database backup/restore invariants against the `main` revision after M4 (`cac06bd`).

## Verification Matrix

| Scenario | Evidence | Result |
|---|---|---|
| Interrupted checkout write (mid-commit failure) | `test_interrupted_checkout_write_rolls_back_cleanly` (`backend/tests/integration/test_resilience_m51.py`) | Zero orphan `Order`, `OrderItem`, or `OrderEvent`; confirmation stays `pending`; cart intact; retry succeeds with same `idempotency_key`; invariants pass. |
| Worker restart / catch-up after downtime | `test_worker_restart_advances_due_orders_without_duplicates_or_skips` | Advances exactly one step (`PLACED -> ACCEPTED`) per due pass; repeat before next due time is no-op; progresses cleanly to `DELIVERED` with contiguous `seq 1..5`; terminal order never advances again. |
| Eval token rate limit | `test_eval_token_rate_limit_enforces_429_and_recovers` | Returns `HTTP 429` with `Retry-After: 60` once rolling 60s budget is exhausted; recovers cleanly after window reset. |
| Disconnected SSE stream reconnect | `test_sse_stream_reconnect_dedupes_and_isolates_users` | `after_seq=1` replays only `seq` 2 and 3 with no duplicates, closes cleanly with `reason: "terminal"`; cross-user access returns `404`. |
| Stale quote matrix | `test_stale_quote_matrix_blocks_checkout_and_leaves_state_unchanged` | Expired preview (`CONFIRMATION_EXPIRED`), mutated cart (`STALE_CART_VERSION`), mutated profile (`CONFIRMATION_INVALID`), and dish price drift all fail closed with `HTTP 409` and zero orders created. |
| Provider outage / degraded mode | `test_provider_outage_degrades_gracefully_while_manual_commerce_works` | Primary/fallback `LLMProviderError(503)` returns `terminated_reason="provider_error"` without crashing; manual REST catalogue, cart, preview, and checkout continue working. |
| Direct MCP adversarial calls | `test_direct_mcp_adversarial_rejection_leaves_state_clean` | Unsafe allergen `add_to_cart`, foreign `order_id` lookup, and foreign `confirmation_id` `place_order` return `isError: true` with unchanged DB state. |
| Frontend event dedupe / stale state | `frontend/tests/events.test.mjs` (`npm test`) | 5/5 passing (event dedupe, stale snapshot protection, SSE partial chunk parsing, stale confirmation detection, structured agent error formatting). |
| Isolated backup/restore + corruption detection | `backend/scripts/backup_restore_drill.py` + `backend/scripts/verify_invariants.py` | Pre/post invariants pass (`0` violations), row counts & Alembic revision match, pending confirmations & pending agent sessions invalidated, deliberate corruption caught (`order_totals_match_items`, `terminal_orders_no_next_transition`, `order_status_matches_last_event`). |

Existing concurrency and security suites also run in the same `pytest` suite (`test_cart.py`, `test_checkout.py`, `test_lifecycle.py`, `test_mcp_server.py`, `test_agent_orchestration.py`, `test_agent_consent.py`).

Local verification results (`2026-12-24`):

- `pytest -q`: `90 passed in 20.61s` (0 warnings; fixed `asyncio_default_fixture_loop_scope = "function"` in `backend/pyproject.toml` and `path_separator = os` in `backend/alembic.ini`)
- `ruff check .`: `All checks passed!`
- `mypy --explicit-package-bases app scripts/verify_invariants.py scripts/backup_restore_drill.py`: `Success: no issues found in 41 source files`
- `frontend npm test`: `5/5 passed`

## Isolated Backup & Restore Drill (Measured)

Command (from `backend/`):

```sh
.venv\Scripts\python.exe -m scripts.backup_restore_drill
```

Recorded local run (`2026-12-24T03:21:35.835297+00:00`, synthetic migrated fixture at `0005_agent_sessions`):

- **Backup size:** `299,008` bytes
- **Backup SHA-256:** `8274438540f41e24253cc48940c483ae76ed74e98ea43c62e3876dfd2013e102`
- **Backup elapsed:** `7.45 ms`
- **Restore elapsed:** `7.98 ms`
- **Schema revision match:** `true` (`0005_agent_sessions`)
- **Row counts match:** `true` (users=1, restaurants=1, dishes=1, order_confirmations=2, orders=1, order_items=1, order_events=2, agent_sessions=1)
- **Post-restore invalidations:** `1` pending `OrderConfirmation` marked `expired`; `1` `CONFIRM_PENDING` `AgentSession` reset to `IDLE` with `pending_confirmation_id=NULL`
- **Pre/post invariant violations:** `0` / `0`

## Reusable Post-Restore Invariant Check

Run against any SQLite or PostgreSQL database:

```sh
cd backend
uv run --locked python -m scripts.verify_invariants --database-url "$DATABASE_URL"
```

Checks enforced: `orders_have_items`, `orders_have_events`, `order_event_seq_contiguous`, `order_status_matches_last_event`, `order_totals_match_items`, `terminal_orders_no_next_transition`, `non_terminal_orders_have_next_transition`, `consumed_confirmations_have_orders`, `orders_reference_valid_confirmation`, `no_duplicate_confirmation_ids_in_orders`, `carts_reference_valid_restaurant`, `cart_items_reference_valid_dish`.

## Recovery & Rollback Procedure

1. Pause writes or switch traffic away from the failing instance.
2. Identify last known-good Git commit SHA / Render deploy ID and compatible Alembic revision (`0005_agent_sessions`).
3. **App-only rollback (compatible schema):** redeploy the previous verified image in Render, then run `python scripts/smoke_deployment.py https://YOUR-SERVICE.onrender.com`.
4. **Database recovery:** restore backup to an isolated DB instance first, run `scripts.verify_invariants`, expire stale `pending` `OrderConfirmation` rows, reset `CONFIRM_PENDING`/`HIGH_VALUE_PENDING` `AgentSession` rows to `IDLE`, switch `DATABASE_URL`, smoke-test, then resume writes.
5. **Credential leak:** revoke/rotate immediately, purge history/artifacts with owner approval, rescan repo history, and record incident.

## Capacity Estimate Formula

Per production plan Section 5:

$$\text{Tool RPS} = \frac{\text{concurrent active turns}}{\text{mean turn duration (s)}} \times \text{tools per turn}$$

Using the M3.1 live benchmark mean latency (`4.27s` on primary `nvidia/nemotron-3.5-lightning-30b-a3b`) and an assumed `2.5` tools per turn:

- `1` concurrent turn ≈ `0.59` tool RPS
- `5` concurrent turns ≈ `2.93` tool RPS
- `10` concurrent turns ≈ `5.85` tool RPS

This is a **calculated planning estimate**, not a measured live Render/Neon ceiling. Single-instance Render Free hosting provides zero automatic failover and may cold-start after idle.

## Cloud Recovery Drills (Measured, 2026-12-25 IST)

### Render Rollback & Re-Promote Drill (`srv-dckmrtutlv9c73cnpsn0`)
- **Rollback (`24db024` → `cac06bd`):** deploy `dep-dcmmijvlk1mc7395dpbg` (rolled back to `dep-dcm225c0916s73avgrt0`, compatible Alembic `0005_agent_sessions`) started `2026-12-25 00:19:52 IST`, reached `Live` in **`40.5s`**.
- **Restore (`cac06bd` → `24db024`):** Manual Deploy `dep-dcmmj2ivcj2c739vn3jg` started `2026-12-25 00:20:50 IST`, reached `Live` in **`55.8s`**.
- **Post-restore live smoke (`smoke_deployment.py`):** health `0.30s`, authenticated `/mcp` discovery & probe passed, two SSE events `1.00s` apart.
- **Side effect observed:** Render automatically disables **Auto-Deploy** after a rollback (*"Auto-Deploy has been disabled to prevent accidental deploys"*); future pushes require Manual Deploy or re-enabling Auto-Deploy in settings.

### Neon Isolated Branch / PITR Restore Drill (`twiggy-genie`, `withered-hall-25094350`)
- **Region / Plan / Version:** `AWS Asia Pacific 1 (Singapore)` · `Free plan` · PostgreSQL `18`.
- **PITR retention window observed:** **`6 hours`** instant history window on Free tier (earliest restore point observed: `2026-12-24 18:21:41 IST`; snapshot restore option also available).
- **Parent branch (untouched):** `production` (`br-aged-dew-bix2hfu5`, `Default`, `Active`, `35.62 MB`, `0.25 ↔ 2 CU`).
- **Isolated child branch:** `m5-restore-drill-20261225` (`br-mute-wave-bief3dbb`), forked from `production` HEAD at `2026-12-25 00:22:14 IST` (`2026-12-24T18:52:14.530Z`).
- **Measured fork / ready time:** console reported **`1.07s`** fork; HTTP `201` in **`2.16s`**; primary compute (`ep-noisy-darkness-bi7r9kw0`) reached `ACTIVE`.
- **Cleanup:** temporary branch `m5-restore-drill-20261225` deleted; `production` (`br-aged-dew-bix2hfu5`) verified intact and primary (`1 Branch`). No credentials or connection strings copied.

## Known Gaps (Honest Record)

- **Local host tooling:** `pg_dump`, `psql`, and `docker` are not installed on the local Windows machine; local backup/restore drill uses Python `sqlite3.Connection.backup()`. Cloud recovery is verified via Neon's isolated branch/PITR drill (`6h` Free-tier retention window, below the 7-day managed-backup target in Section 5).
- **No automated load test against live Render/Neon:** capacity figures above are analytical estimates from M3.1 turn latency to avoid exhausting free-tier LLM and hosting quotas.
- **Human interview rehearsal:** M0–M5 interview rehearsals remain `Pending`.
