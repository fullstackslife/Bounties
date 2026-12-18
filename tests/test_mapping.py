"""Mapping and patient-column refusal tests."""

from src.lane_medicaid.mapping import build_mapping, is_patient_identifier_column, normalize_row


def test_refuses_patient_identifier_columns():
    headers = ["npi", "provider_name", "patient_id", "ssn", "hcpcs", "tot_benes", "tot_srvcs", "state"]
    colmap = build_mapping(headers)
    assert "patient_id" in colmap.refused_patient_cols
    assert "ssn" in colmap.refused_patient_cols
    assert is_patient_identifier_column("beneficiary_id")


def test_maps_synthetic_headers():
    headers = [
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
    colmap = build_mapping(headers)
    assert colmap.mapping["npi"] == "npi"
    assert colmap.mapping["total_payment"] == "total_payment"
    row = normalize_row(
        {
            "npi": "1999000001",
            "provider_name": "Test, Doc",
            "specialty": "Internal Medicine",
            "state": "TX",
            "hcpcs": "99214",
            "hcpcs_description": "visit",
            "beneficiaries": "10",
            "services": "20",
            "units": "20",
            "submitted_charges": "1000",
            "total_payment": "500",
            "payment_year": "2022",
        },
        colmap,
    )
    assert row is not None
    assert row["npi"] == "1999000001"
    assert row["total_payment"] == 500.0
