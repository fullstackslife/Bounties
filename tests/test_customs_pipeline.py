"""Acceptance tests on sample_customs_synthetic.csv."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.common.constants import ATTORNEY_DISCLAIMER
from src.common.db import fetch_all, fetch_one
from src.lane_customs.dbutil import connect_customs
from src.lane_customs.defender import run_defender
from src.lane_customs.detect import detect
from src.lane_customs.finder import run_finder
from src.lane_customs.ingest import ingest_csv
from src.lane_customs.packet import write_survivor_packets
from src.lane_customs.verdict import apply_verdicts

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "sample_customs_synthetic.csv"
AD_CVD = ROOT / "config" / "ad_cvd_orders.csv"
PROMPTS = ROOT / "prompts"

BAD_ACTORS = {
    "CUSTIMP0001": "SYNTHETIC_ORIGIN_LAUNDERING",
    "CUSTIMP0002": "SYNTHETIC_DESCRIPTION_MISMATCH",
    "CUSTIMP0003": "SYNTHETIC_WEIGHT_OUTLIER",
}
BENIGN = {
    "CUSTIMP0004": "SYNTHETIC_GENUINE_THIRD_COUNTRY",
    "CUSTIMP0005": "SYNTHETIC_CARRIER_SHORTHAND",
}


@pytest.fixture(scope="module")
def sample_db(tmp_path_factory):
    assert SAMPLE.exists(), "sample_customs_synthetic.csv missing - run scripts/generate_customs_sample.py"
    tmp = tmp_path_factory.mktemp("badge_customs_sample")
    db_path = tmp / "badge.db"
    ingest_csv(SAMPLE, db_path)
    detect(db_path, AD_CVD)
    run_finder(db_path, PROMPTS, threshold=60.0, no_llm=True)
    run_defender(db_path, PROMPTS, threshold=60.0, no_llm=True)
    apply_verdicts(db_path)
    cases_dir = tmp / "cases"
    write_survivor_packets(db_path, cases_dir)
    return db_path, cases_dir


def test_ingest_importer_count(sample_db):
    db_path, _ = sample_db
    conn = connect_customs(db_path)
    n = fetch_one(conn, "SELECT COUNT(*) AS c FROM importers")["c"]
    conn.close()
    assert n >= 190


def test_detect_finds_bad_actors_with_severe_flags(sample_db):
    db_path, _ = sample_db
    conn = connect_customs(db_path)
    for iid, label in BAD_ACTORS.items():
        score = fetch_one(conn, "SELECT * FROM scores WHERE entity_id = ?", (iid,))
        assert score is not None, f"{label} missing score"
        severe = fetch_all(
            conn,
            "SELECT * FROM flags WHERE entity_id = ? AND severity = 'severe'",
            (iid,),
        )
        assert severe, f"{label} ({iid}) should have severe flags; score={dict(score)}"
        assert float(score["score"]) >= 70, f"{label} score too low: {score['score']}"
    # Origin laundering specifically.
    ol = fetch_one(
        conn,
        "SELECT * FROM flags WHERE entity_id = ? AND rule = 'origin_laundering' AND severity = 'severe'",
        ("CUSTIMP0001",),
    )
    assert ol is not None
    conn.close()


def test_benign_importers_do_not_survive(sample_db):
    db_path, _ = sample_db
    conn = connect_customs(db_path)
    for iid, label in BENIGN.items():
        row = fetch_one(conn, "SELECT * FROM verdicts WHERE entity_id = ?", (iid,))
        assert row is not None, f"{label} missing verdict"
        assert row["verdict"] != "SURVIVES", (
            f"{label} unexpectedly SURVIVES: score={row['score']} "
            f"plausibility={row['plausibility']} severe={row['severe_fired']}"
        )
        assert row["verdict"] == "EXPLAINED", (
            f"{label} should be EXPLAINED, got {row['verdict']} "
            f"(score={row['score']}, plausibility={row['plausibility']})"
        )
    conn.close()


def test_bad_actors_survive_in_rules_only(sample_db):
    db_path, _ = sample_db
    conn = connect_customs(db_path)
    for iid, label in BAD_ACTORS.items():
        row = fetch_one(conn, "SELECT * FROM verdicts WHERE entity_id = ?", (iid,))
        assert row is not None, f"{label} missing verdict"
        assert row["verdict"] == "SURVIVES", (
            f"{label} expected SURVIVES, got {row['verdict']} "
            f"(score={row['score']}, plausibility={row['plausibility']}, severe={row['severe_fired']})"
        )
    conn.close()


def test_routing_anomaly_never_severe_alone(sample_db):
    db_path, _ = sample_db
    conn = connect_customs(db_path)
    severe_routing = fetch_all(
        conn,
        "SELECT * FROM flags WHERE rule = 'routing_anomaly' AND severity = 'severe'",
    )
    assert not severe_routing
    conn.close()


def test_packet_contains_required_sections(sample_db):
    db_path, cases_dir = sample_db
    folders = list(cases_dir.glob("CUSTIMP0001_*"))
    assert folders, "expected packet folder for CUSTIMP0001"
    md = (folders[0] / "case.md").read_text(encoding="utf-8")
    js = json.loads((folders[0] / "case.json").read_text(encoding="utf-8"))

    assert "## Flags vs peers" in md
    assert "| Rule | Value | Peer baseline | Threshold | Severity |" in md
    assert "## Defender output" in md
    assert "## Source provenance" in md
    assert "Source file:" in md
    assert "## Originality" in md
    assert "## Route" in md
    assert "False Claims Act qui tam" in md
    assert "19 USC 1619" in md
    assert "Entered value and duty are not in public data" in md
    assert ATTORNEY_DISCLAIMER in md
    assert "—" not in md  # no em dashes

    assert js["defender"]["result"] is not None
    assert js["attorney_disclaimer"] == ATTORNEY_DISCLAIMER
    assert js["importer"]["source_file"]
    assert js["flags"]
