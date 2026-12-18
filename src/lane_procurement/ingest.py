"""Ingest procurement award CSVs into SQLite."""

from __future__ import annotations

import csv
import json
import logging
from datetime import date
from pathlib import Path
from typing import Any, Iterator, Optional

from src.common.db import log_run
from src.lane_procurement.dbutil import connect_procurement, reset_run_tables
from src.lane_procurement.mapping import build_mapping, normalize_row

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
    conn = connect_procurement(db_path)
    reset_run_tables(conn)
    log_run(conn, "ingest", f"Starting procurement ingest of {csv_path}", {"limit": limit})

    recipients: dict[str, dict[str, Any]] = {}
    award_rows: list[tuple[Any, ...]] = []
    row_count = 0
    unmapped: set[str] = set()
    refused: set[str] = set()

    for row in iter_rows(csv_path, limit=limit):
        row_count += 1
        unmapped.update(row.get("_unmapped") or [])
        refused.update(row.get("_refused") or [])
        uei = row["uei"]
        if uei not in recipients:
            recipients[uei] = {
                "uei": uei,
                "recipient_name": row["recipient_name"],
                "parent_company": row.get("parent_company"),
                "naics_code": row.get("naics_code"),
                "hq_state": row.get("hq_state"),
                "reported_revenue_usd": row.get("reported_revenue_usd"),
                "reported_employees": row.get("reported_employees"),
                "hubzone_flag": row.get("hubzone_flag"),
                "veteran_owned_flag": row.get("veteran_owned_flag"),
                "service_disabled_veteran_flag": row.get("service_disabled_veteran_flag"),
                "excluded_flag": row.get("excluded_flag"),
                "registration_lapsed_flag": row.get("registration_lapsed_flag"),
                "mentor_protege_flag": row.get("mentor_protege_flag"),
                "joint_venture_flag": row.get("joint_venture_flag"),
                "size_averaging_ok_flag": row.get("size_averaging_ok_flag"),
                "source_file": row["_source_file"],
                "retrieval_date": row["_retrieval_date"],
            }
            conn.execute(
                """
                INSERT OR IGNORE INTO recipients (
                    uei, recipient_name, parent_company, naics_code, hq_state,
                    reported_revenue_usd, reported_employees, hubzone_flag,
                    veteran_owned_flag, service_disabled_veteran_flag,
                    excluded_flag, registration_lapsed_flag, mentor_protege_flag,
                    joint_venture_flag, size_averaging_ok_flag, source_file, retrieval_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    uei,
                    row["recipient_name"],
                    row.get("parent_company"),
                    row.get("naics_code"),
                    row.get("hq_state"),
                    row.get("reported_revenue_usd"),
                    row.get("reported_employees"),
                    row.get("hubzone_flag"),
                    row.get("veteran_owned_flag"),
                    row.get("service_disabled_veteran_flag"),
                    row.get("excluded_flag"),
                    row.get("registration_lapsed_flag"),
                    row.get("mentor_protege_flag"),
                    row.get("joint_venture_flag"),
                    row.get("size_averaging_ok_flag"),
                    row["_source_file"],
                    row["_retrieval_date"],
                ),
            )
        else:
            agg = recipients[uei]
            for key in (
                "parent_company",
                "reported_revenue_usd",
                "reported_employees",
                "hubzone_flag",
                "veteran_owned_flag",
                "service_disabled_veteran_flag",
                "excluded_flag",
                "registration_lapsed_flag",
                "mentor_protege_flag",
                "joint_venture_flag",
                "size_averaging_ok_flag",
                "hq_state",
                "naics_code",
            ):
                if row.get(key) is not None and agg.get(key) is None:
                    agg[key] = row[key]

        award_rows.append(
            (
                uei,
                row.get("award_id"),
                row.get("agency"),
                row.get("naics_code"),
                row.get("award_amount_usd"),
                row.get("award_date"),
                row.get("set_aside_type"),
                row.get("claimed_size_standard_usd"),
                row.get("subcontractor_share_pct"),
                row.get("product_origin_country"),
                row.get("buy_american_certified"),
                row.get("cmmc_level_claimed"),
                row.get("cmmc_evidence_flag"),
                row.get("place_of_performance_state"),
                None,
                row["_source_file"],
            )
        )
        if len(award_rows) >= 500:
            _flush_awards(conn, award_rows)
            award_rows.clear()

    if award_rows:
        _flush_awards(conn, award_rows)

    for uei, agg in recipients.items():
        conn.execute(
            """
            UPDATE recipients SET
                recipient_name = ?, parent_company = ?, naics_code = ?, hq_state = ?,
                reported_revenue_usd = ?, reported_employees = ?, hubzone_flag = ?,
                veteran_owned_flag = ?, service_disabled_veteran_flag = ?,
                excluded_flag = ?, registration_lapsed_flag = ?, mentor_protege_flag = ?,
                joint_venture_flag = ?, size_averaging_ok_flag = ?
            WHERE uei = ?
            """,
            (
                agg["recipient_name"],
                agg.get("parent_company"),
                agg.get("naics_code"),
                agg.get("hq_state"),
                agg.get("reported_revenue_usd"),
                agg.get("reported_employees"),
                agg.get("hubzone_flag"),
                agg.get("veteran_owned_flag"),
                agg.get("service_disabled_veteran_flag"),
                agg.get("excluded_flag"),
                agg.get("registration_lapsed_flag"),
                agg.get("mentor_protege_flag"),
                agg.get("joint_venture_flag"),
                agg.get("size_averaging_ok_flag"),
                uei,
            ),
        )
    conn.commit()

    summary = {
        "source_file": str(csv_path),
        "award_rows": row_count,
        "recipients": len(recipients),
        "unmapped_columns": sorted(unmapped),
        "refused_columns": sorted(refused),
    }
    log_run(conn, "ingest", "Procurement ingest complete", summary)
    conn.close()
    return summary


def _flush_awards(conn, rows: list[tuple[Any, ...]]) -> None:
    conn.executemany(
        """
        INSERT INTO awards (
            uei, award_id, agency, naics_code, award_amount_usd, award_date,
            set_aside_type, claimed_size_standard_usd, subcontractor_share_pct,
            product_origin_country, buy_american_certified, cmmc_level_claimed,
            cmmc_evidence_flag, place_of_performance_state, usaspending_id, source_file
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
