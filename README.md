# BADGE Hunter (Bounties)

Local toolkit for finding federal whistleblower / False Claims Act leads from **public** provider payment data, building an evidence packet, and handing it to a human and a qui tam attorney.

This tool does **not** file anything and does **not** contact the government.

## Lane 1: Medicaid / Medicare provider outlier hunter

Public CMS payment data shows what the government paid every provider. Most providers look normal for their specialty and state. A few bill amounts that look physically impossible.

1. **FINDER** flags outliers with deterministic math first, then an optional LLM explains the flag.
2. **DEFENDER**, a second separate LLM call with a different prompt and no Finder reasoning in context, argues the provider is legitimate.
3. **SURVIVORS**, providers the Defender cannot plausibly explain, become a case packet for human attorney review.

A weird number is **not** proof of fraud. Labels used everywhere: `outlier`, `defense`, `verdict = SURVIVES / EXPLAINED / NEEDS MORE DATA`.

### Intentionally excluded

- **PPP / COVID loan module**: not built. That data has already been heavily reviewed. Future bounty lanes can live under an extension point (`lanes/` conceptually; this repo uses `src/lane_medicaid/` for lane 1).

### Hard rules

- No auto-reporting. No code submits to OIG, DOJ, CMS, or any government site. Nothing emails or messages anyone.
- Provider-level public data only. No patient/beneficiary-level data. Patient-looking columns are refused and logged.
- Enrichment is NPPES NPI Registry API only (public, no key, rate-limited, SQLite-cached). No LinkedIn / Google / logged-in scraping.
- Every number in a case packet traces to a stored input row. No LLM-generated numbers as evidence.

## Setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # optional; leave LLM unset for rules-only
```

## Data

Primary source (download yourself):

- CMS **Medicare Physician and Other Practitioners - by Provider and Service** on [data.cms.gov](https://data.cms.gov/)
- Streamed in chunks; never loaded whole into memory.

Minimum mapping layer (`src/lane_medicaid/mapping.py`): NPI, provider name, specialty/taxonomy, state, HCPCS + description, beneficiaries, services/units, submitted charges, total Medicare/Medicaid payment, payment year. Unmapped columns are logged. Patient-identifier columns are refused.

Included sample (fully synthetic, ~200 providers):

```text
data/sample_synthetic.csv
```

Planted cases (names are explicit):

| Tag | NPI | Expected |
| --- | --- | --- |
| SYNTHETIC_IMPOSSIBLE_HOURS | 1999000001 | severe hours flag, SURVIVES |
| SYNTHETIC_UNITS_PER_BENE | 1999000002 | severe units/bene, SURVIVES |
| SYNTHETIC_PEER_OUTLIER | 1999000003 | severe peer payment, SURVIVES |
| SYNTHETIC_GROUP_BILLING | 1999000004 | high volume, EXPLAINED (group/org) |
| SYNTHETIC_HIGH_VOLUME_NORMAL | 1999000005 | busy clinic, EXPLAINED / not SURVIVES |

Regenerate sample:

```bash
python scripts/generate_sample.py
```

## Run (rules-only, no API key)

```bash
python -m src.run --lane medicaid --input data/sample_synthetic.csv --out runs/sample --no-llm
```

Optional flags: `--limit N`, `--threshold 60`, `--enrich-nppes`, `--dashboard`.

## Run with local LLM (LM Studio)

Set in `.env`:

```text
LLM_BASE_URL=http://127.0.0.1:1234/v1
LLM_API_KEY=lm-studio
LLM_MODEL=your-local-model
```

Then omit `--no-llm`. If the endpoint is unset, the pipeline still runs in rules-only mode and writes Finder/Defender prompts into each case file for manual use.

## Dashboard

After a run:

```bash
python -m src.run --serve-only runs/sample --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. Shows rules-only vs LLM mode, sortable survivors, click-through to case packets.

## Tests

```bash
pytest -q
```

## Verdict logic (pure code)

- **SURVIVES**: score >= 70 AND Defender plausibility < 40 AND at least one severe rule fired
- **EXPLAINED**: plausibility >= 70
- **NEEDS MORE DATA**: everything else

## Case packet disclaimer (verbatim)

> This is a statistical outlier packet, not proof of fraud. Do not file or contact the government from this tool. Next step is review by a False Claims Act / qui tam attorney.

## Layout

```text
src/common/           llm.py, nppes.py, db.py
src/lane_medicaid/    ingest, mapping, detect, finder, defender, verdict, packet, report, dashboard
src/run.py            CLI
prompts/              finder.md, defender.md
config/hcpcs_minutes.csv
data/sample_synthetic.csv
cases/                generated survivor packets
runs/                 generated run DBs + summaries
tests/
```
