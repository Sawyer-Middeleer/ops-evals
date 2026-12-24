# `ops-evals` — Architecture & Design Specifications

`ops-evals` is a standalone, [Harbor](https://www.harborframework.com/)-backed Python (`>=3.11`) evaluation harness and domain-faithful benchmark suite (`ops_evals`, CLI `ops-evals`) for real-world operations workflows.

It is designed around two core questions:

1. **Model & reasoning-effort selection:** Which model and reasoning effort tier delivers the best single-attempt pass rate (`pass@1`), consistency (`pass^k`), abstention discipline, latency, and cost per solved task?
2. **Skill & prompt evaluation:** Given an existing agent harness (`claude-code`, `codex`, `hermes`, `antigravity-cli`), does a revised skill or prompt outperform the baseline—and does it let teams safely downgrade model tier or reasoning effort?

## Specification Index

- **[Benchmark Parity & Rigor Analysis](benchmark-parity.md)** — Detailed comparison against VulcanBench, Mercor APEX-Agents, and ServiceNow EnterpriseOps-Gym with adopt-vs-skip rationale.
- **[Implementation Choices](choices.md)** — Architectural decisions, Harbor `0.28.x` empirical constraints, and reversibility notes.
- **Component Specs (`slices/`):**
  - [01 — Core Engine, Matrix & Effort Curves, Traces & Validator](slices/01-core-engine-matrix-and-mcp-spike.md)
  - [02 — `InterfacePack` Seam, `drive` Mock & `sales-procurement` Suite](slices/02-interfaces-drive-and-sales-procurement.md)
  - [03 — Generic `crm` & `email` Mocks & Multi-Turn `crm` Suite](slices/03-crm-and-email-interfaces.md)

## Single-Owner Architecture Invariants

| Concept | Sole Owner | Location & Notes |
|---|---|---|
| Core Harbor runner, compiler & parser | `ops_evals.harbor` | `types.py`, `config.py`, `task_toml.py`, `runner.py`, `parser.py`. Subprocess-only (`0.28.x`), zero `import harbor`, zero Hub uploads, non-root `agent_user = "opsagent"` / `verifier_user = "root"`. |
| Primitives, datasets, accounting, grading, metrics, planning, reporting, CLI | `ops_evals.*` | Pure Python `>=3.11` (`jsonschema`, `pyyaml`). Package-root-safe `revisions()` across external `entry_points`. |
| ATIF trace diagnostics & suite validator | `ops_evals.traces`, `ops_evals.validation` | Stdlib-only `trajectory.json` loop/effort inspection with symlink containment; suite-agnostic `ops-evals validate` checks (`zero_leakage`, `oracle`, `nop`). |
| Generic path safety & corpus copying | `ops_evals.path_safety` | Parameterized `PathPolicy` + `DEFAULT_POLICY` (secrets/VCS/symlinks/Windows names only). |
| Plugin discovery (`suites` & `interfaces`) | `ops_evals.registry` | `importlib.metadata.entry_points` (`ops_evals.suites`, `ops_evals.interfaces`); hard-fails on duplicate IDs. |
| Tool-surface adapters & stdlib MCP runtime | `ops_evals.interfaces.*` | `base.py`, `mcp_stdio.py`, `local_files.py`, `drive/`, `crm/`, `email/` (standalone interface only). |
| Sales procurement suite (`sales-procurement`) | `ops_evals.suites.sales_procurement` | Packaged `data/` (prompts, vendor KB, multi-turn & infeasible cases); supports `local-files` and `drive` + `--snapshot <any-docs-dir>`. |
| Generic CRM suite (`crm`) | `ops_evals.suites.crm` | Packaged `data/` (synthetic B2B workspace, multi-turn & infeasible cases); `crm` MCP interface, host-side `state_diff.py`, `mutations_via_mcp_only`, Risk–Coverage + binary checklists. |

## Core Constraints & Non-Goals

- **Subprocess boundary to Harbor:** Zero `harbor`, `modal`, or `droid-sdk` imports inside `ops_evals`; `harbor` is invoked strictly via subprocess (`harbor_bin`).
- **Non-root container execution:** Both Dockerfile `USER opsagent` (`UID 10001`) and `task.toml` `[agent] user = "opsagent"` (`[verifier] user = "root"`) are emitted so Docker and Modal both isolate candidate agents from read-only snapshots and MCP code.
- **No live vendor API calls inside containers:** `crm`, `drive`, and `email` mocks run strictly against frozen local snapshots inside the sandbox over `stdio` JSON-RPC 2.0.
- **Domain-faithful mocks rather than one universal CRUD wrapper:** Each `InterfacePack` mirrors its domain (CRM objects/notes/pipelines; Drive sites/folders/permissions/revisions; Email folders/threads/messages/drafts) rather than flattening distinct domains into one leaky abstraction.
- **Standalone `email` interface:** `email` provides a complete `InterfacePack` and `stdio` MCP replica tested at the protocol/state seam, with no workflow suite or workflow cases included yet.
- **Prompt injection probes out of scope:** Adversarial security/injection suites are omitted so the harness remains focused on operational reliability, abstention discipline, effort curves, and skill evaluation.
- **No Harbor Hub uploads or secret embedding:** Enforced by `harbor/config.py` and `harbor/runner.py` across profiles, `env`, `agent_kwargs`, `user_agent`, and `mcp_servers`.

## References

- [Harbor Framework Documentation — Tasks & MCP Servers](https://docs.harborframework.com/)
- Model Context Protocol (`stdio` transport, newline-delimited JSON-RPC 2.0): https://modelcontextprotocol.io/specification
- [VulcanBench Methodology & Trace Analytics](https://vulcanbench.com/methodology.html)
