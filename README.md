# ops-evals

Open-source, [Harbor](https://www.harborframework.com/)-backed evaluation harness and tool-faithful benchmark suites for real-world operations workflows.

`ops-evals` is built around the evaluations Revi Systems runs on internal and client operations systems to answer two practical engineering questions with reproducible evidence:

1. **Model & effort selection:** Which model and reasoning effort delivers the best reliability (`pass^k`), abstention discipline, latency, and cost on a real firm workflow?
2. **Skill & prompt evaluation:** Given the agent harness you already pay for (`claude-code`, `codex`, `hermes`, `antigravity-cli`), does `skill v2` actually beat `skill v1`—and does a stronger skill let you downgrade model tier or effort without introducing silent errors?

## Evaluation Index

Run `ops-evals suites` to inspect all installed built-in and plugin suites in your environment.

### Document & Knowledge Workflows
| Suite | Category | Tool Surfaces | What It Evaluates | Status |
|---|---|---|---|---|
| `sales-procurement` | Selective prediction & grounded extraction | `local-files`, `gdrive-mcp` | Tiered security & procurement questionnaires against a frozen vendor KB (or your own docs via `--snapshot`)—verbatim citation grounding, unapproved-draft traps, mandatory Tier-1 abstention, Risk–Coverage frontier, and optional simulated-user (`--user-agent`) clarification. | Available |

### CRM & Pipeline Workflows
| Suite | Category | Tool Surfaces | What It Evaluates | Status |
|---|---|---|---|---|
| `crm-attio` | Stateful CRM hygiene & mutation discipline | `attio-mcp` | Call debriefs, contact/company deduplication, deal updates, and abstention against a deterministic sandboxed Attio `stdio` MCP replica (synthetic B2B workspace or your own scrubbed Attio snapshot via `--snapshot`), graded host-side on state diffs, MCP audit integrity, and Risk–Coverage. | Available |

### Custom & Private Plugin Suites
External repositories register private or firm-specific suites and tool adapters via Python `entry_points` (`ops_evals.suites` and `ops_evals.interfaces`) without forking `ops-evals`.

## Prerequisites

- **Python `>= 3.11`** for `ops-evals` (minimal runtime dependencies: `jsonschema`, `pyyaml`).
- **[Harbor OSS `0.28.x`](https://docs.harborframework.com/)** installed as an isolated Python 3.12 CLI tool (invoked strictly via subprocess):

```bash
uv tool install --python 3.12 "harbor[modal]>=0.28,<0.29"
harbor --version
```

- **Execution backend:** Local Docker (`--env docker`) or [Modal](https://modal.com/) (`--env modal`, authenticated via `modal setup`).
- **Provider credentials:** Export your provider API key (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, etc.) in the shell environment—keys are passed only via runtime subprocess `env` and are never written to task files or job configs.

## Quickstart

Install `ops-evals`:

```bash
uv sync --group dev
```

Discover installed suites and interfaces:

```bash
ops-evals suites
```

Run a starter benchmark out of the box (using Harbor's zero-cost `oracle` and `nop` reference agents on Modal or Docker):

```bash
ops-evals run \
  --experiment examples/sales-procurement/gdrive-oracle-nop.json \
  --dataset src/ops_evals/suites/sales_procurement/data/cases.md \
  --snapshot src/ops_evals/suites/sales_procurement/data/kb \
  --env modal \
  --out ./runs/sales-procurement-smoke

ops-evals run \
  --experiment examples/crm-attio/oracle-nop.json \
  --dataset src/ops_evals/suites/crm_attio/data/cases.md \
  --snapshot src/ops_evals/suites/crm_attio/data/snapshot/snapshot.json \
  --env modal \
  --out ./runs/crm-attio-smoke
```

Freeze an experiment plan (expanding a `(model × effort × skill)` matrix and hashing any local skill directories) or create a scrubbed frozen snapshot of your own docs / CRM export:

```bash
ops-evals snapshot --workflow sales-procurement --source ./my-docs --out ./frozen-kb
ops-evals snapshot --workflow crm-attio --source ./scrubbed-attio.json --out ./frozen-crm

ops-evals plan \
  --experiment examples/sales-procurement/model-effort-matrix.json \
  --dataset src/ops_evals/suites/sales_procurement/data/cases.md \
  --snapshot ./frozen-kb \
  --out ./run-plan.json
```

Inspect baseline comparison deltas (`pass^k`, silent-error rate, latency, cost per passed trial) and drill into agent trajectories:

```bash
ops-evals compare --run ./runs/exp-01 --baseline claude-opus-high__skill-v1
harbor view ./runs/exp-01/harbor-jobs
```

Regrade saved artifacts offline (with a replacement `--rate-card` or `--rejudge`) or import blind human reviews without rerunning candidates:

```bash
ops-evals grade --run ./runs/exp-01 --rate-card ./rates.json --out ./runs/exp-01-repriced
ops-evals review --run ./runs/exp-01 --reviews ./human-reviews.json --out ./runs/exp-01-reviewed
```

## Experiment Matrix Example (Model × Effort × Skill)

An experiment config can declare either explicit `profiles` or a `matrix` (`models × skill_variants`) plus an optional `baseline_profile_id`:

```json
{
  "schema_version": 2,
  "id": "procurement-skill-ab",
  "workflow": "sales-procurement",
  "interface": "gdrive-mcp",
  "baseline_profile_id": "opus-high__skill-v1",
  "matrix": {
    "models": [
      { "id": "opus-high", "agent": "claude-code", "model": "anthropic/claude-opus-4-6", "reasoning_effort": "high" },
      { "id": "sonnet-med", "agent": "claude-code", "model": "anthropic/claude-sonnet-4-6", "reasoning_effort": "medium" }
    ],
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

## Bringing Your Own Data or Tool Interfaces

- **Bring your own data (`--snapshot`):** Pass any local folder of docs to document suites, or a scrubbed canonical CRM snapshot to CRM suites. `ops_evals.path_safety` prunes VCS directories, `.env*` files, private keys, and symlinks before anything reaches a container.
- **Bring your own tool interface (`InterfacePack`):** Register a custom `ops_evals.interfaces` entry point that bundles a deterministic `stdio` MCP server (wired automatically into Harbor's `[[environment.mcp_servers]]`) while reusing the existing suites, host-side graders, and metrics.
- **Add a private suite (`EvaluationSuite`):** Subclass `ops_evals.EvaluationSuite` in your own repo and register it under `[project.entry-points."ops_evals.suites"]`.

## Architecture & Principles

See [AGENTS.md](AGENTS.md) for repository design principles, privacy guarantees, and extension contracts.
