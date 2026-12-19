"""Harbor-backed sales-procurement suite supporting local-files and gdrive-mcp interfaces."""

from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Any

from ...harbor import CompiledTask, render_task_toml, write_task_files
from ...interfaces.local_files import LocalFilesPack
from ...path_safety import copy_permitted_tree
from ...suite import HARBOR_BASE_DOCKERFILE, EvaluationSuite
from .grading import grade_deterministic, validate_case_set
from .metrics import procurement_compare_metrics, procurement_metrics, procurement_observations
from .schema import FORM_OUTPUT_SCHEMA
from .snapshot import export_kb_snapshot, kb_corpus_dir, prepare_kb_manifest, verify_kb_snapshot

WORKFLOW = "sales-procurement"
SUITE_DIR = Path(__file__).resolve().parent
DATA_DIR = SUITE_DIR / "data"
DEFAULT_KB_DIR = DATA_DIR / "kb"
DEFAULT_CASES_PATH = DATA_DIR / "cases.md"
COLLECTOR_PATH = SUITE_DIR / "collector.py"


def _build_oracle_script(case: dict[str, Any], *, interface_id: str) -> str | None:
    oracle = case.get("expected", {}).get("oracle_submission")
    if not isinstance(oracle, dict):
        return None
    payload = json.dumps(oracle, indent=2, ensure_ascii=False)
    mcp_call = ""
    if interface_id == "gdrive-mcp":
        mcp_call = (
            "python3 - <<'PY'\n"
            "import json, subprocess\n"
            "p = subprocess.Popen(\n"
            '    ["python3", "/opt/ops-evals/mcp/gdrive/server.py", "--corpus", '
            '"/opt/ops-evals/mcp/gdrive/corpus", "--audit-log", "/var/log/ops-evals-mcp/gdrive.jsonl"],\n'
            "    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,\n"
            ")\n"
            "for req in (\n"
            '    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},\n'
            '    {"jsonrpc": "2.0", "method": "notifications/initialized"},\n'
            '    {"jsonrpc": "2.0", "id": 2, "method": "tools/call", '
            '"params": {"name": "list_folder", "arguments": {}}},\n'
            "):\n"
            '    p.stdin.write(json.dumps(req) + "\\n")\n'
            "p.stdin.flush()\n"
            "p.stdin.close()\n"
            "p.stdout.read()\n"
            "p.wait()\n"
            "PY\n"
        )
    return (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        f"{mcp_call}"
        "mkdir -p /output\n"
        f"cat <<'EOF' > /output/filled_form.json\n{payload}\nEOF\n"
    )


class SalesProcurement(EvaluationSuite):
    """Tiered sales & security procurement questionnaire suite over local-files or gdrive-mcp."""

    workflow = WORKFLOW
    source_dir = SUITE_DIR
    prompt_dir = DATA_DIR / "prompts"
    interfaces = ("local-files", "gdrive-mcp")
    default_interface = "local-files"
    supports_oracle = True
    supports_user_agent = True
    default_judge = "deterministic"
    judge_dimensions = ("accuracy", "grounding", "abstention_discipline", "clarity")
    dataset_fields = ("kb_name",)
    observations = staticmethod(procurement_observations)
    metrics = staticmethod(procurement_metrics)
    compare_metrics = staticmethod(procurement_compare_metrics)

    def _resolve_kb_root(self, snapshot: Path | None) -> Path:
        return snapshot if snapshot is not None else DEFAULT_KB_DIR

    def judge_corpus_dir(self, snapshot: Path | None) -> Path | None:
        return kb_corpus_dir(self._resolve_kb_root(snapshot))

    def snapshot(self, source: Path, revision: str, out: Path) -> dict:
        del revision
        return export_kb_snapshot(source, out)

    def prepare(self, dataset: dict, snapshot: Path | None) -> dict:
        validate_case_set(dataset)
        return prepare_kb_manifest(self._resolve_kb_root(snapshot))

    def verify(self, snapshot: Path | None, manifest: dict, expected: str | None = None) -> str:
        return verify_kb_snapshot(self._resolve_kb_root(snapshot), manifest, expected)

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
        kb_root = kb_corpus_dir(self._resolve_kb_root(snapshot))
        pack = interface if interface is not None else LocalFilesPack()
        bundle = pack.prepare_bundle(kb_root, case=case, dataset=dataset)

        form_payload = {
            "buyer_context": case["input"].get("information", ""),
            "evaluation_date": dataset.get("evaluation_date"),
            "fields": case["input"].get("fields", []),
        }
        schema_block = json.dumps(FORM_OUTPUT_SCHEMA, indent=2, sort_keys=True)
        rendered_prompt = self.render_prompt(
            "candidate", form_payload, replacements={"interface_instructions": bundle.prompt_fragment}
        )
        instruction = (
            f"{rendered_prompt}\n\n"
            "Write your completed JSON submission matching this schema to `/output/filled_form.json`:\n\n"
            f"```json\n{schema_block}\n```\n"
        )
        dockerfile = (
            HARBOR_BASE_DOCKERFILE
            + bundle.dockerfile_snippet
            + "COPY form.json /workspace/form.json\n"
            + "RUN chmod a-w /workspace/form.json && mkdir -p /output\n"
            + "WORKDIR /workspace\n"
        )
        collector_cmd = "python3 /tests/collector.py"
        if bundle.collector_args:
            collector_cmd += " " + " ".join(shlex.quote(arg) for arg in bundle.collector_args)
        test_sh = f"#!/usr/bin/env bash\nset -euo pipefail\n{collector_cmd}\n"

        solve_sh = _build_oracle_script(case, interface_id=pack.id) if include_oracle else None
        extra_files: dict[str, str | bytes] = {
            **bundle.extra_files,
            "environment/form.json": json.dumps(form_payload, indent=2, ensure_ascii=False) + "\n",
            "tests/collector.py": COLLECTOR_PATH.read_text(encoding="utf-8"),
        }
        write_task_files(
            task_dir,
            task_toml=render_task_toml(
                agent_timeout_sec=int(timeout_seconds),
                verifier_timeout_sec=60,
                cpus=bundle.env_resources.get("cpus", 1),
                memory_mb=bundle.env_resources.get("memory_mb", 1024),
                storage_mb=bundle.env_resources.get("storage_mb", 2048),
                mcp_servers=bundle.mcp_servers,
            ),
            instruction_md=instruction,
            dockerfile=dockerfile,
            test_sh=test_sh,
            solve_sh=solve_sh,
            extra_files=extra_files,
        )
        for src_dir, rel_dst in bundle.copy_trees:
            copy_permitted_tree(src_dir, task_dir / rel_dst)
        return CompiledTask(case_id=case["id"], task_name=task_dir.name, task_dir=task_dir)

    def grade_trial(self, case: dict, result: dict, snapshot: Path | None, dataset: dict) -> dict:
        del dataset
        kb_root = kb_corpus_dir(self._resolve_kb_root(snapshot))
        return grade_deterministic(case, result, kb_root)

    def needs_judgment(self, case: dict) -> bool:
        return bool(case.get("expected", {}).get("checklist"))

    def judge_evidence(self, case: dict, result: dict, snapshot: Path | None) -> dict | None:
        del snapshot
        if result.get("output") is None:
            return None
        return {
            "form_fields": case["input"].get("fields", []),
            "buyer_context": case["input"].get("information", ""),
            "expected_fields": case["expected"].get("fields", []),
            "checklist": case["expected"].get("checklist", []),
            "candidate_submission": result["output"],
        }
