"""Defender LLM pass: separate context, raw numbers + enrichment only."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from src.common.db import connect, fetch_all, fetch_one, init_db, log_run
from src.common.llm import LLMClient, read_prompt
from src.lane_medicaid.detect import providers_above_threshold

DEFENDER_REQUIRED = [
    "best_innocent_explanation",
    "supporting_facts",
    "missing_facts",
    "plausibility",
    "could_group_billing_explain_it",
    "could_supervising_explain_it",
]


def _raw_bundle(conn, npi: str) -> dict[str, Any]:
    """Raw numbers + enrichment ONLY. No Finder summary, no score narrative."""
    prov = fetch_one(conn, "SELECT * FROM providers WHERE npi = ?", (npi,))
    payments = fetch_all(conn, "SELECT * FROM payments_by_hcpcs WHERE npi = ?", (npi,))
    # Include stored flag NUMBERS (values/baselines) as raw observables, not Finder prose.
    flags = fetch_all(conn, "SELECT rule, value, peer_baseline, threshold, severity, detail_json FROM flags WHERE npi = ?", (npi,))
    score = fetch_one(conn, "SELECT score, severe_count, detail_json FROM scores WHERE npi = ?", (npi,))
    return {
        "provider": dict(prov) if prov else {},
        "payments": [dict(p) for p in payments],
        "flag_numbers": [dict(f) for f in flags],
        "score_numbers": dict(score) if score else {},
    }


def build_defender_user_prompt(bundle: dict[str, Any]) -> str:
    prov = bundle["provider"]
    lines = [
        "Defend this provider using ONLY the facts below. Do not assume missing facts.",
        "",
        f"NPI: {prov.get('npi')}",
        f"Name: {prov.get('provider_name')}",
        f"Specialty: {prov.get('specialty')}",
        f"State: {prov.get('state')}",
        f"Entity type: {prov.get('entity_type')}",
        f"Taxonomy: {prov.get('taxonomy') or 'unknown'}",
        f"Practice address: {prov.get('practice_address') or 'unknown'}",
        f"Staff count: {prov.get('staff_count') if prov.get('staff_count') is not None else 'unknown'}",
        f"Location count: {prov.get('location_count') if prov.get('location_count') is not None else 'unknown'}",
        f"Review count: {prov.get('review_count') if prov.get('review_count') is not None else 'unknown'}",
        f"Payment year: {prov.get('payment_year')}",
        f"Total beneficiaries: {prov.get('total_beneficiaries')}",
        f"Total services: {prov.get('total_services')}",
        f"Total submitted charges: {prov.get('total_submitted_charges')}",
        f"Total government payment: {prov.get('total_payment')}",
        f"Source file: {prov.get('source_file')}",
        f"Retrieval date: {prov.get('retrieval_date')}",
        "",
        "Observed rule metrics (numbers only, not conclusions):",
    ]
    for f in bundle["flag_numbers"]:
        lines.append(
            f"- {f.get('rule')}: value={f.get('value')}, peer_baseline={f.get('peer_baseline')}, "
            f"threshold={f.get('threshold')}, severity={f.get('severity')}, detail={f.get('detail_json')}"
        )
    if bundle.get("score_numbers"):
        lines.append(f"Stored detection score number: {bundle['score_numbers'].get('score')}")
        lines.append(f"Stored score detail JSON: {bundle['score_numbers'].get('detail_json')}")
    lines.append("")
    lines.append("Payments by HCPCS:")
    for p in bundle["payments"]:
        lines.append(
            f"- {p.get('hcpcs')} ({p.get('hcpcs_description')}): "
            f"benes={p.get('beneficiaries')}, services={p.get('services')}, "
            f"units={p.get('units')}, submitted={p.get('submitted_charges')}, "
            f"payment={p.get('total_payment')}"
        )
    lines.append("")
    lines.append("Return ONLY the JSON object specified in the system prompt.")
    return "\n".join(lines)


def _rules_only_defender(bundle: dict[str, Any]) -> dict[str, Any]:
    """
    Heuristic defender when no LLM is set.
    Uses only supplied enrichment + raw numbers to rate plausibility.
    """
    prov = bundle["provider"]
    flags = bundle["flag_numbers"]
    score_detail = {}
    if bundle.get("score_numbers", {}).get("detail_json"):
        try:
            score_detail = json.loads(bundle["score_numbers"]["detail_json"])
        except json.JSONDecodeError:
            score_detail = {}
    hours = float(score_detail.get("hours_per_day") or 0)
    entity = (prov.get("entity_type") or "unknown").lower()
    staff = prov.get("staff_count")
    locations = prov.get("location_count")
    specialty = (prov.get("specialty") or "").lower()

    supporting: list[str] = []
    missing: list[str] = []
    group_ok = False
    supervising_ok = False
    plausibility = 25.0
    explanation = "Insufficient public facts to build a strong innocent explanation."

    if staff is None:
        missing.append("staff_count is unknown")
    if locations is None:
        missing.append("location_count is unknown")
    if prov.get("review_count") is None:
        missing.append("review_count is unknown")

    # Organization / group entity strongly supports group billing.
    if entity in {"organization", "group", "org"}:
        group_ok = True
        supporting.append(f"Entity type is {entity}, consistent with group billing under one NPI.")
        plausibility = max(plausibility, 80.0)
        explanation = (
            "Organization/group NPI can legitimately aggregate many clinicians' services, "
            "which explains high hours and volume metrics without individual impossibility."
        )

    if staff is not None and float(staff) >= 5:
        supervising_ok = True
        group_ok = True
        supporting.append(f"Staff count supplied as {staff}, consistent with multi-clinician billing.")
        plausibility = max(plausibility, 75.0)
        explanation = (
            f"Reported staff_count={staff} supports group or supervised billing under one NPI."
        )

    if locations is not None and float(locations) >= 2:
        supporting.append(f"Location count supplied as {locations}.")
        plausibility = max(plausibility, plausibility + 10)
        if plausibility < 70 and float(locations) >= 3:
            plausibility = max(plausibility, 72.0)
            explanation = (
                f"Multiple locations (location_count={locations}) can explain elevated volume "
                "versus single-site peers."
            )

    # High-volume but physically plausible individual clinic.
    high_volume_specs = {
        "internal medicine",
        "family practice",
        "family medicine",
        "nurse practitioner",
        "optometry",
        "chiropractic",
        "diagnostic radiology",
        "clinical laboratory",
        "pathology",
        "physical therapy",
        "cardiology",
    }
    severe_hours = any(
        f.get("rule") == "implied_hours_day" and f.get("severity") == "severe" for f in flags
    )
    if (
        entity == "individual"
        and hours > 0
        and hours <= 14
        and not severe_hours
        and any(s in specialty for s in high_volume_specs)
    ):
        supporting.append(
            f"Implied hours/day={round(hours, 2)} is elevated but within a long clinic day."
        )
        plausibility = max(plausibility, 78.0)
        explanation = (
            "High-volume specialty clinic pattern: elevated payment/volume versus peers, "
            f"but implied hours/day ({round(hours, 2)}) remains physically plausible for an individual."
        )

    # Impossible hours for an individual with no group/staff facts -> low plausibility.
    if severe_hours and entity == "individual" and not group_ok and (staff is None or float(staff) < 2):
        supporting.append(
            f"Implied hours/day={round(hours, 2)} exceeds a physical day for a solo individual."
        )
        missing.append("No staff_count or group entity fact to explain multi-clinician volume.")
        plausibility = min(plausibility, 20.0)
        explanation = (
            "No supplied facts (group entity, staff count, multi-location proof) explain "
            f"implied hours/day of {round(hours, 2)} for an individual NPI."
        )

    # Extreme units-per-bene with no enrichment.
    units_severe = any(
        f.get("rule") == "units_per_bene" and f.get("severity") == "severe" for f in flags
    )
    if units_severe and not group_ok and entity == "individual":
        plausibility = min(plausibility, 25.0)
        missing.append("No coding-audit or documentation facts supplied to explain extreme units/beneficiary.")

    # Extreme peer payment outlier, individual, no enrichment.
    pay_severe = any(
        f.get("rule") == "total_payment_peer" and f.get("severity") == "severe" for f in flags
    )
    if pay_severe and entity == "individual" and not group_ok and hours > 20:
        plausibility = min(plausibility, 22.0)

    if entity == "unknown":
        missing.append("entity_type is unknown")

    plausibility = max(0.0, min(100.0, float(plausibility)))
    return {
        "best_innocent_explanation": explanation,
        "supporting_facts": supporting,
        "missing_facts": missing,
        "plausibility": plausibility,
        "could_group_billing_explain_it": group_ok,
        "could_supervising_explain_it": supervising_ok,
        "_mode": "rules_only",
    }


def run_defender(
    db_path: Path | str,
    prompts_dir: Path | str,
    threshold: float = 60.0,
    no_llm: bool = False,
    llm: Optional[LLMClient] = None,
) -> dict[str, Any]:
    db_path = Path(db_path)
    prompts_dir = Path(prompts_dir)
    system_prompt = read_prompt(prompts_dir / "defender.md")
    client = llm or LLMClient()
    use_llm = client.enabled and not no_llm

    conn = connect(db_path)
    init_db(conn)
    conn.execute("DELETE FROM defender_results")
    conn.commit()

    targets = providers_above_threshold(db_path, threshold=threshold)
    ok = 0
    failed = 0
    rules_only = 0

    for npi in targets:
        bundle = _raw_bundle(conn, npi)
        user_prompt = build_defender_user_prompt(bundle)
        full_prompt = system_prompt + "\n\n---\n\n" + user_prompt

        if use_llm:
            parsed, raw, status = client.complete_json(
                system_prompt, user_prompt, DEFENDER_REQUIRED
            )
            if status == "ok" and parsed is not None:
                plaus = float(parsed.get("plausibility") or 0)
                conn.execute(
                    """
                    INSERT OR REPLACE INTO defender_results
                        (npi, status, result_json, raw_text, prompt_text, plausibility)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (npi, "ok", json.dumps(parsed), raw, full_prompt, plaus),
                )
                ok += 1
            else:
                # Fall back to rules-only heuristic so pipeline can still verdict.
                parsed = _rules_only_defender(bundle)
                conn.execute(
                    """
                    INSERT OR REPLACE INTO defender_results
                        (npi, status, result_json, raw_text, prompt_text, plausibility)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        npi,
                        "failed_fallback_rules",
                        json.dumps(parsed),
                        raw,
                        full_prompt,
                        float(parsed["plausibility"]),
                    ),
                )
                failed += 1
        else:
            parsed = _rules_only_defender(bundle)
            conn.execute(
                """
                INSERT OR REPLACE INTO defender_results
                    (npi, status, result_json, raw_text, prompt_text, plausibility)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    npi,
                    "rules_only",
                    json.dumps(parsed),
                    None,
                    full_prompt,
                    float(parsed["plausibility"]),
                ),
            )
            rules_only += 1

    conn.commit()
    summary = {
        "targets": len(targets),
        "ok": ok,
        "failed": failed,
        "rules_only": rules_only,
        "llm_mode": use_llm,
    }
    log_run(conn, "defender", "Defender complete", summary)
    conn.close()
    return summary
