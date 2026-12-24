# Slice 02 — `InterfacePack` Seam, `drive` Mock & `sales-procurement` Suite

## Contract

Defines the pluggable `InterfacePack` seam (allowing suites to run over plain local files or sandboxed `stdio` MCP servers), the shared stdlib JSON-RPC 2.0 `stdio` MCP runtime, the generic `drive` replica (Google Drive & SharePoint-like), and the **`sales-procurement`** suite supporting both `local-files` (bring any local docs folder via `--snapshot`) and `drive` against the same host-side citation, binary checklist, zero-side-effect infeasible verification, and Risk–Coverage grader.

## API Seam & Module Ownership

### 1. `InterfacePack` Seam (`src/ops_evals/interfaces/`)
- **`base.py`**: `InterfaceBundle` and `InterfacePack` (`id`, `source_dir`, `prepare_bundle`, `extract_artifacts`).
- **`local_files.py`** (`LocalFilesPack`, entry point `local-files`): stages frozen corpus into `environment/kb` -> `/workspace/kb` (`root:root`, `chmod -R a+rX,a-w`), excluding `drive_metadata.json` and `sources.json`, with `mcp_servers=()`.
- **`mcp_stdio.py`** (shared stdlib-only JSON-RPC 2.0 `stdio` MCP core):
  - Strictly newline-delimited JSON (`\n`) over `stdin`/`stdout` with `sys.stdout.flush()`; diagnostics written only to `stderr`.
  - Handles `initialize`, silently ignores notifications (`notifications/initialized`), handles `ping`, `tools/list`, and `tools/call`.
  - Appends one structured JSON line per tool call (`{ts, tool, arguments, ok, error}`) to `--audit-log <path>`.
- **`drive/`** (`DrivePack`, entry point `drive`):
  - Stages corpus into `/opt/ops-evals/mcp/drive/corpus` (`root:root`, `chmod -R a+rX,a-w`) + `mcp_stdio.py` + `server.py` + optional isolated `drive_metadata.json` sidecar (sites/shared drives, `approval_status`, `permissions`, `revisions`).
  - Exposes 8 underscore MCP tools (`^[a-z0-9_]+$`): `list_drives`, `list_folder`, `search_files`, `get_file_metadata`, `get_permissions`, `read_file`, `list_revisions`, `get_revision`.
  - Logs every call to `/var/log/ops-evals-mcp/drive.jsonl`.

### 2. `sales-procurement` Suite (`src/ops_evals/suites/sales_procurement/`)
- Entry point: `"sales-procurement" = "ops_evals.suites.sales_procurement.suite:SalesProcurement"`.
- Declares `interfaces = ("local-files", "drive")`, `default_interface = "local-files"`, `supports_oracle = True`, `supports_user_agent = True`.
- **8 cases** (3 `regression`, 5 `capability`) including multi-turn clarification (`input.turns`) and zero-side-effect infeasible cases (`cap-ambiguous-buyer-scope`, `cap-cross-doc-subprocessor-and-retention`, `cap-infeasible-confidential-audit-disclosure`).
- Evaluates Tier-1/2/3 verbatim citation grounding, unapproved-draft traps, case-authored `expected.checklist` items with non-empty `evidence`, `all_criteria_met` scoring via `checklist_grade(..., require_all_criteria=True)`, `zero_side_effects_check`, and `drive` MCP usage checks.

## Verification Gates

- `tests/interfaces/test_drive_mcp.py` over real `subprocess.Popen` `stdin`/`stdout` pipes (`initialize`, `notifications/initialized`, `tools/list`, all 8 tools, path-traversal rejection, `drive_metadata.json` isolation, audit JSONL capture).
- `tests/suites/test_sales_procurement.py` + `ops-evals validate --workflow sales-procurement --interface drive` and `--interface local-files`.
- Live Harbor `--env modal` `oracle` and `nop` runs confirming non-root `opsagent` execution and expected pass/fail verdicts.
