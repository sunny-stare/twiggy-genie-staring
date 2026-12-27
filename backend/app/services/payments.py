"""Atomic simulated payments. Amounts come exclusively from server order state."""

import uuid
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import ColumnElement, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.identity import User
from app.models.order import Order, OrderEvent, PaymentTransaction
from app.schemas.order import PlaceOrderRequest
from app.services import checkout, lifecycle
from app.services.policy import paise_to_rupees_value


def _receipt(
    db: Session, user: User, transaction: PaymentTransaction
) -> dict[str, object]:
    return {
        "id": transaction.id,
        "source": transaction.source,
        "status": "SUCCEEDED" if transaction.reversed_at is None else "REVERSED",
        "amount": paise_to_rupees_value(transaction.amount_paise),
        "created_at": transaction.created_at,
        "reversed_at": transaction.reversed_at,
        "order": checkout.get_order(db, user, transaction.order_id),
    }


def _find_transaction(
    db: Session, user: User, predicate: ColumnElement[bool]
) -> PaymentTransaction | None:
    return db.scalar(
        select(PaymentTransaction)
        .join(Order, PaymentTransaction.order_id == Order.id)
        .where(Order.user_id == user.id, predicate)
        .execution_options(populate_existing=True)
    )


def get_transaction(db: Session, user: User, order_id: str) -> dict[str, object]:
    transaction = _find_transaction(db, user, Order.id == order_id)
    if transaction is None:
        raise HTTPException(404, "Transaction not found")
    return _receipt(db, user, transaction)


def confirm_cart(db: Session, user: User, confirmation_id: str) -> dict[str, object]:
    confirmation_id = confirmation_id.strip()
    existing = _find_transaction(db, user, Order.confirmation_id == confirmation_id)
    if existing is not None and existing.source == "CART":
        return _receipt(db, user, existing)
    try:
        order = checkout.place_order(
            db, user, PlaceOrderRequest(confirmation_id=confirmation_id), simulated_payment=True
        )
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        db.rollback()
        existing = _find_transaction(db, user, Order.confirmation_id == confirmation_id)
        if existing is not None and existing.source == "CART":
            return _receipt(db, user, existing)
        raise
    return get_transaction(db, user, order.id)


def confirm_order(db: Session, user: User, order_id: str) -> dict[str, object]:
    order = db.scalar(
        select(Order).where(Order.id == order_id, Order.user_id == user.id)
        .with_for_update().execution_options(populate_existing=True)
    )
    if order is None:
        raise HTTPException(404, "Order not found")
    existing = _find_transaction(db, user, Order.id == order_id)
    if existing is not None and existing.source == "POD":
        return _receipt(db, user, existing)

    now = datetime.now(UTC)
    try:
        changed_id = db.scalar(
            update(Order)
            .where(
                Order.id == order_id,
                Order.version == order.version,
                Order.group_order_id.is_(None),
                Order.payment_method == "PAY_ON_DELIVERY",
                Order.payment_status == "DUE",
                Order.status.in_(checkout.PAYABLE_ORDER_STATUSES),
                Order.total_paise > 0,
            )
            .values(
                payment_method="SIMULATED_ONLINE",
                payment_status="PAID",
                version=Order.version + 1,
                updated_at=now,
            )
            .returning(Order.id)
        )
        if changed_id is None:
            db.rollback()
            existing = _find_transaction(db, user, Order.id == order_id)
            if existing is not None and existing.source == "POD":
                return _receipt(db, user, existing)
            raise HTTPException(409, detail={
                "code": "PAYMENT_NOT_AVAILABLE",
                "message": "This order is no longer eligible for online payment.",
            })
        db.add(PaymentTransaction(
            order_id=order_id,
            id=f"txn_{uuid.uuid4().hex}",
            source="POD",
            amount_paise=order.total_paise,
            created_at=now,
        ))
        db.add(OrderEvent(
            id=f"oe_{uuid.uuid4().hex[:16]}",
            order_id=order_id,
            seq=lifecycle._next_event_seq(db, order_id),
            event_type="PAYMENT",
            status=order.status,
            message="Simulated payment completed.",
            created_at=now,
        ))
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = _find_transaction(db, user, Order.id == order_id)
        if existing is not None and existing.source == "POD":
            return _receipt(db, user, existing)
        raise
    return get_transaction(db, user, order_id)
