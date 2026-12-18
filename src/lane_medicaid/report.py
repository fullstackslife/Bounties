"""Run summary and dashboard data helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.common.db import connect, fetch_all, fetch_one, init_db


def build_run_summary(db_path: Path | str, llm_mode: bool) -> dict[str, Any]:
    conn = connect(db_path)
    init_db(conn)

    providers = fetch_one(conn, "SELECT COUNT(*) AS c FROM providers")
    flagged = fetch_one(conn, "SELECT COUNT(*) AS c FROM scores WHERE score > 0 AND flag_count > 0")
    verdicts = fetch_all(conn, "SELECT verdict, COUNT(*) AS c FROM verdicts GROUP BY verdict")
    vmap = {r["verdict"]: r["c"] for r in verdicts}

    survivors = fetch_all(
        conn,
        """
        SELECT v.npi, v.verdict, v.score, v.plausibility, v.severe_fired,
               p.provider_name, p.specialty, p.state, p.total_payment, p.entity_type
        FROM verdicts v
        JOIN providers p ON p.npi = v.npi
        WHERE v.verdict = 'SURVIVES'
        ORDER BY v.score DESC
        """,
    )
    explained = fetch_all(
        conn,
        """
        SELECT v.npi, v.verdict, v.score, v.plausibility,
               p.provider_name, p.specialty, p.state
        FROM verdicts v
        JOIN providers p ON p.npi = v.npi
        WHERE v.verdict = 'EXPLAINED'
        ORDER BY v.score DESC
        """,
    )
    logs = fetch_all(conn, "SELECT ts, stage, message, detail_json FROM run_log ORDER BY id")

    summary = {
        "mode": "llm" if llm_mode else "rules-only",
        "providers_scanned": providers["c"] if providers else 0,
        "flagged": flagged["c"] if flagged else 0,
        "explained": vmap.get("EXPLAINED", 0),
        "survivors": vmap.get("SURVIVES", 0),
        "needs_more_data": vmap.get("NEEDS MORE DATA", 0),
        "verdict_counts": vmap,
        "survivor_rows": [dict(r) for r in survivors],
        "explained_rows": [dict(r) for r in explained],
        "run_log": [dict(r) for r in logs],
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
        "# BADGE Hunter run summary",
        "",
        f"- Mode: {summary['mode']}",
        f"- Providers scanned: {summary['providers_scanned']}",
        f"- Flagged: {summary['flagged']}",
        f"- Explained: {summary['explained']}",
        f"- Survivors: {summary['survivors']}",
        f"- Needs more data: {summary['needs_more_data']}",
        "",
        "## Survivors",
        "",
        "| NPI | Name | Specialty | State | Score | Plausibility | Payment |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in summary.get("survivor_rows") or []:
        lines.append(
            f"| {r['npi']} | {r['provider_name']} | {r['specialty']} | {r['state']} | "
            f"{r['score']} | {r['plausibility']} | {r['total_payment']} |"
        )
    if not summary.get("survivor_rows"):
        lines.append("| (none) | | | | | | |")
    lines.extend(["", "## Explained (sample)", ""])
    for r in (summary.get("explained_rows") or [])[:20]:
        lines.append(
            f"- {r['npi']} {r['provider_name']}: score={r['score']}, plausibility={r['plausibility']}"
        )
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
