"""Typed subprocess interface to Harbor OSS 0.28.x (zero in-process harbor imports)."""

from .config import (
    ACP_CAPABLE_AGENTS,
    EFFORT_ALLOWLIST,
    FORBIDDEN_HUB_FLAGS,
    MAX_TIMEOUT_SECONDS,
    MIN_TIMEOUT_SECONDS,
    SUPPORTED_AGENTS,
    SUPPORTED_ENVS,
    canonical_agent_signature,
    compile_agent_config,
    compile_job_config,
    validate_mcp_server,
    validate_profile,
    validate_profiles_bijective,
    validate_user_agent,
)
from .parser import parse_job_results
from .runner import check_harbor_version, run_harbor_job
from .task_toml import render_task_toml, write_task_files
from .types import CompiledTask, HarborJobSpec, HarborTrialRecord, McpServerSpec, ProfileSpec, UserAgentSpec

__all__ = [
    "ACP_CAPABLE_AGENTS",
    "CompiledTask",
    "EFFORT_ALLOWLIST",
    "FORBIDDEN_HUB_FLAGS",
    "HarborJobSpec",
    "HarborTrialRecord",
    "MAX_TIMEOUT_SECONDS",
    "MIN_TIMEOUT_SECONDS",
    "McpServerSpec",
    "ProfileSpec",
    "SUPPORTED_AGENTS",
    "SUPPORTED_ENVS",
    "UserAgentSpec",
    "canonical_agent_signature",
    "check_harbor_version",
    "compile_agent_config",
    "compile_job_config",
    "parse_job_results",
    "render_task_toml",
    "run_harbor_job",
    "validate_mcp_server",
    "validate_profile",
    "validate_profiles_bijective",
    "validate_user_agent",
    "write_task_files",
]
