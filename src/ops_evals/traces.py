"""Stdlib-only ATIF trajectory.json inspector with symlink containment and tool-loop diagnostics."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .path_safety import linked


def _is_contained_regular_file(folder: Path, file_path: Path) -> bool:
    """Reject symlinks/reparse points under folder or resolved paths escaping folder."""
    try:
        resolved_folder = folder.resolve()
        resolved_file = file_path.resolve()
    except OSError:
        return False
    if linked(folder) or linked(resolved_folder) or linked(file_path) or linked(resolved_file):
        return False
    if resolved_file == resolved_folder or not resolved_file.is_relative_to(resolved_folder):
        return False

    rel = resolved_file.relative_to(resolved_folder)
    cur = resolved_folder
    for part in rel.parts:
        cur = cur / part
        if linked(cur):
            return False

    raw_start = file_path if file_path.is_absolute() else (Path.cwd() / file_path)
    current = raw_start.parent
    while True:
        if linked(current):
            return False
        try:
            if current.resolve() == resolved_folder:
                break
        except OSError:
            return False
        if current == current.parent:
            return False
        current = current.parent

    return resolved_file.is_file()


def _unavailable_summary() -> dict[str, Any]:
    return {
        "available": False,
        "step_count": None,
        "agent_step_count": None,
        "tool_call_count": None,
        "tool_error_count": None,
        "observed_efforts": [],
        "has_reasoning_content": None,
        "repeated_tool_loops": [],
    }


def _is_result_error(result: dict[str, Any]) -> bool:
    if result.get("is_error") is True:
        return True
    extra = result.get("extra")
    if isinstance(extra, dict):
        if extra.get("is_error") is True or extra.get("tool_result_is_error") is True:
            return True
    return False


def _canonical_args_digest(arguments: Any) -> str:
    payload = arguments if arguments is not None else {}
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _record_effort(seen: list[str], value: Any) -> None:
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    elif type(value) in (int, float):
        text = str(value)
        if text not in seen:
            seen.append(text)


def inspect_trajectory(path: Path | None, *, containment_root: Path | None = None) -> dict[str, Any]:
    """Safely parse an ATIF trajectory.json and return bounded step, effort, error, and loop diagnostics."""
    if path is None:
        return _unavailable_summary()
    file_path = Path(path)
    root = Path(containment_root) if containment_root is not None else file_path.parent
    if not _is_contained_regular_file(root, file_path):
        return _unavailable_summary()
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return _unavailable_summary()
    if not isinstance(data, dict):
        return _unavailable_summary()
    steps = data.get("steps")
    if not isinstance(steps, list):
        return _unavailable_summary()

    observed_efforts: list[str] = []
    agent = data.get("agent")
    if isinstance(agent, dict):
        _record_effort(observed_efforts, agent.get("reasoning_effort"))
        agent_extra = agent.get("extra")
        if isinstance(agent_extra, dict):
            _record_effort(observed_efforts, agent_extra.get("reasoning_effort"))

    tool_error_count = 0
    error_by_call_id: dict[str, bool] = {}
    for step in steps:
        if not isinstance(step, dict):
            continue
        obs = step.get("observation")
        if not isinstance(obs, dict):
            continue
        results = obs.get("results")
        if not isinstance(results, list):
            continue
        for res in results:
            if not isinstance(res, dict):
                continue
            if _is_result_error(res):
                tool_error_count += 1
                cid = res.get("source_call_id")
                if isinstance(cid, str) and cid:
                    error_by_call_id[cid] = True

    agent_step_count = 0
    tool_call_count = 0
    has_reasoning_content = False
    call_stats: dict[tuple[str, str], dict[str, Any]] = {}
    prev_key: tuple[str, str] | None = None
    current_run = 0

    for step in steps:
        if not isinstance(step, dict):
            continue
        if step.get("source") == "agent":
            agent_step_count += 1
        _record_effort(observed_efforts, step.get("reasoning_effort"))
        rc = step.get("reasoning_content")
        if isinstance(rc, str) and rc.strip():
            has_reasoning_content = True

        tool_calls = step.get("tool_calls")
        if not isinstance(tool_calls, list):
            continue
        for tc in tool_calls:
            if not isinstance(tc, dict):
                continue
            tool_call_count += 1
            fn = str(tc.get("function_name") or "")
            args_digest = _canonical_args_digest(tc.get("arguments"))
            key = (fn, args_digest)
            if key == prev_key:
                current_run += 1
            else:
                prev_key = key
                current_run = 1

            cid = tc.get("tool_call_id")
            tc_extra = tc.get("extra") if isinstance(tc.get("extra"), dict) else {}
            had_error = (isinstance(cid, str) and error_by_call_id.get(cid, False)) or tc_extra.get("is_error") is True

            bucket = call_stats.setdefault(
                key,
                {
                    "function_name": fn,
                    "args_digest": args_digest,
                    "total_count": 0,
                    "max_consecutive": 0,
                    "error_count": 0,
                },
            )
            bucket["total_count"] += 1
            if current_run > bucket["max_consecutive"]:
                bucket["max_consecutive"] = current_run
            if had_error:
                bucket["error_count"] += 1

    repeated_tool_loops = [
        bucket
        for bucket in sorted(call_stats.values(), key=lambda b: (b["function_name"], b["args_digest"]))
        if bucket["max_consecutive"] >= 3 or bucket["total_count"] >= 4
    ]

    return {
        "available": True,
        "step_count": len(steps),
        "agent_step_count": agent_step_count,
        "tool_call_count": tool_call_count,
        "tool_error_count": tool_error_count,
        "observed_efforts": observed_efforts,
        "has_reasoning_content": has_reasoning_content,
        "repeated_tool_loops": repeated_tool_loops,
    }
