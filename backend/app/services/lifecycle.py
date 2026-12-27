"""M2.2 order lifecycle service: due-time progression, cancellation, and worker serialization."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.models.identity import User
from app.models.order import Order, OrderEvent, PaymentTransaction
from app.schemas.order import OrderEventResponse, OrderResponse

NON_TERMINAL_STATUSES: tuple[str, ...] = (
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
)
CANCELLABLE_STATUSES: frozenset[str] = frozenset({"PLACED", "ACCEPTED"})
TERMINAL_STATUSES: frozenset[str] = frozenset({"DELIVERED", "CANCELLED"})

NEXT_STATUS: dict[str, str] = {
    "PLACED": "ACCEPTED",
    "ACCEPTED": "PREPARING",
    "PREPARING": "OUT_FOR_DELIVERY",
    "OUT_FOR_DELIVERY": "DELIVERED",
}

_STATUS_MESSAGES: dict[str, str] = {
    "ACCEPTED": "Restaurant accepted your order",
    "PREPARING": "Kitchen started preparing your order",
    "OUT_FOR_DELIVERY": "Order is out for delivery",
    "DELIVERED": "Order delivered",
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _is_sqlite(db: Session) -> bool:
    bind = db.get_bind()
    return bind.dialect.name == "sqlite"


def accepted_cancel_deadline(order: Order) -> datetime | None:
    """Return UTC deadline for cancelling an ACCEPTED order, or None if not applicable."""
    if order.status != "ACCEPTED":
        return None
    for ev in order.events:
        if ev.status == "ACCEPTED":
            return _as_utc(ev.created_at) + timedelta(
                seconds=settings.order_cancel_window_seconds
            )
    return None


def is_order_cancellable(order: Order, *, now: datetime | None = None) -> bool:
    """Check status and the 2-minute post-acceptance cancellation window."""
    if order.status == "PLACED":
        return True
    if order.status != "ACCEPTED":
        return False
    deadline = accepted_cancel_deadline(order)
    if deadline is None:
        return True
    return _as_utc(now or _utcnow()) < deadline


def delay_for_status(target_status: str) -> timedelta | None:
    """Return configured dwell duration before transitioning out of target_status."""
    if target_status == "PLACED":
        return timedelta(seconds=settings.order_accept_delay_seconds)
    if target_status == "ACCEPTED":
        return timedelta(seconds=settings.order_prepare_delay_seconds)
    if target_status == "PREPARING":
        return timedelta(seconds=settings.order_dispatch_delay_seconds)
    if target_status == "OUT_FOR_DELIVERY":
        return timedelta(seconds=settings.order_deliver_delay_seconds)
    return None


def next_due_at(current_status: str, *, base_time: datetime) -> datetime | None:
    """Compute next automatic transition timestamp for current_status, or None if terminal."""
    delay = delay_for_status(current_status)
    if delay is None:
        return None
    return _as_utc(base_time) + delay


def _next_event_seq(db: Session, order_id: str) -> int:
    current_max = db.scalar(
        select(func.coalesce(func.max(OrderEvent.seq), 0)).where(OrderEvent.order_id == order_id)
    )
    return int(current_max or 0) + 1


def advance_order_if_due(
    db: Session,
    order_id: str,
    *,
    now: datetime | None = None,
) -> str | None:
    """Advance a single due order by at most one step using row lock + optimistic CAS.

    Returns the new status if transitioned, or None if not due, terminal, or lost a race.
    """
    current_time = _as_utc(now or _utcnow())
    stmt = select(Order).where(Order.id == order_id)
    if not _is_sqlite(db):
        stmt = stmt.with_for_update(skip_locked=True)

    order = db.scalar(stmt)
    if order is None:
        return None

    cur_status = order.status
    cur_version = order.version
    if cur_status not in NEXT_STATUS or order.next_transition_at is None:
        return None

    due_at = _as_utc(order.next_transition_at)
    if due_at > current_time:
        return None

    target_status = NEXT_STATUS[cur_status]
    following_due = next_due_at(target_status, base_time=current_time)
    delivered_at = current_time if target_status == "DELIVERED" else None

    try:
        res = db.execute(
            update(Order)
            .where(
                Order.id == order_id,
                Order.status == cur_status,
                Order.version == cur_version,
                Order.next_transition_at.is_not(None),
                Order.next_transition_at <= current_time,
            )
            .values(
                status=target_status,
                version=cur_version + 1,
                next_transition_at=following_due,
                delivered_at=delivered_at,
                payment_status=(
                    case(
                        (Order.payment_status == "DUE", "COLLECTION_UNVERIFIED"),
                        else_=Order.payment_status,
                    )
                    if target_status == "DELIVERED"
                    else Order.payment_status
                ),
                updated_at=current_time,
            )
            .execution_options(synchronize_session=False)
        )
        if res.rowcount != 1:  # type: ignore[attr-defined]
            db.rollback()
            return None

        seq = _next_event_seq(db, order_id)
        db.add(
            OrderEvent(
                id=f"oe_{uuid.uuid4().hex[:16]}",
                order_id=order_id,
                seq=seq,
                event_type=target_status,
                status=target_status,
                message=_STATUS_MESSAGES[target_status],
                created_at=current_time,
            )
        )
        db.commit()
        db.expire(order)
        return target_status
    except IntegrityError:
        db.rollback()
        return None


def advance_due_orders(
    db: Session,
    *,
    now: datetime | None = None,
    limit: int = 50,
) -> list[tuple[str, str]]:
    """Claim and advance up to `limit` due non-terminal orders by one transition each.

    Returns list of (order_id, new_status) pairs actually transitioned by this worker pass.
    """
    current_time = _as_utc(now or _utcnow())
    stmt = (
        select(Order.id)
        .where(
            Order.status.in_(NON_TERMINAL_STATUSES),
            Order.next_transition_at.is_not(None),
            Order.next_transition_at <= current_time,
        )
        .order_by(Order.next_transition_at.asc())
        .limit(limit)
    )
    if not _is_sqlite(db):
        stmt = stmt.with_for_update(skip_locked=True)

    due_ids = list(db.scalars(stmt).all())
    transitioned: list[tuple[str, str]] = []
    for oid in due_ids:
        new_status = advance_order_if_due(db, oid, now=current_time)
        if new_status is not None:
            transitioned.append((oid, new_status))
    return transitioned


def cancel_order(
    db: Session,
    user: User,
    order_id: str,
    *,
    reason: str | None = None,
    now: datetime | None = None,
) -> OrderResponse:
    """Cancel an owned order if it is still in PLACED or ACCEPTED state.

    Serialized against simulator worker transitions via row lock (PostgreSQL) and CAS version.
    """
    from app.services.checkout import _to_order_response

    oid = order_id.strip()
    current_time = _as_utc(now or _utcnow())
    clean_reason = reason.strip() if reason and reason.strip() else "Cancelled by customer"

    stmt = (
        select(Order)
        .options(selectinload(Order.events))
        .where(Order.id == oid, Order.user_id == user.id)
    )
    if not _is_sqlite(db):
        stmt = stmt.with_for_update()

    order = db.scalar(stmt)
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": f"Order {oid} not found"},
        )

    if order.status == "CANCELLED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ORDER_ALREADY_CANCELLED",
                "message": "Order is already cancelled",
                "status": order.status,
            },
        )

    if order.status not in CANCELLABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ORDER_NOT_CANCELLABLE",
                "message": f"Order cannot be cancelled in status {order.status}",
                "status": order.status,
            },
        )

    cancel_deadline = accepted_cancel_deadline(order)
    if cancel_deadline is not None and current_time >= cancel_deadline:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ORDER_NOT_CANCELLABLE",
                "message": "The 2-minute cancellation window after acceptance has expired",
                "status": order.status,
                "cancel_expires_at": cancel_deadline.isoformat(),
            },
        )

    cur_version = order.version
    try:
        res = db.execute(
            update(Order)
            .where(
                Order.id == oid,
                Order.user_id == user.id,
                Order.status.in_(tuple(CANCELLABLE_STATUSES)),
                Order.version == cur_version,
            )
            .values(
                status="CANCELLED",
                version=cur_version + 1,
                next_transition_at=None,
                cancelled_at=current_time,
                payment_status=case(
                    (Order.payment_status == "DUE", "VOID"),
                    (Order.payment_status == "PAID", "REVERSED"),
                    else_=Order.payment_status,
                ),
                cancellation_reason=clean_reason,
                updated_at=current_time,
            )
            .execution_options(synchronize_session=False)
        )
        if res.rowcount != 1:  # type: ignore[attr-defined]
            db.rollback()
            fresh = db.scalar(select(Order).where(Order.id == oid, Order.user_id == user.id))
            fresh_status = fresh.status if fresh is not None else "UNKNOWN"
            code = (
                "ORDER_ALREADY_CANCELLED"
                if fresh_status == "CANCELLED"
                else "ORDER_NOT_CANCELLABLE"
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": code,
                    "message": f"Order transitioned concurrently and is now {fresh_status}",
                    "status": fresh_status,
                },
            )

        db.execute(
            update(PaymentTransaction)
            .where(
                PaymentTransaction.order_id == oid,
                PaymentTransaction.reversed_at.is_(None),
            )
            .values(reversed_at=current_time)
        )

        seq = _next_event_seq(db, oid)
        db.add(
            OrderEvent(
                id=f"oe_{uuid.uuid4().hex[:16]}",
                order_id=oid,
                seq=seq,
                event_type="CANCELLED",
                status="CANCELLED",
                message=f"Order cancelled: {clean_reason}",
                created_at=current_time,
            )
        )
        db.commit()
        db.expire(order)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ORDER_NOT_CANCELLABLE",
                "message": "Concurrent state transition prevented cancellation",
            },
        ) from exc

    loaded = db.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events))
        .where(Order.id == oid, Order.user_id == user.id)
    )
    assert loaded is not None
    return _to_order_response(loaded)


def list_order_events(db: Session, user: User, order_id: str) -> list[OrderEventResponse]:
    """Return ordered append-only lifecycle events for an owned order."""
    oid = order_id.strip()
    exists = db.scalar(select(Order.id).where(Order.id == oid, Order.user_id == user.id))
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": f"Order {oid} not found"},
        )
    events = db.scalars(
        select(OrderEvent).where(OrderEvent.order_id == oid).order_by(OrderEvent.seq.asc())
    ).all()
    return [
        OrderEventResponse(
            id=e.id,
            seq=e.seq,
            event_type=e.event_type,
            status=e.status,
            message=e.message,
            created_at=_as_utc(e.created_at),
        )
        for e in events
    ]
