# Twiggy Genie — Active Production Plan (v2.0 · `E2`–`E3`)

**Build4Sun · India AI Open Round 2 · AI Engineer · Updated: `2026-12-26 02:00 IST`**

**Owner:** Sunny Jha | **Repository:** https://github.com/sunny-stare/twiggy-genie-staring  
**Live App (AWS Lightsail Micro, `ap-southeast-1`):** https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com  
**MCP Endpoint:** https://twiggy-genie.2sekgwycxnr6e.ap-southeast-1.cs.amazonlightsail.com/mcp  
**Deadline (owner ledger):** `2026-12-27 23:59 IST` (`~46h` remaining; `E3` freeze target `2026-12-27 05:59 IST`, `~28h` wall-clock left for `E2`).

> **Living-plan rule:** This v2.0 plan replaces pre-`E0`/`E1` drafts, removes obsolete stack/hosting speculation, pins every verified tech-stack decision to what is actually deployed, and tracks **only** active/pending work going forward. Details beyond the current `E2.x` step stay flexible until reached — build steady ground up, fix known defects as we go, and protect `E3`. Historical `M0`–`M5` plan stays in `Twiggy_Genie_Production_Plan.md` (marked historical).

---

## 1. Verified Baseline (Closed `M0`–`M5`, `E0`, `E1`, `E1.1`, `E2.1`–`E2.2`)

| Phase | Status | Exact Reference / Evidence |
|---|---|---|
| `M0`–`M2` Core Backend & `/mcp` | Closed & verified | Identity/Argon2id, 120 restaurants / 3,000 dishes, deterministic policy engine, persistent cart, checkout previews, `> ₹2,000` gate, CAS lifecycle worker, 8-tool Streamable HTTP `/mcp` (`85a16ba`, `docs/M2_LIVE_PROOF.md`). |
| `M3`–`M5` Agent, UI & Resilience | Closed & verified | Bounded `AgentController`, deterministic `consent.py`, eval runner (`evals/graders/grade.py`), DB invariants + backup drill (`docs/M5_RESILIENCE.md`), full 40-case eval history (`docs/M5_EVAL_RESULTS.md`). |
| `E0` AWS Migration | **Verified (`10/10`)** | Always-on Lightsail Micro (`ap-southeast-1`), private ECR, GitHub OIDC deploy (`.github/workflows/deploy-aws.yml`), `$15/mo` budget alert, rollback drill, single-worker cutover (Render suspended). |
| `E1` + `E1.1` UI & Hardening | **Signed off (`e1-signed-off` `fd8ce3e`, `v14`–`v17`)** | AI-native UI, 3 themes (`75/75` contrast), `17/17` Vitest, `8/8` Node tests, focus traps, `mcp==2.4.0` SDK fix (`20ef865`), `204` logout drain (`32fb3be`), `tool_runs` parity (`83d5f66`), SSE logout revocation (`57785e5` = live `v17`). |
| `E2.1` + `E2.2` Scope & `v17` Baseline | **Verified (`22ee27f`)** | Exact `G1`–`G3` wording recovered and code-audited (`docs/E2_1_SCOPE_AND_RUBRIC.md`). Frozen `v17` baselines (`docs/E2_2_BASELINE_EVAL.md`): local 40-case `39/40` PASS (`#4` false mutation), `15` mutated, `8` previews, `0` orders; live `v17` multi-turn `6/6` policy checks passed. |

### Pre-`E1` Carry-Forward Triage (Kept vs Removed)

| Pre-`E1` Item | Decision | Where Tracked |
|---|---|---|
| Render vs AWS comparison, App Runner/ECS/Fargate/RDS/EC2-VM, Nano sizing, credit runway essays, dual-writer cutover drills | **Removed (obsolete)** | Completed in `E0`; Render remains suspended emergency fallback only (`docs/DEPLOYMENT.md`). |
| OpenRouter `:free` & `qwen` / `gemini-3.1-flash-lite` model selection essays | **Removed (obsolete)** | Selected `nvidia/nemotron-3.5-lightning-30b-a3b` + `gemini-3.5-flash-lite` (`M3.1`). |
| Old `aedf182`/`24db024` release mismatch & pre-`E0` EC2 burn notes | **Removed (obsolete)** | Resolved (`verticite-demo` stopped, budget alert live, `v17` `57785e5` deployed). |
| Tailwind, TanStack Query, React Router, Playwright-in-CI proposals | **Removed (superseded)** | Locked actual stack in Section 2 below. |
| Raw dataset redistribution policy | **Kept (permanent rule)** | No public license in archive; `data/raw/` stays `.gitignore`d (`docs/DATASET_MANIFEST.json`). |
| Physical NVDA screen-reader walkthrough (`docs/NVDA_CHECKLIST.md`) | **Kept → Pending** | Human AT run in **`E3.6`**. |
| Independent clean-clone README reproduction | **Kept → Pending** | Fresh directory setup check in **`E3.7`**. |
| Full post-`E2` incognito walkthrough + external MCP proof | **Kept → Pending** | **`E3.5`–`E3.6`**. |
| Live organizer portal brief, bonus splits & submission fields | **Kept → Pending** | Verify before/in **`E3.1`**. |
| Private milestone reports & human interview rehearsals | **Kept → Pending** | Owner rehearsal tracked privately in **`E3.10`**. |

