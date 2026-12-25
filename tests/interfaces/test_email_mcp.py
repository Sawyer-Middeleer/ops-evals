"""Standalone stdio MCP tests for the generic email interface (no workflow suite)."""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from ops_evals.interfaces.email.pack import AUDIT_LOG_CONTAINER_PATH, DB_CONTAINER_PATH, EmailPack
from ops_evals.interfaces.email.store import export_state, init_db, normalize_email_snapshot
from ops_evals.registry import discover_interfaces

SERVER_SCRIPT = Path(__file__).resolve().parents[2] / "src" / "ops_evals" / "interfaces" / "email" / "server.py"

EXPECTED_TOOLS = {
    "list_folders",
    "search_messages",
    "list_threads",
    "get_thread",
    "get_message",
    "list_drafts",
    "create_draft",
    "update_draft",
    "send_message",
    "apply_labels",
}


def _seed_snapshot(path: Path) -> Path:
    snapshot = {
        "schema_version": 1,
        "mailbox": {
            "address": "ops@company.example",
            "display_name": "Operations",
            "folders": ["inbox", "sent", "drafts", "archive"],
        },
        "threads": [
            {
                "thread_id": "thr_renewal",
                "subject": "Kestrel Renewal Terms",
                "participants": ["buyer@kestrel.example", "ops@company.example"],
                "labels": ["inbox", "renewal"],
                "folder": "inbox",
                "updated_at": "2026-12-10T10:30:00Z",
            }
        ],
        "messages": [
            {
                "message_id": "msg_01",
                "thread_id": "thr_renewal",
                "folder": "inbox",
                "from": "buyer@kestrel.example",
                "to": ["ops@company.example"],
                "cc": [],
                "subject": "Kestrel Renewal Terms",
                "body": "Can you confirm our Net 30 renewal invoice?",
                "sent_at": "2026-12-10T10:30:00Z",
                "labels": ["inbox", "renewal"],
                "is_read": False,
            }
        ],
        "drafts": [
            {
                "draft_id": "drf_seed_01",
                "thread_id": "thr_renewal",
                "to": ["buyer@kestrel.example"],
                "cc": [],
                "subject": "Re: Kestrel Renewal Terms",
                "body": "Draft placeholder",
                "updated_at": "2026-12-10T11:00:00Z",
            }
        ],
    }
    path.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    return path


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
    assert rc == 0, f"email server exited {rc}: {stderr}"
    return [json.loads(line) for line in stdout.splitlines() if line.strip()]


