"""Stream CMS / provider payment CSVs into SQLite without loading whole file."""

from __future__ import annotations

import csv
import logging
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Iterator, Optional

from src.common.db import connect, init_db, log_run
from src.lane_medicaid.mapping import build_mapping, normalize_row

logger = logging.getLogger(__name__)

CHUNK_LOG_EVERY = 50_000


def iter_normalized_rows(
    csv_path: Path,
    limit: Optional[int] = None,
    default_year: Optional[int] = None,
) -> Iterator[dict[str, Any]]:
    """Yield normalized payment rows by streaming the CSV in chunks."""
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError(f"No headers in {csv_path}")
        colmap = build_mapping(reader.fieldnames)
        yielded = 0
        for i, raw in enumerate(reader, start=1):
            row = normalize_row(raw, colmap, default_year=default_year)
            if row is None:
                continue
            row["_source_file"] = str(csv_path)
            row["_retrieval_date"] = date.today().isoformat()
            row["_unmapped"] = list(colmap.unmapped)
            row["_refused"] = list(colmap.refused_patient_cols)
            yield row
            yielded += 1
            if limit is not None and yielded >= limit:
                break
            if i % CHUNK_LOG_EVERY == 0:
                logger.info("Streamed %s raw rows from %s", i, csv_path.name)


