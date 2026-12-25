"""Validate frozen Harbor experiment configs (schema v2) and expand reproducible trial plans."""

from __future__ import annotations

import random
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from .grading import VALID_CHECKLIST_TIERS, VALID_JUDGE_MODES
from .harbor import (
    MAX_TIMEOUT_SECONDS,
    MIN_TIMEOUT_SECONDS,
    ProfileSpec,
    validate_profile,
    validate_profiles_bijective,
    validate_user_agent,
)
from .path_safety import file_manifest, linked
from .primitives import digest, safe_id

VALID_TASK_KINDS = frozenset({"capability", "regression"})

__all__ = ["expand_matrix", "plan_experiment", "validate_judge"]


def _materialized_profile(raw: dict[str, Any], spec: ProfileSpec) -> dict[str, Any]:
    out = deepcopy(raw)
    out["id"] = spec.id
    out["agent"] = spec.agent
    if spec.model is not None:
        out["model"] = spec.model
    if spec.reasoning_effort is not None:
        out["reasoning_effort"] = spec.reasoning_effort
    if spec.skills or "skills" in out:
        out["skills"] = list(spec.skills)
    if spec.prompt_template is not None:
        out["prompt_template"] = spec.prompt_template
    if spec.api_key_env is not None:
        out["api_key_env"] = spec.api_key_env
    if spec.agent_kwargs or "agent_kwargs" in out:
        out["agent_kwargs"] = deepcopy(spec.agent_kwargs)
    if spec.env or "env" in out:
        out["env"] = dict(spec.env)
    if spec.tags or "tags" in out:
        out["tags"] = dict(spec.tags)
    return out


