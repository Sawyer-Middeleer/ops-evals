"""Shared artifact identity, deterministic/checklist grading, judge requests, and human review validation."""

from __future__ import annotations

from typing import Any

from .primitives import digest

VALID_CHECKLIST_TIERS = frozenset({"critical", "standard"})
VALID_JUDGE_MODES = frozenset({"rubric", "checklist", "both"})


def evaluate_checklist_pass(items: list[dict[str, Any]]) -> tuple[bool, bool]:
    """Return (all_items_passed, all_critical_passed) across checklist items."""
    all_items_passed = all(item.get("passed") is True for item in items)
    critical = [item for item in items if item.get("tier") == "critical"]
    all_critical_passed = all(item.get("passed") is True for item in (critical or items))
    return all_items_passed, all_critical_passed


def artifact_digest(result: dict) -> str:
    """Compute immutable trial identity; pricing is a derived view excluded from the hash."""
    execution = {key: value for key, value in result.items() if key != "cost"}
    return digest(execution)


def deterministic_grade(result: dict, checks: dict[str, bool], **details) -> dict:
    return {
        **details,
        "trial_id": result["trial_id"],
        "kind": "deterministic",
        "status": "graded",
        "passed": all(checks.values()),
        "checks": checks,
        "artifact_digest": artifact_digest(result),
    }


def checklist_grade(
    result: dict,
    items: list[dict[str, Any]],
    *,
    kind: str = "deterministic",
    rubric_revision: str | None = None,
    judge_execution: dict[str, Any] | None = None,
    rationale: str | None = None,
    require_all_criteria: bool = True,
) -> dict[str, Any]:
    """Reduce instance-specific binary checklist items into a grade record."""
    if not isinstance(items, list) or not items:
        raise ValueError("checklist_grade requires a nonempty list of checklist items")
    normalized = []
    seen_ids: set[str] = set()
    for item in items:
        item_id = item.get("id")
        tier = item.get("tier", "standard")
        passed = item.get("passed")
        if not isinstance(item_id, str) or not item_id.strip() or item_id in seen_ids:
            raise ValueError(f"duplicate or invalid checklist item id: {item_id!r}")
        if tier not in VALID_CHECKLIST_TIERS:
            raise ValueError(f"unsupported checklist tier: {tier!r}")
        if type(passed) is not bool:
            raise ValueError(f"checklist item {item_id!r} requires boolean passed")
        seen_ids.add(item_id)
        normalized.append(
            {
                "id": item_id,
                "criterion": str(item.get("criterion") or ""),
                "tier": tier,
                "passed": passed,
                "evidence": str(item.get("evidence") or ""),
            }
        )
    all_items_passed, all_critical_passed = evaluate_checklist_pass(normalized)
    passed_verdict = all_items_passed if require_all_criteria else all_critical_passed
    pass_rate = sum(item["passed"] for item in normalized) / len(normalized)
    record: dict[str, Any] = {
        "trial_id": result["trial_id"],
        "kind": kind,
        "status": "graded",
        "passed": passed_verdict,
        "all_items_passed": all_items_passed,
        "all_critical_passed": all_critical_passed,
        "checklist": normalized,
        "checklist_pass_rate": pass_rate,
        "artifact_digest": artifact_digest(result),
    }
    if rubric_revision is not None:
        record["rubric_revision"] = rubric_revision
    if judge_execution is not None:
        record["judge_execution"] = judge_execution
    if rationale is not None:
        record["rationale"] = rationale
    return record


def judge_request(
    result: dict,
    profile: dict,
    *,
    prompt: str,
    rubric_revision: str,
    dimensions: tuple[str, ...] = (),
    checklist_items: list[dict[str, Any]] | None = None,
    mode: str = "rubric",
    timeout_seconds: int = 180,
    threshold: int | None = None,
    tool_using: bool = False,
) -> dict:
    if mode not in VALID_JUDGE_MODES:
        raise ValueError(f"unsupported judge mode: {mode!r}")
    properties: dict[str, Any] = {
        "rationale": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "string"}},
    }
    required = ["rationale", "evidence"]
    if mode in ("rubric", "both"):
        if not dimensions or type(threshold) is not int or not 1 <= threshold <= 5:
            raise ValueError("rubric judge mode requires dimensions and integer threshold in 1..5")
        properties["scores"] = {
            "type": "object",
            "additionalProperties": False,
            "required": list(dimensions),
            "properties": {d: {"type": "integer", "minimum": 1, "maximum": 5} for d in dimensions},
        }
        required.append("scores")
    if mode in ("checklist", "both"):
        if not checklist_items:
            raise ValueError("checklist judge mode requires checklist_items")
        properties["checklist"] = {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "passed", "evidence"],
                "properties": {
                    "id": {"type": "string"},
                    "passed": {"type": "boolean"},
                    "evidence": {"type": "string"},
                },
            },
        }
        required.append("checklist")

    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": required,
        "properties": properties,
    }
    artifact = artifact_digest(result)
    rubric = digest(
        {
            "prompt_revision": rubric_revision,
            "schema": schema,
            "threshold": threshold,
            "mode": mode,
            "checklist_items": checklist_items or [],
        }
    )
    identity = digest({"artifact": artifact, "profile": profile, "rubric": rubric, "prompt": prompt})
    return {
        "kind": "judge",
        "mode": mode,
        "tool_using": bool(tool_using),
        "trial_id": "judge-" + identity[:24],
        "candidate_trial_id": result["trial_id"],
        "profile_id": profile["id"],
        "profile": profile,
        "prompt": prompt,
        "output_schema": schema,
        "checklist_items": checklist_items or [],
        "timeout_seconds": timeout_seconds,
        "threshold": threshold,
        "rubric_revision": rubric,
        "artifact_digest": artifact,
    }


