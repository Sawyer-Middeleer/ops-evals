"""Contract tests for Harbor 0.28.x config, task.toml MCP serialization, runner, and parser."""

from __future__ import annotations

import json
import shutil
import subprocess
import tomllib
from pathlib import Path

import jsonschema
import pytest

from ops_evals.harbor import (
    CompiledTask,
    HarborJobSpec,
    McpServerSpec,
    check_harbor_version,
    compile_agent_config,
    compile_job_config,
    parse_job_results,
    render_task_toml,
    run_harbor_job,
    validate_mcp_server,
    validate_profile,
    validate_profiles_bijective,
    validate_user_agent,
    write_task_files,
)
from ops_evals.suite import HARBOR_BASE_DOCKERFILE, JUDGE_DOCKERFILE, JUDGE_TOOL_DOCKERFILE, EvaluationSuite


def _find_harbor() -> str | None:
    found = shutil.which("harbor")
    if found:
        return found
    local = Path.home() / ".local" / "bin" / "harbor"
    return str(local) if local.is_file() else None


def test_validate_profile_effort_tags_secrets_and_skills():
    codex = validate_profile(
        {
            "id": "c1",
            "agent": "codex",
            "model": "openai/gpt-5.4",
            "reasoning_effort": "high",
            "skills": ["./skills/v1", "skills/shared"],
            "tags": {"skill": "v1", "tier": "high"},
        }
    )
    compiled = compile_agent_config(codex)
    assert compiled["kwargs"]["disable_web_search"] is True
    assert "tags" not in compiled

    for bad_remote in ("https://github.com/org/skill", "github.com/org/repo", "harbor/foo@1.0", "git@github.com:a/b"):
        with pytest.raises(ValueError, match="local paths"):
            validate_profile({"id": "c1", "agent": "codex", "model": "openai/gpt-5.4", "skills": [bad_remote]})

    with pytest.raises(ValueError, match="hermes"):
        validate_profile({"id": "h1", "agent": "hermes", "model": "openai/gpt-5.4", "reasoning_effort": "high"})

    with pytest.raises(ValueError, match="secret-bearing"):
        validate_profile({"id": "c2", "agent": "codex", "model": "openai/gpt-5.4", "env": {"OPENAI_API_KEY": "nope"}})

    with pytest.raises(ValueError, match="secret-bearing"):
        validate_profile({"id": "c3", "agent": "codex", "model": "openai/gpt-5.4", "tags": {"api_key": "nope"}})


def test_bijective_profiles_and_user_agent_preflight():
    p1 = validate_profile({"id": "p1", "agent": "codex", "model": "openai/gpt-5.4"})
    p2 = validate_profile({"id": "p2", "agent": "codex", "model": "openai/gpt-5.4"})
    with pytest.raises(ValueError, match="identical Harbor AgentConfig"):
        validate_profiles_bijective([p1, p2])

    hermes = validate_profile({"id": "h1", "agent": "hermes", "model": "openai/gpt-5.4"})
    with pytest.raises(ValueError, match="ACP-capable"):
        validate_user_agent({"agent": "claude-code", "model": "anthropic/claude-sonnet-4-6"}, [hermes])


