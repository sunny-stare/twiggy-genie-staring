"""M5.1 isolated SQLite backup, restore, stale-state invalidation, and invariant drill.

Runs entirely against isolated temp files so live databases are never touched.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alembic.config import Config
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session

from alembic import command
from app.core.config import settings
from app.models.agent import AgentSession
from app.models.catalogue import Dish, Restaurant
from app.models.identity import User, UserAllergen, UserProfile
from app.models.order import Order, OrderConfirmation, OrderEvent, OrderItem
from scripts.verify_invariants import verify_database_invariants


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _sqlite_backup(src_path: Path, dst_path: Path) -> None:
    src_conn = sqlite3.connect(str(src_path))
    dst_conn = sqlite3.connect(str(dst_path))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()


def _seed_synthetic_drill_db(db_path: Path) -> None:
    """Create a migrated SQLite DB with realistic order, pending preview, and agent session."""
    backend_dir = Path(__file__).resolve().parents[1]
    db_url = f"sqlite:///{db_path}"
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    prev_env = os.environ.get("DATABASE_URL")
    prev_setting = settings.database_url
    os.environ["DATABASE_URL"] = db_url
    settings.database_url = db_url
    try:
        command.upgrade(cfg, "head")
    finally:
        if prev_env is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_env
        settings.database_url = prev_setting

    now = datetime.now(UTC)
    engine = create_engine(db_url, future=True)
    with Session(engine) as db:
        user = User(
            id="usr_drill_1",
            email="drill@example.com",
            password_hash="scrypt$drill",
            is_eval=False,
            created_at=now,
        )
        profile = UserProfile(
            user_id=user.id,
            diet="veg",
            city="Bengaluru",
            budget_paise=100_000,
            version=1,
            updated_at=now,
        )
        allergen = UserAllergen(user_id=user.id, allergen="peanut")
        rest = Restaurant(
            id="R901",
            name="Drill Kitchen",
            city="Bengaluru",
            cuisine="South Indian",
            description="Synthetic backup drill restaurant",
            lat=12.9716,
            lng=77.5946,
            rating=4.5,
            open_hours="09:00-22:00",
            is_open=True,
            price_band=2,
        )
        dish = Dish(
            id="D9001",
            restaurant_id=rest.id,
            name="Drill Dosa",
            veg_type="veg",
            jain_friendly=True,
            spice_level=2,
            price_paise=25_000,
            prep_minutes=12,
            rating=4.6,
            allergens_known=True,
        )
        conf_consumed = OrderConfirmation(
            id="conf_drill_done",
            user_id=user.id,
            cart_id="cart_drill_1",
            cart_version=1,
            profile_version=1,
            restaurant_id=rest.id,
            restaurant_name=rest.name,
            address_summary="City mean estimate (Bengaluru)",
            effective_diet="veg",
            effective_allergens_json='["peanut"]',
            subtotal_paise=25_000,
            total_paise=25_000,
            eta_minutes=15,
            is_eta_estimated=True,
            items_snapshot_json="[]",
            high_value_required=False,
            status="consumed",
            consumed_at=now,
            expires_at=now,
            created_at=now,
        )
        conf_pending = OrderConfirmation(
            id="conf_drill_pending",
            user_id=user.id,
            cart_id="cart_drill_1",
            cart_version=2,
            profile_version=1,
            restaurant_id=rest.id,
            restaurant_name=rest.name,
            address_summary="City mean estimate (Bengaluru)",
            effective_diet="veg",
            effective_allergens_json='["peanut"]',
            subtotal_paise=25_000,
            total_paise=25_000,
            eta_minutes=15,
            is_eta_estimated=True,
            items_snapshot_json="[]",
            high_value_required=False,
            status="pending",
            expires_at=now,
            created_at=now,
        )
        order = Order(
            id="ord_drill_1",
            user_id=user.id,
            confirmation_id=conf_consumed.id,
            cart_id="cart_drill_1",
            cart_version=1,
            profile_version=1,
            restaurant_id=rest.id,
            restaurant_name=rest.name,
            address_summary="City mean estimate (Bengaluru)",
            effective_diet="veg",
            effective_allergens_json='["peanut"]',
            subtotal_paise=25_000,
            total_paise=25_000,
            eta_minutes=15,
            is_eta_estimated=True,
            status="DELIVERED",
            version=5,
            next_transition_at=None,
            high_value_approved=False,
            placed_at=now,
            delivered_at=now,
            updated_at=now,
        )
        item = OrderItem(
            id="oi_drill_1",
            order_id=order.id,
            dish_id=dish.id,
            dish_name=dish.name,
            veg_type=dish.veg_type,
            jain_friendly=dish.jain_friendly,
            spice_level=dish.spice_level,
            quantity=1,
            unit_price_paise=dish.price_paise,
            line_total_paise=dish.price_paise,
            prep_minutes=dish.prep_minutes,
        )
        events = [
            OrderEvent(
                id="oe_drill_1",
                order_id=order.id,
                seq=1,
                event_type="PLACED",
                status="PLACED",
                message="Placed",
                created_at=now,
            ),
            OrderEvent(
                id="oe_drill_2",
                order_id=order.id,
                seq=2,
                event_type="DELIVERED",
                status="DELIVERED",
                message="Delivered",
                created_at=now,
            ),
        ]
        agent_session = AgentSession(
            id="ags_drill_1",
            user_id=user.id,
            state="CONFIRM_PENDING",
            pending_confirmation_id=conf_pending.id,
            active_restrictions_json="{}",
            referenced_ids_json="{}",
            turn_count=2,
            created_at=now,
            updated_at=now,
        )
        db.add_all(
            [user, profile, allergen, rest, dish, conf_consumed, conf_pending, order, item, *events,
             agent_session]
        )
        db.commit()
    engine.dispose()


def run_drill(source_db: Path | None = None) -> dict[str, Any]:
    """Execute backup -> isolate restore -> invalidate stale approvals -> verify invariants."""
    with tempfile.TemporaryDirectory(prefix="twiggy_m51_drill_") as tmp:
        tmp_dir = Path(tmp)
        if source_db is None:
            src_path = tmp_dir / "source.db"
            _seed_synthetic_drill_db(src_path)
            source_mode = "synthetic_fixture"
        else:
            src_path = source_db.resolve()
            source_mode = str(src_path)

        backup_path = tmp_dir / "backup.db"
        restored_path = tmp_dir / "restored.db"

        src_engine = create_engine(f"sqlite:///{src_path}", future=True)
        try:
            with Session(src_engine) as db:
                pre_report = verify_database_invariants(db)
        finally:
            src_engine.dispose()

        t0 = time.perf_counter()
        _sqlite_backup(src_path, backup_path)
        backup_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        backup_sha256 = _sha256_file(backup_path)
        backup_bytes = backup_path.stat().st_size

        t1 = time.perf_counter()
        _sqlite_backup(backup_path, restored_path)
        restore_ms = round((time.perf_counter() - t1) * 1000.0, 2)

        rst_engine = create_engine(f"sqlite:///{restored_path}", future=True)
        try:
            with Session(rst_engine) as db:
                # Post-restore recovery: expire pending confirmations and pending agent state
                pending_confs = list(
                    db.scalars(
                        select(OrderConfirmation).where(OrderConfirmation.status == "pending")
                    ).all()
                )
                invalidated_confirmations = len(pending_confs)
                if invalidated_confirmations:
                    db.execute(
                        update(OrderConfirmation)
                        .where(OrderConfirmation.status == "pending")
                        .values(status="expired")
                    )

                stale_sessions = list(
                    db.scalars(
                        select(AgentSession).where(
                            AgentSession.state.in_(("CONFIRM_PENDING", "HIGH_VALUE_PENDING"))
                        )
                    ).all()
                )
                invalidated_sessions = len(stale_sessions)
                if invalidated_sessions:
                    db.execute(
                        update(AgentSession)
                        .where(AgentSession.state.in_(("CONFIRM_PENDING", "HIGH_VALUE_PENDING")))
                        .values(state="IDLE", pending_confirmation_id=None)
                    )
                db.commit()
                post_report = verify_database_invariants(db)
        finally:
            rst_engine.dispose()

        counts_match = pre_report["row_counts"] == post_report["row_counts"]
        rev_match = pre_report["alembic_revision"] == post_report["alembic_revision"]
        ok = pre_report["ok"] and post_report["ok"] and counts_match and rev_match

        return {
            "ok": ok,
            "source_mode": source_mode,
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "backup_bytes": backup_bytes,
            "backup_sha256": backup_sha256,
            "backup_ms": backup_ms,
            "restore_ms": restore_ms,
            "counts_match": counts_match,
            "alembic_revision_match": rev_match,
            "invalidated_pending_confirmations": invalidated_confirmations,
            "invalidated_agent_sessions": invalidated_sessions,
            "pre_restore": pre_report,
            "post_restore": post_report,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run isolated M5.1 SQLite backup/restore drill.")
    parser.add_argument(
        "--source-db",
        type=Path,
        default=None,
        help="Optional existing SQLite DB file to snapshot (defaults to synthetic fixture).",
    )
    args = parser.parse_args()
    report = run_drill(args.source_db)
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
