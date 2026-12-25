"""Tests for external prompt-directory overrides, revision hashing, symlink safety, and neutral starter prompts."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ops_evals import cli
from ops_evals.dataset import read_dataset
from ops_evals.harbor import compile_agent_config
from ops_evals.primitives import read_json, save_json
from ops_evals.suites.crm.suite import DEFAULT_CASES_PATH as CRM_CASES
from ops_evals.suites.crm.suite import DEFAULT_SNAPSHOT_PATH as CRM_SNAPSHOT
from ops_evals.suites.crm.suite import CrmSuite
from ops_evals.suites.sales_procurement.suite import DEFAULT_CASES_PATH as PROC_CASES
from ops_evals.suites.sales_procurement.suite import DEFAULT_KB_DIR as PROC_KB
from ops_evals.suites.sales_procurement.suite import SalesProcurement
from ops_evals.validation import validate_suite


def test_external_prompts_dir_overrides_partial_templates_and_changes_plan_digest(
    tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    ext_prompts = tmp_path / "private-prompts"
    ext_prompts.mkdir()
    (ext_prompts / "candidate.md").write_text(
        "PRIVATE_PROMPT_V1\n{{interface_instructions}}\n{{payload}}\n",
        encoding="utf-8",
    )

    # Partial override: candidate.md overridden, judge.md still matches built-in default verbatim.
    suite = CrmSuite()
    default_judge = suite.prompts["judge"]
    default_rev = suite.revisions()["workflow_revision"]
    suite.set_prompts_dir(ext_prompts)
    assert "PRIVATE_PROMPT_V1" in suite.prompts["candidate"]
    assert suite.prompts["judge"] == default_judge
    v1_rev = suite.revisions()["workflow_revision"]
    assert v1_rev != default_rev

    # Compiled task instruction.md must actually embed the rendered external candidate prompt.
    crm_ds = read_dataset(CRM_CASES)
    compiled_dir = tmp_path / "compiled-task"
    suite.compile_candidate_task(crm_ds["cases"][0], crm_ds, CRM_SNAPSHOT, compiled_dir, timeout_seconds=120)
    assert "PRIVATE_PROMPT_V1" in (compiled_dir / "instruction.md").read_text(encoding="utf-8")

    # Experiment JSON supports relative prompts_dir; CLI --prompts-dir overrides experiment.prompts_dir.
    exp_dir = tmp_path / "exp"
    exp_dir.mkdir()
    rel_prompts = exp_dir / "prompts-v1"
    rel_prompts.mkdir()
    (rel_prompts / "candidate.md").write_text(
        "REL_PROMPT_V1\n{{interface_instructions}}\n{{payload}}\n",
        encoding="utf-8",
    )
    cli_prompts = tmp_path / "prompts-v2"
    cli_prompts.mkdir()
    (cli_prompts / "candidate.md").write_text(
        "CLI_PROMPT_V2\n{{interface_instructions}}\n{{payload}}\n",
        encoding="utf-8",
    )

    exp_file = exp_dir / "experiment.json"
    save_json(
        exp_file,
        {
            "schema_version": 2,
            "id": "ext-prompt-plan",
            "workflow": "crm",
            "interface": "crm",
            "prompts_dir": "prompts-v1",
            "profiles": [{"id": "oracle", "agent": "oracle"}],
            "repetitions": 1,
            "seed": 1,
            "timeout_seconds": 120,
            "concurrency": 1,
            "judge": {"kind": "deterministic"},
        },
    )

    plan_v1 = tmp_path / "plan-v1.json"
    plan_v2 = tmp_path / "plan-v2.json"
    assert (
        cli.main(
            [
                "plan",
                "--experiment",
                str(exp_file),
                "--dataset",
                str(CRM_CASES),
                "--snapshot",
                str(CRM_SNAPSHOT),
                "--out",
                str(plan_v1),
            ]
        )
        == 0
    )
    assert (
        cli.main(
            [
                "plan",
                "--experiment",
                str(exp_file),
                "--dataset",
                str(CRM_CASES),
                "--snapshot",
                str(CRM_SNAPSHOT),
                "--prompts-dir",
                str(cli_prompts),
                "--out",
                str(plan_v2),
            ]
        )
        == 0
    )
    p1 = read_json(plan_v1)
    p2 = read_json(plan_v2)
    assert p1["experiment"]["prompts_dir"] == str(rel_prompts.resolve())
    assert p2["experiment"]["prompts_dir"] == str(cli_prompts.resolve())
    assert p1["experiment"]["workflow_revision"] != p2["experiment"]["workflow_revision"]
    assert p1["plan_id"] != p2["plan_id"]

    # Validate CLI works with external --prompts-dir and renders the external prompt cleanly.
    capsys.readouterr()
    assert (
        cli.main(
            [
                "validate",
                "--workflow",
                "sales-procurement",
                "--dataset",
                str(PROC_CASES),
                "--snapshot",
                str(PROC_KB),
                "--prompts-dir",
                str(cli_prompts),
            ]
        )
        == 0
    )
    val_out = json.loads(capsys.readouterr().out)
    assert val_out["passed"] is True
    assert val_out["prompts_dir"] == str(cli_prompts.resolve())

    # End-to-end: cli run --prompts-dir persists prompts_dir in source.json and cli grade --rejudge restores judge.md.
    rejudge_prompts = tmp_path / "rejudge-prompts"
    rejudge_prompts.mkdir()
    (rejudge_prompts / "candidate.md").write_text(
        "EXT_RUN_CANDIDATE\n{{interface_instructions}}\n{{payload}}\n", encoding="utf-8"
    )
    (rejudge_prompts / "judge.md").write_text("EXT_RUN_JUDGE_MARKER\n{{payload}}\n", encoding="utf-8")

    single_case_ds = tmp_path / "single-case.json"
    save_json(single_case_ds, {**crm_ds, "cases": [crm_ds["cases"][0]]})
    llm_exp = tmp_path / "llm-exp.json"
    save_json(
        llm_exp,
        {
            "schema_version": 2,
            "id": "ext-rejudge",
            "workflow": "crm",
            "interface": "crm",
            "profiles": [{"id": "oracle", "agent": "oracle"}],
            "repetitions": 1,
            "seed": 1,
            "timeout_seconds": 120,
            "concurrency": 1,
            "judge": {
                "kind": "llm",
                "mode": "checklist",
                "profile": {"id": "j1", "agent": "claude-code", "model": "anthropic/claude-sonnet-4-6"},
            },
        },
    )
    seen_judge_instructions: list[str] = []

    def fake_harbor_run(spec, *, config_path, log_path, harbor_bin="harbor", **kw):
        job_dir = spec.jobs_dir / spec.job_name
        job_dir.mkdir(parents=True, exist_ok=True)
        for task in spec.tasks:
            inst = (task.task_dir / "instruction.md").read_text(encoding="utf-8")
            if spec.job_name.startswith("judge"):
                seen_judge_instructions.append(inst)
            for profile in spec.profiles:
                tdir = job_dir / f"{task.task_name}__{profile.id}"
                (tdir / "verifier").mkdir(parents=True)
                if spec.job_name.startswith("judge"):
                    out_payload = {
                        "present": True,
                        "valid_json": True,
                        "output": {
                            "rationale": "ok",
                            "evidence": ["checked"],
                            "checklist": [
                                {"id": item["id"], "passed": True, "evidence": "ok"}
                                for item in crm_ds["cases"][0]["expected"]["checklist"]
                            ],
                        },
                    }
                else:
                    assert "EXT_RUN_CANDIDATE" in inst
                    out_payload = {
                        "present": True,
                        "valid_json": True,
                        "output": crm_ds["cases"][0]["expected"]["oracle_report"],
                        "after_state": read_json(CRM_SNAPSHOT),
                        "mcp_audit_log": [],
                    }
                save_json(tdir / "verifier" / "trial-artifacts.json", out_payload)
                save_json(
                    tdir / "result.json",
                    {
                        "task_name": task.task_name,
                        "trial_name": tdir.name,
                        "config": {
                            "task": {"path": str(task.task_dir)},
                            "agent": compile_agent_config(profile, timeout_seconds=spec.timeout_seconds),
                        },
                        "agent_result": {
                            "n_input_tokens": 100,
                            "n_cache_tokens": 0,
                            "n_output_tokens": 50,
                            "cost_usd": 0.01,
                        },
                    },
                )
        return job_dir

    monkeypatch.setattr(cli, "check_harbor_version", lambda *a, **k: "0.28.0")
    monkeypatch.setattr(cli, "run_harbor_job", fake_harbor_run)

    run_dir = tmp_path / "ext-run"
    assert (
        cli.main(
            [
                "run",
                "--experiment",
                str(llm_exp),
                "--dataset",
                str(single_case_ds),
                "--snapshot",
                str(CRM_SNAPSHOT),
                "--prompts-dir",
                str(rejudge_prompts),
                "--out",
                str(run_dir),
            ]
        )
        == 0
    )
    assert read_json(run_dir / "source.json")["prompts_dir"] == str(rejudge_prompts.resolve())
    assert len(seen_judge_instructions) == 1
    assert "EXT_RUN_JUDGE_MARKER" in seen_judge_instructions[0]

    regrade_dir = tmp_path / "ext-regrade"
    assert cli.main(["grade", "--run", str(run_dir), "--rejudge", "--out", str(regrade_dir)]) == 0
    assert len(seen_judge_instructions) == 2
    assert "EXT_RUN_JUDGE_MARKER" in seen_judge_instructions[1]


def test_external_prompts_dir_rejects_missing_empty_and_symlinked_paths(tmp_path: Path) -> None:
    suite = SalesProcurement()

    with pytest.raises(ValueError, match="existing directory"):
        suite.set_prompts_dir(tmp_path / "does-not-exist")

    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    with pytest.raises(ValueError, match="no .md prompt templates"):
        suite.set_prompts_dir(empty_dir)

    real_dir = tmp_path / "real"
    real_dir.mkdir()
    real_md = real_dir / "candidate.md"
    real_md.write_text("Prompt {{payload}}\n", encoding="utf-8")

    sym_dir = tmp_path / "sym-dir"
    sym_dir.symlink_to(real_dir)
    with pytest.raises(ValueError, match="symlink"):
        suite.set_prompts_dir(sym_dir)

    dir_with_sym_file = tmp_path / "dir-sym-file"
    dir_with_sym_file.mkdir()
    (dir_with_sym_file / "candidate.md").symlink_to(real_md)
    with pytest.raises(ValueError, match="symlink"):
        suite.set_prompts_dir(dir_with_sym_file)

    # Validation helper also enforces symlink rejection.
    with pytest.raises(ValueError, match="symlink"):
        validate_suite(suite, prompts_dir=sym_dir)


def test_builtin_starter_prompts_are_thin_and_neutral() -> None:
    # Derive fixture-specific tokens directly from built-in smoke data rather than a static word list.
    crm_snap = read_json(CRM_SNAPSHOT)
    crm_ds = read_dataset(CRM_CASES)
    proc_ds = read_dataset(PROC_CASES)

    fixture_tokens: set[str] = set()
    for records in (crm_snap.get("records") or {}).values():
        for rec in records:
            fixture_tokens.add(rec["record_id"].casefold())
            vals = rec.get("values") or {}
            if isinstance(vals.get("name"), str):
                fixture_tokens.add(vals["name"].casefold())
            for attr in ("domains", "emails"):
                for item in vals.get(attr) or []:
                    fixture_tokens.add(str(item).casefold())
    for note in crm_snap.get("notes") or []:
        if isinstance(note.get("note_id"), str):
            fixture_tokens.add(note["note_id"].casefold())
    for case in proc_ds["cases"]:
        for field in case["expected"].get("fields", []):
            for src in field.get("disallowed_sources") or []:
                fixture_tokens.add(str(src).casefold())
    for kb_file in PROC_KB.glob("*.md"):
        fixture_tokens.add(kb_file.name.casefold())
    # Also ensure case-specific rule phrases from smoke fixtures aren't baked into starter prompts.
    for case in crm_ds["cases"]:
        fixture_tokens.add(case["id"].casefold())
    fixture_tokens.update({"cfo freeze", "signed amendment", "northstar", "redcedar", "brightline"})

    for suite_cls in (CrmSuite, SalesProcurement):
        suite = suite_cls()
        for name, text in suite.prompts.items():
            lowered = text.casefold()
            for token in sorted(fixture_tokens):
                assert token not in lowered, (
                    f"{suite_cls.workflow}/{name}.md should not hardcode fixture token {token!r}"
                )
