"""Frozen data contracts for Harbor 0.28.x compilation, execution, and result parsing."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ProfileSpec:
    id: str
    agent: str
    model: str | None = None
    reasoning_effort: str | None = None
    agent_kwargs: dict[str, Any] = field(default_factory=dict)
    skills: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    api_key_env: str | None = None
    prompt_template: str | None = None
    tags: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class McpServerSpec:
    """Harbor 0.28.x [[environment.mcp_servers]] specification (stdio transport)."""

    name: str
    command: str
    args: tuple[str, ...] = ()
    transport: str = "stdio"


@dataclass(frozen=True)
class UserAgentSpec:
    agent: str
    model: str
    kwargs: dict[str, Any] = field(default_factory=dict)
    bridge: dict[str, Any] = field(default_factory=lambda: {"kind": "acp"})
    persona_path: Path | None = None
    prompt_template_path: Path | None = None


@dataclass(frozen=True)
class CompiledTask:
    case_id: str
    task_name: str
    task_dir: Path


@dataclass(frozen=True)
class HarborJobSpec:
    job_name: str
    jobs_dir: Path
    env_type: str
    tasks: tuple[CompiledTask, ...]
    profiles: tuple[ProfileSpec, ...]
    repetitions: int
    concurrency: int
    timeout_seconds: int
    artifacts: tuple[str, ...] = ()
    env_kwargs: dict[str, Any] = field(default_factory=dict)
    user_agent: UserAgentSpec | None = None
    verifier_timeout_seconds: int | None = None


@dataclass(frozen=True)
class HarborTrialRecord:
    trial_id: str
    case_id: str
    profile_id: str
    repetition: int
    status: str
    failure: str | None
    elapsed_ms: int | None
    timings_ms: dict[str, int | None]
    usage: dict[str, Any]
    verifier_rewards: dict[str, Any]
    harbor_trial_dir: str | None
    trajectory_path: str | None
    artifacts: dict[str, dict[str, Any]]
    raw_result_path: str | None
    failure_category: str | None = None
    requested_effort: str | None = None
    observed_effort: str | None = None
    trace_summary: dict[str, Any] | None = None
