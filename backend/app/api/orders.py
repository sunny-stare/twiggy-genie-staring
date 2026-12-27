"""M2.1/M4.2 REST routes: checkout preview, approval, orders, events, SSE stream."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from time import monotonic
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.auth import current_user_session
from app.core.database import SessionLocal, get_db
from app.models.identity import User, UserSession
from app.schemas.order import (
    CancelOrderRequest,
    OrderEventResponse,
    OrderResponse,
    PlaceOrderRequest,
    PreviewOrderRequest,
    PreviewOrderResponse,
)
from app.services import checkout as checkout_svc
from app.services import lifecycle as lifecycle_svc
from app.services import stream_signals

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("/preview", response_model=PreviewOrderResponse, status_code=status.HTTP_201_CREATED)
def preview_order(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    req: PreviewOrderRequest | None = None,
    db: Session = Depends(get_db),  # noqa: B008
) -> PreviewOrderResponse:
    user, _ = us
    return checkout_svc.create_preview(db, user, req or PreviewOrderRequest())


@router.post("/confirmations/{confirmation_id}/approve", response_model=PreviewOrderResponse)
def approve_high_value_order(
    confirmation_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> PreviewOrderResponse:
    user, _ = us
    return checkout_svc.approve_high_value(db, user, confirmation_id)


@router.post("", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def place_order(
    req: PlaceOrderRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> OrderResponse:
    user, _ = us
    return checkout_svc.place_order(db, user, req)


@router.get("", response_model=list[OrderResponse])
def list_orders(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> list[OrderResponse]:
    user, _ = us
    return checkout_svc.list_orders(db, user)


@router.get("/{order_id}", response_model=OrderResponse)
def get_order(
    order_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> OrderResponse:
    user, _ = us
    return checkout_svc.get_order(db, user, order_id)


@router.get("/{order_id}/events", response_model=list[OrderEventResponse])
def list_order_events(
    order_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> list[OrderEventResponse]:
    user, _ = us
    return lifecycle_svc.list_order_events(db, user, order_id)


@router.get("/{order_id}/stream")
async def stream_order_events(
    order_id: str,
    request: Request,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
    after_seq: int = Query(default=0, ge=0),
    max_seconds: int = Query(default=25, ge=0, le=60),
) -> StreamingResponse:
    """Stream owner-scoped persisted order events over SSE with monotonic seq IDs."""
    user, user_session = us
    user_id = user.id
    session_id = user_session.id
    initial_order = checkout_svc.get_order(db, user, order_id)
    initial_events = lifecycle_svc.list_order_events(db, user, order_id)
    bind = db.get_bind()
    # Release request-scoped DB session before holding the long-lived SSE stream open.
    db.close()

    def _poll_order_sync() -> tuple[bool, OrderResponse | None, list[OrderEventResponse]]:
        with SessionLocal(bind=bind) as poll_db:
            sess = poll_db.get(UserSession, session_id)
            if sess is None or sess.revoked_at is not None:
                return False, None, []
            owner = poll_db.get(User, user_id)
            if owner is None:
                return False, None, []
            cur_order = checkout_svc.get_order(poll_db, owner, order_id)
            cur_events = lifecycle_svc.list_order_events(poll_db, owner, order_id)
            return True, cur_order, cur_events

    async def event_generator() -> AsyncIterator[str]:
        last_seq = after_seq
        snap = initial_order.model_dump(mode="json")
        yield f"event: snapshot\ndata: {json.dumps(snap)}\n\n"
        for ev in initial_events:
            if ev.seq > last_seq:
                last_seq = ev.seq
                payload = json.dumps(ev.model_dump(mode="json"))
                yield f"id: {ev.seq}\nevent: order_event\ndata: {payload}\n\n"

        if initial_order.status in lifecycle_svc.TERMINAL_STATUSES:
            yield 'event: done\ndata: {"reason":"terminal"}\n\n'
            return

        revoked_event = stream_signals.subscribe_session_revocation(session_id)
        try:
            deadline = monotonic() + max_seconds
            while monotonic() < deadline:
                if await request.is_disconnected():
                    return
                if revoked_event.is_set():
                    yield 'event: done\ndata: {"reason":"unauthorized"}\n\n'
                    return
                try:
                    await asyncio.wait_for(revoked_event.wait(), timeout=1.0)
                    yield 'event: done\ndata: {"reason":"unauthorized"}\n\n'
                    return
                except TimeoutError:
                    pass
                ok, current_order, current_events = await asyncio.to_thread(_poll_order_sync)
                if not ok or current_order is None:
                    yield 'event: done\ndata: {"reason":"unauthorized"}\n\n'
                    return
                emitted = False
                for ev in current_events:
                    if ev.seq > last_seq:
                        last_seq = ev.seq
                        emitted = True
                        payload = json.dumps(ev.model_dump(mode="json"))
                        yield f"id: {ev.seq}\nevent: order_event\ndata: {payload}\n\n"
                if emitted or current_order.status in lifecycle_svc.TERMINAL_STATUSES:
                    snap = current_order.model_dump(mode="json")
                    yield f"event: snapshot\ndata: {json.dumps(snap)}\n\n"
                if current_order.status in lifecycle_svc.TERMINAL_STATUSES:
                    yield 'event: done\ndata: {"reason":"terminal"}\n\n'
                    return

            yield 'event: done\ndata: {"reason":"reconnect"}\n\n'
        finally:
            stream_signals.unsubscribe_session_revocation(session_id, revoked_event)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{order_id}/cancel", response_model=OrderResponse)
def cancel_order(
    order_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    req: CancelOrderRequest | None = None,
    db: Session = Depends(get_db),  # noqa: B008
) -> OrderResponse:
    user, _ = us
    return lifecycle_svc.cancel_order(
        db,
        user,
        order_id,
        reason=req.reason if req is not None else None,
    )
