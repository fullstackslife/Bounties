"""Customs survivor case packets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.common.constants import ATTORNEY_DISCLAIMER, ORIGINALITY_WARNING
from src.common.db import fetch_all, fetch_one, log_run
from src.common.textutil import safe_text, slugify
from src.lane_customs.dbutil import connect_customs


def build_case_dict(conn, importer_id: str) -> dict[str, Any]:
    imp = fetch_one(conn, "SELECT * FROM importers WHERE importer_id = ?", (importer_id,))
    if not imp:
        raise ValueError(f"Unknown importer_id {importer_id}")
    flags = fetch_all(
        conn, "SELECT * FROM flags WHERE entity_id = ? ORDER BY severity DESC, rule", (importer_id,)
    )
    score = fetch_one(conn, "SELECT * FROM scores WHERE entity_id = ?", (importer_id,))
    finder = fetch_one(conn, "SELECT * FROM finder_results WHERE entity_id = ?", (importer_id,))
    defender = fetch_one(conn, "SELECT * FROM defender_results WHERE entity_id = ?", (importer_id,))
    verdict = fetch_one(conn, "SELECT * FROM verdicts WHERE entity_id = ?", (importer_id,))
    shipments = fetch_all(conn, "SELECT * FROM shipments WHERE importer_id = ?", (importer_id,))
    finder_json = json.loads(finder["result_json"]) if finder and finder["result_json"] else None
    defender_json = json.loads(defender["result_json"]) if defender and defender["result_json"] else None
    why_failed = None
    if verdict and verdict["verdict"] == "SURVIVES":
        why_failed = (
            f"Defender plausibility={defender['plausibility'] if defender else None} is under 40 "
            f"while detection score={score['score'] if score else None} and at least one severe rule fired."
        )
    return {
        "lane": "customs",
        "importer": dict(imp),
        "score": dict(score) if score else None,
        "flags": [dict(f) for f in flags],
        "shipments": [dict(s) for s in shipments],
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
                "The cross-join of public bill-of-lading fields, AD/CVD product keywords, "
                "and optional manufacturer enrichment into a scored Finder/Defender packet "
                "is the local analysis."
            ),
            "public_sources_used": [
                "User-supplied bill of lading / manifest CSV",
                "AD/CVD product reference in config/ad_cvd_orders.csv",
                "Optional tariff rate stub in config/tariff_rate_reference.csv",
                "Optional manufacturer enrichment fields when supplied in CSV",
            ],
            "warning": ORIGINALITY_WARNING,
        },
        "label": "outlier / defense / verdict packet - not a fraud determination",
        "source_sample_path": imp["source_file"],
        "public_data_note": (
            "Entered value and duty are not in public manifest data and are not invented here."
        ),
    }


def render_case_md(case: dict[str, Any]) -> str:
    r = case["importer"]
    lines = [
        f"# Case packet: {r['importer_name']} (importer {r['importer_id']})",
        "",
        "## Label",
        "",
        safe_text(case["label"]),
        "",
        "## Importer identity",
        "",
        f"- Importer ID: {r['importer_id']}",
        f"- Name: {r['importer_name']}",
        f"- Consignee display: {r.get('consignee_display')}",
        f"- Manufacturer name: {r.get('manufacturer_name') or 'absent'}",
        f"- Manufacturer country: {r.get('manufacturer_country') or 'absent'}",
        f"- HS code: {r.get('hs_code') or 'absent'}",
        f"- Declared value USD (optional enrichment): {r.get('declared_value_usd') if r.get('declared_value_usd') is not None else 'absent'}",
        "",
        safe_text(case.get("public_data_note") or ""),
        "",
        "## Shipments",
        "",
        "| BOL | Shipper | Description | Weight kg | Qty | Export country | POL | POD |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s in case["shipments"]:
        lines.append(
            f"| {s.get('bill_of_lading')} | {s.get('shipper')} | {s.get('cargo_description')} | "
            f"{s.get('weight_kg')} | {s.get('quantity')} | {s.get('export_country')} | "
            f"{s.get('port_of_lading')} | {s.get('port_of_discharge')} |"
        )
    lines.extend(
        [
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
            "## Route",
            "",
            "Two options are listed without recommendation:",
            "",
            "1. False Claims Act qui tam.",
            "2. Customs informant award under 19 USC 1619 (up to 25 percent, capped at 250,000 dollars).",
            "",
            "Entered value and duty are not in public data.",
            "",
            "## One-page attorney summary",
            "",
            safe_text(
                f"Importer {r['importer_name']} (ID {r['importer_id']}) is a statistical outlier on "
                f"public bill-of-lading aggregates. Detection score="
                f"{case.get('score', {}).get('score') if case.get('score') else 'n/a'}; "
                f"Defender plausibility={defender.get('plausibility')}; verdict={v.get('verdict')}. "
                "All numeric values above are copied from stored ingest and detection rows. "
                "Entered value and duty are not in public data."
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
    conn = connect_customs(db_path)
    survivors = fetch_all(
        conn,
        "SELECT entity_id FROM verdicts WHERE verdict = 'SURVIVES' ORDER BY score DESC",
    )
    written: list[str] = []
    for row in survivors:
        importer_id = row["entity_id"]
        case = build_case_dict(conn, importer_id)
        folder = cases_dir / f"{importer_id}_{slugify(case['importer']['importer_name'])}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "case.json").write_text(json.dumps(case, indent=2), encoding="utf-8")
        (folder / "case.md").write_text(render_case_md(case), encoding="utf-8")
        written.append(str(folder))
    summary = {"survivors": len(written), "paths": written}
    log_run(conn, "packet", "Customs packets written", {"survivors": len(written)})
    conn.close()
    return summary
