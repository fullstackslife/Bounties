#!/usr/bin/env python3
"""Generate data/sample_customs_synthetic.csv (~200 importers, 5 planted)."""

from __future__ import annotations

import csv
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "sample_customs_synthetic.csv"

HEADERS = [
    "importer_id",
    "importer_name",
    "bill_of_lading",
    "shipper",
    "consignee",
    "notify_party",
    "cargo_description",
    "weight_kg",
    "quantity",
    "unit",
    "port_of_lading",
    "port_of_discharge",
    "export_country",
    "arrival_date",
    "container_count",
    "manufacturer_name",
    "manufacturer_country",
    "hs_code",
    "declared_value_usd",
    "carrier_shorthand_flag",
    "synthetic_tag",
]

PORTS = [
    ("Shanghai, CN", "CN", "Los Angeles, US"),
    ("Ningbo, CN", "CN", "Long Beach, US"),
    ("Busan, KR", "KR", "Seattle, US"),
    ("Ho Chi Minh, VN", "VN", "Oakland, US"),
    ("Laem Chabang, TH", "TH", "Los Angeles, US"),
    ("Port Klang, MY", "MY", "Houston, US"),
    ("Rotterdam, NL", "NL", "Newark, US"),
]

NORMAL_CARGO = [
    ("plastic injection molded parts", 500.0, 1000, "PCS"),
    ("cotton apparel mixed", 800.0, 200, "CTN"),
    ("electronic cable assemblies", 350.0, 500, "PCS"),
    ("furniture components wood", 1200.0, 40, "PKG"),
    ("auto spare parts mixed", 600.0, 300, "CTN"),
    ("industrial fasteners", 1000.0, 2000, "PCS"),  # peer cloud for weight outlier
]


def importer_id_for(i: int) -> str:
    return f"CUSTIMP{i:04d}"


def normal(rng: random.Random, idx: int) -> list[dict]:
    """One or two shipment rows for a normal importer."""
    iid = importer_id_for(idx)
    name = f"NormalImporter{idx:03d} LLC"
    cargo, base_w, base_q, unit = rng.choice(NORMAL_CARGO)
    # Keep fasteners peer cloud dense and stable.
    if cargo == "industrial fasteners":
        wpu = rng.uniform(0.45, 0.55)
        qty = float(rng.randint(1500, 2500))
        weight = round(wpu * qty, 2)
    else:
        jitter = rng.uniform(0.85, 1.15)
        qty = float(int(base_q * rng.uniform(0.8, 1.2)))
        weight = round(base_w * jitter * (qty / base_q), 2)
    port, country, discharge = rng.choice(PORTS)
    rows = [
        {
            "importer_id": iid,
            "importer_name": name,
            "bill_of_lading": f"NBL{idx:05d}A",
            "shipper": f"NormalShipper{idx % 40:02d} Co",
            "consignee": name,
            "notify_party": name,
            "cargo_description": cargo,
            "weight_kg": weight,
            "quantity": qty,
            "unit": unit,
            "port_of_lading": port,
            "port_of_discharge": discharge,
            "export_country": country,
            "arrival_date": f"2023-{rng.randint(1,12):02d}-{rng.randint(1,28):02d}",
            "container_count": rng.randint(1, 4),
            "manufacturer_name": "",
            "manufacturer_country": "",
            "hs_code": "",
            "declared_value_usd": "",
            "carrier_shorthand_flag": 0,
            "synthetic_tag": "normal",
        }
    ]
    if rng.random() < 0.25:
        cargo2, base_w2, base_q2, unit2 = rng.choice(NORMAL_CARGO)
        port2, country2, discharge2 = rng.choice(PORTS)
        qty2 = float(int(base_q2 * rng.uniform(0.8, 1.2)))
        weight2 = round(base_w2 * rng.uniform(0.85, 1.15) * (qty2 / base_q2), 2)
        rows.append(
            {
                "importer_id": iid,
                "importer_name": name,
                "bill_of_lading": f"NBL{idx:05d}B",
                "shipper": f"NormalShipper{idx % 40:02d} Co",
                "consignee": name,
                "notify_party": name,
                "cargo_description": cargo2,
                "weight_kg": weight2,
                "quantity": qty2,
                "unit": unit2,
                "port_of_lading": port2,
                "port_of_discharge": discharge2,
                "export_country": country2,
                "arrival_date": f"2023-{rng.randint(1,12):02d}-{rng.randint(1,28):02d}",
                "container_count": rng.randint(1, 3),
                "manufacturer_name": "",
                "manufacturer_country": "",
                "hs_code": "",
                "declared_value_usd": "",
                "carrier_shorthand_flag": 0,
                "synthetic_tag": "normal",
            }
        )
    return rows


