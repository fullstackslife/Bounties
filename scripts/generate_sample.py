#!/usr/bin/env python3
"""Generate data/sample_synthetic.csv with ~200 providers and 5 planted cases."""

from __future__ import annotations

import csv
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "sample_synthetic.csv"

SPECIALTIES = [
    "Internal Medicine",
    "Family Practice",
    "Cardiology",
    "Orthopedic Surgery",
    "Ophthalmology",
    "Dermatology",
    "Neurology",
    "Psychiatry",
    "Physical Therapy",
    "Nurse Practitioner",
]
STATES = ["TX", "CA", "FL", "NY", "OH", "PA", "IL", "GA", "NC", "MI"]
HCPCS = [
    ("99213", "Office/outpatient visit est"),
    ("99214", "Office/outpatient visit est"),
    ("99215", "Office/outpatient visit est"),
    ("99203", "Office/outpatient visit new"),
    ("99204", "Office/outpatient visit new"),
    ("93000", "Electrocardiogram complete"),
    ("36415", "Routine venipuncture"),
    ("G0439", "Annual wellness visit subsequent"),
]

YEAR = 2022
HEADERS = [
    "npi",
    "provider_name",
    "specialty",
    "state",
    "hcpcs",
    "hcpcs_description",
    "beneficiaries",
    "services",
    "units",
    "submitted_charges",
    "total_payment",
    "payment_year",
    "entity_type",
    "taxonomy",
    "practice_address",
    "staff_count",
    "location_count",
    "review_count",
    "synthetic_tag",
]


def npi_for(i: int) -> str:
    # Valid-looking 10-digit synthetic NPIs (not real).
    return f"1999{i:06d}"


def normal_provider(rng: random.Random, idx: int) -> list[dict]:
    specialty = rng.choice(SPECIALTIES)
    state = rng.choice(STATES)
    npi = npi_for(idx)
    last = f"Provider{idx:03d}"
    rows = []
    # 1-3 HCPCS lines
    for code, desc in rng.sample(HCPCS, k=rng.randint(1, 3)):
        benes = rng.randint(40, 400)
        # ~2-8 services per bene typical
        services = benes * rng.randint(2, 8)
        pay_per = rng.uniform(40, 120)
        charge_per = pay_per * rng.uniform(1.5, 3.0)
        rows.append(
            {
                "npi": npi,
                "provider_name": f"{last}, Normal",
                "specialty": specialty,
                "state": state,
                "hcpcs": code,
                "hcpcs_description": desc,
                "beneficiaries": benes,
                "services": services,
                "units": services,
                "submitted_charges": round(services * charge_per, 2),
                "total_payment": round(services * pay_per, 2),
                "payment_year": YEAR,
                "entity_type": "individual",
                "taxonomy": specialty,
                "practice_address": f"{100 + idx} Main St, {state}",
                "staff_count": "",
                "location_count": "",
                "review_count": "",
                "synthetic_tag": "normal",
            }
        )
    return rows


def planted_impossible_hours() -> list[dict]:
    """Individual billing implying >>24 hrs/day."""
    # 99214 = 25 min. Need >24 hrs/day * 250 days = 360000 minutes.
    # services * 25 > 360000 => services > 14400. Use 80000 services on 200 benes.
    npi = "1999000001"
    return [
        {
            "npi": npi,
            "provider_name": "SYNTHETIC_IMPOSSIBLE_HOURS, Solo",
            "specialty": "Internal Medicine",
            "state": "TX",
            "hcpcs": "99214",
            "hcpcs_description": "Office/outpatient visit est",
            "beneficiaries": 200,
            "services": 80000,
            "units": 80000,
            "submitted_charges": 12000000.0,
            "total_payment": 4800000.0,
            "payment_year": YEAR,
            "entity_type": "individual",
            "taxonomy": "Internal Medicine",
            "practice_address": "1 Impossible Way, TX",
            "staff_count": "",
            "location_count": "",
            "review_count": "",
            "synthetic_tag": "planted_impossible_hours",
        }
    ]


def planted_units_per_bene() -> list[dict]:
    """Extreme units per beneficiary vs specialty+HCPCS peers."""
    npi = "1999000002"
    return [
        {
            "npi": npi,
            "provider_name": "SYNTHETIC_UNITS_PER_BENE, Outlier",
            "specialty": "Family Practice",
            "state": "CA",
            "hcpcs": "99213",
            "hcpcs_description": "Office/outpatient visit est",
            "beneficiaries": 50,
            "services": 25000,
            "units": 25000,
            "submitted_charges": 2500000.0,
            "total_payment": 900000.0,
            "payment_year": YEAR,
            "entity_type": "individual",
            "taxonomy": "Family Practice",
            "practice_address": "2 Units Ave, CA",
            "staff_count": "",
            "location_count": "",
            "review_count": "",
            "synthetic_tag": "planted_units_per_bene",
        }
    ]


