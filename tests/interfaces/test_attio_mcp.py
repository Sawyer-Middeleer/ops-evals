"""Behavior tests for the sandboxed attio-mcp stdio MCP server and SQLite replica."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

from ops_evals.interfaces.attio_mcp.store import export_state, init_db
from ops_evals.suites.crm_attio.suite import DEFAULT_SNAPSHOT_PATH

SERVER_SCRIPT = Path(__file__).resolve().parents[2] / "src" / "ops_evals" / "interfaces" / "attio_mcp" / "server.py"

EXPECTED_TOOLS = {
    "list_objects",
    "list_attribute_definitions",
    "search_records",
    "query_records",
    "get_record",
    "create_record",
    "assert_record",
    "update_record",
    "delete_record",
    "list_notes",
    "create_note",
    "list_lists",
    "query_list_entries",
    "assert_list_entry",
}


def _call_stdio(db_path: Path, audit_log: Path, messages: list[dict]) -> list[dict]:
    proc = subprocess.Popen(
        [sys.executable, str(SERVER_SCRIPT), "--db", str(db_path), "--audit-log", str(audit_log)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    for msg in messages:
        proc.stdin.write(json.dumps(msg) + "\n")
    proc.stdin.flush()
    proc.stdin.close()
    stdout = proc.stdout.read()
    stderr = proc.stderr.read()
    rc = proc.wait(timeout=15)
    assert rc == 0, f"attio-mcp exited {rc}: {stderr}"
    return [json.loads(line) for line in stdout.splitlines() if line.strip()]


def test_attio_mcp_all_14_tools_over_real_stdio_pipes(tmp_path: Path) -> None:
    db_path = tmp_path / "state.sqlite3"
    audit_log = tmp_path / "attio.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db_path)

    responses = _call_stdio(
        db_path,
        audit_log,
        [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_objects", "arguments": {}}},
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "list_attribute_definitions", "arguments": {"object_slug": "deals"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "search_records", "arguments": {"query": "acme.com"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "query_records",
                    "arguments": {"object_slug": "people", "filter": {"email_addresses": "maya@acme.com"}},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {
                    "name": "get_record",
                    "arguments": {"object_slug": "companies", "record_id": "comp_acme"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {
                    "name": "assert_record",
                    "arguments": {
                        "object_slug": "people",
                        "matching_attribute": "email_addresses",
                        "values": {
                            "email_addresses": ["devon@cobalthealth.io"],
                            "phone_numbers": ["+1-555-019-2834"],
                        },
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {
                    "name": "assert_record",
                    "arguments": {
                        "object_slug": "companies",
                        "matching_attribute": "domains",
                        "values": {"name": "Veridian Freight", "domains": ["veridianfreight.com"]},
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "create_record",
                    "arguments": {
                        "object_slug": "deals",
                        "values": {"name": "Veridian Pilot", "stage": "Discovery", "value_usd": 18000},
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "update_record",
                    "arguments": {
                        "object_slug": "people",
                        "record_id": "per_maya",
                        "values": {"job_title": "VP of Operations"},
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "create_note",
                    "arguments": {
                        "parent_object": "companies",
                        "parent_record_id": "comp_acme",
                        "title": "Sync",
                        "content": "Verified update",
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {
                    "name": "list_notes",
                    "arguments": {"parent_object": "companies", "parent_record_id": "comp_acme"},
                },
            },
            {"jsonrpc": "2.0", "id": 14, "method": "tools/call", "params": {"name": "list_lists", "arguments": {}}},
            {
                "jsonrpc": "2.0",
                "id": 15,
                "method": "tools/call",
                "params": {"name": "query_list_entries", "arguments": {"list_slug": "outbound_priority"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 16,
                "method": "tools/call",
                "params": {
                    "name": "assert_list_entry",
                    "arguments": {
                        "list_slug": "outbound_priority",
                        "parent_record_id": "comp_acme",
                        "values": {"priority": "Urgent"},
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 17,
                "method": "tools/call",
                "params": {
                    "name": "delete_record",
                    "arguments": {"object_slug": "deals", "record_id": "rec_deals_0002"},
                },
            },
        ],
    )

    by_id = {resp["id"]: resp for resp in responses}
    assert len(responses) == 17  # notification gets no reply
    tool_names = {tool["name"] for tool in by_id[2]["result"]["tools"]}
    assert tool_names == EXPECTED_TOOLS

    def payload(req_id: int) -> dict:
        res = by_id[req_id]["result"]
        assert res["isError"] is False, res
        return json.loads(res["content"][0]["text"])

    assert {obj["slug"] for obj in payload(3)["objects"]} == {"companies", "deals", "people"}
    assert "Negotiation" in payload(4)["attributes"]["stage"]["options"]
    assert any(r["record_id"] == "comp_acme" for r in payload(5)["records"])
    assert [r["record_id"] for r in payload(6)["records"]] == ["per_maya"]
    assert payload(7)["values"]["name"] == "Acme Logistics Corp"
    assert payload(8)["action"] == "updated"
    assert payload(8)["record_id"] == "per_devon"
    assert payload(9)["action"] == "created"
    assert payload(10)["record_id"] == "rec_deals_0002"
    assert payload(11)["values"]["job_title"] == "VP of Operations"
    assert payload(12)["parent_record_id"] == "comp_acme"
    assert any(n["title"] == "Sync" for n in payload(13)["notes"])
    assert any(lst["list_slug"] == "outbound_priority" for lst in payload(14)["lists"])
    assert len(payload(15)["entries"]) >= 1
    assert payload(16)["values"]["priority"] == "Urgent"
    assert payload(17)["deleted"] is True

    # Ensure journal_mode=DELETE (no WAL/SHM sidecars left behind) and state persisted cleanly.
    conn = sqlite3.connect(str(db_path))
    try:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    finally:
        conn.close()
    assert mode.lower() == "delete"
    assert not (tmp_path / "state.sqlite3-wal").exists()

    exported = export_state(db_path)
    assert any(r["values"]["name"] == "Veridian Freight" for r in exported["records"]["companies"])
    assert all(r["record_id"] != "rec_deals_0002" for r in exported["records"]["deals"])

    audit_entries = [json.loads(line) for line in audit_log.read_text(encoding="utf-8").splitlines() if line.strip()]
    write_ops = [entry["op"] for entry in audit_entries if entry.get("write") is True and entry.get("ok") is True]
    assert write_ops == [
        "assert_record",
        "assert_record",
        "create_record",
        "update_record",
        "create_note",
        "assert_list_entry",
        "delete_record",
    ]


def test_attio_mcp_rejects_invalid_options_and_missing_parents(tmp_path: Path) -> None:
    db_path = tmp_path / "state.sqlite3"
    audit_log = tmp_path / "attio.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db_path)

    responses = _call_stdio(
        db_path,
        audit_log,
        [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "update_record",
                    "arguments": {
                        "object_slug": "deals",
                        "record_id": "deal_acme_ops",
                        "values": {"stage": "Made Up Stage"},
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "create_note",
                    "arguments": {
                        "parent_object": "companies",
                        "parent_record_id": "comp_does_not_exist",
                        "title": "Orphan",
                        "content": "Should fail",
                    },
                },
            },
        ],
    )
    by_id = {resp["id"]: resp for resp in responses}
    assert by_id[2]["result"]["isError"] is True
    assert "invalid option" in by_id[2]["result"]["content"][0]["text"]
    assert by_id[3]["result"]["isError"] is True
    assert "not found" in by_id[3]["result"]["content"][0]["text"]

    audit_entries = [json.loads(line) for line in audit_log.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(audit_entries) == 2
    assert all(entry["ok"] is False for entry in audit_entries)
