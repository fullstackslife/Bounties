# BADGE Hunter (Bounties)

Local toolkit for finding federal whistleblower / False Claims Act leads from **public** data, building an evidence packet, and handing it to a human and a qui tam attorney.

This tool does **not** file anything and does **not** contact the government.

## Demo site (GitHub Pages)

Live demo (synthetic data only): https://fullstackslife.github.io/Bounties/

The Pages site is a **static** export of rules-only runs on `data/sample_*_synthetic.csv` only. It cannot run FastAPI, SQLite, the pipeline, or an LLM. Real runs stay local. Nothing from real `cases/` or `runs/` input is ever published.

## Lanes

| Lane | CLI | Sample |
| --- | --- | --- |
| 1 Medicaid / Medicare provider outliers | `--lane medicaid` | `data/sample_synthetic.csv` |
| 2 Customs / manifest outlier patterns (manifest CSV) | `--lane customs` | `data/sample_customs_synthetic.csv` |
| 3 Federal procurement outliers | `--lane procurement` | `data/sample_procurement_synthetic.csv` |

Shared engine: deterministic detection first, Finder LLM (or rules-only), separate Defender LLM (or rules-only), pure-code verdict, attorney packet.

Labels everywhere: `outlier`, `defense`, `verdict = SURVIVES / EXPLAINED / NEEDS MORE DATA`. Never "fraud".

### Intentionally excluded

- **PPP / COVID loan module**: not built. That data has already been heavily reviewed.

### Hard rules

- No auto-reporting. Nothing submits to OIG, DOJ, CMS, CBP, SBA, or any government site. Nothing emails anyone.
- No LinkedIn / Google / logged-in scraping.
- Every number in a case packet traces to a stored input row. No LLM-generated numbers as evidence.
- No em dashes in README, dashboard, prompts, or generated packets.

## Setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # optional; leave LLM / SAM unset for rules-only
```

## Run (rules-only, no API key)

```bash
python -m src.run --lane medicaid --input data/sample_synthetic.csv --out runs/medicaid --no-llm
python -m src.run --lane procurement --input data/sample_procurement_synthetic.csv --out runs/procurement --no-llm
python -m src.run --lane customs --input data/sample_customs_synthetic.csv --out runs/customs --no-llm
```

Local dashboard for a completed run:

```bash
python -m src.run --serve-only runs/medicaid --port 8000
```

Static demo export (synthetic samples only):

```bash
python -m src.export_static --out site
```

## Lane notes

### Medicaid

CMS Physician and Other Practitioners by Provider and Service CSV (streamed). NPPES enrichment optional. See `src/lane_medicaid/`.

### Procurement

Offline CSV is the default path. Optional USASpending fetch: `python scripts/fetch_usaspending.py --start YYYY-MM-DD --end YYYY-MM-DD --agency "..." --out data/usaspending_slice.csv` (partitions by month; refuses silent 10k truncation). SAM.gov enrichment only if `SAM_API_KEY` is set; otherwise CSV fields only.

### Customs

User-supplied bill-of-lading / manifest CSV only. Public AD/CVD reference tables live in `config/`. Entered value and duty paid are **not** public in vessel manifests; packets say so. Do not scrape paid aggregators.

## Verdict logic (all lanes)

- **SURVIVES**: score >= 70 AND Defender plausibility < 40 AND at least one severe rule fired
- **EXPLAINED**: plausibility >= 70
- **NEEDS MORE DATA**: everything else

## Case packet disclaimer (verbatim)

> This is a statistical outlier packet, not proof of fraud. Do not file or contact the government from this tool. Next step is review by a False Claims Act / qui tam attorney.

## Tests

```bash
pytest -q
```

## Layout

```text
src/common/            shared llm, db, verdict, text helpers
src/lane_medicaid/     Lane 1
src/lane_customs/      Lane 2
src/lane_procurement/  Lane 3
src/export_static.py   synthetic-only GitHub Pages export
prompts/               finder/defender prompts per lane
config/                HCPCS minutes, NAICS size standards, AD/CVD tables
data/sample_*_synthetic.csv
cases*/, runs/         generated (gitignored)
site/                  static export artifact only (gitignored)
```
