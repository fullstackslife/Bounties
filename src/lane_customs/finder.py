"""Customs Finder pass."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from src.common.constants import FINDER_REQUIRED
from src.common.db import fetch_all, fetch_one, log_run
from src.common.llm import LLMClient, read_prompt
from src.lane_customs.dbutil import connect_customs
from src.lane_customs.detect import entities_above_threshold


def _bundle(conn, importer_id: str) -> dict[str, Any]:
    imp = fetch_one(conn, "SELECT * FROM importers WHERE importer_id = ?", (importer_id,))
    score = fetch_one(conn, "SELECT * FROM scores WHERE entity_id = ?", (importer_id,))
    flags = fetch_all(
        conn, "SELECT * FROM flags WHERE entity_id = ? ORDER BY severity DESC", (importer_id,)
    )
    shipments = fetch_all(conn, "SELECT * FROM shipments WHERE importer_id = ?", (importer_id,))
    return {
        "importer": dict(imp) if imp else {},
        "score": dict(score) if score else {},
        "flags": [dict(f) for f in flags],
        "shipments": [dict(s) for s in shipments],
    }


def build_user_prompt(bundle: dict[str, Any]) -> str:
    r = bundle["importer"]
    lines = [
        "Analyze this importer using ONLY the numbers and fields below.",
        "",
        f"Importer ID: {r.get('importer_id')}",
        f"Name: {r.get('importer_name')}",
        f"Consignee display: {r.get('consignee_display')}",
        f"Manufacturer name: {r.get('manufacturer_name') or 'absent'}",
        f"Manufacturer country: {r.get('manufacturer_country') or 'absent'}",
        f"HS code: {r.get('hs_code') or 'absent'}",
        f"Declared value USD: {r.get('declared_value_usd') if r.get('declared_value_usd') is not None else 'absent'}",
        f"Carrier shorthand flag: {r.get('carrier_shorthand_flag')}",
        f"Detection score: {bundle.get('score', {}).get('score')}",
        "",
        "Note: Entered value and duty are not in public manifest data.",
        "",
        "Flags:",
    ]
    for f in bundle["flags"]:
        lines.append(
            f"- {f.get('rule')}: value={f.get('value')}, peer_baseline={f.get('peer_baseline')}, "
            f"threshold={f.get('threshold')}, severity={f.get('severity')}, detail={f.get('detail_json')}"
        )
    lines.append("")
    lines.append("Shipments:")
    for s in bundle["shipments"][:40]:
        lines.append(
            f"- {s.get('bill_of_lading')}: shipper={s.get('shipper')}, consignee={s.get('consignee')}, "
            f"desc={s.get('cargo_description')}, weight_kg={s.get('weight_kg')}, qty={s.get('quantity')}, "
            f"unit={s.get('unit')}, export_country={s.get('export_country')}, "
            f"pol={s.get('port_of_lading')}, pod={s.get('port_of_discharge')}, "
            f"mfr_country={s.get('manufacturer_country')}"
        )
    lines.append("")
    lines.append("Return ONLY the JSON object specified in the system prompt.")
    return "\n".join(lines)


def _rules_only(bundle: dict[str, Any]) -> dict[str, Any]:
    flags = bundle["flags"]
    strongest = [
        f"{f.get('rule')} value={f.get('value')} vs threshold={f.get('threshold')} "
        f"(severity={f.get('severity')})"
        for f in flags
    ]
    return {
        "summary": (
            f"Detection score {bundle.get('score', {}).get('score')}. "
            f"{len(flags)} deterministic flag(s) from manifest and AD/CVD reference rows. "
            "Entered value and duty are not in public data."
        ),
        "strongest_flags": strongest[:10],
        "benign_hypotheses": [
            "Manufacturer enrichment may show genuine third-country production.",
            "Description variance may be carrier shorthand on the bill of lading.",
            "Routing through a hub port can be ordinary logistics, not concealment.",
            "Weight-per-unit peers may mix packaging units or product grades.",
        ],
        "what_to_check_next": [
            "Confirm manufacturer country against export country for AD/CVD-covered goods.",
            "Compare bill-of-lading description language to commercial invoice wording.",
            "Verify unit of measure and packaging before treating weight outliers as material.",
        ],
        "_mode": "rules_only",
    }


def run_finder(
    db_path: Path | str,
    prompts_dir: Path | str,
    threshold: float = 60.0,
    no_llm: bool = False,
    llm: Optional[LLMClient] = None,
) -> dict[str, Any]:
    prompts_dir = Path(prompts_dir)
    system_prompt = read_prompt(prompts_dir / "finder_customs.md")
    client = llm or LLMClient()
    use_llm = client.enabled and not no_llm
    conn = connect_customs(db_path)
    conn.execute("DELETE FROM finder_results")
    conn.commit()
    targets = entities_above_threshold(db_path, threshold=threshold)
    ok = failed = rules_only = 0
    for importer_id in targets:
        bundle = _bundle(conn, importer_id)
        user_prompt = build_user_prompt(bundle)
        full = system_prompt + "\n\n---\n\n" + user_prompt
        if use_llm:
            parsed, raw, status = client.complete_json(system_prompt, user_prompt, FINDER_REQUIRED)
            if status == "ok" and parsed:
                conn.execute(
                    "INSERT OR REPLACE INTO finder_results (entity_id, status, result_json, raw_text, prompt_text) VALUES (?,?,?,?,?)",
                    (importer_id, "ok", json.dumps(parsed), raw, full),
                )
                ok += 1
            else:
                conn.execute(
                    "INSERT OR REPLACE INTO finder_results (entity_id, status, result_json, raw_text, prompt_text) VALUES (?,?,?,?,?)",
                    (importer_id, "failed", None, raw, full),
                )
                failed += 1
        else:
            parsed = _rules_only(bundle)
            conn.execute(
                "INSERT OR REPLACE INTO finder_results (entity_id, status, result_json, raw_text, prompt_text) VALUES (?,?,?,?,?)",
                (importer_id, "rules_only", json.dumps(parsed), None, full),
            )
            rules_only += 1
    conn.commit()
    summary = {"targets": len(targets), "ok": ok, "failed": failed, "rules_only": rules_only, "llm_mode": use_llm}
    log_run(conn, "finder", "Customs finder complete", summary)
    conn.close()
    return summary