def test_render_task_toml_and_live_harbor_schemas(tmp_path: Path):
    server = validate_mcp_server(
        McpServerSpec(
            name="crm",
            command="python3",
            args=("/opt/ops-evals/mcp/crm/server.py", "--db", "/var/lib/ops-evals-crm/state.sqlite3"),
        )
    )
    rendered = render_task_toml(agent_timeout_sec=180, verifier_timeout_sec=60, mcp_servers=(server,))
    parsed = tomllib.loads(rendered)
    assert parsed["schema_version"] == "1.4"
    assert parsed["agent"]["user"] == "opsagent"
    assert parsed["verifier"]["user"] == "root"
    assert parsed["environment"]["mcp_servers"] == [
        {
            "name": "crm",
            "transport": "stdio",
            "command": "python3",
            "args": ["/opt/ops-evals/mcp/crm/server.py", "--db", "/var/lib/ops-evals-crm/state.sqlite3"],
        }
    ]

    rendered_default_users = render_task_toml(agent_timeout_sec=60, agent_user=None, verifier_user=None)
    parsed_no_user = tomllib.loads(rendered_default_users)
    assert "user" not in parsed_no_user["agent"]
    assert "user" not in parsed_no_user["verifier"]

    with pytest.raises(ValueError, match="agent_user"):
        render_task_toml(agent_timeout_sec=60, agent_user="")

    with pytest.raises(ValueError, match="only local stdio"):
        validate_mcp_server(McpServerSpec(name="bad", command="python3", transport="sse"))

    task_dir = write_task_files(
        tmp_path / "case-1",
        task_toml=rendered.replace("\n", "\r\n"),
        instruction_md="Hello\r\n",
        dockerfile="FROM python:3.12-slim\r\n",
        test_sh="#!/usr/bin/env bash\r\necho ok\r\n",
    )
    assert b"\r" not in (task_dir / "task.toml").read_bytes()
    assert b"\r" not in (task_dir / "tests" / "test.sh").read_bytes()

    task = CompiledTask(case_id="case-1", task_name="case-1", task_dir=task_dir)
    codex = validate_profile(
        {"id": "codex-hi", "agent": "codex", "model": "openai/gpt-5.4", "reasoning_effort": "high"}
    )
    oracle = validate_profile({"id": "oracle", "agent": "oracle"})
    job_cfg = compile_job_config(
        HarborJobSpec(
            job_name="smoke",
            jobs_dir=tmp_path / "harbor-jobs",
            env_type="modal",
            tasks=(task,),
            profiles=(codex, oracle),
            repetitions=1,
            concurrency=2,
            timeout_seconds=120,
        )
    )
    assert job_cfg["environment"]["kwargs"]["app_name"] == "ops-evals"

    # Also verify compile_job_config with a valid ACP-capable user_agent validates against live Harbor schema.
    user_agent_spec = validate_user_agent(
        {"agent": "claude-code", "model": "anthropic/claude-sonnet-4-6"},
        [codex],
    )
    user_agent_cfg = compile_job_config(
        HarborJobSpec(
            job_name="smoke-ua",
            jobs_dir=tmp_path / "harbor-jobs",
            env_type="modal",
            tasks=(task,),
            profiles=(codex,),
            repetitions=1,
            concurrency=1,
            timeout_seconds=120,
            user_agent=user_agent_spec,
        )
    )
    assert user_agent_cfg["user_agent"]["agent"] == "claude-code"

    harbor_bin = _find_harbor()
    if harbor_bin is None:
        pytest.skip("harbor CLI not installed")
    job_schema = json.loads(
        subprocess.run([harbor_bin, "job", "schema"], capture_output=True, text=True, check=True).stdout
    )
    task_schema = json.loads(
        subprocess.run([harbor_bin, "task", "schema"], capture_output=True, text=True, check=True).stdout
    )
    assert list(jsonschema.Draft202012Validator(job_schema).iter_errors(job_cfg)) == []
    assert list(jsonschema.Draft202012Validator(job_schema).iter_errors(user_agent_cfg)) == []
    assert list(jsonschema.Draft202012Validator(task_schema).iter_errors(parsed)) == []


