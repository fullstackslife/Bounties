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
