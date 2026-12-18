#!/usr/bin/env python3
"""Generate data/sample_procurement_synthetic.csv (~200 recipients, 5 planted)."""

from __future__ import annotations

import csv
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "sample_procurement_synthetic.csv"

HEADERS = [
    "recipient_name",
    "uei",
    "parent_company",
    "naics_code",
    "award_id",
    "agency",
    "award_amount_usd",
    "award_date",
    "set_aside_type",
    "claimed_size_standard_usd",
    "reported_revenue_usd",
    "reported_employees",
    "hubzone_flag",
    "veteran_owned_flag",
    "service_disabled_veteran_flag",
    "place_of_performance_state",
    "hq_state",
    "subcontractor_share_pct",
    "product_origin_country",
    "buy_american_certified",
    "cmmc_level_claimed",
    "cmmc_evidence_flag",
    "excluded_flag",
    "registration_lapsed_flag",
    "mentor_protege_flag",
    "joint_venture_flag",
    "size_averaging_ok_flag",
    "synthetic_tag",
]

NAICS = ["541511", "541512", "541330", "236220", "561210", "237310"]
AGENCIES = ["Department of Defense", "Department of Veterans Affairs", "GSA", "Department of Homeland Security"]
STATES = ["VA", "MD", "TX", "CA", "FL", "OH", "NY", "GA"]


def uei_for(i: int) -> str:
    return f"SYNTHUEI{i:04d}XX"


def normal(rng: random.Random, idx: int) -> dict:
    naics = rng.choice(NAICS)
    return {
        "recipient_name": f"NormalContractor{idx:03d} LLC",
        "uei": uei_for(idx),
        "parent_company": "",
        "naics_code": naics,
        "award_id": f"N{idx:05d}",
        "agency": rng.choice(AGENCIES),
        "award_amount_usd": round(rng.uniform(50000, 800000), 2),
        "award_date": "2023-06-15",
        "set_aside_type": rng.choice(["none", "small_business", "none", "none"]),
        "claimed_size_standard_usd": 34000000,
        "reported_revenue_usd": round(rng.uniform(1_000_000, 12_000_000), 2),
        "reported_employees": rng.randint(10, 120),
        "hubzone_flag": 0,
        "veteran_owned_flag": 0,
        "service_disabled_veteran_flag": 0,
        "place_of_performance_state": rng.choice(STATES),
        "hq_state": rng.choice(STATES),
        "subcontractor_share_pct": round(rng.uniform(5, 35), 1),
        "product_origin_country": "US",
        "buy_american_certified": 1,
        "cmmc_level_claimed": "",
        "cmmc_evidence_flag": "",
        "excluded_flag": 0,
        "registration_lapsed_flag": 0,
        "mentor_protege_flag": 0,
        "joint_venture_flag": 0,
        "size_averaging_ok_flag": 0,
        "synthetic_tag": "normal",
    }


