# `ops-evals` — Open-Source Ops Evaluation Harness & `revi-ops` Cutover

Extract the Harbor-backed workflow evaluation engine and `sales-procurement` benchmark from `revi-ops` into `Sawyer-Middeleer/ops-evals` (Python package `ops_evals`, CLI `ops-evals`), add first-class `(model × effort × skill)` comparison matrices and tool-faithful sandboxed `stdio` MCP replicas (`gdrive-mcp`, `attio-mcp`), ship the `crm-attio` suite, and execute a hard cutover of `revi-ops` onto `ops-evals` with zero code duplication.

## Next Agent Prompt

You are implementing the `ops-evals` extraction, MCP-backed ops benchmarks, and `revi-ops` cutover (`specs/ops-evals/`).

- **Current status:** Slices 01–03 complete in `ops-evals` (2026-12-19). Empirical Harbor `0.28.0` spike verified: `task.toml` uses `schema_version = "1.4"`; `MCPServerConfig` accepts `name`, `transport`, `command`, `args`, `url`, `headers` (no `env`); `claude-code`, `codex`, `hermes`, and `antigravity-cli` all wire `stdio` MCP servers and injected `skills` natively. Live `--env modal` runs verified both `sales-procurement` (`gdrive-mcp`, 12 trials, `oracle` 6/6, `nop` 0/6, `+54.0` operator minutes, 1m44s) and `crm-attio` (`attio-mcp`, 12 trials, `oracle` 6/6, `nop` 0/6, `+45.0` operator minutes, 56s), plus Python 3.11 wheel build & isolated install probe. Live paid `claude-code`/`codex` runs await provider API keys in shell env.
- **Next pickup point:** Open the `ops-evals` PR, then execute [Slice 04 — `revi-ops` Hard Cutover](slices/04-revi-ops-hard-cutover.md) pinning the pushed 40-char commit SHA.
- **Active warnings / hard constraints:**
  - **Python 3.11 compatibility:** `ops-evals` MUST declare `requires-python = ">=3.11"` with minimal runtime deps (`jsonschema>=4.20,<5`, `pyyaml>=6.0,<7`) and **zero** `harbor`, `modal`, or `droid-sdk` imports so `revi-ops`'s Python 3.11 CI (`modal==1.7.0`, `droid-sdk>=0.4.0`) installs it cleanly.
  - **Zero Revi-private strings in `ops-evals`:** Strip `personal-writing`, `revi-systems/tech-config/openclaw/ssh`, `tech-config/openclaw/ssh`, and `revi-workflow-evaluations` from `ops-evals`. Parameterize `PathPolicy` so `revi-ops` attaches Revi-private exclusions locally.
  - **Timeless names:** Use `sales-procurement`, `crm-attio`, and `vault-knowledge` (no `-v1` suffixes). Reproducibility comes from content-addressed digests (`workflow_revision`, `grader_revision`, `skill_digests`, `plan_id`).
  - **MCP-only tool surfaces (+ `local-files`):** Use Harbor's native `[[environment.mcp_servers]]` (`transport = "stdio"`) for `gdrive-mcp` and `attio-mcp` with underscore tool names (`^[a-z0-9_]+$`) and newline-delimited JSON-RPC 2.0. Do not add an Attio HTTP mock server in v1 (`managing-crm` will be revised to MCP).
  - **Untouched `revi-ops` `skills/` boundary:** During Slice 04 (`revi-ops` cutover), do **not** edit `ops/workflow_evaluations/skills/` (`CAMPAIGNS["skill"]`). Preserve exact re-exports at `planning.digest`, `grading.artifact_digest`, `path_safety.{POLICY,linked,permitted,relative_path}`, and `cli.py` dispatch.
