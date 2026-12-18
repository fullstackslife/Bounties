"""Acceptance tests on sample_synthetic.csv."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.common.db import connect, fetch_all, fetch_one
from src.lane_medicaid.defender import run_defender
from src.lane_medicaid.detect import detect
from src.lane_medicaid.finder import run_finder
from src.lane_medicaid.ingest import ingest_csv
from src.lane_medicaid.packet import ATTORNEY_DISCLAIMER, write_survivor_packets
from src.lane_medicaid.verdict import apply_verdicts

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "sample_synthetic.csv"
HCPCS = ROOT / "config" / "hcpcs_minutes.csv"
PROMPTS = ROOT / "prompts"

BAD_ACTORS = {
    "1999000001": "SYNTHETIC_IMPOSSIBLE_HOURS",
    "1999000002": "SYNTHETIC_UNITS_PER_BENE",
    "1999000003": "SYNTHETIC_PEER_OUTLIER",
}
BENIGN = {
    "1999000004": "SYNTHETIC_GROUP_BILLING",
    "1999000005": "SYNTHETIC_HIGH_VOLUME_NORMAL",
}


@pytest.fixture(scope="module")
def sample_db(tmp_path_factory):
    assert SAMPLE.exists(), "sample_synthetic.csv missing - run scripts/generate_sample.py"
    tmp = tmp_path_factory.mktemp("badge_sample")
    db_path = tmp / "badge.db"
    ingest_csv(SAMPLE, db_path)
    detect(db_path, HCPCS)
    run_finder(db_path, PROMPTS, threshold=60.0, no_llm=True)
    run_defender(db_path, PROMPTS, threshold=60.0, no_llm=True)
    apply_verdicts(db_path)
    cases_dir = tmp / "cases"
    write_survivor_packets(db_path, cases_dir)
    return db_path, cases_dir


def test_ingest_provider_count(sample_db):
    db_path, _ = sample_db
    conn = connect(db_path)
    n = fetch_one(conn, "SELECT COUNT(*) AS c FROM providers")["c"]
    conn.close()
    assert n >= 190


def test_detect_finds_three_bad_actors_with_severe_flags(sample_db):
    db_path, _ = sample_db
    conn = connect(db_path)
    for npi, label in BAD_ACTORS.items():
        score = fetch_one(conn, "SELECT * FROM scores WHERE npi = ?", (npi,))
        assert score is not None, f"{label} missing score"
        severe = fetch_all(
            conn,
            "SELECT * FROM flags WHERE npi = ? AND severity = 'severe'",
            (npi,),
        )
        assert severe, f"{label} ({npi}) should have severe flags; score={dict(score)}"
        assert float(score["score"]) >= 60, f"{label} score too low: {score['score']}"
    # Impossible hours specifically.
    hours_flag = fetch_one(
        conn,
        "SELECT * FROM flags WHERE npi = ? AND rule = 'implied_hours_day' AND severity = 'severe'",
        ("1999000001",),
    )
    assert hours_flag is not None
    assert float(hours_flag["value"]) > 24
    conn.close()


def test_benign_providers_do_not_survive(sample_db):
    db_path, _ = sample_db
    conn = connect(db_path)
    for npi, label in BENIGN.items():
        row = fetch_one(conn, "SELECT * FROM verdicts WHERE npi = ?", (npi,))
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
    conn = connect(db_path)
    for npi, label in BAD_ACTORS.items():
        row = fetch_one(conn, "SELECT * FROM verdicts WHERE npi = ?", (npi,))
        assert row is not None, f"{label} missing verdict"
        assert row["verdict"] == "SURVIVES", (
            f"{label} expected SURVIVES, got {row['verdict']} "
            f"(score={row['score']}, plausibility={row['plausibility']}, severe={row['severe_fired']})"
        )
    conn.close()


def test_packet_contains_required_sections(sample_db):
    db_path, cases_dir = sample_db
    # Use impossible-hours survivor packet.
    folders = list(cases_dir.glob("1999000001_*"))
    assert folders, "expected packet folder for 1999000001"
    md = (folders[0] / "case.md").read_text(encoding="utf-8")
    js = json.loads((folders[0] / "case.json").read_text(encoding="utf-8"))

    assert "## Flags vs peers" in md
    assert "| Rule | Value | Peer baseline | Threshold | Severity |" in md
    assert "## Defender output" in md
    assert "## Source provenance" in md
    assert "Source file:" in md
    assert ATTORNEY_DISCLAIMER in md
    assert "—" not in md  # no em dashes

    assert js["defender"]["result"] is not None
    assert js["attorney_disclaimer"] == ATTORNEY_DISCLAIMER
    assert js["provider"]["source_file"]
    assert js["flags"]
