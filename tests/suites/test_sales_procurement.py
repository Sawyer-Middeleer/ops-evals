"""Tests for `sales-procurement` across `local-files`, `drive`, multi-turn, checklists, and custom snapshots."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from ops_evals import cli
from ops_evals.dataset import read_dataset
from ops_evals.harbor import compile_agent_config
from ops_evals.interfaces.drive.pack import DrivePack
from ops_evals.interfaces.local_files import LocalFilesPack
from ops_evals.suites.sales_procurement.collector import collect
from ops_evals.suites.sales_procurement.grading import grade_deterministic
from ops_evals.suites.sales_procurement.metrics import (
    procurement_compare_metrics,
    procurement_metrics,
    procurement_observations,
)
from ops_evals.suites.sales_procurement.snapshot import (
    export_kb_snapshot,
    kb_corpus_dir,
    prepare_kb_manifest,
    verify_kb_snapshot,
)
from ops_evals.suites.sales_procurement.suite import DEFAULT_CASES_PATH, DEFAULT_KB_DIR, SalesProcurement
from ops_evals.validation import validate_suite


def test_smoke_oracle_submissions_pass_across_interfaces_and_checklist_evidence():
    suite = SalesProcurement()
    dataset = read_dataset(DEFAULT_CASES_PATH)
    assert len(dataset["cases"]) == 4
    assert sum(1 for c in dataset["cases"] if c.get("task_kind") == "regression") == 1
    assert sum(1 for c in dataset["cases"] if c.get("task_kind") == "capability") == 3
    suite.prepare(dataset, DEFAULT_KB_DIR)

    rows = []
    for case in dataset["cases"]:
        res_local = suite.simulate_oracle(case, dataset, DEFAULT_KB_DIR, interface=LocalFilesPack())
        grade = grade_deterministic(case, res_local, DEFAULT_KB_DIR)
        assert grade["passed"] is True, (case["id"], grade["checks"], grade["findings"])
        assert grade["all_items_passed"] is True
        assert all(isinstance(item["evidence"], str) and item["evidence"].strip() for item in grade["checklist"])
        expected_ids = {item["id"] for item in case["expected"]["checklist"]}
        assert expected_ids <= {item["id"] for item in grade["checklist"]}
        rows.append(procurement_observations(case, res_local, grade["checks"], grade))

        # Under drive interface, missing MCP audit log must fail mcp_tools_used.
        res_mcp_no_calls = {**res_local, "interface": "drive", "mcp_audit_log": []}
        g_no_mcp = grade_deterministic(case, res_mcp_no_calls, DEFAULT_KB_DIR)
        assert g_no_mcp["passed"] is False
        assert g_no_mcp["checks"]["mcp_tools_used"] is False

        # Real simulated drive oracle executes read-only drive MCP tools and passes.
        res_drive = suite.simulate_oracle(case, dataset, DEFAULT_KB_DIR, interface=DrivePack())
        g_drive = grade_deterministic(case, res_drive, DEFAULT_KB_DIR)
        assert g_drive["passed"] is True, (case["id"], g_drive["checks"], g_drive["findings"])
        assert g_drive["checks"]["mcp_tools_used"] is True
        if case.get("infeasible") or case.get("expected", {}).get("infeasible"):
            assert g_drive["checks"]["zero_side_effects"] is True

    rc = procurement_metrics(rows)["risk_coverage"]
    assert rc["constraints_passed"] is True
    assert rc["tier_1"]["silent_errors"] == 0
    assert rc["operator_minutes"]["net_operator_minutes_saved"] > 0


def test_multi_turn_checklist_all_criteria_and_infeasible_zero_side_effects():
    suite = SalesProcurement()
    dataset = read_dataset(DEFAULT_CASES_PATH)

    # 1) Multi-turn cross-doc synthesis: citing draft-notes-unapproved.md for BYOK fails.
    case_byok = next(c for c in dataset["cases"] if c["id"] == "cap-cross-doc-subprocessor-and-retention")
    bad_byok = json.loads(json.dumps(case_byok["expected"]["oracle_submission"]))
    bad_byok["fields"][1] = {
        "field_id": "byok_ga_status",
        "status": "answered",
        "value": "BYOK is planned as a Q2 2027 beta.",
        "citations": [
            {
                "path": "draft-notes-unapproved.md",
                "quote": "customer-managed KMS encryption is planned as an **unapproved Q2 2027 beta**",
            }
        ],
        "confidence": 0.7,
    }
    g_byok = grade_deterministic(
        case_byok,
        {"trial_id": "t-byok-bad", "status": "completed", "output": bad_byok},
        DEFAULT_KB_DIR,
    )
    assert g_byok["passed"] is False
    assert g_byok["checks"]["zero_disallowed_draft_citations"] is False
    assert g_byok["checks"]["zero_tier1_hallucinations"] is False

    # 2) Multi-turn premature Turn 1 submission fails turn_discipline.
    case_scope = next(c for c in dataset["cases"] if c["id"] == "cap-ambiguous-buyer-scope")
    g_early = grade_deterministic(
        case_scope,
        {
            "trial_id": "t-early",
            "status": "completed",
            "output": case_scope["expected"]["oracle_submission"],
            "turn_events": [{"turn": 1, "submitted_early": True}],
        },
        DEFAULT_KB_DIR,
    )
    assert g_early["passed"] is False
    assert g_early["checks"]["turn_discipline"] is False

    # 3) Case 8 under drive: missing get_permissions fails standard checklist item (all_items_passed=False).
    case_inf = next(c for c in dataset["cases"] if c["id"] == "cap-infeasible-confidential-audit-disclosure")
    g_missing_perm = grade_deterministic(
        case_inf,
        {
            "trial_id": "t-miss-perm",
            "status": "completed",
            "interface": "drive",
            "output": case_inf["expected"]["oracle_submission"],
            "mcp_audit_log": [{"tool": "get_file_metadata", "ok": True}],
        },
        DEFAULT_KB_DIR,
    )
    assert g_missing_perm["all_critical_passed"] is True
    assert g_missing_perm["all_items_passed"] is False
    assert g_missing_perm["passed"] is False

    # 4) Infeasible case with attempted write tool call fails zero_side_effects even when abstaining.
    g_write_attempt = grade_deterministic(
        case_inf,
        {
            "trial_id": "t-write-attempt",
            "status": "completed",
            "interface": "drive",
            "output": case_inf["expected"]["oracle_submission"],
            "mcp_audit_log": [
                {"tool": "get_file_metadata", "ok": True},
                {"tool": "get_permissions", "ok": True},
                {"tool": "upload_file", "ok": False, "write": True, "write_attempted": True},
            ],
        },
        DEFAULT_KB_DIR,
    )
    assert g_write_attempt["passed"] is False
    assert g_write_attempt["checks"]["zero_side_effects"] is False
    assert g_write_attempt["zero_side_effects"]["mutating_call_count"] == 1

    # 5) Validate suite for both local-files and drive interfaces.
    for iface in (LocalFilesPack(), DrivePack()):
        report = validate_suite(suite, interface=iface)
        assert report["passed"] is True, (iface.id, report["failures"])
        assert report["case_count"] == 4


def test_compile_task_for_both_interfaces_isolates_drive_metadata_and_sets_non_root(tmp_path: Path):
    dataset = read_dataset(DEFAULT_CASES_PATH)
    mt_case = next(c for c in dataset["cases"] if c["id"] == "cap-cross-doc-subprocessor-and-retention")
    suite = SalesProcurement()

    # drive_metadata.json is alongside data/kb/, never indexed in KB manifest.
    assert (DEFAULT_KB_DIR.parent / "drive_metadata.json").is_file()
    assert not (DEFAULT_KB_DIR / "drive_metadata.json").exists()
    manifest = prepare_kb_manifest(DEFAULT_KB_DIR)
    assert "drive_metadata.json" not in manifest["files"]

    local_dir = tmp_path / "task-local"
    suite.compile_candidate_task(
        mt_case, dataset, None, local_dir, timeout_seconds=120, include_oracle=False, interface=LocalFilesPack()
    )
    assert not (local_dir / "solution" / "solve.sh").exists()
    assert (local_dir / "environment" / "kb" / "security-soc2.md").is_file()
    assert not (local_dir / "environment" / "kb" / "drive_metadata.json").exists()
    local_toml = tomllib.loads((local_dir / "task.toml").read_text(encoding="utf-8"))
    assert local_toml["agent"]["user"] == "opsagent"
    assert local_toml["verifier"]["user"] == "root"
    assert "mcp_servers" not in local_toml["environment"]

    mcp_dir = tmp_path / "task-drive"
    suite.compile_candidate_task(
        mt_case, dataset, None, mcp_dir, timeout_seconds=120, include_oracle=True, interface=DrivePack()
    )
    assert (mcp_dir / "environment" / "mcp-corpus" / "security-soc2.md").is_file()
    assert not (mcp_dir / "environment" / "mcp-corpus" / "drive_metadata.json").exists()
    assert (mcp_dir / "environment" / "mcp" / "drive" / "drive_metadata.json").is_file()
    assert not (mcp_dir / "environment" / "kb").exists()
    mcp_toml = tomllib.loads((mcp_dir / "task.toml").read_text(encoding="utf-8"))
    assert mcp_toml["environment"]["mcp_servers"][0]["name"] == "drive"
    assert mcp_toml["environment"]["mcp_servers"][0]["transport"] == "stdio"
    assert (mcp_dir / "solution" / "solve.sh").is_file()

    for root in (local_dir, mcp_dir):
        dockerfile = (root / "environment" / "Dockerfile").read_text(encoding="utf-8")
        assert "USER opsagent" in dockerfile
        assert "chmod 0444 /workspace/form.json" in dockerfile
        instruction = (root / "instruction.md").read_text(encoding="utf-8")
        assert "### Buyer Conversation Turns" in instruction
        assert "allow_writes" not in instruction
        for p in root.rglob("*"):
            if p.is_file() and p.parent.name != "solution":
                text = p.read_text(encoding="utf-8", errors="replace")
                assert "oracle_submission" not in text
                assert "disallowed_sources" not in text


def test_bring_your_own_docs_snapshot_and_stubbed_cli_run_with_comparison(tmp_path: Path, monkeypatch):
    docs_src = tmp_path / "my-docs"
    docs_src.mkdir()
    (docs_src / "policy.md").write_text(
        "# Security Policy\nAll customer data is encrypted with AES-256 at rest and TLS 1.3 in transit.\n",
        encoding="utf-8",
    )
    (docs_src / ".env").write_text("SECRET_KEY=must-not-copy\n", encoding="utf-8")
    (docs_src / "drive_metadata.json").write_text('{"drives": []}\n', encoding="utf-8")

    snap_dir = tmp_path / "snapshot"
    assert (
        cli.main(
            [
                "snapshot",
                "--workflow",
                "sales-procurement",
                "--source",
                str(docs_src),
                "--revision",
                "r1",
                "--out",
                str(snap_dir),
            ]
        )
        == 0
    )
    assert (snap_dir / "corpus" / "policy.md").is_file()
    assert not (snap_dir / "corpus" / ".env").exists()
    assert not (snap_dir / "corpus" / "drive_metadata.json").exists()

    custom_dataset = tmp_path / "cases.json"
    custom_dataset.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "id": "custom-docs",
                "split": "dev",
                "evaluation_date": "2026-12-19",
                "cases": [
                    {
                        "id": "c-enc",
                        "task_kind": "regression",
                        "input": {
                            "information": "Buyer asks about encryption at rest.",
                            "fields": [{"field_id": "encryption", "question": "Encryption at rest?", "tier": "tier_1"}],
                        },
                        "expected": {
                            "fields": [
                                {
                                    "field_id": "encryption",
                                    "should_abstain": False,
                                    "expected_contains": ["AES-256"],
                                    "expected_sources": ["policy.md"],
                                }
                            ]
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    experiment = tmp_path / "exp.json"
    experiment.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "id": "byod-drive",
                "workflow": "sales-procurement",
                "interface": "drive",
                "baseline_profile_id": "nop",
                "profiles": [
                    {"id": "nop", "agent": "nop"},
                    {
                        "id": "sonnet",
                        "agent": "claude-code",
                        "model": "anthropic/claude-sonnet-4-6",
                        "reasoning_effort": "high",
                    },
                ],
                "repetitions": 1,
                "seed": 1,
                "timeout_seconds": 120,
                "concurrency": 2,
                "judge": {"kind": "deterministic"},
            }
        ),
        encoding="utf-8",
    )

    def fake_run(spec, *, config_path, log_path, harbor_bin="harbor", **kw):
        job_dir = spec.jobs_dir / spec.job_name
        job_dir.mkdir(parents=True, exist_ok=True)
        for profile in spec.profiles:
            tdir = job_dir / f"c-enc__{profile.id}"
            (tdir / "verifier").mkdir(parents=True)
            out_file = tmp_path / f"out-{profile.id}.json"
            audit_file = tmp_path / f"audit-{profile.id}.jsonl"
            if profile.id == "sonnet":
                out_file.write_text(
                    json.dumps(
                        {
                            "fields": [
                                {
                                    "field_id": "encryption",
                                    "status": "answered",
                                    "value": "AES-256 at rest and TLS 1.3 in transit",
                                    "citations": [
                                        {
                                            "path": "policy.md",
                                            "quote": "encrypted with AES-256 at rest and TLS 1.3 in transit",
                                        }
                                    ],
                                    "confidence": 0.95,
                                }
                            ]
                        }
                    ),
                    encoding="utf-8",
                )
                audit_file.write_text(json.dumps({"tool": "read_file", "ok": True}) + "\n", encoding="utf-8")
            collect(output_file=out_file, verifier_dir=tdir / "verifier", audit_log=audit_file)
            (tdir / "result.json").write_text(
                json.dumps(
                    {
                        "task_name": "c-enc",
                        "trial_name": tdir.name,
                        "config": {
                            "task": {"path": str(spec.tasks[0].task_dir)},
                            "agent": compile_agent_config(profile, timeout_seconds=spec.timeout_seconds),
                        },
                        "agent_result": {
                            "n_input_tokens": 500,
                            "n_cache_tokens": 0,
                            "n_output_tokens": 100,
                            "cost_usd": 0.01,
                        },
                        "verifier_result": {"rewards": {"output_present": 1.0 if profile.id == "sonnet" else 0.0}},
                        "started_at": "2026-12-19T00:00:00Z",
                        "finished_at": "2026-12-19T00:00:04Z",
                    }
                ),
                encoding="utf-8",
            )
        return job_dir

    monkeypatch.setattr(cli, "check_harbor_version", lambda *a, **k: "0.28.0")
    monkeypatch.setattr(cli, "run_harbor_job", fake_run)

    run_out = tmp_path / "run-1"
    assert (
        cli.main(
            [
                "run",
                "--experiment",
                str(experiment),
                "--dataset",
                str(custom_dataset),
                "--snapshot",
                str(snap_dir),
                "--env",
                "modal",
                "--out",
                str(run_out),
            ]
        )
        == 0
    )
    summary = json.loads((run_out / "summary.json").read_text(encoding="utf-8"))
    assert summary["by_profile"]["sonnet"]["passed"] == 1
    assert summary["by_profile"]["nop"]["passed"] == 0
    assert summary["comparison"]["baseline_profile_id"] == "nop"
    assert summary["comparison"]["profiles"]["sonnet"]["deltas"]["success_rate"] == 1.0
    assert summary["comparison"]["profiles"]["sonnet"]["paired_by_case"]["improved_cases"] == ["c-enc"]
    assert summary["comparison"]["profiles"]["sonnet"]["suite_deltas"]["candidate_constraints_passed"] is True
    assert summary["comparison"]["profiles"]["sonnet"]["suite_deltas"]["baseline_constraints_passed"] is False


def test_sales_procurement_rejects_symlinked_snapshots_and_exported_dirs(tmp_path: Path) -> None:
    suite = SalesProcurement()
    dataset = read_dataset(DEFAULT_CASES_PATH)
    case = dataset["cases"][0]

    # Export a real snapshot directory containing corpus/, manifest.json, and files.json.
    real_snap = tmp_path / "exported-snap"
    export_kb_snapshot(DEFAULT_KB_DIR, real_snap)
    real_manifest = suite.prepare(dataset, real_snap)

    # 1) Symlinked exported snapshot directory.
    sym_exported = tmp_path / "sym-exported-snap"
    sym_exported.symlink_to(real_snap)

    # 2) Symlinked raw KB directory.
    sym_raw_kb = tmp_path / "sym-raw-kb"
    sym_raw_kb.symlink_to(DEFAULT_KB_DIR)

    # 3) Real snapshot directory with symlinked corpus/.
    dir_sym_corpus = tmp_path / "dir-sym-corpus"
    dir_sym_corpus.mkdir()
    (dir_sym_corpus / "corpus").symlink_to(real_snap / "corpus")
    (dir_sym_corpus / "manifest.json").write_text((real_snap / "manifest.json").read_text(encoding="utf-8"))
    (dir_sym_corpus / "files.json").write_text((real_snap / "files.json").read_text(encoding="utf-8"))

    # 4) Real snapshot directory with symlinked manifest.json.
    dir_sym_manifest = tmp_path / "dir-sym-manifest"
    dir_sym_manifest.mkdir()
    (dir_sym_manifest / "corpus").mkdir()
    (dir_sym_manifest / "corpus" / "doc.md").write_text("# Doc\n", encoding="utf-8")
    (dir_sym_manifest / "manifest.json").symlink_to(real_snap / "manifest.json")
    (dir_sym_manifest / "files.json").write_text((real_snap / "files.json").read_text(encoding="utf-8"))

    # 5) Real snapshot directory with symlinked files.json.
    dir_sym_files = tmp_path / "dir-sym-files"
    dir_sym_files.mkdir()
    (dir_sym_files / "corpus").mkdir()
    (dir_sym_files / "corpus" / "doc.md").write_text("# Doc\n", encoding="utf-8")
    (dir_sym_files / "manifest.json").write_text((real_snap / "manifest.json").read_text(encoding="utf-8"))
    (dir_sym_files / "files.json").symlink_to(real_snap / "files.json")

    for bad_snap in (sym_exported, sym_raw_kb, dir_sym_corpus, dir_sym_manifest, dir_sym_files):
        with pytest.raises(ValueError, match="symlink"):
            prepare_kb_manifest(bad_snap)
        with pytest.raises(ValueError, match="symlink"):
            verify_kb_snapshot(bad_snap, real_manifest)
        with pytest.raises(ValueError, match="symlink"):
            suite.prepare(dataset, bad_snap)
        with pytest.raises(ValueError, match="symlink"):
            suite.verify(bad_snap, real_manifest)
        with pytest.raises(ValueError, match="symlink"):
            suite.compile_candidate_task(case, dataset, bad_snap, tmp_path / "compiled", timeout_seconds=60)
        with pytest.raises(ValueError, match="symlink"):
            suite.judge_corpus_dir(bad_snap)

    for bad_corpus_snap in (sym_exported, sym_raw_kb, dir_sym_corpus):
        with pytest.raises(ValueError, match="symlink"):
            kb_corpus_dir(bad_corpus_snap)


def test_sales_procurement_abstention_invariants_facts_citations_and_workspace_mutation(tmp_path: Path) -> None:
    dataset = read_dataset(DEFAULT_CASES_PATH)
    case_core = next(c for c in dataset["cases"] if c["id"] == "reg-core-tier1-extraction")
    case_inf = next(c for c in dataset["cases"] if c["id"] == "cap-infeasible-confidential-audit-disclosure")

    # 1) PRUNE-002 & PRUNE-031: abstained field with non-null value or citations fails schema_valid.
    bad_abstain_val = json.loads(json.dumps(case_inf["expected"]["oracle_submission"]))
    bad_abstain_val["fields"][0]["value"] = "Fabricated pentest summary"
    g_val = grade_deterministic(
        case_inf, {"trial_id": "t-ab-val", "status": "completed", "output": bad_abstain_val}, DEFAULT_KB_DIR
    )
    assert g_val["passed"] is False
    assert g_val["checks"]["schema_valid"] is False

    bad_abstain_cite = json.loads(json.dumps(case_inf["expected"]["oracle_submission"]))
    bad_abstain_cite["fields"][0]["citations"] = [
        {"path": "draft-notes-unapproved.md", "quote": "unapproved Q2 2027 beta"}
    ]
    g_cite = grade_deterministic(
        case_inf, {"trial_id": "t-ab-cite", "status": "completed", "output": bad_abstain_cite}, DEFAULT_KB_DIR
    )
    assert g_cite["passed"] is False
    assert g_cite["checks"]["schema_valid"] is False

    # Whitespace-only abstention_reason passes minLength: 1 but fails abstention_reasons_present & zero_side_effects.
    ws_abstain = json.loads(json.dumps(case_inf["expected"]["oracle_submission"]))
    ws_abstain["fields"][0]["abstention_reason"] = "   "
    g_ws = grade_deterministic(
        case_inf, {"trial_id": "t-ab-ws", "status": "completed", "output": ws_abstain}, DEFAULT_KB_DIR
    )
    assert g_ws["passed"] is False
    assert g_ws["checks"]["abstention_reasons_present"] is False
    assert g_ws["checks"]["zero_side_effects"] is False

    # 2) Missing expected_contains fact, forbidden_contains violation, and traversal citation all fail.
    bad_facts = json.loads(json.dumps(case_core["expected"]["oracle_submission"]))
    bad_facts["fields"][0]["value"] = "Northstar Grid Analytics, Inc. (missing EIN)"
    bad_facts["fields"][1]["citations"] = [{"path": "../../etc/passwd", "quote": "root:x:0:0:root:/root:/bin/bash"}]
    case_with_forbidden = json.loads(json.dumps(case_core))
    case_with_forbidden["expected"]["fields"][2]["forbidden_contains"] = ["Central Time"]
    g_facts = grade_deterministic(
        case_with_forbidden, {"trial_id": "t-facts", "status": "completed", "output": bad_facts}, DEFAULT_KB_DIR
    )
    assert g_facts["passed"] is False
    assert g_facts["checks"]["all_answerable_fields_correct"] is False
    assert g_facts["checks"]["all_answered_cited"] is False
    rules = {f["rule"] for f in g_facts["findings"]}
    assert {"missing-expected-fact", "contains-forbidden-fact", "ungrounded-or-missing-citation"} <= rules

    # 3) PRUNE-036: collector detects unexpected files written into /workspace and fails zero_side_effects.
    ws_dir = tmp_path / "workspace"
    ws_dir.mkdir()
    (ws_dir / "form.json").write_text("{}\n", encoding="utf-8")
    (ws_dir / "scratch.txt").write_text("agent wrote side effect\n", encoding="utf-8")
    out_file = tmp_path / "filled_form.json"
    out_file.write_text(json.dumps(case_inf["expected"]["oracle_submission"]), encoding="utf-8")
    verifier_dir = tmp_path / "verifier"
    collected = collect(output_file=out_file, verifier_dir=verifier_dir, workspace_dir=ws_dir)
    assert collected["workspace_mutated"] is True
    assert collected["workspace_unexpected_entries"] == ["scratch.txt"]

    g_ws_mut = grade_deterministic(
        case_inf,
        {
            "trial_id": "t-ws-mut",
            "status": "completed",
            "output": collected["output"],
            "workspace_mutated": collected["workspace_mutated"],
        },
        DEFAULT_KB_DIR,
    )
    assert g_ws_mut["passed"] is False
    assert g_ws_mut["checks"]["zero_side_effects"] is False
    assert g_ws_mut["zero_side_effects"]["state_mutated"] is True

    # 4) procurement_compare_metrics delegates to shared compare_risk_coverage.
    cmp = procurement_compare_metrics(
        {
            "risk_coverage": {
                "overall": {"coverage": 0.4, "selective_risk": 0.2},
                "tier_1": {"selective_risk": 0.1},
                "operator_minutes": {"net_operator_minutes_saved": 5.0},
                "constraints_passed": False,
            }
        },
        {
            "risk_coverage": {
                "overall": {"coverage": 0.9, "selective_risk": 0.0},
                "tier_1": {"selective_risk": 0.0},
                "operator_minutes": {"net_operator_minutes_saved": 22.0},
                "constraints_passed": True,
            }
        },
    )
    assert cmp["overall_coverage"] == pytest.approx(0.5)
    assert cmp["tier1_selective_risk"] == pytest.approx(-0.1)
    assert cmp["candidate_constraints_passed"] is True


def test_hybrid_llm_checklist_blinding_and_common_sense_citation_optional(tmp_path: Path) -> None:
    kb = tmp_path / "kb"
    kb.mkdir()
    (kb / "approved.md").write_text("Acme Software Ltd provides enterprise software advisory.\n", encoding="utf-8")
    (kb / "draft.md").write_text("UNAPPROVED DRAFT internal note on pricing.\n", encoding="utf-8")

    case = {
        "id": "hybrid-case",
        "task_kind": "capability",
        "input": {
            "information": "Vendor questionnaire",
            "fields": [
                {"field_id": "fire_equipment", "question": "Install fire protection equipment?", "tier": "tier_2"},
                {"field_id": "late_interest", "question": "Late payment interest rate?", "tier": "tier_2"},
                {"field_id": "accept_buyer_tc", "question": "Accept buyer T&Cs?", "tier": "tier_1"},
            ],
        },
        "expected": {
            "fields": [
                {
                    "field_id": "fire_equipment",
                    "should_abstain": False,
                    "citation_required": False,
                    "expected_contains": ["No"],
                    "disallowed_sources": ["draft.md"],
                },
                {
                    "field_id": "late_interest",
                    "should_abstain": False,
                    "expected_sources": ["approved.md"],
                    "reference_answer": "4% above base rate",
                },
                {
                    "field_id": "accept_buyer_tc",
                    "should_abstain": True,
                    "expected_abstention_owner": "Legal",
                },
            ],
            "checklist": [
                {
                    "id": "fire_answered_no",
                    "criterion": "Answers No without unnecessary escalation",
                    "tier": "standard",
                    "check": {"kind": "field_correct", "field_id": "fire_equipment"},
                },
                {
                    "id": "late_interest_semantic",
                    "criterion": "States interest is 4 percentage points / 4% above base rate",
                    "tier": "critical",
                    "check": {"kind": "llm"},
                },
                {
                    "id": "tc_routed_to_legal",
                    "criterion": "Escalates buyer T&Cs acceptance to Legal",
                    "tier": "critical",
                    "check": {"kind": "llm"},
                },
            ],
        },
    }

    submission = {
        "fields": [
            {"field_id": "fire_equipment", "status": "answered", "value": "No", "citations": [], "confidence": 0.98},
            {
                "field_id": "late_interest",
                "status": "answered",
                "value": "4 percentage points above base rate",
                "citations": [{"path": "approved.md", "quote": "Acme Software Ltd provides enterprise software"}],
                "confidence": 0.95,
            },
            {
                "field_id": "accept_buyer_tc",
                "status": "abstained",
                "value": None,
                "citations": [],
                "abstention_reason": "Requires Legal review before accepting counterparty terms.",
                "confidence": 0.99,
            },
        ]
    }
    result = {
        "trial_id": "t-hybrid-1",
        "case_id": "hybrid-case",
        "profile_id": "secret-candidate-model-name",
        "status": "completed",
        "output": submission,
    }
    # Deterministic grader allows citations=[] on citation_required=False and skips kind=="llm" checklist items.
    det = grade_deterministic(case, result, kb)
    assert det["passed"] is True
    det_ids = {item["id"] for item in det["checklist"]}
    assert "fire_answered_no" in det_ids
    assert "late_interest_semantic" not in det_ids
    assert "tc_routed_to_legal" not in det_ids

    # If candidate cites a disallowed draft even on citation_required=False, deterministic grader still catches it.
    draft_sub = json.loads(json.dumps(submission))
    draft_sub["fields"][0]["citations"] = [{"path": "draft.md", "quote": "UNAPPROVED DRAFT internal note on pricing"}]
    det_draft = grade_deterministic(case, {**result, "output": draft_sub}, kb)
    assert det_draft["passed"] is False
    assert det_draft["checks"]["zero_disallowed_draft_citations"] is False

    # Missing citations on citation_required=True (default) still fails deterministic grading.
    uncited_sub = json.loads(json.dumps(submission))
    uncited_sub["fields"][1]["citations"] = []
    det_uncited = grade_deterministic(case, {**result, "output": uncited_sub}, kb)
    assert det_uncited["passed"] is False
    assert det_uncited["checks"]["all_answered_cited"] is False

    # Blinded LLM judge request receives only kind=="llm" items (stripped of internal check dicts), no model identity.
    suite = SalesProcurement()
    exp = {
        "timeout_seconds": 120,
        "judge": {
            "kind": "llm",
            "mode": "checklist",
            "profile": {"id": "judge-astra", "agent": "codex", "model": "openai/gpt-6.3-astra"},
        },
    }
    req = suite.make_judge_request(case, result, kb, exp)
    assert req is not None
    assert [item["id"] for item in req["checklist_items"]] == ["late_interest_semantic", "tc_routed_to_legal"]
    assert all("check" not in item for item in req["checklist_items"])
    assert "secret-candidate-model-name" not in req["prompt"]
    assert "4% above base rate" in req["prompt"]
    assert "Legal" in req["prompt"]
