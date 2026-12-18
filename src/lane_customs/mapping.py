"""Map BOL / manifest CSV columns to canonical BADGE customs schema."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

logger = logging.getLogger(__name__)

CANONICAL_FIELDS = [
    "importer_id",
    "importer_name",
    "bill_of_lading",
    "shipper",
    "consignee",
    "notify_party",
    "cargo_description",
    "weight_kg",
    "quantity",
    "unit",
    "port_of_lading",
    "port_of_discharge",
    "export_country",
    "arrival_date",
    "container_count",
    "manufacturer_name",
    "manufacturer_country",
    "hs_code",
    "declared_value_usd",
    "carrier_shorthand_flag",
]

# Entered value / duty are NOT public manifest fields - do not invent them.
REFUSED_PUBLIC_INVENTIONS = {
    "entered_value",
    "entered_value_usd",
    "duty",
    "duty_amount",
    "duty_usd",
    "duties",
    "estimated_duty",
}

PERSONAL_ID_PATTERNS = [
    re.compile(r"\bssn\b", re.I),
    re.compile(r"social.?security", re.I),
    re.compile(r"date.?of.?birth", re.I),
    re.compile(r"\bdob\b", re.I),
    re.compile(r"home.?address", re.I),
    re.compile(r"personal.?email", re.I),
]

MASKED_PATTERNS = [
    re.compile(r"^\*+$"),
    re.compile(r"^x+$", re.I),
    re.compile(r"^\[?\s*masked\s*\]?$", re.I),
    re.compile(r"^\[?\s*redacted\s*\]?$", re.I),
    re.compile(r"^confidential$", re.I),
    re.compile(r"^n/?a$", re.I),
]

COLUMN_ALIASES: dict[str, list[str]] = {
    "importer_id": ["importer_id", "importer", "consignee_id", "importer_code"],
    "importer_name": ["importer_name", "importer_legal_name"],
    "bill_of_lading": ["bill_of_lading", "bol", "bl_number", "b_l", "master_bol"],
    "shipper": ["shipper", "shipper_name", "exporter", "exporter_name"],
    "consignee": ["consignee", "consignee_name", "importer_of_record"],
    "notify_party": ["notify_party", "notify", "notify_name"],
    "cargo_description": [
        "cargo_description",
        "description",
        "goods_description",
        "commodity_description",
        "product_description",
    ],
    "weight_kg": ["weight_kg", "weight", "gross_weight_kg", "gross_weight"],
    "quantity": ["quantity", "qty", "piece_count", "packages"],
    "unit": ["unit", "unit_of_measure", "uom", "package_unit"],
    "port_of_lading": ["port_of_lading", "port_lading", "load_port", "pol"],
    "port_of_discharge": ["port_of_discharge", "port_discharge", "discharge_port", "pod"],
    "export_country": [
        "export_country",
        "country_of_export",
        "country_of_lading",
        "origin_country",
        "ship_from_country",
    ],
    "arrival_date": ["arrival_date", "arrival", "eta", "discharge_date"],
    "container_count": ["container_count", "containers", "cntr_count", "teu"],
    "manufacturer_name": ["manufacturer_name", "manufacturer", "maker_name"],
    "manufacturer_country": ["manufacturer_country", "mfr_country", "country_of_manufacture"],
    "hs_code": ["hs_code", "hts_code", "harmonized_code", "tariff_code"],
    "declared_value_usd": ["declared_value_usd", "declared_value"],
    "carrier_shorthand_flag": ["carrier_shorthand_flag", "carrier_shorthand", "shorthand_flag"],
}


def _norm(col: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", col.strip().lower()).strip("_")


@dataclass
class ColumnMapping:
    mapping: dict[str, str] = field(default_factory=dict)
    unmapped: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)


def is_personal_column(col: str) -> bool:
    return any(p.search(col) for p in PERSONAL_ID_PATTERNS)


def is_masked_value(val: Any) -> bool:
    if val is None:
        return False
    s = str(val).strip()
    if not s:
        return False
    return any(p.match(s) for p in MASKED_PATTERNS) or ("*" in s and len(re.sub(r"[^*\s]", "", s)) >= 3)


def build_mapping(headers: Iterable[str]) -> ColumnMapping:
    headers_list = list(headers)
    norm_to_orig = {_norm(h): h for h in headers_list}
    result = ColumnMapping()
    used: set[str] = set()
    for h in headers_list:
        nh = _norm(h)
        if is_personal_column(h) or nh in REFUSED_PUBLIC_INVENTIONS:
            result.refused.append(h)
            used.add(h)
            logger.warning("Refusing personal-data or non-public customs column: %s", h)
    for canonical, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in norm_to_orig and norm_to_orig[alias] not in used:
                result.mapping[canonical] = norm_to_orig[alias]
                used.add(norm_to_orig[alias])
                break
    for h in headers_list:
        if h not in used:
            result.unmapped.append(h)
    if result.unmapped:
        logger.info("Unmapped columns: %s", ", ".join(result.unmapped))
    return result


def _to_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip().replace(",", "").replace("$", "")
    if s == "" or s.upper() in {"NA", "NULL", "NONE", "."}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _to_bool_int(val: Any) -> Optional[int]:
    if val is None or str(val).strip() == "":
        return None
    s = str(val).strip().lower()
    if s in {"1", "true", "t", "yes", "y"}:
        return 1
    if s in {"0", "false", "f", "no", "n"}:
        return 0
    return None


def _country_from_port(port: Any) -> Optional[str]:
    if port is None:
        return None
    s = str(port).strip()
    if not s:
        return None
    m = re.search(r"[,/\s]([A-Za-z]{2})\s*$", s)
    if m:
        return m.group(1).upper()
    return None


def _slug_id(name: str) -> str:
    token = re.sub(r"[^A-Za-z0-9]+", "", (name or "").upper())[:24]
    return token or "UNKNOWN"


def normalize_row(row: dict[str, Any], colmap: ColumnMapping) -> Optional[dict[str, Any]]:
    def get(canonical: str) -> Any:
        src = colmap.mapping.get(canonical)
        return row.get(src) if src else None

    consignee_raw = get("consignee")
    consignee = str(consignee_raw).strip() if consignee_raw is not None else ""
    # Masked consignees stay masked - do not invent a clear name.
    if is_masked_value(consignee):
        consignee_display = consignee
    else:
        consignee_display = consignee

    importer_id = str(get("importer_id") or "").strip().upper()
    importer_name = str(get("importer_name") or "").strip()
    if not importer_id:
        if consignee_display and not is_masked_value(consignee_display):
            importer_id = "IMP_" + _slug_id(consignee_display)
            if not importer_name:
                importer_name = consignee_display
        else:
            bol = str(get("bill_of_lading") or "").strip()
            shipper = str(get("shipper") or "").strip()
            if bol:
                importer_id = "IMP_" + _slug_id(bol)
            elif shipper:
                importer_id = "IMP_" + _slug_id(shipper)
            else:
                return None
            if not importer_name:
                importer_name = consignee_display or shipper or importer_id
    if not importer_name:
        importer_name = consignee_display or importer_id

    port_lading = str(get("port_of_lading") or "").strip() or None
    export_country = str(get("export_country") or "").strip().upper() or None
    if not export_country:
        export_country = _country_from_port(port_lading)

    # declared_value_usd is optional enrichment - absent by default (None).
    declared = _to_float(get("declared_value_usd"))

    return {
        "importer_id": importer_id,
        "importer_name": importer_name,
        "bill_of_lading": str(get("bill_of_lading") or "").strip() or None,
        "shipper": str(get("shipper") or "").strip() or None,
        "consignee": consignee_display or None,
        "notify_party": (str(get("notify_party")).strip() if get("notify_party") else None) or None,
        "cargo_description": str(get("cargo_description") or "").strip() or None,
        "weight_kg": _to_float(get("weight_kg")),
        "quantity": _to_float(get("quantity")),
        "unit": str(get("unit") or "").strip() or None,
        "port_of_lading": port_lading,
        "port_of_discharge": str(get("port_of_discharge") or "").strip() or None,
        "export_country": export_country,
        "arrival_date": str(get("arrival_date") or "").strip() or None,
        "container_count": _to_float(get("container_count")),
        "manufacturer_name": (
            str(get("manufacturer_name")).strip() if get("manufacturer_name") else None
        )
        or None,
        "manufacturer_country": (
            str(get("manufacturer_country")).strip().upper() if get("manufacturer_country") else None
        )
        or None,
        "hs_code": str(get("hs_code") or "").strip() or None,
        "declared_value_usd": declared,
        "carrier_shorthand_flag": _to_bool_int(get("carrier_shorthand_flag")),
    }