def planted() -> list[dict]:
    rows: list[dict] = []

    # 1) Origin laundering: steel from VN, same shipper also ships steel from CN. No mfr enrichment.
    launder_shipper = "DualRouteSteel Export Ltd"
    rows.extend(
        [
            {
                "importer_id": "CUSTIMP0001",
                "importer_name": "SYNTHETIC_ORIGIN_LAUNDERING Shell Import Co",
                "bill_of_lading": "BOL-OL-001A",
                "shipper": launder_shipper,
                "consignee": "SYNTHETIC_ORIGIN_LAUNDERING Shell Import Co",
                "notify_party": "SYNTHETIC_ORIGIN_LAUNDERING Shell Import Co",
                "cargo_description": "steel products hot rolled coils",
                "weight_kg": 25000,
                "quantity": 20,
                "unit": "COIL",
                "port_of_lading": "Ho Chi Minh, VN",
                "port_of_discharge": "Los Angeles, US",
                "export_country": "VN",
                "arrival_date": "2023-04-10",
                "container_count": 10,
                "manufacturer_name": "",
                "manufacturer_country": "",
                "hs_code": "",
                "declared_value_usd": "",
                "carrier_shorthand_flag": 0,
                "synthetic_tag": "planted_origin_laundering",
            },
            {
                "importer_id": "CUSTIMP0001",
                "importer_name": "SYNTHETIC_ORIGIN_LAUNDERING Shell Import Co",
                "bill_of_lading": "BOL-OL-001B",
                "shipper": launder_shipper,
                "consignee": "SYNTHETIC_ORIGIN_LAUNDERING Shell Import Co",
                "notify_party": "SYNTHETIC_ORIGIN_LAUNDERING Shell Import Co",
                "cargo_description": "steel products hot rolled coils",
                "weight_kg": 24000,
                "quantity": 18,
                "unit": "COIL",
                "port_of_lading": "Shanghai, CN",
                "port_of_discharge": "Los Angeles, US",
                "export_country": "CN",
                "arrival_date": "2023-03-01",
                "container_count": 9,
                "manufacturer_name": "",
                "manufacturer_country": "",
                "hs_code": "",
                "declared_value_usd": "",
                "carrier_shorthand_flag": 0,
                "synthetic_tag": "planted_origin_laundering",
            },
        ]
    )

    # 2) Description mismatch: shifting vague descriptions + extreme weight/qty inconsistency.
    rows.extend(
        [
            {
                "importer_id": "CUSTIMP0002",
                "importer_name": "SYNTHETIC_DESCRIPTION_MISMATCH Drift Cargo LLC",
                "bill_of_lading": "BOL-DM-002A",
                "shipper": "VagueLines Shipping",
                "consignee": "SYNTHETIC_DESCRIPTION_MISMATCH Drift Cargo LLC",
                "notify_party": "SYNTHETIC_DESCRIPTION_MISMATCH Drift Cargo LLC",
                "cargo_description": "general merchandise STC",
                "weight_kg": 50,
                "quantity": 1000,
                "unit": "PCS",
                "port_of_lading": "Ningbo, CN",
                "port_of_discharge": "Long Beach, US",
                "export_country": "CN",
                "arrival_date": "2023-05-01",
                "container_count": 1,
                "manufacturer_name": "",
                "manufacturer_country": "",
                "hs_code": "",
                "declared_value_usd": "",
                "carrier_shorthand_flag": 0,
                "synthetic_tag": "planted_description_mismatch",
            },
            {
                "importer_id": "CUSTIMP0002",
                "importer_name": "SYNTHETIC_DESCRIPTION_MISMATCH Drift Cargo LLC",
                "bill_of_lading": "BOL-DM-002B",
                "shipper": "VagueLines Shipping",
                "consignee": "SYNTHETIC_DESCRIPTION_MISMATCH Drift Cargo LLC",
                "notify_party": "SYNTHETIC_DESCRIPTION_MISMATCH Drift Cargo LLC",
                "cargo_description": "machinery parts assorted FAK",
                "weight_kg": 18000,
                "quantity": 1000,
                "unit": "PCS",
                "port_of_lading": "Ningbo, CN",
                "port_of_discharge": "Long Beach, US",
                "export_country": "CN",
                "arrival_date": "2023-06-15",
                "container_count": 4,
                "manufacturer_name": "",
                "manufacturer_country": "",
                "hs_code": "",
                "declared_value_usd": "",
                "carrier_shorthand_flag": 0,
                "synthetic_tag": "planted_description_mismatch",
            },
            {
                "importer_id": "CUSTIMP0002",
                "importer_name": "SYNTHETIC_DESCRIPTION_MISMATCH Drift Cargo LLC",
                "bill_of_lading": "BOL-DM-002C",
                "shipper": "VagueLines Shipping",
                "consignee": "SYNTHETIC_DESCRIPTION_MISMATCH Drift Cargo LLC",
                "notify_party": "SYNTHETIC_DESCRIPTION_MISMATCH Drift Cargo LLC",
                "cargo_description": "misc freight all kinds",
                "weight_kg": 40,
                "quantity": 1000,
                "unit": "PCS",
                "port_of_lading": "Busan, KR",
                "port_of_discharge": "Seattle, US",
                "export_country": "KR",
                "arrival_date": "2023-07-20",
                "container_count": 1,
                "manufacturer_name": "",
                "manufacturer_country": "",
                "hs_code": "",
                "declared_value_usd": "",
                "carrier_shorthand_flag": 0,
                "synthetic_tag": "planted_description_mismatch",
            },
        ]
    )

    # 3) Weight outlier: industrial fasteners with tiny weight vs dense peer cloud.
    rows.append(
        {
            "importer_id": "CUSTIMP0003",
            "importer_name": "SYNTHETIC_WEIGHT_OUTLIER Feather Cargo Inc",
            "bill_of_lading": "BOL-WO-003A",
            "shipper": "LightLoad Traders",
            "consignee": "SYNTHETIC_WEIGHT_OUTLIER Feather Cargo Inc",
            "notify_party": "SYNTHETIC_WEIGHT_OUTLIER Feather Cargo Inc",
            "cargo_description": "industrial fasteners",
            "weight_kg": 20,  # ~0.01 kg/unit vs peer ~0.5
            "quantity": 2000,
            "unit": "PCS",
            "port_of_lading": "Shanghai, CN",
            "port_of_discharge": "Los Angeles, US",
            "export_country": "CN",
            "arrival_date": "2023-08-01",
            "container_count": 1,
            "manufacturer_name": "",
            "manufacturer_country": "",
            "hs_code": "",
            "declared_value_usd": "",
            "carrier_shorthand_flag": 0,
            "synthetic_tag": "planted_weight_outlier",
        }
    )

    # 4) Genuine third country: solar cells from MY with manufacturer enrichment in MY.
    # Shipper also appears on CN solar cargo so detection can fire; defender should EXPLAIN.
    genuine_shipper = "ASEAN Solar Mfg Pte"
    rows.extend(
        [
            {
                "importer_id": "CUSTIMP0004",
                "importer_name": "SYNTHETIC_GENUINE_THIRD_COUNTRY Solar Buyer LLC",
                "bill_of_lading": "BOL-GT-004A",
                "shipper": genuine_shipper,
                "consignee": "SYNTHETIC_GENUINE_THIRD_COUNTRY Solar Buyer LLC",
                "notify_party": "SYNTHETIC_GENUINE_THIRD_COUNTRY Solar Buyer LLC",
                "cargo_description": "solar cells crystalline silicon modules",
                "weight_kg": 12000,
                "quantity": 800,
                "unit": "PCS",
                "port_of_lading": "Port Klang, MY",
                "port_of_discharge": "Houston, US",
                "export_country": "MY",
                "arrival_date": "2023-09-01",
                "container_count": 6,
                "manufacturer_name": "Malaysia Photovoltaic Works Sdn Bhd",
                "manufacturer_country": "MY",
                "hs_code": "8541",
                "declared_value_usd": "",
                "carrier_shorthand_flag": 0,
                "synthetic_tag": "planted_genuine_third_country_should_explain",
            },
            {
                "importer_id": "CUSTIMP0004",
                "importer_name": "SYNTHETIC_GENUINE_THIRD_COUNTRY Solar Buyer LLC",
                "bill_of_lading": "BOL-GT-004B",
                "shipper": genuine_shipper,
                "consignee": "SYNTHETIC_GENUINE_THIRD_COUNTRY Solar Buyer LLC",
                "notify_party": "SYNTHETIC_GENUINE_THIRD_COUNTRY Solar Buyer LLC",
                "cargo_description": "solar cells crystalline silicon modules",
                "weight_kg": 11000,
                "quantity": 750,
                "unit": "PCS",
                "port_of_lading": "Shanghai, CN",
                "port_of_discharge": "Houston, US",
                "export_country": "CN",
                "arrival_date": "2023-02-15",
                "container_count": 5,
                "manufacturer_name": "Malaysia Photovoltaic Works Sdn Bhd",
                "manufacturer_country": "MY",
                "hs_code": "8541",
                "declared_value_usd": "",
                "carrier_shorthand_flag": 0,
                "synthetic_tag": "planted_genuine_third_country_should_explain",
            },
        ]
    )

    # 5) Carrier shorthand: shifting short descriptions explained by flag.
    rows.extend(
        [
            {
                "importer_id": "CUSTIMP0005",
                "importer_name": "SYNTHETIC_CARRIER_SHORTHAND Label Drift Co",
                "bill_of_lading": "BOL-CS-005A",
                "shipper": "OceanMark Lines",
                "consignee": "SYNTHETIC_CARRIER_SHORTHAND Label Drift Co",
                "notify_party": "SYNTHETIC_CARRIER_SHORTHAND Label Drift Co",
                "cargo_description": "STC general cargo",
                "weight_kg": 200,
                "quantity": 20,
                "unit": "PKG",
                "port_of_lading": "Rotterdam, NL",
                "port_of_discharge": "Newark, US",
                "export_country": "NL",
                "arrival_date": "2023-10-01",
                "container_count": 2,
                "manufacturer_name": "",
                "manufacturer_country": "",
                "hs_code": "",
                "declared_value_usd": "",
                "carrier_shorthand_flag": 1,
                "synthetic_tag": "planted_carrier_shorthand_should_explain",
            },
            {
                "importer_id": "CUSTIMP0005",
                "importer_name": "SYNTHETIC_CARRIER_SHORTHAND Label Drift Co",
                "bill_of_lading": "BOL-CS-005B",
                "shipper": "OceanMark Lines",
                "consignee": "SYNTHETIC_CARRIER_SHORTHAND Label Drift Co",
                "notify_party": "SYNTHETIC_CARRIER_SHORTHAND Label Drift Co",
                "cargo_description": "FAK assorted merchandise",
                "weight_kg": 9200,
                "quantity": 20,
                "unit": "PKG",
                "port_of_lading": "Rotterdam, NL",
                "port_of_discharge": "Newark, US",
                "export_country": "NL",
                "arrival_date": "2023-11-01",
                "container_count": 2,
                "manufacturer_name": "",
                "manufacturer_country": "",
                "hs_code": "",
                "declared_value_usd": "",
                "carrier_shorthand_flag": 1,
                "synthetic_tag": "planted_carrier_shorthand_should_explain",
            },
            {
                "importer_id": "CUSTIMP0005",
                "importer_name": "SYNTHETIC_CARRIER_SHORTHAND Label Drift Co",
                "bill_of_lading": "BOL-CS-005C",
                "shipper": "OceanMark Lines",
                "consignee": "SYNTHETIC_CARRIER_SHORTHAND Label Drift Co",
                "notify_party": "SYNTHETIC_CARRIER_SHORTHAND Label Drift Co",
                "cargo_description": "misc goods said to contain",
                "weight_kg": 180,
                "quantity": 20,
                "unit": "PKG",
                "port_of_lading": "Antwerp, BE",
                "port_of_discharge": "Newark, US",
                "export_country": "BE",
                "arrival_date": "2023-12-01",
                "container_count": 2,
                "manufacturer_name": "",
                "manufacturer_country": "",
                "hs_code": "",
                "declared_value_usd": "",
                "carrier_shorthand_flag": 1,
                "synthetic_tag": "planted_carrier_shorthand_should_explain",
            },
        ]
    )

    return rows


