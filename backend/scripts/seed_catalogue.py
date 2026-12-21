"""M1.2 transactional catalogue seeder.

Seeds restaurants, dishes, and dish_allergens using original IDs.
- Validates unique IDs and foreign keys before commit.
- Rolls back cleanly on any invalid row.
- Idempotent: two runs produce identical counts and preserve user state.
- Stores prices internally as integer paise (rupees * 100).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

# Allow running directly as `python backend/scripts/seed_catalogue.py`
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import Base, SessionLocal, engine
from app.models.catalogue import Dish, DishAllergen, Restaurant
from app.schemas.identity import normalize_allergens


def _validate_rows(restaurants: list[dict[str, Any]], dishes: list[dict[str, Any]]) -> None:
    r_ids: set[str] = set()
    for r in restaurants:
        rid = str(r["id"]).strip()
        if not rid:
            raise ValueError("Restaurant missing id")
        if rid in r_ids:
            raise ValueError(f"Duplicate restaurant id: {rid}")
        r_ids.add(rid)

    d_ids: set[str] = set()
    for d in dishes:
        did = str(d["id"]).strip()
        rid = str(d["restaurant_id"]).strip()
        if not did:
            raise ValueError("Dish missing id")
        if did in d_ids:
            raise ValueError(f"Duplicate dish id: {did}")
        if rid not in r_ids:
            raise ValueError(f"Dish {did} references unknown restaurant_id: {rid}")
        price = d.get("price")
        if not isinstance(price, (int, float)) or price < 0:
            raise ValueError(f"Dish {did} has invalid price: {price}")
        d_ids.add(did)


def seed_from_dir(db: Session, dataset_dir: Path) -> dict[str, int]:
    restaurants = json.loads((dataset_dir / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((dataset_dir / "dishes.json").read_text(encoding="utf-8"))
    _validate_rows(restaurants, dishes)

    try:
        # Preserve all user tables; refresh only catalogue rows inside one transaction.
        db.execute(delete(DishAllergen))
        db.execute(delete(Dish))
        db.execute(delete(Restaurant))

        for r in restaurants:
            db.add(
                Restaurant(
                    id=str(r["id"]),
                    name=str(r["name"]),
                    city=str(r["city"]),
                    cuisine=str(r["cuisine"]),
                    description=str(r.get("description", "")),
                    lat=float(r["lat"]),
                    lng=float(r["lng"]),
                    rating=float(r["rating"]),
                    open_hours=str(r.get("open_hours", "")),
                    is_open=bool(r["is_open"]),
                    price_band=str(r.get("price_band", "")),
                )
            )
        db.flush()

        for d in dishes:
            raw_allergens = d.get("allergens")
            allergens_known = isinstance(raw_allergens, list)
            db.add(
                Dish(
                    id=str(d["id"]),
                    restaurant_id=str(d["restaurant_id"]),
                    name=str(d["name"]),
                    veg_type=str(d["veg_type"]).strip().lower(),
                    jain_friendly=bool(d.get("jain_friendly", False)),
                    spice_level=int(d.get("spice_level", 1)),
                    price_paise=round(float(d["price"]) * 100),
                    prep_minutes=int(d.get("prep_minutes", 15)),
                    rating=float(d.get("rating", 0.0)),
                    allergens_known=allergens_known,
                )
            )
        db.flush()

        for d in dishes:
            raw_allergens = d.get("allergens")
            if isinstance(raw_allergens, list):
                for allergen in normalize_allergens([str(a) for a in raw_allergens]):
                    db.add(DishAllergen(dish_id=str(d["id"]), allergen=allergen))

        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "restaurants": int(db.scalar(select(func.count()).select_from(Restaurant)) or 0),
        "dishes": int(db.scalar(select(func.count()).select_from(Dish)) or 0),
        "dish_allergens": int(db.scalar(select(func.count()).select_from(DishAllergen)) or 0),
    }


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    dataset_dir = repo_root / "data" / "raw" / "twiggy_genie_v1"
    if not dataset_dir.exists():
        print(f"ERROR: dataset directory not found: {dataset_dir}", file=sys.stderr)
        return 1
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        counts = seed_from_dir(db, dataset_dir)
    print(json.dumps(counts, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