- **Global TODO checklist:**
  - [x] **Slice 01:** Build `ops_evals` core engine, entry-point registries, package-safe `revisions()`, matrix/baseline comparison deltas, local skill hashing, structured `task.toml` (`[[environment.mcp_servers]]`), + run live Harbor `0.28.x` MCP/Skill spike ([01-core-engine-matrix-and-mcp-spike.md](slices/01-core-engine-matrix-and-mcp-spike.md))
  - [x] **Slice 02:** Build `InterfacePack` seam, stdlib JSON-RPC 2.0 `stdio` MCP runtime, `local-files` + `gdrive-mcp` packs, and `sales-procurement` suite ([02-interfaces-gdrive-mcp-and-sales-procurement.md](slices/02-interfaces-gdrive-mcp-and-sales-procurement.md))
  - [x] **Slice 03:** Build `attio-mcp` SQLite/JSON replica, `crm-attio` suite (canonical snapshot, host state-diff, MCP anti-tamper check, Risk–Coverage + checklists, 6 synthetic cases), and verify live on Modal ([03-attio-mcp-and-crm-attio.md](slices/03-attio-mcp-and-crm-attio.md))
  - [ ] **Slice 04:** Execute `revi-ops` hard cutover onto pinned `ops-evals` commit SHA, delete duplicated engine + `procurement_form` files, register `vault-knowledge` via entry point, and verify `skills/` + `vault-knowledge` green ([04-revi-ops-hard-cutover.md](slices/04-revi-ops-hard-cutover.md))
- **Before ending your pass:** Update this `Next Agent Prompt` section with completed slices, locked empirical findings from Slice 01, any new blockers, and the exact next pickup point.

## Goal & Context

`revi-ops` (`HEAD 0a1eabee`) now runs sandboxed Harbor `0.28.x` workflow evaluations (`vault-knowledge` and `procurement-form`), with Risk–Coverage scoring, binary instance checklists, judge calibration, and JSON-only reporting paired with `harbor view`.

Sawyer wants `ops-evals` (`Sawyer-Middeleer/ops-evals`, public repository) to serve as both:
1. **The real evaluation engine and public ops benchmarks** Revi Systems runs on internal and client operations workflows (imported directly by `revi-ops` with zero duplicated runner/metrics code).
2. **An open-source showcase** demonstrating practical, tool- and firm-specific ops evaluations — answering both *"model A vs. model B / medium vs. high effort?"* and *"is skill v2 better than skill v1 on the agent harness we pay for (and can it let us drop from Opus to Sonnet/Haiku)?"* — where external teams can bring their own docs/CRM snapshots (`--snapshot`) or drop in their own tool-faithful `InterfacePack`.

### Locked Decisions (From Scoping)

| Decision | Choice | Rationale |
|---|---|---|
| Repo & ownership model | **Option A:** `ops-evals` is the public OSS Python package (`ops_evals`, CLI `ops-evals`) + public suites; `revi-ops` pins `ops-evals` via immutable 40-char Git commit SHA and deletes duplicated engine + procurement modules | Strictly one owner per concept; zero code duplication across repos. |
| Tool-surface fidelity | **MCP-only** (`stdio` MCP servers via Harbor `[[environment.mcp_servers]]`) for `gdrive-mcp` and `attio-mcp`, plus `local-files` for plain local folders | Matches Claude/Harbor MCP workflows cleanly; `managing-crm` will be revised to MCP, avoiding a throwaway Attio HTTP mock server. |
| Abstraction boundary | **Tool-faithful replicas (`InterfacePack`), not a "universal CRM/Drive API"** | Skills (`SKILL.md`) target specific tools and schemas; tool-faithful ~150-LOC `stdio` MCP replicas give real firm fidelity while giving HubSpot/Notion users concrete templates to copy. |
| Suite naming | **Timeless names without `-v1` suffixes:** `sales-procurement`, `crm-attio`, and (in `revi-ops`) `vault-knowledge` | Suites are already versioned by content-addressed `workflow_revision`, `grader_revision`, `dataset_digest`, and `plan_id`. |
| Experiment comparison | **First-class `(model × effort × skill)` matrices + `baseline_profile_id` deltas** in `summary.json` + `ops-evals compare` | Directly answers skill v2 vs. v1 and Opus/Sonnet/Haiku cost-reliability tradeoffs without manual `jq` parsing. |
| Backward compatibility | **Hard cutover** in `revi-ops` (zero compat shims; only 4 thin non-duplicating bindings to keep untouched `ops/workflow_evaluations/skills/` green) | Clean end-state; no dual runners or orphaned modules. |

