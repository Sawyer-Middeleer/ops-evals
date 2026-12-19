# Working in `ops-evals`

`ops-evals` is an open-source, Harbor-backed evaluation harness and benchmark suite for real-world operations workflows. It answers two practical questions with reproducible evidence:

1. **Model & effort selection:** Which model and reasoning effort delivers the best reliability, abstention discipline, latency, and cost on a real workflow?
2. **Skill & prompt evaluation:** Given the agent harness a team already uses, does a revised skill or prompt beat the baseline—and does it enable downgrading model tier or effort without losing safety?

## Design Principles

- **Tool- and firm-specific fidelity over leaky abstractions.** Do not invent a generic "universal CRM" or "universal Drive" API. Model real tool surfaces with lightweight, deterministic sandboxed replicas seeded from frozen snapshots so external users can plug in their own data or tool adapters without modifying the core engine or graders.
- **Host-side authoritative grading.** Treat containers as untrusted. Container verifiers only harvest compact outputs, final state, and tool audit logs; hidden expected labels, rubrics, and checklists never enter containers, and offline regrading never reruns candidates.
- **Subprocess boundary to Harbor.** Keep `ops-evals` lightweight with minimal runtime dependencies and invoke `harbor` strictly via subprocess so downstream consumers never inherit Harbor's dependency tree.
- **Privacy & zero leakage.** Never ship private client data, internal firm paths, or credentials. Block remote Hub uploads and secret serialization, pass provider credentials only via runtime environment, and fail closed on excluded or symlinked paths.
- **Honest metrics & baselines.** Keep execution failures and timeouts inside planned denominators, separate execution failures from deliberate abstentions, reject vacuous or always-abstain baselines, and emit `null` rather than fabricating zeros for missing counters or incomplete comparisons.
- **One owner per concept & timeless names.** Keep a single owning module per shared concept, extend via plugins rather than forks or compatibility shims, and name suites for what they evaluate rather than embedding version numbers.

## Proving a Change

- Test behavior at the seam (pure math/diffing, real stdio pipes for local MCP replicas, stubbed subprocess runs for CLI orchestration, and live Harbor runs for container/adapter contracts).
- Inspect actual operator-facing outputs—scorecards, comparison deltas, generated task configs, and `harbor view` traces—before calling a change done.
- Keep docs timeless: record only what a future contributor needs, with no status narration or changelog residue.
