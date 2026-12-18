"""Customs Defender pass - fresh context, no Finder output."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from src.common.constants import DEFENDER_REQUIRED
from src.common.db import fetch_all, fetch_one, log_run
from src.common.llm import LLMClient, read_prompt
from src.lane_customs.dbutil import connect_customs
from src.lane_customs.detect import entities_above_threshold


def _raw_bundle(conn, importer_id: str) -> dict[str, Any]:
    imp = fetch_one(conn, "SELECT * FROM importers WHERE importer_id = ?", (importer_id,))
    shipments = fetch_all(conn, "SELECT * FROM shipments WHERE importer_id = ?", (importer_id,))
    flags = fetch_all(
        conn,
        "SELECT rule, value, peer_baseline, threshold, severity, detail_json FROM flags WHERE entity_id = ?",
        (importer_id,),
    )
    score = fetch_one(
        conn, "SELECT score, severe_count, detail_json FROM scores WHERE entity_id = ?", (importer_id,)
    )
    return {
        "importer": dict(imp) if imp else {},
        "shipments": [dict(s) for s in shipments],
        "flag_numbers": [dict(f) for f in flags],
        "score_numbers": dict(score) if score else {},
    }


def build_user_prompt(bundle: dict[str, Any]) -> str:
    r = bundle["importer"]
    lines = [
        "Defend this importer using ONLY the facts below. Do not assume missing facts.",
        "",
        f"Importer ID: {r.get('importer_id')}",
        f"Name: {r.get('importer_name')}",
        f"Consignee display: {r.get('consignee_display')}",
        f"Manufacturer name: {r.get('manufacturer_name') if r.get('manufacturer_name') else 'unknown'}",
        f"Manufacturer country: {r.get('manufacturer_country') if r.get('manufacturer_country') else 'unknown'}",
        f"HS code: {r.get('hs_code') if r.get('hs_code') else 'unknown'}",
        f"Declared value USD: {r.get('declared_value_usd') if r.get('declared_value_usd') is not None else 'unknown'}",
        f"Carrier shorthand flag: {r.get('carrier_shorthand_flag') if r.get('carrier_shorthand_flag') is not None else 'unknown'}",
        "",
        "Note: Entered value and duty are not in public manifest data.",
        "",
        "Observed rule metrics (numbers only):",
    ]
    for f in bundle["flag_numbers"]:
        lines.append(
            f"- {f.get('rule')}: value={f.get('value')}, peer_baseline={f.get('peer_baseline')}, "
            f"threshold={f.get('threshold')}, severity={f.get('severity')}, detail={f.get('detail_json')}"
        )
    lines.append("")
    lines.append("Shipments:")
    for s in bundle["shipments"][:40]:
        lines.append(
            f"- {s.get('bill_of_lading')}: shipper={s.get('shipper')}, desc={s.get('cargo_description')}, "
            f"weight_kg={s.get('weight_kg')}, qty={s.get('quantity')}, export_country={s.get('export_country')}, "
            f"mfr_country={s.get('manufacturer_country')}, carrier_shorthand_flag={s.get('carrier_shorthand_flag')}"
        )
    lines.append("")
    lines.append("Return ONLY the JSON object specified in the system prompt.")
    return "\n".join(lines)


def _rules_only(bundle: dict[str, Any]) -> dict[str, Any]:
    r = bundle["importer"]
    flags = bundle["flag_numbers"]
    shipments = bundle["shipments"]
    supporting: list[str] = []
    missing: list[str] = []
    plausibility = 25.0

    mfr_country = (r.get("manufacturer_country") or "").strip().upper()
    mfr_name = (r.get("manufacturer_name") or "").strip()
    if not mfr_country:
        for s in shipments:
            if (s.get("manufacturer_country") or "").strip():
                mfr_country = str(s["manufacturer_country"]).strip().upper()
                break
    if not mfr_name:
        for s in shipments:
            if (s.get("manufacturer_name") or "").strip():
                mfr_name = str(s["manufacturer_name"]).strip()
                break

    shorthand = int(r.get("carrier_shorthand_flag") or 0) == 1
    if not shorthand:
        shorthand = any(int(s.get("carrier_shorthand_flag") or 0) == 1 for s in shipments)

    export_countries = {
        str(s.get("export_country") or "").strip().upper()
        for s in shipments
        if s.get("export_country")
    }

    explanation = "Insufficient supplied facts for a strong innocent explanation."

    # Genuine third-country manufacturing supported by enrichment.
    if mfr_country and mfr_country in export_countries:
        supporting.append(
            f"manufacturer_country={mfr_country} matches export_country on supplied shipments."
        )
        if mfr_name:
            supporting.append(f"manufacturer_name={mfr_name} supplied in enrichment.")
        plausibility = max(plausibility, 82.0)
        explanation = (
            f"Supplied manufacturer enrichment places production in {mfr_country}, "
            "consistent with export_country on the manifests and supporting genuine "
            "third-country manufacturing rather than origin concealment."
        )
    elif mfr_country:
        supporting.append(f"manufacturer_country={mfr_country} present in enrichment.")
        plausibility = max(plausibility, 72.0)
        explanation = (
            f"Supplied manufacturer_country={mfr_country} supports a genuine manufacturing "
            "footprint outside the AD/CVD order country."
        )

    if shorthand:
        supporting.append("carrier_shorthand_flag=1 indicates description variance is carrier shorthand.")
        plausibility = max(plausibility, 80.0)
        explanation = (
            "Supplied carrier_shorthand_flag supports reading vague or shifting cargo "
            "descriptions as ordinary carrier shorthand on the bill of lading, not a "
            "material description mismatch."
        )

    origin_severe = any(
        f.get("rule") == "origin_laundering" and f.get("severity") == "severe" for f in flags
    )
    desc_severe = any(
        f.get("rule") == "description_mismatch" and f.get("severity") == "severe" for f in flags
    )
    weight_severe = any(
        f.get("rule") == "weight_per_unit_outlier" and f.get("severity") == "severe" for f in flags
    )

    if origin_severe and not mfr_country:
        plausibility = min(plausibility, 18.0)
        missing.append("No manufacturer_name / manufacturer_country enrichment for third-country AD/CVD cargo.")
        explanation = (
            "AD/CVD-covered goods arrive from a third country while the same shipper also "
            "ships matching descriptions from the order country, and no manufacturer "
            "enrichment was supplied."
        )
    if desc_severe and not shorthand:
        plausibility = min(plausibility, 20.0)
        missing.append("No carrier_shorthand_flag or invoice text to explain shifting descriptions vs weight/qty.")
        if not mfr_country:
            explanation = (
                "Shifting or vague descriptions for the same shipper and consignee are "
                "inconsistent with weight/quantity, and no carrier-shorthand fact was supplied."
            )
    if weight_severe and not shorthand and not mfr_country:
        plausibility = min(plausibility, 16.0)
        missing.append("No packaging-unit or grade facts to explain extreme weight-per-unit outlier.")
        explanation = (
            "Weight per unit sits below the 1st percentile and under half the peer median "
            "for the description cluster, with no innocent packaging facts supplied."
        )

    if not mfr_country:
        missing.append("manufacturer_country is unknown")
    if r.get("declared_value_usd") is None:
        missing.append("declared_value_usd is absent (optional enrichment; entered value/duty not public)")

    return {
        "best_innocent_explanation": explanation,
        "supporting_facts": supporting,
        "missing_facts": missing,
        "plausibility": max(0.0, min(100.0, float(plausibility))),
        "could_group_billing_explain_it": bool(mfr_country),
        "could_supervising_explain_it": shorthand,
        "_mode": "rules_only",
    }


def run_defender(
    db_path: Path | str,
    prompts_dir: Path | str,
    threshold: float = 60.0,
    no_llm: bool = False,
    llm: Optional[LLMClient] = None,
) -> dict[str, Any]:
    prompts_dir = Path(prompts_dir)
    system_prompt = read_prompt(prompts_dir / "defender_customs.md")
    client = llm or LLMClient()
    use_llm = client.enabled and not no_llm
    conn = connect_customs(db_path)
    conn.execute("DELETE FROM defender_results")
    conn.commit()
    targets = entities_above_threshold(db_path, threshold=threshold)
    ok = failed = rules_only = 0
    for importer_id in targets:
        bundle = _raw_bundle(conn, importer_id)
        user_prompt = build_user_prompt(bundle)
        full = system_prompt + "\n\n---\n\n" + user_prompt
        if use_llm:
            parsed, raw, status = client.complete_json(system_prompt, user_prompt, DEFENDER_REQUIRED)
            if status == "ok" and parsed:
                conn.execute(
                    "INSERT OR REPLACE INTO defender_results (entity_id, status, result_json, raw_text, prompt_text, plausibility) VALUES (?,?,?,?,?,?)",
                    (importer_id, "ok", json.dumps(parsed), raw, full, float(parsed.get("plausibility") or 0)),
                )
                ok += 1
            else:
                parsed = _rules_only(bundle)
                conn.execute(
                    "INSERT OR REPLACE INTO defender_results (entity_id, status, result_json, raw_text, prompt_text, plausibility) VALUES (?,?,?,?,?,?)",
                    (importer_id, "failed_fallback_rules", json.dumps(parsed), raw, full, float(parsed["plausibility"])),
                )
                failed += 1
        else:
            parsed = _rules_only(bundle)
            conn.execute(
                "INSERT OR REPLACE INTO defender_results (entity_id, status, result_json, raw_text, prompt_text, plausibility) VALUES (?,?,?,?,?,?)",
                (importer_id, "rules_only", json.dumps(parsed), None, full, float(parsed["plausibility"])),
            )
            rules_only += 1
    conn.commit()
    summary = {"targets": len(targets), "ok": ok, "failed": failed, "rules_only": rules_only, "llm_mode": use_llm}
    log_run(conn, "defender", "Customs defender complete", summary)
    conn.close()
    return summary
