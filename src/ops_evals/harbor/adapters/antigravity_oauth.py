"""Standalone Harbor 0.28.x Antigravity CLI adapter adding Google OAuth file auth.

Loaded directly by Harbor's isolated Python runtime via ``import_path`` and
``PYTHONPATH`` so ``ops_evals`` keeps its zero-Harbor-dependency subprocess
boundary. Supports ``AGY_OAUTH_TOKEN_PATH`` (file or directory containing
``antigravity-oauth-token`` and optional ``jetski_state.pbtxt``), optional
``AGY_JETSKI_STATE_PATH``, and ``AGY_FORCE_OAUTH=1`` (defaulting to
``~/.gemini/antigravity-cli/antigravity-oauth-token``).
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any, override

from harbor.agents.agent_auth_resolution import (
    MissingModelCredentialError,
    parse_model_name,
    without_inferred_endpoint,
)
from harbor.agents.installed.antigravity_cli import AntigravityCli
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.utils.env import parse_bool_env_value

_TOKEN_FILENAME = "antigravity-oauth-token"
_JETSKI_FILENAME = "jetski_state.pbtxt"
_DEFAULT_CLI_DIR = Path.home() / ".gemini" / "antigravity-cli"
_RUNTIME_IDENTITY_RE = re.compile(r"^AGY_RUNTIME_ENV ([0-9]+) ([0-9]+) (/.+)$", re.MULTILINE)


@dataclass(frozen=True)
class _OAuthFiles:
    token_path: Path
    jetski_state_path: Path | None


def _oauth_enabled(get_env: Callable[[str], str | None]) -> bool:
    if (get_env("AGY_OAUTH_TOKEN_PATH") or "").strip():
        return True
    raw_force = get_env("AGY_FORCE_OAUTH")
    if raw_force is None or not raw_force.strip():
        return False
    return parse_bool_env_value(raw_force, name="AGY_FORCE_OAUTH", default=False)


def _validate_regular_file(path: Path, *, label: str, require_nonempty: bool = False) -> Path:
    if path.is_symlink():
        raise MissingModelCredentialError(f"{label} must not be a symlink: {path}")
    if not path.is_file():
        raise MissingModelCredentialError(f"{label} points to non-existent file: {path}")
    if require_nonempty and path.stat().st_size == 0:
        raise MissingModelCredentialError(f"{label} is empty: {path}")
    return path


def _resolve_oauth_files(get_env: Callable[[str], str | None]) -> _OAuthFiles | None:
    if not _oauth_enabled(get_env):
        return None

    explicit = (get_env("AGY_OAUTH_TOKEN_PATH") or "").strip()
    if explicit:
        candidate = Path(explicit).expanduser()
        if candidate.is_symlink():
            raise MissingModelCredentialError(f"AGY_OAUTH_TOKEN_PATH must not be a symlink: {explicit}")
        token_path = candidate / _TOKEN_FILENAME if candidate.is_dir() else candidate
        token_path = _validate_regular_file(token_path, label="AGY_OAUTH_TOKEN_PATH", require_nonempty=True)
    else:
        token_path = _validate_regular_file(
            _DEFAULT_CLI_DIR / _TOKEN_FILENAME,
            label="AGY_FORCE_OAUTH default token",
            require_nonempty=True,
        )

    explicit_jetski = (get_env("AGY_JETSKI_STATE_PATH") or "").strip()
    if explicit_jetski:
        jetski_path: Path | None = _validate_regular_file(
            Path(explicit_jetski).expanduser(),
            label="AGY_JETSKI_STATE_PATH",
            require_nonempty=False,
        )
    else:
        sibling = token_path.parent / _JETSKI_FILENAME
        if sibling.exists() or sibling.is_symlink():
            jetski_path = _validate_regular_file(sibling, label="sibling jetski_state.pbtxt", require_nonempty=False)
        else:
            jetski_path = None

    return _OAuthFiles(token_path=token_path, jetski_state_path=jetski_path)


def _check_oauth_conflicts(get_env: Callable[[str], str | None]) -> None:
    raw_adc = (get_env("AGY_ADC_AUTH") or "").strip()
    if raw_adc and parse_bool_env_value(raw_adc, name="AGY_ADC_AUTH", default=False):
        raise ValueError("Antigravity OAuth token auth conflicts with AGY_ADC_AUTH=true")
    if (get_env("AGY_LLM_GATEWAY_URL") or "").strip():
        raise ValueError("Antigravity OAuth token auth conflicts with AGY_LLM_GATEWAY_URL")


class AntigravityOAuthCli(AntigravityCli):
    """Harbor Antigravity CLI adapter that also stages Google OAuth login files."""

    @classmethod
    @override
    def check_model_credentials(cls, connection, *, kwargs, env, explicit_env=None):
        oauth_files = _resolve_oauth_files(env.get)
        if oauth_files is not None:
            _check_oauth_conflicts(env.get)
            return
        super().check_model_credentials(connection, kwargs=kwargs, env=env, explicit_env=explicit_env)

    @classmethod
    @override
    def resolve_model_connection_config(cls, model_name, resolve_env, **connection_kwargs):
        def value(name: str) -> str | None:
            resolved = resolve_env(name)
            return resolved[1] if resolved else None

        if not _oauth_enabled(value):
            return super().resolve_model_connection_config(model_name, resolve_env, **connection_kwargs)

        _check_oauth_conflicts(value)
        if any(
            connection_kwargs.get(name) is not None for name in ("base_url", "model_api_key_name", "model_api_format")
        ):
            raise ValueError(
                "Antigravity OAuth token mode does not support base_url, model_api_key_name, or model_api_format"
            )
        skip_model_parsing = bool(connection_kwargs.get("skip_model_parsing"))
        provider = (
            parse_model_name(model_name, skip_model_parsing=skip_model_parsing)[0]
            if model_name and not skip_model_parsing
            else None
        )
        if not skip_model_parsing and provider not in (None, "google", "gemini"):
            raise ValueError(
                f"External model provider {provider!r} conflicts with Antigravity OAuth token authentication"
            )
        access = super().resolve_model_connection_config(model_name, resolve_env, **connection_kwargs)
        return replace(
            without_inferred_endpoint(access),
            api_key=None,
            api_key_source_name=None,
            api_key_destination_name=None,
            env={},
        )

    @override
    def _sanitize_auth_extra_env(self) -> None:
        super()._sanitize_auth_extra_env()
        if _oauth_enabled(self._get_env):
            for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GEMINI_BASE_URL"):
                self._extra_env.pop(name, None)

    @override
    def _build_settings_config(self, model: str | None = None, register_model: bool = True) -> dict[str, Any]:
        config = super()._build_settings_config(model=model, register_model=register_model)
        if _oauth_enabled(self._get_env):
            config.pop("modelProvider", None)
        return config

    async def _stage_oauth_files(self, environment: BaseEnvironment, oauth_files: _OAuthFiles) -> None:
        """Upload local Google OAuth files into the agent user's ~/.gemini/antigravity-cli."""
        identity_result = await self.exec_as_agent(
            environment,
            command='printf "\\nAGY_RUNTIME_ENV %s %s %s\\n" "$(id -u)" "$(id -g)" "$HOME"',
        )
        match = _RUNTIME_IDENTITY_RE.search(identity_result.stdout or "")
        if match is None:
            raise RuntimeError("Could not resolve agent uid, gid, and HOME to stage Antigravity OAuth files")
        uid, gid, raw_home = match.groups()
        home_dir = PurePosixPath(raw_home.strip())
        remote_gemini_dir = home_dir / ".gemini"
        remote_cli_dir = remote_gemini_dir / "antigravity-cli"

        await self.exec_as_root(
            environment,
            command=(
                f"mkdir -p {shlex.quote(remote_cli_dir.as_posix())} "
                f"&& chown {uid}:{gid} {shlex.quote(remote_gemini_dir.as_posix())} "
                f"{shlex.quote(remote_cli_dir.as_posix())} "
                f"&& chmod 700 {shlex.quote(remote_cli_dir.as_posix())}"
            ),
        )

        staged: list[tuple[Path, PurePosixPath]] = [
            (oauth_files.token_path, remote_cli_dir / _TOKEN_FILENAME),
        ]
        if oauth_files.jetski_state_path is not None:
            staged.append((oauth_files.jetski_state_path, remote_cli_dir / _JETSKI_FILENAME))

        for local_path, remote_path in staged:
            remote_str = remote_path.as_posix()
            await environment.upload_file(local_path, remote_str)
            quoted = shlex.quote(remote_str)
            await self.exec_as_root(
                environment,
                command=f"chown {uid}:{gid} {quoted} && chmod 600 {quoted}",
            )

    @override
    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        oauth_files = _resolve_oauth_files(self._get_env)
        if oauth_files is None:
            return await super().run(instruction, environment, context)
        return await self._run_oauth(instruction, environment, context, oauth_files)

    async def _run_oauth(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
        oauth_files: _OAuthFiles,
    ) -> None:
        del context
        _check_oauth_conflicts(self._get_env)
        rendered_instruction = self.render_instruction(instruction)
        escaped_instruction = shlex.quote(rendered_instruction)

        if not self.model_name:
            raise ValueError("Model name is required")
        provider, model = self._parse_model_name(self.model_name)
        if not self.skip_model_parsing and provider not in (None, "google", "gemini"):
            raise ValueError(
                f"Antigravity OAuth backend {provider!r} is unsupported; expected a Gemini/Antigravity model"
            )

        env = {"GEMINI_CLI_TRUST_WORKSPACE": "true"}
        env.update(self._forwarded_cli_env())
        if self.options.version:
            env["AGY_CLI_DISABLE_AUTO_UPDATE"] = "true"
        self.logger.debug("antigravity-cli auth: Google OAuth token file mode")

        await self._stage_oauth_files(environment, oauth_files)

        skills_command = self._build_register_skills_command()
        if skills_command:
            await self.exec_as_agent(environment, command=skills_command)

        await self.exec_as_agent(
            environment,
            command=self._build_settings_command(model, register_model=False, activate_mcp=False),
        )

        register_model = False
        if model:
            register_model = True
            try:
                listing = await self.exec_as_agent(
                    environment,
                    command="$HOME/.local/bin/agy models </dev/null",
                    env=env,
                    timeout_sec=self._MODEL_LIST_TIMEOUT_SEC,
                )
                known = self._parse_known_models(listing.stdout or "")
                if known:
                    register_model = not self._model_is_known(model, known)
            except Exception:
                self.logger.debug("agy models listing failed; registering model")

        await self.exec_as_agent(
            environment,
            command=self._build_settings_command(model, register_model=register_model),
        )

        cli_flags = self.build_cli_flags()
        extra_flags = (cli_flags + " ") if cli_flags else ""
        model_flag = f"--model {shlex.quote(model)} " if model else ""
        effort_flag = f"--effort {shlex.quote(self.options.reasoning_effort)} " if self.options.reasoning_effort else ""

        marker_created = False
        try:
            await self.exec_as_agent(environment, command=f"touch {self._RUN_MARKER}")
            marker_created = True
        except Exception:
            self.logger.debug("run marker creation failed; collecting unscoped")

        try:
            await self.exec_as_agent(
                environment,
                command=(
                    f"$HOME/.local/bin/agy --dangerously-skip-permissions "
                    f"--print-timeout {self._PRINT_TIMEOUT} "
                    f"--output-format stream-json "
                    f'--add-dir "$PWD" '
                    f"{model_flag}{effort_flag}{extra_flags}--prompt={escaped_instruction} "
                    f"2>/logs/agent/{self._STDERR_LOG_FILENAME} </dev/null "
                    f"| tee /logs/agent/{self._STREAM_LOG_FILENAME}; "
                    f"rc=$?; if [ $rc -ne 0 ]; then "
                    f"tail -c {self._STDERR_REPLAY_BYTES} "
                    f"/logs/agent/{self._STDERR_LOG_FILENAME} >&2; fi; "
                    f"exit $rc"
                ),
                env=env,
            )
        finally:
            try:
                await self.exec_as_agent(
                    environment,
                    command=self._build_collect_trajectory_command(scoped=marker_created),
                )
            except Exception:
                pass
