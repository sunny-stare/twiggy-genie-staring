"""M5.1 database invariant verifier (SQLite and PostgreSQL compatible)."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from typing import Any

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.agent import AgentSession
from app.models.cart import Cart, CartItem
from app.models.catalogue import Dish, Restaurant
from app.models.identity import User, UserSession
from app.models.order import Order, OrderConfirmation, OrderEvent, OrderItem

TERMINAL_STATUSES = frozenset({"DELIVERED", "CANCELLED"})


def _get_alembic_revision(db: Session) -> str | None:
    try:
        row = db.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).fetchone()
        return str(row[0]) if row and row[0] is not None else None
    except Exception:
        return None


def _count(db: Session, model: type[Any]) -> int:
    return int(db.scalar(select(func.count()).select_from(model)) or 0)


def verify_database_invariants(db: Session) -> dict[str, Any]:
    """Check core commerce, confirmation, lifecycle, and cart invariants.

    Returns a structured dict with ok, alembic_revision, row_counts, and violations.
    """
    violations: list[dict[str, Any]] = []

    row_counts = {
        "users": _count(db, User),
        "user_sessions": _count(db, UserSession),
        "restaurants": _count(db, Restaurant),
        "dishes": _count(db, Dish),
        "carts": _count(db, Cart),
        "cart_items": _count(db, CartItem),
        "order_confirmations": _count(db, OrderConfirmation),
        "orders": _count(db, Order),
        "order_items": _count(db, OrderItem),
        "order_events": _count(db, OrderEvent),
        "agent_sessions": _count(db, AgentSession),
    }

    orders = list(db.scalars(select(Order)).all())
    order_items = list(db.scalars(select(OrderItem)).all())
    order_events = list(db.scalars(select(OrderEvent)).all())
    confirmations = list(db.scalars(select(OrderConfirmation)).all())
    carts = list(db.scalars(select(Cart)).all())
    cart_items = list(db.scalars(select(CartItem)).all())

    items_by_order: dict[str, list[OrderItem]] = defaultdict(list)
    for item in order_items:
        items_by_order[item.order_id].append(item)

    events_by_order: dict[str, list[OrderEvent]] = defaultdict(list)
    for ev in order_events:
        events_by_order[ev.order_id].append(ev)

    confs_by_id: dict[str, OrderConfirmation] = {c.id: c for c in confirmations}
    orders_by_conf: dict[str, list[Order]] = defaultdict(list)

    for order in orders:
        orders_by_conf[order.confirmation_id].append(order)

        o_items = items_by_order.get(order.id, [])
        if not o_items:
            violations.append(
                {
                    "check": "orders_have_items",
                    "order_id": order.id,
                    "detail": "Order has zero OrderItem rows",
                }
            )
        else:
            items_sum = sum(i.line_total_paise for i in o_items)
            expected_total = items_sum + sum((
                order.delivery_fee_paise or 0,
                order.platform_fee_paise or 0,
                order.tax_paise or 0,
            ))
            if items_sum != order.subtotal_paise or expected_total != order.total_paise:
                violations.append(
                    {
                        "check": "order_totals_match_items",
                        "order_id": order.id,
                        "detail": (
                            f"Order total_paise={order.total_paise}, "
                            f"subtotal_paise={order.subtotal_paise}, items_sum={items_sum}, "
                            f"expected_total={expected_total}"
                        ),
                    }
                )

        o_events = sorted(events_by_order.get(order.id, []), key=lambda e: e.seq)
        if not o_events:
            violations.append(
                {
                    "check": "orders_have_events",
                    "order_id": order.id,
                    "detail": "Order has zero OrderEvent rows",
                }
            )
        else:
            seqs = [e.seq for e in o_events]
            expected_seqs = list(range(1, len(o_events) + 1))
            if seqs != expected_seqs:
                violations.append(
                    {
                        "check": "order_event_seq_contiguous",
                        "order_id": order.id,
                        "detail": f"Expected seq {expected_seqs}, got {seqs}",
                    }
                )
            last_ev = o_events[-1]
            if last_ev.status != order.status:
                violations.append(
                    {
                        "check": "order_status_matches_last_event",
                        "order_id": order.id,
                        "detail": (
                        f"Order status={order.status}, "
                        f"last event status={last_ev.status}"
                    ),
                    }
                )

        if order.status in TERMINAL_STATUSES and order.next_transition_at is not None:
            violations.append(
                {
                    "check": "terminal_orders_no_next_transition",
                    "order_id": order.id,
                    "detail": (
                        f"Terminal order ({order.status}) still has next_transition_at="
                        f"{order.next_transition_at}"
                    ),
                }
            )
        if order.status not in TERMINAL_STATUSES and order.next_transition_at is None:
            violations.append(
                {
                    "check": "non_terminal_orders_have_next_transition",
                    "order_id": order.id,
                    "detail": f"Non-terminal order ({order.status}) missing next_transition_at",
                }
            )

        conf = confs_by_id.get(order.confirmation_id)
        if conf is None:
            violations.append(
                {
                    "check": "orders_reference_valid_confirmation",
                    "order_id": order.id,
                    "detail": f"Missing OrderConfirmation {order.confirmation_id}",
                }
            )
        elif conf.user_id != order.user_id or conf.status != "consumed":
            violations.append(
                {
                    "check": "orders_reference_valid_confirmation",
                    "order_id": order.id,
                    "detail": (
                        f"Confirmation {conf.id} owner/status mismatch: "
                        f"user_id={conf.user_id} (order={order.user_id}), status={conf.status}"
                    ),
                }
            )

    for conf_id, linked_orders in orders_by_conf.items():
        if len(linked_orders) > 1:
            violations.append(
                {
                    "check": "no_duplicate_confirmation_ids_in_orders",
                    "confirmation_id": conf_id,
                    "detail": f"Confirmation linked to {len(linked_orders)} orders",
                }
            )

    for conf in confirmations:
        if conf.status == "consumed" and len(orders_by_conf.get(conf.id, [])) != 1:
            violations.append(
                {
                    "check": "consumed_confirmations_have_orders",
                    "confirmation_id": conf.id,
                    "detail": (
                        f"Consumed confirmation linked to {len(orders_by_conf.get(conf.id, []))} "
                        "orders"
                    ),
                }
            )

    restaurant_ids = set(db.scalars(select(Restaurant.id)).all())
    for cart in carts:
        if cart.restaurant_id is not None and cart.restaurant_id not in restaurant_ids:
            violations.append(
                {
                    "check": "carts_reference_valid_restaurant",
                    "cart_id": cart.id,
                    "detail": f"Cart references missing restaurant {cart.restaurant_id}",
                }
            )

    dish_ids = set(db.scalars(select(Dish.id)).all())
    for ci in cart_items:
        if ci.dish_id not in dish_ids:
            violations.append(
                {
                    "check": "cart_items_reference_valid_dish",
                    "cart_item_id": ci.id,
                    "detail": f"CartItem references missing dish {ci.dish_id}",
                }
            )

    return {
        "ok": len(violations) == 0,
        "alembic_revision": _get_alembic_revision(db),
        "row_counts": row_counts,
        "violation_count": len(violations),
        "violations": violations,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Twiggy Genie database invariants.")
    parser.add_argument(
        "--database-url",
        default=settings.database_url,
        help="SQLAlchemy database URL (defaults to DATABASE_URL).",
    )
    args = parser.parse_args()

    engine = create_engine(args.database_url, future=True)
    with Session(engine) as db:
        report = verify_database_invariants(db)
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
