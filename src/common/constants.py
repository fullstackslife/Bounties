"""Shared constants across BADGE lanes."""

from __future__ import annotations

ATTORNEY_DISCLAIMER = (
    "This is a statistical outlier packet, not proof of fraud. "
    "Do not file or contact the government from this tool. "
    "Next step is review by a False Claims Act / qui tam attorney."
)

FINDER_REQUIRED = [
    "summary",
    "strongest_flags",
    "benign_hypotheses",
    "what_to_check_next",
]

DEFENDER_REQUIRED = [
    "best_innocent_explanation",
    "supporting_facts",
    "missing_facts",
    "plausibility",
    "could_group_billing_explain_it",
    "could_supervising_explain_it",
]

VERDICT_SURVIVES = "SURVIVES"
VERDICT_EXPLAINED = "EXPLAINED"
VERDICT_NEEDS_MORE_DATA = "NEEDS MORE DATA"

ORIGINALITY_WARNING = (
    "Cases built mainly on public disclosures can be capped or barred. "
    "First-to-file and public-disclosure checks are the attorney's job. "
    "This packet does not claim to be original information."
)
