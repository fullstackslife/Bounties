"""Acceptance tests for procurement lane on synthetic sample."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.common.constants import ATTORNEY_DISCLAIMER
from src.common.db import fetch_all, fetch_one
from src.lane_procurement.dbutil import connect_procurement
from src.lane_procurement.defender import run_defender
from src.lane_procurement.detect import detect
from src.lane_procurement.finder import run_finder
from src.lane_procurement.ingest import ingest_csv
from src.lane_procurement.packet import write_survivor_packets
from src.lane_procurement.verdict import apply_verdicts

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "sample_procurement_synthetic.csv"
NAICS = ROOT / "config" / "naics_size_standards.csv"
PROMPTS = ROOT / "prompts"

BAD = {
    "SYNTHUEI0001XX": "SYNTHETIC_SIZE_MISREP",
    "SYNTHUEI0002XX": "SYNTHETIC_PASS_THROUGH",
    "SYNTHUEI0003XX": "SYNTHETIC_EXCLUDED",
}
BENIGN = {
    "SYNTHUEI0004XX": "SYNTHETIC_GROWING_SB",
    "SYNTHUEI0005XX": "SYNTHETIC_MENTOR_PROTEGE",
}


@pytest.fixture(scope="module")
def sample_db(tmp_path_factory):
    assert SAMPLE.exists()
    tmp = tmp_path_factory.mktemp("proc")
    db = tmp / "badge.db"
    ingest_csv(SAMPLE, db)
    detect(db, NAICS)
    run_finder(db, PROMPTS, no_llm=True)
    run_defender(db, PROMPTS, no_llm=True)
    apply_verdicts(db)
    cases = tmp / "cases"
    write_survivor_packets(db, cases)
    return db, cases


def test_detect_finds_three_bad_actors_with_severe(sample_db):
    db, _ = sample_db
    conn = connect_procurement(db)
    for uei, label in BAD.items():
        score = fetch_one(conn, "SELECT * FROM scores WHERE entity_id = ?", (uei,))
        assert score is not None, label
        severe = fetch_all(
            conn,
            "SELECT * FROM flags WHERE entity_id = ? AND severity = 'severe'",
            (uei,),
        )
        assert severe, f"{label} needs severe flags; score={dict(score)}"
        assert float(score["score"]) >= 60
    conn.close()


def test_benign_do_not_survive(sample_db):
    db, _ = sample_db
    conn = connect_procurement(db)
    for uei, label in BENIGN.items():
        row = fetch_one(conn, "SELECT * FROM verdicts WHERE entity_id = ?", (uei,))
        assert row is not None, label
        assert row["verdict"] != "SURVIVES", label
        assert row["verdict"] == "EXPLAINED", f"{label} got {row['verdict']}"
    conn.close()


def test_bad_actors_survive(sample_db):
    db, _ = sample_db
    conn = connect_procurement(db)
    for uei, label in BAD.items():
        row = fetch_one(conn, "SELECT * FROM verdicts WHERE entity_id = ?", (uei,))
        assert row is not None and row["verdict"] == "SURVIVES", label
    conn.close()


def test_packet_sections(sample_db):
    _, cases = sample_db
    folders = list(cases.glob("SYNTHUEI0001XX_*"))
    assert folders
    md = (folders[0] / "case.md").read_text(encoding="utf-8")
    js = json.loads((folders[0] / "case.json").read_text(encoding="utf-8"))
    assert "## Flags vs peers" in md
    assert "## Defender output" in md
    assert "## Source provenance" in md
    assert "## Originality" in md
    assert ATTORNEY_DISCLAIMER in md
    assert "—" not in md
    assert js["defender"]["result"] is not None
    assert js["attorney_disclaimer"] == ATTORNEY_DISCLAIMER
