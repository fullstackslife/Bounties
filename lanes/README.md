# Future bounty lanes

Lane 1 (Medicaid / Medicare provider outliers) lives in `src/lane_medicaid/`.

PPP / COVID loan hunting is intentionally **not** implemented here - that data has already been heavily reviewed.

Add new lanes as separate packages (for example `src/lane_<name>/`) and wire them through `python -m src.run --lane <name>`.
