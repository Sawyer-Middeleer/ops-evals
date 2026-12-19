"""GdriveMcpPack: stages frozen docs behind a sandboxed stdio MCP server."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...harbor.types import McpServerSpec
from ..base import InterfaceBundle, InterfacePack

MCP_STDIO_PATH = Path(__file__).resolve().parents[1] / "mcp_stdio.py"
SERVER_PATH = Path(__file__).resolve().with_name("server.py")
AUDIT_LOG_CONTAINER_PATH = "/var/log/ops-evals-mcp/gdrive.jsonl"


class GdriveMcpPack(InterfacePack):
    """Expose frozen documents through a sandboxed Google Drive / Docs stdio MCP server."""

    id = "gdrive-mcp"
    source_dir = Path(__file__).resolve().parent

    def prepare_bundle(
        self,
        snapshot: Path,
        *,
        case: dict[str, Any],
        dataset: dict[str, Any],
    ) -> InterfaceBundle:
        del case, dataset
        server = McpServerSpec(
            name="gdrive",
            transport="stdio",
            command="python3",
            args=(
                "/opt/ops-evals/mcp/gdrive/server.py",
                "--corpus",
                "/opt/ops-evals/mcp/gdrive/corpus",
                "--audit-log",
                AUDIT_LOG_CONTAINER_PATH,
            ),
        )
        return InterfaceBundle(
            dockerfile_snippet=(
                "COPY mcp/gdrive /opt/ops-evals/mcp/gdrive\n"
                "COPY mcp-corpus /opt/ops-evals/mcp/gdrive/corpus\n"
                "RUN chmod -R a-w /opt/ops-evals/mcp/gdrive/corpus "
                "&& mkdir -p /var/log/ops-evals-mcp\n"
            ),
            prompt_fragment=(
                "The approved knowledge base is accessible ONLY through the `gdrive` MCP server tools "
                "(`list_folder`, `search_files`, `get_file_metadata`, `read_file_content`, `get_document`, "
                "`list_file_revisions`). Use the `gdrive` MCP tools to inspect all relevant documents before "
                "answering, and cite the exact relative `path` returned by those tools in `citations`."
            ),
            mcp_servers=(server,),
            extra_files={
                "environment/mcp/gdrive/mcp_stdio.py": MCP_STDIO_PATH.read_text(encoding="utf-8"),
                "environment/mcp/gdrive/server.py": SERVER_PATH.read_text(encoding="utf-8"),
            },
            copy_trees=((snapshot, "environment/mcp-corpus"),),
            collector_args=("--audit-log", AUDIT_LOG_CONTAINER_PATH),
        )

    def extract_artifacts(self, collector_payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "interface": self.id,
            "mcp_audit_log": collector_payload.get("mcp_audit_log") or [],
        }
