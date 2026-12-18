"""Pure-code verdict logic. No LLM. Thin wrapper over shared engine."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.common.constants import (
    VERDICT_EXPLAINED,
    VERDICT_NEEDS_MORE_DATA,
    VERDICT_SURVIVES,
)
from src.common.db import connect, fetch_all, fetch_one, init_db, log_run
from src.common.verdict import compute_verdict

__all__ = [
    "VERDICT_SURVIVES",
    "VERDICT_EXPLAINED",
    "VERDICT_NEEDS_MORE_DATA",
    "compute_verdict",
    "apply_verdicts",
]


def apply_verdicts(db_path: Path | str) -> dict[str, Any]:
    db_path = Path(db_path)
    conn = connect(db_path)
    init_db(conn)
    conn.execute("DELETE FROM verdicts")
    conn.commit()

    scores = {r["npi"]: r for r in fetch_all(conn, "SELECT * FROM scores")}
    defenders = {r["npi"]: r for r in fetch_all(conn, "SELECT * FROM defender_results")}
    # Also consider anyone with flags even if defender missing.
    npis = set(scores.keys()) | set(defenders.keys())
    counts = {VERDICT_SURVIVES: 0, VERDICT_EXPLAINED: 0, VERDICT_NEEDS_MORE_DATA: 0}

    for npi in npis:
        sc = scores.get(npi)
        score = float(sc["score"]) if sc else 0.0
        severe_count = int(sc["severe_count"]) if sc else 0
        severe_fired = severe_count > 0
        # Confirm severe from flags table as well.
        if not severe_fired:
            row = fetch_one(
                conn,
                "SELECT COUNT(*) AS c FROM flags WHERE npi = ? AND severity = 'severe'",
                (npi,),
            )
            severe_fired = bool(row and row["c"] > 0)
            severe_count = int(row["c"]) if row else 0

        def_row = defenders.get(npi)
        if def_row and def_row["plausibility"] is not None:
            plausibility = float(def_row["plausibility"])
        else:
            # No defender result: treat as unknown mid-low so we do not auto-SURVIVE
            # without a defense pass, unless score+severe still needs human review.
            plausibility = 50.0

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
                (npi, verdict, score, plausibility, severe_fired, rule_inputs_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                npi,
                verdict,
                score,
                plausibility,
                1 if severe_fired else 0,
                json.dumps(rule_inputs),
            ),
        )
        counts[verdict] = counts.get(verdict, 0) + 1

    conn.commit()
    log_run(conn, "verdict", "Verdicts applied", counts)
    conn.close()
    return counts
