"""Procurement run summary helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.common.db import fetch_all, fetch_one
from src.lane_procurement.dbutil import connect_procurement


def build_run_summary(db_path: Path | str, llm_mode: bool) -> dict[str, Any]:
    conn = connect_procurement(db_path)
    recipients = fetch_one(conn, "SELECT COUNT(*) AS c FROM recipients")
    flagged = fetch_one(conn, "SELECT COUNT(*) AS c FROM scores WHERE score > 0 AND flag_count > 0")
    verdicts = fetch_all(conn, "SELECT verdict, COUNT(*) AS c FROM verdicts GROUP BY verdict")
    vmap = {r["verdict"]: r["c"] for r in verdicts}
    survivors = fetch_all(
        conn,
        """
        SELECT v.entity_id AS uei, v.verdict, v.score, v.plausibility, v.severe_fired,
               r.recipient_name, r.naics_code, r.hq_state
        FROM verdicts v
        JOIN recipients r ON r.uei = v.entity_id
        WHERE v.verdict = 'SURVIVES'
        ORDER BY v.score DESC
        """,
    )
    explained = fetch_all(
        conn,
        """
        SELECT v.entity_id AS uei, v.verdict, v.score, v.plausibility, r.recipient_name
        FROM verdicts v
        JOIN recipients r ON r.uei = v.entity_id
        WHERE v.verdict = 'EXPLAINED'
        ORDER BY v.score DESC
        """,
    )
    summary = {
        "lane": "procurement",
        "mode": "llm" if llm_mode else "rules-only",
        "providers_scanned": recipients["c"] if recipients else 0,
        "recipients_scanned": recipients["c"] if recipients else 0,
        "flagged": flagged["c"] if flagged else 0,
        "explained": vmap.get("EXPLAINED", 0),
        "survivors": vmap.get("SURVIVES", 0),
        "needs_more_data": vmap.get("NEEDS MORE DATA", 0),
        "verdict_counts": vmap,
        "survivor_rows": [dict(r) for r in survivors],
        "explained_rows": [dict(r) for r in explained],
    }
    conn.close()
    return summary


def write_summary_files(out_dir: Path | str, summary: dict[str, Any]) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "summary.json"
    path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    md = out_dir / "summary.md"
    lines = [
        "# BADGE Hunter procurement run summary",
        "",
        f"- Mode: {summary['mode']}",
        f"- Recipients scanned: {summary.get('recipients_scanned', summary.get('providers_scanned'))}",
        f"- Flagged: {summary['flagged']}",
        f"- Explained: {summary['explained']}",
        f"- Survivors: {summary['survivors']}",
        f"- Needs more data: {summary['needs_more_data']}",
        "",
        "## Survivors",
        "",
        "| UEI | Name | Score | Plausibility |",
        "| --- | --- | --- | --- |",
    ]
    for r in summary.get("survivor_rows") or []:
        lines.append(
            f"| {r.get('uei')} | {r.get('recipient_name')} | {r.get('score')} | {r.get('plausibility')} |"
        )
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