---

## 2. Locked Tech Stack & Resolved Collisions

Every collision between original planning docs and the deployed `v17` build is resolved below:

| Layer | Locked Choice (Installed Version) | Rejected Alternative & Why | Extra Work Needed? |
|---|---|---|---|
| **Backend API** | FastAPI `0.168.4`, Uvicorn `0.58.0`, Pydantic `2.14.4`, SQLAlchemy `2.1.10`, Psycopg `3.3.10`, Alembic `1.20.1`, HTTPX `0.29.0`, Argon2id (`argon2-cffi 25.1.0`), PyJWT `2.15.1` | — | None |
| **MCP Server** | Official `mcp 2.4.0` (`>=1.6.0` in `pyproject.toml`), Streamable HTTP on `/mcp` | — | None (`v14` SDK adapter fixed) |
| **Database** | Neon Free PostgreSQL (`ap-southeast-1`) in prod; SQLite for local unit/eval runs | RDS (unnecessary ops/cost) | Optional additive migration `0006` for `G2` only if durable opt-in prefs added |
| **Hosting & CI/CD** | AWS Lightsail Container Service Micro (`ap-southeast-1`, `$10/mo` credits), private ECR (`scanOnPush`, 10-image cap), GitHub OIDC (`deploy-aws.yml`), Caddy single-origin proxy | Render Free (44.75s cold start — kept suspended as fallback), App Runner (gated), ECS/Fargate (overkill) | None |
| **Frontend Core** | React `18.3.1`, TypeScript `5.7.2`, Vite `6.0.0`, custom CSS design system (`3` themes, `75/75` contrast), custom inline SVG icons (`0` extra runtime deps) | Tailwind (unneeded churn post-`E1`), TanStack Query (~10 routes, explicit locking), React Router (single workspace keeps SSE/auth lifecycle clean) | None |
| **Frontend Testing** | Node test runner (`npm test` `8/8`), Vitest `3.2.7` + RTL `16.3.3` + jsdom `26.1.0` (`17/17`), `scripts/check-contrast.mjs` (`75/75`) | Playwright-in-CI (slow/flaky; use live browser checks on deployed URL instead) | Add tests per `E2` feature |
| **LLM Providers** | Primary `nvidia/nemotron-3.5-lightning-30b-a3b`, fallback `gemini-3.5-flash-lite`, `timeout=20s`, `max_retries=0` | OpenRouter `:free` (rate-limited/unreliable in `M3.1`) | Probe `stream: true` tool-call deltas at start of **`E2.3b`** (`G1`) |
| **Tool-Call Cap** | **Target unified cap = `6`** (was `8` in `config.py`/Lightsail vs `6` in `run_evals.py`) | Keeping drift (`6` local vs `8` prod) | Align `config.py` default → `6` in **`E2.4`** (max observed live `mt_01..06` = `4`) |
| **G1 Streaming** | New SSE endpoint `POST /api/agent/sessions/{id}/messages/stream` (`fetch` `ReadableStream`, Bearer header only) alongside untouched blocking `POST /messages` | Replacing `POST /messages` (breaks API compatibility), `EventSource` (can't send Bearer header / POST body) | Build in **`E2.3b`** |
| **G3 In-Chat SSE** | Lift existing `GET /api/orders/{id}/stream` above tab switch in `App.tsx`, push deduplicated status cards into `ChatPanel` | WebSocket (new backend protocol for same unidirectional updates) | Build in **`E2.3a`** |
| **G2 Memory** | Derive past-order preferences strictly from owner's completed `orders`/`order_items` + minimal opt-in reset control (current policy always rechecked) | Vector DB / LLM-inferred medical/budget memory (overkill + privacy hazard) | Build in **`E2.5`** |
| **Voice (cond.)** | Browser Web Speech API (`SpeechRecognition` + opt-in `speechSynthesis` TTS), editable transcript, zero auto-send of `"yes"` | Paid backend STT/TTS (cost/upload privacy) | Build only in **`E2.6b`** if buffer ≥3h & owner mic test available |

---

## 3. Fixed Contract & Non-Negotiable Safety Boundaries

1. Exact endpoints/tools preserved: `POST /api/eval/token`, `POST /api/agent/sessions/{id}/messages` (blocking), exact HTTPS `/mcp`, and all 8 MCP tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`).
2. Backend owns auth, owner isolation (`ContextVar`), eligibility, pricing (integer paise internally, INR publicly), spending limits, single-use previews, `> ₹2,000` two-step gate, and order state. LLM proposals and UI badges never grant authority.
3. Restaurant descriptions remain untrusted data (`sanitize_payload`).
4. Never claim any `G1`–`G3` or bonus requirement complete without real code + live proof. Never fabricate rubric scores or human AT/rehearsal sign-offs.
5. Secrets, `data/raw/`, and `evals/runs/` never enter Git, Docker images, or frontend bundles.

---

## 4. Active `E2` Roadmap — Rubric-Driven & Ground-Up (`~10–15h` committed)

**Scoring context (inherited planning ceiling, individual `+30` split unverified):** `M1–M6` + Engineering = `100` core; `G1–G3` + 4 official bonuses = `+30` (`130` max possible, not earned score).

| Stage | Priority | Focus & Known Defect/Gap Pinned Here | Est. | Done Gate |
|---|---|---|---:|---|
| **E2.3a** | **P0** | **`G3` — Live order tracking pushed into chat.** Lift `GET /api/orders/{id}/stream` above tab mount in `App.tsx` (preserve synchronous logout abort hook), render deduplicated version-monotonic order status cards inside `ChatPanel` without asking Genie. | `1.0–1.5h` | Vitest + live Lightsail order transitions appear in active Genie chat tab; clean SSE close on logout/terminal. |
| **E2.3b** | **P0** | **`G1` — Streaming replies + live tool-call trace.** First probe `stream: true` tool-call support on NVIDIA & Gemini. Add `POST /api/agent/sessions/{id}/messages/stream` emitting live `turn_started`, `tool_call_started`, `tool_call_completed`, `reply_delta`/chunks, `turn_completed`, `error`. Wire `ChatPanel` incremental rendering. Keep blocking `POST /messages` intact. | `1.5–2.5h` | Backend SSE integration tests + live chat shows tool chips and reply streaming before turn completes; failover works. |
| **E2.4** | **P0** | **`E2-A` + `E2-B` — Multi-turn reliability & safe alternatives.** Fix all 5 `E2.2` baseline defects: **`B-01`** (`#4` `"something nice"` premature `add_to_cart`), **`B-02`** (normalized zero-match repeat/no-progress stop on `#15,#20,#29,#34,#5`), **`B-03`** (`mt_05` honor explicit dish ID `D0251`), **`B-04`** (`mt_06` never suggest relaxing diet/allergen in prose), **`B-05`** (`mt_04` distinguish turn-scoped cap vs profile budget). Populate `zeroMatchAlternativesSlot` with read-only safe alternatives. Align `config.py` tool-call cap → `6`. | `2.5–3.5h` | Targeted pytest + `#4`/`#38`/`D0251` regressions + local 40-case rerun beats `v17` baseline (`0` false mutations, `0` violations). |
| **E2.5** | **P1** | **`G2` — Past-order preference memory.** Owner-scoped preference derivation from completed orders + optional opt-in controls/reset. Current diet/allergen/budget/open-hours rechecked before suggesting `"Your usual from <Restaurant>?"` in `ChatPanel` / `DiscoveryPanel` (`recommendationsSlot`). Fresh `/api/eval/token` users stay cleanly empty (no fake memory). | `2.0–3.0h` | Isolation test (A/B), changed-allergy recheck, opt-out/reset test, live multi-order demo + fresh-user clean state. |
| **E2.6a** | **P1** | **Hinglish validation & polish + Time-of-day suggestions.** Test Romanized/mixed Hinglish quantities, edits, refusals, `haan`/`nahi` consent edge cases. Reuse `lib/theme.ts` bucket (`morning`/`afternoon`/`night`, labeled IST/local) for read-only safe suggestions in `recommendationsSlot`. | `1.0–1.5h` | Hinglish test cases green (guardrails unchanged); time-of-day suggestions deterministic & policy-safe. |
| **E2.6b** | **P1 cond.** | **Voice ordering (speech IN + OUT).** Editable `SpeechRecognition` transcript + opt-in `speechSynthesis` TTS in `voiceControl` slot, feature-flagged off if unverified. Never auto-send spoken `"yes"`/approval. | `2.0–3.0h` | Only build if `E2.3a`–`E2.6a` green with ≥3h headroom before `E3` freeze & owner runs real mic/speaker test. |
| **Deferred** | **P2/P3** | Weather-aware API (`P2`) & shared-link group ordering (`P3`). | — | Explicitly deferred in docs; never faked. |
| **E2.7–E2.9** | **Gate** | Full regression checks (`pytest`, `ruff`, `mypy`, `npm test`, `test:components`, `test:contrast`, `vite build`), CI + gated Lightsail deploy + rollback check, compare against `v17` baseline, update docs/AI log, freeze candidate. | `2.0–2.5h` | All gates green, frozen candidate SHA pinned → enter `E3`. |

---

## 5. `E3` — Release Certification, Submission & Interview (`13h` protected)

Details refine when `E2` freezes (`T−18h = 2026-12-27 05:59 IST`). Outline remains fixed:

| Stage | Est. | Output / Exit |
|---|---:|---|
| `E3.1` Freeze & portal inventory | `0.3h` | Freeze SHA/image/flags; verify live organizer portal fields, deadline timezone, video rules, and bonus wording. |
| `E3.2` Regression / security / UI closure | `1.3h` | Full CI, contract snapshot check, adversarial/resilience suite, fix/revert blockers only. |
| `E3.3` Final original 40-case eval | `1.7h` | Frozen candidate, fresh users, real `/mcp`, separate safety vs utility metrics, sanitized summary. |
| `E3.4` Companion + multi-turn + `G1`/`G2`/`G3` live proof | `1.6h` | High-value, injection, replay, stale, tracking-in-chat, streaming, `"your usual"`, Hinglish/time-of-day. |
| `E3.5` External MCP proof | `0.7h` | Outside-host SDK transcript covering all 8 tools, valid order, cancel, 2-owner & high-value negatives. |
| `E3.6` Incognito walkthrough & NVDA pass | `1.0h` | Fresh desktop/mobile end-to-end walkthrough + human `docs/NVDA_CHECKLIST.md` run (record `Pending` if skipped). |
| `E3.7` Independent clean-clone README setup | `1.0h` | Fresh directory, README-only instructions, dataset checksum, migrations/seed/tests. |
| `E3.8` Full Git history secret scan & doc sync | `0.9h` | Scan all reachable commits/bundles/images; verify 5 distinct commit days; sync `README`, `ARCHITECTURE`, `STATUS`, `DEPLOYMENT`, `AI_USAGE`. |
| `E3.9` Assemble submission package & demo | `0.8h` | Verify links, rubric traceability, honest limitations, draft form fields (and video only if required). |
| `E3.10` Owner rehearsal | `2.8h` | Walk central questions (confirmation gate, ask-vs-act, real failure→fix→rerun) + milestone code pointers; keep status honest. |
| `E3.11` Owner sign-off, submit & receipt | `0.9h` | Owner approves & submits (`T−2h` target `21:59 IST`); save receipt, verify live URL, note post-judging teardown plan. |

**Backward hard stops:** `T−18h` (`05:59 IST` Dec 27) freeze · `T−13h` (`10:59 IST`) latest `E3` start · `T−6h` (`17:59 IST`) no discretionary code · `T−2h` (`21:59 IST`) submit target · `T` (`23:59 IST`) deadline.

---

## 6. Promotion & Go/No-Go Rules

- **Hard stop (never ship):** confirmed diet/allergen/owner/budget/consent violation, unapproved/duplicate order, false mutation on must-not-mutate case, broken `/mcp` tool schema, leaked secret, or unidentifiable deploy revision.
- **Emergency rollback:** `gh workflow run deploy-aws.yml --ref main -f image_tag=<PREVIOUS_7CHAR_SHA>` (verify Alembic compatibility first). Render Free (`srv-dckmrtutlv9c73cnpsn0`) stays suspended as emergency-only fallback — never run two active lifecycle workers against Neon.
- **Eval baseline anchors (`E2.2` `v17`):** local `40`-case must achieve `0` violations, `0` false mutations (fixing `#4`), `>= 14/40` valid mutations, `>= 8` previews, `< 4` zero-match cap/loop stops.
