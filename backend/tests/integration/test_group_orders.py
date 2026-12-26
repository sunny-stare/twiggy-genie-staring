"""Integration tests for shared-link group orders, privacy isolation, races & Alembic 0006."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from alembic import command
from app.models.catalogue import Dish, DishAllergen, Restaurant
from app.models.order import Order

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _seed_group_fixture(db: Session) -> None:
    if db.get(Restaurant, "RG01") is not None:
        return
    db.add_all(
        [
            Restaurant(
                id="RG01",
                name="Group Kitchen",
                city="Bengaluru",
                cuisine="North Indian",
                description="Safe demo",
                lat=12.9716,
                lng=77.5946,
                rating=4.5,
                open_hours="09:00-23:00",
                is_open=True,
                price_band="2",
            ),
            Restaurant(
                id="RG02",
                name="Other Kitchen",
                city="Bengaluru",
                cuisine="South Indian",
                description="Safe demo",
                lat=12.9716,
                lng=77.5946,
                rating=4.3,
                open_hours="09:00-23:00",
                is_open=True,
                price_band="2",
            ),
        ]
    )
    db.add_all(
        [
            Dish(
                id="DG01",
                restaurant_id="RG01",
                name="Paneer Tikka",
                veg_type="veg",
                jain_friendly=False,
                spice_level=3,
                price_paise=30000,
                prep_minutes=15,
                rating=4.6,
                allergens_known=True,
            ),
            Dish(
                id="DG02",
                restaurant_id="RG01",
                name="Peanut Noodles",
                veg_type="veg",
                jain_friendly=False,
                spice_level=2,
                price_paise=25000,
                prep_minutes=15,
                rating=4.4,
                allergens_known=True,
            ),
            Dish(
                id="DG03",
                restaurant_id="RG01",
                name="Party Platter",
                veg_type="veg",
                jain_friendly=False,
                spice_level=2,
                price_paise=210000,
                prep_minutes=20,
                rating=4.7,
                allergens_known=True,
            ),
            Dish(
                id="DG04",
                restaurant_id="RG02",
                name="Masala Dosa",
                veg_type="veg",
                jain_friendly=False,
                spice_level=2,
                price_paise=18000,
                prep_minutes=10,
                rating=4.5,
                allergens_known=True,
            ),
        ]
    )
    db.add(DishAllergen(dish_id="DG02", allergen="peanut"))
    db.commit()


def _mint(client: TestClient, diet: str, allergens: list[str], city: str, budget: int) -> str:
    r = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens, "city": city, "budget": budget},
    )
    assert r.status_code == 200
    return str(r.json()["token"])


def test_group_order_privacy_restaurant_lock_and_checkout(
    db_session: Session, client: TestClient
) -> None:
    _seed_group_fixture(db_session)
    host_tok = _mint(client, "veg", [], "Bengaluru", 5000)
    friend_tok = _mint(client, "veg", ["peanut"], "Bengaluru", 400)
    mumbai_tok = _mint(client, "veg", [], "Mumbai", 500)
    outsider_tok = _mint(client, "veg", [], "Bengaluru", 500)

    hh = {"Authorization": f"Bearer {host_tok}"}
    fh = {"Authorization": f"Bearer {friend_tok}"}
    mh = {"Authorization": f"Bearer {mumbai_tok}"}
    oh = {"Authorization": f"Bearer {outsider_tok}"}

    # Create group + capture unguessable invite token
    grp = client.post("/api/groups", headers=hh, json={"title": "Friday lunch"})
    assert grp.status_code == 201
    gdata = grp.json()
    gid = gdata["id"]
    invite = gdata["invite_token"]
    assert invite and len(invite) >= 16

    # Outsider cannot read group without joining
    assert client.get(f"/api/groups/{gid}", headers=oh).status_code == 403

    # Cross-city join rejected
    bad_city = client.post("/api/groups/join", headers=mh, json={"invite_token": invite})
    assert bad_city.status_code == 409

    # Friend joins with own account
    joined = client.post("/api/groups/join", headers=fh, json={"invite_token": invite})
    assert joined.status_code == 200
    # Privacy check: member views contain NO email, allergens, diet, or budget!
    raw_view = str(joined.json())
    assert "peanut" not in raw_view
    assert "allergen" not in raw_view
    assert "@example" not in raw_view

    # Host adds DG02 (safe for host), locks restaurant to RG01
    r1 = client.post(
        f"/api/groups/{gid}/items", headers=hh, json={"dish_id": "DG02", "quantity": 1}
    )
    assert r1.status_code == 200
    assert r1.json()["restaurant_id"] == "RG01"
    host_item_id = r1.json()["items"][0]["id"]

    # Friend allergic to peanut CANNOT add DG02!
    bad_allergy = client.post(
        f"/api/groups/{gid}/items", headers=fh, json={"dish_id": "DG02", "quantity": 1}
    )
    assert bad_allergy.status_code == 409
    assert bad_allergy.json()["detail"]["code"] == "ALLERGEN_CONFLICT"

    # Friend CANNOT add from locked-out restaurant RG02
    bad_rest = client.post(
        f"/api/groups/{gid}/items", headers=fh, json={"dish_id": "DG04", "quantity": 1}
    )
    assert bad_rest.status_code == 409
    assert bad_rest.json()["detail"]["code"] == "RESTAURANT_CONFLICT"

    # Friend adds safe DG01
    r2 = client.post(
        f"/api/groups/{gid}/items", headers=fh, json={"dish_id": "DG01", "quantity": 1}
    )
    assert r2.status_code == 200
    assert r2.json()["total"] == 550

    # Friend CANNOT delete host's item or checkout or cancel!
    assert client.delete(f"/api/groups/{gid}/items/{host_item_id}", headers=fh).status_code == 403
    assert client.post(f"/api/groups/{gid}/checkout-preview", headers=fh).status_code == 403
    assert client.post(f"/api/groups/{gid}/cancel", headers=fh).status_code == 403

    # Host previews & checks out atomically
    prev = client.post(f"/api/groups/{gid}/checkout-preview", headers=hh).json()
    assert prev["confirmation_id"]
    assert prev["total"] == 550
    assert prev["high_value_required"] is False
    ver = prev["version"]
    conf_id = prev["confirmation_id"]

    # Stale version blocked
    stale = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={"confirmation_id": conf_id, "expected_version": ver - 1},
    )
    assert stale.status_code == 409

    # Personal place_order cannot consume a group confirmation
    personal_bad = client.post("/api/orders", headers=hh, json={"confirmation_id": conf_id})
    assert personal_bad.status_code in (404, 409)

    # Valid checkout creates real host-owned Order
    placed = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={"confirmation_id": conf_id, "expected_version": ver},
    )
    assert placed.status_code == 201
    order_id = placed.json()["id"]
    assert db_session.get(Order, order_id) is not None

    # Double checkout blocked
    dup = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={"confirmation_id": conf_id, "expected_version": ver},
    )
    assert dup.status_code == 409


def test_group_high_value_gate_blocks_unapproved_above_2000(
    db_session: Session, client: TestClient
) -> None:
    _seed_group_fixture(db_session)
    host_tok = _mint(client, "veg", [], "Bengaluru", 5000)
    hh = {"Authorization": f"Bearer {host_tok}"}
    gid = client.post("/api/groups", headers=hh, json={"title": "Office party"}).json()["id"]
    added = client.post(
        f"/api/groups/{gid}/items", headers=hh, json={"dish_id": "DG03", "quantity": 1}
    ).json()
    assert added["high_value_required"] is True

    # Client-supplied high_value_approved boolean is rejected (cannot bypass preview/approval).
    bypass = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={"expected_version": added["version"], "high_value_approved": True},
    )
    assert bypass.status_code == 422

    # Missing/fake confirmation_id rejected.
    fake = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={"confirmation_id": "conf_fake", "expected_version": added["version"]},
    )
    assert fake.status_code == 404

    # Server-side preview issues unapproved confirmation.
    prev = client.post(f"/api/groups/{gid}/checkout-preview", headers=hh).json()
    conf_id = prev["confirmation_id"]
    assert prev["high_value_required"] is True
    assert prev["high_value_approved"] is False

    # Checkout before separate approval fails with 403.
    blocked = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={"confirmation_id": conf_id, "expected_version": prev["version"]},
    )
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "HIGH_VALUE_APPROVAL_REQUIRED"

    # Separate host approval unlocks checkout.
    approved = client.post(
        f"/api/groups/{gid}/confirmations/{conf_id}/approve",
        headers=hh,
    )
    assert approved.status_code == 200
    assert approved.json()["high_value_approved"] is True

    ok = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={"confirmation_id": conf_id, "expected_version": prev["version"]},
    )
    assert ok.status_code == 201
    assert ok.json()["total"] == 2100


def test_group_checkout_rechecks_member_diet_and_allergens(
    db_session: Session, client: TestClient
) -> None:
    _seed_group_fixture(db_session)
    host_tok = _mint(client, "veg", [], "Bengaluru", 5000)
    friend_tok = _mint(client, "veg", [], "Bengaluru", 500)
    hh = {"Authorization": f"Bearer {host_tok}"}
    fh = {"Authorization": f"Bearer {friend_tok}"}

    created = client.post("/api/groups", headers=hh, json={"title": "Team dinner"}).json()
    gid = created["id"]
    invite = created["invite_token"]
    client.post("/api/groups/join", headers=fh, json={"invite_token": invite})

    # Friend adds DG02 (peanut dish) while they have no peanut allergy.
    r = client.post(
        f"/api/groups/{gid}/items", headers=fh, json={"dish_id": "DG02", "quantity": 1}
    )
    assert r.status_code == 200

    # Create a preview while still eligible.
    prev = client.post(f"/api/groups/{gid}/checkout-preview", headers=hh)
    assert prev.status_code == 200
    prev_data = prev.json()

    # Friend now updates profile to add peanut allergy!
    fprof = client.get("/api/profile", headers=fh).json()
    upd = client.put(
        "/api/profile",
        headers=fh,
        json={"allergens": ["peanut"], "expected_version": fprof["version"]},
    )
    assert upd.status_code == 200

    # Checkout using earlier preview MUST fail with privacy-safe conflict!
    chk = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={
            "confirmation_id": prev_data["confirmation_id"],
            "expected_version": prev_data["version"],
        },
    )
    assert chk.status_code == 409
    assert chk.json()["detail"]["code"] == "ALLERGEN_CONFLICT"
    msg = chk.json()["detail"]["message"].lower()
    assert "is no longer eligible under its member's current profile" in msg
    assert "allergen" not in msg and "allergy" not in msg and "diet" not in msg

    # New preview also fails until the conflicting item is removed.
    prev2 = client.post(f"/api/groups/{gid}/checkout-preview", headers=hh)
    assert prev2.status_code == 409
    assert prev2.json()["detail"]["code"] == "ALLERGEN_CONFLICT"


def test_alembic_0006_roundtrip(tmp_path: Path, monkeypatch) -> None:
    from app.core.config import settings

    db_url = f"sqlite:///{tmp_path / 'mig.db'}"
    monkeypatch.setattr(settings, "database_url", db_url)
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0005_agent_sessions")
    command.upgrade(cfg, "head")
