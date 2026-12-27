# E2.1 — Scope, Organizer Rubric Traceability & Feature Ranking

## 1. Source Verification & Honest Rubric Disclaimer

**Date updated:** `2026-12-26 01:40 IST` (submission window closes `2026-12-27 23:59 IST`, ~46.3 hours remaining; `E3` freeze target `2026-12-27 05:59 IST`, ~28.3 wall-clock hours remaining for `E2`)  
**Baseline references:**
- `pre-e2-baseline` tag: `012c25b` (end of `E1` UI transformation, prior to `E1.1` hardening and `v14`–`v17` maintenance fixes)
- `e1-signed-off` tag: `fd8ce3e` (end of `E1.1` hardening closure)
- **Active live deployment (Lightsail `v17`):** `57785e5` (`fix(sse): close active order stream cleanly on logout revocation`, deploy run `51832748313`)
- **Repository `HEAD`:** `22ee27f` (`chore(ci): allowlist gitleaks prose false positive in plan doc`, CI run `51833254615`)

**Sources reconciled:**
1. `data/raw/twiggy_genie_v1/README.md` (local organizer dataset v1 notes; archive SHA-256 `c05d33d4...ce5c68f`). Confirms fixed IDs (`R001`–`R120`, `D0001`–`D3000`), ETA = `prep_minutes` + travel, `is_open: false` blocked, prompt injections in `description`, and minimum 25/40 intents evaluated end-to-end.
2. Original internal planning baseline (Section 1 "Score and ownership map").
3. **Owner-recovered wording from December 21 brief discussion** (note: *not* independently reopened from the live organizer portal in this session):
   - Exact wording of official Good-to-Have requirements `G1`–`G3`.
   - Exact list of 4 official additional bonus features (separate from `G1`–`G3`).

> **Uncertainty disclaimer:**
> - **Individual point allocations** inside the `+30` (`G1`–`G3` + additional bonuses) pool remain **unverified**.
> - **Core points (`100`) + Good-to-Have/Bonus (`+30`) = `130` potential maximum** are inherited planning figures, **not** earned or confirmed awards.
> - **Live organizer portal brief, submission form fields, demo video rules, and exact cutoff timezone** have **not** been reopened directly in this session. Verify in `E3.1` (or earlier).

---

## 2. Core Contract & Existing Requirement Traceability (`100` Core Planning Points)

| Requirement | Planning Allocation | Current Status | Key Code / Evidence | E2 Impact |
|---|---:|---|---|---|
| `M1` Identity & isolation | 10 | Verified | `POST /api/eval/token`, Argon2id auth, Bearer `ContextVar` scoping, two-owner negative tests (`test_mcp_server.py`, `M2_LIVE_PROOF.md`) | Preserve unchanged |
| `M2` Commerce | 15 | Verified | `discovery.py`, `policy.py`, `cart.py`, `checkout.py`, `lifecycle.py`, Alembic `0001`–`0005`, Haversine ETA, `is_open` check | Read-only enhancements only (`E2-B`, `G2`, time-of-day) |
| `M3` MCP server | 20 | Verified (`v14` SDK fix) | Exact `/mcp` Streamable HTTP, all 8 tools, `mcp_client.py` (`20ef865`) | Tool names & mandatory schemas preserved unchanged |
| `M4` Genie orchestration | 20 | Verified (`v16` `tool_runs` parity) | `controller.py`, `policy.py`, `consent.py`, `providers.py`, `ChatPanel.tsx`, `GenieDrawer.tsx` | **Primary `E2` lane (`G1`, `G3`, `E2-A`, `E2-B`)** |
| `M5` Guardrails | 15 | Verified | Diet/allergen/closed/city/budget checks, untrusted `description` stripping, deterministic consent + `> ₹2,000` two-step gate, `test_resilience_m51.py` | Zero bypasses permitted; hard promotion gate |
| `M6` Evaluations | 10 | Re-baselined on `v17` (`E2.2`) | `evals/graders/grade.py`, `backend/scripts/run_evals.py`, `docs/E2_2_BASELINE_EVAL.md` | Must resolve `B-01` (`#4` false mutation) |
| Engineering | 10 | Verified (`E0`+`E1`+`E1.1`) | Always-on AWS Lightsail `v17` (`57785e5`), OIDC CI/CD, `CI` 4/4, `75/75` contrast, `17/17` Vitest, `93/93` pytest | `E2` changes must pass CI + gated deploy + rollback check |

