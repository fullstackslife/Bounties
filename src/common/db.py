"""SQLite helpers for BADGE Hunter runs."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Optional


SCHEMA = """
CREATE TABLE IF NOT EXISTS providers (
    npi TEXT PRIMARY KEY,
    provider_name TEXT,
    specialty TEXT,
    state TEXT,
    entity_type TEXT,
    practice_address TEXT,
    taxonomy TEXT,
    staff_count REAL,
    location_count REAL,
    review_count REAL,
    payment_year INTEGER,
    total_beneficiaries REAL,
    total_services REAL,
    total_submitted_charges REAL,
    total_payment REAL,
    source_file TEXT,
    retrieval_date TEXT,
    enrichment_json TEXT
);

CREATE TABLE IF NOT EXISTS payments_by_hcpcs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    npi TEXT NOT NULL,
    hcpcs TEXT,
    hcpcs_description TEXT,
    beneficiaries REAL,
    services REAL,
    units REAL,
    submitted_charges REAL,
    total_payment REAL,
    payment_year INTEGER,
    source_file TEXT,
    FOREIGN KEY (npi) REFERENCES providers(npi)
);

CREATE TABLE IF NOT EXISTS run_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    stage TEXT NOT NULL,
    message TEXT,
    detail_json TEXT
);

CREATE TABLE IF NOT EXISTS flags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    npi TEXT NOT NULL,
    rule TEXT NOT NULL,
    value REAL,
    peer_baseline REAL,
    threshold REAL,
    severity TEXT,
    detail_json TEXT,
    FOREIGN KEY (npi) REFERENCES providers(npi)
);

CREATE TABLE IF NOT EXISTS scores (
    npi TEXT PRIMARY KEY,
    score REAL NOT NULL,
    flag_count INTEGER,
    severe_count INTEGER,
    detail_json TEXT,
    FOREIGN KEY (npi) REFERENCES providers(npi)
);

CREATE TABLE IF NOT EXISTS finder_results (
    npi TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    result_json TEXT,
    raw_text TEXT,
    prompt_text TEXT,
    FOREIGN KEY (npi) REFERENCES providers(npi)
);

CREATE TABLE IF NOT EXISTS defender_results (
    npi TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    result_json TEXT,
    raw_text TEXT,
    prompt_text TEXT,
    plausibility REAL,
    FOREIGN KEY (npi) REFERENCES providers(npi)
);

CREATE TABLE IF NOT EXISTS verdicts (
    npi TEXT PRIMARY KEY,
    verdict TEXT NOT NULL,
    score REAL,
    plausibility REAL,
    severe_fired INTEGER,
    rule_inputs_json TEXT,
    FOREIGN KEY (npi) REFERENCES providers(npi)
);

CREATE TABLE IF NOT EXISTS nppes_cache (
    npi TEXT PRIMARY KEY,
    fetched_at TEXT,
    response_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_payments_npi ON payments_by_hcpcs(npi);
CREATE INDEX IF NOT EXISTS idx_flags_npi ON flags(npi);
CREATE INDEX IF NOT EXISTS idx_payments_specialty_hcpcs ON payments_by_hcpcs(hcpcs);
"""


def connect(db_path: Path | str) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def log_run(
    conn: sqlite3.Connection,
    stage: str,
    message: str,
    detail: Optional[dict[str, Any]] = None,
) -> None:
    from datetime import datetime, timezone

    conn.execute(
        "INSERT INTO run_log (ts, stage, message, detail_json) VALUES (?, ?, ?, ?)",
        (
            datetime.now(timezone.utc).isoformat(),
            stage,
            message,
            json.dumps(detail) if detail is not None else None,
        ),
    )
    conn.commit()


def executemany(
    conn: sqlite3.Connection,
    sql: str,
    rows: Iterable[tuple[Any, ...]],
    batch_size: int = 500,
) -> int:
    count = 0
    batch: list[tuple[Any, ...]] = []
    for row in rows:
        batch.append(row)
        if len(batch) >= batch_size:
            conn.executemany(sql, batch)
            count += len(batch)
            batch.clear()
    if batch:
        conn.executemany(sql, batch)
        count += len(batch)
    conn.commit()
    return count


def fetch_one(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> Optional[sqlite3.Row]:
    cur = conn.execute(sql, params)
    return cur.fetchone()


def fetch_all(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    cur = conn.execute(sql, params)
    return list(cur.fetchall())


def row_to_dict(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
    if row is None:
        return None
    return dict(row)
