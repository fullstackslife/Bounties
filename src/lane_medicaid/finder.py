"""Finder LLM pass: explain deterministic flags. Rules-only writes prompts only."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from src.common.db import connect, fetch_all, fetch_one, init_db, log_run
from src.common.llm import LLMClient, read_prompt
from src.lane_medicaid.detect import providers_above_threshold

FINDER_REQUIRED = [
    "summary",
    "strongest_flags",
    "benign_hypotheses",
    "what_to_check_next",
]


def _provider_bundle(conn, npi: str) -> dict[str, Any]:
    prov = fetch_one(conn, "SELECT * FROM providers WHERE npi = ?", (npi,))
    score = fetch_one(conn, "SELECT * FROM scores WHERE npi = ?", (npi,))
    flags = fetch_all(conn, "SELECT * FROM flags WHERE npi = ? ORDER BY severity DESC", (npi,))
    payments = fetch_all(conn, "SELECT * FROM payments_by_hcpcs WHERE npi = ?", (npi,))
    return {
        "provider": dict(prov) if prov else {},
        "score": dict(score) if score else {},
        "flags": [dict(f) for f in flags],
        "payments": [dict(p) for p in payments],
    }


def build_finder_user_prompt(bundle: dict[str, Any]) -> str:
    prov = bundle["provider"]
    score = bundle["score"]
    flags = bundle["flags"]
    lines = [
        "Analyze this provider using ONLY the numbers below.",
        "",
        f"NPI: {prov.get('npi')}",
        f"Name: {prov.get('provider_name')}",
        f"Specialty: {prov.get('specialty')}",
        f"State: {prov.get('state')}",
        f"Entity type: {prov.get('entity_type')}",
        f"Payment year: {prov.get('payment_year')}",
        f"Total beneficiaries: {prov.get('total_beneficiaries')}",
        f"Total services: {prov.get('total_services')}",
        f"Total submitted charges: {prov.get('total_submitted_charges')}",
        f"Total government payment: {prov.get('total_payment')}",
        f"Detection score: {score.get('score')}",
        f"Score detail: {score.get('detail_json')}",
        "",
        "Flags (rule / value / peer_baseline / threshold / severity / detail):",
    ]
    for f in flags:
        lines.append(
            f"- {f.get('rule')}: value={f.get('value')}, peer_baseline={f.get('peer_baseline')}, "
            f"threshold={f.get('threshold')}, severity={f.get('severity')}, detail={f.get('detail_json')}"
        )
    lines.append("")
    lines.append("Payments by HCPCS:")
    for p in bundle["payments"]:
        lines.append(
            f"- {p.get('hcpcs')} ({p.get('hcpcs_description')}): "
            f"benes={p.get('beneficiaries')}, services={p.get('services')}, "
            f"units={p.get('units')}, payment={p.get('total_payment')}"
        )
    lines.append("")
    lines.append("Return ONLY the JSON object specified in the system prompt.")
    return "\n".join(lines)


def _rules_only_finder(bundle: dict[str, Any]) -> dict[str, Any]:
    """Deterministic Finder-shaped JSON when no LLM is available."""
    flags = bundle["flags"]
    score = bundle.get("score") or {}
    detail = {}
    if score.get("detail_json"):
        try:
            detail = json.loads(score["detail_json"])
        except json.JSONDecodeError:
            detail = {}
    hours = detail.get("hours_per_day")
    strongest = []
    for f in flags:
        strongest.append(
            f"{f.get('rule')} value={f.get('value')} vs threshold={f.get('threshold')} "
            f"(severity={f.get('severity')})"
        )
    hypotheses = [
        "Group billing under one NPI could inflate apparent individual volume.",
        "Supervising APPs or residents might generate services billed under this NPI.",
        "High-volume specialty clinic patterns can exceed typical peer medians.",
        "Coding or year-aggregation artifacts in the source file may distort totals.",
    ]
    summary_bits = [f"Detection score {score.get('score')}."]
    if hours is not None:
        summary_bits.append(f"Implied hours/day approximately {round(float(hours), 2)}.")
    summary_bits.append(f"{len(flags)} rule flag(s) stored from deterministic detection.")
    return {
        "summary": " ".join(summary_bits),
        "strongest_flags": strongest[:10],
        "benign_hypotheses": hypotheses,
        "what_to_check_next": [
            "Confirm entity type and whether multiple clinicians bill under this NPI.",
            "Compare HCPCS mix and minutes assumptions against specialty norms.",
            "Request location count, staff count, and supervising arrangements if available.",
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
    db_path = Path(db_path)
    prompts_dir = Path(prompts_dir)
    system_prompt = read_prompt(prompts_dir / "finder.md")
    client = llm or LLMClient()
    use_llm = client.enabled and not no_llm

    conn = connect(db_path)
    init_db(conn)
    conn.execute("DELETE FROM finder_results")
    conn.commit()

    targets = providers_above_threshold(db_path, threshold=threshold)
    ok = 0
    failed = 0
    rules_only = 0

    for npi in targets:
        bundle = _provider_bundle(conn, npi)
        user_prompt = build_finder_user_prompt(bundle)
        full_prompt = system_prompt + "\n\n---\n\n" + user_prompt

        if use_llm:
            parsed, raw, status = client.complete_json(
                system_prompt, user_prompt, FINDER_REQUIRED
            )
            if status == "ok" and parsed is not None:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO finder_results
                        (npi, status, result_json, raw_text, prompt_text)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (npi, "ok", json.dumps(parsed), raw, full_prompt),
                )
                ok += 1
            else:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO finder_results
                        (npi, status, result_json, raw_text, prompt_text)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (npi, "failed", None, raw, full_prompt),
                )
                failed += 1
        else:
            parsed = _rules_only_finder(bundle)
            conn.execute(
                """
                INSERT OR REPLACE INTO finder_results
                    (npi, status, result_json, raw_text, prompt_text)
                VALUES (?, ?, ?, ?, ?)
                """,
                (npi, "rules_only", json.dumps(parsed), None, full_prompt),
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
    log_run(conn, "finder", "Finder complete", summary)
    conn.close()
    return summary
