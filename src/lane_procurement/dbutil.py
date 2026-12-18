"""Procurement-lane SQLite schema (entity_id = UEI)."""

from __future__ import annotations

from pathlib import Path

from src.common.db import connect, log_run

PROCUREMENT_SCHEMA = """
CREATE TABLE IF NOT EXISTS recipients (
    uei TEXT PRIMARY KEY,
    recipient_name TEXT,
    parent_company TEXT,
    naics_code TEXT,
    hq_state TEXT,
    reported_revenue_usd REAL,
    reported_employees REAL,
    hubzone_flag INTEGER,
    veteran_owned_flag INTEGER,
    service_disabled_veteran_flag INTEGER,
    excluded_flag INTEGER,
    registration_lapsed_flag INTEGER,
    mentor_protege_flag INTEGER,
    joint_venture_flag INTEGER,
    size_averaging_ok_flag INTEGER,
    enrichment_json TEXT,
    source_file TEXT,
    retrieval_date TEXT
);

CREATE TABLE IF NOT EXISTS awards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uei TEXT NOT NULL,
    award_id TEXT,
    agency TEXT,
    naics_code TEXT,
    award_amount_usd REAL,
    award_date TEXT,
    set_aside_type TEXT,
    claimed_size_standard_usd REAL,
    subcontractor_share_pct REAL,
    product_origin_country TEXT,
    buy_american_certified INTEGER,
    cmmc_level_claimed INTEGER,
    cmmc_evidence_flag INTEGER,
    place_of_performance_state TEXT,
    usaspending_id TEXT,
    source_file TEXT,
    FOREIGN KEY (uei) REFERENCES recipients(uei)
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

CREATE TABLE IF NOT EXISTS usaspending_cache (
    cache_key TEXT PRIMARY KEY,
    fetched_at TEXT,
    response_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_awards_uei ON awards(uei);
CREATE INDEX IF NOT EXISTS idx_flags_entity ON flags(entity_id);
"""


def connect_procurement(db_path: Path | str):
    conn = connect(db_path)
    conn.executescript(PROCUREMENT_SCHEMA)
    conn.commit()
    return conn


def reset_run_tables(conn) -> None:
    for table in (
        "awards",
        "flags",
        "scores",
        "finder_results",
        "defender_results",
        "verdicts",
        "recipients",
        "run_log",
    ):
        conn.execute(f"DELETE FROM {table}")
    conn.commit()
