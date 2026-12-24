"""JSON-only evaluation scorecards (schema_version=2) paired with `harbor view`."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
from statistics import median
from typing import Any

from .accounting import summarize_usage
from .metrics import (
    _complete_usd,
    _usd_per_pass,
    capability_vs_regression,
    checklist_summary,
    compare_profiles,
    distribution,
    effort_curves,
    judge_calibration,
    reliability_summary,
)

__all__ = ["distribution", "summarize", "write_summary"]


def _trace_diagnostics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    traces = [
        row["trace_summary"]
        for row in rows
        if isinstance(row.get("trace_summary"), dict) and row["trace_summary"].get("available") is True
    ]
    step_counts = [t["step_count"] for t in traces if type(t.get("step_count")) is int and t["step_count"] >= 0]
    tool_calls = [
        t["tool_call_count"] for t in traces if type(t.get("tool_call_count")) is int and t["tool_call_count"] >= 0
    ]
    trials_with_loops = sum(
        1 for t in traces if isinstance(t.get("repeated_tool_loops"), list) and len(t["repeated_tool_loops"]) > 0
    )
    return {
        "trials_with_trajectory": len(traces),
        "trials_with_tool_loops": trials_with_loops,
        "median_steps": median(step_counts) if step_counts else None,
        "median_tool_calls": median(tool_calls) if tool_calls else None,
    }


def _metrics(rows: list, grades: list, suite) -> dict:
    counts = Counter(row["status"] for row in rows)
    planned = len(rows)
    passed = sum(row["passed"] is True for row in rows)
    graded = sum(row["passed"] is not None for row in rows)
    row_ids = {row["trial_id"] for row in rows}
    task_split = capability_vs_regression(rows)
    return {
        "planned": planned,
        "completed": counts["completed"],
        "completed_coverage": counts["completed"] / planned if planned else None,
        "failed": counts["failed"],
        "timeout": counts["timeout"],
        "infra_errors": sum(row.get("failure_category") == "infra_error" for row in rows),
        "agent_errors": sum(row.get("failure_category") == "agent_error" for row in rows),
        "duplicate": counts["duplicate"],
        "pending_execution": counts["pending"],
        "graded": graded,
        "passed": passed,
        "workflow_failed": graded - passed,
        "pending_grading": sum(row["status"] == "completed" and row["passed"] is None for row in rows),
        "success_rate": passed / planned if planned else None,
        "completion_rate": counts["completed"] / planned if planned else None,
        "timing_ms": distribution([row["elapsed_ms"] for row in rows]),
        "scores": {
            key: distribution([row["scores"].get(key) for row in rows])
            for key in sorted({key for row in rows for key in row["scores"]})
        },
        "by_task_kind": task_split["by_task_kind"],
        "regression_all_passed": task_split["regression_all_passed"],
        "checklists": checklist_summary(grades, trial_ids=row_ids),
        "trace_diagnostics": _trace_diagnostics(rows),
        **suite.metrics(rows),
    }


def summarize(
    plan: dict,
    results: list,
    grades: list,
    suite,
    *,
    viewer_command: str | None = None,
    baseline_profile_id: str | None = None,
) -> dict:
    """Reduce immutable plan, execution records, and appended grades into summary.json v2."""
    trials = plan["trials"]
    trial_ids = {trial["trial_id"] for trial in trials}
    if len(trial_ids) != len(trials):
        raise ValueError("duplicate trial identity in plan")
    results_by_trial = defaultdict(list)
    grades_by_trial = defaultdict(dict)
    for record in results:
        if record.get("status") not in ("completed", "failed", "timeout", "duplicate"):
            raise ValueError("unsupported result status")
        results_by_trial[record["trial_id"]].append(record)
    for grade in grades:
        if grade.get("kind") not in ("deterministic", "llm", "human") or grade.get("status") not in (
            "graded",
            "pending",
            "error",
        ):
            raise ValueError("unsupported grade kind or status")
        if grade.get("passed") is not None and type(grade["passed"]) is not bool:
            raise ValueError("grade passed must be boolean or null")
        grades_by_trial[grade["trial_id"]][grade["kind"]] = grade

    cases = {case["id"]: case for case in plan["dataset"]["cases"]}
    experiment = plan.get("experiment") or {}
    judge = experiment.get("judge") or {"kind": suite.default_judge}
    rows = []
    for trial in trials:
        tid = trial["trial_id"]
        attempts = results_by_trial[tid]
        result = attempts[0] if attempts else {}
        status = result.get("status", "pending")
        current = grades_by_trial[tid]
        deterministic = current.get("deterministic", {})
        case = cases[trial["case_id"]]
        judgment = None
        if suite.needs_judgment(case):
            if current.get("human", {}).get("status") == "graded":
                judgment = "human"
            elif judge.get("kind") in ("llm", "human"):
                judgment = judge["kind"]
        required = ["deterministic"] + ([judgment] if judgment else [])
        selected = [current.get(kind, {}) for kind in required]
        passed = None
        if status == "completed":
            if any(g.get("status") == "graded" and g.get("passed") is False for g in selected):
                passed = False
            elif all(g.get("status") == "graded" and g.get("passed") is True for g in selected):
                passed = True
        checks = (
            deterministic.get("checks", {}) if deterministic.get("status") == "graded" and status == "completed" else {}
        )
        scores = current.get("llm", {}).get("scores", {})
        rows.append(
            {
                "trial_id": tid,
                "case_id": trial["case_id"],
                "task_kind": case.get("task_kind") or "unclassified",
                "profile_id": trial["profile_id"],
                "repetition": trial.get("repetition"),
                "status": status,
                "failure_category": result.get("failure_category"),
                "requested_effort": (
                    result.get("requested_effort")
                    if result.get("requested_effort") is not None
                    else (trial.get("profile") or {}).get("reasoning_effort")
                ),
                "observed_effort": result.get("observed_effort"),
                "trace_summary": result.get("trace_summary"),
                "passed": passed,
                "scores": scores if isinstance(scores, dict) else {},
                "elapsed_ms": result.get("elapsed_ms"),
                "judgment": judgment,
                "required_grades": required,
                "harbor_trial_dir": result.get("harbor_trial_dir"),
                "trajectory_path": result.get("trajectory_path"),
                **suite.observations(case, result, checks, deterministic),
            }
        )

    by_case = {
        case_id: _metrics([row for row in rows if row["case_id"] == case_id], grades, suite)
        for case_id in sorted({r["case_id"] for r in rows})
    }
    for case_id, metrics in by_case.items():
        case_trials = {r["trial_id"] for r in rows if r["case_id"] == case_id}
        metrics["accounting"] = summarize_usage(
            [r for r in results if r["trial_id"] in case_trials], metrics["planned"]
        )

    profile_specs = {p["id"]: p for p in experiment.get("profiles", []) if isinstance(p, dict) and "id" in p}
    by_profile: dict[str, dict[str, Any]] = {}
    for profile_id in sorted({r["profile_id"] for r in rows}):
        profile_rows = [row for row in rows if row["profile_id"] == profile_id]
        profile_trial_ids = {row["trial_id"] for row in profile_rows}
        metrics = _metrics(profile_rows, grades, suite)
        metrics["reliability"] = reliability_summary(profile_rows)
        metrics["accounting"] = summarize_usage(
            [r for r in results if r["trial_id"] in profile_trial_ids], len(profile_rows)
        )
        metrics["cost_per_solved_task_usd"] = _usd_per_pass(_complete_usd(metrics), int(metrics.get("passed") or 0))
        spec = profile_specs.get(profile_id) or {}
        req_effort = spec.get("reasoning_effort")
        if req_effort is None:
            req_effort = next(
                (r.get("requested_effort") for r in profile_rows if r.get("requested_effort") is not None), None
            )
        observed_set: set[str] = set()
        for r in profile_rows:
            if isinstance(r.get("observed_effort"), str) and r["observed_effort"].strip():
                observed_set.add(r["observed_effort"].strip())
            ts = r.get("trace_summary")
            if isinstance(ts, dict):
                for item in ts.get("observed_efforts") or ():
                    if isinstance(item, str) and item.strip():
                        observed_set.add(item.strip())
        observed = sorted(observed_set)
        confirmed = True if (req_effort is None or req_effort in observed) else (False if observed else None)
        metrics["effort"] = {
            "requested": req_effort,
            "observed": observed,
            "confirmed": confirmed,
        }
        by_profile[profile_id] = metrics

    curves = effort_curves(by_profile, profile_specs)
    effective_baseline = baseline_profile_id or experiment.get("baseline_profile_id")
    comparison = None
    if isinstance(effective_baseline, str) and effective_baseline in by_profile:
        suite_cmp = getattr(suite, "compare_metrics", None)
        comparison = compare_profiles(
            by_profile,
            rows,
            baseline_profile_id=effective_baseline,
            profile_specs=profile_specs,
            suite_compare=suite_cmp,
        )

    candidate_records = [r for r in results if r["trial_id"] in trial_ids]
    judge_records = [
        {**grades_by_trial[tid]["llm"].get("judge_execution", {}), "trial_id": tid}
        for tid in (t["trial_id"] for t in trials)
        if "llm" in grades_by_trial[tid]
    ]
    expected_judges = (
        sum(suite.needs_judgment(cases[t["case_id"]]) for t in trials)
        if judge.get("kind") == "llm"
        else len(judge_records)
    )
    summary: dict[str, Any] = {
        "schema_version": 2,
        "plan_id": plan["plan_id"],
        "totals": _metrics(rows, grades, suite),
        "judge_calibration": judge_calibration([g for g in grades if g["trial_id"] in trial_ids]),
        "by_case": by_case,
        "by_profile": by_profile,
        "effort_curves": curves,
        "comparison": comparison,
        "trials": rows,
        "viewer": {"command": viewer_command, "jobs_dir": "harbor-jobs"},
        "dataset": {
            key: plan["dataset"].get(key) for key in ("id", "split", "label_review_status", *suite.dataset_fields)
        },
        "accounting": {
            "candidate": summarize_usage(candidate_records, len(trials)),
            "judge": summarize_usage(judge_records, expected_judges),
        },
        "evidence": {"plan": deepcopy(plan), "results": deepcopy(results), "grades": deepcopy(grades)},
        "coverage": {
            "unplanned_results": sum(r["trial_id"] not in trial_ids for r in results),
            "unplanned_grades": sum(g["trial_id"] not in trial_ids for g in grades),
            "extra_attempt_records": sum(
                max(0, len(records) - 1) for tid, records in results_by_trial.items() if tid in trial_ids
            ),
        },
        "limitations": [
            "Input data and candidate outputs are untrusted.",
            "Repeated trials measure consistency (pass^k) on the same cases, not independent new tasks.",
            "Known token and cost subtotals omit unknown usage; inspect trajectories via `harbor view`.",
            "API-equivalent and Harbor native cost estimates exclude Modal compute and fixed subscriptions.",
        ],
    }
    return summary


def write_summary(summary: dict, output_dir: str | Path, *, viewer_command: str | None = None) -> dict:
    """Write summary.json v2 (zero HTML generation; use `harbor view` for trajectory inspection)."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    if viewer_command is not None and isinstance(summary.get("viewer"), dict):
        summary["viewer"]["command"] = viewer_command
    json_path = output_dir / "summary.json"
    serialized = json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False)
    json_path.write_text(serialized + "\n", encoding="utf-8")
    return {"json": str(json_path), "viewer_command": (summary.get("viewer") or {}).get("command")}
