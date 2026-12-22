"""FastAPI application entrypoint with health, M1.1 identity API, and /mcp prototype."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Annotated, Any

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from app.api.auth import current_user_session
from app.api.auth import router as auth_router
from app.api.cart import router as cart_router
from app.api.discovery import router as discovery_router
from app.api.orders import router as orders_router
from app.core.config import settings
from app.core.database import SessionLocal
from app.mcp.registry import REQUIRED_TOOLS, prototype_ping
from app.models.identity import User, UserSession
from app.services.lifecycle import advance_due_orders

logger = logging.getLogger(__name__)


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
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(discovery_router)
app.include_router(cart_router)
app.include_router(orders_router)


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


@app.get("/mcp")
def mcp_info(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
) -> dict[str, Any]:
    """Authenticated /mcp prototype discovery endpoint (Streamable HTTP MCP SDK wired in M2.3)."""
    user, _ = us
    return {
        "protocol": "mcp",
        "path": settings.mcp_path,
        "tools": list(REQUIRED_TOOLS),
        "probe": prototype_ping(owner_id=user.id),
    }
