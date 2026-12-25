"""City-level weather lookup via Open-Meteo (free, keyless, non-sensitive).

Strict governance:
- Uses fixed city-center coordinates for the 6 supported cities (never precise GPS).
- Caches responses in-memory with a 15-minute TTL and 2.5s timeout.
- Fails closed to `available=False` on timeout/network/parse errors — NEVER invents weather.
- Strictly read-only metadata for ranking hints; never changes diet/allergen/budget authority.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Literal

import httpx
from pydantic import BaseModel

WeatherCondition = Literal["rainy", "hot", "cool", "cloudy", "pleasant"]

_CACHE_TTL_SECONDS = 900.0
_REQUEST_TIMEOUT_SECONDS = 2.5
_OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

CITY_COORDS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}

_RAIN_CODES = frozenset(
    {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}
)
_CLOUDY_CODES = frozenset({2, 3, 45, 48})


class WeatherSnapshot(BaseModel):
    available: bool
    city: str
    condition: WeatherCondition | None = None
    temperature_c: float | None = None
    precipitation_mm: float | None = None
    weather_code: int | None = None
    label: str
    fetched_at: str | None = None
    source: str = "open-meteo"
    cached: bool = False


_cache: dict[str, tuple[float, WeatherSnapshot]] = {}


def clear_weather_cache() -> None:
    """Clear in-memory weather cache (used in tests)."""
    _cache.clear()


def classify_weather(
    temperature_c: float,
    precipitation_mm: float,
    weather_code: int,
) -> WeatherCondition:
    """Deterministically map Open-Meteo current readings to a meal-mood bucket."""
    if precipitation_mm > 0.1 or weather_code in _RAIN_CODES:
        return "rainy"
    if temperature_c >= 31.0:
        return "hot"
    if temperature_c <= 20.0:
        return "cool"
    if weather_code in _CLOUDY_CODES:
        return "cloudy"
    return "pleasant"


def _condition_label(condition: WeatherCondition, temp_c: float) -> str:
    pretty = {
        "rainy": "Rainy",
        "hot": "Hot",
        "cool": "Cool",
        "cloudy": "Cloudy",
        "pleasant": "Pleasant",
    }[condition]
    return f"{pretty} · {round(temp_c)}°C"


def get_city_weather(city: str) -> WeatherSnapshot:
    """Fetch city-level current weather from Open-Meteo with TTL cache and safe fallback."""
    city_key = city.strip().lower()
    coords = CITY_COORDS.get(city_key)
    if coords is None:
        return WeatherSnapshot(
            available=False,
            city=city,
            label="Weather unavailable for city",
        )

    now_mono = time.monotonic()
    hit = _cache.get(city_key)
    if hit is not None and (now_mono - hit[0]) < _CACHE_TTL_SECONDS:
        return hit[1].model_copy(update={"cached": True})

    lat, lng = coords
    try:
        resp = httpx.get(
            _OPEN_METEO_URL,
            params={
                "latitude": lat,
                "longitude": lng,
                "current": "temperature_2m,precipitation,weather_code",
                "timezone": "Asia/Kolkata",
            },
            timeout=_REQUEST_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        payload = resp.json()
        current = payload.get("current") if isinstance(payload, dict) else None
        if not isinstance(current, dict):
            raise ValueError("Missing current object")
        temp_c = float(current["temperature_2m"])
        precip_mm = float(current.get("precipitation") or 0.0)
        code = int(current.get("weather_code") or 0)
    except Exception:
        return WeatherSnapshot(
            available=False,
            city=city,
            label="Weather unavailable right now",
        )

    condition = classify_weather(temp_c, precip_mm, code)
    snap = WeatherSnapshot(
        available=True,
        city=city,
        condition=condition,
        temperature_c=round(temp_c, 1),
        precipitation_mm=round(precip_mm, 2),
        weather_code=code,
        label=_condition_label(condition, temp_c),
        fetched_at=datetime.now(UTC).isoformat(),
        source="open-meteo",
        cached=False,
    )
    _cache[city_key] = (now_mono, snap)
    return snap
