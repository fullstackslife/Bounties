"""Procurement survivor case packets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.common.constants import ATTORNEY_DISCLAIMER, ORIGINALITY_WARNING
from src.common.db import fetch_all, fetch_one, log_run
from src.common.textutil import safe_text, slugify
from src.lane_procurement.dbutil import connect_procurement


def build_case_dict(conn, uei: str) -> dict[str, Any]:
    rec = fetch_one(conn, "SELECT * FROM recipients WHERE uei = ?", (uei,))
    if not rec:
        raise ValueError(f"Unknown UEI {uei}")
    flags = fetch_all(
        conn, "SELECT * FROM flags WHERE entity_id = ? ORDER BY severity DESC, rule", (uei,)
    )
    score = fetch_one(conn, "SELECT * FROM scores WHERE entity_id = ?", (uei,))
    finder = fetch_one(conn, "SELECT * FROM finder_results WHERE entity_id = ?", (uei,))
    defender = fetch_one(conn, "SELECT * FROM defender_results WHERE entity_id = ?", (uei,))
    verdict = fetch_one(conn, "SELECT * FROM verdicts WHERE entity_id = ?", (uei,))
    awards = fetch_all(conn, "SELECT * FROM awards WHERE uei = ?", (uei,))
    finder_json = json.loads(finder["result_json"]) if finder and finder["result_json"] else None
    defender_json = json.loads(defender["result_json"]) if defender and defender["result_json"] else None
    why_failed = None
    if verdict and verdict["verdict"] == "SURVIVES":
        why_failed = (
            f"Defender plausibility={defender['plausibility'] if defender else None} is under 40 "
            f"while detection score={score['score'] if score else None} and at least one severe rule fired."
        )
    return {
        "lane": "procurement",
        "recipient": dict(rec),
        "score": dict(score) if score else None,
        "flags": [dict(f) for f in flags],
        "awards": [dict(a) for a in awards],
        "finder": {
            "status": finder["status"] if finder else None,
            "result": finder_json,
            "prompt_text": finder["prompt_text"] if finder else None,
        },
        "defender": {
            "status": defender["status"] if defender else None,
            "result": defender_json,
            "plausibility": defender["plausibility"] if defender else None,
            "prompt_text": defender["prompt_text"] if defender else None,
            "why_failed": why_failed,
        },
        "verdict": dict(verdict) if verdict else None,
        "attorney_disclaimer": ATTORNEY_DISCLAIMER,
        "originality": {
            "what_is_not_published": (
                "The cross-join of award rows, NAICS size standards, set-aside type, "
                "and enrichment flags into a scored Finder/Defender packet is the local analysis."
            ),
            "public_sources_used": [
                "USASpending.gov award data (when fetched) or user-supplied award CSV",
                "SBA size standards table in config/naics_size_standards.csv",
                "Optional SAM enrichment fields when supplied in CSV",
            ],
            "warning": ORIGINALITY_WARNING,
        },
        "label": "outlier / defense / verdict packet - not a fraud determination",
        "source_sample_path": rec["source_file"],
    }


def render_case_md(case: dict[str, Any]) -> str:
    r = case["recipient"]
    lines = [
        f"# Case packet: {r['recipient_name']} (UEI {r['uei']})",
        "",
        "## Label",
        "",
        safe_text(case["label"]),
        "",
        "## Recipient identity",
        "",
        f"- UEI: {r['uei']}",
        f"- Name: {r['recipient_name']}",
        f"- Parent company: {r.get('parent_company') or 'unknown'}",
        f"- NAICS: {r.get('naics_code')}",
        f"- HQ state: {r.get('hq_state')}",
        f"- Reported revenue USD: {r.get('reported_revenue_usd')}",
        f"- Reported employees: {r.get('reported_employees')}",
        "",
        "## Awards",
        "",
        "| Award ID | Agency | Amount | Set-aside | Sub share % | Origin | Buy American |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for a in case["awards"]:
        lines.append(
            f"| {a.get('award_id')} | {a.get('agency')} | {a.get('award_amount_usd')} | "
            f"{a.get('set_aside_type')} | {a.get('subcontractor_share_pct')} | "
            f"{a.get('product_origin_country')} | {a.get('buy_american_certified')} |"
        )
    lines.extend(
        [
            "",
            "## Size standard comparison",
            "",
            "See flags table for size_misrepresentation rows (reported vs NAICS threshold).",
            "",
            "## Flags vs peers",
            "",
            "| Rule | Value | Peer baseline | Threshold | Severity |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for f in case["flags"]:
        lines.append(
            f"| {f['rule']} | {f['value']} | {f['peer_baseline']} | {f['threshold']} | {f['severity']} |"
        )
    if not case["flags"]:
        lines.append("| (none) | | | | |")

    lines.extend(["", "## Detection score", ""])
    if case.get("score"):
        lines.append(f"- Score: {case['score'].get('score')}")
        lines.append(f"- Severe count: {case['score'].get('severe_count')}")

    lines.extend(["", "## Finder output", ""])
    finder = case.get("finder") or {}
    lines.append(f"- Status: {finder.get('status')}")
    if finder.get("result"):
        lines.append("```json")
        lines.append(json.dumps(finder["result"], indent=2))
        lines.append("```")

    lines.extend(["", "## Defender output", ""])
    defender = case.get("defender") or {}
    lines.append(f"- Status: {defender.get('status')}")
    lines.append(f"- Plausibility: {defender.get('plausibility')}")
    if defender.get("why_failed"):
        lines.append(f"- Why defense failed for SURVIVES: {safe_text(defender['why_failed'])}")
    if defender.get("result"):
        lines.append("```json")
        lines.append(json.dumps(defender["result"], indent=2))
        lines.append("```")

    lines.extend(["", "## Verdict", ""])
    v = case.get("verdict") or {}
    lines.append(f"- Verdict: {v.get('verdict')}")
    lines.append(f"- Rule inputs: `{v.get('rule_inputs_json')}`")

    lines.extend(["", "## Source provenance", ""])
    lines.append(f"- Source file: {r.get('source_file')}")
    lines.append(f"- Retrieval date: {r.get('retrieval_date')}")

    orig = case.get("originality") or {}
    lines.extend(
        [
            "",
            "## Originality",
            "",
            f"- Local analysis: {safe_text(orig.get('what_is_not_published') or '')}",
            "- Public sources used:",
        ]
    )
    for s in orig.get("public_sources_used") or []:
        lines.append(f"  - {safe_text(s)}")
    lines.append(f"- Warning: {safe_text(orig.get('warning') or ORIGINALITY_WARNING)}")

    lines.extend(
        [
            "",
            "## One-page attorney summary",
            "",
            safe_text(
                f"Recipient {r['recipient_name']} (UEI {r['uei']}) is a statistical outlier on "
                f"public award aggregates. Detection score={case.get('score', {}).get('score') if case.get('score') else 'n/a'}; "
                f"Defender plausibility={defender.get('plausibility')}; verdict={v.get('verdict')}. "
                "All numeric values above are copied from stored ingest and detection rows."
            ),
            "",
            ATTORNEY_DISCLAIMER,
            "",
        ]
    )
    return "\n".join(lines)


def write_survivor_packets(db_path: Path | str, cases_dir: Path | str) -> dict[str, Any]:
    cases_dir = Path(cases_dir)
    cases_dir.mkdir(parents=True, exist_ok=True)
    conn = connect_procurement(db_path)
    survivors = fetch_all(
        conn,
        "SELECT entity_id FROM verdicts WHERE verdict = 'SURVIVES' ORDER BY score DESC",
    )
    written: list[str] = []
    for row in survivors:
        uei = row["entity_id"]
        case = build_case_dict(conn, uei)
        folder = cases_dir / f"{uei}_{slugify(case['recipient']['recipient_name'])}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "case.json").write_text(json.dumps(case, indent=2), encoding="utf-8")
        (folder / "case.md").write_text(render_case_md(case), encoding="utf-8")
        written.append(str(folder))
    summary = {"survivors": len(written), "paths": written}
    log_run(conn, "packet", "Procurement packets written", {"survivors": len(written)})
    conn.close()
    return summary