def planted() -> list[dict]:
    return [
        {
            "recipient_name": "SYNTHETIC_SIZE_MISREP Oversize Inc",
            "uei": "SYNTHUEI0001XX",
            "parent_company": "",
            "naics_code": "541511",
            "award_id": "P-SIZE-001",
            "agency": "Department of Defense",
            "award_amount_usd": 2500000,
            "award_date": "2023-03-01",
            "set_aside_type": "small_business",
            "claimed_size_standard_usd": 34000000,
            "reported_revenue_usd": 90000000,  # >2x 34M
            "reported_employees": 400,
            "hubzone_flag": 0,
            "veteran_owned_flag": 0,
            "service_disabled_veteran_flag": 0,
            "place_of_performance_state": "VA",
            "hq_state": "VA",
            "subcontractor_share_pct": 20,
            "product_origin_country": "US",
            "buy_american_certified": 1,
            "cmmc_level_claimed": "",
            "cmmc_evidence_flag": "",
            "excluded_flag": 0,
            "registration_lapsed_flag": 0,
            "mentor_protege_flag": 0,
            "joint_venture_flag": 0,
            "size_averaging_ok_flag": 0,
            "synthetic_tag": "planted_size_misrepresentation",
        },
        {
            "recipient_name": "SYNTHETIC_PASS_THROUGH ShellCo LLC",
            "uei": "SYNTHUEI0002XX",
            "parent_company": "",
            "naics_code": "541512",
            "award_id": "P-PASS-002",
            "agency": "GSA",
            "award_amount_usd": 1800000,
            "award_date": "2023-04-01",
            "set_aside_type": "small_business",
            "claimed_size_standard_usd": 34000000,
            "reported_revenue_usd": 8000000,
            "reported_employees": 25,
            "hubzone_flag": 0,
            "veteran_owned_flag": 0,
            "service_disabled_veteran_flag": 0,
            "place_of_performance_state": "MD",
            "hq_state": "MD",
            "subcontractor_share_pct": 85,  # >75 severe
            "product_origin_country": "US",
            "buy_american_certified": 0,
            "cmmc_level_claimed": "",
            "cmmc_evidence_flag": "",
            "excluded_flag": 0,
            "registration_lapsed_flag": 0,
            "mentor_protege_flag": 0,
            "joint_venture_flag": 0,
            "size_averaging_ok_flag": 0,
            "synthetic_tag": "planted_pass_through",
        },
        {
            "recipient_name": "SYNTHETIC_EXCLUDED Recipient LLC",
            "uei": "SYNTHUEI0003XX",
            "parent_company": "",
            "naics_code": "236220",
            "award_id": "P-EXCL-003",
            "agency": "Department of Veterans Affairs",
            "award_amount_usd": 950000,
            "award_date": "2023-05-01",
            "set_aside_type": "small_business",
            "claimed_size_standard_usd": 45000000,
            "reported_revenue_usd": 5000000,
            "reported_employees": 40,
            "hubzone_flag": 0,
            "veteran_owned_flag": 0,
            "service_disabled_veteran_flag": 0,
            "place_of_performance_state": "TX",
            "hq_state": "TX",
            "subcontractor_share_pct": 15,
            "product_origin_country": "US",
            "buy_american_certified": 1,
            "cmmc_level_claimed": "",
            "cmmc_evidence_flag": "",
            "excluded_flag": 1,
            "registration_lapsed_flag": 0,
            "mentor_protege_flag": 0,
            "joint_venture_flag": 0,
            "size_averaging_ok_flag": 0,
            "synthetic_tag": "planted_excluded_recipient",
        },
        {
            "recipient_name": "SYNTHETIC_GROWING_SB Averaging OK Inc",
            "uei": "SYNTHUEI0004XX",
            "parent_company": "",
            "naics_code": "541511",
            "award_id": "P-GROW-004",
            "agency": "GSA",
            "award_amount_usd": 1200000,
            "award_date": "2023-07-01",
            "set_aside_type": "small_business",
            "claimed_size_standard_usd": 34000000,
            "reported_revenue_usd": 38000000,  # slightly over single-year, but averaging ok
            "reported_employees": 90,
            "hubzone_flag": 0,
            "veteran_owned_flag": 0,
            "service_disabled_veteran_flag": 0,
            "place_of_performance_state": "VA",
            "hq_state": "VA",
            "subcontractor_share_pct": 25,
            "product_origin_country": "US",
            "buy_american_certified": 1,
            "cmmc_level_claimed": "",
            "cmmc_evidence_flag": "",
            "excluded_flag": 0,
            "registration_lapsed_flag": 0,
            "mentor_protege_flag": 0,
            "joint_venture_flag": 0,
            "size_averaging_ok_flag": 1,
            "synthetic_tag": "planted_growing_sb_should_explain",
        },
        {
            "recipient_name": "SYNTHETIC_MENTOR_PROTEGE JV Partners",
            "uei": "SYNTHUEI0005XX",
            "parent_company": "",
            "naics_code": "541512",
            "award_id": "P-MP-005",
            "agency": "Department of Defense",
            "award_amount_usd": 2200000,
            "award_date": "2023-08-01",
            "set_aside_type": "small_business",
            "claimed_size_standard_usd": 34000000,
            "reported_revenue_usd": 15000000,
            "reported_employees": 60,
            "hubzone_flag": 0,
            "veteran_owned_flag": 0,
            "service_disabled_veteran_flag": 0,
            "place_of_performance_state": "MD",
            "hq_state": "MD",
            "subcontractor_share_pct": 55,  # elevated but mentor-protege explains
            "product_origin_country": "US",
            "buy_american_certified": 1,
            "cmmc_level_claimed": 2,
            "cmmc_evidence_flag": 1,
            "excluded_flag": 0,
            "registration_lapsed_flag": 0,
            "mentor_protege_flag": 1,
            "joint_venture_flag": 1,
            "size_averaging_ok_flag": 0,
            "synthetic_tag": "planted_mentor_protege_should_explain",
        },
    ]


def main() -> None:
    rng = random.Random(7)
    rows = planted()
    existing = {r["uei"] for r in rows}
    idx = 100
    while len(existing) < 200:
        row = normal(rng, idx)
        if row["uei"] not in existing:
            rows.append(row)
            existing.add(row["uei"])
        idx += 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=HEADERS)
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {OUT} with {len(rows)} rows, {len(existing)} recipients")


if __name__ == "__main__":
    main()
