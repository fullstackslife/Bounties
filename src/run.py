"""BADGE Hunter CLI entrypoint."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import date
from pathlib import Path

from src.common.llm import LLMClient
from src.lane_medicaid.dashboard import serve
from src.lane_medicaid.defender import run_defender
from src.lane_medicaid.detect import detect
from src.lane_medicaid.finder import run_finder
from src.lane_medicaid.ingest import ingest_csv
from src.lane_medicaid.packet import write_survivor_packets
from src.lane_medicaid.report import build_run_summary, write_summary_files
from src.lane_medicaid.verdict import apply_verdicts

ROOT = Path(__file__).resolve().parents[1]


def run_medicaid_pipeline(
    input_csv: Path,
    out_dir: Path,
    limit: int | None = None,
    threshold: float = 60.0,
    no_llm: bool = False,
    enrich_nppes: bool = False,
    serve_dashboard: bool = False,
    host: str = "127.0.0.1",
    port: int = 8000,
) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    db_path = out_dir / "badge.db"
    cases_dir = out_dir / "cases"
    cases_dir.mkdir(parents=True, exist_ok=True)

    # Also mirror survivor packets into repo-level cases/ for convenience.
    repo_cases = ROOT / "cases"

    hcpcs_minutes = ROOT / "config" / "hcpcs_minutes.csv"
    prompts_dir = ROOT / "prompts"

    client = LLMClient()
    llm_mode = client.enabled and not no_llm

    print(f"[badge] mode={'llm' if llm_mode else 'rules-only'}")
    print(f"[badge] ingest {input_csv} -> {db_path}")
    ingest_summary = ingest_csv(
        input_csv,
        db_path,
        limit=limit,
        enrich_nppes=enrich_nppes,
        nppes_cache_db=out_dir / "nppes_cache.db",
    )
    print(f"[badge] ingest: {ingest_summary}")

    detect_summary = detect(db_path, hcpcs_minutes)
    print(f"[badge] detect: {detect_summary}")

    finder_summary = run_finder(
        db_path, prompts_dir, threshold=threshold, no_llm=no_llm, llm=client
    )
    print(f"[badge] finder: {finder_summary}")

    defender_summary = run_defender(
        db_path, prompts_dir, threshold=threshold, no_llm=no_llm, llm=client
    )
    print(f"[badge] defender: {defender_summary}")

    verdict_summary = apply_verdicts(db_path)
    print(f"[badge] verdict: {verdict_summary}")

    packet_summary = write_survivor_packets(db_path, cases_dir)
    # Mirror into repo cases/
    for path in packet_summary.get("paths") or []:
        src = Path(path)
        dest = repo_cases / src.name
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest)
    print(f"[badge] packets: {packet_summary}")

    summary = build_run_summary(db_path, llm_mode=llm_mode)
    summary["ingest"] = ingest_summary
    summary["detect"] = detect_summary
    summary["finder"] = finder_summary
    summary["defender"] = defender_summary
    summary["verdict"] = verdict_summary
    summary["packets"] = packet_summary
    write_summary_files(out_dir, summary)
    print(f"[badge] summary written to {out_dir / 'summary.md'}")
    print(
        f"[badge] scanned={summary['providers_scanned']} flagged={summary['flagged']} "
        f"explained={summary['explained']} survivors={summary['survivors']} "
        f"needs_more_data={summary['needs_more_data']}"
    )

    if serve_dashboard:
        print(f"[badge] dashboard http://{host}:{port} (run_dir={out_dir})")
        serve(out_dir, host=host, port=port)

    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="BADGE Hunter - local Medicaid/Medicare provider outlier pipeline"
    )
    parser.add_argument(
        "--lane",
        default="medicaid",
        choices=["medicaid"],
        help="Bounty lane to run (only medicaid is implemented)",
    )
    parser.add_argument("--input", required=False, help="Provider payment CSV path")
    parser.add_argument(
        "--out",
        default=None,
        help="Output run directory (default: runs/YYYY-MM-DD)",
    )
    parser.add_argument("--limit", type=int, default=None, help="Max payment rows to ingest")
    parser.add_argument("--threshold", type=float, default=60.0, help="Finder/Defender score threshold")
    parser.add_argument("--no-llm", action="store_true", help="Force rules-only mode")
    parser.add_argument(
        "--enrich-nppes",
        action="store_true",
        help="Call public NPPES API for missing entity/address (rate-limited, cached)",
    )
    parser.add_argument(
        "--dashboard",
        action="store_true",
        help="Serve local dashboard after the run completes",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--serve-only",
        metavar="RUN_DIR",
        help="Serve dashboard for an existing run directory without re-running pipeline",
    )

    args = parser.parse_args(argv)

    if args.serve_only:
        serve(args.serve_only, host=args.host, port=args.port)
        return 0

    if not args.input:
        parser.error("--input is required unless --serve-only is set")

    if args.lane != "medicaid":
        print(f"Lane {args.lane} is not implemented. Extension point: lanes/", file=sys.stderr)
        return 2

    out = Path(args.out) if args.out else (ROOT / "runs" / date.today().isoformat())
    run_medicaid_pipeline(
        input_csv=Path(args.input),
        out_dir=out,
        limit=args.limit,
        threshold=args.threshold,
        no_llm=args.no_llm,
        enrich_nppes=args.enrich_nppes,
        serve_dashboard=args.dashboard,
        host=args.host,
        port=args.port,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
