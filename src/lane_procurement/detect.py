"""Deterministic procurement outlier detection. No LLM."""

from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

from src.common.db import fetch_all, log_run
from src.lane_procurement.dbutil import connect_procurement

SMALL_SET_ASIDES = {"small_business", "hubzone", "sdvosb", "8a", "wosb"}

WEIGHTS = {
    "size_misrepresentation": 30,
    "size_misrepresentation_severe": 75,
    "set_aside_eligibility_mismatch": 25,
    "pass_through": 20,
    "pass_through_severe": 75,
    "buy_american_origin": 70,
    "cmmc_evidence_gap": 15,
    "excluded_or_lapsed": 75,
    "award_concentration_peer": 10,
}


def load_naics_standards(path: Path | str) -> dict[str, dict[str, Any]]:
    path = Path(path)
    out: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return out
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        # Skip comment lines starting with #
        lines = [ln for ln in fh if not ln.lstrip().startswith("#")]
    reader = csv.DictReader(lines)
    for row in reader:
        code = (row.get("naics_code") or "").strip()
        if not code:
            continue
        try:
            threshold = float(row.get("threshold") or 0)
        except ValueError:
            continue
        out[code] = {
            "basis": (row.get("basis") or "revenue").strip().lower(),
            "threshold": threshold,
            "notes": row.get("notes") or "",
        }
    return out


def _percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f)