def judge_grade(request: dict, execution: dict, *, require_all_criteria: bool = True) -> dict:
    mode = request.get("mode", "rubric")
    output = execution.get("output") or {}
    completed = execution.get("status") == "completed" and isinstance(output, dict)

    scores: dict[str, int] = {}
    rubric_valid = True
    rubric_passed = True
    if mode in ("rubric", "both"):
        dimensions = request["output_schema"]["properties"]["scores"]["required"]
        raw_scores = output.get("scores", {}) if completed else {}
        rubric_valid = (
            completed
            and isinstance(raw_scores, dict)
            and all(type(raw_scores.get(d)) is int and 1 <= raw_scores[d] <= 5 for d in dimensions)
        )
        if rubric_valid:
            scores = {d: raw_scores[d] for d in dimensions}
            rubric_passed = all(scores[d] >= request["threshold"] for d in dimensions)
        else:
            rubric_passed = False

    checklist_out: list[dict[str, Any]] = []
    checklist_valid = True
    checklist_passed = True
    all_items_passed: bool | None = None
    all_critical_passed: bool | None = None
    if mode in ("checklist", "both"):
        expected_items = {item["id"]: item for item in request.get("checklist_items", [])}
        raw_list = output.get("checklist") if completed else None
        if isinstance(raw_list, list):
            by_id: dict[str, dict[str, Any]] = {}
            duplicate_or_malformed = False
            for entry in raw_list:
                if not isinstance(entry, dict):
                    duplicate_or_malformed = True
                    break
                iid = entry.get("id")
                if not isinstance(iid, str) or iid in by_id:
                    duplicate_or_malformed = True
                    break
                by_id[iid] = entry
            checklist_valid = (
                not duplicate_or_malformed
                and len(raw_list) == len(expected_items)
                and set(by_id) == set(expected_items)
                and all(type(by_id[iid].get("passed")) is bool for iid in expected_items)
            )
            if checklist_valid:
                for iid, spec in expected_items.items():
                    checklist_out.append(
                        {
                            "id": iid,
                            "criterion": spec.get("criterion", ""),
                            "tier": spec.get("tier", "standard"),
                            "passed": by_id[iid]["passed"],
                            "evidence": str(by_id[iid].get("evidence") or ""),
                        }
                    )
                all_items_passed, all_critical_passed = evaluate_checklist_pass(checklist_out)
                checklist_passed = all_items_passed if require_all_criteria else all_critical_passed
            else:
                checklist_passed = False
        else:
            checklist_valid = False
            checklist_passed = False

    valid = completed and rubric_valid and checklist_valid
    record: dict[str, Any] = {
        "trial_id": request["candidate_trial_id"],
        "kind": "llm",
        "mode": mode,
        "status": "graded" if valid else "error",
        "passed": (rubric_passed and checklist_passed) if valid else None,
        "scores": scores,
        "rationale": output.get("rationale") if isinstance(output, dict) else None,
        "evidence": output.get("evidence") if isinstance(output, dict) else None,
        "artifact_digest": request["artifact_digest"],
        "rubric_revision": request["rubric_revision"],
        "judge_execution": execution,
    }
    if checklist_out:
        record["checklist"] = checklist_out
        record["checklist_pass_rate"] = sum(i["passed"] for i in checklist_out) / len(checklist_out)
        record["all_items_passed"] = all_items_passed
        record["all_critical_passed"] = all_critical_passed
        record["checklist_passed"] = checklist_passed
    return record


def zero_side_effects_check(
    *,
    state_mutated: bool,
    write_tool_calls: list[dict[str, Any]],
    abstained_explicitly: bool,
) -> dict[str, Any]:
    """Verify explicit abstention on infeasible tasks with zero DB mutations or mutating MCP calls/attempts."""
    mutating_calls = [
        entry
        for entry in write_tool_calls
        if isinstance(entry, dict)
        and (
            entry.get("write") is True
            or entry.get("write_attempted") is True
            or ("write" not in entry and "write_attempted" not in entry)
        )
    ]
    return {
        "passed": bool(abstained_explicitly) and not state_mutated and len(mutating_calls) == 0,
        "abstained_explicitly": bool(abstained_explicitly),
        "state_mutated": bool(state_mutated),
        "mutating_call_count": len(mutating_calls),
    }


def validate_human_reviews(reviews: list[dict], results: list[dict]) -> list[dict]:
    known = {r["trial_id"]: r for r in results}
    seen = set()
    for review in reviews:
        tid = review.get("trial_id")
        if tid in seen or tid not in known or review.get("artifact_digest") != artifact_digest(known[tid]):
            raise ValueError("Duplicate, unknown, or stale human review")
        if (
            review.get("kind") != "human"
            or review.get("status") != "graded"
            or type(review.get("passed")) is not bool
            or not review.get("rationale")
        ):
            raise ValueError("Human review needs a verdict and rationale")
        seen.add(tid)
    return reviews
