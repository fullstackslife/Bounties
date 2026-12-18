"""Procurement Finder pass."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from src.common.constants import FINDER_REQUIRED
from src.common.db import fetch_all, fetch_one, log_run
from src.common.llm import LLMClient, read_prompt
from src.lane_procurement.dbutil import connect_procurement
from src.lane_procurement.detect import entities_above_threshold


def _bundle(conn, uei: str) -> dict[str, Any]:
    rec = fetch_one(conn, "SELECT * FROM recipients WHERE uei = ?", (uei,))
    score = fetch_one(conn, "SELECT * FROM scores WHERE entity_id = ?", (uei,))
    flags = fetch_all(
        conn, "SELECT * FROM flags WHERE entity_id = ? ORDER BY severity DESC", (uei,)
    )
    awards = fetch_all(conn, "SELECT * FROM awards WHERE uei = ?", (uei,))
    return {
        "recipient": dict(rec) if rec else {},
        "score": dict(score) if score else {},
        "flags": [dict(f) for f in flags],
        "awards": [dict(a) for a in awards],
    }


def build_user_prompt(bundle: dict[str, Any]) -> str:
    r = bundle["recipient"]
    lines = [
        "Analyze this federal award recipient using ONLY the numbers below.",
        "",
        f"UEI: {r.get('uei')}",
        f"Name: {r.get('recipient_name')}",
        f"Parent company: {r.get('parent_company') or 'unknown'}",
        f"NAICS: {r.get('naics_code')}",
        f"HQ state: {r.get('hq_state')}",
        f"Reported revenue USD: {r.get('reported_revenue_usd')}",
        f"Reported employees: {r.get('reported_employees')}",
        f"HUBZone flag: {r.get('hubzone_flag')}",
        f"SDVOSB flag: {r.get('service_disabled_veteran_flag')}",
        f"Excluded flag: {r.get('excluded_flag')}",
        f"Registration lapsed flag: {r.get('registration_lapsed_flag')}",
        f"Mentor-protege flag: {r.get('mentor_protege_flag')}",
        f"Joint venture flag: {r.get('joint_venture_flag')}",
        f"Size averaging ok flag: {r.get('size_averaging_ok_flag')}",
        f"Detection score: {bundle.get('score', {}).get('score')}",
        "",
        "Flags:",
    ]
    for f in bundle["flags"]:
        lines.append(
            f"- {f.get('rule')}: value={f.get('value')}, peer_baseline={f.get('peer_baseline')}, "
            f"threshold={f.get('threshold')}, severity={f.get('severity')}, detail={f.get('detail_json')}"
        )
    lines.append("")
    lines.append("Awards:")
    for a in bundle["awards"]:
        lines.append(
            f"- {a.get('award_id')}: agency={a.get('agency')}, amount={a.get('award_amount_usd')}, "
            f"set_aside={a.get('set_aside_type')}, sub_share_pct={a.get('subcontractor_share_pct')}, "
            f"origin={a.get('product_origin_country')}, buy_american={a.get('buy_american_certified')}"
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
            f"{len(flags)} deterministic flag(s) from award and size-standard rows."
        ),
        "strongest_flags": strongest[:10],
        "benign_hypotheses": [
            "Size may be measured over an allowed averaging period.",
            "A legitimate joint venture or mentor-protege agreement may apply.",
            "An approved waiver or domestic end product with foreign components may apply.",
            "SAM registration or enrichment data may lag the award date.",
        ],
        "what_to_check_next": [
            "Confirm size-standard basis and averaging window for the award NAICS.",
            "Verify set-aside certifications and affiliation with any named parent.",
            "Review subcontracting plan and limitations-on-subcontracting evidence.",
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
    system_prompt = read_prompt(prompts_dir / "finder_procurement.md")
    client = llm or LLMClient()
    use_llm = client.enabled and not no_llm
    conn = connect_procurement(db_path)
    conn.execute("DELETE FROM finder_results")
    conn.commit()
    targets = entities_above_threshold(db_path, threshold=threshold)
    ok = failed = rules_only = 0
    for uei in targets:
        bundle = _bundle(conn, uei)
        user_prompt = build_user_prompt(bundle)
        full = system_prompt + "\n\n---\n\n" + user_prompt
        if use_llm:
            parsed, raw, status = client.complete_json(system_prompt, user_prompt, FINDER_REQUIRED)
            if status == "ok" and parsed:
                conn.execute(
                    "INSERT OR REPLACE INTO finder_results (entity_id, status, result_json, raw_text, prompt_text) VALUES (?,?,?,?,?)",
                    (uei, "ok", json.dumps(parsed), raw, full),
                )
                ok += 1
            else:
                conn.execute(
                    "INSERT OR REPLACE INTO finder_results (entity_id, status, result_json, raw_text, prompt_text) VALUES (?,?,?,?,?)",
                    (uei, "failed", None, raw, full),
                )
                failed += 1
        else:
            parsed = _rules_only(bundle)
            conn.execute(
                "INSERT OR REPLACE INTO finder_results (entity_id, status, result_json, raw_text, prompt_text) VALUES (?,?,?,?,?)",
                (uei, "rules_only", json.dumps(parsed), None, full),
            )
            rules_only += 1
    conn.commit()
    summary = {"targets": len(targets), "ok": ok, "failed": failed, "rules_only": rules_only, "llm_mode": use_llm}
    log_run(conn, "finder", "Procurement finder complete", summary)
    conn.close()
    return summary
