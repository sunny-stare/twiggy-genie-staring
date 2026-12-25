"""Tests for real Open-Meteo weather classification, fallback, caching, and 6 IST dayparts."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.services import preferences as pref_svc
from app.services import weather as weather_svc
from scripts.seed_catalogue import seed_from_dir

DATASET_DIR = Path(__file__).resolve().parents[3] / "data" / "raw" / "twiggy_genie_v1"


def test_classify_weather_conditions() -> None:
    assert weather_svc.classify_weather(24.0, 2.5, 61) == "rainy"
    assert weather_svc.classify_weather(34.5, 0.0, 0) == "hot"
    assert weather_svc.classify_weather(16.0, 0.0, 1) == "cool"
    assert weather_svc.classify_weather(25.0, 0.0, 3) == "cloudy"
    assert weather_svc.classify_weather(26.0, 0.0, 0) == "pleasant"


def test_get_city_weather_caches_and_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    weather_svc.clear_weather_cache()
    calls = 0

    class _FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "current": {
                    "temperature_2m": 23.4,
                    "precipitation": 1.2,
                    "weather_code": 61,
                }
            }

    def fake_get(*args, **kwargs):
        nonlocal calls
        calls += 1
        return _FakeResp()

    monkeypatch.setattr(httpx, "get", fake_get)
    s1 = weather_svc.get_city_weather("Bengaluru")
    s2 = weather_svc.get_city_weather("Bengaluru")
    assert s1.available is True
    assert s1.condition == "rainy"
    assert s1.cached is False
    assert s2.cached is True
    assert calls == 1

    # Network failure on uncached city MUST fail closed (never invent weather!)
    def fail_get(*args, **kwargs):
        raise httpx.ConnectTimeout("timeout")

    monkeypatch.setattr(httpx, "get", fail_get)
    s_err = weather_svc.get_city_weather("Mumbai")
    assert s_err.available is False
    assert s_err.condition is None
    assert s_err.temperature_c is None


def test_all_six_ist_dayparts_and_weather_picks_respect_policy(
    db_session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not DATASET_DIR.exists():
        return
    seed_from_dir(db_session, DATASET_DIR)
    weather_svc.clear_weather_cache()
    monkeypatch.setattr(
        weather_svc,
        "get_city_weather",
        lambda city: weather_svc.WeatherSnapshot(
            available=True,
            city=city,
            condition="rainy",
            temperature_c=22.0,
            precipitation_mm=2.0,
            weather_code=61,
            label="Rainy · 22°C",
            fetched_at=datetime.now(UTC).isoformat(),
            source="open-meteo",
        ),
    )

    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 400},
    ).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}

    for bucket in ("late_night", "early_morning", "morning", "afternoon", "evening", "night"):
        r = client.get(f"/api/recommendations?time_bucket={bucket}&include_weather=true", headers=h)
        assert r.status_code == 200
        body = r.json()
        assert body["time_bucket"] == bucket
        assert len(body["daypart_catalog"]) == 6
        assert body["weather"]["condition"] == "rainy"
        for p in body["time_of_day_picks"]:
            assert p["veg_type"] == "veg"
            assert "peanut" not in p["allergens"]
            assert p["current_price"] <= 400
        for wp in body["weather_picks"]:
            assert wp["veg_type"] == "veg"
            assert "peanut" not in wp["allergens"]
            assert wp["current_price"] <= 400

    late = pref_svc.resolve_ist_time_bucket(datetime(2026, 12, 26, 19, 0, tzinfo=UTC))
    assert late == "late_night"
