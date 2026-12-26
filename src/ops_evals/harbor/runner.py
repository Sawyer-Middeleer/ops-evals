"""Harbor 0.28.x CLI preflight and subprocess execution boundary."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from ..primitives import save_json
from .config import (
    ANTIGRAVITY_OAUTH_ADAPTER_DIR,
    ANTIGRAVITY_OAUTH_IMPORT_PATH,
    FORBIDDEN_HUB_FLAGS,
    antigravity_oauth_requested,
    compile_job_config,
)
from .types import HarborJobSpec

SEMVER_PATTERN = re.compile(r"\b(\d+)\.(\d+)\.(\d+)(?:[A-Za-z0-9.+-]*)?\b")
MIN_VERSION = (0, 28, 0)
MAX_EXCLUSIVE_VERSION = (0, 29, 0)


def check_harbor_version(harbor_bin: str = "harbor", *, run_proc=subprocess.run) -> str:
    """Verify that the installed Harbor CLI matches the supported 0.28.x contract."""
    completed = run_proc([harbor_bin, "--version"], capture_output=True, text=True, check=False)
    output = "\n".join(part for part in (completed.stdout, completed.stderr) if part)
    if completed.returncode != 0:
        raise RuntimeError(f"Harbor CLI check failed ({harbor_bin} --version): {output.strip()[:400]}")
    matches = SEMVER_PATTERN.findall(output)
    if not matches:
        raise RuntimeError(f"Unable to parse Harbor version from output: {output.strip()[:200]}")
    major, minor, patch = (int(part) for part in matches[-1])
    version_tuple = (major, minor, patch)
    version_str = f"{major}.{minor}.{patch}"
    if not (MIN_VERSION <= version_tuple < MAX_EXCLUSIVE_VERSION):
        raise RuntimeError(
            f"Unsupported Harbor version {version_str}; ops-evals requires >="
            f"{'.'.join(map(str, MIN_VERSION))},<{'.'.join(map(str, MAX_EXCLUSIVE_VERSION))}"
        )
    return version_str


def run_harbor_job(
    spec: HarborJobSpec,
    *,
    config_path: Path,
    log_path: Path,
    harbor_bin: str = "harbor",
    extra_env: dict[str, str] | None = None,
    extra_args: tuple[str, ...] = (),
    run_proc=subprocess.run,
) -> Path:
    """Compile a secret-free JobConfig and execute `harbor run` via subprocess."""
    for arg in extra_args:
        flag = arg.split("=", 1)[0]
        if flag in FORBIDDEN_HUB_FLAGS:
            raise ValueError(f"Harbor Hub / remote flag {flag!r} is forbidden in private evaluations")

    config = compile_job_config(spec)
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)

    if antigravity_oauth_requested(env):
        rewrote_agy = False
        for agent in config.get("agents") or ():
            if agent.get("name") == "antigravity-cli":
                agent.pop("name", None)
                agent["import_path"] = ANTIGRAVITY_OAUTH_IMPORT_PATH
                rewrote_agy = True
        if rewrote_agy:
            adapter_dir = str(ANTIGRAVITY_OAUTH_ADAPTER_DIR)
            existing_pythonpath = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = (
                f"{adapter_dir}{os.pathsep}{existing_pythonpath}" if existing_pythonpath else adapter_dir
            )

    save_json(config_path, config)
    spec.jobs_dir.mkdir(parents=True, exist_ok=True)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    command = [harbor_bin, "run", "--config", str(config_path), *extra_args]

    completed = run_proc(command, env=env, capture_output=True, text=True, check=False)
    combined = (completed.stdout or "") + ("\n--- STDERR ---\n" + completed.stderr if completed.stderr else "")
    log_path.write_text(combined, encoding="utf-8")

    job_dir = spec.jobs_dir / spec.job_name
    has_trial_results = job_dir.is_dir() and any(p.is_file() for p in job_dir.glob("*/result.json"))
    if completed.returncode != 0 and not has_trial_results:
        raise RuntimeError(
            f"Harbor job {spec.job_name!r} exited {completed.returncode} without writing trial results; see {log_path}"
        )
    return job_dir