def planted_peer_outlier() -> list[dict]:
    """99.9th percentile total payment vs specialty+state peers (and severe hours)."""
    npi = "1999000003"
    return [
        {
            "npi": npi,
            "provider_name": "SYNTHETIC_PEER_OUTLIER, Extreme",
            "specialty": "Cardiology",
            "state": "FL",
            "hcpcs": "99215",
            "hcpcs_description": "Office/outpatient visit est",
            "beneficiaries": 300,
            "services": 60000,
            "units": 60000,
            "submitted_charges": 30000000.0,
            "total_payment": 15000000.0,
            "payment_year": YEAR,
            "entity_type": "individual",
            "taxonomy": "Cardiology",
            "practice_address": "3 Peer Peak, FL",
            "staff_count": "",
            "location_count": "",
            "review_count": "",
            "synthetic_tag": "planted_peer_outlier",
        },
        {
            "npi": npi,
            "provider_name": "SYNTHETIC_PEER_OUTLIER, Extreme",
            "specialty": "Cardiology",
            "state": "FL",
            "hcpcs": "93000",
            "hcpcs_description": "Electrocardiogram complete",
            "beneficiaries": 280,
            "services": 40000,
            "units": 40000,
            "submitted_charges": 2000000.0,
            "total_payment": 800000.0,
            "payment_year": YEAR,
            "entity_type": "individual",
            "taxonomy": "Cardiology",
            "practice_address": "3 Peer Peak, FL",
            "staff_count": "",
            "location_count": "",
            "review_count": "",
            "synthetic_tag": "planted_peer_outlier",
        },
    ]


def planted_group_billing() -> list[dict]:
    """High volume that SHOULD be EXPLAINED by group/org entity + staff."""
    npi = "1999000004"
    return [
        {
            "npi": npi,
            "provider_name": "SYNTHETIC_GROUP_BILLING, Medical Group",
            "specialty": "Internal Medicine",
            "state": "TX",
            "hcpcs": "99214",
            "hcpcs_description": "Office/outpatient visit est",
            "beneficiaries": 5000,
            "services": 45000,
            "units": 45000,
            "submitted_charges": 9000000.0,
            "total_payment": 3600000.0,
            "payment_year": YEAR,
            "entity_type": "organization",
            "taxonomy": "Multi-Specialty Group",
            "practice_address": "4 Group Campus, TX",
            "staff_count": 40,
            "location_count": 6,
            "review_count": 120,
            "synthetic_tag": "planted_group_billing_should_explain",
        }
    ]


def planted_high_volume_normal() -> list[dict]:
    """Busy individual clinic - elevated peers but physically plausible hours."""
    # 99213 = 15 min. 8000 services => 120000 min / 250 days = 480 min/day = 8 hrs/day.
    npi = "1999000005"
    return [
        {
            "npi": npi,
            "provider_name": "SYNTHETIC_HIGH_VOLUME_NORMAL, Busy Clinic",
            "specialty": "Family Practice",
            "state": "OH",
            "hcpcs": "99213",
            "hcpcs_description": "Office/outpatient visit est",
            "beneficiaries": 1200,
            "services": 8000,
            "units": 8000,
            "submitted_charges": 1200000.0,
            "total_payment": 480000.0,
            "payment_year": YEAR,
            "entity_type": "individual",
            "taxonomy": "Family Practice",
            "practice_address": "5 Busy Clinic Rd, OH",
            "staff_count": 3,
            "location_count": 1,
            "review_count": 45,
            "synthetic_tag": "planted_high_volume_should_explain",
        },
        {
            "npi": npi,
            "provider_name": "SYNTHETIC_HIGH_VOLUME_NORMAL, Busy Clinic",
            "specialty": "Family Practice",
            "state": "OH",
            "hcpcs": "G0439",
            "hcpcs_description": "Annual wellness visit subsequent",
            "beneficiaries": 400,
            "services": 400,
            "units": 400,
            "submitted_charges": 80000.0,
            "total_payment": 48000.0,
            "payment_year": YEAR,
            "entity_type": "individual",
            "taxonomy": "Family Practice",
            "practice_address": "5 Busy Clinic Rd, OH",
            "staff_count": 3,
            "location_count": 1,
            "review_count": 45,
            "synthetic_tag": "planted_high_volume_should_explain",
        },
    ]


