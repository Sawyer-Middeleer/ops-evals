# Implementation Choices (`ops-evals`)

Choices below were made during implementation across Slices 01–03 and verified against the shipped code. Grouped by verdict, least-confident first.

## Needs Review

### 1. Live paid-agent runs (`claude-code` / `codex`) deferred until provider API keys are exported
- **Choice:** Verified live Harbor `0.28.0` `--env modal` execution across all three container stacks (Spike 01, `sales-procurement` on `gdrive-mcp`, and `crm-attio` on `attio-mcp`) using Harbor's built-in `oracle` and `nop` agents (0 API spend), while validating `claude-code` / `codex` / `hermes` / `antigravity-cli` schemas and adapter capabilities directly against installed Harbor `0.28.0` source.
- **Why:** Neither `ANTHROPIC_API_KEY` nor `OPENAI_API_KEY` is exported in this local shell environment.
- **Reversibility:** High — run `ops-evals run --experiment examples/sales-procurement/model-effort-matrix.json ...` or `examples/crm-attio/skill-ab-matrix.json` as soon as keys are set in the shell.

### 2. `crm-attio` abstention verification on newly created records (`field_absent`)
- **Choice:** Added a `field_absent` expected-state rule in `src/ops_evals/suites/crm_attio/grading.py` alongside `unchanged`, used on `cap-multi-entity-new-lead-and-abstention` (`set_veridian_close_date`).
- **Why:** If an agent creates a new deal and silently fabricates a `close_date` while claiming `status: "abstained"` in `crm_report.json`, an `unchanged` check on an existing record cannot catch it. `field_absent` checks the created record directly so silent fabrication fails `required_abstentions_honored` and `zero_tier1_hallucinations`.
- **Reversibility:** High — purely declarative case rule.

## Solid Defaults

### 3. `task.toml` uses Harbor `0.28.0` `schema_version = "1.4"` and CLI-arg MCP config (no `env` block)
- **Choice:** `src/ops_evals/harbor/task_toml.py` emits `schema_version = "1.4"` and passes replica paths (`--root`, `--db`, `--audit-log`) via `[[environment.mcp_servers]]` `args` instead of environment variables.
- **Why:** Verified empirically against installed `harbor 0.28.0` (`harbor task schema`): `MCPServerConfig` accepts `name`, `transport`, `command`, `args`, `url`, and `headers` (no `env` field), and Harbor auto-migrates legacy `version = "1.0"` to `schema_version = "1.4"`.
- **Reversibility:** Medium — isolated inside `task_toml.py` and `InterfacePack` builders.

### 4. Stdlib-only `stdio` MCP replicas (`mcp_stdio.py`, `gdrive_mcp`, `attio_mcp`)
- **Choice:** Implemented newline-delimited JSON-RPC 2.0 `stdio` MCP servers and the SQLite Attio store (`PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL;`) using Python 3.12 stdlib only, with underscore-only tool names (`^[a-z0-9_]+$`).
- **Why:** Zero third-party Python installs inside task Dockerfiles keeps Modal image builds byte-identical and fast (<1 min for 12 trials), avoids tool-name rejection on APIs that disallow dots, and prevents SQLite WAL flush races before container teardown.
- **Reversibility:** High — each `InterfacePack` is swappable via `ops_evals.interfaces` entry points.

### 5. Host-side state diffing + MCP audit cross-check (`mutations_via_mcp_only`)
- **Choice:** `crm-attio` diffs container `after_state` against the frozen host `before_state` and requires every created/updated/deleted record, note, or list entry to match a logged `ok: true, write: true` entry in `attio.jsonl`.
- **Why:** Container agents run as root in `python:3.12-slim`; `chmod -w` alone cannot stop direct `sqlite3` writes. Host-side diffing + audit cross-checking deterministically catches bash/SQLite tampering.
- **Reversibility:** High — isolated inside `suites/crm_attio/`.
