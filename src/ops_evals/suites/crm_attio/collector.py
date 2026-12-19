"""Standalone stdlib container collector for crm-attio SQLite state, report JSON, and MCP audit log."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

OUTPUT_FILE = Path("/output/crm_report.json")
VERIFIER_DIR = Path("/logs/verifier")
DEFAULT_DB = Path("/var/lib/ops-evals-attio/state.sqlite3")
DEFAULT_AUDIT = Path("/var/log/ops-evals-mcp/attio.jsonl")


def _export_sqlite(db_path: Path) -> dict | None:
    if not db_path.is_file():
        return None
    mcp_dir = Path("/opt/ops-evals/mcp/attio")
    if mcp_dir.is_dir() and str(mcp_dir) not in sys.path:
        sys.path.insert(0, str(mcp_dir))
    try:
        from ops_evals.interfaces.attio_mcp.store import export_state
    except ImportError:
        from store import export_state  # type: ignore[no-redef]
    return export_state(db_path)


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


def collect(
    output_file: Path = OUTPUT_FILE,
    verifier_dir: Path = VERIFIER_DIR,
    db_path: Path = DEFAULT_DB,
    audit_log: Path | None = DEFAULT_AUDIT,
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

    after_state = _export_sqlite(db_path)
    audit_entries = _read_audit_log(audit_log)
    payload = {
        "present": present,
        "valid_json": valid_json,
        "output": parsed,
        "raw": raw,
        "error": parse_error,
        "after_state": after_state,
        "mcp_audit_log": audit_entries,
    }
    verifier_dir.mkdir(parents=True, exist_ok=True)
    (verifier_dir / "trial-artifacts.json").write_text(
        json.dumps(payload, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    rewards = {
        "output_present": 1.0 if present else 0.0,
        "json_valid": 1.0 if valid_json else 0.0,
        "state_captured": 1.0 if after_state is not None else 0.0,
    }
    (verifier_dir / "reward.json").write_text(json.dumps(rewards, sort_keys=True) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect crm-attio verifier artifacts")
    parser.add_argument("--output-file", type=Path, default=OUTPUT_FILE)
    parser.add_argument("--verifier-dir", type=Path, default=VERIFIER_DIR)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--audit-log", type=Path, default=DEFAULT_AUDIT)
    args = parser.parse_args()
    collect(output_file=args.output_file, verifier_dir=args.verifier_dir, db_path=args.db, audit_log=args.audit_log)


if __name__ == "__main__":
    main()
