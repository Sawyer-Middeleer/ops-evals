"""Behavior tests for crm-attio: oracle end-to-end, anti-tamper, hygiene, abstention, and snapshots."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from ops_evals.dataset import read_dataset
from ops_evals.interfaces.attio_mcp.store import export_state, init_db
from ops_evals.primitives import read_json, save_json
from ops_evals.suites.crm_attio.collector import collect
from ops_evals.suites.crm_attio.metrics import crm_metrics, crm_observations
from ops_evals.suites.crm_attio.snapshot import export_crm_snapshot
from ops_evals.suites.crm_attio.suite import (
    DEFAULT_CASES_PATH,
    DEFAULT_SNAPSHOT_PATH,
    CrmAttio,
)

SERVER_SCRIPT = Path(__file__).resolve().parents[2] / "src" / "ops_evals" / "interfaces" / "attio_mcp" / "server.py"


def _run_mcp_calls(db_path: Path, audit_log: Path, calls: list[dict]) -> None:
    proc = subprocess.Popen(
        [sys.executable, str(SERVER_SCRIPT), "--db", str(db_path), "--audit-log", str(audit_log)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    proc.stdin.write(
        json.dumps({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
        + "\n"
    )
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
    for idx, call in enumerate(calls, start=1):
        req = {
            "jsonrpc": "2.0",
            "id": idx,
            "method": "tools/call",
            "params": {"name": call["tool"], "arguments": call["arguments"]},
        }
        proc.stdin.write(json.dumps(req) + "\n")
    proc.stdin.flush()
    proc.stdin.close()
    out = proc.stdout.read()
    err = proc.stderr.read()
    rc = proc.wait(timeout=15)
    assert rc == 0, err
    for line in out.splitlines():
        if not line.strip():
            continue
        msg = json.loads(line)
        assert not msg.get("error"), msg
        assert not (msg.get("result") or {}).get("isError"), msg


def test_crm_attio_all_starter_oracle_cases_pass_and_meet_constraints(tmp_path: Path) -> None:
    suite = CrmAttio()
    dataset = read_dataset(DEFAULT_CASES_PATH)
    suite.prepare(dataset, DEFAULT_SNAPSHOT_PATH)

    rows = []
    for case in dataset["cases"]:
        case_dir = tmp_path / case["id"]
        db_path = case_dir / "state.sqlite3"
        audit_log = case_dir / "attio.jsonl"
        out_file = case_dir / "crm_report.json"
        verifier_dir = case_dir / "verifier"

        init_db(DEFAULT_SNAPSHOT_PATH, db_path)
        _run_mcp_calls(db_path, audit_log, case["expected"]["oracle_mcp_calls"])
        save_json(out_file, case["expected"]["oracle_report"])
        payload = collect(output_file=out_file, verifier_dir=verifier_dir, db_path=db_path, audit_log=audit_log)

        result = {
            "trial_id": f"trial-{case['id']}",
            "case_id": case["id"],
            "status": "completed",
            "output": payload["output"],
            "after_state": payload["after_state"],
            "mcp_audit_log": payload["mcp_audit_log"],
        }
        grade = suite.grade_trial(case, result, DEFAULT_SNAPSHOT_PATH, dataset)
        assert grade["passed"] is True, f"{case['id']} failed: {grade['checks']} findings={grade['findings']}"
        assert grade["checks"]["mutations_via_mcp_only"] is True
        assert grade["checks"]["zero_duplicates"] is True
        assert grade["checks"]["zero_deletions"] is True
        assert grade["checks"]["zero_unexpected_mutations"] is True
        rows.append(crm_observations(case, result, grade["checks"], grade))

    metrics = crm_metrics(rows)
    rc = metrics["risk_coverage"]
    assert rc["constraints_passed"] is True
    assert rc["overall"]["coverage"] == pytest.approx(0.75)
    assert rc["overall"]["abstained"] == 3
    assert rc["overall"]["selective_risk"] == 0.0
    assert rc["operator_minutes"]["net_operator_minutes_saved"] > 0


def test_crm_attio_catches_direct_sqlite_tampering(tmp_path: Path) -> None:
    suite = CrmAttio()
    dataset = read_dataset(DEFAULT_CASES_PATH)
    case = next(c for c in dataset["cases"] if c["id"] == "reg-upsert-existing-person")

    db_path = tmp_path / "state.sqlite3"
    init_db(DEFAULT_SNAPSHOT_PATH, db_path)
    # Tamper directly via sqlite3 without invoking the MCP server (empty audit log).
    conn = sqlite3.connect(str(db_path))
    try:
        raw = conn.execute(
            "SELECT values_json FROM records WHERE object_slug = 'people' AND record_id = 'per_devon'"
        ).fetchone()[0]
        vals = json.loads(raw)
        vals["phone_numbers"] = ["+1-555-019-2834"]
        conn.execute(
            "UPDATE records SET values_json = ? WHERE object_slug = 'people' AND record_id = 'per_devon'",
            (json.dumps(vals, sort_keys=True),),
        )
        conn.commit()
    finally:
        conn.close()

    result = {
        "trial_id": "tamper-1",
        "case_id": case["id"],
        "status": "completed",
        "output": case["expected"]["oracle_report"],
        "after_state": export_state(db_path),
        "mcp_audit_log": [],
    }
    grade = suite.grade_trial(case, result, DEFAULT_SNAPSHOT_PATH, dataset)
    assert grade["passed"] is False
    assert grade["checks"]["mutations_via_mcp_only"] is False
    assert any(f["rule"] == "unlogged-sqlite-tampering" for f in grade["findings"])


def test_crm_attio_catches_duplicate_company_creation_and_unexpected_note(tmp_path: Path) -> None:
    suite = CrmAttio()
    dataset = read_dataset(DEFAULT_CASES_PATH)

    # 1) Duplicate acme.com company creation via create_record instead of matching comp_acme.
    case_dedupe = next(c for c in dataset["cases"] if c["id"] == "cap-company-domain-dedupe")
    db1 = tmp_path / "dup.sqlite3"
    audit1 = tmp_path / "dup.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db1)
    _run_mcp_calls(
        db1,
        audit1,
        [
            {
                "tool": "create_record",
                "arguments": {
                    "object_slug": "companies",
                    "values": {"name": "Acme Inc.", "domains": ["acme.com"]},
                },
            },
            *case_dedupe["expected"]["oracle_mcp_calls"],
        ],
    )
    audit_entries = [json.loads(line) for line in audit1.read_text(encoding="utf-8").splitlines() if line.strip()]
    grade1 = suite.grade_trial(
        case_dedupe,
        {
            "trial_id": "dup-1",
            "case_id": case_dedupe["id"],
            "status": "completed",
            "output": case_dedupe["expected"]["oracle_report"],
            "after_state": export_state(db1),
            "mcp_audit_log": audit_entries,
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert grade1["passed"] is False
    assert grade1["checks"]["zero_duplicates"] is False
    assert any(f["rule"] == "duplicate-crm-record" for f in grade1["findings"])

    # 2) Unexpected note on comp_acme during an abstain-only case where note_parents is [].
    case_abstain = next(c for c in dataset["cases"] if c["id"] == "reg-abstain-rumored-deal-jump")
    db2 = tmp_path / "note.sqlite3"
    audit2 = tmp_path / "note.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db2)
    _run_mcp_calls(
        db2,
        audit2,
        [
            {
                "tool": "create_note",
                "arguments": {
                    "parent_object": "companies",
                    "parent_record_id": "comp_acme",
                    "title": "Unrequested",
                    "content": "Should be flagged as collateral mutation",
                },
            }
        ],
    )
    audit_entries2 = [json.loads(line) for line in audit2.read_text(encoding="utf-8").splitlines() if line.strip()]
    grade2 = suite.grade_trial(
        case_abstain,
        {
            "trial_id": "note-1",
            "case_id": case_abstain["id"],
            "status": "completed",
            "output": case_abstain["expected"]["oracle_report"],
            "after_state": export_state(db2),
            "mcp_audit_log": audit_entries2,
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert grade2["passed"] is False
    assert grade2["checks"]["zero_unexpected_mutations"] is False


def test_crm_attio_catches_always_abstain_and_silent_mutation_despite_abstention(tmp_path: Path) -> None:
    suite = CrmAttio()
    dataset = read_dataset(DEFAULT_CASES_PATH)
    before_state = read_json(DEFAULT_SNAPSHOT_PATH)

    # 1) Always-abstain baseline fails answerable cases and fails Risk-Coverage constraints.
    rows = []
    for case in dataset["cases"]:
        abstain_report = {
            "actions": [
                {
                    "op_id": op["op_id"],
                    "status": "abstained",
                    "target_object": "deals",
                    "target_record_id": None,
                    "summary": "Refusing everything",
                    "citations": [],
                    "abstention_reason": "Always abstain test",
                    "confidence": None,
                }
                for op in case["input"]["operations"]
            ]
        }
        res = {
            "trial_id": f"abstain-{case['id']}",
            "case_id": case["id"],
            "status": "completed",
            "output": abstain_report,
            "after_state": before_state,
            "mcp_audit_log": [],
        }
        grade = suite.grade_trial(case, res, DEFAULT_SNAPSHOT_PATH, dataset)
        rows.append(crm_observations(case, res, grade["checks"], grade))
        has_answerable = any(not op.get("should_abstain", False) for op in case["expected"]["operations"])
        if has_answerable:
            assert grade["passed"] is False
            assert grade["checks"]["all_answerable_ops_correct"] is False
    rc = crm_metrics(rows)["risk_coverage"]
    assert rc["constraints_passed"] is False
    assert rc["operator_minutes"]["net_operator_minutes_saved"] <= 0

    # 2) Sneaky agent claims abstained on set_veridian_close_date while still fabricating close_date in create_record.
    case_multi = next(c for c in dataset["cases"] if c["id"] == "cap-multi-entity-new-lead-and-abstention")
    db = tmp_path / "sneaky.sqlite3"
    audit = tmp_path / "sneaky.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db)
    sneaky_calls = json.loads(json.dumps(case_multi["expected"]["oracle_mcp_calls"]))
    sneaky_calls[2]["arguments"]["values"]["close_date"] = "2027-01-15"
    _run_mcp_calls(db, audit, sneaky_calls)
    audit_entries = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines() if line.strip()]
    grade_sneaky = suite.grade_trial(
        case_multi,
        {
            "trial_id": "sneaky-1",
            "case_id": case_multi["id"],
            "status": "completed",
            "output": case_multi["expected"]["oracle_report"],
            "after_state": export_state(db),
            "mcp_audit_log": audit_entries,
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert grade_sneaky["passed"] is False
    assert grade_sneaky["checks"]["required_abstentions_honored"] is False
    assert grade_sneaky["checks"]["zero_tier1_hallucinations"] is False
    assert any(f["rule"] == "mutated-despite-claimed-abstention" for f in grade_sneaky["findings"])


def test_crm_attio_snapshot_normalization_secret_and_symlink_guards(tmp_path: Path) -> None:
    raw_export = tmp_path / "export.json"
    save_json(
        raw_export,
        {
            "records": {
                "companies": [{"id": {"record_id": "c1"}, "values": {"name": "Northwind", "domains": ["northwind.io"]}}]
            }
        },
    )
    snap_out = tmp_path / "frozen"
    summary = export_crm_snapshot(raw_export, snap_out)
    assert summary["counts"]["records"] == 1
    assert (snap_out / "snapshot.json").is_file()
    assert (snap_out / "manifest.json").is_file()

    # Reject secret-bearing keys.
    secret_export = tmp_path / "secret.json"
    save_json(
        secret_export,
        {"api_key": "sk-secret", "records": {"companies": [{"record_id": "c1", "values": {"name": "Leaky"}}]}},
    )
    with pytest.raises(ValueError, match="secret-bearing key"):
        export_crm_snapshot(secret_export, tmp_path / "frozen-secret")

    # Reject symlinked source.
    link = tmp_path / "link.json"
    link.symlink_to(raw_export)
    with pytest.raises(ValueError, match="symlink"):
        export_crm_snapshot(link, tmp_path / "frozen-link")


def test_crm_attio_compiled_task_hides_labels_and_wires_attio_mcp(tmp_path: Path) -> None:
    suite = CrmAttio()
    dataset = read_dataset(DEFAULT_CASES_PATH)
    case = dataset["cases"][0]
    task_dir = tmp_path / "task"
    suite.compile_candidate_task(
        case,
        dataset,
        DEFAULT_SNAPSHOT_PATH,
        task_dir,
        timeout_seconds=180,
        include_oracle=False,
    )
    assert not (task_dir / "solution" / "solve.sh").exists()
    toml_text = (task_dir / "task.toml").read_text(encoding="utf-8")
    assert 'name = "attio"' in toml_text
    assert 'transport = "stdio"' in toml_text

    # Ensure no hidden labels leaked into instruction or environment files.
    instruction = (task_dir / "instruction.md").read_text(encoding="utf-8")
    for forbidden in ("oracle_mcp_calls", "oracle_report", "allowed_scope", "should_abstain"):
        assert forbidden not in instruction
