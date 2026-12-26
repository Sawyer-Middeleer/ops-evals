"""Tests for Antigravity CLI OAuth token-file adapter wiring in ops-evals."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from ops_evals.harbor import (
    ANTIGRAVITY_OAUTH_ADAPTER_DIR,
    ANTIGRAVITY_OAUTH_IMPORT_PATH,
    CompiledTask,
    HarborJobSpec,
    antigravity_oauth_requested,
    canonical_agent_signature,
    compile_agent_config,
    normalize_agent_identity,
    parse_job_results,
    run_harbor_job,
    validate_profile,
)


def _make_job_spec(tmp_path: Path, profile_dicts: list[dict]) -> HarborJobSpec:
    task_dir = tmp_path / "tasks" / "case-a"
    task_dir.mkdir(parents=True, exist_ok=True)
    return HarborJobSpec(
        job_name="agy-oauth-job",
        jobs_dir=tmp_path / "jobs",
        env_type="modal",
        tasks=(CompiledTask(case_id="case-a", task_name="case-a", task_dir=task_dir),),
        profiles=tuple(validate_profile(p) for p in profile_dicts),
        repetitions=1,
        concurrency=1,
        timeout_seconds=120,
    )


def test_antigravity_oauth_env_detection_and_signature_normalization() -> None:
    assert antigravity_oauth_requested({}) is False
    assert antigravity_oauth_requested({"AGY_FORCE_OAUTH": "false"}) is False
    assert antigravity_oauth_requested({"AGY_FORCE_OAUTH": "1"}) is True
    assert antigravity_oauth_requested({"AGY_OAUTH_TOKEN_PATH": "/tmp/tok"}) is True

    profile = validate_profile(
        {
            "id": "neon-high",
            "agent": "antigravity-cli",
            "model": "gemini/gemini-4-neon",
            "reasoning_effort": "high",
        }
    )
    compiled = compile_agent_config(profile)
    echoed_oauth = {
        **compiled,
        "name": None,
        "import_path": ANTIGRAVITY_OAUTH_IMPORT_PATH,
    }
    assert normalize_agent_identity(compiled) == "antigravity-cli"
    assert normalize_agent_identity(echoed_oauth) == "antigravity-cli"
    assert canonical_agent_signature(echoed_oauth) == canonical_agent_signature(compiled)


def test_runner_rewrites_antigravity_to_oauth_adapter_only_when_requested(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("AGY_OAUTH_TOKEN_PATH", raising=False)
    monkeypatch.delenv("AGY_FORCE_OAUTH", raising=False)
    monkeypatch.delenv("PYTHONPATH", raising=False)

    profiles = [
        {"id": "neon-high", "agent": "antigravity-cli", "model": "gemini/gemini-4-neon", "reasoning_effort": "high"},
        {"id": "codex-high", "agent": "codex", "model": "openai/gpt-6.3-astra", "reasoning_effort": "high"},
    ]
    spec = _make_job_spec(tmp_path, profiles)

    seen_envs: list[dict[str, str]] = []

    def fake_run(cmd, env=None, capture_output=True, text=True, check=False):
        seen_envs.append(dict(env or {}))
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    cfg_default = tmp_path / "default-job.json"
    run_harbor_job(spec, config_path=cfg_default, log_path=tmp_path / "default.log", run_proc=fake_run)
    default_payload = json.loads(cfg_default.read_text(encoding="utf-8"))
    assert default_payload["agents"][0]["name"] == "antigravity-cli"
    assert "import_path" not in default_payload["agents"][0]
    assert default_payload["agents"][1]["name"] == "codex"
    assert "PYTHONPATH" not in seen_envs[-1]

    cfg_oauth = tmp_path / "oauth-job.json"
    token_path = str(tmp_path / "secret-token")
    run_harbor_job(
        spec,
        config_path=cfg_oauth,
        log_path=tmp_path / "oauth.log",
        extra_env={"AGY_OAUTH_TOKEN_PATH": token_path, "PYTHONPATH": "/existing/path"},
        run_proc=fake_run,
    )
    oauth_raw = cfg_oauth.read_text(encoding="utf-8")
    assert token_path not in oauth_raw
    oauth_payload = json.loads(oauth_raw)
    assert "name" not in oauth_payload["agents"][0]
    assert oauth_payload["agents"][0]["import_path"] == ANTIGRAVITY_OAUTH_IMPORT_PATH
    assert oauth_payload["agents"][1]["name"] == "codex"
    assert "import_path" not in oauth_payload["agents"][1]
    assert seen_envs[-1]["PYTHONPATH"].split(os.pathsep) == [str(ANTIGRAVITY_OAUTH_ADAPTER_DIR), "/existing/path"]


def test_parser_maps_antigravity_oauth_result_back_to_profile(tmp_path: Path) -> None:
    profile = validate_profile(
        {
            "id": "neon-xhigh",
            "agent": "antigravity-cli",
            "model": "gemini/gemini-4-neon",
            "reasoning_effort": "xhigh",
        }
    )
    compiled = compile_agent_config(profile)
    job_dir = tmp_path / "job"
    trial_dir = job_dir / "t1"
    trial_dir.mkdir(parents=True)

    # Simulate Harbor echoing import_path + injected default kwargs (exercises both exact and fallback paths).
    echoed_exact = {**compiled, "name": None, "import_path": ANTIGRAVITY_OAUTH_IMPORT_PATH}
    (trial_dir / "result.json").write_text(
        json.dumps(
            {
                "task_name": "case-a",
                "trial_name": "t1",
                "config": {"task": {"path": "/tmp/tasks/case-a"}, "agent": echoed_exact},
            }
        ),
        encoding="utf-8",
    )
    records = parse_job_results(
        [{"trial_id": "tr-1", "case_id": "case-a", "profile_id": "neon-xhigh", "repetition": 1}],
        {"neon-xhigh": profile},
        job_dir,
        relative_root=tmp_path,
    )
    assert records[0].status == "completed"
    assert records[0].profile_id == "neon-xhigh"
    assert records[0].requested_effort == "xhigh"

    # Also test fallback matching when Harbor injects extra default kwargs.
    echoed_fallback = {
        **echoed_exact,
        "kwargs": {**compiled["kwargs"], "sandbox": None},
    }
    (trial_dir / "result.json").write_text(
        json.dumps(
            {
                "task_name": "case-a",
                "trial_name": "t1",
                "config": {"task": {"path": "/tmp/tasks/case-a"}, "agent": echoed_fallback},
            }
        ),
        encoding="utf-8",
    )
    records_fallback = parse_job_results(
        [{"trial_id": "tr-1", "case_id": "case-a", "profile_id": "neon-xhigh", "repetition": 1}],
        {"neon-xhigh": profile},
        job_dir,
        relative_root=tmp_path,
    )
    assert records_fallback[0].status == "completed"
    assert records_fallback[0].profile_id == "neon-xhigh"
