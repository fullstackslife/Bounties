"""Customs lane pipeline orchestration."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Optional

from src.common.llm import LLMClient
from src.lane_customs.defender import run_defender
from src.lane_customs.detect import detect
from src.lane_customs.finder import run_finder
from src.lane_customs.ingest import ingest_csv
from src.lane_customs.packet import write_survivor_packets
from src.lane_customs.report import build_run_summary, write_summary_files
from src.lane_customs.verdict import apply_verdicts

ROOT = Path(__file__).resolve().parents[2]


def run_customs_pipeline(
    input_csv: Path,
    out_dir: Path,
    limit: Optional[int] = None,
    threshold: float = 60.0,
    no_llm: bool = False,
    copy_to_repo: bool = True,
) -> dict[str, Any]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    db_path = out_dir / "badge.db"
    cases_dir = out_dir / "cases"
    cases_dir.mkdir(parents=True, exist_ok=True)
    prompts_dir = ROOT / "prompts"
    ad_cvd_path = ROOT / "config" / "ad_cvd_orders.csv"
    client = LLMClient()
    llm_mode = client.enabled and not no_llm

    print(f"[badge:customs] mode={'llm' if llm_mode else 'rules-only'}")
    ingest_summary = ingest_csv(input_csv, db_path, limit=limit)
    print(f"[badge:customs] ingest: {ingest_summary}")
    detect_summary = detect(db_path, ad_cvd_path)
    print(f"[badge:customs] detect: {detect_summary}")
    finder_summary = run_finder(db_path, prompts_dir, threshold=threshold, no_llm=no_llm, llm=client)
    print(f"[badge:customs] finder: {finder_summary}")
    defender_summary = run_defender(db_path, prompts_dir, threshold=threshold, no_llm=no_llm, llm=client)
    print(f"[badge:customs] defender: {defender_summary}")
    verdict_summary = apply_verdicts(db_path)
    print(f"[badge:customs] verdict: {verdict_summary}")
    packet_summary = write_survivor_packets(db_path, cases_dir)
    repo_cases = ROOT / "cases_customs"
    if copy_to_repo:
        for path in packet_summary.get("paths") or []:
            src = Path(path)
            dest = repo_cases / src.name
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(src, dest)
    print(f"[badge:customs] packets: {packet_summary}")
    summary = build_run_summary(db_path, llm_mode=llm_mode)
    summary.update(
        {
            "ingest": ingest_summary,
            "detect": detect_summary,
            "finder": finder_summary,
            "defender": defender_summary,
            "verdict": verdict_summary,
            "packets": packet_summary,
        }
    )
    write_summary_files(out_dir, summary)
    print(
        f"[badge:customs] scanned={summary['importers_scanned']} flagged={summary['flagged']} "
        f"explained={summary['explained']} survivors={summary['survivors']} "
        f"needs_more_data={summary['needs_more_data']}"
    )
    return summary
