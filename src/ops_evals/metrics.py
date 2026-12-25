"""Pure statistical, reliability, calibration, Risk-Coverage, and profile comparison reducers."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from statistics import median
from typing import Any

from .grading import evaluate_checklist_pass
from .primitives import digest

VALID_TIERS = ("tier_1", "tier_2", "tier_3")
DEFAULT_MAX_TIER1_SILENT_ERROR_RATE = 0.01

DEFAULT_COST_RATIOS: tuple[float, ...] = (2.0, 5.0, 10.0, 20.0, 50.0, 200.0)
EFFORT_ORDER: tuple[str, ...] = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


def distribution(values: list) -> dict[str, Any]:
    """Summarize finite nonnegative numeric samples without fabricating missing values."""
    clean = [v for v in values if type(v) in (float, int) and math.isfinite(v) and v >= 0]
    return {
        "known_count": len(clean),
        "median": median(clean) if clean else None,
        "min": min(clean) if clean else None,
        "max": max(clean) if clean else None,
    }


def pass_at_k(n: int, c: int, k: int) -> float | None:
    """Unbiased Chen et al. estimator: probability at least 1 of k draws passes."""
    if n < k or k < 1 or c < 0 or c > n:
        return None
    if n - c < k:
        return 1.0
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)


def pass_pow_k(n: int, c: int, k: int) -> dict[str, float | None]:
    """Production reliability: probability all k draws pass (exact without-replacement & p^k)."""
    if n < k or k < 1 or c < 0 or c > n:
        return {"exact": None, "power": None}
    exact = math.comb(c, k) / math.comb(n, k) if c >= k else 0.0
    power = (c / n) ** k
    return {"exact": exact, "power": power}


def reliability_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute per-case and macro-averaged pass@k and pass^k with honest denominators."""
    by_case_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_case_rows[row["case_id"]].append(row)

    per_case: dict[str, dict[str, Any]] = {}
    min_n: int | None = None
    for case_id in sorted(by_case_rows):
        group = by_case_rows[case_id]
        n = len(group)
        c = sum(row.get("passed") is True for row in group)
        min_n = n if min_n is None else min(min_n, n)
        per_case[case_id] = {
            "planned": n,
            "passed": c,
            "success_rate": c / n if n else None,
            "all_repetitions_passed": bool(n) and c == n,
            "pass_at_k": {str(k): pass_at_k(n, c, k) for k in range(1, n + 1)},
            "pass_pow_k": {str(k): pass_pow_k(n, c, k) for k in range(1, n + 1)},
        }

    macro_pass_at_k: dict[str, float] = {}
    macro_pass_pow_k: dict[str, dict[str, float]] = {}
    if per_case and min_n:
        case_count = len(per_case)
        for k in range(1, min_n + 1):
            key = str(k)
            macro_pass_at_k[key] = sum(item["pass_at_k"][key] for item in per_case.values()) / case_count
            macro_pass_pow_k[key] = {
                "exact": sum(item["pass_pow_k"][key]["exact"] for item in per_case.values()) / case_count,
                "power": sum(item["pass_pow_k"][key]["power"] for item in per_case.values()) / case_count,
            }

    return {
        "pass_at_k": macro_pass_at_k,
        "pass_pow_k": macro_pass_pow_k,
        "by_case": per_case,
    }


