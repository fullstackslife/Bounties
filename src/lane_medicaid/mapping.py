"""Map CMS / provider payment CSV columns onto the canonical BADGE schema."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

logger = logging.getLogger(__name__)

# Canonical fields required by the pipeline.
CANONICAL_FIELDS = [
    "npi",
    "provider_name",
    "specialty",
    "state",
    "hcpcs",
    "hcpcs_description",
    "beneficiaries",
    "services",
    "units",
    "submitted_charges",
    "total_payment",
    "payment_year",
]

# Optional enrichment / entity fields that may appear in CSV.
OPTIONAL_FIELDS = [
    "entity_type",
    "taxonomy",
    "practice_address",
    "staff_count",
    "location_count",
    "review_count",
]

# Columns that look like patient / beneficiary identifiers - refuse them.
PATIENT_ID_PATTERNS = [
    re.compile(r"patient", re.I),
    re.compile(r"beneficiary.?id", re.I),
    re.compile(r"bene.?id", re.I),
    re.compile(r"\bssn\b", re.I),
    re.compile(r"social.?security", re.I),
    re.compile(r"member.?id", re.I),
    re.compile(r"mrn", re.I),
    re.compile(r"date.?of.?birth", re.I),
    re.compile(r"\bdob\b", re.I),
]

# Known CMS Physician & Other Practitioners by Provider and Service aliases.
COLUMN_ALIASES: dict[str, list[str]] = {
    "npi": ["npi", "national provider identifier", "provider npi"],
    "provider_name": [
        "rndrng_npi",  # sometimes only NPI; name built separately
        "rndrng_prvdr_last_org_name",
        "rndrng_prvdr_first_name",
        "provider_name",
        "provider name",
        "nppes_provider_last_org_name",
        "nppes_provider_first_name",
        "prvdr_org_name",
        "org_name",
        "last_name",
        "first_name",
    ],
    "specialty": [
        "rndrng_prvdr_type",
        "provider_type",
        "specialty",
        "nppes_provider_specialty",
        "prvdr_spclty",
        "taxonomy",
        "provider specialty",
    ],
    "state": [
        "rndrng_prvdr_state_abrvtn",
        "nppes_provider_state",
        "state",
        "prvdr_state",
        "provider_state",
    ],
    "hcpcs": ["hcpcs_cd", "hcpcs", "hcpcs_code", "procedure_code"],
    "hcpcs_description": [
        "hcpcs_desc",
        "hcpcs_description",
        "hcpcs_drug_indicator",
        "procedure_description",
    ],
    "beneficiaries": [
        "tot_benes",
        "bene_unique_cnt",
        "beneficiaries",
        "number_of_beneficiaries",
        "bene_cnt",
    ],
    "services": [
        "tot_srvcs",
        "line_srvc_cnt",
        "services",
        "number_of_services",
        "srvc_cnt",
    ],
    "units": [
        "tot_srvcs",
        "line_srvc_cnt",
        "units",
        "service_units",
        "number_of_services",
    ],
    "submitted_charges": [
        "avg_sbmtd_chrg",
        "average_submitted_charge_amount",
        "submitted_charges",
        "tot_sbmtd_chrg",
        "total_submitted_charges",
    ],
    "total_payment": [
        "tot_mdcr_pymt_amt",
        "average_medicare_payment_amt",
        "total_payment",
        "medicare_payment",
        "mdcr_pymt_amt",
        "tot_mdcr_alowd_amt",
        "total_medicare_payment",
        "medicaid_payment",
        "government_payment",
    ],
    "payment_year": ["year", "payment_year", "data_year", "rptg_prd"],
    "entity_type": ["entity_type", "nppes_entity_code", "enumeration_type"],
    "taxonomy": ["taxonomy", "provider_taxonomy", "healthcare_provider_taxonomy_code_1"],
    "practice_address": ["practice_address", "address", "provider_street_address"],
    "staff_count": ["staff_count", "staff", "fte_staff"],
    "location_count": ["location_count", "locations", "site_count"],
    "review_count": ["review_count", "reviews"],
}


def _norm(col: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", col.strip().lower()).strip("_")


@dataclass
class ColumnMapping:
    mapping: dict[str, str] = field(default_factory=dict)  # canonical -> source col
    unmapped: list[str] = field(default_factory=list)
    refused_patient_cols: list[str] = field(default_factory=list)
    name_parts: dict[str, str] = field(default_factory=dict)  # first/last source cols


def is_patient_identifier_column(col: str) -> bool:
    return any(p.search(col) for p in PATIENT_ID_PATTERNS)


def build_mapping(headers: Iterable[str]) -> ColumnMapping:
    headers_list = list(headers)
    norm_to_orig = {_norm(h): h for h in headers_list}
    result = ColumnMapping()

    for h in headers_list:
        if is_patient_identifier_column(h):
            result.refused_patient_cols.append(h)
            logger.warning("Refusing patient-identifier column: %s", h)

    used_sources: set[str] = set(result.refused_patient_cols)

    # Special handling for CMS first/last name split.
    last_aliases = {
        "rndrng_prvdr_last_org_name",
        "nppes_provider_last_org_name",
        "last_name",
        "prvdr_last_name",
    }
    first_aliases = {
        "rndrng_prvdr_first_name",
        "nppes_provider_first_name",
        "first_name",
        "prvdr_first_name",
    }
    for alias in last_aliases:
        if alias in norm_to_orig and norm_to_orig[alias] not in used_sources:
            result.name_parts["last"] = norm_to_orig[alias]
            break
    for alias in first_aliases:
        if alias in norm_to_orig and norm_to_orig[alias] not in used_sources:
            result.name_parts["first"] = norm_to_orig[alias]
            break

    for canonical, aliases in COLUMN_ALIASES.items():
        if canonical == "provider_name" and result.name_parts:
            # Prefer composing from first/last when available.
            continue
        for alias in aliases:
            if alias in norm_to_orig:
                src = norm_to_orig[alias]
                if src in used_sources and canonical not in ("units", "services"):
                    continue
                if src in result.refused_patient_cols:
                    continue
                result.mapping[canonical] = src
                used_sources.add(src)
                break

    if "provider_name" not in result.mapping and result.name_parts:
        # Mark synthetic composition.
        result.mapping["provider_name"] = "__composed_name__"

    mapped_sources = set(result.mapping.values()) | set(result.name_parts.values())
    for h in headers_list:
        if h in result.refused_patient_cols:
            continue
        if h not in mapped_sources and h != "__composed_name__":
            result.unmapped.append(h)

    if result.unmapped:
        logger.info("Unmapped columns: %s", ", ".join(result.unmapped))
    if result.refused_patient_cols:
        logger.warning(
            "Refused patient-identifier columns: %s",
            ", ".join(result.refused_patient_cols),
        )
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


def _to_int(val: Any) -> Optional[int]:
    f = _to_float(val)
    if f is None:
        return None
    return int(f)


def normalize_row(
    row: dict[str, Any],
    colmap: ColumnMapping,
    default_year: Optional[int] = None,
) -> Optional[dict[str, Any]]:
    """Map a raw CSV row to canonical fields. Returns None if NPI missing."""

    def get(canonical: str) -> Any:
        src = colmap.mapping.get(canonical)
        if not src or src == "__composed_name__":
            return None
        return row.get(src)

    npi_raw = get("npi")
    if npi_raw is None or str(npi_raw).strip() == "":
        return None
    npi = re.sub(r"\D", "", str(npi_raw))
    if len(npi) != 10:
        # Still keep synthetic / short NPIs for sample data if numeric-ish.
        npi = str(npi_raw).strip()

    if colmap.mapping.get("provider_name") == "__composed_name__":
        last = str(row.get(colmap.name_parts.get("last", ""), "") or "").strip()
        first = str(row.get(colmap.name_parts.get("first", ""), "") or "").strip()
        name = f"{last}, {first}".strip(", ").strip() or last or first or npi
    else:
        name = str(get("provider_name") or "").strip() or npi

    services = _to_float(get("services"))
    units = _to_float(get("units"))
    if units is None:
        units = services
    if services is None:
        services = units

    submitted = _to_float(get("submitted_charges"))
    payment = _to_float(get("total_payment"))
    # CMS often stores average charges; if avg_sbmtd_chrg style, multiply by services.
    # Detect via source column name.
    src_charge = colmap.mapping.get("submitted_charges", "")
    src_pay = colmap.mapping.get("total_payment", "")
    if submitted is not None and services and "avg" in _norm(src_charge):
        submitted = submitted * services
    if payment is not None and services and "average" in _norm(src_pay):
        payment = payment * services

    year = _to_int(get("payment_year")) or default_year

    out: dict[str, Any] = {
        "npi": npi,
        "provider_name": name,
        "specialty": str(get("specialty") or "Unknown").strip() or "Unknown",
        "state": str(get("state") or "XX").strip().upper()[:2] or "XX",
        "hcpcs": str(get("hcpcs") or "").strip().upper(),
        "hcpcs_description": str(get("hcpcs_description") or "").strip(),
        "beneficiaries": _to_float(get("beneficiaries")) or 0.0,
        "services": services or 0.0,
        "units": units or 0.0,
        "submitted_charges": submitted or 0.0,
        "total_payment": payment or 0.0,
        "payment_year": year,
        "entity_type": _norm_entity(get("entity_type")),
        "taxonomy": _optional_str(get("taxonomy")),
        "practice_address": _optional_str(get("practice_address")),
        "staff_count": _to_float(get("staff_count")),
        "location_count": _to_float(get("location_count")),
        "review_count": _to_float(get("review_count")),
    }
    return out


def _optional_str(val: Any) -> Optional[str]:
    if val is None:
        return None
    s = str(val).strip()
    return s or None


def _norm_entity(val: Any) -> Optional[str]:
    if val is None:
        return None
    s = str(val).strip().lower()
    if s in {"1", "i", "individual", "npi-1", "npi1"}:
        return "individual"
    if s in {"2", "o", "organization", "org", "group", "npi-2", "npi2"}:
        return "organization"
    return s or None
