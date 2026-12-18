"""USASpending slice partitioning - mocked, no live network."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from scripts import fetch_usaspending as usa


class FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        return None

    def json(self):
        return self._data


def test_month_slices_partition():
    slices = usa.month_slices(
        usa.date.fromisoformat("2023-01-15"),
        usa.date.fromisoformat("2023-03-10"),
    )
    assert slices[0][0] == "2023-01-15"
    assert slices[0][1] == "2023-01-31"
    assert slices[-1][0] == "2023-03-01"
    assert slices[-1][1] == "2023-03-10"
    assert len(slices) == 3


def test_slice_refuses_silent_10000_truncation(tmp_path, monkeypatch):
    cache = tmp_path / "cache.db"
    conn = usa._cache_conn(cache)

    def fake_post(url, json=None):
        # Count-like first page reports total at hard cap
        return FakeResponse(
            {
                "results": [{"Award ID": "X"}],
                "page_metadata": {"total": 10000, "hasNext": True},
            }
        )

    client = MagicMock()
    client.post.side_effect = fake_post
    with pytest.raises(RuntimeError, match="silent truncation"):
        usa.fetch_slice(
            client,
            conn,
            "https://api.usaspending.gov",
            {"award_type_codes": ["A"], "time_period": [{"start_date": "2023-01-01", "end_date": "2023-01-31"}]},
            limit_total=None,
        )


def test_fetch_slice_pages_under_cap(tmp_path):
    cache = tmp_path / "cache.db"
    conn = usa._cache_conn(cache)
    pages = {
        1: {
            "results": [{"Award ID": f"A{i}", "Recipient UEI": f"U{i}", "Recipient Name": "N"} for i in range(3)],
            "page_metadata": {"total": 5, "hasNext": True},
        },
        2: {
            "results": [
                {"Award ID": "A3", "Recipient UEI": "U3", "Recipient Name": "N"},
                {"Award ID": "A4", "Recipient UEI": "U4", "Recipient Name": "N"},
            ],
            "page_metadata": {"total": 5, "hasNext": False},
        },
    }

    def fake_post(url, json=None):
        payload = json or {}
        # count_awards uses limit=1; treat that as a count probe
        if payload.get("limit") == 1:
            return FakeResponse({"results": [{"Award ID": "A0"}], "page_metadata": {"total": 5, "hasNext": True}})
        page = payload.get("page", 1)
        return FakeResponse(pages[page])

    client = MagicMock()
    client.post.side_effect = fake_post
    rows = usa.fetch_slice(
        client,
        conn,
        "https://api.usaspending.gov",
        {"award_type_codes": ["A"], "time_period": [{"start_date": "2023-01-01", "end_date": "2023-01-31"}]},
        limit_total=None,
    )
    assert len(rows) == 5