## End-State & Single-Owner Invariants

The finished two-repo architecture must read as designed together from day one:

| Concept | Sole Owner | Location & Notes |
|---|---|---|
| Core Harbor runner, compiler & parser | `ops_evals.harbor` (`ops-evals`) | `types.py`, `config.py`, `task_toml.py`, `runner.py`, `parser.py`. Subprocess-only (`0.28.x`), zero `import harbor`, zero Hub uploads. |
| Primitives, datasets, accounting, grading, metrics, planning, reporting, CLI | `ops_evals.*` (`ops-evals`) | Pure Python `>=3.11` (`jsonschema`, `pyyaml`). Package-root-safe `revisions()` across external `entry_points`. |
| Generic path safety & corpus copying | `ops_evals.path_safety` (`ops-evals`) | Parameterized `PathPolicy` + `DEFAULT_POLICY` (secrets/VCS/symlinks/Windows names only — zero Revi-private paths). |
| Revi-private path exclusions | `ops/workflow_evaluations/path_safety.py` (`revi-ops`) | Extends `ops_evals.path_safety.DEFAULT_POLICY` with Revi-private exclusions (`personal-writing`, `openclaw/ssh`). |
| Plugin discovery (`suites` & `interfaces`) | `ops_evals.registry` (`ops-evals`) | `importlib.metadata.entry_points` (`ops_evals.suites`, `ops_evals.interfaces`); hard-fails on duplicate IDs. |
| Tool-surface adapters & stdlib MCP runtime | `ops_evals.interfaces.*` (`ops-evals`) | `base.py`, `mcp_stdio.py`, `local_files.py`, `gdrive_mcp/`, `attio_mcp/`. |
| Sales procurement suite (`sales-procurement`) | `ops_evals.suites.sales_procurement` (`ops-evals`) | Packaged `data/` (prompts, Northstar KB, 6 cases); supports `local-files` and `gdrive-mcp` + `--snapshot <any-docs-dir>`. |
| Attio CRM suite (`crm-attio`) | `ops_evals.suites.crm_attio` (`ops-evals`) | Packaged `data/` (synthetic B2B workspace, 6 cases); `attio-mcp`, host-side `state_diff.py`, `mutations_via_mcp_only`, Risk–Coverage. |
| Obsidian vault suite (`vault-knowledge`) | `ops/workflow_evaluations/vault_knowledge/` (`revi-ops`) | Imports directly from `ops_evals.*` + Revi `..path_safety`; registered via `[project.entry-points."ops_evals.suites"]`. |
| Local client-OAuth skill campaigns | `ops/workflow_evaluations/skills/` (`revi-ops`) | Untouched. `revi-ops` `cli.py` (~12 lines) delegates to `ops_evals.cli.main(argv, campaigns=CAMPAIGNS)`; `planning.py`/`grading.py` hold 2-line symbol bindings for untouched `skills/`. |

### Transitional Seams
None inside `ops-evals`. Between Slice 01 and Slice 04, `revi-ops` remains untouched on its current `main` (`0a1eabee`) until Slice 04 performs the atomic hard cutover onto the pinned `ops-evals` SHA.

## Slice Graph

```mermaid
flowchart TD
  S1["Slice 01: ops-evals Core Engine, Matrix Deltas & Harbor MCP/Skill Spike"] --> S2["Slice 02: InterfacePack Seam, gdrive-mcp & sales-procurement"]
  S2 --> S3["Slice 03: attio-mcp Replica, crm-attio Suite & Paid Matrix Showcase"]
  S3 --> S4["Slice 04: revi-ops Hard Cutover onto ops-evals"]
```

## Review Map

