"""AttioMcpPack: seeds a sandboxed Attio SQLite replica and registers its stdio MCP server."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...harbor.types import McpServerSpec
from ..base import InterfaceBundle, InterfacePack

MCP_STDIO_PATH = Path(__file__).resolve().parents[1] / "mcp_stdio.py"
STORE_PATH = Path(__file__).resolve().with_name("store.py")
SERVER_PATH = Path(__file__).resolve().with_name("server.py")
DB_CONTAINER_PATH = "/var/lib/ops-evals-attio/state.sqlite3"
AUDIT_LOG_CONTAINER_PATH = "/var/log/ops-evals-mcp/attio.jsonl"


class AttioMcpPack(InterfacePack):
    """Expose a frozen Attio workspace snapshot through a stateful stdio MCP server."""

    id = "attio-mcp"
    source_dir = Path(__file__).resolve().parent

    def prepare_bundle(
        self,
        snapshot: Path,
        *,
        case: dict[str, Any],
        dataset: dict[str, Any],
    ) -> InterfaceBundle:
        del case, dataset
        snapshot_file = snapshot / "snapshot.json" if snapshot.is_dir() else snapshot
        server = McpServerSpec(
            name="attio",
            transport="stdio",
            command="python3",
            args=(
                "/opt/ops-evals/mcp/attio/server.py",
                "--db",
                DB_CONTAINER_PATH,
                "--audit-log",
                AUDIT_LOG_CONTAINER_PATH,
            ),
        )
        return InterfaceBundle(
            dockerfile_snippet=(
                "COPY mcp/attio /opt/ops-evals/mcp/attio\n"
                "RUN mkdir -p /var/lib/ops-evals-attio /var/log/ops-evals-mcp "
                "&& python3 /opt/ops-evals/mcp/attio/store.py init "
                "--snapshot /opt/ops-evals/mcp/attio/snapshot.json "
                f"--db {DB_CONTAINER_PATH} "
                "&& chmod a-w /opt/ops-evals/mcp/attio/snapshot.json\n"
            ),
            prompt_fragment=(
                "Interact with the Attio CRM workspace ONLY through the `attio` MCP server tools "
                "(`list_objects`, `list_attribute_definitions`, `search_records`, `query_records`, "
                "`get_record`, `create_record`, `assert_record`, `update_record`, `delete_record`, "
                "`list_notes`, `create_note`, `list_lists`, `query_list_entries`, `assert_list_entry`). "
                "Always search existing records before creating new ones to avoid duplicates, and "
                "never touch any underlying database files directly."
            ),
            mcp_servers=(server,),
            extra_files={
                "environment/mcp/attio/mcp_stdio.py": MCP_STDIO_PATH.read_text(encoding="utf-8"),
                "environment/mcp/attio/store.py": STORE_PATH.read_text(encoding="utf-8"),
                "environment/mcp/attio/server.py": SERVER_PATH.read_text(encoding="utf-8"),
                "environment/mcp/attio/snapshot.json": snapshot_file.read_text(encoding="utf-8"),
            },
            collector_args=("--db", DB_CONTAINER_PATH, "--audit-log", AUDIT_LOG_CONTAINER_PATH),
        )

    def extract_artifacts(self, collector_payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "interface": self.id,
            "after_state": collector_payload.get("after_state"),
            "mcp_audit_log": collector_payload.get("mcp_audit_log") or [],
        }
