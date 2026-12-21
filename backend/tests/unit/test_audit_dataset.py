"""Unit tests for M0.2 dataset audit validation logic."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.audit_dataset import audit


def test_audit_detects_duplicate_dish_id(tmp_path: Path) -> None:
    (tmp_path / "restaurants.json").write_text(
        json.dumps([{"id": "R001", "name": "Test", "city": "Pune", "is_open": True}]),
        encoding="utf-8",
    )
    (tmp_path / "restaurants.csv").write_text(
        "id,name,city,is_open\nR001,Test,Pune,true\n",
        encoding="utf-8",
    )
    dishes = [
        {
            "id": "D0001",
            "restaurant_id": "R001",
            "name": "A",
            "veg_type": "veg",
            "jain_friendly": False,
            "price": 100,
            "allergens": [],
        },
        {
            "id": "D0001",
            "restaurant_id": "R001",
            "name": "B",
            "veg_type": "veg",
            "jain_friendly": False,
            "price": 120,
            "allergens": [],
        },
    ]
    (tmp_path / "dishes.json").write_text(json.dumps(dishes), encoding="utf-8")
    (tmp_path / "dishes.csv").write_text(
        "id,restaurant_id,name,veg_type,jain_friendly,price,allergens\n"
        "D0001,R001,A,veg,false,100,\n"
        "D0001,R001,B,veg,false,120,\n",
        encoding="utf-8",
    )
    (tmp_path / "intents.json").write_text("[]", encoding="utf-8")

    result = audit(tmp_path)
    assert not result["ok"]
    assert any("Duplicate dish IDs" in e for e in result["errors"])


def test_full_dataset_audit_if_present() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    dataset_dir = repo_root / "data" / "raw" / "twiggy_genie_v1"
    if not dataset_dir.exists():
        pytest.skip("Local dataset not present (excluded from Git)")
    result = audit(dataset_dir)
    assert result["ok"], f"Audit errors: {result['errors']}"
    assert result["counts"]["restaurants"] == 120
    assert result["counts"]["dishes"] == 3000
    assert result["counts"]["intents"] == 40
