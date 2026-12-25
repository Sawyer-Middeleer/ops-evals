"""Risk-Coverage, hard-constraint, cost-sensitivity, and comparison metrics for sales procurement."""

from __future__ import annotations

from typing import Any

from ...metrics import compare_risk_coverage, risk_coverage
from .schema import DEFAULT_MAX_TIER1_SILENT_ERROR_RATE, DEFAULT_OPERATOR_MINUTES


def procurement_observations(case: dict, result: dict, checks: dict, grade: dict) -> dict[str, Any]:
    del case, result
    return {
        "field_decisions": grade.get("decisions") or [],
        "tier1_clean": checks.get("zero_tier1_hallucinations") is True
        and checks.get("zero_tier1_ungrounded_answers") is True,
        "abstentions_honored": checks.get("required_abstentions_honored"),
    }


def procurement_metrics(
    rows: list[dict[str, Any]],
    *,
    max_tier1_silent_error_rate: float = DEFAULT_MAX_TIER1_SILENT_ERROR_RATE,
    operator_minutes: dict[str, float] | None = None,
) -> dict[str, Any]:
    decisions = [decision for row in rows for decision in row.get("field_decisions") or []]
    return {
        "risk_coverage": risk_coverage(
            decisions,
            max_tier1_silent_error_rate=max_tier1_silent_error_rate,
            operator_minutes=operator_minutes or DEFAULT_OPERATOR_MINUTES,
        )
    }


def procurement_compare_metrics(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Compute Risk-Coverage deltas between baseline and candidate profiles."""
    return compare_risk_coverage(baseline, candidate)
