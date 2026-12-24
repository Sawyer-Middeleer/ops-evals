"""Structured Harbor 0.28.x task.toml serializer (with stdio MCP servers) and LF task writer."""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath

from .config import validate_mcp_server
from .types import McpServerSpec


def _toml_str(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def render_task_toml(
    *,
    agent_timeout_sec: int,
    verifier_timeout_sec: int = 60,
    agent_user: str | None = "opsagent",
    verifier_user: str | None = "root",
    cpus: int = 1,
    memory_mb: int = 1024,
    storage_mb: int = 2048,
    mcp_servers: tuple[McpServerSpec, ...] = (),
) -> str:
    """Emit a Harbor 0.28.x task.toml (schema_version 1.4) including [[environment.mcp_servers]]."""
    for label, user in (("agent_user", agent_user), ("verifier_user", verifier_user)):
        if user is not None and (not isinstance(user, str) or not user.strip() or "\n" in user or "\r" in user):
            raise ValueError(f"{label} must be a single-line nonempty username or None")

    lines = [
        'schema_version = "1.4"',
        "",
        "[verifier]",
        f"timeout_sec = {float(verifier_timeout_sec)}",
    ]
    if verifier_user is not None:
        lines.append(f"user = {_toml_str(verifier_user)}")
    lines.extend(
        [
            "",
            "[agent]",
            f"timeout_sec = {float(agent_timeout_sec)}",
        ]
    )
    if agent_user is not None:
        lines.append(f"user = {_toml_str(agent_user)}")
    lines.extend(
        [
            "",
            "[environment]",
            f"cpus = {int(cpus)}",
            f"memory_mb = {int(memory_mb)}",
            f"storage_mb = {int(storage_mb)}",
        ]
    )
    seen_names: set[str] = set()
    for raw_server in mcp_servers:
        server = validate_mcp_server(raw_server)
        if server.name in seen_names:
            raise ValueError(f"duplicate MCP server name in task.toml: {server.name!r}")
        seen_names.add(server.name)
        args_rendered = ", ".join(_toml_str(arg) for arg in server.args)
        lines.extend(
            [
                "",
                "[[environment.mcp_servers]]",
                f"name = {_toml_str(server.name)}",
                f"transport = {_toml_str(server.transport)}",
                f"command = {_toml_str(server.command)}",
                f"args = [{args_rendered}]",
            ]
        )
    return "\n".join(lines) + "\n"


def _write_lf_text(path: Path, text: str) -> None:
    if "\r" in text:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def write_task_files(
    task_dir: Path,
    *,
    task_toml: str,
    instruction_md: str,
    dockerfile: str,
    test_sh: str,
    solve_sh: str | None = None,
    extra_files: dict[str, str | bytes] | None = None,
) -> Path:
    """Write a complete Harbor task directory using strict LF endings for Linux containers."""
    task_dir = Path(task_dir)
    task_dir.mkdir(parents=True, exist_ok=True)
    _write_lf_text(task_dir / "task.toml", task_toml)
    _write_lf_text(task_dir / "instruction.md", instruction_md)
    _write_lf_text(task_dir / "environment" / "Dockerfile", dockerfile)
    _write_lf_text(task_dir / "tests" / "test.sh", test_sh)
    if solve_sh is not None:
        _write_lf_text(task_dir / "solution" / "solve.sh", solve_sh)
    for rel, content in (extra_files or {}).items():
        if "\\" in rel or rel.startswith("/") or ".." in PurePosixPath(rel).parts:
            raise ValueError(f"extra_files requires safe relative POSIX path: {rel!r}")
        target = task_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            _write_lf_text(target, content)
    return task_dir
