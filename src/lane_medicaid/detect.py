"""Deterministic outlier detection. No LLM in this step."""

from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

from src.common.db import connect, fetch_all, init_db, log_run

WORKING_DAYS_DEFAULT = 250
HOURS_FLAG = 16.0
HOURS_SEVERE = 24.0
BENES_PER_DAY_FLAG = 500.0
DEFAULT_MINUTES = 15.0

# Score weights (sum ~100 capacity; capped at 100).
WEIGHTS = {
    "implied_hours_day": 30,
    "implied_hours_day_severe": 45,
    "units_per_bene": 20,
    "services_per_bene": 15,
    "total_payment_peer": 15,
    "payment_per_bene_peer": 10,
    "benes_per_day": 25,
}


def load_hcpcs_minutes(path: Path | str) -> dict[str, float]:
    path = Path(path)
    minutes: dict[str, float] = {}
    if not path.exists():
        return minutes
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            code = (row.get("hcpcs") or "").strip().upper()
            try:
                mins = float(row.get("minutes") or DEFAULT_MINUTES)
            except ValueError:
                mins = DEFAULT_MINUTES
            if code:
                minutes[code] = mins
    return minutes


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


def _median(sorted_vals: list[float]) -> float:
    return _percentile(sorted_vals, 50.0)


