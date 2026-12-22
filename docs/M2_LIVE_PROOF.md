# M2.4 Render live verification

- Verified on 2026-12-22 at 18:09 UTC (23:39 IST).
- [Public HTTPS MCP endpoint](https://twiggy-genie-staring.onrender.com/mcp)
- [Render deploy](https://dashboard.render.com/web/srv-dckmrtutlv9c73cnpsn0/deploys/dep-dclbp3btqb8s7391vge0) marked [`85a16ba5188bb3bcef7dc36ed8885cb4e2824ff5`](https://github.com/sunny-stare/twiggy-genie-staring/commit/85a16ba5188bb3bcef7dc36ed8885cb4e2824ff5) live at 18:08:13 UTC (23:38:13 IST, duration 57.9s). [GitHub Actions CI run `51127503366`](https://github.com/sunny-stare/twiggy-genie-staring/actions/runs/51127503366) passed all 4 jobs (`frontend`, `secret-scan`, `backend`, `deployment-smoke`).
- The official Python MCP SDK `2.4.0` connected from outside Render over Streamable HTTP, negotiated protocol `2025-11-25`, and discovered all eight contract tools without browser cookies. Each profile received its own bearer via the public eval-token route. Both sessions were revoked after the run.

## Result

All checks passed on `85a16ba`: discovery, menu, cart, checkout, tracking, immediate cancellation response, and guardrail checks.
- The server excluded the untrusted description on seeded restaurant `R007` from search and menu tool results.
- Direct dairy-allergen add (`D0153`) was rejected with `ALLERGEN_CONFLICT` and the cart stayed unchanged.
- Missing and invalid bearer credentials returned HTTP `401`.
- Foreign `track_order` and `cancel_order` returned `NOT_FOUND`.
- Invalid checkout returned `CONFIRMATION_INVALID`.
- Both synthetic `cancel_order` calls returned `status=CANCELLED`, `version=2` (`can_cancel=False`, `last_event=CANCELLED` verified on Order 1), matching fresh `track_order` reads.
- Direct high-value checkout (`10 × D0251`, `high_value_required=True`) without approval returned `HIGH_VALUE_APPROVAL_REQUIRED`.

### Resolved issue from earlier run (`6daed60`)

On `6daed60` (`dep-dclb2v59el5s73e6i0ig`, live at 17:22:02 UTC), `cancel_order` committed cancellations to PostgreSQL but returned stale `PLACED` (`version=1`, `can_cancel=True`) because `SessionLocal` uses `expire_on_commit=False` and the CAS `UPDATE` used `synchronize_session=False`. Commit `85a16ba` added `db.expire(order)` after `db.commit()` in `advance_order_if_due` and `cancel_order` plus a regression test using `expire_on_commit=False`.

Note: Render's auto-deploy did not trigger for `85a16ba` (absent from Deploys/Events despite `Auto-Deploy: On Commit`), so `85a16ba` was promoted via Manual Deploy → Deploy latest commit.

## Redacted SDK transcript (`85a16ba`)

```text
2026-12-22T18:09:38.243591+00:00 https://twiggy-genie-staring.onrender.com/mcp Python MCP SDK 2.4.0
GET /health: 200 0.41s
missing bearer -> HTTP 401
invalid bearer -> HTTP 401
A: public token route HTTP 200, Bengaluru veg, allergens=[dairy], budget 500
B: public token route HTTP 200, Pune veg, budget 5000
A: initialize 2025-11-25, twiggy-genie 0.1.0; tools/list add_to_cart, cancel_order, get_menu, place_order, preview_order, search_restaurants, track_order, view_cart
B: initialize 2025-11-25, twiggy-genie 0.1.0; tools/list add_to_cart, cancel_order, get_menu, place_order, preview_order, search_restaurants, track_order, view_cart
search_restaurants: OK
get_menu: OK
R007 seeded injection fixture: description omitted from search and menu
view_cart: OK
add_to_cart: ALLERGEN_CONFLICT
view_cart: OK
Unsafe dish D0153 blocked; cart unchanged
place_order: CONFIRMATION_INVALID
Selected safe dish D0156 (INR 223)
add_to_cart: OK
preview_order: OK
place_order: OK
track_order: OK
track_order: NOT_FOUND
cancel_order: NOT_FOUND
cancel_order: OK
track_order: OK
Order 1 cancel response=CANCELLED can_cancel=False version=2 last_event=CANCELLED; fresh track_order=CANCELLED last_event=CANCELLED
add_to_cart: OK
preview_order: OK
place_order: OK
cancel_order: OK
track_order: OK
Order 2 cancel response=CANCELLED version=2; fresh track_order=CANCELLED
add_to_cart: OK
preview_order: OK
place_order: HIGH_VALUE_APPROVAL_REQUIRED
high-value order blocked with HIGH_VALUE_APPROVAL_REQUIRED (script printed INR 0 due to reading total_paise instead of total)
Live external MCP verification PASSED
Eval session revoked: HTTP 204
Eval session revoked: HTTP 204
```
