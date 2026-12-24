"""Harbor-backed generic `crm` suite over the stateful `crm` stdio MCP replica."""

from __future__ import annotations

import json
import shlex
import tempfile
from pathlib import Path
from typing import Any

from ...harbor import CompiledTask, render_task_toml, write_task_files
from ...interfaces.crm.pack import AUDIT_LOG_CONTAINER_PATH, DB_CONTAINER_PATH, CrmPack
from ...interfaces.crm.server import build_server
from ...interfaces.crm.store import export_state, init_db
from ...primitives import read_json
from ...suite import HARBOR_BASE_DOCKERFILE, EvaluationSuite
from .grading import grade_deterministic, validate_case_set
from .metrics import crm_compare_metrics, crm_metrics, crm_observations
from .schema import CRM_REPORT_SCHEMA
from .snapshot import (
    export_crm_snapshot,
    normalize_crm_snapshot,
    prepare_crm_manifest,
    resolve_snapshot_file,
    verify_crm_snapshot,
)

WORKFLOW = "crm"
SUITE_DIR = Path(__file__).resolve().parent
DATA_DIR = SUITE_DIR / "data"
DEFAULT_SNAPSHOT_PATH = DATA_DIR / "snapshot" / "snapshot.json"
DEFAULT_CASES_PATH = DATA_DIR / "cases.md"
COLLECTOR_PATH = SUITE_DIR / "collector.py"


def _sanitized_turns(case: dict[str, Any]) -> list[dict[str, Any]]:
    turns = case.get("input", {}).get("turns") or []
    return [{"turn": t["turn"], "role": t["role"], "message": t["message"]} for t in turns if isinstance(t, dict)]


def _build_oracle_script(case: dict[str, Any]) -> str | None:
    oracle_report = case.get("expected", {}).get("oracle_report")
    oracle_calls = case.get("expected", {}).get("oracle_mcp_calls")
    if not isinstance(oracle_report, dict) or not isinstance(oracle_calls, list):
        return None
    calls_json = json.dumps(oracle_calls, indent=2, ensure_ascii=False)
    report_json = json.dumps(oracle_report, indent=2, ensure_ascii=False)
    return (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "mkdir -p /output\n"
        "python3 - <<'PY'\n"
        "import json, subprocess\n"
        f"calls = {calls_json}\n"
        "proc = subprocess.Popen(\n"
        '    ["python3", "/opt/ops-evals/mcp/crm/server.py", '
        f'"--db", "{DB_CONTAINER_PATH}", "--audit-log", "{AUDIT_LOG_CONTAINER_PATH}"],\n'
        "    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,\n"
        ")\n"
        'proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 0, "method": "initialize", '
        '"params": {"protocolVersion": "2024-11-05"}}) + "\\n")\n'
        'proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\\n")\n'
        "for idx, call in enumerate(calls, start=1):\n"
        '    req = {"jsonrpc": "2.0", "id": idx, "method": "tools/call", '
        '"params": {"name": call["tool"], "arguments": call["arguments"]}}\n'
        '    proc.stdin.write(json.dumps(req) + "\\n")\n'
        "proc.stdin.flush()\n"
        "proc.stdin.close()\n"
        "out = proc.stdout.read()\n"
        "rc = proc.wait()\n"
        "if rc != 0:\n"
        '    raise SystemExit(f"oracle MCP server exited {rc}: {out}")\n'
        "for line in out.splitlines():\n"
        "    if not line.strip(): continue\n"
        "    msg = json.loads(line)\n"
        '    if msg.get("error") or (msg.get("result") or {}).get("isError"):\n'
        '        raise SystemExit(f"oracle MCP tool error: {msg}")\n'
        "PY\n"
        f"cat <<'EOF' > /output/crm_report.json\n{report_json}\nEOF\n"
    )


