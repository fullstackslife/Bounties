"""NPPES NPI Registry client: public API, rate-limited, SQLite-cached."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from src.common.db import connect, fetch_one, init_db


DEFAULT_NPPES_URL = "https://npiregistry.cms.hhs.gov/api/"


class NPPESClient:
    def __init__(
        self,
        cache_db_path: str,
        base_url: Optional[str] = None,
        rate_limit_per_second: float = 2.0,
    ):
        self.base_url = (base_url or os.getenv("NPPES_BASE_URL") or DEFAULT_NPPES_URL).rstrip("/") + "/"
        self.rate_limit = float(
            os.getenv("NPPES_RATE_LIMIT_PER_SECOND") or rate_limit_per_second
        )
        self._last_call = 0.0
        self.conn = connect(cache_db_path)
        init_db(self.conn)

    def _throttle(self) -> None:
        if self.rate_limit <= 0:
            return
        min_interval = 1.0 / self.rate_limit
        elapsed = time.monotonic() - self._last_call
        if elapsed < min_interval:
            time.sleep(min_interval - elapsed)
        self._last_call = time.monotonic()

    def get(self, npi: str, use_cache: bool = True) -> Optional[dict[str, Any]]:
        npi = str(npi).strip()
        if use_cache:
            row = fetch_one(
                self.conn,
                "SELECT response_json FROM nppes_cache WHERE npi = ?",
                (npi,),
            )
            if row and row["response_json"]:
                return json.loads(row["response_json"])

        self._throttle()
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.get(
                    self.base_url,
                    params={"number": npi, "version": "2.1"},
                )
                resp.raise_for_status()
                data = resp.json()
        except Exception:
            return None

        self.conn.execute(
            """
            INSERT INTO nppes_cache (npi, fetched_at, response_json)
            VALUES (?, ?, ?)
            ON CONFLICT(npi) DO UPDATE SET
                fetched_at = excluded.fetched_at,
                response_json = excluded.response_json
            """,
            (npi, datetime.now(timezone.utc).isoformat(), json.dumps(data)),
        )
        self.conn.commit()
        return data

    def enrich(self, npi: str) -> dict[str, Any]:
        """Return normalized enrichment fields from NPPES (or unknowns)."""
        result = {
            "entity_type": "unknown",
            "taxonomy": "unknown",
            "practice_address": "unknown",
            "nppes_raw": None,
        }
        data = self.get(npi)
        if not data:
            return result
        results = data.get("results") or []
        if not results:
            return result
        rec = results[0]
        enum = (rec.get("enumeration_type") or "").upper()
        if enum == "NPI-1":
            result["entity_type"] = "individual"
        elif enum == "NPI-2":
            result["entity_type"] = "organization"
        taxonomies = rec.get("taxonomies") or []
        if taxonomies:
            primary = next((t for t in taxonomies if t.get("primary")), taxonomies[0])
            result["taxonomy"] = primary.get("desc") or primary.get("code") or "unknown"
        addresses = rec.get("addresses") or []
        loc = next((a for a in addresses if a.get("address_purpose") == "LOCATION"), None)
        loc = loc or (addresses[0] if addresses else None)
        if loc:
            parts = [
                loc.get("address_1") or "",
                loc.get("city") or "",
                loc.get("state") or "",
                loc.get("postal_code") or "",
            ]
            result["practice_address"] = ", ".join(p for p in parts if p) or "unknown"
        result["nppes_raw"] = rec
        return result

    def close(self) -> None:
        self.conn.close()
