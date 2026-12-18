#!/usr/bin/env python3
"""
Optional USASpending.gov fetch into a canonical procurement CSV.

Partitions by month + agency (or NAICS) so no search slice silently truncates at 10,000.
Caches every response in SQLite. No SAM key required for this script.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sqlite3
import sys
from calendar import monthrange
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

import httpx

DEFAULT_BASE = "https://api.usaspending.gov"
PAGE_LIMIT = 100
HARD_CAP = 10000

HEADERS_OUT = [
    "recipient_name",
    "uei",
    "parent_company",
    "naics_code",
    "award_id",
    "agency",
    "award_amount_usd",
    "award_date",
    "set_aside_type",
    "claimed_size_standard_usd",
    "reported_revenue_usd",
    "reported_employees",
    "hubzone_flag",
    "veteran_owned_flag",
    "service_disabled_veteran_flag",
    "place_of_performance_state",
    "hq_state",
    "subcontractor_share_pct",
    "product_origin_country",
    "buy_american_certified",
    "cmmc_level_claimed",
    "cmmc_evidence_flag",
    "excluded_flag",
    "registration_lapsed_flag",
    "mentor_protege_flag",
    "joint_venture_flag",
    "size_averaging_ok_flag",
]


def _cache_conn(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS usaspending_cache (
            cache_key TEXT PRIMARY KEY,
            fetched_at TEXT,
            response_json TEXT
        )
        """
    )
    conn.commit()
    return conn


def _cache_get(conn: sqlite3.Connection, key: str) -> Optional[dict]:
    row = conn.execute(
        "SELECT response_json FROM usaspending_cache WHERE cache_key = ?", (key,)
    ).fetchone()
    if row:
        return json.loads(row[0])
    return None


def _cache_put(conn: sqlite3.Connection, key: str, data: dict) -> None:
    conn.execute(
        """
        INSERT INTO usaspending_cache (cache_key, fetched_at, response_json)
        VALUES (?, ?, ?)
        ON CONFLICT(cache_key) DO UPDATE SET fetched_at=excluded.fetched_at, response_json=excluded.response_json
        """,
        (key, datetime.utcnow().isoformat() + "Z", json.dumps(data)),
    )
    conn.commit()


