"""Map procurement award CSV columns to canonical BADGE procurement schema."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

logger = logging.getLogger(__name__)

CANONICAL_FIELDS = [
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

PERSONAL_ID_PATTERNS = [
    re.compile(r"\bssn\b", re.I),
    re.compile(r"social.?security", re.I),
    re.compile(r"date.?of.?birth", re.I),
    re.compile(r"\bdob\b", re.I),
    re.compile(r"home.?address", re.I),
    re.compile(r"personal.?email", re.I),
]

COLUMN_ALIASES: dict[str, list[str]] = {
    "recipient_name": ["recipient_name", "recipient", "vendor_name", "awardee_name"],
    "uei": ["uei", "recipient_uei", "unique_entity_id", "recipient_unique_id"],
    "parent_company": ["parent_company", "ultimate_parent_name", "parent_name"],
    "naics_code": ["naics_code", "naics", "naics_description_code"],
    "award_id": ["award_id", "award_piid", "piid", "fain", "generated_unique_award_id"],
    "agency": ["agency", "awarding_agency_name", "funding_agency_name", "awarding_agency"],
    "award_amount_usd": [
        "award_amount_usd",
        "award_amount",
        "total_obligation",
        "obligated_amount",
        "current_total_value_of_award",
    ],
    "award_date": ["award_date", "action_date", "start_date", "period_of_performance_start_date"],
    "set_aside_type": ["set_aside_type", "type_set_aside", "set_aside", "type_of_set_aside"],
    "claimed_size_standard_usd": ["claimed_size_standard_usd", "size_standard"],
    "reported_revenue_usd": ["reported_revenue_usd", "revenue", "annual_revenue"],
    "reported_employees": ["reported_employees", "employees", "number_of_employees"],
    "hubzone_flag": ["hubzone_flag", "hubzone"],
    "veteran_owned_flag": ["veteran_owned_flag", "veteran_owned"],
    "service_disabled_veteran_flag": [
        "service_disabled_veteran_flag",
        "sdvosb",
        "service_disabled_veteran_owned",
    ],
    "place_of_performance_state": ["place_of_performance_state", "pop_state"],
    "hq_state": ["hq_state", "recipient_state", "state"],
    "subcontractor_share_pct": ["subcontractor_share_pct", "subaward_share_pct", "sub_share_pct"],
    "product_origin_country": ["product_origin_country", "country_of_origin", "origin_country"],
    "buy_american_certified": ["buy_american_certified", "buy_american"],
    "cmmc_level_claimed": ["cmmc_level_claimed", "cmmc_level"],
    "cmmc_evidence_flag": ["cmmc_evidence_flag", "cmmc_evidence"],
    "excluded_flag": ["excluded_flag", "sam_excluded", "excluded"],
    "registration_lapsed_flag": ["registration_lapsed_flag", "sam_lapsed"],
    "mentor_protege_flag": ["mentor_protege_flag", "mentor_protege"],
    "joint_venture_flag": ["joint_venture_flag", "joint_venture"],
    "size_averaging_ok_flag": ["size_averaging_ok_flag", "size_averaging_ok"],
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


def build_mapping(headers: Iterable[str]) -> ColumnMapping:
    headers_list = list(headers)
    norm_to_orig = {_norm(h): h for h in headers_list}
    result = ColumnMapping()
    used: set[str] = set()
    for h in headers_list:
        if is_personal_column(h):
            result.refused.append(h)
            used.add(h)
            logger.warning("Refusing personal-data column: %s", h)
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
    s = str(val).strip().replace(",", "").replace("$", "").replace("%", "")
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


def _norm_set_aside(val: Any) -> str:
    if val is None or str(val).strip() == "":
        return "none"
    s = _norm(str(val))
    aliases = {
        "none": "none",
        "no_set_aside": "none",
        "small_business": "small_business",
        "sb": "small_business",
        "sba": "small_business",
        "hubzone": "hubzone",
        "sdvosb": "sdvosb",
        "service_disabled_veteran_owned_small_business": "sdvosb",
        "8a": "8a",
        "8_a": "8a",
        "wosb": "wosb",
        "women_owned_small_business": "wosb",
    }
    return aliases.get(s, s)


def normalize_row(row: dict[str, Any], colmap: ColumnMapping) -> Optional[dict[str, Any]]:
    def get(canonical: str) -> Any:
        src = colmap.mapping.get(canonical)
        return row.get(src) if src else None

    uei = str(get("uei") or "").strip().upper()
    if not uei:
        return None
    name = str(get("recipient_name") or "").strip() or uei
    return {
        "uei": uei,
        "recipient_name": name,
        "parent_company": (str(get("parent_company")).strip() if get("parent_company") else None) or None,
        "naics_code": str(get("naics_code") or "").strip(),
        "award_id": str(get("award_id") or "").strip(),
        "agency": str(get("agency") or "").strip() or "Unknown",
        "award_amount_usd": _to_float(get("award_amount_usd")) or 0.0,
        "award_date": str(get("award_date") or "").strip() or None,
        "set_aside_type": _norm_set_aside(get("set_aside_type")),
        "claimed_size_standard_usd": _to_float(get("claimed_size_standard_usd")),
        "reported_revenue_usd": _to_float(get("reported_revenue_usd")),
        "reported_employees": _to_float(get("reported_employees")),
        "hubzone_flag": _to_bool_int(get("hubzone_flag")),
        "veteran_owned_flag": _to_bool_int(get("veteran_owned_flag")),
        "service_disabled_veteran_flag": _to_bool_int(get("service_disabled_veteran_flag")),
        "place_of_performance_state": str(get("place_of_performance_state") or "").strip().upper()[:2] or None,
        "hq_state": str(get("hq_state") or "").strip().upper()[:2] or None,
        "subcontractor_share_pct": _to_float(get("subcontractor_share_pct")),
        "product_origin_country": (
            str(get("product_origin_country")).strip().upper() if get("product_origin_country") else None
        ),
        "buy_american_certified": _to_bool_int(get("buy_american_certified")),
        "cmmc_level_claimed": _to_float(get("cmmc_level_claimed")),
        "cmmc_evidence_flag": _to_bool_int(get("cmmc_evidence_flag")),
        "excluded_flag": _to_bool_int(get("excluded_flag")),
        "registration_lapsed_flag": _to_bool_int(get("registration_lapsed_flag")),
        "mentor_protege_flag": _to_bool_int(get("mentor_protege_flag")),
        "joint_venture_flag": _to_bool_int(get("joint_venture_flag")),
        "size_averaging_ok_flag": _to_bool_int(get("size_averaging_ok_flag")),
    }
