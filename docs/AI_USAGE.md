# AI Usage Log

Public log of AI-assisted planning, coding, and verification work. No private prompts, secrets, or unredacted traces.

| Date | Tool / Model | Task | Contribution | Human Verification | Commit |
|---|---|---|---|---|---|
| 2026-12-21 | Antigravity (Gemini Helium) | M0.1–M0.3 scaffold | Verified dataset SHA-256, created folder structure, initialized git repo, drafted docs, `.gitignore`, `.env.example`, contract baseline, dataset audit, backend/MCP/CI scaffold | Verified & pushed | `9f67375` |
| 2026-12-21 | Antigravity (Gemini Helium) | M1.1–M1.2 implementation | SQLAlchemy models, Alembic `0001`, Argon2id auth/session API, transactional catalogue seeder, 11 pytest tests | Local checks passed (`ruff` 0, `pytest` 11/11) | `c0a9d5f` |
| 2026-12-21 | Codex | Day 1 operations and evidence | Prepared deployment image and smoke checks, inspected remote CI results, and added three provider probes and deployment instructions | Verified in CI run `50867560022` | `57f5656` |
| 2026-12-22 | Antigravity (Gemini Helium) | M1.3 discovery and policy | Implemented deterministic policy engine (diet, 7 allergens + aliases, unknown/contradictory metadata, closed fixture, Haversine ETA, strict/inclusive price bounds), discovery/menu service and REST routes, 20 new tests | CI run `50998098843` passed (`ruff` 0, `mypy` 0, `pytest` 32/32) | `349d018` |
| 2026-12-22 | Antigravity (Gemini Helium) | Day 1 closeout documentation | Recorded official unlock comparison, dataset redistribution policy decision per plan Section 5, Render Free idle wake measurement, and honest M0 engineering/rehearsal status | Pending owner review and M0 rehearsal | pending |
| 2026-12-22 | Antigravity (Gemini Helium) | M1.4 cart implementation | Added `Cart` and `CartItem` ORM models, Alembic `0002_cart`, cart schemas/service/REST routes (`/api/cart*`), independent write-time policy checks, server-side repricing, spending authority enforcement, atomic swap, optimistic version locking, and 9 integration/concurrency tests | Local checks passed (`ruff` 0, `mypy` 0, `pytest` 41/41, Alembic round-trip passed) | pending |
