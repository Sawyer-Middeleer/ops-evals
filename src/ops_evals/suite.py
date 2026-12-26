"""Harbor-native EvaluationSuite base contract with package-root-safe revision hashing."""

from __future__ import annotations

import hashlib
import json
import re
from functools import cached_property
from pathlib import Path
from typing import Any, ClassVar

from .grading import deterministic_grade, judge_request
from .harbor import CompiledTask, HarborTrialRecord, render_task_toml, write_task_files
from .path_safety import copy_permitted_tree, linked
from .primitives import digest, read_json

ENGINE_ROOT = Path(__file__).resolve().parent

# Shared byte-identical base image layer cached across tasks so built-in Harbor CLI harnesses
# (codex, claude-code, antigravity-cli, hermes) and Drive/local-files doc readers have curl, git,
# ripgrep, Node 22, pypdf, poppler-utils, antiword, and tesseract-ocr ready.
HARBOR_BASE_DOCKERFILE = """FROM python:3.12-slim
RUN apt-get update \\
 && apt-get install -y --no-install-recommends \\
    antiword bash ca-certificates curl git poppler-utils ripgrep tesseract-ocr \\
 && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \\
 && apt-get install -y --no-install-recommends nodejs \\
 && pip install --no-cache-dir "pypdf>=5,<7" \\
 && rm -rf /var/lib/apt/lists/* \\
 && groupadd --gid 10001 opsagent \\
 && useradd --uid 10001 --gid 10001 --create-home --shell /bin/bash opsagent \\
 && mkdir -p /workspace /output /var/log/ops-evals-mcp \\
 && chown -R opsagent:opsagent /workspace /output /var/log/ops-evals-mcp
"""

JUDGE_DOCKERFILE = (
    HARBOR_BASE_DOCKERFILE
    + """COPY evidence /evidence
RUN chown -R root:root /evidence && chmod -R a+rX,a-w /evidence \\
 && mkdir -p /workspace /output && chown -R opsagent:opsagent /workspace /output
USER opsagent
WORKDIR /workspace
"""
)

JUDGE_TOOL_DOCKERFILE = (
    HARBOR_BASE_DOCKERFILE
    + """COPY evidence /evidence
COPY kb /kb
RUN chown -R root:root /evidence /kb && chmod -R a+rX,a-w /evidence /kb \\
 && mkdir -p /workspace /output && chown -R opsagent:opsagent /workspace /output
USER opsagent
WORKDIR /workspace
"""
)

JUDGE_TEST_SH = """#!/usr/bin/env bash
set -euo pipefail
mkdir -p /logs/verifier
python3 - <<'PY'
import json, pathlib
out = pathlib.Path("/output/judgment.json")
present = out.is_file()
parsed = None
valid = False
error = None
if present:
    raw = out.read_text(encoding="utf-8", errors="replace")
    try:
        parsed = json.loads(raw)
        valid = isinstance(parsed, dict)
    except Exception as exc:
        error = str(exc)
else:
    raw = None
payload = {"present": present, "valid_json": valid, "output": parsed, "raw": raw, "error": error}
pathlib.Path("/logs/verifier/trial-artifacts.json").write_text(
    json.dumps(payload, sort_keys=True) + "\\n",
    encoding="utf-8",
)
pathlib.Path("/logs/verifier/reward.json").write_text(
    json.dumps({"output_present": 1.0 if present else 0.0, "json_valid": 1.0 if valid else 0.0}) + "\\n",
    encoding="utf-8",
)
PY
"""


