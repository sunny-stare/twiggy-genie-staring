FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/src ./src
RUN npm run build

FROM caddy:2 AS proxy
FROM python:3.11-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
COPY --from=proxy /usr/bin/caddy /usr/bin/caddy
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY backend/app ./app
COPY backend/alembic ./alembic
COPY backend/alembic.ini ./
COPY --from=frontend /build/dist /srv
COPY deploy/caddy/Caddyfile /etc/caddy/Caddyfile
COPY deploy/start.sh /app/start.sh
ENV APP_ENV=production PORT=8080
EXPOSE 8080
CMD ["sh", "/app/start.sh"]
