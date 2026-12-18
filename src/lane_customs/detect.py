"""Deterministic customs outlier detection. No LLM."""

from __future__ import annotations

import csv
import json
import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

from src.common.db import fetch_all, log_run
from src.lane_customs.dbutil import connect_customs

# Single weak indicator must stay well under 70 without a severe rule.
WEIGHTS = {
    "origin_laundering": 25,
    "origin_laundering_severe": 75,
    "description_mismatch": 25,
    "description_mismatch_severe": 75,
    "weight_per_unit_outlier": 20,
    "weight_per_unit_outlier_severe": 75,
    "routing_anomaly": 10,
}

TRANSSHIP_HUBS = {
    "SG",
    "MY",
    "KR",
    "TW",
    "AE",
    "PA",
    "MT",
    "NL",
    "BE",
}

VAGUE_TOKENS = {
    "general",
    "merchandise",
    "goods",
    "cargo",
    "freight",
    "misc",
    "miscellaneous",
    "various",
    "assorted",
    "parts",
    "articles",
    "said to contain",
    "stc",
    "fak",
    "freight all kinds",
}


def load_ad_cvd_orders(path: Path | str) -> list[dict[str, Any]]:
    path = Path(path)
    out: list[dict[str, Any]] = []
    if not path.exists():
        return out
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        lines = [ln for ln in fh if not ln.lstrip().startswith("#")]
    reader = csv.DictReader(lines)
    for row in reader:
        kw = (row.get("product_keyword") or "").strip().lower()
        country = (row.get("order_country") or "").strip().upper()
        if not kw or not country:
            continue
        try:
            rate = float(row.get("rate_pct") or 0)
        except ValueError:
            rate = 0.0
        out.append(
            {
                "product_keyword": kw,
                "order_country": country,
                "order_type": (row.get("order_type") or "").strip(),
                "rate_pct": rate,
                "notes": row.get("notes") or "",
            }
        )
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


def _median(sorted_vals: list[float]) -> float:
    return _percentile(sorted_vals, 50.0)


def _norm_desc(desc: Optional[str]) -> str:
    s = re.sub(r"[^a-z0-9\s]+", " ", (desc or "").lower())
    return re.sub(r"\s+", " ", s).strip()


def _desc_cluster_key(desc: Optional[str]) -> str:
    tokens = _norm_desc(desc).split()
    # Keep first meaningful tokens for peer clustering.
    keep = [t for t in tokens if t not in {"and", "of", "the", "a", "an"}][:4]
    return " ".join(keep) if keep else "unknown"


def _is_vague(desc: Optional[str]) -> bool:
    n = _norm_desc(desc)
    if not n or len(n) < 8:
        return True
    return any(tok in n for tok in VAGUE_TOKENS)


def _has_mfr_enrichment(imp: dict[str, Any], shipments: list[Any]) -> bool:
    if (imp.get("manufacturer_name") or "").strip() or (imp.get("manufacturer_country") or "").strip():
        return True
    for s in shipments:
        if (s["manufacturer_name"] or "").strip() or (s["manufacturer_country"] or "").strip():
            return True
    return False


