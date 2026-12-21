# Project Status Ledger

## Latest Handoff

```text
Contest day / date / timezone / stage / owner / status
Day 1 / 2026-12-21 / IST (+05:30) / M0.1-M0.3 / Sunny / Active

Repository URL / branch / commit / deployed revision
https://github.com/sunny-stare/twiggy-genie-staring.git / main / M0 pushed (9f67375), M1.1–M1.2 pushing / not deployed

Inputs verified and decisions made
- Dataset zip SHA-256 verified: c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f
- Local toolchain: git 2.48.1, Python 3.11.9, Node v22.14.0, uv 0.13.13
- Blocker noted: Docker not installed on local Windows host; docker-compose.yml provided for CI/Linux/reviewer parity.

Completed work and affected interfaces or migrations
- Folder structure created, dataset extracted to data/raw/twiggy_genie_v1/
- .gitignore, .env.example, .pre-commit-config.yaml, README.md, ARCHITECTURE.md, docs/AI_USAGE.md
- contracts/mcp_tools.json frozen baseline

Known defects, unverified claims, blockers, owner and recovery action
- Docker unavailable locally -> install Docker Desktop or use local PostgreSQL 16 / Neon for DB integration tests.
- M0.4 AWS/hosting & LLM provider probe pending owner credentials.

Engineering status / interview status
M0.1 Active / Interview pending
```

## Stage Matrix

| Stage | Status | Notes |
|---|---|---|
| M0.1 Release owner | Verified | Repo pushed to GitHub (`main`), `.gitignore`, `.pre-commit-config.yaml`, CI gitleaks, docs created |
| M0.2 Data & QA | Verified | `audit_dataset.py` passed; 120 restaurants, 3,000 dishes, 40 intents, 0 errors; manifest saved |
| M0.3 Platform | Verified (local) | FastAPI + `/api/eval/token` + `/mcp` prototype, contract test, `ruff` + `pytest`, frontend `vite build` |
| M0.4 Operations | Blocked | Needs owner AWS/hosting & LLM credentials |
| M1.1 Identity | Verified (SQLite tests) | Models, Alembic `0001`, Argon2id signup/login/logout, DB-backed sessions & revocation, `/api/eval/token`, `/api/profile` |
| M1.2 Catalogue | Verified (SQLite tests) | Models, Alembic `0001`, transactional idempotent `seed_catalogue.py` preserving user state |
| M1.3–M5 | Pending | Scheduled Days 2–5 |
