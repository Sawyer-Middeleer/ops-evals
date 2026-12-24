"""Risk-Coverage, hard-constraint, cost-sensitivity, and comparison metrics for sales procurement."""

from __future__ import annotations

from typing import Any

from ...metrics import risk_coverage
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


def _opt_delta(cand: float | None, base: float | None) -> float | None:
    if cand is None or base is None:
        return None
    return float(cand) - float(base)


def procurement_compare_metrics(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Compute Risk-Coverage deltas between baseline and candidate profiles."""
    b_rc = baseline.get("risk_coverage") or {}
    c_rc = candidate.get("risk_coverage") or {}
    b_ov = b_rc.get("overall") or {}
    c_ov = c_rc.get("overall") or {}
    b_t1 = b_rc.get("tier_1") or {}
    c_t1 = c_rc.get("tier_1") or {}
    b_op = b_rc.get("operator_minutes") or {}
    c_op = c_rc.get("operator_minutes") or {}
    return {
        "overall_coverage": _opt_delta(c_ov.get("coverage"), b_ov.get("coverage")),
        "overall_selective_risk": _opt_delta(c_ov.get("selective_risk"), b_ov.get("selective_risk")),
        "tier1_selective_risk": _opt_delta(c_t1.get("selective_risk"), b_t1.get("selective_risk")),
        "net_operator_minutes_saved": _opt_delta(
            c_op.get("net_operator_minutes_saved"), b_op.get("net_operator_minutes_saved")
        ),
        "baseline_constraints_passed": b_rc.get("constraints_passed"),
        "candidate_constraints_passed": c_rc.get("constraints_passed"),
    }
