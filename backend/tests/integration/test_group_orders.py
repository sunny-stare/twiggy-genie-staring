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

    # Host adds DG02 (peanut) first -> locks group to RG01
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
