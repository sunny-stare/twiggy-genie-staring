#!/bin/sh
set -eu

: "${DATABASE_URL:?Set DATABASE_URL to the deployment PostgreSQL connection string}"
: "${SECRET_KEY:?Set a randomly generated deployment signing secret}"

export MCP_INTERNAL_URL="${MCP_INTERNAL_URL:-http://127.0.0.1:8000/mcp}"

.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1 &
exec caddy run --config /etc/caddy/Caddyfile --adapter caddyfile
