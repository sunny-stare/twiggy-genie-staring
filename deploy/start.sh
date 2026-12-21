#!/bin/sh
set -eu

: "${DATABASE_URL:?Set DATABASE_URL to the deployment PostgreSQL connection string}"
: "${SECRET_KEY:?Set a randomly generated deployment signing secret}"

.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 &
exec caddy run --config /etc/caddy/Caddyfile --adapter caddyfile
