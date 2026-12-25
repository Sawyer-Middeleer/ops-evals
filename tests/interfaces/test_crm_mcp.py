"""Behavior tests for the sandboxed generic crm stdio MCP server, SQLite replica, and CrmPack."""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from ops_evals.interfaces.crm.pack import AUDIT_LOG_CONTAINER_PATH, DB_CONTAINER_PATH, CrmPack
from ops_evals.interfaces.crm.store import export_state, init_db, normalize_crm_export
from ops_evals.registry import discover_interfaces

SERVER_SCRIPT = Path(__file__).resolve().parents[2] / "src" / "ops_evals" / "interfaces" / "crm" / "server.py"

EXPECTED_TOOLS = {
    "list_object_schemas",
    "describe_object",
    "search_records",
    "query_records",
    "get_record",
    "list_notes",
    "list_pipelines",
    "query_pipeline_entries",
    "create_record",
    "upsert_record",
    "update_record",
    "delete_record",
    "create_note",
    "upsert_pipeline_entry",
}


def _seed_snapshot(path: Path) -> Path:
    snapshot = {
        "schema_version": 1,
        "workspace": {"id": "ws-test", "name": "Test CRM", "currency": "USD"},
        "objects": {
            "companies": {
                "slug": "companies",
                "unique_attributes": ["domains"],
                "attributes": {
                    "name": {"type": "text", "required": True},
                    "domains": {"type": "domain_list", "unique": True},
                    "description": {"type": "text"},
                    "industry": {"type": "text"},
                },
            },
            "contacts": {
                "slug": "contacts",
                "unique_attributes": ["emails"],
                "attributes": {
                    "name": {"type": "text", "required": True},
                    "emails": {"type": "email_list", "unique": True},
                    "job_title": {"type": "text"},
                    "phones": {"type": "phone_list"},
                    "company_id": {"type": "record_reference", "target": "companies"},
                    "relationship_type": {"type": "select", "options": ["Lead", "Prospect", "Customer", "Partner"]},
                },
            },
            "deals": {
                "slug": "deals",
                "unique_attributes": [],
                "attributes": {
                    "name": {"type": "text", "required": True},
                    "stage": {
                        "type": "select",
                        "options": ["Discovery", "Proposal", "Negotiation", "Closed Won", "Closed Lost"],
                    },
                    "value_usd": {"type": "number"},
                    "close_date": {"type": "date"},
                    "company_id": {"type": "record_reference", "target": "companies"},
                    "primary_contact_id": {"type": "record_reference", "target": "contacts"},
                },
            },
        },
        "records": {
            "companies": [
                {
                    "record_id": "comp_acme",
                    "values": {
                        "name": "Acme Logistics Corp",
                        "domains": ["acme.com"],
                        "description": "Mid-market freight routing software",
                        "industry": "Logistics",
                    },
                },
                {
                    "record_id": "comp_cobalt",
                    "values": {
                        "name": "Cobalt Health Systems",
                        "domains": ["cobalthealth.io"],
                        "description": "Clinic scheduling platform",
                        "industry": "Healthcare",
                    },
                },
            ],
            "contacts": [
                {
                    "record_id": "con_maya",
                    "values": {
                        "name": "Maya Chen",
                        "emails": ["maya@acme.com"],
                        "job_title": "Director of Operations",
                        "company_id": "comp_acme",
                        "relationship_type": "Prospect",
                    },
                },
                {
                    "record_id": "con_devon",
                    "values": {
                        "name": "Devon Brooks",
                        "emails": ["devon@cobalthealth.io"],
                        "job_title": "VP IT",
                        "company_id": "comp_cobalt",
                        "relationship_type": "Prospect",
                    },
                },
            ],
            "deals": [
                {
                    "record_id": "deal_acme_ops",
                    "values": {
                        "name": "Acme - Ops Automation",
                        "stage": "Discovery",
                        "value_usd": 24000,
                        "close_date": "2027-02-15",
                        "company_id": "comp_acme",
                        "primary_contact_id": "con_maya",
                    },
                }
            ],
        },
        "notes": [
            {
                "note_id": "note_seed_01",
                "parent_object": "companies",
                "parent_record_id": "comp_acme",
                "title": "Initial Intro",
                "content": "Met Maya Chen at Ops Summit.",
                "created_at": "2026-11-15T14:00:00Z",
            }
        ],
        "pipelines": {
            "outbound_priority": {
                "parent_object": "companies",
                "entries": [
                    {
                        "entry_id": "entry_seed_01",
                        "parent_record_id": "comp_acme",
                        "values": {"priority": "High"},
                    }
                ],
            }
        },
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
    assert rc == 0, f"crm server exited {rc}: {stderr}"
    return [json.loads(line) for line in stdout.splitlines() if line.strip()]


def test_crm_mcp_all_14_tools_over_real_stdio_pipes(tmp_path: Path) -> None:
    snap_path = _seed_snapshot(tmp_path / "snapshot.json")
    db_path = tmp_path / "state.sqlite3"
    audit_log = tmp_path / "crm.jsonl"
    init_db(snap_path, db_path)

    responses = _call_stdio(
        db_path,
        audit_log,
        [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "list_object_schemas", "arguments": {}},
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "describe_object", "arguments": {"object_slug": "deals"}},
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
                    "arguments": {"object_slug": "contacts", "filter": {"emails": "maya@acme.com"}},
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
                    "name": "upsert_record",
                    "arguments": {
                        "object_slug": "contacts",
                        "matching_attribute": "emails",
                        "values": {
                            "emails": ["devon@cobalthealth.io"],
                            "phones": ["+1-555-019-2834"],
                        },
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {
                    "name": "upsert_record",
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
                        "object_slug": "contacts",
                        "record_id": "con_maya",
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
            {"jsonrpc": "2.0", "id": 14, "method": "tools/call", "params": {"name": "list_pipelines", "arguments": {}}},
            {
                "jsonrpc": "2.0",
                "id": 15,
                "method": "tools/call",
                "params": {"name": "query_pipeline_entries", "arguments": {"pipeline_slug": "outbound_priority"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 16,
                "method": "tools/call",
                "params": {
                    "name": "upsert_pipeline_entry",
                    "arguments": {
                        "pipeline_slug": "outbound_priority",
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
    assert all(re.fullmatch(r"^[a-z0-9_]+$", name) for name in tool_names)

    def payload(req_id: int) -> dict:
        res = by_id[req_id]["result"]
        assert res["isError"] is False, res
        return json.loads(res["content"][0]["text"])

    assert {obj["slug"] for obj in payload(3)["objects"]} == {"companies", "contacts", "deals"}
    assert "Negotiation" in payload(4)["attributes"]["stage"]["options"]
    assert any(r["record_id"] == "comp_acme" for r in payload(5)["records"])
    assert [r["record_id"] for r in payload(6)["records"]] == ["con_maya"]
    assert payload(7)["values"]["name"] == "Acme Logistics Corp"
    assert payload(8)["action"] == "updated"
    assert payload(8)["record_id"] == "con_devon"
    assert payload(8)["values"]["phones"] == ["+1-555-019-2834"]
    assert payload(9)["action"] == "created"
    assert payload(10)["record_id"] == "rec_deals_0002"
    assert payload(11)["values"]["job_title"] == "VP of Operations"
    assert payload(12)["parent_record_id"] == "comp_acme"
    assert any(n["title"] == "Sync" for n in payload(13)["notes"])
    assert any(p["pipeline_slug"] == "outbound_priority" for p in payload(14)["pipelines"])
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
        "upsert_record",
        "upsert_record",
        "create_record",
        "update_record",
        "create_note",
        "upsert_pipeline_entry",
        "delete_record",
    ]


def test_crm_mcp_logs_failed_write_attempts_with_write_attempted_flag(tmp_path: Path) -> None:
    snap_path = _seed_snapshot(tmp_path / "snapshot.json")
    db_path = tmp_path / "state.sqlite3"
    audit_log = tmp_path / "crm.jsonl"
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
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "get_record",
                    "arguments": {"object_slug": "companies", "record_id": "missing"},
                },
            },
        ],
    )
    by_id = {resp["id"]: resp for resp in responses}
    assert by_id[2]["result"]["isError"] is True
    assert "invalid option" in by_id[2]["result"]["content"][0]["text"]
    assert by_id[3]["result"]["isError"] is True
    assert "not found" in by_id[3]["result"]["content"][0]["text"]
    assert by_id[4]["result"]["isError"] is True

    audit_entries = [json.loads(line) for line in audit_log.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(audit_entries) == 3
    failed_writes = [entry for entry in audit_entries if entry.get("write") is True]
    assert len(failed_writes) == 2
    assert all(entry["ok"] is False and entry.get("write_attempted") is True for entry in failed_writes)
    failed_read = [entry for entry in audit_entries if entry["tool"] == "get_record"][0]
    assert failed_read["ok"] is False
    assert "write" not in failed_read


def test_normalize_crm_export_maps_external_aliases_and_rejects_secrets() -> None:
    external = {
        "workspace": {"id": "ws-ext", "name": "Imported HubSpot/Salesforce/Attio"},
        "records": {
            "accounts": [
                {"record_id": "acc_1", "values": {"name": "Northbridge", "domain": "northbridge.io"}},
            ],
            "people": [
                {
                    "id": {"record_id": "per_1"},
                    "values": {
                        "name": "Priya Nair",
                        "email_addresses": ["priya@northbridge.io"],
                        "phone_numbers": "+1-555-010-1000",
                        "company_id": "acc_1",
                    },
                }
            ],
            "opportunities": [
                {
                    "record_id": "opp_1",
                    "values": {"name": "Northbridge Grid", "stage": "Negotiation", "value_usd": 52000},
                }
            ],
        },
        "notes": [
            {
                "note_id": "n1",
                "parent_object": "opportunities",
                "parent_record_id": "opp_1",
                "title": "CFO Freeze",
                "content": "Hold close date.",
            }
        ],
        "lists": {
            "exec_review": {
                "parent_object": "opportunities",
                "entries": [{"entry_id": "e1", "parent_record_id": "opp_1", "values": {"tier": "A"}}],
            }
        },
    }
    norm = normalize_crm_export(external)
    assert set(norm["records"]) == {"companies", "contacts", "deals"}
    assert norm["records"]["companies"][0]["values"]["domains"] == ["northbridge.io"]
    assert norm["records"]["contacts"][0]["values"]["emails"] == ["priya@northbridge.io"]
    assert norm["records"]["contacts"][0]["values"]["phones"] == ["+1-555-010-1000"]
    assert norm["notes"][0]["parent_object"] == "deals"
    assert "exec_review" in norm["pipelines"]
    assert norm["pipelines"]["exec_review"]["parent_object"] == "deals"

    with pytest.raises(ValueError, match="secret-bearing"):
        normalize_crm_export({"records": {"companies": []}, "api_key": "leaked"})


def test_normalize_crm_export_handles_string_id_and_rejects_cross_alias_duplicate_ids() -> None:
    hubspot_like = {
        "records": {
            "accounts": [
                {"id": "hs_acc_1", "values": {"name": "Northbridge", "domain": "northbridge.io"}},
            ],
            "companies": [
                {"id": "comp_2", "values": {"name": "Veridian", "domains": ["veridian.com"]}},
            ],
        }
    }
    norm = normalize_crm_export(hubspot_like)
    assert [r["record_id"] for r in norm["records"]["companies"]] == ["hs_acc_1", "comp_2"]

    with pytest.raises(ValueError, match="invalid id"):
        normalize_crm_export({"records": {"companies": [{"id": 12345, "values": {"name": "Bad"}}]}})

    with pytest.raises(ValueError, match="duplicate record_id 'dup_1' in companies"):
        normalize_crm_export(
            {
                "records": {
                    "accounts": [{"id": "dup_1", "values": {"name": "A"}}],
                    "companies": [{"record_id": "dup_1", "values": {"name": "B"}}],
                }
            }
        )


def test_crm_pack_rejects_symlinked_snapshot_paths(tmp_path: Path) -> None:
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

    pack = CrmPack()
    for bad in (sym_file, sym_dir, dir_with_sym_file):
        with pytest.raises(ValueError, match="symlink"):
            pack.prepare_bundle(bad, case={}, dataset={})


def test_crm_pack_bundle_non_root_permissions_and_registry(tmp_path: Path) -> None:
    snap_path = _seed_snapshot(tmp_path / "snapshot.json")
    pack = CrmPack()
    bundle = pack.prepare_bundle(snap_path, case={}, dataset={})
    assert bundle.mcp_servers[0].name == "crm"
    assert bundle.mcp_servers[0].transport == "stdio"
    assert bundle.collector_args == ("--db", DB_CONTAINER_PATH, "--audit-log", AUDIT_LOG_CONTAINER_PATH)
    assert "chown -R root:root /opt/ops-evals/mcp/crm" in bundle.dockerfile_snippet
    assert "chmod -R a+rX,a-w /opt/ops-evals/mcp/crm" in bundle.dockerfile_snippet
    assert "chown -R opsagent:opsagent /var/lib/ops-evals-crm /var/log/ops-evals-mcp" in bundle.dockerfile_snippet
    assert set(bundle.extra_files) == {
        "environment/mcp/crm/mcp_stdio.py",
        "environment/mcp/crm/store.py",
        "environment/mcp/crm/server.py",
        "environment/mcp/crm/snapshot.json",
    }
    extracted = pack.extract_artifacts(
        {"after_state": {"schema_version": 1}, "mcp_audit_log": [{"tool": "get_record"}]}
    )
    assert extracted["interface"] == "crm"
    assert extracted["after_state"] == {"schema_version": 1}

    reg = discover_interfaces()
    assert "crm" in reg.names()
    assert isinstance(reg.get("crm"), CrmPack)


def test_crm_staged_container_boot_isolated_and_collector_standalone(tmp_path: Path) -> None:
    snap_path = _seed_snapshot(tmp_path / "snapshot.json")
    bundle = CrmPack().prepare_bundle(snap_path, case={}, dataset={})

    stage_root = tmp_path / "container-stage"
    for rel, content in bundle.extra_files.items():
        dst = stage_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            dst.write_bytes(content)
        else:
            dst.write_text(content, encoding="utf-8")

    mcp_dir = stage_root / "environment" / "mcp" / "crm"
    db_path = tmp_path / "isolated.sqlite3"
    audit_log = tmp_path / "isolated.jsonl"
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
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "get_record", "arguments": {"object_slug": "companies", "record_id": "comp_acme"}},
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
    assert replies[3]["result"]["isError"] is False

    # Standalone suites/crm/collector.py must also boot under python -I without ops_evals on sys.path.
    collector_src = Path(__file__).resolve().parents[2] / "src" / "ops_evals" / "suites" / "crm" / "collector.py"
    staged_collector = tmp_path / "collector.py"
    staged_collector.write_text(collector_src.read_text(encoding="utf-8"), encoding="utf-8")
    report_file = tmp_path / "crm_report.json"
    report_file.write_text('{"actions": []}\n', encoding="utf-8")
    verifier_dir = tmp_path / "verifier"
    col_res = subprocess.run(
        [
            sys.executable,
            "-I",
            str(staged_collector),
            "--output-file",
            str(report_file),
            "--verifier-dir",
            str(verifier_dir),
            "--db",
            str(db_path),
            "--audit-log",
            str(audit_log),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert col_res.returncode == 0, col_res.stderr
    artifacts = json.loads((verifier_dir / "trial-artifacts.json").read_text(encoding="utf-8"))
    assert artifacts["valid_json"] is True
    assert artifacts["after_state"]["schema_version"] == 1
    assert len(artifacts["mcp_audit_log"]) == 1


def test_crm_filter_semantics_write_validation_and_strict_mcp_bounds(tmp_path: Path) -> None:
    snap_path = _seed_snapshot(tmp_path / "snapshot.json")
    db_path = tmp_path / "state.sqlite3"
    audit_log = tmp_path / "crm.jsonl"
    init_db(snap_path, db_path)

    responses = _call_stdio(
        db_path,
        audit_log,
        [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            # Bare filter uses exact normalized matching (not substring): "Acme" != "Acme Logistics Corp".
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_records",
                    "arguments": {"object_slug": "companies", "filter": {"name": "Acme"}},
                },
            },
            # $contains performs substring search.
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "query_records",
                    "arguments": {"object_slug": "companies", "filter": {"name": {"$contains": "Acme"}}},
                },
            },
            # $eq with empty string must NOT match populated records.
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "query_records",
                    "arguments": {"object_slug": "companies", "filter": {"name": {"$eq": ""}}},
                },
            },
            # Alias normalization on write ("domain" -> "domains" list).
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "create_record",
                    "arguments": {"object_slug": "companies", "values": {"name": "Helios", "domain": "helios.io"}},
                },
            },
            # Missing required attribute on create_record rejected.
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "create_record",
                    "arguments": {"object_slug": "companies", "values": {"domains": ["x.io"]}},
                },
            },
            # Broken record_reference target rejected.
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {
                    "name": "create_record",
                    "arguments": {
                        "object_slug": "contacts",
                        "values": {"name": "Ghost", "company_id": "comp_missing"},
                    },
                },
            },
            # Non-object filter and invalid limit rejected.
            {
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {"name": "query_records", "arguments": {"object_slug": "companies", "filter": "bad"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {"name": "search_records", "arguments": {"query": "acme", "limit": 0}},
            },
            # Falsy non-object params and arguments rejected with -32602.
            {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": []},
            {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "list_pipelines", "arguments": []}},
        ],
    )
    by_id = {r["id"]: r for r in responses}
    assert json.loads(by_id[2]["result"]["content"][0]["text"])["records"] == []
    assert [r["record_id"] for r in json.loads(by_id[3]["result"]["content"][0]["text"])["records"]] == ["comp_acme"]
    assert json.loads(by_id[4]["result"]["content"][0]["text"])["records"] == []
    created = json.loads(by_id[5]["result"]["content"][0]["text"])
    assert created["values"]["domains"] == ["helios.io"]
    assert by_id[6]["result"]["isError"] is True
    assert "missing required attribute 'name'" in by_id[6]["result"]["content"][0]["text"]
    assert by_id[7]["result"]["isError"] is True
    assert "references missing companies/comp_missing" in by_id[7]["result"]["content"][0]["text"]
    assert by_id[8]["result"]["isError"] is True
    assert "filter must be a JSON object" in by_id[8]["result"]["content"][0]["text"]
    assert by_id[9]["result"]["isError"] is True
    assert "limit must be an integer" in by_id[9]["result"]["content"][0]["text"]
    assert by_id[10]["error"]["code"] == -32602
    assert by_id[11]["error"]["code"] == -32602

    # normalize_crm_export rejects AUTH_HEADER, duplicate note_id, duplicate entry_id, missing pipeline parent.
    with pytest.raises(ValueError, match="secret-bearing"):
        normalize_crm_export({"records": {"companies": []}, "auth_header": "Bearer x"})
    with pytest.raises(ValueError, match="duplicate note_id"):
        normalize_crm_export(
            {
                "records": {"companies": [{"record_id": "c1", "values": {"name": "A"}}]},
                "notes": [
                    {"note_id": "n1", "parent_object": "companies", "parent_record_id": "c1"},
                    {"note_id": "n1", "parent_object": "companies", "parent_record_id": "c1"},
                ],
            }
        )
    with pytest.raises(ValueError, match="references missing record"):
        normalize_crm_export(
            {
                "records": {"companies": [{"record_id": "c1", "values": {"name": "A"}}]},
                "pipelines": {
                    "p1": {
                        "parent_object": "companies",
                        "entries": [{"entry_id": "e1", "parent_record_id": "c_missing"}],
                    }
                },
            }
        )