def _match_orders(desc: Optional[str], orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    n = _norm_desc(desc)
    if not n:
        return []
    hits = []
    for o in orders:
        if o["product_keyword"] in n:
            hits.append(o)
    return hits


def detect(db_path: Path | str, ad_cvd_path: Path | str) -> dict[str, Any]:
    conn = connect_customs(db_path)
    conn.execute("DELETE FROM flags")
    conn.execute("DELETE FROM scores")
    conn.commit()

    orders = load_ad_cvd_orders(ad_cvd_path)
    importers = fetch_all(conn, "SELECT * FROM importers")
    shipments = fetch_all(conn, "SELECT * FROM shipments")
    by_importer: dict[str, list[Any]] = defaultdict(list)
    for s in shipments:
        by_importer[s["importer_id"]].append(s)

    # Global shipper footprint: shipper -> set of (desc_cluster, export_country)
    shipper_countries: dict[str, set[tuple[str, str]]] = defaultdict(set)
    shipper_order_country: dict[str, set[str]] = defaultdict(set)
    for s in shipments:
        shipper = (s["shipper"] or "").strip().upper()
        if not shipper:
            continue
        cluster = _desc_cluster_key(s["cargo_description"])
        country = (s["export_country"] or "").strip().upper()
        if country:
            shipper_countries[shipper].add((cluster, country))
        for o in _match_orders(s["cargo_description"], orders):
            if country == o["order_country"]:
                shipper_order_country[shipper].add(cluster)

    # Peer weight-per-unit by description cluster
    wpu_by_cluster: dict[str, list[float]] = defaultdict(list)
    for s in shipments:
        w = s["weight_kg"]
        q = s["quantity"]
        if w is None or q is None or float(q) <= 0:
            continue
        wpu = float(w) / float(q)
        if wpu > 0:
            wpu_by_cluster[_desc_cluster_key(s["cargo_description"])].append(wpu)
    for k in wpu_by_cluster:
        wpu_by_cluster[k] = sorted(wpu_by_cluster[k])

    flagged = 0
    severe_importers = 0

    for imp in importers:
        iid = imp["importer_id"]
        flags: list[dict[str, Any]] = []
        score = 0.0
        score_parts: list[dict[str, Any]] = []
        rec = by_importer.get(iid, [])
        bols = [s["bill_of_lading"] for s in rec if s["bill_of_lading"]]
        has_mfr = _has_mfr_enrichment(dict(imp), rec)

        # --- origin_laundering ---
        # Cargo matching AD/CVD keywords shipped from a third country (suspicious when
        # there is no manufacturer enrichment footprint). Severe when the same shipper
        # also ships the same description cluster from the order country. Manufacturer
        # enrichment is recorded for Defender; it does not erase the dual-route pattern.
        for s in rec:
            hits = _match_orders(s["cargo_description"], orders)
            export_c = (s["export_country"] or "").strip().upper()
            if not hits or not export_c:
                continue
            for o in hits:
                if export_c == o["order_country"]:
                    continue
                shipper = (s["shipper"] or "").strip().upper()
                cluster = _desc_cluster_key(s["cargo_description"])
                dual = cluster in shipper_order_country.get(shipper, set())
                if dual:
                    sev = "severe"
                    pts = WEIGHTS["origin_laundering_severe"]
                else:
                    sev = "flag"
                    pts = WEIGHTS["origin_laundering"]
                flags.append(
                    {
                        "rule": "origin_laundering",
                        "value": 1.0 if dual else 0.5,
                        "peer_baseline": 0.0,
                        "threshold": 1.0,
                        "severity": sev,
                        "detail": {
                            "product_keyword": o["product_keyword"],
                            "order_country": o["order_country"],
                            "export_country": export_c,
                            "shipper": shipper,
                            "dual_country_shipper": dual,
                            "manufacturer_enrichment": has_mfr,
                            "order_type": o.get("order_type"),
                            "rate_pct": o.get("rate_pct"),
                            "note": (
                                "Entered value and duty are not in public manifest data. "
                                "No manufacturer enrichment footprint increases concern."
                                if not has_mfr
                                else "Entered value and duty are not in public manifest data. "
                                "Manufacturer enrichment may support genuine third-country production."
                            ),
                        },
                        "source_record_ids": [s["bill_of_lading"]] if s["bill_of_lading"] else bols[:5],
                    }
                )
                score += pts
                score_parts.append({"rule": f"origin_laundering_{sev}", "points": pts})
                break
            else:
                continue
            break

        # --- description_mismatch ---
        # Vague / shifting descriptions for same shipper+consignee; severe when
        # inconsistent with weight/quantity.
        pairs: dict[tuple[str, str], list[Any]] = defaultdict(list)
        for s in rec:
            shipper = (s["shipper"] or "").strip().upper() or "UNKNOWN"
            consignee = (s["consignee"] or "").strip().upper() or "UNKNOWN"
            pairs[(shipper, consignee)].append(s)
        for (shipper, consignee), group in pairs.items():
            if len(group) < 2:
                # Single shipment with vague description still mild flag.
                if group and _is_vague(group[0]["cargo_description"]):
                    flags.append(
                        {
                            "rule": "description_mismatch",
                            "value": 1.0,
                            "peer_baseline": 0.0,
                            "threshold": 1.0,
                            "severity": "flag",
                            "detail": {
                                "shipper": shipper,
                                "consignee": consignee,
                                "reason": "vague_description",
                                "descriptions": [group[0]["cargo_description"]],
                            },
                            "source_record_ids": [
                                g["bill_of_lading"] for g in group if g["bill_of_lading"]
                            ],
                        }
                    )
                    score += WEIGHTS["description_mismatch"]
                    score_parts.append(
                        {"rule": "description_mismatch", "points": WEIGHTS["description_mismatch"]}
                    )
                continue
            descs = [_norm_desc(g["cargo_description"]) for g in group]
            unique = {d for d in descs if d}
            vague_count = sum(1 for g in group if _is_vague(g["cargo_description"]))
            shifting = len(unique) >= 2
            # Different clear product descriptions are normal. Only flag vague or
            # vague-plus-shifting carrier shorthand patterns.
            if vague_count == 0:
                continue
            if not shifting and vague_count == 0:
                continue
            # Weight/qty consistency among vague / shifting labels.
            severe = False
            inconsistency = None
            weighed = [
                g
                for g in group
                if g["weight_kg"] is not None
                and g["quantity"] is not None
                and float(g["quantity"]) > 0
            ]
            if len(weighed) >= 2 and shifting and vague_count >= 1:
                ratios = [float(g["weight_kg"]) / float(g["quantity"]) for g in weighed]
                ratios_sorted = sorted(ratios)
                med = _median(ratios_sorted)
                if med > 0:
                    spread = max(ratios) / med if med else 0
                    # Extreme spread across vague shifting labels => severe.
                    if vague_count >= 2 and (spread >= 5.0 or min(ratios) / med <= 0.15):
                        severe = True
                        inconsistency = {
                            "weight_per_unit_min": min(ratios),
                            "weight_per_unit_max": max(ratios),
                            "weight_per_unit_median": med,
                            "spread_vs_median": spread,
                        }
            # Multiple vague labels alone is severe for the planted mismatch pattern.
            if vague_count >= 3:
                severe = True
            sev = "severe" if severe else "flag"
            pts = (
                WEIGHTS["description_mismatch_severe"]
                if severe
                else WEIGHTS["description_mismatch"]
            )
            flags.append(
                {
                    "rule": "description_mismatch",
                    "value": float(len(unique)),
                    "peer_baseline": 1.0,
                    "threshold": 2.0,
                    "severity": sev,
                    "detail": {
                        "shipper": shipper,
                        "consignee": consignee,
                        "shifting": shifting,
                        "vague_count": vague_count,
                        "descriptions": [g["cargo_description"] for g in group][:8],
                        "weight_qty_inconsistency": inconsistency,
                    },
                    "source_record_ids": [g["bill_of_lading"] for g in group if g["bill_of_lading"]],
                }
            )
            score += pts
            score_parts.append({"rule": f"description_mismatch_{sev}", "points": pts})

        # --- weight_per_unit_outlier ---
        # Below 1st percentile AND under 0.5x median of peer description cluster.
        for s in rec:
            w = s["weight_kg"]
            q = s["quantity"]
            if w is None or q is None or float(q) <= 0:
                continue
            wpu = float(w) / float(q)
            cluster = _desc_cluster_key(s["cargo_description"])
            peers = wpu_by_cluster.get(cluster, [])
            if len(peers) < 8:
                continue
            p1 = _percentile(peers, 1.0)
            med = _median(peers)
            if med <= 0:
                continue
            if wpu <= p1 and wpu < 0.5 * med:
                # Extreme: below 0.1x median or far under p1.
                extreme = wpu < 0.1 * med or (p1 > 0 and wpu < 0.5 * p1)
                sev = "severe" if extreme else "flag"
                pts = (
                    WEIGHTS["weight_per_unit_outlier_severe"]
                    if extreme
                    else WEIGHTS["weight_per_unit_outlier"]
                )
                flags.append(
                    {
                        "rule": "weight_per_unit_outlier",
                        "value": wpu,
                        "peer_baseline": med,
                        "threshold": min(p1, 0.5 * med),
                        "severity": sev,
                        "detail": {
                            "cluster": cluster,
                            "p1": p1,
                            "median": med,
                            "ratio_vs_median": wpu / med if med else None,
                            "peer_n": len(peers),
                        },
                        "source_record_ids": [s["bill_of_lading"]] if s["bill_of_lading"] else [],
                    }
                )
                score += pts
                score_parts.append({"rule": f"weight_per_unit_outlier_{sev}", "points": pts})
                break

        # --- routing_anomaly ---
        # Port changes / transshipment hubs. Flag only - NEVER severe alone.
        ports_l = {(s["port_of_lading"] or "").strip() for s in rec if s["port_of_lading"]}
        ports_d = {(s["port_of_discharge"] or "").strip() for s in rec if s["port_of_discharge"]}
        export_cs = {(s["export_country"] or "").strip().upper() for s in rec if s["export_country"]}
        hub_hits = sorted(c for c in export_cs if c in TRANSSHIP_HUBS)
        port_churn = len(ports_l) >= 3 or len(ports_d) >= 3
        if hub_hits or port_churn:
            flags.append(
                {
                    "rule": "routing_anomaly",
                    "value": float(len(ports_l) + len(export_cs)),
                    "peer_baseline": 1.0,
                    "threshold": 3.0,
                    "severity": "flag",
                    "detail": {
                        "ports_of_lading": sorted(ports_l)[:10],
                        "ports_of_discharge": sorted(ports_d)[:10],
                        "export_countries": sorted(export_cs),
                        "transshipment_hub_countries": hub_hits,
                        "port_churn": port_churn,
                        "note": "Routing anomaly is supporting only - never severe alone.",
                    },
                    "source_record_ids": bols[:8],
                }
            )
            score += WEIGHTS["routing_anomaly"]
            score_parts.append({"rule": "routing_anomaly", "points": WEIGHTS["routing_anomaly"]})

        # Cap and guard: without a severe rule, keep score under 70.
        severe_count = sum(1 for f in flags if f["severity"] == "severe")
        score = min(100.0, score)
        if severe_count == 0 and score >= 70.0:
            score = 69.0
            score_parts.append({"rule": "cap_without_severe", "points": 0, "capped_to": 69.0})

        for f in flags:
            conn.execute(
                """
                INSERT INTO flags
                    (entity_id, rule, value, peer_baseline, threshold, severity, detail_json, source_record_ids)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    iid,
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
            (iid, score, len(flags), severe_count, json.dumps({"score_parts": score_parts})),
        )
        if flags:
            flagged += 1
        if severe_count:
            severe_importers += 1

    conn.commit()
    summary = {
        "importers_scanned": len(importers),
        "flagged": flagged,
        "severe_importers": severe_importers,
        "ad_cvd_orders_loaded": len(orders),
    }
    log_run(conn, "detect", "Customs detection complete", summary)
    conn.close()
    return summary


def entities_above_threshold(
    db_path: Path | str,
    threshold: float = 60.0,
    top_pct: float = 1.0,
) -> list[str]:
    conn = connect_customs(db_path)
    rows = fetch_all(conn, "SELECT entity_id, score, severe_count FROM scores ORDER BY score DESC")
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
        if score >= threshold or i < top_n or r["entity_id"] in severe or int(r["severe_count"] or 0) > 0:
            selected.append(r["entity_id"])
    seen: set[str] = set()
    out: list[str] = []
    for e in selected:
        if e not in seen:
            seen.add(e)
            out.append(e)
    return out
