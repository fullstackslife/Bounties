"""Rules-only end-to-end CLI run with no API key."""

from __future__ import annotations

import json
import os
from pathlib import Path

from src.run import run_medicaid_pipeline

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "sample_synthetic.csv"


def test_rules_only_pipeline_completes(tmp_path, monkeypatch):
    # Ensure no LLM env leaks into the test.
    for key in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        monkeypatch.delenv(key, raising=False)

    out = tmp_path / "run"
    summary = run_medicaid_pipeline(
        input_csv=SAMPLE,
        out_dir=out,
        threshold=60.0,
        no_llm=True,
        enrich_nppes=False,
        serve_dashboard=False,
    )
    assert summary["mode"] == "rules-only"
    assert summary["providers_scanned"] >= 190
    assert summary["survivors"] >= 3
    assert (out / "summary.json").exists()
    assert (out / "badge.db").exists()
    data = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert data["survivors"] >= 3
