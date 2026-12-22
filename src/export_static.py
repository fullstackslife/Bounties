"""Export a static demo site from synthetic sample runs only."""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path
from typing import Any

from src.common.constants import ATTORNEY_DISCLAIMER
from src.common.textutil import safe_text
from src.lane_customs.pipeline import run_customs_pipeline
from src.lane_procurement.pipeline import run_procurement_pipeline
from src.run import run_medicaid_pipeline

ROOT = Path(__file__).resolve().parents[1]

DEMO_BANNER = (
    "Demo site. All cases are synthetic sample data. "
    "This is a statistical outlier tool, not proof of fraud."
)

LANES = {
    "medicaid": {
        "title": "Lane 1: Medicaid / Medicare provider outliers",
        "sample": ROOT / "data" / "sample_synthetic.csv",
        "runner": "medicaid",
    },
    "procurement": {
        "title": "Lane 3: Federal procurement outliers",
        "sample": ROOT / "data" / "sample_procurement_synthetic.csv",
        "runner": "procurement",
    },
    "customs": {
        "title": "Lane 2: Customs / manifest outlier patterns",
        "sample": ROOT / "data" / "sample_customs_synthetic.csv",
        "runner": "customs",
    },
}

CSS = """
:root {
  --bg: #f3efe6;
  --ink: #1c1a16;
  --muted: #5c564c;
  --accent: #0f5c4c;
  --warn: #8a3b12;
  --card: #fffdf8;
  --line: #d5cfc2;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: "IBM Plex Sans", "Segoe UI", sans-serif;
  background:
    radial-gradient(circle at 10% 0%, #e7f0ea 0%, transparent 40%),
    linear-gradient(160deg, #f7f2e8, #ebe4d6 55%, #e4ddd0);
  color: var(--ink);
  min-height: 100vh;
}
.banner {
  background: #8a3b12;
  color: #fff8f2;
  text-align: center;
  padding: 0.65rem 1rem;
  font-size: 0.92rem;
}
header, main { padding: 1.25rem 2rem; max-width: 1100px; margin: 0 auto; }
h1 { margin: 0 0 0.35rem; font-size: 1.7rem; }
.sub { color: var(--muted); }
.mode {
  display: inline-block;
  margin-top: 0.75rem;
  padding: 0.25rem 0.6rem;
  border: 1px solid var(--accent);
  color: var(--accent);
  font-size: 0.85rem;
  text-transform: uppercase;
  letter-spacing: 0.06em;
}
.stats {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 0.75rem;
  margin: 1rem 0 1.5rem;
}
.stat {
  background: var(--card);
  border: 1px solid var(--line);
  padding: 0.9rem 1rem;
}
.stat .n { font-size: 1.6rem; font-weight: 700; color: var(--accent); }
.stat .l { color: var(--muted); font-size: 0.85rem; }
table {
  width: 100%;
  border-collapse: collapse;
  background: var(--card);
  border: 1px solid var(--line);
}
th, td {
  text-align: left;
  padding: 0.55rem 0.7rem;
  border-bottom: 1px solid var(--line);
  font-size: 0.92rem;
}
th { background: #f0ebe1; cursor: pointer; user-select: none; }
a { color: var(--accent); }
.card-list a {
  display: block;
  background: var(--card);
  border: 1px solid var(--line);
  padding: 0.9rem 1rem;
  margin: 0.5rem 0;
  text-decoration: none;
}
.disclaimer {
  margin-top: 1.5rem;
  padding: 0.9rem 1rem;
  border-left: 3px solid var(--warn);
  background: #fff8f2;
  color: var(--warn);
  font-size: 0.92rem;
}
pre, .md {
  white-space: pre-wrap;
  word-break: break-word;
  background: var(--card);
  border: 1px solid var(--line);
  padding: 1rem;
  font-size: 0.9rem;
}
nav a { margin-right: 1rem; }
"""


DATA_DIR = (ROOT / "data").resolve()
SYNTHETIC_NAME = re.compile(r"^sample_[a-z0-9_]*synthetic\.csv$", re.IGNORECASE)


def _require_synthetic(path: Path) -> Path:
    """Allow only data/sample_*_synthetic.csv. Reject cases, runs, and databases."""
    raw = Path(path)
    if not raw.is_absolute():
        raw = ROOT / raw
    resolved = raw.resolve()
    if resolved.parent != DATA_DIR or not SYNTHETIC_NAME.match(resolved.name):
        raise SystemExit(f"Refusing non-synthetic input for static export: {path}")
    return resolved