| Slice | Unlocked Contract | Human Review / Playable Checkpoint |
|---|---|---|
| [01 — Core Engine, Matrix Deltas & MCP/Skill Spike](slices/01-core-engine-matrix-and-mcp-spike.md) | Installable `ops_evals` package + CLI (`suites`, `plan`, `run`, `grade`, `review`, `compare`), `entry_points`, package-safe `revisions()`, parameterized `PathPolicy`, `task_toml.py` (`[[environment.mcp_servers]]`), local skill hashing, `baseline_profile_id` deltas, locked Harbor `0.28.x` live MCP+Skill findings | Run `ops-evals plan` on a worked `(model × effort × skill)` matrix config, inspect `skill_digests` + `summary.json` comparison deltas on fixture output, and review live `--env modal` MCP+Skill spike receipts in `harbor view` |
| [02 — Interfaces, `gdrive-mcp` & `sales-procurement`](slices/02-interfaces-gdrive-mcp-and-sales-procurement.md) | `InterfacePack` contract, stdlib JSON-RPC 2.0 `stdio` MCP core, `local-files` + `gdrive-mcp` packs, `sales-procurement` suite with packaged starter KB/cases + bring-your-own-docs `--snapshot` | Run `sales-procurement` on `--env modal` with `oracle`/`nop` across **both** `local-files` and `gdrive-mcp` (plus a temp bring-your-own-docs folder), verify identical host citation/Risk–Coverage grading and MCP audit logs |
| [03 — `attio-mcp` & `crm-attio`](slices/03-attio-mcp-and-crm-attio.md) | Stdlib `attio-mcp` SQLite/JSON replica, canonical CRM snapshot + scrubbed Attio export ingestion, pure host-side `state_diff.py` + `mutations_via_mcp_only` anti-tamper check, `crm-attio` suite (6 cases) + live paid-agent matrix showcase | Run `crm-attio` (`oracle`/`nop`) on `--env modal`, then run a bounded live paid matrix (`claude-code` Opus/Sonnet × effort or skill v1 vs. v2) and inspect `ops-evals compare` + `harbor view` traces |
| [04 — `revi-ops` Hard Cutover](slices/04-revi-ops-hard-cutover.md) | `revi-ops` pinned to immutable `ops-evals` commit SHA on Python 3.11, duplicated engine + `procurement_form` deleted, `vault-knowledge` registered as `ops_evals.suites` plugin, untouched `skills/` green | In `revi-ops`, run `uv run ops-evals suites` (sees `sales-procurement`, `crm-attio`, `vault-knowledge`), verify `skills/` and `vault-knowledge` suites pass with zero duplicated engine files |

## Firewalls & Non-Goals

- **No live vendor API calls inside Harbor containers:** `gdrive-mcp` and `attio-mcp` run strictly against local frozen snapshots inside the container. Optional read-only host exporters (pulling scrubbed snapshots from real Attio/Google Drive workspaces) are deferred past v1 unless needed for Slice 03's real-data test.
- **No Attio HTTP REST mock in v1:** Tool surfaces are MCP-only (`stdio`) plus `local-files`.
- **No generic "universal CRM/Drive" abstraction:** Suites own domain state/grading; each `InterfacePack` mirrors its real tool faithfully.
- **No Harbor Hub uploads or secret embedding:** Enforced by `harbor/config.py` and `harbor/runner.py` across profiles, `env`, `agent_kwargs`, `user_agent`, and `mcp_servers`.
- **No `ops/cloud/` or `ops/workflow_evaluations/skills/` edits in `revi-ops`:** `pyproject.toml` pins (`requires-python = ">=3.11"`, `modal==1.7.0`, `droid-sdk>=0.4.0`) and `skills/` stay untouched.

## Risk Register

