"""Tests for external prompt-directory overrides, revision hashing, symlink safety, and neutral starter prompts."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ops_evals import cli
from ops_evals.primitives import read_json, save_json
from ops_evals.suites.crm.suite import DEFAULT_CASES_PATH as CRM_CASES
from ops_evals.suites.crm.suite import DEFAULT_SNAPSHOT_PATH as CRM_SNAPSHOT
from ops_evals.suites.crm.suite import CrmSuite
from ops_evals.suites.sales_procurement.suite import DEFAULT_CASES_PATH as PROC_CASES
from ops_evals.suites.sales_procurement.suite import DEFAULT_KB_DIR as PROC_KB
from ops_evals.suites.sales_procurement.suite import SalesProcurement
from ops_evals.validation import validate_suite


def test_external_prompts_dir_overrides_partial_templates_and_changes_plan_digest(tmp_path: Path, capsys) -> None:
    ext_prompts = tmp_path / "private-prompts"
    ext_prompts.mkdir()
    (ext_prompts / "candidate.md").write_text(
        "PRIVATE_PROMPT_V1\n{{interface_instructions}}\n{{payload}}\n",
        encoding="utf-8",
    )

    # Partial override: candidate.md overridden, judge.md still falls back to built-in default.
    suite = CrmSuite()
    default_rev = suite.revisions()["workflow_revision"]
    suite.set_prompts_dir(ext_prompts)
    assert "PRIVATE_PROMPT_V1" in suite.prompts["candidate"]
    assert "judge" in suite.prompts
    v1_rev = suite.revisions()["workflow_revision"]
    assert v1_rev != default_rev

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
    spoilers = (
        "cfo freeze",
        "signed amendment",
        "slack speculation",
        "external alias",
        "brainstorming notes",
        "unapproved draft",
        "northstar",
        "acme.com",
    )
    for suite_cls in (CrmSuite, SalesProcurement):
        suite = suite_cls()
        for name, text in suite.prompts.items():
            lowered = text.casefold()
            for spoiler in spoilers:
                assert spoiler not in lowered, f"{suite_cls.workflow}/{name}.md should not telegraph {spoiler!r}"
