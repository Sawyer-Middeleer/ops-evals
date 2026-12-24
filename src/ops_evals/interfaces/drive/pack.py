"""DrivePack: stages frozen docs and optional drive_metadata.json behind a sandboxed stdio MCP server."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...harbor.types import McpServerSpec
from ...path_safety import DEFAULT_POLICY, linked, local_files
from ..base import InterfaceBundle, InterfacePack

MCP_STDIO_PATH = Path(__file__).resolve().parents[1] / "mcp_stdio.py"
SERVER_PATH = Path(__file__).resolve().with_name("server.py")
AUDIT_LOG_CONTAINER_PATH = "/var/log/ops-evals-mcp/drive.jsonl"
DRIVE_CORPUS_POLICY = DEFAULT_POLICY.extend(excluded_names=("drive_metadata.json", "sources.json"))


def _read_stage_content(path: Path) -> str | bytes:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw


def _resolve_drive_metadata(snapshot: Path) -> Path | None:
    for candidate in (snapshot / "drive_metadata.json", snapshot.parent / "drive_metadata.json"):
        if linked(candidate):
            raise ValueError(f"drive_metadata.json must not be a symlink: {candidate}")
        if candidate.is_file():
            return candidate
    return None


class DrivePack(InterfacePack):
    """Expose frozen documents through a sandboxed Google Drive / SharePoint-like stdio MCP server."""

    id = "drive"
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
        rel_files = local_files(root, policy=DRIVE_CORPUS_POLICY)
        extra_files: dict[str, str | bytes] = {
            "environment/mcp/drive/mcp_stdio.py": MCP_STDIO_PATH.read_text(encoding="utf-8"),
            "environment/mcp/drive/server.py": SERVER_PATH.read_text(encoding="utf-8"),
        }
        for rel in rel_files:
            extra_files[f"environment/mcp-corpus/{rel}"] = _read_stage_content(root / rel)

        args: list[str] = [
            "/opt/ops-evals/mcp/drive/server.py",
            "--corpus",
            "/opt/ops-evals/mcp/drive/corpus",
        ]
        metadata_file = _resolve_drive_metadata(root)
        if metadata_file is not None:
            extra_files["environment/mcp/drive/drive_metadata.json"] = metadata_file.read_text(encoding="utf-8")
            args.extend(["--metadata", "/opt/ops-evals/mcp/drive/drive_metadata.json"])
        args.extend(["--audit-log", AUDIT_LOG_CONTAINER_PATH])

        server = McpServerSpec(
            name="drive",
            transport="stdio",
            command="python3",
            args=tuple(args),
        )
        copy_corpus_line = (
            "COPY mcp-corpus /opt/ops-evals/mcp/drive/corpus\n"
            if rel_files
            else "RUN mkdir -p /opt/ops-evals/mcp/drive/corpus\n"
        )
        dockerfile_snippet = (
            "COPY mcp/drive /opt/ops-evals/mcp/drive\n"
            f"{copy_corpus_line}"
            "RUN mkdir -p /var/log/ops-evals-mcp "
            "&& chown -R root:root /opt/ops-evals/mcp/drive "
            "&& chmod -R a+rX,a-w /opt/ops-evals/mcp/drive "
            "&& chown -R opsagent:opsagent /var/log/ops-evals-mcp\n"
        )
        return InterfaceBundle(
            dockerfile_snippet=dockerfile_snippet,
            prompt_fragment=(
                "The approved knowledge base is accessible ONLY through the `drive` MCP server tools "
                "(`list_drives`, `list_folder`, `search_files`, `get_file_metadata`, `get_permissions`, "
                "`read_file`, `list_revisions`, `get_revision`). Use the `drive` MCP tools to inspect "
                "file approval status, permissions, and revisions before answering, and cite the exact "
                "relative `path` returned by those tools in `citations`."
            ),
            mcp_servers=(server,),
            extra_files=extra_files,
            copy_trees=(),
            collector_args=("--audit-log", AUDIT_LOG_CONTAINER_PATH),
        )

    def extract_artifacts(self, collector_payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "interface": self.id,
            "mcp_audit_log": collector_payload.get("mcp_audit_log") or [],
        }
