"""Integration tests for shared-link group orders, privacy isolation, races & Alembic 0009."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from alembic import command
from app.models.catalogue import Dish, DishAllergen, Restaurant
from app.models.identity import UserAddress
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
                lat=13.0250,
                lng=77.6300,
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
    friend_tok = _mint(client, "veg", ["peanut"], "Bengaluru", 100)
    mumbai_tok = _mint(client, "veg", [], "Mumbai", 500)
    outsider_tok = _mint(client, "veg", [], "Bengaluru", 500)

    hh = {"Authorization": f"Bearer {host_tok}"}
    fh = {"Authorization": f"Bearer {friend_tok}"}
    mh = {"Authorization": f"Bearer {mumbai_tok}"}
    oh = {"Authorization": f"Bearer {outsider_tok}"}

    host_uid = client.get("/api/profile", headers=hh).json()["user_id"]
    friend_uid = client.get("/api/profile", headers=fh).json()["user_id"]

    # Create group + capture unguessable invite token
    grp = client.post("/api/groups", headers=hh, json={"title": "Friday lunch"})
    assert grp.status_code == 201
    gdata = grp.json()
    gid = gdata["id"]
    invite = gdata["invite_token"]
    assert invite and len(invite) >= 16
    assert gdata["payment_method"] == "PAY_ON_DELIVERY"
    assert gdata["delivery_mode"] == "JOINT"

    # Non-POD payment method rejected
    bad_pay = client.post(
        "/api/groups",
        headers=hh,
        json={"title": "Bad pay", "payment_method": "CARD"},
    )
    assert bad_pay.status_code == 422

    # Outsider cannot read group without joining
    assert client.get(f"/api/groups/{gid}", headers=oh).status_code == 403

    # Cross-city join rejected
    bad_city = client.post("/api/groups/join", headers=mh, json={"invite_token": invite})
    assert bad_city.status_code == 409

    # Friend joins with own account
    joined = client.post("/api/groups/join", headers=fh, json={"invite_token": invite})
    assert joined.status_code == 200
    jdata = joined.json()
    # STRICT PRIVACY: non-host sees ONLY self, NEVER count, NEVER host ID, NEVER allergies/email!
    assert len(jdata["members"]) == 1
    assert jdata["members"][0]["is_me"] is True
    assert jdata["members"][0]["user_id"] is None
    assert jdata["member_count"] is None
    assert jdata["confirmed_count"] is None
    assert jdata["all_confirmed"] is None
    assert jdata["can_place_order"] is False
    raw_view = str(jdata)
    assert "peanut" not in raw_view
    assert "allergen" not in raw_view
    assert "@example" not in raw_view
    assert host_uid not in raw_view

    # Host adds DG02 (safe for host), locks HOST's own restaurant to RG01
    r1 = client.post(
        f"/api/groups/{gid}/items", headers=hh, json={"dish_id": "DG02", "quantity": 1}
    )
    assert r1.status_code == 200
    assert r1.json()["restaurant_id"] == "RG01"
    host_item_id = r1.json()["items"][0]["id"]

    # Friend CANNOT see host's item or restaurant!
    friend_view = client.get(f"/api/groups/{gid}", headers=fh).json()
    assert friend_view["items"] == []
    assert friend_view["restaurant_id"] is None
    assert friend_view["total"] == 0

    # Friend allergic to peanut CANNOT add DG02!
    bad_allergy = client.post(
        f"/api/groups/{gid}/items", headers=fh, json={"dish_id": "DG02", "quantity": 1}
    )
    assert bad_allergy.status_code == 409
    assert bad_allergy.json()["detail"]["code"] == "ALLERGEN_CONFLICT"

    # Friend CAN choose a DIFFERENT restaurant (RG02) even though host chose RG01!
    # Also friend's budget is ₹100 but DG04 costs ₹180 -> budget ignored in group orders!
    r_friend = client.post(
        f"/api/groups/{gid}/items", headers=fh, json={"dish_id": "DG04", "quantity": 1}
    )
    assert r_friend.status_code == 200
    assert r_friend.json()["restaurant_id"] == "RG02"
    assert r_friend.json()["total"] == 180

    # Friend CANNOT add from a SECOND restaurant (RG01) while locked to RG02!
    bad_rest = client.post(
        f"/api/groups/{gid}/items", headers=fh, json={"dish_id": "DG01", "quantity": 1}
    )
    assert bad_rest.status_code == 409
    assert bad_rest.json()["detail"]["code"] == "RESTAURANT_CONFLICT"

    # Friend CANNOT delete host's item or checkout or cancel!
    assert client.delete(f"/api/groups/{gid}/items/{host_item_id}", headers=fh).status_code == 403
    assert client.post(f"/api/groups/{gid}/checkout-preview", headers=fh).status_code == 403
    assert client.post(f"/api/groups/{gid}/cancel", headers=fh).status_code == 403

    # Neither can host preview/checkout before everyone confirms!
    early_prev = client.post(f"/api/groups/{gid}/checkout-preview", headers=hh)
    assert early_prev.status_code == 409
    assert early_prev.json()["detail"]["code"] == "NOT_ALL_CONFIRMED"

    # Friend confirms own order -> sees only self, cannot mutate until unconfirm
    f_conf = client.post(f"/api/groups/{gid}/confirm", headers=fh)
    assert f_conf.status_code == 200
    assert f_conf.json()["my_confirmed"] is True
    assert len(f_conf.json()["members"]) == 1
    assert f_conf.json()["member_count"] is None
    assert (
        client.post(
            f"/api/groups/{gid}/items", headers=fh, json={"dish_id": "DG04", "quantity": 1}
        ).status_code
        == 409
    )

    # Host still cannot preview before host confirms too!
    assert client.post(f"/api/groups/{gid}/checkout-preview", headers=hh).status_code == 409

    # Host confirms -> sees BOTH member IDs with checkmarks, all_confirmed=True!
    h_conf = client.post(f"/api/groups/{gid}/confirm", headers=hh)
    assert h_conf.status_code == 200
    hc = h_conf.json()
    assert hc["my_confirmed"] is True
    assert hc["all_confirmed"] is True
    assert hc["can_place_order"] is True
    assert hc["member_count"] == 2
    assert hc["confirmed_count"] == 2
    assert {m["user_id"] for m in hc["members"]} == {host_uid, friend_uid}
    assert all(m["is_confirmed"] is True for m in hc["members"])

    # Host previews & checks out atomically
    prev_resp = client.post(f"/api/groups/{gid}/checkout-preview", headers=hh)
    assert prev_resp.status_code == 200
    prev = prev_resp.json()
    assert prev["confirmation_id"]
    assert prev["total"] == 430
    assert prev["high_value_required"] is False
    assert prev["payment_method"] == "PAY_ON_DELIVERY"
    assert len(prev["member_orders"]) == 2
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

    payload = {"confirmation_id": conf_id, "expected_version": ver, "idempotency_key": conf_id}
    # Valid checkout creates real Order for EVERY member!
    placed = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json=payload,
    )
    assert placed.status_code == 201
    order_id = placed.json()["id"]
    assert db_session.get(Order, order_id) is not None
    assert placed.json()["payment_method"] == "PAY_ON_DELIVERY"
    assert placed.json()["delivery_mode"] == "JOINT"

    replay = client.post(f"/api/groups/{gid}/checkout", headers=hh, json=payload)
    assert replay.status_code == 201
    assert replay.json()["id"] == order_id
    conflict = client.post(
        f"/api/groups/{gid}/checkout", headers=hh, json={**payload, "expected_version": ver + 1}
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"

    # Both host AND friend see their own order in Orders tab!
    host_orders = client.get("/api/orders", headers=hh).json()
    friend_orders = client.get("/api/orders", headers=fh).json()
    assert len(host_orders) == 1
    assert len(friend_orders) == 1
    assert host_orders[0]["restaurant_id"] == "RG01"
    assert friend_orders[0]["restaurant_id"] == "RG02"
    assert host_orders[0]["group_order_id"] == gid
    assert friend_orders[0]["group_order_id"] == gid
    assert friend_orders[0]["payment_method"] == "PAY_ON_DELIVERY"
    assert friend_orders[0]["delivery_mode"] == "JOINT"
    for order in (host_orders[0], friend_orders[0]):
        assert order["payment_status"] is None
        assert order["balance_due"] is None
        assert order["can_pay_now"] is False

    group_payment = client.post(
        "/api/payments/confirm", headers=hh, json={"source": "POD", "order_id": order_id}
    )
    assert group_payment.status_code == 409

    # Double checkout blocked
    dup = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={"confirmation_id": conf_id, "expected_version": ver},
    )
    assert dup.status_code == 409


def test_group_solo_vs_joint_addresses_different_etas_and_unlimited_items(
    db_session: Session, client: TestClient
) -> None:
    _seed_group_fixture(db_session)
    host_tok = _mint(client, "veg", [], "Bengaluru", 200)
    friend_tok = _mint(client, "veg", [], "Bengaluru", 100)
    hh = {"Authorization": f"Bearer {host_tok}"}
    fh = {"Authorization": f"Bearer {friend_tok}"}

    host_uid = client.get("/api/profile", headers=hh).json()["user_id"]
    friend_uid = client.get("/api/profile", headers=fh).json()["user_id"]

    # Give host and friend distinct saved addresses in Bengaluru
    db_session.add_all(
        [
            UserAddress(
                id="addr_host_1",
                user_id=host_uid,
                label="Host Home",
                address_line="Host Tower 1",
                city="Bengaluru",
                lat=12.9716,
                lng=77.5946,
                is_default=True,
            ),
            UserAddress(
                id="addr_friend_1",
                user_id=friend_uid,
                label="Friend Home",
                address_line="Friend Villa 9",
                city="Bengaluru",
                lat=13.0650,
                lng=77.6900,
                is_default=True,
            ),
        ]
    )
    db_session.commit()

    # Create SOLO group with unlimited items (> 20) & well over both budgets!
    grp = client.post("/api/groups", headers=hh, json={"title": "Solo Feast"}).json()
    gid, invite = grp["id"], grp["invite_token"]
    client.post("/api/groups/join", headers=fh, json={"invite_token": invite})

    # Host orders 25x DG01 from RG01 (₹7,500 >> host budget ₹200; qty 25 > old cap 20)
    r_h = client.post(
        f"/api/groups/{gid}/items", headers=hh, json={"dish_id": "DG01", "quantity": 25}
    )
    assert r_h.status_code == 200
    assert r_h.json()["total"] == 7500

    # Friend orders 12x DG04 from RG02 (₹2,160 >> friend budget ₹100)
    r_f = client.post(
        f"/api/groups/{gid}/items", headers=fh, json={"dish_id": "DG04", "quantity": 12}
    )
    assert r_f.status_code == 200
    assert r_f.json()["total"] == 2160

    client.post(f"/api/groups/{gid}/confirm", headers=hh)
    client.post(f"/api/groups/{gid}/confirm", headers=fh)

    # Host toggles delivery mode to SOLO
    mode_res = client.patch(
        f"/api/groups/{gid}/delivery-mode", headers=hh, json={"delivery_mode": "SOLO"}
    )
    assert mode_res.status_code == 200
    assert mode_res.json()["delivery_mode"] == "SOLO"

    # Preview does NOT leak friend's private street address to host!
    prev = client.post(
        f"/api/groups/{gid}/checkout-preview", headers=hh, json={"delivery_mode": "SOLO"}
    ).json()
    assert prev["delivery_mode"] == "SOLO"
    assert prev["within_host_budget"] is True
    assert "Friend Villa 9" not in str(prev)
    assert prev["min_eta_minutes"] != prev["max_eta_minutes"]

    # High-value > 2000 still requires approval
    assert prev["high_value_required"] is True
    client.post(f"/api/groups/{gid}/confirmations/{prev['confirmation_id']}/approve", headers=hh)

    placed = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={
            "confirmation_id": prev["confirmation_id"],
            "expected_version": prev["version"],
            "delivery_mode": "SOLO",
        },
    )
    assert placed.status_code == 201

    h_ord = client.get("/api/orders", headers=hh).json()[0]
    f_ord = client.get("/api/orders", headers=fh).json()[0]
    assert "Host Tower 1" in h_ord["address_summary"]
    assert "Friend Villa 9" in f_ord["address_summary"]
    assert h_ord["eta_minutes"] != f_ord["eta_minutes"]
    assert h_ord["delivery_mode"] == "SOLO"
    assert f_ord["delivery_mode"] == "SOLO"

    # Now verify JOINT sends friend's order to HOST's address!
    grp2 = client.post("/api/groups", headers=hh, json={"title": "Joint Lunch"}).json()
    gid2, invite2 = grp2["id"], grp2["invite_token"]
    client.post("/api/groups/join", headers=fh, json={"invite_token": invite2})
    client.post(f"/api/groups/{gid2}/items", headers=hh, json={"dish_id": "DG01", "quantity": 1})
    client.post(f"/api/groups/{gid2}/items", headers=fh, json={"dish_id": "DG04", "quantity": 1})
    client.post(f"/api/groups/{gid2}/confirm", headers=hh)
    client.post(f"/api/groups/{gid2}/confirm", headers=fh)
    prev2 = client.post(
        f"/api/groups/{gid2}/checkout-preview", headers=hh, json={"delivery_mode": "JOINT"}
    ).json()
    placed2 = client.post(
        f"/api/groups/{gid2}/checkout",
        headers=hh,
        json={
            "confirmation_id": prev2["confirmation_id"],
            "expected_version": prev2["version"],
            "delivery_mode": "JOINT",
        },
    )
    assert placed2.status_code == 201
    f_orders = client.get("/api/orders", headers=fh).json()
    joint_f_ord = next(o for o in f_orders if o["group_order_id"] == gid2)
    assert "Host's delivery address" in joint_f_ord["address_summary"]
    assert "Host Tower 1" not in joint_f_ord["address_summary"]
    assert "Friend Villa 9" not in joint_f_ord["address_summary"]


def test_group_new_joiner_resets_all_confirmed_and_invalidates_preview(
    db_session: Session, client: TestClient
) -> None:
    _seed_group_fixture(db_session)
    host_tok = _mint(client, "veg", [], "Bengaluru", 5000)
    friend_tok = _mint(client, "veg", [], "Bengaluru", 5000)
    hh = {"Authorization": f"Bearer {host_tok}"}
    fh = {"Authorization": f"Bearer {friend_tok}"}

    grp = client.post("/api/groups", headers=hh, json={"title": "Dynamic Group"}).json()
    gid, invite = grp["id"], grp["invite_token"]
    client.post(f"/api/groups/{gid}/items", headers=hh, json={"dish_id": "DG01", "quantity": 1})
    hc = client.post(f"/api/groups/{gid}/confirm", headers=hh).json()
    assert hc["all_confirmed"] is True

    prev = client.post(f"/api/groups/{gid}/checkout-preview", headers=hh).json()

    # Late joiner enters -> host confirmation board flips back to pending!
    client.post("/api/groups/join", headers=fh, json={"invite_token": invite})
    host_after = client.get(f"/api/groups/{gid}", headers=hh).json()
    assert host_after["all_confirmed"] is False
    assert host_after["can_place_order"] is False
    assert host_after["member_count"] == 2
    assert host_after["confirmed_count"] == 1

    # Old preview is stale and rejected
    stale = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={"confirmation_id": prev["confirmation_id"], "expected_version": prev["version"]},
    )
    assert stale.status_code == 409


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

    confirmed = client.post(f"/api/groups/{gid}/confirm", headers=hh).json()
    assert confirmed["all_confirmed"] is True

    # Client-supplied high_value_approved boolean is rejected (cannot bypass preview/approval).
    bypass = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={"expected_version": confirmed["version"], "high_value_approved": True},
    )
    assert bypass.status_code == 422

    # Missing/fake confirmation_id rejected.
    fake = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={"confirmation_id": "conf_fake", "expected_version": confirmed["version"]},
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

    # Both add items and confirm while friend has no peanut allergy.
    assert (
        client.post(
            f"/api/groups/{gid}/items", headers=hh, json={"dish_id": "DG01", "quantity": 1}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/groups/{gid}/items", headers=fh, json={"dish_id": "DG02", "quantity": 1}
        ).status_code
        == 200
    )
    assert client.post(f"/api/groups/{gid}/confirm", headers=hh).status_code == 200
    assert client.post(f"/api/groups/{gid}/confirm", headers=fh).status_code == 200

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


def test_alembic_0006_and_0009_roundtrip(tmp_path: Path, monkeypatch) -> None:
    from app.core.config import settings

    db_url = f"sqlite:///{tmp_path / 'mig.db'}"
    monkeypatch.setattr(settings, "database_url", db_url)
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0009_group_order_revision")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0008_user_address_line")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0005_agent_sessions")
    command.upgrade(cfg, "head")


def test_group_patch_qty_overflow_mask_address_drift_and_regression_guards(
    db_session: Session, client: TestClient
) -> None:
    from app.agent.consent import classify_user_consent
    from app.agent.planner import analyze_turn_request

    _seed_group_fixture(db_session)
    host_tok = _mint(client, "veg", [], "Bengaluru", 5000)
    friend_tok = _mint(client, "veg", [], "Bengaluru", 5000)
    hh = {"Authorization": f"Bearer {host_tok}"}
    fh = {"Authorization": f"Bearer {friend_tok}"}
    friend_uid = client.get("/api/profile", headers=fh).json()["user_id"]

    grp = client.post("/api/groups", headers=hh, json={"title": "Guards Test"}).json()
    gid, invite = grp["id"], grp["invite_token"]
    client.post("/api/groups/join", headers=fh, json={"invite_token": invite})

    # Non-host version masked to 1 even after host adds items
    client.post(f"/api/groups/{gid}/items", headers=hh, json={"dish_id": "DG01", "quantity": 1})
    fv = client.get(f"/api/groups/{gid}", headers=fh).json()
    assert fv["version"] == 1

    # Overflow quantity rejected cleanly with 422 (no 500!)
    ovf = client.post(
        f"/api/groups/{gid}/items", headers=fh, json={"dish_id": "DG04", "quantity": 100_000_000}
    )
    assert ovf.status_code == 422

    # PATCH item qty decrement and 0-removes
    added = client.post(
        f"/api/groups/{gid}/items", headers=fh, json={"dish_id": "DG04", "quantity": 3}
    ).json()
    f_item_id = added["items"][0]["id"]
    dec = client.patch(
        f"/api/groups/{gid}/items/{f_item_id}", headers=fh, json={"quantity": 2}
    ).json()
    assert dec["items"][0]["quantity"] == 2
    rem = client.patch(
        f"/api/groups/{gid}/items/{f_item_id}", headers=fh, json={"quantity": 0}
    ).json()
    assert rem["items"] == []
    assert rem["restaurant_id"] is None

    # SOLO address change invalidates group preview
    client.post(f"/api/groups/{gid}/items", headers=fh, json={"dish_id": "DG04", "quantity": 1})
    db_session.add(
        UserAddress(
            id="addr_f_old",
            user_id=friend_uid,
            label="Old Home",
            address_line="Old Rd",
            city="Bengaluru",
            lat=12.97,
            lng=77.59,
            is_default=True,
        )
    )
    db_session.commit()
    client.post(f"/api/groups/{gid}/confirm", headers=hh)
    client.post(f"/api/groups/{gid}/confirm", headers=fh)
    prev = client.post(
        f"/api/groups/{gid}/checkout-preview", headers=hh, json={"delivery_mode": "SOLO"}
    ).json()
    # Friend switches default address coordinates
    old_addr = db_session.get(UserAddress, "addr_f_old")
    assert old_addr is not None
    old_addr.lat = 13.09
    old_addr.lng = 77.70
    db_session.commit()
    bad_chk = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={
            "confirmation_id": prev["confirmation_id"],
            "expected_version": prev["version"],
            "delivery_mode": "SOLO",
        },
    )
    assert bad_chk.status_code == 409
    assert bad_chk.json()["detail"]["code"] == "CONFIRMATION_INVALID"

    # Re-preview & checkout succeeds, then cancel is rejected with ALREADY_CHECKED_OUT
    prev2 = client.post(
        f"/api/groups/{gid}/checkout-preview", headers=hh, json={"delivery_mode": "SOLO"}
    ).json()
    ok_chk = client.post(
        f"/api/groups/{gid}/checkout",
        headers=hh,
        json={
            "confirmation_id": prev2["confirmation_id"],
            "expected_version": prev2["version"],
            "delivery_mode": "SOLO",
        },
    )
    assert ok_chk.status_code == 201
    bad_cx = client.post(f"/api/groups/{gid}/cancel", headers=hh)
    assert bad_cx.status_code == 409
    assert bad_cx.json()["detail"]["code"] == "ALREADY_CHECKED_OUT"

    # Planner & consent regression checks
    plan_rm = analyze_turn_request("remove dal from my group order")
    assert all(t.kind != "group_cancel" for t in plan_rm.tasks)
    plan_add = analyze_turn_request("add paneer to my new group")
    assert all(t.kind != "group_create" for t in plan_add.tasks)
    plan_eta = analyze_turn_request("order veg lunch under 15 min")
    assert plan_eta.requested_quantity is None
    assert classify_user_consent("kar do").kind == "neutral"
    assert classify_user_consent("confirm kar do").kind == "bare_yes"


def test_same_city_enforced_on_join_and_post_join_mutations(
    db_session: Session, client: TestClient
) -> None:
    from fastapi import HTTPException

    from app.models.identity import User
    from app.services import groups as grp_svc

    _seed_group_fixture(db_session)
    host_tok = _mint(client, "veg", [], "Bengaluru", 5000)
    friend_tok = _mint(client, "veg", [], "Bengaluru", 1000)
    mumbai_tok = _mint(client, "veg", [], "Mumbai", 1000)
    hh = {"Authorization": f"Bearer {host_tok}"}
    fh = {"Authorization": f"Bearer {friend_tok}"}
    mh = {"Authorization": f"Bearer {mumbai_tok}"}

    grp = client.post("/api/groups", headers=hh, json={"title": "ABC"}).json()
    gid, invite = grp["id"], grp["invite_token"]

    # Cross-city join blocked
    join_bad = client.post("/api/groups/join", headers=mh, json={"invite_token": invite})
    assert join_bad.status_code == 409
    assert join_bad.json()["detail"]["code"] == "CITY_MISMATCH"

    # Same-city friend joins, then moves profile city to Mumbai -> mutations blocked
    joined = client.post("/api/groups/join", headers=fh, json={"invite_token": invite})
    assert joined.status_code == 200
    fprof = client.get("/api/profile", headers=fh).json()
    client.put(
        "/api/profile",
        headers=fh,
        json={"city": "Mumbai", "expected_version": fprof["version"]},
    )
    add_bad = client.post(
        f"/api/groups/{gid}/items", headers=fh, json={"dish_id": "DG01", "quantity": 1}
    )
    assert add_bad.status_code == 409
    assert add_bad.json()["detail"]["code"] == "CITY_MISMATCH"

    friend_user = db_session.get(User, fprof["user_id"])
    assert friend_user is not None
    try:
        grp_svc.set_group_item_quantity(db_session, friend_user, gid, "DG01", 2)
        raise AssertionError("Expected CITY_MISMATCH")
    except HTTPException as exc:
        assert exc.status_code == 409
        assert exc.detail["code"] == "CITY_MISMATCH"


async def test_genie_chat_adds_and_updates_active_group_for_host_and_member(
    db_session: Session, client: TestClient
) -> None:
    import json
    from typing import Any

    from app.agent.controller import AgentController, create_session
    from app.agent.providers import LLMResponse, LLMUsage, ToolCall
    from app.models.identity import User
    from tests.integration.test_agent_orchestration import _TestClientMCPAdapter

    _seed_group_fixture(db_session)
    host_tok = _mint(client, "veg", [], "Bengaluru", 5000)
    friend_tok = _mint(client, "veg", ["peanut"], "Bengaluru", 2000)
    hh = {"Authorization": f"Bearer {host_tok}"}
    fh = {"Authorization": f"Bearer {friend_tok}"}

    # Verify /mcp contract stays at EXACT 8 tools (manage_group_order is agent-internal only)
    mcp_probe = client.get("/mcp", headers=fh).json()
    assert len(mcp_probe["tools"]) == 8
    assert "manage_group_order" not in mcp_probe["tools"]

    grp = client.post("/api/groups", headers=hh, json={"title": "ABC"}).json()
    gid, invite = grp["id"], grp["invite_token"]
    client.post("/api/groups/join", headers=fh, json={"invite_token": invite})

    # Host adds DG02 (peanut) first -> locks HOST's order to RG01
    assert (
        client.post(
            f"/api/groups/{gid}/items", headers=hh, json={"dish_id": "DG02", "quantity": 1}
        ).status_code
        == 200
    )

    def _tc(tc_id: str, name: str, args: dict[str, Any]) -> ToolCall:
        return ToolCall(id=tc_id, name=name, arguments=args, raw_arguments=json.dumps(args))

    def _msg(content: str = "", tcs: list[ToolCall] | None = None) -> LLMResponse:
        return LLMResponse(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            content=content,
            tool_calls=tcs or [],
            finish_reason="tool_calls" if tcs else "stop",
            latency_ms=10.0,
            usage=LLMUsage(),
        )

    friend_uid = client.get("/api/profile", headers=fh).json()["user_id"]
    host_uid = client.get("/api/profile", headers=hh).json()["user_id"]
    friend_user = db_session.get(User, friend_uid)
    host_user = db_session.get(User, host_uid)
    assert friend_user is not None and host_user is not None

    friend_session = create_session(db_session, friend_user)
    friend_mcp = _TestClientMCPAdapter(client, friend_tok)
    captured_system_prompts: list[str] = []

    scripts: list[list[LLMResponse]] = [
        # Turn 1: add DG01 to BOTH personal cart and ABC group order
        [
            _msg(
                tcs=[
                    _tc("c1", "add_to_cart", {"dish_id": "DG01", "quantity": 1}),
                    _tc(
                        "g1",
                        "manage_group_order",
                        {"action": "add", "group_title": "ABC", "dish_id": "DG01", "quantity": 1},
                    ),
                ]
            ),
            _msg(content="Added Paneer Tikka to your cart and your ABC group order."),
        ],
        # Turn 2: update quantity in ABC group order ONLY (cart unchanged)
        [
            _msg(
                tcs=[
                    _tc(
                        "g2",
                        "manage_group_order",
                        {
                            "action": "set_quantity",
                            "group_title": "ABC",
                            "dish_id": "DG01",
                            "quantity": 2,
                        },
                    )
                ]
            ),
            _msg(content="Updated Paneer Tikka to 2 in your ABC group order."),
        ],
        # Turn 3: allergen-conflicting group add blocked + removing host item blocked
        [
            _msg(
                tcs=[
                    _tc(
                        "g3",
                        "manage_group_order",
                        {"action": "add", "group_title": "ABC", "dish_id": "DG02", "quantity": 1},
                    ),
                    _tc(
                        "g4",
                        "manage_group_order",
                        {"action": "remove", "group_title": "ABC", "dish_id": "DG02"},
                    ),
                ]
            ),
            _msg(content="Could not add Peanut Noodles or remove another member's item."),
        ],
    ]
    cursor = {"t": 0, "s": 0}

    async def scripted_llm(
        messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> LLMResponse:
        if messages and messages[0]["role"] == "system":
            captured_system_prompts.append(str(messages[0]["content"]))
        step = scripts[cursor["t"]][cursor["s"]]
        cursor["s"] += 1
        return step

    ctrl = AgentController(llm_fn=scripted_llm)

    # Turn 1
    r1 = await ctrl.run_turn(
        db_session,
        friend_session,
        friend_mcp,
        "place DG01 in my cart and also save it in my ABC group order",
    )
    assert any(tr["tool_name"] == "add_to_cart" and tr["status"] == "ok" for tr in r1.tool_runs)
    assert any(
        tr["tool_name"] == "manage_group_order" and tr["status"] == "ok" for tr in r1.tool_runs
    )
    # Privacy check: friend's system context never sees host's peanut item or email
    assert "Peanut Noodles" not in captured_system_prompts[0]
    assert "@eval.local" not in captured_system_prompts[0]

    # Turn 2: update ABC qty to 2 without changing personal cart (still qty 1)
    cursor["t"], cursor["s"] = 1, 0
    await ctrl.run_turn(db_session, friend_session, friend_mcp, "update DG01 to 2 in ABC group")
    cart = client.get("/api/cart", headers=fh).json()
    assert cart["items"][0]["dish_id"] == "DG01" and cart["items"][0]["quantity"] == 1
    gview = client.get(f"/api/groups/{gid}", headers=fh).json()
    friend_items = [it for it in gview["items"] if it["dish_id"] == "DG01"]
    assert len(friend_items) == 1 and friend_items[0]["quantity"] == 2

    # Turn 3: peanut allergen conflict + cannot remove host's DG02
    cursor["t"], cursor["s"] = 2, 0
    r3 = await ctrl.run_turn(db_session, friend_session, friend_mcp, "add DG02 and remove DG02")
    codes = [tr.get("error_code") for tr in r3.tool_runs]
    assert "ALLERGEN_CONFLICT" in codes
    assert "NOT_FOUND" in codes

    # Host can also update their own item via Genie
    host_session = create_session(db_session, host_user)
    host_mcp = _TestClientMCPAdapter(client, host_tok)
    host_steps = [
        _msg(
            tcs=[
                _tc(
                    "h1",
                    "manage_group_order",
                    {
                        "action": "set_quantity",
                        "group_title": "ABC",
                        "dish_id": "DG02",
                        "quantity": 2,
                    },
                )
            ]
        ),
        _msg(content="Updated your Peanut Noodles to 2 in ABC."),
    ]
    hidx = {"i": 0}

    async def host_llm(
        messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> LLMResponse:
        resp = host_steps[hidx["i"]]
        hidx["i"] += 1
        return resp

    hr = await AgentController(llm_fn=host_llm).run_turn(
        db_session, host_session, host_mcp, "update DG02 to 2 in my ABC group"
    )
    assert hr.tool_runs[0]["status"] == "ok"
    gview2 = client.get(f"/api/groups/{gid}", headers=hh).json()
    host_items = [it for it in gview2["items"] if it["dish_id"] == "DG02"]
    assert len(host_items) == 1 and host_items[0]["quantity"] == 2


def test_pending_preview_snapshot_includes_items_and_restaurant() -> None:
    from app.agent.consent import build_pending_preview_snapshot

    snap = build_pending_preview_snapshot(
        {
            "confirmation_id": "conf_xyz",
            "restaurant_name": "Chaat Hub 1",
            "cart_version": 3,
            "profile_version": 1,
            "total": 686,
            "eta_minutes": 25,
            "items": [
                {
                    "dish_id": "D0001",
                    "name": "Mysore Masala Dosa",
                    "quantity": 2,
                    "line_total": 686,
                }
            ],
            "high_value_required": False,
            "high_value_approved": False,
            "expires_at": "2026-12-27T01:00:00Z",
        },
        created_turn_index=2,
    )
    assert snap["restaurant_name"] == "Chaat Hub 1"
    assert snap["items"] == [
        {"dish_id": "D0001", "name": "Mysore Masala Dosa", "quantity": 2, "line_total": 686}
    ]


async def test_genie_manage_group_order_create_and_share_link(
    client: TestClient, db_session: Session
) -> None:
    from typing import Any

    from app.agent.controller import AgentController, create_session
    from app.agent.policy import validate_tool_arguments
    from app.agent.providers import LLMResponse, LLMUsage, ToolCall
    from app.models.identity import User
    from tests.integration.test_agent_orchestration import _TestClientMCPAdapter

    _seed_group_fixture(db_session)
    host_tok = _mint(client, "veg", [], "Bengaluru", 5000)
    hh = {"Authorization": f"Bearer {host_tok}"}
    host_user = db_session.query(User).order_by(User.created_at.desc()).first()
    assert host_user is not None

    # /mcp contract stays at exact 8 tools
    mcp_probe = client.get("/mcp", headers=hh).json()
    assert len(mcp_probe["tools"]) == 8
    assert "manage_group_order" not in mcp_probe["tools"]

    session = create_session(db_session, host_user)
    steps = [
        LLMResponse(
            provider="nvidia",
            model="test",
            content="",
            tool_calls=[
                ToolCall(
                    id="c1",
                    name="manage_group_order",
                    raw_arguments='{"action": "create", "group_title": "super super"}',
                    arguments={"action": "create", "group_title": "super super"},
                )
            ],
            finish_reason="tool_calls",
            latency_ms=1.0,
            usage=LLMUsage(),
        ),
        LLMResponse(
            provider="nvidia",
            model="test",
            content="Created super super with your shareable invite link.",
            tool_calls=[],
            finish_reason="stop",
            latency_ms=1.0,
            usage=LLMUsage(),
        ),
    ]
    idx = {"i": 0}

    async def fake_llm(
        messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> LLMResponse:
        resp = steps[idx["i"]]
        idx["i"] += 1
        return resp

    res = await AgentController(llm_fn=fake_llm).run_turn(
        db_session,
        session,
        _TestClientMCPAdapter(client, host_tok),
        "make a new group for me name my group super super",
    )
    assert res.tool_runs[0]["status"] == "ok"
    created_payload = res.tool_runs[0]["result"]
    assert created_payload["action"] == "create"
    assert created_payload["group"]["title"] == "super super"
    assert created_payload["group"]["city"] == "Bengaluru"
    assert created_payload["invite_token"]
    assert f"/?group={created_payload['invite_token']}" in created_payload["share_url"]

    # Confirm persisted in DB and a same-city friend can actually join with returned token
    groups = client.get("/api/groups", headers=hh).json()
    assert any(g["id"] == created_payload["group"]["id"] for g in groups)

    friend_tok = _mint(client, "veg", ["peanut"], "Bengaluru", 2000)
    joined = client.post(
        "/api/groups/join",
        headers={"Authorization": f"Bearer {friend_tok}"},
        json={"invite_token": created_payload["invite_token"]},
    )
    assert joined.status_code == 200
    assert joined.json()["title"] == "super super"

    # Rejects empty/too-long group_title in validator
    ok_empty, _ = validate_tool_arguments(
        "manage_group_order", {"action": "create", "group_title": "   "}
    )
    assert ok_empty is False
    ok_long, _ = validate_tool_arguments(
        "manage_group_order", {"action": "create", "group_title": "x" * 121}
    )
    assert ok_long is False
