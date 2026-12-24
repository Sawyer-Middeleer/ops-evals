# Implementation Choices (`ops-evals`)

Architectural and implementation choices verified against the codebase, grouped by reversibility and confidence.

## Solid Defaults

### 1. Non-root `opsagent` execution across both Dockerfile and `task.toml`
- **Choice:** Base, suite, and judge Dockerfiles create `opsagent` (`UID 10001`, `GID 10001`), lock read-only corpus/snapshot/MCP paths (`root:root`, `chmod -R a+rX,a-w`), grant ownership of runtime writable directories (`/workspace`, `/output`, `/var/log/ops-evals-mcp`, `/var/lib/ops-evals-crm`, `/var/lib/ops-evals-email`) to `opsagent`, and end with `USER opsagent`. `render_task_toml` simultaneously emits `[agent] user = "opsagent"` and `[verifier] user = "root"`.
- **Why:** Verified against Harbor `0.28.0`: Docker honors Dockerfile `USER` (so `[verifier] user = "root"` keeps container verifier log collection working), whereas Modal's sandbox runner ignores Dockerfile `USER` and requires `[agent] user = "opsagent"` (`su opsagent`) to drop root privileges. Using both prevents `root` agents from bypassing `chmod -R a-w`.
- **Reversibility:** High — isolated to `suite.py`, `harbor/task_toml.py`, and `InterfacePack` Dockerfile snippets.

### 2. `task.toml` uses Harbor `0.28.0` `schema_version = "1.4"` and CLI-arg MCP config (no `env` block)
- **Choice:** `src/ops_evals/harbor/task_toml.py` emits `schema_version = "1.4"` and passes replica paths (`--corpus`, `--metadata`, `--db`, `--audit-log`) via `[[environment.mcp_servers]]` `args` instead of environment variables.
- **Why:** Verified against `harbor 0.28.0` (`harbor task schema`): `MCPServerConfig` accepts `name`, `transport`, `command`, `args`, `url`, and `headers` (no `env` field), and Harbor auto-migrates legacy `version = "1.0"` to `schema_version = "1.4"`.
- **Reversibility:** Medium — isolated inside `task_toml.py` and `InterfacePack` builders.

### 3. Stdlib-only `stdio` MCP replicas (`mcp_stdio.py`, `drive`, `crm`, `email`)
- **Choice:** Implemented newline-delimited JSON-RPC 2.0 `stdio` MCP servers and SQLite stores (`PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL;`) using Python 3.12 stdlib only, with underscore-only tool names (`^[a-z0-9_]+$`).
- **Why:** Zero third-party Python installs inside task Dockerfiles keep Modal and Docker image builds byte-identical and fast, avoid tool-name rejection on LLM APIs that disallow dots, and prevent SQLite WAL flush races before container teardown.
- **Reversibility:** High — each `InterfacePack` is swappable via `ops_evals.interfaces` entry points.

### 4. All-criteria-met binary checklists (`require_all_criteria=True`) & zero-side-effect infeasible checks
- **Choice:** `checklist_grade` and `judge_grade` default to `require_all_criteria=True` (`passed = all(item["passed"] for item in checklist)`), deterministic graders evaluate case-authored `expected.checklist` items with non-empty `evidence` strings, and `zero_side_effects_check` requires explicit abstention plus zero state mutations and zero `write: True` / `write_attempted: True` audit entries.
- **Why:** Matches Mercor APEX-Agents and ServiceNow EnterpriseOps-Gym rigor: agents cannot pass by satisfying critical fields while silently breaking turn discipline, failing to inspect notes, or attempting unauthorized writes while claiming abstention in prose.
- **Reversibility:** High — controlled by `require_all_criteria` and declarative case `expected.checklist` definitions.

### 5. Host-side state diffing + MCP audit cross-check (`mutations_via_mcp_only`)
- **Choice:** `crm` diffs container `after_state` against the frozen host `before_state` and requires every created, updated, or deleted record, note, or pipeline entry to match a logged `ok: true, write: true` entry in `/var/log/ops-evals-mcp/crm.jsonl`. Newly created records also support `field_absent` checks so unconfirmed fields cannot be silently fabricated.
- **Why:** Host-side diffing + audit cross-checking deterministically guarantees that all mutations flowed through the audited MCP tool surface.
- **Reversibility:** High — isolated inside `suites/crm/`.

### 6. Content-addressed `plan_id` & `drive_metadata.json` corpus isolation
- **Choice:** `plan_experiment` computes a content-addressed SHA-256 `plan_id` across experiment, dataset, corpus manifest, local `skill_digests`, and package-scoped revisions (`engine:*`, `suite:*`, `interface:*`), while `DrivePack`, `LocalFilesPack`, and `sales-procurement` explicitly exclude `drive_metadata.json` and `sources.json` from indexed KB documents.
- **Why:** Provides reproducible experiment identity without separate `suite freeze` lockfiles and keeps Drive permissions/approval-status sidecar metadata from leaking as raw KB prose.
- **Reversibility:** High — isolated in `planning.py`, `interfaces/drive/`, `interfaces/local_files.py`, and `suites/sales_procurement/snapshot.py`.