---

## 3. Official `G1`–`G3` & Bonus Code Audit (`+30` Planning Ceiling — *Unverified Split*)

> **Important audit correction:** Comparing recovered wording directly against `v17` source code (`57785e5` / `22ee27f`) shows **`G1` and `G3` are PARTIAL, not complete.** Both require real implementation work before claiming compliance.

### 3.1 Official Good-to-Have (`G1`–`G3`)

| ID | Exact Organizer Requirement (Recovered) | Code-Verified `v17` Status | Concrete Code Evidence & Gap |
|---|---|---|---|
| **`G1`** | **Streaming replies with a readable tool-call trace** | **PARTIAL (gap found)** | `POST /api/agent/sessions/{id}/messages` (`backend/app/api/agent.py`) is a **single blocking JSON response**; `backend/app/agent/providers.py` has **no** `stream=True`/SSE streaming; `ChatPanel.tsx` shows an elapsed timer while waiting and renders `lastTurnToolRuns` only **after** the entire turn finishes (`25–45s`). **Needed:** Add `POST /api/agent/sessions/{id}/messages/stream` (SSE over `fetch` ReadableStream, preserving blocking `POST /messages`) emitting live `turn_started`, `tool_call_started`, `tool_call_completed`, `reply_delta`/chunked reply, `turn_completed`, and `error` events rendered live in `ChatPanel`. |
| **`G2`** | **Preference memory from past orders ("your usual from Meghana's?")** | **PARTIAL / NOT YET BUILT** | Order history (`Order`/`OrderItem`) and manual `Reorder` exist (`OrdersPanel.tsx`), but **zero preference-memory model/service** exists in `backend/app/models/*.py`. **Needed:** Owner-scoped soft preference derivation from completed/non-cancelled past orders (favorite restaurant, dish frequency, day/time affinity) + optional opt-in memory controls, rechecked against **current** diet/allergens/budget/open-hours/price, surfaced proactively inside `ChatPanel` / `DiscoveryPanel` (`recommendationsSlot`) with zero unapproved mutation. |
| **`G3`** | **Live order tracking pushed into the chat (SSE or WebSocket)** | **PARTIAL (gap found)** | `GET /api/orders/{id}/stream` SSE exists, **but only `OrdersPanel.tsx` subscribes to it**. `App.tsx` conditionally renders `{tab === "chat" && <ChatPanel .../>}` and `{tab === "orders" && <OrdersPanel .../>}`, so when the user is on the Genie tab, **`OrdersPanel` unmounts and zero live updates reach chat.** **Needed:** Lift/share active-order SSE subscription above tab switch (preserving logout abort hook!) and push deduplicated, version-monotonic live order-status message cards directly into the `ChatPanel` conversation thread without asking Genie. |

### 3.2 Official Additional Bonus Features (Separate from `G1`–`G3`)

| Bonus Feature (Recovered) | Code-Verified `v17` Status | Concrete Distinction & Risk |
|---|---|---|
| **Voice ordering — speech IN and OUT** | Not implemented (`voiceControl` slot exists in `ChatPanel.tsx`) | Requires **both** speech recognition (editable transcript, never auto-send spoken `"yes"`/approval!) **and** speech output (opt-in TTS toggle, stop on logout/nav). Browser Web Speech API sends audio to vendor cloud — disclose honestly. Requires human mic/speaker test; headless CI can only stub. |
| **Hinglish** | Partial | `frontend/src/lib/events.ts` (`QUICK_PROMPTS`) has 1 Romanized Hinglish prompt; `backend/app/agent/consent.py` recognizes `haan`/`ha`/`nahi`. Not yet systematically tested across mixed numerals/quantities, deictic edits, diet/allergen refusals, or Devanagari vs Romanized input. |
| **Suggestions based on time of day or weather** | Not implemented (`lib/theme.ts` already computes `morning`/`afternoon`/`night`) | Time-of-day needs zero external API and stays strictly deterministic/read-only (never overrides diet/allergen/budget). Weather requires an authorized external API key, staleness timestamp, and fallback — defer weather. |
| **Group orders (friends add items from a shared link)** | Not implemented | Requires real shared-link invite tokens, per-participant items, combined allergy/diet/budget privacy without leakage, single-payer approval, atomic checkout, and concurrency tests. Never fake via single cart — **defer**. |

