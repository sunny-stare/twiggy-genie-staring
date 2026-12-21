"""Pydantic schemas and normalization helpers for identity & profiles."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]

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


class SignupRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(default="", max_length=120)
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru", max_length=64)
    budget: int | None = Field(default=500, ge=0)


class LoginRequest(BaseModel):
    email: str
    password: str


class AuthResponse(BaseModel):
    token: str
    user_id: str


class EvalTokenRequest(BaseModel):
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: int | None = Field(default=500, ge=0)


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
    version: int


class ProfileUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)
    diet: DietType | None = None
    allergens: list[str] | None = None
    city: str | None = Field(default=None, max_length=64)
    budget: int | None = Field(default=None, ge=0)
    expected_version: int | None = Field(default=None, ge=1)
