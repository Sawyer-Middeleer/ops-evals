"""Typed InterfacePack contract separating tool surfaces from domain graders."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from ..harbor.types import McpServerSpec
from ..path_safety import DEFAULT_POLICY

KB_CORPUS_POLICY = DEFAULT_POLICY.extend(excluded_names=("drive_metadata.json", "sources.json"))


def read_stage_content(path: Path) -> str | bytes:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw


@dataclass(frozen=True)
class InterfaceBundle:
    """Container staging artifacts and prompt instructions contributed by an InterfacePack."""

    dockerfile_snippet: str
    prompt_fragment: str
    mcp_servers: tuple[McpServerSpec, ...] = ()
    extra_files: dict[str, str | bytes] = field(default_factory=dict)
    copy_trees: tuple[tuple[Path, str], ...] = ()
    collector_args: tuple[str, ...] = ()
    env_resources: dict[str, int] = field(default_factory=dict)


class InterfacePack(ABC):
    """Base class for pluggable local-file or sandboxed stdio MCP tool surfaces."""

    id: ClassVar[str]
    source_dir: ClassVar[Path]

    @abstractmethod
    def prepare_bundle(
        self,
        snapshot: Path,
        *,
        case: dict[str, Any],
        dataset: dict[str, Any],
    ) -> InterfaceBundle:
        """Build container layers, MCP server specs, and prompt instructions for one task."""

    def extract_artifacts(self, collector_payload: dict[str, Any]) -> dict[str, Any]:
        """Extract interface-owned verifier outputs (e.g., MCP audit logs, final DB state)."""
        return {}
