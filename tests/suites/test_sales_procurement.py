"""Tests for the sales-procurement suite across local-files, gdrive-mcp, and custom snapshots."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from ops_evals import cli
from ops_evals.dataset import read_dataset
from ops_evals.harbor import compile_agent_config
from ops_evals.interfaces.gdrive_mcp.pack import GdriveMcpPack
from ops_evals.interfaces.local_files import LocalFilesPack
from ops_evals.suites.sales_procurement.collector import collect
from ops_evals.suites.sales_procurement.grading import grade_deterministic
from ops_evals.suites.sales_procurement.metrics import procurement_metrics, procurement_observations
from ops_evals.suites.sales_procurement.suite import DEFAULT_CASES_PATH, DEFAULT_KB_DIR, SalesProcurement


def test_all_starter_oracle_submissions_pass_and_mcp_audit_is_enforced():
    dataset = read_dataset(DEFAULT_CASES_PATH)
    assert len(dataset["cases"]) == 6
    rows = []
    for case in dataset["cases"]:
        res_local = {
            "trial_id": f"t-{case['id']}",
            "status": "completed",
            "output": case["expected"]["oracle_submission"],
        }
        grade = grade_deterministic(case, res_local, DEFAULT_KB_DIR)
        assert grade["passed"] is True, (case["id"], grade["checks"], grade["findings"])
        rows.append(procurement_observations(case, res_local, grade["checks"], grade))

        # Under gdrive-mcp, missing MCP audit log must fail mcp_tools_used.
        res_mcp_no_calls = {**res_local, "interface": "gdrive-mcp", "mcp_audit_log": []}
        g_no_mcp = grade_deterministic(case, res_mcp_no_calls, DEFAULT_KB_DIR)
        assert g_no_mcp["passed"] is False
        assert g_no_mcp["checks"]["mcp_tools_used"] is False

        res_mcp_ok = {**res_local, "interface": "gdrive-mcp", "mcp_audit_log": [{"tool": "list_folder", "ok": True}]}
        g_mcp_ok = grade_deterministic(case, res_mcp_ok, DEFAULT_KB_DIR)
        assert g_mcp_ok["passed"] is True
        assert g_mcp_ok["checks"]["mcp_tools_used"] is True

    rc = procurement_metrics(rows)["risk_coverage"]
    assert rc["constraints_passed"] is True
    assert rc["tier_1"]["silent_errors"] == 0
    assert rc["operator_minutes"]["net_operator_minutes_saved"] > 0


def test_compile_task_for_both_interfaces_hides_labels_and_emits_mcp_toml(tmp_path: Path):
    dataset = read_dataset(DEFAULT_CASES_PATH)
    case = dataset["cases"][0]
    suite = SalesProcurement()

    local_dir = tmp_path / "task-local"
    suite.compile_candidate_task(
        case, dataset, None, local_dir, timeout_seconds=120, include_oracle=False, interface=LocalFilesPack()
    )
    assert not (local_dir / "solution" / "solve.sh").exists()
    assert (local_dir / "environment" / "kb" / "security-soc2.md").is_file()
    local_toml = tomllib.loads((local_dir / "task.toml").read_text(encoding="utf-8"))
    assert "mcp_servers" not in local_toml["environment"]

    mcp_dir = tmp_path / "task-gdrive"
    suite.compile_candidate_task(
        case, dataset, None, mcp_dir, timeout_seconds=120, include_oracle=False, interface=GdriveMcpPack()
    )
    assert (mcp_dir / "environment" / "mcp-corpus" / "security-soc2.md").is_file()
    assert not (mcp_dir / "environment" / "kb").exists()
    mcp_toml = tomllib.loads((mcp_dir / "task.toml").read_text(encoding="utf-8"))
    assert mcp_toml["environment"]["mcp_servers"][0]["name"] == "gdrive"
    assert mcp_toml["environment"]["mcp_servers"][0]["transport"] == "stdio"

    for root in (local_dir, mcp_dir):
        for p in root.rglob("*"):
            if p.is_file():
                text = p.read_text(encoding="utf-8", errors="replace")
                assert "oracle_submission" not in text
                assert "disallowed_sources" not in text


def test_bring_your_own_docs_snapshot_and_stubbed_cli_run_with_comparison(tmp_path: Path, monkeypatch):
    # User supplies their own local docs directory containing a secret .env that must be pruned.
    docs_src = tmp_path / "my-docs"
    docs_src.mkdir()
    (docs_src / "policy.md").write_text(
        "# Security Policy\nAll customer data is encrypted with AES-256 at rest and TLS 1.3 in transit.\n",
        encoding="utf-8",
    )
    (docs_src / ".env").write_text("SECRET_KEY=must-not-copy\n", encoding="utf-8")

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
                "id": "byod-gdrive",
                "workflow": "sales-procurement",
                "interface": "gdrive-mcp",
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
                audit_file.write_text(json.dumps({"tool": "read_file_content", "ok": True}) + "\n", encoding="utf-8")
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
