"""Read-only local-files InterfacePack staging frozen documents under /workspace/kb."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..path_safety import DEFAULT_POLICY, local_files
from .base import InterfaceBundle, InterfacePack

KB_PATH_POLICY = DEFAULT_POLICY.extend(excluded_names=("drive_metadata.json",))


def _read_stage_content(path: Path) -> str | bytes:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw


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
        extra_files = {f"environment/kb/{rel}": _read_stage_content(root / rel) for rel in rel_files}
        copy_step = "COPY kb /workspace/kb\n" if rel_files else "RUN mkdir -p /workspace/kb\n"
        run_verb = "RUN " if rel_files else " && "
        if rel_files:
            dockerfile_snippet = (
                f"{copy_step}"
                "RUN rm -f /workspace/kb/drive_metadata.json "
                "&& chown -R root:root /workspace/kb "
                "&& chmod -R a+rX,a-w /workspace/kb\n"
            )
        else:
            dockerfile_snippet = (
                "RUN mkdir -p /workspace/kb && chown -R root:root /workspace/kb && chmod -R a+rX,a-w /workspace/kb\n"
            )
        del run_verb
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