---

## 4. Revised E2 Priority Order & Build-Cycle Fit

**Remaining budget reality:** `2026-12-26 01:40 IST` → `E3` freeze target `2026-12-27 05:59 IST` = `~28.3h` wall-clock (`~10.5–15h` realistic active work for `E2`, keeping `13h` `E3` protected until `2026-12-27 23:59 IST`).

| Priority | Stage / Work Item | Est. Effort | Target Outcome | Fit Decision |
|---|---|---:|---|---|
| **P0** | **`G3` — Live order tracking pushed into chat** | `1.0–1.5h` | Lift `GET /api/orders/{id}/stream` above tab mount; render live deduplicated order-status cards in `ChatPanel` | **Commit now** (highest ROI; reuses existing SSE backend) |
| **P0** | **`G1` — Streaming replies + live tool-call trace** | `1.5–2.5h` | Add `POST /api/agent/sessions/{id}/messages/stream` SSE + live tool-call cards + reply streaming/fallback (`POST /messages` untouched) | **Commit now** (closes real `G1` gap) |
| **P0** | **`E2-A` + `E2-B` — Multi-turn reliability & safe alternatives** | `2.5–3.5h` | Fix `E2.2` defects `B-01` (`#4` premature `add_to_cart`), `B-02` (normalized zero-match loop guard), `B-03` (explicit dish ID `D0251`), `B-04` (never suggest relaxing diet/allergen), `B-05` (turn vs profile budget), read-only alternatives in `zeroMatchAlternativesSlot` | **Commit now** (core `M4`/`M5`/`M6` safety + quality) |
| **P1** | **`G2` — Past-order preference memory** | `2.0–3.0h` | Derive owner-scoped soft preferences from past orders + `"Your usual from <Restaurant>?"` card (current-policy rechecked, opt-out/reset, zero mutation until approved) | **Commit next** (finishes all 3 official `G1`–`G3`!) |
| **P1** | **Genuine Hinglish conversation validation/polish** | `0.5–1.0h` | Test & polish Romanized/mixed Hinglish requests, quantities, edits, refusals, `haan`/`nahi` consent; keep guardrails language-independent | **Commit next** (low cost, high ROI) |
| **P1** | **Time-of-day meal suggestions** | `0.5–1.0h` | Reuse `lib/theme.ts` bucket (`morning`/`afternoon`/`night`) for grounded read-only tag/category ranking in `recommendationsSlot` | **Commit if `G2` green** (low cost, zero external API) |
| **P1 (cond.)** | **Voice ordering (speech IN + OUT)** | `2.0–3.0h` | Transcript-editable `SpeechRecognition` + opt-in `speechSynthesis` TTS in `voiceControl` slot, feature-flagged, zero auto-send of `"yes"` | **Conditional** — build only if `P0` + `G2` + Hinglish green with ≥3h buffer before `2026-12-27 05:59 IST` & owner can run real mic/speaker test |
| **P2** | **Weather-aware recommendations** | `1–2h` | External weather API + staleness timestamp + fallback | **Defer** (no authorized provider/key; low marginal ROI vs time-of-day) |
| **P3** | **Shared-link group ordering** | `4–8h+` | Full collaborative link/cart/privacy/single-payer checkout | **Defer** (exceeds `E2` budget; high race/privacy risk) |
| **Gate** | **`E2.8`–`E2.10` regressions, deploy, compare vs `v17`, freeze** | `2.0–2.5h` | Re-run local 40-case + live multi-turn + `G1`/`G2`/`G3` proofs, CI + Lightsail deploy + rollback check | **Protected** |