| Risk | Mitigation & Owning Slice |
|---|---|
| **Harbor `0.28.x` `[[environment.mcp_servers]]` `stdio` wiring varies across `claude-code` & `codex`** (and Harbor/Docker are not yet installed on this Mac) | **Slice 01 Spike** installs `harbor==0.28.*` via `uv tool`, inspects installed adapter source, and runs a 1-task live `--env modal` MCP+Skill smoke on `claude-code` & `codex` (<\$0.50) before building any suite. |
| **`HARBOR_BASE_DOCKERFILE` root execution or missing OS libs break real `claude-code`/`codex` runs** | **Slice 01 Spike** exercises real `claude-code` + `codex` on `--env modal`; if root blocks non-interactive flags or tools are missing, fix `HARBOR_BASE_DOCKERFILE` immediately before Slice 02. |
| **Harbor `AgentConfig.skills` mounting or same-basename skill dir collisions (`v1/skill` vs `v2/skill`)** | **Slice 01** validates & hashes local skill directories into `plan["skill_digests"]`, fixes `_matches_compiled_profile` to preserve multi-segment paths (no ambiguous basename-only match), and verifies live skill delivery in the Slice 01 Spike. |
| **Stdlib `stdio` MCP server protocol hangs against real MCP clients** (wrong framing, replying to notifications, stdout noise, `protocolVersion` mismatch) | **Slice 02** builds a dedicated `mcp_stdio.py` (strict newline-delimited JSON-RPC 2.0, silent on notifications, stderr-only diagnostics, flushed stdout) tested via real `subprocess.Popen` pipes and live Harbor smoke. |
| **Tool-name incompatibility across LLM APIs** (dots in `attio.records.query` fail `^[a-zA-Z0-9_-]{1,64}$`) | **Slices 02–03** enforce underscore tool names (`^[a-z0-9_]+$`) across `gdrive-mcp` and `attio-mcp`, including deal creation (`create_record`), updates (`update_record`), and fuzzy search (`search_records`). |
| **`EvaluationSuite.revisions()` crashes across installed packages** (`path.relative_to(ROOT)`) | **Slice 01** namespaces revision hashes per package root (`engine:`, `suite:`, `interface:`) with cross-root unit test coverage. |
| **Bash/SQLite bypass in `crm-attio` containers & SQLite WAL flush races** | **Slice 03** forces `PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL;`, computes diffs host-side against immutable `before_state.json`, and enforces `mutations_via_mcp_only` against `calls.jsonl`. |
| **Revi-private path leakage into public `ops-evals` or `revi-ops` `skills/` breakage** | **Slice 01** strips all Revi-private strings into parameterized `PathPolicy`; **Slice 04** preserves `skills/` imports with 4 thin bindings and verifies `git diff -- ops/workflow_evaluations/skills/` is empty. |

## Rejected Alternatives & Tradeoffs

- **Keep `ops-evals` as standalone copied Harbor tasks (Option B):** Rejected because duplicating the runner, Risk–Coverage grader, checklist engine, and accounting across `ops-evals` and `revi-ops` violates single-owner architecture and causes immediate drift.
- **Build a generic "universal CRM / universal Drive" tool layer:** Rejected because firm-specific `SKILL.md` files target exact tool signatures and schemas; generic mock tools fail to evaluate real skill effectiveness.
- **Ship both an Attio HTTP REST mock and an Attio MCP server in v1:** Rejected because `managing-crm` will be revised to MCP; MCP-only keeps v1 minimal and focused on Harbor's native `[[environment.mcp_servers]]` contract.
- **Install the third-party `mcp` Python package inside every Harbor task Dockerfile:** Rejected because stdlib JSON-RPC 2.0 `stdio` servers keep container builds zero-network, deterministic, and cached cleanly on Modal.

## Sources & References

- `revi-ops` merged Harbor implementation (`0a1eabee`): `ops/workflow_evaluations/`, `specs/done/harbor-workflow-evaluations/README.md`, `cloudflare/src/tool-gateway/providers/{attio,google/drive,google/docs}`.
- `revi-skills` CRM workflow reference: `plugins/gtm/skills/managing-crm/SKILL.md`.
- [Harbor Framework Documentation — Tasks & MCP Servers](https://docs.harborframework.com/)
- Model Context Protocol (`stdio` transport, newline-delimited JSON-RPC 2.0): https://modelcontextprotocol.io/specification