def capability_vs_regression(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Stratify outcomes by task_kind ('capability', 'regression', or 'unclassified')."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        kind = row.get("task_kind") or "unclassified"
        grouped[kind].append(row)

    result: dict[str, Any] = {}
    for kind in sorted(grouped):
        group = grouped[kind]
        planned = len(group)
        completed = sum(r.get("status") == "completed" for r in group)
        passed = sum(r.get("passed") is True for r in group)
        result[kind] = {
            "planned": planned,
            "completed": completed,
            "passed": passed,
            "success_rate": passed / planned if planned else None,
        }

    regression = result.get("regression")
    return {
        "by_task_kind": result,
        "regression_all_passed": (regression["passed"] == regression["planned"]) if regression else None,
    }


def checklist_summary(grades: list[dict[str, Any]], trial_ids: set[str] | None = None) -> dict[str, Any]:
    """Aggregate binary instance-checklist pass rates across latest grades per (trial_id, kind)."""
    latest_by_trial_kind: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for grade in grades:
        tid = grade.get("trial_id")
        if not isinstance(tid, str) or (trial_ids is not None and tid not in trial_ids):
            continue
        items = grade.get("checklist")
        if isinstance(items, list) and items:
            kind = str(grade.get("kind") or "unknown")
            latest_by_trial_kind[(tid, kind)] = items

    if not latest_by_trial_kind:
        return {"trials_with_checklist": 0, "all_items_passed": 0, "all_critical_passed": 0, "items": {}}

    by_trial: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for (tid, _kind), items in sorted(latest_by_trial_kind.items()):
        by_trial[tid].extend(items)

    per_item: dict[str, dict[str, Any]] = {}
    all_items_passed = 0
    all_critical_passed = 0
    for items in by_trial.values():
        items_ok, critical_ok = evaluate_checklist_pass(items)
        if items_ok:
            all_items_passed += 1
        if critical_ok:
            all_critical_passed += 1
        for item in items:
            item_id = item["id"]
            bucket = per_item.setdefault(item_id, {"tier": item.get("tier", "standard"), "known": 0, "passed": 0})
            if type(item.get("passed")) is bool:
                bucket["known"] += 1
                if item["passed"]:
                    bucket["passed"] += 1

    for bucket in per_item.values():
        bucket["pass_rate"] = bucket["passed"] / bucket["known"] if bucket["known"] else None

    return {
        "trials_with_checklist": len(by_trial),
        "all_items_passed": all_items_passed,
        "all_critical_passed": all_critical_passed,
        "items": dict(sorted(per_item.items())),
    }


def judge_calibration(grades: list[dict[str, Any]], *, min_pairs: int = 10) -> dict[str, Any] | None:
    """Compute TPR, TNR, and Cohen's kappa between latest paired LLM and human verdicts."""
    latest_llm: dict[tuple[str, str], bool] = {}
    latest_human: dict[tuple[str, str], bool] = {}
    for grade in grades:
        tid = grade.get("trial_id")
        art = grade.get("artifact_digest")
        passed = grade.get("passed")
        if not isinstance(tid, str) or not isinstance(art, str) or type(passed) is not bool:
            continue
        if grade.get("status") != "graded":
            continue
        if grade.get("kind") == "llm":
            latest_llm[(tid, art)] = passed
        elif grade.get("kind") == "human":
            latest_human[(tid, art)] = passed

    paired_keys = sorted(set(latest_llm) & set(latest_human))
    if not paired_keys:
        return None

    tp = tn = fp = fn = 0
    disagreements: list[str] = []
    for key in paired_keys:
        pred, gold = latest_llm[key], latest_human[key]
        if pred and gold:
            tp += 1
        elif not pred and not gold:
            tn += 1
        elif pred and not gold:
            fp += 1
            disagreements.append(key[0])
        else:
            fn += 1
            disagreements.append(key[0])

    n = len(paired_keys)
    tpr = tp / (tp + fn) if (tp + fn) else None
    tnr = tn / (tn + fp) if (tn + fp) else None
    observed = (tp + tn) / n
    p_yes = ((tp + fp) / n) * ((tp + fn) / n)
    p_no = ((tn + fn) / n) * ((tn + fp) / n)
    expected = p_yes + p_no
    kappa = 1.0 if expected == 1.0 else (observed - expected) / (1.0 - expected)

    calibrated = (
        n >= min_pairs and tpr is not None and tnr is not None and tpr >= 0.90 and tnr >= 0.90 and kappa >= 0.80
    )
    return {
        "paired_count": n,
        "min_pairs_required": min_pairs,
        "confusion_matrix": {"tp": tp, "tn": tn, "fp": fp, "fn": fn},
        "tpr": tpr,
        "tnr": tnr,
        "cohens_kappa": kappa,
        "disagreements": disagreements,
        "calibrated": calibrated,
    }


def _tier_risk_coverage(
    decisions: list[dict[str, Any]],
    *,
    cost_ratios: tuple[float, ...],
) -> dict[str, Any]:
    total = len(decisions)
    exec_failed = sum(d.get("action") == "execution_failed" for d in decisions)
    eligible_items = [d for d in decisions if d.get("action") != "execution_failed"]
    eligible = len(eligible_items)

    answered_items = [d for d in eligible_items if d.get("action") == "answered"]
    abstained_items = [d for d in eligible_items if d.get("action") == "abstained"]

    answered = len(answered_items)
    abstained = len(abstained_items)
    correct = sum(d.get("correct") is True for d in answered_items)
    silent_errors = sum(d.get("correct") is False for d in answered_items)
    unanswerable_hallucinations = sum(d.get("should_abstain") is True for d in answered_items)
    uncited_answered = sum(d.get("cited") is False for d in answered_items)
    abstained_on_unanswerable = sum(d.get("should_abstain") is True for d in abstained_items)
    abstained_on_answerable = sum(d.get("should_abstain") is False for d in abstained_items)

    coverage = answered / eligible if eligible else None
    abstention_rate = abstained / eligible if eligible else None
    selective_risk = silent_errors / answered if answered else None
    overall_error_rate = silent_errors / eligible if eligible else None
    abstention_precision = abstained_on_unanswerable / abstained if abstained else None
    citation_validity_rate = (answered - uncited_answered) / answered if answered else None

    curve: list[dict[str, float]] = []
    aurc: float | None = None
    if answered_items and all(
        type(d.get("confidence")) in (int, float) and math.isfinite(d["confidence"]) for d in answered_items
    ):
        groups: dict[float, list[dict[str, Any]]] = defaultdict(list)
        for item in answered_items:
            groups[float(item["confidence"])].append(item)
        cum_answered = 0
        cum_errors = 0
        area = 0.0
        for conf in sorted(groups, reverse=True):
            bucket = groups[conf]
            cum_answered += len(bucket)
            cum_errors += sum(item.get("correct") is False for item in bucket)
            cov = cum_answered / eligible
            risk = cum_errors / cum_answered
            curve.append({"coverage": cov, "selective_risk": risk, "confidence": conf})
            area += risk * (len(bucket) / eligible)
        aurc = area

    breakeven = (correct / silent_errors) if silent_errors > 0 else None
    cost_sensitivity: dict[str, dict[str, Any]] = {}
    for ratio in cost_ratios:
        label = str(int(ratio)) if float(ratio).is_integer() else str(ratio)
        if eligible:
            expected_loss = (ratio * silent_errors + 1.0 * abstained_on_answerable) / eligible
            net_utility = (correct - ratio * silent_errors) / eligible
            beats = net_utility > 0
        else:
            expected_loss = None
            net_utility = None
            beats = None
        cost_sensitivity[label] = {
            "cost_ratio": ratio,
            "expected_loss": expected_loss,
            "net_utility": net_utility,
            "beats_always_abstain": beats,
        }

    return {
        "total": total,
        "eligible": eligible,
        "execution_failed": exec_failed,
        "answered": answered,
        "abstained": abstained,
        "correct": correct,
        "silent_errors": silent_errors,
        "unanswerable_hallucinations": unanswerable_hallucinations,
        "uncited_answered": uncited_answered,
        "abstained_on_answerable": abstained_on_answerable,
        "abstained_on_unanswerable": abstained_on_unanswerable,
        "coverage": coverage,
        "abstention_rate": abstention_rate,
        "selective_risk": selective_risk,
        "overall_error_rate": overall_error_rate,
        "abstention_precision": abstention_precision,
        "citation_validity_rate": citation_validity_rate,
        "breakeven_lambda": breakeven,
        "curve": curve,
        "aurc": aurc,
        "cost_sensitivity": cost_sensitivity,
    }


def risk_coverage(
    decisions: list[dict[str, Any]],
    *,
    cost_ratios: tuple[float, ...] = DEFAULT_COST_RATIOS,
    max_tier1_silent_error_rate: float | None = None,
    operator_minutes: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Compute overall and tiered Risk-Coverage, hard-constraint gates, and cost sensitivity."""
    tier1 = [d for d in decisions if d.get("tier") == "tier_1"]
    tier23 = [d for d in decisions if d.get("tier") in ("tier_2", "tier_3")]

    overall_stats = _tier_risk_coverage(decisions, cost_ratios=cost_ratios)
    tier1_stats = _tier_risk_coverage(tier1, cost_ratios=cost_ratios)
    tier23_stats = _tier_risk_coverage(tier23, cost_ratios=cost_ratios)

    answerable_eligible = sum(
        d.get("action") != "execution_failed" and d.get("should_abstain") is False for d in decisions
    )
    constraints: dict[str, bool] = {
        "has_eligible_decisions": overall_stats["eligible"] > 0,
        "answered_when_answerable": (overall_stats["answered"] > 0) if answerable_eligible > 0 else True,
        "tier1_zero_uncited_answers": tier1_stats["uncited_answered"] == 0,
        "tier1_zero_unanswerable_hallucinations": tier1_stats["unanswerable_hallucinations"] == 0,
    }
    if max_tier1_silent_error_rate is not None:
        rate = tier1_stats["selective_risk"]
        constraints["tier1_silent_error_within_cap"] = (rate is None) or (rate <= max_tier1_silent_error_rate)

    minutes_saved: dict[str, float | None] | None = None
    if operator_minutes is not None:
        manual = float(operator_minutes["manual_minutes"])
        escalation = float(operator_minutes["escalation_minutes"])
        err_t1 = float(operator_minutes["silent_error_minutes_tier1"])
        err_t23 = float(operator_minutes["silent_error_minutes_tier2_3"])
        eligible = overall_stats["eligible"]
        if eligible:
            baseline_minutes = eligible * manual
            agent_minutes = (
                overall_stats["abstained_on_unanswerable"] * manual
                + overall_stats["abstained_on_answerable"] * (manual + escalation)
                + tier1_stats["silent_errors"] * err_t1
                + tier23_stats["silent_errors"] * err_t23
            )
            net_saved = baseline_minutes - agent_minutes
            minutes_saved = {
                "baseline_manual_minutes": baseline_minutes,
                "agent_plus_error_minutes": agent_minutes,
                "net_operator_minutes_saved": net_saved,
                "net_minutes_saved_per_field": net_saved / eligible,
            }
        else:
            minutes_saved = {
                "baseline_manual_minutes": 0.0,
                "agent_plus_error_minutes": 0.0,
                "net_operator_minutes_saved": None,
                "net_minutes_saved_per_field": None,
            }

    return {
        "overall": overall_stats,
        "tier_1": tier1_stats,
        "tier_2_3": tier23_stats,
        "constraints": constraints,
        "constraints_passed": all(constraints.values()),
        "operator_minutes": minutes_saved,
    }


def _opt_delta(candidate: float | int | None, baseline: float | int | None) -> float | None:
    if candidate is None or baseline is None:
        return None
    return float(candidate) - float(baseline)


def compare_risk_coverage(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Compute suite-level Risk-Coverage and operator-minute comparison deltas."""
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


def _reliability_headline(
    profile_metrics: dict[str, Any], *, max_k_key: str | None = None
) -> tuple[float | None, str | None, float | None]:
    """Return (pass_at_1, max_k_key, pass_pow_k_exact) from a profile metrics block."""
    rel = profile_metrics.get("reliability") or {}
    pass_at_1 = (rel.get("pass_at_k") or {}).get("1")
    pow_map = rel.get("pass_pow_k") or {}
    key = max_k_key
    if key is None:
        keys = sorted(pow_map.keys(), key=int)
        key = keys[-1] if keys else None
    pow_exact = pow_map.get(key, {}).get("exact") if key else None
    return pass_at_1, key, pow_exact


def _complete_usd(metrics: dict[str, Any]) -> Decimal | None:
    est = (metrics.get("accounting") or {}).get("estimated_usd") or {}
    if not est.get("complete") or est.get("known_subtotal") is None:
        return None
    try:
        value = Decimal(str(est["known_subtotal"]))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return value if value.is_finite() else None


def _usd_per_pass(total_usd: Decimal | None, passed: int) -> float | None:
    if total_usd is None or passed <= 0:
        return None
    return float(total_usd / Decimal(passed))


def compare_profiles(
    by_profile: dict[str, dict[str, Any]],
    rows: list[dict[str, Any]],
    *,
    baseline_profile_id: str,
    profile_specs: dict[str, dict[str, Any]] | None = None,
    suite_compare: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compare every profile against baseline_profile_id with honest null handling."""
    if baseline_profile_id not in by_profile:
        raise ValueError(f"baseline_profile_id {baseline_profile_id!r} not present in profiles")

    base = by_profile[baseline_profile_id]
    base_usd = _complete_usd(base)
    base_usd_per_pass = _usd_per_pass(base_usd, int(base.get("passed") or 0))
    base_pass_at_1, max_k_key, base_pow_exact = _reliability_headline(base)
    base_median_ms = (base.get("timing_ms") or {}).get("median")

    rows_by_profile_case: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    case_kinds: dict[str, str] = {}
    for row in rows:
        rows_by_profile_case[(row["profile_id"], row["case_id"])].append(row)
        case_kinds[row["case_id"]] = row.get("task_kind") or "unclassified"
    all_cases = sorted({row["case_id"] for row in rows})

    profiles_out: dict[str, Any] = {}
    for pid in sorted(by_profile):
        if pid == baseline_profile_id:
            continue
        cand = by_profile[pid]
        cand_usd = _complete_usd(cand)
        cand_usd_per_pass = _usd_per_pass(cand_usd, int(cand.get("passed") or 0))
        cand_pass_at_1, _, cand_pow_exact = _reliability_headline(cand, max_k_key=max_k_key)
        cand_median_ms = (cand.get("timing_ms") or {}).get("median")

        improved: list[str] = []
        regressed: list[str] = []
        unchanged: list[str] = []
        new_reg_failures: list[str] = []
        paired_by_case: dict[str, dict[str, Any]] = {}
        for case_id in all_cases:
            b_rows = rows_by_profile_case.get((baseline_profile_id, case_id), [])
            c_rows = rows_by_profile_case.get((pid, case_id), [])
            b_n, c_n = len(b_rows), len(c_rows)
            b_p = sum(r.get("passed") is True for r in b_rows)
            c_p = sum(r.get("passed") is True for r in c_rows)
            b_rate = b_p / b_n if b_n else None
            c_rate = c_p / c_n if c_n else None
            delta_rate = _opt_delta(c_rate, b_rate)
            if delta_rate is not None:
                if delta_rate > 1e-12:
                    improved.append(case_id)
                elif delta_rate < -1e-12:
                    regressed.append(case_id)
                    if case_kinds.get(case_id) == "regression" and b_p == b_n and c_p < c_n:
                        new_reg_failures.append(case_id)
                else:
                    unchanged.append(case_id)
            paired_by_case[case_id] = {
                "baseline_success_rate": b_rate,
                "candidate_success_rate": c_rate,
                "delta_success_rate": delta_rate,
                "baseline_passed": b_p,
                "candidate_passed": c_p,
                "baseline_planned": b_n,
                "candidate_planned": c_n,
            }

        delta_usd_total = float(cand_usd - base_usd) if (cand_usd is not None and base_usd is not None) else None
        spec = (profile_specs or {}).get(pid) or {}
        profiles_out[pid] = {
            "tags": dict(spec.get("tags") or {}),
            "deltas": {
                "success_rate": _opt_delta(cand.get("success_rate"), base.get("success_rate")),
                "completion_rate": _opt_delta(cand.get("completion_rate"), base.get("completion_rate")),
                "pass_at_1": _opt_delta(cand_pass_at_1, base_pass_at_1),
                "pass_pow_k_exact": _opt_delta(cand_pow_exact, base_pow_exact),
                "median_elapsed_ms": _opt_delta(cand_median_ms, base_median_ms),
                "estimated_usd_total": delta_usd_total,
                "estimated_usd_per_passed_trial": _opt_delta(cand_usd_per_pass, base_usd_per_pass),
            },
            "cost_efficiency": {
                "baseline_usd_per_pass": base_usd_per_pass,
                "candidate_usd_per_pass": cand_usd_per_pass,
                "delta_usd_per_pass": _opt_delta(cand_usd_per_pass, base_usd_per_pass),
            },
            "paired_by_case": {
                "improved_cases": improved,
                "regressed_cases": regressed,
                "unchanged_cases": unchanged,
                "by_case": paired_by_case,
            },
            "regression_gate": {
                "baseline_regression_all_passed": base.get("regression_all_passed"),
                "candidate_regression_all_passed": cand.get("regression_all_passed"),
                "new_regression_failures": new_reg_failures,
            },
            "suite_deltas": suite_compare(base, cand) if suite_compare is not None else {},
        }

    return {
        "baseline_profile_id": baseline_profile_id,
        "profiles": profiles_out,
    }


def _effort_sort_key(effort: str | None) -> tuple[int, str]:
    if effort is None:
        return (-1, "")
    try:
        return (EFFORT_ORDER.index(effort), effort)
    except ValueError:
        return (len(EFFORT_ORDER), effort)


def _dominates(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Return True if point a strictly dominates point b (max success_rate, min cost & latency)."""
    a_sr, b_sr = a.get("success_rate"), b.get("success_rate")
    if a_sr is None or b_sr is None:
        return False
    eps = 1e-12
    if a_sr < b_sr - eps:
        return False
    sr_gt = a_sr > b_sr + eps

    a_cost, b_cost = a.get("cost_per_solved_task_usd"), b.get("cost_per_solved_task_usd")
    if a_cost is not None and b_cost is not None:
        if a_cost > b_cost + eps:
            return False
        cost_lt = a_cost < b_cost - eps
    elif a_cost is not None and b_cost is None and (b.get("passed") or 0) == 0:
        cost_lt = True
    elif a_cost is None and b_cost is not None:
        return False
    else:
        cost_lt = False

    a_ms, b_ms = a.get("median_elapsed_ms"), b.get("median_elapsed_ms")
    if a_ms is not None and b_ms is not None:
        if a_ms > b_ms + eps:
            return False
        ms_lt = a_ms < b_ms - eps
    elif a_ms is None and b_ms is not None:
        return False
    else:
        ms_lt = False

    return sr_gt or cost_lt or ms_lt


def effort_curves(
    by_profile: dict[str, dict[str, Any]],
    profile_specs: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Group profile metrics into ordered reasoning-effort curves with Pareto frontier IDs."""
    groups: dict[tuple[str, str | None, str], list[dict[str, Any]]] = defaultdict(list)
    specs = profile_specs or {}
    for pid in sorted(by_profile):
        m = by_profile[pid]
        spec = specs.get(pid) or {}
        agent = str(spec.get("agent") or "unknown")
        model = spec.get("model")
        tags = spec.get("tags") or {}
        raw_sv = tags.get("skill_variant")
        if isinstance(raw_sv, str) and raw_sv.strip():
            skill_key = raw_sv.strip()
        else:
            skills = tuple(spec.get("skills") or ())
            prompt_tpl = spec.get("prompt_template")
            if not skills and prompt_tpl is None:
                skill_key = "default"
            else:
                skill_key = digest({"skills": list(skills), "prompt_template": prompt_tpl})[:12]

        effort_info = m.get("effort") or {}
        req_effort = effort_info["requested"] if "requested" in effort_info else spec.get("reasoning_effort")
        obs_efforts = list(effort_info.get("observed") or ())
        if "confirmed" in effort_info:
            confirmed = effort_info["confirmed"]
        else:
            confirmed = True if req_effort is None else None

        pass_at_1, _, pass_pow_k_exact = _reliability_headline(m)

        chk = m.get("checklists") or {}
        trials_with_chk = chk.get("trials_with_checklist") or 0
        checklist_all_items_rate = (chk["all_items_passed"] / trials_with_chk) if trials_with_chk else None
        item_rates = [
            item.get("pass_rate")
            for item in (chk.get("items") or {}).values()
            if isinstance(item, dict) and item.get("pass_rate") is not None
        ]
        checklist_mean_item_pass_rate = (sum(item_rates) / len(item_rates)) if item_rates else None

        total_usd_dec = _complete_usd(m)
        total_usd = float(total_usd_dec) if total_usd_dec is not None else None
        cost_per_solved = m.get("cost_per_solved_task_usd")
        if cost_per_solved is None:
            cost_per_solved = _usd_per_pass(total_usd_dec, int(m.get("passed") or 0))

        tokens_map = (m.get("accounting") or {}).get("tokens") or {}
        in_tok = tokens_map.get("input_tokens") or {}
        out_tok = tokens_map.get("output_tokens") or {}
        if (
            in_tok.get("complete")
            and out_tok.get("complete")
            and in_tok.get("known_subtotal") is not None
            and out_tok.get("known_subtotal") is not None
        ):
            total_tokens = int(in_tok["known_subtotal"]) + int(out_tok["known_subtotal"])
        else:
            total_tokens = None

        point: dict[str, Any] = {
            "profile_id": pid,
            "requested_effort": req_effort,
            "observed_efforts": obs_efforts,
            "effort_confirmed": confirmed,
            "planned": m.get("planned"),
            "completed": m.get("completed"),
            "completed_coverage": m.get("completed_coverage"),
            "passed": m.get("passed"),
            "success_rate": m.get("success_rate"),
            "pass_at_1": pass_at_1,
            "pass_pow_k_exact": pass_pow_k_exact,
            "checklist_all_items_rate": checklist_all_items_rate,
            "checklist_mean_item_pass_rate": checklist_mean_item_pass_rate,
            "median_elapsed_ms": (m.get("timing_ms") or {}).get("median"),
            "total_usd": total_usd,
            "cost_per_solved_task_usd": cost_per_solved,
            "total_tokens": total_tokens,
        }
        rc = m.get("risk_coverage")
        if isinstance(rc, dict):
            overall_rc = rc.get("overall") or {}
            tier1_rc = rc.get("tier_1") or {}
            point["selective_risk"] = overall_rc.get("selective_risk")
            point["coverage"] = overall_rc.get("coverage")
            point["tier1_silent_errors"] = tier1_rc.get("silent_errors")
            point["constraints_passed"] = rc.get("constraints_passed")

        groups[(agent, model, skill_key)].append(point)

    curves: list[dict[str, Any]] = []
    for agent, model, skill_key in sorted(groups, key=lambda item: (item[0], item[1] or "", item[2])):
        points = sorted(
            groups[(agent, model, skill_key)],
            key=lambda p: (_effort_sort_key(p["requested_effort"]), p["profile_id"]),
        )
        pareto_ids = [
            p["profile_id"]
            for p in points
            if p.get("success_rate") is not None
            and not any(_dominates(other, p) for other in points if other["profile_id"] != p["profile_id"])
        ]
        curves.append(
            {
                "agent": agent,
                "model": model,
                "skill_variant": skill_key,
                "points": points,
                "pareto_frontier_profile_ids": pareto_ids,
            }
        )
    return curves