def _hash_py_tree(root: Path, prefix: str, *, exclude_dirs: frozenset[str] = frozenset()) -> dict[str, str]:
    hashed: dict[str, str] = {}
    root = Path(root).resolve()
    if not root.is_dir():
        return hashed
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if any(part in exclude_dirs or part == "__pycache__" for part in rel.parts):
            continue
        hashed[f"{prefix}:{rel.as_posix()}"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashed


class EvaluationSuite:
    """Base hook contract for Harbor-backed workflow evaluation suites."""

    workflow: ClassVar[str]
    source_dir: ClassVar[Path]
    prompt_dir: ClassVar[Path]
    interfaces: ClassVar[tuple[str, ...]] = ("local-files",)
    default_interface: ClassVar[str] = "local-files"
    supports_oracle: ClassVar[bool] = False
    supports_user_agent: ClassVar[bool] = False
    default_judge: ClassVar[str] = "deterministic"
    judge_dimensions: ClassVar[tuple[str, ...]] = ()
    dataset_fields: ClassVar[tuple[str, ...]] = ()
    _prompts_override_dir: Path | None = None

    def set_prompts_dir(self, prompts_dir: Path | None) -> None:
        """Override built-in starter prompts with an external directory of `.md` prompt templates."""
        self.__dict__.pop("prompts", None)
        if prompts_dir is None:
            self._prompts_override_dir = None
            return
        raw = Path(prompts_dir)
        if linked(raw):
            raise ValueError(f"prompts_dir must not be a symlink: {raw}")
        if not raw.is_dir():
            raise ValueError(f"prompts_dir must be an existing directory: {raw}")
        md_files = sorted(raw.glob("*.md"))
        if not md_files:
            raise ValueError(f"prompts_dir contains no .md prompt templates: {raw}")
        for md in md_files:
            if linked(md):
                raise ValueError(f"Prompt template must not be a symlink: {md}")
        self._prompts_override_dir = raw.resolve()

    @cached_property
    def prompts(self) -> dict[str, str]:
        loaded: dict[str, str] = {}
        if self.prompt_dir.is_dir():
            for path in sorted(self.prompt_dir.glob("*.md")):
                if not linked(path):
                    loaded[path.stem] = path.read_text(encoding="utf-8")
        override = self._prompts_override_dir
        if override is not None:
            for path in sorted(override.glob("*.md")):
                if linked(path):
                    raise ValueError(f"Prompt template must not be a symlink: {path}")
                loaded[path.stem] = path.read_text(encoding="utf-8")
        return loaded

    def render_prompt(self, name: str, payload: dict, *, replacements: dict[str, str] | None = None) -> str:
        template = self.prompts[name]
        if template.count("{{payload}}") != 1:
            raise ValueError(f"{name} prompt requires exactly one payload placeholder")
        mapping: dict[str, str] = {"{{payload}}": json.dumps(payload, ensure_ascii=False, allow_nan=False)}
        for key, value in (replacements or {}).items():
            mapping["{{" + key + "}}"] = value
        pattern = re.compile("|".join(re.escape(token) for token in mapping))
        return pattern.sub(lambda match: mapping[match.group(0)], template)

    def revisions(self, harbor_version: str = "0.28.x", *, interface: Any = None) -> dict[str, str]:
        """Compute content-addressed revisions safely across installed external distributions."""
        sources: dict[str, str] = {}
        sources.update(_hash_py_tree(ENGINE_ROOT, "engine", exclude_dirs=frozenset({"suites", "interfaces"})))
        sources.update(_hash_py_tree(self.source_dir, f"suite/{self.workflow}"))
        if interface is not None and getattr(interface, "source_dir", None) is not None:
            sources.update(_hash_py_tree(interface.source_dir, f"interface/{interface.id}"))
        revision = digest({"sources": sources, "prompts": self.prompts, "harbor_version": harbor_version})
        return {
            "runner": "harbor",
            "harbor_version": harbor_version,
            "workflow_revision": revision,
            "grader_revision": revision,
        }

    @classmethod
    def default_dataset_path(cls) -> Path | None:
        return None

    @classmethod
    def default_snapshot_path(cls) -> Path | None:
        return None

    def snapshot(self, source: Path, revision: str, out: Path) -> dict:
        raise ValueError(f"{self.workflow} does not export snapshots")

    def prepare(self, dataset: dict, snapshot: Path | None) -> dict:
        if snapshot is not None:
            raise ValueError(f"{self.workflow} does not use a snapshot")
        return {"digest": digest({})}

    def verify(self, snapshot: Path | None, manifest: dict, expected: str | None = None) -> str:
        fingerprint = self.prepare({}, snapshot)["digest"]
        if manifest["digest"] != fingerprint or expected not in (None, fingerprint):
            raise ValueError("Frozen input identity changed")
        return fingerprint

    def compile_candidate_task(
        self,
        case: dict,
        dataset: dict,
        snapshot: Path | None,
        task_dir: Path,
        *,
        timeout_seconds: int,
        include_oracle: bool = False,
        interface: Any = None,
    ) -> CompiledTask:
        raise NotImplementedError

    def simulate_oracle(
        self,
        case: dict,
        dataset: dict,
        snapshot: Path | None,
        *,
        interface: Any = None,
    ) -> dict[str, Any]:
        del case, dataset, snapshot, interface
        raise NotImplementedError(f"{self.workflow} does not implement simulate_oracle")

    def simulate_nop(
        self,
        case: dict,
        dataset: dict,
        snapshot: Path | None,
        *,
        interface: Any = None,
    ) -> dict[str, Any]:
        del dataset, snapshot, interface
        return {
            "trial_id": f"nop-{case['id']}",
            "case_id": case["id"],
            "status": "completed",
            "output": None,
        }

    def extract_trial_artifacts(
        self, case: dict, record: HarborTrialRecord, *, interface: Any = None
    ) -> dict[str, Any]:
        """Merge Harbor execution metadata and verifier-collected JSON into a normalized trial result."""
        base: dict[str, Any] = {
            "trial_id": record.trial_id,
            "case_id": record.case_id,
            "profile_id": record.profile_id,
            "repetition": record.repetition,
            "status": record.status,
            "failure": record.failure,
            "failure_category": record.failure_category,
            "requested_effort": record.requested_effort,
            "observed_effort": record.observed_effort,
            "trace_summary": record.trace_summary,
            "elapsed_ms": record.elapsed_ms,
            "timings_ms": record.timings_ms,
            "usage": record.usage,
            "verifier_rewards": record.verifier_rewards,
            "harbor_trial_dir": record.harbor_trial_dir,
            "trajectory_path": record.trajectory_path,
            "artifacts": record.artifacts,
            "output": None,
        }
        art = record.artifacts.get("verifier/trial-artifacts.json")
        if art is not None:
            payload = read_json(Path(art["path"]))
            if isinstance(payload, dict):
                base["output"] = payload.get("output")
                if payload.get("error"):
                    base["output_parse_error"] = payload["error"]
                if interface is not None and hasattr(interface, "extract_artifacts"):
                    base.update(interface.extract_artifacts(payload))
        return base

    def judge_corpus_dir(self, snapshot: Path | None) -> Path | None:
        if snapshot is None:
            return None
        corpus = snapshot / "corpus"
        return corpus if corpus.is_dir() else snapshot

    def compile_judge_task(self, request: dict, evidence: dict, snapshot: Path | None, task_dir: Path) -> CompiledTask:
        """Compile a blinded, read-only Harbor task for an LLM or tool-using judge."""
        corpus = self.judge_corpus_dir(snapshot) if request.get("tool_using") else None
        schema_text = json.dumps(request["output_schema"], indent=2, sort_keys=True)
        instruction = (
            f"{request['prompt']}\n\n"
            "Write your final verdict as strict JSON matching the schema below to `/output/judgment.json`.\n"
            "Inspect `/evidence/evidence.json` (read-only)"
            + (" and `/kb` (read-only) " if corpus is not None else " ")
            + "to verify every claim before answering.\n\n"
            f"```json\n{schema_text}\n```\n"
        )
        dockerfile = JUDGE_TOOL_DOCKERFILE if corpus is not None else JUDGE_DOCKERFILE
        write_task_files(
            task_dir,
            task_toml=render_task_toml(agent_timeout_sec=int(request["timeout_seconds"])),
            instruction_md=instruction,
            dockerfile=dockerfile,
            test_sh=JUDGE_TEST_SH,
            extra_files={
                "environment/evidence/evidence.json": json.dumps(evidence, indent=2, ensure_ascii=False) + "\n"
            },
        )
        if corpus is not None:
            copy_permitted_tree(corpus, task_dir / "environment" / "kb")
        return CompiledTask(case_id=request["trial_id"], task_name=task_dir.name, task_dir=task_dir)

    def grade_trial(self, case: dict, result: dict, snapshot: Path | None, dataset: dict) -> dict:
        return deterministic_grade(result, {"execution_completed": result.get("status") == "completed"})

    def needs_judgment(self, case: dict) -> bool:
        return True

    def review_evidence(self, case: dict, result: dict, snapshot: Path | None) -> dict:
        return {"information": case["input"], "output": result.get("output")}

    def judge_evidence(self, case: dict, result: dict, snapshot: Path | None) -> dict | None:
        return (
            {"input": case["input"], "expected": case["expected"], "output": result["output"]}
            if result.get("output") is not None
            else None
        )

    def make_judge_request(self, case: dict, result: dict, snapshot: Path | None, experiment: dict) -> dict | None:
        evidence = self.judge_evidence(case, result, snapshot)
        if evidence is None:
            return None
        judge = experiment["judge"]
        mode = judge.get("mode", "rubric")
        checklist_items = case.get("expected", {}).get("checklist") if mode in ("checklist", "both") else None
        return judge_request(
            result,
            judge["profile"],
            prompt=self.render_prompt("judge", evidence),
            rubric_revision=digest(self.prompts["judge"]),
            dimensions=self.judge_dimensions if mode in ("rubric", "both") else (),
            checklist_items=checklist_items,
            mode=mode,
            timeout_seconds=experiment["timeout_seconds"],
            threshold=judge.get("threshold"),
            tool_using=judge.get("tool_using", False),
        )

    def observations(self, case: dict, result: dict, checks: dict, grade: dict) -> dict:
        return {}

    def metrics(self, rows: list[dict]) -> dict:
        return {}

    def compare_metrics(self, baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
        """Optional domain-specific comparison delta reducer for summary.json."""
        return {}