def detect(
    db_path: Path | str,
    hcpcs_minutes_path: Path | str,
    working_days: int = WORKING_DAYS_DEFAULT,
) -> dict[str, Any]:
    """
    Run deterministic rules. Store every flag with rule, value, peer baseline, threshold.
    Score 0-100 from weighted rules.
    """
    db_path = Path(db_path)
    conn = connect(db_path)
    init_db(conn)
    conn.execute("DELETE FROM flags")
    conn.execute("DELETE FROM scores")
    conn.commit()

    minutes_map = load_hcpcs_minutes(hcpcs_minutes_path)
    providers = fetch_all(conn, "SELECT * FROM providers")
    payments = fetch_all(conn, "SELECT * FROM payments_by_hcpcs")

    payments_by_npi: dict[str, list[Any]] = defaultdict(list)
    for p in payments:
        payments_by_npi[p["npi"]].append(p)

    # Peer distributions: specialty+state for payment metrics;
    # specialty+hcpcs for units/services per bene.
    pay_by_spec_state: dict[tuple[str, str], list[float]] = defaultdict(list)
    pay_per_bene_by_spec_state: dict[tuple[str, str], list[float]] = defaultdict(list)
    units_per_bene_by_spec_hcpcs: dict[tuple[str, str], list[float]] = defaultdict(list)
    services_per_bene_by_spec_hcpcs: dict[tuple[str, str], list[float]] = defaultdict(list)

    provider_by_npi = {p["npi"]: p for p in providers}

    for p in providers:
        key = (p["specialty"] or "Unknown", p["state"] or "XX")
        pay_by_spec_state[key].append(float(p["total_payment"] or 0))
        benes = float(p["total_beneficiaries"] or 0)
        if benes > 0:
            pay_per_bene_by_spec_state[key].append(float(p["total_payment"] or 0) / benes)

    for pay in payments:
        prov = provider_by_npi.get(pay["npi"])
        if not prov:
            continue
        specialty = prov["specialty"] or "Unknown"
        hcpcs = (pay["hcpcs"] or "").upper()
        benes = float(pay["beneficiaries"] or 0)
        if benes <= 0:
            continue
        units = float(pay["units"] or pay["services"] or 0)
        services = float(pay["services"] or 0)
        units_per_bene_by_spec_hcpcs[(specialty, hcpcs)].append(units / benes)
        services_per_bene_by_spec_hcpcs[(specialty, hcpcs)].append(services / benes)

    # Sort peer lists once.
    for d in (
        pay_by_spec_state,
        pay_per_bene_by_spec_state,
        units_per_bene_by_spec_hcpcs,
        services_per_bene_by_spec_hcpcs,
    ):
        for k in d:
            d[k] = sorted(d[k])

    flagged_npis: set[str] = set()
    severe_npis: set[str] = set()

    for prov in providers:
        npi = prov["npi"]
        flags: list[dict[str, Any]] = []
        score = 0.0
        score_parts: list[dict[str, Any]] = []

        # --- Implied hours per day ---
        total_minutes = 0.0
        for pay in payments_by_npi.get(npi, []):
            code = (pay["hcpcs"] or "").upper()
            mins = minutes_map.get(code, DEFAULT_MINUTES)
            total_minutes += float(pay["services"] or 0) * mins
        hours_per_day = (total_minutes / 60.0) / max(working_days, 1)
        if hours_per_day > HOURS_SEVERE:
            flags.append(
                {
                    "rule": "implied_hours_day",
                    "value": hours_per_day,
                    "peer_baseline": HOURS_FLAG,
                    "threshold": HOURS_SEVERE,
                    "severity": "severe",
                    "detail": {
                        "total_minutes": total_minutes,
                        "working_days": working_days,
                        "note": "exceeds 24 hours/day",
                    },
                }
            )
            score += WEIGHTS["implied_hours_day_severe"]
            score_parts.append({"rule": "implied_hours_day_severe", "points": WEIGHTS["implied_hours_day_severe"]})
            severe_npis.add(npi)
        elif hours_per_day > HOURS_FLAG:
            flags.append(
                {
                    "rule": "implied_hours_day",
                    "value": hours_per_day,
                    "peer_baseline": HOURS_FLAG,
                    "threshold": HOURS_FLAG,
                    "severity": "flag",
                    "detail": {
                        "total_minutes": total_minutes,
                        "working_days": working_days,
                    },
                }
            )
            score += WEIGHTS["implied_hours_day"]
            score_parts.append({"rule": "implied_hours_day", "points": WEIGHTS["implied_hours_day"]})

        # --- Units / services per beneficiary (specialty + HCPCS) ---
        specialty = prov["specialty"] or "Unknown"
        for pay in payments_by_npi.get(npi, []):
            hcpcs = (pay["hcpcs"] or "").upper()
            benes = float(pay["beneficiaries"] or 0)
            if benes <= 0:
                continue
            units = float(pay["units"] or pay["services"] or 0)
            services = float(pay["services"] or 0)
            upb = units / benes
            spb = services / benes
            peer_u = units_per_bene_by_spec_hcpcs.get((specialty, hcpcs), [])
            peer_s = services_per_bene_by_spec_hcpcs.get((specialty, hcpcs), [])
            if len(peer_u) >= 5:
                p99_u = _percentile(peer_u, 99.0)
                med_u = _median(peer_u)
                if upb > p99_u and med_u > 0 and upb > 3.0 * med_u:
                    sev = "severe" if upb > 10.0 * med_u else "flag"
                    flags.append(
                        {
                            "rule": "units_per_bene",
                            "value": upb,
                            "peer_baseline": med_u,
                            "threshold": max(p99_u, 3.0 * med_u),
                            "severity": sev,
                            "detail": {
                                "hcpcs": hcpcs,
                                "p99": p99_u,
                                "median": med_u,
                                "x_median": upb / med_u if med_u else None,
                            },
                        }
                    )
                    pts = WEIGHTS["units_per_bene"]
                    if sev == "severe":
                        pts += 10
                        severe_npis.add(npi)
                    score += pts
                    score_parts.append({"rule": "units_per_bene", "points": pts, "hcpcs": hcpcs})
            if len(peer_s) >= 5:
                p99_s = _percentile(peer_s, 99.0)
                med_s = _median(peer_s)
                if spb > p99_s and med_s > 0 and spb > 3.0 * med_s:
                    sev = "severe" if spb > 10.0 * med_s else "flag"
                    flags.append(
                        {
                            "rule": "services_per_bene",
                            "value": spb,
                            "peer_baseline": med_s,
                            "threshold": max(p99_s, 3.0 * med_s),
                            "severity": sev,
                            "detail": {
                                "hcpcs": hcpcs,
                                "p99": p99_s,
                                "median": med_s,
                                "x_median": spb / med_s if med_s else None,
                            },
                        }
                    )
                    pts = WEIGHTS["services_per_bene"]
                    if sev == "severe":
                        pts += 5
                        severe_npis.add(npi)
                    score += pts
                    score_parts.append({"rule": "services_per_bene", "points": pts, "hcpcs": hcpcs})

        # --- Total payment and payment per bene (specialty + state) ---
        key = (specialty, prov["state"] or "XX")
        peer_pay = pay_by_spec_state.get(key, [])
        total_pay = float(prov["total_payment"] or 0)
        if len(peer_pay) >= 5:
            p99_pay = _percentile(peer_pay, 99.0)
            # Also check near 99.9 for extreme outliers.
            p999_pay = _percentile(peer_pay, 99.9) if len(peer_pay) >= 20 else p99_pay
            if total_pay > p99_pay:
                sev = "severe" if total_pay >= p999_pay and total_pay > 0 else "flag"
                # Mark severe if massively above p99 (e.g. 5x).
                if p99_pay > 0 and total_pay > 5.0 * p99_pay:
                    sev = "severe"
                flags.append(
                    {
                        "rule": "total_payment_peer",
                        "value": total_pay,
                        "peer_baseline": _median(peer_pay),
                        "threshold": p99_pay,
                        "severity": sev,
                        "detail": {
                            "specialty": specialty,
                            "state": prov["state"],
                            "p99": p99_pay,
                            "p99_9": p999_pay,
                            "x_p99": total_pay / p99_pay if p99_pay else None,
                        },
                    }
                )
                pts = WEIGHTS["total_payment_peer"]
                if sev == "severe":
                    pts += 15
                    severe_npis.add(npi)
                score += pts
                score_parts.append({"rule": "total_payment_peer", "points": pts})

        benes = float(prov["total_beneficiaries"] or 0)
        peer_ppb = pay_per_bene_by_spec_state.get(key, [])
        if benes > 0 and len(peer_ppb) >= 5:
            ppb = total_pay / benes
            p99_ppb = _percentile(peer_ppb, 99.0)
            if ppb > p99_ppb:
                sev = "severe" if p99_ppb > 0 and ppb > 5.0 * p99_ppb else "flag"
                flags.append(
                    {
                        "rule": "payment_per_bene_peer",
                        "value": ppb,
                        "peer_baseline": _median(peer_ppb),
                        "threshold": p99_ppb,
                        "severity": sev,
                        "detail": {
                            "specialty": specialty,
                            "state": prov["state"],
                            "p99": p99_ppb,
                            "x_p99": ppb / p99_ppb if p99_ppb else None,
                        },
                    }
                )
                pts = WEIGHTS["payment_per_bene_peer"]
                if sev == "severe":
                    pts += 5
                    severe_npis.add(npi)
                score += pts
                score_parts.append({"rule": "payment_per_bene_peer", "points": pts})

        # --- Beneficiaries per day for individual NPIs ---
        entity = (prov["entity_type"] or "unknown").lower()
        if entity == "individual" and benes > 0:
            benes_per_day = benes / max(working_days, 1)
            if benes_per_day > BENES_PER_DAY_FLAG:
                flags.append(
                    {
                        "rule": "benes_per_day",
                        "value": benes_per_day,
                        "peer_baseline": BENES_PER_DAY_FLAG,
                        "threshold": BENES_PER_DAY_FLAG,
                        "severity": "severe",
                        "detail": {
                            "beneficiaries": benes,
                            "working_days": working_days,
                            "entity_type": entity,
                        },
                    }
                )
                score += WEIGHTS["benes_per_day"]
                score_parts.append({"rule": "benes_per_day", "points": WEIGHTS["benes_per_day"]})
                severe_npis.add(npi)

        score = min(100.0, score)
        severe_count = sum(1 for f in flags if f["severity"] == "severe")

        for f in flags:
            conn.execute(
                """
                INSERT INTO flags (npi, rule, value, peer_baseline, threshold, severity, detail_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    npi,
                    f["rule"],
                    f["value"],
                    f["peer_baseline"],
                    f["threshold"],
                    f["severity"],
                    json.dumps(f.get("detail") or {}),
                ),
            )

        # Always store score (including zeros) for later top-percentile selection.
        conn.execute(
            """
            INSERT OR REPLACE INTO scores (npi, score, flag_count, severe_count, detail_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                npi,
                score,
                len(flags),
                severe_count,
                json.dumps(
                    {
                        "hours_per_day": hours_per_day,
                        "score_parts": score_parts,
                        "working_days": working_days,
                    }
                ),
            ),
        )
        if flags:
            flagged_npis.add(npi)

    conn.commit()
    summary = {
        "providers_scanned": len(providers),
        "flagged": len(flagged_npis),
        "severe_providers": len(severe_npis),
    }
    log_run(conn, "detect", "Detection complete", summary)
    conn.close()
    return summary


def providers_above_threshold(
    db_path: Path | str,
    threshold: float = 60.0,
    top_pct: float = 1.0,
) -> list[str]:
    """
    Providers with score >= threshold, in top top_pct% by score,
    or with at least one severe flag (so Defender can explain group/high-volume cases).
    """
    conn = connect(db_path)
    rows = fetch_all(conn, "SELECT npi, score, severe_count FROM scores ORDER BY score DESC")
    severe_npis = {
        r["npi"]
        for r in fetch_all(
            conn,
            "SELECT DISTINCT npi FROM flags WHERE severity = 'severe'",
        )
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
            or r["npi"] in severe_npis
            or int(r["severe_count"] or 0) > 0
        ):
            selected.append(r["npi"])
    # Deduplicate preserving order
    seen: set[str] = set()
    out: list[str] = []
    for npi in selected:
        if npi not in seen:
            seen.add(npi)
            out.append(npi)
    return out
