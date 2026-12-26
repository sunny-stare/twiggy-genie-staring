"""Idempotent updater assigning 5 snack-to-meal overnight shops (18:00-05:00) per city.

Safe on production databases: updates ONLY `restaurants.open_hours` without deleting
or recreating any catalogue, cart, or order rows.
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import update
from sqlalchemy.orm import Session

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import SessionLocal
from app.models.catalogue import Restaurant

OVERNIGHT_HOURS = "18:00-05:00"

OVERNIGHT_RESTAURANT_IDS: tuple[str, ...] = (
    # Bengaluru (Chinese, North Indian, South Indian, Desserts, Street Food)
    "R019",
    "R043",
    "R085",
    "R103",
    "R109",
    # Mumbai (Biryani, Street Food, Seafood, Healthy, Chinese)
    "R020",
    "R050",
    "R080",
    "R110",
    "R092",
    # Delhi (Chinese, North Indian, Street Food, Healthy, Desserts)
    "R003",
    "R009",
    "R021",
    "R057",
    "R063",
    # Hyderabad (South Indian, Seafood, Healthy, Biryani, South Indian)
    "R010",
    "R040",
    "R070",
    "R100",
    "R034",
    # Chennai (Healthy, Biryani, South Indian, Chinese, Seafood)
    "R030",
    "R060",
    "R090",
    "R120",
    "R024",
    # Pune (Street Food, Chinese, North Indian, Desserts, South Indian)
    "R005",
    "R035",
    "R041",
    "R023",
    "R071",
)


def apply_overnight_hours(db: Session) -> int:
    result = db.execute(
        update(Restaurant)
        .where(Restaurant.id.in_(OVERNIGHT_RESTAURANT_IDS))
        .values(open_hours=OVERNIGHT_HOURS)
    )
    db.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def main() -> None:
    db = SessionLocal()
    try:
        updated = apply_overnight_hours(db)
        print(f"Updated {updated} restaurant(s) to {OVERNIGHT_HOURS}.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
