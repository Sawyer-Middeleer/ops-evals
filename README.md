# ops-evals

Open-source, [Harbor](https://www.harborframework.com/)-backed evaluation harness and domain-faithful benchmark suites for real-world operations workflows. **Harbor** is an isolated container-orchestration runner (`harbor` CLI) invoked strictly via subprocess to execute candidate agents in Docker or Modal sandboxes without adding Harbor's dependency tree to downstream Python projects.

`ops-evals` answers two practical engineering questions with reproducible evidence:

1. **Model & effort selection:** Which model and reasoning effort tier delivers the best single-attempt pass rate (`pass@1`), multi-run consistency (`pass^k`, the probability that all `k` independent attempts succeed), abstention discipline, latency, and cost per solved task on a real workflow?
2. **Skill & prompt evaluation:** Given the agent harness you already use (`claude-code`, `codex`, `hermes`, `antigravity-cli`), does `skill v2` actually beat `skill v1`—and does a stronger skill let you downgrade model tier or reasoning effort along the **Pareto frontier** (configurations not strictly beaten on success rate, cost, and latency) without introducing silent errors?

## Evaluation Index

Run `ops-evals suites` to inspect all installed built-in suites and tool interfaces in your environment.

### Document & Knowledge Workflows
| Suite | Category | Tool Surfaces | What It Evaluates | Status |
|---|---|---|---|---|
| `sales-procurement` | Selective prediction & grounded extraction | `local-files`, `drive` | Multi-turn and single-turn security/procurement questionnaires against a frozen knowledge base (or your own docs via `--snapshot`). Evaluates verbatim citation grounding, unapproved-draft traps, **zero-side-effect infeasible tasks** (requiring explicit abstention plus zero mutating calls), **Risk–Coverage** (accuracy vs. abstention trade-offs), binary checklists with **all-criteria-met** scoring, and optional simulated-user (`--user-agent`) clarification. | Available |

### CRM & Pipeline Workflows
| Suite | Category | Tool Surfaces | What It Evaluates | Status |
|---|---|---|---|---|
| `crm` | Stateful CRM hygiene & mutation discipline | `crm` | Multi-turn call debriefs, contact/company deduplication, cross-record note reconciliation, and **zero-side-effect infeasible tasks** against a deterministic sandboxed SQLite CRM **MCP** (Model Context Protocol) replica over **`stdio`** (standard input/output pipe). Graded host-side via **stateful final-state verification** (post-run database diffs + MCP audit logs), binary rubric checklists (**all-criteria-met**), and Risk–Coverage. | Available |

### Standalone Tool Interfaces
| Interface ID | Domain Surface | What It Provides | Status |
|---|---|---|---|
| `email` | Sandboxed mailbox (`list_folders`, `search_messages`, `list_threads`, `get_thread`, `get_message`, `list_drafts`, `create_draft`, `update_draft`, `send_message`, `apply_labels`) | Generic SQLite-backed `stdio` MCP replica for email workflows, currently covered by standalone interface and MCP protocol tests with no built-in workflow suite yet. | Interface only |

### Custom & Private Plugin Suites
External repositories can register private or firm-specific suites and tool adapters via Python `entry_points` (`ops_evals.suites` and `ops_evals.interfaces`) without forking `ops-evals`.

## Key Rigor Guarantees

- **Non-root container execution:** Candidate and judge agents run as an unprivileged Linux user (`opsagent`, UID `10001`) across both Docker and Modal (`task.toml` `[agent] user = "opsagent"` and Dockerfile `USER opsagent`), preventing agents from modifying read-only knowledge bases, snapshots, or MCP server code (`chmod -R a+rX,a-w`).
- **Binary rubric checklists (`all_criteria_met`):** Each task defines concrete true/false criteria; a trial passes (`1.0`) only when every criterion passes with concrete supporting evidence, while per-criterion pass rates remain visible for diagnostics.
- **Reasoning effort curves & trace verification:** Sweeping `matrix.efforts` computes `cost_per_solved_task_usd`, Pareto-frontier profile IDs, and requested vs. observed effort extracted from Harbor's **ATIF** (Agent Trajectory Interchange Format) `agent/trajectory.json` traces alongside deterministic tool-loop diagnostics.
- **Honest denominators & failure separation:** Infrastructure/provider errors, timeouts, and agent runtime errors are separated (`infra_errors`, `agent_errors`, `timeout`, `completed_coverage`) while keeping failures inside planned denominators.

## Prerequisites

- **Python `>= 3.11`** for `ops-evals` (minimal runtime dependencies: `jsonschema`, `pypdf`, `pyyaml`).
- **[Harbor OSS `0.28.x`](https://docs.harborframework.com/)** installed as an isolated Python 3.12 CLI tool (invoked strictly via subprocess):

```bash
uv tool install --python 3.12 "harbor[modal]>=0.28,<0.29"
harbor --version
```

- **Execution backend:** Local Docker (`--env docker`) or [Modal](https://modal.com/) (`--env modal`, serverless cloud sandboxes authenticated via `modal setup`).
- **Provider credentials:** Export your provider API key (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, etc.) or native subscription auth env vars (`CLAUDE_FORCE_OAUTH=1` + `CLAUDE_CODE_OAUTH_TOKEN`, `CODEX_FORCE_AUTH_JSON=1` / `CODEX_AUTH_JSON_PATH`, or `AGY_OAUTH_TOKEN_PATH` / `AGY_FORCE_OAUTH=1` for Antigravity CLI OAuth files) in the shell environment—credentials are passed only via runtime subprocess `env` and are never written to task files or job configs.

## Quickstart

Install `ops-evals`:

```bash
uv sync --group dev
```

Discover installed suites and interfaces:

```bash
ops-evals suites
```

Validate suite integrity locally (dataset invariants, zero label leakage in compiled task directories, deterministic `oracle` pass, and `nop` baseline rejection):

```bash
ops-evals validate --workflow crm
ops-evals validate --workflow sales-procurement --interface drive
ops-evals validate --workflow sales-procurement --interface local-files
```

Run a starter smoke benchmark out of the box (using Harbor's zero-cost `oracle` and `nop` reference agents on Modal or Docker):

```bash
ops-evals run \
  --experiment examples/sales-procurement/drive-oracle-nop.json \
  --dataset src/ops_evals/suites/sales_procurement/data/cases.md \
  --snapshot src/ops_evals/suites/sales_procurement/data/kb \
  --env modal \
  --out ./runs/sales-procurement-smoke

ops-evals run \
  --experiment examples/crm/oracle-nop.json \
  --dataset src/ops_evals/suites/crm/data/cases.md \
  --snapshot src/ops_evals/suites/crm/data/snapshot/snapshot.json \
  --env modal \
  --out ./runs/crm-smoke
```

Create a scrubbed frozen snapshot of your own docs or CRM export and freeze a reproducible experiment plan using your own external cases, snapshots, and prompts (keeping proprietary data and prompts outside this repository):

```bash
ops-evals snapshot --workflow sales-procurement --source ./my-docs --revision rev-1 --out ./frozen-kb
ops-evals snapshot --workflow crm --source ./scrubbed-crm.json --revision rev-1 --out ./frozen-crm

ops-evals plan \
  --experiment examples/sales-procurement/model-effort-matrix.json \
  --dataset /path/to/private/cases.md \
  --snapshot ./frozen-kb \
  --prompts-dir /path/to/private/prompts \
  --out ./run-plan.json
```

Inspect **reasoning effort curves** (including Pareto-frontier profile IDs and `cost_per_solved_task_usd`), baseline comparison deltas, and raw execution trajectories:

```bash
ops-evals compare --run ./runs/exp-01 --effort-curves
ops-evals compare --run ./runs/exp-01 --baseline opus__high
harbor view ./runs/exp-01/harbor-jobs
```

Regrade saved artifacts offline (with an optional `--rate-card`, `--rejudge`, or `--fail-under <0.0..1.0>` CI exit gate) or import blind human reviews without rerunning candidates:

```bash
ops-evals grade --run ./runs/exp-01 --rate-card ./rates.json --out ./runs/exp-01-repriced
ops-evals review --run ./runs/exp-01 --reviews ./human-reviews.json --out ./runs/exp-01-reviewed
```

## Experiment Matrix Example (Model × Effort × Skill)

An experiment config can declare explicit `profiles` or a `matrix` (`models` × optional `efforts` × optional `skill_variants`) plus an optional `baseline_profile_id`:

```json
{
  "schema_version": 2,
  "id": "procurement-effort-and-skill",
  "workflow": "sales-procurement",
  "interface": "drive",
  "baseline_profile_id": "sonnet__medium__skill-v1",
  "matrix": {
    "models": [
      { "id": "opus", "agent": "claude-code", "model": "anthropic/claude-opus-4-6" },
      { "id": "sonnet", "agent": "claude-code", "model": "anthropic/claude-sonnet-4-6" }
    ],
    "efforts": ["low", "medium", "high"],
    "skill_variants": [
      { "id": "skill-v1", "skills": ["./skills/procurement-v1"] },
      { "id": "skill-v2", "skills": ["./skills/procurement-v2"] }
    ]
  },
  "repetitions": 3,
  "seed": 42,
  "timeout_seconds": 180,
  "concurrency": 4,
  "judge": { "kind": "deterministic" }
}
```

See `examples/sales-procurement/model-effort-matrix.json` and `examples/crm/skill-ab-matrix.json` for ready-to-run templates.

## Bringing Your Own Proprietary Data, Prompts, or Tool Interfaces

The packaged `src/ops_evals/suites/*/data/` directories hold only **minimal synthetic smoke-test fixtures** and thin, neutral starter prompts so `pytest`, `ops-evals validate`, and quickstart demos work out of the box. For real firm or client workflows, keep proprietary artifacts outside this repository:

- **Bring your own data (`--dataset` and `--snapshot`):** Pass your own Markdown/JSON case sheets via `--dataset`, and either a local docs folder (plain text/Markdown plus native `.pdf`, `.docx`, `.pptx`, `.xlsx`, and `.doc` extraction, with optional `drive_metadata.json` sidecar and per-file `extracted_text` overrides for scanned PDFs) or a scrubbed CRM JSON snapshot via `--snapshot`. `ops_evals.path_safety` prunes VCS directories, `.env*` files, private keys, and symlinks before anything reaches a container.
- **Bring your own prompts (`--prompts-dir` or `experiment.prompts_dir`):** Pass an external directory containing `candidate.md` (and optionally `judge.md` / `user_persona.md`) to override the neutral starter templates. External prompt files are symlink-checked and hashed directly into `workflow_revision` and `plan_id`.
- **Bring your own skills (`skills`):** Point profile or `matrix.skill_variants` entries at local skill directories; each directory is SHA-256 hashed into `plan.json` (`skill_digests`).
- **Bring your own tool interface (`InterfacePack`):** Register a custom `ops_evals.interfaces` entry point that bundles a deterministic `stdio` MCP server (wired automatically into Harbor's `[[environment.mcp_servers]]`) while reusing the existing suites, host-side graders, and metrics.
- **Add a private suite (`EvaluationSuite`):** Subclass `ops_evals.EvaluationSuite` in your own repository and register it under `[project.entry-points."ops_evals.suites"]`.

## Published Benchmarks

- [Real Enterprise Procurement Portal Benchmark](benchmarks/sales-procurement-portal/README.md) — 5 frontier models × 3 effort levels × with/without domain skill across 3 repetitions (630 candidate + 630 blinded judge trials, 103 real portal fields) reporting 103-field `pass^3` vs. cost effort curves.

## Architecture, Principles & Benchmark Parity

- [AGENTS.md](AGENTS.md) — repository design principles, privacy guarantees, and extension contracts.
- [specs/ops-evals/benchmark-parity.md](specs/ops-evals/benchmark-parity.md) — parity breakdown comparing `ops-evals` against VulcanBench, Mercor APEX-Agents, and ServiceNow EnterpriseOps-Gym, including adopt-vs-skip rationale.