def test_runner_version_hub_guard_and_empty_dir_crash(tmp_path: Path):
    def _done(rc=0, stdout="", stderr=""):
        return subprocess.CompletedProcess(args=["harbor"], returncode=rc, stdout=stdout, stderr=stderr)

    assert check_harbor_version(run_proc=lambda *a, **k: _done(0, stdout="warn\n0.28.0\n")) == "0.28.0"
    with pytest.raises(RuntimeError, match="Unsupported Harbor version"):
        check_harbor_version(run_proc=lambda *a, **k: _done(0, stdout="0.29.0\n"))
    with pytest.raises(RuntimeError, match="Unsupported Harbor version"):
        check_harbor_version(run_proc=lambda *a, **k: _done(0, stdout="0.27.9\n"))

    task = CompiledTask(case_id="c1", task_name="c1", task_dir=tmp_path / "tasks" / "c1")
    profile = validate_profile({"id": "nop", "agent": "nop"})
    spec = HarborJobSpec(
        job_name="candidates",
        jobs_dir=tmp_path / "harbor-jobs",
        env_type="docker",
        tasks=(task,),
        profiles=(profile,),
        repetitions=1,
        concurrency=1,
        timeout_seconds=60,
    )
    with pytest.raises(ValueError, match="forbidden"):
        run_harbor_job(
            spec,
            config_path=tmp_path / "job.json",
            log_path=tmp_path / "run.log",
            extra_args=("--upload",),
            run_proc=lambda *a, **k: _done(0),
        )

    def crash_empty(cmd, *, env, **kw):
        (spec.jobs_dir / spec.job_name).mkdir(parents=True, exist_ok=True)
        return _done(1, stderr="auth error")

    with pytest.raises(RuntimeError, match="without writing trial results"):
        run_harbor_job(spec, config_path=tmp_path / "job.json", log_path=tmp_path / "run.log", run_proc=crash_empty)

    # Non-zero exit WITH partial trial result.json files must return job_dir so completed trials are preserved.
    def partial_exit(cmd, *, env, **kw):
        tdir = spec.jobs_dir / spec.job_name / "c1__nop"
        tdir.mkdir(parents=True, exist_ok=True)
        (tdir / "result.json").write_text('{"task_name": "c1"}\n', encoding="utf-8")
        return _done(1, stderr="one trial timed out")

    returned = run_harbor_job(
        spec, config_path=tmp_path / "job2.json", log_path=tmp_path / "run2.log", run_proc=partial_exit
    )
    assert returned == spec.jobs_dir / spec.job_name