def _md_to_html(md: str) -> str:
    # Minimal safe rendering: escape then restore a few markdown structures.
    text = (
        md.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    text = safe_text(text)
    return f'<div class="md">{text}</div>'


def _page(title: str, body: str, rel_prefix: str = "./") -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{safe_text(title)}</title>
  <style>{CSS}</style>
</head>
<body>
  <div class="banner">{DEMO_BANNER}</div>
  <header>
    <nav>
      <a href="{rel_prefix}index.html">Home</a>
      <a href="{rel_prefix}medicaid/index.html">Medicaid</a>
      <a href="{rel_prefix}procurement/index.html">Procurement</a>
      <a href="{rel_prefix}customs/index.html">Customs</a>
    </nav>
    <h1>{safe_text(title)}</h1>
  </header>
  <main>
{body}
    <div class="disclaimer">{safe_text(ATTORNEY_DISCLAIMER)}</div>
  </main>
</body>
</html>
"""


def _survivor_id(row: dict[str, Any], lane: str) -> str:
    return str(row.get("npi") or row.get("uei") or row.get("importer_id") or row.get("entity_id") or "")


def _survivor_name(row: dict[str, Any]) -> str:
    return str(
        row.get("provider_name")
        or row.get("recipient_name")
        or row.get("importer_name")
        or ""
    )


def _run_lane(lane: str, out_dir: Path) -> dict[str, Any]:
    meta = LANES[lane]
    sample = _require_synthetic(meta["sample"])
    out_dir.mkdir(parents=True, exist_ok=True)
    if lane == "medicaid":
        return run_medicaid_pipeline(sample, out_dir, no_llm=True, copy_to_repo=False)
    if lane == "procurement":
        return run_procurement_pipeline(sample, out_dir, no_llm=True, copy_to_repo=False)
    if lane == "customs":
        return run_customs_pipeline(sample, out_dir, no_llm=True, copy_to_repo=False)
    raise ValueError(lane)


def _write_lane_pages(site: Path, lane: str, summary: dict[str, Any], run_dir: Path) -> None:
    lane_dir = site / lane
    lane_dir.mkdir(parents=True, exist_ok=True)
    cases_dir = run_dir / "cases"
    survivors = summary.get("survivor_rows") or []

    rows_html = []
    for r in survivors:
        sid = _survivor_id(r, lane)
        name = _survivor_name(r)
        # Find case folder
        folder = None
        if cases_dir.exists():
            for p in cases_dir.iterdir():
                if p.is_dir() and p.name.startswith(f"{sid}_"):
                    folder = p
                    break
        case_href = f"./cases/{folder.name}/index.html" if folder else "#"
        rows_html.append(
            "<tr>"
            f"<td><a href=\"{case_href}\">{sid}</a></td>"
            f"<td>{safe_text(name)}</td>"
            f"<td>{r.get('score', '')}</td>"
            f"<td>{r.get('plausibility', '')}</td>"
            "</tr>"
        )
        if folder:
            case_out = lane_dir / "cases" / folder.name
            case_out.mkdir(parents=True, exist_ok=True)
            md = (folder / "case.md").read_text(encoding="utf-8") if (folder / "case.md").exists() else ""
            # Prove synthetic provenance
            src = summary.get("ingest", {}).get("source_file") or str(LANES[lane]["sample"])
            src = _require_synthetic(Path(src)).name
            body = f"""
    <p class="mode">Lane: {lane} | Mode: {summary.get('mode')}</p>
    <p class="sub">Source sample: {safe_text(Path(src).name)}</p>
    {_md_to_html(md)}
"""
            (case_out / "index.html").write_text(
                _page(f"Case {sid}", body, rel_prefix="../../../"),
                encoding="utf-8",
            )

    scanned = summary.get("providers_scanned") or summary.get("recipients_scanned") or summary.get("importers_scanned") or 0
    body = f"""
    <p class="sub">{safe_text(LANES[lane]['title'])}</p>
    <div class="mode">Mode: {summary.get('mode')}</div>
    <div class="stats">
      <div class="stat"><div class="n">{scanned}</div><div class="l">Scanned</div></div>
      <div class="stat"><div class="n">{summary.get('flagged', 0)}</div><div class="l">Flagged</div></div>
      <div class="stat"><div class="n">{summary.get('explained', 0)}</div><div class="l">Explained</div></div>
      <div class="stat"><div class="n">{summary.get('survivors', 0)}</div><div class="l">Survivors</div></div>
      <div class="stat"><div class="n">{summary.get('needs_more_data', 0)}</div><div class="l">Needs more data</div></div>
    </div>
    <h2>Survivors</h2>
    <table id="survivors">
      <thead><tr><th>ID</th><th>Name</th><th>Score</th><th>Plausibility</th></tr></thead>
      <tbody>
        {''.join(rows_html) or '<tr><td colspan="4">No survivors</td></tr>'}
      </tbody>
    </table>
    <script>
      const table = document.getElementById('survivors');
      let asc = true;
      table.querySelectorAll('th').forEach((th, idx) => {{
        th.addEventListener('click', () => {{
          const rows = [...table.tBodies[0].rows];
          rows.sort((a, b) => {{
            const av = a.cells[idx].innerText, bv = b.cells[idx].innerText;
            const an = parseFloat(av), bn = parseFloat(bv);
            if (!isNaN(an) && !isNaN(bn)) return asc ? an - bn : bn - an;
            return asc ? av.localeCompare(bv) : bv.localeCompare(av);
          }});
          asc = !asc;
          rows.forEach(r => table.tBodies[0].appendChild(r));
        }});
      }});
    </script>
"""
    (lane_dir / "index.html").write_text(_page(LANES[lane]["title"], body, rel_prefix="../"), encoding="utf-8")


def export_site(out: Path) -> dict[str, Any]:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / ".nojekyll").write_text("", encoding="utf-8")

    tmp_runs = ROOT / "runs" / "_static_export"
    if tmp_runs.exists():
        shutil.rmtree(tmp_runs)
    tmp_runs.mkdir(parents=True)

    data: dict[str, Any] = {"banner": DEMO_BANNER, "lanes": {}}
    for lane in ("medicaid", "procurement", "customs"):
        run_dir = tmp_runs / lane
        summary = _run_lane(lane, run_dir)
        data["lanes"][lane] = {
            "title": LANES[lane]["title"],
            "mode": summary.get("mode"),
            "scanned": summary.get("providers_scanned")
            or summary.get("recipients_scanned")
            or summary.get("importers_scanned"),
            "flagged": summary.get("flagged"),
            "explained": summary.get("explained"),
            "survivors": summary.get("survivors"),
            "needs_more_data": summary.get("needs_more_data"),
            "survivor_rows": summary.get("survivor_rows"),
            "sample": LANES[lane]["sample"].name,
        }
        _write_lane_pages(out, lane, summary, run_dir)

    (out / "data.json").write_text(json.dumps(data, indent=2), encoding="utf-8")

    body = f"""
    <p class="sub">Local toolkit for False Claims Act / qui tam leads from public data. Demo only.</p>
    <div class="mode">Static demo from synthetic samples</div>
    <p>BADGE Hunter runs three lanes locally: deterministic peer detection, a Finder pass, a separate Defender pass, then a pure-code verdict (SURVIVES / EXPLAINED / NEEDS MORE DATA). Nothing here files with the government. Every case on this site is synthetic.</p>
    <h2>Lanes</h2>
    <div class="card-list">
      <a href="./medicaid/index.html"><strong>Medicaid / Medicare</strong><br/>Provider payment outliers vs specialty peers</a>
      <a href="./procurement/index.html"><strong>Procurement</strong><br/>Set-aside, size, pass-through, and SAM-style indicators</a>
      <a href="./customs/index.html"><strong>Customs</strong><br/>Manifest origin, description, and weight patterns</a>
    </div>
    <p class="sub">Real runs stay on your machine. This Pages site never publishes databases, .env files, or real case packets.</p>
"""
    (out / "index.html").write_text(_page("BADGE Hunter / Bounties", body, rel_prefix="./"), encoding="utf-8")

    # Safety checks
    for path in out.rglob("*"):
        if path.is_file() and path.suffix.lower() in {".db", ".env", ".sqlite"}:
            raise SystemExit(f"Forbidden artifact in site/: {path}")
        if path.is_file() and path.suffix.lower() in {".html", ".json", ".md", ".txt"}:
            text = path.read_text(encoding="utf-8", errors="ignore")
            if "—" in text or "–" in text:
                raise SystemExit(f"Em dash found in {path}")

    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export synthetic-only static demo site")
    parser.add_argument("--out", default="site")
    args = parser.parse_args(argv)
    data = export_site(Path(args.out))
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "survivor_rows"} for k, v in data["lanes"].items()}, indent=2))
    print(f"Wrote static site to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
