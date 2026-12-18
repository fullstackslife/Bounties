"""Customs run summary helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.common.db import fetch_all, fetch_one
from src.lane_customs.dbutil import connect_customs


def build_run_summary(db_path: Path | str, llm_mode: bool) -> dict[str, Any]:
    conn = connect_customs(db_path)
    importers = fetch_one(conn, "SELECT COUNT(*) AS c FROM importers")
    flagged = fetch_one(conn, "SELECT COUNT(*) AS c FROM scores WHERE score > 0 AND flag_count > 0")
    verdicts = fetch_all(conn, "SELECT verdict, COUNT(*) AS c FROM verdicts GROUP BY verdict")
    vmap = {r["verdict"]: r["c"] for r in verdicts}
    survivors = fetch_all(
        conn,
        """
        SELECT v.entity_id AS importer_id, v.verdict, v.score, v.plausibility, v.severe_fired,
               i.importer_name, i.manufacturer_country
        FROM verdicts v
        JOIN importers i ON i.importer_id = v.entity_id
        WHERE v.verdict = 'SURVIVES'
        ORDER BY v.score DESC
        """,
    )
    explained = fetch_all(
        conn,
        """
        SELECT v.entity_id AS importer_id, v.verdict, v.score, v.plausibility, i.importer_name
        FROM verdicts v
        JOIN importers i ON i.importer_id = v.entity_id
        WHERE v.verdict = 'EXPLAINED'
        ORDER BY v.score DESC
        """,
    )
    summary = {
        "lane": "customs",
        "mode": "llm" if llm_mode else "rules-only",
        "importers_scanned": importers["c"] if importers else 0,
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
        "# BADGE Hunter customs run summary",
        "",
        f"- Mode: {summary['mode']}",
        f"- Importers scanned: {summary.get('importers_scanned')}",
        f"- Flagged: {summary['flagged']}",
        f"- Explained: {summary['explained']}",
        f"- Survivors: {summary['survivors']}",
        f"- Needs more data: {summary['needs_more_data']}",
        "",
        "## Survivors",
        "",
        "| Importer ID | Name | Score | Plausibility |",
        "| --- | --- | --- | --- |",
    ]
    for r in summary.get("survivor_rows") or []:
        lines.append(
            f"| {r.get('importer_id')} | {r.get('importer_name')} | {r.get('score')} | {r.get('plausibility')} |"
        )
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