def test_parser_disambiguates_same_basename_skills_and_blocks_symlinks(tmp_path: Path):
    p_v1 = validate_profile(
        {"id": "v1", "agent": "claude-code", "model": "anthropic/claude-sonnet-4-6", "skills": ["v1/managing-crm"]}
    )
    p_v2 = validate_profile(
        {"id": "v2", "agent": "claude-code", "model": "anthropic/claude-sonnet-4-6", "skills": ["v2/managing-crm"]}
    )
    job_dir = tmp_path / "harbor-jobs" / "candidates"
    outside = tmp_path / "secret.txt"
    outside.write_text("SECRET", encoding="utf-8")

    for name, resolved_skill in (("c1__a", "/abs/repo/v1/managing-crm"), ("c1__b", "/abs/repo/v2/managing-crm")):
        tdir = job_dir / name
        (tdir / "verifier").mkdir(parents=True)
        (tdir / "artifacts" / "verifier").mkdir(parents=True)
        # Agent-controlled spoof inside artifacts/verifier/ must be overridden by real verifier/ artifact.
        (tdir / "artifacts" / "verifier" / "trial-artifacts.json").write_text(
            '{"ok": false, "spoofed": true}\n', encoding="utf-8"
        )
        (tdir / "verifier" / "trial-artifacts.json").write_text('{"ok": true, "spoofed": false}\n', encoding="utf-8")
        (tdir / "artifacts" / "escape.txt").symlink_to(outside)
        agent_cfg = {
            "name": "claude-code",
            "model_name": "anthropic/claude-sonnet-4-6",
            "skills": [resolved_skill],
            "kwargs": {"disable_web_search": True, "harbor_default": True},
            "env": {},
        }
        (tdir / "result.json").write_text(
            json.dumps(
                {
                    "task_name": "case-a",
                    "trial_name": name,
                    "config": {"task": {"path": "/tmp/tasks/case-a"}, "agent": agent_cfg},
                    "agent_result": {
                        "n_input_tokens": 500,
                        "n_cache_tokens": 100,
                        "n_output_tokens": 50,
                        "cost_usd": 0.01,
                    },
                    "verifier_result": {"rewards": {"ok": 1.0}},
                    "started_at": "2026-12-19T00:00:00Z",
                    "finished_at": "2026-12-19T00:00:05Z",
                }
            ),
            encoding="utf-8",
        )

    plan_trials = [
        {"trial_id": "t-v1", "case_id": "case-a", "profile_id": "v1", "repetition": 1},
        {"trial_id": "t-v2", "case_id": "case-a", "profile_id": "v2", "repetition": 1},
    ]
    records = parse_job_results(plan_trials, {"v1": p_v1, "v2": p_v2}, job_dir, relative_root=tmp_path)
    by_id = {r.trial_id: r for r in records}
    assert by_id["t-v1"].profile_id == "v1"
    assert by_id["t-v2"].profile_id == "v2"
    assert "escape.txt" not in by_id["t-v1"].artifacts
    assert "verifier/trial-artifacts.json" in by_id["t-v1"].artifacts
    indexed_payload = json.loads(
        Path(by_id["t-v1"].artifacts["verifier/trial-artifacts.json"]["path"]).read_text(encoding="utf-8")
    )
    assert indexed_payload == {"ok": True, "spoofed": False}

    # Unplanned extra trial in job_dir must raise ValueError.
    extra = job_dir / "c1__extra"
    extra.mkdir(parents=True)
    (extra / "result.json").write_text(
        json.dumps(
            {
                "task_name": "case-unplanned",
                "trial_name": "c1__extra",
                "config": {"task": {"path": "/tmp/tasks/case-unplanned"}, "agent": compile_agent_config(p_v1)},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unplanned"):
        parse_job_results(plan_trials, {"v1": p_v1, "v2": p_v2}, job_dir, relative_root=tmp_path)


def test_non_root_dockerfiles_and_parser_failure_classification_and_trajectory_safety(tmp_path: Path):
    assert "groupadd --gid 10001 opsagent" in HARBOR_BASE_DOCKERFILE
    assert "useradd --uid 10001 --gid 10001 --create-home --shell /bin/bash opsagent" in HARBOR_BASE_DOCKERFILE
    assert "chown -R opsagent:opsagent /workspace /output /var/log/ops-evals-mcp" in HARBOR_BASE_DOCKERFILE
    for df in (JUDGE_DOCKERFILE, JUDGE_TOOL_DOCKERFILE):
        assert "chmod -R a+rX,a-w" in df
        assert df.rstrip().endswith("USER opsagent\nWORKDIR /workspace")

    p_high = validate_profile({"id": "c-high", "agent": "codex", "model": "openai/gpt-5.4", "reasoning_effort": "high"})
    p_low = validate_profile({"id": "c-low", "agent": "codex", "model": "openai/gpt-5.4", "reasoning_effort": "low"})
    job_dir = tmp_path / "harbor-jobs" / "candidates"
    outside_traj = tmp_path / "outside-trajectory.json"
    outside_traj.write_text('{"steps": []}\n', encoding="utf-8")

    # 1) Valid trajectory + EnvironmentStartTimeoutError (must be infra_error, status=failed)
    t1 = job_dir / "t1"
    (t1 / "agent").mkdir(parents=True)
    (t1 / "agent" / "trajectory.json").write_text(
        json.dumps(
            {
                "schema_version": "ATIF-v1.7",
                "steps": [
                    {
                        "step_id": 1,
                        "source": "agent",
                        "reasoning_effort": "high",
                        "reasoning_content": "checking state",
                        "message": "ok",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (t1 / "result.json").write_text(
        json.dumps(
            {
                "task_name": "case-a",
                "trial_name": "t1",
                "config": {"task": {"path": "/tmp/tasks/case-a"}, "agent": compile_agent_config(p_high)},
                "exception_info": {"exception_type": "EnvironmentStartTimeoutError"},
            }
        ),
        encoding="utf-8",
    )

    # 2) Symlinked trajectory.json + AgentTimeoutError (must be timeout)
    t2 = job_dir / "t2"
    (t2 / "agent").mkdir(parents=True)
    (t2 / "agent" / "trajectory.json").symlink_to(outside_traj)
    (t2 / "result.json").write_text(
        json.dumps(
            {
                "task_name": "case-a",
                "trial_name": "t2",
                "config": {"task": {"path": "/tmp/tasks/case-a"}, "agent": compile_agent_config(p_low)},
                "exception_info": {"exception_type": "AgentTimeoutError"},
            }
        ),
        encoding="utf-8",
    )

    # 3) Missing trial + NonZeroAgentExitCodeError (agent_error)
    p_err = validate_profile(
        {"id": "c-err", "agent": "claude-code", "model": "anthropic/claude-sonnet-4-6", "reasoning_effort": "medium"}
    )
    t3 = job_dir / "t3"
    t3.mkdir(parents=True)
    (t3 / "result.json").write_text(
        json.dumps(
            {
                "task_name": "case-a",
                "trial_name": "t3",
                "config": {"task": {"path": "/tmp/tasks/case-a"}, "agent": compile_agent_config(p_err)},
                "exception_info": {"exception_type": "NonZeroAgentExitCodeError"},
            }
        ),
        encoding="utf-8",
    )

    p_missing = validate_profile({"id": "c-miss", "agent": "nop"})
    plan_trials = [
        {"trial_id": "tr-1", "case_id": "case-a", "profile_id": "c-high", "repetition": 1},
        {"trial_id": "tr-2", "case_id": "case-a", "profile_id": "c-low", "repetition": 1},
        {"trial_id": "tr-3", "case_id": "case-a", "profile_id": "c-err", "repetition": 1},
        {"trial_id": "tr-4", "case_id": "case-a", "profile_id": "c-miss", "repetition": 1},
    ]
    records = parse_job_results(
        plan_trials,
        {"c-high": p_high, "c-low": p_low, "c-err": p_err, "c-miss": p_missing},
        job_dir,
        relative_root=tmp_path,
    )
    by_id = {r.trial_id: r for r in records}

    assert by_id["tr-1"].status == "failed"
    assert by_id["tr-1"].failure_category == "infra_error"
    assert by_id["tr-1"].requested_effort == "high"
    assert by_id["tr-1"].observed_effort == "high"
    assert by_id["tr-1"].trace_summary is not None
    assert by_id["tr-1"].trace_summary["available"] is True

    assert by_id["tr-2"].status == "timeout"
    assert by_id["tr-2"].failure_category == "timeout"
    assert by_id["tr-2"].trajectory_path is None
    assert by_id["tr-2"].trace_summary is None

    assert by_id["tr-3"].status == "failed"
    assert by_id["tr-3"].failure_category == "agent_error"

    assert by_id["tr-4"].status == "failed"
    assert by_id["tr-4"].failure == "harbor_trial_missing"
    assert by_id["tr-4"].failure_category == "infra_error"

    class _Dummy(EvaluationSuite):
        workflow = "dummy"
        prompt_dir = tmp_path

    (tmp_path / "candidate.md").write_text("Intro {{interface_instructions}}\nPayload: {{payload}}\n", encoding="utf-8")
    dummy = _Dummy()
    # Single-pass prompt rendering must NOT expand {{interface_instructions}} embedded inside case payload JSON.
    rendered = dummy.render_prompt(
        "candidate",
        {"note": "literal {{interface_instructions}} inside data"},
        replacements={"interface_instructions": "REAL_INSTRUCTIONS"},
    )
    assert "Intro REAL_INSTRUCTIONS" in rendered
    assert "literal {{interface_instructions}} inside data" in rendered

    extracted = dummy.extract_trial_artifacts({"id": "case-a"}, by_id["tr-1"])
    assert extracted["failure_category"] == "infra_error"
    assert extracted["requested_effort"] == "high"
    assert extracted["observed_effort"] == "high"
    assert extracted["trace_summary"]["agent_step_count"] == 1