def _identity(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


def _integer(value: object, name: str, minimum: int = 1, maximum: int | None = None) -> int:
    if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
        bound = f"in {minimum}..{maximum}" if maximum is not None else f">= {minimum}"
        raise ValueError(f"{name} must be an integer {bound}")
    return value


def expand_matrix(matrix: dict[str, Any]) -> list[dict[str, Any]]:
    """Expand a {models, efforts?, skill_variants?} matrix into concrete Harbor profile dicts with tags."""
    if not isinstance(matrix, dict):
        raise ValueError("experiment.matrix must be a JSON object")
    models = matrix.get("models")
    if not isinstance(models, list) or not models:
        raise ValueError("experiment.matrix.models must be a nonempty list")

    has_efforts = "efforts" in matrix and matrix["efforts"] is not None
    efforts: list[str | None]
    if has_efforts:
        raw_efforts = matrix["efforts"]
        if (
            not isinstance(raw_efforts, list)
            or not raw_efforts
            or any(not isinstance(e, str) or not e.strip() for e in raw_efforts)
        ):
            raise ValueError("experiment.matrix.efforts must be a nonempty list of strings")
        efforts = [e.strip() for e in raw_efforts]
        has_variants = "skill_variants" in matrix and matrix["skill_variants"] is not None
        variants = matrix["skill_variants"] if has_variants else [{"id": "default", "skills": []}]
    else:
        efforts = [None]
        has_variants = True
        variants = matrix.get("skill_variants")

    if not isinstance(variants, list) or not variants:
        raise ValueError("experiment.matrix.skill_variants must be a nonempty list")

    expanded: list[dict[str, Any]] = []
    for model_entry in models:
        if not isinstance(model_entry, dict):
            raise ValueError("matrix.models entries must be objects")
        model_id = safe_id(model_entry.get("id"))
        for effort in efforts:
            for variant_entry in variants:
                if not isinstance(variant_entry, dict):
                    raise ValueError("matrix.skill_variants entries must be objects")
                variant_id = safe_id(variant_entry.get("id"))
                merged = deepcopy(model_entry)
                if has_efforts:
                    merged["reasoning_effort"] = effort
                    merged["id"] = (
                        safe_id(f"{model_id}__{effort}__{variant_id}")
                        if has_variants
                        else safe_id(f"{model_id}__{effort}")
                    )
                else:
                    merged["id"] = safe_id(f"{model_id}__{variant_id}")
                if "skills" in variant_entry:
                    merged["skills"] = deepcopy(variant_entry["skills"])
                if "prompt_template" in variant_entry and variant_entry["prompt_template"] is not None:
                    merged["prompt_template"] = variant_entry["prompt_template"]
                if "agent_kwargs" in variant_entry and isinstance(variant_entry["agent_kwargs"], dict):
                    base_kwargs = deepcopy(merged.get("agent_kwargs") or {})
                    base_kwargs.update(variant_entry["agent_kwargs"])
                    merged["agent_kwargs"] = base_kwargs
                tags = dict(merged.get("tags") or {})
                tags.update(dict(variant_entry.get("tags") or {}))
                tags["model_group"] = model_id
                tags["skill_variant"] = variant_id
                if has_efforts and effort is not None:
                    tags["effort_requested"] = effort
                    tags["effort"] = effort
                merged["tags"] = tags
                expanded.append(merged)
    return expanded


def _hash_skill_directories(profiles: list[dict[str, Any]], *, base_dir: Path | None = None) -> dict[str, str]:
    """Verify every local skill directory exists and compute content-addressed SHA-256 digests."""
    digests: dict[str, str] = {}
    for profile in profiles:
        for raw_skill in profile.get("skills") or ():
            if raw_skill in digests:
                continue
            candidate = Path(raw_skill)
            if not candidate.is_absolute() and base_dir is not None:
                candidate = base_dir / candidate
            if linked(candidate) or not candidate.is_dir():
                raise ValueError(f"local skill directory does not exist or is linked: {raw_skill!r}")
            digests[raw_skill] = digest(file_manifest(candidate))
    return digests


def validate_judge(judge: dict, *, suite) -> dict:
    """Validate experiment judge specification."""
    if not isinstance(judge, dict):
        raise ValueError("judge must be an object")
    kind = judge.get("kind")
    if kind in ("deterministic", "human"):
        if set(judge) != {"kind"}:
            raise ValueError(f"{kind} judge accepts no extra settings")
        return {"kind": kind}
    if kind != "llm":
        raise ValueError(f"unsupported judge kind: {kind!r}")
    allowed = {"kind", "profile", "mode", "threshold", "tool_using"}
    unknown = set(judge) - allowed
    if unknown:
        raise ValueError(f"unsupported llm judge fields: {sorted(unknown)}")
    validate_profile(judge.get("profile"))
    mode = judge.get("mode", "rubric")
    if mode not in VALID_JUDGE_MODES:
        raise ValueError(f"unsupported judge mode: {mode!r}")
    threshold = judge.get("threshold")
    if mode in ("rubric", "both"):
        if type(threshold) is not int or not 1 <= threshold <= 5:
            raise ValueError("llm judge rubric mode requires integer threshold in 1..5")
        if not suite.judge_dimensions or "judge" not in suite.prompts:
            raise ValueError(f"{suite.workflow} does not define an LLM rubric")
    elif threshold is not None:
        raise ValueError("checklist-only judge does not use numeric threshold")
    tool_using = judge.get("tool_using", False)
    if type(tool_using) is not bool:
        raise ValueError("judge.tool_using must be boolean")
    return {
        "kind": "llm",
        "profile": deepcopy(judge["profile"]),
        "mode": mode,
        **({"threshold": threshold} if threshold is not None else {}),
        "tool_using": tool_using,
    }


def plan_experiment(
    experiment: dict,
    dataset: dict,
    corpus: dict,
    *,
    suite=None,
    skill_base_dir: Path | None = None,
) -> dict:
    """Return a detached, content-addressed supervisor plan (schema_version=2). Never send to candidates."""
    experiment, dataset, corpus = deepcopy((experiment, dataset, corpus))
    if experiment.get("schema_version") != 2:
        raise ValueError("Harbor experiment requires schema_version == 2")
    if dataset.get("schema_version") not in (1, 2):
        raise ValueError("dataset schema_version must be 1 or 2")
    _identity(experiment.get("id"), "experiment.id")
    for key in ("workflow_revision", "grader_revision", "runner"):
        _identity(experiment.get(key), key)
    _identity(experiment.get("workflow"), "workflow")
    for key in ("repetitions", "concurrency"):
        _integer(experiment.get(key), key)
    _integer(experiment.get("timeout_seconds"), "timeout_seconds", MIN_TIMEOUT_SECONDS, MAX_TIMEOUT_SECONDS)
    if type(experiment.get("seed")) is not int:
        raise ValueError("seed must be an integer")

    if experiment.get("matrix") is not None:
        if experiment.get("profiles") is not None:
            raise ValueError("specify either experiment.profiles or experiment.matrix, not both")
        experiment["profiles"] = expand_matrix(experiment["matrix"])

    profiles = experiment.get("profiles")
    if not isinstance(profiles, list) or not profiles:
        raise ValueError("profiles must be nonempty")
    validated_profiles = [validate_profile(profile) for profile in profiles]
    validate_profiles_bijective(validated_profiles)
    profiles = [_materialized_profile(raw, spec) for raw, spec in zip(profiles, validated_profiles, strict=True)]
    experiment["profiles"] = profiles

    if suite is not None and not suite.supports_oracle and any(p.agent == "oracle" for p in validated_profiles):
        raise ValueError(f"workflow {experiment['workflow']} does not support oracle profiles")

    if suite is not None:
        iface = experiment.get("interface", suite.default_interface)
        if not isinstance(iface, str) or iface not in suite.interfaces:
            raise ValueError(
                f"workflow {experiment['workflow']} does not support interface {iface!r}; "
                f"supported: {list(suite.interfaces)}"
            )
        experiment["interface"] = iface

    baseline_id = experiment.get("baseline_profile_id")
    if baseline_id is not None:
        profile_ids = {p.id for p in validated_profiles}
        if not isinstance(baseline_id, str) or baseline_id not in profile_ids:
            raise ValueError(f"baseline_profile_id {baseline_id!r} must match one of {sorted(profile_ids)}")

    if experiment.get("user_agent") is not None:
        if suite is not None and not suite.supports_user_agent:
            raise ValueError(f"workflow {experiment['workflow']} does not support user_agent")
        validate_user_agent(experiment["user_agent"], validated_profiles)

    if suite is not None and experiment.get("judge") is not None:
        experiment["judge"] = validate_judge(experiment["judge"], suite=suite)

    skill_digests = _hash_skill_directories(profiles, base_dir=skill_base_dir)

    _identity(dataset.get("id"), "dataset.id")
    _identity(dataset.get("split"), "dataset.split")
    cases = dataset.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases must be nonempty")
    ids = set()
    for case in cases:
        case_id = _identity(case.get("id"), "case.id")
        if case_id in ids:
            raise ValueError("duplicate case id")
        ids.add(case_id)
        if not isinstance(case.get("input"), dict) or not isinstance(case.get("expected"), dict):
            raise ValueError("case needs input and hidden expected objects")
        kind = case.get("task_kind")
        if kind is not None and kind not in VALID_TASK_KINDS:
            raise ValueError(f"case {case_id} has invalid task_kind {kind!r}; expected {sorted(VALID_TASK_KINDS)}")
        checklist = case["expected"].get("checklist")
        if checklist is not None:
            if not isinstance(checklist, list) or any(
                not isinstance(item, dict)
                or not isinstance(item.get("id"), str)
                or not item["id"].strip()
                or item.get("tier", "standard") not in VALID_CHECKLIST_TIERS
                for item in checklist
            ):
                raise ValueError(f"case {case_id} expected.checklist contains invalid entries")

    if not re.fullmatch(r"[0-9a-f]{64}", corpus.get("digest", "")):
        raise ValueError("corpus digest must be SHA-256")

    identity: dict[str, Any] = {
        "schema_version": 2,
        "experiment": experiment,
        "dataset": dataset,
        "corpus": corpus,
    }
    if skill_digests:
        identity["skill_digests"] = skill_digests
    plan_id = digest(identity)
    trials = []
    for case in cases:
        for profile in profiles:
            for repetition in range(1, experiment["repetitions"] + 1):
                key = {"plan_id": plan_id, "case_id": case["id"], "profile_id": profile["id"], "repetition": repetition}
                trials.append(
                    {
                        "trial_id": digest(key),
                        "case_id": case["id"],
                        "profile_id": profile["id"],
                        "repetition": repetition,
                        "profile": deepcopy(profile),
                        "timeout_seconds": experiment["timeout_seconds"],
                    }
                )
    random.Random(experiment["seed"]).shuffle(trials)
    return {
        **identity,
        "plan_id": plan_id,
        "dataset_digest": digest(dataset),
        "expected_trial_count": len(trials),
        "trials": trials,
    }
