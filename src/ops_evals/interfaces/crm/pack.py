"""CrmPack: seeds a sandboxed generic CRM SQLite replica and registers its stdio MCP server."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...harbor.types import McpServerSpec
from ...path_safety import linked
from ..base import InterfaceBundle, InterfacePack

MCP_STDIO_PATH = Path(__file__).resolve().parents[1] / "mcp_stdio.py"
STORE_PATH = Path(__file__).resolve().with_name("store.py")
SERVER_PATH = Path(__file__).resolve().with_name("server.py")
DB_CONTAINER_PATH = "/var/lib/ops-evals-crm/state.sqlite3"
AUDIT_LOG_CONTAINER_PATH = "/var/log/ops-evals-mcp/crm.jsonl"


def _resolve_snapshot_file(snapshot: Path) -> Path:
    raw_snapshot = Path(snapshot)
    if linked(raw_snapshot):
        raise ValueError(f"CRM snapshot path must not be a symlink: {raw_snapshot}")
    if raw_snapshot.is_dir():
        snapshot_file = raw_snapshot / "snapshot.json"
        if linked(snapshot_file):
            raise ValueError(f"CRM snapshot file must not be a symlink: {snapshot_file}")
    else:
        snapshot_file = raw_snapshot
    if not snapshot_file.is_file():
        raise ValueError(f"CRM snapshot file does not exist: {snapshot_file}")
    return snapshot_file


class CrmPack(InterfacePack):
    """Expose a frozen CRM workspace snapshot through a stateful stdio MCP server."""

    id = "crm"
    source_dir = Path(__file__).resolve().parent

    def prepare_bundle(
        self,
        snapshot: Path,
        *,
        case: dict[str, Any],
        dataset: dict[str, Any],
    ) -> InterfaceBundle:
        del case, dataset
        snapshot_file = _resolve_snapshot_file(snapshot)
        server = McpServerSpec(
            name="crm",
            transport="stdio",
            command="python3",
            args=(
                "/opt/ops-evals/mcp/crm/server.py",
                "--db",
                DB_CONTAINER_PATH,
                "--audit-log",
                AUDIT_LOG_CONTAINER_PATH,
            ),
        )
        return InterfaceBundle(
            dockerfile_snippet=(
                "COPY mcp/crm /opt/ops-evals/mcp/crm\n"
                "RUN mkdir -p /var/lib/ops-evals-crm /var/log/ops-evals-mcp "
                "&& python3 /opt/ops-evals/mcp/crm/store.py init "
                "--snapshot /opt/ops-evals/mcp/crm/snapshot.json "
                f"--db {DB_CONTAINER_PATH} "
                "&& chown -R root:root /opt/ops-evals/mcp/crm "
                "&& chmod -R a+rX,a-w /opt/ops-evals/mcp/crm "
                "&& chown -R opsagent:opsagent /var/lib/ops-evals-crm /var/log/ops-evals-mcp\n"
            ),
            prompt_fragment=(
                "Interact with the CRM workspace ONLY through the `crm` MCP server tools "
                "(`list_object_schemas`, `describe_object`, `search_records`, `query_records`, "
                "`get_record`, `list_notes`, `list_pipelines`, `query_pipeline_entries`, "
                "`create_record`, `upsert_record`, `update_record`, `delete_record`, "
                "`create_note`, `upsert_pipeline_entry`). "
                "Always search existing records and inspect attached notes before creating or updating "
                "records, and never touch any underlying database files directly."
            ),
            mcp_servers=(server,),
            extra_files={
                "environment/mcp/crm/mcp_stdio.py": MCP_STDIO_PATH.read_text(encoding="utf-8"),
                "environment/mcp/crm/store.py": STORE_PATH.read_text(encoding="utf-8"),
                "environment/mcp/crm/server.py": SERVER_PATH.read_text(encoding="utf-8"),
                "environment/mcp/crm/snapshot.json": snapshot_file.read_text(encoding="utf-8"),
            },
            collector_args=("--db", DB_CONTAINER_PATH, "--audit-log", AUDIT_LOG_CONTAINER_PATH),
        )

    def extract_artifacts(self, collector_payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "interface": self.id,
            "after_state": collector_payload.get("after_state"),
            "mcp_audit_log": collector_payload.get("mcp_audit_log") or [],
        }