def detect(db_path: Path | str, naics_path: Path | str) -> dict[str, Any]:
    conn = connect_procurement(db_path)
    conn.execute("DELETE FROM flags")
    conn.execute("DELETE FROM scores")
    conn.commit()

    standards = load_naics_standards(naics_path)
    recipients = fetch_all(conn, "SELECT * FROM recipients")
    awards = fetch_all(conn, "SELECT * FROM awards")
    awards_by_uei: dict[str, list[Any]] = defaultdict(list)
    for a in awards:
        awards_by_uei[a["uei"]].append(a)

    # Peer award amounts by NAICS + agency
    peer_amounts: dict[tuple[str, str], list[float]] = defaultdict(list)
    for a in awards:
        peer_amounts[(a["naics_code"] or "", a["agency"] or "")].append(
            float(a["award_amount_usd"] or 0)
        )
    for k in peer_amounts:
        peer_amounts[k] = sorted(peer_amounts[k])

    flagged = 0
    severe_providers = 0

    for rec in recipients:
        uei = rec["uei"]
        flags: list[dict[str, Any]] = []
        score = 0.0
        score_parts: list[dict[str, Any]] = []
        rec_awards = awards_by_uei.get(uei, [])

        # Excluded / lapsed registration
        if int(rec["excluded_flag"] or 0) == 1 or int(rec["registration_lapsed_flag"] or 0) == 1:
            flags.append(
                {
                    "rule": "excluded_or_lapsed",
                    "value": 1.0,
                    "peer_baseline": 0.0,
                    "threshold": 1.0,
                    "severity": "severe",
                    "detail": {
                        "excluded_flag": rec["excluded_flag"],
                        "registration_lapsed_flag": rec["registration_lapsed_flag"],
                    },
                    "source_record_ids": [a["award_id"] for a in rec_awards if a["award_id"]],
                }
            )
            score += WEIGHTS["excluded_or_lapsed"]
            score_parts.append({"rule": "excluded_or_lapsed", "points": WEIGHTS["excluded_or_lapsed"]})

        for a in rec_awards:
            set_aside = (a["set_aside_type"] or "none").lower()
            naics = a["naics_code"] or rec["naics_code"] or ""
            std = standards.get(naics)
            award_ids = [a["award_id"]] if a["award_id"] else []

            # Size misrepresentation
            if set_aside in SMALL_SET_ASIDES:
                if std is None:
                    flags.append(
                        {
                            "rule": "size_standard_unknown",
                            "value": None,
                            "peer_baseline": None,
                            "threshold": None,
                            "severity": "flag",
                            "detail": {
                                "naics_code": naics,
                                "note": "NAICS size standard unknown - NEEDS MORE DATA path",
                            },
                            "source_record_ids": award_ids,
                        }
                    )
                else:
                    basis = std["basis"]
                    threshold = float(std["threshold"])
                    reported = None
                    if basis == "revenue":
                        reported = rec["reported_revenue_usd"]
                    else:
                        reported = rec["reported_employees"]
                    if reported is not None and threshold > 0:
                        ratio = float(reported) / threshold
                        averaging_ok = int(rec["size_averaging_ok_flag"] or 0) == 1
                        if ratio > 1.0:
                            # Still record the comparison when averaging may explain it.
                            if averaging_ok:
                                sev = "flag"
                                pts = WEIGHTS["size_misrepresentation"]
                            else:
                                sev = "severe" if ratio >= 2.0 else "flag"
                                pts = (
                                    WEIGHTS["size_misrepresentation_severe"]
                                    if sev == "severe"
                                    else WEIGHTS["size_misrepresentation"]
                                )
                            flags.append(
                                {
                                    "rule": "size_misrepresentation",
                                    "value": float(reported),
                                    "peer_baseline": threshold,
                                    "threshold": threshold,
                                    "severity": sev,
                                    "detail": {
                                        "basis": basis,
                                        "x_standard": ratio,
                                        "set_aside_type": set_aside,
                                        "naics_code": naics,
                                        "size_averaging_ok_flag": int(rec["size_averaging_ok_flag"] or 0),
                                    },
                                    "source_record_ids": award_ids,
                                }
                            )
                            score += pts
                            score_parts.append({"rule": "size_misrepresentation", "points": pts})

                # Set-aside eligibility mismatches (indicator to verify)
                if set_aside == "sdvosb" and not int(rec["service_disabled_veteran_flag"] or 0):
                    flags.append(
                        {
                            "rule": "set_aside_eligibility_mismatch",
                            "value": 0.0,
                            "peer_baseline": 1.0,
                            "threshold": 1.0,
                            "severity": "severe",
                            "detail": {
                                "set_aside_type": set_aside,
                                "service_disabled_veteran_flag": rec["service_disabled_veteran_flag"],
                                "note": "mismatch to verify from supplied fields only",
                            },
                            "source_record_ids": award_ids,
                        }
                    )
                    score += WEIGHTS["set_aside_eligibility_mismatch"]
                    score_parts.append(
                        {"rule": "set_aside_eligibility_mismatch", "points": WEIGHTS["set_aside_eligibility_mismatch"]}
                    )
                if set_aside == "hubzone" and not int(rec["hubzone_flag"] or 0):
                    flags.append(
                        {
                            "rule": "set_aside_eligibility_mismatch",
                            "value": 0.0,
                            "peer_baseline": 1.0,
                            "threshold": 1.0,
                            "severity": "flag",
                            "detail": {
                                "set_aside_type": set_aside,
                                "hubzone_flag": rec["hubzone_flag"],
                            },
                            "source_record_ids": award_ids,
                        }
                    )
                    score += WEIGHTS["set_aside_eligibility_mismatch"]
                    score_parts.append(
                        {"rule": "set_aside_eligibility_mismatch", "points": WEIGHTS["set_aside_eligibility_mismatch"]}
                    )
                if set_aside == "8a" and (rec["parent_company"] or "").strip():
                    # Large parent named on 8a - indicator
                    parent = (rec["parent_company"] or "").strip()
                    if "LARGE" in parent.upper() or "INC PARENT" in parent.upper() or parent:
                        # Only severe when parent name suggests large entity marker in sample
                        sev = "severe" if "LARGE" in parent.upper() else "flag"
                        flags.append(
                            {
                                "rule": "set_aside_eligibility_mismatch",
                                "value": 1.0,
                                "peer_baseline": 0.0,
                                "threshold": 1.0,
                                "severity": sev,
                                "detail": {
                                    "set_aside_type": set_aside,
                                    "parent_company": parent,
                                    "note": "parent named on 8a award - verify affiliation",
                                },
                                "source_record_ids": award_ids,
                            }
                        )
                        pts = WEIGHTS["set_aside_eligibility_mismatch"]
                        score += pts
                        score_parts.append({"rule": "set_aside_eligibility_mismatch", "points": pts})

            # Pass-through
            sub_pct = a["subcontractor_share_pct"]
            if sub_pct is not None and set_aside in SMALL_SET_ASIDES:
                sub_pct = float(sub_pct)
                if sub_pct > 75:
                    flags.append(
                        {
                            "rule": "pass_through",
                            "value": sub_pct,
                            "peer_baseline": 50.0,
                            "threshold": 75.0,
                            "severity": "severe",
                            "detail": {
                                "note": "indicator only - cost-of-performance data not public",
                                "set_aside_type": set_aside,
                            },
                            "source_record_ids": award_ids,
                        }
                    )
                    score += WEIGHTS["pass_through_severe"]
                    score_parts.append({"rule": "pass_through_severe", "points": WEIGHTS["pass_through_severe"]})
                elif sub_pct > 50:
                    flags.append(
                        {
                            "rule": "pass_through",
                            "value": sub_pct,
                            "peer_baseline": 50.0,
                            "threshold": 50.0,
                            "severity": "flag",
                            "detail": {
                                "note": "indicator only - cost-of-performance data not public",
                                "set_aside_type": set_aside,
                            },
                            "source_record_ids": award_ids,
                        }
                    )
                    score += WEIGHTS["pass_through"]
                    score_parts.append({"rule": "pass_through", "points": WEIGHTS["pass_through"]})

            # Buy American
            if int(a["buy_american_certified"] or 0) == 1:
                origin = (a["product_origin_country"] or "").upper()
                if origin and origin not in {"US", "USA", "UNITED STATES"}:
                    flags.append(
                        {
                            "rule": "buy_american_origin",
                            "value": 1.0,
                            "peer_baseline": 0.0,
                            "threshold": 1.0,
                            "severity": "severe",
                            "detail": {
                                "product_origin_country": origin,
                                "buy_american_certified": True,
                            },
                            "source_record_ids": award_ids,
                        }
                    )
                    score += WEIGHTS["buy_american_origin"]
                    score_parts.append({"rule": "buy_american_origin", "points": WEIGHTS["buy_american_origin"]})

            # CMMC for defense awards
            agency = (a["agency"] or "").upper()
            is_defense = any(
                tok in agency for tok in ("DEFENSE", "DOD", "ARMY", "NAVY", "AIR FORCE", "DLA", "DEPARTMENT OF DEFENSE")
            )
            cmmc_level = a["cmmc_level_claimed"]
            if is_defense and cmmc_level is not None and float(cmmc_level) >= 2:
                if not int(a["cmmc_evidence_flag"] or 0):
                    flags.append(
                        {
                            "rule": "cmmc_evidence_gap",
                            "value": float(cmmc_level),
                            "peer_baseline": 2.0,
                            "threshold": 2.0,
                            "severity": "flag",
                            "detail": {"agency": a["agency"], "cmmc_evidence_flag": a["cmmc_evidence_flag"]},
                            "source_record_ids": award_ids,
                        }
                    )
                    score += WEIGHTS["cmmc_evidence_gap"]
                    score_parts.append({"rule": "cmmc_evidence_gap", "points": WEIGHTS["cmmc_evidence_gap"]})

            # Peer concentration (supporting only, never severe alone)
            peer_key = (naics, a["agency"] or "")
            peers = peer_amounts.get(peer_key, [])
            amount = float(a["award_amount_usd"] or 0)
            if len(peers) >= 10 and amount > 0:
                p99 = _percentile(peers, 99.0)
                if amount >= p99:
                    flags.append(
                        {
                            "rule": "award_concentration_peer",
                            "value": amount,
                            "peer_baseline": _percentile(peers, 50.0),
                            "threshold": p99,
                            "severity": "flag",
                            "detail": {"naics_code": naics, "agency": a["agency"], "p99": p99},
                            "source_record_ids": award_ids,
                        }
                    )
                    score += WEIGHTS["award_concentration_peer"]
                    score_parts.append(
                        {"rule": "award_concentration_peer", "points": WEIGHTS["award_concentration_peer"]}
                    )

        score = min(100.0, score)
        severe_count = sum(1 for f in flags if f["severity"] == "severe")
        for f in flags:
            conn.execute(
                """
                INSERT INTO flags
                    (entity_id, rule, value, peer_baseline, threshold, severity, detail_json, source_record_ids)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    uei,
                    f["rule"],
                    f["value"],
                    f["peer_baseline"],
                    f["threshold"],
                    f["severity"],
                    json.dumps(f.get("detail") or {}),
                    json.dumps(f.get("source_record_ids") or []),
                ),
            )
        conn.execute(
            """
            INSERT OR REPLACE INTO scores (entity_id, score, flag_count, severe_count, detail_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (uei, score, len(flags), severe_count, json.dumps({"score_parts": score_parts})),
        )
        if flags:
            flagged += 1
        if severe_count:
            severe_providers += 1

    conn.commit()
    summary = {
        "recipients_scanned": len(recipients),
        "flagged": flagged,
        "severe_recipients": severe_providers,
        "naics_standards_loaded": len(standards),
    }
    log_run(conn, "detect", "Procurement detection complete", summary)
    conn.close()
    return summary


def entities_above_threshold(
    db_path: Path | str,
    threshold: float = 60.0,
    top_pct: float = 1.0,
) -> list[str]:
    conn = connect_procurement(db_path)
    rows = fetch_all(
        conn, "SELECT entity_id, score, severe_count, flag_count FROM scores ORDER BY score DESC"
    )
    severe = {
        r["entity_id"]
        for r in fetch_all(conn, "SELECT DISTINCT entity_id FROM flags WHERE severity = 'severe'")
    }
    conn.close()
    if not rows:
        return []
    n = len(rows)
    top_n = max(1, int(math.ceil(n * (top_pct / 100.0))))
    selected: list[str] = []
    for i, r in enumerate(rows):
        score = float(r["score"])
        if score <= 0:
            continue
        if (
            score >= threshold
            or i < top_n
            or r["entity_id"] in severe
            or int(r["severe_count"] or 0) > 0
            or int(r["flag_count"] or 0) > 0
        ):
            selected.append(r["entity_id"])
    seen: set[str] = set()
    out: list[str] = []
    for e in selected:
        if e not in seen:
            seen.add(e)
            out.append(e)
    return out