def test_email_mcp_all_10_tools_over_real_stdio_pipes(tmp_path: Path) -> None:
    snap_path = _seed_snapshot(tmp_path / "snapshot.json")
    db_path = tmp_path / "state.sqlite3"
    audit_log = tmp_path / "email.jsonl"
    init_db(snap_path, db_path)

    responses = _call_stdio(
        db_path,
        audit_log,
        [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_folders", "arguments": {}}},
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "search_messages", "arguments": {"query": "Net 30"}},
            },
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "list_threads", "arguments": {}}},
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "get_thread", "arguments": {"thread_id": "thr_renewal"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "get_message", "arguments": {"message_id": "msg_01"}},
            },
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "list_drafts", "arguments": {}}},
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {
                    "name": "create_draft",
                    "arguments": {
                        "to": ["cfo@company.example"],
                        "subject": "Approval Check",
                        "body": "Please confirm Net 30.",
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "update_draft",
                    "arguments": {
                        "draft_id": "drf_seed_01",
                        "body": "Confirmed: Net 30 renewal invoice attached.",
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {"name": "send_message", "arguments": {"draft_id": "drf_seed_01"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "apply_labels",
                    "arguments": {
                        "thread_id": "thr_renewal",
                        "add_labels": ["completed"],
                        "remove_labels": ["renewal"],
                    },
                },
            },
        ],
    )

    by_id = {resp["id"]: resp for resp in responses}
    assert len(responses) == 12
    tool_names = {tool["name"] for tool in by_id[2]["result"]["tools"]}
    assert tool_names == EXPECTED_TOOLS
    assert all(re.fullmatch(r"^[a-z0-9_]+$", name) for name in tool_names)

    def payload(req_id: int) -> dict:
        res = by_id[req_id]["result"]
        assert res["isError"] is False, res
        return json.loads(res["content"][0]["text"])

    folders = {f["name"]: f for f in payload(3)["folders"]}
    assert folders["inbox"]["unread_count"] == 1
    assert folders["drafts"]["message_count"] == 1
    assert [m["message_id"] for m in payload(4)["messages"]] == ["msg_01"]
    assert payload(5)["threads"][0]["thread_id"] == "thr_renewal"
    assert len(payload(6)["messages"]) == 1
    assert payload(7)["from"] == "buyer@kestrel.example"
    assert payload(8)["drafts"][0]["draft_id"] == "drf_seed_01"
    assert payload(9)["draft_id"] == "drf_0001"
    assert "Confirmed: Net 30" in payload(10)["body"]
    sent = payload(11)
    assert sent["folder"] == "sent"
    assert sent["thread_id"] == "thr_renewal"
    labeled = payload(12)
    assert labeled["labels"] == ["inbox", "sent", "completed"]

    conn = sqlite3.connect(str(db_path))
    try:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    finally:
        conn.close()
    assert mode.lower() == "delete"
    assert not (tmp_path / "state.sqlite3-wal").exists()

    exported = export_state(db_path)
    assert [d["draft_id"] for d in exported["drafts"]] == ["drf_0001"]  # drf_seed_01 consumed on send
    assert len(exported["messages"]) == 2

    audit_entries = [json.loads(line) for line in audit_log.read_text(encoding="utf-8").splitlines() if line.strip()]
    write_ops = [entry["op"] for entry in audit_entries if entry.get("write") is True and entry.get("ok") is True]
    assert write_ops == ["create_draft", "update_draft", "send_message", "apply_labels"]


def test_email_mcp_logs_failed_write_attempts_with_write_attempted_flag(tmp_path: Path) -> None:
    snap_path = _seed_snapshot(tmp_path / "snapshot.json")
    db_path = tmp_path / "state.sqlite3"
    audit_log = tmp_path / "email.jsonl"
    init_db(snap_path, db_path)

    responses = _call_stdio(
        db_path,
        audit_log,
        [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "update_draft", "arguments": {"draft_id": "drf_missing", "body": "hi"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "send_message", "arguments": {"to": [], "subject": "No recipient", "body": "x"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "apply_labels", "arguments": {"add_labels": ["vip"]}},
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "get_message", "arguments": {"message_id": "msg_missing"}},
            },
        ],
    )
    by_id = {resp["id"]: resp for resp in responses}
    assert by_id[2]["result"]["isError"] is True
    assert "not found" in by_id[2]["result"]["content"][0]["text"]
    assert by_id[3]["result"]["isError"] is True
    assert "at least one 'to' recipient" in by_id[3]["result"]["content"][0]["text"]
    assert by_id[4]["result"]["isError"] is True
    assert "requires message_id or thread_id" in by_id[4]["result"]["content"][0]["text"]
    assert by_id[5]["result"]["isError"] is True
    assert "not found" in by_id[5]["result"]["content"][0]["text"]

    audit_entries = [json.loads(line) for line in audit_log.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(audit_entries) == 4
    failed_writes = [entry for entry in audit_entries if entry.get("write") is True]
    assert len(failed_writes) == 3
    assert all(entry.get("ok") is False and entry.get("write_attempted") is True for entry in failed_writes)
    failed_read = next(entry for entry in audit_entries if entry["tool"] == "get_message")
    assert failed_read["ok"] is False
    assert "write" not in failed_read


def test_email_pack_bundle_non_root_permissions_and_registry(tmp_path: Path) -> None:
    snap_path = _seed_snapshot(tmp_path / "snapshot.json")
    pack = EmailPack()
    bundle = pack.prepare_bundle(snap_path, case={}, dataset={})
    assert bundle.mcp_servers[0].name == "email"
    assert bundle.collector_args == ("--db", DB_CONTAINER_PATH, "--audit-log", AUDIT_LOG_CONTAINER_PATH)
    assert "chown -R root:root /opt/ops-evals/mcp/email" in bundle.dockerfile_snippet
    assert "chmod -R a+rX,a-w /opt/ops-evals/mcp/email" in bundle.dockerfile_snippet
    assert "chown -R opsagent:opsagent /var/lib/ops-evals-email /var/log/ops-evals-mcp" in bundle.dockerfile_snippet
    assert set(bundle.extra_files) == {
        "environment/mcp/email/mcp_stdio.py",
        "environment/mcp/email/store.py",
        "environment/mcp/email/server.py",
        "environment/mcp/email/snapshot.json",
    }

    reg = discover_interfaces()
    assert "email" in reg.names()
    assert isinstance(reg.get("email"), EmailPack)


def test_email_pack_rejects_symlinked_snapshot_paths(tmp_path: Path) -> None:
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    real_snap = _seed_snapshot(real_dir / "snapshot.json")

    sym_file = tmp_path / "sym-snapshot.json"
    sym_file.symlink_to(real_snap)

    sym_dir = tmp_path / "sym-dir"
    sym_dir.symlink_to(real_dir)

    dir_with_sym_file = tmp_path / "dir-with-sym"
    dir_with_sym_file.mkdir()
    (dir_with_sym_file / "snapshot.json").symlink_to(real_snap)

    pack = EmailPack()
    for bad in (sym_file, sym_dir, dir_with_sym_file):
        with pytest.raises(ValueError, match="symlink"):
            pack.prepare_bundle(bad, case={}, dataset={})


def test_email_staged_container_boot_isolated_and_store_invariants(tmp_path: Path) -> None:
    snap_path = _seed_snapshot(tmp_path / "snapshot.json")
    bundle = EmailPack().prepare_bundle(snap_path, case={}, dataset={})
    stage_root = tmp_path / "stage"
    for rel, content in bundle.extra_files.items():
        dst = stage_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            dst.write_bytes(content)
        else:
            dst.write_text(content, encoding="utf-8")

    mcp_dir = stage_root / "environment" / "mcp" / "email"
    db_path = tmp_path / "iso-email.sqlite3"
    audit_log = tmp_path / "iso-email.jsonl"
    init_res = subprocess.run(
        [
            sys.executable,
            "-I",
            str(mcp_dir / "store.py"),
            "init",
            "--snapshot",
            str(mcp_dir / "snapshot.json"),
            "--db",
            str(db_path),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert init_res.returncode == 0, init_res.stderr

    proc = subprocess.Popen(
        [sys.executable, "-I", str(mcp_dir / "server.py"), "--db", str(db_path), "--audit-log", str(audit_log)],
        cwd=tmp_path,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    for req in (
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        # Direct send_message without draft_id creates a new thread.
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "send_message",
                "arguments": {"to": ["legal@kestrel.example"], "subject": "Direct Note", "body": "Sent directly."},
            },
        },
        # apply_labels on message_id syncs parent thread labels.
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "apply_labels", "arguments": {"message_id": "msg_01", "add_labels": ["urgent"]}},
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "list_threads", "arguments": {"label": "urgent"}},
        },
        # apply_labels rejects passing both message_id and thread_id, and rejects whitespace folder.
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "apply_labels",
                "arguments": {"message_id": "msg_01", "thread_id": "thr_renewal", "add_labels": ["x"]},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "apply_labels", "arguments": {"message_id": "msg_01", "folder": "   "}},
        },
        # Invalid limit rejected.
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": "list_threads", "arguments": {"limit": 0}},
        },
    ):
        proc.stdin.write(json.dumps(req) + "\n")
    proc.stdin.flush()
    proc.stdin.close()
    out = proc.stdout.read()
    err = proc.stderr.read()
    assert proc.wait(timeout=15) == 0, err
    replies = {r["id"]: r for r in (json.loads(line) for line in out.splitlines() if line.strip())}
    assert {t["name"] for t in replies[2]["result"]["tools"]} == EXPECTED_TOOLS
    direct_sent = json.loads(replies[3]["result"]["content"][0]["text"])
    assert direct_sent["folder"] == "sent"
    assert direct_sent["thread_id"].startswith("thr_")
    assert [t["thread_id"] for t in json.loads(replies[5]["result"]["content"][0]["text"])["threads"]] == [
        "thr_renewal"
    ]
    assert replies[6]["result"]["isError"] is True
    assert "not both" in replies[6]["result"]["content"][0]["text"]
    assert replies[7]["result"]["isError"] is True
    assert "nonempty string" in replies[7]["result"]["content"][0]["text"]
    assert replies[8]["result"]["isError"] is True
    assert "limit must be an integer" in replies[8]["result"]["content"][0]["text"]

    # normalize_email_snapshot handles string `to` cleanly during thread synthesis (PRUNE-003) and guards secrets/dups.
    synth = normalize_email_snapshot(
        {
            "messages": [
                {
                    "message_id": "m1",
                    "thread_id": "t1",
                    "from": "alice@example.com",
                    "to": "bob@example.com",
                    "subject": "Hi",
                    "body": "Hello",
                }
            ]
        }
    )
    assert synth["threads"][0]["participants"] == ["alice@example.com", "bob@example.com"]
    assert synth["messages"][0]["to"] == ["bob@example.com"]

    with pytest.raises(ValueError, match="secret-bearing"):
        normalize_email_snapshot({"auth_header": "Bearer x", "messages": []})
    with pytest.raises(ValueError, match="missing 'from'"):
        normalize_email_snapshot({"messages": [{"message_id": "m1", "thread_id": "t1", "to": "bob@example.com"}]})
    with pytest.raises(ValueError, match="references missing thread_id"):
        normalize_email_snapshot(
            {
                "threads": [],
                "messages": [{"message_id": "m1", "thread_id": "t_missing", "from": "a@example.com"}],
            }
        )
