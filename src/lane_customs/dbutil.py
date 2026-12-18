"""Customs-lane SQLite schema (entity_id = importer_id)."""

from __future__ import annotations

from pathlib import Path

from src.common.db import connect, log_run

CUSTOMS_SCHEMA = """
CREATE TABLE IF NOT EXISTS importers (
    importer_id TEXT PRIMARY KEY,
    importer_name TEXT,
    consignee_display TEXT,
    notify_party TEXT,
    manufacturer_name TEXT,
    manufacturer_country TEXT,
    hs_code TEXT,
    declared_value_usd REAL,
    carrier_shorthand_flag INTEGER,
    enrichment_json TEXT,
    source_file TEXT,
    retrieval_date TEXT
);

CREATE TABLE IF NOT EXISTS shipments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    importer_id TEXT NOT NULL,
    bill_of_lading TEXT,
    shipper TEXT,
    consignee TEXT,
    notify_party TEXT,
    cargo_description TEXT,
    weight_kg REAL,
    quantity REAL,
    unit TEXT,
    port_of_lading TEXT,
    port_of_discharge TEXT,
    export_country TEXT,
    arrival_date TEXT,
    container_count REAL,
    manufacturer_name TEXT,
    manufacturer_country TEXT,
    hs_code TEXT,
    declared_value_usd REAL,
    carrier_shorthand_flag INTEGER,
    source_file TEXT,
    FOREIGN KEY (importer_id) REFERENCES importers(importer_id)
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
    entity_id TEXT NOT NULL,
    rule TEXT NOT NULL,
    value REAL,
    peer_baseline REAL,
    threshold REAL,
    severity TEXT,
    detail_json TEXT,
    source_record_ids TEXT
);

CREATE TABLE IF NOT EXISTS scores (
    entity_id TEXT PRIMARY KEY,
    score REAL NOT NULL,
    flag_count INTEGER,
    severe_count INTEGER,
    detail_json TEXT
);

CREATE TABLE IF NOT EXISTS finder_results (
    entity_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    result_json TEXT,
    raw_text TEXT,
    prompt_text TEXT
);

CREATE TABLE IF NOT EXISTS defender_results (
    entity_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    result_json TEXT,
    raw_text TEXT,
    prompt_text TEXT,
    plausibility REAL
);

CREATE TABLE IF NOT EXISTS verdicts (
    entity_id TEXT PRIMARY KEY,
    verdict TEXT NOT NULL,
    score REAL,
    plausibility REAL,
    severe_fired INTEGER,
    rule_inputs_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_shipments_importer ON shipments(importer_id);
CREATE INDEX IF NOT EXISTS idx_flags_entity ON flags(entity_id);
CREATE INDEX IF NOT EXISTS idx_shipments_shipper ON shipments(shipper);
"""


def connect_customs(db_path: Path | str):
    conn = connect(db_path)
    conn.executescript(CUSTOMS_SCHEMA)
    conn.commit()
    return conn


def reset_run_tables(conn) -> None:
    for table in (
        "shipments",
        "flags",
        "scores",
        "finder_results",
        "defender_results",
        "verdicts",
        "importers",
        "run_log",
    ):
        conn.execute(f"DELETE FROM {table}")
    conn.commit()
