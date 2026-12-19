"""Real subprocess.Popen stdio pipe tests for the sandboxed Google Drive MCP server."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from ops_evals.suites.sales_procurement.suite import DEFAULT_KB_DIR

SERVER_SCRIPT = Path(__file__).resolve().parents[2] / "src/ops_evals/interfaces/gdrive_mcp/server.py"


def _send_requests(corpus: Path, audit_log: Path, messages: list[dict | str]) -> list[dict]:
    proc = subprocess.Popen(
        [sys.executable, str(SERVER_SCRIPT), "--corpus", str(corpus), "--audit-log", str(audit_log)],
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


def test_gdrive_mcp_full_stdio_protocol_and_audit_log(tmp_path: Path):
    audit_log = tmp_path / "gdrive.jsonl"
    replies = _send_requests(
        DEFAULT_KB_DIR,
        audit_log,
        [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "list_folder", "arguments": {}}},
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "search_files", "arguments": {"query": "SOC 2"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "read_file_content", "arguments": {"file_id_or_path": "security-soc2.md"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "get_document", "arguments": {"file_id_or_path": "security-soc2.md"}},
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
                "params": {"name": "list_file_revisions", "arguments": {"file_id_or_path": "security-soc2.md"}},
            },
        ],
    )
    # Notification gets zero reply -> 9 replies for 10 messages.
    assert [r["id"] for r in replies] == [1, 2, 3, 4, 5, 6, 7, 8, 9]
    assert replies[0]["result"]["protocolVersion"] == "2025-03-26"
    tool_names = {t["name"] for t in replies[2]["result"]["tools"]}
    assert tool_names == {
        "search_files",
        "list_folder",
        "get_file_metadata",
        "read_file_content",
        "get_document",
        "list_file_revisions",
    }
    listed = json.loads(replies[3]["result"]["content"][0]["text"])
    assert len(listed["files"]) == 6
    searched = json.loads(replies[4]["result"]["content"][0]["text"])
    assert any(f["path"] == "security-soc2.md" for f in searched["files"])
    content = json.loads(replies[5]["result"]["content"][0]["text"])
    assert "SOC 2 Type II" in content["content"]
    doc = json.loads(replies[6]["result"]["content"][0]["text"])
    assert doc["path"] == "security-soc2.md" and "SOC 2" in doc["body"]
    revs = json.loads(replies[8]["result"]["content"][0]["text"])
    assert len(revs["revisions"]) == 1

    audit_rows = [json.loads(line) for line in audit_log.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(audit_rows) == 6
    assert all(row["ok"] is True for row in audit_rows)


def test_gdrive_mcp_rejects_traversal_malformed_json_and_unknown_tools(tmp_path: Path):
    audit_log = tmp_path / "audit.jsonl"
    replies = _send_requests(
        DEFAULT_KB_DIR,
        audit_log,
        [
            "{not valid json",
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "read_file_content", "arguments": {"file_id_or_path": "../../etc/passwd"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "nonexistent_tool", "arguments": {}},
            },
        ],
    )
    assert replies[0]["error"]["code"] == -32700
    assert replies[1]["result"]["isError"] is True
    assert replies[2]["error"]["code"] == -32602
