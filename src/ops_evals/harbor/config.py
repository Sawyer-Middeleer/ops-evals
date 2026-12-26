"""Harbor 0.28.x JobConfig compiler, per-agent schema checks, and privacy guardrails."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path, PurePosixPath
from typing import Any

from ..primitives import digest, safe_id
from .types import HarborJobSpec, McpServerSpec, ProfileSpec, UserAgentSpec

SUPPORTED_AGENTS = frozenset({"codex", "claude-code", "antigravity-cli", "hermes", "oracle", "nop"})
ANTIGRAVITY_OAUTH_IMPORT_PATH = "antigravity_oauth:AntigravityOAuthCli"
ANTIGRAVITY_OAUTH_ADAPTER_DIR = Path(__file__).resolve().parent / "adapters"
_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes", "on"})
MODEL_FREE_AGENTS = frozenset({"oracle", "nop"})
SUPPORTED_ENVS = frozenset({"modal", "docker"})
ACP_CAPABLE_AGENTS = frozenset({"codex", "claude-code"})
MIN_TIMEOUT_SECONDS = 1
MAX_TIMEOUT_SECONDS = 3600

EFFORT_ALLOWLIST: dict[str, frozenset[str]] = {
    "codex": frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max"}),
    "claude-code": frozenset({"low", "medium", "high", "xhigh", "max"}),
    "antigravity-cli": frozenset({"minimal", "low", "medium", "high", "xhigh", "max"}),
    "hermes": frozenset(),
    "oracle": frozenset(),
    "nop": frozenset(),
}

ALLOWED_PROFILE_KEYS = frozenset(
    {
        "id",
        "agent",
        "model",
        "reasoning_effort",
        "agent_kwargs",
        "skills",
        "env",
        "api_key_env",
        "prompt_template",
        "tags",
    }
)
ALLOWED_USER_AGENT_KEYS = frozenset({"agent", "model", "kwargs", "bridge", "persona_path", "prompt_template_path"})
SECRET_KEY_MARKERS = ("API_KEY", "SECRET", "TOKEN", "PASSWORD", "CREDENTIAL", "PRIVATE_KEY", "AUTH_HEADER")
ENV_VAR_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,127}")
MCP_NAME_PATTERN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")
REMOTE_SCHEME_PATTERN = re.compile(r"^(?:https?|ssh|ftp|file|hf|s3|gs)://|^(?:git@|hub:|harbor:)", re.IGNORECASE)
REMOTE_HOST_PATTERN = re.compile(r"^(?:github\.com|gitlab\.com|bitbucket\.org|huggingface\.co)/", re.IGNORECASE)
HUB_VERSION_REF_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[^/]+$")
FORBIDDEN_HUB_FLAGS = frozenset({"--upload", "--launch", "--public", "--share", "--org", "--server"})


def _reject_secret_keys(value: Any, label: str) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            upper = str(key).upper()
            if any(marker in upper for marker in SECRET_KEY_MARKERS):
                raise ValueError(
                    f"{label} must not embed secret-bearing key {key!r}; use api_key_env and subprocess env"
                )
            _reject_secret_keys(item, f"{label}.{key}")
    elif isinstance(value, (list, tuple)):
        for idx, item in enumerate(value):
            _reject_secret_keys(item, f"{label}[{idx}]")


def _validate_posix_path(path: str, label: str) -> str:
    if not isinstance(path, str) or not path.startswith("/") or "\\" in path or ".." in PurePosixPath(path).parts:
        raise ValueError(f"{label} must be a normalized absolute POSIX path: {path!r}")
    return path


def _is_remote_skill_ref(value: str) -> bool:
    """Return True for URLs, remote git/host refs, or Harbor Hub org/name@version refs."""
    cleaned = value.strip()
    return bool(
        REMOTE_SCHEME_PATTERN.match(cleaned)
        or REMOTE_HOST_PATTERN.match(cleaned)
        or HUB_VERSION_REF_PATTERN.match(cleaned)
    )


def validate_mcp_server(spec: McpServerSpec) -> McpServerSpec:
    """Validate a Harbor 0.28.x stdio MCP server specification."""
    if not isinstance(spec, McpServerSpec):
        raise ValueError("mcp_server must be an McpServerSpec")
    if not isinstance(spec.name, str) or not MCP_NAME_PATTERN.fullmatch(spec.name):
        raise ValueError(f"invalid MCP server name: {spec.name!r}")
    if spec.transport != "stdio":
        raise ValueError(f"only local stdio MCP servers are supported; got transport={spec.transport!r}")
    if not isinstance(spec.command, str) or not spec.command.strip():
        raise ValueError("MCP server requires a nonempty command")
    if any(not isinstance(arg, str) or "\n" in arg or "\r" in arg for arg in spec.args):
        raise ValueError("MCP server args must be single-line strings")
    return spec


def validate_profile(profile: dict[str, Any]) -> ProfileSpec:
    """Validate a Harbor evaluation profile and enforce per-agent effort/auth rules."""
    if not isinstance(profile, dict):
        raise ValueError("profile must be a JSON object")
    unknown = set(profile) - ALLOWED_PROFILE_KEYS
    if unknown:
        raise ValueError(f"unsupported profile fields: {sorted(unknown)}")
    profile_id = safe_id(profile.get("id"))
    agent = profile.get("agent")
    if not isinstance(agent, str) or agent not in SUPPORTED_AGENTS:
        raise ValueError(f"unsupported Harbor agent {agent!r}; expected one of {sorted(SUPPORTED_AGENTS)}")

    model = profile.get("model")
    if agent in MODEL_FREE_AGENTS:
        if model is not None:
            raise ValueError(f"agent {agent!r} does not accept a model")
    else:
        if not isinstance(model, str) or not model.strip() or model.strip().lower() == "auto":
            raise ValueError(f"agent {agent!r} requires an explicit model")
        model = model.strip()

    effort = profile.get("reasoning_effort")
    if effort is not None:
        allowed_efforts = EFFORT_ALLOWLIST[agent]
        if not isinstance(effort, str) or effort not in allowed_efforts:
            if not allowed_efforts:
                raise ValueError(f"agent {agent!r} rejects non-null reasoning_effort ({effort!r})")
            raise ValueError(f"agent {agent!r} rejects reasoning_effort {effort!r}; allowed: {sorted(allowed_efforts)}")

    agent_kwargs = profile.get("agent_kwargs") or {}
    if not isinstance(agent_kwargs, dict):
        raise ValueError("profile.agent_kwargs must be an object")
    if "reasoning_effort" in agent_kwargs:
        raise ValueError("set reasoning_effort on profile directly rather than inside agent_kwargs")
    _reject_secret_keys(agent_kwargs, "profile.agent_kwargs")

    raw_skills = profile.get("skills") or []
    if not isinstance(raw_skills, list) or any(not isinstance(item, str) or not item.strip() for item in raw_skills):
        raise ValueError("profile.skills must be a list of local directory paths")
    for item in raw_skills:
        if _is_remote_skill_ref(item):
            raise ValueError(f"profile.skills only allows local paths, not remote/Hub source {item!r}")
    skills = tuple(item.strip() for item in raw_skills)

    env = profile.get("env") or {}
    if not isinstance(env, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in env.items()):
        raise ValueError("profile.env must be a string-to-string object")
    _reject_secret_keys(env, "profile.env")

    api_key_env = profile.get("api_key_env")
    if api_key_env is not None:
        if not isinstance(api_key_env, str) or not ENV_VAR_NAME.fullmatch(api_key_env):
            raise ValueError("profile.api_key_env must be an uppercase environment variable name")

    prompt_template = profile.get("prompt_template")
    if prompt_template is not None and (not isinstance(prompt_template, str) or not prompt_template.strip()):
        raise ValueError("profile.prompt_template must be a nonempty path string")

    tags = profile.get("tags") or {}
    if not isinstance(tags, dict) or any(
        not isinstance(k, str) or not k.strip() or not isinstance(v, str) for k, v in tags.items()
    ):
        raise ValueError("profile.tags must be a string-to-string object")
    _reject_secret_keys(tags, "profile.tags")

    return ProfileSpec(
        id=profile_id,
        agent=agent,
        model=model,
        reasoning_effort=effort,
        agent_kwargs=deepcopy(agent_kwargs),
        skills=skills,
        env=dict(env),
        api_key_env=api_key_env,
        prompt_template=prompt_template.strip() if prompt_template else None,
        tags=dict(tags),
    )


def compile_agent_config(profile: ProfileSpec, *, timeout_seconds: int | None = None) -> dict[str, Any]:
    """Compile a validated ProfileSpec into a Harbor 0.28.x AgentConfig dictionary."""
    kwargs = deepcopy(profile.agent_kwargs)
    if profile.agent not in MODEL_FREE_AGENTS:
        kwargs.setdefault("disable_web_search", True)
    if profile.reasoning_effort is not None:
        kwargs["reasoning_effort"] = profile.reasoning_effort
    if profile.prompt_template is not None:
        kwargs["prompt_template_path"] = profile.prompt_template

    config: dict[str, Any] = {
        "name": profile.agent,
        "kwargs": kwargs,
        "env": dict(profile.env),
        "skills": list(profile.skills),
    }
    if profile.model is not None:
        config["model_name"] = profile.model
    if profile.api_key_env is not None:
        config["model_api_key_name"] = profile.api_key_env
    if timeout_seconds is not None:
        config["override_timeout_sec"] = float(timeout_seconds)
    return config


def antigravity_oauth_requested(env: Mapping[str, str]) -> bool:
    """Return True when runtime env opts Antigravity CLI into OAuth token-file auth."""
    if (env.get("AGY_OAUTH_TOKEN_PATH") or "").strip():
        return True
    raw_force = (env.get("AGY_FORCE_OAUTH") or "").strip().lower()
    return raw_force in _TRUTHY_ENV_VALUES


def normalize_agent_identity(agent_config: Mapping[str, Any]) -> str | None:
    """Normalize custom Antigravity OAuth import_path back to its canonical agent name."""
    name = agent_config.get("name")
    if name is None and agent_config.get("import_path") == ANTIGRAVITY_OAUTH_IMPORT_PATH:
        return "antigravity-cli"
    return name if isinstance(name, str) else None


def canonical_agent_signature(agent_config: dict[str, Any]) -> str:
    """Compute a stable signature for bijective Harbor AgentConfig <-> profile_id mapping."""
    canonical = {
        "name": normalize_agent_identity(agent_config),
        "model_name": agent_config.get("model_name"),
        "model_api_key_name": agent_config.get("model_api_key_name"),
        "skills": list(agent_config.get("skills") or []),
        "kwargs": agent_config.get("kwargs") or {},
        "env": agent_config.get("env") or {},
    }
    return digest(canonical)


def validate_profiles_bijective(profiles: list[ProfileSpec]) -> None:
    """Reject duplicate profile IDs or identical compiled Harbor agent signatures."""
    seen_ids: set[str] = set()
    seen_sigs: dict[str, str] = {}
    for profile in profiles:
        if profile.id in seen_ids:
            raise ValueError(f"duplicate profile id: {profile.id}")
        seen_ids.add(profile.id)
        sig = canonical_agent_signature(compile_agent_config(profile))
        if sig in seen_sigs:
            raise ValueError(
                f"profiles {seen_sigs[sig]!r} and {profile.id!r} compile to identical Harbor AgentConfig; "
                "add distinct kwargs, skills, or prompt_template so trials map unambiguously"
            )
        seen_sigs[sig] = profile.id


def validate_user_agent(user_agent: dict[str, Any], profiles: list[ProfileSpec]) -> UserAgentSpec:
    """Validate optional Harbor simulated-user config and fail fast on non-ACP candidate agents."""
    if not isinstance(user_agent, dict):
        raise ValueError("user_agent must be a JSON object")
    unknown = set(user_agent) - ALLOWED_USER_AGENT_KEYS
    if unknown:
        raise ValueError(f"unsupported user_agent fields: {sorted(unknown)}")
    agent = user_agent.get("agent")
    if not isinstance(agent, str) or agent not in (SUPPORTED_AGENTS - MODEL_FREE_AGENTS):
        raise ValueError(f"unsupported user_agent.agent {agent!r}")
    model = user_agent.get("model")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("user_agent.model must be a nonempty string")
    kwargs = user_agent.get("kwargs") or {}
    if not isinstance(kwargs, dict):
        raise ValueError("user_agent.kwargs must be an object")
    _reject_secret_keys(kwargs, "user_agent.kwargs")
    bridge = user_agent.get("bridge") or {"kind": "acp"}
    if not isinstance(bridge, dict) or bridge.get("kind") != "acp":
        raise ValueError("user_agent.bridge must specify kind='acp'")
    _reject_secret_keys(bridge, "user_agent.bridge")

    incompatible = [p.id for p in profiles if p.agent not in ACP_CAPABLE_AGENTS]
    if incompatible:
        raise ValueError(
            f"user_agent requires ACP-capable candidate agents {sorted(ACP_CAPABLE_AGENTS)}; "
            f"incompatible profiles: {incompatible}"
        )

    persona = Path(user_agent["persona_path"]) if user_agent.get("persona_path") else None
    template = Path(user_agent["prompt_template_path"]) if user_agent.get("prompt_template_path") else None
    return UserAgentSpec(
        agent=agent,
        model=model.strip(),
        kwargs=deepcopy(kwargs),
        bridge=deepcopy(bridge),
        persona_path=persona,
        prompt_template_path=template,
    )


def compile_job_config(spec: HarborJobSpec) -> dict[str, Any]:
    """Compile a HarborJobSpec into a privacy-safe Harbor 0.28.x JobConfig (schema_version=2)."""
    if spec.env_type not in SUPPORTED_ENVS:
        raise ValueError(f"unsupported Harbor environment {spec.env_type!r}; expected {sorted(SUPPORTED_ENVS)}")
    if not spec.tasks:
        raise ValueError("HarborJobSpec requires at least one task")
    if not spec.profiles:
        raise ValueError("HarborJobSpec requires at least one profile")
    validate_profiles_bijective(list(spec.profiles))
    if type(spec.repetitions) is not int or spec.repetitions < 1:
        raise ValueError("repetitions must be an integer >= 1")
    if type(spec.concurrency) is not int or spec.concurrency < 1:
        raise ValueError("concurrency must be an integer >= 1")
    if type(spec.timeout_seconds) is not int or not MIN_TIMEOUT_SECONDS <= spec.timeout_seconds <= MAX_TIMEOUT_SECONDS:
        raise ValueError(f"timeout_seconds must be an integer in {MIN_TIMEOUT_SECONDS}..{MAX_TIMEOUT_SECONDS}")
    safe_id(spec.job_name)
    _reject_secret_keys(spec.env_kwargs, "environment.kwargs")

    env_kwargs = deepcopy(spec.env_kwargs)
    if spec.env_type == "modal":
        env_kwargs.setdefault("app_name", os.environ.get("OPS_EVALS_MODAL_APP") or "ops-evals")

    config: dict[str, Any] = {
        "schema_version": 2,
        "job_name": spec.job_name,
        "jobs_dir": str(spec.jobs_dir),
        "n_samples": spec.repetitions,
        "n_concurrent_trials": spec.concurrency,
        "retry": {"max_retries": 0},
        "environment": {
            "type": spec.env_type,
            "delete": True,
            "kwargs": env_kwargs,
        },
        "verifier": {
            "disable": False,
            "override_timeout_sec": float(spec.verifier_timeout_seconds or min(spec.timeout_seconds, 180)),
        },
        "agents": [compile_agent_config(profile, timeout_seconds=spec.timeout_seconds) for profile in spec.profiles],
        "datasets": [],
        "tasks": [{"path": str(task.task_dir)} for task in spec.tasks],
        "artifacts": [{"source": _validate_posix_path(path, "artifact")} for path in spec.artifacts],
    }

    if spec.user_agent is not None:
        ua: dict[str, Any] = {
            "agent": spec.user_agent.agent,
            "model": spec.user_agent.model,
            "kwargs": deepcopy(spec.user_agent.kwargs),
            "bridge": deepcopy(spec.user_agent.bridge),
        }
        if spec.user_agent.persona_path is not None:
            ua["user_persona_path"] = str(spec.user_agent.persona_path)
        if spec.user_agent.prompt_template_path is not None:
            ua["user_prompt_template_path"] = str(spec.user_agent.prompt_template_path)
        config["user_agent"] = ua

    return config
