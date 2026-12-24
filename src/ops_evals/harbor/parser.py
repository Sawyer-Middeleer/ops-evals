"""Strict Harbor 0.28.x TrialResult parser with bijective plan join and artifact digests."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from ..accounting import normalize_harbor_usage
from ..path_safety import linked
from ..primitives import read_json
from ..traces import inspect_trajectory
from .config import canonical_agent_signature, compile_agent_config
from .types import HarborTrialRecord, ProfileSpec

PHASE_NAMES = ("environment_setup", "agent_setup", "agent_execution", "verifier")
INFRA_EXCEPTION_TYPES = frozenset(
    {
        "EnvironmentStartTimeoutError",
        "AgentSetupTimeoutError",
        "SandboxBuildFailedError",
        "HealthcheckError",
        "SandboxLikelyOutOfMemoryError",
        "MemoryLimitExceededError",
        "SSHAccessError",
        "AddTestsDirError",
        "DownloadVerifierDirError",
        "AgentAuthenticationError",
        "ModelNotFoundError",
        "UnsupportedModelParametersError",
        "ApiRateLimitError",
        "ApiUsageLimitError",
        "ApiInternalServerError",
        "ApiOverloadedError",
        "ApiConnectionClosedError",
        "ApiResponseStalledError",
        "UnknownApiError",
        "NetworkConnectionError",
        "CancelledError",
        "harbor_trial_missing",
    }
)
TIMEOUT_EXCEPTION_TYPES = frozenset({"AgentTimeoutError", "VerifierTimeoutError", "Timeout"})


def _parse_iso_ms(started: str | None, finished: str | None) -> int | None:
    if not isinstance(started, str) or not isinstance(finished, str):
        return None
    try:
        start_dt = datetime.fromisoformat(started.replace("Z", "+00:00"))
        end_dt = datetime.fromisoformat(finished.replace("Z", "+00:00"))
    except ValueError:
        return None
    delta_ms = round((end_dt - start_dt).total_seconds() * 1000)
    return delta_ms if delta_ms >= 0 else None


def _classify_status(raw: dict[str, Any]) -> tuple[str, str | None, str | None]:
    exc = raw.get("exception_info")
    if isinstance(exc, dict) and exc:
        exc_type = str(exc.get("exception_type") or "HarborTrialException")
        if exc_type in INFRA_EXCEPTION_TYPES:
            return "failed", exc_type, "infra_error"
        if exc_type in TIMEOUT_EXCEPTION_TYPES or "timeout" in exc_type.lower():
            return "timeout", exc_type, "timeout"
        return "failed", exc_type, "agent_error"
    return "completed", None, None


def _is_contained_regular_file(folder: Path, file_path: Path) -> bool:
    """Reject symlinks/reparse points anywhere under folder or resolved paths escaping folder."""
    if linked(file_path):
        return False
    current = file_path.parent
    while current != folder:
        if linked(current):
            return False
        if current == current.parent:
            return False
        current = current.parent
    try:
        resolved_folder = folder.resolve()
        resolved_file = file_path.resolve()
    except OSError:
        return False
    return resolved_file.is_relative_to(resolved_folder) and file_path.is_file()


def _index_artifacts(trial_dir: Path) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    # Index agent-emitted artifacts first so post-agent verifier files always take precedence.
    for folder, prefix in ((trial_dir / "artifacts", ""), (trial_dir / "verifier", "verifier/")):
        if linked(folder) or not folder.is_dir():
            continue
        for file_path in sorted(folder.rglob("*")):
            if not _is_contained_regular_file(folder, file_path):
                continue
            rel = prefix + file_path.relative_to(folder).as_posix()
            data = file_path.read_bytes()
            indexed[rel] = {
                "path": str(file_path),
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
            }
    return indexed


def _normalized_segments(raw_path: str) -> tuple[str, ...]:
    cleaned = raw_path.replace("\\", "/").strip()
    parts = [part for part in PurePosixPath(cleaned).parts if part not in ("", ".")]
    return tuple(parts)


def _path_matches(expected: str, observed: Any) -> bool:
    """Match normalized paths preserving full relative segment chains (never ambiguous basename-only)."""
    if not isinstance(observed, str) or not observed.strip():
        return False
    exp_parts = _normalized_segments(expected)
    obs_parts = _normalized_segments(observed)
    if not exp_parts or not obs_parts:
        return False
    if exp_parts == obs_parts:
        return True
    if exp_parts[0] == "/":
        return False
    # Allow Harbor to resolve a relative host path (e.g. ./v1/skill -> /abs/path/v1/skill).
    return len(obs_parts) >= len(exp_parts) and obs_parts[-len(exp_parts) :] == exp_parts


def _matches_compiled_profile(agent_cfg: dict[str, Any], compiled: dict[str, Any]) -> bool:
    """Fallback matcher resilient to Harbor-injected default kwargs or resolved local paths."""
    if agent_cfg.get("name") != compiled.get("name"):
        return False
    if agent_cfg.get("model_name") != compiled.get("model_name"):
        return False
    if compiled.get("model_api_key_name") is not None and agent_cfg.get("model_api_key_name") != compiled.get(
        "model_api_key_name"
    ):
        return False
    obs_env = agent_cfg.get("env") or {}
    if not isinstance(obs_env, dict):
        return False
    for key, val in (compiled.get("env") or {}).items():
        if obs_env.get(key) != val:
            return False
    obs_kwargs = agent_cfg.get("kwargs") or {}
    if not isinstance(obs_kwargs, dict):
        return False
    for key, val in (compiled.get("kwargs") or {}).items():
        if key == "prompt_template_path" and isinstance(val, str):
            if not _path_matches(val, obs_kwargs.get(key)):
                return False
        elif obs_kwargs.get(key) != val:
            return False
    exp_skills = list(compiled.get("skills") or [])
    obs_skills = agent_cfg.get("skills") or []
    if not isinstance(obs_skills, list) or len(obs_skills) != len(exp_skills):
        return False
    return all(_path_matches(e, o) for e, o in zip(exp_skills, obs_skills, strict=True))


def _task_name_from_result(raw: dict[str, Any]) -> str:
    task_cfg = (raw.get("config") or {}).get("task") or {}
    if isinstance(task_cfg.get("path"), str) and task_cfg["path"]:
        return Path(task_cfg["path"]).name
    name = raw.get("task_name")
    if isinstance(name, str) and name:
        return name.rsplit("/", 1)[-1]
    raise ValueError("Harbor TrialResult is missing task identity")


def parse_job_results(
    plan_trials: list[dict[str, Any]],
    profiles_by_id: dict[str, ProfileSpec],
    job_dir: Path,
    *,
    task_names_by_case: dict[str, str] | None = None,
    relative_root: Path | None = None,
) -> list[HarborTrialRecord]:
    """Map Harbor TrialResult JSON files back to planned trials deterministically."""
    sig_to_profile: dict[str, str] = {}
    compiled_by_profile: dict[str, dict[str, Any]] = {}
    for profile_id, profile in profiles_by_id.items():
        compiled = compile_agent_config(profile)
        compiled_by_profile[profile_id] = compiled
        sig = canonical_agent_signature(compiled)
        if sig in sig_to_profile:
            raise ValueError(f"ambiguous Harbor agent signature between {sig_to_profile[sig]!r} and {profile_id!r}")
        sig_to_profile[sig] = profile_id

    case_by_task = {
        (task_names_by_case[t["case_id"]] if task_names_by_case else t["case_id"]): t["case_id"] for t in plan_trials
    }

    discovered: dict[tuple[str, str], list[tuple[str, Path, dict[str, Any]]]] = defaultdict(list)
    if job_dir.is_dir():
        for entry in sorted(job_dir.iterdir(), key=lambda p: p.name):
            result_path = entry / "result.json"
            if not entry.is_dir() or not result_path.is_file():
                continue
            raw = read_json(result_path)
            if not isinstance(raw, dict):
                raise ValueError(f"invalid Harbor result.json at {result_path}")
            task_name = _task_name_from_result(raw)
            if task_name not in case_by_task:
                raise ValueError(f"unexpected unplanned Harbor task {task_name!r} in {job_dir}")
            agent_cfg = (raw.get("config") or {}).get("agent") or {}
            sig = canonical_agent_signature(agent_cfg)
            profile_id = sig_to_profile.get(sig)
            if profile_id is None:
                fallback_matches = [
                    pid
                    for pid, compiled in compiled_by_profile.items()
                    if _matches_compiled_profile(agent_cfg, compiled)
                ]
                if len(fallback_matches) != 1:
                    raise ValueError(f"unexpected unplanned Harbor agent config in {result_path}")
                profile_id = fallback_matches[0]
            case_id = case_by_task[task_name]
            trial_name = str(raw.get("trial_name") or entry.name)
            discovered[(case_id, profile_id)].append((trial_name, entry, raw))

    for key in discovered:
        discovered[key].sort(key=lambda item: item[0])

    planned_by_key: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for trial in plan_trials:
        planned_by_key[(trial["case_id"], trial["profile_id"])].append(trial)
    for key in planned_by_key:
        planned_by_key[key].sort(key=lambda t: t["repetition"])

    for key, found in discovered.items():
        expected_count = len(planned_by_key.get(key, ()))
        if len(found) > expected_count:
            raise ValueError(f"unexpected extra Harbor trials for {key}: found {len(found)}, planned {expected_count}")

    records_by_id: dict[str, HarborTrialRecord] = {}
    root = relative_root or job_dir.parent
    for key, group in planned_by_key.items():
        found = discovered.get(key, [])
        for idx, trial in enumerate(group):
            profile_spec = profiles_by_id.get(trial["profile_id"])
            req_effort = profile_spec.reasoning_effort if profile_spec is not None else None
            if idx >= len(found):
                records_by_id[trial["trial_id"]] = HarborTrialRecord(
                    trial_id=trial["trial_id"],
                    case_id=trial["case_id"],
                    profile_id=trial["profile_id"],
                    repetition=trial["repetition"],
                    status="failed",
                    failure="harbor_trial_missing",
                    elapsed_ms=None,
                    timings_ms={phase: None for phase in PHASE_NAMES},
                    usage={"state": "unavailable", "tokens": None, "input_includes_cache": True},
                    verifier_rewards={},
                    harbor_trial_dir=None,
                    trajectory_path=None,
                    artifacts={},
                    raw_result_path=None,
                    failure_category="infra_error",
                    requested_effort=req_effort,
                    observed_effort=None,
                    trace_summary=None,
                )
                continue
            _, entry, raw = found[idx]
            status, failure, failure_category = _classify_status(raw)
            timings = {
                phase: _parse_iso_ms(
                    (raw.get(phase) or {}).get("started_at"), (raw.get(phase) or {}).get("finished_at")
                )
                for phase in PHASE_NAMES
            }
            agent_dir = entry / "agent"
            traj = agent_dir / "trajectory.json"
            traj_valid = not linked(agent_dir) and agent_dir.is_dir() and _is_contained_regular_file(agent_dir, traj)
            rel_trial = entry.relative_to(root).as_posix() if entry.is_relative_to(root) else str(entry)
            rel_traj = (
                traj.relative_to(root).as_posix()
                if traj_valid and traj.is_relative_to(root)
                else (str(traj) if traj_valid else None)
            )
            trace_summary = inspect_trajectory(traj, containment_root=agent_dir) if traj_valid else None
            obs_efforts = (trace_summary or {}).get("observed_efforts") or []
            observed_effort = obs_efforts[-1] if obs_efforts else None
            rel_raw = (
                (entry / "result.json").relative_to(root).as_posix()
                if entry.is_relative_to(root)
                else str(entry / "result.json")
            )
            verifier_rewards = (raw.get("verifier_result") or {}).get("rewards") or {}
            records_by_id[trial["trial_id"]] = HarborTrialRecord(
                trial_id=trial["trial_id"],
                case_id=trial["case_id"],
                profile_id=trial["profile_id"],
                repetition=trial["repetition"],
                status=status,
                failure=failure,
                elapsed_ms=_parse_iso_ms(raw.get("started_at"), raw.get("finished_at")),
                timings_ms=timings,
                usage=normalize_harbor_usage(raw.get("agent_result")),
                verifier_rewards=dict(verifier_rewards) if isinstance(verifier_rewards, dict) else {},
                harbor_trial_dir=rel_trial,
                trajectory_path=rel_traj,
                artifacts=_index_artifacts(entry),
                raw_result_path=rel_raw,
                failure_category=failure_category,
                requested_effort=req_effort,
                observed_effort=observed_effort,
                trace_summary=trace_summary,
            )

    return [records_by_id[trial["trial_id"]] for trial in plan_trials]
