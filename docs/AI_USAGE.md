# AI Usage Log

Public log of AI-assisted planning, coding, and verification work. No private prompts, secrets, or unredacted traces.

| Date | Tool / Model | Task | Contribution | Human Verification | Commit |
|---|---|---|---|---|---|
| 2026-12-21 | Antigravity (Gemini Helium) | M0.1–M0.3 scaffold | Verified dataset SHA-256, created folder structure, initialized git repo, drafted docs, `.gitignore`, `.env.example`, contract baseline, dataset audit, backend/MCP/CI scaffold | Verified & pushed | `9f67375` |
| 2026-12-21 | Antigravity (Gemini Helium) | M1.1–M1.2 implementation | SQLAlchemy models, Alembic `0001`, Argon2id auth/session API, transactional catalogue seeder, 11 pytest tests | Local checks passed (`ruff` 0, `pytest` 11/11) | pending |
| 2026-12-21 | Codex | Day 1 operations and evidence | Prepared deployment image and smoke checks, inspected remote CI results, and added three provider probes and deployment instructions | Owner review pending | Working tree |
| 2026-12-22 | Antigravity (Gemini Helium) | M1.3 discovery and policy | Implemented deterministic policy engine (diet, 7 allergens + aliases, unknown/contradictory metadata, closed fixture, Haversine ETA, strict/inclusive price bounds), discovery/menu service and REST routes, 20 new tests | Local checks passed (`ruff` 0, `mypy` 0, `pytest` 32/32) | pending |
