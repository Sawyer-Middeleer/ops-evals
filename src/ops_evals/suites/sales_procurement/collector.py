"""Standalone stdlib container collector for /output/filled_form.json and optional MCP audit log."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

OUTPUT_FILE = Path("/output/filled_form.json")
VERIFIER_DIR = Path("/logs/verifier")
WORKSPACE_DIR = Path("/workspace")
EXPECTED_WORKSPACE_ENTRIES = frozenset({"form.json", "kb"})


def _read_audit_log(audit_log: Path | None) -> list[dict]:
    if audit_log is None or not audit_log.is_file():
        return []
    entries = []
    for line in audit_log.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
            if isinstance(parsed, dict):
                entries.append(parsed)
        except Exception:
            continue
    return entries


def _workspace_unexpected_entries(workspace_dir: Path | None) -> list[str]:
    if workspace_dir is None or not workspace_dir.is_dir():
        return []
    return sorted(entry.name for entry in workspace_dir.iterdir() if entry.name not in EXPECTED_WORKSPACE_ENTRIES)


def collect(
    output_file: Path = OUTPUT_FILE,
    verifier_dir: Path = VERIFIER_DIR,
    audit_log: Path | None = None,
    workspace_dir: Path | None = WORKSPACE_DIR,
) -> dict:
    present = output_file.is_file()
    raw: str | None = None
    parsed = None
    parse_error: str | None = None
    valid_json = False
    if present:
        try:
            raw = output_file.read_text(encoding="utf-8", errors="replace")
            candidate = json.loads(raw)
            if isinstance(candidate, dict):
                parsed = candidate
                valid_json = True
            else:
                parse_error = "top-level JSON value must be an object"
        except Exception as exc:
            parse_error = str(exc)

    audit_entries = _read_audit_log(audit_log)
    unexpected_entries = _workspace_unexpected_entries(workspace_dir)
    payload = {
        "present": present,
        "valid_json": valid_json,
        "output": parsed,
        "raw": raw,
        "error": parse_error,
        "mcp_audit_log": audit_entries,
        "workspace_mutated": bool(unexpected_entries),
        "workspace_unexpected_entries": unexpected_entries,
    }
    verifier_dir.mkdir(parents=True, exist_ok=True)
    (verifier_dir / "trial-artifacts.json").write_text(
        json.dumps(payload, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    rewards = {
        "output_present": 1.0 if present else 0.0,
        "json_valid": 1.0 if valid_json else 0.0,
    }
    (verifier_dir / "reward.json").write_text(json.dumps(rewards, sort_keys=True) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect sales-procurement verifier artifacts")
    parser.add_argument("--output-file", type=Path, default=OUTPUT_FILE)
    parser.add_argument("--verifier-dir", type=Path, default=VERIFIER_DIR)
    parser.add_argument("--audit-log", type=Path, default=None)
    parser.add_argument("--workspace-dir", type=Path, default=WORKSPACE_DIR)
    args = parser.parse_args()
    collect(
        output_file=args.output_file,
        verifier_dir=args.verifier_dir,
        audit_log=args.audit_log,
        workspace_dir=args.workspace_dir,
    )


if __name__ == "__main__":
    main()
