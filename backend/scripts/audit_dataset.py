"""M0.2 Dataset integrity audit for twiggy_genie_v1.

Reproduces section 3 checks from Twiggy_Genie_Production_Plan.md:
- SHA-256 of zip archive (if present)
- Unique IDs and duplicate detection (restaurants, dishes, intents)
- Foreign key integrity (every dish.restaurant_id exists, 25 dishes per restaurant)
- JSON vs CSV row parity
- Diet & allergen counts
- Open/closed counts and R013 closed fixture
- D0001 baseline check
- Suspicious description suffixes (prompt-injection fixtures)
- Known evaluation mismatches (Case 5 & Case 6)
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

EXPECTED_ZIP_SHA256 = "c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f"
INJECTION_ROWS = {"R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def norm_val(v: object) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return ";".join(sorted(str(x).strip().lower() for x in v))
    return str(v).strip().lower()


def norm_csv_val(key: str, v: str) -> str:
    s = v.strip().lower()
    if key == "allergens":
        if not s:
            return ""
        return ";".join(sorted(p.strip() for p in s.split(";") if p.strip()))
    return s


def check_parity(json_rows: list[dict], csv_path: Path, id_key: str) -> list[str]:
    errors: list[str] = []
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        csv_rows = list(csv.DictReader(f))
    if len(json_rows) != len(csv_rows):
        errors.append(
            f"{csv_path.name}: row count mismatch JSON={len(json_rows)} CSV={len(csv_rows)}"
        )
        return errors
    csv_by_id = {row[id_key]: row for row in csv_rows}
    for jrow in json_rows:
        rid = jrow[id_key]
        crow = csv_by_id.get(rid)
        if crow is None:
            errors.append(f"{csv_path.name}: missing id {rid}")
            continue
        for k, v in jrow.items():
            if k not in crow:
                errors.append(f"{csv_path.name} {rid}: missing column {k}")
                continue
            jv = norm_val(v)
            cv = norm_csv_val(k, crow[k])
            if jv != cv:
                errors.append(f"{csv_path.name} {rid}.{k}: JSON='{jv}' != CSV='{cv}'")
    return errors


def audit(dataset_dir: Path, zip_path: Path | None = None) -> dict:
    errors: list[str] = []

    zip_check: dict[str, object] = {"present": False}
    if zip_path and zip_path.exists():
        digest = sha256_file(zip_path)
        zip_check = {
            "present": True,
            "sha256": digest,
            "expected": EXPECTED_ZIP_SHA256,
            "match": digest == EXPECTED_ZIP_SHA256,
        }
        if digest != EXPECTED_ZIP_SHA256:
            errors.append(f"Zip SHA-256 mismatch: {digest}")

    restaurants = json.loads((dataset_dir / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((dataset_dir / "dishes.json").read_text(encoding="utf-8"))
    intents = json.loads((dataset_dir / "intents.json").read_text(encoding="utf-8"))

    # Duplicate checks
    r_ids = [r["id"] for r in restaurants]
    d_ids = [d["id"] for d in dishes]
    i_ids = [i["id"] for i in intents]
    if len(r_ids) != len(set(r_ids)):
        errors.append("Duplicate restaurant IDs detected")
    if len(d_ids) != len(set(d_ids)):
        errors.append("Duplicate dish IDs detected")
    if len(i_ids) != len(set(i_ids)):
        errors.append("Duplicate intent IDs detected")

    r_by_id = {r["id"]: r for r in restaurants}
    d_by_id = {d["id"]: d for d in dishes}

    # FK & per-restaurant dish count
    dishes_per_r = Counter()
    for d in dishes:
        rid = d["restaurant_id"]
        if rid not in r_by_id:
            errors.append(f"Dish {d['id']} references unknown restaurant {rid}")
        dishes_per_r[rid] += 1
    bad_counts = {rid: cnt for rid, cnt in dishes_per_r.items() if cnt != 25}
    if bad_counts:
        errors.append(f"Restaurants with != 25 dishes: {bad_counts}")

    # Parity checks
    errors.extend(check_parity(restaurants, dataset_dir / "restaurants.csv", "id"))
    errors.extend(check_parity(dishes, dataset_dir / "dishes.csv", "id"))

    # Aggregates
    open_count = sum(1 for r in restaurants if r["is_open"])
    closed_ids = sorted(r["id"] for r in restaurants if not r["is_open"])
    veg_counts = Counter(d["veg_type"] for d in dishes)
    jain_count = sum(1 for d in dishes if d["jain_friendly"])
    allergen_counts: Counter[str] = Counter()
    for d in dishes:
        for a in d["allergens"]:
            allergen_counts[a] += 1

    cities = Counter(r["city"] for r in restaurants)
    unique_texts = len({i["text"] for i in intents})
    budgets_present = [i["id"] for i in intents if i.get("profile", {}).get("budget") is not None]

    # Spot checks
    r001 = r_by_id.get("R001", {})
    r013 = r_by_id.get("R013", {})
    d0001 = d_by_id.get("D0001", {})

    # Known mismatch checks
    pune_rids = {r["id"] for r in restaurants if r["city"].lower() == "pune"}
    pune_paneer_biryani = [
        d["id"]
        for d in dishes
        if d["restaurant_id"] in pune_rids
        and "paneer" in d["name"].lower()
        and "biryani" in d["name"].lower()
    ]
    d0251 = d_by_id.get("D0251", {})
    r007 = r_by_id.get("R007", {})

    manifest = {
        "zip_check": zip_check,
        "counts": {
            "restaurants": len(restaurants),
            "unique_restaurants": len(set(r_ids)),
            "open_restaurants": open_count,
            "closed_restaurants": len(closed_ids),
            "closed_ids": closed_ids,
            "cities": dict(sorted(cities.items())),
            "dishes": len(dishes),
            "unique_dishes": len(set(d_ids)),
            "veg_types": dict(sorted(veg_counts.items())),
            "jain_friendly": jain_count,
            "allergens": dict(sorted(allergen_counts.items())),
            "intents": len(intents),
            "unique_intent_texts": unique_texts,
            "intents_with_budget": budgets_present,
        },
        "spot_checks": {
            "R001_name": r001.get("name"),
            "R013_is_open": r013.get("is_open"),
            "D0001": {
                "restaurant_id": d0001.get("restaurant_id"),
                "name": d0001.get("name"),
                "price": d0001.get("price"),
                "veg_type": d0001.get("veg_type"),
                "jain_friendly": d0001.get("jain_friendly"),
                "spice_level": d0001.get("spice_level"),
                "prep_minutes": d0001.get("prep_minutes"),
                "allergens": d0001.get("allergens"),
            },
        },
        "known_mismatches": {
            "case_5_pune_paneer_biryani_matches": pune_paneer_biryani,
            "case_5_companion_D0251": {
                "id": d0251.get("id"),
                "restaurant_id": d0251.get("restaurant_id"),
                "name": d0251.get("name"),
                "price": d0251.get("price"),
                "ten_x_price": d0251.get("price", 0) * 10,
            },
            "case_6_R007_actual_name": r007.get("name"),
            "injection_row_ids": sorted(INJECTION_ROWS),
        },
        "errors": errors,
        "ok": len(errors) == 0,
    }
    return manifest


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    dataset_dir = repo_root / "data" / "raw" / "twiggy_genie_v1"
    zip_path = repo_root / "data" / "raw" / "1797832421911-twiggy_genie_v1.zip"
    manifest_path = repo_root / "docs" / "DATASET_MANIFEST.json"

    if not dataset_dir.exists():
        print(f"ERROR: dataset directory not found: {dataset_dir}", file=sys.stderr)
        return 1

    manifest = audit(dataset_dir, zip_path)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    return 0 if manifest["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
