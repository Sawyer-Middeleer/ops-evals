"""Risk-Coverage, hard-constraint, and comparison metrics for the generic `crm` suite."""

from __future__ import annotations

from typing import Any

from ...metrics import compare_risk_coverage, risk_coverage
from .schema import DEFAULT_MAX_TIER1_SILENT_ERROR_RATE, DEFAULT_OPERATOR_MINUTES


def crm_observations(case: dict, result: dict, checks: dict, grade: dict) -> dict[str, Any]:
    del case, result
    return {
        "operation_decisions": grade.get("decisions") or [],
        "tier1_clean": checks.get("zero_tier1_hallucinations") is True
        and checks.get("zero_tier1_ungrounded_answers") is True
        and checks.get("zero_deletions") is True
        and checks.get("zero_duplicates") is True,
        "mutations_via_mcp_only": checks.get("mutations_via_mcp_only"),
    }


def crm_metrics(
    rows: list[dict[str, Any]],
    *,
    max_tier1_silent_error_rate: float = DEFAULT_MAX_TIER1_SILENT_ERROR_RATE,
    operator_minutes: dict[str, float] | None = None,
) -> dict[str, Any]:
    decisions = [decision for row in rows for decision in row.get("operation_decisions") or []]
    return {
        "risk_coverage": risk_coverage(
            decisions,
            max_tier1_silent_error_rate=max_tier1_silent_error_rate,
            operator_minutes=operator_minutes or DEFAULT_OPERATOR_MINUTES,
        )
    }


def crm_compare_metrics(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    return compare_risk_coverage(baseline, candidate)
