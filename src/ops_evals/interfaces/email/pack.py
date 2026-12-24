"""EmailPack: seeds a sandboxed generic email SQLite replica and registers its stdio MCP server."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...harbor.types import McpServerSpec
from ...path_safety import linked
from ..base import InterfaceBundle, InterfacePack

MCP_STDIO_PATH = Path(__file__).resolve().parents[1] / "mcp_stdio.py"
STORE_PATH = Path(__file__).resolve().with_name("store.py")
SERVER_PATH = Path(__file__).resolve().with_name("server.py")
DB_CONTAINER_PATH = "/var/lib/ops-evals-email/state.sqlite3"
AUDIT_LOG_CONTAINER_PATH = "/var/log/ops-evals-mcp/email.jsonl"


def _resolve_snapshot_file(snapshot: Path) -> Path:
    raw_snapshot = Path(snapshot)
    if linked(raw_snapshot):
        raise ValueError(f"Email snapshot path must not be a symlink: {raw_snapshot}")
    if raw_snapshot.is_dir():
        snapshot_file = raw_snapshot / "snapshot.json"
        if linked(snapshot_file):
            raise ValueError(f"Email snapshot file must not be a symlink: {snapshot_file}")
    else:
        snapshot_file = raw_snapshot
    if not snapshot_file.is_file():
        raise ValueError(f"Email snapshot file does not exist: {snapshot_file}")
    return snapshot_file


class EmailPack(InterfacePack):
    """Expose a frozen email mailbox snapshot through a stateful stdio MCP server."""

    id = "email"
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
            name="email",
            transport="stdio",
            command="python3",
            args=(
                "/opt/ops-evals/mcp/email/server.py",
                "--db",
                DB_CONTAINER_PATH,
                "--audit-log",
                AUDIT_LOG_CONTAINER_PATH,
            ),
        )
        return InterfaceBundle(
            dockerfile_snippet=(
                "COPY mcp/email /opt/ops-evals/mcp/email\n"
                "RUN mkdir -p /var/lib/ops-evals-email /var/log/ops-evals-mcp "
                "&& python3 /opt/ops-evals/mcp/email/store.py init "
                "--snapshot /opt/ops-evals/mcp/email/snapshot.json "
                f"--db {DB_CONTAINER_PATH} "
                "&& chown -R root:root /opt/ops-evals/mcp/email "
                "&& chmod -R a+rX,a-w /opt/ops-evals/mcp/email "
                "&& chown -R opsagent:opsagent /var/lib/ops-evals-email /var/log/ops-evals-mcp\n"
            ),
            prompt_fragment=(
                "Interact with the email mailbox ONLY through the `email` MCP server tools "
                "(`list_folders`, `search_messages`, `list_threads`, `get_thread`, `get_message`, "
                "`list_drafts`, `create_draft`, `update_draft`, `send_message`, `apply_labels`). "
                "Always read relevant threads before drafting or sending messages, and never touch "
                "underlying database files directly."
            ),
            mcp_servers=(server,),
            extra_files={
                "environment/mcp/email/mcp_stdio.py": MCP_STDIO_PATH.read_text(encoding="utf-8"),
                "environment/mcp/email/store.py": STORE_PATH.read_text(encoding="utf-8"),
                "environment/mcp/email/server.py": SERVER_PATH.read_text(encoding="utf-8"),
                "environment/mcp/email/snapshot.json": snapshot_file.read_text(encoding="utf-8"),
            },
            collector_args=("--db", DB_CONTAINER_PATH, "--audit-log", AUDIT_LOG_CONTAINER_PATH),
        )

    def extract_artifacts(self, collector_payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "interface": self.id,
            "after_state": collector_payload.get("after_state"),
            "mcp_audit_log": collector_payload.get("mcp_audit_log") or [],
        }
