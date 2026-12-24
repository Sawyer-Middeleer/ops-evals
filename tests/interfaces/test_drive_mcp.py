"""Real subprocess.Popen stdio pipe tests for the generic Drive / SharePoint MCP server and DrivePack."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from ops_evals.interfaces.drive.pack import AUDIT_LOG_CONTAINER_PATH, DrivePack
from ops_evals.interfaces.local_files import LocalFilesPack
from ops_evals.registry import discover_interfaces

SERVER_SCRIPT = Path(__file__).resolve().parents[2] / "src" / "ops_evals" / "interfaces" / "drive" / "server.py"

EXPECTED_TOOLS = {
    "list_drives",
    "list_folder",
    "search_files",
    "get_file_metadata",
    "get_permissions",
    "read_file",
    "list_revisions",
    "get_revision",
}


def _seed_corpus(root: Path, *, sidecar_inside_corpus: bool = False) -> tuple[Path, Path]:
    corpus = root / "corpus"
    (corpus / "policies").mkdir(parents=True)
    (corpus / "security-soc2.md").write_text(
        "# SOC 2 Type II\n\nLine 2\nWe hold a current SOC 2 Type II report.\nLine 5\n",
        encoding="utf-8",
    )
    (corpus / "policies" / "draft-notes-unapproved.md").write_text(
        "# Draft Notes\n\nPlanned Q2 2027 BYOK beta.\n",
        encoding="utf-8",
    )
    metadata = {
        "drives": [
            {
                "drive_id": "drv_security",
                "name": "Security & Compliance",
                "kind": "sharepoint_site",
                "site": "compliance.sharepoint.local",
            },
            {
                "drive_id": "drv_drafts",
                "name": "Internal Drafts",
                "kind": "shared_drive",
                "site": "drafts.sharepoint.local",
            },
        ],
        "files": {
            "security-soc2.md": {
                "drive": "Security & Compliance",
                "title": "SOC 2 Type II Report Summary",
                "owner": "security@company.example",
                "approval_status": "approved",
                "modified_time": "2026-10-15T09:00:00Z",
                "permissions": {
                    "scope": "internal",
                    "editors": ["security@company.example"],
                    "viewers": ["sales@company.example"],
                    "external_sharing": False,
                },
                "revisions": [
                    {
                        "revision_id": "rev_soc2_1",
                        "modified_time": "2026-09-01T09:00:00Z",
                        "author": "security@company.example",
                        "summary": "Initial draft",
                        "content": "# SOC 2 Draft\nPending auditor signoff.",
                    },
                    {
                        "revision_id": "rev_soc2_2",
                        "modified_time": "2026-10-15T09:00:00Z",
                        "author": "ciso@company.example",
                        "summary": "Final approved summary",
                    },
                ],
            },
            "policies/draft-notes-unapproved.md": {
                "drive": "Internal Drafts",
                "title": "Unapproved Roadmap Draft",
                "owner": "pm@company.example",
                "approval_status": "draft",
                "permissions": {
                    "scope": "restricted",
                    "editors": ["pm@company.example"],
                    "viewers": ["pm@company.example"],
                    "external_sharing": False,
                },
            },
        },
    }
    meta_path = (corpus / "drive_metadata.json") if sidecar_inside_corpus else (root / "drive_metadata.json")
    meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return corpus, meta_path


def _send_requests(
    corpus: Path,
    audit_log: Path,
    messages: list[dict | str],
    *,
    metadata_path: Path | None = None,
) -> list[dict]:
    cmd = [sys.executable, str(SERVER_SCRIPT), "--corpus", str(corpus), "--audit-log", str(audit_log)]
    if metadata_path is not None:
        cmd.extend(["--metadata", str(metadata_path)])
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin is not None and proc.stdout is not None
    for msg in messages:
        line = msg if isinstance(msg, str) else json.dumps(msg)
        proc.stdin.write(line + "\n")
    proc.stdin.flush()
    proc.stdin.close()
    raw_out = proc.stdout.read()
    stderr = proc.stderr.read() if proc.stderr else ""
    rc = proc.wait(timeout=15)
    assert rc == 0, stderr
    return [json.loads(line) for line in raw_out.splitlines() if line.strip()]


def test_drive_mcp_all_8_tools_and_drive_metadata_isolation(tmp_path: Path) -> None:
    corpus, _ = _seed_corpus(tmp_path, sidecar_inside_corpus=True)
    audit_log = tmp_path / "drive.jsonl"

    replies = _send_requests(
        corpus,
        audit_log,
        [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "list_drives", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "list_folder", "arguments": {}}},
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "list_folder", "arguments": {"drive": "Internal Drafts", "folder": "policies"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "search_files", "arguments": {"query": "SOC 2", "drive": "Security & Compliance"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {"name": "get_file_metadata", "arguments": {"file_id_or_path": "security-soc2.md"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {
                    "name": "get_permissions",
                    "arguments": {"file_id_or_path": "policies/draft-notes-unapproved.md"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "read_file",
                    "arguments": {"file_id_or_path": "security-soc2.md", "line_start": 3, "line_limit": 2},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {"name": "list_revisions", "arguments": {"file_id_or_path": "security-soc2.md"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {"name": "get_revision", "arguments": {"revision_id": "rev_soc2_1"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {"name": "read_file", "arguments": {"file_id_or_path": "drive_metadata.json"}},
            },
        ],
    )

    by_id = {r["id"]: r for r in replies}
    assert [r["id"] for r in replies] == list(range(1, 14))
    assert by_id[1]["result"]["protocolVersion"] == "2025-03-26"
    tool_names = {t["name"] for t in by_id[3]["result"]["tools"]}
    assert tool_names == EXPECTED_TOOLS
    assert all(re.fullmatch(r"^[a-z0-9_]+$", name) for name in tool_names)

    def payload(req_id: int) -> dict:
        res = by_id[req_id]["result"]
        assert res["isError"] is False, res
        return json.loads(res["content"][0]["text"])

    drives = {d["name"]: d for d in payload(4)["drives"]}
    assert set(drives) == {"Security & Compliance", "Internal Drafts"}
    assert drives["Security & Compliance"]["file_count"] == 1

    root_listing = payload(5)
    assert [f["path"] for f in root_listing["files"]] == ["security-soc2.md"]
    assert "drive_metadata.json" not in [f["path"] for f in root_listing["files"]]
    assert root_listing["subfolders"] == ["policies"]

    drafts_listing = payload(6)
    assert [f["path"] for f in drafts_listing["files"]] == ["policies/draft-notes-unapproved.md"]

    searched = payload(7)
    assert [f["path"] for f in searched["files"]] == ["security-soc2.md"]

    meta = payload(8)
    assert meta["approval_status"] == "approved"
    assert meta["drive"] == "Security & Compliance"

    perms = payload(9)
    assert perms["scope"] == "restricted"
    assert perms["external_sharing"] is False

    sliced = payload(10)
    assert sliced["content"] == "Line 2\nWe hold a current SOC 2 Type II report."
    assert sliced["total_lines"] == 5

    revs = payload(11)
    assert [r["revision_id"] for r in revs["revisions"]] == ["rev_soc2_1", "rev_soc2_2"]

    hist = payload(12)
    assert hist["path"] == "security-soc2.md"
    assert "Pending auditor signoff." in hist["content"]

    # drive_metadata.json must NOT be readable as a corpus file.
    assert by_id[13]["result"]["isError"] is True
    assert "not found" in by_id[13]["result"]["content"][0]["text"]

    audit_rows = [json.loads(line) for line in audit_log.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(audit_rows) == 10
    assert sum(1 for r in audit_rows if r["ok"] is True) == 9


def test_drive_mcp_rejects_traversal_malformed_json_unknown_tools_and_symlinks(tmp_path: Path) -> None:
    corpus, meta_path = _seed_corpus(tmp_path, sidecar_inside_corpus=False)
    outside = tmp_path / "secret.txt"
    outside.write_text("TOP SECRET", encoding="utf-8")
    (corpus / "escape.md").symlink_to(outside)

    audit_log = tmp_path / "audit.jsonl"
    replies = _send_requests(
        corpus,
        audit_log,
        [
            "{not valid json",
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "read_file", "arguments": {"file_id_or_path": "../../etc/passwd"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "read_file", "arguments": {"file_id_or_path": "escape.md"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "nonexistent_tool", "arguments": {}},
            },
        ],
        metadata_path=meta_path,
    )
    assert replies[0]["error"]["code"] == -32700
    assert replies[1]["result"]["isError"] is True
    assert replies[2]["result"]["isError"] is True
    assert replies[3]["error"]["code"] == -32602


def test_drive_and_local_files_packs_isolate_drive_metadata_and_set_non_root_perms(tmp_path: Path) -> None:
    corpus, _ = _seed_corpus(tmp_path, sidecar_inside_corpus=True)

    drive_pack = DrivePack()
    drive_bundle = drive_pack.prepare_bundle(corpus, case={}, dataset={})
    assert drive_bundle.mcp_servers[0].name == "drive"
    assert "--metadata" in drive_bundle.mcp_servers[0].args
    assert drive_bundle.collector_args == ("--audit-log", AUDIT_LOG_CONTAINER_PATH)
    assert "environment/mcp/drive/drive_metadata.json" in drive_bundle.extra_files
    assert "environment/mcp-corpus/drive_metadata.json" not in drive_bundle.extra_files
    assert "environment/mcp-corpus/security-soc2.md" in drive_bundle.extra_files
    assert "chown -R root:root /opt/ops-evals/mcp/drive" in drive_bundle.dockerfile_snippet
    assert "chmod -R a+rX,a-w /opt/ops-evals/mcp/drive" in drive_bundle.dockerfile_snippet
    assert "chown -R opsagent:opsagent /var/log/ops-evals-mcp" in drive_bundle.dockerfile_snippet

    # Also test sibling drive_metadata.json (snapshot.parent / "drive_metadata.json")
    sibling_root = tmp_path / "sibling"
    sibling_corpus, _ = _seed_corpus(sibling_root, sidecar_inside_corpus=False)
    sibling_bundle = drive_pack.prepare_bundle(sibling_corpus, case={}, dataset={})
    assert "environment/mcp/drive/drive_metadata.json" in sibling_bundle.extra_files
    assert "environment/mcp-corpus/drive_metadata.json" not in sibling_bundle.extra_files

    local_pack = LocalFilesPack()
    local_bundle = local_pack.prepare_bundle(corpus, case={}, dataset={})
    assert "environment/kb/security-soc2.md" in local_bundle.extra_files
    assert "environment/kb/drive_metadata.json" not in local_bundle.extra_files
    assert "chown -R root:root /workspace/kb" in local_bundle.dockerfile_snippet
    assert "chmod -R a+rX,a-w /workspace/kb" in local_bundle.dockerfile_snippet

    reg = discover_interfaces()
    assert {"local-files", "drive"} <= set(reg.names())
    assert isinstance(reg.get("drive"), DrivePack)
