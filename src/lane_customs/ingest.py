"""Ingest BOL / manifest CSVs into SQLite."""

from __future__ import annotations

import csv
import logging
from datetime import date
from pathlib import Path
from typing import Any, Iterator, Optional

from src.common.db import log_run
from src.lane_customs.dbutil import connect_customs, reset_run_tables
from src.lane_customs.mapping import build_mapping, normalize_row

logger = logging.getLogger(__name__)


def iter_rows(csv_path: Path, limit: Optional[int] = None) -> Iterator[dict[str, Any]]:
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError(f"No headers in {csv_path}")
        colmap = build_mapping(reader.fieldnames)
        yielded = 0
        for raw in reader:
            row = normalize_row(raw, colmap)
            if row is None:
                continue
            row["_source_file"] = str(csv_path)
            row["_retrieval_date"] = date.today().isoformat()
            row["_unmapped"] = list(colmap.unmapped)
            row["_refused"] = list(colmap.refused)
            yield row
            yielded += 1
            if limit is not None and yielded >= limit:
                break


def ingest_csv(
    csv_path: Path | str,
    db_path: Path | str,
    limit: Optional[int] = None,
) -> dict[str, Any]:
    csv_path = Path(csv_path)
    db_path = Path(db_path)
    conn = connect_customs(db_path)
    reset_run_tables(conn)
    log_run(conn, "ingest", f"Starting customs ingest of {csv_path}", {"limit": limit})

    importers: dict[str, dict[str, Any]] = {}
    shipment_rows: list[tuple[Any, ...]] = []
    row_count = 0
    unmapped: set[str] = set()
    refused: set[str] = set()

    for row in iter_rows(csv_path, limit=limit):
        row_count += 1
        unmapped.update(row.get("_unmapped") or [])
        refused.update(row.get("_refused") or [])
        iid = row["importer_id"]
        if iid not in importers:
            importers[iid] = {
                "importer_id": iid,
                "importer_name": row["importer_name"],
                "consignee_display": row.get("consignee"),
                "notify_party": row.get("notify_party"),
                "manufacturer_name": row.get("manufacturer_name"),
                "manufacturer_country": row.get("manufacturer_country"),
                "hs_code": row.get("hs_code"),
                "declared_value_usd": row.get("declared_value_usd"),
                "carrier_shorthand_flag": row.get("carrier_shorthand_flag"),
                "source_file": row["_source_file"],
                "retrieval_date": row["_retrieval_date"],
            }
            conn.execute(
                """
                INSERT OR IGNORE INTO importers (
                    importer_id, importer_name, consignee_display, notify_party,
                    manufacturer_name, manufacturer_country, hs_code, declared_value_usd,
                    carrier_shorthand_flag, source_file, retrieval_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    iid,
                    row["importer_name"],
                    row.get("consignee"),
                    row.get("notify_party"),
                    row.get("manufacturer_name"),
                    row.get("manufacturer_country"),
                    row.get("hs_code"),
                    row.get("declared_value_usd"),
                    row.get("carrier_shorthand_flag"),
                    row["_source_file"],
                    row["_retrieval_date"],
                ),
            )
        else:
            agg = importers[iid]
            for key in (
                "manufacturer_name",
                "manufacturer_country",
                "hs_code",
                "declared_value_usd",
                "carrier_shorthand_flag",
                "notify_party",
                "consignee_display",
            ):
                src_key = "consignee" if key == "consignee_display" else key
                if row.get(src_key) is not None and agg.get(key) is None:
                    agg[key] = row[src_key]

        shipment_rows.append(
            (
                iid,
                row.get("bill_of_lading"),
                row.get("shipper"),
                row.get("consignee"),
                row.get("notify_party"),
                row.get("cargo_description"),
                row.get("weight_kg"),
                row.get("quantity"),
                row.get("unit"),
                row.get("port_of_lading"),
                row.get("port_of_discharge"),
                row.get("export_country"),
                row.get("arrival_date"),
                row.get("container_count"),
                row.get("manufacturer_name"),
                row.get("manufacturer_country"),
                row.get("hs_code"),
                row.get("declared_value_usd"),
                row.get("carrier_shorthand_flag"),
                row["_source_file"],
            )
        )
        if len(shipment_rows) >= 500:
            _flush_shipments(conn, shipment_rows)
            shipment_rows.clear()

    if shipment_rows:
        _flush_shipments(conn, shipment_rows)

    for iid, agg in importers.items():
        conn.execute(
            """
            UPDATE importers SET
                importer_name = ?, consignee_display = ?, notify_party = ?,
                manufacturer_name = ?, manufacturer_country = ?, hs_code = ?,
                declared_value_usd = ?, carrier_shorthand_flag = ?
            WHERE importer_id = ?
            """,
            (
                agg["importer_name"],
                agg.get("consignee_display"),
                agg.get("notify_party"),
                agg.get("manufacturer_name"),
                agg.get("manufacturer_country"),
                agg.get("hs_code"),
                agg.get("declared_value_usd"),
                agg.get("carrier_shorthand_flag"),
                iid,
            ),
        )
    conn.commit()

    summary = {
        "source_file": str(csv_path),
        "shipment_rows": row_count,
        "importers": len(importers),
        "unmapped_columns": sorted(unmapped),
        "refused_columns": sorted(refused),
    }
    log_run(conn, "ingest", "Customs ingest complete", summary)
    conn.close()
    return summary


def _flush_shipments(conn, rows: list[tuple[Any, ...]]) -> None:
    conn.executemany(
        """
        INSERT INTO shipments (
            importer_id, bill_of_lading, shipper, consignee, notify_party,
            cargo_description, weight_kg, quantity, unit, port_of_lading,
            port_of_discharge, export_country, arrival_date, container_count,
            manufacturer_name, manufacturer_country, hs_code, declared_value_usd,
            carrier_shorthand_flag, source_file
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