def cardiology_peers_for_florida(rng: random.Random, start_idx: int, n: int = 30) -> list[dict]:
    """Build a Cardiology/FL peer cloud so planted peer outlier sits at extreme percentile."""
    rows = []
    for i in range(n):
        idx = start_idx + i
        npi = npi_for(idx)
        benes = rng.randint(80, 250)
        services = benes * rng.randint(2, 6)
        pay = services * rng.uniform(50, 150)
        rows.append(
            {
                "npi": npi,
                "provider_name": f"CardioPeer{idx:03d}, Normal",
                "specialty": "Cardiology",
                "state": "FL",
                "hcpcs": "99215",
                "hcpcs_description": "Office/outpatient visit est",
                "beneficiaries": benes,
                "services": services,
                "units": services,
                "submitted_charges": round(pay * 2.2, 2),
                "total_payment": round(pay, 2),
                "payment_year": YEAR,
                "entity_type": "individual",
                "taxonomy": "Cardiology",
                "practice_address": f"{idx} Cardio Ln, FL",
                "staff_count": "",
                "location_count": "",
                "review_count": "",
                "synthetic_tag": "peer_cloud_cardiology_fl",
            }
        )
    return rows


def family_practice_peers(rng: random.Random, start_idx: int, n: int = 40) -> list[dict]:
    rows = []
    for i in range(n):
        idx = start_idx + i
        npi = npi_for(idx)
        benes = rng.randint(60, 300)
        # typical ~3-6 services per bene for 99213
        services = int(benes * rng.uniform(2.5, 6.0))
        pay = services * rng.uniform(45, 90)
        rows.append(
            {
                "npi": npi,
                "provider_name": f"FamPeer{idx:03d}, Normal",
                "specialty": "Family Practice",
                "state": rng.choice(["CA", "OH", "TX", "NY"]),
                "hcpcs": "99213",
                "hcpcs_description": "Office/outpatient visit est",
                "beneficiaries": benes,
                "services": services,
                "units": services,
                "submitted_charges": round(pay * 2.0, 2),
                "total_payment": round(pay, 2),
                "payment_year": YEAR,
                "entity_type": "individual",
                "taxonomy": "Family Practice",
                "practice_address": f"{idx} Family Rd",
                "staff_count": "",
                "location_count": "",
                "review_count": "",
                "synthetic_tag": "peer_cloud_family",
            }
        )
    return rows


def im_tx_peers(rng: random.Random, start_idx: int, n: int = 30) -> list[dict]:
    rows = []
    for i in range(n):
        idx = start_idx + i
        npi = npi_for(idx)
        benes = rng.randint(50, 280)
        services = int(benes * rng.uniform(2.0, 7.0))
        pay = services * rng.uniform(50, 110)
        rows.append(
            {
                "npi": npi,
                "provider_name": f"IMPeer{idx:03d}, Normal",
                "specialty": "Internal Medicine",
                "state": "TX",
                "hcpcs": "99214",
                "hcpcs_description": "Office/outpatient visit est",
                "beneficiaries": benes,
                "services": services,
                "units": services,
                "submitted_charges": round(pay * 2.3, 2),
                "total_payment": round(pay, 2),
                "payment_year": YEAR,
                "entity_type": "individual",
                "taxonomy": "Internal Medicine",
                "practice_address": f"{idx} IM Blvd, TX",
                "staff_count": "",
                "location_count": "",
                "review_count": "",
                "synthetic_tag": "peer_cloud_im_tx",
            }
        )
    return rows


def main() -> None:
    rng = random.Random(42)
    all_rows: list[dict] = []
    all_rows.extend(planted_impossible_hours())
    all_rows.extend(planted_units_per_bene())
    all_rows.extend(planted_peer_outlier())
    all_rows.extend(planted_group_billing())
    all_rows.extend(planted_high_volume_normal())
    all_rows.extend(cardiology_peers_for_florida(rng, 100, 35))
    all_rows.extend(family_practice_peers(rng, 200, 45))
    all_rows.extend(im_tx_peers(rng, 300, 35))

    # Fill remaining normals to ~200 providers.
    existing_npis = {r["npi"] for r in all_rows}
    idx = 400
    while len(existing_npis) < 200:
        rows = normal_provider(rng, idx)
        if rows[0]["npi"] not in existing_npis:
            all_rows.extend(rows)
            existing_npis.add(rows[0]["npi"])
        idx += 1

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=HEADERS)
        writer.writeheader()
        writer.writerows(all_rows)

    providers = len({r["npi"] for r in all_rows})
    print(f"Wrote {OUT} with {len(all_rows)} rows, {providers} providers")


if __name__ == "__main__":
    main()
