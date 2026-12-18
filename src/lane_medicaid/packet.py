"""Write survivor case packets. Every number traces to stored input rows."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from src.common.db import connect, fetch_all, fetch_one, init_db, log_run

ATTORNEY_DISCLAIMER = (
    "This is a statistical outlier packet, not proof of fraud. "
    "Do not file or contact the government from this tool. "
    "Next step is review by a False Claims Act / qui tam attorney."
)


def _lastname(provider_name: str) -> str:
    name = (provider_name or "UNKNOWN").strip()
    if "," in name:
        last = name.split(",", 1)[0].strip()
    else:
        parts = name.split()
        last = parts[-1] if parts else "UNKNOWN"
    last = re.sub(r"[^A-Za-z0-9_-]+", "", last) or "UNKNOWN"
    return last.upper()


def _safe(text: str) -> str:
    """Replace em dashes and similar with hyphens."""
    return (
        (text or "")
        .replace("\u2014", "-")
        .replace("\u2013", "-")
        .replace("—", "-")
        .replace("–", "-")
    )


def build_case_dict(conn, npi: str) -> dict[str, Any]:
    prov = fetch_one(conn, "SELECT * FROM providers WHERE npi = ?", (npi,))
    if not prov:
        raise ValueError(f"Unknown NPI {npi}")
    flags = fetch_all(conn, "SELECT * FROM flags WHERE npi = ? ORDER BY severity DESC, rule", (npi,))
    score = fetch_one(conn, "SELECT * FROM scores WHERE npi = ?", (npi,))
    finder = fetch_one(conn, "SELECT * FROM finder_results WHERE npi = ?", (npi,))
    defender = fetch_one(conn, "SELECT * FROM defender_results WHERE npi = ?", (npi,))
    verdict = fetch_one(conn, "SELECT * FROM verdicts WHERE npi = ?", (npi,))
    payments = fetch_all(conn, "SELECT * FROM payments_by_hcpcs WHERE npi = ?", (npi,))

    finder_json = json.loads(finder["result_json"]) if finder and finder["result_json"] else None
    defender_json = json.loads(defender["result_json"]) if defender and defender["result_json"] else None
    enrichment = json.loads(prov["enrichment_json"]) if prov["enrichment_json"] else {}

    why_defender_failed = None
    if verdict and verdict["verdict"] == "SURVIVES":
        plaus = defender["plausibility"] if defender else None
        why_defender_failed = (
            f"Defender plausibility={plaus} is under 40 while detection score="
            f"{score['score'] if score else None} and at least one severe rule fired. "
            "Innocent explanations were not sufficiently supported by supplied facts."
        )

    return {
        "provider": {
            "npi": prov["npi"],
            "provider_name": prov["provider_name"],
            "specialty": prov["specialty"],
            "state": prov["state"],
            "entity_type": prov["entity_type"],
            "taxonomy": prov["taxonomy"],
            "practice_address": prov["practice_address"],
            "staff_count": prov["staff_count"],
            "location_count": prov["location_count"],
            "review_count": prov["review_count"],
            "payment_year": prov["payment_year"],
            "total_beneficiaries": prov["total_beneficiaries"],
            "total_services": prov["total_services"],
            "total_submitted_charges": prov["total_submitted_charges"],
            "total_payment": prov["total_payment"],
            "source_file": prov["source_file"],
            "retrieval_date": prov["retrieval_date"],
            "enrichment": enrichment,
        },
        "score": dict(score) if score else None,
        "flags": [dict(f) for f in flags],
        "payments": [dict(p) for p in payments],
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
            "why_failed": why_defender_failed,
        },
        "verdict": dict(verdict) if verdict else None,
        "attorney_disclaimer": ATTORNEY_DISCLAIMER,
        "label": "outlier / defense / verdict packet - not a fraud determination",
    }


def render_case_md(case: dict[str, Any]) -> str:
    p = case["provider"]
    lines = [
        f"# Case packet: {p['provider_name']} (NPI {p['npi']})",
        "",
        "## Label",
        "",
        _safe(case["label"]),
        "",
        "## Provider identity",
        "",
        f"- NPI: {p['npi']}",
        f"- Name: {p['provider_name']}",
        f"- Specialty: {p['specialty']}",
        f"- State: {p['state']}",
        f"- Entity type: {p['entity_type']}",
        f"- Taxonomy: {p.get('taxonomy') or 'unknown'}",
        f"- Practice address: {p.get('practice_address') or 'unknown'}",
        f"- Staff count: {p['staff_count'] if p['staff_count'] is not None else 'unknown'}",
        f"- Location count: {p['location_count'] if p['location_count'] is not None else 'unknown'}",
        f"- Review count: {p['review_count'] if p['review_count'] is not None else 'unknown'}",
        "",
        "## Payment totals (from stored input rows)",
        "",
        f"- Payment year: {p['payment_year']}",
        f"- Total beneficiaries: {p['total_beneficiaries']}",
        f"- Total services: {p['total_services']}",
        f"- Total submitted charges: {p['total_submitted_charges']}",
        f"- Total government payment: {p['total_payment']}",
        "",
        "## Flags vs peers",
        "",
        "| Rule | Value | Peer baseline | Threshold | Severity |",
        "| --- | --- | --- | --- | --- |",
    ]
    for f in case["flags"]:
        lines.append(
            f"| {f['rule']} | {f['value']} | {f['peer_baseline']} | {f['threshold']} | {f['severity']} |"
        )
    if not case["flags"]:
        lines.append("| (none) | | | | |")

    lines.extend(["", "## Detection score", ""])
    if case.get("score"):
        lines.append(f"- Score: {case['score'].get('score')}")
        lines.append(f"- Flag count: {case['score'].get('flag_count')}")
        lines.append(f"- Severe count: {case['score'].get('severe_count')}")
        lines.append(f"- Detail JSON: `{case['score'].get('detail_json')}`")
    else:
        lines.append("- (no score row)")

    lines.extend(["", "## Finder output", ""])
    finder = case.get("finder") or {}
    lines.append(f"- Status: {finder.get('status')}")
    if finder.get("result"):
        lines.append("```json")
        lines.append(json.dumps(finder["result"], indent=2))
        lines.append("```")
    else:
        lines.append("- No Finder JSON stored. Prompt preserved below for manual use.")
    if finder.get("prompt_text"):
        lines.extend(["", "### Finder prompt (for manual LLM use)", "", "```", finder["prompt_text"], "```"])

    lines.extend(["", "## Defender output", ""])
    defender = case.get("defender") or {}
    lines.append(f"- Status: {defender.get('status')}")
    lines.append(f"- Plausibility: {defender.get('plausibility')}")
    if defender.get("why_failed"):
        lines.append(f"- Why defense failed for SURVIVES: {_safe(defender['why_failed'])}")
    if defender.get("result"):
        lines.append("```json")
        lines.append(json.dumps(defender["result"], indent=2))
        lines.append("```")
    if defender.get("prompt_text"):
        lines.extend(["", "### Defender prompt (for manual LLM use)", "", "```", defender["prompt_text"], "```"])

    lines.extend(["", "## Verdict", ""])
    v = case.get("verdict") or {}
    lines.append(f"- Verdict: {v.get('verdict')}")
    lines.append(f"- Rule inputs: `{v.get('rule_inputs_json')}`")

    lines.extend(["", "## Enrichment", ""])
    lines.append(f"```json\n{json.dumps(p.get('enrichment') or {}, indent=2)}\n```")

    lines.extend(
        [
            "",
            "## Source provenance",
            "",
            f"- Source file: {p.get('source_file')}",
            f"- Payment year: {p.get('payment_year')}",
            f"- Retrieval date: {p.get('retrieval_date')}",
            "",
            "## Payments by HCPCS (stored rows)",
            "",
            "| HCPCS | Description | Beneficiaries | Services | Units | Payment |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    )
    for pay in case.get("payments") or []:
        lines.append(
            f"| {pay.get('hcpcs')} | {pay.get('hcpcs_description')} | {pay.get('beneficiaries')} | "
            f"{pay.get('services')} | {pay.get('units')} | {pay.get('total_payment')} |"
        )

    lines.extend(
        [
            "",
            "## One-page attorney summary",
            "",
            _safe(
                f"Provider {p['provider_name']} (NPI {p['npi']}) in {p['specialty']} / {p['state']} "
                f"is a statistical outlier on public CMS-style payment aggregates for year {p['payment_year']}. "
                f"Detection score={case.get('score', {}).get('score') if case.get('score') else 'n/a'}; "
                f"Defender plausibility={defender.get('plausibility')}; "
                f"verdict={v.get('verdict')}. "
                "All numeric values above are copied from stored ingest and detection rows; "
                "no model-generated quantities are used as evidence."
            ),
            "",
            ATTORNEY_DISCLAIMER,
            "",
        ]
    )
    return "\n".join(lines)


def write_survivor_packets(
    db_path: Path | str,
    cases_dir: Path | str,
) -> dict[str, Any]:
    db_path = Path(db_path)
    cases_dir = Path(cases_dir)
    cases_dir.mkdir(parents=True, exist_ok=True)

    conn = connect(db_path)
    init_db(conn)
    survivors = fetch_all(
        conn,
        "SELECT npi FROM verdicts WHERE verdict = 'SURVIVES' ORDER BY score DESC",
    )
    written: list[str] = []
    for row in survivors:
        npi = row["npi"]
        case = build_case_dict(conn, npi)
        name = case["provider"]["provider_name"]
        folder = cases_dir / f"{npi}_{_lastname(name)}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "case.json").write_text(json.dumps(case, indent=2), encoding="utf-8")
        (folder / "case.md").write_text(render_case_md(case), encoding="utf-8")
        written.append(str(folder))

    summary = {"survivors": len(written), "paths": written}
    log_run(conn, "packet", "Survivor packets written", {"survivors": len(written)})
    conn.close()
    return summary
