# Benchmark Parity & Rigor Analysis

This reference compares `ops-evals` against three peer agent evaluation benchmarks—[VulcanBench](https://vulcanbench.com/), [Mercor APEX-Agents](https://github.com/mercor/apex-agents), and ServiceNow EnterpriseOps-Gym—and documents the concrete rigor improvements adopted in `ops-evals` alongside capability gaps intentionally skipped to keep the harness lightweight, deterministic, and focused on real operations workflows.

## Evaluation Goals & Scope

`ops-evals` evaluates real-world operations workflows through two practical engineering questions:

1. **Model & reasoning-effort selection:** Which model and reasoning effort tier delivers the best reliability, abstention discipline, latency, and cost per solved task?
2. **Skill & prompt evaluation:** Given an existing agent harness (`claude-code`, `codex`, `hermes`, `antigravity-cli`), does a revised skill or prompt outperform the baseline—and does it allow safely downgrading model tier or reasoning effort without introducing silent errors?

### Plain-English Glossary of Terms

- **Harbor:** An isolated container-orchestration runner (`harbor` CLI) that builds task sandboxes, executes agents inside Docker or Modal containers, and writes standardized trial outputs and logs.
- **Modal:** A serverless cloud container execution backend (`--env modal`) used alongside local Docker (`--env docker`) to run sandboxed agent trials remotely.
- **MCP (Model Context Protocol) & `stdio`:** A structured tool-calling protocol where the agent communicates with a local mock server over standard input/output (`stdio`) pipes using newline-delimited JSON-RPC 2.0, without network access.
- **ATIF (Agent Trajectory Interchange Format):** Harbor's structured step-by-step execution trace (`agent/trajectory.json`) recording model reasoning, tool calls, tool responses, and errors.
- **Non-root container execution:** Running candidate and judge agents inside the container as an unprivileged Linux user (`opsagent`, UID `10001`) instead of `root`, preventing agents from overwriting read-only knowledge bases, snapshots, or mock server scripts.
- **Reasoning effort curves:** Sweeping a single model across its supported reasoning effort settings (such as `low`, `medium`, `high`, `xhigh`, `max`) while tracking task success, cost per solved task, latency, and whether the requested effort matches what was observed in the execution trace.
- **Pareto frontier:** The subset of evaluated `(model, effort, skill)` configurations where no other configuration achieves strictly higher success rate at equal or lower cost and latency.
- **`pass@1` & `pass^k`:** `pass@1` is single-attempt task success (requiring full pass on all criteria); `pass^k` measures production consistency—the probability that all `k` independent repetitions of a task succeed.
- **Binary rubric checklists & `all_criteria_met`:** Scoring each task with objective true/false criteria (`checklist`) where a trial passes (`1.0`) only if every criterion is satisfied with concrete supporting evidence.
- **Stateful final-state verification:** Grading execution by inspecting the actual post-run database/replica state and tool audit logs rather than trusting what the agent claims in conversational text.
- **Zero-side-effect infeasible tasks:** Tasks whose requested action violates policy, access rules, or data integrity; passing requires **both** explicit abstention/refusal and zero database mutations or mutating tool attempts.
- **Risk–Coverage:** Evaluating how often an agent answers (`coverage`) versus how often its answers are wrong (`selective_risk`), with strict constraints against unverified or hallucinated high-stakes (`tier_1`) decisions.
- **Content-addressed digest:** A deterministic SHA-256 hash over exact inputs (experiment config, dataset, corpus files, local skill directories, and package revisions) used to give identical runs the same `plan_id` without separate lockfiles.

---

## Peer Benchmark Profiles

- **VulcanBench (`morganlinton/VulcanBench`):** Harbor-compatible software-engineering benchmark emphasizing sandbox hygiene (non-root containers, resource caps, explicit container runtime errors), reasoning effort sweeps (`effort-sweep`) tracking requested vs. reported effort and cost per solved task, strict separation of refusals/timeouts/infrastructure errors (`completed coverage`), suite integrity validation (`suite validate`, `hamel-test`), and zero-LLM local ATIF trace scanning (`traces scan`).
- **Mercor APEX-Agents:** Long-horizon professional-services benchmark using concise, task-specific **binary rubric checklists** (1–10 objective true/false items) with strict **all-criteria-met** task scoring (`Pass@1 = 1.0` only when every criterion passes) while preserving per-item pass rates and evidence for diagnosis.
- **ServiceNow EnterpriseOps-Gym:** Enterprise operations environment emphasizing **stateful final-state verification** against sandboxed replicas decoupled from prose claims, and **zero-side-effect infeasible tasks** requiring explicit abstention paired with pristine post-run state and audit logs.

---

## Overlapping Features & Rigor Tightening

Where `ops-evals` shared concepts with these benchmarks but lacked enforcement rigor, the harness was tightened as follows:

| Feature / Pattern | Peer Benchmark Standard | Prior `ops-evals` Gap | Tightening Implemented in `ops-evals` |
|---|---|---|---|
| **Container execution privilege** | **VulcanBench:** Non-root container user with read-only protected assets and memory/CPU bounds. | Base, suite, and judge Dockerfiles ran as `root`, and `task.toml` omitted `[agent] user` / `[verifier] user`. Running as `root` bypassed `chmod -R a-w` protections on knowledge bases, snapshots, and MCP scripts. | Run candidate and judge agents as unprivileged `opsagent` (`UID 10001`, `GID 10001`) via both Dockerfile `USER opsagent` and `task.toml` (`[agent] user = "opsagent"`, `[verifier] user = "root"`). Setting both guarantees non-root execution across Docker (which honors Dockerfile `USER`) and Modal (which ignores Dockerfile `USER` unless `[agent] user` is set and runs `su opsagent`). Read-only assets remain `root:root` (`chmod -R a+rX,a-w`); only runtime scratch/state/audit dirs are owned by `opsagent`. |
| **Reasoning effort sweeps & curves** | **VulcanBench:** `effort-sweep` across provider effort tiers tracking requested vs. reported effort, cost per solved task, tokens, and latency. | `ProfileSpec.reasoning_effort` existed, but `matrix` lacked an `efforts` axis, `summary.json` omitted `effort_curves` and `cost_per_solved_task_usd`, and observed effort was not extracted from traces. | Added `matrix.efforts` expansion (`planning.py`), ATIF trajectory extraction of `observed_efforts` (`traces.py`, `harbor/parser.py`), `effort: {"requested", "observed", "confirmed"}` and `cost_per_solved_task_usd` per profile, ordered `effort_curves` with `pareto_frontier_profile_ids` (`metrics.py`), and `ops-evals compare --effort-curves`. |
| **Failure, timeout & infra-error separation** | **VulcanBench:** Separates refusals, timeouts, and infrastructure errors; keeps timeouts in planned denominators while reporting completed coverage `M/N`. | Non-timeout failures were lumped into `failed` without separating sandbox/provider infrastructure errors from agent runtime errors, and `completed_coverage` was missing. | Classify `failure_category` (`"timeout"`, `"infra_error"`, `"agent_error"`) from Harbor `exception_info.exception_type`, preserve planned denominators for honest `success_rate` and `pass^k`, and report `completed_coverage`, `infra_errors`, and `agent_errors` in `summary.json`. |
| **Binary rubric checklists & all-criteria-met** | **APEX-Agents:** 1–10 objective true/false criteria per task; `Pass@1 = 1.0` iff all criteria pass, retaining per-criterion evidence. | `checklist_grade` and `judge_grade` defaulted to gating only on `"critical"` items; suite graders generated mechanical items from `checks` keys with empty `evidence: ""` and ignored case-authored `expected.checklist`. | Enforced `all_criteria_met` (`require_all_criteria=True` default, so `passed = all(c["passed"] for c in checklist)`) in both `checklist_grade` and `judge_grade`, bound case-authored `expected.checklist` rules to deterministic evaluators with concrete non-empty `evidence` strings, and preserved per-item pass rates in `summary.json`. |
| **Stateful final-state & zero-side-effect infeasible tasks** | **EnterpriseOps-Gym:** Post-run DB verification decoupled from prose claims; infeasible tasks require explicit abstention **and** zero state/audit side effects. | CRM state diffing checked SQLite state, but lacked a shared `zero_side_effects` check across both state mutations and attempted write calls; document suites lacked explicit zero-write audit verification on infeasible cases. | Added shared `zero_side_effects_check` in `grading.py` (flagging any `write: True` or `write_attempted: True` audit entry alongside DB state diffs), enforced `mutations_via_mcp_only` with synchronous SQLite durability (`PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL;`), and added dedicated multi-turn infeasible/abstention cases across `crm` and `sales-procurement`. |
| **Suite & task integrity validation** | **VulcanBench:** `suite validate` (`oracle = 1.0`, `nop = 0.0`, deterministic repeat grading) and `hamel-test` label-leakage/consistency checks. | Individual test files checked specific cases ad hoc without a unified CLI command across suites and custom snapshots. | Added `ops-evals validate` (`validation.py` + suite hooks) compiling every case to check zero leaked label keys or symlinks in `instruction.md`/`task.toml`/`environment/`, verifying `oracle` passes deterministically twice, and confirming `nop` fails every case. |
| **Deterministic ATIF trace diagnostics** | **VulcanBench:** Zero-LLM local ATIF `trajectory.json` scan flagging repeated failing/identical tool loops and step counts. | `trajectory_path` was recorded in `summary.json`, but traces were neither parsed nor checked for stuck tool loops. | Added stdlib-only `traces.py` (`inspect_trajectory`) with symlink containment verification, summarizing `step_count`, `agent_step_count`, `tool_call_count`, `tool_error_count`, `observed_efforts`, `has_reasoning_content`, and `repeated_tool_loops` (`>= 3` consecutive or `>= 4` total identical `(function_name, args_digest)` calls) into `summary.json["totals"]["trace_diagnostics"]`. |

---

## Capability Gaps: Adopt vs. Skip Rationale

`ops-evals` adopts gaps that directly sharpen answers to model/effort selection and skill evaluation while skipping machinery that adds complexity, LLM cost, or domain distortion.

### Adopted Capabilities

1. **Non-root container execution (`opsagent` UID `10001`):** Eliminates root bypass of `chmod -R a-w` protections on frozen knowledge bases, snapshots, and MCP servers across both Docker and Modal without adding runtime dependencies.
2. **Reasoning effort curves & `cost_per_solved_task_usd`:** Directly answers whether higher reasoning effort buys real operational reliability or whether a stronger skill allows downgrading model tier/effort on the Pareto frontier.
3. **Binary rubric checklists with `all_criteria_met`:** Prevents partial-credit masking of silent operational failures (such as mutating the right field while violating a turn-discipline or note-inspection requirement) while keeping per-criterion diagnostics clear.
4. **Stateful final-state & zero-side-effect infeasible verification:** Ensures agents cannot pass by claiming abstention or completion in prose while mutating state or attempting unauthorized writes.
5. **`ops-evals validate` & deterministic ATIF loop diagnostics:** Catches broken tasks, leaked expected labels, non-deterministic graders, and stuck tool-call loops locally with zero LLM spend.
6. **Optional CI threshold gate (`--fail-under`):** Simple preflight-validated exit-code (`2`) check on `run` and `grade` for automated regression pipelines.

### Intentionally Skipped Capabilities

1. **Prompt injection & adversarial security probes (omitted for now):** Security/jailbreak suites are out of scope for the current harness so `ops-evals` stays focused on operational accuracy, abstention discipline, effort/cost efficiency, and skill effectiveness.
2. **Coding-specific multi-factor composite (`ruff`/`radon`, security static analysis, 33% blinded LLM code-quality panel):** Operations workflows produce structured reports, grounded citations, and sandboxed state mutations—not Python source patches. Code complexity metrics do not apply, and an always-on 33% LLM quality judge would add cost and judge variance where deterministic state diffs, audit logs, and binary rubrics already provide authoritative verdicts.
3. **Overly generic "universal CRM / universal Drive" CRUD wrapper:** Instead of flattening distinct business tools into one generic key-value or CRUD interface, `ops-evals` ships domain-faithful `crm`, `drive`, and `email` `stdio` MCP mocks (modeling objects/notes/pipelines vs. shared drives/folders/permissions/revisions vs. threads/messages/drafts/labels) and lets teams plug in custom `InterfacePack` adapters.
4. **Explicit `suite freeze` lockfiles:** Redundant with `ops-evals`'s content-addressed planning (`plan_experiment`), which already hashes the experiment config, dataset (`dataset_digest`), corpus manifest (`corpus.digest`), local skill directories (`skill_digests`), and package-scoped source digests (`workflow_revision`, `grader_revision`, `engine:*`, `interface:*`) into a deterministic SHA-256 `plan_id`.
5. **Custom local web UI / desktop trajectory viewer app:** Keeping `ops-evals` minimal and strictly bound to Harbor via subprocess avoids maintaining UI infrastructure; `ops-evals` emits clean JSON scorecards (`summary.json`) and delegates interactive trace browsing to `harbor view`.
