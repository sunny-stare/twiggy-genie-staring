"""FastAPI application entrypoint with health, M1.1 identity API, and /mcp prototype."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, MutableMapping
from contextlib import asynccontextmanager, suppress
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session
from starlette.responses import Response

from app.api.agent import router as agent_router
from app.api.auth import current_user_session
from app.api.auth import router as auth_router
from app.api.cart import router as cart_router
from app.api.discovery import router as discovery_router
from app.api.groups import router as groups_router
from app.api.mcp_oauth import current_mcp_session
from app.api.mcp_oauth import router as mcp_oauth_router
from app.api.orders import router as orders_router
from app.api.payments import router as payments_router
from app.api.preferences import router as preferences_router
from app.core.config import settings
from app.core.database import SessionLocal, get_db
from app.core.rate_limit import SlidingWindowRateLimiter
from app.mcp.registry import REQUIRED_TOOLS, prototype_ping
from app.mcp.server import (
    get_session_manager,
    mcp_request_context,
    mcp_session_manager_lifespan,
    mcp_transport_guard,
)
from app.models.identity import User, UserSession
from app.services.lifecycle import advance_due_orders

logger = logging.getLogger(__name__)
_mcp_minute_limiter = SlidingWindowRateLimiter(settings.mcp_rate_limit_per_min, 60.0)
_mcp_burst_limiter = SlidingWindowRateLimiter(settings.mcp_rate_limit_burst_10s, 10.0)


def reset_mcp_limiters() -> None:
    """Clear per-user /mcp rate-limiter state (used by tests)."""
    _mcp_minute_limiter.reset()
    _mcp_burst_limiter.reset()


def _check_mcp_rate_limit(user_id: str) -> int:
    """Enforce generous per-user burst + sustained limits; return Retry-After seconds or 0."""
    # Sync limit if runtime settings changed (e.g., tests or config overrides).
    _mcp_burst_limiter.limit = settings.mcp_rate_limit_burst_10s
    _mcp_minute_limiter.limit = settings.mcp_rate_limit_per_min
    allowed, retry_after = _mcp_burst_limiter.check(user_id)
    if not allowed:
        return retry_after
    allowed, retry_after = _mcp_minute_limiter.check(user_id)
    if not allowed:
        return retry_after
    return 0


async def _lifecycle_worker_loop() -> None:
    """Poll due orders periodically and advance them one serialized step at a time."""
    while True:
        try:
            await asyncio.sleep(settings.lifecycle_worker_poll_seconds)
            with SessionLocal() as db:
                transitioned = await asyncio.to_thread(advance_due_orders, db)
                if transitioned:
                    logger.info("Lifecycle worker advanced %d order(s)", len(transitioned))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Lifecycle worker tick failed")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    task: asyncio.Task[None] | None = None
    async with mcp_session_manager_lifespan():
        if settings.lifecycle_worker_enabled and settings.app_env != "test":
            task = asyncio.create_task(_lifecycle_worker_loop())
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task


app = FastAPI(title="Twiggy Genie API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=[
        "Authorization", "Content-Type", "Last-Event-ID", "MCP-Protocol-Version", "Mcp-Session-Id",
    ],
)

app.include_router(auth_router)
app.include_router(discovery_router)
app.include_router(cart_router)
app.include_router(orders_router)
app.include_router(payments_router)
app.include_router(groups_router)
app.include_router(preferences_router)
app.include_router(agent_router)
app.include_router(mcp_oauth_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": "0.1.0"}


@app.get("/api/ops/stream", include_in_schema=False)
async def stream_probe(
    _session: Annotated[tuple[User, UserSession], Depends(current_user_session)],
) -> StreamingResponse:
    """Emit two synthetic events so deployment checks can detect proxy buffering."""

    async def events() -> AsyncIterator[str]:
        yield 'data: {"probe":"start"}\n\n'
        await asyncio.sleep(1)
        yield 'data: {"probe":"done"}\n\n'

    return StreamingResponse(events(), media_type="text/event-stream")


async def _dispatch_mcp_asgi(request: Request, db: Session, user_id: str) -> Response:
    """Invoke the stateless MCP Streamable HTTP session manager inside authenticated context."""
    messages: list[dict[str, Any]] = []
    body_sent = False
    raw_body = await request.body()

    async def receive() -> dict[str, Any]:
        nonlocal body_sent
        if not body_sent:
            body_sent = True
            return {"type": "http.request", "body": raw_body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: MutableMapping[str, Any]) -> None:
        messages.append(dict(message))

    async with mcp_request_context(db, user_id):
        await get_session_manager().handle_request(request.scope, receive, send)

    status_code = 200
    headers: dict[str, str] = {}
    body_parts: list[bytes] = []
    for msg in messages:
        if msg["type"] == "http.response.start":
            status_code = int(msg["status"])
            for k, v in msg.get("headers", []):
                key = k.decode("latin-1")
                if key.lower() != "content-length":
                    headers[key] = v.decode("latin-1")
        elif msg["type"] == "http.response.body":
            chunk = msg.get("body", b"")
            if chunk:
                body_parts.append(chunk)
    return Response(content=b"".join(body_parts), status_code=status_code, headers=headers)


@app.api_route("/mcp", methods=["GET", "POST", "DELETE"])
async def mcp_endpoint(
    request: Request,
    us: Annotated[tuple[User, UserSession], Depends(current_mcp_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    """Authenticated Streamable HTTP MCP endpoint (/mcp) with JSON discovery fallback on GET."""
    user, _ = us
    retry_after = _check_mcp_rate_limit(user.id)
    if retry_after > 0:
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            content={
                "detail": {
                    "code": "RATE_LIMITED",
                    "message": "MCP per-user request limit reached; retry shortly.",
                    "retry_after_seconds": retry_after,
                }
            },
        )
    accept = request.headers.get("accept", "").lower()
    if request.method == "GET" and "text/event-stream" not in accept:
        rejected = await mcp_transport_guard.validate_request(request, is_post=False)
        if rejected is not None:
            return rejected
        return JSONResponse(
            {
                "protocol": "mcp",
                "transport": "streamable-http",
                "path": settings.mcp_path,
                "tools": list(REQUIRED_TOOLS),
                "probe": prototype_ping(owner_id=user.id),
            }
        )
    return await _dispatch_mcp_asgi(request, db, user.id)
