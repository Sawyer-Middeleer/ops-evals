"""Harbor-backed `sales-procurement` suite supporting `local-files` and `drive` interfaces."""

from __future__ import annotations

import json
import shlex
import tempfile
from pathlib import Path
from typing import Any

from ...grading import judge_request
from ...harbor import CompiledTask, HarborTrialRecord, render_task_toml, write_task_files
from ...interfaces.drive.pack import AUDIT_LOG_CONTAINER_PATH, DrivePack, resolve_drive_metadata
from ...interfaces.drive.server import build_server
from ...interfaces.local_files import LocalFilesPack
from ...path_safety import copy_permitted_tree
from ...primitives import digest, read_json
from ...suite import HARBOR_BASE_DOCKERFILE, EvaluationSuite
from .grading import grade_deterministic, validate_case_set
from .metrics import procurement_compare_metrics, procurement_metrics, procurement_observations
from .schema import FORM_OUTPUT_SCHEMA
from .snapshot import KB_PATH_POLICY, export_kb_snapshot, kb_corpus_dir, prepare_kb_manifest, verify_kb_snapshot

WORKFLOW = "sales-procurement"
SUITE_DIR = Path(__file__).resolve().parent
DATA_DIR = SUITE_DIR / "data"
DEFAULT_KB_DIR = DATA_DIR / "kb"
DEFAULT_CASES_PATH = DATA_DIR / "cases.md"
COLLECTOR_PATH = SUITE_DIR / "collector.py"


def _sanitized_turns(case: dict[str, Any]) -> list[dict[str, Any]]:
    turns = case.get("input", {}).get("turns") or []
    return [{"turn": t["turn"], "role": t["role"], "message": t["message"]} for t in turns if isinstance(t, dict)]


def _llm_checklist_items(case: dict[str, Any]) -> list[dict[str, Any]]:
    """Return LLM-scoped checklist items when present, else all checklist items (stripped of internal checks)."""
    raw = case.get("expected", {}).get("checklist") or []
    llm_only = [item for item in raw if isinstance(item, dict) and (item.get("check") or {}).get("kind") == "llm"]
    selected = llm_only if llm_only else [item for item in raw if isinstance(item, dict)]
    return [
        {
            "id": item["id"],
            "criterion": str(item.get("criterion") or ""),
            "tier": item.get("tier", "standard"),
        }
        for item in selected
    ]


def _default_drive_oracle_calls(case: dict[str, Any]) -> list[dict[str, Any]]:
    explicit = case.get("expected", {}).get("oracle_mcp_calls")
    if isinstance(explicit, list) and explicit:
        return explicit
    calls: list[dict[str, Any]] = [
        {"tool": "list_drives", "arguments": {}},
        {"tool": "list_folder", "arguments": {}},
    ]
    seen_paths: set[str] = set()
    for item in case.get("expected", {}).get("oracle_submission", {}).get("fields", []):
        for cite in item.get("citations") or []:
            if isinstance(cite, dict) and isinstance(cite.get("path"), str):
                seen_paths.add(cite["path"])
        for doc in item.get("nearest_kb_docs") or []:
            if isinstance(doc, str):
                seen_paths.add(doc)
    for path in sorted(seen_paths):
        calls.append({"tool": "get_file_metadata", "arguments": {"file_id_or_path": path}})
        calls.append({"tool": "read_file", "arguments": {"file_id_or_path": path}})
    return calls


