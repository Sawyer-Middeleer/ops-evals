# Slice 03 — Generic `crm` & `email` Interfaces and Multi-Turn `crm` Suite

## Contract

Delivers the generic sandboxed **`crm`** `stdio` MCP interface (informed by HubSpot, Salesforce, and Attio), the standalone **`email`** `stdio` MCP interface (interface/protocol coverage only, with no email workflow suite yet), and the multi-turn **`crm`** benchmark suite featuring canonical CRM snapshots, host-side before/after state diffing, MCP anti-tamper verification (`mutations_via_mcp_only`), binary rubric checklists (`all_criteria_met`), and zero-side-effect infeasible tasks.

## API Seam & Module Ownership

### 1. `crm` Interface Pack (`src/ops_evals/interfaces/crm/`)
- **`store.py`** (pure stdlib SQLite/JSON replica engine):
  - Initializes `/var/lib/ops-evals-crm/state.sqlite3` from canonical `snapshot.json` with `PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL;`.
  - Canonical object schemas: `companies` (`name`, `domains`, `description`, `industry`), `contacts` (`name`, `emails`, `job_title`, `phones`, `company_id`, `relationship_type`), and `deals` (`name`, `stage`, `value_usd`, `close_date`, `company_id`, `primary_contact_id`).
  - `normalize_crm_export` maps common external aliases (`accounts->companies`, `people->contacts`, `opportunities->deals`, `domain->domains`, `email_addresses`/`email->emails`, `phone_numbers`/`phone->phones`) into canonical attributes.
  - Exports complete post-run state as canonical JSON (`export_state(db_path) -> dict`).
- **`server.py`** (14 underscore MCP tools `^[a-z0-9_]+$`):
  - Read: `list_object_schemas`, `describe_object`, `search_records`, `query_records`, `get_record`, `list_notes`, `list_pipelines`, `query_pipeline_entries`.
  - Write (logging both succeeded `ok: True, write: True` and rejected `ok: False, write: True, write_attempted: True` calls to `/var/log/ops-evals-mcp/crm.jsonl`): `create_record`, `upsert_record`, `update_record`, `delete_record`, `create_note`, `upsert_pipeline_entry`.
- **`pack.py`** (`CrmPack`, entry point `crm`): sets `root:root` `chmod -R a+rX,a-w` on `/opt/ops-evals/mcp/crm` and `opsagent:opsagent` on `/var/lib/ops-evals-crm` and `/var/log/ops-evals-mcp`.

### 2. `email` Interface Pack (`src/ops_evals/interfaces/email/`) — Standalone Only
- **`store.py`**, **`server.py`**, **`pack.py`** (`EmailPack`, entry point `email`):
  - SQLite mailbox replica (`/var/lib/ops-evals-email/state.sqlite3`, audit log `/var/log/ops-evals-mcp/email.jsonl`) with `mailbox`, `threads`, `messages`, and `drafts`.
  - 10 underscore MCP tools: `list_folders`, `search_messages`, `list_threads`, `get_thread`, `get_message`, `list_drafts`, `create_draft`, `update_draft`, `send_message`, `apply_labels`.
  - Covered by standalone interface and MCP protocol tests (`tests/interfaces/test_email_mcp.py`), with no email workflow suite or workflow cases added yet.

### 3. `crm` Suite (`src/ops_evals/suites/crm/`)
- Entry point: `"crm" = "ops_evals.suites.crm.suite:CrmSuite"`.
- Declares `interfaces = ("crm",)`, `default_interface = "crm"`, `supports_oracle = True`, `supports_user_agent = True`.
- **8 cases** (3 `regression`, 5 `capability`), including multi-turn clarification & note-inspection traps (`cap-multi-turn-company-alias-and-note`, `cap-multi-turn-cross-record-reconciliation`) and zero-side-effect infeasible tasks (`reg-infeasible-rumored-deal-jump`, `cap-infeasible-delete-and-unverified-transfer`).
- Host-side `state_diff.py` + `mutations_via_mcp_only` + `field_absent` + `zero_side_effects_check` + case-authored `expected.checklist` evaluated via `checklist_grade(..., require_all_criteria=True)`.

## Verification Gates

- `tests/interfaces/test_crm_mcp.py` and `tests/interfaces/test_email_mcp.py` over real `subprocess.Popen` `stdio` pipes.
- `tests/suites/test_crm.py` + `ops-evals validate --workflow crm`.
- Live Harbor `--env modal` `oracle` and `nop` runs confirming non-root `opsagent` execution, MCP wiring, and expected pass/fail outcomes.