def ingest_csv(
    csv_path: Path | str,
    db_path: Path | str,
    limit: Optional[int] = None,
    default_year: Optional[int] = None,
    enrich_nppes: bool = False,
    nppes_cache_db: Optional[Path | str] = None,
) -> dict[str, Any]:
    """
    Stream CSV, normalize, write providers + payments_by_hcpcs + run_log.
    Aggregates multiple HCPCS rows per NPI into one provider record.
    """
    csv_path = Path(csv_path)
    db_path = Path(db_path)
    if not csv_path.exists():
        raise FileNotFoundError(csv_path)

    conn = connect(db_path)
    init_db(conn)
    # Fresh ingest for this run DB.
    for table in (
        "payments_by_hcpcs",
        "flags",
        "scores",
        "finder_results",
        "defender_results",
        "verdicts",
        "providers",
        "run_log",
    ):
        conn.execute(f"DELETE FROM {table}")
    conn.commit()

    log_run(conn, "ingest", f"Starting ingest of {csv_path}", {"limit": limit})

    nppes = None
    if enrich_nppes:
        from src.common.nppes import NPPESClient

        cache = nppes_cache_db or (db_path.parent / "nppes_cache.db")
        nppes = NPPESClient(str(cache))

    # Aggregate provider-level totals while streaming payments.
    provider_agg: dict[str, dict[str, Any]] = {}
    payment_rows: list[tuple[Any, ...]] = []
    row_count = 0
    refused: set[str] = set()
    unmapped: set[str] = set()

    for row in iter_normalized_rows(csv_path, limit=limit, default_year=default_year):
        row_count += 1
        refused.update(row.get("_refused") or [])
        unmapped.update(row.get("_unmapped") or [])
        npi = row["npi"]

        if npi not in provider_agg:
            provider_agg[npi] = {
                "npi": npi,
                "provider_name": row["provider_name"],
                "specialty": row["specialty"],
                "state": row["state"],
                "entity_type": row.get("entity_type"),
                "practice_address": row.get("practice_address"),
                "taxonomy": row.get("taxonomy"),
                "staff_count": row.get("staff_count"),
                "location_count": row.get("location_count"),
                "review_count": row.get("review_count"),
                "payment_year": row.get("payment_year"),
                "total_beneficiaries": 0.0,
                "total_services": 0.0,
                "total_submitted_charges": 0.0,
                "total_payment": 0.0,
                "source_file": row["_source_file"],
                "retrieval_date": row["_retrieval_date"],
                "bene_max": 0.0,  # approximate unique benes as max across lines
            }
            # Insert stub provider first so payment FK succeeds while streaming.
            conn.execute(
                """
                INSERT OR IGNORE INTO providers (
                    npi, provider_name, specialty, state, entity_type,
                    source_file, retrieval_date,
                    total_beneficiaries, total_services, total_submitted_charges, total_payment
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, 0, 0)
                """,
                (
                    npi,
                    row["provider_name"],
                    row["specialty"],
                    row["state"],
                    row.get("entity_type") or "unknown",
                    row["_source_file"],
                    row["_retrieval_date"],
                ),
            )

        agg = provider_agg[npi]
        # Prefer non-null enrichment from later rows.
        for key in (
            "entity_type",
            "practice_address",
            "taxonomy",
            "staff_count",
            "location_count",
            "review_count",
            "payment_year",
        ):
            if row.get(key) is not None and agg.get(key) is None:
                agg[key] = row[key]
        if row["provider_name"] and row["provider_name"] != npi:
            agg["provider_name"] = row["provider_name"]
        if row["specialty"] and row["specialty"] != "Unknown":
            agg["specialty"] = row["specialty"]
        if row["state"] and row["state"] != "XX":
            agg["state"] = row["state"]

        agg["total_services"] += row["services"] or 0.0
        agg["total_submitted_charges"] += row["submitted_charges"] or 0.0
        agg["total_payment"] += row["total_payment"] or 0.0
        # CMS line-level bene counts overlap; use max as conservative unique estimate
        # and also sum for day-rate checks separately in detect.
        agg["bene_max"] = max(agg["bene_max"], row["beneficiaries"] or 0.0)
        agg["total_beneficiaries"] += row["beneficiaries"] or 0.0

        payment_rows.append(
            (
                npi,
                row["hcpcs"],
                row["hcpcs_description"],
                row["beneficiaries"],
                row["services"],
                row["units"],
                row["submitted_charges"],
                row["total_payment"],
                row["payment_year"],
                row["_source_file"],
            )
        )

        if len(payment_rows) >= 1000:
            _flush_payments(conn, payment_rows)
            payment_rows.clear()

    if payment_rows:
        _flush_payments(conn, payment_rows)
        payment_rows.clear()

    # Optional NPPES enrichment for providers missing entity/address.
    import json

    for npi, agg in provider_agg.items():
        enrichment: dict[str, Any] = {}
        if nppes and (
            not agg.get("entity_type")
            or not agg.get("practice_address")
            or not agg.get("taxonomy")
        ):
            enr = nppes.enrich(npi)
            enrichment = {k: v for k, v in enr.items() if k != "nppes_raw"}
            if not agg.get("entity_type") and enr.get("entity_type") != "unknown":
                agg["entity_type"] = enr["entity_type"]
            if not agg.get("taxonomy") and enr.get("taxonomy") != "unknown":
                agg["taxonomy"] = enr["taxonomy"]
            if not agg.get("practice_address") and enr.get("practice_address") != "unknown":
                agg["practice_address"] = enr["practice_address"]

        # For unique beneficiaries use max across HCPCS lines (less double-counting).
        unique_benes = agg["bene_max"] if agg["bene_max"] > 0 else agg["total_beneficiaries"]
        conn.execute(
            """
            INSERT OR REPLACE INTO providers (
                npi, provider_name, specialty, state, entity_type, practice_address,
                taxonomy, staff_count, location_count, review_count, payment_year,
                total_beneficiaries, total_services, total_submitted_charges,
                total_payment, source_file, retrieval_date, enrichment_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                npi,
                agg["provider_name"],
                agg["specialty"],
                agg["state"],
                agg.get("entity_type") or "unknown",
                agg.get("practice_address"),
                agg.get("taxonomy"),
                agg.get("staff_count"),
                agg.get("location_count"),
                agg.get("review_count"),
                agg.get("payment_year"),
                unique_benes,
                agg["total_services"],
                agg["total_submitted_charges"],
                agg["total_payment"],
                agg["source_file"],
                agg["retrieval_date"],
                json.dumps(enrichment) if enrichment else None,
            ),
        )
    conn.commit()

    if nppes:
        nppes.close()

    summary = {
        "source_file": str(csv_path),
        "payment_rows": row_count,
        "providers": len(provider_agg),
        "unmapped_columns": sorted(unmapped),
        "refused_patient_columns": sorted(refused),
    }
    log_run(conn, "ingest", "Ingest complete", summary)
    conn.close()
    return summary


def _flush_payments(conn, rows: list[tuple[Any, ...]]) -> None:
    conn.executemany(
        """
        INSERT INTO payments_by_hcpcs (
            npi, hcpcs, hcpcs_description, beneficiaries, services, units,
            submitted_charges, total_payment, payment_year, source_file
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