def fasteners_peer_cloud(rng: random.Random, start_idx: int, n: int = 40) -> list[dict]:
    """Dense peer cloud so planted weight outlier sits below 1st pct and under 0.5x median."""
    rows: list[dict] = []
    for i in range(n):
        idx = start_idx + i
        iid = importer_id_for(idx)
        name = f"FastenerPeer{idx:03d} LLC"
        qty = float(rng.randint(1800, 2200))
        wpu = rng.uniform(0.48, 0.52)
        weight = round(wpu * qty, 2)
        port, country, discharge = rng.choice(
            [p for p in PORTS if p[1] in {"CN", "KR", "VN", "TH"}]
        )
        rows.append(
            {
                "importer_id": iid,
                "importer_name": name,
                "bill_of_lading": f"FBL{idx:05d}",
                "shipper": f"FastenerPeerShip{idx % 10:02d}",
                "consignee": name,
                "notify_party": name,
                "cargo_description": "industrial fasteners",
                "weight_kg": weight,
                "quantity": qty,
                "unit": "PCS",
                "port_of_lading": port,
                "port_of_discharge": discharge,
                "export_country": country,
                "arrival_date": f"2023-{rng.randint(1,12):02d}-{rng.randint(1,28):02d}",
                "container_count": 1,
                "manufacturer_name": "",
                "manufacturer_country": "",
                "hs_code": "",
                "declared_value_usd": "",
                "carrier_shorthand_flag": 0,
                "synthetic_tag": "fastener_peer",
            }
        )
    return rows


def main() -> None:
    rng = random.Random(11)
    rows = planted()
    existing = {r["importer_id"] for r in rows}
    # Peer cloud for weight outlier.
    for r in fasteners_peer_cloud(rng, start_idx=200, n=45):
        rows.append(r)
        existing.add(r["importer_id"])
    idx = 300
    while len(existing) < 200:
        if importer_id_for(idx) in existing:
            idx += 1
            continue
        for row in normal(rng, idx):
            rows.append(row)
            existing.add(row["importer_id"])
        idx += 1
        if idx > 5000:
            break
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=HEADERS)
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {OUT} with {len(rows)} rows, {len(existing)} importers")


if __name__ == "__main__":
    main()