def _key(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def month_slices(start: date, end: date) -> list[tuple[str, str]]:
    slices: list[tuple[str, str]] = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        last = monthrange(y, m)[1]
        s = date(y, m, 1)
        e = date(y, m, last)
        if s < start:
            s = start
        if e > end:
            e = end
        slices.append((s.isoformat(), e.isoformat()))
        if m == 12:
            y += 1
            m = 1
        else:
            m += 1
    return slices


def post_json(
    client: httpx.Client,
    conn: sqlite3.Connection,
    base: str,
    path: str,
    payload: dict,
    use_cache: bool = True,
) -> dict:
    cache_key = _key({"path": path, "payload": payload})
    if use_cache:
        cached = _cache_get(conn, cache_key)
        if cached is not None:
            return cached
    url = base.rstrip("/") + path
    resp = client.post(url, json=payload)
    resp.raise_for_status()
    data = resp.json()
    _cache_put(conn, cache_key, data)
    return data


def count_awards(
    client: httpx.Client,
    conn: sqlite3.Connection,
    base: str,
    filters: dict,
) -> int:
    # Prefer dedicated count if available; fall back to page metadata.
    payload = {
        "filters": filters,
        "fields": ["Award ID"],
        "limit": 1,
        "page": 1,
    }
    data = post_json(client, conn, base, "/api/v2/search/spending_by_award/", payload)
    # Some responses include page_metadata.total
    meta = data.get("page_metadata") or {}
    if "total" in meta:
        return int(meta["total"])
    # Fallback: if results empty, 0
    return int(meta.get("total") or 0)


def fetch_slice(
    client: httpx.Client,
    conn: sqlite3.Connection,
    base: str,
    filters: dict,
    limit_total: Optional[int],
) -> list[dict]:
    count = count_awards(client, conn, base, filters)
    print(f"  slice count={count} filters={filters.get('time_period')}")
    if count >= HARD_CAP:
        raise RuntimeError(
            f"Slice would hit silent truncation cap ({HARD_CAP}). "
            "Narrow agency/NAICS/month further."
        )
    rows: list[dict] = []
    page = 1
    while True:
        if limit_total is not None and len(rows) >= limit_total:
            break
        payload = {
            "filters": filters,
            "fields": [
                "Award ID",
                "Recipient Name",
                "Recipient UEI",
                "Award Amount",
                "Awarding Agency",
                "Start Date",
                "NAICS Code",
                "Type of Set Aside",
                "Place of Performance State Code",
                "recipient_id",
            ],
            "limit": PAGE_LIMIT,
            "page": page,
        }
        data = post_json(client, conn, base, "/api/v2/search/spending_by_award/", payload)
        results = data.get("results") or []
        if not results:
            break
        rows.extend(results)
        meta = data.get("page_metadata") or {}
        if not meta.get("hasNext"):
            break
        page += 1
        if page * PAGE_LIMIT > HARD_CAP:
            raise RuntimeError("Paging exceeded hard cap unexpectedly")
    if limit_total is not None:
        rows = rows[:limit_total]
    return rows


def map_row(raw: dict) -> dict[str, Any]:
    set_aside = (raw.get("Type of Set Aside") or "none") or "none"
    return {
        "recipient_name": raw.get("Recipient Name") or "",
        "uei": raw.get("Recipient UEI") or "",
        "parent_company": "",
        "naics_code": str(raw.get("NAICS Code") or ""),
        "award_id": str(raw.get("Award ID") or ""),
        "agency": raw.get("Awarding Agency") or "",
        "award_amount_usd": raw.get("Award Amount") or 0,
        "award_date": raw.get("Start Date") or "",
        "set_aside_type": set_aside,
        "claimed_size_standard_usd": "",
        "reported_revenue_usd": "",
        "reported_employees": "",
        "hubzone_flag": "",
        "veteran_owned_flag": "",
        "service_disabled_veteran_flag": "",
        "place_of_performance_state": raw.get("Place of Performance State Code") or "",
        "hq_state": "",
        "subcontractor_share_pct": "",
        "product_origin_country": "",
        "buy_american_certified": "",
        "cmmc_level_claimed": "",
        "cmmc_evidence_flag": "",
        "excluded_flag": "",
        "registration_lapsed_flag": "",
        "mentor_protege_flag": "",
        "joint_venture_flag": "",
        "size_averaging_ok_flag": "",
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch USASpending awards into canonical CSV")
    p.add_argument("--start", required=True, help="YYYY-MM-DD")
    p.add_argument("--end", required=True, help="YYYY-MM-DD")
    p.add_argument("--agency", default=None, help="Awarding agency name filter")
    p.add_argument("--naics", default=None, help="NAICS code filter")
    p.add_argument("--out", required=True, help="Output CSV path")
    p.add_argument("--cache", default="runs/usaspending_cache.db")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--base-url", default=DEFAULT_BASE)
    args = p.parse_args(argv)

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    conn = _cache_conn(Path(args.cache))
    out_rows: list[dict] = []

    with httpx.Client(timeout=60.0) as client:
        for s, e in month_slices(start, end):
            filters: dict[str, Any] = {
                "award_type_codes": ["A", "B", "C", "D"],
                "time_period": [{"start_date": s, "end_date": e}],
            }
            if args.agency:
                filters["agencies"] = [
                    {"type": "awarding", "tier": "toptier", "name": args.agency}
                ]
            if args.naics:
                filters["naics_codes"] = [args.naics]
            remaining = None if args.limit is None else max(0, args.limit - len(out_rows))
            if remaining == 0:
                break
            raw_rows = fetch_slice(client, conn, args.base_url, filters, remaining)
            for raw in raw_rows:
                mapped = map_row(raw)
                if mapped["uei"]:
                    out_rows.append(mapped)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=HEADERS_OUT)
        w.writeheader()
        w.writerows(out_rows)
    print(f"Wrote {len(out_rows)} rows to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
