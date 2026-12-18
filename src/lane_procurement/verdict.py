"""Procurement verdicts - shared pure-code thresholds."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.common.constants import (
    VERDICT_EXPLAINED,
    VERDICT_NEEDS_MORE_DATA,
    VERDICT_SURVIVES,
)
from src.common.db import fetch_all, fetch_one, log_run
from src.common.verdict import compute_verdict
from src.lane_procurement.dbutil import connect_procurement


def apply_verdicts(db_path: Path | str) -> dict[str, Any]:
    conn = connect_procurement(db_path)
    conn.execute("DELETE FROM verdicts")
    conn.commit()
    scores = {r["entity_id"]: r for r in fetch_all(conn, "SELECT * FROM scores")}
    defenders = {r["entity_id"]: r for r in fetch_all(conn, "SELECT * FROM defender_results")}
    entities = set(scores) | set(defenders)
    counts = {VERDICT_SURVIVES: 0, VERDICT_EXPLAINED: 0, VERDICT_NEEDS_MORE_DATA: 0}

    for entity_id in entities:
        sc = scores.get(entity_id)
        score = float(sc["score"]) if sc else 0.0
        severe_count = int(sc["severe_count"]) if sc else 0
        severe_fired = severe_count > 0
        if not severe_fired:
            row = fetch_one(
                conn,
                "SELECT COUNT(*) AS c FROM flags WHERE entity_id = ? AND severity = 'severe'",
                (entity_id,),
            )
            severe_fired = bool(row and row["c"] > 0)
            severe_count = int(row["c"]) if row else 0
        def_row = defenders.get(entity_id)
        plausibility = float(def_row["plausibility"]) if def_row and def_row["plausibility"] is not None else 50.0
        verdict = compute_verdict(score, plausibility, severe_fired)
        rule_inputs = {
            "score": score,
            "plausibility": plausibility,
            "severe_fired": severe_fired,
            "severe_count": severe_count,
            "rules": {
                "SURVIVES": "score >= 70 AND plausibility < 40 AND severe_fired",
                "EXPLAINED": "plausibility >= 70",
                "NEEDS MORE DATA": "else",
            },
        }
        conn.execute(
            """
            INSERT OR REPLACE INTO verdicts
                (entity_id, verdict, score, plausibility, severe_fired, rule_inputs_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (entity_id, verdict, score, plausibility, 1 if severe_fired else 0, json.dumps(rule_inputs)),
        )
        counts[verdict] = counts.get(verdict, 0) + 1
    conn.commit()
    log_run(conn, "verdict", "Procurement verdicts applied", counts)
    conn.close()
    return counts
