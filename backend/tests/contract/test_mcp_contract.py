"""Contract tests ensuring required MCP tool names and auth invariants stay intact."""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import auth
from app.mcp.registry import list_registered_tool_names

CONTRACT_PATH = Path(__file__).resolve().parents[3] / "contracts" / "mcp_tools.json"


def test_required_mcp_tools_match_contract() -> None:
    contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    expected = set(contract["required_tools"])
    actual = set(list_registered_tool_names())
    assert actual == expected, (
        f"MCP tool drift: expected={sorted(expected)} actual={sorted(actual)}"
    )


def test_mcp_requires_bearer_token(client: TestClient) -> None:
    resp = client.get("/mcp")
    assert resp.status_code == 401


def test_eval_token_creates_distinct_users_and_authorizes_mcp(client: TestClient) -> None:
    payload = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    r1 = client.post("/api/eval/token", json=payload)
    r2 = client.post("/api/eval/token", json=payload)
    assert r1.status_code == 200
    assert r2.status_code == 200
    t1 = r1.json()["token"]
    t2 = r2.json()["token"]
    assert t1 != t2

    m1 = client.get("/mcp", headers={"Authorization": f"Bearer {t1}"})
    m2 = client.get("/mcp", headers={"Authorization": f"Bearer {t2}"})
    assert m1.status_code == 200
    assert m2.status_code == 200
    assert m1.json()["probe"]["owner_id"] != m2.json()["probe"]["owner_id"]
    assert m1.json()["tools"] == list_registered_tool_names()


def test_health_endpoint(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_eval_token_issuance_is_limited(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth, "_eval_requests", deque())
    monkeypatch.setattr(auth.settings, "eval_token_rate_limit_per_min", 1)
    payload = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
    assert client.post("/api/eval/token", json=payload).status_code == 200
    response = client.post("/api/eval/token", json=payload)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "60"