**Total committed (`G3` + `G1` + `E2-A/B` + `G2` + Hinglish + Time-of-day + Gate):** **`10.0–15.0h`** (fits inside the `13h` planned `E2` cycle without cutting `E3`!). Adding Voice pushes total to **`12.0–18.0h`**, so treat Voice strictly as conditional stretch after `G1`–`G3` verify live.

---

## 5. Existing E1 Extension Points Reused in E2

| Component | File | Typed Slot / Hook | E2 Use |
|---|---|---|---|
| `ChatPanel` | `frontend/src/components/ChatPanel.tsx` | `voiceControl?: ReactNode` | Conditional Voice IN/OUT controls |
| `DiscoveryPanel` | `frontend/src/components/DiscoveryPanel.tsx` | `recommendationsSlot?: ReactNode` | `G2` `"Your usual"` + time-of-day safe suggestions |
| `DiscoveryPanel` | `frontend/src/components/DiscoveryPanel.tsx` | `zeroMatchAlternativesSlot?: ReactNode` | `E2-B` read-only safe alternatives on zero matches |

---

## 6. Open Uncertainties Requiring Verification

1. **Exact organizer portal rules:** Individual point split within `+30`, mandatory demo video length/format, submission form URL/fields, and whether evaluators inspect live app in browser or only run `/mcp` + `/api/eval/token` scripts.
2. **Exact submission cutoff timezone:** Plan assumes `2026-12-27 23:59:00 IST` — verify portal UTC/IST timestamp in `E3.1`.
3. **Evaluator testing pattern for `G1`:** Does a human judge watch UI token streaming (`reply_delta`) or only live tool-call steps? Also verify whether `nvidia/nemotron-3.5-lightning-30b-a3b` and `gemini-3.5-flash-lite` both support OpenAI-compatible `stream: true` with tool-call delta chunks (probe before coding `providers.py` streaming!).
4. **`G2` cold-start evaluator expectation:** Evaluators mint fresh users via `POST /api/eval/token` (0 past orders). Decide how `G2` is demonstrated: (a) deterministic seeded multi-order demo account for live video/review + (b) real in-session order creation → subsequent `"your usual"` prompt works on the same user, while fresh eval users cleanly see empty/neutral state (no fake memory!).
5. **Voice API / privacy / browser support:** Web Speech API (`SpeechRecognition`) is vendor-cloud-backed in Chromium/Safari and absent in Firefox/some headless runners; confirm whether owner can record a real microphone + speaker test if Voice is selected.
6. **Hinglish scope:** Romanized Hindi-English only (e.g. `"kuch spicy veg dikhao"`, `"haan"`, `"do plate"`), or Devanagari script too? Also check whether `consent.py` could misclassify Hinglish words (`"ha"`/`"no"` substrings or `"nahi"` + `"yes"` ambiguity).
7. **Time-of-day timezone:** Browser local time vs `Asia/Kolkata` (IST) for `"morning"`/`"afternoon"`/`"night"` meal suggestions — keep consistent with `lib/theme.ts` and label clearly.
8. **Backend cap drift (`6` vs `8`):** `config.py`/Lightsail `v17` sets `mcp_max_tool_calls_per_turn=8`, while `run_evals.py` hard-codes `6`. Decide in `E2.3` whether to align both or keep harness at `6` strictly for baseline comparability.
9. **Turn-scoped vs profile budget (`B-05`):** In `mt_04`, `"under 300"` persisted `max_budget=300` onto the cart even though profile budget was `₹1,000`. Clarify intended semantics: should per-dish `"under 300"` constrain cart total, item price, or both?
10. **Free-tier LLM quota & failover:** `mt_05` already triggered a live `nvidia` → `gemini-3.5-flash-lite` failover. Streaming + 40-case reruns consume extra RPM; verify provider rate limits before launching back-to-back reruns.
11. **Existing `E3` human-only items:** Physical NVDA screen-reader walkthrough (`docs/NVDA_CHECKLIST.md`, `Pending human run`), clean-clone README reproduction, and milestone interview rehearsals remain owner-side items.
12. **AWS cost & post-judging teardown:** Lightsail Micro (`$10/mo`) stays active for judging; confirm how long after `2026-12-27` to keep it running before teardown/pause.
