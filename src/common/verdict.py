"""Pure-code verdict logic shared by all lanes. No LLM."""

from __future__ import annotations

from src.common.constants import (
    VERDICT_EXPLAINED,
    VERDICT_NEEDS_MORE_DATA,
    VERDICT_SURVIVES,
)


def compute_verdict(
    score: float,
    plausibility: float,
    severe_fired: bool,
) -> str:
    """
    SURVIVES if score 70+ AND Defender plausibility under 40 AND at least one severe rule fired.
    EXPLAINED if plausibility 70+.
    Everything else NEEDS MORE DATA.
    """
    if plausibility >= 70.0:
        return VERDICT_EXPLAINED
    if score >= 70.0 and plausibility < 40.0 and severe_fired:
        return VERDICT_SURVIVES
    return VERDICT_NEEDS_MORE_DATA
