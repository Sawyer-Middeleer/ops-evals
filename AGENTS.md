# Working in `ops-evals`

`ops-evals` is the open-source Harbor-backed evaluation harness and benchmark suite that Revi Systems runs on internal and client operations workflows. It answers two practical engineering questions with reproducible evidence:

1. **Model & effort selection:** Which model and reasoning effort delivers the best reliability, abstention discipline, latency, and cost on a real firm workflow (e.g., Opus vs. Sonnet vs. Haiku; GPT-5.4 medium vs. high)?
2. **Skill & prompt evaluation:** Given the agent harness a team already pays for, does `skill v2` actually beat `skill v1` — and does a stronger skill allow downgrading model tier or effort without losing safety?

## Design Principles

- **Tool- and firm-specific fidelity over leaky abstractions.** Do not invent a fake "universal CRM" or "universal Drive" API. Model the real tool surfaces agents and `SKILL.md` files actually call (`attio`, `gdrive`, or local files) using lightweight, deterministic sandboxed `stdio` MCP replicas seeded from frozen snapshots. External users plug in their own data (`--snapshot`) or drop in their own tool replica (`InterfacePack`) without modifying the core engine or graders.
- **Host-side authoritative grading.** Containers run untrusted candidate agents. Container verifiers (`tests/test.sh` + `collector.py`) only harvest compact outputs, final workspace/database state, and MCP call logs into `/logs/verifier/trial-artifacts.json`. Hidden expected labels, rubrics, and checklists never enter containers; all scoring runs host-side so offline `grade` and `review` never rerun candidates.
- **Subprocess boundary to Harbor OSS.** Keep `ops-evals` pure Python (`>=3.11`) with minimal runtime dependencies (`jsonschema`, `pyyaml`). Never `import harbor`, `modal`, or vendor SDKs in `ops_evals`. Invoke `harbor` (`0.28.x`, installed as a Python 3.12 `uv tool`) strictly via subprocess so downstream repos (including `revi-ops`) never inherit Harbor's dependency tree.
- **Privacy & zero public leakage.** Never ship private client data, internal firm paths, or API keys in this repository. Block Harbor Hub upload flags (`--upload`, `--launch`, `--public`, `--share`, `--org`, `--server`), block secret-bearing keys in serialized JSON/TOML, inject provider keys only via subprocess `env`, and gate file snapshots through `PathPolicy`.
- **Honest denominators & decision-grade metrics.** Keep execution failures and timeouts inside planned denominators (`pass@k`, `pass^k`), separate execution failures from deliberate abstentions in Risk–Coverage, reject vacuous/always-abstain baselines, never fabricate zero for missing token/cost counters, and report `null` when comparison deltas lack complete data.
- **One owner per concept.** Every shared concept (Harbor compilation/parsing, `task.toml` serialization, path safety, metrics reducers, dual-cost accounting, `InterfacePack` registry, suite registry) has one owning module. Use Python `entry_points` (`ops_evals.suites`, `ops_evals.interfaces`) for external plugins rather than forks or compatibility shims.
- **Timeless names & content-addressed identity.** Name suites cleanly for what they evaluate (`sales-procurement`, `crm-attio`, `vault-knowledge`), without `-v1` suffixes. Reproducibility comes from content-addressed SHA-256 digests (`workflow_revision`, `grader_revision`, `dataset_digest`, `skill_digests`, `plan_id`), not version numbers in identifiers.

## Architecture Patterns

- **Package-data assets:** Starter prompts, synthetic snapshots, and public benchmark cases live inside `src/ops_evals/suites/<name>/data/` so the package works identically from an editable checkout, built wheel, or pinned Git dependency.
- **Stdlib-only container helpers:** Container `collector.py` scripts and `stdio` MCP servers use Python 3.12 stdlib only (newline-delimited JSON-RPC 2.0, `PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL;` for SQLite, append-only JSONL audit logs) so Docker and Modal base layers stay byte-identical, fast, and directly testable over host pipes.
- **Anti-tamper verification:** For stateful MCP replicas (like `attio`), compute before/after diffs host-side against the frozen host snapshot and cross-check mutations against the MCP audit log so direct bash/SQLite tampering fails deterministically.
- **LF-only container artifacts:** Write all generated Dockerfiles, shell scripts, and `task.toml` files with explicit LF (`\n`) endings and normalized POSIX paths so Windows and macOS hosts build cleanly for Linux containers.

## Proving a Change

- Write behavior-level tests at the seam before or alongside changes (unit checks for pure math/diffing, real `subprocess.Popen` pipe tests for `stdio` MCP servers, stubbed Harbor subprocess tests for full CLI flows, and live Harbor `--env modal`/`--env docker` smoke runs for container/adapter contracts).
- Inspect actual operator-facing outputs (`summary.json`, comparison tables, compiled `task.toml`, and `harbor view` trajectories) before calling a slice done.
- Keep docs timeless: record only what a future contributor needs — no status narration or changelog residue.
