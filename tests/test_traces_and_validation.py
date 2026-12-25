"""Tests for ATIF trajectory inspection (traces.py) and suite-agnostic validation (validation.py + CLI)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ops_evals import cli
from ops_evals.harbor import CompiledTask, render_task_toml, write_task_files
from ops_evals.primitives import digest, save_json
from ops_evals.registry import InterfaceRegistry, SuiteRegistry
from ops_evals.suite import HARBOR_BASE_DOCKERFILE, EvaluationSuite
from ops_evals.traces import inspect_trajectory
from ops_evals.validation import validate_suite


def test_inspect_trajectory_errors_loops_efforts_and_symlink_safety(tmp_path: Path):
    assert inspect_trajectory(None)["available"] is False
    assert inspect_trajectory(tmp_path / "missing.json")["available"] is False

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not-json", encoding="utf-8")
    assert inspect_trajectory(bad_json)["available"] is False

    no_steps = tmp_path / "nosteps.json"
    no_steps.write_text('{"schema_version": "ATIF-v1.7"}', encoding="utf-8")
    assert inspect_trajectory(no_steps)["available"] is False

    # Symlink containment check: symlinked file and symlinked parent must be rejected.
    outside = tmp_path / "outside.json"
    outside.write_text('{"steps": []}', encoding="utf-8")
    agent_dir = tmp_path / "trial" / "agent"
    agent_dir.mkdir(parents=True)
    link_traj = agent_dir / "trajectory.json"
    link_traj.symlink_to(outside)
    assert inspect_trajectory(link_traj, containment_root=agent_dir)["available"] is False

    # Symlinked agent/ directory or intermediate symlink under containment root must be rejected.
    real_dir = tmp_path / "real_agent"
    real_dir.mkdir()
    (real_dir / "trajectory.json").write_text('{"steps": []}', encoding="utf-8")
    link_agent_dir = tmp_path / "linked_agent"
    link_agent_dir.symlink_to(real_dir)
    assert inspect_trajectory(link_agent_dir / "trajectory.json", containment_root=link_agent_dir)["available"] is False

    sub_real = agent_dir / "real_sub"
    sub_real.mkdir()
    (sub_real / "trajectory.json").write_text('{"steps": []}', encoding="utf-8")
    sub_link = agent_dir / "link_sub"
    sub_link.symlink_to(sub_real)
    assert inspect_trajectory(sub_link / "trajectory.json", containment_root=agent_dir)["available"] is False

    # Valid ATIF trajectory exercising all 3 error markers, loops, efforts, and reasoning_content.
    valid_traj = tmp_path / "good" / "trajectory.json"
    valid_traj.parent.mkdir(parents=True)
    valid_traj.write_text(
        json.dumps(
            {
                "schema_version": "ATIF-v1.7",
                "agent": {"name": "codex", "version": "1.0", "extra": {"reasoning_effort": "medium"}},
                "steps": [
                    {
                        "step_id": 1,
                        "source": "user",
                        "message": "Check CRM",
                    },
                    {
                        "step_id": 2,
                        "source": "agent",
                        "reasoning_effort": "high",
                        "reasoning_content": "Searching company first",
                        "message": "Calling search",
                        "tool_calls": [
                            {"tool_call_id": "c1", "function_name": "search_records", "arguments": {"q": "acme"}},
                            {"tool_call_id": "c2", "function_name": "search_records", "arguments": {"q": "acme"}},
                            {"tool_call_id": "c3", "function_name": "search_records", "arguments": {"q": "acme"}},
                        ],
                        "observation": {
                            "results": [
                                {"source_call_id": "c1", "content": "err", "is_error": True},
                                {"source_call_id": "c2", "content": "err", "extra": {"is_error": True}},
                                {"source_call_id": "c3", "content": "err", "extra": {"tool_result_is_error": True}},
                            ]
                        },
                    },
                    {
                        "step_id": 3,
                        "source": "agent",
                        "reasoning_effort": "high",
                        "message": "Distinct reads are not loops, but 4 non-consecutive identical reads are",
                        "tool_calls": [
                            {"tool_call_id": "r1", "function_name": "read_file", "arguments": {"path": "a.md"}},
                            {"tool_call_id": "r2", "function_name": "get_record", "arguments": {"id": "1"}},
                            {"tool_call_id": "r3", "function_name": "read_file", "arguments": {"path": "a.md"}},
                            {"tool_call_id": "r4", "function_name": "read_file", "arguments": {"path": "b.md"}},
                            {"tool_call_id": "r5", "function_name": "read_file", "arguments": {"path": "a.md"}},
                            {"tool_call_id": "r6", "function_name": "read_file", "arguments": {"path": "c.md"}},
                            {"tool_call_id": "r7", "function_name": "read_file", "arguments": {"path": "a.md"}},
                            {"tool_call_id": "r8", "function_name": "read_file", "arguments": {"path": "d.md"}},
                        ],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    summary = inspect_trajectory(valid_traj, containment_root=valid_traj.parent)
    assert summary["available"] is True
    assert summary["step_count"] == 3
    assert summary["agent_step_count"] == 2
    assert summary["tool_call_count"] == 11
    assert summary["tool_error_count"] == 3
    assert summary["observed_efforts"] == ["medium", "high"]
    assert summary["has_reasoning_content"] is True

    loops = {item["function_name"]: item for item in summary["repeated_tool_loops"]}
    assert set(loops) == {"search_records", "read_file"}
    assert loops["search_records"]["max_consecutive"] == 3
    assert loops["search_records"]["error_count"] == 3
    assert loops["read_file"]["total_count"] == 4
    assert loops["read_file"]["max_consecutive"] == 1


def test_inspect_trajectory_mixed_resolved_and_relative_containment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Create an explicit symlinked ancestor above trial_dir so unresolved != resolved on every OS.
    real_root = tmp_path / "real_root"
    trial_dir = real_root / "trial"
    agent_dir = trial_dir / "agent"
    sub_dir = agent_dir / "nested"
    sub_dir.mkdir(parents=True)
    traj = sub_dir / "trajectory.json"
    traj.write_text(
        json.dumps({"schema_version": "ATIF-v1.7", "steps": [{"step_id": 1, "source": "agent", "message": "ok"}]}),
        encoding="utf-8",
    )
    alias_root = tmp_path / "alias_root"
    alias_root.symlink_to(real_root)
    alias_agent = alias_root / "trial" / "agent"
    alias_traj = alias_agent / "nested" / "trajectory.json"
    assert str(alias_agent) != str(alias_agent.resolve())

    # 1) Resolved containment_root + unresolved path through symlinked ancestor above root.
    summary_unresolved = inspect_trajectory(alias_traj, containment_root=alias_agent.resolve())
    assert summary_unresolved["available"] is True
    assert summary_unresolved["step_count"] == 1

    # 2) Unresolved containment_root (through symlinked ancestor) + resolved path.
    summary_resolved = inspect_trajectory(alias_traj.resolve(), containment_root=alias_agent)
    assert summary_resolved["available"] is True

    # 3) Resolved containment_root + relative path.
    monkeypatch.chdir(alias_root / "trial")
    summary_rel = inspect_trajectory(Path("agent/nested/trajectory.json"), containment_root=agent_dir.resolve())
    assert summary_rel["available"] is True

    # 4) Symlinked agent/ or symlinked trajectory.json still fails closed even with mixed resolution.
    outside = tmp_path / "outside.json"
    outside.write_text('{"steps": []}', encoding="utf-8")
    link_traj = agent_dir / "link.json"
    link_traj.symlink_to(outside)
    assert inspect_trajectory(Path("agent/link.json"), containment_root=agent_dir.resolve())["available"] is False

    linked_agent = trial_dir / "linked_agent"
    linked_agent.symlink_to(agent_dir.resolve())
    assert (
        inspect_trajectory(Path("linked_agent/nested/trajectory.json"), containment_root=linked_agent.resolve())[
            "available"
        ]
        is False
    )
    assert (
        inspect_trajectory(Path("linked_agent/nested/trajectory.json"), containment_root=linked_agent)["available"]
        is False
    )


def _make_validatable_suite(
    base_dir: Path,
    *,
    leak_in_instruction: str | None = None,
    leak_in_env: str | None = None,
    oracle_passes: bool = True,
    oracle_deterministic: bool = True,
    nop_passes: bool = False,
):
    dataset_path = base_dir / "cases.json"
    snapshot_path = base_dir / "snapshot.json"
    prompt_dir = base_dir / "prompts"
    prompt_dir.mkdir(parents=True, exist_ok=True)
    (prompt_dir / "candidate.md").write_text("Task: {{payload}}\n", encoding="utf-8")
    save_json(snapshot_path, {"ok": True})
    save_json(
        dataset_path,
        {
            "schema_version": 2,
            "id": "val-ds",
            "split": "dev",
            "cases": [
                {
                    "id": "case-1",
                    "task_kind": "regression",
                    "input": {"prompt": "Answer cleanly"},
                    "expected": {"answer": "42", "should_abstain": False},
                }
            ],
        },
    )

    counter = {"n": 0}

    class _TestSuite(EvaluationSuite):
        workflow = "val-suite"
        source_dir = base_dir
        prompt_dir = base_dir / "prompts"
        interfaces = ("local-files",)
        default_interface = "local-files"
        supports_oracle = True

        @classmethod
        def default_dataset_path(cls) -> Path:
            return dataset_path

        @classmethod
        def default_snapshot_path(cls) -> Path:
            return snapshot_path

        def prepare(self, dataset: dict, snapshot: Path | None) -> dict:
            assert snapshot is not None and snapshot.is_file()
            return {"digest": digest({"cases": [c["id"] for c in dataset["cases"]]})}

        def compile_candidate_task(
            self,
            case: dict,
            dataset: dict,
            snapshot: Path | None,
            task_dir: Path,
            *,
            timeout_seconds: int,
            include_oracle: bool = False,
            interface=None,
        ) -> CompiledTask:
            del dataset, snapshot, interface
            instruction = f"Solve {case['input']['prompt']}\n"
            if leak_in_instruction:
                instruction += f"LEAK: {leak_in_instruction}\n"
            extra = {"environment/data.txt": f"LEAK: {leak_in_env}\n" if leak_in_env else "clean\n"}
            # solution/solve.sh MAY contain oracle labels and must NOT trigger leakage failure.
            solve_sh = "#!/usr/bin/env bash\n# oracle_submission should_abstain\necho 42\n" if include_oracle else None
            write_task_files(
                task_dir,
                task_toml=render_task_toml(agent_timeout_sec=timeout_seconds),
                instruction_md=instruction,
                dockerfile=HARBOR_BASE_DOCKERFILE + "USER opsagent\nWORKDIR /workspace\n",
                test_sh="#!/usr/bin/env bash\necho ok\n",
                solve_sh=solve_sh,
                extra_files=extra,
            )
            return CompiledTask(case_id=case["id"], task_name=task_dir.name, task_dir=task_dir)

        def simulate_oracle(self, case: dict, dataset: dict, snapshot: Path | None, *, interface=None) -> dict:
            del dataset, snapshot, interface
            counter["n"] += 1
            answer = case["expected"]["answer"] if oracle_passes else "wrong"
            if not oracle_deterministic and counter["n"] % 2 == 0:
                answer = answer + "-alt"
            return {
                "trial_id": f"oracle-{case['id']}",
                "case_id": case["id"],
                "status": "completed",
                "output": {"answer": answer},
            }

        def grade_trial(self, case: dict, result: dict, snapshot: Path | None, dataset: dict) -> dict:
            del snapshot, dataset
            if nop_passes and result.get("output") is None:
                return {
                    "trial_id": result["trial_id"],
                    "kind": "deterministic",
                    "status": "graded",
                    "passed": True,
                    "checks": {"ok": True},
                }
            out = result.get("output") or {}
            ok = result.get("status") == "completed" and out.get("answer") == case["expected"]["answer"]
            return {
                "trial_id": result["trial_id"],
                "kind": "deterministic",
                "status": "graded",
                "passed": ok,
                "checks": {"ok": ok},
            }

    return _TestSuite


def test_validate_suite_and_cli_validate_invariants(tmp_path: Path, capsys):
    ok_cls = _make_validatable_suite(tmp_path / "ok")
    report = validate_suite(ok_cls())
    assert report["passed"] is True
    assert report["case_count"] == 1
    assert report["failures"] == []

    sreg = SuiteRegistry()
    sreg.register(ok_cls)
    assert cli.main(["validate", "--workflow", "val-suite"], suites=sreg, interfaces=InterfaceRegistry()) == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["passed"] is True

    # Unsupported interface fails with exit code 1.
    assert (
        cli.main(
            ["validate", "--workflow", "val-suite", "--interface", "drive"],
            suites=sreg,
            interfaces=InterfaceRegistry(),
        )
        == 1
    )

    # Leakage in instruction.md or environment/ fails validation & CLI exits non-zero (hardcoded contract list).
    expected_leak_keys = (
        "oracle_submission",
        "oracle_report",
        "oracle_mcp_calls",
        "allowed_scope",
        "disallowed_sources",
        "should_abstain",
    )
    for key in expected_leak_keys:
        leak_cls = _make_validatable_suite(tmp_path / f"leak-inst-{key}", leak_in_instruction=key)
        leak_rep = validate_suite(leak_cls())
        assert leak_rep["passed"] is False
        assert leak_rep["failures"][0]["check"] == "zero_leakage"

    env_leak_cls = _make_validatable_suite(tmp_path / "leak-env", leak_in_env="oracle_report")
    sreg_leak = SuiteRegistry()
    sreg_leak.register(env_leak_cls)
    assert cli.main(["validate", "--workflow", "val-suite"], suites=sreg_leak, interfaces=InterfaceRegistry()) == 1
    leak_cli_out = json.loads(capsys.readouterr().out)
    assert leak_cli_out["passed"] is False

    # Symlink inside compiled environment/ must fail validation.
    outside_secret = tmp_path / "outside-secret.txt"
    outside_secret.write_text("secret\n", encoding="utf-8")

    class _SymlinkEnvSuite(ok_cls):
        def compile_candidate_task(self, case, dataset, snapshot, task_dir, **kw):
            compiled = super().compile_candidate_task(case, dataset, snapshot, task_dir, **kw)
            (task_dir / "environment" / "escape.txt").symlink_to(outside_secret)
            return compiled

    sym_rep = validate_suite(_SymlinkEnvSuite())
    assert sym_rep["passed"] is False
    assert any(
        f["check"] == "zero_leakage" and any(lk["key"] == "symlink_denied" for lk in f["leaks"])
        for f in sym_rep["failures"]
    )

    # Oracle failing fails validation with oracle_passed check.
    bad_oracle = _make_validatable_suite(tmp_path / "bad-oracle", oracle_passes=False)
    bad_oracle_rep = validate_suite(bad_oracle())
    assert bad_oracle_rep["passed"] is False
    assert bad_oracle_rep["failures"][0]["check"] == "oracle_passed"

    # Non-deterministic oracle fails validation.
    nondet_oracle = _make_validatable_suite(tmp_path / "nondet-oracle", oracle_deterministic=False)
    nondet_rep = validate_suite(nondet_oracle())
    assert nondet_rep["passed"] is False
    assert any(f["check"] == "oracle_deterministic" for f in nondet_rep["failures"])

    # Nop passing fails validation.
    bad_nop = _make_validatable_suite(tmp_path / "bad-nop", nop_passes=True)
    nop_rep = validate_suite(bad_nop())
    assert nop_rep["passed"] is False
    assert any(f["check"] == "nop_failed" for f in nop_rep["failures"])
