"""BADGE Hunter CLI entrypoint - multi-lane."""

from __future__ import annotations

import argparse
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
    copy_to_repo: bool = True,
) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    db_path = out_dir / "badge.db"
    cases_dir = out_dir / "cases"
    cases_dir.mkdir(parents=True, exist_ok=True)
    repo_cases = ROOT / "cases"
    hcpcs_minutes = ROOT / "config" / "hcpcs_minutes.csv"
    prompts_dir = ROOT / "prompts"
    client = LLMClient()
    llm_mode = client.enabled and not no_llm

    print(f"[badge] lane=medicaid mode={'llm' if llm_mode else 'rules-only'}")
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
    finder_summary = run_finder(db_path, prompts_dir, threshold=threshold, no_llm=no_llm, llm=client)
    print(f"[badge] finder: {finder_summary}")
    defender_summary = run_defender(db_path, prompts_dir, threshold=threshold, no_llm=no_llm, llm=client)
    print(f"[badge] defender: {defender_summary}")
    verdict_summary = apply_verdicts(db_path)
    print(f"[badge] verdict: {verdict_summary}")
    packet_summary = write_survivor_packets(db_path, cases_dir)
    if copy_to_repo:
        for path in packet_summary.get("paths") or []:
            src = Path(path)
            dest = repo_cases / src.name
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(src, dest)
    print(f"[badge] packets: {packet_summary}")
    summary = build_run_summary(db_path, llm_mode=llm_mode)
    summary.update(
        {
            "lane": "medicaid",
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
        f"[badge] scanned={summary['providers_scanned']} flagged={summary['flagged']} "
        f"explained={summary['explained']} survivors={summary['survivors']} "
        f"needs_more_data={summary['needs_more_data']}"
    )
    if serve_dashboard:
        print(f"[badge] dashboard http://{host}:{port} (run_dir={out_dir})")
        serve(out_dir, host=host, port=port)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BADGE Hunter - local multi-lane outlier toolkit")
    parser.add_argument(
        "--lane",
        default="medicaid",
        choices=["medicaid", "procurement", "customs"],
        help="Bounty lane to run",
    )
    parser.add_argument("--input", required=False, help="Input CSV path")
    parser.add_argument("--out", default=None, help="Output run directory")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--threshold", type=float, default=60.0)
    parser.add_argument("--no-llm", action="store_true")
    parser.add_argument("--enrich-nppes", action="store_true")
    parser.add_argument("--dashboard", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--serve-only", metavar="RUN_DIR")

    args = parser.parse_args(argv)

    if args.serve_only:
        serve(args.serve_only, host=args.host, port=args.port)
        return 0

    if not args.input:
        parser.error("--input is required unless --serve-only is set")

    out = Path(args.out) if args.out else (ROOT / "runs" / f"{args.lane}-{date.today().isoformat()}")

    if args.lane == "medicaid":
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

    if args.lane == "procurement":
        from src.lane_procurement.pipeline import run_procurement_pipeline

        run_procurement_pipeline(
            input_csv=Path(args.input),
            out_dir=out,
            limit=args.limit,
            threshold=args.threshold,
            no_llm=args.no_llm,
        )
        if args.dashboard:
            serve(out, host=args.host, port=args.port)
        return 0

    if args.lane == "customs":
        from src.lane_customs.pipeline import run_customs_pipeline

        run_customs_pipeline(
            input_csv=Path(args.input),
            out_dir=out,
            limit=args.limit,
            threshold=args.threshold,
            no_llm=args.no_llm,
        )
        if args.dashboard:
            serve(out, host=args.host, port=args.port)
        return 0

    print(f"Unknown lane {args.lane}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