class CrmSuite(EvaluationSuite):
    """Stateful generic CRM hygiene, multi-turn reconciliation, and abstention suite over `crm` MCP."""

    workflow = WORKFLOW
    source_dir = SUITE_DIR
    prompt_dir = DATA_DIR / "prompts"
    interfaces = ("crm",)
    default_interface = "crm"
    supports_oracle = True
    supports_user_agent = True
    default_judge = "deterministic"
    judge_dimensions = ("accuracy", "hygiene", "abstention_discipline", "clarity")
    dataset_fields = ("workspace_name",)
    observations = staticmethod(crm_observations)
    metrics = staticmethod(crm_metrics)
    compare_metrics = staticmethod(crm_compare_metrics)

    @classmethod
    def default_dataset_path(cls) -> Path:
        return DEFAULT_CASES_PATH

    @classmethod
    def default_snapshot_path(cls) -> Path:
        return DEFAULT_SNAPSHOT_PATH

    def _resolve_snapshot(self, snapshot: Path | None) -> Path:
        return resolve_snapshot_file(snapshot if snapshot is not None else DEFAULT_SNAPSHOT_PATH)

    def snapshot(self, source: Path, revision: str, out: Path) -> dict:
        del revision
        return export_crm_snapshot(source, out)

    def prepare(self, dataset: dict, snapshot: Path | None) -> dict:
        validate_case_set(dataset)
        return prepare_crm_manifest(self._resolve_snapshot(snapshot))

    def verify(self, snapshot: Path | None, manifest: dict, expected: str | None = None) -> str:
        return verify_crm_snapshot(self._resolve_snapshot(snapshot), manifest, expected)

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
        snap_file = self._resolve_snapshot(snapshot)
        pack = interface if interface is not None else CrmPack()
        bundle = pack.prepare_bundle(snap_file, case=case, dataset=dataset)

        turns = _sanitized_turns(case)
        payload: dict[str, Any] = {
            "evaluation_date": dataset.get("evaluation_date"),
            "inbound_context": case["input"].get("information", ""),
            "operations": case["input"].get("operations", []),
        }
        if turns:
            payload["turns"] = turns
        schema_block = json.dumps(CRM_REPORT_SCHEMA, indent=2, sort_keys=True)
        rendered_prompt = self.render_prompt(
            "candidate", payload, replacements={"interface_instructions": bundle.prompt_fragment}
        )
        turns_section = ""
        if turns:
            rendered_turns = "\n".join(f"- **Turn {t['turn']} ({t['role']}):** {t['message']}" for t in turns)
            turns_section = f"\n\n### Conversation Turns\n\n{rendered_turns}\n"
        instruction = (
            f"{rendered_prompt}"
            f"{turns_section}\n\n"
            "Write your completed action report matching this schema to `/output/crm_report.json`:\n\n"
            f"```json\n{schema_block}\n```\n"
        )
        dockerfile = HARBOR_BASE_DOCKERFILE + bundle.dockerfile_snippet + "USER opsagent\n" + "WORKDIR /workspace\n"
        collector_cmd = "python3 /tests/collector.py"
        if bundle.collector_args:
            collector_cmd += " " + " ".join(shlex.quote(arg) for arg in bundle.collector_args)
        test_sh = f"#!/usr/bin/env bash\nset -euo pipefail\n{collector_cmd}\n"

        solve_sh = _build_oracle_script(case) if include_oracle else None
        extra_files: dict[str, str | bytes] = {
            **bundle.extra_files,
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
        return CompiledTask(case_id=case["id"], task_name=task_dir.name, task_dir=task_dir)

    def simulate_oracle(
        self,
        case: dict,
        dataset: dict,
        snapshot: Path | None,
        *,
        interface: Any = None,
    ) -> dict[str, Any]:
        del interface
        snap_file = self._resolve_snapshot(snapshot)
        before_state = normalize_crm_snapshot(read_json(snap_file))
        seed_note_ids = {n["note_id"] for n in before_state.get("notes") or []}
        oracle_report = case.get("expected", {}).get("oracle_report")
        oracle_calls = case.get("expected", {}).get("oracle_mcp_calls") or []
        fixed_ts = f"{dataset.get('evaluation_date') or '2026-12-19'}T00:00:00+00:00"
        with tempfile.TemporaryDirectory(prefix="ops-evals-crm-oracle-") as tmp:
            tmp_dir = Path(tmp)
            db_path = tmp_dir / "state.sqlite3"
            audit_log = tmp_dir / "crm.jsonl"
            init_db(snap_file, db_path)
            server = build_server(db_path, audit_log=audit_log)
            server.handle_message(
                {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}
            )
            for idx, call in enumerate(oracle_calls, start=1):
                reply = server.handle_message(
                    {
                        "jsonrpc": "2.0",
                        "id": idx,
                        "method": "tools/call",
                        "params": {"name": call["tool"], "arguments": call["arguments"]},
                    }
                )
                if reply is None or reply.get("error") or (reply.get("result") or {}).get("isError"):
                    raise RuntimeError(f"CRM oracle MCP call failed on {case['id']}: {reply}")
            after_state = export_state(db_path)
            for note in after_state.get("notes") or []:
                if note.get("note_id") not in seed_note_ids:
                    note["created_at"] = fixed_ts
            audit_entries = (
                [
                    {**json.loads(line), "ts": fixed_ts}
                    for line in audit_log.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                if audit_log.is_file()
                else []
            )
        return {
            "trial_id": f"oracle-{case['id']}",
            "case_id": case["id"],
            "status": "completed",
            "interface": self.default_interface,
            "output": oracle_report,
            "after_state": after_state,
            "mcp_audit_log": audit_entries,
        }

    def simulate_nop(
        self,
        case: dict,
        dataset: dict,
        snapshot: Path | None,
        *,
        interface: Any = None,
    ) -> dict[str, Any]:
        del dataset, interface
        before_state = normalize_crm_snapshot(read_json(self._resolve_snapshot(snapshot)))
        return {
            "trial_id": f"nop-{case['id']}",
            "case_id": case["id"],
            "status": "completed",
            "interface": self.default_interface,
            "output": None,
            "after_state": before_state,
            "mcp_audit_log": [],
        }

    def grade_trial(self, case: dict, result: dict, snapshot: Path | None, dataset: dict) -> dict:
        del dataset
        before_state = normalize_crm_snapshot(read_json(self._resolve_snapshot(snapshot)))
        return grade_deterministic(case, result, before_state)

    def needs_judgment(self, case: dict) -> bool:
        return bool(case.get("expected", {}).get("checklist"))

    def judge_evidence(self, case: dict, result: dict, snapshot: Path | None) -> dict | None:
        del snapshot
        if result.get("output") is None:
            return None
        return {
            "inbound_context": case["input"].get("information", ""),
            "turns": _sanitized_turns(case),
            "operations": case["input"].get("operations", []),
            "expected_operations": case["expected"].get("operations", []),
            "checklist": case["expected"].get("checklist", []),
            "candidate_report": result["output"],
        }
