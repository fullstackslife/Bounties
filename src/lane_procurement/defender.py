"""Procurement Defender pass - fresh context, no Finder output."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from src.common.constants import DEFENDER_REQUIRED
from src.common.db import fetch_all, fetch_one, log_run
from src.common.llm import LLMClient, read_prompt
from src.lane_procurement.dbutil import connect_procurement
from src.lane_procurement.detect import entities_above_threshold


def _raw_bundle(conn, uei: str) -> dict[str, Any]:
    rec = fetch_one(conn, "SELECT * FROM recipients WHERE uei = ?", (uei,))
    awards = fetch_all(conn, "SELECT * FROM awards WHERE uei = ?", (uei,))
    flags = fetch_all(
        conn,
        "SELECT rule, value, peer_baseline, threshold, severity, detail_json FROM flags WHERE entity_id = ?",
        (uei,),
    )
    score = fetch_one(
        conn, "SELECT score, severe_count, detail_json FROM scores WHERE entity_id = ?", (uei,)
    )
    return {
        "recipient": dict(rec) if rec else {},
        "awards": [dict(a) for a in awards],
        "flag_numbers": [dict(f) for f in flags],
        "score_numbers": dict(score) if score else {},
    }


def build_user_prompt(bundle: dict[str, Any]) -> str:
    r = bundle["recipient"]
    lines = [
        "Defend this award recipient using ONLY the facts below. Do not assume missing facts.",
        "",
        f"UEI: {r.get('uei')}",
        f"Name: {r.get('recipient_name')}",
        f"Parent company: {r.get('parent_company') or 'unknown'}",
        f"NAICS: {r.get('naics_code')}",
        f"Reported revenue USD: {r.get('reported_revenue_usd') if r.get('reported_revenue_usd') is not None else 'unknown'}",
        f"Reported employees: {r.get('reported_employees') if r.get('reported_employees') is not None else 'unknown'}",
        f"HUBZone flag: {r.get('hubzone_flag') if r.get('hubzone_flag') is not None else 'unknown'}",
        f"SDVOSB flag: {r.get('service_disabled_veteran_flag') if r.get('service_disabled_veteran_flag') is not None else 'unknown'}",
        f"Excluded flag: {r.get('excluded_flag')}",
        f"Registration lapsed: {r.get('registration_lapsed_flag')}",
        f"Mentor-protege flag: {r.get('mentor_protege_flag')}",
        f"Joint venture flag: {r.get('joint_venture_flag')}",
        f"Size averaging ok flag: {r.get('size_averaging_ok_flag')}",
        "",
        "Observed rule metrics (numbers only):",
    ]
    for f in bundle["flag_numbers"]:
        lines.append(
            f"- {f.get('rule')}: value={f.get('value')}, peer_baseline={f.get('peer_baseline')}, "
            f"threshold={f.get('threshold')}, severity={f.get('severity')}, detail={f.get('detail_json')}"
        )
    lines.append("")
    lines.append("Awards:")
    for a in bundle["awards"]:
        lines.append(
            f"- {a.get('award_id')}: amount={a.get('award_amount_usd')}, set_aside={a.get('set_aside_type')}, "
            f"sub_share_pct={a.get('subcontractor_share_pct')}, origin={a.get('product_origin_country')}, "
            f"buy_american={a.get('buy_american_certified')}"
        )
    lines.append("")
    lines.append("Return ONLY the JSON object specified in the system prompt.")
    return "\n".join(lines)


def _rules_only(bundle: dict[str, Any]) -> dict[str, Any]:
    r = bundle["recipient"]
    flags = bundle["flag_numbers"]
    supporting: list[str] = []
    missing: list[str] = []
    plausibility = 25.0
    jv = int(r.get("joint_venture_flag") or 0) == 1
    mp = int(r.get("mentor_protege_flag") or 0) == 1
    avg_ok = int(r.get("size_averaging_ok_flag") or 0) == 1
    excluded = int(r.get("excluded_flag") or 0) == 1 or int(r.get("registration_lapsed_flag") or 0) == 1

    explanation = "Insufficient supplied facts for a strong innocent explanation."

    if avg_ok:
        supporting.append("size_averaging_ok_flag=1 indicates averaging-period compliance was supplied.")
        plausibility = max(plausibility, 80.0)
        explanation = (
            "Supplied size_averaging_ok_flag supports measuring size over an allowed averaging period, "
            "which can keep the firm within the standard despite a single-year revenue snapshot."
        )
    if jv or mp:
        supporting.append(
            f"joint_venture_flag={r.get('joint_venture_flag')}, mentor_protege_flag={r.get('mentor_protege_flag')}"
        )
        plausibility = max(plausibility, 82.0)
        explanation = (
            "Supplied joint venture / mentor-protege flags support a legitimate teaming structure "
            "that can explain set-aside participation and subcontracting patterns."
        )

    size_severe = any(
        f.get("rule") == "size_misrepresentation" and f.get("severity") == "severe" for f in flags
    )
    pass_severe = any(f.get("rule") == "pass_through" and f.get("severity") == "severe" for f in flags)
    buy_severe = any(
        f.get("rule") == "buy_american_origin" and f.get("severity") == "severe" for f in flags
    )

    if size_severe and not avg_ok and not jv:
        plausibility = min(plausibility, 20.0)
        missing.append("No averaging-period or JV facts supplied to explain size over 2x standard.")
        explanation = "No supplied facts explain reported size exceeding 2x the NAICS standard on a small-business set-aside."
    if pass_severe and not mp and not jv:
        plausibility = min(plausibility, 22.0)
        missing.append("No mentor-protege or JV facts supplied to explain subcontractor share over 75%.")
    if buy_severe:
        plausibility = min(plausibility, 18.0)
        missing.append("No waiver or domestic-end-product facts supplied for foreign origin with Buy American certification.")
        explanation = "Buy American certified true with non-US product_origin_country and no waiver facts supplied."
    if excluded:
        plausibility = min(plausibility, 15.0)
        supporting.append("excluded_flag or registration_lapsed_flag is set in supplied enrichment.")
        explanation = "Supplied exclusion / lapsed registration flags leave little innocent explanation without contrary SAM evidence."

    if r.get("reported_revenue_usd") is None:
        missing.append("reported_revenue_usd is unknown")
    if r.get("reported_employees") is None:
        missing.append("reported_employees is unknown")

    return {
        "best_innocent_explanation": explanation,
        "supporting_facts": supporting,
        "missing_facts": missing,
        "plausibility": max(0.0, min(100.0, float(plausibility))),
        "could_group_billing_explain_it": jv,
        "could_supervising_explain_it": mp,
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
    system_prompt = read_prompt(prompts_dir / "defender_procurement.md")
    client = llm or LLMClient()
    use_llm = client.enabled and not no_llm
    conn = connect_procurement(db_path)
    conn.execute("DELETE FROM defender_results")
    conn.commit()
    targets = entities_above_threshold(db_path, threshold=threshold)
    ok = failed = rules_only = 0
    for uei in targets:
        bundle = _raw_bundle(conn, uei)
        user_prompt = build_user_prompt(bundle)
        full = system_prompt + "\n\n---\n\n" + user_prompt
        if use_llm:
            parsed, raw, status = client.complete_json(system_prompt, user_prompt, DEFENDER_REQUIRED)
            if status == "ok" and parsed:
                conn.execute(
                    "INSERT OR REPLACE INTO defender_results (entity_id, status, result_json, raw_text, prompt_text, plausibility) VALUES (?,?,?,?,?,?)",
                    (uei, "ok", json.dumps(parsed), raw, full, float(parsed.get("plausibility") or 0)),
                )
                ok += 1
            else:
                parsed = _rules_only(bundle)
                conn.execute(
                    "INSERT OR REPLACE INTO defender_results (entity_id, status, result_json, raw_text, prompt_text, plausibility) VALUES (?,?,?,?,?,?)",
                    (uei, "failed_fallback_rules", json.dumps(parsed), raw, full, float(parsed["plausibility"])),
                )
                failed += 1
        else:
            parsed = _rules_only(bundle)
            conn.execute(
                "INSERT OR REPLACE INTO defender_results (entity_id, status, result_json, raw_text, prompt_text, plausibility) VALUES (?,?,?,?,?,?)",
                (uei, "rules_only", json.dumps(parsed), None, full, float(parsed["plausibility"])),
            )
            rules_only += 1
    conn.commit()
    summary = {"targets": len(targets), "ok": ok, "failed": failed, "rules_only": rules_only, "llm_mode": use_llm}
    log_run(conn, "defender", "Procurement defender complete", summary)
    conn.close()
    return summary
