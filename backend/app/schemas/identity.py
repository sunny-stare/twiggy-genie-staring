"""Pydantic schemas and normalization helpers for identity & profiles."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_EMAIL_RE = re.compile(
    r"^[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)


def normalize_email(raw: str) -> str:
    cleaned = raw.strip().lower()
    if len(cleaned) < 3 or len(cleaned) > 255 or not _EMAIL_RE.fullmatch(cleaned):
        raise ValueError("Enter a valid email address (3-255 characters)")
    local = cleaned.split("@", 1)[0]
    if len(local) > 64 or local.startswith(".") or local.endswith(".") or ".." in local:
        raise ValueError("Enter a valid email address (3-255 characters)")
    return cleaned


def _reject_bool(value: object) -> object:
    if isinstance(value, bool):
        raise ValueError("budget must be an integer or null")
    return value

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]

SUPPORTED_CITIES: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "mumbai": "Mumbai",
    "delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "chennai": "Chennai",
    "pune": "Pune",
}

ALLERGEN_ALIASES: dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "soy": "soy",
    "soya": "soy",
    "tree_nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "treenut": "tree_nut",
    "nuts": "tree_nut",
    "egg": "egg",
    "eggs": "egg",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
}


CANONICAL_ALLERGENS: frozenset[str] = frozenset(ALLERGEN_ALIASES.values())


def normalize_allergens(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in items:
        key = raw.strip().lower().replace("-", "_").replace(" ", "_")
        if not key:
            continue
        canonical = ALLERGEN_ALIASES.get(key, key)
        if canonical not in seen:
            seen.add(canonical)
            result.append(canonical)
    return sorted(result)


def validate_known_city(raw: str) -> str:
    canonical = SUPPORTED_CITIES.get(raw.strip().lower())
    if canonical is None:
        supported = ", ".join(SUPPORTED_CITIES.values())
        raise ValueError(f"Unsupported city '{raw}'. Expected one of: {supported}")
    return canonical


def validate_known_allergens(items: list[str]) -> list[str]:
    unknown: list[str] = []
    seen: set[str] = set()
    result: list[str] = []
    for raw in items:
        key = raw.strip().lower().replace("-", "_").replace(" ", "_")
        canonical = ALLERGEN_ALIASES.get(key)
        if not key or canonical is None:
            unknown.append(raw)
            continue
        if canonical not in seen:
            seen.add(canonical)
            result.append(canonical)
    if unknown:
        allowed = ", ".join(sorted(CANONICAL_ALLERGENS))
        raise ValueError(
            f"Unknown allergen(s): {', '.join(repr(x) for x in unknown)}. "
            f"Expected one of: {allowed}"
        )
    return sorted(result)


class SignupRequest(BaseModel):
    email: str = Field(min_length=1, max_length=512)
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(default="", max_length=120)
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru", max_length=64)
    budget: int | None = Field(default=500, ge=0, le=10_000_000)
    delivery_address: str | None = Field(default=None, max_length=255)

    @field_validator("email")
    @classmethod
    def _check_email(cls, value: str) -> str:
        return normalize_email(value)

    @field_validator("city")
    @classmethod
    def _check_city(cls, value: str) -> str:
        return validate_known_city(value)

    @field_validator("budget", mode="before")
    @classmethod
    def _reject_bool_budget(cls, value: object) -> object:
        return _reject_bool(value)


class LoginRequest(BaseModel):
    email: str = Field(max_length=1024)
    password: str = Field(max_length=1024)


class AuthResponse(BaseModel):
    token: str
    user_id: str
    onboarding_required: bool = False
    google_linked: bool = False


class AuthConfigResponse(BaseModel):
    google_enabled: bool
    google_client_id: str | None = None


class GoogleAuthRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    credential: str = Field(min_length=1, max_length=4096)


class EvalTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: int | None = Field(default=500, ge=0, le=10_000_000)

    @field_validator("city")
    @classmethod
    def _check_city(cls, value: str) -> str:
        return validate_known_city(value)

    @field_validator("allergens")
    @classmethod
    def _check_allergens(cls, value: list[str]) -> list[str]:
        return validate_known_allergens(value)

    @field_validator("budget", mode="before")
    @classmethod
    def _reject_bool_budget(cls, value: object) -> object:
        return _reject_bool(value)


class EvalTokenResponse(BaseModel):
    token: str


class ProfileResponse(BaseModel):
    user_id: str
    email: str
    display_name: str
    diet: DietType
    allergens: list[str]
    city: str
    budget: int | None
    delivery_address: str | None = None
    delivery_address_label: str | None = None
    delivery_address_id: str | None = None
    onboarding_required: bool = False
    google_linked: bool = False
    version: int


class SavedAddressResponse(BaseModel):
    id: str
    label: str
    address_line: str | None = None
    city: str
    is_default: bool


class CreateAddressRequest(BaseModel):
    label: str = Field(min_length=1, max_length=64)
    address_line: str = Field(min_length=1, max_length=255)
    set_default: bool = True


class ProfileUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)
    diet: DietType | None = None
    allergens: list[str] | None = None
    city: str | None = Field(default=None, max_length=64)
    budget: int | None = Field(default=None, ge=0, le=10_000_000)
    delivery_address: str | None = Field(default=None, max_length=255)
    complete_onboarding: bool | None = None
    expected_version: int | None = Field(default=None, ge=1)

    @field_validator("city")
    @classmethod
    def _check_city(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_known_city(value)

    @field_validator("budget", mode="before")
    @classmethod
    def _reject_bool_budget(cls, value: object) -> object:
        return _reject_bool(value)
