"""Unit tests for pure verdict logic."""

from src.lane_medicaid.verdict import (
    VERDICT_EXPLAINED,
    VERDICT_NEEDS_MORE_DATA,
    VERDICT_SURVIVES,
    compute_verdict,
)


def test_survives_requires_score_low_plausibility_and_severe():
    assert compute_verdict(score=70, plausibility=39, severe_fired=True) == VERDICT_SURVIVES
    assert compute_verdict(score=100, plausibility=0, severe_fired=True) == VERDICT_SURVIVES


def test_survives_fails_without_severe():
    assert compute_verdict(score=90, plausibility=10, severe_fired=False) == VERDICT_NEEDS_MORE_DATA


def test_survives_fails_if_plausibility_too_high():
    assert compute_verdict(score=90, plausibility=40, severe_fired=True) == VERDICT_NEEDS_MORE_DATA


def test_survives_fails_if_score_below_70():
    assert compute_verdict(score=69, plausibility=10, severe_fired=True) == VERDICT_NEEDS_MORE_DATA


def test_explained_when_plausibility_70_plus():
    assert compute_verdict(score=100, plausibility=70, severe_fired=True) == VERDICT_EXPLAINED
    assert compute_verdict(score=10, plausibility=95, severe_fired=False) == VERDICT_EXPLAINED


def test_needs_more_data_otherwise():
    assert compute_verdict(score=50, plausibility=50, severe_fired=False) == VERDICT_NEEDS_MORE_DATA
    assert compute_verdict(score=80, plausibility=50, severe_fired=True) == VERDICT_NEEDS_MORE_DATA
