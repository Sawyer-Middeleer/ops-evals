"""Read-only local-files InterfacePack staging frozen documents under /workspace/kb."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import InterfaceBundle, InterfacePack


class LocalFilesPack(InterfacePack):
    """Stage frozen documents directly into read-only /workspace/kb (zero MCP servers)."""

    id = "local-files"
    source_dir = Path(__file__).resolve().parent

    def prepare_bundle(
        self,
        snapshot: Path,
        *,
        case: dict[str, Any],
        dataset: dict[str, Any],
    ) -> InterfaceBundle:
        del case, dataset
        return InterfaceBundle(
            dockerfile_snippet=("COPY kb /workspace/kb\nRUN chmod -R a-w /workspace/kb\n"),
            prompt_fragment=(
                "The approved knowledge base is mounted read-only at `/workspace/kb`. "
                "Inspect all relevant files under `/workspace/kb` before answering, and cite exact "
                "KB-relative file paths (e.g. `security-soc2.md`)."
            ),
            mcp_servers=(),
            copy_trees=((snapshot, "environment/kb"),),
        )