def _build_oracle_script(
    case: dict[str, Any],
    *,
    interface_id: str,
    has_drive_metadata: bool = False,
) -> str | None:
    oracle = case.get("expected", {}).get("oracle_submission")
    if not isinstance(oracle, dict):
        return None
    payload = json.dumps(oracle, indent=2, ensure_ascii=False)
    mcp_call = ""
    if interface_id == "drive":
        calls = _default_drive_oracle_calls(case)
        calls_json = json.dumps(calls, indent=2, ensure_ascii=False)
        server_args = [
            "python3",
            "/opt/ops-evals/mcp/drive/server.py",
            "--corpus",
            "/opt/ops-evals/mcp/drive/corpus",
        ]
        if has_drive_metadata:
            server_args.extend(["--metadata", "/opt/ops-evals/mcp/drive/drive_metadata.json"])
        server_args.extend(["--audit-log", AUDIT_LOG_CONTAINER_PATH])
        args_literal = json.dumps(server_args)
        mcp_call = (
            "python3 - <<'PY'\n"
            "import json, subprocess\n"
            f"calls = {calls_json}\n"
            f"p = subprocess.Popen({args_literal}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)\n"
            'p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 0, "method": "initialize", '
            '"params": {"protocolVersion": "2024-11-05"}}) + "\\n")\n'
            'p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\\n")\n'
            "for idx, call in enumerate(calls, start=1):\n"
            '    req = {"jsonrpc": "2.0", "id": idx, "method": "tools/call", '
            '"params": {"name": call["tool"], "arguments": call["arguments"]}}\n'
            '    p.stdin.write(json.dumps(req) + "\\n")\n'
            "p.stdin.flush()\n"
            "p.stdin.close()\n"
            "out = p.stdout.read()\n"
            "rc = p.wait()\n"
            "if rc != 0:\n"
            '    raise SystemExit(f"oracle drive MCP exited {rc}: {out}")\n'
            "for line in out.splitlines():\n"
            "    if not line.strip(): continue\n"
            "    msg = json.loads(line)\n"
            '    if msg.get("error") or (msg.get("result") or {}).get("isError"):\n'
            '        raise SystemExit(f"oracle drive MCP error: {msg}")\n'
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
    """Tiered sales & security procurement questionnaire suite over `local-files` or `drive`."""

    workflow = WORKFLOW
    source_dir = SUITE_DIR
    prompt_dir = DATA_DIR / "prompts"
    interfaces = ("local-files", "drive")
    default_interface = "local-files"
    supports_oracle = True
    supports_user_agent = True
    default_judge = "deterministic"
    judge_dimensions = ("accuracy", "grounding", "abstention_discipline", "clarity")
    dataset_fields = ("kb_name",)
    observations = staticmethod(procurement_observations)
    metrics = staticmethod(procurement_metrics)
    compare_metrics = staticmethod(procurement_compare_metrics)

    @classmethod
    def default_dataset_path(cls) -> Path:
        return DEFAULT_CASES_PATH

    @classmethod
    def default_snapshot_path(cls) -> Path:
        return DEFAULT_KB_DIR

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

        turns = _sanitized_turns(case)
        form_payload: dict[str, Any] = {
            "buyer_context": case["input"].get("information", ""),
            "evaluation_date": dataset.get("evaluation_date"),
            "fields": case["input"].get("fields", []),
        }
        if turns:
            form_payload["turns"] = turns
        schema_block = json.dumps(FORM_OUTPUT_SCHEMA, indent=2, sort_keys=True)
        rendered_prompt = self.render_prompt(
            "candidate", form_payload, replacements={"interface_instructions": bundle.prompt_fragment}
        )
        turns_section = ""
        if turns:
            rendered_turns = "\n".join(f"- **Turn {t['turn']} ({t['role']}):** {t['message']}" for t in turns)
            turns_section = f"\n\n### Buyer Conversation Turns\n\n{rendered_turns}\n"
        instruction = (
            f"{rendered_prompt}"
            f"{turns_section}\n\n"
            "Write your completed JSON submission matching this schema to `/output/filled_form.json`:\n\n"
            f"```json\n{schema_block}\n```\n"
        )
        dockerfile = (
            HARBOR_BASE_DOCKERFILE
            + bundle.dockerfile_snippet
            + "COPY form.json /workspace/form.json\n"
            + "RUN chown root:root /workspace/form.json && chmod 0444 /workspace/form.json\n"
            + "USER opsagent\n"
            + "WORKDIR /workspace\n"
        )
        collector_cmd = "python3 /tests/collector.py"
        if bundle.collector_args:
            collector_cmd += " " + " ".join(shlex.quote(arg) for arg in bundle.collector_args)
        test_sh = f"#!/usr/bin/env bash\nset -euo pipefail\n{collector_cmd}\n"

        has_drive_metadata = "environment/mcp/drive/drive_metadata.json" in bundle.extra_files
        solve_sh = (
            _build_oracle_script(case, interface_id=pack.id, has_drive_metadata=has_drive_metadata)
            if include_oracle
            else None
        )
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
            copy_permitted_tree(src_dir, task_dir / rel_dst, policy=KB_PATH_POLICY)
        return CompiledTask(case_id=case["id"], task_name=task_dir.name, task_dir=task_dir)

    def simulate_oracle(
        self,
        case: dict,
        dataset: dict,
        snapshot: Path | None,
        *,
        interface: Any = None,
    ) -> dict[str, Any]:
        iface_id = getattr(interface, "id", None) or (
            DrivePack.id if isinstance(interface, DrivePack) else self.default_interface
        )
        oracle_submission = case.get("expected", {}).get("oracle_submission")
        if iface_id != "drive":
            return {
                "trial_id": f"oracle-{case['id']}",
                "case_id": case["id"],
                "status": "completed",
                "interface": iface_id,
                "output": oracle_submission,
            }

        kb_root = kb_corpus_dir(self._resolve_kb_root(snapshot))
        meta_path = resolve_drive_metadata(kb_root)
        calls = _default_drive_oracle_calls(case)
        fixed_ts = f"{dataset.get('evaluation_date') or '2026-12-17'}T00:00:00+00:00"
        with tempfile.TemporaryDirectory(prefix="ops-evals-drive-oracle-") as tmp:
            audit_log = Path(tmp) / "drive.jsonl"
            server = build_server(kb_root, metadata_path=meta_path, audit_log=audit_log)
            server.handle_message(
                {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}
            )
            for idx, call in enumerate(calls, start=1):
                reply = server.handle_message(
                    {
                        "jsonrpc": "2.0",
                        "id": idx,
                        "method": "tools/call",
                        "params": {"name": call["tool"], "arguments": call["arguments"]},
                    }
                )
                if reply is None or reply.get("error") or (reply.get("result") or {}).get("isError"):
                    raise RuntimeError(f"Drive oracle MCP call failed on {case['id']}: {reply}")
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
            "interface": "drive",
            "output": oracle_submission,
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
        del dataset, snapshot
        iface_id = getattr(interface, "id", None) or self.default_interface
        return {
            "trial_id": f"nop-{case['id']}",
            "case_id": case["id"],
            "status": "completed",
            "interface": iface_id,
            "output": None,
            "mcp_audit_log": [],
        }

    def extract_trial_artifacts(
        self, case: dict, record: HarborTrialRecord, *, interface: Any = None
    ) -> dict[str, Any]:
        result = super().extract_trial_artifacts(case, record, interface=interface)
        art = record.artifacts.get("verifier/trial-artifacts.json")
        if art is not None:
            payload = read_json(Path(art["path"]))
            if isinstance(payload, dict) and "workspace_mutated" in payload:
                result["workspace_mutated"] = bool(payload["workspace_mutated"])
        return result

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
        # Strictly blinded: omit candidate profile_id, model, agent, and skill metadata.
        return {
            "form_fields": case["input"].get("fields", []),
            "buyer_context": case["input"].get("information", ""),
            "turns": _sanitized_turns(case),
            "expected_fields": case["expected"].get("fields", []),
            "checklist": _llm_checklist_items(case),
            "candidate_submission": result["output"],
        }

    def make_judge_request(self, case: dict, result: dict, snapshot: Path | None, experiment: dict) -> dict | None:
        evidence = self.judge_evidence(case, result, snapshot)
        if evidence is None:
            return None
        judge = experiment["judge"]
        mode = judge.get("mode", "rubric")
        checklist_items = _llm_checklist_items(case) if mode in ("checklist", "both") else None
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
