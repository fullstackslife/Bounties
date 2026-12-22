"""Static demo export tests - synthetic only, no network, no secrets."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from src.export_static import DEMO_BANNER, export_site

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def site_dir(tmp_path_factory):
    for key in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "SAM_API_KEY"):
        os.environ.pop(key, None)
    out = tmp_path_factory.mktemp("site")
    export_site(out)
    return out


def test_export_completes_rules_only(site_dir):
    assert (site_dir / "index.html").exists()
    assert (site_dir / "data.json").exists()
    assert (site_dir / ".nojekyll").exists()
    data = json.loads((site_dir / "data.json").read_text(encoding="utf-8"))
    assert data["banner"] == DEMO_BANNER
    for lane in ("medicaid", "procurement", "customs"):
        assert lane in data["lanes"]
        assert "synthetic" in data["lanes"][lane]["sample"].lower()
        assert (site_dir / lane / "index.html").exists()


def test_every_html_has_banner(site_dir):
    htmls = list(site_dir.rglob("*.html"))
    assert htmls
    for path in htmls:
        text = path.read_text(encoding="utf-8")
        assert DEMO_BANNER in text
        assert "—" not in text
        assert "–" not in text


def test_case_pages_trace_to_synthetic_sample(site_dir):
    data = json.loads((site_dir / "data.json").read_text(encoding="utf-8"))
    for lane, meta in data["lanes"].items():
        assert "synthetic" in meta["sample"].lower()
        cases_root = site_dir / lane / "cases"
        if not cases_root.exists():
            continue
        for case_index in cases_root.glob("*/index.html"):
            text = case_index.read_text(encoding="utf-8")
            assert "synthetic" in text.lower() or meta["sample"] in text


def test_no_db_env_or_run_casejson_copied(site_dir):
    forbidden_suffixes = {".db", ".sqlite", ".sqlite3", ".env"}
    for path in site_dir.rglob("*"):
        if path.is_file():
            assert path.suffix.lower() not in forbidden_suffixes
            # case.json from runs must not be copied; HTML only
            assert path.name != "case.json"
            assert path.name != ".env"


def test_index_links_resolve(site_dir):
    index = (site_dir / "index.html").read_text(encoding="utf-8")
    # Relative lane links
    for href in ["./medicaid/index.html", "./procurement/index.html", "./customs/index.html"]:
        assert href in index
        target = (site_dir / href.replace("./", "")).resolve()
        assert target.exists()
        assert site_dir.resolve() in target.parents or target.parent == site_dir.resolve()


def test_refuses_nonsynthetic_filename(tmp_path, monkeypatch):
    from src import export_static as es

    monkeypatch.setitem(
        es.LANES,
        "medicaid",
        {
            "title": "x",
            "sample": ROOT / "data" / "not_allowed.csv",
            "runner": "medicaid",
        },
    )
    with pytest.raises(SystemExit, match="non-synthetic"):
        es.export_site(tmp_path / "bad_site")


def test_lanes_only_point_at_synthetic_samples():
    from src import export_static as es

    data_dir = (ROOT / "data").resolve()
    for lane, meta in es.LANES.items():
        sample = Path(meta["sample"]).resolve()
        assert sample.parent == data_dir, lane
        assert sample.name.startswith("sample_") and sample.name.endswith("_synthetic.csv"), lane
        assert sample.exists(), lane


@pytest.mark.parametrize(
    "bad_path",
    [
        ROOT / "cases" / "1999000001_SYNTHETIC" / "synthetic.csv",
        ROOT / "cases_customs" / "CUSTIMP0001_SYNTHETIC" / "synthetic.csv",
        ROOT / "cases_procurement" / "SYNTHUEI0001XX_SYNTHETIC" / "synthetic.csv",
        ROOT / "runs" / "medicaid" / "synthetic.csv",
        ROOT / "runs" / "_static_export" / "medicaid" / "badge.db",
        ROOT / "data" / "real_claims_synthetic.csv",
        ROOT / "data" / ".." / "cases" / "synthetic.csv",
        ROOT / "data" / "usaspending_slice.csv",
    ],
)
def test_refuses_non_synthetic_paths(tmp_path, monkeypatch, bad_path):
    from src import export_static as es

    monkeypatch.setitem(
        es.LANES,
        "medicaid",
        {"title": "x", "sample": bad_path, "runner": "medicaid"},
    )
    with pytest.raises(SystemExit, match="non-synthetic"):
        es.export_site(tmp_path / "bad_site")


def test_require_synthetic_accepts_only_data_samples():
    from src import export_static as es

    for name in (
        "sample_synthetic.csv",
        "sample_customs_synthetic.csv",
        "sample_procurement_synthetic.csv",
    ):
        assert es._require_synthetic(ROOT / "data" / name) == (ROOT / "data" / name).resolve()


def test_export_disables_repo_case_copy(tmp_path, monkeypatch):
    from src import export_static as es

    calls = []

    def fake_run(input_csv, out_dir, **kwargs):
        calls.append(kwargs)
        return {
            "mode": "rules-only",
            "providers_scanned": 0,
            "flagged": 0,
            "explained": 0,
            "survivors": 0,
            "needs_more_data": 0,
            "survivor_rows": [],
            "ingest": {"source_file": str(input_csv)},
        }

    monkeypatch.setattr(es, "run_medicaid_pipeline", fake_run)
    monkeypatch.setattr(es, "run_procurement_pipeline", fake_run)
    monkeypatch.setattr(es, "run_customs_pipeline", fake_run)
    es.export_site(tmp_path / "site")
    assert len(calls) == 3
    assert all(c.get("copy_to_repo") is False for c in calls)
