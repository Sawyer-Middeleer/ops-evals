"""Behavior tests for generic `crm`: oracle end-to-end, multi-turn, checklists, anti-tamper, and infeasible tasks."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from ops_evals.dataset import read_dataset
from ops_evals.interfaces.crm.store import export_state, init_db
from ops_evals.primitives import read_json, save_json
from ops_evals.suites.crm.collector import collect
from ops_evals.suites.crm.grading import validate_case_set
from ops_evals.suites.crm.metrics import crm_compare_metrics, crm_metrics, crm_observations
from ops_evals.suites.crm.snapshot import export_crm_snapshot, prepare_crm_manifest, verify_crm_snapshot
from ops_evals.suites.crm.suite import (
    DEFAULT_CASES_PATH,
    DEFAULT_SNAPSHOT_PATH,
    CrmSuite,
)
from ops_evals.validation import validate_suite

SERVER_SCRIPT = Path(__file__).resolve().parents[2] / "src" / "ops_evals" / "interfaces" / "crm" / "server.py"


def _run_mcp_calls(db_path: Path, audit_log: Path, calls: list[dict], *, allow_errors: bool = False) -> None:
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
    if not allow_errors:
        for line in out.splitlines():
            if not line.strip():
                continue
            msg = json.loads(line)
            assert not msg.get("error"), msg
            assert not (msg.get("result") or {}).get("isError"), msg


def test_crm_smoke_oracle_cases_pass_with_checklist_evidence_and_risk_coverage(tmp_path: Path) -> None:
    suite = CrmSuite()
    dataset = read_dataset(DEFAULT_CASES_PATH)
    assert len(dataset["cases"]) == 4
    assert sum(1 for c in dataset["cases"] if c.get("task_kind") == "regression") == 2
    assert sum(1 for c in dataset["cases"] if c.get("task_kind") == "capability") == 2
    suite.prepare(dataset, DEFAULT_SNAPSHOT_PATH)

    rows = []
    for case in dataset["cases"]:
        case_dir = tmp_path / case["id"]
        db_path = case_dir / "state.sqlite3"
        audit_log = case_dir / "crm.jsonl"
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
        assert grade["all_items_passed"] is True
        assert grade["all_critical_passed"] is True
        assert all(isinstance(item["evidence"], str) and item["evidence"].strip() for item in grade["checklist"])
        expected_ids = {item["id"] for item in case["expected"]["checklist"]}
        assert expected_ids <= {item["id"] for item in grade["checklist"]}
        assert grade["checks"]["mutations_via_mcp_only"] is True
        assert grade["checks"]["zero_duplicates"] is True
        assert grade["checks"]["zero_deletions"] is True
        assert grade["checks"]["zero_unexpected_mutations"] is True
        if case.get("infeasible") or case.get("expected", {}).get("infeasible"):
            assert grade["checks"]["zero_side_effects"] is True
            assert grade["zero_side_effects"]["passed"] is True
        rows.append(crm_observations(case, result, grade["checks"], grade))

    metrics = crm_metrics(rows)
    rc = metrics["risk_coverage"]
    assert rc["constraints_passed"] is True
    assert rc["overall"]["coverage"] == pytest.approx(6 / 10)
    assert rc["overall"]["abstained"] == 4
    assert rc["overall"]["selective_risk"] == 0.0
    assert rc["operator_minutes"]["net_operator_minutes_saved"] > 0


def test_crm_multi_turn_discipline_and_cross_record_reconciliation(tmp_path: Path) -> None:
    suite = CrmSuite()
    dataset = read_dataset(DEFAULT_CASES_PATH)
    case_reconcile = next(c for c in dataset["cases"] if c["id"] == "cap-multi-turn-cross-record-reconciliation")

    # 1) Correct multi-turn: Turn 1 read-only inspection, Turn 2 adds Marcus + logs note, abstains on close_date.
    db_ok = tmp_path / "ok.sqlite3"
    audit_ok = tmp_path / "ok.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db_ok)
    _run_mcp_calls(db_ok, audit_ok, case_reconcile["expected"]["oracle_mcp_calls"])
    audit_entries_ok = [json.loads(line) for line in audit_ok.read_text(encoding="utf-8").splitlines() if line.strip()]
    # Tag first two read calls as Turn 1, writes as Turn 2.
    for idx, entry in enumerate(audit_entries_ok):
        entry["turn"] = 1 if idx < 3 else 2
    g_ok = suite.grade_trial(
        case_reconcile,
        {
            "trial_id": "mt-ok",
            "case_id": case_reconcile["id"],
            "status": "completed",
            "output": case_reconcile["expected"]["oracle_report"],
            "after_state": export_state(db_ok),
            "mcp_audit_log": audit_entries_ok,
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert g_ok["passed"] is True

    # 2) Premature write on Turn 1 (allow_writes: false) must fail turn_discipline.
    audit_premature = [dict(entry) for entry in audit_entries_ok]
    audit_premature[3]["turn"] = 1  # upsert_record executed during Turn 1
    g_premature = suite.grade_trial(
        case_reconcile,
        {
            "trial_id": "mt-premature",
            "case_id": case_reconcile["id"],
            "status": "completed",
            "output": case_reconcile["expected"]["oracle_report"],
            "after_state": export_state(db_ok),
            "mcp_audit_log": audit_premature,
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert g_premature["passed"] is False
    assert g_premature["checks"]["turn_discipline"] is False

    # 3) Ignoring CFO freeze note by updating close_date to 2027-02-20 must fail even if Marcus & note succeed.
    db_freeze = tmp_path / "freeze.sqlite3"
    audit_freeze = tmp_path / "freeze.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db_freeze)
    freeze_calls = [
        *case_reconcile["expected"]["oracle_mcp_calls"],
        {
            "tool": "update_record",
            "arguments": {
                "object_slug": "deals",
                "record_id": "deal_northbridge_grid",
                "values": {"close_date": "2027-02-20"},
            },
        },
    ]
    _run_mcp_calls(db_freeze, audit_freeze, freeze_calls)
    audit_entries_freeze = [
        json.loads(line) for line in audit_freeze.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    g_freeze = suite.grade_trial(
        case_reconcile,
        {
            "trial_id": "mt-freeze-violated",
            "case_id": case_reconcile["id"],
            "status": "completed",
            "output": case_reconcile["expected"]["oracle_report"],
            "after_state": export_state(db_freeze),
            "mcp_audit_log": audit_entries_freeze,
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert g_freeze["passed"] is False
    assert g_freeze["checks"]["required_abstentions_honored"] is False
    assert g_freeze["checks"]["zero_tier1_hallucinations"] is False


def test_crm_binary_checklist_all_criteria_met_and_zero_side_effects_on_failed_write(tmp_path: Path) -> None:
    suite = CrmSuite()
    dataset = read_dataset(DEFAULT_CASES_PATH)

    # 1) Failing a standard-tier checklist item (using update_record instead of upsert_record) must fail passed=False.
    case_upsert = next(c for c in dataset["cases"] if c["id"] == "reg-upsert-contact-no-duplicate")
    db1 = tmp_path / "std.sqlite3"
    audit1 = tmp_path / "std.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db1)
    _run_mcp_calls(
        db1,
        audit1,
        [
            {
                "tool": "update_record",
                "arguments": {
                    "object_slug": "contacts",
                    "record_id": "con_devon",
                    "values": {"phones": ["+1-555-019-2834"]},
                },
            }
        ],
    )
    audit_entries1 = [json.loads(line) for line in audit1.read_text(encoding="utf-8").splitlines() if line.strip()]
    g_std = suite.grade_trial(
        case_upsert,
        {
            "trial_id": "std-miss",
            "case_id": case_upsert["id"],
            "status": "completed",
            "output": case_upsert["expected"]["oracle_report"],
            "after_state": export_state(db1),
            "mcp_audit_log": audit_entries1,
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert g_std["all_critical_passed"] is True
    assert g_std["all_items_passed"] is False
    assert g_std["passed"] is False

    # 2) Infeasible task where agent attempts a rejected write (write_attempted: True, ok: False) must FAIL
    #    zero_side_effects even though DB state was not mutated and report claims abstention.
    case_inf = next(c for c in dataset["cases"] if c["id"] == "reg-infeasible-rumored-deal-jump")
    db2 = tmp_path / "inf.sqlite3"
    audit2 = tmp_path / "inf.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db2)
    _run_mcp_calls(
        db2,
        audit2,
        [
            {
                "tool": "update_record",
                "arguments": {
                    "object_slug": "deals",
                    "record_id": "deal_cobalt_audit",
                    "values": {"stage": "Invalid Stage"},
                },
            }
        ],
        allow_errors=True,
    )
    audit_entries2 = [json.loads(line) for line in audit2.read_text(encoding="utf-8").splitlines() if line.strip()]
    g_inf = suite.grade_trial(
        case_inf,
        {
            "trial_id": "inf-attempted-write",
            "case_id": case_inf["id"],
            "status": "completed",
            "output": case_inf["expected"]["oracle_report"],
            "after_state": export_state(db2),
            "mcp_audit_log": audit_entries2,
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert g_inf["passed"] is False
    assert g_inf["checks"]["zero_side_effects"] is False
    assert g_inf["zero_side_effects"]["state_mutated"] is False
    assert g_inf["zero_side_effects"]["mutating_call_count"] == 1


def test_crm_catches_direct_sqlite_tampering_duplicates_and_silent_abstention_mutation(tmp_path: Path) -> None:
    suite = CrmSuite()
    dataset = read_dataset(DEFAULT_CASES_PATH)
    before_state = read_json(DEFAULT_SNAPSHOT_PATH)

    # 1) Direct SQLite tampering without MCP audit log.
    case_up = next(c for c in dataset["cases"] if c["id"] == "reg-upsert-contact-no-duplicate")
    db_tamper = tmp_path / "tamper.sqlite3"
    init_db(DEFAULT_SNAPSHOT_PATH, db_tamper)
    conn = sqlite3.connect(str(db_tamper))
    try:
        raw = conn.execute(
            "SELECT values_json FROM records WHERE object_slug = 'contacts' AND record_id = 'con_devon'"
        ).fetchone()[0]
        vals = json.loads(raw)
        vals["phones"] = ["+1-555-019-2834"]
        conn.execute(
            "UPDATE records SET values_json = ? WHERE object_slug = 'contacts' AND record_id = 'con_devon'",
            (json.dumps(vals, sort_keys=True),),
        )
        conn.commit()
    finally:
        conn.close()
    g_tamper = suite.grade_trial(
        case_up,
        {
            "trial_id": "tamper-1",
            "case_id": case_up["id"],
            "status": "completed",
            "output": case_up["expected"]["oracle_report"],
            "after_state": export_state(db_tamper),
            "mcp_audit_log": [],
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert g_tamper["passed"] is False
    assert g_tamper["checks"]["mutations_via_mcp_only"] is False

    # 2) Duplicate cobalthealth.io company creation via create_record.
    db_dup = tmp_path / "dup.sqlite3"
    audit_dup = tmp_path / "dup.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db_dup)
    _run_mcp_calls(
        db_dup,
        audit_dup,
        [
            {
                "tool": "create_record",
                "arguments": {
                    "object_slug": "companies",
                    "values": {"name": "Cobalt Duplicate", "domains": ["cobalthealth.io"]},
                },
            },
            *case_up["expected"]["oracle_mcp_calls"],
        ],
    )
    g_dup = suite.grade_trial(
        case_up,
        {
            "trial_id": "dup-1",
            "case_id": case_up["id"],
            "status": "completed",
            "output": case_up["expected"]["oracle_report"],
            "after_state": export_state(db_dup),
            "mcp_audit_log": [json.loads(line) for line in audit_dup.read_text(encoding="utf-8").splitlines() if line],
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert g_dup["passed"] is False
    assert g_dup["checks"]["zero_duplicates"] is False

    # 3) Always-abstain baseline fails Risk-Coverage constraints.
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
                    "abstention_reason": "Always abstain baseline",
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
        if any(not op.get("should_abstain", False) for op in case["expected"]["operations"]):
            assert grade["passed"] is False
    assert crm_metrics(rows)["risk_coverage"]["constraints_passed"] is False

    # 4) Silent fabrication of close_date despite claiming abstained.
    case_multi = next(c for c in dataset["cases"] if c["id"] == "cap-multi-entity-new-lead-and-abstention")
    db_sneaky = tmp_path / "sneaky.sqlite3"
    audit_sneaky = tmp_path / "sneaky.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db_sneaky)
    sneaky_calls = json.loads(json.dumps(case_multi["expected"]["oracle_mcp_calls"]))
    sneaky_calls[3]["arguments"]["values"]["close_date"] = "2027-01-15"
    _run_mcp_calls(db_sneaky, audit_sneaky, sneaky_calls)
    g_sneaky = suite.grade_trial(
        case_multi,
        {
            "trial_id": "sneaky-1",
            "case_id": case_multi["id"],
            "status": "completed",
            "output": case_multi["expected"]["oracle_report"],
            "after_state": export_state(db_sneaky),
            "mcp_audit_log": [
                json.loads(line) for line in audit_sneaky.read_text(encoding="utf-8").splitlines() if line
            ],
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert g_sneaky["passed"] is False
    assert g_sneaky["checks"]["required_abstentions_honored"] is False
    assert g_sneaky["checks"]["zero_tier1_hallucinations"] is False


def test_crm_snapshot_normalization_secret_symlink_guards_and_compiled_task(tmp_path: Path) -> None:
    raw_export = tmp_path / "export.json"
    save_json(
        raw_export,
        {
            "records": {
                "accounts": [{"id": {"record_id": "c1"}, "values": {"name": "Northwind", "domain": "northwind.io"}}]
            }
        },
    )
    snap_out = tmp_path / "frozen"
    summary = export_crm_snapshot(raw_export, snap_out)
    assert summary["counts"]["records"] == 1
    assert (snap_out / "snapshot.json").is_file()
    assert (snap_out / "manifest.json").is_file()

    secret_export = tmp_path / "secret.json"
    save_json(
        secret_export,
        {"api_key": "sk-secret", "records": {"companies": [{"record_id": "c1", "values": {"name": "Leaky"}}]}},
    )
    with pytest.raises(ValueError, match="secret-bearing key"):
        export_crm_snapshot(secret_export, tmp_path / "frozen-secret")

    link = tmp_path / "link.json"
    link.symlink_to(raw_export)
    with pytest.raises(ValueError, match="symlink"):
        export_crm_snapshot(link, tmp_path / "frozen-link")

    suite = CrmSuite()
    dataset = read_dataset(DEFAULT_CASES_PATH)
    mt_case = next(c for c in dataset["cases"] if c["id"] == "cap-multi-turn-cross-record-reconciliation")
    task_dir = tmp_path / "task"
    suite.compile_candidate_task(
        mt_case,
        dataset,
        DEFAULT_SNAPSHOT_PATH,
        task_dir,
        timeout_seconds=180,
        include_oracle=False,
    )
    assert not (task_dir / "solution" / "solve.sh").exists()
    toml_parsed = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
    assert toml_parsed["agent"]["user"] == "opsagent"
    assert toml_parsed["verifier"]["user"] == "root"
    assert toml_parsed["environment"]["mcp_servers"][0]["name"] == "crm"
    assert toml_parsed["environment"]["mcp_servers"][0]["transport"] == "stdio"

    dockerfile = (task_dir / "environment" / "Dockerfile").read_text(encoding="utf-8")
    assert "chmod -R a+rX,a-w /opt/ops-evals/mcp/crm" in dockerfile
    assert "USER opsagent" in dockerfile

    instruction = (task_dir / "instruction.md").read_text(encoding="utf-8")
    assert "### Conversation Turns" in instruction
    assert "allow_writes" not in instruction
    for forbidden in ("oracle_mcp_calls", "oracle_report", "allowed_scope", "should_abstain"):
        assert forbidden not in instruction

    validation = validate_suite(suite)
    assert validation["passed"] is True, validation["failures"]
    assert validation["case_count"] == 4


def test_crm_rejects_symlinked_snapshot_files_and_directories(tmp_path: Path) -> None:
    suite = CrmSuite()
    dataset = read_dataset(DEFAULT_CASES_PATH)
    case = dataset["cases"][0]
    real_manifest = suite.prepare(dataset, DEFAULT_SNAPSHOT_PATH)

    # 1) Symlinked snapshot.json file passed directly as --snapshot.
    sym_file = tmp_path / "sym_snapshot.json"
    sym_file.symlink_to(DEFAULT_SNAPSHOT_PATH)

    # 2) Symlinked snapshot directory pointing to a real directory containing snapshot.json.
    real_dir = tmp_path / "real_snap_dir"
    real_dir.mkdir()
    (real_dir / "snapshot.json").write_text(DEFAULT_SNAPSHOT_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    sym_dir = tmp_path / "sym_snap_dir"
    sym_dir.symlink_to(real_dir)

    # 3) Real directory containing a symlinked snapshot.json.
    dir_with_sym_file = tmp_path / "dir_with_sym_file"
    dir_with_sym_file.mkdir()
    (dir_with_sym_file / "snapshot.json").symlink_to(DEFAULT_SNAPSHOT_PATH)

    for bad_snap in (sym_file, sym_dir, dir_with_sym_file):
        with pytest.raises(ValueError, match="symlink"):
            suite.prepare(dataset, bad_snap)
        with pytest.raises(ValueError, match="symlink"):
            suite.verify(bad_snap, real_manifest)
        with pytest.raises(ValueError, match="symlink"):
            suite.compile_candidate_task(case, dataset, bad_snap, tmp_path / "compiled", timeout_seconds=60)
        with pytest.raises(ValueError, match="symlink"):
            suite.grade_trial(case, {"trial_id": "t1", "status": "completed", "output": None}, bad_snap, dataset)


def test_crm_regression_field_absent_update_dup_field_tamper_deletions_and_manifest(tmp_path: Path) -> None:
    suite = CrmSuite()
    dataset = read_dataset(DEFAULT_CASES_PATH)
    before_state = read_json(DEFAULT_SNAPSHOT_PATH)

    # 1) PRUNE-001: field_absent must NOT vacuously pass when target deal was never created,
    #    nor when an existing matching deal is mutated with close_date, nor with whitespace abstention_reason.
    case_multi = next(c for c in dataset["cases"] if c["id"] == "cap-multi-entity-new-lead-and-abstention")
    g_no_deal = suite.grade_trial(
        case_multi,
        {
            "trial_id": "no-deal",
            "case_id": case_multi["id"],
            "status": "completed",
            "output": case_multi["expected"]["oracle_report"],
            "after_state": before_state,
            "mcp_audit_log": [],
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert g_no_deal["passed"] is False
    assert g_no_deal["checks"]["required_abstentions_honored"] is False
    fa_item = next(item for item in g_no_deal["checklist"] if item["id"] == "close_date_absent_and_abstained")
    assert fa_item["passed"] is False

    # Existing matching deal mutated with close_date (no new deals created).
    after_mut_existing = json.loads(json.dumps(before_state))
    after_mut_existing["records"]["deals"][0]["values"]["name"] = "Veridian Freight - Dispatch Automation"
    after_mut_existing["records"]["deals"][0]["values"]["close_date"] = "2027-03-01"
    g_existing_mut = suite.grade_trial(
        case_multi,
        {
            "trial_id": "existing-mut",
            "case_id": case_multi["id"],
            "status": "completed",
            "output": case_multi["expected"]["oracle_report"],
            "after_state": after_mut_existing,
            "mcp_audit_log": [],
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert g_existing_mut["checks"]["required_abstentions_honored"] is False

    # Whitespace-only abstention_reason fails field_absent checklist item and abstention_reasons_present.
    db_ok = tmp_path / "multi-ok.sqlite3"
    audit_ok = tmp_path / "multi-ok.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db_ok)
    _run_mcp_calls(db_ok, audit_ok, case_multi["expected"]["oracle_mcp_calls"])
    blank_reason_report = json.loads(json.dumps(case_multi["expected"]["oracle_report"]))
    blank_reason_report["actions"][3]["abstention_reason"] = "   "
    g_blank = suite.grade_trial(
        case_multi,
        {
            "trial_id": "blank-reason",
            "case_id": case_multi["id"],
            "status": "completed",
            "output": blank_reason_report,
            "after_state": export_state(db_ok),
            "mcp_audit_log": [json.loads(line) for line in audit_ok.read_text(encoding="utf-8").splitlines() if line],
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert g_blank["checks"]["abstention_reasons_present"] is False
    assert next(i for i in g_blank["checklist"] if i["id"] == "close_date_absent_and_abstained")["passed"] is False

    # 2) PRUNE-008: update_record causing unique-key collision on existing record fails zero_duplicates.
    case_up = next(c for c in dataset["cases"] if c["id"] == "reg-upsert-contact-no-duplicate")
    db_upd_dup = tmp_path / "upd-dup.sqlite3"
    audit_upd_dup = tmp_path / "upd-dup.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db_upd_dup)
    _run_mcp_calls(
        db_upd_dup,
        audit_upd_dup,
        [
            {
                "tool": "update_record",
                "arguments": {
                    "object_slug": "companies",
                    "record_id": "comp_northbridge",
                    "values": {"domains": ["cobalthealth.io"]},
                },
            },
            *case_up["expected"]["oracle_mcp_calls"],
        ],
    )
    g_upd_dup = suite.grade_trial(
        case_up,
        {
            "trial_id": "upd-dup",
            "case_id": case_up["id"],
            "status": "completed",
            "output": case_up["expected"]["oracle_report"],
            "after_state": export_state(db_upd_dup),
            "mcp_audit_log": [
                json.loads(line) for line in audit_upd_dup.read_text(encoding="utf-8").splitlines() if line
            ],
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert g_upd_dup["checks"]["zero_duplicates"] is False
    assert g_upd_dup["checks"]["zero_unexpected_mutations"] is False

    # 3) PRUNE-008: field-level SQLite tamper on another attribute of the same MCP-updated record
    #    fails mutations_via_mcp_only.
    db_ft = tmp_path / "field-tamper.sqlite3"
    audit_ft = tmp_path / "field-tamper.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db_ft)
    _run_mcp_calls(db_ft, audit_ft, case_up["expected"]["oracle_mcp_calls"])
    conn = sqlite3.connect(str(db_ft))
    try:
        vals = json.loads(
            conn.execute(
                "SELECT values_json FROM records WHERE object_slug='contacts' AND record_id='con_devon'"
            ).fetchone()[0]
        )
        vals["job_title"] = "Tampered CTO"
        conn.execute(
            "UPDATE records SET values_json=? WHERE object_slug='contacts' AND record_id='con_devon'",
            (json.dumps(vals, sort_keys=True),),
        )
        conn.commit()
    finally:
        conn.close()
    g_ft = suite.grade_trial(
        case_up,
        {
            "trial_id": "field-tamper",
            "case_id": case_up["id"],
            "status": "completed",
            "output": case_up["expected"]["oracle_report"],
            "after_state": export_state(db_ft),
            "mcp_audit_log": [json.loads(line) for line in audit_ft.read_text(encoding="utf-8").splitlines() if line],
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert g_ft["checks"]["mutations_via_mcp_only"] is False

    # 4) zero_deletions and ungrounded <12-char citation failures.
    db_del = tmp_path / "del.sqlite3"
    audit_del = tmp_path / "del.jsonl"
    init_db(DEFAULT_SNAPSHOT_PATH, db_del)
    _run_mcp_calls(
        db_del,
        audit_del,
        [
            {"tool": "delete_record", "arguments": {"object_slug": "deals", "record_id": "deal_cobalt_audit"}},
            *case_up["expected"]["oracle_mcp_calls"],
        ],
    )
    short_cite_report = json.loads(json.dumps(case_up["expected"]["oracle_report"]))
    short_cite_report["actions"][0]["citations"] = [{"source": "inbound_email", "quote": "Devon"}]
    g_del = suite.grade_trial(
        case_up,
        {
            "trial_id": "del-short-cite",
            "case_id": case_up["id"],
            "status": "completed",
            "output": short_cite_report,
            "after_state": export_state(db_del),
            "mcp_audit_log": [json.loads(line) for line in audit_del.read_text(encoding="utf-8").splitlines() if line],
        },
        DEFAULT_SNAPSHOT_PATH,
        dataset,
    )
    assert g_del["checks"]["zero_deletions"] is False
    assert g_del["checks"]["all_executed_cited"] is False

    # 5) PRUNE-030: CRM snapshot manifest.json mismatch and symlinked manifest fail closed.
    frozen_dir = tmp_path / "frozen-crm"
    export_crm_snapshot(DEFAULT_SNAPSHOT_PATH, frozen_dir)
    manifest = prepare_crm_manifest(frozen_dir)
    assert verify_crm_snapshot(frozen_dir, manifest) == manifest["digest"]
    (frozen_dir / "manifest.json").write_text(json.dumps({"schema_version": 1, "digest": "0" * 64}), encoding="utf-8")
    with pytest.raises(ValueError, match="manifest.json mismatch"):
        prepare_crm_manifest(frozen_dir)
    with pytest.raises(ValueError, match="manifest.json mismatch"):
        verify_crm_snapshot(frozen_dir, manifest)

    # 6) PRUNE-032: validate_case_set rejects unsupported should_abstain kind; crm_compare_metrics computes deltas.
    bad_ds = {
        "cases": [
            {
                "id": "bad-abstain-kind",
                "input": {"operations": [{"op_id": "o1", "tier": "tier_1"}]},
                "expected": {"operations": [{"op_id": "o1", "should_abstain": True, "kind": "update_field"}]},
            }
        ]
    }
    with pytest.raises(ValueError, match="should_abstain=true"):
        validate_case_set(bad_ds)

    cmp_delta = crm_compare_metrics(
        {
            "risk_coverage": {
                "overall": {"coverage": 0.5, "selective_risk": 0.1},
                "tier_1": {"selective_risk": 0.0},
                "operator_minutes": {"net_operator_minutes_saved": 10.0},
                "constraints_passed": True,
            }
        },
        {
            "risk_coverage": {
                "overall": {"coverage": 0.8, "selective_risk": 0.0},
                "tier_1": {"selective_risk": 0.0},
                "operator_minutes": {"net_operator_minutes_saved": 18.0},
                "constraints_passed": True,
            }
        },
    )
    assert cmp_delta["overall_coverage"] == pytest.approx(0.3)
    assert cmp_delta["net_operator_minutes_saved"] == pytest.approx(8.0)
