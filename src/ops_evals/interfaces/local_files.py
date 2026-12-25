"""Read-only local-files InterfacePack staging frozen documents under /workspace/kb."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..path_safety import local_files
from .base import KB_CORPUS_POLICY, InterfaceBundle, InterfacePack, read_stage_content

KB_PATH_POLICY = KB_CORPUS_POLICY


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
        root = Path(snapshot)
        rel_files = local_files(root, policy=KB_PATH_POLICY)
        extra_files = {f"environment/kb/{rel}": read_stage_content(root / rel) for rel in rel_files}
        if rel_files:
            dockerfile_snippet = (
                "COPY kb /workspace/kb\nRUN chown -R root:root /workspace/kb && chmod -R a+rX,a-w /workspace/kb\n"
            )
        else:
            dockerfile_snippet = (
                "RUN mkdir -p /workspace/kb && chown -R root:root /workspace/kb && chmod -R a+rX,a-w /workspace/kb\n"
            )
        return InterfaceBundle(
            dockerfile_snippet=dockerfile_snippet,
            prompt_fragment=(
                "The approved knowledge base is mounted read-only at `/workspace/kb`. "
                "Inspect all relevant files under `/workspace/kb` before answering, and cite exact "
                "KB-relative file paths (e.g. `security-soc2.md`)."
            ),
            mcp_servers=(),
            extra_files=extra_files,
            copy_trees=(),
        )
